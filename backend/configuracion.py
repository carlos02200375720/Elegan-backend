from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    sentry_dsn: str = "https://473f778d2802645a4ee73fdffcca422d@o4512465456070656.ingest.us.sentry.io/4512467013009408"
    cors_origins: str = ""
    mongodb_uri: str = ""
    mongodb_database: str = ""
    gcs_bucket_name: str = ""
    gcs_private_bucket_name: str = ""
    jwt_secret: str = ""
    google_web_client_id: str = ""
    super_admin_email: str = ""
    super_admin_password: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from_email: str = ""
    smtp_from_name: str = "Elegan"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def validar_configuracion_critica(self) -> None:
        """Falla al iniciar si faltan dependencias o secretos necesarios para operar."""
        missing = [
            name
            for name, value in (
                ("MONGODB_URI", self.mongodb_uri),
                ("MONGODB_DATABASE", self.mongodb_database),
                ("GCS_BUCKET_NAME", self.gcs_bucket_name),
                ("GCS_PRIVATE_BUCKET_NAME", self.gcs_private_bucket_name),
            )
            if not value or not value.strip()
        ]
        if missing:
            raise RuntimeError(
                "Configuración crítica ausente: " + ", ".join(missing) + "."
            )
        if len(self.jwt_secret) < 32:
            raise RuntimeError(
                "JWT_SECRET debe tener al menos 32 caracteres para iniciar el servicio."
            )


settings = Settings()
