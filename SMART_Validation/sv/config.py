"""Configuracion del servidor: .env, rutas, variables de entorno y topes constantes.

Este modulo carga el `.env` ANTES de leer ninguna variable de entorno (no pisa las ya definidas) y por eso es el
primero que importa server.py. Mudado tal cual desde server.py (etapa 2, paso S2), salvo que `ROOT_DIR` ahora se
calcula un nivel mas arriba (este archivo vive en sv/) para seguir apuntando a SMART_Validation/.

Los indicadores que las pruebas parchean (`_IS_PROD`, `_AUTH_SECRET`, `_BRIDGE_API_KEY`) se leen SIEMPRE como
`config._IS_PROD` (nunca `from sv.config import _IS_PROD`): una copia por valor no vería el parche.
"""
import os

import evidence_store  # capa de almacenamiento de evidencias (db / disco / R2)

try:
    import r2_adapter as _r2
except ImportError:
    _r2 = None  # type: ignore[assignment]

# Limites de las sesiones moviles (el dict SESSIONS vive en server.py)
SESSION_TTL = 3600  # 1 hora de inactividad: cada uso del celular la renueva (SESSION_MAX_AGE es el tope absoluto)
SESSION_MAX_AGE = 12 * 3600  # 12 horas desde que se abrió: nunca se renueva más allá de esto
MAX_SESSION_BYTES = 50 * 1024 * 1024  # 50 MB — límite acumulado de imágenes por sesión
MAX_PHOTO_BYTES = 15 * 1024 * 1024     # 15 MB por foto
MAX_PHOTOS_PER_SESSION = 200           # SEC-FIX-SYNC04: límite de cantidad de fotos por sesión
MAX_SESSIONS = 200                     # SEC-FIX-DOS005: cota dura del dict SESSIONS


ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # SMART_Validation/ (config vive en sv/)

# Cargar .env en os.environ antes de cualquier os.environ.get() (no sobreescribe vars ya seteadas)
# SV_SIN_DOTENV=1 (solo lo definen las pruebas) hace que el servidor no lea ningun .env: ni aca ni en server._load_dotenv.
SIN_DOTENV = os.environ.get("SV_SIN_DOTENV", "").strip().lower() in ("1", "true", "si", "yes")
_dotenv_path = os.path.join(ROOT_DIR, ".env")
if not SIN_DOTENV and os.path.isfile(_dotenv_path):
    with open(_dotenv_path, encoding="utf-8") as _dotenv_f:
        for _dotenv_line in _dotenv_f:
            _dotenv_line = _dotenv_line.strip()
            if _dotenv_line and not _dotenv_line.startswith("#") and "=" in _dotenv_line:
                _k, _, _v = _dotenv_line.partition("=")
                _k = _k.strip()
                if _k and _k not in os.environ:
                    os.environ[_k] = _v.strip()

# ── Persistent storage (SQLite + filesystem) ──────────────────────────────────
# Local: <repo>/data/   Docker/Railway: /data  (DATA_DIR env var overrides)
DATA_DIR     = (os.environ.get("DATA_DIR") or "").strip() or os.path.join(os.path.dirname(ROOT_DIR), "data")
DB_PATH      = os.path.join(DATA_DIR, "smart_validation.db")
evidence_store.configurar(DATA_DIR, _r2)            # destinos de evidencia: carpeta DATA_DIR/evidencias y R2


# ── Auth ─────────────────────────────────────────────────────────────────────
# Sin AUTH_SECRET_KEY el auth está desactivado (modo dev local).
# En producción Railway setear AUTH_SECRET_KEY + USER*_NAME/HASH/DISPLAY/ROLE.

_AUTH_SECRET = os.environ.get("AUTH_SECRET_KEY", "").strip()
_TOKEN_EXPIRE_H = int(os.environ.get("AUTH_TOKEN_HOURS", "8"))
_IS_PROD = os.environ.get("ENV", "").lower() == "production"
_ALLOWED_ORIGIN = os.environ.get("ALLOWED_ORIGIN", "").strip()
_ALLOWED_ORIGIN_EXPLICIT = bool(_ALLOWED_ORIGIN)
if not _ALLOWED_ORIGIN:
    _ALLOWED_ORIGIN = "null" if _IS_PROD else "*"  # ALTA-3: no wildcard en producción
_RESEND_API_KEY      = os.environ.get("RESEND_API_KEY", "").strip()
_FROM_EMAIL          = os.environ.get("FROM_EMAIL", "noreply@smart-validation.app").strip()
_SUPERADMIN_USERNAME = os.environ.get("SUPERADMIN_USERNAME", "").strip().lower()
_ALERT_EMAIL         = os.environ.get("ALERT_EMAIL", "").strip().lower()
# URL pública del servidor (Railway/Render/etc). Si se define, el QR del móvil la usa.
# Ejemplo: PUBLIC_URL=https://smart-validation.up.railway.app
# Railway inyecta RAILWAY_PUBLIC_DOMAIN automáticamente (ej: smartvalidation-production.up.railway.app)
_railway_domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN", "").strip()
_PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/") or (
    f"https://{_railway_domain}" if _railway_domain else ""
)
# Sync habilitado siempre — usado tanto en LAN (HTTP) como en cloud (HTTPS con token)
_SYNC_ENABLED = True

