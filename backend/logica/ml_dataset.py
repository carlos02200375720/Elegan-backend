"""Entrenamiento e inferencia ligera del recomendador de Elegan.

No ejecuta entrenamiento al arrancar FastAPI. El entrenamiento se lanza como tarea
operativa independiente y publica una versión completa mediante un único documento.
"""
from __future__ import annotations

import hashlib
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from statistics import median
from typing import Any

FEATURES = ("bias", "sales", "engagement", "category_affinity", "price_fit", "freshness", "featured")
POSITIVE_EVENTS = {"recommendation_click", "product_view", "like", "save", "share", "add_to_cart"}
NEGATIVE_EVENTS = {"recommendation_impression"}
VALID_ORDER_STATES = {"confirmado", "en_proceso", "enviado", "entregado"}


def _utc(value: Any) -> datetime:
    if not isinstance(value, datetime):
        return datetime.now(timezone.utc)
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _identity(event: dict, links: dict | None = None) -> str | None:
    if event.get("userId"):
        return "u:" + str(event["userId"])
    visitor_hash = str(event.get("visitorIdHash") or "")
    if visitor_hash and links and visitor_hash in links:
        return "u:" + links[visitor_hash]
    return "v:" + visitor_hash if visitor_hash else None


def _features(product: dict, sales: dict, engagement: dict, affinity: dict,
              reference_price: float, now: datetime) -> list[float]:
    product_id = str(product.get("_id") or product.get("productId") or "")
    category = str(product.get("category") or "")
    try:
        price = max(0.0, float(product.get("price") or 0))
    except (TypeError, ValueError):
        price = 0.0
    fit = 0.0 if reference_price <= 0 else max(0.0, 1.0 - min(1.0, abs(price-reference_price)/reference_price))
    created = product.get("createdAt")
    if isinstance(created, datetime):
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        age = max(0.0, (now-created).total_seconds()/86400)
    else:
        age = 365.0
    return [1.0, math.log1p(max(0, sales.get(product_id, 0))),
            math.log1p(max(0, engagement.get(product_id, 0))),
            math.log1p(max(0, affinity.get(category, 0))), fit,
            max(0.0, 1.0-age/90.0), 1.0 if product.get("isFeatured") else 0.0]


def _global_stats(db: Any) -> tuple[dict, dict]:
    metrics = db["recommendation_metrics"].find_one({"_id": "global"}) or {}
    sales = metrics.get("sales", {})
    engagement = {}
    for field, weight in (("likes", 1.0), ("saves", 1.5), ("shares", 0.5), ("views", 0.25)):
        for product_id, count in metrics.get(field, {}).items():
            engagement[str(product_id)] = engagement.get(str(product_id), 0.0) + weight * int(count or 0)
    return sales, engagement


def _eventos_interacciones(db: Any, limite: int) -> list[dict]:
    """Adapta interacciones comerciales existentes al formato común del dataset."""
    fuentes = (
        ("likes", "like"),
        ("guardadas", "save"),
        ("publication_shares", "share"),
        ("cart", "add_to_cart"),
        ("product_views", "product_view"),
    )
    eventos = []
    for coleccion, tipo in fuentes:
        cursor = db[coleccion].find(
            {"productId": {"$exists": True}},
            {"userId": 1, "visitorId": 1, "visitorIdHash": 1,
             "productId": 1, "createdAt": 1, "updatedAt": 1},
        ).sort("createdAt", -1).limit(limite)
        for row in cursor:
            visitor_hash = row.get("visitorIdHash")
            if not visitor_hash and row.get("visitorId"):
                visitor_hash = hashlib.sha256(
                    str(row["visitorId"]).encode("utf-8")
                ).hexdigest()
            eventos.append({
                "eventId": f"{coleccion}:{row['_id']}",
                "eventType": tipo,
                "userId": row.get("userId"),
                "visitorIdHash": visitor_hash,
                "productId": str(row.get("productId") or ""),
                "sessionId": None,
                "receivedAt": row.get("createdAt") or row.get("updatedAt") or datetime.now(timezone.utc),
            })
    return eventos


