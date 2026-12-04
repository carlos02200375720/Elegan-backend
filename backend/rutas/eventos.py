import asyncio
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.logica.autenticacion import verificar_token, validar_acceso_admin
from backend.logica.presencia import (
    cerrar_presencia_conexion,
    registrar_presencia_conexion,
)
from backend.rutas.eventos_hub import (
    COLECCIONES_EVENTOS,
    COLECCIONES_PUBLICAS_MOVIL,
    _RealtimeHub,
    _hub,
    iniciar_observador_eventos,
    detener_observador_eventos,
)

logger = logging.getLogger("elegan.realtime")
router_eventos = APIRouter()

async def _servir_eventos(websocket: WebSocket, cliente: str):
    await websocket.accept()
    user_id = ""
    connection_id = ""
    db = None
    try:
        # Evita mantener sockets abiertos indefinidamente sin completar autenticación.
        credenciales = await asyncio.wait_for(websocket.receive_json(), timeout=10)
        token = (
            str(credenciales.get("token") or "").strip()
            if isinstance(credenciales, dict)
            else ""
        )
        if not token and cliente == "admin":
            await websocket.close(code=4401, reason="AUTH_REQUIRED")
            return

        db = getattr(websocket.app.state, "mongodb", None)
        if db is None:
            await websocket.close(code=1013, reason="DATABASE_NOT_CONFIGURED")
            return

        user_id = ""
        if token:
            try:
                usuario = verificar_token(token, db, cliente)
                if cliente == "admin":
                    validar_acceso_admin(usuario)
                user_id = str(usuario.get("_id") or "")
            except Exception:
                await websocket.close(code=4401, reason="INVALID_SESSION")
                return

        connection_id = _hub.register(websocket, cliente, user_id)
        # Confirma que la sesión fue validada; el cliente usa esta señal para
        # resincronizar datos y recuperar eventos perdidos durante desconexiones.
        await websocket.send_json({"type": "connected"})
        # El Change Stream compartido envía eventos a esta conexión. El canal
        # también recibe el estado de primer plano de Android para presencia.
        while True:
            mensaje = await websocket.receive_text()
            if cliente != "movil" or not user_id:
                continue
            try:
                payload = json.loads(mensaje)
            except (TypeError, ValueError):
                continue
            if not isinstance(payload, dict) or payload.get("type") != "presence":
                continue
            state = str(payload.get("state") or "")
            if state in {"foreground", "background"}:
                await asyncio.to_thread(
                    registrar_presencia_conexion,
                    db,
                    usuario,
                    connection_id,
                    state,
                )
    except asyncio.TimeoutError:
        try:
            await websocket.close(code=4408, reason="AUTH_TIMEOUT")
        except Exception:
            pass
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("Se cerró un socket del canal general (%s).", cliente)
        try:
            await websocket.close(code=1011, reason="EVENT_STREAM_ERROR")
        except Exception:
            pass
    finally:
        _hub.unregister(websocket)
        if db is not None and user_id and connection_id:
            try:
                await asyncio.to_thread(
                    cerrar_presencia_conexion, db, user_id, connection_id
                )
            except Exception:
                logger.exception("No se pudo cerrar la presencia de la conexión móvil.")


@router_eventos.websocket("/api/admin/events/ws")
async def eventos_administracion(websocket: WebSocket):
    await _servir_eventos(websocket, "admin")


@router_eventos.websocket("/api/movil/events/ws")
async def eventos_movil(websocket: WebSocket):
    await _servir_eventos(websocket, "movil")
