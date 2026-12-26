"""Redactor del RA: consolidacion del analisis completo (una lectura con el modelo de todo el RA). El modelo solo devuelve referencias, valores
cerrados y citas; todo lo que cambia lo decide el servidor. Falla cerrada: sin lectura queda un hallazgo visible. Datos inventados (LIMS
Prueba), proveedor simulado."""
import copy
import dataclasses
import json
import re

import pytest

from agentes import config, redactor_base_almacen as alm, redactor_perfil_ra as pra, redactor_ra_consolidar as cons, redactor_ra_modelo as mod
from agentes import redactor_ra_tandas as ta, redactor_urs_fuentes as fu
from agentes.proveedor import ProveedorSimulado
from test_redactor_base_trabajo import Mundo
from test_redactor_ra_modelo import P, riesgo, salida

MODELO = "claude-sonnet-5-5"
MARCA = "ZZMARCA"
TEXTO_A = "La anulacion de un resultado exige escribir el motivo en la planilla de control"
TEXTO_B = "La anulacion de un resultado se hace sin escribir ningun motivo cuando hay apuro"


def _p():
    p = copy.deepcopy(P)
    p["frs"]["requisitos"][0]["texto"] = TEXTO_A
    p["frs"]["requisitos"][1]["texto"] = TEXTO_B
    return p


def _campos(urs=("URS-001",), **kw):
    base = {"urs": list(urs), "control": "", "mitigacion": "", "S_propuesta": 3, "P_propuesta": 2, "D_propuesta": 2, "Pres_propuesta": 2,
            "Dres_propuesta": 2, "respaldo_residual": "ninguno", "fundamento": "Fundamento de prueba del riesgo", "gap": "", "fc": "",
            "origen_peligro": [{"tipo": "urs", "ref": urs[0]}], "contradiccion": False}
    base.update(kw)
    return base


def _fila(ident, texto="Un resultado se anula sin dejar motivo y se pierde el dato original", origenes=(), estado="propuesto", **kw):
    return {"id": ident, "tanda": "T01", "grupo": "Registro", "clase": "riesgo", "estado": estado, "texto": texto, "origenes": list(origenes), "campos": _campos(**kw), "confirmado": {}}


def _excl(ident, urs="URS-003", motivo="No tiene un modo de falla funcional propio"):
    return {"id": ident, "clase": "exclusion", "estado": "propuesto", "texto": motivo, "origenes": [], "confirmado": {},
            "campos": {"urs": [urs], "marcador": False}}


def _resp(**kw):
    base = {"duplicados": [], "exclusiones_a_revisar": [], "controles_por_fila": [], "contradicciones": [], "circulares": []}
    base.update(kw)
    return base


def _por_fila(rid, *candidatos):
    return {"fila": rid, "candidatos": [{"origen": o, "cita": c} for o, c in candidatos]}


def _completa(respuesta, rids):
    """La respuesta con una entrada vacia por cada fila sin control que no traiga la suya."""
    if not isinstance(respuesta, dict) or "controles_por_fila" not in respuesta:
        return respuesta
    ya = {x["fila"] for x in respuesta["controles_por_fila"]}
    return {**respuesta, "controles_por_fila": list(respuesta["controles_por_fila"]) + [_por_fila(r) for r in rids if r not in ya]}


def _completar_solo(proveedor):
    """El simulado contesta la pregunta fila por fila con lo que cada pedido exige: las pruebas solo escriben los candidatos."""
    pedir = proveedor.pedir

    def resolver(**kw):
        rids = re.findall(r'<riesgo id="(r\d+)"[^>]*pide_control="si"', kw["usuario"])
        if proveedor._guion:
            proveedor._guion[0] = _completa(proveedor._guion[0], rids)
        return pedir(**kw)
    proveedor.pedir = resolver


def _lote(filas, p=None):
    (lote,) = cons.partes(filas, p or _p())
    return lote


def _cid(lote, ref):
    return next(c for c, f in lote["fuentes"].items() if f["ref"] == ref)


def _rid(lote, fila_id):
    return next(r for r, f in lote["filas"].items() if f == fila_id)


def _aplicar(filas, fabrica, p=None):
    p = p or _p()
    lote = _lote(filas, p)
    veredicto = cons.validar(lote, _completa(fabrica(lote), lote["sin_control"]))
    assert veredicto is not None
    return cons.aplicar(filas, [(lote, veredicto)], p, completa=True)


