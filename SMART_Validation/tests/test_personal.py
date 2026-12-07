"""
Registro de personal DERIVADO del proyecto:
  GET  /api/projects/{id}/personal     firmantes sellados (agrupados por persona), involucrados confirmados y propuestos
  POST /api/projects/{id}/involucrados lista de involucrados (personas que participaron sin firmar)
Firmas simulado (stub HTTP, con PUT para ver lo que viaja por el puente); server.py real con base descartable.
Datos sinteticos. El correo de las personas no aparece en ninguna salida ni viaja por el puente.
"""
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

from _permisos_helper import _con, _insertar, cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario
from test_firma_status import doc, sellado
from test_hallazgos_servidor import Srv
from test_people_book import BRIDGE_KEY, firmante

SECRET = "p" * 40
P1 = "proj_1900000101_aaaaaa"
P2 = "proj_1900000102_bbbbbb"
P_AJENO = "proj_1900000103_cccccc"
_RE_STATUS = re.compile(r"^/bridge/projects/([^/]+)/documents-status$")
_RE_SIGNERS = re.compile(r"^/bridge/projects/([^/]+)/sealed-signers$")
_RE_PUT = re.compile(r"^/bridge/projects/([^/]+)/documents/([^/]+)$")


class Firmas:
    def __init__(self):
        self.reset()
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _r(self, code, body):
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                if self.headers.get("X-Bridge-Key") != BRIDGE_KEY:
                    return self._r(401, {"detail": "no"})
                if outer.caido:
                    return self._r(500, {"detail": "boom"})
                if _RE_STATUS.match(self.path):
                    return self._r(200, {"ok": True, "documents": outer.docs})
                if _RE_SIGNERS.match(self.path):
                    cuerpo = {"ok": True, "entries": outer.entries}
                    if outer.review is not None:
                        cuerpo["review_entries"] = outer.review
                    return self._r(200, cuerpo)
                self._r(404, {"detail": "nf"})

            def do_PUT(self):
                n = int(self.headers.get("Content-Length") or 0)
                cuerpo = json.loads(self.rfile.read(n) or b"{}")
                outer.puts.append((self.path, cuerpo))
                if _RE_PUT.match(self.path):
                    return self._r(200, {"ok": True})
                self._r(200, {"ok": True})

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def reset(self):
        self.caido = False
        self.docs = []
        self.entries = []
        self.review = None
        self.puts = []


@pytest.fixture(scope="module")
def ent():
    d = tempfile.mkdtemp(prefix="sv_personal_")
    f = Firmas()
    s = Srv(d, AUTH_SECRET_KEY=SECRET, FIRMAS_BASE_URL=f.url, BRIDGE_API_KEY=BRIDGE_KEY,
            FIRMA_STATUS_TTL_S="0.2", FIRMA_STATUS_TTL_FALLO_S="0.2")
    for u, rol in (("adm_a", "admin"), ("adm_b", "admin"), ("ana_a", "analyst"), ("aud_a", "auditor"), ("cli_a", "client")):
        sembrar_usuario(s.db_path, u, rol)
    for p in (P1, P2, P_AJENO):
        sembrar_proyecto(s.db_path, p, "Proyecto " + p[-6:], creado_por="adm_a")
    for u in ("adm_a", "ana_a", "aud_a", "cli_a"):
        dar_acceso(s.db_path, u, P1)
    dar_acceso(s.db_path, "adm_a", P2)
    dar_acceso(s.db_path, "adm_b", P_AJENO)
    yield s, f
    s.stop()
    f.srv.shutdown()
    shutil.rmtree(d, ignore_errors=True)


def ses(s, usuario):
    se = requests.Session()
    se.cookies.update(cookie_para(s.db_path, SECRET, usuario))
    return se


def get_personal(s, pid, usuario="adm_a"):
    r = ses(s, usuario).get(f"{s.base}/api/projects/{pid}/personal", timeout=15)
    return r


def post_invol(s, pid, cuerpo, usuario="adm_a"):
    return ses(s, usuario).post(f"{s.base}/api/projects/{pid}/involucrados", json=cuerpo, timeout=15)


def _limpiar(s, pid):
    con = _con(s.db_path)
    con.execute("UPDATE projects SET involucrados=NULL WHERE id=?", (pid,))
    con.execute("DELETE FROM documents WHERE project_id=? AND doc_type='PEOPLE'", (pid,))
    con.commit()
    con.close()


def _esperar_cache():
    time.sleep(0.4)      # el cache de Firmas vive 0.2 s en este entorno


