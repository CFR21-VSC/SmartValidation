"""Una prueba (o un proyecto) finalizada no admite cambios por la ruta de guardar la ejecucion: el unico cambio
permitido es reabrirla (finalized=0); un reenvio identico es un no-cambio (200 sin efecto). Cierra el rodeo de
'referenciar un id nuevo en la ejecucion y despues subir la imagen como subida tardia'."""
import json
import shutil

import pytest

from test_evidencia_finalizada import Ent, P, PF, PNG, cid, _auditoria


@pytest.fixture()
def ent():
    e = Ent()
    yield e
    e.srv.stop()
    shutil.rmtree(e.tmp, ignore_errors=True)


def _post(ent, user, proj, test, **kw):
    cuerpo = {"status": "Aprobado", "notes": None, "observations": None, "evidence_ids": [], "finalized": 0}
    cuerpo.update(kw)
    return ent.llamar(user, "POST", f"/api/projects/{proj}/executions/{test}", cuerpo)


def _fila(ent, proj, test):
    c = ent.con()
    try:
        r = c.execute("SELECT * FROM test_executions WHERE id=?", (f"{proj}_{test}",)).fetchone()
        return dict(r) if r else None
    finally:
        c.close()


def test_ataque_referenciar_id_nuevo_y_subir_se_rechaza(ent):
    nuevo = cid(P, "PLA-003", "robado")
    r = _post(ent, "ana", P, "PLA-003", finalized=1, evidence_ids=[cid(P, "PLA-003", "ref2"), nuevo])
    assert r.status_code == 409 and r.json()["reason"] == "finalizado"
    assert nuevo not in json.loads(_fila(ent, P, "PLA-003")["evidence_ids"])
    assert ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/{nuevo}", {"data": PNG}).status_code == 409
    assert ent.existe(nuevo) is None


def test_cambiar_resultado_de_prueba_finalizada_se_rechaza(ent):
    r = _post(ent, "ana", P, "PLA-003", finalized=1, status="Rechazado", evidence_ids=[cid(P, "PLA-003", "ref2")])
    assert r.status_code == 409 and r.json()["reason"] == "finalizado"
    assert _fila(ent, P, "PLA-003")["status"] == "Aprobado"


def test_prueba_finalizada_solo_en_snapshot_sin_fila_no_admite_cambios(ent):
    r = _post(ent, "ana", P, "PLA-002", finalized=1, evidence_ids=[cid(P, "PLA-002", "nueva")])
    assert r.status_code == 409 and r.json()["reason"] == "finalizado"
    assert _fila(ent, P, "PLA-002") is None
    assert ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/{cid(P, 'PLA-002', 'nueva')}",
                      {"data": PNG}).status_code == 409


def test_reenvio_identico_es_no_cambio(ent):
    antes = _fila(ent, P, "PLA-003")
    r = _post(ent, "adm", P, "PLA-003", finalized=1, evidence_ids=[cid(P, "PLA-003", "ref2")], notes=None)
    assert r.status_code == 200
    assert _fila(ent, P, "PLA-003") == antes
    assert not _auditoria(ent, P, "execution_save")


def test_reabrir_sigue_permitido_y_solo_cambia_la_marca(ent):
    r = _post(ent, "ana", P, "PLA-003", finalized=0, status="Rechazado", evidence_ids=[])
    assert r.status_code == 200
    f = _fila(ent, P, "PLA-003")
    assert f["finalized"] == 0 and f["status"] == "Aprobado"
    assert json.loads(f["evidence_ids"]) == [cid(P, "PLA-003", "ref2")]
    assert _auditoria(ent, P, "execution_reopen")


def test_proyecto_finalizado_rechaza_cambios_y_reabrir_por_aqui(ent):
    assert _post(ent, "ana", PF, "PLA-001", status="Aprobado").status_code == 409
    assert _fila(ent, PF, "PLA-001") is None
    assert _post(ent, "ana", PF, "PLA-003", finalized=0).status_code == 409
    assert _fila(ent, PF, "PLA-003")["finalized"] == 1


def test_prueba_abierta_sigue_guardando(ent):
    assert _post(ent, "ana", P, "PLA-001", status="Aprobado", evidence_ids=[cid(P, "PLA-001", "a1")]).status_code == 200
    assert _post(ent, "ana", P, "PLA-001", status="Rechazado", finalized=1).status_code == 200
    assert _post(ent, "ana", P, "PLA-001", status="Aprobado", finalized=1).status_code == 409


def test_registrar_la_finalizacion_cuando_el_snapshot_llego_primero_se_acepta(ent):
    """Camino normal de la pantalla: al finalizar se guarda el snapshot y se envia la ejecucion con finalized=1. Si el
    snapshot llega primero, la ejecucion (con las evidencias que el snapshot ya referencia) no es un cambio prohibido."""
    ref = cid(P, "PLA-002", "f1")
    r = _post(ent, "ana", P, "PLA-002", finalized=1, evidence_ids=[ref])
    assert r.status_code == 200, r.text
    fila = _fila(ent, P, "PLA-002")
    assert fila and fila["finalized"] == 1 and json.loads(fila["evidence_ids"]) == [ref]
    assert _auditoria(ent, P, "execution_finalize")
    # ya registrada, vuelve a ser inmutable
    r2 = _post(ent, "ana", P, "PLA-002", finalized=1, status="Rechazado", evidence_ids=[ref])
    assert r2.status_code == 409 and r2.json()["reason"] == "finalizado"