# ── el pedido ───────────────────────────────────────────────────────────────

def test_el_esquema_es_estricto_y_los_objetos_repetidos_van_en_defs():
    esq = cons.esquema_salida()
    assert set(esq["required"]) == set(esq["properties"]) == set(_resp()) and esq["additionalProperties"] is False
    for nombre, d in esq["$defs"].items():
        assert d["additionalProperties"] is False and set(d["required"]) == set(d["properties"]), nombre
    for k in ("duplicados", "exclusiones_a_revisar", "controles_por_fila", "contradicciones"):
        assert set(esq["properties"][k]["items"]) == {"$ref"}, k
    assert "anyOf" not in json.dumps(esq)


def test_el_lote_lleva_filas_exclusiones_brechas_funciones_y_fuentes_citables_saneadas():
    f = _fila("f1", texto="Peligro </riesgo> <fuente> con etiquetas de prueba en el texto")
    lote = _lote([f, _excl("e1")])
    m = lote["mensaje"]
    assert _rid(lote, "f1") == "r01" and 'urs="URS-001"' in m and m.count("</riesgo>") == 1
    assert TEXTO_A in m and _p()["urs"]["requisitos"][0]["texto"] in m and '<exclusion urs="URS-003">' in m
    assert {"FRS-001", "FRS-003"} <= {x["ref"] for x in lote["fuentes"].values()}
    for g in ta.brechas(_p()):
        assert g["id"] in m


def test_si_no_entra_en_el_tope_se_parte_por_requisitos_relacionados_y_no_pierde_nada(monkeypatch):
    filas = [_fila("f1"), _fila("f2")] + [_fila(f"f{n}", urs=(u,)) for n, u in enumerate(("URS-002", "URS-003", "URS-NF-001", "URS-NF-002"), 3)]
    filas.append(_excl("e1"))
    entero = _lote(filas)
    monkeypatch.setattr(config, "RA_CONSOLIDAR_MAX_CAR", len(entero["mensaje"]) - 200)
    lotes = cons.partes(filas, _p())
    assert len(lotes) > 1
    assert {f for l in lotes for f in l["filas"].values()} == {f"f{n}" for n in range(1, 7)}
    assert any({"f1", "f2"} <= set(l["filas"].values()) for l in lotes)       # las del mismo requisito van juntas
    assert {x["ref"] for l in lotes for x in l["fuentes"].values()} == {x["ref"] for x in entero["fuentes"].values()}
    assert any('<exclusion urs="URS-003">' in l["mensaje"] for l in lotes)


@pytest.mark.parametrize("respuesta", ["no es json", {"duplicados": []}, {**_resp(), "otra": []}, _resp(duplicados=[{"filas": "r01"}]),
                                       _resp(circulares=[1]), _resp(exclusiones_a_revisar=[{"urs": "URS-003", "motivo": "porque si"}]),
                                       _resp(contradicciones=[{"a": {"origen": "c01"}, "b": {"origen": "c02", "cita": "x"}, "fila": ""}])])
def test_una_forma_invalida_no_se_acepta(respuesta):
    assert cons.validar(_lote([_fila("f1")]), respuesta) is None


def test_verificar_reintenta_una_vez_la_forma_y_falla_cerrado():
    lote = _lote([_fila("f1")])
    bien = _completa(_resp(), lote["sin_control"])
    prov = ProveedorSimulado([{"duplicados": []}, bien])
    r = cons.verificar_lote(lote, prov, modelo=MODELO)
    assert r["resultado"] == "verificado" and r["uso"]["intentos"] == 2
    r = cons.verificar_lote(lote, ProveedorSimulado([{"x": 1}, {"x": 1}]), modelo=MODELO)
    assert r["resultado"] == "error_contrato" and r["veredicto"] is None
    r = cons.verificar_lote(lote, ProveedorSimulado([{"_error": "limite"}]), modelo=MODELO)
    assert r["resultado"] == "error_proveedor" and r["error"]["codigo"] == "limite"
    r = cons.verificar_lote(lote, ProveedorSimulado([bien]), modelo=MODELO, tope_usd=0.0)
    assert r["resultado"] == "tope" and r["uso"]["intentos"] == 0


# ── la pregunta por el control, fila por fila ────────────────────────────

