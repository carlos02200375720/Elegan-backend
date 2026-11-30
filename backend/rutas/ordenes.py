from fastapi import APIRouter, Depends, Query

from backend.modelo.ordenes import OrdenActualizarEstado
from backend.middleware.autorizacion import requerir_administrador
from backend.rutas.autenticacion import obtener_db, usuario_actual
from backend.logica.pagos_transferencia import liberar_transferencias_vencidas
from backend.logica.ordenes import (
    actualizar_estado_orden,
    listar_ordenes,
    obtener_resumen_productos_vendidos,
)

router_movil_ordenes = APIRouter(
    prefix="/api/movil/orders", tags=["Órdenes móvil"]
)
router_admin_ordenes = APIRouter(
    prefix="/api/admin/orders",
    tags=["Órdenes administración"],
    dependencies=[Depends(requerir_administrador)],
)


@router_movil_ordenes.get("")
def listar_ordenes_movil(
    limit: int = Query(default=50, ge=1, le=100),
    cursor: str | None = Query(default=None),
    user=Depends(usuario_actual), db=Depends(obtener_db)
):
    return listar_ordenes(db, user, solo_usuario=True, limit=limit, cursor=cursor)


@router_admin_ordenes.get("")
def listar_ordenes_admin(
    limit: int = Query(default=50, ge=1, le=100),
    cursor: str | None = Query(default=None),
    user=Depends(requerir_administrador), db=Depends(obtener_db)
):
    liberar_transferencias_vencidas(db)
    return listar_ordenes(db, user, solo_usuario=False, limit=limit, cursor=cursor)


@router_admin_ordenes.get("/best-sellers")
def resumen_productos_mas_vendidos_admin(
    limit: int = Query(default=10, ge=1, le=50),
    _admin=Depends(requerir_administrador), db=Depends(obtener_db),
):
    return obtener_resumen_productos_vendidos(db, limite=limit)


@router_admin_ordenes.patch("/{order_id}")
def actualizar_estado_orden_admin(
    order_id: str,
    datos: OrdenActualizarEstado,
    db=Depends(obtener_db),
):
    return actualizar_estado_orden(db, order_id, datos.status)

