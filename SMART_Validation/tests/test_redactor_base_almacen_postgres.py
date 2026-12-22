"""El almacen comun de los redactores contra PostgreSQL de verdad (indices por (proyecto, tipo), reserva unica, migracion desde redactor_urs_*).

Se saltea si no esta SV_PG_PRUEBA_URL (Postgres local DESCARTABLE; solo 127.0.0.1/localhost). Crea su propia base y la borra."""
import os
import sys
import threading
import uuid
from urllib.parse import urlparse

import pytest

URL = os.environ.get("SV_PG_PRUEBA_URL", "").strip()
pytestmark = pytest.mark.skipif(not URL, reason="SV_PG_PRUEBA_URL no definida (Postgres de prueba descartable)")
if URL and (urlparse(URL).hostname or "") not in ("127.0.0.1", "localhost"):
    pytest.exit("SV_PG_PRUEBA_URL no apunta a 127.0.0.1/localhost", returncode=2)
psycopg2 = pytest.importorskip("psycopg2") if URL else None

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agentes import redactor_base_almacen as ba  # noqa: E402

KW = dict(clave="k" * 64, huella_fuentes="h" * 64, modo="nuevo", base_rev=None, modelo="m", versiones={}, plan=[{"id": "T01"}],
          estimado_usd=0.1, techo_usd=1.0, usuario="adm")


class Pg:
    def __init__(self, url):
        import psycopg2.extras
        self.raw = psycopg2.connect(url, sslmode="disable", connect_timeout=10)
        self.raw.autocommit = True
        self._f = psycopg2.extras.RealDictCursor

    def execute(self, sql, params=()):
        cur = self.raw.cursor(cursor_factory=self._f)
        cur.execute(sql.replace("?", "%s"), params)
        return cur

    def executescript(self, script):
        import re
        import db_adapter
        cur = self.raw.cursor()
        for x in [y.strip() for y in db_adapter._adapt_ddl(script).split(";") if y.strip()]:
            try:
                cur.execute(x)
            except Exception:
                pass
        cur.close()

    def close(self):
        self.raw.close()


@pytest.fixture
def base(monkeypatch):
    from agentes import lector_lecturas, mapeador_almacen
    monkeypatch.setattr(lector_lecturas, "_TABLA_OK", False)      # base minima: solo el libro del redactor
    monkeypatch.setattr(mapeador_almacen, "_TABLA_OK", False)
    nombre = "sv_rba_" + uuid.uuid4().hex[:10]
    admin = psycopg2.connect(URL, sslmode="disable")
    admin.autocommit = True
    admin.cursor().execute(f"CREATE DATABASE {nombre}")
    p = urlparse(URL)
    url = p._replace(path="/" + nombre).geturl()
    c = Pg(url)
    c.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, updated_at DOUBLE PRECISION)")
    c.execute("INSERT INTO projects VALUES ('P1', 1.0)")
    c.execute("CREATE TABLE agent_runs (id TEXT PRIMARY KEY, project_id TEXT, costo_usd DOUBLE PRECISION)")
    for sentencia in ba._DDL.replace(" REAL", " DOUBLE PRECISION").split(";"):
        if sentencia.strip():
            c.execute(sentencia)
    ba._TABLA_OK = True
    yield url
    c.close()
    admin.cursor().execute(f"DROP DATABASE IF EXISTS {nombre} WITH (FORCE)")
    admin.close()


def test_indices_unicos_por_proyecto_y_tipo_y_reserva_en_curso(base):
    c = Pg(base)
    u = ba.crear(c, "P1", tipo="URS", **KW)
    h = ba.crear(c, "P1", tipo="HLRA", **{**KW, "clave": "otra"})
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.crear(c, "P1", tipo="URS", **{**KW, "clave": "tercera"})
    assert e.value.razon == "trabajo_en_curso"
    ba.reservar(c, "P1", u, clave="a", reserva_usd=0.2, tope=5.0, usuario="adm")
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.reservar(c, "P1", h, clave="b", reserva_usd=0.2, tope=5.0, usuario="adm")
    assert e.value.razon == "reserva_en_curso"
    c.close()


