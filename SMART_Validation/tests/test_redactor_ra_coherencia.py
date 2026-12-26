"""Redactor del RA: coherencia de cada fila con su estado final. El servidor marca las filas que cambiaron despues de redactadas y, antes de dejar
el trabajo listo, el modelo las lee y devuelve solo valores cerrados y un fundamento acotado; que se aplica lo decide el servidor. Falla cerrada.
Datos inventados (LIMS Prueba), proveedor simulado."""
import dataclasses
import json

import pytest

from agentes import config, redactor_base_almacen as alm, redactor_perfil_ra as pra, redactor_ra_coherencia as coh, redactor_ra_control as ctl
from agentes import redactor_ra_consolidar as cons, redactor_ra_infra as infra, redactor_ra_modelo as mod, redactor_ra_tandas as ta, redactor_urs_fuentes as fu
from agentes.proveedor import ProveedorSimulado
from agentes.redactor_base_rutas import coherencia_de
from test_redactor_base_trabajo import Mundo
from test_redactor_ra_consolidar import TEXTO_A, _campos, _excl, _fila, _p
from test_redactor_ra_modelo import T_ACC, riesgo, salida, ver

MODELO = "claude-sonnet-5-5"
MARCA = "ZZMARCA"
NUEVO = "Nada lo impide ni lo revela hasta que el dato se vuelve a usar en el laboratorio"
CONTROL = "El sistema bloquea la cuenta tras 5 intentos fallidos"


def _voto(ident="r01", **kw):
    return {"id": ident, "inicial_descuenta": "ninguno", "deteccion_inicial": "evidente", "requisitos_ajenos": [], "fundamento": "", **kw}


def _aplicar(filas, *votos, p=None):
    p = p or _p()
    lote = coh.armar_lote([f for f in filas if f["clase"] == "riesgo"], p)
    veredictos = coh.validar(lote, {"filas": list(votos)})
    assert veredictos is not None
    return coh.aplicar(filas, lote, veredictos, p)


def _codigos(campos):
    return [a["c"] for a in campos.get("coherencia") or []]


def _con_control(**kw):
    base = dict(control="El sistema avisa cuando un pedido queda repetido", origenes=[{"tipo": "frs", "ref": "FRS-001"}], P_propuesta=3,
                D_propuesta=2, Pres_propuesta=3, Dres_propuesta=1)
    base.update(kw)
    origenes = base.pop("origenes")
    return _fila("f1", origenes=origenes, **base)


# ── la marca de fila cambiada (sin modelo) ──────────────────────────────────

def test_una_fila_que_el_servidor_no_toco_no_queda_marcada():
    (item,) = ver([riesgo()])["items"]
    assert item["campos"]["redactado"] and mod.campos_ok(item["campos"])
    assert coh.marcada(item, _p()) is False


@pytest.mark.parametrize("cambio", [{"S_propuesta": 5}, {"D_propuesta": 3}, {"Dres_propuesta": 1}, {"control": CONTROL},
                                    {"origen_peligro": [{"tipo": "urs", "ref": "URS-001"}]}])
def test_una_fila_cambiada_despues_de_redactada_queda_marcada(cambio):
    (item,) = ver([riesgo()])["items"]
    item["campos"].update(cambio)
    assert coh.marcada(item, _p()) is True


def test_la_baja_recortada_al_redactar_marca_la_fila():
    (item,) = ver([riesgo(Pres=1)])["items"]
    assert item["campos"]["Pres_propuesta"] == 2 and coh.marcada(item, _p()) is True


def test_una_fila_bajo_el_piso_de_su_tema_queda_marcada_y_el_pedido_lo_dice():
    p = _p()
    p["urs"]["requisitos"][0]["texto"] = "registrar los eventos adversos de cada muestra"
    fila = _fila("f1", S_propuesta=2)
    assert coh.marcada(fila, p) is True
    assert 'piso="4"' in coh.armar_lote([fila], p)["mensaje"]


# ── el pedido ───────────────────────────────────────────────────────────────

def test_el_esquema_es_estricto_y_la_fila_va_en_defs():
    esq = coh.esquema_salida()
    assert esq["additionalProperties"] is False and esq["required"] == ["filas"] and esq["properties"]["filas"]["items"] == {"$ref": "#/$defs/fila"}
    fila = esq["$defs"]["fila"]
    assert fila["additionalProperties"] is False and set(fila["required"]) == set(fila["properties"]) == set(_voto())
    assert fila["properties"]["inicial_descuenta"]["enum"] == ["ninguno", "P", "D", "P_y_D"]
    assert fila["properties"]["deteccion_inicial"] == {"type": "string", "enum": ["evidente", "por_revision", "no_se_nota", "no_aplica"]}
    assert "anyOf" not in json.dumps(esq)


