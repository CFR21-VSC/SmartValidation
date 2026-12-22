"""
Rutas de agentes del servidor (clasificador GAMP): POST /api/projects/{id}/agentes/clasificador-gamp,
GET /api/projects/{id}/agentes/corridas y POST .../corridas/{corrida}/decision.
server.py real en procesos aparte con base descartable y proveedor SIMULADO (AGENTES_GUION): sin red ni clave real.
Datos sinteticos. Cada requisito de seguridad tiene su prueba (ver el encabezado de cada bloque).

El limite por minuto (10 por IP, compartido con /ai/generate) cuenta cada corrida: por eso las corridas por HTTP son
pocas y las que solo hacen falta como "corrida previa" se siembran con bitacora.registrar sobre la base del servidor.
"""
import ast
import json
import re
import shutil
import sqlite3
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests

from _permisos_helper import _con, cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario
from test_hallazgos_servidor import Srv
from test_agentes_clasificador import DESCRIPCION, salida_buena
from agentes import arbol_gamp, bitacora, clasificador_gamp, proyecto
from agentes import proveedor
from agentes.proveedor import ProveedorSimulado

SECRET = "g" * 40
P1 = "proj_1900000301_aaaaaa"
P2 = "proj_1900000302_bbbbbb"
CLAVE_FALSA = "sk-ant-NO-ES-UNA-CLAVE-REAL-0123456789"
SERVER_PY = Path(__file__).resolve().parent.parent / "server.py"
NO_ENCONTRADA = {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"}


# ------------------------------------------------------------------ armado de servidores
def _servidor(guion, **env):
    d = tempfile.mkdtemp(prefix="sv_agentes_rutas_")
    if guion is not None:
        ruta = Path(d) / "guion.json"
        ruta.write_text(json.dumps(guion), encoding="utf-8")
        env["AGENTES_GUION"] = str(ruta)
    env.setdefault("ANTHROPIC_API_KEY", "")
    s = Srv(d, AUTH_SECRET_KEY=SECRET, **env)
    for u, rol in (("adm_a", "admin"), ("adm_b", "admin"), ("ana_a", "analyst"), ("aud_a", "auditor")):
        sembrar_usuario(s.db_path, u, rol)
    for p in (P1, P2):
        sembrar_proyecto(s.db_path, p, "Proyecto " + p[-6:], creado_por="adm_a")
    for u in ("adm_a", "ana_a", "aud_a"):
        dar_acceso(s.db_path, u, P1)
    dar_acceso(s.db_path, "adm_a", P2)
    con = _con(s.db_path)   # consentimiento vigente en los dos proyectos: correr lo exige
    try:
        for p in (P1, P2):
            con.execute("UPDATE projects SET ia_consent_usuario='adm_a', ia_consent_en=?, ia_consent_version=?, "
                        "descripcion_sistema=? WHERE id=?",
                        (datetime.now(timezone.utc).isoformat(), proyecto.CONSENTIMIENTO_VERSION, DESCRIPCION, p))
        con.commit()
    finally:
        con.close()
    # adm_b: administrador sin acceso a ningun proyecto
    return s, d


def _fixture_servidor(guion, **env):
    s, d = _servidor(guion, **env)
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def guia():
    return arbol_gamp.cargar_guia()


@pytest.fixture(scope="module")
def srv(guia):
    """Servidor principal: guion con una salida valida; clave falsa en el entorno para vigilar que no salga."""
    yield from _fixture_servidor([salida_buena(guia)], ANTHROPIC_API_KEY=CLAVE_FALSA)


@pytest.fixture(scope="module")
def srv_contrato():
    yield from _fixture_servidor(["no es json", "tampoco"])


@pytest.fixture(scope="module")
def srv_proveedor():
    yield from _fixture_servidor([{"_error": "limite"}])


@pytest.fixture(scope="module")
def srv_sin_clave():
    yield from _fixture_servidor(None)


@pytest.fixture(scope="module")
def srv_auditoria(guia):
    yield from _fixture_servidor([salida_buena(guia)])


@pytest.fixture(scope="module")
def srv_cuerpos(guia):      # propio: cada POST a la corrida cuenta para el limite por minuto de la IP
    yield from _fixture_servidor([salida_buena(guia)])


@pytest.fixture(scope="module")
def srv_invalidas(guia):
    yield from _fixture_servidor([salida_buena(guia)])


@pytest.fixture(scope="module")
def srv_tope(guia):
    yield from _fixture_servidor([salida_buena(guia)], AI_DAILY_LIMIT_PER_USER="2")


def ses(s, usuario=None):
    se = requests.Session()
    if usuario:
        se.cookies.update(cookie_para(s.db_path, SECRET, usuario))
    return se


def correr(s, pid, cuerpo, usuario="adm_a", **kw):
    return ses(s, usuario).post(f"{s.base}/api/projects/{pid}/agentes/clasificador-gamp", json=cuerpo, timeout=30, **kw)


def guardar_descripcion_sql(s, pid, texto):
    """La corrida usa la descripcion guardada en el proyecto: las pruebas la ponen por SQL."""
    con = _con(s.db_path)
    try:
        con.execute("UPDATE projects SET descripcion_sistema=? WHERE id=?", (texto, pid))
        con.commit()
    finally:
        con.close()


def decidir(s, pid, cid, cuerpo, usuario="adm_a", **kw):
    return ses(s, usuario).post(f"{s.base}/api/projects/{pid}/agentes/corridas/{cid}/decision", json=cuerpo, timeout=30, **kw)


def decidir_v(s, pid, cid, cuerpo, usuario="adm_a", **kw):
    """Como decidir, pero agrega lo que el cliente debe mandar: la categoria vigente que vio (la real, o "" si no hay)."""
    if isinstance(cuerpo, dict) and cuerpo.get("decision") in ("aceptada", "modificada"):
        cuerpo = {"categoria_vigente_vista": gamp_de(s, pid) or "", **cuerpo}
    return decidir(s, pid, cid, cuerpo, usuario=usuario, **kw)


def listar(s, pid, usuario="adm_a"):
    return ses(s, usuario).get(f"{s.base}/api/projects/{pid}/agentes/corridas", timeout=15)


def sembrar_corrida(s, pid, guia, usuario="adm_a", salida=None):
    """Corrida valida ya registrada (sin pasar por el limite por minuto). Devuelve (corrida_id, categoria_propuesta)."""
    if salida is None:
        salida = clasificador_gamp.clasificar(DESCRIPCION, ProveedorSimulado([salida_buena(guia)]))
    con = sqlite3.connect(s.db_path, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        cid = bitacora.registrar(con, agente="clasificador_gamp", project_id=pid, usuario=usuario, entrada=DESCRIPCION, salida=salida)
        con.commit()
    finally:
        con.close()
    return cid, salida["categoria_propuesta"]


def fila_corrida(s, cid):
    con = _con(s.db_path)
    try:
        r = con.execute("SELECT * FROM agent_runs WHERE id=?", (cid,)).fetchone()
        return dict(r) if r else None
    finally:
        con.close()


def n_corridas(s):
    con = _con(s.db_path)
    try:
        return con.execute("SELECT COUNT(*) AS n FROM agent_runs").fetchone()["n"]
    finally:
        con.close()


def gamp_de(s, pid):
    con = _con(s.db_path)
    try:
        return con.execute("SELECT gamp_category FROM projects WHERE id=?", (pid,)).fetchone()["gamp_category"]
    finally:
        con.close()


def poner_gamp(s, pid, valor):
    con = _con(s.db_path)
    try:
        con.execute("UPDATE projects SET gamp_category=? WHERE id=?", (valor, pid))
        con.commit()
    finally:
        con.close()


def auditoria(s, accion, pid=None):
    con = _con(s.db_path)
    try:
        return [dict(r) for r in con.execute(
            "SELECT * FROM audit_events WHERE action=? AND (? IS NULL OR project_id=?) ORDER BY id", (accion, pid, pid))]
    finally:
        con.close()


@pytest.fixture(scope="module")
def corrida_http(srv):
    """La corrida por HTTP del camino feliz (1 de las pocas que cuentan para el limite por minuto)."""
    r = correr(srv, P1, {"descripcion_sistema": DESCRIPCION})
    assert r.status_code == 200, r.text
    return r.json()


# ================================================================== camino feliz
def test_corrida_feliz_forma_de_la_respuesta_y_bitacora(srv, corrida_http):
    j = corrida_http
    assert j["ok"] is True and isinstance(j["corrida_id"], str) and len(j["corrida_id"]) == 32
    for campo in ("estado", "resultado", "categoria_propuesta", "respuestas", "recorrido", "faltantes", "apoyo", "error", "uso"):
        assert campo in j
    assert j["estado"] == "BORRADOR_PENDIENTE_QA" and j["resultado"] in ("propuesta", "requiere_humano")
    assert j["uso"]["proveedor"] == "simulado" and j["uso"]["modelo"] == "claude-sonnet-5-5"
    f = fila_corrida(srv, j["corrida_id"])
    assert f["project_id"] == P1 and f["usuario"] == "adm_a" and f["decision"] is None
    assert f["tokens_entrada"] > 0 and f["entrada_chars"] == len(DESCRIPCION)
    # la corrida NO toca el proyecto (la base nace con la categoria vacia)
    assert gamp_de(srv, P1) is None


def test_listado_de_corridas_sin_salida_completa_y_acotado_al_proyecto(srv, corrida_http, guia):
    cid2, _ = sembrar_corrida(srv, P2, guia)
    r = listar(srv, P1)
    assert r.status_code == 200
    ids = [c["id"] for c in r.json()["corridas"]]
    assert corrida_http["corrida_id"] in ids and cid2 not in ids
    assert all("salida_json" not in c for c in r.json()["corridas"])
    assert cid2 in [c["id"] for c in listar(srv, P2).json()["corridas"]]


# ================================================================== 1. permisos (cada negativa con su control positivo)
RUTAS = [
    ("post", "/agentes/clasificador-gamp", {"descripcion_sistema": DESCRIPCION}),
    ("get", "/agentes/corridas", None),
    ("post", "/agentes/corridas/" + "0" * 32 + "/decision", {"decision": "rechazada", "categoria_final": None}),
]


@pytest.mark.parametrize("metodo,ruta,cuerpo", RUTAS)
def test_sin_sesion_se_rechaza_como_el_resto_de_la_api(srv, metodo, ruta, cuerpo):
    n = n_corridas(srv)
    r = requests.request(metodo, f"{srv.base}/api/projects/{P1}{ruta}", json=cuerpo, timeout=15)
    ref = requests.get(f"{srv.base}/api/projects/{P1}/personal", timeout=15)   # referencia: otra ruta del proyecto
    assert r.status_code == ref.status_code == 401
    assert r.json() == ref.json()
    assert n_corridas(srv) == n


def test_corrida_exige_usar_ia_rol_sin_permiso_403_y_admin_si(srv, corrida_http):
    n = n_corridas(srv)
    for u in ("ana_a", "aud_a"):                       # miembros de P1, pero sin usar_ia
        r = correr(srv, P1, {"descripcion_sistema": DESCRIPCION}, usuario=u)
        assert r.status_code == 403 and r.json()["reason"] == "sin_permiso", u
    assert n_corridas(srv) == n
    assert corrida_http["ok"] is True                  # control positivo: el admin con acceso si puede


def test_decision_exige_editar_datos_proyecto_rol_sin_permiso_403_y_admin_si(srv, guia):
    cid, cat = sembrar_corrida(srv, P1, guia)
    for u in ("ana_a", "aud_a"):
        r = decidir_v(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat}, usuario=u)
        assert r.status_code == 403 and r.json()["reason"] == "sin_permiso", u
    assert fila_corrida(srv, cid)["decision"] is None
    r = decidir_v(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat})   # control positivo
    assert r.status_code == 200, r.text


