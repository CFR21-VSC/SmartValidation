"""Redactor del Plan de Validacion (VP): fuentes, contrato con el modelo, documento y autoverificacion. Datos inventados; sin red."""
import json
import os
import sys
import tempfile

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from agentes import config, redactor_base_autoverificar as base_av, redactor_perfil_vp as perfil  # noqa: E402
from agentes import redactor_vp_autoverificar as av, redactor_vp_documento as vd, redactor_vp_fuentes as fv, redactor_vp_modelo as mod  # noqa: E402
from _hlra_helper import mundo_hlra_ok, P  # noqa: E402
from _vp_helper import hlra_ejemplo, o, salida_vp  # noqa: E402

META = {"fecha": "Diciembre 2026", "autor": "usuario1", "anio": 2026}
CONF = {"tipo_validacion": "Prospectiva"}


def reunir(gamp="4", docs=None, hlra=None):
    m = mundo_hlra_ok()
    m.categoria(f"GAMP {gamp}") if gamp != "4" else None
    return fv.reunir(m.db, P, docs if docs is not None else {"HLRA": hlra or hlra_ejemplo(gamp)})


def paquete(gamp="4"):
    r = reunir(gamp)
    assert r["ok"], r["faltantes"]
    return r["paquete"]


def redactado(p, salida=None):
    tanda = mod.tandas(p)[0]
    v = mod.verificar(json.dumps(salida or salida_vp()), tanda, p)
    assert v["forma_ok"], v["descartados"]
    for k, it in enumerate(v["items"], 1):
        it.update(id=f"i{k}", orden=k, estado="aceptado", confirmado={})
    return v


def test_apagado_salvo_que_se_nombre(monkeypatch):
    monkeypatch.delenv("REDACTORES_HABILITADOS", raising=False)
    assert config.redactor_habilitado(False, "VP") is False and config.redactor_habilitado(True, "VP") is False
    monkeypatch.setenv("REDACTORES_HABILITADOS", "VP")
    assert config.redactor_habilitado(True, "VP") is True


def test_sin_hlra_no_hay_plan():
    r = reunir(docs={})
    assert r["ok"] is False and "hlra_faltante" in r["faltantes"]


def test_hlra_y_proyecto_con_distinta_categoria():
    r = reunir("4", hlra=hlra_ejemplo("5"))
    assert r["ok"] is False and "gamp_distinto_del_hlra" in r["faltantes"]


def test_vp_existente_frena():
    r = reunir(docs={"HLRA": hlra_ejemplo(), "VP": {"secciones": []}})
    assert r["faltantes"] == ["vp_existente"]


def test_fuentes_citables_y_opcionales():
    p = paquete()
    refs = {(u["tipo"], u["ref"]) for u in p["unidades"]}
    assert {("hlra", "GAMP"), ("hlra", "IRO"), ("hlra", "FC-01"), ("hlra", "GAP-001"), ("descripcion", "D")} <= refs
    assert p["hlra"]["iro"]["indice"] == "16" and p["gamp"] == "4"
    assert "urs_faltante" in reunir()["avisos"]
    conra = {"secciones": [{"tipo": "tabla-fmea", "filas": [{"id": "RA-001", "peligro": "Acceso sin permiso", "prioridad": "Alta"}]}]}
    r = reunir(docs={"HLRA": hlra_ejemplo(), "RA": conra})
    assert any(u["tipo"] == "ra" and u["ref"] == "RA-001" and "Alta" in u["texto"] for u in r["paquete"]["unidades"])


def test_los_nombres_no_viajan_al_modelo():
    p = paquete()
    msg = mod.mensaje_usuario(mod.tandas(p)[0], p)
    assert p["sistema"]["dueno_proceso"] and p["sistema"]["dueno_proceso"] not in msg
    mod.verificar_particion(mod.tandas(p), p)


def test_esquema_con_defs():
    e = mod.esquema_salida()
    assert set(e["$defs"]) == {"origen", "afirmacion"} and sorted(e["required"]) == sorted(mod.CLASES_MODELO)


