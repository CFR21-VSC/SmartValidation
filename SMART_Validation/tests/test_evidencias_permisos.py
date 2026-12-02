"""
Permisos de escritura sobre ejecuciones y evidencias, y aislamiento entre proyectos.

Defecto 1: una imagen de evidencia que pertenece al proyecto B no puede crearse, reemplazarse ni borrarse
           desde una ruta del proyecto A (el compound_id es clave global).
Defecto 2: solo administrador (y analista, que registra pero no borra todo) escriben ejecuciones/evidencia; el
           auditor lee solo la evidencia (reporte), nunca ejecuciones ni fotos; client (cualquier access_level) y un
           proyecto ajeno responden 404 sin_acceso. Rol desconocido: falla cerrado.
(Task 10 de "roles y proyectos privados": el modelo viejo "admin y auditor ven todo, el cliente con fila lee"
 ya no existe; cada asercion cambiada dice cual era el valor anterior.)

server.py real en un proceso aparte, con base y DATA_DIR descartables (nunca la base real).
"""
import base64
import hashlib
import os
import shutil
import sqlite3
import tempfile
import time
import uuid

import pytest
import requests

from test_hallazgos_servidor import Srv

PA = "proj_1700000000_aaaaaa"     # proyecto A (el del usuario)
PB = "proj_1700000001_bbbbbb"     # proyecto B (la victima)
PW = "clave-de-prueba-1"


def _png(tag: str) -> str:
    return "data:image/png;base64," + base64.b64encode(b"\x89PNG-fake-" + tag.encode()).decode()


A_IMG, B_IMG = PA + "_img1", PB + "_img1"
A_DATA, B_DATA = _png("A-original"), _png("B-victima")
ATACANTE = _png("ATACANTE")


def _pbkdf2(p):
    salt = os.urandom(16)
    return "pbkdf2_sha256$1000$%s$%s" % (salt.hex(), hashlib.pbkdf2_hmac("sha256", p.encode(), salt, 1000).hex())


def _con(s):
    return sqlite3.connect(s.db_path, timeout=10)


