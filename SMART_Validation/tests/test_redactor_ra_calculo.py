"""Redactor del RA, T7: nivel, residual y mitigacion calculados por codigo. Datos inventados; sin proveedor."""
import pytest

from _ra_helper import paquete
from agentes import redactor_base_autoverificar as ab, redactor_ra_calculo as ca, redactor_ra_control as ctl


def _p():
    p = paquete()
    p["documentos"] = [{"documento_id": "d1", "codigo": "MAN-X-001", "sigla": "MAN", "titulo": "Manual", "version": "1", "levantamiento_id": "l1",
                        "items": [{"ref": "d1:i1", "nombre": "Alta", "detalle": "x", "modulo": "Registro", "decision": "usa", "tipo": "otro", "citas": []}]}]
    p["mapa"] = {"pasos": [{"id": "PASO-1"}]}
    p["ficha"] = {"interfaces": [{"ref": "interfaces.1", "nombre": "Balanza"}], "roles_usuarios": "Analista"}
    return p


def _item(S=3, P=3, D=3, Pres=1, Dres=1, control="Revisa cada alta", mitigacion="", origenes=(("manual", "d1:i1"),), confirmado=None, urs=("URS-001",)):
    return {"clase": "riesgo", "texto": "peligro", "origenes": [{"tipo": t, "ref": r} for t, r in origenes],
            "campos": {"urs": list(urs), "control": control, "mitigacion": mitigacion, "S_propuesta": S, "P_propuesta": P, "D_propuesta": D,
                       "Pres_propuesta": Pres, "Dres_propuesta": Dres, "respaldo_residual": "ninguno"},
            "confirmado": confirmado or {}}


def test_valores_confirmado_manda_y_falta_cae_en_propuesto():
    it = _item(S=3, P=2, D=2, confirmado={"S": 4, "P": 3})
    assert ca.valores(it) == {"S": 4, "P": 3, "D": 2, "Pres": 1, "Dres": 1}


def test_rr_es_S_por_residuales():
    r = ca.calcular(_item(S=3, P=3, D=3, Pres=2, Dres=1), _p())
    assert r["RI"] == 27 and r["Pres"] == 2 and r["Dres"] == 1 and r["RR"] == 6 and r["respaldo"] == "control"
    assert r["nivel"] == "ALTO" and r["nivel_residual"] == "BAJO"


def test_rr_nunca_menor_que_S():
    r = ca.calcular(_item(S=4, P=3, D=3, Pres=1, Dres=1), _p())
    assert r["RR"] == 4 >= 4


def test_mitigacion_rechazada_no_baja():
    it = _item(control="", origenes=(), mitigacion="Doble revision", confirmado={})
    assert ca.residual_efectivo(it, _p()) == (3, 3)
    it["confirmado"] = {"mitigacion": "rechazada"}
    assert ca.residual_efectivo(it, _p()) == (3, 3)
    assert ca.calcular(it, _p())["respaldo"] == "ninguno" and ca.calcular(it, _p())["RR"] == 27


def test_mitigacion_aceptada_baja():
    it = _item(control="", origenes=(), mitigacion="Doble revision", confirmado={"mitigacion": "aceptada"})
    assert ca.mitigacion_aceptada(it) is True
    assert ca.residual_efectivo(it, _p()) == (1, 2)       # el detector no baja a 1 sin control citado
    assert ca.calcular(it, _p())["respaldo"] == "mitigacion"


def test_mitigacion_aceptada_pero_vacia_no_baja():
    it = _item(control="", origenes=(), mitigacion="", confirmado={"mitigacion": "aceptada"})
    assert ca.mitigacion_aceptada(it) is False and ca.residual_efectivo(it, _p()) == (3, 3)


def test_mitigacion_editada_cuenta():
    it = _item(control="", origenes=(), mitigacion="", confirmado={"mitigacion": "aceptada", "campos": {"mitigacion": "Doble revision"}})
    assert ca.mitigacion_aceptada(it) is True