def test_el_pedido_marca_las_filas_sin_control_y_la_respuesta_debe_traerlas_todas():
    con = _fila("f2", control="El sistema avisa cuando un pedido queda repetido", origenes=[{"tipo": "frs", "ref": "FRS-001"}])
    lote = _lote([_fila("f1"), con, _fila("f3"), _fila("f4", estado="descartado"), _excl("e1")])
    assert lote["sin_control"] == [_rid(lote, "f1"), _rid(lote, "f3")]
    assert lote["mensaje"].count('pide_control="si"') == 2
    bien = [_por_fila("r01"), _por_fila(_rid(lote, "f3"), ("c01", "x" * 20), ("c02", "y" * 20))]
    assert cons.validar(lote, _resp(controles_por_fila=bien)) is not None
    for mala in (bien[:1], bien + [_por_fila("r01")], bien + [_por_fila("r02")], bien + [_por_fila("r99")],
                 [bien[0], _por_fila("r03", ("c01", "a"), ("c02", "b"), ("c03", "c"))], [bien[0], {"fila": "r03"}]):
        assert cons.validar(lote, _resp(controles_por_fila=mala)) is None, mala


def test_los_dos_candidatos_de_una_fila_quedan_avisados_cada_uno_con_su_fuente():
    r = _aplicar([_fila("f1")], lambda l: _resp(controles_por_fila=[_por_fila(
        "r01", (_cid(l, "FRS-001"), "exige escribir el motivo"), (_cid(l, "FRS-003"), "sin escribir ningun motivo"))]))
    avisos = r["campos"]["f1"][0]["consolidacion"]
    assert [(a["c"], a["origen"]["ref"]) for a in avisos] == [("control_no_aprovechado", "FRS-001"), ("control_no_aprovechado", "FRS-003")]
    assert mod.campos_ok(r["campos"]["f1"][0])


def test_las_instrucciones_piden_el_control_de_cada_fila_y_no_desalientan_proponerlo():
    t = cons.texto_sistema()
    assert "controles_por_fila" in t and "controles_omitidos" not in t and 'pide_control="si"' in t
    cierre = t.strip().splitlines()[-1]
    assert "salvo" in cierre and "controles_por_fila" in cierre


# ── lo que hace el servidor ─────────────────────────────────────────────────

def test_los_duplicados_se_fusionan_en_la_primera_con_el_maximo_y_la_union():
    a = _fila("f1", S_propuesta=3, P_propuesta=1, Pres_propuesta=1, D_propuesta=2, Dres_propuesta=2,
              origen_peligro=[{"tipo": "urs", "ref": "URS-001"}])
    b = _fila("f2", urs=("URS-002",), S_propuesta=5, P_propuesta=3, Pres_propuesta=3, D_propuesta=3, Dres_propuesta=3, gap="GAP-01",
              origenes=[{"tipo": "frs", "ref": "FRS-003"}], origen_peligro=[{"tipo": "frs", "ref": "FRS-003"}])
    r = _aplicar([a, b], lambda l: _resp(duplicados=[{"filas": [_rid(l, "f2"), _rid(l, "f1")]}]))
    assert r["descartar"] == [("f2", "f1")]
    campos, origenes = r["campos"]["f1"]
    assert (campos["S_propuesta"], campos["P_propuesta"], campos["D_propuesta"]) == (5, 3, 3)
    assert (campos["Pres_propuesta"], campos["Dres_propuesta"]) == (3, 3)      # no bajaba: sigue sin bajar con el inicial nuevo
    assert campos["urs"] == ["URS-001", "URS-002"] and campos["gap"] == "GAP-01" and mod.campos_ok(campos)
    assert [o["ref"] for o in campos["origen_peligro"]] == ["URS-001", "FRS-003"] and [o["ref"] for o in origenes] == ["FRS-003"]
    assert r["informe"]["fusiones"] == [{"en": "f1", "n": 1}] and {"c": "fusionada", "n": 1} in campos["consolidacion"]


def test_dos_filas_con_brechas_o_funciones_distintas_no_se_fusionan_y_queda_avisado():
    for clave, x, y in (("gap", "GAP-01", "GAP-02"), ("fc", "FC-01", "FC-02")):
        a, b = _fila("f1", **{clave: x}), _fila("f2", **{clave: y})
        r = _aplicar([a, b], lambda l: _resp(duplicados=[{"filas": [_rid(l, "f1"), _rid(l, "f2")]}]))
        assert r["descartar"] == [] and r["informe"]["fusiones"] == [], clave
        assert {"c": "duplicado_sin_fusionar"} in r["campos"]["f2"][0]["consolidacion"], clave


