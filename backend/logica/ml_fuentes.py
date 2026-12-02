"""Lectura acotada de señales comerciales para el dataset de ML."""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

VALID_ORDER_STATES = {"confirmado", "en_proceso", "enviado", "entregado"}


def obtener_eventos_interacciones(db: Any, limite: int) -> list[dict]:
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


def obtener_pedidos_verificados(db: Any, limite: int = 50000) -> list[dict]:
    return list(db["orders"].find({
        "status": {"$in": list(VALID_ORDER_STATES)},
        "$or": [
            {"paymentMethod": "bank_transfer", "paymentStatus": "verified"},
            {"paymentMethod": "cash_on_delivery", "status": "entregado"},
        ],
    }, {"userId": 1, "items.productId": 1, "items.categorySnapshot": 1, "items.priceDOP": 1, "createdAt": 1}
    ).sort("createdAt", 1).limit(limite))


def obtener_eventos_compra_recomendacion(db: Any, limite: int = 50000) -> list[dict]:
    """Lee el registro analítico de compras confirmadas, separado de orders."""
    limite = max(1, min(200000, int(limite)))
    return list(db["recommendation_events"].find(
        {"eventType": {"$in": ["purchase_verified", "purchase_cancelled"]}},
        {"eventType": 1, "orderId": 1, "userId": 1, "productId": 1, "quantity": 1,
         "paymentMethod": 1, "verificationType": 1, "occurredAt": 1,
         "recommendationAttributed": 1, "recommendationAttributions": 1},
    ).sort("occurredAt", 1).limit(limite))
