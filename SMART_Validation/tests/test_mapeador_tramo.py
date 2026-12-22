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


# ── B5: proponer, quitar y vista previa ────────────────────────────────────────────────────────────────────────
def quitar(m, d, h, *, enganches, extremos=True, **kw):
    t = mt.calcular(m, d, h, extremos)
    return mt.quitar(m, t, enganches=enganches, rev_base=3, usuario="ana", ahora=5.0, **kw)


def eng(*items):
    return [{"desde": d, "etiqueta": e, "hacia": h} for d, e, h in items]


def test_tramo_lineal_con_un_enganche_unico_deja_el_mapa_sin_huecos_nuevos():
    m = linea(8)
    t = mt.calcular(m, "P3", "P5")
    prop = mt.proponer(m, t)
    assert prop == {"candidatos": ["P6"], "unico": True, "propuestos": [{"desde": "P2", "etiqueta": None, "hacia": "P6"}]}
    n, info = mt.quitar(m, t, enganches=prop["propuestos"], rev_base=3, usuario="ana", ahora=5.0)
    assert [p["id"] for p in n["pasos"]] == ["P1", "P2", "P6", "P7", "P8"]
    assert {(c["desde"], c["hasta"]) for c in n["conexiones"]} == {("P1", "P2"), ("P2", "P6"), ("P6", "P7"), ("P7", "P8")}
    assert info["huecos_nuevos"] == [] and info["retirados"] == ["P3", "P4", "P5"] and info["omitidos"] == 0
    assert mm.valido(n) and not mm.incoherencias(n)


def test_varios_candidatos_exigen_eleccion_por_entrada():
    m = mapa_ramas()
    t = mt.calcular(m, "P3", "P5")
    prop = mt.proponer(m, t)
    assert prop["candidatos"] == ["P6", "P7"] and prop["unico"] is False and prop["propuestos"] == []


def test_entrada_sin_enganche_explicito_es_422():
    m = mapa_ramas()
    t = mt.calcular(m, "P3", "P5")
    with pytest.raises(mt.ErrorTramo) as e:
        mt.quitar(m, t, enganches=eng(("P2", None, "P6")), rev_base=1, usuario="u", ahora=1.0)      # falta la entrada P8->P4
    assert e.value.razon == "enganche_faltante"
    with pytest.raises(mt.ErrorTramo) as e:
        mt.quitar(m, t, enganches=eng(("P2", None, "P6"), ("P8", None, "P1")), rev_base=1, usuario="u", ahora=1.0)   # P1 no es candidato
    assert e.value.razon == "enganche_invalido"
    with pytest.raises(mt.ErrorTramo) as e:
        mt.quitar(m, t, enganches=eng(("P2", None, "P6"), ("P8", None, "P4")), rev_base=1, usuario="u", ahora=1.0)   # destino dentro del tramo
    assert e.value.razon == "enganche_invalido"
    with pytest.raises(mt.ErrorTramo) as e:
        mt.quitar(m, t, enganches=eng(("P2", None, "P6"), ("P8", None, "P6"), ("P2", None, "P7")), rev_base=1, usuario="u", ahora=1.0)
    assert e.value.razon == "enganche_invalido"                       # entrada duplicada o inexistente


def test_salida_de_decision_enganchada_conserva_su_etiqueta():
    m = mk(6, [("P1", "P2"), ("P3", "P5"), ("P4", "P5"), ("P5", "P6")], decisiones={"P2": [("si", "P3"), ("no", "P4")]}, fines=("P6",))
    t = mt.calcular(m, "P3", "P3")
    n, _ = mt.quitar(m, t, enganches=eng(("P2", "si", "P5")), rev_base=1, usuario="u", ahora=1.0)
    assert [(s["etiqueta"], s["destino"]) for s in mm.buscar(n, "P2")["decision"]["salidas"]] == [("si", "P5"), ("no", "P4")]
    assert mm.buscar(n, "P2")["estado"] == "confirmado"               # enganche aprobado: sigue confirmado


def test_tramo_que_parte_el_mapa_deja_huecos_visibles_bloqueantes():
    # P1->P2->P3(fin), P2 -> P4 -> P5 -> P6(fin): quitar P2 sin enganche deja todo lo de adelante sin llegada
    m = mk(6, [("P1", "P2"), ("P2", "P4"), ("P4", "P5"), ("P5", "P6")], decisiones={}, fines=("P6",))
    t = mt.calcular(m, "P2", "P2")
    n, info = mt.quitar(m, t, enganches=eng(("P1", None, None)), rev_base=1, usuario="u", ahora=1.0)
    tipos = {(h["tipo"], h["paso"]) for h in mm.huecos(n) if h["bloqueante"]}
    assert ("sin_salida", "P1") in tipos and ("inalcanzable", "P4") in tipos
    assert info["huecos_nuevos"] and mm.buscar(n, "P1")["estado"] == "borrador"       # sin enganche: se reabre
    vp = mt.vista_previa(m, t, enganches=eng(("P1", None, None)))
    assert any(x for x in vp["despues"]["huecos"] if x["tipo"] == "inalcanzable") and vp["despues"]["nuevos"]


