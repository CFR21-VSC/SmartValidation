"""Lo cerrado no se edita ni gasta: en un proyecto cerrado los agentes (categoria GAMP manual, decision sobre una corrida,
clasificador, consentimiento, descripcion del sistema, lectura y aceptacion de Reedi) responden 409 proyecto_cerrado. La ficha del
sistema y el alta de manuales SIGUEN abiertas (decision del dueno: tras el cierre el cliente mantiene la ficha); esta prueba avisa
si alguien las cierra por error. server.py real en proceso aparte."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _permisos_helper import _con  # noqa: E402
from test_lector_rutas import alta, alta_en_ficha, nuevo, pedir, srv  # noqa: F401,E402

ID32 = "a" * 32
RUTAS = {
    "categoria": ("POST", "/agentes/categoria", {"categoria": "3", "motivo": "Cambio acordado con calidad.", "categoria_vigente_vista": None}),
    "decision": ("POST", f"/agentes/corridas/{ID32}/decision", {"decision": "rechazada", "motivo": "No corresponde al sistema."}),
    "clasificador": ("POST", "/agentes/clasificador-gamp", {}),
    "consentimiento": ("POST", "/agentes/consentimiento", {"version": "x"}),
    "descripcion": ("PUT", "/descripcion", {"descripcion_sistema": "Un sistema de prueba."}),
    "aceptar": ("POST", f"/lector/lecturas/{ID32}/aceptar-descripcion", {"afirmaciones": [], "texto": "t", "descripcion_vista_sha256": None, "reemplazar": False}),
    "proponer": ("POST", f"/lector/documentos/{ID32}/proponer-descripcion", {"paginas": [1]}),
}


def _cerrar(s, pid):
    con = _con(s.db_path)
    try:
        con.execute("UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
        con.commit()
    finally:
        con.close()


@pytest.mark.parametrize("nombre", sorted(RUTAS))
def test_un_proyecto_cerrado_rechaza_agentes_y_descripcion(srv, nombre):
    pid = nuevo(srv)
    _cerrar(srv, pid)
    metodo, ruta, cuerpo = RUTAS[nombre]
    r = pedir(srv, "adm_a", metodo, f"/api/projects/{pid}{ruta}", json=cuerpo)
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado" and r.json()["ok"] is False, (nombre, r.text)


def test_en_un_proyecto_abierto_esas_rutas_no_dan_proyecto_cerrado(srv):
    pid = nuevo(srv)
    for nombre, (metodo, ruta, cuerpo) in RUTAS.items():
        r = pedir(srv, "adm_a", metodo, f"/api/projects/{pid}{ruta}", json=cuerpo)
        assert (r.json() or {}).get("reason") != "proyecto_cerrado", (nombre, r.text)


def test_la_ficha_y_el_alta_de_manuales_siguen_abiertas_en_un_proyecto_cerrado(srv):
    pid = nuevo(srv)
    _cerrar(srv, pid)
    alta_en_ficha(srv, pid, "MAN-CERRADO")                      # guardar la ficha (200 dentro del helper)
    r = alta(srv, pid)
    assert r.status_code == 200 and r.json()["ok"] is True, r.text
