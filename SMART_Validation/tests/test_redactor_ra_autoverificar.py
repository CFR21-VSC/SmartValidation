"""Redactor del RA, T10: autoverificacion (los diez controles) y correcciones por item. Datos inventados (LIMS Prueba), sin proveedor."""
import copy
import os
import re
import sys
import types

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

import test_redactor_ra_documento as trd  # noqa: E402
from _frs_helper import _fila_urs  # noqa: E402
from _ra_helper import docs_ra_ok, hlra_doc, urs_doc  # noqa: E402
from agentes import redactor_base_autoverificar as av, redactor_frs_urs as fu_urs, redactor_ra_autoverificar as rav  # noqa: E402
from agentes import redactor_ra_modelo as mod  # noqa: E402
from agentes import redactor_ra_calculo as ca, redactor_ra_fuentes as fr, redactor_ra_pisos as pisos  # noqa: E402

PERFIL = types.SimpleNamespace(autoverificacion=rav.DECLARACION, verificacion=None, agente="redactor_ra", tipo="RA")
_RE_A = re.compile(r"[A-Za-z0-9 ×=.,/\-]{1,40}")
CONTROL_COMPLETO = "Valida cada alta y avisa el error en el momento"
URS_ALARMA = _fila_urs("URS-005", "MAN §1 (pág. 1)", "emitir una alarma cuando la temperatura de la cámara sale de rango", "M", "ALTO")


def docs(extra=(), hlra=None):
    d = docs_ra_ok()
    d["URS"] = urs_doc(extra_funcionales=list(extra))
    d["HLRA"] = hlra if hlra is not None else hlra_doc()
    return d


def pq(d):
    p = trd._p()
    p["urs"] = fu_urs.urs_de_documento(d["URS"])
    p["frs"] = fr._frs_del_paquete(d["FRS"])          # como en el producto: el paquete sale del FRS guardado
    return p


def items_base():
    """Cinco riesgos y una exclusion que cubren todo el URS en alcance, con RI BAJO, MEDIO y ALTO (nada plano); el primero trata la brecha
    GAP-001 del HLRA."""
    items = trd.escenario() + [trd.riesgo("f5", ("URS-NF-002",), "Desempeño", 2, 1, 1, 1, 1, tanda="T04", orden=1,
                                          texto="Consulta que supera el tiempo de respuesta definido")]
    items[0]["campos"]["gap"] = "GAP-001"
    items[0]["campos"]["control"] = CONTROL_COMPLETO          # baja P y D a 1: tiene que impedir y avisar en el momento
    return items


def item(items, fid):
    return next(i for i in items if i["id"] == fid)


def armado(items, p, inventario=None):
    return trd.armar(items, p, inventario=inventario)


# Los dos informativos sobre el residual salen en casi cualquier fila que estas pruebas empeoran a proposito: se prueban aparte
# (test_redactor_ra_destinos_y_criterio.py, con `todos=True`).
DE_RESIDUAL = ("criterio_de_aceptacion_incumplido", "criterio_de_aceptacion_incumplido_resto", "riesgo_alto_sin_control_ni_mitigacion",
               "riesgo_alto_sin_control_ni_mitigacion_resto")


def ver(items=None, doc=None, d=None, inventario=None, arm=None, todos=False):
    """(hallazgos, correcciones) del documento armado de `items` (o de `doc` si se da) contra los documentos guardados `d`."""
    items = items if items is not None else items_base()
    d = d or docs()
    p = pq(d)
    a = arm or armado(items, p)
    h, fx = av.verificar(PERFIL, doc if doc is not None else a["documento"], paquete=p, inventario=inventario or trd.inv(), items=items,
                         ids=a["ids"], documentos=d)
    return ([x for x in h if todos or x["codigo"] not in DE_RESIDUAL], fx)


def claves(h):
    return {(x["codigo"], x["donde"]) for x in h}


def codigos(h):
    return {x["codigo"] for x in h}


def hall(*a, **k):
    return ver(*a, **k)


def filas(doc):
    return trd.filas_fmea(doc)


def fila(doc, ident):
    return next(f for f in filas(doc) if f["id"] == ident)


def pasos_de(fx, clave):
    return fx[clave]["aplicar"]


def cambiar(doc, viejo, nuevo):
    return av.aplicar_correcciones(doc, [{"aplicar": [("texto", viejo, nuevo)]}])


def ids_de(items, p):
    return armado(items, p)["ids"]


# ── linea de base ────────────────────────────────────────────────────────────

def test_el_escenario_base_no_tiene_hallazgos():
    h, fx = hall()
    assert h == [] and fx == {}


def test_los_subheaders_del_fmea_pasan_la_regla_de_numeracion():
    h, _fx = ver()
    assert not [x for x in h if x["codigo"] in ("subtitulo_sin_numero", "subtitulo_fuera_de_orden", "subtitulo_numero_ajeno")]
    assert ("subtitulo_sin_numero", "4") not in claves(h)


def test_los_ids_de_las_filas_fmea_no_son_ids_asignados_ausentes():
    h, _fx = hall()
    assert not [x for x in h if x["codigo"] in ("id_asignado_ausente", "id_sin_item", "ref_inexistente")]
    # el resumen de aceptacion cita RA-003: una referencia a un riesgo que existe no es hallazgo


# ── 1. urs_sin_riesgo ────────────────────────────────────────────────────────

def test_urs_sin_riesgo_dispara_sin_correccion():
    items = [i for i in items_base() if i["id"] != "f5"]
    h, fx = hall(items)
    assert claves(h) == {("urs_sin_riesgo", "URS-NF-002")} and fx == {}


def test_urs_con_exclusion_escrita_no_dispara():
    items = [i for i in items_base() if i["id"] != "f5"] + [trd.exclusion("f6", ("URS-NF-002",), grupo="Desempeño")]
    assert hall(items)[0] == []


def test_marcador_sin_editar_no_cubre_y_fuera_de_alcance_no_cuenta():
    marcador = trd.exclusion("f6", ("URS-NF-002",), texto=trd.ta.TEXTO_MARCADOR, marcador=True, grupo="Desempeño")
    h, _fx = hall([i for i in items_base() if i["id"] != "f5"] + [marcador])
    assert claves(h) == {("urs_sin_riesgo", "URS-NF-002")}             # URS-004 (fuera de alcance) nunca aparece


def test_exclusion_sin_motivo_en_el_documento_no_cubre():
    a = armado(items_base(), pq(docs()))
    doc = copy.deepcopy(a["documento"])
    tabla = next(s for s in doc["secciones"] if s.get("exclusionesRiesgo"))
    tabla["filas"][0][2] = ""
    h, _fx = hall(doc=doc, arm=a)
    assert ("urs_sin_riesgo", "URS-003") in claves(h)


def test_sin_urs_guardado_es_hallazgo_de_fuente():
    d = docs()
    del d["URS"]
    h, _fx = av.verificar(PERFIL, armado(items_base(), pq(docs()))["documento"], paquete=pq(docs()), inventario=trd.inv(), items=items_base(),
                          ids={}, documentos=d)
    assert ("fuente_ausente", "URS") in claves(h)


# ── 2. riesgo_urs_invalido ───────────────────────────────────────────────────

def _con_urs_en_fila(urs_fila, items=None):
    items = items or items_base()
    d = docs()
    a = armado(items, pq(d))
    doc = copy.deepcopy(a["documento"])
    fila(doc, "RA-001")["urs"] = urs_fila
    return items, d, a, doc


def test_urs_inexistente_en_la_fila_dispara_con_la_correccion_de_quitarlo():
    malo = items_base()
    item(malo, "f1")["campos"]["urs"] = ["URS-001", "URS-099"]            # el armado no lo acepta: se verifica un documento editado a mano
    _i, d, a, doc = _con_urs_en_fila("URS-001 | URS-099")
    h, fx = av.verificar(PERFIL, doc, paquete=pq(d), inventario=trd.inv(), items=malo, ids=a["ids"], documentos=d)
    k = ("riesgo_urs_invalido", "RA-001")
    assert k in claves(h) and fx[k] == {"a": "quitar referencia", "aplicar": [("item", "f1", "urs", ["URS-001"])]}
    # idempotente: aplicada, el item ya no tiene nada que quitar
    arreglado = av.aplicar_items(malo, pasos_de(fx, k), pq(d), PERFIL)
    assert item(arreglado, "f1")["campos"]["urs"] == ["URS-001"]
    assert rav.corregir_item(item(arreglado, "f1"), "urs", ["URS-001"], pq(d)) is False


