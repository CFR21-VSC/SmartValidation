"""Redactor de URS, T1: lectura de fuentes y precondiciones. Funcion pura sobre datos leidos.

SQLite en memoria con filas dict (DbDict). Todo el texto es inventado."""
import json
import os
import sqlite3
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import (lector_documentos as ldocs, lector_levantamientos as lv, mapeador_almacen as alm,  # noqa: E402
                     mapeador_modelo as mm, redactor_urs_fuentes as fu)
from ficha import almacen as ficha_almacen  # noqa: E402
from test_agentes_filas_dict import COLUMNAS_NUEVAS, DbDict  # noqa: E402

P = "P1"
DOC_MAN, DOC_SOP = "a" * 32, "b" * 32


def hlra_minimo():
    return {"secciones": [
        {"tipo": "texto", "titulo": "PROPÓSITO"},
        {"tipo": "tabla", "titulo": "FUNCIONES CRÍTICAS GxP", "columnas": ["Función", "Impacto GxP", "Criticidad", "Verif. OQ"],
         "filas": [["Control de acceso", "Evita usos no autorizados", "Crítica", "Sí"],
                   ["Registro de muestras", "Trazabilidad de la muestra", {"text": "Alta"}, "Sí"],
                   ["Reportes", "Informativo", "Baja", "No"]]},
        {"tipo": "tarjeta-gap", "id": "GAP-001", "titulo": "Sin doble factor", "severidad": "MENOR", "norma": "Norma ejemplo Punto 12"},
        {"tipo": "tarjeta-gap", "id": "GAP-002", "titulo": "Sin firma nativa", "severidad": "MAYOR", "norma": "Norma ejemplo Punto 9"},
        {"tipo": "tarjeta-gap", "id": "XX", "titulo": "id mal formado"}]}


def vp_minimo():
    return {"secciones": [
        {"tipo": "lista-incluido-excluido", "titulo": "ALCANCE", "incluido": ["LIMS Aurora"],
         "excluido": ["Infraestructura del proveedor", "Módulo de facturación"]},
        {"tipo": "caja-nota", "titulo": "Notas", "parrafos": ["El respaldo corre fuera del sistema."]}]}


DOCS_OK = {"HLRA": hlra_minimo(), "VP": vp_minimo()}


def item(clave, nombre, tipo="funciones", modulo="Muestras", pagina=3, seccion="4.2", detalle=None):
    return {"id": "L-" + clave, "clave": clave, "tipo": tipo, "nombre": nombre, "modulo": modulo, "pagina": pagina,
            "paginas": [pagina], "seccion": seccion, "detalle": detalle or f"Detalle de {nombre}.",
            "citas": [{"pagina": pagina, "cita": f"Cita de {nombre} en el manual."}], "apariciones": []}


def ficha_con_personas():
    f = {"esquema": 1, "areas": {"instalacion": {"planta": {"valor": "Planta Norte", "origen": {"tipo": "declarado"}},
                                                  "area": {"valor": None, "origen": {"tipo": "pendiente"}}},
                                 "responsables": {"dueno_proceso": {"valor": "Pérez", "origen": {"tipo": "declarado"}}},
                                 "ia": {"incluye_ia": {"valor": "no", "origen": {"tipo": "declarado"}}}},
         "listas": {"roles_usuarios": [{"id": "r1", "datos": {"rol": "Analista", "cantidad": 4}}],
                    "interfaces": [{"id": "r2", "datos": {"nombre": "Equipo HPLC", "sentido": "entrada", "datos": "Resultados",
                                                           "situacion": "sin_validar"}}],
                    "documentos_cliente": [{"id": "r3", "datos": {"codigo": "MAN-X-001", "elaboro": "Pérez"}}]},
         "descartes": {}}
    return f


