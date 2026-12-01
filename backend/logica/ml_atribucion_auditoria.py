"""Auditoría agregada y acotada de las cadenas de atribución en MongoDB."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from backend.logica.ml_atribucion import construir_ejemplos_conversion

VENTANA_AUDITORIA_DIAS = 30
LIMITE_AUDITORIA_MAXIMO = 50000


def auditar_atribucion_en_db(db: Any, limite: int = 20000) -> dict:
    """Lee una muestra limitada; nunca devuelve identificadores ni datos personales."""
    limite = max(1000, min(LIMITE_AUDITORIA_MAXIMO, int(limite)))
    ahora = datetime.now(timezone.utc)
    desde = ahora - timedelta(days=VENTANA_AUDITORIA_DIAS)

    eventos_cursor = db["learning_events"].find(
        {
            "eventType": {"$in": [
                "recommendation_impression", "recommendation_click", "add_to_cart"
            ]},
            "receivedAt": {"$gte": desde},
        },
        {
            "_id": 0, "eventType": 1, "userId": 1, "visitorIdHash": 1,
            "productId": 1, "recommendationRequestId": 1, "impressionId": 1,
            "placement": 1, "position": 1, "modelVersion": 1,
            "conversionFeatures": 1, "conversionFeatureSchemaVersion": 1,
            "occurredAt": 1, "receivedAt": 1,
        },
    ).sort("receivedAt", -1).limit(limite + 1)
    eventos = list(eventos_cursor)
    eventos_truncados = len(eventos) > limite
    eventos = eventos[:limite]

    compras_cursor = db["recommendation_events"].find(
        {
            "eventType": {"$in": ["purchase_verified", "purchase_cancelled"]},
            "occurredAt": {"$gte": desde},
        },
        {
            "_id": 0, "eventType": 1, "orderId": 1, "userId": 1,
            "productId": 1, "occurredAt": 1, "recommendationAttributions": 1,
        },
    ).sort("occurredAt", -1).limit(limite + 1)
    compras = list(compras_cursor)
    compras_truncadas = len(compras) > limite
    compras = compras[:limite]

    hashes = list({
        str(event["visitorIdHash"])
        for event in eventos
        if event.get("visitorIdHash")
    })
    enlaces = {}
    if hashes:
        enlaces = {
            str(link["visitorIdHash"]): str(link["userId"])
            for link in db["learning_identity_links"].find(
                {"visitorIdHash": {"$in": hashes}},
                {"_id": 0, "visitorIdHash": 1, "userId": 1},
            )
            if link.get("visitorIdHash") and link.get("userId")
        }

    fuente_completa = not eventos_truncados and not compras_truncadas
    conversion = construir_ejemplos_conversion(
        eventos,
        compras,
        enlaces_identidad=enlaces,
        ahora=ahora,
        permitir_negativos=fuente_completa,
    )

    conteos_eventos = {
        tipo: sum(event.get("eventType") == tipo for event in eventos)
        for tipo in ("recommendation_impression", "recommendation_click", "add_to_cart")
    }
    compras_verificadas = [
        event for event in compras if event.get("eventType") == "purchase_verified"
    ]
    compras_atribuidas = sum(
        bool(event.get("recommendationAttributions"))
        for event in compras_verificadas
    )

    return {
        "measuredAt": ahora.isoformat(),
        "windowDays": VENTANA_AUDITORIA_DIAS,
        "scanLimitPerSource": limite,
        "sampledEventCounts": conteos_eventos,
        "sampledPurchaseCounts": {
            "verified": len(compras_verificadas),
            "cancelled": sum(event.get("eventType") == "purchase_cancelled" for event in compras),
            "verifiedWithRecommendationMetadata": compras_atribuidas,
        },
        "conversion": {
            "matureExposures": conversion["exposureCount"],
            "attributedPurchases": conversion["attributedPurchaseCount"],
            "positiveExamples": conversion["positiveCount"],
            "negativeExamples": conversion["negativeCount"],
            "featurelessExposures": conversion["featurelessExposureCount"],
            "featureCoverageComplete": conversion["featureCoverageComplete"],
            "negativeLabelsComplete": conversion["negativeLabelsComplete"],
        },
        "sourceTruncated": not fuente_completa,
        "trainingReady": False,
        "trainingReason": (
            "AUDIT_SAMPLE_TRUNCATED"
            if not fuente_completa
            else "INCOMPLETE_CONVERSION_FEATURE_COVERAGE"
            if not conversion["featureCoverageComplete"]
            else "INSUFFICIENT_ATTRIBUTED_CONVERSION_EXAMPLES"
            if conversion["positiveCount"] < 100 or conversion["negativeCount"] < 100
            else "REQUIRES_TEMPORAL_MODEL_EVALUATION"
        ),
    }
