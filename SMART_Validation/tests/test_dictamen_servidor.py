"""
Confirmacion del dictamen de un protocolo por el administrador.

  POST /api/projects/{P}/dictamenes/{protocolo}   confirmar (solo administrador miembro del proyecto)
  GET  /api/projects/{P}/dictamenes               leer lo confirmado (quien ve el reporte de ejecuciones)

server.py real en un proceso aparte, con base y DATA_DIR descartables (nunca la base real). Cubre: anonimo, otro
proyecto, roles sin permiso, valores invalidos, la auditoria, el nombre visible y el borrado del proyecto.
Tambien las pruebas puras de sv/dictamen.py.
"""
import json
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sv import dictamen as D                                  # noqa: E402
from test_hallazgos_servidor import Srv                       # noqa: E402
from _permisos_helper import cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario  # noqa: E402

SECRET = "t" * 40
P1 = "proj_1700000100_aaaaaa"
P2 = "proj_1700000101_bbbbbb"
PROT1, PROT2 = "protocol_1_a", "protocol_2_b"

# ---------------------------------------------------------------- pruebas puras

OK = {"valor": "CUMPLE", "propuesto": "CUMPLE", "base": "abc123"}


def _v(**kw):
    c = dict(OK)
    c.update(kw)
    return D.validar_confirmacion(c)


def test_valida_los_cuatro_resultados():
    for v in D.VALORES:
        datos, err = _v(valor=v, propuesto=v)
        assert err is None and datos["valor"] == v
    assert D.VALORES == ("NO_CUMPLE", "CUMPLE_LIMITACIONES", "CUMPLE_OBSERVACIONES", "CUMPLE")


@pytest.mark.parametrize("malo", ["cumple", "OTRO", "", None, 3, ["CUMPLE"], {"a": 1}, "CUMPLE "])
def test_rechaza_valores_que_no_son_los_cuatro(malo):
    assert _v(valor=malo)[1] is not None
    assert _v(propuesto=malo)[1] is not None


def test_si_difiere_del_propuesto_el_comentario_es_obligatorio():
    assert _v(valor="NO_CUMPLE")[1] is not None
    assert _v(valor="NO_CUMPLE", comentario="   ")[1] is not None
    datos, err = _v(valor="NO_CUMPLE", comentario="  Falla critica no cubierta.  ")
    assert err is None and datos["comentario"] == "Falla critica no cubierta."
    assert _v(comentario="Conforme.")[1] is None           # igual al propuesto: el comentario es opcional
    assert _v()[1] is None


def test_largo_del_comentario():
    assert _v(comentario="x" * D.MAX_COMENTARIO)[1] is None
    assert _v(comentario="x" * (D.MAX_COMENTARIO + 1))[1] is not None
    assert _v(comentario=5)[1] is not None
    assert _v(comentario=["a"])[1] is not None


def test_el_comentario_pierde_los_caracteres_de_control():
    datos, _ = _v(comentario="a\x00b\x07c\nd")
    assert datos["comentario"] == "a b c\nd"


@pytest.mark.parametrize("base", [None, "", "XYZ", "ABC", "a" * 33, 12, "abc def", "abc;--"])
def test_rechaza_una_marca_de_base_invalida(base):
    assert _v(base=base)[1] is not None


def test_cuerpo_que_no_es_objeto():
    for malo in (None, [], "x", 3):
        assert D.validar_confirmacion(malo)[1] is not None


def test_id_de_protocolo():
    assert D.id_protocolo_valido("protocol_1_a")
    for malo in ("", "a/b", "..", "a b", "x" * 121, None, 5, "a;b", "a%2fb"):
        assert not D.id_protocolo_valido(malo)


# ---------------------------------------------------------------- servidor

