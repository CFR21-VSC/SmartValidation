#!/usr/bin/env python3
"""Ensayo de SMART Validation contra PostgreSQL, por HTTP, con contenedores descartables.

Solo biblioteca estandar de Python + el cliente de Docker. No toca la base real ni Railway: todo con valores
ficticios, en una red propia (svtest-net), con la app publicada solo en 127.0.0.1:<PUERTO> (por defecto 11350).

Uso (desde la raiz del repositorio o desde SMART_Validation/):
    python SMART_Validation/tests/postgres/ensayo_postgres.py [--mantener] [--puerto 11350]

Construye la imagen svtest-app con el Dockerfile de la raiz, levanta svtest-pg (postgres:16-alpine con TLS,
porque db_adapter fuerza sslmode=require) y svtest-app, corre los 21 puntos y, salvo --mantener, borra
contenedores y red al terminar (deja la imagen). Sale con codigo 0 si todo paso. Ver README al pie de este archivo.
"""
import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid

RAIZ_REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
SERVER_PY = os.path.join(RAIZ_REPO, "SMART_Validation", "server.py")

RED, PG, APP, IMAGEN = "svtest-net", "svtest-pg", "svtest-app", "svtest-app:1"
PG_IMAGEN = "postgres:16-alpine"
PG_USER, PG_PASS, PG_DB = "svtest", "svtest-ficticia", "svtest"
AUTH_SECRET = "a" * 64
AUDIT_KEY = "b" * 64
CLAVE0 = "clave-prueba-123"
CLAVE1 = "clave-nueva-456"
USUARIOS = [("super-prueba", "admin"), ("admin-prueba", "admin"), ("analista-prueba", "analyst")]

PNG_1X1 = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
PNG_OTRA = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")

RESULTADOS = []      # (punto, nombre, estado, detalle)
HALLAZGOS = []       # textos para el informe
PUERTO = 11350


# ------------------------------------------------------------------ utilidades de Docker
def sh(args, check=True, entrada=None):
    r = subprocess.run(args, capture_output=True, text=True, input=entrada, encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(args[:4])}... fallo ({r.returncode}): {r.stderr.strip()[:400]}")
    return (r.stdout or "") + (r.stderr or "")


def psql(sql):
    """Filas como listas de texto (separador |)."""
    out = sh(["docker", "exec", PG, "psql", "-U", PG_USER, "-d", PG_DB, "-At", "-F", "|", "-c", sql])
    return [ln.split("|") for ln in out.splitlines() if ln.strip()]


def psql1(sql):
    filas = psql(sql)
    return filas[0][0] if filas else None


def hash_clave(clave, iters=1000):
    sal = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", clave.encode(), sal, iters)
    return f"pbkdf2_sha256${iters}${sal.hex()}${dk.hex()}"


def construir_imagen():
    sh(["docker", "build", "-q", "-t", IMAGEN, RAIZ_REPO])


def levantar_pg():
    sh(["docker", "network", "create", RED], check=False)
    guion = ("apk add --no-cache openssl >/dev/null 2>&1 || true; "
             "openssl req -new -x509 -days 2 -nodes -subj /CN=svtest-pg -out /tmp/s.crt -keyout /tmp/s.key && "
             "chown postgres /tmp/s.crt /tmp/s.key && chmod 600 /tmp/s.key && "
             "exec docker-entrypoint.sh postgres -c ssl=on -c ssl_cert_file=/tmp/s.crt -c ssl_key_file=/tmp/s.key")
    sh(["docker", "run", "-d", "--name", PG, "--network", RED, "-e", f"POSTGRES_USER={PG_USER}",
        "-e", f"POSTGRES_PASSWORD={PG_PASS}", "-e", f"POSTGRES_DB={PG_DB}", "--entrypoint", "sh", PG_IMAGEN, "-c", guion])
    fin = time.time() + 60
    while time.time() < fin:
        time.sleep(1.5)
        r = subprocess.run(["docker", "exec", PG, "psql", "-U", PG_USER, "-d", PG_DB, "-Atc", "show ssl"],
                           capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip() == "on":
            return
    raise RuntimeError("Postgres no levanto con TLS")


def env_app(extra=None, sqlite=False):
    h = hash_clave(CLAVE0)
    e = {"AUTH_SECRET_KEY": AUTH_SECRET, "AUDIT_HMAC_KEY": AUDIT_KEY, "SUPERADMIN_USERNAME": "super-prueba"}
    if sqlite:
        e.update({"DATABASE_URL": "", "DB_PATH": "/tmp/t.db"})
    else:
        e["DATABASE_URL"] = f"postgresql://{PG_USER}:{PG_PASS}@{PG}:5432/{PG_DB}"
    for i, (u, rol) in enumerate(USUARIOS, 1):
        e[f"USER{i}_NAME"], e[f"USER{i}_HASH"], e[f"USER{i}_ROLE"] = u, h, rol
    e.update(extra or {})
    return e


def levantar_app(sqlite=False, nombre=APP, extra=None):
    cmd = ["docker", "run", "-d", "--name", nombre, "--network", RED]
    if not sqlite:
        cmd += ["-p", f"127.0.0.1:{PUERTO}:8080"]
    for k, v in env_app(extra, sqlite).items():
        cmd += ["-e", f"{k}={v}"]
    sh(cmd + [IMAGEN])
    if not sqlite:
        esperar_salud()


def esperar_salud(tope=60):
    fin = time.time() + tope
    while time.time() < fin:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PUERTO}/health", timeout=2) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError("la app no respondio /health\n" + logs())


def reiniciar_app():
    marca = time.time()
    sh(["docker", "restart", "-t", "5", APP])
    esperar_salud()
    return marca


def logs(desde=None, nombre=APP):
    cmd = ["docker", "logs"] + (["--since", str(int(desde))] if desde else []) + [nombre]
    return sh(cmd, check=False)


PATRON_MALO = re.compile(r"Traceback|\[startup\]|\[DB\] Error|ADVERTENCIA|FATAL|psycopg2\.\w+Error|\bERROR\b|"
                         r"Exception|\[audit\]|\[AUDIT\] No se pudo", re.IGNORECASE)


def lineas_malas(texto):
    return [ln for ln in texto.splitlines() if PATRON_MALO.search(ln)]


def limpiar():
    for c in (APP, PG, "svtest-app-sqlite"):
        sh(["docker", "rm", "-f", "-v", c], check=False)
    sh(["docker", "network", "rm", RED], check=False)


# ------------------------------------------------------------------ cliente HTTP
# El servidor corta a 200 pedidos de API por minuto y por IP (429). Los puntos nuevos (11 en adelante) son muchos pedidos
# seguidos, asi que se espacian para no pasar de TOPE_PEDIDOS por ventana de un minuto. Los puntos 1 a 10 no se tocan.
RITMO = {"activo": False, "marcas": [], "lock": threading.Lock()}
TOPE_PEDIDOS = 150


def _ritmo():
    if not RITMO["activo"]:
        return
    while True:
        with RITMO["lock"]:
            ahora = time.time()
            RITMO["marcas"] = [t for t in RITMO["marcas"] if ahora - t < 60]
            if len(RITMO["marcas"]) < TOPE_PEDIDOS:
                RITMO["marcas"].append(ahora)
                return
            espera = 60 - (ahora - RITMO["marcas"][0]) + 0.2
        time.sleep(max(espera, 0.5))


class Cliente:
    def __init__(self, usuario):
        self.usuario = usuario
        self.token = None

    def llamar(self, metodo, ruta, cuerpo=None, token=True):
        _ritmo()
        datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
        h = {"Content-Type": "application/json"}
        if token and self.token:
            h["Cookie"] = "smart_token=" + self.token
        req = urllib.request.Request(f"http://127.0.0.1:{PUERTO}{ruta}", method=metodo, data=datos, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                estado, cab, crudo = r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            estado, cab, crudo = e.code, e.headers, e.read()
        try:
            js = json.loads(crudo.decode("utf-8"))
        except Exception:
            js = {"_crudo": crudo[:200].decode("utf-8", "replace")}
        if estado >= 500:
            HALLAZGOS.append(f"HTTP {estado} en {metodo} {ruta}: {str(js)[:200]}")
        return estado, js, cab


_LOGINS = []


def login(usuario, clave=CLAVE0):
    """El servidor limita a 5 intentos de login por minuto y por IP: se espera para no pasarse."""
    while True:
        ahora = time.time()
        _LOGINS[:] = [t for t in _LOGINS if ahora - t < 62]
        if len(_LOGINS) < 4:
            break
        time.sleep(3)
    _LOGINS.append(time.time())
    c = Cliente(usuario)
    estado, js, cab = c.llamar("POST", "/auth/login", {"username": usuario, "password": clave}, token=False)
    if estado == 200:
        m = re.search(r"smart_token=([^;]+)", cab.get("Set-Cookie") or "")
        c.token = m.group(1) if m else None
    return c, estado, js


# ------------------------------------------------------------------ registro de resultados
def anotar(punto, nombre, ok, detalle=""):
    RESULTADOS.append((punto, nombre, "PASA" if ok else "FALLA", detalle))
    print(f"  [{'PASA' if ok else 'FALLA'}] P{punto} {nombre}" + (f" -- {detalle}" if detalle else ""), flush=True)
    return ok


def audit_desde(n):
    return psql(f"SELECT id, action, COALESCE(project_id,''), COALESCE(username,'') FROM audit_events WHERE id>{n} ORDER BY id")


def ultimo_audit():
    return int(psql1("SELECT COALESCE(MAX(id),0) FROM audit_events") or 0)


# ------------------------------------------------------------------ puntos
def indices_esperados():
    """Nombres de indices que crea server.py (CREATE [UNIQUE] INDEX IF NOT EXISTS ...), leidos del codigo."""
    with open(SERVER_PY, encoding="utf-8") as f:
        return sorted(set(re.findall(r"CREATE\s+(?:UNIQUE\s+)?INDEX\s+IF\s+NOT\s+EXISTS\s+(\w+)\s+ON\b", f.read())))


def esquema_pg():
    cols = {}
    for t, c in psql("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema='public'"):
        cols.setdefault(t, set()).add(c)
    return cols


def esquema_sqlite():
    """Esquema que crea la misma imagen con SQLite (contenedor aparte, sin publicar puertos)."""
    nombre = "svtest-app-sqlite"
    levantar_app(sqlite=True, nombre=nombre)
    try:
        fin = time.time() + 60
        while time.time() < fin and "Usuarios registrados" not in logs(nombre=nombre):
            time.sleep(1)
        codigo = ("import sqlite3,json;c=sqlite3.connect('/tmp/t.db');"
                  "t=[r[0] for r in c.execute(\"select name from sqlite_master where type='table' and name not like 'sqlite_%'\")];"
                  "print(json.dumps({x:[r[1] for r in c.execute('pragma table_info(%s)'%x)] for x in t}))")
        out = sh(["docker", "exec", nombre, "python", "-c", codigo]).strip().splitlines()[-1]
        return {k: set(v) for k, v in json.loads(out).items()}
    finally:
        sh(["docker", "rm", "-f", "-v", nombre], check=False)


def punto1():
    print("== Punto 1: arranque en base vacia", flush=True)
    sh(["docker", "rm", "-f", "-v", APP], check=False)
    antes = psql1("SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")
    levantar_app()
    texto = logs()
    malas = lineas_malas(texto)
    tablas = esquema_pg()
    anotar(1, "base vacia antes del arranque", antes == "0", f"tablas previas: {antes}")
    anotar(1, "arranque sin errores ni trazas en el registro", not malas, "; ".join(malas[:3]))
    anotar(1, "el servidor informa PostgreSQL y usuarios", "PostgreSQL (DATABASE_URL)" in texto and "Usuarios registrados: 3" in texto)
    # db_adapter.executescript traga los errores de DDL: se compara con lo que crea SQLite
    sqlite = esquema_sqlite()
    faltan_t = sorted(set(sqlite) - set(tablas))
    faltan_c = {t: sorted(sqlite[t] - tablas.get(t, set())) for t in sqlite if t in tablas and sqlite[t] - tablas[t]}
    anotar(1, "mismas tablas y columnas que SQLite (el DDL que falla en PG se traga en silencio)",
           not faltan_t and not faltan_c, f"tablas que faltan: {faltan_t}; columnas que faltan: {faltan_c}")
    # Paso 1.1: las columnas nuevas de evidence_images tienen que existir de verdad en Postgres (el ALTER fallido se traga)
    nuevas = {"storage", "object_key", "mime", "width", "height", "created_at", "created_by", "updated_by",
               "recodificada_antes"}
    faltan_n = sorted(nuevas - tablas.get("evidence_images", set()))
    anotar(1, "evidence_images tiene las columnas del almacenamiento (storage, object_key, mime, ...)", not faltan_n,
           f"faltan: {faltan_n}")
    return tablas


def punto2(tablas_1):
    print("== Punto 2: reinicios (idempotencia) e indices", flush=True)
    esperados = indices_esperados()
    huella = lambda: (psql1("SELECT count(*) FROM users"), psql1("SELECT count(*) FROM env_user_applied"),
                      psql1("SELECT count(*) FROM audit_events"), psql1("SELECT count(*) FROM pg_indexes WHERE schemaname='public'"),
                      psql1("SELECT count(*) FROM information_schema.columns WHERE table_schema='public'"))
    base = huella()
    for n in (2, 3):
        marca = reiniciar_app()
        malas = lineas_malas(logs(desde=marca - 1))
        h = huella()
        anotar(2, f"arranque {n} sin errores ni trazas", not malas, "; ".join(malas[:3]))
        anotar(2, f"arranque {n} no duplica ni agrega filas/columnas/indices", h == base, f"antes {base} despues {h}")
    existentes = {r[0] for r in psql("SELECT indexname FROM pg_indexes WHERE schemaname='public'")}
    faltan = [i for i in esperados if i not in existentes]
    anotar(2, f"existen los {len(esperados)} indices que crea server.py", not faltan, f"faltan: {faltan}")
    unicos = {r[0] for r in psql("SELECT indexname FROM pg_indexes WHERE schemaname='public' AND indexdef LIKE 'CREATE UNIQUE%'")}
    anotar(2, "el indice unico idx_doc_proj_code es UNIQUE", "idx_doc_proj_code" in unicos)
    dups = psql1("SELECT count(*) FROM (SELECT username FROM users GROUP BY username HAVING count(*)>1) x")
    anotar(2, "sin usuarios duplicados", dups == "0")


def punto3():
    print("== Punto 3: recorrido basico", flush=True)
    sup, e1, _ = login("super-prueba")
    adm, e2, _ = login("admin-prueba")
    ana, e3, _ = login("analista-prueba")
    anotar(3, "login de los 3 usuarios", (e1, e2, e3) == (200, 200, 200) and all([sup.token, adm.token, ana.token]),
           f"{e1},{e2},{e3}")
    mal, em, _ = login("admin-prueba", "clave-equivocada")
    anotar(3, "login con clave incorrecta devuelve 401", em == 401, str(em))
    ctx = {"sup": sup, "adm": adm, "ana": ana}

    a0 = ultimo_audit()
    est, js, _ = adm.llamar("POST", "/api/projects", {"name": "Planilla de estabilidad", "system_name": "Planilla de estabilidad",
                                                      "cliente": "Cliente de prueba"})
    pid = js.get("id")
    anotar(3, "crear proyecto", est == 201 and pid, f"{est} {js}")
    ctx["pid"] = pid
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/members/candidatos")
    cands = js.get("candidatos") or []
    uid_ana = next((c["id"] for c in cands if c["displayName"].startswith("analista")), None)
    anotar(3, "candidatos a miembro incluyen al analista", est == 200 and uid_ana, f"{est} {js}")
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}")
    anotar(3, "antes del acceso el analista no ve el proyecto (404/403)", est in (403, 404), str(est))
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/members", {"user_id": uid_ana})
    anotar(3, "dar acceso al analista", est == 200 and js.get("ok"), f"{est} {js}")
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}")
    anotar(3, "con acceso el analista ve el proyecto", est == 200, str(est))

    # snapshot
    snap = {"systemInfo": {"nombreSistema": "Planilla de estabilidad"}, "groups": [], "protocols": [],
            "tests": [{"id": "PLA-001", "name": "Prueba de planilla"}, {"id": "PLA-002", "name": "Otra prueba"}],
            "projectData": {}}
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/snapshot")
    rev0 = js.get("rev") or 0
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/snapshot", {"snapshot": snap, "baseRev": rev0, "projectName": "Planilla de estabilidad"})
    anotar(3, "guardar proyecto (snapshot)", est == 200 and js.get("ok") and js.get("rev"), f"{est} {js}")
    rev1 = js.get("rev")
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/rev")
    anotar(3, "GET /rev devuelve la revision vigente", est == 200 and abs(float(js.get("rev", js.get("snapshot_rev", 0))) - float(rev1)) < 0.01 if est == 200 else False, f"{est} {js} (snapshot {rev1})")
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/snapshot")
    anotar(3, "leer el snapshot guardado", est == 200 and len(js.get("snapshot", {}).get("tests", [])) == 2, str(est))
    ctx["rev"] = js.get("rev")

    # documento
    doc = {"document": {"code": "URS-001", "title": "URS de prueba"}, "type": "URS", "requirements": []}
    est, js, _ = adm.llamar("PUT", f"/api/projects/{pid}/documents/URS", {"content": doc, "expectedRev": 0})
    anotar(3, "crear documento URS", est in (200, 201) and js.get("ok"), f"{est} {js}")
    rev_doc = js.get("rev")
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/documents/URS")
    anotar(3, "leer el documento", est == 200 and js.get("ok") is not False, f"{est} {str(js)[:150]}")
    doc["document"]["title"] = "URS de prueba (editado)"
    est, js, _ = adm.llamar("PUT", f"/api/projects/{pid}/documents/URS", {"content": doc, "expectedRev": rev_doc})
    anotar(3, "actualizar el documento con expectedRev", est == 200 and js.get("changed") is True, f"{est} {js}")
    est, js, _ = adm.llamar("PUT", f"/api/projects/{pid}/documents/URS", {"content": doc, "expectedRev": rev_doc})
    doc["document"]["title"] = "URS de prueba (otra version)"
    est, js, _ = adm.llamar("PUT", f"/api/projects/{pid}/documents/URS", {"content": doc, "expectedRev": rev_doc})
    anotar(3, "expectedRev viejo con contenido distinto: conflicto 409", est == 409, f"{est} {js.get('reason')}")

    # ejecucion
    cid = lambda t, u: f"{pid}_{t}_evidence_{u}"
    c1 = cid("PLA-001", "u1")
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/executions/PLA-001",
                            {"status": "Aprobado", "notes": "ok", "evidence_ids": [c1], "finalized": False})
    anotar(3, "guardar ejecucion", est == 200 and js.get("ok"), f"{est} {js}")
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}/executions")
    fila = next((e for e in js.get("executions", []) if e.get("test_id") == "PLA-001"), None) if est == 200 else None
    anotar(3, "leer ejecuciones", fila is not None, f"{est} {str(js)[:150]}")

    # evidencia (con la prueba abierta)
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/evidence/{c1}", {"data": PNG_1X1})
    anotar(3, "subir evidencia", est == 200 and js.get("ok"), f"{est} {js}")
    st = psql1(f"SELECT storage FROM evidence_images WHERE compound_id='{c1}'")
    anotar(3, "la evidencia nueva queda con storage='db' (columna nueva con su valor por defecto)", st == "db", f"storage={st}")
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/evidence/otro_proyecto_PLA-001_evidence_x1", {"data": PNG_1X1})
    sin = psql1("SELECT count(*) FROM evidence_images WHERE compound_id='otro_proyecto_PLA-001_evidence_x1'")
    anotar(3, "un id de evidencia sin el prefijo del proyecto se rechaza (403) y no se guarda", est == 403 and sin == "0",
           f"{est} filas {sin}")
    sha_a = psql1(f"SELECT sha256 FROM evidence_images WHERE compound_id='{c1}'")
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/evidence/{c1}", {"data": PNG_OTRA})
    sha_b = psql1(f"SELECT sha256 FROM evidence_images WHERE compound_id='{c1}'")
    anotar(3, "reemplazar evidencia", est == 200 and sha_a != sha_b, f"{est} sha {str(sha_a)[:8]} -> {str(sha_b)[:8]}")
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}/evidence/{c1}")
    anotar(3, "leer la evidencia", est == 200, str(est))
    est, js, _ = ana.llamar("DELETE", f"/api/projects/{pid}/evidence/{c1}")
    existe = psql1(f"SELECT count(*) FROM evidence_images WHERE compound_id='{c1}'")
    anotar(3, "borrar evidencia", est == 200 and existe == "0", f"{est} filas restantes {existe}")

    # finalizar y reabrir
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/executions/PLA-001",
                            {"status": "Aprobado", "notes": "ok", "evidence_ids": [], "finalized": True})
    fin = psql1(f"SELECT finalized FROM test_executions WHERE id='{pid}_PLA-001'")
    anotar(3, "finalizar la prueba", est == 200 and fin in ("1", "t", "true"), f"{est} finalized={fin}")
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/executions/PLA-001",
                            {"status": "Aprobado", "notes": "ok", "evidence_ids": [], "finalized": False})
    fin = psql1(f"SELECT finalized FROM test_executions WHERE id='{pid}_PLA-001'")
    anotar(3, "reabrir la prueba", est == 200 and fin in ("0", "f", "false"), f"{est} finalized={fin}")

    # exportar
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/export")
    anotar(3, "exportar proyecto", est == 200 and js.get("schemaVersion") == "2.0" and len(js.get("documents", [])) >= 1,
           f"{est} docs={len(js.get('documents', [])) if isinstance(js, dict) else '?'}")

    # auditoria
    acc = psql(f"SELECT action, count(*) FROM audit_events WHERE project_id='{pid}' GROUP BY action ORDER BY action")
    acc = {a: int(n) for a, n in acc}
    esperadas = ["project_create", "doc_create", "doc_update", "execution_save", "execution_finalize",
                 "execution_reopen", "evidence_upload", "evidence_delete", "project_export"]
    faltan = [a for a in esperadas if a not in acc]
    acceso = [a for a in acc if "acces" in a or "member" in a or "grant" in a]
    anotar(3, "cada accion dejo su evento en audit_events", not faltan and bool(acceso),
           f"faltan: {faltan}; acceso: {acceso}; todos: {acc}")
    ctx["acciones"] = acc
    return ctx


