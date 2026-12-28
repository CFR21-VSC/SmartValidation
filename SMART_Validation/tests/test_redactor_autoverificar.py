"""Autoverificacion de los redactores: cada comprobacion rompe a mano un documento bien armado (HLRA, URS y FRS; GAMP 3/4/5 donde aplica) y
exige el hallazgo exacto; los documentos que hoy arman los tres perfiles pasan sin hallazgos. Datos inventados, sin proveedor ni .env."""
import copy
import json
import os
import re
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

import _autoverificar_helper as H  # noqa: E402
from agentes import numeracion_secciones as nu, redactor_base_autoverificar as av  # noqa: E402

G = av.generico()
CASOS = H.todos()


def hallazgos(c, doc=None, **kw):
    return {(h["codigo"], h["donde"]) for h in H.verificar(c, **({"doc": doc} if doc is not None else {}), **kw)}


def codigos(c, doc=None, **kw):
    return {h["codigo"] for h in H.verificar(c, **({"doc": doc} if doc is not None else {}), **kw)}


def sec(doc, titulo):
    return next(s for s in doc["secciones"] if s.get("titulo") == titulo)


def filas(doc, titulo):
    return [f for f in sec(doc, titulo)["filas"] if isinstance(f, list)]


def celda(c):
    return c.get("text") if isinstance(c, dict) else c


def poner_texto(c, nuevo):
    if isinstance(c, dict):
        c["text"] = nuevo
        return c
    return nuevo


def reemplazar_en_doc(doc, viejo, nuevo):
    """Cambia `viejo` por `nuevo` en cada cadena del documento; devuelve cuantas veces cambio algo."""
    n = [0]

    def rec(x):
        if isinstance(x, str):
            if viejo in x:
                n[0] += 1
            return x.replace(viejo, nuevo)
        if isinstance(x, list):
            return [rec(v) for v in x]
        if isinstance(x, dict):
            return {k: rec(v) for k, v in x.items()}
        return x
    nuevo_doc = rec(doc)
    assert n[0], viejo
    return nuevo_doc


# ── controles positivos ──────────────────────────────────────────────────────

@pytest.mark.parametrize("nombre", list(CASOS))
def test_los_documentos_que_arman_hoy_los_perfiles_pasan_sin_hallazgos(nombre):
    assert H.verificar(CASOS[nombre]) == []


def test_sin_perfil_declarado_solo_corren_las_genericas():
    from agentes.redactor_base_perfil import Perfil
    c = CASOS["frs_gamp4"]
    assert av.autoverificar(Perfil(tipo="X", agente="x", documento="X"), c["documento"]) == []


# ── 1. estructura ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("nombre", ["frs_gamp4", "urs_gamp4", "hlra_gamp4"])
def test_estructura_rota_a_mano(nombre):
    c = CASOS[nombre]
    tabla = next(i for i, s in enumerate(c["documento"]["secciones"]) if s.get("tipo") == "tabla" and s.get("columnas") and len(s["filas"]) > 1)
    n = G.numeradas(c["documento"]["secciones"], c["documento"]["type"])[tabla][1]
    d = copy.deepcopy(c["documento"])
    d["secciones"][tabla]["filas"][0] = [x for x in d["secciones"][tabla]["filas"][0]][:-1]
    assert ("tabla_fila_celdas", f"{n} fila 1") in hallazgos(c, d)
    d = copy.deepcopy(c["documento"])
    d["secciones"][tabla]["widths"] = d["secciones"][tabla]["widths"] + [10]
    assert ("tabla_widths", str(n)) in hallazgos(c, d)
    d = copy.deepcopy(c["documento"])
    d["secciones"][tabla]["filas"][0][0] = None
    assert ("celda_invalida", f"{n} fila 1") in hallazgos(c, d)
    d = copy.deepcopy(c["documento"])
    d["secciones"][tabla]["filas"][0][1] = {"color": "red"}
    assert ("celda_invalida", f"{n} fila 1") in hallazgos(c, d)
    d = copy.deepcopy(c["documento"])
    d["secciones"][tabla]["filas"][0][1] = {"text": None}
    assert ("celda_invalida", f"{n} fila 1") in hallazgos(c, d)
    for basura in ("undefined", "[object Object]", "None", "nan"):
        d = copy.deepcopy(c["documento"])
        d["secciones"][0]["bloques" if "bloques" in d["secciones"][0] else "titulo"] = [{"texto": f"valor {basura} aqui"}] if "bloques" in d["secciones"][0] else f"X {basura}"
        assert ("texto_basura", "1") in hallazgos(c, d), basura
    d = copy.deepcopy(c["documento"])
    d["secciones"][0]["tipo"] = "grafico-inventado"
    assert ("seccion_tipo_desconocido", "1") in hallazgos(c, d)


def test_la_lista_de_tipos_del_motor_es_la_de_los_renderers_reales():
    """Si un template suma o saca un tipo de seccion, esta prueba falla hasta actualizar TIPOS_SECCION."""
    base = os.path.join(os.path.dirname(AQUI), "js", "validation-suite", "templates")
    for tipo, permitidos in G.TIPOS_SECCION.items():
        with open(os.path.join(base, tipo.lower() + ".js"), encoding="utf-8") as f:
            fuente = f.read()
        en_js = set(re.findall(r"case '([a-z0-9-]+)':\s*(?:contentBlock|titleBlock)\s*=", fuente))
        assert en_js == set(permitidos), (tipo, sorted(en_js ^ set(permitidos)))


# ── 2. numeracion y menciones ────────────────────────────────────────────────

def test_la_numeracion_del_motor_es_la_de_agentes_en_todos_los_documentos_y_fixtures():
    docs = [c["documento"] for c in CASOS.values()]
    carpeta = os.path.join(AQUI, "fixtures")
    for nombre in os.listdir(carpeta):
        if nombre.endswith(".json") and not nombre.endswith("-drp-sis-001.json"):
            with open(os.path.join(carpeta, nombre), encoding="utf-8") as f:
                j = json.load(f)
            docs += [j] if isinstance(j, dict) and isinstance(j.get("secciones"), list) else []
    assert len(docs) > len(CASOS)
    for d in docs:
        mio = [(id(s), n) for s, n in G.numeradas(d.get("secciones"), d.get("type"))]
        suyo = [(id(s), n) for s, n in nu.secciones_numeradas(d.get("secciones"), d.get("type"))]
        assert mio == suyo
        assert [(c, t) for c, t in G.subtitulos(d)] == [(c, t) for c, t in nu.subtitulos_de(d)]