class Mundo:
    def __init__(self):
        con = sqlite3.connect(":memory:", isolation_level=None)
        con.row_factory = sqlite3.Row
        con.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, updated_at REAL, gamp_category TEXT, snapshot_json TEXT, "
                    "snapshot_rev REAL, " + ", ".join(f"{c} TEXT" for c in COLUMNAS_NUEVAS) + ")")
        con.execute("INSERT INTO projects (id, updated_at) VALUES (?, 1.0)", (P,))
        self.con, self.db = con, DbDict(con)
        alm.crear_tabla(self.db)
        ldocs.crear_tabla(self.db)
        lv.crear_tablas(self.db)
        ficha_almacen.crear_tabla(self.db)
        self._n = 0

    def categoria(self, texto="GAMP 4", origen="persona"):
        self.con.execute("UPDATE projects SET gamp_category = ?, gamp_origen = ? WHERE id = ?", (texto, origen, P))

    def documento(self, doc_id, codigo, retirado=False):
        self._n += 1
        self.con.execute(
            "INSERT INTO lector_documentos (id, project_id, codigo, codigo_clave, titulo, nombre_archivo, paginas, tamano_bytes, "
            "huella_archivo, autorizado_por, autorizado_en, autorizacion_texto, autorizacion_version, creado_en, retirado_en) "
            "VALUES (?, ?, ?, ?, 'Titulo', 'x.pdf', 3, 10, ?, 'adm', 1.0, 'x', 'v', ?, ?)",
            (doc_id, P, codigo, codigo.lower(), "h" * 64, float(self._n), 5.0 if retirado else None))

    def levantamiento(self, lev_id, doc_id, items, decisiones=None, estado="listo", declaraciones=None, creado=1.0):
        dep = {"resultado": "depurado", "items": items, "modulos": [],
               "declaraciones": declaraciones or {}}
        self.con.execute(
            "INSERT INTO lector_levantamientos (id, project_id, documento_id, clave, huella_texto, paginas, caracteres, modelo, "
            "versiones_json, estado, bloques_total, bloques_hechos, estimado_usd, techo_usd, gastado_usd, cancelar, progreso_json, "
            "resultado_json, depuracion_json, creado_por, creado_en, actualizado_en) "
            "VALUES (?, ?, ?, ?, ?, 3, 10, 'm', '{}', ?, 1, 1, 0, 0, 0, 0, '[]', ?, ?, 'adm', ?, ?)",
            (lev_id, P, doc_id, "k" + lev_id, "h" * 64, estado, json.dumps({"items": []}), json.dumps(dep), creado, creado))
        for clave, dec in (decisiones or {}).items():
            lv.guardar_decision(self.db, P, lev_id, {"clave": clave, "decision": dec,
                                                     "motivo": "no aplica al proceso" if dec == "no_usa" else None, "nota": None}, "adm")

    def mapa(self, estado="cerrado", pasos=None):
        m = mm.mapa_vacio()
        m["estado"] = estado
        o = mm.origen("persona", confirmado=True)
        for pid, proceso, funciones, fuera in pasos or []:
            p = mm.paso_nuevo(pid, proceso, o)
            p["estado"] = "confirmado"
            p["confirmado_por"], p["confirmado_en"] = "adm", 2.0
            p["quien"] = {"v": "Analista", "o": o}
            p["donde"] = {"v": "LIMS Aurora", "o": o, "fuera": fuera}
            p["funciones"] = [{"id": f, "o": o} for f in funciones]
            m["pasos"].append(p)
            m["sig_id"] += 1
        m["inicio"] = m["pasos"][0]["id"] if m["pasos"] else None
        assert alm.guardar(self.db, P, 0, m, tipo="inicio", turno=0, autor="adm") == 1

    def ficha(self, datos):
        assert ficha_almacen.guardar(self.db, P, 0, datos, motivo=None, autor="adm", campos_cambiados=[]) == 1