def punto4(ctx):
    print("== Punto 4: 20 guardados simultaneos desde la misma revision", flush=True)
    adm, pid = ctx["adm"], ctx["pid"]
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/snapshot")
    rev = js["rev"]
    base_snap = js["snapshot"]
    a0 = ultimo_audit()
    n = 20
    barrera = threading.Barrier(n)
    res = [None] * n

    def uno(i):
        s = json.loads(json.dumps(base_snap))
        s["marca"] = f"escritor-{i}"
        barrera.wait()
        try:
            e, j, _ = adm.llamar("POST", f"/api/projects/{pid}/snapshot", {"snapshot": s, "baseRev": rev})
            res[i] = (e, j)
        except Exception as ex:
            res[i] = (0, {"error": repr(ex)})

    hilos = [threading.Thread(target=uno, args=(i,)) for i in range(n)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    cuenta = {}
    for e, _ in res:
        cuenta[e] = cuenta.get(e, 0) + 1
    ganadores = [i for i, (e, _) in enumerate(res) if e == 200]
    conflictos = [i for i, (e, j) in enumerate(res) if e == 409 and j.get("conflict")]
    anotar(4, "exactamente un 200 y 19 conflictos 409, ningun 500 ni otro codigo", len(ganadores) == 1 and len(conflictos) == 19,
           f"codigos: {cuenta}; errores: {[j.get('error') for e, j in res if e == 0][:3]}")
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/snapshot")
    marca = js["snapshot"].get("marca")
    anotar(4, "el servidor conserva lo del unico ganador", len(ganadores) == 1 and marca == f"escritor-{ganadores[0]}",
           f"marca guardada: {marca}; ganador: {ganadores}")
    aud = psql1(f"SELECT count(*) FROM audit_events WHERE id>{a0} AND action='snapshot_conflict' AND project_id='{pid}'")
    anotar(4, "los 19 rechazos quedaron en audit_events (snapshot_conflict)", aud == "19", f"eventos: {aud}")
    # observacion extra: primera subida de un proyecto sin snapshot, tambien en carrera
    est, js, _ = adm.llamar("POST", "/api/projects", {"name": "Planilla sin snapshot"})
    pid2 = js["id"]
    barrera2 = threading.Barrier(10)
    res2 = [None] * 10

    def dos(i):
        barrera2.wait()
        e, j, _ = adm.llamar("POST", f"/api/projects/{pid2}/snapshot",
                             {"snapshot": {"systemInfo": {}, "tests": [], "groups": [], "protocols": [], "marca": i}, "baseRev": 0})
        res2[i] = e
    hs = [threading.Thread(target=dos, args=(i,)) for i in range(10)]
    [h.start() for h in hs]
    [h.join() for h in hs]
    c2 = {}
    for e in res2:
        c2[e] = c2.get(e, 0) + 1
    print(f"  [info] primera subida en carrera sobre proyecto sin snapshot (10 hilos): {c2}", flush=True)
    HALLAZGOS.append(f"INFO P4: 10 primeras subidas simultaneas sobre un proyecto sin snapshot dieron {c2}")
    ctx["primera_carrera"] = c2


def punto5():
    print("== Punto 5: cambio de contrasena desde la app y reinicio", flush=True)
    ana, e, _ = login("analista-prueba")
    est, js, _ = ana.llamar("POST", "/auth/change-credentials", {"current_password": CLAVE0, "new_password": CLAVE1})
    anotar(5, "cambiar la contrasena desde la app", est == 200 and js.get("ok"), f"{est} {js}")
    antes = psql1("SELECT password_hash FROM users WHERE username='analista-prueba'")
    fp_antes = psql1("SELECT hash_fp FROM env_user_applied WHERE username='analista-prueba'")
    marca = reiniciar_app()
    despues = psql1("SELECT password_hash FROM users WHERE username='analista-prueba'")
    fp_despues = psql1("SELECT hash_fp FROM env_user_applied WHERE username='analista-prueba'")
    anotar(5, "tras reiniciar el hash guardado no cambia", antes == despues and fp_antes == fp_despues)
    c, e_nueva, _ = login("analista-prueba", CLAVE1)
    c2, e_vieja, _ = login("analista-prueba", CLAVE0)
    anotar(5, "tras reiniciar vale la contrasena nueva y no la de la variable", e_nueva == 200 and e_vieja == 401, f"{e_nueva}/{e_vieja}")
    ev = psql1("SELECT count(*) FROM audit_events WHERE action='clave_desde_configuracion'")
    anotar(5, "no se registro 'clave_desde_configuracion' (no la piso la variable)", ev == "0", ev)
    anotar(5, "sin errores en el registro del reinicio", not lineas_malas(logs(desde=marca - 1)))


def punto6():
    print("== Punto 6: superadministrador unico", flush=True)
    antes = psql("SELECT username FROM users WHERE is_superadmin=1")
    sh(["docker", "exec", PG, "psql", "-U", PG_USER, "-d", PG_DB, "-c",
         "INSERT INTO users (id, username, display_name, role, is_active, is_superadmin, password_hash, created_at, updated_at) "
         f"VALUES ('00000000-0000-4000-8000-000000000099', 'segundo-super', 'Segundo de prueba', 'admin', 1, 1, 'x', {time.time()}, {time.time()})"])
    con = psql1("SELECT count(*) FROM users WHERE is_superadmin=1")
    anotar(6, "sembrada la segunda cuenta con la marca", con == "2", f"marcas antes del reinicio: {con} (inicial: {antes})")
    marca = reiniciar_app()
    quedan = [r[0] for r in psql("SELECT username FROM users WHERE is_superadmin=1")]
    anotar(6, "tras reiniciar queda una sola, la de SUPERADMIN_USERNAME", quedan == ["super-prueba"], str(quedan))
    ev = psql("SELECT username, detail FROM audit_events WHERE action='superadmin_unico'")
    anotar(6, "evento superadmin_unico registrado una vez", len(ev) == 1 and ev[0][0] == "sistema", str(ev))
    anotar(6, "mensaje de marca retirada en el registro", "marca retirada a 1 cuenta" in logs(desde=marca - 1))
    marca2 = reiniciar_app()
    ev2 = psql1("SELECT count(*) FROM audit_events WHERE action='superadmin_unico'")
    anotar(6, "otro reinicio no repite el evento", ev2 == "1", ev2)


def punto7(ctx):
    print("== Punto 7: evidencia en prueba finalizada", flush=True)
    ana, adm, pid = ctx["ana"], ctx["adm"], ctx["pid"]
    ana, e, _ = login("analista-prueba", CLAVE1)       # el reinicio no invalida la sesion, pero la anterior fue reemplazada
    # PLA-002 se finaliza como lo hace el navegador (en el snapshot y en la ejecucion); PLA-003 solo en la ejecucion
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/snapshot")
    snap, rev = js["snapshot"], js["rev"]
    cid = f"{pid}_PLA-002_evidence_z1"
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/evidence/{cid}", {"data": PNG_1X1})
    anotar(7, "con la prueba abierta se sube evidencia", est == 200, f"{est} {js}")
    for t in snap["tests"]:
        if t["id"] == "PLA-002":
            t["finalized"] = True
            t["evidences"] = [{"uid": "z1"}]
    est0, js0, _ = adm.llamar("POST", f"/api/projects/{pid}/snapshot", {"snapshot": snap, "baseRev": rev})
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/executions/PLA-002",
                            {"status": "Aprobado", "evidence_ids": [cid], "finalized": True})
    anotar(7, "se finaliza la prueba (snapshot y ejecucion)", est0 == 200 and est == 200, f"{est0}/{est}")
    sha0 = psql1(f"SELECT sha256 FROM evidence_images WHERE compound_id='{cid}'")
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/evidence/{cid}", {"data": PNG_OTRA})
    anotar(7, "reemplazar evidencia finalizada: 409 reason=finalizado", est == 409 and js.get("reason") == "finalizado", f"{est} {js}")
    est, js, _ = ana.llamar("DELETE", f"/api/projects/{pid}/evidence/{cid}")
    anotar(7, "borrar evidencia finalizada: 409 reason=finalizado", est == 409 and js.get("reason") == "finalizado", f"{est} {js}")
    est, js, _ = adm.llamar("DELETE", f"/api/projects/{pid}/evidence/{cid}")
    anotar(7, "tambien para el administrador", est == 409 and js.get("reason") == "finalizado", f"{est} {js}")
    sha1 = psql1(f"SELECT sha256 FROM evidence_images WHERE compound_id='{cid}'")
    anotar(7, "la imagen quedo intacta", sha0 == sha1 and sha1, f"{str(sha0)[:8]} {str(sha1)[:8]}")
    # prueba finalizada solo en test_executions (no esta en el snapshot)
    c3 = f"{pid}_PLA-003_evidence_y1"
    e1, _, _ = ana.llamar("POST", f"/api/projects/{pid}/evidence/{c3}", {"data": PNG_1X1})
    e2, _, _ = ana.llamar("POST", f"/api/projects/{pid}/executions/PLA-003", {"status": "Aprobado", "evidence_ids": [c3], "finalized": True})
    e3, j3, _ = ana.llamar("POST", f"/api/projects/{pid}/evidence/{c3}", {"data": PNG_OTRA})
    e4, j4, _ = ana.llamar("DELETE", f"/api/projects/{pid}/evidence/{c3}")
    anotar(7, "finalizada solo en ejecuciones: reemplazo y borrado 409 finalizado",
           (e1, e2, e3, e4) == (200, 200, 409, 409) and j3.get("reason") == j4.get("reason") == "finalizado", f"{e1},{e2},{e3},{e4}")
    # reabrir (snapshot + ejecucion) devuelve la posibilidad de borrar
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/snapshot")
    snap2 = js["snapshot"]
    for t in snap2["tests"]:
        if t["id"] == "PLA-002":
            t["finalized"] = False
    est0, _, _ = adm.llamar("POST", f"/api/projects/{pid}/snapshot", {"snapshot": snap2, "baseRev": js["rev"]})
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/executions/PLA-002",
                            {"status": "Aprobado", "evidence_ids": [cid], "finalized": False})
    est2, js2, _ = ana.llamar("DELETE", f"/api/projects/{pid}/evidence/{cid}")
    anotar(7, "reabierta la prueba, el borrado vuelve a andar", est0 == 200 and est == 200 and est2 == 200, f"{est0}/{est}/{est2}")


