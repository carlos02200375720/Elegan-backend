import unittest
from datetime import datetime, timezone

from backend.logica.ml_dataset import FEATURES, _features
from backend.logica.ml_modelo import _evaluate, _train, _sigmoid


class ModeloRecomendadorTest(unittest.TestCase):
    def test_vector_tiene_dimensiones_estables_y_valores_finitos(self):
        vector = _features(
            {"_id": "p1", "category": "ropa", "price": 1000,
             "createdAt": datetime.now(timezone.utc), "isFeatured": True},
            {"p1": 3}, {"p1": 4}, {"ropa": 2}, 1000,
            datetime.now(timezone.utc),
        )
        self.assertEqual(len(vector), len(FEATURES))
        self.assertTrue(all(value == value for value in vector))

    def test_entrenamiento_separa_ejemplos_positivos_y_negativos(self):
        rows = []
        for index in range(40):
            rows.append({
                "features": [1.0, float(index >= 20), float(index >= 20),
                             0.0, 0.0, 0.0, 0.0],
                "label": 1 if index >= 20 else 0,
                "productId": f"p{index % 5}",
                "category": f"c{index % 2}",
            })
        weights = _train(rows, epochs=500)
        self.assertGreater(_sigmoid(sum(a*b for a, b in zip(
            weights, rows[-1]["features"]
        ))), _sigmoid(sum(a*b for a, b in zip(
            weights, rows[0]["features"]
        ))))
        metrics = _evaluate(weights, rows, catalog_count=10)
        self.assertEqual(metrics["samples"], 40)
        self.assertGreaterEqual(metrics["accuracy"], 0.5)
        self.assertEqual(metrics["productCoverage"], 0.5)
        self.assertEqual(metrics["categoryDiversity"], 0.4)


if __name__ == "__main__":
    unittest.main()
