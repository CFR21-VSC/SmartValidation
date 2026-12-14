"""El alta de documentos del lector, ejecutada DE VERDAD contra PostgreSQL (READ COMMITTED), no solo en SQLite.

Se saltea entero si no esta `SV_PG_PRUEBA_URL` (la URL de un Postgres local DESCARTABLE, p. ej.
postgresql://postgres:<clave>@127.0.0.1:55432/<base>). Si esta y el host no es 127.0.0.1/localhost, aborta la sesion:
nunca se debe poder apuntar esto a produccion. Cada corrida crea su propia base (CREATE DATABASE sv_lect_<hex>) dentro de
esa instancia y la borra al terminar. No lee `.env` ni llama a ningun proveedor de IA. Datos sinteticos.

Se maneja el servidor real por HTTP en un subproceso (tests/_lanzar_server_pg.py). Las carreras se fuerzan por ronda,
alternadas:
  libre : Barrier que suelta los pedidos juntos.
  puerta: una transaccion de prueba toma el candado de la fila del proyecto; se sueltan los pedidos, se espera a que
          queden bloqueados y se libera. Asi todos pasan juntos por el mismo punto de la escritura.

Casos: (1) mismo codigo -> exactamente un 200 y el resto 409 codigo_repetido; (2) proyecto con 59 documentos y N altas
con codigos DISTINTOS -> quedan exactamente 60 (el COUNT del tope no bloquea bajo READ COMMITTED: lo serializa el candado
de la fila del proyecto que toma _lector_registrar).
"""
import os
import random
import shutil
import socket
import string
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

RONDAS = int(os.environ.get("SV_PG_PRUEBA_RONDAS_LECTOR", "10"))
HILOS = 4
LANZADOR = TESTS / "_lanzar_server_pg.py"
PUERTOS_VEDADOS = {11294, 11295, 8090, 8765}
USUARIO = "dev"    # identidad de ALLOW_NO_AUTH


class Pg:
    def __init__(self, url):
        self.raw = psycopg2.connect(url, sslmode="disable", connect_timeout=10)
        self.raw.autocommit = True

    def execute(self, sql, params=()):
        cur = self.raw.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute(sql.replace("?", "%s"), params)
        return cur

    def uno(self, sql, params=()):
        return self.execute(sql, params).fetchone()

    def todos(self, sql, params=()):
        return self.execute(sql, params).fetchall()

    def close(self):
        self.raw.close()


def _url_con_base(base):
    return urlparse(URL_PRUEBA)._replace(path="/" + base).geturl()


@pytest.fixture(scope="module")
def url_base():
    nombre = "sv_lect_" + uuid.uuid4().hex[:10]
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
    def __init__(self, url, tmp, extra=None):
        self.url, self.tmp = url, tmp
        self.extra = dict(extra or {})       # variables de entorno que se suman a las comunes (p. ej. agentes encendidos)
        self.ventana = []
        self.candado = threading.Lock()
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
                    "ALLOW_NO_AUTH": "true", "AGENTES_HABILITADOS": "false", "ANTHROPIC_API_KEY": "",
                    "FIRMAS_BASE_URL": "", "BRIDGE_API_KEY": "", "SV_SIN_DOTENV": "1", "PORT": str(self.port),
                    "EVIDENCE_COMPRESS": "0"})
        env.update(self.extra)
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

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=5)
        self.log.close()

    def cupo(self, n):
        """Espera hasta que n pedidos mas entren holgados en el limite global (200/min): nunca se cuenta un 429."""
        while True:
            with self.candado:
                ahora = time.time()
                self.ventana = [t for t in self.ventana if ahora - t < 60]
                if len(self.ventana) + n <= 140:
                    self.ventana.extend([ahora] * n)
                    return
                espera = 60 - (ahora - self.ventana[0]) + 0.2
            time.sleep(max(0.2, espera))

    def alta(self, pid, codigo):
        cuerpo = {"codigo": codigo, "titulo": "Manual de prueba", "version": "1", "nombre_archivo": "m.pdf",
                  "paginas": 3, "tamano_bytes": 1000, "huella_archivo": "b" * 64, "autorizo": True}
        r = requests.post(f"{self.base}/api/projects/{pid}/lector/documentos", json=cuerpo, timeout=60)
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, {}