def test_superadministrador_no_puede_correr_listar_ni_decidir(srv, guia):
    sembrar_usuario(srv.db_path, "sup_a", "admin", superadmin=True)
    dar_acceso(srv.db_path, "sup_a", P1)          # aun con acceso explicito al proyecto: no trabaja dentro de los proyectos
    cid, cat = sembrar_corrida(srv, P1, guia)
    poner_gamp(srv, P1, "GAMP 3")
    n = n_corridas(srv)
    r1 = correr(srv, P1, {"descripcion_sistema": DESCRIPCION}, usuario="sup_a")
    r2 = listar(srv, P1, "sup_a")
    r3 = decidir_v(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat}, usuario="sup_a")
    for r in (r1, r2, r3):
        assert r.status_code in (403, 404) and r.json()["ok"] is False, r.text
    assert n_corridas(srv) == n and fila_corrida(srv, cid)["decision"] is None and gamp_de(srv, P1) == "GAMP 3"
    # control positivo: un administrador miembro del proyecto si puede decidir la misma corrida
    assert listar(srv, P1, "adm_a").status_code == 200
    assert decidir_v(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat}).status_code == 200
    assert gamp_de(srv, P1) == f"GAMP {cat}"


def test_listado_exige_leer_documentos_analista_y_auditor_403_admin_200(srv):
    for u in ("ana_a", "aud_a"):
        assert listar(srv, P1, u).status_code == 403
    assert listar(srv, P1, "adm_a").status_code == 200


