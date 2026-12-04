"""
Un texto con el caracter NUL (en un JSON se escribe con la secuencia barra-u0000) no se puede guardar en PostgreSQL
(psycopg2 lo rechaza y daba 500). Politica: el servidor QUITA el NUL de todos los textos (valores y claves, a cualquier
profundidad) al leer el cuerpo, en un solo lugar y igual en SQLite y en PostgreSQL: un NUL no es contenido y el resto del
texto queda igual. Antes se rechazaba todo el cuerpo con 400, y un solo NUL pegado en el nombre de una prueba hacia que
/snapshot diera 400 y el proyecto entero dejara de sincronizar.
Tambien en ese lugar: un sustituto suelto (media pareja UTF-16, "barra-ud800") pasa a U+FFFD (antes reventaba al guardar,
500) y un anidamiento excesivo responde 400 limpio (antes RecursionError).
Aca se prueba con SQLite; la corrida contra Postgres real esta en tests/postgres/ensayo_postgres.py.
"""
import json

import requests

NUL = chr(0)
BARRA = chr(92)
ESCRITO = BARRA + "u0000"       # barra invertida seguida de u0000: texto comun, no un NUL


def _enviar(base, ruta, cuerpo):
    return requests.post(base + ruta, data=json.dumps(cuerpo), headers={"Content-Type": "application/json"}, timeout=10)


def _enviar_crudo(base, ruta, crudo):
    return requests.post(base + ruta, data=crudo, headers={"Content-Type": "application/json"}, timeout=20)


def _nombres(base):
    return [p["name"] for p in requests.get(base + "/api/projects", timeout=10).json()["projects"]]


def _proyecto(base, pid, tests=None):
    snap = {"systemInfo": {}, "tests": tests or [{"id": "NUL-001", "name": "Prueba"}], "groups": [], "protocols": [{"id": "PROT-1"}]}
    r = _enviar(base, f"/api/projects/{pid}/snapshot", {"snapshot": snap, "baseRev": 0})
    assert r.status_code == 200, r.text
    return r.json()


def test_nul_en_el_nombre_de_un_proyecto_se_quita(live_server):
    r = _enviar(live_server, "/api/projects", {"name": "Proyecto" + NUL + "con nulo"})
    assert r.status_code == 201, r.text
    assert "Proyectocon nulo" in _nombres(live_server)
    assert not any(NUL in n for n in _nombres(live_server))


def test_nul_en_el_nombre_de_una_prueba_no_frena_la_sincronizacion(live_server):
    pid = "proj_test_nul_snapshot"
    rev = _proyecto(live_server, pid)["rev"]
    snap = {"systemInfo": {}, "tests": [{"id": "NUL-001", "name": "Pru" + NUL + "eba editada"}], "groups": [],
            "protocols": [{"id": "PROT-1"}]}
    r = _enviar(live_server, f"/api/projects/{pid}/snapshot", {"snapshot": snap, "baseRev": rev})
    assert r.status_code == 200, r.text
    guardado = requests.get(f"{live_server}/api/projects/{pid}/snapshot", timeout=10).json()["snapshot"]
    assert guardado["tests"][0]["name"] == "Prueba editada"


def test_nul_en_las_notas_de_una_ejecucion_se_quita_y_se_guarda_el_resto(live_server):
    pid = "proj_test_nul_notas"
    _proyecto(live_server, pid)
    r = _enviar(live_server, f"/api/projects/{pid}/executions/NUL-001",
                {"status": "Aprobado", "notes": "a" + NUL + "b", "evidence_ids": [], "finalized": False})
    assert r.status_code == 200, r.text
    ej = requests.get(f"{live_server}/api/projects/{pid}/executions", timeout=10).json()["executions"]
    assert len(ej) == 1 and ej[0]["notes"] == "ab"


def test_nul_en_el_comentario_del_dictamen_no_da_500_ni_se_guarda(live_server):
    pid = "proj_test_nul_dictamen"
    _proyecto(live_server, pid)
    cuerpo = {"valor": "NO_CUMPLE", "propuesto": "CUMPLE", "comentario": "motivo" + NUL + "nulo", "base": "ab12"}
    r = _enviar(live_server, f"/api/projects/{pid}/dictamenes/PROT-1", cuerpo)
    assert r.status_code < 500, r.text
    assert NUL not in requests.get(f"{live_server}/api/projects/{pid}/dictamenes", timeout=10).text


def test_nul_anidado_y_en_una_clave_tambien_se_quita(live_server):
    r = _enviar(live_server, "/api/projects", {"name": "ok1", "extra": {"lista": [1, {"k" + NUL: "v"}]}})
    assert r.status_code == 201, r.text
    r = _enviar(live_server, "/api/projects", {"name": "ok2" + NUL, "extra": [["x", "y" + NUL]]})
    assert r.status_code == 201, r.text
    assert "ok2" in _nombres(live_server)


def test_la_secuencia_escrita_como_texto_no_es_un_nul_y_se_conserva(live_server):
    r = _enviar(live_server, "/api/projects", {"name": "Proyecto con " + ESCRITO + " como texto"})
    assert r.status_code == 201, r.text
    assert "Proyecto con " + ESCRITO + " como texto" in _nombres(live_server)


def test_sustituto_suelto_pasa_a_caracter_de_reemplazo(live_server):
    crudo = ('{"name": "a' + BARRA + 'ud800b"}').encode("ascii")      # media pareja: no se puede codificar en UTF-8
    r = _enviar_crudo(live_server, "/api/projects", crudo)
    assert r.status_code == 201, r.text
    assert "a" + chr(0xFFFD) + "b" in _nombres(live_server)
    # una pareja valida (emoji) NO se toca
    par = ('{"name": "p' + BARRA + 'ud83d' + BARRA + 'ude00q"}').encode("ascii")
    assert _enviar_crudo(live_server, "/api/projects", par).status_code == 201
    assert "p" + chr(0x1F600) + "q" in _nombres(live_server)


def test_anidamiento_excesivo_da_400_limpio(live_server):
    crudo = ("[" * 200000 + "]" * 200000).encode("ascii")
    r = _enviar_crudo(live_server, "/api/projects", crudo)
    assert r.status_code == 400, r.text


def test_el_servidor_sigue_andando_despues_de_todo(live_server):
    _enviar(live_server, "/api/projects", {"name": "x" + NUL})
    r = _enviar(live_server, "/api/projects", {"name": "Proyecto normal despues"})
    assert r.status_code == 201, r.text
