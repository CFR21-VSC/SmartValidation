"""
Paso 1.1: capa de almacenamiento de evidencias (evidence_store.py), columnas nuevas de evidence_images y lectura
unificada (_leer_evidencia). Todo sigue escribiendose inline (storage='db'): estas pruebas cubren que el servidor
SEPA leer filas externas y que la migracion de columnas sea idempotente. Datos ficticios, bases descartables.
"""
import base64
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

import pytest
import requests

from _permisos_helper import cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario
from test_hallazgos_servidor import Srv
from test_limpieza_servidor import _Srv2

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import evidence_store as es  # noqa: E402

SECRET = "t" * 40
P = "proj_1900000401_aaaaaa"
Q = "proj_1900000402_bbbbbb"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"contenido-ficticio-de-prueba" * 3
SHA = "a" * 64


def cid(p, n):
    return f"{p}_PLA-001_evidence_{n}"


def data_uri(b=PNG_BYTES, mime="image/png"):
    return f"data:{mime};base64," + base64.b64encode(b).decode()


# ───────────────────────── un R2 falso en memoria con la misma interfaz que r2_adapter ─────────────────────────

class R2Falso:
    def __init__(self, configurado=True):
        self.obj, self.caido, self.configurado = {}, False, configurado

    def is_configured(self):
        return self.configurado

    def ping(self):
        return not self.caido

    def put_bytes(self, key, datos, mime="application/octet-stream"):
        if self.caido:
            return False
        self.obj[key] = (bytes(datos), mime)
        return True

    def get_bytes(self, key):
        return None if self.caido else self.obj.get(key)

    def head_object(self, key):
        o = None if self.caido else self.obj.get(key)
        return {"size": len(o[0]), "mime": o[1]} if o else None

    def delete_image(self, key):
        return self.obj.pop(key, None) is not None

    def list_prefix(self, prefix):
        return sorted(k for k in self.obj if k.startswith(prefix))

    def delete_prefix(self, prefix):
        claves = self.list_prefix(prefix)
        for k in claves:
            self.obj.pop(k)
        return len(claves)


@pytest.fixture()
def almacen(tmp_path):
    r2 = R2Falso()
    es.configurar(str(tmp_path / "datos"), r2)
    yield r2
    es.configurar(None, None)


# ───────────────────────── interfaz: ciclo completo con disco y con R2 ─────────────────────────

@pytest.mark.parametrize("destino", ["disk", "r2"])
def test_ciclo_guardar_leer_existe_borrar_prefijo(almacen, destino):
    k1 = es.clave_objeto(P, cid(P, "a"), SHA)
    k2 = es.clave_objeto(P, cid(P, "b"), "b" * 64)
    k3 = es.clave_objeto(Q, cid(Q, "c"), "c" * 64)
    assert not es.existe(destino, k1)
    r = es.guardar(destino, k1, PNG_BYTES, "image/png")
    assert r == {"storage": destino, "object_key": k1, "size": len(PNG_BYTES), "mime": "image/png"}
    es.guardar(destino, k2, b"otra" * 10, "image/png")
    es.guardar(destino, k3, b"de-Q" * 10, "image/png")
    assert es.existe(destino, k1)
    assert es.leer(destino, k1) == (PNG_BYTES, "image/png")
    assert es.listar_prefijo(destino, f"ev/{P}/") == sorted([k1, k2])
    assert es.borrar(destino, k2) is True and not es.existe(destino, k2)
    assert es.borrar_prefijo(destino, f"ev/{P}/") == 1                 # solo quedaba k1
    assert not es.existe(destino, k1)
    assert es.existe(destino, k3)                                      # el otro proyecto no se toca
    assert es.listar_prefijo(destino, f"ev/{P}/") == []


def test_destino_db_no_guarda_objetos(almacen):
    r = es.guardar("db", es.clave_objeto(P, cid(P, "a"), SHA), PNG_BYTES, "image/png")
    assert r == {"storage": "db", "object_key": None, "size": len(PNG_BYTES), "mime": "image/png"}
    assert es.leer("db", es.clave_objeto(P, cid(P, "a"), SHA)) is None
    assert almacen.obj == {} and es.listar_prefijo("disk", "ev/") == []


