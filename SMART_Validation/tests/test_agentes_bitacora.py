"""Bitácora de corridas de agentes (tabla agent_runs) contra SQLite en una carpeta temporal."""
import hashlib
import json
import os
import re
import sqlite3
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agentes import bitacora  # noqa: E402

ENTRADA = "Descripción ficticia de un sistema de prueba con texto reservado ZETA-123."


def _abrir(ruta):
    # igual que db_adapter en SQLite: autocommit y filas con nombre
    db = sqlite3.connect(ruta, check_same_thread=False, timeout=30.0, isolation_level=None)
    db.row_factory = sqlite3.Row
    return db


@pytest.fixture(autouse=True)
def _ausentes_limpio():
    bitacora._AUSENTES = set()
    yield
    bitacora._AUSENTES = set()


@pytest.fixture()
def db(tmp_path):
    conexion = _abrir(str(tmp_path / "t.db"))
    bitacora.crear_tabla(conexion)
    yield conexion
    conexion.close()


def _salida(resultado="propuesta", categoria="4", **extra):
    s = {"estado": "BORRADOR_PENDIENTE_QA", "resultado": resultado, "categoria_propuesta": categoria,
         "respuestas": [{"pregunta_id": "Q1", "opcion": "software", "fundamento": "f", "cita": "c"}],
         "recorrido": ["Q1 = software"], "faltantes": [], "apoyo": {"a_favor": 5, "en_contra": 0, "sin_dato": 1},
         "error": None,
         "uso": {"modelo": "claude-sonnet-5-5", "proveedor": "simulado", "version_prompt": "abc123abc123",
                 "version_guia": "gamp-guia-0.1", "tokens_entrada": 1000, "tokens_salida": 300,
                 "costo_usd": 0.005, "latencia_ms": 42, "intentos": 1}}
    s.update(extra)
    return s


def test_crear_tabla_es_idempotente(db):
    bitacora.crear_tabla(db)
    bitacora.crear_tabla(db)
    cols = [r["name"] for r in db.execute("PRAGMA table_info(agent_runs)")]
    for c in ("id", "agente", "project_id", "usuario", "proveedor", "modelo", "version_prompt", "version_guia",
              "entrada_sha256", "entrada_chars", "tokens_entrada", "tokens_salida", "costo_usd", "latencia_ms",
              "intentos", "resultado", "categoria_propuesta", "campos_fallidos", "salida_json", "decision",
              "categoria_final", "decision_usuario", "decision_motivo", "decision_en", "creado_en"):
        assert c in cols


def test_registrar_y_obtener(db):
    cid = bitacora.registrar(db, agente="clasificador_gamp", project_id="P1", usuario="ana", entrada=ENTRADA,
                             salida=_salida())
    assert re.fullmatch(r"[0-9a-f]{32}", cid)
    fila = bitacora.obtener(db, cid)
    assert fila["agente"] == "clasificador_gamp" and fila["project_id"] == "P1" and fila["usuario"] == "ana"
    assert fila["entrada_sha256"] == hashlib.sha256(ENTRADA.encode("utf-8")).hexdigest()
    assert fila["entrada_chars"] == len(ENTRADA)
    assert (fila["tokens_entrada"], fila["tokens_salida"], fila["latencia_ms"], fila["intentos"]) == (1000, 300, 42, 1)
    assert fila["costo_usd"] == pytest.approx(0.005)
    assert fila["proveedor"] == "simulado" and fila["modelo"] == "claude-sonnet-5-5"
    assert fila["version_prompt"] == "abc123abc123" and fila["version_guia"] == "gamp-guia-0.1"
    assert fila["resultado"] == "propuesta" and fila["categoria_propuesta"] == "4"
    assert fila["salida_json"]["respuestas"][0]["pregunta_id"] == "Q1"
    assert fila["campos_fallidos"] == []
    assert fila["decision"] is None and fila["creado_en"].endswith("Z")


def test_nunca_se_guarda_el_texto_de_la_entrada(db):
    bitacora.registrar(db, agente="a", project_id="P1", usuario="u", entrada=ENTRADA, salida=_salida())
    volcado = "".join(str(v) for fila in db.execute("SELECT * FROM agent_runs") for v in tuple(fila))
    assert "ZETA-123" not in volcado


