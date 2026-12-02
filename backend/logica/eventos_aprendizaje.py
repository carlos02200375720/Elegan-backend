import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException
from pymongo import ASCENDING, DESCENDING
from pymongo.errors import DuplicateKeyError

from backend.logica.ml_perfiles_usuario import WEIGHTS, registrar_senal_interes
from backend.logica.ml_recuperacion_perfiles import (
    encolar_proyeccion_perfil, marcar_proyeccion_aplicada,
)

COLECCION_EVENTOS_APRENDIZAJE = "learning_events"

EVENTOS_CON_PRODUCTO = {
    "product_impression", "product_view", "like", "save", "share",
    "add_to_cart", "remove_from_cart", "recommendation_impression",
    "recommendation_click",
}


def inicializar_indices_eventos_aprendizaje(db: Any) -> None:
    eventos = db[COLECCION_EVENTOS_APRENDIZAJE]
    db["learning_identity_links"].create_index(
        [("visitorIdHash", ASCENDING)], unique=True,
        name="uq_learning_identity_visitor_hash",
    )
    db["learning_identity_links"].create_index(
        [("userId", ASCENDING)], name="idx_learning_identity_user",
    )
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
    eventos.create_index(
        [("impressionId", ASCENDING), ("eventType", ASCENDING)],
        name="idx_learning_events_impression_type",
        sparse=True,
    )