def test_guardar_en_r2_que_falla_avisa_y_no_cae_a_otro_destino(almacen):
    almacen.caido = True
    with pytest.raises(es.AlmacenamientoError):
        es.guardar("r2", es.clave_objeto(P, cid(P, "a"), SHA), PNG_BYTES, "image/png")
    assert es.listar_prefijo("disk", "ev/") == []                     # sin caida silenciosa a disco


def test_guardar_verifica_el_tamano_leyendo_de_vuelta(almacen):
    class Trunco(R2Falso):
        def put_bytes(self, key, datos, mime="x"):
            self.obj[key] = (bytes(datos)[:-1], mime)                  # guarda de menos y dice que si
            return True
    es.configurar(None, Trunco())
    with pytest.raises(es.AlmacenamientoError):
        es.guardar("r2", es.clave_objeto(P, cid(P, "a"), SHA), PNG_BYTES, "image/png")


def test_reemplazo_es_atomico_la_clave_lleva_la_huella(almacen):
    ka, kb = es.clave_objeto(P, cid(P, "a"), "a" * 64), es.clave_objeto(P, cid(P, "a"), "b" * 64)
    assert ka != kb and ka.startswith(f"ev/{P}/{cid(P, 'a')}/")
    es.guardar("disk", ka, b"viejo" * 5, "image/png")
    es.guardar("disk", kb, b"nuevo" * 5, "image/png")                  # el viejo sigue hasta que se lo borre
    assert es.leer("disk", ka)[0] == b"viejo" * 5 and es.leer("disk", kb)[0] == b"nuevo" * 5


# ───────────────────────── claves: nada fuera de la carpeta ─────────────────────────

CLAVES_MALAS = ["../x", "ev/../../x", "/etc/passwd", "ev//x", "ev/a/./b", "ev/a/../b", "C:/x", "ev\\a\\b", "",
                "ev/a b/c", "ev/a\x00b/c", "ev/%2e%2e/x", "ev/" + "z" * 201 + "/x"]


@pytest.mark.parametrize("clave", CLAVES_MALAS)
def test_claves_peligrosas_se_rechazan(almacen, tmp_path, clave):
    with pytest.raises(es.ClaveInvalida):
        es.guardar("disk", clave, b"x", "image/png")
    for f in ("existe", "leer", "borrar"):
        with pytest.raises(es.ClaveInvalida):
            getattr(es, f)("disk", clave)
    assert not (tmp_path / "x").exists() and not (tmp_path / "datos" / "x").exists()


@pytest.mark.parametrize("prefijo", ["../", "ev/../..", "/", "ev/a/../../"])
def test_prefijos_peligrosos_se_rechazan(almacen, prefijo):
    with pytest.raises(es.ClaveInvalida):
        es.borrar_prefijo("disk", prefijo)
    with pytest.raises(es.ClaveInvalida):
        es.listar_prefijo("disk", prefijo)


