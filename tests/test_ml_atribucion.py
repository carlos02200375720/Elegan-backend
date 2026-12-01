import unittest
from datetime import datetime, timedelta, timezone

from backend.logica.ml_atribucion import construir_ejemplos_conversion
from backend.logica.eventos_recomendacion_comerciales import construir_eventos_compra_verificada


class AtribucionConversionTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.impression_at = self.now - timedelta(days=9)
        self.user_id = "user-1"
        self.request_id = "request-123"
        self.impression_id = "impression-123"

    def chain(self):
        return [
            {
                "eventId": "event-impression-0001",
                "eventType": "recommendation_impression",
                "userId": self.user_id,
                "productId": "product-1",
                "recommendationRequestId": self.request_id,
                "impressionId": self.impression_id,
                "placement": "home",
                "position": 0,
                "modelVersion": "v1",
                "conversionFeatures": [1.0, 0.0, 0.2, 0.5, 0.1, 0.2, 0.3, 0.9, 0.0, 1.0, 0.0, 0.0],
                "conversionFeatureSchemaVersion": 1,
                "occurredAt": self.impression_at,
            },
            {
                "eventId": "event-click-000001",
                "eventType": "recommendation_click",
                "userId": self.user_id,
                "productId": "product-1",
                "recommendationRequestId": self.request_id,
                "impressionId": self.impression_id,
                "occurredAt": self.impression_at + timedelta(hours=1),
            },
            {
                "eventId": "event-cart-0000001",
                "eventType": "add_to_cart",
                "userId": self.user_id,
                "productId": "product-1",
                "recommendationRequestId": self.request_id,
                "impressionId": self.impression_id,
                "occurredAt": self.impression_at + timedelta(hours=2),
            },
        ]

    def purchase(self, event_type="purchase_verified"):
        return {
            "eventType": event_type,
            "orderId": "order-1",
            "userId": self.user_id,
            "productId": "product-1",
            "occurredAt": self.impression_at + timedelta(days=2),
            "recommendationAttributions": [{
                "recommendationRequestId": self.request_id,
                "impressionId": self.impression_id,
                "placement": "home",
                "position": 0,
                "modelVersion": "v1",
            }],
        }

    def test_solo_etiqueta_conversion_con_cadena_completa(self):
        result = construir_ejemplos_conversion(
            self.chain(), [self.purchase()], ahora=self.now
        )
        self.assertEqual(result["exposureCount"], 1)
        self.assertEqual(result["positiveCount"], 1)
        self.assertEqual(result["negativeCount"], 0)
        self.assertEqual(result["attributedPurchaseCount"], 1)

    def test_compra_directa_sin_atribucion_no_es_conversion(self):
        direct_purchase = self.purchase()
        direct_purchase["recommendationAttributions"] = []
        result = construir_ejemplos_conversion(
            self.chain(), [direct_purchase], ahora=self.now
        )
        self.assertEqual(result["positiveCount"], 0)
        self.assertEqual(result["negativeCount"], 1)

    def test_no_acepta_request_id_distinto_en_evento_de_compra(self):
        purchase = self.purchase()
        purchase["recommendationAttributions"][0]["recommendationRequestId"] = "other-request"
        result = construir_ejemplos_conversion(
            self.chain(), [purchase], ahora=self.now
        )
        self.assertEqual(result["positiveCount"], 0)
        self.assertEqual(result["negativeCount"], 1)

    def test_no_genera_negativos_si_la_fuente_esta_truncada(self):
        result = construir_ejemplos_conversion(
            self.chain(), [], ahora=self.now, permitir_negativos=False
        )
        self.assertEqual(result["exposureCount"], 0)
        self.assertFalse(result["negativeLabelsComplete"])

    def test_no_atribuye_si_falta_el_clic(self):
        events = [event for event in self.chain() if event["eventType"] != "recommendation_click"]
        result = construir_ejemplos_conversion(
            events, [self.purchase()], ahora=self.now
        )
        self.assertEqual(result["positiveCount"], 0)

    def test_no_atribuye_si_falta_la_incorporacion_al_carrito(self):
        events = [event for event in self.chain() if event["eventType"] != "add_to_cart"]
        result = construir_ejemplos_conversion(
            events, [self.purchase()], ahora=self.now
        )
        self.assertEqual(result["positiveCount"], 0)

    def test_no_atribuye_compra_de_otro_usuario_o_producto(self):
        purchase = self.purchase()
        purchase["userId"] = "other-user"
        result = construir_ejemplos_conversion(
            self.chain(), [purchase], ahora=self.now
        )
        self.assertEqual(result["positiveCount"], 0)

    def test_impresion_reciente_no_se_etiqueta_antes_de_cerrar_ventana(self):
        events = self.chain()
        events[0]["occurredAt"] = self.now - timedelta(days=2)
        result = construir_ejemplos_conversion(
            events, [self.purchase()], ahora=self.now
        )
        self.assertEqual(result["exposureCount"], 0)

    def test_no_entrena_exposiciones_anteriores_sin_snapshot_de_features(self):
        events = self.chain()
        events[0].pop("conversionFeatures")
        result = construir_ejemplos_conversion(events, [], ahora=self.now)
        self.assertEqual(result["exposureCount"], 0)
        self.assertFalse(result["featureCoverageComplete"])
        self.assertFalse(result["negativeLabelsComplete"])

    def test_compra_cancelada_no_cuenta_como_conversion(self):
        result = construir_ejemplos_conversion(
            self.chain(),
            [self.purchase(), self.purchase(event_type="purchase_cancelled")],
            ahora=self.now,
        )
        self.assertEqual(result["positiveCount"], 0)
        self.assertEqual(result["negativeCount"], 1)


if __name__ == "__main__":
    unittest.main()
