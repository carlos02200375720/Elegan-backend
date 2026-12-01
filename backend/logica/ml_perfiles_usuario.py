"""Perfil de intereses individual actualizado con cada evento aceptado."""
from __future__ import annotations

import hashlib
import math
from datetime import datetime, timezone
from typing import Any

from pymongo import ASCENDING, DESCENDING

def inicializar_indices_perfiles_ml(db: Any) -> None:
    db["ml_user_interest_signals"].create_index(
        [("identityHash", ASCENDING), ("signalType", ASCENDING)],
        name="idx_ml_user_signals_identity_type",
    )
    db["ml_user_interest_signals"].create_index(
        [("identityHash", ASCENDING), ("lastEventAt", DESCENDING)],
        name="idx_ml_user_signals_recent",
    )
    db["ml_user_interest_profiles"].create_index(
        [("lastEventAt", DESCENDING)], name="idx_ml_user_profiles_last_event",
    )
    db["ml_user_interest_profiles"].create_index(
        [("identityType", ASCENDING)], name="idx_ml_user_profiles_identity_type",
    )


WEIGHTS = {
    "recommendation_click": 8.0,
    "add_to_cart": 10.0,
    "save": 8.0,
    "like": 7.0,
    "share": 3.0,
    "product_view": 2.0,
    "product_impression": 0.15,
    "recommendation_impression": 0.2,
    "remove_from_cart": -5.0,
    "purchase_verified": 20.0,
    "purchase_cancelled": -20.0,
}


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def registrar_senal_interes(
    db: Any, evento: dict, user_id: str | None, visitor_hash: str | None,
    producto: dict | None, ocurrido: datetime,
) -> None:
    """Actualiza señales individuales solo después de insertar el evento idempotente."""
    weight = WEIGHTS.get(str(evento.get("eventType") or ""), 0.0)
    if not weight:
        return
    identities = []
    if user_id:
        identities.append("u:" + str(user_id))
    elif visitor_hash:
        identities.append("v:" + str(visitor_hash))
    if not identities:
        return

    category = str(
        (producto or {}).get("category")
        or evento.get("categoryId")
        or ""
    ).strip()
    product_id = str(evento.get("productId") or "").strip()
    collection = db["ml_user_interest_signals"]
    now = datetime.now(timezone.utc)
    for identity in identities:
        identity_hash = _hash(identity)
        signals = []
        if category:
            signals.append(("category", category, weight))
        if product_id:
            signals.append(("product", product_id, weight))
        for kind, value, score in signals:
            key = _hash(f"{identity_hash}:{kind}:{value}")
            collection.update_one(
                {"_id": key},
                {
                    "$setOnInsert": {
                        "identityHash": identity_hash,
                        "signalType": kind,
                        "signalValue": value,
                        "createdAt": now,
                    },
                    "$inc": {"score": score, "eventCount": 1},
                    "$set": {"lastEventAt": ocurrido, "updatedAt": now},
                },
                upsert=True,
            )
        db["ml_user_interest_profiles"].update_one(
            {"_id": identity_hash},
            {
                "$setOnInsert": {"createdAt": now},
                "$inc": {"eventCount": 1, "weightedActivity": weight},
                "$set": {"lastEventAt": ocurrido, "updatedAt": now,
                         "identityType": "user" if user_id else "visitor"},
            },
            upsert=True,
        )


def obtener_senales_interes(
    db: Any, user_id: str | None, visitor_id: str | None,
) -> tuple[dict[str, float], dict[str, float]]:
    """Devuelve afinidad reciente por categoría y producto, sin exponer identidad."""
    identities = []
    if user_id:
        identities.append(_hash("u:" + str(user_id)))
    if visitor_id:
        visitor_hash = _hash(visitor_id)
        identities.append(_hash("v:" + visitor_hash))
    if not identities:
        return {}, {}

    now = datetime.now(timezone.utc)
    categories: dict[str, float] = {}
    products: dict[str, float] = {}
    for signal in db["ml_user_interest_signals"].find(
        {"identityHash": {"$in": identities}},
        {"signalType": 1, "signalValue": 1, "score": 1, "lastEventAt": 1},
    ).sort("lastEventAt", DESCENDING).limit(5000):
        last = signal.get("lastEventAt")
        age_days = max(0.0, (now - last).total_seconds() / 86400) if isinstance(last, datetime) else 365.0
        decayed = float(signal.get("score") or 0.0) * math.exp(-age_days / 30.0)
        target = categories if signal.get("signalType") == "category" else products
        value = str(signal.get("signalValue") or "")
        if value:
            target[value] = target.get(value, 0.0) + decayed
    return categories, products
