import asyncio
import logging

from backend.logica.adjuntos_soporte import procesar_limpieza_adjuntos_soporte

logger = logging.getLogger("elegan.support.attachments")


async def limpiar_adjuntos_soporte_periodicamente(db) -> None:
    """Procesa adjuntos vencidos en lotes pequeños y recupera leases abandonados."""
    while True:
        try:
            resultado = await asyncio.to_thread(
                procesar_limpieza_adjuntos_soporte,
                db,
                50,
                True,
            )
            if resultado.get("claimed"):
                logger.info("Limpieza de adjuntos de soporte: %s", resultado)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Falló la limpieza de adjuntos de soporte; se reintentará.")
        await asyncio.sleep(60)
