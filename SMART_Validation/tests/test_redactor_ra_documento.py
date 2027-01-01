"""Redactor del RA, T9: armado del documento por codigo. Funcion pura; datos inventados (LIMS Prueba), sin proveedor."""
import copy
import datetime
import importlib
import json
import os
import re
import tempfile

import pytest

from _ra_helper import paquete, urs_doc
from agentes import numeracion_secciones, redactor_base_autoverificar as ab, redactor_ra_calculo as ca, redactor_ra_documento as dra, redactor_ra_tandas as ta


def _p(frs=True):
    p = paquete()
    p["documentos"] = [{"documento_id": "d1", "codigo": "MAN-X-001", "sigla": "MAN", "titulo": "Manual de uso", "version": "1", "levantamiento_id": "l1",
                        "items": [{"ref": "d1:i1", "nombre": "Alta", "detalle": "x", "modulo": "Registro", "decision": "usa", "tipo": "otro",
                                   "seccion": "4.2", "pagina": 3, "citas": []}]}]
    if not frs:
        p["frs"] = {"existe": False, "requisitos": []}
    return p


PAQUETE = _p()
META = {"codigo": "RA-P1", "version": "1.0", "fecha": "Diciembre 2026", "autor": "usuario.prueba", "proceso_owner": "Dueño de Proceso", "package": {}}


def inv(n=1, existing=()):
    return {"RA": {"nextId": f"RA-{n:03d}", "existing": list(existing)}}


def riesgo(fid, urs=("URS-001",), grupo="Registro de muestras", S=3, P=3, D=3, Pres=1, Dres=1, control="Revisa cada alta", mitigacion="",
           origenes=(("manual", "d1:i1"),), confirmado=None, tanda="T01", orden=0, texto=None, estado="aceptado"):
    return {"id": fid, "tanda": tanda, "orden": orden, "estado": estado, "clase": "riesgo", "grupo": grupo,
            "texto": texto or f"Pérdida del registro de la muestra {fid} sin aviso al analista",
            "origenes": [{"tipo": t, "ref": r} for t, r in origenes],
            "campos": {"urs": list(urs), "control": control, "mitigacion": mitigacion, "S_propuesta": S, "P_propuesta": P, "D_propuesta": D,
                       "Pres_propuesta": Pres, "Dres_propuesta": Dres, "respaldo_residual": "ninguno", "fundamento": "Fundamento del caso de prueba",
                       "gap": "", "fc": ""},
            "confirmado": confirmado or {}}


def exclusion(fid, urs=("URS-003",), texto="No tiene efecto sobre el producto ni sobre el registro GxP", grupo="Accesos", marcador=False, estado="aceptado",
              editado=False, tanda="T03"):
    f = {"id": fid, "tanda": tanda, "orden": 0, "estado": estado, "clase": "exclusion", "grupo": grupo, "texto": texto, "origenes": [],
         "campos": {"urs": list(urs), "marcador": marcador}}
    if editado:
        f["editado"] = True
    return f


def escenario():
    return [riesgo("f1", ("URS-001",), "Registro de muestras", 3, 3, 3, 1, 1, orden=0),
            riesgo("f2", ("URS-002",), "Registro de muestras", 4, 2, 2, 2, 2, control="", origenes=(), mitigacion="Doble revisión de cada baja",
                   confirmado={"mitigacion": "aceptada"}, tanda="T02", texto="Baja de una muestra sin motivo registrado en el sistema"),
            riesgo("f3", ("URS-NF-001",), "Auditoría", 5, 1, 2, 1, 2, tanda="T04", texto="Pérdida del registro de auditoría antes del plazo de conservación"),
            exclusion("f4", ("URS-003",))]


def armar(items=None, paquete_=None, inventario=None, **kw):
    return dra.armar(items if items is not None else escenario(), paquete_ or PAQUETE, inventario=inventario or inv(), meta=kw.pop("meta", META), **kw)


def seccion(doc, tipo=None, titulo=None):
    return next(s for s in doc["secciones"] if (tipo is None or s["tipo"] == tipo) and (titulo is None or s.get("titulo") == titulo))