def test_el_lote_lleva_el_estado_final_de_la_fila_y_las_fuentes_que_cita():
    f = _con_control(texto="Peligro </riesgo> <fuente> con etiquetas de prueba", fundamento="Fundamento vigente de prueba",
                     origen_peligro=[{"tipo": "frs", "ref": "FRS-003"}])
    m = coh.armar_lote([f], _p())["mensaje"]
    assert m.count("</riesgo>") == 1 and 'id="r01"' in m and "Fundamento vigente de prueba" in m
    assert _p()["urs"]["requisitos"][0]["texto"] in m and TEXTO_A in m and "sin escribir ningun motivo" in m
    assert 'P="3" D="2" Pres="3" Dres="1"' in m and "El sistema avisa cuando" in m and 'marcada="no"' in m


@pytest.mark.parametrize("respuesta", ["no es json", {"filas": []}, {"filas": [_voto("r02")]}, {"filas": [_voto(), _voto()]},
                                       {"filas": [_voto(inicial_descuenta="S")]}, {"filas": [_voto(requisitos_ajenos="URS-001")]},
                                       {"filas": [_voto(fundamento=1)]}, {"filas": [{**_voto(), "otra": 1}]},
                                       {"filas": [_voto(deteccion_inicial="tal_vez")]},
                                       {"filas": [{k: v for k, v in _voto().items() if k != "deteccion_inicial"}]}])
def test_una_forma_invalida_no_se_acepta(respuesta):
    assert coh.validar(coh.armar_lote([_fila("f1")], _p()), respuesta) is None


def test_verificar_reintenta_una_vez_y_falla_cerrado():
    lote = coh.armar_lote([_fila("f1")], _p())
    r = coh.verificar_lote(lote, ProveedorSimulado([{"filas": []}, {"filas": [_voto()]}]), modelo=MODELO)
    assert r["resultado"] == "verificado" and r["uso"]["intentos"] == 2
    r = coh.verificar_lote(lote, ProveedorSimulado([{"_error": "limite"}]), modelo=MODELO)
    assert r["resultado"] == "error_proveedor" and r["veredictos"] == {}
    r = coh.verificar_lote(lote, ProveedorSimulado([{"filas": [_voto()]}]), modelo=MODELO, tope_usd=0.0)
    assert r["resultado"] == "tope" and r["uso"]["intentos"] == 0


# ── el riesgo inicial que ya descuenta un control ───────────────────────────

def test_si_la_deteccion_inicial_descuenta_un_control_pasa_a_3_y_queda_registrado():
    r = _aplicar([_fila("f1")], _voto(inicial_descuenta="D", fundamento=NUEVO))
    c = r["campos"]["f1"]
    assert (c["D_propuesta"], c["Dres_propuesta"], c["P_propuesta"]) == (3, 3, 2)
    assert {"c": "inicial_d_corregido", "D": 2, "Dres": 2} in c["coherencia"] and r["informe"]["corregidos"] == 1
    assert c["fundamento"] == NUEVO and mod.campos_ok(c)


def test_la_baja_residual_que_el_control_leido_sostiene_se_conserva():
    r = _aplicar([_con_control()], _voto(inicial_descuenta="D", fundamento="El sistema avisa en el momento en que el pedido queda repetido"))
    c = r["campos"]["f1"]
    assert (c["D_propuesta"], c["Dres_propuesta"]) == (3, 1)


def test_si_solo_la_probabilidad_descuenta_un_control_se_avisa_sin_cambiar_el_valor():
    r = _aplicar([_fila("f1")], _voto(inicial_descuenta="P"))
    c = r["campos"]["f1"]
    assert (c["P_propuesta"], c["D_propuesta"]) == (2, 2) and _codigos(c) == ["inicial_p_descontado"] and r["informe"]["corregidos"] == 0
    r = _aplicar([_fila("f1")], _voto(inicial_descuenta="P_y_D", fundamento=NUEVO))
    assert _codigos(r["campos"]["f1"])[:2] == ["inicial_d_corregido", "inicial_p_descontado"]


def test_sin_fundamento_nuevo_tras_corregir_el_valor_queda_el_aviso():
    c = _aplicar([_fila("f1")], _voto(inicial_descuenta="D"))["campos"]["f1"]
    assert _codigos(c) == ["inicial_d_corregido", "fundamento_desactualizado"]


# ── el sustento de la deteccion inicial 2 lo decide la lectura ──────────────

@pytest.mark.parametrize("respuesta, por", [("por_revision", "por_revision"), ("no_se_nota", "sin_sustento"), ("no_aplica", "sin_sustento")])
def test_un_inicial_2_que_no_es_evidente_pasa_a_3_con_su_origen(respuesta, por):
    r = _aplicar([_fila("f1", fundamento="Se nota cuando se vuelve a usar el dato")], _voto(deteccion_inicial=respuesta))
    c = r["campos"]["f1"]
    assert (c["D_propuesta"], c["Dres_propuesta"]) == (3, 3) and r["informe"]["corregidos"] == 1
    assert c["coherencia"] == [{"c": "inicial_d_corregido", "D": 2, "Dres": 2, "por": por}, {"c": "fundamento_desactualizado"}]
    assert mod.campos_ok(c)


