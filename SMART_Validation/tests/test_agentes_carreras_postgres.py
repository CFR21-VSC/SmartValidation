"""Las protecciones del panel de agentes, ejecutadas DE VERDAD contra PostgreSQL (hasta ahora solo corrieron en SQLite).

Se saltea entero si no esta `SV_PG_PRUEBA_URL` (la URL de un Postgres local DESCARTABLE, p. ej.
postgresql://postgres:<clave>@127.0.0.1:55432/<base>). Si esta y el host no es 127.0.0.1/localhost, aborta la sesion:
nunca se debe poder apuntar esto a produccion. Cada corrida crea su propia base (CREATE DATABASE sv_carr_<hex>) dentro de
esa instancia y la borra al terminar; no toca la base de la URL. No lee `.env` ni llama a ningun proveedor real de IA
(proveedor simulado por AGENTES_GUION). Datos sinteticos; ningun texto de descripcion sale a la consola.

Se maneja el servidor real por HTTP en subprocesos (tests/_lanzar_server_pg.py, que solo baja sslmode porque el Postgres
de prueba no ofrece TLS y db_adapter lo exige). El servidor corre tal cual, con las filas reales del adaptador (RealDictRow).
Dos arranques: srv_crudo sobre la base vacia y srv, un segundo arranque sobre la base ya migrada.

Las carreras se fuerzan de dos maneras, por ronda y alternadas:
  libre : Barrier que suelta los pedidos juntos.
  puerta: una transaccion de prueba toma el candado de la fila del proyecto; se sueltan los pedidos, se espera a que
          queden bloqueados en su escritura (pg_stat_activity) habiendo ya LEIDO el estado viejo, y se libera. Asi el
          orden "los dos leyeron antes de escribir" se da en cada ronda y es el que ponen a prueba las condiciones de
          los UPDATE bajo READ COMMITTED.
"""
import json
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
from test_agentes_clasificador import DESCRIPCION, salida_buena  # noqa: E402
from agentes import arbol_gamp, bitacora, clasificador_gamp, proyecto  # noqa: E402
from agentes.proveedor import ProveedorSimulado  # noqa: E402

