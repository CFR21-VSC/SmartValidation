"""
Nucleo de permisos (Task 2): decidir() / autorizado() / _exigir, rol analista, token sin claves no firmadas.

Aislamiento: las pruebas de decidir() y del token usan una base SQLite EN MEMORIA con el DDL minimo de
users, projects, project_access y auth_sessions (decidir recibe la conexion por parametro y
_validate_token_against_db usa _get_db(), que se reemplaza por esa conexion). La prueba de alta de
analista levanta un server.py real con base descartable (puertos 12650-12699).
"""
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import tempfile
import time
import uuid

import pytest
import requests

import test_hallazgos_servidor as _th
from test_hallazgos_servidor import srvmod, _Handler, Srv  # noqa: F401  (srvmod es fixture)

P = "proj_1700000000_aaaaaa"

DDL = """
CREATE TABLE users (id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, display_name TEXT, email TEXT,
    password_hash TEXT, pin_hash TEXT, pin_set INTEGER DEFAULT 0, role TEXT NOT NULL DEFAULT 'client',
    is_active INTEGER DEFAULT 1, is_superadmin INTEGER DEFAULT 0);
CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE project_access (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, project_id TEXT NOT NULL,
    access_level TEXT DEFAULT 'read', UNIQUE(user_id, project_id));
CREATE TABLE auth_sessions (nonce TEXT PRIMARY KEY, username TEXT NOT NULL, created_at REAL NOT NULL, ip TEXT);
"""

# identidad -> (username, role, is_superadmin, miembro de P)
USUARIOS = {
    "SA": ("sa", "admin", 1, False),
    "ADM": ("adm", "admin", 0, True),
    "ADM_NO": ("adm_no", "admin", 0, False),
    "ANA": ("ana", "analyst", 0, True),
    "ANA_NO": ("ana_no", "analyst", 0, False),
    "AUD": ("aud", "auditor", 0, True),
    "AUD_NO": ("aud_no", "auditor", 0, False),
    "CLI": ("cli", "client", 0, True),
    "RARO": ("raro", "operador", 0, True),
}


def _crear_db():
    con = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.executescript(DDL)
    con.execute("INSERT INTO projects (id, name) VALUES (?, ?)", (P, "P"))
    for ident, (u, role, sa, miembro) in USUARIOS.items():
        uid = "id-" + u
        con.execute("INSERT INTO users (id, username, display_name, role, is_active, is_superadmin) "
                    "VALUES (?,?,?,?,1,?)", (uid, u, "Nombre " + u, role, sa))
        if miembro:
            con.execute("INSERT INTO project_access (user_id, project_id) VALUES (?, ?)", (uid, P))
    return con


@pytest.fixture()
def db():
    con = _crear_db()
    yield con
    con.close()


def _user(ident):
    if ident == "DEV":
        return {"u": "dev", "d": "Desarrollador", "r": "admin", "__dev": True}
    u, role, sa, _ = USUARIOS[ident]
    return {"u": u, "d": u, "r": role, "sa": bool(sa)}


OK, SP, SAT, NA, SS = "ok", "sin_permiso", "superadmin_sin_tareas", "sin_acceso", "sin_sesion"

ACC_PROYECTO = ("ver_proyecto", "ver_miembros", "administrar_accesos", "editar_datos_proyecto", "listar_documentos",
                "leer_documentos", "escribir_documentos", "enviar_a_firmas", "leer_ejecucion",
                "registrar_ejecucion", "borrar_ejecuciones", "leer_reporte_ejecuciones", "exportar_proyecto",
                "confirmar_dictamen", "ver_ficha", "editar_ficha", "confirmar_estado_ficha", "emitir_tablero", "borrar_proyecto")
ACC_GLOBAL = ("listar_proyectos", "crear_proyecto", "gestionar_usuarios", "ver_auditoria", "configurar_sistema",
              "usar_ia", "usar_analitica", "usar_captura_movil", "usar_mapeo")

