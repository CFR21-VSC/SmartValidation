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


@pytest.mark.parametrize("texto", ["El sistema alerta el desvio", "Avisa al supervisor en el momento", "Notifica la baja"])
def test_deteccion_automatica(texto):
    assert ctl.tipos_de_control(texto)[2] is True, texto


@pytest.mark.parametrize("texto", ["El Jefe revisa las bajas", "Registra cada cambio", "El analista avisa al supervisor", "Aviso manual por correo",
                                   "No avisa el desvio"])
def test_lo_que_no_es_deteccion_automatica(texto):
    assert ctl.tipos_de_control(texto)[2] is False, texto


# ── familias de verbos ampliadas, falsos positivos y bloqueo (solo P) ─────


@pytest.mark.parametrize("texto", [
    "La baja se habilita solo cuando el pedido tiene motivo", "El envio se hace recien cuando el Jefe firma", "No avanza hasta que se complete el peso",
    "El rotulo se imprime una vez aprobado el pedido", "No deja cargar un pedido repetido", "No se habilita el boton de baja",
    "No acepta un peso negativo", "No avanza al paso siguiente", "Admite como maximo dos cargas", "Hay unicos valores elegibles en la lista",
    "El deposito solo accede a sus pedidos"])
def test_familias_preventivas_nuevas(texto):
    assert ctl.tipos_de_control(texto)[0] is True, texto


@pytest.mark.parametrize("texto", [
    "El sistema considera valido el peso solo si coincide", "Toma como conforme la medida solo cuando cierra la suma",
    "El pedido pasa a estado Rechazado", "Muestra el motivo del rechazo", "No deja rastro del cambio", "Avisa solo cuando el peso cambia"])
def test_no_son_preventivos(texto):
    assert ctl.tipos_de_control(texto)[0] is False, texto


# ── criterios del dueno (2026-12-25): sesion y contrasena bajan UN paso; firmar con usuario y contrasena no baja ──


@pytest.mark.parametrize("texto", [
    "La sesion se cierra tras un rato sin uso", "El sistema cierra solo la sesion inactiva", "La contraseña vence cada tanto",
    "La clave caduca y el sistema exige cambiarla"])
def test_cierre_de_sesion_y_vencimiento_de_clave_bajan_solo_un_paso(texto):
    assert ctl.tipos_de_control(texto)[0] is True, texto
    valores = {"P": 3, "D": 2, "Pres": 1, "Dres": 2}
    assert ctl.residual_indebido(texto, valores, True, False) == {"Pres": 2}, texto
    assert ctl.residual_indebido(texto, {**valores, "Pres": 2}, True, False) == {}, texto


def test_un_bloqueo_junto_al_cierre_de_sesion_baja_todo_lo_que_impide():
    texto = "La sesion se cierra sola. El sistema no permite repetir el pedido"
    assert ctl.residual_indebido(texto, {"P": 3, "D": 2, "Pres": 1, "Dres": 2}, True, False) == {}


@pytest.mark.parametrize("texto", [
    "Se firma con su usuario y contraseña", "La baja exige la firma del Jefe con usuario y contraseña",
    "Para firmar el pedido se requiere el usuario y la contraseña"])
def test_firmar_con_usuario_y_contrasena_no_baja_la_probabilidad(texto):
    assert ctl.tipos_de_control(texto)[0] is False, texto


@pytest.mark.parametrize("texto", [
    "No permite dar de baja sin la firma con usuario y contraseña", "El sistema impide cerrar el pedido si falta la firma con su clave"])
def test_un_bloqueo_por_falta_de_firma_sigue_siendo_un_bloqueo(texto):
    assert ctl.tipos_de_control(texto)[:2] == (True, False), texto


@pytest.mark.parametrize("texto", [
    "Conserva el valor original junto al nuevo", "El dato anterior se guarda en la ficha", "La baja queda numerada", "La version queda guardada",
    "Una segunda persona confirma la baja", "Marca los pedidos vencidos y los muestra en una lista"])
def test_familias_detectivas_nuevas(texto):
    assert ctl.tipos_de_control(texto)[1] is True, texto


