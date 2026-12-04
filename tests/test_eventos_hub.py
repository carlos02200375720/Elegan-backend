import unittest

from backend.rutas.eventos_hub import _RealtimeHub


class RealtimeHubRoutingTest(unittest.TestCase):
    def setUp(self):
        self.hub = _RealtimeHub()
        self.guest = object()
        self.user_one = object()
        self.user_two = object()
        self.admin = object()
        self.hub.register(self.guest, "movil", "")
        self.hub.register(self.user_one, "movil", "user-1")
        self.hub.register(self.user_two, "movil", "user-2")
        self.hub.register(self.admin, "admin", "admin-1")

    def test_private_events_only_visit_owner_mobile_connections(self):
        recipients = self.hub._destinatarios_evento("orders", "user-1", "order-1")
        self.assertEqual(recipients, {self.admin, self.user_one})

    def test_public_events_reach_all_mobile_connections(self):
        recipients = self.hub._destinatarios_evento("products", "", "product-1")
        self.assertEqual(
            recipients, {self.admin, self.guest, self.user_one, self.user_two}
        )

    
    def test_private_deletions_resync_all_mobile_clients_without_exposing_record(self):
        recipients = self.hub._destinatarios_eliminacion_privada()
        self.assertEqual(recipients, {self.guest, self.user_one, self.user_two})
        self.assertNotIn(self.admin, recipients)

    def test_presence_events_are_admin_only(self):
        recipients = self.hub._destinatarios_evento("user_presence", "user-1", "user-1")
        self.assertEqual(recipients, {self.admin})

    def test_user_document_events_route_by_document_id(self):
        recipients = self.hub._destinatarios_evento("usuarios", "", "user-2")
        self.assertEqual(recipients, {self.admin, self.user_two})

    def test_unregister_removes_mobile_user_index(self):
        self.hub.unregister(self.user_one)
        self.assertNotIn("user-1", self.hub._mobile_by_user)
        self.assertNotIn(self.user_one, self.hub._mobile_clients)


if __name__ == "__main__":
    unittest.main()
