# Mapa de seguridad — SMART Validation

Complementa el skill global `security-checklist`. Estas indicaciones tienen prioridad.

| Área | Ubicación |
|------|-----------|
| Servidor principal | `SMART_Validation/server.py` (ThreadingHTTPServer, puerto 11294) |
| Auth / sesión | `_check_auth`, `_pbkdf2_hash` / `_pbkdf2_verify` (600k iter), `_DUMMY_HASH`, cookie `smart_token`, `/auth/login` |
| Rate limit | `_rate_limit`, `_LOGIN_ATTEMPTS`, `_SIGN_ATTEMPTS`, `_GLOBAL_ATTEMPTS`, `_GENERIC_ATTEMPTS` |
| Cabeceras / CSP | helper de headers en `server.py` (busca `Content-Security-Policy`), `Access-Control-Allow-Origin` = `_ALLOWED_ORIGIN` |
| IP del cliente | función que resuelve la IP (ver comentario VULN-03): no tomar el primer valor de `X-Forwarded-For` |
| DB | `SMART_Validation/db_adapter.py`, SQLite `data/smart_validation.db` (sin RLS nativo) |
| Storage | `SMART_Validation/r2_adapter.py` (Cloudflare R2) |
| Analytics | `analytics-service/` (FastAPI, puerto 8765) — debería escuchar solo en 127.0.0.1 |
| Frontend | `SMART_Validation/js/`, `SMART_Validation/*.html` |
| Emails / alertas | Resend (alertas de seguridad del superadmin) |

## Particularidades

- **Modo dev**: `ALLOW_NO_AUTH=true` (DEV.bat / INICIAR.bat) devuelve un usuario admin sin cookie.
  Solo es aceptable si la guarda `not _IS_PROD` sigue en `_check_auth`. Verificarlo en cada cambio
  que toque auth o esos .bat.
- **Roles**: `superadmin`, `admin`, `auditor`, `client`. Un `client` solo accede a proyectos asignados.
  Firmar exige asignación explícita al proyecto/ronda, aunque el perfil sea DRP.
- **Medida 17 (RLS)**: el equivalente es filtrar por `project_id` + asignación en cada query de
  `documents` y tablas relacionadas. Archivos de R2 solo vía URLs firmadas tras chequear permisos.
- **Datos reales de clientes (GxP)**: `data/`, `*.db`, `Proyecto_*RECOVERED.json`, `docs-privados/`
  nunca al repo. Los informes de auditoría van a `security-review/` o `docs-privados/` (sin commitear).
