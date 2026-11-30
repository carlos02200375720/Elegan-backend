from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from backend.middleware.autorizacion import requerir_administrador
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
    feedback = list(db["ml_recommendation_feedback"].find(
        {"date": hoy}, {"_id": 0, "date": 1, "modelVersion": 1,
                        "impressions": 1, "clicks": 1}
    ))
    for item in feedback:
        impressions = int(item.get("impressions") or 0)
        item["observedClickRatio"] = round(int(item.get("clicks") or 0) / impressions, 4) if impressions else 0.0
    return {
        "modelAvailable": modelo is not None,
        "model": modelo,
        "history": history,
        "monitoring": monitoreo,
        "feedbackByVersion": feedback,
        "trainingMode": "external_job",
    }