@pytest.fixture(scope="module")
def srv_crudo(url_base):
    """Primer arranque: sobre la base VACIA."""
    d = tempfile.mkdtemp(prefix="sv_pgl_crudo_")
    s = SrvPg(url_base, d)
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def srv(url_base, srv_crudo):
    """Segundo arranque sobre la misma base (tabla ya creada: crear_tabla es idempotente)."""
    d = tempfile.mkdtemp(prefix="sv_pgl_srv_")
    s = SrvPg(url_base, d)
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture()
def pg(url_base):
    c = Pg(url_base)
    yield c
    c.close()


def sembrar(pg, documentos=0):
    pid = "proj_19%08d_%s" % (random.randint(0, 99999999), "".join(random.choices(string.ascii_lowercase, k=6)))
    ahora = time.time() - 1000
    pg.execute("INSERT INTO projects (id, name, system_name, status, snapshot_json, snapshot_rev, snapshot_stamp, "
               "created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
               (pid, "P", "S", "in_progress", '{"systemInfo": {}, "tests": [], "groups": [], "protocols": []}',
                ahora, 0.0, USUARIO, ahora, ahora))
    for i in range(documentos):
        c = "SEM-%03d" % i
        pg.execute("INSERT INTO lector_documentos (id, project_id, codigo, codigo_clave, titulo, version, nombre_archivo, "
                   "paginas, tamano_bytes, huella_archivo, autorizado_por, autorizado_en, autorizacion_texto, "
                   "autorizacion_version, creado_en) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (uuid.uuid4().hex, pid, c, c.lower(), "T", None, "m.pdf", 3, 1000, "c" * 64, USUARIO, ahora, "x",
                    "L-AUT-1", ahora))
    return pid


def disparar(srv, url_base, pid, pedidos, modo):
    """Suelta los pedidos juntos. En modo 'puerta' antes toma el candado de la fila del proyecto y lo libera cuando
    los pedidos ya quedaron esperando (o tras 15 s). Devuelve la lista de (estado, cuerpo)."""
    srv.cupo(len(pedidos))
    n = len(pedidos)
    barrera = threading.Barrier(n)
    res = [None] * n
    fallos = []

    def correr(i):
        try:
            barrera.wait(timeout=30)
            res[i] = pedidos[i]()
        except BaseException as e:      # noqa: BLE001  (se informa en el assert de la ronda)
            fallos.append(repr(e))

    puerta = None
    if modo == "puerta":
        puerta = psycopg2.connect(url_base, sslmode="disable", connect_timeout=10)
        puerta.autocommit = False
        puerta.cursor().execute("UPDATE projects SET name = name WHERE id = %s", (pid,))
    hilos = [threading.Thread(target=correr, args=(i,)) for i in range(n)]
    try:
        for h in hilos:
            h.start()
        if puerta is not None:
            vigia = Pg(url_base)
            try:
                limite = time.time() + 15
                while time.time() < limite:
                    esperando = vigia.uno("SELECT COUNT(*) AS n FROM pg_stat_activity WHERE datname = current_database() "
                                          "AND wait_event_type = 'Lock'")["n"]
                    if esperando >= 1:
                        time.sleep(0.3)     # que los demas lleguen a su escritura
                        break
                    time.sleep(0.05)
            finally:
                vigia.close()
    finally:
        if puerta is not None:
            puerta.commit()
            puerta.close()
    for h in hilos:
        h.join(timeout=90)
    assert not fallos, fallos
    assert all(r is not None for r in res)
    return res


def test_arranque_crea_lector_documentos(srv_crudo, pg):
    cols = {f["column_name"]: f["data_type"] for f in pg.todos(
        "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = ?", ("lector_documentos",))}
    assert set(cols) == {"id", "project_id", "codigo", "codigo_clave", "titulo", "version", "nombre_archivo", "paginas",
                         "tamano_bytes", "huella_archivo", "autorizado_por", "autorizado_en", "autorizacion_texto",
                         "autorizacion_version", "retirado_por", "retirado_en", "retiro_motivo", "creado_en"}
    assert cols["autorizado_en"] == "double precision" and cols["creado_en"] == "double precision"
    assert cols["paginas"] == "integer" and cols["id"] == "text"
    indices = {f["indexname"] for f in pg.todos("SELECT indexname FROM pg_indexes WHERE tablename = ?", ("lector_documentos",))}
    assert "idx_lector_doc_proyecto" in indices


