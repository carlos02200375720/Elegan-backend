from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from pymongo import DESCENDING

from backend.logica.recomendaciones_datos import (
    ESTADOS_VENTA_VALIDOS,
    _candidatos_por_categoria,
    _candidatos_recientes,
    _filtro_stock_disponible,
    _historial_y_categorias,
    _ids,
)
from backend.logica.recomendaciones_puntuacion import (
    diversificar_ranking,
    puntuar_y_seleccionar,
    reordenar_con_afinidad_individual,
)
from backend.logica.ml_modelo import reordenar_con_modelo
from backend.logica.ml_conversion_modelo import reordenar_con_modelo_conversion
from backend.logica.ml_perfiles_usuario import obtener_senales_interes


def _fecha_utc(value: Any) -> datetime | None:
    """Normaliza fechas MongoDB naive (UTC) y aware a UTC-aware."""
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def obtener_recomendaciones(
    db: Any,
    user_id: str | None = None,
    visitor_id: str | None = None,
    limite: int = 12,
    ubicacion: str = "home",
    categoria: str | None = None,
    excluir_ids: list[str] | None = None,
    offset: int = 0,
    consulta: str | None = None,
) -> dict:
    """Clasificador híbrido individual con paginación del ranking ya personalizado."""
    limite = min(50, max(1, int(limite)))
    offset = min(5000, max(0, int(offset)))
    consulta = str(consulta or "").strip()[:120] or None
    ahora = datetime.now(timezone.utc)
    desde_interacciones = ahora - timedelta(days=45)
    exclusiones = {str(value).strip() for value in (excluir_ids or []) if str(value).strip()}
    visitor_id = str(visitor_id or "").strip()[:128] or None
    senales_categoria, senales_producto = obtener_senales_interes(
        db, user_id=user_id, visitor_id=visitor_id
    )

    metricas = db["recommendation_metrics"].find_one({"_id": "global"}) or {}
    ventas = metricas.get("sales", {})
    candidatos_ids = set(ventas)
    candidatos_ids.update(senales_producto.keys())
    candidatos_ids.update(_candidatos_por_categoria(db, list(senales_categoria), 250))
    candidatos_ids.update(_candidatos_recientes(db, 350))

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

    if consulta:
        productos_busqueda = db["products"].find(
            {
                "$text": {"$search": consulta},
                "isActive": True,
                **_filtro_stock_disponible(),
            },
            {"_id": 1, "searchScore": {"$meta": "textScore"}},
        ).sort([("searchScore", {"$meta": "textScore"})]).limit(350)
        candidatos_ids.update(_ids(list(productos_busqueda), "_id"))

    historical_products = {}
    if user_id or visitor_id:
        historical_products, preferred_categories = _historial_y_categorias(
            db,
            candidatos_ids,
            [(likes, 3), (guardados, 4), (compartidos, 1), (carrito, 5), (vistas, 2)],
            compras_usuario,
        )
        candidatos_ids.update(_candidatos_por_categoria(db, preferred_categories, 250))
    if categoria:
        candidatos_ids.update(_candidatos_por_categoria(db, [categoria], 250))

    candidate_filter: dict[str, Any] = {
        "_id": {"$in": list(candidatos_ids), "$nin": list(exclusiones)},
        "isActive": True,
        **_filtro_stock_disponible(),
    }
    if categoria:
        candidate_filter["category"] = categoria
    if consulta:
        candidate_filter["$text"] = {"$search": consulta}
    projection = {
        "_id": 1, "category": 1, "price": 1, "reviewCount": 1,
        "rating": 1, "isFeatured": 1, "createdAt": 1, "updatedAt": 1,
    }
    products = list(db["products"].find(candidate_filter, projection))
    if not products:
        # Recupera productos elegibles fuera del conjunto precalculado de IDs.
        # También cubre candidatos con IDs históricos de distinto tipo BSON.
        candidate_filter["_id"] = {"$nin": list(exclusiones)}
        products = list(db["products"].find(candidate_filter, projection))
    if not products:
        return {"items": [], "strategy": "personalizada" if user_id or visitor_id else "popularidad", "placement": ubicacion}

    ids = [str(item["_id"]) for item in products]
    likes_global = metricas.get("likes", {})
    saves_global = metricas.get("saves", {})
    shares_global = metricas.get("shares", {})
    views_global = metricas.get("views", {})

    afinidad_categoria: Counter[str] = Counter()
    precios_usuario: list[float] = []
    vistos_comprados_recientes: set[str] = set()
    if user_id:
        for order in compras_usuario:
            created = order.get("createdAt")
            created_utc = _fecha_utc(created)
            reciente = created_utc is not None and created_utc >= ahora - timedelta(days=30)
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
                # El catálogo debe mostrar todos los productos publicados y disponibles.
                # La exclusión de compras recientes se reserva para recomendaciones de inicio/detalle.
                if reciente and ubicacion != "catalog":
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

    for nombre, puntuacion in senales_categoria.items():
        afinidad_categoria[nombre] += puntuacion
    candidate_limit = min(len(products), max(limite + offset, 120))
    selected = puntuar_y_seleccionar(
        products=products,
        ventas=ventas,
        likes_global=likes_global,
        saves_global=saves_global,
        shares_global=shares_global,
        views_global=views_global,
        afinidad_categoria=afinidad_categoria,
        precios_usuario=precios_usuario,
        vistos_comprados_recientes=vistos_comprados_recientes,
        user_id=user_id,
        visitor_id=visitor_id,
        categoria=categoria,
        limite=candidate_limit,
        ahora=ahora,
        afinidad_producto=senales_producto,
    )
    selected, model_version = reordenar_con_modelo(
        db, selected, dict(afinidad_categoria), precios_usuario, ubicacion
    )
    selected, conversion_model_version = reordenar_con_modelo_conversion(
        db, selected, user_id=user_id, visitor_id=visitor_id,
        placement=ubicacion,
    )
    selected = reordenar_con_afinidad_individual(
        selected,
        afinidad_categoria=dict(afinidad_categoria),
        afinidad_producto=senales_producto,
    )
    selected = diversificar_ranking(selected, candidate_limit, max_por_categoria=3)
    total_ranked = len(selected)
    page_items = selected[offset:offset + limite]
    selected_ids = [str(item["_id"]) for item in page_items]
    selected_db_ids = [item["_id"] for item in page_items]
    full_products = {
        str(item["_id"]): item
        for item in db["products"].find(
            {
                "_id": {"$in": selected_db_ids},
                "isActive": True,
                **_filtro_stock_disponible(),
            }
        )
    }
    from backend.logica.productos import formatear_producto
    return {
        "items": [
            formatear_producto(full_products[product_id])
            for product_id in selected_ids
            if product_id in full_products
        ],
        "page": (offset // limite) + 1,
        "limit": limite,
        "hasMore": offset + len(selected_ids) < total_ranked or len(products) > candidate_limit,
        "nextPage": ((offset // limite) + 2) if (offset + len(selected_ids) < total_ranked or len(products) > candidate_limit) else None,
        "recommendationRequestId": uuid4().hex,
        "strategy": "personalizada" if user_id or visitor_id else "popularidad",
        "placement": ubicacion,
        "rankingAlgorithm": (
            "conversion_ml" if conversion_model_version
            else "interest_ml" if model_version else "hybrid_fallback"
        ),
        **({"modelVersion": conversion_model_version or model_version}
           if conversion_model_version or model_version else {}),
        **({"interestModelVersion": model_version} if model_version else {}),
        **({"conversionModelVersion": conversion_model_version} if conversion_model_version else {}),
    }