def test_cambiar_7_2_por_8_2_y_mover_una_seccion():
    c = CASOS["frs_gamp4"]
    d = reemplazar_en_doc(c["documento"], "6.2 Accesos", "7.2 Accesos")
    assert ("subtitulo_otra_seccion", "7.2") in hallazgos(c, d)
    d = copy.deepcopy(c["documento"])
    k = next(i for i, s in enumerate(d["secciones"]) if s.get("titulo") == "REQUERIMIENTOS DE INTERFAZ")
    d["secciones"].insert(2, d["secciones"].pop(k))                      # la tabla de interfaces antes: los «6.M» ya no cuelgan del 6
    assert "subtitulo_otra_seccion" in codigos(c, d) and "mencion_seccion_otro_titulo" in codigos(c, d)
    d = copy.deepcopy(c["documento"])
    d["secciones"][1]["numero"] = 9
    assert "numeracion_salto" in codigos(c, d)


def test_subtitulos_literales_y_desordenados():
    c = CASOS["frs_gamp4"]
    d = copy.deepcopy(c["documento"])
    t = next(s for s in d["secciones"] if s.get("titulo") == "REQUERIMIENTOS FUNCIONALES")
    k = next(i for i, f in enumerate(t["filas"]) if isinstance(f, dict))
    t["filas"][k]["subheader"] = "N.1 Registro de muestras"
    assert "subtitulo_sin_numero" in codigos(c, d)
    d2 = reemplazar_en_doc(c["documento"], "6.3 ", "6.5 ")
    assert ("subtitulo_orden", "6") in hallazgos(c, d2)
    d3 = copy.deepcopy(c["documento"])
    next(s for s in d3["secciones"] if s.get("titulo") == "ALCANCE")["subIncluido"] = "\x00SEC.1 Incluido"
    assert "marca_sin_resolver" in codigos(c, d3)


def test_mencion_de_seccion_apunta_a_otro_titulo_o_a_ninguno():
    c = CASOS["frs_gamp4"]
    d = reemplazar_en_doc(c["documento"], "Sección 7", "Sección 6")
    assert ("mencion_seccion_otro_titulo", "9 -> 6") in hallazgos(c, d)
    d = reemplazar_en_doc(c["documento"], "Sección 7", "Sección 40")
    assert any(h[0] == "mencion_seccion_inexistente" for h in hallazgos(c, d))
    cu = CASOS["urs_gamp4"]
    d = reemplazar_en_doc(cu["documento"], "sección 7", "sección 8")
    assert "mencion_seccion_otro_titulo" in codigos(cu, d)


def test_la_referencia_hlra_n_apunta_a_la_seccion_real_del_hlra_guardado():
    c = CASOS["urs_con_nota_gap"]
    hl = c["documentos"]["HLRA"]
    n = next(n for s, n in G.numeradas(hl["secciones"], "HLRA") if s.get("id") == "GAP-002")
    assert f"HLRA §{n} GAP-002" in json.dumps(c["documento"], ensure_ascii=False)
    d = reemplazar_en_doc(c["documento"], f"HLRA §{n} GAP-002", "HLRA §10 GAP-002")
    assert ("mencion_externa_inexistente", f"11 -> 10 GAP-002") in {(a, b) for a, b in hallazgos(c, d)} or \
        any(a == "mencion_externa_inexistente" for a, _b in hallazgos(c, d))
    d = reemplazar_en_doc(c["documento"], f"HLRA §{n} GAP-002", f"HLRA §{n} GAP-003")
    assert "mencion_externa_inexistente" in codigos(c, d)


# ── 3. identificadores ───────────────────────────────────────────────────────

def _cambiar_id(doc, viejo, nuevo):
    n = 0
    for s in doc["secciones"]:
        for f in s.get("filas") or []:
            if isinstance(f, list) and f and celda(f[0]) == viejo:
                f[0] = poner_texto(f[0], nuevo)
                n += 1
        if s.get("id") == viejo:
            s["id"] = nuevo
            n += 1
    assert n == 1, (viejo, n)


@pytest.mark.parametrize("nombre,viejo,salto,otro", [("frs_gamp4", "FRS-003", "FRS-007", "FRS-001"), ("urs_gamp4", "URS-003", "URS-009", "URS-001"),
                                                     ("hlra_gamp4", "FC-02", "FC-05", "FC-01"), ("hlra_tres_brechas", "GAP-002", "GAP-007", "GAP-001")])
def test_id_saltado_duplicado_y_de_formato_roto(nombre, viejo, salto, otro):
    c = CASOS[nombre]
    d = copy.deepcopy(c["documento"])
    _cambiar_id(d, viejo, salto)
    assert "id_secuencia" in codigos(c, d)
    d = copy.deepcopy(c["documento"])
    _cambiar_id(d, viejo, otro)
    assert ("id_duplicado", otro) in hallazgos(c, d)
    d = copy.deepcopy(c["documento"])
    _cambiar_id(d, viejo, re.sub(r"-0*(\d)$", r"-\1", viejo))
    assert "id_formato" in codigos(c, d)


def test_un_id_que_ya_existia_en_el_proyecto_y_el_inventario_roto():
    c = CASOS["frs_gamp4"]
    inv = copy.deepcopy(c["inventario"])
    inv["FRS"]["existing"] = ["FRS-002"]
    assert ("id_preexistente", "FRS-002") in hallazgos(c, inventario=inv)
    assert ("inventario_invalido", "FRS") in hallazgos(c, inventario={"FRS": {"nextId": "URS-001"}, "FRS-IF": c["inventario"]["FRS-IF"]})
    inv = copy.deepcopy(c["inventario"])
    inv["FRS"]["nextId"] = "FRS-002"                       # el inventario dice que se arranca en 2 y el documento arranca en 1
    assert "id_secuencia" in codigos(c, inventario=inv)


def test_ids_asignados_que_no_estan_o_filas_que_nadie_asigno():
    c = CASOS["frs_gamp4"]
    ids = dict(c["ids"])
    ids["extra"] = "FRS-009"
    assert ("id_asignado_ausente", "FRS-009") in hallazgos(c, ids=ids)
    ids = dict(c["ids"])
    k = next(k for k, v in ids.items() if v == "FRS-002")
    del ids[k]
    assert ("id_sin_item", "FRS-002") in hallazgos(c, ids=ids)


def test_agregar_a_un_urs_existente_deja_intacto_lo_previo_y_no_reusa_ids():
    c = CASOS["urs_agregar"]
    assert H.verificar(c) == []
    d = copy.deepcopy(c["documento"])
    f = next(f for s in d["secciones"] if s.get("tipo") == "tabla" for f in s.get("filas") or [] if isinstance(f, list) and celda(f[0]) == "URS-002")
    f[2] = "texto cambiado de una fila previa"
    assert ("fila_previa_alterada", "URS-002") in hallazgos(c, d)
    inv = copy.deepcopy(c["inventario"])
    inv["URS"]["existing"] = ["URS-009"]
    assert ("id_preexistente", "URS-009") in hallazgos(c, inventario=inv)


# ── 4. referencias ───────────────────────────────────────────────────────────

