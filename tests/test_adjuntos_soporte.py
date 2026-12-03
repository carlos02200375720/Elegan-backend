import unittest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from backend.logica import adjuntos_soporte


class ColeccionFalsa:
    def __init__(self, referencia=None):
        self.referencia = referencia
        self.consulta = None
        self.actualizacion = None
        self.insertado = None

    def insert_one(self, documento):
        self.insertado = documento

    def update_one(self, consulta, cambios):
        self.consulta = consulta
        self.actualizacion = cambios
        return SimpleNamespace(matched_count=1)

    def update_many(self, consulta, cambios):
        self.consulta = consulta
        self.actualizacion = cambios

    def find_one(self, consulta, projection=None):
        self.consulta = consulta
        return self.referencia

    def find_one_and_update(self, consulta, cambios, sort=None, return_document=None):
        self.consulta = consulta
        self.claim = cambios
        return {
            "_id": "support/admin/archivo.png",
            "objectName": "support/admin/archivo.png",
        }


class CursorFalso(list):
    def batch_size(self, cantidad):
        return self


class BaseDatosFalsa:
    def __init__(self, adjuntos=None, mensajes=None):
        self.colecciones = {
            "supportAttachments": adjuntos or ColeccionFalsa(),
            "supportMessages": mensajes or ColeccionFalsa(),
        }

    def __getitem__(self, nombre):
        return self.colecciones[nombre]


class CicloVidaAdjuntosSoporteTest(unittest.TestCase):
    def test_registra_adjunto_con_retencion_inicial(self):
        adjuntos = ColeccionFalsa()
        db = BaseDatosFalsa(adjuntos=adjuntos)

        adjuntos_soporte.registrar_adjunto_soporte(
            db, "support/cliente-1/archivo.png", "cliente-1", "image/png", 123
        )

        self.assertEqual(adjuntos.insertado["_id"], "support/cliente-1/archivo.png")
        self.assertEqual(adjuntos.insertado["status"], "active")
        self.assertEqual(adjuntos.insertado["ownerId"], "cliente-1")
        self.assertGreater(
            adjuntos.insertado["expiresAt"],
            datetime.now(timezone.utc) + timedelta(days=29),
        )

    def test_asocia_adjunto_a_conversacion_y_mensaje(self):
        adjuntos = ColeccionFalsa()
        db = BaseDatosFalsa(adjuntos=adjuntos)
        expiracion = datetime.now(timezone.utc) + timedelta(days=30)

        adjuntos_soporte.asociar_adjunto_a_mensaje(
            db,
            "/api/movil/messages/media/support/admin/respuesta.png",
            "cliente-1",
            "mensaje-9",
            expiracion,
        )

        self.assertEqual(adjuntos.consulta["_id"], "support/admin/respuesta.png")
        self.assertEqual(adjuntos.consulta["status"], "active")
        self.assertEqual(adjuntos.actualizacion["$set"]["conversationUserId"], "cliente-1")
        self.assertEqual(adjuntos.actualizacion["$set"]["messageId"], "mensaje-9")
        self.assertEqual(adjuntos.actualizacion["$set"]["expiresAt"], expiracion)

    def test_renueva_adjuntos_de_mensajes_de_la_conversacion(self):
        mensajes = ColeccionFalsa()
        mensajes.find = lambda consulta, projection=None: CursorFalso([
            {"mediaUrl": "/api/movil/messages/media/support/cliente-1/a.png"},
            {"mediaUrl": "/api/movil/messages/media/support/admin/b.png"},
        ])
        adjuntos = ColeccionFalsa()
        db = BaseDatosFalsa(adjuntos=adjuntos, mensajes=mensajes)
        expiracion = datetime.now(timezone.utc) + timedelta(days=30)

        adjuntos_soporte.renovar_adjuntos_conversacion(db, "cliente-1", expiracion)

        self.assertEqual(
            set(adjuntos.consulta["_id"]["$in"]),
            {"support/cliente-1/a.png", "support/admin/b.png"},
        )
        self.assertEqual(adjuntos.actualizacion["$max"]["expiresAt"], expiracion)

    def test_conserva_archivo_hasta_que_ttl_retire_mensaje_vencido(self):
        expiracion = datetime.now(timezone.utc) - timedelta(days=1)
        adjuntos = ColeccionFalsa()
        mensajes = ColeccionFalsa(referencia={"_id": "mensaje-vencido", "expiresAt": expiracion})
        db = BaseDatosFalsa(adjuntos=adjuntos, mensajes=mensajes)

        with patch.object(
            adjuntos_soporte.settings, "gcs_private_bucket_name", "bucket-privado"
        ):
            resultado = adjuntos_soporte.procesar_limpieza_adjuntos_soporte(
                db, limite=1, habilitada=True
            )

        fecha_reintento = adjuntos.actualizacion["$set"]["expiresAt"]
        self.assertEqual(resultado["retained"], 1)
        self.assertGreater(fecha_reintento, datetime.now(timezone.utc))
        self.assertLessEqual(fecha_reintento, datetime.now(timezone.utc) + timedelta(hours=1, seconds=2))

    def test_no_extiende_retencion_mas_alla_de_expiracion_del_mensaje(self):
        expiracion = datetime.now(timezone.utc) + timedelta(days=2)
        adjuntos = ColeccionFalsa()
        mensajes = ColeccionFalsa(referencia={"_id": "mensaje-1", "expiresAt": expiracion})
        db = BaseDatosFalsa(adjuntos=adjuntos, mensajes=mensajes)

        with patch.object(
            adjuntos_soporte.settings, "gcs_private_bucket_name", "bucket-privado"
        ):
            resultado = adjuntos_soporte.procesar_limpieza_adjuntos_soporte(
                db, limite=1, habilitada=True
            )

        self.assertEqual(resultado["retained"], 1)
        self.assertEqual(adjuntos.actualizacion["$set"]["expiresAt"], expiracion)
        self.assertEqual(mensajes.consulta, {"mediaUrl": "/api/movil/messages/media/support/admin/archivo.png"})


if __name__ == "__main__":
    unittest.main()
