"""
Paso 1.13: cada foto que llega del celular se guarda de inmediato, de forma durable, como evidencia PENDIENTE del
proyecto y la prueba de la sesion (misma capa de almacenamiento y mismas reglas que las demas evidencias). La PC la
encuentra aunque abra despues, tras un reinicio o desde otra PC; la incorpora o la descarta, y todo queda en la auditoria.
server.py real en un proceso aparte, base descartable.
"""
import base64
import hashlib
import json
import shutil
import tempfile
import time

import pytest
import requests

from _permisos_helper import dar_acceso, sembrar_usuario
from test_evidence_bytes import Ent as _EntBase, P, jpeg, png, sha, uri

OTRO = "proj_1900000602_bbbbbb"
SNAP = {"systemInfo": {}, "groups": [], "protocols": [], "projectData": {},
        "tests": [{"id": "PLA-001", "finalized": False}, {"id": "PLA-FIN", "finalized": True}]}
SESION = {"tests": [{"id": "PLA-001", "name": "Prueba uno"}, {"id": "PLA-FIN", "name": "Prueba cerrada"}],
          "groups": [], "protocols": []}


class Ent(_EntBase):
    def arrancar(self):
        super().arrancar()
        if not self.fila("SELECT 1 FROM users WHERE username='aud'"):
            sembrar_usuario(self.db, "aud", "auditor")
            dar_acceso(self.db, "aud", P)
            sembrar_usuario(self.db, "otra", "analyst")          # sin acceso a P
            c = self.con()
            c.execute("UPDATE projects SET snapshot_json=? WHERE id=?", (json.dumps(SNAP), P))
            c.commit()
            c.close()

    def sesion(self, usuario="ana", proyecto=P, datos=None):
        r = self.llamar(usuario, "POST", "/sync/session", json={"session_data": datos or SESION, "project_id": proyecto})
        assert r.status_code == 200, r.text
        return r.json()["token"]

    def foto(self, token, n=1, test="PLA-001", client_id=None, **extra):
        b = png(16, 16, azar=n)
        cuerpo = {"token": token, "client_id": client_id or f"cli{n:04d}abcdef", "testId": test, "step": 1,
                  "image": uri(b, "image/jpeg"), "sha256": sha(b), "description": "foto de prueba",
                  "resultado": "PASA", "sourceType": "mobile-camera"}
        cuerpo.update(extra)
        return b, requests.post(self.srv.base + "/sync/photo", json=cuerpo, timeout=20)

    def pendientes(self, usuario="ana", proyecto=P, estado="pending"):
        r = self.llamar(usuario, "GET", f"/api/projects/{proyecto}/mobile-photos?status={estado}")
        assert r.status_code == 200, r.text
        return r.json()["photos"]


@pytest.fixture()
def ent():
    e = Ent(tempfile.mkdtemp(prefix="sv_celular_"))
    yield e
    e.srv.stop()
    shutil.rmtree(e.tmp, ignore_errors=True)


def test_la_foto_queda_guardada_como_evidencia_pendiente_con_huella_y_auditoria(ent):
    tok = ent.sesion()
    b, r = ent.foto(tok, 1)
    assert r.status_code == 200 and not r.json().get('repetida'), r.text
    d = r.json()
    assert d["ok"] and d["sha256"] == sha(b) and d["size"] == len(b) and d["id"] and d["uid"].startswith("mov_")
    # misma capa: fila de evidence_images con los bytes exactos, quien y cuando los puso el servidor
    f = ent.fila("SELECT * FROM evidence_images WHERE compound_id LIKE ?", (f"{P}_PLA-001_evidence_mov_%",))
    assert f and f["sha256"] == sha(b) and f["created_by"] == "ana" and f["created_at"] and f["size_bytes"] == len(b)
    assert f["mime"] == "image/png"                                    # tipo real por la firma, no el declarado
    bajada = ent.llamar("ana", "GET", f"/api/projects/{P}/evidence/{f['compound_id']}/file?v={sha(b)}")
    assert bajada.status_code == 200 and bajada.content == b
    # en el libro de pendientes
    ps = ent.pendientes()
    assert len(ps) == 1 and ps[0]["id"] == d["id"] and ps[0]["test_id"] == "PLA-001" and ps[0]["status"] == "pending"
    assert ps[0]["uid"] == d["uid"] and ps[0]["sha256"] == sha(b) and ps[0]["created_by"] == "ana"
    assert ps[0]["description"] == "foto de prueba" and ps[0]["compound_id"] == f["compound_id"]
    # auditoria: el usuario lo pone el servidor (el de la sesion), la hora tambien
    ev = ent.eventos("evidence_upload")
    assert len(ev) == 1 and ev[0]["username"] == "ana" and "celular" in ev[0]["detail"] and "PLA-001" in ev[0]["detail"]
    # y no queda el JSON suelto en disco de antes
    assert not (ent.tmp and __import__("os").path.isdir(__import__("os").path.join(ent.tmp, "photos", P)))


