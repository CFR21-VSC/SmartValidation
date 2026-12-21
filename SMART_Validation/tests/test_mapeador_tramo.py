"""Quitar un tramo del mapa (E1b): calculo, enganches, inicio/fin, huecos y retirados. Funciones puras, datos inventados."""
import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentes import mapeador_modelo as mm
from agentes import mapeador_tramo as mt


def mk(n, conex=(), decisiones=None, fines=(), inicio="P1", confirmados=True):
    """Mapa de n pasos P1..Pn. conex: [(desde, hasta)]; decisiones: {id: [(etiqueta, destino)]}; fines: ids finales."""
    m = mm.mapa_vacio()
    o = mm.origen("persona", confirmado=True)
    for i in range(1, n + 1):
        p = mm.paso_nuevo(f"P{i}", f"Paso {i}", o)
        p["quien"] = {"v": "Calidad", "o": o}
        p["donde"] = {"v": "LIMS", "o": o, "fuera": False}
        p["dato"] = {"v": "Dato", "o": o, "accion": "crea"}
        if confirmados:
            p["estado"], p["confirmado_por"], p["confirmado_en"] = "confirmado", "ana", 1.0
        p["fin"] = f"P{i}" in fines
        m["pasos"].append(p)
    m["sig_id"] = n + 1
    m["inicio"] = inicio
    m["conexiones"] = [{"desde": d, "hasta": h, "o": copy.deepcopy(o)} for d, h in conex]
    for pid, sal in (decisiones or {}).items():
        mm.buscar(m, pid)["decision"] = {"pregunta": {"v": "¿Cumple?", "o": o},
                                         "salidas": [{"etiqueta": e, "destino": d, "o": copy.deepcopy(o)} for e, d in sal]}
    return m


def linea(n):
    return mk(n, [(f"P{i}", f"P{i + 1}") for i in range(1, n)], fines=(f"P{n}",))


def test_tramo_lineal_con_y_sin_extremos():
    m = linea(8)
    t = mt.calcular(m, "P3", "P5")
    assert t["pasos"] == ["P3", "P4", "P5"] and t["extremos"] == {"desde": "P3", "hasta": "P5", "incluidos": True}
    assert t["entradas"] == [{"desde": "P2", "hacia": "P3", "etiqueta": None}]
    assert t["salidas"] == [{"desde": "P5", "hacia": "P6", "etiqueta": None}]
    assert not t["contiene_inicio"] and not t["contiene_fin"] and not t["contiene_ultimo_fin"]
    s = mt.calcular(m, "P3", "P5", incluye_extremos=False)
    assert s["pasos"] == ["P4"] and s["extremos"]["incluidos"] is False
    assert s["entradas"] == [{"desde": "P3", "hacia": "P4", "etiqueta": None}] and s["salidas"] == [{"desde": "P4", "hacia": "P5", "etiqueta": None}]


def test_desde_igual_a_hasta():
    t = mt.calcular(linea(4), "P2", "P2")
    assert t["pasos"] == ["P2"] and len(t["entradas"]) == 1 and len(t["salidas"]) == 1


def test_sin_camino_y_paso_inexistente():
    m = linea(5)
    with pytest.raises(mt.ErrorTramo) as e:
        mt.calcular(m, "P4", "P2")
    assert e.value.razon == "sin_camino"
    with pytest.raises(mt.ErrorTramo) as e:
        mt.calcular(m, "P2", "P9")
    assert e.value.razon == "paso_inexistente"


def test_tramo_demasiado_grande():
    m = linea(40)
    assert len(mt.calcular(m, "P1", "P30")["pasos"]) == 30
    with pytest.raises(mt.ErrorTramo) as e:
        mt.calcular(m, "P1", "P31")
    assert e.value.razon == "tramo_demasiado_grande"


def test_tramo_vacio():
    m = linea(5)
    with pytest.raises(mt.ErrorTramo) as e:
        mt.calcular(m, "P2", "P3", incluye_extremos=False)
    assert e.value.razon == "tramo_vacio"
    with pytest.raises(mt.ErrorTramo) as e:
        mt.calcular(m, "P2", "P2", incluye_extremos=False)
    assert e.value.razon == "tramo_vacio"


def mapa_ramas():
    # P1 -> P2 -> P3(decision: si->P4, no->P7) ; P4 -> P5 -> P6(fin) ; P8 -> P4 (entra por el medio) ; P7(fin)
    return mk(8, [("P1", "P2"), ("P2", "P3"), ("P4", "P5"), ("P5", "P6"), ("P8", "P4")], decisiones={"P3": [("si", "P4"), ("no", "P7")]},
              fines=("P6", "P7"))


def test_entradas_por_el_medio_y_salidas_de_decision_se_listan_todas():
    t = mt.calcular(mapa_ramas(), "P3", "P5")
    assert t["pasos"] == ["P3", "P4", "P5"]
    assert {(e["desde"], e["hacia"], e["etiqueta"]) for e in t["entradas"]} == {("P2", "P3", None), ("P8", "P4", None)}
    assert {(s["desde"], s["hacia"], s["etiqueta"]) for s in t["salidas"]} == {("P3", "P7", "no"), ("P5", "P6", None)}


def test_ramas_que_no_llegan_a_hasta_no_son_del_tramo_pero_su_arista_es_salida():
    t = mt.calcular(mapa_ramas(), "P3", "P5")
    assert "P7" not in t["pasos"]
    assert ("P3", "P7", "no") in {(s["desde"], s["hacia"], s["etiqueta"]) for s in t["salidas"]}


def test_mapa_con_ciclo():
    m = mk(5, [("P1", "P2"), ("P2", "P3"), ("P3", "P2"), ("P3", "P4"), ("P4", "P5")], fines=("P5",))
    t = mt.calcular(m, "P2", "P4")
    assert t["pasos"] == ["P2", "P3", "P4"]
    assert mt.calcular(m, "P2", "P2")["pasos"] == ["P2"]                    # un tramo de un paso, no el ciclo


def test_marca_contiene_inicio_y_contiene_ultimo_fin():
    m = linea(4)
    t = mt.calcular(m, "P1", "P4")
    assert t["contiene_inicio"] and t["contiene_fin"] and t["contiene_ultimo_fin"]
    r = mapa_ramas()
    assert not mt.calcular(r, "P3", "P6")["contiene_ultimo_fin"] and mt.calcular(r, "P3", "P6")["contiene_fin"]


def test_calcular_no_modifica_el_mapa():
    m = mapa_ramas()
    antes = copy.deepcopy(m)
    mt.calcular(m, "P3", "P5")
    assert m == antes
