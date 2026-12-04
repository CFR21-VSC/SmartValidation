#!/usr/bin/env python3
"""Ensayo de SMART Validation contra PostgreSQL, por HTTP, con contenedores descartables.

Solo biblioteca estandar de Python + el cliente de Docker. No toca la base real ni Railway: todo con valores
ficticios, en una red propia (svtest-net), con la app publicada solo en 127.0.0.1:<PUERTO> (por defecto 11350).

Uso (desde la raiz del repositorio o desde SMART_Validation/):
    python SMART_Validation/tests/postgres/ensayo_postgres.py [--mantener] [--puerto 11350]

Construye la imagen svtest-app con el Dockerfile de la raiz, levanta svtest-pg (postgres:16-alpine con TLS,
porque db_adapter fuerza sslmode=require) y svtest-app, corre los 10 puntos y, salvo --mantener, borra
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


def punto8(desde_arranque):
    print("== Punto 8: errores 500 y trazas en los registros", flush=True)
    texto = logs()
    malas = lineas_malas(texto)
    cinco = [h for h in HALLAZGOS if h.startswith("HTTP 5")]
    anotar(8, "ninguna respuesta 500 durante todo el ensayo", not cinco, "; ".join(cinco[:3]))
    anotar(8, "ninguna traza ni error en el registro de la app (toda la corrida)", not malas, "; ".join(malas[:5]))
    todos = [ln for ln in logs(nombre=PG).splitlines() if re.search(r"ERROR|FATAL|PANIC", ln)]
    ruido = [ln for ln in todos if re.search(r"column \"\w+\" of relation \"\w+\" already exists|lastval is not yet defined|database \"svtest\" does not exist", ln)]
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
        punto9(ctx)
        punto10(ctx)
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