def filas_fmea(doc):
    return [f for f in seccion(doc, "tabla-fmea")["filas"] if "id" in f]


def todo_el_texto(doc):
    return json.dumps(doc, ensure_ascii=False)


# ── ids ──────────────────────────────────────────────────────────────────────

def test_ids_desde_next_id_sin_saltos():
    items = escenario()
    items.append(riesgo("f5", ("URS-003",), "Accesos", 3, 2, 2, 2, 2, tanda="T03", texto="Cuenta que no se bloquea tras los intentos fallidos"))
    ids = dra.numerar(items, inv(10, existing=["RA-012"]), urs=PAQUETE["urs"])
    assert sorted(ids.values()) == ["RA-010", "RA-011", "RA-013", "RA-014"]       # sin el 012 que ya existia; la exclusion no lleva id
    assert "f4" not in ids
    # orden de grupo del URS: Registro (f1, f2), Accesos (f5), Auditoria (f3), aunque lleguen mezclados
    assert [ids[k] for k in ("f1", "f2", "f5", "f3")] == ["RA-010", "RA-011", "RA-013", "RA-014"]
    ids2 = dra.numerar(list(reversed(items)), inv(10, existing=["RA-012"]), urs=PAQUETE["urs"])
    assert ids2 == ids


def test_numerar_sin_urs_ordena_por_tanda():
    ids = dra.numerar(escenario(), inv(1))
    assert ids == {"f1": "RA-001", "f2": "RA-002", "f3": "RA-003"}


def test_inventario_invalido_lanza():
    for malo in ({}, {"RA": {"nextId": "FRS-001"}}, {"RA": {"nextId": "x"}}):
        with pytest.raises(dra.ErrorDocumento) as e:
            dra.numerar(escenario(), malo)
        assert e.value.razon == "item_invalido"


def test_la_repesca_queda_en_su_grupo():
    items = escenario()
    items.append(riesgo("f9", ("URS-001",), "Registro de muestras", 3, 2, 2, 2, 2, tanda="R01", texto="Muestra duplicada con el mismo código único"))
    ids = dra.numerar(items, inv(1), urs=PAQUETE["urs"])
    assert ids["f9"] == "RA-003" and ids["f3"] == "RA-004"        # entra con su grupo, no al final


# ── filas ────────────────────────────────────────────────────────────────────

def test_rr_y_residuales_en_cada_fila():
    doc = armar()["documento"]
    por_id = {f["id"]: f for f in filas_fmea(doc)}
    assert list(por_id) == ["RA-001", "RA-002", "RA-003"]
    f1 = por_id["RA-001"]
    assert (f1["urs"], f1["S"], f1["P"], f1["D"], f1["Pres"], f1["Dres"], f1["RR"]) == ("URS-001", 3, 3, 3, 1, 1, 3)
    assert f1["control"].startswith("Revisa cada alta") and "(fuente: MAN-X-001 v1 §4.2 pág. 3)" in f1["control"]
    assert "mitigacion" not in f1
    f2 = por_id["RA-002"]
    assert (f2["Pres"], f2["Dres"], f2["RR"]) == (2, 2, 16) and f2["mitigacion"] == "Doble revisión de cada baja"
    f3 = por_id["RA-003"]
    assert f3["S"] == 5 and f3["RR"] == 5 * f3["Pres"] * f3["Dres"] and f3["RR"] >= f3["S"]
    for f in por_id.values():
        assert f["RR"] == f["S"] * f["Pres"] * f["Dres"] and f["Pres"] <= f["P"] and f["Dres"] <= f["D"]
        assert all(type(f[k]) is int for k in ("S", "P", "D", "Pres", "Dres", "RR"))


def test_urs_separados_por_barra_y_en_orden_del_urs():
    items = [riesgo("f1", ("URS-002", "URS-001"))]
    f = filas_fmea(armar(items)["documento"])[0]
    assert f["urs"] == "URS-001 | URS-002"


