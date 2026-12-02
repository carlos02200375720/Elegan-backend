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


if __name__ == "__main__":
    unittest.main()