def test_enlace_simbolico_no_saca_de_la_carpeta(almacen, tmp_path):
    fuera = tmp_path / "fuera"
    fuera.mkdir()
    (fuera / "secreto").write_bytes(b"no-debe-leerse")
    base = tmp_path / "datos" / "evidencias" / "ev" / P
    base.mkdir(parents=True)
    try:
        os.symlink(str(fuera), str(base / "enlace"), target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("sin permiso para crear enlaces simbolicos")
    assert es.leer("disk", f"ev/{P}/enlace/secreto") is None
    assert es.borrar_prefijo("disk", f"ev/{P}/") == 0
    assert (fuera / "secreto").exists()


def test_clave_objeto_sanea_y_valida(almacen):
    assert es.clave_objeto("a b/c", "x y", SHA) == f"ev/a_b_c/x_y/{SHA}"
    assert es.clave_objeto(P, cid(P, "a"), SHA, miniatura=True).endswith(f"/{SHA}.thumb.webp")
    for mala in ("", "xyz", "A" * 64, "a" * 63):
        with pytest.raises(es.ClaveInvalida):
            es.clave_objeto(P, cid(P, "a"), mala)


def test_tipo_por_firma():
    assert es.tipo_por_firma(b"\x89PNG\r\n\x1a\n....") == "image/png"
    assert es.tipo_por_firma(b"\xff\xd8\xff\xe0....") == "image/jpeg"
    assert es.tipo_por_firma(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    assert es.tipo_por_firma(b"PK\x03\x04") is None and es.tipo_por_firma(b"") is None


# ───────────────────────── elegir_destino ─────────────────────────

PG = "postgresql://u:p@h/d"


@pytest.mark.parametrize("env,db_url,r2,esperado", [
    ({}, "", False, "disk"),                       # auto, SQLite local sin R2
    ({}, "", True, "r2"),                          # auto con R2
    ({}, PG, False, "db"),                         # auto en Postgres sin R2: nunca disco
    ({}, PG, True, "r2"),
    ({"EVIDENCE_STORAGE": "auto"}, PG, False, "db"),
    ({"EVIDENCE_STORAGE": "db"}, "", True, "db"),
    ({"EVIDENCE_STORAGE": "disk"}, "", False, "disk"),
    ({"EVIDENCE_STORAGE": "disk"}, PG, False, "db"),    # disco efimero en produccion: se rechaza
    ({"EVIDENCE_STORAGE": "r2"}, PG, True, "r2"),
    ({"EVIDENCE_STORAGE": "r2"}, PG, False, "db"),      # R2 pedido pero sin credenciales: no se inventa destino
    ({"EVIDENCE_STORAGE": " R2 "}, "", True, "r2"),
    ({"EVIDENCE_STORAGE": "cualquiera"}, "", False, "disk"),   # valor raro = auto
])
def test_elegir_destino(env, db_url, r2, esperado):
    assert es.elegir_destino(env, db_url, r2) == esperado


# ───────────────────────── el servidor real: columnas, lectura unificada, borrados ─────────────────────────

class Ent:
    """server.py con una base descartable y dos proyectos."""

    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="sv_store_")
        self.srv = Srv(self.tmp, AUTH_SECRET_KEY=SECRET)
        self.db = self.srv.db_path
        sembrar_usuario(self.db, "ana", "analyst")
        for p in (P, Q):
            sembrar_proyecto(self.db, p, "Proyecto " + p[-6:])
            dar_acceso(self.db, "ana", p)

    def con(self):
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def llamar(self, metodo, ruta, cuerpo=None, usuario="ana"):
        h = {"Cookie": "smart_token=" + cookie_para(self.db, SECRET, usuario)["smart_token"]}
        kw = {"json": cuerpo} if cuerpo is not None else {}
        return requests.request(metodo, self.srv.base + ruta, headers=h, allow_redirects=False, timeout=40, **kw)

    def fila(self, c):
        con = self.con()
        try:
            return con.execute("SELECT * FROM evidence_images WHERE compound_id=?", (c,)).fetchone()
        finally:
            con.close()

    def poner(self, c, p, **cols):
        base = {"compound_id": c, "project_id": p, "data": "", "size_bytes": 10, "updated_at": 1.0, "sha256": SHA}
        base.update(cols)
        con = self.con()
        con.execute(f"INSERT OR REPLACE INTO evidence_images ({', '.join(base)}) VALUES ({', '.join('?' * len(base))})",
                    tuple(base.values()))
        con.commit()
        con.close()

    def cerrar(self):
        self.srv.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


@pytest.fixture(scope="module")
def ent():
    e = Ent()
    yield e
    e.cerrar()


def _escribir_disco(ent, p, c, datos=PNG_BYTES, sha=SHA):
    clave = es.clave_objeto(p, c, sha)
    ruta = Path(ent.tmp) / "evidencias" / Path(*clave.split("/"))
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(datos)
    return clave, ruta


def test_la_tabla_tiene_las_columnas_nuevas_y_las_filas_viejas_quedan_en_db(ent):
    con = ent.con()
    cols = {r["name"] for r in con.execute("PRAGMA table_info(evidence_images)")}
    con.close()
    assert {"storage", "object_key", "mime", "width", "height", "created_at", "created_by", "updated_by"} <= cols
    f = ent.fila(cid(P, "x")) or ent.fila(f"{P}_TC-IQ-001_1")           # la que sembro sembrar_proyecto
    assert f["storage"] == "db" and f["object_key"] is None


def test_fila_en_disco_con_data_vacia_se_lee(ent):
    c = cid(P, "disco")
    clave, _ = _escribir_disco(ent, P, c)
    ent.poner(c, P, storage="disk", object_key=clave, mime="image/png", size_bytes=len(PNG_BYTES))
    r = ent.llamar("GET", f"/api/projects/{P}/evidence/{c}")
    assert r.status_code == 200, r.text
    assert r.json()["data"] == data_uri()
    todas = ent.llamar("GET", f"/api/projects/{P}/evidence").json()["images"]
    assert todas[c] == data_uri()
    lote = ent.llamar("POST", f"/api/projects/{P}/evidence/batch", {"ids": [c]}).json()["results"]
    assert lote[c] == data_uri()


def test_objeto_caido_con_data_presente_sirve_desde_data(ent):
    c = cid(P, "red")
    inline = data_uri(b"\x89PNG-inline-ficticio")
    ent.poner(c, P, storage="disk", object_key=es.clave_objeto(P, c, "d" * 64), data=inline, sha256="d" * 64)
    r = ent.llamar("GET", f"/api/projects/{P}/evidence/{c}")           # el objeto no existe en disco
    assert r.status_code == 200 and r.json()["data"] == inline


def test_objeto_caido_sin_data_da_503_y_no_404(ent):
    c = cid(P, "caido")
    ent.poner(c, P, storage="disk", object_key=es.clave_objeto(P, c, "e" * 64), data="", sha256="e" * 64)
    r = ent.llamar("GET", f"/api/projects/{P}/evidence/{c}")
    assert r.status_code == 503 and r.json()["reason"] == "almacenamiento", r.text
    # el indice no cae por una fila con objeto caido: la entrega con su huella guardada
    idx = ent.llamar("GET", f"/api/projects/{P}/evidence?index=1")
    assert idx.status_code == 200 and idx.json()["index"][c]["sha256"] == "e" * 64
    # la lectura masiva y el lote avisan en vez de omitirla en silencio
    assert ent.llamar("GET", f"/api/projects/{P}/evidence").status_code == 503
    assert ent.llamar("POST", f"/api/projects/{P}/evidence/batch", {"ids": [c]}).status_code == 503
    ent.con().execute("DELETE FROM evidence_images WHERE compound_id=?", (c,)).connection.commit()


def test_borrar_fila_en_disco_borra_su_objeto(ent):
    c = cid(P, "borrar")
    clave, ruta = _escribir_disco(ent, P, c, sha="f" * 64)
    ent.poner(c, P, storage="disk", object_key=clave, sha256="f" * 64)
    assert ruta.exists()
    assert ent.llamar("DELETE", f"/api/projects/{P}/evidence/{c}").status_code == 200
    assert not ruta.exists() and ent.fila(c) is None


def test_borrar_todo_el_proyecto_y_borrar_proyecto_limpian_objetos(ent):
    for p in (P, Q):
        for n in ("u", "v"):
            c = cid(p, "lim" + n)
            clave, _ = _escribir_disco(ent, p, c, sha=("1" if n == "u" else "2") * 64)
            ent.poner(c, p, storage="disk", object_key=clave)
    sup = "sup"
    sembrar_usuario(ent.db, sup, "admin", superadmin=True)
    sembrar_usuario(ent.db, "adm", "admin")
    dar_acceso(ent.db, "adm", P)
    base = Path(ent.tmp) / "evidencias" / "ev"
    assert (base / P).exists() and (base / Q).exists()
    assert ent.llamar("DELETE", f"/api/projects/{P}/evidence", usuario="adm").status_code == 200
    assert not (base / P).exists() and (base / Q).exists()             # solo el proyecto borrado
    assert ent.llamar("DELETE", f"/api/projects/{Q}", usuario=sup).status_code == 200
    assert not (base / Q).exists()


# ───────────────────────── migracion de columnas sobre una base con el esquema viejo ─────────────────────────

def _conectar(path):
    """Tras matar un servidor en Windows, las primeras lecturas pueden dar 'disk I/O error' hasta que se liberan los
    archivos -wal/-shm: se reintenta."""
    ultimo = None
    for _ in range(20):
        con = sqlite3.connect(path, timeout=10)
        con.row_factory = sqlite3.Row
        try:
            con.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
            con.execute("PRAGMA table_info(evidence_images)").fetchall()
            return con
        except sqlite3.OperationalError as e:
            ultimo = e
            con.close()
            time.sleep(0.5)
    raise ultimo


def test_migracion_de_columnas_sobre_base_vieja_dos_veces():
    tmp = tempfile.mkdtemp(prefix="sv_mig_")
    try:
        db = os.path.join(tmp, "smart_validation.db")
        con = sqlite3.connect(db)
        con.executescript("""
            CREATE TABLE evidence_images (compound_id TEXT PRIMARY KEY, project_id TEXT NOT NULL,
                data TEXT NOT NULL, size_bytes INTEGER DEFAULT 0, updated_at REAL);
            INSERT INTO evidence_images VALUES ('viejo_1', 'p1', 'data:image/png;base64,AAAA', 24, 5.0);
            INSERT INTO evidence_images VALUES ('viejo_2', 'p1', 'r2:viejo_2', 10, 6.0);
        """)
        con.commit()
        con.close()
        for _ in range(2):                                              # dos arranques seguidos: idempotente
            s = Srv(tmp, AUTH_SECRET_KEY=SECRET)
            s.stop()
            c = _conectar(db)
            cols = [r["name"] for r in c.execute("PRAGMA table_info(evidence_images)")]
            assert len(cols) == len(set(cols))
            assert {"storage", "object_key", "mime", "width", "height", "created_at", "created_by",
                    "updated_by", "sha256", "orig_sha256"} <= set(cols)
            filas = {r["compound_id"]: r for r in c.execute("SELECT * FROM evidence_images")}
            assert filas["viejo_1"]["storage"] == "db" and filas["viejo_1"]["data"] == "data:image/png;base64,AAAA"
            assert filas["viejo_2"]["storage"] == "db" and filas["viejo_2"]["data"] == "r2:viejo_2"
            assert filas["viejo_1"]["size_bytes"] == 24 and filas["viejo_1"]["updated_at"] == 5.0
            assert filas["viejo_1"]["object_key"] is None
            c.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ───────────────────────── con R2 (falso): fila r2 vieja, fila externa en R2, borrado de proyecto ─────────────────────────

@pytest.fixture()
def con_r2():
    tmp = tempfile.mkdtemp(prefix="sv_r2s_")
    cr, cx = cid(P, "r2obj"), cid(P, "r2vieja")
    clave = es.clave_objeto(P, cr, SHA)
    semilla = f"{cx}"                                                   # get_image (data URI) de la fila vieja 'r2:'
    s = _Srv2(tmp, seed=semilla, extra_env={"FAKE_R2_BYTES": f"{clave}:{PNG_BYTES.hex()}:image/png"})
    sembrar_usuario(s.db, "ana", "analyst")
    sembrar_usuario(s.db, "adm", "admin")
    sembrar_proyecto(s.db, P, "Proyecto P")
    dar_acceso(s.db, "ana", P)
    dar_acceso(s.db, "adm", P)
    c = sqlite3.connect(s.db)
    for args in ((cr, P, "", "r2", clave, "image/png"), (cx, P, "r2:" + cx, "db", None, None)):
        c.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256, "
                  "storage, object_key, mime) VALUES (?,?,?,?,?,?,?,?,?)",
                  (args[0], args[1], args[2], 10, 1.0, SHA, args[3], args[4], args[5]))
    c.commit()
    c.close()
    yield s, cr, cx, clave
    s.stop()
    shutil.rmtree(tmp, ignore_errors=True)