def _seed(s):
    """Estado conocido: una imagen en A, una en B, una ejecucion en A y una en B."""
    con = _con(s)
    con.execute("DELETE FROM evidence_images")
    con.execute("DELETE FROM test_executions")
    now = time.time()
    for cid, pid, data in ((A_IMG, PA, A_DATA), (B_IMG, PB, B_DATA)):
        con.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256, orig_sha256) "
                    "VALUES (?,?,?,?,?,?,?)", (cid, pid, data, len(data), 111.0, "h-" + cid, "o-" + cid))
    for pid in (PA, PB):
        con.execute("INSERT INTO test_executions (id, project_id, test_id, status, notes, observations, evidence_ids, "
                    "finalized, executed_by, executed_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (f"{pid}_TC-1", pid, "TC-1", "pass", "n", "o", "[]", 0, "seed", 1.0, 1.0))
    con.commit()
    con.close()
    # /api/evidence/{cid} lee del disco (EVIDENCE_DIR), no de la tabla
    ed = os.path.join(s.tmp, "evidence")
    shutil.rmtree(ed, ignore_errors=True)
    os.makedirs(ed, exist_ok=True)
    with open(os.path.join(ed, A_IMG + ".png"), "wb") as f:
        f.write(b"PNG-fake-A-original")
    with open(os.path.join(ed, A_IMG + ".meta"), "w") as f:
        f.write("image/png")


def _estado(s):
    con = _con(s)
    try:
        ev = con.execute("SELECT * FROM evidence_images ORDER BY compound_id").fetchall()
        te = con.execute("SELECT * FROM test_executions ORDER BY id").fetchall()
    finally:
        con.close()
    return ev, te


def _fila(s, cid):
    con = _con(s)
    try:
        return con.execute("SELECT project_id, data, sha256, orig_sha256, updated_at, size_bytes FROM evidence_images "
                           "WHERE compound_id=?", (cid,)).fetchone()
    finally:
        con.close()


@pytest.fixture(scope="module")
def entorno():
    d = tempfile.mkdtemp(prefix="sv_evperm_")
    s = Srv(d, AUTH_SECRET_KEY="t" * 40)
    con = _con(s)
    now = time.time()
    ids = {}
    usuarios = (("adm", "admin"), ("aud", "auditor"), ("cread", "client"), ("csign", "client"),
                ("cnone", "client"))
    for u, role in usuarios:
        ids[u] = str(uuid.uuid4())
        con.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,"
                    "failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (ids[u], u, u, None, _pbkdf2(PW), role, 1, 0, 1, 0, None, now, now))
    for p in (PA, PB):
        con.execute("INSERT INTO projects (id,name,system_name,cliente,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                    (p, "P" + p[-6:], "S", "C", "in_progress", now, now))
    # modelo nuevo: el administrador (en A y en B, para que los cruces lleguen a la comprobacion de dueno de evidencia)
    # y el auditor (solo A) necesitan fila en project_access
    con.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (ids["adm"], PA, "read", now))
    con.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (ids["adm"], PB, "read", now))
    con.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (ids["aud"], PA, "read", now))
    con.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (ids["cread"], PA, "read", now))
    con.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (ids["csign"], PA, "sign", now))
    con.commit()
    con.close()
    sesiones = {"sin_sesion": requests.Session()}
    for u in ("adm", "aud", "cread", "csign", "cnone"):   # 5 = tope de logins por minuto por IP
        se = requests.Session()
        r = se.post(s.base + "/auth/login", json={"username": u, "password": PW}, timeout=10)
        assert r.status_code == 200, (u, r.status_code, r.text)
        sesiones[u] = se
    yield s, sesiones
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture()
def limpio(entorno):
    s, ses = entorno
    _seed(s)
    return s, ses


# Rutas de ESCRITURA sobre el proyecto A: (nombre, metodo, ruta, cuerpo)
def _escrituras():
    return [
        ("bulk_post",       "POST",   f"/api/projects/{PA}/evidence", {"images": {PA + "_nueva": ATACANTE}}),
        ("una_post",        "POST",   f"/api/projects/{PA}/evidence/{PA}_nueva", {"data": ATACANTE}),
        ("una_reemplaza",   "POST",   f"/api/projects/{PA}/evidence/{A_IMG}", {"data": ATACANTE}),
        ("una_delete",      "DELETE", f"/api/projects/{PA}/evidence/{A_IMG}", None),
        ("todo_delete",     "DELETE", f"/api/projects/{PA}/evidence", None),
        ("ejecucion_post",  "POST",   f"/api/projects/{PA}/executions/TC-9", {"status": "pass", "notes": "x"}),
        ("ejecucion_pisa",  "POST",   f"/api/projects/{PA}/executions/TC-1", {"status": "fail"}),
        ("compuesto_post",  "POST",   f"/api/evidence/{PA}_nueva2", {"data": ATACANTE}),
        ("batch_upload",    "POST",   "/api/evidence-batch-upload", {"images": {PA + "_nueva3": ATACANTE}}),
    ]


# Rutas de LECTURA sobre el proyecto A: (nombre, metodo, ruta, cuerpo)
def _lecturas():
    return [
        ("indice",          "GET",  f"/api/projects/{PA}/evidence?index=1", None),
        ("todas",           "GET",  f"/api/projects/{PA}/evidence", None),
        ("una",             "GET",  f"/api/projects/{PA}/evidence/{A_IMG}", None),
        ("batch_proyecto",  "POST", f"/api/projects/{PA}/evidence/batch", {"ids": [A_IMG]}),
        ("ejecuciones",     "GET",  f"/api/projects/{PA}/executions", None),
        ("fotos",           "GET",  f"/api/projects/{PA}/photos", None),
        ("compuesto_get",   "GET",  f"/api/evidence/{A_IMG}", None),
        ("batch_global",    "POST", "/api/evidence-batch", {"ids": [A_IMG]}),
    ]


