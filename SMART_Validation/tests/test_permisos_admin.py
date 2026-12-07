"""
Task 11 (roles y proyectos privados): administracion de usuarios, accesos por proyecto, auditoria y
superadministrador invisible.

Pruebas puntuales que la matriz (test_permisos_matriz.py) no cubre. server.py real en un proceso aparte, base
descartable, puertos 13250-13299 (nunca el servidor real).
"""
import csv
import io
import json
import random
import shutil
import socket
import sqlite3
import tempfile
import time

import pytest
import requests

import test_hallazgos_servidor as _hs
from _permisos_helper import cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario
from test_hallazgos_servidor import Srv

SECRET = "t" * 40
RANGO = range(13250, 13300)
P1 = "proj_1950000001_aaaaaa"
P2 = "proj_1950000002_bbbbbb"
P3 = "proj_1950000003_cccccc"

USUARIOS = {"sa_u": ("admin", True), "adm_a": ("admin", False), "adm_b": ("admin", False),
            "adm_c": ("admin", False), "ana_a": ("analyst", False), "ana_b": ("analyst", False),
            "aud_a": ("auditor", False), "aud_b": ("auditor", False), "cli_a": ("client", False),
            "raro_a": ("rol_raro", False)}

RECHAZO_PERMISO = (403, "sin_permiso")
RECHAZO_ACCESO = (404, "sin_acceso")


def _puerto():
    cand = list(RANGO)
    random.shuffle(cand)
    for p in cand:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as c:
            c.settimeout(0.3)
            if c.connect_ex(("127.0.0.1", p)) == 0:
                continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                s.bind(("0.0.0.0", p))
            except OSError:
                continue
        return p
    raise RuntimeError("no hay puertos libres en 13250-13299")


def _levantar(tmp, **env):
    original = _hs._free_port
    _hs._free_port = _puerto
    try:
        for _ in range(6):
            srv = Srv(tmp, ANTHROPIC_API_KEY="", **env)
            time.sleep(0.6)
            if srv.proc.poll() is None:
                return srv
            srv.stop()
        raise RuntimeError("no se pudo levantar server.py en 13250-13299")
    finally:
        _hs._free_port = original


class Ent:
    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="sv_admin_")
        self.srv = _levantar(self.tmp, AUTH_SECRET_KEY=SECRET)
        self.db = self.srv.db_path
        self.ids = {}
        for u, (rol, sa) in USUARIOS.items():
            self.ids[u] = sembrar_usuario(self.db, u, rol, superadmin=sa)
        for p in (P1, P2, P3):
            sembrar_proyecto(self.db, p, "Proyecto " + p[-6:])
        for u in ("adm_a", "ana_a", "aud_a"):
            dar_acceso(self.db, u, P1)
        dar_acceso(self.db, "adm_b", P2)

    def con(self):
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def llamar(self, usuario, metodo, ruta, cuerpo=None):
        h = {"Cookie": "smart_token=" + cookie_para(self.db, SECRET, usuario)["smart_token"]} if usuario else {}
        kw = {"json": cuerpo} if cuerpo is not None else {}
        return requests.request(metodo, self.srv.base + ruta, headers=h, allow_redirects=False, timeout=40, **kw)

    def fila(self, sql, args=()):
        c = self.con()
        try:
            return c.execute(sql, args).fetchone()
        finally:
            c.close()

    def todas(self, sql, args=()):
        c = self.con()
        try:
            return [tuple(r) for r in c.execute(sql, args).fetchall()]
        finally:
            c.close()

    def ejecutar(self, sql, args=()):
        c = self.con()
        try:
            c.execute(sql, args)
            c.commit()
        finally:
            c.close()

    def miembro(self, usuario, proyecto):
        return self.fila("SELECT 1 FROM project_access WHERE project_id=? AND user_id=?",
                         (proyecto, self.ids[usuario])) is not None

    def cerrar(self):
        self.srv.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


@pytest.fixture(scope="module")
def ent():
    e = Ent()
    yield e
    e.cerrar()


def _razon(r):
    try:
        return r.json().get("reason")
    except Exception:
        return None


def _esperar(r, estado, razon=None):
    assert r.status_code == estado and (razon is None or _razon(r) == razon), (r.status_code, r.text[:300])


def _nuevo(ent, nombre, rol, **kw):
    ent.ids[nombre] = sembrar_usuario(ent.db, nombre, rol, **kw)
    return ent.ids[nombre]


# ───────────────────────── gestion de usuarios: solo el superadministrador ─────────────────────────

