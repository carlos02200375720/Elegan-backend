import unittest
from unittest.mock import patch

from backend.logica.ml_conversion_modelo import entrenar_modelo_conversion


class Collection:
    def __init__(self):
        self.inserted = []
        self.active = None

    def insert_one(self, document):
        self.inserted.append(document)

    def replace_one(self, _filter, document, upsert=False):
        self.active = document


class FakeDB:
    def __init__(self):
        self.collection = Collection()

    def __getitem__(self, name):
        if name == "ml_conversion_models":
            return self.collection
        raise AssertionError(f"Unexpected collection: {name}")


class ConversionModelTest(unittest.TestCase):
    def test_no_publica_si_fuentes_incompletas(self):
        db = FakeDB()
        with patch("backend.logica.ml_conversion_modelo.construir_dataset", return_value={
            "conversionRows": [],
            "conversionNegativeLabelsComplete": False,
        }):
            result = entrenar_modelo_conversion(db)
        self.assertFalse(result["published"])
        self.assertEqual(result["reason"], "INCOMPLETE_NEGATIVE_LABELS")
        self.assertEqual(db.collection.inserted, [])
        self.assertIsNone(db.collection.active)

    def test_no_publica_con_menos_de_30_conversiones_atribuidas(self):
        db = FakeDB()
        rows = [
            {"label": 1 if i < 10 else 0, "features": [1, 0, 1, 0, 0, 2], "occurredAt": i}
            for i in range(50)
        ]
        with patch("backend.logica.ml_conversion_modelo.construir_dataset", return_value={
            "conversionRows": rows,
            "conversionNegativeLabelsComplete": True,
        }):
            result = entrenar_modelo_conversion(db)
        self.assertFalse(result["published"])
        self.assertEqual(result["reason"], "INSUFFICIENT_ATTRIBUTED_CONVERSIONS")
        self.assertEqual(db.collection.inserted, [])


if __name__ == "__main__":
    unittest.main()
