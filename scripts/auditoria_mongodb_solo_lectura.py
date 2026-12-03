#!/usr/bin/env python3
"""Consulta de metadatos de MongoDB para auditorías estrictamente de solo lectura."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from urllib.parse import quote_plus

from bson import json_util
from pymongo import MongoClient

MAX_COLLECTIONS = 100
ALLOWED_OPERATIONS = {"overview", "collections"}


def validar_operacion(operation: str) -> str:
    """Rechaza cualquier operación que pueda exponer documentos o datos personales."""
    normalized = operation.strip().lower()
    if normalized not in ALLOWED_OPERATIONS:
        raise ValueError("Operación no permitida. Solo se admite overview o collections.")
    return normalized


def construir_uri(host: str, username: str, password: str, database_name: str) -> str:
    """Construye la URI sin registrar ni devolver credenciales por separado."""
    values = (host.strip(), username.strip(), password, database_name.strip())
    if not all(values):
        raise ValueError("Faltan parámetros de conexión requeridos.")
    clean_host, clean_username, clean_password, clean_database = values
    if "://" in clean_host or "/" in clean_host or "@" in clean_host:
        raise ValueError("MONGODB_HOST debe contener solo el hostname de MongoDB Atlas.")
    return (
        f"mongodb+srv://{quote_plus(clean_username)}:{quote_plus(clean_password)}@"
        f"{clean_host}/{quote_plus(clean_database)}?retryWrites=true&w=majority"
    )


def generar_informe(db, operation: str) -> dict:
    names = sorted(db.list_collection_names())
    report = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "database": db.name,
        "operation": operation,
        "collectionCount": len(names),
        "collections": [],
    }
    for name in names[:MAX_COLLECTIONS]:
        collection = db[name]
        report["collections"].append({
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
        })
    if len(names) > MAX_COLLECTIONS:
        report["collectionsTruncated"] = True
    return report


def main() -> int:
    try:
        host = os.environ["MONGODB_HOST"]
        username = os.environ["MONGODB_USERNAME"]
        password = os.environ["MONGODB_PASSWORD"]
        database_name = os.environ["MONGODB_DATABASE"]
        operation = validar_operacion(os.environ.get("AUDIT_OPERATION", "overview"))
        uri = construir_uri(host, username, password, database_name)
    except (KeyError, ValueError):
        print(
            "Auditoría no iniciada: faltan variables requeridas o la operación no está permitida.",
            file=sys.stderr,
        )
        return 2

    client = MongoClient(
        uri,
        serverSelectionTimeoutMS=8000,
        connectTimeoutMS=8000,
        appname="elegan-readonly-audit",
        readPreference="secondaryPreferred",
    )
    try:
        client.admin.command("ping")
        report = generar_informe(client[database_name.strip()], operation)
        print("ELEGAN_MONGODB_AUDIT_REPORT_BEGIN")
        print(json_util.dumps(report, indent=2, ensure_ascii=False))
        print("ELEGAN_MONGODB_AUDIT_REPORT_END")
        return 0
    except Exception:
        # No imprimir el texto de la excepción: algunos drivers incluyen URI/detalles del host.
        print(
            "Auditoría MongoDB fallida. Revisa conectividad y permisos de solo lectura.",
            file=sys.stderr,
        )
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