def test_migracion_dos_veces_y_flujo_generico(base):
    c = Pg(base)
    for sentencia in ba.DDL_LEGADO_URS.replace(" REAL", " DOUBLE PRECISION").split(";"):
        if sentencia.strip():
            c.execute(sentencia)
    c.execute("INSERT INTO redactor_urs_trabajos (id, project_id, clave, huella_fuentes, modo, modelo, versiones_json, estado, plan_json, "
              "tandas_total, tandas_hechas, estimado_usd, techo_usd, gastado_usd, cancelar, progreso_json, descartados_json, creado_por, "
              "creado_en, actualizado_en) VALUES ('a', 'P1', 'k', 'h', 'nuevo', 'm', '{}', 'listo', '[]', 1, 1, 0.1, 1.0, 0, 0, '[]', '{}', "
              "'adm', 1.0, 1.0)")
    c.execute("INSERT INTO redactor_urs_propuestas (id, trabajo_id, project_id, tanda, orden, clase, grupo, texto, origenes_json, "
              "tipo_propuesto, criticidad_propuesta, tema, nota_ref, estado, tipo_confirmado, criticidad_confirmada, decidido_en) "
              "VALUES ('b', 'a', 'P1', 'T01', 0, 'funcional', 'g', 'texto', '[]', 'M', 'ALTO', 'ninguno', '', 'aceptado', 'M', 'ALTO', 5.5)")
    c.execute("INSERT INTO redactor_urs_reservas (id, project_id, trabajo_id, clave, estado, reserva_usd, costo_usd, creado_por, creado_en) "
              "VALUES ('c', 'P1', 'a', 'x', 'fallida', 0.3, 0.3, 'adm', 1.0)")
    assert ba.migrar_desde_urs(c) == {"trabajos": 1, "items": 1, "reservas": 1}
    assert ba.migrar_desde_urs(c) == {"trabajos": 0, "items": 0, "reservas": 0}
    assert ba.legado_disponible() is True
    (it,) = ba.filas_de(c, "a")
    assert it["confirmado"] == {"tipo": "M", "criticidad": "ALTO"} and it["decidido_en"] == 5.5
    assert ba.gasto(c, "P1")["gastado_usd"] == pytest.approx(0.3)
    c.close()


def test_migracion_con_un_activo_viejo_y_otro_nuevo_del_mismo_proyecto_no_viola_los_indices(base):
    c = Pg(base)
    for sentencia in ba.DDL_LEGADO_URS.replace(" REAL", " DOUBLE PRECISION").split(";"):
        if sentencia.strip():
            c.execute(sentencia)
    c.execute("INSERT INTO redactor_urs_trabajos (id, project_id, clave, huella_fuentes, modo, modelo, versiones_json, estado, plan_json, "
              "tandas_total, tandas_hechas, estimado_usd, techo_usd, gastado_usd, cancelar, progreso_json, descartados_json, creado_por, "
              "creado_en, actualizado_en, duenio) VALUES ('a', 'P1', 'k', 'h', 'nuevo', 'm', '{}', 'en_curso', '[]', 1, 0, 0.1, 1.0, 0, 0, "
              "'[]', '{}', 'adm', 1.0, 1.0, 'x')")
    c.execute("INSERT INTO redactor_urs_reservas (id, project_id, trabajo_id, clave, estado, reserva_usd, creado_por, creado_en) "
              "VALUES ('c', 'P1', 'a', 'x', 'en_curso', 0.3, 'adm', 1.0)")
    nuevo = ba.crear(c, "P1", tipo="URS", **KW)
    ba.reservar(c, "P1", nuevo, clave="nueva", reserva_usd=0.2, tope=5.0, usuario="adm")
    assert ba.migrar_desde_urs(c) == {"trabajos": 1, "items": 0, "reservas": 1}
    viejo = c.execute("SELECT estado, error_codigo, duenio FROM redactor_trabajos WHERE id = 'a'").fetchone()
    assert viejo["estado"] == "parcial" and viejo["error_codigo"] == "reinicio" and viejo["duenio"] is None
    r = c.execute("SELECT estado, costo_usd, terminado_en FROM redactor_reservas WHERE id = 'c'").fetchone()
    assert r["estado"] == "fallida" and r["costo_usd"] == pytest.approx(0.3) and r["terminado_en"] is not None
    assert ba.migrar_desde_urs(c) == {"trabajos": 0, "items": 0, "reservas": 0}
    c.close()


