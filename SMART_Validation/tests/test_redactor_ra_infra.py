"""Redactor del RA: un riesgo que trata SOLO de infraestructura no va al RA (se ve como pendiente para el IRA). Conservador: si mezcla una
falla del sistema, se queda. Datos inventados (LIMS Prueba); sin proveedor."""
import copy

import pytest

from agentes import redactor_ra_infra as infra, redactor_ra_modelo as mod, redactor_ra_tandas as ta
from test_redactor_ra_modelo import P, T_ACC, _p, riesgo, salida

SOLO = ["La caida del servicio en la nube del proveedor deja sin acceso a los registros de las cuentas",
        "El servidor deja de responder y no se pueden consultar las cuentas del laboratorio",
        "Una falla de la computadora del analista interrumpe el trabajo con las cuentas",
        "El respaldo de los datos no se ejecuta y las cuentas no se pueden recuperar",
        "La copia de seguridad queda incompleta y la restauracion de la base pierde cuentas",
        "Un corte de la red impide consultar las cuentas desde el laboratorio",
        "La copia de los parametros queda en un pendrive junto al equipo y si se daña no hay con que restaurar la configuracion de las cuentas",
        "El respaldo de la configuracion de las cuentas queda guardado junto al equipo y puede perderse",
        "El acceso desde la oficina a las cuentas alojadas en la nube del proveedor no funciona y no se pueden consultar",
        "La aplicacion alojada en la nube del proveedor no esta disponible en el turno noche",
        "La baja disponibilidad del servidor demora la consulta de las cuentas",
        "LIMS Prueba no esta disponible en el horario de atencion y no se pueden consultar las cuentas",
        "El sistema queda fuera de servicio durante la jornada y las cuentas se anotan en papel"]
MEZCLA = ["Al cortarse la red el sistema guarda la cuenta a medias y el dato queda incompleto",
          "La caida del servidor y el sistema no registra quien bloqueo la cuenta del analista",
          "Una cuenta queda sin bloquear tras varios intentos fallidos y permite el acceso indebido",
          "El analista borra una cuenta sin motivo y se pierde el registro del usuario",
          "Un ingreso sin respaldo documental permite crear una cuenta que nadie autorizo",
          "El administrador cambia la configuracion de las cuentas sin registrar el valor anterior",
          "Al restaurar una configuracion anterior el sistema aplica limites viejos a las cuentas",
          "El sistema no permite saber que una cuenta no esta disponible para el turno",
          "Un acceso no autorizado a la nube permite modificar las cuentas del laboratorio",
          "La cuenta de un analista no esta disponible en el turno noche porque quedo bloqueada"]


@pytest.mark.parametrize("texto", SOLO)
def test_un_peligro_solo_de_infraestructura_se_reconoce(texto):
    assert infra.solo_infraestructura(texto, P)


@pytest.mark.parametrize("texto", MEZCLA)
def test_en_la_duda_no_es_infraestructura(texto):
    assert not infra.solo_infraestructura(texto, P)


def test_si_el_respaldo_es_la_funcion_del_sistema_sus_fallas_quedan():
    p = copy.deepcopy(P)
    p["sistema"]["nombre"] = "Gestor de respaldos de prueba"
    assert not infra.solo_infraestructura(SOLO[3], p) and infra.solo_infraestructura(SOLO[0], p)


def _con_requisito(texto):
    p = _p()
    next(r for r in p["urs"]["requisitos"] if r["id"] == "URS-003")["texto"] = texto
    return p


def test_el_riesgo_se_descarta_contado_y_queda_pendiente_para_el_ira():
    v = mod.verificar(salida([riesgo(), riesgo(peligro=SOLO[0])]), T_ACC, P)
    assert [i["clase"] for i in v["items"]] == ["riesgo"] and v["descartados"] == {"infraestructura_al_ira": 1}
    assert v["al_ira"] == [{"urs": ["URS-003"], "texto": SOLO[0]}] and v["urs_descartados"] == {}


def test_un_requisito_de_infraestructura_huerfano_queda_excluido_al_ira():
    p = _con_requisito("respaldar la base de datos en el servidor cada dia")
    v = mod.verificar(salida([riesgo(peligro=SOLO[3])]), T_ACC, p)
    (e,) = v["items"]
    assert e["clase"] == "exclusion" and e["campos"] == {"urs": ["URS-003"], "marcador": False} and e["texto"] == infra.MOTIVO_AL_IRA
    assert mod.ctl.exclusion_indebida(e["texto"], "respaldar la base de datos en el servidor cada dia", "Accesos") is False
    assert v["urs_descartados"] == {}