def test_una_baja_ya_leida_se_conserva_al_fusionar():
    a = _fila("f1", control="algo", P_propuesta=2, Pres_propuesta=1, respaldo_residual="control")
    b = _fila("f2", P_propuesta=3, Pres_propuesta=3)
    campos = _aplicar([a, b], lambda l: _resp(duplicados=[{"filas": [_rid(l, "f1"), _rid(l, "f2")]}]))["campos"]["f1"][0]
    assert (campos["P_propuesta"], campos["Pres_propuesta"]) == (3, 1)


def test_no_se_fusiona_con_ids_inventados_con_una_sola_fila_ni_dejando_un_requisito_sin_cubrir():
    filas = [_fila("f1"), _fila("f2", urs=("URS-002",))]
    r = _aplicar(filas, lambda l: _resp(duplicados=[{"filas": ["r01", "r99"]}, {"filas": ["r02", "r02"]}]))
    assert r["descartar"] == []
    llena = _fila("f1")
    llena["campos"]["urs"] = ["URS-001", "URS-002", "URS-003"]
    otra = _fila("f2")
    otra["campos"]["urs"] = ["URS-NF-001"]
    r = _aplicar([llena, otra], lambda l: _resp(duplicados=[{"filas": ["r01", "r02"]}]))
    assert r["descartar"] == [] and {"c": "duplicado_sin_fusionar"} in r["campos"]["f2"][0]["consolidacion"]


def test_una_fila_ya_decidida_no_se_toca():
    r = _aplicar([_fila("f1"), _fila("f2", estado="aceptado")], lambda l: _resp(duplicados=[{"filas": ["r01", "r02"]}], circulares=["r02"]))
    assert r["descartar"] == [] and "f2" not in r["campos"]


def test_el_control_circular_vuelve_al_inicial_con_motivo_en_codigo():
    a = _fila("f1", control="El programa valida el dato", P_propuesta=3, Pres_propuesta=1, D_propuesta=3, Dres_propuesta=2,
              respaldo_residual="control")
    campos = _aplicar([a], lambda l: _resp(circulares=["r01"]))["campos"]["f1"][0]
    assert (campos["Pres_propuesta"], campos["Dres_propuesta"]) == (3, 3)
    assert campos["recorte"] == {"motivo": "consolidacion_misma_funcion", "Pres": 1, "Dres": 2} and mod.campos_ok(campos)
    assert {"c": "circular"} in campos["consolidacion"]


def test_el_control_omitido_solo_avisa_si_la_cita_esta_en_la_fuente():
    def fabrica(cita):
        return lambda l: _resp(controles_por_fila=[_por_fila("r01", (_cid(l, "FRS-001"), cita))])
    r = _aplicar([_fila("f1")], fabrica("exige escribir el motivo"))
    campos = r["campos"]["f1"][0]
    (aviso,) = campos["consolidacion"]
    assert aviso["c"] == "control_no_aprovechado" and aviso["fuente"] == "FRS-001" and aviso["cita"] == "exige escribir el motivo"
    assert (campos["Pres_propuesta"], campos["control"]) == (2, "") and mod.campos_ok(campos)       # la persona decide
    assert _aplicar([_fila("f1")], fabrica("pide una segunda firma"))["campos"] == {}


def _contradiccion(fila, cita_a="exige escribir el motivo", cita_b="sin escribir ningun motivo"):
    return lambda l: _resp(contradicciones=[{"a": {"origen": _cid(l, "FRS-001"), "cita": cita_a},
                                             "b": {"origen": _cid(l, "FRS-003"), "cita": cita_b}, "fila": fila}])


def test_una_contradiccion_sin_fila_queda_como_hallazgo_con_las_dos_citas():
    r = _aplicar([_fila("f1")], _contradiccion(""))
    (c,) = r["informe"]["contradicciones"]
    assert c["fila"] == "" and (c["a"]["fuente"], c["b"]["fuente"]) == ("FRS-001", "FRS-003")
    trabajo = {"progreso": [{"tanda": "CONSOLIDA", "resultado": "consolidado", **r["informe"]}]}
    assert cons.hallazgos(trabajo, []) == [("contradiccion_sin_riesgo", "C1")]


