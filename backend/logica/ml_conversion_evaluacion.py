"""Entrenamiento numérico y métricas del modelo de conversión."""
from __future__ import annotations

import math

from backend.logica.ml_conversion_features import FEATURES_CONVERSION


def sigmoid(value: float) -> float:
    value = max(-30.0, min(30.0, value))
    return 1.0 / (1.0 + math.exp(-value))


def filas_conversion_validas(rows: list[dict]) -> bool:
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


def ajustar_modelo_conversion(
    rows: list[dict], epochs: int = 250, learning_rate: float = 0.05,
) -> list[float]:
    weights = [0.0] * len(FEATURES_CONVERSION)
    count = float(len(rows))
    for _ in range(epochs):
        gradients = [0.0] * len(weights)
        for row in rows:
            features = row["features"]
            error = sigmoid(sum(w * x for w, x in zip(weights, features))) - int(row["label"])
            for index, value in enumerate(features):
                gradients[index] += error * float(value) / count
        for index in range(1, len(weights)):
            gradients[index] += 0.001 * weights[index]
        weights = [w - learning_rate * g for w, g in zip(weights, gradients)]
    return weights


def evaluar_modelo_conversion(weights: list[float], rows: list[dict], baseline: float) -> dict:
    scored = [
        (sigmoid(sum(w * float(x) for w, x in zip(weights, row["features"]))), int(row["label"]))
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
    for (probability, _), row in zip(scored, rows):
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
        ideal_dcg = sum(label / math.log2(rank + 2) for rank, label in enumerate(ideal[:5]))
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