RONDAS = int(os.environ.get("SV_PG_PRUEBA_RONDAS", "40"))
RONDAS_ESQ3 = max(30, RONDAS * 3 // 4)
LANZADOR = TESTS / "_lanzar_server_pg.py"
PUERTOS_VEDADOS = {11294, 11295, 8090, 8765}
MOTIVO = "El proveedor documenta la validacion."
USUARIO = "dev"    # identidad de ALLOW_NO_AUTH


# ------------------------------------------------------------------ acceso directo a Postgres
class Pg:
    """Conexion psycopg2 en autocommit con la interfaz minima de db_adapter (execute con ?, fetchone, rowcount)."""

    def __init__(self, url):
        self.raw = psycopg2.connect(url, sslmode="disable", connect_timeout=10)
        self.raw.autocommit = True
        self.fabrica = psycopg2.extras.RealDictCursor

    def execute(self, sql, params=()):
        cur = self.raw.cursor(cursor_factory=self.fabrica)
        cur.execute(sql.replace("?", "%s"), params)
        return cur

    def uno(self, sql, params=()):
        return self.execute(sql, params).fetchone()

    def close(self):
        self.raw.close()


def _url_con_base(base):
    p = urlparse(URL_PRUEBA)
    return p._replace(path="/" + base).geturl()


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
    def __init__(self, url, tmp, guion):
        self.url, self.tmp = url, tmp
        self.ventana = []                  # instantes de los pedidos HTTP (el limite global es 200 por minuto y por IP)
        self.candado = threading.Lock()
        for _ in range(5):
            try:
                self._arrancar(guion)
                return
            except _arranque.PuertoOcupado:
                time.sleep(1)
        raise RuntimeError("sin puerto propio tras 5 intentos")

    def _arrancar(self, guion):
        self.port = _puerto_libre()
        quitar = ("R2_", "RESEND", "FIRMAS", "BRIDGE", "AUTH_", "ANTHROPIC", "AUDIT", "ENV", "DB_PATH", "DATA_DIR",
                  "ALLOWED_ORIGIN", "SUPERADMIN", "USER", "ADMIN_")
        env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL" and not k.upper().startswith(quitar)}
        env.update({"DATABASE_URL": self.url, "DATA_DIR": self.tmp, "DB_PATH": os.path.join(self.tmp, "no_se_usa.db"),
                    "ALLOW_NO_AUTH": "true", "AGENTES_HABILITADOS": "true", "AGENTES_GUION": guion,
                    "ANTHROPIC_API_KEY": "", "FIRMAS_BASE_URL": "", "BRIDGE_API_KEY": "", "SV_SIN_DOTENV": "1",
                    "PORT": str(self.port), "EVIDENCE_COMPRESS": "0"})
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

    def cupo(self, n):
        """Espera hasta que n pedidos mas entren holgados en el limite global (200/min): nunca se cuenta un 429 como resultado."""
        while True:
            with self.candado:
                ahora = time.time()
                self.ventana = [t for t in self.ventana if ahora - t < 60]
                if len(self.ventana) + n <= 140:
                    self.ventana.extend([ahora] * n)
                    return
                espera = 60 - (ahora - self.ventana[0]) + 0.2
            time.sleep(max(0.2, espera))

    def http(self, metodo, ruta, cuerpo=None, sesion=None):
        s = sesion or requests
        r = s.request(metodo, self.base + ruta, json=cuerpo, timeout=60)
        try:
            j = r.json()
        except ValueError:
            j = {}
        return r.status_code, j


@pytest.fixture(scope="module")
def guion(tmp_path_factory):
    guia = arbol_gamp.cargar_guia()
    ruta = tmp_path_factory.mktemp("guion_pg") / "guion.json"
    ruta.write_text(json.dumps([salida_buena(guia)]), encoding="utf-8")
    return str(ruta)


@pytest.fixture(scope="module")
def srv_crudo(url_base, guion):
    """Primer arranque: sobre la base VACIA."""
    d = tempfile.mkdtemp(prefix="sv_pg_crudo_")
    s = SrvPg(url_base, d, guion)
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def srv(url_base, guion, srv_crudo):
    """Segundo arranque sobre la misma base (migraciones ya aplicadas)."""
    d = tempfile.mkdtemp(prefix="sv_pg_srv_")
    s = SrvPg(url_base, d, guion)
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture()
def pg(url_base):
    c = Pg(url_base)
    yield c
    c.close()


# ------------------------------------------------------------------ siembra y lectura
_SALIDA = {}


def salida_clasificada():
    if not _SALIDA:
        _SALIDA["s"] = clasificador_gamp.clasificar(DESCRIPCION, ProveedorSimulado([salida_buena(arbol_gamp.cargar_guia())]))
    return _SALIDA["s"]


def snapshot(cat=None):
    info = {"projectName": "P"}
    if cat:
        info["categoriaGamp"] = cat
    return {"systemInfo": info, "tests": [], "groups": [], "protocols": []}


def sembrar(pg, *, columna=None, snap_cat=None, rev="auto", origen=None, con_corrida=True, listo=True):
    """Proyecto sintetico (+ una corrida con la descripcion vigente). Devuelve (project_id, rev, corrida_id)."""
    pid = "proj_19%08d_%s" % (random.randint(0, 99999999), "".join(random.choices(string.ascii_lowercase, k=6)))
    r0 = time.time() - 1000 if rev == "auto" else rev
    ahora = time.time() - 1000
    pg.execute(
        "INSERT INTO projects (id, name, system_name, status, snapshot_json, snapshot_rev, snapshot_stamp, created_by, "
        "created_at, updated_at, gamp_category, gamp_origen, descripcion_sistema, ia_consent_usuario, ia_consent_en, "
        "ia_consent_version) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (pid, "P", "S", "in_progress", json.dumps(snapshot(snap_cat)), r0, 0.0, USUARIO, ahora, ahora, columna, origen,
         DESCRIPCION if listo else None, USUARIO if listo else None, "2026-01-01T00:00:00+00:00" if listo else None,
         proyecto.CONSENTIMIENTO_VERSION if listo else None))
    cid = None
    if con_corrida:
        cid = bitacora.registrar(pg, agente="clasificador_gamp", project_id=pid, usuario=USUARIO, entrada=DESCRIPCION,
                                 salida=salida_clasificada())
    return pid, r0, cid


def fila(pg, pid):
    return dict(pg.uno("SELECT gamp_category, gamp_origen, gamp_decidida_por, snapshot_rev, updated_at "
                       "FROM projects WHERE id = ?", (pid,)))


def n_audit(pg, pid, accion):
    return pg.uno("SELECT COUNT(*) AS n FROM audit_events WHERE project_id = ? AND action = ?", (pid, accion))["n"]


def corrida(pg, cid):
    return dict(pg.uno("SELECT decision, categoria_final, decision_usuario FROM agent_runs WHERE id = ?", (cid,)))


# ------------------------------------------------------------------ pedidos
def cuerpo_decision(decision, cat, vista="", **extra):
    c = {"decision": decision, "categoria_final": cat, "categoria_vigente_vista": vista, **extra}
    if decision == "modificada":
        c["motivo"] = MOTIVO
        c["confirmar_cambio"] = True
    return c


def req_decision(srv, pid, cid, cuerpo):
    return lambda: srv.http("POST", f"/api/projects/{pid}/agentes/corridas/{cid}/decision", cuerpo, requests.Session())


