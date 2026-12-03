"""Reporte de ejecuciones: interpretacion segura del campo `observations` (JSON de metadatos de evidencias que
escribe la pagina clasica) y del nombre visible de quien ejecuto. Pruebas de la funcion pura, sin servidor."""
import json

import pytest

import server

LEER = server._reporte_leer_observaciones


def _meta(**kw):
    base = {"uid": "ev_1", "step": 1, "description": "Paso 001", "resultado": "PASA", "size": "209.4 KB",
            "dimensions": "0x0", "captureTimestamp": "2026-11-02T14:03:00.000Z", "timestamp": "x", "executor": "",
            "observacion": "", "operacion": "", "usuarioPrueba": "", "rolPrueba": "", "criterioRef": ""}
    base.update(kw)
    return base


def test_json_de_la_clasica_va_a_pasos_y_no_a_texto():
    texto, pasos = LEER(json.dumps({"evidences": [_meta(), _meta(step=2, description="Paso 002", observacion="ok raro",
                                                               operacion="Login", usuarioPrueba="u1", rolPrueba="r1",
                                                               criterioRef="URS-001")]}))
    assert texto == ""
    assert len(pasos) == 2
    assert set(pasos[0]) == {"n", "descripcion", "resultado", "observacion", "operacion", "usuario_prueba",
                             "rol_prueba", "criterio", "capturado_en", "tamano"}
    assert pasos[0]["n"] == 1 and pasos[0]["descripcion"] == "Paso 001" and pasos[0]["resultado"] == "PASA"
    assert pasos[0]["capturado_en"] == "2026-11-02T14:03:00.000Z" and pasos[0]["tamano"] == "209.4 KB"
    assert pasos[1]["observacion"] == "ok raro" and pasos[1]["criterio"] == "URS-001" and pasos[1]["usuario_prueba"] == "u1"
    assert "uid" not in json.dumps(pasos) and "dimensions" not in json.dumps(pasos)


@pytest.mark.parametrize("valor", [None, "", "   ", 5, []])
def test_vacio(valor):
    assert LEER(valor) == ("", [])


def test_texto_libre_se_conserva():
    assert LEER("  Se vio una demora.  ") == ("Se vio una demora.", [])


@pytest.mark.parametrize("valor", ['{"evidences":[{"uid":"ev_1","step":1,"descr', '{"evidences": "no es lista"}',
                                   '{"otra":"forma","x":[1,2]}', '[1,2,3]', '{"evidences":[]}'])
def test_json_roto_o_de_otra_forma_no_se_muestra_como_texto(valor):
    texto, pasos = LEER(valor)
    assert texto == "" and pasos == []


def test_json_escalar_es_texto():
    assert LEER("123") == ("123", [])


def test_acotado():
    enorme = json.dumps({"evidences": [_meta(step=i) for i in range(2000)]})
    texto, pasos = LEER(enorme)
    assert texto == "" and len(pasos) <= 500
    assert LEER("x" * 10_000_000)[0] == "" or len(LEER("x" * 10_000_000)[0]) <= 4000
    t, p = LEER(json.dumps({"evidences": [_meta(description="d" * 5000, observacion="o" * 9000)]}))
    assert len(p[0]["descripcion"]) <= 300 and len(p[0]["observacion"]) <= 2000
    assert len(LEER("y" * 9000)[0]) <= 4000


def test_tipos_invalidos_no_rompen():
    texto, pasos = LEER(json.dumps({"evidences": [None, 5, "x", [], _meta(step="abc", description={"a": 1}, resultado=7,
                                                                           captureTimestamp=[1], size=None)]}))
    assert texto == "" and len(pasos) == 1
    p = pasos[0]
    assert isinstance(p["n"], int) and p["descripcion"] == "" and p["resultado"] == "" and p["capturado_en"] == ""


def test_mal_formado_profundo_no_revienta():
    assert LEER("[" * 100000)[1] == []
    assert LEER('{"evidences":' + "[" * 50000)[1] == []


def test_nombre_visible_dev_y_real(tmp_path):
    import sqlite3
    c = sqlite3.connect(str(tmp_path / "t.db"))
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE users (username TEXT, display_name TEXT)")
    c.execute("INSERT INTO users VALUES ('ana','Ana Analista')")
    nombres = server._reporte_nombres_visibles(c, ["ana", "dev", "ghost", None, 5])
    assert nombres["ana"] == "Ana Analista"
    assert nombres["dev"] == "Modo desarrollo"
    assert "ghost" not in nombres
    c.execute("INSERT INTO users VALUES ('dev','Developer Real')")
    assert server._reporte_nombres_visibles(c, ["dev"])["dev"] == "Developer Real"
