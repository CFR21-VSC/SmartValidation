"""Redactor del RA: lo que la consolidacion senala se rehace. Una exclusion senalada vuelve a una tanda de repesca dirigida y se reemplaza por
un riesgo; un control real que la fila ignora se lee con la lectura de residuales y la fila se rehace. Falla cerrada, una sola vuelta.
Datos inventados (LIMS Prueba), proveedor simulado."""
import copy
import dataclasses
import json

import pytest

from agentes import redactor_base_almacen as alm, redactor_perfil_ra as pra, redactor_ra_consolidar as cons, redactor_ra_modelo as mod
from agentes import redactor_ra_control as ctl, redactor_ra_rehacer as rh, redactor_ra_residual as res, redactor_ra_tandas as ta, redactor_urs_fuentes as fu
from test_redactor_base_trabajo import Mundo
from test_redactor_ra_consolidar import TEXTO_A, _fila, _p, _resp
from test_redactor_ra_modelo import riesgo, salida

MOTIVO = "No tiene un modo de falla funcional propio"
NUEVO = "Una muestra se da de baja sin motivo y el sistema de planta la sigue usando"
CITA = "exige escribir el motivo en la planilla"


def _excl_de(urs):
    return {"urs": list(urs), "motivo": MOTIVO}


def _senal(urs="URS-002", motivo="funcion_central"):
    return _resp(exclusiones_a_revisar=[{"urs": urs, "motivo": motivo}])


def _omitido(cita=CITA):
    return _resp(controles_omitidos=[{"fila": "r01", "origen": "@FRS-001", "cita": cita}])


def _voto(efecto="impide", eludible=False, cita=CITA, misma=False, impide="si", revela="si"):
    return {"filas": [{"id": "r01", "efecto": efecto, "misma_funcion": misma, "eludible": eludible, "cita": cita,
                       "impide_esta_falla": impide, "revela_esta_falla": revela}]}


def _mundo(tmp_path, guion, *, tandas=None, p=None, techo=20.0, antes=None):
    p = p or _p()
    perfil = dataclasses.replace(pra.PERFIL, coherencia=None, repesca=None, repesca_informada=None, rondas_repesca=0, marcadores=None)
    tandas = tandas or [salida([riesgo(urs=["URS-001"])], [_excl_de(["URS-002"])])]
    m = Mundo(str(tmp_path / "ra.db"), tandas + guion, perfiles_de=lambda t: perfil)
    m.t._leer_fuentes = lambda db, pid, tipo: {"ok": True, "faltantes": [], "avisos": [], "paquete": p}
    pedir = m.prov.pedir

    def resolver(**kw):        # el id de la fuente depende del lote: «@FRS-001» se resuelve con las filas ya guardadas
        if antes is not None and m.prov.llamadas == len(tandas):
            antes(m)
        for x in m.prov._guion if m.prov.llamadas else []:
            if isinstance(x, dict) and x.get("controles_omitidos"):
                (lote,) = cons.partes(alm.filas_de(m.db, m.tid), p)
                for o in x["controles_omitidos"]:
                    if o["origen"].startswith("@"):
                        o["origen"] = next(c for c, f in lote["fuentes"].items() if f["ref"] == o["origen"][1:])
        return pedir(**kw)
    m.prov.pedir = resolver
    m.crear(tipo="RA", plan=ta.particionar(p)[:len(tandas)], techo=techo)
    m.db.execute("UPDATE redactor_trabajos SET huella_fuentes = ? WHERE id = ?", (fu.huella_paquete(p), m.tid))
    return m


def _correr(m):
    return m.t.ejecutar(alm.tomar_siguiente(m.db, m.t._duenio))


def _trabajo(m):
    return alm.obtener(m.db, "P1", m.tid)


def _entrada(m):
    return cons.entrada(_trabajo(m)["progreso"])


def _filas(m, clase):
    return [f for f in alm.filas_de(m.db, m.tid) if f["clase"] == clase]


def _reencolar(m):
    m.db.execute("UPDATE redactor_trabajos SET estado = 'en_cola' WHERE id = ?", (m.tid,))


# ── A: exclusion senalada ────────────────────────────────────────────────

