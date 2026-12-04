#!/usr/bin/env python3
"""Ensayo de la Suite de Revisión y Firmas contra PostgreSQL real, por HTTP.

No usa pytest (la bateria normal corre con SQLite). Levanta un contenedor descartable de Postgres con TLS
(el pool fuerza sslmode=require), arranca la app real con uvicorn en un puerto alto de 127.0.0.1 y le habla por
HTTP. Nada de esto toca produccion ni dominios externos: todo con valores ficticios.

Uso (desde cualquier carpeta):
    python SMART_Validation/suite-revision-firmas/tests/postgres/ensayo_postgres_firmas.py [--mantener]

Contenedor propio: rftest-firmas-pg, publicado en 127.0.0.1:55433 (distinto del ensayo de la Suite de Validacion,
que usa svtest-*). Se elimina al terminar, tambien si falla (salvo --mantener). Sale con 0 si todo paso.

Pasos: (a) arranque y esquema; (b) recorrido de rutas; (c) agotamiento del pool; (d) conexion muerta (matar
sesiones y reiniciar el contenedor); (e) transaccion sucia; (f) doble firma simultanea; (g-i) firma vs borrar documento / reabrir / borrar proyecto. Cada paso c-f arranca la
app de cero para que un defecto no contamine el siguiente.
"""
import argparse
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import http.client
from concurrent.futures import ThreadPoolExecutor

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ_FIRMAS = os.path.abspath(os.path.join(AQUI, "..", ".."))

# Nombre y puerto del contenedor: por defecto los de siempre; RF_ENSAYO_PG_NOMBRE / RF_ENSAYO_PG_PUERTO permiten
# correr dos ensayos a la vez sin pisarse.
PG = os.environ.get("RF_ENSAYO_PG_NOMBRE", "rftest-firmas-pg")
PG_IMAGEN = "postgres:16-alpine"
PG_PUERTO = int(os.environ.get("RF_ENSAYO_PG_PUERTO", "55433"))
PG_USER, PG_PASS, PG_DB = "rftest", "rftest-ficticia", "rftest"
POOL_MAX = 20  # ThreadedConnectionPool(2, 20) en app/db.py
CLAVE = "clave-prueba-123"
PIN = "1234"
SUPER = ("super-prueba", "super-prueba-clave-123")

PDF_B64 = (
    "JVBERi0xLjMKJeLjz9MKMSAwIG9iago8PAovUHJvZHVjZXIgKHB5cGRmKQo+PgplbmRvYmoKMiAwIG9iago8"
    "PAovVHlwZSAvUGFnZXMKL0NvdW50IDEKL0tpZHMgWyA0IDAgUiBdCj4+CmVuZG9iagozIDAgb2JqCjw8Ci9U"
    "eXBlIC9DYXRhbG9nCi9QYWdlcyAyIDAgUgo+PgplbmRvYmoKNCAwIG9iago8PAovVHlwZSAvUGFnZQovUmVz"
    "b3VyY2VzIDw8Cj4+Ci9NZWRpYUJveCBbIDAuMCAwLjAgNzIgNzIgXQovUGFyZW50IDIgMCBSCj4+CmVuZG9i"
    "agp4cmVmCjAgNQowMDAwMDAwMDAwIDY1NTM1IGYgCjAwMDAwMDAwMTUgMDAwMDAgbiAKMDAwMDAwMDA1NCAw"
    "MDAwMCBuIAowMDAwMDAwMTEzIDAwMDAwIG4gCjAwMDAwMDAxNjIgMDAwMDAgbiAKdHJhaWxlcgo8PAovU2l6"
    "ZSA1Ci9Sb290IDMgMCBSCi9JbmZvIDEgMCBSCj4+CnN0YXJ0eHJlZgoyNTQKJSVFT0YK"
)

RESULTADOS = []  # (paso, nombre, estado, detalle)
APP = {"proc": None, "puerto": None, "log": None}


# ------------------------------------------------------------------ Docker / Postgres
def sh(args, check=True):
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(args[:4])}... fallo ({r.returncode}): {r.stderr.strip()[:400]}")
    return (r.stdout or "") + (r.stderr or "")


def levantar_pg():
    sh(["docker", "rm", "-f", "-v", PG], check=False)
    guion = ("apk add --no-cache openssl >/dev/null 2>&1 || true; "
             "{ [ -f /tmp/s.key ] || openssl req -new -x509 -days 2 -nodes -subj /CN=rftest-pg -out /tmp/s.crt -keyout /tmp/s.key; } && "
             "chown postgres /tmp/s.crt /tmp/s.key && chmod 600 /tmp/s.key && "
             "exec docker-entrypoint.sh postgres -c ssl=on -c ssl_cert_file=/tmp/s.crt -c ssl_key_file=/tmp/s.key "
             "-c max_connections=100")
    sh(["docker", "run", "-d", "--name", PG, "-p", f"127.0.0.1:{PG_PUERTO}:5432",
        "-e", f"POSTGRES_USER={PG_USER}", "-e", f"POSTGRES_PASSWORD={PG_PASS}", "-e", f"POSTGRES_DB={PG_DB}",
        "--entrypoint", "sh", PG_IMAGEN, "-c", guion])
    esperar_pg()


def esperar_pg(tope=90):
    fin = time.time() + tope
    while time.time() < fin:
        time.sleep(1.5)
        try:
            c = admin()
            c.close()
            return
        except Exception:
            pass
    raise RuntimeError("Postgres no levanto con TLS")


def admin():
    import psycopg2
    c = psycopg2.connect(host="127.0.0.1", port=PG_PUERTO, user=PG_USER, password=PG_PASS, dbname=PG_DB,
                         sslmode="require", application_name="ensayo-admin", connect_timeout=5)
    c.autocommit = True
    return c


def sql(consulta, params=None):
    c = admin()
    try:
        cur = c.cursor()
        cur.execute(consulta, params or ())
        return cur.fetchall() if cur.description else []
    finally:
        c.close()


def conexiones_app(estado=None):
    q = ("SELECT count(*) FROM pg_stat_activity WHERE datname=%s AND pid<>pg_backend_pid() "
         "AND application_name<>'ensayo-admin'")
    p = [PG_DB]
    if estado:
        q += " AND state=%s"
        p.append(estado)
    return sql(q, p)[0][0]


def matar_conexiones_app():
    filas = sql("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname=%s "
                "AND pid<>pg_backend_pid() AND application_name<>'ensayo-admin'", [PG_DB])
    return len(filas)


# ------------------------------------------------------------------ la app
def puerto_libre():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def entorno_app():
    e = dict(os.environ)
    e.update({
        "DATABASE_URL": f"postgresql://{PG_USER}:{PG_PASS}@127.0.0.1:{PG_PUERTO}/{PG_DB}",
        "RF_AUTH_SECRET_KEY": "ensayo-secreto-ficticio-" + "x" * 24,
        "RF_PBKDF2_ITERS": "1000",
        "RF_SUPERADMIN_USERNAME": SUPER[0],
        "RF_SUPERADMIN_PASSWORD": SUPER[1],
        "RF_SUPERADMIN_EMAIL": "super-prueba@example.com",
        "RESEND_API_KEY": "",
        "BRIDGE_API_KEY": "ensayo-puente",
        "ENV": "development",
        "PYTHONUNBUFFERED": "1",
    })
    return e


