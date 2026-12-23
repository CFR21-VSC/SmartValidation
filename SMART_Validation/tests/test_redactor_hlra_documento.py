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


def brecha(i, tema="auditoria", sev="mayor", propuesta=None):
    """`sev` es lo que confirma la persona; `propuesta` lo que habia propuesto el modelo (por defecto lo mismo)."""
    return item(i, "brecha", "El manual y el procedimiento no coinciden en la frecuencia del respaldo.",
                {"titulo": "Respaldo con frecuencia distinta", "control": "Definir una sola frecuencia de respaldo documentada.",
                 "impacto": "Posible pérdida de datos entre respaldos.", "severidad": propuesta or sev, "tema": tema, "contradiccion": True},
                {"severidad": sev})


def items_base(n_brechas=1):
    its = [item(1, "alcance_incluido", "Registro de muestras y control de acceso"), item(2, "alcance_excluido", "Infraestructura externa del servicio"),
           item(3, "proceso", "Recepción de muestras", {"funcion_sistema": "Registra cada muestra recibida con código", "criticidad_propuesta": "alta"},
                {"criticidad_proceso": "Alta"}),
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
        assert est["FRS"] == "Obligatorio" and est["PPQ"] == "Obligatorio" and est["DS"] == ds      # el PPQ ya no se deja a juicio en 4
    if gamp == "3":
        assert est["FRS"] == est["DS"] == "No aplica" and est["PPQ"] == ppq


def test_el_juicio_faltante_o_invalido_falla():
    for j in ({}, {"ds": "Obligatorio"}):
        with pytest.raises(do.ErrorDocumento) as e:
            do.estados_de_documentos("4", j)
        assert e.value.razon == "confirmacion_faltante"
    with pytest.raises(do.ErrorDocumento) as e:
        do.estados_de_documentos("1", {})
    assert e.value.razon == "categoria_sin_matriz"


def test_las_veinte_filas_mas_la_de_anexos_y_el_orden():
    doc = armar(ds="No aplica")["documento"]
    s8 = next(s for s in doc["secciones"] if s["tipo"] == "tabla-docs-aplicables")
    assert [f["documento"].split(" ")[0] for f in s8["filas"]] == SIGLAS + ["Anexos"] and len(s8["filas"]) == 21
    assert s8["filas"][-1] == {"documento": "Anexos de evidencias de IQ y OQ", "estado": "Obligatorio", "aplicacion": do.ANEXOS_APLICACION}
    assert all(f["estado"] in ("Obligatorio", "No aplica", "Opcional") and f["aplicacion"] for f in s8["filas"])
    s15 = next(s for s in doc["secciones"] if s["titulo"] == "Documentos de la Validación")
    quedan = [x for x in SIGLAS if x != "DS"]
    assert [f[1].split("-")[0] for f in s15["filas"]] == quedan and [f[0] for f in s15["filas"]] == [str(n) for n in range(1, len(quedan) + 1)]
    assert all(f[3] == "" for f in s15["filas"]) and sum(s15["widths"]) == 455
    assert not any("Anexos" in f[2] for f in s15["filas"])          # los anexos no son un documento del paquete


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
    for quitar in ("S", "ctx_proceso", "juicio_ds"):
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
    leido = fu.hlra_de_documento(doc)            # el lector real que usan los demas redactores
    assert [g["id"] for g in leido["gaps"]] == ["GAP-001", "GAP-002"]
    assert all(g["severidad"] == "mayor" and g["norma"] and g["titulo"] for g in leido["gaps"])
    assert [f["ref"] for f in leido["funciones"]] == ["FC-01", "FC-02"] and [f["criticidad"] for f in leido["funciones"]] == ["CRITICO", "ALTO"]
    assert fu.docs_aplicables_de_hlra(doc)["PPQ"]["estado"] == "Obligatorio" and len(fu.docs_aplicables_de_hlra(doc)) == 21


def test_escribe_el_json_para_la_prueba_de_javascript():
    destino = os.environ.get("SV_HLRA_JSON")
    ruta = destino or os.path.join(tempfile.gettempdir(), "sv_hlra_generado.json")
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump({"gamp3": armar(gamp="3", ppq="Opcional")["documento"], "gamp4": armar()["documento"], "gamp5": armar(gamp="5")["documento"],
                   "sin_brechas": armar(items_base(0))["documento"]}, f, ensure_ascii=False)
    import _sello_generado
    _sello_generado.escribir(ruta)
    print("RUTA_JSON=" + ruta)


def test_la_severidad_de_la_brecha_la_fija_la_persona():
    its = items_base(0) + [brecha(9, sev="critico", propuesta="menor")]
    g = next(x for x in armar(its)["documento"]["secciones"] if x["tipo"] == "tarjeta-gap")
    assert g["severidad"] == "critico" and g["severidadLabel"] == do.matriz()["severidad_etiqueta"]["critico"]
    for malo in ({}, {"severidad": "gravisima"}, {"severidad": None}):
        its[-1]["confirmado"] = malo                     # la propuesta del modelo sola no alcanza
        with pytest.raises(do.ErrorDocumento) as e:
            armar(its)
        assert e.value.razon == "confirmacion_faltante"
    assert tuple(do.matriz()["severidad_etiqueta"]) == ("menor", "mayor", "critico", "info")


def test_la_criticidad_del_proceso_la_fija_la_persona():
    its = items_base()
    its[2]["confirmado"] = {"criticidad_proceso": "Baja"}          # propuesta alta, la persona la baja
    tabla = next(s for s in armar(its)["documento"]["secciones"] if s["titulo"] == "PROCESOS GxP IMPACTADOS")
    assert tabla["filas"] == [["Recepción de muestras", "Registra cada muestra recibida con código", "Baja"]]
    for malo in ({}, {"criticidad_proceso": "alta"}, {"criticidad_proceso": "Crítica"}):
        its[2]["confirmado"] = malo
        with pytest.raises(do.ErrorDocumento) as e:
            armar(its)
        assert e.value.razon == "confirmacion_faltante"


def test_estrategia_y_conclusion_aceptadas_reemplazan_la_plantilla():
    base = armar()["documento"]["secciones"]
    est0 = next(s for s in base if s["titulo"] == "ESTRATEGIA DE VALIDACIÓN")["bloques"][0]["bullets"]
    con0 = next(s for s in base if s["titulo"] == "CONCLUSIÓN")["parrafos"]
    its = items_base() + [item(20, "estrategia", "Se verifica cada función crítica con casos de prueba"),
                          item(21, "estrategia", "Se compensa el respaldo con un procedimiento"),
                          item(22, "estrategia", "Se apoya en el testing del proveedor para lo estándar"),
                          item(23, "conclusion", "El sistema es viable de validar con un enfoque proporcional al riesgo.")]
    secs = armar(its)["documento"]["secciones"]
    est = next(s for s in secs if s["titulo"] == "ESTRATEGIA DE VALIDACIÓN")["bloques"][0]
    assert est["bullets"] == ["Se verifica cada función crítica con casos de prueba", "Se compensa el respaldo con un procedimiento",
                              "Se apoya en el testing del proveedor para lo estándar"] and est["bullets"] != est0
    con = next(s for s in secs if s["titulo"] == "CONCLUSIÓN")["parrafos"]
    assert con[1].startswith("Las fuentes relevadas describen 2 funciones críticas") and len(con) == len(con0) + 1
    assert con[0] == con0[0] and con[2:] == con0[1:]                 # la categoria, el IRO y las brechas siguen siendo del codigo
    # una estrategia con menos de tres viñetas aceptadas no es una estrategia: sale la plantilla (como al proponer)
    for n in (1, 2):
        pocas = armar(items_base() + [item(30 + k, "estrategia", f"Se verifica el punto numero {k} de la estrategia con pruebas") for k in range(n)])
        assert next(s for s in pocas["documento"]["secciones"] if s["titulo"] == "ESTRATEGIA DE VALIDACIÓN")["bloques"][0]["bullets"] == est0
    # descartados (no entran a armar): queda la plantilla fija
    assert next(s for s in armar(items_base())["documento"]["secciones"] if s["titulo"] == "CONCLUSIÓN")["parrafos"] == con0


def test_definiciones_con_terminos_propios_del_sistema():
    its = items_base()
    for f in its:
        if f["clase"] == "funcion":
            f["origenes"] = [{"tipo": "manual", "ref": "d1:i1"}]
    p = paquete()
    p["gamp"] = "4"
    p["documentos"][0]["items"][0]["modulo"] = "Control de acceso"
    p["documentos"][0]["items"][0]["ref"] = "d1:i1"
    p["arbol"]["conclusion"] = "GAMP 4"
    d = do.armar(its, p, inventario={}, base=None, meta={}, confirmaciones=conf(), propuesta={})["documento"]
    filas = next(s for s in d["secciones"] if s["titulo"] == "DEFINICIONES")["filas"]
    terminos = [f[0] for f in filas]
    assert terminos[:3] == ["GAMP 5", "HLRA", "IRO"] and "GAP" in terminos
    assert terminos[6:] == ["Control de acceso", "Registro de muestras"]         # el modulo y la funcion con el mismo nombre no se repiten
    assert filas[-1][1] == "Función crítica FC-02 del sistema; criticidad alta."
    sin = next(s for s in armar()["documento"]["secciones"] if s["titulo"] == "DEFINICIONES")["filas"]
    assert len(sin) == 6 + 2 and sin[6][1] == "Función crítica FC-01 del sistema; criticidad crítica."


def test_descripcion_con_datos_de_la_ficha():
    p = paquete()
    p["gamp"] = "4"
    p["ficha"].update({"identificacion": {"codigo_sistema": "SIS-007"}, "mantenimiento": {"estado_validado": "en_validacion"},
                       "instalacion": {"alojamiento": "nube_proveedor", "alojamiento_detalle": "Región sur del proveedor"}})
    d = do.armar(items_base(), p, inventario={}, base=None, meta={}, confirmaciones=conf(), propuesta={})["documento"]
    filas = {f["campo"]: f["valor"] for f in next(s for s in d["secciones"] if s["tipo"] == "tabla-info")["filas"]}
    assert filas["Código de Inventario"] == "SIS-007" and filas["Estado"] == "En validación"
    assert filas["Hosting"] == "Nube del proveedor — Región sur del proveedor"
    assert filas["URL de Acceso"] == filas["Disponibilidad SLA"] == "—"
    sin = {f["campo"]: f["valor"] for f in next(s for s in armar()["documento"]["secciones"] if s["tipo"] == "tabla-info")["filas"]}
    assert sin["Código de Inventario"] == "P1" and sin["Estado"] == "—" and sin["Hosting"] == "—"


# ── categoria decidida por la persona (abstencion o propuesta distinta con «Modificar») ──────────────────

def _armar_decidida(motivo_arbol="sin_conclusion", preguntas=()):
    p = paquete()
    p["gamp"] = "4"
    p["arbol"] = {"preguntas": [dict(x) for x in preguntas], "conclusion": None, "decidida_por_persona": True, "motivo_arbol": motivo_arbol}
    return do.armar(items_base(), p, inventario={}, base=None, meta={"fecha": "Diciembre 2026", "autor": "usuario1", "anio": 2026},
                    confirmaciones=conf(), propuesta=PROPUESTA)["documento"]


def test_categoria_decidida_por_la_persona_lleva_el_texto_fijo_y_deja_la_justificacion_a_completar():
    for motivo, frase in (("sin_conclusion", "no fue concluyente"), ("otra_categoria", "llegó a otra categoría")):
        doc = _armar_decidida(motivo, [{"pregunta": "¿Es software?", "respuesta": "Sí"}])
        arbol = next(s for s in doc["secciones"] if s["tipo"] == "arbol-decision-gamp")
        just = next(p for p in arbol["preguntas"] if p["pregunta"] == "Justificación de la categoría")
        assert "definida por el responsable de la validación" in just["respuesta"] and frase in just["respuesta"]
        assert "A completar por el responsable" in just["respuesta"]
        assert arbol["preguntas"][-1]["pregunta"] == "¿Conclusión?" and "decidida por el responsable" in arbol["preguntas"][-1]["respuesta"]
        assert "no surge del árbol" in arbol["intro"] and "cuya categoría quedó decidida" not in arbol["intro"]


def test_sin_preguntas_el_tipo_de_sistema_no_queda_en_raya():
    doc = _armar_decidida()
    desc = next(s for s in doc["secciones"] if s["titulo"] == "DESCRIPCIÓN DEL SISTEMA")
    assert {"campo": "Tipo de Sistema", "valor": "A completar"} in desc["filas"]


def test_arbol_concluyente_sigue_igual_que_antes():
    doc = armar()["documento"]
    arbol = next(s for s in doc["secciones"] if s["tipo"] == "arbol-decision-gamp")
    assert "cuya categoría quedó decidida" in arbol["intro"] and all(p["pregunta"] != "Justificación de la categoría" for p in arbol["preguntas"])


# ── la conclusion la arma el codigo con lo que el documento ya tiene aceptado ───────────────────────────────────────
def _parrafo_conclusion(its):
    return next(s for s in armar(its)["documento"]["secciones"] if s["titulo"] == "CONCLUSIÓN")["parrafos"]


def test_la_conclusion_se_arma_por_codigo_con_las_funciones_y_brechas_aceptadas_y_ignora_el_texto_guardado():
    its = items_base() + [item(23, "conclusion", "Texto viejo que habla de algo que ya no esta aceptado")]
    con = _parrafo_conclusion(its)
    assert con[1] == ("Las fuentes relevadas describen 2 funciones críticas: Control de acceso, Registro de muestras; 1 brecha: Respaldo con frecuencia distinta.")
    # si la persona descarta una funcion, la conclusion deja de nombrarla
    its2 = [i for i in its if i["texto"] != "Registro de muestras"]
    assert "1 función crítica: Control de acceso" in _parrafo_conclusion(its2)[1] and "Registro de muestras" not in _parrafo_conclusion(its2)[1]


def test_la_conclusion_editada_por_la_persona_se_respeta():
    its = items_base() + [{**item(23, "conclusion", "Texto escrito por la persona sobre el sistema"), "estado": "editado"}]
    assert _parrafo_conclusion(its)[1] == "Texto escrito por la persona sobre el sistema"


def test_armar_conclusion_pluraliza_nombra_interfaces_y_une_los_origenes():
    its = items_base()
    for i in its:
        if i["clase"] == "funcion":
            i["origenes"] = [{"tipo": "manual", "ref": "d1:i1" if i["texto"] == "Control de acceso" else "d1:i2"}]
    p = paquete()
    p["ficha"] = {"interfaces": [{"ref": "interfaces.1", "nombre": "Sistema de planta"}, {"ref": "interfaces.2", "nombre": "Correo"}]}
    r = do.armar_conclusion(its, p)
    assert r["texto"].endswith("; 2 interfaces: Sistema de planta, Correo.") and "2 funciones críticas" in r["texto"]
    refs = [(o["tipo"], o["ref"]) for o in r["origenes"]]
    assert ("manual", "d1:i1") in refs and ("manual", "d1:i2") in refs and ("ficha", "interfaces") in refs and len(refs) == len(set(refs))
    assert len(r["texto"]) <= 600 and not __import__("agentes.redactor_afirmaciones", fromlist=["x"]).tiene_juicio(r["texto"])


def test_cada_categoria_que_nombra_la_conclusion_tiene_un_origen_de_esa_categoria():
    """Todo lo que la conclusion menciona esta entre sus origenes: funciones y brechas con los de sus items, interfaces con la ficha."""
    import itertools
    base = items_base()
    funciones = [i for i in base if i["clase"] == "funcion"]
    brechas = [i for i in base if i["clase"] == "brecha"]
    for k, i in enumerate(funciones):
        i["origenes"] = [{"tipo": "manual", "ref": f"d1:f{k}"}]
    for k, i in enumerate(brechas):
        i["origenes"] = [{"tipo": "manual", "ref": f"d1:b{k}"}]
    for con_f, con_b, con_i in itertools.product((True, False), repeat=3):
        its = [i for i in base if (i["clase"] == "funcion" and con_f) or (i["clase"] == "brecha" and con_b)]
        p = paquete()
        p["ficha"] = {"interfaces": [{"nombre": "Sistema de planta"}]} if con_i else {}
        r = do.armar_conclusion(its, p)
        refs = {(o["tipo"], o["ref"]) for o in r["origenes"]}
        if con_f or con_b or con_i:
            assert ("funcion" in r["texto"]) == con_f and ("brecha" in r["texto"]) == con_b and ("interfaz" in r["texto"]) == con_i
        else:
            assert r["origenes"] == []          # la frase neutra no nombra nada
        assert any(x[1].startswith("d1:f") for x in refs) == con_f and any(x[1].startswith("d1:b") for x in refs) == con_b
        assert (("ficha", "interfaces") in refs) == con_i


def test_el_proveedor_de_un_desarrollo_a_medida_no_baja_de_media():
    from agentes import redactor_perfil_hlra as pf
    nombres = lambda g: {c.nombre: c for c in pf.campos_documento({"gamp": g})}      # noqa: E731
    assert nombres("5")["ctx_proveedor"].opciones == ("Media", "Alta") and nombres("4")["ctx_proveedor"].opciones == ("Baja", "Media", "Alta")
    assert not nombres("5")["ctx_proveedor"].valido("Baja") and nombres("5")["ctx_proveedor"].valido("Alta")
    bajo = conf(ctx_proveedor="Baja")
    with pytest.raises(do.ErrorDocumento):
        armar(gamp="5", confirmaciones=bajo)
    assert armar(gamp="4", confirmaciones=bajo)["documento"]


def test_el_ppq_es_obligatorio_por_defecto_en_gamp_4_y_5_y_a_juicio_en_gamp_3():
    for gamp in ("4", "5"):
        est = {sig: e for sig, e, _a in do.estados_de_documentos(gamp, {"ds": "Opcional"} if gamp == "4" else {})}
        assert est["PPQ"] == est["IPQ"] == est["RPQ"] == "Obligatorio", gamp         # triada inseparable
    est4 = {sig: e for sig, e, _a in do.estados_de_documentos("4", {"ds": "No aplica", "ppq": "No aplica"})}
    assert est4["PPQ"] == "Obligatorio" and est4["DS"] == "No aplica"                  # un juicio viejo no lo baja
    assert {sig: e for sig, e, _a in do.estados_de_documentos("3", {"ppq": "Opcional"})}["PPQ"] == "Opcional"
    with pytest.raises(do.ErrorDocumento):
        do.estados_de_documentos("3", {})                                              # en GAMP 3 sigue a juicio
    assert do.matriz()["juicio"] == {"3": ["ppq"], "4": ["ds"], "5": []}


def test_el_juicio_del_ppq_solo_se_pide_en_gamp_3():
    from agentes import redactor_perfil_hlra as pf
    nombres = lambda g: {c.nombre for c in pf.campos_documento({"gamp": g})}      # noqa: E731
    assert "juicio_ppq" not in nombres("4") and "juicio_ppq" not in nombres("5") and "juicio_ppq" in nombres("3") and "juicio_ds" in nombres("4")


def test_una_confirmacion_baja_guardada_antes_del_piso_vuelve_a_pedirse_con_el_motivo():
    from agentes import redactor_base_almacen as alm, redactor_perfil_hlra as pf
    campo = {c.nombre: c for c in pf.campos_documento({"gamp": "5"})}["ctx_proveedor"]
    assert "mínimo Media" in campo.rotulo and "GAMP 5" in campo.rotulo and "Media" in campo.mensaje and "regulator" in campo.mensaje
    assert "mínimo" not in {c.nombre: c for c in pf.campos_documento({"gamp": "4"})}["ctx_proveedor"].rotulo
    pend = alm._pendientes(pf.PERFIL, [], {"ctx_proveedor": "Baja"}, {"gamp": "5"})
    assert pend["sin_doc_ctx_proveedor"] == 1                       # una Baja vieja cuenta como no confirmada: la pantalla la pide de nuevo
    assert alm._pendientes(pf.PERFIL, [], {"ctx_proveedor": "Media"}, {"gamp": "5"})["sin_doc_ctx_proveedor"] == 0
