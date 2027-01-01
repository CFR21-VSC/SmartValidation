"""IRA: fuentes (ficha) y armado del documento por codigo. Componentes, nombres y sistema inventados. SQLite en memoria para las fuentes."""
import copy
import json
import os
import re
import sys
import tempfile

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)
from agentes import redactor_base_autoverificar as ab, redactor_ira_documento as di, redactor_ira_fuentes as fi  # noqa: E402
from agentes import redactor_ira_reglas as rg  # noqa: E402


def comp(codigo, tipo, nombre, datos="no", detiene="no", redundancia="no", deteccion="no_se_nota", **cambios):
    categoria = {"SW": "software", "INF": "infraestructura", "SEC": "seguridad"}[codigo.split("-")[1]]
    c = {"codigo": codigo, "categoria": categoria, "tipo": tipo, "nombre": nombre, "version": "", "ubicacion": "", "a_cargo": "cliente",
         "guarda_datos_gxp": datos, "detiene_proceso": detiene, "redundancia": redundancia, "deteccion_falla": deteccion}
    c.update(cambios)
    return c


def componentes():
    return [comp("COMP-SW-01", "aplicacion", "Aplicación de ejemplo", datos="si", version="2.4", ubicacion="Sala de equipos"),
            comp("COMP-SW-02", "otro", "Conector de ejemplo", detiene="si", deteccion="revision_periodica", a_cargo="proveedor"),
            comp("COMP-INF-01", "base_de_datos", "Base de datos de ejemplo", datos="si", redundancia="si", deteccion="aviso_automatico"),
            comp("COMP-INF-02", "servidor", "Servidor de ejemplo", detiene="si", redundancia="si", deteccion="aviso_automatico"),
            comp("COMP-INF-03", "energia", "Unidad de energía de ejemplo", a_cargo="tercero"),
            comp("COMP-SEC-01", "certificado", "Certificado de ejemplo", detiene="si", deteccion="revision_periodica"),
            comp("COMP-SEC-02", "cortafuegos", "Cortafuegos de ejemplo", deteccion="aviso_automatico"),
            comp("COMP-SEC-03", "directorio_de_usuarios", "Directorio de ejemplo", datos="si")]


def paquete(comps=None, restauracion="no", **cambios):
    p = {"sistema": {"nombre": "Sistema de ejemplo", "version": "2.4", "cliente": "Cliente de ejemplo", "codigo_sistema": "EJ-001",
                     "codigo": "IRA-EJ-001", "dueno_proceso": "Persona de ejemplo"},
         "gamp": "4", "restauracion": restauracion, "ficha_rev": 3,
         "componentes": componentes() if comps is None else comps,
         "documentos": ["URS", "RA"], "referencias": [["URS-EJ-001 v1.0", "Especificación de Requerimientos de Usuario"]]}
    p.update(cambios)
    return p


META = {"codigo": "IRA-EJ-001", "version": "1.0", "fecha": "Enero 2027", "autor": "autora de ejemplo", "proceso_owner": "Persona de ejemplo",
        "package": {"code": "EJ-001", "systemName": "Sistema de ejemplo"}}


def armar(p=None, **kw):
    kw.setdefault("meta", META)
    return di.armar(paquete() if p is None else p, **kw)["documento"]


def sec(doc, tipo=None, titulo=None):
    return next(s for s in doc["secciones"] if (tipo is None or s["tipo"] == tipo) and (titulo is None or s.get("titulo") == titulo))


def filas_matriz(doc):
    return [f for f in sec(doc, "tabla-componentes-ira")["filas"] if "id" in f]


def test_una_fila_por_componente_agrupadas():
    desordenados = list(reversed(componentes()))
    doc = armar(paquete(desordenados))
    filas = sec(doc, "tabla-componentes-ira")["filas"]
    ids = [f.get("id") or f["subheader"] for f in filas]
    assert ids == ["3.1 Software", "COMP-SW-01", "COMP-SW-02", "3.2 Infraestructura", "COMP-INF-01", "COMP-INF-02", "COMP-INF-03",
                   "3.3 Seguridad", "COMP-SEC-01", "COMP-SEC-02", "COMP-SEC-03"]
    base = filas_matriz(doc)[2]
    assert (base["S"], base["P"], base["D"], base["Pres"], base["Dres"]) == (5, 2, 3, 1, 1)
    assert base["motivoS"] == "Guarda datos GxP y la restauración del respaldo no está probada."
    assert base["tipo"] == "Base de datos" and base["componente"] == "Base de datos de ejemplo" and base["tcIq"] == "—"
    t = rg.catalogo()["tipos"]["base_de_datos"]
    assert t["modo_de_falla"] in base["descripcion"] and t["efecto"] in base["descripcion"]
    assert "Versión: —" in base["descripcion"] and "Ubicación: —" in base["descripcion"] and "A cargo de: Cliente" in base["descripcion"]
    assert "Versión: 2.4" in filas_matriz(doc)[0]["descripcion"] and "Sala de equipos" in filas_matriz(doc)[0]["descripcion"]
    solo_seguridad = armar(paquete([componentes()[-1]]))
    assert [f.get("id") or f["subheader"] for f in sec(solo_seguridad, "tabla-componentes-ira")["filas"]] == ["3.1 Seguridad", "COMP-SEC-03"]