def req_categoria(srv, pid, cat, vista):
    return lambda: srv.http("POST", f"/api/projects/{pid}/agentes/categoria",
                            {"categoria": cat, "motivo": MOTIVO, "categoria_vigente_vista": vista}, requests.Session())


def req_guardado(srv, pid, base_rev, cat):
    return lambda: srv.http("POST", f"/api/projects/{pid}/snapshot",
                            {"snapshot": snapshot(cat), "baseRev": base_rev, "projectName": "P"}, requests.Session())


def req_delta(srv, pid, base_rev, cat):
    return lambda: srv.http("POST", f"/api/projects/{pid}/snapshot/delta",
                            {"baseRev": base_rev, "changes": {"meta": {"systemInfo": snapshot(cat)["systemInfo"]}}},
                            requests.Session())


def esperando(pg_admin, url_base):
    return pg_admin.uno("SELECT COUNT(*) AS n FROM pg_stat_activity WHERE datname = current_database() "
                        "AND wait_event_type = 'Lock'")["n"]


def disparar(srv, url_base, pid, pedidos, modo, estadisticas):
    """Suelta los pedidos juntos (Barrier). En modo 'puerta' antes toma el candado de la fila del proyecto y lo libera
    cuando los pedidos ya leyeron y quedaron bloqueados escribiendo. Devuelve la lista de (estado, cuerpo)."""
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
    for h in hilos:
        h.start()
    if puerta is not None:
        mon = Pg(url_base)
        try:
            fin = time.time() + 6
            while time.time() < fin and esperando(mon, url_base) < n:
                time.sleep(0.05)
            estadisticas["bloqueados" if esperando(mon, url_base) >= n else "sin_bloqueo"] += 1
        finally:
            mon.close()
        time.sleep(0.15)
        puerta.rollback()
        puerta.close()
    for h in hilos:
        h.join(60)
    assert not fallos, f"un pedido fallo en el cliente: {fallos}"
    return res


def modos(i):
    return "puerta" if i % 2 else "libre"


def nueva_estadistica():
    return {"bloqueados": 0, "sin_bloqueo": 0, "resultados": {}}


# ================================================================== 5. esquema y arranque sobre Postgres vacio
def test_arranque_sobre_base_vacia_crea_esquema_de_agentes(srv_crudo, url_base):
    pg = Pg(url_base)
    try:
        tablas = {r["table_name"] for r in pg.execute("SELECT table_name FROM information_schema.tables "
                                                      "WHERE table_schema = 'public'").fetchall()}
        assert {"projects", "agent_runs", "audit_events", "users", "documents"} <= tablas, sorted(tablas)
        cols = {r["column_name"] for r in pg.execute("SELECT column_name FROM information_schema.columns "
                                                     "WHERE table_name = 'projects'").fetchall()}
        for c in ("gamp_category", "gamp_origen", "gamp_decidida_por", "gamp_decidida_en", "descripcion_sistema",
                  "ia_consent_usuario", "ia_consent_en", "ia_consent_version", "snapshot_rev"):
            assert c in cols, f"falta projects.{c}"
        cols_run = {r["column_name"] for r in pg.execute("SELECT column_name FROM information_schema.columns "
                                                         "WHERE table_name = 'agent_runs'").fetchall()}
        assert set(bitacora._COLUMNAS) <= cols_run
        tipo = pg.uno("SELECT data_type FROM information_schema.columns WHERE table_name = 'agent_runs' "
                      "AND column_name = 'costo_usd'")["data_type"]
        assert tipo == "double precision"
    finally:
        pg.close()
    salida = srv_crudo.salida()
    assert "[startup] ERROR" not in salida and "Traceback" not in salida, salida[-1500:]


def test_segundo_arranque_sobre_la_base_ya_migrada_es_limpio(srv, srv_crudo):
    """El segundo servidor (srv) levanto sobre la base que ya inicializo srv_crudo: las migraciones son idempotentes."""
    salida = srv.salida()
    assert "[startup] ERROR" not in salida and "Traceback" not in salida, salida[-1500:]
    assert requests.get(srv.base + "/health", timeout=5).status_code == 200


# ================================================================== las rutas de agentes no dan 500 con las filas de Postgres
def _sembrar_crudo(url_base):
    pg = Pg(url_base)
    try:
        return pg, sembrar(pg, con_corrida=True)
    except BaseException:
        pg.close()
        raise


def test_ruta_sin_500_en_postgres_estado(srv_crudo, url_base):
    pg, (pid, _, _) = _sembrar_crudo(url_base)
    try:
        estado, cuerpo = srv_crudo.http("GET", f"/api/projects/{pid}/agentes/estado")
        assert estado == 200, (estado, cuerpo, [l for l in srv_crudo.salida().splitlines() if "AGENTES" in l][-3:])
    finally:
        pg.close()