def test_un_requisito_funcional_huerfano_no_se_excluye_al_ira_y_se_vuelve_a_pedir():
    v = mod.verificar(salida([riesgo(peligro=SOLO[0])]), T_ACC, P)
    assert v["items"] == [] and v["urs_descartados"] == {"URS-003": ["infraestructura_al_ira"]}
    assert "infraestructura_al_ira" in mod.EXPLICACION_DE_MOTIVO and "infraestructura_al_ira" in mod.MOTIVOS_DESCARTE


def test_la_tanda_guarda_lo_pendiente_para_el_ira():
    from agentes import redactor_perfil_ra as pra
    from agentes.proveedor import ProveedorSimulado
    prov = ProveedorSimulado([{"riesgos": [riesgo(), riesgo(peligro=SOLO[0])], "exclusiones": []}])
    r = pra.redactar_tanda(T_ACC, P, prov, modelo="claude-sonnet-5-5", tope_usd=5.0)
    assert r["al_ira"] == [{"urs": ["URS-003"], "texto": SOLO[0]}]


def test_las_instrucciones_dicen_que_esas_fallas_no_van():
    t = mod.texto_sistema()
    assert "alojamiento" in t and "servicio en la nube" in t and "falla del equipo" in t


# la redaccion habitual del riesgo: «puede/podria + infinitivo», plural y subjuntivo dicen lo mismo que el presente
EN_OTRO_TIEMPO = ["La aplicacion alojada en la nube del proveedor puede no estar disponible en la jornada y la consulta de las cuentas se demora",
                  "El sistema podria quedar fuera de servicio a media tarde y las cuentas se anotan en papel",
                  "El servidor puede dejar de responder y las cuentas no se consultan",
                  "Los servidores pueden llegar a caerse y las cuentas no se consultan",
                  "Que la aplicacion no este disponible demora la consulta de las cuentas"]

# el equipamiento (controlador, pantalla, panel) que deja de andar entero
EQUIPO = ["Si el PLC o la pantalla del equipo de la sala dejan de funcionar o pierden su programa, las cuentas no se consultan",
          "La pantalla tactil puede apagarse en plena tarea y las cuentas no se consultan",
          "Una falla del controlador logico deja la tarea de las cuentas detenida"]

FUNCIONA_MAL = ["El PLC no detiene la carga cuando la cuenta supera el limite",
                "La pantalla del equipo muestra un valor de la cuenta distinto del medido",
                "Una falla del PLC al calcular el total de la cuenta aprueba una incorrecta",
                "Una falla en el calculo que hace el PLC aprueba una cuenta incorrecta",
                "La pantalla falla al mostrar el estado y se aprueba una cuenta bloqueada",
                "El sistema puede no registrar quien bloqueo la cuenta cuando el servidor puede fallar",
                "El sistema puede permitir el ingreso mientras el servidor puede dejar de responder",
                "La pantalla puede apagarse con la carga de la cuenta a medias"]


@pytest.mark.parametrize("texto", EN_OTRO_TIEMPO + EQUIPO)
def test_se_reconoce_en_cualquier_tiempo_verbal_y_en_el_equipamiento(texto):
    assert infra.solo_infraestructura(texto, P)


@pytest.mark.parametrize("texto", FUNCIONA_MAL)
def test_un_equipo_que_funciona_mal_o_una_mezcla_se_queda(texto):
    assert not infra.solo_infraestructura(texto, P)


@pytest.mark.parametrize("requisito", ["alojar el sistema en un servicio contratado al proveedor",
                                       "alojar el sistema con su PLC junto a la linea"])
def test_el_requisito_de_alojamiento_huerfano_queda_excluido_al_ira(requisito):
    v = mod.verificar(salida([riesgo(peligro=EN_OTRO_TIEMPO[0])]), T_ACC, _con_requisito(requisito))
    assert [(i["clase"], i["texto"]) for i in v["items"]] == [("exclusion", infra.MOTIVO_AL_IRA)] and v["urs_descartados"] == {}


def test_el_nombre_de_una_etapa_del_proceso_no_es_una_mezcla_de_datos():
    assert infra.solo_infraestructura("El servidor de la sala de mezclado deja de responder y las cuentas no se consultan", P)
    assert infra.solo_infraestructura("Una falla de la computadora del area de mezcla interrumpe la consulta de las cuentas", P)


