"""Redactor del RA: el peligro cita su fuente, la contradiccion trae los dos lados y una brecha es un solo riesgo.
Datos inventados (LIMS Prueba), sin proveedor."""
import copy
import json

from agentes import redactor_perfil_ra as pr, redactor_ra_autoverificar as rav, redactor_ra_modelo as mod, redactor_ra_tandas as ta
import test_redactor_ra_documento as trd
from test_redactor_ra_modelo import P, T_ACC, T_REG, _p, riesgo, salida, ver


def _con_brecha():
    p = _p()
    p["hlra"]["gaps"] = [{"id": "GAP-001", "titulo": "Bloqueo de la cuenta sin aviso", "severidad": "ALTO", "norma": "", "seccion": 3}]
    return p


def _cita(tipo, ref):
    return {"tipo": tipo, "ref": ref}


# ── 1. el peligro cita su fuente ─────────────────────────────────────────────

def test_el_esquema_pide_las_citas_del_peligro_con_un_objeto_en_defs():
    esq = mod.esquema_salida()
    assert set(esq["$defs"]) >= {"cita"}
    assert esq["$defs"]["riesgo"]["properties"]["origen_peligro"] == {"type": "array", "items": {"$ref": "#/$defs/cita"}}
    assert "origen_peligro" in esq["$defs"]["riesgo"]["required"]
    assert esq["$defs"]["cita"]["properties"]["tipo"]["enum"] == ["manual", "mapa", "ficha", "frs", "urs", "gap"]
    assert json.dumps(esq).count('"#/$defs/cita"') == 1


def test_las_citas_validas_se_guardan_en_la_fila():
    citas = [_cita("urs", "URS-003"), _cita("manual", "d1:i3"), _cita("gap", "GAP-001")]
    v = ver([riesgo(origen_peligro=citas)], p=_con_brecha())
    assert v["descartados"] == {} and v["items"][0]["campos"]["origen_peligro"] == citas
    assert mod.campos_ok(v["items"][0]["campos"])


def test_sin_cita_o_con_una_cita_que_no_esta_en_el_mensaje_se_descarta_y_se_repesca():
    casos = (([], "peligro_sin_cita"), ([_cita("urs", "URS-099")], "ref_inexistente"), ([_cita("urs", "URS-001")], "ref_fuera_de_tanda"),
             ([_cita("manual", "zz")], "ref_inexistente"), ([_cita("manual", "d1:i1")], "ref_fuera_de_tanda"),
             ([_cita("gap", "GAP-009")], "ref_inexistente"), ([_cita("frs", "FRS-001")], "ref_fuera_de_tanda"),
             ([_cita("urs", "URS-003")] * 4, "forma"), ([_cita("norma", "x")], "forma"))
    for citas, motivo in casos:
        v = ver([riesgo(origen_peligro=citas)])
        assert v["descartados"] == {motivo: 1} and v["items"] == [], citas
        assert v["urs_descartados"] == {"URS-003": [motivo]}, citas
    assert "peligro_sin_cita" in mod.MOTIVOS_DESCARTE and "peligro_sin_cita" in mod.EXPLICACION_DE_MOTIVO


def _armado(items, p):
    return trd.armar(items, p)


def _premisas(texto, citas, p=None):
    p = p or trd._p()
    it = trd.riesgo("f1", texto=texto)
    if citas is not None:
        it["campos"]["origen_peligro"] = citas
    a = _armado([it], p)
    return rav.premisas({"items": [it], "paquete": p, "ids": a["ids"]})


def test_una_cita_que_no_sostiene_el_peligro_es_hallazgo_sin_correccion():
    malo = "La cuenta queda abierta 45 minutos y el registro de la muestra se pierde"
    assert _premisas(malo, [_cita("manual", "d1:i1")]) == [("premisa_sin_fuente", "RA-001")]
    assert _premisas("El dato de la muestra va al XYZ y se pierde", [_cita("urs", "URS-001")]) == [("premisa_sin_fuente", "RA-001")]
    ctx = {"items": [], "paquete": trd._p(), "ids": {}}
    assert rav.premisas(ctx) == [] and rav.premisas in rav.DECLARACION.calculos


def test_lo_que_las_fuentes_citadas_o_los_urs_trazados_dicen_sostiene_el_peligro():
    p = trd._p()
    p["documentos"][0]["items"][0]["detalle"] = "La sesión queda abierta 45 minutos"
    assert _premisas("La cuenta queda abierta 45 minutos y el registro se pierde", [_cita("manual", "d1:i1")], p) == []
    assert _premisas("El registro de la muestra se pierde sin aviso", [_cita("urs", "URS-001")]) == []


