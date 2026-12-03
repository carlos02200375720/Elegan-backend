"""Registro y ciclo de vida de adjuntos privados del chat de soporte.

Solo administra objetos bajo support/ del bucket privado. No toca comprobantes
ni medios del catálogo. La limpieza real requiere habilitación explícita.
"""
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote, urlsplit

from google.api_core.exceptions import NotFound
from google.cloud import storage
from pymongo import ASCENDING
from pymongo.errors import PyMongoError

from backend.configuracion import settings

COLECCION = "supportAttachments"
PREFIJO = "/api/movil/messages/media/"
RETENCION_DIAS = 30
LEASE_MINUTOS = 10


def _ahora():
    return datetime.now(timezone.utc)


def object_name_desde_url(media_url: str | None) -> str | None:
    if not media_url:
        return None
    parsed = urlsplit(str(media_url))
    if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
        return None
    if not parsed.path.startswith(PREFIJO):
        return None
    nombre = unquote(parsed.path[len(PREFIJO):])
    partes = nombre.split("/")
    if len(partes) < 3 or partes[0] != "support" or any(p in {"", ".", ".."} for p in partes):
        return None
    return nombre


def inicializar_indices_adjuntos_soporte(db):
    coleccion = db[COLECCION]
    coleccion.create_index([("status", ASCENDING), ("expiresAt", ASCENDING)],
                           name="idx_support_attachments_cleanup")
    coleccion.create_index([("ownerId", ASCENDING), ("createdAt", ASCENDING)],
                           name="idx_support_attachments_owner_created")
    coleccion.create_index([("leaseUntil", ASCENDING)],
                           name="idx_support_attachments_lease")


def registrar_adjunto_soporte(db, object_name: str, owner_id: str,
                               content_type: str, size: int):
    if not object_name.startswith("support/") or ".." in object_name.split("/"):
        raise ValueError("INVALID_SUPPORT_OBJECT")
    now = _ahora()
    db[COLECCION].insert_one({
        "_id": object_name,
        "objectName": object_name,
        "ownerId": str(owner_id),
        "contentType": str(content_type),
        "size": int(size),
        "status": "active",
        "createdAt": now,
        "updatedAt": now,
        "expiresAt": now + timedelta(days=RETENCION_DIAS),
        "messageId": None,
        "conversationUserId": None,
        "deleteAttempts": 0,
    })


def asociar_adjunto_a_mensaje(db, media_url: str | None, user_id: str,
                               message_id: str, expires_at: datetime):
    object_name = object_name_desde_url(media_url)
    if not object_name:
        return
    owner_path = object_name.split("/")[1]
    if owner_path not in {"admin", str(user_id)}:
        raise ValueError("SUPPORT_ATTACHMENT_OWNER_MISMATCH")
    result = db[COLECCION].update_one(
        {"_id": object_name, "status": "active", "expiresAt": {"$gt": _ahora()}},
        {"$set": {
            "conversationUserId": str(user_id),
            "messageId": str(message_id),
            "expiresAt": expires_at,
            "updatedAt": _ahora(),
        }},
    )
    if result.matched_count != 1:
        raise ValueError("SUPPORT_ATTACHMENT_NOT_AVAILABLE")


def renovar_adjuntos_conversacion(db, user_id: str, expires_at: datetime):
    mensajes = db["supportMessages"].find(
        {"userId": str(user_id), "mediaUrl": {"$regex": "^/api/movil/messages/media/support/"}},
        {"mediaUrl": 1},
    ).batch_size(100)
    lote: set[str] = set()

    def renovar_lote():
        if lote:
            db[COLECCION].update_many(
                {"_id": {"$in": list(lote)}, "status": "active"},
                {"$max": {"expiresAt": expires_at}, "$set": {"updatedAt": _ahora()}},
            )
            lote.clear()

    for mensaje in mensajes:
        nombre = object_name_desde_url(mensaje.get("mediaUrl"))
        if nombre:
            lote.add(nombre)
        if len(lote) >= 100:
            renovar_lote()
    renovar_lote()


