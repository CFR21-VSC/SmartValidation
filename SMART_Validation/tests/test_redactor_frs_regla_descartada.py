"""FRS: una hora del reloj no toma como unidad la palabra que la sigue; una regla descartada por la verificacion queda dicha en la fila
«a confirmar»; un paso del mapa mal formado no rompe el control. Datos inventados; proveedor simulado."""
import json
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

import test_redactor_frs_documento as tf  # noqa: E402
import test_redactor_frs_logica as tl  # noqa: E402
import test_redactor_frs_segunda_busqueda as sb  # noqa: E402
from _frs_helper import inventario, urs_doc  # noqa: E402
from agentes import redactor_frs_autoverificar as autov, redactor_frs_documento as dfr, redactor_frs_modelo as mod  # noqa: E402
from agentes import redactor_base_autoverificar as av, redactor_perfil_frs as pf, redactor_urs_modelo as um  # noqa: E402
from test_redactor_frs_segunda_busqueda import mundo  # noqa: E402,F401

PAG_HORA = ("El cierre de cajas se hace a las 07:00: el sistema suma las 24 lecturas de cada caja, da de baja la muestra y guarda "
            "el motivo en planta.")


def paquete_hora():
    p = sb.paquete()
    for pagina in p["documentos"][0]["paginas"]:      # la 6 la cita un URS de la tanda 1: va en su mensaje
        if pagina["n"] == 6:
            pagina["texto"] = PAG_HORA
    return p


def regla_hora(texto, **cambios):
    r = sb.regla_40(origenes=[{"tipo": "pagina", "ref": "MAN:p6"}], texto=texto, rotulo="Cierre de cajas", entradas="lecturas de cada caja", resultado="suma de la caja")
    r.update(cambios)
    return r


def ver(requisitos=(), logica=(), p=None):
    return mod.verificar(sb.respuesta(requisitos, logica), tl.T01, p or paquete_hora())


# ── 1. la hora ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("texto", ["a las 07:00 suma las 24 lecturas de cada caja", "a las 07:00 el sistema suma las lecturas de cada caja",
                                   "las lecturas de cada caja se suman a las 07:00 cuando cierra la planta"])
def test_la_regla_fiel_con_una_hora_seguida_de_una_palabra_se_acepta(texto):
    v = ver([regla_hora(texto)])
    assert [i["clase"] for i in v["items"]] == ["regla"], v["descartados"]


@pytest.mark.parametrize("texto", ["a las 08:00 suma las 24 lecturas de cada caja", "a las 07:15 suma las 24 lecturas de cada caja",
                                   "a las 07:00 suma las 25 lecturas de cada caja", "a las 07:00 suma las 24 cajas de la planta",
                                   "a las 07:00 minutos suma las lecturas de cada caja"])
def test_una_cifra_o_unidad_que_la_fuente_no_trae_se_sigue_descartando(texto):
    v = ver([regla_hora(texto)])
    motivo = "valor_tecnico_sin_origen" if "07:15" in texto else "cifra_sin_origen"      # «:15» tambien se lee como puerto
    assert v["items"] == [] and v["descartados"] == {motivo: 1}


def test_los_minutos_de_una_hora_solo_toman_unidades_de_la_lista():
    assert um.figuras_de("a las 07:45 promedia") == um.figuras_de("07:45")
    assert ("45", "min") in um.figuras_de("dura 1:45 minutos") and ("45", "h") in um.figuras_de("a las 07:45 hs")
    assert um.figuras_de("son 45 cajas") == frozenset({("45", "caja")})


# ── 2. regla descartada ──────────────────────────────────────────────────────

MALA = "a las 08:00 suma las lecturas de cada caja"


def test_la_fila_de_logica_de_la_misma_respuesta_dice_el_motivo():
    v = ver([regla_hora(MALA)], ("URS-002",))
    (it,) = v["items"]
    assert it["campos"]["descartada"] == "cifra_sin_origen" and v["reglas_descartadas"] == {"URS-002": "cifra_sin_origen"}
    assert pf.campos_de_item(it) == it["campos"]
    assert "08:00" not in json.dumps(it, ensure_ascii=False)


def test_sin_regla_descartada_la_fila_no_cambia():
    v = ver(logica=("URS-002",))
    assert "descartada" not in v["items"][0]["campos"] and not v.get("reglas_descartadas")


@pytest.mark.parametrize("valor", ["texto libre de la regla", "", 3, None])
def test_el_motivo_guardado_solo_admite_codigos(valor):
    with pytest.raises(pf.ErrorPerfil):
        pf.campos_de_item({"clase": mod.CLASE_LOGICA, "campos": {"urs_origen": ["URS-002"], "descartada": valor}})


def test_anota_las_filas_con_lo_que_dicen_las_tandas_ya_hechas():
    progreso = [{"tanda": "T01", "reglas_descartadas": {"URS-002": "cifra_sin_origen"}}, {"tanda": "B01"}]
    filas = [sb.logica(), sb.logica("URS-001", ident="y")]
    ((ident, campos),) = mod.anotar_descartes(filas, progreso)
    assert ident == "x" and campos == {**filas[0]["campos"], "descartada": "cifra_sin_origen"}
    assert mod.anotar_descartes([{**filas[0], "campos": campos}], progreso) == []