def test_altas_simultaneas_del_mismo_codigo(srv, url_base, pg):
    for ronda in range(RONDAS):
        pid = sembrar(pg)
        codigo = "MAN-%02d" % ronda
        res = disparar(srv, url_base, pid, [lambda: srv.alta(pid, codigo) for _ in range(HILOS)],
                       "puerta" if ronda % 2 else "libre")
        estados = sorted(e for e, _ in res)
        assert estados == [200] + [409] * (HILOS - 1), (ronda, res)
        assert {j.get("reason") for e, j in res if e == 409} == {"codigo_repetido"}
        filas = pg.todos("SELECT codigo_clave FROM lector_documentos WHERE project_id = ?", (pid,))
        assert [f["codigo_clave"] for f in filas] == [codigo.lower()]


def test_altas_simultaneas_con_codigos_distintos_respetan_el_tope(srv, url_base, pg):
    for ronda in range(RONDAS):
        pid = sembrar(pg, documentos=59)
        res = disparar(srv, url_base, pid,
                       [(lambda i=i: srv.alta(pid, "NUEVO-%02d-%d" % (ronda, i))) for i in range(HILOS)],
                       "puerta" if ronda % 2 else "libre")
        estados = sorted(e for e, _ in res)
        assert estados == [200] + [409] * (HILOS - 1), (ronda, res)
        assert {j.get("reason") for e, j in res if e == 409} == {"tope_documentos"}
        assert pg.uno("SELECT COUNT(*) AS n FROM lector_documentos WHERE project_id = ?", (pid,))["n"] == 60


# ------------------------------------------------------------------ Reedi (etapa 2): tablas y reservas del tope
def test_arranque_crea_tablas_del_lector_etapa2(srv_crudo, pg):
    cols = {f["column_name"]: f["data_type"] for f in pg.todos(
        "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = ?", ("lector_lecturas",))}
    assert set(cols) == {"id", "project_id", "documento_id", "tipo", "clave", "huella_texto", "paginas_json", "caracteres",
                         "modelo", "versiones_json", "estado", "reserva_usd", "costo_usd", "corrida_id", "salida_json",
                         "creado_por", "creado_en", "terminado_en"}
    assert cols["reserva_usd"] == "double precision" and cols["costo_usd"] == "double precision"
    assert cols["caracteres"] == "integer" and cols["creado_en"] == "double precision"
    unico = pg.uno("SELECT indexdef FROM pg_indexes WHERE tablename = ? AND indexname = ?",
                   ("lector_lecturas", "uq_lector_lectura_clave"))
    assert unico is not None and "UNIQUE" in unico["indexdef"].upper() and "estado" in unico["indexdef"]
    assert "WHERE" in unico["indexdef"].upper()          # indice unico PARCIAL: una fallida no traba la misma clave
    sel = {f["column_name"] for f in pg.todos(
        "SELECT column_name FROM information_schema.columns WHERE table_name = ?", ("lector_selecciones",))}
    assert sel == {"documento_id", "project_id", "huella_entrada", "version_reduccion", "huella_reduccion",
                   "secciones_json", "caracteres", "guardada_por", "guardada_en"}


def _doc_listo_pg(srv, pid, paginas):
    """Alta del manual y alta en «Documentos del cliente» de la ficha (identidad dev de ALLOW_NO_AUTH)."""
    r = requests.post(f"{srv.base}/api/projects/{pid}/lector/documentos", timeout=60, json={
        "codigo": "MAN-0001", "titulo": "Manual de prueba", "version": "1", "nombre_archivo": "m.pdf", "paginas": paginas,
        "tamano_bytes": 1000, "huella_archivo": "b" * 64, "autorizo": True})
    assert r.status_code == 200, r.text
    g = requests.get(f"{srv.base}/api/projects/{pid}/ficha", timeout=60).json()
    filas = [{"id": f["id"], "datos": f["datos"]} for f in g["ficha"]["listas"]["documentos_cliente"]]
    filas.append({"id": None, "datos": {"codigo": "MAN-0001", "titulo": "Manual de prueba"},
                  "fuente": {"tipo": "declarado", "ref": "Cliente"}})
    cuerpo = {"base_rev": g["rev"], "cambios": {"listas": {"documentos_cliente": filas}}}
    if g["rev"] > 0:
        cuerpo["motivo"] = "Documento del cliente agregado."
    assert requests.post(f"{srv.base}/api/projects/{pid}/ficha", json=cuerpo, timeout=60).status_code == 200
    return r.json()["documento"]["id"]


