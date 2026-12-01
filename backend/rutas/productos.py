from typing import Literal
from time import perf_counter

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from backend.modelo.productos import ProductoActualizar, ProductoCrear
from backend.middleware.autorizacion import requerir_administrador
from backend.rutas.autenticacion import obtener_db
from backend.logica.autenticacion import verificar_token
from backend.logica.recomendaciones import obtener_recomendaciones
from backend.logica.ml_observabilidad import registrar_inferencia_recomendacion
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
    started = perf_counter()
    try:
        resultado = recomendar_productos(
            db, product_id, limit, user_id=str(user["_id"]) if user else None,
            visitor_id=visitor_id,
        )
    except Exception as error:
        registrar_inferencia_recomendacion(
            db, placement="detail", endpoint="product_recommendations",
            duracion_ms=(perf_counter() - started) * 1000,
            error_tipo=type(error).__name__,
        )
        raise
    registrar_inferencia_recomendacion(
        db, placement="detail", endpoint="product_recommendations",
        duracion_ms=(perf_counter() - started) * 1000,
        resultado=resultado if isinstance(resultado, dict) else {},
    )
    return resultado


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
    started = perf_counter()
    try:
        resultado = obtener_recomendaciones(
            db,
            user_id=str(user["_id"]) if user else None,
            visitor_id=visitor_id,
            limite=limit,
            ubicacion=placement,
            categoria=category,
        )
    except Exception as error:
        registrar_inferencia_recomendacion(
            db, placement=placement, endpoint="recommendations",
            duracion_ms=(perf_counter() - started) * 1000,
            error_tipo=type(error).__name__,
        )
        raise
    registrar_inferencia_recomendacion(
        db, placement=placement, endpoint="recommendations",
        duracion_ms=(perf_counter() - started) * 1000,
        resultado=resultado,
    )
    return resultado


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
