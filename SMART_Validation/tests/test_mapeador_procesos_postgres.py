"""Procesos de Mapi contra PostgreSQL de verdad (READ COMMITTED): migracion con datos, altas simultaneas, guardados de procesos
distintos y archivar/reservar en las dos ordenes. Se saltea sin SV_PG_PRUEBA_URL (Postgres local DESCARTABLE, solo 127.0.0.1).
Crea su propia base y la borra. Sin proveedor, sin red, datos inventados."""
import os
import re
import sys
import threading
import time
import uuid
from urllib.parse import urlparse

import pytest

URL = os.environ.get("SV_PG_PRUEBA_URL", "").strip()
pytestmark = pytest.mark.skipif(not URL, reason="SV_PG_PRUEBA_URL no definida (Postgres de prueba descartable)")
if URL and (urlparse(URL).hostname or "") not in ("127.0.0.1", "localhost"):
    pytest.exit("SV_PG_PRUEBA_URL no apunta a 127.0.0.1/localhost", returncode=2)
psycopg2 = pytest.importorskip("psycopg2") if URL else None

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import db_adapter  # noqa: E402  (solo sus traductores de SQL: no abre conexiones)
from agentes import bitacora, lector_documentos, lector_lecturas, mapeador_almacen as alm, mapeador_asignaciones as asig, mapeador_modelo as mm, mapeador_procesos as mp  # noqa: E402
from agentes.lector_lecturas import ErrorLectura  # noqa: E402
from test_mapeador_procesos import DDL_VIEJO  # noqa: E402

MAPA = mm.mapa_vacio()


class Pg:
    """Conexion con la misma interfaz que el adaptador de Postgres del servidor (? -> %s, DDL con DOUBLE PRECISION, filas dict)."""

    def __init__(self, url):
        import psycopg2.extras
        self.raw = psycopg2.connect(url, sslmode="disable", connect_timeout=10)
        self.raw.autocommit = True
        self._f = psycopg2.extras.RealDictCursor

    def execute(self, sql, params=()):
        sql = re.sub(r"\bBEGIN\s+IMMEDIATE\b", "BEGIN", sql, flags=re.IGNORECASE)
        cur = self.raw.cursor(cursor_factory=self._f)
        cur.execute(sql.replace("?", "%s"), params or ())
        return cur

    def executescript(self, script):
        cur = self.raw.cursor()
        for s in [x.strip() for x in db_adapter._adapt_ddl(script).split(";") if x.strip()]:
            try:
                cur.execute(s)
            except Exception:       # igual que el adaptador del servidor: las sentencias que fallan se saltean
                pass
        cur.close()

    def estado(self):
        return self.raw.get_transaction_status()

    def close(self):
        self.raw.close()


@pytest.fixture
def url():
    nombre = "sv_mpp_" + uuid.uuid4().hex[:10]
    admin = psycopg2.connect(URL, sslmode="disable")
    admin.autocommit = True
    admin.cursor().execute(f"CREATE DATABASE {nombre}")
    u = urlparse(URL)._replace(path="/" + nombre).geturl()
    c = Pg(u)
    c.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, updated_at DOUBLE PRECISION)")
    for p in ("p1", "p2"):
        c.execute("INSERT INTO projects VALUES (?, 1.0)", (p,))
    bitacora.crear_tabla(c)
    lector_documentos.crear_tabla(c)
    lector_lecturas.crear_tabla(c)
    c.close()
    yield u
    admin.cursor().execute(f"DROP DATABASE IF EXISTS {nombre} WITH (FORCE)")
    admin.close()


def ap(c, version, *ops, pid="p1", max_activos=60):
    """aplicar dentro de una transaccion de proyecto (como la ruta): BEGIN + candado de la fila + aplicar + COMMIT."""
    c.execute("BEGIN")
    try:
        c.execute("UPDATE projects SET updated_at = updated_at WHERE id = ?", (pid,))
        r = mp.aplicar(c, pid, version, list(ops), usuario="ana", max_activos=max_activos)
        c.execute("COMMIT")
        return r
    except BaseException:
        c.execute("ROLLBACK")
        raise