def registrar_lote_eventos_aprendizaje(
    db: Any, eventos: list[dict], user_id: str | None, visitor_id: str | None
) -> dict:
    if not user_id and not visitor_id:
        raise HTTPException(status_code=422, detail="VISITOR_ID_REQUIRED")

    eventos_preparados = []
    for evento in eventos:
        tipo = evento["eventType"]
        product_id = str(evento.get("productId") or "").strip() or None
        if tipo in EVENTOS_CON_PRODUCTO and not product_id:
            raise HTTPException(status_code=422, detail="PRODUCT_ID_REQUIRED")
        producto = None
        if product_id:
            producto = db["products"].find_one(
                {"_id": product_id, "isActive": True},
                {"_id": 1, "category": 1, "price": 1, "createdAt": 1, "isFeatured": 1},
            )
            if producto is None:
                raise HTTPException(status_code=404, detail="PRODUCT_NOT_FOUND")
        eventos_preparados.append((evento, tipo, product_id, producto))

    ahora = datetime.now(timezone.utc)
    visitor_hash = hashlib.sha256(visitor_id.encode("utf-8")).hexdigest() if visitor_id else None
    if user_id and visitor_hash:
        links = db["learning_identity_links"]
        try:
            links.update_one(
                {"visitorIdHash": visitor_hash},
                {"$setOnInsert": {"visitorIdHash": visitor_hash, "userId": user_id, "linkedAt": ahora}},
                upsert=True,
            )
        except DuplicateKeyError:
            # Otra cuenta pudo vincular el mismo visitante concurrentemente.
            pass
        enlace = links.find_one({"visitorIdHash": visitor_hash}, {"userId": 1})
        if enlace and str(enlace.get("userId") or "") != str(user_id):
            # Conserva el evento bajo la cuenta autenticada, pero nunca mezcla
            # el historial anónimo que ya pertenece a otra cuenta.
            visitor_hash = None

    aceptados = duplicados = 0
    coleccion = db[COLECCION_EVENTOS_APRENDIZAJE]
    feature_times = [
        evento.get("occurredAt")
        for evento, tipo, _, _ in eventos_preparados
        if tipo == "recommendation_impression"
        and isinstance(evento.get("occurredAt"), datetime)
        and evento["occurredAt"] <= ahora
        and abs((ahora - evento["occurredAt"]).total_seconds()) <= 900
    ]
    feature_cache: dict = {
        "context_as_of": min(feature_times) if feature_times else ahora,
        "received_before": ahora,
    }
    for evento, tipo, product_id, producto in eventos_preparados:
        ocurrido = evento.get("occurredAt")
        if (
            not isinstance(ocurrido, datetime)
            or ocurrido > ahora + timedelta(minutes=5)
            or ocurrido > ahora
            or ocurrido < ahora - timedelta(days=30)
        ):
            ocurrido = ahora
        documento = {
            "eventId": evento["eventId"],
            "eventType": tipo,
            "eventVersion": 3,
            "occurredAt": ocurrido,
            "receivedAt": ahora,
        }
        if user_id:
            documento["userId"] = user_id
        if visitor_hash:
            documento["visitorIdHash"] = visitor_hash
        for campo in (
            "productId", "categoryId", "sessionId", "placement",
            "source", "position", "resultCount", "queryLength", "modelVersion",
            "recommendationRequestId", "impressionId",
        ):
            valor = evento.get(campo)
            if valor is not None:
                documento[campo] = valor
        snapshot_reciente = (
            producto is not None and abs((ahora - ocurrido).total_seconds()) <= 900
        )
        if snapshot_reciente:
            documento["productCategorySnapshot"] = str(producto.get("category") or "")
            documento["productPriceSnapshot"] = producto.get("price")
            documento["productFeaturedSnapshot"] = bool(producto.get("isFeatured"))
            documento["productCreatedAtSnapshot"] = producto.get("createdAt")
        if (
            tipo == "recommendation_impression" and snapshot_reciente
        ):
            from backend.logica.ml_conversion_features import capturar_features_impresion
            contexto = {**evento, "userId": user_id, "visitorIdHash": visitor_hash}
            try:
                documento["conversionFeatures"] = capturar_features_impresion(
                    db, contexto, producto, ocurrido, feature_cache
                )
                documento["conversionFeatureSchemaVersion"] = 3
            except Exception:
                logging.getLogger("elegan.ml").exception(
                    "No se pudo capturar el snapshot de conversión; "
                    "el evento se conserva sin usarlo para entrenar."
                )
        existente = coleccion.find_one(
            {"eventId": documento["eventId"]},
            {"eventType": 1, "userId": 1, "visitorIdHash": 1, "productId": 1},
        )
        if existente is not None:
            misma_identidad = (
                existente.get("eventType") == tipo
                and existente.get("productId") == product_id
                and (
                    (user_id and existente.get("userId") == user_id)
                    or (visitor_hash and existente.get("visitorIdHash") == visitor_hash)
                )
            )
            if not misma_identidad:
                raise HTTPException(status_code=409, detail="EVENT_ID_CONFLICT")
            if user_id and visitor_hash and not existente.get("userId"):
                coleccion.update_one(
                    {"eventId": documento["eventId"], "visitorIdHash": visitor_hash},
                    {"$set": {"userId": user_id}},
                )
            duplicados += 1
            continue

        queue_id = None
        if tipo in WEIGHTS:
            queue_id = encolar_proyeccion_perfil(
                db, COLECCION_EVENTOS_APRENDIZAJE, "eventId", documento["eventId"]
            )
        try:
            coleccion.insert_one(documento)
        except DuplicateKeyError:
            # Una petición concurrente pudo insertar el mismo eventId después
            # de nuestra lectura; la cola determinista procesará el documento ganador.
            existente = coleccion.find_one(
                {"eventId": documento["eventId"]},
                {"eventType": 1, "userId": 1, "visitorIdHash": 1, "productId": 1},
            )
            misma_identidad = (
                existente is not None
                and existente.get("eventType") == tipo
                and existente.get("productId") == product_id
                and (
                    (user_id and existente.get("userId") == user_id)
                    or (visitor_hash and existente.get("visitorIdHash") == visitor_hash)
                )
            )
            if not misma_identidad:
                raise HTTPException(status_code=409, detail="EVENT_ID_CONFLICT")
            duplicados += 1
            continue

        if queue_id:
            try:
                registrar_senal_interes(
                    db, documento, user_id, visitor_hash, producto, ocurrido,
                )
                marcar_proyeccion_aplicada(db, queue_id)
            except Exception:
                logging.getLogger("elegan.ml").exception(
                    "El evento se guardó; su proyección quedó pendiente en la cola durable."
                )
        aceptados += 1
        if tipo in {"recommendation_impression", "recommendation_click"} and documento.get("modelVersion"):
            dia = ahora.strftime("%Y-%m-%d")
            version = documento["modelVersion"]
            campo = "impressions" if tipo == "recommendation_impression" else "clicks"
            db["ml_recommendation_feedback"].update_one(
                {"_id": f"{dia}:{version}"},
                {"$inc": {campo: 1},
                 "$setOnInsert": {"date": dia, "modelVersion": version}},
                upsert=True,
            )

    return {"success": True, "accepted": aceptados, "duplicates": duplicados}
