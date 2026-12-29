"""FRS: la misma regla escrita dos veces (una tanda comun y una de logica, o una vez por URS) queda una sola. Misma pagina u item de origen
y texto equivalente o contenido; ante la duda no se unen. Datos inventados; proveedor simulado."""
import copy
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

import test_redactor_frs_logica as tl  # noqa: E402
from _frs_helper import req  # noqa: E402
from agentes import redactor_frs_documento as dfr, redactor_frs_modelo as mod, redactor_perfil_frs as pf  # noqa: E402

M = mod.MOTIVO_REGLA_UNIDA
P3, P6, P9 = ({"tipo": "pagina", "ref": f"MAN:p{n}"} for n in (3, 6, 9))
CORTA = "se promedian las réplicas de cada muestra antes de informar"
LARGA = CORTA + " el certificado del lote"


def regla(texto=CORTA, urs=("URS-001",), origenes=(P3,), rotulo="Promedio de réplicas", tanda="T01", **extra):
    return {"tanda": tanda, "clase": "regla", "grupo": "Cálculos y reglas", "texto": texto, "origenes": [dict(o) for o in origenes],
            "campos": {"urs_origen": list(urs), "protocolo": "", "rotulo": rotulo, "notificacion": "", "entradas": "réplicas de cada muestra",
                       "resultado": "promedio de la muestra"}, **extra}


def previa(*a, ident="g1", **kw):
    return {**regla(*a, **kw), "id": ident, "estado": "propuesto", "confirmado": {}}


def fusion(nueva, vieja, paquete=None):
    return mod.fusionar_reglas([nueva], [vieja], paquete)


def test_el_par_identico_de_una_tanda_comun_y_una_de_logica_se_une():
    vieja = previa()
    nueva = regla("Se promedian las replicas, de cada muestra; antes de informar.", ("URS-002",), rotulo="Media de la muestra", tanda="B01")
    nueva["texto"] = nueva["texto"].rstrip(".")
    items, cambios, n = fusion(nueva, vieja)
    assert items == [] and n == 1
    ((fid, campos, origenes, texto),) = cambios
    assert fid == "g1" and campos["urs_origen"] == ["URS-001", "URS-002"] and origenes == [P3]
    assert texto == nueva["texto"] and campos["rotulo"] == "Media de la muestra"      # la mas larga, entera
    assert vieja["campos"]["urs_origen"] == ["URS-001"]                              # no muta la entrada


@pytest.mark.parametrize("vieja,nueva", [(CORTA, LARGA), (LARGA, CORTA)])
def test_el_texto_contenido_se_une_y_queda_el_largo(vieja, nueva):
    items, cambios, n = fusion(regla(nueva, ("URS-002",), tanda="B01"), previa(vieja))
    assert items == [] and n == 1
    ((_fid, campos, _o, texto),) = cambios
    assert texto == LARGA and campos["urs_origen"] == ["URS-001", "URS-002"]


def test_el_item_del_manual_y_su_pagina_son_el_mismo_origen():
    paquete = tl.PAQUETE
    documento = paquete["documentos"][0]
    item = next(i for i in documento["items"] if i.get("pagina") == 3)
    vieja = previa(origenes=[{"tipo": "manual", "ref": item["ref"]}])
    items, cambios, n = fusion(regla(origenes=[P3], tanda="B01"), vieja, paquete)
    assert items == [] and n == 1
    assert cambios[0][2] == [{"tipo": "manual", "ref": item["ref"]}, P3]
    otra = regla(origenes=[P6], tanda="B01")
    assert fusion(otra, vieja, paquete) == ([otra], [], 0)


def test_si_nada_cambia_no_se_escribe_y_cuenta():
    assert fusion(regla(tanda="B01"), previa()) == ([], [], 1)