def test_pg_migracion_con_datos_y_turno_en_curso(url):
    c = Pg(url)
    c.executescript(DDL_VIEJO)
    for rev in (1, 2):
        c.execute("INSERT INTO mapeador_revisiones VALUES (?, 'p1', ?, ?, 'turno', ?, 'ana', ?)",
                  (uuid.uuid4().hex, rev, '{"formato": 1}', rev, 100.0 + rev))
    c.execute("INSERT INTO mapeador_turnos VALUES ('t1', 'p1', ?, 'en_curso', 0.1, NULL, NULL, 'ana', ?, NULL)", (uuid.uuid4().hex, time.time()))
    alm.crear_tabla(c)
    mp.crear_tabla(c)
    mp.crear_tabla(c)
    assert alm.tabla_disponible()
    lista = mp.leer_lista(c, "p1")
    assert lista["version"] == 1 and lista["sig_codigo"] == 2
    [pr1] = lista["procesos"]
    assert (pr1["codigo"], pr1["estado"], pr1["origen"], pr1["nombre"], pr1["nombre_provisorio"], pr1["virtual"], pr1["area"]) == \
        ("PR1", "activo", "migrado", "Proceso 1", True, False, None)
    assert mp.leer_lista(c, "p2") == {"version": 0, "sig_codigo": 1, "procesos": []}
    assert [f["proceso"] for f in c.execute("SELECT proceso FROM mapeador_revisiones ORDER BY rev").fetchall()] == ["PR1", "PR1"]
    assert c.execute("SELECT proceso FROM mapeador_turnos").fetchone()["proceso"] == "PR1"
    assert alm.en_curso(c, "p1")
    with pytest.raises(ErrorLectura) as e:
        alm.reservar(c, "p1", clave=uuid.uuid4().hex, reserva_usd=0.1, tope=5.0, usuario="beto")
    assert e.value.razon == "turno_en_curso"
    d = c.execute("SELECT column_default FROM information_schema.columns WHERE table_name = 'mapeador_revisiones' AND column_name = 'proceso'").fetchone()
    assert "PR1" in d["column_default"]
    # la instancia vieja sigue escribiendo con 8 columnas: queda en PR1
    c.execute("INSERT INTO mapeador_revisiones (id, project_id, rev, mapa_json, tipo, turno, autor, creado_en) "
              "VALUES (?, 'p1', 3, '{}', 'edicion', 2, 'viejo', 200.0)", (uuid.uuid4().hex,))
    assert c.execute("SELECT proceso FROM mapeador_revisiones WHERE rev = 3").fetchone()["proceso"] == "PR1"
    c.close()


def test_pg_dos_altas_simultaneas_un_solo_PR2(url):
    c = Pg(url)
    alm.crear_tabla(c)
    ap(c, 0, {"op": "agregar", "nombre": "Primero"})
    n = 8
    barrera = threading.Barrier(n)
    resultados = [None] * n

    def hilo(i):
        h = Pg(url)
        try:
            barrera.wait(timeout=10)
            h.execute("BEGIN")
            try:
                resultados[i] = mp.aplicar(h, "p1", 1, [{"op": "agregar", "nombre": f"Nuevo {i}"}], usuario="ana", max_activos=60)["aplicadas"][0]["codigo"]
                h.execute("COMMIT")
            except mp.ErrorProcesos as e:
                h.execute("ROLLBACK")
                resultados[i] = e.razon
        finally:
            h.close()

    hilos = [threading.Thread(target=hilo, args=(i,)) for i in range(n)]
    for t in hilos:
        t.start()
    for t in hilos:
        t.join(30)
    assert sorted(resultados) == ["PR2"] + ["conflicto_lista"] * (n - 1), resultados
    assert [p["codigo"] for p in mp.leer_lista(c, "p1")["procesos"]] == ["PR1", "PR2"]
    lista = mp.leer_lista(c, "p1")
    assert lista["version"] == 2 and lista["sig_codigo"] == 3
    c.close()


def _guardar_en(url, proceso, rondas, dentro_de_transaccion, resultado, i):
    h = Pg(url)
    try:
        for _ in range(rondas):
            while True:
                rev = alm.rev_actual(h, "p1", proceso=proceso)
                if dentro_de_transaccion:
                    h.execute("BEGIN")
                nueva = alm.guardar(h, "p1", rev, MAPA, tipo="edicion", turno=0, autor=f"h{i}", proceso=proceso)
                if dentro_de_transaccion:
                    h.execute("COMMIT")
                assert h.estado() != psycopg2.extensions.TRANSACTION_STATUS_INERROR     # ninguna conexion queda abortada
                if nueva is not None:
                    resultado.append(nueva)
                    break
    except BaseException as e:      # noqa: BLE001  (se reporta en el hilo principal)
        resultado.append(e)
    finally:
        h.close()