def test_referencias_a_ids_fantasma_y_fuera_de_alcance():
    c = CASOS["frs_gamp4"]
    d = reemplazar_en_doc(c["documento"], "URS-003", "URS-099")
    assert ("ref_inexistente", "URS-099") in hallazgos(c, d)
    d = copy.deepcopy(c["documento"])
    f = filas(d, "REQUERIMIENTOS FUNCIONALES")[0]
    f[1] = {"text": "URS-004", "italics": True}
    assert ("urs_fuera_de_alcance", "URS-004") in hallazgos(c, d)
    d = copy.deepcopy(c["documento"])
    sec(d, "PROPÓSITO")["bloques"].append({"texto": "ver FRS-090"})
    assert ("ref_inexistente", "FRS-090") in hallazgos(c, d)
    cu = CASOS["urs_con_nota_gap"]
    d = reemplazar_en_doc(cu["documento"], "GAP-002", "GAP-009")
    assert ("ref_inexistente", "GAP-009") in hallazgos(cu, d)
    ch = CASOS["hlra_gamp4"]
    d = copy.deepcopy(ch["documento"])
    sec(d, "PROPÓSITO")["bloques"].append({"texto": "ver FC-09 y GAP-004"})
    assert {("ref_inexistente", "FC-09"), ("ref_inexistente", "GAP-004")} <= hallazgos(ch, d)


# ── 5. afirmaciones ──────────────────────────────────────────────────────────

def test_frase_con_un_total_distinto_se_detecta():
    c = CASOS["frs_gamp4"]
    for viejo, nuevo, cod in (("5 requerimientos funcionales (4 funcionales + 1 de interfaz)", "6 requerimientos funcionales (5 funcionales + 1 de interfaz)", "total_frs"),
                              ("= 5 URS", "= 6 URS", "total_urs"), ("3 de 5 URS", "5 de 5 URS", "frs_generados"), ("1:1.0", "1:2.0", "ratio_urs_frs")):
        try:
            d = reemplazar_en_doc(c["documento"], viejo, nuevo)
        except AssertionError:
            continue
        assert cod in codigos(c, d), (viejo, cod, H.verificar(c, doc=d))
    texto = json.dumps(c["documento"], ensure_ascii=False)
    assert "funcionales +" in texto


def test_afirmaciones_del_frs_una_por_una():
    c = CASOS["frs_gamp4"]
    extras = c["documento"]["document"]["extras"]["Total de FRS"]
    m = re.fullmatch(r"(\d+) requerimientos funcionales \((\d+) funcionales \+ (\d+) de interfaz\)", extras)
    d = copy.deepcopy(c["documento"])
    d["document"]["extras"]["Total de FRS"] = f"{int(m.group(1)) + 1} requerimientos funcionales ({m.group(2)} funcionales + {m.group(3)} de interfaz)"
    assert ("total_frs", "0") in hallazgos(c, d)
    ref = sec(c["documento"], "REFERENCIA AL URS")["filas"]
    for campo, patron, cod in (("Total URS de origen", r"= (\d+) URS", "total_urs"), ("FRS generados", r"; (\d+) de", "frs_generados")):
        v = next(f["valor"] for f in ref if f["campo"] == campo)
        d = copy.deepcopy(c["documento"])
        for f in sec(d, "REFERENCIA AL URS")["filas"]:
            if f["campo"] == campo:
                f["valor"] = re.sub(patron, lambda mm: mm.group(0).replace(mm.group(1), str(int(mm.group(1)) + 1)), v)
        assert cod in codigos(c, d), cod
    d = copy.deepcopy(c["documento"])
    for f in sec(d, "REFERENCIA AL URS")["filas"]:
        if f["campo"] == "Ratio URS:FRS":
            f["valor"] = "1:9.9"
    assert "ratio_urs_frs" in codigos(c, d)
    d = copy.deepcopy(c["documento"])
    d["document"]["extras"]["Documento base (URS)"] = "URS-OTRO v9.9"
    assert ("documento_base", "extras") in hallazgos(c, d)
    d = reemplazar_en_doc(c["documento"], "fuera del alcance del URS de referencia", "fuera del alcance del URS de referencia")
    m2 = re.search(r"(\d+) requisito\(s\) de usuario fuera", json.dumps(c["documento"], ensure_ascii=False))
    d = reemplazar_en_doc(c["documento"], f"{m2.group(1)} requisito(s) de usuario fuera", f"{int(m2.group(1)) + 3} requisito(s) de usuario fuera")
    assert "urs_fuera_de_alcance_total" in codigos(c, d)


def test_afirmaciones_del_urs_y_del_hlra():
    c = CASOS["urs_gamp4"]
    d = copy.deepcopy(c["documento"])
    d["document"]["extras"]["Total de requerimientos"] = re.sub(r"^\d+", lambda m: str(int(m.group(0)) + 1), d["document"]["extras"]["Total de requerimientos"])
    assert "total_requerimientos" in codigos(c, d)
    d = reemplazar_en_doc(c["documento"], "Mandatory (M):", "Mandatory (M): 9 |")
    d = copy.deepcopy(c["documento"])
    d["requirementsSummary"]["total"] += 1
    assert ("resumen_distinto", "total") in hallazgos(c, d)
    d = reemplazar_en_doc(c["documento"], "Los siguientes", "Los siguientes 40 y 2 —") if False else copy.deepcopy(c["documento"])
    tfuera = next(s for s in d["secciones"] if s.get("alcanceRequisitos") == "fuera-del-alcance")
    tfuera["intro"] = tfuera["intro"].replace("Los siguientes 1", "Los siguientes 4")
    assert "filas_de_la_tabla" in codigos(c, d)
    ch = CASOS["hlra_gamp4"]
    d = reemplazar_en_doc(ch["documento"], "Se identificaron 1 brecha(s)", "Se identificaron 2 brecha(s)")
    assert "brechas_total" in codigos(ch, d)
    d = reemplazar_en_doc(ch["documento"], "queda categorizado como GAMP 4", "queda categorizado como GAMP 5")
    assert "gamp_conclusion" in codigos(ch, d)


# ── 6. calculos ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("nombre", ["hlra_gamp3", "hlra_gamp4", "hlra_gamp5"])
def test_indice_y_nivel_del_hlra_recalculados(nombre):
    c = CASOS[nombre]
    d = copy.deepcopy(c["documento"])
    next(s for s in d["secciones"] if s["tipo"] == "box-resultado-rai")["nivel"] = "ALTO"
    assert ("iro_nivel", "box-resultado-rai") in hallazgos(c, d)
    d = copy.deepcopy(c["documento"])
    box = next(s for s in d["secciones"] if s["tipo"] == "box-resultado-rai")
    box["calculo"] = re.sub(r"= \d+", "= 99", box["calculo"])
    assert ("iro_indice", "box-resultado-rai") in hallazgos(c, d) and "iro_calculo" in codigos(c, d)
    d = copy.deepcopy(c["documento"])
    next(s for s in d["secciones"] if s["tipo"] == "formula-rai")["factores"][0]["valor"] += 1
    assert ("iro_factores", "formula-rai") in hallazgos(c, d)
    d = copy.deepcopy(c["documento"])
    nivel = next(s for s in d["secciones"] if s["tipo"] == "box-resultado-rai")["nivel"]
    d = reemplazar_en_doc(d, f"con nivel de riesgo {nivel}", "con nivel de riesgo BAJO" if nivel != "BAJO" else "con nivel de riesgo ALTO")
    assert "iro_nivel_frase" in codigos(c, d)