@pytest.mark.parametrize("primera", [True, False])
def test_en_el_trabajo_la_fila_dice_el_motivo_venga_antes_o_despues(mundo, primera):
    mala = sb.regla_40(texto="la muestra queda retenida si la planta no confirma el aviso en 9 horas",
                       origenes=[{"tipo": "pagina", "ref": "MAN:p6" if primera else "MAN:p40"}])
    guion = sb.guion_base()
    if primera:          # descartada en la tanda 1; la fila la crea la segunda busqueda
        t01 = json.loads(guion[0])
        t01["requisitos"].append(mala)
        t01["logica_no_documentada"] = []
        guion[0] = json.dumps(t01, ensure_ascii=False)
        p = sb.paquete()
        for r in p["urs"]["requisitos"]:
            if r["id"] == "URS-002":
                r["texto"], r["criticidad"] = "calcular la retención de la muestra dada de baja si la planta no confirma el aviso", "CRITICO"
        m = mundo(guion + [json.dumps(sb.respuesta(logica_=("URS-002",)))], p=p)
    else:                # la fila existe desde la tanda 1; la regla se descarta en la segunda busqueda
        m = mundo(guion + [json.dumps(sb.respuesta([mala], ("URS-002",)))])
    assert m.correr() == "listo", sb.trabajo_de(m)["progreso"]
    (f,) = [f for f in sb.vivas(m, mod.CLASE_LOGICA) if f["campos"]["urs_origen"] == ["URS-002"]]
    assert f["campos"]["descartada"] == "cifra_sin_origen"
    progreso = sb.trabajo_de(m)["progreso"]
    assert [x["reglas_descartadas"] for x in progreso if x.get("reglas_descartadas")] == [{"URS-002": "cifra_sin_origen"}]
    assert "9 horas" not in json.dumps(progreso, ensure_ascii=False)


def test_la_fila_agregada_por_una_correccion_tambien_lo_dice():
    p = mod.paquete_de_correccion(sb.paquete(), {"plan": [], "progreso": [{"tanda": "T01", "resultado": "redactado",
                                                                            "reglas_descartadas": {"URS-002": "largo"}}]})
    assert autov._fila_de_logica([], "URS-002", p)["campos"]["descartada"] == "largo"


def _doc(descartada):
    campos = {"urs_origen": ["URS-002"], "paginas": ["MAN:p3"], **({"descartada": descartada} if descartada else {})}
    fila = {"id": "l1", "tanda": "T01", "orden": 0, "clase": mod.CLASE_LOGICA, "grupo": "G", "texto": "t", "origenes": [],
            "campos": campos, "estado": "aceptado", "confirmado": {}}
    return tf.armar(items=tf.items_escenario() + [fila], paquete=tl.PAQUETE)["documento"]


def test_el_documento_no_dice_que_no_se_encontro_lo_que_se_descarto():
    doc = _doc("cifra_sin_origen")
    t = tl.seccion(doc, dfr.TITULO_LOGICA)
    (f,) = t["filas"]
    assert "propuso una regla que la verificación descartó (cifra_sin_origen)" in f[4] and "en la prueba OQ" in f[4]
    assert "descartada por la verificación" in t["intro"]
    normal = tl.seccion(_doc(None), dfr.TITULO_LOGICA)
    assert normal["filas"][0][4] == dfr.ACCION_LOGICA and "descartada" not in normal["intro"]


def test_el_motivo_en_el_documento_no_suma_hallazgos():
    def hallazgos(descartada):
        campos = {"urs_origen": ["URS-002"], "paginas": ["MAN:p3"], **({"descartada": descartada} if descartada else {})}
        fila = {"id": "l1", "tanda": "T01", "orden": 0, "clase": mod.CLASE_LOGICA, "grupo": "G", "texto": "t", "origenes": [],
                "campos": campos, "estado": "aceptado", "confirmado": {}}
        items = tf.items_escenario() + [fila]
        r = dfr.armar(items, tl.PAQUETE, inventario=inventario(), meta=tf.META)
        return av.verificar(pf.PERFIL, r["documento"], paquete=tl.PAQUETE, inventario=inventario(), items=items, ids=r["ids"],
                                  documentos={"URS": urs_doc()})[0]
    assert hallazgos("valor_tecnico_sin_origen") == hallazgos(None)


# ── 3. mapa mal formado ──────────────────────────────────────────────────────

@pytest.mark.parametrize("decision", ["texto suelto", ["a"], 7, {"pregunta": "¿Llega a las 9?", "salidas": 5},
                                      {"pregunta": "¿Llega a las 9?", "salidas": "si"}])
def test_una_decision_o_unas_salidas_mal_formadas_se_tratan_como_ausentes(decision):
    p = {"mapa": {"pasos": [{"id": "P1", "proceso": "Recibir 3 cajas", "quien": "Analista", "donde": "Sala", "dato": "caja",
                             "decision": decision}]}}
    texto = um._texto_del_origen({"tipo": "mapa", "ref": "P1"}, p)
    assert texto.startswith("Recibir 3 cajas") and ("9" in texto) == isinstance(decision, dict)
