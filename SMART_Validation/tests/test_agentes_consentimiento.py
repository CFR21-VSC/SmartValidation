"""Encendido de los agentes (AGENTES_HABILITADOS) y consentimiento por proyecto (datos sintéticos).
Unitarias sobre config/proyecto y servidor real para las rutas POST/DELETE .../agentes/consentimiento."""
import shutil
import sqlite3

import pytest
import requests

from _permisos_helper import _con, sembrar_usuario
from test_agentes_rutas import (NO_ENCONTRADA, P1, P2, SECRET, _servidor, auditoria, correr, fila_corrida, n_corridas,
                                contadores, sembrar_corrida, ses, guia, listar)
from test_agentes_clasificador import DESCRIPCION
from agentes import config as config_agentes, proyecto

MARCA = "MARCA-UNICA-CONSENT-77"


# ------------------------------------------------------------------ encendido
@pytest.mark.parametrize("valor,en_prod,esperado", [
    (None, False, True), ("", False, True), (None, True, False), ("", True, False),
    ("true", True, True), ("SI", True, True), ("false", False, False), ("0", False, False), ("talvez", False, False)])
def test_habilitados(monkeypatch, valor, en_prod, esperado):
    if valor is None:
        monkeypatch.delenv("AGENTES_HABILITADOS", raising=False)
    else:
        monkeypatch.setenv("AGENTES_HABILITADOS", valor)
    assert config_agentes.habilitados(en_prod) is esperado


def test_en_produccion_sin_variable_los_agentes_estan_apagados(monkeypatch):
    import server
    from sv import config
    monkeypatch.delenv("AGENTES_HABILITADOS", raising=False)
    monkeypatch.setattr(config, "_IS_PROD", True)
    monkeypatch.setattr(server, "_AI_ENABLED", True)
    assert server._agentes_encendidos() is False
    monkeypatch.setattr(config, "_IS_PROD", False)
    assert server._agentes_encendidos() is True
    monkeypatch.setattr(server, "_AI_ENABLED", False)   # AI_ENABLED se suma, no se reemplaza
    assert server._agentes_encendidos() is False


# ------------------------------------------------------------------ unitarias del consentimiento
@pytest.fixture
def db():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, ia_consent_usuario TEXT, ia_consent_en TEXT, "
                "ia_consent_version TEXT)")
    con.execute("INSERT INTO projects (id) VALUES ('p1')")
    yield con
    con.close()


def test_sin_consentimiento_no_esta_dado_ni_vigente(db):
    assert proyecto.estado_consentimiento(db, "p1") == {"dado": False, "vigente": False, "usuario": None, "en": None, "version": None}


def test_dar_consentimiento_guarda_usuario_fecha_version(db):
    assert proyecto.dar_consentimiento(db, "p1", "adm_a", proyecto.CONSENTIMIENTO_VERSION) is True
    e = proyecto.estado_consentimiento(db, "p1")
    assert e["dado"] is True and e["vigente"] is True and e["usuario"] == "adm_a"
    assert e["version"] == proyecto.CONSENTIMIENTO_VERSION
    assert e["en"].endswith("+00:00") or e["en"].endswith("Z")   # ISO en UTC


def test_version_vieja_no_es_vigente(db):
    proyecto.dar_consentimiento(db, "p1", "adm_a", proyecto.CONSENTIMIENTO_VERSION)
    db.execute("UPDATE projects SET ia_consent_version='0' WHERE id='p1'")
    e = proyecto.estado_consentimiento(db, "p1")
    assert e["dado"] is True and e["vigente"] is False


def test_el_texto_es_version_3_cubre_mapa_ficha_y_funciones_y_termina_con_la_aclaracion_de_retiro():
    assert proyecto.CONSENTIMIENTO_VERSION == "4"
    t = proyecto.CONSENTIMIENTO_TEXTO.lower()
    assert all(p in t for p in ("mapa", "ficha", "funciones", "hlra", "vp"))
    assert proyecto.CONSENTIMIENTO_TEXTO.endswith("Retirarlo impide nuevos envíos; lo ya hecho se conserva con su fundamento.")


def test_quien_acepto_la_version_2_debe_aceptar_de_nuevo(db):
    db.execute("UPDATE projects SET ia_consent_usuario='adm_a', ia_consent_en='2026-01-01T00:00:00+00:00', "
               "ia_consent_version='2' WHERE id='p1'")
    assert proyecto.estado_consentimiento(db, "p1")["vigente"] is False         # el texto se amplio: la version 2 ya no vale
    assert proyecto.dar_consentimiento(db, "p1", "adm_a", "2") is False
    assert proyecto.dar_consentimiento(db, "p1", "adm_a", "4") is True


def test_quien_acepto_la_version_1_debe_aceptar_de_nuevo(db):
    db.execute("UPDATE projects SET ia_consent_usuario='adm_a', ia_consent_en='2026-01-01T00:00:00+00:00', "
               "ia_consent_version='1' WHERE id='p1'")
    e = proyecto.estado_consentimiento(db, "p1")
    assert e["dado"] is True and e["vigente"] is False
    assert proyecto.dar_consentimiento(db, "p1", "adm_a", "1") is False   # la version vieja ya no se acepta
    assert proyecto.dar_consentimiento(db, "p1", "adm_a", "4") is True
    assert proyecto.estado_consentimiento(db, "p1")["vigente"] is True


