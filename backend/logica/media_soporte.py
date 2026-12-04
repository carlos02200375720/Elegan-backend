import re
from typing import Any
from uuid import uuid4
from urllib.parse import quote

from fastapi import HTTPException, UploadFile
from google.api_core.exceptions import GoogleAPIError, NotFound
from google.cloud import storage

from backend.configuracion import settings
from backend.logica.mensajes import coleccion_mensajes
from backend.logica.media_catalogo import TIPOS_PERMITIDOS, TAMANO_MAXIMO, TAMANO_BLOQUE

def guardar_adjunto_soporte_privado(
    archivo: UploadFile, user_id: str, nombre: str | None = None,
    es_admin: bool = False,
) -> dict:
    """Guarda adjuntos de soporte en el bucket privado, nunca en el bucket público."""
    if not archivo:
        raise HTTPException(status_code=400, detail="FILE_REQUIRED")
    content_type = (archivo.content_type or "").lower()
    if content_type not in TIPOS_PERMITIDOS:
        raise HTTPException(status_code=415, detail="UNSUPPORTED_MEDIA_TYPE")
    if not settings.gcs_private_bucket_name:
        raise HTTPException(status_code=503, detail="PRIVATE_SUPPORT_STORAGE_NOT_CONFIGURED")
    if archivo.size is not None and archivo.size > TAMANO_MAXIMO:
        raise HTTPException(status_code=413, detail="FILE_TOO_LARGE")

    safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", nombre or archivo.filename or "adjunto")[:120]
    owner_path = "admin" if es_admin else re.sub(r"[^a-zA-Z0-9_-]", "_", str(user_id))
    object_name = f"support/{owner_path}/{uuid4()}-{safe_name}"
    blob = None
    size = 0
    try:
        bucket = storage.Client().bucket(settings.gcs_private_bucket_name)
        blob = bucket.blob(object_name)
        blob.cache_control = "private, no-store, max-age=0"
        blob.content_type = content_type
        with blob.open("wb", chunk_size=TAMANO_BLOQUE) as destination:
            while True:
                chunk = archivo.file.read(TAMANO_BLOQUE)
                if not chunk:
                    break
                size += len(chunk)
                if size > TAMANO_MAXIMO:
                    raise HTTPException(status_code=413, detail="FILE_TOO_LARGE")
                destination.write(chunk)
        if size == 0:
            raise HTTPException(status_code=422, detail="EMPTY_FILE")
        url = f"/api/movil/messages/media/{quote(object_name, safe='/')}"
        return {
            "url": url,
            "objectName": object_name,
            "contentType": content_type,
            "size": size,
            "private": True,
        }
    except HTTPException:
        if blob is not None:
            try:
                blob.delete()
            except Exception:
                pass
        raise
    except GoogleAPIError as error:
        if blob is not None:
            try:
                blob.delete()
            except Exception:
                pass
        raise HTTPException(status_code=502, detail="PRIVATE_SUPPORT_UPLOAD_FAILED") from error
    except Exception as error:
        if blob is not None:
            try:
                blob.delete()
            except Exception:
                pass
        raise HTTPException(status_code=503, detail="PRIVATE_SUPPORT_UPLOAD_FAILED") from error


def obtener_adjunto_soporte_privado(
    db: Any, user: dict, object_name: str, coleccion_provider=None
):
    """Autoriza la descarga comprobando que el objeto pertenece a un mensaje visible."""
    if not object_name.startswith("support/") or ".." in object_name.split("/"):
        raise HTTPException(status_code=404, detail="ATTACHMENT_NOT_FOUND")
    user_id = str(user.get("_id") or "")
    role = str(user.get("role") or "").lower()
    es_admin = role in {"admin", "superadmin"}
    # El cliente puede abrir adjuntos enviados por soporte (support/admin/)
    # únicamente si están vinculados a un mensaje de su propia conversación.
    # Los adjuntos de otros clientes siguen bloqueados.
    es_adjunto_propio = object_name.startswith(f"support/{user_id}/")
    es_adjunto_soporte = object_name.startswith("support/admin/")
    if not es_admin and not (es_adjunto_propio or es_adjunto_soporte):
        raise HTTPException(status_code=404, detail="ATTACHMENT_NOT_FOUND")

    from urllib.parse import quote
    url = f"/api/movil/messages/media/{quote(object_name, safe='/')}"
    consulta = {"mediaUrl": url}
    if not es_admin:
        consulta["userId"] = user_id
    if (coleccion_provider or coleccion_mensajes)(db).find_one(consulta, projection={"_id": 1}) is None:
        raise HTTPException(status_code=404, detail="ATTACHMENT_NOT_FOUND")
    if not settings.gcs_private_bucket_name:
        raise HTTPException(status_code=503, detail="PRIVATE_SUPPORT_STORAGE_NOT_CONFIGURED")

    bucket = storage.Client().bucket(settings.gcs_private_bucket_name)
    blob = bucket.blob(object_name)
    try:
        blob.reload()
    except NotFound as error:
        raise HTTPException(status_code=404, detail="ATTACHMENT_NOT_FOUND") from error
    except GoogleAPIError as error:
        raise HTTPException(status_code=502, detail="PRIVATE_SUPPORT_STORAGE_ERROR") from error
    return blob
