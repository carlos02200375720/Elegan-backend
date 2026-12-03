from collections import Counter
from datetime import datetime, timezone
from math import copysign, isfinite, log1p


def _fecha_utc(value: datetime) -> datetime:
    """PyMongo puede entregar fechas naive (UTC) o aware; unifica ambas."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _afinidad_firmada(valor: float, escala: float, limite: float) -> float:
    """Conserva tanto la preferencia como el rechazo explícito del usuario."""
    try:
        valor = float(valor)
    except (TypeError, ValueError):
        return 0.0
    if not isfinite(valor) or valor == 0:
        return 0.0
    puntuacion = copysign(escala * log1p(abs(valor)), valor)
    return max(-limite, min(limite, puntuacion))


def puntuar_y_seleccionar(
    products: list[dict],
    ventas: dict[str, int],
    likes_global: dict[str, int],
    saves_global: dict[str, int],
    shares_global: dict[str, int],
    views_global: dict[str, int],
    afinidad_categoria: Counter[str],
    precios_usuario: list[float],
    vistos_comprados_recientes: set[str],
    user_id: str | None,
    visitor_id: str | None,
    categoria: str | None,
    limite: int,
    ahora: datetime,
    afinidad_producto: dict[str, float] | None = None,
) -> list[dict]:
    precio_referencia = (
        sorted(precios_usuario)[len(precios_usuario) // 2]
        if precios_usuario else 0.0
    )
    ahora_utc = _fecha_utc(ahora)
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
            score += _afinidad_firmada(
                afinidad_categoria.get(cat, 0), escala=4.0, limite=24.0
            )
        if user_id or visitor_id:
            score += _afinidad_firmada(
                (afinidad_producto or {}).get(product_id, 0.0),
                escala=5.0,
                limite=32.0,
            )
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
            age_days = max(0.0, (ahora_utc - _fecha_utc(created)).total_seconds() / 86400)
            score += 2.0 * max(0.0, 1.0 - age_days / 45.0)
        scored.append((score, product))

    scored.sort(key=lambda pair: (pair[0], str(pair[1].get("updatedAt") or "")), reverse=True)
    selected: list[dict] = []
    category_counts: Counter[str] = Counter()
    for _, product in scored:
        cat = str(product.get("category") or "").strip()
        if not categoria and cat and category_counts[cat] >= 3:
            continue
        selected.append(product)
        if cat:
            category_counts[cat] += 1
        if len(selected) >= limite:
            break

    if len(selected) < limite:
        selected_ids = {str(item["_id"]) for item in selected}
        for _, product in scored:
            product_id = str(product["_id"])
            if product_id in selected_ids or product_id in vistos_comprados_recientes:
                continue
            selected.append(product)
            selected_ids.add(product_id)
            if len(selected) >= limite:
                break

    return selected


def reordenar_con_afinidad_individual(
    products: list[dict],
    afinidad_categoria: dict[str, float],
    afinidad_producto: dict[str, float],
) -> list[dict]:
    """Reaplica preferencias personales después de los modelos globales."""
    if len(products) < 2:
        return products
    denominator = max(1, len(products) - 1)
    scored: list[tuple[float, int, dict]] = []
    for position, product in enumerate(products):
        product_id = str(product.get("_id") or "")
        category = str(product.get("category") or "").strip()
        base_score = 10.0 * (1.0 - position / denominator)
        category_score = _afinidad_firmada(
            afinidad_categoria.get(category, 0.0), escala=3.0, limite=18.0
        )
        product_score = _afinidad_firmada(
            afinidad_producto.get(product_id, 0.0), escala=5.0, limite=32.0
        )
        scored.append((base_score + category_score + product_score, position, product))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in scored]


def diversificar_ranking(
    products: list[dict], limite: int, max_por_categoria: int = 3,
) -> list[dict]:
    """Conserva el orden del ranking y limita la repetición de categorías."""
    limite = max(1, int(limite))
    max_por_categoria = max(1, int(max_por_categoria))
    selected: list[dict] = []
    deferred: list[dict] = []
    counts: Counter[str] = Counter()
    for product in products:
        category = str(product.get("category") or "").strip()
        if category and counts[category] >= max_por_categoria:
            deferred.append(product)
            continue
        selected.append(product)
        if category:
            counts[category] += 1
        if len(selected) >= limite:
            return selected
    for product in deferred:
        selected.append(product)
        if len(selected) >= limite:
            break
    return selected