def test_quien_acepto_la_version_3_debe_aceptar_de_nuevo_porque_cambio_lo_que_se_guarda(db):
    assert "el texto del manual queda guardado en el proyecto" in proyecto.CONSENTIMIENTO_TEXTO.lower()
    db.execute("UPDATE projects SET ia_consent_usuario='adm_a', ia_consent_en='2026-01-01T00:00:00+00:00', "
               "ia_consent_version='3' WHERE id='p1'")
    e = proyecto.estado_consentimiento(db, "p1")
    assert e["dado"] is True and e["vigente"] is False
    assert proyecto.dar_consentimiento(db, "p1", "adm_a", "3") is False


def test_dar_con_version_distinta_devuelve_false_y_no_guarda(db):
    assert proyecto.dar_consentimiento(db, "p1", "adm_a", "0") is False
    assert proyecto.estado_consentimiento(db, "p1")["dado"] is False


def test_retirar_deja_sin_consentimiento(db):
    proyecto.dar_consentimiento(db, "p1", "adm_a", proyecto.CONSENTIMIENTO_VERSION)
    proyecto.retirar_consentimiento(db, "p1")
    assert proyecto.estado_consentimiento(db, "p1")["dado"] is False


def test_el_texto_dice_que_se_envia_a_quien_y_que_el_contrato_lo_permite():
    t = proyecto.CONSENTIMIENTO_TEXTO.lower()
    assert "descripción del sistema" in t and "inteligencia artificial" in t and "contrato" in t
    assert "anthropic" not in t and "claude" not in t   # no se nombra al proveedor por marca


# ------------------------------------------------------------------ servidor real
def _sin_consentimiento(s, pid):
    con = _con(s.db_path)
    try:
        con.execute("UPDATE projects SET ia_consent_usuario=NULL, ia_consent_en=NULL, ia_consent_version=NULL WHERE id=?", (pid,))
        con.commit()
    finally:
        con.close()


def _estado(s, pid):
    con = _con(s.db_path)
    try:
        r = con.execute("SELECT ia_consent_usuario u, ia_consent_en en, ia_consent_version v FROM projects WHERE id=?", (pid,)).fetchone()
        return dict(r)
    finally:
        con.close()


def consentir(s, pid=P1, usuario="adm_a", version=proyecto.CONSENTIMIENTO_VERSION):
    return ses(s, usuario).post(f"{s.base}/api/projects/{pid}/agentes/consentimiento", json={"version": version}, timeout=15)


def retirar(s, pid=P1, usuario="adm_a"):
    return ses(s, usuario).delete(f"{s.base}/api/projects/{pid}/agentes/consentimiento", timeout=15)


@pytest.fixture(scope="module")
def srv(guia):
    from test_agentes_clasificador import salida_buena
    s, d = _servidor([salida_buena(guia)])
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def srv_apagado():
    s, d = _servidor(None, AGENTES_HABILITADOS="false")
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def test_dar_consentimiento_200_y_auditoria_sin_texto_de_descripcion(srv):
    _sin_consentimiento(srv, P1)
    assert ses(srv, "adm_a").put(f"{srv.base}/api/projects/{P1}/descripcion",
                                 json={"descripcion_sistema": f"Sistema con {MARCA}"}, timeout=15).status_code == 200
    r = consentir(srv)
    assert r.status_code == 200 and r.json()["ok"] is True
    c = r.json()["consentimiento"]
    assert c["dado"] is True and c["vigente"] is True and c["usuario"] == "adm_a"
    assert _estado(srv, P1)["u"] == "adm_a" and _estado(srv, P1)["v"] == proyecto.CONSENTIMIENTO_VERSION
    ev = auditoria(srv, "agente_consentimiento", P1)
    assert ev and ev[-1]["username"] == "adm_a" and proyecto.CONSENTIMIENTO_VERSION in ev[-1]["detail"]
    con = _con(srv.db_path)
    try:
        todos = " ".join(str(x["detail"]) for x in con.execute("SELECT detail FROM audit_events"))
    finally:
        con.close()
    assert MARCA not in todos and MARCA not in srv.output()


def test_version_distinta_da_400_y_no_guarda(srv):
    _sin_consentimiento(srv, P1)
    r = consentir(srv, version="0")
    assert r.status_code == 400 and r.json()["reason"] == "version_distinta"
    assert r.json()["version_actual"] == proyecto.CONSENTIMIENTO_VERSION
    assert _estado(srv, P1)["u"] is None
    for malo in (None, 1, ["1"]):
        assert ses(srv, "adm_a").post(f"{srv.base}/api/projects/{P1}/agentes/consentimiento",
                                      json={"version": malo}, timeout=15).status_code == 400
    assert ses(srv, "adm_a").post(f"{srv.base}/api/projects/{P1}/agentes/consentimiento",
                                  json=[1], timeout=15).status_code == 400


