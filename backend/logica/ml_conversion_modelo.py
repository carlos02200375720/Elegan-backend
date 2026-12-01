"""Entrenamiento separado del modelo de conversión atribuida."""
from __future__ import annotations

import math
import uuid
from datetime import datetime, timezone
from typing import Any

from backend.logica.ml_dataset import construir_dataset

FEATURES_CONVERSION = (
    "bias", "position_normalized", "placement_home",
    "placement_catalog", "placement_detail",
)


def _as_utc(value: Any) -> datetime:
    if not isinstance(value, datetime):
        return datetime.min.replace(tzinfo=timezone.utc)
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _sigmoid(value: float) -> float:
    value = max(-30.0, min(30.0, value))
    return 1.0 / (1.0 + math.exp(-value))


def _fit(rows: list[dict], epochs: int = 500, learning_rate: float = 0.03) -> list[float]:
    weights = [0.0] * len(FEATURES_CONVERSION)
    positives = max(1, sum(row["label"] == 1 for row in rows))
    negatives = max(1, sum(row["label"] == 0 for row in rows))
    for _ in range(epochs):
        gradients = [0.0] * len(weights)
        for row in rows:
            features = row["features"]
            label = int(row["label"])
            error = _sigmoid(sum(w * x for w, x in zip(weights, features))) - label
            weight = 0.5 / (positives if label else negatives)
            for i, value in enumerate(features):
                gradients[i] += error * value * weight
        weights = [w - learning_rate * g for w, g in zip(weights, gradients)]
    return weights


def _evaluate(weights: list[float], rows: list[dict]) -> dict:
    scored = [
        (_sigmoid(sum(w * x for w, x in zip(weights, row["features"]))), int(row["label"]))
        for row in rows
    ]
    positives = sum(label for _, label in scored)
    negatives = len(scored) - positives
    if not positives or not negatives:
        return {"samples": len(rows), "aucRoc": None, "logLoss": None, "precision": 0.0}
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
    tp = fp = 0
    loss = 0.0
    for probability, label in scored:
        predicted = probability >= 0.5
        tp += predicted and bool(label)
        fp += predicted and not bool(label)
        p = max(1e-12, min(1 - 1e-12, probability))
        loss -= label * math.log(p) + (1 - label) * math.log(1 - p)
    return {
        "samples": len(rows),
        "aucRoc": round(auc, 4),
        "logLoss": round(loss / len(rows), 6),
        "precision": round(tp / max(1, tp + fp), 4),
    }


def entrenar_modelo_conversion(db: Any, limite: int = 100000) -> dict:
    """Entrena y publica solo en la colección aislada de conversión."""
    dataset = construir_dataset(db, limite)
    rows = sorted(
        dataset.get("conversionRows", []),
        key=lambda row: _as_utc(row.get("occurredAt")),
    )
    positives = sum(int(row.get("label", 0)) == 1 for row in rows)
    negatives = sum(int(row.get("label", 0)) == 0 for row in rows)
    if not dataset.get("conversionNegativeLabelsComplete"):
        return {"published": False, "reason": "INCOMPLETE_NEGATIVE_LABELS",
                "positive": positives, "negative": negatives}
    if positives < 30 or negatives < 30:
        return {"published": False, "reason": "INSUFFICIENT_ATTRIBUTED_CONVERSIONS",
                "positive": positives, "negative": negatives}
    split = max(1, min(len(rows) - 1, int(len(rows) * 0.8)))
    train_rows, test_rows = rows[:split], rows[split:]
    if (len({int(row["label"]) for row in train_rows}) < 2
            or len({int(row["label"]) for row in test_rows}) < 2):
        return {"published": False, "reason": "INVALID_TEMPORAL_SPLIT",
                "positive": positives, "negative": negatives}
    weights = _fit(train_rows)
    metrics = _evaluate(weights, test_rows)
    if metrics["aucRoc"] is None or metrics["aucRoc"] < 0.60 or metrics["logLoss"] > 0.90:
        return {"published": False, "reason": "CONVERSION_MODEL_QUALITY_GATE_FAILED",
                "metrics": metrics, "positive": positives, "negative": negatives}
    version = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:8]
    trained_at = datetime.now(timezone.utc)
    model = {
        "_id": "conversion:" + version, "version": version,
        "objective": "attributed_purchase_conversion",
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