def test_secciones_y_portada():
    doc = armar()
    assert [s["tipo"] for s in doc["secciones"]] == ["texto", "escalas-ira", "tabla-componentes-ira", "tabla", "tabla-alcance-piq",
                                                     "caja-conclusion", "tabla"]
    d = doc["document"]
    assert doc["type"] == "IRA" and d["escalaRiesgo"] == "v2" and d["status"] == "Borrador" and d["gampCategory"] == "GAMP 4"
    assert d["code"] == "IRA-EJ-001" and d["titleEs"] == "ANÁLISIS DE RIESGOS DE INFRAESTRUCTURA" and d["titleEn"].endswith("(IRA)")
    assert d["extras"]["Componentes evaluados"] == "8 (2 Software / 3 Infraestructura / 3 Seguridad)"
    assert doc["reglas"] == {"catalogo": "R-IRA-CAT-0.1", "huella": rg.huella_catalogo(), "fichaRev": 3}
    assert doc["trazabilidad"] == {"recibeDe": ["URS", "RA"], "alimentaA": ["PIQ", "MTR"]}
    esc = sec(doc, "escalas-ira")
    assert [e["valor"] for e in esc["escalaS"]] == [2, 3, 4, 5] and [e["valor"] for e in esc["escalaP"]] == [1, 2, 3]
    assert [e["valor"] for e in esc["escalaD"]] == [1, 2, 3]
    assert [(n["rango"], n["nivel"]) for n in esc["niveles"]] == [("1-8", "BAJO"), ("9-18", "MEDIO"), ("20-45", "ALTO")]
    refs = [f[0] for f in doc["secciones"][-1]["filas"]]
    assert refs[:2] == ["Ficha del sistema, revisión 3", "URS-EJ-001 v1.0"]
    assert ab.generico().verificar_documento(doc) == []


def test_alcance_del_iq_trae_todos_con_su_evidencia():
    doc = armar()
    filas = sec(doc, "tabla-alcance-piq")["filas"]
    assert [f["compId"] for f in filas] == [f["id"] for f in filas_matriz(doc)]
    cat = rg.catalogo()["tipos"]
    por = {f["compId"]: f for f in filas}
    base = por["COMP-INF-01"]                   # ALTO, con redundancia y aviso: todos los niveles mas las dos evidencias del residual
    t = cat["base_de_datos"]
    esperado = t["evidencia"]["basica"] + t["evidencia"]["estandar"] + t["evidencia"]["exhaustiva"] + [t["evidencia_redundancia"],
                                                                                                     t["evidencia_deteccion"]]
    assert base["verificacion"].split("\n") == ["Verificación Exhaustiva"] + ["• " + e for e in esperado]
    assert base["ira"] == 30 and base["tcIq"] == "—" and base["criterio"] == rg.catalogo()["textos"]["criterio_evidencia"]
    energia = por["COMP-INF-03"]                # BAJO, sin controles: solo la basica
    assert energia["verificacion"].split("\n") == ["Verificación Básica", "• " + cat["energia"]["evidencia"]["basica"][0]]
    # la redundancia solo se pide demostrar si baja el residual: con P inicial 1 no lo baja
    doc2 = armar(paquete([comp("COMP-INF-01", "energia", "E", redundancia="si")]))
    assert cat["energia"]["evidencia_redundancia"] not in sec(doc2, "tabla-alcance-piq")["filas"][0]["verificacion"]


def test_mismo_paquete_mismo_documento():
    p = paquete()
    original = copy.deepcopy(p)
    assert json.dumps(armar(p), sort_keys=True) == json.dumps(armar(copy.deepcopy(p)), sort_keys=True)
    assert p == original


