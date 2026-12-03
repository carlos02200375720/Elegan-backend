import unittest

from backend.logica.recomendaciones_datos import (
    _candidatos_por_categoria,
    _candidatos_recientes,
    _filtro_stock_disponible,
)


class _Cursor:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, *_args, **_kwargs):
        return self

    def limit(self, _limit):
        return self.rows


class _Products:
    def __init__(self):
        self.query = None
        self.projection = None

    def find(self, query, projection):
        self.query = query
        self.projection = projection
        # A published product with stock=0 must remain in the same eligible
        # catalog universe as the public listing endpoint.
        return _Cursor([{"_id": "product-out-of-stock"}])


class _Database:
    def __init__(self):
        self.products = _Products()

    def __getitem__(self, name):
        if name == "products":
            return self.products
        raise KeyError(name)


class RecomendacionesColdStartTest(unittest.TestCase):
    def test_recent_candidates_query_published_products_and_projects_id(self):
        db = _Database()

        result = _candidatos_recientes(db, 350)

        self.assertEqual(result, ["product-out-of-stock"])
        self.assertEqual(
            db.products.query,
            {"isActive": True, **_filtro_stock_disponible()},
        )
        self.assertEqual(db.products.projection, {"_id": 1})

    def test_category_candidates_match_published_catalog_without_stock_filter(self):
        db = _Database()

        result = _candidatos_por_categoria(db, ["ropa"], 20)

        self.assertEqual(result, ["product-out-of-stock"])
        self.assertEqual(
            db.products.query,
            {
                "isActive": True,
                "$and": [
                    _filtro_stock_disponible(),
                    {"category": {"$in": ["ropa"]}},
                ],
            },
        )


if __name__ == "__main__":
    unittest.main()
