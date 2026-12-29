"""FRS: el texto de la logica a confirmar dice solo lo verificado, los origenes de cada requisito quedan en el documento, una regla
repetida entre tandas no pierde URS y el proposito y los criterios no contradicen el objetivo del FRS. Datos inventados; proveedor simulado."""
import copy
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
from _frs_helper import guion_frs, paquete_frs, req  # noqa: E402
from _permisos_helper import _con  # noqa: E402
from agentes import redactor_base_trabajo as trabajo, redactor_frs_documento as dfr, redactor_frs_modelo as mod  # noqa: E402
from agentes import redactor_frs_tandas as ta, redactor_perfil_frs as pf  # noqa: E402
from test_redactor_frs_rutas import aceptar_todo, crear, esperar, guardar, hasta_listo, listo, propuesta, sql  # noqa: E402
from test_redactor_urs_rutas import _fixture  # noqa: E402

UI = os.path.join(os.path.dirname(AQUI), "ui", "redactar-logica.js")


def logica(urs="URS-002", paquete=tl.PAQUETE, tanda=tl.T01):
    (it,) = tl.ver(logica=[{"urs": urs}], tanda=tanda, paquete=paquete)["items"]
    return it


def doc_con(items_logica, paquete=tl.PAQUETE):
    return tf.armar(items=tf.items_escenario() + tl.filas(items_logica), paquete=paquete)["documento"]


# ── 1. logica a confirmar ────────────────────────────────────────────────────

def test_la_fila_de_logica_guarda_las_paginas_que_recibio_su_tanda():
    it = logica()
    assert it["campos"] == {"urs_origen": ["URS-002"], "paginas": ta.contexto_de_tanda(tl.T01, tl.PAQUETE, por_citas=True)["paginas"]}
    assert it["campos"]["paginas"] == ["MAN:p3", "MAN:p6"]
    assert pf.campos_de_item(it) == it["campos"]
    assert logica(paquete=paquete_frs())["campos"]["paginas"] == []


@pytest.mark.parametrize("paginas", ["MAN:p3", ["texto libre de una fuente"], [3], None])
def test_las_paginas_guardadas_solo_admiten_referencias(paginas):
    with pytest.raises(pf.ErrorPerfil):
        pf.campos_de_item({"clase": "logica_no_documentada", "campos": {"urs_origen": ["URS-002"], "paginas": paginas}})


def test_el_mensaje_al_modelo_no_cambia_por_guardar_las_paginas():
    antes = mod.mensaje_usuario(tl.T01, tl.PAQUETE)
    logica()
    assert mod.mensaje_usuario(tl.T01, tl.PAQUETE) == antes


def test_la_tabla_dice_lo_verificado_y_lista_las_paginas():
    doc = doc_con([logica()])
    t = tl.seccion(doc, "REQUERIMIENTOS CON LÓGICA A CONFIRMAR")
    assert t["columnas"] == ["URS", "Tipo", "Criticidad", "Páginas consultadas", "Acción"] and sum(t["widths"]) == 455
    (f,) = t["filas"]
    assert f[0]["text"] == "URS-002" and f[3] == "MAN:p3, MAN:p6"
    assert f[4] == "Confirmar en el manual completo o verificar el comportamiento en la prueba OQ"
    assert "no se encontró en las páginas consultadas" in t["intro"] and "en la prueba OQ" in t["intro"] and "proveedor" not in t["intro"]
    assert "ninguna fuente describe" not in json.dumps(doc, ensure_ascii=False)


def test_sin_paginas_y_sin_registro_se_dicen_distinto():
    sin = doc_con([logica(paquete=paquete_frs())], paquete=paquete_frs())
    assert tl.seccion(sin, dfr.TITULO_LOGICA)["filas"][0][3] == "No recibió ninguna página del manual"
    viejo = logica()
    del viejo["campos"]["paginas"]                  # una fila guardada antes de registrar las paginas
    assert pf.campos_de_item(viejo) == {"urs_origen": ["URS-002"]}
    assert tl.seccion(doc_con([viejo]), dfr.TITULO_LOGICA)["filas"][0][3] == "Sin registro de las páginas consultadas"


def test_la_autoverificacion_reconoce_la_tabla_nueva():
    c = tl.caso(tf.items_escenario() + tl.filas([logica("URS-001")]))
    assert tl.hallazgos(c) == {("critico_con_logica_no_documentada", "URS-001")}


def test_la_pantalla_no_afirma_que_ninguna_fuente_describe_la_logica():
    with open(UI, encoding="utf-8") as f:
        js = f.read()
    assert "lógica no documentada" not in js.lower()
    assert "de cálculo o de decisión ninguna fuente describe" not in js
    assert "lógica a confirmar" in js.lower() and "no se encontró en las páginas consultadas" in js


