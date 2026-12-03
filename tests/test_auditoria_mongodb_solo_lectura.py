import unittest

from scripts.auditoria_mongodb_solo_lectura import (
    construir_uri,
    validar_operacion,
)


class AuditoriaMongoDBSoloLecturaTest(unittest.TestCase):
    def test_solo_permite_operaciones_de_metadatos(self):
        self.assertEqual(validar_operacion("overview"), "overview")
        self.assertEqual(validar_operacion("collections"), "collections")

    def test_rechaza_operaciones_que_podrian_exponer_documentos(self):
        for operation in ("sample", "documents", "dump", ""):
            with self.subTest(operation=operation):
                with self.assertRaises(ValueError):
                    validar_operacion(operation)

    def test_uri_codifica_credenciales_y_base_de_datos(self):
        uri = construir_uri(
            "cluster.example.mongodb.net",
            "user+name",
            "p@ss/word",
            "elegan-prod",
        )
        self.assertIn("user%2Bname", uri)
        self.assertIn("p%40ss%2Fword", uri)
        self.assertIn("/elegan-prod?", uri)

    def test_rechaza_hostnames_ambiguos(self):
        invalid_hosts = (
            "",
            "mongodb+srv://cluster.example.net",
            "cluster.example.net/db",
            "user@cluster.example.net",
        )
        for host in invalid_hosts:
            with self.subTest(host=host):
                with self.assertRaises(ValueError):
                    construir_uri(host, "user", "password", "elegan-prod")


if __name__ == "__main__":
    unittest.main()
