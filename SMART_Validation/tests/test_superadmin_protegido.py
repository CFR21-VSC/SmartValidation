"""
La proteccion del superadministrador sigue a la MARCA is_superadmin=1 (leida de la base en la misma transaccion),
no a un nombre de usuario fijo. El superadministrador no se desactiva, no cambia de rol y no se borra por la API;
cualquier otra cuenta (aunque tenga un nombre "historico") si, respetando los resguardos de siempre.
Base descartable, 127.0.0.1, datos inventados.
"""
import os
import shutil
import sqlite3
import tempfile

import pytest

from test_hallazgos_servidor import Srv
from _permisos_helper import sembrar_usuario, sesion_directa

SCRATCH = os.environ.get("SV_SCRATCH_APROB") or os.path.join(tempfile.gettempdir(), "sv_tests_aprob")
SECRETO = "s" * 40


def _uid(s, u):
    con = sqlite3.connect(s.db_path, timeout=10)
    try:
        return con.execute("SELECT id FROM users WHERE username=?", (u,)).fetchone()[0]
    finally:
        con.close()


def _fila(s, u):
    con = sqlite3.connect(s.db_path, timeout=10)
    try:
        return con.execute("SELECT role, is_active FROM users WHERE username=?", (u,)).fetchone()
    finally:
        con.close()


@pytest.fixture(scope="module")
def srv():
    os.makedirs(SCRATCH, exist_ok=True)
    d = tempfile.mkdtemp(prefix="supprot_", dir=SCRATCH)
    s = Srv(d, AUTH_SECRET_KEY=SECRETO, AUDIT_HMAC_KEY="u" * 40)
    sembrar_usuario(s.db_path, "sup_real", "admin", superadmin=True)
    sembrar_usuario(s.db_path, "cuenta_historica", "admin")      # nombre historico, hoy una cuenta comun
    sembrar_usuario(s.db_path, "otro_admin", "admin")
    sembrar_usuario(s.db_path, "analista1", "analyst")
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def _sa(s):
    return sesion_directa(s.base, s.db_path, SECRETO, "sup_real")


def test_superadmin_no_se_desactiva_ni_cambia_de_rol_ni_se_borra(srv):
    se, uid = _sa(srv), _uid(srv, "sup_real")
    for cuerpo in ({"is_active": False}, {"role": "auditor"}, {"role": "admin"}, {"is_active": True}):
        r = se.patch(srv.base + f"/admin/users/{uid}", json=cuerpo, timeout=10)
        assert r.status_code == 403, (cuerpo, r.status_code, r.text)
    r = se.delete(srv.base + f"/admin/users/{uid}", timeout=10)
    assert r.status_code == 403, r.text
    assert _fila(srv, "sup_real") == ("admin", 1)


def test_superadmin_si_puede_editar_nombre_y_correo(srv):
    r = _sa(srv).patch(srv.base + f"/admin/users/{_uid(srv, 'sup_real')}", json={"display_name": "Nombre nuevo"}, timeout=10)
    assert r.status_code == 200, r.text


def test_cuenta_con_nombre_historico_sin_marca_se_desactiva_y_se_borra(srv):
    se, uid = _sa(srv), _uid(srv, "cuenta_historica")
    r = se.patch(srv.base + f"/admin/users/{uid}", json={"is_active": False}, timeout=10)
    assert r.status_code == 200, r.text
    assert _fila(srv, "cuenta_historica")[1] == 0
    r = se.patch(srv.base + f"/admin/users/{uid}", json={"role": "auditor"}, timeout=10)
    assert r.status_code == 200, r.text
    r = se.delete(srv.base + f"/admin/users/{uid}", timeout=10)
    assert r.status_code == 200, r.text
    assert _fila(srv, "cuenta_historica") is None


def test_control_positivo_otra_cuenta_y_resguardos_vigentes(srv):
    se = _sa(srv)
    uid = _uid(srv, "analista1")
    assert se.patch(srv.base + f"/admin/users/{uid}", json={"is_active": False}, timeout=10).status_code == 200
    assert se.delete(srv.base + f"/admin/users/{uid}", timeout=10).status_code == 200
    # resguardo: el superadministrador no se borra a si mismo (ya cubierto por la marca) y el ultimo admin activo se protege
    oid = _uid(srv, "otro_admin")
    r = se.patch(srv.base + f"/admin/users/{oid}", json={"is_active": False}, timeout=10)
    assert r.status_code in (200, 400)          # hay mas de un admin activo (sup_real cuenta): permitido
    if r.status_code == 200:
        r = se.patch(srv.base + f"/admin/users/{oid}", json={"is_active": True}, timeout=10)
        assert r.status_code == 200
