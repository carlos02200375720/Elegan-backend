import unittest

from pydantic import ValidationError

from backend.modelo.eventos_aprendizaje import (
    DiagnosticoFalloColaAndroid, EventoAprendizaje, LoteEventosAprendizaje,
)


class EventosAprendizajeTest(unittest.TestCase):
    def test_acepta_evento_de_producto_con_campos_permitidos(self):
        evento = EventoAprendizaje.model_validate({
            "eventId": "evt-1234567890123456",
            "eventType": "product_view",
            "productId": "producto-1",
            "placement": "detail",
        })
        self.assertEqual(evento.event_type, "product_view")
        self.assertEqual(evento.product_id, "producto-1")

    def test_acepta_version_de_modelo_en_eventos_de_recomendacion(self):
        evento = EventoAprendizaje.model_validate({
            "eventId": "evt-3234567890123456",
            "eventType": "recommendation_impression",
            "productId": "producto-1",
            "modelVersion": "20261130-abc12345",
        })
        self.assertEqual(evento.model_version, "20261130-abc12345")

    def test_rechaza_evento_comercial_no_autorizado_desde_cliente(self):
        with self.assertRaises(ValidationError):
            EventoAprendizaje.model_validate({
                "eventId": "evt-1234567890123456",
                "eventType": "purchase",
                "productId": "producto-1",
            })

    def test_rechaza_datos_personales_o_campos_no_permitidos(self):
        with self.assertRaises(ValidationError):
            EventoAprendizaje.model_validate({
                "eventId": "evt-1234567890123456",
                "eventType": "search",
                "rawQuery": "texto libre del usuario",
            })

    def test_acepta_posiciones_de_feed_paginado(self):
        evento = EventoAprendizaje.model_validate({
            "eventId": "evt-4234567890123456",
            "eventType": "recommendation_impression",
            "productId": "producto-1",
            "position": 5049,
        })
        self.assertEqual(evento.position, 5049)

    def test_lote_limita_cantidad_de_eventos(self):
        with self.assertRaises(ValidationError):
            LoteEventosAprendizaje.model_validate({
                "visitorId": "visitor-123456",
                "events": [
                    {
                        "eventId": f"evt-{index:016d}",
                        "eventType": "search",
                    }
                    for index in range(51)
                ],
            })


    def test_acepta_diagnostico_agregado_de_cola_android(self):
        lote = LoteEventosAprendizaje.model_validate({
            "visitorId": "visitor-123456",
            "events": [{
                "eventId": "evt-4234567890123456",
                "eventType": "search",
            }],
            "queueDiagnostics": {
                "pendingCount": 12,
                "oldestPendingAgeSeconds": 3600,
                "workerAttempt": 2,
                "batchSize": 10,
            },
        })
        self.assertEqual(lote.queue_diagnostics.pending_count, 12)
        self.assertEqual(lote.queue_diagnostics.worker_attempt, 2)

    def test_rechaza_diagnostico_de_cola_fuera_de_limites(self):
        with self.assertRaises(ValidationError):
            LoteEventosAprendizaje.model_validate({
                "visitorId": "visitor-123456",
                "events": [{
                    "eventId": "evt-5234567890123456",
                    "eventType": "search",
                }],
                "queueDiagnostics": {
                    "pendingCount": 12,
                    "oldestPendingAgeSeconds": 3600,
                    "workerAttempt": 100,
                    "batchSize": 10,
                },
            })

    def test_acepta_reporte_de_fallo_de_sincronizacion_android(self):
        report = DiagnosticoFalloColaAndroid.model_validate({
            "failureType": "http_client",
            "httpStatus": 422,
            "queueDiagnostics": {
                "pendingCount": 8,
                "oldestPendingAgeSeconds": 600,
                "workerAttempt": 1,
                "batchSize": 0,
            },
        })
        self.assertEqual(report.failure_type, "http_client")
        self.assertEqual(report.http_status, 422)

    def test_rechaza_codigo_http_no_valido_en_reporte_android(self):
        with self.assertRaises(ValidationError):
            DiagnosticoFalloColaAndroid.model_validate({
                "failureType": "http_client",
                "httpStatus": 200,
                "queueDiagnostics": {
                    "pendingCount": 8,
                    "oldestPendingAgeSeconds": 600,
                    "workerAttempt": 1,
                    "batchSize": 0,
                },
            })

if __name__ == "__main__":
    unittest.main()