def test_una_funcion_central_excluida_se_redacta_como_riesgo_y_la_exclusion_se_descarta(tmp_path):
    m = _mundo(tmp_path, [_senal(), salida([riesgo(urs=["URS-002"], peligro=NUEVO)])])
    assert _correr(m) == "listo" and m.prov.llamadas == 3
    pedido = m.prov.usuarios[-1]
    assert '<repesca urs="URS-002"' in pedido and "no admite exclusión" in pedido
    (e,) = _filas(m, "exclusion")
    assert e["estado"] == "descartado" and e["confirmado"]["_consolidacion"]["c"] == "exclusion_reemplazada"
    nueva = next(f for f in _filas(m, "riesgo") if f["texto"] == NUEVO)
    assert nueva["estado"] == "propuesto" and {"c": "redactado_por_exclusion"} in nueva["campos"]["consolidacion"]
    assert mod.campos_ok(nueva["campos"])
    assert _entrada(m)["exclusiones"] == [{"urs": "URS-002", "m": "funcion_central", "r": "riesgo_redactado"}]
    t = _trabajo(m)
    assert t["descartados"]["exclusion_reemplazada"] == 1 and nueva["tanda"] in [x["id"] for x in t["plan"]]
    assert t["tandas_hechas"] == t["tandas_total"] == 2
    assert cons.hallazgos(t, alm.filas_de(m.db, m.tid)) == []
    claves = [r["clave"].split(":")[1] for r in m.con.execute("SELECT clave FROM redactor_reservas").fetchall()]
    assert nueva["tanda"] in claves and len(claves) == 3
    assert m.con.execute("SELECT COUNT(*) AS n FROM agent_runs WHERE agente = 'redactor_ra'").fetchone()["n"] == 2
    assert t["gastado_usd"] == pytest.approx(sum(r["costo_usd"] for r in m.con.execute("SELECT costo_usd FROM redactor_reservas").fetchall()))
    _reencolar(m)
    assert _correr(m) == "listo" and m.prov.llamadas == 3


@pytest.mark.parametrize("respuesta", [salida([], [_excl_de(["URS-002"])]), salida(),
                                       salida([riesgo(urs=["URS-001"], peligro=NUEVO)])])
def test_sin_un_riesgo_valido_la_exclusion_queda_avisada_con_su_hallazgo(tmp_path, respuesta):
    m = _mundo(tmp_path, [_senal(), respuesta])
    assert _correr(m) == "listo" and m.prov.llamadas == 3
    (e,) = _filas(m, "exclusion")
    assert e["estado"] == "propuesto" and {"c": "exclusion_indebida", "m": "funcion_central"} in e["campos"]["consolidacion"]
    assert len(_filas(m, "riesgo")) == 1 and _entrada(m)["exclusiones"][0]["r"] == "sin_riesgo_valido"
    assert ("exclusion_indebida", "URS-002") in cons.hallazgos(_trabajo(m), alm.filas_de(m.db, m.tid))
    _reencolar(m)
    assert _correr(m) == "listo" and m.prov.llamadas == 3


def test_si_la_repesca_dirigida_solo_trae_infraestructura_queda_pendiente_para_el_ira(tmp_path):
    infra = "El servidor falla durante la jornada y el servicio no queda disponible para los usuarios"
    m = _mundo(tmp_path, [_senal(), salida([riesgo(urs=["URS-002"], peligro=infra)])])
    assert _correr(m) == "listo"
    t = _trabajo(m)
    pendientes = [a for x in t["progreso"] for a in x.get("al_ira") or []]
    assert [a["urs"] for a in pendientes] == [["URS-002"]]
    assert _entrada(m)["exclusiones"][0]["r"] == "sin_riesgo_valido" and len(_filas(m, "riesgo")) == 1


def test_si_la_llamada_falla_queda_como_hoy_y_cobra(tmp_path):
    m = _mundo(tmp_path, [_senal(), {"_error": "limite"}])
    assert _correr(m) == "listo"
    (e,) = _filas(m, "exclusion")
    assert e["estado"] == "propuesto" and "r" not in _entrada(m)["exclusiones"][0]
    assert m.con.execute("SELECT COUNT(*) AS n FROM redactor_reservas WHERE estado = 'en_curso'").fetchone()["n"] == 0


def test_ya_tiene_riesgos_de_verdad_descarta_la_exclusion_sin_llamar(tmp_path):
    def cubrir(m):      # una fila de otro requisito tambien traza el excluido
        (f,) = _filas(m, "riesgo")
        m.db.execute("UPDATE redactor_items SET campos_json = ? WHERE id = ?",
                     (json.dumps({**f["campos"], "urs": ["URS-001", "URS-002"]}), f["id"]))
    m = _mundo(tmp_path, [_senal(motivo="ya_tiene_riesgos")], antes=cubrir)
    assert _correr(m) == "listo" and m.prov.llamadas == 2
    (e,) = _filas(m, "exclusion")
    assert e["estado"] == "descartado" and e["confirmado"]["_consolidacion"]["c"] == "exclusion_reemplazada"
    assert _entrada(m)["exclusiones"][0]["r"] == "ya_tenia_riesgo"


