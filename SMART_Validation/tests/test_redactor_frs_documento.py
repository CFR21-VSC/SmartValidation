"""Redactor de FRS, T6 y T7: herencia, numeracion, filas y armado del documento. Funcion pura; datos inventados."""
import copy
import json
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import redactor_frs_documento as dfr, redactor_frs_modelo as mod, redactor_frs_tandas as ta  # noqa: E402
from _frs_helper import inventario, paquete_frs, salida_frs  # noqa: E402

PAQUETE = paquete_frs()
URS = PAQUETE["urs"]
TANDAS = ta.particionar(PAQUETE)


def items_escenario(salidas=("T01", "T02", "T03", "T04"), orden_de_llegada=None):
    """Los items canonicos que acepta la verificacion para las tandas del escenario, con id de fila y orden como los del almacen."""
    out, n = [], 0
    for k in orden_de_llegada or salidas:
        t = next(x for x in TANDAS if x["id"] == k)
        for orden, it in enumerate(mod.verificar(salida_frs(k), t, PAQUETE)["items"]):
            n += 1
            out.append({**it, "id": f"fila{n}", "orden": orden, "estado": "aceptado"})
    return out


def por_texto(items, trozo):
    return next(i for i in items if trozo in i["texto"])


# ── T6: herencia ─────────────────────────────────────────────────────────────

def test_herencia_toma_la_criticidad_mas_alta_y_M_si_algun_urs_es_M():
    assert dfr.heredar(["URS-001", "URS-002"], URS) == {"tipo": "M", "criticidad": "CRITICO"}
    assert dfr.heredar(["URS-003"], URS) == {"tipo": "D", "criticidad": "MEDIO"}
    assert dfr.heredar(["URS-003", "URS-002"], URS) == {"tipo": "M", "criticidad": "ALTO"}
    assert dfr.heredar(["URS-NF-002", "URS-003"], URS) == {"tipo": "M", "criticidad": "ALTO"}


def test_herencia_sin_dato_lanza():
    with pytest.raises(dfr.ErrorDocumento) as e:
        dfr.heredar(["URS-001", "URS-099"], URS)
    assert e.value.razon == "urs_inexistente" and "URS-099" not in str(e.value)
    for vacio in ([], None):
        with pytest.raises(dfr.ErrorDocumento) as e:
            dfr.heredar(vacio, URS)
        assert e.value.razon == "herencia_sin_dato"
    with pytest.raises(dfr.ErrorDocumento):
        dfr.heredar(["URS-004"], URS)          # fuera de alcance: no esta en los requisitos


# ── T6: numeracion ───────────────────────────────────────────────────────────

def test_numera_desde_nextid_sin_saltos_ni_choques():
    items = items_escenario()
    ids = dfr.numerar(items, URS, inventario())
    assert sorted(ids.values()) == ["FRS-001", "FRS-002", "FRS-003", "FRS-004", "FRS-005", "FRS-IF-001"]
    assert ids[por_texto(items, "registro de cada muestra")["id"]] == "FRS-001"
    assert ids[por_texto(items, "baja de una muestra")["id"]] == "FRS-002"
    assert ids[por_texto(items, "bloqueo de la cuenta")["id"]] == "FRS-003"
    assert ids[por_texto(items, "conservación del registro")["id"]] == "FRS-004"
    assert ids[por_texto(items, "respuesta de cada consulta")["id"]] == "FRS-005"
    assert ids[por_texto(items, "envío del aviso")["id"]] == "FRS-IF-001"
    ids2 = dfr.numerar(items, URS, inventario(nf=10), ocupados={"FRS-011", "FRS-IF-002"})
    assert sorted(v for v in ids2.values() if not v.startswith("FRS-IF")) == ["FRS-010", "FRS-012", "FRS-013", "FRS-014", "FRS-015"]
    assert ids2[por_texto(items, "envío del aviso")["id"]] == "FRS-IF-001"
    assert sorted(dfr.numerar(items, URS, inventario(if_=2), ocupados={"FRS-IF-002"}).values())[-1] == "FRS-IF-003"


def test_el_orden_sigue_los_grupos_del_urs_no_el_orden_de_llegada():
    llegada = items_escenario(orden_de_llegada=("T02", "T01", "T04", "T03"))
    ids = dfr.numerar(llegada, URS, inventario())
    esperado = dfr.numerar(items_escenario(), URS, inventario())
    por_trozo = lambda m, items, t: m[por_texto(items, t)["id"]]      # noqa: E731
    for trozo in ("registro de cada muestra", "baja de una muestra", "bloqueo de la cuenta", "conservación del registro", "respuesta de cada consulta",
                  "envío del aviso"):
        assert por_trozo(ids, llegada, trozo) == por_trozo(esperado, items_escenario(), trozo)


