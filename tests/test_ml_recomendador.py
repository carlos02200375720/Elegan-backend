import unittest
from datetime import datetime, timezone

from backend.logica.ml_dataset import (
    ATTRIBUTION_WINDOW_DAYS, FEATURES, POSITIVE_EVENTS, _es_impresion_madura, _features,\n    _producto_compra_historico,
)
from backend.logica.ml_modelo import _evaluate, _train, _sigmoid
from backend.logica.recomendaciones_puntuacion import diversificar_ranking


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

    def test_objetivo_de_interes_no_confunde_carrito_con_interes(self):
        self.assertNotIn("add_to_cart", POSITIVE_EVENTS)

    def test_compra_usa_categoria_y_precio_del_snapshot_del_pedido(self):
        producto_actual = {
            "_id": "p1",
            "category": "categoria_actual",
            "price": 2500,
        }
        item_pedido = {
            "productId": "p1",
            "categorySnapshot": "categoria_historica",
            "priceDOP": 1200,
        }

        historico = _producto_compra_historico(producto_actual, item_pedido)

        self.assertEqual(historico["category"], "categoria_historica")
        self.assertEqual(historico["price"], 1200)
        self.assertEqual(producto_actual["category"], "categoria_actual")
        self.assertEqual(producto_actual["price"], 2500)

    def test_impresion_solo_es_negativa_despues_de_ventana_completa(self):
        now = datetime.now(timezone.utc)
        from datetime import timedelta
        self.assertTrue(_es_impresion_madura(
            now - timedelta(days=ATTRIBUTION_WINDOW_DAYS + 1), now
        ))
        self.assertFalse(_es_impresion_madura(
            now - timedelta(days=ATTRIBUTION_WINDOW_DAYS - 1), now
        ))

    def test_ranking_diversifica_sin_perder_el_orden_relativo(self):
        products = [
            {"_id": "a1", "category": "A"},
            {"_id": "a2", "category": "A"},
            {"_id": "a3", "category": "A"},
            {"_id": "a4", "category": "A"},
            {"_id": "b1", "category": "B"},
        ]
        selected = diversificar_ranking(products, limite=4, max_por_categoria=3)
        self.assertEqual([item["_id"] for item in selected], ["a1", "a2", "a3", "b1"])

    def test_entrenamiento_separa_ejemplos_positivos_y_negativos(self):
        rows = []
        for index in range(40):
            rows.append({
                "features": [1.0, float(index >= 20), float(index >= 20),
                             0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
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
        self.assertIn("baselineLogLoss", metrics)
        self.assertIn("logLossImprovementVsPrevalence", metrics)
        self.assertIn("brierScore", metrics)
        self.assertIn("baselineBrierScore", metrics)


if __name__ == "__main__":
    unittest.main()