def test_migracion_alcance_idempotente_postgres(base):
    c = Pg(base)
    c.execute("DROP TABLE redactor_items")
    c.execute("DROP TABLE redactor_reservas")
    c.execute("DROP TABLE redactor_trabajos")
    for sentencia in ba._DDL.replace(" REAL", " DOUBLE PRECISION").replace(",\n    alcance_json   TEXT NOT NULL DEFAULT '{}'", "").split(";"):
        if sentencia.strip():
            c.execute(sentencia)
    c.execute("INSERT INTO redactor_trabajos (id, project_id, clave, huella_fuentes, modo, modelo, versiones_json, estado, plan_json, "
              "tandas_total, tandas_hechas, estimado_usd, techo_usd, gastado_usd, cancelar, progreso_json, descartados_json, creado_por, "
              "creado_en, actualizado_en) VALUES ('a', 'P1', 'k', 'h', 'nuevo', 'm', '{}', 'listo', '[]', 1, 1, 0.1, 1.0, 0, 0, '[]', '{}', "
              "'adm', 1.0, 1.0)")
    assert ba._tiene_alcance(c) is False
    ba.crear_tablas(c)
    ba.crear_tablas(c)
    assert ba._tiene_alcance(c) is True
    assert c.execute("SELECT alcance_json FROM redactor_trabajos WHERE id = 'a'").fetchone()["alcance_json"] == "{}"
    t = ba.crear(c, "P1", tipo="URS", **{**KW, "clave": "nueva"}, alcance={"procesos": ["PR1", "PR2"]})
    assert ba.obtener(c, "P1", t)["alcance"] == {"procesos": ["PR1", "PR2"]}
    c.close()


def test_registro_de_fuentes_usadas_idempotente_y_append_only_postgres(base, monkeypatch):
    from agentes import redactor_fuentes_usadas as rfu
    monkeypatch.setattr(rfu, "_TABLA_OK", False)
    c = Pg(base)
    rfu.crear_tabla(c)
    rfu.crear_tabla(c)
    assert rfu.tabla_disponible() is True
    paquete = {"calificado": True, "procesos": [{"codigo": "PR1", "nombre": "Uno", "rev": 3, "funciones": ["d1:a"]},
                                                {"codigo": "PR2", "nombre": "Dos", "rev": 4, "funciones": []}]}
    assert rfu.registrar(c, "P1", "URS", 2, paquete) == 2
    assert rfu.registrar(c, "P1", "URS", 2, paquete) == 0
    assert [(f["proceso"], f["proceso_rev"]) for f in rfu.leer(c, "P1", "URS", 2)] == [("PR1", 3), ("PR2", 4)]
    assert rfu.leer(c, "P1", "URS", 1) is None
    c.close()


# ── Segunda lectura (veredictos en confirmado_json, decision una sola vez) ───────────────────────────────────────────────────

def _perfil_verif():
    import dataclasses
    from agentes.redactor_base_perfil import CampoConfirmar, Perfil, Verificacion
    base_ = Perfil(tipo="HLRA", agente="redactor_urs", documento="HLRA", decisiones=("aceptar", "editar", "descartar", "pendiente"),
                   campos_item=(CampoConfirmar("S", "S", "entero", minimo=1, maximo=5, clases=("funcion",)),))
    return dataclasses.replace(base_, verificacion=Verificacion(
        agente="HLRA", clases=("funcion", "brecha"), items=lambda filas, paquete: [],
        dependientes=lambda fila, filas: [f["id"] for f in filas if f["clase"] == "estrategia" and fila["texto"] in f["texto"]]))


def _veredicto(v, m="ninguno", f=(), c=None):
    return {"v": v, "m": m, "f": [list(x) for x in f], "c": c, "th": "0123456789abcdef", "vv": "x"}


def _sembrar_verif(c):
    tid = ba.crear(c, "P1", tipo="HLRA", **KW)
    assert ba.tomar_siguiente(c, "d")["id"] == tid
    it = lambda t, k: {"clase": k, "grupo": "G", "texto": t, "origenes": [{"tipo": "manual", "ref": "aaaaaaaa:0123456789abcdef"}], "campos": {}}  # noqa: E731
    assert ba.agregar_items(c, tid, "P1", "T01", [it("Control de acceso al sistema", "funcion"), it("Respaldo sin evidencia", "brecha"),
                                                  it("Verificar la función: Control de acceso al sistema.", "estrategia")], "d")
    return tid, {f["clase"]: f["id"] for f in ba.filas_de(c, tid)}