def arrancar_app():
    parar_app()
    APP["puerto"] = puerto_libre()
    APP["log"] = tempfile.NamedTemporaryFile(prefix="rf_ensayo_", suffix=".log", delete=False)
    APP["proc"] = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(APP["puerto"]),
         "--log-level", "warning"],
        cwd=RAIZ_FIRMAS, env=entorno_app(), stdout=APP["log"], stderr=subprocess.STDOUT)
    fin = time.time() + 60
    while time.time() < fin:
        if APP["proc"].poll() is not None:
            raise RuntimeError("la app salio al arrancar:\n" + leer_log())
        try:
            s, _ = pedir("GET", "/auth/session")
            if s in (200, 401):
                return
        except Exception:
            time.sleep(0.4)
    raise RuntimeError("la app no respondio\n" + leer_log())


def parar_app():
    p = APP["proc"]
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(10)
        except Exception:
            p.kill()
    APP["proc"] = None


def leer_log():
    if not APP["log"]:
        return ""
    APP["log"].flush()
    with open(APP["log"].name, encoding="utf-8", errors="replace") as f:
        return f.read()


# ------------------------------------------------------------------ cliente HTTP
def pedir(metodo, ruta, cuerpo=None, cookie=None, timeout=60):
    """Devuelve (estado, json|texto). estado 0 = error de red."""
    s, js, _ = pedir_cab(metodo, ruta, cuerpo, cookie, timeout)
    return s, js


def pedir_cab(metodo, ruta, cuerpo=None, cookie=None, timeout=60):
    h = {"Content-Type": "application/json"}
    if cookie:
        h["Cookie"] = cookie
    datos = json.dumps(cuerpo) if cuerpo is not None else None
    c = http.client.HTTPConnection("127.0.0.1", APP["puerto"], timeout=timeout)
    try:
        c.request(metodo, ruta, body=datos, headers=h)
        r = c.getresponse()
        crudo = r.read()
        cab = dict(r.getheaders())
        try:
            js = json.loads(crudo.decode("utf-8"))
        except Exception:
            js = crudo[:200].decode("utf-8", "replace")
        return r.status, js, cab
    except Exception as exc:
        return 0, f"{type(exc).__name__}: {exc}", {}
    finally:
        c.close()


def cookie_de(cab):
    m = re.search(r"rf_session=([^;]+)", cab.get("set-cookie") or cab.get("Set-Cookie") or "")
    return f"rf_session={m.group(1)}" if m else None


def login(usuario, clave):
    s, js, cab = pedir_cab("POST", "/auth/login", {"username": usuario, "password": clave})
    assert s == 200, f"login {usuario}: {s} {js}"
    return cookie_de(cab)


def rafaga(fabrica, n):
    """Lanza n llamadas a la vez (todas esperan en una barrera). fabrica(i) -> (estado, js)."""
    barrera = threading.Barrier(n)

    def una(i):
        barrera.wait()
        return fabrica(i)

    with ThreadPoolExecutor(max_workers=n) as ex:
        return list(ex.map(una, range(n)))


def errores(resultados, aceptados=(200,)):
    return [r for r in resultados if r[0] not in aceptados]


def anotar(paso, nombre, ok, detalle=""):
    RESULTADOS.append((paso, nombre, "PASA" if ok else "FALLA", detalle))
    print(f"  [{'PASA' if ok else 'FALLA'}] {paso} {nombre}" + (f" -- {detalle}" if detalle else ""), flush=True)
    return ok


# ------------------------------------------------------------------ preparación de datos
class Mundo:
    """Superadmin + cuenta de trabajo DRP + dos clientes, todos con PIN y consentimiento."""

    def __init__(self):
        self.sa = login(*SUPER)
        self.consent = pedir("GET", "/auth/signature-consent", cookie=self.sa)[1]["current_version"]
        sufijo = os.urandom(3).hex()  # cada paso arranca con cuentas nuevas (la base se comparte entre pasos)
        self.drp = self.crear_usuario(f"drp-trabajo-{sufijo}", "drp")
        self.cli = self.crear_usuario(f"cliente-{sufijo}", "cliente")
        self.cli2 = self.crear_usuario(f"cliente2-{sufijo}", "cliente")

    def crear_usuario(self, nombre, rol):
        s, js = pedir("POST", "/users", {"username": nombre, "email": f"{nombre}@example.com",
                                          "display_name": nombre.title(), "role": rol}, cookie=self.sa)
        assert s == 200, f"crear {nombre}: {s} {js}"
        token = js["invite_link"].split("token=")[-1]
        s, js2, cab = pedir_cab("POST", "/invite/accept", {"token": token, "password": CLAVE, "pin": PIN})
        assert s == 200, f"aceptar {nombre}: {s} {js2}"
        ck = cookie_de(cab)
        s, js3 = pedir("POST", "/auth/signature-consent", {"version": self.consent}, cookie=ck)
        assert s == 200, f"consentimiento {nombre}: {s} {js3}"
        return {"uid": js["user_id"], "cookie": ck, "nombre": nombre}

    def documento(self, proyecto, doc_type="HLRA", conceder=("drp", "cli")):
        s, js = pedir("PUT", f"/projects/{proyecto}/documents/{doc_type}",
                      {"json_data": {"type": doc_type, "metadata": {"title": "Ensayo"}, "secciones": []}},
                      cookie=self.sa)
        assert s == 200, f"PUT doc: {s} {js}"
        for quien in conceder:
            u = {"drp": self.drp, "cli": self.cli, "cli2": self.cli2}[quien]
            s, js = pedir("POST", f"/users/{u['uid']}/grants",
                          {"project_id": proyecto, "doc_type": doc_type}, cookie=self.sa)
            assert s == 200, f"grant: {s} {js}"
        return self.huella(proyecto, doc_type)

    def huella(self, proyecto, doc_type="HLRA"):
        s, js = pedir("GET", f"/projects/{proyecto}/documents/{doc_type}", cookie=self.sa)
        assert s == 200, f"GET doc: {s} {js}"
        return js["content_fingerprint"]

    def ronda(self, proyecto, doc_type="HLRA"):
        base = f"/projects/{proyecto}/documents/{doc_type}"
        s, js = pedir("POST", f"{base}/close-review", {"pin": PIN}, cookie=self.drp["cookie"])
        assert s == 200, f"close-review: {s} {js}"
        s, js = pedir("POST", f"{base}/approval-round", {"signers": [
            {"user_id": self.cli["uid"], "role_label": "Revisor", "sign_order": 1},
            {"user_id": self.drp["uid"], "role_label": "Aprobador", "sign_order": 2}]}, cookie=self.drp["cookie"])
        assert s == 200, f"approval-round: {s} {js}"


