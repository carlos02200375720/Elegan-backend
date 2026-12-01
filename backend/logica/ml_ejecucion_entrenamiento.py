"""Ejecución coordinada del aprendizaje ML en un trabajo programado."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.logica.ml_modelo import entrenar_y_publicar
from backend.logica.ml_dataset import construir_dataset
from backend.logica.ml_conversion_modelo import entrenar_modelo_conversion

logger = logging.getLogger("elegan.ml.training")

LOCK_ID = "scheduled_ml_training"
LOCK_LEASE = timedelta(hours=3)
SUCCESS_COOLDOWN = timedelta(hours=6)
FAILURE_COOLDOWN = timedelta(minutes=15)


def _ahora():
    return datetime.now(timezone.utc)


def _registrar_inicio(db: Any, model: str, run_id: str, started_at: datetime):
    db["ml_training_runs"].insert_one({
        "_id": run_id,
        "runId": run_id,
        "model": model,
        "trigger": "scheduled_cloud_run_job",
        "status": "started",
        "startedAt": started_at,
    })


def _ejecutar_modelo(db: Any, model: str, trainer, dataset: dict) -> dict:
    run_id = str(uuid.uuid4())
    started_at = _ahora()
    try:
        _registrar_inicio(db, model, run_id, started_at)
        result = trainer(db, dataset=dataset)
        finished_at = _ahora()
        published = bool(result.get("published"))
        update = {
            "status": "published" if published else "not_published",
            "finishedAt": finished_at,
            "durationSeconds": round((finished_at - started_at).total_seconds(), 3),
            "reason": result.get("reason"),
            "version": result.get("version"),
            "samples": result.get("samples"),
            "positive": result.get("positive"),
            "negative": result.get("negative"),
            "metrics": result.get("metrics"),
        }
        db["ml_training_runs"].update_one({"_id": run_id}, {"$set": update})
        logger.info(
            "Entrenamiento ML %s terminado: status=%s reason=%s version=%s",
            model, update["status"], update["reason"], update["version"],
        )
        return {"status": update["status"], "published": published, "error": False}
    except Exception as exc:
        finished_at = _ahora()
        try:
            db["ml_training_runs"].update_one(
                {"_id": run_id},
                {"$set": {
                    "status": "failed",
                    "finishedAt": finished_at,
                    "durationSeconds": round((finished_at - started_at).total_seconds(), 3),
                    "errorType": type(exc).__name__,
                    "reason": "TRAINING_EXECUTION_ERROR",
                }},
            )
        except Exception:
            logger.exception("No se pudo guardar el fallo del entrenamiento ML %s.", model)
        logger.exception("Falló el entrenamiento ML del modelo %s.", model)
        return {"status": "failed", "published": False, "error": True}


def ejecutar_entrenamiento_ml_al_arrancar(db: Any) -> dict:
    """Ejecuta ambos entrenadores con exclusión y cooldown distribuido en MongoDB."""
    now = _ahora()
    locks = db["ml_training_locks"]
    locks.update_one(
        {"_id": LOCK_ID},
        {"$setOnInsert": {"lockUntil": now, "nextAllowedAt": now}},
        upsert=True,
    )
    lock = locks.find_one_and_update(
        {
            "_id": LOCK_ID,
            "lockUntil": {"$lte": now},
            "nextAllowedAt": {"$lte": now},
        },
        {"$set": {
            "owner": str(uuid.uuid4()),
            "lockUntil": now + LOCK_LEASE,
            "lastStartedAt": now,
        }},
        return_document=True,
    )
    if lock is None:
        logger.info(
            "Se omite el entrenamiento ML de arranque: otro proceso tiene el bloqueo "
            "o todavía está vigente el intervalo entre ejecuciones."
        )
        return {"started": False, "reason": "LOCKED_OR_COOLDOWN"}

    errores = 0
    publicaciones = 0
    resultados = {}
    try:
        # Una sola lectura consistente del histórico alimenta ambos entrenadores.
        try:
            dataset = construir_dataset(db, limite=100000)
        except Exception as exc:
            logger.exception("No se pudo construir el dataset compartido de ML.")
            for model in ("interest", "conversion"):
                run_id = str(uuid.uuid4())
                started_at = _ahora()
                try:
                    _registrar_inicio(db, model, run_id, started_at)
                    db["ml_training_runs"].update_one(
                        {"_id": run_id},
                        {"$set": {
                            "status": "failed",
                            "finishedAt": _ahora(),
                            "reason": "DATASET_BUILD_FAILED",
                            "errorType": type(exc).__name__,
                        }},
                    )
                except Exception:
                    logger.exception("No se pudo registrar el fallo de dataset para %s.", model)
                errores += 1
            return {
                "started": True, "modelsAttempted": 2,
                "modelsWithExecutionErrors": errores,
                "reason": "DATASET_BUILD_FAILED",
            }

        # Cada modelo tiene su propio registro y su fallo no impide ejecutar el otro.
        for model, trainer in (("interest", entrenar_y_publicar), ("conversion", entrenar_modelo_conversion)):
            result = _ejecutar_modelo(db, model, trainer, dataset)
            resultados[model] = result["status"]
            errores += int(result["error"])
            publicaciones += int(result["published"])
        return {
            "started": True, "modelsAttempted": 2,
            "modelsPublished": publicaciones,
            "modelsWithExecutionErrors": errores, "results": resultados,
        }
    finally:
        completed_at = _ahora()
        locks.update_one(
            {"_id": LOCK_ID, "owner": lock["owner"]},
            {"$set": {
                "lockUntil": completed_at,
                "nextAllowedAt": completed_at + (
                    SUCCESS_COOLDOWN if publicaciones == 2 and errores == 0 else FAILURE_COOLDOWN
                ),
                "lastFinishedAt": completed_at,
                "lastExecutionErrors": errores,
                "lastModelsPublished": publicaciones,
                "lastResults": resultados,
            }},
        )
