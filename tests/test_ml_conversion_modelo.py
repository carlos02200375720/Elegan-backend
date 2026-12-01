import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from backend.logica.ml_conversion_features import (
    FEATURES_CONVERSION, capturar_features_impresion,
)
from backend.logica.ml_conversion_modelo import (
    entrenar_modelo_conversion, reordenar_con_modelo_conversion,
)


class Collection:
    def __init__(self):
        self.inserted = []
        self.active = None

    def insert_one(self, document):
        self.inserted.append(document)

    def replace_one(self, _filter, document, upsert=False):
        self.active = document

    def find_one(self, query):
        return self.active if self.active and self.active.get("_id") == query.get("_id") else None


class FakeDB:
    def __init__(self):
        self.collection = Collection()

    def __getitem__(self, name):
        if name == "ml_conversion_models":
            return self.collection
        if name == "recommendation_metrics":
            return EmptyMetrics()
        raise AssertionError(f"Unexpected collection: {name}")


class EmptyMetrics:
    def find_one(self, _query):
        return {}


class ConversionModelTest(unittest.TestCase):
    def dataset(self, rows, **overrides):
        value = {
            "conversionRows": rows,
            "conversionNegativeLabelsComplete": True,
            "conversionFeatureCoverageComplete": True,
        }
        value.update(overrides)
        return value

    def test_snapshot_de_entrenamiento_usa_posicion_neutral_independiente_del_orden(self):
        now = datetime.now(timezone.utc)
        product = {
            "_id": "product-1", "category": "ropa", "price": 1200,
            "createdAt": now - timedelta(days=10), "isFeatured": False,
        }
        with patch(
            "backend.logica.ml_conversion_features.obtener_contexto_usuario_conversion",
            return_value={"reference_price": 1000.0, "categories": {"ropa": 2}},
        ):
            first = capturar_features_impresion(
                None, {"position": 0, "placement": "home"}, product, now, {}
            )
            later = capturar_features_impresion(
                None, {"position": 29, "placement": "home"}, product, now, {}
            )
        self.assertEqual(first, later)
        self.assertEqual(first[1], 5.0 / 30.0)

    def test_no_publica_si_fuentes_o_features_incompletas(self):
        db = FakeDB()
        with patch("backend.logica.ml_conversion_modelo.construir_dataset", return_value={
            "conversionRows": [],
            "conversionNegativeLabelsComplete": False,
            "conversionFeatureCoverageComplete": False,
        }):
            result = entrenar_modelo_conversion(db)
        self.assertFalse(result["published"])
        self.assertEqual(result["reason"], "INCOMPLETE_ATTRIBUTION_OR_FEATURES")
        self.assertEqual(db.collection.inserted, [])
        self.assertIsNone(db.collection.active)

    def test_no_publica_con_menos_de_100_conversiones_positivas(self):
        db = FakeDB()
        rows = [
            {"label": 1 if i < 50 else 0, "features": [1.0] * len(FEATURES_CONVERSION),
             "occurredAt": datetime.now(timezone.utc) + timedelta(seconds=i)}
            for i in range(200)
        ]
        with patch("backend.logica.ml_conversion_modelo.construir_dataset", return_value=self.dataset(rows)):
            result = entrenar_modelo_conversion(db)
        self.assertFalse(result["published"])
        self.assertEqual(result["reason"], "INSUFFICIENT_ATTRIBUTED_CONVERSIONS")
        self.assertEqual(db.collection.inserted, [])

    def test_no_publica_si_el_esquema_de_features_no_coincide(self):
        db = FakeDB()
        rows = [
            {"label": i % 2, "features": [1.0] * 5, "occurredAt": i}
            for i in range(400)
        ]
        with patch("backend.logica.ml_conversion_modelo.construir_dataset", return_value=self.dataset(rows)):
            result = entrenar_modelo_conversion(db)
        self.assertFalse(result["published"])
        self.assertEqual(result["reason"], "INVALID_CONVERSION_FEATURE_SCHEMA")

    def test_publica_solo_si_supera_el_baseline_y_conserva_pointer_separado(self):
        db = FakeDB()
        rows = []
        for i in range(500):
            label = i % 2
            features = [1.0, float(label), 0.2, 0.5, 0.3, 0.9, 0.0, 1.0, 0.0, 0.0]
            rows.append({
                "label": label, "features": features,
                "occurredAt": datetime.now(timezone.utc) + timedelta(seconds=i),
            })
        with patch("backend.logica.ml_conversion_modelo.construir_dataset", return_value=self.dataset(rows)):
            result = entrenar_modelo_conversion(db)
        self.assertTrue(result["published"], result)
        self.assertEqual(db.collection.active["_id"], "active_conversion")
        self.assertEqual(db.collection.active["objective"], "attributed_purchase_conversion")
        self.assertEqual(db.collection.active["features"], list(FEATURES_CONVERSION))

    def test_inferencia_usa_fallback_si_modelo_esta_ausente(self):
        db = FakeDB()
        product = {"_id": "p1", "category": "ropa", "price": 1000}
        ranked, version = reordenar_con_modelo_conversion(db, [product])
        self.assertEqual(ranked, [product])
        self.assertIsNone(version)

    def test_inferencia_aplica_modelo_vigente_con_esquema_compatible(self):
        db = FakeDB()
        db.collection.active = {
            "_id": "active_conversion", "active": True, "version": "conversion-v1",
            "featureSchemaVersion": 3, "features": list(FEATURES_CONVERSION),
            "weights": [0.0] * len(FEATURES_CONVERSION),
            "trainedAt": datetime.now(timezone.utc),
        }
        products = [
            {"_id": "p1", "category": "ropa", "price": 1000},
            {"_id": "p2", "category": "calzado", "price": 2000},
        ]
        ranked, version = reordenar_con_modelo_conversion(db, products)
        self.assertEqual(version, "conversion-v1")
        self.assertEqual(ranked, products)


if __name__ == "__main__":
    unittest.main()
