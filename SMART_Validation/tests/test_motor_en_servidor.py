"""Motor de analisis dentro del servidor (sin subproceso, sin uvicorn, sin HTTP interno).

server.py real en un proceso aparte con base descartable. Cubre: rutas /api/analytics/* con la misma forma de
siempre, errores del motor como JSON claro, limite de tamano, bloqueo de coherencia al crear un documento nuevo
(PUT) y que un fallo del motor no impida guardar.
"""
import json
import re
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path

import pytest
import requests

from test_hallazgos_servidor import Srv, ROOT
from _fuentes_servidor import fuente_servidor


def _urs(ids, code="URS-001"):
    return {"type": "URS", "document": {"code": code, "titleEs": "Requisitos de la planilla", "version": "1.0"},
            "secciones": [{"id": "reqs", "tipo": "tabla", "filas": [[i, "Descripción de prueba"] for i in ids]}]}


def _poq(code="POQ-001"):
    return {"type": "POQ", "document": {"code": code, "titleEs": "Protocolo OQ", "version": "1.0"},
            "secciones": [{"id": "casos", "tcs": [{"tcId": "TC-OQ-001", "ursVinculados": ["URS-001"]}]}]}


@pytest.fixture(scope="module")
def srv():
    d = tempfile.mkdtemp(prefix="smart_validation_motor_")
    s = Srv(d, ALLOW_NO_AUTH="true")
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def _proyecto(s):
    r = requests.post(s.base + "/api/projects", json={"name": "Planilla " + uuid.uuid4().hex[:6]}, timeout=10)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _put(s, pid, tipo, contenido, code=None):
    u = f"{s.base}/api/projects/{pid}/documents/{tipo}" + (f"?code={code}" if code else "")
    return requests.put(u, json=contenido, timeout=30)


# ───────────────────────── sin subproceso ─────────────────────────

def test_el_servidor_ya_no_lanza_un_subproceso_ni_usa_el_puerto_8765():
    fuente = fuente_servidor()  # server.py + sv/**/*.py
    assert "uvicorn" not in fuente
    assert "8765" not in fuente
    assert "subprocess" not in fuente


def test_el_arranque_no_menciona_un_servicio_aparte(srv):
    salida = srv.output()
    assert "arrancando en 127.0.0.1:8765" not in salida
    assert "cargado dentro del servidor" in salida


# ───────────────────────── rutas /api/analytics/* ─────────────────────────

def test_salud(srv):
    r = requests.get(srv.base + "/api/analytics/health", timeout=10)
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_analyze_misma_forma_de_siempre(srv):
    cuerpo = {"projectId": "P1", "documents": {"urs": _urs(["URS-001", "URS-002"]), "poq": _poq()}}
    r = requests.post(srv.base + "/api/analytics/analyze", json=cuerpo, timeout=30)
    assert r.status_code == 200, r.text
    j = r.json()
    assert {"projectId", "status", "score", "traceability", "matrix", "gaps", "coherenceIssues", "blockingIssues",
            "cascadeIssues", "regMatrix", "executionGaps", "summary"} <= set(j)
    assert j["traceability"]["ursTotal"] == 2 and j["traceability"]["ursWithTC"] == 1


def test_coherence_pack_por_post(srv):
    cuerpo = {"projectId": "P1", "documents": {"URS": _urs(["URS-001"])}, "generatingFor": "RA"}
    r = requests.post(srv.base + "/api/analytics/coherence-pack", json=cuerpo, timeout=30)
    assert r.status_code == 200, r.text
    assert r.json()["idInventory"]["URS"]["existing"] == ["URS-001"]


def test_analyze_sin_documentos_es_422_en_castellano(srv):
    r = requests.post(srv.base + "/api/analytics/analyze", json={"projectId": "P1"}, timeout=10)
    assert r.status_code == 422 and r.json()["ok"] is False and "documents" in r.json()["error"]
    r = requests.post(srv.base + "/api/analytics/analyze", data="no es json", timeout=10,
                      headers={"Content-Type": "application/json"})
    assert r.status_code == 400