def test_admin_no_gestiona_usuarios_ni_accesos(ent):
    uid = ent.ids["ana_b"]
    llamadas = (("GET", "/admin/users", None), ("GET", f"/admin/users/{uid}", None),
                ("POST", "/admin/users", {"username": "x_nuevo", "password": "Clave-valida-123", "role": "analyst"}),
                ("PATCH", f"/admin/users/{uid}", {"display_name": "Otro"}),
                ("DELETE", f"/admin/users/{uid}", None),
                ("POST", f"/admin/users/{uid}/unlock", {}),
                ("POST", f"/admin/users/{uid}/password", {"password": "Clave-valida-123"}),
                ("POST", f"/admin/users/{uid}/pin", {"pin": "123456"}))
    for usuario in ("adm_a", "ana_a", "aud_a", "raro_a"):
        for metodo, ruta, cuerpo in llamadas:
            r = ent.llamar(usuario, metodo, ruta, cuerpo)
            _esperar(r, 403, "sin_permiso")
            assert r.json()["error"] == "Tu rol no permite esta acción."
    # una sesion de cliente (preexistente) ya no llega a decidir permisos: 401 como sesion invalida
    for metodo, ruta, cuerpo in llamadas:
        _esperar(ent.llamar("cli_a", metodo, ruta, cuerpo), 401)
    assert ent.fila("SELECT 1 FROM users WHERE username='x_nuevo'") is None
    assert ent.fila("SELECT display_name FROM users WHERE username='ana_b'")["display_name"] == "Nombre ana_b"
    # un /admin/ cualquiera, sin ruta: el no administrador recibe el cuerpo canonico; sin sesion, 401
    for usuario in ("ana_a", "aud_a"):
        for metodo in ("GET", "POST", "DELETE", "PATCH"):
            _esperar(ent.llamar(usuario, metodo, "/admin/no-existe", {} if metodo != "GET" else None), 403,
                     "sin_permiso")
    for metodo in ("GET", "POST", "DELETE", "PATCH"):
        _esperar(ent.llamar("cli_a", metodo, "/admin/no-existe", {} if metodo != "GET" else None), 401)
    assert ent.llamar(None, "GET", "/admin/users").status_code == 401


def test_superadmin_gestiona_usuarios(ent):
    r = ent.llamar("sa_u", "GET", "/admin/users")
    assert r.status_code == 200 and {u["username"] for u in r.json()["users"]} >= set(USUARIOS)
    assert ent.llamar("sa_u", "GET", f"/admin/users/{ent.ids['ana_b']}").status_code == 200
    r = ent.llamar("sa_u", "POST", "/admin/users",
                   {"username": "creado_sa", "password": "Clave-valida-123", "role": "analyst"})
    assert r.status_code == 201, r.text


# ───────────────────────── dar y quitar acceso (superadministrador) ─────────────────────────

def test_superadmin_da_y_quita_acceso_a_analista(ent):
    uid = ent.ids["ana_b"]
    r = ent.llamar("sa_u", "POST", f"/admin/users/{uid}/access", {"project_id": P3})
    assert r.status_code == 200 and r.json() == {"ok": True}, r.text
    assert ent.miembro("ana_b", P3)
    fila = ent.fila("SELECT access_level, granted_by FROM project_access WHERE project_id=? AND user_id=?", (P3, uid))
    assert fila["access_level"] == "read" and fila["granted_by"] == "sa_u"
    r = ent.llamar("sa_u", "GET", f"/admin/users/{uid}")
    assert any(a["project_id"] == P3 for a in r.json()["user"]["access"])
    assert ent.llamar("ana_b", "GET", f"/api/projects/{P3}").status_code == 200
    ev = ent.fila("SELECT username, detail FROM audit_events WHERE action='admin_access_grant' AND project_id=? "
                  "ORDER BY id DESC", (P3,))
    assert ev["username"] == "sa_u" and "ana_b" in ev["detail"]
    r = ent.llamar("sa_u", "DELETE", f"/admin/users/{uid}/access/{P3}")
    assert r.status_code == 200 and r.json()["ok"] is True
    assert not ent.miembro("ana_b", P3)
    _esperar(ent.llamar("ana_b", "GET", f"/api/projects/{P3}"), 404, "sin_acceso")
    ev = ent.fila("SELECT username, detail FROM audit_events WHERE action='admin_access_revoke' AND project_id=? "
                  "ORDER BY id DESC", (P3,))
    assert ev["username"] == "sa_u" and "ana_b" in ev["detail"]
    # el superadministrador puede darle acceso tambien a otro administrador
    r = ent.llamar("sa_u", "POST", f"/admin/users/{ent.ids['adm_c']}/access", {"project_id": P3})
    assert r.status_code == 200, r.text
    ent.llamar("sa_u", "DELETE", f"/admin/users/{ent.ids['adm_c']}/access/{P3}")


