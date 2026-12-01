"""Construcción de ejemplos de conversión con atribución verificable."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

VENTANA_ATRIBUCION_DIAS = 7


def _utc(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _identidad(event: dict, links: dict[str, str]) -> str | None:
    if event.get("userId"):
        return "u:" + str(event["userId"])
    visitor_hash = str(event.get("visitorIdHash") or "")
    if visitor_hash and visitor_hash in links:
        return "u:" + links[visitor_hash]
    return "v:" + visitor_hash if visitor_hash else None


def construir_ejemplos_conversion(
    eventos: list[dict],
    compras: list[dict],
    enlaces_identidad: dict[str, str] | None = None,
    ahora: datetime | None = None,
    permitir_negativos: bool = True,
) -> dict:
    """Etiqueta solo exposiciones maduras y cadenas impresión→clic→carrito→compra."""
    links = enlaces_identidad or {}
    now = _utc(ahora or datetime.now(timezone.utc))
    limite = now - timedelta(days=VENTANA_ATRIBUCION_DIAS)

    exposiciones: dict[str, dict] = {}
    clics: dict[str, list[dict]] = {}
    carritos: dict[str, list[dict]] = {}
    for event in eventos:
        impression_id = str(event.get("impressionId") or "").strip()
        request_id = str(event.get("recommendationRequestId") or "").strip()
        product_id = str(event.get("productId") or "").strip()
        kind = event.get("eventType")
        if not impression_id or not request_id or not product_id:
            continue
        if kind == "recommendation_impression":
            exposiciones.setdefault(impression_id, event)
        elif kind == "recommendation_click":
            clics.setdefault(impression_id, []).append(event)
        elif kind == "add_to_cart":
            carritos.setdefault(impression_id, []).append(event)

    compras_por_impresion: dict[tuple[str, str], list[dict]] = {}
    anuladas: set[tuple[str, str]] = set()
    for purchase in compras:
        order_id = str(purchase.get("orderId") or "")
        product_id = str(purchase.get("productId") or "")
        if purchase.get("eventType") == "purchase_cancelled":
            anuladas.add((order_id, product_id))
            continue
        if purchase.get("eventType") != "purchase_verified":
            continue
        for attribution in purchase.get("recommendationAttributions") or []:
            if not isinstance(attribution, dict):
                continue
            impression_id = str(attribution.get("impressionId") or "").strip()
            request_id = str(attribution.get("recommendationRequestId") or "").strip()
            if impression_id and request_id:
                compras_por_impresion.setdefault((impression_id, request_id), []).append(purchase)

    rows = []
    featureless_exposures = 0
    attributed_purchase_ids: set[tuple[str, str]] = set()
    ordered_exposures = sorted(
        exposiciones.items(),
        key=lambda pair: _utc(pair[1].get("occurredAt") or pair[1].get("receivedAt"))
            or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    attributed_impressions: set[str] = set()
    for impression_id, impression in ordered_exposures:
        impression_at = _utc(impression.get("occurredAt") or impression.get("receivedAt"))
        if impression_at is None or impression_at > limite:
            continue
        if impression.get("conversionFeatureSchemaVersion") != 1:
            continue
        product_id = str(impression.get("productId") or "")
        request_id = str(impression.get("recommendationRequestId") or "")
        identity = _identidad(impression, links)
        if not identity:
            continue
        deadline = impression_at + timedelta(days=VENTANA_ATRIBUCION_DIAS)

        def valid_followup(event: dict, earliest: datetime) -> datetime | None:
            if (
                str(event.get("productId") or "") != product_id
                or str(event.get("recommendationRequestId") or "") != request_id
                or _identidad(event, links) != identity
            ):
                return None
            at = _utc(event.get("occurredAt") or event.get("receivedAt"))
            return at if at and earliest <= at <= deadline else None

        click_times = [
            value for event in clics.get(impression_id, [])
            if (value := valid_followup(event, impression_at)) is not None
        ]
        cart_times = [
            value for event in carritos.get(impression_id, [])
            if (value := valid_followup(event, min(click_times) if click_times else deadline + timedelta(seconds=1))) is not None
        ]
        purchase_match = None
        if click_times and cart_times:
            earliest_purchase = min(cart_times)
            for purchase in compras_por_impresion.get((impression_id, request_id), []):
                purchase_key = (str(purchase.get("orderId") or ""), product_id)
                if purchase_key in attributed_purchase_ids or impression_id in attributed_impressions:
                    continue
                if (
                    str(purchase.get("productId") or "") != product_id
                    or str(purchase.get("userId") or "") != identity.removeprefix("u:")
                ):
                    continue
                purchase_at = _utc(purchase.get("occurredAt"))
                if purchase_at and earliest_purchase <= purchase_at <= deadline:
                    if (str(purchase.get("orderId") or ""), product_id) not in anuladas:
                        purchase_match = purchase
                        attributed_purchase_ids.add(purchase_key)
                        attributed_impressions.add(impression_id)
                        break

        features = impression.get("conversionFeatures")
        if (
            not isinstance(features, list) or len(features) != 12
            or any(isinstance(value, bool) or not isinstance(value, (int, float))
                   for value in features)
        ):
            featureless_exposures += 1
            continue
        if purchase_match is None and not permitir_negativos:
            continue
        rows.append({
            "productId": product_id,
            "placement": impression.get("placement"),
            "position": impression.get("position"),
            "modelVersion": impression.get("modelVersion"),
            "recommendationRequestId": request_id,
            "features": [float(value) for value in features],
            "label": 1 if purchase_match else 0,
            "occurredAt": impression_at,
        })

    positive = sum(row["label"] == 1 for row in rows)
    negative = sum(row["label"] == 0 for row in rows)
    return {
        "rows": rows,
        "exposureCount": len(rows),
        "positiveCount": positive,
        "negativeCount": negative,
        "attributedPurchaseCount": len(attributed_purchase_ids),
        "featurelessExposureCount": featureless_exposures,
        "featureCoverageComplete": featureless_exposures == 0,
        "negativeLabelsComplete": permitir_negativos and featureless_exposures == 0,
    }
