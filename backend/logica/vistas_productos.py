import hashlib
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from pymongo import DESCENDING
from pymongo.errors import DuplicateKeyError


def inicializar_indices_vistas_productos(db: Any) -> None:
    collection = db["product_views"]
    collection.create_index(
        [("productId", 1), ("createdAt", DESCENDING)],
        name="idx_product_views_product_created",
    )
    collection.create_index(
        [("userId", 1), ("createdAt", DESCENDING)],
        name="idx_product_views_user_created",
    )
    collection.create_index(
        [("visitorId", 1), ("createdAt", DESCENDING)],
        name="idx_product_views_visitor_created",
    )
    collection.create_index(
        [("eventId", 1)], unique=True, sparse=True,
        name="uq_product_views_event_id",
    )
    collection.create_index(
        [("dedupeKey", 1)], unique=True,
        name="uq_product_views_dedupe_key",
    )
    collection.create_index(
        [("createdAt", 1)],
        expireAfterSeconds=60 * 24 * 60 * 60,
        name="ttl_product_views_60d",
    )


def registrar_vista_producto(
    db: Any,
    product_id: str,
    event_id: str,
    user: dict | None = None,
    visitor_id: str | None = None,
    source: str = "detail",
) -> dict:
    product_id = str(product_id or "").strip()
    event_id = str(event_id or "").strip()
    visitor_id = str(visitor_id or "").strip()
    source = str(source or "detail").strip().lower()

    if not product_id or not event_id or len(event_id) > 128:
        raise HTTPException(status_code=422, detail="INVALID_PRODUCT_VIEW")
    if source not in {"home", "catalog", "detail"}:
        raise HTTPException(status_code=422, detail="INVALID_PRODUCT_VIEW_SOURCE")
    if user is None and (not visitor_id or len(visitor_id) > 128):
        raise HTTPException(status_code=422, detail="VISITOR_ID_REQUIRED")

    product = db["products"].find_one(
        {"_id": product_id, "isActive": True},
        {"_id": 1},
    )
    if product is None:
        raise HTTPException(status_code=404, detail="PRODUCT_NOT_FOUND")

    now = datetime.now(timezone.utc)
    identity = f"user:{user['_id']}" if user is not None else f"visitor:{visitor_id}"
    bucket = int(now.timestamp() // (6 * 60 * 60))
    dedupe_key = hashlib.sha256(
        f"{identity}:{product_id}:{bucket}".encode("utf-8")
    ).hexdigest()
    document = {
        "productId": product_id,
        "eventId": event_id,
        "dedupeKey": dedupe_key,
        "createdAt": now,
        "source": source,
    }
    if user is not None:
        document["userId"] = str(user["_id"])
    else:
        document["visitorId"] = visitor_id

    try:
        db["product_views"].insert_one(document)
        duplicate = False
    except DuplicateKeyError:
        existing = db["product_views"].find_one(
            {"$or": [{"eventId": event_id}, {"dedupeKey": dedupe_key}]},
            {"productId": 1},
        )
        if existing is None or str(existing.get("productId")) != product_id:
            raise HTTPException(status_code=409, detail="PRODUCT_VIEW_EVENT_CONFLICT")
        duplicate = True
    return {"success": True, "duplicate": duplicate}
