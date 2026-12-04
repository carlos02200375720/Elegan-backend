import tempfile

from google.api_core.exceptions import GoogleAPIError, NotFound
from google.cloud import storage
from pymongo.errors import PyMongoError

from backend.configuracion import settings
from backend.logica.media_catalogo import _preparar_mp4_para_reproduccion

# Campos multimedia que pueden contener URLs u objectName de GCS.
_CAMPOS_MULTIMEDIA = {
    "imageUrl", "images", "videoUrl", "videoPoster", "url",
    "mediaUrl", "mediaUrls", "objectName", "media", "files",
}


def _referencias_multimedia(documento: dict) -> set[str]:
    referencias: set[str] = set()

    def recorrer(valor, clave: str = "") -> None:
        if isinstance(valor, dict):
            for nombre, contenido in valor.items():
                if nombre in _CAMPOS_MULTIMEDIA:
                    recorrer(contenido, nombre)
                elif isinstance(contenido, (dict, list)):
                    recorrer(contenido, nombre)
        elif isinstance(valor, list):
            for elemento in valor:
                recorrer(elemento, clave)
        elif isinstance(valor, str) and clave in _CAMPOS_MULTIMEDIA:
            texto = valor.strip()
            if texto.startswith("https://storage.googleapis.com/"):
                # Conserva también la URL completa por si el documento contiene
                # parámetros de consulta; el nombre de objeto se normaliza aparte.
                referencias.add(texto)
                referencias.add(texto.split("?", 1)[0])
                object_name = _object_name_desde_url(texto)
                if object_name:
                    referencias.add("object:" + object_name)
            elif clave == "objectName" and texto:
                referencias.add("object:" + texto)

    recorrer(documento)
    return referencias


def _object_name_desde_url(url: str) -> str | None:
    from urllib.parse import unquote, urlparse

    parsed = urlparse(url)
    prefijo = f"/{settings.gcs_bucket_name}/"
    if parsed.netloc != "storage.googleapis.com" or not parsed.path.startswith(prefijo):
        return None
    nombre = unquote(parsed.path[len(prefijo):])
    return nombre if nombre and not nombre.startswith("/") else None


def eliminar_medios_sin_referencias(db, documentos: list[dict]) -> None:
    """Encola la limpieza; nunca bloquea la petición que modifica el catálogo."""
    referencias: set[str] = set()
    for documento in documentos:
        referencias.update(_referencias_multimedia(documento))
    if not referencias:
        return
    try:
        from backend.logica.tareas_multimedia import encolar_limpieza_multimedia
        encolar_limpieza_multimedia(db, referencias)
    except Exception:
        # Ante un fallo de cola se conserva el archivo. Un huérfano es preferible
        # a borrar un medio todavía utilizado o hacer fallar una edición ya guardada.
        import logging
        logging.getLogger("elegan.media").exception(
            "No se pudo encolar la limpieza multimedia; los archivos se conservan."
        )


def preparar_video_gcs(object_name: str, content_type: str = "video/mp4") -> None:
    """Prepara un MP4 en disco temporal y reemplaza el mismo objeto en GCS."""
    if not settings.gcs_bucket_name:
        raise RuntimeError("MEDIA_STORAGE_NOT_CONFIGURED")
    bucket = storage.Client().bucket(settings.gcs_bucket_name)
    objeto = bucket.blob(object_name)
    with tempfile.TemporaryDirectory(prefix="elegan-video-task-") as directorio:
        with objeto.open("rb") as fuente:
            ruta_preparada = _preparar_mp4_para_reproduccion(fuente, directorio)
        objeto.cache_control = "public, max-age=31536000"
        objeto.content_type = content_type
        objeto.upload_from_filename(
            ruta_preparada,
            content_type=content_type,
            timeout=300,
        )


def eliminar_referencias_multimedia_sin_uso(db, referencias: list[str]) -> None:
    """Elimina objetos solo después de verificar que ninguna colección los use."""
    candidatos = {str(item).strip() for item in referencias if str(item).strip()}
    if not candidatos:
        return

    urls = [item for item in candidatos if not item.startswith("object:")]
    nombres = [item[len("object:"):] for item in candidatos if item.startswith("object:")]
    campos_url = (
        "imageUrl", "videoUrl", "videoPoster", "url", "mediaUrl", "mediaUrls",
        "images", "media", "files", "images.url", "media.url", "files.url",
    )
    campos_objeto = (
        "objectName", "images.objectName", "media.objectName", "files.objectName",
    )
    condiciones = []
    if urls:
        condiciones.extend({campo: {"$in": urls}} for campo in campos_url)
    if nombres:
        condiciones.extend({campo: {"$in": nombres}} for campo in campos_objeto)
    if not condiciones:
        return
    consulta = {"$or": condiciones}

    # Si una consulta falla o excede su límite, se aborta sin borrar nada.
    try:
        for nombre_coleccion in db.list_collection_names():
            try:
                referencia = db[nombre_coleccion].find_one(
                    consulta, projection={"_id": 1}, max_time_ms=750
                )
            except PyMongoError:
                return
            if referencia is not None:
                return

        nombres_objeto = {
            item[len("object:"):] if item.startswith("object:") else
            (_object_name_desde_url(item) or "")
            for item in candidatos
        }
        nombres_objeto.discard("")
        if not nombres_objeto:
            return
        bucket = storage.Client().bucket(settings.gcs_bucket_name)
        for nombre_objeto in nombres_objeto:
            if not nombre_objeto.startswith(("movil/", "admin/", "soporte/")):
                continue
            try:
                bucket.blob(nombre_objeto).delete()
            except NotFound:
                continue
    except GoogleAPIError as error:
        raise RuntimeError("MEDIA_CLEANUP_FAILED") from error


