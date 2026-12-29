"""Redactor de FRS, T2: fuentes y requisitos previos. SQLite en memoria; todo el texto es inventado."""
import copy
import json

from _frs_helper import CLAVES, DOC_MAN, P, _fila_urs, docs_ok, mundo_frs_ok, urs_doc
from agentes import redactor_frs_fuentes as ff, redactor_frs_urs as fu_urs


def reunir(m, docs=None):
    return ff.reunir(m.db, P, docs_ok() if docs is None else docs)


def _solo(m, codigo, docs=None):
    r = reunir(m, docs)
    assert r["ok"] is False and r["faltantes"] == [codigo], r["faltantes"]
    assert r["paquete"] is None


def test_proyecto_completo_arma_el_paquete():
    r = reunir(mundo_frs_ok())
    assert r["ok"] is True and r["faltantes"] == []
    p = r["paquete"]
    assert p["gamp"] == "4" and p["sistema"]["codigo"] == "FRS-P1" and p["sistema"]["nombre"] == "Sistema Ejemplo"
    assert fu_urs.ids_en_alcance(p["urs"]) == ["URS-001", "URS-002", "URS-003", "URS-NF-001", "URS-NF-002"]
    assert p["ficha"]["interfaces"] == [{"ref": "interfaces.1", "nombre": "Sistema de planta", "sentido": "entrante",
                                         "datos": "resultados", "situacion": "activa"}]
    assert [d["codigo"] for d in p["documentos"]] == ["MAN-X-001"] and len(p["documentos"][0]["items"]) == 3
    assert [x["id"] for x in p["mapa"]["pasos"]] == ["P1", "P2"] and p["mapa"]["pasos"][1]["fuera_sistema"] is True
    assert p["hlra"] == {"existe": False, "funciones": []}


def test_con_hlra_trae_las_funciones():
    d = docs_ok()
    d["HLRA"] = {"secciones": [{"tipo": "tabla", "titulo": "FUNCIONES CRÍTICAS GxP", "columnas": ["Función", "Impacto GxP", "Criticidad", "Verif. OQ"],
                                "filas": [["Registro de muestras", "Trazabilidad", "Crítica", "Sí"]]}]}
    r = reunir(mundo_frs_ok(), d)
    assert r["ok"] and r["paquete"]["hlra"] == {"existe": True, "funciones": [{"ref": "H1", "funcion": "Registro de muestras", "criticidad": "CRITICO"}]}
    assert "hlra_faltante" not in r["avisos"]


def test_faltantes_cerrados():
    _solo(mundo_frs_ok(), "urs_faltante", {})
    d = docs_ok()
    d["urs-2"] = urs_doc()
    _solo(mundo_frs_ok(), "urs_ambiguo", d)
    d = docs_ok()
    d["URS"]["secciones"] = [s for s in d["URS"]["secciones"] if s.get("alcanceRequisitos")]
    _solo(mundo_frs_ok(), "urs_sin_requisitos", d)
    m = mundo_frs_ok()
    m.con.execute("UPDATE projects SET gamp_category = NULL, gamp_origen = NULL WHERE id = ?", (P,))
    _solo(m, "categoria_sin_decidir")
    m = mundo_frs_ok()
    m.categoria("GAMP 1")
    _solo(m, "categoria_fuera_de_matriz")
    m = mundo_frs_ok()
    m.categoria("GAMP 3")
    _solo(m, "frs_no_aplica_gamp")
    d = docs_ok()
    d["HLRA"] = {"secciones": [{"tipo": "tabla-docs-aplicables", "filas": [
        {"documento": "FRS (Especificación funcional)", "estado": "No aplica", "aplicacion": "x"}]}]}
    _solo(mundo_frs_ok(), "hlra_no_aplica", d)
    d = docs_ok()
    d["FRS"] = {"docType": "FRS", "secciones": []}
    _solo(mundo_frs_ok(), "frs_existente", d)


def test_gamp_5_aplica():
    m = mundo_frs_ok()
    m.categoria("GAMP 5")
    d = docs_ok()
    d["URS"]["document"]["gampCategory"] = "GAMP 5"
    r = reunir(m, d)
    assert r["ok"] is True and r["paquete"]["gamp"] == "5"


