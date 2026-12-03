import unittest

from backend.logica.recomendaciones_datos import _filtro_stock_disponible


class RecomendacionesColdStartTest(unittest.TestCase):
    def test_legacy_products_without_stock_are_valid_candidates(self):
        stock_filter = _filtro_stock_disponible()

        self.assertEqual(
            stock_filter,
            {"$or": [{"stock": {"$gt": 0}}, {"stock": {"$exists": False}}]},
        )

    def test_explicit_zero_stock_is_not_a_candidate(self):
        stock_filter = _filtro_stock_disponible()
        alternatives = stock_filter["$or"]

        self.assertEqual(alternatives[0], {"stock": {"$gt": 0}})
        self.assertEqual(alternatives[1], {"stock": {"$exists": False}})


if __name__ == "__main__":
    unittest.main()
