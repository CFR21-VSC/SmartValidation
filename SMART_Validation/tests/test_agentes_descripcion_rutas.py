"""Rutas GET/PUT /api/projects/{id}/descripcion (servidor real, datos sintéticos).
Ambas exigen leer_documentos además de ver_proyecto / editar_datos_proyecto: el superadministrador queda afuera (D-034)
y, sin tipo de documento, tampoco el analista ni el auditor la tienen."""
import hashlib
import shutil

import pytest

from _permisos_helper import _con, sembrar_usuario
from test_agentes_rutas import (NO_ENCONTRADA, P1, SECRET, _servidor, auditoria, guardar_descripcion_sql, ses)

MARCA = "MARCA-UNICA-ZX81"
LARGO = ("Sistema de gestión de balanzas de planta con registro de pesadas y reportes diarios. " * 6).strip()


@pytest.fixture(scope="module")
def srv():
    s, d = _servidor(None)
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def url(s, pid=P1):
    return f"{s.base}/api/projects/{pid}/descripcion"


def poner(s, cuerpo, usuario="adm_a", pid=P1):
    return ses(s, usuario).put(url(s, pid), json=cuerpo, timeout=15)


def leer(s, usuario="adm_a", pid=P1):
    return ses(s, usuario).get(url(s, pid), timeout=15)


def sha(t):
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def test_columnas_nuevas_existen(srv):
    con = _con(srv.db_path)
    try:
        cols = {r["name"] for r in con.execute("PRAGMA table_info(projects)")}
    finally:
        con.close()
    for c in ("descripcion_sistema", "descripcion_origen", "ia_consent_usuario", "ia_consent_en", "ia_consent_version",
              "gamp_origen", "gamp_decidida_por", "gamp_decidida_en"):
        assert c in cols


def test_put_guarda_y_get_devuelve_texto_largo_y_huella(srv):
    r = poner(srv, {"descripcion_sistema": "  " + LARGO + "  "})
    assert r.status_code == 200 and r.json() == {"ok": True, "chars": len(LARGO), "sha256": sha(LARGO)}
    g = leer(srv).json()
    assert g["ok"] is True and g["descripcion"] == LARGO and g["chars"] == len(LARGO) and g["sha256"] == sha(LARGO)
    assert set(g) == {"ok", "descripcion", "chars", "sha256", "origen"}


def test_get_sin_descripcion_devuelve_none(srv):
    guardar_descripcion_sql(srv, "proj_1900000302_bbbbbb", None)   # el servidor de prueba la deja cargada
    g = leer(srv, pid="proj_1900000302_bbbbbb").json()
    assert g == {"ok": True, "descripcion": None, "chars": 0, "sha256": None, "origen": None}


def test_put_con_espacios_o_null_borra(srv):
    for vacio in ("   ", None):
        assert poner(srv, {"descripcion_sistema": LARGO}).status_code == 200
        r = poner(srv, {"descripcion_sistema": vacio})
        assert r.status_code == 200 and r.json()["chars"] == 0 and r.json()["sha256"] is None
        assert leer(srv).json()["descripcion"] is None


def test_put_acepta_menos_de_200_caracteres(srv):
    r = poner(srv, {"descripcion_sistema": "Balanza de planta"})
    assert r.status_code == 200 and r.json()["chars"] == 17
    assert leer(srv).json()["descripcion"] == "Balanza de planta"


@pytest.mark.parametrize("malo", [5, ["x"], "x" * 8001])
def test_put_400_con_campo_si_no_texto_o_mas_de_8000(srv, malo):
    antes = leer(srv).json()
    r = poner(srv, {"descripcion_sistema": malo})
    assert r.status_code == 400 and r.json()["ok"] is False and r.json()["campo"] == "descripcion_sistema"
    assert leer(srv).json() == antes


def test_put_con_nul_nunca_guarda_el_nul(srv):
    # el servidor quita los NUL de todo cuerpo JSON antes de llegar a la ruta; la validacion del modulo es la segunda barrera
    assert poner(srv, {"descripcion_sistema": "a\x00b"}).status_code in (200, 400)
    assert "\x00" not in (leer(srv).json()["descripcion"] or "")