def _get(s, usuario, ruta):
    h = {"Cookie": "smart_token=" + cookie_para(s.db, SECRET, usuario)["smart_token"]}
    return requests.get(s.base + ruta, headers=h, timeout=20)


def test_fila_en_r2_y_fila_r2_vieja_se_leen(con_r2):
    s, cr, cx, _ = con_r2
    r = _get(s, "ana", f"/api/projects/{P}/evidence/{cr}")
    assert r.status_code == 200 and r.json()["data"] == data_uri(), r.text
    r = _get(s, "ana", f"/api/projects/{P}/evidence/{cx}")             # data='r2:<id>': lee con get_image como antes
    assert r.status_code == 200 and r.json()["data"].startswith("data:image/png"), r.text


def test_borrar_proyecto_pide_a_r2_borrar_el_prefijo_del_proyecto(con_r2):
    s, cr, cx, clave = con_r2
    sembrar_usuario(s.db, "sup", "admin", superadmin=True)
    h = {"Cookie": "smart_token=" + cookie_para(s.db, SECRET, "sup")["smart_token"]}
    assert requests.delete(f"{s.base}/api/projects/{P}", headers=h, timeout=20).status_code == 200
    assert f"delete_prefix ev/{P}/" in s.llamadas(), s.llamadas()


