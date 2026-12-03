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
    "category_view": 4.0,
    "remove_from_cart": -5.0,
    "purchase_verified": 20.0,
}


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def registrar_senal_interes(
    db: Any, evento: dict, user_id: str | None, visitor_hash: str | None,
    producto: dict | None, ocurrido: datetime,
) -> None:
    """Proyecta una señal con clave determinista: repetirla nunca suma dos veces."""
    weight = WEIGHTS.get(str(evento.get("eventType") or ""), 0.0)
    if not weight:
        return
    source_id = str(evento.get("eventId") or evento.get("_id") or "").strip()
    if not source_id:
        raise ValueError("ML_SIGNAL_SOURCE_ID_REQUIRED")
    if not user_id and visitor_hash:
        linked = db["learning_identity_links"].find_one(
            {"visitorIdHash": visitor_hash}, {"_id": 1}
        )
        if linked:
            # Una sesión invitada posterior al inicio de sesión no modifica
            # el perfil anónimo que ya fue vinculado a una cuenta.
            return
    identity = "u:" + str(user_id) if user_id else (
        "v:" + str(visitor_hash) if visitor_hash else ""
    )
    if not identity:
        return
    identity_hash = _hash(identity)
    category = str((producto or {}).get("category") or evento.get("categoryId") or "").strip()
    product_id = str(evento.get("productId") or "").strip()
    signals = []
    if category:
        signals.append(("category", category))
    if product_id:
        signals.append(("product", product_id))
    now = datetime.now(timezone.utc)
    collection = db["ml_user_interest_signals"]
    for kind, value in signals:
        key = _hash(":".join((identity_hash, source_id, kind, value)))
        collection.update_one(
            {"_id": key},
            {"$setOnInsert": {
                "identityHash": identity_hash, "signalType": kind,
                "signalValue": value, "score": weight, "eventCount": 1,
                "sourceEventId": source_id, "lastEventAt": ocurrido,
                "createdAt": now, "updatedAt": now,
            }},
            upsert=True,
        )
    db["ml_user_interest_profiles"].update_one(
        {"_id": identity_hash},
        {"$setOnInsert": {"createdAt": now},
         "$max": {"lastEventAt": ocurrido},
         "$set": {"updatedAt": now, "identityType": "user" if user_id else "visitor"}},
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
        link = db["learning_identity_links"].find_one(
            {"visitorIdHash": visitor_hash}, {"userId": 1}
        )
        linked_user = str((link or {}).get("userId") or "")
        # Nunca mezclar el historial de un visitante vinculado a otra cuenta.
        if not linked_user or (user_id and linked_user == str(user_id)):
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
        if isinstance(last, datetime):
            # PyMongo puede devolver fechas naive (UTC por defecto) o aware.
            # Normalizamos ambas representaciones a UTC antes de restarlas.
            last_utc = (
                last.replace(tzinfo=timezone.utc)
                if last.tzinfo is None
                else last.astimezone(timezone.utc)
            )
            age_days = max(0.0, (now - last_utc).total_seconds() / 86400)
        else:
            age_days = 365.0
        decayed = float(signal.get("score") or 0.0) * math.exp(-age_days / 30.0)
        target = categories if signal.get("signalType") == "category" else products
        value = str(signal.get("signalValue") or "")
        if value:
            target[value] = target.get(value, 0.0) + decayed
    return categories, products
