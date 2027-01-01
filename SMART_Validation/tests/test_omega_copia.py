"""La copia del motor de documentos que usa Omega no se aparta en silencio de la de Alfa: corre en la bateria la prueba de Node
`ui/omega-copia.test.cjs`, que es la unica fuente de las diferencias admitidas. El VP, el RA y el IRA armados por los redactores se generan
aca, en la carpeta propia de la corrida, y se dibujan con los dos motores (tambien `ui/vp-generado.test.cjs`, `ui/ra-generado.test.cjs` y
`ui/ira-generado.test.cjs`)."""
import os
import subprocess
import sys

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

import test_redactor_ira_documento as tira  # noqa: E402
import test_redactor_ra_documento as tra  # noqa: E402
import test_redactor_vp as tvp  # noqa: E402

# «-» en lugar de los JSON de URS, HLRA y FRS: la carpeta temporal puede traer los de otra corrida u otro worktree, y la
# paridad de archivos no los necesita (el dibujo se compara con los de tests/fixtures/).
SIN_GENERADOS = ["-", "-", "-"]


def node(prueba, *args):
    r = subprocess.run(["node", os.path.join(AQUI, "ui", prueba), *args],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-4000:]
    return r.stdout


def test_la_copia_de_omega_es_la_de_alfa_salvo_las_excepciones(tmp_path):
    vp, ra, ira = str(tmp_path / "vp.json"), str(tmp_path / "ra.json"), str(tmp_path / "ira.json")
    tvp.escribir_generado(vp)
    tra.escribir_generado(ra)
    tira.escribir_generado(ira)
    salida = node("omega-copia.test.cjs", *SIN_GENERADOS, vp, ra, ira)
    for caso in ("vp:gamp4", "vp:gamp3", "ra:ra", "ira:ira", "ira:ira_probada"):
        assert f"OK   render de Omega igual al de Alfa: {caso}" in salida, caso
    node("vp-generado.test.cjs", vp)
    node("ra-generado.test.cjs", ra)
    node("ira-generado.test.cjs", ira)
