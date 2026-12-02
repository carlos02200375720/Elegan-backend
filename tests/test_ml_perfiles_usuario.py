import hashlib
import unittest

from backend.logica.ml_perfiles_usuario import obtener_senales_interes


class _Cursor:
    def sort(self, *_args, **_kwargs):
        return self

    def limit(self, *_args, **_kwargs):
        return self

    def __iter__(self):
        return iter([])


class _Collection:
    def __init__(self, linked_user=None):
        self.linked_user = linked_user
        self.last_filter = None

    def find_one(self, *_args, **_kwargs):
        if self.linked_user is None:
            return None
        return {"userId": self.linked_user}

    def find(self, filtro, *_args, **_kwargs):
        self.last_filter = filtro
        return _Cursor()


class _Database:
    def __init__(self, linked_user):
        self.links = _Collection(linked_user)
        self.signals = _Collection()

    def __getitem__(self, name):
        return {
            "learning_identity_links": self.links,
            "ml_user_interest_signals": self.signals,
        }[name]


class PerfilesMLIdentityTest(unittest.TestCase):
    def test_no_mezcla_visitante_vinculado_a_otra_cuenta(self):
        visitor_id = "visitor-123456"
        db = _Database(linked_user="user-a")

        obtener_senales_interes(db, user_id="user-b", visitor_id=visitor_id)

        identities = db.signals.last_filter["identityHash"]["$in"]
        user_hash = hashlib.sha256(b"u:user-b").hexdigest()
        visitor_hash = hashlib.sha256(visitor_id.encode("utf-8")).hexdigest()
        linked_visitor_profile = hashlib.sha256(
            ("v:" + visitor_hash).encode("utf-8")
        ).hexdigest()

        self.assertEqual(identities, [user_hash])
        self.assertNotIn(linked_visitor_profile, identities)

    def test_cuenta_correcta_conserva_su_historial_invitado_previo(self):
        visitor_id = "visitor-123456"
        db = _Database(linked_user="user-a")

        obtener_senales_interes(db, user_id="user-a", visitor_id=visitor_id)

        identities = db.signals.last_filter["identityHash"]["$in"]
        user_hash = hashlib.sha256(b"u:user-a").hexdigest()
        visitor_hash = hashlib.sha256(visitor_id.encode("utf-8")).hexdigest()
        linked_visitor_profile = hashlib.sha256(
            ("v:" + visitor_hash).encode("utf-8")
        ).hexdigest()

        self.assertEqual(identities, [user_hash, linked_visitor_profile])


if __name__ == "__main__":
    unittest.main()