@pytest.mark.parametrize("D, respuesta", [(2, "evidente"), (3, "no_se_nota"), (3, "no_aplica")])
def test_lo_evidente_o_lo_que_ya_es_3_no_se_toca(D, respuesta):
    assert _aplicar([_fila("f1", D_propuesta=D, Dres_propuesta=D)], _voto(deteccion_inicial=respuesta))["campos"] == {}


def test_un_inicial_1_tambien_pasa_a_3():
    c = _aplicar([_fila("f1", D_propuesta=1, Dres_propuesta=1)], _voto(deteccion_inicial="por_revision", fundamento=NUEVO))["campos"]["f1"]
    assert (c["D_propuesta"], c["Dres_propuesta"]) == (3, 3) and c["fundamento"] == NUEVO


def test_la_residual_leida_del_control_vigente_queda_en_2():
    lectura = {"control": ctl.huella_control(CITADO), "detecta": True}
    fila = _fila("f1", origenes=[{"tipo": "frs", "ref": "FRS-001"}], control=CITADO, lectura=lectura)
    c = _aplicar([fila], _voto(deteccion_inicial="por_revision"))["campos"]["f1"]
    assert (c["D_propuesta"], c["Dres_propuesta"]) == (3, 2)


def test_la_correccion_por_descontar_un_control_no_se_repite():
    c = _aplicar([_fila("f1")], _voto(inicial_descuenta="D", deteccion_inicial="por_revision"))["campos"]["f1"]
    assert [a for a in c["coherencia"] if a["c"] == "inicial_d_corregido"] == [{"c": "inicial_d_corregido", "D": 2, "Dres": 2}]


def test_las_instrucciones_definen_las_cuatro_respuestas():
    t = coh.texto_sistema()
    assert "deteccion_inicial" in t and all(f"«{v}»" in t for v in coh.DETECCION)


# ── requisitos ajenos ───────────────────────────────────────────────────────

def test_un_requisito_ajeno_se_quita_si_la_fila_conserva_otro_y_el_quitado_sigue_cubierto():
    fila = _fila("f1", urs=("URS-001", "URS-002"), origen_peligro=[{"tipo": "urs", "ref": "URS-001"}, {"tipo": "urs", "ref": "URS-002"}])
    r = _aplicar([fila, _excl("e1", urs="URS-002")], _voto(requisitos_ajenos=["URS-002"]), p=_con_criticidad("MEDIO"))      # con uno alto no alcanza (abajo)
    c = r["campos"]["f1"]
    assert c["urs"] == ["URS-001"] and c["origen_peligro"] == [{"tipo": "urs", "ref": "URS-001"}]
    assert {"c": "requisito_quitado", "urs": "URS-002"} in c["coherencia"] and mod.campos_ok(c)


@pytest.mark.parametrize("urs, otras, ajenos", [(("URS-001", "URS-002"), [], ["URS-002"]),             # nadie mas lo cubre
                                                (("URS-002",), [_excl("e1", urs="URS-002")], ["URS-002"])])     # se quedaria sin requisitos
def test_si_no_se_puede_quitar_el_requisito_queda_un_aviso(urs, otras, ajenos):
    r = _aplicar([_fila("f1", urs=urs)] + otras, _voto(requisitos_ajenos=ajenos))
    c = r["campos"]["f1"]
    assert c["urs"] == list(urs) and c["coherencia"] == [{"c": "requisito_ajeno", "urs": "URS-002"}]


def test_dos_filas_no_dejan_un_requisito_sin_nadie():
    a, b = _fila("f1", urs=("URS-001", "URS-002")), _fila("f2", urs=("URS-003", "URS-002"))
    r = _aplicar([a, b], _voto("r01", requisitos_ajenos=["URS-002"]), _voto("r02", requisitos_ajenos=["URS-002"]))
    assert r["campos"]["f1"]["urs"] == ["URS-001"] and r["campos"]["f2"]["urs"] == ["URS-003", "URS-002"]


def test_un_requisito_ajeno_no_se_quita_si_la_fila_perderia_el_piso_de_su_tema():
    p = _p()
    ids = [r["id"] for r in p["urs"]["requisitos"]]
    assert "URS-002" in ids
    next(r for r in p["urs"]["requisitos"] if r["id"] == "URS-002")["texto"] = "registrar los eventos adversos de cada muestra"
    fila = _fila("f1", urs=("URS-001", "URS-002"), S_propuesta=4)
    assert coh.pisos.piso_de(fila, p) and not coh.pisos.piso_de({**fila, "campos": {**fila["campos"], "urs": ["URS-001"]}}, p)
    r = _aplicar([fila, _excl("e1", urs="URS-002")], _voto(requisitos_ajenos=["URS-002"]), p=p)
    c = r["campos"]["f1"]
    assert c["urs"] == ["URS-001", "URS-002"] and c["coherencia"] == [{"c": "requisito_ajeno", "urs": "URS-002"}]


