"""Redactor de HLRA, T9: armado del documento por codigo. Funcion pura; datos inventados."""
import copy
import importlib
import importlib.util
import inspect
import json
import os
import sys
import tempfile

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from agentes import redactor_hlra_documento as do, redactor_urs_fuentes as fu  # noqa: E402
from test_redactor_hlra_modelo import paquete  # noqa: E402

SECCIONES = ["PROPÓSITO", "ALCANCE", "RESPONSABILIDADES", "DEFINICIONES", "DESCRIPCIÓN DEL SISTEMA", "CATEGORIZACIÓN GAMP", "GAMP",
             "Implicaciones para la Validación", "ANÁLISIS DE CRITICIDAD OPERATIVA", "Resultado IRO", "PROCESOS GxP IMPACTADOS",
             "FUNCIONES CRÍTICAS GxP", "GAP", "ESTRATEGIA DE VALIDACIÓN", "Documentos de la Validación", "CONCLUSIÓN", "REFERENCIAS"]
TIPOS = ["texto", "lista-incluido-excluido", "tabla", "tabla", "tabla-info", "arbol-decision-gamp", "caja-resultado", "tabla-docs-aplicables",
         "formula-rai", "box-resultado-rai", "tabla", "tabla", "tarjeta-gap", "texto", "tabla", "caja-conclusion", "tabla"]
SIGLAS = ["HLRA", "VP", "URS", "FRS", "DS", "RA", "IRA", "RRM", "MTR", "PIQ", "IIQ", "RIQ", "POQ", "IOQ", "ROQ", "PPQ", "IPQ", "RPQ", "NCR", "VSR"]


def item(i, clase, texto, campos=None, confirmado=None, estado="aceptado"):
    return {"id": f"i{i}", "tanda": "T01", "orden": i, "clase": clase, "grupo": clase, "texto": texto, "origenes": [], "campos": campos or {},
            "estado": estado, "confirmado": confirmado or {}}


def funcion(i, nombre, crit="CRITICO", impacto="Evita el uso no autorizado del sistema GxP"):
    return item(i, "funcion", nombre, {"impacto": impacto, "criticidad_propuesta": crit, "verif_oq": "Sí"}, {"criticidad": crit})


def brecha(i, tema="auditoria", sev="mayor"):
    return item(i, "brecha", "El manual y el procedimiento no coinciden en la frecuencia del respaldo.",
                {"titulo": "Respaldo con frecuencia distinta", "control": "Definir una sola frecuencia de respaldo documentada.",
                 "impacto": "Posible pérdida de datos entre respaldos.", "severidad": sev, "tema": tema, "contradiccion": True})


def items_base(n_brechas=1):
    its = [item(1, "alcance_incluido", "Registro de muestras y control de acceso"), item(2, "alcance_excluido", "Infraestructura del proveedor"),
           item(3, "proceso", "Recepción de muestras", {"funcion_sistema": "Registra cada muestra recibida con código", "criticidad_propuesta": "alta"}),
           funcion(4, "Control de acceso"), funcion(5, "Registro de muestras", "ALTO", "Garantiza la trazabilidad de cada muestra")]
    its += [brecha(6 + k) for k in range(n_brechas)]
    return its


def conf(S=4, P=2, D=2, ppq="No aplica", ds="Opcional", **extra):
    c = {"S": S, "P": P, "D": D, "ctx_proceso": "Alta", "ctx_dato": "Alta", "ctx_impacto": "Media", "ctx_proveedor": "Media",
         "ctx_servicio": "Baja", "juicio_ppq": ppq, "juicio_ds": ds}
    c.update(extra)
    return c


PROPUESTA = {"contexto": {f: {"nivel": "Media", "descripcion": f"Descripción del factor {f}."} for f in
                          ("Proceso", "Dato GxP", "Impacto", "Proveedor", "Servicio")},
             "S": {"valor": 4, "justificacion": "Un fallo afecta registros GxP críticos del laboratorio."},
             "P": {"valor": 2, "justificacion": "Software comercial configurado."}, "D": {"valor": 2, "justificacion": "Parte de las salidas se revisa."}}


def armar(items=None, gamp="4", confirmaciones=None, propuesta=PROPUESTA, **pq):
    p = paquete()
    p["gamp"] = gamp
    p["arbol"]["conclusion"] = f"GAMP {gamp}"
    c = confirmaciones if confirmaciones is not None else conf(**pq)
    if gamp == "5":
        c = {k: v for k, v in c.items() if not k.startswith("juicio")}
    elif gamp == "3":
        c = {k: v for k, v in c.items() if k != "juicio_ds"}
    return do.armar(items if items is not None else items_base(), p, inventario={}, base=None,
                    meta={"fecha": "Diciembre 2026", "autor": "usuario1", "anio": 2026}, confirmaciones=c, propuesta=propuesta)


