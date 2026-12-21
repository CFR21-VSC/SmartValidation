"""Los lectores de datos de Alfa leen los documentos que arman los redactores: lector del motor (ids URS, brechas, factores), pack de coherencia,
lector de HLRA del redactor (funciones FC-NN, brechas GAP-NNN, documentos aplicables) e indice/nivel del HLRA. Datos inventados."""
import importlib
import os
import sys

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))

from agentes import redactor_urs_fuentes as fu  # noqa: E402
import test_redactor_hlra_documento as th  # noqa: E402
import test_redactor_numeracion_documentos as tn  # noqa: E402
import test_redactor_urs_documento as tu  # noqa: E402

motor = tu._motor()
lector = importlib.import_module(motor.__name__ + ".lector")
pack_de_coherencia = importlib.import_module(motor.__name__ + ".coherence_pack")


def test_el_lector_del_motor_lee_el_urs_completo_y_sin_problemas():
    for nombre, doc in tn.casos_urs().items():
        v = lector.leer(doc, "URS")
        res = tu.do.resumen_de(doc)
        leidos = [r.canonico for r in v.registros("requisitos")]
        assert sorted(leidos) == sorted(res["functionalIds"] + res["nonFunctionalIds"] + res["outOfScopeIds"]), nombre
        assert len(leidos) == res["identified"] and all(leidos) and len(set(leidos)) == len(leidos)
        assert [p.tipo for p in v.problemas] == [], nombre
        assert all(r.texto("descripcion") for r in v.registros("requisitos"))


def test_el_lector_del_motor_lee_el_hlra_con_brechas_y_factores():
    doc = tn.casos_hlra()["tres_brechas"]
    v = lector.leer(doc, "HLRA")
    assert [r.id_crudo for r in v.registros("brechas")] == ["GAP-001", "GAP-002", "GAP-003"]
    assert [r.id_crudo for r in v.registros("factores")] == ["S", "P", "D"]
    assert [p.tipo for p in v.problemas] == []
    r = th.do._motor().leer_hlra(doc)
    assert r["fueraDeRango"] == [] and r["escala"] == "v2" and r["declarado"] == r["nivel"]


def test_el_pack_de_coherencia_reconoce_los_ids_del_urs_y_del_hlra():
    urs, hlra = tn.casos_urs()["gamp4_completo"], tn.casos_hlra()["tres_brechas"]
    res = tu.do.resumen_de(urs)
    pack = pack_de_coherencia.build_coherence_pack({"URS": urs, "HLRA": hlra}, "P1", "RA")
    assert set(pack["validReferenceIds"]["allUrsIds"]) >= set(res["functionalIds"] + res["nonFunctionalIds"])
    assert pack["idInventory"]["URS"]["nextId"] == "URS-%03d" % (len(res["functionalIds"]) + res["outOfScope"] + 1)
    assert not pack.get("sequenceGaps")


def test_el_lector_del_redactor_lee_funciones_brechas_y_documentos_aplicables():
    hlra = tn.casos_hlra()["tres_brechas"]
    leido = fu.hlra_de_documento(hlra)
    assert [f["ref"] for f in leido["funciones"]] == ["FC-01", "FC-02"]
    assert [g["id"] for g in leido["gaps"]] == ["GAP-001", "GAP-002", "GAP-003"]
    docs = fu.docs_aplicables_de_hlra(hlra)
    assert len(docs) == 21 and docs["HLRA"]["estado"] == "Obligatorio"


# ── FRS ─────────────────────────────────────────────────────────────────────

def _ids_con_fila(doc):
    import re
    return sorted({m for s in doc["secciones"] if s.get("tipo") == "tabla" for f in s.get("filas") or [] if isinstance(f, list)
                   for m in re.findall(r"FRS(?:-IF)?-\d{3}", f[0]["text"] if isinstance(f[0], dict) else str(f[0]))})


def test_el_lector_del_motor_lee_los_ids_y_la_celda_urs_origen():
    for nombre, doc in tn.casos_frs().items():
        v = lector.leer(doc, "FRS")
        leidos = sorted(r.canonico for r in v.registros("requisitos"))
        assert leidos == _ids_con_fila(doc), nombre
        assert [p.tipo for p in v.problemas] == [], nombre
        assert all(r.texto("descripcion") for r in v.registros("requisitos")), nombre
        primero = next(r for r in v.registros("requisitos") if r.canonico == "FRS-002")
        assert "URS-001" in primero.texto("urs") and "URS-002" in primero.texto("urs")


