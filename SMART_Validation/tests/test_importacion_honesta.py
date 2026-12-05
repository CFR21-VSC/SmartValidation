"""I1: importar/exportar un proyecto por el servidor es honesto: lo que no se importa se dice (omitidos con motivo, incluso los
que pasan de 500), los aprobados que vuelven a borrador se informan y el archivo declara su alcance (solo documentos).
server.py real en un proceso aparte con base descartable."""
import shutil
import tempfile

import pytest
import requests

from test_hallazgos_servidor import Srv


@pytest.fixture(scope="module")
def s():
    d = tempfile.mkdtemp(prefix="smart_validation_imphon_")
    srv = Srv(d, ALLOW_NO_AUTH="true")
    yield srv
    srv.stop()
    shutil.rmtree(d, ignore_errors=True)


def _doc(i, estado="draft"):
    code = f"URS-{i:03d}"
    return {"docType": "URS", "code": code, "status": estado,
            "content": {"type": "URS", "document": {"code": code, "titleEs": "T" + code, "version": "1.0"},
                        "secciones": [{"id": "s", "texto": "x"}]}}


def test_mas_de_500_documentos_los_sobrantes_quedan_en_skipped(s):
    bundle = {"schemaVersion": "2.0", "project": {"name": "Grande"}, "documents": [_doc(i) for i in range(1, 503)]}
    r = requests.post(f"{s.base}/api/projects/import", json=bundle, timeout=120)
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["doc_count"] == 500
    sobrantes = [x for x in j["skipped"] if x["reason"] == "limite_500_documentos"]
    assert len(sobrantes) == 2, j["skipped"][:3]
    assert {x["code"] for x in sobrantes} == {"URS-501", "URS-502"}


def test_aprobados_vuelven_a_borrador_y_se_informa(s):
    bundle = {"schemaVersion": "2.0", "project": {"name": "Aprobados"},
              "documents": [_doc(1, "approved"), _doc(2, "draft"), _doc(3, "for_review")]}
    j = requests.post(f"{s.base}/api/projects/import", json=bundle, timeout=30).json()
    assert j["doc_count"] == 3
    assert sorted(x["code"] for x in j["reset_to_draft"]) == ["URS-001", "URS-003"]
    assert {x["status_original"] for x in j["reset_to_draft"]} == {"approved", "for_review"}


def test_la_exportacion_declara_su_alcance(s):
    bundle = {"schemaVersion": "2.0", "project": {"name": "Alcance"}, "documents": [_doc(1)]}
    pid = requests.post(f"{s.base}/api/projects/import", json=bundle, timeout=30).json()["project_id"]
    b = requests.get(f"{s.base}/api/projects/{pid}/export", timeout=30).json()
    assert b["alcance"]["no_incluye"] == ["pruebas", "evidencias", "imagenes"]
    assert b["workflow"] == {}
