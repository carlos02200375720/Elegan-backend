"""Registro analítico separado de compras comerciales verificadas."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from pymongo import ASCENDING

from backend.logica.ml_perfiles_usuario import registrar_senal_interes
from backend.logica.ml_recuperacion_perfiles import (
    encolar_proyeccion_perfil, marcar_proyeccion_aplicada,
)

COLECCION = "recommendation_events"
ESTADOS_VALIDOS_TRANSFERENCIA = {"confirmado", "en_proceso", "enviado", "entregado"}


def inicializar_indices_eventos_recomendacion(db: Any) -> None:
    eventos = db[COLECCION]
    eventos.create_index(
        [("orderId", ASCENDING), ("eventType", ASCENDING)],
        name="idx_recommendation_events_order_type",
    )
    eventos.create_index(
        [("productId", ASCENDING), ("occurredAt", ASCENDING)],
        name="idx_recommendation_events_product_time",
    )
    eventos.create_index(
        [("userId", ASCENDING), ("occurredAt", ASCENDING)],
        name="idx_recommendation_events_user_time",
    )
    eventos.create_index(
        [("eventType", ASCENDING), ("occurredAt", ASCENDING)],
        name="idx_recommendation_events_type_time",
    )


def pedido_tiene_compra_verificada(order: dict) -> bool:
    method = str(order.get("paymentMethod") or "")
    status = str(order.get("status") or "")
    if method == "bank_transfer":
        return (
            order.get("paymentStatus") == "verified"
            and status in ESTADOS_VALIDOS_TRANSFERENCIA
        )
    return (
        method == "cash_on_delivery"
        and order.get("paymentStatus") == "cash_on_delivery"
        and status == "entregado"
    )


def construir_eventos_compra_verificada(order: dict) -> list[dict]:
    """Prepara un evento por producto; no acepta estados comerciales pendientes."""
    if not pedido_tiene_compra_verificada(order):
        return []

    order_id = str(order.get("_id") or order.get("id") or "").strip()
    user_id = str(order.get("userId") or "").strip()
    if not order_id or not user_id:
        return []

    method = str(order.get("paymentMethod"))
    occurred_at = (
        order.get("paymentReviewedAt") if method == "bank_transfer"
        else order.get("deliveredAt") or order.get("updatedAt")
    )
    if not isinstance(occurred_at, datetime):
        occurred_at = order.get("updatedAt") or order.get("createdAt")
    if not isinstance(occurred_at, datetime):
        occurred_at = datetime.now(timezone.utc)

    quantities: dict[str, int] = {}
    for item in order.get("items") or []:
        product_id = str(item.get("productId") or "").strip()
        quantity = item.get("quantity")
        if (
            not product_id or isinstance(quantity, bool)
            or not isinstance(quantity, int) or quantity < 1
        ):
            continue
        quantities[product_id] = quantities.get(product_id, 0) + quantity

    attributions_by_product: dict[str, dict[str, dict]] = {}
    for item in order.get("items") or []:
        product_id = str(item.get("productId") or "").strip()
        if not product_id:
            continue
        for attribution in item.get("recommendationAttributions") or []:
            if not isinstance(attribution, dict):
                continue
            request_id = str(attribution.get("recommendationRequestId") or "").strip()
            impression_id = str(attribution.get("impressionId") or "").strip()
            if not request_id or not impression_id:
                continue
            attributions_by_product.setdefault(product_id, {})[impression_id] = {
                "recommendationRequestId": request_id,
                "impressionId": impression_id,
                "placement": attribution.get("placement"),
                "position": attribution.get("position"),
                "modelVersion": attribution.get("modelVersion"),
                "addedAt": attribution.get("addedAt"),
                "quantity": attribution.get("quantity"),
            }

    verification = "payment" if method == "bank_transfer" else "delivery"
    return [
        {
            "_id": f"purchase_verified:{order_id}:{product_id}",
            "eventType": "purchase_verified",
            "eventVersion": 2,
            "orderId": order_id,
            "userId": user_id,
            "productId": product_id,
            "quantity": quantity,
            "paymentMethod": method,
            "verificationType": verification,
            "occurredAt": occurred_at,
            "recordedAt": datetime.now(timezone.utc),
            "source": "checkout",
            "recommendationAttributions": list(attributions_by_product.get(product_id, {}).values()),
            "recommendationAttributed": bool(attributions_by_product.get(product_id)),
        }
        for product_id, quantity in quantities.items()
    ]


def registrar_compra_verificada(db: Any, order: dict) -> int:
    """Escribe de forma idempotente; un fallo analítico nunca revierte el pedido."""
    documents = construir_eventos_compra_verificada(order)
    recorded = 0
    for document in documents:
        existing = db[COLECCION].find_one({"_id": document["_id"]}, {"_id": 1})
        if existing is None:
            queue_id = encolar_proyeccion_perfil(
                db, COLECCION, "_id", document["_id"]
            )
            db[COLECCION].update_one(
                {"_id": document["_id"]},
                {"$setOnInsert": document},
                upsert=True,
            )
            product = db["products"].find_one(
                {"_id": document["productId"]}, {"category": 1}
            ) or {}
            registrar_senal_interes(
                db, document, document["userId"], None,
                product, document["occurredAt"],
            )
            marcar_proyeccion_aplicada(db, queue_id)
        recorded += 1
    return recorded


def intentar_registrar_compra_verificada(db: Any, order: dict) -> None:
    try:
        registrar_compra_verificada(db, order)
    except Exception:
        logging.getLogger("elegan.ml").exception(
            "No se pudo registrar el evento analítico de compra verificada; "
            "la operación comercial ya fue confirmada."
        )


def intentar_registrar_compra_por_id(db: Any, order_id: str) -> None:
    try:
        order = db["orders"].find_one({"_id": str(order_id)})
        if order is not None:
            registrar_compra_verificada(db, order)
    except Exception:
        logging.getLogger("elegan.ml").exception(
            "Falló la lectura o el registro analítico del pedido %s; "
            "no se altera su estado comercial.", order_id,
        )


def construir_eventos_compra_cancelada(order: dict) -> list[dict]:
    """Registra la anulación de una transferencia ya verificada para corregir conversiones."""
    if not (
        order.get("paymentMethod") == "bank_transfer"
        and order.get("paymentStatus") == "verified"
        and order.get("status") == "cancelado"
    ):
        return []
    order_id = str(order.get("_id") or order.get("id") or "").strip()
    user_id = str(order.get("userId") or "").strip()
    if not order_id or not user_id:
        return []
    occurred_at = order.get("updatedAt")
    if not isinstance(occurred_at, datetime):
        occurred_at = datetime.now(timezone.utc)
    quantities: dict[str, int] = {}
    attributions_by_product: dict[str, dict[str, dict]] = {}
    for item in order.get("items") or []:
        product_id = str(item.get("productId") or "").strip()
        quantity = item.get("quantity")
        if product_id and isinstance(quantity, int) and not isinstance(quantity, bool) and quantity > 0:
            quantities[product_id] = quantities.get(product_id, 0) + quantity
        for attribution in item.get("recommendationAttributions") or []:
            if isinstance(attribution, dict) and attribution.get("impressionId") and attribution.get("recommendationRequestId"):
                attributions_by_product.setdefault(product_id, {})[str(attribution["impressionId"])] = dict(attribution)
    return [
        {
            "_id": f"purchase_cancelled:{order_id}:{product_id}",
            "eventType": "purchase_cancelled", "eventVersion": 2,
            "orderId": order_id, "userId": user_id, "productId": product_id,
            "quantity": quantity, "paymentMethod": "bank_transfer",
            "occurredAt": occurred_at, "recordedAt": datetime.now(timezone.utc),
            "source": "order_state_transition",
            "recommendationAttributions": list(attributions_by_product.get(product_id, {}).values()),
        }
        for product_id, quantity in quantities.items()
    ]


def registrar_compra_cancelada(db: Any, order: dict) -> int:
    documents = construir_eventos_compra_cancelada(order)
    for document in documents:
        existing = db[COLECCION].find_one({"_id": document["_id"]}, {"_id": 1})
        if existing is None:
            queue_id = encolar_proyeccion_perfil(
                db, COLECCION, "_id", document["_id"]
            )
            db[COLECCION].update_one(
                {"_id": document["_id"]}, {"$setOnInsert": document}, upsert=True
            )
            product = db["products"].find_one(
                {"_id": document["productId"]}, {"category": 1}
            ) or {}
            registrar_senal_interes(
                db, document, document["userId"], None,
                product, document["occurredAt"],
            )
            marcar_proyeccion_aplicada(db, queue_id)
    return len(documents)


def intentar_registrar_cancelacion_por_id(db: Any, order_id: str) -> None:
    try:
        order = db["orders"].find_one({"_id": str(order_id)})
        if order is not None:
            registrar_compra_cancelada(db, order)
    except Exception:
        logging.getLogger("elegan.ml").exception(
            "Falló el registro analítico de la cancelación del pedido %s; "
            "no se altera su estado comercial.", order_id,
        )