def test_reinicio_del_servidor_no_pierde_la_foto_ni_la_sesion(ent):
    tok = ent.sesion()
    b, r = ent.foto(tok, 2)
    assert r.status_code == 200 and not r.json().get('repetida')
    ent.reiniciar()
    ps = ent.pendientes()
    assert len(ps) == 1 and ps[0]["sha256"] == sha(b)
    # la misma sesion (persistida) sigue sirviendo y el reenvio de la misma foto no la duplica
    b2, r2 = ent.foto(tok, 2)
    assert r2.status_code == 200 and r2.json()["repetida"] is True and r2.json()["sha256"] == sha(b)
    assert len(ent.pendientes()) == 1
    assert ent.fila("SELECT COUNT(*) n FROM evidence_images WHERE project_id=? AND compound_id LIKE '%_evidence_mov_%'", (P,))["n"] == 1


def test_reenvio_identico_no_duplica_ni_audita_de_nuevo(ent):
    tok = ent.sesion()
    for _ in range(3):
        b, r = ent.foto(tok, 3)
        assert r.status_code == 200
    assert ent.fila("SELECT COUNT(*) n FROM mobile_photos WHERE project_id=?", (P,))["n"] == 1
    assert ent.fila("SELECT COUNT(*) n FROM evidence_images WHERE project_id=? AND compound_id LIKE '%_evidence_mov_%'", (P,))["n"] == 1
    assert len(ent.eventos("evidence_upload")) == 1


def test_mismo_identificador_con_otra_imagen_se_rechaza(ent):
    tok = ent.sesion()
    ent.foto(tok, 4, client_id="mismoidentificador1")
    _, r = ent.foto(tok, 5, client_id="mismoidentificador1")
    assert r.status_code == 409 and r.json()["reason"] == "client_id_en_uso"
    assert len(ent.pendientes()) == 1


def test_la_huella_declarada_se_verifica(ent):
    tok = ent.sesion()
    _, r = ent.foto(tok, 6, sha256="0" * 64)
    assert r.status_code == 422 and r.json()["reason"] == "huella_no_coincide"
    assert ent.pendientes() == []


def test_sesion_vencida_no_acepta_fotos_pero_lo_recibido_sigue(ent):
    tok = ent.sesion()
    b, r = ent.foto(tok, 7)
    assert r.status_code == 200 and not r.json().get('repetida')
    c = ent.con()
    c.execute("UPDATE sync_sessions SET expires_at=?", (time.time() - 5,))
    c.commit()
    c.close()
    ent.reiniciar()                                  # la memoria se vacia: manda lo que dice la base
    _, r = ent.foto(tok, 8)
    assert r.status_code == 404
    assert requests.get(f"{ent.srv.base}/sync/session/{tok}", timeout=10).status_code == 404
    ps = ent.pendientes()
    assert len(ps) == 1 and ps[0]["sha256"] == sha(b)           # lo ya recibido no se pierde con el vencimiento
    # una sesion nueva (QR nuevo) toma la cola que el celular conservaba: la foto 8 llega bien
    tok2 = ent.sesion()
    _, r = ent.foto(tok2, 8)
    assert r.status_code == 200 and not r.json().get('repetida') and len(ent.pendientes()) == 2


