import unittest

from backend.configuracion import Settings


class ConfiguracionCriticaTest(unittest.TestCase):
    def configuracion_valida(self, **overrides):
        values = {
            "mongodb_uri": "mongodb+srv://example.invalid/elegan",
            "mongodb_database": "elegan",
            "gcs_bucket_name": "elegan-public",
            "gcs_private_bucket_name": "elegan-private",
            "jwt_secret": "x" * 48,
        }
        values.update(overrides)
        return Settings(_env_file=None, **values)

    def test_acepta_configuracion_critica_completa(self):
        self.configuracion_valida().validar_configuracion_critica()

    def test_falla_si_falta_cualquier_dependencia_critica(self):
        for field in (
            "mongodb_uri",
            "mongodb_database",
            "gcs_bucket_name",
            "gcs_private_bucket_name",
        ):
            with self.subTest(field=field):
                settings = self.configuracion_valida(**{field: ""})
                with self.assertRaisesRegex(RuntimeError, field.upper()):
                    settings.validar_configuracion_critica()

    def test_falla_si_jwt_secret_es_demasiado_corto(self):
        settings = self.configuracion_valida(jwt_secret="short")
        with self.assertRaisesRegex(RuntimeError, "JWT_SECRET"):
            settings.validar_configuracion_critica()


if __name__ == "__main__":
    unittest.main()
