"""Lo cerrado no se edita: en un proyecto cerrado por status o por VSR sellado (no solo por snapshot finalizado) las ejecuciones, la
evidencia (subir, reemplazar, borrar) y las fotos del celular responden 409 proyecto_cerrado y no escriben; sin dato, 503. Leer sigue.
server.py real en proceso aparte."""
import base64
import sys
import time
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_documents_api import _con, _sql, contrato, entorno_firmas, proyecto, put, srv  # noqa: F401,E402
from test_firma_status import sellado  # noqa: E402

PNG_BYTES = b"\x89PNG\r\n\x1a\n-fake-prueba"
PNG = "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode()


def _cid(pid, t="PLA-001", u="a1"):
    return f"{pid}_{t}_evidence_{u}"


def _cerrar(s, pid):
    _sql(s, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))


def _filas(s, pid):
    c = _con(s)
    try:
        return (c.execute("SELECT COUNT(*) FROM test_executions WHERE project_id=?", (pid,)).fetchone()[0],
                c.execute("SELECT COUNT(*) FROM evidence_images WHERE project_id=?", (pid,)).fetchone()[0],
                c.execute("SELECT COUNT(*) FROM mobile_photos WHERE project_id=?", (pid,)).fetchone()[0])
    finally:
        c.close()


def _foto(s, pid):
    _sql(s, "INSERT INTO mobile_photos (photo_id, project_id, test_id, client_id, compound_id, sha256, status, created_at) "
            "VALUES (?, ?, 'PLA-001', 'c1', ?, 'h', 'pending', 1.0)", ('ph_' + pid, pid, _cid(pid, u="mov_c1")))
    _sql(s, "INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256) VALUES (?,?,?,?,?,?)",
         (_cid(pid, u="mov_c1"), pid, PNG, len(PNG), 1.0, "h"))


def _llamadas(s, pid):
    b = f"{s.base}/api/projects/{pid}"
    return {
        "ejecucion": lambda: requests.post(f"{b}/executions/PLA-001", json={"status": "Aprobado", "evidence_ids": []}, timeout=15),
        "evidencia_json": lambda: requests.post(f"{b}/evidence/{_cid(pid)}", json={"data": PNG}, timeout=15),
        "evidencia_masiva": lambda: requests.post(f"{b}/evidence", json={"images": {_cid(pid, u="b2"): PNG}}, timeout=15),
        "evidencia_binaria": lambda: requests.put(f"{b}/evidence/{_cid(pid, u='c3')}/file", data=PNG_BYTES, timeout=15,
                                                  headers={"X-Content-SHA256": "0" * 64, "Content-Type": "image/png"}),
        "borrar_una": lambda: requests.delete(f"{b}/evidence/{_cid(pid, u='mov_c1')}", timeout=15),
        "borrar_todo": lambda: requests.delete(f"{b}/evidence", timeout=15),
        "foto_incorporar": lambda: requests.post(f"{b}/mobile-photos/ph_{pid}/incorporate", json={}, timeout=15),
        "foto_descartar": lambda: requests.post(f"{b}/mobile-photos/ph_{pid}/discard", json={}, timeout=15),
    }


@pytest.mark.parametrize("nombre", ["ejecucion", "evidencia_json", "evidencia_masiva", "evidencia_binaria", "borrar_una",
                                    "borrar_todo", "foto_incorporar", "foto_descartar"])
def test_un_proyecto_cerrado_por_estado_no_admite_ejecuciones_evidencia_ni_fotos(srv, nombre):
    pid = proyecto(srv)
    _foto(srv, pid)
    _cerrar(srv, pid)
    antes = _filas(srv, pid)
    r = _llamadas(srv, pid)[nombre]()
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", (nombre, r.status_code, r.text)
    assert _filas(srv, pid) == antes


def test_en_un_proyecto_abierto_esas_rutas_siguen_andando(srv):
    pid = proyecto(srv)
    ll = _llamadas(srv, pid)
    assert ll["ejecucion"]().status_code == 200
    assert ll["evidencia_json"]().status_code == 200


def test_un_vsr_sellado_en_omega_cierra_ejecuciones_y_evidencia(entorno_firmas):
    s, f = entorno_firmas
    f.reset()
    pid = proyecto(s)
    assert put(s, pid, "VSR", contrato("VSR-DOC", "VSR")).status_code == 200
    f.docs["*"] = [sellado("VSR")]
    r = _llamadas(s, pid)["ejecucion"]()
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", r.text
    r = _llamadas(s, pid)["evidencia_json"]()
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", r.text
    f.reset()
