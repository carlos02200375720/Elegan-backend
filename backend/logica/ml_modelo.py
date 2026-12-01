"""Entrenamiento, evaluación e inferencia del modelo de ranking."""
from __future__ import annotations

import math
import uuid
from datetime import datetime, timezone
from statistics import median
from typing import Any

from backend.logica.ml_dataset import (
    FEATURES, _features, _global_stats, construir_dataset,
)

def _sigmoid(value: float) -> float:
    value = max(-30.0, min(30.0, value))
    return 1.0 / (1.0 + math.exp(-value))


def _train(rows: list[dict], epochs: int = 350, learning_rate: float = 0.08) -> list[float]:
    weights = [0.0] * len(FEATURES)
    positives = max(1, sum(row["label"] == 1 for row in rows))
    negatives = max(1, sum(row["label"] == 0 for row in rows))
    for _ in range(epochs):
        gradients = [0.0] * len(weights)
        for row in rows:
            x, y = row["features"], row["label"]
            error = _sigmoid(sum(w*v for w, v in zip(weights, x))) - y
            class_weight = 0.5 / (positives if y else negatives)
            for index, value in enumerate(x):
                gradients[index] += error * value * class_weight
        weights = [w - learning_rate * g for w, g in zip(weights, gradients)]
    return weights


def _evaluate(
    weights: list[float],
    rows: list[dict],
    catalog_count: int = 0,
    baseline_prevalence: float | None = None,
) -> dict:
    if not rows:
        return {
            "samples": 0, "accuracy": 0.0, "precision": 0.0, "recall": 0.0,
            "logLoss": None, "aucRoc": None,
            "productCoverage": 0.0, "categoryDiversity": 0.0,
        }

    probabilities = [
        _sigmoid(sum(w * value for w, value in zip(weights, row["features"])))
        for row in rows
    ]
    labels = [int(row["label"]) for row in rows]
    tp = fp = fn = correct = 0
    loss = 0.0
    for probability, actual in zip(probabilities, labels):
        predicted = probability >= 0.5
        correct += predicted == bool(actual)
        tp += predicted and bool(actual)
        fp += predicted and not bool(actual)
        fn += (not predicted) and bool(actual)
        bounded = max(1e-12, min(1.0 - 1e-12, probability))
        loss -= actual * math.log(bounded) + (1 - actual) * math.log(1 - bounded)

    positives = sum(labels)
    negatives = len(labels) - positives
    baseline_rate = (
        positives / len(labels)
        if baseline_prevalence is None
        else float(baseline_prevalence)
    )
    prevalence = max(1e-12, min(1.0 - 1e-12, baseline_rate))
    baseline_log_loss = -sum(
        label * math.log(prevalence) + (1 - label) * math.log(1 - prevalence)
        for label in labels
    ) / len(labels)
    baseline_brier = sum((prevalence - label) ** 2 for label in labels) / len(labels)
    model_brier = sum((probability - label) ** 2 for probability, label in zip(probabilities, labels)) / len(labels)
    auc = None
    if positives and negatives:
        ranked = sorted(zip(probabilities, labels), key=lambda item: item[0])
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

    unique_products = {str(row.get("productId")) for row in rows if row.get("productId")}
    unique_categories = {str(row.get("category")) for row in rows if row.get("category")}
    return {
        "samples": len(rows),
        "accuracy": round(correct / len(rows), 4),
        "precision": round(tp / max(1, tp + fp), 4),
        "recall": round(tp / max(1, tp + fn), 4),
        "logLoss": round(loss / len(rows), 6),
        "baselineLogLoss": round(baseline_log_loss, 6),
        "logLossImprovementVsPrevalence": round(baseline_log_loss - loss / len(rows), 6),
        "brierScore": round(model_brier, 6),
        "baselineBrierScore": round(baseline_brier, 6),
        "brierImprovementVsPrevalence": round(baseline_brier - model_brier, 6),
        "aucRoc": round(auc, 4) if auc is not None else None,
        "productCoverage": round(len(unique_products) / max(1, catalog_count), 4),
        "categoryDiversity": round(len(unique_categories) / max(1, len(unique_products)), 4),
    }

def entrenar_y_publicar(db: Any, limite: int = 100000, dataset: dict | None = None) -> dict:
    dataset = dataset if dataset is not None else construir_dataset(db, limite)
    rows = dataset["rows"]
    if dataset["positive"] < 20 or dataset["negative"] < 20:
        return {"published": False, "reason": "INSUFFICIENT_LABELS",
                "positive": dataset["positive"], "negative": dataset["negative"]}
    split = max(1, min(len(rows)-1, int(len(rows)*0.8)))
    train_rows, test_rows = rows[:split], rows[split:]
    if len({r["label"] for r in train_rows}) < 2 or len({r["label"] for r in test_rows}) < 2:
        return {"published": False, "reason": "INVALID_TEMPORAL_SPLIT",
                "positive": dataset["positive"], "negative": dataset["negative"]}
    weights = _train(train_rows)
    train_prevalence = sum(int(row["label"]) for row in train_rows) / len(train_rows)
    metrics = _evaluate(
        weights, test_rows, dataset.get("catalogCount", 0),
        baseline_prevalence=train_prevalence,
    )
    if metrics["aucRoc"] is None or metrics["aucRoc"] < 0.55 or metrics["precision"] <= 0:
        return {"published": False, "reason": "MODEL_QUALITY_GATE_FAILED",
                "metrics": metrics}
    version = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:8]
    trained_at = datetime.now(timezone.utc)
    history = {"_id": version, "version": version, "features": list(FEATURES),
               "weights": weights, "metrics": metrics, "samples": len(rows),
               "positive": dataset["positive"], "negative": dataset["negative"],
               "trainedAt": trained_at, "active": False}
    db["ml_recommendation_models"].insert_one(history)
    active = {**history, "_id": "active", "active": True}
    db["ml_recommendation_models"].replace_one({"_id": "active"}, active, upsert=True)
    return {"published": True, "version": version, "metrics": metrics,
            "samples": len(rows), "positive": dataset["positive"], "negative": dataset["negative"]}


def reordenar_con_modelo(db: Any, products: list[dict], affinity: dict,
                         reference_prices: list[float], placement: str = "home") -> tuple[list[dict], str | None]:
    model = db["ml_recommendation_models"].find_one({"_id": "active", "active": True})
    if not model or len(model.get("weights", [])) != len(FEATURES):
        return products, None
    sales, engagement = _global_stats(db)
    reference = median(reference_prices) if reference_prices else 0.0
    now = datetime.now(timezone.utc)
    weights = model["weights"]
    scored = []
    for product in products:
        vector = _features(product, sales, engagement, affinity, reference, now, placement)
        score = _sigmoid(sum(w*v for w, v in zip(weights, vector)))
        scored.append((score, product))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    ordered = [item for _, item in scored]
    day = now.strftime("%Y-%m-%d")
    categories = {str(item.get("category") or "") for item in ordered if item.get("category")}
    db["ml_recommendation_monitoring"].update_one(
        {"_id": day},
        {"$inc": {"requests": 1, "recommendedItems": len(ordered),
                  "categorySlots": len(categories)},
         "$setOnInsert": {"date": day, "modelVersion": str(model.get("version") or "unknown")},
         "$set": {"lastObservedAt": now}},
        upsert=True,
    )
    return ordered, str(model.get("version") or "unknown")