def firmar_revision(m, proyecto, huella, doc_type="HLRA", quien="cli"):
    u = m.cli2 if quien == "cli2" else m.cli
    return pedir("POST", f"/projects/{proyecto}/documents/{doc_type}/review-signatures",
                 {"pin": PIN, "role_label": "Revisor", "content_fingerprint": huella}, cookie=u["cookie"])


def firmar_aprobacion(m, proyecto, huella, quien="cli", doc_type="HLRA"):
    u = m.cli if quien == "cli" else m.drp
    cuerpo = {"pin": PIN, "justification_text": "Apruebo el contenido", "content_fingerprint": huella}
    if quien == "drp":
        cuerpo["pdf_base64"] = PDF_B64
    return pedir("POST", f"/projects/{proyecto}/documents/{doc_type}/approval-round/sign", cuerpo, cookie=u["cookie"])


# ------------------------------------------------------------------ pasos
def paso_a():
    arrancar_app()
    esperadas = set(re.findall(r"CREATE TABLE IF NOT EXISTS (rf_\w+)",
                               open(os.path.join(RAIZ_FIRMAS, "app", "schema.sql"), encoding="utf-8").read()))
    hay = {r[0] for r in sql("SELECT table_name FROM information_schema.tables WHERE table_schema='public'")}
    faltan = sorted(esperadas - hay)
    anotar("a", "esquema: todas las tablas rf_* creadas", not faltan and len(esperadas) > 10,
           f"{len(esperadas)} esperadas, faltan: {faltan or 'ninguna'}")
    log = leer_log()
    ddl = [ln for ln in log.splitlines() if "DDL warning" in ln or "Traceback" in ln]
    anotar("a", "arranque sin avisos de DDL ni Traceback en el log", not ddl, "; ".join(ddl[:3]))


def paso_b():
    m = Mundo()
    p = "ens-basico"
    huella = m.documento(p)
    ok = True
    det = []

    def chk(nombre, res, esperado=200):
        nonlocal ok
        if res[0] != esperado:
            ok = False
            det.append(f"{nombre}: {res[0]} {str(res[1])[:120]}")
        return res

    chk("crear proyecto", pedir("POST", "/projects", {"id": "ens-extra"}, cookie=m.sa))
    chk("sesion", pedir("GET", "/auth/session", cookie=m.sa))
    chk("listar proyectos", pedir("GET", "/projects", cookie=m.sa))
    chk("listar documentos", pedir("GET", f"/projects/{p}/documents", cookie=m.sa))
    chk("firma de revision", firmar_revision(m, p, huella))
    r = chk("listar firmas de revision", pedir("GET", f"/projects/{p}/documents/HLRA/review-signatures", cookie=m.cli["cookie"]))
    if r[0] == 200 and len(r[1].get("signatures", [])) != 1:
        ok = False
        det.append("firmas de revision != 1")
    m.ronda(p)
    chk("estado de la ronda", pedir("GET", f"/projects/{p}/documents/HLRA/approval-round", cookie=m.sa))
    chk("firma aprobacion (cliente)", firmar_aprobacion(m, p, huella, "cli"))
    chk("firma aprobacion (sellado DRP)", firmar_aprobacion(m, p, huella, "drp"))
    r = chk("documento sellado", pedir("GET", f"/projects/{p}/documents/HLRA", cookie=m.sa))
    if r[0] == 200 and not r[1].get("locked", r[1].get("document", {}).get("locked", True)):
        ok = False
        det.append("el documento no quedo sellado")
    chk("libro de firmas", pedir("GET", f"/projects/{p}/signature-book", cookie=m.sa))
    chk("dossier", pedir("GET", f"/projects/{p}/dossier", cookie=m.sa))
    chk("people-book", pedir("GET", f"/projects/{p}/documents/HLRA/people-book", cookie=m.sa))
    chk("audit-log", pedir("GET", f"/projects/{p}/audit-log", cookie=m.sa))
    anotar("b", "recorrido de rutas principales (login, proyecto, documento, revision, firma, libro, estado)",
           ok, "; ".join(det))


def paso_c():
    arrancar_app()
    m = Mundo()
    picos = []
    parar = threading.Event()

    def muestrear():  # pico REAL de conexiones durante las rafagas, no solo al final
        while not parar.is_set():
            try:
                picos.append(conexiones_app())
            except Exception:
                pass
            time.sleep(0.05)

    hilo = threading.Thread(target=muestrear, daemon=True)
    hilo.start()
    r1 = rafaga(lambda i: pedir("GET", "/projects", cookie=m.sa), 60)
    e1 = errores(r1)
    anotar("c", "60 pedidos concurrentes: ningun error", not e1,
           f"{len(e1)} con error ({sorted({r[0] for r in e1})}); {str(e1[0][1])[:100] if e1 else ''}")
    with ThreadPoolExecutor(max_workers=48) as ex:
        r2 = list(ex.map(lambda i: pedir("GET", f"/projects/ens-nada/documents" if i % 3 else "/projects", cookie=m.sa),
                         range(300)))
    e2 = errores(r2, aceptados=(200, 404))
    parar.set()
    hilo.join()
    pico = max(picos or [0])
    anotar("c", "300 pedidos desde 48 hilos: ningun 5xx", not [r for r in r2 if r[0] == 0 or r[0] >= 500],
           f"{len([r for r in r2 if r[0] == 0 or r[0] >= 500])} con 5xx/red")
    anotar("c", f"conexiones de la app no superan el maximo del pool ({POOL_MAX})", pico <= POOL_MAX, f"pico={pico}")
    fin = time.time() + 12
    ocioso = conexiones_app()
    while ocioso > 3 and time.time() < fin:
        time.sleep(1)
        ocioso = conexiones_app()
    anotar("c", "ocioso: las conexiones vuelven al pool (<=3 abiertas)", ocioso <= 3, f"abiertas={ocioso}")
    anotar("c", "ninguna conexion en 'idle in transaction'", conexiones_app("idle in transaction") == 0)


def _sondeo_post_falla(m, etiqueta, tolerados):
    """Despues de matar conexiones: secuencial (mismo hilo de trabajo) + concurrente. La segunda ronda debe ser limpia."""
    sec = [pedir("GET", "/projects", cookie=m.sa) for _ in range(25)]
    e_sec = errores(sec)
    con = rafaga(lambda i: pedir("GET", "/projects", cookie=m.sa), 15)
    e_con = errores(con)
    sec2 = [pedir("GET", "/projects", cookie=m.sa) for _ in range(25)]
    e_sec2 = errores(sec2)
    ok = len(e_sec) <= tolerados and not e_con and not e_sec2
    anotar("d", etiqueta, ok,
           f"errores: secuencial={len(e_sec)} (tolerados<={tolerados}), concurrente={len(e_con)}, "
           f"secuencial posterior={len(e_sec2)}; ej: {str((e_sec or e_con or e_sec2 or [(0, '')])[0][1])[:110]}")