def _titulo_base(t):
    return "GAMP" if t.startswith("GAMP ") else t


def test_diecisiete_secciones_en_orden_y_tipos():
    doc = armar()["documento"]
    secs = doc["secciones"]
    assert [s["tipo"] for s in secs] == TIPOS
    assert [("GAP" if s["tipo"] == "tarjeta-gap" else _titulo_base(s["titulo"])) for s in secs] == SECCIONES
    sin = armar(items_base(0))["documento"]["secciones"]
    assert len(sin) == 16 and "tarjeta-gap" not in [s["tipo"] for s in sin]
    assert doc["type"] == "HLRA" and doc["document"]["escalaRiesgo"] == "v2" and doc["document"]["status"] == "Borrador"
    assert doc["controlCambios"][0]["autor"] == "usuario1" and doc["document"]["code"] == "HLRA-P1" and doc["package"]["code"] == "P1"


@pytest.mark.parametrize("sps,calculo,nivel", [((5, 1, 1), "5 × 1 × 1 = 5", "MEDIO"), ((4, 3, 3), "4 × 3 × 3 = 36", "ALTO"),
                                                ((2, 2, 2), "2 × 2 × 2 = 8", "BAJO")])
def test_indice_y_nivel_salen_de_riesgo_py(sps, calculo, nivel):
    doc = armar(confirmaciones=conf(*sps), propuesta={})["documento"]
    caja = next(s for s in doc["secciones"] if s["tipo"] == "box-resultado-rai")
    assert caja["calculo"] == calculo and caja["nivel"] == nivel
    motor = do._motor()
    r = motor.leer_hlra(doc)
    assert r["indice"] == int(calculo.split("= ")[1]) and r["nivel"] == nivel and r["fueraDeRango"] == [] and r["declarado"] == nivel
    assert r["escala"] == "v2"


def test_indice_fuera_de_rango_falla():
    for sps in ((6, 1, 1), (0, 1, 1), (3, 4, 1), (3, 1, 0)):
        with pytest.raises(do.ErrorDocumento) as e:
            armar(confirmaciones=conf(*sps))
        assert e.value.razon == "indice_invalido"


@pytest.mark.parametrize("gamp", ["3", "4", "5"])
@pytest.mark.parametrize("ppq", ["No aplica", "Opcional"])
@pytest.mark.parametrize("ds", ["No aplica", "Opcional"])
def test_triada_inseparable_en_toda_combinacion(gamp, ppq, ds):
    est = {s: e for s, e, _ in do.estados_de_documentos(gamp, {"ppq": ppq, "ds": ds})}
    assert est["PIQ"] == est["IIQ"] == est["RIQ"] == est["POQ"] == est["IOQ"] == est["ROQ"] == "Obligatorio"
    assert est["PPQ"] == est["IPQ"] == est["RPQ"]
    for s in ("HLRA", "VP", "URS", "RA", "IRA", "RRM", "MTR", "NCR", "VSR"):
        assert est[s] == "Obligatorio"
    if gamp == "5":
        assert est["PPQ"] == est["DS"] == est["FRS"] == "Obligatorio"
    if gamp == "4":
        assert est["FRS"] == "Obligatorio" and est["PPQ"] == ppq and est["DS"] == ds
    if gamp == "3":
        assert est["FRS"] == est["DS"] == "No aplica" and est["PPQ"] == ppq


def test_el_juicio_faltante_o_invalido_falla():
    for j in ({}, {"ppq": "Obligatorio", "ds": "Opcional"}):
        with pytest.raises(do.ErrorDocumento) as e:
            do.estados_de_documentos("4", j)
        assert e.value.razon == "confirmacion_faltante"
    with pytest.raises(do.ErrorDocumento) as e:
        do.estados_de_documentos("1", {})
    assert e.value.razon == "categoria_sin_matriz"


def test_las_veinte_filas_y_el_orden():
    doc = armar(ppq="No aplica", ds="No aplica")["documento"]
    s8 = next(s for s in doc["secciones"] if s["tipo"] == "tabla-docs-aplicables")
    assert [f["documento"].split(" ")[0] for f in s8["filas"]] == SIGLAS and len(s8["filas"]) == 20
    assert all(f["estado"] in ("Obligatorio", "No aplica", "Opcional") and f["aplicacion"] for f in s8["filas"])
    s15 = next(s for s in doc["secciones"] if s["titulo"] == "Documentos de la Validación")
    quedan = [x for x in SIGLAS if x not in ("DS", "PPQ", "IPQ", "RPQ")]
    assert [f[1].split("-")[0] for f in s15["filas"]] == quedan and [f[0] for f in s15["filas"]] == [str(n) for n in range(1, len(quedan) + 1)]
    assert all(f[3] == "" for f in s15["filas"]) and sum(s15["widths"]) == 455


