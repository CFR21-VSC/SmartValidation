"""Sincronizacion de la identidad del proyecto con Firmas (PUT /bridge/projects/{id}) apenas cambia en el gestor:
creacion, importacion, guardado de datos, cliente/logo, marca blanca e involucrados. No bloqueante, con un reintento,
sin cambiar nunca la respuesta al usuario y sin dispararse si el puente no esta configurado.
server.py real con base descartable + Firmas simulado (stub HTTP que registra los PUT). Datos sinteticos."""
import json
import shutil
import tempfile
import threading
import time

import pytest
import requests

from _permisos_helper import cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario
from test_hallazgos_servidor import Srv
from test_people_book import BRIDGE_KEY
from test_personal import Firmas

SECRET = "s" * 40
P1 = "proj_1900000301_aaaaaa"
P_SNAP = "proj_1900000302_bbbbbb"
LOGO = "data:image/png;base64,iVBORw0KGgo="
RE_PUT = r"^/bridge/projects/([^/]+)$"


@pytest.fixture(scope="module")
def ent():
    d = tempfile.mkdtemp(prefix="sv_sync_proyecto_")
    f = Firmas()
    s = Srv(d, AUTH_SECRET_KEY=SECRET, FIRMAS_BASE_URL=f.url, BRIDGE_API_KEY=BRIDGE_KEY)
    sembrar_usuario(s.db_path, "adm_a", "admin")
    sembrar_proyecto(s.db_path, P1, "Proyecto Uno", creado_por="adm_a")
    dar_acceso(s.db_path, "adm_a", P1)
    yield s, f
    s.stop()
    f.srv.shutdown()
    shutil.rmtree(d, ignore_errors=True)


def ses(s):
    se = requests.Session()
    se.cookies.update(cookie_para(s.db_path, SECRET, "adm_a"))
    return se


def _puts_de(f, pid):
    return [c for p, c in list(f.puts) if p == f"/bridge/projects/{pid}"]


def _esperar(f, pid, n, timeout=8):
    t = time.time() + timeout
    while time.time() < t:
        if len(_puts_de(f, pid)) >= n:
            return _puts_de(f, pid)
        time.sleep(0.05)
    return _puts_de(f, pid)


def test_crear_proyecto_manda_nombre_remitente_e_identidad(ent):
    s, f = ent
    f.reset()
    r = ses(s).post(f"{s.base}/api/projects", json={"name": "Alta Sintetica", "system_name": "Sistema Alta",
                                                     "cliente": "Cliente Alta"}, timeout=15)
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    cuerpos = _esperar(f, pid, 1)
    assert len(cuerpos) == 1
    c = cuerpos[0]
    assert c["display_name"] == "Alta Sintetica" and c["sender_username"] == "adm_a"
    assert c["project"]["name"] == "Alta Sintetica" and c["project"]["system_name"] == "Sistema Alta"
    assert c["branding"] == {"name": "Cliente Alta", "logo": None}


def test_branding_manda_cliente_y_logo(ent):
    s, f = ent
    f.reset()
    r = ses(s).post(f"{s.base}/api/projects/{P1}/branding", json={"cliente": "Cliente Nuevo", "partner_logo": LOGO}, timeout=15)
    assert r.status_code == 200, r.text
    c = _esperar(f, P1, 1)[-1]
    assert c["branding"] == {"name": "Cliente Nuevo", "logo": LOGO}
    assert c["display_name"] == "Proyecto Uno"


def test_marca_blanca_manda_bandera_y_nombre(ent):
    s, f = ent
    f.reset()
    r = ses(s).post(f"{s.base}/api/projects/{P1}/marca-blanca",
                    json={"marca_blanca": True, "marca_blanca_nombre": "Laboratorio de Muestra"}, timeout=15)
    assert r.status_code == 200, r.text
    c = _esperar(f, P1, 1)[-1]
    assert c["project"]["marca_blanca"] is True and c["project"]["marca_blanca_nombre"] == "Laboratorio de Muestra"