def test_urs_fuera_de_alcance_o_sin_validos_o_demasiados_no_trae_correccion():
    for fila_urs in ("URS-099", "URS-004", "", "URS-001 | URS-002 | URS-003 | URS-NF-001"):
        _i, d, a, doc = _con_urs_en_fila(fila_urs)
        h, fx = av.verificar(PERFIL, doc, paquete=pq(d), inventario=trd.inv(), items=items_base(), ids=a["ids"], documentos=d)
        assert ("riesgo_urs_invalido", "RA-001") in claves(h), fila_urs
        assert ("riesgo_urs_invalido", "RA-001") not in fx, fila_urs


def test_urs_validos_no_disparan():
    assert "riesgo_urs_invalido" not in codigos(hall()[0])
    _i, d, a, doc = _con_urs_en_fila("URS-001 | URS-002")
    h, _fx = av.verificar(PERFIL, doc, paquete=pq(d), inventario=trd.inv(), items=items_base(), ids=a["ids"], documentos=d)
    assert "riesgo_urs_invalido" not in codigos(h)


# ── 3. severidad_bajo_piso ───────────────────────────────────────────────────

def _escenario_alarma(S=3):
    d = docs(extra=[URS_ALARMA])
    items = items_base() + [trd.riesgo("f6", ("URS-005",), "Accesos", S, 2, 2, 2, 2, tanda="T05", orden=2, texto="Aviso que no llega al analista de la cámara")]
    return d, items


def test_severidad_bajo_el_piso_dispara_y_la_correccion_la_sube_al_piso():
    d, items = _escenario_alarma(3)
    h, fx = hall(items, d=d)
    ra = ids_de(items, pq(d))["f6"]
    k = ("severidad_bajo_piso", ra)
    assert claves(h) == {k} and fx[k] == {"a": "S = 4", "aplicar": [("item", "f6", "S", 4)]}
    corregido = av.aplicar_items(items, pasos_de(fx, k), pq(d), PERFIL)
    assert item(corregido, "f6")["confirmado"]["S"] == 4
    h2, fx2 = hall(corregido, d=d)                                      # sin bucle: la correccion aplicada no vuelve a marcar
    assert h2 == [] and fx2 == {}
    assert rav.corregir_item(item(corregido, "f6"), "S", 4, pq(d)) is False


def test_severidad_en_el_piso_o_mas_no_dispara_y_el_codigo_no_sube_a_5():
    for S in (4, 5):
        d, items = _escenario_alarma(S)
        assert "severidad_bajo_piso" not in codigos(hall(items, d=d)[0])
    d, items = _escenario_alarma(3)
    assert pisos.piso_de(item(items, "f6"), pq(d))["piso"] == 4


def test_editar_el_peligro_no_saca_el_piso():
    d, items = _escenario_alarma(3)
    item(items, "f6")["texto"] = "Aviso que no llega al analista"               # el peligro ya no dice alarma ni temperatura; el URS si
    assert ("severidad_bajo_piso", ids_de(items, pq(d))["f6"]) in claves(hall(items, d=d)[0])


def test_el_piso_sale_del_urs_guardado_y_no_del_paquete():
    d, items = _escenario_alarma(3)
    p = pq(d)
    p["urs"] = fu_urs.urs_de_documento(docs()["URS"])                         # el paquete no trae URS-005: el guardado si
    a = armado_con(items, d)
    h, _fx = av.verificar(PERFIL, a["documento"], paquete=p, inventario=trd.inv(), items=items, ids=a["ids"], documentos=d)
    assert ("severidad_bajo_piso", a["ids"]["f6"]) in claves(h)


def armado_con(items, d):
    return trd.armar(items, pq(d))


def test_un_fallo_del_piso_es_autoverificacion_fallo_por_riesgo(monkeypatch):
    def boom(*a, **k):
        raise ValueError("reglas ilegibles")
    monkeypatch.setattr(pisos, "piso_de", boom)
    h, _fx = hall()
    a = armado(items_base(), pq(docs()))
    assert claves(h) == {("autoverificacion_fallo", ra) for ra in a["ids"].values()}


# ── 4. contradiccion con el HLRA ─────────────────────────────────────────────

def test_funcion_critica_con_severidad_2_contradice_el_hlra():
    items = items_base()
    item(items, "f1")["campos"]["fc"] = "H1"                                  # «Registro de muestras»: critica
    item(items, "f1")["campos"]["S_propuesta"] = 2
    h, fx = hall(items)
    assert claves(h) == {("severidad_contradice_hlra", "RA-001")} and fx == {}


def test_severidad_2_en_funcion_no_critica_o_critica_con_3_no_dispara():
    items = items_base()
    item(items, "f1")["campos"]["fc"] = "H2"                                  # «Reportes»: media
    item(items, "f1")["campos"]["S_propuesta"] = 2
    assert hall(items)[0] == []
    items = items_base()
    item(items, "f1")["campos"]["fc"] = "H1"
    assert hall(items)[0] == []


def test_hlra_alto_sin_ningun_riesgo_alto_dispara_sin_correccion():
    d = docs(hlra=hlra_doc(5, 2, 2))
    bajos = items_base()
    item(bajos, "f1")["campos"]["S_propuesta"] = 2                            # RI 18: ya no hay ningun ALTO
    h, fx = hall(bajos, d=d)
    assert ("hlra_alto_sin_riesgo_alto", "0") in claves(h) and ("hlra_alto_sin_riesgo_alto", "0") not in fx
    h2, _fx = hall(items_base(), d=d)                                         # f1 tiene RI 27 (ALTO)
    assert "hlra_alto_sin_riesgo_alto" not in codigos(h2)


def test_sin_hlra_guardado_no_hay_controles_del_hlra():
    d = docs()
    del d["HLRA"]
    items = items_base()
    item(items, "f1")["campos"]["fc"] = "H1"
    item(items, "f1")["campos"]["S_propuesta"] = 2
    assert hall(items, d=d)[0] == []


# ── 5. control_sin_fuente ────────────────────────────────────────────────────

def _control_sin_origen_valido(mitigacion=""):
    items = items_base()
    it = item(items, "f1")
    it["origenes"] = [{"tipo": "manual", "ref": "d1:inexistente"}]
    if mitigacion:
        it["campos"]["mitigacion"] = mitigacion
        it["confirmado"] = {"mitigacion": "aceptada"}
    return items


def test_control_escrito_sin_una_fuente_que_existe_dispara_y_se_quita_con_el_residual():
    items = _control_sin_origen_valido()
    h, fx = hall(items)
    k = ("control_sin_fuente", "RA-001")
    assert claves(h) == {k}
    assert fx[k] == {"a": "quitar control", "aplicar": [("item", "f1", "control", ""), ("item", "f1", "Pres", 3), ("item", "f1", "Dres", 3)]}
    corregido = av.aplicar_items(items, pasos_de(fx, k), pq(docs()), PERFIL)
    assert item(corregido, "f1")["confirmado"]["campos"]["control"] == ""
    h2, fx2 = hall(corregido)
    assert h2 == [] and fx2 == {}                                              # sin bucle


def test_con_una_mitigacion_aceptada_se_quita_el_control_y_la_deteccion_queda_en_2():
    items = _control_sin_origen_valido("Doble revisión de cada alta")
    h, fx = hall(items)
    k = ("control_sin_fuente", "RA-001")
    assert k in claves(h) and fx[k]["aplicar"] == [("item", "f1", "control", ""), ("item", "f1", "Dres", 2)]
    corregido = av.aplicar_items(items, pasos_de(fx, k), pq(docs()), PERFIL)
    assert hall(corregido) == ([], {})


def test_control_con_fuente_no_dispara_ni_se_puede_quitar_por_un_paso():
    items = items_base()
    assert "control_sin_fuente" not in codigos(hall(items)[0])
    assert rav.corregir_item(item(items, "f1"), "control", "", pq(docs())) is False