def paso_d():
    arrancar_app()
    m = Mundo()
    rafaga(lambda i: pedir("GET", "/projects", cookie=m.sa), 15)  # calienta hilos y conexiones (<pool)
    time.sleep(0.5)
    matadas = matar_conexiones_app()
    _sondeo_post_falla(m, f"conexiones terminadas con pg_terminate_backend ({matadas}): el pedido siguiente responde",
                       tolerados=max(matadas, 1))
    # reinicio del contenedor
    arrancar_app()
    m = Mundo()
    rafaga(lambda i: pedir("GET", "/projects", cookie=m.sa), 15)
    sh(["docker", "restart", "-t", "3", PG])
    esperar_pg()
    _sondeo_post_falla(m, "reinicio del contenedor de Postgres: el pedido siguiente responde", tolerados=15)


def paso_e():
    arrancar_app()
    m = Mundo()
    # Errores dentro de rutas que escriben: carrera de unicidad (mismo proyecto y misma firma, a la vez).
    rafaga(lambda i: pedir("POST", "/projects", {"id": "ens-dup"}, cookie=m.sa), 12)
    huella = m.documento("ens-sucia")
    rafaga(lambda i: firmar_revision(m, "ens-sucia", huella), 6)
    sec = [pedir("GET", "/projects", cookie=m.sa) for _ in range(40)]
    con = rafaga(lambda i: pedir("GET", f"/projects/ens-sucia/documents", cookie=m.sa), 30)
    mal = errores(sec) + errores(con)
    anotar("e", "tras errores en rutas que escriben, los pedidos siguientes responden bien", not mal,
           f"{len(mal)} con error; ej: {str(mal[0][1])[:110] if mal else ''}")
    anotar("e", "ninguna conexion queda 'idle in transaction' ni 'idle in transaction (aborted)'",
           conexiones_app("idle in transaction") + conexiones_app("idle in transaction (aborted)") == 0)
    # Deterministico y en proceso: una transaccion abortada no sobrevive al pedido siguiente.
    script = r"""
import contextvars, threading, sys
from app import db
if not hasattr(db, "begin_request_scope"):
    print("OMITIDO"); sys.exit(0)
import psycopg2.extensions as ext
tok = db.begin_request_scope()
ctx = contextvars.copy_context()
def trabajo():
    c = db.get_db()
    c.execute("BEGIN")
    try:
        c.execute("INSERT INTO rf_users (id) VALUES (NULL)")
    except Exception:
        pass
t = threading.Thread(target=ctx.run, args=(trabajo,)); t.start(); t.join()
db.end_request_scope(tok)
try:
    ctx.run(db.get_db)   # un hilo rezagado con el alcance ya cerrado no puede tomar una conexion huerfana
    cerrado = False
except RuntimeError:
    cerrado = True
usadas = len(db._pg_pool._used)
tok = db.begin_request_scope()
c = db.get_db()
estado = c._raw.info.transaction_status
fila = c.execute("SELECT 1 AS x").fetchone()
db.end_request_scope(tok)
print("OK" if cerrado and usadas == 0 and estado == ext.TRANSACTION_STATUS_IDLE and fila["x"] == 1 else f"MAL cerrado={cerrado} usadas={usadas} estado={estado}")
"""
    r = subprocess.run([sys.executable, "-c", script], cwd=RAIZ_FIRMAS, env=entorno_app(), capture_output=True,
                       text=True, timeout=60)
    salida = (r.stdout.strip().splitlines() or [""])[-1] or r.stderr.strip()[-200:]
    if salida == "OMITIDO":
        print("  [OMITIDO] e transaccion abortada en proceso: el codigo no tiene alcance por pedido (estado previo al arreglo)")
    else:
        anotar("e", "transaccion abortada dejada abierta por una ruta no pasa al pedido siguiente y un alcance cerrado rechaza get_db() (en proceso)",
               salida == "OK", salida)


def paso_f():
    arrancar_app()
    m = Mundo()
    malos, detalle = 0, []
    eventos_mal, rechazos_mal = [], []
    for i in range(8):
        p = f"ens-doble-rev-{i}"
        huella = m.documento(p)
        res = rafaga(lambda k: firmar_revision(m, p, huella), 4)
        ok200 = [r for r in res if r[0] == 200]
        otros = [r for r in res if r[0] != 200]
        activas = sql("SELECT count(*) FROM rf_review_signatures s JOIN rf_documents d ON d.id=s.document_id "
                      "WHERE d.project_id=%s AND s.invalidated_at IS NULL", [p])[0][0]
        if len(ok200) != 1 or activas != 1 or any(r[0] < 400 or r[0] >= 500 for r in otros):
            malos += 1
            detalle.append(f"rev#{i}: 200={len(ok200)} firmas={activas} otros={sorted(r[0] for r in otros)}")
        ev = _eventos(p, "review_signed")
        if ev != len(ok200):
            eventos_mal.append(f"rev#{i}: firmas 200={len(ok200)} eventos={ev}")
        rech = _eventos(p, "review_sign_rejected")
        if rech != len([r for r in otros if r[0] == 409]):
            rechazos_mal.append(f"rev#{i}: 409={len([r for r in otros if r[0] == 409])} eventos de rechazo={rech}")
    anotar("f", "doble firma de revision simultanea: exactamente una, el resto 4xx limpio (8 intentos x 4)",
           malos == 0, "; ".join(detalle[:3]))
    anotar("f", "cada firma 200 deja exactamente un evento de auditoria", not eventos_mal, "; ".join(eventos_mal[:3]))
    anotar("f", "cada rechazo 409 por carrera deja un evento de auditoria", not rechazos_mal, "; ".join(rechazos_mal[:3]))
    malos, detalle = 0, []
    for i in range(8):
        p = f"ens-doble-apr-{i}"
        huella = m.documento(p)
        m.ronda(p)
        res = rafaga(lambda k: firmar_aprobacion(m, p, huella, "cli"), 4)
        ok200 = [r for r in res if r[0] == 200]
        otros = [r for r in res if r[0] != 200]
        n_firmas = sql("SELECT count(*) FROM rf_people_book_events WHERE project_id=%s AND event_type='approval_signed'",
                       [p])[0][0] if _tiene_columna("rf_people_book_events", "event_type") else len(ok200)
        if len(ok200) != 1 or n_firmas != 1 or any(r[0] < 400 or r[0] >= 500 for r in otros):
            malos += 1
            detalle.append(f"apr#{i}: 200={len(ok200)} eventos={n_firmas} otros={sorted(r[0] for r in otros)}")
    anotar("f", "doble firma de aprobacion simultanea: exactamente una, el resto 4xx limpio (8 intentos x 4)",
           malos == 0, "; ".join(detalle[:3]))


REPS_CARRERA = 25


REPS_PROYECTO = int(os.environ.get("RF_ENSAYO_REPS_PROYECTO", "60"))  # carreras contra borrar proyecto (ventana muy fina)


