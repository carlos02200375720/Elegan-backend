#!/usr/bin/env python3
"""Auditoría de calidad para ML. Solo lectura: no crea ni modifica datos MongoDB."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pymongo import MongoClient
from pymongo.read_preferences import ReadPreference
from pymongo.errors import PyMongoError

MAX_TIME_MS = int(os.getenv("MONGODB_AUDIT_MAX_TIME_MS", "120000"))

SCHEMAS = {
    "products": {"required": ["name", "category", "price", "stock", "isActive"], "dates": ["createdAt", "updatedAt"], "duplicates": []},
    "orders": {"required": ["userId", "items", "createdAt", "status", "paymentMethod", "paymentStatus"], "dates": ["createdAt", "updatedAt", "paymentReviewedAt", "deliveredAt", "proofSubmittedAt"], "duplicates": []},
    "product_views": {"required": ["productId", "eventId", "dedupeKey", "createdAt", "source"], "dates": ["createdAt"], "duplicates": [["eventId"], ["dedupeKey"]]},
    "likes": {"required": ["userId", "productId", "createdAt"], "dates": ["createdAt"], "duplicates": [["userId", "productId"]]},
    "guardadas": {"required": ["userId", "productId", "createdAt"], "dates": ["createdAt"], "duplicates": [["userId", "productId"]]},
    "publication_shares": {"required": ["productId", "createdAt"], "dates": ["createdAt"], "duplicates": [["eventId"], ["legacyVisitorKey"]]},
    "cart": {"required": ["userId", "productId", "quantity", "createdAt"], "dates": ["createdAt", "updatedAt"], "duplicates": []},
    "recommendation_metrics": {"required": ["computedAt", "sales", "likes", "saves", "shares", "views"], "dates": ["computedAt"], "duplicates": []},
    "announcements": {"required": ["title", "isActive", "createdAt", "updatedAt"], "dates": ["createdAt", "updatedAt"], "duplicates": []},
    "usuarios": {"required": ["email", "name", "role", "provider", "createdAt"], "dates": ["createdAt", "updatedAt"], "duplicates": [["email"]]},
    "super-admins": {"required": ["email", "name", "role", "provider", "isActive", "createdAt"], "dates": ["createdAt", "updatedAt"], "duplicates": [["email"]]},
    "store_categories": {"required": ["name", "isActive"], "dates": ["createdAt", "updatedAt"], "duplicates": []},
    "comments": {"required": ["productId", "userId", "displayName", "text", "createdAt"], "dates": ["createdAt"], "duplicates": []},
    "blocked_users": {"required": ["userId", "blockedUserId"], "dates": ["createdAt", "updatedAt"], "duplicates": [["userId", "blockedUserId"]]},
    "comment_reports": {"required": ["commentId", "reporterId", "reportedUserId", "reason", "status", "createdAt"], "dates": ["createdAt", "updatedAt"], "duplicates": []},
    "coupons": {"required": ["code", "discountType", "discountValue", "isActive", "createdAt"], "dates": ["createdAt", "updatedAt"], "duplicates": [["code"]]},
    "bank_accounts": {"required": ["bankName", "accountNumber", "accountType", "holderName", "isActive"], "dates": ["createdAt", "updatedAt"], "duplicates": []},
    "cash_on_delivery": {"required": ["_id"], "dates": ["updatedAt"], "duplicates": []},
    "user_presence": {"required": ["lastSeen", "role"], "dates": ["createdAt", "lastSeen"], "duplicates": []},
    "supportMessages": {"required": ["userId", "createdAt"], "dates": ["createdAt", "updatedAt", "expiresAt"], "duplicates": []},
    "media_tasks": {"required": ["type", "status", "attempts", "createdAt", "updatedAt"], "dates": ["createdAt", "updatedAt", "nextAttemptAt", "leaseUntil", "completedAt"], "duplicates": []},
    "recommendation_metric_locks": {"required": ["_id"], "dates": ["leaseUntil", "updatedAt"], "duplicates": []},
    "recuperacion_contrasenas": {"required": ["email", "userId", "codeHash", "createdAt", "expiresAt", "attempts"], "dates": ["createdAt", "expiresAt"], "duplicates": [["email"]]},
    "checkout_idempotency": {"required": ["userId", "orderId", "createdAt"], "dates": ["createdAt"], "duplicates": []},
    "legal_documents": {"required": ["_id"], "dates": ["updatedAt"], "duplicates": []},
    "learning_events": {"required": ["eventId", "eventType", "receivedAt"], "dates": ["occurredAt", "receivedAt"], "duplicates": [["eventId"]]},
    "learning_identity_links": {"required": ["visitorIdHash", "userId", "linkedAt"], "dates": ["linkedAt"], "duplicates": [["visitorIdHash"]]},
    "recommendation_events": {"required": ["eventType", "orderId", "occurredAt"], "dates": ["occurredAt"], "duplicates": []},
    "ml_recommendation_feedback": {"required": ["_id"], "dates": [], "duplicates": []},
    "ml_recommendation_models": {"required": ["_id"], "dates": [], "duplicates": []},
    "ml_recommendation_monitoring": {"required": ["_id"], "dates": [], "duplicates": []},
    "ml_conversion_models": {"required": ["_id"], "dates": [], "duplicates": []},
    "ml_training_runs": {"required": ["_id", "status"], "dates": ["startedAt", "finishedAt"], "duplicates": []},
    "ml_training_locks": {"required": ["_id"], "dates": ["lockUntil", "nextAllowedAt"], "duplicates": []},
    "ml_inference_metrics": {"required": ["_id"], "dates": [], "duplicates": []},
    "ml_inference_model_usage": {"required": ["_id"], "dates": [], "duplicates": []},
    "ml_event_ingestion_metrics": {"required": ["_id"], "dates": [], "duplicates": []},
    "ml_android_queue_metrics": {"required": ["_id"], "dates": [], "duplicates": []},
    "ml_user_interest_profiles": {"required": ["_id"], "dates": ["createdAt", "updatedAt"], "duplicates": []},
    "ml_user_interest_signals": {"required": ["_id"], "dates": ["createdAt", "updatedAt", "lastEventAt"], "duplicates": []},
    "ml_profile_projection_queue": {"required": ["_id", "sourceCollection", "sourceId", "status"], "dates": ["createdAt", "appliedAt"], "duplicates": []},
    "supportMaintenanceLocks": {"required": ["_id"], "dates": ["leaseUntil"], "duplicates": []},
}


def aggregate(collection: Any, pipeline: list[dict]) -> list[dict]:
    return list(collection.aggregate(pipeline, allowDiskUse=True, maxTimeMS=MAX_TIME_MS))


def profile(collection: Any, fields: list[str], dates: list[str]) -> dict:
    group: dict[str, Any] = {"_id": None}
    for field in fields:
        value_type = {"$type": f"${field}"}
        group[f"{field}Missing"] = {"$sum": {"$cond": [
            {"$in": [value_type, ["missing", "null"]]}, 1, 0
        ]}}
        group[f"{field}Empty"] = {"$sum": {"$cond": [
            {"$eq": [f"${field}", ""]}, 1, 0
        ]}}
    for field in dates:
        value_type = {"$type": f"${field}"}
        group[f"{field}Missing"] = {"$sum": {"$cond": [
            {"$in": [value_type, ["missing", "null"]]}, 1, 0
        ]}}
        group[f"{field}Empty"] = {"$sum": {"$cond": [
            {"$eq": [f"${field}", ""]}, 1, 0
        ]}}
        group[f"{field}Min"] = {"$min": {"$cond": [
            {"$eq": [value_type, "date"]}, f"${field}", None
        ]}}
        group[f"{field}Max"] = {"$max": {"$cond": [
            {"$eq": [value_type, "date"]}, f"${field}", None
        ]}}
        group[f"{field}InvalidType"] = {"$sum": {"$cond": [
            {"$not": [{"$in": [value_type, ["missing", "null", "date"]]}]}, 1, 0
        ]}}
    rows = aggregate(collection, [{"$group": group}])
    return rows[0] if rows else {}


def duplicate_profile(collection: Any, keys: list[str]) -> dict:
    match = {"$match": {"$and": [
        {key: {"$exists": True, "$nin": [None, ""]}}
        for key in keys[:2]
    ]}}
    identity = {key: {"$ifNull": [f"${key}", ""]} for key in keys}
    rows = aggregate(collection, [
        match,
        {"$group": {"_id": identity, "count": {"$sum": 1}}},
        {"$match": {"count": {"$gt": 1}}},
        {"$group": {
            "_id": None,
            "duplicateGroups": {"$sum": 1},
            "documentsInvolved": {"$sum": "$count"},
            "extraDocuments": {"$sum": {"$subtract": ["$count", 1]}},
            "largestGroup": {"$max": "$count"},
        }},
    ])
    return rows[0] if rows else {
        "duplicateGroups": 0, "documentsInvolved": 0,
        "extraDocuments": 0, "largestGroup": 0,
    }


def order_item_quality(collection: Any) -> dict:
    rows = aggregate(collection, [
        {"$unwind": {"path": "$items", "preserveNullAndEmptyArrays": False}},
        {"$group": {
            "_id": None,
            "totalItems": {"$sum": 1},
            "missingProductId": {"$sum": {"$cond": [
                {"$in": [{"$type": "$items.productId"}, ["missing", "null", ""]]}, 1, 0
            ]}},
            "invalidQuantity": {"$sum": {"$cond": [
                {"$lt": [{"$convert": {
                    "input": "$items.quantity", "to": "int",
                    "onError": 0, "onNull": 0
                }}, 1]}, 1, 0
            ]}},
            "missingPrice": {"$sum": {"$cond": [
                {"$in": [{"$type": "$items.priceDOP"}, ["missing", "null"]]}, 1, 0
            ]}},
        }},
    ])
    return rows[0] if rows else {
        "totalItems": 0, "missingProductId": 0,
        "invalidQuantity": 0, "missingPrice": 0,
    }


def audit_database(db: Any) -> dict:
    existing = set(db.list_collection_names())
    report: dict[str, Any] = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "mode": "READ_ONLY",
        "database": db.name,
        "collections": {},
        "missingCollections": [],
        "unclassifiedCollections": [],
        "notes": [
            "No se consultan ni exportan valores personales; solo agregados.",
            "Los perfiles y duplicados recorren la colección completa y pueden consumir I/O.",
            "product_views tiene TTL de 60 días en el código; su historial anterior puede haber expirado.",
            "deliveredAt se audita porque el código revisado no lo establece al marcar entregado.",
            "Las colecciones conocidas se derivaron de backend/logica, backend/rutas y backend/main.py; las colecciones existentes no clasificadas también se cuentan.",
            "La auditoría no crea colecciones: MongoDB crea colecciones al insertar el primer documento o al crearlas explícitamente.",
        ],
    }
    for name in sorted(existing - set(SCHEMAS)):
        col = db[name]
        report["unclassifiedCollections"].append(name)
        report["collections"][name] = {"documentCount": col.count_documents({}, maxTimeMS=MAX_TIME_MS), "schemaProfile": "COUNT_ONLY_UNCLASSIFIED"}

    for name, schema in SCHEMAS.items():
        if name not in existing:
            report["missingCollections"].append(name)
            continue
        col = db[name]
        item = {
            "documentCount": col.count_documents({}, maxTimeMS=MAX_TIME_MS),
            "fields": profile(col, schema["required"], schema["dates"]),
            "duplicates": {
                "|".join(keys): duplicate_profile(col, keys)
                for keys in schema["duplicates"]
            },
        }
        if name == "orders":
            item["orderItems"] = order_item_quality(col)
        report["collections"][name] = item
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Auditoría MongoDB de solo lectura para ML")
    parser.add_argument("--output", help="Ruta local del JSON (opcional)")
    args = parser.parse_args()
    uri = os.getenv("MONGODB_AUDIT_URI")
    database = os.getenv("MONGODB_AUDIT_DATABASE")
    if not uri or not database:
        print("Configura MONGODB_AUDIT_URI y MONGODB_AUDIT_DATABASE.", file=sys.stderr)
        return 2
    client = MongoClient(
        uri, read_preference=ReadPreference.SECONDARY_PREFERRED,
        serverSelectionTimeoutMS=10000, appname="elegan-ml-readonly-audit",
    )
    try:
        client.admin.command("ping")
        report = audit_database(client[database])
        output = json.dumps(report, ensure_ascii=False, indent=2, default=str)
        if args.output:
            Path(args.output).write_text(output + "
", encoding="utf-8")
            print(f"Informe local generado: {args.output}")
        else:
            print(output)
        return 0
    except (PyMongoError, OSError, ValueError) as error:
        print(f"Auditoría no completada: {type(error).__name__}. Revisa conectividad, permisos read y límites de consulta.", file=sys.stderr)
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