def test_veredictos_descartan_arrastran_y_se_recuperan_postgres(base):
    c, perfil = Pg(base), _perfil_verif()
    tid, por = _sembrar_verif(c)
    assert ba.guardar_veredictos(c, perfil, tid, "P1", {por["funcion"]: _veredicto("no_sostenido", "valor_distinto"),
                                                        por["brecha"]: _veredicto("parcial", "valor_distinto", [(0, 4)])}, "d") is True
    assert ba.finalizar(c, tid, estado="listo", error_codigo=None, gastado_usd=0.1, duenio="d")
    filas = {f["id"]: f for f in ba.filas_de(c, tid)}
    assert filas[por["funcion"]]["estado"] == "descartado" and filas[por["estrategia"]]["estado"] == "descartado"
    assert filas[por["brecha"]]["confirmado"]["_verif"]["f"] == [[0, 4]]
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.decidir(c, perfil, "P1", tid, [por["brecha"]], {"decision": "aceptar"}, "ana")
    assert e.value.razon == "verif_pendiente"
    ba.recuperar(c, "P1", tid, por["funcion"], "ana")
    filas = {f["id"]: f for f in ba.filas_de(c, tid)}
    assert filas[por["funcion"]]["estado"] == "propuesto" and filas[por["estrategia"]]["estado"] == "propuesto"
    c.close()


def test_decision_de_verificacion_una_sola_vez_en_carrera_postgres(base):
    c, perfil = Pg(base), _perfil_verif()
    tid, por = _sembrar_verif(c)
    ba.guardar_veredictos(c, perfil, tid, "P1", {por["funcion"]: _veredicto("parcial", "valor_distinto", [(0, 4)])}, "d")
    assert ba.finalizar(c, tid, estado="listo", error_codigo=None, gastado_usd=0.1, duenio="d")
    barrera, salidas = threading.Barrier(2), []

    def correr(usuario, salida):
        con = Pg(base)
        try:
            barrera.wait(10)
            try:
                salidas.append(ba.decidir_verificacion(con, perfil, "P1", tid, por["funcion"], salida, usuario))
            except ba.ErrorRedactor as exc:
                salidas.append(exc.razon)
        finally:
            con.close()
    hilos = [threading.Thread(target=correr, args=a) for a in (("ana", "guardar_igual"), ("bea", "quitar"))]
    [h.start() for h in hilos]
    [h.join(30) for h in hilos]
    assert len(salidas) == 2 and sum(isinstance(s, dict) for s in salidas) == 1 and "ya_decidido" in salidas
    c.close()


def test_una_pasada_que_solo_verifica_vuelve_a_listo_en_postgres(base):
    """Reinicio, colgado y cancelar en cola de una pasada sin tandas por redactar: `listo` (la misma sentencia que SQLite); una redaccion a medias, parcial."""
    c = Pg(base)
    solo = ba.crear(c, "P1", tipo="HLRA", **{**KW, "versiones": {"verificador": {"instrucciones": "x"}}})
    c.execute("UPDATE redactor_trabajos SET estado = 'listo', tandas_hechas = 1 WHERE id = %s".replace("%s", "?"), (solo,))
    assert ba.reencolar(c, "P1", solo, "adm", 2.0, desde=("listo",))
    assert ba.pedir_cancelacion(c, "P1", solo) == "detenido" and ba.obtener(c, "P1", solo)["estado"] == "listo"
    assert ba.reencolar(c, "P1", solo, "adm", 2.0, desde=("listo",))
    assert ba.recuperar_al_arrancar(c) == [(solo, "P1")]
    t = ba.obtener(c, "P1", solo)
    assert t["estado"] == "listo" and t["error_codigo"] is None
    assert ba.reencolar(c, "P1", solo, "adm", 2.0, desde=("listo",))
    assert ba.tomar_siguiente(c, "d")["id"] == solo
    assert ba.vencer_colgados(c, 10 ** 10) == [(solo, "P1")] and ba.obtener(c, "P1", solo)["estado"] == "listo"
    otro = ba.crear(c, "P1", tipo="URS", **{**KW, "clave": "otra"})           # sin segunda lectura: sigue como siempre
    assert ba.tomar_siguiente(c, "d")["id"] == otro
    assert ba.recuperar_al_arrancar(c) == [(otro, "P1")] and ba.obtener(c, "P1", otro)["estado"] == "parcial"
    c.close()