def test_fila_con_control_sin_la_fuente_escrita_dispara_sin_correccion():
    a = armado(items_base(), pq(docs()))
    doc = copy.deepcopy(a["documento"])
    f = fila(doc, "RA-001")
    f["control"] = f["control"].split(" (fuente:")[0]
    h, fx = hall(doc=doc, arm=a)
    assert ("control_sin_fuente", "RA-001") in claves(h) and ("control_sin_fuente", "RA-001") not in fx


# ── 6. el inicial es sin controles; el residual corresponde a lo que hay ─────

def _con_f1(control=CONTROL_COMPLETO, citado=True, confirmado=None, **valores):
    items = items_base()
    it = item(items, "f1")
    it["campos"]["control"] = control
    it["campos"].update({k + "_propuesta": v for k, v in valores.items()})
    if not citado:
        it["origenes"] = []
    if confirmado is not None:
        it["confirmado"] = confirmado
    return items


def _corrige(items, codigo, a, pasos):
    h, fx = hall(items)
    k = (codigo, "RA-001")
    assert claves(h) == {k} and fx[k] == {"a": a, "aplicar": [("item", "f1", c, v) for c, v in pasos]}, (h, fx)
    corregido = av.aplicar_items(items, pasos_de(fx, k), pq(docs()), PERFIL)
    assert hall(corregido) == ([], {})                                          # sin bucle
    for c, v in pasos:
        assert rav.corregir_item(item(corregido, "f1"), c, v, pq(docs())) is False


@pytest.mark.parametrize("valores", [dict(P=1, D=2, Pres=1, Dres=2), dict(P=2, D=1, Pres=2, Dres=1), dict(P=1, D=1, Pres=1, Dres=1)])
def test_el_inicial_1_sin_control_no_es_hallazgo(valores):
    assert hall(_con_f1("", False, **valores)) == ([], {})


def test_dres_elegido_menor_que_d_sin_control_es_hallazgo_visible_con_correccion():
    items = _con_f1("", False, confirmado={"S": 3, "P": 3, "D": 2, "Pres": 3, "Dres": 1})
    assert fila(armado(items, pq(docs()))["documento"], "RA-001")["Dres"] == 2          # el calculo no lo baja
    _corrige(items, "residual_sin_control", "D = 2", [("Dres", 2)])


def test_pres_elegido_menor_que_p_sin_control_es_hallazgo_visible_con_correccion():
    items = _con_f1("", False, confirmado={"S": 3, "P": 3, "D": 2, "Pres": 1, "Dres": 2})
    _corrige(items, "residual_sin_control", "P = 3", [("Pres", 3)])


def test_con_mitigacion_aceptada_y_sin_control_la_deteccion_1_se_dice():
    items = items_base()
    item(items, "f2")["confirmado"] = {"mitigacion": "aceptada", "Dres": 1}
    h, fx = hall(items)
    k = ("residual_no_corresponde_al_control", "RA-002")
    assert claves(h) == {k} and fx[k] == {"a": "D = 2", "aplicar": [("item", "f2", "Dres", 2)]}
    assert hall(av.aplicar_items(items, pasos_de(fx, k), pq(docs()), PERFIL)) == ([], {})


def test_control_solo_detectivo_no_baja_la_probabilidad():
    items = _con_f1("Revisa cada alta", P=3, D=3, Pres=1, Dres=2)
    _corrige(items, "residual_no_corresponde_al_control", "P = 3", [("Pres", 3)])


def test_control_solo_preventivo_no_baja_la_deteccion():
    items = _con_f1("Valida cada alta", P=3, D=3, Pres=1, Dres=2)
    _corrige(items, "residual_no_corresponde_al_control", "D = 3", [("Dres", 3)])


def test_revision_hecha_por_personas_no_llega_a_deteccion_1():
    items = _con_f1("Revisa cada alta", P=3, D=3, Pres=3, Dres=1)
    _corrige(items, "residual_no_corresponde_al_control", "D = 2", [("Dres", 2)])


def test_verbo_desconocido_no_baja_ninguna():
    items = _con_f1("Asiste cada alta", P=3, D=3, Pres=2, Dres=2)
    _corrige(items, "residual_no_corresponde_al_control", "P = 3, D = 3", [("Pres", 3), ("Dres", 3)])


def test_control_con_los_dos_tipos_baja_las_dos():
    assert hall(_con_f1(CONTROL_COMPLETO, P=3, D=3, Pres=1, Dres=1)) == ([], {})


def test_con_mitigacion_aceptada_y_control_la_correspondencia_no_quita_la_baja_pero_1_exige_aviso_automatico():
    base = {"S": 3, "P": 3, "D": 3, "Pres": 1, "Dres": 2, "mitigacion": "aceptada"}
    items = _con_f1("Revisa cada alta", confirmado=base)
    item(items, "f1")["campos"]["mitigacion"] = "Doble revisión de cada alta"
    assert hall(items) == ([], {})
    item(items, "f1")["confirmado"] = {**base, "Dres": 1}
    _corrige(items, "residual_no_corresponde_al_control", "D = 2", [("Dres", 2)])


def _residual_bajado_en_el_documento():
    items = items_base()
    it = item(items, "f1")
    it["campos"].update({"control": "", "D_propuesta": 2, "Pres_propuesta": 1, "Dres_propuesta": 1})
    it["origenes"] = []
    d = docs()
    a = armado(items, pq(d))
    doc = copy.deepcopy(a["documento"])
    f = fila(doc, "RA-001")
    assert (f["Pres"], f["Dres"]) == (3, 2)                                    # el codigo no baja nada sin control
    f["Pres"], f["RR"] = 1, f["S"] * 1 * f["Dres"]
    return items, d, a, doc


def test_residual_bajo_sin_control_ni_mitigacion_dispara_y_se_vuelve_al_inicial():
    items, d, a, doc = _residual_bajado_en_el_documento()
    h, fx = av.verificar(PERFIL, doc, paquete=pq(d), inventario=trd.inv(), items=items, ids=a["ids"], documentos=d)
    k = ("residual_sin_control", "RA-001")
    assert k in claves(h)
    assert fx[k] == {"a": "P = 3, D = 2", "aplicar": [("item", "f1", "Pres", 3), ("item", "f1", "Dres", 2)]}
    corregido = av.aplicar_items(items, pasos_de(fx, k), pq(d), PERFIL)
    assert hall(corregido, d=d)[0] == []
    assert rav.corregir_item(item(corregido, "f1"), "Pres", 3, pq(d)) is False


def test_residual_bajo_con_control_o_con_mitigacion_aceptada_no_dispara():
    assert "residual_sin_control" not in codigos(hall()[0])                    # f1 (control), f2 (mitigacion aceptada)


# ── 7. mitigacion_ref_inexistente ────────────────────────────────────────────

def _mitigacion(texto):
    items = items_base()
    item(items, "f2")["campos"]["mitigacion"] = texto
    return items


def test_mitigacion_que_cita_un_caso_o_un_requisito_inexistente_dispara_y_se_quita():
    for texto in ("Verificar con TC-OQ-005 cada baja", "Aplicar SOP-CAL-001 antes de cada baja", "Revisar el FRS-099 de bajas"):
        items = _mitigacion(texto)
        h, fx = hall(items)
        k = ("mitigacion_ref_inexistente", "RA-002")
        assert k in claves(h), texto
        assert fx[k] == {"a": "quitar mitigacion", "aplicar": [("item", "f2", "mitigacion", "")]}
        corregido = av.aplicar_items(items, pasos_de(fx, k), pq(docs()), PERFIL)
        h2, _fx2 = hall(corregido)
        assert "mitigacion_ref_inexistente" not in codigos(h2), texto          # sin bucle
        assert rav.corregir_item(item(corregido, "f2"), "mitigacion", "", pq(docs())) is False


def test_mitigacion_que_cita_un_requisito_que_existe_no_dispara():
    assert "mitigacion_ref_inexistente" not in codigos(hall(_mitigacion("Revisar lo que pide el FRS-001 en cada baja"))[0])
    assert "mitigacion_ref_inexistente" not in codigos(hall()[0])


