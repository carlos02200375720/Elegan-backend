from datetime import datetime, timedelta, timezone

from pymongo import ASCENDING

COLECCION_PRESENCIA = "user_presence"
VENTANA_ACTIVO_SEGUNDOS = 120
RETENCION_SEGUNDOS = 30 * 24 * 60 * 60


def inicializar_indices_presencia(db) -> None:
    presencia = db[COLECCION_PRESENCIA]
    presencia.create_index(
        [("lastSeen", ASCENDING)],
        expireAfterSeconds=RETENCION_SEGUNDOS,
        name="ttl_user_presence_last_seen",
    )


def registrar_actividad(db, user: dict) -> dict:
    """Compatibilidad temporal con clientes Android que aún usan HTTP heartbeat."""
    ahora = datetime.now(timezone.utc)
    user_id = str(user.get("_id") or "")
    if not user_id:
        raise ValueError("USER_ID_REQUIRED")
    db[COLECCION_PRESENCIA].update_one(
        {"_id": user_id},
        {
            "$set": {
                "lastSeen": ahora,
                "role": str(user.get("role") or "customer"),
            },
            "$setOnInsert": {"createdAt": ahora},
        },
        upsert=True,
    )
    return {
        "active": True,
        "lastSeen": ahora.isoformat(),
        "activeWindowSeconds": VENTANA_ACTIVO_SEGUNDOS,
    }


def registrar_presencia_conexion(
    db, user: dict, connection_id: str, state: str
) -> dict:
    """Guarda la presencia de cada conexión para soportar varios dispositivos por usuario."""
    if state not in {"foreground", "background"}:
        raise ValueError("INVALID_PRESENCE_STATE")
    user_id = str(user.get("_id") or "")
    if not user_id:
        raise ValueError("USER_ID_REQUIRED")

    ahora = datetime.now(timezone.utc)
    presence_id = f"{user_id}:{connection_id}"
    db[COLECCION_PRESENCIA].update_one(
        {"_id": presence_id},
        {
            "$set": {
                "userId": user_id,
                "role": str(user.get("role") or "customer"),
                "state": state,
                "lastSeen": ahora,
            },
            "$setOnInsert": {"createdAt": ahora},
        },
        upsert=True,
    )
    return {
        "active": state == "foreground",
        "state": state,
        "lastSeen": ahora.isoformat(),
        "activeWindowSeconds": VENTANA_ACTIVO_SEGUNDOS,
    }


def cerrar_presencia_conexion(db, user_id: str, connection_id: str) -> None:
    if not user_id or not connection_id:
        return
    db[COLECCION_PRESENCIA].update_one(
        {"_id": f"{user_id}:{connection_id}"},
        {
            "$set": {
                "state": "disconnected",
                "lastSeen": datetime.now(timezone.utc),
            }
        },
    )


def obtener_usuarios_activos(db) -> dict:
    ahora = datetime.now(timezone.utc)
    limite = ahora - timedelta(seconds=VENTANA_ACTIVO_SEGUNDOS)
    resultado = list(
        db[COLECCION_PRESENCIA].aggregate(
            [
                {
                    "$match": {
                        "lastSeen": {"$gte": limite},
                        "role": "customer",
                        "$or": [
                            {"state": "foreground"},
                            {"state": {"$exists": False}},
                        ],
                    }
                },
                # Cuenta usuarios únicos aunque tengan varios dispositivos abiertos.
                # Los documentos antiguos de HTTP heartbeat usan _id como userId.
                {
                    "$group": {
                        "_id": {"$ifNull": ["$userId", "$_id"]}
                    }
                },
                {"$count": "activeUsers"},
            ]
        )
    )
    cantidad = int(resultado[0]["activeUsers"]) if resultado else 0
    return {
        "activeUsers": cantidad,
        "measuredAt": ahora.isoformat(),
        "activeWindowSeconds": VENTANA_ACTIVO_SEGUNDOS,
    }
