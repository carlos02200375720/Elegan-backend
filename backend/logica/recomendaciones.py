from collections import Counter
from datetime import datetime, timedelta, timezone
from math import log1p
from typing import Any

from pymongo import DESCENDING

from backend.logica.recomendaciones_datos import (
    ESTADOS_VENTA_VALIDOS,
    _conteos,
    _ids,
    _ventas_recientes,
)


def obtener_recomendaciones(
    db: Any,
    user_id: str | None = None,
    visitor_id: str | None = None,
    limite: int = 12,
    ubicacion: str = "home",
    categoria: str | None = None,
    excluir_ids: list[str] | None = None,
) -> dict:
    """Clasificador híbrido: ventas verificadas, afinidad e interacción reciente."""
    limite = min(30, max(1, int(limite)))
    ahora = datetime.now(timezone.utc)
    desde_ventas = ahora - timedelta(days=90)
    desde_interacciones = ahora - timedelta(days=45)
    exclusiones = {str(value).strip() for value in (excluir_ids or []) if str(value).strip()}
    visitor_id = str(visitor_id or "").strip()[:128] or None

    ventas = _ventas_recientes(db, desde_ventas)
    candidatos_ids = set(ventas)
    candidatos_ids.update(_ids(list(db["products"].find(
        {"isActive": True, "stock": {"$gt": 0}},
        {"_id": 1},
    ).sort("updatedAt", DESCENDING).limit(350)), "_id"))

    likes: list[dict] = []
    guardados: list[dict] = []
    compartidos: list[dict] = []
    carrito: list[dict] = []
    vistas: list[dict] = []
    compras_usuario: list[dict] = []
    if user_id:
        filtro_ordenes = {
            "userId": user_id,
            "createdAt": {"$gte": ahora - timedelta(days=180)},
            "status": {"$in": ESTADOS_VENTA_VALIDOS},
            "$or": [
                {"paymentMethod": "bank_transfer", "paymentStatus": "verified"},
                {"paymentMethod": "cash_on_delivery", "status": "entregado"},
            ],
        }
        compras_usuario = list(db["orders"].find(
            filtro_ordenes, {"items.productId": 1, "items.quantity": 1, "createdAt": 1}
        ).sort("createdAt", DESCENDING).limit(100))
        likes = list(db["likes"].find(
            {"userId": user_id, "createdAt": {"$gte": desde_interacciones}},
            {"productId": 1, "createdAt": 1},
        ).sort("createdAt", DESCENDING).limit(150))
        guardados = list(db["guardadas"].find(
            {"userId": user_id}, {"productId": 1, "createdAt": 1}
        ).sort("createdAt", DESCENDING).limit(150))
        compartidos = list(db["publication_shares"].find(
            {"userId": user_id, "createdAt": {"$gte": desde_interacciones}},
            {"productId": 1, "createdAt": 1},
        ).sort("createdAt", DESCENDING).limit(100))
        carrito = list(db["cart"].find(
            {"userId": user_id}, {"productId": 1, "createdAt": 1}
        ).sort("createdAt", DESCENDING).limit(100))
        vistas = list(db["product_views"].find(
            {"userId": user_id, "createdAt": {"$gte": ahora - timedelta(days=30)}},
            {"productId": 1, "createdAt": 1},
        ).sort("createdAt", DESCENDING).limit(200))
        if visitor_id:
            vistas.extend(list(db["product_views"].find(
                {"visitorId": visitor_id, "createdAt": {"$gte": ahora - timedelta(days=30)}},
                {"productId": 1, "createdAt": 1},
            ).sort("createdAt", DESCENDING).limit(200)))
            compartidos.extend(list(db["publication_shares"].find(
                {"visitorId": visitor_id, "createdAt": {"$gte": desde_interacciones}},
                {"productId": 1, "createdAt": 1},
            ).sort("createdAt", DESCENDING).limit(100)))
        for source in (likes, guardados, compartidos, carrito, vistas):
            candidatos_ids.update(_ids(source))
        for order in compras_usuario:
            for item in order.get("items", []):
                product_id = str(item.get("productId") or "").strip()
                if product_id:
                    candidatos_ids.add(product_id)
    elif visitor_id:
        visitor_id = str(visitor_id).strip()[:128]
        vistas = list(db["product_views"].find(
            {"visitorId": visitor_id, "createdAt": {"$gte": ahora - timedelta(days=30)}},
            {"productId": 1, "createdAt": 1},
        ).sort("createdAt", DESCENDING).limit(200))
        compartidos = list(db["publication_shares"].find(
            {"visitorId": visitor_id, "createdAt": {"$gte": desde_interacciones}},
            {"productId": 1, "createdAt": 1},
        ).sort("createdAt", DESCENDING).limit(100))
        candidatos_ids.update(_ids(vistas))
        candidatos_ids.update(_ids(compartidos))

    if not candidatos_ids:
        return {"items": [], "strategy": "personalizada" if user_id or visitor_id else "popularidad", "placement": ubicacion}

    candidate_filter: dict[str, Any] = {
        "_id": {"$in": list(candidatos_ids), "$nin": list(exclusiones)},
        "isActive": True,
        "stock": {"$gt": 0},
    }
    if categoria:
        candidate_filter["category"] = categoria
    products = list(db["products"].find(candidate_filter).limit(700))
    if not products:
        return {"items": [], "strategy": "personalizada" if user_id or visitor_id else "popularidad", "placement": ubicacion}

    ids = [str(item["_id"]) for item in products]
    historical_products = {}
    if user_id or visitor_id:
        historical_products = {
            str(item["_id"]): item
            for item in db["products"].find(
                {"_id": {"$in": list(candidatos_ids)}},
                {"category": 1, "price": 1},
            )
        }
    likes_global = _conteos(db, "likes", ids, desde_interacciones)
    saves_global = _conteos(db, "guardadas", ids, desde_interacciones)
    shares_global = _conteos(db, "publication_shares", ids, desde_interacciones)
    views_global = _conteos(db, "product_views", ids, desde_interacciones)

    afinidad_categoria: Counter[str] = Counter()
    precios_usuario: list[float] = []
    vistos_comprados_recientes: set[str] = set()
    if user_id:
        for order in compras_usuario:
            created = order.get("createdAt")
            reciente = isinstance(created, datetime) and created >= ahora - timedelta(days=30)
            for item in order.get("items", []):
                product_id = str(item.get("productId") or "")
                product = historical_products.get(product_id)
                if product:
                    cat = str(product.get("category") or "").strip()
                    if cat:
                        afinidad_categoria[cat] += 5
                    try:
                        precios_usuario.append(float(product.get("price", 0)))
                    except (TypeError, ValueError):
                        pass
                if reciente:
                    vistos_comprados_recientes.add(product_id)
    if user_id or visitor_id:
        for source, weight in ((likes, 3), (guardados, 4), (compartidos, 1), (carrito, 5), (vistas, 2)):
            for event in source:
                product_id = str(event.get("productId") or "")
                product = historical_products.get(product_id)
                if product:
                    cat = str(product.get("category") or "").strip()
                    if cat:
                        afinidad_categoria[cat] += weight
                    try:
                        precios_usuario.append(float(product.get("price", 0)))
                    except (TypeError, ValueError):
                        pass

    precio_referencia = (
        sorted(precios_usuario)[len(precios_usuario) // 2]
        if precios_usuario else 0.0
    )
    scored: list[tuple[float, dict]] = []
    for product in products:
        product_id = str(product["_id"])
        if product_id in vistos_comprados_recientes:
            continue
        cat = str(product.get("category") or "").strip()
        units = ventas.get(product_id, 0)
        engagement = (
            likes_global.get(product_id, 0)
            + 1.5 * saves_global.get(product_id, 0)
            + 0.5 * shares_global.get(product_id, 0)
            + 0.25 * views_global.get(product_id, 0)
        )
        score = 7.0 * log1p(units) + 2.0 * log1p(engagement)
        if (user_id or visitor_id) and cat:
            score += min(24.0, 4.0 * log1p(afinidad_categoria.get(cat, 0)))
        if categoria and cat == categoria:
            score += 12.0
        if precio_referencia > 0:
            try:
                price = float(product.get("price", 0))
                difference = abs(price - precio_referencia) / precio_referencia
                score += 5.0 * max(0.0, 1.0 - min(difference, 1.0))
            except (TypeError, ValueError):
                pass
        reviews = max(0, int(product.get("reviewCount") or 0))
        if reviews > 0:
            try:
                rating = float(product.get("rating", 0))
                score += max(-3.0, min(3.0, (rating - 3.5) * 2.0))
            except (TypeError, ValueError):
                pass
        if product.get("isFeatured") is True:
            score += 1.5
        created = product.get("createdAt")
        if isinstance(created, datetime):
            age_days = max(0.0, (ahora - created).total_seconds() / 86400)
            score += 2.0 * max(0.0, 1.0 - age_days / 45.0)
        scored.append((score, product))

    scored.sort(key=lambda pair: (pair[0], str(pair[1].get("updatedAt") or "")), reverse=True)
    selected: list[dict] = []
    category_counts: Counter[str] = Counter()
    for _, product in scored:
        cat = str(product.get("category") or "").strip()
        if cat and category_counts[cat] >= 3:
            continue
        selected.append(product)
        if cat:
            category_counts[cat] += 1
        if len(selected) >= limite:
            break

    from backend.logica.productos import formatear_producto
    return {
        "items": [formatear_producto(item) for item in selected],
        "strategy": "personalizada" if user_id or visitor_id else "popularidad",
        "placement": ubicacion,
    }