# ── 7 bis. mitigacion_deriva_al_proveedor ────────────────────────────────────

COD_PROV = "mitigacion_deriva_al_proveedor"
INICIO_OQ = "Confirmar en el manual completo o verificar en la prueba OQ"


@pytest.mark.parametrize("texto", (
    "Confirmar con el proveedor cómo el sistema compara los valores cargados",
    "Consultar al fabricante qué queda registrado en cada baja",
    "Preguntar al desarrollador del sistema si la baja se puede revertir",
    "Averiguar con el vendor cuál es el orden de los pasos",
    "Aclarar con el proveedor la regla de redondeo",
    "Revisar la baja. Luego confirmar con el proveedor qué se guarda",
    "Confirmar la lógica de cálculo con el proveedor",
    "Pedir al proveedor la documentación del algoritmo",
    "Solicitar al fabricante una descripción de la regla aplicada",
    "Requerir el detalle del cálculo al proveedor",
    "Verificar que el proveedor confirme cómo se ordenan los registros",
    "Que el fabricante explique el criterio de la baja",
    "Que el proveedor entregue la documentación del cálculo",
))
def test_mitigacion_que_deriva_una_averiguacion_al_proveedor_dispara(texto):
    assert (COD_PROV, "RA-002") in claves(hall(_mitigacion(texto))[0]), texto


@pytest.mark.parametrize("texto", (
    "Acordar un acuerdo de servicio con el proveedor para las bajas",
    "Firmar con el proveedor un acuerdo de servicio antes de operar",
    "Confirmar con el proveedor el acuerdo de servicio vigente",
    "Confirmar que el contrato con el proveedor cubre las bajas",
    "Calificar al proveedor antes de operar el sistema",
    "Auditar al proveedor una vez por año",
    "Contratar soporte del proveedor para consultar al fabricante ante fallas",
    "Solicitar al proveedor una corrección de la regla de baja",
    "Pedir al proveedor una versión nueva que corrija el cálculo",
    "Solicitar una corrección de la fórmula al proveedor",
    "Consultar al proveedor ante una falla del sistema",
    "Que el proveedor informe cada cambio de versión",
    "Revisar cada baja contra la lista del proveedor de insumos",
    "Confirmar con el proveedor de insumos qué lote entregó",
    "Confirmar el dato. Archivar el certificado enviado al proveedor",
    "Verificar en la prueba OQ cómo el sistema compara los valores",
))
def test_una_relacion_legitima_con_el_proveedor_no_dispara(texto):
    assert COD_PROV not in codigos(hall(_mitigacion(texto))[0]), texto


@pytest.mark.parametrize("texto,esperado", (
    ("Confirmar con el proveedor cómo el sistema compara los valores cargados",
     INICIO_OQ + " cómo el sistema compara los valores cargados"),
    ("Consultar al fabricante del sistema qué queda registrado. Revisar cada baja",
     INICIO_OQ + " qué queda registrado. Revisar cada baja"),
    ("Revisar cada baja; preguntar al proveedor si se puede revertir",
     "Revisar cada baja; " + INICIO_OQ[0].lower() + INICIO_OQ[1:] + " si se puede revertir"),
))
def test_la_derivacion_al_proveedor_propone_llevarla_al_manual_o_a_la_prueba(texto, esperado):
    items = _mitigacion(texto)
    h, fx = hall(items)
    k = (COD_PROV, "RA-002")
    assert k in claves(h)
    assert fx[k] == {"a": "llevar al manual o a la prueba OQ", "aplicar": [("item", "f2", "mitigacion", esperado)]}
    for otro in ("", texto, esperado + " y archivar", INICIO_OQ):
        assert rav.corregir_item(item(items, "f2"), "mitigacion", otro, pq(docs())) is False, otro
    corregido = av.aplicar_items(items, pasos_de(fx, k), pq(docs()), PERFIL)
    assert hall(corregido)[0] == []                                           # sin bucle ni hallazgos nuevos
    assert rav.corregir_item(item(corregido, "f2"), "mitigacion", esperado, pq(docs())) is False


@pytest.mark.parametrize("texto", (
    "Pedir al proveedor la documentación del algoritmo",                      # la documentación no se «verifica en la prueba»
    "Que el proveedor explique el criterio de la baja",
    "Revisar la baja y confirmar con el proveedor qué se guarda",             # la cláusula no empieza con el verbo
    "Consultar al proveedor sobre la lógica de la baja",
    "Confirmar con el proveedor qué se guarda y archivar su respuesta",
    "Confirmar con el proveedor qué se guarda. Que el fabricante explique el criterio",
))
def test_sin_una_reescritura_segura_queda_el_hallazgo_sin_correccion(texto):
    h, fx = hall(_mitigacion(texto))
    k = (COD_PROV, "RA-002")
    assert k in claves(h) and k not in fx


def test_la_reescritura_que_excede_el_largo_de_la_mitigacion_no_se_propone():
    texto = "Confirmar con el proveedor cómo " + "se ordena cada baja " * 13
    texto = texto.strip()
    assert len(texto) <= mod.LARGO_MITIGACION[1] < len(INICIO_OQ) + len(texto) - len("Confirmar con el proveedor")
    h, fx = hall(_mitigacion(texto))
    k = (COD_PROV, "RA-002")
    assert k in claves(h) and k not in fx


def test_con_un_identificador_inexistente_manda_la_referencia():
    items = _mitigacion("Confirmar con el proveedor qué cubre el TC-OQ-005")
    h, fx = hall(items)
    assert ("mitigacion_ref_inexistente", "RA-002") in claves(h) and COD_PROV not in codigos(h)
    assert fx[("mitigacion_ref_inexistente", "RA-002")]["aplicar"] == [("item", "f2", "mitigacion", "")]


def test_la_mitigacion_editada_por_la_persona_se_juzga_por_su_texto_vigente():
    items = items_base()
    item(items, "f2")["confirmado"] = {"mitigacion": "aceptada",
                                       "campos": {"mitigacion": "Consultar al fabricante qué se guarda"}}
    h, fx = hall(items)
    k = (COD_PROV, "RA-002")
    assert k in claves(h)
    assert fx[k]["aplicar"] == [("item", "f2", "mitigacion", INICIO_OQ + " qué se guarda")]


# ── 8. residual_mayor_que_inicial y rr_calculo ───────────────────────────────

def test_residual_mayor_que_el_inicial_dispara_y_se_baja_al_inicial():
    items = items_base()
    item(items, "f2")["confirmado"] = {"mitigacion": "aceptada", "Pres": 3}
    d = docs()
    a = armado(items, pq(d))
    doc = copy.deepcopy(a["documento"])
    f = fila(doc, "RA-002")
    assert f["Pres"] == 2                                                     # el codigo ya lo acota
    f["Pres"], f["RR"] = 3, f["S"] * 3 * f["Dres"]
    h, fx = av.verificar(PERFIL, doc, paquete=pq(d), inventario=trd.inv(), items=items, ids=a["ids"], documentos=d)
    k = ("residual_mayor_que_inicial", "RA-002")
    assert k in claves(h) and fx[k] == {"a": "P = 2, D = 2", "aplicar": [("item", "f2", "Pres", 2)]}
    corregido = av.aplicar_items(items, pasos_de(fx, k), pq(d), PERFIL)
    assert hall(corregido, d=d)[0] == []
    assert rav.corregir_item(item(corregido, "f2"), "Pres", 2, pq(d)) is False


def test_rr_distinto_del_producto_o_menor_que_s_dispara_sin_correccion():
    a = armado(items_base(), pq(docs()))
    for valor in (99, 1):
        doc = copy.deepcopy(a["documento"])
        fila(doc, "RA-003")["RR"] = valor                                      # S = 5: un RR de 1 es menor que S
        h, fx = hall(doc=doc, arm=a)
        assert claves(h) == {("rr_calculo", "RA-003")} and fx == {}


def test_valor_ilegible_en_la_fila_es_rr_calculo():
    a = armado(items_base(), pq(docs()))
    for clave, valor in (("S", 6), ("P", "3"), ("Pres", None), ("Dres", 0)):
        doc = copy.deepcopy(a["documento"])
        fila(doc, "RA-001")[clave] = valor
        assert ("rr_calculo", "RA-001") in claves(hall(doc=doc, arm=a)[0]), clave