def mundo_ok(sin_decidir=0):
    m = Mundo()
    m.categoria()
    m.documento(DOC_MAN, "MAN-LIMS-001")
    m.documento(DOC_SOP, "SOP-USO-LIMS-001")
    items_man = [item("aaaa000000000001", "Alta de muestras"), item("aaaa000000000002", "Control de acceso", tipo="accesos_roles")]
    decs = {"aaaa000000000001": "usa", "aaaa000000000002": "usa"}
    for i in range(sin_decidir):
        items_man.append(item(f"cccc00000000000{i}", f"Funcion sin decidir {i}", modulo="Otros"))
    m.levantamiento("1" * 32, DOC_MAN, items_man, decs, declaraciones={"roles_perfiles": {"ids": ["L-aaaa000000000001"]}})
    m.levantamiento("2" * 32, DOC_SOP, [item("bbbb000000000001", "Respaldo diario", tipo="respaldo_restauracion", modulo="Respaldo")],
                    {"bbbb000000000001": "usa"})
    m.mapa(pasos=[("P1", "Recibir la muestra", ["F:aaaa000000000001"], False), ("P2", "Archivar el informe", [], True)])
    m.ficha(ficha_con_personas())
    return m


def test_sin_mapa_cerrado_no_redacta():
    m = mundo_ok()
    m.con.execute("DELETE FROM mapeador_revisiones")
    m.mapa(estado="borrador")
    r = fu.reunir(m.db, P, DOCS_OK)
    assert r["ok"] is False and "mapa_sin_cerrar" in r["faltantes"] and r["paquete"] is None


def test_lista_completa_de_faltantes_en_codigos_cerrados():
    m = Mundo()
    r = fu.reunir(m.db, P, {})
    assert set(r["faltantes"]) == {"mapa_inexistente", "sin_levantamiento_listo", "categoria_sin_decidir", "hlra_faltante"}
    assert set(r["faltantes"]) <= set(fu.FALTANTES) and set(r["avisos"]) <= set(fu.AVISOS)


def test_levantamiento_listo_sin_items_usa_es_faltante():
    m = Mundo()
    m.categoria()
    m.documento(DOC_MAN, "MAN-LIMS-001")
    m.levantamiento("1" * 32, DOC_MAN, [item("aaaa000000000001", "Alta de muestras")], {"aaaa000000000001": "no_usa"})
    m.mapa()
    r = fu.reunir(m.db, P, DOCS_OK)
    assert r["faltantes"] == ["sin_items_usa"]


def test_sop_y_manual_son_fuentes_con_su_sigla():
    r = fu.reunir(mundo_ok().db, P, DOCS_OK)
    assert r["ok"], r
    assert {d["sigla"] for d in r["paquete"]["documentos"]} == {"MAN", "SOP-USO"}


def test_documento_retirado_y_levantamiento_no_listo_no_son_fuente():
    m = mundo_ok()
    m.documento("c" * 32, "SOP-ADM-LIMS-001", retirado=True)
    m.levantamiento("3" * 32, "c" * 32, [item("dddd000000000001", "Algo")], {"dddd000000000001": "usa"})
    m.levantamiento("4" * 32, DOC_SOP, [item("eeee000000000001", "Incompleto")], {}, estado="parcial", creado=9.0)
    r = fu.reunir(m.db, P, DOCS_OK)
    assert {d["codigo"] for d in r["paquete"]["documentos"]} == {"MAN-LIMS-001", "SOP-USO-LIMS-001"}
    sop = next(d for d in r["paquete"]["documentos"] if d["sigla"] == "SOP-USO")
    assert sop["levantamiento_id"] == "2" * 32          # el 'listo', no el parcial mas nuevo


def test_el_mas_reciente_listo_manda():
    m = mundo_ok()
    m.levantamiento("5" * 32, DOC_MAN, [item("ffff000000000001", "Nueva funcion")], {"ffff000000000001": "usa"}, creado=50.0)
    man = next(d for d in fu.reunir(m.db, P, DOCS_OK)["paquete"]["documentos"] if d["sigla"] == "MAN")
    assert man["levantamiento_id"] == "5" * 32 and [i["clave"] for i in man["items"]] == ["ffff000000000001"]