def test_borrar_la_fila_externa_borra_el_objeto_en_r2(con_r2):
    s, cr, cx, clave = con_r2
    h = {"Cookie": "smart_token=" + cookie_para(s.db, SECRET, "ana")["smart_token"]}
    assert requests.delete(f"{s.base}/api/projects/{P}/evidence/{cr}", headers=h, timeout=20).status_code == 200
    assert "delete " + clave in s.llamadas(), s.llamadas()


def test_storage_status_solo_superadmin_y_solo_lectura(con_r2):
    s, cr, cx, _ = con_r2
    sembrar_usuario(s.db, "sup", "admin", superadmin=True)
    for u in ("ana", "adm"):
        assert _get(s, u, "/admin/evidence/storage-status").status_code in (403, 404)
    r = _get(s, "sup", "/admin/evidence/storage-status")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["ok"] is True and j["destino_elegido"] == "r2" and j["escritura_actual"] == "db"
    assert j["r2"]["configurado"] is True and j["r2"]["responde"] is True
    assert j["por_storage"]["r2"]["cantidad"] == 1 and j["por_storage"]["db"]["cantidad"] >= 1
    assert "filas_sin_huella" in j
    assert "secret" not in r.text.lower() and "endpoint" not in r.text.lower()     # sin credenciales ni direcciones


# ───────────────────────── _leer_evidencia (bytes y tipo) sin servidor ─────────────────────────

def test_leer_evidencia_devuelve_bytes_y_tipo(tmp_path):
    import server
    es.configurar(str(tmp_path), None)
    try:
        h = object.__new__(server.SyncHandler)
        assert h._leer_evidencia({"data": data_uri(), "storage": "db"}) == (PNG_BYTES, "image/png")
        assert h._leer_evidencia({"data": data_uri(b"RIFF\0\0\0\0WEBPx", "image/webp")})[1] == "image/webp"
        assert h._leer_evidencia({"data": "", "storage": "db"}) is None
        clave = es.clave_objeto(P, cid(P, "z"), SHA)
        es.guardar("disk", clave, PNG_BYTES, "image/png")
        assert h._leer_evidencia({"data": "", "storage": "disk", "object_key": clave, "mime": "image/png"}) \
            == (PNG_BYTES, "image/png")
        with pytest.raises(server._AlmacenamientoCaido):
            h._leer_evidencia({"data": "", "storage": "disk", "object_key": es.clave_objeto(P, cid(P, "w"), SHA)})
    finally:
        es.configurar(None, None)