def test_un_requisito_que_la_fila_no_tiene_se_ignora():
    assert _aplicar([_fila("f1")], _voto(requisitos_ajenos=["URS-099"]))["campos"] == {}


# ── el fundamento ───────────────────────────────────────────────────────────

def test_un_fundamento_valido_reemplaza_al_anterior_y_se_conserva_el_anterior():
    r = _aplicar([_fila("f1")], _voto(fundamento=NUEVO))
    c = r["campos"]["f1"]
    assert c["fundamento"] == NUEVO and c["fundamento_previo"] == "Fundamento de prueba del riesgo"
    assert _codigos(c) == ["fundamento_reescrito"] and r["informe"]["reescritos"] == 1 and mod.campos_ok(c)


@pytest.mark.parametrize("texto", ["corto", "x" * 301, "Se apoya en el requisito URS-001 para sostener la severidad del caso",
                                   "Lo pide la norma 21 CFR Part 11 para este tipo de registro del laboratorio",
                                   "Ocurre en 987 cargas de cada jornada del laboratorio de prueba",
                                   "El responsable lo revisa despues y detecta el error antes de usarlo"])
def test_un_fundamento_que_no_valida_deja_el_anterior_con_aviso(texto):
    c = _aplicar([_fila("f1")], _voto(fundamento=texto))["campos"]["f1"]
    assert c["fundamento"] == "Fundamento de prueba del riesgo" and _codigos(c) == ["fundamento_desactualizado"]


@pytest.mark.parametrize("texto", ["Nada lo impide ni lo revela hasta que el dato se vuelve a usar",
                                   "Ningun control lo detecta y el dato se carga en cada operacion",
                                   "Si el bloqueo falla, la cuenta queda abierta para cualquier persona"])
def test_una_fila_sin_control_puede_negar_controles_o_nombrar_la_funcion_que_falla(texto):
    assert not coh.contradice_controles(texto, peligro="El bloqueo de la cuenta no actua", control="", fuentes="",
                                        valores={"P": 2, "D": 3, "Pres": 2, "Dres": 3})


@pytest.mark.parametrize("texto", ["Ningun control lo detecta despues de la carga", "No hay control sobre este paso del proceso",
                                   "La conciliacion diaria lo detecta al cierre de la jornada", "Nada lo revela hasta el final"])
def test_una_fila_con_control_no_puede_negarlo_ni_afirmar_otro(texto):
    assert coh.contradice_controles(texto, peligro="El pedido queda repetido", control="El sistema avisa cuando un pedido queda repetido",
                                    fuentes="", valores={"P": 3, "D": 3, "Pres": 3, "Dres": 1})


def test_un_control_solo_preventivo_admite_decir_que_nada_lo_detecta():
    kw = dict(peligro="El pedido queda repetido", control="El sistema impide cargar dos veces un pedido", fuentes="",
              valores={"P": 3, "D": 3, "Pres": 1, "Dres": 3})
    assert not coh.contradice_controles("El bloqueo lo vuelve poco probable, pero nada lo revela despues", **kw)
    assert coh.contradice_controles("Nada lo impide durante la carga de cada pedido", **kw)


def test_las_filas_ya_decididas_no_se_tocan():
    fila = _fila("f1", estado="aceptado")
    assert _aplicar([fila], _voto(inicial_descuenta="D", fundamento=NUEVO))["campos"] == {}


# ── el guardado ─────────────────────────────────────────────────────────────

def test_sin_la_lectura_hay_un_hallazgo_visible():
    assert coh.hallazgos({"progreso": []}, []) == [("coherencia_no_realizada", "0")]
    assert coh.hallazgos({"progreso": [{"tanda": "COHERENCIA", "resultado": "no_realizada"}]}, []) == [("coherencia_no_realizada", "0")]
    assert coh.hallazgos({"progreso": [{"tanda": "COHERENCIA", "resultado": "leida"}]}, []) == []
    assert pra.PERFIL.coherencia is coh


# ── en el trabajo ───────────────────────────────────────────────────────────

def _mundo(tmp_path, guion, techo=5.0):
    perfil = dataclasses.replace(pra.PERFIL, residual=None, consolidacion=None, rehacer=None, repesca=None, repesca_informada=None,
                                 rondas_repesca=0, marcadores=None)
    plan = ta.particionar(_p())[:1]
    r1 = riesgo(urs=["URS-001"], peligro="Un resultado se anula sin dejar motivo y se pierde el dato original")
    m = Mundo(str(tmp_path / "ra.db"), [salida([r1])] + guion, perfiles_de=lambda t: perfil)
    m.t._leer_fuentes = lambda db, pid, tipo: {"ok": True, "faltantes": [], "avisos": [], "paquete": _p()}
    m.crear(tipo="RA", plan=plan, techo=techo)
    m.db.execute("UPDATE redactor_trabajos SET huella_fuentes = ? WHERE id = ?", (fu.huella_paquete(_p()), m.tid))
    return m