def test_los_valores_salen_del_calculo_no_de_lo_escrito():
    it = riesgo("f1", S=3, P=3, D=3, Pres=1, Dres=1, confirmado={"S": 4, "P": 2, "D": 3, "Pres": 1, "Dres": 2})
    f = filas_fmea(armar([it])["documento"])[0]
    assert (f["S"], f["P"], f["D"], f["Pres"], f["Dres"], f["RR"]) == (4, 2, 3, 1, 2, 8)
    c = ca.calcular(it, PAQUETE)
    assert f["RR"] == c["RR"] and (f["Pres"], f["Dres"]) == (c["Pres"], c["Dres"])


def test_sin_control_citado_el_residual_es_el_inicial():
    it = riesgo("f1", control="", origenes=(), P=3, D=2, Pres=1, Dres=1)
    f = filas_fmea(armar([it])["documento"])[0]
    assert (f["Pres"], f["Dres"]) == (3, 2) and f["control"] == ""


def test_mitigacion_rechazada_no_entra():
    for conf in ({"mitigacion": "rechazada"}, {}):          # rechazada, o propuesta que nadie decidio
        it = riesgo("f1", control="", origenes=(), mitigacion="Doble revisión de cada baja", P=3, D=3, Pres=1, Dres=1, confirmado=conf)
        f = filas_fmea(armar([it])["documento"])[0]
        assert "mitigacion" not in f and (f["Pres"], f["Dres"]) == (3, 3) and f["RR"] == f["S"] * 9
        assert "Doble revisión" not in todo_el_texto(armar([it])["documento"])
    ok = riesgo("f1", control="", origenes=(), mitigacion="Doble revisión de cada baja", confirmado={"mitigacion": "aceptada"})
    f = filas_fmea(armar([ok])["documento"])[0]
    assert f["mitigacion"] == "Doble revisión de cada baja" and (f["Pres"], f["Dres"]) == (1, 2)


def test_la_mitigacion_editada_es_la_que_se_escribe():
    it = riesgo("f1", control="", origenes=(), mitigacion="Doble revisión", confirmado={"mitigacion": "aceptada", "campos": {"mitigacion": "Triple revisión"}})
    assert filas_fmea(armar([it])["documento"])[0]["mitigacion"] == "Triple revisión"


def test_fuente_con_origen_frs_y_mapa():
    it = riesgo("f1", origenes=(("frs", "FRS-001"), ("mapa", "PASO-1")))
    p = _p()
    p["mapa"] = {"pasos": [{"id": "PASO-1"}]}
    c = filas_fmea(armar([it], p)["documento"])[0]["control"]
    assert "FRS-001" in c and "Mapa de procesos" in c


def test_sin_fila_ni_grupo_en_el_orden_del_urs():
    doc = armar()["documento"]
    subs = [f["subheader"] for f in seccion(doc, "tabla-fmea")["filas"] if "subheader" in f]
    n = [n for s, n in numeracion_secciones.secciones_numeradas(doc) if isinstance(s, dict) and s.get("tipo") == "tabla-fmea"][0]
    assert len(subs) == 2 and subs[0].startswith(f"{n}.1 Registro de muestras (URS-001, URS-002)") and subs[1].startswith(f"{n}.2 Auditoría")
    assert n == 4 and "\x00" not in "".join(subs)


# ── exclusiones ──────────────────────────────────────────────────────────────

def test_exclusiones_no_definen_ids():
    doc = armar()["documento"]
    t = seccion(doc, "tabla", "REQUISITOS SIN RIESGO FUNCIONAL")
    assert t["exclusionesRiesgo"] is True and t["columnas"] == ["N.º", "URS", "Motivo"]
    assert t["filas"] == [["1", "URS-003", "No tiene efecto sobre el producto ni sobre el registro GxP"]]
    definidos = [i for i, _c, _k in ab.generico().ids_definidos(doc)]
    assert not any(i.startswith("URS") for i in definidos)


