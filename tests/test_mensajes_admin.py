import unittest
from datetime import datetime, timezone

from backend.logica.mensajes import listar_mensajes_admin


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


if __name__ == "__main__":
    unittest.main()