def _correr(m):
    return m.t.ejecutar(alm.tomar_siguiente(m.db, m.t._duenio))


def _entrada(m):
    return next((p for p in alm.obtener(m.db, "P1", m.tid)["progreso"] if p["tanda"] == "COHERENCIA"), None)


def test_el_trabajo_lee_la_coherencia_antes_de_quedar_listo_con_costo_reserva_y_bitacora(tmp_path):
    m = _mundo(tmp_path, [{"filas": [_voto(inicial_descuenta="D", fundamento=NUEVO)]}])
    assert _correr(m) == "listo" and m.prov.llamadas == 2
    e = _entrada(m)
    assert e["resultado"] == "leida" and (e["reescritos"], e["corregidos"], e["filas"]) == (1, 1, 1) and e["costo_usd"] >= 0
    (fila,) = alm.filas_de(m.db, m.tid)
    assert fila["campos"]["D_propuesta"] == 3 and fila["campos"]["fundamento"] == NUEVO
    assert "H1" in [r["clave"].split(":")[1] for r in m.con.execute("SELECT clave FROM redactor_reservas").fetchall()]
    assert m.con.execute("SELECT COUNT(*) AS n FROM agent_runs WHERE agente = 'redactor_ra_coherencia'").fetchone()["n"] == 1
    assert coh.hallazgos(alm.obtener(m.db, "P1", m.tid), []) == []


@pytest.mark.parametrize("guion, causa", [([{"_error": "limite"}], "limite"), ([{"x": 1}, {"x": 1}], "contrato")])
def test_si_la_lectura_falla_el_trabajo_queda_listo_y_lo_dice(tmp_path, guion, causa):
    m = _mundo(tmp_path, guion)
    assert _correr(m) == "listo"
    e = _entrada(m)
    assert e["resultado"] == "no_realizada" and e["causa"] == causa
    assert coh.hallazgos(alm.obtener(m.db, "P1", m.tid), []) == [("coherencia_no_realizada", "0")]


def test_sin_lugar_en_el_maximo_confirmado_no_se_llama(tmp_path, monkeypatch):
    from agentes import lector_lecturas
    original = lector_lecturas.techo_usd
    monkeypatch.setattr(lector_lecturas, "techo_usd", lambda agente, *a: 99.0 if agente == coh.AGENTE else original(agente, *a))
    m = _mundo(tmp_path, [{"filas": [_voto()]}])
    assert _correr(m) == "listo" and m.prov.llamadas == 1 and _entrada(m)["causa"] == "maximo"


def test_al_reanudar_no_se_vuelve_a_leer(tmp_path):
    m = _mundo(tmp_path, [{"filas": [_voto()]}, {"filas": [_voto()]}])
    assert _correr(m) == "listo" and m.prov.llamadas == 2
    m.db.execute("UPDATE redactor_trabajos SET estado = 'en_cola' WHERE id = ?", (m.tid,))
    assert _correr(m) == "listo" and m.prov.llamadas == 2


def test_ni_la_auditoria_ni_la_bitacora_ni_la_consola_llevan_texto(tmp_path, capsys):
    m = _mundo(tmp_path, [{"filas": [_voto(fundamento=MARCA + " " + NUEVO)]}])
    _correr(m)
    registrado = json.dumps([dict(r) for r in m.con.execute("SELECT * FROM agent_runs").fetchall()], default=str)
    assert MARCA not in registrado and MARCA not in json.dumps(m.eventos)
    salida_ = capsys.readouterr()
    assert MARCA not in salida_.out + salida_.err


def test_el_estimado_y_el_maximo_cuentan_la_lectura():
    p = _p()
    tandas = ta.particionar(p)
    con = mod.estimar(p, tandas)
    lotes = config.RA_COHERENCIA_FILAS_POR_TANDA * len(tandas) / config.RA_COHERENCIA_LOTE
    assert lotes > 0 and config.MODELOS and con["techo_usd"] >= __import__("math").ceil(lotes) * __import__("agentes.lector_lecturas", fromlist=["x"]).costos(
        coh.AGENTE, config.modelo_de(mod.AGENTE), config.RA_COHERENCIA_CARACTERES)["techo_usd"]


def test_las_huellas_del_ra_cubren_la_coherencia():
    assert "redactor_ra_coherencia.py" in mod._ARCHIVOS_DEL_RA
    antes = mod.huella_instrucciones()
    original = coh.texto_sistema
    coh.texto_sistema = lambda: original() + " otra"
    try:
        assert mod.huella_instrucciones() != antes
    finally:
        coh.texto_sistema = original


def test_una_fila_que_no_se_pudo_escribir_no_cuenta_como_leida_y_el_trabajo_no_queda_colgado(tmp_path, monkeypatch):
    m = _mundo(tmp_path, [{"filas": [_voto(fundamento=NUEVO)]}])
    monkeypatch.setattr(alm, "actualizar_campos", lambda *a, **k: False)
    assert _correr(m) == "listo"
    assert _entrada(m)["resultado"] == "no_realizada" and _entrada(m)["leidas"] == []
    assert coh.hallazgos(alm.obtener(m.db, "P1", m.tid), []) == [("coherencia_no_realizada", "0")]