def test_recalculo_independiente(monkeypatch):
    original = ca.calcular
    monkeypatch.setattr(ca, "calcular", lambda it, p: {**original(it, p), "RR": original(it, p)["RR"] + 1})     # el armado escribe un RR falso
    h, fx = hall()
    assert {c for c, _d in claves(h)} == {"rr_calculo"} and fx == {}
    assert len(h) == 4


def test_el_modulo_no_importa_el_calculo_ni_el_armado():
    fuente = open(rav.__file__, encoding="utf-8").read()
    assert not re.search(r"^\s*(?:from|import)\s+[^#\n]*redactor_ra_(?:calculo|documento)", fuente, re.M)


# ── 9. aplanamiento ──────────────────────────────────────────────────────────

def _lista(triples):
    return [trd.riesgo(f"g{n}", ("URS-001",), "Registro de muestras", S, P, D, 1, 1, tanda="T01", orden=n, texto=f"Falla numero {chr(97 + n)} del registro de muestras")
            for n, (S, P, D) in enumerate(triples)]


def _excl():
    return [trd.exclusion("x1", ("URS-002", "URS-003", "URS-NF-001"), grupo="Accesos"), trd.exclusion("x2", ("URS-NF-002",), grupo="Accesos")]


def _aplana(triples):
    items = _lista(triples) + _excl()
    return {x["donde"] for x in hall(items)[0] if x["codigo"] == "aplanamiento"}


def test_mas_de_70_por_ciento_con_el_mismo_sxpxd_dispara():
    assert _aplana([(3, 2, 2)] * 6) == {"0"}
    assert _aplana([(3, 2, 2)] * 5 + [(2, 1, 1), (4, 3, 3)]) == {"0"}          # 5 de 7 = 71 %
    assert _aplana([(3, 2, 2)] * 4 + [(2, 1, 1), (4, 3, 3), (5, 3, 3)]) == set()


def test_ningun_bajo_ni_alto_con_cinco_riesgos_dispara():
    medios = [(3, 2, 2), (2, 3, 3), (4, 2, 2), (3, 3, 2), (2, 2, 3)]
    assert _aplana(medios) == {"0"}
    assert _aplana(medios[:4]) == set()                                        # con menos de cinco no se juzga
    assert _aplana(medios + [(1, 1, 1)]) == set()                              # hay un BAJO
    assert _aplana(medios + [(4, 3, 3)]) == set()                              # hay un ALTO


def test_el_aplanamiento_no_trae_correccion():
    items = _lista([(3, 2, 2)] * 6) + _excl()
    assert ("aplanamiento", "0") not in hall(items)[1]


# ── 10. ids del RA y genericas de la base ────────────────────────────────────

def _doc_y_arm(items=None):
    items = items or items_base()
    a = armado(items, pq(docs()))
    return a, copy.deepcopy(a["documento"])


def test_id_duplicado_en_las_filas_fmea():
    a, doc = _doc_y_arm()
    fila(doc, "RA-002")["id"] = "RA-001"
    h, _fx = hall(doc=doc, arm=a)
    assert ("id_duplicado", "RA-001") in claves(h)


def test_id_en_secuencia_desde_el_inventario_y_sin_chocar_con_los_existentes():
    a, doc = _doc_y_arm()
    h, _fx = hall(doc=doc, arm=a, inventario=trd.inv(5))
    assert ("id_secuencia", "RA-001") in claves(h)
    h, _fx = hall(doc=doc, arm=a, inventario=trd.inv(1, existing=["RA-002"]))
    assert ("id_preexistente", "RA-002") in claves(h)
    fila(doc, "RA-003")["id"] = "RA-007"
    h, _fx = hall(doc=doc, arm=a)
    assert ("id_secuencia", "RA-004") in claves(h)                           # el salto se marca en el primer id que rompe la secuencia


def test_inventario_invalido_y_ids_sin_fila_o_filas_sin_id_asignado():
    a, doc = _doc_y_arm()
    h, _fx = hall(doc=doc, arm=a, inventario={"RA": {"nextId": "x"}})
    assert ("inventario_invalido", "RA") in claves(h)
    doc2 = copy.deepcopy(doc)
    seccion = next(s for s in doc2["secciones"] if s["tipo"] == "tabla-fmea")
    seccion["filas"] = [f for f in seccion["filas"] if f.get("id") != "RA-002"]
    assert ("id_asignado_ausente", "RA-002") in claves(hall(doc=doc2, arm=a)[0])
    a2 = {**a, "ids": {k: v for k, v in a["ids"].items() if v != "RA-002"}}
    assert ("id_sin_item", "RA-002") in claves(hall(doc=doc, arm=a2)[0])


def test_referencia_a_un_riesgo_o_requisito_que_no_existe():
    a, doc = _doc_y_arm()
    doc["secciones"][0]["bloques"].append({"texto": "Ver RA-099 y URS-099 y FRS-099."})
    h, _fx = hall(doc=doc, arm=a)
    assert {("ref_inexistente", "RA-099"), ("ref_inexistente", "URS-099"), ("ref_inexistente", "FRS-099")} <= claves(h)


def test_frases_y_normas_y_terminos():
    a, doc = _doc_y_arm()
    doc["secciones"][0]["bloques"].append({"texto": "Texto redactado con asistencia de IA y revisado según ISO 9001."})
    c = codigos(hall(doc=doc, arm=a)[0])
    assert {"frase_prohibida", "norma_no_tabulada"} <= c
    items = items_base()
    item(items, "f1")["texto"] = "Falla del módulo XYZW al registrar la muestra"
    assert ("termino_sin_fuente", "RA-001") in claves(hall(items)[0])


# ── afirmaciones (cifras del texto contra el recuento real) ──────────────────

@pytest.mark.parametrize("codigo,viejo,nuevo", [
    ("total_riesgos", "4 riesgos operativos funcionales", "9 riesgos operativos funcionales"),
    ("total_riesgos", "4 modo(s) de falla de las funciones del sistema, evaluados con FMEA y trazados a los requisitos de usuario (URS).",
     "9 modo(s) de falla de las funciones del sistema, evaluados con FMEA y trazados a los requisitos de usuario (URS)."),
    ("total_urs", "URS-P1 v1.0 — 5 requerimientos", "URS-P1 v1.0 — 9 requerimientos"),
    ("total_exclusiones", "1 requisito(s) en alcance sin riesgo funcional, con su motivo en la sección «REQUISITOS SIN RIESGO FUNCIONAL».",
     "7 requisito(s) en alcance sin riesgo funcional, con su motivo en la sección «REQUISITOS SIN RIESGO FUNCIONAL»."),
    ("total_exclusiones", "1 requisito(s) sin riesgo funcional tienen su motivo escrito en este documento.",
     "7 requisito(s) sin riesgo funcional tienen su motivo escrito en este documento."),
    ("total_fuera_de_alcance", "1 requisito(s) de usuario fuera del alcance del URS de referencia (URS-004).",
     "6 requisito(s) de usuario fuera del alcance del URS de referencia (URS-004)."),
])
def test_cifra_que_no_es_la_real_dispara_y_se_corrige(codigo, viejo, nuevo):
    a, doc = _doc_y_arm()
    assert viejo in str(doc), viejo
    malo = cambiar(doc, viejo, nuevo)
    h, fx = hall(doc=malo, arm=a)
    marcados = [x for x in h if x["codigo"] == codigo]
    assert marcados, h
    k = (marcados[0]["codigo"], marcados[0]["donde"])
    assert k in fx and _RE_A.fullmatch(fx[k]["a"])
    arreglado = av.aplicar_correcciones(malo, [fx[k]])
    assert hall(doc=arreglado, arm=a)[0] == []


def _cadena(doc, prefijo):
    return next(t for t in av.generico()._cadenas(doc) if t.startswith(prefijo))