@pytest.mark.parametrize("texto", ["El registrador de planta carga el peso", "El equipo registrador esta en la sala"])
def test_el_registrador_no_es_detectivo(texto):
    assert ctl.tipos_de_control(texto)[1] is False, texto


@pytest.mark.parametrize("texto", ["El sistema bloquea la carga repetida", "El sistema rechaza el peso fuera de rango", "Impide el alta repetida"])
def test_un_bloqueo_baja_solo_P(texto):
    assert ctl.tipos_de_control(texto) == (True, False, False), texto
    assert ctl.residual_indebido(texto, {"P": 3, "D": 3, "Pres": 1, "Dres": 2}, True, False) == {"Dres": 3}, texto


# ── control circular: la funcion cuya falla es el peligro no es su control ─────


@pytest.mark.parametrize("peligro,control", [
    ("El sistema no marca el pedido vencido y se despacha", "El sistema marca el pedido vencido"),
    ("La baja de un pedido no se registra y se pierde el motivo", "El sistema registra la baja de cada pedido y su motivo"),
    ("El sistema deja de avisar el faltante de stock al deposito", "Avisa el faltante de stock al deposito"),
    ("Falla el bloqueo del pedido vencido y se despacha", "El sistema bloquea el pedido vencido")])
def test_control_circular(peligro, control):
    assert ctl.es_circular(peligro, control) is True, peligro


@pytest.mark.parametrize("peligro,control", [
    ("Se carga un peso erroneo y no se avisa al deposito", "El sistema valida el peso al cargar"),
    ("El operador no registra la baja del pedido", "El sistema exige registrar la baja del pedido"),
    ("La baja de un pedido no se registra", "Un supervisor revisa cada semana las bajas contra el remito"),
    ("Se despacha un pedido vencido sin permiso", "El sistema exige permiso para despachar un pedido vencido"),
    ("El sistema no marca el pedido vencido", "El sistema marca el pedido vencido y avisa al Jefe"),
    ("El peso se carga mal en el pedido", "El sistema marca el peso del pedido"),
    ("El sistema no marca el pedido vencido", "")])
def test_en_la_duda_no_es_circular(peligro, control):
    assert ctl.es_circular(peligro, control) is False, peligro


def test_recorte_del_control_circular():
    valores = {"P": 3, "D": 3, "Pres": 2, "Dres": 2}
    peligro, control = "La baja no se registra", "El sistema registra la baja"
    assert ctl.recorte(peligro, control, valores, True, False) == ({"Pres": 3, "Dres": 3}, "control_circular")
    assert ctl.recorte(peligro, control, valores, True, True) == ({}, "")                       # con mitigacion aceptada decide la persona
    assert ctl.recorte(peligro, "", valores, False, False) == ({"Pres": 3, "Dres": 3}, "sin_control")


def test_calcular_informa_lo_que_el_control_no_permite_sin_cambiar_lo_elegido():
    c = ca.calcular(_item(control="Revisa cada alta", confirmado={"Pres": 1, "Dres": 2}), _p())
    assert c["Pres"] == 1 and c["indebido"] == {"Pres": 3}


# ── circular contra el requisito trazado, no solo contra la negacion literal ─────

URS_VENCIDO = "impedir la asignación de un vehículo con la habilitación vencida"


@pytest.mark.parametrize("peligro,control,urs", [
    ("Sale un envío en un vehículo que ya no está habilitado", "El sistema no deja asignar un vehículo con habilitación vencida", URS_VENCIDO),
    ("El remito sale con datos de otro pedido", "El sistema completa el remito con los datos del pedido elegido",
     "completar el remito con los datos del pedido")])
def test_circular_contra_el_requisito_trazado(peligro, control, urs):
    assert ctl.es_circular(peligro, control) is False                      # no hay negacion literal
    assert ctl.es_circular(peligro, control, [urs]) is True
    assert ctl.recorte(peligro, control, {"P": 3, "D": 3, "Pres": 1, "Dres": 3}, True, False, [urs]) == ({"Pres": 3}, "control_circular")