# Acciones de proyecto, en el orden de ACC_PROYECTO (leer_documentos SIN doc_type; administrar_accesos SIN rol_destino)
ESPERADO_PROYECTO = {
    "SA":  [OK, OK, OK, OK, SAT, SAT, SAT, SAT, SAT, SAT, SAT, SAT, SAT, SAT, OK, OK, SAT, SAT, OK],
    "ADM": [OK, OK, OK, OK, OK, OK, OK, OK, OK, OK, OK, OK, OK, OK, OK, OK, OK, OK, SP],
    "DEV": [OK, OK, OK, OK, OK, OK, OK, OK, OK, OK, OK, OK, OK, OK, OK, OK, OK, OK, SP],
    "ANA": [OK, SP, SP, SP, OK, SP, SP, SP, OK, OK, SP, OK, SP, SP, OK, SP, SP, OK, SP],
    "AUD": [OK, SP, SP, SP, SP, SP, SP, SP, SP, SP, SP, OK, SP, SP, SP, SP, SP, SP, SP],
    # no miembros, cliente (aunque tenga fila) y rol desconocido: 404 salvo la exclusiva de SA
    "ADM_NO": [NA] * 18 + [SP],
    "ANA_NO": [NA] * 18 + [SP],
    "AUD_NO": [NA] * 18 + [SP],
    "CLI":    [NA] * 18 + [SP],
    "RARO":   [NA] * 18 + [SP],
}
ESPERADO_GLOBAL = {
    "SA":   [OK, OK, OK, OK, OK, SAT, SAT, SAT, SAT],
    "ADM":  [OK, OK, SP, OK, OK, OK, OK, OK, OK],
    "DEV":  [OK, OK, SP, OK, OK, OK, OK, OK, OK],
    "ANA":  [OK, SP, SP, SP, SP, SP, SP, OK, SP],
    "AUD":  [OK, SP, SP, SP, SP, SP, SP, SP, SP],
    "CLI":  [SP] * 9,
    "RARO": [SP] * 9,
}


def test_catalogo_de_acciones(srvmod):
    assert srvmod.ACCIONES_PROYECTO == frozenset(ACC_PROYECTO)
    assert srvmod.ACCIONES_GLOBALES == frozenset(ACC_GLOBAL)
    assert srvmod._ACCIONES_SOLO_SUPERADMIN == frozenset({"borrar_proyecto", "gestionar_usuarios"})
    assert srvmod.ROLES_VALIDOS == ("admin", "analyst", "auditor", "client")
    assert srvmod.ROLES_DE_TRABAJO == frozenset({"admin", "analyst", "auditor"})
    assert srvmod.ROLES_CON_CLAVE == srvmod.ROLES_DE_TRABAJO
    assert srvmod.TIPOS_PROTOCOLO == frozenset({"PIQ", "POQ", "PPQ", "EVPROT"})
    assert (srvmod.PERMITIDO, srvmod.SIN_SESION, srvmod.SIN_ACCESO, srvmod.SIN_PERMISO,
            srvmod.SUPERADMIN_SIN_TAREAS) == (OK, SS, NA, SP, SAT)


@pytest.mark.parametrize("ident", sorted(ESPERADO_PROYECTO))
def test_decidir_matriz_completa_proyecto(srvmod, db, ident):
    for accion, esperado in zip(ACC_PROYECTO, ESPERADO_PROYECTO[ident]):
        got = srvmod.decidir(db, _user(ident), accion, P)
        assert got == esperado, (ident, accion, got, esperado)
        assert srvmod.autorizado(db, _user(ident), accion, P) is (esperado == OK)


@pytest.mark.parametrize("ident", sorted(ESPERADO_GLOBAL))
def test_decidir_matriz_completa_global(srvmod, db, ident):
    for accion, esperado in zip(ACC_GLOBAL, ESPERADO_GLOBAL[ident]):
        got = srvmod.decidir(db, _user(ident), accion)
        assert got == esperado, (ident, accion, got, esperado)