def test_sin_acceso_al_proyecto_misma_respuesta_que_las_demas_rutas(srv, guia):
    cid, cat = sembrar_corrida(srv, P1, guia)
    ref = ses(srv, "adm_b").get(f"{srv.base}/api/projects/{P1}/personal", timeout=15)
    assert ref.status_code == 404 and ref.json() == NO_ENCONTRADA
    n = n_corridas(srv)
    r1 = correr(srv, P1, {"descripcion_sistema": DESCRIPCION}, usuario="adm_b")
    r2 = listar(srv, P1, "adm_b")
    r3 = decidir_v(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat}, usuario="adm_b")
    for r in (r1, r2, r3):
        assert r.status_code == 404 and r.json() == NO_ENCONTRADA
    assert n_corridas(srv) == n and fila_corrida(srv, cid)["decision"] is None
    # proyecto inexistente: igual
    assert correr(srv, "proj_1900000399_zzzzzz", {"descripcion_sistema": DESCRIPCION}).status_code == 404


# ================================================================== 2. corrida de otro proyecto
def test_corrida_de_otro_proyecto_no_se_decide_desde_este(srv, guia):
    cid_p2, cat = sembrar_corrida(srv, P2, guia)         # adm_a tiene acceso a P1 y a P2
    poner_gamp(srv, P1, "GAMP 1")
    r = decidir_v(srv, P1, cid_p2, {"decision": "aceptada", "categoria_final": cat})
    assert r.status_code == 404
    assert fila_corrida(srv, cid_p2)["decision"] is None and gamp_de(srv, P1) == "GAMP 1"
    # desde su proyecto, si
    assert decidir_v(srv, P2, cid_p2, {"decision": "aceptada", "categoria_final": cat}).status_code == 200
    # id que no existe o mal formado: 404 (no 500, no se prueba con SQL)
    for falso in ("f" * 32, "x", "1' OR '1'='1", "../" * 3):
        assert decidir_v(srv, P1, falso, {"decision": "rechazada", "categoria_final": None}).status_code == 404


# ================================================================== 3. campos extra y modelo
def test_campos_extra_se_ignoran_en_la_corrida(srv, corrida_http):
    extra = {"descripcion_sistema": "texto del cuerpo que el servidor debe ignorar " * 6, "project_id": P2, "usuario": "otra_persona", "modelo": "claude-opus-5-5",
             "model": "claude-opus-5-5", "costo_usd": 0, "tokens_entrada": 0, "categoria_propuesta": "1", "proveedor": "x",
             "uso": {"modelo": "claude-opus-5-5"}, "estado": "APROBADO"}
    r = correr(srv, P1, extra)
    assert r.status_code == 200, r.text
    j = r.json()
    f = fila_corrida(srv, j["corrida_id"])
    assert f["project_id"] == P1 and f["usuario"] == "adm_a" and f["modelo"] == "claude-sonnet-5-5"
    assert f["costo_usd"] > 0 and f["tokens_entrada"] > 0
    assert f["entrada_sha256"] == proyecto.huella(DESCRIPCION)      # corrio con la guardada, no con la del cuerpo
    assert j["categoria_propuesta"] == corrida_http["categoria_propuesta"] != "1"
    assert j["estado"] == "BORRADOR_PENDIENTE_QA" and j["uso"]["modelo"] == "claude-sonnet-5-5"