def test_una_contradiccion_tratada_por_una_fila_la_marca_y_suma_las_dos_citas():
    r = _aplicar([_fila("f1")], _contradiccion("r01"))
    campos = r["campos"]["f1"][0]
    assert campos["contradiccion"] is True and [o["ref"] for o in campos["origen_peligro"]] == ["URS-001", "FRS-001", "FRS-003"]
    assert r["informe"]["contradicciones"][0]["fila"] == "f1" and mod.campos_ok(campos)


def test_una_contradiccion_inventada_no_se_registra_y_la_marca_sin_confirmar_se_avisa():
    a = _fila("f1", contradiccion=True)
    r = _aplicar([a], _contradiccion("r01", cita_b="nunca se anula un resultado"))
    assert r["informe"]["contradicciones"] == []
    assert {"c": "contradiccion_no_confirmada"} in r["campos"]["f1"][0]["consolidacion"]
    r = _aplicar([a], _contradiccion("r01"))
    assert {"c": "contradiccion_no_confirmada"} not in r["campos"]["f1"][0]["consolidacion"]


def test_la_exclusion_a_revisar_se_senala_y_es_un_hallazgo_sin_cambiarla():
    e = _excl("e1")
    r = _aplicar([_fila("f1"), e], lambda l: _resp(exclusiones_a_revisar=[{"urs": "URS-003", "motivo": "funcion_central"},
                                                                         {"urs": "URS-099", "motivo": "funcion_central"}]))
    campos = r["campos"]["e1"][0]
    assert campos == {"urs": ["URS-003"], "marcador": False, "consolidacion": [{"c": "exclusion_indebida", "m": "funcion_central"}]}
    assert mod.campos_ok(campos) and r["descartar"] == []
    trabajo = {"progreso": [{"tanda": "CONSOLIDA", "resultado": "consolidado", **r["informe"]}]}
    assert cons.hallazgos(trabajo, [{**e, "campos": campos, "estado": "aceptado"}]) == [("exclusion_indebida", "URS-003")]
    assert cons.hallazgos(trabajo, []) == []                                    # descartada: no entra, no hay hallazgo


def test_severidad_dispar_entre_filas_del_mismo_requisito_y_origen_sin_cambiar_valores():
    origen = [{"tipo": "frs", "ref": "FRS-001"}]
    r = _aplicar([_fila("f1", S_propuesta=3, origen_peligro=origen), _fila("f2", S_propuesta=5, origen_peligro=origen),
                  _fila("f3", urs=("URS-002",), S_propuesta=4, origen_peligro=origen)], lambda l: _resp())
    assert set(r["campos"]) == {"f1", "f2"}
    assert all({"c": "severidad_dispar"} in c["consolidacion"] and c["S_propuesta"] in (3, 5) for c, _o in r["campos"].values())


def test_sin_consolidacion_hay_un_hallazgo_visible():
    assert cons.hallazgos({"progreso": []}, []) == [("consolidacion_no_realizada", "0")]
    assert cons.hallazgos({"progreso": [{"tanda": "CONSOLIDA", "resultado": "no_realizada"}]}, []) == [("consolidacion_no_realizada", "0")]


def test_una_contradiccion_entre_la_ficha_y_otra_fuente_se_acepta_con_sus_dos_lados():
    p = _p()
    p["ficha"] = {"interfaces": [{"ref": "interfaces.0", "nombre": "Balanza", "sentido": "entrada", "datos": "peso con dos decimales",
                                  "situacion": "activa"}]}
    lote = _lote([_fila("f1")], p)
    assert 'tipo="ficha"' in lote["mensaje"] and "interfaces.0" in {x["ref"] for x in lote["fuentes"].values()}
    r = _aplicar([_fila("f1")], lambda l: _resp(contradicciones=[{
        "a": {"origen": _cid(l, "interfaces.0"), "cita": "peso con dos decimales"},
        "b": {"origen": _cid(l, "FRS-001"), "cita": "exige escribir el motivo"}, "fila": "r01"}]), p)
    campos = r["campos"]["f1"][0]
    assert campos["contradiccion"] is True and {"tipo": "ficha", "ref": "interfaces.0"} in campos["origen_peligro"]
    assert "ficha" in cons.texto_sistema().lower()


# ── en el trabajo ───────────────────────────────────────────────────────────

