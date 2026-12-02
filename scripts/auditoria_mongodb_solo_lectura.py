#!/usr/bin/env python3
"""Consulta de solo lectura para auditorías controladas de MongoDB."""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from urllib.parse import quote_plus

from bson import json_util
from pymongo import MongoClient

REDACT_KEYS = {
    "password", "passwd", "hashedpassword", "passwordhash", "token",
    "accesstoken", "refreshtoken", "jwt", "secret", "authorization",
    "email", "phone", "telefono", "address", "direccion", "name",
    "nombre", "firstname", "lastname", "fullname", "documentnumber",
    "cedula", "identity", "birthdate",
}
MAX_SAMPLE_DOCUMENTS = 5
MAX_COLLECTIONS = 100


def redact(value):
    if isinstance(value, dict):
        cleaned = {}
        for key, child in value.items():
            normalized = re.sub(r"[^a-z0-9]", "", str(key).lower())
            if normalized in REDACT_KEYS or any(
                marker in normalized
                for marker in ("password", "token", "secret", "credential")
            ):
                cleaned[key] = "[REDACTED]"
            else:
                cleaned[key] = redact(child)
        return cleaned
    if isinstance(value, list):
        return [redact(item) for item in value[:20]]
    return value


def main():
    host = os.environ["MONGODB_HOST"].strip()
    username = os.environ["MONGODB_USERNAME"]
    password = os.environ["MONGODB_PASSWORD"]
    database_name = os.environ.get("MONGODB_DATABASE", "elegan").strip()
    operation = os.environ.get("AUDIT_OPERATION", "overview").strip()
    collection_name = os.environ.get("AUDIT_COLLECTION", "").strip()

    if not host or not username or not password or not database_name:
        raise SystemExit("Faltan secretos de conexión requeridos.")
    if "://" in host or "/" in host or "@" in host:
        raise SystemExit("MONGODB_HOST debe contener solo el hostname de MongoDB Atlas.")

    uri = (
        f"mongodb+srv://{quote_plus(username)}:{quote_plus(password)}@{host}/"
        f"{quote_plus(database_name)}?retryWrites=true&w=majority"
    )
    client = MongoClient(
        uri,
        serverSelectionTimeoutMS=8000,
        connectTimeoutMS=8000,
        appname="elegan-readonly-audit",
        readPreference="secondaryPreferred",
    )

    try:
        client.admin.command("ping")
        db = client[database_name]
        names = sorted(db.list_collection_names())
        report = {
            "generatedAt": datetime.now(timezone.utc).isoformat(),
            "database": database_name,
            "operation": operation,
            "collectionCount": len(names),
        }

        if operation in {"overview", "collections"}:
            report["collections"] = []
            for name in names[:MAX_COLLECTIONS]:
                collection = db[name]
                item = {
                    "name": name,
                    "estimatedDocuments": collection.estimated_document_count(),
                    "indexes": [
                        {
                            "name": index.get("name"),
                            "keys": list(index.get("key", {}).items()),
                            "unique": bool(index.get("unique", False)),
                            "expireAfterSeconds": index.get("expireAfterSeconds"),
                        }
                        for index in collection.list_indexes()
                    ],
                }
                report["collections"].append(item)
            if len(names) > MAX_COLLECTIONS:
                report["collectionsTruncated"] = True

        if operation == "sample":
            if not collection_name:
                raise SystemExit("Indica AUDIT_COLLECTION para la operación sample.")
            if collection_name not in names:
                raise SystemExit("La colección solicitada no existe en esta base de datos.")
            docs = list(db[collection_name].find({}, limit=MAX_SAMPLE_DOCUMENTS))
            report["sampleCollection"] = collection_name
            report["sampleLimit"] = MAX_SAMPLE_DOCUMENTS
            report["documents"] = [redact(doc) for doc in docs]

        if operation not in {"overview", "collections", "sample"}:
            raise SystemExit("Operación no permitida.")

        print("ELEGAN_MONGODB_AUDIT_REPORT_BEGIN")
        print(json_util.dumps(report, indent=2, ensure_ascii=False))
        print("ELEGAN_MONGODB_AUDIT_REPORT_END")
    finally:
        client.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Evita imprimir la URI o credenciales en logs de Actions.
        print(f"Auditoría MongoDB fallida: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
