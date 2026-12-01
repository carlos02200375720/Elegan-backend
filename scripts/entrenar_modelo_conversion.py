#!/usr/bin/env python3
"""Entrena el modelo de conversión sin tocar el modelo de interés."""
import json
import sys
from datetime import datetime, timezone

from pymongo import MongoClient

from backend.configuracion import settings
from backend.logica.ml_conversion_modelo import entrenar_modelo_conversion
from backend.logica.ml_entrenamiento_registro import registrar_ejecucion_entrenamiento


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
        db = client[settings.mongodb_database]
        started = datetime.now(timezone.utc)
        try:
            result = entrenar_modelo_conversion(db)
        except Exception as exc:
            registrar_ejecucion_entrenamiento(
                db, "conversion", started, {}, type(exc).__name__
            )
            raise
        registrar_ejecucion_entrenamiento(db, "conversion", started, result)
        print(json.dumps(result, ensure_ascii=False, default=str, indent=2))
        return 0  # Datos insuficientes es un resultado esperado, no un fallo del Job.
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
