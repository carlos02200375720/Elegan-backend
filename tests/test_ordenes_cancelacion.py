import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from backend.logica.ordenes import actualizar_estado_orden


class CancelacionOrdenTest(unittest.TestCase):
    def preparar_db(self, order):
        db = MagicMock()
        orders = MagicMock()
        products = MagicMock()
        db.__getitem__.side_effect = lambda name: {
            "orders": orders,
            "products": products,
        }[name]
        updated = {**order, "status": "cancelado"}
        if order.get("paymentMethod") == "bank_transfer" and order.get("paymentStatus") != "verified":
            updated["paymentStatus"] = "cancelled"
        orders.find_one.side_effect = [order, updated]
        orders.update_one.return_value = SimpleNamespace(modified_count=1)
        session = MagicMock()
        context = MagicMock()
        context.__enter__.return_value = session
        db.client.start_session.return_value = context
        session.with_transaction.side_effect = lambda callback: callback(session)
        return db, orders, products

    def test_cancelar_transferencia_no_verificada_cancela_estado_del_pago_y_libera_stock(self):
        order = {
            "_id": "order-1",
            "paymentMethod": "bank_transfer",
            "paymentStatus": "proof_submitted",
            "status": "pendiente_validacion",
            "inventoryReserved": True,
            "items": [{"productId": "product-1", "quantity": 2}],
        }
        db, orders, products = self.preparar_db(order)

        result = actualizar_estado_orden(db, "order-1", "cancelado")

        update = orders.update_one.call_args.args[1]["$set"]
        self.assertEqual(update["paymentStatus"], "cancelled")
        self.assertEqual(result["paymentStatus"], "cancelled")
        products.update_one.assert_called_once_with(
            {"_id": "product-1"},
            {"$inc": {"stock": 2}},
            session=db.client.start_session.return_value.__enter__.return_value,
        )

    @patch("backend.logica.ordenes.intentar_registrar_cancelacion_por_id")
    def test_cancelar_transferencia_verificada_conserva_pago_verificado(self, registrar_cancelacion):
        order = {
            "_id": "order-2",
            "paymentMethod": "bank_transfer",
            "paymentStatus": "verified",
            "status": "confirmado",
            "inventoryReserved": True,
            "items": [{"productId": "product-1", "quantity": 1}],
        }
        db, orders, _products = self.preparar_db(order)
        updated = {**order, "status": "cancelado"}
        orders.find_one.side_effect = [order, updated]

        result = actualizar_estado_orden(db, "order-2", "cancelado")

        self.assertEqual(result["paymentStatus"], "verified")
        registrar_cancelacion.assert_called_once_with(db, "order-2")

    def test_cancelacion_reintegra_cada_linea_y_no_duplica_reservas(self):
        order = {
            "_id": "order-3",
            "paymentMethod": "cash_on_delivery",
            "paymentStatus": "cash_on_delivery",
            "status": "confirmado",
            "inventoryReserved": True,
            "items": [
                {"productId": "product-1", "quantity": 2},
                {"productId": "product-1", "quantity": 3},
                {"productId": "product-2", "quantity": 1},
            ],
        }
        db, orders, products = self.preparar_db(order)

        actualizar_estado_orden(db, "order-3", "cancelado")

        increments = [
            call.args[1]["$inc"]["stock"]
            for call in products.update_one.call_args_list
        ]
        self.assertEqual(increments, [2, 3, 1])
        update = orders.update_one.call_args.args[1]["$set"]
        self.assertIs(update["inventoryReserved"], False)
        self.assertEqual(update["reservationStatus"], "released")
        self.assertIn("inventoryReleasedAt", update)

    def test_marcar_enviado_consumo_reserva_sin_reintegrar_stock(self):
        order = {
            "_id": "order-4",
            "paymentMethod": "bank_transfer",
            "paymentStatus": "verified",
            "status": "en_proceso",
            "inventoryReserved": True,
            "items": [{"productId": "product-1", "quantity": 4}],
        }
        db, orders, products = self.preparar_db(order)
        updated = {
            **order,
            "status": "enviado",
            "inventoryReserved": False,
            "reservationStatus": "consumed",
        }
        orders.find_one.side_effect = [order, updated]

        result = actualizar_estado_orden(db, "order-4", "enviado")

        self.assertEqual(result["status"], "enviado")
        update = orders.update_one.call_args.args[1]["$set"]
        self.assertIs(update["inventoryReserved"], False)
        self.assertEqual(update["reservationStatus"], "consumed")
        self.assertIn("inventoryConsumedAt", update)
        products.update_one.assert_not_called()


if __name__ == "__main__":
    unittest.main()
