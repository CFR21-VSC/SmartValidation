"""
Un texto con el caracter NUL (en un JSON se escribe con la secuencia barra-u0000) no se puede guardar en PostgreSQL
(psycopg2 lo rechaza y daba 500). El servidor lo rechaza con 400 al leer el cuerpo, en un solo lugar y igual en SQLite
y en PostgreSQL. Aca se prueba con SQLite; la corrida contra Postgres real esta en tests/postgres/ensayo_postgres.py.
"""
import json

import requests

NUL = chr(0)
ESCRITO = chr(92) + "u0000"       # barra invertida seguida de u0000: texto comun, no un NUL


def _enviar(base, ruta, cuerpo):
    return requests.post(base + ruta, data=json.dumps(cuerpo), headers={"Content-Type": "application/json"}, timeout=10)


def _proyecto(base, pid):
    snap = {"systemInfo": {}, "tests": [{"id": "NUL-001", "name": "Prueba"}], "groups": [], "protocols": [{"id": "PROT-1"}]}
    r = _enviar(base, f"/api/projects/{pid}/snapshot", {"snapshot": snap, "baseRev": 0})
    assert r.status_code == 200, r.text


def test_nul_en_el_nombre_de_un_proyecto_se_rechaza(live_server):
    r = _enviar(live_server, "/api/projects", {"name": "Proyecto" + NUL + "con nulo"})
    assert r.status_code == 400 and "nulo" in r.json()["error"], r.text
    nombres = [p["name"] for p in requests.get(live_server + "/api/projects", timeout=10).json()["projects"]]
    assert not any("con nulo" in n for n in nombres)


def test_nul_en_las_notas_de_una_ejecucion_se_rechaza_y_no_se_guarda(live_server):
    pid = "proj_test_nul_notas"
    _proyecto(live_server, pid)
    r = _enviar(live_server, f"/api/projects/{pid}/executions/NUL-001",
                {"status": "Aprobado", "notes": "a" + NUL + "b", "evidence_ids": [], "finalized": False})
    assert r.status_code == 400, r.text
    ej = requests.get(f"{live_server}/api/projects/{pid}/executions", timeout=10).json()["executions"]
    assert ej == []


def test_nul_en_el_comentario_del_dictamen_se_rechaza(live_server):
    pid = "proj_test_nul_dictamen"
    _proyecto(live_server, pid)
    cuerpo = {"valor": "NO_CUMPLE", "propuesto": "CUMPLE", "comentario": "motivo" + NUL + "nulo", "base": "ab12"}
    r = _enviar(live_server, f"/api/projects/{pid}/dictamenes/PROT-1", cuerpo)
    assert r.status_code == 400, r.text
    assert requests.get(f"{live_server}/api/projects/{pid}/dictamenes", timeout=10).json()["dictamenes"] == {}


def test_nul_anidado_y_en_una_clave_tambien_se_rechaza(live_server):
    r = _enviar(live_server, "/api/projects", {"name": "ok", "extra": {"lista": [1, {"k" + NUL: "v"}]}})
    assert r.status_code == 400, r.text
    r = _enviar(live_server, "/api/projects", {"name": "ok", "extra": [["x", "y" + NUL]]})
    assert r.status_code == 400, r.text


def test_la_secuencia_escrita_como_texto_no_es_un_nul(live_server):
    r = _enviar(live_server, "/api/projects", {"name": "Proyecto con " + ESCRITO + " como texto"})
    assert r.status_code == 201, r.text


def test_el_servidor_sigue_andando_despues_del_rechazo(live_server):
    _enviar(live_server, "/api/projects", {"name": "x" + NUL})
    r = _enviar(live_server, "/api/projects", {"name": "Proyecto normal despues del rechazo"})
    assert r.status_code == 201, r.text
