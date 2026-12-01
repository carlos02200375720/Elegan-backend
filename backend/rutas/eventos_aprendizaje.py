import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException

from backend.logica.autenticacion import verificar_token
from backend.logica.eventos_aprendizaje import (
    inicializar_indices_eventos_aprendizaje,
    registrar_lote_eventos_aprendizaje,
)
from backend.modelo.eventos_aprendizaje import DiagnosticoFalloColaAndroid, LoteEventosAprendizaje
from backend.rutas.autenticacion import obtener_db

router_eventos_aprendizaje = APIRouter(
    prefix="/api/movil/learning-events", tags=["Eventos de aprendizaje"]
)


@router_eventos_aprendizaje.post("/diagnostics", status_code=202)
def recibir_diagnostico_fallo_cola(
    datos: DiagnosticoFalloColaAndroid,
    db=Depends(obtener_db),
):
    """Recibe solo contadores operativos; no guarda eventos, visitantes ni identidades."""
    ahora = datetime.now(timezone.utc)
    dia = ahora.strftime("%Y-%m-%d")
    queue = datos.queue_diagnostics
    incrementos = {
        "failureReports": 1,
        f"failureTypes.{datos.failure_type}": 1,
    }
    if datos.http_status is not None:
        incrementos[f"httpStatuses.{datos.http_status}"] = 1
    try:
        db["ml_android_queue_metrics"].update_one(
            {"_id": dia},
            {
                "$inc": incrementos,
                "$max": {
                    "pendingMax": queue.pending_count,
                    "oldestPendingAgeSecondsMax": queue.oldest_pending_age_seconds,
                    "workerAttemptMax": queue.worker_attempt,
                },
                "$set": {"date": dia, "lastErrorAt": ahora},
            },
            upsert=True,
        )
    except Exception:
        logging.getLogger("elegan.ml").exception("Falló la telemetría de error de cola Android.")
    return {"accepted": True}


@router_eventos_aprendizaje.post("", status_code=202)
def recibir_eventos_aprendizaje(
    datos: LoteEventosAprendizaje,
    authorization: str | None = Header(default=None),
    db=Depends(obtener_db),
):
    user_id = None
    if authorization:
        if not authorization.startswith("Bearer ") or not authorization[7:].strip():
            raise HTTPException(status_code=401, detail="INVALID_AUTHORIZATION")
        usuario = verificar_token(authorization[7:].strip(), db, "movil")
        user_id = str(usuario["_id"])

    visitor_id = datos.visitor_id
    try:
        resultado = registrar_lote_eventos_aprendizaje(
            db,
            [evento.model_dump(by_alias=True, exclude_none=True) for evento in datos.events],
            user_id=user_id,
            visitor_id=visitor_id,
        )
    except HTTPException as error:
        dia = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        try:
            db["ml_event_ingestion_metrics"].update_one(
                {"_id": dia},
                {"$inc": {"failedBatches": 1,
                          f"errorsByStatus.{error.status_code}": 1},
                 "$set": {"date": dia, "lastErrorAt": datetime.now(timezone.utc)}},
                upsert=True,
            )
        except Exception:
            logging.getLogger("elegan.ml").exception("Falló la telemetría de errores de ingesta.")
        raise
    dia = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        db["ml_event_ingestion_metrics"].update_one(
            {"_id": dia},
            {"$inc": {
                "batches": 1,
                "acceptedEvents": int(resultado.get("accepted") or 0),
                "duplicateEvents": int(resultado.get("duplicates") or 0),
            },
             "$set": {"date": dia, "lastReceivedAt": datetime.now(timezone.utc)}},
            upsert=True,
        )
    except Exception:
        logging.getLogger("elegan.ml").exception("Falló la telemetría de ingesta aceptada.")
    if datos.queue_diagnostics is not None:
        queue = datos.queue_diagnostics
        ahora = datetime.now(timezone.utc)
        dia = ahora.strftime("%Y-%m-%d")
        try:
            db["ml_android_queue_metrics"].update_one(
                {"_id": dia},
                {
                    "$inc": {
                        "reports": 1,
                        "reportedPendingTotal": queue.pending_count,
                        "reportedBatchSizeTotal": queue.batch_size,
                    },
                    "$max": {
                        "pendingMax": queue.pending_count,
                        "oldestPendingAgeSecondsMax": queue.oldest_pending_age_seconds,
                        "workerAttemptMax": queue.worker_attempt,
                    },
                    "$set": {"date": dia, "lastReportedAt": ahora},
                },
                upsert=True,
            )
        except Exception:
            logging.getLogger("elegan.ml").exception("Falló la telemetría de la cola Android.")
    return resultado
