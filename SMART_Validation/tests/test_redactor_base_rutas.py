"""Rutas genericas /redactor/{TIPO}/...: el alias redactor-urs es exacto; el tipo sale del trabajo; interruptor por lista.

Reutiliza los servidores y ayudas de test_redactor_urs_rutas (proveedor simulado, base descartable)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_redactor_urs_rutas import (_fixture, GUION_OK, esperar, n_trabajos, proyecto_listo, srv, srv_apagado, ruta,  # noqa: F401
                                     pedir, sql)
import pytest


def rg(pid, tipo, resto):
    return f"/api/projects/{pid}/redactor/{tipo}/{resto}"


@pytest.fixture(scope="module")
def srv_lista():
    yield from _fixture(GUION_OK, REDACTORES_HABILITADOS="URS", REDACTOR_URS_HABILITADO="0")


@pytest.fixture(scope="module")
def srv_nada():
    yield from _fixture(GUION_OK, REDACTORES_HABILITADOS="NINGUNO")


def test_la_ruta_generica_de_urs_responde_igual_que_el_alias(srv):
    pid = proyecto_listo(srv)
    a = pedir(srv, "adm_a", "POST", ruta(pid, "estimar"), json={"modo": "agregar"})
    b = pedir(srv, "adm_a", "POST", rg(pid, "URS", "estimar"), json={"modo": "agregar"})
    assert a.status_code == b.status_code == 200
    ja, jb = a.json(), b.json()
    for k in ("tandas", "estimado_usd", "maximo_usd", "plan", "urs"):
        assert ja[k] == jb[k]
    pa = pedir(srv, "adm_a", "GET", ruta(pid, "precondiciones")).json()
    pb = pedir(srv, "adm_a", "GET", rg(pid, "URS", "precondiciones")).json()
    assert pa["listo"] == pb["listo"] and pa["faltantes"] == pb["faltantes"] and pb["tipo"] == "URS"


def test_tipo_fuera_de_la_lista_cerrada_no_existe(srv):
    pid = proyecto_listo(srv)
    r = pedir(srv, "adm_a", "GET", rg(pid, "XYZ", "precondiciones"))
    assert r.status_code == 404


def test_tipo_sin_perfil_registrado_404_y_no_gasta(srv):
    pid = proyecto_listo(srv)
    r = pedir(srv, "adm_a", "POST", rg(pid, "FRS", "estimar"), json={"modo": "nuevo"})
    assert r.status_code == 404 and r.json()["reason"] == "tipo_no_disponible" and n_trabajos(srv, pid) == 0


def test_el_tipo_sale_del_trabajo_y_no_de_la_ruta(srv):
    pid = proyecto_listo(srv)
    e = pedir(srv, "adm_a", "POST", ruta(pid, "estimar"), json={"modo": "agregar"}).json()
    c = pedir(srv, "adm_a", "POST", ruta(pid, "trabajos"), json={"modo": "agregar", "confirmo_maximo_usd": e["maximo_usd"]})
    assert c.status_code == 202
    tid = c.json()["trabajo"]["id"]
    esperar(srv, pid, tid)
    assert sql(srv, "SELECT tipo FROM redactor_trabajos WHERE id = ?", (tid,))[0]["tipo"] == "URS"
    r = pedir(srv, "adm_a", "GET", rg(pid, "FRS", f"trabajos/{tid}"))
    assert r.status_code in (404, 409)
    assert pedir(srv, "adm_a", "GET", rg(pid, "URS", f"trabajos/{tid}")).json()["trabajo"]["tipo"] == "URS"


def test_la_lista_manda_sobre_la_variable_vieja(srv_lista):
    pid = proyecto_listo(srv_lista)
    assert pedir(srv_lista, "adm_a", "POST", rg(pid, "URS", "estimar"), json={"modo": "agregar"}).status_code == 200
    assert pedir(srv_lista, "adm_a", "POST", ruta(pid, "estimar"), json={"modo": "agregar"}).status_code == 200


def test_ninguno_apaga_todo_sin_gastar(srv_nada):
    pid = proyecto_listo(srv_nada)
    r = pedir(srv_nada, "adm_a", "POST", rg(pid, "URS", "trabajos"), json={"modo": "agregar", "confirmo_maximo_usd": 1.0})
    assert r.status_code == 503 and r.json()["reason"] == "redactor_urs_no_habilitado" and n_trabajos(srv_nada, pid) == 0
    assert pedir(srv_nada, "adm_a", "GET", f"/api/projects/{pid}/redactor/estado").status_code == 503


def test_estado_por_documento(srv):
    pid = proyecto_listo(srv)
    r = pedir(srv, "adm_a", "GET", f"/api/projects/{pid}/redactor/estado")
    assert r.status_code == 200
    docs = {d["tipo"]: d for d in r.json()["documentos"]}
    assert docs["URS"]["habilitado"] is True and docs["URS"]["listo"] is True and docs["URS"]["trabajo"] is None
    assert set(docs["URS"]["aplica"]) >= {"valor"}


def test_permisos_por_rol(srv):
    pid = proyecto_listo(srv)
    assert pedir(srv, "aud_a", "POST", rg(pid, "URS", "estimar"), json={"modo": "agregar"}).status_code == 403
    assert pedir(srv, "ana_a", "POST", rg(pid, "URS", "estimar"), json={"modo": "agregar"}).status_code in (200, 403)
    assert pedir(srv, "aud_a", "GET", rg(pid, "URS", "trabajos")).status_code in (200, 403)


def test_cuerpo_con_claves_de_mas_400_sin_eco(srv):
    pid = proyecto_listo(srv)
    r = pedir(srv, "adm_a", "POST", rg(pid, "URS", "estimar"), json={"modo": "agregar", "extra": "CANARIO-ECO-9"})
    assert r.status_code == 400 and "CANARIO-ECO-9" not in r.text