def test_involucrados_manda_solo_nombre_y_rol(ent):
    s, f = ent
    f.reset()
    r = ses(s).post(f"{s.base}/api/projects/{P1}/involucrados",
                    json={"involucrados": [{"nombre": "Ana Demo", "rol": "QA"}]}, timeout=15)
    assert r.status_code == 200, r.text
    c = _esperar(f, P1, 1)[-1]
    assert c["project"]["involucrados"] == [{"nombre": "Ana Demo", "rol": "QA"}]


def test_guardado_del_snapshot_sincroniza_solo_si_cambian_nombre_codigo_o_sistema(ent):
    s, f = ent
    f.reset()
    snap = {"systemInfo": {"systemName": "Sis A", "codigoSistema": "ABC-SIS-001"}, "tests": [], "groups": [], "protocols": []}
    url = f"{s.base}/api/projects/{P_SNAP}/snapshot"
    r = ses(s).post(url, json={"snapshot": snap, "projectName": "Nombre A", "baseRev": 0}, timeout=15)
    assert r.status_code == 200, r.text
    assert len(_esperar(f, P_SNAP, 1)) == 1                       # proyecto nuevo
    c = _puts_de(f, P_SNAP)[0]
    assert c["project"]["code"] == "ABC-SIS-001" and c["project"]["system_name"] == "Sis A"
    rev = r.json().get("rev") or r.json().get("updated_at")
    # mismo dato, solo cambia una prueba: no se sincroniza
    snap2 = dict(snap, tests=[{"id": "t1", "name": "uno"}])
    r2 = ses(s).post(url, json={"snapshot": snap2, "projectName": "Nombre A", "baseRev": rev}, timeout=15)
    assert r2.status_code == 200, r2.text
    time.sleep(0.8)
    assert len(_puts_de(f, P_SNAP)) == 1
    # cambia el nombre y el sistema: se sincroniza
    rev = r2.json().get("rev") or r2.json().get("updated_at")
    snap3 = dict(snap2, systemInfo={"systemName": "Sis B", "codigoSistema": "ABC-SIS-001"})
    r3 = ses(s).post(url, json={"snapshot": snap3, "projectName": "Nombre B", "baseRev": rev}, timeout=15)
    assert r3.status_code == 200, r3.text
    cuerpos = _esperar(f, P_SNAP, 2)
    assert len(cuerpos) == 2 and cuerpos[1]["display_name"] == "Nombre B" and cuerpos[1]["project"]["system_name"] == "Sis B"


def test_delta_que_cambia_el_codigo_sincroniza(ent):
    s, f = ent
    pid = "proj_1900000303_cccccc"
    url = f"{s.base}/api/projects/{pid}/snapshot"
    snap = {"systemInfo": {"systemName": "Sis D", "codigoSistema": "ABC-SIS-001"}, "tests": [], "groups": [], "protocols": []}
    r = ses(s).post(url, json={"snapshot": snap, "projectName": "Nombre D", "baseRev": 0}, timeout=15)
    assert r.status_code == 200, r.text
    assert len(_esperar(f, pid, 1)) == 1
    rev = r.json().get("rev") or r.json().get("updated_at")
    d = ses(s).post(url + "/delta", json={"baseRev": rev, "changes": {"meta": {"systemInfo": {
        "systemName": "Sis D", "codigoSistema": "XYZ-SIS-002"}}}}, timeout=15)
    assert d.status_code == 200, d.text
    cuerpos = _esperar(f, pid, 2)
    assert len(cuerpos) == 2 and cuerpos[1]["project"]["code"] == "XYZ-SIS-002"
    # un delta que no toca el codigo no sincroniza
    n = len(_puts_de(f, pid))
    d2 = ses(s).post(url + "/delta", json={"baseRev": d.json()["rev"], "changes": {"tests": {"upsert": [{"id": "t9", "name": "n"}], "remove": []}}}, timeout=15)
    assert d2.status_code == 200, d2.text
    time.sleep(0.8)
    assert len(_puts_de(f, pid)) == n


