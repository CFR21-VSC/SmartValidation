"""Huella de contenido de un paso (E1b / B2): estable, sin texto, y que no cambia por reconfirmar o por el origen."""
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentes import mapeador_modelo as mm, mapeador_contrato as mc
from agentes.mapeador_huella import huella_paso
from test_mapeador_modelo import mapa_basico, op, aplicar


def _paso():
    m = mapa_basico()
    m, _ = mm.aplicar_operaciones(m, [
        {"op": "modificar_paso", "paso": "P1", "campo": "quien", "valor": "Recepción"},
        {"op": "modificar_paso", "paso": "P1", "campo": "dato", "valor": "Muestra", "accion_dato": "crea"}], autoridad="persona")
    return mm.buscar(m, "P1")


def test_misma_huella_tras_reconfirmar_y_tras_cambiar_el_origen():
    p = _paso()
    h = huella_paso(p)
    q = copy.deepcopy(p)
    q["estado"], q["confirmado_por"], q["confirmado_en"] = "confirmado", "ana", 5.0
    q["quien"]["o"]["t"] = "propuesto"
    assert huella_paso(q) == h and len(h) == 64


def test_cambia_con_el_contenido():
    p = _paso()
    h = huella_paso(p)
    for tocar in (lambda x: x["quien"].update(v="Calidad"), lambda x: x["dato"].update(accion="sale"),
                  lambda x: x["funciones"].append({"id": "F-01", "o": {}}),
                  lambda x: x.update(decision={"pregunta": {"v": "¿ok?"}, "salidas": [{"etiqueta": "si", "destino": "P2"}, {"etiqueta": "no", "destino": "P3"}]})):
        q = copy.deepcopy(p)
        tocar(q)
        assert huella_paso(q) != h
    a = copy.deepcopy(p)
    a["decision"] = {"pregunta": {"v": "¿ok?"}, "salidas": [{"etiqueta": "si", "destino": "P2"}, {"etiqueta": "no", "destino": "P3"}]}
    b = copy.deepcopy(a)
    b["decision"]["salidas"][1]["destino"] = "P4"
    assert huella_paso(a) != huella_paso(b)


def test_estable_entre_ejecuciones_y_mayusculas_y_tildes():
    p = _paso()
    assert huella_paso(p) == huella_paso(copy.deepcopy(p))
    q = copy.deepcopy(p)
    q["quien"]["v"] = "RECEPCION"
    assert huella_paso(q) == huella_paso(p)


def test_contrato_trae_retirados_y_lo_demas_igual():
    m = mapa_basico()
    c = mc.para_agentes(m, 3, None)
    assert c["retirados"] == []
    m2, _ = mm.aplicar_operaciones(m, [{"op": "quitar_paso", "paso": "P3"}], autoridad="persona", rev_base=3)
    c2 = mc.para_agentes(m2, 4, None)
    assert [r["id"] for r in c2["retirados"]] == ["P3"] and set(c2["retirados"][0]) == {"id", "motivo", "rev_base", "huella", "reemplazado_por"}
    sin = {k: v for k, v in c.items() if k != "retirados"}
    assert set(sin) == set(c) - {"retirados"}