def test_una_fila_guardada_sin_citas_no_se_juzga_ni_se_rompe():
    assert _premisas("La cuenta queda abierta 45 minutos y el registro se pierde", None) == []
    a = _armado([trd.riesgo("f1")], trd._p())
    fila = trd.filas_fmea(a["documento"])[0]
    assert "origen" not in fila


def test_las_citas_van_a_la_revision_y_al_documento():
    p = trd._p()
    it = trd.riesgo("f1")
    it["campos"]["origen_peligro"] = [_cita("urs", "URS-001"), _cita("manual", "d1:i1"), _cita("manual", "no-existe")]
    a = _armado([it], p)
    origen = trd.filas_fmea(a["documento"])[0]["origen"]
    assert "URS-001" in origen and "MAN-X-001" in origen and "no-existe" not in origen
    publica = pr.fila_publica({**it, "decidido_por": None, "decidido_en": None}, p)
    assert publica["origen"] == origen and publica["campos"]["origen_peligro"]


# ── 2. una contradiccion trae los dos lados ─────────────────────────────────

def _dos_docs():
    p = trd._p()
    p["documentos"].append({"documento_id": "d2", "codigo": "SOP-X-002", "sigla": "SOP", "titulo": "Procedimiento", "version": "1",
                            "levantamiento_id": "l2", "items": [{"ref": "d2:i1", "nombre": "Alta manual", "detalle": "y", "modulo": "Registro",
                                                                  "decision": "usa", "tipo": "otro", "seccion": "2", "pagina": 1, "citas": []}]})
    p["documentos"][0]["items"].append({**p["documentos"][0]["items"][0], "ref": "d1:i2"})
    return p


def _contradicciones(citas, marcada=True):
    p = _dos_docs()
    it = trd.riesgo("f1")
    it["campos"].update({"origen_peligro": citas, "contradiccion": marcada})
    a = _armado([it], p)
    return rav.contradicciones({"items": [it], "paquete": p, "ids": a["ids"]})


def test_el_esquema_pide_si_el_riesgo_nace_de_una_contradiccion():
    r = mod.esquema_salida()["$defs"]["riesgo"]
    assert r["properties"]["contradiccion"] == {"type": "boolean"} and "contradiccion" in r["required"]
    assert ver([riesgo(contradiccion="si")])["descartados"] == {"forma": 1}
    v = ver([riesgo(contradiccion=True)])
    assert v["items"][0]["campos"]["contradiccion"] is True and mod.campos_ok(v["items"][0]["campos"])


def test_contradiccion_con_citas_de_un_solo_documento_es_hallazgo_con_salida():
    hallado = [("contradiccion_un_solo_lado", "RA-001")]
    assert _contradicciones([_cita("manual", "d1:i1")]) == hallado
    assert _contradicciones([_cita("manual", "d1:i1"), _cita("manual", "d1:i2")]) == hallado           # dos items del mismo documento
    assert _contradicciones([_cita("manual", "d1:i1"), _cita("gap", "GAP-001")]) == hallado            # la brecha no es un lado
    assert _contradicciones([]) == hallado
    assert rav.contradicciones in rav.DECLARACION.calculos


def test_contradiccion_con_dos_documentos_o_sin_marcar_no_es_hallazgo():
    assert _contradicciones([_cita("manual", "d1:i1"), _cita("manual", "d2:i1")]) == []
    assert _contradicciones([_cita("manual", "d1:i1"), _cita("urs", "URS-001")]) == []
    assert _contradicciones([_cita("manual", "d1:i1")], marcada=False) == []


def test_las_instrucciones_piden_los_dos_lados_de_una_contradiccion():
    t = mod.texto_sistema()
    assert "contradiccion" in t and "dos documentos distintos" in t


# ── 3. una brecha es un solo riesgo ─────────────────────────────────────────

LEJOS_A = "La copia de la base no se programa y ante una falla se pierden los asientos de las muestras"
LEJOS_B = "La etiqueta se imprime con el código de otra muestra y el analista procesa la equivocada"
LEJOS_C = "El aviso de vencimiento llega a una casilla que nadie abre y el reactivo se usa igual"


