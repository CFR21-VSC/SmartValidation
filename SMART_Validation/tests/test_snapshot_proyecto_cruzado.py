"""
Defensa en el servidor contra el cruce de proyectos: si el navegador manda `contentProjectId` y no coincide con el id de la
ruta, POST /snapshot y /snapshot/delta responden 409, no cambian nada y dejan un evento de auditoria. Si no viene, se acepta.
"""
import sqlite3

import requests

PID = "proj_test_cruce_a"
OTRO = "proj_test_cruce_b"


def _snap(marca):
    return {"systemInfo": {"nombreSistema": "Sistema de prueba"}, "tests": [], "groups": [], "protocols": [], "marca": marca}


def _post(base, pid, snapshot, base_rev, **extra):
    body = {"snapshot": snapshot, "baseRev": base_rev, **extra}
    return requests.post(f"{base}/api/projects/{pid}/snapshot", json=body, timeout=10)


def _get(base, pid):
    return requests.get(f"{base}/api/projects/{pid}/snapshot", timeout=10).json()


def test_coincide_se_acepta(live_server):
    r = _post(live_server, PID, _snap("v1"), 0, contentProjectId=PID)
    assert r.status_code == 200 and r.json()["ok"]


def test_distinto_se_rechaza_y_no_cambia_nada(live_server):
    antes = _get(live_server, PID)
    r = _post(live_server, PID, _snap("ajeno"), antes["rev"], contentProjectId=OTRO)
    assert r.status_code == 409 and r.json().get("crossedProject") is True
    despues = _get(live_server, PID)
    assert despues["rev"] == antes["rev"] and despues["snapshot"]["marca"] == "v1"


def test_distinto_en_delta_se_rechaza(live_server):
    antes = _get(live_server, PID)
    cambios = {"tests": {"upsert": [{"id": "t_ajena", "name": "x", "evidences": []}], "remove": []}}
    r = requests.post(f"{live_server}/api/projects/{PID}/snapshot/delta",
                      json={"baseRev": antes["rev"], "changes": cambios, "contentProjectId": OTRO}, timeout=10)
    assert r.status_code == 409 and r.json().get("crossedProject") is True
    despues = _get(live_server, PID)
    assert despues["rev"] == antes["rev"] and not despues["snapshot"].get("tests")


def test_ausente_se_acepta_como_antes(live_server):
    rev = _get(live_server, PID)["rev"]
    r = _post(live_server, PID, _snap("v2"), rev)
    assert r.status_code == 200 and r.json()["ok"]
    cambios = {"tests": {"upsert": [{"id": "t_propia", "name": "x", "evidences": []}], "remove": []}}
    rev = _get(live_server, PID)["rev"]
    r = requests.post(f"{live_server}/api/projects/{PID}/snapshot/delta", json={"baseRev": rev, "changes": cambios}, timeout=10)
    assert r.status_code == 200 and r.json()["ok"]


def test_el_rechazo_queda_en_la_auditoria(live_server):
    import os
    con = sqlite3.connect(os.environ["SV_TEST_DB_PATH"])
    try:
        n = con.execute("SELECT COUNT(*) FROM audit_events WHERE action='snapshot_proyecto_cruzado' AND project_id=?", (PID,)).fetchone()[0]
    finally:
        con.close()
    assert n >= 2   # uno por el guardado completo y otro por el delta