def test_importar_proyecto_sincroniza(ent):
    s, f = ent
    f.reset()
    bundle = {"schemaVersion": "2.0", "project": {"name": "Importado Sintetico", "system_name": "Sis Imp"}, "documents": []}
    r = ses(s).post(f"{s.base}/api/projects/import", json=bundle, timeout=20)
    assert r.status_code in (200, 201), r.text
    pid = r.json().get("id") or r.json().get("project_id")
    assert pid
    c = _esperar(f, pid, 1)[-1]
    assert c["display_name"] == "Importado Sintetico" and c["project"]["system_name"] == "Sis Imp"


def test_firmas_caida_no_cambia_la_respuesta_ni_deja_secretos_en_el_log(ent):
    s, f = ent
    # Firmas apagada: servidor propio con el puente apuntando a un puerto sin nada escuchando
    d = tempfile.mkdtemp(prefix="sv_sync_caida_")
    s2 = Srv(d, AUTH_SECRET_KEY=SECRET, FIRMAS_BASE_URL="http://127.0.0.1:9", BRIDGE_API_KEY=BRIDGE_KEY)
    try:
        sembrar_usuario(s2.db_path, "adm_a", "admin")
        sembrar_proyecto(s2.db_path, P1, "Proyecto Uno", creado_por="adm_a")
        dar_acceso(s2.db_path, "adm_a", P1)
        se = requests.Session()
        se.cookies.update(cookie_para(s2.db_path, SECRET, "adm_a"))
        t0 = time.time()
        r = se.post(f"{s2.base}/api/projects/{P1}/marca-blanca", json={"marca_blanca": True, "marca_blanca_nombre": "Marca X"}, timeout=15)
        assert r.status_code == 200 and r.json() == {"ok": True, "marca_blanca": True, "marca_blanca_nombre": "Marca X"}
        assert time.time() - t0 < 5                                   # no esperó al reintento ni a la red
        fin = time.time() + 25                  # en Windows un puerto cerrado tarda ~2 s por intento
        while "no se pudo sincronizar" not in s2.output() and time.time() < fin:
            time.sleep(0.3)
        log = s2.output()
        assert "no se pudo sincronizar el proyecto" in log, log[-600:]
        assert BRIDGE_KEY not in log and "Marca X" not in log
    finally:
        s2.stop()
        shutil.rmtree(d, ignore_errors=True)


def test_sin_puente_configurado_no_se_dispara_nada(ent):
    s, f = ent
    f.reset()
    d = tempfile.mkdtemp(prefix="sv_sync_sinpuente_")
    s2 = Srv(d, AUTH_SECRET_KEY=SECRET)                               # FIRMAS_BASE_URL y BRIDGE_API_KEY vacios
    try:
        sembrar_usuario(s2.db_path, "adm_a", "admin")
        sembrar_proyecto(s2.db_path, P1, "Proyecto Uno", creado_por="adm_a")
        dar_acceso(s2.db_path, "adm_a", P1)
        se = requests.Session()
        se.cookies.update(cookie_para(s2.db_path, SECRET, "adm_a"))
        assert se.post(f"{s2.base}/api/projects/{P1}/involucrados", json={"involucrados": []}, timeout=15).status_code == 200
        assert se.post(f"{s2.base}/api/projects", json={"name": "Sin Puente"}, timeout=15).status_code == 201
        time.sleep(1.5)
        assert "[bridge]" not in s2.output()
    finally:
        s2.stop()
        shutil.rmtree(d, ignore_errors=True)


# ── Unidad: reintento, orden y rechazo sin reintento (en proceso, sin red) ──────────────────────────────────────