@pytest.mark.parametrize("nombre", ["hlra_gamp3", "hlra_gamp4", "hlra_gamp5"])
def test_estados_de_documentos_y_triada_del_hlra(nombre):
    c = CASOS[nombre]
    d = copy.deepcopy(c["documento"])
    filas_docs = next(s for s in d["secciones"] if s["tipo"] == "tabla-docs-aplicables")["filas"]
    piq = next(f for f in filas_docs if f["documento"].startswith("PIQ"))
    piq["estado"] = "Opcional"
    assert {("estado_documento", "PIQ"), ("triada_inseparable", "PIQ")} <= hallazgos(c, d)
    d = copy.deepcopy(c["documento"])
    ipq = next(f for f in next(s for s in d["secciones"] if s["tipo"] == "tabla-docs-aplicables")["filas"] if f["documento"].startswith("IPQ"))
    ipq["estado"] = "Obligatorio" if ipq["estado"] != "Obligatorio" else "No aplica"
    assert ("triada_inseparable", "IPQ") in hallazgos(c, d)
    d = copy.deepcopy(c["documento"])
    t = sec(d, "Documentos de la Validación")
    t["filas"].pop()
    assert "documentos_de_la_validacion" in codigos(c, d)


def test_herencia_del_frs_desde_el_urs_guardado():
    c = CASOS["frs_gamp4"]
    d = copy.deepcopy(c["documento"])
    f = filas(d, "REQUERIMIENTOS FUNCIONALES")[0]
    f[4]["text"] = "MEDIO"
    assert ("herencia_criticidad", celda(f[0])) in hallazgos(c, d)
    d = copy.deepcopy(c["documento"])
    f = filas(d, "REQUERIMIENTOS FUNCIONALES")[0]
    f[3]["text"] = "D"
    assert ("herencia_tipo", celda(f[0])) in hallazgos(c, d)
    urs = copy.deepcopy(c["documentos"]["URS"])           # el URS guardado cambia (criticidad de URS-003): el FRS armado ya no hereda lo mismo
    for s in urs["secciones"]:
        for fila in s.get("filas") or []:
            if isinstance(fila, list) and celda(fila[0]) == "URS-003":
                fila[4]["text"] = "CRÍTICO"
    assert any(h[0] == "herencia_criticidad" for h in hallazgos(c, documentos={"URS": urs}))
    urs2 = copy.deepcopy(c["documentos"]["URS"])
    for s in urs2["secciones"]:
        for fila in s.get("filas") or []:
            if isinstance(fila, list) and celda(fila[0]) == "URS-002":
                fila[4]["text"] = "???"
    assert ("urs_ilegible", "URS-002") in hallazgos(c, documentos={"URS": urs2})
    assert ("fuente_ausente", "URS") in hallazgos(c, documentos={})


def test_celdas_de_tipo_y_criticidad_del_urs():
    c = CASOS["urs_gamp4"]
    d = copy.deepcopy(c["documento"])
    f = filas(d, "REQUERIMIENTOS FUNCIONALES")[0]
    f[3]["text"] = "X"
    assert ("celda_tipo_o_criticidad", celda(f[0])) in hallazgos(c, d)


# ── 7. frases y normas ───────────────────────────────────────────────────────

@pytest.mark.parametrize("nombre", ["frs_gamp4", "urs_gamp4", "hlra_gamp4"])
def test_frases_prohibidas_y_normas_fuera_del_catalogo(nombre):
    c = CASOS[nombre]
    for frase in ("Redactado con asistencia de IA.", "Este documento fue generado por IA", "Revisado por una persona.", "revisado y confirmado por una persona",
                  "documento redactado por inteligencia artificial"):
        d = copy.deepcopy(c["documento"])
        sec(d, "PROPÓSITO")["bloques"].append({"texto": frase})
        assert ("frase_prohibida", "1") in hallazgos(c, d), frase
    for norma, cod in (("según ISO 9001", "norma_no_tabulada"), ("según 21 CFR Part 820", "norma_no_tabulada"), ("según ICH Q10", "norma_no_tabulada"),
                       ("ANMAT 4159/2024", "norma_no_tabulada"), ("ANMAT Pto.99", "norma_punto_inexistente"), ("EU Annex 15", "norma_no_tabulada"),
                       ("21 CFR 11.9999", "norma_punto_inexistente"), ("ANMAT Anexo 5", "norma_no_tabulada")):
        d = copy.deepcopy(c["documento"])
        sec(d, "PROPÓSITO")["bloques"].append({"texto": norma})
        assert (cod, "1") in hallazgos(c, d), norma
    d = copy.deepcopy(c["documento"])
    d["document"]["normativeFramework"] += " | ISO 13485"
    assert ("norma_no_tabulada", "0") in hallazgos(c, d)


def test_una_norma_del_catalogo_no_es_hallazgo():
    c = CASOS["frs_gamp4"]
    d = copy.deepcopy(c["documento"])
    sec(d, "PROPÓSITO")["bloques"].append({"texto": "según ANMAT 4159/2023 Anexo 6, 21 CFR Part 11 y 21 CFR 11.10, EU GMP Annex 11, ICH Q9(R1) y GAMP 5"})
    assert H.verificar(c, doc=d) == []


# ── 8. nada queda fuera en silencio ──────────────────────────────────────────

def test_un_urs_en_alcance_sin_frs_ni_aviso_es_hallazgo():
    c = CASOS["frs_gamp4"]
    d = copy.deepcopy(c["documento"])
    t = sec(d, "REQUERIMIENTOS FUNCIONALES")
    k = next(i for i, f in enumerate(t["filas"]) if isinstance(f, list) and celda(f[0]) == "FRS-003")
    del t["filas"][k]
    hs = hallazgos(c, d)
    assert ("urs_en_alcance_fuera_en_silencio", "URS-003") in hs and ("fila_ausente", "FRS-003") in hs
    d = copy.deepcopy(c["documento"])
    crit = sec(d, "CRITERIOS DE ACEPTACIÓN DEL FRS")
    crit["filas"][0][2] = "Pendiente: 1 URS en alcance sin FRS (URS-001). Matriz de Trazabilidad URS↔FRS"
    hs = hallazgos(c, d)
    assert ("cobertura_declarada_falsa", "URS-001") in hs and "pendientes_total" in {a for a, _ in hs}


