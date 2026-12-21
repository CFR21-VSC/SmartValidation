"""Redactor de FRS, T6 y T7: herencia, numeracion, filas y armado del documento. Funcion pura; datos inventados."""
import copy
import json
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import redactor_frs_documento as dfr, redactor_frs_modelo as mod, redactor_frs_tandas as ta  # noqa: E402
from _frs_helper import inventario, paquete_frs, salida_frs  # noqa: E402

PAQUETE = paquete_frs()
URS = PAQUETE["urs"]
TANDAS = ta.particionar(PAQUETE)


def items_escenario(salidas=("T01", "T02", "T03", "T04"), orden_de_llegada=None):
    """Los items canonicos que acepta la verificacion para las tandas del escenario, con id de fila y orden como los del almacen."""
    out, n = [], 0
    for k in orden_de_llegada or salidas:
        t = next(x for x in TANDAS if x["id"] == k)
        for orden, it in enumerate(mod.verificar(salida_frs(k), t, PAQUETE)["items"]):
            n += 1
            out.append({**it, "id": f"fila{n}", "orden": orden, "estado": "aceptado"})
    return out


def por_texto(items, trozo):
    return next(i for i in items if trozo in i["texto"])


# ── T6: herencia ─────────────────────────────────────────────────────────────

def test_herencia_toma_la_criticidad_mas_alta_y_M_si_algun_urs_es_M():
    assert dfr.heredar(["URS-001", "URS-002"], URS) == {"tipo": "M", "criticidad": "CRITICO"}
    assert dfr.heredar(["URS-003"], URS) == {"tipo": "D", "criticidad": "MEDIO"}
    assert dfr.heredar(["URS-003", "URS-002"], URS) == {"tipo": "M", "criticidad": "ALTO"}
    assert dfr.heredar(["URS-NF-002", "URS-003"], URS) == {"tipo": "M", "criticidad": "ALTO"}


def test_herencia_sin_dato_lanza():
    with pytest.raises(dfr.ErrorDocumento) as e:
        dfr.heredar(["URS-001", "URS-099"], URS)
    assert e.value.razon == "urs_inexistente" and "URS-099" not in str(e.value)
    for vacio in ([], None):
        with pytest.raises(dfr.ErrorDocumento) as e:
            dfr.heredar(vacio, URS)
        assert e.value.razon == "herencia_sin_dato"
    with pytest.raises(dfr.ErrorDocumento):
        dfr.heredar(["URS-004"], URS)          # fuera de alcance: no esta en los requisitos


# ── T6: numeracion ───────────────────────────────────────────────────────────

def test_numera_desde_nextid_sin_saltos_ni_choques():
    items = items_escenario()
    ids = dfr.numerar(items, URS, inventario())
    assert sorted(ids.values()) == ["FRS-001", "FRS-002", "FRS-003", "FRS-004", "FRS-005", "FRS-IF-001"]
    assert ids[por_texto(items, "registro de cada muestra")["id"]] == "FRS-001"
    assert ids[por_texto(items, "baja de una muestra")["id"]] == "FRS-002"
    assert ids[por_texto(items, "bloqueo de la cuenta")["id"]] == "FRS-003"
    assert ids[por_texto(items, "conservación del registro")["id"]] == "FRS-004"
    assert ids[por_texto(items, "respuesta de cada consulta")["id"]] == "FRS-005"
    assert ids[por_texto(items, "envío del aviso")["id"]] == "FRS-IF-001"
    ids2 = dfr.numerar(items, URS, inventario(nf=10), ocupados={"FRS-011", "FRS-IF-002"})
    assert sorted(v for v in ids2.values() if not v.startswith("FRS-IF")) == ["FRS-010", "FRS-012", "FRS-013", "FRS-014", "FRS-015"]
    assert ids2[por_texto(items, "envío del aviso")["id"]] == "FRS-IF-001"
    assert sorted(dfr.numerar(items, URS, inventario(if_=2), ocupados={"FRS-IF-002"}).values())[-1] == "FRS-IF-003"


def test_el_orden_sigue_los_grupos_del_urs_no_el_orden_de_llegada():
    llegada = items_escenario(orden_de_llegada=("T02", "T01", "T04", "T03"))
    ids = dfr.numerar(llegada, URS, inventario())
    esperado = dfr.numerar(items_escenario(), URS, inventario())
    por_trozo = lambda m, items, t: m[por_texto(items, t)["id"]]      # noqa: E731
    for trozo in ("registro de cada muestra", "baja de una muestra", "bloqueo de la cuenta", "conservación del registro", "respuesta de cada consulta",
                  "envío del aviso"):
        assert por_trozo(ids, llegada, trozo) == por_trozo(esperado, items_escenario(), trozo)