def test_ruta_sin_500_en_postgres_consentimiento(srv_crudo, url_base):
    pg, (pid, _, _) = _sembrar_crudo(url_base)
    try:
        estado, cuerpo = srv_crudo.http("POST", f"/api/projects/{pid}/agentes/consentimiento",
                                        {"version": proyecto.CONSENTIMIENTO_VERSION})
        assert estado == 200, (estado, cuerpo, [l for l in srv_crudo.salida().splitlines() if "AGENTES" in l][-3:])
    finally:
        pg.close()


def test_ruta_sin_500_en_postgres_decision(srv_crudo, url_base):
    pg, (pid, _, cid) = _sembrar_crudo(url_base)
    try:
        cat = salida_clasificada()["categoria_propuesta"]
        estado, cuerpo = srv_crudo.http("POST", f"/api/projects/{pid}/agentes/corridas/{cid}/decision",
                                        cuerpo_decision("aceptada", cat))
        assert estado == 200, (estado, cuerpo, [l for l in srv_crudo.salida().splitlines() if "AGENTES" in l][-3:])
    finally:
        pg.close()


def test_ruta_sin_500_en_postgres_categoria_manual(srv_crudo, url_base):
    pg, (pid, _, _) = _sembrar_crudo(url_base)
    try:
        estado, cuerpo = srv_crudo.http("POST", f"/api/projects/{pid}/agentes/categoria",
                                        {"categoria": "4", "motivo": MOTIVO, "categoria_vigente_vista": ""})
        assert estado == 200, (estado, cuerpo, [l for l in srv_crudo.salida().splitlines() if "AGENTES" in l][-3:])
    finally:
        pg.close()


def test_ruta_sin_500_en_postgres_ultima_corrida_id(srv_crudo, url_base):
    """bitacora.ultima_corrida_id usa fila[0]: la rama de decision que lo llama (y con ella aceptar/modificar)."""
    pg = Pg(url_base)
    try:
        pid, _, cid = sembrar(pg)
        try:
            assert bitacora.ultima_corrida_id(pg, pid, "clasificador_gamp") == cid
        except KeyError as e:
            pytest.fail(f"bitacora.ultima_corrida_id: fila[0] sobre una fila de Postgres da KeyError({e})")
    finally:
        pg.close()


# ================================================================== 1. dos decisiones concurrentes
def _verificar_decisiones(pg, pid, cid, res, pedidos_desc, ronda, modo):
    contexto = f"ronda {ronda} ({modo}) respuestas={[(e, c.get('reason') or c.get('error')) for e, c in res]}"
    estados = sorted(e for e, _ in res)
    assert estados == [200, 409], contexto
    perdedora = next(c for e, c in res if e == 409)
    razon = perdedora.get("reason")
    assert razon in ("categoria_cambio", "corrida_desactualizada") or \
        perdedora.get("error", "").startswith("Esta corrida ya tiene una decisi"), contexto
    ganadora = next(i for i, (e, _) in enumerate(res) if e == 200)
    decision, cat = pedidos_desc[ganadora]
    f = fila(pg, pid)
    assert f["gamp_category"] == f"GAMP {cat}", f"{contexto} fila={f}"
    assert f["gamp_origen"] == f"corrida:{cid}" and f["gamp_decidida_por"] == USUARIO, f"{contexto} fila={f}"
    c = corrida(pg, cid)
    assert c["decision"] == decision and c["categoria_final"] == cat, f"{contexto} corrida={c}"
    assert n_audit(pg, pid, "agente_decision") == 1, contexto
    return razon or "ya_decidida"


def _alterna(cat):
    return next(c for c in ("1", "3", "4", "5") if c != cat)


def test_dos_decisiones_misma_corrida_aceptar_vs_modificar(srv, url_base, pg):
    est = nueva_estadistica()
    cat = salida_clasificada()["categoria_propuesta"]
    otra = _alterna(cat)
    for i in range(RONDAS):
        pid, _, cid = sembrar(pg)
        desc = [("aceptada", cat), ("modificada", otra)]
        res = disparar(srv, url_base, pid, [req_decision(srv, pid, cid, cuerpo_decision("aceptada", cat)),
                                            req_decision(srv, pid, cid, cuerpo_decision("modificada", otra))],
                       modos(i), est)
        r = _verificar_decisiones(pg, pid, cid, res, desc, i, modos(i))
        est["resultados"][r] = est["resultados"].get(r, 0) + 1
    print("\n[PG] aceptar-vs-modificar:", est)


def test_dos_decisiones_misma_corrida_modificar_vs_modificar(srv, url_base, pg):
    est = nueva_estadistica()
    cat = salida_clasificada()["categoria_propuesta"]
    c1 = _alterna(cat)
    c2 = next(c for c in ("1", "3", "4", "5") if c not in (cat, c1))
    for i in range(RONDAS):
        pid, _, cid = sembrar(pg)
        desc = [("modificada", c1), ("modificada", c2)]
        res = disparar(srv, url_base, pid, [req_decision(srv, pid, cid, cuerpo_decision("modificada", c1)),
                                            req_decision(srv, pid, cid, cuerpo_decision("modificada", c2))],
                       modos(i), est)
        r = _verificar_decisiones(pg, pid, cid, res, desc, i, modos(i))
        est["resultados"][r] = est["resultados"].get(r, 0) + 1
    print("\n[PG] modificar-vs-modificar:", est)