@pytest.fixture(scope="module")
def entorno():
    d = tempfile.mkdtemp(prefix="sv_dictamen_")
    s = Srv(d, AUTH_SECRET_KEY=SECRET)
    for u, rol, sa in (("sa", "admin", True), ("adm", "admin", False), ("adm2", "admin", False),
                       ("ana", "analyst", False), ("aud", "auditor", False), ("cli", "client", False)):
        sembrar_usuario(s.db_path, u, rol, superadmin=sa)
    sembrar_proyecto(s.db_path, P1, "Proyecto uno")
    sembrar_proyecto(s.db_path, P2, "Proyecto dos")
    con = sqlite3.connect(s.db_path)
    for p, prot in ((P1, PROT1), (P2, PROT2)):
        snap = {"systemInfo": {}, "tests": [], "groups": [], "protocols": [{"id": prot, "code": "POQ-1", "name": "Protocolo"}]}
        con.execute("UPDATE projects SET snapshot_json=? WHERE id=?", (json.dumps(snap), p))
    con.commit()
    con.close()
    for u in ("adm", "ana", "aud", "cli"):
        dar_acceso(s.db_path, u, P1)
    dar_acceso(s.db_path, "adm2", P2)
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def _post(s, quien, pid, prot, cuerpo, cabeceras=None):
    ck = cookie_para(s.db_path, SECRET, quien) if quien else {}
    return requests.post(f"{s.base}/api/projects/{pid}/dictamenes/{prot}", json=cuerpo, cookies=ck, headers=cabeceras or {}, timeout=15)


def _get(s, quien, pid):
    ck = cookie_para(s.db_path, SECRET, quien) if quien else {}
    return requests.get(f"{s.base}/api/projects/{pid}/dictamenes", cookies=ck, timeout=15)


def _filas(s, pid=None):
    con = sqlite3.connect(s.db_path)
    con.row_factory = sqlite3.Row
    try:
        q = "SELECT * FROM dictamen_confirmaciones" + (" WHERE project_id=?" if pid else "")
        return [dict(r) for r in con.execute(q, (pid,) if pid else ())]
    finally:
        con.close()


def _eventos(s, pid):
    con = sqlite3.connect(s.db_path)
    try:
        return con.execute("SELECT username, action, detail, doc_type FROM audit_events WHERE project_id=? AND action='dictamen_confirm' ORDER BY id", (pid,)).fetchall()
    finally:
        con.close()


def test_anonimo_recibe_401_y_no_escribe(entorno):
    r = _post(entorno, None, P1, PROT1, OK)
    assert r.status_code == 401
    assert _get(entorno, None, P1).status_code == 401
    assert _filas(entorno, P1) == []


@pytest.mark.parametrize("quien", ["ana", "aud"])
def test_analista_y_auditor_no_pueden_confirmar(entorno, quien):
    r = _post(entorno, quien, P1, PROT1, OK)
    assert (r.status_code, r.json().get("reason")) == (403, "sin_permiso")
    assert _filas(entorno, P1) == []


def test_el_cliente_no_entra(entorno):
    r = _post(entorno, "cli", P1, PROT1, OK)
    assert r.status_code == 401      # sesion de cliente: invalida
    assert _filas(entorno, P1) == []


def test_superadministrador_no_trabaja_en_proyectos(entorno):
    r = _post(entorno, "sa", P1, PROT1, OK)
    assert (r.status_code, r.json().get("reason")) == (403, "superadmin_sin_tareas")
    assert _filas(entorno, P1) == []


def test_administrador_de_otro_proyecto_recibe_404(entorno):
    r = _post(entorno, "adm2", P1, PROT1, OK)
    assert (r.status_code, r.json().get("reason")) == (404, "sin_acceso")
    assert _filas(entorno) == []


def test_no_se_confirma_el_protocolo_de_otro_proyecto(entorno):
    """El administrador tiene acceso a P1, pero PROT2 es del proyecto P2: no se escribe nada."""
    r = _post(entorno, "adm", P1, PROT2, OK)
    assert r.status_code == 404 and r.json().get("reason") == "protocolo_no_encontrado"
    r = _post(entorno, "adm", P2, PROT2, OK)           # y a P2 no tiene acceso
    assert (r.status_code, r.json().get("reason")) == (404, "sin_acceso")
    assert _filas(entorno) == []


