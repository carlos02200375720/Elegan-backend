import unittest
from datetime import datetime

from fastapi import HTTPException

from backend.logica.usuario import (
    actualizar_usuario,
    actualizar_usuario_admin,
    obtener_usuario,
    obtener_usuario_admin,
)


class ColeccionFalsa:
    def __init__(self, documentos=None):
        self.documentos = [dict(item) for item in (documentos or [])]

    def find_one(self, filtro, proyeccion=None):
        for documento in self.documentos:
            coincide = True
            for campo, esperado in filtro.items():
                actual = documento.get(campo)
                if isinstance(esperado, dict) and "$ne" in esperado:
                    if actual == esperado["$ne"]:
                        coincide = False
                        break
                elif actual != esperado:
                    coincide = False
                    break
            if coincide:
                resultado = dict(documento)
                for campo, excluir in (proyeccion or {}).items():
                    if excluir == 0:
                        resultado.pop(campo, None)
                return resultado
        return None

    def update_one(self, filtro, actualizacion, upsert=False):
        documento = next(
            (
                item for item in self.documentos
                if all(
                    item.get(campo) != esperado.get("$ne")
                    if isinstance(esperado, dict) and "$ne" in esperado
                    else item.get(campo) == esperado
                    for campo, esperado in filtro.items()
                )
            ),
            None,
        )
        if documento is None:
            if not upsert:
                return type("Resultado", (), {"matched_count": 0})()
            documento = dict(filtro)
            documento.update(actualizacion.get("$setOnInsert", {}))
            self.documentos.append(documento)
        documento.update(actualizacion.get("$set", {}))
        return type("Resultado", (), {"matched_count": 1})()


class BaseDatosFalsa:
    def __init__(self):
        self.colecciones = {
            "usuarios": ColeccionFalsa([{
                "_id": "cliente-1",
                "name": "Cliente",
                "email": "cliente@elegan.do",
                "phone": "8091111111",
                "address": "Calle 1",
                "city": "Santo Domingo",
                "passwordHash": "secreto",
            }]),
            "super-admins": ColeccionFalsa([{
                "_id": "admin-1",
                "name": "Administrador",
                "email": "admin@elegan.do",
                "phone": "8092222222",
                "passwordHash": "secreto-admin",
                "role": "superadmin",
            }]),
        }

    def __getitem__(self, nombre):
        return self.colecciones[nombre]


class PerfilUsuarioBackendTest(unittest.TestCase):
    def setUp(self):
        self.db = BaseDatosFalsa()
        self.cliente = {"_id": "cliente-1", "name": "Cliente"}
        self.admin = {"_id": "admin-1", "name": "Administrador"}

    def test_get_cliente_devuelve_datos_de_perfil_sin_hash(self):
        resultado = obtener_usuario(self.db, self.cliente)
        perfil = resultado["item"]
        self.assertEqual(perfil["userId"], "cliente-1")
        self.assertEqual(perfil["displayName"], "Cliente")
        self.assertEqual(perfil["phone"], "8091111111")
        self.assertNotIn("passwordHash", perfil)

    def test_update_cliente_guarda_y_normaliza_datos(self):
        resultado = actualizar_usuario(
            self.db,
            self.cliente,
            {
                "name": "  Cliente Actualizado ",
                "email": "CLIENTE.NUEVO@ELEGAN.DO",
                "phone": "",
                "address": " Avenida Nueva ",
                "city": " Santiago ",
                "campoNoPermitido": "ignorar",
            },
        )
        perfil = resultado["item"]
        self.assertEqual(perfil["name"], "Cliente Actualizado")
        self.assertEqual(perfil["email"], "cliente.nuevo@elegan.do")
        self.assertEqual(perfil["phone"], "")
        self.assertEqual(perfil["address"], "Avenida Nueva")
        self.assertEqual(perfil["city"], "Santiago")
        self.assertIsInstance(perfil["updatedAt"], datetime)

    def test_update_cliente_rechaza_correo_duplicado(self):
        self.db["usuarios"].documentos.append({
            "_id": "cliente-2",
            "email": "ocupado@elegan.do",
        })
        with self.assertRaises(HTTPException) as error:
            actualizar_usuario(
                self.db,
                self.cliente,
                {"email": "OCUPADO@ELEGAN.DO"},
            )
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(error.exception.detail, "EMAIL_ALREADY_REGISTERED")

    def test_get_admin_devuelve_perfil_sin_credenciales(self):
        resultado = obtener_usuario_admin(self.db, self.admin)
        perfil = resultado["item"]
        self.assertEqual(perfil["id"], "admin-1")
        self.assertEqual(perfil["email"], "admin@elegan.do")
        self.assertNotIn("passwordHash", perfil)

    def test_update_admin_permite_limpiar_campos_opcionales(self):
        resultado = actualizar_usuario_admin(
            self.db,
            self.admin,
            {"phone": "", "address": "", "city": ""},
        )
        perfil = resultado["item"]
        self.assertEqual(perfil["phone"], "")
        self.assertEqual(perfil["address"], "")
        self.assertEqual(perfil["city"], "")


if __name__ == "__main__":
    unittest.main()
