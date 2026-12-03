import base64
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from backend.configuracion import settings

from fastapi import HTTPException
from pymongo import ASCENDING, DESCENDING, ReturnDocument
from pymongo.collection import Collection
from pymongo.errors import DuplicateKeyError

from backend.logica.paginacion import obtener_pagina

NOMBRE_COLECCION_MENSAJES = "supportMessages"
DIAS_RETENCION_CONVERSACION = 30


def _fecha_expiracion(ahora: datetime) -> datetime:
    return ahora + timedelta(days=DIAS_RETENCION_CONVERSACION)


def coleccion_mensajes(db: Any) -> Collection:
    return db[NOMBRE_COLECCION_MENSAJES]


def inicializar_indices_mensajes(db: Any) -> None:
    coleccion = coleccion_mensajes(db)
    coleccion.create_index(
        [("userId", ASCENDING), ("createdAt", ASCENDING), ("_id", ASCENDING)],
        name="idx_support_messages_user_created_id",
    )
    coleccion.create_index(
        [("createdAt", DESCENDING), ("_id", DESCENDING)],
        name="idx_support_messages_created_id",
    )
    coleccion.create_index(
        [("userId", ASCENDING), ("createdAt", DESCENDING), ("_id", DESCENDING)],
        name="idx_support_messages_conversation_latest",
    )
    coleccion.create_index(
        [("expiresAt", 1)],
        expireAfterSeconds=0,
        name="ttl_support_messages_expires_at",
    )
    coleccion.create_index(
        [("userId", ASCENDING), ("sender", ASCENDING), ("clientMessageId", ASCENDING)],
        unique=True,
        partialFilterExpression={"clientMessageId": {"$type": "string"}},
        name="uq_support_message_idempotency",
    )



def formatear_mensaje(documento: dict) -> dict:
    mensaje = dict(documento)
    mensaje["id"] = str(mensaje.pop("_id"))
    return mensaje


def listar_mensajes(
    db: Any, user: dict, limit: int = 50, cursor: str | None = None
) -> dict:
    pagina = obtener_pagina(
        coleccion_mensajes(db), {"userId": str(user["_id"])},
        limit=limit, cursor=cursor, direccion=-1,
    )
    # La primera página contiene los mensajes más recientes, en orden cronológico.
    documentos = list(reversed(pagina["documents"]))
    return {
        "items": [formatear_mensaje(item) for item in documentos],
        "hasMore": pagina["hasMore"],
        "nextCursor": pagina["nextCursor"],
    }


def listar_mensajes_admin(
    db: Any, user_id: str | None = None,
    limit: int = 50, cursor: str | None = None,
) -> dict:
    coleccion = coleccion_mensajes(db)
    if user_id:
        # El panel abre el tramo más reciente y solicita páginas anteriores al desplazarse.
        pagina = obtener_pagina(
            coleccion, {"userId": user_id},
            limit=limit, cursor=cursor, direccion=-1,
        )
        pagina["documents"] = list(reversed(pagina["documents"]))
    else:
        # Una fila por cliente: la bandeja no debe descargar el historial completo
        # de todos los clientes para mostrar sus últimas conversaciones.
        limite = min(100, max(1, int(limit)))
        pipeline = [
            {"$sort": {"userId": 1, "createdAt": -1, "_id": -1}},
            {"$group": {"_id": "$userId", "lastMessage": {"$first": "$$ROOT"}}},
            {"$project": {
                "_id": 0,
                "userId": "$_id",
                "lastMessage": 1,
                "lastAt": "$lastMessage.createdAt",
            }},
            {"$sort": {"lastAt": -1, "userId": 1}},
        ]
        if cursor:
            try:
                raw = base64.urlsafe_b64decode(cursor.encode("ascii") + b"===")
                posicion = json.loads(raw.decode("utf-8"))
                fecha = datetime.fromisoformat(posicion["lastAt"])
                user_cursor = str(posicion["userId"])
                pipeline.append({"$match": {"$or": [
                    {"lastAt": {"$lt": fecha}},
                    {"lastAt": fecha, "userId": {"$gt": user_cursor}},
                ]}})
            except (ValueError, KeyError, TypeError, UnicodeError):
                raise HTTPException(status_code=400, detail="INVALID_PAGE_CURSOR")
        pipeline.append({"$limit": limite + 1})
        filas = list(coleccion.aggregate(pipeline, allowDiskUse=True))
        hay_mas = len(filas) > limite
        filas = filas[:limite]
        documentos = []
        user_ids = [
            str(fila.get("userId") or "")
            for fila in filas
            if str(fila.get("userId") or "")
        ]
        usuarios = db["usuarios"].find(
            {"_id": {"$in": user_ids}},
            {"name": 1, "email": 1},
        ) if user_ids else []
        usuarios_por_id = {
            str(usuario["_id"]): usuario for usuario in usuarios
        }
        for fila in filas:
            ultimo = fila.get("lastMessage") or {}
            user_id_fila = str(fila.get("userId") or "")
            usuario = usuarios_por_id.get(user_id_fila, {})
            nombre_cliente = str(usuario.get("name") or "").strip()
            correo_cliente = str(usuario.get("email") or "").strip()
            if not nombre_cliente and ultimo.get("sender") == "user":
                nombre_cliente = str(ultimo.get("senderName") or "").strip()
            mensaje = formatear_mensaje(ultimo)
            documentos.append({
                "userId": user_id_fila,
                "userName": nombre_cliente or "Cliente " + user_id_fila[:8],
                "userEmail": correo_cliente,
                "lastMessage": str(ultimo.get("text") or ""),
                "updatedAt": fila["lastAt"].isoformat() if fila.get("lastAt") else None,
                "messages": [mensaje],
            })
        siguiente = None
        if hay_mas and filas:
            ultima = filas[-1]
            token = json.dumps({
                "userId": str(ultima.get("userId") or ""),
                "lastAt": ultima["lastAt"].isoformat(),
            }, separators=(",", ":")).encode("utf-8")
            siguiente = base64.urlsafe_b64encode(token).decode("ascii").rstrip("=")
        pagina = {"documents": documentos, "hasMore": hay_mas, "nextCursor": siguiente}

    # La bandeja general ya contiene resúmenes con el último mensaje formateado.
    # Al abrir una conversación, los documentos sí son mensajes MongoDB crudos.
    items = (
        [formatear_mensaje(item) for item in pagina["documents"]]
        if user_id
        else pagina["documents"]
    )
    return {
        "items": items,
        "hasMore": pagina["hasMore"],
        "nextCursor": pagina["nextCursor"],
    }


