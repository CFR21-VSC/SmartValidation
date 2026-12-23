"""Control `tarea_de_persona_como_funcion`: una tarea de una persona o una regla de un procedimiento redactada como funcion del sistema.
Senal A (la funcion que cita solo figura en pasos fuera del sistema) y senal B (cita solo procedimientos sin respaldo del sistema y la fuente pone a
una persona como sujeto). Sin correccion: volver a editar o guardar igual. La Familia de `cita_incompleta` va primero. Datos inventados."""
import copy
import json
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

import test_redactor_urs_documento as tu  # noqa: E402
from agentes import redactor_afirmaciones as af, redactor_urs_autoverificar as ua, redactor_urs_modelo as um  # noqa: E402
from agentes import redactor_frs_autoverificar as fa  # noqa: E402

TAREA, CITA, FALLO = "tarea_de_persona_como_funcion", "cita_incompleta", "autoverificacion_fallo"
SOP_C = [{"tipo": "manual", "ref": "d2:c"}]
FUERA_B = [{"tipo": "manual", "ref": "d1:b"}]


def _paquete(detalles=None, fuera_funciones=(), dentro_funciones=()):
    """El paquete de prueba del URS: d1 es un manual (MAN), d2 un procedimiento (SOP-USO); P7 es un paso dentro del sistema y P8 uno fuera."""
    pq = copy.deepcopy(tu.PAQUETE)
    for ref, detalle in (detalles or {}).items():
        for d in pq["documentos"]:
            for i in d["items"]:
                if i["ref"] == ref.replace("_", ":"):
                    i["detalle"] = detalle
    pq["mapa"]["pasos"][0]["funciones"] = list(dentro_funciones)
    pq["mapa"]["pasos"].append({"id": "P8", "orden": 2, "proceso": "Entregar", "quien": "Operador", "donde": "Mostrador", "fuera_sistema": True,
                                "dato": None, "dato_accion": None, "decision": None, "siguientes": [], "es_inicio": False, "es_fin": True,
                                "funciones": list(fuera_funciones)})
    return pq


def _it(texto, origenes, clase="funcional", ident="i1", **extra):
    return {"id": ident, "clase": clase, "orden": 1, "estado": "aceptado", "texto": texto, "origenes": origenes, "campos": {}, **extra}


def _hallazgos(modulo, paquete, items, ids=None):
    ctx = {"paquete": paquete, "ids": ids or {it["id"]: "URS-001" for it in items}, "items": items, "fixes": {}}
    return modulo.terminos(ctx), ctx["fixes"]


def _urs(texto, paquete, origenes, **kw):
    return _hallazgos(ua, paquete, [_it(texto, origenes, **kw)])


DET_A = "El analista registra la baja de cada muestra."          # la fuente pone a una persona como sujeto (la senal A lo exige)
SOP_HUMANO = "El Responsable de calidad debe liberar cada muestra dentro de 48 horas."
TEXTO_B = "Liberar cada muestra dentro de 48 horas"


# ── señal A ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_paso_fuera_del_sistema_sobre_la_funcion_que_cita_da_hallazgo():
    hs, _ = _urs("Registrar la baja de cada muestra", _paquete({"d1_b": DET_A}, fuera_funciones=["d1:b"]), FUERA_B)
    assert (TAREA, "URS-001") in hs


def test_funcion_con_un_paso_dentro_del_sistema_no_da_hallazgo():
    pq = _paquete({"d1_b": DET_A}, fuera_funciones=["d1:b"], dentro_funciones=["d1:b"])
    hs, _ = _urs("Registrar la baja de cada muestra", pq, FUERA_B)
    assert not [h for h in hs if h[0] == TAREA]


def test_la_senal_a_exige_un_rol_con_verbo_de_persona_en_la_fuente_citada():
    sin = _paquete({"d1_b": "La baja de cada muestra queda anotada."}, fuera_funciones=["d1:b"])
    hs, _ = _urs("Registrar la baja de cada muestra", sin, FUERA_B)
    assert not [h for h in hs if h[0] == TAREA]
    con = _paquete({"d1_b": DET_A}, fuera_funciones=["d1:b"])
    hs, _ = _urs("Registrar la baja de cada muestra", con, FUERA_B)
    assert (TAREA, "URS-001") in hs


def test_interfaz_que_el_manual_dice_con_el_sistema_como_sujeto_en_un_paso_fuera_del_sistema_no_da_hallazgo():
    pq = _paquete({"d1_b": "El sistema envía cada resultado al equipo externo. El analista recibe el aviso."}, fuera_funciones=["d1:b"])
    hs, _ = _urs("Enviar cada resultado al equipo externo", pq, FUERA_B)
    assert not [h for h in hs if h[0] == TAREA]