@pytest.mark.parametrize("destinos", [("4", "5"), ("4", "4")], ids=["destinos_distintos", "mismo_destino"])
def test_dos_cambios_manuales_con_el_mismo_anterior(srv, url_base, pg, destinos):
    est = nueva_estadistica()
    for i in range(RONDAS):
        pid, _, _ = sembrar(pg, columna="GAMP 3", con_corrida=False)
        res = disparar(srv, url_base, pid, [req_categoria(srv, pid, destinos[0], "GAMP 3"),
                                            req_categoria(srv, pid, destinos[1], "GAMP 3")], modos(i), est)
        ctx = f"ronda {i} ({modos(i)}) respuestas={[(e, c.get('reason')) for e, c in res]}"
        assert sorted(e for e, _ in res) == [200, 409], ctx
        assert next(c for e, c in res if e == 409).get("reason") == "categoria_cambio", ctx
        ganadora = next(k for k, (e, _) in enumerate(res) if e == 200)
        f = fila(pg, pid)
        assert f["gamp_category"] == f"GAMP {destinos[ganadora]}" and f["gamp_origen"] == "manual_panel" \
            and f["gamp_decidida_por"] == USUARIO, f"{ctx} fila={f}"
        assert n_audit(pg, pid, "agente_categoria_manual") == 1, ctx
        est["resultados"]["ok"] = est["resultados"].get("ok", 0) + 1
    print("\n[PG] manual-vs-manual", destinos, est)


def test_decision_contra_cambio_manual_sin_categoria_previa(srv, url_base, pg):
    est = nueva_estadistica()
    cat = salida_clasificada()["categoria_propuesta"]
    otra = _alterna(cat)
    for i in range(RONDAS):
        pid, _, cid = sembrar(pg)
        res = disparar(srv, url_base, pid, [req_decision(srv, pid, cid, cuerpo_decision("aceptada", cat)),
                                            req_categoria(srv, pid, otra, "")], modos(i), est)
        ctx = f"ronda {i} ({modos(i)}) respuestas={[(e, c.get('reason')) for e, c in res]}"
        assert sorted(e for e, _ in res) == [200, 409], ctx
        assert next(c for e, c in res if e == 409).get("reason") == "categoria_cambio", ctx
        f = fila(pg, pid)
        if res[0][0] == 200:     # gano la decision
            assert f["gamp_category"] == f"GAMP {cat}" and f["gamp_origen"] == f"corrida:{cid}", f"{ctx} fila={f}"
            assert n_audit(pg, pid, "agente_decision") == 1 and n_audit(pg, pid, "agente_categoria_manual") == 0, ctx
            assert corrida(pg, cid)["decision"] == "aceptada", ctx
            quien = "decision"
        else:                    # gano el cambio manual: la decision se deshizo entera (la corrida sigue sin decidir)
            assert f["gamp_category"] == f"GAMP {otra}" and f["gamp_origen"] == "manual_panel", f"{ctx} fila={f}"
            assert n_audit(pg, pid, "agente_decision") == 0 and n_audit(pg, pid, "agente_categoria_manual") == 1, ctx
            assert corrida(pg, cid)["decision"] is None, f"{ctx} corrida={corrida(pg, cid)}"
            quien = "manual"
        est["resultados"][quien] = est["resultados"].get(quien, 0) + 1
    print("\n[PG] decision-vs-manual:", est)