def _png_zlib(ancho, alto, nivel=1, azar=0):
    """PNG valido sin Pillow, con compresion floja a proposito (como la del canvas del navegador)."""
    import struct
    import zlib
    filas = b"".join(b"\x00" + bytes(((x * 3 + y + azar) % 251 for x in range(ancho * 3))) for y in range(alto))

    def trozo(tipo, datos):
        return struct.pack(">I", len(datos)) + tipo + datos + struct.pack(">I", zlib.crc32(tipo + datos) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + trozo(b"IHDR", struct.pack(">IIBBBBB", ancho, alto, 8, 2, 0, 0, 0))
            + trozo(b"IDAT", zlib.compress(filas, nivel)) + trozo(b"IEND", b""))


def llamar_bin(cliente, metodo, ruta, cuerpo=None, cab=None):
    """Pedido con cuerpo binario o sin cuerpo. Devuelve (estado, bytes, cabeceras)."""
    _ritmo()
    h = {"Cookie": "smart_token=" + cliente.token}
    h.update(cab or {})
    req = urllib.request.Request(f"http://127.0.0.1:{PUERTO}{ruta}", method=metodo, data=cuerpo, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


# Mide, dentro de la imagen de la app (que lleva Pillow), cuanto pesaba una captura recodificada (lo que guardaba el
# servidor antes del paso 1.2) frente a los bytes tal como llegan (lo que guarda ahora).
_MEDIR = r'''
import io, json, sys, base64, random
sys.path.insert(0, "/app/SMART_Validation") if __import__("os").path.isdir("/app/SMART_Validation") else None
import image_opt
from PIL import Image, ImageDraw
def captura(ancho, alto, semilla):
    random.seed(semilla)
    im = Image.new("RGB", (ancho, alto), (245, 247, 250))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, ancho, 48], fill=(11, 35, 65))
    for i in range(0, alto - 60, 28):
        d.rectangle([20, 70 + i, ancho - 20, 92 + i], outline=(200, 205, 215), fill=(255, 255, 255))
        d.text((30, 74 + i), "Fila %d  PLA-%03d  Aprobado  valor %0.3f" % (i, random.randint(1, 99), random.random() * 100), fill=(30, 30, 30))
    for _ in range(40):
        x, y = random.randint(0, ancho - 80), random.randint(60, alto - 30)
        d.ellipse([x, y, x + random.randint(10, 60), y + random.randint(10, 30)], fill=(random.randint(0, 255), random.randint(0, 255), random.randint(0, 255)))
    return im
def foto(ancho, alto, semilla):
    random.seed(semilla)
    base = Image.effect_noise((ancho, alto), 40).convert("RGB")
    return Image.blend(base, Image.linear_gradient("L").resize((ancho, alto)).convert("RGB"), 0.5)
filas = []
for nombre, im in (("captura de pantalla 1280x720", captura(1280, 720, 1)), ("captura de pantalla 1920x1080", captura(1920, 1080, 2)),
                   ("captura de pantalla 800x600", captura(800, 600, 3)), ("imagen con ruido (foto) 1024x768", foto(1024, 768, 4))):
    buf = io.BytesIO()
    im.save(buf, "PNG", compress_level=1)         # compresion floja, como canvas.toDataURL
    raw = buf.getvalue()
    uri = "data:image/png;base64," + base64.b64encode(raw).decode()
    ahora = image_opt.comprimir_sin_perdida(raw)
    filas.append({"nombre": nombre, "recibido": len(raw), "guardado_ahora": len(ahora["bytes"]), "ms": ahora["ms"]})
print(json.dumps(filas))
'''


def punto9(ctx):
    print("== Punto 9: evidencia en binario (pasos 1.2 y 1.3) y borrado de proyecto con evidencias", flush=True)
    sup, adm, ana = ctx["sup"], ctx["adm"], ctx["ana"]
    ana, e, _ = login("analista-prueba", CLAVE1)
    est, js, _ = adm.llamar("POST", "/api/projects", {"name": "Proyecto de evidencias", "system_name": "Planilla de estabilidad",
                                                      "cliente": "Cliente de prueba"})
    pid = js.get("id")
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/members/candidatos")
    uid_ana = next((c["id"] for c in (js.get("candidatos") or []) if c["displayName"].startswith("analista")), None)
    adm.llamar("POST", f"/api/projects/{pid}/members", {"user_id": uid_ana})
    cid = lambda u: f"{pid}_PLA-001_evidence_{u}"

    # Compresion unica sin perdida en el servidor (decision 6): el navegador sube tal cual y manda la huella de lo que envia;
    # el servidor verifica, comprime UNA vez (con Pillow, que la imagen lleva) y responde las dos huellas.
    pil = "PIL" in sh(["docker", "exec", APP, "python", "-c", "import PIL;print('PIL')"], check=False)
    b = _png_zlib(240, 160, nivel=1)
    esp = hashlib.sha256(b).hexdigest()
    uri = "data:image/png;base64," + base64.b64encode(b).decode()
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/evidence/{cid('j1')}", {"data": uri})
    guardada = js.get("sha256")
    anotar(9, "subida JSON de un PNG: 200 con las dos huellas (sha256_recibido = la enviada)",
           est == 200 and js.get("sha256_recibido") == esp and bool(guardada), f"{est} {js}")
    fila = psql(f"SELECT sha256, orig_sha256, size_bytes, mime, width, height, storage, created_by, recodificada_antes "
                f"FROM evidence_images WHERE compound_id='{cid('j1')}'")
    f = fila[0] if fila else []
    anotar(9, "Postgres: sha256 = lo guardado, orig_sha256 = lo recibido, tamano y tipo reales, marca de comprimida solo si hubo compresion",
           len(f) == 9 and f[0] == guardada and f[1] == esp and f[2] == str(js.get("size")) and f[4:6] == ["240", "160"]
           and f[6] == "db" and f[7] == "analista-prueba"
           and ((f[3] == "image/webp" or f[3] == "image/png") if pil else f[3] == "image/png")
           and (f[8] in ("0", "2") if pil else f[8] == "0"), f"Pillow en la imagen: {pil}; fila: {f}")
    est, js2, _ = ana.llamar("GET", f"/api/projects/{pid}/evidence/{cid('j1')}")
    anotar(9, "la ruta JSON devuelve los bytes guardados (su huella es sha256)", est == 200 and hashlib.sha256(
        base64.b64decode((js2.get("data") or "").split(",", 1)[-1])).hexdigest() == guardada, str(est))
    est, js3, _ = ana.llamar("POST", f"/api/projects/{pid}/evidence/{cid('mal')}",
                             {"data": "data:text/html;base64," + base64.b64encode(b"<html></html>").decode()})
    anotar(9, "un archivo que no es imagen da 415 y no se guarda", est == 415 and psql1(
        f"SELECT count(*) FROM evidence_images WHERE compound_id='{cid('mal')}'") == "0", f"{est} {js3.get('reason')}")

    # PUT binario confirmado con huella y GET binario con cache
    b2 = _png_zlib(200, 120, nivel=1, azar=5)
    h2 = hashlib.sha256(b2).hexdigest()
    est, crudo, cab = llamar_bin(ana, "PUT", f"/api/projects/{pid}/evidence/{cid('b1')}/file", b2, {"X-Content-SHA256": h2})
    r2 = json.loads(crudo) if crudo[:1] == b"{" else {}
    g2 = r2.get("sha256")
    anotar(9, "PUT binario con huella correcta: 201 y sha256_recibido = la enviada", est == 201 and r2.get("sha256_recibido") == h2 and bool(g2), f"{est} {crudo[:160]}")
    est, crudo, cab = llamar_bin(ana, "PUT", f"/api/projects/{pid}/evidence/{cid('b2')}/file", b2, {"X-Content-SHA256": "0" * 64})
    anotar(9, "PUT binario con huella equivocada: 422 y nada guardado", est == 422 and psql1(
        f"SELECT count(*) FROM evidence_images WHERE compound_id='{cid('b2')}'") == "0", f"{est}")
    est, crudo, cab = llamar_bin(ana, "PUT", f"/api/projects/{pid}/evidence/{cid('b1')}/file", b2, {"X-Content-SHA256": h2})
    anotar(9, "reenvio identico: 200, misma huella guardada, sin recomprimir ni duplicar", est == 200 and json.loads(crudo).get("sha256") == g2
           and psql1(f"SELECT count(*) FROM audit_events WHERE action='evidence_upload' AND project_id='{pid}' AND detail LIKE '%b1%'") == "1", f"{est}")
    est, crudo, cab = llamar_bin(ana, "GET", f"/api/projects/{pid}/evidence/{cid('b1')}/file?v={g2}")
    anotar(9, "GET binario: bytes con la huella guardada, tipo real y cache inmutable",
           est == 200 and hashlib.sha256(crudo).hexdigest() == g2 and cab.get("Content-Type") in ("image/png", "image/webp")
           and cab.get("Cache-Control") == "private, max-age=31536000, immutable" and cab.get("X-Content-SHA256") == g2
           and cab.get("Content-Encoding") is None, f"{est} {cab.get('Content-Type')} {cab.get('Cache-Control')}")
    guardados_b1 = crudo
    est, crudo, cab = llamar_bin(ana, "GET", f"/api/projects/{pid}/evidence/{cid('b1')}/file?v={g2}",
                                 cab={"If-None-Match": f'"{g2}"'})
    anotar(9, "GET binario con If-None-Match: 304 sin cuerpo", est == 304 and not crudo, str(est))
    if pil:
        # Compresion real, en la imagen de la app: lo guardado es mas chico, es WebP o PNG y tiene los MISMOS pixeles
        chequeo = (r"import sys,json,io,base64;from PIL import Image;d=json.load(sys.stdin);"
                   r"a=Image.open(io.BytesIO(base64.b64decode(d['a'])));a.load();b=Image.open(io.BytesIO(base64.b64decode(d['b'])));b.load();"
                   r"print('IGUALES' if a.size==b.size and a.convert('RGBA').tobytes()==b.convert('RGBA').tobytes() else 'DISTINTAS')")
        try:
            veredicto = sh(["docker", "exec", "-i", APP, "python", "-c", chequeo],
                           entrada=json.dumps({"a": base64.b64encode(b2).decode(), "b": base64.b64encode(guardados_b1).decode()})).strip()
        except Exception as exc:
            veredicto = "error: " + str(exc)[:120]
        anotar(9, "la captura se comprimio sin perdida: mas chica y con los mismos pixeles",
               g2 != h2 and len(guardados_b1) < len(b2) * 0.9 and veredicto.endswith("IGUALES"),
               f"recibido {len(b2)} B, guardado {len(guardados_b1)} B, {veredicto}")
        anotar(9, "la fila queda marcada como comprimida (2) y el reinicio no la toma por recodificada",
               psql1(f"SELECT recodificada_antes FROM evidence_images WHERE compound_id='{cid('b1')}'") == "2", "")
    b3 = _png_zlib(200, 120, nivel=1, azar=6)
    h3 = hashlib.sha256(b3).hexdigest()
    est, crudo, cab = llamar_bin(ana, "PUT", f"/api/projects/{pid}/evidence/{cid('b1')}/file", b3, {"X-Content-SHA256": h3})
    g3 = (json.loads(crudo).get("sha256") if est == 200 else None)
    anotar(9, "PUT que reemplaza: 200 y el evento guarda huella anterior y nueva (las guardadas)", est == 200 and bool(g3) and any(
        g2[:12] in (x[0] if x else "") and g3[:12] in (x[0] if x else "")
        for x in psql(f"SELECT detail FROM audit_events WHERE action='evidence_replace' AND project_id='{pid}'")),
        f"{est}")
    est, crudo, cab = llamar_bin(ana, "GET", f"/api/projects/{pid}/evidence/{cid('b1')}/file?v={g2}")
    anotar(9, "GET con la version vieja: 404 version_cambio", est == 404 and b"version_cambio" in crudo, f"{est}")
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}/evidence?index=1")
    ind = (js.get("index") or {}).get(cid("b1"), {})
    anotar(9, "el indice: sha256 = guardada, orig_sha256 = recibida, mas tipo y dimensiones",
           ind.get("sha256") == g3 and ind.get("mime") in ("image/png", "image/webp") and (ind.get("width"), ind.get("height")) == (200, 120)
           and (ind.get("orig_sha256") == h3 if g3 != h3 else "orig_sha256" not in ind), str(ind))
    est, js, _ = sup.llamar("GET", "/admin/evidence/storage-status")
    anotar(9, "storage-status muestra las recodificadas, las comprimidas y los contadores", est == 200 and "recodificadas_antes" in js
           and "comprimidas_sin_perdida" in js and js.get("pedidos_desde_arranque", {}).get("put_binario", 0) >= 2, f"{est} {str(js)[:200]}")

    # migracion en Postgres: una fila vieja con huellas distintas queda marcada al reiniciar y no se reescribe
    vieja = cid("vieja")
    sh(["docker", "exec", PG, "psql", "-U", PG_USER, "-d", PG_DB, "-c",
        f"INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256, orig_sha256) "
            f"VALUES ('{vieja}', '{pid}', 'data:image/webp;base64,UklGRg==', 20, 1, '{'a' * 64}', '{'b' * 64}')"])
    reiniciar_app()
    fila = psql(f"SELECT recodificada_antes, data, sha256, orig_sha256 FROM evidence_images WHERE compound_id='{vieja}'")
    anotar(9, "tras reiniciar, la fila recodificada antes queda marcada y sin reescribir", bool(fila) and fila[0][0] == "1"
           and fila[0][1] == "data:image/webp;base64,UklGRg==" and fila[0][2] == "a" * 64 and fila[0][3] == "b" * 64, str(fila))
    marcadas = psql1(f"SELECT count(*) FROM evidence_images WHERE project_id='{pid}' AND recodificada_antes=1")
    anotar(9, "las filas nuevas nunca quedan marcadas", marcadas == "1", f"marcadas en el proyecto: {marcadas}")

    # borrado completo del proyecto con sus evidencias
    sup, e, _ = login("super-prueba")
    antes = psql1(f"SELECT count(*) FROM evidence_images WHERE project_id='{pid}'")
    est, js, _ = sup.llamar("DELETE", f"/api/projects/{pid}")
    quedan = psql1(f"SELECT count(*) FROM evidence_images WHERE project_id='{pid}'")
    anotar(9, "borrar el proyecto elimina todas sus evidencias", est == 200 and int(antes) >= 3 and quedan == "0",
           f"{est} antes={antes} despues={quedan} {str(js)[:120]}")
    pr = psql1(f"SELECT count(*) FROM projects WHERE id='{pid}'")
    anotar(9, "y el proyecto ya no existe", pr == "0", f"filas de proyecto: {pr}")

    # cuanto crece el almacenamiento por dejar de recodificar (medido en la imagen de la app, que lleva Pillow)
    try:
        out = sh(["docker", "exec", "-i", APP, "python", "-"], entrada=_MEDIR).strip().splitlines()[-1]
        filas = json.loads(out)
        tabla = "; ".join(f"{x['nombre']}: recibido {x['recibido']} B, ahora se guarda {x['guardado_ahora']} B en {x['ms']} ms"
                          for x in filas)
        HALLAZGOS.append("MEDICION P9 (almacenamiento): " + tabla)
        anotar(9, "medicion de crecimiento de almacenamiento hecha", True, tabla[:200])
    except Exception as exc:
        anotar(9, "medicion de crecimiento de almacenamiento hecha", False, str(exc)[:200])