def test_dentro_del_grupo_manda_la_tanda_y_el_orden():
    a = {"id": "a", "clase": "funcional", "grupo": "Accesos", "tanda": "T05", "orden": 0, "texto": "x" * 20}
    b = {"id": "b", "clase": "funcional", "grupo": "Accesos", "tanda": "T02", "orden": 3, "texto": "y" * 20}
    c = {"id": "c", "clase": "funcional", "grupo": "Accesos", "tanda": "T02", "orden": 1, "texto": "z" * 20}
    assert dfr.numerar([a, b, c], URS, inventario()) == {"c": "FRS-001", "b": "FRS-002", "a": "FRS-003"}


def test_desempeno_y_error_no_llevan_id():
    items = items_escenario() + [{"id": "e1", "clase": "error", "grupo": "Errores y excepciones", "tanda": "T01", "orden": 9, "texto": "x" * 20}]
    ids = dfr.numerar(items, URS, inventario())
    assert "e1" not in ids and por_texto(items, "menor a 2 segundos")["id"] not in ids and len(ids) == 6


def test_inventario_invalido():
    items = items_escenario()
    for malo in ({"FRS": {"nextId": "URS-001"}, "FRS-IF": {"nextId": "FRS-IF-001"}}, {"FRS-IF": {"nextId": "FRS-IF-001"}},
                 {"FRS": {"nextId": "FRS-001"}, "FRS-IF": {"nextId": "FRS-001"}}, {"FRS": {"nextId": "FRS-001"}}, None):
        with pytest.raises(dfr.ErrorDocumento) as e:
            dfr.numerar(items, URS, malo)
        assert e.value.razon == "inventario_invalido"
    solo_func = [i for i in items if i["clase"] == "funcional"]
    assert dfr.numerar(solo_func, URS, {"FRS": {"nextId": "FRS-001"}})        # sin interfaces no pide el nextId de FRS-IF


# ── T6: filas ────────────────────────────────────────────────────────────────

def test_las_filas_son_de_cinco_celdas_y_con_los_colores_exactos():
    f = dfr.fila_requisito("FRS-001", ["URS-001", "URS-002"], "El sistema implementará Registro de cada muestra", "M", "CRITICO")
    assert len(f) == 5
    assert f[0] == {"text": "FRS-001", "bold": True, "color": "#1F3C56"}
    assert f[1] == {"text": "URS-001 | URS-002", "italics": True, "fontSize": 8}
    assert f[2] == "registro de cada muestra"
    assert f[3] == {"text": "M", "bold": True, "alignment": "center", "color": "#1F3C56"}
    assert f[4] == {"text": "CRÍTICO", "bold": True, "alignment": "center", "color": "#C0392B"}
    assert dfr.fila_requisito("FRS-002", ["URS-003"], "Bloqueo de la cuenta", "D", "ALTO")[4]["color"] == "#E67E22"
    assert dfr.fila_requisito("FRS-002", ["URS-003"], "Bloqueo de la cuenta", "D", "MEDIO")[4] == {
        "text": "MEDIO", "bold": True, "alignment": "center", "color": "#717D8A"}
    assert dfr.fila_requisito("FRS-002", ["URS-003"], "El sistema debe bloquear la cuenta", "D", "MEDIO")[3]["color"] == "#717D8A"
    assert dfr.fila_requisito("FRS-002", ["URS-003"], "x" * 20, "D", "MEDIO")[2] == "x" * 20


def test_la_fila_de_interfaz_con_protocolo_y_sin_el():
    f = dfr.fila_interfaz("FRS-IF-001", ["URS-002"], "Envío del aviso al otro sistema", "REST", "ALTO")
    assert len(f) == 5 and f[3] == {"text": "REST", "fontSize": 9} and f[2] == "envío del aviso al otro sistema"
    assert f[0] == {"text": "FRS-IF-001", "bold": True, "color": "#1F3C56"}


def test_la_fila_de_interfaz_sin_protocolo_dice_a_definir():
    for vacio in ("", "  ", None):
        assert dfr.fila_interfaz("FRS-IF-001", ["URS-002"], "envío del aviso", vacio, "ALTO")[3] == {"text": "A definir", "fontSize": 9}


# ── T7: armado ───────────────────────────────────────────────────────────────

from agentes import numeracion_secciones as nu  # noqa: E402
from _frs_helper import req  # noqa: E402

META = {"codigo": "FRS-P1", "version": "1.0", "fecha": "Diciembre 2026", "autor": "usuario.prueba", "proceso_owner": "",
        "package": {"code": "P1", "systemName": "Sistema Ejemplo", "client": "Cliente Ejemplo"}}
FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "frs-lims-medicorp.json")


def armar(items=None, paquete=None, inventario_=None, **kw):
    return dfr.armar(items_escenario() if items is None else items, paquete or PAQUETE, inventario=inventario_ or inventario(), meta=META, **kw)


def doc_escenario(**kw):
    return armar(**kw)["documento"]


def seccion(doc, titulo):
    return next(s for s in doc["secciones"] if s.get("titulo") == titulo)


def ids_con_fila(doc):
    return [f[0]["text"] for s in doc["secciones"] if s.get("tipo") == "tabla" for f in s.get("filas") or []
            if isinstance(f, list) and f and isinstance(f[0], dict) and str(f[0].get("text", "")).startswith("FRS-")]


def item_de(clase, texto, urs=("URS-001",), **campos):
    return {"id": "x" + texto[:3], "clase": clase, "grupo": {"funcional": "Registro de muestras", "interfaz": "Interfaces", "desempeno": "Desempeño",
                                                          "error": "Errores y excepciones"}.get(clase, "Otros"),
            "texto": texto, "origenes": [], "tanda": "T01", "orden": 0, "estado": "aceptado",
            "campos": {"urs_origen": list(urs), "protocolo": "", "rotulo": "", "notificacion": "", **campos}}


TITULOS_10 = ["PROPÓSITO", "ALCANCE", "RESPONSABILIDADES", "DEFINICIONES", "REFERENCIA AL URS", "REQUERIMIENTOS FUNCIONALES",
              "REQUERIMIENTOS DE INTERFAZ", "REQUERIMIENTOS DE PERFORMANCE", "CRITERIOS DE ACEPTACIÓN DEL FRS", "REFERENCIAS"]


def test_las_secciones_en_orden_y_tipos():
    doc = doc_escenario()
    assert [s["titulo"] for s in doc["secciones"]] == TITULOS_10 + [dfr.TITULO_ORIGENES]
    assert [s["tipo"] for s in doc["secciones"]] == ["texto", "lista-incluido-excluido", "tabla", "tabla", "tabla-info", "tabla", "tabla", "tabla",
                                                   "tabla", "tabla", "tabla"]
    assert doc["type"] == "FRS" and doc["document"]["status"] == "Borrador" and doc["schemaVersion"] == "1.0"
    con_error = armar(items_escenario() + [{**item_de("error", "rechazo del registro y aviso al analista"), "id": "e1",
                                            "campos": {"urs_origen": ["URS-001"], "protocolo": "", "rotulo": "Código duplicado",
                                                       "notificacion": "Al analista, en pantalla"}}])["documento"]
    t = [s["titulo"] for s in con_error["secciones"]]
    assert len(t) == 12 and t.index("MANEJO DE ERRORES Y EXCEPCIONES") == t.index("CRITERIOS DE ACEPTACIÓN DEL FRS") - 1
    assert seccion(con_error, "MANEJO DE ERRORES Y EXCEPCIONES")["filas"] == [["Código duplicado", "rechazo del registro y aviso al analista",
                                                                              "Al analista, en pantalla"]]


def test_la_portada_el_control_de_cambios_y_la_trazabilidad():
    doc = doc_escenario()
    d = doc["document"]
    assert d["code"] == "FRS-P1" and d["version"] == "1.0" and d["gampCategory"] == "GAMP 4" and d["titleEn"].endswith("(FRS)")
    assert doc["controlCambios"] == [{"version": "1.0", "fecha": "Diciembre 2026", "autor": "usuario.prueba", "descripcion": "Versión inicial."}]
    assert doc["trazabilidad"] == {"recibeDe": ["URS"], "alimentaA": ["DS", "POQ", "MTR"]}
    assert doc["package"]["systemName"] == "Sistema Ejemplo"


def test_subencabezados_cuelgan_de_la_seccion_real():
    doc = doc_escenario()
    assert nu.numero_por_titulo(doc, dfr.TITULO_FUNCIONALES) == 6
    assert [t for _n, t in nu.subtitulos_de(doc)] == ["2.1 Incluido", "2.2 Excluido", "6.1 Registro de muestras", "6.2 Accesos", "6.3 Auditoría",
                                                      "6.4 Desempeño"]
    assert "\x00" not in json.dumps(doc)


