"""Outbox persistente para recuperar proyecciones de perfiles ML."""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone
from typing import Any

from pymongo import ASCENDING

from backend.logica.ml_perfiles_usuario import registrar_senal_interes

logger = logging.getLogger("elegan.ml.projection_recovery")
QUEUE = "ml_profile_projection_queue"


def inicializar_indices_cola_perfiles_ml(db: Any) -> None:
    db[QUEUE].create_index(
        [("status", ASCENDING), ("createdAt", ASCENDING)],
        name="idx_ml_profile_queue_status_created",
    )
    db[QUEUE].create_index(
        "appliedAt", expireAfterSeconds=604800, sparse=True,
        name="ttl_ml_profile_queue_applied_7d",
    )


def encolar_proyeccion_perfil(
    db: Any, source_collection: str, source_field: str, source_id: str,
) -> str:
    queue_id = hashlib.sha256(
        f"{source_collection}:{source_field}:{source_id}".encode("utf-8")
    ).hexdigest()
    now = datetime.now(timezone.utc)
    db[QUEUE].update_one(
        {"_id": queue_id},
        {"$setOnInsert": {
            "sourceCollection": source_collection,
            "sourceField": source_field,
            "sourceId": source_id,
            "status": "pending",
            "attempts": 0,
            "createdAt": now,
        }},
        upsert=True,
    )
    return queue_id


def marcar_proyeccion_aplicada(db: Any, queue_id: str) -> None:
    db[QUEUE].update_one(
        {"_id": queue_id},
        {"$set": {"status": "applied", "appliedAt": datetime.now(timezone.utc)}},
    )


def procesar_cola_proyecciones_perfiles(db: Any, limite: int = 5000) -> dict:
    """Procesa pendientes en lotes; cada proyección admite reintentos sin duplicar señales."""
    limite = max(1, min(int(limite), 10000))
    pendientes = list(db[QUEUE].find(
        {"status": "pending"},
    ).sort("createdAt", ASCENDING).limit(limite))
    aplicados = fallidos = inexistentes = 0

    for queued in pendientes:
        try:
            source = db[queued["sourceCollection"]].find_one(
                {queued["sourceField"]: queued["sourceId"]}
            )
            if source is None:
                attempts = int(queued.get("attempts") or 0) + 1
                db[QUEUE].update_one(
                    {"_id": queued["_id"]},
                    {"$inc": {"attempts": 1},
                     "$set": {"lastAttemptAt": datetime.now(timezone.utc),
                              "status": "orphaned" if attempts >= 5 else "pending"}},
                )
                inexistentes += 1
                continue

            if queued["sourceCollection"] == "learning_events":
                category = source.get("productCategorySnapshot") or source.get("categoryId")
                product = {"category": category} if category else None
                registrar_senal_interes(
                    db, source, source.get("userId"), source.get("visitorIdHash"),
                    product, source.get("occurredAt") or source.get("receivedAt"),
                )
            elif queued["sourceCollection"] == "recommendation_events":
                product = db["products"].find_one(
                    {"_id": source.get("productId")}, {"category": 1}
                ) or {}
                registrar_senal_interes(
                    db, source, source.get("userId"), None, product,
                    source.get("occurredAt") or source.get("recordedAt"),
                )
            else:
                raise ValueError("UNSUPPORTED_ML_PROFILE_SOURCE")

            marcar_proyeccion_aplicada(db, queued["_id"])
            aplicados += 1
        except Exception as exc:
            attempts = int(queued.get("attempts") or 0) + 1
            db[QUEUE].update_one(
                {"_id": queued["_id"]},
                {"$inc": {"attempts": 1},
                 "$set": {
                     "lastAttemptAt": datetime.now(timezone.utc),
                     "lastErrorType": type(exc).__name__,
                     "status": "dead_letter" if attempts >= 50 else "pending",
                 }},
            )
            fallidos += 1
            logger.exception("Falló la proyección ML de cola %s.", queued.get("_id"))

    return {
        "scanned": len(pendientes),
        "applied": aplicados,
        "failed": fallidos,
        "missingSource": inexistentes,
        "pending": db[QUEUE].count_documents({"status": "pending"}),
        "deadLetter": db[QUEUE].count_documents({"status": "dead_letter"}),
        "orphaned": db[QUEUE].count_documents({"status": "orphaned"}),
    }