# Bridge servicio-a-servicio con la Suite de Revisión y Firmas (suite-revision-firmas/).
# BRIDGE_API_KEY debe tener el MISMO valor que en las env vars de ese otro servicio.
# Vacío por default a propósito: sin ambas configuradas, _bridge_push_document /
# _bridge_pull_comments devuelven error en vez de intentar una llamada que va a fallar.
_FIRMAS_BASE_URL = os.environ.get("FIRMAS_BASE_URL", "").rstrip("/")
_BRIDGE_API_KEY = os.environ.get("BRIDGE_API_KEY", "").strip()

# VULN-08: clave HMAC para hashes del audit trail (Validation Book)
# Usar AUDIT_HMAC_KEY dedicada o caer en AUTH_SECRET_KEY como mínimo.
# Sin clave, un atacante con acceso a la DB puede recalcular hashes y falsificar el ledger.
_AUDIT_HMAC_KEY = (os.environ.get("AUDIT_HMAC_KEY", "").strip() or _AUTH_SECRET).encode()
if not _AUDIT_HMAC_KEY:
    # SEC-FIX-SEC05: no usar clave hardcodeada — sin clave el audit HMAC queda sin firma
    print("[WARN] AUDIT_HMAC_KEY no configurada. El Validation Book no tendrá firma HMAC verificable.")
    _AUDIT_HMAC_KEY = b""

# PIN: longitud mínima unificada en todos los paths (VULN-04)
_PIN_MIN_LEN = 6
_PIN_MAX_LEN = 8

# Lockout por cuenta: bloqueo tras N intentos fallidos consecutivos
_MAX_FAILED_LOGINS = 5    # intentos fallidos antes de bloquear
_LOCKOUT_SECONDS   = 900  # 15 minutos de bloqueo

# B5: field-length caps — SQLite TEXT has no inherent limit; enforce at application layer
_MAX_USERNAME_LEN   = 50
_MAX_DISPLAYNAME_LEN = 100
_MAX_EMAIL_LEN      = 254   # RFC 5321 maximum
_MAX_PROJNAME_LEN   = 200
_MAX_FIELD_LEN      = 200   # generic cap for system_name / system_type / cliente etc.


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return default


_AI_ENABLED               = os.environ.get("AI_ENABLED", "true").strip().lower() != "false"
_AI_DAILY_LIMIT           = _env_int("AI_DAILY_LIMIT", 60)            # generaciones/día, todo el sistema
_AI_DAILY_LIMIT_PER_USER  = _env_int("AI_DAILY_LIMIT_PER_USER", 30)   # generaciones/día por usuario
_AI_MONTHLY_LIMIT         = _env_int("AI_MONTHLY_LIMIT", 400)         # generaciones/mes, todo el sistema
# Turnos del mapeador de procesos (Mapi): cupos propios; no descuentan de los de generacion de documentos (AI_*).
MAPEADOR_TURNOS_DIA_USUARIO = _env_int("MAPEADOR_TURNOS_DIA_USUARIO", 300)   # turnos/dia por usuario
MAPEADOR_TURNOS_DIA         = _env_int("MAPEADOR_TURNOS_DIA", 1000)          # turnos/dia, todo el sistema
MAPEADOR_TURNOS_MES         = _env_int("MAPEADOR_TURNOS_MES", 10000)         # turnos/mes, todo el sistema
# Tandas del redactor de URS: cupos propios (un URS tiene muchas tandas); no descuentan de los de generacion de documentos (AI_*).
REDACTOR_URS_TANDAS_DIA_USUARIO = _env_int("REDACTOR_URS_TANDAS_DIA_USUARIO", 200)   # tandas/dia por usuario
REDACTOR_URS_TANDAS_DIA         = _env_int("REDACTOR_URS_TANDAS_DIA", 600)           # tandas/dia, todo el sistema
REDACTOR_URS_TANDAS_MES         = _env_int("REDACTOR_URS_TANDAS_MES", 6000)          # tandas/mes, todo el sistema
REDACTOR_URS_REVISIONES_POR_MIN = _env_int("REDACTOR_URS_REVISIONES_POR_MIN", 120)   # decisiones y cancelaciones/min por IP
REDACTOR_URS_GUARDADOS_POR_MIN  = _env_int("REDACTOR_URS_GUARDADOS_POR_MIN", 6)      # guardados del URS/min por IP (el guardado llama al motor)
_EMAIL_DAILY_LIMIT        = _env_int("EMAIL_DAILY_LIMIT", 200)        # emails/día, todo el sistema
_NOTIFY_DAILY_LIMIT_PER_USER = _env_int("NOTIFY_DAILY_LIMIT_PER_USER", 20)  # avisos de desvíos/día por usuario
