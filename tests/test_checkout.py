import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException

from backend.logica.carrito import agregar_al_carrito
from backend.logica.checkout import _checkout_key, crear_orden_pago


class FakeSession:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def with_transaction(self, callback):
        return callback(self)


class FakeCollection:
    def __init__(self, *, document=None, documents=None):
        self.document = document
        self.documents = documents or []
        self.update_one = Mock()
        self.insert_one = Mock()
        self.delete_many = Mock()

    def find_one(self, *_args, **_kwargs):
        return self.document

    def find(self, *_args, **_kwargs):
        return self.documents


class FakeDatabase:
    def __init__(self, collections):
        self.collections = collections
        self.client = Mock()
        self.client.start_session = FakeSession

    def __getitem__(self, name):
        return self.collections.setdefault(name, FakeCollection())


class CheckoutValidationTest(unittest.TestCase):
    def test_checkout_rechaza_producto_no_publicado(self):
        cart = {"_id": "cart-1", "productId": "product-1", "quantity": 1}
        products = FakeCollection(document={"_id": "product-1", "isActive": False})
        db = FakeDatabase({
            "checkout_idempotency": FakeCollection(),
            "cart": FakeCollection(documents=[cart]),
            "products": products,
        })
        data = {
            "paymentMethod": "bank_transfer",
            "bankAccountId": "bank-1",
            "selectedCartItemIds": ["cart-1"],
            "idempotencyKey": "request-1",
        }

        with patch(
            "backend.logica.checkout.preparar_pago_transferencia",
            return_value={"paymentStatus": "awaiting_proof"},
        ):
            with self.assertRaises(HTTPException) as error:
                crear_orden_pago(db, {"_id": "user-1"}, data)

        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(error.exception.detail, "PRODUCT_UNAVAILABLE")
        products.update_one.assert_not_called()
        db["orders"].insert_one.assert_not_called()
        db["cart"].delete_many.assert_not_called()

    def test_carrito_rechaza_producto_no_publicado(self):
        products = FakeCollection(document={"_id": "product-1", "isActive": False})
        db = FakeDatabase({"products": products})

        with self.assertRaises(HTTPException) as error:
            agregar_al_carrito(db, {"_id": "user-1"}, {"productId": "product-1"})

        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(error.exception.detail, "PRODUCT_UNAVAILABLE")

    def test_clave_automatica_es_independiente_del_orden_de_seleccion(self):
        first = {
            "selectedCartItemIds": ["cart-b", "cart-a"],
            "paymentMethod": "bank_transfer",
            "bankAccountId": "bank-1",
        }
        second = {
            "selectedCartItemIds": ["cart-a", "cart-b"],
            "paymentMethod": "bank_transfer",
            "bankAccountId": "bank-1",
        }

        self.assertEqual(_checkout_key(first, None), _checkout_key(second, None))

    def test_clave_automatica_cambia_si_cambia_el_metodo_de_pago(self):
        transfer = {
            "selectedCartItemIds": ["cart-a"],
            "paymentMethod": "bank_transfer",
            "bankAccountId": "bank-1",
        }
        cod = {
            "selectedCartItemIds": ["cart-a"],
            "paymentMethod": "cash_on_delivery",
            "cashOnDeliveryTermsVersion": "2026-11-19",
        }

        self.assertNotEqual(_checkout_key(transfer, None), _checkout_key(cod, None))

    def test_rechaza_clave_de_idempotencia_demasiado_larga(self):
        with self.assertRaises(HTTPException) as error:
            _checkout_key({}, "x" * 201)

        self.assertEqual(error.exception.status_code, 400)
        self.assertEqual(error.exception.detail, "INVALID_IDEMPOTENCY_KEY")


if __name__ == "__main__":
    unittest.main()
