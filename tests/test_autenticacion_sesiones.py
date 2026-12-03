import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import jwt
from fastapi import HTTPException

from backend.logica.autenticacion import (
    crear_token,
    invalidar_sesiones_usuario,
    verificar_token,
)


class TestVersionadoSesiones(unittest.TestCase):
    def setUp(self):
        self.user = {
            "_id": "customer-1",
            "email": "cliente@example.com",
            "role": "customer",
            "sessionVersion": 0,
        }
        self.db = MagicMock()
        self.db.__getitem__.side_effect = lambda name: {
            "usuarios": self.db.usuarios,
            "super-admins": self.db.admins,
        }[name]
        self.db.usuarios.find_one.return_value = self.user
        self.db.admins.find_one.return_value = None
        self.db.usuarios.update_one.return_value.matched_count = 1

    @patch("backend.logica.autenticacion.settings.jwt_secret", "s" * 40)
    def test_token_emitido_contiene_version_de_sesion(self):
        token = crear_token(self.user, "movil")
        payload = jwt.decode(
            token,
            "s" * 40,
            algorithms=["HS256"],
            audience="elegan-android",
            issuer="elegan-movil-api",
        )
        self.assertEqual(payload["sv"], 0)

    @patch("backend.logica.autenticacion.settings.jwt_secret", "s" * 40)
    def test_token_antiguo_sin_version_sigue_siendo_compatible(self):
        now = datetime.now(timezone.utc)
        token = jwt.encode(
            {
                "sub": self.user["_id"],
                "role": self.user["role"],
                "iss": "elegan-movil-api",
                "aud": "elegan-android",
                "iat": now,
                "exp": now.replace(year=now.year + 1),
            },
            "s" * 40,
            algorithm="HS256",
        )
        self.assertEqual(verificar_token(token, self.db, "movil"), self.user)

    @patch("backend.logica.autenticacion.settings.jwt_secret", "s" * 40)
    def test_cierre_incrementa_version_y_rechaza_token_anterior(self):
        token = crear_token(self.user, "movil")
        invalidar_sesiones_usuario(self.db, self.user)
        self.db.usuarios.update_one.assert_called_once()
        self.user["sessionVersion"] = 1
        with self.assertRaises(HTTPException) as error:
            verificar_token(token, self.db, "movil")
        self.assertEqual(error.exception.detail, "SESSION_REVOKED")

    def test_usuario_administrador_actualiza_coleccion_correcta(self):
        admin = {"_id": "admin-1", "role": "superadmin"}
        self.db.admins.update_one.return_value.matched_count = 1
        invalidar_sesiones_usuario(self.db, admin)
        self.db.admins.update_one.assert_called_once()
        self.db.usuarios.update_one.assert_not_called()


if __name__ == "__main__":
    unittest.main()