def test_no_aplica_es_coherente_con_el_cascade():
    motor = do._motor()
    cascade = importlib.import_module(motor.__name__.rsplit(".", 1)[0] + ".cascade_checker")
    vp = {"document": {"code": "VP-P1"}, "secciones": []}
    d3 = armar(gamp="3", ppq="No aplica")["documento"]
    avisos3 = [i for i in cascade.check_cascade({"hlra": d3, "vp": vp, "frs": {"secciones": []}}) if "No Aplica" in i.issue]
    assert avisos3
    d4 = armar(gamp="4")["documento"]
    assert not [i for i in cascade.check_cascade({"hlra": d4, "vp": vp, "frs": {"secciones": []}}) if "No Aplica" in i.issue]


def test_ids_fc_y_gap_en_orden_y_guardados():
    r = armar(items_base(2))
    assert r["ids"] == {"i4": "FC-01", "i5": "FC-02", "i6": "GAP-001", "i7": "GAP-002"}
    tabla = next(s for s in r["documento"]["secciones"] if s["titulo"] == "FUNCIONES CRÍTICAS GxP")
    assert tabla["columnas"][0] == "ID" and [f[0] for f in tabla["filas"]] == ["FC-01", "FC-02"] and sum(tabla["widths"]) == 455
    assert [f[3] for f in tabla["filas"]] == ["Crítica", "Alta"] and [f[4] for f in tabla["filas"]] == ["Sí", "No"]
    assert [s["id"] for s in r["documento"]["secciones"] if s["tipo"] == "tarjeta-gap"] == ["GAP-001", "GAP-002"]


def test_el_id_no_depende_del_texto_ni_del_orden_de_decision():
    a = armar()["ids"]
    its = items_base()
    its[3]["texto"] = "Control de acceso y sesiones"
    assert armar(its)["ids"] == a


def test_la_criticidad_confirmada_manda_sobre_la_propuesta_y_sobre_verif_oq():
    its = items_base()
    its[3]["confirmado"] = {"criticidad": "MEDIO"}       # propuesta CRITICO, la persona la baja
    fila = next(s for s in armar(its)["documento"]["secciones"] if s["titulo"] == "FUNCIONES CRÍTICAS GxP")["filas"][0]
    assert fila[3] == "Media" and fila[4] == "No"
    its[3]["confirmado"] = {}
    with pytest.raises(do.ErrorDocumento) as e:
        armar(its)
    assert e.value.razon == "confirmacion_faltante"


def test_el_gap_lleva_norma_del_codigo():
    def norma(tema):
        its = items_base(0) + [brecha(9, tema=tema)]
        return next(s for s in armar(its)["documento"]["secciones"] if s["tipo"] == "tarjeta-gap")["norma"]
    assert norma("auditoria").startswith("ANMAT Pto.")
    assert norma("ninguno") == do.udoc.normativa().cita_anmat()
    with pytest.raises(do.ErrorDocumento) as e:
        norma("tema_inventado")
    assert e.value.razon == "tema_desconocido"
    g = next(s for s in armar()["documento"]["secciones"] if s["tipo"] == "tarjeta-gap")
    assert g["severidadLabel"] == "NC Mayor" and g["severidad"] == "mayor" and g["control"] and g["impacto"]


def test_los_temas_del_hlra_apuntan_a_puntos_que_existen_en_normas_confirmadas():
    modelo = importlib.import_module("agentes.redactor_hlra_modelo")
    for tema in modelo.TEMAS:
        assert do.cita_norma(tema)


def test_gamp_de_contexto_lo_fija_el_codigo():
    def nivel(gamp):
        f = next(s for s in armar(gamp=gamp)["documento"]["secciones"] if s["tipo"] == "formula-rai")
        return next(e for e in f["entradas"] if e["factor"] == "GAMP")["nivel"], f
    assert nivel("3")[0] == "Media" and nivel("4")[0] == "Media" and nivel("5")[0] == "Alta"
    f = nivel("4")[1]
    assert [e["factor"] for e in f["entradas"]] == ["Proceso", "Dato GxP", "Impacto", "GAMP", "Proveedor", "Servicio"]
    assert [e["informaA"] for e in f["entradas"]] == ["S", "S", "S", "P", "P", "D"]
    assert [e["nivel"] for e in f["entradas"] if e["factor"] == "Proceso"] == ["Alta"]       # lo que confirmo la persona, no el modelo