def _carrera(paso, nombre, preparar, accion_a, accion_b, invariante, reps=None):
    """Repite `reps` veces: prepara datos, dispara a() y b() a la vez, y comprueba el invariante."""
    reps = reps or REPS_CARRERA
    malos, detalle = [], []
    for i in range(reps):
        ctx = preparar(i)
        res = rafaga(lambda k: accion_a(ctx) if k == 0 else accion_b(ctx), 2)
        ra, rb = res
        falla = []
        if ra[0] >= 500 or ra[0] == 0 or rb[0] >= 500 or rb[0] == 0:
            falla.append(f"5xx/red a={ra[0]} b={rb[0]}")
        falla += invariante(ctx, ra, rb)
        if falla:
            malos.append(i)
            detalle.append(f"#{i}: " + "; ".join(falla))
    anotar(paso, nombre + f" ({reps} repeticiones)", not malos,
           f"{len(malos)} violaciones; " + " | ".join(detalle[:3]))


def _firmas_de(proyecto):
    return sql("SELECT count(*) FROM rf_review_signatures s JOIN rf_documents d ON d.id=s.document_id "
               "WHERE d.project_id=%s AND s.invalidated_at IS NULL", [proyecto])[0][0]


def _huerfanas():
    return sql("SELECT count(*) FROM rf_review_signatures s LEFT JOIN rf_documents d ON d.id=s.document_id "
               "WHERE d.id IS NULL")[0][0]


def _inv_firma_vs_borrado(proyecto_de, doc_existe):
    def inv(ctx, rfirma, rborrar):
        p = proyecto_de(ctx)
        f = []
        if rfirma[0] == 200 and rborrar[0] == 200:
            f.append("firma registrada (200) y borrado aceptado (200): firma perdida")
        existe = doc_existe(p)
        firmas = _firmas_de(p)
        if rborrar[0] == 200 and existe:
            f.append("borrado 200 pero el documento sigue")
        if rfirma[0] == 200 and not existe:
            f.append("firma 200 pero el documento no existe")
        if rfirma[0] == 200 and existe and firmas != 1:
            f.append(f"firma 200 pero firmas activas={firmas}")
        if rfirma[0] != 200 and not (400 <= rfirma[0] < 500):
            f.append(f"firma rechazada con {rfirma[0]}")
        if rborrar[0] != 200 and not (400 <= rborrar[0] < 500):
            f.append(f"borrado rechazado con {rborrar[0]}")
        if _huerfanas():
            f.append("firma sin documento")
        return f
    return inv


def _hay_doc(p):
    return sql("SELECT count(*) FROM rf_documents WHERE project_id=%s", [p])[0][0] > 0


def paso_g():
    """Firma vs borrar documento."""
    arrancar_app()
    m = Mundo()

    def preparar(i):
        p = f"ens-g-{i}"
        return {"p": p, "h": m.documento(p)}

    _carrera("g", "firma de revision vs borrar documento: nunca se pierde una firma registrada", preparar,
             lambda c: firmar_revision(m, c["p"], c["h"]),
             lambda c: pedir("DELETE", f"/projects/{c['p']}/documents/HLRA", cookie=m.sa),
             _inv_firma_vs_borrado(lambda c: c["p"], _hay_doc))


def paso_h():
    """Firma vs reabrir."""
    arrancar_app()
    m = Mundo()

    def preparar(i):
        p = f"ens-h-{i}"
        h = m.documento(p, conceder=("drp", "cli", "cli2"))
        s, js = firmar_revision(m, p, h)
        assert s == 200, f"firma previa: {s} {js}"
        return {"p": p, "h": h}

    def inv(ctx, rfirma, rreabrir):
        p = ctx["p"]
        f = []
        if rreabrir[0] != 200 and not (400 <= rreabrir[0] < 500):
            f.append(f"reabrir {rreabrir[0]}")
        if rfirma[0] != 200 and not (400 <= rfirma[0] < 500):
            f.append(f"firma {rfirma[0]}")
        el = sql("SELECT edit_locked FROM rf_documents WHERE project_id=%s", [p])[0][0]
        activas = _firmas_de(p)
        if activas > 0 and not el:
            f.append(f"{activas} firma(s) activa(s) con el documento editable (edit_locked=0)")
        if rfirma[0] == 200 and rreabrir[0] == 200:
            # la firma de cli2 es valida solo si ocurrio DESPUES de reabrir (entonces hay exactamente 1 activa)
            if activas not in (0, 1):
                f.append(f"firmas activas={activas}")
        return f

    _carrera("h", "firma de revision vs reabrir: nunca queda una firma activa sobre un documento editable", preparar,
             lambda c: firmar_revision(m, c["p"], c["h"], quien="cli2"),
             lambda c: pedir("POST", f"/projects/{c['p']}/documents/HLRA/reopen", {"reason": "ensayo"}, cookie=m.sa),
             inv)


def paso_i():
    """Firma vs borrar proyecto."""
    arrancar_app()
    m = Mundo()

    def preparar(i):
        p = f"ens-i-{i}"
        return {"p": p, "h": m.documento(p)}

    def inv_base(ctx, rfirma, rborrar):
        f = _inv_firma_vs_borrado(lambda c: c["p"], _hay_doc)(ctx, rfirma, rborrar)
        if rborrar[0] == 200 and sql("SELECT count(*) FROM rf_projects WHERE id=%s", [ctx["p"]])[0][0]:
            f.append("proyecto borrado (200) pero la fila sigue")
        return f

    _carrera("i", "firma de revision vs borrar proyecto: nunca se pierde una firma registrada", preparar,
             lambda c: firmar_revision(m, c["p"], c["h"]),
             lambda c: pedir("DELETE", f"/projects/{c['p']}", cookie=m.sa),
             inv_base)


def _eventos(proyecto, tipo):
    return sql("SELECT count(*) FROM rf_people_book_events WHERE project_id=%s AND event_type=%s", [proyecto, tipo])[0][0]


def _limpio(res):
    return 400 <= res[0] < 500 or res[0] == 200


def paso_j():
    """Editar vs firmar: la firma nunca queda sobre contenido nuevo."""
    arrancar_app()
    m = Mundo()

    def preparar(i):
        p = f"ens-j-{i}"
        return {"p": p, "h": m.documento(p)}

    def editar(c):
        return pedir("PUT", f"/projects/{c['p']}/documents/HLRA",
                     {"json_data": {"type": "HLRA", "metadata": {"title": "Editado"}, "secciones": []}}, cookie=m.sa)

    def inv(c, rfirma, redit):
        f = []
        if not _limpio(rfirma) or not _limpio(redit):
            f.append(f"estados no limpios firma={rfirma[0]} edicion={redit[0]}")
        if rfirma[0] == 200:
            ahora = pedir("GET", f"/projects/{c['p']}/documents/HLRA", cookie=m.sa)[1].get("content_fingerprint")
            if ahora != c["h"]:
                f.append("firma 200 sobre contenido que ya cambio")
            if redit[0] == 200:
                f.append("edicion 200 y firma 200 a la vez")
        elif redit[0] != 200:
            f.append("ninguna de las dos tuvo efecto")
        return f

    _carrera("j", "editar vs firmar (huella vieja): nunca hay firma sobre contenido nuevo", preparar,
             lambda c: firmar_revision(m, c["p"], c["h"]), editar, inv)