def test_campos_extra_se_ignoran_en_la_decision(srv, guia):
    poner_gamp(srv, P1, None)
    poner_gamp(srv, P2, None)
    cid, cat = sembrar_corrida(srv, P1, guia)
    r = decidir_v(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat, "decision_usuario": "otra_persona",
                               "project_id": P2, "usuario": "otra_persona", "decision_en": "2000-01-01", "gamp_category": "GAMP 1"})
    assert r.status_code == 200, r.text
    f = fila_corrida(srv, cid)
    assert f["decision_usuario"] == "adm_a" and f["project_id"] == P1 and f["decision_en"] != "2000-01-01"
    assert gamp_de(srv, P1) == f"GAMP {cat}" and gamp_de(srv, P2) is None


# ================================================================== 4. tamaño y tipo del cuerpo
def test_cuerpo_mayor_a_64kb_se_rechaza_sin_procesar(srv):
    n = n_corridas(srv)
    r = correr(srv, P1, {"descripcion_sistema": "a" * 70_000})
    assert r.status_code == 413
    assert n_corridas(srv) == n                       # no se proceso ni se registro
    r = decidir_v(srv, P1, "0" * 32, {"decision": "rechazada", "categoria_final": None, "motivo": "m" * 70_000})
    assert r.status_code == 413


def test_descripcion_guardada_invalida_da_400_con_el_campo_y_queda_registrada(srv):
    try:
        for malo in ("corta", "   ", "x" * 199):
            guardar_descripcion_sql(srv, P1, malo)
            r = correr(srv, P1, {"descripcion_sistema": DESCRIPCION})      # el cuerpo no cuenta
            assert r.status_code == 400, malo
            assert r.json()["ok"] is False and r.json()["campo"] == "descripcion_sistema"
        r = correr(srv, P1, [1, 2])
        assert r.status_code == 400
        con = _con(srv.db_path)
        try:
            filas = con.execute("SELECT resultado, tokens_entrada, costo_usd, salida_json FROM agent_runs WHERE resultado='error_entrada'").fetchall()
        finally:
            con.close()
        assert len(filas) >= 3 and all(f["tokens_entrada"] == 0 and f["costo_usd"] == 0 and f["salida_json"] == "" for f in filas)
    finally:
        guardar_descripcion_sql(srv, P1, DESCRIPCION)


# ================================================================== errores del contrato y del proveedor
def test_error_de_contrato_es_200_ok_con_la_salida(srv_contrato):
    r = correr(srv_contrato, P1, {"descripcion_sistema": DESCRIPCION})
    assert r.status_code == 200
    j = r.json()
    assert j["ok"] is True and j["resultado"] == "error_contrato" and j["categoria_propuesta"] is None
    assert j["error"]["codigo"] == "contrato" and j["uso"]["intentos"] == 2
    f = fila_corrida(srv_contrato, j["corrida_id"])
    assert f["resultado"] == "error_contrato" and f["salida_json"] == ""


def test_error_del_proveedor_502_generico_y_el_codigo_queda_en_la_bitacora(srv_proveedor):
    r = correr(srv_proveedor, P1, {"descripcion_sistema": DESCRIPCION})
    assert r.status_code == 502 and r.json()["ok"] is False
    assert "limite" not in r.text.lower() and "proveedor" not in r.json()["error"].lower().replace("servicio de ia", "")
    f = fila_corrida(srv_proveedor, r.json()["corrida_id"])
    assert f["resultado"] == "error_proveedor" and json.loads(f["campos_fallidos"]) == []
    assert f["motivo_error"] == "limite"
    ev = [e for e in auditoria(srv_proveedor, "agente_corrida", P1) if r.json()["corrida_id"] in e["detail"]]
    assert ev and "motivo: limite" in ev[0]["detail"]
    ls = listar(srv_proveedor, P1).json()["corridas"]
    assert [c["motivo_error"] for c in ls if c["id"] == r.json()["corrida_id"]] == ["limite"]
    uno = ses(srv_proveedor, "adm_a").get(f"{srv_proveedor.base}/api/projects/{P1}/agentes/corridas/{r.json()['corrida_id']}", timeout=15).json()
    assert uno["corrida"]["motivo_error"] == "limite"


def test_sin_clave_503_generico_y_corrida_registrada_como_error(srv_sin_clave):
    r = correr(srv_sin_clave, P1, {"descripcion_sistema": DESCRIPCION})
    assert r.status_code == 503 and r.json()["ok"] is False
    assert "clave" not in r.text.lower() and "sin_clave" not in r.text
    f = fila_corrida(srv_sin_clave, r.json()["corrida_id"])
    assert f["resultado"] == "error_proveedor" and f["tokens_entrada"] == 0 and f["motivo_error"] == "sin_clave"
    ev = [e for e in auditoria(srv_sin_clave, "agente_corrida", P1) if r.json()["corrida_id"] in e["detail"]]
    assert ev and "motivo: sin_clave" in ev[0]["detail"]


def contadores(s):
    con = _con(s.db_path)
    try:
        return {r["counter_key"]: r["n"] for r in con.execute("SELECT counter_key, n FROM usage_counters")}
    finally:
        con.close()


def test_sin_clave_no_descuenta_del_tope_de_gasto(srv_sin_clave):
    antes = contadores(srv_sin_clave)
    for _ in range(2):
        assert correr(srv_sin_clave, P1, {"descripcion_sistema": DESCRIPCION}).status_code == 503
    despues = contadores(srv_sin_clave)
    assert despues == antes
    assert not [k for k in despues if k.startswith("ai")]


# ================================================================== tope diario de entradas invalidas
def _sembrar_invalidas(s, n, usuario="adm_a"):
    dia = time.strftime("%Y-%m-%d", time.gmtime())
    con = _con(s.db_path)
    try:
        con.execute("INSERT INTO usage_counters (period, counter_key, n) VALUES (?,?,?) "
                    "ON CONFLICT(period, counter_key) DO UPDATE SET n=excluded.n", (dia, f"agent:invalid:user:{usuario}", n))
        con.commit()
    finally:
        con.close()