def test_control_sin_origen_existente_no_baja():
    assert ca.control_citado(_item(origenes=(("manual", "d9:i9"),)), _p()) is False
    assert ca.residual_efectivo(_item(origenes=(("manual", "d9:i9"),)), _p()) == (3, 3)
    assert ca.residual_efectivo(_item(origenes=()), _p()) == (3, 3)
    assert ca.residual_efectivo(_item(control="", origenes=(("manual", "d1:i1"),)), _p()) == (3, 3)
    assert ca.residual_efectivo(_item(origenes=(("otro", "d1:i1"),)), _p()) == (3, 3)


@pytest.mark.parametrize("tipo,ref", [("manual", "d1:i1"), ("mapa", "PASO-1"), ("ficha", "interfaces.1"), ("ficha", "roles_usuarios"), ("frs", "FRS-001")])
def test_control_citado_por_cada_tipo(tipo, ref):
    assert ca.control_citado(_item(origenes=((tipo, ref),)), _p()) is True


def test_residual_nunca_supera_el_inicial_ni_baja_sin_respaldo():
    assert ca.residual_efectivo(_item(P=2, D=2, Pres=3, Dres=3), _p()) == (2, 2)


def test_control_baja_hasta_D_1():
    assert ca.residual_efectivo(_item(Pres=1, Dres=1), _p()) == (1, 1)


def test_S5_nunca_bajo():
    r = ca.calcular(_item(S=5, P=1, D=1, Pres=1, Dres=1), _p())
    assert r["RR"] == 5 and r["nivel"] != "BAJO" and r["nivel_residual"] != "BAJO"


def test_valores_invalidos_no_lanzan():
    r = ca.calcular(_item(S=9, P="x"), _p())
    assert r["nivel"] is None and r["RI"] is None
    assert ca.calcular({}, {})["nivel"] is None


def test_usa_la_funcion_unica_de_escala(monkeypatch):
    llamadas = []
    original = ab.riesgo().clasificar_riesgo

    def espia(s, p, d, escala="v2"):
        llamadas.append(escala)
        return original(s, p, d, escala)
    monkeypatch.setattr(ab.riesgo(), "clasificar_riesgo", espia)
    ca.calcular(_item(), _p())
    assert llamadas == ["v2", "v2"]


def test_S_sugerida_desde_criticidad_heredada():
    p = _p()
    assert ca.S_sugerida(_item(urs=("URS-001",)), p) == 4        # CRITICO
    assert ca.S_sugerida(_item(urs=("URS-002",)), p) == 3        # ALTO
    assert ca.S_sugerida(_item(urs=("URS-003",)), p) == 2        # MEDIO
    assert ca.S_sugerida(_item(urs=("URS-003", "URS-002")), p) == 3   # la mayor
    assert ca.S_sugerida(_item(urs=("URS-999",)), p) is None
    assert ca.S_sugerida({}, {}) is None


CONTROL_INVENTADO = "El sistema bloquea automáticamente la cámara y exige la firma electrónica del responsable"


def test_control_que_la_fuente_no_describe_no_baja_el_residual():
    inventado = _item(control=CONTROL_INVENTADO, origenes=(("frs", "FRS-001"),))
    assert ca.control_citado(inventado, _p()) is False
    r = ca.calcular(inventado, _p())
    assert r["respaldo"] == "ninguno" and (r["Pres"], r["Dres"]) == (3, 3) and ca.residual_efectivo(inventado, _p()) == (3, 3)
    real = _item(control="El sistema registra cada muestra", origenes=(("frs", "FRS-001"),))
    assert ca.control_citado(real, _p()) is True and ca.calcular(real, _p())["respaldo"] == "control"


