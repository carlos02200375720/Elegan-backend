#!/usr/bin/env python3
"""Entrena y publica una versión del recomendador ML fuera del proceso web."""
import json
import sys

from pymongo import MongoClient

from backend.configuracion import settings
from backend.logica.ml_recomendador import entrenar_y_publicar


def main() -> int:
    if not settings.mongodb_uri or not settings.mongodb_database:
        print("MONGODB_URI y MONGODB_DATABASE son obligatorios.", file=sys.stderr)
        return 2
    client = MongoClient(
        settings.mongodb_uri,
        serverSelectionTimeoutMS=10000,
        appname="elegan-ml-training",
    )
    try:
        client.admin.command("ping")
        result = entrenar_y_publicar(client[settings.mongodb_database])
        print(json.dumps(result, ensure_ascii=False, default=str, indent=2))
        return 0 if result.get("published") else 3
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