def n_eventos(s, accion):
    return len(auditoria(s, accion))


def test_entradas_invalidas_se_topan_por_usuario_y_dia(srv_invalidas):
    s = srv_invalidas
    guardar_descripcion_sql(s, P1, "corta")
    _sembrar_invalidas(s, 29)                       # la 30 todavia se registra; la 31 no
    f0, e0 = n_corridas(s), n_eventos(s, "agente_corrida")
    r = correr(s, P1, {"descripcion_sistema": "corta"})
    assert r.status_code == 400 and n_corridas(s) == f0 + 1 and n_eventos(s, "agente_corrida") == e0 + 1
    r = correr(s, P1, {"descripcion_sistema": "corta"})          # la 31
    assert r.status_code == 400 and r.json()["campo"] == "descripcion_sistema" and "agent" not in r.text
    assert n_corridas(s) == f0 + 1 and n_eventos(s, "agente_corrida") == e0 + 1
    assert contadores(s)["agent:invalid:user:adm_a"] == 30
    # el tope es por usuario: otro usuario sigue registrando
    f1 = n_corridas(s)
    assert correr(s, P1, {"descripcion_sistema": "corta"}, usuario="ana_a").status_code == 403   # sin usar_ia: ni cuenta
    assert n_corridas(s) == f1
    # las entradas validas siguen funcionando con el tope de invalidas agotado
    guardar_descripcion_sql(s, P1, DESCRIPCION)
    r = correr(s, P1, {"descripcion_sistema": DESCRIPCION})
    assert r.status_code == 200 and fila_corrida(s, r.json()["corrida_id"]) is not None


# ================================================================== 5. tope de gasto
def test_tope_de_gasto_agotado_429_y_sin_llamar_al_proveedor(srv_tope):
    for _ in range(2):
        assert correr(srv_tope, P1, {"descripcion_sistema": DESCRIPCION}).status_code == 200
    n = n_corridas(srv_tope)
    r = correr(srv_tope, P1, {"descripcion_sistema": DESCRIPCION})
    assert r.status_code == 429 and r.json()["ok"] is False
    assert n_corridas(srv_tope) == n                  # ninguna corrida nueva: el proveedor no se llamo
    con = _con(srv_tope.db_path)
    try:
        usados = con.execute("SELECT COALESCE(SUM(tokens_entrada),0) AS t FROM agent_runs").fetchone()["t"]
        gasto = con.execute("SELECT n FROM usage_counters WHERE counter_key='ai:user:adm_a'").fetchone()["n"]
    finally:
        con.close()
    assert usados == 2 * 1000 and gasto == 2          # solo las dos corridas permitidas
    # una entrada invalida no descuenta del tope (se valida antes)
    guardar_descripcion_sql(srv_tope, P1, "corta")
    assert correr(srv_tope, P1, {}).status_code == 400
    guardar_descripcion_sql(srv_tope, P1, DESCRIPCION)


# ================================================================== decisiones: reglas
def test_aceptada_escribe_el_formato_de_la_pantalla_y_audita_anterior_y_nuevo(srv, guia):
    poner_gamp(srv, P1, "GAMP 5")
    cid, cat = sembrar_corrida(srv, P1, guia)
    r = decidir_v(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat, "motivo": "Motivo del cambio de categoría.",
                                 "confirmar_cambio": cat != "5"})
    assert r.status_code == 200
    assert r.json() == {"ok": True, "corrida_id": cid, "decision": "aceptada", "categoria_final": cat,
                        "gamp_category": f"GAMP {cat}", "gamp_origen": f"corrida:{cid}"}
    assert gamp_de(srv, P1) == f"GAMP {cat}"
    f = fila_corrida(srv, cid)
    assert (f["decision"], f["categoria_final"], f["decision_usuario"]) == ("aceptada", cat, "adm_a")
    ev = [e for e in auditoria(srv, "agente_decision", P1) if cid in e["detail"]]
    assert len(ev) == 1 and ev[0]["username"] == "adm_a"
    assert "anterior: GAMP 5" in ev[0]["detail"] and f"nueva: GAMP {cat}" in ev[0]["detail"]


def test_modificada_exige_motivo_y_escribe_la_categoria_elegida(srv, guia):
    cid, cat = sembrar_corrida(srv, P1, guia)
    otra = "1" if cat != "1" else "4"
    for motivo in (None, "", "corto", "x" * 501, 7):
        r = decidir_v(srv, P1, cid, {"decision": "modificada", "categoria_final": otra, "motivo": motivo})
        assert r.status_code == 400, motivo
    assert fila_corrida(srv, cid)["decision"] is None
    poner_gamp(srv, P1, None)
    r = decidir_v(srv, P1, cid, {"decision": "modificada", "categoria_final": otra, "motivo": "El proveedor documenta la validación."})
    assert r.status_code == 200 and gamp_de(srv, P1) == f"GAMP {otra}"
    assert fila_corrida(srv, cid)["decision_motivo"] == "El proveedor documenta la validación."


