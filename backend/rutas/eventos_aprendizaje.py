from fastapi import APIRouter, Depends, Header, HTTPException

from backend.logica.autenticacion import verificar_token
from backend.logica.eventos_aprendizaje import (
    inicializar_indices_eventos_aprendizaje,
    registrar_lote_eventos_aprendizaje,
)
from backend.modelo.eventos_aprendizaje import LoteEventosAprendizaje
from backend.rutas.autenticacion import obtener_db

router_eventos_aprendizaje = APIRouter(
    prefix="/api/movil/learning-events", tags=["Eventos de aprendizaje"]
)


@router_eventos_aprendizaje.post("", status_code=202)
def recibir_eventos_aprendizaje(
    datos: LoteEventosAprendizaje,
    authorization: str | None = Header(default=None),
    db=Depends(obtener_db),
):
    user_id = None
    if authorization:
        if not authorization.startswith("Bearer ") or not authorization[7:].strip():
            raise HTTPException(status_code=401, detail="INVALID_AUTHORIZATION")
        usuario = verificar_token(authorization[7:].strip(), db, "movil")
        user_id = str(usuario["_id"])

    visitor_id = datos.visitor_id if user_id is None else None
    resultado = registrar_lote_eventos_aprendizaje(
        db,
        [evento.model_dump(by_alias=True, exclude_none=True) for evento in datos.events],
        user_id=user_id,
        visitor_id=visitor_id,
    )
    return resultado