def test_la_actividad_del_celular_renueva_la_sesion_con_tope(ent):
    tok = ent.sesion()
    c = ent.con()
    c.execute("UPDATE sync_sessions SET expires_at=?", (time.time() + 60,))     # le quedan 60 s
    c.commit()
    c.close()
    ent.reiniciar()
    assert requests.get(f"{ent.srv.base}/sync/session/{tok}", timeout=10).status_code == 200
    f = ent.fila("SELECT expires_at, created_at FROM sync_sessions WHERE token=?", (tok,))
    assert f["expires_at"] > time.time() + 3000                       # se corrio una hora desde la actividad
    assert f["expires_at"] <= f["created_at"] + 12 * 3600 + 5         # pero nunca mas alla del tope absoluto


def test_un_token_no_sirve_para_otro_proyecto(ent):
    c = ent.con()
    c.execute("INSERT INTO projects (id, name, status, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?)",
              (OTRO, "Otro", "in_progress", "ana", time.time(), time.time()))
    c.commit()
    c.close()
    tok = ent.sesion()
    _, r = ent.foto(tok, 9, project_id=OTRO)
    assert r.status_code == 409 and r.json()["reason"] == "otro_proyecto"
    assert ent.fila("SELECT COUNT(*) n FROM evidence_images WHERE project_id=?", (OTRO,))["n"] == 0
    # el token tampoco abre el libro ni las imagenes (no es una sesion de usuario)
    assert requests.get(f"{ent.srv.base}/api/projects/{P}/mobile-photos", timeout=10).status_code == 401
    ent.foto(tok, 10)
    c = ent.fila("SELECT compound_id FROM evidence_images WHERE project_id=?", (P,))["compound_id"]
    assert requests.get(f"{ent.srv.base}/api/projects/{P}/evidence/{c}/file", timeout=10).status_code == 401
    # y por la ruta del token ya no se leen imagenes
    r = requests.get(f"{ent.srv.base}/sync/photos/{tok}?since=0", timeout=10)
    assert r.status_code == 200 and r.json()["photos"] == []


def test_una_persona_sin_acceso_al_proyecto_no_abre_sesion_ni_lista(ent):
    r = ent.llamar("otra", "POST", "/sync/session", json={"session_data": SESION, "project_id": P})
    assert r.status_code == 404
    assert ent.llamar("otra", "GET", f"/api/projects/{P}/mobile-photos").status_code == 404


def test_prueba_finalizada_rechaza_la_foto(ent):
    tok = ent.sesion()
    b, r = ent.foto(tok, 11, test="PLA-FIN")
    assert r.status_code == 409 and r.json()["reason"] == "finalizado"
    assert ent.pendientes() == [] and ent.fila("SELECT COUNT(*) n FROM evidence_images WHERE compound_id LIKE '%_evidence_mov_%'")["n"] == 0


def test_proyecto_cerrado_por_estado_rechaza_la_foto_y_el_celular_no_reintenta(ent):
    tok = ent.sesion()
    c = ent.con()
    c.execute("UPDATE projects SET status='closed' WHERE id=?", (P,))
    c.commit()
    c.close()
    b, r = ent.foto(tok, 12)
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado" and r.json()["error"], r.text    # 409: el celular la marca rechazada, sin reintento
    assert ent.pendientes() == [] and ent.fila("SELECT COUNT(*) n FROM evidence_images WHERE compound_id LIKE '%_evidence_mov_%'")["n"] == 0


def test_prueba_que_no_esta_en_la_sesion_o_sin_prueba(ent):
    tok = ent.sesion()
    _, r = ent.foto(tok, 12, test="NO-EXISTE")
    assert r.status_code == 422 and r.json()["reason"] == "prueba_desconocida"
    _, r = ent.foto(tok, 13, testId="")
    assert r.status_code == 400 and r.json()["reason"] == "prueba_requerida"


