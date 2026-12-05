import hashlib
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from fastapi import HTTPException

from backend.logica.autenticacion import crear_token, verificar_token
from backend.logica.recuperacion_contrasena import restablecer_contrasena


class TestRecuperacionRevocaSesiones(unittest.TestCase):
    def setUp(self):
        self.user = {
            "_id": "customer-reset-1",
            "email": "cliente@example.com",
            "role": "customer",
            "provider": "password",
            "sessionVersion": 0,
        }
        self.codigo = "123456"
        self.registro = {
            "_id": "reset-1",
            "userId": self.user["_id"],
            "email": self.user["email"],
            "codeHash": hashlib.sha256(self.codigo.encode("utf-8")).hexdigest(),
            "expiresAt": datetime.now(timezone.utc) + timedelta(minutes=10),
            "attempts": 0,
        }
        self.db = MagicMock()
        self.db.__getitem__.side_effect = lambda name: {
            "usuarios": self.db.usuarios,
            "super-admins": self.db.admins,
            "recuperacion_contrasenas": self.db.tokens,
        }[name]
        self.db.usuarios.find_one.return_value = self.user
        self.db.admins.find_one.return_value = None
        self.db.usuarios.update_one.return_value.matched_count = 1
        self.db.tokens.find_one.return_value = self.registro

    @patch("backend.logica.autenticacion.settings.jwt_secret", "s" * 40)
    @patch("backend.logica.recuperacion_contrasena.hash_contrasena", return_value="hash-nuevo")
    def test_restablecer_contrasena_incrementa_version_y_revoca_jwt_anterior(self, _hash):
        token_anterior = crear_token(self.user, "movil")

        respuesta = restablecer_contrasena(
            self.db,
            self.user["email"],
            self.codigo,
            "NuevaClaveSegura123",
        )

        self.assertTrue(respuesta["success"])
        self.db.usuarios.update_one.assert_called_once()
        filtros, cambios = self.db.usuarios.update_one.call_args.args
        self.assertEqual(filtros["_id"], self.user["_id"])
        self.assertEqual(cambios["$set"]["passwordHash"], "hash-nuevo")
        self.assertEqual(cambios["$inc"]["sessionVersion"], 1)
        self.db.tokens.delete_one.assert_called_once_with({"_id": "reset-1"})

        # Simula el estado persistido tras la actualización atómica de MongoDB.
        self.user["sessionVersion"] = 1
        with self.assertRaises(HTTPException) as error:
            verificar_token(token_anterior, self.db, "movil")
        self.assertEqual(error.exception.status_code, 401)
        self.assertEqual(error.exception.detail, "SESSION_REVOKED")


if __name__ == "__main__":
    unittest.main()
