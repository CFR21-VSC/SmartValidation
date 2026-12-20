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
from agentes import proyecto as _ag_proyecto  # noqa: E402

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
    def __init__(self, url, tmp, extra=None, lanzador=None):
        self.lanzador = lanzador or LANZADOR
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
        self.proc = subprocess.Popen([sys.executable, "-u", str(self.lanzador), str(self.port)], cwd=str(TESTS.parent),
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
               "created_by, created_at, updated_at, ia_consent_usuario, ia_consent_en, ia_consent_version) "
               "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (pid, "P", "S", "in_progress", '{"systemInfo": {}, "tests": [], "groups": [], "protocols": []}',
                ahora, 0.0, USUARIO, ahora, ahora, USUARIO, "2026-01-01T00:00:00+00:00",
                _ag_proyecto.CONSENTIMIENTO_VERSION))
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
                   "secciones_json", "caracteres", "guardada_por", "guardada_en", "largo_mensaje"}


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


LANZADOR_LENTO = TESTS / "_lanzar_server_pg_lento.py"
ENV_REEDI = {"AGENTES_HABILITADOS": "true", "LECTOR_HABILITADO": "1", "AI_DAILY_LIMIT_PER_USER": "10000",
             "AI_DAILY_LIMIT": "10000", "AI_MONTHLY_LIMIT": "100000"}


def _cuerpo_manual(paginas_n=6):
    from _lector_ayudas import doc as _doc, marcador, pag, relleno
    from agentes import lector_entrada, lector_reduccion
    paginas = [pag(n, ("%d. Descripcion general del sistema" % n, 14), *relleno(5)) for n in range(1, paginas_n + 1)]
    cuerpo = _doc(*paginas, marcadores=[marcador("Descripcion general", 1)])
    red = lector_reduccion.reducir(lector_entrada.validar(cuerpo, paginas_n))
    return cuerpo, [s["id"] for s in red["secciones"]], [s["id"] for s in red["secciones"] if not s["siempre"]]


def _guion_valido(d):
    import json as _json
    ruta = os.path.join(d, "guion.json")
    with open(ruta, "w", encoding="utf-8") as f:
        _json.dump([{"afirmaciones": [{"apartado": "que_hace", "texto": "El sistema de ejemplo registra las corridas del laboratorio.",
                                      "pagina": 2, "cita": "lorem ipsum dolor sit amet consectetur"}], "alertas": []}], f)
    return ruta


def _proponer_http(s, pid, doc, cuerpo):
    """Un pedido de propuesta; si el servidor esta con sus dos plazas del lector ocupadas (429 ocupado) reintenta."""
    for _ in range(100):
        r = requests.post(f"{s.base}/api/projects/{pid}/lector/documentos/{doc}/proponer-descripcion", json=cuerpo, timeout=300)
        try:
            j = r.json()
        except ValueError:
            j = {}
        if r.status_code == 429 and j.get("reason") == "ocupado":
            time.sleep(0.1)
            continue
        return r.status_code, j
    return 429, {"reason": "ocupado"}


def _esperar(condicion, segundos=60):
    limite = time.time() + segundos
    while time.time() < limite:
        if condicion():
            return True
        time.sleep(0.05)
    return False


def _llamadas(ruta):
    return len(open(ruta, encoding="utf-8").read().split()) if os.path.exists(ruta) else 0


