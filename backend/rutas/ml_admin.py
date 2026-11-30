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
    hoy = __import__("datetime").datetime.now(
        __import__("datetime").timezone.utc
    ).strftime("%Y-%m-%d")
    monitoreo = db["ml_recommendation_monitoring"].find_one(
        {"_id": hoy}, {"_id": 0}
    ) or {}
    return {
        "modelAvailable": modelo is not None,
        "model": modelo,
        "monitoring": monitoreo,
        "trainingMode": "external_job",
    }
