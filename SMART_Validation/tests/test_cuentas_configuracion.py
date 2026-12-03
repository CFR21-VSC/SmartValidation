"""Cuentas definidas por variables de entorno (USERn_*): la contraseña de la variable se aplica al crear la cuenta
y cuando el valor de USERn_HASH cambio respecto del ultimo aplicado; un reinicio sin cambios no pisa lo que se
cambio desde la aplicacion ni levanta un bloqueo.
"""
import hashlib
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USUARIO = "usuario-prueba"
HASH_A = "pbkdf2$hash-de-prueba-A"
HASH_B = "pbkdf2$hash-de-prueba-B"


def _puerto():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _arrancar_y_detener(tmp, hash_env):
    """Arranca el servidor con USER1_* = hash_env, espera /health y lo detiene. Devuelve lo que escribio en el log."""
    port = _puerto()
    env = {**os.environ, "DB_PATH": os.path.join(tmp, "t.db"), "DATA_DIR": tmp, "DATABASE_URL": "",
           "FIRMAS_BASE_URL": "", "BRIDGE_API_KEY": "", "RESEND_API_KEY": "", "ENV": "",
           "AUTH_SECRET_KEY": "test-secret-" + "x" * 40, "SUPERADMIN_USERNAME": "otro-superadmin",
           "USER1_NAME": USUARIO, "USER1_HASH": hash_env, "USER1_DISPLAY": "Usuario de prueba",
           "USER1_ROLE": "admin", "PORT": str(port)}
    env.pop("ALLOW_NO_AUTH", None)
    log = os.path.join(tmp, "salida.log")
    with open(log, "a", encoding="utf-8") as f:
        p = subprocess.Popen([sys.executable, "-u", "server.py", str(port)], cwd=RAIZ, env=env, stdout=f, stderr=f)
        try:
            fin = time.time() + 40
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


def _sql(tmp, q, params=()):
    for _ in range(30):
        try:
            con = sqlite3.connect(os.path.join(tmp, "t.db"), timeout=5)
            try:
                filas = con.execute(q, params).fetchall()
                con.commit()
                return filas
            finally:
                con.close()
        except sqlite3.OperationalError:
            time.sleep(0.3)
    raise AssertionError("base ocupada")


def _cuenta(tmp):
    return _sql(tmp, "SELECT password_hash, COALESCE(failed_attempts,0), locked_until FROM users WHERE username=?",
                (USUARIO,))[0]


def _eventos(tmp):
    return _sql(tmp, "SELECT username, detail FROM audit_events WHERE action='clave_desde_configuracion'")


def test_se_aplica_al_crear_y_un_reinicio_no_pisa_el_cambio_hecho_en_la_aplicacion():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        _arrancar_y_detener(tmp, HASH_A)
        assert _cuenta(tmp)[0] == HASH_A
        # la persona cambia su contraseña desde la aplicacion y la cuenta queda bloqueada por intentos fallidos
        _sql(tmp, "UPDATE users SET password_hash='cambiada-en-la-app', failed_attempts=4, locked_until=? WHERE username=?",
             (time.time() + 3600, USUARIO))
        _arrancar_y_detener(tmp, HASH_A)
        h, intentos, bloqueo = _cuenta(tmp)
        assert h == "cambiada-en-la-app" and intentos == 4 and bloqueo is not None
        assert _eventos(tmp) == []


def test_un_valor_nuevo_de_la_variable_se_aplica_desbloquea_y_deja_evento_sin_datos_sensibles():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        _arrancar_y_detener(tmp, HASH_A)
        _sql(tmp, "UPDATE users SET password_hash='cambiada-en-la-app', failed_attempts=4, locked_until=? WHERE username=?",
             (time.time() + 3600, USUARIO))
        _arrancar_y_detener(tmp, HASH_B)
        h, intentos, bloqueo = _cuenta(tmp)
        assert h == HASH_B and intentos == 0 and bloqueo is None
        ev = _eventos(tmp)
        assert len(ev) == 1 and ev[0][0] == "sistema" and USUARIO in ev[0][1]
        assert HASH_A not in ev[0][1] and HASH_B not in ev[0][1]
        # otro reinicio con el mismo valor ya no vuelve a pisar
        _sql(tmp, "UPDATE users SET password_hash='otra-vez-en-la-app' WHERE username=?", (USUARIO,))
        _arrancar_y_detener(tmp, HASH_B)
        assert _cuenta(tmp)[0] == "otra-vez-en-la-app"
        assert len(_eventos(tmp)) == 1
        # y el hash nunca llega a los registros del servidor
        log = open(os.path.join(tmp, "salida.log"), encoding="utf-8", errors="replace").read()
        assert HASH_A not in log and HASH_B not in log


def test_primera_corrida_tras_desplegar_no_pisa_la_contrasena_existente_y_solo_registra_la_huella():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        _arrancar_y_detener(tmp, HASH_A)          # crea la base completa
        # simula el estado anterior al cambio: cuenta con contraseña cambiada y sin huella guardada
        _sql(tmp, "UPDATE users SET password_hash='cambiada-en-la-app' WHERE username=?", (USUARIO,))
        _sql(tmp, "DELETE FROM env_user_applied")
        _arrancar_y_detener(tmp, HASH_A)
        assert _cuenta(tmp)[0] == "cambiada-en-la-app"
        assert _sql(tmp, "SELECT hash_fp FROM env_user_applied WHERE username=?", (USUARIO,))[0][0] == \
            hashlib.sha256(HASH_A.encode()).hexdigest()
        assert _eventos(tmp) == []
        # a partir de ahi, cambiar la variable si recupera el acceso
        _arrancar_y_detener(tmp, HASH_B)
        assert _cuenta(tmp)[0] == HASH_B
        assert len(_eventos(tmp)) == 1
