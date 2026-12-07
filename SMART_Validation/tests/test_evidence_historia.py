"""
GET /api/projects/{id}/evidence-historia: lo que el anexo de evidencias (AEX) necesita para contar la custodia.

Solo lectura, mismo permiso que leer el reporte de ejecuciones (admin, analista y auditor miembros del proyecto), todo
filtrado por proyecto, sin nombres de usuario crudos y sin el superadministrador. Los eventos de subida, reemplazo y
borrado se producen con el flujo real del servidor (no se arman a mano) para que el lector y el escritor del detalle
queden probados juntos. server.py real en un proceso aparte, base y DATA_DIR descartables.
"""
import base64
import shutil
import sqlite3
import tempfile
import time

import pytest
import requests

from _permisos_helper import cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario
from test_hallazgos_servidor import Srv

SECRET = "t" * 40
P = "proj_1900000301_aaaaaa"       # el proyecto de la prueba
Q = "proj_1900000302_bbbbbb"       # otro proyecto: nada suyo puede aparecer en la respuesta de P
PNG1 = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n-version-uno").decode()
PNG2 = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n-version-dos").decode()
PNG3 = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n-version-tres").decode()


def cid(p, t, u):
    return f"{p}_{t}_evidence_{u}"


class Ent:
    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="sv_evhist_")
        self.srv = Srv(self.tmp, AUTH_SECRET_KEY=SECRET)
        self.db = self.srv.db_path
        sembrar_usuario(self.db, "sa_u", "admin", superadmin=True)
        for u, rol in (("adm", "admin"), ("ana", "analyst"), ("aud", "auditor"), ("adm_q", "admin"), ("cli", "client")):
            sembrar_usuario(self.db, u, rol)
        for p in (P, Q):
            sembrar_proyecto(self.db, p, "Proyecto " + p[-6:])
        for u in ("adm", "ana", "aud", "cli"):
            dar_acceso(self.db, u, P)
        dar_acceso(self.db, "adm_q", Q)

    def con(self):
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def llamar(self, usuario, metodo, ruta, cuerpo=None):
        h = {}
        if usuario:
            h["Cookie"] = "smart_token=" + cookie_para(self.db, SECRET, usuario)["smart_token"]
        kw = {"json": cuerpo} if cuerpo is not None else {}
        return requests.request(metodo, self.srv.base + ruta, headers=h, allow_redirects=False, timeout=40, **kw)

    def historia(self, usuario, proyecto=P):
        return self.llamar(usuario, "GET", f"/api/projects/{proyecto}/evidence-historia")

    def evento(self, proyecto, usuario, accion, detalle, cuando):
        c = self.con()
        c.execute("INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) "
                  "VALUES (?,?,?,?,?,?,?)", (proyecto, None, usuario, accion, detalle, "127.0.0.1", cuando))
        c.commit()
        c.close()


@pytest.fixture(scope="module")
def ent():
    e = Ent()
    yield e
    e.srv.stop()
    shutil.rmtree(e.tmp, ignore_errors=True)


