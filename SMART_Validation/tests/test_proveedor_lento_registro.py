"""El registro de llamadas de tests/_proveedor_lento.py no pierde lineas cuando varias llamadas entran a la vez (en Windows dos
aperturas en modo "a" simultaneas pisaban la misma posicion y la prueba de carreras de Postgres esperaba para siempre la segunda)."""
import os
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _proveedor_lento as PL  # noqa: E402


def test_llamadas_simultaneas_quedan_todas_anotadas():
    d = tempfile.mkdtemp(prefix="sv_pl_")
    perdidas = 0
    for k in range(300):
        ruta = os.path.join(d, f"e{k}")
        barrera = threading.Barrier(4)

        def entrar():
            barrera.wait()
            PL.anotar(ruta)
        hilos = [threading.Thread(target=entrar) for _ in range(4)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()
        if len(Path(ruta).read_text(encoding="utf-8").split()) != 4:
            perdidas += 1
    assert perdidas == 0, f"{perdidas} de 300 rondas perdieron lineas"
