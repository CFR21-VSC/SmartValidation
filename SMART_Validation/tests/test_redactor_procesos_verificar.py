"""V1-V4: la autoverificacion de los documentos con varios procesos. Sin `calificado` no agrega nada."""
import pytest

from agentes import redactor_procesos_verificar as pv
from agentes.redactor_base_autoverificar import generico


def _ctx(filas, *, calificado=True, items=None, ids=None, base=None):
    doc = {"secciones": [{"tipo": "tabla", "titulo": "T", "filas": filas}]}
    paquete = {"mapa": {"pasos": [{"id": "PR1.P1"}, {"id": "PR1.P2"}, {"id": "PR2.P1"}, {"id": "PR2.P3"}]},
               "procesos": [{"codigo": "PR1", "funciones": ["F1", "F2"]}, {"codigo": "PR2", "funciones": ["F2"]}],
               "procesos_no_incluidos": [{"codigo": "PR3", "motivo": "proceso_sin_mapa"}]}
    if calificado:
        paquete["calificado"] = True
    return {"doc": doc, "paquete": paquete, "base": base, "items": items or [], "ids": ids or {}, "g": generico()}


def _c(*filas, **kw):
    return pv.citas(_ctx([[f] for f in filas], **kw))


def test_v1_una_cita_calificada_valida_no_da_hallazgos():
    assert _c("Mapa PR2 P3", "Mapa PR1 P1") == []


def test_v1_un_paso_que_no_existe_bloquea():
    assert _c("Mapa PR2 P9") == [("ref_mapa_inexistente", "PR2.P9")]


def test_v2_una_cita_sin_prefijo_con_varios_procesos_es_ambigua():
    assert _c("Mapa P3") == [("ref_mapa_ambigua", "P3")]


def test_v2_dos_P3_en_un_requisito_se_ven_cada_una():
    assert _c("Mapa PR1 P1 y Mapa P1") == [("ref_mapa_ambigua", "P1")]


def test_v2_el_texto_que_ya_traia_el_documento_base_no_se_imputa():
    base = {"secciones": [{"tipo": "tabla", "filas": [["Mapa P1"]]}]}
    assert _c("Mapa P1", base=base) == []


def test_v4_un_proceso_archivado_o_desconocido_no_se_cita():
    assert _c("Mapa PR3 P1", "ver PR7") == [("proceso_no_incluido_citado", "PR3"), ("proceso_no_incluido_citado", "PR7")]


def test_sin_calificado_no_agrega_nada():
    ctx = _ctx([["Mapa P3", "Mapa PR9 P1"]], calificado=False)
    assert pv.citas(ctx) == [] and pv.urs(ctx) == [] and pv.frs(ctx) == [] and pv.hlra(ctx) == []


def _it(rid, *origenes):
    return {"req_id": rid, "origenes": [{"tipo": t, "ref": r} for t, r in origenes]}


def test_v3_una_funcion_transversal_cita_un_paso_de_cada_proceso():
    ctx = _ctx([], items=[_it("r1", ("manual", "F2"), ("mapa", "PR1.P1"))], ids={"r1": "URS-001"})
    assert ("transversal_sin_paso_de_proceso", "URS-001") in pv.urs(ctx)
    ctx = _ctx([], items=[_it("r1", ("manual", "F2"), ("mapa", "PR1.P1"), ("mapa", "PR2.P3"))], ids={"r1": "URS-001"})
    assert pv.urs(ctx) == []


def test_v3_un_paso_de_un_proceso_ajeno_a_la_funcion():
    ctx = _ctx([], items=[_it("r1", ("manual", "F1"), ("mapa", "PR2.P3")), _it("r2", ("mapa", "PR2.P1"))], ids={"r1": "URS-001"})
    assert pv.urs(ctx) == [("paso_de_otro_proceso", "URS-001")]


def test_v4_un_proceso_incluido_sin_requisitos():
    ctx = _ctx([], items=[_it("r1", ("manual", "F1"), ("mapa", "PR1.P1"))], ids={"r1": "URS-001"})
    assert pv.urs(ctx) == [("proceso_sin_requisitos", "PR2")]


def test_v4_los_fuera_de_alcance_no_cuentan_como_cobertura():
    it = _it("r1", ("mapa", "PR2.P1"))
    it["fuera_alcance"] = True
    ctx = _ctx([], items=[it, _it("r2", ("mapa", "PR1.P1"))])
    assert pv.urs(ctx) == [("proceso_sin_requisitos", "PR2")]


def test_v4_hlra_cada_proceso_incluido_aparece():
    assert pv.hlra(_ctx([["Proceso PR1"]])) == [("proceso_no_reflejado", "PR2")]
    assert pv.hlra(_ctx([["Proceso PR1", "Proceso PR2"]])) == []


def test_los_hallazgos_son_codigos_cerrados_sin_texto():
    import re
    ctx = _ctx([["Mapa P3 frase libre", "Mapa PR3 P1 texto"]])
    for c, d in pv.frs(ctx):
        assert re.fullmatch(r"[a-z_]+", c) and re.fullmatch(r"[A-Z0-9.]{1,12}", d)