# ── GET /personal ────────────────────────────────────────────────────────────────────────────────────────────
def test_agrupa_firmantes_por_persona_con_roles_y_documentos(ent):
    s, f = ent
    f.reset(); _limpiar(s, P1)
    f.docs = [sellado("URS"), sellado("PIQ")]
    f.entries = [firmante("URS", "Ana Perez", role_label="Aprobador", signed_at=1764691300.0),
                 firmante("PIQ", "Ana Perez", role_label="Aprobador", signed_at=1764691400.0),
                 firmante("URS", "Beto Gomez", username="beto.gomez", role_label="QA", sign_order=2)]
    f.review = [firmante("URS", "Ana Perez", phase="review", role_label="Revisor", sign_order=None)]
    _esperar_cache()
    j = get_personal(s, P1).json()
    assert j["ok"] is True and j["disponible"] is True and j["desactualizado"] is False
    por = {x["nombre"]: x for x in j["firmantes"]}
    assert set(por) == {"Ana Perez", "Beto Gomez"}
    ana = por["Ana Perez"]
    assert sorted(ana["roles"]) == ["Aprobador", "Revisor"] and ana["iniciales"] == "AP"
    assert [(d["doc_type"], d["fase"]) for d in ana["documentos"]] == [
        ("URS", "approval"), ("URS", "review"), ("PIQ", "approval")]
    assert por["Beto Gomez"]["roles"] == ["QA"]
    assert j["involucrados"] == [] and "email" not in json.dumps(j).lower()
    assert set(ana) == {"nombre", "iniciales", "roles", "documentos"}


def test_firma_de_documento_no_aprobado_no_figura(ent):
    s, f = ent
    f.reset(); _limpiar(s, P1)
    f.docs = [sellado("URS"), doc("PIQ", approval_round="open", signers_total=2, signers_signed=1)]
    f.entries = [firmante("URS"), firmante("PIQ", "Otro", username="otro")]
    _esperar_cache()
    j = get_personal(s, P1).json()
    assert [x["nombre"] for x in j["firmantes"]] == ["Ana Perez"]


def test_firmas_caido_sin_dato_previo_no_inventa_ni_muestra_vacio_como_firmas(ent):
    s, f = ent
    f.reset(); f.caido = True; _limpiar(s, P2)
    j = get_personal(s, P2).json()
    assert j["ok"] is True and j["disponible"] is False and j["firmantes"] == [] and j["desactualizado"] is False


def test_firmas_caido_devuelve_ultima_respuesta_buena_marcada_desactualizada(ent):
    s, f = ent
    f.reset(); _limpiar(s, P1)
    f.docs = [sellado("URS")]
    f.entries = [firmante("URS", "Carla Sintetica", username="carla")]
    _esperar_cache()
    ok = get_personal(s, P1).json()
    assert ok["disponible"] is True and ok["firmantes"][0]["nombre"] == "Carla Sintetica"
    f.caido = True
    _esperar_cache()
    j = get_personal(s, P1).json()
    assert j["disponible"] is False and j["desactualizado"] is True
    assert [x["nombre"] for x in j["firmantes"]] == ["Carla Sintetica"] and isinstance(j["firmantes_a_las"], float)


def test_proyecto_inexistente_404(ent):
    s, f = ent
    r = get_personal(s, "proj_1900000999_zzzzzz")
    assert r.status_code in (403, 404)


# ── permisos ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_permisos_lectura_por_rol_y_proyecto(ent):
    s, f = ent
    f.reset(); _limpiar(s, P1)
    f.docs = [sellado("URS")]
    f.entries = [firmante("URS", "Nombre Reservado")]
    _esperar_cache()
    assert get_personal(s, P1, "adm_a").status_code == 200            # control positivo
    for u in ("ana_a", "aud_a", "cli_a", "adm_b"):       # igual que /people-book: solo quien trabaja los documentos
        r = get_personal(s, P1, u)
        assert r.status_code in (401, 403, 404), (u, r.status_code)
        assert "Nombre Reservado" not in r.text
    assert requests.get(f"{s.base}/api/projects/{P1}/personal", timeout=10).status_code in (401, 403)


def test_permisos_escritura_por_rol_y_proyecto(ent):
    s, f = ent
    _limpiar(s, P1)
    cuerpo = {"involucrados": [{"nombre": "Eva Ejemplo", "rol": "Ejecutora"}]}
    assert post_invol(s, P1, cuerpo, "adm_a").status_code == 200       # control positivo
    for u in ("ana_a", "aud_a", "cli_a", "adm_b"):
        r = post_invol(s, P1, {"involucrados": [{"nombre": "Intruso Sintetico", "rol": ""}]}, u)
        assert r.status_code in (401, 403, 404), (u, r.status_code)
    con = _con(s.db_path)
    guardado = con.execute("SELECT involucrados FROM projects WHERE id=?", (P1,)).fetchone()["involucrados"]
    con.close()
    assert "Intruso" not in guardado and "Eva Ejemplo" in guardado
    assert requests.post(f"{s.base}/api/projects/{P1}/involucrados", json=cuerpo, timeout=10).status_code in (401, 403)