def test_ya_tiene_riesgos_sin_ninguna_fila_se_trata_como_funcion_central(tmp_path):
    m = _mundo(tmp_path, [_senal(motivo="ya_tiene_riesgos"), salida([riesgo(urs=["URS-002"], peligro=NUEVO)])])
    assert _correr(m) == "listo" and m.prov.llamadas == 3
    assert _entrada(m)["exclusiones"][0]["r"] == "riesgo_redactado"


def test_una_exclusion_de_dos_requisitos_conserva_el_que_no_fue_senalado(tmp_path):
    p = _p()
    p["urs"]["requisitos"][0]["criticidad"] = "MEDIO"        # el que no se senala: uno de criticidad alta sin riesgo se senalaria solo
    p["urs"]["requisitos"][0]["texto"] = "registrar cada muestra con su codigo"       # y uno que pide registro de cambios no se excluye
    m = _mundo(tmp_path, [_senal(), salida([riesgo(urs=["URS-002"], peligro=NUEVO)])],
               tandas=[salida([], [_excl_de(["URS-001", "URS-002"])])], p=p)
    assert _correr(m) == "listo"
    (e,) = _filas(m, "exclusion")
    assert e["estado"] == "propuesto" and e["campos"]["urs"] == ["URS-001"] and not e["campos"].get("consolidacion")
    assert cons.hallazgos(_trabajo(m), alm.filas_de(m.db, m.tid)) == []


def test_el_riesgo_nuevo_con_control_pasa_por_la_lectura_de_residuales(tmp_path):
    p = _p()
    p["frs"]["requisitos"][1]["texto"] = "El sistema exige una segunda clave del supervisor antes de cerrar la pantalla"
    nuevo = riesgo(urs=["URS-003"], control="El sistema exige una segunda clave del supervisor",
                   origenes=[{"tipo": "frs", "ref": "FRS-003"}], P=3, Pres=1, respaldo_residual="control")
    m = _mundo(tmp_path, [_senal("URS-003"), salida([nuevo]), _voto(cita="exige una segunda clave del supervisor")],
               tandas=[salida([riesgo(urs=["URS-001"])]), salida([], [_excl_de(["URS-003"])])], p=p)
    assert _correr(m) == "listo" and m.prov.llamadas == 5
    f = next(f for f in _filas(m, "riesgo") if f["campos"]["urs"] == ["URS-003"])
    assert f["campos"]["Pres_propuesta"] == 1 and not res.pendiente(f["campos"])


# ── B: control real ignorado ─────────────────────────────────────────────

def test_el_control_ignorado_se_escribe_y_baja_la_probabilidad(tmp_path):
    m = _mundo(tmp_path, [_omitido(), _voto()], tandas=[salida([riesgo(urs=["URS-001"])])])
    assert _correr(m) == "listo" and m.prov.llamadas == 3
    assert f"<control>{CITA}</control>" in m.prov.usuarios[-1]
    (f,) = _filas(m, "riesgo")
    c = f["campos"]
    assert c["control"] == CITA and f["origenes"] == [{"tipo": "frs", "ref": "FRS-001"}] and c["respaldo_residual"] == "control"
    assert (c["P_propuesta"], c["Pres_propuesta"], c["D_propuesta"], c["Dres_propuesta"]) == (2, 1, 3, 2)      # la lectura vio que lo revela: el inicial no tenia control
    assert [a["c"] for a in c["consolidacion"]] == ["control_sumado"] and c["consolidacion"][0]["fuente"] == "FRS-001"
    assert mod.campos_ok(c) and "recorte" not in c
    e = _entrada(m)
    assert e["controles"] == [{"fila": f["id"], "r": "sumado"}] and not e["avisos"].get("control_no_aprovechado")
    claves = [r["clave"].split(":")[1] for r in m.con.execute("SELECT clave FROM redactor_reservas").fetchall()]
    assert "K1" in claves
    _reencolar(m)
    assert _correr(m) == "listo" and m.prov.llamadas == 3


