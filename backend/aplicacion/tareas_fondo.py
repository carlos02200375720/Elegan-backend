import asyncio
import logging

from backend.logica.pagos_transferencia import liberar_transferencias_vencidas
from backend.logica.mensajes import migrar_conversaciones_sin_expiracion
from backend.logica.tareas_multimedia import procesar_tareas_multimedia
from backend.logica.recomendaciones_metricas import actualizar_metricas_recomendaciones

logger = logging.getLogger("elegan")

async def _cancelar_tarea(tarea):
    """Cancela una tarea de fondo y espera a que termine antes de cerrar sus recursos."""
    if tarea is None:
        return
    tarea.cancel()
    await asyncio.gather(tarea, return_exceptions=True)


async def _migrar_conversaciones_en_segundo_plano(database):
    try:
        cantidad = await asyncio.to_thread(
            migrar_conversaciones_sin_expiracion, database
        )
        logger.info(
            "Migración de expiración de conversaciones terminada: %s conversaciones.",
            cantidad,
        )
    except Exception:
        logger.exception(
            "Falló la migración de expiración de conversaciones; "
            "se reintentará en el próximo arranque."
        )


async def _recuperar_reservas_vencidas(database):
    while True:
        try:
            await asyncio.to_thread(liberar_transferencias_vencidas, database)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Falló la recuperación de reservas vencidas; se reintentará.")
        await asyncio.sleep(60)


async def _procesar_tareas_multimedia_periodicamente(database):
    """Recupera trabajos persistentes incluso si una solicitud anterior se interrumpió."""
    while True:
        try:
            procesadas = await asyncio.to_thread(
                procesar_tareas_multimedia, database, 3
            )
            if procesadas:
                logger.info("Tareas multimedia completadas: %s.", procesadas)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Falló el trabajador de tareas multimedia; se reintentará.")
        await asyncio.sleep(5)


async def _actualizar_metricas_recomendaciones_periodicamente(database):
    while True:
        try:
            actualizado = await asyncio.to_thread(
                actualizar_metricas_recomendaciones, database
            )
            if actualizado:
                logger.info("Métricas globales de recomendaciones actualizadas.")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Falló la actualización de métricas de recomendaciones.")
        await asyncio.sleep(600)



