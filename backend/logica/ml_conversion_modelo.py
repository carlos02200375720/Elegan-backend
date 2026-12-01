"""Entrenamiento, evaluación e inferencia aislados del modelo de conversión."""
from __future__ import annotations

import hashlib
import math
import uuid
from datetime import datetime, timezone
from typing import Any

from backend.logica.ml_conversion_features import (
    FEATURES_CONVERSION, construir_vector_conversion,
    obtener_contexto_usuario_conversion,
)
from backend.logica.ml_conversion_evaluacion import (
    ajustar_modelo_conversion, evaluar_modelo_conversion,
    filas_conversion_validas, sigmoid,
)
from backend.logica.ml_dataset import construir_dataset

VERSION_ESQUEMA_FEATURES = 3
MIN_POSITIVOS = 100
MIN_NEGATIVOS = 100
MAX_FILAS_ENTRENAMIENTO = 25000
EDAD_MAXIMA_MODELO_DIAS = 45


def _as_utc(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
        except ValueError:
            pass
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, timezone.utc)
        except (OverflowError, OSError, ValueError):
            pass
    return datetime.min.replace(tzinfo=timezone.utc)


def entrenar_modelo_conversion(db: Any, limite: int = 100000, dataset: dict | None = None) -> dict:
    """Publica solo si hay etiquetas completas y mejora sobre el baseline temporal."""
    dataset = dataset if dataset is not None else construir_dataset(db, limite)
    rows = sorted(
        dataset.get("conversionRows", []),
        key=lambda row: _as_utc(row.get("occurredAt")),
    )
    rows = rows[-MAX_FILAS_ENTRENAMIENTO:]
    positives = sum(row.get("label") == 1 for row in rows)
    negatives = sum(row.get("label") == 0 for row in rows)
    if not dataset.get("conversionNegativeLabelsComplete") or not dataset.get("conversionFeatureCoverageComplete", False):
        return {"published": False, "reason": "INCOMPLETE_ATTRIBUTION_OR_FEATURES",
                "positive": positives, "negative": negatives}
    if not filas_conversion_validas(rows):
        return {"published": False, "reason": "INVALID_CONVERSION_FEATURE_SCHEMA",
                "positive": positives, "negative": negatives}
    if positives < MIN_POSITIVOS or negatives < MIN_NEGATIVOS:
        return {"published": False, "reason": "INSUFFICIENT_ATTRIBUTED_CONVERSIONS",
                "positive": positives, "negative": negatives}
    split = max(1, min(len(rows) - 1, int(len(rows) * 0.8)))
    train_rows, test_rows = rows[:split], rows[split:]
    train_positive = sum(int(row["label"]) == 1 for row in train_rows)
    train_negative = len(train_rows) - train_positive
    test_positive = sum(int(row["label"]) == 1 for row in test_rows)
    test_negative = len(test_rows) - test_positive
    if (train_positive < 80 or train_negative < 80
            or test_positive < 20 or test_negative < 20):
        return {"published": False, "reason": "INVALID_TEMPORAL_SPLIT",
                "positive": positives, "negative": negatives}
    weights = ajustar_modelo_conversion(train_rows)
    prevalence = sum(int(row["label"]) for row in train_rows) / len(train_rows)
    prevalence = max(1e-12, min(1 - 1e-12, prevalence))
    baseline = -(
        prevalence * math.log(prevalence)
        + (1 - prevalence) * math.log(1 - prevalence)
    )
    metrics = evaluar_modelo_conversion(weights, test_rows, baseline)
    if (
        metrics["aucRoc"] is None or metrics["aucRoc"] < 0.55
        or metrics["logLoss"] >= metrics["baselineLogLoss"] - 0.005
    ):
        return {"published": False, "reason": "CONVERSION_MODEL_QUALITY_GATE_FAILED",
                "metrics": metrics, "positive": positives, "negative": negatives}

    version = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:8]
    trained_at = datetime.now(timezone.utc)
    model = {
        "_id": "conversion:" + version, "version": version,
        "objective": "attributed_purchase_conversion",
        "featureSchemaVersion": VERSION_ESQUEMA_FEATURES,
        "features": list(FEATURES_CONVERSION), "weights": weights,
        "metrics": metrics, "samples": len(rows), "positive": positives,
        "negative": negatives, "trainedAt": trained_at, "active": False,
    }
    collection = db["ml_conversion_models"]
    collection.insert_one(model)
    active = {**model, "_id": "active_conversion", "active": True}
    collection.replace_one({"_id": "active_conversion"}, active, upsert=True)
    return {"published": True, "version": version, "metrics": metrics,
            "samples": len(rows), "positive": positives, "negative": negatives}



def modelo_conversion_utilizable(model: dict | None, ahora: datetime | None = None) -> bool:
    if not model or model.get("featureSchemaVersion") != VERSION_ESQUEMA_FEATURES:
        return False
    if model.get("features") != list(FEATURES_CONVERSION):
        return False
    weights = model.get("weights") or []
    if len(weights) != len(FEATURES_CONVERSION) or any(
        not isinstance(value, (int, float)) or not math.isfinite(float(value))
        for value in weights
    ):
        return False
    age = (_as_utc(ahora or datetime.now(timezone.utc)) - _as_utc(model.get("trainedAt"))).total_seconds()
    return 0 <= age <= EDAD_MAXIMA_MODELO_DIAS * 86400

def reordenar_con_modelo_conversion(
    db: Any, products: list[dict], user_id: str | None = None,
    visitor_id: str | None = None, placement: str = "home",
) -> tuple[list[dict], str | None]:
    """Aplica el modelo validado sin bloquear el ranking híbrido de respaldo."""
    model = db["ml_conversion_models"].find_one(
        {"_id": "active_conversion", "active": True}
    )
    if not modelo_conversion_utilizable(model):
        return products, None
    weights = model["weights"]

    now = datetime.now(timezone.utc)
    visitor_hash = (
        hashlib.sha256(visitor_id.encode("utf-8")).hexdigest()
        if visitor_id else None
    )
    context = obtener_contexto_usuario_conversion(
        db, user_id, visitor_hash, now
    )
    reference = context["reference_price"]
    category_affinity = context["categories"]
    scored = []
    for position, product in enumerate(products):
        product_id = str(product.get("_id") or "")
        category = str(product.get("category") or "")
        # Evalúa todos los candidatos en una posición neutral para no premiar
        # repetidamente a los productos que ya ocupaban los primeros lugares.
        vector = construir_vector_conversion(
            product, placement, 5,
            category_affinity.get(category, 0), reference, now,
        )
        score = sigmoid(sum(float(w) * x for w, x in zip(weights, vector)))
        scored.append((score, position, product))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in scored], str(model.get("version") or "unknown")
