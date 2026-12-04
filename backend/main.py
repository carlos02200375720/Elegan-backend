import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.configuracion import settings
from backend.aplicacion.vida import lifespan
from backend.aplicacion.rutas import incluir_rutas
from backend.aplicacion.tareas_fondo import _cancelar_tarea
from backend.aplicacion.observabilidad import inicializar_observabilidad

logger = logging.getLogger("elegan")
inicializar_observabilidad()

app = FastAPI(
    title="Elegan API",
    version="1.6.0",
    description="Backend central de Elegan.",
    lifespan=lifespan,
)

if settings.cors_origins_list:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
    )

incluir_rutas(app)


@app.get("/", tags=["Sistema"])
def root():
    return {"service": "elegan-backend", "status": "running"}


@app.get("/health", tags=["Sistema"])
def health():
    return {"status": "ok"}
