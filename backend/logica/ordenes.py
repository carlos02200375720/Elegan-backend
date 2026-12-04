import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

from backend.logica.moneda import formatear_moneda
from pymongo import DESCENDING
from pymongo.collection import Collection

from backend.logica.paginacion import obtener_pagina
from backend.logica.estados_orden import validar_transicion_orden
from backend.logica.eventos_recomendacion_comerciales import (
    intentar_registrar_cancelacion_por_id, intentar_registrar_compra_por_id,
)

NOMBRE_COLECCION_ORDENES = "orders"
NOMBRE_COLECCION_CARRITO = "cart"


def coleccion_ordenes(db: Any) -> Collection:
    return db[NOMBRE_COLECCION_ORDENES]


def inicializar_indices_ordenes(db: Any) -> None:
    coleccion = coleccion_ordenes(db)
    coleccion.create_index(
        [("userId", 1), ("createdAt", DESCENDING)],
        name="idx_orders_user_created_at",
    )
    coleccion.create_index([("status", 1)], name="idx_orders_status")
    coleccion.create_index(
        [("createdAt", DESCENDING)], name="idx_orders_created_at"
    )
    coleccion.create_index(
        [("paymentMethod", 1), ("paymentStatus", 1), ("expiresAt", 1)],
        name="idx_orders_payment_expiration",
    )


def formatear_orden(documento: dict) -> dict:
    orden = dict(documento)
    orden["id"] = str(orden.pop("_id"))
    for campo in ("subtotalDOP", "shippingTotalDOP", "couponDiscountDOP", "total", "totalDOP"):
        if campo in orden:
            orden[campo + "Formatted"] = formatear_moneda(orden[campo])
    items = orden.get("items")
    if isinstance(items, list):
        orden["items"] = [
            {**item,
             **({"priceFormatted": formatear_moneda(item["priceDOP"])} if "priceDOP" in item else {}),
             **({"shippingPriceFormatted": formatear_moneda(item["shippingPriceDOP"])} if "shippingPriceDOP" in item else {})}
            if isinstance(item, dict) else item
            for item in items
        ]
    return orden


def listar_ordenes(
    db: Any, user: dict, solo_usuario: bool,
    limit: int = 50, cursor: str | None = None,
) -> dict:
    filtro = {"userId": str(user["_id"])} if solo_usuario else {}
    pagina = obtener_pagina(
        coleccion_ordenes(db), filtro, limit=limit, cursor=cursor, direccion=-1
    )
    return {
        "items": [formatear_orden(fila) for fila in pagina["documents"]],
        "hasMore": pagina["hasMore"],
        "nextCursor": pagina["nextCursor"],
    }


def actualizar_estado_orden(db: Any, order_id: str, status: str) -> dict:
    def ejecutar(session: Any) -> dict:
        coleccion = coleccion_ordenes(db)
        existente = coleccion.find_one({"_id": order_id}, session=session)
        if existente is None:
            raise HTTPException(status_code=404, detail="ORDER_NOT_FOUND")

        # Repetir la misma solicitud es seguro: no vuelve a liberar inventario
        # ni produce una segunda transición.
        if not validar_transicion_orden(existente, status):
            return formatear_orden(existente)

        now = datetime.now(timezone.utc)
        changes = {"status": status, "updatedAt": now}
        if (
            status == "cancelado"
            and existente.get("paymentMethod") == "bank_transfer"
            and existente.get("paymentStatus") != "verified"
        ):
            changes["paymentStatus"] = "cancelled"
        release_stock = status == "cancelado" and existente.get("inventoryReserved") is True
        if release_stock:
            changes.update({
                "inventoryReserved": False,
                "reservationStatus": "released",
                "inventoryReleasedAt": now,
            })
        elif status == "entregado":
            changes["deliveredAt"] = now
        elif status == "enviado":
            changes.update({
                "inventoryReserved": False,
                "reservationStatus": "consumed",
                "inventoryConsumedAt": now,
            })

        state_filter = {
            "_id": order_id,
            "status": existente.get("status"),
            "paymentStatus": existente.get("paymentStatus"),
        }
        if "inventoryReserved" in existente:
            state_filter["inventoryReserved"] = existente["inventoryReserved"]
        else:
            state_filter["inventoryReserved"] = {"$exists": False}

        result = coleccion.update_one(
            state_filter,
            {"$set": changes},
            session=session,
        )
        if not result.modified_count:
            raise HTTPException(status_code=409, detail="ORDER_STATE_CHANGED")

        if release_stock:
            for item in existente.get("items", []):
                quantity = item.get("quantity")
                if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
                    raise HTTPException(status_code=409, detail="INVALID_ORDER_INVENTORY")
                db["products"].update_one(
                    {"_id": item.get("productId")},
                    {"$inc": {"stock": quantity}},
                    session=session,
                )

        order = coleccion.find_one({"_id": order_id}, session=session)
        return formatear_orden(order)

    with db.client.start_session() as session:
        resultado = session.with_transaction(ejecutar)
    if (
        status == "entregado"
        and resultado.get("paymentMethod") == "cash_on_delivery"
    ):
        intentar_registrar_compra_por_id(db, order_id)
    elif (
        status == "cancelado"
        and resultado.get("paymentMethod") == "bank_transfer"
        and resultado.get("paymentStatus") == "verified"
    ):
        intentar_registrar_cancelacion_por_id(db, order_id)
    return resultado