def test_con_el_aviso_explicito_el_urs_sin_frs_pasa():
    items = [i for i in H.tf.items_escenario() if "bloqueo de la cuenta" not in i["texto"]]
    c = H.caso_frs(items)
    assert H.verificar(c) == [], H.verificar(c)
    assert "Pendiente:" in json.dumps(c["documento"], ensure_ascii=False)


def test_conteos_de_hlra_y_gaps_del_urs_sin_exclusion():
    c = CASOS["hlra_tres_brechas"]
    d = copy.deepcopy(c["documento"])
    k = next(i for i, s in enumerate(d["secciones"]) if s.get("tipo") == "tarjeta-gap")
    del d["secciones"][k]
    assert ("conteo_distinto", "brecha") in hallazgos(c, d)
    d = copy.deepcopy(c["documento"])
    t = sec(d, "FUNCIONES CRÍTICAS GxP")
    t["filas"].pop()
    assert ("conteo_distinto", "funcion") in hallazgos(c, d)
    d = copy.deepcopy(c["documento"])
    f = sec(d, "FUNCIONES CRÍTICAS GxP")["filas"][0]
    f[3] = "Media" if f[3] != "Media" else "Alta"
    assert ("funcion_criticidad", "FC-01") in hallazgos(c, d)
    cu = CASOS["urs_con_nota_gap"]
    d = copy.deepcopy(cu["documento"])
    t = sec(d, "EXCLUSIONES EXPLÍCITAS")
    t["filas"] = [f for f in t["filas"] if "GAP-002" not in json.dumps(f, ensure_ascii=False)]
    assert ("gap_sin_exclusion", "GAP-002") in hallazgos(cu, d)


# ── el recuento de frases con numero: cada frase nueva con un digito tiene que estar declarada ──────────────────

@pytest.mark.parametrize("nombre", list(CASOS))
def test_no_hay_frases_con_numero_sin_declarar_en_los_armadores(nombre):
    c = CASOS[nombre]
    textos = [i.get("texto") for i in c["items"] if isinstance(i, dict)] + [r.get("texto") for r in c.get("reqs", [])]
    sin = av.numeros_sin_declarar(c["documento"], H.PERFILES[c["tipo"]].autoverificacion, textos + ["usuario1"], c["base"])
    assert sin == [], sin


def test_la_prueba_de_frases_sin_declarar_atrapa_una_frase_nueva():
    c = CASOS["frs_gamp4"]
    d = copy.deepcopy(c["documento"])
    sec(d, "PROPÓSITO")["bloques"].append({"texto": "Se cubren 12 funciones adicionales."})
    textos = [i.get("texto") for i in c["items"]]
    assert av.numeros_sin_declarar(d, H.PERFILES["FRS"].autoverificacion, textos) == [(1, "Se cubren 12 funciones adicionales.")]


# ── el enchufe del motor: las mismas comprobaciones como avisos ─────────────────────────────────────────────────

def test_el_motor_las_publica_como_avisos_del_paquete():
    ruta = os.path.join(os.path.dirname(os.path.dirname(AQUI)), "analytics-service")
    sys.path.insert(0, ruta)
    from app import motor
    c = CASOS["frs_gamp4"]
    d = reemplazar_en_doc(c["documento"], "6.2 Accesos", "7.2 Accesos")
    estado, r = motor.responder("POST", "/analyze", {"projectId": "p", "documents": {"FRS": d, "URS": c["documentos"]["URS"]}})
    assert estado == 200
    tipos = {h["tipo"] for h in r["coherenciaPaquete"]["hallazgos"]}
    assert "autoverificacion_subtitulo_otra_seccion" in tipos
    estado, r = motor.responder("POST", "/analyze", {"projectId": "p", "documents": {"FRS": c["documento"], "URS": c["documentos"]["URS"]}})
    codigo = c["documento"]["document"]["code"]
    assert not [h for h in r["coherenciaPaquete"]["hallazgos"] if h["tipo"].startswith("autoverificacion_") and codigo in h["documentos"]]


def test_hlra_con_gampi_modificada_de_punta_a_punta_pasa_la_autoverificacion():
    """Abstencion de Gampi + «Modificar»: fuentes -> paquete -> documento armado -> autoverificacion, sin hallazgos y con el texto fijo."""
    from _hlra_helper import mundo_hlra_ok, P
    from agentes import redactor_hlra_documento as hdo, redactor_hlra_fuentes as fh
    import test_redactor_hlra_documento as th
    m = mundo_hlra_ok()
    m.con.execute("DELETE FROM agent_runs")
    m.gampi(decision="modificada", categoria=None, final="4", resultado="requiere_humano", respuestas={"Q1": "sin_dato"})
    r = fh.reunir(m.db, P, {})
    assert r["ok"] is True
    conf = th.conf()
    items = th.items_base(1)
    a = hdo.armar(items, r["paquete"], inventario={}, base=None, meta={"fecha": "Diciembre 2026", "autor": "usuario1", "anio": 2026},
                  confirmaciones=conf, propuesta=th.PROPUESTA)
    c = {"tipo": "HLRA", "documento": a["documento"], "paquete": r["paquete"], "inventario": {}, "base": None, "items": items, "ids": a["ids"],
         "documentos": {}, "confirmaciones": conf}
    assert H.verificar(c) == []
    assert "definida por el responsable de la validación; el árbol de decisión no fue concluyente" in json.dumps(a["documento"], ensure_ascii=False)


# ── correcciones deterministas: se proponen, se aplican, se vuelve a verificar y no queda nada ───────────────────

def _ver(c, doc):
    kw = {k: v for k, v in c.items() if k not in ("tipo", "documento", "reqs")}
    return av.verificar(H.PERFILES[c["tipo"]], doc, **kw)


def _corregir_y_reverificar(c, d):
    hs, fixes = _ver(c, d)
    assert hs and fixes, hs
    d2 = av.aplicar_correcciones(d, list(fixes.values()))
    assert d2 is not d and _ver(c, d2)[0] == [], _ver(c, d2)[0]
    return hs, fixes, d2


def test_hlra_indice_y_nivel_mal_calculados_traen_correccion_y_quedan_limpios():
    for nombre in ("hlra_gamp3", "hlra_gamp4", "hlra_gamp5"):
        c = CASOS[nombre]
        d = copy.deepcopy(c["documento"])
        box = next(s for s in d["secciones"] if s["tipo"] == "box-resultado-rai")
        box["calculo"] = re.sub(r"= \d+", "= 99", box["calculo"])
        box["nivel"] = "BAJO" if box["nivel"] != "BAJO" else "ALTO"
        hs, fixes, d2 = _corregir_y_reverificar(c, d)
        assert ("iro_indice", "box-resultado-rai") in fixes and ("iro_nivel", "box-resultado-rai") in fixes
        assert fixes[("iro_nivel", "box-resultado-rai")]["a"] in ("CRITICO", "ALTO", "MEDIO", "BAJO")


