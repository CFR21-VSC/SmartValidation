"""Rutas del redactor del VP (las genericas /redactor/VP/...): precondiciones, recorrido hasta guardar e interruptor. Servidor real en
procesos aparte con base descartable y proveedor SIMULADO (AGENTES_GUION): sin red ni clave real. Datos inventados."""
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _redactor_helper import sembrar_documento, sembrar_hlra  # noqa: E402
from _vp_helper import hlra_ejemplo, salida_vp  # noqa: E402
from test_lector_rutas import auditoria, nuevo, pedir, sql  # noqa: E402
from test_redactor_urs_rutas import _fixture  # noqa: E402

CANARIO = "Persona Canario Siete"


def rv(pid, resto):
    return f"/api/projects/{pid}/redactor/VP/{resto}"


@pytest.fixture(scope="module")
def srv():
    yield from _fixture([salida_vp()], REDACTORES_HABILITADOS="VP")


@pytest.fixture(scope="module")
def srv_sin_lista():
    yield from _fixture([salida_vp()])


def listo(s, hlra=True):
    pid = nuevo(s)
    sembrar_hlra(s, pid, gampi=False, levantamiento=False)
    if hlra:
        sembrar_documento(s, pid, "HLRA", hlra_ejemplo())
    return pid


def esperar(s, pid, tid, plazo=40):
    fin = time.time() + plazo
    while time.time() < fin:
        t = pedir(s, "adm_a", "GET", rv(pid, f"trabajos/{tid}")).json()["trabajo"]
        if t["estado"] in ("listo", "parcial", "tope", "error", "cancelado"):
            return t
        time.sleep(0.2)
    raise AssertionError("el trabajo no termino a tiempo")


def post(s, pid, resto, cuerpo):
    return pedir(s, "adm_a", "POST", rv(pid, resto), json=cuerpo)


def test_apagado_sin_lista(srv_sin_lista):
    pid = listo(srv_sin_lista)
    r = post(srv_sin_lista, pid, "estimar", {"modo": "nuevo"})
    assert r.status_code >= 400 and "no_habilitado" in r.json()["reason"], r.text


def test_sin_hlra_dice_que_falta(srv):
    pid = listo(srv, hlra=False)
    p = pedir(srv, "adm_a", "GET", rv(pid, "precondiciones")).json()
    assert p["listo"] is False and "hlra_faltante" in p["faltantes"]


def test_recorrido_completo(srv):
    pid = listo(srv)
    p = pedir(srv, "adm_a", "GET", rv(pid, "precondiciones")).json()
    assert p["listo"] is True, p
    assert [c["nombre"] for c in p["campos_documento"]] == ["tipo_validacion"]
    e = post(srv, pid, "estimar", {"modo": "nuevo"})
    assert e.status_code == 200, e.text
    c = post(srv, pid, "trabajos", {"modo": "nuevo", "confirmo_maximo_usd": e.json()["maximo_usd"]})
    assert c.status_code == 202, c.text
    tid = c.json()["trabajo"]["id"]
    t = esperar(srv, pid, tid)
    assert t["estado"] == "listo", t
    pr = pedir(srv, "adm_a", "GET", rv(pid, f"trabajos/{tid}/propuesta?limite=100")).json()
    filas = pr["filas"]
    assert {"proposito", "alcance_incluido", "alcance_excluido", "estrategia", "responsable", "cronograma"} == {f["clase"] for f in filas}
    fila = next(f for f in filas if f["clase"] == "responsable" and f["campos"]["nombre"] == "")
    r = post(srv, pid, f"trabajos/{tid}/revision",
             {"ids": [fila["id"]], "decision": "editar", "texto": fila["texto"], "campos": {"nombre": CANARIO}})
    assert r.status_code == 200, r.text
    resto = [f["id"] for f in filas if f["id"] != fila["id"]]
    assert post(srv, pid, f"trabajos/{tid}/revision", {"ids": resto, "decision": "aceptar"}).status_code == 200
    sin = post(srv, pid, f"trabajos/{tid}/guardar", {"confirmo_total": len(filas)})
    assert sin.status_code == 409 and sin.json()["reason"] == "faltan_confirmaciones", sin.text
    assert post(srv, pid, f"trabajos/{tid}/confirmaciones", {"valores": {"tipo_validacion": "Prospectiva"}}).status_code == 200
    g = post(srv, pid, f"trabajos/{tid}/guardar", {"confirmo_total": len(filas)})
    assert g.status_code == 200, g.text
    assert g.json()["documento"]["creado"] is True and not g.json()["ids"]
    doc = json.loads(sql(srv, "SELECT json_data FROM documents WHERE project_id = ? AND doc_type = 'VP'", (pid,))[0]["json_data"])
    t = json.dumps(doc, ensure_ascii=False)
    assert doc["type"] == "VP" and CANARIO in t and "Pendiente de definir" in t
    assert CANARIO not in json.dumps(auditoria(srv, pid), ensure_ascii=False, default=str)
    otra = post(srv, pid, "estimar", {"modo": "nuevo"})
    assert otra.status_code >= 400, otra.text
