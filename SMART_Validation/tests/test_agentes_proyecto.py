"""Descripción del sistema guardada en el proyecto: validación, huella y guardado (SQLite temporal)."""
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import bitacora, proyecto
from agentes.contrato_gamp import ErrorContrato

COLUMNAS_NUEVAS = ("descripcion_sistema", "ia_consent_usuario", "ia_consent_en", "ia_consent_version",
                   "gamp_origen", "gamp_decidida_por", "gamp_decidida_en")


@pytest.fixture
def db():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, updated_at REAL, gamp_category TEXT, "
                + ", ".join(f"{c} TEXT" for c in COLUMNAS_NUEVAS) + ")")
    con.execute("INSERT INTO projects (id, updated_at) VALUES ('p1', 5.0)")
    yield con
    con.close()


def test_validar_descripcion_recorta_y_vacio_es_none():
    assert proyecto.validar_descripcion("  hola  ") == "hola"
    assert proyecto.validar_descripcion("   ") is None and proyecto.validar_descripcion(None) is None


def test_validar_descripcion_acepta_el_maximo_exacto():
    assert len(proyecto.validar_descripcion("x" * 8000)) == 8000


@pytest.mark.parametrize("malo", [5, ["x"], "a\x00b", "x" * 8001])
def test_validar_descripcion_rechaza(malo):
    with pytest.raises(ErrorContrato) as e:
        proyecto.validar_descripcion(malo)
    assert e.value.campo == "descripcion_sistema"


def test_huella_coincide_con_la_de_la_bitacora():
    texto = "Sistema de pesaje con balanza ñandú"
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    bitacora.crear_tabla(con)
    cid = bitacora.registrar(con, agente="a", project_id="p", usuario="u", entrada=texto,
                             salida={"resultado": "error_entrada", "error": {}, "uso": {}})
    assert con.execute("SELECT entrada_sha256 FROM agent_runs WHERE id=?", (cid,)).fetchone()[0] == proyecto.huella(texto)
    con.close()


def test_guardar_y_leer_ida_y_vuelta_y_none_borra(db):
    assert proyecto.leer_descripcion(db, "p1") is None
    proyecto.guardar_descripcion(db, "p1", "texto guardado")
    assert proyecto.leer_descripcion(db, "p1") == "texto guardado"
    proyecto.guardar_descripcion(db, "p1", None)
    assert proyecto.leer_descripcion(db, "p1") is None


def test_guardar_no_toca_updated_at(db):
    proyecto.guardar_descripcion(db, "p1", "algo")
    assert db.execute("SELECT updated_at FROM projects WHERE id='p1'").fetchone()[0] == 5.0


def test_leer_de_un_proyecto_inexistente_da_none(db):
    assert proyecto.leer_descripcion(db, "no-existe") is None


# ------------------------------------------------------------------ no pisar una categoría decidida
MOTIVO_OK = "El proveedor documenta la validación."


@pytest.mark.parametrize("vigente, nueva, vista, confirmar, motivo, esperado", [
    # (1) lo visto no es lo vigente: 409 categoria_cambio, aun con confirmación y motivo
    ("GAMP 4", "GAMP 3", "GAMP 5", True, MOTIVO_OK, (409, "categoria_cambio")),
    ("GAMP 4", "GAMP 3", "", True, MOTIVO_OK, (409, "categoria_cambio")),
    (None, "GAMP 3", "GAMP 4", False, None, (409, "categoria_cambio")),
    ("GAMP 4", "GAMP 4", "GAMP 3", False, None, (409, "categoria_cambio")),   # la regla 1 va antes que la 2
    # (2) nada que pisar, o es la misma
    (None, "GAMP 3", "", False, None, None),
    (None, "GAMP 3", None, False, None, None),
    ("GAMP 4", "GAMP 4", "4", False, None, None),
    # (3) falta confirmación o motivo de 10 a 500 caracteres
    ("GAMP 4", "GAMP 3", "GAMP 4", False, MOTIVO_OK, (409, "requiere_confirmacion")),
    ("GAMP 4", "GAMP 3", "GAMP 4", True, None, (409, "requiere_confirmacion")),
    ("GAMP 4", "GAMP 3", "GAMP 4", True, "corto", (409, "requiere_confirmacion")),
    ("GAMP 4", "GAMP 3", "GAMP 4", True, "x" * 501, (409, "requiere_confirmacion")),
    ("GAMP 4", "GAMP 3", "GAMP 4", True, " " * 12 + "ab", (409, "requiere_confirmacion")),   # el motivo se mide recortado
    ("GAMP 4", "GAMP 3", "GAMP 4", "si", MOTIVO_OK, (409, "requiere_confirmacion")),         # confirmar es booleano estricto
    # (4) todo en orden
    ("GAMP 4", "GAMP 3", "GAMP 4", True, MOTIVO_OK, None),
    ("GAMP 4", "GAMP 3", "Cat 4", True, "m" * 10, None),
    ("GAMP 4", "GAMP 3", "GAMP 4", True, "m" * 500, None),
])
def test_evaluar_cambio_tabla_de_reglas(vigente, nueva, vista, confirmar, motivo, esperado):
    r = proyecto.evaluar_cambio(vigente, nueva, vista=vista, confirmar=confirmar, motivo=motivo)
    if esperado is None:
        assert r is None
    else:
        assert r[0] == esperado[0] and r[1]["ok"] is False and r[1]["reason"] == esperado[1]
        assert r[1]["vigente"] == vigente and r[1]["error"]
        if esperado[1] == "requiere_confirmacion":
            assert r[1]["nueva"] == nueva


def test_escribir_categoria_guarda_origen_quien_y_cuando(db):
    proyecto.escribir_categoria(db, "p1", "GAMP 5", "corrida:abc", "adm_x")
    fila = db.execute("SELECT gamp_category, gamp_origen, gamp_decidida_por, gamp_decidida_en, updated_at "
                      "FROM projects WHERE id='p1'").fetchone()
    assert tuple(fila[:3]) == ("GAMP 5", "corrida:abc", "adm_x")
    assert fila[3].endswith("+00:00") and fila[4] > 1
    assert proyecto.categoria_vigente(db, "p1")["origen"] == "corrida:abc"