def _pedir(se, s, metodo, ruta, cuerpo):
    kw = {"timeout": 15}
    if cuerpo is not None:
        kw["json"] = cuerpo
    return se.request(metodo, s.base + ruta, **kw)


ESCR = [e[0] for e in _escrituras()]
LECT = [e[0] for e in _lecturas()]

# rol -> (codigo esperado en escritura, codigo esperado en lectura sobre A)
# Antes: aud 403/200, cread 403/200, csign 403/200, cnone 403/403. Ahora los clientes quedan fuera (404 sin_acceso).
MATRIZ = {
    "adm":        (200, 200),
    "aud":        (403, 200),
    "cread":      (404, 404),
    "csign":      (404, 404),
    "cnone":      (404, 404),
    "sin_sesion": (401, 401),
}
# el auditor lee solo el reporte y la evidencia: ejecuciones y fotos son del espacio de ejecucion (antes 200)
LECT_AUDITOR_403 = {"ejecuciones", "fotos"}


def _esperado_escritura(rol, nombre):
    if nombre == "batch_upload" and rol not in ("adm", "sin_sesion"):
        return 200                      # antes 403 para los roles de solo lectura; ahora se omite el id sin permiso
    return MATRIZ[rol][0]


@pytest.mark.parametrize("nombre", ESCR)
@pytest.mark.parametrize("rol", list(MATRIZ))
def test_matriz_escritura(limpio, rol, nombre):
    s, ses = limpio
    esperado = _esperado_escritura(rol, nombre)
    _, metodo, ruta, cuerpo = next(e for e in _escrituras() if e[0] == nombre)
    antes = _estado(s)
    r = _pedir(ses[rol], s, metodo, ruta, cuerpo)
    assert r.status_code == esperado, (rol, nombre, r.status_code, r.text[:200])
    if rol != "adm":
        if nombre == "batch_upload" and rol != "sin_sesion":
            assert r.json()["saved"] == 0, r.text
        assert _estado(s) == antes, f"{rol} {nombre}: la base cambio pese al rechazo"
        assert not os.path.exists(os.path.join(s.tmp, "evidence", PA + "_nueva3.png")), "escribio en disco pese al rechazo"
    # la victima (B) nunca cambia, sea cual sea el rol
    assert _fila(s, B_IMG)[1] == B_DATA


@pytest.mark.parametrize("nombre", LECT)
@pytest.mark.parametrize("rol", list(MATRIZ))
def test_matriz_lectura(limpio, rol, nombre):
    s, ses = limpio
    esperado = MATRIZ[rol][1]
    if rol == "aud" and nombre in LECT_AUDITOR_403:
        esperado = 403
    _, metodo, ruta, cuerpo = next(e for e in _lecturas() if e[0] == nombre)
    r = _pedir(ses[rol], s, metodo, ruta, cuerpo)
    if nombre == "batch_global" and rol in ("cread", "csign", "cnone"):
        # diseno existente: el batch global omite los ids ajenos (null) en vez de abortar el pedido
        assert r.status_code == 200 and r.json()["results"][A_IMG] is None, r.text
        return
    assert r.status_code == esperado, (rol, nombre, r.status_code, r.text[:200])


def test_lectura_devuelve_los_datos_a_quien_corresponde(limpio):
    s, ses = limpio
    # antes: el cliente con fila leia la imagen (200) y el auditor las ejecuciones (200)
    r = ses["cread"].get(f"{s.base}/api/projects/{PA}/evidence/{A_IMG}", timeout=10)
    assert r.status_code == 404 and r.json()["reason"] == "sin_acceso"
    r = ses["aud"].get(f"{s.base}/api/projects/{PA}/evidence/{A_IMG}", timeout=10)
    assert r.status_code == 200 and r.json()["data"] == A_DATA
    r = ses["aud"].get(f"{s.base}/api/projects/{PA}/executions", timeout=10)
    assert r.status_code == 403 and r.json()["reason"] == "sin_permiso"
    r = ses["adm"].get(f"{s.base}/api/projects/{PA}/executions", timeout=10)
    assert r.status_code == 200 and [e["test_id"] for e in r.json()["executions"]] == ["TC-1"]


