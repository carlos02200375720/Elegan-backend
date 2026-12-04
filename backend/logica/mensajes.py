"""Compatibilidad pública para los servicios de mensajería modularizados."""

from backend.logica.mensajes_base import (
    NOMBRE_COLECCION_MENSAJES,
    DIAS_RETENCION_CONVERSACION,
    _fecha_expiracion,
    coleccion_mensajes,
    inicializar_indices_mensajes,
    formatear_mensaje,
)
from backend.logica.paginacion import obtener_pagina
from backend.logica.mensajes_consultas import (
    listar_mensajes as _listar_mensajes,
    listar_mensajes_admin as _listar_mensajes_admin,
)


def listar_mensajes(db, user, limit=50, cursor=None):
    return _listar_mensajes(db, user, limit, cursor, paginador=obtener_pagina)


def listar_mensajes_admin(db, user_id=None, limit=50, cursor=None):
    return _listar_mensajes_admin(
        db, user_id, limit, cursor, paginador=obtener_pagina
    )
from backend.logica.mensajes_escritura import (
    _validar_contenido,
    crear_mensaje,
    responder_mensaje_admin,
)
from backend.logica.mensajes_mantenimiento import migrar_conversaciones_sin_expiracion