def test_cifra_declarada_mal_trae_la_cifra_real_y_aplicarla_deja_el_documento_limpio():
    c = CASOS["frs_gamp4"]
    d = copy.deepcopy(c["documento"])
    vistos = [(s, t) for s in d["secciones"] for t in __import__("agentes.redactor_base_autoverificar", fromlist=["x"]).generico()._cadenas(s)]
    declaradas = [a for a in H.PERFILES["FRS"].autoverificacion.afirmaciones if a.corregible]
    # tomar una frase real que alguna afirmacion declara y cambiar su primer numero
    for a in declaradas:
        rx = re.compile(a.patron)
        hit = next(((s, t, rx.search(t)) for s, t in vistos if rx.search(t)), None)
        if hit:
            s, t, m = hit
            ini, fin = m.span(1)
            d = reemplazar_en_doc(d, t, t[:ini] + str(int(m.group(1)) + 7) + t[fin:])
            hs, fixes, d2 = _corregir_y_reverificar(c, d)
            assert any(k[0] == a.codigo for k in fixes)
            return
    pytest.fail("ninguna afirmacion corregible tiene frase en el documento")


def test_mencion_a_seccion_con_otro_numero_se_corrige_al_numero_del_titulo_que_dice():
    c = CASOS["frs_gamp4"]
    d = reemplazar_en_doc(c["documento"], "Sección 7", "Sección 6")
    hs, fixes, d2 = _corregir_y_reverificar(c, d)
    assert fixes[("mencion_seccion_otro_titulo", "9 -> 6")]["a"] == "7"
    d = reemplazar_en_doc(c["documento"], "Sección 7", "Sección 40")
    hs, fixes, d2 = _corregir_y_reverificar(c, d)
    assert any(k[0] == "mencion_seccion_inexistente" for k in fixes)


def test_lo_regulatorio_y_lo_sin_calculo_determinista_no_traen_correccion():
    c = CASOS["hlra_gamp4"]
    d = copy.deepcopy(c["documento"])
    next(s for s in d["secciones"] if s["tipo"] == "formula-rai")["factores"][0]["valor"] += 1        # factor distinto de lo confirmado
    d["document"]["gampCategory"] = "GAMP 3 - otra"
    for s in d["secciones"]:
        if s["tipo"] == "tabla-docs-aplicables":
            s["filas"][0]["estado"] = "No aplica"                                                      # estado de documento
    hs, fixes = _ver(c, d)
    cod = {h["codigo"] for h in hs}
    assert {"iro_factores", "gamp_distinto", "estado_documento"} <= cod
    assert not [k for k in fixes if k[0] in ("iro_factores", "gamp_distinto", "estado_documento", "funcion_criticidad", "triada_inseparable")]
    # la frase de la categoria GAMP es regulatoria: no se corrige sola aunque sea una cifra
    d = copy.deepcopy(c["documento"])
    antes = next(t for s in d["secciones"] for t in av.generico()._cadenas(s) if re.search(r"queda categorizado como GAMP \d — ", t))
    d = reemplazar_en_doc(d, antes, re.sub(r"GAMP \d — ", "GAMP 3 — ", antes))
    hs, fixes = _ver(c, d)
    assert "gamp_conclusion" in {h["codigo"] for h in hs} and not [k for k in fixes if k[0] == "gamp_conclusion"]
    # estructura rota: sin correccion inventada
    d = copy.deepcopy(CASOS["frs_gamp4"]["documento"])
    d["secciones"][2]["filas"][0] = d["secciones"][2]["filas"][0][:-1] if d["secciones"][2].get("filas") else None
    hs, fixes = _ver(CASOS["frs_gamp4"], d)
    assert not [k for k in fixes if k[0] in ("tabla_fila_celdas", "id_secuencia", "ref_inexistente", "celda_invalida")]


def test_la_correccion_publica_solo_lleva_cifras_y_palabras_cerradas():
    for nombre, c in CASOS.items():
        d = reemplazar_en_doc(c["documento"], "Sección 7", "Sección 40") if nombre == "frs_gamp4" else c["documento"]
        for k, f in _ver(c, d)[1].items():
            assert re.fullmatch(r"[A-Za-z0-9 ×=.,/\-]{1,40}", f["a"]), (nombre, k)


def test_los_hallazgos_aceptados_se_ven_despues_como_aviso_del_analisis_sin_penalizar():
    ruta = os.path.join(os.path.dirname(os.path.dirname(AQUI)), "analytics-service")
    sys.path.insert(0, ruta)
    from app import motor
    c = CASOS["frs_gamp4"]
    codigo = c["documento"]["document"]["code"]

    def avisos(doc):
        estado, r = motor.responder("POST", "/analyze", {"projectId": "p", "documents": {"FRS": doc, "URS": c["documentos"]["URS"]}})
        assert estado == 200
        return r, [h for h in r["coherenciaPaquete"]["hallazgos"] if h["tipo"] == "autoverificacion_aceptada" and codigo in h["documentos"]]
    base, ninguno = avisos(c["documento"])
    assert ninguno == []
    d = {**copy.deepcopy(c["documento"]), av.CLAVE_ACEPTADOS: [{"codigo": "total_frs", "donde": "3", "fecha": "2026-12-21"},
                                                                  {"codigo": "TEXTO LIBRE", "donde": "x"}, "basura"]}
    r, vistos = avisos(d)
    assert len(vistos) == 1 and vistos[0]["severidad"] == "INFO" and "total_frs" in vistos[0]["mensaje"] and "1 inconsistencia" in vistos[0]["mensaje"]
    assert "TEXTO LIBRE" not in json.dumps(vistos)
    assert r["coherenciaPaquete"].get("score") == base["coherenciaPaquete"].get("score")


# ── 2.1: la conclusion del HLRA no afirma viabilidad ni aptitud ────────────────────────────────────────────────
def test_conclusion_con_juicio_de_viabilidad_es_hallazgo_con_correccion_propuesta():
    import test_redactor_hlra_documento as th
    items = th.items_base(1) + [th.item(23, "conclusion", "El sistema es viable de validar porque sus funciones críticas son verificables.", estado="editado")]
    c = H.caso_hlra(items)
    kw = {k: v for k, v in c.items() if k not in ("tipo", "documento", "reqs")}
    hallazgos_, fixes = av.verificar(H.PERFILES["HLRA"], c["documento"], **kw)
    assert ("conclusion_con_juicio", "CONCLUSION") in {(h["codigo"], h["donde"]) for h in hallazgos_}
    fx = fixes[("conclusion_con_juicio", "CONCLUSION")]
    assert fx["a"] == "conclusion calculada" and fx["aplicar"] == [("texto", "El sistema es viable de validar porque sus funciones críticas son verificables.", fx["aplicar"][0][2])]
    assert fx["aplicar"][0][2].startswith("Las fuentes relevadas describen") and not av_tiene_juicio(fx["aplicar"][0][2])
    corregido = av.aplicar_correcciones(c["documento"], [fx])
    assert not [h for h in H.verificar(c, doc=corregido) if h["codigo"] == "conclusion_con_juicio"]
    limpio = H.caso_hlra(th.items_base(1) + [th.item(23, "conclusion", "El sistema aplica un enfoque proporcional al riesgo y respaldo documentado.")])
    assert "conclusion_con_juicio" not in {h["codigo"] for h in H.verificar(limpio)}