def _validar_contenido(texto: Any, media_url: Any, media_type: Any) -> tuple[str, str | None, str | None]:
    valor = str(texto or "").strip()
    url = str(media_url or "").strip() or None
    tipo = str(media_type or "").strip().lower() or None
    if len(valor) > 4000 or (not valor and not url):
        raise HTTPException(status_code=400, detail="INVALID_MESSAGE")
    if url:
        parsed = urlsplit(url)
        bucket = str(settings.gcs_bucket_name or "").strip()
        prefijo = f"/{bucket}/"
        ruta_privada = parsed.path
        adjunto_privado = (
            not parsed.scheme
            and not parsed.netloc
            and not parsed.query
            and ruta_privada.startswith("/api/movil/messages/media/support/")
            and ".." not in ruta_privada.split("/")
        )
        adjunto_publico_heredado = (
            parsed.scheme == "https"
            and parsed.netloc.lower() == "storage.googleapis.com"
            and bool(bucket)
            and parsed.path.startswith(prefijo)
            and parsed.path[len(prefijo):].startswith(("soporte/", "admin/"))
        )
        if not (adjunto_privado or adjunto_publico_heredado):
            raise HTTPException(status_code=400, detail="INVALID_SUPPORT_ATTACHMENT")
        if tipo not in {"image", "video"}:
            raise HTTPException(status_code=400, detail="INVALID_SUPPORT_ATTACHMENT_TYPE")
    elif tipo:
        raise HTTPException(status_code=400, detail="INVALID_SUPPORT_ATTACHMENT")
    return valor, url, tipo


def crear_mensaje(db: Any, user: dict, datos: dict) -> dict:
    texto, media_url, media_type = _validar_contenido(
        datos.get("text"), datos.get("mediaUrl"), datos.get("mediaType")
    )
    user_id = str(user["_id"])
    client_message_id = str(datos.get("clientMessageId") or "").strip() or None
    coleccion = coleccion_mensajes(db)
    if client_message_id:
        existente = coleccion.find_one({
            "userId": user_id, "sender": "user", "clientMessageId": client_message_id
        })
        if existente:
            return {"id": str(existente["_id"]), "duplicate": True}
    ahora = datetime.now(timezone.utc)
    mensaje_id = str(uuid.uuid4())
    mensaje = {
        "_id": mensaje_id,
        "userId": user_id,
        "sender": "user",
        "senderName": str(user.get("name") or "Cliente"),
        "text": texto,
        "createdAt": ahora,
        **({"clientMessageId": client_message_id} if client_message_id else {}),
        **({"mediaUrl": media_url, "mediaType": media_type} if media_url else {}),
    }
    expiracion = _fecha_expiracion(ahora)
    # $max evita que dos envíos concurrentes retrocedan la expiración de la conversación.
    coleccion.update_many(
        {"userId": user_id},
        {"$max": {"expiresAt": expiracion}},
    )
    mensaje["expiresAt"] = expiracion
    try:
        coleccion.insert_one(mensaje)
    except DuplicateKeyError:
        if not client_message_id:
            raise
        existente = coleccion.find_one({
            "userId": user_id, "sender": "user", "clientMessageId": client_message_id
        })
        if not existente:
            raise
        return {"id": str(existente["_id"]), "duplicate": True}

    return {"id": mensaje_id, "duplicate": False}