def paso_k():
    """Firma de APROBACION vs reabrir / borrar documento / borrar proyecto."""
    arrancar_app()
    m = Mundo()

    def preparar(prefijo):
        def f(i):
            p = f"ens-{prefijo}-{i}"
            h = m.documento(p)
            m.ronda(p)
            return {"p": p, "h": h}
        return f

    def firma(c):
        return firmar_aprobacion(m, c["p"], c["h"], "cli")

    def inv_reabrir(c, rfirma, rreab):
        f = []
        if not _limpio(rfirma) or not _limpio(rreab):
            f.append(f"estados no limpios firma={rfirma[0]} reabrir={rreab[0]}")
        mal = sql("SELECT count(*) FROM rf_approval_signers s JOIN rf_approval_rounds r ON r.id=s.round_id "
                  "JOIN rf_documents d ON d.id=r.document_id WHERE d.project_id=%s AND s.signed_at IS NOT NULL "
                  "AND s.invalidated_at IS NULL AND r.status<>'open'", [c["p"]])[0][0]
        if mal:
            f.append("firma de aprobacion vigente en una ronda cancelada")
        if rreab[0] == 200:
            ab = sql("SELECT count(*) FROM rf_approval_rounds r JOIN rf_documents d ON d.id=r.document_id "
                     "WHERE d.project_id=%s AND r.status='open'", [c["p"]])[0][0]
            if ab:
                f.append("reabrir 200 pero queda una ronda abierta")
        return f

    _carrera("k", "firma de aprobacion vs reabrir: nunca queda una firma vigente en una ronda cancelada",
             preparar("k1"), firma,
             lambda c: pedir("POST", f"/projects/{c['p']}/documents/HLRA/reopen", {"reason": "ensayo"}, cookie=m.sa),
             inv_reabrir)

    def inv_borrar(c, rfirma, rborrar):
        f = []
        if not _limpio(rfirma) or not _limpio(rborrar):
            f.append(f"estados no limpios firma={rfirma[0]} borrar={rborrar[0]}")
        if rfirma[0] == 200 and rborrar[0] == 200:
            f.append("firma de aprobacion 200 y borrado 200: firma perdida")
        if rborrar[0] == 200 and _hay_doc(c["p"]):
            f.append("borrado 200 pero el documento sigue")
        huerf = sql("SELECT count(*) FROM rf_approval_rounds r LEFT JOIN rf_documents d ON d.id=r.document_id "
                    "WHERE d.id IS NULL")[0][0]
        if huerf:
            f.append("ronda sin documento")
        return f

    _carrera("k", "firma de aprobacion vs borrar documento: nunca se pierde una firma registrada",
             preparar("k2"), firma,
             lambda c: pedir("DELETE", f"/projects/{c['p']}/documents/HLRA", cookie=m.sa), inv_borrar)
    _carrera("k", "firma de aprobacion vs borrar proyecto: nunca se pierde una firma registrada",
             preparar("k3"), firma,
             lambda c: pedir("DELETE", f"/projects/{c['p']}", cookie=m.sa), inv_borrar)


def paso_l():
    """create_approval_round y close_review vs reabrir; doble cierre; borrar proyecto vs documento nuevo."""
    arrancar_app()
    m = Mundo()

    def prep_cerrada(i):
        p = f"ens-l1-{i}"
        h = m.documento(p)
        s, js = pedir("POST", f"/projects/{p}/documents/HLRA/close-review", {"pin": PIN}, cookie=m.drp["cookie"])
        assert s == 200, f"close-review: {s} {js}"
        return {"p": p, "h": h}

    def crear_ronda(c):
        return pedir("POST", f"/projects/{c['p']}/documents/HLRA/approval-round", {"signers": [
            {"user_id": m.cli["uid"], "role_label": "Revisor", "sign_order": 1},
            {"user_id": m.drp["uid"], "role_label": "Aprobador", "sign_order": 2}]}, cookie=m.drp["cookie"])

    def inv_ronda(c, rronda, rreab):
        f = []
        if not _limpio(rronda) or not _limpio(rreab):
            f.append(f"estados no limpios ronda={rronda[0]} reabrir={rreab[0]}")
        r = sql("SELECT d.review_closed_at IS NULL, "
                "(SELECT count(*) FROM rf_approval_rounds r WHERE r.document_id=d.id AND r.status='open'), "
                "(SELECT count(*) FROM rf_approval_signers s JOIN rf_approval_rounds r ON r.id=s.round_id "
                " WHERE r.document_id=d.id) FROM rf_documents d WHERE d.project_id=%s", [c["p"]])[0]
        if r[0] and r[1]:
            f.append("ronda abierta sobre un documento con la revision reabierta")
        if r[1] == 0 and r[2] not in (0, 2):
            f.append(f"firmantes parciales ({r[2]})")
        return f

    _carrera("l", "crear ronda de aprobacion vs reabrir: nunca una ronda abierta sobre un documento reabierto",
             prep_cerrada, crear_ronda,
             lambda c: pedir("POST", f"/projects/{c['p']}/documents/HLRA/reopen", {"reason": "ensayo"}, cookie=m.sa),
             inv_ronda)

    def prep_firmada(i):
        p = f"ens-l2-{i}"
        h = m.documento(p, conceder=("drp", "cli"))
        s, js = firmar_revision(m, p, h)
        assert s == 200
        return {"p": p, "h": h}

    def cerrar(c):
        return pedir("POST", f"/projects/{c['p']}/documents/HLRA/close-review", {"pin": PIN}, cookie=m.drp["cookie"])

    def inv_cierre(c, r1, r2):
        f = []
        if not _limpio(r1) or not _limpio(r2):
            f.append(f"estados no limpios {r1[0]} {r2[0]}")
        # reabrir despues de cerrar deja review_closed_at NULL; reabrir antes y cerrar despues deja el cierre sobre un
        # documento sin firmas activas (contrato actual: cerrar no exige firmas). Lo que no puede pasar es un cierre
        # sin evento ni un evento sin cierre.
        cerrado = sql("SELECT review_closed_at IS NOT NULL FROM rf_documents WHERE project_id=%s", [c["p"]])[0][0]
        ev = _eventos(c["p"], "review_closed")
        if (r1[0] == 200 and ev != 1) or (r1[0] != 200 and ev != 0):
            f.append(f"cierre {r1[0]} con {ev} evento(s)")
        if cerrado and ev == 0:
            f.append("documento cerrado sin evento")
        return f

    _carrera("l", "cerrar la revision vs reabrir: estado y evento coherentes", prep_firmada, cerrar,
             lambda c: pedir("POST", f"/projects/{c['p']}/documents/HLRA/reopen", {"reason": "ensayo"}, cookie=m.sa),
             inv_cierre)

    def prep_nada(i):
        p = f"ens-l3-{i}"
        return {"p": p, "h": m.documento(p)}

    def inv_doble(c, r1, r2):
        f = []
        if sorted([r1[0], r2[0]]) != [200, 409]:
            f.append(f"se esperaba un 200 y un 409, hubo {r1[0]} y {r2[0]}")
        if _eventos(c["p"], "review_closed") != 1:
            f.append("no hay exactamente un evento review_closed")
        return f

    _carrera("l", "doble cierre simultaneo de la revision: exactamente uno", prep_nada, cerrar, cerrar, inv_doble)

    def inv_proy(c, rborrar, rnuevo):
        f = []
        if not _limpio(rborrar) or not _limpio(rnuevo):
            f.append(f"estados no limpios borrar={rborrar[0]} nuevo={rnuevo[0]}")
        hlra = sql("SELECT count(*) FROM rf_documents WHERE project_id=%s AND doc_type='HLRA'", [c["p"]])[0][0]
        docs = sql("SELECT count(*) FROM rf_documents WHERE project_id=%s", [c["p"]])[0][0]
        proy = sql("SELECT count(*) FROM rf_projects WHERE id=%s", [c["p"]])[0][0]
        # Si el borrado fue 200 el documento original no puede seguir. Que despues se cree uno nuevo (orden
        # "borrar y luego cargar") es legitimo, pero entonces el proyecto tiene que existir: nunca un documento sin proyecto.
        if rborrar[0] == 200 and hlra:
            f.append("proyecto borrado (200) pero el documento original sigue")
        if docs and not proy:
            f.append("documento huerfano: el proyecto ya no existe")
        if rborrar[0] != 200 and not hlra:
            f.append("borrado rechazado pero el documento no esta")
        return f

    def prep_proy(i):
        p = f"ens-l4-{i}"
        m.documento(p)
        return {"p": p}

    _carrera("l", "borrar proyecto vs cargar un documento nuevo: sin documentos huerfanos ni 500", prep_proy,
             lambda c: pedir("DELETE", f"/projects/{c['p']}", cookie=m.sa),
             lambda c: pedir("PUT", f"/projects/{c['p']}/documents/URS",
                             {"json_data": {"type": "URS", "metadata": {}, "secciones": []}}, cookie=m.sa),
             inv_proy, reps=REPS_PROYECTO)

    def prep_grant(i):
        p = f"ens-l5-{i}"
        m.documento(p, conceder=())
        return {"p": p}

    def inv_grant(c, rgrant, rborrar):
        f = []
        if not _limpio(rgrant) or not _limpio(rborrar):
            f.append(f"estados no limpios asignar={rgrant[0]} borrar={rborrar[0]}")
        if rborrar[0] == 200:
            n = sql("SELECT count(*) FROM rf_document_access_grants WHERE project_id=%s", [c["p"]])[0][0]
            if n:
                f.append(f"proyecto borrado pero quedan {n} asignacion(es) huerfana(s)")
        return f

    _carrera("l", "asignar acceso vs borrar proyecto: sin asignaciones huerfanas", prep_grant,
             lambda c: pedir("POST", f"/users/{m.cli['uid']}/grants", {"project_id": c["p"], "doc_type": "HLRA"}, cookie=m.sa),
             lambda c: pedir("DELETE", f"/projects/{c['p']}", cookie=m.sa), inv_grant, reps=REPS_PROYECTO)