def test_marcador_sin_editar_no_entra():
    marcador = exclusion("f4", ("URS-003",), texto=ta.TEXTO_MARCADOR, marcador=True)
    doc = armar(escenario()[:3] + [marcador])["documento"]
    assert not any(s.get("exclusionesRiesgo") for s in doc["secciones"])
    assert ta.TEXTO_MARCADOR not in todo_el_texto(doc) and "Requisito sin riesgo propuesto" not in todo_el_texto(doc)
    editado = exclusion("f4", ("URS-003",), texto="No altera el producto ni el registro GxP", marcador=True, editado=True)
    doc2 = armar(escenario()[:3] + [editado])["documento"]
    assert seccion(doc2, "tabla", "REQUISITOS SIN RIESGO FUNCIONAL")["filas"][0][1:] == ["URS-003", "No altera el producto ni el registro GxP"]


def test_exclusion_descartada_no_entra_ni_un_riesgo_descartado():
    items = escenario()
    items[3]["estado"] = "descartado"
    items[0]["estado"] = "descartado"
    doc = armar(items)["documento"]
    assert not any(s.get("exclusionesRiesgo") for s in doc["secciones"])
    assert [f["id"] for f in filas_fmea(doc)] == ["RA-001", "RA-002"]


# ── textos fijos ─────────────────────────────────────────────────────────────

def test_aceptacion_dice_rr_8():
    doc = armar()["documento"]
    a = seccion(doc, "aceptacion-riesgo-residual")
    assert "RR ≤ 8" in a["conclusion"] and a["firmas"] == [] and a["rolesPlaceholder"] == ["Process Owner", "Gerente QA"]
    assert "RR ≤ 6" not in todo_el_texto(doc)
    assert any("RA-003" in i for i in a["items"])            # S = 5 nunca baja de MEDIO: se nombra, no se esconde
    limpio = seccion(armar([riesgo("f1")])["documento"], "aceptacion-riesgo-residual")
    assert "RR ≤ 8" in limpio["conclusion"] and any("Ningún riesgo identificado supera RR = 8" in i for i in limpio["items"])


def test_aceptacion_no_afirma_lo_que_no_es_cierto():
    it = riesgo("f1", S=4, P=3, D=3, Pres=3, Dres=3, control="", origenes=())          # RR 36: ALTO
    a = seccion(armar([it])["documento"], "aceptacion-riesgo-residual")
    assert "RA-001" in " ".join([a["conclusion"]] + a["items"]) and not any("Ningún riesgo identificado supera" in i for i in a["items"])
    assert "RR ≤ 8" in a["conclusion"]


def test_alcance_dice_infraestructura_en_el_ira():
    a = seccion(armar()["documento"], "lista-incluido-excluido")
    assert "Riesgos de infraestructura: se evalúan en el IRA." in a["excluido"]
    assert a["subIncluido"].startswith("2.1") and a["subExcluido"].startswith("2.2")


def test_secciones_en_orden_y_encabezado():
    doc = armar()["documento"]
    assert [s["titulo"] for s in doc["secciones"] if s.get("titulo") and s["tipo"] != "subseccion"] == [
        "PROPÓSITO", "ALCANCE", "METODOLOGÍA FMEA", "MATRIZ DE RIESGOS FMEA", "REQUISITOS SIN RIESGO FUNCIONAL", "REQUERIMIENTOS SIN RIESGO ASOCIADO",
        "RESUMEN DE RESULTADOS", "RESUMEN POR ESCALA",
        "ACEPTACIÓN FORMAL DEL RIESGO RESIDUAL", "REFERENCIAS"]
    assert doc["type"] == "RA" and doc["document"]["escalaRiesgo"] == "v2" and doc["document"]["code"] == "RA-P1"
    assert doc["document"]["gampCategory"] == "GAMP 4" and {"Documento base (URS)", "Metodología", "Total riesgos evaluados"} <= set(doc["document"]["extras"])
    assert "LA SEVERIDAD NO PUEDE DISMINUIRSE CON MITIGACIÓN" in seccion(doc, "tabla-fmea")["notaInferior"]
    assert seccion(doc, "escalas-fmea") and "titulo" not in seccion(doc, "escalas-fmea")