# ── 2. origenes por requisito ────────────────────────────────────────────────

def test_el_documento_guarda_los_origenes_por_id_y_los_muestra():
    items = tf.items_escenario()
    r = tf.armar(items=items)
    doc, ids = r["documento"], r["ids"]
    esperado = {ids[i["id"]]: [{"tipo": o["tipo"], "ref": o["ref"]} for o in i["origenes"]] for i in items if i["id"] in ids}
    assert doc["origenesPorRequisito"] == esperado and any(esperado.values()) and not all(esperado.values())
    t = tl.seccion(doc, "ORÍGENES POR REQUISITO")
    assert t["columnas"] == ["#", "Requisito", "Tipo de origen", "Referencia"] and sum(t["widths"]) == 455
    assert [f[0] for f in t["filas"]] == [str(n) for n in range(1, len(t["filas"]) + 1)]
    assert list(dict.fromkeys(f[1] for f in t["filas"])) == list(ids.values())
    filas = {(f[1], f[2], f[3]) for f in t["filas"]}
    con = next(k for k, v in esperado.items() if any(o["ref"] == "d1:i2" for o in v))
    assert (con, "Manual", "MAN-X-001 v1 §4.5 pág. 6") in filas
    sin = next(k for k, v in esperado.items() if not v)
    assert (sin, "—", "Sin fuente propia; se apoya en sus URS de origen") in filas
    assert "La baja exige" not in json.dumps(t, ensure_ascii=False) + json.dumps(doc["origenesPorRequisito"])      # ningun texto de la fuente


def test_los_tipos_de_origen_y_sus_referencias():
    items = tf.items_escenario()
    items[0]["origenes"] = [{"tipo": "pagina", "ref": "MAN:p3"}, {"tipo": "mapa", "ref": "P1"}, {"tipo": "ficha", "ref": "interfaces.1"}]
    r = tf.armar(items=items, paquete=tl.PAQUETE)
    ident = r["ids"][items[0]["id"]]
    t = tl.seccion(r["documento"], dfr.TITULO_ORIGENES)
    assert [(f[2], f[3]) for f in t["filas"] if f[1] == ident] == [("Página", "MAN pág. 3"), ("Mapa de procesos", "P1"), ("Ficha", "interfaces.1")]
    assert r["documento"]["origenesPorRequisito"][ident] == items[0]["origenes"]


def test_el_anexo_no_cambia_lo_que_se_lee_del_frs_ni_da_hallazgos():
    c = tl.caso(tf.items_escenario())
    assert tl.hallazgos(c) == set()
    leido = dfr.frs_de_documento(c["documento"])
    assert leido["ignoradas"] == 0 and leido["repetidos"] == 0 and len(leido["requisitos"]) == len(c["ids"])


# ── 3. regla repetida entre tandas ───────────────────────────────────────────

def _regla(urs, ident="f1", **extra):
    (it,) = tl.ver([tl.regla()])["items"]
    it = copy.deepcopy(it)
    it["campos"]["urs_origen"] = list(urs)
    return {**it, "id": ident, "estado": "propuesto", "confirmado": {}, **extra}


def _nueva(urs):
    return {k: v for k, v in _regla(urs).items() if k in ("tanda", "clase", "grupo", "texto", "origenes", "campos")}


def _ids(n, desde=1):
    return [f"URS-{k:03d}" for k in range(desde, desde + n)]


def test_la_regla_que_queda_suma_los_urs_de_la_descartada():
    previa, otra = _regla(["URS-001"]), req()
    items, cambios, n = mod.fusionar_reglas([_nueva(["URS-002", "URS-001"]), _nueva(["URS-003"])], [previa])
    assert items == [] and n == 2
    assert cambios == [("f1", {**previa["campos"], "urs_origen": ["URS-001", "URS-002", "URS-003"]}, previa["origenes"], previa["texto"])]
    assert previa["campos"]["urs_origen"] == ["URS-001"]                       # no muta la entrada
    assert mod.fusionar_reglas([otra], [previa]) == ([otra], [], 0)
    assert pf.PERFIL.fusionar is mod.fusionar_reglas


def test_si_no_entran_los_urs_quedan_las_dos_reglas():
    previa, nueva = _regla(_ids(mod.URS_MAX - 1)), _nueva(_ids(2, 20))
    assert mod.fusionar_reglas([nueva], [previa]) == ([nueva], [], 0)
    assert mod.repetidos([nueva], [previa["texto"]], [], [previa]) == ([nueva], {})
    a, b = _nueva(_ids(mod.URS_MAX - 1)), _nueva(_ids(2, 20))
    nuevos, desc = mod.repetidos([a, b], [], [], [])
    assert nuevos == [a, b] and desc == {} and len(a["campos"]["urs_origen"]) == mod.URS_MAX - 1
    a, b = _nueva(["URS-001"]), _nueva(["URS-002"])
    nuevos, desc = mod.repetidos([a, b], [], [], [])
    assert nuevos == [a] and desc == {"regla_repetida_unida": 1} and a["campos"]["urs_origen"] == ["URS-001", "URS-002"]


