"""Construcción temporal y reproducible del dataset de recomendaciones."""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any

from backend.logica.ml_fuentes import (
    obtener_eventos_compra_recomendacion, obtener_eventos_interacciones,
    obtener_pedidos_verificados,
)

FEATURES = (
    "bias", "sales", "engagement", "category_affinity", "price_fit",
    "freshness", "featured", "placement_home", "placement_catalog",
    "placement_detail",
)
POSITIVE_EVENTS = {
    "recommendation_click", "product_view", "like", "save", "share",
}
ATTRIBUTION_WINDOW_DAYS = 7
HISTORY_EVENTS = POSITIVE_EVENTS | {"add_to_cart"}


def _utc(value: Any) -> datetime:
    if not isinstance(value, datetime):
        return datetime.min.replace(tzinfo=timezone.utc)
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _es_impresion_madura(occurred_at: datetime, now: datetime) -> bool:
    return occurred_at <= now - timedelta(days=ATTRIBUTION_WINDOW_DAYS)


def _identity(event: dict, links: dict | None = None) -> str | None:
    if event.get("userId"):
        return "u:" + str(event["userId"])
    visitor_hash = str(event.get("visitorIdHash") or "")
    if visitor_hash and links and visitor_hash in links:
        return "u:" + links[visitor_hash]
    return "v:" + visitor_hash if visitor_hash else None


def _features(
    product: dict, sales: dict, engagement: dict, affinity: dict,
    reference_price: float, now: datetime, placement: str = "home",
) -> list[float]:
    product_id = str(product.get("_id") or product.get("productId") or "")
    category = str(product.get("category") or "")
    try:
        price = max(0.0, float(product.get("price") or 0))
    except (TypeError, ValueError):
        price = 0.0
    fit = 0.0 if reference_price <= 0 else max(
        0.0, 1.0 - min(1.0, abs(price - reference_price) / reference_price)
    )
    created = product.get("createdAt")
    age = max(0.0, (now - _utc(created)).total_seconds() / 86400) if isinstance(created, datetime) else 365.0
    return [
        1.0, math.log1p(max(0, sales.get(product_id, 0))),
        math.log1p(max(0, engagement.get(product_id, 0))),
        __import__("math").log1p(max(0, affinity.get(category, 0))),
        fit, max(0.0, 1.0 - age / 90.0),
        1.0 if product.get("isFeatured") else 0.0,
        1.0 if placement == "home" else 0.0,
        1.0 if placement == "catalog" else 0.0,
        1.0 if placement == "detail" else 0.0,
    ]


def _product_id(item: dict) -> str:
    return str(item.get("productId") or item.get("_id") or "").strip()


def _producto_compra_historico(producto: dict, item: dict) -> dict:
    """Prioriza los snapshots del pedido sobre los datos actuales del catálogo."""
    historico = dict(producto)
    categoria = item.get("categorySnapshot")
    if isinstance(categoria, str):
        historico["category"] = categoria
    precio = item.get("priceDOP")
    if (
        isinstance(precio, (int, float))
        and not isinstance(precio, bool)
        and math.isfinite(float(precio))
        and precio >= 0
    ):
        historico["price"] = precio
    return historico


def _global_stats(db: Any) -> tuple[dict, dict]:
    """Lee agregados comerciales existentes para puntuar candidatos en inferencia."""
    metrics = db["recommendation_metrics"].find_one({"_id": "global"}) or {}
    sales = metrics.get("sales", {})
    engagement = {}
    for field, weight in (
        ("likes", 1.0), ("saves", 1.5), ("shares", 0.5), ("views", 0.25)
    ):
        for product_id, count in metrics.get(field, {}).items():
            engagement[str(product_id)] = (
                engagement.get(str(product_id), 0.0) + weight * int(count or 0)
            )
    return sales, engagement