def test_consentir_y_retirar_exigen_usar_ia_y_editar_datos(srv):
    sembrar_usuario(srv.db_path, "sa_c", "admin", superadmin=True)
    for hacer in (consentir, retirar):
        _sin_consentimiento(srv, P1)
        assert hacer(srv, usuario="ana_a").status_code == 403
        assert hacer(srv, usuario="aud_a").status_code == 403
        assert hacer(srv, usuario="sa_c").status_code == 403
        r = hacer(srv, usuario="adm_b")
        assert r.status_code == 404 and r.json() == NO_ENCONTRADA
        assert hacer(srv, usuario=None).status_code == 401
        assert _estado(srv, P1)["u"] is None
        assert hacer(srv, usuario="adm_a").status_code == 200


def test_retirar_no_borra_corridas_pero_correr_da_403_sin_consentimiento(srv, guia):
    consentir(srv)
    cid, _ = sembrar_corrida(srv, P1, guia)
    assert retirar(srv).status_code == 200
    assert _estado(srv, P1)["u"] is None
    assert auditoria(srv, "agente_consentimiento_retirado", P1)
    assert fila_corrida(srv, cid) is not None
    assert listar(srv, P1).status_code == 200
    assert correr(srv, P1, {"descripcion_sistema": DESCRIPCION}).status_code == 403


def test_correr_sin_consentimiento_403_reason_y_no_descuenta_del_tope_ni_registra_corrida(srv):
    _sin_consentimiento(srv, P1)
    antes, n = contadores(srv), n_corridas(srv)
    r = correr(srv, P1, {"descripcion_sistema": DESCRIPCION})
    assert r.status_code == 403 and r.json()["reason"] == "sin_consentimiento"
    assert contadores(srv) == antes and n_corridas(srv) == n


def test_consentimiento_de_version_vieja_no_alcanza_para_correr(srv):
    consentir(srv)
    con = _con(srv.db_path)
    try:
        con.execute("UPDATE projects SET ia_consent_version='0' WHERE id=?", (P1,))
        con.commit()
    finally:
        con.close()
    r = correr(srv, P1, {"descripcion_sistema": DESCRIPCION})
    assert r.status_code == 403 and r.json()["reason"] == "sin_consentimiento"


def test_el_consentimiento_es_por_proyecto(srv):
    _sin_consentimiento(srv, P1)
    consentir(srv, P2)
    assert _estado(srv, P1)["u"] is None and _estado(srv, P2)["u"] == "adm_a"


def test_correr_con_agentes_apagados_503_reason(srv_apagado):
    antes, n = contadores(srv_apagado), n_corridas(srv_apagado)
    r = correr(srv_apagado, P1, {"descripcion_sistema": DESCRIPCION})
    assert r.status_code == 503 and r.json()["reason"] == "agentes_apagados"
    assert contadores(srv_apagado) == antes and n_corridas(srv_apagado) == n


def test_apagado_se_dice_antes_que_la_falta_de_consentimiento(srv_apagado):
    _sin_consentimiento(srv_apagado, P1)
    r = correr(srv_apagado, P1, {"descripcion_sistema": DESCRIPCION})
    assert r.status_code == 503 and r.json()["reason"] == "agentes_apagados"


def test_consentimiento_de_version_1_se_rechaza_igual_que_sin_consentimiento(srv):
    """Quien aceptó la versión 1 (texto viejo) debe aceptar de nuevo: el clasificador responde lo mismo que sin consentimiento."""
    _sin_consentimiento(srv, P1)
    sin = correr(srv, P1, {"descripcion_sistema": DESCRIPCION})
    consentir(srv)
    con = _con(srv.db_path)
    try:
        con.execute("UPDATE projects SET ia_consent_version='1' WHERE id=?", (P1,))
        con.commit()
    finally:
        con.close()
    assert _estado(srv, P1)["v"] == "1"
    antes, n = contadores(srv), n_corridas(srv)
    r = correr(srv, P1, {"descripcion_sistema": DESCRIPCION})
    assert r.status_code == sin.status_code == 403
    assert r.json() == sin.json() and r.json()["reason"] == "sin_consentimiento"
    assert contadores(srv) == antes and n_corridas(srv) == n


def test_retirar_el_consentimiento_deja_las_corridas_y_su_salida_intactas(srv, guia):
    consentir(srv)
    cid, _ = sembrar_corrida(srv, P1, guia)
    antes = fila_corrida(srv, cid)
    n = n_corridas(srv)
    assert retirar(srv).status_code == 200
    despues = fila_corrida(srv, cid)
    assert despues == antes and despues["salida_json"]
    assert n_corridas(srv) == n
    r = ses(srv, "adm_a").get(f"{srv.base}/api/projects/{P1}/agentes/corridas/{cid}", timeout=15)
    assert r.status_code == 200 and r.json()["corrida"]["salida_json"]["categoria_propuesta"]
