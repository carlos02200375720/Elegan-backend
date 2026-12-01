"""Reparación idempotente de perfiles individuales desde los eventos fuente."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.logica.ml_perfiles_usuario import registrar_senal_interes

logger = logging.getLogger("elegan.ml.projection_recovery")


def recuperar_proyecciones_perfiles(db: Any, limite: int = 20000) -> dict:
    """Reaplica eventos recientes; las claves deterministas impiden duplicar puntajes."""
    desde = datetime.now(timezone.utc) - timedelta(days=90)
    maximo = max(100, min(int(limite), 50000))
    proyectados = fallidos = 0

    eventos = db["learning_events"].find(
        {
            "receivedAt": {"$gte": desde},
            "eventType": {"$in": [
                "recommendation_click", "add_to_cart", "save", "like", "share",
                "product_view", "product_impression", "recommendation_impression",
                "remove_from_cart",
            ]},
            "eventId": {"$type": "string"},
        },
        {
            "eventId": 1, "eventType": 1, "userId": 1, "visitorIdHash": 1,
            "productId": 1, "productCategorySnapshot": 1, "categoryId": 1,
            "occurredAt": 1,
        },
    ).sort("receivedAt", -1).limit(maximo)

    for event in eventos:
        try:
            category = event.get("productCategorySnapshot") or event.get("categoryId")
            registrar_senal_interes(
                db, event, event.get("userId"), event.get("visitorIdHash"),
                {"category": category} if category else None,
                event.get("occurredAt") or event.get("receivedAt"),
            )
            proyectados += 1
        except Exception:
            fallidos += 1
            logger.exception("No se pudo reconstruir perfil desde evento %s.", event.get("eventId"))

    compras = db["recommendation_events"].find(
        {
            "recordedAt": {"$gte": desde},
            "eventType": {"$in": ["purchase_verified", "purchase_cancelled"]},
            "userId": {"$type": "string"},
            "productId": {"$type": "string"},
        },
        {
            "_id": 1, "eventType": 1, "userId": 1, "productId": 1,
            "occurredAt": 1,
        },
    ).sort("recordedAt", -1).limit(maximo)

    for event in compras:
        try:
            product = db["products"].find_one(
                {"_id": event["productId"]}, {"category": 1}
            ) or {}
            registrar_senal_interes(
                db,
                {"_id": event["_id"], "eventType": event["eventType"],
                 "productId": event["productId"]},
                event["userId"], None, product,
                event.get("occurredAt") or event.get("recordedAt"),
            )
            proyectados += 1
        except Exception:
            fallidos += 1
            logger.exception("No se pudo reconstruir perfil desde compra %s.", event.get("_id"))

    return {
        "scanned": proyectados + fallidos,
        "replayed": proyectados,
        "failed": fallidos,
        "windowDays": 90,
    }