def av_tiene_juicio(t):
    from agentes import redactor_afirmaciones as af
    return af.tiene_juicio(t)


# ── 2.2: terminos que el item agrega y las fuentes que cita no traen ───────────────────────────────────────────
def test_termino_sin_fuente_en_un_item_del_hlra_es_hallazgo_cerrado_con_el_id_del_documento():
    import test_redactor_hlra_documento as th
    base = th.items_base(1)
    ajeno = th.funcion(30, "Importación de resultados")
    ajeno.update(texto="Importación de resultados en formato CSV con escala VSMOW-SLAP", origenes=[{"tipo": "descripcion", "ref": "D"}])
    c = H.caso_hlra(base + [ajeno])
    hs = [h for h in H.verificar(c) if h["codigo"] == "termino_sin_fuente"]
    assert len(hs) == 1 and re.fullmatch(r"FC-\d{2}", hs[0]["donde"]) and "CSV" not in str(hs) and "VSMOW" not in str(hs)
    ok = th.funcion(30, "Importación de resultados")
    ok.update(texto="Importación de resultados de muestras", origenes=[{"tipo": "descripcion", "ref": "D"}])
    assert not [h for h in H.verificar(H.caso_hlra(base + [ok])) if h["codigo"] == "termino_sin_fuente"]
    # el hallazgo se puede aceptar con decision registrada, igual que los demas
    assert "autoverificacion_aceptada" in __import__("agentes.redactor_base_autoverificar", fromlist=["x"]).CLAVE_ACEPTADOS


def test_la_base_de_cada_tipo_se_arma_con_el_texto_de_las_fuentes_que_cita():
    from agentes import redactor_urs_autoverificar as ua
    import test_redactor_urs_documento as tu
    pq = tu.PAQUETE
    ref = next(iter(__import__("agentes.redactor_urs_modelo", fromlist=["x"])._por_ref(pq)))
    it = {"origenes": [{"tipo": "manual", "ref": ref}], "campos": {"urs_origen": []}}
    assert isinstance(ua._base_de_item(it, pq), str) and ua._base_de_item(it, pq).strip()
    assert isinstance(ua._base_de_item({"origenes": [{"tipo": "manual", "ref": "no-existe"}]}, pq), str)     # un origen ilegible no rompe


def test_control_sin_fuente_en_un_item_del_hlra_es_hallazgo_cerrado():
    import test_redactor_hlra_documento as th
    it = th.funcion(31, "Edición de resultados")
    it.update(texto="El sistema impide que el analista edite resultados firmados", origenes=[{"tipo": "descripcion", "ref": "D"}])
    hs = [h for h in H.verificar(H.caso_hlra(th.items_base(1) + [it])) if h["codigo"] == "control_sin_fuente"]
    assert len(hs) == 1 and re.fullmatch(r"FC-\d{2}", hs[0]["donde"])


# ── carencia_sin_marcar (URS) ──────────────────────────────────────────────────────────────────────────────────────
def _urs_con_carencia(marcado, texto="registrar cada alta de muestra con su código"):
    import test_redactor_urs_documento as tu
    from agentes import redactor_urs_documento as udo
    pq = copy.deepcopy(tu.PAQUETE)
    reqs = [tu.rq("r1", texto, origenes=[{"tipo": "manual", "ref": "d1:a"}])]
    reqs[0]["carencia"] = marcado
    r = udo.armar(reqs, pq, inventario=tu.inv(), base=None, meta=tu.META)
    items = [{"id": "r1", "clase": "funcional", "estado": "aceptado", "orden": 1, "texto": texto, "origenes": reqs[0]["origenes"],
              "campos": {"carencia": marcado}}]
    return {"tipo": "URS", "documento": r["documento"], "paquete": pq, "inventario": tu.inv(), "base": None, "items": items, "ids": r["ids"],
            "documentos": {"HLRA": H._hlra_guardado()}, "confirmaciones": {}}


def test_carencia_sin_marcar_es_hallazgo_con_correccion_que_marca_solo_esa_fila(monkeypatch):
    from agentes import redactor_urs_modelo as um
    monkeypatch.setattr(um, "_texto_del_origen", lambda o, p: "El alta de muestra se hace sin registro de código de muestra.")
    c = _urs_con_carencia(False)
    hs, fx = av.verificar(H.PERFILES["URS"], c["documento"], paquete=c["paquete"], inventario=c["inventario"], base=None, items=c["items"],
                          ids=c["ids"], documentos=c["documentos"], confirmaciones={})
    assert [(h["codigo"], h["donde"]) for h in hs if h["codigo"] == "carencia_sin_marcar"] == [("carencia_sin_marcar", "URS-001")]
    f = fx[("carencia_sin_marcar", "URS-001")]
    assert f["a"] == "marcar como carencia"
    corregido = av.aplicar_correcciones(c["documento"], [f])
    assert "Surge de una carencia documentada" in json.dumps(corregido, ensure_ascii=False)
    hs2, _ = av.verificar(H.PERFILES["URS"], corregido, paquete=c["paquete"], inventario=c["inventario"], base=None, items=c["items"],
                          ids=c["ids"], documentos=c["documentos"], confirmaciones={})
    assert "carencia_sin_marcar" not in {h["codigo"] for h in hs2}


def test_carencia_ya_marcada_no_es_hallazgo(monkeypatch):
    from agentes import redactor_urs_modelo as um
    monkeypatch.setattr(um, "_texto_del_origen", lambda o, p: "El alta de muestra se hace sin registro de código de muestra.")
    c = _urs_con_carencia(True)
    hs, _ = av.verificar(H.PERFILES["URS"], c["documento"], paquete=c["paquete"], inventario=c["inventario"], base=None, items=c["items"],
                         ids=c["ids"], documentos=c["documentos"], confirmaciones={})
    assert "carencia_sin_marcar" not in {h["codigo"] for h in hs}


# ── mencion_sin_cita (HLRA): la conclusion y el alcance solo nombran lo que sus origenes respaldan ─────────────────
def _hlra_con_mencion(texto_conclusion, ref_conclusion, clase="conclusion"):
    import test_redactor_hlra_documento as th
    its = th.items_base(1)
    for it in its:
        if it["clase"] == "funcion" and it["texto"] == "Control de acceso":
            it["origenes"] = [{"tipo": "manual", "ref": "d1:i1"}]
        if it["clase"] == "alcance_incluido":
            it["origenes"] = [{"tipo": "manual", "ref": "d1:i1"}]
    c = th.item(30, clase, texto_conclusion, estado="editado")           # la conclusion sin editar la rearma el codigo
    c["origenes"] = [{"tipo": "manual", "ref": ref_conclusion}]
    return H.caso_hlra(its + [c])