def punto10(ctx):
    print("== Punto 10: filas por nombre de columna (reporte de ejecuciones y Mapeo)", flush=True)
    adm = ctx["adm"]
    ana, e, _ = login("analista-prueba", CLAVE1)
    est, js, _ = adm.llamar("POST", "/api/projects", {"name": "Proyecto de reporte", "system_name": "Planilla de estabilidad",
                                                      "cliente": "Cliente de prueba"})
    pid = js.get("id")
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/members/candidatos")
    uid_ana = next((c["id"] for c in (js.get("candidatos") or []) if c["displayName"].startswith("analista")), None)
    adm.llamar("POST", f"/api/projects/{pid}/members", {"user_id": uid_ana})
    snap = {"systemInfo": {"nombreSistema": "Planilla de estabilidad"}, "groups": [], "protocols": [],
            "tests": [{"id": "REP-001", "name": "Prueba del reporte"}], "projectData": {}}
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/snapshot", {"snapshot": snap, "baseRev": 0, "projectName": "Proyecto de reporte"})
    anotar(10, "proyecto de reporte con una prueba", est == 200 and js.get("ok"), f"{est} {js}")
    # Un usuario con nombre visible distinto del usuario de acceso (se restituye al terminar)
    visible = "Persona Ficticia Uno"
    psql(f"UPDATE users SET display_name='{visible}' WHERE username='analista-prueba'")
    try:
        est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/executions/REP-001",
                                {"status": "Aprobado", "notes": "ok", "evidence_ids": [], "finalized": False})
        anotar(10, "el analista carga una ejecucion", est == 200 and js.get("ok"), f"{est} {js}")
        est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/execution-report")
        fila = next((x for x in js.get("ejecuciones", []) if x.get("test_id") == "REP-001"), None) if est == 200 else None
        anotar(10, "execution-report responde 200 (antes 500 en Postgres: la fila se leia por posicion)", est == 200 and js.get("ok"),
               f"{est} {str(js)[:150]}")
        anotar(10, "execution-report trae el nombre visible de quien ejecuto (no el usuario de acceso)",
               bool(fila) and fila.get("executed_by_name") == visible and fila.get("executed_by") == "analista-prueba",
               str(fila)[:200])
    finally:
        psql("UPDATE users SET display_name='analista-prueba' WHERE username='analista-prueba'")

    # Mapeo: crear, listar y leer un proyecto
    mid = "mapeo-prueba-1"
    est, js, _ = adm.llamar("POST", f"/api/mapeo/projects/{mid}", {"name": "Mapeo de prueba", "state": {"nodos": [1, 2, 3]}})
    anotar(10, "mapeo: crear un proyecto", est == 200 and js.get("ok"), f"{est} {js}")
    est, js, _ = adm.llamar("GET", "/api/mapeo/projects")
    esta = next((x for x in js.get("projects", []) if x.get("id") == mid), None) if est == 200 else None
    anotar(10, "mapeo: el listado trae el proyecto (antes 500 en Postgres)", est == 200 and bool(esta) and esta.get("name") == "Mapeo de prueba",
           f"{est} {str(js)[:150]}")
    est, js, _ = adm.llamar("GET", f"/api/mapeo/projects/{mid}")
    anotar(10, "mapeo: se lee el proyecto con su estado", est == 200 and (js.get("project") or {}).get("state") == {"nodos": [1, 2, 3]},
           f"{est} {str(js)[:150]}")
    adm.llamar("DELETE", f"/api/mapeo/projects/{mid}")


# ------------------------------------------------------------------ puntos 11 en adelante: rutas HTTP que antes no se ejercitaban
CLAVE_ANA = CLAVE0
SFX = uuid.uuid4().hex[:6]            # nombres propios de esta corrida (la base puede reutilizarse con --reusar)


def sesiones():
    sup, e1, _ = login("super-prueba")
    adm, e2, _ = login("admin-prueba")
    ana, e3, _ = login("analista-prueba", CLAVE_ANA)
    ok = (e1, e2, e3) == (200, 200, 200) and all([sup.token, adm.token, ana.token])
    anotar(11, "sesiones de los tres usuarios para los puntos 11 en adelante", ok, f"{e1},{e2},{e3}")
    return {"sup": sup, "adm": adm, "ana": ana}


def id_usuario(nombre):
    return psql1(f"SELECT id FROM users WHERE username='{nombre}'")


def snap_base(tests=None, protocols=None, groups=None):
    return {"systemInfo": {"nombreSistema": "Planilla de estabilidad"}, "groups": groups or [], "protocols": protocols or [],
            "tests": tests or [], "projectData": {}}


def proyecto_nuevo(c, nombre, snap=None, miembro=True):
    """Crea un proyecto (administrador), da acceso al analista y sube el snapshot. Devuelve (id, rev)."""
    adm = c["adm"]
    est, js, _ = adm.llamar("POST", "/api/projects", {"name": nombre, "system_name": "Planilla de estabilidad",
                                                      "cliente": "Cliente de prueba"})
    pid = js.get("id")
    if miembro:
        adm.llamar("POST", f"/api/projects/{pid}/members", {"user_id": id_usuario("analista-prueba")})
    rev = None
    if snap is not None:
        est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/snapshot", {"snapshot": snap, "baseRev": 0, "projectName": nombre})
        rev = js.get("rev")
    return pid, rev


def anonimo(metodo, ruta, cuerpo=None):
    return Cliente("anonimo").llamar(metodo, ruta, cuerpo, token=False)


def punto11(c):
    print("== Punto 11: lista de proyectos, ultimo proyecto y /api/me", flush=True)
    sup, adm, ana = c["sup"], c["adm"], c["ana"]
    est, js, _ = anonimo("GET", "/api/projects")
    anotar(11, "lista de proyectos sin sesion: 401", est == 401, str(est))
    pa, _ = proyecto_nuevo(c, f"Proyecto de lista A {SFX}", snap_base(tests=[{"id": "LST-001", "name": "Prueba de lista"}]))
    pb, _ = proyecto_nuevo(c, f"Proyecto de lista B {SFX}", miembro=False)
    est, js, _ = adm.llamar("PUT", f"/api/projects/{pa}/documents/URS",
                            {"content": {"document": {"code": "URS-LST-01", "title": "URS de lista"}, "type": "URS", "requirements": []},
                             "expectedRev": 0})
    cuenta = lambda pid: psql1("SELECT count(*) FROM project_access pa JOIN users u ON u.id=pa.user_id "
                               f"WHERE pa.project_id='{pid}' AND COALESCE(u.is_superadmin,0)=0")
    est, js, _ = adm.llamar("GET", "/api/projects")
    lista = {p["id"]: p for p in js.get("projects", [])} if est == 200 else {}
    xa, xb = lista.get(pa), lista.get(pb)
    anotar(11, "GET /api/projects (administrador): 200 con conteo de accesos y estado de documentos de cada proyecto",
           est == 200 and js.get("ok") and bool(xa) and bool(xb) and str(xa.get("access_count")) == cuenta(pa)
           and str(xb.get("access_count")) == cuenta(pb) and xa.get("doc_status", {}).get("URS") == "draft" and xb.get("doc_status") == {},
           f"{est} {str(xa)[:200]}")
    est, js, _ = ana.llamar("GET", "/api/projects")
    la = {p["id"]: p for p in js.get("projects", [])} if est == 200 else {}
    anotar(11, "el analista ve solo los proyectos donde es miembro y sin datos de administracion",
           est == 200 and pa in la and pb not in la and "doc_status" not in la.get(pa, {}) and "access_count" not in la.get(pa, {}),
           f"{est} {sorted(la)[:3]}")
    est, js, _ = sup.llamar("GET", "/api/projects")
    ls = {p["id"]: p for p in js.get("projects", [])} if est == 200 else {}
    anotar(11, "el superadministrador ve todos los proyectos, solo metadatos (sin logo)",
           est == 200 and pa in ls and pb in ls and "partner_logo" not in ls[pa] and "doc_status" not in ls[pa], f"{est}")
    # ultimo proyecto (upsert por usuario)
    est, js, _ = adm.llamar("POST", "/api/me/last-project", {"projectId": pa})
    anotar(11, "POST /api/me/last-project: 200", est == 200 and js.get("ok"), f"{est} {js}")
    est, js, _ = adm.llamar("GET", "/api/projects")
    m = {p["id"]: p.get("last_opened_by_me") for p in js.get("projects", [])}
    anotar(11, "la lista marca el ultimo proyecto abierto", m.get(pa) is True and not m.get(pb), str(m.get(pa)))
    est, js, _ = adm.llamar("POST", "/api/me/last-project", {"projectId": pb})
    filas = psql("SELECT project_id FROM user_last_project WHERE username='admin-prueba'")
    anotar(11, "volver a registrar reemplaza al anterior (una sola fila por usuario)", est == 200 and filas == [[pb]], f"{est} {filas}")
    est, js, _ = ana.llamar("POST", "/api/me/last-project", {"projectId": pb})
    anotar(11, "el analista no puede registrar como ultimo un proyecto ajeno (403/404)", est in (403, 404), str(est))
    est, js, _ = adm.llamar("POST", "/api/me/last-project", {})
    anotar(11, "sin projectId: 400", est == 400, str(est))
    est, js, _ = anonimo("POST", "/api/me/last-project", {"projectId": pa})
    anotar(11, "ultimo proyecto sin sesion: 401", est == 401, str(est))
    # /api/me
    est1, j1, _ = adm.llamar("GET", "/api/me")
    est2, j2, _ = sup.llamar("GET", "/api/me")
    est3, j3, _ = ana.llamar("GET", "/api/me")
    est4, _, _ = anonimo("GET", "/api/me")
    anotar(11, "GET /api/me devuelve usuario, rol e isSuperadmin de cada sesion",
           (est1, est2, est3, est4) == (200, 200, 200, 401) and j1.get("role") == "admin" and j1.get("isSuperadmin") is False
           and j2.get("isSuperadmin") is True and j3.get("role") == "analyst" and j3.get("username") == "analista-prueba",
           f"{est1},{est2},{est3},{est4}")
    c["pa"], c["pb"] = pa, pb


def punto12(c):
    print("== Punto 12: dictamenes de protocolo (confirmar, reconfirmar, leer)", flush=True)
    sup, adm, ana = c["sup"], c["adm"], c["ana"]
    pid, _ = proyecto_nuevo(c, f"Proyecto de dictamen {SFX}",
                            snap_base(protocols=[{"id": "PROT-1", "code": "PIQ"}], tests=[{"id": "DIC-001", "name": "Prueba"}]))
    cuerpo = {"valor": "CUMPLE", "propuesto": "CUMPLE", "comentario": "", "base": "abc123"}
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/dictamenes/PROT-1", cuerpo)
    anotar(12, "confirmar el dictamen: 200 con el resultado", est == 200 and js.get("ok") and js.get("confirmado", {}).get("valor") == "CUMPLE"
           and js["confirmado"].get("difiere") is False, f"{est} {js}")
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/dictamenes/PROT-1",
                            {"valor": "NO_CUMPLE", "propuesto": "CUMPLE", "comentario": "Se encontro una desviacion en la ejecucion.", "base": "def456"})
    anotar(12, "reconfirmar con otro valor (upsert): 200 y difiere", est == 200 and js.get("confirmado", {}).get("difiere") is True, f"{est} {js}")
    filas = psql(f"SELECT value, base FROM dictamen_confirmaciones WHERE project_id='{pid}' AND protocol_id='PROT-1'")
    anotar(12, "en Postgres queda una sola fila con el valor nuevo", filas == [["NO_CUMPLE", "def456"]], str(filas))
    eventos = psql1(f"SELECT count(*) FROM audit_events WHERE project_id='{pid}' AND action='dictamen_confirm'")
    anotar(12, "las dos confirmaciones quedaron en la auditoria", eventos == "2", str(eventos))
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/dictamenes")
    d = (js.get("dictamenes") or {}).get("PROT-1") if est == 200 else None
    anotar(12, "GET dictamenes devuelve valor, propuesto, comentario, base y quien confirmo (nombre visible)",
           bool(d) and d.get("valor") == "NO_CUMPLE" and d.get("propuesto") == "CUMPLE" and d.get("base") == "def456"
           and "desviacion" in d.get("comentario", "") and bool(d.get("porNombre")) and d.get("cuando"), f"{est} {str(js)[:200]}")
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}/dictamenes")
    anotar(12, "el analista miembro puede leer los dictamenes", est == 200 and "PROT-1" in (js.get("dictamenes") or {}), str(est))
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/dictamenes/PROT-1", cuerpo)
    anotar(12, "el analista no puede confirmar: 403", est == 403, f"{est} {js}")
    est, js, _ = sup.llamar("POST", f"/api/projects/{pid}/dictamenes/PROT-1", cuerpo)
    anotar(12, "el superadministrador no confirma dictamenes (403/404)", est in (403, 404), str(est))
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/dictamenes/NO-EXISTE", cuerpo)
    anotar(12, "protocolo que no esta en el proyecto: 404", est == 404 and js.get("reason") == "protocolo_no_encontrado", f"{est} {js}")
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/dictamenes/PROT-1", {"valor": "NO_CUMPLE", "propuesto": "CUMPLE", "base": "a1"})
    anotar(12, "dictamen distinto del propuesto sin comentario: 400", est == 400, f"{est} {js}")
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/dictamenes/PROT-1", {"valor": "TAL VEZ", "propuesto": "CUMPLE", "base": "a1"})
    anotar(12, "valor fuera de los cuatro validos: 400", est == 400, str(est))
    est, js, _ = anonimo("GET", f"/api/projects/{pid}/dictamenes")
    anotar(12, "leer dictamenes sin sesion: 401", est == 401, str(est))


