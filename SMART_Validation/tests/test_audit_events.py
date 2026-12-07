"""
GET /admin/audit-events y /admin/audit-events/export: lectura del registro de auditoria del servidor.
Autenticacion real, base descartable, puerto propio. Solo lectura y solo admin.
"""
import csv
import hashlib
import io
import os
import shutil
import sqlite3
import tempfile
import time
import uuid

import pytest
import requests

from test_hallazgos_servidor import Srv
from _permisos_helper import sesion_directa

SCRATCH = os.environ.get("SV_SCRATCH_APROB") or (
    os.path.join(tempfile.gettempdir(), "sv_tests_aprob"))
CLAVE = "clave-de-prueba-1"
T0 = 1_700_000_000.0  # 2023-11-14T22:13:20Z
DIA = 86400.0
P1 = "11111111-1111-4111-8111-111111111111"
P2 = "22222222-2222-4222-8222-222222222222"


def _pbkdf2(p):
    salt = os.urandom(16)
    return "pbkdf2_sha256$1000$%s$%s" % (salt.hex(), hashlib.pbkdf2_hmac("sha256", p.encode(), salt, 1000).hex())


def _siembra(db_path):
    con = sqlite3.connect(db_path, timeout=10)
    now = time.time()
    # "sup" es el superadministrador (ve todo el registro); "adm" es un administrador sin proyectos (modelo de
    # roles y proyectos privados: el administrador solo ve eventos de SUS proyectos).
    for u, role, sa in [("sup", "admin", 1), ("adm", "admin", 0), ("aud", "auditor", 0), ("cli", "client", 0)]:
        con.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,"
                    "failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (str(uuid.uuid4()), u, u, None, _pbkdf2(CLAVE), role, 1, sa, 1, 0, None, now, now))
    # 120 eventos "evt_NNN" entre usuarios/acciones/proyectos, uno por hora desde T0, mas casos puntuales.
    filas = []
    for i in range(120):
        filas.append((P1 if i % 2 == 0 else P2, "URS" if i % 3 == 0 else None, "ana" if i % 4 else "beto",
                      "doc_update" if i % 2 == 0 else "snapshot_sync", "evt_%03d" % i, "10.0.0.%d" % (i % 5), T0 + i * 3600))
    filas.append((None, None, "ana", "admin_user_create", "=HYPERLINK(\"http://x\")", "10.0.0.9", T0 + 200 * 3600))
    filas.append((None, None, "ana", "doc_delete", "50%_off \\ cosa", "10.0.0.9", T0 + 201 * 3600))
    filas.append((None, None, "@cmd", "login", "+1+1", None, T0 + 202 * 3600))
    con.executemany("INSERT INTO audit_events (project_id,doc_type,username,action,detail,ip,created_at) VALUES (?,?,?,?,?,?,?)", filas)
    con.commit()
    con.close()


def _cuenta(db_path):
    con = sqlite3.connect(db_path, timeout=10)
    n = con.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0]
    con.close()
    return n


@pytest.fixture(scope="module")
def srv():
    os.makedirs(SCRATCH, exist_ok=True)
    d = tempfile.mkdtemp(prefix="auditev_", dir=SCRATCH)
    s = Srv(d, AUTH_SECRET_KEY="t" * 40)
    _siembra(s.db_path)
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


_SES = {}


def ses(srv, u):
    k = (srv.base, u)
    if k not in _SES and u == "cli":   # cliente: ya no ingresa por /auth/login; sesion preexistente simulada
        _SES[k] = sesion_directa(srv.base, srv.db_path, "t" * 40, u)
    if k not in _SES:
        se = requests.Session()
        r = se.post(srv.base + "/auth/login", json={"username": u, "password": CLAVE}, timeout=10)
        assert r.status_code == 200, r.text
        _SES[k] = se
    return _SES[k]


def get(srv, qs="", u="sup", ruta="/admin/audit-events"):
    return ses(srv, u).get(srv.base + ruta + (("?" + qs) if qs else ""), timeout=15)


# ---------- permisos ----------

def test_administrador_sin_proyectos_no_ve_eventos(srv):
    # el administrador solo ve eventos de proyectos donde es miembro (aqui, ninguno): ni los globales
    j = get(srv, u="adm").json()
    assert j == {"ok": True, "total": 0, "eventos": []}
    assert len(_csv(get(srv, u="adm", ruta="/admin/audit-events/export"))) == 1


def test_admin_ve_eventos(srv):
    r = get(srv)
    assert r.status_code == 200
    j = r.json()
    assert j["ok"] is True and j["total"] >= 123
    assert len(j["eventos"]) == 50
    assert set(j["eventos"][0]) == {"id", "project_id", "doc_type", "username", "action", "detail", "ip", "created_at"}


@pytest.mark.parametrize("ruta", ["/admin/audit-events", "/admin/audit-events/export"])
def test_auditor_403(srv, ruta):
    assert get(srv, u="aud", ruta=ruta).status_code == 403