def _mundo(tmp_path, guion, techo=5.0):
    perfil = dataclasses.replace(pra.PERFIL, residual=None, repesca=None, repesca_informada=None, rondas_repesca=0, marcadores=None, coherencia=None)
    plan = ta.particionar(_p())[:1]
    r1, r2 = riesgo(urs=["URS-001"]), riesgo(peligro="El mismo resultado queda anulado sin rastro y nadie puede saber cual era", urs=["URS-001"])
    m = Mundo(str(tmp_path / "ra.db"), [salida([r1, r2])] + guion, perfiles_de=lambda t: perfil)
    m.t._leer_fuentes = lambda db, pid, tipo: {"ok": True, "faltantes": [], "avisos": [], "paquete": _p()}
    _completar_solo(m.prov)
    m.crear(tipo="RA", plan=plan, techo=techo)
    m.db.execute("UPDATE redactor_trabajos SET huella_fuentes = ? WHERE id = ?", (fu.huella_paquete(_p()), m.tid))
    return m


def _correr(m):
    t = alm.tomar_siguiente(m.db, m.t._duenio)
    return m.t.ejecutar(t)


def _entrada(m):
    return next((p for p in alm.obtener(m.db, "P1", m.tid)["progreso"] if p["tanda"] == "CONSOLIDA"), None)


def test_el_trabajo_consolida_al_final_fusiona_y_registra_costo_reserva_y_bitacora(tmp_path):
    m = _mundo(tmp_path, [_resp(duplicados=[{"filas": ["r01", "r02"]}])])
    assert _correr(m) == "listo" and m.prov.llamadas == 2
    e = _entrada(m)
    assert e["resultado"] == "consolidado" and e["partes"] == 1 and e["costo_usd"] >= 0 and e["fusiones"][0]["n"] == 1
    filas = alm.filas_de(m.db, m.tid)
    descartada = next(f for f in filas if f["estado"] == "descartado")
    assert descartada["confirmado"]["_consolidacion"]["c"] == "duplicado_consolidacion"
    assert [f["campos"]["urs"] for f in filas if f["estado"] == "propuesto"] == [["URS-001"]]
    claves = [r["clave"].split(":")[1] for r in m.con.execute("SELECT clave FROM redactor_reservas").fetchall()]
    assert "C1" in claves
    assert m.con.execute("SELECT COUNT(*) AS n FROM agent_runs WHERE agente = 'redactor_ra_consolidar'").fetchone()["n"] == 1
    assert any(a == "redactor_ra_consolidacion" for a, _p_, _t in m.eventos)


@pytest.mark.parametrize("guion, causa", [([{"_error": "limite"}], "limite"), ([{"x": 1}, {"x": 1}], "contrato")])
def test_si_la_lectura_falla_el_trabajo_queda_listo_y_dice_que_no_se_hizo(tmp_path, guion, causa):
    m = _mundo(tmp_path, guion)
    assert _correr(m) == "listo"
    e = _entrada(m)
    assert e["resultado"] == "no_realizada" and e["causa"] == causa
    assert cons.hallazgos(alm.obtener(m.db, "P1", m.tid), []) == [("consolidacion_no_realizada", "0")]
    assert len(alm.filas_de(m.db, m.tid)) == 2


def test_sin_lugar_en_el_maximo_o_en_el_tope_del_proyecto_no_se_llama(tmp_path, monkeypatch):
    from agentes import lector_lecturas
    original = lector_lecturas.techo_usd
    monkeypatch.setattr(lector_lecturas, "techo_usd", lambda agente, *a: 99.0 if agente == cons.AGENTE else original(agente, *a))
    m = _mundo(tmp_path, [_resp()])
    assert _correr(m) == "listo" and m.prov.llamadas == 1 and _entrada(m)["causa"] == "maximo"


def test_un_trabajo_ya_consolidado_no_vuelve_a_llamar(tmp_path):
    m = _mundo(tmp_path, [_resp(), _resp()])
    assert _correr(m) == "listo" and m.prov.llamadas == 2
    m.db.execute("UPDATE redactor_trabajos SET estado = 'en_cola' WHERE id = ?", (m.tid,))
    assert _correr(m) == "listo" and m.prov.llamadas == 2