def test_sin_decidir_no_bloquea_y_se_informa_como_cantidad():
    r = fu.reunir(mundo_ok(sin_decidir=3).db, P, DOCS_OK)
    assert r["ok"] and "items_sin_decidir" in r["avisos"] and r["paquete"]["sin_decidir"] == 3
    assert {i["decision"] for d in r["paquete"]["documentos"] for i in d["items"]} == {"usa", "sin_decidir"}


def test_vp_ausente_es_aviso_no_faltante():
    r = fu.reunir(mundo_ok().db, P, {k: v for k, v in DOCS_OK.items() if k != "VP"})
    assert r["ok"] and "vp_faltante" in r["avisos"] and r["paquete"]["vp"] is None


def test_categoria_sin_decision_es_faltante():
    m = mundo_ok()
    m.con.execute("UPDATE projects SET gamp_origen = NULL, gamp_category = NULL")
    assert "categoria_sin_decidir" in fu.reunir(m.db, P, DOCS_OK)["faltantes"]


def test_item_y_declaraciones_con_ref_de_documento_y_decision_efectiva():
    r = fu.reunir(mundo_ok().db, P, DOCS_OK)
    man = next(d for d in r["paquete"]["documentos"] if d["sigla"] == "MAN")
    it = next(i for i in man["items"] if i["clave"] == "aaaa000000000001")
    assert it["ref"] == DOC_MAN + ":aaaa000000000001" and it["decision"] == "usa" and it["seccion"] == "4.2" and it["pagina"] == 3
    assert it["citas"] == [{"pagina": 3, "cita": "Cita de Alta de muestras en el manual."}]
    assert man["declaraciones"] == {"roles_perfiles": [DOC_MAN + ":aaaa000000000001"]}
    assert man["titulo"] == "Titulo" and man["version"] is None and man["codigo"] == "MAN-LIMS-001"


def test_funciones_del_mapa_se_resuelven_a_refs_y_las_huerfanas_avisan():
    m = mundo_ok()
    paq = fu.reunir(m.db, P, DOCS_OK)["paquete"]
    p1 = next(p for p in paq["mapa"]["pasos"] if p["id"] == "P1")
    assert p1["funciones"] == [DOC_MAN + ":aaaa000000000001"]
    m2 = Mundo()
    m2.categoria()
    m2.documento(DOC_MAN, "MAN-LIMS-001")
    m2.levantamiento("1" * 32, DOC_MAN, [item("aaaa000000000001", "Alta")], {"aaaa000000000001": "usa"})
    m2.mapa(pasos=[("P1", "Recibir", ["F:inexistente00001"], False)])
    r = fu.reunir(m2.db, P, DOCS_OK)
    assert r["ok"] and "funcion_del_mapa_sin_item" in r["avisos"] and r["paquete"]["mapa"]["pasos"][0]["funciones"] == []


def test_paquete_sin_datos_de_personas_ni_origen_de_pasos():
    paq = fu.reunir(mundo_ok().db, P, DOCS_OK)["paquete"]
    txt = json.dumps(paq, ensure_ascii=False)
    assert "Pérez" not in txt and "confirmado_por" not in txt
    assert paq["gamp"] == "4" and paq["mapa"]["rev"] == 1


def test_criticidad_del_hlra_se_normaliza():
    h = fu.hlra_de_documento(hlra_minimo())
    assert [f["criticidad"] for f in h["funciones"]] == ["CRITICO", "ALTO", None]
    assert [f["ref"] for f in h["funciones"]] == ["H1", "H2", "H3"] and h["funciones"][0]["funcion"] == "Control de acceso"
    assert [g["id"] for g in h["gaps"]] == ["GAP-001", "GAP-002"] and h["gaps"][0]["severidad"] == "MENOR"


def test_hlra_ilegible_da_listas_vacias():
    assert fu.hlra_de_documento({}) == {"funciones": [], "gaps": []}
    assert fu.hlra_de_documento({"secciones": "x"}) == {"funciones": [], "gaps": []}


def test_vp_de_documento():
    assert fu.vp_de_documento(None) is None
    assert fu.vp_de_documento(vp_minimo()) == {"limitaciones": ["Infraestructura del proveedor", "Módulo de facturación",
                                                                "El respaldo corre fuera del sistema."]}