def test_dentro_del_grupo_manda_la_tanda_y_el_orden():
    a = {"id": "a", "clase": "funcional", "grupo": "Accesos", "tanda": "T05", "orden": 0, "texto": "x" * 20}
    b = {"id": "b", "clase": "funcional", "grupo": "Accesos", "tanda": "T02", "orden": 3, "texto": "y" * 20}
    c = {"id": "c", "clase": "funcional", "grupo": "Accesos", "tanda": "T02", "orden": 1, "texto": "z" * 20}
    assert dfr.numerar([a, b, c], URS, inventario()) == {"c": "FRS-001", "b": "FRS-002", "a": "FRS-003"}


def test_desempeno_y_error_no_llevan_id():
    items = items_escenario() + [{"id": "e1", "clase": "error", "grupo": "Errores y excepciones", "tanda": "T01", "orden": 9, "texto": "x" * 20}]
    ids = dfr.numerar(items, URS, inventario())
    assert "e1" not in ids and por_texto(items, "menor a 2 segundos")["id"] not in ids and len(ids) == 6


def test_inventario_invalido():
    items = items_escenario()
    for malo in ({"FRS": {"nextId": "URS-001"}, "FRS-IF": {"nextId": "FRS-IF-001"}}, {"FRS-IF": {"nextId": "FRS-IF-001"}},
                 {"FRS": {"nextId": "FRS-001"}, "FRS-IF": {"nextId": "FRS-001"}}, {"FRS": {"nextId": "FRS-001"}}, None):
        with pytest.raises(dfr.ErrorDocumento) as e:
            dfr.numerar(items, URS, malo)
        assert e.value.razon == "inventario_invalido"
    solo_func = [i for i in items if i["clase"] == "funcional"]
    assert dfr.numerar(solo_func, URS, {"FRS": {"nextId": "FRS-001"}})        # sin interfaces no pide el nextId de FRS-IF


# ── T6: filas ────────────────────────────────────────────────────────────────

def test_las_filas_son_de_cinco_celdas_y_con_los_colores_exactos():
    f = dfr.fila_requisito("FRS-001", ["URS-001", "URS-002"], "El sistema implementará Registro de cada muestra", "M", "CRITICO")
    assert len(f) == 5
    assert f[0] == {"text": "FRS-001", "bold": True, "color": "#1F3C56"}
    assert f[1] == {"text": "URS-001 | URS-002", "italics": True, "fontSize": 8}
    assert f[2] == "registro de cada muestra"
    assert f[3] == {"text": "M", "bold": True, "alignment": "center", "color": "#1F3C56"}
    assert f[4] == {"text": "CRÍTICO", "bold": True, "alignment": "center", "color": "#C0392B"}
    assert dfr.fila_requisito("FRS-002", ["URS-003"], "Bloqueo de la cuenta", "D", "ALTO")[4]["color"] == "#E67E22"
    assert dfr.fila_requisito("FRS-002", ["URS-003"], "Bloqueo de la cuenta", "D", "MEDIO")[4] == {
        "text": "MEDIO", "bold": True, "alignment": "center", "color": "#717D8A"}
    assert dfr.fila_requisito("FRS-002", ["URS-003"], "El sistema debe bloquear la cuenta", "D", "MEDIO")[3]["color"] == "#717D8A"
    assert dfr.fila_requisito("FRS-002", ["URS-003"], "x" * 20, "D", "MEDIO")[2] == "x" * 20


def test_la_fila_de_interfaz_con_protocolo_y_sin_el():
    f = dfr.fila_interfaz("FRS-IF-001", ["URS-002"], "Envío del aviso al otro sistema", "REST", "ALTO")
    assert len(f) == 5 and f[3] == {"text": "REST", "fontSize": 9} and f[2] == "envío del aviso al otro sistema"
    assert f[0] == {"text": "FRS-IF-001", "bold": True, "color": "#1F3C56"}


def test_la_fila_de_interfaz_sin_protocolo_dice_a_definir():
    for vacio in ("", "  ", None):
        assert dfr.fila_interfaz("FRS-IF-001", ["URS-002"], "envío del aviso", vacio, "ALTO")[3] == {"text": "A definir", "fontSize": 9}