@pytest.mark.parametrize("texto", ["Al caerse el servidor se mezclan los registros de dos cuentas",
                                   "Una falla de la red deja datos de cuentas mezclados entre usuarios",
                                   "La caida del servidor puede mezclar las cuentas de dos analistas"])
def test_mezclar_datos_sigue_siendo_una_falla_del_sistema(texto):
    assert not infra.solo_infraestructura(texto, P)


# ── el requisito que solo delimita el alcance o describe el entorno ──

@pytest.mark.parametrize("grupo,texto", [
    ("Alcance", "seguir la autoclave desde el cierre de la puerta hasta la descarga, sin incluir el armado de la carga"),
    ("Alcance", "vigilar el deposito, sin registrar los turnos del personal"),
    ("Alcance", "controlar el circuito de envases desde la recepcion hasta el despacho"),
    ("Alcance", "anotar las entregas de reactivos como alcance funcional del sistema"),
    ("Alcance", "abarcar las balanzas de la sala de pesadas"),
    ("Alcance", "comprender el sector de estabilidad; la sala de retencion queda fuera"),
    ("Alcance", "cubrir el ciclo del reclamo, sin incluir la investigacion de laboratorio"),
    ("Alcance", "limitarse a la planta piloto, que no incluye el deposito"),
    ("Disponibilidad y continuidad", "alojar el sistema en el servidor de la empresa"),
    ("Disponibilidad y continuidad", "operar con alojamiento local, instalado en una computadora de la sala"),
    ("Disponibilidad y continuidad", "permitir que se accede desde las oficinas de la planta")])
def test_un_requisito_de_alcance_o_de_entorno_solo_delimita(grupo, texto):
    assert infra.delimita_alcance({"grupo": grupo, "texto": texto})


@pytest.mark.parametrize("grupo,texto", [
    ("Alcance", "calcular el promedio de las lecturas de una excursion y proponer el dictamen"),
    ("Alcance", "medir y registrar la conductividad, sin controlar la preparacion"),
    ("Alcance", "calcular el rendimiento desde la pesada hasta el envasado"),
    ("Alcance", "bloquear el lote que llega sin firma"),
    ("Alcance", "controlar las campanas de flujo de la planta"),
    ("Registro", "registrar cada movimiento desde el ingreso hasta la salida, sin incluir los ajustes"),
    ("Disponibilidad y continuidad", "registrar cada corte del servicio con su hora"),
    ("Seguridad y control de acceso", "reconocer los roles de usuario Analista y Supervisor"),
    ("", "vigilar el deposito, sin registrar los turnos del personal"),
    (None, "alojar el sistema en el servidor de la empresa")])
def test_un_requisito_funcional_o_sin_grupo_de_delimitacion_no_solo_delimita(grupo, texto):
    assert not infra.delimita_alcance({"grupo": grupo, "texto": texto})


# ── el riesgo que cuelga solo de requisitos de alcance o de entorno ──

ALCANCE = "controlar las cuentas desde el alta hasta la baja, sin incluir la nomina"
ENTORNO = "alojar el sistema en una computadora de la sala"
MANUAL, FRS = {"tipo": "manual", "ref": "d1:i3"}, {"tipo": "frs", "ref": "FRS-003"}


def _delimita(grupo, texto):
    p = _p()
    next(r for r in p["urs"]["requisitos"] if r["id"] == "URS-003").update(grupo=grupo, texto=texto)
    return p


def _citas(*extra):
    return [{"tipo": "urs", "ref": "URS-003"}, *extra]


@pytest.mark.parametrize("grupo,texto,citas", [("Alcance", ALCANCE, ()), ("Alcance", ALCANCE, (FRS,)),
                                               ("Disponibilidad y continuidad", ENTORNO, ()),
                                               ("Disponibilidad y continuidad", ENTORNO, (FRS, MANUAL))])
def test_el_riesgo_sin_apoyo_sobre_un_requisito_que_solo_delimita_se_descarta_y_el_requisito_queda_excluido(grupo, texto, citas):
    p = _delimita(grupo, texto)
    v = mod.verificar(salida([riesgo(origen_peligro=_citas(*citas))]), T_ACC, p)
    assert v["descartados"] == {"riesgo_sobre_alcance": 1} and v["urs_descartados"] == {}
    (e,) = v["items"]
    assert e["clase"] == "exclusion" and e["campos"] == {"urs": ["URS-003"], "marcador": False} and e["texto"] == infra.MOTIVO_SOLO_DELIMITA
    assert mod.ctl.exclusion_indebida(e["texto"], texto, grupo) is False