@pytest.mark.parametrize("a,b", [
    (CORTA, "se calcula el desvío estándar entre las réplicas de cada muestra"),
    ("se calcula el promedio de las réplicas válidas de cada muestra del lote con la planilla de control diaria",
     "se calcula el desvío de las réplicas válidas de cada muestra del lote con la planilla de control diaria"),
    ("se rechaza el lote cuando la humedad es > al límite de la especificación", "se rechaza el lote cuando la humedad es < al límite de la especificación"),
    ("se libera el lote cuando la humedad cumple la especificación vigente", "se libera el lote cuando la humedad no cumple la especificación vigente"),
    ("el promedio de las réplicas de cada muestra se redondea a 2 decimales", "el promedio de las réplicas de cada muestra se redondea a 3 decimales"),
    ("la potencia se obtiene como lectura x factor de la curva de calibración", "la potencia se obtiene como lectura / factor de la curva de calibración"),
    ("se informa el promedio", "se informa el promedio de las réplicas de cada muestra al finalizar la corrida analítica")])
def test_dos_reglas_distintas_de_la_misma_pagina_no_se_unen(a, b):
    nueva = regla(b, ("URS-002",))
    assert fusion(nueva, previa(a)) == ([nueva], [], 0)


def test_el_mismo_texto_en_paginas_distintas_no_se_une():
    nueva = regla(urs=("URS-002",), origenes=[P6])
    assert fusion(nueva, previa(origenes=[P3])) == ([nueva], [], 0)
    a, b = regla(), regla(urs=("URS-002",), origenes=[P6])
    assert mod.repetidos([a, b], [], [], []) == ([a, b], {})


def test_si_los_urs_no_entran_quedan_las_dos():
    ids = [f"URS-{k:03d}" for k in range(1, mod.URS_MAX + 1)]
    nueva = regla(LARGA, ("URS-020",))
    assert fusion(nueva, previa(urs=ids)) == ([nueva], [], 0)


def test_la_union_de_origenes_tiene_tope_y_conserva_los_de_la_mas_larga():
    vieja = previa(origenes=[P3, {"tipo": "pagina", "ref": "MAN:p4"}])
    _i, cambios, _n = fusion(regla(LARGA, origenes=[P6, P9, P3]), vieja)
    assert cambios[0][2] == [P6, P9, P3]


def test_dentro_de_una_respuesta_queda_la_larga_con_los_dos_urs():
    corto = "se toma el prefijo del sector y se le agrega un correlativo de 7 digitos"
    v = tl.ver([tl.regla(), tl.regla(texto=corto + " para cada muestra", urs_origen=["URS-002"], rotulo="Código interno")])
    (it,) = v["items"]
    assert it["texto"] == corto + " para cada muestra" and it["campos"]["urs_origen"] == ["URS-001", "URS-002"]
    assert v["descartados"] == {M: 1}


def test_en_la_pasada_global_tambien_queda_la_larga():
    a, b = regla(), regla(LARGA, ("URS-002",))
    nuevos, desc = mod.repetidos([a, b], [], [], [])
    assert len(nuevos) == 1 and desc == {M: 1} and nuevos[0]["texto"] == LARGA
    assert nuevos[0]["campos"]["urs_origen"] == ["URS-001", "URS-002"]


def test_el_contador_es_un_motivo_conocido():
    assert M == "regla_repetida_unida" and M in mod.MOTIVOS_DESCARTE and pf.PERFIL.motivo_fusion == M


def test_la_tabla_de_calculos_lleva_la_leyenda():
    r = dfr.armar(tl.filas(tl.ver([req(), tl.regla()])["items"]), tl.PAQUETE, inventario=__import__("_frs_helper").inventario(),
                  meta=__import__("test_redactor_frs_documento").META)
    t = next(s for s in r["documento"]["secciones"] if s.get("titulo") == dfr.TITULO_REGLAS)
    assert t["intro"].endswith(
        "Cada cálculo o regla se verifica contra la página citada antes de usarlo en una prueba, en especial exponentes, subíndices, "
        "símbolos y unidades, que pueden perderse al extraer el texto del manual.")
