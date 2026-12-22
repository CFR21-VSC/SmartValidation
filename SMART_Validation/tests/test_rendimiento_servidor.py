"""Optimizaciones del servidor medidas por conteo: consultas por pedido (batch y subida masiva de evidencias),
304 de imagen sin leer el almacenamiento, gzip que no se gasta en base64 de imagenes.
server.py real con R2 falso que ademas anota cada sentencia SQL (CONTAR_SQL=1). Base y carpeta descartables."""
import base64
import shutil
import sqlite3
import tempfile
from pathlib import Path

import pytest
import requests

import evidence_store as es
from _permisos_helper import cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario
from test_limpieza_servidor import _Srv2

SECRET = "t" * 40
P = "proj_1900000701_aaaaaa"
SHA = "b" * 64
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"contenido-ficticio-de-prueba" * 40


def cid(n):
    return f"{P}_PLA-001_evidence_{n}"


def uri(n):
    return "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n-fake-" + str(n).encode()).decode()


class Ent:
    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="sv_rend_")
        self.clave_r2 = es.clave_objeto(P, cid("enr2"), SHA)
        self.s = _Srv2(self.tmp, extra_env={"CONTAR_SQL": "1",
                                            "FAKE_R2_BYTES": f"{self.clave_r2}:{PNG_BYTES.hex()}:image/png"})
        self.db = self.s.db
        sembrar_usuario(self.db, "ana", "analyst")
        sembrar_usuario(self.db, "ajena", "analyst")      # sin acceso a P
        sembrar_proyecto(self.db, P, "Proyecto P")
        dar_acceso(self.db, "ana", P)
        c = sqlite3.connect(self.db)
        c.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256, "
                  "storage, object_key, mime) VALUES (?,?,?,?,?,?,?,?,?)",
                  (cid("enr2"), P, "", 10, 1.0, SHA, "r2", self.clave_r2, "image/png"))
        for n in range(30):
            c.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256) "
                      "VALUES (?,?,?,?,?,?)", (cid(f"pre{n}"), P, uri(n), 10, 1.0, "c%063d" % n))
        c.commit()
        c.close()

    def llamar(self, usuario, metodo, ruta, **kw):
        h = {"Cookie": "smart_token=" + cookie_para(self.db, SECRET, usuario)["smart_token"], **kw.pop("headers", {})}
        return requests.request(metodo, self.s.base + ruta, headers=h, allow_redirects=False, timeout=40, **kw)

    def lineas(self):
        return self.s.llamadas()

    def medir(self, f):
        """(respuesta, lineas nuevas del registro) de ejecutar f()."""
        antes = len(self.lineas())
        r = f()
        return r, self.lineas()[antes:]

    def cerrar(self):
        self.s.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


@pytest.fixture(scope="module")
def ent():
    e = Ent()
    yield e
    e.cerrar()


def _selects_evidencia(lineas):
    return [l for l in lineas if l.startswith("sql SELECT") and "FROM evidence_images" in l]


def test_304_de_imagen_no_lee_el_almacenamiento(ent):
    ruta = f"/api/projects/{P}/evidence/{cid('enr2')}"
    r, lin = ent.medir(lambda: ent.llamar("ana", "GET", ruta, headers={"If-None-Match": f'"{SHA}"'}))
    assert r.status_code == 304 and r.content == b""
    assert r.headers["ETag"] == f'"{SHA}"' and r.headers.get("X-Content-Type-Options") == "nosniff"
    assert not [l for l in lin if l.startswith(("get_bytes", "get ", "head"))], lin
    # sin If-None-Match (o con otro) sigue entregando la imagen, leyendola
    r, lin = ent.medir(lambda: ent.llamar("ana", "GET", ruta, headers={"If-None-Match": '"otro"'}))
    assert r.status_code == 200 and r.json()["data"].startswith("data:image/png")
    assert any(l.startswith("get_bytes") for l in lin)


def test_304_no_revela_existencia_a_quien_no_tiene_acceso(ent):
    h = {"If-None-Match": f'"{SHA}"'}
    for c in (cid("enr2"), cid("noexiste")):
        r = ent.llamar("ajena", "GET", f"/api/projects/{P}/evidence/{c}", headers=h)
        assert r.status_code in (403, 404) and r.status_code != 304, (c, r.status_code)
    # con acceso: id que no existe da 404 aunque mande If-None-Match
    assert ent.llamar("ana", "GET", f"/api/projects/{P}/evidence/{cid('noexiste')}", headers=h).status_code == 404
    # y el mismo 403/404 de siempre sin cabecera
    assert (ent.llamar("ajena", "GET", f"/api/projects/{P}/evidence/{cid('enr2')}").status_code
            == ent.llamar("ajena", "GET", f"/api/projects/{P}/evidence/{cid('enr2')}", headers=h).status_code)