def test_resumen_cuenta_bien():
    tabla = sec(armar(), "tabla", "RESUMEN DE RESULTADOS")
    plano = [[c["text"] if isinstance(c, dict) else c for c in f] for f in tabla["filas"]]
    #                 total  RI: alto medio bajo  RR: alto medio bajo
    assert plano == [["Software", "2", "1", "1", "0", "1", "1", "0"],
                     ["Infraestructura", "3", "1", "1", "1", "0", "1", "2"],
                     ["Seguridad", "3", "1", "1", "1", "0", "2", "1"],
                     ["TOTAL", "8", "3", "3", "2", "1", "4", "3"]]
    assert len(tabla["widths"]) == len(tabla["columnas"]) == 8


def test_grupos_de_aceptacion_singular_y_plural():
    p = sec(armar(), "caja-conclusion")["parrafos"]
    assert p[0] == rg.catalogo()["textos"]["criterio_aceptacion"]
    assert p[1] == "Componentes evaluados: 8. Riesgo inicial, sin controles: ALTO 3, MEDIO 3, BAJO 2."
    assert p[2] == "3 de los 8 componentes se aceptan con riesgo residual BAJO: COMP-INF-02, COMP-INF-03, COMP-SEC-02."
    assert p[3] == ("4 de los 8 componentes quedan en riesgo residual MEDIO y se aceptan cuando su verificación se cumpla en el IQ: "
                    "COMP-SW-02, COMP-INF-01, COMP-SEC-01, COMP-SEC-03.")
    assert p[4] == ("1 de los 8 componentes queda en riesgo residual ALTO y no se acepta: requiere un control (redundancia, monitoreo o "
                    "prueba de restauración) o rediseñar: COMP-SW-01.")
    assert len(p) == 5
    uno = sec(armar(paquete([componentes()[4]])), "caja-conclusion")["parrafos"]
    assert uno[2:] == ["El único componente evaluado se acepta con riesgo residual BAJO: COMP-INF-03."]


def test_sin_leyendas():
    from test_redactor_ira_catalogo import LEYENDAS, cadenas
    for doc in (armar(), armar(paquete(restauracion="si"))):
        for t in cadenas(doc):
            assert not LEYENDAS.search(t), t


def test_actualizar_conserva_portada_y_aprobaciones():
    base = armar(meta={**META, "version": "2.0", "codigo": "IRA-VIEJO", "fecha": "Marzo 2026", "proceso_owner": "Otra persona"})
    base["matrizAprobaciones"][0].update(nombre="Nombre de ejemplo", iniciales="NE", fecha="01/03/2026")
    base["controlCambios"].append({"version": "2.0", "fecha": "Marzo 2026", "autor": "alguien", "descripcion": "Revisión."})
    base["autoverificacion_aceptada"] = [{"codigo": "texto_basura", "donde": "3"}]
    copia = copy.deepcopy(base)
    nuevo = armar(paquete(componentes()[:2]), base=base, meta={**META, "version": "9.9", "codigo": "IRA-OTRO"})
    assert base == copia
    for clave in ("code", "version", "issueDate", "processOwner"):
        assert nuevo["document"][clave] == base["document"][clave], clave
    assert nuevo["package"] == base["package"]
    assert nuevo["matrizAprobaciones"] == base["matrizAprobaciones"] and nuevo["controlCambios"] == base["controlCambios"]
    assert len(filas_matriz(nuevo)) == 2 and nuevo["document"]["extras"]["Componentes evaluados"].startswith("2 (")
    assert "autoverificacion_aceptada" not in nuevo


def test_texto_libre_va_saneado_y_los_errores_no_lo_repiten():
    libre = "Nombre {raro} <b>secreto</b>"
    doc = armar(paquete([comp("COMP-SW-01", "otro", libre)], nombre_ignorado=1))
    assert filas_matriz(doc)[0]["componente"] == libre
    for malo in ([], [comp("COMP-SW-01", "otro", libre), comp("COMP-SW-01", "otro", libre)], [comp("COMP-SW-01", "inexistente", libre)]):
        with pytest.raises(di.ErrorDocumento) as e:
            armar(paquete(malo))
        assert "secreto" not in str(e.value)


