"""Registro compacto y auditable de ejecuciones de entrenamiento ML."""
from datetime import datetime, timezone
from typing import Any
import uuid


def registrar_ejecucion_entrenamiento(
    db: Any, modelo: str, iniciado: datetime, resultado: dict,
    error_tipo: str | None = None,
) -> None:
    """Guarda métricas y estado; no almacena filas, usuarios ni eventos crudos."""
    finalizado = datetime.now(timezone.utc)
    db["ml_training_runs"].insert_one({
        "_id": uuid.uuid4().hex,
        "model": modelo,
        "status": (
            "failed" if error_tipo else
            "published" if resultado.get("published") else "not_published"
        ),
        "startedAt": iniciado,
        "finishedAt": finalizado,
        "durationSeconds": max(0.0, (finalizado - iniciado).total_seconds()),
        "version": resultado.get("version"),
        "reason": resultado.get("reason"),
        "errorType": error_tipo,
        "samples": resultado.get("samples"),
        "positive": resultado.get("positive"),
        "negative": resultado.get("negative"),
        "metrics": resultado.get("metrics"),
    })