def test_conteos_de_riesgo_alto_y_pendientes():
    a, doc = _doc_y_arm()
    ri = _cadena(doc, "1 de los 4 riesgos presenta RI ALTO")
    h, _fx = hall(doc=cambiar(doc, ri, ri.replace("1 de los 4", "3 de los 4")), arm=a)
    assert "ri_alto_total" in codigos(h)
    grupo = _cadena(doc, "2 de los 4 riesgos se aceptan con RR BAJO")
    h, _fx = hall(doc=cambiar(doc, grupo, grupo.replace("2 de los 4", "1 de los 4")), arm=a)
    assert "rr_pendientes_total" in codigos(h)
    otro = _cadena(doc, "1 de los 4 riesgos queda con RR MEDIO sin mitigación")
    h, _fx = hall(doc=cambiar(doc, otro, otro.replace("RA-003", "RA-001")), arm=a)       # la cifra es la real pero el riesgo nombrado no
    assert "rr_pendientes_total" in codigos(h)


def test_no_hay_frases_con_numero_sin_declarar():
    textos = [i["texto"] for i in items_base()] + ["usuario1"]
    a, doc = _doc_y_arm()
    assert av.numeros_sin_declarar(doc, rav.DECLARACION, textos) == []
    pendientes = items_base()
    item(pendientes, "f1")["campos"].update({"control": "", "D_propuesta": 3})
    item(pendientes, "f1")["origenes"] = []
    doc2 = armado(pendientes, pq(docs()))["documento"]
    assert av.numeros_sin_declarar(doc2, rav.DECLARACION, [i["texto"] for i in pendientes] + ["usuario1"]) == []


@pytest.mark.parametrize("n", (1, 3))
@pytest.mark.parametrize("grupo", ("aceptado", "al_verificar", "falta_mitigacion", "no_aceptado"))
def test_la_cifra_y_los_ids_de_cada_grupo_se_verifican_en_singular_y_plural(grupo, n):
    items = trd._de_grupo(grupo, n) + ([] if grupo != "aceptado" else trd._de_grupo("no_aceptado", 1))
    if grupo == "aceptado":
        items[-1]["id"], items[-1]["orden"] = "z1", 9
    a = armado(items, pq(docs()))
    frase = next(t for t in av.generico()._cadenas(a["documento"]) if re.match(rf"^{n} de los \d+ riesgos (se |queda|no se )", t))
    propios = lambda doc: {x["codigo"] for x in ver(items, doc=doc, arm=a, todos=True)[0]}      # noqa: E731
    assert "rr_pendientes_total" not in propios(a["documento"])
    assert av.numeros_sin_declarar(a["documento"], rav.DECLARACION, [i["texto"] for i in items] + ["usuario1"]) == []
    for malo in (frase.replace(f"{n} de los", f"{n + 4} de los"), frase.replace("RA-001", "RA-099")):
        assert malo != frase and "rr_pendientes_total" in propios(cambiar(a["documento"], frase, malo)), malo


# ── validador de los pasos por item ──────────────────────────────────────────

def test_paso_item_que_baja_residual_se_rechaza():
    p = pq(docs())
    sin_respaldo = item(_con_f1("", False, P=3, D=3, Pres=3, Dres=3), "f1")                               # sin control ni mitigacion
    assert rav.corregir_item(sin_respaldo, "Pres", 1, p) is False
    assert rav.corregir_item(sin_respaldo, "Dres", 1, p) is False
    propuesta = item(items_base(), "f1")
    propuesta = {**propuesta, "origenes": [], "campos": {**propuesta["campos"], "control": "", "mitigacion": "Doble revisión", "Pres_propuesta": 3}}
    assert rav.corregir_item(propuesta, "Pres", 1, p) is False                 # mitigacion propuesta y no aceptada: no baja nada
    aceptada = item(items_base(), "f2")
    assert rav.corregir_item(aceptada, "Pres", 1, p) is False                  # con respaldo solo se acota a lo inicial, nunca se baja
    assert rav.corregir_item(aceptada, "Dres", 1, p) is False


def test_paso_item_S_distinto_del_piso_se_rechaza():
    d, items = _escenario_alarma(3)
    p, f6 = pq(d), item(items, "f6")
    assert rav.corregir_item(f6, "S", 4, p) is True
    for valor in (1, 2, 3, 5, "4", True, None, 4.0):
        assert rav.corregir_item(f6, "S", valor, p) is False, valor
    assert rav.corregir_item(item(items_base(), "f1"), "S", 4, pq(docs())) is False       # sin piso no hay nada que subir


def test_pasos_item_que_no_son_del_perfil_se_rechazan():
    p = pq(docs())
    f1 = item(items_base(), "f1")
    assert rav.corregir_item(f1, "P", 1, p) is False and rav.corregir_item(f1, "D", 2, p) is False
    assert rav.corregir_item(f1, "urs", ["URS-001", "URS-002"], p) is False and rav.corregir_item(f1, "urs", [], p) is False
    assert rav.corregir_item(f1, "mitigacion", "Quitar todo", p) is False and rav.corregir_item(f1, "control", "Otro control", p) is False
    assert rav.corregir_item(f1, "fc", "H1", p) is False and rav.corregir_item({"clase": "exclusion"}, "S", 4, p) is False
    assert rav.corregir_item(None, "S", 4, p) is False and rav.corregir_item(f1, "S", 4, None) is False


def test_los_pasos_se_aplican_por_el_perfil_y_lo_rechazado_no_cambia_nada():
    items = _con_f1("", False, P=3, D=3, Pres=3, Dres=3)
    p = pq(docs())
    antes = copy.deepcopy(items)
    salida = av.aplicar_items(items, [("item", "f1", "Pres", 1), ("item", "f1", "S", 1), ("item", "f1", "control", "Algo")], p, PERFIL)
    assert salida == items == antes


# ── excepciones y forma de los hallazgos ─────────────────────────────────────

