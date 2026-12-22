"""Lo cerrado no se edita: un proyecto cerrado (status, snapshot finalizado o VSR sellado) rechaza borrar documentos y cambiar
involucrados, marca blanca, cliente/logo y carpeta vinculada (409 proyecto_cerrado; 503 sin dato). Leer sigue. La ficha del sistema
y el alta manual de lectura NO se bloquean (decision del dueno: tras el cierre el cliente mantiene la ficha).
server.py real en proceso aparte."""
import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_documents_api import _con, _rows, _sql, contrato, entorno_firmas, proyecto, put, srv, url  # noqa: F401,E402
from test_firma_status import sellado  # noqa: E402


def _fila(s, pid):
    c = _con(s)
    try:
        r = c.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
        return dict(r) if r else None
    finally:
        c.close()


RUTAS = {
    "involucrados": ("POST", "involucrados", {"involucrados": [{"nombre": "Ana", "rol": "QA"}]}),
    "marca_blanca": ("POST", "marca-blanca", {"marca_blanca": True, "marca_blanca_nombre": "Cliente SA"}),
    "branding": ("POST", "branding", {"cliente": "Otro cliente"}),
    "carpeta": ("POST", "folder", {"folder_path": ""}),
}


def _llamar(s, pid, nombre):
    metodo, ruta, cuerpo = RUTAS[nombre]
    return requests.request(metodo, f"{s.base}/api/projects/{pid}/{ruta}", json=cuerpo, timeout=20)


@pytest.mark.parametrize("nombre", sorted(RUTAS))
def test_las_escrituras_de_proyecto_abierto_siguen_andando(srv, nombre):
    pid = proyecto(srv)
    r = _llamar(srv, pid, nombre)
    assert r.status_code == 200, (nombre, r.text)


@pytest.mark.parametrize("nombre", sorted(RUTAS))
@pytest.mark.parametrize("como", ["status", "snapshot"])
def test_un_proyecto_cerrado_rechaza_el_cambio_y_no_lo_escribe(srv, nombre, como):
    pid = proyecto(srv)
    antes = _fila(srv, pid)
    if como == "status":
        _sql(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    else:
        _sql(srv, "UPDATE projects SET snapshot_json = ? WHERE id = ?", ('{"projectData": {"finalized": true}}', pid))
    quieto = _fila(srv, pid)
    r = _llamar(srv, pid, nombre)
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado" and r.json()["ok"] is False, (nombre, r.text)
    assert _fila(srv, pid) == quieto
    assert antes is not None and quieto is not None


def test_borrar_un_documento_de_proyecto_cerrado_se_rechaza(srv):
    pid = proyecto(srv)
    assert put(srv, pid, "URS", contrato("URS-DOC")).status_code == 200
    _sql(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    antes = _rows(srv, pid)
    r = requests.delete(url(srv, pid, "URS"), timeout=10)
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", r.text
    assert _rows(srv, pid) == antes
    assert requests.get(url(srv, pid, "URS"), timeout=10).status_code == 200          # leer sigue
    _sql(srv, "UPDATE projects SET status = 'in_progress' WHERE id = ?", (pid,))
    assert requests.delete(url(srv, pid, "URS"), timeout=10).status_code == 200       # control positivo


def test_un_vsr_sellado_en_omega_tambien_cierra_estas_escrituras(entorno_firmas):
    s, f = entorno_firmas
    f.reset()
    pid = proyecto(s)
    assert put(s, pid, "URS", contrato("URS-DOC")).status_code == 200
    assert put(s, pid, "VSR", contrato("VSR-DOC", "VSR")).status_code == 200
    f.docs["*"] = [sellado("VSR")]
    for nombre in sorted(RUTAS):
        r = _llamar(s, pid, nombre)
        assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", (nombre, r.text)
    r = requests.delete(url(s, pid, "URS"), timeout=10)
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado"
    f.reset()                                                                          # Omega sin datos: el VSR ya se envio, falla cerrado
    _sql(s, "INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) "
            "VALUES (?, 'VSR', 'x', 'sent_to_firmas', 'x', '', 1)", (pid,))
    f.modo = "500"
    r = _llamar(s, pid, "involucrados")
    assert r.status_code == 503, r.text
    f.reset()


def test_un_proyecto_cerrado_no_confirma_dictamenes_ni_envia_documentos_a_firmas(srv):
    pid = proyecto(srv)
    assert put(srv, pid, "URS", contrato("URS-DOC")).status_code == 200
    _sql(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    # el dictamen ya confirmado de un protocolo no se cambia (la primera confirmacion si se permite: ver test_dictamen_servidor)
    _sql(srv, "UPDATE projects SET snapshot_json = ? WHERE id = ?",
         ('{"systemInfo":{},"tests":[],"groups":[],"protocols":[{"id":"PROT-1"}]}', pid))
    _sql(srv, "INSERT INTO dictamen_confirmaciones (project_id, protocol_id, value, proposed, comment, base, confirmed_by, confirmed_at) "
              "VALUES (?, 'PROT-1', 'CUMPLE', 'CUMPLE', '', 'abc123', 'dev', 1.0)", (pid,))
    r = requests.post(f"{srv.base}/api/projects/{pid}/dictamenes/PROT-1",
                      json={"valor": "NO_CUMPLE", "propuesto": "CUMPLE", "base": "abc123", "comentario": "x"}, timeout=10)
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", r.text
    r = requests.post(f"{srv.base}/api/projects/{pid}/documents/URS/send-to-firmas", json={}, timeout=10)
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", r.text
    assert _fila(srv, pid)["status"] == "closed"
