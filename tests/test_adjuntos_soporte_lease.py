import unittest
from unittest.mock import patch

from backend.logica import adjuntos_soporte


class ColeccionAdjuntosFalsa:
    def __init__(self, documento):
        self.documento = documento
        self.filtro_reclamacion = None
        self.actualizaciones = []

    def find_one_and_update(self, filtro, actualizacion, **kwargs):
        self.filtro_reclamacion = filtro
        return self.documento

    def update_one(self, filtro, actualizacion):
        self.actualizaciones.append((filtro, actualizacion))


class ColeccionMensajesFalsa:
    def find_one(self, filtro, proyeccion=None):
        return None


class BaseDatosFalsa:
    def __init__(self, adjuntos):
        self.adjuntos = adjuntos
        self.mensajes = ColeccionMensajesFalsa()

    def __getitem__(self, nombre):
        if nombre == adjuntos_soporte.COLECCION:
            return self.adjuntos
        if nombre == "supportMessages":
            return self.mensajes
        raise AssertionError(f"Colección inesperada: {nombre}")


class BlobFalso:
    def delete(self):
        return None


class BucketFalso:
    def blob(self, nombre):
        return BlobFalso()


class ClienteStorageFalso:
    def bucket(self, nombre):
        return BucketFalso()


class RecuperacionLeaseAdjuntosTest(unittest.TestCase):
    def test_reclama_adjuntos_deleting_con_lease_vencido(self):
        documento = {
            "_id": "support/cliente/archivo.jpg",
            "objectName": "support/cliente/archivo.jpg",
            "status": "deleting",
            "leaseOwner": "worker-interrumpido",
        }
        adjuntos = ColeccionAdjuntosFalsa(documento)
        db = BaseDatosFalsa(adjuntos)

        with (
            patch.object(adjuntos_soporte.settings, "gcs_private_bucket_name", "bucket-privado"),
            patch.object(adjuntos_soporte.storage, "Client", return_value=ClienteStorageFalso()),
        ):
            resultado = adjuntos_soporte.procesar_limpieza_adjuntos_soporte(
                db, limite=1, habilitada=True
            )

        self.assertEqual(resultado["claimed"], 1)
        self.assertEqual(resultado["deleted"], 1)
        self.assertIsNotNone(adjuntos.filtro_reclamacion)
        alternativas = adjuntos.filtro_reclamacion["$or"]
        recuperacion = next(item for item in alternativas if item.get("status") == "deleting")
        condiciones_lease = recuperacion["$or"]
        self.assertTrue(any(item.get("leaseUntil") == {"$exists": False} for item in condiciones_lease))
        self.assertTrue(any(item.get("leaseUntil") is None for item in condiciones_lease))
        self.assertTrue(any(
            isinstance(item.get("leaseUntil"), dict)
            and item["leaseUntil"].get("$lte") is not None
            for item in condiciones_lease
        ))


if __name__ == "__main__":
    unittest.main()