def procesar_limpieza_adjuntos_soporte(db, limite: int = 50,
                                        habilitada: bool = False) -> dict:
    """Borra solo adjuntos registrados, vencidos y sin mensajes que los referencien."""
    if not habilitada:
        return {"claimed": 0, "deleted": 0, "skipped": "disabled"}
    if not settings.gcs_private_bucket_name:
        raise RuntimeError("PRIVATE_SUPPORT_STORAGE_NOT_CONFIGURED")

    ahora = _ahora()
    coleccion = db[COLECCION]
    resultado = {"claimed": 0, "deleted": 0, "retained": 0, "failed": 0}
    for _ in range(max(1, min(int(limite), 200))):
        owner = f"cleanup-{id(resultado)}-{_ahora().timestamp()}"
        try:
            # Recupera también trabajos cuyo proceso murió después de adquirir
            # el lease. El nuevo propietario reemplaza atómicamente al anterior.
            adjunto = coleccion.find_one_and_update(
                {"$or": [
                    {"status": "active", "expiresAt": {"$lte": ahora}},
                    {"status": "deleting", "$or": [
                        {"leaseUntil": {"$lte": ahora}},
                        {"leaseUntil": {"$exists": False}},
                        {"leaseUntil": None},
                    ]},
                ]},
                {"$set": {"status": "deleting", "leaseOwner": owner,
                          "leaseUntil": ahora + timedelta(minutes=LEASE_MINUTOS),
                          "updatedAt": ahora}},
                sort=[("expiresAt", ASCENDING)],
                return_document=True,
            )
        except PyMongoError:
            raise
        if not adjunto:
            break
        resultado["claimed"] += 1
        nombre = adjunto.get("objectName", "")
        if not nombre.startswith("support/") or ".." in nombre.split("/"):
            coleccion.update_one({"_id": adjunto["_id"], "status": "deleting",
                                  "leaseOwner": owner},
                                 {"$set": {"status": "active", "updatedAt": _ahora()},
                                  "$unset": {"leaseOwner": "", "leaseUntil": ""}})
            resultado["retained"] += 1
            continue

        referencia = db["supportMessages"].find_one(
            {"mediaUrl": PREFIJO + nombre},
            {"_id": 1, "expiresAt": 1},
        )
        if referencia:
            expiracion = referencia.get("expiresAt")
            if not isinstance(expiracion, datetime) or expiracion <= ahora:
                # La TTL de MongoDB puede tardar en retirar el mensaje vencido.
                # Se conserva el archivo durante un margen corto para no romper
                # una conversación que todavía siga siendo visible.
                expiracion = ahora + timedelta(hours=1)
            coleccion.update_one(
                {"_id": adjunto["_id"], "status": "deleting", "leaseOwner": owner},
                {"$set": {"status": "active", "expiresAt": expiracion,
                          "updatedAt": _ahora()},
                 "$unset": {"leaseOwner": "", "leaseUntil": ""}},
            )
            resultado["retained"] += 1
            continue

        try:
            blob = storage.Client().bucket(settings.gcs_private_bucket_name).blob(nombre)
            blob.delete()
        except NotFound:
            pass
        except Exception:
            coleccion.update_one(
                {"_id": adjunto["_id"], "status": "deleting", "leaseOwner": owner},
                {"$inc": {"deleteAttempts": 1},
                 "$set": {"status": "active", "expiresAt": _ahora() + timedelta(hours=1),
                          "lastErrorAt": _ahora(), "updatedAt": _ahora()},
                 "$unset": {"leaseOwner": "", "leaseUntil": ""}},
            )
            resultado["failed"] += 1
            continue

        coleccion.update_one(
            {"_id": adjunto["_id"], "status": "deleting", "leaseOwner": owner},
            {"$set": {"status": "deleted", "deletedAt": _ahora(), "updatedAt": _ahora()},
             "$unset": {"leaseOwner": "", "leaseUntil": ""}},
        )
        resultado["deleted"] += 1
    return resultado
