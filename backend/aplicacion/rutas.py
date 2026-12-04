from fastapi import FastAPI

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


def incluir_rutas(app: FastAPI) -> None:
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