def test_reservas_simultaneas_no_pasan_el_tope(url_base, srv_crudo, pg):
    """Cuatro selecciones DISTINTAS del mismo proyecto a la vez, con tope 0.5 (cada reserva ronda 0.17): ninguna pasada
    deja gastado + reservado por encima del tope, y las que entran quedan listas con su costo real. La reserva sigue
    serializada por la fila del proyecto (READ COMMITTED no alcanza). Proveedor simulado; sin red."""
    from _lector_ayudas import doc as _doc, marcador, pag, relleno
    from agentes import lector_entrada, lector_reduccion
    import json as _json

    paginas = [pag(n, ("%d. Descripcion general del sistema" % n, 14), *relleno(5)) for n in range(1, 7)]
    cuerpo = _doc(*paginas, marcadores=[marcador("Descripcion general", 1)])
    reduccion = lector_reduccion.reducir(lector_entrada.validar(cuerpo, 6))
    ids = [s["id"] for s in reduccion["secciones"]]
    opcionales = [s["id"] for s in reduccion["secciones"] if not s["siempre"]]
    assert len(opcionales) >= HILOS
    d = tempfile.mkdtemp(prefix="sv_pgl_reedi_")
    guion = os.path.join(d, "guion.json")
    with open(guion, "w", encoding="utf-8") as f:
        _json.dump([{"afirmaciones": [{"apartado": "que_hace", "texto": "El sistema de ejemplo registra las corridas del laboratorio.",
                                      "pagina": 2, "cita": "lorem ipsum dolor sit amet consectetur"}], "alertas": []}], f)
    s = SrvPg(url_base, d, extra={"AGENTES_HABILITADOS": "true", "LECTOR_HABILITADO": "1", "AGENTES_GUION": guion,
                                  "LECTOR_TOPE_USD_PROYECTO": "0.5", "AI_DAILY_LIMIT_PER_USER": "10000",
                                  "AI_DAILY_LIMIT": "10000", "AI_MONTHLY_LIMIT": "100000"})
    try:
        pid = sembrar(pg)
        doc = _doc_listo_pg(s, pid, 6)

        def pedir_con(quitar):
            c = dict(cuerpo)
            c["secciones"] = [i for i in ids if i != quitar]
            return lambda: _post(s, pid, doc, c)

        res = disparar(s, url_base, pid, [pedir_con(q) for q in opcionales[:HILOS]], "puerta")
        for estado, j in res:
            assert estado == 200 or (estado == 409 and j.get("reason") in ("tope_proyecto", "lectura_en_curso")), res
        g = pg.uno("SELECT COALESCE(SUM(CASE WHEN estado = 'en_curso' THEN reserva_usd ELSE COALESCE(costo_usd, 0) END), 0) "
                   "AS total FROM lector_lecturas WHERE project_id = ?", (pid,))["total"]
        assert g <= 0.5 + 1e-9
        assert pg.uno("SELECT COUNT(*) AS n FROM lector_lecturas WHERE project_id = ? AND estado = 'en_curso'", (pid,))["n"] == 0
        listas = pg.uno("SELECT COUNT(*) AS n FROM lector_lecturas WHERE project_id = ? AND estado = 'lista'", (pid,))["n"]
        assert listas == sum(1 for e, _ in res if e == 200) and listas >= 1
    finally:
        s.stop()
        shutil.rmtree(d, ignore_errors=True)


def _post(s, pid, doc, cuerpo):
    r = requests.post(f"{s.base}/api/projects/{pid}/lector/documentos/{doc}/proponer-descripcion", json=cuerpo, timeout=300)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, {}