@pytest.mark.parametrize("en_transaccion", [False, True])
def test_pg_dos_guardados_de_procesos_distintos(url, en_transaccion):
    c = Pg(url)
    alm.crear_tabla(c)
    ap(c, 0, {"op": "agregar", "nombre": "Uno"}, {"op": "agregar", "nombre": "Dos"})
    salidas = ([], [])
    hilos = [threading.Thread(target=_guardar_en, args=(url, pr, 20, en_transaccion, salidas[i], i)) for i, pr in enumerate(("PR1", "PR2"))]
    for t in hilos:
        t.start()
    for t in hilos:
        t.join(60)
    for s in salidas:
        assert len(s) == 20 and all(isinstance(x, int) for x in s), s
    todas = [f["rev"] for f in c.execute("SELECT rev FROM mapeador_revisiones WHERE project_id = 'p1' ORDER BY rev").fetchall()]
    assert len(todas) == 40 and len(set(todas)) == 40 and todas == sorted(set(salidas[0] + salidas[1]))     # ninguna se pierde
    assert alm.rev_actual(c, "p1", proceso="PR1") == max(salidas[0]) and alm.rev_actual(c, "p1", proceso="PR2") == max(salidas[1])
    assert c.estado() == psycopg2.extensions.TRANSACTION_STATUS_IDLE
    c.close()


def _con_candado(url, pid, tiene, soltar, trabajo, salida):
    """Transaccion de proyecto como _lector_transaccion_proyecto: BEGIN + UPDATE projects (serializa) + trabajo + COMMIT."""
    h = Pg(url)
    try:
        h.execute("BEGIN")
        try:
            h.execute("UPDATE projects SET updated_at = updated_at WHERE id = ?", (pid,))
            if tiene is not None:
                tiene.set()
                soltar.wait(10)
            salida.append(trabajo(h))
            h.execute("COMMIT")
        except Exception as e:      # noqa: BLE001
            h.execute("ROLLBACK")
            salida.append(e)
    finally:
        h.close()


def _reservar(h):
    mp.exigir_activo(h, "p1", "PR1")
    return alm.reservar(h, "p1", clave=uuid.uuid4().hex, reserva_usd=0.1, tope=5.0, usuario="ana", proceso="PR1")


def _archivar(h):
    return mp.aplicar(h, "p1", 1, [{"op": "archivar", "codigo": "PR1"}], usuario="ana", max_activos=60)


def _carrera(url, primero, segundo):
    tiene, soltar = threading.Event(), threading.Event()
    s1, s2 = [], []
    t1 = threading.Thread(target=_con_candado, args=(url, "p1", tiene, soltar, primero, s1))
    t1.start()
    assert tiene.wait(10)
    t2 = threading.Thread(target=_con_candado, args=(url, "p1", None, None, segundo, s2))
    t2.start()
    time.sleep(0.4)             # el segundo queda esperando el candado de la fila del proyecto
    assert t2.is_alive()
    soltar.set()
    t1.join(15)
    t2.join(15)
    return s1[0], s2[0]


def test_pg_archivar_y_reservar_en_las_dos_ordenes(url):
    c = Pg(url)
    alm.crear_tabla(c)
    ap(c, 0, {"op": "agregar", "nombre": "Uno"}, {"op": "agregar", "nombre": "Dos"})
    # (a) reservar primero: archivar da turno_en_curso y el proceso sigue activo
    r1, r2 = _carrera(url, _reservar, _archivar)
    assert isinstance(r1, str) and isinstance(r2, mp.ErrorProcesos) and r2.razon == "turno_en_curso"
    assert mp.leer_lista(c, "p1")["procesos"][0]["estado"] == "activo"
    c.execute("UPDATE mapeador_turnos SET estado = 'lista', costo_usd = 0, terminado_en = 1.0")
    # (b) archivar primero: reservar da proceso_archivado y no deja turno
    antes = c.execute("SELECT COUNT(*) AS n FROM mapeador_turnos").fetchone()["n"]
    r1, r2 = _carrera(url, _archivar, _reservar)
    assert r1["version"] == 2 and isinstance(r2, mp.ErrorProcesos) and r2.razon == "proceso_archivado"
    assert c.execute("SELECT COUNT(*) AS n FROM mapeador_turnos").fetchone()["n"] == antes
    assert alm.guardar(c, "p1", 0, MAPA, tipo="inicio", turno=0, autor="ana", proceso="PR1") is None      # y guardar sobre el archivado, tampoco
    assert alm.guardar(c, "p1", 0, MAPA, tipo="inicio", turno=0, autor="ana", proceso="PR2") == 1
    c.close()