def test_no_se_da_acceso_a_superadmin_ni_a_cliente_400(ent):
    r = ent.llamar("sa_u", "POST", f"/admin/users/{ent.ids['sa_u']}/access", {"project_id": P3})
    assert r.status_code == 400 and "superadministrador no trabaja en proyectos" in r.json()["error"], r.text
    r = ent.llamar("sa_u", "POST", f"/admin/users/{ent.ids['cli_a']}/access", {"project_id": P3})
    assert r.status_code == 400 and "Los clientes no entran a SMART Validation" in r.json()["error"], r.text
    r = ent.llamar("sa_u", "POST", f"/admin/users/{ent.ids['raro_a']}/access", {"project_id": P3})
    assert r.status_code == 400, r.text
    r = ent.llamar("sa_u", "POST", "/admin/users/00000000-0000-4000-8000-000000000000/access", {"project_id": P3})
    _esperar(r, 404)
    assert r.json()["error"] == "Usuario no encontrado"
    r = ent.llamar("sa_u", "POST", f"/admin/users/{ent.ids['ana_b']}/access", {"project_id": "../x"})
    _esperar(r, 404, "sin_acceso")
    r = ent.llamar("sa_u", "POST", f"/admin/users/{ent.ids['ana_b']}/access", {"project_id": "proj_1_zzzzzz"})
    _esperar(r, 404, "sin_acceso")
    for u in ("sa_u", "cli_a", "raro_a"):
        assert not ent.miembro(u, P3)
    # access_level: se acepta read/sign (compatibilidad), otro valor 400
    r = ent.llamar("sa_u", "POST", f"/admin/users/{ent.ids['ana_b']}/access", {"project_id": P3, "access_level": "x"})
    assert r.status_code == 400
    r = ent.llamar("sa_u", "POST", f"/admin/users/{ent.ids['ana_b']}/access", {"project_id": P3, "access_level": "sign"})
    assert r.status_code == 200
    ent.llamar("sa_u", "DELETE", f"/admin/users/{ent.ids['ana_b']}/access/{P3}")


# ───────────────────────── sesiones moviles ─────────────────────────

def _abrir_sesion(ent, usuario, proyecto):
    r = ent.llamar(usuario, "POST", "/sync/session", {"session_data": {"k": 1}, "project_id": proyecto})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _hay_sesion(ent, token):
    return ent.fila("SELECT 1 FROM sync_sessions WHERE token=?", (token,)) is not None


@pytest.mark.parametrize("via", ("admin_sa", "proyecto_adm"))
def test_quitar_acceso_corta_sesion_movil(ent, via):
    nombre = "ana_ms_" + via
    uid = _nuevo(ent, nombre, "analyst")
    dar_acceso(ent.db, nombre, P1)
    dar_acceso(ent.db, nombre, P3)
    t_p1 = _abrir_sesion(ent, nombre, P1)
    t_p3 = _abrir_sesion(ent, nombre, P3)
    assert _hay_sesion(ent, t_p1) and _hay_sesion(ent, t_p3)
    if via == "admin_sa":
        r = ent.llamar("sa_u", "DELETE", f"/admin/users/{uid}/access/{P1}")
    else:
        r = ent.llamar("adm_a", "DELETE", f"/api/projects/{P1}/members/{uid}")
    assert r.status_code == 200, r.text
    assert not _hay_sesion(ent, t_p1), "la sesion movil del proyecto quedo viva"
    assert _hay_sesion(ent, t_p3), "se cerro tambien la sesion de otro proyecto"
    ent.llamar("sa_u", "DELETE", f"/admin/users/{uid}/access/{P3}")
    assert not _hay_sesion(ent, t_p3)


def test_desactivar_usuario_corta_sesion_movil(ent):
    uid = _nuevo(ent, "ana_desact", "analyst")
    dar_acceso(ent.db, "ana_desact", P1)
    token = _abrir_sesion(ent, "ana_desact", P1)
    sin_proyecto = _abrir_sesion(ent, "ana_desact", "")
    assert _hay_sesion(ent, token) and _hay_sesion(ent, sin_proyecto)
    r = ent.llamar("sa_u", "PATCH", f"/admin/users/{uid}", {"is_active": False})
    assert r.status_code == 200, r.text
    assert not _hay_sesion(ent, token) and not _hay_sesion(ent, sin_proyecto)
    # reactivar no las revive
    ent.llamar("sa_u", "PATCH", f"/admin/users/{uid}", {"is_active": True})
    assert requests.get(f"{ent.srv.base}/sync/session/{token}", timeout=10).status_code == 404


