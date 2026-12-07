"""
Hallazgos del servidor (H1 codigo de proyecto, H2 modo sin login, H3 DATA_DIR/DB_PATH).
Todo corre contra bases y carpetas descartables; nunca contra la base real.
"""
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
SERVER_PY = ROOT / "server.py"
sys.path.insert(0, str(ROOT))
import _arranque  # noqa: E402  (espera de servidor listo; vive en tests/)


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Srv:
    """server.py real en un proceso aparte, con base propia (reiniciable sobre la misma base)."""

    def __init__(self, tmp, **env_extra):
        self.tmp = tmp
        self.db_path = os.path.join(tmp, "smart_validation.db")
        last = None
        self._ocupados = set()                  # puertos que otro servidor compartia: no se vuelven a usar
        for _ in range(5):                      # si otro servidor se queda con el puerto, se prueba con otro
            try:
                self._arrancar(env_extra)
                return
            except _arranque.PuertoOcupado as e:
                last = e
                self._ocupados.add(self.port)
                time.sleep(1)
        raise RuntimeError(f"no se consiguio un puerto propio tras 5 intentos: {last}")

    def _arrancar(self, env_extra):
        tmp = self.tmp
        self.port = _free_port()
        for _ in range(60):                     # _free_port puede devolver siempre el mismo (rango fijo): se pide otro
            if self.port not in self._ocupados:
                break
            self.port = _free_port()
        env = {**os.environ, "DATA_DIR": tmp, "DB_PATH": self.db_path, "DATABASE_URL": "",
               "FIRMAS_BASE_URL": "", "BRIDGE_API_KEY": "", "PORT": str(self.port),
               "SV_SIN_DOTENV": "1",     # un servidor de prueba nunca lee el .env local (clave real de IA, usuarios, etc.)
               # las pruebas de huellas esperan los bytes tal como llegan; la compresion se prueba aparte (test_evidence_compresion)
               "EVIDENCE_COMPRESS": "0"}
        for k in ("AUTH_SECRET_KEY", "ALLOW_NO_AUTH", "ALLOW_NO_AUTH_LAN", "ENV"):
            env.pop(k, None)
        env.update(env_extra)
        self.log_path = os.path.join(tmp, f"server_{self.port}.log")
        self.log = open(self.log_path, "w", encoding="utf-8")
        self.proc = subprocess.Popen([sys.executable, "-u", str(SERVER_PY), str(self.port)],
                                     cwd=str(ROOT), env=env, stdout=self.log, stderr=subprocess.STDOUT)
        self.base = f"http://127.0.0.1:{self.port}"
        try:
            # listo = proceso vivo + /health 200 + tabla users en la base propia + un solo oyente en el puerto
            _arranque.esperar_listo(self.proc, self.base, self.port, self.db_path, self.log_path, timeout=45)
        except BaseException:
            self.stop()
            raise

    def output(self):
        self.log.flush()
        return Path(self.log_path).read_text(encoding="utf-8", errors="replace")

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=5)
        self.log.close()