def test_verificacion_descarta_y_cuenta():
    p = paquete()
    base = salida_vp()
    base["alcance_incluido"] += [
        {"texto": "Una función sin fuente que exista en el paquete", "origenes": [o("FC-99")]},
        {"texto": "Conserva los registros durante 37 años completos", "origenes": [o("FC-01")]},
        {"texto": "Verifica la integración con el módulo ZZTOP del sistema", "origenes": [o("FC-01")]},
        {"texto": "Cubre lo que pide la categoría GAMP 5 para el sistema", "origenes": [o("GAMP")]}]
    v = mod.verificar(json.dumps(base), mod.tandas(p)[0], p)
    assert v["descartados"] == {"ref_inexistente": 1, "cifra_sin_origen": 1, "termino_sin_fuente": 1, "gamp_distinto": 1}
    assert mod.verificar("{}", mod.tandas(p)[0], p)["forma_ok"] is False
    vacio = {c: [] for c in mod.CLASES_MODELO}
    assert mod.verificar(json.dumps(vacio), mod.tandas(p)[0], p)["forma_ok"] is False


def test_filas_de_persona_sin_nombres_ni_fechas_inventadas():
    v = redactado(paquete())
    resp = [i for i in v["items"] if i["clase"] == "responsable"]
    crono = [i for i in v["items"] if i["clase"] == "cronograma"]
    assert len(resp) == 5 and all(i["campos"]["nombre"] == "" for i in resp if i["campos"]["rol"] != "Process Owner")
    assert crono and all(i["campos"]["fecha"] == "" for i in crono)
    for i in v["items"]:
        perfil.campos_de_item(i)
    assert mod.verificar_campos_editados({"nombre": "Persona Uno"}, resp[0], {}, {}) is None
    assert mod.verificar_campos_editados({"fecha": "x"}, resp[0], {}, {}) == "campos_de_clase"
    assert mod.verificar_campos_editados({"nombre": "a\nb"}, resp[0], {}, {}) == "forma"


def test_las_filas_del_sistema_no_dicen_que_les_falta_fuente():
    p = paquete()
    filas = [perfil.fila_publica({**i, "tanda": "T01"}, p) for i in redactado(p)["items"]]
    fijas = [f for f in filas if f["clase"] in ("responsable", "cronograma")]
    assert fijas and all(f["fuente"] == perfil.FUENTE_FIJA for f in fijas)
    assert all(f["fuente"] and f["fuente"] != perfil.FUENTE_FIJA for f in filas if f not in fijas)


def test_el_cartel_de_validado_va_debajo_de_su_titulo():
    p = paquete()
    secs = armar(p, redactado(p)["items"])["secciones"]
    k = next(i for i, s in enumerate(secs) if s.get("titulo") == "CRITERIOS DE ACEPTACIÓN GENERALES")
    assert [s["tipo"] for s in secs[k:k + 3]] == ["texto", "caja-criterio", "tabla"] and "titulo" not in secs[k + 2]


def texto_de(doc):
    return json.dumps(doc, ensure_ascii=False)


def armar(p, items):
    return vd.armar(items, p, meta=META, confirmaciones=CONF)["documento"]


def hallazgos(p, doc, items):
    ctx = {"doc": doc, "paquete": p, "items": items, "ids": {}}
    return [h for fn in av.DECLARACION.calculos + av.DECLARACION.completitud for h in fn(ctx)]


def test_documento_gamp4():
    p = paquete()
    v = redactado(p)
    doc = armar(p, v["items"])
    assert doc["type"] == "VP" and doc["document"]["gampCategory"] == p["hlra"]["categoria"]
    assert doc["validationScope"] == {"iq": True, "oq": True, "pq": True}
    assert doc["document"]["extras"]["Documento base (HLRA)"].startswith(p["hlra"]["codigo"])
    t = texto_de(doc)
    assert "Pendiente de definir" in t and "inteligencia artificial" not in t.lower() and "asistencia de IA" not in t
    filas = next(s for s in doc["secciones"] if s.get("titulo") == vd.TITULO_DOCUMENTOS)["filas"]
    assert {f[1].split("-")[0] for f in filas} == {d["sigla"] for d in vd.aplican(p)}
    assert hallazgos(p, doc, v["items"]) == []


def test_documento_gamp3_sin_pq_ni_frs():
    p = paquete("3")
    v = redactado(p)
    doc = armar(p, v["items"])
    assert doc["validationScope"]["pq"] is False
    codigos = [f[1] for f in next(s for s in doc["secciones"] if s.get("titulo") == vd.TITULO_DOCUMENTOS)["filas"]]
    assert not any(c.startswith(("FRS-", "DS-", "PPQ-", "IPQ-")) for c in codigos)
    assert hallazgos(p, doc, v["items"]) == []