# ── involucrados: validacion, auditoria y no duplicar firmantes ─────────────────────────────────────────────
@pytest.mark.parametrize("cuerpo", [
    {"involucrados": "x"},
    {"involucrados": [{"nombre": "A", "rol": "r", "email": "a@b.c"}]},
    {"involucrados": [{"nombre": "A", "iniciales": "ZZ"}]},
    {"involucrados": [{"nombre": ""}]},
    {"involucrados": [{"nombre": "   "}]},
    {"involucrados": [{"nombre": "x" * 121}]},
    {"involucrados": [{"nombre": "Ok", "rol": "r" * 121}]},
    {"involucrados": [{"nombre": "Mal\x07nombre"}]},
    {"involucrados": [{"nombre": "Mal‮nombre"}]},
    {"involucrados": [{"nombre": "Ok", "rol": "ro\x1bl"}]},
    {"involucrados": [{"nombre": 5}]},
    {"involucrados": ["texto"]},
    {"involucrados": [{"nombre": "Ana"}, {"nombre": "ANA "}]},
    {"involucrados": [{"nombre": f"P{i}"} for i in range(51)]},
    {"involucrados": [], "otro": 1},
    {},
])
def test_involucrados_invalidos_se_rechazan_y_no_cambian_nada(ent, cuerpo):
    s, f = ent
    _limpiar(s, P1)
    assert post_invol(s, P1, {"involucrados": [{"nombre": "Base Sintetica", "rol": "x"}]}).status_code == 200
    r = post_invol(s, P1, cuerpo)
    assert r.status_code == 400 and r.json()["ok"] is False
    con = _con(s.db_path)
    guardado = json.loads(con.execute("SELECT involucrados FROM projects WHERE id=?", (P1,)).fetchone()["involucrados"])
    con.close()
    assert guardado == [{"nombre": "Base Sintetica", "rol": "x"}]


def test_involucrados_limite_justo_50_y_rol_vacio_se_aceptan(ent):
    s, f = ent
    _limpiar(s, P1)
    lista = [{"nombre": f"Persona {i}", "rol": ""} for i in range(50)]
    lista[0]["nombre"] = "n" * 120
    assert post_invol(s, P1, {"involucrados": lista}).status_code == 200
    assert post_invol(s, P1, {"involucrados": []}).status_code == 200


def test_involucrados_auditoria_con_valor_anterior_y_nuevo(ent):
    s, f = ent
    _limpiar(s, P1)
    post_invol(s, P1, {"involucrados": [{"nombre": "Uno Sintetico", "rol": "A"}]})
    post_invol(s, P1, {"involucrados": [{"nombre": "Dos Sintetico", "rol": "B"}]})
    con = _con(s.db_path)
    filas = con.execute("SELECT username, detail FROM audit_events WHERE project_id=? AND action='project_involucrados_set' "
                        "ORDER BY id DESC LIMIT 2", (P1,)).fetchall()
    con.close()
    ultimo = filas[0]["detail"]
    assert filas[0]["username"] == "adm_a"
    assert "Uno Sintetico" in ultimo and "Dos Sintetico" in ultimo
    assert ultimo.index("Uno Sintetico") < ultimo.index("Dos Sintetico")       # antes, despues
    assert "Antes: []" in filas[1]["detail"]


def test_involucrado_que_es_firmante_se_muestra_una_sola_vez_como_firmante(ent):
    s, f = ent
    f.reset(); _limpiar(s, P1)
    f.docs = [sellado("URS")]
    f.entries = [firmante("URS", "Ana Perez")]
    post_invol(s, P1, {"involucrados": [{"nombre": "ana  PÉREZ", "rol": "Ejecutora"}, {"nombre": "Luis Soto", "rol": "Ejecutor"}]})
    _esperar_cache()
    j = get_personal(s, P1).json()
    assert [x["nombre"] for x in j["firmantes"]] == ["Ana Perez"]
    assert [x["nombre"] for x in j["involucrados"]] == ["Luis Soto"]
    assert j["involucrados"][0]["origen"] == "manual" and j["involucrados"][0]["iniciales"] == "LS"
    # lo guardado no se toca: si deja de firmar, vuelve a figurar como involucrada
    con = _con(s.db_path)
    assert "ana  PÉREZ" in con.execute("SELECT involucrados FROM projects WHERE id=?", (P1,)).fetchone()["involucrados"] \
        or "ana  P" in con.execute("SELECT involucrados FROM projects WHERE id=?", (P1,)).fetchone()["involucrados"]
    con.close()