@pytest.mark.parametrize("grupo,texto", [("Disponibilidad y continuidad", ENTORNO), ("Alcance", ALCANCE)])
def test_lo_descartado_por_delimitacion_no_queda_pendiente_para_el_ira(grupo, texto):
    v = mod.verificar(salida([riesgo()]), T_ACC, _delimita(grupo, texto))      # habla de cuentas, no de infraestructura
    assert v["al_ira"] == [] and v["descartados"] == {"riesgo_sobre_alcance": 1}


def test_si_ademas_hubo_un_riesgo_de_infraestructura_la_exclusion_es_la_del_ira():
    p = _delimita("Disponibilidad y continuidad", "alojar el sistema en el servidor de la empresa")
    v = mod.verificar(salida([riesgo(peligro=SOLO[1]), riesgo()]), T_ACC, p)
    assert [(i["clase"], i["texto"]) for i in v["items"]] == [("exclusion", infra.MOTIVO_AL_IRA)]
    assert v["al_ira"] == [{"urs": ["URS-003"], "texto": SOLO[1]}] and v["urs_descartados"] == {}


def test_el_motivo_del_descarte_esta_registrado():
    assert "riesgo_sobre_alcance" in mod.MOTIVOS_DESCARTE and "riesgo_sobre_alcance" in mod.EXPLICACION_DE_MOTIVO


@pytest.mark.parametrize("grupo,texto,extra", [
    ("Alcance", ALCANCE, {"origen_peligro": _citas(MANUAL)}),                      # un limite declarado que una fuente describe
    ("Alcance", ALCANCE, {"gap": "GAP-001"}),
    ("Disponibilidad y continuidad", ENTORNO, {"gap": "GAP-001"}),
    ("Alcance", ALCANCE, {"contradiccion": True, "origen_peligro": _citas(MANUAL)}),
    ("Disponibilidad y continuidad", ENTORNO, {"fc": "FC-01"}),
    ("Accesos", "bloquear la cuenta tras 5 intentos fallidos", {})])               # un requisito que pide una funcion
def test_con_apoyo_o_sobre_un_requisito_funcional_el_riesgo_queda(grupo, texto, extra):
    v = mod.verificar(salida([riesgo(**extra)]), T_ACC, _delimita(grupo, texto))
    assert [i["clase"] for i in v["items"]] == ["riesgo"] and "riesgo_sobre_alcance" not in v["descartados"]


def test_el_paso_del_mapa_sostiene_el_riesgo_de_un_requisito_de_entorno():
    p = _delimita("Disponibilidad y continuidad", ENTORNO)
    r = {"urs": ["URS-003"], "gap": "", "fc": "", "contradiccion": False, "origen_peligro": _citas({"tipo": "mapa", "ref": "P1"})}
    assert infra.sin_funcion(r, p) is None
    assert infra.sin_funcion({**r, "origen_peligro": _citas(MANUAL)}, p) == "entorno"


def test_si_cita_ademas_un_requisito_funcional_queda():
    p = _delimita("Alcance", ALCANCE)
    r = {"urs": ["URS-003", "URS-001"], "gap": "", "fc": "", "contradiccion": False, "origen_peligro": _citas()}
    assert infra.sin_funcion(r, p) is None and not infra.cuelga_solo_de_delimitacion(r["urs"], p)


def test_la_repesca_no_deja_marcador_sobre_el_requisito_excluido_por_el_codigo():
    v = mod.verificar(salida([riesgo()]), {**T_ACC, "id": "R01"}, _delimita("Alcance", ALCANCE))
    assert [(i["clase"], i["campos"]["marcador"]) for i in v["items"]] == [("exclusion", False)]


def test_con_otro_riesgo_valido_sobre_el_mismo_requisito_no_se_agrega_exclusion():
    bueno = riesgo(peligro="Una cuenta dada de baja sigue apareciendo como activa en el control", origen_peligro=_citas(MANUAL))
    v = mod.verificar(salida([bueno, riesgo()]), T_ACC, _delimita("Alcance", ALCANCE))
    assert [i["clase"] for i in v["items"]] == ["riesgo"] and v["descartados"] == {"riesgo_sobre_alcance": 1}