# ───────────────────────── miembros del proyecto ─────────────────────────

CLAVES_MIEMBRO = {"user_id", "username", "display_name", "role", "is_active", "granted_at", "granted_by"}


def test_miembros_por_identidad(ent):
    # una fila por SQL para el superadministrador: nunca debe aparecer
    ent.ejecutar("INSERT INTO project_access (user_id, project_id, access_level, granted_at) VALUES (?,?,?,?) "
                 "ON CONFLICT(user_id, project_id) DO NOTHING", (ent.ids["sa_u"], P1, "read", time.time()))
    for usuario in ("sa_u", "adm_a"):
        r = ent.llamar(usuario, "GET", f"/api/projects/{P1}/members")
        assert r.status_code == 200, (usuario, r.text)
        d = r.json()
        assert set(d) == {"ok", "members"} and d["ok"] is True
        for m in d["members"]:
            assert set(m) == CLAVES_MIEMBRO, m
        nombres = [m["username"] for m in d["members"]]
        assert {"adm_a", "ana_a", "aud_a"} <= set(nombres) and "sa_u" not in nombres
        assert [m["display_name"] for m in d["members"]] == sorted(m["display_name"] for m in d["members"])
        assert b"sa_u" not in r.content and "Superadministraci".encode() not in r.content
        ana = next(m for m in d["members"] if m["username"] == "ana_a")
        assert ana["user_id"] == ent.ids["ana_a"] and ana["role"] == "analyst" and ana["is_active"] is True
        assert ana["display_name"] == "Nombre ana_a" and isinstance(ana["granted_at"], float)
    for usuario in ("ana_a", "aud_a"):
        _esperar(ent.llamar(usuario, "GET", f"/api/projects/{P1}/members"), 403, "sin_permiso")
    for usuario in ("adm_b", "ana_b", "raro_a"):
        _esperar(ent.llamar(usuario, "GET", f"/api/projects/{P1}/members"), 404, "sin_acceso")
    _esperar(ent.llamar("cli_a", "GET", f"/api/projects/{P1}/members"), 401)      # sesion de cliente: invalida
    _esperar(ent.llamar("adm_a", "GET", "/api/projects/proj_1_zzzzzz/members"), 404, "sin_acceso")
    assert ent.llamar(None, "GET", f"/api/projects/{P1}/members").status_code == 401
    # el superadministrador que dio el acceso no figura como `granted_by`
    ent.ejecutar("UPDATE project_access SET granted_by='sa_u' WHERE project_id=? AND user_id=?",
                 (P1, ent.ids["ana_a"]))
    d = ent.llamar("adm_a", "GET", f"/api/projects/{P1}/members").json()
    assert next(m for m in d["members"] if m["username"] == "ana_a")["granted_by"] is None
    d = ent.llamar("sa_u", "GET", f"/api/projects/{P1}/members").json()
    assert next(m for m in d["members"] if m["username"] == "ana_a")["granted_by"] == "sa_u"
    ent.ejecutar("DELETE FROM project_access WHERE user_id=? AND project_id=?", (ent.ids["sa_u"], P1))


def test_miembros_inactivos_se_muestran_como_tales(ent):
    _nuevo(ent, "aud_inactivo", "auditor", activo=False)
    dar_acceso(ent.db, "aud_inactivo", P2)
    d = ent.llamar("adm_b", "GET", f"/api/projects/{P2}/members").json()
    m = next(m for m in d["members"] if m["username"] == "aud_inactivo")
    assert m["is_active"] is False


