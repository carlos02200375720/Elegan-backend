from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


TipoEventoAprendizaje = Literal[
    "product_impression",
    "product_view",
    "search",
    "category_view",
    "like",
    "save",
    "share",
    "add_to_cart",
    "remove_from_cart",
    "recommendation_impression",
    "recommendation_click",
]


class EventoAprendizaje(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    event_id: str = Field(alias="eventId", min_length=16, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    event_type: TipoEventoAprendizaje = Field(alias="eventType")
    product_id: str | None = Field(default=None, alias="productId", max_length=128)
    category_id: str | None = Field(default=None, alias="categoryId", max_length=128)
    session_id: str | None = Field(default=None, alias="sessionId", max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    recommendation_request_id: str | None = Field(
        default=None, alias="recommendationRequestId", max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )
    impression_id: str | None = Field(
        default=None, alias="impressionId", max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )
    placement: Literal["home", "catalog", "detail", "recommendations", "search"] | None = None
    source: Literal["direct", "recommendation", "category", "search", "share"] | None = None
    position: int | None = Field(default=None, ge=0, le=1000)
    result_count: int | None = Field(default=None, alias="resultCount", ge=0, le=500)
    query_length: int | None = Field(default=None, alias="queryLength", ge=0, le=200)
    model_version: str | None = Field(default=None, alias="modelVersion", max_length=80, pattern=r"^[A-Za-z0-9._-]+$")

    occurred_at: datetime | None = Field(default=None, alias="occurredAt")


class DiagnosticoColaAndroid(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    pending_count: int = Field(alias="pendingCount", ge=0, le=100000)
    oldest_pending_age_seconds: int = Field(alias="oldestPendingAgeSeconds", ge=0, le=2592000)
    worker_attempt: int = Field(alias="workerAttempt", ge=0, le=20)
    batch_size: int = Field(alias="batchSize", ge=0, le=50)


class LoteEventosAprendizaje(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    visitor_id: str | None = Field(default=None, alias="visitorId", min_length=8, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    events: list[EventoAprendizaje] = Field(min_length=1, max_length=50)
    queue_diagnostics: DiagnosticoColaAndroid | None = Field(default=None, alias="queueDiagnostics")


class DiagnosticoColaAndroid(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    pending_count: int = Field(alias="pendingCount", ge=0, le=100000)
    oldest_pending_age_seconds: int = Field(alias="oldestPendingAgeSeconds", ge=0, le=2592000)
    worker_attempt: int = Field(alias="workerAttempt", ge=0, le=20)
    batch_size: int = Field(alias="batchSize", ge=0, le=50)
