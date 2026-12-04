import asyncio
import logging
import uuid

from fastapi import WebSocket

logger = logging.getLogger("elegan.realtime")

# Solo se emiten metadatos. Cada cliente vuelve a consultar su endpoint HTTP
# autorizado; el documento MongoDB completo nunca sale por el WebSocket.
COLECCIONES_EVENTOS = {
    "products", "store_categories", "announcements", "legal_documents",
    "orders", "cart", "supportMessages", "comments", "likes", "guardadas",
    "publication_shares", "coupons", "bank_accounts", "cash_on_delivery", "user_presence",
    "blocked_users", "comment_reports", "usuarios", "super-admins",
}
COLECCIONES_PUBLICAS_MOVIL = {
    "products", "store_categories", "announcements", "legal_documents",
    "coupons", "bank_accounts", "cash_on_delivery", "comments", "likes",
    "guardadas", "publication_shares",
}


class _RealtimeHub:
    """Fan-out por instancia: cada instancia Cloud Run observa MongoDB y notifica sus sockets locales.

    MongoDB entrega cada cambio a cada Change Stream activo. Así, las instancias
    no necesitan compartir memoria ni conexiones WebSocket, y una instancia puede
    notificar a sus propios clientes aunque el cambio se haya originado en otra.
    El coste es un Change Stream por instancia activa; no es un bus centralizado.
    """

    def __init__(self):
        self._db = None
        self._task = None
        self._clients: dict[WebSocket, tuple[str, str, str]] = {}
        self._admin_clients: set[WebSocket] = set()
        self._mobile_clients: set[WebSocket] = set()
        self._mobile_by_user: dict[str, set[WebSocket]] = {}

    async def start(self, db):
        self._db = db
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._watch_changes())

    async def stop(self):
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._db = None

    def register(self, websocket: WebSocket, cliente: str, user_id: str) -> str:
        connection_id = uuid.uuid4().hex
        self._clients[websocket] = (cliente, user_id, connection_id)
        if cliente == "admin":
            self._admin_clients.add(websocket)
        elif cliente == "movil":
            self._mobile_clients.add(websocket)
            if user_id:
                self._mobile_by_user.setdefault(user_id, set()).add(websocket)
        return connection_id

    def unregister(self, websocket: WebSocket):
        cliente_info = self._clients.pop(websocket, None)
        if cliente_info is None:
            return
        cliente, user_id, _connection_id = cliente_info
        if cliente == "admin":
            self._admin_clients.discard(websocket)
        elif cliente == "movil":
            self._mobile_clients.discard(websocket)
            if user_id:
                conexiones = self._mobile_by_user.get(user_id)
                if conexiones is not None:
                    conexiones.discard(websocket)
                    if not conexiones:
                        self._mobile_by_user.pop(user_id, None)

    def _destinatarios_eliminacion_privada(self) -> set[WebSocket]:
        """Fuerza resincronización móvil sin revelar qué registro privado se eliminó."""
        return set(self._mobile_clients)

    def _destinatarios_evento(
        self, collection: str, owner_id: str, document_id: str
    ) -> set[WebSocket]:
        # Los eventos públicos se envían a todos los móviles; los privados solo
        # recorren las conexiones del propietario. Los administradores reciben
        # todos los metadatos, como antes.
        destinatarios = set(self._admin_clients)
        if collection in COLECCIONES_PUBLICAS_MOVIL:
            destinatarios.update(self._mobile_clients)
        elif collection != "user_presence":
            target_user_id = owner_id or (
                document_id if collection == "usuarios" else ""
            )
            if target_user_id:
                destinatarios.update(self._mobile_by_user.get(target_user_id, set()))
        return destinatarios

    async def _enviar_en_lotes(self, sockets, payload: dict) -> None:
        conexiones = list(sockets)
        for offset in range(0, len(conexiones), 100):
            lote = conexiones[offset:offset + 100]
            resultados = await asyncio.gather(
                *(websocket.send_json(payload) for websocket in lote),
                return_exceptions=True,
            )
            for websocket, resultado in zip(lote, resultados):
                if isinstance(resultado, asyncio.CancelledError):
                    raise resultado
                if isinstance(resultado, BaseException):
                    self.unregister(websocket)

    async def _watch_changes(self):
        pipeline = [{
            "$match": {
                "ns.coll": {"$in": sorted(COLECCIONES_EVENTOS)},
                "operationType": {"$in": ["insert", "update", "replace", "delete"]},
            }
        }]
        while True:
            cursor = None
            try:
                cursor = await asyncio.to_thread(
                    lambda: self._db.watch(
                        pipeline,
                        full_document="updateLookup",
                        max_await_time_ms=1000,
                    )
                )
                # Si MongoDB interrumpió el Change Stream y este se reabrió,
                # los clientes deben consultar de nuevo su estado para recuperar
                # cualquier cambio que haya ocurrido durante la interrupción.
                await self._enviar_en_lotes(
                    list(self._clients), {"type": "resync_required"}
                )
                last_heartbeat = asyncio.get_running_loop().time()
                while True:
                    event = await asyncio.to_thread(cursor.try_next)
                    if event:
                        collection = str((event.get("ns") or {}).get("coll") or "")
                        document = event.get("fullDocument") or {}
                        owner_id = str(document.get("userId") or "")
                        document_id = str((event.get("documentKey") or {}).get("_id") or "")

                        payload = {
                            "type": "data_changed",
                            "collection": collection,
                            "operation": event.get("operationType"),
                            "documentId": document_id,
                        }
                        operation = event.get("operationType")
                        if (
                            operation == "delete"
                            and collection not in COLECCIONES_PUBLICAS_MOVIL
                            and collection != "user_presence"
                        ):
                            # En una eliminación MongoDB no incluye fullDocument.
                            # Sin preimágenes habilitadas no se puede resolver con
                            # seguridad el propietario; solo Admin recibe metadatos
                            # y los móviles reciben una señal genérica de resincronización.
                            await self._enviar_en_lotes(
                                set(self._admin_clients), payload
                            )
                            await self._enviar_en_lotes(
                                self._destinatarios_eliminacion_privada(),
                                {"type": "resync_required"},
                            )
                        else:
                            destinatarios = self._destinatarios_evento(
                                collection, owner_id, document_id
                            )
                            await self._enviar_en_lotes(destinatarios, payload)

                    now = asyncio.get_running_loop().time()
                    if now - last_heartbeat >= 20:
                        await self._enviar_en_lotes(
                            list(self._clients), {"type": "heartbeat"}
                        )
                        last_heartbeat = now
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("El Change Stream general se interrumpió; se reintentará.")
                await asyncio.sleep(3)
            finally:
                if cursor is not None:
                    try:
                        await asyncio.to_thread(cursor.close)
                    except Exception:
                        pass


_hub = _RealtimeHub()


async def iniciar_observador_eventos(db):
    await _hub.start(db)


async def detener_observador_eventos():
    await _hub.stop()