def test_escalas_salen_de_la_escala_unica_del_motor():
    e = seccion(armar()["documento"], "escalas-fmea")
    esc = ab.riesgo().ESCALAS["v2"]
    assert [(n["nivel"], n["rango"]) for n in e["niveles"]] == [(n, f"{lo}-{hi}") for n, lo, hi in esc["niveles"]]
    assert [x["valor"] for x in e["escalaS"]] == [1, 2, 3, 4, 5] and [x["valor"] for x in e["escalaP"]] == [1, 2, 3] == [x["valor"] for x in e["escalaD"]]


def test_resumen_por_modulo_cuenta_lo_calculado():
    doc = armar()["documento"]
    t = seccion(doc, "tabla", "RESUMEN DE RESULTADOS")
    assert t["columnas"][0] == "Módulo" and sum(t["widths"]) == 455
    cuerpo = [[c["text"] if isinstance(c, dict) else c for c in f] for f in t["filas"]]
    assert cuerpo[-1][0] == "TOTAL" and cuerpo[-1][1] == "3"
    assert cuerpo[0][1] == "2" and cuerpo[1][1] == "1"
    conclusion = seccion(doc, "caja-conclusion")
    assert conclusion["parrafos"] and all(isinstance(x, str) for x in conclusion["parrafos"])


def test_sin_leyenda_ia():
    texto = todo_el_texto(armar()["documento"]).lower()
    for prohibido in ("inteligencia artificial", "asistencia de ia", "con asistencia", "redactado con", "revisado por una persona", "generado por", "agente",
                      "modelo de lenguaje", " ia ", "(ia)", "automáticamente"):
        assert prohibido not in texto, prohibido


def test_referencias():
    doc = armar()["documento"]
    filas = seccion(doc, "tabla", "REFERENCIAS")["filas"]
    codigos = [f[0] for f in filas]
    assert codigos[0] == "URS-P1 v1.0" and "FRS del paquete de validación" in codigos and "HLRA del paquete de validación" in codigos
    assert "MAN-X-001 v1" in codigos and "ICH Q9(R1)" in codigos and "21 CFR Part 11" in codigos
    sin = armar(None, _p(frs=False))["documento"]
    assert "FRS del paquete de validación" not in [f[0] for f in seccion(sin, "tabla", "REFERENCIAS")["filas"]]


# ── errores ──────────────────────────────────────────────────────────────────

def test_errores_con_codigo_cerrado():
    with pytest.raises(dra.ErrorDocumento) as e:
        armar(base={"x": 1})
    assert e.value.razon == "modo_no_soportado"
    for vacio in ([], [exclusion("f4")]):
        with pytest.raises(dra.ErrorDocumento) as e:
            armar(vacio)
        assert e.value.razon == "sin_items"
    malos = []
    sin_texto = riesgo("f1"); sin_texto["texto"] = " "
    malos.append(sin_texto)
    urs_ajeno = riesgo("f1", urs=("URS-099",))
    malos.append(urs_ajeno)
    fuera = riesgo("f1", urs=("URS-004",))
    malos.append(fuera)
    s_alta = riesgo("f1", S=6)
    malos.append(s_alta)
    malos.append(riesgo("f1", confirmado={"P": 4}))
    malos.append(riesgo("f1", confirmado={"S": True}))
    for mal in malos:
        with pytest.raises(dra.ErrorDocumento) as e:
            armar([mal])
        assert e.value.razon == "item_invalido" and "Pérdida" not in str(e.value) and "URS-099" not in str(e.value)
    with pytest.raises(dra.ErrorDocumento) as e:
        armar([riesgo("f1"), riesgo("f1")])
    assert e.value.razon == "item_invalido"


def test_no_muta_entradas():
    items, p, i = escenario(), copy.deepcopy(PAQUETE), inv(3)
    antes = copy.deepcopy((items, p, i, META))
    dra.armar(items, p, inventario=i, meta=META)
    assert (items, p, i, META) == antes


# ── residual esperado y criterio de aceptacion por nivel ─────────────────────