def test_candidatos(ent):
    _nuevo(ent, "ana_cand", "analyst")
    _nuevo(ent, "aud_cand", "auditor")
    _nuevo(ent, "ana_cand_off", "analyst", activo=False)
    r = ent.llamar("adm_a", "GET", f"/api/projects/{P1}/members/candidatos")
    assert r.status_code == 200, r.text
    d = r.json()
    assert set(d) == {"ok", "candidatos"} and d["ok"] is True
    por_id = {c["id"]: c for c in d["candidatos"]}
    for c in d["candidatos"]:
        assert set(c) == {"id", "displayName", "role"}, c
        assert c["role"] in ("analyst", "auditor")
    esperados = {ent.ids[u] for u in ("ana_b", "aud_b", "ana_cand", "aud_cand")}
    assert esperados <= set(por_id), por_id
    for u in ("ana_a", "aud_a", "adm_a", "adm_b", "adm_c", "sa_u", "cli_a", "raro_a", "ana_cand_off"):
        assert ent.ids[u] not in por_id, u
    assert por_id[ent.ids["ana_cand"]] == {"id": ent.ids["ana_cand"], "displayName": "Nombre ana_cand",
                                            "role": "analyst"}
    nombres = [c["displayName"] for c in d["candidatos"]]
    assert nombres == sorted(nombres, key=str.lower)
    assert b"@" not in r.content and b"sa_u" not in r.content and b"pin" not in r.content.lower()
    # el superadministrador lo puede pedir; analista, auditor, ajeno, cliente: no
    r_sa = ent.llamar("sa_u", "GET", f"/api/projects/{P1}/members/candidatos")
    assert r_sa.status_code == 200
    # el superadministrador tambien puede sumar administradores (los que aun no son miembros); nunca a si mismo ni a clientes
    ids_sa = {c["id"]: c["role"] for c in r_sa.json()["candidatos"]}
    assert ids_sa.get(ent.ids["adm_b"]) == "admin" and ent.ids["adm_a"] not in ids_sa
    assert ent.ids["sa_u"] not in ids_sa and ent.ids["cli_a"] not in ids_sa and esperados <= set(ids_sa)
    for usuario in ("ana_a", "aud_a"):
        _esperar(ent.llamar(usuario, "GET", f"/api/projects/{P1}/members/candidatos"), 403, "sin_permiso")
    for usuario in ("adm_b", "ana_b"):
        _esperar(ent.llamar(usuario, "GET", f"/api/projects/{P1}/members/candidatos"), 404, "sin_acceso")
    _esperar(ent.llamar("cli_a", "GET", f"/api/projects/{P1}/members/candidatos"), 401)
    _esperar(ent.llamar("adm_a", "GET", "/api/projects/proj_1_zzzzzz/members/candidatos"), 404, "sin_acceso")
    # quien ya es miembro deja de ser candidato
    dar_acceso(ent.db, "ana_cand", P1)
    d = ent.llamar("adm_a", "GET", f"/api/projects/{P1}/members/candidatos").json()
    assert ent.ids["ana_cand"] not in {c["id"] for c in d["candidatos"]}
    ent.ejecutar("DELETE FROM project_access WHERE user_id=? AND project_id=?", (ent.ids["ana_cand"], P1))


# ───────────────────────── el administrador da y quita acceso en SUS proyectos ─────────────────────────

def test_admin_da_y_quita_acceso_a_analista_y_auditor(ent):
    for nombre in ("ana_b", "aud_b"):
        uid = ent.ids[nombre]
        _esperar(ent.llamar(nombre, "GET", f"/api/projects/{P1}"), 404, "sin_acceso")
        r = ent.llamar("adm_a", "POST", f"/api/projects/{P1}/members", {"user_id": uid})
        assert r.status_code == 200, r.text
        assert r.json() == {"ok": True, "user_id": uid, "project_id": P1}
        assert ent.miembro(nombre, P1)
        fila = ent.fila("SELECT granted_by, access_level FROM project_access WHERE project_id=? AND user_id=?",
                        (P1, uid))
        assert fila["granted_by"] == "adm_a" and fila["access_level"] == "read"
        assert ent.llamar(nombre, "GET", f"/api/projects/{P1}").status_code == 200
        ev = ent.fila("SELECT username, detail FROM audit_events WHERE action='admin_access_grant' AND project_id=? "
                      "AND detail LIKE ? ORDER BY id DESC", (P1, f"%{nombre}%"))
        assert ev and ev["username"] == "adm_a"
        # repetir es idempotente
        assert ent.llamar("adm_a", "POST", f"/api/projects/{P1}/members", {"user_id": uid}).status_code == 200
        r = ent.llamar("adm_a", "DELETE", f"/api/projects/{P1}/members/{uid}")
        assert r.status_code == 200, r.text
        assert r.json() == {"ok": True, "user_id": uid, "project_id": P1, "removed": True}
        assert not ent.miembro(nombre, P1)
        _esperar(ent.llamar(nombre, "GET", f"/api/projects/{P1}"), 404, "sin_acceso")
        ev = ent.fila("SELECT username, detail FROM audit_events WHERE action='admin_access_revoke' AND project_id=? "
                      "AND detail LIKE ? ORDER BY id DESC", (P1, f"%{nombre}%"))
        assert ev and ev["username"] == "adm_a"
        # quitar a quien ya no es miembro: 200 con removed false
        r = ent.llamar("adm_a", "DELETE", f"/api/projects/{P1}/members/{uid}")
        assert r.status_code == 200 and r.json()["removed"] is False