# ================================================================== 2. guardado completo / delta contra una decision
def _carrera_guardado(srv, url_base, pg, guardado, rondas, respuesta=False):
    est = nueva_estadistica()
    for i in range(rondas):
        pid, r0, cid = sembrar(pg, columna="GAMP 3", snap_cat="GAMP 3")
        res = disparar(srv, url_base, pid, [req_decision(srv, pid, cid, cuerpo_decision("modificada", "4", "GAMP 3")),
                                            guardado(srv, pid, r0, "GAMP 5")], modos(i), est)
        (e_dec, c_dec), (e_gua, c_gua) = res
        ctx = f"ronda {i} ({modos(i)}) decision={e_dec}/{c_dec.get('reason')} guardado={e_gua}/{c_gua.get('reason') or c_gua.get('error')}"
        assert e_dec in (200, 409) and e_gua in (200, 409), ctx
        f = fila(pg, pid)
        if f["gamp_origen"] is not None:
            # decision registrada: la columna es la decidida, pase lo que pase con el guardado
            assert e_dec == 200 and f["gamp_origen"] == f"corrida:{cid}", f"{ctx} fila={f}"
            assert f["gamp_category"] == "GAMP 4", f"EL GUARDADO PISO LA DECISION: {ctx} fila={f}"
            if e_gua == 200 and respuesta:
                # lo que el guardado le CUENTA al cliente que guardo: tiene que ser la categoria que quedo, no la que leyo antes
                assert c_gua.get("gamp_category") == "GAMP 4" and c_gua.get("gamp_origen"),                     f"RESPUESTA DESACTUALIZADA: {ctx} la columna quedo en GAMP 4 pero el guardado responde gamp_category="                     f"{c_gua.get('gamp_category')} gamp_origen={c_gua.get('gamp_origen')}"
            e2, vista = srv.http("GET", f"/api/projects/{pid}/snapshot")
            assert e2 == 200 and vista.get("gamp_category") == "GAMP 4" \
                and (vista.get("snapshot") or {}).get("systemInfo", {}).get("categoriaGamp") == "GAMP 4", \
                f"{ctx} lo que ve la pantalla: {e2} {vista.get('gamp_category')}"
            assert n_audit(pg, pid, "agente_decision") == 1, ctx
            clave = "decision_gano_" + ("con_guardado_ok" if e_gua == 200 else "guardado_409")
        else:
            assert e_dec == 409, f"decision no registrada pero respondio {e_dec}: {ctx} fila={f}"
            assert corrida(pg, cid)["decision"] is None and n_audit(pg, pid, "agente_decision") == 0, ctx
            assert f["gamp_category"] == ("GAMP 5" if e_gua == 200 else "GAMP 3"), f"{ctx} fila={f}"
            clave = "guardado_primero"
        est["resultados"][clave] = est["resultados"].get(clave, 0) + 1
    print("\n[PG] guardado-vs-decision:", est)


def test_guardado_completo_concurrente_no_pisa_la_decision(srv, url_base, pg):
    _carrera_guardado(srv, url_base, pg, req_guardado, RONDAS)


def test_guardado_por_diferencias_concurrente_no_pisa_la_decision(srv, url_base, pg):
    _carrera_guardado(srv, url_base, pg, req_delta, RONDAS)


def test_guardado_completo_responde_la_categoria_que_quedo(srv, url_base, pg):
    _carrera_guardado(srv, url_base, pg, req_guardado, RONDAS_ESQ3, respuesta=True)


def test_guardado_por_diferencias_responde_la_categoria_que_quedo(srv, url_base, pg):
    """Hallazgo: el delta responde la categoria que leyo ANTES de escribir; si una decision se confirmo en el medio,
    la columna queda bien pero el cliente recibe la vieja (server.py, _api_snapshot_delta)."""
    _carrera_guardado(srv, url_base, pg, req_delta, RONDAS_ESQ3, respuesta=True)


# ================================================================== 3. leer_categoria_alineada con otra escritura en el medio
class PgConPausa(Pg):
    """Pg que se detiene justo antes del UPDATE de alineacion, con la transaccion abierta."""

    def __init__(self, url, en_pausa, seguir):
        super().__init__(url)
        self.en_pausa, self.seguir, self.llego = en_pausa, seguir, False

    def execute(self, sql, params=()):
        if not self.llego and sql.lstrip().startswith("UPDATE projects SET gamp_category = ?"):
            self.llego = True
            self.en_pausa.set()
            self.seguir.wait(120)
        return super().execute(sql, params)


def _alineacion(srv, url_base, pg, caso, rondas):
    est = nueva_estadistica()
    for i in range(rondas):
        # columna atrasada ("GAMP 5") respecto de la categoria que la pantalla ya tenia en el snapshot ("GAMP 3")
        pid, r0, cid = sembrar(pg, columna="GAMP 5", snap_cat="GAMP 3", rev=None if caso == "rev_nula" else "auto")
        if caso == "rev_nula":
            pg.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (time.time() - 1000, pid))
            r0 = pg.uno("SELECT updated_at FROM projects WHERE id = ?", (pid,))["updated_at"]
        en_pausa, seguir = threading.Event(), threading.Event()
        srv.cupo(2)         # antes de pausar a A: esperar el cupo con A detenido agotaria su espera
        a = PgConPausa(url_base, en_pausa, seguir)
        salida_a = {}

        def hilo_a():
            try:
                a.execute("BEGIN")
                salida_a["r"] = proyecto.leer_categoria_alineada(a, pid)
                a.execute("COMMIT")
            except BaseException as e:      # noqa: BLE001
                salida_a["error"] = repr(e)
                try:
                    a.execute("ROLLBACK")
                except Exception:
                    pass

        t = threading.Thread(target=hilo_a)
        t.start()
        llego = en_pausa.wait(20)
        try:
            ctx = f"ronda {i} caso {caso}"
            assert llego, f"{ctx}: leer_categoria_alineada no llego al UPDATE de alineacion: {salida_a}"
            if caso == "decision":
                e, c = req_decision(srv, pid, cid, cuerpo_decision("modificada", "4", "GAMP 3"))()
            else:
                e, c = req_guardado(srv, pid, r0, "GAMP 4")()
            assert e == 200, f"{ctx}: la escritura concurrente respondio {e} {c.get('reason') or c.get('error')}"
        finally:
            seguir.set()
            t.join(30)
            a.close()
        assert "error" not in salida_a, f"{ctx}: {salida_a}"
        f = fila(pg, pid)
        esperado = "GAMP 4"
        assert f["gamp_category"] == esperado, f"{ctx}: la alineacion dejo la columna en {f['gamp_category']} (esperada {esperado}); fila={f}"
        assert salida_a["r"] == (True, esperado), f"{ctx}: devolvio {salida_a['r']}"
        if caso == "decision":
            assert f["gamp_origen"] == f"corrida:{cid}", f"{ctx}: {f}"
        else:
            assert f["gamp_origen"] is None, f"{ctx}: {f}"
        est["resultados"]["ok"] = est["resultados"].get("ok", 0) + 1
    print(f"\n[PG] alineacion {caso}:", est)