def test_ruta_inexistente_y_metodo_equivocado(srv):
    assert requests.get(srv.base + "/api/analytics/nada", timeout=10).status_code == 404
    assert requests.get(srv.base + "/api/analytics/analyze", timeout=10).status_code == 405


def test_un_documento_con_forma_rota_no_voltea_el_analisis_y_el_servidor_sigue(srv):
    # secciones que no es una lista: el motor saltea ese documento y contesta igual (antes era un 500).
    # La respuesta 500 ante una excepcion del motor la cubre
    # test_una_excepcion_inesperada_del_motor_no_sale_del_servidor.
    cuerpo = {"projectId": "P1", "documents": {"URS": {"secciones": "texto"}}, "generatingFor": "RA"}
    r = requests.post(srv.base + "/api/analytics/coherence-pack", json=cuerpo, timeout=30)
    assert r.status_code == 200, r.text
    assert r.json()["generatingFor"] == "RA"
    assert requests.get(srv.base + "/health", timeout=10).status_code == 200
    assert requests.get(srv.base + "/api/analytics/health", timeout=10).status_code == 200


def test_pedido_demasiado_grande_es_413(srv):
    grande = b'{"projectId":"P1","documents":{},"relleno":"' + b"a" * (21 * 1024 * 1024) + b'"}'
    r = requests.post(srv.base + "/api/analytics/analyze", data=grande, timeout=60,
                      headers={"Content-Type": "application/json"})
    assert r.status_code == 413 and r.json()["reason"] == "too_large"
    assert requests.get(srv.base + "/api/analytics/health", timeout=10).status_code == 200


# ───────────────────────── coherence-pack (GET) ─────────────────────────

def test_coherence_pack_get_usa_los_documentos_del_proyecto(srv):
    pid = _proyecto(srv)
    assert _put(srv, pid, "URS", _urs(["URS-001", "URS-002"])).status_code == 200
    r = requests.get(f"{srv.base}/api/projects/{pid}/coherence-pack?for=RA", timeout=30)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["ok"] is True and j["idInventory"]["URS"]["existing"] == ["URS-001", "URS-002"]
    assert j["generatingFor"] == "RA"


# ───────────────────────── bloqueo al crear un documento nuevo ─────────────────────────

def test_crear_documento_nuevo_con_bloqueos_responde_409_y_no_guarda(srv):
    pid = _proyecto(srv)
    # el URS ya tiene un identificador mal formado (viene de antes, por ejemplo de una importacion)
    assert _put(srv, pid, "URS", _urs(["URS-001", "URS-1"])).status_code == 200      # actualizar/crear URS: no hay pack previo que bloquee
    r = _put(srv, pid, "RA", {"type": "RA", "document": {"code": "RA-001", "titleEs": "Riesgos", "version": "1.0"},
                              "secciones": []})
    assert r.status_code == 409, r.text
    j = r.json()
    assert j["ok"] is False and j["reason"] == "bloqueos_de_coherencia"
    assert j["blockingIssues"] and j["blockingIssues"][0]["tipo"] == "id_mal_formado"
    assert j["blockingIssues"][0]["valor"] == "URS-1"
    assert j["error"] and "RA" in j["error"]
    lista = requests.get(f"{srv.base}/api/projects/{pid}/documents", timeout=10).json()["documents"]
    assert [d["doc_type"] for d in lista] == ["URS"]            # el RA no se guardo


def test_el_bloqueo_no_se_confunde_con_el_conflicto_de_version(srv):
    pid = _proyecto(srv)
    assert _put(srv, pid, "URS", _urs(["URS-001", "URS-1"])).status_code == 200
    r = _put(srv, pid, "RA", {"type": "RA", "document": {"code": "RA-001", "titleEs": "R", "version": "1.0"},
                              "secciones": []})
    assert r.status_code == 409 and r.json()["reason"] != "conflict"
    assert "current_rev" not in r.json()