def test_urs_guardado_con_otra_categoria_que_el_proyecto_frena():
    m = mundo_frs_ok()
    m.categoria("GAMP 5")                      # el URS guardado dice GAMP 4
    _solo(m, "gamp_distinto_del_urs")
    m = mundo_frs_ok()                         # un URS que no declara categoria legible no se compara
    d = docs_ok()
    d["URS"]["document"]["gampCategory"] = "sin dato"
    assert reunir(m, d)["ok"] is True


def test_hlra_que_dice_obligatorio_no_frena():
    d = docs_ok()
    d["HLRA"] = {"secciones": [{"tipo": "tabla-docs-aplicables", "filas": [{"documento": "FRS", "estado": "Obligatorio", "aplicacion": "x"}]}]}
    assert reunir(mundo_frs_ok(), d)["ok"] is True


def test_sin_hlra_ni_levantamiento_ni_mapa_solo_avisa():
    m = mundo_frs_ok()
    m.con.execute("DELETE FROM lector_levantamientos")
    m.con.execute("DELETE FROM mapeador_revisiones")
    r = reunir(m)
    assert r["ok"] is True
    assert {"hlra_faltante", "levantamiento_faltante", "mapa_faltante"} <= set(r["avisos"])
    assert r["paquete"]["documentos"] == [] and r["paquete"]["mapa"] == {"pasos": []}
    assert set(r["avisos"]) <= set(ff.AVISOS)


def test_mapa_sin_cerrar_solo_avisa():
    m = mundo_frs_ok()
    m.con.execute("DELETE FROM mapeador_revisiones")
    m.mapa(estado="borrador", pasos=[("P1", "Recibir", [], False)])
    r = reunir(m)
    assert r["ok"] and "mapa_faltante" in r["avisos"] and r["paquete"]["mapa"]["pasos"] == []


def test_urs_en_alcance_sin_tipo_o_criticidad_frena_y_nombra_los_ids():
    d = urs_doc(extra_funcionales=[_fila_urs("URS-005", "MAN §1 (pág. 1)", "hacer algo con la muestra", "M", "ALTO")])
    d["secciones"][1]["filas"][-1][4] = {"text": "???"}
    r = reunir(mundo_frs_ok(), {"URS": d})
    assert r["ok"] is False and r["faltantes"] == ["urs_sin_dato"] and r["paquete"] is None
    assert r["detalle"]["urs_sin_dato"] == {"ids": ["URS-005"], "otros": 0}
    assert r["detalle"]["manual_sin_texto"] == {"n": 1}      # el escenario no guarda texto: solo el conteo
    assert "hacer algo" not in json.dumps(r)                 # nombra el id, nunca el texto
    assert "urs_sin_dato" not in ff.AVISOS and "urs_sin_dato" in ff.FALTANTES


def test_urs_repetidos_avisan():
    d = urs_doc(extra_funcionales=[_fila_urs("URS-001", "MAN §1 (pág. 1)", "repetido de otro texto cualquiera", "M", "ALTO")])
    r = reunir(mundo_frs_ok(), {"URS": d})
    assert r["ok"] and "urs_repetidos" in r["avisos"]
    assert fu_urs.ids_en_alcance(r["paquete"]["urs"]).count("URS-001") == 1


def test_items_sin_decidir_cuentan_y_no_viajan():
    m2 = mundo_frs_ok()
    from _hlra_helper import item
    m2.documento("c" * 32, "SOP-USO-X-001")
    m2.levantamiento("3" * 32, "c" * 32, [item("dddd000000000001", "Sin decidir", modulo="Otros")], {})
    r2 = reunir(m2)
    assert r2["ok"] and "items_sin_decidir" in r2["avisos"] and r2["paquete"]["sin_decidir"] == 1
    assert all(i["decision"] == "usa" for d in r2["paquete"]["documentos"] for i in d["items"])


def test_el_paquete_no_trae_texto_de_la_ficha_fuera_de_roles_e_interfaces():
    p = reunir(mundo_frs_ok())["paquete"]
    texto = json.dumps(p, ensure_ascii=False)
    assert "Pérez" not in texto and "Planta Norte" not in texto and "confirmado_por" not in texto
    assert set(p["ficha"]) == {"interfaces", "roles_usuarios"} and p["ficha"]["roles_usuarios"] == [{"rol": "Analista", "cantidad": 4}]


