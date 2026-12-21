"""Mapeador de procesos (Mapi) y tablero Excel contra PostgreSQL de verdad. Se saltea sin SV_PG_PRUEBA_URL.

Reusa la infraestructura de test_lector_carreras_postgres.py (base descartable en 127.0.0.1, servidor real por HTTP).
Proveedor SIMULADO (AGENTES_GUION): nunca se llama a la IA real. Datos inventados.
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import uuid
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import test_lector_carreras_postgres as base  # noqa: E402
from test_lector_carreras_postgres import SrvPg, disparar, sembrar, url_base, pg  # noqa: E402,F401  (fixtures)

pytestmark = base.pytestmark

if base.URL_PRUEBA:
    from test_mapeador_rutas import RESP, TEXTO1  # noqa: E402
    from agentes.proyecto import CONSENTIMIENTO_VERSION  # noqa: E402

ENV = {"AGENTES_HABILITADOS": "1", "MAPEADOR_HABILITADO": "1", "LECTOR_IA_POR_MIN": "1000", "AI_DAILY_LIMIT_PER_USER": "10000",
       "AI_DAILY_LIMIT": "10000", "AI_MONTHLY_LIMIT": "100000"}


def _servidor(url, extra=None, guion=None):
    d = tempfile.mkdtemp(prefix="sv_pgm_")
    ruta = os.path.join(d, "guion.json")
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(guion or [RESP, RESP, RESP], f)
    return SrvPg(url, d, extra={**ENV, "AGENTES_GUION": ruta, **(extra or {})}), d


def _proyecto(pg):
    pid = sembrar(pg)
    pg.execute("UPDATE projects SET ia_consent_usuario = 'dev', ia_consent_en = '2026-12-19T10:00:00+00:00', "
               "ia_consent_version = ? WHERE id = ?", (CONSENTIMIENTO_VERSION, pid))
    return pid


def _ruta(s, pid, resto=""):
    return f"{s.base}/api/projects/{pid}/mapeador" + resto


def _turno(s, pid, rev, texto=None):
    texto = TEXTO1 if texto is None else texto      # TEXTO1 solo se importa cuando hay base de prueba
    for _ in range(20):
        r = requests.post(_ruta(s, pid, "/turno"), json={"rev": rev, "turno_id": uuid.uuid4().hex, "texto": texto}, timeout=120)
        try:
            j = r.json()
        except ValueError:
            j = {}
        if r.status_code == 429 and j.get("reason") == "limite":     # limite global por IP del servidor: no cuenta como respuesta
            time.sleep(5)
            continue
        return r.status_code, j
    return r.status_code, j


def _post(s, pid, accion, cuerpo):
    r = requests.post(_ruta(s, pid, "/" + accion), json=cuerpo, timeout=60)
    assert r.status_code < 500, r.text
    return r


@pytest.fixture(scope="module")
def srv(url_base):
    s, d = _servidor(url_base)
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def test_arranque_crea_las_tablas_del_mapeador_y_siguen_las_del_levantamiento(srv, pg):
    for t in ("mapeador_revisiones", "mapeador_turnos", "mapeador_procesos", "mapeador_areas", "mapeador_procesos_lista",
              "lector_levantamientos", "lector_levantamiento_textos",
              "lector_levantamiento_decisiones"):
        assert pg.uno("SELECT to_regclass(?) AS t", (t,))["t"] == t


def test_mapeador_flujo_completo(srv, pg):
    pid = _proyecto(pg)
    r = requests.get(_ruta(srv, pid), timeout=60)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["rev"] == 0 and j["motor"]["habilitado"] and j["turno_en_curso"] is False
    # edicion manual
    r = _post(srv, pid, "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "Recibir la muestra"}]})
    assert r.status_code == 200 and r.json()["rev"] == 1, r.text
    mapa = r.json()["mapa"]
    paso = (mapa.get("pasos") or [{}])[0].get("id")
    assert paso
    r = _post(srv, pid, "editar", {"rev": 1, "operaciones": [{"op": "modificar_paso", "paso": paso, "campo": "quien", "valor": "Recepción"}]})
    assert r.status_code in (200, 422), r.text
    rev = requests.get(_ruta(srv, pid), timeout=60).json()["rev"]
    r = _post(srv, pid, "confirmar", {"rev": rev, "paso": paso, "accion": "campos"})
    assert r.status_code in (200, 422), r.text
    rev = requests.get(_ruta(srv, pid), timeout=60).json()["rev"]
    # conflicto de revision: 409 limpio
    r = _post(srv, pid, "editar", {"rev": rev + 5, "operaciones": [{"op": "agregar_paso", "valor": "x"}]})
    assert r.status_code == 409 and r.json()["reason"] == "conflicto_rev"
    # cerrar (puede estar bloqueado por huecos: 422) y reabrir
    r = _post(srv, pid, "cerrar", {"rev": rev})
    assert r.status_code in (200, 422), r.text
    if r.status_code == 200:
        r2 = _post(srv, pid, "reabrir", {"rev": r.json()["rev"]})
        assert r2.status_code == 200, r2.text
    # deshacer: sin turno previo -> 409 previsto
    rev = requests.get(_ruta(srv, pid), timeout=60).json()["rev"]
    r = _post(srv, pid, "deshacer", {"rev": rev})
    assert r.status_code == 409 and r.json()["reason"] == "nada_que_deshacer"
    # lecturas
    rv = requests.get(_ruta(srv, pid, "/revisiones"), timeout=60).json()
    assert rv["ok"] and len(rv["revisiones"]) >= 2
    assert requests.get(_ruta(srv, pid, "/contrato"), timeout=60).json()["ok"]
    for csv in ("/contrato.csv", "/tabla.csv"):
        c = requests.get(_ruta(srv, pid, csv), timeout=60)
        assert c.status_code == 200 and c.headers["Content-Type"].startswith("text/csv")


def test_turno_simulado_deja_su_costo_y_deshacer(srv, pg):
    pid = _proyecto(pg)
    e, j = _turno(srv, pid, 0)
    assert e == 200, j
    assert j["gasto"]["reservado_usd"] == 0 and j["gasto"]["gastado_usd"] >= 0
    fila = pg.uno("SELECT estado, costo_usd FROM mapeador_turnos WHERE project_id = ?", (pid,))
    assert fila["estado"] == "lista"
    assert float(j["gasto"]["gastado_usd"]) == pytest.approx(float(fila["costo_usd"]))
    m = requests.get(_ruta(srv, pid), timeout=60).json()
    assert m["rev"] == 1 and m["puede_deshacer"] is True
    assert float(m["motor"]["gastado_usd"]) == pytest.approx(float(fila["costo_usd"]))
    e, j = _turno(srv, pid, 1, texto="Segundo turno de prueba")
    assert e == 200, j
    r = _post(srv, pid, "deshacer", {"rev": 2})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("modo", ["libre", "puerta", "libre", "puerta"])
def test_dos_turnos_a_la_vez_pasa_uno(srv, url_base, pg, modo):
    pid = _proyecto(pg)
    res = disparar(srv, url_base, pid, [lambda: _turno(srv, pid, 0) for _ in range(2)], modo)
    assert all(e < 500 for e, _ in res), res
    assert sorted(e for e, _ in res) == [200, 409], res
    assert {j.get("reason") for e, j in res if e == 409} <= {"turno_en_curso", "conflicto_rev", "mapeador_ocupado"}
    assert pg.uno("SELECT COUNT(*) AS n FROM mapeador_revisiones WHERE project_id = ?", (pid,))["n"] == 1
    assert pg.uno("SELECT COUNT(*) AS n FROM mapeador_turnos WHERE project_id = ? AND estado = 'en_curso'", (pid,))["n"] == 0


def test_tope_justo_no_se_pasa(url_base, pg):
    s0, d0 = _servidor(url_base)
    try:
        pid0 = _proyecto(pg)
        techo = float(requests.get(_ruta(s0, pid0), timeout=60).json()["techo_usd"])
    finally:
        s0.stop()
        shutil.rmtree(d0, ignore_errors=True)
    tope = round(techo * 1.2, 6)
    s, d = _servidor(url_base, {"LECTOR_TOPE_USD_PROYECTO": str(tope)})
    try:
        for modo in ("libre", "puerta"):
            pid = _proyecto(pg)
            res = disparar(s, url_base, pid, [lambda: _turno(s, pid, 0) for _ in range(2)], modo)
            assert all(e < 500 for e, _ in res), res
            assert sorted(e for e, _ in res) == [200, 409], res
            g = pg.uno("SELECT COALESCE(SUM(costo_usd),0) AS g, COALESCE(SUM(CASE WHEN estado='en_curso' THEN reserva_usd ELSE 0 END),0) AS r "
                       "FROM mapeador_turnos WHERE project_id = ?", (pid,))
            assert float(g["g"]) + float(g["r"]) <= tope + 1e-9
    finally:
        s.stop()
        shutil.rmtree(d, ignore_errors=True)


def test_borrar_proyecto_con_mapa_no_deja_filas(srv, url_base, pg):
    pid = _proyecto(pg)
    e, j = _turno(srv, pid, 0)
    assert e == 200, j
    assert pg.uno("SELECT COUNT(*) AS n FROM mapeador_revisiones WHERE project_id = ?", (pid,))["n"] == 1
    assert pg.uno("SELECT COUNT(*) AS n FROM mapeador_procesos WHERE project_id = ?", (pid,))["n"] == 1          # el alias persiste PR1
    # borrar un proyecto es solo del superadministrador: segundo servidor, con auth real, sobre la misma base
    from _permisos_helper import _pbkdf2, PW_PRUEBA
    ahora = time.time()
    pg.execute("INSERT INTO users (id, username, display_name, password_hash, role, is_active, is_superadmin, pin_set, created_at, "
               "updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
               (uuid.uuid4().hex, "sa_pg", "Super", _pbkdf2(PW_PRUEBA), "admin", 1, 1, 1, ahora, ahora))
    s, d = _servidor(url_base, {"ALLOW_NO_AUTH": "false", "AUTH_SECRET_KEY": "p" * 40})
    try:
        se = requests.Session()
        r = se.post(f"{s.base}/auth/login", json={"username": "sa_pg", "password": PW_PRUEBA}, timeout=60)
        assert r.status_code == 200, r.text
        r = se.delete(f"{s.base}/api/projects/{pid}", timeout=60)
    finally:
        s.stop()
        shutil.rmtree(d, ignore_errors=True)
    assert r.status_code == 200, r.text
    for t in ("mapeador_revisiones", "mapeador_turnos", "mapeador_procesos", "mapeador_areas", "mapeador_procesos_lista"):
        assert pg.uno(f"SELECT COUNT(*) AS n FROM {t} WHERE project_id = ?", (pid,))["n"] == 0


def test_tablero_excel_emite_audita_y_verifica(srv, pg):
    pid = sembrar(pg)
    r = requests.get(f"{srv.base}/api/projects/{pid}/tablero-excel", timeout=120)
    assert r.status_code == 200, r.text[:300]
    assert r.content[:2] == b"PK"
    sha = hashlib.sha256(r.content).hexdigest()
    assert r.headers.get("X-Tablero-Sha256") == sha
    ev = pg.todos("SELECT detail FROM audit_events WHERE project_id = ? AND action = 'tablero_excel_emitido'", (pid,))
    assert len(ev) == 1
    v = requests.get(f"{srv.base}/api/projects/{pid}/tablero-excel/verificar", params={"sha256": r.headers["X-Tablero-Sha256"]}, timeout=60)
    assert v.status_code == 200 and v.json()["coincide"] is True, v.text
    v = requests.get(f"{srv.base}/api/projects/{pid}/tablero-excel/verificar", params={"sha256": "0" * 64}, timeout=60)
    assert v.status_code == 200 and v.json()["coincide"] is False
