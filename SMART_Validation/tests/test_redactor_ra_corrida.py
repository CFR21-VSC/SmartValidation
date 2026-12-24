"""Redactor del RA: reglas de verificacion que descartaban riesgos validos (juicio de aptitud, cifras, terminos) y lo que igual tiene que
seguir descartandose. Ejemplos inventados (deposito de insumos y pesadas); sin proveedor."""
import pytest

from agentes import redactor_base_autoverificar as av, redactor_ra_autoverificar as rav, redactor_ra_modelo as mod, redactor_ra_tandas as ta
from test_redactor_ra_modelo import P, T_ACC, _p, riesgo, salida, ver


def _desc(**kw):
    return ver([riesgo(**kw)])["descartados"]


# ── 1. juicio de aptitud: solo sobre el sistema validado ──────────────────────────────────────────

@pytest.mark.parametrize("texto", [
    "Una balanza queda no apta y se usa igual en la pesada de insumos del depósito",
    "Un pallet marcado no apto se despacha porque la cuenta del operario no se bloquea",
    "Un operario no apto retira insumos con la cuenta abierta de otra persona en el depósito",
    "El certificado del proveedor no es verificable y el insumo ingresa sin control al depósito",
    "La prueba de aptitud del sistema de pesada no queda registrada y el resultado se informa igual",
    "El sistema marca como apto un insumo vencido y permite usarlo en la fabricación",
    "El dato que llega al sistema queda validado sin revisión y se usa con un error de tipeo",
])
def test_aptitud_de_un_objeto_es_parte_del_peligro(texto):
    assert _desc(peligro=texto) == {}


@pytest.mark.parametrize("texto", [
    "El sistema es apto para el uso previsto en el depósito de insumos",
    "El software resulta apto y la cuenta queda protegida contra el acceso indebido",
    "El sistema está validado y por eso el acceso indebido no genera efecto",
    "El sistema cumple con la norma aplicable al bloqueo de cuentas del depósito",
    "El sistema no cumple los requisitos regulatorios sobre el bloqueo de cuentas",
    "LIMS Prueba es apto para operar con las cuentas del depósito sin bloqueo",
    "Cumple con la normativa vigente, por lo que el acceso indebido no se espera",
    "Se recomienda revisar las cuentas porque el acceso indebido afecta los registros",
    "No es viable controlar las cuentas del depósito y el acceso indebido persiste",
])
def test_juicio_sobre_el_sistema_sigue_descartando(texto):
    assert _desc(fundamento=texto) == {"juicio_de_aptitud": 1}


# ── 2. ordinales, cuantificadores, escala y numeros del propio documento no son cifras ───────────

@pytest.mark.parametrize("texto", [
    "Sin un segundo operario que controle el retiro, el acceso indebido pasa sin aviso",
    "Sin doble control del retiro, el acceso indebido con la cuenta pasa sin aviso",
    "La doble verificación del retiro no queda registrada y el acceso indebido pasa",
    "Los dos registros de la cuenta se pisan y el acceso indebido queda sin rastro",
    "El acceso indebido es grave (S4) y difícil de ver (D2) en los registros",
    "Severidad 4 y probabilidad 2 por el acceso indebido a los registros del depósito",
    "El acceso indebido queda con RR 8 si no se revisan los registros de la cuenta",
    "El acceso indebido contradice el ítem 7 y la sección 4.2 sobre los registros",
])
def test_expresiones_de_lenguaje_no_son_cifras(texto):
    assert _desc(fundamento=texto) == {}


@pytest.mark.parametrize("texto", [
    "La cuenta queda abierta más de 30 segundos y permite el acceso indebido",
    "La cuenta queda abierta un segundo de más y permite el acceso indebido",
    "El 40 % de las cuentas queda sin bloquear y permite el acceso indebido",
    "El doble de retiros pasa sin registro y permite el acceso indebido a insumos",
    "Los dos días sin revisión de cuentas permiten el acceso indebido a insumos",
    "La cuenta no se bloquea tras 9 intentos fallidos y permite el acceso indebido",
])
def test_cifras_inventadas_siguen_descartando(texto):
    assert _desc(fundamento=texto) == {"cifra_sin_origen": 1}


# ── 3. peligro, fundamento y mitigacion aceptan lo que el mensaje mostro; el control, no ─────────

def _p_con_brecha():
    p = _p()
    p["hlra"]["gaps"] = [{"id": "GAP-001", "titulo": "Las claves de una cuenta bloqueada vencen a los 90 días y nadie lo revisa", "severidad": "ALTO", "norma": "", "seccion": 3}]
    p["ficha"] = {"roles_usuarios": [{"rol": "Operario de depósito", "cantidad": 12}]}
    return p


@pytest.mark.parametrize("campo", ["peligro", "fundamento", "mitigacion"])
def test_cifra_del_mensaje_vale_fuera_del_control(campo):
    p = _p_con_brecha()
    t = {"peligro": "Una clave vencida hace más de 90 días sigue activa y permite el acceso indebido",
         "fundamento": "Las claves de los operarios deben vencer a los 90 días según la brecha",
         "mitigacion": "Revisar cada 90 días las claves de acceso y dar de baja las vencidas"}[campo]
    assert ver([riesgo(**{campo: t})], p=p)["descartados"] == {}


def test_cifra_del_control_solo_de_las_fuentes_citadas():
    p = _p_con_brecha()
    r = riesgo(control="Las claves vencen a los 90 días", origenes=[{"tipo": "frs", "ref": "FRS-003"}])
    assert ver([r], p=p)["descartados"] == {"cifra_sin_origen": 1}


