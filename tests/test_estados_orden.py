import unittest

from fastapi import HTTPException

from backend.logica.estados_orden import validar_transicion_orden


class MaquinaEstadosOrdenTest(unittest.TestCase):
    def orden(self, metodo: str, pago: str, estado: str) -> dict:
        return {
            "paymentMethod": metodo,
            "paymentStatus": pago,
            "status": estado,
        }

    def test_contraentrega_sigue_secuencia_completa(self):
        orden = self.orden("cash_on_delivery", "cash_on_delivery", "pendiente_confirmacion")
        self.assertTrue(validar_transicion_orden(orden, "confirmado"))
        orden["status"] = "confirmado"
        self.assertTrue(validar_transicion_orden(orden, "en_proceso"))
        orden["status"] = "en_proceso"
        self.assertTrue(validar_transicion_orden(orden, "enviado"))
        orden["status"] = "enviado"
        self.assertTrue(validar_transicion_orden(orden, "entregado"))

    def test_contraentrega_no_puede_marcarse_entregada_antes_del_envio(self):
        orden = self.orden("cash_on_delivery", "cash_on_delivery", "pendiente_confirmacion")
        with self.assertRaises(HTTPException) as error:
            validar_transicion_orden(orden, "entregado")
        self.assertEqual(error.exception.status_code, 409)

    def test_contraentrega_no_puede_retroceder(self):
        orden = self.orden("cash_on_delivery", "cash_on_delivery", "enviado")
        with self.assertRaises(HTTPException):
            validar_transicion_orden(orden, "en_proceso")

    def test_transferencia_no_verificada_no_avanza(self):
        orden = self.orden("bank_transfer", "proof_submitted", "pendiente_validacion")
        with self.assertRaises(HTTPException) as error:
            validar_transicion_orden(orden, "confirmado")
        self.assertEqual(error.exception.detail, "TRANSFER_NOT_VERIFIED")

    def test_transferencia_verificada_sigue_secuencia(self):
        orden = self.orden("bank_transfer", "verified", "confirmado")
        self.assertTrue(validar_transicion_orden(orden, "en_proceso"))

    def test_pedido_enviado_no_se_puede_cancelar(self):
        orden = self.orden("bank_transfer", "verified", "enviado")
        with self.assertRaises(HTTPException):
            validar_transicion_orden(orden, "cancelado")

    def test_cancelacion_de_transferencia_pendiente_es_permitida(self):
        orden = self.orden("bank_transfer", "awaiting_proof", "pendiente_pago")
        self.assertTrue(validar_transicion_orden(orden, "cancelado"))

    def test_repetir_estado_es_idempotente(self):
        orden = self.orden("cash_on_delivery", "cash_on_delivery", "entregado")
        self.assertFalse(validar_transicion_orden(orden, "entregado"))


if __name__ == "__main__":
    unittest.main()
