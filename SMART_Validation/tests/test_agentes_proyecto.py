"""Descripción del sistema guardada en el proyecto: validación, huella y guardado (SQLite temporal)."""
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import bitacora, proyecto
from agentes.contrato_gamp import ErrorContrato

COLUMNAS_NUEVAS = ("descripcion_sistema", "ia_consent_usuario", "ia_consent_en", "ia_consent_version",
                   "gamp_origen", "gamp_decidida_por", "gamp_decidida_en", "descripcion_origen")


@pytest.fixture
def db():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, updated_at REAL, gamp_category TEXT, snapshot_json TEXT, "
                "snapshot_rev REAL, "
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
    assert proyecto.escribir_categoria(db, "p1", "GAMP 5", "corrida:abc", "adm_x", anterior=None) is True
    fila = db.execute("SELECT gamp_category, gamp_origen, gamp_decidida_por, gamp_decidida_en, updated_at "
                      "FROM projects WHERE id='p1'").fetchone()
    assert tuple(fila[:3]) == ("GAMP 5", "corrida:abc", "adm_x")
    assert fila[3].endswith("+00:00") and fila[4] > 1
    assert proyecto.categoria_vigente(db, "p1")["origen"] == "corrida:abc"


# ------------------------------------------------------------------ comparar y escribir
@pytest.mark.parametrize("guardado, anterior", [(None, None), ("GAMP 4", "GAMP 4"), ("Categoría IV", "Categoría IV"), ("", "")])
def test_escribir_categoria_escribe_si_lo_guardado_sigue_siendo_lo_leido(db, guardado, anterior):
    db.execute("UPDATE projects SET gamp_category = ? WHERE id='p1'", (guardado,))
    assert proyecto.escribir_categoria(db, "p1", "GAMP 5", "manual_panel", "u", anterior=anterior) is True
    assert db.execute("SELECT gamp_category FROM projects WHERE id='p1'").fetchone()[0] == "GAMP 5"


@pytest.mark.parametrize("guardado, anterior", [
    ("GAMP 3", "GAMP 4"),            # otro la cambió
    ("GAMP 3", None),                # se la leyó vacía y alguien puso una
    (None, "GAMP 4"),                # se la leyó con valor y alguien la borró
    ("", None),                      # vacío no es NULL: el valor crudo manda
    (None, ""),
    ("Categoría IV", "GAMP 4")])
def test_escribir_categoria_no_escribe_si_cambio_entre_la_lectura_y_la_escritura(db, guardado, anterior):
    db.execute("UPDATE projects SET gamp_category = ? WHERE id='p1'", (guardado,))
    antes = tuple(db.execute("SELECT gamp_category, gamp_origen, gamp_decidida_por, updated_at FROM projects").fetchone())
    assert proyecto.escribir_categoria(db, "p1", "GAMP 5", "manual_panel", "u", anterior=anterior) is False
    assert tuple(db.execute("SELECT gamp_category, gamp_origen, gamp_decidida_por, updated_at FROM projects").fetchone()) == antes


def test_escribir_categoria_dos_escritores_con_la_misma_lectura_gana_uno_solo(db):
    db.execute("UPDATE projects SET gamp_category = 'GAMP 4' WHERE id='p1'")
    assert proyecto.escribir_categoria(db, "p1", "GAMP 3", "manual_panel", "a", anterior="GAMP 4") is True
    assert proyecto.escribir_categoria(db, "p1", "GAMP 5", "manual_panel", "b", anterior="GAMP 4") is False
    assert proyecto.categoria_vigente(db, "p1")["vigente"] == "GAMP 3"


# ------------------------------------------------------------------ categoría heredada que no normaliza
@pytest.mark.parametrize("crudo, esperado", [
    ("Categoría IV", "Categoría IV"), ("  N/A ", "N/A"), ("GAMP 2", "GAMP 2"),      # no normaliza: vale el texto recortado
    ("Cat 4", "GAMP 4"), ("4", "GAMP 4"),                                          # normaliza: vale «GAMP N»
    ("", None), ("   ", None), (None, None)])                                       # vacío: no hay categoría