def test_la_justificacion_del_modelo_solo_vale_si_la_persona_confirmo_ese_valor():
    f = next(s for s in armar(confirmaciones=conf(4, 2, 3))["documento"]["secciones"] if s["tipo"] == "formula-rai")
    por = {x["var"]: x for x in f["factores"]}
    assert por["S"]["descripcion"] == PROPUESTA["S"]["justificacion"] and por["P"]["descripcion"] == PROPUESTA["P"]["justificacion"]
    assert por["D"]["valor"] == 3 and por["D"]["descripcion"] == do.matriz()["escala"]["D"]["3"]
    assert all(x["descripcion"] for x in f["factores"]) and [x["valor"] for x in f["factores"]] == [4, 2, 3]
    e = next(e for e in f["entradas"] if e["factor"] == "Proceso")
    assert e["descripcion"] == "—"          # el modelo propuso «Media» y la persona confirmo «Alta»
    e2 = next(e for e in f["entradas"] if e["factor"] == "Impacto")
    assert e2["descripcion"] == "Descripción del factor Impacto."


def test_sin_funciones_aceptadas_falla():
    with pytest.raises(do.ErrorDocumento) as e:
        armar([x for x in items_base() if x["clase"] != "funcion"])
    assert e.value.razon == "sin_funciones"


def test_confirmaciones_faltantes_fallan_cerrado():
    for quitar in ("S", "ctx_proceso", "juicio_ppq", "juicio_ds"):
        c = conf()
        c.pop(quitar)
        with pytest.raises(do.ErrorDocumento) as e:
            armar(confirmaciones=c)
        assert e.value.razon == "confirmacion_faltante"


def test_armar_no_muta_las_entradas():
    its, p = items_base(), copy.deepcopy(paquete())
    antes = json.dumps(its, sort_keys=True)
    armar(its)
    assert json.dumps(its, sort_keys=True) == antes and paquete() == p


def test_el_documento_no_declara_asistencia_de_ia_ni_revision_humana():
    fuente = inspect.getsource(do).lower()
    texto = json.dumps(armar()["documento"], ensure_ascii=False).lower() + fuente + json.dumps(do.matriz(), ensure_ascii=False).lower()
    for frase in ("asistencia de ia", "inteligencia artificial", "revisado y confirmado por una persona", "generado por ia", "revisado por una persona"):
        assert frase not in texto


def test_sin_nombres_inventados():
    doc = armar()["documento"]
    assert all(m["nombre"] == "" for m in doc["matrizAprobaciones"]) and doc["document"]["processOwner"] == ""
    p = paquete()
    p["sistema"]["dueno_proceso"] = "Persona Ejemplo"
    d2 = do.armar(items_base(), {**p, "gamp": "4"}, inventario={}, base=None, meta={}, confirmaciones=conf())["documento"]
    assert d2["document"]["processOwner"] == "Persona Ejemplo" and all(m["nombre"] == "" for m in d2["matrizAprobaciones"])


def test_version_y_proveedor_vacios_no_se_inventan():
    doc = armar()["documento"]
    info = next(s for s in doc["secciones"] if s["tipo"] == "tabla-info")
    filas = {f["campo"]: f["valor"] for f in info["filas"]}
    assert filas["Vendor / Proveedor"] == "—" and filas["Tipo de Sistema"] == "Software comercial" and filas["Versión Validada"] == "2.0"
    assert doc["package"]["vendor"] == ""


def test_pasa_coherence_pack_y_cascade_sin_bloqueos():
    motor = do._motor()
    cp = importlib.import_module(motor.__name__.rsplit(".", 1)[0] + ".coherence_pack")
    pack = cp.build_coherence_pack({"HLRA": armar()["documento"]}, "P1", "URS")
    assert not pack["blockingIssues"] and not pack["sequenceGaps"]


def test_el_lector_del_motor_lee_los_gaps():
    doc = armar(items_base(2))["documento"]
    secs = [s for s in doc["secciones"] if s["tipo"] == "tarjeta-gap"]
    assert len(secs) == 2 and all(s["id"].startswith("GAP-") and s["norma"] and s["descripcion"] and s["control"] for s in secs)


def test_escribe_el_json_para_la_prueba_de_javascript():
    destino = os.environ.get("SV_HLRA_JSON")
    ruta = destino or os.path.join(tempfile.gettempdir(), "sv_hlra_generado.json")
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump({"gamp3": armar(gamp="3", ppq="Opcional")["documento"], "gamp4": armar()["documento"], "gamp5": armar(gamp="5")["documento"],
                   "sin_brechas": armar(items_base(0))["documento"]}, f, ensure_ascii=False)
    print("RUTA_JSON=" + ruta)
