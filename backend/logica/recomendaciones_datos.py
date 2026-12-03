from collections import Counter
from datetime import datetime
from typing import Any

from pymongo import DESCENDING


ESTADOS_VENTA_VALIDOS = ["confirmado", "en_proceso", "enviado", "entregado"]


def _filtro_stock_disponible() -> dict[str, Any]:
    """Mantiene elegibles productos con stock positivo o sin campo heredado."""
    return {"$or": [{"stock": {"$gt": 0}}, {"stock": {"$exists": False}}]}


def _ids(documentos: list[dict], campo: str = "productId") -> list[str]:
    return list(dict.fromkeys(
        str(item.get(campo) or "").strip()
        for item in documentos
        if str(item.get(campo) or "").strip()
    ))


def _ventas_recientes(db: Any, desde: datetime) -> dict[str, int]:
    pipeline = [
        {"$match": {
            "createdAt": {"$gte": desde},
            "status": {"$in": ESTADOS_VENTA_VALIDOS},
            "$or": [
                {"paymentMethod": "bank_transfer", "paymentStatus": "verified"},
                {"paymentMethod": "cash_on_delivery", "status": "entregado"},
            ],
        }},
        {"$unwind": "$items"},
        {"$group": {
            "_id": {"$toString": "$items.productId"},
            "units": {"$sum": {"$convert": {
                "input": "$items.quantity", "to": "int",
                "onError": 0, "onNull": 0,
            }}},
        }},
        {"$match": {"units": {"$gt": 0}}},
        {"$sort": {"units": DESCENDING}},
        {"$limit": 250},
    ]
    return {
        str(row["_id"]): int(row["units"])
        for row in db["orders"].aggregate(pipeline, allowDiskUse=True)
        if row.get("_id")
    }


def _conteos(db: Any, coleccion: str, ids: list[str], desde: datetime) -> dict[str, int]:
    if not ids:
        return {}
    rows = db[coleccion].aggregate([
        {"$match": {"productId": {"$in": ids}, "createdAt": {"$gte": desde}}},
        {"$group": {"_id": "$productId", "count": {"$sum": 1}}},
    ])
    return {str(row["_id"]): int(row["count"]) for row in rows}



def _candidatos_recientes(db: Any, limite: int = 350) -> list[str]:
    """Obtiene IDs de productos publicados para el conjunto base del ranking."""
    documentos = db["products"].find(
        {"isActive": True, **_filtro_stock_disponible()},
        {"_id": 1},
    ).sort("updatedAt", DESCENDING).limit(limite)
    return _ids(list(documentos), "_id")


def _candidatos_por_categoria(db: Any, categorias: list[str], limite: int = 250) -> list[str]:
    categorias = [str(value).strip() for value in categorias if str(value).strip()]
    if not categorias:
        return []
    return [
        str(item["_id"])
        for item in db["products"].find(
            {
                "isActive": True,
                "$and": [
                    _filtro_stock_disponible(),
                    {"category": {"$in": categorias}},
                ],
            },
            {"_id": 1},
        ).sort("updatedAt", DESCENDING).limit(limite)
    ]



def _historial_y_categorias(
    db: Any,
    candidate_ids: set[str],
    sources: list[tuple[list[dict], int]],
    orders: list[dict],
) -> tuple[dict[str, dict], list[str]]:
    history = {
        str(item["_id"]): item
        for item in db["products"].find(
            {"_id": {"$in": list(candidate_ids)}},
            {"category": 1, "price": 1},
        )
    }
    category_scores: Counter[str] = Counter()
    for events, weight in sources:
        for event in events:
            product = history.get(str(event.get("productId") or ""))
            category = str((product or {}).get("category") or "").strip()
            if category:
                category_scores[category] += weight
    for order in orders:
        for item in order.get("items", []):
            product = history.get(str(item.get("productId") or ""))
            category = str((product or {}).get("category") or "").strip()
            if category:
                category_scores[category] += 5
    return history, [name for name, _ in category_scores.most_common(5)]
