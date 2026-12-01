"""Entry point for the scheduled Cloud Run ML training job."""
import logging
import sys

from backend.configuracion import settings
from backend.conexión.mongodb import create_mongodb_client, get_database
from backend.logica.ml_ejecucion_entrenamiento import ejecutar_entrenamiento_ml_al_arrancar
from backend.logica.ml_perfiles_usuario import inicializar_indices_perfiles_ml
from backend.logica.ml_recuperacion_perfiles import recuperar_proyecciones_perfiles

logging.basicConfig(level=logging.INFO)


def main() -> int:
    if not settings.mongodb_uri:
        logging.error("MONGODB_URI is required for the ML training job.")
        return 2
    client = create_mongodb_client()
    if client is None:
        return 2
    try:
        client.admin.command("ping")
        db = get_database(client)
        inicializar_indices_perfiles_ml(db)
        recovery = recuperar_proyecciones_perfiles(db)
        logging.info("ML profile recovery: %s", recovery)
        if recovery["failed"]:
            logging.error("Some ML profile projections could not be recovered.")
            return 1
        result = ejecutar_entrenamiento_ml_al_arrancar(db)
        logging.info("ML scheduled training result: %s", result)
        if result.get("modelsWithExecutionErrors", 0):
            return 1
        return 0
    except Exception:
        logging.exception("Scheduled ML training job failed.")
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
