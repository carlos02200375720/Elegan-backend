"""Entrenamiento, evaluación e inferencia aislados del modelo de conversión."""
from __future__ import annotations

import math
import uuid
from datetime import datetime, timezone
from statistics import median
from typing import Any

from backend.logica.ml_conversion_features import (
    FEATURES_CONVERSION, construir_vector_conversion,
)
from backend.logica.ml_dataset import _global_stats, construir_dataset

VERSION_ESQUEMA_FEATURES = 2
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


def _sigmoid(value: float) -> float:
    value = max(-30.0, min(30.0, value))
    return 1.0 / (1.0 + math.exp(-value))


def _valid_rows(rows: list[dict]) -> bool:
    for row in rows:
        features = row.get("features")
        if not isinstance(features, list) or len(features) != len(FEATURES_CONVERSION):
            return False
        if row.get("label") not in (0, 1):
            return False
        if any(
            isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(float(value))
            for value in features
        ):
            return False
    return True


def _fit(rows: list[dict], epochs: int = 250, learning_rate: float = 0.05) -> list[float]:
    weights = [0.0] * len(FEATURES_CONVERSION)
    count = float(len(rows))
    for _ in range(epochs):
        gradients = [0.0] * len(weights)
        for row in rows:
            features = row["features"]
            error = _sigmoid(sum(w * x for w, x in zip(weights, features))) - int(row["label"])
            for index, value in enumerate(features):
                gradients[index] += error * float(value) / count
        for index in range(1, len(weights)):
            gradients[index] += 0.001 * weights[index]
        weights = [w - learning_rate * g for w, g in zip(weights, gradients)]
    return weights


def _evaluate(weights: list[float], rows: list[dict], baseline: float) -> dict:
    scored = [
        (_sigmoid(sum(w * float(x) for w, x in zip(weights, row["features"]))), int(row["label"]))
        for row in rows
    ]
    positives = sum(label for _, label in scored)
    negatives = len(scored) - positives
    if not positives or not negatives:
        return {"samples": len(rows), "aucRoc": None, "logLoss": None}
    ranked = sorted(scored, key=lambda item: item[0])
    rank_sum = 0.0
    index = 0
    while index < len(ranked):
        end = index + 1
        while end < len(ranked) and ranked[end][0] == ranked[index][0]:
            end += 1
        average_rank = ((index + 1) + end) / 2.0
        rank_sum += average_rank * sum(label for _, label in ranked[index:end])
        index = end
    auc = (rank_sum - positives * (positives + 1) / 2) / (positives * negatives)
    loss = brier = 0.0
    for probability, label in scored:
        bounded = max(1e-12, min(1 - 1e-12, probability))
        loss -= label * math.log(bounded) + (1 - label) * math.log(1 - bounded)
        brier += (probability - label) ** 2
    groups: dict[str, list[tuple[float, int, int]]] = {}
    for probability, row in zip([item[0] for item in scored], rows):
        request_id = str(row.get("recommendationRequestId") or "")
        if request_id:
            try:
                position = int(row.get("position") or 0)
            except (TypeError, ValueError):
                position = 0
            groups.setdefault(request_id, []).append(
                (probability, int(row["label"]), position)
            )
    ndcg_values = []
    baseline_ndcg_values = []
    for group in groups.values():
        ideal = sorted((label for _, label, _ in group), reverse=True)
        ideal_dcg = sum(
            label / math.log2(rank + 2)
            for rank, label in enumerate(ideal[:5])
        )
        if ideal_dcg <= 0:
            continue
        predicted = sorted(group, key=lambda item: item[0], reverse=True)[:5]
        baseline_ranked = sorted(group, key=lambda item: item[2])[:5]
        ndcg_values.append(sum(
            label / math.log2(rank + 2)
            for rank, (_, label, _) in enumerate(predicted)
        ) / ideal_dcg)
        baseline_ndcg_values.append(sum(
            label / math.log2(rank + 2)
            for rank, (_, label, _) in enumerate(baseline_ranked)
        ) / ideal_dcg)
    return {
        "samples": len(rows), "positive": positives, "negative": negatives,
        "aucRoc": round(auc, 4), "logLoss": round(loss / len(rows), 6),
        "baselineLogLoss": round(baseline, 6),
        "brierScore": round(brier / len(rows), 6),
        "ndcgAt5": round(sum(ndcg_values) / len(ndcg_values), 4) if ndcg_values else None,
        "positionBaselineNdcgAt5": round(sum(baseline_ndcg_values) / len(baseline_ndcg_values), 4) if baseline_ndcg_values else None,
        "rankingGroups": len(ndcg_values),
    }


def entrenar_modelo_conversion(db: Any, limite: int = 100000) -> dict:
    """Publica solo si hay etiquetas completas y mejora sobre el baseline temporal."""
    dataset = construir_dataset(db, limite)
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
    if not _valid_rows(rows):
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
    weights = _fit(train_rows)
    prevalence = sum(int(row["label"]) for row in train_rows) / len(train_rows)
    prevalence = max(1e-12, min(1 - 1e-12, prevalence))
    baseline = -(
        prevalence * math.log(prevalence)
        + (1 - prevalence) * math.log(1 - prevalence)
    )
    metrics = _evaluate(weights, test_rows, baseline)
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
    db: Any, products: list[dict], affinity: dict,
    reference_prices: list[float], placement: str = "home",
) -> tuple[list[dict], str | None]:
    """Aplica el modelo validado sin bloquear el ranking híbrido de respaldo."""
    model = db["ml_conversion_models"].find_one(
        {"_id": "active_conversion", "active": True}
    )
    if not modelo_conversion_utilizable(model):
        return products, None
    weights = model["weights"]

    sales, engagement = _global_stats(db)
    reference = median(reference_prices) if reference_prices else 0.0
    now = datetime.now(timezone.utc)
    scored = []
    for position, product in enumerate(products):
        product_id = str(product.get("_id") or "")
        category = str(product.get("category") or "")
        # Evalúa todos los candidatos en una posición neutral para no premiar
        # repetidamente a los productos que ya ocupaban los primeros lugares.
        vector = construir_vector_conversion(
            product, placement, 5,
            sales.get(product_id, 0), engagement.get(product_id, 0),
            affinity.get(category, 0), reference, now,
        )
        score = _sigmoid(sum(float(w) * x for w, x in zip(weights, vector)))
        scored.append((score, position, product))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in scored], str(model.get("version") or "unknown")