@pytest.fixture
def srv_mod(monkeypatch):
    import server
    monkeypatch.setattr(server, "_FIRMAS_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.setattr(server.config, "_BRIDGE_API_KEY", "clave-de-prueba")
    monkeypatch.setattr(server, "_BRIDGE_SYNC_ESPERA_S", 0.01)
    monkeypatch.setattr(server, "_bridge_sync_body", lambda pid, user, db: {"display_name": pid})
    return server


def _esperar_inactivo(srv, pid, timeout=5):
    t = time.time() + timeout
    while time.time() < t:
        with srv._BRIDGE_SYNC_LOCK:
            if pid not in srv._BRIDGE_SYNC_ACTIVOS:
                return True
        time.sleep(0.01)
    return False


def test_reintenta_una_vez_si_firmas_falla(srv_mod, monkeypatch):
    llamadas = []
    monkeypatch.setattr(srv_mod, "_bridge_request", lambda m, p, b=None, **k: llamadas.append(p) or {"ok": False, "error": "x", "status": 503})
    srv_mod._bridge_sync_project("proj_x1", {"u": "a"}, None)
    assert _esperar_inactivo(srv_mod, "proj_x1")
    assert len(llamadas) == 2


def test_un_rechazo_4xx_no_se_reintenta(srv_mod, monkeypatch):
    llamadas = []
    monkeypatch.setattr(srv_mod, "_bridge_request", lambda m, p, b=None, **k: llamadas.append(p) or {"ok": False, "error": "x", "status": 401})
    srv_mod._bridge_sync_project("proj_x2", {"u": "a"}, None)
    assert _esperar_inactivo(srv_mod, "proj_x2")
    assert len(llamadas) == 1


def test_exito_a_la_primera_manda_una_sola_vez(srv_mod, monkeypatch):
    llamadas = []
    monkeypatch.setattr(srv_mod, "_bridge_request", lambda m, p, b=None, **k: llamadas.append((m, p)) or {"ok": True})
    srv_mod._bridge_sync_project("proj_x3", {"u": "a"}, None)
    assert _esperar_inactivo(srv_mod, "proj_x3")
    assert llamadas == [("PUT", "/bridge/projects/proj_x3")]


def test_cambios_cruzados_llegan_en_orden_y_gana_el_ultimo(srv_mod, monkeypatch):
    enviados, suelta = [], threading.Event()

    def fake(m, p, b=None, **k):
        enviados.append(b["display_name"])
        suelta.wait(3)
        return {"ok": True}
    monkeypatch.setattr(srv_mod, "_bridge_request", fake)
    n = iter(["uno", "dos", "tres"])
    monkeypatch.setattr(srv_mod, "_bridge_sync_body", lambda pid, user, db: {"display_name": next(n)})
    for _ in range(3):
        srv_mod._bridge_sync_project("proj_x4", {"u": "a"}, None)
    t = time.time() + 3
    while not enviados and time.time() < t:
        time.sleep(0.01)
    suelta.set()
    assert _esperar_inactivo(srv_mod, "proj_x4")
    assert enviados == ["uno", "tres"]                                   # el del medio se reemplazo por el mas nuevo


def test_no_hace_nada_sin_puente_ni_con_id_invalido(monkeypatch):
    import server
    llamadas = []
    monkeypatch.setattr(server, "_bridge_request", lambda *a, **k: llamadas.append(a) or {"ok": True})
    monkeypatch.setattr(server, "_FIRMAS_BASE_URL", "")
    server._bridge_sync_project("proj_x5", {"u": "a"}, None)
    monkeypatch.setattr(server, "_FIRMAS_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.setattr(server.config, "_BRIDGE_API_KEY", "")
    server._bridge_sync_project("proj_x5", {"u": "a"}, None)
    monkeypatch.setattr(server.config, "_BRIDGE_API_KEY", "k")
    server._bridge_sync_project("../x", {"u": "a"}, None)
    time.sleep(0.2)
    assert llamadas == []