def test_admin_no_escala_ni_toca_a_otros_administradores(ent):
    for destino in ("adm_b", "adm_c", "cli_a", "raro_a", "sa_u"):
        uid = ent.ids[destino]
        r = ent.llamar("adm_a", "POST", f"/api/projects/{P1}/members", {"user_id": uid})
        _esperar(r, 403, "sin_permiso")
        r = ent.llamar("adm_a", "POST", f"/admin/users/{uid}/access", {"project_id": P1})
        _esperar(r, 403, "sin_permiso")
        assert not ent.miembro(destino, P1) or destino in ("cli_a", "raro_a")
    # otro administrador miembro: no se le quita ni a si mismo
    dar_acceso(ent.db, "adm_c", P1)
    _esperar(ent.llamar("adm_a", "DELETE", f"/api/projects/{P1}/members/{ent.ids['adm_c']}"), 403, "sin_permiso")
    _esperar(ent.llamar("adm_a", "DELETE", f"/admin/users/{ent.ids['adm_c']}/access/{P1}"), 403, "sin_permiso")
    _esperar(ent.llamar("adm_a", "DELETE", f"/api/projects/{P1}/members/{ent.ids['adm_a']}"), 403, "sin_permiso")
    assert ent.miembro("adm_c", P1) and ent.miembro("adm_a", P1)
    ent.ejecutar("DELETE FROM project_access WHERE user_id=? AND project_id=?", (ent.ids["adm_c"], P1))
    # un cliente con fila de acceso (datos viejos) no se toca: ni quitar su fila
    dar_acceso(ent.db, "cli_a", P1)
    _esperar(ent.llamar("adm_a", "DELETE", f"/api/projects/{P1}/members/{ent.ids['cli_a']}"), 403, "sin_permiso")
    ent.ejecutar("DELETE FROM project_access WHERE user_id=? AND project_id=?", (ent.ids["cli_a"], P1))


def test_admin_no_administra_proyectos_ajenos_ni_inexistentes(ent):
    uid = ent.ids["ana_b"]
    for ruta_metodo in (("POST", f"/api/projects/{P2}/members", {"user_id": uid}),
                        ("DELETE", f"/api/projects/{P2}/members/{uid}", None),
                        ("POST", f"/admin/users/{uid}/access", {"project_id": P2}),
                        ("DELETE", f"/admin/users/{uid}/access/{P2}", None)):
        metodo, ruta, cuerpo = ruta_metodo
        r = ent.llamar("adm_a", metodo, ruta, cuerpo)
        _esperar(r, 404, "sin_acceso")
        inexistente = ruta.replace(P2, "proj_1_zzzzzz")
        r2 = ent.llamar("adm_a", metodo, inexistente, {"user_id": uid} if metodo == "POST" and "members" in ruta else cuerpo)
        assert r2.status_code == r.status_code and r2.json() == r.json() or _razon(r2) == "sin_acceso", r2.text
    assert not ent.miembro("ana_b", P2)


def test_admin_analista_y_auditor_no_administran_accesos(ent):
    uid = ent.ids["ana_b"]
    for usuario in ("ana_a", "aud_a"):
        _esperar(ent.llamar(usuario, "POST", f"/api/projects/{P1}/members", {"user_id": uid}), 403, "sin_permiso")
        _esperar(ent.llamar(usuario, "DELETE", f"/api/projects/{P1}/members/{uid}"), 403, "sin_permiso")
        _esperar(ent.llamar(usuario, "POST", f"/admin/users/{uid}/access", {"project_id": P1}), 403, "sin_permiso")
    for usuario in ("raro_a", "adm_b"):
        _esperar(ent.llamar(usuario, "POST", f"/api/projects/{P1}/members", {"user_id": uid}), 404, "sin_acceso")
    _esperar(ent.llamar("cli_a", "POST", f"/api/projects/{P1}/members", {"user_id": uid}), 401)
    assert ent.llamar(None, "POST", f"/api/projects/{P1}/members", {"user_id": uid}).status_code == 401
    assert not ent.miembro("ana_b", P1)


