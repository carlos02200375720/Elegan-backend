import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from backend.logica.ml_perfiles_usuario import registrar_senal_interes
from backend.logica.ml_ejecucion_entrenamiento import _ejecutar_modelo


class FakeCollection:
    def __init__(self):
        self.rows = {}

    def update_one(self, query, update, upsert=False):
        key = query["_id"]
        if key not in self.rows:
            if not upsert:
                return
            self.rows[key] = {"_id": key}
        row = self.rows[key]
        for name, value in update.get("$setOnInsert", {}).items():
            if name not in row:
                row[name] = value
        for name, value in update.get("$set", {}).items():
            row[name] = value
        for name, value in update.get("$max", {}).items():
            if name not in row or value > row[name]:
                row[name] = value


class FakeDB:
    def __init__(self):
        self.collections = {}

    def __getitem__(self, name):
        return self.collections.setdefault(name, FakeCollection())


class MLProfileRecoveryTest(unittest.TestCase):
    def test_replaying_same_event_does_not_duplicate_individual_signal(self):
        db = FakeDB()
        event = {
            "eventId": "event-001",
            "eventType": "recommendation_click",
            "productId": "product-1",
            "categoryId": "category-1",
        }
        happened = datetime.now(timezone.utc)

        registrar_senal_interes(db, event, "user-1", None, {"category": "category-1"}, happened)
        registrar_senal_interes(db, event, "user-1", None, {"category": "category-1"}, happened)

        signals = db["ml_user_interest_signals"].rows
        self.assertEqual(len(signals), 2)
        self.assertEqual({row["score"] for row in signals.values()}, {8.0})
        self.assertEqual({row["eventCount"] for row in signals.values()}, {1})

    def test_same_event_for_two_users_creates_separate_profiles(self):
        db = FakeDB()
        event = {"eventId": "event-002", "eventType": "save", "productId": "product-1"}
        happened = datetime.now(timezone.utc)

        registrar_senal_interes(db, event, "user-1", None, {"category": "category-1"}, happened)
        registrar_senal_interes(db, event, "user-2", None, {"category": "category-1"}, happened)

        self.assertEqual(len(db["ml_user_interest_signals"].rows), 4)
        self.assertEqual(len(db["ml_user_interest_profiles"].rows), 2)

    def test_profile_projection_requires_a_stable_source_event_id(self):
        with self.assertRaises(ValueError):
            registrar_senal_interes(
                FakeDB(), {"eventType": "like", "productId": "product-1"},
                "user-1", None, {"category": "category-1"},
                datetime.now(timezone.utc),
            )


class MLTrainingOutcomeTest(unittest.TestCase):
    def test_model_publication_is_reported_as_published(self):
        db = FakeDB()
        with patch(
            "backend.logica.ml_ejecucion_entrenamiento._registrar_inicio"
        ):
            result = _ejecutar_modelo(
                db, "interest", lambda *_args, **_kwargs: {
                    "published": True, "version": "v1",
                }, {},
            )
        self.assertEqual(result["status"], "published")
        self.assertTrue(result["published"])
        self.assertFalse(result["error"])

    def test_insufficient_data_is_not_misreported_as_execution_error(self):
        db = FakeDB()
        with patch(
            "backend.logica.ml_ejecucion_entrenamiento._registrar_inicio"
        ):
            result = _ejecutar_modelo(
                db, "conversion", lambda *_args, **_kwargs: {
                    "published": False, "reason": "INSUFFICIENT_DATA",
                }, {},
            )
        self.assertEqual(result["status"], "not_published")
        self.assertFalse(result["published"])
        self.assertFalse(result["error"])

    def test_unexpected_training_exception_is_reported_as_failure(self):
        db = FakeDB()
        def fail(*_args, **_kwargs):
            raise RuntimeError("training failed")
        with patch(
            "backend.logica.ml_ejecucion_entrenamiento._registrar_inicio"
        ):
            result = _ejecutar_modelo(db, "interest", fail, {})
        self.assertEqual(result["status"], "failed")
        self.assertTrue(result["error"])


if __name__ == "__main__":
    unittest.main()