def test_rechazada_no_toca_el_proyecto_y_no_lleva_categoria(srv, guia):
    poner_gamp(srv, P1, "GAMP 4")
    cid, cat = sembrar_corrida(srv, P1, guia)
    assert decidir_v(srv, P1, cid, {"decision": "rechazada", "categoria_final": cat}).status_code == 400
    r = decidir_v(srv, P1, cid, {"decision": "rechazada", "categoria_final": None, "motivo": "No corresponde."})
    assert r.status_code == 200 and r.json()["gamp_category"] is None
    assert gamp_de(srv, P1) == "GAMP 4"
    f = fila_corrida(srv, cid)
    assert f["decision"] == "rechazada" and f["categoria_final"] is None
    ev = [e for e in auditoria(srv, "agente_decision", P1) if cid in e["detail"]]
    assert len(ev) == 1 and "nueva: sin cambio" in ev[0]["detail"]


def test_aceptada_exige_la_categoria_propuesta_y_valores_validos(srv, guia):
    poner_gamp(srv, P1, "GAMP 4")
    cid, cat = sembrar_corrida(srv, P1, guia)
    distinta = "1" if cat != "1" else "4"
    malos = [{"decision": "aceptada", "categoria_final": distinta}, {"decision": "aceptada"},
             {"decision": "aceptada", "categoria_final": "2"}, {"decision": "aceptada", "categoria_final": 4},
             {"decision": "aprobada", "categoria_final": cat}, {"decision": ["aceptada"], "categoria_final": cat},
             {"decision": "modificada", "categoria_final": "9", "motivo": "m" * 20}, {}]
    for cuerpo in malos:
        assert decidir_v(srv, P1, cid, cuerpo).status_code == 400, cuerpo
    assert decidir_v(srv, P1, cid, [1]).status_code == 400
    assert fila_corrida(srv, cid)["decision"] is None and gamp_de(srv, P1) == "GAMP 4"


def test_corrida_sin_propuesta_no_se_puede_decidir(srv):
    salida = bitacora.salida_entrada_invalida("descripcion_sistema", "x")
    cid, _ = sembrar_corrida(srv, P1, None, salida=salida)
    r = decidir_v(srv, P1, cid, {"decision": "rechazada", "categoria_final": None})
    assert r.status_code == 400 and fila_corrida(srv, cid)["decision"] is None


# ================================================================== 6. decisiones repetidas y simultaneas
def test_segunda_decision_da_409_y_no_cambia_nada(srv, guia):
    poner_gamp(srv, P1, None)
    cid, cat = sembrar_corrida(srv, P1, guia)
    assert decidir_v(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat}).status_code == 200
    antes = gamp_de(srv, P1)
    otra = "1" if cat != "1" else "4"
    r = decidir_v(srv, P1, cid, {"decision": "modificada", "categoria_final": otra, "motivo": "Cambio de opinión posterior."})
    assert r.status_code == 409 and r.json()["ok"] is False
    assert decidir_v(srv, P1, cid, {"decision": "rechazada", "categoria_final": None}).status_code == 409
    assert gamp_de(srv, P1) == antes and fila_corrida(srv, cid)["decision"] == "aceptada"
    assert len([e for e in auditoria(srv, "agente_decision", P1) if cid in e["detail"]]) == 1


def test_decisiones_simultaneas_gana_una_y_la_categoria_es_la_de_la_ganadora(srv, guia):
    poner_gamp(srv, P1, None)
    cid, cat = sembrar_corrida(srv, P1, guia)
    cats = [c for c in ("1", "3", "4", "5") if c != cat]
    cuerpos = [{"decision": "aceptada", "categoria_final": cat, "categoria_vigente_vista": ""}] + [
        {"decision": "modificada", "categoria_final": c, "motivo": f"Motivo suficiente para {c}.",
         "categoria_vigente_vista": ""} for c in cats] * 2
    resultados, barrera = [], threading.Barrier(len(cuerpos))

    def lanzar(cuerpo):
        se = ses(srv, "adm_a")
        barrera.wait()
        resultados.append((cuerpo, se.post(f"{srv.base}/api/projects/{P1}/agentes/corridas/{cid}/decision", json=cuerpo, timeout=60)))

    hilos = [threading.Thread(target=lanzar, args=(c,)) for c in cuerpos]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    estados = sorted(r.status_code for _, r in resultados)
    assert estados == [200] + [409] * (len(cuerpos) - 1), estados
    ganadora = next(c for c, r in resultados if r.status_code == 200)
    f = fila_corrida(srv, cid)
    assert f["decision"] == ganadora["decision"] and f["categoria_final"] == ganadora["categoria_final"]
    assert gamp_de(srv, P1) == f"GAMP {ganadora['categoria_final']}"
    assert len([e for e in auditoria(srv, "agente_decision", P1) if cid in e["detail"]]) == 1


# ================================================================== CSRF
def test_origen_ajeno_se_rechaza_en_las_tres_rutas(srv, guia):
    poner_gamp(srv, P1, None)
    cid, cat = sembrar_corrida(srv, P1, guia)
    ajeno = {"Origin": "http://sitio-ajeno.example"}
    n = n_corridas(srv)
    r1 = correr(srv, P1, {"descripcion_sistema": DESCRIPCION}, headers=ajeno)
    r2 = decidir_v(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat}, headers=ajeno)
    assert r1.status_code == 403 and r2.status_code == 403
    assert n_corridas(srv) == n and fila_corrida(srv, cid)["decision"] is None
    # control positivo con el origen propio
    propio = {"Origin": srv.base}
    assert decidir_v(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat}, headers=propio).status_code == 200


# ================================================================== 9. auditoria de la corrida
def test_auditoria_de_la_corrida_sin_el_texto_del_caso(srv, corrida_http):
    cid = corrida_http["corrida_id"]
    ev = [e for e in auditoria(srv, "agente_corrida", P1) if cid in e["detail"]]
    assert len(ev) == 1 and ev[0]["username"] == "adm_a"
    assert corrida_http["resultado"] in ev[0]["detail"] and "claude-sonnet-5-5" in ev[0]["detail"]
    assert "planillas de papel" not in ev[0]["detail"]


