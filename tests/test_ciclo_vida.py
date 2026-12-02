import asyncio
import unittest

from backend.main import _cancelar_tarea


class LimpiezaTareasSegundoPlanoTest(unittest.IsolatedAsyncioTestCase):
    async def test_cancela_y_espera_la_finalizacion_de_la_tarea(self):
        finalizada = asyncio.Event()

        async def trabajador():
            try:
                await asyncio.Event().wait()
            finally:
                finalizada.set()

        tarea = asyncio.create_task(trabajador())
        await asyncio.sleep(0)

        await _cancelar_tarea(tarea)

        self.assertTrue(tarea.cancelled())
        self.assertTrue(finalizada.is_set())

    async def test_acepta_una_tarea_inexistente(self):
        await _cancelar_tarea(None)


if __name__ == "__main__":
    unittest.main()