def test_put_sin_la_clave_o_cuerpo_no_objeto_da_400(srv):
    assert poner(srv, {}).status_code == 400
    assert poner(srv, [1, 2]).status_code == 400


def test_put_permisos(srv):
    cuerpo = {"descripcion_sistema": "no debe guardarse"}
    antes = leer(srv).json()
    assert poner(srv, cuerpo, "ana_a").status_code == 403
    assert poner(srv, cuerpo, "aud_a").status_code == 403
    r = poner(srv, cuerpo, "adm_b")
    assert r.status_code == 404 and r.json() == NO_ENCONTRADA
    assert poner(srv, cuerpo, None).status_code == 401
    assert leer(srv).json() == antes


def test_get_lo_lee_quien_ve_y_lee_documentos(srv):
    assert leer(srv, "adm_a").status_code == 200
    assert leer(srv, "ana_a").status_code == 403   # el analista lee documentos solo de protocolo
    assert leer(srv, "aud_a").status_code == 403   # el auditor no tiene leer_documentos
    r = leer(srv, "adm_b")
    assert r.status_code == 404 and r.json() == NO_ENCONTRADA
    assert leer(srv, None).status_code == 401


def test_el_superadministrador_queda_afuera(srv):
    sembrar_usuario(srv.db_path, "sa_x", "admin", superadmin=True)
    assert leer(srv, "sa_x").status_code == 403
    assert poner(srv, {"descripcion_sistema": "x"}, "sa_x").status_code == 403


def test_auditoria_lleva_largo_y_huella_pero_nunca_el_texto(srv):
    poner(srv, {"descripcion_sistema": "anterior corto"})
    texto = f"Sistema con {MARCA} de pesaje"
    assert poner(srv, {"descripcion_sistema": texto}).status_code == 200
    eventos = auditoria(srv, "proyecto_descripcion", P1)
    assert eventos
    ult = eventos[-1]
    assert ult["username"] == "adm_a"
    assert f"Descripción del sistema: {len(texto)} caracteres (antes 14). Huella {sha(texto)[:12]}." == ult["detail"]
    con = _con(srv.db_path)
    try:
        todos = " ".join(str(r["detail"]) for r in con.execute("SELECT detail FROM audit_events"))
    finally:
        con.close()
    assert MARCA not in todos and "anterior corto" not in todos
    leer(srv)
    assert MARCA not in srv.output()


def test_put_guarda_el_origen_editado_y_get_lo_devuelve(srv):
    assert poner(srv, {"descripcion_sistema": LARGO}).status_code == 200
    o = leer(srv).json()["origen"]
    assert o["tipo"] == "editado" and o["por"] == "adm_a" and isinstance(o["en"], float) and set(o) == {"tipo", "por", "en"}


def test_put_que_borra_borra_el_origen(srv):
    assert poner(srv, {"descripcion_sistema": LARGO}).status_code == 200
    assert poner(srv, {"descripcion_sistema": None}).status_code == 200
    assert leer(srv).json()["origen"] is None
    con = _con(srv.db_path)
    try:
        assert con.execute("SELECT descripcion_origen FROM projects WHERE id=?", (P1,)).fetchone()[0] is None
    finally:
        con.close()


def test_fila_vieja_sin_origen_devuelve_none(srv):
    assert poner(srv, {"descripcion_sistema": LARGO}).status_code == 200
    con = _con(srv.db_path)
    try:
        con.execute("UPDATE projects SET descripcion_origen=NULL WHERE id=?", (P1,))
        con.commit()
    finally:
        con.close()
    assert leer(srv).json()["origen"] is None


def test_auditoria_de_la_descripcion_no_lleva_texto_ni_origen(srv):
    assert poner(srv, {"descripcion_sistema": LARGO + " " + MARCA}).status_code == 200
    detalles = [f["detail"] for f in auditoria(srv, "proyecto_descripcion")]
    assert detalles and all(MARCA not in d and "editado" not in d and "adm_a" not in d for d in detalles)
    assert detalles[-1].startswith("Descripción del sistema: ")
