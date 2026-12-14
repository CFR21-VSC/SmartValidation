"""Ruta de estado del panel de agentes: GET /api/projects/{id}/agentes/estado (datos sintéticos).
Servidor real en tres variantes: normal (clave falsa), apagado y sin clave ni guion."""
import json
import shutil
import sqlite3

import pytest
import requests

from _permisos_helper import _con
from test_agentes_rutas import NO_ENCONTRADA, P1, _servidor, sembrar_corrida, ses, guia
from agentes import proveedor, proyecto

MARCA = "MARCA-UNICA-ESTADO-91"
TEXTO = ("Sistema de gestión de ensayos con " + MARCA + " ") * 12   # supera el mínimo de 200 caracteres


@pytest.fixture(scope="module")
def srv():
    s, d = _servidor(None, ANTHROPIC_API_KEY="clave-falsa-de-prueba")
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def srv_apagado():
    s, d = _servidor(None, ANTHROPIC_API_KEY="clave-falsa-de-prueba", AGENTES_HABILITADOS="false")
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def srv_sin_clave():
    s, d = _servidor(None, ANTHROPIC_API_KEY="")
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def estado(s, usuario="adm_a", pid=P1):
    return ses(s, usuario).get(f"{s.base}/api/projects/{pid}/agentes/estado", timeout=15)


def _sql(s, sentencia, params=()):
    con = _con(s.db_path)
    try:
        con.execute(sentencia, params)
        con.commit()
    finally:
        con.close()


def _guardar_descripcion(s, texto, pid=P1):
    _sql(s, "UPDATE projects SET descripcion_sistema=? WHERE id=?", (texto, pid))


def test_estado_admin_trae_descripcion_consentimiento_y_categoria(srv):
    _guardar_descripcion(srv, TEXTO)
    _sql(srv, "UPDATE projects SET gamp_category='GAMP 4', gamp_origen='agente', gamp_decidida_por='adm_a', "
              "gamp_decidida_en='2026-12-01T10:00:00Z' WHERE id=?", (P1,))
    r = estado(srv)
    assert r.status_code == 200
    j = r.json()
    assert j["ok"] is True and j["permitido"] is True and j["puede"] is True and j["motivo_no"] is None
    assert j["categoria"] == {"vigente": "GAMP 4", "origen": "agente", "decidida_por": "adm_a",
                              "decidida_en": "2026-12-01T10:00:00Z"}
    d = j["descripcion"]
    assert d["presente"] is True and d["chars"] == len(TEXTO) and d["sha256"] == proyecto.huella(TEXTO)
    assert d["minimo"] == 200 and d["maximo"] == 8000
    c = j["consentimiento"]
    assert c["dado"] is True and c["vigente"] is True and c["usuario"] == "adm_a"
    assert c["version_actual"] == proyecto.CONSENTIMIENTO_VERSION and c["texto"] == proyecto.CONSENTIMIENTO_TEXTO
    assert j["topes"]["por_minuto"] == 10 and isinstance(j["topes"]["por_usuario_dia"], int)
    assert j["ultima_corrida"] is None or isinstance(j["ultima_corrida"], dict)


def test_estado_sin_descripcion_ni_consentimiento(srv):
    _guardar_descripcion(srv, None)
    _sql(srv, "UPDATE projects SET ia_consent_usuario=NULL, ia_consent_en=NULL, ia_consent_version=NULL WHERE id=?", (P1,))
    j = estado(srv).json()
    assert j["descripcion"]["presente"] is False and j["descripcion"]["chars"] == 0 and j["descripcion"]["sha256"] is None
    assert j["consentimiento"]["dado"] is False and j["consentimiento"]["vigente"] is False
    assert j["consentimiento"]["usuario"] is None and j["consentimiento"]["en"] is None


def test_estado_no_devuelve_el_texto_de_la_descripcion(srv):
    _guardar_descripcion(srv, TEXTO)
    r = estado(srv)
    assert r.status_code == 200 and MARCA not in r.text
    assert MARCA not in srv.output()


def test_estado_auditor_y_analista_puede_false_con_categoria_pero_sin_descripcion(srv):
    _guardar_descripcion(srv, TEXTO)
    for u in ("aud_a", "ana_a"):
        r = estado(srv, u)
        assert r.status_code == 200
        j = r.json()
        assert j["permitido"] is False and j["puede"] is False and j["motivo_no"] == "sin_permiso"
        assert "categoria" in j
        for clave in ("descripcion", "consentimiento", "ultima_corrida", "topes"):
            assert clave not in j
        assert MARCA not in r.text


