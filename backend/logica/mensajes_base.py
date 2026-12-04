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