def test_proyecto_inexistente_o_con_id_raro(entorno):
    assert _post(entorno, "adm", "proj_9999999999_zzzzzz", PROT1, OK).status_code == 404
    assert _post(entorno, "adm", P1, "a%2Fb", OK).status_code in (400, 404)
    assert _post(entorno, "adm", P1, "x" * 200, OK).status_code in (400, 404)
    assert _filas(entorno) == []


@pytest.mark.parametrize("cambio", [
    {"valor": "cumple"}, {"valor": None}, {"valor": 1}, {"propuesto": "OTRO"}, {"propuesto": None},
    {"base": "ZZ"}, {"base": None}, {"valor": "NO_CUMPLE"}, {"valor": "NO_CUMPLE", "comentario": "   "},
    {"comentario": "x" * 1001}, {"comentario": 7},
])
def test_valores_invalidos_dan_400_y_no_escriben(entorno, cambio):
    cuerpo = dict(OK)
    cuerpo.update(cambio)
    r = _post(entorno, "adm", P1, PROT1, cuerpo)
    assert r.status_code == 400 and r.json()["ok"] is False
    assert _filas(entorno, P1) == []
    assert _eventos(entorno, P1) == []


def test_cuerpos_que_no_son_objeto_o_enormes(entorno):
    ck = cookie_para(entorno.db_path, SECRET, "adm")
    url = f"{entorno.base}/api/projects/{P1}/dictamenes/{PROT1}"
    assert requests.post(url, data="no es json", cookies=ck, headers={"Content-Type": "application/json"}, timeout=15).status_code == 400
    assert requests.post(url, json=["x"], cookies=ck, timeout=15).status_code == 400
    r = requests.post(url, json=dict(OK, comentario="x" * 200000), cookies=ck, timeout=15)
    assert r.status_code in (400, 413)
    assert _filas(entorno, P1) == []


def test_origen_ajeno_se_rechaza(entorno):
    r = _post(entorno, "adm", P1, PROT1, OK, cabeceras={"Origin": "https://sitio-ajeno.example"})
    assert r.status_code == 403
    assert _filas(entorno, P1) == []


def test_confirma_y_guarda_quien_y_cuando_desde_la_sesion(entorno):
    cuerpo = dict(OK, valor="CUMPLE_OBSERVACIONES", propuesto="CUMPLE", comentario="Hay una observacion menor.",
                  por="otra_persona", porNombre="Otra Persona", cuando=1, project_id=P2)
    r = _post(entorno, "adm", P1, PROT1, cuerpo)
    assert r.status_code == 200 and r.json()["ok"] is True
    filas = _filas(entorno)
    assert len(filas) == 1
    f = filas[0]
    assert f["project_id"] == P1 and f["protocol_id"] == PROT1
    assert f["value"] == "CUMPLE_OBSERVACIONES" and f["proposed"] == "CUMPLE" and f["comment"] == "Hay una observacion menor."
    assert f["confirmed_by"] == "adm"            # sale de la sesion: lo que diga el cuerpo se ignora
    assert f["confirmed_at"] and f["base"] == "abc123"
    ev = _eventos(entorno, P1)
    assert len(ev) == 1 and ev[0][0] == "adm"
    assert "CUMPLE_OBSERVACIONES" in ev[0][2] and PROT1 in ev[0][2] and "propuesto" in ev[0][2].lower()


def test_leer_devuelve_el_nombre_visible_y_no_el_usuario_ajeno(entorno):
    for quien in ("adm", "ana", "aud"):
        r = _get(entorno, quien, P1)
        assert r.status_code == 200, quien
        d = r.json()["dictamenes"][PROT1]
        assert d["valor"] == "CUMPLE_OBSERVACIONES" and d["propuesto"] == "CUMPLE" and d["base"] == "abc123"
        assert d["porNombre"] == "Nombre adm"
        assert d["comentario"] == "Hay una observacion menor."
        assert isinstance(d["cuando"], (int, float))
    assert _get(entorno, "adm2", P1).status_code == 404       # otro proyecto: no lo lee
    assert _get(entorno, "cli", P1).status_code == 401