def test_con_un_paso_dentro_del_sistema_citado_o_con_ficha_la_senal_a_calla():
    pq = _paquete({"d1_b": DET_A}, fuera_funciones=["d1:b"])
    for og in (FUERA_B + [{"tipo": "mapa", "ref": "P7"}], FUERA_B + [{"tipo": "ficha", "ref": "roles_usuarios"}]):
        hs, _ = _urs("Registrar la baja de cada muestra", pq, og, clase="no_funcional")
        assert not [h for h in hs if h[0] == TAREA], og
    hs, _ = _urs("Registrar la baja de cada muestra", pq, FUERA_B + [{"tipo": "mapa", "ref": "P8"}])      # citar el paso fuera no la anula
    assert (TAREA, "URS-001") in hs


def test_si_el_paquete_no_trae_funciones_en_los_pasos_la_senal_a_calla():
    pq = _paquete({"d1_b": DET_A}, fuera_funciones=["d1:b"])
    for p in pq["mapa"]["pasos"]:
        p.pop("funciones")
    hs, _ = _urs("Registrar la baja de cada muestra", pq, FUERA_B)
    assert not [h for h in hs if h[0] == TAREA]


# ── señal B ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_sop_unico_con_sujeto_humano_y_sin_respaldo_da_hallazgo():
    hs, fixes = _urs(TEXTO_B, _paquete({"d2_c": SOP_HUMANO}), SOP_C)
    assert (TAREA, "URS-001") in hs and not [h for h in hs if h[0] == CITA]
    assert not fixes                                                                       # sin correccion: reescribir un requisito es contenido


def test_sop_con_sujeto_sistema_no_da_hallazgo():
    hs, _ = _urs(TEXTO_B, _paquete({"d2_c": "El sistema debe liberar cada muestra dentro de 48 horas."}), SOP_C)
    assert not [h for h in hs if h[0] == TAREA]
    hs, _ = _urs(TEXTO_B, _paquete({"d2_c": "El Responsable de calidad debe liberar cada muestra dentro de 48 horas en la aplicación."}), SOP_C)
    assert not [h for h in hs if h[0] == TAREA]


def test_sop_con_redaccion_impersonal_no_da_hallazgo():
    hs, _ = _urs(TEXTO_B, _paquete({"d2_c": "Se libera cada muestra dentro de 48 horas."}), SOP_C)
    assert not [h for h in hs if h[0] == TAREA]


def test_un_manual_que_no_es_procedimiento_no_se_juzga_por_la_senal_b():
    hs, _ = _urs(TEXTO_B, _paquete({"d1_b": SOP_HUMANO}), FUERA_B)
    assert not [h for h in hs if h[0] == TAREA]


def test_sop_unico_pero_el_concepto_esta_en_el_manual_da_cita_incompleta_no_tarea():
    pq = _paquete({"d2_c": SOP_HUMANO, "d1_b": "El supervisor libera cada muestra dentro de 48 horas desde la aplicación."})
    hs, fixes = _urs(TEXTO_B + " por el supervisor", pq, SOP_C)
    assert (CITA, "URS-001") in hs and not [h for h in hs if h[0] == TAREA]
    assert fixes[(CITA, "URS-001")]["aplicar"] == [("origen", "i1", "manual", "d1:b")]


def test_si_el_concepto_esta_en_una_fuente_que_no_es_de_procedimiento_aunque_no_falte_ninguna_clave_calla():
    pq = _paquete({"d2_c": SOP_HUMANO, "d1_b": "Liberar cada muestra con etiqueta de temperatura desde la aplicación."})
    hs, _ = _urs(TEXTO_B + " con etiqueta de temperatura", pq, SOP_C)      # lo que el item agrega (etiqueta, temperatura) lo trae el manual, no el SOP
    assert not [h for h in hs if h[0] == TAREA]


def test_ficha_o_paso_citado_anula_la_senal_b():
    pq = _paquete({"d2_c": SOP_HUMANO})
    for og in (SOP_C + [{"tipo": "ficha", "ref": "roles_usuarios"}], SOP_C + [{"tipo": "mapa", "ref": "P7"}]):
        hs, _ = _urs(TEXTO_B, pq, og, clase="no_funcional")
        assert not [h for h in hs if h[0] == TAREA], og


def test_la_funcion_que_un_paso_dentro_del_sistema_respalda_anula_la_senal_b():
    hs, _ = _urs(TEXTO_B, _paquete({"d2_c": SOP_HUMANO}, dentro_funciones=["d2:c"]), SOP_C)
    assert not [h for h in hs if h[0] == TAREA]