def test_ni_la_auditoria_ni_la_bitacora_ni_la_consola_llevan_texto(tmp_path, capsys):
    m = _mundo(tmp_path, [_resp(controles_por_fila=[_por_fila("r01", ("c01", MARCA))])])
    _correr(m)
    registrado = json.dumps([dict(r) for r in m.con.execute("SELECT * FROM agent_runs").fetchall()], default=str)
    assert MARCA not in registrado and TEXTO_A not in registrado and TEXTO_A not in json.dumps(m.eventos)
    salida_ = capsys.readouterr()
    assert TEXTO_A not in salida_.out + salida_.err


# ── la exclusion que el codigo no admite: requisito de criticidad alta que ningun riesgo traza ──

def _senaladas(r):
    return [(x["urs"], x["m"]) for x in r["informe"]["exclusiones"]]


@pytest.mark.parametrize("urs", ["URS-001", "URS-002"])          # CRITICO y ALTO
def test_un_requisito_de_criticidad_alta_excluido_y_sin_riesgo_se_senala_sin_que_el_modelo_lo_diga(urs):
    e = _excl("e1", urs=urs, motivo="Requisito de alcance: solo delimita lo que el sistema hace")
    r = _aplicar([_fila("f1", urs=("URS-003",)), e], lambda l: _resp())
    assert _senaladas(r) == [(urs, "funcion_central")]
    assert r["campos"]["e1"][0]["consolidacion"] == [{"c": "exclusion_indebida", "m": "funcion_central"}]
    assert r["informe"]["avisos"] == {"exclusion_indebida": 1}


@pytest.mark.parametrize("filas", [
    [_excl("e1", urs="URS-003")],                                                        # criticidad media
    [_fila("f1", urs=("URS-001",)), _excl("e1", urs="URS-001")],                         # una fila viva ya lo traza
    [_excl("e1", urs="URS-002", motivo="Requisito de infraestructura: se evalúa en el IRA del sistema.")]])
def test_no_se_senala_si_no_es_alta_si_un_riesgo_lo_traza_o_si_es_del_ira(filas):
    p = _p()
    if "IRA" in filas[0]["texto"]:
        p["urs"]["requisitos"][1]["texto"] = "respaldar la base de datos en el servidor cada dia"
    assert _senaladas(_aplicar(filas, lambda l: _resp(), p=p)) == []


def test_una_derivacion_al_ira_de_un_requisito_que_no_es_de_infraestructura_no_exime():
    e = _excl("e1", urs="URS-002", motivo="Se evalúa en el IRA del sistema.")
    assert _senaladas(_aplicar([e], lambda l: _resp())) == [("URS-002", "funcion_central")]


def test_el_marcador_sin_escribir_y_la_fila_ya_decidida_no_se_senalan():
    marcador = _excl("e1", urs="URS-001")
    marcador["campos"]["marcador"] = True
    decidida = {**_excl("e2", urs="URS-002"), "estado": "aceptado"}
    assert _senaladas(_aplicar([marcador, decidida], lambda l: _resp())) == []


def test_lo_que_el_modelo_ya_senalo_conserva_su_motivo_y_no_se_repite():
    e = _excl("e1", urs="URS-001")
    r = _aplicar([e], lambda l: _resp(exclusiones_a_revisar=[{"urs": "URS-001", "motivo": "ya_tiene_riesgos"}]))
    assert _senaladas(r) == [("URS-001", "ya_tiene_riesgos")] and r["informe"]["avisos"] == {"exclusion_indebida": 1}


def test_sin_lectura_del_documento_la_regla_de_criticidad_vale_igual():
    r = cons.aplicar([_excl("e1", urs="URS-001")], [], _p(), completa=False)
    assert _senaladas(r) == [("URS-001", "funcion_central")]


@pytest.mark.parametrize("grupo,texto", [
    ("Alcance", "seguir la autoclave desde el cierre de la puerta hasta la descarga, sin incluir el armado de la carga"),
    ("Disponibilidad y continuidad", "alojar el sistema en el servidor de la empresa")])
def test_un_requisito_que_solo_delimita_no_se_senala_ni_aunque_lo_pida_la_lectura(grupo, texto):
    p = _p()
    p["urs"]["requisitos"][0].update(grupo=grupo, texto=texto)
    e = _excl("e1", urs="URS-001")
    assert _senaladas(_aplicar([e], lambda l: _resp(), p=p)) == []
    r = _aplicar([e], lambda l: _resp(exclusiones_a_revisar=[{"urs": "URS-001", "motivo": "funcion_central"}]), p=p)
    assert _senaladas(r) == []
