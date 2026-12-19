"""Redactor de URS, T2: particion en tandas y regla «un item, una tanda». Funcion pura; datos inventados."""
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import redactor_urs_tandas as ta  # noqa: E402


def it(ref, modulo="Muestras", decision="usa", tipo="funciones", detalle="Detalle corto."):
    return {"ref": ref, "clave": ref.split(":")[1], "tipo": tipo, "modulo": modulo, "nombre": "Nombre " + ref, "detalle": detalle,
            "citas": [], "seccion": "", "pagina": 1, "decision": decision, "motivo": None}


def paso(pid, funciones=(), fuera=False):
    return {"id": pid, "orden": 1, "proceso": "Hacer " + pid, "quien": "Analista", "donde": "LIMS", "fuera_sistema": fuera,
            "dato": None, "dato_accion": None, "decision": None, "siguientes": [], "es_inicio": False, "es_fin": False,
            "funciones": list(funciones)}


def paquete(items, pasos=(), declaraciones=None, ficha=None, gaps=()):
    return {"mapa": {"rev": 1, "pasos": list(pasos)},
            "documentos": [{"documento_id": "d" * 32, "codigo": "MAN-1", "sigla": "MAN", "levantamiento_id": "l" * 32,
                            "items": list(items), "declaraciones": declaraciones or {}}],
            "hlra": {"funciones": [], "gaps": list(gaps)}, "vp": None, "ficha": ficha or {}, "gamp": "4", "sin_decidir": 0}


def t_modulo(tandas, grupo):
    return next(t for t in tandas if t["clase"] == "funcional" and t["grupo"] == grupo)


def t_nf(tandas):
    return next(t for t in tandas if t["clase"] == "no_funcional")


PAQUETE_CON_DECLARACION_Y_MODULO = paquete(
    [it("d1:aaaa"), it("d1:bbbb", modulo="Sin módulo"), it("d1:cccc", modulo="Accesos")],
    pasos=[paso("P1", ["d1:aaaa"]), paso("P2")],
    declaraciones={"registro_auditoria": ["d1:aaaa", "d1:bbbb"]}, ficha={"ia": {"incluye_ia": "no"}})


def test_cada_item_y_cada_paso_en_una_sola_tanda():
    t = ta.particionar(PAQUETE_CON_DECLARACION_Y_MODULO)
    ta.verificar_particion(t, PAQUETE_CON_DECLARACION_Y_MODULO)
    todas = [r for x in t for r in x["items"]]
    assert len(todas) == len(set(todas)) == 3 and "d1:aaaa" in t_modulo(t, "Muestras")["items"]
    assert "d1:aaaa" not in t_nf(t)["items"] and "d1:bbbb" in t_nf(t)["items"]       # sin módulo y declarado: va a la NF
    pasos = [p for x in t for p in x["pasos"]]
    assert len(pasos) == len(set(pasos)) == 2
    assert "P1" in t_modulo(t, "Muestras")["pasos"] and "P2" in next(x for x in t if x["clase"] == "mapa")["pasos"]
    assert [x["id"] for x in t] == [f"T{n:02d}" for n in range(1, len(t) + 1)]


def test_un_paso_con_funciones_de_dos_modulos_va_a_la_primera():
    p = paquete([it("d1:aaaa"), it("d1:bbbb", modulo="Accesos")], pasos=[paso("P3", ["d1:aaaa", "d1:bbbb"])])
    t = ta.particionar(p)
    assert "P3" in t_modulo(t, "Muestras")["pasos"] and "P3" not in t_modulo(t, "Accesos")["pasos"]


def test_pasos_fuera_del_sistema_no_van_a_ninguna_tanda():
    p = paquete([it("d1:aaaa")], pasos=[paso("P9", fuera=True), paso("P1", ["d1:aaaa"])])
    assert "P9" not in [x for t in ta.particionar(p) for x in t["pasos"]]


def test_no_usa_y_sin_decidir_no_se_mandan():
    p = paquete([it("d1:usa1"), it("d1:usa2", modulo="Otro"), it("d1:no", decision="no_usa"), it("d1:inc", decision="incorrecto"),
                 it("d1:sd", decision="sin_decidir")])
    refs = {r for x in ta.particionar(p) for r in x["items"]}
    assert refs == {"d1:usa1", "d1:usa2"}
    ta.verificar_particion(ta.particionar(p), p)


def test_sin_modulo_y_no_declarado_va_a_otras_funciones():
    t = ta.particionar(paquete([it("d1:aaaa", modulo="Sin módulo")]))
    assert t_modulo(t, "Otras funciones")["items"] == ["d1:aaaa"] and not [x for x in t if x["clase"] == "no_funcional"]


