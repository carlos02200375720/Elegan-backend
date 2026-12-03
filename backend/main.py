import logging
from urllib.parse import urlsplit, urlunsplit

import sentry_sdk
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pymongo import DESCENDING

from backend.configuracion import settings
from backend.conexión.mongodb import create_mongodb_client, get_database
from backend.rutas.anuncios import router_admin_anuncios, router_movil_anuncios
from backend.rutas.carrito import router_movil_carrito, router_admin_carrito
from backend.rutas.autenticacion import router_admin, router_movil
from backend.rutas.cuenta import router_movil_cuenta
from backend.rutas.productos import router_admin_productos, router_movil_productos
from backend.rutas.categorias import router_admin_categorias, router_movil_categorias
from backend.rutas.productos_guardados import router_movil_productos_guardados
from backend.rutas.likes import router_movil_likes
from backend.rutas.compartidos import router_movil_compartidos
from backend.rutas.comentarios import router_movil_comentarios
from backend.rutas.moderacion import router_movil_moderacion, router_admin_moderacion
from backend.rutas.legal import router_movil_legal, router_admin_legal
from backend.rutas.ordenes import router_admin_ordenes, router_movil_ordenes
from backend.rutas.pagos_transferencia import router_movil_transferencia, router_admin_cuentas, router_admin_revision_transferencia
from backend.rutas.pagos_contraentrega import router_movil_contraentrega, router_admin_contraentrega
from backend.rutas.pagos_checkout import router_movil_checkout
from backend.rutas.cupones import router_admin_cupones, router_movil_cupones
from backend.rutas.usuario import router_admin_usuario, router_movil_usuario
from backend.rutas.mensajes import router_admin_mensajes, router_movil_mensajes
from backend.rutas.eventos import router_eventos, iniciar_observador_eventos, detener_observador_eventos
from backend.rutas.eventos_aprendizaje import router_eventos_aprendizaje
from backend.rutas.ml_admin import router_admin_ml
from backend.rutas.media import router_admin_media, router_movil_media
from backend.rutas.presencia import router_admin_presencia, router_movil_presencia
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
from backend.logica.adjuntos_soporte import inicializar_indices_adjuntos_soporte
from backend.logica.tareas_adjuntos_soporte import limpiar_adjuntos_soporte_periodicamente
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



def _sanitizar_evento_sentry(event, hint):
    """Evita enviar datos personales o credenciales de las solicitudes a Sentry."""
    event.pop("user", None)
    request = event.get("request")
    if isinstance(request, dict):
        request.pop("data", None)
        request.pop("cookies", None)
        request.pop("query_string", None)
        headers = request.get("headers")
        if isinstance(headers, dict):
            request["headers"] = {
                key: value
                for key, value in headers.items()
                if key.lower() not in {"authorization", "cookie", "set-cookie"}
            }
        url = request.get("url")
        if isinstance(url, str):
            parsed = urlsplit(url)
            request["url"] = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
    return event


if settings.sentry_dsn:
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.app_env,
        send_default_pii=False,
        traces_sample_rate=0.1,
        before_send=_sanitizar_evento_sentry,
    )


@asynccontextmanager
async def lifespan(application: FastAPI):
    if not settings.mongodb_uri:
        raise RuntimeError(
            "MONGODB_URI no está configurada. Se cancela el arranque del servicio."
        )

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
        inicializar_indices_adjuntos_soporte(database)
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
        if settings.gcs_private_bucket_name:
            application.state.support_attachment_cleanup_task = asyncio.create_task(
                limpiar_adjuntos_soporte_periodicamente(database)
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
            "support_attachment_cleanup_task",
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
            "support_attachment_cleanup_task",
        ):
            await _cancelar_tarea(getattr(application.state, task_name, None))
        await detener_observador_eventos()
        mongo_client.close()


app = FastAPI(
    title="Elegan API",
    version="1.6.0",
    description="Backend central de Elegan.",
    lifespan=lifespan,
)

if settings.cors_origins_list:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
    )

app.include_router(router_movil)
app.include_router(router_movil_cuenta)
app.include_router(router_admin)
app.include_router(router_movil_productos)
app.include_router(router_admin_productos)
app.include_router(router_movil_categorias)
app.include_router(router_admin_categorias)
app.include_router(router_movil_anuncios)
app.include_router(router_admin_anuncios)
app.include_router(router_movil_productos_guardados)
app.include_router(router_movil_likes)
app.include_router(router_movil_compartidos)
app.include_router(router_movil_comentarios)
app.include_router(router_movil_moderacion)
app.include_router(router_admin_moderacion)
app.include_router(router_movil_legal)
app.include_router(router_admin_legal)
app.include_router(router_movil_carrito)
app.include_router(router_admin_carrito)
app.include_router(router_movil_transferencia)
app.include_router(router_movil_contraentrega)
app.include_router(router_movil_checkout)
app.include_router(router_admin_cuentas)
app.include_router(router_admin_revision_transferencia)
app.include_router(router_admin_contraentrega)
app.include_router(router_admin_cupones)
app.include_router(router_movil_cupones)
app.include_router(router_movil_ordenes)
app.include_router(router_admin_ordenes)
app.include_router(router_movil_usuario)
app.include_router(router_admin_usuario)
app.include_router(router_movil_mensajes)
app.include_router(router_admin_mensajes)
app.include_router(router_eventos)
app.include_router(router_eventos_aprendizaje)
app.include_router(router_admin_ml)
app.include_router(router_movil_media)
app.include_router(router_admin_media)
app.include_router(router_movil_presencia)
app.include_router(router_admin_presencia)


@app.get("/", tags=["Sistema"])
def root():
    return {"service": "elegan-backend", "status": "running"}


@app.get("/health", tags=["Sistema"])
def health():
    return {"status": "ok"}