def test_decidir_matriz_completa_rol_destino(srvmod, db):
    """administrar_accesos con rol_destino: SA siempre; ADM/DEV solo analyst y auditor; el resto no cambia."""
    casos = {
        # identidad: {rol_destino: esperado}
        "SA":     {None: OK, "analyst": OK, "auditor": OK, "admin": OK, "client": OK},
        "ADM":    {None: OK, "analyst": OK, "auditor": OK, "admin": SP, "client": SP, "operador": SP, "": SP},
        "DEV":    {None: OK, "analyst": OK, "auditor": OK, "admin": SP, "client": SP},
        "ANA":    {None: SP, "analyst": SP, "auditor": SP},
        "AUD":    {None: SP, "analyst": SP, "auditor": SP},
        "ADM_NO": {None: NA, "analyst": NA, "admin": NA},
        "ANA_NO": {"analyst": NA},
        "CLI":    {"analyst": NA},
        "RARO":   {"analyst": NA},
    }
    for ident, filas in casos.items():
        for rd, esperado in filas.items():
            got = srvmod.decidir(db, _user(ident), "administrar_accesos", P, rol_destino=rd)
            assert got == esperado, (ident, rd, got, esperado)
    # rol_destino no cambia ninguna otra accion
    assert srvmod.decidir(db, _user("ADM"), "ver_miembros", P, rol_destino="admin") == OK
    # solo palabra clave
    with pytest.raises(TypeError):
        srvmod.decidir(db, _user("ADM"), "administrar_accesos", P, None, "analyst")


def test_admin_asigna_solo_analistas_y_auditores(srvmod, db):
    d = srvmod.decidir
    # ADM miembro: analista y auditor si; admin (incluido el superadministrador, que es role admin) y cliente no
    assert d(db, _user("ADM"), "administrar_accesos", P, rol_destino="analyst") == OK
    assert d(db, _user("ADM"), "administrar_accesos", P, rol_destino="auditor") == OK
    assert d(db, _user("ADM"), "administrar_accesos", P, rol_destino="admin") == SP
    assert d(db, _user("ADM"), "administrar_accesos", P, rol_destino="client") == SP
    # sin rol_destino el manejador todavia no decidio: ok (debe volver a llamar con el rol real)
    assert d(db, _user("ADM"), "administrar_accesos", P) == OK
    # ADM que no es miembro: 404, sin importar el destino
    assert d(db, _user("ADM_NO"), "administrar_accesos", P, rol_destino="analyst") == NA
    # ANA y AUD miembros: 403
    assert d(db, _user("ANA"), "administrar_accesos", P, rol_destino="analyst") == SP
    assert d(db, _user("AUD"), "administrar_accesos", P, rol_destino="auditor") == SP
    # SA: cualquier rol, en cualquier proyecto que exista; en uno inexistente, 404
    for rd in ("analyst", "auditor", "admin", "client"):
        assert d(db, _user("SA"), "administrar_accesos", P, rol_destino=rd) == OK
    assert d(db, _user("SA"), "administrar_accesos", "proj_9999999999_zzzzzz", rol_destino="analyst") == NA
    # DEV actua como administrador miembro
    assert d(db, _user("DEV"), "administrar_accesos", P, rol_destino="auditor") == OK
    assert d(db, _user("DEV"), "administrar_accesos", P, rol_destino="admin") == SP
    # ADM sobre proyecto inexistente: 404 aun con destino valido
    assert d(db, _user("ADM"), "administrar_accesos", "proj_9999999999_zzzzzz", rol_destino="analyst") == NA


def test_sin_identidad_es_sin_sesion(srvmod, db):
    for u in (None, {}, [], "x", {"__superseded": True}):
        assert srvmod.decidir(db, u, "ver_proyecto", P) == SS
        assert srvmod.decidir(db, u, "listar_proyectos") == SS


def test_analista_tipos(srvmod, db):
    ana = _user("ANA")
    d = srvmod.decidir
    assert d(db, ana, "leer_documentos", P, doc_type="piq") == OK
    assert d(db, ana, "leer_documentos", P, doc_type="EVPROT") == OK
    assert d(db, ana, "leer_documentos", P, doc_type="URS") == SP
    assert d(db, ana, "leer_documentos", P) == SP
    assert d(db, ana, "listar_documentos", P) == OK
    # el administrador no tiene restriccion de tipo
    assert d(db, _user("ADM"), "leer_documentos", P, doc_type="URS") == OK


def test_inexistente_e_id_invalido_son_sin_acceso(srvmod, db):
    for pid in ("proj_9999999999_zzzzzz", "../x", "", None):
        assert srvmod.decidir(db, _user("ADM"), "ver_proyecto", pid) == NA, pid
    assert srvmod.decidir(db, _user("SA"), "ver_proyecto", "proj_9999999999_zzzzzz") == NA
    assert srvmod.decidir(db, _user("SA"), "ver_proyecto", "../x") == NA


