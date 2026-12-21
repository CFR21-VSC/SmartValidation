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
