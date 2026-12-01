from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt


class CarritoAgregar(BaseModel):
    model_config = ConfigDict(extra="ignore")

    productId: str
    quantity: StrictInt = 1
    selectedSize: str | None = None
    selectedColor: str | None = None
    selectedShippingId: str | None = None
    recommendationRequestId: str | None = Field(default=None, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    impressionId: str | None = Field(default=None, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    recommendationPlacement: Literal["home", "catalog", "detail"] | None = None
    recommendationPosition: StrictInt | None = Field(default=None, ge=0, le=1000)
    recommendationModelVersion: str | None = Field(default=None, max_length=80, pattern=r"^[A-Za-z0-9._-]+$")


class CarritoActualizar(BaseModel):
    model_config = ConfigDict(extra="ignore")

    quantity: StrictInt
