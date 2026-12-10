"""Almacen de la ficha del sistema contra PostgreSQL de verdad (la carrera por HTTP se completa en la tarea 6).

Se saltea entero si no esta `SV_PG_PRUEBA_URL` (URL de un Postgres local DESCARTABLE, p. ej.
postgresql://postgres:<clave>@127.0.0.1:55432/<base>). Si esta y el host no es 127.0.0.1/localhost, aborta la sesion:
nunca se debe poder apuntar esto a produccion. Cada corrida crea su propia base (CREATE DATABASE sv_carr_<hex>) dentro de
esa instancia y la borra al terminar. No lee `.env`. Datos sinteticos; ningun contenido de la ficha sale a la consola.
Mismo patron que test_agentes_carreras_postgres.py: servidor real en subproceso (tests/_lanzar_server_pg.py), con las
filas reales del adaptador (RealDictRow).
"""
import os
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

import pytest
import requests

URL_PRUEBA = os.environ.get("SV_PG_PRUEBA_URL", "").strip()
pytestmark = pytest.mark.skipif(not URL_PRUEBA, reason="SV_PG_PRUEBA_URL no definida (Postgres de prueba descartable)")

if URL_PRUEBA and (urlparse(URL_PRUEBA).hostname or "") not in ("127.0.0.1", "localhost"):
    pytest.exit("SV_PG_PRUEBA_URL no apunta a 127.0.0.1/localhost: estas pruebas escriben en la base y se niegan a "
                "correr contra otro host.", returncode=2)

if URL_PRUEBA:
    import psycopg2
    import psycopg2.extras
else:       # sin la variable solo se importa el modulo (todo se saltea); no hace falta psycopg2
    psycopg2 = None

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
sys.path.insert(0, str(TESTS.parent))
import _arranque  # noqa: E402
from ficha import almacen  # noqa: E402
from ficha.esquema import ficha_vacia  # noqa: E402

LANZADOR = TESTS / "_lanzar_server_pg.py"
PUERTOS_VEDADOS = {11294, 11295, 8090, 8765}


# ------------------------------------------------------------------ acceso directo a Postgres
class Pg:
    """Conexion psycopg2 en autocommit con la interfaz minima de db_adapter (execute con ?, fetchone, rowcount)."""

    def __init__(self, url):
        self.raw = psycopg2.connect(url, sslmode="disable", connect_timeout=10)
        self.raw.autocommit = True

    def execute(self, sql, params=()):
        cur = self.raw.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute(sql.replace("?", "%s"), params)
        return cur

    def uno(self, sql, params=()):
        return self.execute(sql, params).fetchone()

    def close(self):
        self.raw.close()


def _url_con_base(base):
    return urlparse(URL_PRUEBA)._replace(path="/" + base).geturl()


@pytest.fixture(scope="module")
def url_base():
    """Base nueva y vacia dentro de la instancia de prueba (se borra al terminar)."""
    nombre = "sv_carr_" + uuid.uuid4().hex[:10]
    admin = psycopg2.connect(URL_PRUEBA, sslmode="disable", connect_timeout=10)
    admin.autocommit = True
    admin.cursor().execute(f'CREATE DATABASE "{nombre}"')
    admin.close()
    yield _url_con_base(nombre)
    admin = psycopg2.connect(URL_PRUEBA, sslmode="disable", connect_timeout=10)
    admin.autocommit = True
    try:
        admin.cursor().execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
    finally:
        admin.close()


# ------------------------------------------------------------------ servidor de prueba
def _puerto_libre():
    while True:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            p = random.randint(20000, 29999)
            if p in PUERTOS_VEDADOS:
                continue
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue


class SrvPg:
    def __init__(self, url, tmp):
        self.url, self.tmp = url, tmp
        for _ in range(5):
            try:
                self._arrancar()
                return
            except _arranque.PuertoOcupado:
                time.sleep(1)
        raise RuntimeError("sin puerto propio tras 5 intentos")

    def _arrancar(self):
        self.port = _puerto_libre()
        quitar = ("R2_", "RESEND", "FIRMAS", "BRIDGE", "AUTH_", "ANTHROPIC", "AUDIT", "ENV", "DB_PATH", "DATA_DIR",
                  "ALLOWED_ORIGIN", "SUPERADMIN", "USER", "ADMIN_")
        env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL" and not k.upper().startswith(quitar)}
        env.update({"DATABASE_URL": self.url, "DATA_DIR": self.tmp, "DB_PATH": os.path.join(self.tmp, "no_se_usa.db"),
                    "ALLOW_NO_AUTH": "true", "ANTHROPIC_API_KEY": "", "FIRMAS_BASE_URL": "", "BRIDGE_API_KEY": "",
                    "SV_SIN_DOTENV": "1", "PORT": str(self.port), "EVIDENCE_COMPRESS": "0"})
        self.log_path = os.path.join(self.tmp, f"server_{self.port}.log")
        self.log = open(self.log_path, "w", encoding="utf-8")
        self.proc = subprocess.Popen([sys.executable, "-u", str(LANZADOR), str(self.port)], cwd=str(TESTS.parent),
                                     env=env, stdout=self.log, stderr=subprocess.STDOUT)
        self.base = f"http://127.0.0.1:{self.port}"
        try:
            _arranque.esperar_listo(self.proc, self.base, self.port, None, self.log_path, timeout=60)
        except BaseException:
            self.stop()
            raise

    def salida(self):
        self.log.flush()
        return Path(self.log_path).read_text(encoding="utf-8", errors="replace")

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=5)
        self.log.close()


@pytest.fixture(scope="module")
def srv_crudo(url_base):
    """Arranque del servidor real sobre la base VACIA: _db_init crea ficha_revisiones."""
    d = tempfile.mkdtemp(prefix="sv_pg_ficha_")
    s = SrvPg(url_base, d)
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture()
def pg(url_base):
    c = Pg(url_base)
    yield c
    c.close()


def _proyecto(pg):
    pid = "proj_fi_" + uuid.uuid4().hex[:10]
    ahora = time.time() - 1000
    pg.execute("INSERT INTO projects (id, name, system_name, status, snapshot_json, snapshot_rev, snapshot_stamp, "
               "created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
               (pid, "P", "S", "in_progress", "{}", ahora, 0.0, "dev", ahora, ahora))
    return pid


# ------------------------------------------------------------------ pruebas
def test_el_arranque_crea_la_tabla_de_revisiones(srv_crudo, url_base):
    pg = Pg(url_base)
    try:
        cols = {r["column_name"]: r["data_type"] for r in pg.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_name = 'ficha_revisiones'").fetchall()}
        assert {"id", "project_id", "rev", "datos_json", "huella", "campos_cambiados", "motivo", "autor",
                "creado_en"} <= set(cols), sorted(cols)
        assert cols["creado_en"] == "double precision"
    finally:
        pg.close()
    salida = srv_crudo.salida()
    assert "[startup] ERROR" not in salida and "Traceback" not in salida, salida[-1500:]
    assert requests.get(srv_crudo.base + "/health", timeout=5).status_code == 200


def test_primera_revision_sobre_postgres_con_filas_dict(srv_crudo, pg):
    pid = _proyecto(pg)
    assert almacen.rev_actual(pg, pid) == 0 and almacen.leer_actual(pg, pid) is None
    assert almacen.guardar(pg, pid, 0, ficha_vacia(), motivo=None, autor="dev", campos_cambiados=[]) == 1
    assert almacen.guardar(pg, pid, 0, ficha_vacia(), motivo="otro intento", autor="dev", campos_cambiados=[]) is None
    a = almacen.leer_actual(pg, pid)
    assert a["rev"] == 1 and a["datos"] == ficha_vacia() and len(a["huella"]) == 64
    assert [r["rev"] for r in almacen.listar(pg, pid)] == [1]


def test_ocho_guardados_a_la_vez_con_la_misma_base_gana_uno(srv_crudo, url_base, pg):
    """Con la condicion dentro del INSERT ... SELECT (y la UNIQUE de respaldo) gana exactamente uno, sin errores."""
    for _ in range(10):
        pid = _proyecto(pg)
        n = 8
        barrera = threading.Barrier(n)
        resultados, errores = [None] * n, []

        def hilo(i):
            c = Pg(url_base)
            try:
                barrera.wait(timeout=30)
                resultados[i] = almacen.guardar(c, pid, 0, ficha_vacia(), motivo="motivo valido", autor=f"u{i}",
                                                campos_cambiados=[])
            except BaseException as e:      # noqa: BLE001
                errores.append(type(e).__name__)
            finally:
                c.close()

        hilos = [threading.Thread(target=hilo, args=(i,)) for i in range(n)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join(60)
        assert not errores, errores
        assert sorted(r for r in resultados if r is not None) == [1] and resultados.count(None) == n - 1
        assert almacen.rev_actual(pg, pid) == 1