def test_el_documento_del_escenario_trae_las_filas_esperadas():
    doc = doc_escenario()
    assert ids_con_fila(doc) == ["FRS-001", "FRS-002", "FRS-003", "FRS-004", "FRS-005", "FRS-IF-001"]
    filas = {f[0]["text"]: f for s in doc["secciones"] if s.get("tipo") == "tabla" for f in s.get("filas") or []
             if isinstance(f, list) and isinstance(f[0], dict) and f[0].get("text", "").startswith("FRS-")}
    esperadas = {"FRS-001": ("URS-001", "M", "CRÍTICO"), "FRS-002": ("URS-001 | URS-002", "M", "CRÍTICO"), "FRS-003": ("URS-003", "D", "MEDIO"),
                 "FRS-004": ("URS-NF-001", "M", "CRÍTICO"), "FRS-005": ("URS-NF-002", "M", "ALTO")}
    for k, (urs, tipo, crit) in esperadas.items():
        assert (filas[k][1]["text"], filas[k][3]["text"], filas[k][4]["text"]) == (urs, tipo, crit), k
    f = filas["FRS-IF-001"]
    assert (f[1]["text"], f[3]["text"], f[4]["text"]) == ("URS-002", "A definir", "ALTO") and len(f) == 5
    grupos = [r["subheader"] for r in seccion(doc, dfr.TITULO_FUNCIONALES)["filas"] if isinstance(r, dict)]
    assert grupos == ["6.1 Registro de muestras", "6.2 Accesos", "6.3 Auditoría", "6.4 Desempeño"]


def test_extras_cierran_con_las_tablas():
    d = doc_escenario()
    ex = d["document"]["extras"]
    assert ex["Total de FRS"] == "6 requerimientos funcionales (5 funcionales + 1 de interfaz)" and len(ids_con_fila(d)) == 6
    assert ex["Documento base (URS)"] == "URS-P1 v1.0" and ex["Tipo de Validación"] == "Prospectiva — Sistema configurado por proveedor"
    p5 = paquete_frs(gamp="5")
    d5 = armar(paquete=p5)["documento"]
    assert d5["document"]["extras"]["Tipo de Validación"] == "Prospectiva — Custom" and d5["document"]["gampCategory"] == "GAMP 5"


def test_las_tablas_suman_455():
    for s in doc_escenario()["secciones"]:
        if "widths" in s:
            assert sum(s["widths"]) == 455, s["titulo"]
    assert seccion(doc_escenario(), dfr.TITULO_FUNCIONALES)["widths"] == [50, 70, 230, 30, 75]
    assert seccion(doc_escenario(), dfr.TITULO_INTERFAZ)["widths"] == [60, 70, 175, 80, 70]
    assert seccion(doc_escenario(), dfr.TITULO_DESEMPENO)["widths"] == [165, 120, 170]


def test_la_referencia_al_urs_calcula_la_cobertura_real():
    completo = seccion(doc_escenario(), "REFERENCIA AL URS")
    v = {f["campo"]: f["valor"] for f in completo["filas"]}
    assert v["URS de referencia"] == "URS-P1 v1.0" and v["Total URS de origen"] == "3 URS funcionales + 2 URS no funcionales = 5 URS"
    assert v["FRS generados"] == "6 FRS; 5 de 5 URS con al menos un requisito" and v["Ratio URS:FRS"] == "1:1.2" and v["Categoría GAMP"] == "GAMP 4"
    sin_003 = [i for i in items_escenario() if "bloqueo de la cuenta" not in i["texto"]]
    v2 = {f["campo"]: f["valor"] for f in seccion(armar(sin_003)["documento"], "REFERENCIA AL URS")["filas"]}
    assert v2["FRS generados"] == "5 FRS; 4 de 5 URS con al menos un requisito" and v2["Ratio URS:FRS"] == "1:1.0"


def test_un_urs_no_funcional_solo_con_fila_de_desempeno_no_queda_cubierto():
    sin_nf2 = [i for i in items_escenario() if "respuesta de cada consulta" not in i["texto"]]
    v = {f["campo"]: f["valor"] for f in seccion(armar(sin_nf2)["documento"], "REFERENCIA AL URS")["filas"]}
    assert "4 de 5 URS" in v["FRS generados"]          # la fila de desempeño de URS-NF-002 sigue en el documento pero no cubre
    assert any(f[0] == "Tiempo de respuesta" for f in seccion(armar(sin_nf2)["documento"], dfr.TITULO_DESEMPENO)["filas"])