def punto13(c):
    print("== Punto 13: /admin/users y registro de auditoria", flush=True)
    sup, adm, ana = c["sup"], c["adm"], c["ana"]
    pid = c["pa"]
    nom = f"nuevo-{SFX}"
    est, js, _ = sup.llamar("POST", "/admin/users", {"username": nom, "display_name": "Persona Ficticia Dos", "email": f"n{SFX}@ejemplo.test",
                                                      "role": "analyst", "password": "clave-nueva-789"})
    uid = js.get("id")
    anotar(13, "alta de usuario: 201 con id, usuario y rol", est == 201 and uid and js.get("role") == "analyst", f"{est} {js}")
    est, js, _ = sup.llamar("POST", "/admin/users", {"username": nom, "role": "analyst", "password": "clave-nueva-789"})
    anotar(13, "alta de un usuario repetido: 409 (la violacion de unicidad de Postgres se reconoce)", est == 409, f"{est} {js}")
    est1, _, _ = adm.llamar("POST", "/admin/users", {"username": f"x-{SFX}", "role": "analyst", "password": "clave-nueva-789"})
    est2, _, _ = ana.llamar("POST", "/admin/users", {"username": f"y-{SFX}", "role": "analyst", "password": "clave-nueva-789"})
    anotar(13, "solo el superadministrador da de alta: administrador y analista 403", (est1, est2) == (403, 403), f"{est1},{est2}")
    est, js, _ = sup.llamar("POST", "/admin/users", {"username": f"z-{SFX}", "role": "analyst", "password": "corta"})
    anotar(13, "contrasena corta: 400", est == 400, str(est))
    est, js, _ = sup.llamar("GET", "/admin/users")
    us = {u["username"]: u for u in js.get("users", [])} if est == 200 else {}
    anotar(13, "listado de usuarios: 200 y el nuevo figura con 0 proyectos", est == 200 and nom in us and int(us[nom]["project_count"]) == 0
           and us[nom]["role"] == "analyst", f"{est} {str(us.get(nom))[:150]}")
    est, js, _ = sup.llamar("GET", "/admin/users?role=analyst")
    anotar(13, "filtro por rol: solo analistas", est == 200 and js["users"] and all(u["role"] == "analyst" for u in js["users"]), f"{est}")
    est, js, _ = sup.llamar("GET", f"/admin/users/{uid}")
    anotar(13, "GET de un usuario: 200", est == 200 and js.get("ok") is not False, f"{est} {str(js)[:120]}")
    est, js, _ = sup.llamar("PATCH", f"/admin/users/{uid}", {"display_name": "Persona Ficticia Tres", "email": f"m{SFX}@ejemplo.test"})
    nombre = psql1(f"SELECT display_name FROM users WHERE id='{uid}'")
    anotar(13, "edicion de nombre y correo: 200 y queda guardada", est == 200 and nombre == "Persona Ficticia Tres", f"{est} {js} {nombre}")
    est, js, _ = sup.llamar("PATCH", f"/admin/users/{uid}", {"role": "superhombre"})
    anotar(13, "rol invalido: 400", est == 400, str(est))
    est, js, _ = sup.llamar("PATCH", f"/admin/users/{uid}", {})
    anotar(13, "edicion vacia: 400", est == 400, str(est))
    est, js, _ = ana.llamar("PATCH", f"/admin/users/{uid}", {"display_name": "Otro"})
    anotar(13, "el analista no edita usuarios: 403", est == 403, str(est))
    # acceso a un proyecto
    est, js, _ = sup.llamar("POST", f"/admin/users/{uid}/access", {"project_id": pid, "access_level": "read"})
    anotar(13, "dar acceso a un proyecto: 200", est == 200 and js.get("ok"), f"{est} {js}")
    est, js, _ = sup.llamar("POST", f"/admin/users/{uid}/access", {"project_id": pid, "access_level": "sign"})
    nivel = psql1(f"SELECT access_level FROM project_access WHERE user_id='{uid}' AND project_id='{pid}'")
    anotar(13, "repetir el acceso con otro nivel lo actualiza (upsert)", est == 200 and nivel == "sign", f"{est} {nivel}")
    est, js, _ = sup.llamar("GET", "/admin/users")
    n = next((u["project_count"] for u in js.get("users", []) if u["username"] == nom), None)
    anotar(13, "el listado cuenta 1 proyecto", str(n) == "1", str(n))
    est, js, _ = sup.llamar("POST", f"/admin/users/{uid}/access", {"project_id": pid, "access_level": "nada"})
    anotar(13, "nivel de acceso invalido: 400", est == 400, str(est))
    est, js, _ = ana.llamar("POST", f"/admin/users/{uid}/access", {"project_id": pid, "access_level": "read"})
    anotar(13, "el analista no da acceso (403/404)", est in (403, 404), str(est))
    est, js, _ = sup.llamar("DELETE", f"/admin/users/{uid}/access/{pid}")
    anotar(13, "quitar el acceso: 200 removed", est == 200 and js.get("removed") is True, f"{est} {js}")
    # contrasena, desbloqueo, desactivar, borrar
    est, js, _ = sup.llamar("POST", f"/admin/users/{uid}/password", {"password": "clave-otra-1234"})
    anotar(13, "cambio de contrasena por el superadministrador: 200", est == 200 and js.get("ok"), f"{est} {js}")
    est, js, _ = sup.llamar("POST", f"/admin/users/{uid}/password", {"password": "corta"})
    anotar(13, "contrasena nueva demasiado corta: 400", est == 400, str(est))
    nuevo, e_nuevo, _ = login(nom, "clave-otra-1234")
    anotar(13, "el usuario entra con la contrasena nueva", e_nuevo == 200 and bool(nuevo.token), str(e_nuevo))
    psql(f"UPDATE users SET failed_attempts=5, locked_until={time.time() + 900} WHERE id='{uid}'")
    est, js, _ = sup.llamar("POST", f"/admin/users/{uid}/unlock")
    fila = psql(f"SELECT failed_attempts, COALESCE(locked_until::text,'') FROM users WHERE id='{uid}'")
    anotar(13, "desbloqueo: 200 y la cuenta queda sin intentos ni bloqueo", est == 200 and fila == [["0", ""]], f"{est} {fila}")
    cid_ = sup.llamar("POST", "/admin/users", {"username": f"cli-{SFX}", "display_name": "Cliente Ficticio", "role": "client", "pin": "123456"})
    est, js, _ = sup.llamar("POST", f"/admin/users/{cid_[1].get('id')}/pin", {"pin": "654321"})
    anotar(13, "alta de cliente con PIN y reseteo de PIN por el superadministrador: 201 y 200", cid_[0] == 201 and est == 200, f"{cid_[0]} {est} {js}")
    est, js, _ = sup.llamar("POST", f"/admin/users/{uid}/pin", {"pin": "654321"})
    anotar(13, "PIN a un usuario que no es cliente: 400", est == 400, str(est))
    est, js, _ = sup.llamar("PATCH", f"/admin/users/{uid}", {"is_active": False})
    act = psql1(f"SELECT is_active FROM users WHERE id='{uid}'")
    anotar(13, "desactivar: 200 y queda inactivo", est == 200 and act in ("0", "f"), f"{est} {act}")
    otro, e_otro, _ = login(nom, "clave-otra-1234")
    anotar(13, "un usuario desactivado ya no entra (401/403)", e_otro in (401, 403), str(e_otro))
    est, js, _ = sup.llamar("DELETE", f"/admin/users/{uid}")
    quedan = psql1(f"SELECT count(*) FROM users WHERE id='{uid}'")
    anotar(13, "borrar el usuario: 200 y ya no existe", est == 200 and quedan == "0", f"{est} {quedan}")
    est, js, _ = sup.llamar("DELETE", f"/admin/users/{id_usuario('super-prueba')}")
    anotar(13, "no se puede borrar a uno mismo: 400", est == 400, f"{est} {js}")
    est, js, _ = ana.llamar("DELETE", f"/admin/users/{cid_[1].get('id')}")
    anotar(13, "el analista no borra usuarios: 403", est == 403, str(est))
    sup.llamar("DELETE", f"/admin/users/{cid_[1].get('id')}")
    acc = {a for (a,) in psql(f"SELECT DISTINCT action FROM audit_events WHERE action LIKE 'admin\\_%' AND created_at > {time.time() - 600}")}
    esp = {"admin_user_create", "admin_user_update", "admin_access_grant", "admin_access_revoke", "admin_set_password",
           "admin_user_unlock", "admin_pin_reset", "admin_user_delete"}
    anotar(13, "cada operacion de administracion dejo su evento", esp <= acc, f"faltan: {sorted(esp - acc)}")

    # registro de auditoria
    est, js, _ = sup.llamar("GET", "/admin/audit-events?limit=5&offset=0")
    total = js.get("total") if est == 200 else None
    anotar(13, "audit-events: 200, total numerico y la pagina trae 5 eventos con sus campos",
           est == 200 and isinstance(total, int) and total >= 5 and len(js["eventos"]) == 5
           and {"id", "project_id", "username", "action", "detail", "created_at"} <= set(js["eventos"][0]), f"{est} {str(js)[:150]}")
    ids1 = [e["id"] for e in js.get("eventos", [])]
    est, js2, _ = sup.llamar("GET", "/admin/audit-events?limit=5&offset=5")
    ids2 = [e["id"] for e in js2.get("eventos", [])]
    anotar(13, "paginado: la segunda pagina es otra y mantiene el orden descendente",
           est == 200 and len(ids2) == 5 and not set(ids1) & set(ids2) and ids1 == sorted(ids1, reverse=True) and max(ids2) < min(ids1),
           f"{ids1} {ids2}")
    est, js, _ = sup.llamar("GET", "/admin/audit-events?usuario=Admin-Prueba&limit=200")
    esperado = psql1("SELECT count(*) FROM audit_events WHERE LOWER(username)='admin-prueba'")
    anotar(13, "filtro por usuario (sin distinguir mayusculas): todos del usuario y el total coincide con la base",
           est == 200 and str(js.get("total")) == esperado and js["eventos"] and all(e["username"] == "admin-prueba" for e in js["eventos"]),
           f"{est} total={js.get('total')} base={esperado}")
    est, js, _ = sup.llamar("GET", "/admin/audit-events?accion=project_&limit=200")
    esperado = psql1("SELECT count(*) FROM audit_events WHERE action LIKE 'project\\_%'")
    anotar(13, "filtro por accion (prefijo, con '_' escapado): total coincide con la base",
           est == 200 and str(js.get("total")) == esperado and all(e["action"].startswith("project_") for e in js["eventos"]),
           f"{est} total={js.get('total')} base={esperado}")
    est, js, _ = sup.llamar("GET", f"/admin/audit-events?project_id={pid}&limit=200")
    esperado = psql1(f"SELECT count(*) FROM audit_events WHERE project_id='{pid}'")
    anotar(13, "filtro por proyecto: total coincide con la base", est == 200 and str(js.get("total")) == esperado, f"{est} {js.get('total')} {esperado}")
    est, js, _ = sup.llamar("GET", "/admin/audit-events?desde=2020-01-01&hasta=2099-12-31")
    est0, js0, _ = sup.llamar("GET", "/admin/audit-events?hasta=2020-01-01")
    est1, js1, _ = sup.llamar("GET", f"/admin/audit-events?desde={time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() + 3600))}")
    anotar(13, "filtros de fecha: todo en el rango amplio, nada antes de 2020 ni en el futuro",
           est == 200 and est0 == 200 and est1 == 200 and js.get("total", 0) >= 5 and js0.get("total") == 0 and js1.get("total") == 0,
           f"{js.get('total')} {js0.get('total')} {js1.get('total')}")
    e1, _, _ = sup.llamar("GET", "/admin/audit-events?limit=abc")
    e2, _, _ = sup.llamar("GET", "/admin/audit-events?desde=ayer")
    e3, _, _ = sup.llamar("GET", "/admin/audit-events?desde=2030-01-01&hasta=2020-01-01")
    anotar(13, "parametros invalidos (limit, fecha, rango al reves): 400", (e1, e2, e3) == (400, 400, 400), f"{e1},{e2},{e3}")
    est, crudo, cab = llamar_bin(sup, "GET", "/admin/audit-events/export?accion=admin_user")
    texto = crudo.decode("utf-8-sig", "replace") if est == 200 else ""
    lineas = [ln for ln in texto.splitlines() if ln.strip()]
    anotar(13, "export CSV: 200, tipo text/csv y encabezado con una fila por evento",
           est == 200 and (cab.get("Content-Type") or "").startswith("text/csv") and lineas and lineas[0].startswith("id,fecha_hora_utc")
           and len(lineas) - 1 == int(psql1("SELECT count(*) FROM audit_events WHERE action LIKE 'admin" + chr(92) + "_user%'")),
           f"{est} {cab.get('Content-Type')} filas={len(lineas) - 1}")
    estado_adm, jadm, _ = adm.llamar("GET", "/admin/audit-events?limit=200")
    visibles = {e["username"] for e in jadm.get("eventos", [])} if estado_adm == 200 else set()
    anotar(13, "el administrador ve solo su parte del registro (sin eventos del superadministrador)",
           estado_adm == 200 and "super-prueba" not in visibles, f"{estado_adm} {sorted(visibles)}")
    e1, _, _ = ana.llamar("GET", "/admin/audit-events")
    e2, _, _ = ana.llamar("GET", "/admin/audit-events/export")
    e3, _, _ = anonimo("GET", "/admin/audit-events")
    anotar(13, "el analista no ve la auditoria (403) y sin sesion 401", (e1, e2, e3) == (403, 403, 401), f"{e1},{e2},{e3}")


