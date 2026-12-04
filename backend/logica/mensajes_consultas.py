import base64
import json
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from backend.logica.paginacion import obtener_pagina
from backend.logica.mensajes_base import coleccion_mensajes, formatear_mensaje

def listar_mensajes(
    db: Any, user: dict, limit: int = 50, cursor: str | None = None,
    paginador=None,
) -> dict:
    pagina = (paginador or obtener_pagina)(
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
    paginador=None,
) -> dict:
    coleccion = coleccion_mensajes(db)
    if user_id:
        # El panel abre el tramo más reciente y solicita páginas anteriores al desplazarse.
        pagina = (paginador or obtener_pagina)(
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