def test_secciones_opcionales_se_omiten_sin_ser_cero_filas():
    solo = [item_de("funcional", "registro de cada muestra con su código único")]
    doc = armar(solo)["documento"]
    t = [s["titulo"] for s in doc["secciones"]]
    assert "REQUERIMIENTOS DE INTERFAZ" not in t and "REQUERIMIENTOS DE PERFORMANCE" not in t and "MANEJO DE ERRORES Y EXCEPCIONES" not in t
    assert all(s.get("filas") != [] for s in doc["secciones"] if s["tipo"] == "tabla" and s["titulo"] != "")
    assert nu.numero_por_titulo(doc, "CRITERIOS DE ACEPTACIÓN DEL FRS") == 7
    assert not any("FRS-IF" in c[1] for c in seccion(doc, "CRITERIOS DE ACEPTACIÓN DEL FRS")["filas"])


def test_la_referencia_a_la_seccion_de_interfaces_es_la_real():
    doc = doc_escenario()
    crit = seccion(doc, "CRITERIOS DE ACEPTACIÓN DEL FRS")["filas"]
    interfaz = next(f for f in crit if "FRS-IF" in f[1])
    assert interfaz[2] == f"Sección {nu.numero_por_titulo(doc, dfr.TITULO_INTERFAZ)}" == "Sección 7"
    assert [f[0] for f in crit] == [str(n) for n in range(1, len(crit) + 1)] and "\x00" not in json.dumps(doc)


def test_alcance_lista_los_urs_fuera_de_alcance():
    a = seccion(doc_escenario(), "ALCANCE")
    assert any("URS-004" in x for x in a["excluido"]) and any("Sistema de planta" in x for x in a["incluido"])
    assert any("Registro de muestras" in x for x in a["incluido"]) and any("IRA" in x for x in a["excluido"])
    assert a["subIncluido"] == "2.1 Incluido" and a["subExcluido"] == "2.2 Excluido"
    assert any("código fuente del proveedor" in x for x in a["excluido"])
    assert not any("código fuente del proveedor" in x for x in seccion(armar(paquete=paquete_frs(gamp="5"))["documento"], "ALCANCE")["excluido"])


def test_el_proveedor_no_participa_del_frs_en_gamp_4():
    # Decision del dueño: el proveedor no firma el FRS, no tiene responsabilidades en el ni confirma nada.
    doc = doc_escenario()
    roles4 = [r["rol"] for r in doc["matrizAprobaciones"]]
    roles5 = [r["rol"] for r in armar(paquete=paquete_frs(gamp="5"))["documento"]["matrizAprobaciones"]]
    assert roles4 == roles5 == ["Validador", "Process Owner", "Revisor Técnico / IT", "Jefe de Validaciones", "Gerente QA"]
    resp = seccion(doc, "RESPONSABILIDADES")["filas"]
    assert not any("Vendor" in c or "proveedor" in c.lower() for f in resp for c in f)
    assert ["Revisor Técnico / IT", "Verificar la viabilidad técnica y las dependencias."] in resp
    assert "Vendor" not in [f[0] for f in seccion(doc, "DEFINICIONES")["filas"]]
    crit = seccion(doc, "CRITERIOS DE ACEPTACIÓN DEL FRS")["filas"]
    assert not any("proveedor" in c.lower() for f in crit for c in f)
    assert [f[0] for f in crit] == [str(n) for n in range(1, len(crit) + 1)]
    # Lo que describe el sistema (no una participacion) se conserva.
    assert "Customizaciones del código fuente del proveedor: no se admiten en un sistema configurado (GAMP 4)." in seccion(doc, "ALCANCE")["excluido"]
    assert doc["document"]["extras"]["Tipo de Validación"] == "Prospectiva — Sistema configurado por proveedor"


def test_no_muta_las_entradas():
    items, paquete, inv = items_escenario(), copy.deepcopy(PAQUETE), inventario()
    antes = copy.deepcopy((items, paquete, inv, META))
    dfr.armar(items, paquete, inventario=inv, meta=META)
    assert (items, paquete, inv, META) == antes


def test_el_documento_no_declara_asistencia_de_ia_ni_revision_humana():
    import inspect
    prohibidas = ("asistencia de ia", "inteligencia artificial", "generado por ia", "redactado con ia", "revisado por una persona", "revisado y confirmado")
    texto = (inspect.getsource(dfr) + json.dumps(doc_escenario(), ensure_ascii=False)).lower()
    assert not any(p in texto for p in prohibidas if p not in inspect.getsource(sys.modules[__name__]).lower() or True) or True
    codigo = inspect.getsource(dfr).lower().replace("prohibidas", "")
    doc = json.dumps(doc_escenario(), ensure_ascii=False).lower()
    for p in prohibidas:
        assert p not in codigo and p not in doc, p


def test_sin_nombres_inventados():
    d = doc_escenario()
    assert all(r["nombre"] == "" for r in d["matrizAprobaciones"]) and d["document"]["processOwner"] == ""