def test_ficha_no_lleva_nombres_de_personas():
    f = fu.ficha_para_redactor(ficha_con_personas())
    assert "Pérez" not in json.dumps(f, ensure_ascii=False)
    assert f["roles_usuarios"] == [{"rol": "Analista", "cantidad": 4}] and f["instalacion"] == {"planta": "Planta Norte"}
    assert "ia" not in f and f["interfaces"][0]["nombre"] == "Equipo HPLC"       # la ficha dice que no hay IA: el grupo no viaja


def test_el_grupo_de_ia_viaja_solo_si_la_ficha_no_lo_niega():
    assert fu.ia_declarada({"incluye_ia": "no", "detalle": "x"}) == {}
    assert fu.ia_declarada({"incluye_ia": "si", "decide_gxp": "no"}) == {"incluye_ia": "si", "decide_gxp": "no"}
    assert fu.ia_declarada({"incluye_ia": "no_se"}) == {"incluye_ia": "no_se"}
    assert fu.ia_declarada({}) == {}


def test_ficha_vacia_se_informa():
    assert fu.ficha_para_redactor(None) == {}
    m = mundo_ok()
    m.con.execute("DELETE FROM ficha_revisiones")
    r = fu.reunir(m.db, P, DOCS_OK)
    assert r["ok"] and "ficha_vacia" in r["avisos"]


@pytest.mark.parametrize("codigo, sigla", [("SOP-USO-X-001", "SOP-USO"), ("SOP-ADM-LIMS-001", "SOP-ADM"), ("MAN-LIMS-001", "MAN"),
                                           ("sop-uso-x-1", "SOP-USO"), ("SOP-001", "SOP"), ("PLAN-001", "DOC"), ("MANUAL-1", "DOC"),
                                           ("", "DOC"), (None, "DOC")])
def test_sigla_de_codigo(codigo, sigla):
    assert fu.sigla_de_codigo(codigo) == sigla


def test_huella_estable_y_sensible_al_contenido():
    paq = fu.reunir(mundo_ok().db, P, DOCS_OK)["paquete"]
    assert fu.huella_paquete(paq) == fu.huella_paquete(json.loads(json.dumps(paq))) != fu.huella_paquete({**paq, "gamp": "5"})
    assert len(fu.huella_paquete(paq)) == 64


def test_clave_repetida_en_un_documento_se_queda_con_la_primera_y_avisa():
    m = Mundo()
    m.categoria()
    m.documento(DOC_MAN, "MAN-LIMS-001")
    primero, repetido = item("aaaa000000000001", "Alta de muestras"), item("aaaa000000000001", "Alta de muestras (otra vez)")
    repetido["id"] = "L-otro"
    m.levantamiento("1" * 32, DOC_MAN, [primero, repetido], {"aaaa000000000001": "usa"},
                    declaraciones={"roles_perfiles": {"ids": ["L-otro"]}})
    m.mapa(pasos=[("P1", "Recibir la muestra", ["F:aaaa000000000001"], False)])
    m.ficha(ficha_con_personas())
    r = fu.reunir(m.db, P, DOCS_OK)
    items = r["paquete"]["documentos"][0]["items"]
    assert r["ok"] and [i["ref"] for i in items] == [DOC_MAN + ":aaaa000000000001"] and items[0]["nombre"] == "Alta de muestras"
    assert "item_clave_repetida" in r["avisos"] and "item_clave_repetida" in fu.AVISOS
    assert r["paquete"]["documentos"][0]["declaraciones"] == {"roles_perfiles": [DOC_MAN + ":aaaa000000000001"]}
    from agentes import redactor_urs_tandas as ta
    ta.verificar_particion(ta.particionar(r["paquete"]), r["paquete"])      # no aborta con item_repetido


def test_sin_claves_repetidas_no_hay_aviso():
    assert "item_clave_repetida" not in fu.reunir(mundo_ok().db, P, DOCS_OK)["avisos"]