def test_si_la_lectura_dice_ninguno_la_fila_no_cambia_y_el_aviso_se_retira(tmp_path):
    m = _mundo(tmp_path, [_omitido(), _voto("ninguno")], tandas=[salida([riesgo(urs=["URS-001"])])])
    _correr(m)
    (f,) = _filas(m, "riesgo")
    assert f["campos"]["control"] == "" and f["campos"]["Pres_propuesta"] == 2 and not f["campos"]["consolidacion"]
    assert _entrada(m)["controles"] == [{"fila": f["id"], "r": "sin_efecto"}]
    (considerado,) = f["campos"]["control_considerado"]           # no se borra sin rastro
    assert considerado == {"control": CITA, "origenes": [{"tipo": "frs", "ref": "FRS-001"}], "motivo": "no_alcanza"} and mod.campos_ok(f["campos"])


@pytest.mark.parametrize("respuesta", [{"_error": "limite"}, _voto(cita="una frase que la fuente no trae")])
def test_si_la_lectura_del_control_falla_queda_el_aviso(tmp_path, respuesta):
    m = _mundo(tmp_path, [_omitido(), respuesta], tandas=[salida([riesgo(urs=["URS-001"])])])
    assert _correr(m) == "listo"
    (f,) = _filas(m, "riesgo")
    assert f["campos"]["control"] == "" and [a["c"] for a in f["campos"]["consolidacion"]] == ["control_no_aprovechado"]


def test_sin_lugar_en_el_maximo_no_se_lee(tmp_path, monkeypatch):
    from agentes import lector_lecturas
    original = lector_lecturas.techo_usd
    monkeypatch.setattr(lector_lecturas, "techo_usd", lambda agente, *a: 99.0 if agente == res.AGENTE else original(agente, *a))
    m = _mundo(tmp_path, [_omitido()], tandas=[salida([riesgo(urs=["URS-001"])])])
    assert _correr(m) == "listo" and m.prov.llamadas == 2


def _aplicar_control(voto, fila=None, cita=CITA, p=None):
    p = p or _p()
    fila = fila or _fila("f1", P_propuesta=3, Pres_propuesta=3, D_propuesta=3, Dres_propuesta=3)
    aviso = {"c": "control_no_aprovechado", "fuente": "FRS-001", "cita": cita, "origen": {"tipo": "frs", "ref": "FRS-001"}}
    fila["campos"]["consolidacion"] = [aviso]
    return rh.aplicar_control(fila, aviso, voto, p["frs"]["requisitos"][0]["texto"], p)


def test_un_control_eludible_no_baja_nada_pero_se_escribe():
    campos, _o, r = _aplicar_control(_voto(eludible=True)["filas"][0])
    assert r == "sumado" and campos["control"] == CITA and (campos["Pres_propuesta"], campos["Dres_propuesta"]) == (3, 3)


def test_detectar_sin_aviso_automatico_baja_la_deteccion_de_a_un_paso_y_nunca_a_uno():
    p = _p()
    p["frs"]["requisitos"][0]["texto"] = "El analista revisa cada mes la planilla de anulaciones del laboratorio"
    cita = "revisa cada mes la planilla de anulaciones"
    voto = _voto("detecta", cita=cita)["filas"][0]
    campos, _o, r = _aplicar_control(voto, cita=cita, p=p)
    assert r == "sumado" and (campos["Pres_propuesta"], campos["Dres_propuesta"]) == (3, 2)
    fila = _fila("f1", P_propuesta=3, Pres_propuesta=3, D_propuesta=2, Dres_propuesta=2)
    campos, _o, _r = _aplicar_control(voto, fila=fila, cita=cita, p=p)
    assert campos["Dres_propuesta"] == 2


def test_un_control_que_no_actua_sobre_la_falla_de_la_fila_no_se_escribe():
    _c, _o, r = _aplicar_control(_voto(efecto="detecta", impide="no_aplica", revela="no")["filas"][0])
    assert r == "sin_efecto"


def test_la_misma_funcion_no_es_un_control():
    campos, origenes, r = _aplicar_control(_voto(misma=True)["filas"][0])
    assert r == "sin_efecto" and campos["control"] == "" and origenes is None and campos["consolidacion"] == []


def test_el_maximo_que_se_confirma_deja_lugar_para_rehacer(monkeypatch):
    from agentes import config
    p = _p()
    tandas = ta.particionar(p)
    con = mod.estimar(p, tandas)
    monkeypatch.setattr(config, "RA_REHACER_TANDAS", 0)
    monkeypatch.setattr(config, "RA_REHACER_LOTES", 0)
    sin = mod.estimar(p, tandas)
    assert con["techo_usd"] > sin["techo_usd"] and con["estimado_usd"] == sin["estimado_usd"] and con["maximo_usd"] == con["techo_usd"]