def test_el_resumen_suma_las_corridas_de_coherencia_y_no_lleva_ids():
    from agentes import redactor_base_rutas as rutas
    entradas = [{"tanda": "COHERENCIA", "resultado": "no_realizada", "reescritos": 2, "corregidos": 1, "leidas": ["a"]},
                {"tanda": "COHERENCIA", "resultado": "leida", "reescritos": 1, "corregidos": 0, "leidas": ["b"]}]
    c = rutas.coherencia_de(entradas)
    assert (c["resultado"], c["reescritos"], c["corregidos"]) == ("leida", 3, 1) and "leidas" not in c
    assert rutas.coherencia_de([]) is None


# ── lo que se dice del riesgo sin controles no niega el control citado ──────

CITADO = "El sistema avisa cuando un pedido queda repetido"


def _contradice(texto, control=CITADO):
    return coh.contradice_controles(texto, peligro="Se carga dos veces el mismo pedido", control=control, fuentes=control,
                                    valores={"S": 3, "P": 3, "D": 3, "Pres": 3, "Dres": 2})


@pytest.mark.parametrize("texto", ["Sin controles nada lo revela; el sistema avisa la repeticion",
                                   "Sin control, nada lo detecta. El aviso del sistema permite verlo",
                                   "Sin ningún control nadie lo advierte: el sistema avisa el caso"])
def test_la_clausula_sobre_el_riesgo_sin_controles_no_niega_el_control(texto):
    assert _contradice(texto) is False


@pytest.mark.parametrize("texto", ["Sin controles es frecuente. Nada lo detecta en la carga",
                                   "Sin controles es frecuente, y el sistema no tiene control para verlo",
                                   "Sin controles es frecuente pero no se detecta luego"])
def test_negar_el_control_fuera_de_esa_clausula_se_sigue_rechazando(texto):
    assert _contradice(texto) is True


# ── la deteccion inicial 2 sin sustento pasa a 3 ───────────────────────────

SE_VE = "El operador se encuentra el hueco y se nota en el momento"


@pytest.mark.parametrize("texto", [SE_VE, "Se notaría al abrir la planilla", "La diferencia es evidente para cualquiera",
                                   "El faltante queda a la vista", "El corte salta a la vista", "Se vería enseguida en la mesada",
                                   "Sin controles se advierte igual al usarlo"])
def test_un_inicial_2_con_sustento_se_queda(texto):
    assert coh.preparar([_fila("f1", fundamento=texto)], _p()) == {}


@pytest.mark.parametrize("texto", ["Alguien tendria que comparar contra el original", "El cambio no se nota a simple vista",
                                   "No es evidente para quien lo usa", "La integridad se ve afectada", ""])
def test_un_inicial_2_sin_sustento_pasa_a_3_con_aviso(texto):
    c = coh.preparar([_fila("f1", fundamento=texto)], _p())["f1"]
    assert (c["D_propuesta"], c["Dres_propuesta"]) == (3, 3)
    assert c["coherencia"] == [{"c": "inicial_d_corregido", "D": 2, "Dres": 2, "por": "sin_sustento"}]      # el origen es un codigo cerrado
    assert mod.campos_ok(c) and coh.preparar([_fila("f1", fundamento=texto, D_propuesta=3)], _p()) == {}


def test_la_residual_con_lectura_positiva_queda_en_2_y_lo_decidido_no_se_toca():
    base = _fila("f1")["campos"]
    lectura = {"control": ctl.huella_control(CITADO), "detecta": True}
    fila = _fila("f1", origenes=[{"tipo": "frs", "ref": "FRS-001"}], control=CITADO, lectura=lectura)
    c = coh.preparar([fila], _p())["f1"]
    assert (c["D_propuesta"], c["Dres_propuesta"]) == (3, 2) and base["D_propuesta"] == 2
    assert coh.preparar([_fila("f1", estado="aceptado")], _p()) == {}


def test_si_la_lectura_no_reescribe_el_fundamento_del_valor_corregido_queda_avisado():
    fila = _fila("f1")
    fila["campos"] = coh.preparar([fila], _p())["f1"]
    c = _aplicar([fila], _voto())["campos"]["f1"]
    assert _codigos(c) == ["inicial_d_corregido", "fundamento_desactualizado"]


def test_el_trabajo_corrige_antes_de_la_lectura_y_el_lote_lleva_el_valor_nuevo(tmp_path):
    m = _mundo(tmp_path, [{"filas": [_voto(fundamento=NUEVO)]}])
    assert _correr(m) == "listo"
    assert 'D="3"' in m.prov.usuarios[-1]
    c = next(f for f in alm.filas_de(m.db, m.tid) if f["clase"] == "riesgo")["campos"]
    assert c["D_propuesta"] == 3 and _codigos(c) == ["inicial_d_corregido", "fundamento_reescrito"]
    assert coh.entrada(alm.obtener(m.db, "P1", m.tid)["progreso"])["corregidos"] == 1