def test_nf_solo_si_hay_ficha_gaps_o_items_declarados():
    base = [it("d1:aaaa")]
    assert not [x for x in ta.particionar(paquete(base)) if x["clase"] == "no_funcional"]
    assert [x for x in ta.particionar(paquete(base, ficha={"roles_usuarios": [{"rol": "x"}]})) if x["clase"] == "no_funcional"]
    assert [x for x in ta.particionar(paquete(base, gaps=[{"id": "GAP-001"}])) if x["clase"] == "no_funcional"]


def test_modulo_grande_se_parte_sin_repetir():
    items = [it(f"d1:m{n:03d}", detalle="x" * 600) for n in range(80)]
    pasos = [paso("P1", ["d1:m079"])]
    p = paquete(items, pasos=pasos)
    t = ta.particionar(p)
    partes = [x for x in t if x["grupo"] == "Muestras"]
    assert len(partes) >= 2 and sum(len(x["items"]) for x in partes) == 80
    assert all(x["id"] != y["id"] for x in partes for y in partes if x is not y)
    assert "P1" in partes[-1]["pasos"]                       # el paso sigue a su funcion
    ta.verificar_particion(t, p)


def test_existentes_solo_los_del_mismo_grupo():
    p = paquete([it("d1:aaaa")], ficha={"ia": {"incluye_ia": "no"}})
    t = ta.particionar(p, existentes=[{"id": "URS-001", "grupo": "Muestras", "texto": "x"},
                                      {"id": "URS-002", "grupo": "Otro", "texto": "y"},
                                      {"id": "URS-NF-001", "grupo": "Seguridad", "texto": "z"}])
    assert t_modulo(t, "Muestras")["existentes"] == [{"id": "URS-001", "texto": "x"}]
    assert t_nf(t)["existentes"] == [{"id": "URS-NF-001", "texto": "z"}]


def test_particion_con_repetidos_se_rechaza():
    p = paquete([it("d1:a")])
    with pytest.raises(ValueError, match="item_repetido"):
        ta.verificar_particion([{"id": "T01", "items": ["d1:a"], "pasos": []}, {"id": "T02", "items": ["d1:a"], "pasos": []}], p)
    with pytest.raises(ValueError, match="paso_repetido"):
        ta.verificar_particion([{"id": "T01", "items": ["d1:a"], "pasos": ["P1"]}, {"id": "T02", "items": [], "pasos": ["P1"]}], p)
    with pytest.raises(ValueError, match="item_perdido"):
        ta.verificar_particion([{"id": "T01", "items": [], "pasos": []}], p)


def test_refs_de_tanda():
    assert ta.refs_de_tanda({"items": ["a", "b"]}) == frozenset({"a", "b"})


def test_particion_estable_ante_la_misma_entrada():
    assert ta.particionar(PAQUETE_CON_DECLARACION_Y_MODULO) == ta.particionar(PAQUETE_CON_DECLARACION_Y_MODULO)


def test_tanda_de_mapa_grande_se_parte_y_el_grupo_visible_es_pasos_del_proceso():
    pasos = [{**paso(f"P{n}"), "proceso": "x" * 900} for n in range(1, 60)]
    p = paquete([it("d1:aaaa")], pasos=pasos)
    t = ta.particionar(p)
    mapa = [x for x in t if x["clase"] == "mapa"]
    assert len(mapa) >= 2 and {x["grupo"] for x in mapa} == {"Pasos del proceso"} == {ta.GRUPO_MAPA}
    assert sorted(q for x in mapa for q in x["pasos"]) == sorted(f"P{n}" for n in range(1, 60))
    ta.verificar_particion(t, p)


def test_tanda_no_funcional_grande_se_parte_sin_repetir_items():
    items = [it(f"d1:n{n:03d}", modulo="Sin módulo", detalle="x" * 600) for n in range(80)]
    p = paquete(items, declaraciones={"registro_auditoria": [i["ref"] for i in items]}, ficha={"ia": {"incluye_ia": "no"}})
    t = ta.particionar(p)
    nfs = [x for x in t if x["clase"] == "no_funcional"]
    assert len(nfs) >= 2 and sorted(r for x in nfs for r in x["items"]) == sorted(i["ref"] for i in items)
    ta.verificar_particion(t, p)


def test_un_paso_perdido_se_detecta():
    p = paquete([it("d1:aaaa")], pasos=[paso("P1", ["d1:aaaa"]), paso("P2"), paso("P3", fuera=True)])
    t = ta.particionar(p)
    ta.verificar_particion(t, p)
    for x in t:
        x["pasos"] = [q for q in x["pasos"] if q != "P2"]
    with pytest.raises(ValueError, match="paso_perdido"):
        ta.verificar_particion(t, p)
