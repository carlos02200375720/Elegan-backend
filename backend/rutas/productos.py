from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from backend.modelo.productos import ProductoActualizar, ProductoCrear
from backend.middleware.autorizacion import requerir_administrador
from backend.rutas.autenticacion import obtener_db
from backend.logica.autenticacion import verificar_token
from backend.logica.recomendaciones import obtener_recomendaciones
from backend.logica.ml_observabilidad import ejecutar_recomendacion_observada
from backend.logica.vistas_productos import registrar_vista_producto
from backend.logica.tareas_multimedia import procesar_tareas_multimedia
from backend.logica.productos import (
    actualizar_producto,
    crear_producto,
    eliminar_producto,
    listar_productos,
    obtener_producto,
    recomendar_productos,
)

router_movil_productos = APIRouter(
    prefix="/api/movil/products", tags=["Productos móvil"]
)
router_admin_productos = APIRouter(
    prefix="/api/admin/products",
    tags=["Productos administración"],
    dependencies=[Depends(requerir_administrador)],
)


class DatosVistaProducto(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    event_id: str = Field(alias="eventId", min_length=1, max_length=128)
    visitor_id: str | None = Field(default=None, alias="visitorId", max_length=128)
    source: Literal["home", "catalog", "detail"] = "detail"


@router_movil_productos.get("")
def listar_productos_movil(
    limit: int = Query(default=50, ge=1, le=100),
    cursor: str | None = Query(default=None),
    db=Depends(obtener_db),
):
    # El catálogo móvil expone productos publicados y su conteo persistente de comentarios.
    return listar_productos(
        db,
        solo_publicados=True,
        incluir_conteo_comentarios=True,
        limit=limit,
        cursor=cursor,
    )



@router_movil_productos.post("/{product_id}/view")
def registrar_vista_producto_movil(
    product_id: str,
    datos: DatosVistaProducto,
    authorization: str | None = Header(default=None),
    db=Depends(obtener_db),
):
    user = None
    if authorization:
        if not authorization.startswith("Bearer ") or not authorization[7:].strip():
            raise HTTPException(status_code=401, detail="INVALID_AUTHORIZATION")
        user = verificar_token(authorization[7:].strip(), db, "movil")
    return registrar_vista_producto(
        db,
        product_id=product_id,
        event_id=datos.event_id,
        user=user,
        visitor_id=datos.visitor_id,
        source=datos.source,
    )


@router_movil_productos.get("/{product_id}/recommended")
def recomendar_productos_movil(
    product_id: str,
    limit: int = Query(default=12, ge=1, le=30),
    visitor_id: str | None = Query(default=None, alias="visitorId", max_length=128),
    authorization: str | None = Header(default=None),
    db=Depends(obtener_db),
):
    user = None
    if authorization:
        if not authorization.startswith("Bearer ") or not authorization[7:].strip():
            raise HTTPException(status_code=401, detail="INVALID_AUTHORIZATION")
        user = verificar_token(authorization[7:].strip(), db, "movil")
    return ejecutar_recomendacion_observada(
        db, recomendar_productos, product_id, limit,
        placement="detail", endpoint="product_recommendations",
        user_id=str(user["_id"]) if user else None,
        visitor_id=visitor_id,
    )


@router_movil_productos.get("/recommendations")
def recomendaciones_movil(
    placement: str = Query(default="home", pattern="^(home|catalog)$"),
    limit: int = Query(default=12, ge=1, le=30),
    category: str | None = Query(default=None, max_length=120),
    visitor_id: str | None = Query(default=None, alias="visitorId", max_length=128),
    authorization: str | None = Header(default=None),
    db=Depends(obtener_db),
):
    user = None
    if authorization:
        if not authorization.startswith("Bearer ") or not authorization[7:].strip():
            raise HTTPException(status_code=401, detail="INVALID_AUTHORIZATION")
        user = verificar_token(authorization[7:].strip(), db, "movil")
    return ejecutar_recomendacion_observada(
        db, obtener_recomendaciones,
        placement=placement, endpoint="recommendations",
        user_id=str(user["_id"]) if user else None,
        visitor_id=visitor_id,
        limite=limit, ubicacion=placement, categoria=category,
    )


@router_movil_productos.get("/personalized")
def productos_personalizados_movil(
    page: int = Query(default=1, ge=1, le=101),
    limit: int = Query(default=20, ge=1, le=50),
    category: str | None = Query(default=None, max_length=120),
    query: str | None = Query(default=None, alias="q", max_length=120),
    visitor_id: str | None = Query(default=None, alias="visitorId", max_length=128),
    authorization: str | None = Header(default=None),
    db=Depends(obtener_db),
):
    """Feed paginado: cada página se ordena con el perfil individual del cliente."""
    user = None
    if authorization:
        if not authorization.startswith("Bearer ") or not authorization[7:].strip():
            raise HTTPException(status_code=401, detail="INVALID_AUTHORIZATION")
        user = verificar_token(authorization[7:].strip(), db, "movil")
    if user is None and not (visitor_id and visitor_id.strip()):
        raise HTTPException(status_code=400, detail="RECOMMENDATION_IDENTITY_REQUIRED")
    offset = (page - 1) * limit
    return ejecutar_recomendacion_observada(
        db,
        obtener_recomendaciones,
        placement="home" if not category and not query else "catalog",
        endpoint="personalized_product_feed",
        user_id=str(user["_id"]) if user else None,
        visitor_id=visitor_id,
        limite=limit,
        ubicacion="home" if not category and not query else "catalog",
        categoria=category,
        offset=offset,
        consulta=query,
    )


@router_movil_productos.get("/{product_id}")
def obtener_producto_movil(product_id: str, db=Depends(obtener_db)):
    # Un borrador no puede consultarse desde la API móvil.
    return obtener_producto(db, product_id, solo_publicados=True)


@router_admin_productos.get("")
def listar_productos_admin(
    limit: int = Query(default=50, ge=1, le=100),
    cursor: str | None = Query(default=None),
    db=Depends(obtener_db),
):
    # El panel necesita ver tanto borradores como productos publicados.
    return listar_productos(db, limit=limit, cursor=cursor)


@router_admin_productos.get("/{product_id}")
def obtener_producto_admin(product_id: str, db=Depends(obtener_db)):
    return obtener_producto(db, product_id)


@router_admin_productos.post("", status_code=201)
def crear_producto_admin(datos: ProductoCrear, db=Depends(obtener_db)):
    # Los productos nuevos quedan como borrador salvo publicación explícita.
    return crear_producto(db, datos.model_dump())


@router_admin_productos.patch("/{product_id}")
def actualizar_producto_admin(
    product_id: str,
    datos: ProductoActualizar,
    background_tasks: BackgroundTasks,
    db=Depends(obtener_db),
):
    resultado = actualizar_producto(db, product_id, datos.model_dump(exclude_unset=True))
    background_tasks.add_task(procesar_tareas_multimedia, db)
    return resultado


@router_admin_productos.delete("/{product_id}")
def eliminar_producto_admin(
    product_id: str,
    background_tasks: BackgroundTasks,
    db=Depends(obtener_db),
):
    resultado = eliminar_producto(db, product_id)
    background_tasks.add_task(procesar_tareas_multimedia, db)
    return resultado
