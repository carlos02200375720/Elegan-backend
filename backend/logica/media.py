"""Compatibilidad pública para los servicios multimedia modulares."""

from backend.logica.media_catalogo import guardar_multimedia, guardar_comprobante_privado
from backend.logica.media_limpieza import (
    eliminar_medios_sin_referencias,
    preparar_video_gcs,
    eliminar_referencias_multimedia_sin_uso,
)
from backend.logica.media_soporte import (
    guardar_adjunto_soporte_privado,
    obtener_adjunto_soporte_privado as _obtener_adjunto_soporte_privado,
)
from backend.logica.mensajes import coleccion_mensajes
from backend.configuracion import settings
from google.cloud import storage


def obtener_adjunto_soporte_privado(db, user, object_name):
    return _obtener_adjunto_soporte_privado(
        db, user, object_name, coleccion_provider=coleccion_mensajes
    )