def test_dos_riesgos_de_la_misma_brecha_se_fusionan_aunque_el_texto_no_se_parezca():
    a = riesgo(urs=["URS-001"], peligro=LEJOS_A, gap="GAP-001", S=5, P=1, D=1, Pres=1, Dres=1)
    b = riesgo(urs=["URS-002"], peligro=LEJOS_B, gap="GAP-001", S=2, P=3, D=2, Pres=3, Dres=2, contradiccion=True)
    v = ver([a, b], tanda=T_REG)
    assert v["descartados"] == {"duplicado": 1} and len(v["items"]) == 1
    it = v["items"][0]
    assert it["texto"] == LEJOS_A and it["campos"]["urs"] == ["URS-001", "URS-002"] and it["campos"]["contradiccion"] is True
    assert [it["campos"][k + "_propuesta"] for k in ("S", "P", "D")] == [5, 3, 2]
    assert it["campos"]["origen_peligro"] == [_cita("urs", "URS-001"), _cita("urs", "URS-002")]


def test_brechas_distintas_con_el_mismo_texto_no_se_fusionan():
    p = _con_brecha()
    p["hlra"]["gaps"].append({**p["hlra"]["gaps"][0], "id": "GAP-002", "titulo": "Bloqueo de la cuenta sin registro"})
    v = ver([riesgo(gap="GAP-001"), riesgo(gap="GAP-002")], p=p)
    assert v["descartados"] == {} and len(v["items"]) == 2
    out, desc = mod.repetidos(v["items"], [], [])
    assert len(out) == 2 and desc == {}
    previa = {**copy.deepcopy(v["items"][0]), "id": "f1", "estado": "propuesto"}
    out, desc = mod.repetidos([v["items"][1]], [previa["texto"]], [], previas=[previa])
    assert out == [v["items"][1]] and desc == {}


def test_la_fila_de_otra_tanda_recibe_urs_citas_origenes_y_valores():
    previa = ver([riesgo(urs=["URS-003"], peligro=LEJOS_C, gap="GAP-001", S=2, P=1, D=1, Pres=1, Dres=1)])["items"][0]
    previa.update(id="f1", estado="propuesto")
    nuevo = ver([riesgo(urs=["URS-003"], peligro=LEJOS_A, gap="GAP-001", S=4, P=3, D=3, Pres=3, Dres=3,
                        control="La cuenta se bloquea tras 5 intentos fallidos", origenes=[_cita("frs", "FRS-003")],
                        respaldo_residual="control", origen_peligro=[_cita("manual", "d1:i3")])])["items"][0]
    sueltos, cambios, _ = mod.vincular([{"item": nuevo}], [previa])
    assert len(cambios) == 1
    fila_id, campos, origenes = cambios[0]                 # el mismo URS: igual se suman valores, citas y fuentes del control
    assert fila_id == "f1" and campos["S_propuesta"] == 4 and campos["control"] and origenes == [_cita("frs", "FRS-003")]
    assert campos["origen_peligro"] == [_cita("urs", "URS-003"), _cita("manual", "d1:i3")]
    assert [s["clase"] for s in sueltos] == ["_fusionado"]


def test_la_brecha_y_su_punto_abierto_son_la_misma():
    pares = {"PA-001": "GAP-001"}
    a = ver([riesgo(urs=["URS-003"], peligro=LEJOS_A, gap="GAP-001")])["items"][0]
    b = copy.deepcopy(a)
    b["texto"], b["campos"]["gap"] = LEJOS_B, "PA-001"
    out, desc = mod.repetidos([a, b], [], [], pares=pares)
    assert len(out) == 1 and desc == {"duplicado": 1}


def test_los_origenes_de_la_fila_fusionada_se_guardan(tmp_path):
    from agentes import redactor_base_almacen as alm
    from test_redactor_base_trabajo import Mundo, registrar_agente_de_prueba
    import pytest
    with pytest.MonkeyPatch.context() as mp:
        registrar_agente_de_prueba(mp)
        m = Mundo(str(tmp_path / "f.db"), [])
        m.en_curso()
        alm.agregar_items(m.db, m.tid, "P1", "T01", [{"clase": "riesgo", "grupo": "g", "texto": "x", "origenes": [], "campos": {}}])
        fid = alm.filas_de(m.db, m.tid)[0]["id"]
        assert alm.actualizar_campos(m.db, m.tid, fid, {"a": 1}, None, origenes=[_cita("frs", "FRS-001")])
        fila = alm.filas_de(m.db, m.tid)[0]
        assert fila["campos"] == {"a": 1} and fila["origenes"] == [_cita("frs", "FRS-001")]
        assert alm.actualizar_campos(m.db, m.tid, fid, {"a": 2}) and alm.filas_de(m.db, m.tid)[0]["origenes"] == [_cita("frs", "FRS-001")]