def test_cliente_con_acceso_a_A_no_toca_B_ni_lee_B(limpio):
    s, ses = limpio
    antes = _estado(s)
    for rol in ("cread", "csign"):
        # antes 403 "Acceso denegado"; ahora 404 sin_acceso (un proyecto ajeno responde igual que uno inexistente)
        assert ses[rol].get(f"{s.base}/api/projects/{PB}/evidence/{B_IMG}", timeout=10).status_code == 404
        assert ses[rol].post(f"{s.base}/api/projects/{PB}/evidence/{B_IMG}", json={"data": ATACANTE}, timeout=10).status_code == 404
        assert ses[rol].delete(f"{s.base}/api/projects/{PB}/evidence", timeout=10).status_code == 404
    assert _estado(s) == antes


# ───── Defecto 1: cruce de proyectos (admin con la URL de A y el identificador de B) ─────

def _victima_intacta(s):
    f = _fila(s, B_IMG)
    assert f == (PB, B_DATA, "h-" + B_IMG, "o-" + B_IMG, 111.0, len(B_DATA)), f


def test_cruce_bulk_rechaza_todo_el_pedido_y_no_guarda_nada(limpio):
    s, ses = limpio
    antes = _estado(s)
    r = ses["adm"].post(f"{s.base}/api/projects/{PA}/evidence",
                        json={"images": {PA + "_ok": ATACANTE, B_IMG: ATACANTE}}, timeout=10)
    assert r.status_code == 403, r.text
    _victima_intacta(s)
    assert _estado(s) == antes            # tampoco se guardo la entrada legitima del mismo pedido (atomico)


def test_cruce_una_post_reemplazo(limpio):
    s, ses = limpio
    antes = _estado(s)
    r = ses["adm"].post(f"{s.base}/api/projects/{PA}/evidence/{B_IMG}", json={"data": ATACANTE}, timeout=10)
    assert r.status_code == 403, r.text
    _victima_intacta(s)
    assert _estado(s) == antes


def test_cruce_delete_una(limpio):
    s, ses = limpio
    antes = _estado(s)
    r = ses["adm"].delete(f"{s.base}/api/projects/{PA}/evidence/{B_IMG}", timeout=10)
    assert r.status_code == 403, r.text
    _victima_intacta(s)
    assert _estado(s) == antes


def test_cruce_simetrico_B_no_pisa_A(limpio):
    s, ses = limpio
    r = ses["adm"].post(f"{s.base}/api/projects/{PB}/evidence/{A_IMG}", json={"data": ATACANTE}, timeout=10)
    assert r.status_code == 403
    assert _fila(s, A_IMG)[1] == A_DATA


def test_borrado_masivo_de_A_deja_B_intacta(limpio):
    s, ses = limpio
    r = ses["adm"].delete(f"{s.base}/api/projects/{PA}/evidence", timeout=10)
    assert r.status_code == 200
    assert _fila(s, A_IMG) is None
    _victima_intacta(s)
    ev, te = _estado(s)
    assert [t[1] for t in te] == [PB]     # las ejecuciones de B siguen


def test_cruce_compuesto_con_identificador_de_otro_proyecto_en_la_base(limpio):
    """/api/evidence/{cid} deduce el proyecto del prefijo del cid. Si ese cid ya existe en la base asignado a otro
    proyecto (caso de datos inconsistentes), tampoco se pisa."""
    s, ses = limpio
    con = _con(s)
    cid = PA + "_ajena"
    con.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at) VALUES (?,?,?,?,?)",
                (cid, PB, B_DATA, len(B_DATA), 111.0))
    con.commit()
    con.close()
    r = ses["adm"].post(f"{s.base}/api/evidence/{cid}", json={"data": ATACANTE}, timeout=10)
    assert r.status_code in (403, 404), r.text
    assert _fila(s, cid)[:2] == (PB, B_DATA)