def test_exclusivas_de_sa_no_consultan_proyecto(srvmod, db):
    for pid in ("proj_9999999999_zzzzzz", P):
        assert srvmod.decidir(db, _user("ADM_NO"), "borrar_proyecto", pid) == SP
    assert srvmod.decidir(db, _user("ADM"), "gestionar_usuarios") == SP


def test_superadmin_con_fila_igual_no_trabaja(srvmod, db):
    db.execute("INSERT INTO project_access (user_id, project_id) VALUES ('id-sa', ?)", (P,))
    assert srvmod.decidir(db, _user("SA"), "registrar_ejecucion", P) == SAT


def test_usuario_inactivo_no_es_miembro(srvmod, db):
    db.execute("UPDATE users SET is_active=0 WHERE username='adm'")
    assert srvmod.decidir(db, _user("ADM"), "ver_proyecto", P) == NA
    assert srvmod._es_miembro(db, "adm", P) is False


def test_accion_desconocida_falla_cerrado(srvmod, db, capsys):
    assert srvmod.decidir(db, _user("ADM"), "leer", P) == SP
    assert srvmod.decidir(db, _user("SA"), "leer", P) == SP
    assert "[PERMISOS] accion desconocida" in capsys.readouterr().out


class _DbRoto:
    def execute(self, sql, *a, **k):
        if sql.strip().upper() == "ROLLBACK":
            return None
        raise sqlite3.OperationalError("base rota")


def test_error_de_base_falla_cerrado(srvmod):
    assert srvmod.decidir(_DbRoto(), _user("ADM"), "ver_proyecto", P) == NA
    assert srvmod.decidir(_DbRoto(), _user("SA"), "ver_proyecto", P) == NA
    # las acciones globales dependen solo del rol (no consultan la base)
    assert srvmod.decidir(_DbRoto(), _user("ADM"), "listar_proyectos") == OK
    assert srvmod.decidir(_DbRoto(), _user("CLI"), "listar_proyectos") == SP
    assert srvmod._proyectos_visibles(_DbRoto(), _user("ADM")) == []


def test_proyectos_visibles(srvmod, db):
    db.execute("INSERT INTO projects (id, name) VALUES ('proj_1700000001_bbbbbb', 'B')")
    db.execute("INSERT INTO project_access (user_id, project_id) VALUES ('id-adm', 'proj_1700000001_bbbbbb')")
    assert srvmod._proyectos_visibles(db, _user("SA")) is None
    assert srvmod._proyectos_visibles(db, _user("DEV")) is None
    assert sorted(srvmod._proyectos_visibles(db, _user("ADM"))) == sorted([P, "proj_1700000001_bbbbbb"])
    assert srvmod._proyectos_visibles(db, _user("ANA")) == [P]
    assert srvmod._proyectos_visibles(db, _user("ADM_NO")) == []
    assert srvmod._proyectos_visibles(db, _user("CLI")) == []
    assert srvmod._proyectos_visibles(db, _user("RARO")) == []
    assert srvmod._proyectos_visibles(db, None) == []


def test_tipos_documento_visibles(srvmod):
    assert srvmod._tipos_documento_visibles(_user("ANA")) == srvmod.TIPOS_PROTOCOLO
    assert srvmod._tipos_documento_visibles(_user("ADM")) is None
    assert srvmod._tipos_documento_visibles(_user("DEV")) is None


def test_identidad(srvmod):
    assert srvmod._identidad(None) is None
    assert srvmod._identidad({}) is None
    assert srvmod._identidad({"__superseded": True}) is None
    assert srvmod._identidad("x") is None
    i = srvmod._identidad({"u": "dev", "r": "admin", "__dev": True})
    assert i["dev"] is True and i["sa"] is False and i["role"] == "admin" and i["username"] == "dev"
    # solo True exacto cuenta como DEV
    for v in (1, "true", "yes", [1]):
        assert srvmod._identidad({"u": "x", "r": "admin", "__dev": v})["dev"] is False
    assert srvmod._identidad({"u": "x", "r": "admin", "sa": True})["sa"] is True
    assert srvmod._identidad({"u": "x", "r": "admin", "sa": 1})["sa"] is False


