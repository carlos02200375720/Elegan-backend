import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from backend.configuracion import settings
from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError
from backend.logica.mensajes_base import _fecha_expiracion, coleccion_mensajes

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


