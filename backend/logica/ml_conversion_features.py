"""Características de conversión con paridad entre captura, entrenamiento e inferencia."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any

FEATURES_CONVERSION = (
    "bias", "position_normalized", "price_log", "price_fit",
    "sales_log", "engagement_log", "category_affinity_log",
    "product_age_normalized", "featured",
    "placement_home", "placement_catalog", "placement_detail",
)


def _utc(value: Any) -> datetime:
    if not isinstance(value, datetime):
        return datetime.now(timezone.utc)
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _number(value: Any) -> float:
    try:
        return max(0.0, float(value or 0))
    except (TypeError, ValueError):
        return 0.0


def construir_vector_conversion(
    product: dict, placement: str, position: int, sales: float = 0,
    engagement: float = 0, category_affinity: float = 0,
    reference_price: float = 0, now: datetime | None = None,
) -> list[float]:
    now = _utc(now or datetime.now(timezone.utc))
    price = _number(product.get("price"))
    fit = 0.0 if reference_price <= 0 else max(
        0.0, 1.0 - min(1.0, abs(price - reference_price) / reference_price)
    )
    created = _utc(product.get("createdAt"))
    age_days = max(0.0, (now - created).total_seconds() / 86400)
    return [
        1.0,
        max(0.0, min(1.0, _number(position) / 30.0)),
        min(1.0, math.log1p(price) / 12.0),
        fit,
        min(1.0, math.log1p(_number(sales)) / 10.0),
        min(1.0, math.log1p(_number(engagement)) / 10.0),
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
    """Congela señales de producto y usuario; reutiliza lecturas dentro del lote."""
    cache = cache if cache is not None else {}
    product_id = str(product.get("_id") or event.get("productId") or "")
    product_metrics = cache.setdefault("product_metrics", {})
    if product_id not in product_metrics:
        projection = {
            f"{field}.{product_id}": 1
            for field in ("sales", "likes", "saves", "shares", "views")
        }
        product_metrics[product_id] = db["recommendation_metrics"].find_one(
            {"_id": "global"}, projection
        ) or {}
    metrics = product_metrics[product_id]
    sales = _number((metrics.get("sales") or {}).get(product_id))
    engagement = sum(
        _number((metrics.get(field) or {}).get(product_id)) * weight
        for field, weight in (("likes", 1.0), ("saves", 1.5), ("shares", 0.5), ("views", 0.25))
    )
    category = str(product.get("category") or "")
    affinity = 0.0
    reference_price = 0.0
    user_id = str(event.get("userId") or "")
    visitor_hash = str(event.get("visitorIdHash") or "")
    identity_key = "u:" + user_id if user_id else "v:" + visitor_hash
    user_context = cache.setdefault("user_context", {})
    if identity_key != "v:":
        if identity_key not in user_context:
            cutoff = now - timedelta(days=180)
            identity_filter = {"userId": user_id} if user_id else {"visitorIdHash": visitor_hash}
            history = list(db["learning_events"].find(
                {**identity_filter, "receivedAt": {"$gte": cutoff},
                 "productId": {"$exists": True}},
                {"productId": 1, "eventType": 1},
            ).sort("receivedAt", -1).limit(100))
            if user_id:
                orders = db["orders"].find(
                    {
                        "userId": user_id,
                        "createdAt": {"$gte": cutoff},
                        "$or": [
                            {"paymentMethod": "bank_transfer", "paymentStatus": "verified"},
                            {"paymentMethod": "cash_on_delivery", "status": "entregado"},
                        ],
                    },
                    {"items.productId": 1},
                ).sort("createdAt", -1).limit(100)
                history.extend(
                    {"productId": item.get("productId"), "eventType": "purchase"}
                    for order in orders for item in order.get("items", [])
                )
            ids = list({str(row.get("productId")) for row in history if row.get("productId")})
            prior = list(db["products"].find(
                {"_id": {"$in": ids}},
                {"category": 1, "price": 1},
            )) if ids else []
            products_by_id = {str(row["_id"]): row for row in prior}
            prices = [
                _number(products_by_id[str(row["productId"])].get("price"))
                for row in history
                if str(row.get("productId")) in products_by_id
                and _number(products_by_id[str(row["productId"])].get("price")) > 0
            ]
            weights = {
                "like": 3, "save": 4, "share": 1,
                "add_to_cart": 5, "product_view": 2, "purchase": 5,
            }
            categories: dict[str, int] = {}
            for row in history:
                product_row = products_by_id.get(str(row.get("productId") or ""))
                prior_category = str((product_row or {}).get("category") or "")
                if prior_category:
                    categories[prior_category] = categories.get(prior_category, 0) + weights.get(
                        str(row.get("eventType") or ""), 1
                    )
            user_context[identity_key] = {
                "reference_price": median(prices) if prices else 0.0,
                "categories": categories,
            }
        reference_price = user_context[identity_key]["reference_price"]
        affinity = user_context[identity_key]["categories"].get(category, 0)
    try:
        position = max(0, min(30, int(event.get("position") or 0)))
    except (TypeError, ValueError):
        position = 0
    return construir_vector_conversion(
        product, str(event.get("placement") or "home"), position,
        sales, engagement, affinity, reference_price, now,
    )