def test_meta_de():
    import datetime
    docs = {"URS": {"document": {"code": "URS-EJ-9", "processOwner": "Dueña de ejemplo"}, "package": {"systemName": "Sistema de ejemplo"}}}
    m = di.meta_de(docs, "proj_interno", "usuaria", {"system_name": "Sistema de ejemplo"}, datetime.datetime(2027, 1, 5))
    assert (m["codigo"], m["version"], m["fecha"], m["autor"], m["proceso_owner"]) == ("IRA-EJ-9", "1.0", "Enero 2027", "usuaria",
                                                                                     "Dueña de ejemplo")
    m = di.meta_de({}, "proj_interno", "usuaria", None, datetime.datetime(2027, 1, 5))
    assert m["codigo"] == "IRA"


# ── fuentes ──────────────────────────────────────────────────────────────────

def _mundo_con_ficha(comps, restauracion="si"):
    from _hlra_helper import P, mundo_hlra_ok
    from ficha import almacen, esquema
    m = mundo_hlra_ok()
    f = esquema.ficha_vacia()
    for area, clave, valor in (("respaldo", "restauracion_probada", restauracion), ("identificacion", "codigo_sistema", "EJ-001"),
                               ("identificacion", "version_sistema", "2.4"), ("responsables", "dueno_proceso", "Persona de ejemplo")):
        f["areas"][area][clave] = {"valor": valor, "origen": esquema.origen("declarado")}
    f["listas"]["componentes"] = [{"id": f"r{k}", "datos": d, "origen": esquema.origen("declarado")} for k, d in enumerate(comps)]
    actual = almacen.leer_actual(m.db, P)
    rev = actual["rev"] if actual else 0
    assert almacen.guardar(m.db, P, rev, f, motivo=None, autor="adm", campos_cambiados=[]) == rev + 1
    return m, P, rev + 1


def test_reunir_arma_el_paquete_desde_la_ficha():
    sucio = comp("COMP-SW-01", "otro", "  Nombre   con espacios  ", version=None, ubicacion=None)
    m, pid, rev = _mundo_con_ficha([sucio])
    r = fi.reunir(m.db, pid, {"URS": {"document": {"code": "URS-EJ-1", "version": "1.0"}}})
    assert r["ok"] is True and r["faltantes"] == [] and r["avisos"] == []
    p = r["paquete"]
    assert p["gamp"] == "4" and p["restauracion"] == "si" and p["ficha_rev"] == rev
    assert p["sistema"]["nombre"] == "Sistema Ejemplo" and p["sistema"]["codigo"] == "IRA-EJ-001" and p["sistema"]["version"] == "2.4"
    assert p["componentes"][0]["nombre"] == "Nombre con espacios" and p["componentes"][0]["version"] == ""
    assert p["documentos"] == ["URS"] and p["referencias"] == [["URS-EJ-1 v1.0", "Especificación de Requerimientos de Usuario"]]
    assert ab.generico().verificar_documento(armar(p, meta=None)) == []


def test_reunir_con_faltantes_no_da_paquete():
    m, pid, _rev = _mundo_con_ficha([comp("COMP-SW-01", "otro", "X", redundancia="no_se")])
    m.con.execute("UPDATE projects SET gamp_category = NULL, gamp_origen = NULL WHERE id = ?", (pid,))
    r = fi.reunir(m.db, pid, {})
    assert r["ok"] is False and r["paquete"] is None
    assert r["faltantes"] == [{"id": "sistema", "campo": "categoria_gamp", "motivo": "sin_responder"},
                              {"id": "COMP-SW-01", "campo": "redundancia", "motivo": "no_se"}]


# ── para la prueba de Node (tests/ui/ira-generado.test.cjs, T7) ───────────────

def escribir_generado(ruta):
    """Dos IRA armados y su sello: «ira» (restauracion sin probar: S 5, 3 y 2, los tres grupos) e «ira_probada» (S 4, 3 y 2)."""
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump({"ira": armar(), "ira_probada": armar(paquete(restauracion="si"))}, f, ensure_ascii=False)
    import _sello_generado
    _sello_generado.escribir(ruta)


def test_escribe_el_json_para_la_prueba_de_javascript():
    ruta = os.environ.get("SV_IRA_JSON") or os.path.join(tempfile.gettempdir(), "sv_ira_generado.json")
    escribir_generado(ruta)
    with open(ruta, encoding="utf-8") as f:
        d = json.load(f)
    assert {r["S"] for r in filas_matriz(d["ira"]) + filas_matriz(d["ira_probada"])} == {2, 3, 4, 5}
    assert re.search(r"COMP-SEC-\d{2}", json.dumps(d))