def test_valor_vigente_texto_heredado_cuenta_como_vigente(crudo, esperado):
    assert proyecto.valor_vigente(crudo) == esperado


def test_categoria_vigente_devuelve_el_texto_heredado_recortado(db):
    db.execute("UPDATE projects SET gamp_category = '  Categoría IV ' WHERE id = 'p1'")
    assert proyecto.categoria_vigente(db, "p1")["vigente"] == "Categoría IV"
    db.execute("UPDATE projects SET gamp_category = '   ' WHERE id = 'p1'")
    assert proyecto.categoria_vigente(db, "p1")["vigente"] is None


def test_evaluar_cambio_con_vigente_heredada():
    r = proyecto.evaluar_cambio("Categoría IV", "GAMP 3", vista="Categoría IV", confirmar=False, motivo=None)
    assert r[0] == 409 and r[1]["reason"] == "requiere_confirmacion" and r[1]["vigente"] == "Categoría IV"
    r = proyecto.evaluar_cambio("Categoría IV", "GAMP 3", vista="", confirmar=True, motivo=MOTIVO_OK)
    assert r[1]["reason"] == "categoria_cambio" and r[1]["vigente"] == "Categoría IV"
    assert proyecto.evaluar_cambio("Categoría IV", "GAMP 3", vista=" Categoría IV ", confirmar=True, motivo=MOTIVO_OK) is None


@pytest.mark.parametrize("vista, vigente, esperado", [
    (None, None, True), ("", None, True), ("GAMP 4", "GAMP 4", True), ("Cat 4", "GAMP 4", True),
    ("Categoría IV", "Categoría IV", True), ("Categoría IV", None, False), ("GAMP 2", "GAMP 4", False)])
def test_vista_bien_formada(vista, vigente, esperado):
    assert proyecto.vista_bien_formada(vista, vigente) is esperado


# ------------------------------------------------------------------ leer_categoria_alineada: la condicion vive en el SQL
class _ConGuardadoEnMedio:
    """Envuelve la conexion: justo antes del UPDATE que alinea, entra un guardado por diferencias (sube snapshot_rev)."""
    def __init__(self, con):
        self._con = con
        self.colado = False

    def execute(self, sql, params=()):
        if sql.startswith("UPDATE projects SET gamp_category") and not self.colado:
            self.colado = True
            self._con.execute("UPDATE projects SET snapshot_rev = COALESCE(snapshot_rev, 0) + 1 WHERE id = 'p1'")
        return self._con.execute(sql, params)


def _pantalla_gamp4_columna_vieja(db, rev):
    db.execute("UPDATE projects SET gamp_category = 'GAMP 3', snapshot_rev = ?, snapshot_json = ? WHERE id = 'p1'",
               (rev, '{"systemInfo": {"categoriaGamp": "GAMP 4"}}'))


def test_alinear_la_columna_con_el_mismo_snapshot_escribe(db):
    _pantalla_gamp4_columna_vieja(db, 7.5)
    assert proyecto.leer_categoria_alineada(db, "p1") == (True, "GAMP 4")
    assert db.execute("SELECT gamp_category FROM projects WHERE id='p1'").fetchone()[0] == "GAMP 4"


def test_alinear_sin_snapshot_rev_escribe(db):
    _pantalla_gamp4_columna_vieja(db, None)
    assert proyecto.leer_categoria_alineada(db, "p1") == (True, "GAMP 4")


@pytest.mark.parametrize("rev", [7.5, None])
def test_si_el_snapshot_cambio_entre_la_lectura_y_la_alineacion_no_se_escribe(db, rev):
    _pantalla_gamp4_columna_vieja(db, rev)
    envuelta = _ConGuardadoEnMedio(db)
    existe, columna = proyecto.leer_categoria_alineada(envuelta, "p1")
    assert existe is True and envuelta.colado is True
    assert columna == "GAMP 3"   # la columna no se piso: manda lo guardado
    assert db.execute("SELECT gamp_category FROM projects WHERE id='p1'").fetchone()[0] == "GAMP 3"
