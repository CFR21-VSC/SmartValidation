"""Limites en memoria (ventana por IP, anti-scanner) y topes de gasto en la base.

Mudado tal cual desde server.py (etapa 2, paso S3). Las tablas (`_LOGIN_ATTEMPTS`, `_BANNED_IPS`, ...) y el
candado `_RATE_LIMIT_LOCK` tienen aca su unico dueño: server.py y los demas modulos reciben el MISMO objeto
(nunca una copia), asi que el candado compartido con las sesiones moviles sigue siendo uno solo.
La unica diferencia de texto: `_budget_take` llama `basedatos._get_db()` (antes `_get_db()`), para que un parche
sobre sv.basedatos llegue.
"""
import sys
import threading
import time

from sv import basedatos

# Rate limiters: ip -> lista de timestamps de intentos
# NEW-01: lock global para hacer las operaciones read-modify-write thread-safe
_RATE_LIMIT_LOCK = threading.Lock()
_LOGIN_ATTEMPTS: dict = {}
_MAX_LOGINS_PER_MIN = 5

_AI_ATTEMPTS: dict = {}
_MAX_AI_PER_MIN = 10          # máximo 10 generaciones AI por IP por minuto

_GENERIC_ATTEMPTS: dict = {}  # para endpoints sensibles genéricos
_SIGN_ATTEMPTS: dict = {}     # rate limit para endpoints de firma con PIN

# Anti-scanner: rate limit global para TODAS las rutas (no solo auth)
_GLOBAL_ATTEMPTS: dict = {}
_FILE_ATTEMPTS: dict = {}
_MAX_FILE_PER_MIN = 600     # lecturas binarias de evidencia (cupo aparte del global)
_SYNC_FOTO_TOKEN: dict = {}     # fotos del celular por sesion movil
_SYNC_FOTO_IP: dict = {}        # fotos del celular por IP
_MAX_GLOBAL_PER_MIN = 200   # legítimo: <4 req/s; un scanner supera 200/min en segundos

# Anti-scanner: IPs baneadas temporalmente (1 hora) por intentar honeypot paths
_BANNED_IPS: dict = {}
_BAN_DURATION = 3600  # 1 hora


_BUDGET_LOCK = threading.Lock()


def _budget_take(budgets: list, n: int = 1) -> "str | None":
    """Consume `n` unidades (una por defecto) de cada presupuesto [(counter_key, period, limit), ...] de forma
    atómica: o entran todos o no se descuenta ninguno. Devuelve None si pasó, o el
    counter_key del presupuesto agotado. Ante un error de base NO deja pasar (devuelve
    "error"): si no se puede contar, no se gasta."""
    with _BUDGET_LOCK:
        try:
            db = basedatos._get_db()
            for key, period, limit in budgets:
                row = db.execute(
                    "SELECT n FROM usage_counters WHERE period=? AND counter_key=?", (period, key)
                ).fetchone()
                if (row["n"] if row else 0) + n > limit:
                    return key
            for key, period, _limit in budgets:
                db.execute(
                    "INSERT INTO usage_counters (period, counter_key, n) VALUES (?,?,?) "
                    "ON CONFLICT(period, counter_key) DO UPDATE SET n = usage_counters.n + ?",
                    (period, key, n, n),
                )
            return None
        except Exception as exc:
            sys.stderr.write(f"[budget] no se pudo contar el consumo, se bloquea: {exc}\n")
            return "error"


def _budget_periods() -> "tuple[str, str]":
    """(día, mes) en UTC, como claves de período."""
    t = time.gmtime()
    return time.strftime("%Y-%m-%d", t), time.strftime("%Y-%m", t)


def _rate_limit(store: dict, ip: str, max_per_min: int) -> bool:
    """Retorna True si el IP puede pasar, False si está limitado.
    Ventana deslizante de 60 segundos. NEW-01: protegido con lock para thread-safety.
    CRIT-3: purga IPs inactivas cuando el store supera 10k entradas (anti-DoS mem)."""
    now = time.time()
    with _RATE_LIMIT_LOCK:
        attempts = [t for t in store.get(ip, []) if now - t < 60]
        if len(attempts) >= max_per_min:
            store[ip] = attempts
            return False
        attempts.append(now)
        store[ip] = attempts
        if len(store) > 10_000:
            dead = [k for k, v in store.items() if not v or now - max(v) > 120]
            for k in dead[:5_000]:
                store.pop(k, None)
        return True