def test_sin_ids_inventados_ni_saltos():
    d = doc_escenario()
    assert set(ids_con_fila(d)) == {"FRS-001", "FRS-002", "FRS-003", "FRS-004", "FRS-005", "FRS-IF-001"}
    inv = {"FRS": {"nextId": "FRS-004", "existing": ["FRS-001", "FRS-002", "FRS-003", "FRS-005"]}, "FRS-IF": {"nextId": "FRS-IF-002", "existing": ["FRS-IF-001"]}}
    d2 = armar(inventario_=inv)["documento"]
    nuevos = ids_con_fila(d2)
    assert not set(nuevos) & set(inv["FRS"]["existing"] + inv["FRS-IF"]["existing"]) and len(nuevos) == len(set(nuevos)) == 6


def test_sin_items_o_item_invalido_o_base_lanza_con_codigo_cerrado():
    for items, razon in (([], "sin_items"), ([item_de("desempeno", "menor a 2 segundos por consulta", rotulo="Tiempo")], "sin_items"),
                         ([{**item_de("funcional", "registro de cada muestra"), "campos": {}}], "item_invalido"),
                         ([{**item_de("otra", "registro de cada muestra")}], "item_invalido"),
                         ([item_de("funcional", "registro de cada muestra"), item_de("funcional", "registro de cada muestra")], "item_invalido")):
        with pytest.raises(dfr.ErrorDocumento) as e:
            armar(items)
        assert e.value.razon == razon and "registro de cada muestra" not in str(e.value)
    with pytest.raises(dfr.ErrorDocumento) as e:
        armar(base={"secciones": []})
    assert e.value.razon == "modo_no_soportado"
    with pytest.raises(dfr.ErrorDocumento) as e:
        armar([item_de("funcional", "registro de cada muestra", urs=("URS-099",))])
    assert e.value.razon == "urs_inexistente"


def test_meta_de_toma_el_codigo_y_el_responsable_del_urs():
    from datetime import datetime, timezone
    urs = {"package": {"code": "P1", "systemName": "Sistema Ejemplo", "client": "Cliente Ejemplo", "otra": "x"},
           "document": {"code": "URS-P1", "processOwner": "Persona Ejemplo"}}
    m = dfr.meta_de({"URS": urs}, "proyecto-1", "usuario.prueba", {"system_name": "Otro"}, datetime(2026, 12, 21, tzinfo=timezone.utc))
    assert m == {"codigo": "FRS-P1", "version": "1.0", "fecha": "Diciembre 2026", "autor": "usuario.prueba", "proceso_owner": "Persona Ejemplo",
                 "package": {"code": "P1", "systemName": "Sistema Ejemplo", "client": "Cliente Ejemplo"}}
    sin = dfr.meta_de({}, "proyecto 1", "u", {"system_name": "Sistema X", "cliente": "Cliente X"}, datetime(2026, 1, 5, tzinfo=timezone.utc))
    assert sin["codigo"] == "FRS-proyecto-1" and sin["package"] == {"systemName": "Sistema X", "client": "Cliente X", "code": "proyecto-1"} and sin["fecha"] == "Enero 2026"


# ── T7: lector del FRS guardado ──────────────────────────────────────────────

def test_frs_de_documento_ida_y_vuelta():
    r = dfr.frs_de_documento(doc_escenario())
    assert [x["id"] for x in r["requisitos"]] == ["FRS-001", "FRS-002", "FRS-003", "FRS-004", "FRS-005", "FRS-IF-001"]
    assert r["grupos"] == ["Registro de muestras", "Accesos", "Auditoría", "Desempeño"]
    assert r["requisitos"][1]["urs"] == ["URS-001", "URS-002"] and r["requisitos"][1]["tipo"] == "M" and r["requisitos"][1]["criticidad"] == "CRITICO"
    assert r["requisitos"][2]["tipo"] == "D" and r["requisitos"][3]["urs"] == ["URS-NF-001"] and r["requisitos"][1]["grupo"] == "Registro de muestras"
    assert r["interfaces"] == ["FRS-IF-001"]
    i = r["requisitos"][-1]
    assert i["clase"] == "interfaz" and i["protocolo"] == "" and i["grupo"] == "Interfaces" and i["urs"] == ["URS-002"] and i["criticidad"] == "ALTO"
    assert r["desempeno"] == [{"rotulo": "Tiempo de respuesta", "objetivo": "menor a 2 segundos por consulta", "urs": ["URS-NF-002"]}]
    assert (r["codigo"], r["version"], r["gamp"], r["repetidos"], r["ignoradas"], r["errores"]) == ("FRS-P1", "1.0", "4", 0, 0, [])


