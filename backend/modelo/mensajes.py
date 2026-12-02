from pydantic import BaseModel, ConfigDict


class MensajeCrear(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = ""
    mediaUrl: str | None = None
    mediaType: str | None = None


class RespuestaAdminCrear(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = ""
    mediaUrl: str | None = None
    mediaType: str | None = None