def test_admin_validaciones_de_entrada(ent):
    for cuerpo in ({}, {"user_id": 5}, {"user_id": "no-es-uuid"}, {"user_id": ""}, {"user_id": None}):
        r = ent.llamar("adm_a", "POST", f"/api/projects/{P1}/members", cuerpo)
        assert r.status_code in (400, 404), (cuerpo, r.status_code, r.text)
        assert r.status_code != 200
    r = ent.llamar("adm_a", "POST", f"/api/projects/{P1}/members", {"user_id": "00000000-0000-4000-8000-000000000000"})
    _esperar(r, 404)
    assert r.json()["error"] == "Usuario no encontrado"
    r = ent.llamar("adm_a", "DELETE", f"/api/projects/{P1}/members/no-es-uuid")
    assert r.status_code == 404
    r = ent.llamar("adm_a", "DELETE", f"/api/projects/{P1}/members/00000000-0000-4000-8000-000000000000")
    _esperar(r, 404)


# ───────────────────────── auditoria silenciosa ─────────────────────────

def _evento(ent, proyecto, usuario, accion, detalle="detalle", ip="203.0.113.7", t=None):
    ent.ejecutar("INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) "
                 "VALUES (?,?,?,?,?,?,?)", (proyecto, None, usuario, accion, detalle, ip, t or time.time()))


@pytest.fixture(scope="module")
def auditoria(ent):
    ent.ejecutar("DELETE FROM audit_events")
    t0 = time.time() - 1000
    n = 0
    for proyecto in (P1, P2, None):
        for usuario in ("adm_a", "adm_b", "sa_u", "SA_U"):
            for i in range(3):
                n += 1
                _evento(ent, proyecto, usuario, "ev_" + usuario.lower(), f"d{n}", t=t0 + n)
    return n


def _eventos(r):
    assert r.status_code == 200, r.text[:300]
    return r.json()["eventos"]


def test_auditoria_admin_acotada_y_silenciosa(ent, auditoria):
    antes = ent.fila("SELECT COUNT(*) AS n FROM audit_events")["n"]
    r = ent.llamar("adm_a", "GET", "/admin/audit-events?limit=200")
    evs = _eventos(r)
    assert evs and all(e["project_id"] == P1 for e in evs), {e["project_id"] for e in evs}
    assert {e["username"] for e in evs} == {"adm_a", "adm_b"}
    assert r.json()["total"] == len(evs) == 6
    assert b"sa_u" not in r.content.lower() and "Superadministraci".encode() not in r.content
    assert all(e["ip"] for e in evs)
    # el filtro de proyecto se intersecta, nunca amplia
    for proyecto in (P2, "nulo"):
        r = ent.llamar("adm_a", "GET", f"/admin/audit-events?project_id={proyecto}")
        assert r.json() == {"ok": True, "total": 0, "eventos": []}
    # filtrar por el nombre del superadministrador (cualquier capitalizacion) no devuelve nada
    for nombre in ("sa_u", "SA_U", "Sa_U"):
        r = ent.llamar("adm_a", "GET", f"/admin/audit-events?usuario={nombre}")
        assert r.json() == {"ok": True, "total": 0, "eventos": []}
    # la paginacion no delata los eventos ocultos: 6 visibles, de a 4
    pag1 = ent.llamar("adm_a", "GET", "/admin/audit-events?limit=4&offset=0").json()
    pag2 = ent.llamar("adm_a", "GET", "/admin/audit-events?limit=4&offset=4").json()
    assert pag1["total"] == pag2["total"] == 6 and len(pag1["eventos"]) == 4 and len(pag2["eventos"]) == 2
    assert not {e["id"] for e in pag1["eventos"]} & {e["id"] for e in pag2["eventos"]}
    # el administrador B ve solo su proyecto
    evs_b = _eventos(ent.llamar("adm_b", "GET", "/admin/audit-events?limit=200"))
    assert evs_b and all(e["project_id"] == P2 for e in evs_b)
    # sin proyectos: nada
    ent.ejecutar("DELETE FROM project_access WHERE user_id=?", (ent.ids["adm_c"],))
    assert ent.llamar("adm_c", "GET", "/admin/audit-events").json() == {"ok": True, "total": 0, "eventos": []}
    # nunca se borra ni se reescribe nada
    assert ent.fila("SELECT COUNT(*) AS n FROM audit_events")["n"] >= antes