def responder_mensaje_admin(
    db: Any, user_id: str, admin: dict, datos: dict
) -> dict:
    texto, media_url, media_type = _validar_contenido(
        datos.get("text"), datos.get("mediaUrl"), datos.get("mediaType")
    )
    # Evita crear conversaciones para identificadores inexistentes.
    if coleccion_mensajes(db).find_one({"userId": user_id}) is None:
        raise HTTPException(status_code=404, detail="CONVERSATION_NOT_FOUND")

    client_message_id = str(datos.get("clientMessageId") or "").strip() or None
    coleccion = coleccion_mensajes(db)
    if client_message_id:
        existente = coleccion.find_one({
            "userId": user_id, "sender": "support", "clientMessageId": client_message_id
        })
        if existente:
            return {"id": str(existente["_id"]), "duplicate": True}

    mensaje_id = str(uuid.uuid4())
    mensaje = {
        "_id": mensaje_id,
        "userId": user_id,
        "sender": "support",
        "senderName": str(admin.get("name") or "Elegan Concierge"),
        "text": texto,
        "createdAt": datetime.now(timezone.utc),
        **({"clientMessageId": client_message_id} if client_message_id else {}),
        **({"mediaUrl": media_url, "mediaType": media_type} if media_url else {}),
    }
    ahora = mensaje["createdAt"]
    expiracion = _fecha_expiracion(ahora)
    # $max mantiene la fecha monotónica cuando llegan respuestas simultáneas.
    coleccion.update_many(
        {"userId": user_id},
        {"$max": {"expiresAt": expiracion}},
    )
    mensaje["expiresAt"] = expiracion
    try:
        coleccion.insert_one(mensaje)
    except DuplicateKeyError:
        if not client_message_id:
            raise
        existente = coleccion.find_one({
            "userId": user_id, "sender": "support", "clientMessageId": client_message_id
        })
        if not existente:
            raise
        return {"id": str(existente["_id"]), "duplicate": True}
    return {"id": mensaje_id, "duplicate": False}


def migrar_conversaciones_sin_expiracion(db: Any, batch_size: int = 200) -> int:
    """Migra expiraciones antiguas con exclusión distribuida entre instancias Cloud Run."""
    coleccion = coleccion_mensajes(db)
    locks = db["supportMaintenanceLocks"]
    lock_id = "support-conversation-expiration-migration"
    owner = str(uuid.uuid4())
    ahora = datetime.now(timezone.utc)
    try:
        lock = locks.find_one_and_update(
            {
                "_id": lock_id,
                "$or": [
                    {"leaseUntil": {"$lte": ahora}},
                    {"leaseUntil": {"$exists": False}},
                ],
            },
            {"$set": {"owner": owner, "leaseUntil": ahora + timedelta(minutes=30)}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    except DuplicateKeyError:
        # Otra instancia ya tiene una concesión vigente.
        return 0
    if not lock or lock.get("owner") != owner:
        return 0

    procesadas = 0
    try:
        conversaciones = coleccion.aggregate(
            [
                {"$match": {"userId": {"$type": "string", "$ne": ""}}},
                {"$group": {
                    "_id": "$userId",
                    "ultimaActividad": {"$max": "$createdAt"},
                    "pendientes": {"$sum": {"$cond": [
                        {"$eq": [{"$type": "$expiresAt"}, "missing"]}, 1, 0
                    ]}},
                }},
                {"$match": {"pendientes": {"$gt": 0}, "ultimaActividad": {"$type": "date"}}},
            ],
            allowDiskUse=True,
        ).batch_size(batch_size)
        for conversacion in conversaciones:
            coleccion.update_many(
                {"userId": conversacion["_id"], "expiresAt": {"$exists": False}},
                {"$set": {"expiresAt": _fecha_expiracion(conversacion["ultimaActividad"])}},
            )
            procesadas += 1
            if procesadas % max(1, batch_size) == 0:
                renovacion = locks.update_one(
                    {"_id": lock_id, "owner": owner},
                    {"$set": {"leaseUntil": datetime.now(timezone.utc) + timedelta(minutes=30)}},
                )
                if renovacion.matched_count != 1:
                    break
        return procesadas
    finally:
        locks.delete_one({"_id": lock_id, "owner": owner})
