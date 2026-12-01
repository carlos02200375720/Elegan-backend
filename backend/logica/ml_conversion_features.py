"""Características temporales compartidas por captura, entrenamiento e inferencia."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any

FEATURES_CONVERSION = (
    "bias", "position_normalized", "price_log", "price_fit",
    "category_affinity_log", "product_age_normalized", "featured",
    "placement_home", "placement_catalog", "placement_detail",
)
PESOS_HISTORIAL = {
    "like": 3, "save": 4, "share": 1,
    "add_to_cart": 5, "product_view": 2, "recommendation_click": 2, "purchase": 5,
}


def _utc(value: Any) -> datetime:
    if not isinstance(value, datetime):
        return datetime.now(timezone.utc)
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _number(value: Any) -> float:
    try:
        result = float(value or 0)
        return max(0.0, result) if math.isfinite(result) else 0.0
    except (TypeError, ValueError):
        return 0.0


def obtener_contexto_usuario_conversion(
    db: Any, user_id: str | None, visitor_hash: str | None,
    now: datetime, cache: dict | None = None,
    received_before: datetime | None = None,
) -> dict:
    """Solo usa interacciones ya recibidas y compras ya verificadas antes de now."""
    cache = cache if cache is not None else {}
    identity_key = "u:" + user_id if user_id else "v:" + str(visitor_hash or "")
    if identity_key == "v:":
        return {"reference_price": 0.0, "categories": {}}
    contexts = cache.setdefault("user_context", {})
    if identity_key in contexts:
        return contexts[identity_key]

    as_of = cache.get("context_as_of", now)
    received_limit = received_before or cache.get("received_before") or now
    cutoff = as_of - timedelta(days=180)
    if user_id and visitor_hash:
        identity_filter = {"$or": [{"userId": user_id}, {"visitorIdHash": visitor_hash}]}
    else:
        identity_filter = {"userId": user_id} if user_id else {"visitorIdHash": visitor_hash}
    history = list(db["learning_events"].find(
        {
            **identity_filter,
            "receivedAt": {"$gte": cutoff, "$lt": received_limit},
            "occurredAt": {"$lt": as_of},
            "productCategorySnapshot": {"$exists": True},
            "productPriceSnapshot": {"$exists": True},
            "eventType": {"$in": list(PESOS_HISTORIAL.keys() - {"purchase"})},
        },
        {"productCategorySnapshot": 1, "productPriceSnapshot": 1, "eventType": 1},
    ).sort("receivedAt", -1).limit(100))

    if user_id:
        orders = db["orders"].find(
            {
                "userId": user_id,
                "createdAt": {"$gte": cutoff, "$lt": as_of},
                "$or": [
                    {"paymentMethod": "bank_transfer", "paymentStatus": "verified",
                     "status": {"$in": ["confirmado", "en_proceso", "enviado", "entregado"]},
                     "paymentReviewedAt": {"$lt": as_of}},
                    {"paymentMethod": "cash_on_delivery", "paymentStatus": "cash_on_delivery",
                     "status": "entregado", "$or": [
                         {"deliveredAt": {"$lt": as_of}},
                         {"deliveredAt": {"$exists": False}, "updatedAt": {"$lt": as_of}},
                     ]},
                ],
            },
            {"items.categorySnapshot": 1, "items.priceDOP": 1},
        ).sort("createdAt", -1).limit(100)
        history.extend(
            {"productCategorySnapshot": item.get("categorySnapshot"),
             "productPriceSnapshot": item.get("priceDOP"), "eventType": "purchase"}
            for order in orders for item in order.get("items", [])
        )

    prices = [
        _number(row.get("productPriceSnapshot"))
        for row in history if _number(row.get("productPriceSnapshot")) > 0
    ]
    categories: dict[str, int] = {}
    for row in history:
        category = str(row.get("productCategorySnapshot") or "")
        if category:
            categories[category] = categories.get(category, 0) + PESOS_HISTORIAL.get(
                str(row.get("eventType") or ""), 1
            )
    context = {
        "reference_price": median(prices) if prices else 0.0,
        "categories": categories,
    }
    contexts[identity_key] = context
    return context


def construir_vector_conversion(
    product: dict, placement: str, position: int,
    category_affinity: float = 0, reference_price: float = 0,
    now: datetime | None = None,
) -> list[float]:
    now = _utc(now or datetime.now(timezone.utc))
    price = _number(product.get("price"))
    price_fit = 0.0 if reference_price <= 0 else max(
        0.0, 1.0 - min(1.0, abs(price - reference_price) / reference_price)
    )
    created = _utc(product.get("createdAt"))
    age_days = max(0.0, (now - created).total_seconds() / 86400)
    return [
        1.0,
        max(0.0, min(1.0, _number(position) / 30.0)),
        min(1.0, math.log1p(price) / 12.0),
        price_fit,
        min(1.0, math.log1p(_number(category_affinity)) / 5.0),
        max(0.0, 1.0 - min(1.0, age_days / 365.0)),
        1.0 if product.get("isFeatured") else 0.0,
        1.0 if placement == "home" else 0.0,
        1.0 if placement == "catalog" else 0.0,
        1.0 if placement == "detail" else 0.0,
    ]


def capturar_features_impresion(
    db: Any, event: dict, product: dict, now: datetime,
    cache: dict | None = None,
) -> list[float]:
    """Congela el contexto de usuario y producto en el instante de exposición."""
    user_id = str(event.get("userId") or "") or None
    visitor_hash = str(event.get("visitorIdHash") or "") or None
    context = obtener_contexto_usuario_conversion(
        db, user_id, visitor_hash, now, cache,
        received_before=cache.get("received_before") if cache else None,
    )
    # El modelo se entrena y se ejecuta con una posición neutral.
    # La posición real se conserva como metadato para auditorías y métricas
    # de ranking, pero no como característica: evita aprender el sesgo
    # del orden anterior y mantiene paridad entre entrenamiento e inferencia.
    category = str(product.get("category") or "")
    return construir_vector_conversion(
        product, str(event.get("placement") or "home"), 5,
        context["categories"].get(category, 0),
        context["reference_price"], now,
    )