def _retener_bloqueo(proyecto):
    """Conexion admin que toma FOR UPDATE sobre el documento y no lo suelta hasta cerrar()."""
    c = admin()
    c.autocommit = False
    cur = c.cursor()
    cur.execute("SELECT id FROM rf_documents WHERE project_id=%s FOR UPDATE", [proyecto])
    return c


def paso_m():
    """Bloqueo largo y corte del cliente."""
    arrancar_app()
    m = Mundo()
    p = "ens-m-1"
    h = m.documento(p)
    c = _retener_bloqueo(p)
    t0 = time.time()
    r = firmar_revision(m, p, h)  # timeout del cliente 60 s: tiene que volver mucho antes con un rechazo claro
    dt = time.time() - t0
    c.rollback()
    c.close()
    anotar("m", "bloqueo largo del documento: la firma termina en 409 claro en pocos segundos (sin retener la conexion)",
           r[0] == 409 and dt < 15, f"estado={r[0]} tras {dt:.1f}s; {str(r[1])[:90]}")
    r2 = firmar_revision(m, p, h)
    anotar("m", "liberado el bloqueo, la firma vuelve a funcionar", r2[0] == 200, f"{r2[0]} {str(r2[1])[:80]}")
    # corte del cliente mientras espera
    p2 = "ens-m-2"
    h2 = m.documento(p2)
    c = _retener_bloqueo(p2)
    for _ in range(3):
        cx = http.client.HTTPConnection("127.0.0.1", APP["puerto"], timeout=5)
        cx.request("POST", f"/projects/{p2}/documents/HLRA/review-signatures",
                   body=json.dumps({"pin": PIN, "role_label": "Revisor", "content_fingerprint": h2}),
                   headers={"Content-Type": "application/json", "Cookie": m.cli["cookie"]})
        time.sleep(0.7)
        cx.close()  # el cliente se va mientras la firma espera el bloqueo
    time.sleep(1)
    esperando = conexiones_app("active")
    time.sleep(8)  # pasa el lock_timeout
    c.rollback()
    c.close()
    fin = time.time() + 15
    while time.time() < fin and (conexiones_app("active") or conexiones_app("idle in transaction") or conexiones_app() > 3):
        time.sleep(0.5)
    libres = (conexiones_app("active"), conexiones_app("idle in transaction"), conexiones_app())
    firmas = _firmas_de(p2)
    anotar("m", "cliente cortado mientras la firma espera el bloqueo: la conexion vuelve al pool y no queda nada abierto",
           libres[0] == 0 and libres[1] == 0 and libres[2] <= 3 and firmas == 0,
           f"esperando={esperando}, activas={libres[0]}, idle_in_tx={libres[1]}, abiertas={libres[2]}, firmas={firmas}")
    r3 = rafaga(lambda i: pedir("GET", "/projects", cookie=m.sa), 30)
    anotar("m", "despues del corte la app responde bien", not errores(r3), f"{len(errores(r3))} errores")


def paso_n():
    """La auditoria de la firma es atomica con la firma."""
    arrancar_app()
    m = Mundo()
    sql("SELECT 1")
    c = admin()
    cur = c.cursor()
    cur.execute("ALTER TABLE rf_people_book_events ADD CONSTRAINT rf_ens_sin_firma CHECK (event_type <> 'review_signed') NOT VALID")
    try:
        p = "ens-n-1"
        h = m.documento(p)
        r = firmar_revision(m, p, h)
        firmas, ev = _firmas_de(p), _eventos(p, "review_signed")
        anotar("n", "si no se puede registrar el evento de auditoria, la firma tampoco queda (atomicas)",
               firmas == ev == 0, f"estado={r[0]} firmas={firmas} eventos={ev}")
    finally:
        cur.execute("ALTER TABLE rf_people_book_events DROP CONSTRAINT rf_ens_sin_firma")
        c.close()
    p = "ens-n-2"
    h = m.documento(p)
    r = firmar_revision(m, p, h)
    anotar("n", "sin la falla, la firma deja una firma y un evento", r[0] == 200 and _firmas_de(p) == 1 and _eventos(p, "review_signed") == 1)
    m.ronda(p)
    r = firmar_aprobacion(m, p, h, "cli")
    r2 = firmar_aprobacion(m, p, h, "drp")
    anotar("n", "aprobacion y sellado dejan un evento cada uno", r[0] == 200 and r2[0] == 200
           and _eventos(p, "approval_signed") == 2 and _eventos(p, "document_sealed") == 1,
           f"{r[0]} {r2[0]} approval_signed={_eventos(p, 'approval_signed')} sealed={_eventos(p, 'document_sealed')}")


