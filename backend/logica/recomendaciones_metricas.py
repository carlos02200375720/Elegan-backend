from datetime import datetime, timedelta, timezone
from typing import Any

from pymongo.errors import DuplicateKeyError

from backend.logica.recomendaciones_datos import _conteos, _ventas_recientes


def actualizar_metricas_recomendaciones(db: Any) -> bool:
    """Actualiza estadísticas globales una vez por ventana, compartidas entre instancias."""
    now = datetime.now(timezone.utc)
    lock_until = now + timedelta(minutes=5)
    try:
        lock = db["recommendation_metric_locks"].update_one(
            {
                "_id": "global",
                "$or": [
                    {"leaseUntil": {"$lte": now}},
                    {"leaseUntil": {"$exists": False}},
                ],
            },
            {"$set": {"leaseUntil": lock_until}},
            upsert=True,
        )
    except DuplicateKeyError:
        return False
    if not lock.modified_count and lock.upserted_id is None:
        return False

    try:
        sales = _ventas_recientes(db, now - timedelta(days=90))
        candidate_ids = set(sales)
        candidate_ids.update(
            str(item["_id"])
            for item in db["products"].find(
                {"isActive": True, "stock": {"$gt": 0}},
                {"_id": 1},
            ).sort("updatedAt", -1).limit(350)
        )
        ids = list(candidate_ids)
        metrics = {
            "_id": "global",
            "computedAt": now,
            "sales": sales,
            "likes": _conteos(db, "likes", ids, now - timedelta(days=45)),
            "saves": _conteos(db, "guardadas", ids, now - timedelta(days=45)),
            "shares": _conteos(db, "publication_shares", ids, now - timedelta(days=45)),
            "views": _conteos(db, "product_views", ids, now - timedelta(days=45)),
        }
        db["recommendation_metrics"].replace_one(
            {"_id": "global"}, metrics, upsert=True
        )
        return True
    finally:
        db["recommendation_metric_locks"].update_one(
            {"_id": "global"}, {"$set": {"leaseUntil": now}}
        )
