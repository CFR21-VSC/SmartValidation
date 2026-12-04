#!/usr/bin/env python3
"""Ensayo de SMART Validation contra PostgreSQL, por HTTP, con contenedores descartables.

Solo biblioteca estandar de Python + el cliente de Docker. No toca la base real ni Railway: todo con valores
ficticios, en una red propia (svtest-net), con la app publicada solo en 127.0.0.1:<PUERTO> (por defecto 11350).

Uso (desde la raiz del repositorio o desde SMART_Validation/):
    python SMART_Validation/tests/postgres/ensayo_postgres.py [--mantener] [--puerto 11350]

Construye la imagen svtest-app con el Dockerfile de la raiz, levanta svtest-pg (postgres:16-alpine con TLS,
porque db_adapter fuerza sslmode=require) y svtest-app, corre los 8 puntos y, salvo --mantener, borra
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
class Cliente:
    def __init__(self, usuario):
        self.usuario = usuario
        self.token = None

    def llamar(self, metodo, ruta, cuerpo=None, token=True):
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
    nuevas = {"storage", "object_key", "mime", "width", "height", "created_at", "created_by", "updated_by"}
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
           f"codigos: {cuenta}")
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


def punto8(desde_arranque):
    print("== Punto 8: errores 500 y trazas en los registros", flush=True)
    texto = logs()
    malas = lineas_malas(texto)
    cinco = [h for h in HALLAZGOS if h.startswith("HTTP 5")]
    anotar(8, "ninguna respuesta 500 durante todo el ensayo", not cinco, "; ".join(cinco[:3]))
    anotar(8, "ninguna traza ni error en el registro de la app (toda la corrida)", not malas, "; ".join(malas[:5]))
    todos = [ln for ln in logs(nombre=PG).splitlines() if re.search(r"ERROR|FATAL|PANIC", ln)]
    ruido = [ln for ln in todos if re.search(r"column \"\w+\" of relation \"\w+\" already exists|lastval is not yet defined", ln)]
    # Una conexion que llega mientras Postgres arranca o se apaga (el contenedor lo hace al
    # inicializarse y cuando el ensayo lo reinicia) deja un FATAL que no es de la aplicacion.
    ciclo = [ln for ln in todos if re.search(r"the database system is (shutting down|starting up)", ln)]
    if ciclo:
        HALLAZGOS.append(f"INFO P8: {len(ciclo)} conexion(es) rechazada(s) mientras Postgres arrancaba o se apagaba.")
    pgmalo = [ln for ln in todos if ln not in ruido and ln not in ciclo]
    HALLAZGOS.append(f"INFO P8: el registro de Postgres tiene {len(ruido)} ERROR esperados (ALTER TABLE ADD COLUMN de una "
                     "columna que ya existe, y el sondeo SELECT lastval() del adaptador): son las migraciones por intento y error "
                     "y el sondeo de lastrowid; la app los captura.")
    anotar(8, "el registro de Postgres no tiene otros ERROR/FATAL (aparte de los esperados de migracion)", not pgmalo, "; ".join(pgmalo[:3]))
    return malas, pgmalo


def main():
    global PUERTO
    ap = argparse.ArgumentParser()
    ap.add_argument("--mantener", action="store_true", help="no borrar contenedores al terminar")
    ap.add_argument("--puerto", type=int, default=11350)
    ap.add_argument("--sin-construir", action="store_true")
    a = ap.parse_args()
    PUERTO = a.puerto
    if not 11350 <= PUERTO <= 11359:
        sys.exit("el puerto tiene que estar entre 11350 y 11359")
    limpiar()
    try:
        if not a.sin_construir:
            print("construyendo imagen...", flush=True)
            construir_imagen()
        print("levantando Postgres...", flush=True)
        levantar_pg()
        t = punto1()
        punto2(t)
        ctx = punto3()
        punto4(ctx)
        punto5()
        punto6()
        punto7(ctx)
        malas, pgmalo = punto8(None)
        if malas:
            HALLAZGOS.append("Lineas del registro de la app:\n" + "\n".join(malas[:30]))
    finally:
        if not a.mantener:
            limpiar()
    print("\n=== RESUMEN ===")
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
