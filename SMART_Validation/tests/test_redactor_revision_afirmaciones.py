"""Revision independiente de afirmaciones (I1-I4, M1-M7, C37): el control de tarea de persona no calla en silencio, las palabras comunes y la
coordinacion solo valen con la fuente citada, la correccion de cita excluye puntos abiertos, otros procesos y fuentes que no sirven al rol con
accion, y el cache de raices se comparte. Datos inventados."""
import copy
import dataclasses
import os
import sys

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

import test_redactor_urs_documento as tu  # noqa: E402
from agentes import redactor_afirmaciones as af, redactor_base_autoverificar as av, redactor_base_guardar as bg  # noqa: E402
from agentes import redactor_perfil_urs, redactor_urs_autoverificar as ua  # noqa: E402

CITA, ACTOR, TERMINO, TAREA, FALLO = "cita_incompleta", "actor_sin_fuente", "termino_sin_fuente", "tarea_de_persona_como_funcion", "autoverificacion_fallo"
MANUAL_A = [{"tipo": "manual", "ref": "d1:a"}]
FUERA_B = [{"tipo": "manual", "ref": "d1:b"}]
DET_A = "El analista registra la baja de cada muestra."


def _paquete(**detalles):
    pq = copy.deepcopy(tu.PAQUETE)
    pq["mapa"]["pasos"][0]["quien"] = "Operador"
    for ref, detalle in detalles.items():
        for d in pq["documentos"]:
            for i in d["items"]:
                if i["ref"] == ref.replace("_", ":"):
                    i["detalle"] = detalle
    return pq


def _it(texto, origenes=None, clase="funcional", ident="i1", **extra):
    return {"id": ident, "clase": clase, "orden": 1, "estado": "aceptado", "texto": texto, "origenes": MANUAL_A if origenes is None else origenes,
            "campos": {}, **extra}


def _punto(origenes, ident="p1"):
    return {"id": ident, "clase": "punto_abierto", "orden": 2, "estado": "aceptado", "texto": "Las fuentes difieren sobre el alta de muestras",
            "origenes": origenes, "campos": {}}


def _hallazgos(paquete, items):
    ctx = {"paquete": paquete, "ids": {it["id"]: "URS-00" + str(n) for n, it in enumerate(items, 1)}, "items": items, "fixes": {}}
    return ua.terminos(ctx), ctx["fixes"]


def _tarea_pq(**extra):
    """Senal A: d1:b solo figura en un paso fuera del sistema (P8) y la fuente pone a una persona como sujeto."""
    pq = _paquete(d1_b=DET_A, **extra)
    pq["mapa"]["pasos"].append({"id": "P8", "orden": 2, "proceso": "Entregar", "quien": "Operador", "donde": "Mostrador", "fuera_sistema": True,
                                "dato": None, "dato_accion": None, "decision": None, "siguientes": [], "es_inicio": False, "es_fin": True,
                                "funciones": ["d1:b"]})
    return pq


def _hallazgos_tarea(tarea, pq, it):
    ctx = {"paquete": pq, "ids": {it["id"]: "URS-001"}, "items": [it], "fixes": {}}
    return af.hallazgos_de_tarea(ctx, tarea)


# ── I1: la excepcion sube y el item da autoverificacion_fallo ────────────────────────────────────────────────────────
def _falla_desde(n):
    llamadas = {"n": 0}

    def texto_de(o, paquete):
        llamadas["n"] += 1
        if llamadas["n"] >= n:
            raise RuntimeError("boom")
        return ua.TAREA.texto_de(o, paquete)
    return texto_de


def test_i1_texto_de_que_lanza_al_buscar_oraciones_da_fallo_y_no_silencio():
    tarea = dataclasses.replace(ua.TAREA, texto_de=_falla_desde(1))
    hs = _hallazgos_tarea(tarea, _tarea_pq(), _it("Registrar la baja de cada muestra", FUERA_B))
    assert hs == [(FALLO, "URS-001")]