def quieta(fid, mitigacion, S=4, P=3, D=3, orden=0):
    """Un riesgo sin control cuya mitigacion aceptada no baja el residual."""
    return riesgo(fid, ("URS-001",), "Registro de muestras", S, P, D, P, D, control="", origenes=(), mitigacion=mitigacion,
                  confirmado={"mitigacion": "aceptada"}, orden=orden, texto=f"Alta sin motivo de la muestra {fid} en el registro")


def cuatro_grupos():
    """RA-001 aceptado; RA-002 (esperado MEDIO) y RA-003 (ya bajo a MEDIO) al verificar en OQ; RA-004 MEDIO sin mitigacion;
    RA-005 ALTO aun con la mitigacion y RA-006 ALTO sin ella."""
    ya_bajo = riesgo("f3", ("URS-002",), "Registro de muestras", 4, 2, 3, 2, 3, control="", origenes=(), mitigacion="Doble carga de cada baja",
                     confirmado={"mitigacion": "aceptada", "Pres": 1}, orden=2, texto="Baja duplicada de una muestra en el registro")
    sin = lambda fid, S, P, D, orden: riesgo(fid, ("URS-003",), "Accesos", S, P, D, P, D, control="", origenes=(), tanda="T03",     # noqa: E731
                                             orden=orden, texto=f"Cuenta activa de una persona dada de baja {fid}")
    return [riesgo("f1"), quieta("f2", "Bloquear el alta sin motivo y revisar cada semana", orden=1), ya_bajo, sin("f4", 3, 2, 2, 0),
            quieta("f5", "Capacitar al personal", orden=3), sin("f6", 4, 3, 3, 1)]


def test_la_fila_lleva_el_residual_esperado_solo_si_hay_cuenta():
    f = {x["id"]: x for x in filas_fmea(armar(cuatro_grupos())["documento"])}
    por_peligro = {x["peligro"].split()[-4]: x for x in f.values()}
    assert por_peligro["f2"]["mitigacionPendiente"] is True
    assert [por_peligro["f2"][k] for k in ("PresEsperado", "DresEsperado", "RREsperado", "nivelEsperado")] == [2, 2, 16, "MEDIO"]
    con = [x for x in f.values() if "RREsperado" in x]
    assert len(con) == 2 and all(x["mitigacionPendiente"] is True and {"PresEsperado", "DresEsperado", "nivelEsperado"} <= set(x) for x in con)


def test_los_cuatro_grupos_con_sus_ids_y_la_suma_da_el_total():
    a = armar(cuatro_grupos())
    i = a["ids"]
    doc = a["documento"]
    frases = [f"1 de los 6 riesgos se acepta con RR BAJO: {i['f1']}.",
              f"2 de los 6 riesgos se aceptan cuando su mitigación se verifique con un caso de prueba dedicado en la OQ: {i['f2']}; {i['f3']}.",
              f"1 de los 6 riesgos queda con RR MEDIO sin mitigación registrada y todavía no se acepta: {i['f4']}.",
              "2 de los 6 riesgos no se aceptan, porque siguen en ALTO con lo registrado en este documento, y requieren un control existente "
              f"documentado o rediseñar: {i['f5']}; {i['f6']}."]
    parrafos = seccion(doc, "caja-conclusion")["parrafos"]
    assert parrafos[0] == "5 de los 6 riesgos presentan RI ALTO antes de los controles." and parrafos[1:] == frases
    a_ = seccion(doc, "aceptacion-riesgo-residual")
    assert a_["items"][:4] == frases
    assert a_["conclusion"] == dra.CRITERIO + " Con ese criterio, sobre los 6 peligros identificados se concluye que:"
    assert "un riesgo ALTO no se acepta" in dra.CRITERIO and "RR ≤ 8" in dra.CRITERIO
    assert "se tratan con" not in todo_el_texto(doc)


