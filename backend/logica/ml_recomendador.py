"""Entrenamiento e inferencia ligera del recomendador de Elegan.

No ejecuta entrenamiento al arrancar FastAPI. El entrenamiento se lanza como tarea
operativa independiente y publica una versión completa mediante un único documento.
"""
from __future__ import annotations

import math
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any

FEATURES = ("bias", "sales", "engagement", "category_affinity", "price_fit", "freshness", "featured")
POSITIVE_EVENTS = {"recommendation_click", "like", "save", "share", "add_to_cart"}
NEGATIVE_EVENTS = {"recommendation_impression"}
VALID_ORDER_STATES = {"confirmado", "en_proceso", "enviado", "entregado"}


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


def construir_dataset(db: Any, limite: int = 100000) -> dict:
    """Crea etiquetas sin aceptar compras reportadas por el dispositivo."""
    now = datetime.now(timezone.utc)
    events = list(db["learning_events"].find(
        {"productId": {"$exists": True}, "receivedAt": {"$type": "date"}},
        {"eventId": 1, "eventType": 1, "userId": 1, "visitorIdHash": 1,
         "productId": 1, "sessionId": 1, "receivedAt": 1},
    ).sort("receivedAt", 1).limit(max(1000, min(200000, limite))))
    positive_keys = set()
    for event in events:
        if event.get("eventType") in POSITIVE_EVENTS:
            identity = _identity(event)
            if identity:
                positive_keys.add((identity, str(event["productId"]), event.get("sessionId")))
    products = {str(p["_id"]): p for p in db["products"].find(
        {"_id": {"$in": list({str(e["productId"]) for e in events})}},
        {"_id": 1, "category": 1, "price": 1, "createdAt": 1, "isFeatured": 1},
    )}
    sales, engagement = _global_stats(db)
    category_counts = defaultdict(Counter)
    user_prices = defaultdict(list)
    for event in events:
        identity = _identity(event)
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
        if label == 0 and (identity, product_id, event.get("sessionId")) in positive_keys:
            continue
        key = (event.get("eventId"), label)
        if key in seen:
            continue
        seen.add(key)
        reference = median(user_prices[identity]) if user_prices[identity] else 0.0
        vector = _features(product, sales, engagement, category_counts[identity], reference, now)
        rows.append({"features": vector, "label": label, "at": event["receivedAt"]})
    # Las compras solo se incorporan desde pedidos pagados/verificados o entregados.
    orders = db["orders"].find({
        "status": {"$in": list(VALID_ORDER_STATES)},
        "$or": [{"paymentMethod": "bank_transfer", "paymentStatus": "verified"},
                {"paymentMethod": "cash_on_delivery", "status": "entregado"}],
    }, {"userId": 1, "items.productId": 1, "createdAt": 1}).sort("createdAt", 1).limit(50000)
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
                "at": order.get("createdAt") or now})
    rows.sort(key=lambda row: row["at"])
    return {"rows": rows, "positive": sum(r["label"] == 1 for r in rows),
            "negative": sum(r["label"] == 0 for r in rows)}


def _sigmoid(value: float) -> float:
    value = max(-30.0, min(30.0, value))
    return 1.0 / (1.0 + math.exp(-value))


def _train(rows: list[dict], epochs: int = 350, learning_rate: float = 0.08) -> list[float]:
    weights = [0.0] * len(FEATURES)
    positives = max(1, sum(row["label"] == 1 for row in rows))
    negatives = max(1, sum(row["label"] == 0 for row in rows))
    for _ in range(epochs):
        gradients = [0.0] * len(weights)
        for row in rows:
            x, y = row["features"], row["label"]
            error = _sigmoid(sum(w*v for w, v in zip(weights, x))) - y
            class_weight = 0.5 / (positives if y else negatives)
            for index, value in enumerate(x):
                gradients[index] += error * value * class_weight
        weights = [w - learning_rate * g for w, g in zip(weights, gradients)]
    return weights


def _evaluate(weights: list[float], rows: list[dict]) -> dict:
    if not rows:
        return {"samples": 0, "accuracy": 0.0, "precision": 0.0, "recall": 0.0}
    tp = fp = fn = correct = 0
    for row in rows:
        predicted = _sigmoid(sum(w*v for w, v in zip(weights, row["features"]))) >= 0.5
        actual = row["label"] == 1
        correct += predicted == actual
        tp += predicted and actual
        fp += predicted and not actual
        fn += (not predicted) and actual
    return {"samples": len(rows), "accuracy": round(correct/len(rows), 4),
            "precision": round(tp/max(1, tp+fp), 4),
            "recall": round(tp/max(1, tp+fn), 4)}


def entrenar_y_publicar(db: Any, limite: int = 100000) -> dict:
    dataset = construir_dataset(db, limite)
    rows = dataset["rows"]
    if dataset["positive"] < 20 or dataset["negative"] < 20:
        return {"published": False, "reason": "INSUFFICIENT_LABELS",
                "positive": dataset["positive"], "negative": dataset["negative"]}
    split = max(1, min(len(rows)-1, int(len(rows)*0.8)))
    train_rows, test_rows = rows[:split], rows[split:]
    if len({r["label"] for r in train_rows}) < 2 or len({r["label"] for r in test_rows}) < 2:
        return {"published": False, "reason": "INVALID_TEMPORAL_SPLIT",
                "positive": dataset["positive"], "negative": dataset["negative"]}
    weights = _train(train_rows)
    metrics = _evaluate(weights, test_rows)
    if metrics["accuracy"] < 0.5 or metrics["precision"] <= 0:
        return {"published": False, "reason": "MODEL_QUALITY_GATE_FAILED",
                "metrics": metrics}
    version = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:8]
    document = {"_id": "active", "version": version, "features": list(FEATURES),
                "weights": weights, "metrics": metrics, "samples": len(rows),
                "positive": dataset["positive"], "negative": dataset["negative"],
                "trainedAt": datetime.now(timezone.utc), "active": True}
    db["ml_recommendation_models"].replace_one({"_id": "active"}, document, upsert=True)
    return {"published": True, "version": version, "metrics": metrics,
            "samples": len(rows), "positive": dataset["positive"], "negative": dataset["negative"]}


def reordenar_con_modelo(db: Any, products: list[dict], affinity: dict,
                         reference_prices: list[float], placement: str = "home") -> tuple[list[dict], str | None]:
    model = db["ml_recommendation_models"].find_one({"_id": "active", "active": True})
    if not model or len(model.get("weights", [])) != len(FEATURES):
        return products, None
    sales, engagement = _global_stats(db)
    reference = median(reference_prices) if reference_prices else 0.0
    now = datetime.now(timezone.utc)
    weights = model["weights"]
    scored = []
    for product in products:
        vector = _features(product, sales, engagement, affinity, reference, now)
        score = _sigmoid(sum(w*v for w, v in zip(weights, vector)))
        scored.append((score, product))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    ordered = [item for _, item in scored]
    day = now.strftime("%Y-%m-%d")
    categories = {str(item.get("category") or "") for item in ordered if item.get("category")}
    db["ml_recommendation_monitoring"].update_one(
        {"_id": day},
        {"$inc": {"requests": 1, "recommendedItems": len(ordered),
                  "categorySlots": len(categories)},
         "$setOnInsert": {"date": day, "modelVersion": str(model.get("version") or "unknown")},
         "$set": {"lastObservedAt": now}},
        upsert=True,
    )
    return ordered, str(model.get("version") or "unknown")
