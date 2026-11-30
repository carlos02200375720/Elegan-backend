from fastapi import HTTPException


TRANSICIONES_ORDEN = {
    "bank_transfer": {
        "pendiente_pago": {"cancelado"},
        "pendiente_validacion": {"cancelado"},
        "comprobante_rechazado": {"cancelado"},
        "confirmado": {"en_proceso", "cancelado"},
        "en_proceso": {"enviado", "cancelado"},
        "enviado": {"entregado"},
        "entregado": set(),
        "cancelado": set(),
    },
    "cash_on_delivery": {
        "pendiente_confirmacion": {"confirmado", "cancelado"},
        "confirmado": {"en_proceso", "cancelado"},
        "en_proceso": {"enviado", "cancelado"},
        "enviado": {"entregado"},
        "entregado": set(),
        "cancelado": set(),
    },
}


def validar_transicion_orden(orden: dict, nuevo_estado: str) -> bool:
    """Valida el siguiente estado; devuelve False si ya estaba aplicado."""
    estado_actual = str(orden.get("status") or "")
    if estado_actual == nuevo_estado:
        return False

    metodo = str(orden.get("paymentMethod") or "")
    pago = str(orden.get("paymentStatus") or "")
    if metodo == "bank_transfer" and pago != "verified" and nuevo_estado != "cancelado":
        raise HTTPException(status_code=409, detail="TRANSFER_NOT_VERIFIED")

    transiciones = TRANSICIONES_ORDEN.get(metodo)
    if transiciones is None or nuevo_estado not in transiciones.get(estado_actual, set()):
        raise HTTPException(status_code=409, detail="INVALID_ORDER_TRANSITION")

    if metodo == "cash_on_delivery" and pago != "cash_on_delivery":
        raise HTTPException(status_code=409, detail="INVALID_COD_PAYMENT_STATE")
    return True
