"""
Rutas del lector de manuales: GET/POST /api/projects/{id}/lector/documentos y POST .../{doc}/reducir.
server.py real en procesos aparte con base descartable, agentes apagados y sin clave de IA (el lector no los necesita).
Datos sinteticos. Cada prueba arma sus propios proyectos y usa codigos unicos: ninguna depende del orden.

El limite global del servidor es de 200 pedidos por minuto y por IP: las pruebas se reparten en varios servidores.
Los servidores de reduccion se arrancan con LECTOR_REDUCIR_POR_MIN alto; solo `srv_limite` usa el valor por defecto (6).
"""
import gzip
import itertools
import json
import random
import socket
import time
import shutil
import sqlite3
import string
import sys
import tempfile
import threading
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _lector_ayudas import doc as _doc, marcador, pag, relleno
from _permisos_helper import _con, cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario
from agentes import lector_documentos as LD
from test_hallazgos_servidor import Srv

SECRET = "l" * 40
CANARIO = "CANARIO-LECTOR-9921"
NO_ENCONTRADA = {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"}
NO_DOC = {"ok": False, "reason": "documento_no_encontrado", "error": "Documento no encontrado"}
ROTULO = "texto recibido del navegador"
_CONTADOR = itertools.count(1)


# ------------------------------------------------------------------ servidores y datos
def _servidor(**env):
    d = tempfile.mkdtemp(prefix="sv_lector_rutas_")
    s = Srv(d, AUTH_SECRET_KEY=SECRET, AGENTES_HABILITADOS="0", ANTHROPIC_API_KEY="", **env)
    for u, rol in (("adm_a", "admin"), ("adm_b", "admin"), ("ana_a", "analyst"), ("aud_a", "auditor")):
        sembrar_usuario(s.db_path, u, rol)
    sembrar_usuario(s.db_path, "sa", "admin", superadmin=True)
    return s, d


def _fixture(**env):
    s, d = _servidor(**env)
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def srv():
    yield from _fixture(LECTOR_REDUCIR_POR_MIN="1000")


@pytest.fixture(scope="module")
def srv_red():
    yield from _fixture(LECTOR_REDUCIR_POR_MIN="1000")


@pytest.fixture(scope="module")
def srv_limite():
    yield from _fixture()


@pytest.fixture(scope="module")
def srv_canario():
    yield from _fixture(LECTOR_REDUCIR_POR_MIN="1000")


@pytest.fixture(scope="module")
def srv_borrado():
    yield from _fixture(LECTOR_REDUCIR_POR_MIN="1000")


def nuevo(s, miembros=("adm_a", "ana_a", "aud_a")):
    pid = "proj_19%08d_%s" % (random.randint(0, 99999999), "".join(random.choices(string.ascii_lowercase, k=6)))
    sembrar_proyecto(s.db_path, pid, "Proyecto " + pid[-6:], creado_por="adm_a")
    for u in miembros:
        dar_acceso(s.db_path, u, pid)
    return pid


def ses(s, usuario=None):
    se = requests.Session()
    if usuario:
        se.cookies.update(cookie_para(s.db_path, SECRET, usuario))
    return se


def _ok_no_429(r):
    assert r.status_code != 429 or r.json().get("reason") == "limite", "el limite global por IP corto la prueba"
    return r


def pedir(s, usuario, metodo, ruta, **kw):
    return _ok_no_429(ses(s, usuario).request(metodo, s.base + ruta, timeout=60, **kw))


def codigo_nuevo():
    return "MAN-%04d" % next(_CONTADOR)


def cuerpo_alta(**cambios):
    c = {"codigo": codigo_nuevo(), "titulo": "Manual de prueba", "version": "4.2", "nombre_archivo": "manual.pdf",
         "paginas": 12, "tamano_bytes": 34567, "huella_archivo": "a" * 64, "autorizo": True}
    c.update(cambios)
    return c


def alta(s, pid, usuario="adm_a", **cambios):
    return pedir(s, usuario, "POST", f"/api/projects/{pid}/lector/documentos", json=cuerpo_alta(**cambios))


def listar(s, pid, usuario="adm_a"):
    return pedir(s, usuario, "GET", f"/api/projects/{pid}/lector/documentos", )


def alta_en_ficha(s, pid, codigo):
    """GET /ficha y POST /ficha con la fila nueva en «Documentos del cliente», como lo hara el navegador."""
    g = pedir(s, "adm_a", "GET", f"/api/projects/{pid}/ficha").json()
    filas = [{"id": f["id"], "datos": f["datos"]} for f in g["ficha"]["listas"]["documentos_cliente"]]
    filas.append({"id": None, "datos": {"codigo": codigo, "titulo": "Manual de prueba"},
                  "fuente": {"tipo": "declarado", "ref": "Cliente"}})
    cuerpo = {"base_rev": g["rev"], "cambios": {"listas": {"documentos_cliente": filas}}}
    if g["rev"] > 0:
        cuerpo["motivo"] = "Documento del cliente agregado."
    r = pedir(s, "adm_a", "POST", f"/api/projects/{pid}/ficha", json=cuerpo)
    assert r.status_code == 200, r.text


def dar_consentimiento(s, pid, version=None):
    """Deja el consentimiento de IA del proyecto vigente (o de la `version` dada; None la retira)."""
    from agentes import proyecto
    con = sqlite3.connect(s.db_path, timeout=10)
    try:
        v = proyecto.CONSENTIMIENTO_VERSION if version is True else version
        con.execute("UPDATE projects SET ia_consent_usuario = 'adm_a', ia_consent_en = '2026-01-01T00:00:00+00:00', "
                    "ia_consent_version = ? WHERE id = ?", (v, pid))
        con.commit()
    finally:
        con.close()


def documento_listo(s, pid, paginas=12, consentimiento=True):
    """Consentimiento vigente + alta + alta en la ficha. Devuelve el id del documento."""
    if consentimiento:
        dar_consentimiento(s, pid, True)
    r = alta(s, pid, paginas=paginas)
    assert r.status_code == 200, r.text
    d = r.json()["documento"]
    alta_en_ficha(s, pid, d["codigo"])
    return d["id"]


def cuerpo_reduccion(n_paginas, canario=None):
    paginas = []
    for n in range(1, n_paginas + 1):
        lineas = [("%d. Descripcion general del sistema" % n, 14)] + relleno(5)
        if canario and n == 2:
            lineas.append((canario, 10))
        paginas.append(pag(n, *lineas))
    marcadores = [marcador("Descripcion general", 1)]
    return _doc(*paginas, marcadores=marcadores)


def reducir(s, pid, doc_id, cuerpo, usuario="adm_a", **kw):
    return pedir(s, usuario, "POST", f"/api/projects/{pid}/lector/documentos/{doc_id}/reducir", json=cuerpo, **kw)


def sql(s, consulta, params=()):
    con = _con(s.db_path)
    try:
        return [dict(r) for r in con.execute(consulta, params).fetchall()]
    finally:
        con.close()


def auditoria(s, pid):
    return sql(s, "SELECT action, detail, username FROM audit_events WHERE project_id = ? ORDER BY id", (pid,))


def volcado_de_todas_las_tablas(db_path):
    con = sqlite3.connect(db_path, timeout=10)
    try:
        partes = []
        for (nombre,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            for fila in con.execute('SELECT * FROM "%s"' % nombre.replace('"', '""')).fetchall():
                partes.append(" ".join(str(v) for v in fila))
        return "\n".join(partes)
    finally:
        con.close()


# ------------------------------------------------------------------ alta
def test_alta_feliz_registra_y_audita_sin_texto_libre(srv):
    pid = nuevo(srv)
    r = alta(srv, pid, codigo="MAN-LIMS", titulo=f"Manual {CANARIO}", version=f"v {CANARIO}",
             nombre_archivo=f"{CANARIO}.pdf")
    assert r.status_code == 200 and r.json()["documento"]["en_ficha"] is False, r.text
    d = r.json()["documento"]
    assert len(d["id"]) == 32 and d["codigo"] == "MAN-LIMS" and d["autorizado_por"] == "adm_a" and d["retirado"] is False
    ev = auditoria(srv, pid)
    assert [e["action"] for e in ev][-2:] == ["lector_autorizacion", "lector_documento_alta"]
    assert CANARIO not in json.dumps(ev) and "MAN-LIMS" in ev[-1]["detail"] and "recibida del navegador" in ev[-1]["detail"]
    assert d["id"] in ev[-2]["detail"] and LD.AUTORIZACION_VERSION in ev[-2]["detail"]
    assert "a" * 12 in ev[-1]["detail"] and "a" * 13 not in ev[-1]["detail"]


def test_listado_con_en_ficha_y_autorizacion(srv):
    pid = nuevo(srv)
    r0 = listar(srv, pid)
    assert r0.status_code == 200 and r0.json()["documentos"] == []        # proyecto sin ficha guardada: no es un 500
    c = codigo_nuevo()
    assert alta(srv, pid, codigo=c).status_code == 200
    j = listar(srv, pid).json()
    assert [d["en_ficha"] for d in j["documentos"]] == [False]
    alta_en_ficha(srv, pid, c.lower())            # la clave del codigo ignora mayusculas
    j = listar(srv, pid).json()
    assert [d["en_ficha"] for d in j["documentos"]] == [True]
    assert j["autores"] == {"adm_a": "Nombre adm_a"} and j["rotulo"] == ROTULO
    assert j["autorizacion"] == {"texto": LD.AUTORIZACION_TEXTO, "version": "L-AUT-1"}
    assert j["limites"] == {"pdf_max_bytes": 50 * 1024 * 1024, "max_paginas": 2000, "tope_caracteres": 60000,
                            "max_car_pagina": 20000, "max_car_total": 2_000_000, "motivo_min": 10, "motivo_max": 500,
                            "max_documentos": 60, "codigo": "^[A-Za-z0-9][A-Za-z0-9._-]{2,39}$"}
    assert set(j["documentos"][0]) == {"id", "codigo", "titulo", "version", "nombre_archivo", "paginas", "tamano_bytes",
                                       "huella_archivo", "autorizado_por", "autorizado_en", "autorizacion_version",
                                       "retirado", "creado_en", "en_ficha", "ultima_propuesta", "ultima_lista",
                                       "estimado_usd", "techo_usd"}


@pytest.mark.parametrize("cambio,campo", [({"autorizo": False}, "autorizo"), ({"codigo": "AB"}, "codigo"),
                                           ({"tamano_bytes": 50 * 1024 * 1024 + 1}, "tamano_bytes"),
                                           ({"huella_archivo": "x"}, "huella_archivo"), ({"extra": 1}, "cuerpo")])
def test_altas_invalidas_400_y_no_escriben(srv, cambio, campo):
    pid = nuevo(srv)
    r = alta(srv, pid, **cambio)
    assert r.status_code == 400 and r.json()["campo"] == campo and r.json()["ok"] is False, r.text
    assert sql(srv, "SELECT COUNT(*) AS n FROM lector_documentos WHERE project_id = ?", (pid,))[0]["n"] == 0
    assert [e["action"] for e in auditoria(srv, pid) if e["action"].startswith("lector_")] == []


def test_cuerpo_que_no_es_objeto_es_400(srv):
    pid = nuevo(srv)
    for crudo in ("null", "[]", "[1]", "texto"):
        r = pedir(srv, "adm_a", "POST", f"/api/projects/{pid}/lector/documentos", data=crudo,
                  headers={"Content-Type": "application/json"})
        assert r.status_code == 400 and r.json()["ok"] is False, (crudo, r.text)


def test_claves_repetidas_400(srv):
    pid = nuevo(srv)
    crudo = ('{"codigo": "MAN-A1X", "codigo": "MAN-B2X", "titulo": "t", "version": "1", "nombre_archivo": "m.pdf", '
             '"paginas": 3, "tamano_bytes": 10, "huella_archivo": "%s", "autorizo": true}' % ("a" * 64))
    r = pedir(srv, "adm_a", "POST", f"/api/projects/{pid}/lector/documentos", data=crudo,
              headers={"Content-Type": "application/json"})
    assert r.status_code == 400 and r.json()["ok"] is False
    assert sql(srv, "SELECT COUNT(*) AS n FROM lector_documentos WHERE project_id = ?", (pid,))[0]["n"] == 0


def test_cuerpo_de_alta_mayor_a_64kb_413(srv):
    pid = nuevo(srv)
    r = pedir(srv, "adm_a", "POST", f"/api/projects/{pid}/lector/documentos", json=cuerpo_alta(titulo="t" * (70 * 1024)))
    assert r.status_code == 413 and r.json()["reason"] == "too_large" and "64 KB" in r.json()["error"], r.text
    assert sql(srv, "SELECT COUNT(*) AS n FROM lector_documentos WHERE project_id = ?", (pid,))[0]["n"] == 0


def test_codigo_repetido_en_ficha_o_de_documento_409(srv):
    pid = nuevo(srv)
    c = codigo_nuevo()
    assert alta(srv, pid, codigo=c).status_code == 200
    r = alta(srv, pid, codigo=c.lower())              # mayusculas distintas: misma clave
    assert r.status_code == 409 and r.json() == {
        "ok": False, "reason": "codigo_repetido", "campo": "codigo",
        "error": "Ya hay un documento con ese código en este proyecto."}, r.text
    c2 = codigo_nuevo()
    alta_en_ficha(srv, pid, c2)
    r = alta(srv, pid, codigo=c2)
    assert r.status_code == 409 and r.json()["reason"] == "codigo_en_ficha" and r.json()["error"] == (
        "Ese código ya figura en «Documentos del cliente» de la ficha. Usá otro código para esta carga (por ejemplo, con la versión)."), r.text
    r = alta(srv, pid, codigo="urs-001")               # code de un documento sembrado
    assert r.status_code == 409 and r.json()["reason"] == "codigo_de_documento" and r.json()["error"] == (
        "Ese código es el de un documento del proyecto. Usá otro."), r.text
    assert sql(srv, "SELECT COUNT(*) AS n FROM lector_documentos WHERE project_id = ?", (pid,))[0]["n"] == 1


def test_tope_de_documentos_409(srv):
    pid = nuevo(srv)
    for i in range(LD.MAX_DOCUMENTOS):
        assert alta(srv, pid, codigo="TOPE-%03d" % i).status_code == 200
    r = alta(srv, pid)
    assert r.status_code == 409 and r.json()["reason"] == "tope_documentos" and r.json()["campo"] == "codigo"
    assert r.json()["error"] == "El proyecto ya tiene 60 manuales cargados."
    assert sql(srv, "SELECT COUNT(*) AS n FROM lector_documentos WHERE project_id = ?", (pid,))[0]["n"] == 60


def test_ocho_altas_simultaneas_dejan_una(srv):
    pid = nuevo(srv)
    c = codigo_nuevo()
    res = []

    def una():
        res.append(alta(srv, pid, codigo=c))

    hilos = [threading.Thread(target=una) for _ in range(8)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    estados = sorted(r.status_code for r in res)
    assert estados == [200] + [409] * 7, estados
    assert {r.json()["reason"] for r in res if r.status_code == 409} == {"codigo_repetido"}
    assert sql(srv, "SELECT COUNT(*) AS n FROM lector_documentos WHERE project_id = ?", (pid,))[0]["n"] == 1


# ------------------------------------------------------------------ permisos
def test_permisos(srv):
    pid = nuevo(srv)
    docid = documento_listo(srv, pid)
    rutas = [("GET", f"/api/projects/{pid}/lector/documentos"), ("POST", f"/api/projects/{pid}/lector/documentos"),
             ("POST", f"/api/projects/{pid}/lector/documentos/{docid}/reducir")]
    for metodo, ruta in rutas:
        kw = {"json": {}} if metodo == "POST" else {}
        assert pedir(srv, "ana_a", metodo, ruta, **kw).status_code == 403
        assert pedir(srv, "aud_a", metodo, ruta, **kw).status_code == 403
        r = pedir(srv, "sa", metodo, ruta, **kw)
        assert r.status_code == 403 and r.json()["reason"] == "superadmin_sin_tareas"
        assert pedir(srv, None, metodo, ruta, **kw).status_code == 401
    assert sql(srv, "SELECT COUNT(*) AS n FROM lector_documentos WHERE project_id = ?", (pid,))[0]["n"] == 1


def test_proyecto_ajeno_igual_que_inexistente(srv):
    pid = nuevo(srv, miembros=("adm_a",))
    docid = documento_listo(srv, pid)
    for metodo, sufijo in (("GET", "/lector/documentos"), ("POST", "/lector/documentos"),
                           ("POST", f"/lector/documentos/{docid}/reducir")):
        kw = {"json": {}} if metodo == "POST" else {}
        a = pedir(srv, "adm_b", metodo, f"/api/projects/{pid}{sufijo}", **kw)
        b = pedir(srv, "adm_a", metodo, f"/api/projects/proj_no_existe_zz{sufijo}", **kw)
        assert a.status_code == b.status_code == 404, (sufijo, a.text, b.text)
        assert a.json() == b.json() == NO_ENCONTRADA


def test_documento_de_otro_proyecto_igual_que_inexistente(srv_red):
    s = srv_red
    p1, p2 = nuevo(s, miembros=("adm_a",)), nuevo(s, miembros=("adm_a",))
    d1 = documento_listo(s, p1)
    d2 = documento_listo(s, p2)
    cuerpo = cuerpo_reduccion(12)
    assert reducir(s, p2, d2, cuerpo).status_code == 200
    ajeno = reducir(s, p2, d1, cuerpo)
    inexistente = reducir(s, p2, "f" * 32, cuerpo)
    assert ajeno.status_code == inexistente.status_code == 404
    assert ajeno.json() == inexistente.json() == NO_DOC
    for malo in ("..%2F..%2Fx", "ABC", "A" * 32):
        r = reducir(s, p2, malo, cuerpo)
        assert r.status_code == 404 and r.json() == NO_DOC, (malo, r.text)


# ------------------------------------------------------------------ reduccion
def test_reducir_sin_alta_en_la_ficha_409(srv_red):
    s = srv_red
    pid = nuevo(s)
    d = alta(s, pid).json()["documento"]          # proyecto sin ficha guardada (rev 0): no es un 500
    r = reducir(s, pid, d["id"], cuerpo_reduccion(12))
    assert r.status_code == 409 and r.json() == {
        "ok": False, "reason": "sin_alta_en_ficha",
        "error": "Primero hay que dar de alta el documento en «Documentos del cliente» de la ficha."}, r.text
    alta_en_ficha(s, pid, d["codigo"])
    assert reducir(s, pid, d["id"], cuerpo_reduccion(12)).status_code == 200


def test_reducir_documento_retirado_409(srv_red):
    s = srv_red
    pid = nuevo(s)
    docid = documento_listo(s, pid)
    con = _con(s.db_path)
    try:
        con.execute("UPDATE lector_documentos SET retirado_en = 1.0, retirado_por = 'x' WHERE id = ?", (docid,))
        con.commit()
    finally:
        con.close()
    r = reducir(s, pid, docid, cuerpo_reduccion(12))
    assert r.status_code == 409 and r.json() == {"ok": False, "reason": "retirado", "error": "El documento fue retirado."}


def test_reducir_feliz_con_agentes_apagados(srv_red):
    s = srv_red
    pid = nuevo(s)
    docid = documento_listo(s, pid)
    r = reducir(s, pid, docid, cuerpo_reduccion(12))
    j = r.json()
    assert r.status_code == 200 and j["ok"] is True and j["documento_id"] == docid and j["rotulo"] == ROTULO, r.text
    assert j["version_reduccion"]["legible"] == "L-RED-0.1" and j["tope_caracteres"] == 60000 and j["secciones"]
    # deja un solo evento de auditoria (sin texto libre) y nada en la bitacora de agentes
    ev = [e for e in auditoria(s, pid) if e["action"] == "lector_reduccion"]
    assert len(ev) == 1 and ev[0]["username"] == "adm_a"
    det = ev[0]["detail"]
    assert docid in det and "12 páginas" in det and f"{len(j['secciones'])} secciones" in det
    assert f"{j['resumen']['caracteres_elegidos']} caracteres" in det and j["version_reduccion"]["legible"] in det
    assert "Descripcion general" not in det
    assert sql(s, "SELECT COUNT(*) AS n FROM agent_runs WHERE project_id = ?", (pid,))[0]["n"] == 0


def test_reducir_fallida_no_deja_evento(srv_red):
    s = srv_red
    pid = nuevo(s)
    docid = documento_listo(s, pid)
    r = reducir(s, pid, docid, cuerpo_reduccion(5))      # paginas distintas de las del alta
    assert r.status_code == 400, r.text
    assert [e for e in auditoria(s, pid) if e["action"] == "lector_reduccion"] == []


def test_reducir_con_auditoria_caida_igual_responde_200_y_avisa(monkeypatch):
    server, h = _manejador(monkeypatch)
    intentos = []
    monkeypatch.setattr(server, "_auditar", lambda *a, **k: intentos.append(a[2]) or False)
    h._api_lector_reducir("p", "a" * 32, {"u": "adm_a"})
    estado, cuerpo = h.respuestas[0]
    assert estado == 200 and cuerpo["ok"] is True and cuerpo.get("auditoria_pendiente") is True
    assert intentos == ["lector_reduccion", "lector_reduccion"]       # dos intentos, igual que el alta


def test_reducir_acepta_gzip_y_topa_descomprimido(srv_red):
    s = srv_red
    pid = nuevo(s)
    docid = documento_listo(s, pid)
    ruta = f"/api/projects/{pid}/lector/documentos/{docid}/reducir"
    cabeceras = {"Content-Type": "application/json", "Content-Encoding": "gzip"}
    ok = pedir(s, "adm_a", "POST", ruta, data=gzip.compress(json.dumps(cuerpo_reduccion(12)).encode()), headers=cabeceras)
    assert ok.status_code == 200 and ok.json()["secciones"], ok.text
    bomba = gzip.compress(b'{"paginas": "' + b"a" * (5 * 1024 * 1024) + b'"}')      # chico comprimido, > 4 MB descomprimido
    assert len(bomba) < 100 * 1024
    r = pedir(s, "adm_a", "POST", ruta, data=bomba, headers=cabeceras)
    assert r.status_code == 413 and r.json()["error"] == "El texto del manual supera los 4 MB que se pueden procesar.", r.text
    grande = pedir(s, "adm_a", "POST", ruta, data=b" " * (4 * 1024 * 1024 + 10), headers={"Content-Type": "application/json"})
    assert grande.status_code == 413 and "4 MB" in grande.json()["error"] and "5 MB" not in grande.json()["error"]


def test_reducir_paginas_distintas_400_y_escaneado_422(srv_red):
    s = srv_red
    pid = nuevo(s)
    docid = documento_listo(s, pid)
    r = reducir(s, pid, docid, cuerpo_reduccion(11))
    assert r.status_code == 400 and r.json()["ok"] is False and r.json()["campo"] == "paginas", r.text
    r = reducir(s, pid, docid, {"paginas": "x"})
    assert r.status_code == 400 and r.json()["campo"] == "cuerpo"
    vacias = _doc(*[pag(n, ("x", 10)) for n in range(1, 13)])
    r = reducir(s, pid, docid, vacias)
    assert r.status_code == 422 and r.json()["reason"] == "escaneado" and r.json()["ok"] is False, r.text
    r = pedir(s, "adm_a", "POST", f"/api/projects/{pid}/lector/documentos/{docid}/reducir", data="null",
              headers={"Content-Type": "application/json"})
    assert r.status_code == 400


def test_reducir_limite_por_usuario(srv_limite):
    s = srv_limite
    pid = nuevo(s, miembros=("adm_a", "adm_b"))
    docid = documento_listo(s, pid)
    cuerpo = cuerpo_reduccion(12)
    assert [reducir(s, pid, docid, cuerpo).status_code for _ in range(6)] == [200] * 6
    r = reducir(s, pid, docid, cuerpo)
    assert r.status_code == 429 and r.json() == {
        "ok": False, "reason": "limite", "error": "Hiciste muchas reducciones seguidas. Esperá un minuto."}
    assert reducir(s, pid, docid, cuerpo, usuario="adm_b").status_code == 200       # otro usuario sigue


def test_el_limite_por_minuto_viene_del_entorno_y_cae_a_6():
    import server
    assert server._lector_reducir_por_min("25") == 25
    for malo in ("", "0", "-3", "abc", "1e9", "100001", " "):
        assert server._lector_reducir_por_min(malo) == 6, malo


def test_el_texto_del_manual_no_queda_en_ningun_lado(srv_canario):
    s = srv_canario
    pid = nuevo(s)
    docid = documento_listo(s, pid)
    assert reducir(s, pid, docid, cuerpo_reduccion(12, canario=CANARIO)).status_code == 200
    mala = {"paginas": [{"n": 1, "lineas": [{"t": CANARIO * 200, "h": 10}]}], "marcadores": []}
    assert reducir(s, pid, docid, mala).status_code == 400
    otra = cuerpo_reduccion(12, canario=CANARIO)
    otra["paginas"][0]["extra"] = CANARIO
    assert reducir(s, pid, docid, otra).status_code == 400
    assert CANARIO not in s.output()
    assert CANARIO not in volcado_de_todas_las_tablas(s.db_path)


def test_el_estado_del_panel_informa_el_lector(srv):
    pid = nuevo(srv)
    e = pedir(srv, "adm_a", "GET", f"/api/projects/{pid}/agentes/estado").json()
    assert e["lector"] == {"permitido": True, "lectura_habilitada": True, "levantar_habilitado": True}
    e = pedir(srv, "ana_a", "GET", f"/api/projects/{pid}/agentes/estado").json()
    assert "lector" not in e and e["permitido"] is False


def test_borrar_el_proyecto_borra_sus_manuales(srv_borrado):
    s = srv_borrado
    p1, p2 = nuevo(s), nuevo(s)
    assert alta(s, p1).status_code == 200 and alta(s, p2).status_code == 200
    r = pedir(s, "sa", "DELETE", f"/api/projects/{p1}")
    assert r.status_code == 200, r.text
    assert sql(s, "SELECT COUNT(*) AS n FROM lector_documentos WHERE project_id = ?", (p1,))[0]["n"] == 0
    assert sql(s, "SELECT COUNT(*) AS n FROM lector_documentos WHERE project_id = ?", (p2,))[0]["n"] == 1
    det = sql(s, "SELECT detail FROM audit_events WHERE action = 'project_delete' ORDER BY id DESC LIMIT 1")[0]["detail"]
    assert "1 manuales del lector" in det



def test_borrado_previo_cuenta_los_manuales_solo_para_quien_puede_borrar(srv_borrado):
    s = srv_borrado
    p1, p2 = nuevo(s), nuevo(s)
    ruta = lambda p: f"/api/projects/{p}/borrado-previo"
    r = pedir(s, "sa", "GET", ruta(p1))
    assert r.status_code == 200 and r.json() == {"ok": True, "manuales_lector": 0}, r.text
    for _ in range(3):
        assert alta(s, p1).status_code == 200
    assert alta(s, p2).status_code == 200
    assert pedir(s, "sa", "GET", ruta(p1)).json() == {"ok": True, "manuales_lector": 3}
    assert pedir(s, "sa", "GET", ruta(p2)).json() == {"ok": True, "manuales_lector": 1}
    # no lo ven los que no pueden borrar (aunque vean el proyecto), ni sin sesion
    for u in ("adm_a", "ana_a", "aud_a", "adm_b"):
        r = pedir(s, u, "GET", ruta(p1))
        assert r.status_code in (403, 404) and "manuales_lector" not in r.text, (u, r.status_code)
    assert requests.get(s.base + ruta(p1), timeout=30).status_code == 401
    # proyecto inexistente: el superadministrador recibe 404, no un 0
    assert pedir(s, "sa", "GET", ruta("proj_inexistente_000")).status_code in (400, 404)
    # lo que dice coincide con lo que borra el servidor
    assert pedir(s, "sa", "DELETE", f"/api/projects/{p1}").status_code == 200
    det = sql(s, "SELECT detail FROM audit_events WHERE action = 'project_delete' ORDER BY id DESC LIMIT 1")[0]["detail"]
    assert "3 manuales del lector" in det

# ------------------------------------------------------------------ ronda 1: concurrencia, entorno en produccion, deshacer

def _manejador(monkeypatch, reducir_fn=None):
    import server
    h = object.__new__(server.SyncHandler)
    h.respuestas = []
    h._send_json = lambda estado, cuerpo, comprimir=True: h.respuestas.append((estado, cuerpo)) or setattr(h, "_respondido", True)
    h._exigir_lector = lambda db, user, proj: True
    h.leidas = []
    h.descartes = []
    h._read_json_body = lambda **kw: h.leidas.append(kw) or {"paginas": [], "marcadores": []}
    h._descartar_cuerpo = lambda *a, **kw: h.descartes.append(1)
    h._lector_codigos_en_ficha = lambda db, proj: {"man-0001"}
    doc = {"id": "a" * 32, "codigo": "MAN-0001", "paginas": 1, "retirado": False}
    monkeypatch.setattr(server, "_get_db", lambda: object())
    monkeypatch.setattr(server._ag_proyecto, "estado_consentimiento", lambda db, p: {"vigente": True})   # la base es falsa
    monkeypatch.setattr(server._ag_lector_docs, "obtener", lambda db, p, d: doc)
    monkeypatch.setattr(server._ag_lector_entrada, "validar", lambda cuerpo, n: {"paginas": [], "marcadores": []})
    monkeypatch.setattr(server._ag_lector_red, "reducir", reducir_fn or (lambda entrada: {"secciones": [], "version_reduccion": {"legible": "L-RED-0.1"},
                                                                                   "resumen": {"caracteres_elegidos": 0}}))
    monkeypatch.setattr(server._ag_lector_sel, "tabla_disponible", lambda: False)   # la base es falsa: sin selecciones
    monkeypatch.setattr(server, "_LECTOR_ATTEMPTS", {})
    monkeypatch.setattr(server, "_LECTOR_REDUCIR_POR_MIN", 100)
    monkeypatch.setattr(server, "_auditar", lambda *a, **k: True)          # la base es falsa: la auditoria se prueba aparte
    h._get_client_ip = lambda: "127.0.0.1"
    return server, h


def test_con_el_semaforo_tomado_la_reduccion_da_429_ocupado_y_no_gasta_cupo(monkeypatch):
    server, h = _manejador(monkeypatch)
    usuario = {"u": "adm_a"}
    tomados = [server._LECTOR_SEMAFORO.acquire(blocking=False) for _ in range(server._LECTOR_REDUCIR_SIMULTANEAS)]
    try:
        assert all(tomados)
        h._api_lector_reducir("p", "a" * 32, usuario)
        assert h.respuestas == [(429, {"ok": False, "reason": "ocupado",
                                       "error": "Hay otras reducciones en curso. Probá en unos segundos."})]
        assert server._LECTOR_ATTEMPTS == {}          # el rechazo por ocupado no consume cupo por minuto
    finally:
        for _ in tomados:
            server._LECTOR_SEMAFORO.release()
    h.respuestas.clear()
    h._api_lector_reducir("p", "a" * 32, usuario)
    assert h.respuestas[0][0] == 200 and h.respuestas[0][1]["ok"] is True


def test_el_semaforo_se_libera_tras_una_excepcion_en_la_reduccion(monkeypatch):
    def rota(entrada):
        raise RuntimeError("falla simulada")
    server, h = _manejador(monkeypatch, rota)
    for _ in range(server._LECTOR_REDUCIR_SIMULTANEAS + 2):
        h._api_lector_reducir("p", "a" * 32, {"u": "adm_a"})
    assert [e for e, _ in h.respuestas] == [500] * (server._LECTOR_REDUCIR_SIMULTANEAS + 2)
    tomados = [server._LECTOR_SEMAFORO.acquire(blocking=False) for _ in range(server._LECTOR_REDUCIR_SIMULTANEAS)]
    try:
        assert all(tomados)                           # estaban todos libres
    finally:
        for _ in tomados:
            server._LECTOR_SEMAFORO.release()


def test_el_limite_por_minuto_no_se_afloja_en_produccion():
    import server
    assert server._lector_reducir_por_min("25", en_produccion=True) == 6
    assert server._lector_reducir_por_min("25", en_produccion=False) == 25


def test_el_alta_deshace_ante_una_excepcion_y_la_siguiente_funciona(monkeypatch):
    # en proceso: base propia de SQLite con el esquema real del lector
    import server
    d = tempfile.mkdtemp(prefix="sv_lector_undo_")
    con = sqlite3.connect(str(Path(d) / "x.db"), isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, updated_at REAL)")
        con.execute("INSERT INTO projects VALUES ('p1', 1.0)")
        LD.crear_tabla(con)
        h = object.__new__(server.SyncHandler)
        datos = {"codigo": "MAN-0001", "titulo": "T", "version": None, "nombre_archivo": "m.pdf", "paginas": 3,
                 "tamano_bytes": 10, "huella_archivo": "a" * 64}
        original = LD.registrar

        def rota(db, pid, datos, *, usuario):
            original(db, pid, datos, usuario=usuario)      # escribe y luego falla
            raise RuntimeError("falla despues de escribir")
        monkeypatch.setattr(LD, "registrar", rota)
        with pytest.raises(RuntimeError):
            h._lector_registrar(con, "p1", datos, "adm_a")
        assert con.execute("SELECT COUNT(*) FROM lector_documentos").fetchone()[0] == 0     # se deshizo
        assert con.in_transaction is False
        monkeypatch.setattr(LD, "registrar", original)
        doc = h._lector_registrar(con, "p1", datos, "adm_a")
        assert doc["codigo"] == "MAN-0001" and con.in_transaction is False
        assert con.execute("SELECT COUNT(*) FROM lector_documentos").fetchone()[0] == 1
    finally:
        con.close()
        shutil.rmtree(d, ignore_errors=True)


# ------------------------------------------------------------------ tanda final: A1 (descartar el cuerpo), A2 (plazo total)

def _colgar_reduccion(s, pid, doc_id, usuario="adm_a"):
    """Abre un socket real que pide una reduccion y manda solo parte del cuerpo: el servidor toma el semaforo y queda leyendo."""
    cookie = cookie_para(s.db_path, SECRET, usuario)["smart_token"]
    sock = socket.create_connection(("127.0.0.1", s.port), timeout=10)
    cab = (f"POST /api/projects/{pid}/lector/documentos/{doc_id}/reducir HTTP/1.1\r\nHost: x\r\n"
           f"Cookie: smart_token={cookie}\r\nContent-Type: application/json\r\nContent-Length: 100000\r\n\r\n")
    sock.sendall(cab.encode() + b'{"paginas": [')
    return sock


def test_el_429_ocupado_llega_completo_aunque_el_cuerpo_sea_grande(srv_red):
    s = srv_red
    pid = nuevo(s)
    doc_id = documento_listo(s, pid)
    colgados = [_colgar_reduccion(s, pid, doc_id) for _ in range(2)]
    try:
        grande = b'{"paginas": [], "relleno": "' + b"x" * (3 * 1024 * 1024) + b'"}'
        r = None
        for _ in range(40):                       # hasta que el servidor tome los dos lugares
            r = ses(s, "adm_a").post(s.base + f"/api/projects/{pid}/lector/documentos/{doc_id}/reducir", data=grande,
                                     headers={"Content-Type": "application/json"}, timeout=30)
            if r.status_code == 429:
                break
            time.sleep(0.25)
        assert r.status_code == 429 and r.json()["reason"] == "ocupado", r.text
        assert r.json()["error"] == "Hay otras reducciones en curso. Probá en unos segundos."
    finally:
        for c in colgados:
            c.close()


def test_el_404_de_un_documento_inexistente_llega_completo_con_cuerpo_grande(srv_red):
    s = srv_red
    pid = nuevo(s)
    grande = b'{"paginas": [], "relleno": "' + b"x" * (1024 * 1024) + b'"}'
    r = ses(s, "adm_a").post(s.base + f"/api/projects/{pid}/lector/documentos/{'b' * 32}/reducir", data=grande,
                             headers={"Content-Type": "application/json"}, timeout=30)
    assert r.status_code == 404 and r.json() == NO_DOC


def test_las_respuestas_tempranas_descartan_el_cuerpo_y_el_camino_feliz_lo_lee(monkeypatch):
    server, h = _manejador(monkeypatch)
    # 404 de documento inexistente
    monkeypatch.setattr(server._ag_lector_docs, "obtener", lambda db, p, d: None)
    h._api_lector_reducir("p", "a" * 32, {"u": "adm_a"})
    assert h.respuestas[-1][0] == 404 and len(h.descartes) == 1 and h.leidas == []
    # id mal formado
    h._api_lector_reducir("p", "zz", {"u": "adm_a"})
    assert h.respuestas[-1][0] == 404 and len(h.descartes) == 2
    # retirado
    monkeypatch.setattr(server._ag_lector_docs, "obtener",
                        lambda db, p, d: {"id": "a" * 32, "codigo": "MAN-0001", "paginas": 1, "retirado": True})
    h._api_lector_reducir("p", "a" * 32, {"u": "adm_a"})
    assert h.respuestas[-1][1]["reason"] == "retirado" and len(h.descartes) == 3
    # sin alta en la ficha
    monkeypatch.setattr(server._ag_lector_docs, "obtener",
                        lambda db, p, d: {"id": "a" * 32, "codigo": "MAN-0001", "paginas": 1, "retirado": False})
    h._lector_codigos_en_ficha = lambda db, proj: set()
    h._api_lector_reducir("p", "a" * 32, {"u": "adm_a"})
    assert h.respuestas[-1][1]["reason"] == "sin_alta_en_ficha" and len(h.descartes) == 4
    # limite por minuto
    h._lector_codigos_en_ficha = lambda db, proj: {"man-0001"}
    monkeypatch.setattr(server, "_rate_limit", lambda *a, **k: False)
    h._api_lector_reducir("p", "a" * 32, {"u": "adm_a"})
    assert h.respuestas[-1][1]["reason"] == "limite" and len(h.descartes) == 5 and h.leidas == []
    # camino feliz: lee el cuerpo con el plazo total y no lo descarta
    monkeypatch.setattr(server, "_rate_limit", lambda *a, **k: True)
    h._api_lector_reducir("p", "a" * 32, {"u": "adm_a"})
    assert h.respuestas[-1][0] == 200 and len(h.descartes) == 5
    assert h.leidas[0]["plazo_total"] == server._LECTOR_LECTURA_MAX_S == 60
    assert h.leidas[0]["mensaje_lento"] == "La carga del texto tardó demasiado. Probá de nuevo."


class _Conexion:
    def settimeout(self, t):
        self.t = t


class _Rfile:
    """Entrega un byte cada `pausa` segundos: un cliente que gotea."""
    def __init__(self, pausa):
        self.pausa, self.leidos = pausa, 0

    def read1(self, n):
        time.sleep(self.pausa)
        self.leidos += 1
        return b"x"

    read = read1


def _handler_lento(pausa, largo=1000):
    import server
    h = object.__new__(server.SyncHandler)
    h.headers = {"Content-Length": str(largo)}
    h.connection, h.rfile, h.respuestas = _Conexion(), _Rfile(pausa), []
    h._send_json = lambda estado, cuerpo, comprimir=True: h.respuestas.append((estado, cuerpo))
    return h


def test_un_cliente_que_gotea_pasa_el_plazo_total_y_recibe_408_lento():
    h = _handler_lento(0.05)
    t0 = time.monotonic()
    r = h._read_json_body(max_bytes=4096, api_errors=True, plazo_total=0.3, mensaje_lento="La carga del texto tardó demasiado. Probá de nuevo.")
    assert r is None and time.monotonic() - t0 < 2
    assert h.respuestas == [(408, {"ok": False, "reason": "lento", "error": "La carga del texto tardó demasiado. Probá de nuevo."})]
    assert h.rfile.leidos < 20                      # no esperó a que llegaran los 1000 bytes


def test_la_ruta_libera_el_semaforo_si_la_lectura_vence(monkeypatch):
    server, h = _manejador(monkeypatch)
    h._read_json_body = lambda **kw: h._send_json(408, {"ok": False, "reason": "lento", "error": "x"}) and None
    for _ in range(server._LECTOR_REDUCIR_SIMULTANEAS + 2):
        h._api_lector_reducir("p", "a" * 32, {"u": "adm_a"})
    assert [e for e, _ in h.respuestas] == [408] * (server._LECTOR_REDUCIR_SIMULTANEAS + 2)
    tomados = [server._LECTOR_SEMAFORO.acquire(blocking=False) for _ in range(server._LECTOR_REDUCIR_SIMULTANEAS)]
    try:
        assert all(tomados)
    finally:
        for _ in tomados:
            server._LECTOR_SEMAFORO.release()


def test_descartar_cuerpo_nunca_lee_mas_que_el_tope_ni_sin_plazo():
    h = _handler_lento(0.0, largo=10 * 1024 * 1024)
    h.rfile = type("R", (), {"leido": 0, "read1": lambda self, n: setattr(self, "leido", self.leido + n) or b"x" * n})()
    h._descartar_cuerpo(max_bytes=1000)
    assert h.rfile.leido == 1000 and h.close_connection is True
    h2 = _handler_lento(0.05, largo=1000)
    t0 = time.monotonic()
    h2._descartar_cuerpo(max_bytes=1000, plazo=0.2)
    assert time.monotonic() - t0 < 2 and h2.rfile.leidos < 20 and h2.close_connection is True


# ------------------------------------------------------------------ arreglo final 2: R1 (read1 cuenta), R2 (descarte sin plaza), R3 (413 con plazo)

def test_r1_una_respuesta_422_con_cuerpo_leido_no_espera_el_descarte(srv_red):
    s = srv_red
    pid = nuevo(s)
    docid = documento_listo(s, pid)
    vacias = _doc(*[pag(n, ("x", 10), *[(" " * 1900, 10)] * 9) for n in range(1, 13)])
    cuerpo = json.dumps(vacias).encode()
    assert len(cuerpo) > 150 * 1024
    t0 = time.monotonic()
    r = ses(s, "adm_a").post(s.base + f"/api/projects/{pid}/lector/documentos/{docid}/reducir", data=cuerpo,
                             headers={"Content-Type": "application/json"}, timeout=30)
    dt = time.monotonic() - t0
    assert r.status_code == 422 and r.json()["reason"] == "escaneado", r.text
    assert dt < 1.0, dt


def test_r1_read1_cuenta_igual_que_read():
    import io
    import server
    c = server._LectorContado(io.BufferedReader(io.BytesIO(b"abcdefghij")))
    assert c.read1(4) == b"abcd" and c.n == 4
    assert c.read(3) == b"efg" and c.n == 7


@pytest.mark.parametrize("rama", ["limite", "404", "retirado", "sin_alta"])
def test_r2_el_cuerpo_se_descarta_con_la_plaza_ya_liberada(monkeypatch, rama):
    server, h = _manejador(monkeypatch)
    libres = []

    def descarte(*a, **kw):
        tomados = [server._LECTOR_SEMAFORO.acquire(blocking=False) for _ in range(server._LECTOR_REDUCIR_SIMULTANEAS)]
        for t in tomados:
            if t:
                server._LECTOR_SEMAFORO.release()
        libres.append(all(tomados))
        h.descartes.append(1)
    h._descartar_cuerpo = descarte
    doc = {"id": "a" * 32, "codigo": "MAN-0001", "paginas": 1, "retirado": False}
    esperado = {"limite": (429, "limite"), "404": (404, "documento_no_encontrado"), "retirado": (409, "retirado"),
                "sin_alta": (409, "sin_alta_en_ficha")}[rama]
    if rama == "limite":
        monkeypatch.setattr(server, "_rate_limit", lambda *a, **k: False)
    elif rama == "404":
        monkeypatch.setattr(server._ag_lector_docs, "obtener", lambda db, p, d: None)
    elif rama == "retirado":
        monkeypatch.setattr(server._ag_lector_docs, "obtener", lambda db, p, d: {**doc, "retirado": True})
    else:
        h._lector_codigos_en_ficha = lambda db, proj: set()
    h._api_lector_reducir("p", "a" * 32, {"u": "adm_a"})
    assert libres == [True]
    assert h.respuestas[-1][0] == esperado[0] and h.respuestas[-1][1].get("reason") == esperado[1]
    tomados = [server._LECTOR_SEMAFORO.acquire(blocking=False) for _ in range(server._LECTOR_REDUCIR_SIMULTANEAS)]
    try:
        assert all(tomados)                              # liberada exactamente una vez: ni de mas ni de menos
        assert server._LECTOR_SEMAFORO.acquire(blocking=False) is False
    finally:
        for t in tomados:
            server._LECTOR_SEMAFORO.release()


def test_r3_el_413_de_la_reduccion_descarta_con_el_plazo_total():
    h = _handler_lento(0.05, largo=300)
    t0 = time.monotonic()
    r = h._read_json_body(max_bytes=100, api_errors=True, plazo_total=0.3, mensaje_413="grande")
    assert r is None and time.monotonic() - t0 < 2
    assert h.respuestas == [(413, {"ok": False, "reason": "too_large", "error": "grande"})]
    assert h.rfile.leidos < 20


def test_r3_sin_plazo_total_el_413_sigue_leyendo_con_el_tiempo_por_lectura():
    h = _handler_lento(0.0, largo=300)
    h.rfile = type("R", (), {"leido": 0, "read": lambda self, n: setattr(self, "leido", self.leido + n) or b"x" * n})()
    r = h._read_json_body(max_bytes=100, api_errors=True)
    assert r is None and h.rfile.leido == 300
    assert h.connection.t is None                       # el timeout por lectura (30 s) se restituye
    assert h.respuestas[0][0] == 413