# ── propuestos ──────────────────────────────────────────────────────────────────────────────────────────────
def test_propuestos_desde_ejecuciones_y_registro_anterior_sin_duplicar(ent):
    s, f = ent
    f.reset(); _limpiar(s, P1)
    f.docs = [sellado("URS")]
    f.entries = [firmante("URS", "Ana Perez")]
    con = _con(s.db_path)
    snap = {"systemInfo": {}, "executor": "Laura Gomez",
            "tests": [{"id": "t1", "executor": "Marcos Prueba",
                       "evidences": [{"executor": "Ana Perez"}, {"executor": "Laura  gomez"}, {"executor": "Pia\x07Mala"}]}],
            "groups": [], "protocols": []}
    con.execute("UPDATE projects SET snapshot_json=? WHERE id=?", (json.dumps(snap), P1))
    con.execute("UPDATE test_executions SET executed_by='adm_a' WHERE project_id=?", (P1,))
    _insertar(con, "documents", {
        "id": P1 + "_PEOPLE", "project_id": P1, "doc_type": "PEOPLE", "code": "PEOPLE-001", "title": "Personal",
        "version": 1, "rev": 1, "status": "draft", "created_by": "seed", "created_at": time.time(), "updated_at": time.time(),
        "json_data": json.dumps({"type": "PEOPLE", "personas": [
            {"nombre": "Ana Perez", "rol": "QA", "email": "ana@ejemplo.invalid", "esMaestro": True},
            {"nombre": "Raul Viejo", "rol": "Revisor", "email": "raul@ejemplo.invalid"}]})})
    con.commit(); con.close()
    _esperar_cache()
    j = get_personal(s, P1).json()
    nombres = {x["nombre"]: x for x in j["propuestos"]}
    assert set(nombres) == {"Laura Gomez", "Marcos Prueba", "Nombre adm_a", "Raul Viejo"}
    assert nombres["Raul Viejo"]["rol"] == "Revisor" and nombres["Raul Viejo"]["fuente"] == "registro_anterior"
    assert nombres["Marcos Prueba"]["origen"] == "propuesto" and nombres["Marcos Prueba"]["fuente"] == "ejecucion"
    assert "ejemplo.invalid" not in json.dumps(j)           # el correo nunca sale
    # confirmar una propuesta la saca de las propuestas y la pasa a involucrados
    post_invol(s, P1, {"involucrados": [{"nombre": "Marcos Prueba", "rol": "Ejecutor"}]})
    j = get_personal(s, P1).json()
    assert "Marcos Prueba" not in [x["nombre"] for x in j["propuestos"]]
    assert [x["nombre"] for x in j["involucrados"]] == ["Marcos Prueba"]
    # el documento viejo no se modifica ni se borra
    con = _con(s.db_path)
    assert con.execute("SELECT COUNT(*) AS n FROM documents WHERE project_id=? AND doc_type='PEOPLE'", (P1,)).fetchone()["n"] == 1
    con.close()


# ── puente ───────────────────────────────────────────────────────────────────────────────────────────────────
def _enviar(s, pid, tipo="URS"):
    return ses(s, "adm_a").post(f"{s.base}/api/projects/{pid}/documents/{tipo}/send-to-firmas", timeout=15)


def test_el_envio_por_el_puente_lleva_involucrados_sin_correos(ent):
    s, f = ent
    f.reset(); _limpiar(s, P2)
    r = _enviar(s, P2)
    assert r.status_code == 200, r.text
    proyecto = f.puts[-1][1]["project"]
    assert "involucrados" not in proyecto                       # nunca cargados: no se manda (Firmas no toca lo suyo)
    post_invol(s, P2, {"involucrados": [{"nombre": "Eva Ejemplo", "rol": "Ejecutora"}]})
    f.puts.clear()
    assert _enviar(s, P2).status_code == 200
    cuerpo = f.puts[-1][1]
    assert cuerpo["project"]["involucrados"] == [{"nombre": "Eva Ejemplo", "rol": "Ejecutora"}]
    assert "@" not in json.dumps(cuerpo["project"])
    post_invol(s, P2, {"involucrados": []})
    f.puts.clear()
    _enviar(s, P2)
    assert f.puts[-1][1]["project"]["involucrados"] == []        # lista vacia confirmada: Firmas tambien la vacia


def test_personal_no_se_envia_a_firmas(ent):
    s, f = ent
    f.reset()
    r = _enviar(s, P1, "PEOPLE")
    assert r.status_code == 409 and r.json()["reason"] == "derivado"
    assert f.puts == []


def test_people_book_sigue_igual(ent):
    s, f = ent
    f.reset(); f.caido = True
    _esperar_cache()
    r = ses(s, "adm_a").get(f"{s.base}/api/projects/{P1}/people-book", timeout=10)
    assert r.json() == {"ok": True, "disponible": False, "entries": []}
