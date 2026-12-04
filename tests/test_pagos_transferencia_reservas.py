import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from backend.logica.pagos_transferencia import liberar_transferencias_vencidas


class LiberacionReservasVencidasTest(unittest.TestCase):
    def preparar_db(self, orden):
        db = MagicMock()
        orders = MagicMock()
        products = MagicMock()
        db.__getitem__.side_effect = lambda name: {
            "orders": orders,
            "products": products,
        }[name]

        candidate = {"_id": "order-1"}
        orders.find.return_value.sort.return_value.limit.return_value = [candidate]
        orders.find_one.return_value = orden
        orders.update_one.return_value = SimpleNamespace(modified_count=1)

        session = MagicMock()
        session_context = MagicMock()
        session_context.__enter__.return_value = session
        db.client.start_session.return_value = session_context
        session.with_transaction.side_effect = lambda callback: callback(session)
        return db, orders, products

    def test_libera_stock_con_condicion_de_estado_y_vencimiento(self):
        order = {
            "_id": "order-1",
            "items": [{"productId": "product-1", "quantity": 3}],
        }
        db, orders, products = self.preparar_db(order)

        liberar_transferencias_vencidas(db)

        filtro, actualizacion = orders.update_one.call_args.args[:2]
        self.assertEqual(filtro["_id"], "order-1")
        self.assertEqual(filtro["paymentStatus"], {"$in": ["awaiting_proof", "proof_rejected"]})
        self.assertIs(filtro["inventoryReserved"], True)
        self.assertIn("$lte", filtro["expiresAt"])
        self.assertEqual(actualizacion["$set"]["inventoryReserved"], False)
        products.update_one.assert_called_once_with(
            {"_id": "product-1"}, {"$inc": {"stock": 3}},
            session=db.client.start_session.return_value.__enter__.return_value,
        )

    def test_no_devuelve_stock_si_la_orden_ya_cambio_de_estado(self):
        db, orders, products = self.preparar_db(None)

        liberar_transferencias_vencidas(db)

        orders.update_one.assert_not_called()
        products.update_one.assert_not_called()

    def test_rechaza_cantidad_invalida_sin_devolver_stock(self):
        order = {
            "_id": "order-1",
            "items": [{"productId": "product-1", "quantity": True}],
        }
        db, orders, products = self.preparar_db(order)

        with self.assertRaises(Exception) as error:
            liberar_transferencias_vencidas(db)

        self.assertEqual(getattr(error.exception, "detail", None), "INVALID_ORDER_INVENTORY")
        products.update_one.assert_not_called()


if __name__ == "__main__":
    unittest.main()
