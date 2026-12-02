from pydantic import BaseModel, ConfigDict, Field


class MensajeCrear(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = ""
    mediaUrl: str | None = None
    mediaType: str | None = None
    clientMessageId: str | None = Field(default=None, min_length=8, max_length=80)


class RespuestaAdminCrear(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = ""
    mediaUrl: str | None = None
    mediaType: str | None = None
    clientMessageId: str | None = Field(default=None, min_length=8, max_length=80)
