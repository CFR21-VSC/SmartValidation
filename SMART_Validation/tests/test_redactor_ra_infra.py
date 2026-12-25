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