def test_huella_cambia_con_el_urs_y_no_con_el_orden_de_claves():
    m = mundo_frs_ok()
    p = reunir(m)["paquete"]
    h = ff.huella_paquete(p)
    assert len(h) == 64 and h == ff.huella_paquete(json.loads(json.dumps(p, sort_keys=True)))
    d = docs_ok()
    d["URS"]["secciones"][1]["filas"][1][2] = "registrar cada muestra con su código único y su fecha"
    assert ff.huella_paquete(reunir(m, d)["paquete"]) != h


def test_no_toca_el_motor_si_no_hay_urs():
    r = reunir(mundo_frs_ok(), {})
    assert r["ok"] is False and r["faltantes"] == ["urs_faltante"]
    assert ff.reunir(mundo_frs_ok().db, P, None)["faltantes"] == ["urs_faltante"]


def test_no_muta_los_documentos_del_motor():
    d = docs_ok()
    antes = copy.deepcopy(d)
    reunir(mundo_frs_ok(), d)
    assert d == antes


def test_nombre_del_sistema_sale_de_la_ficha_si_el_proyecto_no_lo_trae():
    from ficha import almacen as fa
    m = mundo_frs_ok()
    m.con.execute("UPDATE projects SET system_name = NULL WHERE id = ?", (P,))
    actual = fa.leer_actual(m.db, P)
    datos = copy.deepcopy(actual["datos"])
    datos.setdefault("areas", {}).setdefault("identificacion", {})["nombre_sistema"] = {"valor": "LIMS Ficha", "origen": {"tipo": "declarado"}}
    fa.guardar(m.db, P, actual["rev"], datos, motivo=None, autor="adm", campos_cambiados=[])
    assert reunir(m)["paquete"]["sistema"]["nombre"] == "LIMS Ficha"


# ── varios procesos (E4 / P4) ────────────────────────────────────────────────────────────────────

def _con_procesos(cita):
    from _procesos_helper import agregar_proceso, preparar
    m = mundo_frs_ok()
    preparar(m)
    agregar_proceso(m, "PR2", "Despacho", [("P1", "Despachar", [], False), ("P2", "Cerrar", [], False)])
    agregar_proceso(m, "PR3", "Compras", [("P1", "Comprar", [], False)])
    docs = {"URS": urs_doc(extra_funcionales=[_fila_urs("URS-005", cita, "despachar cada muestra con su remito", "M", "ALTO")])}
    return m, docs


def test_frs_hereda_procesos_de_los_urs():
    m, docs = _con_procesos("MAN §4.2 (pág. 3) | Mapa PR2 P1")
    r = reunir(m, docs)
    assert r["ok"], r
    p = r["paquete"]
    assert p["calificado"] is True and [x["codigo"] for x in p["procesos"]] == ["PR1", "PR2"]          # PR1 por URS-001 (sin prefijo), PR2 por URS-005
    assert [x["id"] for x in p["mapa"]["pasos"]] == ["PR1.P1", "PR1.P2", "PR2.P1", "PR2.P2"]
    assert p["procesos_no_incluidos"] == [{"codigo": "PR3", "nombre": "Compras", "motivo": "proceso_no_elegido"}]
    assert "proceso_citado_no_incluible" not in r["avisos"]


def test_frs_urs_cita_proceso_archivado_avisa():
    m, docs = _con_procesos("MAN §4.2 (pág. 3) | Mapa PR9 P1")
    r = reunir(m, docs)
    assert r["ok"] and "proceso_citado_no_incluible" in r["avisos"] and set(r["avisos"]) <= set(ff.AVISOS)
    assert [x["codigo"] for x in r["paquete"]["procesos"]] == ["PR1"]


def test_frs_alcance_pedido_se_cruza_con_lo_citado():
    m, docs = _con_procesos("MAN §4.2 (pág. 3) | Mapa PR2 P1")
    r = ff.reunir(m.db, P, docs, {"procesos": ["PR2"]})
    assert [x["codigo"] for x in r["paquete"]["procesos"]] == ["PR2"]


def test_frs_un_solo_proceso_paquete_identico():
    m = mundo_frs_ok()
    antes = reunir(m)
    from _procesos_helper import preparar
    preparar(m)
    assert reunir(m) == antes and "procesos" not in antes["paquete"]
