"""Scheduled Cloud Run Job for private support attachment cleanup."""
import logging
import sys

from backend.configuracion import settings
from backend.conexión.mongodb import create_mongodb_client, get_database
from backend.logica.adjuntos_soporte import procesar_limpieza_adjuntos_soporte

logging.basicConfig(level=logging.INFO)
TAMANO_LOTE = 50
MAXIMO_POR_EJECUCION = 200


def main() -> int:
    if not settings.mongodb_uri or not settings.gcs_private_bucket_name:
        logging.error("MONGODB_URI and GCS_PRIVATE_BUCKET_NAME are required.")
        return 2

    client = create_mongodb_client()
    if client is None:
        return 2

    try:
        client.admin.command("ping")
        db = get_database(client)
        total = {"claimed": 0, "deleted": 0, "retained": 0, "failed": 0}

        while total["claimed"] < MAXIMO_POR_EJECUCION:
            resultado = procesar_limpieza_adjuntos_soporte(
                db, limite=TAMANO_LOTE, habilitada=True
            )
            for clave in total:
                total[clave] += resultado.get(clave, 0)
            if resultado.get("claimed", 0) < TAMANO_LOTE:
                break

        logging.info("Support attachment cleanup result: %s", total)
        return 0
    except Exception:
        logging.exception("Scheduled support attachment cleanup failed.")
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