def test_un_grupo_vacio_no_genera_frase_y_todos_bajo_conserva_el_sentido():
    doc = armar([riesgo("f1")])["documento"]
    assert seccion(doc, "caja-conclusion")["parrafos"] == ["Ningún riesgo presenta RI ALTO antes de los controles."
                                                          if ca.calcular(riesgo("f1"), PAQUETE)["nivel"] != "ALTO" else
                                                          "1 de los 1 riesgos presenta RI ALTO antes de los controles.",
                                                          "Todos los riesgos tienen RR BAJO tras los controles citados y las mitigaciones aceptadas."]
    solo = seccion(armar([quieta("f2", "Bloquear el alta sin motivo y revisar cada semana")])["documento"], "caja-conclusion")["parrafos"]
    assert len(solo) == 2 and "en la OQ: RA-001." in solo[1]


def test_resumen_por_escala_cuenta_el_esperado():
    t = seccion(armar(cuatro_grupos())["documento"], "tabla", "RESUMEN POR ESCALA")
    filas = {f[0]: [c["text"] for c in f[1:]] for f in t["filas"]}
    assert filas["Índice de riesgo residual (RR)"] == ["3", "2", "1", "6"]
    assert filas["Índice de riesgo esperado con la mitigación propuesta"] == ["2", "3", "1", "6"]
    assert "esperado" in t["intro"] or "esperado" in seccion(armar()["documento"], "tabla", "RESUMEN DE RESULTADOS")["intro"]
    assert "RR esperado con la mitigación" in seccion(armar()["documento"], "tabla-fmea")["intro"]


def _de_grupo(grupo, n):
    """`n` riesgos del mismo grupo de aceptacion."""
    def uno(k):
        if grupo == "aceptado":
            return riesgo(f"g{k}", orden=k, texto=f"Pérdida del registro de la muestra número {k} sin aviso")
        if grupo == "al_verificar":
            return quieta(f"g{k}", "Bloquear el alta sin motivo y revisar cada semana", orden=k)
        S, P, D = (3, 2, 2) if grupo == "falta_mitigacion" else (4, 3, 3)
        return riesgo(f"g{k}", ("URS-001",), "Registro de muestras", S, P, D, P, D, control="", origenes=(), orden=k,
                      texto=f"Cuenta activa de una persona dada de baja número {k}")
    return [uno(k) for k in range(n)]


@pytest.mark.parametrize("grupo,singular,plural", [
    ("aceptado", "se acepta con RR BAJO", "se aceptan con RR BAJO"),
    ("al_verificar", "se acepta cuando su mitigación se verifique", "se aceptan cuando su mitigación se verifique"),
    ("falta_mitigacion", "queda con RR MEDIO sin mitigación registrada y todavía no se acepta:",
     "quedan con RR MEDIO sin mitigación registrada y todavía no se aceptan:"),
    ("no_aceptado", "no se acepta, porque sigue en ALTO con lo registrado en este documento, y requiere un control",
     "no se aceptan, porque siguen en ALTO con lo registrado en este documento, y requieren un control")])
def test_cada_grupo_en_singular_y_en_plural(grupo, singular, plural):
    for n, frase in ((1, singular), (3, plural)):
        grupos = {g: [] for g in dra.GRUPOS}
        grupos[grupo] = [f"RA-{k:03d}" for k in range(1, n + 1)]
        assert dra._frases_de_grupos(6, grupos)[0].startswith(f"{n} de los 6 riesgos {frase}")
        if grupo != "aceptado":                      # todos BAJO usa las frases de siempre
            parrafos = seccion(armar(_de_grupo(grupo, n))["documento"], "caja-conclusion")["parrafos"]
            assert parrafos[-1].startswith(f"{n} de los {n} riesgos {frase}"), parrafos


def test_ri_alto_en_singular_y_en_plural():
    assert dra._conclusion(6, 1, {g: ["x"] * 6 if g == "aceptado" else [] for g in dra.GRUPOS})[0] == \
        "1 de los 6 riesgos presenta RI ALTO antes de los controles."
    assert dra._conclusion(6, 2, {g: ["x"] * 6 if g == "aceptado" else [] for g in dra.GRUPOS})[0] == \
        "2 de los 6 riesgos presentan RI ALTO antes de los controles."


# ── el motor lee el documento armado ────────────────────────────────────────