# ── una exclusion no cubre a un requisito de criticidad alta ───────────────

def _con_criticidad(criticidad):
    p = _p()
    r = next(r for r in p["urs"]["requisitos"] if r["id"] == "URS-002")
    r.update(criticidad=criticidad, grupo="Registro", texto="anular un resultado cargado por error")
    return p


def _dos_requisitos():
    return _fila("f1", urs=("URS-001", "URS-002"), origen_peligro=[{"tipo": "urs", "ref": "URS-001"}, {"tipo": "urs", "ref": "URS-002"}])


@pytest.mark.parametrize("criticidad, queda", [("CRITICO", True), ("ALTO", True), ("MEDIO", False)])
def test_una_exclusion_no_alcanza_para_quitar_un_requisito_de_criticidad_alta(criticidad, queda):
    p = _con_criticidad(criticidad)
    c = _aplicar([_dos_requisitos(), _excl("e1", urs="URS-002")], _voto(requisitos_ajenos=["URS-002"]), p=p)["campos"]["f1"]
    assert (c["urs"] == ["URS-001", "URS-002"]) is queda and _codigos(c) == ["requisito_ajeno" if queda else "requisito_quitado"]


def test_otro_riesgo_vivo_si_cubre_al_requisito_de_criticidad_alta():
    p = _con_criticidad("CRITICO")
    r = _aplicar([_dos_requisitos(), _fila("f2", urs=("URS-002",))], _voto("r01", requisitos_ajenos=["URS-002"]), _voto("r02"), p=p)
    assert r["campos"]["f1"]["urs"] == ["URS-001"]


def test_al_final_el_requisito_critico_sin_riesgo_queda_con_su_hallazgo():
    p = _con_criticidad("CRITICO")
    filas = [_fila("f1"), _excl("e1", urs="URS-002")]
    campos = cons.revisar_criticas(filas, p)["e1"]
    assert campos["consolidacion"] == [{"c": "exclusion_indebida", "m": "funcion_central"}] and mod.campos_ok(campos)
    filas[1]["campos"] = campos
    assert ("exclusion_indebida", "URS-002") in cons.hallazgos({"progreso": []}, filas)
    assert cons.revisar_criticas(filas, p) == {} and cons.revisar_criticas([_fila("f1", urs=("URS-002",)), _excl("e1", urs="URS-002")], p) == {}


def test_un_origen_de_correccion_desconocido_no_es_valido():
    base = {"c": "inicial_d_corregido", "D": 2, "Dres": 2}
    assert mod.campos_ok({**_fila("f1")["campos"], "coherencia": [{**base, "por": "sin_sustento"}]})
    assert not mod.campos_ok({**_fila("f1")["campos"], "coherencia": [{**base, "por": "texto libre"}]})


def test_al_reanudar_la_correccion_del_codigo_se_cuenta_una_sola_vez(tmp_path):
    m = _mundo(tmp_path, [{"_error": "limite"}, {"filas": [_voto()]}])
    assert _correr(m) == "listo" and coherencia_de(alm.obtener(m.db, "P1", m.tid)["progreso"])["corregidos"] == 1
    m.db.execute("UPDATE redactor_trabajos SET estado = 'en_cola' WHERE id = ?", (m.tid,))
    assert _correr(m) == "listo"
    resumen = coherencia_de(alm.obtener(m.db, "P1", m.tid)["progreso"])
    assert resumen["corregidos"] == 1 and resumen["resultado"] == "leida" and "corregidas" not in resumen


# ── el riesgo que cuelga solo de un requisito de alcance y se declara ajeno ──

def _con_alcance(*ids, criticidad="MEDIO"):
    p = _p()
    for r in p["urs"]["requisitos"]:
        if r["id"] in ids:
            r.update(grupo="Alcance", texto="queda fuera del alcance la facturacion de los ensayos", criticidad=criticidad)
    assert all(infra.cuelga_solo_de_delimitacion([i], p) for i in ids)
    return p


def test_el_riesgo_sobre_alcance_declarado_ajeno_se_descarta_y_el_requisito_queda_excluido():
    p = _con_alcance("URS-002")
    r = _aplicar([_fila("f1", urs=("URS-002",))], _voto(requisitos_ajenos=["URS-002"], fundamento=NUEVO), p=p)
    assert r["descartar"] == ["f1"] and r["campos"] == {}
    (e,) = r["excluir"]
    assert e["clase"] == "exclusion" and e["texto"] == infra.MOTIVO_SOLO_DELIMITA and e["campos"] == {"urs": ["URS-002"], "marcador": False}
    assert mod.campos_ok(e["campos"])