@pytest.fixture()
def tmp():
    d = tempfile.mkdtemp(prefix="smart_validation_test_h123_")
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _db(path):
    con = sqlite3.connect(path, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def _guardar(srv, pid, system_info, base_rev=None, extra=None):
    snap = {"systemInfo": system_info, "tests": [], "groups": [], "protocols": []}
    snap.update(extra or {})
    body = {"snapshot": snap, "projectName": "Proyecto " + pid[:4]}
    if base_rev is not None:
        body["baseRev"] = base_rev
    r = requests.post(f"{srv.base}/api/projects/{pid}/snapshot", json=body, timeout=15)
    assert r.status_code == 200, r.text
    return r.json()


def _lista(srv):
    r = requests.get(f"{srv.base}/api/projects", timeout=10)
    assert r.status_code == 200, r.text
    return {p["id"]: p for p in r.json()["projects"]}


def _esperar_relleno(db_path, timeout=30):
    """El relleno de projects.code corre en un hilo despues de que el servidor escucha."""
    fin = time.time() + timeout
    while time.time() < fin:
        con = _db(db_path)
        try:
            pend = con.execute("SELECT COUNT(*) AS n FROM projects WHERE code IS NULL "
                               "AND snapshot_json IS NOT NULL").fetchone()["n"]
        finally:
            con.close()
        if pend == 0:
            return
        time.sleep(0.2)
    raise AssertionError("el relleno de code no termino")


def _code_db(srv, pid):
    con = _db(srv.db_path)
    try:
        return con.execute("SELECT code FROM projects WHERE id=?", (pid,)).fetchone()["code"]
    finally:
        con.close()


# ═════════════════════════ H1: codigo de proyecto ═════════════════════════

@pytest.fixture()
def dev(tmp):
    s = Srv(tmp, ALLOW_NO_AUTH="true")
    yield s
    s.stop()


def test_h1_snapshot_llena_code_y_la_api_lo_devuelve(dev):
    pid = str(uuid.uuid4())
    _guardar(dev, pid, {"codigoSistema": "  EMQC-001  "})
    assert _code_db(dev, pid) == "EMQC-001"
    assert _lista(dev)[pid]["code"] == "EMQC-001"
    r = requests.get(f"{dev.base}/api/projects/{pid}", timeout=10)
    assert r.json()["project"]["code"] == "EMQC-001"


def test_h1_snapshot_sin_codigo_no_pisa_el_existente(dev):
    pid = str(uuid.uuid4())
    rev = _guardar(dev, pid, {"codigoSistema": "EMQC-001"})["rev"]
    _guardar(dev, pid, {"nombreSistema": "x"}, base_rev=rev)
    assert _code_db(dev, pid) == "EMQC-001"          # clave ausente: se conserva


def test_h1_snapshot_actualiza_el_codigo(dev):
    pid = str(uuid.uuid4())
    rev = _guardar(dev, pid, {"codigoSistema": "A-1"})["rev"]
    _guardar(dev, pid, {"codigoSistema": "B-2"}, base_rev=rev)
    assert _lista(dev)[pid]["code"] == "B-2"


@pytest.mark.parametrize("valor", [123, ["X"], {"a": 1}, True, None])
def test_h1_valor_no_string_se_ignora(dev, valor):
    pid = str(uuid.uuid4())
    _guardar(dev, pid, {"codigoSistema": valor})
    assert _code_db(dev, pid) in (None, "")
    assert "code" not in _lista(dev)[pid]


@pytest.mark.parametrize("valor", ["AB\nCD", "AB\u202eCD", "AB\u200bCD", "X\u2066", "AB\tC"])
def test_h1_caracteres_de_control_o_formato_se_rechazan_sin_pisar(dev, valor):
    pid = str(uuid.uuid4())
    rev = _guardar(dev, pid, {"codigoSistema": "OK-1"})["rev"]
    _guardar(dev, pid, {"codigoSistema": valor}, base_rev=rev)
    assert _code_db(dev, pid) == "OK-1"                      # tratado como ausente: no pisa
    pid2 = str(uuid.uuid4())
    _guardar(dev, pid2, {"codigoSistema": valor})
    assert "code" not in _lista(dev)[pid2]


def test_h1_un_nul_se_quita_del_texto_en_vez_de_rechazar_el_cuerpo(dev):
    """El NUL no es contenido: el cuerpo se sanea al leerlo (queda "X") y el codigo resultante es valido. El resto de los
    caracteres de control sigue rechazandose (caso de arriba): solo el NUL cambio de politica."""
    pid = str(uuid.uuid4())
    rev = _guardar(dev, pid, {"codigoSistema": "OK-1"})["rev"]
    _guardar(dev, pid, {"codigoSistema": "\u0000X"}, base_rev=rev)
    assert _code_db(dev, pid) == "X"


def test_h1_acentos_y_enie_son_validos(dev):
    pid = str(uuid.uuid4())
    _guardar(dev, pid, {"codigoSistema": "SIS-\u00d1and\u00fa-\u00e1\u00e9"})
    assert _lista(dev)[pid]["code"] == "SIS-\u00d1and\u00fa-\u00e1\u00e9"


def test_h1_borrar_el_codigo_vacio_o_espacios_guarda_vacio(dev):
    for vacio in ("", "   "):
        pid = str(uuid.uuid4())
        rev = _guardar(dev, pid, {"codigoSistema": "A-1"})["rev"]
        _guardar(dev, pid, {"codigoSistema": vacio}, base_rev=rev)
        assert _code_db(dev, pid) == ""
        assert "code" not in _lista(dev)[pid]


def test_h1_delta_borrar_el_codigo_y_clave_ausente(dev):
    pid = str(uuid.uuid4())
    rev = _guardar(dev, pid, {"codigoSistema": "A-1", "nombreSistema": "n"})["rev"]
    r = requests.post(f"{dev.base}/api/projects/{pid}/snapshot/delta", timeout=15, json={
        "baseRev": rev, "changes": {"meta": {"systemInfo": {"codigoSistema": "  ", "nombreSistema": "n"}}}})
    assert r.status_code == 200, r.text
    assert _code_db(dev, pid) == ""
    pid2 = str(uuid.uuid4())
    rev2 = _guardar(dev, pid2, {"codigoSistema": "B-2", "nombreSistema": "n"})["rev"]
    r = requests.post(f"{dev.base}/api/projects/{pid2}/snapshot/delta", timeout=15, json={
        "baseRev": rev2, "changes": {"meta": {"systemInfo": {"nombreSistema": "n2"}}}})
    assert r.status_code == 200, r.text
    assert _code_db(dev, pid2) == "B-2"


def test_h1_longitud_maxima_64(dev):
    pid = str(uuid.uuid4())
    _guardar(dev, pid, {"codigoSistema": "Z" * 200})
    assert _code_db(dev, pid) == "Z" * 64


def test_h1_delta_actualiza_el_codigo(dev):
    pid = str(uuid.uuid4())
    rev = _guardar(dev, pid, {"codigoSistema": "A-1"})["rev"]
    r = requests.post(f"{dev.base}/api/projects/{pid}/snapshot/delta", timeout=15, json={
        "baseRev": rev, "changes": {"meta": {"systemInfo": {"codigoSistema": "D-9"}}}})
    assert r.status_code == 200, r.text
    assert _lista(dev)[pid]["code"] == "D-9"


def test_h1_delta_sin_codigo_no_pisa(dev):
    pid = str(uuid.uuid4())
    rev = _guardar(dev, pid, {"codigoSistema": "A-1"})["rev"]
    r = requests.post(f"{dev.base}/api/projects/{pid}/snapshot/delta", timeout=15, json={
        "baseRev": rev, "changes": {"meta": {"systemInfo": {"nombreSistema": "otro"}}}})
    assert r.status_code == 200, r.text
    assert _code_db(dev, pid) == "A-1"


def test_h1_migracion_idempotente_y_relleno(tmp):
    s = Srv(tmp, ALLOW_NO_AUTH="true")
    try:
        con = _db(s.db_path)
        cols = [r["name"] for r in con.execute("PRAGMA table_info(projects)")]
        assert cols.count("code") == 1
        now = time.time()
        filas = {
            "con-codigo": json.dumps({"systemInfo": {"codigoSistema": "EMQC-001"}}),
            "sin-codigo": json.dumps({"systemInfo": {"nombreSistema": "x"}}),
            "corrupto": "{esto no es json",
            "no-string": json.dumps({"systemInfo": {"codigoSistema": 5}}),
            "largo": json.dumps({"systemInfo": {"codigoSistema": "L" * 100}}),
            "otro-ok": json.dumps({"systemInfo": {"codigoSistema": "OK-2"}}),
        }
        for pid, snap in filas.items():
            con.execute("INSERT INTO projects (id, name, status, snapshot_json, created_at, updated_at) "
                        "VALUES (?,?,?,?,?,?)", (pid, pid, "in_progress", snap, now, now))
        con.execute("INSERT INTO projects (id, name, status, created_at, updated_at) VALUES "
                    "('sin-snapshot','s','in_progress',?,?)", (now, now))
        con.execute("UPDATE projects SET code=NULL")
        con.commit()
        con.close()
    finally:
        s.stop()

    s2 = Srv(tmp, ALLOW_NO_AUTH="true")   # segundo arranque sobre la misma base: rellena (en segundo plano) y no falla
    try:
        _esperar_relleno(s2.db_path)
        con = _db(s2.db_path)
        assert [r["name"] for r in con.execute("PRAGMA table_info(projects)")].count("code") == 1
        got = {r["id"]: r["code"] for r in con.execute("SELECT id, code FROM projects")}
        con.close()
        assert got["con-codigo"] == "EMQC-001"
        assert got["otro-ok"] == "OK-2"
        assert got["largo"] == "L" * 64
        assert got["sin-codigo"] == ""
        assert got["corrupto"] == ""
        assert got["no-string"] == ""
        assert got["sin-snapshot"] is None
        lista = _lista(s2)
        assert lista["con-codigo"]["code"] == "EMQC-001"
        for k in ("sin-codigo", "corrupto", "no-string", "sin-snapshot"):
            assert "code" not in lista[k]          # '' o NULL = ausente
        con = _db(s2.db_path)
        con.execute("UPDATE projects SET code='' WHERE id='otro-ok'")   # marcado: no se vuelve a leer
        con.commit()
        con.close()
    finally:
        s2.stop()

    s3 = Srv(tmp, ALLOW_NO_AUTH="true")
    try:
        time.sleep(1.5)
        con = _db(s3.db_path)
        assert con.execute("SELECT code FROM projects WHERE id='otro-ok'").fetchone()["code"] == ""
        con.close()
    finally:
        s3.stop()


# ═════════════════════════ H2: modo sin login ═════════════════════════

class _Handler:
    """Handler falso con cabeceras reales (email.message.Message: busqueda sin distinguir mayusculas)."""
    PORT = 11294

    def __init__(self, addr, headers=None, host="localhost:11294", origin=None):
        from email.message import Message
        self.client_address = (addr, 50000)
        self.headers = Message()
        if host is not None:
            self.headers["Host"] = host
        if origin is not None:
            self.headers["Origin"] = origin
        for k, v in (headers or {}).items():
            self.headers[k] = v
        self.server = type("S", (), {"server_port": self.PORT})()


@pytest.fixture()
def srvmod(monkeypatch):
    import server
    from sv import config   # los indicadores viven en sv.config: se parchean ahi (server los lee como config._X)
    monkeypatch.setattr(config, "_IS_PROD", False)
    monkeypatch.setattr(config, "_AUTH_SECRET", "")
    monkeypatch.delenv("ALLOW_NO_AUTH", raising=False)
    monkeypatch.delenv("ALLOW_NO_AUTH_LAN", raising=False)
    return server


@pytest.mark.parametrize("addr", ["127.0.0.1", "::1", "::ffff:127.0.0.1"])
def test_h2_loopback_obtiene_identidad_dev(srvmod, monkeypatch, addr):
    monkeypatch.setenv("ALLOW_NO_AUTH", "true")
    u = srvmod._check_auth(_Handler(addr))
    assert u == {"u": "dev", "d": "Desarrollador", "r": "admin", "__dev": True}


@pytest.mark.parametrize("addr", ["192.168.1.50", "10.0.0.7", "172.16.4.4", "8.8.8.8",
                                  "fe80::1", "::ffff:192.168.1.50", "", "basura"])
def test_h2_no_loopback_no_obtiene_identidad(srvmod, monkeypatch, addr):
    monkeypatch.setenv("ALLOW_NO_AUTH", "true")
    assert srvmod._check_auth(_Handler(addr)) == {}


def test_h2_sin_allow_no_auth_ni_loopback_obtiene_identidad(srvmod):
    assert srvmod._check_auth(_Handler("127.0.0.1")) == {}


def test_h2_loopback_con_cabeceras_de_proxy_no_entra(srvmod, monkeypatch):
    """Un tunel/proxy en la misma maquina aparece como loopback: si trae cabeceras de reenvio, no es local."""
    monkeypatch.setenv("ALLOW_NO_AUTH", "true")
    for h in ("X-Forwarded-For", "Forwarded", "CF-Connecting-IP", "X-Real-IP", "Via", "X-Forwarded-Proto",
              "X-Forwarded-Server", "True-Client-IP", "X-Forwarded-Host", "x-forwarded-for", "X-FORWARDED-FOR"):
        assert srvmod._check_auth(_Handler("127.0.0.1", {h: "203.0.113.9"})) == {}, h
    # cabecera presente pero vacia: tambien se trata como proxy (falla cerrado)
    assert srvmod._check_auth(_Handler("127.0.0.1", {"X-Forwarded-For": ""})) == {}


@pytest.mark.parametrize("host,ok", [
    ("localhost:11294", True), ("127.0.0.1:11294", True), ("[::1]:11294", True), ("LOCALHOST:11294", True),
    ("localhost", False), ("localhost:8080", False), ("evil.example", False), ("evil.example:11294", False),
    ("127.0.0.1.evil.example:11294", False), ("localhost:11294.evil", False), ("", False), (None, False)])
def test_h2_host_debe_ser_local_con_el_puerto_del_servidor(srvmod, monkeypatch, host, ok):
    monkeypatch.setenv("ALLOW_NO_AUTH", "true")
    assert bool(srvmod._check_auth(_Handler("127.0.0.1", host=host))) is ok


def test_h2_host_sin_puerto_vale_solo_si_el_servidor_escucha_en_80(srvmod, monkeypatch):
    monkeypatch.setenv("ALLOW_NO_AUTH", "true")
    monkeypatch.setattr(_Handler, "PORT", 80)
    assert srvmod._check_auth(_Handler("127.0.0.1", host="localhost"))
    assert not srvmod._check_auth(_Handler("127.0.0.1", host="localhost:11294"))


@pytest.mark.parametrize("origin,ok", [
    (None, True), ("http://localhost:11294", True), ("http://127.0.0.1:11294", True), ("http://[::1]:11294", True),
    ("null", False), ("http://evil.example", False), ("http://evil.example:11294", False),
    ("https://localhost:11294", False), ("http://localhost:8090", False), ("http://localhost", False),
    ("http://localhost:11294/", False), ("", False), ("http://localhost:11294.evil.example", False)])
def test_h2_origin_debe_ser_local_del_mismo_puerto(srvmod, monkeypatch, origin, ok):
    monkeypatch.setenv("ALLOW_NO_AUTH", "true")
    assert bool(srvmod._check_auth(_Handler("127.0.0.1", origin=origin))) is ok


def test_h2_lan_opt_in_no_exige_host_ni_origin(srvmod, monkeypatch):
    monkeypatch.setenv("ALLOW_NO_AUTH", "true")
    monkeypatch.setenv("ALLOW_NO_AUTH_LAN", "true")
    assert srvmod._check_auth(_Handler("192.168.1.50", host="192.168.1.9:11294", origin="http://evil.example"))


def test_h2_lan_opt_in_deja_entrar_a_la_red(srvmod, monkeypatch):
    monkeypatch.setenv("ALLOW_NO_AUTH", "true")
    monkeypatch.setenv("ALLOW_NO_AUTH_LAN", "true")
    assert srvmod._check_auth(_Handler("192.168.1.50"))["r"] == "admin"
    assert srvmod._check_auth(_Handler("127.0.0.1"))["r"] == "admin"


def test_h2_lan_solo_no_alcanza_sin_allow_no_auth(srvmod, monkeypatch):
    monkeypatch.setenv("ALLOW_NO_AUTH_LAN", "true")
    assert srvmod._check_auth(_Handler("192.168.1.50")) == {}
    assert srvmod._check_auth(_Handler("127.0.0.1")) == {}


def test_h2_produccion_ignora_ambas(srvmod, monkeypatch):
    from sv import config
    monkeypatch.setattr(config, "_IS_PROD", True)
    monkeypatch.setenv("ALLOW_NO_AUTH", "true")
    monkeypatch.setenv("ALLOW_NO_AUTH_LAN", "true")
    assert srvmod._check_auth(_Handler("127.0.0.1")) == {}
    assert srvmod._check_auth(_Handler("192.168.1.50")) == {}


def test_h2_modo_descrito(srvmod, monkeypatch):
    assert srvmod._no_auth_mode() == "off"
    monkeypatch.setenv("ALLOW_NO_AUTH", "true")
    assert srvmod._no_auth_mode() == "local"
    monkeypatch.setenv("ALLOW_NO_AUTH_LAN", "true")
    assert srvmod._no_auth_mode() == "lan"
    from sv import config
    monkeypatch.setattr(config, "_IS_PROD", True)
    assert srvmod._no_auth_mode() == "off"


def _ip_lan():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
        except OSError:
            return None
    return None if ip.startswith("127.") else ip


@pytest.mark.skipif(_ip_lan() is None, reason="la maquina no tiene IP de LAN")
def test_h2_pedido_real_por_la_ip_lan(tmp):
    ip = _ip_lan()
    s = Srv(tmp, ALLOW_NO_AUTH="true")
    try:
        assert requests.get(f"{s.base}/api/projects", timeout=10).status_code == 200      # loopback: dev
        lan = f"http://{ip}:{s.port}"
        for ruta in ("/api/projects", "/api/me", "/sync/info"):
            assert requests.get(lan + ruta, timeout=10).status_code in (401, 403), ruta
        r = requests.get(lan + "/", timeout=10, allow_redirects=False)
        assert r.status_code in (302, 401)
        r = requests.put(f"{lan}/api/projects/x1/documents/URS", json={"a": 1}, timeout=10)
        assert r.status_code == 401
        assert "SIN LOGIN" in s.output() and "solo para este equipo" in s.output()
    finally:
        s.stop()
    s = Srv(tmp, ALLOW_NO_AUTH="true", ALLOW_NO_AUTH_LAN="true")
    try:
        assert requests.get(f"http://{ip}:{s.port}/api/projects", timeout=10).status_code == 200
        assert "ADVERTENCIA" in s.output()
    finally:
        s.stop()


# ═════════════════════════ H3: DATA_DIR / DB_PATH ═════════════════════════

def test_h3_precedencia_db_path_sobre_data_dir():
    import db_adapter
    assert db_adapter._resolve_sqlite_path({"DB_PATH": "/a/b.db", "DATA_DIR": "/x"}) == "/a/b.db"


def test_h3_data_dir_sin_db_path():
    import db_adapter
    assert db_adapter._resolve_sqlite_path({"DATA_DIR": "/x"}) == os.path.join("/x", "smart_validation.db")


def test_h3_valores_vacios_cuentan_como_ausentes():
    import db_adapter
    por_defecto = db_adapter._resolve_sqlite_path({})
    assert db_adapter._resolve_sqlite_path({"DB_PATH": "  ", "DATA_DIR": ""}) == por_defecto
    assert db_adapter._resolve_sqlite_path({"DB_PATH": "", "DATA_DIR": "/x"}) == os.path.join("/x", "smart_validation.db")


def test_h3_por_defecto_es_la_carpeta_data_del_repo():
    import db_adapter
    esperado = os.path.normpath(os.path.join(str(ROOT), "..", "data", "smart_validation.db"))
    assert os.path.normpath(db_adapter._resolve_sqlite_path({})) == esperado


def test_h3_modulo_usa_data_dir_y_el_servidor_imprime_la_ruta(tmp):
    """Solo DATA_DIR definido: la base queda dentro de DATA_DIR (no en la carpeta por defecto)."""
    env = {**os.environ, "DATA_DIR": tmp, "DATABASE_URL": ""}
    env.pop("DB_PATH", None)
    out = subprocess.run([sys.executable, "-c", "import db_adapter;print(db_adapter.SQLITE_PATH)"],
                         cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=30).stdout.strip()
    assert os.path.normpath(out) == os.path.normpath(os.path.join(tmp, "smart_validation.db"))


# ═════════════ Estado de documentos en el sync de snapshot (normalizacion) ═════════════

def _estado_doc(srv, pid, tipo="URS"):
    con = _db(srv.db_path)
    try:
        r = con.execute("SELECT status FROM documents WHERE project_id=? AND doc_type=?", (pid, tipo)).fetchone()
        return r["status"] if r else None
    finally:
        con.close()


def _guardar_docs(srv, pid, docs, base_rev=None):
    return _guardar(srv, pid, {"codigoSistema": "S-1"}, base_rev=base_rev, extra={"packageDocs": docs})


@pytest.mark.parametrize("valor", ["approved", "for_review", "cualquiera", 7, {"x": 1}])
def test_estado_snapshot_valor_invalido_queda_draft(dev, valor):
    pid = str(uuid.uuid4())
    _guardar_docs(dev, pid, [{"type": "URS", "status": valor, "data": {}}])
    assert _estado_doc(dev, pid) == "draft"
    assert _lista(dev)[pid]["doc_status"]["URS"] == "draft"


def test_estado_snapshot_needs_revision_se_acepta(dev):
    pid = str(uuid.uuid4())
    _guardar_docs(dev, pid, [{"type": "URS", "status": "needs_revision", "data": {}}])
    assert _estado_doc(dev, pid) == "needs_revision"


def test_estado_snapshot_sin_status_conserva_el_del_servidor(dev):
    pid = str(uuid.uuid4())
    rev = _guardar_docs(dev, pid, [{"type": "URS", "status": "needs_revision", "data": {}}])["rev"]
    _guardar_docs(dev, pid, [{"type": "URS", "data": {"v": 2}}], base_rev=rev)
    assert _estado_doc(dev, pid) == "needs_revision"


def test_estado_snapshot_sin_status_en_doc_nuevo_es_draft(dev):
    pid = str(uuid.uuid4())
    _guardar_docs(dev, pid, [{"type": "URS", "data": {}}])
    assert _estado_doc(dev, pid) == "draft"


def test_estado_normalizador_unico(srvmod):
    assert srvmod._normalize_doc_status("draft") == "draft"
    assert srvmod._normalize_doc_status("needs_revision") == "needs_revision"
    for v in ("approved", "for_review", "", None, 3, ["draft"]):
        assert srvmod._normalize_doc_status(v) == "draft"
