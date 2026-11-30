import hashlib
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from pymongo import ASCENDING, DESCENDING
from pymongo.errors import DuplicateKeyError

COLECCION_EVENTOS_APRENDIZAJE = "learning_events"

EVENTOS_CON_PRODUCTO = {
    "product_impression", "product_view", "like", "save", "share",
    "add_to_cart", "remove_from_cart", "recommendation_impression",
    "recommendation_click",
}


def inicializar_indices_eventos_aprendizaje(db: Any) -> None:
    eventos = db[COLECCION_EVENTOS_APRENDIZAJE]
    eventos.create_index(
        [("eventId", ASCENDING)], unique=True,
        name="uq_learning_events_event_id",
    )
    eventos.create_index(
        [("userId", ASCENDING), ("receivedAt", DESCENDING)],
        name="idx_learning_events_user_received",
    )
    eventos.create_index(
        [("visitorIdHash", ASCENDING), ("receivedAt", DESCENDING)],
        name="idx_learning_events_visitor_received",
    )
    eventos.create_index(
        [("productId", ASCENDING), ("receivedAt", DESCENDING)],
        name="idx_learning_events_product_received",
    )
    eventos.create_index(
        [("eventType", ASCENDING), ("receivedAt", DESCENDING)],
        name="idx_learning_events_type_received",
    )


def registrar_lote_eventos_aprendizaje(
    db: Any, eventos: list[dict], user_id: str | None, visitor_id: str | None
) -> dict:
    if not user_id and not visitor_id:
        raise HTTPException(status_code=422, detail="VISITOR_ID_REQUIRED")

    # Validar el lote completo antes de escribir: un evento inválido no debe
    # dejar un lote parcialmente persistido.
    eventos_preparados = []
    for evento in eventos:
        tipo = evento["eventType"]
        product_id = str(evento.get("productId") or "").strip() or None
        if tipo in EVENTOS_CON_PRODUCTO and not product_id:
            raise HTTPException(status_code=422, detail="PRODUCT_ID_REQUIRED")
        if product_id:
            producto = db["products"].find_one(
                {"_id": product_id, "isActive": True}, {"_id": 1}
            )
            if producto is None:
                raise HTTPException(status_code=404, detail="PRODUCT_NOT_FOUND")
        eventos_preparados.append((evento, tipo, product_id))

    ahora = datetime.now(timezone.utc)
    aceptados = 0
    duplicados = 0
    coleccion = db[COLECCION_EVENTOS_APRENDIZAJE]

    for evento, tipo, product_id in eventos_preparados:
        documento = {
            "eventId": evento["eventId"],
            "eventType": tipo,
            "eventVersion": 1,
            "receivedAt": ahora,
        }
        if user_id:
            documento["userId"] = user_id
        else:
            documento["visitorIdHash"] = hashlib.sha256(visitor_id.encode("utf-8")).hexdigest()
        for campo in (
            "productId", "categoryId", "sessionId", "placement",
            "source", "position", "resultCount", "queryLength",
        ):
            valor = evento.get(campo)
            if valor is not None:
                documento[campo] = valor

        try:
            coleccion.insert_one(documento)
            aceptados += 1
        except DuplicateKeyError:
            existente = coleccion.find_one(
                {"eventId": documento["eventId"]},
                {"eventType": 1, "userId": 1, "visitorIdHash": 1, "productId": 1},
            )
            misma_identidad = (
                existente is not None
                and existente.get("eventType") == tipo
                and existente.get("userId") == user_id
                and existente.get("visitorIdHash") == (
                    None if user_id else hashlib.sha256(visitor_id.encode("utf-8")).hexdigest()
                )
                and existente.get("productId") == product_id
            )
            if not misma_identidad:
                raise HTTPException(status_code=409, detail="EVENT_ID_CONFLICT")
            duplicados += 1

    return {
        "success": True,
        "accepted": aceptados,
        "duplicates": duplicados,
    }