@pytest.mark.parametrize("ruta", ["/admin/audit-events", "/admin/audit-events/export"])
def test_sesion_de_cliente_rechazada_401(srv, ruta):
    # los clientes ya no entran a SMART Validation: su sesion preexistente es invalida (401), no 403
    assert get(srv, u="cli", ruta=ruta).status_code == 401


@pytest.mark.parametrize("ruta", ["/admin/audit-events", "/admin/audit-events/export"])
def test_sin_sesion_401(srv, ruta):
    assert requests.get(srv.base + ruta, timeout=10).status_code == 401


def test_sin_sesion_cookie_basura_401(srv):
    r = requests.get(srv.base + "/admin/audit-events", cookies={"smart_token": "basura"}, timeout=10)
    assert r.status_code == 401


def test_modo_sin_login_en_servidor_aislado_sigue_funcionando():
    os.makedirs(SCRATCH, exist_ok=True)
    d = tempfile.mkdtemp(prefix="auditdev_", dir=SCRATCH)
    s = Srv(d, ALLOW_NO_AUTH="true")
    try:
        r = requests.get(s.base + "/admin/audit-events", timeout=10)
        assert r.status_code == 200 and r.json()["ok"] is True
    finally:
        s.stop()
        shutil.rmtree(d, ignore_errors=True)


# ---------- orden, filtros, paginacion ----------

def test_orden_mas_nuevo_primero(srv):
    ev = get(srv, "usuario=ana&limit=200").json()["eventos"]
    fechas = [e["created_at"] for e in ev]
    assert fechas == sorted(fechas, reverse=True)
    assert ev[0]["created_at"] == T0 + 201 * 3600


def test_filtro_usuario_y_accion(srv):
    j = get(srv, "usuario=beto&limit=200").json()
    assert j["total"] == 30 and all(e["username"] == "beto" for e in j["eventos"])
    j = get(srv, "accion=snapshot_sync&limit=200").json()
    assert j["total"] == 60 and all(e["action"] == "snapshot_sync" for e in j["eventos"])
    j = get(srv, "accion=doc_&limit=200").json()  # prefijo
    assert {e["action"] for e in j["eventos"]} == {"doc_update", "doc_delete"}


def test_filtro_accion_comodines_literales(srv):
    # '%' y '_' del usuario no son comodines: "doc_" no debe calzar con "docXupdate" ni '%' con todo.
    assert get(srv, "accion=%25").json()["total"] == 0
    assert get(srv, "accion=_").json()["total"] == 0
    assert get(srv, "accion=d%25c").json()["total"] == 0


def test_filtro_proyecto(srv):
    j = get(srv, "project_id=" + P2 + "&limit=200").json()
    assert j["total"] == 60 and all(e["project_id"] == P2 for e in j["eventos"])


def test_filtro_fechas_iso(srv):
    desde = "2023-11-15T00:00:00Z"   # T0 + 1h46m40s
    hasta = "2023-11-16T00:00:00Z"
    j = get(srv, "desde=%s&hasta=%s&limit=200" % (desde, hasta)).json()
    assert j["total"] == 24
    assert all(1700006400 <= e["created_at"] < 1700092800 for e in j["eventos"])
    # solo fecha: hasta es inclusivo del dia entero
    j = get(srv, "desde=2023-11-15&hasta=2023-11-15&limit=200").json()
    assert j["total"] == 24
    # offset con zona horaria
    j = get(srv, "desde=2023-11-14T19:13:20-03:00&hasta=2023-11-14T19:13:20-03:00&limit=200").json()
    assert j["total"] == 1


def test_paginacion(srv):
    a = get(srv, "limit=10&offset=0").json()
    b = get(srv, "limit=10&offset=10").json()
    assert a["total"] == b["total"]
    assert len(a["eventos"]) == 10 and len(b["eventos"]) == 10
    assert not ({e["id"] for e in a["eventos"]} & {e["id"] for e in b["eventos"]})
    fin = get(srv, "limit=10&offset=100000").json()
    assert fin["ok"] and fin["eventos"] == [] and fin["total"] == a["total"]


def test_tope_de_limit(srv):
    j = get(srv, "limit=100000").json()
    assert len(j["eventos"]) == min(200, j["total"])


@pytest.mark.parametrize("qs", [
    "limit=abc", "limit=0", "limit=-5", "limit=1.5", "limit=", "offset=-1", "offset=xyz", "offset=99999999999999",
    "desde=ayer", "hasta=31/12/2023", "desde=2023-13-45", "desde=" + "9" * 400, "desde=nan", "hasta=2023-11-15T99:00:00",
    "desde=2024-01-01&hasta=2023-01-01",
    "usuario=" + "a" * 500, "accion=" + "b" * 500, "project_id=" + "c" * 500,
    "usuario=%00", "accion=%27%3B%20DROP%20TABLE%20audit_events%3B--" + "x" * 300,
])
def test_parametros_basura_dan_400_nunca_500(srv, qs):
    r = get(srv, qs)
    assert r.status_code == 400, (qs, r.status_code, r.text)
    j = r.json()
    assert j["ok"] is False and j["error"]
    assert get(srv, qs, ruta="/admin/audit-events/export").status_code == 400