def test_con_el_separador_coma_del_fixture_el_resultado_es_el_mismo():
    doc = tn.casos_frs()["gamp4_completo"]
    coma = __import__("copy").deepcopy(doc)
    for s in coma["secciones"]:
        for f in s.get("filas") or []:
            if isinstance(f, list) and isinstance(f[1], dict) and " | " in f[1].get("text", ""):
                f[1]["text"] = f[1]["text"].replace(" | ", ", ")
    a, b = lector.leer(doc, "FRS"), lector.leer(coma, "FRS")
    assert [(r.canonico, r.texto("urs").replace(", ", " | ")) for r in b.registros("requisitos")] == [(r.canonico, r.texto("urs")) for r in a.registros("requisitos")]
    assert [p.tipo for p in b.problemas] == []


def test_el_pack_de_coherencia_reconoce_los_ids_del_frs():
    urs, frs = tn.casos_urs()["gamp4_completo"], tn.casos_frs()["gamp4_completo"]
    pack = pack_de_coherencia.build_coherence_pack({"URS": urs, "FRS": frs}, "P1", "RA")
    res = tu.do.resumen_de(urs)
    assert set(pack["validReferenceIds"]["allUrsIds"]) >= set(res["functionalIds"] + res["nonFunctionalIds"])
    assert pack["idInventory"]["FRS"]["nextId"] == "FRS-006" and pack["idInventory"]["FRS-IF"]["nextId"] == "FRS-IF-002"
    assert not pack.get("sequenceGaps") and not pack.get("blockingIssues")


def test_cada_urs_de_origen_existe_en_el_urs_guardado():
    """Control propio: el motor no valida hoy que la celda «URS Origen» apunte a un URS que existe."""
    from _frs_helper import urs_doc
    urs = urs_doc()
    pack = pack_de_coherencia.build_coherence_pack({"URS": urs, "FRS": tn.casos_frs()["gamp4_completo"]}, "P1", "RA")
    validos = set(pack["validReferenceIds"]["allUrsIds"])
    import re
    citados = {m for s in tn.casos_frs()["gamp4_completo"]["secciones"] if s.get("tipo") == "tabla" and s.get("titulo") in ("REQUERIMIENTOS FUNCIONALES", "REQUERIMIENTOS DE INTERFAZ")
               for f in s["filas"] if isinstance(f, list) and len(f) > 1 for m in re.findall(r"URS(?:-NF)?-\d{3}", f[1]["text"])}
    assert citados and citados <= validos, citados - validos


def test_cascade_checker_con_frs():
    casc = importlib.import_module(motor.__name__ + ".cascade_checker")
    frs = tn.casos_frs()["gamp4_completo"]
    vp = {"document": {"gampCategory": "GAMP 4", "code": "VP-P1"}, "package": {}, "secciones": []}

    def con_hlra(estado):
        return {"document": {"gampCategory": "GAMP 4", "code": "HLRA-P1"}, "package": {},
                "secciones": [{"tipo": "tabla-docs-aplicables", "filas": [{"documento": "FRS (Especificación funcional)", "estado": estado, "aplicacion": "x"}]}]}
    sobre_frs = lambda docs: [i for i in casc.check_cascade(docs) if "FRS" in (i.issue or "") or getattr(i, "toDoc", "") == "FRS"]    # noqa: E731
    assert sobre_frs({"HLRA": con_hlra("Obligatorio"), "VP": vp, "FRS": frs}) == []
    assert len(sobre_frs({"HLRA": con_hlra("No aplica"), "VP": vp, "FRS": frs})) == 1
    assert sobre_frs({"HLRA": con_hlra("No aplica"), "VP": vp}) == []


def test_el_urs_guardado_y_el_frs_comparten_el_conteo():
    import re
    for nombre, doc in tn.casos_frs().items():
        v = lector.leer(doc, "FRS")
        total = len(list(v.registros("requisitos")))
        declarado = int(re.match(r"(\d+)", doc["document"]["extras"]["Total de FRS"]).group(1))
        assert total == declarado, nombre
