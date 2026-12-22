"""Lo cerrado no se reabre ni se edita: un proyecto finalizado no vuelve a abierto por el snapshot completo, el canal por
diferencias ni el estado, y sus datos de proyecto no cambian; la correccion va por adenda. Cerrar sigue funcionando.
server.py real en proceso aparte, base descartable."""
import json
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_documents_api import _con, _audit, _sql, proyecto, srv  # noqa: F401,E402
from test_snapshot_documents import guardar, pid_nuevo  # noqa: E402


def _fila(s, pid):
    c = _con(s)
    try:
        r = c.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
        return dict(r) if r else None
    finally:
        c.close()

CERRADO = {"projectData": {"finalized": True, "conclusion": "ok"}}


def _rev(s, pid):
    return requests.get(f"{s.base}/api/projects/{pid}/rev", timeout=10).json()["rev"]


def _delta(s, pid, changes):
    return requests.post(f"{s.base}/api/projects/{pid}/snapshot/delta", timeout=15,
                         json={"baseRev": _rev(s, pid), "changes": changes})


def _snap(s, pid):
    f = requests.get(f"{s.base}/api/projects/{pid}/snapshot", timeout=10).json()
    return f.get("snapshot") or f


def _guardado(s, pid):
    return _fila(s, pid)["snapshot_json"]


def _cerrado(s):
    pid = pid_nuevo()
    assert guardar(s, pid).status_code == 200
    assert guardar(s, pid, extra=CERRADO).status_code == 200            # abierto -> cerrado funciona
    return pid


def _eventos(s, pid):
    return _audit(s, pid, "snapshot_cierre_rechazado")


def test_snapshot_completo_no_reabre_un_proyecto_cerrado(srv):
    pid = _cerrado(srv)
    antes = _guardado(srv, pid)
    r = guardar(srv, pid, extra={"projectData": {"finalized": False}})
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado" and r.json()["ok"] is False, r.text
    assert _guardado(srv, pid) == antes
    ev = _eventos(srv, pid)
    assert len(ev) == 1 and "conclusion" not in json.dumps(ev, default=str)


def test_delta_no_reabre_ni_cambia_datos_de_un_proyecto_cerrado(srv):
    pid = _cerrado(srv)
    antes = _guardado(srv, pid)
    for meta in ({"projectData": {"finalized": False}}, {"systemInfo": {"systemName": "Otro"}},
                 {"exportConfig": {"x": 1}}, {"projectData": {"finalized": True, "conclusion": "cambiada"}}):
        r = _delta(srv, pid, {"meta": meta})
        assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", (meta, r.text)
    assert _guardado(srv, pid) == antes
    assert len(_eventos(srv, pid)) == 4


def test_cerrado_por_estado_tampoco_cambia_datos_de_proyecto(srv):
    pid = pid_nuevo()
    assert guardar(srv, pid).status_code == 200
    _sql(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    r = guardar(srv, pid, extra={"systemInfo": {"systemName": "Otro"}})
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", r.text
    r = _delta(srv, pid, {"meta": {"systemInfo": {"systemName": "Otro"}}})
    assert r.status_code == 409


def test_lo_que_no_cambia_el_cierre_sigue_pasando(srv):
    pid = _cerrado(srv)
    assert guardar(srv, pid, extra=CERRADO).status_code == 200                     # mismo snapshot: sin error
    assert _delta(srv, pid, {"meta": {"projectData": {"finalized": True, "conclusion": "ok"}}}).status_code == 200
    assert _delta(srv, pid, {"tests": {"upsert": [], "remove": []}}).status_code == 200
    assert _eventos(srv, pid) == []


def test_proyecto_abierto_edita_sus_datos_y_cierra_por_delta(srv):
    pid = pid_nuevo()
    assert guardar(srv, pid).status_code == 200
    assert _delta(srv, pid, {"meta": {"systemInfo": {"systemName": "Nuevo"}}}).status_code == 200
    assert guardar(srv, pid, extra={"systemInfo": {"systemName": "Otro mas"}}).status_code == 200
    assert _delta(srv, pid, {"meta": {"projectData": {"finalized": True}}}).status_code == 200
    assert _delta(srv, pid, {"meta": {"projectData": {"finalized": False}}}).status_code == 409


def test_reabrir_una_prueba_de_proyecto_abierto_sigue_siendo_trabajo_en_curso(srv):
    pid = pid_nuevo()
    assert guardar(srv, pid, extra={"tests": [{"id": "t1", "finalized": True}]}).status_code == 200
    assert _delta(srv, pid, {"tests": {"upsert": [{"id": "t1", "finalized": False}], "remove": []}}).status_code == 200
    assert _eventos(srv, pid) == []


def test_una_prueba_finalizada_de_proyecto_cerrado_no_se_reabre(srv):
    pid = pid_nuevo()
    assert guardar(srv, pid, extra={"tests": [{"id": "t1", "finalized": True}]}).status_code == 200
    _sql(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    r = _delta(srv, pid, {"tests": {"upsert": [{"id": "t1", "finalized": False}], "remove": []}})
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", r.text
