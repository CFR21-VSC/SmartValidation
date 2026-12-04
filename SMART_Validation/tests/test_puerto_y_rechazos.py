"""
Puerto ocupado y rechazos con cuerpo (server.py real en un proceso aparte, con base descartable).
 - Si el puerto ya lo atiende otro proceso, el servidor debe fallar de inmediato (no convivir).
 - Un rechazo (401, etc.) a un pedido con cuerpo no debe cortar la conexion (RST en Windows).
"""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest
import requests

from tests.test_hallazgos_servidor import Srv, _free_port, SERVER_PY, ROOT

CLAVE = "k" * 40


@pytest.fixture()
def tmp():
    d = tempfile.mkdtemp(prefix="smart_validation_test_puerto_")
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.mark.parametrize("dir_ajeno", ["127.0.0.1", "0.0.0.0"])
def test_puerto_ocupado_falla_de_inmediato(tmp, dir_ajeno):
    ajeno = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    ajeno.bind((dir_ajeno, 0))
    ajeno.listen(5)
    puerto = ajeno.getsockname()[1]
    env = {**os.environ, "DATA_DIR": tmp, "DB_PATH": os.path.join(tmp, "smart_validation.db"),
           "DATABASE_URL": "", "PORT": str(puerto)}
    for k in ("AUTH_SECRET_KEY", "ALLOW_NO_AUTH", "ALLOW_NO_AUTH_LAN", "ENV"):
        env.pop(k, None)
    proc = subprocess.Popen([sys.executable, "-u", str(SERVER_PY), str(puerto)], cwd=str(ROOT), env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        try:
            salida, _ = proc.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            pytest.fail("el servidor quedo vivo con el puerto ocupado por otro proceso")
        assert proc.returncode not in (0, None)
        texto = salida.decode("utf-8", errors="replace").lower()
        assert "puerto" in texto and str(puerto) in texto, texto[-800:]
    finally:
        ajeno.close()
        if proc.poll() is None:
            proc.kill()


def _rafaga(base, hilos=8, por_hilo=100, kb=3):
    resultado = {"401": 0, "otros": 0, "errores": 0}
    lock = threading.Lock()
    cuerpo = ("x" * (kb * 1024)).encode()

    def trabajo():
        s = requests.Session()
        for _ in range(por_hilo):
            try:
                r = requests.post(f"{base}/api/projects", data=cuerpo,
                                  headers={"Content-Type": "application/json"}, timeout=10)
                k = "401" if r.status_code == 401 else "otros"
            except requests.RequestException:
                k = "errores"
            with lock:
                resultado[k] += 1
        s.close()

    ts = [threading.Thread(target=trabajo) for _ in range(hilos)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return resultado


def test_rafaga_de_posts_anonimos_responde_siempre_401(tmp):
    srv = Srv(tmp, AUTH_SECRET_KEY=CLAVE)
    try:
        r = _rafaga(srv.base)
        print("rafaga:", r)
        assert r == {"401": 800, "otros": 0, "errores": 0}
    finally:
        srv.stop()


def test_cuerpo_enorme_declarado_no_se_lee(tmp):
    """POST anonimo que declara 500 MB y manda solo unos bytes: la respuesta 401 llega ya
    (el servidor no se queda esperando el cuerpo) y la conexion se cierra."""
    srv = Srv(tmp, AUTH_SECRET_KEY=CLAVE)
    try:
        s = socket.create_connection(("127.0.0.1", srv.port), timeout=6)
        s.sendall(b"POST /api/projects HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
                  b"Content-Length: 524288000\r\n\r\n" + b"x" * 100)
        t0 = time.time()
        datos = b""
        while True:
            trozo = s.recv(65536)
            if not trozo:
                break
            datos += trozo
        assert time.time() - t0 < 4, "el servidor esperaba el cuerpo declarado"
        assert datos.startswith(b"HTTP/1.") and b" 401 " in datos.split(b"\r\n")[0]
        assert b"connection: close" in datos.lower()
        s.close()
    finally:
        srv.stop()


def test_cuerpo_chico_se_descarta_y_la_respuesta_llega_completa(tmp):
    srv = Srv(tmp, AUTH_SECRET_KEY=CLAVE)
    try:
        r = requests.post(f"{srv.base}/api/projects", data=b"y" * 200_000, timeout=10)
        assert r.status_code == 401
        # el servidor sigue sano
        assert requests.get(f"{srv.base}/health", timeout=5).status_code == 200
    finally:
        srv.stop()


def _crudo(puerto, datos, espera=6):
    s = socket.create_connection(("127.0.0.1", puerto), timeout=espera)
    s.sendall(datos)
    recibido = b""
    try:
        while True:
            trozo = s.recv(65536)
            if not trozo:
                break
            recibido += trozo
    except (socket.timeout, ConnectionError):
        pass
    s.close()
    return recibido


def test_linea_de_pedido_demasiado_larga_recibe_su_rechazo_y_no_deja_traza(tmp):
    """El rechazo sale antes de que existan las cabeceras: tiene que llegar la respuesta 414, sin excepcion en el registro."""
    srv = Srv(tmp, AUTH_SECRET_KEY=CLAVE)
    try:
        datos = _crudo(srv.port, b"GET /" + b"a" * 70000 + b" HTTP/1.1\r\nHost: x\r\n\r\n")
        assert datos.startswith(b"HTTP/1.") and b" 414 " in datos.split(b"\r\n")[0], datos[:120]
        assert requests.get(srv.base + "/health", timeout=10).status_code == 200
        assert "Traceback" not in srv.output() and "AttributeError" not in srv.output()
    finally:
        srv.stop()


def test_cuerpo_por_trozos_rechazado_cierra_la_conexion(tmp):
    srv = Srv(tmp, AUTH_SECRET_KEY=CLAVE)
    try:
        datos = _crudo(srv.port, b"POST /api/projects HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhola!\r\n")
        assert b" 401 " in datos.split(b"\r\n")[0], datos[:120]
        assert b"connection: close" in datos.lower()
    finally:
        srv.stop()