def test_imagenes_en_base64_no_se_comprimen_con_gzip(ent):
    # el listado JSON (stats) sigue comprimiendo; el cuerpo de una imagen no
    r = ent.llamar("ana", "GET", f"/api/projects/{P}/evidence/{cid('enr2')}", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and "gzip" not in r.raw.headers.get("Content-Encoding", "")
    r = ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/batch", headers={"Accept-Encoding": "gzip"},
                   json={"ids": [cid("enr2")] * 1 + [cid(f"pre{i}") for i in range(20)]})
    assert r.status_code == 200 and "gzip" not in r.raw.headers.get("Content-Encoding", "")
    r = ent.llamar("ana", "GET", f"/api/projects/{P}/evidence", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and "gzip" not in r.raw.headers.get("Content-Encoding", "")
    assert len(r.json()["images"]) >= 30


def test_guardado_completo_parsea_el_snapshot_guardado_una_sola_vez(ent):
    q = "proj_1900000703_cccccc"
    sembrar_proyecto(ent.db, q, "Proyecto Q")
    dar_acceso(ent.db, "ana", q)
    import json as _j
    snap = {"systemInfo": {}, "tests": [{"id": f"t{i}", "name": "prueba numero %d" % i, "x": "y" * 40} for i in range(120)],
            "groups": [], "protocols": []}
    c = sqlite3.connect(ent.db)
    c.execute("UPDATE projects SET snapshot_json=? WHERE id=?", (_j.dumps(snap), q))
    c.commit()
    largo = len(c.execute("SELECT snapshot_json FROM projects WHERE id=?", (q,)).fetchone()[0])
    c.close()
    rev = ent.llamar("ana", "GET", f"/api/projects/{q}/snapshot").json()["rev"]
    snap["tests"][0]["name"] = "cambiada"
    r, lin = ent.medir(lambda: ent.llamar("ana", "POST", f"/api/projects/{q}/snapshot",
                                          json={"snapshot": snap, "baseRev": rev}))
    assert r.status_code == 200 and r.json()["ok"], r.text
    assert lin.count(f"loads {largo}") == 1, [l for l in lin if l.startswith("loads")]
    # y lo guardado sigue sellado por elemento: el cambiado lleva sello nuevo, el resto conserva el suyo
    got = ent.llamar("ana", "GET", f"/api/projects/{q}/snapshot").json()["snapshot"]
    assert got["tests"][0]["name"] == "cambiada" and got["tests"][0]["_srev"] >= rev


def _doc_grande(version):
    import json as _j
    return _j.dumps({"document": {"code": "URS-001", "version": version, "title": "t"},
                     "secciones": [{"texto": "relleno " * 40} for _ in range(20)]})


def test_listado_de_documentos_no_reparsea_cada_documento(ent):
    import time as _t
    q = "proj_1900000704_dddddd"
    sembrar_proyecto(ent.db, q, "Proyecto D")
    sembrar_usuario(ent.db, "adm", "admin")
    dar_acceso(ent.db, "adm", q)
    ahora = _t.time()
    c = sqlite3.connect(ent.db)
    c.execute("DELETE FROM documents WHERE project_id=?", (q,))
    for i in range(5):
        c.execute("INSERT INTO documents (id, project_id, doc_type, code, title, version, rev, status, json_data, "
                  "created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (f"{q}_D{i}", q, "URS" if i == 0 else f"PIQ", f"COD-{i}" if i != 3 else "", "T", 1, 1, "draft",
                   _doc_grande("1.%d" % i), "seed", ahora + i, ahora + i))
    c.commit()
    largo = len(_doc_grande("1.0"))

    def listar():
        return ent.llamar("adm", "GET", f"/api/projects/{q}/documents")
    r1, l1 = ent.medir(listar)
    assert r1.status_code == 200
    docs = r1.json()["documents"]
    assert [d["doc_version"] for d in docs] == ["1.%d" % i for i in range(5)]
    assert docs[3]["code"] == "URS-001"           # code vacio: se deriva del contenido (document.code), igual que antes
    r2, l2 = ent.medir(listar)
    assert r2.json()["documents"] == docs
    assert len([l for l in l2 if l.startswith("loads")]) == 0, l2     # segundo listado: sin parsear nada
    snap = lambda: ent.llamar("adm", "GET", f"/api/projects/{q}/snapshot")
    s1, ls1 = ent.medir(snap)
    assert [(d["version"], d["code"]) for d in s1.json()["snapshot"]["packageDocs"]][:2] == [("1.0", "COD-0"), ("1.1", "COD-1")]
    assert not [l for l in ls1 if l.startswith("loads %d" % largo)]
    # una escritura (rev y updated_at suben) invalida solo esa entrada
    c.execute("UPDATE documents SET json_data=?, rev=2, updated_at=? WHERE id=?", (_doc_grande("9.9"), ahora + 100, f"{q}_D1"))
    c.commit()
    c.close()
    r3, l3 = ent.medir(listar)
    assert r3.json()["documents"][1]["doc_version"] == "9.9" and r3.json()["documents"][1]["rev"] == 2
    assert len([l for l in l3 if l.startswith("loads")]) == 1, l3