def test_un_requisito_de_criticidad_alta_excluido_se_vuelve_a_pedir_aunque_el_modelo_no_lo_senale(tmp_path):
    m = _mundo(tmp_path, [_resp(), salida([riesgo(urs=["URS-002"], peligro=NUEVO)])])
    assert _correr(m) == "listo" and m.prov.llamadas == 3
    assert '<repesca urs="URS-002"' in m.prov.usuarios[-1]
    (e,) = _filas(m, "exclusion")
    assert e["estado"] == "descartado" and _entrada(m)["exclusiones"] == [{"urs": "URS-002", "m": "funcion_central", "r": "riesgo_redactado"}]


def test_si_no_trae_riesgo_queda_el_hallazgo_con_su_salida(tmp_path):
    m = _mundo(tmp_path, [_resp(), salida()])
    assert _correr(m) == "listo" and m.prov.llamadas == 3
    assert ("exclusion_indebida", "URS-002") in cons.hallazgos(_trabajo(m), alm.filas_de(m.db, m.tid))


# ── el control que la cadena ya juzgo inoperante se retira ────────────────

ESCRITO = "El sistema impide dar de baja una muestra sin motivo"
ORIGEN = [{"tipo": "frs", "ref": "FRS-001"}]


def _inoperante(**kw):
    campos = {"urs": ["URS-001"], "control": ESCRITO, "mitigacion": "", "S_propuesta": 3, "P_propuesta": 2, "D_propuesta": 3, "Pres_propuesta": 2,
              "Dres_propuesta": 3, "respaldo_residual": "control", "fundamento": "Fundamento de prueba", "gap": "", "fc": ""}
    lectura = kw.pop("lectura", None)
    campos.update(kw)
    if lectura is not None:
        campos["lectura"] = {"control": ctl.huella_control(campos["control"]), "impide_esta_falla": "no", "revela_esta_falla": "no",
                             "misma_funcion": False, "impide": False, "detecta": False, **lectura}
    return {"id": "f1", "clase": "riesgo", "estado": "propuesto", "texto": NUEVO, "origenes": list(ORIGEN), "campos": campos, "confirmado": {}}


@pytest.mark.parametrize("cambio, motivo", [
    ({"recorte": {"motivo": "control_circular", "Pres": 1}}, "misma_funcion"),
    ({"recorte": {"motivo": "lectura_misma_funcion", "Pres": 1}}, "misma_funcion"),
    ({"recorte": {"motivo": "lectura_no_cubre", "Pres": 1}}, "no_alcanza"),
    ({"recorte": {"motivo": "lectura_no_revela", "Dres": 1}}, "no_alcanza"),
    ({"recorte": {"motivo": "lectura_no_impide", "Pres": 1}}, "no_alcanza"),
    ({"consolidacion": [{"c": "circular"}]}, "misma_funcion"),
    ({"lectura": {}}, "no_alcanza"),
    ({"lectura": {"misma_funcion": True, "impide_esta_falla": "si"}}, "misma_funcion")])
def test_sin_ninguna_baja_el_control_inoperante_se_retira_y_queda_a_la_vista(cambio, motivo):
    campos, origenes = rh.retirar_inoperante(_inoperante(**cambio))
    assert campos["control"] == "" and origenes == [] and campos["respaldo_residual"] == "ninguno" and mod.campos_ok(campos)
    assert campos["control_considerado"] == [{"control": ESCRITO, "origenes": ORIGEN, "motivo": motivo}]
    assert rh.retirar_inoperante({**_inoperante(), "campos": campos, "origenes": []}) is None


@pytest.mark.parametrize("cambio", [
    {}, {"recorte": {"motivo": "lectura_no_revela", "Dres": 1}, "Pres_propuesta": 1}, {"recorte": {"motivo": "tipo_de_control", "Dres": 1}},
    {"recorte": {"motivo": "sin_segunda_lectura"}}, {"recorte": {"motivo": "lectura_eludible", "Pres": 1}},
    {"recorte": {"motivo": "lectura_no_revela", "Dres": 1}, "lectura": {"impide_esta_falla": "si", "impide": True}}, {"control": ""}])
def test_lo_que_baja_o_nadie_juzgo_inoperante_se_queda(cambio):
    assert rh.retirar_inoperante(_inoperante(**cambio)) is None


