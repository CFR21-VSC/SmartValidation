"""Un proyecto cerrado no admite escribir documentos (crear ni actualizar), por ninguna via; la correccion va por adenda (documento nuevo).
Mismo estado que usan los redactores (redactor_base_bloqueo.del_proyecto). server.py real en proceso aparte, base descartable."""
import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_documents_api import _audit, _rows, _sql, contrato, entorno_firmas, proyecto, put, srv  # noqa: F401,E402
from test_firma_status import sellado  # noqa: E402
from test_snapshot_documents import entrada, guardar, pid_nuevo  # noqa: E402,F401


def _cerrar(s, pid, como):
    if como == "status":
        _sql(s, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    else:
        import json
        _sql(s, "UPDATE projects SET snapshot_json = ? WHERE id = ?", (json.dumps({"projectData": {"finalized": True}}), pid))


@pytest.mark.parametrize("como", ["status", "snapshot"])
def test_proyecto_cerrado_bloquea_crear_y_actualizar_sin_escribir(srv, como):
    pid = proyecto(srv)
    assert put(srv, pid, "URS", contrato("URS-DOC")).status_code == 200
    antes, auditoria = _rows(srv, pid), len(_audit(srv, pid, "doc_%"))
    _cerrar(srv, pid, como)
    r = put(srv, pid, "URS", contrato("URS-DOC", extra="cambio"))                      # actualizar
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado" and r.json()["ok"] is False, r.text
    r = put(srv, pid, "HLRA", contrato("HLRA-1", "HLRA"))                              # crear
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado"
    r = put(srv, pid, "URS", contrato("URS-OTRO"), code="URS-OTRO")                    # segundo documento del tipo
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado"
    assert _rows(srv, pid) == antes and len(_audit(srv, pid, "doc_%")) == auditoria
    assert requests.get(f"{srv.base}/api/projects/{pid}/documents/URS", timeout=10).status_code == 200      # leer sigue
    _sql(srv, "UPDATE projects SET status = 'in_progress', snapshot_json = NULL WHERE id = ?", (pid,))          # control positivo
    assert put(srv, pid, "URS", contrato("URS-DOC", extra="cambio")).status_code == 200


def test_el_sync_de_snapshot_no_escribe_documentos_de_un_proyecto_cerrado_y_lo_dice(srv):
    pid = pid_nuevo()
    assert guardar(srv, pid, [entrada("PIQ-MOD01", extra="uno")]).status_code == 200
    _sql(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    r = guardar(srv, pid, [entrada("PIQ-MOD01", extra="editado despues del cierre")])
    j = r.json()
    assert r.status_code == 200 and j["docs_synced"] == 0 and [d["reason"] for d in j["docs_skipped"]] == ["proyecto_cerrado"], r.text


def test_registrar_el_cierre_del_proyecto_sigue_funcionando(srv):
    """El cierre se registra por el snapshot (projectData.finalized), que no es una escritura de documentos."""
    pid = pid_nuevo()
    assert guardar(srv, pid, [entrada("PIQ-MOD01", extra="uno")]).status_code == 200
    r = guardar(srv, pid, None, extra={"projectData": {"finalized": True}})
    assert r.status_code == 200, r.text


def test_vsr_sellado_en_omega_cierra_el_proyecto(entorno_firmas):
    s, f = entorno_firmas
    f.reset()
    pid = proyecto(s)
    assert put(s, pid, "URS", contrato("URS-DOC")).status_code == 200
    assert put(s, pid, "VSR", contrato("VSR-DOC", "VSR")).status_code == 200
    f.docs["*"] = [sellado("VSR")]
    antes = _rows(s, pid)
    r = put(s, pid, "URS", contrato("URS-DOC", extra="cambio"))
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", r.text
    r = put(s, pid, "HLRA", contrato("HLRA-1", "HLRA"))
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado"
    assert _rows(s, pid) == antes
    assert f.calls, "debio consultar a Omega"
    f.reset()                                              # un documento en firma (no sellado el VSR) sigue recibiendo su contenido
    assert put(s, pid, "URS", contrato("URS-DOC", extra="otro")).status_code == 200