def test_auditoria_de_la_corrida_lleva_cache_modelo_y_versiones(srv, corrida_http):
    cid = corrida_http["corrida_id"]
    ev = [e for e in auditoria(srv, "agente_corrida", P1) if cid in e["detail"]]
    assert len(ev) == 1
    detalle = ev[0]["detail"]
    assert "caché lectura" in detalle and "respondió:" in detalle and "GAMPI-INS-1" in detalle
    # las dos versiones (instrucciones y guia) llevan su huella entre parentesis, no solo el rotulo legible
    assert re.search(r"instrucciones GAMPI-INS-1\S* \([0-9a-f]{8,}\)", detalle), detalle
    assert re.search(r"guía \S+ \([0-9a-f]{8,}\)\.", detalle), detalle
    assert DESCRIPCION[:40] not in detalle


# ================================================================== 8. consola sin texto ni clave
def test_la_consola_del_servidor_no_tiene_el_texto_del_caso_ni_la_clave(srv, corrida_http):
    salida = srv.output()
    assert len(salida) > 0
    # control positivo: la captura funciona (el servidor imprime su encabezado al arrancar)
    assert "Alfa - Servidor de sincronizacion" in salida
    for fragmento in ("programa de gestión de depósito", "planillas de papel", "parámetros estándar", DESCRIPCION[:40], CLAVE_FALSA, "sk-ant"):
        assert fragmento not in salida, fragmento
    assert CLAVE_FALSA not in json.dumps(corrida_http)


# ================================================================== 7. fallas inesperadas
def test_falla_inesperada_da_json_generico_sin_traceback_y_sin_conceder_nada(srv_proveedor, guia):
    s = srv_proveedor
    cid, cat = sembrar_corrida(s, P1, guia)
    poner_gamp(s, P1, "GAMP 3")
    con = _con(s.db_path)
    try:
        con.execute("ALTER TABLE agent_runs RENAME TO agent_runs_guardada")   # la bitacora "se rompe"
        con.commit()
    finally:
        con.close()
    try:
        respuestas = [decidir_v(s, P1, cid, {"decision": "aceptada", "categoria_final": cat}),
                      listar(s, P1), correr(s, P1, {"descripcion_sistema": DESCRIPCION})]
        for r in respuestas:
            assert r.status_code == 500 and r.json()["ok"] is False
            assert "Traceback" not in r.text and "agent_runs" not in r.text and "sqlite" not in r.text.lower()
        assert gamp_de(s, P1) == "GAMP 3"             # nada concedido por omision
    finally:
        con = _con(s.db_path)
        con.execute("ALTER TABLE agent_runs_guardada RENAME TO agent_runs")
        con.commit()
        con.close()
    assert fila_corrida(s, cid)["decision"] is None
    assert "Traceback" not in s.output()


# ================================================================== 10. SQL parametrizado
_PERMITIDOS_F = {"', '.join(_COLUMNAS)", "', '.join(columnas)", "marcas"}


def _llamadas_execute(arbol):
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute) and nodo.func.attr in ("execute", "executescript"):
            yield nodo


def _sql_seguro(nodo):
    sql = nodo.args[0]
    if isinstance(sql, ast.Constant) and isinstance(sql.value, str):
        return True
    if isinstance(sql, ast.Name) and sql.id in ("_DDL", "_INSERTAR"):   # SQL fijo del modulo, sin valores variables
        return True
    if isinstance(sql, ast.JoinedStr):   # f-string: solo listas de columnas constantes o marcas "?"
        return all(ast.unparse(v.value) in _PERMITIDOS_F for v in sql.values if isinstance(v, ast.FormattedValue))
    return False


def test_todo_el_sql_nuevo_esta_parametrizado():
    base = Path(__file__).resolve().parent.parent
    leidas = 0
    for ruta, solo in ((base / "agentes" / "bitacora.py", None),
                       (base / "agentes" / "proyecto.py", None),
                       (base / "agentes" / "lector_documentos.py", None),
                       (SERVER_PY, ("_api_agente_clasificador_gamp", "_auditar_corrida", "_api_agentes_corridas", "_api_agentes_corrida_uno", "_api_agente_decision", "_api_agente_categoria",
                                  "_api_proyecto_descripcion_get", "_api_proyecto_descripcion_put",
                                  "_lector_codigos_del_proyecto", "_lector_registrar", "_api_lector_documentos_listar",
                                  "_api_lector_documento_alta", "_api_lector_reducir"))):
        arbol = ast.parse(ruta.read_text(encoding="utf-8"))
        nodos = [arbol] if solo is None else [n for n in ast.walk(arbol) if isinstance(n, ast.FunctionDef) and n.name in solo]
        assert solo is None or len(nodos) == len(solo)
        for nodo in nodos:
            for llamada in _llamadas_execute(nodo):
                leidas += 1
                assert _sql_seguro(llamada), f"{ruta.name}:{llamada.lineno} arma SQL con texto variable: {ast.unparse(llamada.args[0])[:80]}"
                texto = ast.unparse(llamada.args[0])
                if "?" in texto:
                    assert len(llamada.args) >= 2, f"{ruta.name}:{llamada.lineno} usa marcadores sin parametros"
    assert leidas >= 8


