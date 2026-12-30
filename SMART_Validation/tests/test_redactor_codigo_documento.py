"""El identificador interno del proyecto (proj_..., UUID) no se imprime en ningun documento de los redactores. Datos inventados."""
import json
import os
import sys
from datetime import datetime, timezone

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from agentes import codigo_documento as cd, redactor_frs_documento as dfr, redactor_hlra_documento as dh  # noqa: E402
from agentes import redactor_perfil_vp, redactor_ra_documento as dra, redactor_urs_guardar as gu  # noqa: E402
from agentes import redactor_vp_autoverificar as vav, redactor_vp_documento as vd  # noqa: E402

PID = "proj_1798480661182_cbz70r"
UUID = "3f2b8c1e-9a4d-4f6b-8c2a-1d5e7f9a0b3c"
AHORA = datetime(2026, 12, 30, tzinfo=timezone.utc)
FICHA = {"codigo_sistema": "LAB-SIS 014"}


@pytest.mark.parametrize("candidatos,esperado", [
    ((PID,), ""), ((UUID,), ""), (("proj_initial_123",), ""), (("__demo__",), ""), (("",), ""), ((None,), ""), (("///",), ""),
    (("LAB-SIS 014", PID), "LAB-SIS-014"), (("", "P1"), "P1"), ((PID, "PROJ-001"), "PROJ-001"), (("x" * 90,), "x" * 70),
])
def test_sufijo_legible(candidatos, esperado):
    assert cd.sufijo(*candidatos) == esperado


def test_codigo_sin_sufijo_es_la_sigla_sola():
    assert cd.codigo("URS", "") == "URS" and cd.codigo("URS", "P1") == "URS-P1"


def _metas(pid, datos, docs_urs=None, docs_hlra=None):
    metas = (gu.meta_de(docs_hlra or {}, pid, "u", datos, AHORA), dfr.meta_de(docs_urs or {}, pid, "u", datos, AHORA),
             dra.meta_de(docs_urs or {}, pid, "u", datos, AHORA))
    for m in metas:
        cd.sin_guion_colgante(m)      # lo que hace el guardado con la portada antes de armar
    return metas


def test_urs_frs_ra_sin_ficha_y_con_id_interno_quedan_en_la_sigla():
    # el paquete y el codigo de los documentos de arriba arrastran el id interno: tampoco se copian
    hlra = {"HLRA": {"document": {"code": "HLRA-" + PID}, "package": {"code": PID, "systemName": "Sistema Ejemplo"}}}
    urs = {"URS": {"document": {"code": "URS-" + PID}, "package": {"code": PID}}}
    u, f, r = _metas(PID, {}, urs, hlra)
    assert [m["codigo"] for m in (u, f, r)] == ["URS", "FRS", "RA"]
    assert not any(m["package"].get("code") for m in (u, f, r))
    assert PID not in json.dumps([u, f, r])


def test_urs_frs_ra_con_el_codigo_de_la_ficha():
    urs = {"URS": {"document": {"code": "URS-VIEJO"}, "package": {"code": "VIEJO"}}}
    u, f, r = _metas(PID, FICHA, urs)
    assert [m["codigo"] for m in (u, f, r)] == ["URS-LAB-SIS-014", "FRS-LAB-SIS-014", "RA-LAB-SIS-014"]
    assert all(m["package"]["code"] == "LAB-SIS-014" for m in (u, f, r))


def test_urs_frs_ra_con_id_legible_se_mantiene():
    u, f, r = _metas("EMQC-001", {})
    assert [m["codigo"] for m in (u, f, r)] == ["URS-EMQC-001", "FRS-EMQC-001", "RA-EMQC-001"]


# ── HLRA ──

def _hlra(pid, meta=None, ficha=None):
    from test_redactor_hlra_documento import PROPUESTA, conf, items_base
    from test_redactor_hlra_modelo import paquete
    p = paquete()
    p["gamp"], p["arbol"]["conclusion"] = "4", "GAMP 4"
    p["sistema"]["codigo"] = "HLRA-" + pid
    if ficha:
        p["ficha"]["identificacion"] = {"codigo_sistema": ficha}
    m = {"fecha": "Diciembre 2026", "autor": "usuario1", "anio": 2026, **(meta or {})}
    return dh.armar(items_base(), p, inventario={}, base=None, meta=m, confirmaciones=conf(), propuesta=PROPUESTA)["documento"]