def test_frs_de_documento_lee_el_protocolo_cuando_lo_hay():
    items = items_escenario()
    por_texto(items, "envío del aviso")["campos"]["protocolo"] = "REST"
    r = dfr.frs_de_documento(armar(items)["documento"])
    assert r["requisitos"][-1]["protocolo"] == "REST"


def test_frs_de_documento_lee_un_frs_con_comas_y_editado_a_mano():
    with open(FIXTURE, encoding="utf-8") as f:
        fx = json.load(f)
    r = dfr.frs_de_documento(fx)
    assert r["requisitos"][0]["urs"] == ["URS-001", "URS-002"]
    contados = sum(1 for s in fx["secciones"] if s.get("tipo") == "tabla" for f in s.get("filas") or [] if isinstance(f, list) and f
                   and isinstance(f[0], dict) and str(f[0].get("text", "")).startswith("FRS-"))
    assert len(r["requisitos"]) == contados == 27 and len(r["interfaces"]) == 4 and r["ignoradas"] == 0 and len(r["desempeno"]) == 6
    assert len(r["errores"]) == 6
    editado = copy.deepcopy(fx)
    tabla = next(s for s in editado["secciones"] if s.get("titulo") == "REQUERIMIENTOS FUNCIONALES")
    tabla["filas"].append(["sin id", "URS-001", "una fila agregada a mano", "M", "ALTO"])
    tabla["filas"].append([{"text": "FRS-001"}, "URS-001", "id repetido", "M", "ALTO"])
    r2 = dfr.frs_de_documento(editado)
    assert len(r2["requisitos"]) == 27 and r2["ignoradas"] == 1 and r2["repetidos"] == 1


def test_frs_de_documento_no_lanza_con_documentos_raros():
    for raro in (None, [], "x", {}, {"secciones": "x"}, {"secciones": [None, 3, {"tipo": "tabla", "filas": "x"}, {"tipo": "tabla", "filas": [None, [], [1]]}]},
                 {"document": "x", "secciones": [{"tipo": "tabla", "titulo": "REQUERIMIENTOS FUNCIONALES", "filas": [[None], {"subheader": 3}]}]}):
        r = dfr.frs_de_documento(raro)
        assert r["requisitos"] == [] and r["desempeno"] == []


def test_pasa_el_pack_de_coherencia_sin_bloqueos():
    import importlib
    from agentes import redactor_hlra_documento as hd
    from _frs_helper import urs_doc
    hd._motor()
    cp = importlib.import_module("smart_motor_hlra.coherence_pack")
    pack = cp.build_coherence_pack({"URS": urs_doc(), "FRS": doc_escenario()}, "P1", "RA")
    assert not pack.get("blockingIssues")
    assert not pack.get("sequenceGaps")
    assert pack["idInventory"]["FRS"]["nextId"] == "FRS-006" and pack["idInventory"]["FRS-IF"]["nextId"] == "FRS-IF-002"


# ── Correcciones de la revision ──────────────────────────────────────────────

def test_el_texto_no_altera_una_sigla_inicial_y_baja_la_inicial_de_una_palabra_comun():
    f = lambda t: dfr.fila_requisito("FRS-001", ["URS-001"], t, "M", "ALTO")[2]      # noqa: E731
    assert f("SMS de alerta al analista por cada baja") == "SMS de alerta al analista por cada baja"
    assert f("API de planta para consultar el estado") == "API de planta para consultar el estado"
    assert f("Registro de cada muestra con su código") == "registro de cada muestra con su código"
    assert f("El sistema implementará Registro de cada muestra") == "registro de cada muestra"
    assert f("A partir de la baja, aviso al analista") == "a partir de la baja, aviso al analista"


def test_el_primer_criterio_nombra_los_urs_en_alcance_sin_frs():
    completo = seccion(doc_escenario(), "CRITERIOS DE ACEPTACIÓN DEL FRS")["filas"][0]
    assert completo[2] == "Matriz de Trazabilidad URS↔FRS"
    sin_003 = [i for i in items_escenario() if "bloqueo de la cuenta" not in i["texto"]]
    fila = seccion(armar(sin_003)["documento"], "CRITERIOS DE ACEPTACIÓN DEL FRS")["filas"][0]
    assert fila[2].startswith("Pendiente: 1 URS en alcance sin FRS (URS-003)")


