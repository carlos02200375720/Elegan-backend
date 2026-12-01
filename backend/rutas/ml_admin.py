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
        "trainingMode": "external_job",
    }


@router_admin_ml.get("/diagnostics")
def diagnostico_ml(db=Depends(obtener_db)):
    """Conteos operativos acotados; nunca devuelve eventos ni identidades."""
    ahora = datetime.now(timezone.utc)
    desde_7 = ahora - timedelta(days=7)
    desde_30 = ahora - timedelta(days=30)
    tipos = (
        "recommendation_impression", "recommendation_click", "add_to_cart",
        "product_view", "like", "save", "share",
    )
    eventos = db["learning_events"]
    conteos = {
        tipo: {
            "last7Days": eventos.count_documents(
                {"eventType": tipo, "receivedAt": {"$gte": desde_7}}
            ),
            "last30Days": eventos.count_documents(
                {"eventType": tipo, "receivedAt": {"$gte": desde_30}}
            ),
        }
        for tipo in tipos
    }
    ultimo = eventos.find_one(
        {}, {"_id": 0, "receivedAt": 1, "eventType": 1},
        sort=[("receivedAt", -1)],
    )
    compras = db["recommendation_events"]
    compras_verificadas = compras.count_documents({
        "eventType": "purchase_verified", "occurredAt": {"$gte": desde_30}
    })
    compras_canceladas = compras.count_documents({
        "eventType": "purchase_cancelled", "occurredAt": {"$gte": desde_30}
    })
    compras_por_version = list(compras.aggregate([
        {"$match": {
            "eventType": {"$in": ["purchase_verified", "purchase_cancelled"]},
            "occurredAt": {"$gte": desde_30},
            "recommendationAttributions.0": {"$exists": True},
        }},
        {"$unwind": "$recommendationAttributions"},
        {"$match": {"recommendationAttributions.modelVersion": {"$type": "string"}}},
        {"$group": {
            "_id": {
                "orderId": "$orderId",
                "productId": "$productId",
                "modelVersion": "$recommendationAttributions.modelVersion",
                "eventType": "$eventType",
            },
            "quantity": {"$max": "$quantity"},
        }},
        {"$group": {
            "_id": {
                "modelVersion": "$_id.modelVersion",
                "eventType": "$_id.eventType",
            },
            "attributedPurchases": {"$sum": 1},
            "units": {"$sum": "$quantity"},
        }},
        {"$sort": {"_id.modelVersion": 1, "_id.eventType": 1}},
        {"$limit": 100},
    ]))
    hoy = ahora.strftime("%Y-%m-%d")
    monitoreo = db["ml_recommendation_monitoring"].find_one(
        {"_id": hoy}, {"_id": 0}
    ) or {}
    ingesta_hoy = db["ml_event_ingestion_metrics"].find_one(
        {"_id": hoy}, {"_id": 0}
    )
    inferencia_hoy = db["ml_inference_metrics"].find_one(
        {"_id": hoy}, {"_id": 0}
    )
    cola_hoy = db["ml_android_queue_metrics"].find_one(
        {"_id": hoy}, {"_id": 0}
    )
    inferencia_7d = list(db["ml_inference_metrics"].find(
        {"date": {"$gte": (ahora - timedelta(days=6)).strftime("%Y-%m-%d")}},
        {"_id": 0},
    ).sort("date", 1).limit(7))
    uso_modelos_7d = list(db["ml_inference_model_usage"].find(
        {"date": {"$gte": (ahora - timedelta(days=6)).strftime("%Y-%m-%d")}},
        {"_id": 0},
    ).sort("date", -1).limit(30))
    ejecuciones = list(db["ml_training_runs"].find(
        {}, {"_id": 0, "model": 1, "status": 1, "startedAt": 1,
             "finishedAt": 1, "durationSeconds": 1, "version": 1,
             "reason": 1, "errorType": 1, "samples": 1, "positive": 1,
             "negative": 1, "metrics": 1}
    ).sort("startedAt", -1).limit(10))
    return {
        "measuredAt": ahora.isoformat(),
        "windowDays": 30,
        "learningEvents": {
            "total": eventos.count_documents({}),
            "byType": conteos,
            "lastReceivedAt": ultimo.get("receivedAt") if ultimo else None,
            "lastEventType": ultimo.get("eventType") if ultimo else None,
        },
        "commercialEvents": {
            "verifiedPurchasesLast30Days": compras_verificadas,
            "cancelledPurchasesLast30Days": compras_canceladas,
            "attributedByModelVersionLast30Days": [
                {
                    "modelVersion": row["_id"]["modelVersion"],
                    "eventType": row["_id"]["eventType"],
                    "attributedPurchases": row["attributedPurchases"],
                    "units": row["units"],
                }
                for row in compras_por_version
            ],
        },
        "recommendationApiToday": {
            "available": True,
            "hasData": inferencia_hoy is not None,
            "requests": int((inferencia_hoy or {}).get("requests") or 0),
            "mlRequests": int((inferencia_hoy or {}).get("mlRequests") or 0),
            "fallbackRequests": int((inferencia_hoy or {}).get("fallbackRequests") or 0),
            "errors": int((inferencia_hoy or {}).get("errors") or 0),
            "interestModelRequests": int((inferencia_hoy or {}).get("interestModelRequests") or 0),
            "conversionModelRequests": int((inferencia_hoy or {}).get("conversionModelRequests") or 0),
            "latencyMsTotal": (inferencia_hoy or {}).get("latencyMsTotal"),
            "latencyMsMax": (inferencia_hoy or {}).get("latencyMsMax"),
            "latencyBuckets": (inferencia_hoy or {}).get("latencyBuckets", {}),
            "algorithms": (inferencia_hoy or {}).get("algorithms", {}),
            "errorsByType": (inferencia_hoy or {}).get("errorsByType", {}),
            "endpoints": (inferencia_hoy or {}).get("endpoints", {}),
            "placements": (inferencia_hoy or {}).get("placements", {}),
        },
        "eventIngestionToday": {
            "hasData": ingesta_hoy is not None,
            "batches": int((ingesta_hoy or {}).get("batches") or 0),
            "acceptedEvents": int((ingesta_hoy or {}).get("acceptedEvents") or 0),
            "duplicateEvents": int((ingesta_hoy or {}).get("duplicateEvents") or 0),
            "failedBatches": int((ingesta_hoy or {}).get("failedBatches") or 0),
            "errorsByStatus": (ingesta_hoy or {}).get("errorsByStatus", {}),
            "lastReceivedAt": (ingesta_hoy or {}).get("lastReceivedAt"),
        },
        "inferenceHistory7Days": inferencia_7d,
        "modelUsage7Days": uso_modelos_7d,
        "androidOfflineQueue": {
            "available": True,
            "hasReports": cola_hoy is not None,
            "reports": int((cola_hoy or {}).get("reports") or 0),
            "failureReports": int((cola_hoy or {}).get("failureReports") or 0),
            "failureTypes": (cola_hoy or {}).get("failureTypes", {}),
            "httpStatuses": (cola_hoy or {}).get("httpStatuses", {}),
            "lastErrorAt": (cola_hoy or {}).get("lastErrorAt"),
            "pendingMax": (cola_hoy or {}).get("pendingMax"),
            "reportedPendingTotal": (cola_hoy or {}).get("reportedPendingTotal"),
            "reportedBatchSizeTotal": (cola_hoy or {}).get("reportedBatchSizeTotal"),
            "oldestPendingAgeSecondsMax": (cola_hoy or {}).get("oldestPendingAgeSecondsMax"),
            "workerAttemptMax": (cola_hoy or {}).get("workerAttemptMax"),
            "lastReportedAt": (cola_hoy or {}).get("lastReportedAt"),
            "reason": None if cola_hoy else "Todavía no se ha recibido una sincronización con diagnóstico de la cola Android.",
        },
        "trainingExecution": {
            "available": True,
            "recentRuns": ejecuciones,
        },
    }


@router_admin_ml.get("/attribution-audit")
def auditoria_atribucion_recomendaciones(
    limit: int = Query(default=20000, ge=1000, le=50000),
    db=Depends(obtener_db),
):
    """Métricas agregadas de atribución; no expone eventos ni datos personales."""
    from backend.logica.ml_atribucion_auditoria import auditar_atribucion_en_db

    return auditar_atribucion_en_db(db, limite=limit)