def punto14(c):
    print("== Punto 14: snapshot/delta", flush=True)
    adm, ana = c["adm"], c["ana"]
    snap = snap_base(groups=[{"id": "g1", "name": "Carpeta", "finalized": False}],
                     tests=[{"id": "t1", "name": "uno", "groupId": "g1", "finalized": False},
                            {"id": "t2", "name": "dos", "finalized": False}])
    pid, rev0 = proyecto_nuevo(c, f"Proyecto de delta {SFX}", snap)
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/snapshot/delta",
                            {"baseRev": rev0, "changes": {"tests": {"upsert": [{"id": "t1", "name": "uno editado", "groupId": "g1", "finalized": False}]}}})
    rev1 = js.get("rev")
    anotar(14, "cambio valido: 200 con rev nueva, sin conflictos y con serverChanges",
           est == 200 and js.get("ok") and rev1 and rev1 > rev0 and js.get("conflicts") == [] and "serverChanges" in js, f"{est} {str(js)[:200]}")
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/snapshot")
    nombres = {t["id"]: t["name"] for t in js.get("snapshot", {}).get("tests", [])}
    anotar(14, "el snapshot guardado trae el cambio y conserva lo demas", nombres == {"t1": "uno editado", "t2": "dos"}, str(nombres))
    ev = psql1(f"SELECT count(*) FROM audit_events WHERE project_id='{pid}' AND action='snapshot_delta'")
    anotar(14, "el delta quedo en la auditoria", ev == "1", ev)
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/snapshot/delta",
                            {"baseRev": rev0, "changes": {"tests": {"upsert": [{"id": "t2", "name": "dos editado", "finalized": False}]}}})
    anotar(14, "base vieja sobre un elemento que nadie toco: se aplica (200, sin conflictos)", est == 200 and js.get("conflicts") == [], f"{est} {str(js)[:150]}")
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/snapshot/delta",
                            {"baseRev": rev0, "changes": {"tests": {"upsert": [{"id": "t1", "name": "pisando", "groupId": "g1", "finalized": False}]}}})
    anotar(14, "base vieja sobre un elemento que otra sesion cambio: conflicto informado y no se pisa",
           est == 200 and any(x.get("id") == "t1" for x in js.get("conflicts", [])), f"{est} {str(js)[:150]}")
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/snapshot/delta", {"baseRev": 0, "changes": {"tests": {"upsert": []}}})
    anotar(14, "sin revision base: 409 needFull (hace falta guardado completo)", est == 409 and js.get("needFull") is True, f"{est} {js}")
    pid_vacio, _ = proyecto_nuevo(c, f"Proyecto sin snapshot {SFX}")
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid_vacio}/snapshot/delta", {"baseRev": 123.0, "changes": {"tests": {"upsert": []}}})
    anotar(14, "proyecto sin snapshot guardado: 409 needFull", est == 409 and js.get("needFull") is True, f"{est} {js}")
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/rev")
    rev_vigente = js.get("rev") or js.get("snapshot_rev")
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/snapshot/delta",
                            {"baseRev": rev_vigente, "changes": {"groups": {"upsert": [{"id": "g1", "name": "Carpeta", "finalized": True}]}}})
    anotar(14, "finalizar una carpeta con una prueba sin finalizar: 422 con la violacion", est == 422 and js.get("violations"), f"{est} {js}")
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/snapshot/delta", {"baseRev": rev_vigente})
    anotar(14, "sin 'changes': 400", est == 400, str(est))
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/snapshot/delta", {"changes": {}})
    anotar(14, "sin 'baseRev': 400", est == 400, str(est))
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/snapshot/delta",
                            {"baseRev": rev_vigente, "changes": {"tests": {"upsert": [{"id": "t2", "name": "dos por el analista", "finalized": False}]},
                                                                 "meta": {"systemInfo": {"nombreSistema": "Cambiado"}}}})
    anotar(14, "el analista cambia pruebas y lo de proyecto se ignora (lista 'ignorado')", est == 200 and isinstance(js.get("ignorado"), list), f"{est} {str(js)[:200]}")
    pajeno, _ = proyecto_nuevo(c, f"Proyecto ajeno {SFX}", snap_base(tests=[{"id": "t9", "name": "x"}]), miembro=False)
    est, js, _ = ana.llamar("POST", f"/api/projects/{pajeno}/snapshot/delta", {"baseRev": 1, "changes": {}})
    anotar(14, "el analista sin acceso al proyecto: 403/404", est in (403, 404), str(est))
    est, js, _ = anonimo("POST", f"/api/projects/{pid}/snapshot/delta", {"baseRev": 1, "changes": {}})
    anotar(14, "sin sesion: 401", est == 401, str(est))


def punto15(c):
    print("== Punto 15: exportar e importar un proyecto (ida y vuelta)", flush=True)
    adm, ana, sup = c["adm"], c["ana"], c["sup"]
    pid, _ = proyecto_nuevo(c, f"Proyecto de exportacion {SFX}", snap_base(tests=[{"id": "EXP-001", "name": "Prueba"}]))
    docs = {"URS": {"document": {"code": "URS-EXP-01", "title": "URS exportada"}, "type": "URS", "requirements": [{"id": "URS-001", "text": "Requisito"}]},
            "RA": {"document": {"code": "RA-EXP-01", "title": "RA exportada"}, "type": "RA", "risks": []}}
    for t, d in docs.items():
        adm.llamar("PUT", f"/api/projects/{pid}/documents/{t}", {"content": d, "expectedRev": 0})
    est, bundle, cab = adm.llamar("GET", f"/api/projects/{pid}/export")
    anotar(15, "exportar: 200, schemaVersion 2.0, nombre y los dos documentos con su contenido",
           est == 200 and bundle.get("schemaVersion") == "2.0" and bundle["project"]["name"].startswith("Proyecto de exportacion")
           and sorted(d["docType"] for d in bundle["documents"]) == ["RA", "URS"]
           and all(d["content"] for d in bundle["documents"]) and "attachment" in (cab.get("Content-Disposition") or ""), f"{est} {str(bundle)[:200]}")
    est, js, _ = adm.llamar("POST", "/api/projects/import", bundle)
    nuevo = js.get("project_id")
    anotar(15, "importar el mismo paquete: 201 con proyecto nuevo y 2 documentos, ninguno omitido",
           est == 201 and nuevo and nuevo != pid and js.get("doc_count") == 2 and js.get("skipped") == [], f"{est} {str(js)[:200]}")
    est, b2, _ = adm.llamar("GET", f"/api/projects/{nuevo}/export")
    por_tipo = lambda b: {d["docType"]: (d["code"], d["content"]) for d in b.get("documents", [])}
    anotar(15, "ida y vuelta: el proyecto importado exporta los mismos codigos y contenidos", est == 200 and por_tipo(b2) == por_tipo(bundle),
           f"{est} {sorted(por_tipo(b2))}")
    ev = psql1(f"SELECT count(*) FROM audit_events WHERE project_id='{nuevo}' AND action='project_import'")
    anotar(15, "la importacion quedo en la auditoria y el importador tiene acceso", ev == "1" and psql1(
        f"SELECT count(*) FROM project_access pa JOIN users u ON u.id=pa.user_id WHERE pa.project_id='{nuevo}' AND u.username='admin-prueba'") == "1", ev)
    malo = json.loads(json.dumps(bundle))
    malo["documents"].append({"docType": "!!", "content": {}})
    malo["documents"].append("no soy un documento")
    est, js, _ = adm.llamar("POST", "/api/projects/import", malo)
    anotar(15, "documentos mal formados se informan en 'skipped' (no se pierden en silencio)",
           est == 201 and js.get("doc_count") == 2 and len(js.get("skipped", [])) == 2, f"{est} {str(js)[:200]}")
    est, js, _ = adm.llamar("POST", "/api/projects/import", {"schemaVersion": "9.9", "project": {"name": "x"}})
    anotar(15, "schemaVersion no soportado: 400", est == 400, str(est))
    est, js, _ = adm.llamar("POST", "/api/projects/import", {"schemaVersion": "2.0", "project": {}})
    anotar(15, "sin nombre de proyecto: 400", est == 400, str(est))
    est, js, _ = ana.llamar("POST", "/api/projects/import", bundle)
    anotar(15, "el analista no importa: 403", est == 403, str(est))
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}/export")
    anotar(15, "el analista no exporta: 403", est == 403, str(est))
    est, js, _ = sup.llamar("GET", f"/api/projects/{pid}/export")
    anotar(15, "el superadministrador no exporta proyectos (403/404)", est in (403, 404), str(est))


def punto16(c):
    print("== Punto 16: captura movil (sesion, foto, pendientes, incorporar y descartar)", flush=True)
    sup, adm, ana = c["sup"], c["adm"], c["ana"]
    pid, _ = proyecto_nuevo(c, f"Proyecto de captura {SFX}", snap_base(tests=[{"id": "PLA-001", "name": "Prueba uno"}, {"id": "PLA-002", "name": "Prueba dos"}]))
    sesion = {"tests": [{"id": "PLA-001", "name": "Prueba uno"}, {"id": "PLA-002", "name": "Prueba dos"}], "groups": [], "protocols": []}
    est, js, _ = ana.llamar("POST", "/sync/session", {"session_data": sesion, "project_id": pid})
    tok = js.get("token")
    anotar(16, "abrir la sesion movil: 200 con token y direccion para el celular", est == 200 and tok and "/captura/?mobile=" in js.get("url_movil", ""), f"{est} {str(js)[:160]}")
    est, js, _ = ana.llamar("POST", "/sync/session", {"session_data": sesion, "project_id": pid, "token": tok})
    anotar(16, "reenviar la lista con el mismo token refresca la sesion", est == 200 and js.get("token") == tok and js.get("actualizada") is True, f"{est} {js}")
    est, js, _ = anonimo("GET", f"/sync/session/{tok}")
    anotar(16, "el celular lee su sesion con el token (sin cookie)", est == 200 and js.get("project_id") == pid and js.get("photos_count") == 0, f"{est} {str(js)[:120]}")
    est, js, _ = anonimo("GET", f"/sync/photos/{tok}")
    anotar(16, "GET /sync/photos/{token}: 200 y lista vacia (las fotos se piden con la sesion de la persona)", est == 200 and js.get("photos") == [], f"{est} {str(js)[:100]}")
    est, js, _ = anonimo("GET", "/sync/session/" + "x" * 43)
    anotar(16, "token inexistente: 404", est == 404, str(est))
    est, js, _ = sup.llamar("POST", "/sync/session", {"session_data": sesion, "project_id": pid})
    anotar(16, "el superadministrador no abre sesiones moviles (403/404)", est in (403, 404), str(est))
    est, js, _ = ana.llamar("POST", "/sync/session", {"project_id": pid})
    anotar(16, "sesion sin session_data: 400", est == 400, str(est))

    def foto(n, test="PLA-001", client_id=None, **extra):
        b = _png_zlib(16, 16, azar=n)
        cuerpo = {"token": tok, "client_id": client_id or f"cli{SFX}{n:03d}aaaa", "testId": test, "step": 1,
                  "image": "data:image/png;base64," + base64.b64encode(b).decode(), "sha256": hashlib.sha256(b).hexdigest(),
                  "description": "foto de prueba", "resultado": "PASA", "sourceType": "mobile-camera"}
        cuerpo.update(extra)
        est, js, _ = anonimo("POST", "/sync/photo", cuerpo)
        return est, js, hashlib.sha256(b).hexdigest()
    e1, j1, h1 = foto(1)
    anotar(16, "subir una foto: 200 con id, huella y estado pendiente", e1 == 200 and j1.get("ok") and j1.get("sha256") == h1 and j1.get("status") == "pending", f"{e1} {j1}")
    e1b, j1b, _ = foto(1)
    anotar(16, "reenviar la misma foto no la duplica (repetida)", e1b == 200 and j1b.get("repetida") is True and j1b.get("id") == j1.get("id")
           and psql1(f"SELECT count(*) FROM mobile_photos WHERE project_id='{pid}'") == "1", f"{e1b} {j1b}")
    e2, j2, _ = foto(2, test="PLA-002")
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}/mobile-photos")
    fotos = js.get("photos", []) if est == 200 else []
    anotar(16, "GET mobile-photos: las dos fotos pendientes, con su huella y quien las recibio",
           est == 200 and len(fotos) == 2 and {f["test_id"] for f in fotos} == {"PLA-001", "PLA-002"} and all(f["status"] == "pending" for f in fotos)
           and "mobile_connected" in js and any(f["sha256"] == h1 for f in fotos), f"{est} {str(js)[:200]}")
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/mobile-photos/{j1['id']}/incorporate")
    anotar(16, "incorporar una foto: 200 estado incorporated", est == 200 and js.get("status") == "incorporated", f"{est} {js}")
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/mobile-photos/{j1['id']}/incorporate")
    anotar(16, "incorporar de nuevo la misma: 200 'ya' (idempotente)", est == 200 and js.get("ya") is True, f"{est} {js}")
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/mobile-photos/{j2['id']}/discard", {"motivo": "Foto movida"})
    anotar(16, "descartar la otra con motivo: 200 estado discarded", est == 200 and js.get("status") == "discarded", f"{est} {js}")
    cid2 = psql1(f"SELECT compound_id FROM mobile_photos WHERE photo_id='{j2['id']}'")
    anotar(16, "descartar borra la imagen guardada", psql1(f"SELECT count(*) FROM evidence_images WHERE compound_id='{cid2}'") == "0", cid2)
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/mobile-photos/{j2['id']}/incorporate")
    anotar(16, "incorporar una ya descartada: 409 ya_resuelta", est == 409 and js.get("reason") == "ya_resuelta", f"{est} {js}")
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}/mobile-photos?status=all")
    estados = sorted(f["status"] for f in js.get("photos", [])) if est == 200 else []
    anotar(16, "status=all trae incorporada y descartada", estados == ["discarded", "incorporated"], f"{est} {estados}")
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}/mobile-photos?status=incorporated")
    anotar(16, "status=incorporated trae solo la incorporada", est == 200 and [f["id"] for f in js["photos"]] == [j1["id"]], f"{est}")
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}/mobile-photos?status=cualquiera")
    anotar(16, "status invalido: 400", est == 400, str(est))
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/mobile-photos/mp_inexistente/incorporate")
    anotar(16, "foto inexistente: 404", est == 404 and js.get("reason") == "no_encontrada", f"{est} {js}")
    ev = {a: int(n) for a, n in psql(f"SELECT action, count(*) FROM audit_events WHERE project_id='{pid}' AND action IN ('evidence_upload','mobile_photo_incorporate','mobile_photo_discard') GROUP BY action")}
    anotar(16, "recibir, incorporar y descartar quedaron en la auditoria",
           ev.get("evidence_upload", 0) >= 2 and ev.get("mobile_photo_incorporate") == 1 and ev.get("mobile_photo_discard") == 1, str(ev))
    # rechazos de la foto
    est, js, _ = foto(3, resultado="TAL VEZ")
    anotar(16, "resultado invalido: 400", est == 400 and js.get("reason") == "resultado_invalido", f"{est} {js}")
    est, js, _ = foto(4, test="NO-ESTA")
    anotar(16, "prueba que no esta en la sesion: 422", est == 422 and js.get("reason") == "prueba_desconocida", f"{est} {js}")
    est, js, _ = foto(5, sha256="0" * 64)
    anotar(16, "huella que no coincide: 422", est == 422 and js.get("reason") == "huella_no_coincide", f"{est} {js}")
    est, js, _ = foto(6, image="data:image/png;base64," + base64.b64encode(b"MZ" + b"\x00" * 40).decode(), sha256="")
    anotar(16, "un archivo que no es imagen: 415", est == 415, f"{est} {js}")
    est, js, _ = anonimo("POST", "/sync/photo", {"token": "y" * 43, "testId": "PLA-001", "image": PNG_1X1})
    anotar(16, "foto con un token inventado: 404", est == 404, str(est))
    est, js, _ = sup.llamar("GET", f"/api/projects/{pid}/mobile-photos")
    anotar(16, "el superadministrador no lee las fotos (403/404)", est in (403, 404), str(est))
    est, js, _ = anonimo("GET", f"/api/projects/{pid}/mobile-photos")
    anotar(16, "las fotos pendientes sin sesion: 401", est == 401, str(est))
    est, js, _ = anonimo("DELETE", f"/sync/session/{tok}")
    est2, js2, _ = anonimo("GET", f"/sync/session/{tok}")
    anotar(16, "cerrar la sesion movil: 200 y despues el token ya no sirve (404)", est == 200 and est2 == 404, f"{est},{est2}")