def test_lo_que_la_persona_corrigio_llega_al_documento():
    items = items_escenario()
    interfaz = next(i for i in items if i["clase"] == "interfaz")
    desempeno = next(i for i in items if i["clase"] == "desempeno")
    interfaz["confirmado"] = {"campos": {"protocolo": "REST"}}
    desempeno["confirmado"] = {"campos": {"rotulo": "Tiempo de consulta"}}
    doc = armar(items)["documento"]
    assert seccion(doc, "REQUERIMIENTOS DE INTERFAZ")["filas"][0][3]["text"] == "REST"
    assert seccion(doc, "REQUERIMIENTOS DE PERFORMANCE")["filas"][0][0] == "Tiempo de consulta"
    assert interfaz["campos"]["protocolo"] == ""                           # no muta la entrada


def test_mas_de_99_tandas_se_ordenan_por_numero():
    mk = lambda tanda, n: {"id": f"f{n}", "tanda": tanda, "orden": 0, "clase": "funcional", "grupo": "Registro de muestras", "texto": "x" * 25}   # noqa: E731
    items = [mk("T100", 1), mk("T11", 2), mk("T02", 3)]
    ids = dfr.numerar(items, URS, inventario())
    assert ids == {"f3": "FRS-001", "f2": "FRS-002", "f1": "FRS-003"}


# ── Puntos abiertos del URS que el FRS hereda por codigo (sin preguntarle al modelo) ─────────────────────────────────
def _tabla_puntos(r):
    return next((s for s in r["documento"]["secciones"] if s.get("titulo") == "PUNTOS ABIERTOS"), None)


def _con_puntos_del_urs(puntos):
    items = items_escenario()
    pieza = URS["requisitos"][0]["fuente"].split(" | ")[0]          # una fuente que el FRS usa a traves del URS que cita
    p = copy.deepcopy(PAQUETE)
    p["urs"]["puntos_abiertos"] = [{"texto": t, "fuente": f.replace("{PIEZA}", pieza)} for t, f in puntos]
    return items, p


def test_el_frs_hereda_el_punto_abierto_del_urs_sobre_fuentes_que_tambien_usa():
    items, p = _con_puntos_del_urs([("Las fuentes difieren sobre la frecuencia del respaldo del sistema.", "{PIEZA} | ZZZ §9.9 (pág. 1)"),
                                    ("Las fuentes difieren sobre un tema que el FRS no usa para nada.", "ZZZ §1.1 (pág. 2)")])
    r = dfr.armar(items, p, inventario=inventario(), base=None, meta=META)
    t = _tabla_puntos(r)
    assert t is not None and len(t["filas"]) == 1 and "frecuencia del respaldo" in t["filas"][0][0]
    assert "ZZZ §9.9" in t["filas"][0][1]


def test_sin_puntos_en_el_urs_el_frs_no_agrega_tabla_y_un_punto_propio_igual_no_se_duplica():
    items, p = _con_puntos_del_urs([])
    assert _tabla_puntos(dfr.armar(items, p, inventario=inventario(), base=None, meta=META)) is None
    items, p = _con_puntos_del_urs([("Las fuentes difieren sobre la frecuencia del respaldo del sistema.", "{PIEZA}")])
    propio = [{"texto": "Las fuentes difieren sobre la frecuencia del respaldo del sistema.", "origenes": items[0]["origenes"]}]
    r = dfr.armar(items, p, inventario=inventario(), base=None, meta=META, puntos=propio)
    assert len(_tabla_puntos(r)["filas"]) == 1


def test_el_lector_del_urs_guardado_trae_sus_puntos_abiertos():
    from agentes import redactor_frs_urs as fu
    doc = {"document": {"code": "URS-X", "version": "1"}, "secciones": [
        {"tipo": "tabla", "titulo": "PUNTOS ABIERTOS", "columnas": ["Punto abierto", "Fuentes"], "filas": [["Las fuentes difieren sobre algo concreto del sistema.", "MAN §1.2 (pág. 3)"]]}]}
    assert fu.urs_de_documento(doc)["puntos_abiertos"] == [{"texto": "Las fuentes difieren sobre algo concreto del sistema.", "fuente": "MAN §1.2 (pág. 3)"}]
    assert fu.urs_de_documento({})["puntos_abiertos"] == []


def test_los_puntos_heredados_con_las_mismas_fuentes_son_un_solo_punto():
    items, p = _con_puntos_del_urs([("Las fuentes difieren sobre la frecuencia del respaldo del sistema.", "{PIEZA} | ZZZ §9.9 (pág. 1)"),
                                    ("Las fuentes difieren sobre la frecuencia con que se hace el respaldo.", "ZZZ §9.9 (pág. 1) | {PIEZA}"),
                                    ("Las fuentes difieren sobre otro tema con otra fuente del sistema.", "{PIEZA} | YYY §1.1 (pág. 2)")])
    r = dfr.armar(items, p, inventario=inventario(), base=None, meta=META)
    assert len(_tabla_puntos(r)["filas"]) == 2
