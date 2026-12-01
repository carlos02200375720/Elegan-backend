"""Telemetría agregada de inferencia; no guarda identidades ni resultados por usuario."""
import logging
from time import perf_counter
from datetime import datetime, timezone
from typing import Any


def registrar_inferencia_recomendacion(
    db: Any,
    *,
    placement: str,
    endpoint: str,
    duracion_ms: float,
    resultado: dict | None = None,
    error_tipo: str | None = None,
) -> None:
    """Registra volumen, latencia, fallback, errores y versiones realmente usadas."""
    try:
        ahora = datetime.now(timezone.utc)
        dia = ahora.strftime("%Y-%m-%d")
        datos = resultado or {}
        algoritmo = str(datos.get("rankingAlgorithm") or "legacy_or_unknown")
        interes = str(datos.get("interestModelVersion") or "")
        conversion = str(datos.get("conversionModelVersion") or "")
        campos = {
            "requests": 1,
            f"endpoints.{endpoint}": 1,
            f"placements.{placement}": 1,
            f"algorithms.{algoritmo}": 1,
            "latencyMsTotal": max(0, round(duracion_ms, 3)),
        }
        if error_tipo:
            campos["errors"] = 1
            campos[f"errorsByType.{error_tipo[:80]}"] = 1
        elif algoritmo == "hybrid_fallback" or algoritmo == "legacy_or_unknown":
            campos["fallbackRequests"] = 1
        else:
            campos["mlRequests"] = 1
        if interes:
            campos["interestModelRequests"] = 1
        if conversion:
            campos["conversionModelRequests"] = 1
        if duracion_ms < 50:
            bucket = "lt50"
        elif duracion_ms < 100:
            bucket = "50to99"
        elif duracion_ms < 250:
            bucket = "100to249"
        elif duracion_ms < 500:
            bucket = "250to499"
        elif duracion_ms < 1000:
            bucket = "500to999"
        else:
            bucket = "gte1000"
        campos[f"latencyBuckets.{bucket}"] = 1
        db["ml_inference_metrics"].update_one(
            {"_id": dia},
            {"$inc": campos,
             "$max": {"latencyMsMax": max(0, round(duracion_ms, 3))},
             "$set": {"date": dia, "lastObservedAt": ahora}},
            upsert=True,
        )
        if interes or conversion:
            key = f"{dia}:{interes or 'none'}:{conversion or 'none'}"
            db["ml_inference_model_usage"].update_one(
                {"_id": key},
                {"$inc": {"requests": 1, **({"interestRequests": 1} if interes else {}),
                          **({"conversionRequests": 1} if conversion else {})},
                 "$set": {"date": dia, "interestModelVersion": interes or None,
                          "conversionModelVersion": conversion or None,
                          "lastObservedAt": ahora}},
                upsert=True,
            )
    except Exception:
        logging.getLogger("elegan.ml").exception(
            "No se pudieron guardar las métricas agregadas de inferencia."
        )



def ejecutar_recomendacion_observada(
    db: Any,
    funcion,
    *args,
    placement: str,
    endpoint: str,
    **kwargs,
):
    """Ejecuta una ruta de recomendación y registra éxito, latencia o excepción."""
    started = perf_counter()
    try:
        resultado = funcion(db, *args, **kwargs)
    except Exception as error:
        registrar_inferencia_recomendacion(
            db, placement=placement, endpoint=endpoint,
            duracion_ms=(perf_counter() - started) * 1000,
            error_tipo=type(error).__name__,
        )
        raise
    registrar_inferencia_recomendacion(
        db, placement=placement, endpoint=endpoint,
        duracion_ms=(perf_counter() - started) * 1000,
        resultado=resultado if isinstance(resultado, dict) else {},
    )
    return resultado