def _hallazgos(c):
    return av.verificar(H.PERFILES["HLRA"], c["documento"], paquete=c["paquete"], inventario={}, base=None, items=c["items"], ids=c["ids"],
                        documentos={}, confirmaciones=c["confirmaciones"])


def test_mencion_sin_cita_una_conclusion_que_nombra_una_funcion_que_no_cita_es_hallazgo_con_salida():
    c = _hlra_con_mencion("El sistema ofrece Control de acceso y registro de eventos relevados en las fuentes del análisis.", "d1:i2")
    hs, fx = _hallazgos(c)
    assert [(h["codigo"], h["donde"]) for h in hs if h["codigo"] == "mencion_sin_cita"] == [("mencion_sin_cita", "CONCLUSION")]
    f = fx[("mencion_sin_cita", "CONCLUSION")]
    assert f["a"] == "conclusion calculada"
    corregido = av.aplicar_correcciones(c["documento"], [f])
    assert json.dumps(corregido, ensure_ascii=False).count("Control de acceso y registro de eventos") == 0
    hs2, _ = _hallazgos({**c, "documento": corregido})
    assert "mencion_sin_cita" not in {h["codigo"] for h in hs2}


def test_mencion_con_cita_o_sin_nombre_no_es_hallazgo():
    for texto, ref in (("El sistema ofrece Control de acceso y registro de eventos relevados en las fuentes del análisis.", "d1:i1"),
                       ("El sistema registra muestras y eventos relevados en las fuentes del análisis del sistema.", "d1:i2")):
        hs, _ = _hallazgos(_hlra_con_mencion(texto, ref))
        assert "mencion_sin_cita" not in {h["codigo"] for h in hs}, texto


def test_el_alcance_que_nombra_una_funcion_sin_citarla_tambien_es_hallazgo():
    hs, _ = _hallazgos(_hlra_con_mencion("Incluye el Control de acceso del sistema y sus roles", "d1:i2", clase="alcance_incluido"))
    assert ("mencion_sin_cita", "ALCANCE") in {(h["codigo"], h["donde"]) for h in hs}


def test_sin_conclusion_el_documento_conserva_las_frases_fijas_y_no_deja_huecos():
    import test_redactor_hlra_documento as th
    sec = next(s for s in th.armar(th.items_base(1))["documento"]["secciones"] if s["tipo"] == "caja-conclusion")
    assert len(sec["parrafos"]) == 3 and all(isinstance(p, str) and p.strip() for p in sec["parrafos"])
    assert sec["parrafos"][0].startswith("El sistema ") and "queda categorizado como GAMP" in sec["parrafos"][0]


def test_punto_abierto_cuyas_fuentes_no_comparten_el_tema_es_hallazgo_con_salida_y_el_que_lo_comparte_no(monkeypatch):
    from agentes import redactor_urs_modelo as um
    textos = {"d1:a": "El respaldo se hace cada noche.", "d1:b": "La contraseña vence cada 90 días."}
    monkeypatch.setattr(um, "_texto_del_origen", lambda o, p: textos.get(o["ref"], ""))
    c = _urs_con_carencia(False)
    for refs, esperado in ((("d1:a", "d1:b"), [("punto_sin_tema_comun", "PUNTO-1")]), (("d1:a", "d1:a"), [])):
        punto = {"id": "p1", "clase": "punto_abierto", "estado": "aceptado", "orden": 2, "texto": "Las fuentes difieren sobre la frecuencia del respaldo del sistema",
                 "origenes": [{"tipo": "manual", "ref": r} for r in refs], "campos": {}}
        hs, _ = av.verificar(H.PERFILES["URS"], c["documento"], paquete=c["paquete"], inventario=c["inventario"], base=None, items=c["items"] + [punto],
                             ids=c["ids"], documentos=c["documentos"], confirmaciones={})
        assert [(h["codigo"], h["donde"]) for h in hs if h["codigo"] == "punto_sin_tema_comun"] == esperado


def _hlra_con_brecha(texto):
    import test_redactor_hlra_documento as th
    its = th.items_base(1)
    for it in its:
        if it["clase"] == "brecha":
            it["texto"] = texto
    return H.caso_hlra(its)["documento"]


def test_requisito_que_pide_lo_que_una_brecha_del_hlra_guardado_dice_que_falta_es_carencia_sin_marcar(monkeypatch):
    from agentes import redactor_urs_modelo as um
    monkeypatch.setattr(um, "_texto_del_origen", lambda o, p: "El alta se hace con un formulario del sistema.")
    texto = "registrar cada cambio de configuración del sistema"

    def correr(hlra, marcado=False):
        c = _urs_con_carencia(marcado, texto)
        return av.verificar(H.PERFILES["URS"], c["documento"], paquete=c["paquete"], inventario=c["inventario"], base=None, items=c["items"],
                            ids=c["ids"], documentos={"HLRA": hlra}, confirmaciones={})
    hs, fx = correr(_hlra_con_brecha("El manual no describe un registro de los cambios de configuración del sistema."))
    assert [(h["codigo"], h["donde"]) for h in hs if h["codigo"] == "carencia_sin_marcar"] == [("carencia_sin_marcar", "URS-001")]
    assert fx[("carencia_sin_marcar", "URS-001")]["a"] == "marcar como carencia"
    sin, _ = correr(_hlra_con_brecha("El manual y el procedimiento no coinciden en la frecuencia del respaldo."))
    assert "carencia_sin_marcar" not in {h["codigo"] for h in sin}
    marcado, _ = correr(_hlra_con_brecha("El manual no describe un registro de los cambios de configuración del sistema."), marcado=True)
    assert "carencia_sin_marcar" not in {h["codigo"] for h in marcado}


def test_un_hlra_guardado_con_los_nombres_anteriores_se_sigue_leyendo():
    """La tabla de documentos se reconoce por la sigla: cambiar el nombre de un documento no deja ilegible lo ya guardado."""
    c = CASOS["hlra_gamp4"]
    d = copy.deepcopy(c["documento"])
    viejos = {"RA": "Análisis de Riesgos Operativo", "MTR": "Matriz de Trazabilidad", "RIQ": "Reporte de Decisión IQ",
              "VSR": "Reporte Maestro de Validación"}
    filas_docs = next(s for s in d["secciones"] if s["tipo"] == "tabla-docs-aplicables")["filas"]
    for f in filas_docs:
        sigla = f["documento"].split(" — ")[0]
        if sigla in viejos:
            f["documento"] = f"{sigla} — {viejos[sigla]}"
    assert hallazgos(c, d) == set()
    next(f for f in filas_docs if f["documento"].startswith("RIQ"))["estado"] = "Opcional"
    assert {("estado_documento", "RIQ"), ("triada_inseparable", "RIQ")} <= hallazgos(c, d)