# ── la precedencia por solapamiento cuenta solo lo que la fuente citada no trae; «modulo» pone al sistema como sujeto ───────────────────
def test_senal_b_marca_aunque_otra_funcion_del_manual_comparta_vocabulario_con_lo_que_la_cita_ya_trae():
    detalle = "El analista registra cada muestra con el doble de cantidad."
    pq = _paquete({"d2_c": detalle, "d1_a": "Alta de cada muestra: registrar la muestra con su cantidad y su doble control."})
    hs, _ = _urs("Registrar cada muestra con el doble de cantidad", pq, SOP_C)
    assert (TAREA, "URS-001") in hs and not [h for h in hs if h[0] == CITA]


def test_si_el_item_agrega_vocabulario_que_otra_funcion_del_manual_trae_la_precedencia_calla():
    pq = _paquete({"d2_c": "El analista registra cada muestra recibida.", "d1_a": "Alta de cada muestra: control de temperatura y etiquetado del frasco."})
    hs, _ = _urs("Registrar cada muestra con control de temperatura y etiquetado", pq, SOP_C)
    assert not [h for h in hs if h[0] == TAREA]


def test_un_procedimiento_que_dice_que_el_operador_registra_en_el_modulo_no_da_hallazgo():
    pq = _paquete({"d2_c": "El operador registra cada muestra en el módulo de recepción."})
    hs, _ = _urs("Registrar cada muestra en el módulo de recepción", pq, SOP_C)
    assert not [h for h in hs if h[0] == TAREA]
    pq2 = _paquete({"d2_c": "El operador registra cada muestra en el modulo de recepcion."})
    hs, _ = _urs("Registrar cada muestra en el modulo de recepcion", pq2, SOP_C)
    assert not [h for h in hs if h[0] == TAREA]


# ── lo que no se juzga, la forma del hallazgo y las fallas ─────────────────────────────────────────────────────────────
def test_punto_abierto_y_descartado_no_se_juzgan():
    pq = _paquete({"d1_b": DET_A}, fuera_funciones=["d1:b"])
    hs, _ = _hallazgos(ua, pq, [_it("Las fuentes difieren sobre la baja de cada muestra", FUERA_B, clase="punto_abierto"),
                                _it("Registrar la baja de cada muestra", FUERA_B, ident="i2", estado="descartado")], ids={"i1": "URS-001", "i2": "URS-002"})
    assert not [h for h in hs if h[0] == TAREA]


def test_hallazgo_sin_correccion_y_sin_texto_en_donde():
    pq = _paquete({"d1_b": "El analista registra la baja de cada muestra en el CANARIO-7741."}, fuera_funciones=["d1:b"])
    hs, fixes = _urs("Registrar la baja de cada muestra", pq, FUERA_B)
    assert [h for h in hs if h[0] == TAREA] == [(TAREA, "URS-001")] and not [k for k in fixes if k[0] == TAREA]
    assert "canario" not in json.dumps(hs).lower()


def test_si_el_calculo_de_un_item_falla_el_item_da_el_hallazgo_de_no_se_pudo_verificar_con_su_id(monkeypatch):
    def roto(_fila, _paquete):
        raise RuntimeError("falla de prueba")
    roto_cfg = af.Tarea(cita=ua.CITA, origenes_de=roto, texto_de=ua.TAREA.texto_de)
    ctx = {"paquete": _paquete(), "ids": {"i1": "URS-001"}, "items": [_it("Registrar la baja de cada muestra", FUERA_B)], "fixes": {}}
    assert af.hallazgos_de_tarea(ctx, roto_cfg) == [(FALLO, "URS-001")]


# ── FRS: se apoya en lo heredado del URS, sin funciones en sus pasos ──────────────────────────────────────────────────────
def test_requisito_frs_hereda_la_tarea_de_persona_del_urs():
    import test_redactor_frs_herencia_citas as th
    pq = copy.deepcopy(th.PAQUETE)
    pq["documentos"][0]["sigla"] = "SOP-USO"                               # lo que el URS citaba es un procedimiento
    for i in pq["documentos"][0]["items"]:
        i["detalle"] = "El Responsable de calidad debe registrar cada muestra con su código único."
    next(r for r in pq["urs"]["requisitos"] if r["id"] == "URS-002")["fuente"] = "SOP-USO §4.5 (pág. 6)"    # URS-002 cita solo ese item
    fila = th.item(urs=("URS-002",), origenes=[])
    fila["texto"] = "Registrar cada muestra con su código único"
    ctx = {"paquete": pq, "ids": {fila["id"]: "FRS-001"}, "items": [fila], "fixes": {}}
    assert af.hallazgos_de_tarea(ctx, fa.TAREA) == [(TAREA, "FRS-001")]
    for p in pq["mapa"]["pasos"]:
        assert "funciones" not in p                                        # el FRS no trae las funciones de los pasos: la senal A calla