def construir_dataset(db: Any, limite: int = 100000) -> dict:
    """Crea etiquetas sin aceptar compras reportadas por el dispositivo."""
    now = datetime.now(timezone.utc)
    events = list(db["learning_events"].find(
        {"productId": {"$exists": True}, "receivedAt": {"$type": "date"}},
        {"eventId": 1, "eventType": 1, "userId": 1, "visitorIdHash": 1,
         "productId": 1, "sessionId": 1, "receivedAt": 1},
    ).sort("receivedAt", 1).limit(max(1000, min(200000, limite))))
    events.extend(_eventos_interacciones(db, max(1000, min(50000, limite // 5))))
    events = [event for event in events if event.get("receivedAt") is None or isinstance(event.get("receivedAt"), datetime)]
    events.sort(key=lambda event: _utc(event.get("receivedAt")))
    visitor_hashes = list({
        str(event["visitorIdHash"]) for event in events if event.get("visitorIdHash")
    })
    links = {
        str(link["visitorIdHash"]): str(link["userId"])
        for link in db["learning_identity_links"].find(
            {"visitorIdHash": {"$in": visitor_hashes}},
            {"visitorIdHash": 1, "userId": 1},
        )
        if link.get("userId")
    }
    positive_keys = set()
    for event in events:
        if event.get("eventType") in POSITIVE_EVENTS:
            identity = _identity(event, links)
            if identity:
                positive_keys.add((identity, str(event["productId"]), event.get("sessionId")))
    product_ids = {str(event["productId"]) for event in events if event.get("productId")}
    for order in orders:
        product_ids.update(
            str(item.get("productId")) for item in order.get("items", [])
            if item.get("productId")
        )
    products = {str(p["_id"]): p for p in db["products"].find(
        {"_id": {"$in": list(product_ids)}},
        {"_id": 1, "category": 1, "price": 1, "createdAt": 1, "isFeatured": 1},
    )}
    sales, engagement = _global_stats(db)
    category_counts = defaultdict(Counter)
    user_prices = defaultdict(list)
    for event in events:
        identity = _identity(event, links)
        product = products.get(str(event["productId"]))
        if identity and product and event.get("eventType") in POSITIVE_EVENTS:
            category_counts[identity][str(product.get("category") or "")] += 1
            try:
                price = float(product.get("price") or 0)
            except (TypeError, ValueError):
                price = 0.0
            if price > 0:
                user_prices[identity].append(price)
    rows = []
    seen = set()
    for event in events:
        identity = _identity(event, links)
        product_id = str(event.get("productId") or "")
        product = products.get(product_id)
        if not identity or not product:
            continue
        kind = event.get("eventType")
        label = 1 if kind in POSITIVE_EVENTS else 0 if kind in NEGATIVE_EVENTS else None
        if label is None:
            continue
        if label == 0 and (
            (identity, product_id, event.get("sessionId")) in positive_keys
            or (identity, product_id, None) in positive_keys
        ):
            continue
        key = (identity, product_id, kind) if label == 1 else (event.get("eventId"), label)
        if key in seen:
            continue
        seen.add(key)
        reference = median(user_prices[identity]) if user_prices[identity] else 0.0
        vector = _features(product, sales, engagement, category_counts[identity], reference, now)
        rows.append({"features": vector, "label": label, "at": event["receivedAt"]})
    for order in orders:
        identity = "u:" + str(order.get("userId") or "")
        if identity == "u:":
            continue
        for item in order.get("items", []):
            product_id = str(item.get("productId") or "")
            product = products.get(product_id)
            if not product:
                continue
            key = ("order:" + str(order.get("_id")) + ":" + product_id, 1)
            if key in seen:
                continue
            seen.add(key)
            reference = median(user_prices[identity]) if user_prices[identity] else 0.0
            rows.append({"features": _features(product, sales, engagement,
                category_counts[identity], reference, now), "label": 1,
                "at": _utc(order.get("createdAt"))})
    rows.sort(key=lambda row: _utc(row["at"]))
    return {"rows": rows, "positive": sum(r["label"] == 1 for r in rows),
            "negative": sum(r["label"] == 0 for r in rows)}