def test_sesion_sin_proyecto_no_recibe_fotos_durables(ent):
    tok = ent.sesion("adm", proyecto="")
    _, r = ent.foto(tok, 14)
    assert r.status_code == 409 and r.json()["reason"] == "sesion_sin_proyecto"


def test_tope_de_500_mb_por_proyecto(ent):
    c = ent.con()
    c.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at) VALUES (?,?,?,?,?)",
              (f"{P}_PLA-001_evidence_relleno", P, "x", 500 * 1024 * 1024 - 10, time.time()))
    c.commit()
    c.close()
    tok = ent.sesion()
    _, r = ent.foto(tok, 15)
    assert r.status_code == 413 and r.json()["reason"] == "tope_proyecto"
    assert ent.pendientes() == []


def test_tipo_invalido_se_rechaza_por_la_firma_real(ent):
    tok = ent.sesion()
    for contenido in (b"GIF89a" + bytes(40), b"esto no es una imagen" * 5, b"<svg xmlns='x'></svg>"):
        _, r = ent.foto(tok, 16, image="data:image/jpeg;base64," + base64.b64encode(contenido).decode(),
                        sha256=hashlib.sha256(contenido).hexdigest(), client_id="tipoinvalido12345")
        assert r.status_code == 415 and r.json()["reason"] == "tipo_no_admitido", r.text
    _, r = ent.foto(tok, 16, image="no-es-un-data-uri", client_id="tipoinvalido12345")
    assert r.status_code == 400
    assert ent.pendientes() == []


def test_foto_demasiado_grande(ent):
    tok = ent.sesion()
    grande = png(10, 10) + bytes(int(8.2 * 1024 * 1024))
    _, r = ent.foto(tok, 17, image=uri(grande, "image/png"), sha256=sha(grande))
    assert r.status_code == 413
    assert ent.pendientes() == []


