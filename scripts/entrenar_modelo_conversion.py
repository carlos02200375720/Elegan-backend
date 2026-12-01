#!/usr/bin/env python3
"""Entrena el modelo de conversión sin tocar el modelo de interés."""
import json
import sys

from pymongo import MongoClient

from backend.configuracion import settings
from backend.logica.ml_conversion_modelo import entrenar_modelo_conversion


def main() -> int:
    if not settings.mongodb_uri or not settings.mongodb_database:
        print("MONGODB_URI y MONGODB_DATABASE son obligatorios.", file=sys.stderr)
        return 2
    client = MongoClient(
        settings.mongodb_uri,
        serverSelectionTimeoutMS=10000,
        appname="elegan-ml-conversion-training",
    )
    try:
        client.admin.command("ping")
        result = entrenar_modelo_conversion(client[settings.mongodb_database])
        print(json.dumps(result, ensure_ascii=False, default=str, indent=2))
        return 0  # La falta de datos suficientes es un resultado esperado, no un fallo del Job.
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
