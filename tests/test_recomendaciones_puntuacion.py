import unittest
from collections import Counter
from datetime import datetime, timezone

from backend.logica.recomendaciones_puntuacion import (
    puntuar_y_seleccionar,
    reordenar_con_afinidad_individual,
)


class RecomendacionesPuntuacionTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.common = {
            "ventas": {},
            "likes_global": {},
            "saves_global": {},
            "shares_global": {},
            "views_global": {},
            "afinidad_categoria": Counter(),
            "precios_usuario": [],
            "vistos_comprados_recientes": set(),
            "user_id": "user-1",
            "visitor_id": None,
            "categoria": None,
            "limite": 1,
            "ahora": self.now,
        }

    def test_rechazo_explicito_de_producto_reduce_su_prioridad(self):
        products = [
            {"_id": "product-disliked", "category": "shoes"},
            {"_id": "product-neutral", "category": "shoes"},
        ]
        selected = puntuar_y_seleccionar(
            products=products,
            afinidad_producto={"product-disliked": -20.0},
            **self.common,
        )
        self.assertEqual(selected[0]["_id"], "product-neutral")

    def test_modelos_globales_no_anulan_rechazo_individual_del_producto(self):
        products = [
            {"_id": "product-neutral", "category": "shoes"},
            {"_id": "product-disliked", "category": "shoes"},
        ]
        selected = reordenar_con_afinidad_individual(
            products,
            afinidad_categoria={},
            afinidad_producto={"product-disliked": -20.0},
        )
        self.assertEqual(selected[0]["_id"], "product-neutral")

    def test_rechazo_de_categoria_reduce_prioridad_de_sus_productos(self):
        products = [
            {"_id": "product-avoided", "category": "formal"},
            {"_id": "product-neutral", "category": "casual"},
        ]
        selected = puntuar_y_seleccionar(
            products=products,
            afinidad_categoria=Counter({"formal": -20.0}),
            **{key: value for key, value in self.common.items()
               if key != "afinidad_categoria"},
        )
        self.assertEqual(selected[0]["_id"], "product-neutral")


    def test_acepta_ahora_naive_y_created_aware(self):
        product = {"_id": "product-1", "createdAt": self.now}
        selected = puntuar_y_seleccionar(
            products=[product],
            **{**self.common, "ahora": datetime.now()},
        )
        self.assertEqual(len(selected), 1)

    def test_acepta_ahora_aware_y_created_naive(self):
        product = {"_id": "product-1", "createdAt": datetime.now()}
        selected = puntuar_y_seleccionar(products=[product], **self.common)
        self.assertEqual(len(selected), 1)

    def test_acepta_ambas_fechas_naive(self):
        product = {"_id": "product-1", "createdAt": datetime.now()}
        selected = puntuar_y_seleccionar(
            products=[product],
            **{**self.common, "ahora": datetime.now()},
        )
        self.assertEqual(len(selected), 1)


    def test_producto_comprado_recientemente_sigue_apareciendo_en_ranking(self):
        purchased = {"_id": "product-purchased", "category": "shoes"}
        selected = puntuar_y_seleccionar(
            products=[purchased],
            **{
                **self.common,
                "vistos_comprados_recientes": {"product-purchased"},
            },
        )
        self.assertEqual([item["_id"] for item in selected], ["product-purchased"])


if __name__ == "__main__":
    unittest.main()
