import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from backend.logica.mensajes_base import _fecha_expiracion, coleccion_mensajes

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