def test_autoguardado_identico_de_ejecucion_no_escribe(ent):
    ruta = f"/api/projects/{P}/executions/PLA-077"
    cuerpo = {"status": "pass", "notes": "n", "observations": "{}", "finalized": 0, "evidence_ids": [cid("pre1")]}

    def fila():
        c = sqlite3.connect(ent.db)
        try:
            return c.execute("SELECT status, notes, executed_by, executed_at, updated_at FROM test_executions "
                             "WHERE id=?", (f"{P}_PLA-077",)).fetchone()
        finally:
            c.close()

    def auditoria():
        c = sqlite3.connect(ent.db)
        try:
            return c.execute("SELECT COUNT(*) FROM audit_events WHERE project_id=?", (P,)).fetchone()[0]
        finally:
            c.close()
    assert ent.llamar("ana", "POST", ruta, json=cuerpo).json()["ok"]
    f1, a1 = fila(), auditoria()
    import time as _t
    _t.sleep(0.05)
    r, lin = ent.medir(lambda: ent.llamar("ana", "POST", ruta, json=cuerpo))
    assert r.status_code == 200 and r.json()["ok"] and "updated_at" in r.json()
    assert fila() == f1 and auditoria() == a1                         # nada cambio: ni updated_at ni auditoria
    assert not [l for l in lin if l.startswith(("sql INSERT INTO test_executions", "sql UPDATE test_executions"))]
    # un cambio real (aunque sea de espacios) si se escribe y mueve updated_at
    r = ent.llamar("ana", "POST", ruta, json={**cuerpo, "notes": "n "})
    f2 = fila()
    assert r.json()["ok"] and f2[1] == "n " and f2[4] > f1[4]
    # cambio de resultado: se escribe, se audita y cambia quien/cuando ejecuto como siempre
    assert ent.llamar("ana", "POST", ruta, json={**cuerpo, "status": "fail"}).json()["ok"]
    assert fila()[0] == "fail" and auditoria() == a1 + 1
    # otra persona reenviando lo mismo: no pisa a quien ejecuto ni escribe
    sembrar_usuario(ent.db, "bea", "analyst")
    dar_acceso(ent.db, "bea", P)
    f3 = fila()
    assert ent.llamar("bea", "POST", ruta, json={**cuerpo, "status": "fail"}).json()["ok"] and fila() == f3


# ---- proyecto abierto con VSR enviado a Firmas: el camino caliente no consulta a Omega en cada pedido ----

@pytest.fixture(scope="module")
def ent_vsr():
    from test_firma_status import BRIDGE_KEY, Firmas, doc as firma_doc
    f = Firmas()
    f.docs["*"] = [firma_doc("VSR")]          # el VSR esta en revision (no sellado): el proyecto sigue abierto
    tmp = tempfile.mkdtemp(prefix="sv_rend_vsr_")
    s = _Srv2(tmp, extra_env={"CONTAR_SQL": "1", "FIRMAS_BASE_URL": f.url, "BRIDGE_API_KEY": BRIDGE_KEY})
    try:
        sembrar_usuario(s.db, "ana", "analyst")
        q = "proj_1900000709_dddddd"
        sembrar_proyecto(s.db, q, "Proyecto V")
        dar_acceso(s.db, "ana", q)
        import json as _j
        snap = {"systemInfo": {}, "tests": [{"id": f"t{i}", "name": "prueba %d" % i, "x": "y" * 40} for i in range(120)],
                "groups": [], "protocols": []}
        c = sqlite3.connect(s.db)
        c.execute("UPDATE projects SET snapshot_json=? WHERE id=?", (_j.dumps(snap), q))
        c.execute("INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) "
                  "VALUES (?, 'VSR', 'ana', 'sent_to_firmas', 'x', '127.0.0.1', 1.0)", (q,))
        c.commit()
        largo = len(c.execute("SELECT snapshot_json FROM projects WHERE id=?", (q,)).fetchone()[0])
        c.close()
        yield s, f, q, largo
    finally:
        s.stop()
        f.srv.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)


def test_subidas_de_evidencia_en_proyecto_con_vsr_enviado_consultan_a_omega_una_vez_y_parsean_una_vez(ent_vsr):
    s, f, q, largo = ent_vsr
    f.calls.clear()
    h = {"Cookie": "smart_token=" + cookie_para(s.db, SECRET, "ana")["smart_token"]}
    antes = len(s.llamadas())
    n = 6
    for i in range(n):
        r = requests.post(f"{s.base}/api/projects/{q}/evidence/{q}_PLA-001_evidence_v{i}", json={"data": uri(i)},
                          headers=h, timeout=40)
        assert r.status_code == 200, r.text
    lin = s.llamadas()[antes:]
    consultas = [c for c in f.calls if "documents-status" in c]
    assert len(consultas) <= 1, consultas                      # dentro de la ventana de cache: una sola consulta remota
    assert lin.count(f"loads {largo}") <= n, [l for l in lin if l.startswith("loads")]   # un parseo del snapshot por subida