def test_misma_seleccion_a_la_vez_una_sola_llamada_y_luego_se_reutiliza(url_base, srv_crudo, pg):
    """Foco 2: con el modelo detenido (la reserva sigue en curso) llegan tres pedidos mas de la misma seleccion: una sola
    llamada al modelo, los demas 409 lectura_en_curso; despues se reutiliza la guardada."""
    cuerpo, ids, _opc = _cuerpo_manual()
    cuerpo["secciones"] = ids
    d = tempfile.mkdtemp(prefix="sv_pgl_misma_")
    puerta, entradas = os.path.join(d, "puerta"), os.path.join(d, "entradas")
    s = SrvPg(url_base, d, extra={**ENV_REEDI, "AGENTES_GUION": _guion_valido(d), "LECTOR_PRUEBA_PUERTA": puerta,
                                  "LECTOR_PRUEBA_ENTRADAS": entradas}, lanzador=LANZADOR_LENTO)
    try:
        pid = sembrar(pg)
        doc = _doc_listo_pg(s, pid, 6)
        resultados, barrera = [], threading.Barrier(4)

        def correr():
            barrera.wait(timeout=30)
            resultados.append(_proponer_http(s, pid, doc, cuerpo))

        hilos = [threading.Thread(target=correr) for _ in range(4)]
        for h in hilos:
            h.start()
        assert _esperar(lambda: _llamadas(entradas) >= 1)          # uno ya reservo y esta con el modelo
        assert _esperar(lambda: len(resultados) >= 3)               # los otros tres contestaron sin esperar al modelo
        assert [j.get("reason") for e, j in resultados] == ["lectura_en_curso"] * 3, resultados
        assert _llamadas(entradas) == 1
        open(puerta, "w").close()
        for h in hilos:
            h.join(timeout=120)
        assert sorted(e for e, _ in resultados) == [200, 409, 409, 409]
        e, j = _proponer_http(s, pid, doc, cuerpo)
        assert e == 200 and j["reutilizada"] is True and _llamadas(entradas) == 1
        assert pg.uno("SELECT COUNT(*) AS n FROM lector_lecturas WHERE project_id = ?", (pid,))["n"] == 1
    finally:
        open(puerta, "a").close()
        s.stop()
        shutil.rmtree(d, ignore_errors=True)


def test_reservas_simultaneas_no_pasan_el_tope(url_base, srv_crudo, pg):
    """Foco 2: cuatro selecciones DISTINTAS a la vez con tope 0.4 y reservas de unos 0.17: con el modelo detenido solo dos
    reservas caben; las otras dos reciben 409 tope_proyecto y lo reservado nunca pasa el tope."""
    cuerpo, ids, opcionales = _cuerpo_manual()
    assert len(opcionales) >= HILOS
    d = tempfile.mkdtemp(prefix="sv_pgl_tope_")
    puerta, entradas = os.path.join(d, "puerta"), os.path.join(d, "entradas")
    s = SrvPg(url_base, d, extra={**ENV_REEDI, "AGENTES_GUION": _guion_valido(d), "LECTOR_PRUEBA_PUERTA": puerta,
                                  "LECTOR_PRUEBA_ENTRADAS": entradas, "LECTOR_TOPE_USD_PROYECTO": "0.4"},
               lanzador=LANZADOR_LENTO)
    try:
        pid = sembrar(pg)
        doc = _doc_listo_pg(s, pid, 6)
        resultados, barrera = [], threading.Barrier(HILOS)

        def correr(quitar):
            c = dict(cuerpo)
            c["secciones"] = [i for i in ids if i != quitar]
            barrera.wait(timeout=30)
            resultados.append(_proponer_http(s, pid, doc, c))

        hilos = [threading.Thread(target=correr, args=(q,)) for q in opcionales[:HILOS]]
        for h in hilos:
            h.start()
        assert _esperar(lambda: _llamadas(entradas) >= 2)
        assert _esperar(lambda: len(resultados) >= 2)
        reservado = pg.uno("SELECT COALESCE(SUM(reserva_usd), 0) AS n FROM lector_lecturas WHERE project_id = ? "
                           "AND estado = 'en_curso'", (pid,))["n"]
        assert 0 < reservado <= 0.4 + 1e-9 and _llamadas(entradas) == 2, (reservado, _llamadas(entradas))
        assert all(e == 409 and j.get("reason") == "tope_proyecto" for e, j in resultados), resultados
        open(puerta, "w").close()
        for h in hilos:
            h.join(timeout=120)
        assert sorted(e for e, _ in resultados) == [200, 200, 409, 409] and _llamadas(entradas) == 2
    finally:
        open(puerta, "a").close()
        s.stop()
        shutil.rmtree(d, ignore_errors=True)


def _servidor_reedi(url_base, prefijo):
    d = tempfile.mkdtemp(prefix=prefijo)
    return SrvPg(url_base, d, extra={**ENV_REEDI, "AGENTES_GUION": _guion_valido(d)}), d