def test_corrida_con_error_de_contrato_guarda_campos_y_deja_salida_vacia(db):
    s = _salida(resultado="error_contrato", categoria=None,
                error={"codigo": "contrato", "mensaje": "m", "campos_fallidos": ["respuestas[Q1].cita"]},
                respuestas=[])
    cid = bitacora.registrar(db, agente="a", project_id="P1", usuario="u", entrada=ENTRADA, salida=s)
    fila = bitacora.obtener(db, cid)
    assert fila["campos_fallidos"] == ["respuestas[Q1].cita"]
    assert fila["salida_json"] is None
    assert fila["categoria_propuesta"] is None


def test_corrida_de_error_de_proveedor_sin_salida(db):
    s = _salida(resultado="error_proveedor", categoria=None,
                error={"codigo": "limite", "mensaje": "m", "campos_fallidos": []})
    cid = bitacora.registrar(db, agente="a", project_id="P1", usuario="u", entrada=ENTRADA, salida=s)
    assert bitacora.obtener(db, cid)["salida_json"] is None


def test_entrada_rechazada_por_validacion_tambien_se_registra(db):
    s = bitacora.salida_entrada_invalida("descripcion_sistema", "La descripción del sistema es muy corta.")
    cid = bitacora.registrar(db, agente="a", project_id="P1", usuario="u", entrada="corta", salida=s)
    fila = bitacora.obtener(db, cid)
    assert fila["resultado"] == "error_entrada"
    assert fila["entrada_chars"] == 5
    assert fila["tokens_entrada"] == 0 and fila["costo_usd"] == 0
    assert fila["campos_fallidos"] == ["descripcion_sistema"]
    assert fila["salida_json"] is None


def test_entrada_que_no_es_texto_se_registra_sin_romper(db):
    s = bitacora.salida_entrada_invalida("descripcion_sistema", "x")
    cid = bitacora.registrar(db, agente="a", project_id="P1", usuario="u", entrada=None, salida=s)
    assert bitacora.obtener(db, cid)["entrada_chars"] == 0


def test_listar_filtra_por_proyecto_ordena_y_no_trae_salida(db):
    ids = [bitacora.registrar(db, agente="a", project_id="P1", usuario="u", entrada=ENTRADA, salida=_salida())
           for _ in range(3)]
    bitacora.registrar(db, agente="a", project_id="P2", usuario="u", entrada=ENTRADA, salida=_salida())
    filas = bitacora.listar(db, "P1")
    assert [f["id"] for f in filas] == ids[::-1]
    assert all("salida_json" not in f for f in filas)
    assert len(bitacora.listar(db, "P1", limite=2)) == 2
    assert bitacora.listar(db, "P9") == []


def test_listar_desempata_por_id_igual_que_la_corrida_vigente(db):
    """Con el mismo instante de creacion, la lista y «la corrida mas reciente» del servidor eligen la misma."""
    ids = [bitacora.registrar(db, agente="a", project_id="P1", usuario="u", entrada=ENTRADA, salida=_salida())
           for _ in range(8)]
    db.execute("UPDATE agent_runs SET creado_en = 1000.0 WHERE project_id = 'P1'")
    filas = [f["id"] for f in bitacora.listar(db, "P1")]
    assert filas == sorted(ids, reverse=True)
    assert filas[0] == bitacora.ultima_corrida_id(db, "P1", "a")


def test_obtener_inexistente(db):
    assert bitacora.obtener(db, "no-existe") is None


def test_decidir_una_sola_vez(db):
    cid = bitacora.registrar(db, agente="a", project_id="P1", usuario="u", entrada=ENTRADA, salida=_salida())
    assert bitacora.decidir(db, cid, decision="aceptada", categoria_final="4", usuario="qa1", motivo=None) is True
    assert bitacora.decidir(db, cid, decision="rechazada", categoria_final=None, usuario="qa2", motivo="x") is False
    fila = bitacora.obtener(db, cid)
    assert (fila["decision"], fila["categoria_final"], fila["decision_usuario"]) == ("aceptada", "4", "qa1")
    assert fila["decision_en"].endswith("Z")