def test_i1_texto_de_que_lanza_al_restar_raices_da_fallo():
    tarea = dataclasses.replace(ua.TAREA, texto_de=_falla_desde(2))      # la primera lectura (oraciones) sale bien; la segunda (restar raices) falla
    hs = _hallazgos_tarea(tarea, _tarea_pq(), _it("Registrar la baja de cada muestra", FUERA_B))
    assert hs == [(FALLO, "URS-001")]


def test_i1_ya_citados_que_lanza_en_la_tarea_da_fallo():
    cita = dataclasses.replace(ua.CITA, ya_citados=lambda f, p: (_ for _ in ()).throw(RuntimeError("boom")))
    tarea = dataclasses.replace(ua.TAREA, cita=cita)
    hs = _hallazgos_tarea(tarea, _tarea_pq(), _it("Registrar la baja de cada muestra", FUERA_B))
    assert hs == [(FALLO, "URS-001")]


# ── I2: las palabras comunes salen solo de las fuentes citadas ───────────────────────────────────────────────────────
def test_i2_una_palabra_comun_de_otra_fuente_no_apaga_una_sigla_real():
    pq = _paquete(d1_b="Los reportes se emiten una vez por mes.")
    hs, _ = _hallazgos(pq, [_it("Enviar los resultados al MES")])
    assert [h for h in hs if h[0] in (CITA, TERMINO)], hs


def test_i2_la_palabra_comun_de_la_fuente_citada_sigue_callando():
    pq = _paquete(d1_a="El valor queda dentro del rango definido.")
    hs, _ = _hallazgos(pq, [_it("Marcar el estado como DENTRO")])
    assert not [h for h in hs if h[0] in (CITA, TERMINO)], hs


# ── I3: la coordinacion exige a la vecina en la fuente citada ────────────────────────────────────────────────────────
def test_i3_una_sigla_permitida_como_vecina_no_respalda_a_otra():
    assert af.claves_sin_fuente("Avisar para QA y LIMS", "") == [("sigla", "lims")]
    assert af.claves_sin_fuente("Avisar para QA y LIMS", "El aviso llega a LIMS") == []
    assert af.claves_sin_fuente("Avisar a DENTRO o FUERA", "La pantalla muestra DENTRO") == []


# ── I4: la correccion no propone puntos abiertos ni pasos de otro proceso ────────────────────────────────────────────
def test_i4_un_origen_que_es_postura_de_un_punto_abierto_no_se_propone_ni_se_aplica():
    pq = _paquete(d1_b="El supervisor aprueba cada baja de muestra.")
    texto = "El supervisor aprueba cada alta de muestra"
    _hs, fixes = _hallazgos(pq, [_it(texto)])
    assert (CITA, "URS-001") in _hs and fixes                                                    # sin el punto abierto, se propone
    items = [_it(texto), _punto([{"tipo": "manual", "ref": "d1:b"}])]
    hs, fixes = _hallazgos(pq, items)
    assert (CITA, "URS-001") in hs and not fixes
    nuevas = av.aplicar_origenes(items, [("origen", "i1", "manual", "d1:b")], pq, redactor_perfil_urs.PERFIL)
    assert nuevas[0]["origenes"] == MANUAL_A


def _pq_dos_procesos():
    pq = _paquete()
    base = pq["mapa"]["pasos"][0]
    pq["mapa"]["pasos"] = [{**base, "id": "PR1.P7", "donde": "LIMS"}, {**base, "id": "PR2.P7", "donde": "equipo ZEBRA"}]
    pq["calificado"] = True
    pq["procesos"] = [{"codigo": "PR1", "funciones": ["d1:a"]}, {"codigo": "PR2", "funciones": []}]
    return pq


