from fastapi import APIRouter, Depends, Query, Request, HTTPException
from fastapi.responses import StreamingResponse
import re

from backend.modelo.mensajes import MensajeCrear, RespuestaAdminCrear
from backend.middleware.autorizacion import requerir_administrador
from backend.rutas.autenticacion import (
    obtener_db,
    usuario_actual,
    usuario_actual_admin,
)
from backend.logica.mensajes import (
    crear_mensaje,
    listar_mensajes,
    listar_mensajes_admin,
    responder_mensaje_admin,
)
from backend.logica.media import obtener_adjunto_soporte_privado

router_movil_mensajes = APIRouter(
    prefix="/api/movil/messages", tags=["Mensajes móvil"]
)
router_admin_mensajes = APIRouter(
    prefix="/api/admin/messages",
    tags=["Mensajes administración"],
    dependencies=[Depends(requerir_administrador)],
)


@router_movil_mensajes.get("")
def obtener_mensajes(
    limit: int = Query(default=50, ge=1, le=100),
    cursor: str | None = Query(default=None),
    user=Depends(usuario_actual),
    db=Depends(obtener_db),
):
    return listar_mensajes(db, user, limit, cursor)


@router_movil_mensajes.post("", status_code=201)
def enviar_mensaje(
    datos: MensajeCrear,
    user=Depends(usuario_actual),
    db=Depends(obtener_db),
):
    return crear_mensaje(db, user, datos.model_dump())


@router_admin_mensajes.get("")
def obtener_mensajes_admin(
    user_id: str | None = Query(default=None, min_length=1),
    limit: int = Query(default=50, ge=1, le=100),
    cursor: str | None = Query(default=None),
    _admin=Depends(usuario_actual_admin),
    db=Depends(obtener_db),
):
    return listar_mensajes_admin(db, user_id, limit, cursor)


@router_admin_mensajes.post("/{user_id}", status_code=201)
def responder_cliente_admin(
    user_id: str,
    datos: RespuestaAdminCrear,
    admin=Depends(usuario_actual_admin),
    db=Depends(obtener_db),
):
    return responder_mensaje_admin(db, user_id, admin, datos.model_dump())


def _respuesta_adjunto_soporte_privado(object_name: str, request: Request, user: dict, db):
    blob = obtener_adjunto_soporte_privado(db, user, object_name)
    total = int(blob.size or 0)
    if total <= 0:
        raise HTTPException(status_code=404, detail="ATTACHMENT_NOT_FOUND")

    inicio, fin = 0, total - 1
    status_code = 200
    range_header = request.headers.get("range")
    if range_header:
        match = re.fullmatch(r"bytes=(\\d*)-(\\d*)", range_header.strip())
        if not match:
            raise HTTPException(status_code=416, detail="INVALID_RANGE")
        raw_start, raw_end = match.groups()
        if not raw_start:
            suffix = int(raw_end or 0)
            if suffix <= 0:
                raise HTTPException(status_code=416, detail="INVALID_RANGE")
            inicio = max(0, total - suffix)
        else:
            inicio = int(raw_start)
            fin = min(total - 1, int(raw_end)) if raw_end else total - 1
        if inicio >= total or fin < inicio:
            raise HTTPException(status_code=416, detail="INVALID_RANGE")
        status_code = 206

    longitud = fin - inicio + 1

    def transmitir():
        with blob.open("rb", chunk_size=1024 * 1024) as source:
            source.seek(inicio)
            restante = longitud
            while restante > 0:
                bloque = source.read(min(1024 * 1024, restante))
                if not bloque:
                    break
                restante -= len(bloque)
                yield bloque

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(longitud),
        "Cache-Control": "private, no-store, max-age=0",
        "X-Content-Type-Options": "nosniff",
    }
    if status_code == 206:
        headers["Content-Range"] = f"bytes {inicio}-{fin}/{total}"
    return StreamingResponse(
        transmitir(),
        status_code=status_code,
        media_type=blob.content_type or "application/octet-stream",
        headers=headers,
    )


@router_movil_mensajes.get("/media/{object_name:path}")
def descargar_adjunto_soporte(
    object_name: str,
    request: Request,
    user=Depends(usuario_actual),
    db=Depends(obtener_db),
):
    """Descarga privada autenticada para clientes."""
    return _respuesta_adjunto_soporte_privado(object_name, request, user, db)


@router_admin_mensajes.get("/media/{object_name:path}")
def descargar_adjunto_soporte_admin(
    object_name: str,
    request: Request,
    admin=Depends(usuario_actual_admin),
    db=Depends(obtener_db),
):
    """Descarga privada autenticada para el personal de soporte."""
    return _respuesta_adjunto_soporte_privado(object_name, request, admin, db)