@pytest.mark.parametrize("caso", ["guardado", "rev_nula", "decision"])
def test_alineacion_no_pisa_una_escritura_concurrente(srv, url_base, pg, caso):
    _alineacion(srv, url_base, pg, caso, RONDAS_ESQ3)


def test_alineacion_sola_alinea_la_columna_atrasada(url_base, pg):
    """Control: sin escritura concurrente la columna atrasada si se alinea (la prueba de arriba no pasa por no escribir nunca)."""
    pid, _, _ = sembrar(pg, columna="GAMP 5", snap_cat="GAMP 3", con_corrida=False)
    c = Pg(url_base)
    try:
        c.execute("BEGIN")
        assert proyecto.leer_categoria_alineada(c, pid) == (True, "GAMP 3")
        c.execute("COMMIT")
    finally:
        c.close()
    assert fila(pg, pid)["gamp_category"] == "GAMP 3"


# ================================================================== 4. flujo completo y corrida vigente
def test_flujo_completo_consentir_describir_clasificar_aceptar(srv, pg):
    pid, _, _ = sembrar(pg, con_corrida=False, listo=False)
    s = requests.Session()
    srv.cupo(8)
    e, j = srv.http("GET", f"/api/projects/{pid}/agentes/estado", sesion=s)
    assert e == 200 and j["consentimiento"]["vigente"] is False and j["descripcion"]["presente"] is False, (e, j)
    e, j = srv.http("POST", f"/api/projects/{pid}/agentes/clasificador-gamp", {}, s)
    assert e == 403 and j.get("reason") == "sin_consentimiento", (e, j)          # falla cerrada sin consentimiento
    e, j = srv.http("POST", f"/api/projects/{pid}/agentes/consentimiento", {"version": proyecto.CONSENTIMIENTO_VERSION}, s)
    assert e == 200 and j["consentimiento"]["vigente"] is True, (e, j)
    e, j = srv.http("PUT", f"/api/projects/{pid}/descripcion", {"descripcion_sistema": DESCRIPCION}, s)
    assert e == 200 and j["chars"] == len(DESCRIPCION.strip()), (e, j)
    e, j = srv.http("POST", f"/api/projects/{pid}/agentes/clasificador-gamp", {}, s)
    assert e == 200 and j["ok"] is True and j["resultado"] in ("propuesta", "requiere_humano"), (e, str(j)[:300])
    cid, cat = j["corrida_id"], j["categoria_propuesta"]
    assert cat in ("1", "3", "4", "5")
    e, j = srv.http("POST", f"/api/projects/{pid}/agentes/corridas/{cid}/decision", cuerpo_decision("aceptada", cat), s)
    assert e == 200 and j["gamp_category"] == f"GAMP {cat}" and j["gamp_origen"] == f"corrida:{cid}", (e, j)
    f = fila(pg, pid)
    assert f["gamp_category"] == f"GAMP {cat}" and f["gamp_origen"] == f"corrida:{cid}" and f["gamp_decidida_por"] == USUARIO
    assert corrida(pg, cid)["decision"] == "aceptada"
    assert n_audit(pg, pid, "agente_decision") == 1 and n_audit(pg, pid, "agente_corrida") == 1
    assert n_audit(pg, pid, "agente_consentimiento") == 1 and n_audit(pg, pid, "proyecto_descripcion") == 1
    e, j = srv.http("GET", f"/api/projects/{pid}/agentes/corridas", sesion=s)
    assert e == 200 and [c["id"] for c in j["corridas"]] == [cid] and j["corridas"][0]["decision"] == "aceptada", (e, j)
    # una segunda decision sobre la misma corrida no se acepta
    e, j = srv.http("POST", f"/api/projects/{pid}/agentes/corridas/{cid}/decision", cuerpo_decision("aceptada", cat, f"GAMP {cat}"), s)
    assert e == 409, (e, j)