def punto17(c):
    print("== Punto 17: historia de evidencias, registro de AEX, subida masiva, lote y borrado masivo", flush=True)
    adm, ana = c["adm"], c["ana"]
    pid, rev = proyecto_nuevo(c, f"Proyecto de evidencias masivas {SFX}",
                              snap_base(tests=[{"id": "PLA-001", "name": "Prueba uno"}, {"id": "PLA-002", "name": "Prueba dos"}]))
    c1, c2 = f"{pid}_PLA-001_evidence_m1", f"{pid}_PLA-002_evidence_m2"
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/evidence", {"images": {c1: PNG_1X1, c2: PNG_OTRA}})
    anotar(17, "subida masiva de dos imagenes: 200 saved=2", est == 200 and js.get("saved") == 2 and psql1(
        f"SELECT count(*) FROM evidence_images WHERE project_id='{pid}'") == "2", f"{est} {js}")
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/evidence", {"images": {"otro_PLA-001_evidence_x": PNG_1X1}})
    anotar(17, "subida masiva con un id de otro proyecto: 403 y no se guarda nada", est == 403, f"{est} {js}")
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/evidence", {"images": {f"{pid}_PLA-001_evidence_m9": "data:image/png;base64," + base64.b64encode(b'MZ' + b'\x00' * 40).decode()}})
    anotar(17, "subida masiva con un archivo que no es imagen: 415", est == 415, f"{est}")
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/evidence/batch", {"ids": [c1, c2, f"{pid}_PLA-001_evidence_no"]})
    res = js.get("results", {}) if est == 200 else {}
    anotar(17, "lote de imagenes: 200 con los dos data URI y null para la inexistente",
           est == 200 and str(res.get(c1, "")).startswith("data:image/") and str(res.get(c2, "")).startswith("data:image/")
           and res.get(f"{pid}_PLA-001_evidence_no") is None, f"{est} {str(js)[:150]}")
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/evidence/batch", {"ids": []})
    anotar(17, "lote vacio: 400", est == 400, str(est))
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}/evidence")
    anotar(17, "GET de todas las imagenes: 200 con las dos", est == 200 and set((js.get("images") or {})) == {c1, c2}, f"{est}")
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}/evidence?index=1")
    anotar(17, "GET ?index=1: huella y tamano de cada una", est == 200 and set(js.get("index", {})) == {c1, c2}
           and all(len(v.get("sha256", "")) == 64 for v in js["index"].values()), f"{est}")
    body = {"codigo": "AEX-001", "protocolo": "PIQ-1", "evidencias": 2, "pruebas": 2, "pdf_bytes": 12345,
            "pdf_sha256": hashlib.sha256(b"informe").hexdigest(), "ancho_max": 1280, "calidad": 0.8}
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/aex-registro", body)
    fila = psql(f"SELECT username, doc_type FROM audit_events WHERE project_id='{pid}' AND action='aex_generado'")
    anotar(17, "registro de AEX: 200 y deja el evento a nombre de quien lo genero", est == 200 and fila == [["analista-prueba", "AEX"]], f"{est} {js} {fila}")
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/aex-registro", dict(body, pdf_sha256="zz"))
    anotar(17, "registro de AEX con huella mal formada: 400", est == 400, str(est))
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}/evidence-historia")
    ev = js.get("eventos", []) if est == 200 else []
    anotar(17, "evidence-historia: 200 con los eventos de evidencia, quien los hizo y la primera custodia de cada imagen",
           est == 200 and js.get("ok") and any(e["accion"] == "evidence_upload" for e in ev) and set(js.get("evidencias", {})) == {c1, c2}
           and js["evidencias"][c1].get("creada_por") and not js.get("truncado"), f"{est} {str(js)[:250]}")
    est, js, _ = anonimo("GET", f"/api/projects/{pid}/evidence-historia")
    anotar(17, "historia sin sesion: 401", est == 401, str(est))
    # ejecuciones y borrado masivo
    for t in ("PLA-001", "PLA-002"):
        ana.llamar("POST", f"/api/projects/{pid}/executions/{t}", {"status": "Aprobado", "notes": "ok", "evidence_ids": [], "finalized": t == "PLA-002"})
    est0, js0, _ = adm.llamar("GET", f"/api/projects/{pid}/snapshot")      # la finalizacion tambien va en el snapshot, como en el navegador
    snap1 = js0["snapshot"]
    for t in snap1["tests"]:
        t["finalized"] = t["id"] == "PLA-002"
    adm.llamar("POST", f"/api/projects/{pid}/snapshot", {"snapshot": snap1, "baseRev": js0["rev"]})
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/executions")
    anotar(17, "ejecuciones cargadas: GET devuelve las dos", est == 200 and len(js.get("executions", [])) == 2, f"{est}")
    est, js, _ = ana.llamar("DELETE", f"/api/projects/{pid}/evidence")
    anotar(17, "el analista no hace el borrado masivo: 403", est == 403, str(est))
    est, js, _ = adm.llamar("DELETE", f"/api/projects/{pid}/evidence")
    anotar(17, "con una prueba finalizada el borrado masivo se rechaza: 409 finalizado y no se borra nada",
           est == 409 and js.get("reason") == "finalizado" and psql1(f"SELECT count(*) FROM evidence_images WHERE project_id='{pid}'") == "2", f"{est} {js}")
    # se reabre la prueba como lo hace el navegador: en el snapshot (manda sobre la fila de ejecuciones) y en la ejecucion
    est0, js0, _ = adm.llamar("GET", f"/api/projects/{pid}/snapshot")
    snap2 = js0["snapshot"]
    for t in snap2["tests"]:
        t["finalized"] = False
    adm.llamar("POST", f"/api/projects/{pid}/snapshot", {"snapshot": snap2, "baseRev": js0["rev"]})
    ana.llamar("POST", f"/api/projects/{pid}/executions/PLA-002", {"status": "Aprobado", "notes": "ok", "evidence_ids": [], "finalized": False})
    est, js, _ = adm.llamar("DELETE", f"/api/projects/{pid}/evidence")
    quedan = psql1(f"SELECT (SELECT count(*) FROM evidence_images WHERE project_id='{pid}') || ',' || (SELECT count(*) FROM test_executions WHERE project_id='{pid}')")
    anotar(17, "reabierta la prueba, el borrado masivo: 200 y se van las imagenes y las ejecuciones", est == 200 and js.get("ok") and quedan == "0,0", f"{est} {js} {quedan}")
    ev = psql1(f"SELECT count(*) FROM audit_events WHERE project_id='{pid}' AND action='evidence_delete_all'")
    anotar(17, "el borrado masivo quedo en la auditoria", ev == "1", ev)


def punto18(c):
    print("== Punto 18: documentos (PUT/GET/DELETE, lista, coherencia, libro de firmantes, estado de firmas)", flush=True)
    adm, ana = c["adm"], c["ana"]
    pid, _ = proyecto_nuevo(c, f"Proyecto de documentos {SFX}", snap_base())
    docs = {
        "URS": {"document": {"code": "URS-DOC-01", "title": "URS"}, "type": "URS", "requirements": [{"id": "URS-001", "text": "Requisito uno"}]},
        "RA": {"document": {"code": "RA-DOC-01", "title": "RA"}, "type": "RA", "risks": [{"id": "RA-001", "text": "Riesgo uno"}]},
        "FRS": {"document": {"code": "FRS-DOC-01", "title": "FRS"}, "type": "FRS", "requirements": [{"id": "FRS-001", "text": "Funcion uno"}]},
        "PIQ": {"document": {"code": "PIQ-DOC-01", "title": "PIQ"}, "type": "PIQ", "testCases": []},
    }
    resultados = {}
    for t, d in docs.items():
        est, js, _ = adm.llamar("PUT", f"/api/projects/{pid}/documents/{t}", {"content": d, "expectedRev": 0})
        resultados[t] = (est, js.get("rev"))
    anotar(18, "PUT de cuatro tipos (URS, RA, FRS, PIQ): todos creados", all(e in (200, 201) for e, _ in resultados.values()), str(resultados))
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/documents")
    tipos = sorted(d["doc_type"] for d in js.get("documents", [])) if est == 200 else []
    anotar(18, "GET documents: lista los cuatro con firma_disponible=false (sin Firmas) y huella de la lista",
           est == 200 and tipos == ["FRS", "PIQ", "RA", "URS"] and js.get("firma_disponible") is False and js.get("docs_sig")
           and all("json_data" not in d for d in js["documents"]), f"{est} {tipos} {str(js)[:120]}")
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}/documents")
    tipos_a = sorted(d["doc_type"] for d in js.get("documents", [])) if est == 200 else []
    anotar(18, "el analista ve solo los protocolos (PIQ)", est == 200 and tipos_a == ["PIQ"], f"{est} {tipos_a}")
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/documents/URS")
    anotar(18, "GET de un documento: contenido y revision", est == 200 and js["document"]["content"]["requirements"][0]["id"] == "URS-001" and js["document"]["rev"] == 1, f"{est}")
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/documents/ZZZ")
    anotar(18, "documento que no existe: 404", est == 404, f"{est} {js}")
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/documents/a%20b")
    anotar(18, "tipo de documento con caracteres no validos: 400", est == 400, str(est))
    est, js, _ = ana.llamar("PUT", f"/api/projects/{pid}/documents/URS", {"content": docs["URS"], "expectedRev": 1})
    anotar(18, "el analista no escribe documentos: 403", est == 403, str(est))
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}/documents/URS")
    anotar(18, "el analista no lee la URS: 403/404", est in (403, 404), str(est))
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/coherence-pack?for=IOQ")
    anotar(18, "coherence-pack: 200 con inventario de ids y ids validos para referenciar",
           est == 200 and js.get("ok") and "idInventory" in js and "validReferenceIds" in js and js.get("generatingFor") == "IOQ", f"{est} {str(js)[:200]}")
    pv, _ = proyecto_nuevo(c, f"Proyecto sin documentos {SFX}", snap_base())
    est, js, _ = adm.llamar("GET", f"/api/projects/{pv}/coherence-pack?for=URS")
    anotar(18, "coherence-pack de un proyecto sin documentos: 200 limpio con nota", est == 200 and js.get("isClean") is True and js.get("note"), f"{est} {str(js)[:150]}")
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}/coherence-pack?for=IOQ")
    anotar(18, "coherence-pack para el analista: 403", est == 403, str(est))
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/people-book")
    anotar(18, "people-book sin Firmas configurado: 200 disponible=false, sin 500", est == 200 and js.get("disponible") is False and js.get("entries") == [], f"{est} {js}")
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/firma-status")
    anotar(18, "firma-status sin Firmas configurado: 200 disponible=false, sin 500", est == 200 and js.get("ok") and js.get("disponible") is False, f"{est} {str(js)[:150]}")
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}/firma-status")
    anotar(18, "firma-status para el analista: 403 (la ruta pide leer documentos y el analista solo ve protocolos)", est == 403, str(est))
    est, js, _ = adm.llamar("GET", f"/api/projects/inexistente-{SFX}/firma-status")
    anotar(18, "firma-status de un proyecto que no existe: 403/404", est in (403, 404), str(est))
    est, js, _ = ana.llamar("DELETE", f"/api/projects/{pid}/documents/RA")
    anotar(18, "el analista no borra documentos: 403", est == 403, str(est))
    est, js, _ = adm.llamar("DELETE", f"/api/projects/{pid}/documents/RA")
    existe = psql1(f"SELECT count(*) FROM documents WHERE project_id='{pid}' AND doc_type='RA'")
    anotar(18, "borrar un documento: 200 y ya no esta en la base", est == 200 and existe == "0", f"{est} {js} {existe}")
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/documents/RA")
    est2, js2, _ = adm.llamar("DELETE", f"/api/projects/{pid}/documents/RA")
    anotar(18, "leer o borrar el documento ya borrado: 404", est == 404 and est2 == 404, f"{est},{est2}")
    ev = psql1(f"SELECT count(*) FROM audit_events WHERE project_id='{pid}' AND action='doc_delete'")
    anotar(18, "el borrado quedo en la auditoria", ev == "1", ev)
    est, js, _ = anonimo("GET", f"/api/projects/{pid}/documents")
    anotar(18, "documentos sin sesion: 401", est == 401, str(est))


