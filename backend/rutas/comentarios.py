from fastapi import APIRouter, Depends, Header, HTTPException

from backend.modelo.comentarios import ComentarioCrear
from backend.rutas.autenticacion import obtener_db, usuario_actual
from backend.logica.autenticacion import verificar_token
from backend.logica.comentarios import crear_comentario, listar_comentarios


router_movil_comentarios = APIRouter(
    prefix="/api/movil/comments", tags=["Comentarios móvil"]
)


@router_movil_comentarios.get("/{product_id}")
def obtener_comentarios(
    product_id: str,
    authorization: str | None = Header(default=None),
    db=Depends(obtener_db),
):
    # La lectura es pública; si hay token, se valida para aplicar filtros personales.
    user_id = ""
    if authorization:
        if not authorization.startswith("Bearer ") or not authorization[7:].strip():
            raise HTTPException(status_code=401, detail="INVALID_AUTHORIZATION")
        user = verificar_token(authorization[7:].strip(), db, "movil")
        user_id = str(user["_id"])
    return listar_comentarios(db, product_id, user_id)


@router_movil_comentarios.post("/{product_id}", status_code=201)
def publicar_comentario(
    product_id: str,
    datos: ComentarioCrear,
    user=Depends(usuario_actual),
    db=Depends(obtener_db),
):
    return crear_comentario(db, user, product_id, datos.text)
