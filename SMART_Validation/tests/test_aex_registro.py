"""
Registro de auditoria de cada AEX generado: POST /api/projects/{id}/aex-registro.

El AEX (PDF de evidencias) se genera en el navegador y no se guarda; el servidor solo deja el rastro:
fecha, quien (sale de la sesion, nunca del cuerpo), proyecto, cantidad de evidencias y SHA-256 del PDF.
server.py real en un proceso aparte, con base y DATA_DIR descartables (nunca la base real).
"""
import hashlib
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

PA = "proj_1700000000_aaaaaa"
PB = "proj_1700000001_bbbbbb"
PW = "clave-de-prueba-1"
HASH = hashlib.sha256(b"pdf de prueba").hexdigest()


def _pbkdf2(p):
    salt = os.urandom(16)
    return "pbkdf2_sha256$1000$%s$%s" % (salt.hex(), hashlib.pbkdf2_hmac("sha256", p.encode(), salt, 1000).hex())


def _con(s):
    return sqlite3.connect(s.db_path, timeout=10)


def _cuerpo(**kw):
    c = {"codigo": "AEX-EMQC-001-OQ", "protocolo": "POQ-001", "evidencias": 384, "pruebas": 40,
         "pdf_sha256": HASH, "pdf_bytes": 31967788, "ancho_max": 1600, "calidad": 0.7}
    c.update(kw)
    return c


def _eventos(s, pid=None):
    con = _con(s)
    try:
        q = "SELECT project_id, doc_type, username, action, detail, ip FROM audit_events WHERE action='aex_generado'"
        a = ()
        if pid:
            q += " AND project_id=?"
            a = (pid,)
        return con.execute(q + " ORDER BY id", a).fetchall()
    finally:
        con.close()


@pytest.fixture(scope="module")
def entorno():
    d = tempfile.mkdtemp(prefix="sv_aexreg_")
    s = Srv(d, AUTH_SECRET_KEY="t" * 40)
    con = _con(s)
    now = time.time()
    ids = {}
    for u, role in (("adm", "admin"), ("aud", "auditor"), ("cread", "client"), ("cnone", "client")):
        ids[u] = str(uuid.uuid4())
        con.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,"
                    "failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (ids[u], u, u, None, _pbkdf2(PW), role, 1, 0, 1, 0, None, now, now))
    for p in (PA, PB):
        con.execute("INSERT INTO projects (id,name,system_name,cliente,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                    (p, "P" + p[-6:], "S", "C", "in_progress", now, now))
    con.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (ids["cread"], PA, "read", now))
    # roles y proyectos privados: el administrador necesita acceso explicito al proyecto (el auditor lo tiene pero no registra)
    for u in ("adm", "aud"):
        con.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (ids[u], PA, "read", now))
    con.commit()
    con.close()
    ses = {"sin_sesion": requests.Session()}
    for u in ("adm", "aud", "cread", "cnone"):
        if u.startswith("c"):   # los clientes ya no ingresan por /auth/login: sesion preexistente simulada
            ses[u] = sesion_directa(s.base, s.db_path, "t" * 40, u)
            continue
        se = requests.Session()
        r = se.post(s.base + "/auth/login", json={"username": u, "password": PW}, timeout=10)
        assert r.status_code == 200, (u, r.status_code, r.text)
        ses[u] = se
    yield s, ses
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def _post(se, s, pid, cuerpo):
    return se.post(f"{s.base}/api/projects/{pid}/aex-registro", json=cuerpo, timeout=15)


def test_admin_registra_y_el_usuario_sale_de_la_sesion(entorno):
    s, ses = entorno
    antes = len(_eventos(s, PA))
    # el cliente intenta decir quien es: se ignora
    r = _post(ses["adm"], s, PA, _cuerpo(username="otro", usuario="otro", u="otro"))
    assert r.status_code == 200, r.text
    ev = _eventos(s, PA)
    assert len(ev) == antes + 1
    pid, doc_type, usuario, accion, detalle, ip = ev[-1]
    assert usuario == "adm"
    assert accion == "aex_generado" and doc_type == "AEX"
    assert HASH in detalle and "384" in detalle and "AEX-EMQC-001-OQ" in detalle
    assert "otro" not in detalle


