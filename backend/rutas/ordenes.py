from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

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
    limit: int = Query(default=5, ge=1, le=100),
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    _admin=Depends(requerir_administrador), db=Depends(obtener_db),
):
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=422, detail="INVALID_DATE_RANGE")

    # Las fechas del panel se interpretan en hora local de República Dominicana (UTC-4).
    zona_local = timezone(timedelta(hours=-4))
    fecha_inicio = (
        datetime.combine(start_date, time.min, tzinfo=zona_local).astimezone(timezone.utc)
        if start_date else None
    )
    fecha_fin_exclusiva = (
        datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=zona_local).astimezone(timezone.utc)
        if end_date else None
    )
    return obtener_resumen_productos_vendidos(
        db,
        limite=limit,
        fecha_inicio=fecha_inicio,
        fecha_fin_exclusiva=fecha_fin_exclusiva,
    )


@router_admin_ordenes.patch("/{order_id}")
def actualizar_estado_orden_admin(
    order_id: str,
    datos: OrdenActualizarEstado,
    db=Depends(obtener_db),
):
    return actualizar_estado_orden(db, order_id, datos.status)