def _motor(nombre):
    ab.generico()
    return importlib.import_module("smart_motor_hlra." + nombre)


def test_motor_lee_el_ra_armado():
    tracer = _motor("tracer")
    doc = armar()["documento"]
    leidos = tracer._extract_ra_risks(doc)
    assert sorted(leidos) == ["RA-001", "RA-002", "RA-003"]
    clasificar = ab.riesgo().clasificar_riesgo
    for f in filas_fmea(doc):
        esperado = clasificar(f["S"], f["P"], f["D"], "v2")
        assert leidos[f["id"]]["score"] == esperado["nivel"] and leidos[f["id"]]["indice"] == esperado["indice"]
        assert leidos[f["id"]]["ursIds"] == [u.strip() for u in f["urs"].split("|")]
    assert leidos["RA-003"]["score"] != "BAJO"            # S = 5 nunca BAJO


def test_cobertura_completa_no_dispara_el_aviso_del_motor():
    tracer = _motor("tracer")
    items = [riesgo("f1", ("URS-001", "URS-002")), riesgo("f2", ("URS-003",), "Accesos", tanda="T03", texto="Cuenta que no se bloquea tras los intentos"),
             riesgo("f3", ("URS-NF-001", "URS-NF-002"), "Auditoría", tanda="T04", texto="Pérdida del registro de auditoría antes del plazo")]
    ra = armar(items)["documento"]
    r = tracer.analyze({"urs": urs_doc(), "ra": ra}, None)
    assert [c for c in r["coherence"] if c.docType == "RA" and "sin riesgo" in c.issue] == []


def test_exclusion_escrita_no_dispara_el_aviso_del_motor():
    tracer = _motor("tracer")
    items = [riesgo("f1", ("URS-001", "URS-002")), riesgo("f3", ("URS-NF-001", "URS-NF-002"), "Auditoría", tanda="T04", texto="Pérdida del registro de auditoría")]
    ra = armar(items + [exclusion("f4", ("URS-003",))])["documento"]
    r = tracer.analyze({"urs": urs_doc(), "ra": ra}, None)
    assert [c for c in r["coherence"] if c.docType == "RA" and "sin riesgo" in c.issue] == []


def test_ra_armado_sin_ids_duplicados_ni_formato_malo():
    g = ab.generico()
    assert g.verificar_ids(armar()["documento"]) == []


# ── meta ─────────────────────────────────────────────────────────────────────

def test_meta_de_toma_codigo_del_urs():
    docs = {"URS": {"document": {"code": "URS-P1", "processOwner": "Dueño de Proceso"}, "package": {"code": "P1", "systemName": "LIMS Prueba", "client": "X"}}}
    m = dra.meta_de(docs, "proyecto 1", "usuario.prueba", {"system_name": "Otro"}, datetime.datetime(2026, 12, 23))
    assert m["codigo"] == "RA-P1" and m["version"] == "1.0" and m["fecha"] == "Diciembre 2026" and m["proceso_owner"] == "Dueño de Proceso"
    assert m["package"]["systemName"] == "LIMS Prueba" and m["autor"] == "usuario.prueba"
    sin = dra.meta_de({}, "proyecto 1", "u", {}, datetime.datetime(2026, 1, 2))
    assert sin["codigo"] == "RA-proyecto-1" and sin["fecha"] == "Enero 2026"


def escribir_generado(ruta):
    """El RA armado (con residuales, prioridad y exclusiones) y su sello, para las pruebas de Node (tambien tests/test_omega_copia.py)."""
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump({"ra": armar()["documento"], "ra_grupos": armar(cuatro_grupos())["documento"]}, f, ensure_ascii=False)
    import _sello_generado
    _sello_generado.escribir(ruta)


def test_escribe_el_json_para_la_prueba_de_javascript():
    ruta = os.environ.get("SV_RA_JSON") or os.path.join(tempfile.gettempdir(), "sv_ra_generado.json")
    escribir_generado(ruta)
    assert re.search(r"RA-\d{3}", open(ruta, encoding="utf-8").read())
