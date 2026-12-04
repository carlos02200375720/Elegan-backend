import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pymongo import DESCENDING

from backend.configuracion import settings
from backend.conexión.mongodb import create_mongodb_client, get_database
from backend.rutas.eventos import iniciar_observador_eventos, detener_observador_eventos
from backend.logica.carrito import inicializar_indices_carrito
from backend.logica.productos import inicializar_indices_productos
from backend.logica.categorias import inicializar_indices_categorias
from backend.logica.productos_guardados import inicializar_indices_guardadas
from backend.logica.likes import inicializar_indices_likes
from backend.logica.compartidos import inicializar_indices_compartidos
from backend.logica.comentarios import inicializar_indices_comentarios
from backend.logica.moderacion import inicializar_indices_moderacion
from backend.logica.ordenes import inicializar_indices_ordenes
from backend.logica.cupones import inicializar_indices_cupones
from backend.logica.pagos_transferencia import inicializar_indices_cuentas_bancarias, liberar_transferencias_vencidas
from backend.logica.checkout import inicializar_indices_checkout
from backend.logica.pagos_contraentrega import inicializar_configuracion_contraentrega
from backend.logica.mensajes import (
    inicializar_indices_mensajes,
    migrar_conversaciones_sin_expiracion,
)
from backend.logica.autenticacion import inicializar_super_admin
from backend.logica.tareas_multimedia import (
    inicializar_indices_tareas_multimedia,
    procesar_tareas_multimedia,
)
from backend.logica.presencia import inicializar_indices_presencia
from backend.logica.vistas_productos import inicializar_indices_vistas_productos
from backend.logica.recomendaciones_metricas import actualizar_metricas_recomendaciones
from backend.logica.eventos_aprendizaje import inicializar_indices_eventos_aprendizaje
from backend.logica.eventos_recomendacion_comerciales import inicializar_indices_eventos_recomendacion
from backend.logica.ml_perfiles_usuario import inicializar_indices_perfiles_ml
from backend.logica.ml_recuperacion_perfiles import inicializar_indices_cola_perfiles_ml


from backend.aplicacion.tareas_fondo import (
    _cancelar_tarea,
    _migrar_conversaciones_en_segundo_plano,
    _recuperar_reservas_vencidas,
    _actualizar_metricas_recomendaciones_periodicamente,
    _procesar_tareas_multimedia_periodicamente,
)

logger = logging.getLogger("elegan")

@asynccontextmanager
async def lifespan(application: FastAPI):
    settings.validar_configuracion_critica()

    mongo_client = create_mongodb_client()
    if mongo_client is None:
        raise RuntimeError(
            "No se pudo crear el cliente MongoDB. Se cancela el arranque del servicio."
        )

    try:
        database = get_database(mongo_client)
        mongo_client.admin.command("ping")

        inicializar_super_admin(database)

        anuncios = database["announcements"]
        anuncios.create_index(
            [("isActive", 1), ("createdAt", DESCENDING), ("_id", DESCENDING)],
            name="idx_announcements_active_created_id",
        )
        inicializar_indices_productos(database)
        inicializar_indices_vistas_productos(database)
        inicializar_indices_categorias(database)
        inicializar_indices_guardadas(database)
        inicializar_indices_likes(database)
        inicializar_indices_compartidos(database)
        inicializar_indices_comentarios(database)
        inicializar_indices_moderacion(database)
        inicializar_indices_carrito(database)
        inicializar_indices_ordenes(database)
        inicializar_indices_checkout(database)
        inicializar_indices_cupones(database)
        inicializar_indices_cuentas_bancarias(database)
        inicializar_configuracion_contraentrega(database)
        inicializar_indices_mensajes(database)
        inicializar_indices_tareas_multimedia(database)
        inicializar_indices_presencia(database)
        inicializar_indices_eventos_aprendizaje(database)
        inicializar_indices_perfiles_ml(database)
        inicializar_indices_cola_perfiles_ml(database)
        inicializar_indices_eventos_recomendacion(database)

        application.state.mongodb_client = mongo_client
        application.state.mongodb = database
        application.state.conversation_migration_task = asyncio.create_task(
            _migrar_conversaciones_en_segundo_plano(database)
        )
        application.state.inventory_recovery_task = asyncio.create_task(
            _recuperar_reservas_vencidas(database)
        )
        application.state.recommendation_metrics_task = asyncio.create_task(
            _actualizar_metricas_recomendaciones_periodicamente(database)
        )
        application.state.media_tasks_worker_task = asyncio.create_task(
            _procesar_tareas_multimedia_periodicamente(database)
        )
        await iniciar_observador_eventos(database)
        # ML training runs as a scheduled Cloud Run Job, outside HTTP instance lifecycle.
        logger.info("MongoDB conectado, índices y canal WebSocket inicializados.")
    except Exception as exc:
        for task_name in (
            "conversation_migration_task",
            "inventory_recovery_task",
            "recommendation_metrics_task",
            "media_tasks_worker_task",
        ):
            await _cancelar_tarea(getattr(application.state, task_name, None))
        try:
            await detener_observador_eventos()
        except Exception:
            logger.exception("No se pudo detener el observador de eventos tras fallar el arranque.")
        mongo_client.close()
        logger.exception(
            "No se pudo conectar a MongoDB o inicializar sus índices. "
            "Se cancela el arranque para impedir un despliegue sin base de datos."
        )
        raise RuntimeError(
            "MongoDB no está disponible o la inicialización de índices falló."
        ) from exc

    try:
        yield
    finally:
        for task_name in (
            "conversation_migration_task",
            "inventory_recovery_task",
            "recommendation_metrics_task",
            "media_tasks_worker_task",
        ):
            await _cancelar_tarea(getattr(application.state, task_name, None))
        await detener_observador_eventos()
        mongo_client.close()