def test_i4_un_paso_de_otro_proceso_no_se_propone_ni_se_aplica():
    pq = _pq_dos_procesos()
    it = _it("Enviar cada resultado al equipo ZEBRA")                                              # cita d1:a, que es del proceso PR1
    hs, fixes = _hallazgos(pq, [it])
    assert (CITA, "URS-001") in hs and not fixes
    nuevas = av.aplicar_origenes([it], [("origen", "i1", "mapa", "PR2.P7")], pq, redactor_perfil_urs.PERFIL)
    assert nuevas[0]["origenes"] == it["origenes"]
    pq["procesos"] = pq["procesos"][:1]                                                           # con un solo proceso no hay otro proceso
    _hs, fixes = _hallazgos(pq, [it])
    assert fixes[(CITA, "URS-001")]["aplicar"] == [("origen", "i1", "mapa", "PR2.P7")]


# ── M1: ya_citados que lanza en analizar_item deja el resultado sin correccion ───────────────────────────────────────
def test_m1_ya_citados_que_lanza_no_ofrece_correccion():
    pq = _paquete(d1_b="El supervisor aprueba cada baja de muestra.")
    it = _it("El supervisor aprueba cada alta de muestra")
    assert af.analizar_item(it, pq, ua.CITA, {})["fix"] is not None
    cfg = dataclasses.replace(ua.CITA, ya_citados=lambda f, p: (_ for _ in ()).throw(RuntimeError("boom")))
    ev = af.analizar_item(it, pq, cfg, {})
    assert ev["cita"] and ev["fix"] is None


# ── M2: la clave solo en una fuente de un tipo que el item no puede citar es el hallazgo viejo ───────────────────────
def test_m2_la_clave_solo_en_la_ficha_para_un_funcional_es_actor_sin_fuente():
    pq = _paquete()
    pq["ficha"].pop("interfaces")
    hs, fixes = _hallazgos(pq, [_it("Mostrar la lista visible para el analista")])
    assert (ACTOR, "URS-001") in hs and not [h for h in hs if h[0] == CITA] and not fixes
    hs, _ = _hallazgos(pq, [_it("Mostrar la lista visible para el analista", clase="no_funcional")])
    assert (CITA, "URS-001") in hs


# ── M3: la auditoria cuenta lo efectivamente aplicado ────────────────────────────────────────────────────────────────
def test_m3_se_cuentan_las_correcciones_que_dejaron_de_ser_hallazgo_no_las_pedidas():
    pedidos = {("a", "1"), ("b", "2"), ("c", "3")}
    restan = {("b", "2")}
    assert bg.correcciones_aplicadas(pedidos, restan) == 2
    assert bg.correcciones_aplicadas(pedidos, pedidos) == 0


# ── M4: el sujeto humano usa el patron estricto de rol ───────────────────────────────────────────────────────────────
def test_m4_una_aprobacion_no_es_una_persona_sujeto():
    propios = {"aprob", "regis"}
    assert not af._sujeto_humano_en(["la aprobacion del lote debe quedar registrada"], propios)
    assert af._sujeto_humano_en(["el aprobador debe registrar la aprobacion"], propios)


# ── M5: un procedimiento se reconoce por una lista cerrada exacta de siglas ──────────────────────────────────────────
def test_m5_lista_cerrada_de_siglas_de_procedimiento():
    for s in ("SOP", "SOP-USO", "sop", "POE", "POE-12", "PNO", "PON", "POS", "INS", "IT", "IT-3", "INS2"):
        assert af._es_procedimiento(s), s
    for s in ("DOC", "MAN", "SOPORTE", "ITEM", "INSTALACION", "POEMA", "", None, "SOPA"):
        assert not af._es_procedimiento(s), s


def test_m5_la_senal_b_vale_con_poe_y_no_con_doc():
    sop = "El Responsable de calidad debe liberar cada muestra dentro de 48 horas."
    og = [{"tipo": "manual", "ref": "d2:c"}]
    it = _it("Liberar cada muestra dentro de 48 horas", og)
    for sigla, esperado in (("POE", True), ("DOC", False)):
        pq = _paquete(d2_c=sop)
        pq["documentos"][1]["sigla"] = sigla
        pq["mapa"]["pasos"].append({**pq["mapa"]["pasos"][0], "id": "P8", "fuera_sistema": True, "funciones": []})
        assert (af.tarea_de_persona(it, pq, ua.TAREA, {}) == "B") is esperado, sigla