def test_frs_sin_funciones_en_pasos_no_emite_la_senal_a():
    import test_redactor_frs_herencia_citas as th
    pq = copy.deepcopy(th.PAQUETE)
    for p in pq["mapa"]["pasos"]:
        p["fuera_sistema"] = True
    fila = th.item(urs=("URS-001",), origenes=[])
    ctx = {"paquete": pq, "ids": {fila["id"]: "FRS-001"}, "items": [fila], "fixes": {}}
    assert af.hallazgos_de_tarea(ctx, fa.TAREA) == []


# ── el mensaje al modelo del URS marca solo los items cuya funcion el proceso hace fuera del sistema ─────────────────────────
def _tanda(pq, refs):
    return {"id": "T01", "clase": "funcional", "grupo": "Muestras", "items": refs, "pasos": [], "existentes": []}


def test_el_mensaje_al_modelo_lleva_la_marca_solo_en_los_items_que_corresponden():
    pq = _paquete(fuera_funciones=["d1:b", "d1:a"], dentro_funciones=["d1:a"])        # d1:b solo fuera; d1:a fuera y dentro; d2:c en ninguno
    msg = um.mensaje_usuario(_tanda(pq, ["d1:a", "d1:b", "d2:c"]), pq)
    marcados = [l for l in msg.splitlines() if l.startswith("<item ") and 'fuera_sistema="si"' in l]
    assert len(marcados) == 1 and 'ref="d1:b"' in marcados[0]
    assert msg.count("<item ") == 3
    assert 'fuera_sistema' not in um.mensaje_usuario(_tanda(tu.PAQUETE, ["d1:a", "d1:b"]), tu.PAQUETE)     # sin pasos fuera, ninguna marca


def test_las_instrucciones_del_urs_explican_la_marca_y_la_regla_de_tarea_de_persona():
    with open(os.path.join(os.path.dirname(AQUI), "agentes", "prompts", "redactor_urs.sistema.txt"), encoding="utf-8") as f:
        t = f.read()
    assert 'fuera_sistema="si"' in t and "no es una función del sistema" in t and "Citá siempre la fuente que contiene cada rol" in t


# ── de punta a punta por las rutas reales: 422 con el hallazgo (sin correccion) -> «Guardar igual» -> 200 ──────────────────
from test_lector_rutas import auditoria, pedir, sql  # noqa: E402
from test_redactor_urs_rutas import GUION_OK, _fixture, guardar_req, listo_y_aceptado, nuevo, salida_tanda, sembrar  # noqa: E402

DETALLE_SOP = "El Responsable de calidad debe aprobar cada informe antes de su liberación."


def _guion():
    g = [salida_tanda(1), salida_tanda(2), salida_tanda(3)]
    g[1]["requisitos"][0]["texto"] = "Aprobar cada informe antes de su liberación"
    return g


@pytest.fixture(scope="module")
def srv_tarea():
    yield from _fixture(_guion())


def _proyecto_con_procedimiento(s):
    pid = nuevo(s)
    sembrar(s, pid, urs=False, detalles={2: DETALLE_SOP})
    con = __import__("sqlite3").connect(s.db_path)
    try:
        con.execute("UPDATE lector_documentos SET codigo = 'SOP-USO-LIMS-001', codigo_clave = 'sop-uso-lims-001' WHERE project_id = ?", (pid,))
        con.commit()
    finally:
        con.close()
    return pid


def test_ruta_tarea_de_persona_frena_sin_correccion_y_guardar_igual_la_deja_registrada(srv_tarea):
    s = srv_tarea
    pid = _proyecto_con_procedimiento(s)
    tid = listo_y_aceptado(s, pid, modo="nuevo")
    r = guardar_req(s, pid, tid)
    assert r.status_code == 422 and r.json()["reason"] == "autoverificacion", r.text
    assert r.json()["hallazgos"] == [{"codigo": TAREA, "donde": "URS-002"}]            # sin «correccion» y sin texto de las fuentes
    assert "responsable" not in r.text.lower()
    r2 = guardar_req(s, pid, tid, corregir=[{"codigo": TAREA, "donde": "URS-002"}])    # no hay correccion que aplicar: el hallazgo sigue frenando
    assert r2.status_code == 422, r2.text
    r3 = guardar_req(s, pid, tid, autoverificacion_aceptada=[{"codigo": TAREA, "donde": "URS-002"}])
    assert r3.status_code == 200, r3.text
    doc = pedir(s, "adm_a", "GET", f"/api/projects/{pid}/documents/URS").json()
    assert "URS-002" in json.dumps(doc) and TAREA in json.dumps(doc)
    assert "responsable" not in json.dumps(auditoria(s, pid)).lower()