def test_control_editado_por_la_persona_se_juzga_con_lo_vigente():
    it = _item(control="El sistema registra cada muestra", origenes=(("frs", "FRS-001"),), confirmado={"campos": {"control": CONTROL_INVENTADO}})
    assert ca.control_citado(it, _p()) is False and ca.calcular(it, _p())["respaldo"] == "ninguno"
    it = _item(control=CONTROL_INVENTADO, origenes=(("frs", "FRS-001"),), confirmado={"campos": {"control": "El sistema registra cada muestra"}})
    assert ca.control_citado(it, _p()) is True


def test_la_mitigacion_aceptada_sigue_respaldando_si_el_control_no_pasa():
    it = _item(control=CONTROL_INVENTADO, origenes=(("frs", "FRS-001"),), mitigacion="Doble revision", confirmado={"mitigacion": "aceptada"})
    assert ca.calcular(it, _p())["respaldo"] == "mitigacion"


def test_S_sugerida_nunca_queda_bajo_el_piso():
    p = _p()
    for r in p["urs"]["requisitos"]:
        if r["id"] == "URS-003":
            r["texto"] = "emitir una alarma cuando la temperatura de la cámara sale de rango"       # criticidad MEDIO (2) pero con piso 4
    assert ca.S_sugerida(_item(urs=("URS-003",)), p) == 4
    assert ca.S_sugerida(_item(urs=("URS-003", "URS-001")), p) == 4                                  # CRITICO (4) y piso 4
    for r in p["urs"]["requisitos"]:
        r["criticidad"] = "BAJO"
    assert ca.S_sugerida(_item(urs=("URS-003",)), p) == 4                                            # sin criticidad que sugiera, el piso igual cuenta
    assert ca.S_sugerida(_item(urs=("URS-001",)), p) is None


# ── que dimension puede bajar cada control: preventivo (P), detectivo (D), aviso automatico (D = 1) ─────


@pytest.mark.parametrize("texto", ["Impide el alta repetida", "El sistema bloquea la cuenta", "Exige un motivo", "Obliga a confirmar", "Valida el formato",
                                   "Restringe la baja al rol", "No permite editar el dato", "Requiere doble firma", "Rechaza el valor fuera de rango",
                                   "Solo el Jefe puede anular"])
def test_verbos_preventivos(texto):
    assert ctl.tipos_de_control(texto)[0] is True, texto


@pytest.mark.parametrize("texto", ["Detecta el valor repetido", "Alerta el desvio", "Avisa al analista", "Notifica la baja", "Registra cada cambio",
                                   "Deja rastro del cambio", "Reporta las diferencias", "Concilia los saldos cada mes", "El Jefe revisa las bajas"])
def test_verbos_detectivos(texto):
    assert ctl.tipos_de_control(texto)[1] is True, texto


@pytest.mark.parametrize("texto", ["Revisa cada alta", "Registra cada cambio", "Lleva los registros del area", "El sistema validado guarda el dato",
                                   "Asiste al operador", "No bloquea la cuenta"])
def test_lo_que_no_es_preventivo(texto):
    assert ctl.tipos_de_control(texto)[0] is False, texto


@pytest.mark.parametrize("texto", ["Valida el formato", "Lleva los registros del area", "Asiste al operador", "No avisa ni deja rastro", "El sistema validado"])
def test_lo_que_no_es_detectivo(texto):
    assert ctl.tipos_de_control(texto)[1] is False, texto


@pytest.mark.parametrize("texto", ["El sistema alerta el desvio", "Avisa al supervisor en el momento", "Notifica la baja", "Bloquea la carga repetida"])
def test_deteccion_automatica(texto):
    assert ctl.tipos_de_control(texto)[2] is True, texto


@pytest.mark.parametrize("texto", ["El Jefe revisa las bajas", "Registra cada cambio", "El analista avisa al supervisor", "Aviso manual por correo",
                                   "No avisa el desvio"])
def test_lo_que_no_es_deteccion_automatica(texto):
    assert ctl.tipos_de_control(texto)[2] is False, texto