def test_auditoria_csv_admin_con_el_mismo_criterio(ent, auditoria):
    r = ent.llamar("adm_a", "GET", "/admin/audit-events/export")
    assert r.status_code == 200 and r.headers["Content-Type"].startswith("text/csv")
    filas = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert filas[0][:3] == ["id", "fecha_hora_utc", "usuario"]
    cuerpo = filas[1:]
    assert len(cuerpo) == 6 and all(f[4] == P1 for f in cuerpo)
    assert b"sa_u" not in r.content.lower() and "Superadministraci".encode() not in r.content
    # el evento de exportacion se registra (proyecto nulo: el administrador no lo ve, pero existe)
    ev = ent.fila("SELECT username FROM audit_events WHERE action='admin_audit_export' ORDER BY id DESC")
    assert ev["username"] == "adm_a"
    # con un filtro de usuario SA, vacio
    r = ent.llamar("adm_a", "GET", "/admin/audit-events/export?usuario=sa_u")
    assert len(list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))) == 1


def test_auditoria_superadmin_completa(ent, auditoria):
    r = ent.llamar("sa_u", "GET", "/admin/audit-events?limit=200")
    evs = _eventos(r)
    assert r.json()["total"] >= 36 and len(evs) >= 36
    assert {"sa_u", "SA_U"} <= {e["username"] for e in evs}
    assert None in {e["project_id"] for e in evs} and all(e["ip"] for e in evs if e["username"] == "sa_u")
    evs = _eventos(ent.llamar("sa_u", "GET", "/admin/audit-events?usuario=sa_u&limit=200"))
    assert evs and all(e["username"].lower() == "sa_u" for e in evs)
    r = ent.llamar("sa_u", "GET", "/admin/audit-events/export")
    assert r.status_code == 200 and b"sa_u" in r.content


def test_acciones_del_superadmin_se_registran_pero_no_se_ven(ent):
    uid = ent.ids["ana_b"]
    antes = ent.fila("SELECT COUNT(*) AS n FROM audit_events WHERE username='sa_u'")["n"]
    assert ent.llamar("sa_u", "POST", f"/admin/users/{uid}/access", {"project_id": P1}).status_code == 200
    assert ent.llamar("sa_u", "DELETE", f"/admin/users/{uid}/access/{P1}").status_code == 200
    assert ent.fila("SELECT COUNT(*) AS n FROM audit_events WHERE username='sa_u'")["n"] == antes + 2
    evs = _eventos(ent.llamar("adm_a", "GET", "/admin/audit-events?limit=200"))
    assert not [e for e in evs if "sa_u" in json.dumps(e).lower()]
    # y el superadministrador si los ve
    evs = _eventos(ent.llamar("sa_u", "GET", f"/admin/audit-events?project_id={P1}&accion=admin_access&limit=200"))
    assert {e["action"] for e in evs} >= {"admin_access_grant", "admin_access_revoke"}


def test_auditoria_otros_roles_403(ent):
    for usuario in ("ana_a", "aud_a", "raro_a"):
        for ruta in ("/admin/audit-events", "/admin/audit-events/export"):
            _esperar(ent.llamar(usuario, "GET", ruta), 403, "sin_permiso")
    for ruta in ("/admin/audit-events", "/admin/audit-events/export"):
        _esperar(ent.llamar("cli_a", "GET", ruta), 401)      # sesion de cliente: invalida
    assert ent.llamar(None, "GET", "/admin/audit-events").status_code == 401


# ───────────────────────── guarda de HTML por rol ─────────────────────────

def test_guarda_html_auditor_y_superadmin(ent):
    for usuario in ("sa_u", "aud_a"):
        r = ent.llamar(usuario, "GET", "/index.html")
        assert r.status_code == 302 and r.headers["Location"] == "/app.html", (usuario, r.status_code)
        # el marco embebe la clasica con ?embed=1 (Configuracion y registro local del superadministrador): se sirve
        assert ent.llamar(usuario, "GET", "/index.html?embed=1").status_code == 200
        r = ent.llamar(usuario, "GET", "/index.html?embed=0")
        assert r.status_code == 302 and r.headers["Location"] == "/app.html"
        assert ent.llamar(usuario, "GET", "/app.html").status_code == 200
        assert ent.llamar(usuario, "GET", "/").status_code == 200
    for usuario in ("adm_a", "ana_a"):
        assert ent.llamar(usuario, "GET", "/index.html").status_code == 200
        assert ent.llamar(usuario, "GET", "/app.html").status_code == 200
    r = ent.llamar("cli_a", "GET", "/index.html")
    assert r.status_code == 302 and r.headers["Location"] == "/login.html"      # sesion de cliente: invalida
    # estaticos del marco siguen servidos para el auditor
    assert ent.llamar("aud_a", "GET", "/ui/shell.js").status_code == 200