def test_una_fila_decidida_o_con_el_control_escrito_por_la_persona_no_se_toca():
    fila = _inoperante(lectura={})
    assert rh.retirar_inoperante({**fila, "estado": "aceptado"}) is None
    assert rh.retirar_inoperante({**fila, "confirmado": {"campos": {"control": ESCRITO}}}) is None


def test_la_persona_puede_volver_a_escribir_el_control_retirado():
    p = _p()
    campos, origenes = rh.retirar_inoperante(_inoperante(lectura={}))
    fila = {**_inoperante(), "campos": campos, "origenes": origenes}
    assert ctl.origenes_de(fila) == []                                  # sin control no hay fuentes
    escrito = {**fila, "confirmado": {"campos": {"control": ESCRITO}}}
    assert ctl.origenes_de(escrito) == ORIGEN and ctl.origenes_vivos(escrito, p) == ORIGEN
    publica = pra.fila_publica({**fila, "tanda": "T01", "orden": 1, "grupo": "G"}, p)
    assert publica["control_considerado"] == [{"control": ESCRITO, "motivo": "no_alcanza", "fuente": "FRS-001"}]


def test_el_trabajo_retira_el_control_que_la_lectura_no_sostiene(tmp_path):
    p = _p()
    p["frs"]["requisitos"][0]["texto"] = "exige escribir el motivo en la planilla"
    con = riesgo(urs=["URS-001"], control="Exige escribir el motivo en la planilla", origenes=ORIGEN, respaldo_residual="control", Pres=1)
    m = _mundo(tmp_path, [_resp(), _voto("ninguno", impide="no", revela="no")], tandas=[salida([con])], p=p)
    m.prov._guion[1], m.prov._guion[2] = m.prov._guion[2], m.prov._guion[1]        # primero la lectura de residuales, despues la consolidacion
    assert _correr(m) == "listo"
    (f,) = _filas(m, "riesgo")
    assert f["campos"]["control"] == "" and f["origenes"] == [] and f["campos"]["control_considerado"][0]["motivo"] == "no_alcanza"


# ── el bloqueo exigido sin su riesgo ─────────────────────────────────────

BLOQUEO = "El sistema permite registrar una muestra sin su codigo"


def _p_bloqueo():
    p = _p()
    p["urs"]["requisitos"][0].update(texto="impedir que se registre una muestra sin codigo", criticidad="CRITICO")
    p["urs"]["requisitos"][1]["criticidad"] = "MEDIO"        # asi su exclusion no se rehace y la unica repesca es la del bloqueo
    return p


def _mundo_bloqueo(tmp_path, respuesta):
    return _mundo(tmp_path, [_resp(), respuesta], p=_p_bloqueo())


def test_el_riesgo_del_bloqueo_que_falta_se_pide_una_vez_con_su_motivo(tmp_path):
    m = _mundo_bloqueo(tmp_path, salida([riesgo(urs=["URS-001"], peligro=BLOQUEO)]))
    assert _correr(m) == "listo" and m.prov.llamadas == 3
    pedido = m.prov.usuarios[-1]
    assert '<repesca urs="URS-001" ya_tiene_otro_riesgo="si">' in pedido and "deje pasar lo que el requisito manda impedir" in pedido
    nueva = next(f for f in _filas(m, "riesgo") if f["texto"] == BLOQUEO)
    assert {"c": "redactado_por_bloqueo"} in nueva["campos"]["consolidacion"] and mod.campos_ok(nueva["campos"])
    assert _entrada(m)["bloqueos"] == [{"urs": "URS-001", "r": "riesgo_redactado"}]
    _reencolar(m)
    assert _correr(m) == "listo" and m.prov.llamadas == 3


def test_si_la_repesca_no_lo_trae_queda_anotado_y_no_se_insiste(tmp_path):
    m = _mundo_bloqueo(tmp_path, salida())
    assert _correr(m) == "listo" and m.prov.llamadas == 3
    assert _entrada(m)["bloqueos"] == [{"urs": "URS-001", "r": "sin_riesgo_valido"}] and len(_filas(m, "riesgo")) == 1
    _reencolar(m)
    assert _correr(m) == "listo" and m.prov.llamadas == 3


def test_sin_cupo_no_se_llama(tmp_path, monkeypatch):
    from agentes import config
    monkeypatch.setattr(config, "RA_REHACER_TANDAS", 0)
    m = _mundo_bloqueo(tmp_path, salida())
    assert _correr(m) == "listo" and m.prov.llamadas == 2 and "bloqueos" not in _entrada(m)
