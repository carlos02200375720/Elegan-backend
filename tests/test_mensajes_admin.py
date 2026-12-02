import unittest
from datetime import datetime, timezone

from unittest.mock import patch

from backend.logica.mensajes import listar_mensajes, listar_mensajes_admin


class ColeccionMensajesFalsa:
    def __init__(self, filas):
        self.filas = filas
        self.pipeline = None

    def aggregate(self, pipeline, allowDiskUse=False):
        self.pipeline = pipeline
        return iter(self.filas)


class BaseDatosFalsa:
    def __init__(self, filas):
        self.coleccion = ColeccionMensajesFalsa(filas)

    def __getitem__(self, nombre):
        if nombre != "supportMessages":
            raise AssertionError(f"Colección inesperada: {nombre}")
        return self.coleccion


class BandejaMensajesAdminTest(unittest.TestCase):
    def test_bandeja_general_devuelve_resumenes_sin_reformatearlos(self):
        fecha = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
        db = BaseDatosFalsa([{
            "userId": "cliente-123",
            "lastAt": fecha,
            "lastMessage": {
                "_id": "mensaje-456",
                "userId": "cliente-123",
                "sender": "user",
                "senderName": "Cliente",
                "text": "Necesito información",
                "createdAt": fecha,
            },
        }])

        resultado = listar_mensajes_admin(db)

        self.assertEqual(len(resultado["items"]), 1)
        conversacion = resultado["items"][0]
        self.assertEqual(conversacion["userId"], "cliente-123")
        self.assertEqual(conversacion["lastMessage"], "Necesito información")
        self.assertEqual(conversacion["messages"][0]["id"], "mensaje-456")
        self.assertNotIn("_id", conversacion["messages"][0])
        self.assertFalse(resultado["hasMore"])

    def test_bandeja_general_vacia_devuelve_lista_vacia(self):
        resultado = listar_mensajes_admin(BaseDatosFalsa([]))
        self.assertEqual(resultado["items"], [])
        self.assertFalse(resultado["hasMore"])
        self.assertIsNone(resultado["nextCursor"])

    @patch("backend.logica.mensajes.obtener_pagina")
    def test_al_abrir_conversacion_admin_formatea_mensajes(self, obtener_pagina):
        fecha = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
        obtener_pagina.return_value = {
            "documents": [{
                "_id": "mensaje-789",
                "userId": "cliente-123",
                "sender": "support",
                "text": "Ya te ayudamos",
                "createdAt": fecha,
            }],
            "hasMore": False,
            "nextCursor": None,
        }

        resultado = listar_mensajes_admin(BaseDatosFalsa([]), "cliente-123")

        self.assertEqual(resultado["items"][0]["id"], "mensaje-789")
        self.assertNotIn("_id", resultado["items"][0])

    @patch("backend.logica.mensajes.obtener_pagina")
    def test_historial_del_cliente_sigue_formateando_mensajes(self, obtener_pagina):
        fecha = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
        obtener_pagina.return_value = {
            "documents": [{
                "_id": "mensaje-cliente",
                "userId": "cliente-123",
                "sender": "user",
                "text": "Hola",
                "createdAt": fecha,
            }],
            "hasMore": False,
            "nextCursor": None,
        }

        resultado = listar_mensajes(BaseDatosFalsa([]), {"_id": "cliente-123"})

        self.assertEqual(resultado["items"][0]["id"], "mensaje-cliente")
        self.assertNotIn("_id", resultado["items"][0])


if __name__ == "__main__":
    unittest.main()