# ── E2: pertenencia funcion-proceso ─────────────────────────────────────────────────────────────────────────
def _en_hilos(n, fn):
    barrera = threading.Barrier(n)
    salida = [None] * n

    def hilo(i):
        h = Pg(fn.url)
        try:
            barrera.wait(timeout=10)
            salida[i] = fn(h, i)
        except BaseException as e:      # noqa: BLE001  (se reporta en el hilo principal)
            salida[i] = e
        finally:
            h.close()

    hilos = [threading.Thread(target=hilo, args=(i,)) for i in range(n)]
    for t in hilos:
        t.start()
    for t in hilos:
        t.join(30)
    return salida


def test_pg_semilla_de_PR1_idempotente_con_dos_arranques_a_la_vez(url):
    c = Pg(url)
    alm.crear_tabla(c)
    mapa = mm.mapa_vacio()
    paso = mm.paso_nuevo("P1", "Paso", mm.origen("persona", confirmado=True))
    paso["funciones"] = [{"id": "F-1", "o": mm.origen("persona", confirmado=True)}, {"id": "F-2", "o": mm.origen("persona", confirmado=True)}]
    mapa["pasos"].append(paso)
    mapa["sig_id"] = 2
    c.execute("INSERT INTO mapeador_revisiones (id, project_id, rev, mapa_json, tipo, turno, autor, creado_en, proceso) "
              "VALUES (?, 'p1', 1, ?, 'edicion', 0, 'ana', 5.0, 'PR1')", (uuid.uuid4().hex, __import__("json").dumps(mapa)))
    mp.asegurar_primero(c, "p1", "ana")
    antes = c.execute("SELECT COUNT(*) AS n FROM mapeador_revisiones").fetchone()["n"]

    def arrancar(h, i):
        asig.crear_tabla(h)
        return "ok"
    arrancar.url = url
    assert _en_hilos(2, arrancar) == ["ok", "ok"]
    asig.crear_tabla(c)
    filas = asig.listar(c, "p1")
    assert [(f["proceso"], f["funcion_id"], f["origen"], f["confirmado_por"]) for f in filas] == [("PR1", "F-1", "migrado", None), ("PR1", "F-2", "migrado", None)]
    assert c.execute("SELECT COUNT(*) AS n FROM mapeador_revisiones").fetchone()["n"] == antes
    c.close()


def test_pg_dos_asignaciones_de_la_misma_funcion_una_fila(url):
    c = Pg(url)
    alm.crear_tabla(c)
    asig.crear_tabla(c)
    ap(c, 0, {"op": "agregar", "nombre": "Uno"})

    def asignar(h, i):
        return asig.asignar(h, "p1", "PR1", "F-1", origen="persona", usuario=f"u{i}")
    asignar.url = url
    r = _en_hilos(8, asignar)
    assert sorted(map(str, r)) == ["False"] * 7 + ["True"], r
    assert len(asig.listar(c, "p1")) == 1 and c.execute("SELECT COUNT(*) AS n FROM mapeador_proceso_funciones").fetchone()["n"] == 1
    # y revivir una quitada tambien lo gana una sola
    asig.quitar(c, "p1", "PR1", "F-1")
    r = _en_hilos(8, asignar)
    assert sorted(map(str, r)) == ["False"] * 7 + ["True"], r
    assert asig.activas_de(c, "p1", "PR1") == ["F-1"]
    c.close()


