"""La superadministracion es de una sola cuenta: al arrancar, la marca queda solo en SUPERADMIN_USERNAME.

Caso real: una cuenta anterior conservaba is_superadmin=1 despues de cambiar SUPERADMIN_USERNAME y quedaba sin
poder recibir acceso a proyectos ("El superadministrador no trabaja en proyectos").
"""
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _puerto():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _arrancar_y_detener(tmp, superadmin):
    port = _puerto()
    env = {**os.environ, "DB_PATH": os.path.join(tmp, "t.db"), "DATA_DIR": tmp, "DATABASE_URL": "",
           "FIRMAS_BASE_URL": "", "BRIDGE_API_KEY": "", "RESEND_API_KEY": "", "ENV": "",
           "AUTH_SECRET_KEY": "test-secret-" + "x" * 40, "SUPERADMIN_USERNAME": superadmin, "PORT": str(port)}
    env.pop("ALLOW_NO_AUTH", None)
    p = subprocess.Popen([sys.executable, "server.py", str(port)], cwd=RAIZ, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        fin = time.time() + 30
        while time.time() < fin:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as r:
                    if r.status == 200:
                        return
            except Exception:
                time.sleep(0.3)
        raise AssertionError("el servidor de prueba no arranco")
    finally:
        p.terminate()
        try:
            p.wait(timeout=10)
        except Exception:
            p.kill()


def _abrir(db_path):
    """El servidor recien detenido puede tener la base tomada un instante (Windows): se reintenta."""
    ultimo = None
    for _ in range(30):
        try:
            con = sqlite3.connect(db_path, timeout=5)
            con.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
            return con
        except sqlite3.OperationalError as e:
            ultimo = e
            time.sleep(0.3)
    raise ultimo


def _sembrar(db_path, usuarios):
    con = _abrir(db_path)
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(users)")}
        for nombre, sa in usuarios:
            fila = {"id": str(uuid.uuid4()), "username": nombre, "display_name": "Usuario de prueba " + nombre,
                    "role": "admin", "is_active": 1, "is_superadmin": sa, "password_hash": "x", "created_at": time.time()}
            fila = {k: v for k, v in fila.items() if k in cols}
            con.execute(f"INSERT INTO users ({', '.join(fila)}) VALUES ({', '.join('?' for _ in fila)})",
                        list(fila.values()))
        con.commit()
    finally:
        con.close()


def _marcas(db_path):
    con = _abrir(db_path)
    try:
        return {u: bool(s) for u, s in con.execute("SELECT username, COALESCE(is_superadmin, 0) FROM users")}
    finally:
        con.close()


def test_la_marca_queda_solo_en_la_cuenta_definida():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        db = os.path.join(tmp, "t.db")
        _arrancar_y_detener(tmp, "principal")            # crea el esquema
        _sembrar(db, [("principal", 0), ("anterior", 1), ("comun", 0)])
        _arrancar_y_detener(tmp, "principal")
        m = _marcas(db)
        assert m["principal"] is True
        assert m["anterior"] is False, "la cuenta anterior conserva la marca de superadministracion"
        assert m["comun"] is False
        con = _abrir(db)
        try:
            n = con.execute("SELECT COUNT(*) FROM audit_events WHERE action='superadmin_unico'").fetchone()[0]
        finally:
            con.close()
        assert n == 1, "el retiro de la marca debe quedar en la auditoria"
        _arrancar_y_detener(tmp, "principal")            # idempotente: no vuelve a registrar
        con = _abrir(db)
        try:
            assert con.execute("SELECT COUNT(*) FROM audit_events WHERE action='superadmin_unico'").fetchone()[0] == 1
        finally:
            con.close()


def test_si_la_cuenta_definida_no_existe_no_se_toca_a_nadie():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        db = os.path.join(tmp, "t.db")
        _arrancar_y_detener(tmp, "inexistente")
        _sembrar(db, [("anterior", 1)])
        _arrancar_y_detener(tmp, "inexistente")
        assert _marcas(db)["anterior"] is True