@pytest.mark.parametrize("gamp,docs_pq", [("4", True), ("3", False)])
def test_criterios_sin_porcentajes_y_documentos_segun_pq(gamp, docs_pq):
    p = paquete(gamp)
    doc = armar(p, redactado(p)["items"])
    assert "%" not in texto_de(doc)
    k = next(i for i, s in enumerate(doc["secciones"]) if s.get("titulo") == "CRITERIOS DE ACEPTACIÓN GENERALES")
    verificacion = " ".join(f[2] for f in doc["secciones"][k + 2]["filas"])
    codigo = vd.codigo_paquete(p)
    assert "{" not in verificacion and f"Informes IIQ/IOQ{'/IPQ' if docs_pq else ''}-{codigo}" in verificacion
    assert any(x in verificacion for x in ("PPQ", "IPQ", "RPQ")) is docs_pq


def test_lo_que_completa_la_persona_entra_en_el_documento():
    p = paquete()
    v = redactado(p)
    fila = next(i for i in v["items"] if i["clase"] == "cronograma")
    fila["confirmado"] = {"campos": {"fecha": "Marzo 2027"}}
    assert "Marzo 2027" in texto_de(armar(p, v["items"]))


def test_sin_tipo_de_validacion_no_se_arma():
    p = paquete()
    with pytest.raises(vd.ErrorDocumento):
        vd.armar(redactado(p)["items"], p, meta=META, confirmaciones={})


def test_el_plan_no_puede_contradecir_al_hlra():
    p = paquete()
    v = redactado(p)
    doc = armar(p, v["items"])
    doc["document"]["gampCategory"] = "GAMP 5 — Otro"
    doc["validationScope"]["pq"] = False
    next(s for s in doc["secciones"] if s.get("titulo") == vd.TITULO_DOCUMENTOS)["filas"].pop()
    codigos = {c for c, _ in hallazgos(p, doc, v["items"])}
    assert {"gamp_distinto", "alcance_pq_distinto", "documentos_distintos_del_hlra"} <= codigos


def test_cita_inexistente_y_texto_editado():
    p = paquete()
    v = redactado(p)
    v["items"][0]["origenes"] = [o("FC-99")]
    v["items"][1]["texto"] = "El sistema es apto y viable para todo el alcance descripto aquí."
    codigos = {c for c, _ in hallazgos(p, armar(p, v["items"]), v["items"])}
    assert {"cita_inexistente", "texto_con_juicio"} <= codigos


def test_la_verificacion_comun_no_encuentra_defectos_de_forma():
    p = paquete()
    v = redactado(p)
    doc = armar(p, v["items"])
    encontrados, correcciones = base_av.verificar(perfil.PERFIL, doc, paquete=p, inventario={}, items=v["items"], confirmaciones=CONF)
    assert encontrados == [] and correcciones == {}


def test_ppq_no_obligatorio_en_gamp4_se_avisa_con_salida():
    p = paquete()
    next(d for d in p["documentos_hlra"] if d["sigla"] == "PPQ")["estado"] = "No aplica"
    v = redactado(p)
    assert ("hlra_ppq_no_obligatorio", "PQ") in hallazgos(p, armar(p, v["items"]), v["items"])


def test_las_huellas_vigentes_estan_reservadas():
    with open(os.path.join(os.path.dirname(AQUI), "agentes", "versiones.json"), encoding="utf-8") as f:
        reservadas = json.load(f)
    for pieza, actual in mod.versiones_vigentes().items():
        assert reservadas[f"redactor_vp.{pieza}"][actual["legible"]] == actual["huella"]      # las versiones anteriores quedan reservadas


def escribir_generado(ruta):
    """Planes armados por el redactor (GAMP 4 con PQ y GAMP 3 sin PQ) y su sello, para las pruebas de Node (tambien tests/test_omega_copia.py)."""
    docs = {}
    for gamp in ("4", "3"):
        p = paquete(gamp)
        docs[f"gamp{gamp}"] = armar(p, redactado(p)["items"])
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(docs, f, ensure_ascii=False)
    import _sello_generado
    _sello_generado.escribir(ruta)


def test_escribe_el_json_para_la_prueba_de_javascript():
    ruta = os.environ.get("SV_VP_JSON") or os.path.join(tempfile.gettempdir(), "sv_vp_generado.json")
    escribir_generado(ruta)
    assert os.path.exists(ruta + ".sello")