def test_pg_asignar_y_archivar_a_la_vez(url):
    FUN = [{"id": "F-1", "nombre": "x", "pagina": 1}]
    c = Pg(url)
    alm.crear_tabla(c)
    asig.crear_tabla(c)
    ap(c, 0, {"op": "agregar", "nombre": "Uno"}, {"op": "agregar", "nombre": "Dos"})

    # (a) las dos por la lista, con la misma version: una sola gana y el resultado es coherente
    def por_lista(h, i):
        h.execute("BEGIN")
        try:
            h.execute("UPDATE projects SET updated_at = updated_at WHERE id = 'p1'")
            op = {"op": "archivar", "codigo": "PR1"} if i == 0 else {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-1"}
            r = mp.aplicar(h, "p1", 1, [op], usuario="ana", max_activos=60, funciones=FUN)
            h.execute("COMMIT")
            return r["aplicadas"][0]["op"]
        except mp.ErrorProcesos as e:
            h.execute("ROLLBACK")
            return e.razon
    por_lista.url = url
    r = _en_hilos(2, por_lista)
    assert sorted(r) == ["archivar", "conflicto_lista"] or sorted(r) == ["asignar_funcion", "conflicto_lista"], r
    estado = mp.leer_lista(c, "p1")["procesos"][0]["estado"]
    assert (estado == "archivado") == ("archivar" in r) and len(asig.listar(c, "p1")) == (0 if estado == "archivado" else 1)
    c.close()


def test_pg_asignar_directo_contra_archivar_nunca_deja_cobertura_falsa(url):
    """El sincronizado tras guardar asigna fuera de la transaccion de la lista: si el proceso se archiva a la vez, la fila (si
    quedo) no cuenta (los avisos solo miran procesos activos) y la funcion figura como sin proceso."""
    FUN = ["F-1"]
    c = Pg(url)
    alm.crear_tabla(c)
    asig.crear_tabla(c)
    ap(c, 0, {"op": "agregar", "nombre": "Uno"}, {"op": "agregar", "nombre": "Dos"})

    def hilo(h, i):
        if i == 0:
            return ap_con(h, "archivar")
        return asig.asignar(h, "p1", "PR1", "F-1", origen="paso")
    hilo.url = url

    def ap_con(h, op):
        h.execute("BEGIN")
        try:
            h.execute("UPDATE projects SET updated_at = updated_at WHERE id = 'p1'")
            mp.aplicar(h, "p1", 1, [{"op": op, "codigo": "PR1"}], usuario="ana", max_activos=60)
            h.execute("COMMIT")
            return "archivado"
        except mp.ErrorProcesos as e:
            h.execute("ROLLBACK")
            return e.razon
    r = _en_hilos(2, hilo)
    assert not any(isinstance(x, BaseException) for x in r), r
    activos = [p["codigo"] for p in mp.leer_lista(c, "p1")["procesos"] if p["estado"] == "activo"]
    avisos = asig.avisos(asig.listar(c, "p1"), FUN, activos)
    if "PR1" not in activos:
        assert {"codigo": "funcion_sin_proceso", "ids": ["F-1"]} in avisos          # nunca «cubierta» por un proceso archivado
    else:
        assert not any(a["codigo"] == "funcion_sin_proceso" for a in avisos) or asig.listar(c, "p1") == []
    c.close()


def test_pg_borrar_el_proyecto_deja_cero_filas_de_asignaciones(url):
    c = Pg(url)
    alm.crear_tabla(c)
    asig.crear_tabla(c)
    ap(c, 0, {"op": "agregar", "nombre": "Uno"})
    asig.asignar(c, "p1", "PR1", "F-1", origen="persona")
    # lo que hace el borrado del servidor: DELETE explicito de la tabla (con el conteo) y, por si acaso, la cascada del proyecto
    n = c.execute("DELETE FROM mapeador_proceso_funciones WHERE project_id = ?", ("p1",)).rowcount
    assert n == 1 and c.execute("SELECT COUNT(*) AS n FROM mapeador_proceso_funciones").fetchone()["n"] == 0
    asig.asignar(c, "p1", "PR1", "F-2", origen="persona")
    c.execute("DELETE FROM mapeador_procesos WHERE project_id = ?", ("p1",))
    c.execute("DELETE FROM mapeador_procesos_lista WHERE project_id = ?", ("p1",))
    c.execute("DELETE FROM mapeador_revisiones WHERE project_id = ?", ("p1",))
    c.execute("DELETE FROM projects WHERE id = ?", ("p1",))
    assert c.execute("SELECT COUNT(*) AS n FROM mapeador_proceso_funciones").fetchone()["n"] == 0        # la cascada la barrio
    c.close()