@pytest.fixture(scope="module")
def flujo(ent):
    """Flujo real de una evidencia en P: alta, reemplazo, otro reemplazo y borrado; mas una evidencia de otro proyecto."""
    c1, c2 = cid(P, "t1", "u1"), cid(P, "t1", "u2")
    ent.llamar("adm", "POST", f"/api/projects/{P}/evidence", {"images": {c1: PNG1, c2: PNG1}})
    ent.llamar("adm", "POST", f"/api/projects/{P}/evidence", {"images": {c1: PNG2}})        # reemplazo de c1
    ent.llamar("adm", "POST", f"/api/projects/{P}/evidence", {"images": {c1: PNG3}})        # otro reemplazo de c1
    ent.llamar("adm", "DELETE", f"/api/projects/{P}/evidence/{c2}")                         # retirada de c2
    ent.llamar("adm_q", "POST", f"/api/projects/{Q}/evidence", {"images": {cid(Q, "t9", "z1"): PNG1}})
    ent.llamar("adm_q", "POST", f"/api/projects/{Q}/evidence", {"images": {cid(Q, "t9", "z1"): PNG2}})
    # eventos de finalizacion que escribe el servidor, con la forma real de su detalle (uno con un nombre dentro)
    ahora = time.time()
    ent.evento(P, "ana", "execution_finalize", "Prueba t1: resultado sin resultado -> Aprobado; ejecutor anterior otra_persona; finalizó la prueba", ahora + 1)
    ent.evento(P, "ana", "entity_reopened", "tests t1: reabierta", ahora + 2)
    ent.evento(P, "sa_u", "entity_finalized", "tests t1: finalizada", ahora + 3)       # autor superadministrador
    ent.evento(Q, "adm_q", "entity_finalized", "tests t9: finalizada", ahora + 4)
    return c1, c2


def test_lee_alta_reemplazos_y_retirada_con_su_forma(ent, flujo):
    c1, c2 = flujo
    r = ent.historia("adm")
    assert r.status_code == 200 and r.json()["ok"] is True
    ev = r.json()["eventos"]
    acciones = [e["accion"] for e in ev]
    assert acciones.count("evidence_upload") == 1 and acciones.count("evidence_replace") == 2
    assert acciones.count("evidence_delete") == 1
    altas = [e for e in ev if e["accion"] == "evidence_upload"][0]
    assert altas["n"] == 2 and {i["id"] for i in altas["items"]} == {c1, c2} and altas["sin_detalle"] == 0
    reemplazos = [e for e in ev if e["accion"] == "evidence_replace"]
    for e in reemplazos:
        assert e["n"] == 1 and e["items"][0]["id"] == c1 and e["items"][0]["prueba"] == "t1"
        assert len(e["items"][0]["huella_anterior"]) == 12 and len(e["items"][0]["huella_nueva"]) == 12
    # la huella nueva de un reemplazo es la anterior del siguiente: la cadena se puede seguir
    assert reemplazos[0]["items"][0]["huella_nueva"] == reemplazos[1]["items"][0]["huella_anterior"]
    borr = [e for e in ev if e["accion"] == "evidence_delete"][0]
    assert borr["id"] == c2 and borr["prueba"] == "t1" and borr["prueba_id"] == "t1" and len(borr["huella"]) == 12
    assert all(isinstance(e["cuando"], float) for e in ev)
    assert [e["cuando"] for e in ev] == sorted(e["cuando"] for e in ev)       # en orden cronologico


def test_finalizaciones_estructuradas_y_sin_texto_crudo(ent, flujo):
    ev = ent.historia("adm").json()["eventos"]
    fin = [e for e in ev if e["accion"] == "execution_finalize"][0]
    assert fin["prueba"] == "t1" and "otra_persona" not in repr(fin)
    assert [e for e in ev if e["accion"] == "entity_reopened"][0]["entidad"] == "t1"
    assert [e for e in ev if e["accion"] == "entity_reopened"][0]["tipo"] == "tests"
    assert "otra_persona" not in ent.historia("adm").text            # ningun nombre que solo estaba en el detalle


def test_quien_es_el_nombre_visible_y_el_superadmin_no_figura(ent, flujo):
    r = ent.historia("adm").json()
    quien = {e["accion"]: e["quien"] for e in r["eventos"]}
    assert quien["execution_finalize"] == "Nombre ana"           # display_name, no el usuario
    assert quien["entity_finalized"] is None                      # lo hizo el superadministrador: no figura
    assert "sa_u" not in ent.historia("adm").text and "Nombre sa_u" not in ent.historia("adm").text
    assert "ana" not in {v for e in r["eventos"] for v in (e["quien"],) if v and v == "ana"}   # nunca el usuario crudo
    # la primera subida de cada imagen: cuando y por quien (nombre visible)
    img = r["evidencias"][flujo[0]]
    assert isinstance(img["creada"], float) and img["creada_por"] == "Nombre adm"