def obtener_resumen_productos_vendidos(
    db: Any,
    limite: int = 10,
    fecha_inicio: datetime | None = None,
    fecha_fin_exclusiva: datetime | None = None,
) -> dict:
    """Ranking de productos vendidos en órdenes con pago válido dentro del período."""
    filtro: dict[str, Any] = {
        "status": {"$in": ["confirmado", "en_proceso", "enviado", "entregado"]},
        "$or": [
            {"paymentMethod": "bank_transfer", "paymentStatus": "verified"},
            {"paymentMethod": "cash_on_delivery", "status": "entregado"},
        ],
    }
    rango_fechas: dict[str, datetime] = {}
    if fecha_inicio is not None:
        rango_fechas["$gte"] = fecha_inicio
    if fecha_fin_exclusiva is not None:
        rango_fechas["$lt"] = fecha_fin_exclusiva
    if rango_fechas:
        filtro["createdAt"] = rango_fechas

    pipeline = [
        {"$match": filtro},
        {
            "$facet": {
                "topProducts": [
                    {"$unwind": "$items"},
                    {
                        "$group": {
                            "_id": "$items.productId",
                            "name": {"$first": "$items.name"},
                            "unitsSold": {
                                "$sum": {
                                    "$convert": {
                                        "input": "$items.quantity",
                                        "to": "int",
                                        "onError": 0,
                                        "onNull": 0,
                                    }
                                }
                            },
                            "productValue": {
                                "$sum": {
                                    "$multiply": [
                                        {
                                            "$convert": {
                                                "input": "$items.priceDOP",
                                                "to": "long",
                                                "onError": 0,
                                                "onNull": 0,
                                            }
                                        },
                                        {
                                            "$convert": {
                                                "input": "$items.quantity",
                                                "to": "long",
                                                "onError": 0,
                                                "onNull": 0,
                                            }
                                        },
                                    ]
                                }
                            },
                            "orderIds": {"$addToSet": "$_id"},
                        }
                    },
                    {"$sort": {"unitsSold": -1, "productValue": -1, "_id": 1}},
                    {"$limit": limite},
                    {
                        "$project": {
                            "_id": 0,
                            "productId": {"$toString": "$_id"},
                            "name": {"$ifNull": ["$name", "Producto eliminado"]},
                            "unitsSold": 1,
                            "ordersCount": {"$size": "$orderIds"},
                            "productValue": 1,
                        }
                    },
                ],
                "totals": [
                    {"$unwind": "$items"},
                    {
                        "$group": {
                            "_id": None,
                            "orderIds": {"$addToSet": "$_id"},
                            "unitsSold": {
                                "$sum": {
                                    "$convert": {
                                        "input": "$items.quantity",
                                        "to": "int",
                                        "onError": 0,
                                        "onNull": 0,
                                    }
                                }
                            },
                            "productValue": {
                                "$sum": {
                                    "$multiply": [
                                        {
                                            "$convert": {
                                                "input": "$items.priceDOP",
                                                "to": "long",
                                                "onError": 0,
                                                "onNull": 0,
                                            }
                                        },
                                        {
                                            "$convert": {
                                                "input": "$items.quantity",
                                                "to": "long",
                                                "onError": 0,
                                                "onNull": 0,
                                            }
                                        },
                                    ]
                                }
                            },
                        }
                    },
                    {
                        "$project": {
                            "_id": 0,
                            "ordersCount": {"$size": "$orderIds"},
                            "unitsSold": 1,
                            "productValue": 1,
                        }
                    },
                ],
            }
        },
    ]
    result = list(coleccion_ordenes(db).aggregate(pipeline, allowDiskUse=True))
    resumen = result[0] if result else {}
    totals = (resumen.get("totals") or [{}])[0]
    return {
        "topProducts": resumen.get("topProducts", []),
        "ordersCount": int(totals.get("ordersCount") or 0),
        "unitsSold": int(totals.get("unitsSold") or 0),
        "productValue": int(totals.get("productValue") or 0),
        "measuredAt": datetime.now(timezone.utc).isoformat(),
    }