def test_estado_apagado_motivo_apagado(srv_apagado):
    _guardar_descripcion(srv_apagado, TEXTO)
    j = estado(srv_apagado).json()
    assert j["permitido"] is True and j["puede"] is False and j["motivo_no"] == "apagado"
    assert "descripcion" in j and "consentimiento" in j and "categoria" in j


def test_estado_sin_clave_motivo_sin_clave(srv_sin_clave):
    j = estado(srv_sin_clave).json()
    assert j["permitido"] is True and j["puede"] is False and j["motivo_no"] == "sin_clave"
    assert "descripcion" in j and "consentimiento" in j and "categoria" in j


def test_estado_ultima_corrida_con_huella(srv, guia):
    cid, categoria = sembrar_corrida(srv, P1, guia)
    j = estado(srv).json()
    u = j["ultima_corrida"]
    assert u["id"] == cid and u["resultado"] and u["categoria_propuesta"] == categoria
    assert len(u["entrada_sha256"]) == 64 and u["creado_en"] and u["decision"] is None
    assert set(u) == {"id", "resultado", "categoria_propuesta", "entrada_sha256", "creado_en", "decision"}


def test_estado_proyecto_ajeno_404_y_sin_sesion_401(srv):
    r = estado(srv, "adm_b")
    assert r.status_code == 404 and r.json() == NO_ENCONTRADA
    assert estado(srv, None).status_code == 401


# ------------------------------------------------------------------ unitarias
@pytest.mark.parametrize("entrada,esperado", [
    ("GAMP 4", "GAMP 4"), ("4", "GAMP 4"), (4, "GAMP 4"), ("Cat 4", "GAMP 4"), ("gamp4", "GAMP 4"),
    ("  gamp 5 ", "GAMP 5"), ("Categoría 3", "GAMP 3"), ("GAMP 1", "GAMP 1"),
    ("GAMP 2", None), ("2", None), ("6", None), ("0", None), ("", None), (None, None), ("abc", None), ("GAMP 44", None)])
def test_normalizar_gamp(entrada, esperado):
    assert proyecto.normalizar_gamp(entrada) == esperado


def test_categoria_vigente_normaliza_la_columna():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE projects (id TEXT, gamp_category TEXT, gamp_origen TEXT, gamp_decidida_por TEXT, "
                "gamp_decidida_en TEXT, snapshot_json TEXT)")
    con.execute("INSERT INTO projects VALUES ('p1', 'Cat 4', NULL, NULL, NULL, NULL)")
    assert proyecto.categoria_vigente(con, "p1") == {"vigente": "GAMP 4", "origen": None, "decidida_por": None,
                                                     "decidida_en": None}
    assert proyecto.categoria_vigente(con, "no-existe")["vigente"] is None
    con.close()


def test_disponible(monkeypatch, tmp_path):
    monkeypatch.delenv("AGENTES_GUION", raising=False)
    assert proveedor.disponible("clave", True) is True and proveedor.disponible("  ", True) is False
    assert proveedor.disponible("", False) is False
    guion = tmp_path / "g.json"
    guion.write_text("[]", encoding="utf-8")
    monkeypatch.setenv("AGENTES_GUION", str(guion))
    assert proveedor.disponible("", False) is True
    assert proveedor.disponible("", True) is False   # en producción el guion se ignora
    monkeypatch.setenv("AGENTES_GUION", str(tmp_path / "no-existe.json"))
    assert proveedor.disponible("", False) is False


def test_estado_trae_el_origen_de_la_descripcion(srv):
    _guardar_descripcion(srv, TEXTO)
    _sql(srv, "UPDATE projects SET descripcion_origen=NULL WHERE id=?", (P1,))
    assert estado(srv).json()["descripcion"]["origen"] is None      # fila vieja: sin registro de origen
    origen = {"tipo": "documento", "documento_id": "doc_1", "codigo": "MAN-001", "lectura_id": "lec_1",
              "afirmaciones": ["A-01"], "paginas": [3], "por": "adm_a", "en": 1700000000.0}
    _sql(srv, "UPDATE projects SET descripcion_origen=? WHERE id=?", (json.dumps(origen), P1))
    assert estado(srv).json()["descripcion"]["origen"] == origen
    _guardar_descripcion(srv, None)
    assert estado(srv).json()["descripcion"]["origen"] is None      # sin descripción no hay origen que mostrar
    assert estado(srv, "aud_a").json().get("descripcion") is None   # quien no trabaja no ve la sección