def punto19(c):
    print("== Punto 19: cierre de sesion, PIN de firma, PIN de cliente, analitica y marca del proyecto", flush=True)
    sup, adm, ana = c["sup"], c["adm"], c["ana"]
    # PIN de firma (se parte sin PIN: con --reusar la base ya puede tenerlo de una corrida anterior)
    psql("UPDATE users SET pin_set=0, pin_hash=NULL WHERE username='analista-prueba'")
    est, js, _ = ana.llamar("POST", "/auth/set-signing-pin", {"pin": "123456"})
    pin_set = psql1("SELECT pin_set FROM users WHERE username='analista-prueba'")
    anotar(19, "fijar el PIN de firma por primera vez: 200 y queda marcado", est == 200 and pin_set in ("1", "t", "true"), f"{est} {js} {pin_set}")
    est, js, _ = ana.llamar("POST", "/auth/set-signing-pin", {"pin": "654321"})
    anotar(19, "cambiarlo sin dar el PIN actual: 401", est == 401, f"{est} {js}")
    est, js, _ = ana.llamar("POST", "/auth/set-signing-pin", {"pin": "654321", "current_pin": "123456"})
    anotar(19, "cambiarlo dando el actual: 200", est == 200, f"{est} {js}")
    est, js, _ = ana.llamar("POST", "/auth/set-signing-pin", {"pin": "12", "current_pin": "654321"})
    anotar(19, "PIN demasiado corto: 400", est == 400, str(est))
    est, js, _ = anonimo("POST", "/auth/set-signing-pin", {"pin": "123456"})
    anotar(19, "PIN de firma sin sesion: 401", est == 401, str(est))
    # /api/me/pin (solo clientes): se crea un cliente, se entra con su PIN y se cambia
    est, js, _ = ana.llamar("POST", "/api/me/pin", {"pin": "123456"})
    anotar(19, "/api/me/pin para un analista: 403 (solo clientes)", est == 403, f"{est} {js}")
    nom = f"cliente-{SFX}"
    est, js, _ = sup.llamar("POST", "/admin/users", {"username": nom, "display_name": "Cliente Ficticio Dos", "role": "client", "pin": "135790"})
    cli, e_cli, jcli = login(nom, "135790")
    if e_cli == 200 and cli.token:
        est, js, _ = cli.llamar("GET", "/api/me")
        anotar(19, "el cliente entra con su PIN y /api/me informa pin_set", est == 200 and js.get("role") == "client" and "pin_set" in js, f"{est} {js}")
        est, js, _ = cli.llamar("POST", "/api/me/pin", {"pin": "246810"})
        est2, js2, _ = cli.llamar("POST", "/api/me/pin", {"pin": "111222"})
        est3, js3, _ = cli.llamar("POST", "/api/me/pin", {"pin": "111222", "current_pin": "246810"})
        anotar(19, "el cliente fija su PIN (200), no lo cambia sin el actual (401) y con el actual si (200)",
               (est, est2, est3) == (200, 401, 200) and psql1(f"SELECT pin_set FROM users WHERE username='{nom}'") in ("1", "t", "true"), f"{est},{est2},{est3}")
        # cierre de sesion
        est, js, _ = cli.llamar("POST", "/auth/logout")
        est2, _, _ = cli.llamar("GET", "/api/me")
        anotar(19, "/auth/logout: 200 y el token queda revocado (despues 401)", est == 200 and est2 == 401, f"{est},{est2}")
        revocados = psql1("SELECT count(*) FROM revoked_tokens")
        anotar(19, "el token revocado quedo guardado en la base", revocados is not None and int(revocados) >= 1, str(revocados))
    else:
        anotar(19, "el cliente entra con su PIN", False, f"login {e_cli} {jcli}")
    sup.llamar("DELETE", f"/admin/users/{id_usuario(nom)}")
    # analitica
    est, js, _ = adm.llamar("GET", "/api/analytics/health")
    anotar(19, "/api/analytics/health: 200 ok", est == 200 and js.get("status") == "ok", f"{est} {js}")
    est, js, _ = adm.llamar("POST", "/api/analytics/coherence-pack",
                            {"projectId": "P1", "documents": {"URS": {"document": {"code": "URS-1"}, "requirements": [{"id": "URS-001", "text": "x"}]}}, "generatingFor": "RA"})
    anotar(19, "/api/analytics/coherence-pack: 200 con el inventario de URS", est == 200 and "idInventory" in js, f"{est} {str(js)[:150]}")
    est, js, _ = adm.llamar("POST", "/api/analytics/analyze", {"projectId": "P1"})
    anotar(19, "analyze sin documentos: 422 limpio (no 500)", est == 422, f"{est} {js}")
    est, js, _ = ana.llamar("GET", "/api/analytics/health")
    anotar(19, "analitica para el analista: 403", est == 403, str(est))
    est, js, _ = anonimo("GET", "/api/analytics/health")
    anotar(19, "analitica sin sesion: 401", est == 401, str(est))
    # marca del proyecto
    pid = c["pa"]
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/branding", {"cliente": "Empresa Partner Ficticia", "partner_logo": PNG_1X1})
    est2, js2, _ = adm.llamar("GET", f"/api/projects/{pid}")
    p = js2.get("project", {})
    anotar(19, "marca del proyecto: 200 y el proyecto trae cliente y logo", est == 200 and p.get("cliente") == "Empresa Partner Ficticia" and p.get("partner_logo") == PNG_1X1, f"{est} {est2}")
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/branding", {"partner_logo": ""})
    est2, js2, _ = adm.llamar("GET", f"/api/projects/{pid}")
    anotar(19, "quitar solo el logo deja el cliente", est == 200 and not js2["project"].get("partner_logo") and js2["project"].get("cliente") == "Empresa Partner Ficticia", f"{est}")
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/branding", {"partner_logo": "http://ejemplo.test/logo.png"})
    anotar(19, "logo que no es una imagen en data URL: 400", est == 400, str(est))
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/branding", {"cliente": "Otro"})
    anotar(19, "el analista no cambia la marca: 403", est == 403, str(est))
    nuevo = f"proyecto-marca-{SFX}"
    est, js, _ = adm.llamar("POST", f"/api/projects/{nuevo}/branding", {"cliente": "Cliente Nuevo"})
    fila = psql(f"SELECT cliente, created_by FROM projects WHERE id='{nuevo}'")
    anotar(19, "marca de un proyecto que aun no esta en el servidor lo crea (upsert) con acceso para quien lo crea",
           est == 200 and fila == [["Cliente Nuevo", "admin-prueba"]], f"{est} {fila}")
    est, js, _ = sup.llamar("POST", f"/api/projects/otro-{SFX}/branding", {"cliente": "x"})
    anotar(19, "el superadministrador no crea proyectos por esta via (403/404)", est in (403, 404), str(est))
    sup.llamar("DELETE", f"/api/projects/{nuevo}")


def punto20(c):
    print("== Punto 20: caracter NUL (\\u0000) en textos de escritura (se quita; no se rechaza)", flush=True)
    adm, ana = c["adm"], c["ana"]
    pid, _ = proyecto_nuevo(c, f"Proyecto de NUL {SFX}", snap_base(protocols=[{"id": "PROT-1"}], tests=[{"id": "NUL-001", "name": "Prueba"}]))
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/executions/NUL-001",
                            {"status": "Aprobado", "notes": "texto con \u0000 nulo", "evidence_ids": [], "finalized": False})
    anotar(20, "notas de ejecucion con NUL: 200 (no 500 ni 400)", est == 200, f"{est} {js}")
    est, js, _ = ana.llamar("GET", f"/api/projects/{pid}/executions")
    fila = next((e for e in js.get("executions", []) if e.get("test_id") == "NUL-001"), None) if est == 200 else None
    anotar(20, "las notas se guardaron sin el NUL y con el resto del texto", bool(fila) and fila.get("notes") == "texto con  nulo", str(fila)[:150])
    nombre = f"Proyecto con \u0000 nulo {SFX}"
    est, js, _ = adm.llamar("POST", "/api/projects", {"name": nombre})
    anotar(20, "nombre de proyecto con NUL: 201", est == 201, f"{est} {js}")
    est, js, _ = adm.llamar("GET", "/api/projects")
    nombres = [p.get("name") for p in js.get("projects", [])] if est == 200 else []
    anotar(20, "el nombre quedo sin el NUL", f"Proyecto con  nulo {SFX}" in nombres, str(nombres)[:200])
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/dictamenes/PROT-1",
                            {"valor": "NO_CUMPLE", "propuesto": "CUMPLE", "comentario": "motivo\u0000con nulo", "base": "ab12"})
    anotar(20, "comentario del dictamen con NUL: ninguna respuesta 500", est < 500, f"{est} {js}")
    est, js, _ = adm.llamar("POST", "/api/projects", {"name": "Proyecto normal con \\u0000 escrito como texto"})
    anotar(20, "la secuencia literal barra-u0000 escrita como texto no se confunde con un NUL: 201", est == 201, f"{est} {js}")
    # Un NUL pegado en el nombre de una prueba ya no frena la sincronizacion del proyecto entero
    est, js, _ = adm.llamar("GET", f"/api/projects/{pid}/snapshot")
    rev = js.get("rev")
    snap = js.get("snapshot") or {}
    snap["tests"] = [{"id": "NUL-001", "name": "Pru\u0000eba"}]
    est, js, _ = adm.llamar("POST", f"/api/projects/{pid}/snapshot", {"snapshot": snap, "baseRev": rev})
    anotar(20, "snapshot con un NUL en el nombre de una prueba: 200 (no frena la sincronizacion)", est == 200 and js.get("ok"), f"{est} {js}")
    est, js, _ = ana.llamar("POST", f"/api/projects/{pid}/executions/NUL-001",
                            {"status": "Aprobado", "notes": "texto normal", "evidence_ids": [], "finalized": False})
    anotar(20, "despues de todo el servidor sigue guardando con normalidad", est == 200, f"{est} {js}")


def punto21(c):
    print("== Punto 21: conexiones a Postgres cortadas por el servidor (pg_terminate_backend)", flush=True)
    adm = c["adm"]
    antes = len(HALLAZGOS)
    # calentar el pool con varios pedidos a la vez
    hilos = [threading.Thread(target=lambda: adm.llamar("GET", "/api/projects")) for _ in range(12)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    conex = psql1(f"SELECT count(*) FROM pg_stat_activity WHERE datname='{PG_DB}' AND usename='{PG_USER}' AND pid<>pg_backend_pid()")
    cortadas = psql1(f"SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname='{PG_DB}' AND usename='{PG_USER}' AND pid<>pg_backend_pid()")
    codigos = []
    for _ in range(40):
        est, js, _ = adm.llamar("GET", "/api/projects")
        codigos.append(est)
        if codigos[-3:] == [200, 200, 200]:
            break
    errores = sum(1 for e in codigos if e >= 500)
    recuperado = codigos[-3:] == [200, 200, 200]
    del HALLAZGOS[antes:]              # estos 500 son los que el caso provoca a proposito: no cuentan para el punto 8
    est, js, _ = adm.llamar("GET", "/health")
    msg = f"conexiones abiertas {conex}, cortadas {cortadas}; secuencia de codigos: {codigos}"
    HALLAZGOS.append(f"INFO P21: tras cortar {cortadas} conexion(es) de la app, {errores} pedido(s) dieron 500 antes de recuperarse "
                     f"({'se recupero solo' if recuperado else 'NO se recupero'}). Secuencia: {codigos}")
    anotar(21, "la app se recupera sola despues de cortar sus conexiones", recuperado and est == 200, msg)
    anotar(21, "ningun pedido da 500: la conexion cortada se descarta al tomarla y se pide otra", errores == 0, f"{errores} pedidos con 500; {msg}")


def nuevos(c):
    punto11(c)
    punto12(c)
    punto13(c)
    punto14(c)
    punto15(c)
    punto16(c)
    punto17(c)
    punto18(c)
    punto19(c)
    punto20(c)


def punto8(desde_arranque):
    print("== Punto 8: errores 500 y trazas en los registros", flush=True)
    texto = logs()
    malas = lineas_malas(texto)
    cinco = [h for h in HALLAZGOS if h.startswith("HTTP 5")]
    anotar(8, "ninguna respuesta 500 durante todo el ensayo", not cinco, "; ".join(cinco[:3]))
    anotar(8, "ninguna traza ni error en el registro de la app (toda la corrida)", not malas, "; ".join(malas[:5]))
    todos = [ln for ln in logs(nombre=PG).splitlines() if re.search(r"ERROR|FATAL|PANIC", ln)]
    ruido = [ln for ln in todos if re.search(r"column \"\w+\" of relation \"\w+\" already exists|lastval is not yet defined|database \"svtest\" does not exist"
                                             r"|duplicate key value violates unique constraint \"users_username_key\"", ln)]
    # Una conexion que llega mientras Postgres arranca o se apaga (el contenedor lo hace al
    # inicializarse y cuando el ensayo lo reinicia) deja un FATAL que no es de la aplicacion.
    ciclo = [ln for ln in todos if re.search(r"the database system is (shutting down|starting up)|terminating connection due to administrator command", ln)]
    if ciclo:
        HALLAZGOS.append(f"INFO P8: {len(ciclo)} conexion(es) rechazada(s) mientras Postgres arrancaba o se apagaba.")
    pgmalo = [ln for ln in todos if ln not in ruido and ln not in ciclo]
    HALLAZGOS.append(f"INFO P8: el registro de Postgres tiene {len(ruido)} ERROR esperados (ALTER TABLE ADD COLUMN de una "
                     "columna que ya existe, y el sondeo SELECT lastval() del adaptador): son las migraciones por intento y error "
                     "y el sondeo de lastrowid; la app los captura.")
    anotar(8, "el registro de Postgres no tiene otros ERROR/FATAL (aparte de los esperados de migracion)", not pgmalo, "; ".join(pgmalo[:3]))
    return malas, pgmalo


def main():
    global PUERTO, CLAVE_ANA
    ap = argparse.ArgumentParser()
    ap.add_argument("--mantener", action="store_true", help="no borrar contenedores al terminar")
    ap.add_argument("--puerto", type=int, default=11350)
    ap.add_argument("--sin-construir", action="store_true")
    ap.add_argument("--solo-nuevos", action="store_true", help="solo los puntos 11 en adelante (base vacia, sin los puntos 1 a 10)")
    ap.add_argument("--reusar", action="store_true", help="con --mantener de una corrida anterior: reconstruye la imagen, recrea "
                    "solo el contenedor de la app y corre los puntos 11 en adelante contra la misma base")
    a = ap.parse_args()
    PUERTO = a.puerto
    if not 11350 <= PUERTO <= 11359:
        sys.exit("el puerto tiene que estar entre 11350 y 11359")
    rapido = a.solo_nuevos or a.reusar
    if a.reusar:
        sh(["docker", "rm", "-f", "-v", APP], check=False)
    else:
        limpiar()
    try:
        if not a.sin_construir:
            print("construyendo imagen...", flush=True)
            construir_imagen()
        if not a.reusar:
            print("levantando Postgres...", flush=True)
            levantar_pg()
        if rapido:
            levantar_app()
            ctx = None
        else:
            t = punto1()
            punto2(t)
            ctx = punto3()
            punto4(ctx)
            punto5()
            CLAVE_ANA = CLAVE1
            punto6()
            punto7(ctx)
            punto9(ctx)
            punto10(ctx)
        RITMO["activo"] = True
        c = sesiones()
        nuevos(c)
        malas, pgmalo = punto8(None)
        if malas:
            HALLAZGOS.append("Lineas del registro de la app:" + chr(10) + chr(10).join(malas[:30]))
        punto21(c)
    finally:
        if not a.mantener:
            limpiar()
    print(chr(10) + "=== RESUMEN ===")
    for p, n, e, d in RESULTADOS:
        if e != "PASA":
            print(f"P{p} {e}: {n} -- {d}")
    fallas = [r for r in RESULTADOS if r[2] != "PASA"]
    print(f"{len(RESULTADOS) - len(fallas)} pasan, {len(fallas)} fallan")
    for h in HALLAZGOS:
        print("nota:", h)
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