def construir_dataset(db: Any, limite: int = 100000) -> dict:
    """Genera ejemplos con características calculadas solo desde el pasado."""
    limite_eventos = max(1000, min(200000, int(limite)))
    events = list(db["learning_events"].find(
        {"productId": {"$exists": True}, "receivedAt": {"$type": "date"}},
        {"eventId": 1, "eventType": 1, "userId": 1, "visitorIdHash": 1,
         "productId": 1, "sessionId": 1, "receivedAt": 1, "occurredAt": 1, "placement": 1,
         "impressionId": 1, "recommendationRequestId": 1,
         "conversionFeatures": 1, "conversionFeatureSchemaVersion": 1,
         "productCategorySnapshot": 1, "productPriceSnapshot": 1,
         "productFeaturedSnapshot": 1, "productCreatedAtSnapshot": 1},
    ).sort("receivedAt", -1).limit(limite_eventos))
    eventos_aprendizaje_truncados = len(events) >= limite_eventos
    events.extend(obtener_eventos_interacciones(db, max(1000, min(50000, limite_eventos // 5))))
    events.sort(key=lambda event: _utc(event.get("receivedAt")))

    visitor_hashes = list({
        str(event["visitorIdHash"]) for event in events if event.get("visitorIdHash")
    })
    links = {
        str(link["visitorIdHash"]): str(link["userId"])
        for link in db["learning_identity_links"].find(
            {"visitorIdHash": {"$in": visitor_hashes}},
            {"visitorIdHash": 1, "userId": 1},
        ) if link.get("userId")
    }
    clicked_impressions = {
        str(event.get("impressionId"))
        for event in events
        if event.get("eventType") == "recommendation_click" and event.get("impressionId")
    }
    dataset_now = datetime.now(timezone.utc)
    orders = obtener_pedidos_verificados(db)
    purchase_events = obtener_eventos_compra_recomendacion(db, limite=limite_eventos)
    from backend.logica.ml_atribucion import construir_ejemplos_conversion
    compras_recomendacion_truncadas = len(purchase_events) >= limite_eventos
    fuentes_conversion_completas = (
        not eventos_aprendizaje_truncados and not compras_recomendacion_truncadas
    )
    conversion = construir_ejemplos_conversion(
        events, purchase_events, links, dataset_now,
        permitir_negativos=fuentes_conversion_completas,
    )
    signal_counts = {
        "recommendationClicks": 0, "productViews": 0, "likes": 0,
        "saves": 0, "shares": 0, "addToCart": 0, "verifiedPurchaseUnits": 0,
    }
    product_ids = {_product_id(event) for event in events if _product_id(event)}
    for order in orders:
        product_ids.update(_product_id(item) for item in order.get("items", []) if _product_id(item))
    # El dataset debe poder aprender también de productos que ya se agotaron
    # o fueron despublicados: excluirlos aquí sesga el histórico hacia el
    # catálogo vigente. La disponibilidad/stock se aplica al servir candidatos,
    # no al reconstruir señales históricas.
    products = {
        str(product["_id"]): product
        for product in db["products"].find(
            {"_id": {"$in": list(product_ids)}},
            {"_id": 1, "category": 1, "price": 1, "createdAt": 1, "isFeatured": 1},
        )
    }

    timeline = []
    for event in events:
        event["_identity"] = _identity(event, links)
        event["_time"] = _utc(event.get("occurredAt") or event.get("receivedAt"))
        timeline.append((event["_time"], 0, event))
    for order in orders:
        timeline.append((_utc(order.get("createdAt")), 1, order))
    timeline.sort(key=lambda row: (row[0], row[1]))

    sales: Counter[str] = Counter()
    engagement: Counter[str] = Counter()
    user_categories: dict[str, Counter] = defaultdict(Counter)
    user_prices: dict[str, list[float]] = defaultdict(list)
    rows = []
    seen = set()
    for occurred_at, kind_order, record in timeline:
        if kind_order == 0:
            event = record
            identity = event.get("_identity")
            product_id = _product_id(event)
            product = products.get(product_id)
            kind = event.get("eventType")
            if not identity or not product:
                continue
            # No reconstruir características históricas con el precio,
            # categoría o promoción actuales: eso introduce fuga temporal.
            # Los eventos antiguos sin snapshot se conservan en MongoDB,
            # pero no contaminan el dataset de entrenamiento.
            if (
                "productCategorySnapshot" not in event
                or "productPriceSnapshot" not in event
            ):
                continue
            product = {
                **product,
                "category": str(event.get("productCategorySnapshot") or ""),
                "price": event.get("productPriceSnapshot"),
                "isFeatured": bool(event.get("productFeaturedSnapshot")),
                "createdAt": event.get("productCreatedAtSnapshot"),
            }
            signal_key = {
                "recommendation_click": "recommendationClicks",
                "product_view": "productViews", "like": "likes",
                "save": "saves", "share": "shares", "add_to_cart": "addToCart",
            }.get(kind)
            if signal_key:
                signal_counts[signal_key] += 1
            label = 1 if kind in POSITIVE_EVENTS else None
            impression_id = str(event.get("impressionId") or "")
            if kind == "recommendation_impression" and impression_id:
                mature = _es_impresion_madura(event["_time"], dataset_now)
                label = 0 if mature and impression_id not in clicked_impressions else None
            if label is not None:
                key = (
                    ("impression", impression_id) if label == 0
                    else ("event", str(event.get("eventId") or f"{identity}:{product_id}:{kind}"))
                )
                if key not in seen:
                    seen.add(key)
                    prices = user_prices[identity]
                    reference = median(prices) if prices else 0.0
                    rows.append({
                        "features": _features(
                            product, sales, engagement, user_categories[identity],
                            reference, occurred_at, str(event.get("placement") or "home"),
                        ),
                        "label": label, "at": occurred_at, "productId": product_id,
                        "category": str(product.get("category") or ""),
                        "identity": identity,
                        "impressionId": impression_id or None,
                    })
            if kind in HISTORY_EVENTS:
                engagement[product_id] += {
                    "recommendation_click": 2.0, "product_view": 0.5,
                    "like": 1.0, "save": 1.5, "share": 0.5, "add_to_cart": 3.0,
                }.get(kind, 0.0)
                category = str(product.get("category") or "")
                if category:
                    user_categories[identity][category] += 1
                try:
                    price = float(product.get("price") or 0)
                    if price > 0:
                        user_prices[identity].append(price)
                except (TypeError, ValueError):
                    pass
        else:
            order = record
            identity = "u:" + str(order.get("userId") or "")
            if identity == "u:":
                continue
            for item in order.get("items", []):
                product_id = _product_id(item)
                product = products.get(product_id)
                if not product:
                    continue
                key = ("order", str(order.get("_id")), product_id)
                if key in seen:
                    continue
                seen.add(key)
                signal_counts["verifiedPurchaseUnits"] += max(1, int(item.get("quantity") or 1))
                sales[product_id] += max(1, int(item.get("quantity") or 1))
                producto_historico = _producto_compra_historico(product, item)
                category = str(producto_historico.get("category") or "")
                if category:
                    user_categories[identity][category] += 1
                try:
                    price = float(producto_historico.get("price") or 0)
                    if price > 0:
                        user_prices[identity].append(price)
                except (TypeError, ValueError):
                    pass

    conversion_rows = [
        row for row in conversion.get("rows", [])
        if row.get("productId") and isinstance(row.get("features"), list)
    ]

    rows.sort(key=lambda row: _utc(row["at"]))
    for row in rows:
        row.pop("identity", None)
        row.pop("impressionId", None)
    return {
        "rows": rows,
        "positive": sum(row["label"] == 1 for row in rows),
        "negative": sum(row["label"] == 0 for row in rows),
        "catalogCount": db["products"].count_documents({"isActive": True, "stock": {"$gt": 0}}),
        "negativeSource": "mature_recommendation_impression_without_click",
        "attributionWindowDays": ATTRIBUTION_WINDOW_DAYS,
        "objective": "interest",
        "signalCounts": signal_counts,
        "verifiedPurchaseEventCount": sum(
            event.get("eventType") == "purchase_verified" for event in purchase_events
        ),
        "cancelledPurchaseEventCount": sum(
            event.get("eventType") == "purchase_cancelled" for event in purchase_events
        ),
        "purchaseEventSource": "recommendation_events",
        "conversionRows": conversion_rows,
        "conversionExposureCount": conversion["exposureCount"],
        "conversionPositiveCount": conversion["positiveCount"],
        "conversionNegativeCount": conversion["negativeCount"],
        "conversionAttributionValidCount": conversion["attributedPurchaseCount"],
        "conversionNegativeLabelsComplete": conversion["negativeLabelsComplete"] and fuentes_conversion_completas,
        "conversionFeatureCoverageComplete": conversion["featureCoverageComplete"],
        "conversionFeaturelessExposureCount": conversion["featurelessExposureCount"],
        "conversionSourcesComplete": fuentes_conversion_completas,
        "conversionTrainingReady": False,
        "conversionTrainingReason": (
            "INCOMPLETE_CONVERSION_FEATURE_COVERAGE"
            if not conversion["featureCoverageComplete"]
            else "DEDICATED_CONVERSION_MODEL_REQUIRES_EVALUATION"
            if conversion["positiveCount"] and conversion["negativeCount"]
            else "INSUFFICIENT_ATTRIBUTED_CONVERSION_EXAMPLES"
        ),
        "featuresAreTemporal": True,
    }
