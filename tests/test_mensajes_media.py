import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

from backend.rutas.mensajes import _respuesta_adjunto_soporte_privado


class BlobFalso:
    size = 100
    content_type = "video/mp4"

    def open(self, mode, chunk_size=0):
        return io.BytesIO(b"x" * self.size)


class RangoAdjuntoSoporteTest(unittest.TestCase):
    def _respuesta(self, range_header):
        blob = BlobFalso()
        request = SimpleNamespace(headers={"range": range_header})
        with patch(
            "backend.rutas.mensajes.obtener_adjunto_soporte_privado",
            return_value=blob,
        ):
            return _respuesta_adjunto_soporte_privado(
                "support/cliente/archivo.mp4",
                request,
                {"_id": "cliente"},
                object(),
            )

    def test_acepta_rango_de_bytes_normal(self):
        respuesta = self._respuesta("bytes=0-9")
        self.assertEqual(respuesta.status_code, 206)
        self.assertEqual(respuesta.headers["content-range"], "bytes 0-9/100")
        self.assertEqual(respuesta.headers["content-length"], "10")

    def test_acepta_rango_de_sufijo(self):
        respuesta = self._respuesta("bytes=-10")
        self.assertEqual(respuesta.status_code, 206)
        self.assertEqual(respuesta.headers["content-range"], "bytes 90-99/100")

    def test_rechaza_rango_mal_formado(self):
        with self.assertRaises(HTTPException) as error:
            self._respuesta("bytes=abc")
        self.assertEqual(error.exception.status_code, 416)



class ColeccionMensajesFalsa:
    def __init__(self, encontrado=True):
        self.encontrado = encontrado
        self.consulta = None

    def find_one(self, consulta, projection=None):
        self.consulta = consulta
        return {"_id": "mensaje-1"} if self.encontrado else None


class BucketPrivadoFalso:
    def __init__(self, blob):
        self._blob = blob

    def blob(self, object_name):
        self.object_name = object_name
        return self._blob


class ClienteStorageFalso:
    def __init__(self, bucket):
        self._bucket = bucket

    def bucket(self, bucket_name):
        return self._bucket


class AccesoAdjuntoSoporteTest(unittest.TestCase):
    def setUp(self):
        from backend.logica import media
        self.media = media

    def test_cliente_puede_abrir_adjunto_admin_de_su_conversacion(self):
        blob = SimpleNamespace(size=25, content_type="image/png", reload=lambda: None)
        bucket = BucketPrivadoFalso(blob)
        mensajes = ColeccionMensajesFalsa(encontrado=True)
        usuario = {"_id": "cliente-123", "role": "customer"}

        with (
            patch.object(self.media, "coleccion_mensajes", return_value=mensajes),
            patch.object(self.media.settings, "gcs_private_bucket_name", "bucket-privado"),
            patch.object(self.media.storage, "Client", return_value=ClienteStorageFalso(bucket)),
        ):
            resultado = self.media.obtener_adjunto_soporte_privado(
                object(), usuario, "support/admin/archivo.png"
            )

        self.assertIs(resultado, blob)
        self.assertEqual(mensajes.consulta["userId"], "cliente-123")
        self.assertEqual(
            mensajes.consulta["mediaUrl"],
            "/api/movil/messages/media/support/admin/archivo.png",
        )

    def test_cliente_no_puede_abrir_adjunto_de_otra_conversacion(self):
        from backend.logica import media
        mensajes = ColeccionMensajesFalsa(encontrado=False)
        usuario = {"_id": "cliente-123", "role": "customer"}

        with (
            patch.object(media, "coleccion_mensajes", return_value=mensajes),
            patch.object(media.settings, "gcs_private_bucket_name", "bucket-privado"),
        ):
            with self.assertRaises(HTTPException) as error:
                media.obtener_adjunto_soporte_privado(
                    object(), usuario, "support/admin/archivo.png"
                )

        self.assertEqual(error.exception.status_code, 404)
        self.assertEqual(mensajes.consulta["userId"], "cliente-123")

    def test_cliente_no_puede_abrir_adjuntos_de_otro_cliente(self):
        from backend.logica import media
        usuario = {"_id": "cliente-123", "role": "customer"}

        with self.assertRaises(HTTPException) as error:
            media.obtener_adjunto_soporte_privado(
                object(), usuario, "support/cliente-999/archivo.png"
            )

        self.assertEqual(error.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
