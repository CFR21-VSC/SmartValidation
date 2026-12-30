"""Redactor del RA: «un/una» + unidad de tiempo es cantidad solo con un gatillo de plazo (solo en la prosa del RA), y la repesca por cifra
nombra la cifra y el campo. Frases inventadas; sin proveedor real."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_redactor_ra_modelo import P, T_REG, _p, riesgo, salida, ver  # noqa: E402
from agentes import redactor_base_modelo as bm, redactor_frs_modelo as fm, redactor_ra_modelo as mod, redactor_ra_tandas as ta  # noqa: E402
from agentes import redactor_urs_modelo as um  # noqa: E402

ARTICULO_DE_TIEMPO = [
    "La lista muestra una última lectura o una hora de llegada equivocadas",
    "El registro toma una hora de otra zona y el orden de los eventos queda mal",
    "La lectura queda asociada a un día que no corresponde",
    "El reporte se prueba usando un mes de datos con huecos",
    "La suma se muestra partida cuando la excursión cruza un mes y se subestima",
    "El sistema pierde un día de registros ante un corte de energía",
    "Se muestra una semana equivocada en el encabezado del reporte",
    "El filtro omite un año completo al cambiar de calendario",
    "Queda sin firma una hora de cierre que el auditor no puede reconstruir",
    "La alarma se guarda con un minuto que no coincide con el del sensor",
    "El vencimiento se calcula sobre una fecha y un mes mal ingresados",
    "Una hora mal sincronizada altera la secuencia de la pista de auditoría",
    "El reporte de un mes puede mezclar datos de dos cámaras",
    "La exportación de un día incluye lecturas de otra sonda",
    "El operador firma una semana que todavía tiene alarmas abiertas",
    "Una hora errónea en la etiqueta confunde la disposición",
]
OTROS_ARTICULOS = [
    "Un usuario sin permiso modifica los límites de la cámara",
    "Una muestra queda sin identificar al ingresar",
    "Un lote rechazado se despacha igual",
    "La aprobación se registra una vez cargado el certificado",
    "Una vez cerrada la alarma no puede volver a abrirse",
    "El sistema acepta un valor fuera de rango sin avisar",
    "El aviso llega un tiempo después y la excursión sigue abierta",
    "Una segunda lectura no queda registrada",
    "La pantalla no distingue una lectura vieja de una actual",
]
CANTIDAD = [
    "La excursión sigue abierta durante un mes sin que nadie la atienda",
    "La sonda envía una lectura cada una hora y la excursión pasa sin verse",
    "La sesión queda abierta un día entero",
    "La alarma se repite cada un minuto y satura al operador",
    "El aviso llega un minuto después de la excursión",
    "La cámara queda hasta una hora fuera de rango sin aviso",
    "Los registros se conservan solo por un año",
    "La revisión se hace una vez por semana y el desvío pasa inadvertido",
    "La cuenta se bloquea tras una hora de inactividad",
    "Pasa más de un día sin copia de los datos",
    "El dato se recupera en menos de una hora",
    "La excursión dura una hora y media y no se informa",
    "Se descarta un 5 % de las lecturas",
    "El informe se entrega un mes más tarde",
    "La muestra espera una semana en la mesada antes del ensayo",
    "Durante un mes nadie revisa el registro",
    "Al cabo de una semana el desvío sigue abierto",
    "Dentro de un año se pierde el dato",
    "Antes de una hora la muestra se degrada",
    "La copia se hace un día antes y queda vieja",
    "El proceso tarda un minuto de más",
    "Un día después nadie lo advierte",
    "La excursión de dos meses no se informa",
    "Pasan treinta y un días sin copia de los datos",
    "Quedan ciento un días sin copia de los datos",
]


@pytest.mark.parametrize("frase", ARTICULO_DE_TIEMPO + OTROS_ARTICULOS)
def test_el_articulo_sin_gatillo_no_es_cifra_en_la_prosa_del_ra(frase):
    assert mod._cifras_respaldadas(frase, "") is True


@pytest.mark.parametrize("frase", CANTIDAD)
def test_la_cantidad_real_o_con_gatillo_sigue_descartada(frase):
    assert mod._cifras_respaldadas(frase, "") is False


@pytest.mark.parametrize("campo", ["peligro", "fundamento", "mitigacion"])
def test_en_los_campos_de_prosa_el_articulo_no_descarta(campo):
    texto = "El sistema pierde un día de registros ante un corte y nadie lo advierte"
    assert ver([riesgo(**{campo: texto})])["descartados"] == {}


def test_el_control_del_ra_y_la_base_de_los_demas_redactores_no_cambian():
    for frase in ARTICULO_DE_TIEMPO:
        assert um.figuras_de(frase), frase                       # URS, HLRA, VP y el control del RA leen «un/una» como siempre
        assert fm._cifras_ok(frase, "") is False, frase          # y el FRS
    control = "El sistema guarda cada día en un registro propio y pierde un día al cortar"
    r = riesgo(urs=["URS-001"], control=control, origenes=[{"tipo": "frs", "ref": "FRS-001"}], respaldo_residual="control")
    assert ver([r], tanda=T_REG)["descartados"] == {"cifra_sin_origen": 1}


# ── la repesca nombra la cifra y el campo ────────────────────────────────

MALO = "Una muestra pierde su codigo durante 77 minutos y el analista trabaja sobre otra muestra"


def test_la_verificacion_anota_cifra_y_campo_sin_texto_del_riesgo():
    v = ver([riesgo(urs=["URS-001"], peligro=MALO, mitigacion="Revisar 4 veces cada dos meses el registro de muestras")], tanda=T_REG)
    assert v["descartados"] == {"cifra_sin_origen": 1}
    assert v["urs_cifras"] == {"URS-001": [{"campo": "peligro", "cifra": "77 min"}, {"campo": "mitigacion", "cifra": "2 mes"},
                                           {"campo": "mitigacion", "cifra": "4"}]}
    assert ver([riesgo(urs=["URS-001"])], tanda=T_REG)["urs_cifras"] == {}


def test_la_cifra_del_control_se_nombra_con_su_campo():
    r = riesgo(urs=["URS-001"], control="El sistema registra cada muestra en 9 copias con su código",
               origenes=[{"tipo": "frs", "ref": "FRS-001"}], respaldo_residual="control")
    assert ver([r], tanda=T_REG)["urs_cifras"] == {"URS-001": [{"campo": "control", "cifra": "9"}]}


def test_el_mensaje_de_repesca_nombra_la_cifra_y_no_la_respalda():
    p = _p()
    t = dict(T_REG, id="R01", ronda=1, sin_marcadores=True, motivos={"URS-001": ["cifra_sin_origen"]}, cubiertos=["URS-001"],
             cifras={"URS-001": [{"campo": "peligro", "cifra": "77 min"}]})
    m = mod.mensaje_usuario(t, p)
    assert "«77 min» en peligro" in m and "77 min" not in mod.respaldo_del_mensaje(t, p)
    sin_rehacer = mod.verificar(salida([]), t, P)
    assert sin_rehacer["urs_cifras"] == t["cifras"]               # sigue pendiente con su cifra


def test_la_repesca_informada_lleva_las_cifras_de_lo_ultimo_que_paso():
    p = _p()
    plan = ta.particionar(p)
    cifras = [{"campo": "peligro", "cifra": "77 min"}]
    prog = [{"tanda": "T01", "resultado": "redactado", "urs_descartados": {"URS-001": ["cifra_sin_origen"]},
             "urs_cifras": {"URS-001": cifras}}]
    r1 = ta.repesca_informada([], p, plan, prog, 1)
    assert {u: c for t in r1 for u, c in t["cifras"].items()} == {"URS-001": cifras}
    otra = prog + [{"tanda": r1[0]["id"], "resultado": "redactado", "urs_descartados": {"URS-001": ["largo"]}}]
    r2 = ta.repesca_informada([], p, plan + r1, otra, 2)
    assert all("URS-001" not in t["cifras"] for t in r2)


def test_el_resumen_dice_que_requisito_quedo_afuera_por_cifra():
    from agentes import redactor_base_rutas as br
    t = {"estado": "listo", "guardado_en": None, "tipo": "RA", "plan": [{"id": "T01", "items": ["URS-001", "URS-002"]}],
         "progreso": [{"tanda": "T01", "resultado": "redactado", "urs_cifras": {"URS-002": [{"campo": "peligro", "cifra": "2 mes"}]},
                       "urs_descartados": {"URS-001": ["largo"], "URS-002": ["cifra_sin_origen"]}}],
         "cancelar": 0, "id": "x", "modo": "nuevo", "tandas_total": 1, "tandas_hechas": 1, "gastado_usd": 0, "estimado_usd": 0,
         "techo_usd": 0, "base_rev": None, "error_codigo": None, "descartados": {}, "creado_por": "u", "creado_en": "", "actualizado_en": "",
         "terminado_en": None, "reanudado_por": None, "guardado_rev": None, "versiones": {}}
    r = br.resumen(t)
    assert r["urs_sin_rehacer_por_cifra"] == ["URS-002"]
    assert all("urs_cifras" not in x for x in r["progreso"]) and "2 mes" not in repr(r)