def paso_o():
    """NUL en textos JSON y clave foranea ajena al documento."""
    arrancar_app()
    m = Mundo()
    s_, js = pedir("POST", "/users", {"username": "nul-prueba", "email": "nul-prueba@example.com",
                                       "display_name": "Ana\u0000 Perez", "role": "cliente"}, cookie=m.sa)
    nombre = sql("SELECT display_name FROM rf_users WHERE username='nul-prueba'")
    anotar("o", "caracter NUL en un texto JSON: no da error interno y se guarda sin el NUL",
           s_ == 200 and bool(nombre) and nombre[0][0] == "Ana Perez", f"estado={s_} guardado={nombre} {str(js)[:80]}")
    # backslash + u0000 escrito como TEXTO (no es un NUL): se conserva
    crudo = ('{"username": "nul-dos", "email": "nul-dos@example.com", '
             '"display_name": "x\\\\u0000y", "role": "cliente"}')
    c = http.client.HTTPConnection("127.0.0.1", APP["puerto"], timeout=30)
    c.request("POST", "/users", body=crudo, headers={"Content-Type": "application/json", "Cookie": m.sa})
    r = c.getresponse()
    r.read()
    c.close()
    nombre2 = sql("SELECT display_name FROM rf_users WHERE username='nul-dos'")
    anotar("o", "el texto literal backslash-u0000 (no es un NUL) se conserva",
           r.status == 200 and bool(nombre2) and nombre2[0][0] == "x\\u0000y", f"estado={r.status} guardado={nombre2}")
    # FK ajena al documento (consent_id inexistente, forzado con un trigger): no es "Documento no encontrado"
    p = "ens-o-1"
    h = m.documento(p)
    cx = admin()
    cur = cx.cursor()
    cur.execute("CREATE OR REPLACE FUNCTION rf_ens_fk() RETURNS trigger AS $$ BEGIN NEW.consent_id := 987654321; "
                "RETURN NEW; END $$ LANGUAGE plpgsql")
    cur.execute("CREATE TRIGGER rf_ens_fk BEFORE INSERT ON rf_review_signatures FOR EACH ROW EXECUTE FUNCTION rf_ens_fk()")
    try:
        r = firmar_revision(m, p, h)
    finally:
        cur.execute("DROP TRIGGER rf_ens_fk ON rf_review_signatures")
        cx.close()
    anotar("o", "violacion de clave foranea ajena al documento no se disfraza de 404 'Documento no encontrado'",
           r[0] == 500 and _firmas_de(p) == 0 and "Documento no encontrado" not in str(r[1]), f"estado={r[0]} {str(r[1])[:80]}")
    r = firmar_revision(m, p, h)
    anotar("o", "tras quitar el trigger la firma funciona", r[0] == 200, f"{r[0]}")
    # variable de lock_timeout mal escrita: no tumba el arranque (defecto + aviso) y el pool tiene los topes de red
    e = entorno_app()
    e["RF_PG_LOCK_TIMEOUT_MS"] = "cinco segundos"
    res = subprocess.run([sys.executable, "-c",
                          "from app import db; db.init_db(); db.get_db().execute('SELECT 1'); "
                          "print(db.LOCK_TIMEOUT_MS, db._pg_pool._kwargs.get('connect_timeout'), "
                          "db._pg_pool._kwargs.get('keepalives'))"],
                         cwd=RAIZ_FIRMAS, env=e, capture_output=True, text=True, timeout=60)
    anotar("o", "RF_PG_LOCK_TIMEOUT_MS mal escrita: arranca con el valor por defecto y avisa; pool con connect_timeout y keepalives",
           res.returncode == 0 and res.stdout.split() == ["5000", "10", "1"] and "RF_PG_LOCK_TIMEOUT_MS" in res.stderr,
           f"salida={res.stdout.strip()!r} aviso={'RF_PG_LOCK_TIMEOUT_MS' in res.stderr} {res.stderr.strip()[-120:]}")

def _tiene_columna(tabla, col):
    return bool(sql("SELECT 1 FROM information_schema.columns WHERE table_name=%s AND column_name=%s", [tabla, col]))


# ------------------------------------------------------------------ principal
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--solo", default="", help="letras de los pasos a correr, p. ej. --solo o (a se corre siempre si hace falta)")
    ap.add_argument("--mantener", action="store_true", help="no borrar el contenedor al terminar")
    args = ap.parse_args()
    args.solo = set(args.solo.replace(',', '')) if args.solo else None
    try:
        import psycopg2  # noqa: F401
    except ImportError:
        print("Falta psycopg2 en este Python (pip install psycopg2-binary).")
        return 2
    print(f"Ensayo Postgres de la Suite de Revision y Firmas ({PG}, 127.0.0.1:{PG_PUERTO})", flush=True)
    try:
        levantar_pg()
        for nombre, fn in (("a) arranque y esquema", paso_a), ("b) recorrido de rutas", paso_b),
                           ("c) agotamiento del pool", paso_c), ("d) conexion muerta", paso_d),
                           ("e) transaccion sucia", paso_e), ("f) doble firma simultanea", paso_f),
                           ("g) firma vs borrar documento", paso_g), ("h) firma vs reabrir", paso_h),
                           ("i) firma vs borrar proyecto", paso_i),
                           ("j) editar vs firmar", paso_j), ("k) firma de aprobacion vs reabrir/borrar", paso_k),
                           ("l) ronda y cierre vs reabrir", paso_l), ("m) bloqueo largo y corte del cliente", paso_m),
                           ("n) auditoria atomica", paso_n),
                           ("o) NUL en textos y clave foranea ajena", paso_o)):
            if args.solo and nombre[0] not in args.solo:
                continue
            print(nombre, flush=True)
            try:
                fn()
            except Exception as exc:
                anotar(nombre[0], "el paso se interrumpio", False, f"{type(exc).__name__}: {str(exc)[:300]}")
        log = leer_log()
        trazas = [ln for ln in log.splitlines() if "Traceback" in ln]
        print(f"(log de la app: {len(trazas)} Traceback; {APP['log'].name if APP['log'] else '-'})")
    finally:
        parar_app()
        if not args.mantener:
            sh(["docker", "rm", "-f", "-v", PG], check=False)
    fallas = [r for r in RESULTADOS if r[2] != "PASA"]
    print(f"{len(RESULTADOS) - len(fallas)} pasan, {len(fallas)} fallan")
    for r in fallas:
        print(f"  FALLA {r[0]} {r[1]} -- {r[3]}")
    return 0 if not fallas else 1


if __name__ == "__main__":
    sys.exit(main())
