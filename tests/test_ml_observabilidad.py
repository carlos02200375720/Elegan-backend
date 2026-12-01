import unittest

from backend.logica.ml_observabilidad import registrar_inferencia_recomendacion


class FakeCollection:
    def __init__(self):
        self.calls = []

    def update_one(self, query, update, upsert=False):
        self.calls.append((query, update, upsert))


class FakeDatabase:
    def __init__(self):
        self.collections = {}

    def __getitem__(self, name):
        return self.collections.setdefault(name, FakeCollection())


class ObservabilidadMlTest(unittest.TestCase):
    def test_registra_inferencia_ml_con_versiones_y_latencia(self):
        db = FakeDatabase()
        registrar_inferencia_recomendacion(
            db,
            placement="home",
            endpoint="recommendations",
            duracion_ms=83.5,
            resultado={
                "rankingAlgorithm": "conversion_ml",
                "interestModelVersion": "interest-v1",
                "conversionModelVersion": "conversion-v2",
            },
        )
        query, update, upsert = db["ml_inference_metrics"].calls[0]
        self.assertEqual(update["$inc"]["requests"], 1)
        self.assertEqual(update["$inc"]["mlRequests"], 1)
        self.assertEqual(update["$inc"]["conversionModelRequests"], 1)
        self.assertEqual(update["$max"]["latencyMsMax"], 83.5)
        self.assertEqual(update["$inc"]["latencyBuckets.50to99"], 1)
        self.assertTrue(upsert)
        usage = db["ml_inference_model_usage"].calls[0][1]
        self.assertEqual(usage["$inc"]["interestRequests"], 1)
        self.assertEqual(usage["$inc"]["conversionRequests"], 1)

    def test_registra_fallback_y_error_sin_guardar_identidad(self):
        db = FakeDatabase()
        registrar_inferencia_recomendacion(
            db,
            placement="catalog",
            endpoint="recommendations",
            duracion_ms=1200,
            resultado={"rankingAlgorithm": "hybrid_fallback"},
        )
        registrar_inferencia_recomendacion(
            db,
            placement="home",
            endpoint="recommendations",
            duracion_ms=12,
            error_tipo="TimeoutError",
        )
        update = db["ml_inference_metrics"].calls[0][1]
        self.assertEqual(update["$inc"]["fallbackRequests"], 1)
        error_update = db["ml_inference_metrics"].calls[1][1]
        self.assertEqual(error_update["$inc"]["errors"], 1)
        self.assertEqual(error_update["$inc"]["errorsByType.TimeoutError"], 1)
        self.assertNotIn("userId", str(update))


if __name__ == "__main__":
    unittest.main()