def test_tramo_con_el_unico_inicio_exige_nuevo_inicio():
    m = linea(5)
    t = mt.calcular(m, "P1", "P2")
    with pytest.raises(mt.ErrorTramo) as e:
        mt.quitar(m, t, enganches=[], rev_base=1, usuario="u", ahora=1.0)
    assert e.value.razon == "inicio_requerido"
    with pytest.raises(mt.ErrorTramo) as e:
        mt.quitar(m, t, enganches=[], nuevo_inicio="P2", rev_base=1, usuario="u", ahora=1.0)   # esta dentro del tramo
    assert e.value.razon == "inicio_requerido"
    n, _ = mt.quitar(m, t, enganches=[], nuevo_inicio="P3", rev_base=1, usuario="u", ahora=1.0)
    assert n["inicio"] == "P3" and not mm.incoherencias(n)


def test_tramo_con_el_unico_fin_exige_nuevo_fin_y_valida_candidato():
    m = linea(5)
    t = mt.calcular(m, "P4", "P5")
    with pytest.raises(mt.ErrorTramo) as e:
        mt.quitar(m, t, enganches=eng(("P3", None, None)), rev_base=1, usuario="u", ahora=1.0)
    assert e.value.razon == "fin_requerido"
    m2 = mk(6, [("P1", "P2"), ("P2", "P3"), ("P3", "P4"), ("P4", "P5")], decisiones={"P3": [("a", "P4"), ("b", "P6")]}, fines=("P5",))
    m2["conexiones"] = [c for c in m2["conexiones"] if c["desde"] != "P3"]
    t2 = mt.calcular(m2, "P4", "P5")
    with pytest.raises(mt.ErrorTramo) as e:
        mt.quitar(m2, t2, enganches=eng(("P3", "a", None)), nuevo_fin="P3", rev_base=1, usuario="u", ahora=1.0)   # es decision
    assert e.value.razon == "fin_requerido"
    n, _ = mt.quitar(m2, t2, enganches=eng(("P3", "a", None)), nuevo_fin="P6", rev_base=1, usuario="u", ahora=1.0)
    assert mm.buscar(n, "P6")["fin"] is True and mm.buscar(n, "P6")["estado"] == "borrador"


def test_tramo_que_cubre_todo():
    m = linea(3)
    t = mt.calcular(m, "P1", "P3")
    n, info = mt.quitar(m, t, enganches=[], rev_base=1, usuario="u", ahora=1.0)
    assert n["pasos"] == [] and n["inicio"] is None and n["conexiones"] == [] and len(n["retirados"]) == 3 and mm.valido(n)


def test_pasos_de_afuera_con_enganche_quedan_confirmados_y_los_sin_enganche_se_reabren():
    m = mapa_ramas()
    t = mt.calcular(m, "P3", "P5")
    n, info = mt.quitar(m, t, enganches=eng(("P2", None, "P6"), ("P8", None, None)), rev_base=1, usuario="u", ahora=1.0)
    assert mm.buscar(n, "P2")["estado"] == "confirmado" and mm.buscar(n, "P8")["estado"] == "borrador"
    assert info["reabiertos"] == ["P8"]
    assert mm.buscar(n, "P1")["estado"] == "confirmado"


def test_retirados_llevan_motivo_rev_base_y_huella_y_ningun_texto():
    m = linea(6)
    n, _ = quitar(m, "P2", "P3", enganches=eng(("P1", None, "P4")))
    assert [(r["id"], r["motivo"], r["rev_base"]) for r in n["retirados"]] == [("P2", "quitado", 3), ("P3", "quitado", 3)]
    assert all(len(r["huella"]) == 64 and "Paso" not in str(r) for r in n["retirados"])


def test_ids_no_se_reusan_despues_de_quitar_el_tramo():
    m = linea(6)
    n, _ = quitar(m, "P4", "P6", enganches=eng(("P3", None, None)), nuevo_fin="P3")
    n2, r = mm.aplicar_operaciones(n, [{"op": "agregar_paso", "valor": "Nuevo"}], autoridad="persona")
    assert r["aplicadas"] == 1 and n2["pasos"][-1]["id"] == "P7"