def test_inyeccion_sql_es_texto(srv):
    n = _cuenta(srv.db_path)
    for v in ["' OR '1'='1", "x'; DROP TABLE audit_events; --", "\" OR 1=1 --"]:
        for campo in ("usuario", "accion", "project_id"):
            r = get(srv, campo + "=" + requests.utils.quote(v))
            assert r.status_code == 200 and r.json()["total"] == 0
    assert _cuenta(srv.db_path) == n


def test_parametro_repetido_o_desconocido_no_rompe(srv):
    assert get(srv, "usuario=ana&usuario=beto&cosa=1").status_code == 200


# ---------- solo lectura ----------

@pytest.mark.parametrize("metodo", ["post", "put", "patch", "delete"])
@pytest.mark.parametrize("ruta", ["/admin/audit-events", "/admin/audit-events/export", "/admin/audit-events/1"])
def test_no_hay_forma_de_modificar_ni_borrar(srv, metodo, ruta):
    n = _cuenta(srv.db_path)
    r = getattr(ses(srv, "adm"), metodo)(srv.base + ruta, json={"id": 1, "action": "x"}, timeout=10)
    assert r.status_code in (403, 404, 405), (metodo, ruta, r.status_code)
    assert r.status_code != 200
    assert _cuenta(srv.db_path) == n


def test_leer_no_agrega_eventos(srv):
    n = _cuenta(srv.db_path)
    get(srv, "limit=5")
    get(srv, "usuario=ana")
    assert _cuenta(srv.db_path) == n


# ---------- datos sensibles ----------

def test_no_expone_columnas_sensibles(srv):
    texto = get(srv, "limit=200").text.lower()
    for prohibido in ("password", "pin_hash", "token", "secret", "pbkdf2"):
        assert prohibido not in texto
    con = sqlite3.connect(srv.db_path)
    cols = {r[1] for r in con.execute("PRAGMA table_info(audit_events)")}
    con.close()
    assert set(get(srv).json()["eventos"][0]) <= cols


# ---------- CSV ----------

def _csv(r):
    texto = r.content.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(texto)))


def test_csv_descarga_y_cabeceras(srv):
    r = get(srv, "usuario=beto", ruta="/admin/audit-events/export")
    assert r.status_code == 200
    assert r.headers["Content-Type"].startswith("text/csv")
    assert "attachment" in r.headers["Content-Disposition"] and ".csv" in r.headers["Content-Disposition"]
    assert r.headers.get("Cache-Control") == "no-store"
    assert r.headers.get("X-Content-Type-Options") == "nosniff"
    filas = _csv(r)
    assert filas[0] == ["id", "fecha_hora_utc", "usuario", "accion", "proyecto", "documento", "detalle", "ip"]
    assert len(filas) == 31 and all(f[2] == "beto" for f in filas[1:])


def test_csv_neutraliza_formulas(srv):
    filas = _csv(get(srv, "limit=1", ruta="/admin/audit-events/export"))
    cuerpo = filas[1:]
    assert cuerpo
    todos = _csv(get(srv, "", ruta="/admin/audit-events/export"))[1:]
    for f in todos:
        for celda in f:
            assert not celda or celda[0] not in "=+-@\t\r", celda
    detalles = {f[6] for f in todos}
    assert "'=HYPERLINK(\"http://x\")" in detalles
    assert "'+1+1" in detalles
    usuarios = {f[2] for f in todos}
    assert "'@cmd" in usuarios


def test_csv_respeta_filtros_y_orden(srv):
    filas = _csv(get(srv, "project_id=" + P1, ruta="/admin/audit-events/export"))[1:]
    assert len(filas) == 60 and all(f[4] == P1 for f in filas)
    fechas = [f[1] for f in filas]
    assert fechas == sorted(fechas, reverse=True)


def test_csv_tope_5000(srv):
    con = sqlite3.connect(srv.db_path, timeout=10)
    con.executemany("INSERT INTO audit_events (project_id,doc_type,username,action,detail,ip,created_at) VALUES (?,?,?,?,?,?,?)",
                    [(None, None, "masivo", "login", "m%d" % i, None, T0 - 1000 - i) for i in range(5200)])
    con.commit()
    con.close()
    filas = _csv(get(srv, "usuario=masivo", ruta="/admin/audit-events/export"))
    assert len(filas) == 1 + 5000
    assert get(srv, "usuario=masivo&limit=1").json()["total"] == 5200


def test_exportar_deja_constancia_en_el_registro(srv):
    antes = _cuenta(srv.db_path)
    get(srv, "usuario=nadie", ruta="/admin/audit-events/export")
    assert _cuenta(srv.db_path) == antes + 1
    ult = get(srv, "limit=1").json()["eventos"][0]
    assert ult["action"] == "admin_audit_export" and ult["username"] == "sup"