def test_no_mezcla_proyectos(ent, flujo):
    t = ent.historia("adm").text
    assert "t9" not in t and "z1" not in t and Q not in t
    q = ent.historia("adm_q", Q).json()
    assert {e["accion"] for e in q["eventos"]} >= {"evidence_upload", "evidence_replace", "entity_finalized"}
    assert cid(Q, "t9", "z1") in q["evidencias"] and all(k.startswith(Q + "_") for k in q["evidencias"])
    assert flujo[0] not in ent.historia("adm_q", Q).text


def test_detalle_recortado_no_se_inventa(ent):
    """La auditoria nombra hasta 4 evidencias y 4 pares de huellas: el resto se cuenta, no se adivina."""
    ent.evento(P, "adm", "evidence_replace",
               "Reemplazó 6 evidencia(s): t2_evidence_a, t2_evidence_b, t2_evidence_c, t2_evidence_d y 2 más (prueba t2) "
               "(huella aaaaaaaaaaaa -> bbbbbbbbbbbb; cccccccccccc -> dddddddddddd; eeeeeeeeeeee -> ffffffffffff; "
               "111111111111 -> 222222222222; ...)", time.time() + 10)
    e = [x for x in ent.historia("adm").json()["eventos"] if x["accion"] == "evidence_replace" and x["n"] == 6][0]
    assert len(e["items"]) == 4 and e["sin_detalle"] == 2
    assert e["items"][0]["huella_anterior"] == "aaaaaaaaaaaa" and e["items"][3]["huella_nueva"] == "222222222222"
    assert e["items"][1]["id"] == P + "_t2_evidence_b"


def test_detalle_con_otra_forma_no_rompe(ent):
    ent.evento(P, "adm", "evidence_replace", "algo que no tiene la forma esperada", time.time() + 11)
    r = ent.historia("adm")
    assert r.status_code == 200
    raro = [x for x in r.json()["eventos"] if x["accion"] == "evidence_replace" and x["n"] == 0][0]
    assert raro["items"] == [] and raro["sin_detalle"] == 0


@pytest.mark.parametrize("usuario,esperado", [
    ("adm", 200), ("ana", 200), ("aud", 200),         # lectura de trabajo del proyecto
    (None, 401),                                       # anonimo
    ("adm_q", 404),                                    # otro proyecto: indistinguible de que no exista
    ("cli", 401),                                      # sesion de cliente (preexistente): invalida
])
def test_permisos(ent, flujo, usuario, esperado):
    r = ent.historia(usuario)
    assert r.status_code == esperado, r.text
    if esperado != 200:
        assert "eventos" not in r.json() and "evidencias" not in r.json()


def test_el_superadmin_no_trabaja_en_el_proyecto(ent, flujo):
    assert ent.historia("sa_u").status_code in (403, 404)


def test_proyecto_inexistente_y_metodos_de_escritura(ent, flujo):
    assert ent.historia("adm", "proj_1900000399_zzzzzz").status_code == 404
    for metodo in ("POST", "PUT", "DELETE"):
        r = ent.llamar("adm", metodo, f"/api/projects/{P}/evidence-historia", {})
        assert r.status_code in (404, 405), (metodo, r.status_code)
    # la lectura no cambia nada: la cantidad de eventos de auditoria es la misma antes y despues
    c = ent.con()
    antes = c.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0]
    ent.historia("adm")
    assert c.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == antes
    c.close()


def test_sin_inyeccion_por_el_id_del_proyecto(ent, flujo):
    r = ent.llamar("adm", "GET", "/api/projects/x'%20OR%20'1'='1/evidence-historia")
    assert r.status_code in (400, 404) and "eventos" not in r.text
