"""
main.py — Suite de Revisión y Firmas. Servicio FastAPI independiente.

No comparte proceso, base de datos, ni sesión con server.py (Suite de
Validación) — ver docs/suite-revision-firmas-architecture.md.
"""
import os
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from starlette.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from . import config, security
from .sanitize import QuitarNulJSON
from .db import RequestDBScope, get_db, init_db, release_db
from .routers import auth, book, bridge, documents, process_mining, projects, signatures, users
from .routers.documents import me_router
from .routers.projects import audit_router

_HERE = os.path.dirname(os.path.abspath(__file__))
_STATIC_DIR = os.path.join(_HERE, "..", "static")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    bootstrap_superadmin()
    release_db()  # el arranque corre en el hilo del bucle de eventos: no dejarle una conexión retenida para siempre
    yield


app = FastAPI(title="Suite de Revisión y Firmas", lifespan=lifespan)


# Misma política que _add_sec_headers en server.py (Suite de Validación), que usa el mismo
# motor de render (pdfMake + Google Fonts + previews en iframe blob:). Hasta 2026-10-03 este
# servicio no mandaba ninguna cabecera de seguridad -- sin HSTS, la primera visita por
# http:// era interceptable.
_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "img-src 'self' data: blob:; "
    "font-src 'self' data: https://fonts.gstatic.com; "
    "connect-src 'self'; "
    "worker-src blob:; "
    "frame-src 'self' blob:; "
    "frame-ancestors 'self';"
)


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    response = await call_next(request)
    if config.IS_PROD:
        response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = _CSP
    return response


# Compresion de respuestas >= 1 KB (HTML/JS/CSS/JSON de la app). Va ANTES (= mas adentro) que los dos de abajo, asi el
# alcance de base de datos sigue siendo el mas externo. Las cabeceras de seguridad ya estan puestas cuando llega aca.
app.add_middleware(GZipMiddleware, minimum_size=1024)

# Alcance de base de datos por pedido (conexión devuelta al pool al terminar CADA pedido, en el hilo que
# sea). Se agrega el último = el más externo, para que el alcance exista ya en los otros middlewares.
app.add_middleware(QuitarNulJSON)  # PostgreSQL no admite NUL en textos; se quita de todo cuerpo JSON en un solo lugar
app.add_middleware(RequestDBScope)

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(documents.router)
app.include_router(signatures.router)
app.include_router(projects.router)
app.include_router(audit_router)
app.include_router(book.router)
app.include_router(bridge.router)
app.include_router(bridge.project_router)
app.include_router(me_router)
app.include_router(process_mining.router)

app.mount("/app", StaticFiles(directory=_STATIC_DIR, html=True), name="app")

# document-renderer.js pide el logo con una ruta absoluta hardcodeada
# ("/js/validation-suite/assets/logo-drp.png") — no se toca el motor vendorizado
# (se hereda tal cual), así que se monta ese mismo path absoluto acá también.
app.mount("/js", StaticFiles(directory=os.path.join(_STATIC_DIR, "js")), name="engine-js")


@app.get("/")
def root():
    return RedirectResponse(url="/app/login.html")


def bootstrap_superadmin() -> None:
    """Crea la cuenta DRP inicial si no existe, a partir de env vars.
    Mismo patrón que SUPERADMIN_USERNAME en la Suite de Validación, pero
    esta cuenta es completamente independiente de aquella.

    El registro de arranque no escribe el nombre de usuario, el id ni el largo
    de la clave: solo dice si la cuenta ya existia o se creo."""
    if not config.SUPERADMIN_USERNAME or not config.SUPERADMIN_PASSWORD:
        print("[bootstrap] omitido: falta RF_SUPERADMIN_USERNAME o RF_SUPERADMIN_PASSWORD", flush=True)
        return
    try:
        db = get_db()
        existing = db.execute(
            "SELECT id FROM rf_users WHERE username=?", (config.SUPERADMIN_USERNAME,)
        ).fetchone()
        if existing:
            print("[bootstrap] la cuenta de superadmin ya existe, omitido", flush=True)
            return
        now = time.time()
        new_id = str(uuid.uuid4())
        db.execute(
            "INSERT INTO rf_users (id, username, email, display_name, role, is_superadmin, "
            "password_hash, pin_set, is_active, created_at, updated_at) "
            "VALUES (?,?,?,?,?,1,?,0,1,?,?)",
            (
                new_id, config.SUPERADMIN_USERNAME,
                config.SUPERADMIN_EMAIL or f"{config.SUPERADMIN_USERNAME}@drpassurance.local",
                config.SUPERADMIN_DISPLAY, "drp",
                security.pbkdf2_hash(config.SUPERADMIN_PASSWORD), now, now,
            ),
        )
        db.commit()
        print("[bootstrap] cuenta de superadmin creada", flush=True)
    except Exception:
        import traceback
        print("[bootstrap] ERROR creando el superadmin:", flush=True)
        traceback.print_exc()


@app.get("/health")
def health():
    return {"ok": True, "service": "suite-revision-firmas"}