def test_actualizar_un_documento_existente_no_se_bloquea(srv):
    pid = _proyecto(srv)
    assert _put(srv, pid, "URS", _urs(["URS-001", "URS-1"])).status_code == 200
    r = _put(srv, pid, "URS", _urs(["URS-001", "URS-002"]), code="URS-001")        # corrige el problema
    assert r.status_code == 200, r.text
    # y con el problema corregido, ahora si se puede crear el siguiente
    assert _put(srv, pid, "RA", {"type": "RA", "document": {"code": "RA-001", "titleEs": "R", "version": "1.0"},
                                 "secciones": []}).status_code == 200


def test_otro_documento_del_mismo_tipo_no_se_bloquea(srv):
    """Solo se frena la creacion de un TIPO que todavia no existe; un segundo modulo del mismo tipo sigue como hoy."""
    pid = _proyecto(srv)
    assert _put(srv, pid, "PIQ", {"type": "PIQ", "document": {"code": "PIQ-MOD01", "titleEs": "a", "version": "1.0"},
                                  "secciones": []}, code="PIQ-MOD01").status_code == 200
    assert _put(srv, pid, "URS", _urs(["URS-001", "URS-1"])).status_code == 200
    r = _put(srv, pid, "PIQ", {"type": "PIQ", "document": {"code": "PIQ-MOD02", "titleEs": "b", "version": "1.0"},
                               "secciones": []}, code="PIQ-MOD02")
    assert r.status_code == 200, r.text


def test_crear_el_primer_documento_de_un_proyecto_vacio_no_se_bloquea(srv):
    pid = _proyecto(srv)
    assert _put(srv, pid, "URS", _urs(["URS-001"])).status_code == 200


def test_si_el_motor_falla_se_guarda_igual(srv):
    """Un fallo del motor al calcular el pack no puede impedir trabajar: se guarda y queda registrado."""
    pid = _proyecto(srv)
    # un documento que hace reventar al motor por dentro (secciones que no es una lista)
    raro = {"type": "RA", "document": {"code": "RA-001", "titleEs": "Riesgos", "version": "1.0"},
            "secciones": "texto"}
    assert _put(srv, pid, "RA", raro).status_code == 200
    r = _put(srv, pid, "URS", _urs(["URS-001"]))
    assert r.status_code == 200, r.text
    assert "motor" in srv.output().lower()                      # el fallo quedo registrado
    assert requests.get(f"{srv.base}/health", timeout=10).status_code == 200


# ───────────────────────── tiempo maximo del motor (unidad) ─────────────────────────

@pytest.fixture()
def srvmod():
    import server
    return server


def test_el_motor_que_se_cuelga_no_cuelga_la_peticion(srvmod, monkeypatch):
    class Lento:
        @staticmethod
        def responder(metodo, ruta, cuerpo):
            time.sleep(3)
            return 200, {"status": "ok"}

    monkeypatch.setattr(srvmod, "_cargar_motor", lambda: Lento)
    t0 = time.time()
    estado, cuerpo = srvmod._llamar_motor("POST", "/analyze", {}, timeout=0.3)
    assert time.time() - t0 < 2
    assert estado == 504 and cuerpo["ok"] is False and "tardó" in cuerpo["error"]


def test_motor_ausente_es_503_claro(srvmod, monkeypatch):
    monkeypatch.setattr(srvmod, "_cargar_motor", lambda: None)
    estado, cuerpo = srvmod._llamar_motor("GET", "/health", None)
    assert estado == 503 and cuerpo["ok"] is False and "motor" in cuerpo["error"].lower()


def test_una_excepcion_inesperada_del_motor_no_sale_del_servidor(srvmod, monkeypatch, capsys):
    class Roto:
        @staticmethod
        def responder(metodo, ruta, cuerpo):
            raise RuntimeError("dato-privado")

    monkeypatch.setattr(srvmod, "_cargar_motor", lambda: Roto)
    estado, cuerpo = srvmod._llamar_motor("POST", "/analyze", {})
    assert estado == 500 and "dato-privado" not in json.dumps(cuerpo)
    assert "dato-privado" not in capsys.readouterr().err