def test_una_regla_descartada_por_la_persona_no_recibe_urs():
    previa, nueva = _regla(["URS-001"], estado="descartado"), _nueva(["URS-002"])
    assert mod.fusionar_reglas([nueva], [previa]) == ([nueva], [], 0)


def test_si_no_se_puede_escribir_la_fila_la_regla_nueva_se_conserva():
    nueva = _nueva(["URS-002"])
    items, n = trabajo.unir_vinculos(mod.fusionar_reglas, [nueva], [_regla(["URS-001"])], lambda *a: False)
    assert items == [nueva] and n == 0


def test_dentro_de_una_respuesta_tampoco_se_corta_la_union(monkeypatch):
    monkeypatch.setattr(mod, "URS_MAX", 1)
    paquete = tl.paquete_con_paginas()
    v = tl.ver([tl.regla(), tl.regla(urs_origen=["URS-002"])], paquete=paquete)
    assert [i["campos"]["urs_origen"] for i in v["items"]] == [["URS-001"], ["URS-002"]] and v["descartados"] == {}


def _guion_reglas():
    salidas = guion_frs()
    base = "se arma el identificador con el prefijo del sector y un correlativo"
    for k, urs, ref, texto in ((0, "URS-001", "{DOC}:aaaa000000000002", base),
                               (1, "URS-003", "{DOC}:aaaa000000000003", base + " al dar de alta cada registro")):
        salidas[k]["requisitos"].append(req("regla", texto, (urs,),
                                            [{"tipo": "manual", "ref": ref}], rotulo="Identificador de registro",
                                            entradas="prefijo del sector y correlativo", resultado="identificador único del registro"))
    return salidas


@pytest.fixture(scope="module")
def srv_reglas():
    yield from _fixture(_guion_reglas())


def test_entre_tandas_la_regla_conserva_los_urs_de_las_dos(srv_reglas):
    s = srv_reglas
    pid = listo(s)
    # dos items distintos del manual en la misma pagina: es el mismo lugar
    dep = json.loads(sql(s, "SELECT depuracion_json FROM lector_levantamientos WHERE project_id = ?", (pid,))[0]["depuracion_json"])
    dep["items"][2].update(pagina=dep["items"][1]["pagina"], paginas=[dep["items"][1]["pagina"]])
    con = _con(s.db_path)
    con.isolation_level = None
    con.execute("UPDATE lector_levantamientos SET depuracion_json = ? WHERE project_id = ?", (json.dumps(dep), pid))
    con.close()
    tid = crear(s, pid)
    assert esperar(s, pid, tid)["estado"] == "listo"
    reglas = [f for f in propuesta(s, pid, tid)["filas"] if f["clase"] == "regla"]
    assert [f["campos"]["urs_origen"] for f in reglas] == [["URS-001", "URS-003"]]
    assert reglas[0]["texto"].endswith("al dar de alta cada registro")          # queda la mas completa, tambien en la fila que ya estaba
    filas = aceptar_todo(s, pid, tid)
    r = guardar(s, pid, tid, len(filas))
    assert r.status_code == 200, r.text
    doc = json.loads(sql(s, "SELECT json_data FROM documents WHERE project_id = ? AND doc_type = 'FRS'", (pid,))[0]["json_data"])
    assert tl.seccion(doc, dfr.TITULO_REGLAS)["filas"][0][4] == "URS-001 | URS-003"
    assert set(doc["origenesPorRequisito"]) >= {"FRS-001", "FRS-IF-001"}


# ── 4. textos ────────────────────────────────────────────────────────────────

def test_el_proposito_y_los_criterios_dicen_como_se_comporta_el_sistema():
    doc = tf.armar()["documento"]
    proposito = " ".join(b["texto"] for b in tl.seccion(doc, "PROPÓSITO")["bloques"])
    criterios = " ".join(f[1] for f in tl.seccion(doc, dfr.TITULO_CRITERIOS)["filas"])
    todo = proposito + " " + criterios
    assert "no CÓMO" not in todo and "(no " not in criterios
    assert "cómo se espera que el sistema" in proposito and "cálculos y las reglas" in proposito and "cuando las fuentes los documentan" in proposito
    assert "No es obligatorio un requisito por cada URS" in proposito and "trazabilidad" in proposito
    assert "Cada FRS describe cómo se espera que el sistema se comporte" in criterios