def test_los_numeros_de_etiquetas_ids_y_paginas_no_respaldan_cifras():
    # URS-003, pagina="2", seccion="3.1": ninguno es un dato del mensaje
    assert _desc(fundamento="La cuenta se revisa cada 3 días y el acceso indebido pasa") == {"cifra_sin_origen": 1}
    assert _desc(fundamento="Quedan 2 cuentas sin revisar y el acceso indebido pasa") == {"cifra_sin_origen": 1}
    assert _desc(fundamento="Quedan 4 cuentas sin revisar y el acceso indebido pasa") == {"cifra_sin_origen": 1}


def test_cantidad_de_usuarios_de_un_rol_respalda_el_conteo():
    p = _p_con_brecha()
    t = tanda_con_roles(p)
    r = riesgo(urs=[t["items"][0]], fundamento="Hay 12 operarios que comparten la pantalla y el acceso indebido es probable")
    assert mod.verificar(salida([r]), t, p)["descartados"] == {}


def tanda_con_roles(p):
    return next(t for t in ta.particionar(p) if ta.contexto_de_tanda(t, p)["roles"])


def test_edicion_de_la_persona_usa_las_mismas_reglas():
    p = _p_con_brecha()
    item = ver([riesgo()], p=p)["items"][0]
    assert mod.verificar_texto_editado("Una clave con más de 90 días sigue activa y permite el acceso indebido", item, T_ACC, p) is None
    assert mod.verificar_campos_editados({"mitigacion": "Revisar las claves con doble control"}, item, T_ACC, p) is None
    assert mod.verificar_texto_editado("Una clave con más de 45 días sigue activa y permite el acceso indebido", item, T_ACC, p) == "cifra_sin_origen"


# ── 4. terminos en la autoverificacion ───────────────────────────────────────────────────────────

def _terminos(texto="Una cuenta queda sin bloquear y permite el acceso indebido", p=None, **campos):
    p = p or _p()
    it = {"id": "f1", "tanda": T_ACC["id"], "orden": 0, "estado": "aceptado", "clase": "riesgo", "grupo": T_ACC["grupo"], "texto": texto,
          "origenes": campos.pop("origenes", []),
          "campos": {"urs": ["URS-003"], "control": "", "mitigacion": "", "fundamento": "Fundamento del caso de prueba", "gap": "", "fc": "", **campos}}
    return rav.terminos({"items": [it], "paquete": p, "ids": {"f1": "RA-001"}})


HALLADO = [("termino_sin_fuente", "RA-001")]


@pytest.mark.parametrize("texto", [
    "La cuenta queda abierta (balanza compartida o ingreso manual) y permite el acceso indebido",
    "La cuenta queda abierta (severidad alta) y permite el acceso indebido a los registros",
    "La cuenta queda abierta (S4) y permite el acceso indebido a los registros",
    "El Punto de Venta Interno (PVI) deja la cuenta abierta y permite el acceso indebido",
])
def test_parentesis_explicativos_y_siglas_definidas_no_son_terminos(texto):
    assert _terminos(texto) == []


def test_siglas_de_la_ficha_urs_o_frs_valen_fuera_del_control():
    p = _p()
    p["ficha"] = {"interfaces": [{"ref": "interfaces.0", "nombre": "Conexión con SAP", "sentido": "salida", "datos": "stock", "situacion": "activa"}]}
    assert _terminos("La cuenta abierta altera el dato que va a SAP y nadie lo advierte", p=p) == []
    assert _terminos("La cuenta abierta altera el dato que va a MES y nadie lo advierte", p=p) == HALLADO


@pytest.mark.parametrize("texto", [
    "La cuenta abierta altera el dato que va al XYZ y nadie lo advierte",
    "La cuenta abierta (XYZ) permite el acceso indebido a los registros",
    "La cuenta abierta deja el estado «Liberado sin firma» y permite el acceso indebido",
    "La cuenta queda abierta 45 minutos y permite el acceso indebido a los registros",
    "La cuenta queda abierta (45 días) y permite el acceso indebido a los registros",
])
def test_terminos_inventados_siguen_siendo_hallazgo(texto):
    assert _terminos(texto) == HALLADO


def test_el_control_no_se_afloja():
    kw = {"origenes": [{"tipo": "frs", "ref": "FRS-003"}]}
    assert _terminos(control="Bloquea la cuenta tras los intentos fallidos (lector de huella biométrico)", **kw) == HALLADO


def test_un_item_que_no_se_puede_evaluar_no_pasa_en_silencio(monkeypatch):
    monkeypatch.setattr(rav, "_base_de_item", lambda *a: (_ for _ in ()).throw(KeyError("x")))
    assert _terminos() == [("autoverificacion_fallo", "RA-001")]


# ── 7. toda brecha y punto abierto termina en un riesgo ──────────────────────────────────────────

def _p_puntos():
    p = _p()
    p["urs"]["puntos_abiertos"] = [{"texto": "El manual fija un plazo de bloqueo de cuenta y el procedimiento fija otro distinto", "fuente": "MAN | SOP"}]
    return p


def test_el_mensaje_muestra_los_puntos_abiertos_y_se_pueden_vincular():
    p = _p_puntos()
    assert '<gap id="PA-001">El manual fija un plazo' in mod.mensaje_usuario(T_ACC, p)
    assert ver([riesgo(gap="PA-001")], p=p)["descartados"] == {}
    assert ver([riesgo(gap="PA-002")], p=p)["descartados"] == {"gap_inexistente": 1}
    assert ver([riesgo(peligro="Falla descripta en PA-001 que permite el acceso indebido a la cuenta")], p=p)["descartados"] == {"contiene_id": 1}


def test_el_riesgo_fusionado_no_pierde_la_brecha():
    a = riesgo()
    b = riesgo(gap="GAP-001")
    v = ver([a, b])
    assert [i["campos"]["gap"] for i in v["items"]] == ["GAP-001"]