def test_limite_de_fotos_por_sesion(ent):
    tok = ent.sesion()
    ref = hashlib.sha256(tok.encode()).hexdigest()[:16]
    c = ent.con()
    for i in range(200):
        c.execute("INSERT INTO mobile_photos (photo_id, project_id, test_id, client_id, compound_id, sha256, size_bytes, "
                  "status, created_by, created_at, session_ref) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (f"mp_{i}", P, "PLA-001", f"relleno{i:06d}", f"c{i}", "0" * 64, 10, "pending", "ana", time.time(), ref))
    c.commit()
    c.close()
    _, r = ent.foto(tok, 18)
    assert r.status_code == 413 and r.json()["reason"] == "limite_sesion"


def test_limite_de_velocidad_por_sesion(ent):
    tok = ent.sesion()
    b, r = ent.foto(tok, 19)
    assert r.status_code == 200 and not r.json().get('repetida')
    estados = [ent.foto(tok, 19)[1].status_code for _ in range(80)]
    assert 429 in estados and estados[0] == 200
    # tras el limite, lo guardado sigue ahi
    assert len(ent.pendientes()) == 1


def test_si_quitan_el_acceso_a_quien_abrio_la_sesion_las_fotos_nuevas_se_rechazan(ent):
    tok = ent.sesion()
    ent.foto(tok, 20)
    c = ent.con()
    c.execute("DELETE FROM project_access WHERE project_id=? AND user_id=(SELECT id FROM users WHERE username='ana')", (P,))
    c.commit()
    c.close()
    _, r = ent.foto(tok, 21)
    assert r.status_code == 404
    assert ent.fila("SELECT COUNT(*) n FROM mobile_photos")["n"] == 1
    # lo que ya habia llegado lo ve quien mantiene acceso
    assert len(ent.pendientes("adm")) == 1


def test_incorporar_marca_la_foto_y_queda_en_la_auditoria(ent):
    tok = ent.sesion()
    b, r = ent.foto(tok, 22)
    pid = r.json()["id"]
    r = ent.llamar("adm", "POST", f"/api/projects/{P}/mobile-photos/{pid}/incorporate", json={})
    assert r.status_code == 200 and r.json()["ok"] and r.json()["status"] == "incorporated"
    assert ent.pendientes() == [] and len(ent.pendientes(estado="incorporated")) == 1
    f = ent.fila("SELECT status, resolved_by FROM mobile_photos WHERE photo_id=?", (pid,))
    assert (f["status"], f["resolved_by"]) == ("incorporated", "adm")
    ev = ent.eventos("mobile_photo_incorporate")
    assert len(ev) == 1 and ev[0]["username"] == "adm" and "PLA-001" in ev[0]["detail"]
    # repetir es idempotente para quien ya la incorporo y la imagen sigue en la evidencia del proyecto
    r = ent.llamar("adm", "POST", f"/api/projects/{P}/mobile-photos/{pid}/incorporate", json={})
    assert r.status_code == 200 and r.json().get("ya") is True
    assert len(ent.eventos("mobile_photo_incorporate")) == 1
    assert ent.fila("SELECT COUNT(*) n FROM evidence_images WHERE project_id=? AND compound_id LIKE '%_evidence_mov_%'", (P,))["n"] == 1
    # una incorporada ya no se puede descartar
    r = ent.llamar("adm", "POST", f"/api/projects/{P}/mobile-photos/{pid}/discard", json={})
    assert r.status_code == 409 and r.json()["reason"] == "ya_resuelta"


def test_descartar_borra_la_imagen_y_deja_rastro(ent):
    tok = ent.sesion()
    b, r = ent.foto(tok, 23)
    pid = r.json()["id"]
    r = ent.llamar("ana", "POST", f"/api/projects/{P}/mobile-photos/{pid}/discard", json={"motivo": "salio movida"})
    assert r.status_code == 200 and r.json()["status"] == "discarded"
    assert ent.fila("SELECT COUNT(*) n FROM evidence_images WHERE project_id=? AND compound_id LIKE '%_evidence_mov_%'", (P,))["n"] == 0
    assert ent.pendientes() == []
    ev = ent.eventos("mobile_photo_discard")
    assert len(ev) == 1 and ev[0]["username"] == "ana" and "salio movida" in ev[0]["detail"]
    # el celular que reenvia lo mismo no la resucita
    b2, r2 = ent.foto(tok, 23)
    assert r2.status_code == 200 and r2.json()["status"] == "discarded"
    assert ent.pendientes() == [] and ent.fila("SELECT COUNT(*) n FROM evidence_images WHERE compound_id LIKE '%_evidence_mov_%'")["n"] == 0


def test_permisos_para_incorporar_y_descartar(ent):
    tok = ent.sesion()
    _, r = ent.foto(tok, 24)
    pid = r.json()["id"]
    for ruta in ("incorporate", "discard"):
        assert ent.llamar("aud", "POST", f"/api/projects/{P}/mobile-photos/{pid}/{ruta}", json={}).status_code == 403
        assert ent.llamar("otra", "POST", f"/api/projects/{P}/mobile-photos/{pid}/{ruta}", json={}).status_code == 404
    assert ent.llamar("aud", "GET", f"/api/projects/{P}/mobile-photos").status_code in (403, 200)
    assert ent.pendientes() and ent.fila("SELECT status FROM mobile_photos")["status"] == "pending"
    assert ent.llamar("ana", "POST", f"/api/projects/{P}/mobile-photos/inexistente/discard", json={}).status_code == 404


def test_no_se_incorpora_a_una_prueba_que_se_finalizo_despues(ent):
    tok = ent.sesion()
    _, r = ent.foto(tok, 25)
    pid = r.json()["id"]
    snap = json.loads(json.dumps(SNAP))
    snap["tests"][0]["finalized"] = True
    c = ent.con()
    c.execute("UPDATE projects SET snapshot_json=? WHERE id=?", (json.dumps(snap), P))
    c.commit()
    c.close()
    r = ent.llamar("ana", "POST", f"/api/projects/{P}/mobile-photos/{pid}/incorporate", json={})
    assert r.status_code == 409 and r.json()["reason"] == "finalizado"
    assert len(ent.pendientes()) == 1                                   # sigue pendiente: se puede descartar
    r = ent.llamar("ana", "POST", f"/api/projects/{P}/mobile-photos/{pid}/discard", json={})
    assert r.status_code == 200


def test_actualizar_la_sesion_no_crea_otra(ent):
    tok = ent.sesion()
    nuevos = {"tests": [{"id": "PLA-001", "name": "Renombrada"}], "groups": [], "protocols": []}
    r = ent.llamar("ana", "POST", "/sync/session", json={"token": tok, "session_data": nuevos, "project_id": P})
    assert r.status_code == 200 and r.json()["token"] == tok
    assert ent.fila("SELECT COUNT(*) n FROM sync_sessions")["n"] == 1
    got = requests.get(f"{ent.srv.base}/sync/session/{tok}", timeout=10).json()
    assert got["session_data"]["tests"][0]["name"] == "Renombrada" and got["project_id"] == P
    # un token ajeno (de otra persona) no se pisa: se crea una sesion propia
    r = ent.llamar("adm", "POST", "/sync/session", json={"token": tok, "session_data": SESION, "project_id": P})
    assert r.status_code == 200 and r.json()["token"] != tok


def test_el_celular_conectado_se_informa_a_la_pc(ent):
    tok = ent.sesion()
    r = ent.llamar("ana", "GET", f"/api/projects/{P}/mobile-photos")
    assert r.json()["mobile_connected"] is False
    requests.get(f"{ent.srv.base}/sync/session/{tok}", timeout=10)
    assert ent.llamar("ana", "GET", f"/api/projects/{P}/mobile-photos").json()["mobile_connected"] is True


def test_borrar_el_proyecto_borra_el_libro(ent):
    tok = ent.sesion()
    ent.foto(tok, 26)
    r = ent.llamar("sup", "DELETE", f"/api/projects/{P}")
    assert r.status_code == 200, r.text
    assert ent.fila("SELECT COUNT(*) n FROM mobile_photos")["n"] == 0


# ── Validación barata antes de leer el cuerpo / sesión sin lista de pruebas ──────────────────────────────────────
def _cruda(ent, cabeceras, cuerpo_bytes, largo_declarado=None):
    """POST /sync/photo por un socket, con control del Content-Length declarado."""
    import socket
    from urllib.parse import urlparse
    u = urlparse(ent.srv.base)
    largo = len(cuerpo_bytes) if largo_declarado is None else largo_declarado
    cab = "".join(f"{k}: {v}\r\n" for k, v in cabeceras.items())
    req = (f"POST /sync/photo HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\nContent-Type: application/json\r\n"
           f"Content-Length: {largo}\r\nConnection: close\r\n{cab}\r\n").encode() + cuerpo_bytes
    s = socket.create_connection((u.hostname, u.port), timeout=20)
    try:
        s.sendall(req)
        buf = b""
        while True:
            try:
                d = s.recv(65536)
            except OSError:
                break
            if not d:
                break
            buf += d
    finally:
        s.close()
    return int(buf.split(b" ", 2)[1]) if buf else 0


def test_el_tamano_declarado_excesivo_se_rechaza_sin_leer_el_cuerpo(ent):
    tok = ent.sesion()
    # declara 13 MB y manda solo unos bytes: si el servidor intentara leerlo se colgaría esperando
    assert _cruda(ent, {"X-Sync-Token": tok}, b'{"x":1}', largo_declarado=13 * 1024 * 1024) == 413


def test_token_por_cabecera_invalido_se_rechaza_antes_de_leer(ent):
    for malo in ("corto", "a" * 44, "a" * 42 + "!"):
        assert _cruda(ent, {"X-Sync-Token": malo}, b"{}", largo_declarado=5 * 1024 * 1024) == 404
    assert _cruda(ent, {"X-Sync-Token": "a" * 43}, b"{}", largo_declarado=5 * 1024 * 1024) == 404   # forma buena, sin sesión


def test_token_por_cabecera_con_sesion_vigente_guarda_la_foto(ent):
    tok = ent.sesion()
    b = png(16, 16, azar=31)
    cuerpo = {"client_id": "cabecera0000abc", "testId": "PLA-001", "step": 1, "image": uri(b, "image/jpeg"),
              "sha256": sha(b), "resultado": "PASA", "sourceType": "mobile-camera"}     # sin token en el cuerpo
    r = requests.post(ent.srv.base + "/sync/photo", json=cuerpo, headers={"X-Sync-Token": tok}, timeout=20)
    assert r.status_code == 200 and r.json()["ok"], r.text
    otro = dict(cuerpo, client_id="cabecera0000abd", token="b" * 43)
    r = requests.post(ent.srv.base + "/sync/photo", json=otro, headers={"X-Sync-Token": tok}, timeout=20)
    assert r.status_code == 400 and r.json()["reason"] == "token_distinto"


def test_pagina_vieja_con_token_solo_en_el_cuerpo_sigue_funcionando_y_la_forma_se_exige(ent):
    tok = ent.sesion()
    _, r = ent.foto(tok, 32)
    assert r.status_code == 200
    _, r = ent.foto("corto", 33)
    assert r.status_code == 404
    _, r = ent.foto(None, 34)
    assert r.status_code == 404


def test_sesion_sin_lista_de_pruebas_rechaza_la_foto(ent):
    tok = ent.sesion(datos={"groups": [], "protocols": []})            # sin "tests"
    _, r = ent.foto(tok, 35)
    assert r.status_code == 422 and r.json()["reason"] == "sesion_sin_pruebas", r.text
    tok2 = ent.sesion(datos={"tests": "no-es-lista"})
    _, r = ent.foto(tok2, 36)
    assert r.status_code == 422 and r.json()["reason"] == "sesion_sin_pruebas"
    assert ent.pendientes() == []


def test_foto_sin_resultado_queda_con_resultado_vacio_no_pasa(ent):
    """Un resultado que el celular no manda no se supone PASA: queda vacio. Uno explicito se conserva; uno invalido se rechaza."""
    tok = ent.sesion()
    b = png(16, 16, azar=71)
    base = {"token": tok, "client_id": "cli0071abcdef", "testId": "PLA-001", "step": 1, "image": uri(b, "image/jpeg"),
            "sha256": sha(b), "description": "sin resultado", "sourceType": "mobile-camera"}
    r = requests.post(ent.srv.base + "/sync/photo", json=base, timeout=20)           # sin la clave `resultado`
    assert r.status_code == 200, r.text
    b2 = png(16, 16, azar=72)
    r2 = requests.post(ent.srv.base + "/sync/photo", json=dict(base, client_id="cli0072abcdef", image=uri(b2, "image/jpeg"),
                                                              sha256=sha(b2), resultado=""), timeout=20)      # vacio explicito
    assert r2.status_code == 200, r2.text
    b3 = png(16, 16, azar=73)
    r3 = requests.post(ent.srv.base + "/sync/photo", json=dict(base, client_id="cli0073abcdef", image=uri(b3, "image/jpeg"),
                                                              sha256=sha(b3), resultado="NO PASA"), timeout=20)
    assert r3.status_code == 200, r3.text
    b4 = png(16, 16, azar=74)
    r4 = requests.post(ent.srv.base + "/sync/photo", json=dict(base, client_id="cli0074abcdef", image=uri(b4, "image/jpeg"),
                                                              sha256=sha(b4), resultado="TAL VEZ"), timeout=20)
    assert r4.status_code == 400, r4.text
    por_id = {p["id"]: p for p in ent.pendientes()}
    assert por_id[r.json()["id"]]["resultado"] == ""
    assert por_id[r2.json()["id"]]["resultado"] == ""
    assert por_id[r3.json()["id"]]["resultado"] == "NO PASA"