def test_decidir_corrida_inexistente_es_false(db):
    assert bitacora.decidir(db, "nada", decision="aceptada", categoria_final="4", usuario="u", motivo=None) is False


def test_decidir_rechaza_valores_fuera_de_lista(db):
    cid = bitacora.registrar(db, agente="a", project_id="P1", usuario="u", entrada=ENTRADA, salida=_salida())
    with pytest.raises(ValueError):
        bitacora.decidir(db, cid, decision="quizás", categoria_final="4", usuario="u", motivo=None)
    assert bitacora.obtener(db, cid)["decision"] is None


def test_decision_concurrente_gana_una_sola(tmp_path):
    ruta = str(tmp_path / "c.db")
    base = _abrir(ruta)
    bitacora.crear_tabla(base)
    cid = bitacora.registrar(base, agente="a", project_id="P1", usuario="u", entrada=ENTRADA, salida=_salida())
    resultados = []
    barrera = threading.Barrier(8)

    def intentar(n):
        con = _abrir(ruta)
        barrera.wait()
        resultados.append(bitacora.decidir(con, cid, decision="modificada", categoria_final="5",
                                           usuario=f"u{n}", motivo="motivo suficiente largo"))
        con.close()

    hilos = [threading.Thread(target=intentar, args=(n,)) for n in range(8)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    base.close()
    assert resultados.count(True) == 1 and resultados.count(False) == 7



def test_campos_fallidos_del_primer_intento_quedan_en_salida_json_aun_con_resultado_bueno(db):
    salida = _salida()
    salida["uso"]["campos_fallidos_intento_1"] = ["respuestas[Q1].cita"]
    cid = bitacora.registrar(db, agente="clasificador_gamp", project_id="P1", usuario="u", entrada=ENTRADA, salida=salida)
    fila = bitacora.obtener(db, cid)
    assert fila["salida_json"]["uso"]["campos_fallidos_intento_1"] == ["respuestas[Q1].cita"]
    assert fila["campos_fallidos"] == []


_VERS = {"instrucciones": {"legible": "GAMPI-INS-1", "huella": "abcdef123456"}}


def test_registra_cache_modelo_que_respondio_y_versiones(db):
    salida = _salida()
    salida["uso"].update(tokens_cache_escritura=10, tokens_cache_lectura=20, modelo_respondio="m-r", versiones=_VERS)
    cid = bitacora.registrar(db, agente="clasificador_gamp", project_id="P1", usuario="u", entrada="x", salida=salida)
    f = bitacora.obtener(db, cid)
    assert (f["tokens_cache_escritura"], f["tokens_cache_lectura"], f["modelo_respondio"]) == (10, 20, "m-r")
    assert f["versiones"] == _VERS and "versiones_json" not in f
    fila = bitacora.listar(db, "P1")[0]
    assert fila["versiones"] == _VERS and "versiones_json" not in fila and fila["tokens_cache_lectura"] == 20


def test_salida_sin_los_datos_nuevos_queda_en_cero_y_none(db):
    cid = bitacora.registrar(db, agente="clasificador_gamp", project_id="P1", usuario="u", entrada="x", salida=_salida())
    f = bitacora.obtener(db, cid)
    assert (f["tokens_cache_escritura"], f["tokens_cache_lectura"]) == (0, 0)
    assert f["modelo_respondio"] is None and f["versiones"] is None


_DDL_VIEJO = """CREATE TABLE agent_runs (
    id TEXT PRIMARY KEY, agente TEXT NOT NULL, project_id TEXT NOT NULL, usuario TEXT, proveedor TEXT, modelo TEXT,
    version_prompt TEXT, version_guia TEXT, entrada_sha256 TEXT, entrada_chars INTEGER, tokens_entrada INTEGER,
    tokens_salida INTEGER, costo_usd REAL, latencia_ms INTEGER, intentos INTEGER, resultado TEXT,
    categoria_propuesta TEXT, campos_fallidos TEXT, salida_json TEXT, decision TEXT, categoria_final TEXT,
    decision_usuario TEXT, decision_motivo TEXT, decision_en TEXT, creado_en TEXT NOT NULL)"""


def test_base_vieja_se_migra_sin_perder_filas(tmp_path):
    con = _abrir(str(tmp_path / "vieja.db"))
    con.execute(_DDL_VIEJO)
    con.execute("INSERT INTO agent_runs (id, agente, project_id, tokens_entrada, costo_usd, creado_en) "
                "VALUES ('v1', 'clasificador_gamp', 'P1', 130, 0.01, '2026-01-01T00:00:00.000000Z')")
    cuenta = _DbConAlterFallido(con, "nunca_coincide")
    bitacora.crear_tabla(cuenta)
    assert cuenta.altas == 5
    bitacora.crear_tabla(cuenta)   # idempotente: no repite ningún ALTER
    assert cuenta.altas == 5
    vieja = bitacora.obtener(con, "v1")
    assert vieja["tokens_entrada"] == 130 and vieja["costo_usd"] == 0.01
    assert vieja["tokens_cache_escritura"] is None and vieja["tokens_cache_lectura"] is None
    assert vieja["modelo_respondio"] is None and vieja["versiones"] is None
    nueva = bitacora.registrar(con, agente="clasificador_gamp", project_id="P1", usuario="u", entrada="x", salida=_salida())
    f = bitacora.obtener(con, nueva)
    assert f["tokens_cache_escritura"] == 0 and f["tokens_cache_lectura"] == 0
    assert len(bitacora.listar(con, "P1")) == 2
    con.close()


def test_migracion_incompleta_avisa_sin_detalle_y_no_rompe_el_arranque(tmp_path, capsys):
    class DbFalla:
        """ALTER falla por otra causa (permisos, bloqueo): el arranque no se cae y el log lo dice sin detalle."""
        def __init__(self, con):
            self._con = con

        def execute(self, sql, params=()):
            if sql.startswith("ALTER TABLE"):
                raise RuntimeError("detalle interno sensible")
            return self._con.execute(sql, params)

        def executescript(self, sql):
            self._con.executescript(sql)

    con = _abrir(str(tmp_path / "f.db"))
    con.execute(_DDL_VIEJO)
    bitacora.crear_tabla(DbFalla(con))
    salida = capsys.readouterr().out
    assert "[AGENTES] migración de agent_runs incompleta" in salida and "detalle interno" not in salida
    con.close()


class _DbConAlterFallido:
    """Cuenta los ALTER y hace fallar el que nombra "falla" (otra causa: permisos, bloqueo); aquí un ALTER que falla por otra causa (permisos, bloqueo)."""
    def __init__(self, con, falla):
        self._con, self._falla, self.altas = con, falla, 0

    def execute(self, sql, params=()):
        if sql.startswith("ALTER TABLE"):
            self.altas += 1
            if self._falla in sql:
                raise RuntimeError("sin permiso")
        return self._con.execute(sql, params)

    def executescript(self, sql):
        self._con.executescript(sql)


@pytest.fixture()
def _sin_ausentes():
    yield
    bitacora._AUSENTES = set()


def test_migracion_incompleta_no_rompe_registrar_obtener_ni_listar(tmp_path, _sin_ausentes):
    con = _abrir(str(tmp_path / "i.db"))
    con.execute(_DDL_VIEJO)
    d = _DbConAlterFallido(con, "modelo_respondio")
    bitacora.crear_tabla(d)
    assert bitacora._AUSENTES == {"modelo_respondio"}
    salida = _salida()
    salida["uso"].update(tokens_cache_lectura=5, modelo_respondio="m-r", versiones=_VERS)
    cid = bitacora.registrar(d, agente="clasificador_gamp", project_id="P1", usuario="u", entrada="x", salida=salida)
    f = bitacora.obtener(d, cid)
    assert f["modelo_respondio"] is None and f["tokens_cache_lectura"] == 5 and f["versiones"] == _VERS
    fila = bitacora.listar(d, "P1")[0]
    assert fila["modelo_respondio"] is None and fila["tokens_cache_lectura"] == 5
    bitacora.crear_tabla(con)   # al arrancar de nuevo con permisos, se recalcula y vuelven todas
    assert bitacora._AUSENTES == set()
    con.close()


# ------------------------------------------------------------------ motivo de la falla del proveedor (código cerrado)
from agentes import clasificador_gamp, lector_descripcion, proveedor  # noqa: E402


@pytest.mark.parametrize("codigo", sorted(proveedor.MENSAJES))
@pytest.mark.parametrize("agente", ["clasificador_gamp", "lector_descripcion"])
def test_motivo_error_guarda_el_codigo_cerrado(db, agente, codigo):
    salida = _salida(resultado="error_proveedor", categoria=None)
    salida["error"] = {"codigo": codigo, "mensaje": "TEXTO-SENSIBLE-777", "campos_fallidos": []}
    cid = bitacora.registrar(db, agente=agente, project_id="P1", usuario="u", entrada="x", salida=salida)
    assert bitacora.obtener(db, cid)["motivo_error"] == codigo
    assert bitacora.listar(db, "P1")[0]["motivo_error"] == codigo
    volcado = json.dumps([dict(r) for r in db.execute("SELECT * FROM agent_runs")], default=str)
    assert "TEXTO-SENSIBLE-777" not in volcado


@pytest.mark.parametrize("codigo", ["sk-ant-secreto", "", None, 7, "LIMITE", {"x": 1}])
def test_motivo_error_desconocido_se_guarda_como_otro(db, codigo):
    salida = _salida(resultado="error_proveedor", categoria=None)
    salida["error"] = {"codigo": codigo, "mensaje": "m", "campos_fallidos": []}
    cid = bitacora.registrar(db, agente="clasificador_gamp", project_id="P1", usuario="u", entrada="x", salida=salida)
    assert bitacora.obtener(db, cid)["motivo_error"] == "otro"
    assert "sk-ant-secreto" not in json.dumps([dict(r) for r in db.execute("SELECT * FROM agent_runs")], default=str)


def test_motivo_error_es_none_si_no_es_error_del_proveedor(db):
    for res in ("propuesta", "error_contrato", "error_entrada", "error_interno"):
        salida = _salida(resultado=res)
        salida["error"] = {"codigo": "limite", "mensaje": "m", "campos_fallidos": []}
        cid = bitacora.registrar(db, agente="clasificador_gamp", project_id="P1", usuario="u", entrada="x", salida=salida)
        assert bitacora.obtener(db, cid)["motivo_error"] is None


def test_base_vieja_motivo_error_queda_en_null_y_no_se_repite_el_alter(tmp_path):
    con = _abrir(str(tmp_path / "vieja2.db"))
    con.execute(_DDL_VIEJO)
    con.execute("INSERT INTO agent_runs (id, agente, project_id, creado_en) VALUES ('v1', 'clasificador_gamp', 'P1', '2026-01-01T00:00:00.000000Z')")
    bitacora.crear_tabla(con)
    bitacora.crear_tabla(con)   # segundo proceso: el sondeo ve la columna y no repite
    assert bitacora.obtener(con, "v1")["motivo_error"] is None
    con.close()


class _ProvFalla:
    def __init__(self, exc):
        self.exc = exc

    def pedir(self, **kw):
        raise self.exc


@pytest.mark.parametrize("codigo", sorted(proveedor.MENSAJES))
def test_los_dos_agentes_propagan_el_codigo_y_no_filtran_el_mensaje(db, codigo, capsys):
    exc = proveedor.ErrorProveedor(codigo, "sk-ant-SECRETO-999 texto del manual")
    g = clasificador_gamp.clasificar("Sistema de gestión de muestras para un laboratorio de ejemplo, con tablero y reportes diarios. " * 4,
                                     _ProvFalla(exc))
    paginas = [{"n": 1, "texto": "El sistema Aurora permite registrar muestras en el laboratorio de ejemplo."}]
    r = lector_descripcion.proponer("LIB-1", paginas, _ProvFalla(exc), version_reduccion={})
    for agente, salida in (("clasificador_gamp", g), ("lector_descripcion", r)):
        assert salida["resultado"] == "error_proveedor" and salida["error"]["codigo"] == codigo
        cid = bitacora.registrar(db, agente=agente, project_id="P1", usuario="u", entrada="x", salida=salida)
        assert bitacora.obtener(db, cid)["motivo_error"] == codigo
    assert "SECRETO" not in json.dumps([dict(r) for r in db.execute("SELECT * FROM agent_runs")], default=str)
    cap = capsys.readouterr()
    assert "SECRETO" not in cap.out + cap.err