@pytest.mark.parametrize("peligro,control,urs", [
    ("Sale un envío en un vehículo que ya no está habilitado", "El jefe de flota revisa cada semana las asignaciones contra la planilla de vencimientos",
     URS_VENCIDO),
    ("Sale un envío en un vehículo que ya no está habilitado", "El sistema avisa cada mañana al jefe de flota los permisos por vencer", URS_VENCIDO),
    ("La baja de un pedido queda sin explicación", "Exige la firma de un supervisor para cada baja", "registrar la baja de pedidos con su motivo"),
    ("Sale un envío en un vehículo que ya no está habilitado", "Un segundo operador verifica la habilitación vencida del vehículo", URS_VENCIDO)])
def test_un_control_independiente_no_es_circular(peligro, control, urs):
    assert ctl.es_circular(peligro, control, [urs]) is False, control


def test_un_requisito_ajeno_al_peligro_no_vuelve_circular_al_control():
    assert ctl.es_circular("Se pierde el precinto del bulto en el camino", "El sistema completa el remito con los datos del pedido",
                           ["completar el remito con los datos del pedido"]) is False


# ── residual esperado con la mitigacion propuesta ────────────────────────────

def _quieta(texto, S=4, P=3, D=3, control="", **kw):
    """Una mitigacion aceptada que no baja el residual (Pres = P y Dres = D)."""
    return _item(S, P, D, P, D, control=control, origenes=(), mitigacion=texto, confirmado={"mitigacion": "aceptada"}, **kw)


@pytest.mark.parametrize("texto,tipos,pesp,desp", [
    ("Bloquear el alta sin motivo", (True, False, False), 2, 3),
    ("Revisar cada semana las altas", (False, True, False), 3, 2),
    ("El sistema alerta al responsable ante cada alta sin motivo", (False, True, True), 3, 2),
    ("Bloquear el alta sin motivo y revisar cada semana", (True, True, False), 2, 2),
    ("Capacitar al personal", (False, False, False), 3, 3)])
def test_residual_esperado_segun_el_tipo_de_mitigacion(texto, tipos, pesp, desp):
    assert ctl.tipos_de_control(texto) == tipos
    e = ca.esperado(_quieta(texto), _p())
    assert (e["PresEsperado"], e["DresEsperado"], e["RREsperado"]) == (pesp, desp, 4 * pesp * desp)
    assert e["nivelEsperado"] == ab.riesgo().clasificar_riesgo(4, pesp, desp, "v2")["nivel"]
    assert all(type(e[k]) is int for k in ("PresEsperado", "DresEsperado", "RREsperado"))


def test_el_esperado_nunca_supera_al_residual_ni_baja_de_1():
    e = ca.esperado(_quieta("Bloquear el alta sin motivo y revisar cada semana", P=1, D=1), _p())
    assert (e["PresEsperado"], e["DresEsperado"], e["RREsperado"]) == (1, 1, 4)


def test_una_mitigacion_nunca_da_deteccion_esperada_1(monkeypatch):
    for tipos, D, desp in (((False, False, True), 3, 2), ((False, True, True), 2, 2), ((False, False, True), 1, 1)):
        monkeypatch.setattr(ctl, "tipos_de_control", lambda _t, tipos=tipos: tipos)
        assert ca.esperado(_quieta("x", D=D), _p())["DresEsperado"] == desp, (tipos, D)


def test_con_S_5_el_nivel_esperado_nunca_es_bajo():
    e = ca.esperado(_quieta("El sistema alerta y bloquea el alta sin motivo", S=5, P=2, D=1), _p())
    assert e["RREsperado"] == 5 and e["nivelEsperado"] == "MEDIO"


def test_sin_cuenta_esperada():
    bajo = _item(control="", origenes=(), mitigacion="Bloquear el alta", confirmado={"mitigacion": "aceptada"})      # ya bajo el residual
    assert ca.residual_efectivo(bajo, _p()) != (3, 3) and ca.esperado(bajo, _p()) == {}
    sin = _item(P=3, D=3, Pres=3, Dres=3, control="", origenes=())
    assert ca.esperado(sin, _p()) == {}
    propuesta = _item(control="", origenes=(), mitigacion="Bloquear el alta")          # nadie la acepto: no va en la fila
    assert ca.esperado(propuesta, _p()) == {}