# En Postgres el cupo de lecturas por usuario y minuto es fijo (6): cada prueba que arma varias lecturas tiene su propio
# servidor (cupo propio) y prepara como mucho 4, para no depender del orden ni de lo que corrio antes.
@pytest.fixture(scope="module")
def srv_reedi_a(url_base, srv_crudo):
    s, d = _servidor_reedi(url_base, "sv_pgl_acepta_a_")
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def srv_reedi_b(url_base, srv_crudo):
    s, d = _servidor_reedi(url_base, "sv_pgl_acepta_b_")
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def _lectura_lista(s, pid):
    cuerpo, ids, _ = _cuerpo_manual()
    cuerpo["secciones"] = ids
    doc = _doc_listo_pg(s, pid, 6)
    e, j = _proponer_http(s, pid, doc, cuerpo)
    assert e == 200, j
    return j["lectura"]["id"]


def _aceptar_http(s, pid, lid, texto, vista=None):
    r = requests.post(f"{s.base}/api/projects/{pid}/lector/lecturas/{lid}/aceptar-descripcion", timeout=120,
                      json={"afirmaciones": ["A-01"], "texto": texto, "descripcion_vista_sha256": vista, "reemplazar": False})
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, {}


def _texto(marca):
    return (f"Descripcion {marca} del sistema de ejemplo del Laboratorio Ejemplo. " * 4).strip()


def test_dos_aceptaciones_concurrentes_con_la_misma_huella_solo_una_escribe(srv_reedi_a, url_base, pg):
    srv_reedi = srv_reedi_a
    """I1: en READ COMMITTED las dos leerian «sin descripcion» y la segunda pisaria a la primera sin el 409."""
    for ronda in range(4):
        pid = sembrar(pg)
        lid = _lectura_lista(srv_reedi, pid)
        textos = [_texto("A"), _texto("B")]
        res = disparar(srv_reedi, url_base, pid, [lambda t=t: _aceptar_http(srv_reedi, pid, lid, t) for t in textos],
                       "puerta" if ronda % 2 else "libre")
        assert sorted(e for e, _ in res) == [200, 409], (ronda, res)
        assert [j.get("reason") for e, j in res if e == 409] == ["descripcion_cambio"]
        ganador = textos[[e for e, _ in res].index(200)]
        assert pg.uno("SELECT descripcion_sistema AS d FROM projects WHERE id = ?", (pid,))["d"] == ganador


def test_una_aceptacion_y_un_put_concurrentes_no_pierden_el_409_debido(srv_reedi_b, url_base, pg):
    srv_reedi = srv_reedi_b
    """I1: si el PUT se confirmo antes, la aceptacion (que vio «sin descripcion») recibe 409 descripcion_cambio; si la
    aceptacion fue primera, el PUT la ve como «antes». Nunca las dos a la vez con una descripcion perdida."""
    import re as _re
    for ronda in range(4):
        pid = sembrar(pg)
        lid = _lectura_lista(srv_reedi, pid)
        t_acepta, t_put = _texto("ACEPTADA"), _texto("PUT")

        def put():
            r = requests.put(f"{srv_reedi.base}/api/projects/{pid}/descripcion", json={"descripcion_sistema": t_put}, timeout=120)
            return r.status_code, r.json()

        res = disparar(srv_reedi, url_base, pid, [lambda: _aceptar_http(srv_reedi, pid, lid, t_acepta), put],
                       "puerta" if ronda % 2 else "libre")
        (e_acepta, j_acepta), (e_put, _) = res
        assert e_put == 200 and e_acepta in (200, 409), res
        antes = int(_re.search(r"antes (\d+)", pg.uno(
            "SELECT detail FROM audit_events WHERE project_id = ? AND action = 'proyecto_descripcion'", (pid,))["detail"]).group(1))
        if e_acepta == 200:
            assert antes == len(t_acepta), (ronda, res, antes)          # el PUT vino despues y vio lo aceptado
        else:
            assert j_acepta["reason"] == "descripcion_cambio" and antes == 0, (ronda, res, antes)
        assert pg.uno("SELECT descripcion_sistema AS d FROM projects WHERE id = ?", (pid,))["d"] == t_put