def test_con_dos_requisitos_de_alcance_hacen_falta_los_dos_ajenos():
    p = _con_alcance("URS-001", "URS-002")
    fila = _fila("f1", urs=("URS-001", "URS-002"))
    r = _aplicar([fila], _voto(requisitos_ajenos=["URS-002"]), p=p)
    assert r["descartar"] == [] and _codigos(r["campos"]["f1"]) == ["requisito_ajeno"]
    r = _aplicar([fila], _voto(requisitos_ajenos=["URS-001", "URS-002"]), p=p)
    assert r["descartar"] == ["f1"] and [e["campos"]["urs"] for e in r["excluir"]] == [["URS-001"], ["URS-002"]]


@pytest.mark.parametrize("otra", [_fila("f2", urs=("URS-002",)), _excl("e1", urs="URS-002")])
def test_no_se_agrega_exclusion_si_el_requisito_ya_tiene_otro_riesgo_o_exclusion(otra):
    p = _con_alcance("URS-002")
    votos = [_voto("r01", requisitos_ajenos=["URS-002"])] + ([_voto("r02")] if otra["clase"] == "riesgo" else [])
    r = _aplicar([_fila("f1", urs=("URS-002",)), otra], *votos, p=p)
    assert r["descartar"] == ["f1"] and r["excluir"] == []


def test_dos_riesgos_descartados_del_mismo_requisito_dan_una_sola_exclusion():
    p = _con_alcance("URS-002")
    r = _aplicar([_fila("f1", urs=("URS-002",)), _fila("f2", urs=("URS-002",))], _voto("r01", requisitos_ajenos=["URS-002"]),
                 _voto("r02", requisitos_ajenos=["URS-002"]), p=p)
    assert r["descartar"] == ["f1", "f2"] and len(r["excluir"]) == 1


@pytest.mark.parametrize("sostiene", [{"gap": "GAP-01"}, {"contradiccion": True}, {"fc": "FC-01"}])
def test_con_brecha_contradiccion_o_funcion_critica_se_queda_con_su_aviso(sostiene):
    r = _aplicar([_fila("f1", urs=("URS-002",), **sostiene)], _voto(requisitos_ajenos=["URS-002"]), p=_con_alcance("URS-002"))
    assert r["descartar"] == [] and r["excluir"] == [] and _codigos(r["campos"]["f1"]) == ["requisito_ajeno"]


def test_un_requisito_que_pide_una_funcion_no_se_descarta():
    r = _aplicar([_fila("f1", urs=("URS-002",))], _voto(requisitos_ajenos=["URS-002"]))
    assert r["descartar"] == [] and _codigos(r["campos"]["f1"]) == ["requisito_ajeno"]


def test_la_revision_de_criticas_no_senala_la_exclusion_de_alcance():
    p = _con_alcance("URS-002", criticidad="CRITICO")
    r = _aplicar([_fila("f1", urs=("URS-002",))], _voto(requisitos_ajenos=["URS-002"]), p=p)
    excl = {**r["excluir"][0], "id": "e1", "estado": "propuesto"}
    assert cons.revisar_criticas([_fila("f1", urs=("URS-002",), estado="descartado"), excl], p) == {}


def test_el_trabajo_descarta_el_riesgo_sobre_alcance_y_deja_la_exclusion_recuperable(tmp_path):
    m = _mundo(tmp_path, [{"filas": [_voto(requisitos_ajenos=["URS-001"])]}])
    p = _con_alcance("URS-001")
    m.t._leer_fuentes = lambda db, pid, tipo: {"ok": True, "faltantes": [], "avisos": [], "paquete": p}
    m.db.execute("UPDATE redactor_trabajos SET huella_fuentes = ? WHERE id = ?", (fu.huella_paquete(p), m.tid))
    r1 = riesgo(urs=["URS-001"], peligro="Un resultado se anula sin dejar motivo y se pierde el dato original",
                origen_peligro=[{"tipo": "urs", "ref": "URS-001"}])
    m.prov._guion[0] = salida([r1])
    # al redactar se saca solo lo que cuelga de alcance sin nada que lo sostenga: aca la fila llega ya escrita
    original = infra.sin_funcion
    infra.sin_funcion = lambda *a: None
    try:
        assert _correr(m) == "listo"
    finally:
        infra.sin_funcion = original
    filas = alm.filas_de(m.db, m.tid)
    (fila,) = [f for f in filas if f["clase"] == "riesgo"]
    assert fila["estado"] == "descartado" and fila["confirmado"]["_consolidacion"]["c"] == "riesgo_sobre_alcance"
    excl = [f for f in filas if f["clase"] == "exclusion" and f["campos"]["urs"] == ["URS-001"]]
    assert len(excl) == 1 and excl[0]["estado"] == "propuesto" and excl[0]["texto"] == infra.MOTIVO_SOLO_DELIMITA
    assert alm.obtener(m.db, "P1", m.tid)["descartados"]["riesgo_sobre_alcance"] == 1
    assert _entrada(m)["resultado"] == "leida"