def test_sugerencias_y_pregunta_abierta_sobre_pasos_retirados_se_limpian():
    m = linea(6)
    m["pregunta_abierta"] = {"texto": "¿Quién?", "sobre_paso": "P3", "campo": "quien", "opciones": []}
    m["sugerencias"] = [{"id": "S1", "paso": "P3", "tipo": "quien", "op": {"op": "modificar_paso", "paso": "P3"}},
                        {"id": "S2", "paso": "P1", "tipo": "quien", "op": {"op": "conectar", "paso": "P1", "hasta": "P4"}},
                        {"id": "S3", "paso": "P1", "tipo": "quien", "op": {"op": "modificar_paso", "paso": "P1"}}]
    n, _ = quitar(m, "P3", "P4", enganches=eng(("P2", None, "P5")))
    assert n["pregunta_abierta"] is None and [s["id"] for s in n["sugerencias"]] == ["S3"]


def test_vista_previa_no_modifica_el_mapa_y_coincide_con_lo_que_aplica_quitar():
    import random
    rnd = random.Random(2026)
    for _ in range(20):
        n = rnd.randint(6, 12)
        conex = [(f"P{i}", f"P{i + 1}") for i in range(1, n)]
        extra = [(f"P{rnd.randint(1, n - 2)}", f"P{rnd.randint(3, n)}") for _ in range(rnd.randint(0, 3))]
        m = mk(n, sorted(set(conex + [e for e in extra if e[0] != e[1] and e not in conex])), fines=(f"P{n}",))
        # P1 sale a dos destinos como maximo: el generador respeta el tope de salidas simples
        d = rnd.randint(2, n - 3)
        h = rnd.randint(d, n - 2)
        t = mt.calcular(m, f"P{d}", f"P{h}")
        prop = mt.proponer(m, t)
        elegidos = [{"desde": d, "etiqueta": et, "hacia": (prop["candidatos"][0] if prop["candidatos"] else None)} for d, et in mt._claves(t)]
        antes = copy.deepcopy(m)
        vp = mt.vista_previa(m, t, enganches=elegidos)
        assert m == antes
        res, info = mt.quitar(m, t, enganches=elegidos, rev_base=1, usuario="u", ahora=1.0)
        assert vp["despues"]["pasos"] == len(res["pasos"])
        assert [x["id"] for x in vp["despues"]["huecos"]] == [x["id"] for x in mm.huecos(res)]
        assert vp["despues"]["nuevos"] == info["huecos_nuevos"]


def test_ningun_paso_confirmado_que_tenia_salida_se_queda_sin_salida_aunque_se_omita_un_enganche():
    """Propiedad sobre mapas al azar (semilla fija): tras quitar un tramo, un paso que tenia salida y sigue confirmado, sigue teniendo salida
    (o es final o decision). Los enganches omitidos (consigo mismo, repetido, lleno) no rompen esto."""
    import random
    azar, vistos, omitidos = random.Random(5), 0, 0
    for _ in range(6000):
        n = azar.randint(3, 7)
        ids = [f"P{i}" for i in range(1, n + 1)]
        conex = set()
        for _k in range(azar.randint(n - 1, n + 3)):
            a, b = azar.sample(ids, 2)
            conex.add((a, b))
        salidas = {}
        for a, b in conex:
            salidas.setdefault(a, []).append(b)
        if any(len(v) > 3 for v in salidas.values()):
            continue
        fines = tuple(f for f in azar.sample(ids, azar.randint(0, 2)) if f not in salidas)
        m = mk(n, sorted(conex), fines=fines)
        d, h = azar.sample(ids, 2)
        try:
            t = mt.calcular(m, d, h, True)
        except mt.ErrorTramo:
            continue
        cand = mt.proponer(m, t)["candidatos"] + [None]
        en = [{"desde": x, "etiqueta": e, "hacia": azar.choice(cand)} for x, e in mt._claves(t)]
        try:
            nn, info = mt.quitar(m, t, enganches=en, nuevo_inicio=azar.choice(ids), nuevo_fin=azar.choice(ids), rev_base=1, usuario="u", ahora=1.0)
        except mt.ErrorTramo:
            continue
        vistos += 1
        omitidos += info["omitidos"] > 0
        antes, ahora = {c["desde"] for c in m["conexiones"]}, {c["desde"] for c in nn["conexiones"]}
        for p in nn["pasos"]:
            assert not (p["estado"] == "confirmado" and not p["fin"] and not p["decision"] and p["id"] in antes and p["id"] not in ahora), (conex, d, h, en)
    assert vistos > 1000 and omitidos > 20       # la propiedad se ejercito, incluidos los enganches omitidos