# ================================================================== cuerpo JSON que no es un objeto
@pytest.mark.parametrize("crudo", ["null", "[1, 2]", "5", '"texto"', "true"])
def test_cuerpo_json_que_no_es_objeto_da_400_json_en_las_dos_rutas_post(srv_cuerpos, guia, crudo):
    srv = srv_cuerpos
    cid, _ = sembrar_corrida(srv, P1, guia)
    n = n_corridas(srv)
    se = ses(srv, "adm_a")
    cab = {"Content-Type": "application/json"}
    r1 = se.post(f"{srv.base}/api/projects/{P1}/agentes/clasificador-gamp", data=crudo, headers=cab, timeout=10)
    r2 = se.post(f"{srv.base}/api/projects/{P1}/agentes/corridas/{cid}/decision", data=crudo, headers=cab, timeout=10)
    for r in (r1, r2):
        assert r.status_code == 400 and r.json()["ok"] is False, (crudo, r.text)
    assert n_corridas(srv) == n and fila_corrida(srv, cid)["decision"] is None


# ================================================================== fallas de la auditoria
def _renombrar(s, de, a):
    con = _con(s.db_path)
    try:
        con.execute(f"ALTER TABLE {de} RENAME TO {a}")
        con.commit()
    finally:
        con.close()


def _romper_auditoria(s):
    """Escribir en audit_events falla (un disparador la aborta); leerla sigue andando, como en una falla real de escritura."""
    con = _con(s.db_path)
    try:
        con.execute("CREATE TRIGGER IF NOT EXISTS t_sin_auditoria BEFORE INSERT ON audit_events BEGIN SELECT RAISE(ABORT, 'sin auditoria'); END")
        con.commit()
    finally:
        con.close()


def _reparar_auditoria(s):
    con = _con(s.db_path)
    try:
        con.execute("DROP TRIGGER IF EXISTS t_sin_auditoria")
        con.commit()
    finally:
        con.close()


def test_si_la_auditoria_de_la_corrida_falla_se_avisa_en_consola_con_el_id(srv_auditoria):
    s = srv_auditoria
    _romper_auditoria(s)
    try:
        r = correr(s, P1, {"descripcion_sistema": DESCRIPCION})
        assert r.status_code == 200
        cid = r.json()["corrida_id"]
    finally:
        _reparar_auditoria(s)
    salida = s.output()
    assert f"No se pudo auditar la corrida {cid}" in salida
    assert "planillas de papel" not in salida and DESCRIPCION[:40] not in salida


def test_si_la_auditoria_de_la_decision_falla_se_vuelve_atras_todo(srv_auditoria, guia):
    s = srv_auditoria
    cid, cat = sembrar_corrida(s, P1, guia)
    poner_gamp(s, P1, "GAMP 3")
    _romper_auditoria(s)
    try:
        r = decidir_v(s, P1, cid, {"decision": "modificada", "categoria_final": "5" if cat != "5" else "4",
                                 "motivo": "Motivo suficientemente largo.", "confirmar_cambio": True})
        assert r.status_code == 500 and r.json()["ok"] is False
    finally:
        _reparar_auditoria(s)
    f = fila_corrida(s, cid)
    assert f["decision"] is None and f["categoria_final"] is None and f["decision_usuario"] is None
    assert gamp_de(s, P1) == "GAMP 3"
    # control positivo: con la auditoria de vuelta, la misma decision se registra
    assert decidir_v(s, P1, cid, {"decision": "aceptada", "categoria_final": cat, "motivo": "Confirmo el cambio.",
                                  "confirmar_cambio": True}).status_code == 200


# ================================================================== AGENTES_GUION en produccion
def test_crear_proveedor_en_produccion_ignora_el_guion(monkeypatch, tmp_path):
    ruta = tmp_path / "guion.json"
    ruta.write_text("[]", encoding="utf-8")
    monkeypatch.setenv("AGENTES_GUION", str(ruta))
    assert proveedor.crear_proveedor("sk-falsa", False).nombre == "simulado"
    assert proveedor.crear_proveedor("sk-falsa", True).nombre == "anthropic"
    with pytest.raises(proveedor.ErrorProveedor) as e:                 # en produccion sin clave: error, nunca el simulado
        proveedor.crear_proveedor("", True)
    assert e.value.codigo == "sin_clave"


def test_servidor_en_produccion_con_guion_avisa_y_no_usa_el_simulado(guia):
    d = tempfile.mkdtemp(prefix="sv_agentes_prod_")
    s = None
    try:
        ruta = Path(d) / "guion.json"
        ruta.write_text(json.dumps([salida_buena(guia)]), encoding="utf-8")
        s = Srv(d, ENV="production", AUTH_SECRET_KEY=SECRET, AUDIT_HMAC_KEY="h" * 40, AGENTES_GUION=str(ruta),
                ANTHROPIC_API_KEY="", AGENTES_HABILITADOS="true")   # en produccion sin la variable los agentes estan apagados
        sembrar_usuario(s.db_path, "adm_a", "admin")
        sembrar_proyecto(s.db_path, P1, "Proyecto prod", creado_por="adm_a")
        dar_acceso(s.db_path, "adm_a", P1)
        con = _con(s.db_path)
        try:
            con.execute("UPDATE projects SET ia_consent_usuario='adm_a', ia_consent_en=?, ia_consent_version=?, "
                        "descripcion_sistema=? WHERE id=?",
                        (datetime.now(timezone.utc).isoformat(), proyecto.CONSENTIMIENTO_VERSION, DESCRIPCION, P1))
            con.commit()
        finally:
            con.close()
        salida = s.output()
        assert salida.count("AGENTES_GUION") == 1 and "se ignora" in salida
        r = correr(s, P1, {"descripcion_sistema": DESCRIPCION})
        assert r.status_code == 503, r.text                             # sin clave real: no cae al simulado
        assert fila_corrida(s, r.json()["corrida_id"])["resultado"] == "error_proveedor"
    finally:
        if s:
            s.stop()
        shutil.rmtree(d, ignore_errors=True)