def _inventario(doc):
    return next(f["valor"] for s in doc["secciones"] if s["tipo"] == "tabla-info" for f in s["filas"] if f["campo"] == "Código de Inventario")


def _lista_de_codigos(doc, titulo):
    return [f[1] for s in doc["secciones"] if s.get("titulo") == titulo for f in s["filas"]]


def test_hlra_sin_codigo_usable():
    d = _hlra(PID)
    assert d["document"]["code"] == "HLRA" and d["package"]["code"] == "" and _inventario(d) == "—"
    assert _lista_de_codigos(d, "Documentos de la Validación")[:2] == ["HLRA", "VP"]
    assert PID not in json.dumps(d, ensure_ascii=False)


@pytest.mark.parametrize("meta,ficha", [(FICHA, None), (None, "LAB-SIS 014")])
def test_hlra_con_codigo_de_ficha(meta, ficha):
    d = _hlra(PID, meta, ficha)
    assert d["document"]["code"] == "HLRA-LAB-SIS-014" and d["package"]["code"] == "LAB-SIS-014" and _inventario(d) == "LAB-SIS-014"
    assert "URS-LAB-SIS-014" in _lista_de_codigos(d, "Documentos de la Validación")


# ── VP ──

def _vp(codigo, meta=None):
    import test_redactor_vp as tv
    p = tv.paquete()
    p["sistema"]["codigo"] = "VP-" + codigo
    p["hlra"]["package"]["code"] = codigo
    items = tv.redactado(p)["items"]
    doc = vd.armar(items, p, meta={**tv.META, **(meta or {})}, confirmaciones=tv.CONF)["documento"]
    return p, doc, items


def test_vp_sin_codigo_usable():
    p, d, items = _vp(PID)
    assert d["document"]["code"] == "VP" and d["package"]["code"] == ""
    texto = json.dumps(d, ensure_ascii=False)
    assert PID not in texto and '-"' not in texto and "-{c}" not in texto and "{c}" not in texto
    assert "URS" in _lista_de_codigos(d, vd.TITULO_DOCUMENTOS)
    assert "Matriz de Trazabilidad de Requerimientos MTR\"" in texto
    assert not [h for h in vav.contra_el_hlra({"paquete": p, "doc": d, "items": items}) if h[0] == "documentos_distintos_del_hlra"]


def test_vp_con_codigo_de_ficha():
    p, d, items = _vp(PID, FICHA)
    assert d["document"]["code"] == "VP-LAB-SIS-014" and d["package"]["code"] == "LAB-SIS-014"
    assert "URS-LAB-SIS-014" in _lista_de_codigos(d, vd.TITULO_DOCUMENTOS)
    assert not [h for h in vav.contra_el_hlra({"paquete": p, "doc": d, "items": items}) if h[0] == "documentos_distintos_del_hlra"]


def test_vp_y_hlra_llevan_el_codigo_de_la_ficha_en_la_portada():
    for meta_de in (dh.meta_de, redactor_perfil_vp.PERFIL.meta_de):
        assert meta_de({}, PID, "u", FICHA, AHORA)["codigo_sistema"] == "LAB-SIS 014"
        assert "codigo_sistema" not in meta_de({}, PID, "u", None, AHORA)


def test_datos_del_proyecto_para_la_portada_traen_el_codigo_de_la_ficha(monkeypatch):
    from ficha import almacen
    ficha = {"datos": {"areas": {"identificacion": {"codigo_sistema": {"valor": " LAB-SIS-014 ", "origen": {"tipo": "declarado"}}}}}}
    monkeypatch.setattr(almacen, "leer_actual", lambda db, p: ficha)
    assert cd.codigo_sistema_de_ficha(None, PID) == "LAB-SIS-014"
    monkeypatch.setattr(almacen, "leer_actual", lambda db, p: None)
    assert cd.codigo_sistema_de_ficha(None, PID) == ""