# modelo nuevo (accion registrar_ejecucion: administrador y analista miembros; el analista tambien genera el AEX, ver
# test_permisos_rutas_proyecto): el auditor ve el proyecto pero no registra: 403; una sesion de cliente
# (preexistente, con o sin fila) se rechaza como sesion invalida: 401)
@pytest.mark.parametrize("rol,esperado", [("adm", 200), ("aud", 403), ("cread", 401), ("cnone", 401), ("sin_sesion", 401)])
def test_permisos_por_rol(entorno, rol, esperado):
    s, ses = entorno
    n0 = len(_eventos(s))
    r = _post(ses[rol], s, PA, _cuerpo())
    assert r.status_code == esperado, (rol, r.status_code, r.text[:200])
    assert len(_eventos(s)) == n0 + (1 if esperado == 200 else 0)


def test_proyecto_ajeno_sin_acceso(entorno):
    s, ses = entorno
    n0 = len(_eventos(s))
    assert _post(ses["cread"], s, PB, _cuerpo()).status_code == 401      # sesion de cliente: 401
    assert _post(ses["aud"], s, PB, _cuerpo()).status_code == 404        # control: miembro de otro proyecto -> 404 sin_acceso
    assert _post(ses["adm"], s, "no-es-un-proyecto", _cuerpo()).status_code == 404
    assert len(_eventos(s)) == n0


@pytest.mark.parametrize("mal", [
    {"pdf_sha256": "XYZ"},
    {"pdf_sha256": "A" * 64},               # solo minusculas
    {"pdf_sha256": "a" * 63},
    {"pdf_sha256": 123},
    {"evidencias": -1},
    {"evidencias": 10 ** 9},
    {"evidencias": "384"},
    {"evidencias": True},
    {"pdf_bytes": 0},
    {"pdf_bytes": "x"},
    {"codigo": ""},
    {"codigo": "x" * 200},
    {"codigo": "AEX\n<script>"},
    {"protocolo": "p" * 200},
    {"calidad": 5},
    {"ancho_max": 10 ** 7},
])
def test_entrada_invalida_se_rechaza(entorno, mal):
    s, ses = entorno
    n0 = len(_eventos(s))
    r = _post(ses["adm"], s, PA, _cuerpo(**mal))
    assert r.status_code == 400, (mal, r.status_code, r.text[:200])
    assert len(_eventos(s)) == n0


def test_cuerpo_enorme_o_no_json(entorno):
    s, ses = entorno
    n0 = len(_eventos(s))
    r = ses["adm"].post(f"{s.base}/api/projects/{PA}/aex-registro", data=b"x" * 50000,
                        headers={"Content-Type": "application/json"}, timeout=15)
    assert r.status_code in (400, 413)
    r = ses["adm"].post(f"{s.base}/api/projects/{PA}/aex-registro", data=b"no es json",
                        headers={"Content-Type": "application/json"}, timeout=15)
    assert r.status_code == 400
    r = _post(ses["adm"], s, PA, ["lista"])
    assert r.status_code == 400
    assert len(_eventos(s)) == n0


def test_get_no_existe_y_no_borra_nada(entorno):
    s, ses = entorno
    r = ses["adm"].get(f"{s.base}/api/projects/{PA}/aex-registro", timeout=10)
    assert r.status_code in (404, 405)


def test_sin_sql_armado_con_texto_del_cliente(entorno):
    s, ses = entorno
    r = _post(ses["adm"], s, PA, _cuerpo(codigo="AEX-1'; DROP TABLE audit_events;--"))
    assert r.status_code == 400   # el codigo solo admite letras, numeros, punto, guion y espacio
    con = _con(s)
    try:
        con.execute("SELECT COUNT(*) FROM audit_events").fetchone()
    finally:
        con.close()