# ── M6: el texto de la regla del prompt ──────────────────────────────────────────────────────────────────────────────
def test_m6_la_regla_del_prompt_dice_que_esa_u_otra_fuente():
    ruta = os.path.join(os.path.dirname(AQUI), "agentes", "prompts", "redactor_urs.sistema.txt")
    with open(ruta, encoding="utf-8") as f:
        t = f.read()
    assert "salvo que esa u otra fuente (manual o paso del proceso) diga que el sistema lo hace" in t
    assert "salvo que otra fuente (manual o paso del proceso)" not in t


# ── M7: las raices de cada unidad se calculan una vez y se reutilizan ────────────────────────────────────────────────
def test_m7_las_unidades_traen_sus_raices_y_aplicar_origenes_reutiliza_el_cache():
    pq = _paquete(d1_b="El supervisor aprueba cada baja de muestra.")
    cache = {}
    unidades = af._unidades_con_texto(cache, ua.CITA, pq)
    assert all(isinstance(u.get("tr"), (set, frozenset)) for u in unidades)
    antes = {id(u) for u in unidades}
    nuevas = av.aplicar_origenes([_it("El supervisor aprueba cada alta de muestra")], [("origen", "i1", "manual", "d1:b")], pq,
                                 redactor_perfil_urs.PERFIL, cache=cache)
    assert len(nuevas[0]["origenes"]) == 2
    assert {id(u) for u in af._unidades_con_texto(cache, ua.CITA, pq)} == antes


# ── C37: un rol con accion solo se completa con una fuente que comparta la accion o su objeto ────────────────────────
def test_c37_una_lista_de_roles_no_se_propone_para_un_rol_que_revisa():
    pq = _paquete(d1_b="El revisor y el analista deben tener acceso.")
    it = _it("El revisor revisa cada lote de reactivos")
    hs, fixes = _hallazgos(pq, [it])
    assert (CITA, "URS-001") in hs and not fixes
    assert av.aplicar_origenes([it], [("origen", "i1", "manual", "d1:b")], pq, redactor_perfil_urs.PERFIL)[0]["origenes"] == MANUAL_A


def test_c37_un_parrafo_sobre_un_boton_no_se_propone_para_un_analista_que_ingresa_valores():
    pq = _paquete(d1_b="El analista usa un botón y una macro para el cálculo.")
    it = _it("El analista ingresa los valores de cada reactivo")
    hs, fixes = _hallazgos(pq, [it])
    assert (CITA, "URS-001") in hs and not fixes
    assert av.aplicar_origenes([it], [("origen", "i1", "manual", "d1:b")], pq, redactor_perfil_urs.PERFIL)[0]["origenes"] == MANUAL_A


def test_c37_con_la_accion_o_el_objeto_compartido_si_se_propone():
    pq = _paquete(d1_b="El analista ingresa los valores en la grilla.")
    it = _it("El analista ingresa los valores de cada reactivo")
    _hs, fixes = _hallazgos(pq, [it])
    assert fixes[(CITA, "URS-001")]["aplicar"] == [("origen", "i1", "manual", "d1:b")]
    assert len(av.aplicar_origenes([it], [("origen", "i1", "manual", "d1:b")], pq, redactor_perfil_urs.PERFIL)[0]["origenes"]) == 2
    sin_accion = _it("Mostrar la lista visible para el analista")                                  # sin accion del rol: la regla no aplica
    pq2 = _paquete(d1_b="El analista usa un botón y una macro para el cálculo.")
    _hs, fixes = _hallazgos(pq2, [sin_accion])
    assert fixes