def test_misma_imagen_propia_se_puede_reemplazar(limpio):
    """Control positivo: el dueño legitimo (admin, mismo proyecto) sigue pudiendo reemplazar."""
    s, ses = limpio
    r = ses["adm"].post(f"{s.base}/api/projects/{PA}/evidence/{A_IMG}", json={"data": ATACANTE}, timeout=10)
    assert r.status_code == 200, r.text
    assert _fila(s, A_IMG)[0] == PA and _fila(s, A_IMG)[1] != A_DATA
    _victima_intacta(s)


# ───── Modo sin login de desarrollo: sigue siendo admin local ─────

@pytest.fixture(scope="module")
def dev():
    d = tempfile.mkdtemp(prefix="sv_evperm_dev_")
    s = Srv(d, ALLOW_NO_AUTH="true")
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def test_modo_dev_sigue_siendo_admin_local(dev):
    s = dev
    _seed(s)
    con = _con(s)
    for p in (PA, PB):      # modelo nuevo: la identidad de desarrollo es miembro de todo proyecto EXISTENTE
        con.execute("INSERT OR IGNORE INTO projects (id,name,system_name,cliente,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                    (p, "P" + p[-6:], "S", "C", "in_progress", 1.0, 1.0))
    con.commit()
    con.close()
    b = s.base
    assert requests.post(f"{b}/api/projects/{PA}/evidence/{PA}_dev", json={"data": ATACANTE}, timeout=10).status_code == 200
    assert requests.post(f"{b}/api/projects/{PA}/executions/TC-5", json={"status": "pass"}, timeout=10).status_code == 200
    assert requests.post(f"{b}/api/projects/{PA}/evidence/{B_IMG}", json={"data": ATACANTE}, timeout=10).status_code == 403
    _victima_intacta(s)
    assert requests.delete(f"{b}/api/projects/{PA}/evidence/{PA}_dev", timeout=10).status_code == 200
    assert requests.delete(f"{b}/api/projects/{PA}/evidence", timeout=10).status_code == 200
    _victima_intacta(s)


# ───── Rol desconocido: falla cerrado (servidor aparte: el login tiene tope de 5 por minuto por IP) ─────

def test_rol_desconocido_no_escribe():
    d = tempfile.mkdtemp(prefix="sv_evperm_raro_")
    s = Srv(d, AUTH_SECRET_KEY="t" * 40)
    try:
        con = _con(s)
        now = time.time()
        con.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,"
                    "failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (str(uuid.uuid4()), "raro", "raro", None, _pbkdf2(PW), "operator", 1, 0, 1, 0, None, now, now))
        con.commit()
        con.close()
        _seed(s)
        se = requests.Session()
        r = se.post(s.base + "/auth/login", json={"username": "raro", "password": PW}, timeout=10)
        if r.status_code != 200:
            pytest.skip("el login ya rechaza roles desconocidos (cerrado antes de llegar a las rutas)")
        antes = _estado(s)
        for nombre, metodo, ruta, cuerpo in _escrituras():
            r = _pedir(se, s, metodo, ruta, cuerpo)
            if nombre == "batch_upload":          # por lote: se omite (200, saved 0) en vez de cortar el pedido
                assert r.status_code == 200 and r.json()["saved"] == 0, (ruta, r.status_code)
            else:                                  # antes (401, 403); ahora un rol desconocido es 404 sin_acceso
                assert r.status_code in (401, 403, 404), (ruta, r.status_code)
        assert _estado(s) == antes
    finally:
        s.stop()
        shutil.rmtree(d, ignore_errors=True)
