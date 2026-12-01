import unittest
from datetime import datetime, timezone

from backend.logica.eventos_recomendacion_comerciales import (
    construir_eventos_compra_cancelada,
    construir_eventos_compra_verificada,
    pedido_tiene_compra_verificada,
)


class EventosComercialesRecomendacionTest(unittest.TestCase):
    def pedido(self, **changes):
        order = {
            "_id": "order-1",
            "userId": "user-1",
            "paymentMethod": "bank_transfer",
            "paymentStatus": "verified",
            "status": "confirmado",
            "paymentReviewedAt": datetime.now(timezone.utc),
            "items": [
                {"productId": "product-1", "quantity": 2},
                {"productId": "product-1", "quantity": 1},
                {"productId": "product-2", "quantity": 1},
            ],
        }
        order.update(changes)
        return order

    def test_transferencia_solo_es_compra_tras_verificacion(self):
        pending = self.pedido(paymentStatus="proof_submitted", status="pendiente_validacion")
        self.assertFalse(pedido_tiene_compra_verificada(pending))
        self.assertEqual(construir_eventos_compra_verificada(pending), [])

    def test_transferencia_verificada_genera_eventos_agregados_por_producto(self):
        events = construir_eventos_compra_verificada(self.pedido())
        self.assertEqual(len(events), 2)
        by_product = {event["productId"]: event for event in events}
        self.assertEqual(by_product["product-1"]["quantity"], 3)
        self.assertEqual(by_product["product-2"]["quantity"], 1)
        self.assertEqual(by_product["product-1"]["verificationType"], "payment")
        self.assertTrue(all(event["eventType"] == "purchase_verified" for event in events))

    def test_contraentrega_no_es_compra_hasta_la_entrega(self):
        pending = self.pedido(
            paymentMethod="cash_on_delivery",
            paymentStatus="cash_on_delivery",
            status="enviado",
        )
        self.assertFalse(pedido_tiene_compra_verificada(pending))
        delivered = dict(pending, status="entregado")
        self.assertTrue(pedido_tiene_compra_verificada(delivered))
        events = construir_eventos_compra_verificada(delivered)
        self.assertEqual(events[0]["verificationType"], "delivery")

    def test_pedido_cancelado_no_genera_compra_verificada(self):
        cancelled = self.pedido(status="cancelado")
        self.assertEqual(construir_eventos_compra_verificada(cancelled), [])

    def test_transferencia_verificada_cancelada_genera_eventos_de_reversion(self):
        cancelled = self.pedido(status="cancelado")
        events = construir_eventos_compra_cancelada(cancelled)
        self.assertEqual(len(events), 2)
        self.assertTrue(all(event["eventType"] == "purchase_cancelled" for event in events))
        self.assertTrue(all(event["orderId"] == "order-1" for event in events))

    def test_no_genera_reversion_para_pago_no_verificado(self):
        pending = self.pedido(paymentStatus="proof_submitted", status="cancelado")
        self.assertEqual(construir_eventos_compra_cancelada(pending), [])

    def test_ignora_items_invalidos(self):
        order = self.pedido(items=[
            {"productId": "product-1", "quantity": 0},
            {"productId": "product-2", "quantity": True},
            {"productId": "", "quantity": 1},
        ])
        self.assertEqual(construir_eventos_compra_verificada(order), [])


if __name__ == "__main__":
    unittest.main()