def test_reconfirmar_reemplaza_y_audita_cada_vez(entorno):
    r = _post(entorno, "adm", P1, PROT1, dict(OK, valor="NO_CUMPLE", propuesto="CUMPLE", comentario="Cambio de criterio.", base="def456"))
    assert r.status_code == 200
    filas = _filas(entorno, P1)
    assert len(filas) == 1 and filas[0]["value"] == "NO_CUMPLE" and filas[0]["base"] == "def456"
    assert len(_eventos(entorno, P1)) == 2


def test_borrar_el_proyecto_borra_sus_confirmaciones(entorno):
    sembrar_usuario(entorno.db_path, "super2", "admin", superadmin=True)
    r = requests.delete(f"{entorno.base}/api/projects/{P1}", cookies=cookie_para(entorno.db_path, SECRET, "super2"), timeout=15)
    assert r.status_code == 200, r.text
    assert _filas(entorno, P1) == []


# ---------------------------------------------------------------- proyecto cerrado

def _sql_d(s, q, p=()):
    con = sqlite3.connect(s.db_path)
    con.execute(q, p)
    con.commit()
    con.close()


def _abierto_y_cerrado(entorno, sufijo):
    """Un proyecto nuevo con un protocolo y acceso de `adm`."""
    pid = f"proj_17000002{sufijo}_cccccc"
    sembrar_proyecto(entorno.db_path, pid, "Proyecto " + sufijo)
    _sql_d(entorno, "UPDATE projects SET snapshot_json=? WHERE id=?",
           (json.dumps({"systemInfo": {}, "tests": [], "groups": [], "protocols": [{"id": PROT1, "code": "POQ-1", "name": "P"}]}), pid))
    dar_acceso(entorno.db_path, "adm", pid)
    return pid


def test_en_un_proyecto_cerrado_se_permite_la_primera_confirmacion_y_no_se_cambia_una_ya_confirmada(entorno):
    pid = _abierto_y_cerrado(entorno, "01")
    _sql_d(entorno, "UPDATE projects SET status='closed' WHERE id=?", (pid,))
    r = _post(entorno, "adm", pid, PROT1, {"valor": "CUMPLE", "propuesto": "CUMPLE", "base": "abc123"})
    assert r.status_code == 200 and r.json()["ok"], r.text
    antes = _filas(entorno, pid)
    assert len(antes) == 1 and antes[0]["value"] == "CUMPLE"
    for valor, comentario in (("CUMPLE", ""), ("NO_CUMPLE", "Distinto.")):
        r = _post(entorno, "adm", pid, PROT1, {"valor": valor, "propuesto": "CUMPLE", "base": "abc123", "comentario": comentario})
        assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", (valor, r.text)
        assert "reabr" not in r.json()["error"].lower()
        assert _filas(entorno, pid) == antes
    # otro protocolo todavia sin confirmar: primera confirmacion permitida
    _sql_d(entorno, "UPDATE projects SET snapshot_json=? WHERE id=?",
           (json.dumps({"systemInfo": {}, "tests": [], "groups": [], "protocols": [{"id": PROT1}, {"id": PROT2}]}), pid))
    assert _post(entorno, "adm", pid, PROT2, {"valor": "CUMPLE", "propuesto": "CUMPLE", "base": "abc123"}).status_code == 200
    assert len(_filas(entorno, pid)) == 2


def test_en_un_proyecto_abierto_se_puede_volver_a_confirmar(entorno):
    pid = _abierto_y_cerrado(entorno, "02")
    assert _post(entorno, "adm", pid, PROT1, {"valor": "CUMPLE", "propuesto": "CUMPLE", "base": "abc123"}).status_code == 200
    r = _post(entorno, "adm", pid, PROT1, {"valor": "NO_CUMPLE", "propuesto": "CUMPLE", "base": "abc123", "comentario": "Cambio."})
    assert r.status_code == 200
    assert _filas(entorno, pid)[0]["value"] == "NO_CUMPLE"
