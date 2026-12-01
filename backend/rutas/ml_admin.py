from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query

from backend.middleware.autorizacion import requerir_administrador
from backend.logica.ml_conversion_modelo import modelo_conversion_utilizable
from backend.rutas.autenticacion import obtener_db

router_admin_ml = APIRouter(
    prefix="/api/admin/ml",
    tags=["Aprendizaje automático"],
    dependencies=[Depends(requerir_administrador)],
)


@router_admin_ml.get("/status")
def estado_modelo_ml(db=Depends(obtener_db)):
    modelo = db["ml_recommendation_models"].find_one(
        {"_id": "active", "active": True},
        {"_id": 0, "version": 1, "trainedAt": 1, "metrics": 1,
         "samples": 1, "positive": 1, "negative": 1},
    )
    hoy = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    monitoreo = db["ml_recommendation_monitoring"].find_one(
        {"_id": hoy}, {"_id": 0}
    ) or {}
    requests = int(monitoreo.get("requests") or 0)
    monitoreo["averageCategoriesPerResponse"] = round(
        int(monitoreo.get("categorySlots") or 0) / requests, 3
    ) if requests else 0.0
    history = list(db["ml_recommendation_models"].find(
        {"_id": {"$ne": "active"}},
        {"_id": 0, "version": 1, "trainedAt": 1, "metrics": 1,
         "samples": 1, "positive": 1, "negative": 1},
    ).sort("trainedAt", -1).limit(10))
    desde_7d = (datetime.now(timezone.utc) - timedelta(days=6)).strftime("%Y-%m-%d")
    feedback = list(db["ml_recommendation_feedback"].find(
        {"date": {"$gte": desde_7d}}, {"_id": 0, "date": 1, "modelVersion": 1,
                        "impressions": 1, "clicks": 1}
    ).sort([("date", -1)]).limit(100))
    for item in feedback:
        impressions = int(item.get("impressions") or 0)
        item["observedClickRatio"] = round(int(item.get("clicks") or 0) / impressions, 4) if impressions else 0.0
    modelo_conversion = db["ml_conversion_models"].find_one(
        {"_id": "active_conversion", "active": True},
        {"_id": 0, "version": 1, "trainedAt": 1, "metrics": 1,
         "samples": 1, "positive": 1, "negative": 1, "objective": 1,
         "featureSchemaVersion": 1, "features": 1, "weights": 1},
    )
    conversion_disponible = modelo_conversion_utilizable(modelo_conversion)
    modelo_conversion_publico = (
        {key: value for key, value in modelo_conversion.items()
         if key not in {"features", "weights"}}
        if modelo_conversion else None
    )
    return {
        "conversionModelAvailable": conversion_disponible,
        "conversionModelState": (
            "ready" if conversion_disponible
            else "stale_or_invalid" if modelo_conversion else "not_trained"
        ),
        "conversionModel": modelo_conversion_publico,
        "modelAvailable": modelo is not None,
        "model": modelo,
        "history": history,
        "monitoring": monitoreo,
        "feedbackByVersion": feedback,
        "trainingMode": "scheduled_cloud_run_job",
    }


@router_admin_ml.get("/diagnostics")
def diagnostico_ml(db=Depends(obtener_db)):
    from backend.logica.ml_diagnosticos_admin import construir_diagnostico_ml

    return construir_diagnostico_ml(db)


@router_admin_ml.get("/attribution-audit")
def auditoria_atribucion_recomendaciones(
    limit: int = Query(default=20000, ge=1000, le=50000),
    db=Depends(obtener_db),
):
    """Métricas agregadas de atribución; no expone eventos ni datos personales."""
    from backend.logica.ml_atribucion_auditoria import auditar_atribucion_en_db

    return auditar_atribucion_en_db(db, limite=limit)
