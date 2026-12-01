import unittest
from datetime import datetime, timedelta, timezone

from backend.logica.ml_atribucion_auditoria import auditar_atribucion_en_db


class Cursor(list):
    def sort(self, *_args, **_kwargs):
        return self

    def limit(self, amount):
        return Cursor(self[:amount])


class Collection:
    def __init__(self, rows):
        self.rows = rows

    def find(self, *_args, **_kwargs):
        return Cursor(self.rows)


class FakeDB:
    def __init__(self, **collections):
        self.collections = collections

    def __getitem__(self, name):
        return self.collections.get(name, Collection([]))


class AuditoriaAtribucionTest(unittest.TestCase):
    def test_auditoria_devuelve_solo_metricas_agregadas(self):
        now = datetime.now(timezone.utc)
        impression_at = now - timedelta(days=9)
        request_id = "request-123"
        impression_id = "impression-123"
        events = [
            {
                "eventType": "recommendation_impression",
                "userId": "user-1",
                "productId": "product-1",
                "recommendationRequestId": request_id,
                "impressionId": impression_id,
                "placement": "home",
                "position": 0,
                "conversionFeatures": [1.0, 0.0, 0.2, 0.5, 0.1, 0.2, 0.3, 0.9, 0.0, 1.0, 0.0, 0.0],
                "conversionFeatureSchemaVersion": 1,
                "occurredAt": impression_at,
                "receivedAt": impression_at,
            },
            {
                "eventType": "recommendation_click",
                "userId": "user-1",
                "productId": "product-1",
                "recommendationRequestId": request_id,
                "impressionId": impression_id,
                "occurredAt": impression_at + timedelta(hours=1),
                "receivedAt": impression_at + timedelta(hours=1),
            },
            {
                "eventType": "add_to_cart",
                "userId": "user-1",
                "productId": "product-1",
                "recommendationRequestId": request_id,
                "impressionId": impression_id,
                "occurredAt": impression_at + timedelta(hours=2),
                "receivedAt": impression_at + timedelta(hours=2),
            },
        ]
        purchases = [{
            "eventType": "purchase_verified",
            "orderId": "order-1",
            "userId": "user-1",
            "productId": "product-1",
            "occurredAt": impression_at + timedelta(days=2),
            "recommendationAttributions": [{
                "recommendationRequestId": request_id,
                "impressionId": impression_id,
            }],
        }]
        db = FakeDB(
            learning_events=Collection(events),
            recommendation_events=Collection(purchases),
            learning_identity_links=Collection([]),
        )

        result = auditar_atribucion_en_db(db)

        self.assertEqual(result["sampledEventCounts"]["recommendation_impression"], 1)
        self.assertEqual(result["sampledEventCounts"]["recommendation_click"], 1)
        self.assertEqual(result["sampledEventCounts"]["add_to_cart"], 1)
        self.assertEqual(result["conversion"]["attributedPurchases"], 1)
        self.assertFalse(result["sourceTruncated"])
        self.assertFalse(result["trainingReady"])
        self.assertNotIn("userId", str(result))
        self.assertNotIn("orderId", str(result))


if __name__ == "__main__":
    unittest.main()
