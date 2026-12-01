"""Diagnósticos agregados y seguros del sistema de aprendizaje automático."""
from datetime import datetime, timedelta, timezone


def construir_diagnostico_ml(db):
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
        {}, {"_id": 0, "model": 1, "status": 1, "trigger": 1, "startedAt": 1,
             "finishedAt": 1, "durationSeconds": 1, "version": 1,
             "reason": 1, "errorType": 1, "samples": 1, "positive": 1,
             "negative": 1, "metrics": 1}
    ).sort("startedAt", -1).limit(10))
    perfiles = db["ml_user_interest_profiles"]
    senales = db["ml_user_interest_signals"]
    ultimo_perfil = perfiles.find_one(
        {}, {"_id": 0, "lastEventAt": 1}, sort=[("lastEventAt", -1)]
    )
    cola_perfiles = db["ml_profile_projection_queue"]
    estado_cola_perfiles = {
        "pending": cola_perfiles.count_documents({"status": "pending"}),
        "applied": cola_perfiles.count_documents({"status": "applied"}),
        "deadLetter": cola_perfiles.count_documents({"status": "dead_letter"}),
        "orphaned": cola_perfiles.count_documents({"status": "orphaned"}),
    }
    aprendizaje_individual = {
        "available": True,
        "profiles": perfiles.count_documents({}),
        "userProfiles": perfiles.count_documents({"identityType": "user"}),
        "visitorProfiles": perfiles.count_documents({"identityType": "visitor"}),
        "learnedSignals": senales.count_documents({"sourceEventId": {"$exists": True}}),
        "lastActivityAt": (ultimo_perfil or {}).get("lastEventAt"),
        "updateMode": "event_driven_per_identity",
    }
    return {
        "measuredAt": ahora.isoformat(),
        "individualLearning": aprendizaje_individual,
        "profileProjectionQueue": estado_cola_perfiles,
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
            "available": bool(inferencia_hoy and int(inferencia_hoy.get("requests") or 0) > 0),
            "hasData": bool(inferencia_hoy and int(inferencia_hoy.get("requests") or 0) > 0),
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
            "available": bool(cola_hoy and int(cola_hoy.get("reports") or 0) > 0),
            "hasReports": bool(cola_hoy and int(cola_hoy.get("reports") or 0) > 0),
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
            "available": bool(ejecuciones),
            "hasRuns": bool(ejecuciones),
            "recentRuns": ejecuciones,
        },
    }
