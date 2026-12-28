"""La copia del motor de documentos que usa Omega no se aparta en silencio de la de Alfa: corre en la bateria la prueba de Node
`ui/omega-copia.test.cjs`, que es la unica fuente de las diferencias admitidas."""
import os
import subprocess

AQUI = os.path.dirname(os.path.abspath(__file__))
# «-» en lugar de los JSON de los redactores: la carpeta temporal puede traer los de otra corrida u otro worktree, y la
# paridad de archivos no los necesita (el dibujo se compara con los de tests/fixtures/).
SIN_GENERADOS = ["-", "-", "-"]


def test_la_copia_de_omega_es_la_de_alfa_salvo_las_excepciones():
    r = subprocess.run(["node", os.path.join(AQUI, "ui", "omega-copia.test.cjs"), *SIN_GENERADOS],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-4000:]