def test_excepcion_da_autoverificacion_fallo(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("falla interna")
    monkeypatch.setattr(rav, "riesgo", boom)
    h, fx = hall()
    assert h and all(x["codigo"] == "autoverificacion_fallo" for x in h)
    assert all(re.fullmatch(r"RA-\d{3,4}|0", x["donde"]) for x in h)
    assert fx == {}


def test_hallazgos_y_correcciones_sin_texto_libre():
    d, items = _escenario_alarma(3)
    item(items, "f1")["origenes"] = [{"tipo": "manual", "ref": "d1:inexistente"}]
    item(items, "f2")["campos"]["mitigacion"] = "Verificar con TC-OQ-005 cada baja"
    a = armado(items, pq(d))
    doc = copy.deepcopy(a["documento"])
    doc["secciones"][0]["bloques"].append({"texto": "Ver RA-099, texto redactado con asistencia de IA."})
    h, fx = av.verificar(PERFIL, doc, paquete=pq(d), inventario=trd.inv(), items=items, ids=a["ids"], documentos=d)
    assert h
    for x in h:
        assert set(x) == {"codigo", "donde"} and re.fullmatch(r"[a-z_]+", x["codigo"]) and re.fullmatch(r"[A-Za-z0-9 ,.>-]{1,40}", x["donde"]), x
    for k, v in fx.items():
        assert k in claves(h) and set(v) == {"a", "aplicar"} and _RE_A.fullmatch(v["a"]), (k, v)
        for paso in v["aplicar"]:
            assert paso[0] in ("item", "texto", "campo", "fila")
            if paso[0] == "item":
                assert paso[2] in av.CLAVES_ITEM and (isinstance(paso[3], (int, list)) or paso[3] == "")


# ── el control editado por la persona se verifica contra su fuente ───────────

CONTROL_INVENTADO = "El sistema bloquea automáticamente la cámara y exige la firma electrónica del responsable"


def _f1_con_control_editado(texto):
    items = items_base()
    item(items, "f1")["origenes"] = [{"tipo": "frs", "ref": "FRS-001"}]
    item(items, "f1")["confirmado"] = {"campos": {"control": texto}}
    return items


def test_control_editado_que_la_fuente_no_dice_no_baja_el_residual_y_dispara_con_su_salida():
    items = _f1_con_control_editado(CONTROL_INVENTADO)
    a = armado(items, pq(docs()))
    f = fila(a["documento"], "RA-001")
    assert f["control"] == "" and (f["Pres"], f["Dres"]) == (3, 3)           # el control sin respaldo no baja nada ni se escribe
    h, fx = hall(items)
    k = ("control_sin_fuente", "RA-001")
    assert claves(h) == {k}
    assert fx[k] == {"a": "quitar control", "aplicar": [("item", "f1", "control", ""), ("item", "f1", "Pres", 3), ("item", "f1", "Dres", 3)]}
    corregido = av.aplicar_items(items, pasos_de(fx, k), pq(docs()), PERFIL)
    h2, fx2 = hall(corregido)
    assert h2 == [] and fx2 == {}


def test_control_editado_que_la_fuente_si_dice_no_dispara():
    h = hall(_f1_con_control_editado("El sistema registra cada muestra con su código único"))[0]
    assert claves(h) == {("control_circular", "RA-001")}       # respaldado, pero repite lo que el requisito trazado ya pide


def test_los_terminos_se_miran_sobre_lo_vigente_y_no_solo_sobre_lo_propuesto():
    items = items_base()
    item(items, "f1")["campos"]["mitigacion"] = "Doble revisión de cada alta"
    item(items, "f1")["confirmado"] = {"mitigacion": "aceptada", "campos": {"mitigacion": "Avisar al ERP de cada alta"}}
    h, _fx = hall(items)
    assert ("termino_sin_fuente", "RA-001") in claves(h)


def test_control_con_termino_sin_fuente_no_respalda():
    items = _f1_con_control_editado("El sistema registra cada muestra y la envía al ERP")
    assert {("control_sin_fuente", "RA-001"), ("termino_sin_fuente", "RA-001")} <= claves(hall(items)[0])


def test_editar_el_peligro_no_saca_el_piso_aunque_el_urs_no_diga_la_palabra():
    d = docs(extra=[_fila_urs("URS-005", "MAN §1 (pág. 1)", "registrar las lecturas de la cámara", "M", "ALTO")])
    items = items_base() + [trd.riesgo("f6", ("URS-005",), "Accesos", 3, 2, 2, 1, 1, tanda="T05", orden=2, texto="Aviso que no llega al analista de la cámara")]
    item(items, "f6")["texto_original"] = "Falla la alarma de temperatura de la cámara sin aviso al analista"
    ra = ids_de(items, pq(d))["f6"]
    h, fx = hall(items, d=d)
    assert ("severidad_bajo_piso", ra) in claves(h) and fx[("severidad_bajo_piso", ra)]["aplicar"] == [("item", "f6", "S", 4)]


# ── una exclusion no saltea el piso ──────────────────────────────────────────

def test_urs_de_un_tema_con_piso_cerrado_con_una_exclusion_dispara_sin_correccion():
    d = docs(extra=[URS_ALARMA])
    items = items_base() + [trd.exclusion("f6", ("URS-005",), grupo="Accesos")]
    h, fx = hall(items, d=d)
    assert claves(h) == {("exclusion_con_piso", "URS-005")} and fx == {}


def test_urs_con_piso_con_riesgo_o_urs_sin_piso_excluido_no_dispara():
    d = docs(extra=[URS_ALARMA])
    items = items_base() + [trd.riesgo("f6", ("URS-005",), "Accesos", 4, 2, 2, 2, 2, tanda="T05", orden=2, texto="Aviso que no llega al analista de la cámara"),
                            trd.exclusion("f7", ("URS-005",), grupo="Accesos")]           # tambien lo cubre un riesgo: no queda sin riesgo
    assert claves(hall(items, d=d)[0]) == {("exclusion_indebida", "URS-005")}                   # pero excluir lo que tiene riesgo se avisa
    items = [i for i in items_base() if i["id"] != "f5"] + [trd.exclusion("f6", ("URS-NF-002",), grupo="Desempeño")]
    assert hall(items)[0] == []


# ── toda brecha del HLRA y todo punto abierto del URS termina en un riesgo ────────────────────────

def _sin_brecha():
    items = items_base()
    items[0]["campos"]["gap"] = ""
    return items


def test_brecha_sin_riesgo_dispara_sin_correccion():
    h, fx = hall(_sin_brecha())
    assert claves(h) == {("brecha_sin_riesgo", "GAP-001")} and fx == {}


def test_brecha_vinculada_a_un_riesgo_no_dispara():
    assert hall(items_base())[0] == []


def test_brecha_de_un_riesgo_descartado_no_cuenta():
    items = items_base()
    items[0]["estado"] = "descartado"
    assert ("brecha_sin_riesgo", "GAP-001") in claves(hall(items)[0])


def test_punto_abierto_del_urs_sin_riesgo_dispara_y_vinculado_no():
    d = docs()
    d["URS"]["secciones"].append({"tipo": "tabla", "titulo": rav._af.TITULO_PUNTOS, "columnas": ["Punto abierto", "Fuentes"],
                                  "filas": [["El manual fija un plazo de baja y el procedimiento fija otro", "MAN | SOP"]]})
    assert fu_urs.urs_de_documento(d["URS"])["puntos_abiertos"]
    assert claves(hall(items_base(), d=d)[0]) == {("brecha_sin_riesgo", "PA-001")}
    items = items_base()
    items[1]["campos"]["gap"] = "PA-001"
    assert hall(items, d=d)[0] == []


def test_sin_hlra_ni_puntos_no_hay_brechas():
    d = docs()
    d.pop("HLRA")
    assert "brecha_sin_riesgo" not in codigos(hall(_sin_brecha(), d=d)[0])


# ── la brecha del HLRA y su punto abierto del URS son una sola ────────────────

def _docs_par(punto="Las fuentes difieren sobre si la copia de seguridad está documentada o no"):
    d = docs()
    d["URS"]["secciones"].append({"tipo": "tabla", "titulo": rav._af.TITULO_PUNTOS, "columnas": ["Punto abierto", "Fuentes"],
                                  "filas": [[punto, "MAN | SOP"]]})
    return d


@pytest.mark.parametrize("citado", ["GAP-001", "PA-001"])
def test_la_brecha_y_su_punto_abierto_quedan_cubiertos_con_cualquiera_de_los_dos(citado):
    items = _sin_brecha()
    items[0]["campos"]["gap"] = citado
    assert "brecha_sin_riesgo" not in codigos(hall(items, d=_docs_par())[0])


def test_la_brecha_y_su_punto_abierto_sin_riesgo_se_cuentan_una_vez():
    h = hall(_sin_brecha(), d=_docs_par())[0]
    assert claves(h) == {("brecha_sin_riesgo", "GAP-001")}


def test_una_brecha_y_un_punto_abierto_de_otro_tema_se_cuentan_aparte():
    h = hall(_sin_brecha(), d=_docs_par("El manual fija un plazo de baja y el procedimiento fija otro"))[0]
    assert claves(h) == {("brecha_sin_riesgo", "GAP-001"), ("brecha_sin_riesgo", "PA-001")}


def test_la_exclusion_de_un_requisito_accesorio_de_un_tema_con_piso_no_dispara():
    d = docs(extra=[_fila_urs("URS-005", "MAN §1 (pág. 1)", "conservar los legajos de formación del personal", "M", "MEDIO")])
    assert hall(items_base() + [trd.exclusion("f6", ("URS-005",), grupo="Accesos")], d=d)[0] == []


# ── control circular ─────

PELIGRO_PROPIO = "La muestra no se registra con su código único y se pierde"
CONTROL_PROPIO = "El sistema registra cada muestra con su código único"


def _circular(**kw):
    items = _con_f1(control=CONTROL_PROPIO, **kw)
    item(items, "f1")["texto"] = PELIGRO_PROPIO
    return items


def test_control_circular_dispara_con_la_correccion_de_volver_al_inicial_y_sin_bucle():
    items = _circular(P=3, D=3, Pres=3, Dres=2)
    h, fx = hall(items)
    k = ("control_circular", "RA-001")
    assert claves(h) == {k}
    assert fx[k]["aplicar"] == [("item", "f1", "Dres", 3)]
    corregido = av.aplicar_items(items, pasos_de(fx, k), pq(docs()), PERFIL)
    assert hall(corregido) == ([], {})


def test_control_circular_sin_bajar_nada_o_con_mitigacion_aceptada_no_dispara():
    assert hall(_circular(P=3, D=3, Pres=3, Dres=3))[0] == []
    items = _circular(P=3, D=3, Pres=2, Dres=2, confirmado={"mitigacion": "aceptada"})
    item(items, "f1")["campos"]["mitigacion"] = "Doble revisión de cada alta"
    assert "control_circular" not in codigos(hall(items)[0])


# ── la brecha de respaldo se evalua en el IRA ─────

def _con_brecha(titulo, motivo):
    d = docs()
    d["URS"]["secciones"].append({"tipo": "tabla", "titulo": rav._af.TITULO_PUNTOS, "columnas": ["Punto abierto", "Fuentes"], "filas": [[titulo, "MAN"]]})
    items = [i for i in items_base() if i["id"] != "f5"] + [trd.exclusion("f6", ("URS-NF-002",), grupo="Desempeño")]
    item(items, "f6")["texto"] = motivo
    return claves(hall(items, d=d)[0])


def test_brecha_de_copia_de_seguridad_excluida_al_ira_no_se_reclama():
    k = ("brecha_sin_riesgo", "PA-001")
    ira = "La copia de seguridad de los datos se evalúa en el IRA del sistema"
    assert k not in _con_brecha("No está definido quién prueba la restauración de la copia de seguridad", ira)
    assert k in _con_brecha("No está definido quién prueba la restauración de la copia de seguridad", "Requisito sin efecto sobre el producto")
    assert k in _con_brecha("No está definido quién prueba la restauración de la copia de seguridad", "La red del depósito se evalúa en el IRA del sistema")
    assert k in _con_brecha("El pedido se anula sin respaldo de un motivo escrito", ira)
    assert k not in _con_brecha("Respaldo sin función propia en el sistema", ira)


# ── control circular contra el requisito trazado ─────

def test_un_control_que_repite_el_requisito_vuelve_al_inicial_sin_negacion_literal():
    items = _con_f1(control=CONTROL_PROPIO, P=3, D=3, Pres=3, Dres=2)
    item(items, "f1")["texto"] = "Dos frascos quedan con el mismo código y se confunde cada muestra"
    h, fx = hall(items)
    k = ("control_circular", "RA-001")
    assert claves(h) == {k} and fx[k]["aplicar"] == [("item", "f1", "Dres", 3)]
    assert hall(av.aplicar_items(items, pasos_de(fx, k), pq(docs()), PERFIL)) == ([], {})


# ── exclusiones que no se sostienen ─────

MOTIVO_IRA = "Requisito de infraestructura: se evalúa en el IRA del sistema"


def test_exclusion_por_el_IRA_de_un_requisito_funcional_se_avisa():
    items = [i for i in items_base() if i["id"] != "f5"] + [trd.exclusion("f6", ("URS-NF-002",), grupo="Desempeño", texto=MOTIVO_IRA)]
    h, fx = hall(items)
    assert claves(h) == {("exclusion_indebida", "URS-NF-002")} and fx == {}


def test_exclusion_por_el_IRA_de_un_requisito_de_respaldo_no_se_avisa():
    d = docs(extra=[_fila_urs("URS-005", "MAN §1 (pág. 1)", "hacer una copia de seguridad de la base cada noche", "M", "ALTO")])
    assert hall(items_base() + [trd.exclusion("f6", ("URS-005",), grupo="Accesos", texto=MOTIVO_IRA)], d=d)[0] == []


def test_exclusion_de_un_requisito_de_roles_se_avisa():
    d = docs(extra=[_fila_urs("URS-005", "MAN §1 (pág. 1)", "asignar permisos distintos a cada rol de usuario", "M", "ALTO")])
    assert claves(hall(items_base() + [trd.exclusion("f6", ("URS-005",), grupo="Accesos")], d=d)[0]) == {("exclusion_indebida", "URS-005")}


def test_exclusion_de_un_requisito_con_riesgo_se_avisa_y_se_quita_del_listado():
    d = docs(extra=[_fila_urs("URS-005", "MAN §1 (pág. 1)", "imprimir la etiqueta del frasco", "M", "MEDIO")])
    items = items_base() + [trd.exclusion("f6", ("URS-001", "URS-005"), grupo="Accesos")]
    h, fx = hall(items, d=d)
    k = ("exclusion_indebida", "URS-001")
    assert claves(h) == {k} and fx[k]["aplicar"] == [("item", "f6", "urs", ["URS-005"])]
    assert hall(av.aplicar_items(items, pasos_de(fx, k), pq(d), PERFIL), d=d) == ([], {})


# ── residual esperado y grupos de aceptacion ─────────────────────────────────

ESPERADO = "esperado_calculo"


def _grupos():
    """El escenario base mas un riesgo de cada grupo de aceptacion (los dos primeros agregados llevan cuenta esperada)."""
    def nuevo(fid, S, P, D, mitigacion="", orden=0):
        conf = {"mitigacion": "aceptada"} if mitigacion else {}
        return trd.riesgo(fid, ("URS-001",), "Registro de muestras", S, P, D, P, D, control="", origenes=(), mitigacion=mitigacion, confirmado=conf,
                          orden=orden, texto=f"Acceso de una persona dada de baja que sigue activo en la cuenta {fid}")
    return items_base() + [nuevo("g1", 4, 3, 3, "Bloquear la cuenta y revisar cada semana", 1), nuevo("g2", 4, 3, 3, "Capacitar al personal", 2),
                           nuevo("g3", 3, 2, 2, orden=3)]


def test_un_ra_armado_con_todos_los_grupos_no_marca_nada_nuevo():
    items = _grupos()
    assert hall(items)[0] == []
    doc = armado(items, pq(docs()))["documento"]
    assert av.numeros_sin_declarar(doc, rav.DECLARACION, [i["texto"] for i in items] + ["usuario1"]) == []


def test_el_criterio_lista_lo_que_falta_mitigar_y_lo_no_aceptado():
    items = _grupos()
    ids = ids_de(items, pq(docs()))
    h, _fx = ver(items, todos=True)
    listados = {x["donde"] for x in h if x["codigo"] == "criterio_de_aceptacion_incumplido"}
    assert {ids["g2"], ids["g3"]} <= listados and ids["g1"] not in listados
    propios = {f["id"] for f in filas(armado(items, pq(docs()))["documento"]) if f["RR"] > 8 and "mitigacion" not in f}
    assert propios <= listados


@pytest.mark.parametrize("cambio", [
    lambda f: f.update(RREsperado=f["RREsperado"] - 1), lambda f: f.update(PresEsperado=3), lambda f: f.update(DresEsperado=1),
    lambda f: f.update(nivelEsperado="BAJO"), lambda f: f.update(RREsperado=str(f["RREsperado"])), lambda f: f.pop("nivelEsperado"),
    lambda f: [f.pop(k) for k in ("PresEsperado", "DresEsperado", "RREsperado", "nivelEsperado")]])
def test_esperado_alterado_o_faltante_dispara_sin_correccion(cambio):
    items = _grupos()
    a = armado(items, pq(docs()))
    doc = copy.deepcopy(a["documento"])
    ident = a["ids"]["g1"]
    cambio(fila(doc, ident))
    h, fx = hall(items, doc=doc, arm=a)
    assert (ESPERADO, ident) in claves(h) and (ESPERADO, ident) not in fx


def test_esperado_sobrante_dispara():
    items = _grupos()
    a = armado(items, pq(docs()))
    for item_id in ("g3", "f1"):                       # sin mitigacion; con el residual ya bajado
        doc = copy.deepcopy(a["documento"])
        fila(doc, a["ids"][item_id])["RREsperado"] = 4
        assert (ESPERADO, a["ids"][item_id]) in claves(hall(items, doc=doc, arm=a)[0]), item_id


def test_el_esperado_se_recalcula_sin_las_cuentas_del_armador(monkeypatch):
    monkeypatch.setattr(ca, "esperado", lambda it, p: {})
    items = _grupos()
    ids = ids_de(items, pq(docs()))
    h, _fx = hall(items)
    assert {(ESPERADO, ids["g1"]), (ESPERADO, ids["g2"])} <= claves(h)