def test_respuestas_denegadas_exactas(srvmod):
    assert srvmod._respuesta_denegada("sin_sesion") == (401, {"ok": False, "error": "No autenticado"})
    assert srvmod._respuesta_denegada("sin_acceso") == (
        404, {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"})
    assert srvmod._respuesta_denegada("sin_permiso") == (
        403, {"ok": False, "reason": "sin_permiso", "error": "Tu rol no permite esta acción."})
    assert srvmod._respuesta_denegada("superadmin_sin_tareas") == (403, {
        "ok": False, "reason": "superadmin_sin_tareas",
        "error": "La cuenta de superadministración no trabaja dentro de los proyectos. "
                 "Para trabajar, entrá con tu cuenta de trabajo."})
    # decision desconocida: falla cerrada como sin_permiso
    assert srvmod._respuesta_denegada("lo-que-sea")[0] == 403


def test_exigir(srvmod, db):
    enviados = []

    class H(srvmod.SyncHandler):
        def __init__(self):  # sin socket
            pass

        def _send_json(self, status, body, *a, **k):
            enviados.append((status, body))

    h = H()
    assert h._exigir(db, _user("ADM"), "ver_proyecto", P) is True
    assert enviados == []
    assert h._exigir(db, _user("AUD"), "escribir_documentos", P) is False
    assert enviados[-1][0] == 403 and enviados[-1][1]["reason"] == "sin_permiso"
    assert h._exigir(db, _user("ADM_NO"), "ver_proyecto", P) is False
    assert enviados[-1][0] == 404 and enviados[-1][1]["reason"] == "sin_acceso"
    assert h._exigir(db, None, "ver_proyecto", P) is False
    assert enviados[-1][0] == 401
    assert h._exigir(db, _user("SA"), "registrar_ejecucion", P) is False
    assert enviados[-1][1]["reason"] == "superadmin_sin_tareas"
    assert h._exigir(db, _user("ANA"), "leer_documentos", P, doc_type="PIQ") is True
    assert h._exigir(db, _user("ADM"), "administrar_accesos", P, rol_destino="admin") is False


# ── token ──────────────────────────────────────────────────────────────────────

def _token_payload(con, username="adm", **extra):
    nonce = uuid.uuid4().hex[:16]
    con.execute("INSERT INTO auth_sessions (nonce, username, created_at) VALUES (?,?,?)", (nonce, username, time.time()))
    role = con.execute("SELECT role FROM users WHERE username=?", (username,)).fetchone()["role"]
    p = {"u": username, "d": "NombreDelToken", "r": role, "e": int(time.time()) + 3600, "n": nonce, "s": "firma"}
    p.update(extra)
    return p


def test_token_con_claves_extra_se_descartan(srvmod, db, monkeypatch):
    monkeypatch.setattr(srvmod, "_get_db", lambda: db)
    p = _token_payload(db, "adm", **{"__dev": True, "sa": True, "__superseded": True, "extra": 1})
    out = srvmod._validate_token_against_db(p)
    assert "__dev" not in out and "__superseded" not in out and "extra" not in out
    assert out["sa"] is False                      # el valor de la base, no el del token
    assert out["u"] == "adm" and out["r"] == "admin" and out["n"] == p["n"] and out["e"] == p["e"]
    assert srvmod._identidad(out)["dev"] is False
    # el superadministrador de verdad sigue siendo sa
    p2 = _token_payload(db, "sa")
    assert srvmod._validate_token_against_db(p2)["sa"] is True


def test_token_nombre_visible_sale_de_la_base(srvmod, db, monkeypatch):
    monkeypatch.setattr(srvmod, "_get_db", lambda: db)
    p = _token_payload(db, "adm", d="Nombre Falso del Token")
    assert srvmod._validate_token_against_db(p)["d"] == "Nombre adm"
    # sin display_name en la base: el usuario
    db.execute("UPDATE users SET display_name=NULL WHERE username='adm'")
    assert srvmod._validate_token_against_db(_token_payload(db, "adm", d="Falso"))["d"] == "adm"
    # cambio de nombre en la base: vale el siguiente pedido, sin reemitir el token
    db.execute("UPDATE users SET display_name='Nuevo Nombre' WHERE username='adm'")
    assert srvmod._validate_token_against_db(_token_payload(db, "adm"))["d"] == "Nuevo Nombre"


def test_token_sesion_reemplazada_y_rol_distinto_siguen_igual(srvmod, db, monkeypatch):
    monkeypatch.setattr(srvmod, "_get_db", lambda: db)
    p = _token_payload(db, "adm")
    db.execute("DELETE FROM auth_sessions WHERE nonce=?", (p["n"],))
    assert srvmod._validate_token_against_db(p) == srvmod._AUTH_SUPERSEDED
    p = _token_payload(db, "adm")
    p["r"] = "auditor"
    assert srvmod._validate_token_against_db(p) == {}


def test_dev_marca_identidad(srvmod, monkeypatch):
    monkeypatch.setenv("ALLOW_NO_AUTH", "true")
    u = srvmod._check_auth(_Handler("127.0.0.1"))
    assert u == {"u": "dev", "d": "Desarrollador", "r": "admin", "__dev": True}
    assert srvmod._identidad(u)["dev"] is True
    # fuera de loopback, nada
    assert srvmod._check_auth(_Handler("192.168.1.50")) == {}


# ── servidor real: alta de analista ───────────────────────────────────────────

def _puerto_en_rango():
    for p in range(12650, 12700):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    raise RuntimeError("sin puertos libres en 12650-12699")


def _pbkdf2(p):
    salt = os.urandom(16)
    return "pbkdf2_sha256$1000$%s$%s" % (salt.hex(), hashlib.pbkdf2_hmac("sha256", p.encode(), salt, 1000).hex())


def test_crear_usuario_analista(monkeypatch):
    monkeypatch.setattr(_th, "_free_port", _puerto_en_rango)
    d = tempfile.mkdtemp(prefix="sv_nucleo_")
    s = Srv(d, AUTH_SECRET_KEY="n" * 40)
    try:
        con = sqlite3.connect(s.db_path, timeout=10)
        now = time.time()
        con.execute("INSERT INTO users (id,username,display_name,password_hash,role,is_active,is_superadmin,pin_set,"
                    "failed_attempts,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (str(uuid.uuid4()), "sa", "Super", _pbkdf2("clave-sa-1234"), "admin", 1, 1, 1, 0, now, now))
        con.commit()
        con.close()
        sa = requests.Session()
        r = sa.post(s.base + "/auth/login", json={"username": "sa", "password": "clave-sa-1234"}, timeout=10)
        assert r.status_code == 200, r.text
        h = {"Origin": s.base}
        r = sa.post(s.base + "/admin/users", headers=h, timeout=10,
                    json={"username": "ana1", "display_name": "Ana Uno", "role": "analyst",
                          "password": "clave-ana-1234"})
        assert r.status_code == 201, r.text
        assert r.json()["role"] == "analyst"
        # rol invalido
        r = sa.post(s.base + "/admin/users", headers=h, timeout=10,
                    json={"username": "x1", "role": "operador", "password": "clave-x-12345"})
        assert r.status_code == 400
        # el analista sin contrasena no se crea
        r = sa.post(s.base + "/admin/users", headers=h, timeout=10, json={"username": "x2", "role": "analyst"})
        assert r.status_code == 400
        # filtro por rol
        r = sa.get(s.base + "/admin/users?role=analyst", timeout=10)
        assert r.status_code == 200
        assert [u["username"] for u in r.json()["users"]] == ["ana1"]
        # el analista entra y la sesion dice analyst
        an = requests.Session()
        r = an.post(s.base + "/auth/login", json={"username": "ana1", "password": "clave-ana-1234"}, timeout=10)
        assert r.status_code == 200, r.text
        r = an.get(s.base + "/auth/session", timeout=10)
        assert r.status_code == 200 and r.json().get("role") == "analyst", r.text
        # cambio de contrasena (primer ingreso: no pide la actual)
        r = an.post(s.base + "/auth/change-credentials", headers=h, json={"new_password": "otra-clave-9876"}, timeout=10)
        assert r.status_code == 200, r.text
        # y un cambio de rol de usuario existente a analyst
        uid = [u["id"] for u in sa.get(s.base + "/admin/users", timeout=10).json()["users"] if u["username"] == "ana1"][0]
        r = sa.patch(s.base + f"/admin/users/{uid}", headers=h, json={"role": "operador"}, timeout=10)
        assert r.status_code == 400
    finally:
        s.stop()
        shutil.rmtree(d, ignore_errors=True)