def test_corrida_vigente_aceptar_la_anterior_da_409(srv, pg):
    pid, _, _ = sembrar(pg, con_corrida=False)
    s = requests.Session()
    srv.cupo(6)
    e1, j1 = srv.http("POST", f"/api/projects/{pid}/agentes/clasificador-gamp", {}, s)
    time.sleep(0.01)
    e2, j2 = srv.http("POST", f"/api/projects/{pid}/agentes/clasificador-gamp", {}, s)
    assert e1 == 200 and e2 == 200, (e1, e2)
    vieja, nueva, cat = j1["corrida_id"], j2["corrida_id"], j2["categoria_propuesta"]
    assert vieja != nueva
    e, j = srv.http("POST", f"/api/projects/{pid}/agentes/corridas/{vieja}/decision", cuerpo_decision("aceptada", cat), s)
    assert e == 409 and j.get("reason") == "corrida_desactualizada", (e, j)
    assert corrida(pg, vieja)["decision"] is None and fila(pg, pid)["gamp_origen"] is None
    assert n_audit(pg, pid, "agente_decision") == 0
    e, j = srv.http("POST", f"/api/projects/{pid}/agentes/corridas/{nueva}/decision", cuerpo_decision("aceptada", cat), s)
    assert e == 200, (e, j)
    assert fila(pg, pid)["gamp_origen"] == f"corrida:{nueva}"


# ================================================================== 5b. migracion de agent_runs preexistente
def test_arranque_sobre_agent_runs_vieja_agrega_las_columnas_sin_perder_filas():
    """Una agent_runs de antes del registro exacto (sin las 4 columnas): crear_tabla agrega solo lo que falta, dos
    veces seguidas no falla, y la fila vieja queda con NULL en las columnas nuevas."""
    nombre = "sv_mig_" + uuid.uuid4().hex[:10]
    admin = psycopg2.connect(URL_PRUEBA, sslmode="disable", connect_timeout=10)
    admin.autocommit = True
    admin.cursor().execute(f'CREATE DATABASE "{nombre}"')
    admin.close()
    pg = None
    try:
        pg = Pg(_url_con_base(nombre))

        class Adaptador:   # lo mismo que db_adapter: execute con ?, executescript que traga el error por sentencia
            def execute(self, sql, params=()):
                return pg.execute(sql, params)

            def executescript(self, script):
                for stmt in [s.strip() for s in script.replace("REAL", "DOUBLE PRECISION").split(";") if s.strip()]:
                    try:
                        pg.execute(stmt)
                    except Exception:
                        pass

        pg.execute("CREATE TABLE agent_runs (id TEXT PRIMARY KEY, agente TEXT NOT NULL, project_id TEXT NOT NULL, "
                   "usuario TEXT, proveedor TEXT, modelo TEXT, version_prompt TEXT, version_guia TEXT, "
                   "entrada_sha256 TEXT, entrada_chars INTEGER, tokens_entrada INTEGER, tokens_salida INTEGER, "
                   "costo_usd DOUBLE PRECISION, latencia_ms INTEGER, intentos INTEGER, resultado TEXT, "
                   "categoria_propuesta TEXT, campos_fallidos TEXT, salida_json TEXT, decision TEXT, "
                   "categoria_final TEXT, decision_usuario TEXT, decision_motivo TEXT, decision_en TEXT, "
                   "creado_en TEXT NOT NULL)")
        pg.execute("INSERT INTO agent_runs (id, agente, project_id, tokens_entrada, creado_en) "
                   "VALUES ('v1', 'clasificador_gamp', 'P1', 130, '2026-01-01T00:00:00.000000Z')")
        bitacora.crear_tabla(Adaptador())
        bitacora.crear_tabla(Adaptador())
        vieja = bitacora.obtener(Adaptador(), "v1")
        assert vieja["tokens_entrada"] == 130 and vieja["tokens_cache_escritura"] is None
        assert vieja["tokens_cache_lectura"] is None and vieja["modelo_respondio"] is None and vieja["versiones"] is None
        cid = bitacora.registrar(Adaptador(), agente="clasificador_gamp", project_id="P1", usuario="u", entrada="x",
                                 salida={"resultado": "ok", "uso": {"proveedor": "x"}})
        assert bitacora.obtener(Adaptador(), cid)["tokens_cache_escritura"] == 0
    finally:
        if pg is not None:
            pg.close()
        admin = psycopg2.connect(URL_PRUEBA, sslmode="disable", connect_timeout=10)
        admin.autocommit = True
        try:
            admin.cursor().execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
        finally:
            admin.close()
