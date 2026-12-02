"""D1 de la verificacion integral: guardar un documento existente nunca le cambia el codigo por
inferencia. Documentos "esqueleto" (el codigo vive en el nivel superior del JSON, sin document.code)."""
import json
import shutil

import pytest
import requests

from test_hallazgos_servidor import Srv
from test_documents_api import (_tmp, proyecto, put, get, sembrar, _rows, url)


@pytest.fixture(scope="module")
def srv():
    d = _tmp("dcc_")
    s = Srv(d, ALLOW_NO_AUTH="true")
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def esqueleto(tipo, code):
    return {"type": tipo, "code": code, "secciones": []}


def test_put_con_code_en_query_conserva_codigo_si_el_cuerpo_no_trae_uno(srv):
    pid = proyecto(srv)
    sembrar(srv, pid, "FRS", "FRS-EMQC-001", {"type": "FRS", "secciones": []})
    r = put(srv, pid, "FRS", {"content": {"type": "FRS", "secciones": [{"id": "a"}]}, "expectedRev": 1},
            code="FRS-EMQC-001")
    assert r.status_code == 200 and r.json()["code"] == "FRS-EMQC-001", r.text
    fila = _rows(srv, pid)
    assert len(fila) == 1 and fila[0]["code"] == "FRS-EMQC-001" and fila[0]["rev"] == 2


def test_put_sin_code_en_query_sobre_unico_documento_del_tipo_conserva_codigo(srv):
    pid = proyecto(srv)
    sembrar(srv, pid, "DS", "DS-EMQC-001", {"type": "DS", "secciones": []})
    r = put(srv, pid, "DS", {"type": "DS", "secciones": [{"id": "x"}]})
    assert r.status_code == 200 and r.json()["code"] == "DS-EMQC-001", r.text
    assert [f["code"] for f in _rows(srv, pid)] == ["DS-EMQC-001"]


def test_codigo_del_nivel_superior_del_contrato_se_reconoce(srv):
    pid = proyecto(srv)
    r = put(srv, pid, "DS", esqueleto("DS", "DS-TOP-001"))
    assert r.status_code == 200 and r.json()["code"] == "DS-TOP-001", r.text


def test_codigo_explicito_distinto_sigue_renombrando(srv):
    pid = proyecto(srv)
    sembrar(srv, pid, "FRS", "FRS-A", {"type": "FRS", "secciones": []})
    r = put(srv, pid, "FRS", {"type": "FRS", "code": "FRS-B", "secciones": []}, code="FRS-A")
    assert r.status_code == 200 and r.json()["code"] == "FRS-B", r.text
    r = put(srv, pid, "FRS", {"type": "FRS", "document": {"code": "FRS-C"}, "secciones": []}, code="FRS-B")
    assert r.status_code == 200 and r.json()["code"] == "FRS-C", r.text
    assert [f["code"] for f in _rows(srv, pid)] == ["FRS-C"]


def test_relleno_de_codigo_nulo_usa_el_codigo_del_nivel_superior(srv):
    pid = proyecto(srv)
    sembrar(srv, pid, "PEOPLE", None, esqueleto("PEOPLE", "PEOPLE-EMQC-001"), sin_code=True)
    r = get(srv, pid, "PEOPLE")
    assert r.status_code == 200 and r.json()["document"]["code"] == "PEOPLE-EMQC-001", r.text


def test_lista_de_proyectos_acepta_barra_final(srv):
    """CLAUDE.md documenta GET /api/projects/ (con barra final)."""
    a = requests.get(srv.base + "/api/projects", timeout=10)
    b = requests.get(srv.base + "/api/projects/", timeout=10)
    assert a.status_code == 200 and b.status_code == 200, (a.status_code, b.status_code)
    assert a.json() == b.json()
