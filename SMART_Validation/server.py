#!/usr/bin/env python3
"""
Servidor local del Gestor de Evidencias GxP.

Sirve los archivos estaticos de la app y expone endpoints REST para
sincronizar fotos entre la PC y el celular en la misma red WiFi.

Uso:
    python server.py [puerto]

Por defecto escucha en el puerto 11294 y en todas las interfaces (0.0.0.0)
para que dispositivos en la misma red puedan acceder via http://IP-PC:11294
"""

import base64
import collections
import csv
import datetime
import functools
import gzip
import copy
import hashlib
import hmac
import io
import html as _html_mod
import json
import math
import os
import re
import secrets
import socket
import sqlite3
import sys
import threading
import time
import traceback
import urllib.request
import urllib.error
import uuid
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote

import sync_delta  # sincronización por diferencias (módulo puro)
import image_opt  # optimización sin pérdida de imágenes de evidencia + huellas SHA-256
import evidence_store  # capa de almacenamiento de evidencias (db / disco / R2)
from agentes import config as config_agentes, bitacora as _ag_bitacora,arbol_gamp as _ag_arbol, clasificador_gamp as _ag_clasificador, contrato_gamp as _ag_contrato, proveedor as _ag_proveedor, proyecto as _ag_proyecto, lector_documentos as _ag_lector_docs, lector_entrada as _ag_lector_entrada, lector_reduccion as _ag_lector_red, lector_lecturas as _ag_lector_lect, lector_seleccion as _ag_lector_sel, lector_descripcion as _ag_lector_desc  # agentes de IA (solo biblioteca estándar; el SDK se importa al llamar)
from agentes import mapeador_almacen as _mp_almacen, mapeador_procesos as _mp_procesos, mapeador_asignaciones as _mp_asig, mapeador_rutas as _mp_rutas  # MAPEADOR: mapeador de procesos (Mapi)
from agentes import redactor_urs_almacen as _rur_almacen  # REDACTORES: almacen de los redactores (nombre historico)
from agentes import redactor_fuentes_usadas as _rfu  # REDACTORES: registro de las revisiones de cada proceso que uso un documento
from agentes import redactor_base_rutas as _red_rutas, redactor_base_bloqueo as _red_bloqueo  # REDACTORES: rutas genericas por tipo y bloqueo por proyecto cerrado
from agentes import redactor_ira_rutas as _ira_rutas  # IRA: armado por codigo desde la ficha (sin modelo)
from agentes import config as config_agentes, bitacora as _ag_bitacora,arbol_gamp as _ag_arbol, clasificador_gamp as _ag_clasificador, contrato_gamp as _ag_contrato, proveedor as _ag_proveedor, proyecto as _ag_proyecto, lector_documentos as _ag_lector_docs, lector_entrada as _ag_lector_entrada, lector_reduccion as _ag_lector_red, lector_lecturas as _ag_lector_lect, lector_seleccion as _ag_lector_sel, lector_descripcion as _ag_lector_desc, lector_levantamientos as _ag_lector_lev  # agentes de IA (solo biblioteca estándar; el SDK se importa al llamar)
import lector_levantar_rutas as _lev_rutas  # REEDI-PANTALLA: rutas de «Levantar el manual» (modulo propio)
from ficha import almacen as _fi_almacen, esquema as _fi_esquema, propuesta as _fi_propuesta, edicion as _fi_edicion  # ficha del sistema

try:
    import r2_adapter as _r2
except ImportError:
    _r2 = None  # type: ignore[assignment]

# ── Ranuras de importacion del paquete sv/ (etapa 2: ordenar server.py) ─────────────────────────
# Una linea comentada por modulo, en el orden de capas (cada uno solo depende de los de arriba).
# Al mudar un bloque a sv/<modulo>.py se reemplaza SOLO la linea de ese modulo, asi dos pasos
# en paralelo no editan la misma linea. Lo que se re-exporta aca es de solo lectura o son funciones;
# los indicadores mutables (_IS_PROD, _AUTH_SECRET, _HAS_PROJECT_CODE, ...) se leen como modulo.NOMBRE.
from sv import config  # noqa: E402  (primero: carga el .env; indicadores mutables: config._IS_PROD, config._AUTH_SECRET, config._BRIDGE_API_KEY)
from sv.config import (  # noqa: E402  (solo lectura: se re-exportan con los mismos nombres)
    SESSION_TTL, SESSION_MAX_AGE, MAX_SESSION_BYTES, MAX_PHOTO_BYTES, MAX_PHOTOS_PER_SESSION, MAX_SESSIONS, ROOT_DIR, DATA_DIR,
    DB_PATH, _TOKEN_EXPIRE_H, _ALLOWED_ORIGIN, _ALLOWED_ORIGIN_EXPLICIT, _RESEND_API_KEY, _FROM_EMAIL,
    _SUPERADMIN_USERNAME, _ALERT_EMAIL, _PUBLIC_URL, _SYNC_ENABLED, _FIRMAS_BASE_URL, _AUDIT_HMAC_KEY,
    _PIN_MIN_LEN, _PIN_MAX_LEN, _MAX_FAILED_LOGINS, _LOCKOUT_SECONDS, _MAX_USERNAME_LEN, _MAX_DISPLAYNAME_LEN,
    _MAX_EMAIL_LEN, _MAX_PROJNAME_LEN, _MAX_FIELD_LEN, _env_int, _AI_ENABLED, _AI_DAILY_LIMIT,
    _AI_DAILY_LIMIT_PER_USER, _AI_MONTHLY_LIMIT, _EMAIL_DAILY_LIMIT, _NOTIFY_DAILY_LIMIT_PER_USER,
)
from sv.validadores import (  # noqa: E402
    _UUID_RE, _CLI_PROJ_RE, _DOC_TYPE_RE, _WINDOWS_RESERVED_RE,
    _is_valid_uuid, _is_valid_proj_id, _is_valid_doc_type, _safe_filename,
)
from sv import dictamen as _dictamen  # noqa: E402
from sv.basedatos import _get_db, _release_db, _db_rollback_quiet, _contar, _cond_rev  # noqa: E402
from sv.limites import (  # noqa: E402
    _RATE_LIMIT_LOCK, _LOGIN_ATTEMPTS, _MAX_LOGINS_PER_MIN, _AI_ATTEMPTS, _MAX_AI_PER_MIN, _GENERIC_ATTEMPTS,
    _SIGN_ATTEMPTS, _GLOBAL_ATTEMPTS, _MAX_GLOBAL_PER_MIN, _BANNED_IPS, _BAN_DURATION, _BUDGET_LOCK,
    _budget_take, _budget_periods, _rate_limit, _FILE_ATTEMPTS, _MAX_FILE_PER_MIN, _SYNC_FOTO_TOKEN, _SYNC_FOTO_IP,
)
# sv.permisos:
# sv.auditoria:
# sv.documentos_forma:
# sv.esquema:
# sv.accesos:
# sv.codigo_proyecto:
# sv.correo:
# sv.auth:
# sv.seguridad_http:
# sv.firmas:
# sv.analitica:
# sv.documentos:
# sv.sync_movil:
# sv.reportes:
# sv.ia:
# sv.servidor_http:
# sv.evidencia:

# Estado en memoria (no persistente; se pierde al reiniciar el servidor)
SESSIONS = {}





# Esquema final de documents: un documento por (project_id, code); ya NO unico por tipo.
# Los indices (unico por codigo y por tipo) se crean en _ensure_documents_by_code, nunca aca:
# en una base vieja la columna code todavia no existe y SQLite abortaria el script entero.
_DOCUMENTS_TABLE_DDL = """CREATE TABLE IF NOT EXISTS documents (
            id           TEXT PRIMARY KEY,
            project_id   TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            doc_type     TEXT NOT NULL,
            code         TEXT,
            title        TEXT,
            file_name    TEXT,
            version      INTEGER DEFAULT 1,
            rev          INTEGER DEFAULT 1,
            status       TEXT DEFAULT 'draft',
            json_data    TEXT NOT NULL,
            created_by   TEXT,
            created_at   REAL,
            updated_by   TEXT,
            updated_at   REAL
        )"""


def _db_init():
    """Create tables if they don't exist. Called once at startup."""
    db = _get_db()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS projects (
            id           TEXT PRIMARY KEY,
            name         TEXT NOT NULL,
            system_name  TEXT,
            system_type  TEXT,
            gamp_category TEXT,
            cliente      TEXT,
            status       TEXT DEFAULT 'in_progress',
            snapshot_json TEXT,
            created_by   TEXT,
            created_at   REAL,
            updated_at   REAL
        );

        """ + _DOCUMENTS_TABLE_DDL + """;

        CREATE TABLE IF NOT EXISTS audit_events (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id   TEXT,
            doc_type     TEXT,
            username     TEXT,
            action       TEXT,
            detail       TEXT,
            ip           TEXT,
            created_at   REAL
        );

        CREATE TABLE IF NOT EXISTS client_users (
            id           TEXT PRIMARY KEY,
            username     TEXT UNIQUE NOT NULL,
            display_name TEXT,
            pin_hash     TEXT,
            pin_set      INTEGER DEFAULT 0,
            created_by   TEXT,
            created_at   REAL,
            updated_at   REAL
        );

        CREATE TABLE IF NOT EXISTS user_project_access (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id      TEXT NOT NULL REFERENCES client_users(id) ON DELETE CASCADE,
            project_id   TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            access_level TEXT DEFAULT 'read',
            granted_by   TEXT,
            granted_at   REAL,
            UNIQUE(user_id, project_id)
        );

        CREATE TABLE IF NOT EXISTS users (
            id                  TEXT PRIMARY KEY,
            username            TEXT UNIQUE NOT NULL,
            display_name        TEXT,
            email               TEXT,
            password_hash       TEXT,
            pin_hash            TEXT,
            pin_set             INTEGER DEFAULT 0,
            role                TEXT NOT NULL DEFAULT 'client',
            is_active           INTEGER DEFAULT 1,
            is_superadmin       INTEGER DEFAULT 0,
            created_by          TEXT,
            created_at          REAL,
            updated_at          REAL,
            last_login          REAL,
            last_login_ip       TEXT
        );

        CREATE TABLE IF NOT EXISTS project_access (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id      TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            project_id   TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            access_level TEXT DEFAULT 'read',
            granted_by   TEXT,
            granted_at   REAL,
            UNIQUE(user_id, project_id)
        );

        CREATE TABLE IF NOT EXISTS revoked_tokens (
            token_hash  TEXT PRIMARY KEY,
            expires_at  REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_revoked_exp ON revoked_tokens(expires_at);

        CREATE TABLE IF NOT EXISTS auth_sessions (
            nonce       TEXT NOT NULL PRIMARY KEY,
            username    TEXT NOT NULL,
            created_at  REAL NOT NULL,
            ip          TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_auth_sess_user ON auth_sessions(username);

        CREATE TABLE IF NOT EXISTS evidence_images (
            compound_id  TEXT PRIMARY KEY,
            project_id   TEXT NOT NULL,
            data         TEXT NOT NULL,
            size_bytes   INTEGER DEFAULT 0,
            updated_at   REAL
        );
        CREATE INDEX IF NOT EXISTS idx_ev_img_proj ON evidence_images(project_id);

        CREATE TABLE IF NOT EXISTS sync_sessions (
            token        TEXT PRIMARY KEY,
            session_data TEXT NOT NULL,
            project_id   TEXT DEFAULT '',
            created_by   TEXT DEFAULT '',
            created_at   REAL,
            expires_at   REAL
        );
        CREATE INDEX IF NOT EXISTS idx_sync_sess_exp ON sync_sessions(expires_at);

        CREATE TABLE IF NOT EXISTS mobile_photos (
            photo_id      TEXT PRIMARY KEY,
            project_id    TEXT NOT NULL,
            test_id       TEXT NOT NULL,
            client_id     TEXT NOT NULL,
            compound_id   TEXT NOT NULL,
            step          INTEGER,
            sha256        TEXT NOT NULL,
            size_bytes    INTEGER DEFAULT 0,
            meta_json     TEXT DEFAULT '{}',
            status        TEXT NOT NULL DEFAULT 'pending',
            session_ref   TEXT DEFAULT '',
            created_by    TEXT,
            created_at    REAL,
            resolved_by   TEXT,
            resolved_at   REAL,
            resolved_note TEXT
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_mobile_photos_client ON mobile_photos(project_id, client_id);
        CREATE INDEX IF NOT EXISTS idx_mobile_photos_proj ON mobile_photos(project_id, status);

        CREATE TABLE IF NOT EXISTS user_last_project (
            username     TEXT PRIMARY KEY,
            project_id   TEXT NOT NULL,
            updated_at   TEXT
        );

        CREATE TABLE IF NOT EXISTS usage_counters (
            period       TEXT NOT NULL,
            counter_key  TEXT NOT NULL,
            n            INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (period, counter_key)
        );

        CREATE TABLE IF NOT EXISTS test_executions (
            id           TEXT PRIMARY KEY,
            project_id   TEXT NOT NULL,
            test_id      TEXT NOT NULL,
            status       TEXT,
            notes        TEXT,
            observations TEXT,
            evidence_ids TEXT,
            finalized    INTEGER DEFAULT 0,
            executed_by  TEXT,
            executed_at  REAL,
            updated_at   REAL,
            UNIQUE(project_id, test_id)
        );
        CREATE INDEX IF NOT EXISTS idx_te_proj_upd ON test_executions(project_id, updated_at);
        CREATE TABLE IF NOT EXISTS dictamen_confirmaciones (
            project_id   TEXT NOT NULL,
            protocol_id  TEXT NOT NULL,
            value        TEXT NOT NULL,
            proposed     TEXT NOT NULL,
            comment      TEXT,
            base         TEXT NOT NULL,
            confirmed_by TEXT NOT NULL,
            confirmed_at REAL NOT NULL,
            PRIMARY KEY (project_id, protocol_id)
        );
        CREATE TABLE IF NOT EXISTS mapeo_projects (
            id         TEXT PRIMARY KEY,
            name       TEXT NOT NULL,
            owner      TEXT NOT NULL,
            state_json TEXT NOT NULL DEFAULT '{}',
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_mapeo_owner ON mapeo_projects(owner, updated_at);
    """)
    db.commit()

    # Sistema viejo de firma/revisión interno (rondas, firma directa con PIN, Validation
    # Book/People Book) eliminado 2026-09-02 -- todo el circuito de revisión y firma pasa
    # ahora por la Suite de Revisión y Firmas (servicio separado). Se dropean las tablas
    # (datos de prueba, confirmado con el usuario, nada oficial todavía) -- orden: hijos con
    # FK hacia signing_rounds primero, para no chocar con la integridad referencial en
    # Postgres (SQLite no la enforcea por default, pero el orden es inofensivo igual).
    db.executescript("""
        DROP TABLE IF EXISTS signing_round_signers;
        DROP TABLE IF EXISTS round_comments;
        DROP TABLE IF EXISTS validation_book_blocks;
        DROP TABLE IF EXISTS signing_rounds;
        DROP TABLE IF EXISTS document_versions;
        DROP TABLE IF EXISTS invitations;
        DROP TABLE IF EXISTS document_signatures;
        DROP TABLE IF EXISTS doc_comments;
    """)
    db.commit()
    # Documentos que hayan quedado bloqueados en 'for_review'/'approved' por el sistema
    # viejo (ya no existe nada que revierta ese estado) vuelven a 'draft' -- desbloquea
    # inmediatamente cualquier documento atascado.
    db.execute("UPDATE documents SET status='draft' WHERE status IN ('for_review','approved')")
    db.commit()
    # Migraciones en caliente (idempotentes — ignorar si la columna ya existe)
    for _migration in [
        "ALTER TABLE users ADD COLUMN email TEXT",
        # Lockout por cuenta: contador de intentos fallidos y timestamp de bloqueo
        "ALTER TABLE users ADD COLUMN failed_attempts INTEGER DEFAULT 0",
        "ALTER TABLE users ADD COLUMN locked_until REAL",
        # Cambio obligatorio de credenciales en primer acceso
        "ALTER TABLE users ADD COLUMN must_change_password INTEGER DEFAULT 0",
        # Carpeta vinculada al proyecto para sincronización automática desde disco
        "ALTER TABLE projects ADD COLUMN folder_path TEXT",
        # Superadmin: único usuario que puede crear/desactivar otros usuarios
        "ALTER TABLE users ADD COLUMN is_superadmin INTEGER DEFAULT 0",
        # IP del último acceso exitoso — para alertas de login desde nueva ubicación
        "ALTER TABLE users ADD COLUMN last_login_ip TEXT",
        # Snapshot del estado completo del proyecto (JSON) para restaurar en otros browsers
        "ALTER TABLE projects ADD COLUMN snapshot_json TEXT",
        # Revisión del snapshot (control de concurrencia optimista): solo cambia cuando se guarda el
        # snapshot completo, a diferencia de updated_at que también mueven logo/carpeta/etc.
        "ALTER TABLE projects ADD COLUMN snapshot_rev DOUBLE PRECISION",
        # PostgreSQL: corrige la columna si ya se había creado como REAL (4 bytes, redondeaba la revisión).
        # En SQLite esta sentencia falla y se ignora (la columna ya es de doble precisión).
        "ALTER TABLE projects ALTER COLUMN snapshot_rev TYPE DOUBLE PRECISION",
        # Mayor sello (_srev) del snapshot, calculado al escribir: permite que /rev responda sin leer el JSON.
        "ALTER TABLE projects ADD COLUMN snapshot_stamp DOUBLE PRECISION",
        # Huella de cada imagen de evidencia: sha256 de lo guardado y de lo recibido (integridad / ETag)
        "ALTER TABLE evidence_images ADD COLUMN sha256 TEXT",
        "ALTER TABLE evidence_images ADD COLUMN orig_sha256 TEXT",
        # Capa de almacenamiento (paso 1.1): donde vive el contenido y metadatos. storage='db' = en `data`.
        "ALTER TABLE evidence_images ADD COLUMN storage TEXT DEFAULT 'db'",
        "ALTER TABLE evidence_images ADD COLUMN object_key TEXT",
        "ALTER TABLE evidence_images ADD COLUMN mime TEXT",
        "ALTER TABLE evidence_images ADD COLUMN width INTEGER",
        "ALTER TABLE evidence_images ADD COLUMN height INTEGER",
        "ALTER TABLE evidence_images ADD COLUMN created_at DOUBLE PRECISION",
        "ALTER TABLE evidence_images ADD COLUMN created_by TEXT",
        "ALTER TABLE evidence_images ADD COLUMN updated_by TEXT",
        # Paso 1.2: 1 = el servidor recodifico esta imagen antes de dejar de hacerlo (sha256 = lo guardado,
        # orig_sha256 = lo que subio el cliente). No se reescribe ninguna imagen; solo se marca para poder consultarlas.
        "ALTER TABLE evidence_images ADD COLUMN recodificada_antes INTEGER DEFAULT 0",
        # (valor 2 = el servidor la comprimio sin perdida al recibirla; orig_sha256 = la huella de lo que subio el cliente)
        # Logo de la empresa partner/cliente (projects.cliente, ya existente, es el nombre --
        # no se duplica el campo). Cuando hay logo cargado, sale junto al de DRP Assurance en
        # portada/header/footer de TODOS los PDF del proyecto (ver template-base.js). Gateado
        # por la presencia del LOGO (acción explícita), no por `cliente` solo: muchos proyectos
        # ya tienen cliente cargado como dato informativo sin pedir una segunda marca.
        "ALTER TABLE projects ADD COLUMN partner_logo TEXT",
        # Involucrados del proyecto (personas que participaron sin firmar): lista JSON [{nombre, rol}], NULL = nunca cargada.
        "ALTER TABLE projects ADD COLUMN involucrados TEXT",
        # Marca blanca del proyecto: 1 = ningun logo en los PDF, solo el nombre de texto de marca_blanca_nombre. NULL = nunca configurada.
        "ALTER TABLE projects ADD COLUMN marca_blanca INTEGER",
        "ALTER TABLE projects ADD COLUMN marca_blanca_nombre TEXT",
        # Agentes: descripcion del sistema del proyecto, consentimiento de uso de IA y origen/decision de la categoria GAMP.
        "ALTER TABLE projects ADD COLUMN descripcion_sistema TEXT",
        "ALTER TABLE projects ADD COLUMN ia_consent_usuario TEXT",
        "ALTER TABLE projects ADD COLUMN ia_consent_en TEXT",
        "ALTER TABLE projects ADD COLUMN ia_consent_version TEXT",
        "ALTER TABLE projects ADD COLUMN gamp_origen TEXT",
        "ALTER TABLE projects ADD COLUMN gamp_decidida_por TEXT",
        "ALTER TABLE projects ADD COLUMN gamp_decidida_en TEXT",
    ]:
        try:
            db.execute(_migration)
        except Exception:
            pass

    # Marca idempotente de las imagenes que el servidor recodifico ANTES (valor 1). Las comprimidas sin perdida al recibirlas
    # tienen sha256 <> orig_sha256 a proposito, pero llevan marca 2 y la condicion (marca 0) las salta; una imagen
    # reemplazada pasa a 0 o a 2 al guardarse.
    try:
        db.execute("UPDATE evidence_images SET recodificada_antes=1 WHERE COALESCE(recodificada_antes, 0)=0 "
                   "AND sha256 IS NOT NULL AND sha256<>'' AND orig_sha256 IS NOT NULL AND orig_sha256<>'' "
                   "AND sha256<>orig_sha256")
    except Exception:
        pass

    _ag_proyecto.asegurar_columna_origen(db)  # projects.descripcion_origen (sondeo + ALTER; SQLite y PostgreSQL)
    _ensure_project_code_column(db)
    # documents pasa a ser unico por (project_id, code) en vez de por tipo; nunca lanza ni tumba el arranque
    _ensure_documents_by_code(db)

    # Índices de rendimiento (CREATE INDEX IF NOT EXISTS es idempotente)
    db.executescript("""
        CREATE INDEX IF NOT EXISTS idx_audit_project
            ON audit_events(project_id);
        CREATE INDEX IF NOT EXISTS idx_proj_access_project
            ON project_access(project_id);
        CREATE INDEX IF NOT EXISTS idx_audit_created
            ON audit_events(created_at DESC, id DESC);
        CREATE INDEX IF NOT EXISTS idx_audit_proj_created
            ON audit_events(project_id, created_at DESC, id DESC);
        CREATE INDEX IF NOT EXISTS idx_audit_user_created
            ON audit_events(LOWER(username), created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_audit_proj_action
            ON audit_events(project_id, action);
        CREATE INDEX IF NOT EXISTS idx_ev_img_proj_cover
            ON evidence_images(project_id, compound_id, size_bytes, sha256);
        CREATE INDEX IF NOT EXISTS idx_doc_proj_type_up
            ON documents(project_id, UPPER(doc_type));
        CREATE INDEX IF NOT EXISTS idx_sync_sess_creator
            ON sync_sessions(created_by, project_id);
    """)
    _ag_bitacora.crear_tabla(db)  # bitácora de corridas de agentes (idempotente; SQLite y PostgreSQL)
    _ag_lector_docs.crear_tabla(db)  # documentos del lector de manuales (idempotente; SQLite y PostgreSQL)
    _ag_lector_lect.crear_tabla(db)  # lecturas de Reedi y reservas del tope de gasto (hija de documentos y proyectos)
    _ag_lector_sel.crear_tabla(db)   # seleccion de secciones por documento
    _mp_almacen.crear_tabla(db)      # MAPEADOR: revisiones del mapa y libro de turnos
    _mp_procesos.crear_tabla(db)     # MAPEADOR: procesos, areas y version de la lista (migra los mapas existentes a PR1)
    _mp_asig.crear_tabla(db)         # MAPEADOR: pertenencia funcion-proceso (siembra PR1 desde los pasos del mapa)
    _rur_almacen.crear_tablas(db)    # REDACTORES: trabajos, items y libro de reservas (genericos, con tipo)
    _rfu.crear_tabla(db)             # REDACTORES: fuentes usadas por cada documento (append-only)
    try:
        _rur_almacen.migrar_desde_urs(db)   # copia lo de redactor_urs_* si hubiera (idempotente; antes de recuperar_al_arrancar)
    except Exception as _e_mig:   # una falla de la copia no tira el arranque; nunca se imprime el mensaje (podria traer texto)
        print(f"[REDACTORES] no se pudo migrar lo de la version anterior ({type(_e_mig).__name__})")
        _db_rollback_quiet(db)
    _ag_lector_lev.crear_tablas(db)  # REEDI-PANTALLA: levantamientos del manual, su texto mientras se puede continuar y las decisiones
    _fi_almacen.crear_tabla(db)  # revisiones de la ficha del sistema (idempotente; SQLite y PostgreSQL)
    _backfill_snapshot_stamp(db)


def _backfill_snapshot_stamp(db):
    """Calcula projects.snapshot_stamp (mayor sello del snapshot) para las filas que no lo tienen. Idempotente:
    solo toca las que estan en NULL; un fallo se registra y no tumba el arranque (/rev recalcula en ese caso)."""
    try:
        ids = [r["id"] for r in db.execute("SELECT id FROM projects WHERE snapshot_stamp IS NULL").fetchall()]
        for pid in ids:
            row = db.execute("SELECT snapshot_json FROM projects WHERE id=?", (pid,)).fetchone()
            try:
                stamp = sync_delta.max_stamp(json.loads(row["snapshot_json"])) if row and row["snapshot_json"] else 0.0
            except Exception:
                stamp = 0.0
            db.execute("UPDATE projects SET snapshot_stamp=? WHERE id=? AND snapshot_stamp IS NULL", (stamp, pid))
    except Exception as e:
        print(f"[DB] ADVERTENCIA: no se pudo calcular snapshot_stamp ({type(e).__name__})")


# Validadores de identificadores (VULN-12) y nombres de archivo (VULN-09): en sv/validadores.py (importados arriba).


# ── Nucleo de permisos (roles y proyectos privados) ──────────────────────────
# Una sola funcion de decision, decidir(), y un solo metodo de respuesta, SyncHandler._exigir().
# Sin HTTP, falla cerrada. Toda ruta con datos de proyecto decide con ellas.
ROLES_VALIDOS = ("admin", "analyst", "auditor", "client")
ROLES_DE_TRABAJO = frozenset({"admin", "analyst", "auditor"})
ROLES_CON_CLAVE = ROLES_DE_TRABAJO        # usan contrasena; "client" usa PIN
_MSG_ROL_CLIENTE = ("El rol Cliente ya no se asigna: los clientes no ingresan a Alfa "
                    "(su acceso es por Omega). Elegí admin, analyst o auditor.")
TIPOS_PROTOCOLO = frozenset({"PIQ", "POQ", "PPQ", "EVPROT"})

ACCIONES_PROYECTO = frozenset({
    "ver_proyecto", "ver_miembros", "administrar_accesos", "editar_datos_proyecto", "listar_documentos",
    "leer_documentos", "escribir_documentos", "enviar_a_firmas", "leer_ejecucion", "registrar_ejecucion",
    "borrar_ejecuciones", "leer_reporte_ejecuciones", "exportar_proyecto", "borrar_proyecto", "confirmar_dictamen",
    "ver_ficha", "editar_ficha", "confirmar_estado_ficha",
    "emitir_tablero",   # tablero de trazabilidad en Excel: administrador y analista del proyecto
})
ACCIONES_GLOBALES = frozenset({
    "listar_proyectos", "crear_proyecto", "gestionar_usuarios", "ver_auditoria", "configurar_sistema",
    "usar_ia", "usar_analitica", "usar_captura_movil", "usar_mapeo",
})

_ACCIONES_POR_ROL = {
    "admin": frozenset({
        "ver_proyecto", "ver_miembros", "administrar_accesos", "editar_datos_proyecto", "listar_documentos",
        "leer_documentos", "escribir_documentos", "enviar_a_firmas", "leer_ejecucion", "registrar_ejecucion",
        "borrar_ejecuciones", "leer_reporte_ejecuciones", "exportar_proyecto", "confirmar_dictamen",
        "ver_ficha", "editar_ficha", "confirmar_estado_ficha", "emitir_tablero",
        "listar_proyectos", "crear_proyecto", "ver_auditoria", "configurar_sistema", "usar_ia",
        "usar_analitica", "usar_captura_movil", "usar_mapeo",
    }),
    "analyst": frozenset({
        "ver_proyecto", "listar_documentos", "leer_documentos", "leer_ejecucion", "registrar_ejecucion",
        "leer_reporte_ejecuciones", "listar_proyectos", "usar_captura_movil", "ver_ficha", "emitir_tablero",
    }),
    "auditor": frozenset({"ver_proyecto", "leer_reporte_ejecuciones", "listar_proyectos"}),
}
# El superadministrador no trabaja dentro de los proyectos: solo administracion.
_ACCIONES_SUPERADMIN = frozenset({
    "ver_proyecto", "ver_miembros", "administrar_accesos", "editar_datos_proyecto",
    "borrar_proyecto", "listar_proyectos", "crear_proyecto", "gestionar_usuarios", "ver_auditoria",
    "configurar_sistema", "ver_ficha", "editar_ficha",
})
# Exclusivas del superadministrador (se deciden sin consultar el proyecto). administrar_accesos YA NO lo es:
# el administrador la tiene, acotada por rol_destino.
_ACCIONES_SOLO_SUPERADMIN = frozenset({"borrar_proyecto", "gestionar_usuarios"})
# Roles a los que un administrador (no superadministrador) puede dar o quitar acceso.
_ROLES_ASIGNABLES_POR_ADMIN = frozenset({"analyst", "auditor"})

# Claves del snapshot que son datos de proyecto: solo las cambia quien puede escribir_documentos (el analista no).
_CLAVES_SNAPSHOT_DE_PROYECTO = ("systemInfo", "exportConfig", "projectData")

PERMITIDO = "ok"
SIN_SESION = "sin_sesion"
SIN_ACCESO = "sin_acceso"
SIN_PERMISO = "sin_permiso"
SUPERADMIN_SIN_TAREAS = "superadmin_sin_tareas"


def _identidad(user):
    """{"username","role","sa","dev"} de la identidad, o None si no hay identidad utilizable
    (vacia, no dict, o sesion reemplazada). `dev` solo con __dev is True; `sa` solo con sa is True."""
    if not user or not isinstance(user, dict) or user.get("__superseded"):
        return None
    username = user.get("u")
    role = user.get("r")
    return {
        "username": username if isinstance(username, str) else "",
        "role": role if isinstance(role, str) else "",
        "sa": user.get("sa") is True,
        "dev": user.get("__dev") is True,
    }


def _es_miembro(db, username: str, project_id: str) -> bool:
    row = db.execute(
        "SELECT 1 FROM project_access pa JOIN users u ON u.id = pa.user_id "
        "WHERE u.username = ? AND pa.project_id = ? AND u.is_active = 1",
        (username, project_id)).fetchone()
    return bool(row)


def _proyecto_existe(db, project_id: str) -> bool:
    if not isinstance(project_id, str) or not _is_valid_proj_id(project_id):
        return False
    return bool(db.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone())


def decidir(db, user, accion: str, project_id=None, *, doc_type=None, rol_destino=None) -> str:
    """Decision unica de permisos. Devuelve PERMITIDO, SIN_SESION, SIN_ACCESO, SIN_PERMISO o
    SUPERADMIN_SIN_TAREAS. Nunca lanza: ante un error de base falla cerrada.
    rol_destino (solo administrar_accesos): rol del usuario al que se da o quita acceso; el
    administrador solo puede con analyst o auditor. Sin rol_destino la decision para un administrador
    miembro es ok: el manejador debe volver a llamar con el rol real del destinatario antes de escribir."""
    es_proyecto = accion in ACCIONES_PROYECTO
    if not es_proyecto and accion not in ACCIONES_GLOBALES:
        print(f"[PERMISOS] accion desconocida: {accion!r}")
        return SIN_PERMISO
    ident = _identidad(user)
    if ident is None:
        return SIN_SESION
    try:
        if ident["sa"]:
            if accion not in _ACCIONES_SUPERADMIN:
                return SUPERADMIN_SIN_TAREAS
            if es_proyecto and not _proyecto_existe(db, project_id):
                return SIN_ACCESO
            return PERMITIDO
        if accion in _ACCIONES_SOLO_SUPERADMIN:
            return SIN_PERMISO
        efectivo = "admin" if ident["dev"] else ident["role"]
        acciones = _ACCIONES_POR_ROL.get(efectivo)
        if not es_proyecto:
            return PERMITIDO if acciones is not None and accion in acciones else SIN_PERMISO
        if acciones is None or not _proyecto_existe(db, project_id):
            return SIN_ACCESO
        if not ident["dev"] and not _es_miembro(db, ident["username"], project_id):
            return SIN_ACCESO
        if accion not in acciones:
            return SIN_PERMISO
        if efectivo == "analyst" and accion == "leer_documentos":
            if not isinstance(doc_type, str) or doc_type.upper() not in TIPOS_PROTOCOLO:
                return SIN_PERMISO
        if (efectivo == "admin" and accion == "administrar_accesos" and rol_destino is not None
                and rol_destino not in _ROLES_ASIGNABLES_POR_ADMIN):
            return SIN_PERMISO
        return PERMITIDO
    except Exception as e:
        print(f"[PERMISOS] error al decidir {accion!r}: {type(e).__name__}")
        _db_rollback_quiet(db)
        return SIN_ACCESO if es_proyecto else SIN_PERMISO


def autorizado(db, user, accion: str, project_id=None, *, doc_type=None, rol_destino=None) -> bool:
    return decidir(db, user, accion, project_id, doc_type=doc_type, rol_destino=rol_destino) == PERMITIDO


def _proyectos_visibles(db, user):
    """None = todos (superadministrador y modo desarrollo); lista de ids donde es miembro activo para
    administrador, analista y auditor; [] para el resto o ante cualquier error."""
    ident = _identidad(user)
    if ident is None:
        return []
    if ident["sa"] or ident["dev"]:
        return None
    if ident["role"] not in ROLES_DE_TRABAJO:
        return []
    try:
        rows = db.execute(
            "SELECT pa.project_id FROM project_access pa JOIN users u ON u.id = pa.user_id "
            "WHERE u.username = ? AND u.is_active = 1", (ident["username"],)).fetchall()
        return [r["project_id"] for r in rows]
    except Exception as e:
        print(f"[PERMISOS] error al listar proyectos visibles: {type(e).__name__}")
        _db_rollback_quiet(db)
        return []


def _tipos_documento_visibles(user):
    """Tipos de documento que el rol puede leer: TIPOS_PROTOCOLO para el analista; None (sin filtro)
    para quien lee sin restriccion de tipo."""
    ident = _identidad(user)
    if ident is not None and not ident["sa"] and not ident["dev"] and ident["role"] == "analyst":
        return TIPOS_PROTOCOLO
    return None


_RECHAZOS = {
    SIN_SESION: (401, {"ok": False, "error": "No autenticado"}),
    SIN_ACCESO: (404, {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"}),
    SIN_PERMISO: (403, {"ok": False, "reason": "sin_permiso", "error": "Tu rol no permite esta acción."}),
    SUPERADMIN_SIN_TAREAS: (403, {
        "ok": False, "reason": "superadmin_sin_tareas",
        "error": "La cuenta de superadministración no trabaja dentro de los proyectos. "
                 "Para trabajar, entrá con tu cuenta de trabajo."}),
}


def _respuesta_denegada(decision: str):
    """(estado, cuerpo) de un rechazo. Una decision desconocida se trata como sin_permiso (falla cerrada)."""
    estado, cuerpo = _RECHAZOS.get(decision, _RECHAZOS[SIN_PERMISO])
    return estado, dict(cuerpo)


_AUDIT_DETALLE_MAX = 500


def _auditar(db, user, action, project_id=None, doc_type=None, detail="", ip=None):
    """Unico punto para registrar en audit_events (mismas columnas que los INSERT historicos). `user` es el dict de
    sesion (o el nombre). El detalle se recorta (sin contenido de imagenes ni textos largos). Un fallo de la
    auditoria se informa en el registro del servidor pero no tira abajo la operacion ya hecha. True si quedo escrito."""
    nombre = user.get("u") if isinstance(user, dict) else user
    texto = re.sub(r"[\x00-\x1f\x7f]", " ", str(detail or ""))
    if len(texto) > _AUDIT_DETALLE_MAX:
        texto = texto[:_AUDIT_DETALLE_MAX - 3] + "..."
    try:
        db.execute(
            "INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (project_id, doc_type, nombre, action, texto, ip, time.time()))
        return True
    except Exception as exc:
        print(f"[AUDIT] No se pudo registrar {action}: {type(exc).__name__}")
        return False


def _ids_resumen(ids, maximo=6):
    """Lista corta de ids para el detalle de auditoria: los primeros `maximo` y cuantos mas hay."""
    ids = [str(i)[:80] for i in ids]
    txt = ", ".join(ids[:maximo])
    return txt + (f" y {len(ids) - maximo} más" if len(ids) > maximo else "")


_SIN_RESULTADO = ("", "pending", "pendiente", "none", "null")


def _tiene_resultado(status) -> bool:
    return isinstance(status, str) and status.strip().lower() not in _SIN_RESULTADO


def _limpiar_id_evidencia(texto) -> str:
    """Mismo saneado que hace el navegador al armar el compound_id (storage-server.js)."""
    return re.sub(r"[^a-zA-Z0-9_-]", "_", str(texto))


# Eventos de auditoria que cuentan la custodia de las evidencias (los lee el anexo de evidencias, AEX).
_HISTORIA_ACCIONES = ("evidence_upload", "evidence_replace", "evidence_delete", "evidence_delete_all",
                      "execution_finalize", "execution_reopen", "entity_finalized", "entity_reopened",
                      "mobile_photo_incorporate")
_HISTORIA_MAX_EVENTOS = 5000


def _historia_parsear(accion: str, detalle: str, proj_id: str) -> dict:
    """Detalle de un evento de auditoria (texto libre que escribe este mismo archivo) -> datos estructurados.
    No devuelve el texto crudo de los eventos de ejecucion ni de finalizacion (puede nombrar a otra persona: «ejecutor
    anterior ...»). Lo que el detalle no trae (la auditoria recorta a 4 evidencias y a 12 caracteres de cada huella)
    queda sin inventar: `sin_detalle` cuenta las evidencias del evento que no se pueden identificar."""
    d = str(detalle or "")
    pref = _limpiar_id_evidencia(proj_id) + "_"
    out = {}
    if accion in ("evidence_upload", "evidence_replace"):
        m = re.match(r"^(?:Subió|Reemplazó) (\d+) evidencia\(s\): (.*)$", d)
        if not m:
            return {"n": 0, "items": [], "sin_detalle": 0}
        n = int(m.group(1))
        resto = m.group(2)
        corte = re.search(r" \(prueba | \(huella | - subida tardía", resto)
        lista = resto[:corte.start()] if corte else resto
        mas = re.search(r" y (\d+) más$", lista)
        if mas:
            lista = lista[:mas.start()]
        ids = [i for i in lista.split(", ") if re.fullmatch(r"[a-zA-Z0-9_-]{1,300}", i)]
        pares = []
        mh = re.search(r" \(huella (.*?)\)(?: - subida tardía.*)?$", resto)
        if mh and accion == "evidence_replace":
            pares = [p.strip() for p in mh.group(1).split(";") if "->" in p]
        items = []
        for i, corto in enumerate(ids):
            tid = re.match(r"^(.+?)_evidence_.+$", corto)
            item = {"id": pref + corto, "prueba": tid.group(1) if tid else None}
            if accion == "evidence_replace":
                a, _, b = (pares[i] if i < len(pares) else "").partition("->")
                item["huella_anterior"] = a.strip() or None
                item["huella_nueva"] = b.strip() or None
            items.append(item)
        out = {"n": n, "items": items, "sin_detalle": max(0, n - len(items)),
               "tardia": "subida tardía" in d}
    elif accion == "evidence_delete":
        m = re.match(r"^Borró la evidencia (\S+)(?: de la prueba (\S+))?(?: \(huella ([0-9a-f]{1,64})\))?$", d)
        out = {"id": m.group(1) if m else None, "prueba": m.group(2) if m else None,
               "huella": m.group(3) if m else None}
    elif accion == "evidence_delete_all":
        out = {}
    elif accion in ("execution_finalize", "execution_reopen"):
        m = re.match(r"^Prueba (.+?): ", d)
        out = {"prueba": m.group(1) if m else None}
    elif accion in ("entity_finalized", "entity_reopened"):
        m = re.match(r"^(\w+) (.+?): (?:finalizada|reabierta)$", d)
        out = {"tipo": m.group(1) if m else None, "entidad": m.group(2) if m else None}
    elif accion == "mobile_photo_incorporate":
        m = re.match(r"^Incorporó una foto del celular a la prueba (.+?) \(", d)
        out = {"prueba": m.group(1) if m else None}
    if out.get("prueba"):
        out["prueba_id"] = _limpiar_id_evidencia(out["prueba"])
    if out.get("entidad"):
        out["entidad_id"] = _limpiar_id_evidencia(out["entidad"])
    return out


def _evidencia_test_id(proj_id: str, compound_id: str):
    """test_id (saneado) al que pertenece una evidencia: el compound_id es '{proyecto}_{prueba}_evidence_{uid}'.
    None si el id no sigue ese formato."""
    prefijo = _limpiar_id_evidencia(proj_id) + "_"
    cid = str(compound_id)
    if not cid.startswith(prefijo):
        return None
    m = re.match(r"^(.+?)_evidence_.+$", cid[len(prefijo):])
    return m.group(1) if m else None


def _evidencia_es_del_proyecto(proj_id: str, compound_id) -> bool:
    """True si el id de evidencia empieza con el id (saneado) del proyecto. Todo id que arma el cliente es
    '{proyecto}_{prueba}_evidence_{uid}'; una ruta del proyecto no acepta ni borra ids que no cumplan eso."""
    return str(compound_id).startswith(_limpiar_id_evidencia(proj_id) + "_")


def _estado_finalizado(db, proj_id: str) -> dict:
    """Que esta finalizado en el servidor: {'proyecto': bool, 'pruebas': set(ids saneados)}. La regla es la del canal
    snapshot/delta (sync_delta: un registro finalizado es inmutable): manda el snapshot; para las pruebas que el
    snapshot no tiene se usa la fila de test_executions."""
    finalizadas, conocidas, proyecto, referenciadas = set(), set(), False, set()
    pref = _limpiar_id_evidencia(proj_id) + "_"
    row = db.execute("SELECT snapshot_json FROM projects WHERE id=?", (proj_id,)).fetchone()
    if row and row["snapshot_json"]:
        try:
            snap = json.loads(row["snapshot_json"])
        except Exception:
            snap = {}
        if isinstance(snap, dict):
            pd = snap.get("projectData")
            proyecto = bool(pd.get("finalized")) if isinstance(pd, dict) else False
            for t in snap.get("tests") or []:
                if isinstance(t, dict) and t.get("id") is not None:
                    tid = _limpiar_id_evidencia(t["id"])
                    conocidas.add(tid)
                    if t.get("finalized"):
                        finalizadas.add(tid)
                    for ev in t.get("evidences") or []:
                        clave = (ev.get("uid") or ev.get("step")) if isinstance(ev, dict) else None
                        if clave is not None and clave != "":
                            referenciadas.add(_limpiar_id_evidencia(f"{pref}{tid}_evidence_{clave}")[:300])
    for r in db.execute("SELECT test_id, finalized, evidence_ids FROM test_executions WHERE project_id=?",
                        (proj_id,)).fetchall():
        tid = _limpiar_id_evidencia(r["test_id"])
        if tid not in conocidas and r["finalized"]:
            finalizadas.add(tid)
        try:
            ids = json.loads(r["evidence_ids"]) if r["evidence_ids"] else []
        except Exception:
            ids = []
        for i in ids if isinstance(ids, list) else []:
            if isinstance(i, str):
                referenciadas.add(_limpiar_id_evidencia(i)[:300])
    return {"proyecto": proyecto, "pruebas": finalizadas, "referenciadas": referenciadas}


def _borrar_objetos_de_proyecto(proj_id: str) -> "tuple[int, bool]":
    """Borra los objetos de evidencia del proyecto (`ev/{proyecto}/`) del disco y de R2. Tolerante a fallos: la base
    ya quedo bien; devuelve (cantidad borrada, hubo_error)."""
    borrados, error = 0, False
    prefijo = f"{evidence_store.PREFIJO_BASE}/{evidence_store.limpiar(proj_id)}/"
    destinos = ["disk"] + (["r2"] if _r2 is not None and _r2.is_configured() else [])
    for nombre in destinos:
        try:
            borrados += evidence_store.borrar_prefijo(nombre, prefijo)
        except Exception as exc:
            error = True
            print(f"[Evidence] No se pudieron borrar los objetos ({nombre}) del proyecto {proj_id}: {type(exc).__name__}")
    return borrados, error


def _claves_r2_planas(db, proj_id: str) -> "list[str]":
    """Claves de R2 (objetos planos viejos, sin carpeta `ev/`) que figuran en filas de evidencia DE ESTE proyecto:
    el compound_id de la fila (copia de respaldo que se subia con ese nombre), la clave de una fila vieja
    `data='r2:{clave}'` y el `object_key` de una fila con storage 'r2'. La fuente de verdad es la base (por
    project_id), nunca un prefijo de texto del id: 'proj_1_ab' es prefijo de 'proj_1_ab_x'. Hay que llamarla
    ANTES de borrar las filas."""
    claves = []
    for r in db.execute("SELECT compound_id, storage, object_key, SUBSTR(data, 1, 400) AS ini "
                        "FROM evidence_images WHERE project_id=?", (proj_id,)).fetchall():
        claves.append(r["compound_id"])
        if (r["ini"] or "").startswith("r2:"):
            claves.append(r["ini"][3:])
        if (r["storage"] or "db") == "r2" and r["object_key"]:
            claves.append(r["object_key"])
    return list(dict.fromkeys(c for c in claves if c))


def _borrar_r2_plano_de_proyecto(db, proj_id: str, claves: "list[str]") -> "tuple[int, int]":
    """Borra de R2 las claves planas de las filas del proyecto (ver _claves_r2_planas). Devuelve (borradas, pendientes).
    Pendientes: objetos con el prefijo de texto del proyecto que NO tienen fila de ningun proyecto y por eso no se
    sabe de quien son (pueden ser de este, de otro con id que empieza igual o de uno ya borrado): falla cerrado, no se
    borran y se informan. Los que son de otro proyecto (por fila, o porque su clave empieza con el id de otro
    proyecto existente cuyo id es mas largo y empieza con este) se ignoran. Tolerante a fallos de R2."""
    if _r2 is None or not _r2.is_configured():
        return 0, 0
    borradas = 0
    for clave in claves:
        if clave.startswith(evidence_store.PREFIJO_BASE + "/"):
            continue                                  # las claves nuevas se borran por su carpeta (_borrar_objetos_de_proyecto)
        if _r2.delete_image(clave):
            borradas += 1
    propio = _limpiar_id_evidencia(proj_id)
    propias, pendientes = set(claves), 0
    try:
        otros = [_limpiar_id_evidencia(r["id"]) for r in db.execute("SELECT id FROM projects WHERE id<>?", (proj_id,)).fetchall()]
        mas_largos = [o for o in otros if len(o) > len(propio) and o.startswith(propio + "_")]
        for clave in _r2.list_prefix(propio + "_"):
            if clave in propias or any(clave.startswith(o + "_") for o in mas_largos):
                continue
            if db.execute("SELECT 1 FROM evidence_images WHERE compound_id=?", (clave,)).fetchone():
                continue                              # tiene fila (de otro proyecto): no es de este ni queda pendiente
            pendientes += 1
    except Exception as exc:
        print(f"[R2] No se pudo revisar objetos sin fila del proyecto {proj_id}: {type(exc).__name__}")
        pendientes += 1                               # ante la duda se informa como pendiente
    if pendientes:
        print(f"[R2] Proyecto {proj_id}: {pendientes} objeto(s) sin fila no se borraron (no se sabe de que proyecto son)")
    return borradas, pendientes


class _AlmacenamientoCaido(Exception):
    """El objeto de una evidencia guardada fuera de la base no responde y la fila no tiene copia en `data`."""


# Pedidos a las rutas de imagenes desde que arranco el servidor (en memoria): muestran si todavia hay clientes que
# usan las rutas JSON viejas, para decidir su retiro con datos. Se ven en /admin/evidence/storage-status.
_CONTADOR_EVIDENCIA: dict = {}
_CONTADOR_EVIDENCIA_LOCK = threading.Lock()


def _contar_evidencia(nombre: str) -> None:
    with _CONTADOR_EVIDENCIA_LOCK:
        _CONTADOR_EVIDENCIA[nombre] = _CONTADOR_EVIDENCIA.get(nombre, 0) + 1


def _inspeccionar_data_uri(uri):
    """(tipo_real, bytes_estimados) de un data URI de imagen, mirando solo el comienzo del contenido: el tipo sale de
    la FIRMA de los bytes (PNG, JPEG o WebP) y se ignora el tipo declarado. (None, 0) si no es una imagen admitida."""
    if not isinstance(uri, str) or not uri.startswith("data:") or "," not in uri[:200]:
        return None, 0
    cabecera, b64 = uri.split(",", 1)
    if ";base64" not in cabecera:
        return None, 0
    inicio = b64[:32]
    try:
        tipo = evidence_store.tipo_por_firma(base64.b64decode(inicio + "=" * (-len(inicio) % 4), validate=False))
    except Exception:
        return None, 0
    if not tipo:
        return None, 0
    relleno = 2 if b64.endswith("==") else (1 if b64.endswith("=") else 0)
    return tipo, max(0, len(b64) * 3 // 4 - relleno)


def _ejecucion_identica(prev, status, data, evidence_ids, finalized) -> bool:
    """True si lo que llega es igual a lo guardado (reenvio sin cambios): mismo resultado, notas, observaciones,
    evidencias y marca de finalizada."""
    def _t(v):
        return str(v if v is not None else "").strip()
    try:
        ev_prev = json.loads(prev["evidence_ids"]) if prev["evidence_ids"] else []
    except Exception:
        ev_prev = None
    return (_t(prev["status"]) == _t(status) and _t(prev["notes"]) == _t(data.get("notes"))
            and _t(prev["observations"]) == _t(data.get("observations"))
            and ev_prev == (evidence_ids if isinstance(evidence_ids, list) else None)
            and bool(prev["finalized"]) == bool(finalized))


def _ejecucion_igual_exacta(prev, status, data, evidence_ids, finalized) -> bool:
    """True si guardar lo que llega dejaria la fila EXACTAMENTE como esta (autoguardado que reenvia la prueba activa sin
    cambios): mismos valores sin normalizar, mismas evidencias serializadas igual, misma marca y ya con quien ejecuto.
    Es mas estricta que _ejecucion_identica (que ignora espacios): ante la menor duda devuelve False y se escribe."""
    try:
        notas, obs = data.get("notes"), data.get("observations")
        for v in (status, notas, obs):
            if v is not None and not isinstance(v, str):
                return False
        return (prev["status"] == status and prev["notes"] == notas and prev["observations"] == obs
                and prev["evidence_ids"] == json.dumps(evidence_ids)
                and int(prev["finalized"] or 0) == int(finalized)
                and bool(prev["executed_by"]) and prev["executed_at"] is not None)
    except Exception:
        return False


def _evidencia_existe(db, proj_id: str, compound_id: str) -> bool:
    return bool(db.execute("SELECT 1 FROM evidence_images WHERE compound_id=? AND project_id=?",
                           (str(compound_id)[:300], proj_id)).fetchone())


def _evidencias_por_id(db, cids) -> dict:
    """{compound_id: fila} de las filas de evidence_images con esos ids (de CUALQUIER proyecto: compound_id es clave
    global), en consultas `IN (?,...)` por tandas. Los ids que no existen no figuran. Solo se concatenan marcadores,
    nunca valores. Evita una consulta por id en las subidas masivas."""
    cids = list(dict.fromkeys(cids))
    out = {}
    for i in range(0, len(cids), 400):
        tanda = cids[i:i + 400]
        marcas = ",".join("?" for _ in tanda)
        for r in db.execute(
                "SELECT compound_id, project_id, sha256, orig_sha256, size_bytes, storage, object_key, created_at "
                f"FROM evidence_images WHERE compound_id IN ({marcas})", tuple(tanda)).fetchall():
            out[r["compound_id"]] = r
    return out


def _evidencia_bloqueada(estado: dict, proj_id: str, compound_id: str, existe=None):
    """Mensaje de rechazo (409) si la evidencia es de una prueba o de un proyecto finalizado; None si se puede tocar.
    `existe`: None = no admite excepción (borrado); False = es una subida y el servidor todavía no tiene esa imagen:
    se acepta la PRIMERA subida de una imagen que la prueba finalizada ya tenía referenciada (el navegador sube en
    segundo plano y la persona pudo finalizar antes). Reemplazar (True) o agregar una no referenciada se rechaza."""
    cid = str(compound_id)[:300]
    if estado["proyecto"]:
        msg = "El proyecto está finalizado: no se puede subir, cambiar ni borrar evidencia."
    else:
        tid = _evidencia_test_id(proj_id, cid)
        if tid is None or tid not in estado["pruebas"]:
            return None
        msg = (f"La prueba {tid} está finalizada: no se puede subir, cambiar ni borrar su evidencia. "
               "Reabrila primero.")
    if existe is False and cid in estado["referenciadas"]:
        return None
    return msg


def _nombres_superadmin(db) -> frozenset:
    """Usuarios con is_superadmin=1 (activos o no). Una consulta por pedido, no por fila. Si la consulta
    falla la excepcion sube: un 500 es preferible a mostrar a quien no debe el nombre del superadministrador."""
    rows = db.execute("SELECT username FROM users WHERE COALESCE(is_superadmin, 0) = 1").fetchall()
    return frozenset(r["username"] for r in rows if r["username"])


def _enmascarar_actor(valor, user, nombres_sa: frozenset):
    """El superadministrador no figura en las salidas: devuelve `valor` si quien pide es el superadministrador
    o si `valor` no es un superadministrador; None si `valor` es uno."""
    ident = _identidad(user)
    if ident is not None and ident["sa"]:
        return valor
    return None if valor in nombres_sa else valor


def _normalize_doc_status(v) -> str:
    """Unica regla para el estado de un documento que llega del cliente: solo 'draft' o
    'needs_revision'; cualquier otro valor (incluidos 'approved'/'for_review' del sistema viejo
    de firma, vacios o no-string) pasa a 'draft'. La aprobacion vive en la Suite de Firmas."""
    return v if isinstance(v, str) and v in ("draft", "needs_revision") else "draft"


# ── Documentos por codigo: una sola forma de json_data + migracion de esquema ──────────────────
_DOC_CODE_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$')
_DOC_CODE_MAXLEN = 80

# _DOCS_BY_CODE: columnas nuevas presentes y relleno de codigos hecho.
# _DOCS_MULTI_PER_TYPE: ya no hay unicidad por tipo Y existe el indice unico por codigo.
_DOCS_BY_CODE = False
_DOCS_MULTI_PER_TYPE = False

# Columnas de documents en el esquema final (constantes; son las unicas que arma el SQL dinamico).
_DOC_COLUMNS = ("id", "project_id", "doc_type", "code", "title", "file_name", "version", "rev",
                "status", "json_data", "created_by", "created_at", "updated_by", "updated_at")


def _is_valid_doc_code(v) -> bool:
    # fullmatch: con match() el `$` del patron acepta un salto de linea final ("URS-1\n")
    return isinstance(v, str) and bool(_DOC_CODE_RE.fullmatch(v))


def _normalize_doc_payload(obj):
    """(contrato, meta). Desenvuelve UN nivel la envoltura del cliente {type, code, version, title,
    data, fileName, ...} devolviendo el MISMO objeto `data` (sin copiar ni reordenar claves). Si no es
    envoltura, el contrato es el propio objeto y meta == {}. No dict -> (None, {})."""
    if not isinstance(obj, dict):
        return None, {}
    inner = obj.get("data")
    if isinstance(inner, dict) and "secciones" not in obj and "document" not in obj:
        meta = {}
        for src, dst in (("code", "code"), ("title", "title"), ("fileName", "file_name")):
            v = obj.get(src)
            if isinstance(v, str):
                meta[dst] = v
        return inner, meta
    return obj, {}


def _doc_code_of(contrato, doc_type) -> str:
    """document.code -> package.code -> doc_type (mismo criterio que addPackageDoc del cliente)."""
    if isinstance(contrato, dict):
        for k in ("document", "package"):
            sec = contrato.get(k)
            if isinstance(sec, dict):
                c = sec.get("code")
                if isinstance(c, str) and c.strip():
                    return c.strip()
        c = contrato.get("code")  # documentos "esqueleto": el codigo vive en el nivel superior
        if isinstance(c, str) and c.strip():
            return c.strip()
    return doc_type.strip() if isinstance(doc_type, str) else ""


def _doc_title_of(contrato):
    """document.titleEs -> headerTitle -> titleEn; None si no hay ninguno."""
    doc = contrato.get("document") if isinstance(contrato, dict) else None
    if isinstance(doc, dict):
        for k in ("titleEs", "headerTitle", "titleEn"):
            t = doc.get(k)
            if isinstance(t, str) and t.strip():
                return t.strip()
    return None


def _doc_dumps(contrato) -> str:
    """Serializacion unica de json_data (Firmas calcula la huella sobre exactamente esto)."""
    return json.dumps(contrato, ensure_ascii=False)


def _doc_content(row):
    """Contrato normalizado de una fila de documents, o None si json_data no es JSON valido.
    Es el unico lector de json_data que deben usar el resto de las funciones."""
    try:
        raw = row["json_data"]
    except (KeyError, IndexError, TypeError):
        return None
    if not isinstance(raw, str):
        return None
    try:
        obj = json.loads(raw)
    except (ValueError, TypeError):
        return None
    contrato, _meta = _normalize_doc_payload(obj)
    return contrato


def _row_code(row) -> str:
    """Codigo de una fila: la columna code si no esta vacia; si no, el derivado del contenido."""
    try:
        c = row["code"]
    except (KeyError, IndexError, TypeError):
        c = None
    if isinstance(c, str) and c.strip():
        return c
    return _doc_code_of(_doc_content(row) or {}, row["doc_type"])


def _sanitize_doc_code(raw, doc_type) -> str:
    """Fuerza un codigo valido segun _DOC_CODE_RE: caracteres fuera de [A-Za-z0-9._-] -> '-',
    primer caracter alfanumerico, maximo 80. Sin nada util, usa el tipo (o 'DOC')."""
    def _clean(s):
        s = re.sub(r'[^A-Za-z0-9._-]', '-', s if isinstance(s, str) else "")
        s = re.sub(r'^[^A-Za-z0-9]+', '', s)
        return s[:_DOC_CODE_MAXLEN]
    return _clean(raw) or _clean(doc_type) or "DOC"


def _unique_doc_code(code: str, doc_type, taken) -> str:
    """Si `code` ya esta en `taken` (mismo proyecto), agrega -<TIPO> (y -2, -3... si hace falta)."""
    if code not in taken:
        return code
    suffix = "-" + _sanitize_doc_code(doc_type, "DOC")
    cand = code[:_DOC_CODE_MAXLEN - len(suffix)] + suffix
    n = 2
    while cand in taken:
        suf = f"{suffix}-{n}"
        cand = code[:_DOC_CODE_MAXLEN - len(suf)] + suf
        n += 1
    return cand


def _backfill_plan(row, taken):
    """Calcula (sin escribir) los valores a guardar para una fila sin code. `taken` = codigos ya
    usados en el proyecto (se actualiza). Devuelve dict con code, title, file_name, json_data y las
    marcas unwrapped/sanitized/collision/corrupt."""
    doc_type = row["doc_type"]
    plan = {"unwrapped": False, "sanitized": False, "collision": False, "corrupt": False,
            "title": None, "file_name": None, "json_data": None}
    contrato = None
    meta = {}
    try:
        obj = json.loads(row["json_data"]) if isinstance(row["json_data"], str) else None
    except (ValueError, TypeError):
        obj = None
    if obj is not None:
        contrato, meta = _normalize_doc_payload(obj)
    if contrato is None:
        plan["corrupt"] = True
        cand = doc_type if isinstance(doc_type, str) else ""
    else:
        plan["unwrapped"] = contrato is not obj
        plan["json_data"] = _doc_dumps(contrato)
        plan["title"] = _doc_title_of(contrato) or (meta.get("title") or "").strip() or None
        plan["file_name"] = (meta.get("file_name") or "").strip() or None
        mc = (meta.get("code") or "").strip()
        cand = mc if _is_valid_doc_code(mc) else _doc_code_of(contrato, doc_type)
    if not _is_valid_doc_code(cand):
        cand = _sanitize_doc_code(cand, doc_type)
        plan["sanitized"] = True
    code = _unique_doc_code(cand, doc_type, taken)
    plan["collision"] = code != cand
    plan["orig"] = cand
    plan["code"] = code
    taken.add(code)
    return plan


def _heal_null_codes(db, proj_id: str) -> int:
    """Completa code/title de las filas del proyecto con code NULL (insertadas por SQL o por escritores
    que todavia no conocen el codigo). Mismas reglas de saneo y colision que la migracion; no toca
    json_data. Nunca lanza; devuelve cuantas filas completo."""
    n = 0
    try:
        rows = db.execute(
            "SELECT id, doc_type, json_data FROM documents WHERE project_id=? AND code IS NULL",
            (proj_id,)).fetchall()
        if not rows:
            return 0
        taken = {r["code"] for r in db.execute(
            "SELECT code FROM documents WHERE project_id=? AND code IS NOT NULL", (proj_id,)).fetchall()}
        for r in rows:
            plan = _backfill_plan(r, taken)
            db.execute("UPDATE documents SET code=?, title=COALESCE(title, ?) WHERE id=? AND code IS NULL",
                       (plan["code"], plan["title"], r["id"]))
            n += 1
    except Exception as e:
        _db_rollback_quiet(db)
        print(f"[DB] documentos por codigo: no se pudieron completar codigos ({type(e).__name__}): {e}")
    return n


def _backfill_documents_codes(db) -> dict:
    """Relleno unico de code/title/file_name y desenvoltura de json_data, fila por fila en lotes de 50
    (una transaccion por lote). Devuelve los conteos. Lanza si una escritura falla."""
    import db_adapter  # noqa: PLC0415
    order = "created_at, id" if db_adapter.USE_PG else "rowid"
    stats = {"filled": 0, "unwrapped": 0, "sanitized": 0, "collisions": 0, "corrupt": 0}
    ids = [r["id"] for r in db.execute(
        f"SELECT id FROM documents WHERE code IS NULL ORDER BY {order}").fetchall()]   # {order}: constante
    if not ids:
        return stats
    taken_by_proj = {}
    for start in range(0, len(ids), 50):
        db.execute("BEGIN IMMEDIATE")
        try:
            for did in ids[start:start + 50]:
                row = db.execute("SELECT id, project_id, doc_type, json_data FROM documents WHERE id=?",
                                 (did,)).fetchone()
                if row is None:
                    continue
                pid = row["project_id"]
                if pid not in taken_by_proj:
                    taken_by_proj[pid] = {r["code"] for r in db.execute(
                        "SELECT code FROM documents WHERE project_id=? AND code IS NOT NULL",
                        (pid,)).fetchall()}
                plan = _backfill_plan(row, taken_by_proj[pid])
                if plan["json_data"] is not None:
                    db.execute("UPDATE documents SET code=?, title=?, file_name=?, json_data=? WHERE id=?",
                               (plan["code"], plan["title"], plan["file_name"], plan["json_data"], did))
                else:   # JSON corrupto: json_data intacto
                    db.execute("UPDATE documents SET code=? WHERE id=?", (plan["code"], did))
                stats["filled"] += 1
                stats["unwrapped"] += plan["unwrapped"]
                stats["sanitized"] += plan["sanitized"]
                stats["corrupt"] += plan["corrupt"]
                if plan["sanitized"]:
                    print(f"[DB] documentos por codigo: codigo saneado en proyecto {pid}: "
                          f"{plan['orig']!r} (tipo {row['doc_type']})")
                if plan["corrupt"]:
                    print(f"[DB] documentos por codigo: json_data corrupto en proyecto {pid}, "
                          f"tipo {row['doc_type']}: se conserva intacto")
                if plan["collision"]:
                    stats["collisions"] += 1
                    print(f"[DB] documentos por codigo: colision de codigo en proyecto {pid}: "
                          f"{plan['orig']} -> {plan['code']}")
            db.execute("COMMIT")
        except Exception:
            _db_rollback_quiet(db)
            raise
    print("[DB] documentos por codigo: relleno de {filled} filas ({unwrapped} desenvueltas, "
          "{sanitized} saneadas, {collisions} colisiones, {corrupt} corruptas)".format(**stats))
    return stats


def _pg_drop_type_uniques(db) -> list:
    """PostgreSQL: quita la unicidad por (project_id, doc_type): el indice idx_doc_proj_type y las
    restricciones UNIQUE cuyas columnas sean exactamente {project_id, doc_type}. Los nombres salen del
    catalogo (nunca de entrada del usuario) y se citan con comillas dobles. Devuelve los nombres de
    restricciones quitadas."""
    db.execute("DROP INDEX IF EXISTS idx_doc_proj_type")
    rows = db.execute(
        "SELECT c.conname AS conname FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid "
        "WHERE t.relname = 'documents' AND c.contype = 'u' AND pg_table_is_visible(t.oid) "
        "AND (SELECT array_agg(a.attname::text ORDER BY a.attname::text) FROM pg_attribute a "
        "WHERE a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)) = ARRAY['doc_type', 'project_id']"
    ).fetchall()
    dropped = []
    for r in rows:
        name = r["conname"]
        db.execute('ALTER TABLE documents DROP CONSTRAINT "' + str(name).replace('"', '""') + '"')
        dropped.append(name)
    return dropped


def _rebuild_documents_sqlite(db) -> bool:
    """SQLite: respaldo (VACUUM INTO) y reconstruccion de documents sin UNIQUE(project_id, doc_type),
    en una sola transaccion. True si la unicidad por tipo quedo fuera; False si no se reconstruyo
    (respaldo fallido, restos de una corrida vieja o error: la tabla queda como estaba)."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='documents_old_v1'").fetchone():
        print("[DB] documentos por codigo: ADVERTENCIA existe la tabla documents_old_v1 (restos de una "
              "migracion cortada). No se toca nada: requiere intervencion manual.")
        return False
    db.execute("DROP INDEX IF EXISTS idx_doc_proj_type")
    row = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='documents'").fetchone()
    ddl = re.sub(r"\s+", "", (row[0] if row else "") or "").lower()
    if "unique(project_id,doc_type)" not in ddl:
        return True
    # Respaldo ANTES de reconstruir: si falla, no se reconstruye.
    dbfile = ""
    for r in db.execute("PRAGMA database_list").fetchall():
        if r[1] == "main":
            dbfile = r[2] or ""
    if not dbfile:
        print("[DB] documentos por codigo: ADVERTENCIA base sin archivo, no hay donde respaldar: "
              "no se reconstruye la tabla documents (sigue unica por tipo).")
        return False
    backup = os.path.join(os.path.dirname(os.path.abspath(dbfile)),
                          f"respaldo-documentos-por-codigo-{int(time.time())}.db")
    try:
        db.execute("VACUUM INTO ?", (backup,))
        if not (os.path.isfile(backup) and os.path.getsize(backup) > 0):
            raise OSError("respaldo vacio o ausente")
    except Exception as e:
        print(f"[DB] documentos por codigo: ADVERTENCIA el respaldo fallo ({type(e).__name__}): {e}. "
              f"No se reconstruye la tabla documents (sigue unica por tipo).")
        return False
    cols = ", ".join(_DOC_COLUMNS)   # constantes de modulo
    n_before = db.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    # Las bases reales pueden tener documentos huerfanos (project_id sin proyecto: se insertaron con las
    # claves foraneas apagadas). Con foreign_keys=ON la copia fallaria; se apagan SOLO durante la
    # reconstruccion (el PRAGMA no tiene efecto dentro de una transaccion) y se restauran despues.
    # Las filas huerfanas se copian tal cual: no se borra ni se "arregla" ninguna.
    fk_prev = None
    try:
        fk_row = db.execute("PRAGMA foreign_keys").fetchone()
        fk_prev = fk_row[0] if fk_row else None
        if fk_prev:
            db.execute("PRAGMA foreign_keys=OFF")
    except Exception:
        fk_prev = None
    try:
        return _rebuild_documents_tx(db, cols, n_before, backup)
    finally:
        if fk_prev:
            try:
                db.execute("PRAGMA foreign_keys=ON")
            except Exception:
                print("[DB] documentos por codigo: ADVERTENCIA no se pudo reactivar foreign_keys")


def _rebuild_documents_tx(db, cols: str, n_before: int, backup: str) -> bool:
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("DROP INDEX IF EXISTS idx_doc_proj_code")
        db.execute("DROP INDEX IF EXISTS idx_doc_proj_type_nu")
        db.execute("ALTER TABLE documents RENAME TO documents_old_v1")
        db.execute(_DOCUMENTS_TABLE_DDL)
        db.execute(f"INSERT INTO documents ({cols}) SELECT {cols} FROM documents_old_v1")
        n_after = db.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        if n_after != n_before:
            raise RuntimeError(f"la copia tiene {n_after} filas y la original {n_before}")
        db.execute("DROP TABLE documents_old_v1")
        db.execute("COMMIT")
    except Exception as e:
        _db_rollback_quiet(db)
        print(f"[DB] documentos por codigo: ADVERTENCIA la reconstruccion fallo y se revirtio "
              f"({type(e).__name__}): {e}. La tabla documents queda como estaba "
              f"(respaldo: {os.path.basename(backup)}).")
        return False
    print(f"[DB] documentos por codigo: tabla documents reconstruida sin unicidad por tipo "
          f"({n_after} filas, respaldo: {os.path.basename(backup)})")
    try:
        huerfanos = db.execute("SELECT COUNT(*) FROM documents d WHERE NOT EXISTS "
                               "(SELECT 1 FROM projects p WHERE p.id = d.project_id)").fetchone()[0]
        if huerfanos:
            print(f"[DB] documentos por codigo: {huerfanos} documentos sin proyecto (huerfanos) conservados sin cambios")
    except Exception:
        pass
    return True


def _ensure_documents_by_code(db) -> bool:
    """Migra documents a 'un documento por (project_id, code)'. Idempotente y a prueba de fallos: cada
    paso en su propio try/except, nunca lanza ni pierde filas. Fija _DOCS_BY_CODE y
    _DOCS_MULTI_PER_TYPE. Devuelve _DOCS_BY_CODE."""
    global _DOCS_BY_CODE, _DOCS_MULTI_PER_TYPE
    import db_adapter  # noqa: PLC0415
    _DOCS_BY_CODE = False
    _DOCS_MULTI_PER_TYPE = False
    # 1) columnas nuevas
    for col in ("code TEXT", "title TEXT", "file_name TEXT", "rev INTEGER DEFAULT 1", "updated_by TEXT"):
        try:
            db.execute("ALTER TABLE documents ADD COLUMN " + col)   # constantes
        except Exception as e:
            msg = str(e).lower()
            if "duplicate column" not in msg and "already exists" not in msg:
                print(f"[DB] documentos por codigo: ALTER {col.split()[0]} fallo ({type(e).__name__}): {e}")
            _db_rollback_quiet(db)
    try:
        db.execute("SELECT code, rev FROM documents WHERE 1=0").fetchall()
    except Exception as e:
        _db_rollback_quiet(db)
        print(f"[DB] documentos por codigo: ADVERTENCIA las columnas nuevas no existen "
              f"({type(e).__name__}): {e}. Los documentos siguen funcionando por tipo.")
        return False
    # 2) relleno
    try:
        _backfill_documents_codes(db)
    except Exception as e:
        _db_rollback_quiet(db)
        print(f"[DB] documentos por codigo: ADVERTENCIA el relleno de codigos fallo "
              f"({type(e).__name__}): {e}. Los documentos siguen funcionando por tipo.")
        return False
    _DOCS_BY_CODE = True
    # 3) quitar la unicidad por tipo
    type_free = False
    try:
        if db_adapter.USE_PG:
            _pg_drop_type_uniques(db)
            type_free = True
        else:
            type_free = _rebuild_documents_sqlite(db)
    except Exception as e:
        _db_rollback_quiet(db)
        print(f"[DB] documentos por codigo: ADVERTENCIA no se pudo quitar la unicidad por tipo "
              f"({type(e).__name__}): {e}")
    # 4) indices
    code_unique = False
    try:
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_doc_proj_code ON documents(project_id, code)")
        code_unique = True
    except Exception as e:
        _db_rollback_quiet(db)
        try:
            dups = db.execute("SELECT project_id, code, COUNT(*) AS n FROM documents WHERE code IS NOT NULL "
                              "GROUP BY project_id, code HAVING COUNT(*) > 1").fetchall()
            pares = ", ".join(f"({d['project_id']}, {d['code']})" for d in dups)
        except Exception:
            _db_rollback_quiet(db)
            pares = "?"
        print(f"[DB] documentos por codigo: ADVERTENCIA no se pudo crear el indice unico por codigo "
              f"({type(e).__name__}): {e}. Duplicados: {pares}")
    try:
        db.execute("CREATE INDEX IF NOT EXISTS idx_doc_proj_type_nu ON documents(project_id, doc_type)")
    except Exception as e:
        _db_rollback_quiet(db)
        print(f"[DB] documentos por codigo: indice por tipo fallo ({type(e).__name__}): {e}")
    _DOCS_MULTI_PER_TYPE = bool(type_free and code_unique)
    return _DOCS_BY_CODE


_PROJECT_CODE_MAXLEN = 64

# La columna projects.code (codigo del sistema, p. ej. EMQC-001) se agrega en el arranque; si por algun
# motivo no existe, el servidor sigue funcionando sin ella (listas y guardados degradan, sin 500).
_HAS_PROJECT_CODE = True


def _pcode_sel(prefix: str = "") -> str:
    """Fragmento de SELECT para la columna code (constante de modulo, nunca input)."""
    return f"{prefix}code, " if _HAS_PROJECT_CODE else ""




def _ensure_project_code_column(db) -> bool:
    """Agrega projects.code (TEXT, nullable; NULL = no evaluado, '' = sin codigo) y verifica que
    exista con una consulta valida en SQLite y PostgreSQL. Solo se tolera 'la columna ya existe';
    cualquier otro error se registra. Devuelve y fija _HAS_PROJECT_CODE."""
    global _HAS_PROJECT_CODE
    try:
        db.execute("ALTER TABLE projects ADD COLUMN code TEXT")
    except Exception as e:
        msg = str(e).lower()
        if "duplicate column" not in msg and "already exists" not in msg:
            print(f"[DB] migracion projects.code fallo ({type(e).__name__}): {e}")
        _db_rollback_quiet(db)
    try:
        db.execute("SELECT code FROM projects WHERE 1=0").fetchall()
        _HAS_PROJECT_CODE = True
    except Exception as e:
        _db_rollback_quiet(db)
        _HAS_PROJECT_CODE = False
        print(f"[DB] ADVERTENCIA: projects.code no existe ({type(e).__name__}): {e}. "
              f"El servidor sigue sin el codigo de proyecto.")
    return _HAS_PROJECT_CODE


_FLAG_ACCESOS_EXPLICITOS = "accesos_explicitos_v1"
_MIGRACION_GRANTED_BY = "migracion-roles-2026-12"
# Tablas con project_id que pueden quedar con filas huerfanas (constantes: van a SQL dinamico).
_TABLAS_CON_PROJECT_ID = ("evidence_images", "test_executions", "documents", "audit_events", "dictamen_confirmaciones")
_MAX_SIN_MIEMBROS_LOG = 50


def _ensure_schema_flags(db) -> bool:
    """Crea schema_flags (banderas de migraciones de una sola vez). Tolerante: ante un error lo registra,
    devuelve False y el servidor sigue (la migracion que la necesita se reintenta en el proximo arranque)."""
    try:
        db.execute("CREATE TABLE IF NOT EXISTS schema_flags "
                   "(name TEXT PRIMARY KEY, applied_at REAL NOT NULL)")
        return True
    except Exception as e:
        _db_rollback_quiet(db)
        print(f"[DB] ADVERTENCIA: no se pudo crear schema_flags ({type(e).__name__}): {e}")
        return False


def _schema_flag(db, name: str) -> bool:
    return bool(db.execute("SELECT 1 FROM schema_flags WHERE name = ?", (name,)).fetchone())


def _set_schema_flag(db, name: str) -> None:
    db.execute("INSERT INTO schema_flags (name, applied_at) VALUES (?, ?) ON CONFLICT(name) DO NOTHING",
               (name, time.time()))




def _diagnostico_accesos(db) -> dict:
    """Solo informa (nunca lanza): filas con project_id inexistente y proyectos sin ningun miembro de trabajo
    (un proyecto asi solo lo ve el superadministrador, que no trabaja dentro de el)."""
    huerfanas, sin_miembros = {}, []
    for tabla in _TABLAS_CON_PROJECT_ID:
        try:
            n = _contar(db, f"SELECT COUNT(*) AS n FROM {tabla} WHERE project_id IS NOT NULL AND project_id <> '' "
                            "AND project_id NOT IN (SELECT id FROM projects)")
            if n:
                huerfanas[tabla] = n
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[DB] accesos explicitos: no se pudo contar huerfanas de {tabla} ({type(e).__name__})")
    try:
        rows = db.execute(
            "SELECT p.id, p.name FROM projects p WHERE NOT EXISTS ("
            "SELECT 1 FROM project_access pa JOIN users u ON u.id = pa.user_id "
            "WHERE pa.project_id = p.id AND COALESCE(u.is_superadmin, 0) = 0 "
            "AND u.role IN ('admin', 'analyst', 'auditor')) ORDER BY p.created_at, p.id").fetchall()
        sin_miembros = [(r["id"], r["name"]) for r in rows]
    except Exception as e:
        _db_rollback_quiet(db)
        print(f"[DB] accesos explicitos: no se pudo listar proyectos sin miembros ({type(e).__name__})")
    aviso_cuentas = False
    try:
        aviso_cuentas = bool(sin_miembros) and _contar(
            db, "SELECT COUNT(*) AS n FROM users WHERE role = 'admin' AND COALESCE(is_superadmin, 0) = 0 "
                "AND is_active = 1") == 0
    except Exception:
        _db_rollback_quiet(db)
    if huerfanas:
        print(f"[DB] accesos explicitos: filas huerfanas (project_id inexistente): {huerfanas}")
    if sin_miembros:
        # repr(): un nombre de proyecto con saltos de linea no puede falsificar lineas del log
        lista = ", ".join(f"{i}: {str(n)[:60]!r}" for i, n in sin_miembros[:_MAX_SIN_MIEMBROS_LOG])
        extra = f" (+{len(sin_miembros) - _MAX_SIN_MIEMBROS_LOG} mas)" if len(sin_miembros) > _MAX_SIN_MIEMBROS_LOG else ""
        print(f"[DB] accesos explicitos: proyectos sin miembros: {len(sin_miembros)} ({lista}){extra}")
    if aviso_cuentas:
        print("[DB] accesos explicitos: AVISO: hay proyectos y ninguna cuenta de administrador de trabajo activa "
              "(distinta de la de superadministracion). Crear la cuenta de trabajo y asignarla a cada proyecto.")
    return {"huerfanas": huerfanas, "sin_miembros": sin_miembros}


def _migrar_accesos_explicitos(db) -> dict:
    """Da acceso explicito (fila en project_access) a cada administrador y auditor existente sobre cada proyecto
    existente, y borra las filas del superadministrador. Una sola vez (bandera accesos_explicitos_v1),
    en UNA transaccion: ante cualquier error hace ROLLBACK, no deja bandera ni filas a medias y se reintenta
    en el proximo arranque. Nunca lanza. SQL estandar (SQLite y PostgreSQL)."""
    if not _ensure_schema_flags(db):
        print("[DB] accesos explicitos: ADVERTENCIA: sin schema_flags no se aplica la migracion")
        return {"error": "sin_schema_flags"}
    try:
        if _schema_flag(db, _FLAG_ACCESOS_EXPLICITOS):
            print("[DB] accesos explicitos: ya aplicada")
            _diagnostico_accesos(db)
            return {"ya_aplicada": True}
    except Exception as e:
        _db_rollback_quiet(db)
        print(f"[DB] accesos explicitos: ADVERTENCIA: no se pudo leer la bandera ({type(e).__name__}): {e}")
        return {"error": "bandera"}
    now = time.time()
    try:
        db.execute("BEGIN IMMEDIATE")
        if _schema_flag(db, _FLAG_ACCESOS_EXPLICITOS):   # otro proceso la aplico mientras esperabamos el candado
            db.execute("ROLLBACK")
            print("[DB] accesos explicitos: ya aplicada")
            return {"ya_aplicada": True}
        antes = _contar(db, "SELECT COUNT(*) AS n FROM project_access")
        db.execute(
            "INSERT INTO project_access (user_id, project_id, access_level, granted_by, granted_at) "
            "SELECT u.id, p.id, 'read', ?, ? FROM users u CROSS JOIN projects p "
            "WHERE u.role IN ('admin', 'auditor') AND COALESCE(u.is_superadmin, 0) = 0 "
            "ON CONFLICT(user_id, project_id) DO NOTHING", (_MIGRACION_GRANTED_BY, now))
        creadas = _contar(db, "SELECT COUNT(*) AS n FROM project_access") - antes
        sa_filas = _contar(db, "SELECT COUNT(*) AS n FROM project_access WHERE user_id IN "
                               "(SELECT id FROM users WHERE COALESCE(is_superadmin, 0) = 1)")
        db.execute("DELETE FROM project_access WHERE user_id IN "
                   "(SELECT id FROM users WHERE COALESCE(is_superadmin, 0) = 1)")
        db.execute(
            "INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) "
            "VALUES (NULL, NULL, 'sistema', 'migracion_accesos', ?, NULL, ?)",
            (f"Accesos explicitos: {creadas} fila(s) creada(s) para administradores y auditores; "
             f"{sa_filas} fila(s) del superadministrador borrada(s)", now))
        _set_schema_flag(db, _FLAG_ACCESOS_EXPLICITOS)
        db.execute("COMMIT")
    except Exception as e:
        _db_rollback_quiet(db)
        print(f"[DB] accesos explicitos: ADVERTENCIA: la migracion fallo y se revirtio entera "
              f"({type(e).__name__}): {e}. Se reintenta en el proximo arranque.")
        return {"error": type(e).__name__}
    diag = _diagnostico_accesos(db)
    print(f"[DB] accesos explicitos: {creadas} fila(s) creada(s), {sa_filas} fila(s) del superadministrador "
          f"borrada(s), huerfanas: {diag['huerfanas'] or 0}, proyectos sin miembros: {len(diag['sin_miembros'])}")
    return {"filas_creadas": creadas, "filas_superadmin_borradas": sa_filas,
            "huerfanas": diag["huerfanas"], "sin_miembros": diag["sin_miembros"]}


def _dar_acceso_creador(db, user, proj_id: str, ip: str) -> None:
    """Quien crea un proyecto (administrador; nunca el superadministrador ni el modo desarrollo) queda como
    miembro. Se llama dentro de la transaccion de la creacion: si falla, lanza y la creacion se revierte."""
    ident = _identidad(user)
    if ident is None or ident["sa"] or ident["dev"] or ident["role"] not in ROLES_DE_TRABAJO:
        return
    row = db.execute("SELECT id FROM users WHERE username = ?", (ident["username"],)).fetchone()
    if not row:
        return
    now = time.time()
    db.execute(
        "INSERT INTO project_access (user_id, project_id, access_level, granted_by, granted_at) "
        "VALUES (?, ?, 'read', ?, ?) ON CONFLICT(user_id, project_id) DO NOTHING",
        (row["id"], proj_id, ident["username"], now))
    db.execute(
        "INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) "
        "VALUES (?, NULL, ?, 'admin_access_grant', ?, ?, ?)",
        (proj_id, ident["username"], "Acceso automático por crear el proyecto", ip, now))


def _clean_project_code(v):
    """None = ausente/invalido (no pisar); '' = vacio o solo espacios (borrar); str = codigo valido
    (recortado, max 64). Se rechazan caracteres de control (Cc), de formato/bidi/ancho cero (Cf) y
    sustitutos sueltos (Cs); no se restringe a ASCII."""
    if not isinstance(v, str):
        return None
    import unicodedata
    if any(unicodedata.category(ch) in ("Cc", "Cf", "Cs") for ch in v):
        return None
    return v.strip()[:_PROJECT_CODE_MAXLEN].strip()


def _extract_project_code(snapshot):
    """Codigo del proyecto desde un snapshot (dict): systemInfo.codigoSistema (el cliente tambien
    conoce la variante systemCode). None si la clave no vino o no es valida (se conserva el valor del
    servidor); '' si vino vacia (se guarda vacio, la API lo trata como ausente)."""
    if not isinstance(snapshot, dict):
        return None
    si = snapshot.get("systemInfo")
    if not isinstance(si, dict):
        return None
    blank = False
    for k in ("codigoSistema", "systemCode"):
        c = _clean_project_code(si.get(k))
        if c:
            return c
        if c == "":
            blank = True
    return "" if blank else None


def _backfill_project_codes(db, batch: int = 20, pause: float = 0.2) -> int:
    """Relleno unico de projects.code para proyectos existentes (code NULL con snapshot), pensado para
    correr en segundo plano. De a un proyecto, por lotes con pausa, tolerante a errores: un snapshot
    corrupto no afecta a los demas. Marca '' los que no traen codigo (no se reintentan)."""
    if not _HAS_PROJECT_CODE:
        return 0
    try:
        ids = [r["id"] for r in db.execute(
            "SELECT id FROM projects WHERE code IS NULL AND snapshot_json IS NOT NULL").fetchall()]
    except Exception as e:
        print(f"[DB] relleno de codigos omitido: {e}")
        return 0
    n = 0
    for i, pid in enumerate(ids, 1):
        try:
            row = db.execute("SELECT snapshot_json FROM projects WHERE id=?", (pid,)).fetchone()
            try:
                code = _extract_project_code(json.loads(row["snapshot_json"])) if row and row["snapshot_json"] else None
            except Exception:
                code = None
            db.execute("UPDATE projects SET code=? WHERE id=? AND code IS NULL", (code or "", pid))
            db.commit()
            n += 1
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[DB] relleno de codigo fallo para un proyecto: {e}")
        if pause and i % batch == 0:
            time.sleep(pause)
    return n


def _backfill_project_codes_thread() -> None:
    try:
        _backfill_project_codes(_get_db())
    except Exception as e:
        print(f"[DB] relleno de codigos interrumpido: {e}")
    finally:
        try:
            _release_db()
        except Exception:
            pass


# ── API route patterns ────────────────────────────────────────────────────────
_RE_PROJ_ID          = re.compile(r'^/api/projects/([^/]+)$')
_RE_PROJ_EXPORT      = re.compile(r'^/api/projects/([^/]+)/export$')
_RE_PROJ_SNAPSHOT    = re.compile(r'^/api/projects/([^/]+)/snapshot$')
_RE_PROJ_REV         = re.compile(r'^/api/projects/([^/]+)/rev$')
_RE_PROJ_SNAPSHOT_DELTA = re.compile(r'^/api/projects/([^/]+)/snapshot/delta$')
_RE_ANALYTICS        = re.compile(r'^/api/analytics(/.+)?$')
_RE_NOTIFY_DESVIOS   = re.compile(r'^/api/notify-desvios$')
_RE_PROJ_BRANDING    = re.compile(r'^/api/projects/([^/]+)/branding$')
_RE_PROJ_FOLDER      = re.compile(r'^/api/projects/([^/]+)/folder$')
_RE_PROJ_FOLDER_SCAN = re.compile(r'^/api/projects/([^/]+)/folder-scan$')
_RE_PROJ_FOLDER_IMPORT = re.compile(r'^/api/projects/([^/]+)/folder-import$')
_RE_PROJ_DOCS     = re.compile(r'^/api/projects/([^/]+)/documents$')
_RE_PROJ_FIRMA_STATUS = re.compile(r'^/api/projects/([^/]+)/firma-status$')
_RE_PROJ_PEOPLE_BOOK = re.compile(r'^/api/projects/([^/]+)/people-book$')
_RE_PROJ_PERSONAL = re.compile(r'^/api/projects/([^/]+)/personal$')
_RE_PROJ_INVOLUCRADOS = re.compile(r'^/api/projects/([^/]+)/involucrados$')
_RE_PROJ_MARCA_BLANCA = re.compile(r'^/api/projects/([^/]+)/marca-blanca$')
_AGENTES_MAX_BODY = 64 * 1024   # tope del cuerpo de las rutas de agentes
_LECTOR_MAX_BODY = 4 * 1024 * 1024   # texto de un manual ya convertido en el navegador (tambien descomprimido)
_LECTOR_LECTURA_MAX_S = 60          # plazo TOTAL para recibir el cuerpo de una reduccion (el timeout por recv no alcanza contra un cliente que gotea)
_LECTOR_DESCARTE_MAX_S = 10         # plazo total para descartar el cuerpo de un pedido que ya se rechazo
_LECTOR_ATTEMPTS: dict = {}


def _lector_reducir_por_min(valor=None, en_produccion=None):
    """Reducciones por usuario y minuto. LECTOR_REDUCIR_POR_MIN solo sirve para las pruebas: en produccion (ENV=production)
    o contra PostgreSQL se ignora y vale siempre 6; ausente, no numerico o fuera de 1..100000 tambien cae a 6."""
    if en_produccion is None:
        import db_adapter  # noqa: PLC0415
        en_produccion = bool(config._IS_PROD or db_adapter.USE_PG)
    if en_produccion:
        return 6
    valor = os.environ.get("LECTOR_REDUCIR_POR_MIN") if valor is None else valor
    try:
        n = int(str(valor).strip())
    except (TypeError, ValueError):
        return 6
    return n if 1 <= n <= 100000 else 6


_LECTOR_REDUCIR_POR_MIN = _lector_reducir_por_min()


def _lector_ia_por_min(valor=None, en_produccion=None):
    """Lecturas con modelo por IP y minuto (el mismo cupo que las demas generaciones, _AI_ATTEMPTS). LECTOR_IA_POR_MIN solo
    sirve para las pruebas: en produccion (ENV=production) o contra PostgreSQL se ignora; ausente, no numerico o fuera de
    1..100000 tambien cae al valor comun."""
    if en_produccion is None:
        import db_adapter  # noqa: PLC0415
        en_produccion = bool(config._IS_PROD or db_adapter.USE_PG)
    if en_produccion:
        return _MAX_AI_PER_MIN
    valor = os.environ.get("LECTOR_IA_POR_MIN") if valor is None else valor
    try:
        n = int(str(valor).strip())
    except (TypeError, ValueError):
        return _MAX_AI_PER_MIN
    return n if 1 <= n <= 100000 else _MAX_AI_PER_MIN


_LECTOR_IA_POR_MIN = _lector_ia_por_min()
_LECTOR_REDUCIR_SIMULTANEAS = 2     # reducciones al mismo tiempo en todo el servidor (un cuerpo de 4 MB ocupa cientos de MB)
_LECTOR_SEMAFORO = threading.BoundedSemaphore(_LECTOR_REDUCIR_SIMULTANEAS)
_LECTOR_MODELO_LOCK = threading.Lock()
_LECTOR_MODELO_EN_CURSO = 0         # llamadas a Reedi en vuelo en todo el servidor (tope: LECTOR_MAX_SIMULTANEAS)


def _lector_modelo_tomar(maximo) -> bool:
    """Lugar para una llamada a Reedi, sin esperar: False si ya hay `maximo` en vuelo."""
    global _LECTOR_MODELO_EN_CURSO
    with _LECTOR_MODELO_LOCK:
        if _LECTOR_MODELO_EN_CURSO >= maximo:
            return False
        _LECTOR_MODELO_EN_CURSO += 1
        return True


def _lector_modelo_soltar() -> None:
    global _LECTOR_MODELO_EN_CURSO
    with _LECTOR_MODELO_LOCK:
        _LECTOR_MODELO_EN_CURSO = max(0, _LECTOR_MODELO_EN_CURSO - 1)


def _lector_soltar_conexion() -> bool:
    """En PostgreSQL la conexion del pedido sale del pool mientras se espera al modelo (hasta cientos de segundos); la
    siguiente `_get_db()` toma otra. En SQLite no se toca: soltarla la cerraria. True si se solto (quien llama debe dejar de
    usar su `db`: ya volvio al pool)."""
    import db_adapter  # noqa: PLC0415
    if db_adapter.USE_PG:
        _release_db()
        return True
    return False


_LECTOR_ROTULO = "texto recibido del navegador"
_AGENTES_INVALIDAS_POR_DIA = 30  # entradas invalidas que se registran por usuario y dia; las siguientes solo reciben el 400


def _agentes_encendidos():
    """AI_ENABLED y AGENTES_HABILITADOS (sin la variable: encendido fuera de produccion, apagado en produccion).
    config._IS_PROD se lee siempre del modulo, nunca por copia."""
    return _AI_ENABLED and config_agentes.habilitados(config._IS_PROD)
_RE_PROJ_AG_GAMP = re.compile(r'^/api/projects/([^/]+)/agentes/clasificador-gamp$')
def _textos_guia_agentes():
    """Textos de la guía vigente para que el panel muestre el recorrido en palabras (una corrida vieja puede traer códigos que
    ya no están: el panel cae al código). Si la guía no se puede leer, None; nunca hace fallar la respuesta."""
    try:
        return _ag_arbol.textos_para_panel()
    except Exception as e:
        print(f"[AGENTES] No se pudieron leer los textos de la guía: {type(e).__name__}")
        return None


_RE_PROJ_AG_CORRIDAS = re.compile(r'^/api/projects/([^/]+)/agentes/corridas$')
_RE_PROJ_AG_CORRIDA_UNO = re.compile(r'^/api/projects/([^/]+)/agentes/corridas/([^/]+)$')
_RE_PROJ_AG_DECISION = re.compile(r'^/api/projects/([^/]+)/agentes/corridas/([^/]+)/decision$')
_RE_PROJ_AG_CONSENT = re.compile(r'^/api/projects/([^/]+)/agentes/consentimiento$')
_RE_PROJ_AG_ESTADO = re.compile(r'^/api/projects/([^/]+)/agentes/estado$')
_RE_PROJ_AG_CATEGORIA = re.compile(r'^/api/projects/([^/]+)/agentes/categoria$')
_RE_PROJ_FICHA = re.compile(r'^/api/projects/([^/]+)/ficha$')
_RE_PROJ_FICHA_REVS = re.compile(r'^/api/projects/([^/]+)/ficha/revisiones$')
_RE_PROJ_FICHA_PROP = re.compile(r'^/api/projects/([^/]+)/ficha/propuesta$')
_RE_PROJ_BORRADO_PREVIO = re.compile(r'^/api/projects/([^/]+)/borrado-previo$')
_RE_PROJ_LECTOR_DOCS = re.compile(r'^/api/projects/([^/]+)/lector/documentos$')
_RE_PROJ_LECTOR_REDUCIR = re.compile(r'^/api/projects/([^/]+)/lector/documentos/([^/]+)/reducir$')
_RE_PROJ_LECTOR_SELECCION = re.compile(r'^/api/projects/([^/]+)/lector/documentos/([^/]+)/seleccion$')
_RE_PROJ_LECTOR_PROPONER = re.compile(r'^/api/projects/([^/]+)/lector/documentos/([^/]+)/proponer-descripcion$')
_RE_PROJ_LECTOR_LECTURA = re.compile(r'^/api/projects/([^/]+)/lector/lecturas/([^/]+)$')
_RE_PROJ_LECTOR_ACEPTAR = re.compile(r'^/api/projects/([^/]+)/lector/lecturas/([^/]+)/aceptar-descripcion$')
# REEDI-PANTALLA: patrones de «Levantar el manual» (los mismos de lector_levantar_rutas.py)
_RE_LEV_ESTIMAR = _lev_rutas.RE_ESTIMAR
_RE_LEV_INICIAR = _lev_rutas.RE_INICIAR
_RE_LEV_LISTA = _lev_rutas.RE_LISTA
_RE_LEV_UNO = _lev_rutas.RE_UNO
_RE_LEV_CANCELAR = _lev_rutas.RE_CANCELAR
_RE_LEV_REANUDAR = _lev_rutas.RE_REANUDAR
_RE_LEV_RESULTADO = _lev_rutas.RE_RESULTADO
_RE_LEV_DECISIONES = _lev_rutas.RE_DECISIONES
_RE_LEV_EXPORTAR = _lev_rutas.RE_EXPORTAR
_RE_PROJ_MAPEADOR = re.compile(r'^/api/projects/([^/]+)/mapeador(?:/([a-z0-9._]+))?$')  # MAPEADOR
_RE_PROJ_MAPEADOR_PROC = re.compile(r'^/api/projects/([^/]+)/mapeador/procesos(?:/([A-Za-z0-9._/]+))?$')  # MAPEADOR: varios procesos
# REDACTORES: rutas genericas /redactor/{TIPO}/... (el tipo de un trabajo sale del trabajo, no de la ruta)
_RE_RED_ESTADO = _red_rutas.RE_ESTADO
_RE_RED_PRECOND = _red_rutas.RE_PRECOND
_RE_RED_ESTIMAR = _red_rutas.RE_ESTIMAR
_RE_RED_TRABAJOS = _red_rutas.RE_TRABAJOS
_RE_RED_UNO = _red_rutas.RE_UNO
_RE_RED_PROPUESTA = _red_rutas.RE_PROPUESTA
_RE_RED_CANCELAR = _red_rutas.RE_CANCELAR
_RE_RED_REANUDAR = _red_rutas.RE_REANUDAR
_RE_RED_REVISION = _red_rutas.RE_REVISION
_RE_RED_CONFIRMACIONES = _red_rutas.RE_CONFIRMACIONES
_RE_RED_GUARDAR = _red_rutas.RE_GUARDAR
_RE_RED_VERIFICACION = _red_rutas.RE_VERIFICACION
_RE_RED_CITAS = _red_rutas.RE_CITAS
_RE_IRA_ARMADO = _ira_rutas.RE_ARMADO
_RE_IRA_ARMAR = _ira_rutas.RE_ARMAR
_RE_PROJ_DESCRIPCION = re.compile(r'^/api/projects/([^/]+)/descripcion$')
_RE_COHERENCE_PACK = re.compile(r'^/api/projects/([^/]+)/coherence-pack$')
_RE_PROJ_DOC      = re.compile(r'^/api/projects/([^/]+)/documents/([^/]+)$')
_RE_PROJ_DOC_SEND_FIRMAS     = re.compile(r'^/api/projects/([^/]+)/documents/([^/]+)/send-to-firmas$')
_RE_PROJ_DOC_FIRMAS_COMMENTS = re.compile(r'^/api/projects/([^/]+)/documents/([^/]+)/firmas-comments$')
# Bridge INVERSO (Firmas -> Validación): una corrección hecha en la Suite de Revisión y
# Firmas, re-validada contra el motor de coherencia antes de pisar el documento acá.
_RE_BRIDGE_VALIDATE_PUSH = re.compile(r'^/api/bridge/projects/([^/]+)/documents/([^/]+)/validate-and-push$')
_RE_MOBILE_PHOTOS = re.compile(r'^/api/projects/([^/]+)/mobile-photos$')
_RE_MOBILE_PHOTO_ACT = re.compile(r'^/api/projects/([^/]+)/mobile-photos/([^/]+)/(incorporate|discard)$')
_RE_EVIDENCE_BULK = re.compile(r'^/api/projects/([^/]+)/evidence$')
_RE_EVIDENCE_HISTORIA = re.compile(r'^/api/projects/([^/]+)/evidence-historia$')
_RE_EVIDENCE_ONE  = re.compile(r'^/api/projects/([^/]+)/evidence/([^/]+)$')
_RE_EVIDENCE_FILE = re.compile(r'^/api/projects/([^/]+)/evidence/([^/]+)/file$')
_RE_AEX_REGISTRO  = re.compile(r'^/api/projects/([^/]+)/aex-registro$')
# >>> TABLERO-EXCEL (linea tablero-excel): rutas del tablero de trazabilidad en Excel
_RE_TABLERO_EXCEL = re.compile(r'^/api/projects/([^/]+)/tablero-excel$')
_RE_TABLERO_EXCEL_VERIFICAR = re.compile(r'^/api/projects/([^/]+)/tablero-excel/verificar$')
# <<< TABLERO-EXCEL
_RE_EVIDENCE_BATCH_PROJ = re.compile(r'^/api/projects/([^/]+)/evidence/batch$')
_RE_EXECUTIONS    = re.compile(r'^/api/projects/([^/]+)/executions$')
_RE_EXECUTION_ONE = re.compile(r'^/api/projects/([^/]+)/executions/([^/]+)$')
_RE_PROJ_EXEC_REPORT = re.compile(r'^/api/projects/([^/]+)/execution-report$')
_RE_DICTAMENES    = re.compile(r'^/api/projects/([^/]+)/dictamenes$')
_RE_DICTAMEN_ONE  = re.compile(r'^/api/projects/([^/]+)/dictamenes/([^/]+)$')
_RE_PROJ_MEMBERS      = re.compile(r'^/api/projects/([^/]+)/members$')
_RE_PROJ_MEMBERS_CAND = re.compile(r'^/api/projects/([^/]+)/members/candidatos$')
_RE_PROJ_MEMBER_ONE   = re.compile(r'^/api/projects/([^/]+)/members/([^/]+)$')
_RE_MAPEO_LIST    = re.compile(r'^/api/mapeo/projects$')
_RE_MAPEO_ONE     = re.compile(r'^/api/mapeo/projects/([^/]+)$')
_RE_ADMIN_USER_ID = re.compile(r'^/admin/users/([^/]+)$')
_RE_ADMIN_ACCESS  = re.compile(r'^/admin/users/([^/]+)/access$')
_RE_ADMIN_ACC_P      = re.compile(r'^/admin/users/([^/]+)/access/([^/]+)$')
_RE_ADMIN_USR_PIN    = re.compile(r'^/admin/users/([^/]+)/pin$')
_RE_ADMIN_USR_PWD    = re.compile(r'^/admin/users/([^/]+)/password$')
_RE_ADMIN_USR_UNLOCK = re.compile(r'^/admin/users/([^/]+)/unlock$')



# NEW-14: blacklist de tokens revocados post-logout (token → expiry_ts)
_REVOKED_TOKENS: dict = {}
_REVOKED_LOCK = threading.Lock()
_MAX_REVOKED_TOKENS = 2000  # C6: cota dura; tokens activos por encima se purgan por orden de expiración



# Rutas que NINGÚN usuario legítimo visita — trampa para scanners automáticos.
# Un solo intento a cualquiera de estos paths banea la IP por _BAN_DURATION.
_HONEYPOT_PATHS = frozenset({
    "/.git/config", "/.git/HEAD", "/.git/",
    "/wp-admin", "/wp-admin/", "/wp-login.php", "/wordpress/",
    "/phpinfo.php", "/admin.php", "/config.php",
    "/.htaccess", "/.htpasswd", "/.DS_Store",
    "/phpmyadmin", "/phpmyadmin/", "/adminer.php",
    "/actuator", "/actuator/", "/actuator/health", "/actuator/env",
    "/console", "/shell", "/cmd", "/webshell",
    "/api/swagger", "/swagger-ui.html", "/openapi.json", "/api-docs",
    "/graphql",
    "/backup.sql", "/database.sql", "/dump.sql",
    "/.env.local", "/.env.production", "/.env.backup", "/.env.prod",
    "/server-status", "/server-info",
    "/cgi-bin", "/cgi-bin/",
})

# Substrings (lowercase) de User-Agents de herramientas de escaneo conocidas
_SCANNER_UA_KEYWORDS = (
    "nikto", "nessus", "masscan", "nuclei", "sqlmap",
    "acunetix", "openvas", "metasploit", "burp",
    "zgrab", "gobuster", "dirbuster", "wfuzz", "ffuf",
    "nmap", "hydra", "dirb ", "w3af", "appscan",
)



# ── Topes de gasto (2026-10-12) ───────────────────────────────────────────────
# Los rate limits de arriba son por minuto y por IP: frenan una ráfaga, pero no un consumo
# sostenido (10 generaciones/min son 14.400 por día). Estos topes cuentan el total del día
# y del mes en la base (sobreviven reinicios) y cortan el servicio pago al llegar al máximo,
# venga de donde venga: sesión robada, script en bucle o bug del frontend. Son la segunda
# barrera -- la primera es el límite de gasto configurado en el panel de cada proveedor.





def _load_server_users() -> dict:
    """Lee usuarios desde variables de entorno USER1..5_NAME/HASH/DISPLAY/ROLE/EMAIL."""
    users = {}
    for i in ("1", "2", "3", "4", "5"):
        name = os.environ.get(f"USER{i}_NAME", "").strip().lower()
        phash = os.environ.get(f"USER{i}_HASH", "").strip()
        display = os.environ.get(f"USER{i}_DISPLAY", name)
        role = os.environ.get(f"USER{i}_ROLE", "admin")
        email = os.environ.get(f"USER{i}_EMAIL", "").strip().lower() or None
        if name and phash:
            users[name] = {"hash": phash, "display": display, "role": role, "email": email}
    return users


def _ensure_env_users():
    """Cuentas definidas por variables de entorno USER{n}_*.

    La contraseña de la variable se aplica (a) cuando la cuenta se crea y (b) cuando el valor de USER{n}_HASH
    cambio respecto del ultimo que el servidor aplico (se guarda una huella SHA-256 por usuario en
    env_user_applied; nunca el hash). Si no cambio, no se toca la contraseña ni el bloqueo: un reinicio no
    deshace un cambio hecho en la aplicacion. Cambiar la variable en Railway sigue sirviendo para recuperar
    el acceso. Primera corrida con una cuenta existente y sin huella: solo se registra la huella.
    """
    db = _get_db()
    try:
        db.execute("CREATE TABLE IF NOT EXISTS env_user_applied "
                   "(username TEXT PRIMARY KEY, hash_fp TEXT NOT NULL, applied_at REAL)")
    except Exception as e:
        print(f"[DB] ADVERTENCIA: no se pudo crear env_user_applied ({type(e).__name__}); no se tocan cuentas de la configuracion")
        return
    now = time.time()
    for uname, u in _load_server_users().items():
        try:
            fp = hashlib.sha256(u["hash"].encode("utf-8")).hexdigest()
            existe = db.execute("SELECT 1 FROM users WHERE username=?", (uname,)).fetchone()
            previa = db.execute("SELECT hash_fp FROM env_user_applied WHERE username=?", (uname,)).fetchone()
            if not existe:
                db.execute(
                    "INSERT OR IGNORE INTO users "
                    "(id, username, display_name, email, password_hash, role, is_active, created_by, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 1, 'system', ?, ?)",
                    (str(uuid.uuid4()), uname, u["display"], u.get("email"),
                     u["hash"], u.get("role", "admin"), now, now))
                aplicar = False
            else:
                aplicar = bool(previa) and previa["hash_fp"] != fp
            if aplicar:
                db.execute(
                    "UPDATE users SET password_hash=?, failed_attempts=0, locked_until=NULL, "
                    "updated_at=? WHERE username=?", (u["hash"], now, uname))
                db.execute(
                    "INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) "
                    "VALUES (NULL, NULL, 'sistema', 'clave_desde_configuracion', ?, NULL, ?)",
                    (f"Se aplico la contraseña de la configuracion del servidor a la cuenta {uname}", now))
            if aplicar or not previa:
                db.execute("DELETE FROM env_user_applied WHERE username=?", (uname,))
                db.execute("INSERT INTO env_user_applied (username, hash_fp, applied_at) VALUES (?, ?, ?)",
                           (uname, fp, now))
        except Exception as e:
            print(f"[DB] ADVERTENCIA: no se pudo sincronizar la cuenta de la configuracion {uname} ({type(e).__name__})")


def _migrate_to_unified_users():
    """Migra client_users y user_project_access legados → tablas unificadas. Corre una sola vez."""
    db = _get_db()
    if db.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"] > 0:
        return  # ya migrado (env users se sincronizan en _ensure_env_users)

    now = time.time()
    # Seed inicial desde env vars (en caso de DB completamente vacía)
    for uname, u in _load_server_users().items():
        uid = str(uuid.uuid4())
        try:
            db.execute(
                "INSERT OR IGNORE INTO users "
                "(id, username, display_name, email, password_hash, role, is_active, created_by, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 1, 'system', ?, ?)",
                (uid, uname, u["display"], u.get("email"), u["hash"], u.get("role", "admin"), now, now)
            )
        except Exception:
            pass

    # 2. Migrar client_users legado → users con role='client'
    try:
        legacy = db.execute(
            "SELECT id, username, display_name, pin_hash, pin_set, created_by, created_at "
            "FROM client_users"
        ).fetchall()
    except Exception:
        legacy = []
    for row in legacy:
        try:
            db.execute(
                "INSERT OR IGNORE INTO users "
                "(id, username, display_name, pin_hash, pin_set, role, is_active, created_by, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, 'client', 1, ?, ?, ?)",
                (row["id"], row["username"], row["display_name"],
                 row["pin_hash"], row["pin_set"], row["created_by"],
                 row["created_at"], row["created_at"])
            )
        except Exception:
            pass

    # 3. Migrar user_project_access → project_access
    try:
        accesses = db.execute(
            "SELECT user_id, project_id, access_level, granted_by, granted_at "
            "FROM user_project_access"
        ).fetchall()
    except Exception:
        accesses = []
    for a in accesses:
        try:
            db.execute(
                "INSERT OR IGNORE INTO project_access "
                "(user_id, project_id, access_level, granted_by, granted_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (a["user_id"], a["project_id"], a["access_level"],
                 a["granted_by"], a["granted_at"])
            )
        except Exception:
            pass


def _make_audit_hash(data: str) -> str:
    """VULN-08: HMAC-SHA256 con clave secreta para hashes del audit trail.
    A diferencia de SHA-256 plano, no puede ser recalculado por un atacante
    que solo tiene acceso a la DB (necesita también la clave AUDIT_HMAC_KEY)."""
    return hmac.HMAC(_AUDIT_HMAC_KEY, data.encode("utf-8"), hashlib.sha256).hexdigest()


def _pbkdf2_verify(plain: str, stored: str) -> bool:
    """Verifica contraseña contra hash PBKDF2-SHA256 en formato pbkdf2_sha256$iters$salt$hash."""
    try:
        _, iters, salt_hex, hash_hex = stored.split("$")
        salt = bytes.fromhex(salt_hex)
        dk = hashlib.pbkdf2_hmac("sha256", plain.encode(), salt, int(iters))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


def _pbkdf2_hash(plain: str, iters: int = 600000) -> str:
    """Genera hash PBKDF2-SHA256. Mismo formato que _pbkdf2_verify."""
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", plain.encode(), salt, iters)
    return f"pbkdf2_sha256${iters}${salt.hex()}${dk.hex()}"


# Hash dummy pre-computado para ecualizar el tiempo de respuesta en login cuando el usuario
# no existe. Sin esto, "usuario no existe" responde en <1ms y "pass incorrecta" en ~300ms
# (600k iteraciones PBKDF2), lo que permite enumerar usernames por timing.
# Se computa una sola vez al arranque (~300ms); no impacta requests en curso.
_DUMMY_HASH: str = _pbkdf2_hash("__smart_dummy_user_invalid__")


def _create_token(username: str, display: str, role: str) -> str:
    """Crea un token firmado con HMAC-SHA256. Formato: base64(JSON).
    Incluye nonce aleatorio para que dos tokens del mismo usuario creados en el mismo segundo sean distintos."""
    expires = int(time.time()) + _TOKEN_EXPIRE_H * 3600
    nonce = secrets.token_hex(8)
    payload_str = f"{username}:{role}:{expires}:{nonce}"
    sig = hmac.HMAC(config._AUTH_SECRET.encode(), payload_str.encode(), hashlib.sha256).hexdigest()
    data = json.dumps({"u": username, "d": display, "r": role, "e": expires, "n": nonce, "s": sig})
    return base64.urlsafe_b64encode(data.encode()).decode()


def _issue_session(username: str) -> str | None:
    """Genera un token de sesión para username y lo registra en auth_sessions.
    Devuelve el header Set-Cookie listo para usar, o None si no hay AUTH_SECRET."""
    if not config._AUTH_SECRET:
        return None
    db = _get_db()
    row = db.execute("SELECT display_name, role FROM users WHERE username=?", (username,)).fetchone()
    if not row:
        return None
    display = row["display_name"] or username
    role    = row["role"] or "client"
    token   = _create_token(username, display, role)
    now     = time.time()
    try:
        tok_data = json.loads(base64.urlsafe_b64decode(token.encode()).decode())
        nonce    = tok_data.get("n", "")
        if nonce:
            db.execute("DELETE FROM auth_sessions WHERE username=?", (username,))
            db.execute("INSERT INTO auth_sessions (nonce, username, created_at, ip) VALUES (?,?,?,?)",
                       (nonce, username, now, "invite"))
            db.commit()
    except Exception:
        pass
    max_age   = _TOKEN_EXPIRE_H * 3600
    secure    = "; Secure" if config._IS_PROD else ""
    same_site = "Strict" if config._IS_PROD else "Lax"
    return f"smart_token={token}; HttpOnly{secure}; SameSite={same_site}; Max-Age={max_age}; Path=/"


def _decode_token(token: str) -> dict:
    """Verifica firma HMAC y expiración del token. Devuelve payload o {} si inválido.
    NEW-14: rechaza tokens revocados (blacklist post-logout).
    CRIT-4: revocación persiste en DB para sobrevivir reinicios del servidor."""
    if not token or not config._AUTH_SECRET:
        return {}
    # Chequear dict en memoria primero (rápido) — CRIT-4: también chequear DB
    if token in _REVOKED_TOKENS:
        return {}
    try:
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        _db = _get_db()
        row = _db.execute(
            "SELECT 1 FROM revoked_tokens WHERE token_hash=? AND expires_at > ?",
            (token_hash, time.time())
        ).fetchone()
        if row:
            return {}
    except Exception:
        pass
    try:
        data = json.loads(base64.urlsafe_b64decode(token.encode()).decode())
        if int(time.time()) > data["e"]:
            return {}
        expected = hmac.HMAC(
            config._AUTH_SECRET.encode(),
            f"{data['u']}:{data['r']}:{data['e']}:{data.get('n', '')}".encode(),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(data["s"], expected):
            return {}
        return data
    except Exception:
        return {}


def _validate_token_against_db(payload: dict) -> dict:
    """C-2: verifica que el usuario del payload exista en DB, esté activo y rol coincida.
    También verifica el nonce en auth_sessions para sesión única por usuario.
    Devuelve el payload enriquecido con 'sa', _AUTH_SUPERSEDED si la sesión fue reemplazada, o {} si inválido."""
    if not payload:
        return {}
    db = _get_db()
    row = db.execute(
        "SELECT role, is_active, is_superadmin, display_name FROM users WHERE username = ?", (payload["u"],)
    ).fetchone()
    if not row or not row["is_active"] or row["role"] != payload["r"]:
        return {}
    # Los clientes ya no ingresan a SMART Validation: una sesion de cliente emitida antes del cambio
    # se trata como invalida en TODAS las rutas (falla cerrada). El rol sale de la base, no del token.
    if row["role"] == "client":
        return {}
    nonce = payload.get("n")
    if nonce:
        sess = db.execute("SELECT nonce FROM auth_sessions WHERE nonce=?", (nonce,)).fetchone()
        if not sess:
            return _AUTH_SUPERSEDED
        # Idle timeout: invalidar sesión si lleva más de _IDLE_TIMEOUT sin actividad
        now = time.time()
        last = _SESSION_ACTIVITY.get(nonce, 0)
        if last and now - last > _IDLE_TIMEOUT:
            db.execute("DELETE FROM auth_sessions WHERE nonce=?", (nonce,))
            _SESSION_ACTIVITY.pop(nonce, None)
            return {}
        _SESSION_ACTIVITY[nonce] = now
        # Limpiar nonces expirados del dict en memoria ocasionalmente
        if len(_SESSION_ACTIVITY) > 2000:
            cutoff = now - _IDLE_TIMEOUT
            dead = [k for k, v in list(_SESSION_ACTIVITY.items()) if v < cutoff]
            for k in dead:
                _SESSION_ACTIVITY.pop(k, None)
    # Solo claves firmadas o propias del token: la firma HMAC no cubre claves extra del JSON, asi que
    # (por ejemplo) un "__dev": true agregado a mano NO debe llegar a la identidad. El nombre visible
    # `d` tampoco esta firmado: se lee siempre de la base, nunca del token.
    return {
        "u": payload["u"],
        "d": row["display_name"] or payload["u"],
        "r": row["role"],
        "e": payload.get("e"),
        "n": payload.get("n"),
        "s": payload.get("s"),
        "sa": bool(row["is_superadmin"]),
    }


def _get_token(handler) -> str:
    """Extrae el token del header Cookie."""
    for part in handler.headers.get("Cookie", "").split(";"):
        part = part.strip()
        if part.startswith("smart_token="):
            return part[12:]
    return ""


def _is_loopback_addr(addr) -> bool:
    """True solo para direcciones de loopback reales (127.x, ::1, IPv4 mapeado). Cualquier cosa
    que no parsee como IP (vacío, basura) es NO loopback: falla cerrado."""
    import ipaddress
    try:
        ip = ipaddress.ip_address(str(addr).split("%", 1)[0])
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None) is not None:
        ip = ip.ipv4_mapped
    return ip.is_loopback


# Cabeceras que agrega un proxy/túnel: un túnel en esta misma máquina (ngrok, cloudflared) llega
# como loopback, pero NO es un pedido local. Solo se usan para NEGAR la identidad de desarrollo.
_PROXY_HEADERS = ("X-Forwarded-For", "Forwarded", "X-Real-IP", "CF-Connecting-IP", "X-Forwarded-Host",
                  "X-Forwarded-Proto", "X-Forwarded-Server", "Via", "True-Client-IP")
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")


def _split_host_port(h):
    """'host[:puerto]' -> (host_en_minusculas, puerto|None); None si no es un host:puerto bien formado."""
    h = h.strip().lower()
    if h.startswith("["):
        end = h.find("]")
        if end < 0:
            return None
        host, rest = h[:end + 1], h[end + 1:]
        if rest == "":
            return host, None
        if rest.startswith(":") and rest[1:].isascii() and rest[1:].isdigit():
            return host, int(rest[1:])
        return None
    host, sep, pt = h.partition(":")
    if not sep:
        return host, None
    if pt.isascii() and pt.isdigit():
        return host, int(pt)
    return None


def _is_local_hostport(hp: str, server_port) -> bool:
    """Host local (localhost / 127.0.0.1 / [::1]) con el puerto en que escucha el servidor
    (sin puerto solo vale si el servidor escucha en el 80)."""
    parsed = _split_host_port(hp)
    if not parsed:
        return False
    host, port = parsed
    if host not in _LOCAL_HOSTS:
        return False
    return port == server_port or (port is None and server_port == 80)


def _is_local_origin(origin: str, server_port) -> bool:
    """Origin del mismo origen local: esquema http, host local permitido y el puerto del servidor.
    'null' y cualquier otra cosa se rechazan."""
    if not isinstance(origin, str) or not origin.lower().startswith("http://"):
        return False
    return _is_local_hostport(origin[7:], server_port)


def _no_auth_mode() -> str:
    """'off' | 'local' | 'lan'. ALLOW_NO_AUTH=true => 'local' (solo loopback); con
    ALLOW_NO_AUTH_LAN=true además => 'lan' (cualquier equipo de la red, explícito). En
    producción ambas se ignoran."""
    if config._IS_PROD or os.environ.get("ALLOW_NO_AUTH", "").strip().lower() != "true":
        return "off"
    return "lan" if os.environ.get("ALLOW_NO_AUTH_LAN", "").strip().lower() == "true" else "local"


def _dev_identity_allowed(handler) -> bool:
    mode = _no_auth_mode()
    if mode == "off":
        return False
    if mode == "lan":
        return True
    hdrs = getattr(handler, "headers", None)
    if hdrs is None:
        return False
    if any(hdrs.get(h) is not None for h in _PROXY_HEADERS):   # presente (aunque vacia) = viene de un proxy
        return False
    addr = (getattr(handler, "client_address", None) or ("",))[0]
    if not _is_loopback_addr(addr):
        return False
    # Defensa contra paginas web y DNS rebinding: el navegador del desarrollador tambien es "loopback".
    port = getattr(getattr(handler, "server", None), "server_port", None)
    host = hdrs.get("Host")
    if port is None or host is None or not _is_local_hostport(host, port):
        return False
    origin = hdrs.get("Origin")
    if origin is not None and not _is_local_origin(origin, port):
        return False
    return True


def _cors_origin(handler):
    """Valor de Access-Control-Allow-Origin para esta respuesta, o None para no emitir CORS.
    Produccion y ALLOWED_ORIGIN explicito: sin cambios. En modo sin login nunca se emite '*': en modo
    local solo se refleja un origen local del mismo puerto; en modo LAN no se emite (la captura por QR
    es mismo origen). Con login normal en desarrollo se conserva '*'."""
    if config._IS_PROD or _ALLOWED_ORIGIN_EXPLICIT:
        return _ALLOWED_ORIGIN
    mode = _no_auth_mode()
    if mode == "off":
        return _ALLOWED_ORIGIN
    if mode == "lan":
        return None
    origin = handler.headers.get("Origin")
    port = getattr(getattr(handler, "server", None), "server_port", None)
    if origin is not None and port is not None and _is_local_origin(origin, port):
        return origin
    return None


def _send_cors_headers(handler, *, methods: bool = True) -> None:
    ao = _cors_origin(handler)
    if ao is None:
        return
    handler.send_header("Access-Control-Allow-Origin", ao)
    if methods:
        handler.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        handler.send_header("Access-Control-Allow-Headers", "Content-Type")
    if ao != "*":
        if ao == _ALLOWED_ORIGIN:
            handler.send_header("Access-Control-Allow-Credentials", "true")
        handler.send_header("Vary", "Origin")


# -- CSRF: verificacion de Origin / Referer en metodos que modifican ------------------------------------
# Con cookie de sesion SameSite no alcanza (subdominios, navegadores viejos). Si el navegador manda Origin
# (o Referer como respaldo) y no es el de este servidor -> 403 antes de ejecutar nada. Sin ninguna de las dos
# cabeceras (curl, pruebas, clientes no navegador) se permite. El "origen propio" sale del Host del pedido
# (el que Railway deja pasar tal cual) y de la configuracion (PUBLIC_URL / RAILWAY_PUBLIC_DOMAIN / ALLOWED_ORIGIN);
# NUNCA de X-Forwarded-*, que lo controla quien hace el pedido.
# CSRF_ORIGIN_CHECK = true (bloquea) | log (solo registra) | false (apagado).
# Por defecto: true fuera de produccion, log en produccion (no se pudo probar contra el proxy real de Railway).
_CSRF_MODE = os.environ.get("CSRF_ORIGIN_CHECK", "").strip().lower()
if _CSRF_MODE not in ("true", "log", "false"):
    _CSRF_MODE = "log" if config._IS_PROD else "true"
_CSRF_EXEMPT_PREFIXES = ("/api/bridge/",)            # servidor-a-servidor: X-Bridge-Key, nunca cookie
_CSRF_EXEMPT_EXACT = ("/sync/photo",)                 # token propio (movil por QR)
_CSRF_EXEMPT_STARTS = ("/sync/session/",)             # idem
_CSRF_METHODS = ("POST", "PUT", "PATCH", "DELETE")


def _csrf_netloc(value: str):
    """'https://host:puerto/ruta' -> 'host:puerto' en minusculas; None si no es http(s) bien formado."""
    try:
        u = urlparse(value.strip())
        if u.scheme.lower() not in ("http", "https") or not u.netloc or u.username or u.password:
            return None
        return u.netloc.lower()
    except Exception:
        return None


def _csrf_allowed_netlocs() -> set:
    out = set()
    for v in (_PUBLIC_URL, _ALLOWED_ORIGIN if _ALLOWED_ORIGIN_EXPLICIT else ""):
        n = _csrf_netloc(v) if v else None
        if n:
            out.add(n)
    return out


def _csrf_origin_ok(handler) -> bool:
    """True si el pedido puede seguir. Origin manda; Referer solo si no hay Origin; ninguno -> permitido."""
    origin = handler.headers.get("Origin")
    if origin is None:
        origin = handler.headers.get("Referer")
        if origin is None:
            return True
    n = _csrf_netloc(origin)
    if n is None:
        return False                      # 'null', esquemas raros, basura
    host = (handler.headers.get("Host") or "").strip().lower()
    return n == host or n in _csrf_allowed_netlocs()


def _check_auth(handler) -> dict:
    """Devuelve payload del usuario autenticado o {} si no autenticado.
    ALLOW_NO_AUTH=true otorga la identidad de desarrollo SOLO a conexiones de loopback (y sin
    cabeceras de proxy); ALLOW_NO_AUTH_LAN=true la extiende a toda la red (opt-in explícito).
    En producción (ENV=production) ambas variables se ignoran — nunca pueden bypassear auth.
    Cualquier otro origen sigue la autenticación normal; sin AUTH_SECRET_KEY, acceso denegado."""
    if _dev_identity_allowed(handler):
        return {"u": "dev", "d": "Desarrollador", "r": "admin", "__dev": True}
    if not config._AUTH_SECRET:
        return {}  # denegar — no auto-abrir si falta la clave por accidente
    return _validate_token_against_db(_decode_token(_get_token(handler)))


_CLIENTE_SESION_AVISADA: dict = {}      # usuario -> ultimo registro en bitacora (evita inundarla)
_CLIENTE_SESION_AVISO_CADA = 3600.0


def _sesion_de_cliente_rechazada(handler) -> str:
    """Si la cookie trae una sesion firmada y vigente de una cuenta con rol client, devuelve su usuario
    (y lo deja en la bitacora a lo sumo una vez por hora y por usuario); si no, ''. Solo se llama desde
    /auth/session: asi el rechazo central de _check_auth no escribe en la base por cada pedido."""
    if not config._AUTH_SECRET:
        return ""
    payload = _decode_token(_get_token(handler))
    if not payload:
        return ""
    db = _get_db()
    row = db.execute("SELECT role FROM users WHERE username = ?", (payload.get("u"),)).fetchone()
    if not row or row["role"] != "client":
        return ""
    usuario = str(payload["u"])
    now = time.time()
    if now - _CLIENTE_SESION_AVISADA.get(usuario, 0.0) >= _CLIENTE_SESION_AVISO_CADA:
        if len(_CLIENTE_SESION_AVISADA) > 2000:
            _CLIENTE_SESION_AVISADA.clear()
        _CLIENTE_SESION_AVISADA[usuario] = now
        db.execute("""
            INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
            VALUES (NULL, NULL, ?, 'sesion_cliente_rechazada', ?, ?, ?)
        """, (usuario, "Sesion de cliente rechazada: las cuentas de cliente no ingresan a Alfa",
              handler._get_client_ip(), now))
        db.commit()
    return usuario


def _is_auth_required() -> bool:
    return bool(config._AUTH_SECRET)


def _check_rate_limit(ip: str) -> bool:
    """Retorna True si el IP puede intentar login, False si está bloqueado."""
    return _rate_limit(_LOGIN_ATTEMPTS, ip, _MAX_LOGINS_PER_MIN)


def _is_scanner_ua(ua: str) -> bool:
    low = ua.lower() if ua else ""
    return any(kw in low for kw in _SCANNER_UA_KEYWORDS)


def _is_ip_banned(ip: str) -> bool:
    until = _BANNED_IPS.get(ip, 0)
    if until > time.time():
        return True
    if until:
        _BANNED_IPS.pop(ip, None)
    return False


def _ban_ip(ip: str) -> None:
    _BANNED_IPS[ip] = time.time() + _BAN_DURATION
    if len(_BANNED_IPS) > 5000:
        now = time.time()
        dead = [k for k, v in list(_BANNED_IPS.items()) if v <= now]
        for k in dead[:2500]:
            _BANNED_IPS.pop(k, None)


# ── Estaticos: gzip en memoria + ETag ────────────────────────────────────────
_STATIC_COMPRIMIBLES = {".html", ".css", ".js", ".json", ".svg"}
_STATIC_CACHE_MAX_BYTES = 64 * 1024 * 1024
_STATIC_CACHE: dict = {}      # ruta -> (mtime_ns, size, data, gz|None)
_STATIC_CACHE_BYTES = 0
_STATIC_CACHE_LOCK = threading.Lock()


def _acepta_gzip(accept_encoding: str) -> bool:
    for parte in (accept_encoding or "").split(","):
        nombre, _, params = parte.strip().partition(";")
        if nombre.strip().lower() in ("gzip", "x-gzip"):
            q = params.strip().lower()
            return not (q.startswith("q=") and q[2:].strip() in ("0", "0.0", "0.00", "0.000"))
    return False


def _etag_coincide(if_none_match: str, etag: str) -> bool:
    if not if_none_match:
        return False
    if if_none_match.strip() == "*":
        return True
    for cand in if_none_match.split(","):
        cand = cand.strip()
        if cand.startswith("W/"):
            cand = cand[2:]
        if cand == etag:
            return True
    return False


def _static_contenido(full_path: str, st, comprimible: bool):
    """(bytes, gzip|None) del archivo; cacheado por (ruta, mtime, tamano) con tope de memoria."""
    global _STATIC_CACHE_BYTES
    clave = (st.st_mtime_ns, st.st_size)
    with _STATIC_CACHE_LOCK:
        hit = _STATIC_CACHE.get(full_path)
    if hit and hit[:2] == clave:
        return hit[2], hit[3]
    with open(full_path, "rb") as f:
        data = f.read()
    gz = None
    if comprimible:
        import gzip as _gzip
        gz = _gzip.compress(data, compresslevel=6, mtime=0)
        if len(gz) >= len(data):
            gz = None
    if comprimible:
        costo = len(data) + (len(gz) if gz else 0)
        with _STATIC_CACHE_LOCK:
            previo = _STATIC_CACHE.pop(full_path, None)
            if previo:
                _STATIC_CACHE_BYTES -= len(previo[2]) + (len(previo[3]) if previo[3] else 0)
            if costo <= _STATIC_CACHE_MAX_BYTES:
                if _STATIC_CACHE_BYTES + costo > _STATIC_CACHE_MAX_BYTES:
                    _STATIC_CACHE.clear()
                    _STATIC_CACHE_BYTES = 0
                _STATIC_CACHE[full_path] = (clave[0], clave[1], data, gz)
                _STATIC_CACHE_BYTES += costo
    return data, gz


def _add_sec_headers(handler, *, html: bool = False, allow_camera: bool = False) -> None:
    """Inyecta headers de seguridad en la respuesta activa.
    Llamar antes de end_headers(). html=True añade Content-Security-Policy.
    allow_camera=True usa camera=(self) en lugar de camera=() — necesario para /captura/."""
    if config._IS_PROD:
        handler.send_header(
            "Strict-Transport-Security",
            "max-age=63072000; includeSubDomains; preload"
        )
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("X-Frame-Options", "SAMEORIGIN")
    handler.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
    _cam_policy = "camera=(self)" if allow_camera else "camera=()"
    handler.send_header("Permissions-Policy", f"{_cam_policy}, microphone=(), geolocation=()")
    if html:
        # ALTA-1: no usar Host del cliente en CSP — un Host malicioso inyectaría orígenes en connect-src.
        # El motor de analisis vive dentro del servidor: el navegador solo habla con el mismo origen.
        connect_src = "connect-src 'self';"
        csp = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "img-src 'self' data: blob:; "
            "font-src 'self' data: https://fonts.gstatic.com; "
            f"{connect_src} "
            "worker-src blob:; "
            "frame-src 'self' blob:; "
            "frame-ancestors 'self';"
        )
        handler.send_header("Content-Security-Policy", csp)


# ── Email (Resend API) ────────────────────────────────────────────────────────

def _email_html(title: str, body: str, cta_text: str = "", cta_url: str = "") -> str:
    """Genera un email HTML responsivo con branding SMART Validation."""
    cta_block = ""
    if cta_text and cta_url:
        # ADV-20: escapar cta_url para prevenir HTML injection si ALLOWED_ORIGIN contiene chars especiales
        safe_url = _html_mod.escape(cta_url, quote=True)
        safe_text = _html_mod.escape(cta_text)
        cta_block = (
            '<div style="text-align:center;margin:32px 0;">'
            f'<a href="{safe_url}" style="background:#1F3C56;color:#fff;padding:12px 28px;'
            'border-radius:4px;text-decoration:none;font-weight:bold;display:inline-block;">'
            f'{safe_text}</a></div>'
        )
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8"></head>'
        '<body style="margin:0;padding:0;background:#f4f6f8;font-family:Arial,sans-serif;">'
        '<table width="100%" cellpadding="0" cellspacing="0"><tr>'
        '<td align="center" style="padding:32px 16px;">'
        '<table width="560" cellpadding="0" cellspacing="0" '
        'style="background:#fff;border-radius:6px;overflow:hidden;'
        'box-shadow:0 2px 8px rgba(0,0,0,.08);">'
        '<tr><td style="background:#1F3C56;padding:20px 28px;">'
        '<span style="color:#fff;font-size:18px;font-weight:bold;">Alfa</span>'
        '<span style="color:#a0b4c8;font-size:12px;margin-left:12px;">Validación de sistemas</span>'
        '</td></tr>'
        '<tr><td style="padding:28px;">'
        f'<h2 style="color:#1F3C56;margin:0 0 16px 0;">{_html_mod.escape(title)}</h2>'
        f'<div style="color:#333;font-size:14px;line-height:1.6;">{body}</div>'
        f'{cta_block}'
        '<hr style="border:none;border-top:1px solid #e8e8e8;margin:24px 0;">'
        '<p style="color:#999;font-size:11px;margin:0;">Mensaje automático de Alfa. '
        'No respondas a este correo.</p>'
        '</td></tr></table></td></tr></table></body></html>'
    )


def _send_email(to: str, subject: str, html: str) -> None:
    """Envía email via Resend en un thread daemon. No-op si no hay API key configurada."""
    if not _RESEND_API_KEY or not to or "@" not in to:
        return
    day, _month = _budget_periods()
    if _budget_take([("email", day, _EMAIL_DAILY_LIMIT)]):
        sys.stderr.write(f"[email] tope diario de {_EMAIL_DAILY_LIMIT} emails alcanzado -- no se envía\n")
        return

    def _worker():
        payload = json.dumps({"from": _FROM_EMAIL, "to": [to],
                              "subject": subject, "html": html}).encode("utf-8")
        req = urllib.request.Request(
            "https://api.resend.com/emails",
            data=payload,
            headers={"Authorization": f"Bearer {_RESEND_API_KEY}",
                     "Content-Type": "application/json",
                     "User-Agent": "SmartValidation/1.0"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                if resp.status not in (200, 201):
                    sys.stderr.write(f"[email] HTTP {resp.status} al enviar\n")
        except Exception as exc:
            sys.stderr.write(f"[email] Falló el envío: {type(exc).__name__}\n")

    threading.Thread(target=_worker, daemon=True).start()


def _verify_bridge_key(handler) -> bool:
    """Autenticación servidor-a-servidor para /api/bridge/... (dirección Firmas -> acá) --
    nunca sesión de usuario, nunca cookie. Mismo patrón que require_service_token del lado de
    Firmas (app/deps.py): header X-Bridge-Key comparado con hmac.compare_digest contra el
    mismo BRIDGE_API_KEY que ya usa _bridge_request para la dirección inversa."""
    if not config._BRIDGE_API_KEY:
        return False
    provided = handler.headers.get("X-Bridge-Key", "")
    return hmac.compare_digest(provided, config._BRIDGE_API_KEY)


def _bridge_request(method: str, path: str, payload: dict | None = None, *, timeout: float = 15,
                    max_bytes: int | None = None) -> dict:
    """Llamada síncrona al bridge de la Suite de Revisión y Firmas (a diferencia de
    _send_email, acá NO corre en un thread daemon -- quien llama necesita saber si
    funcionó antes de decirle algo al usuario en la respuesta HTTP). Devuelve siempre un
    dict con "ok"; nunca lanza -- errores de red, HTTP o de config vuelven como
    {"ok": False, "error": ..., "status": <código HTTP o None>}."""
    if not _FIRMAS_BASE_URL or not config._BRIDGE_API_KEY:
        return {"ok": False, "error": "Bridge no configurado (falta FIRMAS_BASE_URL o BRIDGE_API_KEY)", "status": 503}

    url = f"{_FIRMAS_BASE_URL}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url, data=data,
        headers={"Content-Type": "application/json", "X-Bridge-Key": config._BRIDGE_API_KEY,
                 "User-Agent": "SmartValidation-Bridge/1.0"},
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read() if max_bytes is None else resp.read(max_bytes + 1)
            if max_bytes is not None and len(raw) > max_bytes:
                return {"ok": False, "error": "Respuesta demasiado grande", "status": resp.status}
            body = json.loads(raw or b"{}")
            body["ok"] = True
            body["status"] = resp.status
            return body
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read()).get("detail", exc.reason)
        except Exception:
            detail = exc.reason
        return {"ok": False, "error": str(detail), "status": exc.code}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "status": None}


_BRIDGE_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _bridge_sender_email(user, db=None) -> str | None:
    """Correo de la cuenta del gestor que dispara el envío (users.email), para que Firmas pueda
    asignar dueño automático al CREAR el proyecto. Minúscula, formato básico y <=254; si la
    cuenta no tiene correo (o es la cuenta de desarrollo sin fila), None y el campo no se manda."""
    uname = (user or {}).get("u")
    if not isinstance(uname, str) or not uname:
        return None
    try:
        row = (db or _get_db()).execute("SELECT email FROM users WHERE username = ?", (uname,)).fetchone()
    except Exception:
        return None
    v = row["email"] if row else None
    if not isinstance(v, str):
        return None
    v = v.strip().lower()
    if not v or len(v) > 254 or not _BRIDGE_EMAIL_RE.match(v):
        return None
    return v


def _bridge_sender_username(user) -> str | None:
    """Cuenta del gestor que dispara el envío: el `u` de la sesión YA autenticada (nunca un dato
    del cuerpo del pedido). Firmas lo guarda solo en el detalle de auditoría. Texto sin
    caracteres de control/formato y <=80; si no cumple, no se manda."""
    import unicodedata
    v = (user or {}).get("u")
    if not isinstance(v, str):
        return None
    v = v.strip()
    if not v or len(v) > 80 or any(unicodedata.category(ch) in ("Cc", "Cf", "Cs") for ch in v):
        return None
    return v


def _bridge_push_document(proj_id: str, doc_type: str, code: str | None = None,
                          sender_email: str | None = None, sender_username: str | None = None) -> dict:
    """Empuja el json_data de un documento propio hacia Firmas. El documento tiene que
    existir localmente -- esta función no valida el proyecto/rol, eso queda del lado
    del endpoint que la invoque (Fase 4).

    Viaja junto la empresa partner/cliente del proyecto (si está configurada) -- Firmas
    la guarda en su propia fila de proyecto y la usa para su vista previa de PDF (mismo
    renderer que acá). No es push automático: se actualiza en Firmas recién en el
    próximo envío de un documento, igual que las correcciones."""
    db = _get_db()
    row, err = _doc_resolve(db, proj_id, str(doc_type).upper(), code)
    if err:
        return err
    if not row:
        return {"ok": False, "error": "Documento no encontrado", "reason": "not_found", "status": 404}
    # Firmas recibe siempre el contrato crudo (nunca la envoltura del cliente)
    content = _doc_content(row)
    if not isinstance(content, dict):
        return {"ok": False, "error": "json_data corrupto, no se pudo parsear", "status": 500}

    proj_row = db.execute(
        f"SELECT {_pcode_sel()}name, system_name, cliente, partner_logo, involucrados, marca_blanca, marca_blanca_nombre FROM projects WHERE id=?", (proj_id,)
    ).fetchone()
    # Siempre se manda (aunque esté vacío) -- si se omitiera cuando no hay logo, Firmas nunca
    # se enteraba de que se lo sacó y quedaba con el branding viejo para siempre (encontrado
    # en revisión de Codex, 2026-09-19: limpiar el logo en Validación no se propagaba). El
    # gate de si se MUESTRA en el PDF sigue siendo la presencia del logo (ver
    # _api_project_set_branding y template-base.js), esto es solo la sincronización.
    branding = {
        "name": (proj_row["cliente"] or "") if proj_row else "",
        "logo": (proj_row["partner_logo"] or None) if proj_row else None,
    }

    path = f"/bridge/projects/{quote(proj_id, safe='')}/documents/{quote(doc_type, safe='')}"
    body = {"json_data": content, "branding": branding}
    ident = _bridge_project_identity(proj_row)
    if ident:
        body["project"] = ident
    if sender_email:
        body["sender_email"] = sender_email
    if sender_username:
        body["sender_username"] = sender_username
    return _bridge_request("PUT", path, body)


def _bridge_project_identity(proj_row) -> dict:
    """Identidad del proyecto para la carátula del Libro de Firmas: código legible (projects.code,
    p. ej. ABC-SIS-001), nombre y nombre del sistema. Campos opcionales del lado de Firmas; solo
    viajan los que existen y son texto (con los mismos largos máximos que valida Firmas), así un
    dato corrupto nunca hace fallar el envío del documento. code NULL = no evaluado: no se manda."""
    if not proj_row:
        return {}
    import unicodedata
    ident = {}
    for key, col, maxlen in (("code", "code", 64), ("name", "name", 200), ("system_name", "system_name", 200)):
        try:
            v = proj_row[col]
        except (KeyError, IndexError):
            continue
        if not isinstance(v, str):
            continue
        v = "".join(ch for ch in v if unicodedata.category(ch) not in ("Cc", "Cf", "Cs")).strip()[:maxlen].strip()
        ident[key] = v
    # Involucrados confirmados (solo nombre y rol; nunca correos). NULL = nunca cargados: no se manda y Firmas no toca lo suyo.
    try:
        crudo = proj_row["involucrados"]
    except (KeyError, IndexError):
        crudo = None
    if isinstance(crudo, str) and crudo.strip():
        lista = _involucrados_leer(crudo)
        ident["involucrados"] = [{"nombre": x["nombre"], "rol": x["rol"]} for x in lista]
    # Marca blanca: NULL = nunca configurada (no se manda y Firmas no toca lo suyo); 0/1 viaja siempre junto con el nombre.
    try:
        mb = proj_row["marca_blanca"]
        mb_nombre = proj_row["marca_blanca_nombre"]
    except (KeyError, IndexError):
        mb = None
        mb_nombre = None
    if mb in (0, 1):
        ident["marca_blanca"] = bool(mb)
        ident["marca_blanca_nombre"] = _pers_texto_limpio(mb_nombre or "", _MARCA_BLANCA_NOMBRE_MAX) or ""
    return ident


def _bridge_ensure_body(name: str, sender_email: str | None = None, sender_username: str | None = None) -> dict:
    body = {"display_name": name}
    if sender_email:
        body["sender_email"] = sender_email
    if sender_username:
        body["sender_username"] = sender_username
    return body


def _bridge_configurado() -> bool:
    """El puente a Firmas solo se usa si están FIRMAS_BASE_URL y BRIDGE_API_KEY (mismo criterio que _bridge_request)."""
    return bool(_FIRMAS_BASE_URL and config._BRIDGE_API_KEY)


def _bridge_sync_body(proj_id: str, user, db) -> dict | None:
    """Cuerpo del PUT /bridge/projects/{id}: nombre + remitente + identidad completa (código, nombre,
    sistema, involucrados, marca blanca) + cliente/logo, leídos de la base ya confirmada. Mismos
    helpers que el envío de un documento (_bridge_project_identity y el bloque branding). None si el
    proyecto no existe."""
    row = db.execute(
        f"SELECT {_pcode_sel()}name, system_name, cliente, partner_logo, involucrados, marca_blanca, marca_blanca_nombre "
        "FROM projects WHERE id=?", (proj_id,)
    ).fetchone()
    if not row:
        return None
    body = _bridge_ensure_body(row["name"] or proj_id, _bridge_sender_email(user, db), _bridge_sender_username(user))
    ident = _bridge_project_identity(row)
    if ident:
        body["project"] = ident
    # Siempre viaja (aunque esté vacío): así Firmas se entera de que se quitó el cliente o el logo.
    body["branding"] = {"name": row["cliente"] or "", "logo": row["partner_logo"] or None}
    return body


def _bridge_huella_proyecto(db, proj_id: str):
    """(código, nombre, sistema, cliente) del proyecto, para saber si un guardado los cambió. None si el
    puente no está configurado (no se lee nada) o el proyecto no existe todavía."""
    if not _bridge_configurado():
        return None
    try:
        r = db.execute(f"SELECT {_pcode_sel()}name, system_name, cliente FROM projects WHERE id=?", (proj_id,)).fetchone()
        if not r:
            return None
        out = []
        for k in ("code", "name", "system_name", "cliente"):
            try:
                out.append(r[k])
            except (KeyError, IndexError):
                out.append(None)
        return tuple(out)
    except Exception:
        return None


_BRIDGE_SYNC_ESPERA_S = 1.5
_BRIDGE_SYNC_LOCK = threading.Lock()
_BRIDGE_SYNC_PENDIENTE: dict = {}   # proj_id -> último cuerpo por enviar (gana el más nuevo)
_BRIDGE_SYNC_ACTIVOS: set = set()   # proyectos con un hilo enviando ahora (los envíos de uno van en orden)


def _bridge_sync_project(proj_id: str, user, db) -> None:
    """Lleva a Firmas la identidad del proyecto apenas cambia en el gestor (creación, importación,
    guardado de datos, cliente/logo, marca blanca, involucrados). Llamar DESPUÉS del COMMIT.

    No bloquea ni hace fallar nunca la respuesta al usuario: el cuerpo se lee acá (misma conexión del
    pedido) y el envío va en un hilo daemon, con un solo reintento tras una espera corta si Firmas no
    responde o devuelve 5xx. Si dos cambios seguidos del mismo proyecto se cruzan, se manda solo el más
    nuevo y en orden (nunca llega uno viejo después de uno nuevo). Si falla igual, queda un log sin datos
    y nada más: el próximo envío de un documento vuelve a llevar todo. No hace nada si el puente no está
    configurado."""
    try:
        if not _bridge_configurado() or not _is_valid_proj_id(proj_id):
            return
        body = _bridge_sync_body(proj_id, user, db)
    except Exception as exc:
        print(f"[bridge] no se pudo preparar la sincronización de '{proj_id}': {type(exc).__name__}")
        return
    if body is None:
        return
    path = f"/bridge/projects/{quote(proj_id, safe='')}"

    def _worker():
        try:
            while True:
                with _BRIDGE_SYNC_LOCK:
                    cuerpo = _BRIDGE_SYNC_PENDIENTE.pop(proj_id, None)
                    if cuerpo is None:
                        _BRIDGE_SYNC_ACTIVOS.discard(proj_id)
                        return
                status = None
                for intento in (1, 2):
                    result = _bridge_request("PUT", path, cuerpo)
                    if result.get("ok"):
                        break
                    status = result.get("status")
                    if isinstance(status, int) and 400 <= status < 500:
                        break           # un rechazo del pedido no se arregla reintentando
                    if intento == 1:
                        time.sleep(_BRIDGE_SYNC_ESPERA_S)
                if not result.get("ok"):
                    print(f"[bridge] no se pudo sincronizar el proyecto '{proj_id}' con Omega (no bloqueante, HTTP {status})")
        except BaseException:
            with _BRIDGE_SYNC_LOCK:
                _BRIDGE_SYNC_ACTIVOS.discard(proj_id)
            raise

    with _BRIDGE_SYNC_LOCK:
        _BRIDGE_SYNC_PENDIENTE[proj_id] = body
        if proj_id in _BRIDGE_SYNC_ACTIVOS:
            return
        _BRIDGE_SYNC_ACTIVOS.add(proj_id)
    try:
        threading.Thread(target=_worker, daemon=True).start()
    except Exception:
        with _BRIDGE_SYNC_LOCK:
            _BRIDGE_SYNC_ACTIVOS.discard(proj_id)
            _BRIDGE_SYNC_PENDIENTE.pop(proj_id, None)


def _bridge_pull_comments(proj_id: str, doc_type: str) -> dict:
    """Trae los comentarios de revisión de un documento desde Firmas. Solo lectura --
    no se persisten acá, Firmas sigue siendo la única fuente de verdad de comentarios."""
    path = f"/bridge/projects/{quote(proj_id, safe='')}/documents/{quote(doc_type, safe='')}/comments"
    return _bridge_request("GET", path)


# ── Estado de aprobacion consultado a Firmas (solo lectura, caché corto, falla cerrado) ──────────────
# Firmas es la unica fuente de verdad: aca nunca se persiste. Cualquier duda -> "sin dato" (no aprobado).
_FIRMA_TIMEOUT_S = 3
_FIRMA_TTL_OK_S = float(os.environ.get("FIRMA_STATUS_TTL_S", "30") or 30)
_FIRMA_TTL_FALLO_S = float(os.environ.get("FIRMA_STATUS_TTL_FALLO_S", "5") or 5)
_FIRMA_CACHE_MAX = 500
_FIRMA_MAX_BYTES = 2 * 1024 * 1024
_FIRMA_CACHE: "collections.OrderedDict[str, tuple]" = collections.OrderedDict()   # proj_id -> (vence, remoto|None)
_FIRMA_CACHE_LOCK = threading.Lock()
_FIRMA_ROUNDS = (None, "open", "sealed", "cancelled")


def _firma_entrada_valida(d) -> tuple:
    """Valida UN documento de la respuesta de Firmas campo por campo. Devuelve (doc_type, entrada|None):
    entrada None = documento invalido (se omite, nunca se corrige); doc_type None = ni siquiera se sabe cual es."""
    if not isinstance(d, dict):
        return None, None
    t = d.get("doc_type")
    if not isinstance(t, str) or not _is_valid_doc_type(t):
        return None, None
    t = t.upper()
    def _int(v):
        return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 10000
    status, locked, rc = d.get("status"), d.get("locked"), d.get("review_closed")
    rnd, sealed_at, jh = d.get("approval_round"), d.get("sealed_at"), d.get("json_hash")
    tot, sig = d.get("signers_total"), d.get("signers_signed")
    if status not in ("in_review", "locked") or not isinstance(locked, bool) or not isinstance(rc, bool):
        return t, None
    if rnd not in _FIRMA_ROUNDS or (rnd is not None and not isinstance(rnd, str)):
        return t, None
    if sealed_at is not None and (not isinstance(sealed_at, str) or len(sealed_at) > 64):
        return t, None
    if jh is not None and (not isinstance(jh, str) or len(jh) > 128):
        return t, None
    if not _int(tot) or not _int(sig) or sig > tot:
        return t, None
    if locked and rnd == "sealed":
        estado = "aprobado"
    elif rnd == "open":
        estado = "en_aprobacion"
    else:
        estado = "en_revision"
    # sealed_at solo acompana a un sellado afirmado por Firmas; json_hash queda guardado para comparar mas adelante.
    return t, {"estado": estado, "sealed_at": sealed_at if estado == "aprobado" else None,
               "signers_total": tot, "signers_signed": sig, "json_hash": jh if estado == "aprobado" else None}


def _firma_parsear(body) -> dict | None:
    """Respuesta de Firmas -> {DOC_TYPE: entrada|None} o None si la respuesta entera no es confiable.
    Un doc_type repetido es ambiguo: queda en None (omitido)."""
    if not isinstance(body, dict) or body.get("ok") is not True or not isinstance(body.get("documents"), list):
        return None
    out: dict = {}
    for d in body["documents"][:2000]:
        t, e = _firma_entrada_valida(d)
        if t is None:
            continue
        out[t] = None if (t in out or e is None) else e
    return out


def _firma_remoto(proj_id: str, fresh: bool = False) -> dict | None:
    """Estado remoto de los documentos de un proyecto (con caché), o None si no hay dato confiable.
    El proj_id se valida antes de ir a la ruta; la URL de Firmas sale solo de configuracion.
    fresh=True ignora la caché para LEER (las escrituras no pueden decidir con un dato de hace 30 s: el
    documento pudo sellarse justo ahora); igual guarda el resultado para las lecturas de pantalla.
    fresh="cache": solo la cache vigente, sin consulta remota (para decidir dentro de una transaccion de escritura)."""
    if not _is_valid_proj_id(proj_id) or not _FIRMAS_BASE_URL or not config._BRIDGE_API_KEY:
        return None
    now = time.monotonic()
    solo_cache = fresh == "cache"       # dentro de una transaccion de escritura no se sale a la red: lo que no esta en cache es "sin dato"
    with _FIRMA_CACHE_LOCK:
        hit = _FIRMA_CACHE.get(proj_id)
        if hit is not None:
            if now < hit[0] and (solo_cache or not fresh):
                return hit[1]
            _FIRMA_CACHE.pop(proj_id, None)         # nunca se sirve un valor vencido
    if solo_cache:
        return None
    remoto = None
    try:
        r = _bridge_request("GET", f"/bridge/projects/{quote(proj_id, safe='')}/documents-status",
                            timeout=_FIRMA_TIMEOUT_S, max_bytes=_FIRMA_MAX_BYTES)
        if r.get("ok"):
            remoto = _firma_parsear(r)
    except Exception as e:
        print(f"[firma-status] error inesperado: {type(e).__name__}")
    ttl = _FIRMA_TTL_OK_S if remoto is not None else _FIRMA_TTL_FALLO_S
    with _FIRMA_CACHE_LOCK:
        _FIRMA_CACHE.pop(proj_id, None)
        t = time.monotonic()
        for k in [k for k, v in _FIRMA_CACHE.items() if t >= v[0]]:
            _FIRMA_CACHE.pop(k, None)
        while len(_FIRMA_CACHE) >= _FIRMA_CACHE_MAX:
            _FIRMA_CACHE.popitem(last=False)         # descarta el mas viejo
        _FIRMA_CACHE[proj_id] = (t + ttl, remoto)
    return remoto


def _firma_estados(proj_id: str, doc_types) -> dict:
    """{'disponible': bool, 'documentos': {DOC_TYPE: {estado, sealed_at, signers_total, signers_signed}}}
    para los documentos que existen en Validation. Nunca lanza."""
    try:
        remoto = _firma_remoto(proj_id)
    except Exception:
        remoto = None
    if remoto is None:
        return {"disponible": False, "documentos": {}}
    docs = {}
    for t in doc_types:
        k = str(t).upper()
        if k not in remoto:
            docs[t] = {"estado": "no_enviado", "sealed_at": None, "signers_total": 0, "signers_signed": 0}
        elif remoto[k] is not None:                  # invalido -> omitido
            e = remoto[k]
            docs[t] = {"estado": e["estado"], "sealed_at": e["sealed_at"],
                       "signers_total": e["signers_total"], "signers_signed": e["signers_signed"]}
    return {"disponible": True, "documentos": docs}


# ── Firmantes sellados (people-book del proyecto): solo lectura, nombres de personas, falla cerrado ─────
_SIGNERS_CACHE: "collections.OrderedDict[str, tuple]" = collections.OrderedDict()   # proj_id -> (vence, lista|None)
_SIGNERS_CACHE_LOCK = threading.Lock()
_SIGNERS_MAX_ENTRIES = 5000
_SIGNERS_CAMPOS = ("doc_type", "round_status", "phase", "signed_at", "role_label", "display_name",
                   "signature_name", "username", "sign_order", "audit_hash", "json_hash")


def _signer_entrada_valida(d) -> dict | None:
    """Valida UNA entrada de sealed-signers campo por campo. Devuelve solo los campos del contrato
    (doc_type en mayusculas) o None si es invalida (se omite, nunca se corrige)."""
    if not isinstance(d, dict):
        return None
    t = d.get("doc_type")
    if not isinstance(t, str) or not _is_valid_doc_type(t):
        return None
    sa = d.get("signed_at")
    if isinstance(sa, bool) or not isinstance(sa, (int, float)) or not math.isfinite(sa) or sa <= 0:
        return None
    if d.get("round_status") != "sealed":
        return None

    def _txt(v, maximo, obligatorio=False):
        if v is None:
            return not obligatorio
        return isinstance(v, str) and len(v) <= maximo and (not obligatorio or bool(v.strip()))
    so = d.get("sign_order")
    if so is not None and (isinstance(so, bool) or not isinstance(so, int) or not 0 <= so <= 10000):
        return None
    if not (_txt(d.get("phase"), 200) and _txt(d.get("role_label"), 200) and _txt(d.get("display_name"), 200, True)
            and _txt(d.get("signature_name"), 200) and _txt(d.get("username"), 200)
            and _txt(d.get("audit_hash"), 128) and _txt(d.get("json_hash"), 128)):
        return None
    out = {k: d.get(k) for k in _SIGNERS_CAMPOS}
    out["doc_type"] = t.upper()
    return out


def _bridge_get_sealed_signers(proj_id: str) -> list | None:
    """Firmantes sellados de un proyecto desde Firmas (GET /bridge/projects/{p}/sealed-signers), validados entrada
    por entrada, o None = sin dato (puente sin configurar, Firmas caido/lento, respuesta no confiable). Nunca lanza.
    Timeout 3 s, tope 2 MB, cache corta (los fallos tambien). No registra nombres en logs."""
    if not _is_valid_proj_id(proj_id) or not _FIRMAS_BASE_URL or not config._BRIDGE_API_KEY:
        return None
    now = time.monotonic()
    with _SIGNERS_CACHE_LOCK:
        hit = _SIGNERS_CACHE.pop(proj_id, None)
        if hit is not None and now < hit[0]:
            _SIGNERS_CACHE[proj_id] = hit
            return hit[1]
    lista = None
    try:
        r = _bridge_request("GET", f"/bridge/projects/{quote(proj_id, safe='')}/sealed-signers",
                            timeout=_FIRMA_TIMEOUT_S, max_bytes=_FIRMA_MAX_BYTES)
        if r.get("ok") is True and isinstance(r.get("entries"), list):
            lista = []
            # `entries` = aprobacion; `review_entries` (clave aditiva, Firmas nuevo) = revision. Cada una se valida igual.
            extra = r.get("review_entries") if isinstance(r.get("review_entries"), list) else []
            for d in r["entries"][:_SIGNERS_MAX_ENTRIES]:
                e = _signer_entrada_valida(d)
                if e is not None:
                    lista.append(e)
            for d in extra[:_SIGNERS_MAX_ENTRIES]:
                e = _signer_entrada_valida(d)
                if e is not None:
                    e["phase"] = "review"        # esta clave es solo revision: no puede hacerse pasar por aprobacion
                    lista.append(e)
            lista = lista[:_SIGNERS_MAX_ENTRIES]  # el tope vale para el total, no para cada clave
    except Exception as e:
        print(f"[people-book] error inesperado: {type(e).__name__}")
        lista = None
    ttl = _FIRMA_TTL_OK_S if lista is not None else _FIRMA_TTL_FALLO_S
    with _SIGNERS_CACHE_LOCK:
        t = time.monotonic()
        for k in [k for k, v in _SIGNERS_CACHE.items() if t >= v[0]]:
            _SIGNERS_CACHE.pop(k, None)
        while len(_SIGNERS_CACHE) >= _FIRMA_CACHE_MAX:
            _SIGNERS_CACHE.popitem(last=False)
        _SIGNERS_CACHE[proj_id] = (t + ttl, lista)
    return lista


# ── Personal del proyecto: registro DERIVADO (firmantes sellados en Firmas + involucrados confirmados) ────────────
# No es un documento: no se firma, no se envia a Firmas y no cuenta como pendiente. Nunca incluye correos.
_INVOLUCRADOS_MAX = 50
_INVOLUCRADOS_NOMBRE_MAX = 120
_INVOLUCRADOS_ROL_MAX = 120
_PERSONAL_PROPUESTOS_MAX = 50
_PERSONAL_ULTIMO: "collections.OrderedDict[str, tuple]" = collections.OrderedDict()   # proj_id -> (cuando, firmantes)
_PERSONAL_ULTIMO_LOCK = threading.Lock()
_PERSONAL_ULTIMO_MAX = 200
_PERSONAL_ORDEN_TIPOS = ("HLRA", "VP", "URS", "FRS", "DS", "RA", "IRA", "RRM", "MTR", "PIQ", "IIQ", "RIQ", "POQ", "IOQ",
                         "NCR", "ROQ", "PPQ", "IPQ", "RPQ", "VSR", "AEX", "EVRA", "EVPROT", "EVIR")


def _pers_texto_limpio(v, maximo: int) -> str | None:
    """Texto sin caracteres de control/formato/sustitutos y sin espacios en los bordes; None si no es texto o si trae
    caracteres no permitidos o se pasa del maximo (nunca se corrige: se rechaza)."""
    import unicodedata
    if not isinstance(v, str):
        return None
    if any(unicodedata.category(ch) in ("Cc", "Cf", "Cs") for ch in v):
        return None
    v = v.strip()
    return v if len(v) <= maximo else None


def _pers_clave(nombre: str) -> str:
    """Clave para comparar nombres de personas: sin tildes, sin mayusculas, espacios colapsados."""
    import unicodedata
    base = unicodedata.normalize("NFKD", str(nombre or ""))
    base = "".join(ch for ch in base if not unicodedata.combining(ch))
    return " ".join(base.casefold().split())


def _pers_iniciales(nombre: str) -> str:
    partes = [p for p in str(nombre or "").replace(".", " ").split() if p]
    if not partes:
        return ""
    if len(partes) == 1:
        return partes[0][:2].upper()
    return (partes[0][0] + partes[-1][0]).upper()


_MARCA_BLANCA_NOMBRE_MAX = 80


def _marca_blanca_normalizar(proj: dict) -> None:
    """Deja marca_blanca como booleano y marca_blanca_nombre como texto en una fila de proyecto (si la fila las trae)."""
    if "marca_blanca" in proj:
        proj["marca_blanca"] = proj["marca_blanca"] == 1
    if "marca_blanca_nombre" in proj:
        proj["marca_blanca_nombre"] = _pers_texto_limpio(proj["marca_blanca_nombre"] or "", _MARCA_BLANCA_NOMBRE_MAX) or ""


def _marca_blanca_validar(data):
    """Valida el cuerpo de POST /marca-blanca: solo {marca_blanca: bool, marca_blanca_nombre: str 0-80 sin caracteres de
    control}, tipos exactos. Devuelve ((activa, nombre), None) o (None, mensaje). Nunca corrige: rechaza."""
    if not isinstance(data, dict) or set(data) != {"marca_blanca", "marca_blanca_nombre"}:
        return None, "El cuerpo debe traer solo «marca_blanca» y «marca_blanca_nombre»."
    if not isinstance(data["marca_blanca"], bool):
        return None, "marca_blanca debe ser verdadero o falso"
    nombre = _pers_texto_limpio(data["marca_blanca_nombre"], _MARCA_BLANCA_NOMBRE_MAX)
    if nombre is None or nombre != data["marca_blanca_nombre"]:
        return None, f"marca_blanca_nombre inválido (texto de hasta {_MARCA_BLANCA_NOMBRE_MAX} caracteres, sin caracteres de control ni espacios en los bordes)"
    return (data["marca_blanca"], nombre), None


def _involucrados_validar(valor):
    """Valida la lista que manda el cliente. Devuelve (lista_limpia, None) o (None, mensaje). Campos extra rechazados."""
    if not isinstance(valor, list):
        return None, "involucrados debe ser una lista"
    if len(valor) > _INVOLUCRADOS_MAX:
        return None, f"demasiadas personas (máx {_INVOLUCRADOS_MAX})"
    limpia, vistos = [], set()
    for i, it in enumerate(valor, 1):
        if not isinstance(it, dict):
            return None, f"persona {i}: formato inválido"
        extra = set(it) - {"nombre", "rol"}
        if extra:
            return None, f"persona {i}: campos no permitidos"
        nombre = _pers_texto_limpio(it.get("nombre"), _INVOLUCRADOS_NOMBRE_MAX)
        if not nombre:
            return None, f"persona {i}: el nombre es obligatorio (1 a {_INVOLUCRADOS_NOMBRE_MAX} caracteres, sin caracteres de control)"
        rol_crudo = it.get("rol", "")
        rol = _pers_texto_limpio("" if rol_crudo is None else rol_crudo, _INVOLUCRADOS_ROL_MAX)
        if rol is None:
            return None, f"persona {i}: rol inválido (máx {_INVOLUCRADOS_ROL_MAX} caracteres, sin caracteres de control)"
        k = _pers_clave(nombre)
        if k in vistos:
            return None, f"persona {i}: el nombre está repetido"
        vistos.add(k)
        limpia.append({"nombre": nombre, "rol": rol})
    return limpia, None


def _involucrados_leer(crudo) -> list:
    """Lista guardada (JSON) -> [{nombre, rol}]. Defensivo: un valor corrupto o entradas invalidas se ignoran."""
    try:
        v = json.loads(crudo) if isinstance(crudo, str) and crudo.strip() else []
    except Exception:
        return []
    if not isinstance(v, list):
        return []
    out = []
    for it in v[:_INVOLUCRADOS_MAX]:
        if not isinstance(it, dict):
            continue
        nombre = _pers_texto_limpio(it.get("nombre"), _INVOLUCRADOS_NOMBRE_MAX)
        rol = _pers_texto_limpio(it.get("rol") or "", _INVOLUCRADOS_ROL_MAX)
        if nombre:
            out.append({"nombre": nombre, "rol": rol or ""})
    return out


def _personal_firmantes_sellados(db, proj_id: str, estados=None):
    """(disponible, entradas): firmantes sellados de documentos APROBADOS cuyo tipo tiene un solo documento en Validation.
    Misma regla que /people-book (esa ruta usa esta funcion). Cualquier duda -> (False, []).
    `estados` (opcional): el resultado de `_firma_estados` ya consultado en este mismo pedido para los mismos tipos de
    documento; evita consultar a Firmas otra vez. Sin el, se consulta (comportamiento de siempre)."""
    try:
        rows = db.execute("SELECT doc_type FROM documents WHERE project_id=?", (proj_id,)).fetchall()
        por_tipo: dict = {}
        for r in rows:
            k = str(r["doc_type"] or "").upper()
            por_tipo[k] = por_tipo.get(k, 0) + 1
        est = estados if estados is not None else _firma_estados(proj_id, list(por_tipo))
        if not est["disponible"]:
            return False, []
        aprobados = {t for t, e in est["documentos"].items()
                     if e.get("estado") == "aprobado" and por_tipo.get(t) == 1}
        if not aprobados:
            return True, []
        lista = _bridge_get_sealed_signers(proj_id)
        if lista is None:
            return False, []
        return True, [e for e in lista if e["doc_type"] in aprobados]
    except Exception as e:
        print(f"[people-book] error inesperado: {type(e).__name__}")
        return False, []


def _personal_agrupar_firmantes(entradas) -> list:
    """Una fila por persona: nombre, iniciales, roles con los que firmo y documentos (tipo, fase, fecha)."""
    grupos: dict = {}
    for e in sorted(entradas, key=lambda x: (x.get("signed_at") or 0, x.get("sign_order") or 0)):
        nombre = " ".join(str(e.get("display_name") or "").split())
        if not nombre:
            continue
        usuario = str(e.get("username") or "").strip().casefold()
        clave = "u:" + usuario if usuario else "n:" + _pers_clave(nombre)
        g = grupos.setdefault(clave, {"nombre": nombre, "roles": [], "docs": {}})
        g["nombre"] = nombre
        fase = "approval" if e.get("phase") == "approval" else "review"
        rol = " ".join(str(e.get("role_label") or "").split()) or ("Aprobador" if fase == "approval" else "Revisor")
        if rol not in g["roles"]:
            g["roles"].append(rol)
        g["docs"][(e["doc_type"], fase)] = e.get("signed_at")
    out = []
    for g in grupos.values():
        docs = [{"doc_type": t, "fase": f, "fecha": fecha} for (t, f), fecha in g["docs"].items()]
        docs.sort(key=lambda d: (_PERSONAL_ORDEN_TIPOS.index(d["doc_type"]) if d["doc_type"] in _PERSONAL_ORDEN_TIPOS else 99,
                                 d["doc_type"], d["fase"]))
        out.append({"nombre": g["nombre"], "iniciales": _pers_iniciales(g["nombre"]), "roles": g["roles"], "documentos": docs})
    out.sort(key=lambda f: _pers_clave(f["nombre"]))
    return out


def _personal_propuestos(db, proj_id: str, user, excluidos: set) -> list:
    """Personas que figuran en el proyecto sin ser firmantes ni involucrados confirmados: ejecutores de las pruebas
    y personas del registro de personal escrito a mano (documento PEOPLE viejo, que no se toca). El usuario confirma."""
    nombres_sa = _nombres_superadmin(db)
    cand: list = []            # (nombre, rol, fuente)
    try:
        row = db.execute("SELECT snapshot_json FROM projects WHERE id=?", (proj_id,)).fetchone()
        snap = json.loads(row["snapshot_json"]) if row and row["snapshot_json"] else {}
    except Exception:
        snap = {}
    if isinstance(snap, dict):
        vistos_txt = []
        if isinstance(snap.get("executor"), str):
            vistos_txt.append(snap["executor"])
        for t in (snap.get("tests") if isinstance(snap.get("tests"), list) else [])[:5000]:
            if not isinstance(t, dict):
                continue
            if isinstance(t.get("executor"), str):
                vistos_txt.append(t["executor"])
            for ev in (t.get("evidences") if isinstance(t.get("evidences"), list) else [])[:200]:
                if isinstance(ev, dict) and isinstance(ev.get("executor"), str):
                    vistos_txt.append(ev["executor"])
        for n in vistos_txt:
            cand.append((n, "Ejecutor de pruebas", "ejecucion"))
    try:
        usuarios = [r["executed_by"] for r in db.execute(
            "SELECT DISTINCT executed_by FROM test_executions WHERE project_id=?", (proj_id,)).fetchall()]
        usuarios = [u for u in usuarios if isinstance(u, str) and u and u != "dev" and u not in nombres_sa]
        for u, n in _reporte_nombres_visibles(db, usuarios).items():
            cand.append((n, "Ejecutor de pruebas", "ejecucion"))
    except Exception as e:
        print(f"[personal] ejecuciones no disponibles: {type(e).__name__}")
    try:
        for r in db.execute("SELECT * FROM documents WHERE project_id=? AND UPPER(doc_type)='PEOPLE'", (proj_id,)).fetchall():
            c = _doc_content(r)
            personas = c.get("personas") if isinstance(c, dict) else None
            for p in (personas if isinstance(personas, list) else [])[:200]:
                if isinstance(p, dict):
                    cand.append((p.get("nombre"), p.get("rol") or "", "registro_anterior"))
    except Exception as e:
        print(f"[personal] registro anterior no disponible: {type(e).__name__}")
    out, vistos = [], set(excluidos)
    for nombre, rol, fuente in cand:
        n = _pers_texto_limpio(" ".join(nombre.split()) if isinstance(nombre, str) else None, _INVOLUCRADOS_NOMBRE_MAX)
        if not n or _pers_clave(n) in vistos:
            continue
        vistos.add(_pers_clave(n))
        r = _pers_texto_limpio(" ".join(rol.split()) if isinstance(rol, str) else "", _INVOLUCRADOS_ROL_MAX) or ""
        out.append({"nombre": n, "iniciales": _pers_iniciales(n), "rol": r, "origen": "propuesto", "fuente": fuente})
        if len(out) >= _PERSONAL_PROPUESTOS_MAX:
            break
    return out


# Motor de analisis: libreria de Python dentro de este proceso (analytics-service/app/motor.py). Sin subproceso,
# sin servidor web aparte y sin HTTP interno: se importa una vez y se llama directo. En la imagen de Docker esta en
# ROOT_DIR/analytics-service; en el repo, un nivel arriba de SMART_Validation/.
_MOTOR_TIMEOUT_S = 60                      # tiempo maximo de una llamada al motor
_MOTOR_MAX_BODY_BYTES = 20 * 1024 * 1024   # tope del pedido a /api/analytics/* (un documento tiene tope de 5 MB)
_MOTOR_CONCURRENTES = threading.BoundedSemaphore(4)   # una llamada colgada no puede acumular hilos sin limite
_MOTOR_LOCK = threading.Lock()
_MOTOR_MOD = None
_MOTOR_INTENTADO = False


def _carpeta_motor():
    for cand in (os.path.join(ROOT_DIR, "analytics-service"),
                 os.path.join(os.path.dirname(ROOT_DIR), "analytics-service")):
        if os.path.isfile(os.path.join(cand, "app", "motor.py")):
            return cand
    return None


def _cargar_motor():
    """Modulo del motor (app.motor) cargado una sola vez bajo el nombre `smart_motor`, o None si no se encuentra.
    Nunca lanza: sin motor, las funciones que lo usan responden 503 claro y el resto del servidor sigue."""
    global _MOTOR_MOD, _MOTOR_INTENTADO
    if _MOTOR_MOD is not None or _MOTOR_INTENTADO:
        return _MOTOR_MOD
    with _MOTOR_LOCK:
        if _MOTOR_MOD is not None or _MOTOR_INTENTADO:
            return _MOTOR_MOD
        _MOTOR_INTENTADO = True
        try:
            import importlib
            import importlib.util
            carpeta = _carpeta_motor()
            if not carpeta:
                print("[motor] No se encontró analytics-service/app: el análisis queda deshabilitado.")
                return None
            paquete = os.path.join(carpeta, "app")
            spec = importlib.util.spec_from_file_location(
                "smart_motor", os.path.join(paquete, "__init__.py"), submodule_search_locations=[paquete])
            mod = importlib.util.module_from_spec(spec)
            sys.modules["smart_motor"] = mod
            spec.loader.exec_module(mod)
            _MOTOR_MOD = importlib.import_module("smart_motor.motor")
        except Exception as e:
            sys.modules.pop("smart_motor", None)
            print(f"[motor] No se pudo cargar el motor de análisis: {type(e).__name__}")
            _MOTOR_MOD = None
        return _MOTOR_MOD


def _llamar_motor(metodo: str, ruta: str, cuerpo, timeout: float = None) -> tuple:
    """(estado_http, dict) de una llamada al motor. NUNCA lanza ni cuelga la peticion: corre en un hilo aparte con
    tiempo maximo; una falla se registra solo con el nombre de la excepcion (sin datos de los documentos)."""
    motor = _cargar_motor()
    if motor is None:
        return 503, {"ok": False, "error": "El motor de análisis no está disponible en este servidor."}
    espera = _MOTOR_TIMEOUT_S if timeout is None else timeout
    if not _MOTOR_CONCURRENTES.acquire(timeout=min(espera, 5)):
        return 503, {"ok": False, "error": "El motor de análisis está ocupado. Probá de nuevo en unos segundos."}
    salida = []

    def _correr():
        try:
            salida.append(motor.responder(metodo, ruta, cuerpo))
        except BaseException as e:   # el motor nunca debe tirar abajo al servidor
            sys.stderr.write(f"[motor] {metodo} {ruta} falló: {type(e).__name__}\n")
            salida.append((500, {"ok": False, "error": "El motor de análisis no pudo procesar los documentos."}))
        finally:
            _MOTOR_CONCURRENTES.release()

    try:
        hilo = threading.Thread(target=_correr, name="motor-analisis", daemon=True)
        hilo.start()
    except Exception:
        _MOTOR_CONCURRENTES.release()
        return 503, {"ok": False, "error": "El motor de análisis no pudo arrancar. Probá de nuevo."}
    hilo.join(espera)
    if not salida:
        sys.stderr.write(f"[motor] {metodo} {ruta} superó el tiempo máximo ({espera} s)\n")
        return 504, {"ok": False, "error": "El análisis tardó demasiado y se canceló. "
                                           "Probá con menos documentos o avisá al administrador."}
    return salida[0]


def _docs_for_engine(db, proj_id: str) -> dict:
    """{DOC_TYPE: contrato} de los documentos del proyecto para el motor de analitica, leidos con _doc_content
    (contrato crudo aunque la fila vieja guarde la envoltura). Si un tipo tiene varios documentos, el contrato
    es sintetico: copia superficial del primero (por codigo) con `secciones` = concatenacion de las `secciones`
    de todos en orden de codigo (asi el inventario de ids cubre todos los modulos). Filas ilegibles se omiten."""
    _heal_null_codes(db, proj_id)
    rows = db.execute("SELECT * FROM documents WHERE project_id=?", (proj_id,)).fetchall()
    por_tipo: dict = {}
    for r in rows:
        c = _doc_content(r)
        if not isinstance(c, dict):
            continue
        por_tipo.setdefault(str(r["doc_type"] or "").upper(), []).append((_row_code(r), str(r["id"]), c))
    out = {}
    for t, items in por_tipo.items():
        items.sort(key=lambda x: (x[0], x[1]))
        if len(items) == 1:
            out[t] = items[0][2]
            continue
        merged = dict(items[0][2])
        secciones = []
        for _c, _i, contrato in items:
            s = contrato.get("secciones")
            if isinstance(s, list):
                secciones.extend(s)
        merged["secciones"] = secciones
        out[t] = merged
    return out


def _bloqueos_de_coherencia_para_crear(db, proj_id: str, doc_type: str):
    """blockingIssues del context pack si CREAR el primer documento de este tipo en el proyecto debe frenarse
    (ids mal formados o duplicados en los documentos ya cargados); lista vacia si no hay bloqueos, si el proyecto
    ya tiene un documento del tipo (corregir/actualizar nunca se frena) o si el motor falla: un fallo del motor
    no puede impedir trabajar (se registra y se guarda igual)."""
    try:
        t = str(doc_type).upper()
        existe = db.execute("SELECT 1 FROM documents WHERE project_id=? AND UPPER(doc_type)=? LIMIT 1",
                            (proj_id, t)).fetchone()
        if existe:
            return []
        documentos = _docs_for_engine(db, proj_id)
        if not documentos:
            return []
        estado, pack = _llamar_motor("POST", "/coherence-pack",
                                     {"projectId": proj_id, "documents": documentos, "generatingFor": t})
        if estado != 200 or not isinstance(pack, dict):
            sys.stderr.write(f"[motor] no se pudo calcular el pack para crear {t} (estado {estado}): se guarda igual\n")
            return []
        bloqueos = pack.get("blockingIssues")
        return bloqueos if isinstance(bloqueos, list) else []
    except Exception as e:
        sys.stderr.write(f"[motor] control de coherencia omitido al crear {doc_type}: {type(e).__name__}\n")
        return []


def _call_analytics_analyze(proj_id: str, documents_upper: dict) -> dict | None:
    """Analisis completo del ciclo con el motor (libreria, sin HTTP). Devuelve el resultado o None si el motor no
    pudo calcularlo (el puente de correcciones desde Firmas falla cerrado en ese caso).

    `documents_upper` usa las claves EN MAYUSCULA como se guardan en la tabla `documents` (URS, RA, PIQ, ...);
    el motor acepta mayuscula o minuscula."""
    estado, resultado = _llamar_motor("POST", "/analyze", {"projectId": proj_id, "documents": documents_upper or {}})
    if estado != 200:
        sys.stderr.write(f"[bridge] motor de análisis no disponible (estado {estado})\n")
        return None
    return resultado


def _diff_new_issues(before: dict, after: dict) -> dict:
    """Compara dos respuestas de /analyze y devuelve, por severidad, los issues que aparecen
    en `after` y NO estaban en `before` -- así una corrección puntual no se bloquea por
    problemas preexistentes del proyecto que no tienen nada que ver con el cambio (AnalyzeResponse
    no tiene un único campo "todo limpio": status/score no contemplan cascadeIssues, hay que
    escanear gaps + coherenceIssues + cascadeIssues directamente)."""
    def _all_issues(analysis):
        out = []
        for bucket in ("gaps", "coherenceIssues", "cascadeIssues"):
            for issue in (analysis or {}).get(bucket, []) or []:
                out.append((bucket, issue))
        return out

    before_sigs = {json.dumps(i, sort_keys=True) for _, i in _all_issues(before)}
    result = {"CRITICO": [], "MAYOR": [], "MENOR": []}
    for bucket, issue in _all_issues(after):
        if json.dumps(issue, sort_keys=True) in before_sigs:
            continue
        sev = issue.get("severity")
        if sev in result:
            result[sev].append({"bucket": bucket, **issue})
    return result


_DOC_MAX_BYTES = 5 * 1024 * 1024           # tope por documento (serializado, en bytes UTF-8)
_DOC_BODY_MAX_BYTES = 16 * 1024 * 1024     # tope del cuerpo del PUT (comprimido o ya descomprimido)
_DOC_ORIGINS = ("api", "snapshot", "import", "folder", "bridge")


def _doc_err(status: int, reason: str, error: str, **extra) -> dict:
    """Error de la API de documentos. Los clientes deciden por `reason`, nunca por el texto."""
    d = {"ok": False, "status": status, "reason": reason, "error": error}
    d.update(extra)
    return d


def _is_integrity_error(e) -> bool:
    """IntegrityError de SQLite o de psycopg2 (UniqueViolation hereda de IntegrityError)."""
    return any(c.__name__ == "IntegrityError" for c in type(e).__mro__)


def _doc_query_code(handler) -> tuple:
    """Lee `code` de la query. (None, True): no vino. (valor, True): vino y es valido.
    (valor, False): vino pero es invalido (vacio, repetido o con caracteres no permitidos)."""
    try:
        q = parse_qs(urlparse(handler.path).query, keep_blank_values=True)
    except Exception:
        return None, True
    vals = q.get("code")
    if not vals:
        return None, True
    if len(vals) != 1 or not _is_valid_doc_code(vals[0]):
        return vals[0], False
    return vals[0], True


_MSG_INVALID_CODE = ("El código del documento solo puede tener letras, números, punto, guion y guion bajo "
                     "(máximo 80)")


def _doc_resolve(db, proj_id: str, doc_type: str, code) -> tuple:
    """(fila|None, error|None). Completa antes los codigos NULL del proyecto. Con `code`: la fila de ese
    proyecto con ese codigo (si su tipo difiere del pedido -> type_mismatch). Sin `code`: la unica fila de
    ese tipo (sin importar mayusculas: los datos reales tienen tipos en minuscula); ninguna -> (None, None);
    varias -> ambiguous con los codigos ordenados."""
    _heal_null_codes(db, proj_id)
    t = str(doc_type).upper()
    if code is not None:
        row = db.execute("SELECT * FROM documents WHERE project_id=? AND code=?", (proj_id, code)).fetchone()
        if row is None:
            return None, None
        if str(row["doc_type"] or "").upper() != t:
            return None, _doc_err(400, "type_mismatch",
                                  f"«{code}» no es un documento de tipo {t}.")
        return row, None
    rows = db.execute("SELECT * FROM documents WHERE project_id=? AND UPPER(doc_type)=? ORDER BY created_at, id",
                      (proj_id, t)).fetchall()
    if not rows:
        return None, None
    if len(rows) == 1:
        return rows[0], None
    codes = sorted(_row_code(r) for r in rows)
    return None, _doc_err(409, "ambiguous",
                          f"Hay más de un documento de tipo {t} en este proyecto: indicá cuál con el código.",
                          codes=codes)


def _multi_firmas_error(db, proj_id: str, doc_type: str, verbo: str = "enviar", code=None):
    """La Suite de Firmas identifica los documentos por tipo: si el proyecto tiene mas de un documento de este
    tipo no se puede enviar/corregir/leer comentarios de ninguno (409 multi_firmas). None si hay uno o ninguno."""
    _heal_null_codes(db, proj_id)
    t = str(doc_type).upper()
    rows = db.execute("SELECT * FROM documents WHERE project_id=? AND UPPER(doc_type)=?", (proj_id, t)).fetchall()
    if len(rows) <= 1:
        return None
    codes = sorted(_row_code(r) for r in rows)
    # El primero (el mas antiguo) del tipo SI se puede enviar/consultar: es el que Firmas va a tener. Los demas, por ahora no.
    primero = _row_code(min(rows, key=lambda r: (r["created_at"] or 0, str(r["id"]))))
    if code is not None and verbo in ("enviar", "consultar") and code == primero:
        return None
    extra = (f" Por ahora solo se puede {verbo} «{primero}», el primer {t} del proyecto."
             if code is not None and verbo in ("enviar", "consultar") else "")
    return _doc_err(409, "multi_firmas",
                    f"Omega todavía recibe un documento por tipo; «{code or codes[0]}» no se puede "
                    f"{verbo} mientras haya otro {t} en el proyecto.{extra}", codes=codes, first=primero)


def _doc_lock_state(db, proj_id: str, doc_type: str, row, fresh: bool = True) -> str:
    """'libre' | 'aprobado' | 'sin_dato'. Falla cerrado: ante cualquier error inesperado, 'sin_dato'.
    - estado 'approved' en la fila (dato heredado del sistema viejo) -> aprobado.
    - Firmas sin configurar -> libre.
    - Firmas responde: el tipo figura aprobado -> aprobado (con varios documentos del tipo, todos).
    - Firmas no responde (o su dato de ese tipo no es confiable) -> sin_dato SOLO si el documento ya se
      mando a Firmas (audit 'sent_to_firmas' de ese proyecto y tipo); si nunca se mando, libre."""
    try:
        if row is not None and (row["status"] or "") == "approved":
            return "aprobado"
        if not _FIRMAS_BASE_URL or not config._BRIDGE_API_KEY:
            return "libre"
        t = str(doc_type).upper()
        remoto = _firma_remoto(proj_id, fresh=fresh)
        if remoto is not None:
            if t not in remoto:
                return "libre"                           # Firmas no tiene ese tipo: nunca se mando
            ent = remoto[t]
            if ent is not None:
                return "aprobado" if ent.get("estado") == "aprobado" else "libre"
        enviado = db.execute(
            "SELECT 1 FROM audit_events WHERE project_id=? AND action='sent_to_firmas' AND UPPER(doc_type)=? LIMIT 1",
            (proj_id, t)).fetchone()
        return "sin_dato" if enviado else "libre"
    except Exception as e:
        print(f"[docs] no se pudo evaluar el bloqueo ({type(e).__name__}): {e}")
        return "sin_dato"


def _docs_signature(db, proj_id: str) -> str:
    """Huella corta del conjunto de documentos del proyecto: sha256 de 'codigo:rev' ordenado por codigo
    (primeros 16 hex). Cambia con cualquier alta, cambio o baja. "0" si no hay documentos."""
    _heal_null_codes(db, proj_id)
    rows = db.execute("SELECT code, rev FROM documents WHERE project_id=?", (proj_id,)).fetchall()
    items = sorted((str(r["code"] or ""), int(r["rev"] or 1)) for r in rows)
    if not items:
        return "0"
    return hashlib.sha256("\n".join(f"{c}:{v}" for c, v in items).encode("utf-8")).hexdigest()[:16]


# Metadatos de lectura de un documento (version del contrato y codigo derivado) por (id, rev, updated_at, largo,
# tipo): evita parsear json_data de TODOS los documentos en cada listado. La clave cambia sola con cualquier escritura
# (rev y updated_at suben), asi que no hay invalidacion manual. Tope de entradas: al llenarse se vacia.
_DOC_META_CACHE: dict = {}
_DOC_META_MAX = 5000
_DOC_LIGERAS = ("id, project_id, doc_type, code, title, file_name, version, rev, status, created_at, updated_at, "
                "updated_by, LENGTH(json_data) AS jl")


def _doc_meta_de(contenido, doc_type):
    sec = contenido.get("document") if isinstance(contenido, dict) else None
    dv = sec.get("version") if isinstance(sec, dict) else None
    dv = dv if isinstance(dv, (str, int, float)) and not isinstance(dv, bool) else None
    return dv, _doc_code_of(contenido or {}, doc_type)


def _docs_meta(db, filas) -> dict:
    """{id: (document.version | None, codigo derivado del contenido)} de filas LIGERAS (columnas de _DOC_LIGERAS,
    sin json_data). Lo que no esta en cache se lee con UNA consulta `IN` y se parsea una vez."""
    out, faltan = {}, []
    for r in filas:
        clave = (r["rev"], r["updated_at"], r["jl"], r["doc_type"])
        hit = _DOC_META_CACHE.get(r["id"])
        if hit is not None and hit[0] == clave:
            out[r["id"]] = hit[1]
        else:
            faltan.append((r["id"], clave, r["doc_type"]))
    for i in range(0, len(faltan), 400):
        tanda = faltan[i:i + 400]
        marcas = ",".join("?" for _ in tanda)
        crudos = {x["id"]: x["json_data"] for x in db.execute(
            f"SELECT id, json_data FROM documents WHERE id IN ({marcas})", tuple(f[0] for f in tanda)).fetchall()}
        for did, clave, dtype in tanda:
            raw = crudos.get(did)
            contenido = None
            if isinstance(raw, str):
                try:
                    contenido = _normalize_doc_payload(json.loads(raw))[0]
                except (ValueError, TypeError):
                    contenido = None
            meta = _doc_meta_de(contenido, dtype)
            out[did] = meta
            if raw is not None:           # fila que desaparecio entre las dos lecturas: no se cachea
                if len(_DOC_META_CACHE) >= _DOC_META_MAX:
                    _DOC_META_CACHE.clear()
                _DOC_META_CACHE[did] = (clave, meta)
    return out


def _docs_index(db, proj_id: str) -> list:
    """Lista de documentos del proyecto para el snapshot, SIEMPRE desde la tabla `documents` (nunca de lo que
    guardo un cliente) y sin contenido: [{type, code, version, title, fileName, loadedAt, serverRev}] por created_at.
    `version` es la version del documento (document.version del contrato); `loadedAt` ISO UTC de updated_at."""
    _heal_null_codes(db, proj_id)
    rows = db.execute(f"SELECT {_DOC_LIGERAS} FROM documents WHERE project_id=? ORDER BY created_at, id",
                      (proj_id,)).fetchall()
    metas = _docs_meta(db, rows)
    out = []
    for r in rows:
        dv, code_derivado = metas[r["id"]]
        ts = r["updated_at"] if r["updated_at"] is not None else r["created_at"]
        try:
            loaded = (datetime.datetime.fromtimestamp(float(ts), tz=datetime.timezone.utc)
                      .isoformat().replace("+00:00", "Z"))
        except (TypeError, ValueError, OverflowError, OSError):
            loaded = None
        _c = r["code"]
        out.append({"type": str(r["doc_type"] or "").upper(), "code": _c if (isinstance(_c, str) and _c.strip()) else code_derivado,
                    "version": dv,
                    "title": r["title"], "fileName": r["file_name"], "loadedAt": loaded,
                    "serverRev": int(r["rev"] or 1)})
    return out


def _snapshot_entry_code(db, proj_id: str, t: str, ent: dict):
    """`code` que se le pasa a _doc_write para una entrada de packageDocs de un guardado completo.
    Candidato: serverCode, si no code. Solo se usa para ELEGIR la fila (o para dar de alta un segundo
    documento del tipo): si el candidato es el codigo de una fila de OTRO tipo (proyectos donde todos los
    documentos traen el codigo del proyecto) o no hay ninguna fila del tipo, se pasa None (sufijo -TIPO)."""
    cand = None
    for k in ("serverCode", "code"):
        v = ent.get(k)
        if _is_valid_doc_code(v):
            cand = v
            break
    if cand is None:
        return None
    row = db.execute("SELECT doc_type FROM documents WHERE project_id=? AND code=?", (proj_id, cand)).fetchone()
    if row is not None:
        return cand if str(row["doc_type"] or "").upper() == t else None
    if db.execute("SELECT 1 FROM documents WHERE project_id=? AND UPPER(doc_type)=? LIMIT 1", (proj_id, t)).fetchone():
        return cand       # el tipo ya tiene documentos y este codigo es nuevo: segundo documento del tipo
    return None


def _doc_lock_error(lock: str, label: str):
    if lock == "aprobado":
        return _doc_err(409, "aprobado",
                        f"«{label}» está aprobado y sellado en Omega. No se puede modificar.")
    if lock == "sin_dato":
        return _doc_err(503, "firmas_sin_dato",
                        f"No se pudo confirmar con Omega si «{label}» está aprobado. "
                        f"No se guardó; probá de nuevo en unos minutos.")
    return None


def _doc_conflict(row, label: str) -> dict:
    return _doc_err(409, "conflict",
                    f"Otra persona guardó «{label}» mientras lo editabas. Tus cambios no se guardaron.",
                    current_rev=int(row["rev"] or 1) if row is not None else None,
                    updated_by=(row["updated_by"] or row["created_by"]) if row is not None else None,
                    updated_at=(row["updated_at"] or row["created_at"]) if row is not None else None)


def _doc_write(db, proj_id: str, doc_type: str, payload, *, code=None, expected_rev=None, username: str = "",
               ip: str = "", source: str = "api", requested_status=None, action=None) -> dict:
    """UNICA funcion que escribe filas de `documents`. Devuelve {"ok": True, id, code, doc_type, rev, version,
    changed, created} o {"ok": False, status, reason, error, ...}; nunca lanza. Ver las reglas en el plan
    (guardado de documentos, Task 6). `source`: api | snapshot | import | folder | bridge (el puente desde
    Firmas corrige una ronda en curso; lo aprobado o sellado no se reabre por ninguna via)."""
    try:
        # Proyecto cerrado (status, snapshot finalizado o VSR sellado en Omega): lo cerrado no se edita ni se reabre; una correccion
        # posterior va por adenda (documento nuevo). Mismo estado que usan los redactores, en fresco; sin dato, falla cerrado.
        cierre = _red_bloqueo.del_proyecto(sys.modules[__name__], db, proj_id, fresh=True, solo_con_vsr=True)
        if cierre is not None:
            return _doc_err(_red_bloqueo.ESTADO_HTTP[cierre], cierre,
                            "El proyecto está cerrado y no admite cambios. La corrección se documenta por adenda, fuera de este proyecto."
                            if cierre == _red_bloqueo.PROYECTO_CERRADO else _red_bloqueo.mensaje(cierre))
        return _doc_write_inner(db, proj_id, doc_type, payload, code, expected_rev, username, ip, source,
                                requested_status, action)
    except Exception as e:
        _db_rollback_quiet(db)
        print(f"[DB] Error al guardar documento {doc_type}: {type(e).__name__}: {e}")
        return _doc_err(500, "internal", "Error interno al guardar documento.")


def _doc_write_inner(db, proj_id, doc_type, payload, code, expected_rev, username, ip, source,
                     requested_status, action) -> dict:
    if not _DOCS_BY_CODE:
        return _doc_err(500, "internal", "El servidor no pudo preparar el esquema de documentos. Avisá al administrador.")
    if source not in _DOC_ORIGINS:
        source = "api"
    t = str(doc_type).upper()
    # 1) forma del documento y tipo
    contrato, meta = _normalize_doc_payload(payload)
    if not isinstance(contrato, dict):
        return _doc_err(400, "bad_request", "El documento tiene que ser un objeto JSON.")
    ctype = contrato.get("type")
    if isinstance(ctype, str) and ctype.upper() != t:
        return _doc_err(400, "type_mismatch", f"El documento es de tipo {ctype} y se está guardando como {t}.")
    # 2) codigo nuevo
    doc_sec = contrato.get("document")
    has_doc_code = isinstance(doc_sec, dict) and isinstance(doc_sec.get("code"), str) and bool(doc_sec["code"].strip())
    meta_code = (meta.get("code") or "").strip() if isinstance(meta.get("code"), str) else ""
    if not has_doc_code and _is_valid_doc_code(meta_code):
        desired = meta_code
    else:
        desired = _doc_code_of(contrato, t)
    # El cuerpo trae un codigo propio? Si no, guardar un documento existente NO le cambia el codigo.
    _pk = contrato.get("package")
    body_has_code = bool(has_doc_code or meta_code
                         or (isinstance(contrato.get("code"), str) and contrato["code"].strip())
                         or (isinstance(_pk, dict) and isinstance(_pk.get("code"), str) and _pk["code"].strip()))
    if not _is_valid_doc_code(desired) or (code is not None and not _is_valid_doc_code(code)):
        return _doc_err(400, "invalid_code", _MSG_INVALID_CODE + ".")
    # 3) tamano
    new_json = _doc_dumps(contrato)
    try:
        size = len(new_json.encode("utf-8"))
    except UnicodeEncodeError:
        return _doc_err(400, "bad_request", "El documento tiene caracteres que no se pueden guardar.")
    if size > _DOC_MAX_BYTES:
        return _doc_err(413, "too_large", "El documento supera el tamaño máximo de 5 MB.")
    new_title = _doc_title_of(contrato) or (meta.get("title") or "").strip() or None
    new_file = (meta.get("file_name") or "").strip() or None
    explicit = code is not None
    # 4) fila existente (todavia sin transaccion: la consulta a Firmas puede tardar y no debe tener tomada la base)
    _heal_null_codes(db, proj_id)
    row, err = _doc_resolve(db, proj_id, t, code)
    if err:
        return err
    # 5) bloqueo por aprobacion: rige para todo origen, tambien el puente desde Firmas (lo aprobado o sellado no se reabre; la
    # correccion va por adenda). Una ronda en curso (todavia no aprobada) sigue recibiendo sus correcciones por el puente.
    # Un alta de un tipo que todavia no tiene ningun documento no tiene nada que proteger (y no necesita
    # consultar a Firmas); un alta de un tipo que YA tiene documentos si se frena si ese tipo esta aprobado.
    if (row is not None or db.execute(
            "SELECT 1 FROM documents WHERE project_id=? AND UPPER(doc_type)=? LIMIT 1", (proj_id, t)).fetchone()):
        lock = _doc_lock_state(db, proj_id, t, row, fresh=True)
        e = _doc_lock_error(lock, _row_code(row) if row is not None else desired)
        if e:
            return e
    now = time.time()
    db.execute("BEGIN IMMEDIATE")
    try:
        # se vuelve a leer ya con la base tomada: si alguien escribio entre medio, se ve
        row, err = _doc_resolve(db, proj_id, t, code)
        if err:
            _db_rollback_quiet(db)
            return err
        if row is not None and (row["status"] or "") == "approved":
            _db_rollback_quiet(db)
            return _doc_lock_error("aprobado", _row_code(row))
        cur_code = _row_code(row) if row is not None else None
        if row is not None and not body_has_code:
            desired = cur_code
        label = cur_code or desired
        # 6) concurrencia
        if expected_rev is not None:
            if row is None:
                if expected_rev > 0:
                    _db_rollback_quiet(db)
                    return _doc_err(404, "not_found", f"«{label}» ya no existe en el servidor: lo borró otra persona.")
            elif int(row["rev"] or 1) != expected_rev:
                # Reintento idempotente: si lo que llega ya es exactamente lo guardado (contenido, codigo,
                # titulo y, si se pidio, estado), no hay nada que pisar: ok sin cambios (un reintento despues
                # de un corte de red no debe decir "otra persona guardo").
                same_code = desired == _row_code(row)
                if not same_code:
                    oth = db.execute("SELECT doc_type FROM documents WHERE project_id=? AND code=? AND id<>?",
                                     (proj_id, desired, row["id"])).fetchone()
                    same_code = oth is not None and str(oth["doc_type"] or "").upper() != t
                same_status = (requested_status is None
                               or _normalize_doc_status(requested_status) == _normalize_doc_status(row["status"]))
                if (new_json == row["json_data"] and same_code and same_status
                        and (new_title is None or new_title == row["title"])):
                    _db_rollback_quiet(db)
                    return {"ok": True, "id": row["id"], "code": _row_code(row), "doc_type": t,
                            "rev": int(row["rev"] or 1), "version": row["version"] or 1,
                            "changed": False, "created": False}
                _db_rollback_quiet(db)
                return _doc_conflict(row, label)
        status = None
        if requested_status is not None:
            status = _normalize_doc_status(requested_status)

        if row is not None:
            # 7) renombre
            new_code = cur_code
            if desired != cur_code:
                other = db.execute("SELECT doc_type FROM documents WHERE project_id=? AND code=? AND id<>?",
                                   (proj_id, desired, row["id"])).fetchone()
                if other is None:
                    new_code = desired
                elif str(other["doc_type"] or "").upper() == t:
                    _db_rollback_quiet(db)
                    return _doc_err(409, "code_taken",
                                    f"Ya existe otro documento {t} con el código «{desired}» en este proyecto.")
                # else: el codigo deseado es el de OTRO tipo (proyectos donde todos traen el codigo del
                # proyecto): no es un renombre, la fila conserva el suyo.
            eff_status = status if status is not None else _normalize_doc_status(row["status"])
            eff_title = new_title if new_title is not None else row["title"]
            eff_file = new_file if new_file is not None else row["file_name"]
            cur_rev = int(row["rev"] or 1)
            # 8) sin cambios
            if (new_json == row["json_data"] and new_code == cur_code and eff_title == row["title"]
                    and eff_file == row["file_name"] and eff_status == (row["status"] or "draft")):
                _db_rollback_quiet(db)
                return {"ok": True, "id": row["id"], "code": cur_code, "doc_type": t, "rev": cur_rev,
                        "version": row["version"] or 1, "changed": False, "created": False}
            # 9) actualizacion con control optimista (vale tambien en PostgreSQL, donde BEGIN IMMEDIATE no bloquea)
            prev_hash = (hashlib.sha256(row["json_data"].encode("utf-8")).hexdigest()[:16]
                         if row["json_data"] else None)
            cur = db.execute(
                "UPDATE documents SET doc_type=?, json_data=?, code=?, title=?, file_name=?, status=?, "
                "rev=COALESCE(rev,1)+1, updated_by=?, updated_at=? WHERE id=? AND COALESCE(rev,1)=?",
                (t, new_json, new_code, eff_title, eff_file, eff_status, username, now, row["id"], cur_rev))
            if cur.rowcount != 1:
                _db_rollback_quiet(db)
                actual = db.execute("SELECT * FROM documents WHERE id=?", (row["id"],)).fetchone()
                return _doc_conflict(actual, label) if actual is not None else _doc_err(
                    404, "not_found", f"«{label}» ya no existe en el servidor: lo borró otra persona.")
            new_rev = cur_rev + 1
            created = False
            did = row["id"]
            version = row["version"] or 1
            prev_status = row["status"]
            old_code = cur_code if new_code != cur_code else None
            fin_code = new_code
            fin_status = eff_status
        else:
            # 10) alta
            if not _DOCS_MULTI_PER_TYPE and db.execute(
                    "SELECT 1 FROM documents WHERE project_id=? AND UPPER(doc_type)=? LIMIT 1", (proj_id, t)).fetchone():
                _db_rollback_quiet(db)
                return _doc_err(409, "multi_disabled",
                                "Este servidor todavía no admite dos documentos del mismo tipo; avisá al administrador.")
            if not db.execute("SELECT 1 FROM projects WHERE id=?", (proj_id,)).fetchone():
                _db_rollback_quiet(db)
                return _doc_err(404, "not_found", "Proyecto no encontrado.")
            fin_code = desired
            taken = db.execute("SELECT doc_type FROM documents WHERE project_id=? AND code=?",
                               (proj_id, desired)).fetchone()
            if taken is not None:
                if explicit or str(taken["doc_type"] or "").upper() == t:
                    _db_rollback_quiet(db)
                    return _doc_err(409, "code_taken",
                                    f"Ya existe otro documento con el código «{desired}» en este proyecto.")
                # alta sin ?code= cuyo codigo ya usa un documento de OTRO tipo: <codigo>-<TIPO>
                fin_code = _unique_doc_code(desired, t, {desired})
                if db.execute("SELECT 1 FROM documents WHERE project_id=? AND code=?", (proj_id, fin_code)).fetchone():
                    _db_rollback_quiet(db)
                    return _doc_err(409, "code_taken",
                                    f"Ya existe otro documento con el código «{fin_code}» en este proyecto.")
            did = f"{proj_id}_{t}"
            if db.execute("SELECT 1 FROM documents WHERE id=?", (did,)).fetchone():
                did = f"{proj_id}_{t}_{uuid.uuid4().hex[:8]}"
            fin_status = status if status is not None else "draft"
            try:
                db.execute(
                    "INSERT INTO documents (id, project_id, doc_type, code, title, file_name, version, rev, status, "
                    "json_data, created_by, created_at, updated_by, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 1, 1, ?, ?, ?, ?, ?, ?)",
                    (did, proj_id, t, fin_code, new_title, new_file, fin_status, new_json, username, now, username, now))
            except Exception as ie:
                _db_rollback_quiet(db)
                if _is_integrity_error(ie):
                    return _doc_err(409, "code_taken",
                                    f"Ya existe otro documento con el código «{fin_code}» en este proyecto.")
                raise
            new_rev = 1
            created = True
            version = 1
            prev_status = None
            prev_hash = None
            old_code = None
        # 12) audit en la misma transaccion
        if action:
            doc_action = action
        else:
            doc_action = "doc_create" if created else "doc_update"
        via = ""
        if action:
            via = " vía Omega"
        elif source == "snapshot":
            via = " vía guardado completo"
        elif source in ("import", "folder"):
            via = f" vía {source}"
        detail = (f"{'Creó' if created else 'Modificó'} documento '{fin_code}' (tipo {t}){via}"
                  + (f", código anterior: '{old_code}'" if old_code else "")
                  + f" (origen: {source}, rev {new_rev}, estado: {fin_status}"
                  + (f", estado previo: {prev_status}" if prev_status else "")
                  + (f", hash_previo: {prev_hash}" if prev_hash else "")
                  + (", sin versión esperada" if expected_rev is None else "")
                  + ")")
        db.execute("INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?)", (proj_id, t, username, doc_action, detail, ip, now))
        db.execute("COMMIT")
        return {"ok": True, "id": did, "code": fin_code, "doc_type": t, "rev": new_rev, "version": version,
                "changed": True, "created": created}
    except Exception:
        _db_rollback_quiet(db)
        raise


def _upsert_document_row(db, proj_id: str, doc_type: str, content, username: str, ip: str,
                          action: str | None = None, requested_status: str = "draft") -> dict:
    """Envoltorio de compatibilidad sobre _doc_write (lo usa el puente servidor-a-servidor: correcciones que
    llegan desde Firmas). `action` permite loguear una accion de audit distinta de doc_create/doc_update
    (p.ej. "corrected_via_firmas"); con `action` el origen es 'bridge' (la correccion de una ronda en curso) y igual
    se respeta el bloqueo por aprobacion y el cierre del proyecto. Sin version esperada. Devuelve {"ok": True, ...} o {"ok": False, "error", "status", ...};
    nunca lanza."""
    return _doc_write(db, proj_id, doc_type, content, code=None, expected_rev=None, username=username, ip=ip,
                      source="bridge" if action else "api", requested_status=requested_status, action=action)


def _send_security_alert(subject: str, body_html: str) -> None:
    """Envía alerta de seguridad via email. Destino: ALERT_EMAIL env var o email del superadmin."""
    to = _ALERT_EMAIL
    if not to:
        try:
            db = _get_db()
            row = db.execute(
                "SELECT email FROM users WHERE is_superadmin=1 AND is_active=1 "
                "AND email IS NOT NULL AND email != '' LIMIT 1"
            ).fetchone()
            if row:
                to = row["email"]
        except Exception:
            pass
    if to:
        _send_email(to, f"[Alfa] {subject}",
                    _email_html(subject, body_html))


def _bootstrap_superadmin() -> None:
    """Marca como superadmin al usuario definido en SUPERADMIN_USERNAME y le quita la marca a cualquier otro
    (la superadministracion es de una sola cuenta: la marca vieja de una cuenta anterior la dejaba sin poder
    trabajar en proyectos). Si la cuenta definida no existe, no se toca a nadie. Idempotente."""
    if not _SUPERADMIN_USERNAME:
        return
    try:
        db = _get_db()
        db.execute(
            "UPDATE users SET is_superadmin=1 WHERE username=?",
            (_SUPERADMIN_USERNAME,)
        )
        if db.execute("SELECT 1 FROM users WHERE username=? AND is_superadmin=1",
                      (_SUPERADMIN_USERNAME,)).fetchone():
            otros = [r["username"] for r in db.execute(
                "SELECT username FROM users WHERE is_superadmin=1 AND username<>?",
                (_SUPERADMIN_USERNAME,)).fetchall()]
            if otros:
                db.execute("UPDATE users SET is_superadmin=0 WHERE is_superadmin=1 AND username<>?",
                           (_SUPERADMIN_USERNAME,))
                db.execute("INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?)",
                           (None, None, "sistema", "superadmin_unico",
                            f"Se quito la marca de superadministracion a {len(otros)} cuenta(s) anterior(es)",
                            None, time.time()))
                try:
                    db.commit()
                except Exception:
                    pass
                print(f"[superadmin] marca retirada a {len(otros)} cuenta(s) anterior(es)", flush=True)
    except Exception as e:
        sys.stderr.write(f"[superadmin] No se pudo marcar superadmin: {e}\n")


_AUTH_SUPERSEDED = {"__superseded": True}  # sentinel: sesión válida pero reemplazada por nuevo login
_SESSION_ACTIVITY: dict = {}  # nonce -> last_activity timestamp (idle timeout)
_IDLE_TIMEOUT = 600            # 10 minutos en segundos

def _is_superadmin(user: dict) -> bool:
    return bool(user.get("sa"))


# ── AI Proxy helpers ──────────────────────────────────────────────────────────

def _load_dotenv():
    """Lee pares KEY=VALUE de .env en ROOT_DIR. Ignora comentarios y líneas vacías."""
    env = {}
    env_path = os.path.join(ROOT_DIR, ".env")
    if config.SIN_DOTENV or not os.path.isfile(env_path):   # SV_SIN_DOTENV: las pruebas nunca leen un .env real
        return env
    with open(env_path, "r", encoding="utf-8-sig") as f:  # utf-8-sig elimina BOM si existe
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            # Limpiar espacios, comillas y caracteres invisibles
            v = v.strip().strip('"').strip("'").strip()
            env[k.strip()] = v
    return env


def _get_api_key():
    """Devuelve ANTHROPIC_API_KEY: primero desde env vars del proceso, luego .env."""
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if key:
        return key
    return _load_dotenv().get("ANTHROPIC_API_KEY", "").strip()


ANTHROPIC_ENDPOINT = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
AI_MAX_TOKENS = 96000
AI_REQUEST_TIMEOUT = 300  # segundos; 5 min es suficiente para protocolos grandes (SEC-FIX-DOS002)


_AI_MAX_RETRIES = 3  # reintentos ante conexión interrumpida (WinError 10054, etc.)

def _call_anthropic(api_key, model, system_prompt, user_prompt):
    """Llama a la API de Anthropic con streaming y reintentos. Devuelve (text, stop_reason).

    Usa stream=True para mantener la conexión TCP activa durante documentos largos
    (RRM, MTR, VSR) que tardan varios minutos. Sin streaming, Anthropic puede resetear
    la conexión antes de que la respuesta completa llegue (WinError 10054).
    """
    payload = {
        "model": model,
        "max_tokens": AI_MAX_TOKENS,
        "stream": True,
        "messages": [{"role": "user", "content": user_prompt}],
    }
    if system_prompt and system_prompt.strip():
        payload["system"] = system_prompt

    body = json.dumps(payload).encode("utf-8")
    headers = {
        "x-api-key": api_key,
        "anthropic-version": ANTHROPIC_VERSION,
        "content-type": "application/json",
    }

    for attempt in range(_AI_MAX_RETRIES):
        req = urllib.request.Request(
            ANTHROPIC_ENDPOINT, data=body, headers=headers, method="POST"
        )
        try:
            accumulated = []
            stop_reason = "end_turn"
            with urllib.request.urlopen(req, timeout=AI_REQUEST_TIMEOUT) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8").strip()
                    if not line.startswith("data: "):
                        continue
                    data_str = line[6:]
                    try:
                        event = json.loads(data_str)
                    except (json.JSONDecodeError, ValueError):
                        continue
                    etype = event.get("type", "")
                    if etype == "content_block_delta":
                        delta = event.get("delta", {})
                        if delta.get("type") == "text_delta":
                            accumulated.append(delta.get("text", ""))
                    elif etype == "message_delta":
                        stop_reason = event.get("delta", {}).get("stop_reason", stop_reason)
                    elif etype == "error":
                        err_msg = event.get("error", {}).get("message", str(event))
                        raise RuntimeError(f"Anthropic stream error: {err_msg}")
            text = "".join(accumulated)
            print(f"[Anthropic] Streaming completo: {len(text)} chars, stop_reason={stop_reason}")
            return text, stop_reason
        except urllib.error.HTTPError as e:
            # Errores HTTP (4xx/5xx) no se reintentan
            raw = e.read().decode("utf-8", errors="replace")
            try:
                err_detail = json.loads(raw).get("error", {}).get("message", raw)
            except Exception:
                err_detail = raw[:500]
            raise RuntimeError(f"Anthropic API {e.code}: {err_detail}")
        except (urllib.error.URLError, OSError, ConnectionResetError) as e:
            reason = getattr(e, "reason", str(e))
            if attempt < _AI_MAX_RETRIES - 1:
                delay = 3 * (2 ** attempt)  # 3s, 6s, 12s
                print(f"[Anthropic] Conexión interrumpida ({reason}). "
                      f"Reintento {attempt + 2}/{_AI_MAX_RETRIES} en {delay}s...")
                time.sleep(delay)
            else:
                raise RuntimeError(
                    f"No se pudo conectar a Anthropic tras {_AI_MAX_RETRIES} intentos: {reason}"
                )


def is_private_ip(ip):
    """Determinar si una IP es de rango privado LAN."""
    if not ip or not isinstance(ip, str):
        return False
    parts = ip.split(".")
    if len(parts) != 4:
        return False
    try:
        a, b = int(parts[0]), int(parts[1])
    except ValueError:
        return False
    # 10.0.0.0/8
    if a == 10:
        return True
    # 172.16.0.0/12
    if a == 172 and 16 <= b <= 31:
        return True
    # 192.168.0.0/16
    if a == 192 and b == 168:
        return True
    return False


def is_virtual_ip(ip):
    """Heuristica: detectar IPs virtuales/Docker que no funcionan para LAN real."""
    if not ip:
        return False
    # Docker default ranges
    if ip.startswith("172.17.") or ip.startswith("172.18.") or ip.startswith("172.19."):
        return True
    if ip.startswith("172.2") or ip.startswith("172.3"):  # 172.20-31 docker
        # Permitir si es claramente WiFi (raro pero posible)
        return False
    # WSL2 default
    if ip.startswith("172.16."):
        return True
    # VirtualBox, Hyper-V, VMware
    if ip.startswith("192.168.56.") or ip.startswith("192.168.99."):
        return True
    return False


def get_all_local_ips():
    """Lista todas las IPs IPv4 privadas (LAN) reales. Filtra virtuales."""
    ips = set()
    try:
        hostname = socket.gethostname()
        # gethostbyname_ex devuelve todas las IPs asociadas
        try:
            _, _, addrs = socket.gethostbyname_ex(hostname)
            for a in addrs:
                if is_private_ip(a) and not is_virtual_ip(a):
                    ips.add(a)
        except socket.gaierror:
            pass
    except Exception:
        pass

    # Tambien agregar la IP que usa para el "default route" hacia internet
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if is_private_ip(ip):
            ips.add(ip)
    except Exception:
        pass

    return sorted(ips)


def get_local_ip():
    """Detectar la mejor IP local: prefiere la del default route a internet."""
    # 1) IP que usa para conectar a internet (mas confiable como "WiFi real")
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if is_private_ip(ip) and not is_virtual_ip(ip):
            return ip
    except Exception:
        pass

    # 2) Cualquier IP privada no virtual de la lista
    ips = get_all_local_ips()
    for ip in ips:
        if not is_virtual_ip(ip):
            return ip

    # 3) Lo que haya
    if ips:
        return ips[0]

    return "127.0.0.1"


def _sync_expira(sess: dict) -> float:
    """Momento (epoch) en que vence una sesion movil: `expires_at` si la sesion lo trae, si no la antiguedad clasica."""
    return sess.get("expires_at") or (sess["created_at"] + SESSION_TTL)


def cleanup_expired_sessions():
    """Eliminar sesiones expiradas de memoria y DB."""
    now = time.time()
    with _RATE_LIMIT_LOCK:
        expired = [t for t, s in list(SESSIONS.items()) if now > _sync_expira(s)]
        for t in expired:
            SESSIONS.pop(t, None)
    try:
        db = _get_db()
        db.execute("DELETE FROM sync_sessions WHERE expires_at<?", (now,))
    except Exception:
        pass


def _cerrar_sesion_movil(token: str) -> None:
    """Borra una sesion movil de la memoria y de sync_sessions. Nunca lanza."""
    SESSIONS.pop(token, None)
    try:
        _get_db().execute("DELETE FROM sync_sessions WHERE token=?", (token,))
    except Exception:
        pass


def _cerrar_sesiones_moviles(db, username: str, project_id: "str | None" = None) -> int:
    """Cierra (memoria y sync_sessions) las sesiones moviles abiertas por `username`; con `project_id`, solo
    las de ese proyecto. Devuelve cuantas cerro. La usan las rutas que revocan accesos o desactivan usuarios."""
    tokens = set()
    for t, s in list(SESSIONS.items()):
        if s.get("created_by") == username and (project_id is None or s.get("project_id") == project_id):
            tokens.add(t)
    sql, args = "SELECT token FROM sync_sessions WHERE created_by=?", [username]
    if project_id is not None:
        sql += " AND project_id=?"
        args.append(project_id)
    try:
        tokens.update(r["token"] for r in db.execute(sql, tuple(args)).fetchall())
    except Exception as e:
        print(f"[SYNC] error al buscar sesiones moviles de un usuario: {type(e).__name__}")
        _db_rollback_quiet(db)
    for t in tokens:
        SESSIONS.pop(t, None)
        try:
            db.execute("DELETE FROM sync_sessions WHERE token=?", (t,))
        except Exception as e:
            print(f"[SYNC] error al cerrar una sesion movil: {type(e).__name__}")
            _db_rollback_quiet(db)
    return len(tokens)


def _sync_sesion_vigente(sess: dict) -> bool:
    """True si quien abrio la sesion movil sigue teniendo el permiso con el que la abrio: relee de la base al
    usuario `created_by` (activo, rol, superadministrador) y decide `registrar_ejecucion` sobre el proyecto de la
    sesion (o `usar_captura_movil` si no tiene proyecto) con una identidad armada desde la base, nunca la guardada.
    Falla cerrado ante cualquier error o dato inesperado."""
    try:
        creador = sess.get("created_by")
        if not isinstance(creador, str) or not creador:
            return False
        db = _get_db()
        if creador == "dev" and _no_auth_mode() != "off":
            ident = {"u": "dev", "d": "Desarrollador", "r": "admin", "__dev": True}
        else:
            row = db.execute("SELECT role, is_active, is_superadmin FROM users WHERE username=?", (creador,)).fetchone()
            if not row or not row["is_active"]:
                return False
            ident = {"u": creador, "r": row["role"], "sa": bool(row["is_superadmin"])}
        proj = sess.get("project_id")
        if isinstance(proj, str) and proj:
            return decidir(db, ident, "registrar_ejecucion", proj) == PERMITIDO
        return decidir(db, ident, "usar_captura_movil") == PERMITIDO
    except Exception as e:
        print(f"[SYNC] error al revalidar una sesion movil: {type(e).__name__}")
        return False


def _get_valid_sync_session(token: str) -> "dict | None":
    """Busca una sesión de sync vigente por token -- primero en memoria, con fallback a
    DB (sobrevive reinicios). SEC-FIX-SYNC03: antes cada ruta (/sync/session/,
    /sync/photos/, /sync/photo) repetía este fallback a mano, y solo la rama que venía
    de DB revalidaba el vencimiento (WHERE expires_at>?) -- una sesión que ya estaba
    cacheada en SESSIONS se aceptaba sin repreguntar su antigüedad, así hubiera pasado
    SESSION_TTL hace rato y cleanup_expired_sessions() todavía no hubiera pasado a
    purgarla (esa limpieza es perezosa, solo corre cuando otra ruta la dispara).
    La capacidad es el token, pero en cada uso se revalida que quien abrió la sesión siga
    teniendo el permiso (_sync_sesion_vigente): si no, la sesión se borra y no se sirve."""
    if not token or not isinstance(token, str):
        return None
    now = time.time()
    sess = SESSIONS.get(token)
    if sess is not None and now > _sync_expira(sess):
        SESSIONS.pop(token, None)
        sess = None
    if sess is None:
        try:
            db = _get_db()
            row = db.execute(
                "SELECT session_data, project_id, created_by, created_at, expires_at FROM sync_sessions "
                "WHERE token=? AND expires_at>?",
                (token, now)
            ).fetchone()
            if row:
                sess = {
                    "session_data": json.loads(row["session_data"]),
                    "project_id": row["project_id"] or "",
                    "created_at": row["created_at"],
                    "expires_at": row["expires_at"],
                    "created_by": row["created_by"] or "",
                }
                SESSIONS[token] = sess
        except Exception:
            pass
    if sess is not None and not _sync_sesion_vigente(sess):
        _cerrar_sesion_movil(token)
        return None
    if sess is not None:
        _renovar_sesion_movil(token, sess, now)
    return sess


def _renovar_sesion_movil(token: str, sess: dict, now: float) -> None:
    """Cada uso valido del celular corre el vencimiento una hora desde ahora, sin pasar de SESSION_MAX_AGE desde que se
    abrio la sesion. Se escribe en la base a lo sumo cada 5 minutos. Nunca lanza."""
    try:
        if now - sess.get("renovada", 0) < 300:
            return
        nuevo = min(now + SESSION_TTL, sess["created_at"] + SESSION_MAX_AGE)
        sess["renovada"] = now
        if nuevo > _sync_expira(sess):
            sess["expires_at"] = nuevo
            _get_db().execute("UPDATE sync_sessions SET expires_at=? WHERE token=?", (nuevo, token))
    except Exception as e:
        print(f"[SYNC] no se pudo renovar una sesion movil: {type(e).__name__}")


# Forma del token de una sesion movil: secrets.token_urlsafe(32) son 43 caracteres urlsafe.
_RE_TOKEN_SYNC = re.compile(r"^[A-Za-z0-9_-]{43}$")


def _sesion_ref(token: str) -> str:
    """Referencia corta de una sesion movil para contar sus fotos sin guardar el token (que es una credencial)."""
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()[:16]


def _reporte_sanear(valor, profundidad: int = 0):
    """Copia segura de un valor del snapshot para el reporte de ejecuciones: quita las claves que empiezan con
    `_`, reemplaza por None todo string que empiece con `data:` (imagenes embebidas) y corta a None todo
    contenedor por debajo de la profundidad 20."""
    if isinstance(valor, str):
        return None if valor.startswith("data:") else valor
    if isinstance(valor, dict):
        if profundidad >= 20:
            return None
        return {k: _reporte_sanear(v, profundidad + 1) for k, v in valor.items()
                if isinstance(k, str) and not k.startswith("_")}
    if isinstance(valor, list):
        if profundidad >= 20:
            return None
        return [_reporte_sanear(v, profundidad + 1) for v in valor]
    return valor


_OBS_MAX_JSON = 2 * 1024 * 1024      # mas que esto no se intenta interpretar como JSON
_OBS_MAX_TEXTO = 4000
_OBS_MAX_PASOS = 500
_OBS_EVIDENCIAS_RE = re.compile(r'^\{\s*"evidences"')
_OBS_CAMPOS_PASO = (("descripcion", "description", 300), ("resultado", "resultado", 60),
                    ("observacion", "observacion", 2000), ("operacion", "operacion", 300),
                    ("usuario_prueba", "usuarioPrueba", 300), ("rol_prueba", "rolPrueba", 300),
                    ("criterio", "criterioRef", 300), ("tamano", "size", 40))


def _obs_cadena(v, maximo: int) -> str:
    return v.strip()[:maximo] if isinstance(v, str) else ""


def _reporte_leer_observaciones(valor):
    """Interpreta el campo `observations` de una ejecucion. La pagina clasica guarda ahi un JSON
    {"evidences":[{...metadatos de cada evidencia...}]}; no es texto para personas. Devuelve (texto, pasos):
    `texto` solo si es texto libre de verdad (acotado); `pasos` la lista estructurada y acotada de la clasica.
    Es dato escrito por el navegador: nada se confia, todo se tipa y se recorta, y no se ejecuta ni se
    devuelve el JSON crudo (ni de otra forma ni roto)."""
    if not isinstance(valor, str) or not valor.strip():
        return "", []
    crudo = valor.strip()
    if len(crudo) > _OBS_MAX_JSON:
        return ("", []) if crudo[0] in "{[" else (crudo[:_OBS_MAX_TEXTO], [])
    try:
        obj = json.loads(crudo)
    except Exception:           # JSON invalido o demasiado anidado (RecursionError)
        if _OBS_EVIDENCIAS_RE.match(crudo):
            return "", []       # metadatos de evidencias cortados: no es texto para personas
        return crudo[:_OBS_MAX_TEXTO], []
    if isinstance(obj, (dict, list)):
        pasos = []
        evs = obj.get("evidences") if isinstance(obj, dict) else None
        for i, ev in enumerate(evs if isinstance(evs, list) else []):
            if len(pasos) >= _OBS_MAX_PASOS:
                break
            if not isinstance(ev, dict):
                continue
            n = ev.get("step")
            paso = {"n": n if isinstance(n, int) and not isinstance(n, bool) and 0 <= n < 100000 else i + 1}
            for destino, origen, maximo in _OBS_CAMPOS_PASO:
                paso[destino] = _obs_cadena(ev.get(origen), maximo)
            paso["capturado_en"] = _obs_cadena(ev.get("captureTimestamp") or ev.get("timestamp"), 60)
            pasos.append(paso)
        return "", pasos
    return crudo[:_OBS_MAX_TEXTO], []


def _reporte_nombres_visibles(db, usernames) -> dict:
    """username -> nombre visible, solo para los que existen en `users`. La identidad del modo desarrollo
    ("dev", sin usuario real con ese nombre) figura como "Modo desarrollo"."""
    nombres = {}
    for u in {x for x in usernames if isinstance(x, str) and x}:
        r = db.execute("SELECT display_name FROM users WHERE username=?", (u,)).fetchone()
        nombre = r["display_name"] if r is not None else None      # por nombre de columna: en Postgres la fila no admite r[0]
        if isinstance(nombre, str) and nombre.strip():
            nombres[u] = nombre.strip()[:120]
        elif r is None and u == "dev":
            nombres[u] = "Modo desarrollo"
    return nombres




def _categoria_de_pantalla(sys_info):
    """Categoria GAMP que trae la pantalla en systemInfo (sin decision registrada). La regla es una sola y vive en
    agentes/proyecto.py (la usan tambien las rutas de los agentes): solo vale un texto, recortado; se normaliza a
    «GAMP N» si se reconoce. Un valor que no es texto (objeto, lista, numero) o vacio no cuenta: None."""
    return _ag_proyecto.categoria_de_pantalla(sys_info)


# Estado de pantalla que viaja en el snapshot pero no es dato GxP: plegar una carpeta o un protocolo no es un cambio.
_CAMPOS_DE_VISTA = {"groups": ("collapsed",), "protocols": ("collapsed",)}


def _entidades_por_id(lista, vista=()):
    """Contenido de una lista de entidades (sin sellos `_srev`), por id y sin importar el orden entre ids distintos; las que no traen id
    van aparte. Con un id repetido se conservan TODAS (en orden): quedarse con una sola dejaba pasar `[alterada, original]`."""
    con_id, sin_id = {}, []
    for e in (lista if isinstance(lista, list) else []):
        e = sync_delta._strip(e)
        if vista and isinstance(e, dict):
            e = {k: v for k, v in e.items() if k not in vista}
        i = e.get("id") if isinstance(e, dict) else None
        if sync_delta._valid_id(i):
            con_id.setdefault(str(i), []).append(e)
        else:
            sin_id.append(json.dumps(e, sort_keys=True, default=str))
    return con_id, sorted(sin_id)


_CLAVES_DELICADAS = ("systemInfo", "exportConfig", "projectData", "executor", "reapertura")


def _claves_del_cambio(antes, despues):
    """Claves fijas de lo que el cambio de snapshot toca y un proyecto cerrado no admite (datos de proyecto, ejecutor, pruebas,
    carpetas, protocolos, reaperturas). Cerrar el proyecto (projectData.finalized de falso a verdadero) no cuenta."""
    claves = []
    for k in _CLAVES_SNAPSHOT_DE_PROYECTO:
        a, b = antes.get(k) or {}, despues.get(k) or {}
        if k == "projectData" and not (a.get("finalized") if isinstance(a, dict) else False) \
                and (b.get("finalized") if isinstance(b, dict) else False):
            continue                                        # el registro del cierre
        if not sync_delta._same(a, b):
            claves.append(k)
    if not sync_delta._same(antes.get("executor") or {}, despues.get("executor") or {}):
        claves.append("executor")
    for k in sync_delta.KINDS:                              # pruebas, carpetas y protocolos: ni se cambian, ni se quitan, ni se agregan
        v = _CAMPOS_DE_VISTA.get(k, ())
        if _entidades_por_id(antes.get(k), v) != _entidades_por_id(despues.get(k), v):
            claves.append(k)
    if any(t == "reabierta" for _k, _i, t in sync_delta.transitions(antes, despues)):
        claves.append("reapertura")
    return claves


def _firma_fresca_requerida(db, proj_id, snapshot_nuevo=None, meta_delta=None):
    """Antes de abrir la transaccion de escritura: None si el proyecto no tiene ni envio un VSR (no hay nada que preguntarle a Omega);
    si no, True cuando el cambio toca datos de proyecto o reabre algo (se decide con el estado sellado de este instante) y False
    cuando es contenido de pruebas (alcanza la cache de ~30 s). `meta_delta`: claves del `meta` de un delta; `snapshot_nuevo`: guardado completo."""
    if not _red_bloqueo._vsr_posible(db, proj_id):
        return None
    if meta_delta is not None:
        return any(k in meta_delta for k in sync_delta.META_KEYS)
    row = db.execute("SELECT snapshot_json FROM projects WHERE id=?", (proj_id,)).fetchone()
    if row is None or not row["snapshot_json"]:
        return False
    try:
        antes = json.loads(row["snapshot_json"])
        return any(k in _CLAVES_DELICADAS for k in _claves_del_cambio(antes, snapshot_nuevo))
    except Exception:
        return True


def _precalentar_firmas(db, proj_id, fresca):
    """Consulta a Omega FUERA de la transaccion (deja el resultado en la cache que luego lee la transaccion). No decide nada."""
    if fresca is None:
        return
    try:
        _red_bloqueo.consultar_firmas(sys.modules[__name__], db, proj_id, fresh=bool(fresca))
    except Exception:
        pass


def _cierre_del_cambio(db, proj_id, antes, despues):
    """Lo cerrado no se reabre ni se edita (la correccion va por adenda). Devuelve (codigo, claves) si el cambio de snapshot
    reabre el proyecto o una entidad, o toca datos de proyecto (systemInfo, exportConfig, projectData, executor) o cualquier prueba,
    carpeta o protocolo (cambiar, quitar, agregar) de un proyecto cerrado
    (status, snapshot finalizado o VSR sellado en Omega; sin dato falla cerrado); si no, None. Se llama DENTRO de la transaccion:
    el estado de Omega sale de la cache que dejo `_precalentar_firmas` (nunca consulta a la red aca). Solo claves fijas: ningun texto libre."""
    claves = _claves_del_cambio(antes, despues)
    if not claves:
        return None
    pd = antes.get("projectData") if isinstance(antes, dict) else None
    ya_finalizado = bool(pd.get("finalized")) if isinstance(pd, dict) else False      # `antes` es el snapshot guardado: no se relee
    codigo = _red_bloqueo.del_proyecto(sys.modules[__name__], db, proj_id, fresh="cache", solo_con_vsr=True, finalizado=ya_finalizado)
    return (codigo, claves) if codigo is not None else None


def _fijar_lo_no_comparado(db, proj_id, antes, despues, completo):
    """Para un cambio que `_cierre_del_cambio` dejo pasar (no toca nada comparado): si el proyecto esta cerrado (o no se puede saber:
    falla cerrado), lo que no se compara queda como estaba guardado. Sin eso, un guardado de un proyecto cerrado podia persistir claves
    nuevas de primer nivel o el estado de pantalla (carpetas plegadas). Modifica `despues`. Solo mira si hay diferencias; no consulta a la red."""
    comparadas = set(_CLAVES_SNAPSHOT_DE_PROYECTO) | {"executor"} | set(sync_delta.KINDS)
    extra = [k for k in (set(antes) | set(despues)) if k not in comparadas and k != "packageDocs"
             and not sync_delta._same(antes.get(k), despues.get(k))] if completo else []
    vista = []
    for k, campos in _CAMPOS_DE_VISTA.items():
        previos = {str(e.get("id")): e for e in (antes.get(k) or []) if isinstance(e, dict)}
        for e in despues.get(k) or []:
            a = previos.get(str(e.get("id"))) if isinstance(e, dict) else None
            if a is not None and any(bool(a.get(c)) != bool(e.get(c)) for c in campos):
                vista.append((e, a, campos))
    if not extra and not vista:
        return
    pd = antes.get("projectData") if isinstance(antes, dict) else None
    ya_finalizado = bool(pd.get("finalized")) if isinstance(pd, dict) else False
    if _red_bloqueo.del_proyecto(sys.modules[__name__], db, proj_id, fresh="cache", solo_con_vsr=True, finalizado=ya_finalizado) is None:
        return                                              # abierto: se guarda todo como siempre
    for k in extra:
        if k in antes:
            despues[k] = antes[k]
        else:
            despues.pop(k, None)
    for e, a, campos in vista:
        for c in campos:
            if c in a:
                e[c] = a[c]
            else:
                e.pop(c, None)


def _snapshot_guardar_completo(db, proj_id, datos_proyecto, snapshot_str, now, stamp, usuario, code, rev_esperada):
    """Guardado completo del snapshot (alta o actualizacion) condicionado a que la revision guardada siga siendo
    `rev_esperada` (la que se leyo antes de decidir). En PostgreSQL BEGIN IMMEDIATE no bloquea, asi que la
    atomicidad la da el UPDATE condicionado. Devuelve False si otra sesion se adelanto (no se escribio nada).
    La categoria GAMP con decision registrada (gamp_origen) no se pisa nunca: lo decide el propio SQL, porque una
    decision puede confirmarse entre la lectura del manejador y este upsert sin tocar snapshot_rev."""
    cond, cparams = _cond_rev(rev_esperada, "projects.")
    c_col, c_val, c_set = ((", code", ", ?", ", code=COALESCE(excluded.code, projects.code)")
                           if _HAS_PROJECT_CODE else ("", "", ""))
    cur = db.execute("""
        INSERT INTO projects
          (id, name, system_name, system_type, gamp_category, cliente,
           status, snapshot_json, snapshot_rev, snapshot_stamp, created_by, created_at, updated_at""" + c_col + """)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?""" + c_val + """)
        ON CONFLICT(id) DO UPDATE SET
          name=excluded.name, system_name=excluded.system_name,
          system_type=excluded.system_type,
          gamp_category=CASE WHEN projects.gamp_origen IS NOT NULL THEN projects.gamp_category
                             ELSE excluded.gamp_category END,
          cliente=excluded.cliente, snapshot_json=excluded.snapshot_json,
          snapshot_rev=excluded.snapshot_rev, snapshot_stamp=excluded.snapshot_stamp,
          updated_at=excluded.updated_at""" + c_set + """
        WHERE """ + cond + """
    """, ((proj_id,) + tuple(datos_proyecto) + ("in_progress", snapshot_str, now, stamp, usuario, now, now))
         + ((code,) if _HAS_PROJECT_CODE else ()) + cparams)
    return cur.rowcount == 1


def _snapshot_guardar_delta(db, proj_id, snapshot_str, now, stamp, code, rev_esperada, gamp=None):
    """Escritura de la sincronizacion por diferencias, condicionada a la revision leida (ver
    _snapshot_guardar_completo). Devuelve False si otra sesion se adelanto.
    `gamp` = (categoria_de_pantalla,) cuando el delta cambio `systemInfo` y quien lo envia puede editar datos de proyecto:
    el mismo UPDATE (y por lo tanto la misma condicion de revision) pone la categoria de la pantalla en la columna, salvo
    que haya una decision registrada (gamp_origen): esa no se pisa nunca, lo decide el propio SQL."""
    cond, cparams = _cond_rev(rev_esperada)
    sets, valores = "snapshot_json=?, snapshot_rev=?, snapshot_stamp=?, updated_at=?", [snapshot_str, now, stamp, now]
    if _HAS_PROJECT_CODE:
        sets += ", code=COALESCE(?, code)"
        valores.append(code)
    if gamp is not None:
        sets += ", gamp_category=CASE WHEN gamp_origen IS NOT NULL THEN gamp_category ELSE ? END"
        valores.append(gamp[0])
    cur = db.execute("UPDATE projects SET " + sets + " WHERE id=? AND " + cond, tuple(valores) + (proj_id,) + cparams)
    return cur.rowcount == 1


_SECUENCIA_NUL = bytes([92]) + b"u0000"      # los seis caracteres barra-u0000 con los que un JSON escribe un NUL
_RE_SUSTITUTO_ESCRITO = re.compile(re.escape(bytes([92])) + rb"u[dD][89a-fA-F]")   # barra-u + d8..df: media pareja de sustitutos
_RE_SUSTITUTO = re.compile("[" + chr(0xD800) + "-" + chr(0xDFFF) + "]")


def _limpiar_texto_json(t: str) -> str:
    """Un NUL no es contenido: se quita (PostgreSQL no lo admite en un texto y daba 500). Un sustituto suelto (media
    pareja UTF-16) no se puede codificar en UTF-8 y reventaba al guardar: pasa a U+FFFD."""
    if chr(0) in t:
        t = t.replace(chr(0), "")
    if _RE_SUSTITUTO.search(t):
        t = _RE_SUSTITUTO.sub(chr(0xFFFD), t)
    return t


def _sanear_json(valor):
    """Devuelve el JSON ya leido con todos los textos (claves y valores, a cualquier profundidad) sin NUL y sin
    sustitutos sueltos. El resto del texto queda igual. Puede lanzar RecursionError en anidamientos extremos."""
    if isinstance(valor, str):
        return _limpiar_texto_json(valor)
    if isinstance(valor, dict):
        return {(_limpiar_texto_json(k) if isinstance(k, str) else k): _sanear_json(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_sanear_json(v) for v in valor]
    return valor


def _sin_claves_repetidas(pares):
    """object_pairs_hook que rechaza una clave repetida (ValueError, que _read_json_body responde como JSON invalido)."""
    d = {}
    for k, v in pares:
        if k in d or _limpiar_texto_json(k) != k:    # repetida, o con NUL/sustituto (que al sanear colapsaria con otra)
            raise ValueError("clave repetida o con caracteres no permitidos")
        d[k] = v
    return d


class SyncHandler(_mp_rutas.MapeadorRutas, _ira_rutas.IraRutas, _red_rutas.RedactorRutas, BaseHTTPRequestHandler):  # MAPEADOR y REDACTOR-URS: mezcla de rutas
    """Handler que sirve archivos estaticos + endpoints /sync/*"""

    # SEC-FIX-DOS001: timeout en lectura de headers (anti-Slowloris)
    timeout = 30

    def version_string(self) -> str:
        return "Server"

    # Silenciar logs ruidosos del polling
    def log_request(self, code="-", size="-"):
        # Solo metodo, ruta SIN query string y codigo: la query puede traer datos que no deben quedar en el registro.
        ruta = (getattr(self, "path", "") or "").split("?", 1)[0].split("#", 1)[0]
        if "/sync/photos/" in ruta and getattr(self, "command", "") == "GET":
            return  # silenciar polling
        code = getattr(code, "value", code)
        sys.stderr.write("[%s] %s %s %s\n" % (self.log_date_time_string(), getattr(self, "command", "-"), ruta, code))

    def log_message(self, format, *args):
        # Errores del protocolo (log_error): sin la linea de pedido ni la query.
        try:
            texto = format % args
        except Exception:
            texto = str(format)
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), texto.split("?", 1)[0]))

    # ---------- Helpers ----------

    def _get_client_ip(self) -> str:
        """IP real del cliente. En producción usa el ÚLTIMO elemento de X-Forwarded-For
        (agregado por el proxy de confianza Railway), no el primero (controlable por cliente).
        VULN-03: tomar el primero permite IP spoofing para bypass de rate limiting."""
        if config._IS_PROD:
            xff = self.headers.get("X-Forwarded-For", "")
            if xff:
                return xff.split(",")[-1].strip()
        return self.client_address[0]

    def _csrf_blocked(self, path: str) -> bool:
        """True si ya respondio 403 (origen ajeno). Ver _csrf_origin_ok para las reglas y excepciones."""
        if _CSRF_MODE == "false" or self.command not in _CSRF_METHODS:
            return False
        if (path in _CSRF_EXEMPT_EXACT or path.startswith(_CSRF_EXEMPT_PREFIXES)
                or path.startswith(_CSRF_EXEMPT_STARTS)):
            return False
        if _csrf_origin_ok(self):
            return False
        shown = (self.headers.get("Origin") or self.headers.get("Referer") or "")[:120]
        print(f"[csrf] origen no permitido en {self.command} {path[:80]}: {shown!r}"
              + (" (solo registro)" if _CSRF_MODE == "log" else ""), file=sys.stderr)
        if _CSRF_MODE == "log":
            return False
        self._send_json(403, {"ok": False, "error": "Origen no permitido"})
        return True

    def _anti_scanner(self) -> bool:
        """Protección anti-scanner automático. Solo actúa en producción.
        Retorna True si la request fue bloqueada (caller debe hacer return inmediatamente)."""
        if not config._IS_PROD:
            return False
        ip   = self._get_client_ip()
        path = urlparse(self.path).path

        # 1. IP ya baneada por intento previo
        if _is_ip_banned(ip):
            self.send_response(404)
            self.end_headers()
            return True

        # 2. User-Agent de herramienta de escaneo conocida
        ua = self.headers.get("User-Agent", "")
        if _is_scanner_ua(ua):
            _ban_ip(ip)
            self.send_response(404)
            self.end_headers()
            return True

        # 3. Honeypot: rutas que ningún usuario legítimo visita
        if path in _HONEYPOT_PATHS or path.lower().startswith("/.git"):
            _ban_ip(ip)
            self.send_response(404)
            self.end_headers()
            return True

        # 4. Rate limit global — solo para API/auth, no para assets estáticos.
        # La SPA carga ~60 JS/CSS en paralelo al abrir; aplicar el límite a estáticos
        # causa 429 en cascada cuando el bucket de IP es compartido (proxy Railway).
        _is_api_path = (path.startswith("/api/") or path.startswith("/auth/")
                        or path.startswith("/ai/") or path.startswith("/admin/"))
        # Las lecturas binarias de imagenes (/file) tienen su propio cupo, mas alto: una lista con decenas de
        # miniaturas no debe agotar el cupo general de la persona. Siguen exigiendo sesion.
        if _is_api_path and self.command == "GET" and _RE_EVIDENCE_FILE.match(path):
            _bucket, _tope = _FILE_ATTEMPTS, _MAX_FILE_PER_MIN
        else:
            _bucket, _tope = _GLOBAL_ATTEMPTS, _MAX_GLOBAL_PER_MIN
        if _is_api_path and not _rate_limit(_bucket, ip, _tope):
            self.send_response(429)
            self.send_header("Retry-After", "60")
            self.end_headers()
            return True

        return False

    def _require_auth(self, user: dict) -> bool:
        """Verifica auth y envía la respuesta de error apropiada. Retorna True si debe abortar."""
        if not user:   # falla cerrado: sin identidad no se pasa, haya o no AUTH_SECRET_KEY
            self._send_json(401, {"ok": False, "error": "No autenticado"})
            return True
        if user.get("__superseded"):
            self._send_json(401, {"ok": False, "error": "Sesión reemplazada. Iniciá sesión nuevamente.", "code": "SUPERSEDED"})
            return True
        return False

    def _send_json(self, status, payload, comprimir=True):
        """`comprimir=False`: cuerpos que son base64 de imagenes (ya comprimidas): gzip gastaria CPU para casi nada."""
        self._respondido = True   # lo consulta _leer_cuerpo_agentes para distinguir un JSON null de un error ya respondido
        body = json.dumps(payload).encode("utf-8")
        # Respuestas grandes (snapshot, listados) viajan comprimidas si el cliente lo acepta.
        # Se excluye /auth: nada de sesión/credenciales comprimido junto a texto que el cliente controla.
        _gz = (comprimir and len(body) > 1024
               and "gzip" in (self.headers.get("Accept-Encoding") or "").lower()
               and not (self.path or "").startswith("/auth"))
        if _gz:
            body = gzip.compress(body, compresslevel=5)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if _gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        _send_cors_headers(self)
        _add_sec_headers(self)
        _etag = getattr(self, "_etag_pendiente", None)
        if _etag and status == 200:
            self.send_header("ETag", _etag)
            self.send_header("Cache-Control", "private, no-cache")
        else:
            self.send_header("Cache-Control", "no-store")
        self._etag_pendiente = None
        self.end_headers()
        self.wfile.write(body)

    # ── Auth handlers ─────────────────────────────────────────────────────────

    def _serve_login_page(self):
        login_path = os.path.join(ROOT_DIR, "login.html")
        if not os.path.isfile(login_path):
            self._send_json(503, {"error": "login.html no encontrado"})
            return
        with open(login_path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        _add_sec_headers(self, html=True)
        self.end_headers()
        self.wfile.write(data)

    def _handle_auth_login(self):
        if not config._AUTH_SECRET:
            # Sin AUTH_SECRET_KEY no se pueden emitir sesiones validas: fallar antes de verificar
            # credenciales (no auditar un "login exitoso" que dejaria una cookie inservible).
            return self._send_json(503, {"ok": False, "error": "El inicio de sesión no está disponible: "
                                         "falta configurar AUTH_SECRET_KEY en el servidor."})
        ip = self._get_client_ip()
        if not _check_rate_limit(ip):
            return self._send_json(429, {"ok": False, "error": "Demasiados intentos. Esperá 1 minuto."})
        data = self._read_json_body() or {}
        username = str(data.get("username", "")).strip().lower()
        password = str(data.get("password", ""))
        if not username or not password:
            return self._send_json(400, {"ok": False, "error": "Usuario y contraseña requeridos"})

        db = _get_db()
        row = db.execute(
            "SELECT id, display_name, password_hash, pin_hash, pin_set, role, is_active, "
            "failed_attempts, locked_until, is_superadmin, last_login_ip "
            "FROM users WHERE username=?", (username,)
        ).fetchone()

        if not row or not row["is_active"]:
            # Ecualización de timing: siempre ejecutar PBKDF2 para que la respuesta tarde
            # lo mismo tanto si el usuario existe como si no (previene username enumeration).
            _pbkdf2_verify(password, _DUMMY_HASH)
            return self._send_json(401, {"ok": False, "error": "Credenciales incorrectas"})

        # Lockout por cuenta: verificar si la cuenta está bloqueada
        now = time.time()
        locked_until = row["locked_until"] or 0
        if locked_until > now:
            mins_left = int((locked_until - now) / 60) + 1
            return self._send_json(429, {
                "ok": False,
                "error": f"Cuenta bloqueada por demasiados intentos fallidos. Intentá en {mins_left} minuto{'s' if mins_left != 1 else ''}.",
                "retry_after_minutes": mins_left,
            })

        role    = row["role"]
        display = row["display_name"] or username
        ok      = False

        # P1 — Todos los roles usan password_hash para login.
        # Fallback a pin_hash para clientes legados que aún no tienen password_hash.
        if bool(row["password_hash"]):
            ok = _pbkdf2_verify(password, row["password_hash"])
        elif role == "client" and bool(row["pin_hash"]):
            ok = _pbkdf2_verify(password, row["pin_hash"])
        else:
            ok = False

        if not ok:
            # SEC-FIX-AUTH001: UPDATE atómico para evitar race condition en counter de lockout
            updated = db.execute(
                "UPDATE users SET failed_attempts = failed_attempts + 1 WHERE id=? "
                "RETURNING failed_attempts", (row["id"],)
            ).fetchone()
            new_attempts = updated["failed_attempts"] if updated else (row["failed_attempts"] or 0) + 1
            db.commit()
            new_locked   = None
            if new_attempts >= _MAX_FAILED_LOGINS:
                new_locked = now + _LOCKOUT_SECONDS
                db.execute(
                    "UPDATE users SET failed_attempts=?, locked_until=? WHERE id=?",
                    (new_attempts, new_locked, row["id"])
                )
                db.execute("""
                    INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                    VALUES (NULL, NULL, ?, 'login_lockout', ?, ?, ?)
                """, (username, f"Cuenta bloqueada tras {new_attempts} intentos fallidos", ip, now))
                _send_security_alert(
                    f"Cuenta bloqueada: {username}",
                    f"<p>La cuenta <strong>{_html_mod.escape(username)}</strong> fue bloqueada tras "
                    f"<strong>{new_attempts} intentos fallidos</strong> desde la IP "
                    f"<code>{_html_mod.escape(ip)}</code>.</p>"
                    f"<p>El bloqueo dura {_LOCKOUT_SECONDS // 60} minutos.</p>"
                )
                return self._send_json(429, {
                    "ok": False,
                    "error": f"Cuenta bloqueada por {_LOCKOUT_SECONDS // 60} minutos tras demasiados intentos fallidos.",
                    "locked_until": new_locked,
                })
            else:
                db.execute(
                    "UPDATE users SET failed_attempts=? WHERE id=?",
                    (new_attempts, row["id"])
                )
                db.execute("""
                    INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                    VALUES (NULL, NULL, ?, 'login_failed', ?, ?, ?)
                """, (username, f"Intento fallido {new_attempts}/{_MAX_FAILED_LOGINS}", ip, now))
            return self._send_json(401, {"ok": False, "error": "Credenciales incorrectas"})

        # Los clientes ya no ingresan a SMART Validation (su acceso es por la Suite de Firmas). Se avisa recien con la
        # credencial correcta (no revela si un usuario existe) y NO se emite sesion. El intento queda en la bitacora.
        if role == "client":
            db.execute("UPDATE users SET failed_attempts=0, locked_until=NULL WHERE id=?", (row["id"],))
            db.execute("""
                INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                VALUES (NULL, NULL, ?, 'login_cliente_rechazado', ?, ?, ?)
            """, (username, "Ingreso rechazado: las cuentas de cliente no ingresan a Alfa", ip, now))
            db.commit()
            return self._send_json(403, {
                "ok": False, "code": "cliente_sin_acceso",
                "error": "Esta cuenta es de cliente y no ingresa a Alfa. El acceso de clientes es por Omega.",
            })

        now_login = time.time()
        prev_ip = row["last_login_ip"]
        is_sa   = bool(row["is_superadmin"])
        # Resetear contador de intentos al loguearse correctamente
        db.execute(
            "UPDATE users SET last_login=?, last_login_ip=?, failed_attempts=0, locked_until=NULL WHERE id=?",
            (now_login, ip, row["id"])
        )
        # ALCOA+: registrar acceso exitoso al sistema (21 CFR Part 11 §11.10(e))
        db.execute("""
            INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
            VALUES (NULL, NULL, ?, 'login', ?, ?, ?)
        """, (username, f"Inicio de sesión exitoso (rol: {role})", ip, now_login))
        # Alertas de seguridad: login de superadmin o desde IP nueva
        if is_sa:
            _send_security_alert(
                "Inicio de sesión como superadministrador",
                f"<p><strong>{_html_mod.escape(display)}</strong> inició sesión desde "
                f"<code>{_html_mod.escape(ip)}</code>.</p>"
                + (f"<p style='color:#B85F0F'>IP anterior registrada: <code>{_html_mod.escape(prev_ip)}</code></p>"
                   if prev_ip and prev_ip != ip else "")
            )
        elif prev_ip and prev_ip != ip:
            _send_security_alert(
                f"Login desde IP nueva: {username}",
                f"<p>El usuario <strong>{_html_mod.escape(display)}</strong> ({_html_mod.escape(role)}) "
                f"inició sesión desde una IP nueva.</p>"
                f"<p>IP actual: <code>{_html_mod.escape(ip)}</code><br>"
                f"IP anterior: <code>{_html_mod.escape(prev_ip)}</code></p>"
            )

        token = _create_token(username, display, role)
        # Sesión única por usuario: invalidar sesión previa, registrar la nueva
        try:
            _tok_data = json.loads(base64.urlsafe_b64decode(token.encode()).decode())
            _nonce = _tok_data.get("n", "")
            if _nonce:
                _sdb = _get_db()
                _sdb.execute("DELETE FROM auth_sessions WHERE username=?", (username,))
                _sdb.execute(
                    "INSERT INTO auth_sessions (nonce, username, created_at, ip) VALUES (?,?,?,?)",
                    (_nonce, username, now_login, ip)
                )
                _sdb.commit()
        except Exception:
            pass
        max_age = _TOKEN_EXPIRE_H * 3600
        secure = "; Secure" if config._IS_PROD else ""
        same_site = "Strict" if config._IS_PROD else "Lax"
        cookie = f"smart_token={token}; HttpOnly{secure}; SameSite={same_site}; Max-Age={max_age}; Path=/"
        # Determinar si el usuario debe cambiar sus credenciales antes de continuar
        must_change = bool(dict(row).get("must_change_password")) if role != "client" else not bool(row["pin_set"])
        extra = {}
        if role == "client":
            extra["pin_set"] = bool(row["pin_set"])
        if must_change:
            extra["must_change"] = True
        body = json.dumps({"ok": True, "display": display, "role": role, **extra}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def _handle_auth_logout(self):
        # NEW-14 + CRIT-4: revocar el token activo — persiste en DB para sobrevivir reinicios
        if config._AUTH_SECRET:
            token = _get_token(self)
            if token:
                try:
                    data = json.loads(base64.urlsafe_b64decode(token.encode()).decode())
                    exp = data.get("e", time.time() + _TOKEN_EXPIRE_H * 3600)
                except Exception:
                    exp = time.time() + _TOKEN_EXPIRE_H * 3600
                now = time.time()
                # Actualizar blacklist en memoria
                with _REVOKED_LOCK:
                    expired_keys = [t for t, e in list(_REVOKED_TOKENS.items()) if e < now]
                    for t in expired_keys:
                        _REVOKED_TOKENS.pop(t, None)
                    if len(_REVOKED_TOKENS) >= _MAX_REVOKED_TOKENS:
                        trimmed = sorted(_REVOKED_TOKENS.items(), key=lambda kv: kv[1])
                        _REVOKED_TOKENS.clear()
                        _REVOKED_TOKENS.update(trimmed[-((_MAX_REVOKED_TOKENS // 2)):])
                    _REVOKED_TOKENS[token] = exp
                # CRIT-4: persistir en DB para que revocación sobreviva reinicios
                try:
                    token_hash = hashlib.sha256(token.encode()).hexdigest()
                    _db = _get_db()
                    _db.execute(
                        "INSERT OR IGNORE INTO revoked_tokens (token_hash, expires_at) VALUES (?, ?)",
                        (token_hash, exp)
                    )
                    _db.execute("DELETE FROM revoked_tokens WHERE expires_at < ?", (now,))
                    # También limpiar auth_sessions para este nonce
                    try:
                        _nonce_logout = json.loads(base64.urlsafe_b64decode(token.encode()).decode()).get("n")
                    except Exception:
                        _nonce_logout = None
                    if _nonce_logout:
                        _db.execute("DELETE FROM auth_sessions WHERE nonce=?", (_nonce_logout,))
                    _db.commit()
                except Exception:
                    pass
        secure = "; Secure" if config._IS_PROD else ""
        same_site = "Strict" if config._IS_PROD else "Lax"
        cookie = f"smart_token=; HttpOnly{secure}; SameSite={same_site}; Max-Age=0; Path=/"
        body = json.dumps({"ok": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def _auth_set_signing_pin(self, user):
        """POST /auth/set-signing-pin — configura el PIN de firma (separado del password de login).
        P1: todos los roles pueden tener un PIN de firma independiente de su contraseña.

        SEC-FIX-CRED02: sin PIN previo (pin_set=0) no hay nada que reconfirmar. Con uno
        ya establecido, exige el vigente -- si no, una cookie de sesión robada alcanzaría
        para tomar la credencial de firma electrónica de la cuenta sin saber el PIN real.
        """
        data = self._read_json_body()
        if not isinstance(data, dict):
            return self._send_json(400, {"ok": False, "error": "Body JSON requerido"})
        pin = str(data.get("pin", "")).strip()
        if len(pin) < 6 or len(pin) > 8 or not pin.isdigit():
            return self._send_json(400, {"ok": False, "error": "El PIN debe tener entre 6 y 8 dígitos numéricos"})
        ip = self._get_client_ip()
        if not _rate_limit(_GENERIC_ATTEMPTS, f"cred:{user.get('u')}:{ip}", 5):
            return self._send_json(429, {"ok": False, "error": "Demasiados intentos. Esperá un minuto."})
        db = _get_db()
        row = db.execute(
            "SELECT id, pin_hash, pin_set FROM users WHERE username=? AND is_active=1", (user.get("u"),)
        ).fetchone()
        if not row:
            return self._send_json(404, {"ok": False, "error": "Usuario no encontrado"})
        if row["pin_set"]:
            current = str(data.get("current_pin", ""))
            if not current or not _pbkdf2_verify(current, row["pin_hash"] or ""):
                return self._send_json(401, {"ok": False, "error": "El PIN actual es incorrecto"})
        db.execute(
            "UPDATE users SET pin_hash=?, pin_set=1, updated_at=? WHERE id=?",
            (_pbkdf2_hash(pin), time.time(), row["id"])
        )
        db.commit()
        return self._send_json(200, {"ok": True})

    def _auth_change_credentials(self, user):
        """Cambio obligatorio de credenciales en primer acceso, o voluntario posterior.
        Admin/auditor → new_password. Cliente → new_pin.

        SEC-FIX-CRED01: el primer ingreso (must_change_password=1 / pin_set=0) no exige
        nada más que la sesión ya autenticada -- es el flujo de onboarding. Pero fuera de
        ese caso, una sesión sola no puede reemplazar una credencial ya establecida: hay
        que probar que se conoce la vigente (current_password / current_pin), si no
        cualquiera que robe la cookie de sesión se queda con la cuenta para siempre con
        solo golpear este endpoint."""
        data = self._read_json_body()
        if data is None:
            return
        role = user.get("r")
        ip = self._get_client_ip()
        if not _rate_limit(_GENERIC_ATTEMPTS, f"cred:{user.get('u')}:{ip}", 5):
            return self._send_json(429, {"ok": False, "error": "Demasiados intentos. Esperá un minuto."})
        db = _get_db()
        row = db.execute(
            "SELECT id, username, password_hash, pin_hash, pin_set, must_change_password "
            "FROM users WHERE username=? AND is_active=1",
            (user.get("u"),)
        ).fetchone()
        if not row:
            return self._send_json(404, {"ok": False, "error": "Usuario no encontrado"})
        now = time.time()
        is_first_login = bool(row["must_change_password"]) if role in ROLES_CON_CLAVE else not bool(row["pin_set"])

        if role in ROLES_CON_CLAVE:
            new_pass = str(data.get("new_password", "")).strip()
            if not new_pass or len(new_pass) < 8 or len(new_pass) > 256:
                return self._send_json(400, {"ok": False, "error": "La contraseña debe tener entre 8 y 256 caracteres"})
            if not is_first_login:
                current = str(data.get("current_password", ""))
                if not current or not _pbkdf2_verify(current, row["password_hash"] or ""):
                    return self._send_json(401, {"ok": False, "error": "La contraseña actual es incorrecta"})
            db.execute(
                "UPDATE users SET password_hash=?, must_change_password=0, updated_at=? WHERE id=?",
                (_pbkdf2_hash(new_pass), now, row["id"])
            )
            detail = "Contraseña cambiada en primer ingreso" if is_first_login else "Contraseña cambiada (reconfirmada)"
            db.execute("""
                INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                VALUES (NULL, NULL, ?, 'change_credentials', ?, ?, ?)
            """, (user.get("u"), detail, ip, now))
            return self._send_json(200, {"ok": True})

        elif role == "client":
            new_pin = str(data.get("new_pin", "")).strip()
            if not new_pin or not new_pin.isdigit() or len(new_pin) < _PIN_MIN_LEN or len(new_pin) > _PIN_MAX_LEN:
                return self._send_json(400, {"ok": False,
                    "error": f"El PIN debe ser {_PIN_MIN_LEN}-{_PIN_MAX_LEN} dígitos numéricos"})
            if not is_first_login:
                current = str(data.get("current_pin", ""))
                if not current or not _pbkdf2_verify(current, row["pin_hash"] or ""):
                    return self._send_json(401, {"ok": False, "error": "El PIN actual es incorrecto"})
            db.execute(
                "UPDATE users SET pin_hash=?, pin_set=1, must_change_password=0, updated_at=? WHERE id=?",
                (_pbkdf2_hash(new_pin), now, row["id"])
            )
            detail = "PIN establecido en primer ingreso" if is_first_login else "PIN cambiado (reconfirmado)"
            db.execute("""
                INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                VALUES (NULL, NULL, ?, 'change_credentials', ?, ?, ?)
            """, (user.get("u"), detail, ip, now))
            return self._send_json(200, {"ok": True})

        return self._send_json(400, {"ok": False, "error": "Rol no soportado"})

    def _redirect_to_login(self):
        self.send_response(302)
        self.send_header("Location", "/login.html")
        self.end_headers()

    def _redirect_to_session_ended(self):
        self.send_response(302)
        self.send_header("Location", "/session-ended.html")
        self.end_headers()

    # ── Storage API handlers ──────────────────────────────────────────────────

    def _api_projects_list(self, user):
        db = _get_db()
        if not self._exigir(db, user, "listar_proyectos"):
            return
        ident = _identidad(user)
        es_sa = ident["sa"]
        ve_admin = (not es_sa) and (ident["dev"] or ident["role"] == "admin")
        visibles = _proyectos_visibles(db, user)          # None = todos (superadministrador y modo desarrollo)
        permitidos = None if visibles is None else set(visibles)
        if es_sa:
            # El superadministrador administra: solo metadatos (sin datos de trabajo, ni logo, ni autores).
            cols = "id, name, system_name, gamp_category, cliente, " + _pcode_sel() + "status, created_at, updated_at"
        else:
            cols = ("id, name, system_name, system_type, gamp_category, cliente, partner_logo, marca_blanca, marca_blanca_nombre, " + _pcode_sel() +
                    "status, created_by, created_at, updated_at")
        rows = db.execute("SELECT " + cols + " FROM projects ORDER BY updated_at DESC").fetchall()   # cols: constante
        projects = [dict(r) for r in rows if permitidos is None or r["id"] in permitidos]
        for _p in projects:
            _marca_blanca_normalizar(_p)
        # Estado de cada documento por proyecto (una sola consulta agregada, sin json_data): solo quien trabaja
        # los documentos (administrador y modo desarrollo). La tabla `documents` es la fuente.
        doc_status = {}
        if ve_admin:
            try:
                for dr in db.execute("SELECT project_id, doc_type, status FROM documents").fetchall():
                    if permitidos is not None and dr["project_id"] not in permitidos:
                        continue
                    # por tipo (en mayusculas); con varios documentos del mismo tipo, needs_revision gana
                    por_tipo = doc_status.setdefault(dr["project_id"], {})
                    tk = str(dr["doc_type"] or "").upper()
                    if por_tipo.get(tk) != "needs_revision":
                        por_tipo[tk] = dr["status"]
            except Exception as e:
                print(f"[DB] doc_status no disponible: {e}")
        # Cantidad de personas con acceso explicito (sin contar superadministradores): dato de administracion,
        # solo superadministrador, administrador y modo desarrollo.
        access_counts = None
        if es_sa or ve_admin:
            try:
                access_counts = {
                    ar["project_id"]: ar["n"] for ar in db.execute(
                        "SELECT pa.project_id, COUNT(*) AS n FROM project_access pa "
                        "INNER JOIN users u ON u.id = pa.user_id WHERE COALESCE(u.is_superadmin, 0) = 0 "
                        "GROUP BY pa.project_id").fetchall()
                }
            except Exception as e:
                print(f"[DB] access_count no disponible: {e}")
                access_counts = {}
        nombres_sa = frozenset() if es_sa else _nombres_superadmin(db)
        for p in projects:
            if not (isinstance(p.get("code"), str) and p["code"]):
                p.pop("code", None)    # NULL y '' = sin código
            if ve_admin:
                p["doc_status"] = doc_status.get(p["id"], {})
            if access_counts is not None:
                p["access_count"] = int(access_counts.get(p["id"], 0))
            if "created_by" in p:
                p["created_by"] = _enmascarar_actor(p["created_by"], user, nombres_sa)
        # Último proyecto que este usuario abrió (en cualquier PC/navegador): el cliente lo abre solo
        # al entrar desde un navegador nuevo, en vez de adivinar por fecha de modificación.
        try:
            _lp = db.execute("SELECT project_id FROM user_last_project WHERE username=?",
                             (user.get("u", ""),)).fetchone()
            if _lp:
                for p in projects:
                    if p.get("id") == _lp["project_id"]:
                        p["last_opened_by_me"] = True
        except Exception:
            pass
        return self._send_json(200, {"ok": True, "projects": projects})

    def _api_last_project_set(self, user):
        """POST /api/me/last-project {projectId} — registra el último proyecto abierto por el usuario."""
        data = self._read_json_body()
        if data is None:
            return
        proj_id = data.get("projectId") if isinstance(data, dict) else None
        db = _get_db()
        if not isinstance(proj_id, str):
            return self._send_json(400, {"ok": False, "error": "projectId requerido"})
        # El proyecto viene en el cuerpo: se lee, se valida el id y se decide antes de cualquier otra cosa.
        if not self._exigir(db, user, "ver_proyecto", proj_id):
            return
        db.execute(
            "INSERT INTO user_last_project (username, project_id, updated_at) VALUES (?,?,?) "
            "ON CONFLICT(username) DO UPDATE SET project_id=excluded.project_id, updated_at=excluded.updated_at",
            (user.get("u", ""), proj_id, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
        )
        db.commit()
        return self._send_json(200, {"ok": True})

    def _api_projects_create(self, user):
        if not self._exigir(_get_db(), user, "crear_proyecto"):
            return
        data = self._read_json_body()
        if data is None:
            return
        name = str(data.get("name", "")).strip()
        if not name:
            return self._send_json(400, {"ok": False, "error": "name requerido"})
        if len(name) > _MAX_PROJNAME_LEN:
            return self._send_json(400, {"ok": False, "error": f"name demasiado largo (máx {_MAX_PROJNAME_LEN})"})
        system_name = str(data.get("system_name") or "")
        system_type = str(data.get("system_type") or "")
        gamp_cat    = str(data.get("gamp_category") or "")
        cliente     = str(data.get("cliente") or "")
        for _fname, _fval, _fmax in (
            ("system_name", system_name, _MAX_FIELD_LEN),
            ("system_type", system_type, 100),
            ("gamp_category", gamp_cat, 50),
            ("cliente", cliente, _MAX_FIELD_LEN),
        ):
            if len(_fval) > _fmax:
                return self._send_json(400, {"ok": False, "error": f"{_fname} demasiado largo (máx {_fmax})"})

        # Carpeta en disco: se puede pasar folder_path (ruta exacta) o folder_base (raíz donde crear subcarpeta)
        folder_path = str(data.get("folder_path") or "").strip()
        folder_base = str(data.get("folder_base") or "").strip()
        if not folder_path and folder_base:
            # Construye: <folder_base>/<nombre-proyecto>/ai-docs
            safe_name = name.replace("/", "-").replace("\\", "-").replace(":", "-")
            folder_path = os.path.join(folder_base, safe_name, "ai-docs")
        if folder_path:
            try:
                os.makedirs(folder_path, exist_ok=True)
            except Exception as e:
                return self._send_json(400, {"ok": False, "error": f"No se pudo crear la carpeta: {e}"})

        proj_id = str(uuid.uuid4())  # always server-generated; never trust client-supplied id
        now = time.time()
        db = _get_db()
        try:
            db.execute("BEGIN")
            db.execute(
                "INSERT INTO projects "
                "(id, name, system_name, system_type, gamp_category, cliente, "
                "status, folder_path, created_by, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (proj_id, name, system_name or None, system_type or None,
                 gamp_cat or None, cliente or None,
                 data.get("status", "in_progress"), folder_path or None,
                 user.get("u"), now, now)
            )
            # ALCOA+: audit trail de creación de proyecto
            db.execute("""
                INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                VALUES (?, NULL, ?, 'project_create', ?, ?, ?)
            """, (proj_id, user.get("u"), f"Creó proyecto '{name}'", self._get_client_ip(), now))
            _dar_acceso_creador(db, user, proj_id, self._get_client_ip())
            db.execute("COMMIT")
        except Exception as e:
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            print(f"[DB] Error al crear proyecto: {e}")
            return self._send_json(500, {"ok": False, "error": "Error interno al guardar el proyecto."})
        _bridge_sync_project(proj_id, user, db)
        return self._send_json(201, {"ok": True, "id": proj_id, "name": name, "folder_path": folder_path or None})

    def _api_project_get(self, proj_id, user):
        db = _get_db()
        if not self._exigir(db, user, "ver_proyecto", proj_id):
            return
        row = db.execute(
            "SELECT id, name, system_name, system_type, gamp_category, gamp_origen, gamp_decidida_por, "
            "gamp_decidida_en, cliente, partner_logo, marca_blanca, marca_blanca_nombre, " + _pcode_sel() +
            "status, folder_path, created_by, created_at, updated_at FROM projects WHERE id=?",
            (proj_id,)
        ).fetchone()
        if not row:
            return self._send_json(404, {"ok": False, "error": "Proyecto no encontrado"})
        _proj = dict(row)
        _marca_blanca_normalizar(_proj)
        if not (isinstance(_proj.get("code"), str) and _proj["code"]):
            _proj.pop("code", None)
        if not autorizado(db, user, "escribir_documentos", proj_id):
            _proj.pop("folder_path", None)       # la carpeta del servidor es dato de quien trabaja los documentos
        _proj["created_by"] = _enmascarar_actor(_proj.get("created_by"), user, _nombres_superadmin(db))
        return self._send_json(200, {"ok": True, "project": _proj})

    def _api_project_set_branding(self, proj_id, user):
        """Guarda `cliente` (nombre) y/o `partner_logo` del proyecto, escritura directa e
        inmediata al servidor. Solo admin -- misma regla que crear/editar proyecto.

        No hay un campo "partner" separado: `cliente` YA es la empresa partner/cliente del
        proyecto (el mismo "Cliente / Sponsor" que ya existía en el modal). Antes de esto,
        ese campo solo se guardaba en localStorage y llegaba al servidor recién con "Subir al
        servidor" (snapshot completo) -- acá se escribe directo, así el logo y el nombre que
        va a mostrar el PDF nunca quedan desincronizados entre sí. _api_snapshot_save sigue
        escribiendo `cliente` también (mismo valor de origen, si el usuario no lo cambió entre
        medio no hay conflicto real, solo dos caminos al mismo destino).

        La marca doble en el PDF se activa con la presencia del LOGO, no de `cliente` solo:
        muchos proyectos ya tienen cliente cargado como dato informativo sin pedir una segunda
        marca en portada (ver template-base.js).

        Upsert, no update-only: un proyecto que solo vive en IndexedDB (nunca sincronizado al
        servidor) todavía no tiene fila en `projects` -- mismo patrón ON CONFLICT que
        _api_snapshot_save, que es hoy la única otra vía por la que puede aparecer esta fila.

        Se propaga a Firmas apenas se confirma (_bridge_sync_project, no bloqueante); el próximo documento
        que se envíe vuelve a llevarlo (_bridge_push_document)."""
        db = _get_db()
        crea = not _proyecto_existe(db, proj_id)
        if crea:
            # Creacion implicita: solo quien puede crear proyectos y no es el superadministrador.
            if not self._exigir_creacion_implicita(db, user, proj_id):
                return
        elif not self._exigir(db, user, "editar_datos_proyecto", proj_id):
            return
        elif self._proyecto_cerrado_rechaza(db, proj_id):
            return
        data = self._read_json_body()
        if data is None:
            return
        # Ambos genuinamente opcionales en el body -- ausente (clave no mandada) = "no lo
        # toques"; presente con "" = "vaciarlo". Nunca se confunden.
        touch_cliente = "cliente" in data
        cliente = str(data.get("cliente") or "").strip()
        if len(cliente) > _MAX_FIELD_LEN:
            return self._send_json(400, {"ok": False, "error": f"cliente demasiado largo (máx {_MAX_FIELD_LEN})"})
        touch_logo = "partner_logo" in data
        partner_logo = str(data.get("partner_logo") or "").strip()
        if partner_logo and not partner_logo.startswith("data:image/"):
            return self._send_json(400, {"ok": False, "error": "partner_logo debe ser un data URL de imagen"})
        if len(partner_logo) > 2_000_000:
            return self._send_json(400, {"ok": False, "error": "El logo es demasiado grande (máx ~1.5MB)"})
        now = time.time()
        try:
            _db_rollback_quiet(db)   # limpia una transaccion abortada que haya quedado en la conexion
            db.execute("BEGIN")
            db.execute("""
                INSERT INTO projects (id, name, cliente, partner_logo, status, created_by, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'in_progress', ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at
            """, (proj_id, proj_id, cliente or None, partner_logo or None, user.get("u"), now, now))
            if touch_cliente:
                db.execute("UPDATE projects SET cliente=? WHERE id=?", (cliente or None, proj_id))
            if touch_logo:
                db.execute("UPDATE projects SET partner_logo=? WHERE id=?", (partner_logo or None, proj_id))
            db.execute("""
                INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                VALUES (?, NULL, ?, 'project_branding_set', ?, ?, ?)
            """, (proj_id, user.get("u"),
                  f"Actualizó datos de cliente/partner: '{cliente}'" if cliente else "Quitó el cliente/partner",
                  self._get_client_ip(), now))
            if crea:
                _dar_acceso_creador(db, user, proj_id, self._get_client_ip())
            db.execute("COMMIT")
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[DB] Error al guardar branding: {type(e).__name__}: {e}")
            return self._send_json(500, {"ok": False, "error": "Error interno al guardar el proyecto."})
        _bridge_sync_project(proj_id, user, db)
        return self._send_json(200, {"ok": True})

    def _api_project_export(self, proj_id, user):
        """Exporta un proyecto completo (metadata + documentos) como bundle JSON portable."""
        db = _get_db()
        if not self._exigir(db, user, "exportar_proyecto", proj_id):
            return
        proj = db.execute(
            "SELECT id, name, system_name, system_type, gamp_category, cliente, "
            "status, created_at, updated_at FROM projects WHERE id=?",
            (proj_id,)
        ).fetchone()
        if not proj:
            return self._send_json(404, {"ok": False, "error": "Proyecto no encontrado"})
        _heal_null_codes(db, proj_id)
        docs = db.execute(
            "SELECT * FROM documents WHERE project_id=? ORDER BY created_at, id",
            (proj_id,)
        ).fetchall()
        _auditar(db, user, "project_export", proj_id, None,
                 f"Exportó el proyecto ({len(docs)} documentos)", self._get_client_ip())
        # schemaVersion sigue "2.0": code, title, rev y content (contrato crudo) son campos opcionales nuevos
        bundle = {
            "schemaVersion": "2.0",
            "exportedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "project": dict(proj),
            "documents": [
                {
                    "docType": str(d["doc_type"] or "").upper(),
                    "code": _row_code(d),
                    "title": d["title"],
                    "version": d["version"],
                    "rev": int(d["rev"] or 1),
                    "status": d["status"],
                    "content": (_doc_content(d) if d["json_data"] else {}),
                    "createdAt": d["created_at"],
                    "updatedAt": d["updated_at"],
                }
                for d in docs
            ],
            # Este archivo lleva SOLO el proyecto y sus documentos: no incluye pruebas, evidencias ni imagenes. Queda dicho
            # en el propio archivo para que quien lo reciba no lo tome por una copia completa.
            "workflow": {},
            "alcance": {"incluye": ["proyecto", "documentos"], "no_incluye": ["pruebas", "evidencias", "imagenes"]},
        }
        proj_name = re.sub(r'[^a-zA-Z0-9_\-]', '_', proj["name"])[:40]
        filename = f"{proj_name}.project.json"
        body = json.dumps(bundle, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(200)
        _add_sec_headers(self)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # >>> TABLERO-EXCEL: la logica vive en tablero_excel/servidor.py; aca solo se arman las ayudas del servidor
    def _api_tablero_excel(self, proj_id, user, verificar=False):
        """GET /api/projects/{id}/tablero-excel[/verificar] -- libro de trazabilidad bloqueado (permiso emitir_tablero)."""
        from tablero_excel import servidor as _te
        A = {"code_sel": _pcode_sel(), "nombres_sa": _nombres_superadmin, "enmascarar": _enmascarar_actor,
             "doc_content": _doc_content, "row_code": _row_code,
             "firma_remoto": _firma_remoto, "firma_estados": _firma_estados, "docs_for_engine": _docs_for_engine, "motor": _llamar_motor,
             "sanear": _reporte_sanear, "leer_observaciones": _reporte_leer_observaciones,
             "nombres_visibles": _reporte_nombres_visibles, "auditar": _auditar,
             "ip": lambda h: h._get_client_ip(), "sec_headers": _add_sec_headers,
             "log": lambda t: sys.stderr.write(t + "\n")}
        db = _get_db()
        return (_te.verificar if verificar else _te.descargar)(self, db, proj_id, user, A)
    # <<< TABLERO-EXCEL

    def _api_project_import(self, user):
        """Importa un proyecto desde un bundle JSON exportado. Crea proyecto y documentos nuevos."""
        if not self._exigir(_get_db(), user, "crear_proyecto"):
            return
        data = self._read_json_body()
        if data is None:
            return
        if data.get("schemaVersion") not in ("1.0", "2.0"):
            return self._send_json(400, {"ok": False, "error": "schemaVersion inválido o no soportado"})
        proj_data = data.get("project", {})
        name = str(proj_data.get("name", "")).strip()
        if not name:
            return self._send_json(400, {"ok": False, "error": "El bundle no contiene nombre de proyecto"})
        if len(name) > _MAX_PROJNAME_LEN:
            name = name[:_MAX_PROJNAME_LEN]
        new_proj_id = str(uuid.uuid4())
        now = time.time()
        db = _get_db()
        documents = data.get("documents", [])
        workflow = data.get("workflow", {})
        try:
            db.execute("BEGIN")
            db.execute(
                "INSERT INTO projects "
                "(id, name, system_name, system_type, gamp_category, cliente, "
                "status, created_by, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    new_proj_id, name,
                    proj_data.get("system_name") or None,
                    proj_data.get("system_type") or None,
                    proj_data.get("gamp_category") or None,
                    proj_data.get("cliente") or proj_data.get("client") or None,
                    proj_data.get("status", "in_progress"),
                    user.get("u"), now, now,
                )
            )
            _dar_acceso_creador(db, user, new_proj_id, self._get_client_ip())
            db.execute("COMMIT")
        except Exception as e:
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            print(f"[DB] Error al importar proyecto: {e}")
            return self._send_json(500, {"ok": False, "error": "Error interno al importar el proyecto."})
        _bridge_sync_project(new_proj_id, user, db)
        # Los documentos entran por _doc_write (unica via de escritura de `documents`), uno por uno: cada uno es
        # atomico; los rechazados se informan en `skipped` en lugar de omitirse en silencio.
        imported = 0
        skipped = []
        ip = self._get_client_ip()
        if not isinstance(documents, list):
            documents = []
        # Tope de 500 documentos por importacion: los que pasan de ahi NO se importan y se registran en `skipped`
        # (antes se recortaban sin dejar rastro).
        for extra in documents[500:]:
            e_tipo = extra.get("docType") or extra.get("doc_type") if isinstance(extra, dict) else None
            e_code = extra.get("code") if isinstance(extra, dict) else None
            skipped.append({"docType": str(e_tipo)[:40] if e_tipo else None,
                            "code": e_code if isinstance(e_code, str) else None, "reason": "limite_500_documentos"})
        reset_to_draft = []        # aprobados (o para revision) en el archivo: la aprobacion vive en Firmas, entran como borrador
        for doc in documents[:500]:
            if not isinstance(doc, dict):
                skipped.append({"docType": None, "code": None, "reason": "bad_request"})
                continue
            raw_type = doc.get("docType") or doc.get("doc_type") or ""
            doc_type = str(raw_type).strip().upper()
            raw_code = doc.get("code")
            code_out = raw_code if isinstance(raw_code, str) else None
            if not doc_type or not _is_valid_doc_type(doc_type):
                skipped.append({"docType": str(raw_type)[:40], "code": code_out, "reason": "bad_request"})
                continue
            content = doc.get("content", {})
            if not isinstance(content, dict):
                skipped.append({"docType": doc_type, "code": code_out, "reason": "bad_request"})
                continue
            contrato, _meta = _normalize_doc_payload(content)
            cand = raw_code if _is_valid_doc_code(raw_code) else _doc_code_of(contrato, doc_type)
            # 'for_review'/'approved' eran del sistema viejo de firma/revisión (eliminado
            # 2026-09-02) -- un export viejo puede traerlos, se normalizan a 'draft' (lo hace _doc_write).
            res = _doc_write(db, new_proj_id, doc_type, content,
                             code=_snapshot_entry_code(db, new_proj_id, doc_type, {"code": cand}),
                             expected_rev=None, username=user.get("u"), ip=ip, source="import",
                             requested_status=doc.get("status", "draft"))
            if res.get("ok"):
                imported += 1
                pedido = doc.get("status")
                if isinstance(pedido, str) and pedido.strip() and pedido != _normalize_doc_status(pedido):
                    reset_to_draft.append({"docType": doc_type, "code": code_out or cand, "status_original": pedido[:40]})
            else:
                skipped.append({"docType": doc_type, "code": code_out or cand, "reason": res.get("reason") or "internal"})
        try:
            db.execute("""
                INSERT INTO audit_events
                  (project_id, doc_type, username, action, detail, ip, created_at)
                VALUES (?, NULL, ?, 'project_import', ?, ?, ?)
            """, (
                new_proj_id, user.get("u"),
                f"Importó proyecto '{name}' con {imported} doc(s)"
                + (f", {len(skipped)} omitido(s)" if skipped else "")
                + (f", {len(reset_to_draft)} pasaron a borrador" if reset_to_draft else ""),
                ip, now,
            ))
            db.commit()
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[DB] Error al registrar la importación: {type(e).__name__}")
        return self._send_json(201, {
            "ok": True,
            "project_id": new_proj_id,
            "project_name": name,
            "doc_count": imported,
            "skipped": skipped,
            "reset_to_draft": reset_to_draft,
            "workflow": workflow,
        })

    # ── Carpeta vinculada ──────────────────────────────────────────────────

    def _api_project_set_folder(self, proj_id, user):
        """Vincula (o desvincula) una carpeta del disco local al proyecto."""
        if not self._exigir(_get_db(), user, "escribir_documentos", proj_id):
            return
        if self._proyecto_cerrado_rechaza(_get_db(), proj_id):
            return
        data = self._read_json_body()
        if data is None:
            return
        folder_path = str(data.get("folder_path", "")).strip()
        if folder_path:
            import pathlib as _pl
            _allowed_root = _pl.Path(DATA_DIR).resolve()
            try:
                _resolved = _pl.Path(folder_path).resolve()
                _resolved.relative_to(_allowed_root)  # ValueError si sale del árbol
            except (ValueError, OSError):
                return self._send_json(400, {"ok": False, "error": "La carpeta debe estar dentro del directorio de datos del servidor"})
            if not os.path.isdir(folder_path):
                return self._send_json(400, {"ok": False, "error": "La carpeta no existe en el servidor"})
        db = _get_db()
        db.execute(
            "UPDATE projects SET folder_path=?, updated_at=? WHERE id=?",
            (folder_path or None, time.time(), proj_id)
        )
        db.commit()
        return self._send_json(200, {"ok": True, "folder_path": folder_path or None})

    def _api_project_folder_scan(self, proj_id, user):
        """Lista los JSON de la carpeta vinculada e indica cuáles ya están importados."""
        db = _get_db()
        if not self._exigir(db, user, "escribir_documentos", proj_id):
            return
        row = db.execute("SELECT folder_path FROM projects WHERE id=?", (proj_id,)).fetchone()
        if not row:
            return self._send_json(404, {"ok": False, "error": "Proyecto no encontrado"})
        folder_path = row["folder_path"] if row["folder_path"] else None
        if not folder_path:
            return self._send_json(200, {"ok": True, "folder_path": None, "files": []})
        if not os.path.isdir(folder_path):
            return self._send_json(400, {"ok": False, "error": "La carpeta ya no existe en el servidor"})
        # ya importado = existe un documento de ese tipo con ese codigo (no basta con el tipo: puede haber varios)
        _heal_null_codes(db, proj_id)
        imported_codes = {
            (str(r["doc_type"] or "").upper(), _row_code(r)) for r in
            db.execute("SELECT * FROM documents WHERE project_id=?", (proj_id,)).fetchall()
        }
        files = []
        for fname in sorted(os.listdir(folder_path)):
            if not fname.lower().endswith(".json"):
                continue
            fpath = os.path.join(folder_path, fname)
            try:
                # utf-8-sig, no utf-8: los JSON generados por la suite se guardan con BOM.
                # Con "utf-8" el BOM queda en el string y json.load falla con
                # "Unexpected UTF-8 BOM" — el archivo se reportaba como ilegible.
                with open(fpath, "r", encoding="utf-8-sig") as f:
                    data = json.load(f)
                contrato, _meta = _normalize_doc_payload(data)
                if contrato is None:
                    raise ValueError("el archivo no es un documento JSON")
                doc_type = str(contrato.get("type", "")).upper()
                version  = str(contrato.get("document", {}).get("version", "")) if isinstance(contrato.get("document"), dict) else ""
                status   = str(contrato.get("document", {}).get("status", "")) if isinstance(contrato.get("document"), dict) else ""
                code = _doc_code_of(contrato, doc_type) if doc_type else None
                # con un codigo compartido por varios tipos, la fila lleva el sufijo -TIPO
                ya = bool(doc_type) and ((doc_type, code) in imported_codes
                                         or (doc_type, f"{code}-{doc_type}") in imported_codes)
                files.append({
                    "filename": fname,
                    "doc_type": doc_type or None,
                    "code": code,
                    "version": version or None,
                    "status": status or None,
                    "already_imported": ya,
                })
            except Exception as exc:
                files.append({"filename": fname, "doc_type": None, "error": str(exc)})
        return self._send_json(200, {"ok": True, "folder_path": folder_path, "files": files})

    def _api_project_folder_import(self, proj_id, user):
        """Importa uno o más archivos JSON desde la carpeta vinculada al proyecto."""
        db = _get_db()
        if not self._exigir(db, user, "escribir_documentos", proj_id):
            return
        data = self._read_json_body()
        if data is None:
            return
        filenames = data.get("filenames", [])
        if not isinstance(filenames, list) or not filenames:
            return self._send_json(400, {"ok": False, "error": "filenames requerido"})
        row = db.execute("SELECT folder_path FROM projects WHERE id=?", (proj_id,)).fetchone()
        if not row or not row["folder_path"]:
            return self._send_json(400, {"ok": False, "error": "Proyecto sin carpeta vinculada"})
        folder_path = row["folder_path"]
        results = []
        now = time.time()
        for fname in filenames[:200]:
            # Seguridad: no path traversal
            if not isinstance(fname, str) or any(c in fname for c in ("/", "\\", "..")):
                results.append({"filename": fname, "ok": False, "error": "nombre inválido"})
                continue
            fpath = os.path.join(folder_path, fname)
            if not os.path.isfile(fpath):
                results.append({"filename": fname, "ok": False, "error": "archivo no encontrado"})
                continue
            try:
                # utf-8-sig: ver nota en _api_project_folder_list. Sin esto, importar la
                # carpeta ai-docs fallaba en TODOS los documentos por el BOM.
                with open(fpath, "r", encoding="utf-8-sig") as f:
                    json_data = json.load(f)
                contrato, _meta = _normalize_doc_payload(json_data)
                if contrato is None:
                    results.append({"filename": fname, "ok": False, "error": "el archivo no es un documento JSON"})
                    continue
                doc_type = str(contrato.get("type", "")).upper()
                if not doc_type:
                    results.append({"filename": fname, "ok": False, "error": "sin campo 'type'"})
                    continue
                # SEC-FIX-SVE002: validar doc_type con whitelist (igual que _api_doc_upsert)
                if not _is_valid_doc_type(doc_type):
                    results.append({"filename": fname, "ok": False, "error": "doc_type inválido"})
                    continue
                # por _doc_write (unica via de escritura): por codigo, con rev y audit "vía folder"
                cand = _doc_code_of(contrato, doc_type)
                res = _doc_write(db, proj_id, doc_type, json_data,
                                 code=_snapshot_entry_code(db, proj_id, doc_type, {"code": cand}),
                                 expected_rev=None, username=user.get("u"), ip=self._get_client_ip(),
                                 source="folder")
                if res.get("ok"):
                    results.append({"filename": fname, "ok": True, "doc_type": doc_type, "code": res.get("code"),
                                    "changed": bool(res.get("changed"))})
                else:
                    results.append({"filename": fname, "ok": False, "doc_type": doc_type,
                                    "reason": res.get("reason"), "error": res.get("error")})
            except Exception as exc:
                print(f"[folder-import] {fname}: {type(exc).__name__}")
                results.append({"filename": fname, "ok": False, "error": "no se pudo leer el archivo"})
        db.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, proj_id))
        db.commit()
        imported = [r for r in results if r.get("ok")]
        return self._send_json(200, {"ok": True, "results": results, "imported": len(imported)})

    def _api_project_borrado_previo(self, proj_id, user):
        """GET /api/projects/{id}/borrado-previo -> {ok, manuales_lector}. Lo que el cuadro de confirmacion de borrado avisa
        que se va a perder. Mismo permiso que el borrado (borrar_proyecto, solo superadministrador): quien no puede borrar no
        recibe el conteo. Solo cuenta; nunca devuelve titulos ni codigos."""
        db = _get_db()
        if not self._exigir(db, user, "borrar_proyecto", proj_id):
            return
        try:
            if not db.execute("SELECT 1 FROM projects WHERE id=?", (proj_id,)).fetchone():
                return self._send_json(404, {"ok": False, "error": "Proyecto no encontrado"})
            n = 0
            if _ag_lector_docs.tabla_disponible():       # igual que el borrado: sin la tabla, no hay nada que contar
                n = _contar(db, "SELECT COUNT(*) AS n FROM lector_documentos WHERE project_id=?", (proj_id,))
        except Exception as e:
            print(f"[PROYECTOS] Error al contar lo que borra el proyecto: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno."})
        return self._send_json(200, {"ok": True, "manuales_lector": n})

    def _api_project_delete(self, proj_id, user):
        db = _get_db()
        if not self._exigir(db, user, "borrar_proyecto", proj_id):
            return
        db.execute("BEGIN IMMEDIATE")
        try:
            proj = db.execute("SELECT name FROM projects WHERE id=?", (proj_id,)).fetchone()
            if not proj:
                db.execute("ROLLBACK")
                return self._send_json(404, {"ok": False, "error": "Proyecto no encontrado"})
            now = time.time()
            # Todo lo del proyecto en la misma transaccion; audit_events NO se toca nunca.
            conteo = {}
            claves_r2 = _claves_r2_planas(db, proj_id) if _r2 is not None and _r2.is_configured() else []
            for etiqueta, tabla in (("evidencias", "evidence_images"), ("ejecuciones", "test_executions"),
                                    ("documentos", "documents"), ("accesos", "project_access"),
                                    ("sesiones moviles", "sync_sessions"), ("fotos del celular", "mobile_photos"),
                                    ("ultimo proyecto", "user_last_project"),
                                    ("dictamenes confirmados", "dictamen_confirmaciones"),
                                    ("revisiones de la ficha", "ficha_revisiones"),
                                    ("decisiones del levantamiento", "lector_levantamiento_decisiones"),   # REEDI-PANTALLA
                                    ("textos del levantamiento", "lector_levantamiento_textos"),
                                    ("levantamientos del lector", "lector_levantamientos"),
                                    ("lecturas del lector", "lector_lecturas"),
                                    ("selecciones del lector", "lector_selecciones"),
                                    ("manuales del lector", "lector_documentos"),
                                    ("funciones por proceso del mapeador", "mapeador_proceso_funciones"),   # MAPEADOR
                                    ("areas de procesos del mapeador", "mapeador_areas"),             # MAPEADOR
                                    ("versiones de la lista de procesos", "mapeador_procesos_lista"),   # MAPEADOR
                                    ("procesos del mapeador", "mapeador_procesos"),                     # MAPEADOR
                                    ("revisiones del mapeador", "mapeador_revisiones"),   # MAPEADOR
                                    ("turnos del mapeador", "mapeador_turnos"),           # MAPEADOR
                                    ("fuentes usadas por los documentos", "redactor_fuentes_usadas"),   # REDACTORES
                                    ("items de los redactores", "redactor_items"),   # REDACTORES (hijas antes del trabajo)
                                    ("reservas de los redactores", "redactor_reservas"),
                                    ("trabajos de los redactores", "redactor_trabajos"),
                                    ("propuestas del redactor de URS (version anterior)", "redactor_urs_propuestas"),
                                    ("reservas del redactor de URS (version anterior)", "redactor_urs_reservas"),
                                    ("trabajos del redactor de URS (version anterior)", "redactor_urs_trabajos"),
                                    ("corridas de agentes", "agent_runs")):
                if ((tabla.startswith("lector_levantamiento") and not _ag_lector_lev.tabla_disponible())   # REEDI-PANTALLA
                        or (tabla == "lector_documentos" and not _ag_lector_docs.tabla_disponible())
                        or (tabla == "lector_lecturas" and not _ag_lector_lect.tabla_disponible())
                        or (tabla == "lector_selecciones" and not _ag_lector_sel.tabla_disponible())
                        or (tabla.startswith("mapeador_") and not _mp_almacen.tabla_disponible())   # MAPEADOR
                        or (tabla == "mapeador_proceso_funciones" and not _mp_asig.tabla_disponible())
                        or (tabla == "redactor_fuentes_usadas" and not _rfu.tabla_disponible())
                        or (tabla.startswith("redactor_") and not tabla.startswith("redactor_urs_") and not _rur_almacen.tabla_disponible())
                        or (tabla.startswith("redactor_urs_") and not _rur_almacen.legado_disponible())):   # REDACTORES; las viejas solo si existen
                    continue      # el sondeo del arranque dijo que no se creo: un proyecto igual se puede borrar
                # tabla viene de la tupla constante de arriba
                conteo[etiqueta] = _contar(db, f"SELECT COUNT(*) AS n FROM {tabla} WHERE project_id=?", (proj_id,))
                db.execute(f"DELETE FROM {tabla} WHERE project_id=?", (proj_id,))
            db.execute("DELETE FROM user_project_access WHERE project_id=?", (proj_id,))
            db.execute("DELETE FROM projects WHERE id=?", (proj_id,))
            # ADV-19: audit trail de eliminación de proyecto
            resumen = ", ".join(f"{n} {k}" for k, n in conteo.items() if n)
            db.execute("""
                INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                VALUES (NULL, NULL, ?, 'project_delete', ?, ?, ?)
            """, (user.get("u"), f"Eliminó proyecto '{proj['name']}' (id: {proj_id})"
                  + (f"; borrado: {resumen}" if resumen else ""),
                  self._get_client_ip(), now))
            db.execute("COMMIT")
        except Exception:
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            raise
        # Copia externa (R2): despues de confirmar la base y tolerante a fallos (si falla, la base ya quedo bien).
        r2_borrados, r2_error, r2_pendientes = 0, False, 0
        if _r2 is not None and _r2.is_configured():
            try:
                r2_borrados, r2_pendientes = _borrar_r2_plano_de_proyecto(db, proj_id, claves_r2)
            except Exception as exc:
                r2_error = True
                print(f"[R2] No se pudieron borrar los objetos del proyecto {proj_id}: {type(exc).__name__}")
        _n_obj, obj_error = _borrar_objetos_de_proyecto(proj_id)
        out = {"ok": True}
        if r2_error or obj_error or r2_pendientes:
            out["r2_pendiente"] = True
        return self._send_json(200, out)

    def _rechazar_cruce_de_proyecto(self, db, user, proj_id, data):
        """Defensa contra el cruce de proyectos: el navegador manda `contentProjectId`, el id del proyecto al que pertenece el
        contenido, tomado en el mismo momento en que lo lee. Si viene y no coincide con el de la ruta, no se escribe nada:
        409 y evento de auditoria. Si no viene (cliente viejo en cache) se acepta como siempre. True si rechazo."""
        cid = data.get("contentProjectId") if isinstance(data, dict) else None
        if cid is None or cid == "" or str(cid) == str(proj_id):
            return False
        try:
            _auditar(db, user, "snapshot_proyecto_cruzado", proj_id, None,
                     f"Subida rechazada: el contenido es del proyecto {str(cid)[:80]} y llego a la ruta de {proj_id}",
                     self._get_client_ip())
            db.commit()
        except Exception:
            pass
        self._send_json(409, {"ok": False, "crossedProject": True,
                              "error": "El contenido enviado pertenece a otro proyecto"})
        return True

    def _rechazar_por_cierre(self, db, proj_id, user, codigo, claves):
        """Responde el rechazo de un cambio sobre un proyecto cerrado y lo deja en la auditoria (codigo y claves fijas, sin texto libre)."""
        try:
            db.execute("ROLLBACK")
        except Exception:
            pass
        try:
            db.execute("""
                INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                VALUES (?, NULL, ?, 'snapshot_cierre_rechazado', ?, ?, ?)
            """, (proj_id, user.get("u"), f"motivo={codigo}; claves={','.join(claves)}", self._get_client_ip(), time.time()))
            db.commit()
        except Exception:
            pass
        return self._send_json_cierre(codigo)

    def _send_json_cierre(self, codigo):
        return self._send_json(_red_bloqueo.ESTADO_HTTP[codigo], {
            "ok": False, "reason": codigo,
            "error": "El proyecto está cerrado y no admite cambios. La corrección se documenta por adenda, fuera de este proyecto."
            if codigo == _red_bloqueo.PROYECTO_CERRADO else _red_bloqueo.mensaje(codigo)})

    def _proyecto_cerrado_rechaza(self, db, proj_id, descartar=False, salvo_snapshot=False):
        """True (y ya respondio 409 proyecto_cerrado, o 503 si no hay dato) cuando el proyecto esta cerrado (status, snapshot
        finalizado o VSR sellado en Omega). Lo cerrado no se edita: la correccion va por adenda. Un proyecto que
        todavia no existe no se bloquea. Se llama despues de los permisos, antes de escribir (y antes de abrir la transaccion).
        `salvo_snapshot` (camino caliente: ejecuciones, evidencia y fotos): el proyecto finalizado en el snapshot ya lo decide
        la regla de evidencia de cada ruta (con su excepcion de la primera subida), asi que aca no se parsea el snapshot; y el
        estado de Omega sale de la cache de ~30 s (una consulta remota por ventana, no una por pedido)."""
        if not _proyecto_existe(db, proj_id):
            return False
        codigo = _red_bloqueo.del_proyecto(sys.modules[__name__], db, proj_id, fresh=not salvo_snapshot, solo_con_vsr=True,
                                           finalizado=False if salvo_snapshot else None)
        if codigo is None:
            return False
        if descartar:
            self._descartar_cuerpo(max_bytes=_AGENTES_MAX_BODY)     # respuesta temprana: el cuerpo sin leer se descarta antes
        self._send_json_cierre(codigo)
        return True

    def _api_snapshot_save(self, proj_id, user):
        """Write-through: stores full snapshot + extracts packageDocs (atomic)."""
        db = _get_db()
        if not _proyecto_existe(db, proj_id):
            # Creacion implicita (primera vez que el proyecto llega al servidor): solo quien puede crear
            # proyectos y no es el superadministrador; el resto recibe el mismo 404 que un proyecto ajeno.
            if not self._exigir_creacion_implicita(db, user, proj_id):
                return
            puede_proyecto = True       # quien crea el proyecto lo escribe entero
        elif not self._exigir(db, user, "registrar_ejecucion", proj_id):
            return
        else:
            # Quien registra ejecuciones pero no escribe documentos (el analista) guarda sus pruebas, carpetas y
            # protocolos; los documentos y los datos de proyecto del pedido se ignoran (y se informa en `ignorado`).
            puede_proyecto = autorizado(db, user, "escribir_documentos", proj_id)
        data = self._read_json_body()
        if data is None:
            return
        if self._rechazar_cruce_de_proyecto(db, user, proj_id, data):
            return
        snapshot = data.get("snapshot")
        if not snapshot:
            return self._send_json(400, {"ok": False, "error": "snapshot requerido"})
        now = time.time()
        # snapshot_json NO lleva packageDocs: los documentos son de la tabla `documents` (se escriben por
        # _doc_write despues de guardar el proyecto) y GET /snapshot arma la lista desde la tabla.
        _snapshot_light = dict(snapshot)
        _snapshot_light.pop("packageDocs", None)
        snapshot_str = json.dumps(_snapshot_light)
        if len(snapshot_str) > 5 * 1024 * 1024:  # 5 MB max por snapshot
            return self._send_json(413, {"ok": False, "error": "Snapshot demasiado grande (máx 5 MB)"})
        sys_info = snapshot.get("systemInfo") or {}
        # projectName del body tiene prioridad (nombre que el usuario escribió en el wizard)
        _body_name = str(data.get("projectName") or "").strip()
        name = (_body_name
                or sys_info.get("projectName") or sys_info.get("name")
                or sys_info.get("nombreSistema") or sys_info.get("systemName") or proj_id)
        _pd = snapshot.get("packageDocs")
        package_docs = (_pd if isinstance(_pd, list) else [])[:50]  # cap: un paquete GxP tiene ≤ 20 tipos
        ignorado = []
        if not puede_proyecto:
            if any(isinstance(e, dict) and isinstance(e.get("data"), dict) for e in package_docs):
                ignorado.append("packageDocs")
            package_docs = []           # ninguna llamada a _doc_write con datos de quien no escribe documentos
        db = _get_db()
        # Antes del upsert: si esta es la primera vez que el proyecto llega al servidor (creado
        # en el wizard, vive solo en IndexedDB hasta ahora), hay que vincularlo en Firmas acá --
        # _api_projects_create no es el único camino de alta, este upsert también lo es.
        is_new_project = not db.execute("SELECT 1 FROM projects WHERE id=?", (proj_id,)).fetchone()
        _huella_antes = _bridge_huella_proyecto(db, proj_id)   # para sincronizar con Firmas si el guardado cambia nombre/código/sistema/cliente

        def _rechazo_conflicto(server_rev):
            try:
                db.execute("""
                    INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                    VALUES (?, NULL, ?, 'snapshot_conflict', ?, ?, ?)
                """, (proj_id, user.get("u"),
                      "Subida rechazada: copia local atrasada respecto del servidor",
                      self._get_client_ip(), now))
                db.commit()
            except Exception:
                pass
            return self._send_json(409, {
                "ok": False, "conflict": True, "server_rev": server_rev,
                "error": "El servidor tiene una versión más nueva del proyecto"})

        try:
            # Defensive: clear any stale aborted transaction left in the pooled connection.
            # get_transaction_status() == TRANSACTION_STATUS_INERROR means aborted.
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            if not is_new_project:
                _precalentar_firmas(db, proj_id, _firma_fresca_requerida(db, proj_id, snapshot_nuevo=_snapshot_light))
            db.execute("BEGIN IMMEDIATE")
            # Control de concurrencia optimista: un navegador con copia local atrasada (IndexedDB /
            # localStorage) no puede pisar un snapshot más nuevo del servidor. El cliente manda la
            # revisión sobre la que trabajó (baseRev); si el servidor ya avanzó, se rechaza con 409
            # sin escribir nada y el cliente debe bajar la versión del servidor.
            _cur = db.execute(
                "SELECT snapshot_json, snapshot_rev, updated_at, name, system_name, system_type, gamp_category, "
                "cliente, gamp_origen FROM projects WHERE id=?", (proj_id,)
            ).fetchone()
            _cur_snap = {}      # el snapshot guardado se parsea UNA vez (antes dos: conflicto y sellado)
            if _cur and _cur["snapshot_json"]:
                try:
                    _cur_snap = json.loads(_cur["snapshot_json"])
                except Exception:
                    _cur_snap = {}
                _cur_rev = sync_delta.effective_rev(_cur["snapshot_rev"], _cur["updated_at"], _cur_snap)
                try:
                    _base = float(data.get("baseRev"))
                except (TypeError, ValueError):
                    _base = None
                if _base is None or _base + 0.001 < _cur_rev:
                    db.execute("ROLLBACK")
                    return _rechazo_conflicto(_cur_rev)
            # Sellado por elemento (`_srev`): conserva el de lo que no cambió y marca lo nuevo, para que la
            # sincronización por diferencias sepa qué tocó cada sesión.
            _old_snap = _cur_snap       # solo lectura desde aqui (stamp_entities no lo muta): se reutiliza lo parseado
            _datos_proyecto = (name, sys_info.get("systemName") or sys_info.get("system_name"),
                               sys_info.get("systemType") or sys_info.get("system_type"),
                               _categoria_de_pantalla(sys_info),
                               sys_info.get("client") or sys_info.get("cliente"))
            _code = _extract_project_code(snapshot)   # None = clave ausente/invalida: no pisa el existente
            # Con una decision registrada (gamp_origen) manda el servidor: la columna y systemInfo.categoriaGamp del
            # snapshot guardado quedan con la categoria vigente, sin importar lo que traiga la pantalla.
            _gamp_vigente = _ag_proyecto.valor_vigente(_cur["gamp_category"]) if _cur else None
            _hay_decision = bool(_cur) and _cur["gamp_origen"] is not None
            if puede_proyecto and _hay_decision:
                _datos_proyecto = _datos_proyecto[:3] + (_gamp_vigente,) + _datos_proyecto[4:]
                _ag_proyecto.aplicar_categoria_a_snapshot(_snapshot_light, _gamp_vigente)
            if not puede_proyecto:
                # Lo que el analista no puede cambiar queda como estaba guardado: las claves de proyecto del
                # snapshot, el nombre y las columnas del proyecto (nunca lo que trae el pedido).
                for _k in _CLAVES_SNAPSHOT_DE_PROYECTO:
                    if _k in _snapshot_light and (_k not in _old_snap or not sync_delta._same(_snapshot_light[_k], _old_snap[_k])):
                        ignorado.append(_k)
                    if _k in _old_snap:
                        _snapshot_light[_k] = _old_snap[_k]
                    else:
                        _snapshot_light.pop(_k, None)
                if _body_name and _body_name != (_cur["name"] if _cur else None):
                    ignorado.append("projectName")
                if _cur:
                    _datos_proyecto = (_cur["name"], _cur["system_name"], _cur["system_type"], _cur["gamp_category"],
                                       _cur["cliente"])
                _code = None
            if _cur:
                _c = _cierre_del_cambio(db, proj_id, _old_snap, _snapshot_light)
                if _c:
                    return self._rechazar_por_cierre(db, proj_id, user, *_c)
                _fijar_lo_no_comparado(db, proj_id, _old_snap, _snapshot_light, True)
            _estampado = sync_delta.stamp_entities(_old_snap, _snapshot_light, now)
            snapshot_str = json.dumps(_estampado)
            _stamp = sync_delta.max_stamp(_estampado)
            if not _snapshot_guardar_completo(db, proj_id, _datos_proyecto, snapshot_str, now, _stamp,
                                              user.get("u"), _code, _cur["snapshot_rev"] if _cur else None):
                # Otra sesion guardo entre mi lectura y mi escritura: mismo rechazo que una copia atrasada.
                db.execute("ROLLBACK")
                _fila = db.execute("SELECT snapshot_json, snapshot_rev, updated_at FROM projects WHERE id=?",
                                   (proj_id,)).fetchone()
                try:
                    _sn = json.loads(_fila["snapshot_json"]) if _fila and _fila["snapshot_json"] else {}
                except Exception:
                    _sn = {}
                _srv_rev = (sync_delta.effective_rev(_fila["snapshot_rev"], _fila["updated_at"], _sn)
                            if _fila else now)
                return _rechazo_conflicto(_srv_rev)
            # La categoria en vigor se relee tras el upsert: una decision confirmada en el medio manda sobre la
            # que el manejador leyo antes.
            _post = db.execute("SELECT gamp_category, gamp_origen FROM projects WHERE id=?", (proj_id,)).fetchone()
            if not _cur:
                _dar_acceso_creador(db, user, proj_id, self._get_client_ip())
            db.execute("COMMIT")
        except Exception as e:
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            print(f"[DB] Error al sincronizar documentos: {e}")
            return self._send_json(500, {"ok": False, "error": "Error interno al sincronizar documentos."})
        if is_new_project or _bridge_huella_proyecto(db, proj_id) != _huella_antes:
            _bridge_sync_project(proj_id, user, db)
        # Documentos (compatibilidad con pestañas viejas): cada entrada con `data` dict pasa por _doc_write,
        # una por una y fuera de la transaccion del proyecto (_doc_write abre la suya). Un error de un
        # documento no aborta el resto. Las entradas sin `data` (cliente nuevo) se ignoran.
        skipped, written, synced_types = [], 0, []
        ip = self._get_client_ip()
        for ent in package_docs:
            if not isinstance(ent, dict) or not isinstance(ent.get("data"), dict):
                continue
            t_raw = ent.get("type") or ent.get("docType")
            cod_lbl = ent.get("serverCode") if isinstance(ent.get("serverCode"), str) else (
                ent.get("code") if isinstance(ent.get("code"), str) else None)
            if not isinstance(t_raw, str) or not _is_valid_doc_type(t_raw):
                skipped.append({"code": cod_lbl, "reason": "bad_request",
                                "error": "Un documento del paquete no trae un tipo válido."})
                continue
            t = t_raw.upper()
            try:
                code = _snapshot_entry_code(db, proj_id, t, ent)
            except Exception as e:
                print(f"[DB] Error al ubicar documento {t}: {type(e).__name__}")
                skipped.append({"code": cod_lbl, "reason": "internal", "error": "Error interno al guardar documento."})
                continue
            er = ent.get("serverRev")
            er = er if isinstance(er, int) and not isinstance(er, bool) and er >= 0 else None
            st = ent.get("status")
            res = _doc_write(db, proj_id, t, ent, code=code, expected_rev=er, username=user.get("u") or "",
                             ip=ip, source="snapshot",
                             requested_status=None if (st is None or st == "") else st)
            if res.get("ok"):
                written += 1
                if res.get("changed"):
                    synced_types.append(res.get("code") or t)
            else:
                skipped.append({"code": cod_lbl or code, "reason": res.get("reason") or "internal",
                                "error": res.get("error") or "No se guardó el documento."})
        # ALCOA+: una entrada de audit resumida por sincronizacion (cada documento cambiado ya dejo su doc_update)
        if written or skipped:
            try:
                db.execute("""
                    INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                    VALUES (?, NULL, ?, 'snapshot_sync', ?, ?, ?)
                """, (proj_id, user.get("u"),
                      f"Sincronizó {written} doc(s) vía guardado completo"
                      + (f", cambiados: {', '.join(synced_types[:20])}" if synced_types else "")
                      + (f", omitidos: {len(skipped)}" if skipped else ""),
                      ip, now))
                db.commit()
            except Exception as e:
                print(f"[DB] Error al registrar sincronización: {type(e).__name__}")
        resp = {"ok": True, "docs_synced": written, "docs_skipped": skipped, "updated_at": now, "rev": now,
                "gamp_category": _ag_proyecto.valor_vigente(_post["gamp_category"] if _post else _datos_proyecto[3]),
                "gamp_origen": _post["gamp_origen"] if _post else (_cur["gamp_origen"] if _cur else None)}
        if not puede_proyecto:
            resp["ignorado"] = ignorado
        return self._send_json(200, resp)

    def _api_snapshot_delta(self, proj_id, user):
        """POST /api/projects/{id}/snapshot/delta — sube solo lo que cambió, con fusión por elemento.

        Body: {baseRev, changes:{tests|groups|protocols:{upsert:[...],remove:[ids]}, meta:{...}}}.
        Un elemento solo se rechaza si OTRA sesión lo modificó después de baseRev; el resto se
        aplica. Responde lo que cambió en el servidor y el cliente aún no tiene (serverChanges)."""
        db = _get_db()
        if not self._exigir(db, user, "registrar_ejecucion", proj_id):
            return
        puede_proyecto = autorizado(db, user, "escribir_documentos", proj_id)
        data = self._read_json_body()
        if data is None:
            return
        if self._rechazar_cruce_de_proyecto(db, user, proj_id, data):
            return
        try:
            base = float(data.get("baseRev"))
        except (TypeError, ValueError):
            return self._send_json(400, {"ok": False, "error": "baseRev requerido"})
        changes = data.get("changes")
        if not isinstance(changes, dict):
            return self._send_json(400, {"ok": False, "error": "changes requerido"})
        now = time.time()
        _huella_antes = _bridge_huella_proyecto(db, proj_id)   # el código del proyecto puede cambiar por `meta`
        try:
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            _meta_pre = changes.get("meta")
            _precalentar_firmas(db, proj_id, _firma_fresca_requerida(db, proj_id, meta_delta=_meta_pre if isinstance(_meta_pre, dict) and puede_proyecto else {}))
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT snapshot_json, snapshot_rev, updated_at, gamp_category, gamp_origen FROM projects WHERE id=?",
                (proj_id,)
            ).fetchone()
            if not row or not row["snapshot_json"] or base <= 0:
                db.execute("ROLLBACK")
                return self._send_json(409, {"ok": False, "needFull": True,
                                             "error": "Hace falta un guardado completo"})
            snap = json.loads(row["snapshot_json"])
            before = json.loads(row["snapshot_json"])
            # Los documentos no viajan por el delta: una clave packageDocs en `changes` no se mira (solo se
            # procesan tests/groups/protocols/meta) y una copia vieja dentro del snapshot guardado se descarta.
            snap.pop("packageDocs", None)
            before.pop("packageDocs", None)
            ignorado, meta_ignorada = [], []
            if not puede_proyecto:
                # Quien no escribe documentos no cambia los datos de proyecto: se quitan de `changes`.
                changes = dict(changes)
                if "packageDocs" in changes:
                    ignorado.append("packageDocs")
                    changes.pop("packageDocs", None)
                _meta_in = changes.get("meta")
                if isinstance(_meta_in, dict):
                    _meta_in = dict(_meta_in)
                    for _k in _CLAVES_SNAPSHOT_DE_PROYECTO:
                        if _k in _meta_in:
                            if _k not in snap or not sync_delta._same(snap[_k], _meta_in[_k]):
                                ignorado.append(_k)
                            meta_ignorada.append(_k)
                            _meta_in.pop(_k)
                    changes["meta"] = _meta_in
            cur_rev = sync_delta.effective_rev(row["snapshot_rev"], row["updated_at"], snap)
            conflicts, changed = sync_delta.apply_delta(snap, changes, base, cur_rev, now)
            new_rev = cur_rev
            _gamp_vigente = _ag_proyecto.valor_vigente(row["gamp_category"])
            if changed and row["gamp_origen"] is not None:
                # con decision registrada manda el servidor: lo que traiga meta.systemInfo no cambia la categoria
                _ag_proyecto.aplicar_categoria_a_snapshot(snap, _gamp_vigente)
            # Sin decision manda la pantalla: si el delta cambio systemInfo y quien lo envia edita datos de proyecto, la
            # columna sigue a la pantalla en el mismo UPDATE (y con la misma condicion de revision) que guarda el snapshot.
            _gamp_a_escribir = None
            if changed and puede_proyecto and isinstance(snap.get("systemInfo"), dict) and not sync_delta._same(snap.get("systemInfo"), before.get("systemInfo")):
                _gamp_a_escribir = (_categoria_de_pantalla(snap["systemInfo"]),)
                if row["gamp_origen"] is None:
                    _gamp_vigente = _ag_proyecto.valor_vigente(_gamp_a_escribir[0])
            if _gamp_a_escribir is None and row["gamp_origen"] is None:
                # columna que quedo atras (sincronizo solo por diferencias antes): vale la categoria del snapshot
                _gamp_vigente = _ag_proyecto.categoria_en_vigor(row["gamp_category"], None, snap)
            if changed:
                _c = _cierre_del_cambio(db, proj_id, before, snap)
                if _c:
                    return self._rechazar_por_cierre(db, proj_id, user, *_c)
                _fijar_lo_no_comparado(db, proj_id, before, snap, False)
                # El servidor hace cumplir la jerarquía de lo finalizado (carpeta -> pruebas, protocolo ->
                # carpetas, proyecto -> todo): un cambio que introduce una violación nueva se rechaza entero.
                _nuevas = sync_delta.violations(snap) - sync_delta.violations(before)
                if _nuevas:
                    db.execute("ROLLBACK")
                    return self._send_json(422, {"ok": False, "violations": sorted(_nuevas),
                                                 "error": "El cambio viola las reglas de finalización"})
                snapshot_str = json.dumps(snap)
                if len(snapshot_str) > 5 * 1024 * 1024:
                    db.execute("ROLLBACK")
                    return self._send_json(413, {"ok": False, "error": "Snapshot demasiado grande (máx 5 MB)"})
                if not _snapshot_guardar_delta(db, proj_id, snapshot_str, now, sync_delta.max_stamp(snap),
                                               _extract_project_code(snap), row["snapshot_rev"], _gamp_a_escribir):
                    # Otra sesion guardo entre mi lectura y mi escritura: se pide un guardado completo, que
                    # compara contra la revision vigente (no se pisa nada).
                    db.execute("ROLLBACK")
                    return self._send_json(409, {"ok": False, "needFull": True,
                                                 "error": "Hace falta un guardado completo"})
                new_rev = now
                _n = {k: len((changes.get(k) or {}).get("upsert") or []) + len((changes.get(k) or {}).get("remove") or [])
                      for k in sync_delta.KINDS}
                db.execute("""
                    INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                    VALUES (?, NULL, ?, 'snapshot_delta', ?, ?, ?)
                """, (proj_id, user.get("u"),
                      "Sincronizó cambios: " + ", ".join(f"{k} {v}" for k, v in _n.items() if v)
                      + (f" (conflictos: {len(conflicts)})" if conflicts else ""),
                      self._get_client_ip(), now))
                # Trazabilidad (ALCOA+): cada finalización y reapertura queda registrada por separado.
                for _k, _i, _t in sync_delta.transitions(before, snap):
                    db.execute("""
                        INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                        VALUES (?, NULL, ?, ?, ?, ?, ?)
                    """, (proj_id, user.get("u"),
                          "entity_finalized" if _t == "finalizada" else "entity_reopened",
                          f"{_k} {_i}: {_t}", self._get_client_ip(), now))
            # La categoria en vigor se relee tras la escritura (como en el guardado completo): una decision confirmada
            # entre mi lectura y mi UPDATE manda sobre la que lei (la columna ya la protege el CASE del propio SQL).
            _post = db.execute("SELECT gamp_category, gamp_origen FROM projects WHERE id=?", (proj_id,)).fetchone()
            if _post is not None:
                _gamp_origen = _post["gamp_origen"]
                if _gamp_origen is not None:
                    _gamp_vigente = _ag_proyecto.valor_vigente(_post["gamp_category"])
            else:
                _gamp_origen = row["gamp_origen"]
            server_changes = sync_delta.changes_since(snap, base, exclude_rev=now if changed else None)
            # Lo que quedo en conflicto vuelve con la version vigente del servidor (aunque no haya cambiado despues de base).
            sync_delta.add_conflict_versions(snap, conflicts, server_changes)
            for _k in meta_ignorada:
                # lo que el servidor realmente tiene, para que la base del cliente quede alineada
                if _k in snap and _k in ignorado:
                    server_changes.setdefault("meta", {})[_k] = snap[_k]
            db.execute("COMMIT")
        except Exception as e:
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            print(f"[DB] Error en snapshot/delta: {e}")
            return self._send_json(500, {"ok": False, "error": "Error interno al sincronizar."})
        if _bridge_huella_proyecto(db, proj_id) != _huella_antes:
            _bridge_sync_project(proj_id, user, db)
        resp = {"ok": True, "rev": new_rev, "updated_at": new_rev, "conflicts": conflicts,
                "serverChanges": server_changes, "gamp_category": _gamp_vigente, "gamp_origen": _gamp_origen}
        if not puede_proyecto:
            resp["ignorado"] = ignorado
        return self._send_json(200, resp)

    def _api_project_rev(self, proj_id, user):
        """GET /api/projects/{id}/rev — revisión vigente del snapshot (consulta liviana para detectar
        cambios de otra sesión sin bajar el snapshot ni listar todos los proyectos)."""
        db = _get_db()
        if not self._exigir(db, user, "leer_ejecucion", proj_id):
            return
        row = db.execute(
            "SELECT snapshot_rev, updated_at, snapshot_stamp FROM projects WHERE id=?", (proj_id,)
        ).fetchone()
        if not row:
            return self._send_json(404, {"ok": False, "error": "Proyecto no encontrado"})
        _stamp = row["snapshot_stamp"]
        if _stamp is None:
            # Fila anterior a la columna derivada (o escrita por fuera): se calcula una vez y se guarda.
            _f = db.execute("SELECT snapshot_json FROM projects WHERE id=?", (proj_id,)).fetchone()
            try:
                _stamp = sync_delta.max_stamp(json.loads(_f["snapshot_json"])) if _f and _f["snapshot_json"] else 0.0
            except Exception:
                _stamp = 0.0
            try:
                db.execute("UPDATE projects SET snapshot_stamp=? WHERE id=? AND snapshot_stamp IS NULL", (_stamp, proj_id))
            except Exception:
                pass
        # Mismo valor que effective_rev sobre el snapshot completo: el sello ya viene calculado en la columna.
        _rev = max(sync_delta.effective_rev(row["snapshot_rev"], row["updated_at"], {}), float(_stamp or 0))
        return self._send_json(200, {"ok": True, "rev": _rev,
                                     "updated_at": row["updated_at"] or 0,
                                     "docs_sig": _docs_signature(db, proj_id)})

    def _api_snapshot_get(self, proj_id, user):
        """Devuelve el snapshot almacenado para restaurar IndexedDB en un navegador nuevo."""
        db = _get_db()
        if not self._exigir(db, user, "leer_ejecucion", proj_id):
            return
        row = db.execute(
            "SELECT snapshot_json, snapshot_rev, updated_at, gamp_category, gamp_origen FROM projects WHERE id=?", (proj_id,)
        ).fetchone()
        if not row or not row["snapshot_json"]:
            return self._send_json(404, {"ok": False, "error": "Snapshot no disponible"})
        try:
            snapshot = json.loads(row["snapshot_json"])
        except Exception:
            return self._send_json(500, {"ok": False, "error": "Snapshot corrupto"})
        if not isinstance(snapshot, dict):
            return self._send_json(500, {"ok": False, "error": "Snapshot corrupto"})
        snapshot["packageDocs"] = _docs_index(db, proj_id)   # siempre desde la tabla, nunca de lo que guardo un cliente
        _visibles = _tipos_documento_visibles(user)          # el analista solo ve el indice de los protocolos
        if _visibles is not None:
            snapshot["packageDocs"] = [e for e in snapshot["packageDocs"] if str(e.get("type") or "").upper() in _visibles]
        _gamp_vigente = _ag_proyecto.valor_vigente(row["gamp_category"])
        if row["gamp_origen"] is not None:
            # una copia vieja restaurada en otro navegador nace con la categoria decidida del servidor
            _ag_proyecto.aplicar_categoria_a_snapshot(snapshot, _gamp_vigente)
        return self._send_json(200, {"ok": True, "snapshot": snapshot, "gamp_category": _gamp_vigente,
                                     "gamp_origen": row["gamp_origen"],
                                     "rev": sync_delta.effective_rev(row["snapshot_rev"], row["updated_at"], snapshot)})

    # ── Evidence images (persistencia multi-navegador) ────────────────────────

    _MAX_EVIDENCE_BYTES = 8 * 1024 * 1024   # 8 MB base64 por imagen (~6 MB original)
    _MAX_EVIDENCE_TOTAL = 500 * 1024 * 1024  # 500 MB por proyecto

    @staticmethod
    def _tam_imagen_sql() -> str:
        # Tamano guardado; si es 0/NULL (filas viejas) se mide con LENGTH en la base, sin traer los bytes.
        return "COALESCE(NULLIF(size_bytes, 0), LENGTH(data), 0)"

    def _uso_evidencia(self, db, proj_id: str) -> int:
        row = db.execute(f"SELECT COALESCE(SUM({self._tam_imagen_sql()}), 0) AS n FROM evidence_images "
                         "WHERE project_id=?", (proj_id,)).fetchone()
        return int(row["n"] or 0) if row else 0

    def _rechazar_si_supera_tope(self, db, proj_id: str, nuevas: dict) -> bool:
        """nuevas = {compound_id: largo del data URI}. Cuenta la diferencia al reemplazar (no la suma). Si el
        total superaria el tope por proyecto responde 413 {reason: tope_proyecto} y devuelve True."""
        if not nuevas:
            return False
        uso = self._uso_evidencia(db, proj_id)
        # Tamano actual de lo que se reemplaza: una consulta `IN (?,...)` por tanda de 400 (antes una por id).
        actual = {}
        ids = list(nuevas)
        for i in range(0, len(ids), 400):
            tanda = ids[i:i + 400]
            marcas = ",".join("?" for _ in tanda)
            for f in db.execute(f"SELECT compound_id, {self._tam_imagen_sql()} AS n FROM evidence_images "
                                f"WHERE project_id=? AND compound_id IN ({marcas})", (proj_id,) + tuple(tanda)).fetchall():
                actual[f["compound_id"]] = int(f["n"] or 0)
        for c, largo in nuevas.items():
            uso += int(largo) - actual.get(c, 0)
        if uso <= self._MAX_EVIDENCE_TOTAL:
            return False
        mb = self._MAX_EVIDENCE_TOTAL // (1024 * 1024)
        self._send_json(413, {"ok": False, "reason": "tope_proyecto", "error": (
            f"El proyecto alcanzó el límite de {mb} MB de evidencias. Para subir más imágenes, "
            "borrá evidencias que ya no se necesiten o consultá con el administrador.")})
        return True

    # ── Test executions — sync granular por test case ─────────────────────────

    def _api_executions_get(self, proj_id, user):
        """GET /api/projects/{id}/executions?since={ts}
        Devuelve solo las ejecuciones actualizadas después de `since` (0 = todas)."""
        db = _get_db()
        if not self._exigir(db, user, "leer_ejecucion", proj_id):
            return
        try:
            since = float(urlparse(self.path).query.replace("since=", "") or 0)
        except ValueError:
            since = 0.0
        rows = db.execute(
            "SELECT * FROM test_executions WHERE project_id=? AND updated_at>? ORDER BY updated_at ASC",
            (proj_id, since)
        ).fetchall()
        executions = []
        nombres_sa = _nombres_superadmin(db)
        for r in rows:
            e = dict(r)
            e["executed_by"] = _enmascarar_actor(e.get("executed_by"), user, nombres_sa)
            if e.get("evidence_ids"):
                try:
                    e["evidence_ids"] = json.loads(e["evidence_ids"])
                except Exception:
                    e["evidence_ids"] = []
            executions.append(e)
        return self._send_json(200, {"ok": True, "executions": executions, "server_ts": time.time()})

    _REPORTE_MAX_BYTES = 8 * 1024 * 1024

    def _api_execution_report(self, proj_id, user):
        """GET /api/projects/{id}/execution-report — lo UNICO que ve el auditor: protocolos, carpetas, pruebas y
        ejecuciones del proyecto, livianos (sin imagenes embebidas: `evidence_ids` para pedirlas aparte con
        /evidence/{id}) y sin systemInfo, exportConfig, packageDocs, projectData ni documentos. El superadministrador
        no figura como autor de una ejecucion (executed_by = null). Mas de 8 MB -> 413 too_large."""
        db = _get_db()
        if not self._exigir(db, user, "leer_reporte_ejecuciones", proj_id):
            return
        row = db.execute("SELECT id, name, " + _pcode_sel() + "snapshot_json FROM projects WHERE id=?",
                         (proj_id,)).fetchone()
        if not row:
            return self._send_json(404, _respuesta_denegada(SIN_ACCESO)[1])
        try:
            snap = json.loads(row["snapshot_json"]) if row["snapshot_json"] else {}
        except Exception:
            snap = {}
        if not isinstance(snap, dict):
            snap = {}

        def _lista(clave):
            v = snap.get(clave)
            return _reporte_sanear(v) if isinstance(v, list) else []

        code = row["code"] if _HAS_PROJECT_CODE else None
        nombres_sa = _nombres_superadmin(db)
        ejecuciones = []
        for e in db.execute(
                "SELECT test_id, status, finalized, notes, observations, evidence_ids, executed_by, executed_at, updated_at "
                "FROM test_executions WHERE project_id=? ORDER BY updated_at ASC, test_id ASC", (proj_id,)).fetchall():
            try:
                ids = json.loads(e["evidence_ids"]) if e["evidence_ids"] else []
            except Exception:
                ids = []
            obs_texto, pasos = _reporte_leer_observaciones(e["observations"])
            ejecuciones.append({
                "test_id": e["test_id"], "status": e["status"], "finalized": bool(e["finalized"]),
                "notes": e["notes"], "observations": obs_texto, "pasos": pasos,
                "evidence_ids": [i for i in ids if isinstance(i, str)] if isinstance(ids, list) else [],
                "executed_by": _enmascarar_actor(e["executed_by"], user, nombres_sa),
                "executed_by_name": None,
                "executed_at": e["executed_at"], "updated_at": e["updated_at"],
            })
        visibles = _reporte_nombres_visibles(db, [x["executed_by"] for x in ejecuciones])
        for x in ejecuciones:
            x["executed_by_name"] = visibles.get(x["executed_by"]) if x["executed_by"] else None
        cuerpo = {
            "ok": True,
            "project": {"id": row["id"], "name": row["name"], "code": code if isinstance(code, str) and code else None},
            "generado": time.time(),
            "protocolos": _lista("protocols"), "carpetas": _lista("groups"), "pruebas": _lista("tests"),
            "ejecuciones": ejecuciones,
        }
        if len(json.dumps(cuerpo, ensure_ascii=False).encode("utf-8")) > self._REPORTE_MAX_BYTES:
            return self._send_json(413, {"ok": False, "reason": "too_large",
                                         "error": "El reporte es demasiado grande para mostrarse."})
        return self._send_json(200, cuerpo)

    def _api_execution_upsert(self, proj_id, test_id, user):
        """POST /api/projects/{id}/executions/{test_id}
        Guarda el estado de ejecución de un test case. Idempotente."""
        db = _get_db()
        if not self._exigir(db, user, "registrar_ejecucion", proj_id):
            return
        if self._proyecto_cerrado_rechaza(db, proj_id, salvo_snapshot=True):   # cierre por estado o VSR sellado (el snapshot finalizado lo decide la regla de evidencia)
            return
        if not _is_valid_doc_type(test_id):
            return self._send_json(400, {"ok": False, "error": "test_id inválido"})
        data = self._read_json_body()
        if data is None:
            return
        now = time.time()
        evidence_ids = data.get("evidence_ids") or []
        finalized = 1 if data.get("finalized") else 0
        status = data.get("status")
        eid = f"{proj_id}_{test_id}"
        try:
            db.execute("BEGIN IMMEDIATE")
            prev = db.execute(
                "SELECT status, notes, observations, finalized, evidence_ids, executed_by, executed_at "
                "FROM test_executions WHERE id=?", (eid,)).fetchone()
            # Lo finalizado no se toca: una prueba (o un proyecto) finalizada no admite cambios por esta ruta. Se
            # permite un reenvio identico (no-cambio) y reabrir la prueba (finalized=0), que solo cambia la marca.
            fin = _estado_finalizado(db, proj_id)
            fila_fin = bool(prev and prev["finalized"])
            # La finalizacion que llega (la fila todavia no esta finalizada, aunque el snapshot ya lo diga) no es un
            # cambio sobre algo finalizado: es el registro de esa finalizacion y se acepta por el camino normal.
            llega_finalizacion = bool(finalized) and not fila_fin and not fin["proyecto"]
            if llega_finalizacion and _limpiar_id_evidencia(test_id) in fin["pruebas"]:
                # El snapshot ya la tiene finalizada: la finalizacion solo puede traer evidencias que ya estaban
                # referenciadas; una evidencia nueva seria un cambio sobre algo finalizado.
                ids_nuevos = evidence_ids if isinstance(evidence_ids, list) else []
                if any(not isinstance(i, str) or _limpiar_id_evidencia(i)[:300] not in fin["referenciadas"]
                       for i in ids_nuevos):
                    llega_finalizacion = False
            if (fin["proyecto"] or _limpiar_id_evidencia(test_id) in fin["pruebas"] or fila_fin) and not llega_finalizacion:
                if prev and _ejecucion_identica(prev, status, data, evidence_ids, finalized):
                    db.execute("ROLLBACK")
                    return self._send_json(200, {"ok": True, "updated_at": now, "sin_cambios": True})
                if not fin["proyecto"] and not finalized:
                    if not fila_fin:
                        db.execute("ROLLBACK")
                        return self._send_json(200, {"ok": True, "updated_at": now, "sin_cambios": True})
                    db.execute("UPDATE test_executions SET finalized=0, updated_at=? WHERE id=?", (now, eid))
                    _auditar(db, user, "execution_reopen", proj_id, None,
                             f"Prueba {test_id}: reabrió la prueba", self._get_client_ip())
                    db.execute("COMMIT")
                    return self._send_json(200, {"ok": True, "updated_at": now})
                db.execute("ROLLBACK")
                return self._send_json(409, {"ok": False, "reason": "finalizado",
                                             "error": f"La prueba {test_id} está finalizada: no se pueden cambiar sus datos. "
                                                      "Reabrila primero."})
            # Autoguardado idempotente: si la fila ya esta exactamente asi, no se escribe (ni se mueve updated_at). No hay
            # nada que auditar (la auditoria de abajo solo registra cambios de resultado, finalizacion o evidencias).
            if prev and _ejecucion_igual_exacta(prev, status, data, evidence_ids, finalized):
                db.execute("ROLLBACK")
                return self._send_json(200, {"ok": True, "updated_at": now})
            # Quien ejecutó y cuándo lo pone el servidor: se fija al recibir el resultado y no se pisa con guardados
            # posteriores (autoguardados, otra persona) mientras el resultado no cambie. `executed_at` del cliente se ignora.
            mismo_resultado = bool(prev) and str(prev["status"] or "").strip() == str(status or "").strip()
            if mismo_resultado and prev["executed_by"]:
                ejecutor, fecha = prev["executed_by"], prev["executed_at"] or now
            else:
                ejecutor, fecha = user.get("u"), now
            db.execute("""
                INSERT INTO test_executions
                  (id, project_id, test_id, status, notes, observations,
                   evidence_ids, finalized, executed_by, executed_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  status=excluded.status,
                  notes=excluded.notes,
                  observations=excluded.observations,
                  evidence_ids=excluded.evidence_ids,
                  finalized=excluded.finalized,
                  executed_by=excluded.executed_by,
                  executed_at=excluded.executed_at,
                  updated_at=excluded.updated_at
            """, (
                eid, proj_id, test_id,
                status, data.get("notes"), data.get("observations"),
                json.dumps(evidence_ids), finalized,
                ejecutor, fecha, now
            ))
            # Auditoría solo cuando algo de lo que importa cambia (no por cada autoguardado idéntico).
            try:
                ev_prev = json.loads(prev["evidence_ids"]) if prev and prev["evidence_ids"] else []
            except Exception:
                ev_prev = []
            ev_prev = {str(i) for i in ev_prev} if isinstance(ev_prev, list) else set()
            ev_new = {str(i) for i in evidence_ids} if isinstance(evidence_ids, list) else set()
            res_prev = str(prev["status"] or "").strip() if prev else ""
            res_new = str(status or "").strip()
            fin_prev = bool(prev["finalized"]) if prev else False
            partes, accion = [], "execution_save"
            if res_prev != res_new:
                partes.append("resultado %s -> %s" % (res_prev[:40] or "sin resultado", res_new[:40] or "sin resultado"))
                if prev and prev["executed_by"] and prev["executed_by"] != user.get("u"):
                    partes.append("ejecutor anterior " + str(prev["executed_by"])[:60])
            if bool(finalized) != fin_prev:
                partes.append("finalizó la prueba" if finalized else "reabrió la prueba")
                accion = "execution_finalize" if finalized else "execution_reopen"
            if ev_prev != ev_new:
                partes.append("evidencias %d -> %d" % (len(ev_prev), len(ev_new)))
            if partes:
                _auditar(db, user, accion, proj_id, None, f"Prueba {test_id}: " + "; ".join(partes),
                         self._get_client_ip())
            db.execute("COMMIT")
        except Exception as e:
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            print(f"[DB] Error al guardar ejecución {test_id}: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error al guardar ejecución."})
        return self._send_json(200, {"ok": True, "updated_at": now})

    def _api_evidence_delete_one(self, proj_id: str, compound_id: str, user):
        """DELETE /api/projects/{id}/evidence/{compound_id} — borra una imagen de R2 y DB."""
        db = _get_db()
        if not self._exigir(db, user, "registrar_ejecucion", proj_id):
            return
        if self._proyecto_cerrado_rechaza(db, proj_id, salvo_snapshot=True):   # cierre por estado o VSR sellado (el snapshot finalizado lo decide la regla de evidencia)
            return
        # El compound_id es clave global: no se borra (ni de R2 ni de la base) lo que es de otro proyecto.
        if not _evidencia_es_del_proyecto(proj_id, compound_id) or self._evidence_owned_by_other(db, compound_id, proj_id):
            return self._send_json(403, {"ok": False, "error": "Acceso denegado"})
        # Una prueba (o un proyecto) finalizada no admite borrar su evidencia: misma regla que el canal snapshot/delta.
        bloqueo = _evidencia_bloqueada(_estado_finalizado(db, proj_id), proj_id, compound_id)
        if bloqueo:
            return self._send_json(409, {"ok": False, "reason": "finalizado", "error": bloqueo})
        existia = db.execute("SELECT sha256, storage, object_key FROM evidence_images WHERE compound_id=? AND project_id=?",
                             (compound_id, proj_id)).fetchone()
        # Borrar de R2 solo un objeto que tiene fila propia: sin fila no se sabe de quien es (puede ser de otro proyecto)
        if existia and _r2 and _r2.is_configured():
            _r2.delete_image(compound_id)
        # Borrar del registro en DB
        try:
            db.execute("DELETE FROM evidence_images WHERE compound_id=? AND project_id=?",
                       (compound_id, proj_id))
        except Exception as e:
            print(f"[DB] Error borrando evidencia {compound_id}: {e}")
        else:
            # Objeto externo de la fila (disco o R2): se borra despues de la fila; si falla queda un huerfano, no una
            # imagen sin fila servida.
            if existia and (existia["storage"] or "db") in ("disk", "r2") and existia["object_key"]:
                try:
                    evidence_store.borrar(existia["storage"], existia["object_key"])
                except Exception as exc:
                    print(f"[Evidence] No se pudo borrar el objeto de {str(compound_id)[:60]}: {type(exc).__name__}")
            if existia:
                tid = _evidencia_test_id(proj_id, compound_id)
                _auditar(db, user, "evidence_delete", proj_id, None,
                         f"Borró la evidencia {str(compound_id)[:120]}" + (f" de la prueba {tid}" if tid else "")
                         + (f" (huella {str(existia['sha256'])[:12]})" if existia["sha256"] else ""),
                         self._get_client_ip())
        return self._send_json(200, {"ok": True})

    # ── MapeoGxP REST endpoints ───────────────────────────────────────────────

    def _api_mapeo_list(self, user):
        """GET /api/mapeo/projects — proyectos del usuario autenticado."""
        db = _get_db()
        if not self._exigir(db, user, "usar_mapeo"):
            return
        rows = db.execute(
            "SELECT id, name, owner, created_at, updated_at FROM mapeo_projects WHERE owner=? ORDER BY updated_at DESC",
            (user["u"],)
        ).fetchall()
        projects = [{"id": r["id"], "name": r["name"], "owner": r["owner"], "createdAt": r["created_at"],
                     "updatedAt": r["updated_at"]} for r in rows]
        return self._send_json(200, {"ok": True, "projects": projects})

    def _api_mapeo_get(self, mapeo_id: str, user):
        """GET /api/mapeo/projects/{id}."""
        db = _get_db()
        if not self._exigir(db, user, "usar_mapeo"):
            return
        row = db.execute(
            "SELECT id, name, owner, state_json, created_at, updated_at FROM mapeo_projects WHERE id=? AND owner=?",
            (mapeo_id, user["u"])
        ).fetchone()
        if not row:
            return self._send_json(404, {"ok": False, "error": "Proyecto no encontrado"})
        try:
            state = json.loads(row["state_json"])
        except Exception:
            state = {}
        proj = {"id": row["id"], "name": row["name"], "owner": row["owner"], "state": state,
                "createdAt": row["created_at"], "updatedAt": row["updated_at"]}
        return self._send_json(200, {"ok": True, "project": proj})

    def _api_mapeo_save(self, mapeo_id: str, user):
        """POST /api/mapeo/projects/{id} — crear o actualizar."""
        if not self._exigir(_get_db(), user, "usar_mapeo"):
            return
        body = self._read_json_body()
        if not body:
            return self._send_json(400, {"ok": False, "error": "Body requerido"})
        name = str(body.get("name", "Sin título"))[:200]
        state_json = json.dumps(body.get("state", {}))
        now = time.time()
        db = _get_db()
        db.execute(
            "INSERT INTO mapeo_projects (id, name, owner, state_json, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name, state_json=excluded.state_json, updated_at=excluded.updated_at "
            "WHERE mapeo_projects.owner=?",
            (mapeo_id, name, user["u"], state_json, now, now, user["u"])
        )
        return self._send_json(200, {"ok": True, "updatedAt": now})

    def _api_mapeo_delete(self, mapeo_id: str, user):
        """DELETE /api/mapeo/projects/{id}."""
        db = _get_db()
        if not self._exigir(db, user, "usar_mapeo"):
            return
        db.execute("DELETE FROM mapeo_projects WHERE id=? AND owner=?", (mapeo_id, user["u"]))
        return self._send_json(200, {"ok": True})

    def _api_evidence_delete_all(self, proj_id: str, user):
        """DELETE /api/projects/{id}/evidence — borra TODAS las imágenes del proyecto."""
        db = _get_db()
        if not self._exigir(db, user, "borrar_ejecuciones", proj_id):   # borrado masivo: solo administrador
            return
        if self._proyecto_cerrado_rechaza(db, proj_id, salvo_snapshot=True):   # cierre por estado o VSR sellado (el snapshot finalizado lo decide la regla de evidencia)
            return
        estado = _estado_finalizado(db, proj_id)
        if estado["proyecto"] or estado["pruebas"]:
            return self._send_json(409, {"ok": False, "reason": "finalizado", "error": (
                "El proyecto está finalizado: no se puede borrar su evidencia." if estado["proyecto"]
                else "Hay pruebas finalizadas: no se puede borrar toda la evidencia. Reabrí esas pruebas primero.")})
        n_img = db.execute("SELECT COUNT(*) AS n FROM evidence_images WHERE project_id=?", (proj_id,)).fetchone()["n"]
        n_ej = db.execute("SELECT COUNT(*) AS n FROM test_executions WHERE project_id=?", (proj_id,)).fetchone()["n"]
        # Borrar de R2
        r2_count, r2_pendientes = 0, 0
        claves_r2 = _claves_r2_planas(db, proj_id) if _r2 and _r2.is_configured() else []
        if _r2 and _r2.is_configured():
            r2_count, r2_pendientes = _borrar_r2_plano_de_proyecto(db, proj_id, claves_r2)
        # Borrar de DB
        try:
            db.execute("DELETE FROM evidence_images WHERE project_id=?", (proj_id,))
        except Exception as e:
            print(f"[DB] Error borrando evidencias del proyecto {proj_id}: {e}")
        # Borrar también las ejecuciones (se perderían referencias a imágenes inexistentes)
        try:
            db.execute("DELETE FROM test_executions WHERE project_id=?", (proj_id,))
        except Exception as e:
            print(f"[DB] Error borrando ejecuciones del proyecto {proj_id}: {e}")
        _n_obj, _obj_error = _borrar_objetos_de_proyecto(proj_id)
        r2_count += _n_obj
        print(f"[Evidence] Borradas {r2_count} imágenes R2 + registros DB para proyecto {proj_id}")
        _auditar(db, user, "evidence_delete_all", proj_id, None,
                 f"Borró todas las evidencias ({n_img}) y las ejecuciones ({n_ej}) del proyecto", self._get_client_ip())
        return self._send_json(200, {"ok": True, "r2_deleted": r2_count, "r2_pendientes": r2_pendientes})

    @staticmethod
    def _col(row, nombre):
        """Valor de una columna de la fila o None si la fila no la trae (bases de prueba sin el esquema nuevo)."""
        try:
            return row[nombre]
        except (KeyError, IndexError):
            return None

    def _leer_evidencia(self, row) -> "tuple[bytes, str] | None":
        """(bytes, tipo) de una fila de evidence_images, o None si la fila no tiene contenido.
        Entiende: (i) storage='db' con data URI en `data`; (ii) filas viejas con data='r2:{clave}' (R2 plano);
        (iii) storage externo ('disk' o 'r2') con object_key. Si el objeto externo no responde pero la fila todavia
        tiene `data` con contenido, sirve desde `data` (red de seguridad de la migracion); si no, levanta
        _AlmacenamientoCaido (el llamador responde 503, no un 404 engañoso)."""
        uri = self._evidencia_data_uri(row)
        if not uri:
            return None
        mime, raw = image_opt._split(uri)
        return (raw, mime or "application/octet-stream") if raw is not None else None

    def _evidencia_data_uri(self, row) -> "str | None":
        """Igual que _leer_evidencia pero como data URI (lo que consumen hoy las rutas JSON). Una fila `db` con data
        URI en `data` se devuelve tal cual, sin decodificar ni volver a codificar."""
        data = self._col(row, "data") or ""
        storage = self._col(row, "storage") or "db"
        if storage == "db":
            if data.startswith("r2:"):
                if _r2 and _r2.is_configured():
                    return _r2.get_image(data[3:])
                return None
            return data or None
        clave = self._col(row, "object_key")
        got = None
        if storage in evidence_store.DESTINOS and clave:
            try:
                got = evidence_store.leer(storage, clave)
            except (evidence_store.ClaveInvalida, evidence_store.AlmacenamientoError, OSError):
                got = None
        if got:
            datos, tipo = got
            mime = self._col(row, "mime") or tipo
            return f"data:{mime};base64," + base64.b64encode(datos).decode("ascii")
        if data.startswith("data:"):
            return data                                   # red de seguridad: el objeto no responde, la fila conserva data
        raise _AlmacenamientoCaido(storage)

    def _store_evidence(self, db, cid: str, proj_id: str, raw: bytes, mime: str, user, now: float,
                        previas: "dict | None" = None) -> "dict | None":
        """Guarda UNA imagen de evidencia. `raw` son los bytes EXACTOS recibidos (su huella ya la verifico el llamador contra
        la que declaro el cliente); `mime` es el tipo real (de la firma). Comprime UNA vez, sin perdida y verificada pixel a
        pixel (image_opt.comprimir_sin_perdida); si no se puede o no conviene, guarda los bytes recibidos. Dos huellas:
        sha256_recibido (lo que mando el cliente, en orig_sha256) y sha256 (lo guardado, la canonica para anexos y lectura).
        Devuelve {sha256, sha256_recibido, size, alta, igual, anterior, created_at, comprimida} o None si el id es de otro
        proyecto o la base fallo. `igual`: ya estaba esa misma imagen recibida (no se escribe ni se recomprime: idempotente;
        el llamador no audita).
        `previas`: opcional, {compound_id: fila de evidence_images | None} leido de una vez por el llamador (subida masiva);
        evita repetir por cada imagen la consulta de propiedad y la de la fila previa. Si el id no esta, se consulta."""
        # compound_id es clave global: nunca crear/reemplazar una imagen que pertenece a otro proyecto
        # (los llamadores ya responden 403; esto cubre cualquier ruta nueva y se repite en el UPSERT por carreras).
        cid = str(cid)[:300]
        if previas is not None and cid in previas:
            _f = previas[cid]
            if _f is not None and _f["project_id"] != proj_id:
                return None
            previa = _f
        else:
            if self._evidence_owned_by_other(db, cid, proj_id):
                return None
            previa = db.execute("SELECT sha256, orig_sha256, size_bytes, storage, object_key, created_at FROM evidence_images "
                                "WHERE compound_id=? AND project_id=?", (cid, proj_id)).fetchone()
        recibido = hashlib.sha256(raw).hexdigest()
        if previa and recibido in (previa["sha256"], previa["orig_sha256"]):
            return {"sha256": previa["sha256"], "sha256_recibido": recibido, "size": int(previa["size_bytes"] or len(raw)),
                    "alta": False, "igual": True, "anterior": previa["sha256"], "created_at": previa["created_at"],
                    "comprimida": False}
        comp = image_opt.comprimir_sin_perdida(raw)
        guardar, mime = comp["bytes"], comp["mime"]
        if comp["comprimida"]:
            print(f"[Evidence] Comprimida sin perdida: {len(raw)} -> {len(guardar)} bytes en {comp['ms']} ms")
        elif comp["motivo"] not in ("no_es_png", "chica", "apagada"):
            print(f"[Evidence] Guardada tal cual ({comp['motivo']}): {len(raw)} bytes")
        sha = hashlib.sha256(guardar).hexdigest()
        if previa and previa["sha256"] == sha:        # otra captura distinta que da la misma imagen guardada
            return {"sha256": sha, "sha256_recibido": recibido, "size": len(guardar), "alta": False, "igual": True,
                    "anterior": sha, "created_at": previa["created_at"], "comprimida": comp["comprimida"]}
        data_uri = f"data:{mime};base64," + base64.b64encode(guardar).decode("ascii")
        if _r2 is not None and _r2.is_configured():
            if not _r2.put_image(cid, data_uri):
                print(f"[R2] Fallo al subir {cid} (no crítico — imagen guardada en la base)")
        dim = evidence_store.dimensiones(guardar)
        ancho, alto = (dim if dim and dim[0] > 0 and dim[1] > 0 else (None, None))
        quien = (user or {}).get("u") if isinstance(user, dict) else None
        marca = 2 if comp["comprimida"] else 0         # 1 = la recodifico el servidor viejo; 2 = comprimida sin perdida al recibirla
        try:
            db.execute(
                "INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256, orig_sha256, "
                "storage, object_key, mime, width, height, created_at, created_by, updated_by, recodificada_antes) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'db', NULL, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(compound_id) DO UPDATE SET "
                "data=excluded.data, size_bytes=excluded.size_bytes, updated_at=excluded.updated_at, "
                "sha256=excluded.sha256, orig_sha256=excluded.orig_sha256, storage='db', object_key=NULL, "
                "mime=excluded.mime, width=excluded.width, height=excluded.height, "
                "updated_by=excluded.updated_by, recodificada_antes=excluded.recodificada_antes "
                "WHERE evidence_images.project_id = excluded.project_id",
                (cid, proj_id, data_uri, len(guardar), now, sha, recibido, mime, ancho, alto, now, quien,
                 quien if previa else None, marca)
            )
        except Exception as exc:
            print(f"[DB] Error al registrar evidencia {cid}: {exc}")
            return None
        if previa and (previa["storage"] or "db") in ("disk", "r2") and previa["object_key"]:
            try:                                           # el objeto viejo ya no lo usa nadie: se borra despues de la fila
                evidence_store.borrar(previa["storage"], previa["object_key"])
            except Exception as exc:
                print(f"[Evidence] No se pudo borrar el objeto anterior de {cid[:60]}: {type(exc).__name__}")
        return {"sha256": sha, "sha256_recibido": recibido, "size": len(guardar), "alta": not previa, "igual": False,
                "anterior": (previa["sha256"] or "") if previa else "", "created_at": now, "comprimida": comp["comprimida"]}

    def _api_evidence_images_get(self, proj_id, user):
        """GET /api/projects/{id}/evidence — todas las imágenes del proyecto."""
        db = _get_db()
        if not self._exigir(db, user, "leer_reporte_ejecuciones", proj_id):
            return
        # ?index=1: solo huella y tamaño de cada imagen, sin los datos (el cliente baja únicamente las que le faltan)
        if "index=1" in (urlparse(self.path).query or "").split("&"):
            _contar_evidencia("get_indice")
            return self._send_json(200, {"ok": True, "index": self._evidence_index(db, proj_id)})
        _contar_evidencia("get_json_todas")
        rows = db.execute(
            "SELECT compound_id, data, storage, object_key, mime FROM evidence_images WHERE project_id=?", (proj_id,)
        ).fetchall()
        images = {}
        try:
            for r in rows:
                resolved = self._evidencia_data_uri(r)
                if resolved:
                    images[r["compound_id"]] = resolved
        except _AlmacenamientoCaido:
            return self._send_json(503, {"ok": False, "reason": "almacenamiento",
                                         "error": "El almacenamiento de imágenes no responde. Probá de nuevo en un momento."})
        return self._send_json(200, {"ok": True, "images": images}, comprimir=False)

    def _api_evidence_historia(self, proj_id, user):
        """GET /api/projects/{id}/evidence-historia — lo que necesita el anexo de evidencias (AEX) para contar la custodia:
        eventos de auditoria de evidencias y de finalizacion/reapertura del proyecto, ya estructurados, y quien y cuando
        guardo por primera vez cada imagen. Solo lectura, mismo permiso que leer el reporte de ejecuciones, todo filtrado
        por este proyecto. Los nombres son los visibles (display_name); el superadministrador no figura."""
        db = _get_db()
        if not self._exigir(db, user, "leer_reporte_ejecuciones", proj_id):
            return
        marcas = ",".join("?" for _ in _HISTORIA_ACCIONES)
        try:
            filas = db.execute(
                f"SELECT action, detail, username, created_at FROM audit_events WHERE project_id=? AND action IN ({marcas}) "
                "ORDER BY created_at ASC, id ASC LIMIT ?", (proj_id,) + _HISTORIA_ACCIONES + (_HISTORIA_MAX_EVENTOS + 1,)
            ).fetchall()
            imgs = db.execute("SELECT compound_id, created_at, created_by FROM evidence_images WHERE project_id=?",
                              (proj_id,)).fetchall()
        except Exception:
            return self._send_json(500, {"ok": False, "error": "No se pudo leer la historia de las evidencias."})
        truncado = len(filas) > _HISTORIA_MAX_EVENTOS
        filas = filas[:_HISTORIA_MAX_EVENTOS]
        nombres_sa = _nombres_superadmin(db)
        autores = [_enmascarar_actor(r["username"], user, nombres_sa) for r in filas]
        autores_img = [_enmascarar_actor(r["created_by"], user, nombres_sa) for r in imgs]
        visibles = _reporte_nombres_visibles(db, autores + autores_img)
        eventos = []
        for r, autor in zip(filas, autores):
            ev = {"accion": r["action"], "cuando": r["created_at"], "quien": visibles.get(autor) if autor else None}
            ev.update(_historia_parsear(r["action"], r["detail"], proj_id))
            eventos.append(ev)
        evidencias = {}
        for r, autor in zip(imgs, autores_img):
            evidencias[r["compound_id"]] = {"creada": r["created_at"], "creada_por": visibles.get(autor) if autor else None}
        return self._send_json(200, {"ok": True, "generado": time.time(), "eventos": eventos, "truncado": truncado,
                                     "evidencias": evidencias})

    def _evidence_index(self, db, proj_id: str) -> dict:
        """{compound_id: {sha256, size[, orig_sha256]}} de las imagenes del proyecto SIN leer sus bytes: el SELECT
        del indice no trae la columna `data`. Solo las imagenes anteriores a la columna sha256 (sin huella) se leen
        de a una para calcularla una vez y guardarla."""
        rows = db.execute(
            "SELECT compound_id, size_bytes, sha256, orig_sha256, mime, width, height, recodificada_antes "
            "FROM evidence_images WHERE project_id=?", (proj_id,)
        ).fetchall()
        index = {}
        for r in rows:
            h = r["sha256"]
            if not h:
                fila = db.execute("SELECT data, storage, object_key, mime FROM evidence_images "
                                  "WHERE compound_id=? AND project_id=?", (r["compound_id"], proj_id)).fetchone()
                try:
                    uri = self._evidencia_data_uri(fila) if fila else None
                except _AlmacenamientoCaido:
                    index[r["compound_id"]] = {"sha256": "", "size": r["size_bytes"] or 0}   # sin huella: no se inventa
                    continue
                h = image_opt.sha256_data_uri(uri or "")
                try:
                    db.execute("UPDATE evidence_images SET sha256=? WHERE compound_id=? AND project_id=?",
                               (h, r["compound_id"], proj_id))
                except Exception:
                    pass
            index[r["compound_id"]] = {"sha256": h, "size": r["size_bytes"] or 0}
            if r["orig_sha256"] and r["orig_sha256"] != h:
                index[r["compound_id"]]["orig_sha256"] = r["orig_sha256"]   # huella de lo que subió el cliente (la captura tal cual)
            if r["mime"]:
                index[r["compound_id"]]["mime"] = r["mime"]
            if r["width"] and r["height"]:
                index[r["compound_id"]]["width"], index[r["compound_id"]]["height"] = r["width"], r["height"]
            if r["recodificada_antes"] == 1:
                index[r["compound_id"]]["recodificada"] = True      # el servidor la recodifico antes del paso 1.2
            elif r["recodificada_antes"] == 2:
                index[r["compound_id"]]["comprimida"] = True        # comprimida sin perdida al recibirla (orig_sha256 = lo recibido)
        return index

    def _api_evidence_batch_project(self, proj_id, user):
        """POST /api/projects/{id}/evidence/batch — varias imágenes del proyecto en UNA petición.
        Body: {ids: [compound_id, ...]} (máx 25). Responde {results: {id: data URI | null}}.
        Existe para no superar el límite de solicitudes por minuto al sincronizar decenas de imágenes."""
        db = _get_db()
        if not self._exigir(db, user, "leer_reporte_ejecuciones", proj_id):
            return
        _contar_evidencia("get_lote")
        data = self._read_json_body()
        ids = data.get("ids") if isinstance(data, dict) else None
        if not isinstance(ids, list) or not ids or len(ids) > 25:
            return self._send_json(400, {"ok": False, "error": "ids debe ser una lista de 1 a 25"})
        results = {}
        validos = [c for c in ids if isinstance(c, str) and re.match(r'^[a-zA-Z0-9_-]{1,300}$', c)]
        filas = {}
        if validos:       # UNA consulta para toda la tanda (antes una por id); mismo filtro por proyecto
            marcas = ",".join("?" for _ in validos)
            for r in db.execute(
                    "SELECT compound_id, data, storage, object_key, mime FROM evidence_images "
                    f"WHERE project_id=? AND compound_id IN ({marcas})", (proj_id,) + tuple(validos)).fetchall():
                filas[r["compound_id"]] = r
        for cid in validos:
            row = filas.get(cid)
            try:
                results[cid] = (self._evidencia_data_uri(row) if row else None) or None
            except _AlmacenamientoCaido:
                return self._send_json(503, {"ok": False, "reason": "almacenamiento",
                                             "error": "El almacenamiento de imágenes no responde. Probá de nuevo en un momento."})
        return self._send_json(200, {"ok": True, "results": results}, comprimir=False)

    def _api_evidence_image_get(self, proj_id, compound_id, user):
        """GET /api/projects/{id}/evidence/{compound_id} — una imagen."""
        db = _get_db()
        if not self._exigir(db, user, "leer_reporte_ejecuciones", proj_id):
            return
        _contar_evidencia("get_json_una")
        row = db.execute(
            "SELECT data, sha256, storage, object_key, mime FROM evidence_images WHERE compound_id=? AND project_id=?",
            (compound_id, proj_id)
        ).fetchone()
        if not row:
            return self._send_json(404, {"ok": False, "error": "Imagen no encontrada"})
        # Revalidacion ANTES de leer la imagen (disco/R2/base): ya paso el permiso y la fila es de este proyecto, asi que
        # el 304 no revela nada a quien no tiene acceso. Solo con huella guardada; sin ella se calcula leyendo la imagen.
        if row["sha256"]:
            etag_rapido = '"' + row["sha256"] + '"'
            if (self.headers.get("If-None-Match") or "").strip() == etag_rapido:
                self.send_response(304)
                self.send_header("ETag", etag_rapido)
                self.send_header("Cache-Control", "private, no-cache")
                _add_sec_headers(self)
                self.end_headers()
                return
        try:
            resolved = self._evidencia_data_uri(row)
        except _AlmacenamientoCaido:
            return self._send_json(503, {"ok": False, "reason": "almacenamiento",
                                         "error": "El almacenamiento de imágenes no responde. Probá de nuevo en un momento."})
        if not resolved:
            return self._send_json(404, {"ok": False, "error": "Imagen no disponible"})
        etag = '"' + (row["sha256"] or image_opt.sha256_data_uri(resolved)) + '"'
        # Revalidación: si el navegador ya tiene esa versión, no se vuelve a enviar la imagen.
        if (self.headers.get("If-None-Match") or "").strip() == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "private, no-cache")
            _add_sec_headers(self)
            self.end_headers()
            return
        self._etag_pendiente = etag
        return self._send_json(200, {"ok": True, "compound_id": compound_id, "data": resolved,
                                     "sha256": etag.strip('"')}, comprimir=False)

    def _api_evidence_images_upload(self, proj_id, user):
        """POST /api/projects/{id}/evidence — subida masiva {images: {cid: dataUri}}."""
        db = _get_db()
        if not self._exigir(db, user, "registrar_ejecucion", proj_id):
            return
        if self._proyecto_cerrado_rechaza(db, proj_id, salvo_snapshot=True):   # cierre por estado o VSR sellado (el snapshot finalizado lo decide la regla de evidencia)
            return
        _contar_evidencia("post_json_masivo")
        body = self._read_json_body()
        if body is None:
            return
        images = body.get("images") or {}
        if not isinstance(images, dict):
            return self._send_json(400, {"ok": False, "error": "images debe ser un objeto"})
        now = time.time()
        saved = 0
        lote = list(images.items())[:500]  # cap 500 imágenes por llamada
        # Una sola consulta (por tandas) con la fila de cada id: sirve para la propiedad, la existencia y, despues,
        # para la fila previa de _store_evidence (antes eran 3 consultas por imagen).
        cids_lote = [str(c)[:300] for c, _ in lote]
        previas = _evidencias_por_id(db, cids_lote)
        # Todo o nada: si algún identificador es de otro proyecto se rechaza el pedido entero, sin guardar nada.
        if any(not _evidencia_es_del_proyecto(proj_id, c)
               or (c in previas and previas[c]["project_id"] != proj_id) for c in cids_lote):
            return self._send_json(403, {"ok": False, "error": "Acceso denegado"})
        # Evidencia de una prueba o un proyecto finalizado: se rechaza el pedido entero (todo o nada).
        estado = _estado_finalizado(db, proj_id)
        for c in cids_lote:
            bloqueo = _evidencia_bloqueada(estado, proj_id, c, c in previas)
            if bloqueo:
                return self._send_json(409, {"ok": False, "reason": "finalizado", "error": bloqueo})
        # Tipo real por la firma de los bytes (no por lo que diga el data URI): todo o nada.
        validas, tipos_malos, nuevas = [], [], {}
        for cid, data in lote:
            if not isinstance(data, str) or not data.startswith("data:") or len(data) > self._MAX_EVIDENCE_BYTES:
                continue
            cid = str(cid)[:300]
            tipo, tam = _inspeccionar_data_uri(data)
            if not tipo:
                tipos_malos.append(cid)
                continue
            validas.append((cid, data))
            nuevas[cid] = tam
        if tipos_malos:
            return self._send_json(415, {"ok": False, "reason": "tipo_no_admitido", "ids": tipos_malos[:20], "error": (
                f"{len(tipos_malos)} archivo(s) no son una imagen PNG, JPEG o WebP: no se guardó ninguno.")})
        if self._rechazar_si_supera_tope(db, proj_id, nuevas):     # todo o nada
            return
        # Decodificar todo el lote antes de escribir: un base64 roto no puede dejar la subida a medias (todo o nada).
        decodificadas, rotas = [], []
        for cid, data in validas:
            raw = image_opt._split(data)[1]
            if raw is None:
                rotas.append(cid)
            else:
                decodificadas.append((cid, raw))
        if rotas:
            return self._send_json(415, {"ok": False, "reason": "tipo_no_admitido", "ids": rotas[:20], "error": (
                f"{len(rotas)} archivo(s) llegaron dañados y no se pudieron leer: no se guardó ninguno.")})
        altas, reemplazos, huellas = [], [], {}
        previas_store = {c: previas.get(c) for c in cids_lote}      # None = no existe todavia
        for cid, raw in decodificadas:
            res = self._store_evidence(db, cid, proj_id, raw, evidence_store.tipo_por_firma(raw), user, now,
                                       previas=previas_store)
            previas_store.pop(cid, None)    # ya se escribio: un id repetido tras el recorte a 300 caracteres se vuelve a consultar
            if res is None:
                continue
            saved += 1
            if res["igual"]:
                continue
            (altas if res["alta"] else reemplazos).append(cid)
            if not res["alta"]:
                huellas[cid] = (res["anterior"], res["sha256"])
        self._auditar_subida(db, user, proj_id, altas, reemplazos, estado, huellas)
        return self._send_json(200, {"ok": True, "saved": saved})

    def _auditar_subida(self, db, user, proj_id, altas, reemplazos, estado=None, huellas=None):
        """Deja constancia de evidencias subidas (altas) y reemplazadas, sin el contenido de las imágenes. En los
        reemplazos suma la huella anterior y la nueva (12 caracteres de cada una)."""
        for ids, accion, verbo in ((altas, "evidence_upload", "Subió"), (reemplazos, "evidence_replace", "Reemplazó")):
            if not ids:
                continue
            tids = sorted({t for t in (_evidencia_test_id(proj_id, i) for i in ids) if t})
            pref = _limpiar_id_evidencia(proj_id) + "_"
            cortos = [i[len(pref):] if i.startswith(pref) else i for i in ids]     # sin el prefijo del proyecto
            # Primera subida tardía: la prueba (o el proyecto) ya estaba finalizada cuando llegó la imagen.
            tardia = bool(estado) and accion == "evidence_upload" and any(
                _evidencia_bloqueada(estado, proj_id, i) for i in ids)
            cambios = ""
            if accion == "evidence_replace" and huellas:
                pares = [f"{(huellas[i][0] or 'sin huella')[:12]} -> {huellas[i][1][:12]}" for i in ids if i in huellas]
                if pares:
                    cambios = " (huella " + "; ".join(pares[:4]) + ("; ..." if len(pares) > 4 else "") + ")"
            _auditar(db, user, accion, proj_id, None,
                     f"{verbo} {len(ids)} evidencia(s): {_ids_resumen(cortos, 4)}"
                     + (f" (prueba {_ids_resumen(tids, 4)})" if tids else "") + cambios
                     + (" - subida tardía: la prueba ya estaba finalizada" if tardia else ""), self._get_client_ip())

    def _api_evidence_image_upload(self, proj_id, compound_id, user):
        """POST /api/projects/{id}/evidence/{compound_id} — subida individual (JSON con data URI)."""
        db = _get_db()
        if not self._exigir(db, user, "registrar_ejecucion", proj_id):
            return
        if self._proyecto_cerrado_rechaza(db, proj_id, salvo_snapshot=True):   # cierre por estado o VSR sellado (el snapshot finalizado lo decide la regla de evidencia)
            return
        _contar_evidencia("post_json_una")
        if (not _evidencia_es_del_proyecto(proj_id, str(compound_id)[:300])
                or self._evidence_owned_by_other(db, str(compound_id)[:300], proj_id)):
            return self._send_json(403, {"ok": False, "error": "Acceso denegado"})
        estado = _estado_finalizado(db, proj_id)
        bloqueo = _evidencia_bloqueada(estado, proj_id, str(compound_id)[:300],
                                       _evidencia_existe(db, proj_id, compound_id))
        if bloqueo:
            return self._send_json(409, {"ok": False, "reason": "finalizado", "error": bloqueo})
        body = self._read_json_body()
        if body is None:
            return
        data = body.get("data", "") if isinstance(body, dict) else ""
        if not isinstance(data, str) or not data.startswith("data:"):
            return self._send_json(400, {"ok": False, "error": "data URI inválida"})
        if len(data) > self._MAX_EVIDENCE_BYTES:
            return self._send_json(413, {"ok": False, "error": "Imagen demasiado grande (máx 8 MB)"})
        tipo, tam = _inspeccionar_data_uri(data)
        if not tipo:
            return self._send_json(415, self._cuerpo_tipo_no_admitido())
        cid = str(compound_id)[:300]
        if self._rechazar_si_supera_tope(db, proj_id, {cid: tam}):
            return
        _m, raw = image_opt._split(data)
        if raw is None:                                           # base64 roto mas alla del encabezado
            return self._send_json(415, self._cuerpo_tipo_no_admitido())
        res = self._store_evidence(db, cid, proj_id, raw, tipo, user, time.time())
        if res is None:
            return self._send_json(500, {"ok": False, "error": "Error al guardar imagen"})
        if not res["igual"]:
            self._auditar_subida(db, user, proj_id, [cid] if res["alta"] else [], [] if res["alta"] else [cid], estado,
                                 {cid: (res["anterior"], res["sha256"])})
        return self._send_json(200, {"ok": True, "sha256": res["sha256"], "sha256_recibido": res["sha256_recibido"],
                                     "size": res["size"]})

    @staticmethod
    def _cuerpo_tipo_no_admitido():
        return {"ok": False, "reason": "tipo_no_admitido",
                "error": "El archivo no es una imagen PNG, JPEG o WebP. Solo se guardan esos tipos."}

    # ── Evidencia en binario (paso 1.3): subida confirmada con huella y lectura con cache inmutable ────────────

    def _leer_cuerpo_binario(self, max_bytes: int):
        """Cuerpo crudo del pedido, sin JSON ni gzip, con el mismo timeout contra cliente lento que _read_json_body.
        Devuelve bytes o None (ya respondio el error). Un cuerpo mas grande que el tope se descarta (hasta 4 veces el
        tope) para que el cliente alcance a leer la respuesta."""
        try:
            largo = int(self.headers.get("Content-Length", 0))
        except (ValueError, TypeError):
            largo = 0
        if largo <= 0:
            self._send_json(400, {"ok": False, "reason": "cuerpo_vacio", "error": "El pedido no trae contenido."})
            return None
        if (self.headers.get("Content-Encoding") or "").strip().lower() not in ("", "identity"):
            self._send_json(415, {"ok": False, "reason": "unsupported_encoding", "error": "Content-Encoding no soportado"})
            return None
        if largo > max_bytes:
            if largo <= 4 * max_bytes:
                try:
                    self.connection.settimeout(30)
                    restante = largo
                    while restante > 0:
                        trozo = self.rfile.read(min(restante, 1024 * 1024))
                        if not trozo:
                            break
                        restante -= len(trozo)
                except Exception:
                    pass
                finally:
                    try:
                        self.connection.settimeout(None)
                    except Exception:
                        pass
            self._send_json(413, {"ok": False, "reason": "too_large", "error": "Imagen demasiado grande (máx 8 MB)"})
            return None
        try:
            self.connection.settimeout(30)
            crudo = self.rfile.read(largo)
        except (OSError, Exception):
            self._send_json(408, {"ok": False, "reason": "timeout", "error": "Timeout leyendo request"})
            return None
        finally:
            try:
                self.connection.settimeout(None)
            except Exception:
                pass
        if len(crudo) != largo:
            self._send_json(400, {"ok": False, "reason": "cuerpo_incompleto", "error": "El pedido llegó incompleto."})
            return None
        return crudo

    def _api_evidence_put(self, proj_id, compound_id, user):
        """PUT /api/projects/{id}/evidence/{cid}/file — la imagen en binario, con X-Content-SHA256 obligatorio.
        El servidor verifica la huella contra los bytes y solo entonces guarda; responde con la huella confirmada.
        Idempotente: la misma huella para el mismo id no escribe ni audita de nuevo."""
        db = _get_db()
        if not self._exigir(db, user, "registrar_ejecucion", proj_id):
            return
        if self._proyecto_cerrado_rechaza(db, proj_id, salvo_snapshot=True):   # cierre por estado o VSR sellado (el snapshot finalizado lo decide la regla de evidencia)
            return
        _contar_evidencia("put_binario")
        cid = str(compound_id)[:300]
        if not _evidencia_es_del_proyecto(proj_id, cid) or self._evidence_owned_by_other(db, cid, proj_id):
            return self._send_json(403, {"ok": False, "error": "Acceso denegado"})
        estado = _estado_finalizado(db, proj_id)
        bloqueo = _evidencia_bloqueada(estado, proj_id, cid, _evidencia_existe(db, proj_id, cid))
        if bloqueo:
            return self._send_json(409, {"ok": False, "reason": "finalizado", "error": bloqueo})
        declarada = (self.headers.get("X-Content-SHA256") or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", declarada):
            return self._send_json(400, {"ok": False, "reason": "huella_requerida", "error": (
                "Falta la huella SHA-256 de la imagen (encabezado X-Content-SHA256) o no es válida.")})
        raw = self._leer_cuerpo_binario(self._MAX_EVIDENCE_BYTES)
        if raw is None:
            return
        tipo = evidence_store.tipo_por_firma(raw)
        if not tipo:
            return self._send_json(415, self._cuerpo_tipo_no_admitido())
        if hashlib.sha256(raw).hexdigest() != declarada:
            return self._send_json(422, {"ok": False, "reason": "huella_no_coincide", "error": (
                "La imagen llegó distinta de como se envió (la huella no coincide). No se guardó: reintentá la subida.")})
        if self._rechazar_si_supera_tope(db, proj_id, {cid: len(raw)}):
            return
        res = self._store_evidence(db, cid, proj_id, raw, tipo, user, time.time())
        if res is None:
            return self._send_json(500, {"ok": False, "error": "Error al guardar imagen"})
        if not res["igual"]:
            fila = db.execute("SELECT sha256, size_bytes FROM evidence_images WHERE compound_id=? AND project_id=?",
                              (cid, proj_id)).fetchone()
            if not fila or fila["sha256"] != res["sha256"] or int(fila["size_bytes"] or 0) != res["size"]:
                return self._send_json(500, {"ok": False, "reason": "verificacion", "error": (
                    "No se pudo confirmar lo guardado. Reintentá la subida.")})
            self._auditar_subida(db, user, proj_id, [cid] if res["alta"] else [], [] if res["alta"] else [cid], estado,
                                 {cid: (res["anterior"], res["sha256"])})
        # sha256_recibido: la huella de lo que mando el cliente (la que declaro); sha256: la de lo guardado (la canonica).
        return self._send_json(201 if res["alta"] else 200,
                               {"ok": True, "sha256": res["sha256"], "sha256_recibido": res["sha256_recibido"],
                                "size": res["size"], "created_at": res["created_at"]})

    def _api_evidence_file_get(self, proj_id, compound_id, user):
        """GET /api/projects/{id}/evidence/{cid}/file[?v=<sha>] — la imagen en binario, con su tipo real.
        Con ?v igual a la huella actual: cache inmutable de un año. Con ?v distinto: 404 version_cambio (nunca se
        sirve contenido nuevo bajo una URL vieja). Sin ?v: revalidacion por ETag (304)."""
        db = _get_db()
        if not self._exigir(db, user, "leer_reporte_ejecuciones", proj_id):
            return
        _contar_evidencia("get_binario")
        fila = db.execute("SELECT sha256, storage, object_key FROM evidence_images WHERE compound_id=? AND project_id=?",
                          (compound_id, proj_id)).fetchone()
        if not fila:
            return self._send_json(404, {"ok": False, "error": "Imagen no encontrada"})
        v = (parse_qs(urlparse(self.path).query).get("v") or [""])[0].strip().lower()
        sha = fila["sha256"] or ""
        datos = None
        if not sha:                                       # fila anterior a las huellas: se calcula una vez y se guarda
            datos = self._leer_evidencia_o_503(db, compound_id, proj_id)
            if datos is False:
                return
            if datos is None:
                return self._send_json(404, {"ok": False, "error": "Imagen no disponible"})
            sha = hashlib.sha256(datos[0]).hexdigest()
            try:
                db.execute("UPDATE evidence_images SET sha256=? WHERE compound_id=? AND project_id=? "
                           "AND (sha256 IS NULL OR sha256='')", (sha, compound_id, proj_id))
            except Exception:
                pass
        if v and v != sha:
            return self._send_json(404, {"ok": False, "reason": "version_cambio", "error": (
                "La imagen cambió: pedí la versión actual.")})
        etag = '"' + sha + '"'
        cache = ("private, max-age=31536000, immutable" if v else "private, no-cache")
        if (self.headers.get("If-None-Match") or "").strip() == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", cache)
            _send_cors_headers(self)
            _add_sec_headers(self)
            self.end_headers()
            return
        if datos is None:
            datos = self._leer_evidencia_o_503(db, compound_id, proj_id)
            if datos is False:
                return
            if datos is None:
                return self._send_json(404, {"ok": False, "error": "Imagen no disponible"})
        raw = datos[0]
        tipo = evidence_store.tipo_por_firma(raw)       # solo se sirve como imagen lo que lo es por su firma
        self.send_response(200)
        self.send_header("Content-Type", tipo or "application/octet-stream")
        if not tipo:
            self.send_header("Content-Disposition", "attachment")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("ETag", etag)
        self.send_header("X-Content-SHA256", sha)
        self.send_header("Cache-Control", cache)
        _send_cors_headers(self)
        _add_sec_headers(self)
        self.end_headers()
        self.wfile.write(raw)

    def _leer_evidencia_o_503(self, db, compound_id, proj_id):
        """(bytes, tipo) de la fila, None si no tiene contenido, o False si ya respondio 503 (almacenamiento caido)."""
        fila = db.execute("SELECT data, storage, object_key, mime FROM evidence_images WHERE compound_id=? AND project_id=?",
                          (compound_id, proj_id)).fetchone()
        if not fila:
            return None
        try:
            return self._leer_evidencia(fila)
        except _AlmacenamientoCaido:
            self._send_json(503, {"ok": False, "reason": "almacenamiento",
                                  "error": "El almacenamiento de imágenes no responde. Probá de nuevo en un momento."})
            return False

    def _api_dictamenes_get(self, proj_id, user):
        """GET /api/projects/{id}/dictamenes -- dictamenes de protocolo confirmados por el administrador:
        {protocolId: {valor, propuesto, comentario, base, porNombre, cuando}}. Lo ve quien ve el reporte de
        ejecuciones. Solo el nombre visible de quien confirmo (nunca el usuario); si quien confirmo es un
        superadministrador (no deberia), no figura."""
        db = _get_db()
        if not self._exigir(db, user, "leer_reporte_ejecuciones", proj_id):
            return
        filas = db.execute("SELECT protocol_id, value, proposed, comment, base, confirmed_by, confirmed_at "
                           "FROM dictamen_confirmaciones WHERE project_id=? ORDER BY protocol_id", (proj_id,)).fetchall()
        nombres_sa = _nombres_superadmin(db)
        quien = [_enmascarar_actor(f["confirmed_by"], user, nombres_sa) for f in filas]
        visibles = _reporte_nombres_visibles(db, quien)
        out = {}
        for f, u in zip(filas, quien):
            out[f["protocol_id"]] = {
                "valor": f["value"], "propuesto": f["proposed"], "comentario": f["comment"] or "", "base": f["base"],
                "porNombre": (visibles.get(u) or "Administrador") if u else None, "cuando": f["confirmed_at"],
            }
        return self._send_json(200, {"ok": True, "dictamenes": out})

    def _api_dictamen_confirmar(self, proj_id, protocol_id, user):
        """POST /api/projects/{id}/dictamenes/{protocolo} -- el administrador del proyecto confirma (o cambia, con
        comentario) el dictamen de un protocolo. Quien confirma y cuando salen de la sesion y del reloj del servidor,
        nunca del cuerpo. El protocolo tiene que existir en el snapshot de ESTE proyecto. Deja constancia en la
        auditoria; volver a confirmar reemplaza la confirmacion (cada una queda en la auditoria)."""
        db = _get_db()
        if not self._exigir(db, user, "confirmar_dictamen", proj_id):
            return
        # Proyecto cerrado: solo la PRIMERA confirmacion de un protocolo (paso previo al informe final); cambiar o volver a confirmar una
        # ya confirmada se rechaza. Sin dato de si esta cerrado: 503 (falla cerrado). Regla provisoria hasta la decision del dueño.
        solo_primera = False
        if _proyecto_existe(db, proj_id):
            cierre = _red_bloqueo.del_proyecto(sys.modules[__name__], db, proj_id, fresh=True, solo_con_vsr=True)
            if cierre == _red_bloqueo.PROYECTO_CERRADO:
                solo_primera = True
            elif cierre is not None:
                return self._send_json_cierre(cierre)
        if not _dictamen.id_protocolo_valido(protocol_id):
            return self._send_json(400, {"ok": False, "error": "Protocolo inválido"})
        body = self._read_json_body(max_bytes=8192)
        if body is None:
            return
        datos, error = _dictamen.validar_confirmacion(body)
        if error:
            return self._send_json(400, {"ok": False, "reason": "bad_request", "error": error})
        row = db.execute("SELECT snapshot_json FROM projects WHERE id=?", (proj_id,)).fetchone()
        try:
            snap = json.loads(row["snapshot_json"]) if row and row["snapshot_json"] else {}
        except Exception:
            snap = {}
        protocolos = snap.get("protocols") if isinstance(snap, dict) else None
        if not any(isinstance(p, dict) and p.get("id") == protocol_id for p in (protocolos if isinstance(protocolos, list) else [])):
            return self._send_json(404, {"ok": False, "reason": "protocolo_no_encontrado",
                                         "error": "Protocolo no encontrado en este proyecto"})
        now = time.time()
        # En un proyecto cerrado el INSERT no pisa: si ya hay fila (restriccion unica project_id+protocol_id) no escribe nada. Una sola sentencia,
        # sin leer antes: la decision "¿ya existe?" y la escritura son atomicas en SQLite y en PostgreSQL.
        accion_en_conflicto = ("DO NOTHING" if solo_primera else
                               "DO UPDATE SET value=excluded.value, proposed=excluded.proposed, "
                               "comment=excluded.comment, base=excluded.base, confirmed_by=excluded.confirmed_by, "
                               "confirmed_at=excluded.confirmed_at")
        cur = db.execute(
            "INSERT INTO dictamen_confirmaciones "
            "(project_id, protocol_id, value, proposed, comment, base, confirmed_by, confirmed_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(project_id, protocol_id) " + accion_en_conflicto,
            (proj_id, protocol_id, datos["valor"], datos["propuesto"], datos["comentario"], datos["base"],
             user.get("u"), now))
        if solo_primera and cur.rowcount == 0:
            return self._rechazar_por_cierre(db, proj_id, user, _red_bloqueo.PROYECTO_CERRADO, ["dictamen"])
        difiere = datos["valor"] != datos["propuesto"]
        _auditar(db, user, "dictamen_confirm", proj_id, None,
                 f"Protocolo {protocol_id}: dictamen {datos['valor']} (propuesto {datos['propuesto']})"
                 + ("; proyecto cerrado: primera confirmacion" if solo_primera else
                    (f"; comentario: {datos['comentario']}" if datos["comentario"] else "")), self._get_client_ip())
        db.commit()
        return self._send_json(200, {"ok": True, "confirmado": {"valor": datos["valor"], "propuesto": datos["propuesto"],
                                                                 "difiere": difiere, "cuando": now}})

    def _api_aex_registro(self, proj_id, user):
        """POST /api/projects/{id}/aex-registro -- deja en audit_events el rastro de un AEX generado en el navegador
        (el PDF no se guarda): codigo, cantidad de evidencias y SHA-256 del PDF. Quien lo generó sale de la sesion,
        nunca del cuerpo. Exige acceso al proyecto; entrada validada y con tope de tamaño."""
        db = _get_db()
        if not self._exigir(db, user, "registrar_ejecucion", proj_id):
            return
        if not db.execute("SELECT 1 FROM projects WHERE id=?", (proj_id,)).fetchone():
            return self._send_json(404, {"ok": False, "error": "Proyecto no encontrado"})
        body = self._read_json_body(max_bytes=4096)
        if body is None:
            return
        if not isinstance(body, dict):
            return self._send_json(400, {"ok": False, "error": "Cuerpo inválido"})

        def _entero(v, maximo, minimo=0):
            return isinstance(v, int) and not isinstance(v, bool) and minimo <= v <= maximo

        def _numero(v, minimo, maximo):
            return isinstance(v, (int, float)) and not isinstance(v, bool) and minimo <= v <= maximo

        codigo, protocolo = body.get("codigo"), body.get("protocolo", "")
        etiqueta = re.compile(r'^[A-Za-z0-9._ -]{1,64}$')
        sha = body.get("pdf_sha256")
        if not (isinstance(codigo, str) and etiqueta.match(codigo)
                and isinstance(protocolo, str) and (protocolo == "" or etiqueta.match(protocolo))
                and isinstance(sha, str) and re.fullmatch(r'[0-9a-f]{64}', sha)
                and _entero(body.get("evidencias"), 100000) and _entero(body.get("pruebas", 0), 100000)
                and _entero(body.get("pdf_bytes"), 2 ** 31, 1)
                and _numero(body.get("ancho_max", 0), 0, 20000) and _numero(body.get("calidad", 0), 0, 1)):
            return self._send_json(400, {"ok": False, "error": "Datos del registro inválidos"})
        detalle = (f"AEX {codigo}{(' (' + protocolo + ')') if protocolo else ''}: {body['evidencias']} evidencias, "
                   f"{body.get('pruebas', 0)} pruebas, PDF {body['pdf_bytes']} bytes, SHA-256 {sha}")
        db.execute("""
            INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (proj_id, "AEX", user.get("u"), "aex_generado", detalle, self._get_client_ip(), time.time()))
        db.commit()
        return self._send_json(200, {"ok": True})

    def _api_notify_desvios(self, user):
        """POST /api/notify-desvios — envía email con desvíos seleccionados.
        Body: {projectId:"...", desvios:[{tcId,tcName,step,description,dictamen,observacion}],
               recipients:["email"],projectName:"...",executor:"..."}
        projectId es obligatorio: exige `registrar_ejecucion` sobre ese proyecto.
        No-op silencioso si RESEND_API_KEY no está configurada.
        """
        import datetime as _dt
        data = self._read_json_body()
        if not isinstance(data, dict):
            return self._send_json(400, {"ok": False, "error": "Body inválido"})
        # El proyecto viene en el cuerpo: se lo exige y se decide el permiso ANTES de cualquier otra validacion.
        proj_id = data.get("projectId")
        if not isinstance(proj_id, str) or not proj_id:
            return self._send_json(400, {"ok": False, "error": "projectId requerido"})
        if not self._exigir(_get_db(), user, "registrar_ejecucion", proj_id):
            return

        desvios      = data.get("desvios", [])[:50]
        recipients   = [r for r in data.get("recipients", [])[:10] if r and "@" in r]
        project_name = str(data.get("projectName", ""))[:200]
        executor     = str(data.get("executor", ""))[:100]

        if not desvios:
            return self._send_json(400, {"ok": False, "error": "Sin desvíos seleccionados"})

        # Los destinatarios son libres (hasta 10 por pedido): sin este tope, cualquier usuario
        # logueado podía usar el endpoint para mandar correo masivo desde el dominio.
        day, _month = _budget_periods()
        if _budget_take([(f"notify:user:{user.get('u', '?')}", day, _NOTIFY_DAILY_LIMIT_PER_USER)]):
            return self._send_json(429, {"ok": False, "error": "Alcanzaste el máximo de avisos de desvíos por hoy."})

        now_str = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")

        rows_html = ""
        for d in desvios:
            dictamen = str(d.get("dictamen", "")).upper()
            color    = "#dc2626" if "NO PASA" in dictamen or "FAIL" in dictamen else "#d97706"
            rows_html += (
                f"<tr>"
                f"<td style='padding:8px 12px;border-bottom:1px solid #eee;font-weight:700;'>{_html_mod.escape(str(d.get('tcId',''))[:60])}</td>"
                f"<td style='padding:8px 12px;border-bottom:1px solid #eee;'>{_html_mod.escape(str(d.get('tcName',''))[:120])}</td>"
                f"<td style='padding:8px 12px;border-bottom:1px solid #eee;text-align:center;'>Paso {_html_mod.escape(str(d.get('step',''))[:10])}</td>"
                f"<td style='padding:8px 12px;border-bottom:1px solid #eee;'>"
                f"<span style='background:{color};color:#fff;padding:2px 8px;border-radius:3px;font-size:12px;font-weight:700;'>{_html_mod.escape(dictamen[:30])}</span></td>"
                f"<td style='padding:8px 12px;border-bottom:1px solid #eee;'>{_html_mod.escape(str(d.get('description',''))[:200])}</td>"
                f"<td style='padding:8px 12px;border-bottom:1px solid #eee;color:#666;'>{_html_mod.escape(str(d.get('observacion',''))[:300])}</td>"
                f"</tr>"
            )

        body = (
            f"<p>Proyecto: <strong>{_html_mod.escape(project_name)}</strong><br>"
            f"Ejecutor: {_html_mod.escape(executor)}<br>"
            f"Fecha: {now_str}</p>"
            f"<table style='width:100%;border-collapse:collapse;font-size:13px;'>"
            f"<thead><tr style='background:#f0f4f9;'>"
            f"<th style='padding:8px 12px;text-align:left;'>TC ID</th>"
            f"<th style='padding:8px 12px;text-align:left;'>Nombre</th>"
            f"<th style='padding:8px 12px;text-align:left;'>Paso</th>"
            f"<th style='padding:8px 12px;text-align:center;'>Resultado</th>"
            f"<th style='padding:8px 12px;text-align:left;'>Descripción</th>"
            f"<th style='padding:8px 12px;text-align:left;'>Observación</th>"
            f"</tr></thead>"
            f"<tbody>{rows_html}</tbody></table>"
        )

        sent = 0
        if _RESEND_API_KEY and recipients:
            subject = f"[Alfa] Desvíos detectados — {project_name}"
            for email in recipients:
                _send_email(email, subject, _email_html(f"Desvíos de ejecución — {project_name}", body))
                sent += 1

        warn = "" if sent else ("RESEND_API_KEY no configurada — reporte no enviado por email" if not _RESEND_API_KEY else "Sin destinatarios válidos")
        return self._send_json(200, {"ok": True, "sent": sent, "warn": warn})

    def _proxy_analytics(self, subpath, user):
        """/api/analytics/* -> motor de analisis (libreria dentro del servidor, sin proxy ni puerto aparte).
        Misma forma de pedido y de respuesta que tenia el servicio HTTP: GET /health, POST /analyze, POST /coherence-pack."""
        if not self._exigir(_get_db(), user, "usar_analitica"):
            return
        cuerpo = None
        if self.command == "POST":
            try:
                largo = int(self.headers.get("Content-Length", 0))
            except (ValueError, TypeError):
                largo = 0
            if largo > _MOTOR_MAX_BODY_BYTES:
                # se descarta lo que mande (hasta un tope) para que el cliente alcance a leer la respuesta
                try:
                    self.connection.settimeout(30)
                    restante = min(largo, 4 * _MOTOR_MAX_BODY_BYTES)
                    while restante > 0:
                        trozo = self.rfile.read(min(restante, 1024 * 1024))
                        if not trozo:
                            break
                        restante -= len(trozo)
                except Exception:
                    pass
                finally:
                    try:
                        self.connection.settimeout(None)
                    except Exception:
                        pass
                return self._send_json(413, {"ok": False, "reason": "too_large",
                                             "error": f"El pedido es demasiado grande para analizar "
                                                      f"(máximo {_MOTOR_MAX_BODY_BYTES // (1024 * 1024)} MB)."})
            cuerpo = self._read_json_body(max_bytes=_MOTOR_MAX_BODY_BYTES)
            if cuerpo is None:
                return    # _read_json_body ya respondio (JSON invalido, tiempo de lectura, etc.)
        estado, datos = _llamar_motor(self.command, subpath or "/", cuerpo)
        return self._send_json(estado, datos)

    def _exigir(self, db, user, accion: str, project_id=None, *, doc_type=None, rol_destino=None) -> bool:
        """Unico punto de respuesta de permisos: True si decidir() permite; si no, envia el rechazo
        canonico (401/403/404) y devuelve False. Llamar ANTES de leer el cuerpo o tocar la base."""
        decision = decidir(db, user, accion, project_id, doc_type=doc_type, rol_destino=rol_destino)
        if decision == PERMITIDO:
            return True
        estado, cuerpo = _respuesta_denegada(decision)
        self._send_json(estado, cuerpo)
        return False

    def _exigir_creacion_implicita(self, db, user, proj_id: str) -> bool:
        """Para rutas que crean el proyecto si no existe (snapshot, branding): True solo si el id es valido,
        la identidad puede crear_proyecto y NO es el superadministrador. Si no, 404 sin_acceso (el mismo
        cuerpo que un proyecto ajeno) o 401 sin sesion."""
        decision = decidir(db, user, "crear_proyecto")
        ident = _identidad(user)
        if (decision == PERMITIDO and _is_valid_proj_id(proj_id) and ident is not None and not ident["sa"]):
            return True
        estado, cuerpo = _respuesta_denegada(SIN_SESION if decision == SIN_SESION else SIN_ACCESO)
        self._send_json(estado, cuerpo)
        return False

    @staticmethod
    def _evidence_owned_by_other(db, compound_id: str, proj_id: str) -> bool:
        """True si ese compound_id (clave GLOBAL de evidence_images) ya pertenece a OTRO proyecto."""
        row = db.execute("SELECT project_id FROM evidence_images WHERE compound_id=?", (compound_id,)).fetchone()
        return bool(row) and row["project_id"] != proj_id

    def _send_doc_result(self, result: dict):
        """Responde con el resultado de _doc_write / _doc_resolve: el estado HTTP va en la cabecera y el cuerpo
        queda {ok, reason, error, ...} (sin el campo `status`)."""
        status = result.get("status") or (200 if result.get("ok") else 500)
        body = {k: v for k, v in result.items() if k != "status"}
        if isinstance(body.get("updated_by"), str) and body["updated_by"] in _nombres_superadmin(_get_db()):
            body["updated_by"] = None      # el superadministrador no figura en ninguna salida (quien ve documentos nunca lo es)
        return self._send_json(status, body)

    @staticmethod
    def _doc_public(row, with_content: bool, meta=None) -> dict:
        """Forma publica de una fila de documents para la API. doc_type siempre en mayusculas.
        `meta` = (document.version, codigo derivado) ya calculado (listados con filas ligeras, sin json_data)."""
        if meta is not None and not with_content:
            content = None
            dv = meta[0]
            _c = row["code"]
            codigo = _c if (isinstance(_c, str) and _c.strip()) else meta[1]
        else:
            content = _doc_content(row)
            doc_sec = content.get("document") if isinstance(content, dict) else None
            dv = doc_sec.get("version") if isinstance(doc_sec, dict) else None
            codigo = _row_code(row)
        d = {
            "id": row["id"], "doc_type": str(row["doc_type"] or "").upper(), "code": codigo,
            "title": row["title"], "file_name": row["file_name"], "version": row["version"],
            "doc_version": dv if isinstance(dv, (str, int, float)) and not isinstance(dv, bool) else None,
            "rev": int(row["rev"] or 1), "status": row["status"],
            "created_at": row["created_at"], "updated_at": row["updated_at"], "updated_by": row["updated_by"],
        }
        if with_content:
            d["project_id"] = row["project_id"]
            d["created_by"] = row["created_by"]
            d["content"] = content
            d["json_data"] = row["json_data"]
        return d

    def _api_docs_list(self, proj_id, user):
        db = _get_db()
        if not self._exigir(db, user, "listar_documentos", proj_id):
            return
        _heal_null_codes(db, proj_id)
        rows = db.execute(
            f"SELECT {_DOC_LIGERAS} FROM documents WHERE project_id=? ORDER BY created_at, id", (proj_id,)
        ).fetchall()
        tipos_visibles = _tipos_documento_visibles(user)     # el analista solo ve los protocolos
        if tipos_visibles is not None:
            rows = [r for r in rows if str(r["doc_type"] or "").upper() in tipos_visibles]
        metas = _docs_meta(db, rows)
        docs = [self._doc_public(r, False, metas[r["id"]]) for r in rows]
        nombres_sa = _nombres_superadmin(db)
        for d in docs:
            d["updated_by"] = _enmascarar_actor(d.get("updated_by"), user, nombres_sa)
        por_tipo: dict = {}
        for d in docs:
            por_tipo[d["doc_type"]] = por_tipo.get(d["doc_type"], 0) + 1
        # Estado de firma de cada documento (misma funcion y cache que /firma-status). Sin dato, o con mas de
        # un documento del mismo tipo (Firmas identifica por tipo), firma None.
        est = _firma_estados(proj_id, list(por_tipo))
        for d in docs:
            d["firma"] = est["documentos"].get(d["doc_type"]) if (est["disponible"] and por_tipo[d["doc_type"]] == 1) else None
        return self._send_json(200, {"ok": True, "documents": docs, "firma_disponible": est["disponible"],
                                     "docs_sig": _docs_signature(db, proj_id)})

    def _api_firma_status(self, proj_id, user):
        """GET /api/projects/{id}/firma-status -- estado de aprobacion de cada documento segun Firmas.
        Mismo control de acceso por proyecto que /documents. Firmas caido/invalido -> disponible:false (nunca 500)."""
        db = _get_db()
        if not self._exigir(db, user, "leer_documentos", proj_id):
            return
        if not db.execute("SELECT 1 FROM projects WHERE id=?", (proj_id,)).fetchone():
            return self._send_json(404, {"ok": False, "error": "Proyecto no encontrado"})
        rows = db.execute("SELECT doc_type FROM documents WHERE project_id=?", (proj_id,)).fetchall()
        tipos = sorted({str(r["doc_type"] or "").upper() for r in rows})     # una entrada por tipo, en mayusculas
        est = _firma_estados(proj_id, tipos)
        return self._send_json(200, {"ok": True, **est})

    def _api_people_book(self, proj_id, user):
        """GET /api/projects/{id}/people-book -- firmantes sellados (Firmas) de los documentos APROBADOS cuyo tipo
        tiene un solo documento en Validation. Solo lectura, mismo control de acceso que /documents.
        Sin Firmas o sin respuesta confiable -> {ok, disponible:false, entries:[]} (nunca 500). No registra nombres."""
        db = _get_db()
        if not self._exigir(db, user, "leer_documentos", proj_id):
            return
        if not db.execute("SELECT 1 FROM projects WHERE id=?", (proj_id,)).fetchone():
            return self._send_json(404, {"ok": False, "error": "Proyecto no encontrado"})
        disponible, entries = _personal_firmantes_sellados(db, proj_id)
        if not disponible:
            return self._send_json(200, {"ok": True, "disponible": False, "entries": []})
        return self._send_json(200, {"ok": True, "disponible": True, "entries": entries})

    def _api_personal(self, proj_id, user):
        """GET /api/projects/{id}/personal -- registro de personal DERIVADO (no es un documento): firmantes sellados
        (Firmas, agrupados por persona), involucrados confirmados (datos del proyecto) y propuestos (ejecutores).
        Solo lectura, mismo control de acceso que /documents. Firmas sin respuesta -> disponible:false y, si hay, los
        firmantes de la ultima respuesta buena marcados como desactualizados; nunca se inventa ni se muestra vacio como
        si no hubiera firmas. Sin correos."""
        db = _get_db()
        if not self._exigir(db, user, "leer_documentos", proj_id):
            return
        row = db.execute("SELECT involucrados FROM projects WHERE id=?", (proj_id,)).fetchone()
        if not row:
            return self._send_json(404, {"ok": False, "error": "Proyecto no encontrado"})
        disponible, entradas = _personal_firmantes_sellados(db, proj_id)
        out = {"ok": True, "disponible": bool(disponible), "desactualizado": False, "firmantes": [], "firmantes_a_las": None}
        if disponible:
            firmantes = _personal_agrupar_firmantes(entradas)
            out["firmantes"] = firmantes
            with _PERSONAL_ULTIMO_LOCK:
                _PERSONAL_ULTIMO.pop(proj_id, None)
                while len(_PERSONAL_ULTIMO) >= _PERSONAL_ULTIMO_MAX:
                    _PERSONAL_ULTIMO.popitem(last=False)
                _PERSONAL_ULTIMO[proj_id] = (time.time(), firmantes)
        else:
            with _PERSONAL_ULTIMO_LOCK:
                previo = _PERSONAL_ULTIMO.get(proj_id)
            if previo:
                out["firmantes"], out["firmantes_a_las"], out["desactualizado"] = previo[1], previo[0], True
        claves_firmantes = {_pers_clave(f["nombre"]) for f in out["firmantes"]}
        confirmados = _involucrados_leer(row["involucrados"])
        invol, claves = [], set(claves_firmantes)
        for x in confirmados:
            k = _pers_clave(x["nombre"])
            if k in claves_firmantes:        # quien ya es firmante se muestra una sola vez, como firmante
                continue
            claves.add(k)
            invol.append({"nombre": x["nombre"], "iniciales": _pers_iniciales(x["nombre"]), "rol": x["rol"], "origen": "manual"})
        out["involucrados"] = invol
        out["propuestos"] = _personal_propuestos(db, proj_id, user, claves | {_pers_clave(x["nombre"]) for x in confirmados})
        return self._send_json(200, out)

    def _api_project_set_involucrados(self, proj_id, user):
        """POST /api/projects/{id}/involucrados {involucrados:[{nombre, rol}]} -- reemplaza la lista de involucrados
        (personas que participaron sin firmar). Mismo permiso que editar los datos del proyecto. Validacion en servidor;
        auditoria con el valor anterior y el nuevo. Se sincroniza con Firmas al confirmar (_bridge_sync_project) y con cada documento que se envie."""
        db = _get_db()
        if not self._exigir(db, user, "editar_datos_proyecto", proj_id):
            return
        if self._proyecto_cerrado_rechaza(db, proj_id):
            return
        data = self._read_json_body()
        if data is None:
            return
        if not isinstance(data, dict) or set(data) != {"involucrados"}:
            return self._send_json(400, {"ok": False, "error": "El cuerpo debe traer solo «involucrados»."})
        lista, err = _involucrados_validar(data.get("involucrados"))
        if err:
            return self._send_json(400, {"ok": False, "error": err})
        nuevo = json.dumps(lista, ensure_ascii=False)
        now = time.time()
        try:
            _db_rollback_quiet(db)
            db.execute("BEGIN")
            row = db.execute("SELECT involucrados FROM projects WHERE id=?", (proj_id,)).fetchone()
            if not row:
                db.execute("ROLLBACK")
                return self._send_json(404, {"ok": False, "error": "Proyecto no encontrado"})
            anterior = json.dumps(_involucrados_leer(row["involucrados"]), ensure_ascii=False)
            db.execute("UPDATE projects SET involucrados=?, updated_at=? WHERE id=?", (nuevo, now, proj_id))
            db.execute("""
                INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                VALUES (?, NULL, ?, 'project_involucrados_set', ?, ?, ?)
            """, (proj_id, user.get("u"), "Cambió los involucrados. Antes: " + anterior + " Después: " + nuevo,
                  self._get_client_ip(), now))
            db.execute("COMMIT")
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[DB] Error al guardar involucrados: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno al guardar los involucrados."})
        _bridge_sync_project(proj_id, user, db)
        return self._send_json(200, {"ok": True, "involucrados": lista})

    def _leer_cuerpo_agentes(self, extra=None):
        """Cuerpo JSON de las rutas de agentes. Devuelve el dato, o None si ya se respondio (error de lectura o un JSON
        `null`, que _read_json_body tampoco distingue de un error: aca se contesta 400)."""
        self._respondido = False
        data = self._read_json_body(max_bytes=_AGENTES_MAX_BODY)
        if data is None and not self._respondido:
            self._send_json(400, {"ok": False, "error": "El cuerpo debe ser un objeto JSON.", **(extra or {})})
        return data

    def _api_agente_clasificador_gamp(self, proj_id, user):
        """POST /api/projects/{id}/agentes/clasificador-gamp -- corre el clasificador GAMP y registra la
        corrida. Propone, nunca escribe en el proyecto. Permiso: usar_ia + acceso al proyecto. Mismo limite por minuto,
        interruptor y tope de gasto que /ai/generate. Corre sobre la descripcion guardada en el proyecto; el cuerpo
        se ignora entero (el modelo, el costo, el usuario y la categoria salen siempre del servidor)."""
        db = _get_db()
        if not self._exigir(db, user, "usar_ia"):
            return
        if not self._exigir(db, user, "ver_proyecto", proj_id):
            return
        # Lo cerrado no gasta ni se reclasifica: sin consulta paga en un proyecto cerrado.
        if self._proyecto_cerrado_rechaza(db, proj_id, descartar=True):
            return
        ip = self._get_client_ip()
        if not _rate_limit(_AI_ATTEMPTS, ip, _MAX_AI_PER_MIN):
            return self._send_json(429, {"ok": False, "error": "Demasiadas solicitudes. Esperá un momento antes de volver a intentar."})
        if not _agentes_encendidos():
            return self._send_json(503, {"ok": False, "reason": "agentes_apagados",
                                         "error": "La generación está deshabilitada en este servidor."})
        try:
            consentimiento = _ag_proyecto.estado_consentimiento(db, proj_id)
        except Exception as e:
            print(f"[AGENTES] Error al leer el consentimiento: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno al correr el agente."})
        if not consentimiento["vigente"]:   # falla cerrada: sin consentimiento de la version actual no sale nada
            return self._send_json(403, {"ok": False, "reason": "sin_consentimiento",
                                         "error": "Falta el consentimiento de este proyecto para enviar la descripción del sistema."})
        data = self._leer_cuerpo_agentes({"campo": "descripcion_sistema"})
        if data is None:
            return
        if not isinstance(data, dict):
            return self._send_json(400, {"ok": False, "error": "El cuerpo debe ser un objeto JSON.", "campo": "descripcion_sistema"})
        # La descripcion sale del proyecto (leida una sola vez); lo que venga en el cuerpo se ignora.
        try:
            descripcion = _ag_proyecto.leer_descripcion(db, proj_id)
        except Exception as e:
            print(f"[AGENTES] Error al leer la descripción: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno al correr el agente."})
        if descripcion is None:
            return self._send_json(400, {"ok": False, "reason": "sin_descripcion", "campo": "descripcion_sistema",
                                         "error": "El proyecto no tiene descripción del sistema."})
        agente = _ag_clasificador.AGENTE
        try:
            texto = _ag_contrato.validar_entrada(descripcion)  # antes de descontar del tope: una entrada invalida no cuesta
        except _ag_contrato.ErrorContrato as e:
            # Registrar cada entrada invalida (fila + evento) tiene tope diario por usuario: superado, solo el 400.
            if _budget_take([(f"agent:invalid:user:{user.get('u', '?')}", _budget_periods()[0], _AGENTES_INVALIDAS_POR_DIA)]) is None:
                try:
                    cid = _ag_bitacora.registrar(db, agente=agente, project_id=proj_id, usuario=user.get("u"),
                                                 entrada=descripcion if isinstance(descripcion, str) else "",
                                                 salida=_ag_bitacora.salida_entrada_invalida(e.campo, e.mensaje))
                    self._auditar_corrida(db, user, proj_id, cid, "entrada inválida", None, {}, ip)
                except Exception as ex:
                    print(f"[AGENTES] No se pudo registrar la corrida rechazada: {type(ex).__name__}")
            return self._send_json(400, {"ok": False, "error": e.mensaje, "campo": e.campo})

        def _salida_error(resultado, codigo, mensaje):
            return {"estado": "BORRADOR_PENDIENTE_QA", "resultado": resultado, "categoria_propuesta": None,
                    "respuestas": [], "recorrido": [], "faltantes": [], "apoyo": None,
                    "error": {"codigo": codigo, "mensaje": mensaje, "campos_fallidos": []}, "uso": {}}

        # El proveedor se crea ANTES de descontar del tope: sin clave no se gasta ni se cuenta nada (como /ai/generate).
        try:
            try:
                prov = _ag_proveedor.crear_proveedor(_get_api_key(), config._IS_PROD)
            except _ag_proveedor.ErrorProveedor as e:
                cid = _ag_bitacora.registrar(db, agente=agente, project_id=proj_id, usuario=user.get("u"), entrada=texto,
                                             salida=_salida_error("error_proveedor", e.codigo, e.mensaje))
                self._auditar_corrida(db, user, proj_id, cid, "error_proveedor", None, {}, ip,
                                      motivo=_ag_bitacora.motivo_de(_salida_error("error_proveedor", e.codigo, e.mensaje)))
                return self._send_json(503, {"ok": False, "error": "Servicio de IA no disponible.", "corrida_id": cid})
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[AGENTES] Error al correr el clasificador: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno al correr el agente."})

        # Tope de gasto: mismas tres claves que /ai/generate; se descuenta ANTES de llamar al proveedor.
        day, month = _budget_periods()
        exhausted = _budget_take([
            (f"ai:user:{user.get('u', '?')}", day, _AI_DAILY_LIMIT_PER_USER),
            ("ai", day, _AI_DAILY_LIMIT),
            ("ai", month, _AI_MONTHLY_LIMIT),
        ])
        if exhausted:
            if not _budget_take([("ai:alert", day, 1)]):
                _send_security_alert(
                    "Tope de generaciones alcanzado",
                    f"<p>Se alcanzó un tope de generación (usuario <strong>{_html_mod.escape(str(user.get('u', '?')))}</strong>, "
                    f"IP <code>{_html_mod.escape(ip)}</code>). Los pedidos siguientes se rechazan hasta que cambie el período.</p>")
            return self._send_json(429, {"ok": False, "error": "Se alcanzó el tope de generaciones del período. Avisale al administrador del sistema."})

        try:
            try:
                salida = _ag_clasificador.clasificar(texto, prov)
            except Exception as e:
                print(f"[AGENTES] Error interno en el clasificador: {type(e).__name__}")
                salida = _salida_error("error_interno", "interno", "Error interno del agente.")
            if not _proyecto_existe(db, proj_id):     # se borro mientras el modelo contestaba: sin corrida huerfana
                return self._send_json(404, {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"})
            cid = _ag_bitacora.registrar(db, agente=agente, project_id=proj_id, usuario=user.get("u"), entrada=texto, salida=salida)
            self._auditar_corrida(db, user, proj_id, cid, salida.get("resultado"), salida.get("categoria_propuesta"),
                                  salida.get("uso") or {}, ip, motivo=_ag_bitacora.motivo_de(salida))
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[AGENTES] Error al correr el clasificador: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno al correr el agente."})
        if salida.get("resultado") == "error_proveedor":
            # el codigo queda en la bitacora; al cliente, ningun detalle del proveedor
            return self._send_json(502, {"ok": False, "error": "El servicio de IA no pudo completar la solicitud. Intentá nuevamente más tarde.",
                                         "corrida_id": cid})
        if salida.get("resultado") == "error_interno":
            return self._send_json(500, {"ok": False, "error": "Error interno al correr el agente.", "corrida_id": cid})
        return self._send_json(200, {"ok": True, "corrida_id": cid, **salida, "textos": _textos_guia_agentes()})

    def _auditar_corrida(self, db, user, proj_id, cid, resultado, categoria, uso, ip, motivo=None):
        """Evento `agente_corrida`: que se corrio y cuanto costo. Nunca lleva el texto de la descripcion."""
        vers = uso.get("versiones") or {}
        vi, vg = vers.get("instrucciones") or {}, vers.get("guia") or {}
        if not _auditar(db, user, "agente_corrida", proj_id, None,
                        f"Corrida {cid} del clasificador GAMP: {resultado}{f' (motivo: {motivo})' if motivo else ''}. Categoría propuesta: {categoria or 'ninguna'}. "
                        f"Modelo: {uso.get('modelo') or '-'} (respondió: {uso.get('modelo_respondio') or '-'}). "
                        f"Tokens entrada/salida/caché escritura/caché lectura: {uso.get('tokens_entrada', 0)}/"
                        f"{uso.get('tokens_salida', 0)}/{uso.get('tokens_cache_escritura', 0)}/{uso.get('tokens_cache_lectura', 0)}. "
                        f"Costo USD: {uso.get('costo_usd', 0)}. "
                        f"Versiones: instrucciones {vi.get('legible') or '-'} ({vi.get('huella') or '-'}), "
                        f"guía {vg.get('legible') or '-'} ({vg.get('huella') or '-'}).", ip):
            print(f"[AGENTES] No se pudo auditar la corrida {cid}")

    def _api_agentes_corridas(self, proj_id, user):
        """GET /api/projects/{id}/agentes/corridas -- corridas de agentes de ese proyecto (sin la salida completa)."""
        db = _get_db()
        if not self._exigir(db, user, "leer_documentos", proj_id):
            return
        # ?agente= opcional: solo agentes conocidos (lista cerrada); cualquier otro valor, repetido o vacío -> 400
        pedidos = parse_qs(urlparse(self.path).query, keep_blank_values=True).get("agente")
        agente = None
        if pedidos is not None:
            if len(pedidos) != 1 or pedidos[0] not in (_ag_clasificador.AGENTE, _ag_lector_desc.AGENTE):
                return self._send_json(400, {"ok": False, "campo": "agente", "error": "Agente desconocido."})
            agente = pedidos[0]
        try:
            corridas = _ag_bitacora.listar(db, proj_id, agente=agente)
        except Exception as e:
            print(f"[AGENTES] Error al listar corridas: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno al leer las corridas."})
        return self._send_json(200, {"ok": True, "corridas": corridas})

    def _api_agentes_corrida_uno(self, proj_id, corrida_id, user):
        """GET /api/projects/{id}/agentes/corridas/{corrida} -- una corrida completa con su salida (recorrido, respuestas,
        citas) para que el panel muestre el razonamiento tras recargar. Permiso: leer_documentos. Las citas son fragmentos de la
        descripcion: van solo en esta respuesta, nunca a la consola ni a la auditoria. Una corrida de otro proyecto es un 404."""
        db = _get_db()
        if not self._exigir(db, user, "leer_documentos", proj_id):
            return
        no_hay = {"ok": False, "reason": "corrida_no_encontrada", "error": "Corrida no encontrada"}
        if not re.fullmatch(r"[0-9a-f]{32}", corrida_id):
            return self._send_json(404, no_hay)
        try:
            corrida = _ag_bitacora.obtener(db, corrida_id)
        except Exception as e:
            print(f"[AGENTES] Error al leer la corrida: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno al leer la corrida."})
        if corrida is None or corrida["project_id"] != proj_id:
            return self._send_json(404, no_hay)
        if corrida["agente"] == _ag_lector_desc.AGENTE and not self._exigir_lector(db, user, proj_id):
            return      # las corridas de Reedi se leen con los mismos permisos que la lectura que las produjo
        return self._send_json(200, {"ok": True, "corrida": corrida, "textos": _textos_guia_agentes()})

    def _api_agentes_estado(self, proj_id, user):
        """GET /api/projects/{id}/agentes/estado -- lo primero que pide el panel. Permiso: ver_proyecto. `permitido` es usar_ia
        en este proyecto; `puede` suma agentes encendidos y proveedor disponible. Las secciones de trabajo (descripcion,
        consentimiento, ultima_corrida, topes) solo van a quien tiene permitido; nunca se devuelve el texto de la descripcion."""
        db = _get_db()
        if not self._exigir(db, user, "ver_proyecto", proj_id):
            return
        try:
            permitido = autorizado(db, user, "usar_ia", proj_id)
            encendido = _agentes_encendidos()
            hay_proveedor = _ag_proveedor.disponible(_get_api_key(), config._IS_PROD)
            puede = permitido and encendido and hay_proveedor
            motivo = None if puede else ("sin_permiso" if not permitido else "apagado" if not encendido else "sin_clave")
            resp = {"ok": True, "permitido": permitido, "puede": puede, "motivo_no": motivo,
                    "categoria": _ag_proyecto.categoria_vigente(db, proj_id)}
            resp["mapeador"] = {"habilitado": bool(self._mp_activo()),
                                "procesos": bool(self._mp_activo() and config_agentes.mapeador_procesos_habilitado(config._IS_PROD))}   # MAPEADOR: lo usa la interfaz para mostrar u ocultar la seccion
            if permitido:
                texto = _ag_proyecto.leer_descripcion(db, proj_id)
                cons = _ag_proyecto.estado_consentimiento(db, proj_id)
                corridas = _ag_bitacora.listar(db, proj_id, 1, agente=_ag_clasificador.AGENTE)   # la misma «ultima» que usa la decision
                u = corridas[0] if corridas else None
                resp["descripcion"] = {"presente": bool(texto), "chars": len(texto or ""),
                                       "sha256": _ag_proyecto.huella(texto) if texto else None,
                                       "minimo": config_agentes.DESCRIPCION_MIN, "maximo": config_agentes.DESCRIPCION_MAX,
                                       "origen": _ag_proyecto.leer_origen_descripcion(db, proj_id) if texto else None}
                resp["consentimiento"] = {"dado": cons["dado"], "vigente": cons["vigente"],
                                          "version_actual": _ag_proyecto.CONSENTIMIENTO_VERSION,
                                          "texto": _ag_proyecto.CONSENTIMIENTO_TEXTO,
                                          "usuario": cons["usuario"], "en": cons["en"]}
                resp["ultima_corrida"] = None if u is None else {
                    "id": u["id"], "resultado": u["resultado"], "categoria_propuesta": u["categoria_propuesta"],
                    "entrada_sha256": u["entrada_sha256"], "creado_en": u["creado_en"], "decision": u["decision"]}
                resp["topes"] = {"por_minuto": _MAX_AI_PER_MIN, "por_usuario_dia": _AI_DAILY_LIMIT_PER_USER}
                resp["redactor_urs"] = {"habilitado": bool(_red_rutas.activo(sys.modules[__name__], "URS"))}   # REDACTOR-URS: lo usa la interfaz
                resp["redactores"] = {t: bool(_red_rutas.activo(sys.modules[__name__], t)) for t in config_agentes.TIPOS_REDACTOR}
                resp["lector"] = {"permitido": autorizado(db, user, "editar_ficha", proj_id),
                                  "lectura_habilitada": bool(config_agentes.lector_habilitado(config._IS_PROD))
                                  and self._lector_tablas_ok(),
                                  "levantar_habilitado": bool(config_agentes.lector_habilitado(config._IS_PROD))   # REEDI-PANTALLA
                                  and bool(config_agentes.lector_levantar_habilitado(config._IS_PROD))
                                  and self._lector_tablas_ok() and _ag_lector_lev.tabla_disponible()}
        except Exception as e:
            print(f"[AGENTES] Error al armar el estado: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno al leer el estado de los agentes."})
        return self._send_json(200, resp)

    # ── Ficha del sistema ────────────────────────────────────────────────────────────────────────────
    # Rutas finas: deciden el permiso (siempre antes de leer el cuerpo o tocar la base), juntan los datos del proyecto y
    # delegan en el paquete `ficha`. Texto libre (valores, motivo) nunca va a la consola, a la auditoria ni a la URL.
    _FICHA_MAX_BODY = 128 * 1024
    _RE_FICHA_CLAVE = re.compile(r"^[a-z_]{1,40}([.:][a-z_]{1,40})?$")
    _FICHA_ERROR_INTERNO = "Error interno al leer la ficha."

    def _ficha_reunir(self, db, proj_id):
        """Junta lo que el proyecto ya sabe (solo lectura): {entrada, firmas, vsr_sellado}. Cualquier excepcion sube
        al manejador, que responde 500 sin detalle. No registra nombres de personas ni textos del proyecto."""
        fila = db.execute(
            f"SELECT name, system_name, system_type, cliente, {_pcode_sel()}snapshot_json, gamp_category, gamp_origen, "
            "gamp_decidida_por, gamp_decidida_en FROM projects WHERE id = ?",
            (proj_id,)).fetchone()
        if fila is None:
            raise LookupError("proyecto")
        info = _ag_proyecto._snapshot_como_dict(fila["snapshot_json"]).get("systemInfo")
        proyecto = {"name": fila["name"], "system_name": fila["system_name"], "system_type": fila["system_type"],
                    "cliente": fila["cliente"], "code": fila["code"] if _HAS_PROJECT_CODE else None}
        docs = []
        for r in db.execute("SELECT id, doc_type, code, title, version, rev FROM documents WHERE project_id = ?",
                            (proj_id,)).fetchall():
            tipo = str(r["doc_type"] or "").upper()
            docs.append({"_id": r["id"], "doc_type": tipo, "code": r["code"], "title": r["title"],
                         "version": r["version"], "rev": r["rev"], "json_data": None})
        for d in docs:     # el contenido solo de HLRA y URS, y solo si hay uno (con varios el dato queda pendiente)
            if d["doc_type"] in ("HLRA", "URS") and sum(1 for x in docs if x["doc_type"] == d["doc_type"]) == 1:
                r = db.execute("SELECT json_data FROM documents WHERE id = ? AND project_id = ?",
                               (d["_id"], proj_id)).fetchone()
                d["json_data"] = r["json_data"] if r is not None else None
        for d in docs:
            del d["_id"]
        firmas = _firma_estados(proj_id, sorted({d["doc_type"] for d in docs}))
        firmantes = []
        if firmas["disponible"]:
            ok_firmantes, firmantes = _personal_firmantes_sellados(db, proj_id, estados=firmas)
            if not ok_firmantes:
                firmantes = []
        pruebas = [{"test_id": r["test_id"], "status": r["status"], "finalized": r["finalized"]} for r in db.execute(
            "SELECT test_id, status, finalized FROM test_executions WHERE project_id = ?", (proj_id,)).fetchall()]
        entrada = {"proyecto": proyecto, "system_info": info if isinstance(info, dict) else {},
                   "categoria": _ag_proyecto.categoria_vigente(db, proj_id, fila),
                   "firmas": {"disponible": bool(firmas["disponible"]),
                              "documentos": {t: {"estado": e.get("estado"), "sealed_at": e.get("sealed_at")}
                                             for t, e in firmas["documentos"].items()}},
                   "documentos": docs, "firmantes": firmantes, "pruebas": pruebas}
        return entrada

    @staticmethod
    def _ficha_casos(entrada, tope=None):
        """Codigos de los casos de prueba con ejecucion registrada (los que cuenta `resumen_pruebas`) que una fuente
        `prueba` aceptaria (misma regla que `esquema.es_caso`), ordenados y sin repetir; `tope` limita la cantidad."""
        casos = sorted({p["test_id"].strip() for p in entrada["pruebas"]
                        if isinstance(p.get("test_id"), str) and _fi_esquema.es_caso(p["test_id"].strip())})
        return casos if tope is None else casos[:tope]

    @classmethod
    def _ficha_conocidos(cls, entrada):
        """Que puede citar una fuente verificada: documentos y casos de ESTE proyecto (el cliente de la ficha se suma al aplicar)."""
        return _fi_edicion.Conocidos(documentos=[d["code"] if isinstance(d.get("code"), str) and d["code"].strip() else d["doc_type"]
                                                 for d in entrada["documentos"]],
                                     pruebas=cls._ficha_casos(entrada))

    @staticmethod
    def _ficha_vsr_sellado(prop, entrada):
        """True solo con exactamente un VSR aprobado segun Firmas; None si Firmas no dio dato; False en cualquier otro caso."""
        if not entrada["firmas"]["disponible"]:
            return None
        return prop["estado_propuesto"] is not None

    @staticmethod
    def _ficha_enmascarar(ficha, db, user):
        """Copia de la ficha donde el superadministrador no figura como autor (para quien no lo es)."""
        nombres = _nombres_superadmin(db)
        salida = copy.deepcopy(ficha)
        if not nombres:
            return salida
        datos = [d for area in salida.get("areas", {}).values() for d in area.values()]
        datos += [f for filas in salida.get("listas", {}).values() for f in filas]
        for d in datos:
            if isinstance(d, dict) and isinstance(d.get("origen"), dict) and "por" in d["origen"]:
                d["origen"]["por"] = _enmascarar_actor(d["origen"]["por"], user, nombres)
        return salida

    @staticmethod
    def _ficha_autores(db, usuarios):
        """{usuario: nombre_para_mostrar} solo de los usuarios dados que existen y tienen nombre. Una sola consulta con
        marcadores generados por cantidad (nunca se interpola un valor); el usuario que ya no existe no aparece."""
        unicos = sorted({x for x in usuarios if isinstance(x, str) and x})
        mapa = {}
        for i in range(0, len(unicos), 200):          # lotes: tope de parametros por consulta
            lote = unicos[i:i + 200]
            marcadores = ",".join("?" * len(lote))
            for fila in db.execute(f"SELECT username, display_name FROM users WHERE username IN ({marcadores})", tuple(lote)).fetchall():
                nombre = fila["display_name"]
                if isinstance(nombre, str) and nombre.strip():
                    mapa[fila["username"]] = nombre.strip()
        return mapa

    @staticmethod
    def _ficha_usuarios_de(ficha):
        """Usuarios que figuran como autor (origen.por) en una ficha ya enmascarada."""
        datos = [d for area in ficha.get("areas", {}).values() for d in area.values()]
        datos += [f for filas in ficha.get("listas", {}).values() for f in filas]
        return [d["origen"]["por"] for d in datos
                if isinstance(d, dict) and isinstance(d.get("origen"), dict) and isinstance(d["origen"].get("por"), str)]

    def _api_ficha_get(self, proj_id, user):
        """GET /api/projects/{id}/ficha -- la ficha vigente (o la propuesta si todavia no se guardo ninguna) con sus
        conflictos, indicadores y avisos. Permiso: ver_ficha."""
        db = _get_db()
        if not self._exigir(db, user, "ver_ficha", proj_id):
            return
        try:
            entrada = self._ficha_reunir(db, proj_id)
            prop = _fi_propuesta.armar_propuesta(entrada)
            actual = _fi_almacen.leer_actual(db, proj_id)
            vsr = self._ficha_vsr_sellado(prop, entrada)
            fus = _fi_propuesta.fusionar(actual["datos"] if actual else None, prop["ficha"], vsr_sellado=vsr)
            efectiva = fus["efectiva"]
            valor_estado = efectiva["areas"]["mantenimiento"]["estado_validado"].get("valor")
            propuesta_estado = prop["estado_propuesto"] if valor_estado != "vigente" else None
            puede_confirmar = (propuesta_estado is not None and vsr is True
                               and autorizado(db, user, "confirmar_estado_ficha", proj_id))
            visible = self._ficha_enmascarar(efectiva, db, user)
            resp = {"ok": True, "rev": actual["rev"] if actual else 0, "es_propuesta": fus["es_propuesta"],
                    "ficha": visible, "autores": self._ficha_autores(db, self._ficha_usuarios_de(visible)),
                    "conflictos": fus["conflictos"],
                    "propuesta_hash": _fi_propuesta.huella_propuesta(prop["ficha"]),
                    "indicadores": _fi_propuesta.indicadores(efectiva),
                    "documentos": prop["documentos"], "resumen_pruebas": prop["resumen_pruebas"],
                    "casos_prueba": self._ficha_casos(entrada, 2000),
                    "estado": {"valor": valor_estado, "propuesta": propuesta_estado, "puede_confirmar": puede_confirmar},
                    "firmas": {"disponible": entrada["firmas"]["disponible"]},
                    "avisos": _fi_propuesta.unir_avisos(prop["avisos"], fus["avisos"]),
                    "permisos": {"editar": autorizado(db, user, "editar_ficha", proj_id),
                                 "confirmar_estado": autorizado(db, user, "confirmar_estado_ficha", proj_id)},
                    "esquema": _fi_esquema.catalogo()}
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[FICHA] Error al leer la ficha: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": self._FICHA_ERROR_INTERNO})
        return self._send_json(200, resp)

    def _api_ficha_revisiones(self, proj_id, user):
        """GET /api/projects/{id}/ficha/revisiones -- historial (de la mas nueva a la mas vieja, hasta 200), sin el contenido
        de la ficha. Permiso: ver_ficha."""
        db = _get_db()
        if not self._exigir(db, user, "ver_ficha", proj_id):
            return
        try:
            nombres = _nombres_superadmin(db)
            revs = _fi_almacen.listar(db, proj_id, 200)
            for r in revs:
                r["autor"] = _enmascarar_actor(r["autor"], user, nombres)
            autores = self._ficha_autores(db, [r["autor"] for r in revs])
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[FICHA] Error al leer las revisiones: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": self._FICHA_ERROR_INTERNO})
        return self._send_json(200, {"ok": True, "revisiones": revs, "autores": autores})

    def _api_ficha_propuesta(self, proj_id, user):
        """GET /api/projects/{id}/ficha/propuesta -- lo que el sistema armaria hoy solo con lo que el proyecto ya sabe.
        Permiso: ver_ficha."""
        db = _get_db()
        if not self._exigir(db, user, "ver_ficha", proj_id):
            return
        try:
            prop = _fi_propuesta.armar_propuesta(self._ficha_reunir(db, proj_id))
            resp = {"ok": True, "propuesta": prop, "propuesta_hash": _fi_propuesta.huella_propuesta(prop["ficha"])}
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[FICHA] Error al armar la propuesta: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": self._FICHA_ERROR_INTERNO})
        return self._send_json(200, resp)

    def _ficha_respuesta_error(self, e):
        """ErrorFicha -> respuesta. Por el campo/mensaje: propuesta cambiada y estado sin VSR sellado son 409 (conflicto de
        estado, no un dato mal escrito); todo lo demas es 400. El campo solo se devuelve si tiene forma de clave de la ficha."""
        if e.campo == "propuesta_hash":
            return self._send_json(409, {"ok": False, "reason": "propuesta_cambio", "campo": "propuesta_hash",
                                         "error": "La propuesta cambió mientras editabas. Revisá los cambios y volvé a intentar."})
        if e.campo == "confirmar_estado" and e.mensaje == "vsr_no_sellado":
            return self._send_json(409, {"ok": False, "reason": "vsr_no_sellado", "campo": "confirmar_estado",
                                         "error": "El informe de validación todavía no está aprobado en Omega."})
        if e.campo == "confirmar_estado" and e.mensaje == "ya_vigente":
            return self._send_json(409, {"ok": False, "reason": "ya_vigente", "campo": "confirmar_estado",
                                         "error": "El estado ya figura como vigente."})
        campo = e.campo if isinstance(e.campo, str) and self._RE_FICHA_CLAVE.match(e.campo) else "cuerpo"
        return self._send_json(400, {"ok": False, "campo": campo, "error": e.mensaje})

    def _api_ficha_guardar(self, proj_id, user):
        """POST /api/projects/{id}/ficha -- guarda una revision nueva con concurrencia optimista (base_rev). Permiso:
        editar_ficha (y confirmar_estado_ficha si pide confirmar el estado). El origen de cada dato lo decide el servidor.
        Auditoria: claves de campo, cantidades y huella; nunca valores ni el motivo."""
        db = _get_db()
        # NO se bloquea por proyecto cerrado (decision del dueno): tras el cierre el cliente mantiene la ficha y la lectura de manuales.
        if not self._exigir(db, user, "editar_ficha", proj_id):
            return
        self._respondido = False
        cuerpo = self._read_json_body(max_bytes=self._FICHA_MAX_BODY, api_errors=True, claves_unicas=True,
                                       mensaje_413=f"El cuerpo supera el tamaño máximo de {self._FICHA_MAX_BODY // 1024} KB.")
        if cuerpo is None:
            if not self._respondido:
                self._send_json(400, {"ok": False, "campo": "cuerpo", "error": "El cuerpo debe ser un objeto JSON."})
            return
        quiere_confirmar = isinstance(cuerpo, dict) and cuerpo.get("confirmar_estado") is not None
        if quiere_confirmar and not self._exigir(db, user, "confirmar_estado_ficha", proj_id):
            return
        usuario = user.get("u") if isinstance(user, dict) else None
        if not isinstance(usuario, str) or not usuario:
            return self._send_json(401, {"ok": False, "error": "No autenticado"})
        try:
            c = _fi_edicion.validar_cuerpo(cuerpo)
            es_alta = c["base_rev"] == 0
            # El servidor no inventa motivos: el alta manda el suyo; el primer guardado sin motivo queda como tal, y
            # confirmar el estado exige siempre un motivo escrito por la persona.
            motivo = _fi_esquema.validar_motivo(c["motivo"], obligatorio=(not es_alta) or quiere_confirmar)
            if motivo is None:
                motivo = "Primera versión de la ficha"
        except _fi_esquema.ErrorFicha as e:
            return self._ficha_respuesta_error(e)
        ip = self._get_client_ip()
        try:
            actual = _fi_almacen.leer_actual(db, proj_id)
            rev_actual = actual["rev"] if actual else 0
            if c["base_rev"] != rev_actual:      # una base vieja no gasta una llamada a Firmas
                return self._send_json(409, self._ficha_cuerpo_revision_cambio(rev_actual))
            if quiere_confirmar and _firma_remoto(proj_id, fresh=True) is None:
                # sin dato fresco de Firmas nunca se confirma (lo que sigue lee de ese mismo resultado ya guardado)
                return self._send_json(409, {"ok": False, "reason": "firmas_no_disponible", "campo": "confirmar_estado",
                                             "error": "No se pudo consultar a Omega. Probá de nuevo en un momento."})
            entrada = self._ficha_reunir(db, proj_id)
            prop = _fi_propuesta.armar_propuesta(entrada)
            vsr = self._ficha_vsr_sellado(prop, entrada)
            fus = _fi_propuesta.fusionar(actual["datos"] if actual else None, prop["ficha"], vsr_sellado=vsr)
            ph = _fi_propuesta.huella_propuesta(prop["ficha"])
            ahora = time.time()
            res = _fi_edicion.aplicar(
                fus["efectiva"], fus["conflictos"], c, usuario=usuario, ahora=ahora, es_alta=es_alta,
                propuesta=prop["ficha"], propuesta_hash_actual=ph, conocidos=self._ficha_conocidos(entrada))
            ficha, cambiados = res
            campos = list(cambiados)
            if quiere_confirmar:
                ficha = _fi_edicion.confirmar_estado(ficha, usuario=usuario, ahora=ahora, vsr_sellado=vsr,
                                                     estado_propuesto=prop["estado_propuesto"])
                campos.append("mantenimiento.estado_validado")
            elif not res.cambio and not es_alta:
                return self._send_json(400, {"ok": False, "campo": "cambios", "error": "No hay cambios para guardar."})
            _db_rollback_quiet(db)   # guardar va SIN transaccion abierta (autocommit): ver ficha/almacen.guardar
            try:
                nueva = _fi_almacen.guardar(db, proj_id, c["base_rev"], ficha, motivo=motivo, autor=usuario,
                                            campos_cambiados=campos)
            except ValueError:
                return self._send_json(400, {"ok": False, "campo": "ficha",
                                             "error": "La ficha supera el tamaño máximo permitido."})
            if nueva is None:
                return self._send_json(409, self._ficha_cuerpo_revision_cambio(_fi_almacen.rev_actual(db, proj_id)))
            campos_audit = [k for k in campos if self._RE_FICHA_CLAVE.match(k)]   # solo claves de la ficha, nunca texto
            listado = ", ".join(campos_audit[:12]) + (f" y {len(campos_audit) - 12} más" if len(campos_audit) > 12 else "") if campos_audit else "ninguno"
            detalle = (f"Revisión {nueva}. Campos: {listado}. Motivo: {len(motivo)} caracteres. "
                       f"Huella {_fi_almacen.huella_datos(ficha)[:12]}.")
            # La revision guardada es el registro completo; la auditoria es secundaria: se reintenta una vez y, si
            # vuelve a fallar, se responde 200 con auditoria_pendiente y una linea conciliable (ids, nunca texto libre).
            filas = [("ficha_guardada", detalle)]
            if quiere_confirmar:
                filas.append(("ficha_estado_confirmado", f"Revisión {nueva}. Estado: vigente."))
            pendiente = False
            for accion, texto in filas:
                if not (_auditar(db, user, accion, proj_id, None, texto, ip)
                        or _auditar(db, user, accion, proj_id, None, texto, ip)):
                    pendiente = True
                    print(f"[FICHA] auditoria pendiente accion={accion} project_id={proj_id} rev={nueva} usuario={usuario}")
            if pendiente:
                return self._send_json(200, {"ok": True, "rev": nueva, "auditoria_pendiente": True})
        except _fi_esquema.ErrorFicha as e:
            return self._ficha_respuesta_error(e)
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[FICHA] Error al guardar la ficha: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno al guardar la ficha."})
        return self._send_json(200, {"ok": True, "rev": nueva})

    # ── Lector de manuales (etapa 1): el navegador convierte el PDF; el servidor registra y reduce el texto ──────────
    _LECTOR_ERROR_INTERNO = "Error interno del lector de manuales."
    _LECTOR_NO_DOC = {"ok": False, "reason": "documento_no_encontrado", "error": "Documento no encontrado"}
    _LECTOR_CONFLICTOS = {
        "codigo_repetido": "Ya hay un documento con ese código en este proyecto.",
        "codigo_en_ficha": "Ese código ya figura en «Documentos del cliente» de la ficha. Usá otro código para esta carga (por ejemplo, con la versión).",
        "codigo_de_documento": "Ese código es el de un documento del proyecto. Usá otro.",
        "tope_documentos": f"El proyecto ya tiene {_ag_lector_docs.MAX_DOCUMENTOS} manuales cargados."}

    def _exigir_lector(self, db, user, proj_id) -> bool:
        """usar_ia (global), luego acceso al proyecto, luego editar_ficha. Falla cerrada: el primero que niega responde."""
        return (self._exigir(db, user, "usar_ia") and self._exigir(db, user, "ver_proyecto", proj_id)
                and self._exigir(db, user, "editar_ficha", proj_id))

    @staticmethod
    def _lector_codigos_del_proyecto(db, proj_id) -> set:
        """Claves de codigo de los documentos GxP del proyecto (documents.code y documents.doc_type)."""
        claves = set()
        for f in db.execute("SELECT code, doc_type FROM documents WHERE project_id = ?", (proj_id,)).fetchall():
            for v in (f["code"], f["doc_type"]):
                c = _fi_edicion.clave_codigo(v)
                if c:
                    claves.add(c)
        return claves

    @staticmethod
    def _lector_codigos_en_ficha(db, proj_id) -> set:
        actual = _fi_almacen.leer_actual(db, proj_id)     # None si la ficha nunca se guardo
        return _ag_lector_docs.codigos_en_ficha(actual["datos"] if actual else None)

    @staticmethod
    def _lector_con_ficha(doc, en_ficha) -> dict:
        return {**doc, "en_ficha": _fi_edicion.clave_codigo(doc["codigo"]) in en_ficha}

    def _lector_error_interno(self, db, e, donde):
        _db_rollback_quiet(db)
        print(f"[LECTOR] Error {donde}: {type(e).__name__}")      # nunca el mensaje: podria traer texto del manual
        return self._send_json(500, {"ok": False, "error": self._LECTOR_ERROR_INTERNO})

    @staticmethod
    def _lector_resumen_propuesta(lec) -> dict:
        return {"id": lec["id"], "estado": lec["estado"], "creado_en": lec["creado_en"],
                "afirmaciones": len((lec["salida"] or {}).get("afirmaciones") or [])}

    def _api_lector_documentos_listar(self, proj_id, user):
        """GET /api/projects/{id}/lector/documentos -- documentos registrados, textos de autorizacion y limites.
        Permisos: usar_ia, ver_proyecto, editar_ficha. Nunca devuelve texto de un manual (el servidor no lo guarda)."""
        db = _get_db()
        if not self._exigir_lector(db, user, proj_id):
            return
        try:
            en_ficha = self._lector_codigos_en_ficha(db, proj_id)
            docs = [self._lector_con_ficha(d, en_ficha) for d in _ag_lector_docs.listar(db, proj_id)]
            for d in docs:
                ultima = _ag_lector_lect.ultima_de_documento(db, proj_id, d["id"], "descripcion") if _ag_lector_lect.tabla_disponible() else None
                d["ultima_propuesta"] = None if ultima is None else self._lector_resumen_propuesta(ultima)
                lista = None if ultima is None else (
                    ultima if ultima["estado"] == "lista" else _ag_lector_lect.ultima_lista_de_documento(db, proj_id, d["id"], "descripcion"))
                d["ultima_lista"] = None if lista is None else self._lector_resumen_propuesta(lista)
                sel = _ag_lector_sel.obtener(db, proj_id, d["id"]) if _ag_lector_sel.tabla_disponible() else None
                largo = None if sel is None else sel.get("largo_mensaje")
                costos = _ag_lector_lect.costos(_ag_lector_desc.AGENTE, config_agentes.modelo_de(_ag_lector_desc.AGENTE), largo) \
                    if largo is not None else {"estimado_usd": None, "techo_usd": None}
                d["estimado_usd"], d["techo_usd"] = costos["estimado_usd"], costos["techo_usd"]
            autores = self._ficha_autores(db, [d["autorizado_por"] for d in docs])
            resp = {"ok": True, "documentos": docs, "autores": autores,
                    "autorizacion": {"texto": _ag_lector_docs.AUTORIZACION_TEXTO, "version": _ag_lector_docs.AUTORIZACION_VERSION},
                    "rotulo": _LECTOR_ROTULO,
                    "lectura": self._lector_estado_lectura(db, proj_id),
                    "limites": {"pdf_max_bytes": _ag_lector_docs.PDF_MAX_BYTES, "max_paginas": _ag_lector_docs.MAX_PAGINAS,
                                "tope_caracteres": _ag_lector_red.TOPE_CARACTERES,
                                "max_car_pagina": _ag_lector_entrada.MAX_CAR_PAGINA,
                                "max_car_total": _ag_lector_entrada.MAX_CAR_TOTAL,
                                "motivo_min": _fi_esquema.MOTIVO_MIN, "motivo_max": _fi_esquema.MOTIVO_MAX,
                                "max_documentos": _ag_lector_docs.MAX_DOCUMENTOS,
                                "codigo": "^[A-Za-z0-9][A-Za-z0-9._-]{2,39}$"}}
        except Exception as e:
            return self._lector_error_interno(db, e, "al listar los documentos")
        return self._send_json(200, resp)

    def _lector_registrar(self, db, proj_id, datos, usuario):
        """Alta con el tope de documentos serializado por proyecto: la fila del proyecto se toma dentro de la transaccion
        (en SQLite BEGIN IMMEDIATE ya serializa a quien escribe; en PostgreSQL, READ COMMITTED, el COUNT de la alta no
        bloquea y dos altas con codigos distintos pasarian el tope). Si algo falla se deshace todo."""
        _db_rollback_quiet(db)
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute("UPDATE projects SET updated_at = updated_at WHERE id = ?", (proj_id,))
            doc = _ag_lector_docs.registrar(db, proj_id, datos, usuario=usuario)
            db.execute("COMMIT")
            return doc
        except BaseException:
            _db_rollback_quiet(db)
            raise

    @staticmethod
    def _lector_auditar(db, user, proj_id, doc_id, filas, ip) -> bool:
        """Registra los eventos del lector (accion, detalle) con un reintento. True si alguno quedo sin registrar: la
        respuesta lo avisa y el log lleva solo ids, nunca texto libre."""
        pendiente = False
        usuario = user.get("u") if isinstance(user, dict) else None
        for accion, texto in filas:
            if not (_auditar(db, user, accion, proj_id, None, texto, ip)
                    or _auditar(db, user, accion, proj_id, None, texto, ip)):
                pendiente = True
                print(f"[LECTOR] auditoria pendiente accion={accion} project_id={proj_id} documento={doc_id} usuario={usuario}")
        return pendiente

    def _api_lector_documento_alta(self, proj_id, user):
        """POST /api/projects/{id}/lector/documentos -- da de alta un manual (datos que calculo el navegador) con la
        autorizacion de uso. Permisos: usar_ia, ver_proyecto, editar_ficha. La auditoria lleva ids, codigo, paginas,
        bytes y huella; nunca titulo, version ni nombre de archivo."""
        db = _get_db()
        # NO se bloquea por proyecto cerrado (decision del dueno): tras el cierre el cliente mantiene la ficha y la lectura de manuales.
        if not self._exigir_lector(db, user, proj_id):
            return
        self._respondido = False
        cuerpo = self._read_json_body(max_bytes=_AGENTES_MAX_BODY, api_errors=True, claves_unicas=True,
                                       mensaje_413=f"El cuerpo supera el tamaño máximo de {_AGENTES_MAX_BODY // 1024} KB.")
        if cuerpo is None:
            if not self._respondido:
                self._send_json(400, {"ok": False, "campo": "cuerpo", "error": "El cuerpo debe ser un objeto JSON."})
            return
        usuario = user.get("u") if isinstance(user, dict) else None
        if not isinstance(usuario, str) or not usuario:
            return self._send_json(401, {"ok": False, "error": "No autenticado"})
        try:
            try:
                datos = _ag_lector_docs.validar_alta(cuerpo)
            except _ag_lector_docs.ErrorLector as e:
                return self._send_json(400, {"ok": False, "campo": e.campo, "error": e.mensaje})
            clave = _fi_edicion.clave_codigo(datos["codigo"])
            razon = _ag_lector_docs.conflicto_de_codigo(
                clave, en_ficha=self._lector_codigos_en_ficha(db, proj_id),
                del_proyecto=self._lector_codigos_del_proyecto(db, proj_id))
            if razon is None:
                try:
                    doc = self._lector_registrar(db, proj_id, datos, usuario)
                except _ag_lector_docs.ErrorLector as e:
                    razon = e.razon if e.razon in self._LECTOR_CONFLICTOS else None
                    if razon is None:
                        return self._send_json(e.estado, {"ok": False, "campo": e.campo, "error": e.mensaje})
            if razon is not None:
                return self._send_json(409, {"ok": False, "reason": razon, "campo": "codigo",
                                             "error": self._LECTOR_CONFLICTOS[razon]})
            ip = self._get_client_ip()
            filas = [("lector_autorizacion",
                      f"Autorización de uso y envío al proveedor de IA del documento {doc['id']}, código {doc['codigo']} "
                      f"(texto {_ag_lector_docs.AUTORIZACION_VERSION})."),
                     ("lector_documento_alta",
                      f"Alta del documento {doc['id']}, código {doc['codigo']}: {doc['paginas']} páginas, "
                      f"{doc['tamano_bytes']} bytes, huella {doc['huella_archivo'][:12]} (recibida del navegador).")]
            pendiente = self._lector_auditar(db, user, proj_id, doc["id"], filas, ip)
            resp = {"ok": True, "documento": {**doc, "en_ficha": False}}
            if pendiente:
                resp["auditoria_pendiente"] = True
        except Exception as e:
            return self._lector_error_interno(db, e, "al dar de alta el documento")
        return self._send_json(200, resp)

    def _api_lector_reducir(self, proj_id, documento_id, user):
        """POST /api/projects/{id}/lector/documentos/{doc}/reducir -- reduce el texto de un manual ya registrado y dado de
        alta en la ficha. Nada del texto se guarda, se audita ni se imprime. Limite por usuario y minuto.
        Toda respuesta temprana (posterior a los permisos) descarta antes el cuerpo, con tope de bytes y de tiempo: si el
        servidor cierra con datos sin leer, el navegador puede perder la respuesta."""
        db = _get_db()
        if not self._exigir_lector(db, user, proj_id):
            return
        if not isinstance(documento_id, str) or not re.fullmatch(r"[0-9a-f]{32}", documento_id):
            self._descartar_cuerpo()
            return self._send_json(404, self._LECTOR_NO_DOC)
        usuario = user.get("u") if isinstance(user, dict) else None
        if not isinstance(usuario, str) or not usuario:
            return self._send_json(401, {"ok": False, "error": "No autenticado"})
        if not _LECTOR_SEMAFORO.acquire(blocking=False):      # antes del limite por minuto: un "ocupado" no gasta cupo
            self._descartar_cuerpo()
            return self._send_json(429, {"ok": False, "reason": "ocupado",
                                         "error": "Hay otras reducciones en curso. Probá en unos segundos."})
        temprana = None          # (estado, cuerpo) de una respuesta temprana: el cuerpo se descarta con la plaza ya liberada
        cuerpo_sin_leer = True   # un 500 anterior a leer el cuerpo tambien lo descarta
        try:
            if not _rate_limit(_LECTOR_ATTEMPTS, "u:" + usuario, _LECTOR_REDUCIR_POR_MIN):
                temprana = (429, {"ok": False, "reason": "limite",
                                  "error": "Hiciste muchas reducciones seguidas. Esperá un minuto."})
            else:
                try:
                    doc = _ag_lector_docs.obtener(db, proj_id, documento_id)
                    if doc is None:
                        temprana = (404, self._LECTOR_NO_DOC)
                    elif doc["retirado"]:
                        temprana = (409, {"ok": False, "reason": "retirado", "error": "El documento fue retirado."})
                    elif _fi_edicion.clave_codigo(doc["codigo"]) not in self._lector_codigos_en_ficha(db, proj_id):
                        temprana = (409, {"ok": False, "reason": "sin_alta_en_ficha",
                                          "error": "Primero hay que dar de alta el documento en «Documentos del cliente» de la ficha."})
                    else:
                        self._respondido = False
                        cuerpo = self._read_json_body(max_bytes=_LECTOR_MAX_BODY, api_errors=True, claves_unicas=True,
                                                       mensaje_413="El texto del manual supera los 4 MB que se pueden procesar.",
                                                       plazo_total=_LECTOR_LECTURA_MAX_S,
                                                       mensaje_lento="La carga del texto tardó demasiado. Probá de nuevo.")
                        cuerpo_sin_leer = False
                        if cuerpo is None:
                            if not self._respondido:
                                self._send_json(400, {"ok": False, "campo": "cuerpo", "error": "El cuerpo debe ser un objeto JSON."})
                            return
                        try:
                            entrada = _ag_lector_entrada.validar(cuerpo, doc["paginas"])
                        except _ag_lector_entrada.ErrorEntrada as e:
                            if e.razon:
                                return self._send_json(422, {"ok": False, "reason": e.razon, "error": e.mensaje})
                            return self._send_json(400, {"ok": False, "campo": e.campo, "error": e.mensaje})
                        finally:
                            del cuerpo
                        salida = _ag_lector_red.reducir(entrada)
                        huella_entrada = _ag_lector_sel.huella_entrada(entrada)
                        seleccion_guardada = (_ag_lector_sel.vigente_para(
                            _ag_lector_sel.obtener(db, proj_id, documento_id), huella_entrada, salida["version_reduccion"])
                            if _ag_lector_sel.tabla_disponible() else None)
                        del entrada
                except Exception as e:
                    if cuerpo_sin_leer:
                        self._descartar_cuerpo()
                    return self._lector_error_interno(db, e, "al reducir el manual")
        finally:
            _LECTOR_SEMAFORO.release()
        if temprana is not None:
            self._descartar_cuerpo()
            return self._send_json(*temprana)
        # Evento sin texto libre: ni titulos de secciones ni texto del manual, solo codigo y numeros.
        texto = (f"Reducción del documento {documento_id}, código {doc['codigo']}: {doc['paginas']} páginas, "
                 f"{len(salida['secciones'])} secciones, {salida['resumen']['caracteres_elegidos']} caracteres en la "
                 f"selección propuesta (reducción {salida['version_reduccion']['legible']}).")
        resp = {"ok": True, "documento_id": documento_id, "rotulo": _LECTOR_ROTULO, **salida,
                "huella_entrada": huella_entrada, "seleccion_guardada": seleccion_guardada}
        try:
            if self._lector_auditar(db, user, proj_id, documento_id, [("lector_reduccion", texto)], self._get_client_ip()):
                resp["auditoria_pendiente"] = True
        except Exception as e:
            return self._lector_error_interno(db, e, "al registrar la reducción")
        return self._send_json(200, resp)

    # ── Reedi (lector, etapa 2): seleccion de secciones, propuesta de descripcion, relectura y aceptacion ──────────
    _LECTOR_NO_LECTURA = {"ok": False, "reason": "lectura_no_encontrada", "error": "Lectura no encontrada"}
    _LECTOR_ACEPTAR_CLAVES = frozenset(("afirmaciones", "texto", "descripcion_vista_sha256", "reemplazar"))
    _LECTOR_ACEPTAR_CORTA = "La descripción necesita al menos 200 caracteres. Completala antes de aceptar."
    _LECTOR_ERROR_PROVEEDOR = "El servicio de IA no pudo completar la lectura. Lo gastado cuenta para el tope del proyecto."
    _LECTOR_ERROR_CONTRATO = "El modelo no devolvió una propuesta con el formato pedido. Lo gastado cuenta para el tope del proyecto."
    _LECTOR_SIN_AFIRMACIONES = ("Reedi no encontró en las secciones elegidas nada que pueda respaldar con una cita del manual. "
                                "Lo gastado cuenta para el tope del proyecto. Probá con otras secciones.")

    @staticmethod
    def _lector_tablas_ok() -> bool:
        return _ag_lector_lect.tabla_disponible() and _ag_lector_sel.tabla_disponible()

    def _lector_estado_lectura(self, db, proj_id) -> dict:
        """Lo que la pantalla necesita para decidir si ofrece leer: interruptores, modelo, tope y gasto del proyecto. Nunca
        lleva claves ni texto del manual. `motivo_no` es el primero que impide leer (None si se puede)."""
        agente = _ag_lector_desc.AGENTE
        encendido = bool(_agentes_encendidos())
        habilitada = bool(config_agentes.lector_habilitado(config._IS_PROD)) and self._lector_tablas_ok()
        modelo = config_agentes.modelo_de(agente)
        tope = _ag_lector_lect.tope_usd()
        g = (_ag_lector_lect.gasto(db, proj_id) if _ag_lector_lect.tabla_disponible()
             else {"gastado_usd": 0.0, "reservado_usd": 0.0})
        saldo = None if tope is None else max(0.0, round(tope - g["gastado_usd"] - g["reservado_usd"], 6))
        if not encendido:
            motivo = "apagado"
        elif not habilitada:
            motivo = "lector_no_habilitado"
        elif tope is None:
            motivo = "tope_mal_configurado"
        elif not _ag_proveedor.disponible(_get_api_key(), config._IS_PROD):
            motivo = "sin_clave"
        else:
            motivo = None
        p_entrada, p_salida = config_agentes.MODELOS[modelo]
        return {"encendido": encendido, "habilitada": habilitada, "modelo": modelo, "tope_usd": tope,
                "levantar_habilitado": habilitada and bool(config_agentes.lector_levantar_habilitado(config._IS_PROD)) and _ag_lector_lev.tabla_disponible(),   # REEDI-PANTALLA
                "gastado_usd": g["gastado_usd"], "reservado_usd": g["reservado_usd"], "saldo_usd": saldo,
                "estimacion": {"car_por_token": config_agentes.CAR_POR_TOKEN_ESTIMADO,
                               "tokens_sistema": config_agentes.TOKENS_SISTEMA_ESTIMADO,
                               "tokens_salida": config_agentes.TOKENS_SALIDA_TIPICOS[agente],
                               "precio_entrada": p_entrada, "precio_salida": p_salida},
                "motivo_no": motivo}

    def _lector_transaccion_proyecto(self, db, proj_id, funcion):
        """BEGIN IMMEDIATE + UPDATE de la fila del proyecto (serializa a los que reservan, tambien en PostgreSQL) +
        funcion(db) + COMMIT. Ante cualquier error deshace todo, salvo que el tope rechace la reserva: ahi no se inserto
        nada y lo que se cerro por vencido (cobrado) queda cerrado."""
        _db_rollback_quiet(db)
        db.execute("BEGIN IMMEDIATE")
        try:
            if db.execute("UPDATE projects SET updated_at = updated_at WHERE id = ?", (proj_id,)).rowcount == 0:
                raise _ag_lector_lect.ErrorLectura("sin_acceso", "Proyecto no encontrado", estado=404)   # se borro mientras tanto
            res = funcion(db)
            db.execute("COMMIT")
            return res
        except _ag_lector_lect.ErrorLectura as e:
            if e.razon == "tope_proyecto":
                try:
                    db.execute("COMMIT")
                except Exception:
                    _db_rollback_quiet(db)
            else:
                _db_rollback_quiet(db)       # PostgreSQL: la violacion de unicidad aborto la transaccion
            raise
        except BaseException:
            _db_rollback_quiet(db)
            raise

    def _lector_respuesta_seleccion(self, e):
        """Error de la seleccion -> respuesta. tope/siempre: 422 con `reason`; documento: 404; el resto 400 con `campo`."""
        if e.razon:
            return self._send_json(422, {"ok": False, "reason": e.razon, "error": e.mensaje})
        if e.campo == "documento":
            return self._send_json(404, self._LECTOR_NO_DOC)
        return self._send_json(400, {"ok": False, "campo": e.campo, "error": e.mensaje})

    def _lector_preparar(self, db, proj_id, documento_id, usuario, limite="sel"):
        """Semaforo (2 a la vez en todo el servidor) + limite por usuario y minuto + documento (404, 409 retirado, 409
        sin_alta_en_ficha) + cuerpo (4 MB, plazo de 60 s) + validacion + reduccion + ids elegidos + texto por pagina.
        Devuelve {"doc","reduccion","huella_entrada","secciones","paginas"} o None si ya respondio. Libera el semaforo al
        salir (el llamado al modelo no lo retiene). Toda respuesta anterior a leer el cuerpo lo descarta antes, ya fuera
        del semaforo."""
        if not _LECTOR_SEMAFORO.acquire(blocking=False):      # antes del limite por minuto: un "ocupado" no gasta cupo
            self._descartar_cuerpo()
            self._send_json(429, {"ok": False, "reason": "ocupado", "error": "Hay otras lecturas en curso. Probá en unos segundos."})
            return None
        temprana = None
        listo = None
        cuerpo_sin_leer = True      # un 500 anterior a leer el cuerpo lo descarta (despues ya no hay nada que descartar)
        try:
            if not _rate_limit(_LECTOR_ATTEMPTS, f"{limite}:" + usuario, _LECTOR_REDUCIR_POR_MIN):
                temprana = (429, {"ok": False, "reason": "limite", "error": "Hiciste muchas lecturas seguidas. Esperá un minuto."})
            else:
                try:
                    doc = _ag_lector_docs.obtener(db, proj_id, documento_id)
                    if doc is None:
                        temprana = (404, self._LECTOR_NO_DOC)
                    elif doc["retirado"]:
                        temprana = (409, {"ok": False, "reason": "retirado", "error": "El documento fue retirado."})
                    elif _fi_edicion.clave_codigo(doc["codigo"]) not in self._lector_codigos_en_ficha(db, proj_id):
                        temprana = (409, {"ok": False, "reason": "sin_alta_en_ficha",
                                          "error": "Primero hay que dar de alta el documento en «Documentos del cliente» de la ficha."})
                    else:
                        self._respondido = False
                        cuerpo = self._read_json_body(max_bytes=_LECTOR_MAX_BODY, api_errors=True, claves_unicas=True,
                                                       mensaje_413="El texto del manual supera los 4 MB que se pueden procesar.",
                                                       plazo_total=_LECTOR_LECTURA_MAX_S,
                                                       mensaje_lento="La carga del texto tardó demasiado. Probá de nuevo.")
                        cuerpo_sin_leer = False
                        if cuerpo is None:
                            if not self._respondido:
                                self._send_json(400, {"ok": False, "campo": "cuerpo", "error": "El cuerpo debe ser un objeto JSON."})
                            return None
                        try:
                            parte, ids = _ag_lector_sel.separar_cuerpo(cuerpo)
                            entrada = _ag_lector_entrada.validar(parte, doc["paginas"])
                        except _ag_lector_sel.ErrorSeleccion as e:
                            self._lector_respuesta_seleccion(e)
                            return None
                        except _ag_lector_entrada.ErrorEntrada as e:
                            if e.razon:
                                self._send_json(422, {"ok": False, "reason": e.razon, "error": e.mensaje})
                            else:
                                self._send_json(400, {"ok": False, "campo": e.campo, "error": e.mensaje})
                            return None
                        finally:
                            del cuerpo
                        reduccion = _ag_lector_red.reducir(entrada)
                        try:
                            secciones = _ag_lector_sel.validar_ids(reduccion, ids)
                        except _ag_lector_sel.ErrorSeleccion as e:
                            self._lector_respuesta_seleccion(e)
                            return None
                        paginas = _ag_lector_sel.paginas_de_seleccion(entrada, secciones)
                        huella = _ag_lector_sel.huella_entrada(entrada)
                        del entrada
                        if not paginas:
                            self._send_json(400, {"ok": False, "campo": "secciones",
                                                  "error": "Las secciones elegidas no tienen texto para leer."})
                            return None
                        listo = {"doc": doc, "reduccion": reduccion, "huella_entrada": huella, "secciones": secciones,
                                 "paginas": paginas}
                except Exception as e:
                    # el 500 no deja el cuerpo sin leer: si falla antes de leerlo, se descarta (con su tope y su plazo)
                    if cuerpo_sin_leer:
                        self._descartar_cuerpo()
                    self._lector_error_interno(db, e, "al preparar la lectura")
                    return None
        finally:
            _LECTOR_SEMAFORO.release()
        if temprana is not None:
            self._descartar_cuerpo()
            self._send_json(*temprana)
            return None
        return listo

    def _lector_guardar_seleccion(self, db, user, proj_id, prep, usuario, ip, siempre_auditar, largo_mensaje=None):
        """Guarda la seleccion (solo ids, paginas, caracteres y huellas) y deja el evento `lector_seleccion`: siempre al
        guardar desde la pantalla de seleccion; al proponer, solo si cambio. Devuelve (seleccion, auditoria_pendiente)."""
        doc, red = prep["doc"], prep["reduccion"]
        antes = _ag_lector_sel.obtener(db, proj_id, doc["id"])
        sel = _ag_lector_sel.guardar(db, proj_id, doc["id"], huella_entrada=prep["huella_entrada"],
                                     version_reduccion=red["version_reduccion"], secciones=prep["secciones"], usuario=usuario,
                                     largo_mensaje=largo_mensaje)
        cambio = (antes is None or antes["ids"] != sel["ids"] or antes["huella_entrada"] != sel["huella_entrada"]
                  or antes["version_reduccion"] != sel["version_reduccion"])
        pendiente = False
        if siempre_auditar or cambio:
            pendiente = self._lector_auditar(
                db, user, proj_id, doc["id"],
                [("lector_seleccion", f"Selección del documento {doc['id']} guardada: {len(sel['ids'])} secciones, "
                                      f"{sel['caracteres']} caracteres (reducción {sel['version_reduccion']['legible']}).")], ip)
        return sel, pendiente

    def _api_lector_seleccion(self, proj_id, documento_id, user):
        """POST /api/projects/{id}/lector/documentos/{doc}/seleccion {paginas, marcadores, secciones} -- guarda las secciones
        elegidas (ids, paginas, caracteres y huellas; nunca texto ni titulos). Anda con los agentes apagados. Permisos:
        usar_ia, ver_proyecto, editar_ficha. El servidor vuelve a reducir el texto recibido y comprueba los ids."""
        db = _get_db()
        if not self._exigir_lector(db, user, proj_id):
            return
        if not isinstance(documento_id, str) or not re.fullmatch(r"[0-9a-f]{32}", documento_id):
            self._descartar_cuerpo()
            return self._send_json(404, self._LECTOR_NO_DOC)
        usuario = user.get("u") if isinstance(user, dict) else None
        if not isinstance(usuario, str) or not usuario:
            return self._send_json(401, {"ok": False, "error": "No autenticado"})
        if not self._lector_tablas_ok():
            self._descartar_cuerpo()
            return self._send_json(503, {"ok": False, "reason": "lector_no_habilitado",
                                         "error": "La lectura con Reedi todavía no está habilitada en este servidor."})
        prep = self._lector_preparar(db, proj_id, documento_id, usuario, "sel")
        if prep is None:
            return
        try:
            mensaje = _ag_lector_desc.mensaje_usuario(prep["doc"]["codigo"], prep["paginas"])
            sel, pendiente = self._lector_guardar_seleccion(db, user, proj_id, prep, usuario, self._get_client_ip(), True,
                                                            largo_mensaje=len(mensaje))
            modelo = config_agentes.modelo_de(_ag_lector_desc.AGENTE)
            resp = {"ok": True,
                    "seleccion": {"ids": sel["ids"], "caracteres": sel["caracteres"], "guardada_por": sel["guardada_por"],
                                  "guardada_en": sel["guardada_en"]},
                    **_ag_lector_lect.costos(_ag_lector_desc.AGENTE, modelo, len(mensaje))}
            if pendiente:
                resp["auditoria_pendiente"] = True
        except _ag_lector_sel.ErrorSeleccion as e:
            return self._lector_respuesta_seleccion(e)
        except Exception as e:
            return self._lector_error_interno(db, e, "al guardar la selección")
        return self._send_json(200, resp)

    def _lector_cerrar_cobrando(self, db, lectura_id, reserva):
        """Ultimo recurso tras una falla no prevista con la reserva tomada: se cierra como fallida cobrando la reserva
        entera (no hace nada si ya estaba cerrada). Si ni eso se puede, la reserva vence sola a los 15 minutos."""
        try:
            return _ag_lector_lect.cerrar(db, lectura_id, estado="fallida", costo_usd=reserva, corrida_id=None, salida=None)
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[LECTOR] No se pudo cerrar la lectura {lectura_id}: {type(e).__name__}")
            return False

    def _lector_anular(self, db, lectura_id):
        """Reserva que no llego a usarse: se cierra como fallida a costo 0 y la fila queda (si no se puede, vence sola a los 15
        minutos y cuenta entera)."""
        try:
            _ag_lector_lect.anular(db, lectura_id)
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[LECTOR] No se pudo anular la reserva {lectura_id}: {type(e).__name__}")

    def _auditar_corrida_lector(self, db, user, proj_id, cid, lectura_id, salida, ip) -> bool:
        """Evento `agente_corrida` de Reedi (mismo formato que el de Gampi): que se corrio y cuanto costo. Sin texto del
        manual, sin afirmaciones ni citas. True si el evento quedo sin registrar."""
        uso = salida.get("uso") or {}
        vers = uso.get("versiones") or {}
        vi, vv, vr = vers.get("instrucciones") or {}, vers.get("verificacion") or {}, vers.get("reduccion") or {}
        descartadas = sum(n for n in (salida.get("descartadas") or {}).values() if isinstance(n, int))
        texto = (f"Corrida {cid or '-'} de Reedi (propuesta de descripción {lectura_id}): {salida.get('resultado')}"
                 f"{f' (motivo: {_ag_bitacora.motivo_de(salida)})' if _ag_bitacora.motivo_de(salida) else ''}. "
                 f"Afirmaciones válidas {len(salida.get('afirmaciones') or [])}, descartadas {descartadas}, "
                 f"alertas {len(salida.get('alertas') or [])}. "
                 f"Modelo: {uso.get('modelo') or '-'} (respondió: {uso.get('modelo_respondio') or '-'}). "
                 f"Tokens entrada/salida/caché escritura/caché lectura: {uso.get('tokens_entrada', 0)}/"
                 f"{uso.get('tokens_salida', 0)}/{uso.get('tokens_cache_escritura', 0)}/{uso.get('tokens_cache_lectura', 0)}. "
                 f"Costo USD: {uso.get('costo_usd', 0)}. "
                 f"Versiones: instrucciones {vi.get('legible') or '-'} ({vi.get('huella') or '-'}), "
                 f"verificación {vv.get('legible') or '-'} ({vv.get('huella') or '-'}), "
                 f"reducción {vr.get('legible') or '-'} ({vr.get('huella') or '-'}).")
        return self._lector_auditar(db, user, proj_id, lectura_id, [("agente_corrida", texto)], ip)

    def _lector_reutilizar(self, db, user, proj_id, doc_id, previa, ip):
        """200 con la propuesta ya guardada para la misma seleccion, texto y versiones: sin proveedor ni reserva."""
        pendiente = self._lector_auditar(
            db, user, proj_id, doc_id,
            [("lector_propuesta_reutilizada",
              f"Propuesta {previa['id']} del documento {doc_id} reutilizada: misma selección, mismo texto y mismas "
              "versiones; no se llamó al modelo.")], ip)
        resp = {"ok": True, "reutilizada": True, "lectura": previa, "gasto": _ag_lector_lect.gasto(db, proj_id)}
        if pendiente:
            resp["auditoria_pendiente"] = True
        return self._send_json(200, resp)

    def _api_lector_proponer(self, proj_id, documento_id, user):
        """POST /api/projects/{id}/lector/documentos/{doc}/proponer-descripcion {paginas, marcadores, secciones} -- lee las
        secciones elegidas con el modelo y guarda la propuesta verificada (cada afirmacion con su pagina y su cita). Nunca
        escribe en el proyecto: aceptar es otro pedido. Reserva el tope de gasto antes de llamar y lo ajusta al costo real.
        Toda respuesta anterior a leer el cuerpo lo descarta antes. Permisos: usar_ia, ver_proyecto, editar_ficha.
        Orden: permisos, limites, cuerpo y seleccion, reutilizacion, proveedor, LUGAR (tope global de llamadas al modelo),
        reserva del proyecto, cupo de generaciones, modelo. El lugar se libera siempre al terminar."""
        lugar = {"tomado": False}
        try:
            return self._lector_proponer(proj_id, documento_id, user, lugar)
        finally:
            if lugar["tomado"]:
                _lector_modelo_soltar()

    def _lector_consentimiento(self, db, proj_id) -> bool:
        """True si el proyecto tiene el consentimiento vigente para enviar datos al proveedor de IA; si no (o si no se puede
        leer), responde 403 `sin_consentimiento` (o 500) y devuelve False. El cuerpo sin leer lo descarta el servidor al
        responder cualquier error."""
        try:
            vigente = bool(_ag_proyecto.estado_consentimiento(db, proj_id)["vigente"])
        except Exception as e:
            print(f"[LECTOR] Error al leer el consentimiento: {type(e).__name__}")
            self._send_json(500, {"ok": False, "error": "Error interno del lector."})
            return False
        if not vigente:
            self._send_json(403, {"ok": False, "reason": "sin_consentimiento",
                                  "error": "Falta el consentimiento de este proyecto para enviar datos al proveedor de IA."})
        return vigente

    def _lector_proponer(self, proj_id, documento_id, user, lugar):
        db = _get_db()
        if not self._exigir_lector(db, user, proj_id):
            return
        if self._proyecto_cerrado_rechaza(db, proj_id, descartar=True):     # la lectura paga no corre en un proyecto cerrado
            return
        if not isinstance(documento_id, str) or not re.fullmatch(r"[0-9a-f]{32}", documento_id):
            self._descartar_cuerpo()
            return self._send_json(404, self._LECTOR_NO_DOC)
        usuario = user.get("u") if isinstance(user, dict) else None
        if not isinstance(usuario, str) or not usuario:
            return self._send_json(401, {"ok": False, "error": "No autenticado"})
        ip = self._get_client_ip()
        if not _rate_limit(_AI_ATTEMPTS, ip, _LECTOR_IA_POR_MIN):
            self._descartar_cuerpo()
            return self._send_json(429, {"ok": False, "reason": "limite",
                                         "error": "Demasiadas solicitudes. Esperá un momento antes de volver a intentar."})
        if not _agentes_encendidos():
            self._descartar_cuerpo()
            return self._send_json(503, {"ok": False, "reason": "agentes_apagados",
                                         "error": "La generación está deshabilitada en este servidor."})
        if not config_agentes.lector_habilitado(config._IS_PROD) or not self._lector_tablas_ok():
            self._descartar_cuerpo()
            return self._send_json(503, {"ok": False, "reason": "lector_no_habilitado",
                                         "error": "La lectura con Reedi todavía no está habilitada en este servidor."})
        if not self._lector_consentimiento(db, proj_id):    # falla cerrada: sin consentimiento vigente no sale nada al proveedor
            return
        tope = _ag_lector_lect.tope_usd()
        if tope is None:
            self._descartar_cuerpo()
            return self._send_json(503, {"ok": False, "reason": "tope_mal_configurado",
                                         "error": "El tope de gasto del lector está mal configurado. Avisale a quien administra el servidor."})
        maximo = _ag_lector_lect.max_simultaneas()
        if maximo is None:
            self._descartar_cuerpo()
            return self._send_json(503, {"ok": False, "reason": "simultaneas_mal_configuradas",
                                         "error": "El tope de lecturas simultáneas está mal configurado. Avisale a quien administra el servidor."})
        prep = self._lector_preparar(db, proj_id, documento_id, usuario, "prop")
        if prep is None:
            return
        agente = _ag_lector_desc.AGENTE
        try:
            doc, paginas, reduccion = prep["doc"], prep["paginas"], prep["reduccion"]
            mensaje = _ag_lector_desc.mensaje_usuario(doc["codigo"], paginas)
            _sel, pendiente_sel = self._lector_guardar_seleccion(db, user, proj_id, prep, usuario, ip, False,
                                                                 largo_mensaje=len(mensaje))
            huella_texto = hashlib.sha256(mensaje.encode("utf-8")).hexdigest()
            modelo = config_agentes.modelo_de(agente)
            versiones = _ag_lector_desc.versiones_vigentes(reduccion["version_reduccion"])
            clave = _ag_lector_lect.clave("descripcion", huella_texto, versiones, modelo,
                                          config_agentes.ESFUERZO_POR_AGENTE[agente])
            previa = _ag_lector_lect.buscar_lista(db, proj_id, clave)
            if previa is not None:
                return self._lector_reutilizar(db, user, proj_id, doc["id"], previa, ip)
            try:
                prov = _ag_proveedor.crear_proveedor(_get_api_key(), config._IS_PROD)
            except _ag_proveedor.ErrorProveedor:
                return self._send_json(503, {"ok": False, "reason": "sin_proveedor", "error": "Servicio de IA no disponible."})
            # Tope global de llamadas al modelo: sin esperar y ANTES de reservar, para que un "ocupado" no reserve ni gaste cupo.
            if not _lector_modelo_tomar(maximo):
                return self._send_json(503, {"ok": False, "reason": "lector_ocupado",
                                             "error": "Hay varias lecturas en curso. Esperá un momento y volvé a intentar."})
            lugar["tomado"] = True
            reserva = _ag_lector_lect.costos(agente, modelo, len(mensaje))["techo_usd"]
            barridas = []
            try:
                lectura_id = self._lector_transaccion_proyecto(
                    db, proj_id, lambda d: _ag_lector_lect.reservar(
                        d, proj_id, doc["id"], tipo="descripcion", clave=clave, huella_texto=huella_texto,
                        paginas=[p["n"] for p in paginas], caracteres=_ag_lector_sel.caracteres(paginas), modelo=modelo,
                        versiones=versiones, reserva_usd=reserva, tope=tope, usuario=usuario, barridas=barridas))
            except _ag_lector_lect.ErrorLectura as e:
                if e.razon == "sin_acceso":
                    return self._send_json(404, {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"})
                if e.razon == "tope_proyecto":      # esa transaccion si se confirmo: lo cerrado por vencido queda cerrado
                    pendiente_sel = self._lector_auditar_barridas(db, user, proj_id, doc["id"], barridas, ip) or pendiente_sel
                if e.razon == "lectura_en_curso":
                    previa = _ag_lector_lect.buscar_lista(db, proj_id, clave)   # la otra pestaña pudo terminar entre medio
                    if previa is not None:
                        return self._lector_reutilizar(db, user, proj_id, doc["id"], previa, ip)
                return self._send_json(409, {"ok": False, "reason": e.razon, "error": e.mensaje,
                                             **({"auditoria_pendiente": True} if pendiente_sel else {})})
            pendiente_sel = self._lector_auditar_barridas(db, user, proj_id, doc["id"], barridas, ip) or pendiente_sel
            # Cupo diario/mensual de generaciones: recien con la reserva hecha, asi un 409 no lo gasta. Si no alcanza, la
            # reserva se cierra como fallida a costo 0 (la fila queda; no hubo lectura).
            day, month = _budget_periods()
            try:
                exhausted = _budget_take([
                    (f"ai:user:{usuario}", day, _AI_DAILY_LIMIT_PER_USER),
                    ("ai", day, _AI_DAILY_LIMIT),
                    ("ai", month, _AI_MONTHLY_LIMIT),
                ])
            except BaseException:
                self._lector_anular(db, lectura_id)
                raise
            if exhausted:
                self._lector_anular(db, lectura_id)
                if not _budget_take([("ai:alert", day, 1)]):
                    _send_security_alert(
                        "Tope de generaciones alcanzado",
                        f"<p>Se alcanzó un tope de generación (usuario <strong>{_html_mod.escape(str(usuario))}</strong>, "
                        f"IP <code>{_html_mod.escape(ip)}</code>). Los pedidos siguientes se rechazan hasta que cambie el período.</p>")
                return self._send_json(429, {"ok": False, "reason": "tope_generaciones",
                                             "error": "Se alcanzó el tope de generaciones del período. Avisale al administrador del sistema."})
        except Exception as e:
            return self._lector_error_interno(db, e, "al preparar la propuesta")
        # Desde aca hay una reserva tomada: toda falla la cierra (cobrando la reserva) y nunca queda en curso.
        auditada = False
        cid = None                              # id de la corrida, apenas queda registrada (para el evento de una falla posterior)
        sin_base = False
        try:
            soltada = _lector_soltar_conexion()      # PostgreSQL: la conexion no queda retenida durante la espera al modelo
            if soltada:
                db = None                            # el envoltorio viejo ya volvio al pool: no se vuelve a usar
            try:
                salida = _ag_lector_desc.proponer(doc["codigo"], paginas, prov, version_reduccion=reduccion["version_reduccion"],
                                                  modelo=modelo)
            finally:
                if soltada:
                    try:
                        db = _get_db()
                    except Exception as e:
                        db, sin_base = None, True
                        print(f"[LECTOR] No se pudo retomar la conexion tras el modelo: {type(e).__name__}")
            if sin_base:
                raise RuntimeError("sin conexion")  # sin base no se cierra, ni audita, ni se deshace nada: la reserva vence sola
            uso = salida.get("uso") or {}
            costo = float(uso.get("costo_usd") or 0.0)
            pendiente = bool(pendiente_sel)
            if not _proyecto_existe(db, proj_id):
                # el proyecto se borro mientras el modelo contestaba: sin corrida ni evento huerfanos (las lecturas se fueron con el)
                self._lector_anular(db, lectura_id)
                return self._send_json(404, {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"})
            try:
                cid = _ag_bitacora.registrar(db, agente=agente, project_id=proj_id, usuario=usuario, entrada=mensaje,
                                             salida={**salida, "categoria_propuesta": None})
            except Exception as e:
                _db_rollback_quiet(db)
                print(f"[LECTOR] No se pudo registrar la corrida: {type(e).__name__}")
                cid, pendiente = None, True
            lista = salida["resultado"] == "propuesta"
            contenido = {"afirmaciones": salida["afirmaciones"], "alertas": salida["alertas"],
                         "descartadas": salida["descartadas"], "no_dice": salida["no_dice"]} if lista else None
            cerrado = _ag_lector_lect.cerrar(db, lectura_id, estado="lista" if lista else "fallida", costo_usd=costo,
                                             corrida_id=cid, salida=contenido)
            if self._auditar_corrida_lector(db, user, proj_id, cid, lectura_id, salida, ip):
                pendiente = True
            auditada = True
            gasto = _ag_lector_lect.gasto(db, proj_id)
            base = {"lectura_id": lectura_id, "corrida_id": cid, "gasto": gasto}
            if pendiente:
                base["auditoria_pendiente"] = True
            if not cerrado:
                # la reserva ya se habia cerrado sola por vencida (cobrada entera): no se cobra dos veces ni se muestra nada
                return self._send_json(409, {"ok": False, "reason": "lectura_vencida", **base,
                                             "error": "La lectura tardó demasiado y se cerró. Lo gastado cuenta para el tope del proyecto. Volvé a intentar."})
            resultado = salida["resultado"]
            if resultado == "error_proveedor":
                return self._send_json(502, {"ok": False, "reason": "error_proveedor", "error": self._LECTOR_ERROR_PROVEEDOR, **base})
            if resultado == "error_contrato":
                return self._send_json(422, {"ok": False, "reason": "error_contrato", "error": self._LECTOR_ERROR_CONTRATO, **base})
            if not lista:
                return self._send_json(422, {"ok": False, "reason": "sin_afirmaciones", "error": self._LECTOR_SIN_AFIRMACIONES, **base})
            resp = {"ok": True, "reutilizada": False, "lectura": _ag_lector_lect.obtener(db, proj_id, lectura_id), "gasto": gasto}
            if pendiente:
                resp["auditoria_pendiente"] = True
            return self._send_json(200, resp)
        except Exception as e:
            if sin_base:
                # PostgreSQL y no se pudo retomar la conexion: la vieja ya no es nuestra. No se toca la base; la reserva vence
                # sola a los 15 minutos y cuenta entera. El lugar del semaforo lo libera el envoltorio.
                return self._send_json(500, {"ok": False, "error": self._LECTOR_ERROR_INTERNO})
            try:
                db = _get_db()
            except Exception:
                pass
            cobrada = self._lector_cerrar_cobrando(db, lectura_id, reserva)
            if not auditada:
                # el evento de la corrida no llego a dejarse: queda uno equivalente, sin texto libre ni mensajes de error
                self._lector_auditar(db, user, proj_id, lectura_id, [("agente_corrida", (
                    f"Corrida {cid or '-'} de Reedi (propuesta {lectura_id}): error interno. "
                    + (f"Se cerró como fallida y se cobró la reserva entera, USD {reserva}." if cobrada
                       else "La lectura ya estaba cerrada o no se pudo cerrar."))) ], ip)
            return self._lector_error_interno(db, e, "al proponer la descripción")

    def _lector_auditar_barridas(self, db, user, proj_id, doc_id, barridas, ip) -> bool:
        """Un evento por cada reserva vencida que la reserva nueva cerro cobrandola entera. Solo ids y montos."""
        if not barridas:
            return False
        return self._lector_auditar(db, user, proj_id, doc_id, [
            ("lector_lectura_vencida", f"Lectura {lid} del lector vencida: se cerró como fallida y se cobró la reserva entera, USD {monto}.")
            for lid, monto in barridas], ip)

    def _api_lector_lectura(self, proj_id, lectura_id, user):
        """GET /api/projects/{id}/lector/lecturas/{lectura} -- relee una propuesta guardada, sin PDF ni texto del manual.
        Permisos: usar_ia, ver_proyecto, editar_ficha. Una lectura de otro proyecto es inexistente."""
        db = _get_db()
        if not self._exigir_lector(db, user, proj_id):
            return
        if not isinstance(lectura_id, str) or not re.fullmatch(r"[0-9a-f]{32}", lectura_id):
            return self._send_json(404, self._LECTOR_NO_LECTURA)
        try:
            lec = _ag_lector_lect.obtener(db, proj_id, lectura_id)
            doc = None if lec is None else _ag_lector_docs.obtener(db, proj_id, lec["documento_id"])
            if lec is None or doc is None:
                return self._send_json(404, self._LECTOR_NO_LECTURA)
            resp = {"ok": True, "lectura": lec,
                    "documento": self._lector_con_ficha(doc, self._lector_codigos_en_ficha(db, proj_id)),
                    "autores": self._ficha_autores(db, [doc["autorizado_por"], lec["creado_por"]]),
                    "rotulo": _LECTOR_ROTULO}
        except Exception as e:
            return self._lector_error_interno(db, e, "al leer la propuesta")
        return self._send_json(200, resp)

    def _api_lector_aceptar_descripcion(self, proj_id, lectura_id, user):
        """POST /api/projects/{id}/lector/lecturas/{lectura}/aceptar-descripcion {afirmaciones, texto,
        descripcion_vista_sha256, reemplazar} -- la persona acepta (con los ids que marco y el texto que reviso) y recien
        ahi la descripcion entra al proyecto, con su origen. No pisa: si otra persona guardo otra descripcion desde que se
        vio la propuesta, 409 descripcion_cambio; si ya habia y no se confirmo, 409 requiere_confirmacion. Permisos: los de
        las rutas del lector mas editar_datos_proyecto y leer_documentos (los mismos que PUT /descripcion)."""
        db = _get_db()
        if not (self._exigir_lector(db, user, proj_id) and self._exigir_descripcion(db, user, "editar_datos_proyecto", proj_id)):
            return
        if self._proyecto_cerrado_rechaza(db, proj_id, descartar=True):
            return
        usuario = user.get("u") if isinstance(user, dict) else None
        if not isinstance(usuario, str) or not usuario:
            return self._send_json(401, {"ok": False, "error": "No autenticado"})
        if not isinstance(lectura_id, str) or not re.fullmatch(r"[0-9a-f]{32}", lectura_id):
            self._descartar_cuerpo(max_bytes=_AGENTES_MAX_BODY)
            return self._send_json(404, self._LECTOR_NO_LECTURA)
        try:
            lec = _ag_lector_lect.obtener(db, proj_id, lectura_id)
            doc = None if lec is None else _ag_lector_docs.obtener(db, proj_id, lec["documento_id"])
        except Exception as e:
            self._descartar_cuerpo(max_bytes=_AGENTES_MAX_BODY)
            return self._lector_error_interno(db, e, "al leer la propuesta")
        if lec is None or doc is None:
            self._descartar_cuerpo(max_bytes=_AGENTES_MAX_BODY)
            return self._send_json(404, self._LECTOR_NO_LECTURA)
        if lec["tipo"] != "descripcion" or lec["estado"] != "lista" or not isinstance(lec["salida"], dict):
            self._descartar_cuerpo(max_bytes=_AGENTES_MAX_BODY)
            return self._send_json(409, {"ok": False, "reason": "lectura_no_lista", "error": "La propuesta no está lista para aceptar."})
        if doc["retirado"]:
            self._descartar_cuerpo(max_bytes=_AGENTES_MAX_BODY)
            return self._send_json(409, {"ok": False, "reason": "retirado", "error": "El documento fue retirado."})
        self._respondido = False
        cuerpo = self._read_json_body(max_bytes=_AGENTES_MAX_BODY, api_errors=True, claves_unicas=True,
                                       mensaje_413=f"El cuerpo supera el tamaño máximo de {_AGENTES_MAX_BODY // 1024} KB.")
        if cuerpo is None:
            if not self._respondido:
                self._send_json(400, {"ok": False, "campo": "cuerpo", "error": "El cuerpo debe ser un objeto JSON."})
            return

        def _400(campo, error):
            return self._send_json(400, {"ok": False, "campo": campo, "error": error})

        if not isinstance(cuerpo, dict) or set(cuerpo) != self._LECTOR_ACEPTAR_CLAVES:
            return _400("cuerpo", "El cuerpo no tiene el formato esperado.")
        ids, texto, vista, reemplazar = (cuerpo["afirmaciones"], cuerpo["texto"], cuerpo["descripcion_vista_sha256"],
                                         cuerpo["reemplazar"])
        propuestas = {a["id"] for a in lec["salida"].get("afirmaciones") or []}
        if (not isinstance(ids, list) or not 1 <= len(ids) <= _ag_lector_desc.MAX_AFIRMACIONES
                or any(not isinstance(i, str) for i in ids) or len(set(ids)) != len(ids)):
            return _400("afirmaciones", "Marcá al menos una afirmación de la propuesta.")
        if any(i not in propuestas for i in ids):
            return _400("afirmaciones", "Hay afirmaciones que no son de esta propuesta.")
        if vista is not None and not (isinstance(vista, str) and re.fullmatch(r"[0-9a-f]{64}", vista)):
            return _400("descripcion_vista_sha256", "La huella de la descripción vista no es válida.")
        if not isinstance(reemplazar, bool):
            return _400("reemplazar", "El campo reemplazar debe ser verdadero o falso.")
        if not isinstance(texto, str):
            return _400("texto", "La descripción debe ser un texto.")
        try:
            texto = _ag_proyecto.validar_descripcion(texto)
        except _ag_contrato.ErrorContrato as e:
            return _400("texto", e.mensaje)
        if texto is None or len(texto) < config_agentes.DESCRIPCION_MIN:
            return _400("texto", self._LECTOR_ACEPTAR_CORTA)
        marcadas = [a for a in lec["salida"]["afirmaciones"] if a["id"] in set(ids)]
        editada = texto != _ag_lector_desc.componer(marcadas, doc["codigo"]).strip()
        ip = self._get_client_ip()
        try:
            _db_rollback_quiet(db)
            db.execute("BEGIN IMMEDIATE")
            # En PostgreSQL BEGIN IMMEDIATE es un BEGIN comun (READ COMMITTED): sin tomar la fila del proyecto ANTES de leer la
            # descripcion, otra aceptacion o un PUT podrian confirmarse entre la lectura y la escritura y pisarse sin el 409.
            db.execute("UPDATE projects SET updated_at = updated_at WHERE id = ?", (proj_id,))
            doc2 = _ag_lector_docs.obtener(db, proj_id, doc["id"])
            if doc2 is None or doc2["retirado"]:
                db.execute("ROLLBACK")
                return self._send_json(409, {"ok": False, "reason": "retirado", "error": "El documento fue retirado."})
            actual = _ag_proyecto.leer_descripcion(db, proj_id)
            if (_ag_proyecto.huella(actual) if actual else None) != vista:
                db.execute("ROLLBACK")
                return self._send_json(409, {"ok": False, "reason": "descripcion_cambio",
                                             "error": "La descripción del proyecto cambió mientras revisabas la propuesta. Volvé a abrirla."})
            if actual and actual != texto and reemplazar is not True:
                db.execute("ROLLBACK")
                return self._send_json(409, {"ok": False, "reason": "requiere_confirmacion",
                                             "error": "El proyecto ya tiene una descripción. Confirmá que querés reemplazarla."})
            try:
                origen = _ag_proyecto.origen_desde_lectura(lectura=lec, documento=doc2, ids=list(ids), editada=editada,
                                                           usuario=usuario, ahora=time.time())
            except ValueError:
                db.execute("ROLLBACK")
                return _400("afirmaciones", "Hay afirmaciones que no son de esta propuesta.")
            _ag_proyecto.guardar_descripcion(db, proj_id, texto, origen)
            huella = _ag_proyecto.huella(texto)
            detalle = (f"Descripción del sistema aceptada desde la propuesta {lec['id']} del documento {doc2['id']}, "
                       f"código {doc2['codigo']}: {len(ids)} afirmaciones (páginas {', '.join(str(p) for p in origen['paginas'])}), "
                       f"{len(texto)} caracteres, huella {huella[:12]}, "
                       f"{'editada por la persona' if editada else 'sin cambios'}. "
                       + (f"Reemplaza una descripción de {len(actual)} caracteres, huella {_ag_proyecto.huella(actual)[:12]}."
                          if actual else "No había descripción previa."))
            if not _auditar(db, user, "lector_descripcion_aceptada", proj_id, None, detalle, ip):
                db.execute("ROLLBACK")   # sin auditoria no se guarda: falla cerrada
                return self._send_json(500, {"ok": False, "error": "Error interno al guardar la descripción."})
            db.execute("COMMIT")
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[LECTOR] Error al aceptar la descripción: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno al guardar la descripción."})
        return self._send_json(200, {"ok": True, "chars": len(texto), "sha256": huella, "origen": origen})

    def _descartar_cuerpo(self, max_bytes=None, plazo=None):
        """Lee y tira el cuerpo del pedido antes de una respuesta temprana. Nunca lee mas de max_bytes (default el tope del
        lector) ni por mas de `plazo` segundos en total; si el cuerpo es mayor o tarda, la conexion se cierra tras responder."""
        tope = _LECTOR_MAX_BODY if max_bytes is None else max_bytes
        plazo = _LECTOR_DESCARTE_MAX_S if plazo is None else plazo
        try:
            largo = int(self.headers.get("Content-Length", 0))
        except (ValueError, TypeError, AttributeError):
            largo = 0
        if largo <= 0:
            return
        restante = min(largo, tope)
        if largo > tope:
            self.close_connection = True
        limite = time.monotonic() + plazo
        try:
            while restante > 0:
                falta = limite - time.monotonic()
                if falta <= 0:
                    self.close_connection = True
                    break
                self.connection.settimeout(falta)
                lectura = self.rfile.read1 if hasattr(self.rfile, "read1") else self.rfile.read
                trozo = lectura(min(restante, 256 * 1024))
                if not trozo:
                    self.close_connection = True
                    break
                restante -= len(trozo)
        except Exception:
            self.close_connection = True
        finally:
            try:
                self.connection.settimeout(None)
            except Exception:
                pass

    @staticmethod
    def _ficha_cuerpo_revision_cambio(rev_actual):
        return {"ok": False, "reason": "revision_cambio", "rev_actual": rev_actual,
                "error": "Alguien guardó la ficha mientras la editabas. Revisá los cambios y volvé a guardar."}

    def _exigir_descripcion(self, db, user, accion, proj_id):
        """Las dos rutas de la descripcion exigen ademas leer_documentos: el superadministrador no trabaja dentro de los
        proyectos (D-034). Devuelve False si ya se respondio."""
        return self._exigir(db, user, "leer_documentos", proj_id) and self._exigir(db, user, accion, proj_id)

    def _api_proyecto_descripcion_get(self, proj_id, user):
        """GET /api/projects/{id}/descripcion -> {ok, descripcion, chars, sha256}. Permiso: ver_proyecto + leer_documentos."""
        db = _get_db()
        if not self._exigir_descripcion(db, user, "ver_proyecto", proj_id):
            return
        try:
            texto = _ag_proyecto.leer_descripcion(db, proj_id)
            origen = _ag_proyecto.leer_origen_descripcion(db, proj_id) if texto else None
        except Exception as e:
            print(f"[AGENTES] Error al leer la descripción: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno al leer la descripción."})
        return self._send_json(200, {"ok": True, "descripcion": texto, "chars": len(texto or ""),
                                     "sha256": _ag_proyecto.huella(texto) if texto else None, "origen": origen})

    def _api_proyecto_descripcion_put(self, proj_id, user):
        """PUT /api/projects/{id}/descripcion {descripcion_sistema: str|null} -> {ok, chars, sha256}. Permiso:
        editar_datos_proyecto + leer_documentos. La auditoria lleva largo y huella, nunca el texto."""
        db = _get_db()
        if not self._exigir_descripcion(db, user, "editar_datos_proyecto", proj_id):
            return
        if self._proyecto_cerrado_rechaza(db, proj_id, descartar=True):
            return
        data = self._leer_cuerpo_agentes({"campo": "descripcion_sistema"})
        if data is None:
            return
        if not isinstance(data, dict) or "descripcion_sistema" not in data:
            return self._send_json(400, {"ok": False, "error": "Falta descripcion_sistema.", "campo": "descripcion_sistema"})
        try:
            texto = _ag_proyecto.validar_descripcion(data.get("descripcion_sistema"))
        except _ag_contrato.ErrorContrato as e:
            return self._send_json(400, {"ok": False, "error": e.mensaje, "campo": e.campo})
        try:
            _db_rollback_quiet(db)
            db.execute("BEGIN IMMEDIATE")
            # misma toma de la fila que aceptar-descripcion: el PUT y la aceptacion quedan serializados en los dos sentidos
            db.execute("UPDATE projects SET updated_at = updated_at WHERE id = ?", (proj_id,))
            antes = _ag_proyecto.leer_descripcion(db, proj_id)
            ahora = time.time()
            origen = None if texto is None else _ag_proyecto.origen_al_editar(
                _ag_proyecto.leer_origen_descripcion(db, proj_id), texto == antes, user.get("u"), ahora)
            _ag_proyecto.guardar_descripcion(db, proj_id, texto, origen)
            detalle = (f"Descripción del sistema: {len(texto or '')} caracteres (antes {len(antes or '')})."
                       + (f" Huella {_ag_proyecto.huella(texto)[:12]}." if texto else ""))
            if not _auditar(db, user, "proyecto_descripcion", proj_id, None, detalle, self._get_client_ip()):
                db.execute("ROLLBACK")   # sin auditoria no se guarda: falla cerrada
                return self._send_json(500, {"ok": False, "error": "Error interno al guardar la descripción."})
            db.execute("COMMIT")
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[AGENTES] Error al guardar la descripción: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno al guardar la descripción."})
        return self._send_json(200, {"ok": True, "chars": len(texto or ""),
                                     "sha256": _ag_proyecto.huella(texto) if texto else None})

    def _api_agente_consentimiento_dar(self, proj_id, user):
        """POST /api/projects/{id}/agentes/consentimiento {version} -> {ok, consentimiento}. Permiso: usar_ia +
        editar_datos_proyecto. Solo vale la version vigente del texto (400 version_distinta). La auditoria lleva
        usuario y version, nunca texto."""
        db = _get_db()
        if not self._exigir(db, user, "usar_ia"):
            return
        if not self._exigir(db, user, "editar_datos_proyecto", proj_id):
            return
        if self._proyecto_cerrado_rechaza(db, proj_id, descartar=True):
            return
        data = self._leer_cuerpo_agentes()
        if data is None:
            return
        version = data.get("version") if isinstance(data, dict) else None
        if not isinstance(version, str) or version != _ag_proyecto.CONSENTIMIENTO_VERSION:
            return self._send_json(400, {"ok": False, "reason": "version_distinta", "campo": "version",
                                         "version_actual": _ag_proyecto.CONSENTIMIENTO_VERSION,
                                         "error": "La versión del consentimiento no es la vigente."})
        try:
            _db_rollback_quiet(db)
            db.execute("BEGIN IMMEDIATE")
            _ag_proyecto.dar_consentimiento(db, proj_id, user.get("u"), version)
            if not _auditar(db, user, "agente_consentimiento", proj_id, None,
                            f"Consentimiento para enviar la descripción al proveedor de IA. Versión {version}.",
                            self._get_client_ip()):
                db.execute("ROLLBACK")   # sin auditoria no se guarda: falla cerrada
                return self._send_json(500, {"ok": False, "error": "Error interno al guardar el consentimiento."})
            estado = _ag_proyecto.estado_consentimiento(db, proj_id)
            db.execute("COMMIT")
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[AGENTES] Error al guardar el consentimiento: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno al guardar el consentimiento."})
        return self._send_json(200, {"ok": True, "consentimiento": estado})

    def _api_agente_consentimiento_retirar(self, proj_id, user):
        """DELETE /api/projects/{id}/agentes/consentimiento. Permiso: usar_ia + editar_datos_proyecto. No borra corridas."""
        db = _get_db()
        if not self._exigir(db, user, "usar_ia"):
            return
        if not self._exigir(db, user, "editar_datos_proyecto", proj_id):
            return
        try:
            _db_rollback_quiet(db)
            db.execute("BEGIN IMMEDIATE")
            anterior = _ag_proyecto.estado_consentimiento(db, proj_id)
            _ag_proyecto.retirar_consentimiento(db, proj_id)
            if not _auditar(db, user, "agente_consentimiento_retirado", proj_id, None,
                            f"Consentimiento retirado. Versión {anterior['version'] or '-'}.", self._get_client_ip()):
                db.execute("ROLLBACK")
                return self._send_json(500, {"ok": False, "error": "Error interno al retirar el consentimiento."})
            estado = _ag_proyecto.estado_consentimiento(db, proj_id)
            db.execute("COMMIT")
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[AGENTES] Error al retirar el consentimiento: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno al retirar el consentimiento."})
        return self._send_json(200, {"ok": True, "consentimiento": estado})

    def _api_agente_decision(self, proj_id, corrida_id, user):
        """POST /api/projects/{id}/agentes/corridas/{corrida}/decision {decision, categoria_final, motivo} -- decision humana
        sobre una propuesta. aceptada/modificada escriben projects.gamp_category (formato «GAMP N», el de la pantalla) en la
        misma transaccion que la decision y la auditoria (valor anterior y nuevo). Una sola decision por corrida (409 la segunda)."""
        db = _get_db()
        # El superadministrador no trabaja dentro de los proyectos: tiene editar_datos_proyecto pero no leer_documentos
        # (la accion del listado), asi que se exigen las dos antes de cualquier otra cosa.
        if not self._exigir(db, user, "leer_documentos", proj_id):
            return
        if not self._exigir(db, user, "editar_datos_proyecto", proj_id):
            return
        if self._proyecto_cerrado_rechaza(db, proj_id, descartar=True):
            return
        data = self._leer_cuerpo_agentes()
        if data is None:
            return
        if not isinstance(data, dict):
            return self._send_json(400, {"ok": False, "error": "El cuerpo debe ser un objeto JSON."})
        decision, cat, motivo = data.get("decision"), data.get("categoria_final"), data.get("motivo")
        if not isinstance(decision, str) or decision not in _ag_bitacora.DECISIONES:
            return self._send_json(400, {"ok": False, "error": "decision debe ser aceptada, modificada o rechazada.", "campo": "decision"})
        if decision == "rechazada":
            if cat is not None:
                return self._send_json(400, {"ok": False, "error": "Una corrida rechazada no lleva categoría final.", "campo": "categoria_final"})
        elif not isinstance(cat, str) or cat not in ("1", "3", "4", "5"):
            return self._send_json(400, {"ok": False, "error": "categoria_final debe ser 1, 3, 4 o 5.", "campo": "categoria_final"})
        vista, confirmar = None, False
        if decision != "rechazada":
            # lo que el usuario vio como categoria vigente (null o "" = sin categoria): el servidor lo compara con la real
            if "categoria_vigente_vista" not in data or not (data["categoria_vigente_vista"] is None or (isinstance(data["categoria_vigente_vista"], str) and len(data["categoria_vigente_vista"]) <= 200)):
                return self._send_json(400, {"ok": False, "error": "categoria_vigente_vista debe indicar la categoría que viste (o null si no tenía).", "campo": "categoria_vigente_vista"})
            vista = data["categoria_vigente_vista"]
            confirmar = data.get("confirmar_cambio", False)
            if not isinstance(confirmar, bool):
                return self._send_json(400, {"ok": False, "error": "confirmar_cambio debe ser verdadero o falso.", "campo": "confirmar_cambio"})
        if motivo is not None and not isinstance(motivo, str):
            return self._send_json(400, {"ok": False, "error": "motivo debe ser un texto.", "campo": "motivo"})
        motivo = motivo.strip() if isinstance(motivo, str) else None
        if decision == "modificada" and not (10 <= len(motivo or "") <= 500):
            return self._send_json(400, {"ok": False, "error": "Una modificación exige un motivo de 10 a 500 caracteres.", "campo": "motivo"})
        if motivo is not None and len(motivo) > 500:
            return self._send_json(400, {"ok": False, "error": "El motivo admite hasta 500 caracteres.", "campo": "motivo"})
        motivo = motivo or None
        no_hay = {"ok": False, "reason": "corrida_no_encontrada", "error": "Corrida no encontrada"}
        if not re.fullmatch(r"[0-9a-f]{32}", corrida_id):
            return self._send_json(404, no_hay)
        try:
            corrida = _ag_bitacora.obtener(db, corrida_id)
        except Exception as e:
            print(f"[AGENTES] Error al leer la corrida: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno al registrar la decisión."})
        if corrida is None or corrida["project_id"] != proj_id or corrida["agente"] != _ag_clasificador.AGENTE:
            # una corrida de otro proyecto, o de otro agente (Reedi no decide categorias), no existe desde aca
            return self._send_json(404, no_hay)
        if corrida["resultado"] not in ("propuesta", "requiere_humano"):
            return self._send_json(400, {"ok": False, "error": "La corrida no tiene una propuesta sobre la cual decidir."})
        if decision == "aceptada" and (corrida["categoria_propuesta"] is None or cat != corrida["categoria_propuesta"]):
            return self._send_json(400, {"ok": False, "error": "Aceptar exige la categoría propuesta; para otra, modificar con motivo.", "campo": "categoria_final"})
        nuevo = f"GAMP {cat}" if cat else None
        try:
            _db_rollback_quiet(db)
            db.execute("BEGIN IMMEDIATE")
            anterior = None
            if nuevo:
                # la columna se alinea antes con la categoria que la pantalla ya tenia (si no hay decision): ver proyecto.py
                existe, anterior = _ag_proyecto.leer_categoria_alineada(db, proj_id)
                if not existe:
                    db.execute("ROLLBACK")
                    return self._send_json(404, {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"})
                # Solo se acepta o modifica la corrida vigente: la mas reciente del proyecto para este agente y hecha con la
                # descripcion que el proyecto tiene ahora. Se mira dentro de la transaccion y antes de escribir; rechazar no
                # pasa por aca (no toca el proyecto).
                huella_actual = None
                descripcion_actual = _ag_proyecto.leer_descripcion(db, proj_id)
                if isinstance(descripcion_actual, str) and descripcion_actual:
                    huella_actual = _ag_proyecto.huella(descripcion_actual)
                if (_ag_bitacora.ultima_corrida_id(db, proj_id, corrida["agente"]) != corrida_id
                        or huella_actual is None or corrida["entrada_sha256"] != huella_actual):
                    db.execute("ROLLBACK")
                    return self._send_json(409, {"ok": False, "reason": "corrida_desactualizada",
                                                 "error": "Esta corrida ya no es la vigente: hay otra más reciente o la descripción cambió. Volvé a clasificar."})
                # no pisar: se evalua con la categoria leida dentro de la transaccion y ANTES de consumir la decision
                vigente = _ag_proyecto.valor_vigente(anterior)
                if not _ag_proyecto.vista_bien_formada(vista, vigente):   # texto ilegible que no es la categoria heredada
                    db.execute("ROLLBACK")
                    return self._send_json(400, {"ok": False, "error": "categoria_vigente_vista debe indicar la categoría que viste (o null si no tenía).", "campo": "categoria_vigente_vista"})
                rechazo = _ag_proyecto.evaluar_cambio(vigente, nuevo, vista=vista, confirmar=confirmar, motivo=motivo)
                if rechazo:
                    db.execute("ROLLBACK")
                    return self._send_json(rechazo[0], rechazo[1])
            if not _ag_bitacora.decidir(db, corrida_id, decision=decision, categoria_final=cat, usuario=user.get("u"), motivo=motivo):
                db.execute("ROLLBACK")
                return self._send_json(409, {"ok": False, "error": "Esta corrida ya tiene una decisión registrada."})
            origen = f"corrida:{corrida_id}" if nuevo else None
            if nuevo and not _ag_proyecto.escribir_categoria(db, proj_id, nuevo, origen, user.get("u"), anterior=anterior):
                # otro cambió la categoría entre la lectura y la escritura: se deshace todo (la decisión queda sin consumir)
                db.execute("ROLLBACK")
                return self._send_json(409, _ag_proyecto.rechazo_categoria_cambio(_ag_proyecto.categoria_vigente(db, proj_id)["vigente"]))
            detalle = (f"Corrida {corrida_id}: {decision}. Categoría anterior: {anterior or 'sin definir'}. "
                       f"Categoría nueva: {nuevo or 'sin cambio'}." + (f" Motivo: {motivo}" if motivo else ""))
            if not _auditar(db, user, "agente_decision", proj_id, None, detalle, self._get_client_ip()):
                db.execute("ROLLBACK")   # sin auditoria no hay decision: falla cerrada
                return self._send_json(500, {"ok": False, "error": "Error interno al registrar la decisión."})
            db.execute("COMMIT")
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[AGENTES] Error al registrar la decisión: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno al registrar la decisión."})
        return self._send_json(200, {"ok": True, "corrida_id": corrida_id, "decision": decision,
                                     "categoria_final": cat, "gamp_category": nuevo, "gamp_origen": origen})

    def _api_agente_categoria(self, proj_id, user):
        """POST /api/projects/{id}/agentes/categoria {categoria, motivo, categoria_vigente_vista} -- cambio manual de la categoria
        GAMP del proyecto, sin corrida. No usa IA (funciona con los agentes apagados) ni crea fila en agent_runs. El motivo es
        obligatorio (10 a 500). La categoria que el usuario vio se compara con la vigente dentro de la transaccion (409
        categoria_cambio) y sin auditoria no hay cambio."""
        db = _get_db()
        if not self._exigir(db, user, "leer_documentos", proj_id):
            return
        if not self._exigir(db, user, "editar_datos_proyecto", proj_id):
            return
        if self._proyecto_cerrado_rechaza(db, proj_id, descartar=True):
            return
        data = self._leer_cuerpo_agentes()
        if data is None:
            return
        if not isinstance(data, dict):
            return self._send_json(400, {"ok": False, "error": "El cuerpo debe ser un objeto JSON."})
        cat, motivo, vista = data.get("categoria"), data.get("motivo"), data.get("categoria_vigente_vista")
        if not isinstance(cat, str) or cat not in ("1", "3", "4", "5"):
            return self._send_json(400, {"ok": False, "error": "categoria debe ser 1, 3, 4 o 5.", "campo": "categoria"})
        motivo = motivo.strip() if isinstance(motivo, str) else None
        if not (10 <= len(motivo or "") <= 500):
            return self._send_json(400, {"ok": False, "error": "El cambio exige un motivo de 10 a 500 caracteres.", "campo": "motivo"})
        if "categoria_vigente_vista" not in data or not (vista is None or (isinstance(vista, str) and len(vista) <= 200)):
            return self._send_json(400, {"ok": False, "error": "categoria_vigente_vista debe indicar la categoría que viste (o null si no tenía).", "campo": "categoria_vigente_vista"})
        nuevo = f"GAMP {cat}"
        try:
            _db_rollback_quiet(db)
            db.execute("BEGIN IMMEDIATE")
            existe, anterior = _ag_proyecto.leer_categoria_alineada(db, proj_id)   # alinea la columna si quedo atras
            if not existe:
                db.execute("ROLLBACK")
                return self._send_json(404, {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"})
            vigente = _ag_proyecto.valor_vigente(anterior)
            if not _ag_proyecto.vista_bien_formada(vista, vigente):   # texto ilegible que no es la categoria heredada
                db.execute("ROLLBACK")
                return self._send_json(400, {"ok": False, "error": "categoria_vigente_vista debe indicar la categoría que viste (o null si no tenía).", "campo": "categoria_vigente_vista"})
            rechazo = _ag_proyecto.evaluar_cambio(vigente, nuevo, vista=vista, confirmar=True, motivo=motivo)
            if rechazo:
                db.execute("ROLLBACK")
                return self._send_json(rechazo[0], rechazo[1])
            if vigente == nuevo:
                db.execute("ROLLBACK")
                return self._send_json(400, {"ok": False, "reason": "sin_cambio", "error": f"El proyecto ya tiene la categoría {nuevo}."})
            if not _ag_proyecto.escribir_categoria(db, proj_id, nuevo, "manual_panel", user.get("u"), anterior=anterior):
                db.execute("ROLLBACK")   # otro cambió la categoría entre la lectura y la escritura
                return self._send_json(409, _ag_proyecto.rechazo_categoria_cambio(_ag_proyecto.categoria_vigente(db, proj_id)["vigente"]))
            detalle = f"Categoría anterior: {anterior or 'sin definir'}. Categoría nueva: {nuevo}. Motivo: {motivo}."
            if not _auditar(db, user, "agente_categoria_manual", proj_id, None, detalle, self._get_client_ip()):
                db.execute("ROLLBACK")   # sin auditoria no hay cambio: falla cerrada
                return self._send_json(500, {"ok": False, "error": "Error interno al cambiar la categoría."})
            db.execute("COMMIT")
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[AGENTES] Error al cambiar la categoría: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno al cambiar la categoría."})
        return self._send_json(200, {"ok": True, "gamp_category": nuevo, "gamp_origen": "manual_panel"})

    def _api_project_set_marca_blanca(self, proj_id, user):
        """POST /api/projects/{id}/marca-blanca {marca_blanca: bool, marca_blanca_nombre: str} -- activa o apaga la marca
        blanca del proyecto (ningun logo en los PDF; solo el nombre de texto). Mismo permiso que editar los datos del
        proyecto. Validacion estricta en servidor; auditoria con el valor anterior y el nuevo. No borra el logo guardado.
        Se sincroniza con Firmas al confirmar (_bridge_sync_project) y con cada documento que se envie."""
        db = _get_db()
        if not self._exigir(db, user, "editar_datos_proyecto", proj_id):
            return
        if self._proyecto_cerrado_rechaza(db, proj_id):
            return
        data = self._read_json_body()
        if data is None:
            return
        val, err = _marca_blanca_validar(data)
        if err:
            return self._send_json(400, {"ok": False, "error": err})
        activa, nombre = val
        now = time.time()
        try:
            _db_rollback_quiet(db)
            db.execute("BEGIN")
            row = db.execute("SELECT marca_blanca, marca_blanca_nombre FROM projects WHERE id=?", (proj_id,)).fetchone()
            if not row:
                db.execute("ROLLBACK")
                return self._send_json(404, {"ok": False, "error": "Proyecto no encontrado"})
            antes = json.dumps({"marca_blanca": row["marca_blanca"] == 1, "marca_blanca_nombre": row["marca_blanca_nombre"] or ""},
                               ensure_ascii=False)
            despues = json.dumps({"marca_blanca": activa, "marca_blanca_nombre": nombre}, ensure_ascii=False)
            db.execute("UPDATE projects SET marca_blanca=?, marca_blanca_nombre=?, updated_at=? WHERE id=?",
                       (1 if activa else 0, nombre or None, now, proj_id))
            db.execute("""
                INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                VALUES (?, NULL, ?, 'project_marca_blanca_set', ?, ?, ?)
            """, (proj_id, user.get("u"), "Cambió la marca blanca. Antes: " + antes + " Después: " + despues,
                  self._get_client_ip(), now))
            db.execute("COMMIT")
        except Exception as e:
            _db_rollback_quiet(db)
            print(f"[DB] Error al guardar la marca blanca: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": "Error interno al guardar la marca blanca."})
        _bridge_sync_project(proj_id, user, db)
        return self._send_json(200, {"ok": True, "marca_blanca": activa, "marca_blanca_nombre": nombre})

    def _api_coherence_pack(self, proj_id, user):
        """
        GET /api/projects/{id}/coherence-pack[?for=IOQ]
        Lee todos los documentos del proyecto, llama al motor de analisis (libreria)
        y devuelve el Context Pack de coherencia listo para inyectar en
        el prompt de generación del siguiente documento.
        """
        import urllib.parse as _up

        db = _get_db()
        if not self._exigir(db, user, "leer_documentos", proj_id):
            return

        qs = _up.parse_qs(_up.urlparse(self.path).query)
        generating_for = (qs.get('for', [''])[0] or '').upper()

        # Todos los documentos como contratos crudos {TIPO: contrato} (varios del mismo tipo: secciones unidas)
        documents = _docs_for_engine(db, proj_id)

        if not documents:
            return self._send_json(200, {
                "ok": True,
                "projectId": proj_id,
                "generatingFor": generating_for,
                "idInventory": {},
                "validReferenceIds": {"allUrsIds": [], "allRaIds": [], "allFrsIds": []},
                "coverage": {},
                "sequenceGaps": [],
                "referenceErrors": [],
                "isClean": True,
                "note": "No hay documentos en este proyecto aún.",
            })

        estado, pack = _llamar_motor("POST", "/coherence-pack", {
            "projectId": proj_id,
            "documents": documents,
            "generatingFor": generating_for,
        })
        if estado != 200:
            return self._send_json(estado, pack)
        pack["ok"] = True
        return self._send_json(200, pack)

    def _api_doc_get(self, proj_id, doc_type, user):
        if not _is_valid_doc_type(doc_type):
            return self._send_json(400, {"ok": False, "error": "doc_type inválido"})
        db = _get_db()
        if not self._exigir(db, user, "leer_documentos", proj_id, doc_type=doc_type):
            return
        code, code_ok = _doc_query_code(self)
        if not code_ok:
            return self._send_doc_result(_doc_err(400, "invalid_code", _MSG_INVALID_CODE + "."))
        row, err = _doc_resolve(db, proj_id, doc_type.upper(), code)
        if err:
            return self._send_doc_result(err)
        if row is None:
            return self._send_doc_result(_doc_err(404, "not_found", "Documento no encontrado"))
        doc = self._doc_public(row, True)
        nombres_sa = _nombres_superadmin(db)
        for _k in ("created_by", "updated_by"):
            doc[_k] = _enmascarar_actor(doc.get(_k), user, nombres_sa)
        return self._send_json(200, {"ok": True, "document": doc})

    def _api_doc_upsert(self, proj_id, doc_type, user):
        if not _is_valid_doc_type(doc_type):
            return self._send_json(400, {"ok": False, "error": "doc_type inválido"})
        db = _get_db()
        if not self._exigir(db, user, "escribir_documentos", proj_id):
            return
        code, code_ok = _doc_query_code(self)
        if not code_ok:
            return self._send_doc_result(_doc_err(400, "invalid_code", _MSG_INVALID_CODE + "."))
        data = self._read_json_body(max_bytes=_DOC_BODY_MAX_BYTES, api_errors=True)
        if data is None:
            return
        if not isinstance(data, dict):
            return self._send_doc_result(_doc_err(400, "bad_request", "El cuerpo tiene que ser un objeto JSON."))
        expected_rev = None
        if isinstance(data.get("content"), dict):
            # sobre nuevo {content, expectedRev?, status?}
            payload = data["content"]
            requested_status = data.get("status")
            if "expectedRev" in data and data["expectedRev"] is not None:
                er = data["expectedRev"]
                if not isinstance(er, int) or isinstance(er, bool) or er < 0:
                    return self._send_doc_result(_doc_err(
                        400, "bad_request", "expectedRev tiene que ser un número entero mayor o igual que 0."))
                expected_rev = er
        else:
            # compatibilidad: el cuerpo entero es el documento (editor viejo, /gxp-generate, curl)
            payload = data
            requested_status = data.get("status")
            if requested_status not in ("draft", "needs_revision"):
                requested_status = None
        if requested_status is not None and not isinstance(requested_status, str):
            requested_status = None
        # Decision del dueno: un identificador mal formado o duplicado frena la generacion del documento siguiente.
        # Solo al CREAR un tipo que todavia no existe en el proyecto; actualizar nunca se bloquea.
        bloqueos = _bloqueos_de_coherencia_para_crear(db, proj_id, doc_type)
        if bloqueos:
            return self._send_json(409, {
                "ok": False, "reason": "bloqueos_de_coherencia", "blockingIssues": bloqueos,
                "error": (f"No se creó el documento {str(doc_type).upper()}: hay identificadores mal formados o "
                          f"duplicados en los documentos anteriores ({len(bloqueos)}). Corregilos y volvé a intentar."),
            })
        result = _doc_write(
            db, proj_id, doc_type, payload, code=code, expected_rev=expected_rev, username=user.get("u"),
            ip=self._get_client_ip(), source="api", requested_status=requested_status)
        return self._send_doc_result(result)

    def _api_bridge_validate_and_push(self, proj_id, doc_type):
        """POST /api/bridge/projects/{id}/documents/{doc_type}/validate-and-push -- dirección
        INVERSA del bridge (Firmas -> acá). Autenticado con _verify_bridge_key en el
        dispatcher, no con sesión de usuario. Re-corre el motor de coherencia ANTES vs.
        DESPUÉS de aplicar la corrección, para no bloquear por problemas preexistentes del
        proyecto que no tienen nada que ver con este cambio puntual (sección 3 del diseño,
        confirmado con el usuario 2026-08-31): CRITICO nuevo bloquea siempre; MAYOR/MENOR
        nuevo requiere `confirmed: true` en el body (esa confirmación ya la mostró Firmas del
        lado humano antes de reintentar)."""
        if not _is_valid_doc_type(doc_type):
            return self._send_json(400, {"ok": False, "error": "doc_type inválido"})
        data = self._read_json_body()
        if data is None:
            return
        content = data.get("json_data")
        if not isinstance(content, dict):
            return self._send_json(400, {"ok": False, "error": "json_data inválido"})
        confirmed = bool(data.get("confirmed"))
        actor_username = str(data.get("actor_username") or "suite-firmas")

        db = _get_db()
        t = doc_type.upper()
        # Firmas identifica por tipo: con mas de un documento del tipo no hay forma de saber cual se corrige
        multi = _multi_firmas_error(db, proj_id, t, "corregir")
        if multi:
            return self._send_doc_result(multi)
        documents_before = _docs_for_engine(db, proj_id)
        documents_after = dict(documents_before)
        documents_after[t] = content

        analysis_before = _call_analytics_analyze(proj_id, documents_before) or {}
        analysis_after = _call_analytics_analyze(proj_id, documents_after)
        if analysis_after is None:
            return self._send_json(503, {"ok": False, "error": "Motor de analytics no disponible."})

        new_issues = _diff_new_issues(analysis_before, analysis_after)
        if new_issues["CRITICO"]:
            return self._send_json(409, {
                "ok": False, "blocked": True, "reason": "critical",
                "error": "La corrección introduce problemas críticos de coherencia -- no se puede enviar.",
                "issues": new_issues,
            })
        if (new_issues["MAYOR"] or new_issues["MENOR"]) and not confirmed:
            return self._send_json(409, {
                "ok": False, "blocked": False, "reason": "needs_confirmation",
                "error": "La corrección introduce advertencias de coherencia -- confirmá para enviarla igual.",
                "issues": new_issues,
            })

        result = _doc_write(
            db, proj_id, doc_type, content, code=None, expected_rev=None, username=actor_username,
            ip=self._get_client_ip(), source="bridge", requested_status="draft", action="corrected_via_firmas",
        )
        if not result.get("ok"):
            return self._send_doc_result(result)
        return self._send_json(200, {**result, "issues": new_issues})

    def _api_doc_send_to_firmas(self, proj_id, doc_type, user):
        """Empuja el documento actual hacia la Suite de Revisión y Firmas (bridge, Fase 4).
        Es el único camino de entrada de un documento a Firmas desde la v1 -- funciona igual
        para la primera versión que para un reenvío tras corregir. Mismo control de acceso
        que _api_doc_upsert: solo admin, y solo con acceso al proyecto."""
        if not _is_valid_doc_type(doc_type):
            return self._send_json(400, {"ok": False, "error": "doc_type inválido"})
        db = _get_db()
        if not self._exigir(db, user, "enviar_a_firmas", proj_id):
            return
        if self._proyecto_cerrado_rechaza(db, proj_id):
            return
        code, code_ok = _doc_query_code(self)
        if not code_ok:
            return self._send_doc_result(_doc_err(400, "invalid_code", _MSG_INVALID_CODE + "."))
        if str(doc_type).upper() == "PEOPLE":
            return self._send_json(409, {"ok": False, "reason": "derivado",
                                         "error": "El personal es un registro generado automáticamente: no se firma ni se envía a Omega."})
        multi = _multi_firmas_error(db, proj_id, doc_type, "enviar", code)
        if multi:
            return self._send_doc_result(multi)
        result = _bridge_push_document(proj_id, doc_type, code, _bridge_sender_email(user, db), _bridge_sender_username(user))
        if not result.get("ok"):
            out = {"ok": False, "error": result.get("error")}
            if result.get("reason"):
                out["reason"] = result["reason"]
            return self._send_json(result.get("status") or 502, out)
        db.execute("""
            INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (proj_id, doc_type, user.get("u"), "sent_to_firmas",
              f"Envió '{doc_type}' a Omega", self._get_client_ip(), time.time()))
        db.commit()
        return self._send_json(200, {"ok": True})

    def _api_doc_firmas_comments(self, proj_id, doc_type, user):
        """Trae los comentarios de revisión de Firmas para este documento (bridge, Fase 4).
        Solo lectura -- no se persisten acá, Firmas sigue siendo la única fuente de verdad."""
        if not _is_valid_doc_type(doc_type):
            return self._send_json(400, {"ok": False, "error": "doc_type inválido"})
        db = _get_db()
        if not self._exigir(db, user, "leer_documentos", proj_id):
            return
        code, code_ok = _doc_query_code(self)
        if not code_ok:
            return self._send_doc_result(_doc_err(400, "invalid_code", _MSG_INVALID_CODE + "."))
        multi = _multi_firmas_error(db, proj_id, doc_type, "consultar", code)
        if multi:
            return self._send_doc_result(multi)
        result = _bridge_pull_comments(proj_id, doc_type)
        if not result.get("ok"):
            return self._send_json(result.get("status") or 502, {"ok": False, "error": result.get("error")})
        return self._send_json(200, {"ok": True, "comments": result.get("comments", [])})

    def _api_doc_delete(self, proj_id, doc_type, user):
        if not _is_valid_doc_type(doc_type):
            return self._send_json(400, {"ok": False, "error": "doc_type inválido"})
        db = _get_db()
        if not self._exigir(db, user, "escribir_documentos", proj_id):
            return
        if self._proyecto_cerrado_rechaza(db, proj_id):         # lo cerrado no se borra: la correccion va por adenda
            return
        code, code_ok = _doc_query_code(self)
        if not code_ok:
            return self._send_doc_result(_doc_err(400, "invalid_code", _MSG_INVALID_CODE + "."))
        t = doc_type.upper()
        row, err = _doc_resolve(db, proj_id, t, code)
        if err:
            return self._send_doc_result(err)
        if row is None:
            return self._send_doc_result(_doc_err(404, "not_found", "Documento no encontrado"))
        label = _row_code(row)
        # mismo bloqueo que la escritura (paso 5): consulta a Firmas sin cache, antes de tomar la base
        e = _doc_lock_error(_doc_lock_state(db, proj_id, t, row, fresh=True), label)
        if e:
            return self._send_doc_result(e)
        # ADV-19: DELETE + audit en una sola transacción — si el proceso muere entre ambos el
        # audit no queda huérfano (ALCOA+ Contemporáneo + ANMAT 4159 integridad de registros)
        now = time.time()
        db.execute("BEGIN IMMEDIATE")
        try:
            # se vuelve a leer con la base tomada: el documento pudo aprobarse (estado heredado) o borrarse en el medio
            cur_row = db.execute("SELECT * FROM documents WHERE id=?", (row["id"],)).fetchone()
            if cur_row is None:
                _db_rollback_quiet(db)
                return self._send_doc_result(_doc_err(404, "not_found", "Documento no encontrado"))
            if (cur_row["status"] or "") == "approved":
                _db_rollback_quiet(db)
                return self._send_doc_result(_doc_lock_error("aprobado", label))
            db.execute("DELETE FROM documents WHERE id=?", (row["id"],))
            db.execute("""
                INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                VALUES (?, ?, ?, 'doc_delete', ?, ?, ?)
            """, (proj_id, t, user.get("u"),
                  f"Eliminó documento '{label}' (tipo {t}, estado previo: {cur_row['status']}, rev {int(cur_row['rev'] or 1)})",
                  self._get_client_ip(), now))
            db.execute("COMMIT")
        except Exception:
            _db_rollback_quiet(db)
            raise
        return self._send_json(200, {"ok": True})

    # ── /api/me handlers ─────────────────────────────────────────────────────

    def _api_me_get(self, user):
        resp = {
            "ok": True,
            "username": user.get("u"),
            "display_name": user.get("d"),
            "role": user.get("r", "admin"),
            "isSuperadmin": _is_superadmin(user),
        }
        if user.get("r") == "client":
            db = _get_db()
            row = db.execute(
                "SELECT pin_set FROM users WHERE username=?", (user.get("u"),)
            ).fetchone()
            resp["pin_set"] = bool(row["pin_set"]) if row else False
        return self._send_json(200, resp)

    def _api_me_pin_set(self, user):
        ip = self._get_client_ip()
        if not _rate_limit(_GENERIC_ATTEMPTS, f"pin:{ip}", 5):
            return self._send_json(429, {"ok": False, "error": "Demasiados intentos. Esperá un minuto."})
        if user.get("r") != "client":
            return self._send_json(403, {"ok": False, "error": "Solo usuarios cliente pueden establecer PIN"})
        data = self._read_json_body()
        if data is None:
            return
        pin = str(data.get("pin", "")).strip()
        if not pin or len(pin) < _PIN_MIN_LEN or len(pin) > _PIN_MAX_LEN or not pin.isdigit():
            return self._send_json(400, {"ok": False, "error": f"PIN debe ser {_PIN_MIN_LEN}-{_PIN_MAX_LEN} dígitos numéricos"})
        db = _get_db()
        row = db.execute(
            "SELECT pin_hash, pin_set FROM users WHERE username=?", (user.get("u"),)
        ).fetchone()
        # SEC-FIX-CRED03: mismo hueco que /auth/set-signing-pin -- sin esto, una cookie de
        # sesión robada alcanza para tomar el PIN de firma del cliente sin conocer el actual.
        if row and row["pin_set"]:
            current = str(data.get("current_pin", ""))
            if not current or not _pbkdf2_verify(current, row["pin_hash"] or ""):
                return self._send_json(401, {"ok": False, "error": "El PIN actual es incorrecto"})
        now_pin = time.time()
        db.execute(
            "UPDATE users SET pin_hash=?, pin_set=1, updated_at=? WHERE username=?",
            (_pbkdf2_hash(pin), now_pin, user.get("u"))
        )
        # ALCOA+: credencial de firma electrónica modificada (21 CFR Part 11 §11.300(d))
        db.execute("""
            INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
            VALUES (NULL, NULL, ?, 'pin_set', 'Estableció su PIN de firma', ?, ?)
        """, (user.get("u"), ip, now_pin))
        return self._send_json(200, {"ok": True})

    # ── Admin handlers (role=admin required) ─────────────────────────────────

    def _guarda_admin(self, user) -> bool:
        """Guarda de las rutas /admin/: solo un rol admin (superadministrador, administrador o modo desarrollo)
        pasa; el resto recibe el 403 canonico. Cada manejador decide ademas su accion con _exigir."""
        if isinstance(user, dict) and user.get("r") == "admin":
            return True
        estado, cuerpo = _respuesta_denegada(SIN_SESION if not user else SIN_PERMISO)
        self._send_json(estado, cuerpo)
        return False

    def _admin_users_list(self, user):
        db = _get_db()
        if not self._exigir(db, user, "gestionar_usuarios"):
            return
        # ADV-08: whitelist de roles válidos para evitar consultas con valores arbitrarios
        _raw_role = parse_qs(urlparse(self.path).query).get("role", [None])[0]
        role_filter = _raw_role if _raw_role in ROLES_VALIDOS else None
        base_q = """
            SELECT u.id, u.username, u.display_name, u.email, u.role, u.is_active,
                   u.pin_set, u.created_by, u.created_at, u.last_login,
                   u.failed_attempts, u.locked_until,
                   COUNT(pa.project_id) AS project_count
            FROM users u
            LEFT JOIN project_access pa ON pa.user_id = u.id
        """
        if role_filter:
            rows = db.execute(
                base_q + "WHERE u.role=? GROUP BY u.id ORDER BY u.role, u.created_at DESC",
                (role_filter,)
            ).fetchall()
        else:
            rows = db.execute(
                base_q + "GROUP BY u.id ORDER BY u.role, u.created_at DESC"
            ).fetchall()
        return self._send_json(200, {"ok": True, "users": [dict(r) for r in rows]})

    def _admin_evidence_storage_status(self, user):
        """GET /admin/evidence/storage-status (solo superadministrador, solo lectura): destino de evidencias que
        elegiria la configuracion, si R2 esta configurado y responde, y cuantas imagenes (y bytes) hay por destino.
        No devuelve credenciales ni direcciones."""
        db = _get_db()
        if not self._exigir(db, user, "gestionar_usuarios"):
            return
        r2_conf = bool(_r2 is not None and _r2.is_configured())
        try:
            r2_resp = bool(r2_conf and evidence_store.destino("r2").responde())
        except Exception:
            r2_resp = False
        por = {n: {"cantidad": 0, "bytes": 0} for n in evidence_store.DESTINOS}
        for r in db.execute("SELECT COALESCE(storage, 'db') AS st, COUNT(*) AS n, COALESCE(SUM(size_bytes), 0) AS b "
                            "FROM evidence_images GROUP BY COALESCE(storage, 'db')").fetchall():
            por.setdefault(r["st"], {"cantidad": 0, "bytes": 0}).update({"cantidad": int(r["n"]), "bytes": int(r["b"])})
        sin_huella = db.execute("SELECT COUNT(*) AS n FROM evidence_images WHERE sha256 IS NULL OR sha256 = ''").fetchone()["n"]
        recod = db.execute("SELECT COUNT(*) AS n, COALESCE(SUM(size_bytes), 0) AS b FROM evidence_images "
                           "WHERE recodificada_antes=1").fetchone()
        comp = db.execute("SELECT COUNT(*) AS n, COALESCE(SUM(size_bytes), 0) AS b FROM evidence_images "
                          "WHERE recodificada_antes=2").fetchone()
        with _CONTADOR_EVIDENCIA_LOCK:
            pedidos = dict(_CONTADOR_EVIDENCIA)
        return self._send_json(200, {
            "ok": True,
            "destino_elegido": evidence_store.elegir_destino(os.environ, os.environ.get("DATABASE_URL", ""), r2_conf),
            "escritura_actual": "db",               # hasta el paso 1.4 todo se sigue guardando inline en la base
            "r2": {"configurado": r2_conf, "responde": r2_resp},
            "por_storage": por,
            "filas_sin_huella": int(sin_huella),
            "recodificadas_antes": {"cantidad": int(recod["n"]), "bytes": int(recod["b"])},
            "comprimidas_sin_perdida": {"cantidad": int(comp["n"]), "bytes": int(comp["b"])},
            "pedidos_desde_arranque": pedidos,
        })

    # ── Registro de auditoría del servidor (solo lectura, solo admin) ────────
    def _admin_audit_events(self, user, export=False):
        """GET /admin/audit-events[/export]. Lee audit_events; no existe ninguna ruta que la modifique.
        Filtros opcionales: desde, hasta, usuario, accion (prefijo), project_id; limit/offset (solo JSON)."""
        db = _get_db()
        if not self._exigir(db, user, "ver_auditoria"):
            return
        qs = parse_qs(urlparse(self.path).query, keep_blank_values=True, max_num_fields=40)

        def uno(nombre):
            return qs.get(nombre, [None])[0]

        def falla(msg):
            return self._send_json(400, {"ok": False, "error": msg})

        def texto(nombre, maximo, etiqueta):
            v = uno(nombre)
            if v is None or v.strip() == "":
                return None, None
            v = v.strip()
            if len(v) > maximo or any(ord(c) < 32 or ord(c) == 127 for c in v):
                return None, f"El filtro «{etiqueta}» no es válido (hasta {maximo} caracteres, sin caracteres de control)."
            return v, None

        usuario, e1 = texto("usuario", 100, "usuario")
        accion, e2 = texto("accion", 64, "acción")
        proyecto, e3 = texto("project_id", 100, "proyecto")
        for e in (e1, e2, e3):
            if e:
                return falla(e)

        def fecha(nombre, es_hasta):
            v = uno(nombre)
            if v is None or v.strip() == "":
                return None, None
            v = v.strip()
            msg = (f"El valor de «{nombre}» no es una fecha válida. Usá AAAA-MM-DD o "
                   f"AAAA-MM-DDThh:mm[:ss][Z|±hh:mm].")
            if len(v) > 40:
                return None, msg
            mm = re.fullmatch(
                r"(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d{1,6})?)?(Z|[+\- ]\d{2}:\d{2})?)?", v)
            if not mm:
                return None, msg
            try:
                y, mo, d = int(mm.group(1)), int(mm.group(2)), int(mm.group(3))
                solo_fecha = mm.group(4) is None
                hh = int(mm.group(4) or 0)
                mi = int(mm.group(5) or 0)
                ss = int(mm.group(6) or 0)
                zona = mm.group(7)
                if zona and zona != "Z":
                    signo = -1 if zona[0] == "-" else 1   # un "+" sin codificar llega como espacio
                    zh, zm = int(zona[1:3]), int(zona[4:6])
                    if zh > 23 or zm > 59:
                        return None, msg
                    delta = datetime.timedelta(hours=zh, minutes=zm) * signo
                else:
                    delta = datetime.timedelta(0)
                if y < 1970:
                    return None, msg
                dt = datetime.datetime(y, mo, d, hh, mi, ss)
                seg = (dt - delta - datetime.datetime(1970, 1, 1)).total_seconds()
            except (ValueError, OverflowError):
                return None, msg
            if solo_fecha and es_hasta:
                return (seg + 86400.0, False), None   # "hasta" con solo fecha incluye todo ese día
            return (seg, True), None

        desde, e = fecha("desde", False)
        if e:
            return falla(e)
        hasta, e = fecha("hasta", True)
        if e:
            return falla(e)
        if desde and hasta and desde[0] > hasta[0]:
            return falla("La fecha «desde» no puede ser posterior a «hasta».")

        def entero(nombre, defecto, minimo):
            v = uno(nombre)
            if v is None:
                return defecto, None
            if not re.fullmatch(r"-?\d{1,12}", v.strip()):
                return None, f"«{nombre}» tiene que ser un número entero."
            n = int(v.strip())
            if n < minimo or n > 10**9:
                return None, f"«{nombre}» está fuera de rango."
            return n, None

        # limit/offset se validan siempre; el CSV los ignora (sale todo lo filtrado, hasta 5000 filas).
        limit, e = entero("limit", 50, 1)
        if e:
            return falla(e)
        limit = min(limit, 200)
        offset, e = entero("offset", 0, 0)
        if e:
            return falla(e)

        cond, params = [], []
        if desde:
            cond.append("created_at >= ?")
            params.append(desde[0])
        if hasta:
            cond.append("created_at <= ?" if hasta[1] else "created_at < ?")
            params.append(hasta[0])
        if usuario:
            cond.append("LOWER(username) = LOWER(?)")
            params.append(usuario)
        if accion:
            esc = accion.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            cond.append("action LIKE ? ESCAPE '\\'")
            params.append(esc + "%")
        if proyecto:
            cond.append("project_id = ?")
            params.append(proyecto)
        # Quien no es superadministrador (ni el modo desarrollo) NO ve los eventos del superadministrador ni los de
        # proyectos donde no es miembro. El filtro va en el SQL (no despues de paginar): el total y las paginas no
        # delatan que hay eventos ocultos. "Autor superadministrador" = el username del evento coincide (sin
        # distinguir mayusculas) con un usuario que HOY tiene is_superadmin=1. Los eventos se registran siempre.
        ident = _identidad(user)
        if not (ident["sa"] or ident["dev"]):
            cond.append("NOT EXISTS (SELECT 1 FROM users su WHERE COALESCE(su.is_superadmin, 0) = 1 "
                        "AND LOWER(su.username) = LOWER(audit_events.username))")
            cond.append("project_id IN (SELECT pa.project_id FROM project_access pa JOIN users mu "
                        "ON mu.id = pa.user_id WHERE mu.username = ? AND mu.is_active = 1)")
            params.append(ident["username"])
        donde = (" WHERE " + " AND ".join(cond)) if cond else ""
        cols = "id, project_id, doc_type, username, action, detail, ip, created_at"
        try:
            if export:
                rows = db.execute(
                    f"SELECT {cols} FROM audit_events{donde} ORDER BY created_at DESC, id DESC LIMIT 5000",
                    tuple(params)).fetchall()
                total = len(rows)
            else:
                total = db.execute(f"SELECT COUNT(*) AS n FROM audit_events{donde}", tuple(params)).fetchone()["n"]
                rows = db.execute(
                    f"SELECT {cols} FROM audit_events{donde} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
                    tuple(params) + (limit, offset)).fetchall()
        except Exception:
            return self._send_json(500, {"ok": False, "error": "No se pudo leer el registro de auditoría."})
        eventos = [dict(r) for r in rows]
        if not export:
            return self._send_json(200, {"ok": True, "total": int(total), "eventos": eventos})

        def celda(v):
            if v is None:
                return ""
            s = str(v)
            return ("'" + s) if s and s[0] in "=+-@\t\r" else s

        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\r\n")
        w.writerow(["id", "fecha_hora_utc", "usuario", "accion", "proyecto", "documento", "detalle", "ip"])
        for ev in eventos:
            try:
                f = (datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=float(ev["created_at"]))).strftime("%Y-%m-%d %H:%M:%S")
            except (TypeError, ValueError, OverflowError):
                f = ""
            w.writerow([ev["id"], f, celda(ev["username"]), celda(ev["action"]), celda(ev["project_id"]),
                        celda(ev["doc_type"]), celda(ev["detail"]), celda(ev["ip"])])
        # Constancia: quién exportó el registro y con qué filtros (INSERT del propio servidor, no de la API).
        try:
            filtros = ", ".join(f"{k}={v}" for k, v in (("desde", uno("desde")), ("hasta", uno("hasta")), ("usuario", usuario),
                                                       ("accion", accion), ("proyecto", proyecto)) if v)
            db.execute(
                "INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) "
                "VALUES (NULL, NULL, ?, 'admin_audit_export', ?, ?, ?)",
                (user.get("u"), f"Exportó el registro de auditoría ({len(eventos)} filas" + (f"; {filtros}" if filtros else "") + ")",
                 self._get_client_ip(), time.time()))
        except Exception:
            pass
        body = ("﻿" + buf.getvalue()).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", 'attachment; filename="registro-auditoria.csv"')
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        _send_cors_headers(self)
        _add_sec_headers(self)
        self.end_headers()
        self.wfile.write(body)

    def _admin_user_get(self, user_id, user):
        db = _get_db()
        if not self._exigir(db, user, "gestionar_usuarios"):
            return
        # NEW-05: validar UUID para prevenir timing oracle y errores de DB
        if not _is_valid_uuid(user_id):
            return self._send_json(404, {"ok": False, "error": "Usuario no encontrado"})
        row = db.execute(
            "SELECT id, username, display_name, email, role, is_active, pin_set, "
            "created_by, created_at, updated_at, last_login FROM users WHERE id=?", (user_id,)
        ).fetchone()
        if not row:
            return self._send_json(404, {"ok": False, "error": "Usuario no encontrado"})
        access = db.execute("""
            SELECT pa.project_id, pa.access_level, pa.granted_at, p.name AS project_name
            FROM project_access pa
            LEFT JOIN projects p ON p.id = pa.project_id
            WHERE pa.user_id = ? ORDER BY pa.granted_at DESC
        """, (user_id,)).fetchall()
        result = dict(row)
        result["access"] = [dict(a) for a in access]
        return self._send_json(200, {"ok": True, "user": result})

    def _admin_user_create(self, user):
        if not self._exigir(_get_db(), user, "gestionar_usuarios"):
            return
        data = self._read_json_body()
        if data is None:
            return
        username     = str(data.get("username", "")).strip().lower()
        display_name = str(data.get("display_name", "")).strip() or username
        email        = str(data.get("email", "")).strip().lower() or None
        role         = str(data.get("role", "")).strip()
        password     = str(data.get("password", "")).strip()
        pin          = str(data.get("pin", "")).strip()

        if not username:
            return self._send_json(400, {"ok": False, "error": "username requerido"})
        if len(username) > _MAX_USERNAME_LEN:
            return self._send_json(400, {"ok": False, "error": f"username demasiado largo (máx {_MAX_USERNAME_LEN})"})
        if len(display_name) > _MAX_DISPLAYNAME_LEN:
            return self._send_json(400, {"ok": False, "error": f"display_name demasiado largo (máx {_MAX_DISPLAYNAME_LEN})"})
        if email and len(email) > _MAX_EMAIL_LEN:
            return self._send_json(400, {"ok": False, "error": f"email demasiado largo (máx {_MAX_EMAIL_LEN})"})
        if role == "client":
            return self._send_json(400, {"ok": False, "code": "rol_cliente_no_permitido", "error": _MSG_ROL_CLIENTE})
        if role not in ROLES_VALIDOS:
            return self._send_json(400, {"ok": False, "error": "El rol debe ser admin, analyst o auditor"})
        if email and "@" not in email:
            return self._send_json(400, {"ok": False, "error": "email inválido"})

        pin_hash = None
        if not password:
            return self._send_json(400, {"ok": False, "error": "password requerido para admin/analyst/auditor"})
        if len(password) < 8:
            return self._send_json(400, {"ok": False, "error": "password debe tener al menos 8 caracteres"})
        if len(password) > 256:
            return self._send_json(400, {"ok": False, "error": "password demasiado largo"})
        password_hash = _pbkdf2_hash(password)

        user_id = str(uuid.uuid4())
        now     = time.time()
        db      = _get_db()
        try:
            db.execute(
                "INSERT INTO users "
                "(id, username, display_name, email, password_hash, pin_hash, pin_set, role, "
                "is_active, must_change_password, created_by, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 0, ?, 1, 1, ?, ?, ?)",
                (user_id, username, display_name, email, password_hash, pin_hash,
                 role, user.get("u"), now, now)
            )
        except Exception as e:
            if "UNIQUE" in str(e).upper():
                return self._send_json(409, {"ok": False, "error": f"Usuario '{username}' ya existe"})
            print(f"[DB] Error al crear usuario: {e}")
            return self._send_json(500, {"ok": False, "error": "Error interno al crear usuario."})
        # NEW-11: audit trail para creación de usuario
        db.execute("""
            INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
            VALUES (NULL, NULL, ?, 'admin_user_create', ?, ?, ?)
        """, (user.get("u"), f"Creó usuario '{username}' con rol '{role}'",
              self._get_client_ip(), now))
        _send_security_alert(
            f"Nuevo usuario creado: {username}",
            f"<p><strong>{_html_mod.escape(user.get('d', user.get('u', '?')))}</strong> creó el usuario "
            f"<strong>{_html_mod.escape(username)}</strong> con rol <strong>{_html_mod.escape(role)}</strong>.</p>"
            f"<p>IP: <code>{_html_mod.escape(self._get_client_ip())}</code></p>"
        )
        return self._send_json(201, {"ok": True, "id": user_id, "username": username, "role": role})

    def _admin_user_update(self, user_id, admin_user):
        if not self._exigir(_get_db(), admin_user, "gestionar_usuarios"):
            return
        if not _is_valid_uuid(user_id):
            return self._send_json(404, {"ok": False, "error": "Usuario no encontrado"})
        data = self._read_json_body()
        if data is None:
            return
        db = _get_db()
        # BEGIN IMMEDIATE: los checks de "último admin" y el UPDATE deben ser atómicos.
        # Sin esto, dos PATCH concurrentes pueden degradar ambos admins simultáneamente (TOCTOU).
        desactivado = False
        db.execute("BEGIN IMMEDIATE")
        try:
            row = db.execute("SELECT id, username, role, display_name, email, is_active, COALESCE(is_superadmin, 0) AS sa "
                "FROM users WHERE id=?", (user_id,)).fetchone()
            if not row:
                db.execute("ROLLBACK")
                return self._send_json(404, {"ok": False, "error": "Usuario no encontrado"})
            # El superadministrador es la cuenta con is_superadmin=1 (leida de la base en esta misma transaccion), no un nombre.
            if row["sa"] and (
                "role" in data or "is_active" in data
            ):
                db.execute("ROLLBACK")
                return self._send_json(403, {
                    "ok": False,
                    "error": "El rol y el estado del superadministrador no pueden modificarse."
                })
            fields, vals = [], []
            audit_details = []
            if "display_name" in data:
                new_dn = str(data["display_name"]).strip()
                if len(new_dn) > _MAX_DISPLAYNAME_LEN:
                    db.execute("ROLLBACK")
                    return self._send_json(400, {"ok": False, "error": f"display_name excede {_MAX_DISPLAYNAME_LEN} caracteres"})
                fields.append("display_name=?"); vals.append(new_dn)
                audit_details.append(f"display_name: '{row['display_name'] or ''}' → '{new_dn}'")
            if "email" in data:
                em = str(data["email"]).strip().lower() or None
                if em and "@" not in em:
                    db.execute("ROLLBACK")
                    return self._send_json(400, {"ok": False, "error": "email inválido"})
                if em and len(em) > _MAX_EMAIL_LEN:
                    db.execute("ROLLBACK")
                    return self._send_json(400, {"ok": False, "error": f"email excede {_MAX_EMAIL_LEN} caracteres"})
                fields.append("email=?"); vals.append(em)
                audit_details.append(f"email: '{row['email'] or ''}' → '{em or ''}'")
            if "role" in data:
                r = str(data["role"]).strip()
                if r not in ROLES_VALIDOS:
                    db.execute("ROLLBACK")
                    return self._send_json(400, {"ok": False, "error": "El rol debe ser admin, analyst o auditor"})
                if r == "client" and row["role"] != "client":
                    db.execute("ROLLBACK")
                    return self._send_json(400, {"ok": False, "code": "rol_cliente_no_permitido", "error": _MSG_ROL_CLIENTE})
                # ADV-18: proteger al último admin de ser degradado a otro rol
                if row["role"] == "admin" and r != "admin":
                    admin_count = db.execute(
                        "SELECT COUNT(*) AS n FROM users WHERE role='admin' AND is_active=1"
                    ).fetchone()["n"]
                    if admin_count <= 1:
                        db.execute("ROLLBACK")
                        return self._send_json(400, {
                            "ok": False,
                            "error": "No se puede cambiar el rol del último administrador activo."
                        })
                fields.append("role=?"); vals.append(r)
                if r != row["role"]:
                    audit_details.append(f"rol: {row['role']} → {r}")
            if "is_active" in data:
                new_active = 1 if data["is_active"] else 0
                # ADV-18: no desactivar al último admin
                if row["role"] == "admin" and not new_active:
                    admin_count = db.execute(
                        "SELECT COUNT(*) AS n FROM users WHERE role='admin' AND is_active=1"
                    ).fetchone()["n"]
                    if admin_count <= 1:
                        db.execute("ROLLBACK")
                        return self._send_json(400, {
                            "ok": False,
                            "error": "No se puede desactivar el último administrador activo."
                        })
                fields.append("is_active=?"); vals.append(new_active)
                desactivado = not new_active
                audit_details.append(f"is_active: {'activo' if row['is_active'] else 'inactivo'} → {'activo' if new_active else 'inactivo'}")
            if not fields:
                db.execute("ROLLBACK")
                return self._send_json(400, {"ok": False, "error": "Nada que actualizar"})
            now = time.time()
            fields.append("updated_at=?"); vals.append(now)
            vals.append(user_id)
            db.execute(f"UPDATE users SET {', '.join(fields)} WHERE id=?", vals)
            # ALCOA+: toda modificación de usuario queda registrada (display_name, email, role, is_active)
            db.execute("""
                INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                VALUES (NULL, NULL, ?, 'admin_user_update', ?, ?, ?)
            """, (admin_user.get("u"),
                  f"Actualizó usuario '{row['username']}': {', '.join(audit_details)}",
                  self._get_client_ip(), now))
            db.execute("COMMIT")
            if desactivado:
                _cerrar_sesiones_moviles(db, row["username"])
        except Exception:
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            raise
        return self._send_json(200, {"ok": True})

    def _admin_user_delete(self, user_id, admin_user):
        if not self._exigir(_get_db(), admin_user, "gestionar_usuarios"):
            return
        if not _is_valid_uuid(user_id):
            return self._send_json(404, {"ok": False, "error": "Usuario no encontrado"})
        db = _get_db()
        # BEGIN IMMEDIATE: el check de "último admin" y el DELETE deben ser atómicos (TOCTOU).
        db.execute("BEGIN IMMEDIATE")
        try:
            target = db.execute("SELECT id, username, role, COALESCE(is_superadmin, 0) AS sa FROM users WHERE id=?", (user_id,)).fetchone()
            if not target:
                db.execute("ROLLBACK")
                return self._send_json(404, {"ok": False, "error": "Usuario no encontrado"})
            if target["sa"]:
                db.execute("ROLLBACK")
                return self._send_json(403, {"ok": False, "error": "El superadministrador no puede eliminarse."})
            # NEW-07: comparar correctamente por username (admin_user["u"] es username, no UUID)
            if target["username"] == admin_user.get("u"):
                db.execute("ROLLBACK")
                return self._send_json(400, {"ok": False, "error": "No podés borrar tu propio usuario"})
            # NEW-07: proteger el último admin
            if target["role"] == "admin":
                admin_count = db.execute(
                    "SELECT COUNT(*) AS n FROM users WHERE role='admin' AND is_active=1"
                ).fetchone()["n"]
                if admin_count <= 1:
                    db.execute("ROLLBACK")
                    return self._send_json(400, {"ok": False, "error": "No se puede eliminar el último administrador"})
            now = time.time()
            db.execute("DELETE FROM users WHERE id=?", (user_id,))
            db.execute("""
                INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                VALUES (NULL, NULL, ?, 'admin_user_delete', ?, ?, ?)
            """, (admin_user.get("u"), f"Eliminó usuario '{target['username']}' (rol: {target['role']})",
                  self._get_client_ip(), now))
            db.execute("COMMIT")
            _cerrar_sesiones_moviles(db, target["username"])
            _send_security_alert(
                f"Usuario eliminado: {target['username']}",
                f"<p><strong>{_html_mod.escape(admin_user.get('d', admin_user.get('u', '?')))}</strong> eliminó "
                f"al usuario <strong>{_html_mod.escape(target['username'])}</strong> "
                f"(rol: {_html_mod.escape(target['role'])}).</p>"
                f"<p>IP: <code>{_html_mod.escape(self._get_client_ip())}</code></p>"
            )
        except Exception:
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            raise
        return self._send_json(200, {"ok": True})

    def _admin_user_unlock(self, user_id, admin_user):
        """Desbloquea una cuenta bloqueada por intentos fallidos y resetea el contador."""
        # SEC-FIX-AUTH008: solo superadmin puede desbloquear cuentas
        if not self._exigir(_get_db(), admin_user, "gestionar_usuarios"):
            return
        if not _is_valid_uuid(user_id):
            return self._send_json(404, {"ok": False, "error": "Usuario no encontrado"})
        db = _get_db()
        row = db.execute("SELECT username FROM users WHERE id=?", (user_id,)).fetchone()
        if not row:
            return self._send_json(404, {"ok": False, "error": "Usuario no encontrado"})
        now = time.time()
        db.execute(
            "UPDATE users SET failed_attempts=0, locked_until=NULL, updated_at=? WHERE id=?",
            (now, user_id)
        )
        db.execute("""
            INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
            VALUES (NULL, NULL, ?, 'admin_user_unlock', ?, ?, ?)
        """, (admin_user.get("u"), f"Desbloqueó cuenta de '{row['username']}'",
              self._get_client_ip(), now))
        return self._send_json(200, {"ok": True, "username": row["username"]})

    def _admin_user_set_password(self, user_id, admin_user):
        # SEC-FIX-AUTH002: solo superadmin puede cambiar contraseñas (incluida la del superadmin)
        if not self._exigir(_get_db(), admin_user, "gestionar_usuarios"):
            return
        # NEW-05: validar UUID
        if not _is_valid_uuid(user_id):
            return self._send_json(404, {"ok": False, "error": "Usuario no encontrado"})
        data = self._read_json_body()
        if data is None:
            return
        password = str(data.get("password", "")).strip()
        if not password or len(password) < 8 or len(password) > 256:
            return self._send_json(400, {"ok": False, "error": "password debe tener 8-256 caracteres"})
        db = _get_db()
        row = db.execute("SELECT username, role FROM users WHERE id=?", (user_id,)).fetchone()
        if not row:
            return self._send_json(404, {"ok": False, "error": "Usuario no encontrado"})
        if row["role"] == "client":
            return self._send_json(400, {"ok": False, "error": "Los clientes usan PIN, no contraseña"})
        now = time.time()
        db.execute(
            "UPDATE users SET password_hash=?, updated_at=? WHERE id=?",
            (_pbkdf2_hash(password), now, user_id)
        )
        # NEW-11: audit trail para cambio de contraseña por admin (mismo timestamp que el UPDATE)
        db.execute("""
            INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
            VALUES (NULL, NULL, ?, 'admin_set_password', ?, ?, ?)
        """, (admin_user.get("u"), f"Cambió contraseña de usuario '{row['username']}'",
              self._get_client_ip(), now))
        return self._send_json(200, {"ok": True})

    def _admin_user_pin_set(self, user_id, admin_user):
        # SEC-FIX-F03: solo superadmin puede resetear PIN de clientes (impersonación en firmas electrónicas)
        if not self._exigir(_get_db(), admin_user, "gestionar_usuarios"):
            return
        if not _is_valid_uuid(user_id):
            return self._send_json(404, {"ok": False, "error": "Usuario no encontrado"})
        data = self._read_json_body()
        if data is None:
            return
        pin = str(data.get("pin", "")).strip()
        if not pin or len(pin) < _PIN_MIN_LEN or len(pin) > _PIN_MAX_LEN or not pin.isdigit():
            return self._send_json(400, {"ok": False, "error": f"PIN debe ser {_PIN_MIN_LEN}-{_PIN_MAX_LEN} dígitos numéricos"})
        db = _get_db()
        row = db.execute("SELECT username, role FROM users WHERE id=?", (user_id,)).fetchone()
        if not row:
            return self._send_json(404, {"ok": False, "error": "Usuario no encontrado"})
        if row["role"] != "client":
            return self._send_json(400, {"ok": False, "error": "Solo usuarios cliente usan PIN"})
        now_pr = time.time()
        db.execute(
            "UPDATE users SET pin_hash=?, pin_set=0, updated_at=? WHERE id=?",
            (_pbkdf2_hash(pin), now_pr, user_id)
        )
        # ALCOA+: credencial de firma electrónica resetada por admin (21 CFR Part 11 §11.300(d))
        db.execute("""
            INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
            VALUES (NULL, NULL, ?, 'admin_pin_reset', ?, ?, ?)
        """, (admin_user.get("u"),
              f"Reseteó PIN del usuario '{row['username']}'",
              self._get_client_ip(), now_pr))
        return self._send_json(200, {"ok": True})

    def _admin_access_grant(self, user_id, user):
        """POST /admin/users/{uid}/access: lo usan el superadministrador (cualquier proyecto) y el administrador
        miembro (solo hacia analistas y auditores). El proyecto viene en el cuerpo: se lee, se decide y recien
        despues se valida el resto."""
        data = self._read_json_body()
        if data is None:
            return
        project_id = data.get("project_id")
        if not isinstance(project_id, str):
            project_id = ""
        project_id = project_id.strip()
        if not self._exigir(_get_db(), user, "administrar_accesos", project_id):
            return
        level = data.get("access_level", "read")
        res = self._acceso_dar(user, project_id, user_id, level.strip() if isinstance(level, str) else "")
        if res is not None:
            return self._send_json(200, {"ok": True})

    def _acceso_destino(self, db, user, project_id, user_id):
        """Lee el destinatario y decide administrar_accesos con SU rol real (para el administrador: solo
        analyst o auditor; el superadministrador cuenta como admin). Devuelve la fila o None (ya respondio)."""
        if not isinstance(user_id, str) or not _is_valid_uuid(user_id):
            self._send_json(404, {"ok": False, "error": "Usuario no encontrado"})
            return None
        target = db.execute("SELECT id, username, role, is_active, COALESCE(is_superadmin, 0) AS sa "
                            "FROM users WHERE id=?", (user_id,)).fetchone()
        if not target:
            self._send_json(404, {"ok": False, "error": "Usuario no encontrado"})
            return None
        rol_destino = "admin" if target["sa"] else (target["role"] or "")
        if not self._exigir(db, user, "administrar_accesos", project_id, rol_destino=rol_destino):
            return None
        return target

    def _acceso_dar(self, user, project_id, user_id, access_level):
        """Da acceso a un proyecto. Devuelve {"user_id","project_id"} o None si ya respondio."""
        db = _get_db()
        if not self._exigir(db, user, "administrar_accesos", project_id):
            return None
        target = self._acceso_destino(db, user, project_id, user_id)
        if target is None:
            return None
        if target["sa"]:
            self._send_json(400, {"ok": False, "error": "El superadministrador no trabaja en proyectos: no necesita acceso."})
            return None
        if target["role"] == "client":
            self._send_json(400, {"ok": False, "error": "Los clientes no entran a Alfa; su acceso se da en Omega."})
            return None
        if target["role"] not in ROLES_DE_TRABAJO:
            self._send_json(400, {"ok": False, "error": "Ese rol no trabaja en proyectos."})
            return None
        if access_level not in ("read", "sign"):
            self._send_json(400, {"ok": False, "error": "access_level debe ser 'read' o 'sign'"})
            return None
        proj = db.execute("SELECT name FROM projects WHERE id=?", (project_id,)).fetchone()
        if not proj:
            self._send_json(404, {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"})
            return None
        now = time.time()
        db.execute("""
            INSERT INTO project_access
              (user_id, project_id, access_level, granted_by, granted_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id, project_id) DO UPDATE SET
              access_level=excluded.access_level,
              granted_by=excluded.granted_by,
              granted_at=excluded.granted_at
        """, (target["id"], project_id, access_level, user.get("u"), now))
        # NEW-11: audit trail para otorgamiento de acceso (quien, a quien, que proyecto)
        db.execute("""
            INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
            VALUES (?, NULL, ?, 'admin_access_grant', ?, ?, ?)
        """, (project_id, user.get("u"),
              f"Otorgó acceso '{access_level}' a '{target['username']}' en proyecto '{proj['name']}'",
              self._get_client_ip(), now))
        return {"user_id": target["id"], "project_id": project_id}

    def _admin_access_revoke(self, user_id, project_id, user):
        """DELETE /admin/users/{uid}/access/{pid} (superadministrador o administrador miembro)."""
        res = self._acceso_quitar(user, project_id, user_id)
        if res is not None:
            return self._send_json(200, {"ok": True, "removed": res["removed"]})

    def _acceso_quitar(self, user, project_id, user_id):
        """Quita el acceso a un proyecto y corta las sesiones moviles de ese usuario en ese proyecto.
        Devuelve {"user_id","project_id","removed"} o None si ya respondio."""
        db = _get_db()
        if not self._exigir(db, user, "administrar_accesos", project_id):
            return None
        target = self._acceso_destino(db, user, project_id, user_id)
        if target is None:
            return None
        existia = db.execute("SELECT 1 FROM project_access WHERE user_id=? AND project_id=?",
                             (target["id"], project_id)).fetchone() is not None
        if existia:
            db.execute("DELETE FROM project_access WHERE user_id=? AND project_id=?", (target["id"], project_id))
            proj = db.execute("SELECT name FROM projects WHERE id=?", (project_id,)).fetchone()
            db.execute("""
                INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at)
                VALUES (?, NULL, ?, 'admin_access_revoke', ?, ?, ?)
            """, (project_id, user.get("u"),
                  f"Revocó acceso de '{target['username']}' en proyecto '{proj['name'] if proj else project_id}'",
                  self._get_client_ip(), time.time()))
        _cerrar_sesiones_moviles(db, target["username"], project_id)
        return {"user_id": target["id"], "project_id": project_id, "removed": existia}

    # ── Accesos por proyecto (administrador y superadministrador) ────────────

    def _api_project_members(self, proj_id, user):
        """GET /api/projects/{P}/members -> {ok, members:[{user_id, username, display_name, role, is_active,
        granted_at, granted_by}]} ordenados por nombre visible. Nunca incluye al superadministrador."""
        db = _get_db()
        if not self._exigir(db, user, "ver_miembros", proj_id):
            return
        rows = db.execute(
            "SELECT u.id, u.username, u.display_name, u.role, u.is_active, pa.granted_at, pa.granted_by "
            "FROM project_access pa JOIN users u ON u.id = pa.user_id "
            "WHERE pa.project_id = ? AND COALESCE(u.is_superadmin, 0) = 0 "
            "AND u.role IN ('admin', 'analyst', 'auditor')", (proj_id,)).fetchall()
        nombres_sa = _nombres_superadmin(db)
        miembros = [{
            "user_id": r["id"], "username": r["username"], "display_name": r["display_name"] or r["username"],
            "role": r["role"], "is_active": bool(r["is_active"]),
            "granted_at": float(r["granted_at"]) if r["granted_at"] is not None else None,
            "granted_by": _enmascarar_actor(r["granted_by"], user, nombres_sa),
        } for r in rows]
        miembros.sort(key=lambda m: (m["display_name"].lower(), m["username"]))
        return self._send_json(200, {"ok": True, "members": miembros})

    def _api_project_member_candidates(self, proj_id, user):
        """GET /api/projects/{P}/members/candidatos -> {ok, candidatos:[{id, displayName, role}]}: usuarios activos
        de trabajo que todavia no son miembros (para el administrador, solo analyst o auditor). Nada mas (sin correo, PIN ni fechas)."""
        db = _get_db()
        if not self._exigir(db, user, "administrar_accesos", proj_id):
            return
        # El administrador solo puede sumar analistas y auditores; el superadministrador tambien administradores
        # (si no, un proyecto que crea el quedaria sin nadie que lo trabaje). Los roles salen de constantes, no de la peticion.
        ident = _identidad(user)
        roles = ("admin", "analyst", "auditor") if (ident["sa"] or ident["dev"]) else ("analyst", "auditor")
        rows = db.execute(
            "SELECT u.id, u.display_name, u.username, u.role FROM users u "
            "WHERE u.is_active = 1 AND COALESCE(u.is_superadmin, 0) = 0 "
            "AND u.role IN (%s) "
            "AND NOT EXISTS (SELECT 1 FROM project_access pa WHERE pa.user_id = u.id AND pa.project_id = ?)"
            % ",".join("?" * len(roles)), roles + (proj_id,)).fetchall()
        cands = [{"id": r["id"], "displayName": r["display_name"] or r["username"], "role": r["role"]} for r in rows]
        cands.sort(key=lambda c: (c["displayName"].lower(), c["id"]))
        return self._send_json(200, {"ok": True, "candidatos": cands})

    def _api_project_member_add(self, proj_id, user):
        """POST /api/projects/{P}/members {user_id} -> {ok, user_id, project_id}."""
        db = _get_db()
        if not self._exigir(db, user, "administrar_accesos", proj_id):
            return
        data = self._read_json_body()
        if data is None:
            return
        uid = data.get("user_id")
        if not isinstance(uid, str) or not uid.strip():
            return self._send_json(400, {"ok": False, "error": "user_id requerido"})
        res = self._acceso_dar(user, proj_id, uid.strip(), "read")
        if res is not None:
            return self._send_json(200, {"ok": True, **res})

    def _api_project_member_remove(self, proj_id, uid, user):
        """DELETE /api/projects/{P}/members/{U} -> {ok, user_id, project_id, removed}."""
        res = self._acceso_quitar(user, proj_id, uid)
        if res is not None:
            return self._send_json(200, {"ok": True, **res})

    # ── Firma server-side con PIN ─────────────────────────────────────────────

    def _read_json_body(self, max_bytes=None, api_errors=False, claves_unicas=False, mensaje_413=None,
                        plazo_total=None, mensaje_lento=None):
        """Lee y parsea el cuerpo JSON. max_bytes (default MAX_SESSION_BYTES) topa tanto el cuerpo tal como llega
        como el ya descomprimido. claves_unicas=True rechaza (400) un objeto con una clave repetida en cualquier nivel,
        en vez de quedarse en silencio con la ultima. api_errors=True responde con la forma de la API de documentos
        {ok, reason, error} (413 -> too_large) y descarta (sin guardarlo) un cuerpo demasiado grande para que el
        cliente alcance a leer la respuesta. plazo_total (segundos) topa el tiempo TOTAL de lectura del cuerpo: vencido
        responde 408 con reason "lento" (el timeout por defecto es por cada lectura, no total)."""
        limit = max_bytes or MAX_SESSION_BYTES

        def _fail(status, reason, msg):
            if api_errors:
                self._send_json(status, {"ok": False, "reason": reason, "error": msg})
            else:
                self._send_json(status, {"error": msg})
            return None

        try:
            length = int(self.headers.get("Content-Length", 0))
        except (ValueError, TypeError):
            length = 0
        # NEW-10: Content-Length negativo causaría rfile.read(-1) que bloquea el thread leyendo hasta EOF
        if length < 0:
            return _fail(400, "bad_request", "Content-Length inválido")
        if length > limit:
            if api_errors and length <= 4 * limit and plazo_total is not None:
                self._descartar_cuerpo(max_bytes=length, plazo=plazo_total)    # con plazo total: sin goteo infinito
            elif api_errors and length <= 4 * limit:
                try:
                    self.connection.settimeout(30)
                    restante = length
                    while restante > 0:
                        chunk = self.rfile.read(min(restante, 1024 * 1024))
                        if not chunk:
                            break
                        restante -= len(chunk)
                except Exception:
                    pass
                finally:
                    try:
                        self.connection.settimeout(None)
                    except Exception:
                        pass
            return _fail(413, "too_large", mensaje_413 or ("El documento supera el tamaño máximo de 5 MB." if api_errors
                                                           else "Payload demasiado grande"))
        # ALTA-2: timeout en lectura para prevenir slowloris (cliente lento bloquea el thread)
        try:
            if plazo_total is None:
                self.connection.settimeout(30)
                raw = self.rfile.read(length)
            else:
                limite_t = time.monotonic() + plazo_total
                trozos, falta = [], length
                lectura = self.rfile.read1 if hasattr(self.rfile, "read1") else self.rfile.read
                while falta > 0:
                    restante_t = limite_t - time.monotonic()
                    if restante_t <= 0:
                        raise TimeoutError
                    self.connection.settimeout(min(30, restante_t))
                    trozo = lectura(min(falta, 256 * 1024))
                    if not trozo:
                        break
                    trozos.append(trozo)
                    falta -= len(trozo)
                raw = b"".join(trozos)
                del trozos
        except (OSError, Exception):
            if plazo_total is not None:
                self.close_connection = True
                return _fail(408, "lento", mensaje_lento or "La carga tardó demasiado.")
            return _fail(408, "timeout", "Timeout leyendo request")
        finally:
            try:
                self.connection.settimeout(None)
            except Exception:
                pass
        # Cuerpo comprimido (el cliente comprime los snapshots grandes). El tope se aplica sobre el
        # tamaño DESCOMPRIMIDO: un cuerpo chico que se expande a cientos de MB (zip bomb) se rechaza.
        _enc = (self.headers.get("Content-Encoding") or "").strip().lower()
        if _enc in ("gzip", "x-gzip"):
            try:
                _d = zlib.decompressobj(16 + zlib.MAX_WBITS)
                raw = _d.decompress(raw, limit)
                if _d.unconsumed_tail:
                    return _fail(413, "too_large", mensaje_413 or ("El documento supera el tamaño máximo de 5 MB." if api_errors
                                                                   else "Payload demasiado grande"))
            except zlib.error:
                return _fail(400, "bad_request", "Cuerpo comprimido inválido")
        elif _enc not in ("", "identity"):
            return _fail(415, "unsupported_encoding", "Content-Encoding no soportado")
        try:
            datos = json.loads(raw.decode("utf-8"), object_pairs_hook=_sin_claves_repetidas if claves_unicas else None)
        except (ValueError, UnicodeDecodeError):
            return _fail(400, "bad_request", "JSON inválido")
        except RecursionError:
            return _fail(400, "bad_request", "JSON demasiado anidado")
        # Un NUL (en el JSON, barra-u0000) se quita de todos los textos y un sustituto suelto pasa a U+FFFD: en un solo
        # lugar, igual en SQLite y en PostgreSQL. Buscar la secuencia en los bytes evita recorrer los cuerpos que no la traen.
        if _SECUENCIA_NUL in raw or _RE_SUSTITUTO_ESCRITO.search(raw):
            try:
                datos = _sanear_json(datos)
            except RecursionError:
                return _fail(400, "bad_request", "JSON demasiado anidado")
        return datos

    def _serve_static(self):
        """Sirve archivos estaticos desde ROOT_DIR (default index.html)."""
        path = urlparse(self.path).path
        if path in ("/", ""):
            path = "/app.html"
        elif path.endswith("/") and path != "/":
            # Subdirectorio: intentar servir su index.html (ej. /captura/ → /captura/index.html)
            path = path + "index.html"
        elif path in ("/client", "/client/") or path == "/firmas" or path.startswith("/firmas/"):
            # Portales viejos eliminados (2026-09-02: el estático /firmas/ y, antes, /client/)
            # — redirigen a la Suite de Revisión y Firmas real (servicio separado).
            self.send_response(302)
            self.send_header("Location", _FIRMAS_BASE_URL or "/sin-acceso.html")
            self.end_headers()
            return

        # Sanitizar path — pathlib.resolve() resuelve ../ y symlinks
        # antes de comparar contra ROOT_DIR (inmune a encoding alternativo)
        try:
            import pathlib
            root_resolved = pathlib.Path(ROOT_DIR).resolve()
            full_path_obj = (root_resolved / path.lstrip("/")).resolve()
            # Verificar que el path resuelto siga dentro de ROOT_DIR
            full_path_obj.relative_to(root_resolved)  # lanza ValueError si sale
            full_path = str(full_path_obj)
        except (ValueError, Exception):
            self.send_response(403)
            _add_sec_headers(self)
            self.end_headers()
            return

        # Bloquear extensiones peligrosas aunque estén dentro de ROOT_DIR
        _BLOCKED_EXTS = {".env", ".py", ".pyc", ".db", ".sqlite", ".key", ".pem"}
        if pathlib.Path(full_path).suffix.lower() in _BLOCKED_EXTS:
            self.send_response(403)
            _add_sec_headers(self)
            self.end_headers()
            return

        # Allowlist de extensiones para archivos estáticos.
        # Cualquier extensión fuera de esta lista (incluyendo .bat, .toml, .yml,
        # .txt, .sh, requirements.txt, etc.) recibe 403 en lugar de servirse.
        _STATIC_ALLOWED = {
            ".html": "text/html; charset=utf-8",
            ".css":  "text/css; charset=utf-8",
            ".js":   "application/javascript; charset=utf-8",
            ".json": "application/json; charset=utf-8",
            ".png":  "image/png",
            ".jpg":  "image/jpeg",
            ".jpeg": "image/jpeg",
            ".gif":  "image/gif",
            ".svg":  "image/svg+xml",
            ".ico":  "image/x-icon",
            ".woff": "font/woff",
            ".woff2":"font/woff2",
            ".ttf":  "font/ttf",
        }

        ext = os.path.splitext(full_path)[1].lower()

        if not os.path.isfile(full_path):
            _404_body = (
                '<!DOCTYPE html><html lang="es"><head>'
                '<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                '<title>Página no encontrada</title>'
                '<style>*{box-sizing:border-box;margin:0;padding:0}'
                'body{font-family:system-ui,sans-serif;background:#0b1621;color:#dde6f0;'
                'display:flex;align-items:center;justify-content:center;min-height:100vh}'
                '.card{text-align:center;padding:48px 32px}'
                'h1{font-size:64px;font-weight:800;color:#1e3550;margin-bottom:8px}'
                'p{color:#5a7a96;margin-bottom:28px}'
                'a{color:#27a459;text-decoration:none;font-weight:600}'
                'a:hover{text-decoration:underline}</style></head>'
                '<body><div class="card">'
                '<h1>404</h1><p>La página que buscás no existe.</p>'
                '<a href="/">Volver al inicio</a>'
                '</div></body></html>'
            ).encode("utf-8")
            self.send_response(404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(_404_body)))
            _add_sec_headers(self, html=True)
            self.end_headers()
            self.wfile.write(_404_body)
            return

        if ext not in _STATIC_ALLOWED:
            self.send_response(403)
            _add_sec_headers(self)
            self.end_headers()
            return

        ctype = _STATIC_ALLOWED[ext]

        try:
            st = os.stat(full_path)
        except OSError:
            self.send_response(404)
            _add_sec_headers(self)
            self.end_headers()
            return
        # Validador por mtime+tamano: el navegador revalida siempre (no-cache) y el
        # servidor contesta 304 sin leer el archivo mientras no cambie.
        etag_base = '%x-%x' % (st.st_mtime_ns, st.st_size)
        quiere_gzip = (ext in _STATIC_COMPRIMIBLES
                       and _acepta_gzip(self.headers.get("Accept-Encoding", "")))
        etag = '"%s%s"' % (etag_base, "-gz" if quiere_gzip else "")

        _is_captura_html = path.startswith("/captura/") and ext == ".html"

        def _cabeceras_comunes():
            self.send_header("ETag", etag)
            # Revalida siempre: nunca sirve una version vieja. (Sin max-age/immutable ni
            # siquiera con ?v=: las versiones se bumpean a mano y un olvido serviria JS viejo.)
            self.send_header("Cache-Control", "no-cache")
            if ext in _STATIC_COMPRIMIBLES:
                self.send_header("Vary", "Accept-Encoding")
            _add_sec_headers(self, html=(ext == ".html"), allow_camera=_is_captura_html)

        if _etag_coincide(self.headers.get("If-None-Match", ""), etag):
            self.send_response(304)
            _cabeceras_comunes()
            self.end_headers()
            return

        data, gz = _static_contenido(full_path, st, ext in _STATIC_COMPRIMIBLES)
        cuerpo = gz if (quiere_gzip and gz is not None) else data
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(cuerpo)))
        if cuerpo is not data:
            self.send_header("Content-Encoding", "gzip")
        _cabeceras_comunes()
        self.end_headers()
        self.wfile.write(cuerpo)

    # ---------- HTTP methods ----------

    def do_OPTIONS(self):
        if self._anti_scanner():
            return
        self.send_response(204)
        _send_cors_headers(self)
        self.end_headers()

    def do_GET(self):
        if self._anti_scanner():
            return
        path = urlparse(self.path).path

        # ── Rutas públicas (sin autenticación) ───────────────────────────────
        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return

        # Assets estáticos — no contienen datos sensibles; la seguridad está
        # en los endpoints /api/ y /auth/. Servirlos sin DB evita pool exhaustion
        # cuando el browser lanza ~70 requests simultáneos al cargar la página.
        _STATIC_PREFIXES = ("/js/", "/css/", "/lib/", "/img/", "/fonts/")
        if any(path.startswith(p) for p in _STATIC_PREFIXES):
            return self._serve_static()

        if path == "/health":
            try:
                _get_db().execute("SELECT 1").fetchone()
                db_ok = True
            except Exception:
                db_ok = False
            status  = "ok" if db_ok else "db_error"
            code    = 200  if db_ok else 503
            return self._send_json(code, {"status": status, "service": "smart-validation"})

        if path == "/api/config":
            # Config pública no sensible -- el frontend la usa para armar el link real a la
            # Suite de Revisión y Firmas (antes apuntaba al portal estático viejo /firmas/).
            return self._send_json(200, {"ok": True, "firmas_url": _FIRMAS_BASE_URL})

        if path in ("/login", "/login.html"):
            if _is_auth_required():
                _u = _check_auth(self)
                # Sesión superseded → NO redirigir a /, mostrar login igual
                if _u and not _u.get("__superseded"):
                    self.send_response(302)
                    self.send_header("Location", "/")
                    self.end_headers()
                    return
            return self._serve_login_page()

        # Página pública — accesible sin auth (sesión expirada o superseded)
        if path == "/session-ended.html":
            return self._serve_static()

        if path == "/auth/session":
            user = _check_auth(self)
            if not user:
                if _sesion_de_cliente_rechazada(self):
                    return self._send_json(401, {"ok": False, "code": "cliente_sin_acceso",
                                                 "error": "Las cuentas de cliente no ingresan a Alfa."})
                return self._send_json(401, {"ok": False, "error": "No autenticado"})
            if user.get("__superseded"):
                return self._send_json(401, {"ok": False, "error": "Sesión reemplazada", "code": "SUPERSEDED"})
            resp = {
                "ok": True,
                "username": user["u"],
                "displayName": user["d"],
                "role": user.get("r", "admin"),
                "isSuperadmin": _is_superadmin(user),
            }
            if user.get("r") == "client":
                db = _get_db()
                row = db.execute(
                    "SELECT pin_set FROM users WHERE username=?", (user["u"],)
                ).fetchone()
                resp["pin_set"] = bool(row["pin_set"]) if row else False
            return self._send_json(200, resp)

        # Mobile sync - sin cookie (usan token propio en la URL)
        # C-4: en prod requiere SYNC_ENABLED=true + PUBLIC_URL en el entorno
        if path.startswith("/sync/"):
            if not _SYNC_ENABLED:
                return self._send_json(403, {"ok": False, "error": "Sync no habilitado. Setear SYNC_ENABLED=true y PUBLIC_URL."})

        # /sync/info se mueve después del auth (SEC-FIX-SEC01)

        if path.startswith("/sync/session/"):
            token = path[len("/sync/session/"):]
            cleanup_expired_sessions()
            sess = _get_valid_sync_session(token)
            if not sess:
                return self._send_json(404, {"error": "Sesion no encontrada o expirada"})
            # El mobile acaba de cargar — marcar como conectado para que el desktop lo detecte
            sess["mobile_connected"] = True
            try:
                recibidas = int(_get_db().execute("SELECT COUNT(*) AS n FROM mobile_photos WHERE session_ref=?",
                                                  (_sesion_ref(token),)).fetchone()["n"])
            except Exception:
                recibidas = 0
            return self._send_json(200, {
                "token": token,
                "session_data": sess["session_data"],
                "project_id": sess.get("project_id") or "",
                "photos_count": recibidas,
                "created_at": sess["created_at"],
            })

        if path.startswith("/sync/photos/"):
            token = path[len("/sync/photos/"):]
            sess = _get_valid_sync_session(token)
            if not sess:
                return self._send_json(404, {"error": "Sesion no encontrada"})
            # Las fotos ya no viajan por el token: quedan guardadas como evidencia pendiente y la PC las pide con su
            # sesion (GET /api/projects/{id}/mobile-photos). Un token (credencial del celular) no sirve para leer nada.
            return self._send_json(200, {
                "photos": [],
                "server_time": time.time(),
                "mobile_connected": sess.get("mobile_connected", False),
            })

        # ── Verificar autenticación para el resto ────────────────────────────
        user = _check_auth(self)
        # /firmas y /captura son públicos — cada uno maneja su propia autenticación vía token
        _is_firmas = path in ("/firmas", "/firmas/", "/firmas/index.html")
        _is_captura = path in ("/captura", "/captura/", "/captura/index.html")
        if (_is_auth_required() or not user) and not _is_firmas and not _is_captura:
            if not user:
                if path in ("/", "", "/client", "/client/") or path.endswith(".html"):
                    return self._redirect_to_login()
                return self._send_json(401, {"ok": False, "error": "No autenticado"})
            if user.get("__superseded"):
                if path in ("/", "", "/client", "/client/") or path.endswith(".html"):
                    return self._redirect_to_session_ended()
                return self._send_json(401, {"ok": False, "error": "Sesión reemplazada. Iniciá sesión nuevamente.", "code": "SUPERSEDED"})

        # ── Route guard por rol ───────────────────────────────────────────────
        # Clientes: la Suite Documental no tiene nada para ellos -- van directo a Firmas.
        if user and user.get("r") == "client":
            is_html = path in ("/", "") or path.endswith(".html")
            # Sin FIRMAS_BASE_URL no hay a donde mandarlo: pagina estatica minima (evita el bucle "/" -> "/").
            if is_html and path == "/sin-acceso.html" and not _FIRMAS_BASE_URL:
                return self._serve_static()
            if is_html:
                self.send_response(302)
                self.send_header("Location", _FIRMAS_BASE_URL or "/sin-acceso.html")
                self.end_headers()
                return

        # El superadministrador y el auditor no navegan la pagina clasica (index.html): van al marco nuevo. El marco la
        # embebe con ?embed=1 (el superadministrador usa Configuracion y el registro local ahi): eso se sirve.
        if (user and not user.get("__superseded") and not user.get("__dev") and path == "/index.html"
                and (user.get("sa") is True or user.get("r") == "auditor")
                and parse_qs(urlparse(self.path).query).get("embed", [""])[0] != "1"):
            self.send_response(302)
            self.send_header("Location", "/app.html")
            self.end_headers()
            return

        # SEC-FIX-SEC01: /sync/info requiere auth admin (expone IPs LAN y sesiones activas)
        if path == "/sync/info":
            if not self._exigir(_get_db(), user, "usar_captura_movil"):
                return
            return self._send_json(200, {
                "ip": get_local_ip(),
                "sessions": len(SESSIONS),
            })

        # ── /api/me ───────────────────────────────────────────────────────────
        if path == "/api/me":
            return self._api_me_get(user)

        # ── API de almacenamiento (GET) ───────────────────────────────────────
        if path in ("/api/projects", "/api/projects/"):
            return self._api_projects_list(user)
        m = _RE_PROJ_EXPORT.match(path)
        if m:
            return self._api_project_export(m.group(1), user)
        # >>> TABLERO-EXCEL
        m = _RE_TABLERO_EXCEL.match(path)
        if m:
            return self._api_tablero_excel(m.group(1), user, verificar=False)
        m = _RE_TABLERO_EXCEL_VERIFICAR.match(path)
        if m:
            return self._api_tablero_excel(m.group(1), user, verificar=True)
        # <<< TABLERO-EXCEL
        m = _RE_PROJ_FOLDER_SCAN.match(path)
        if m:
            return self._api_project_folder_scan(m.group(1), user)
        m = _RE_PROJ_ID.match(path)
        if m:
            return self._api_project_get(m.group(1), user)
        m = _RE_PROJ_DOCS.match(path)
        if m:
            return self._api_docs_list(m.group(1), user)
        m = _RE_PROJ_FIRMA_STATUS.match(path)
        if m:
            return self._api_firma_status(m.group(1), user)
        m = _RE_PROJ_PEOPLE_BOOK.match(path)
        if m:
            return self._api_people_book(m.group(1), user)
        m = _RE_PROJ_PERSONAL.match(path)
        if m:
            return self._api_personal(m.group(1), user)
        m = _RE_PROJ_AG_CORRIDAS.match(path)
        if m:
            return self._api_agentes_corridas(m.group(1), user)
        m = _RE_PROJ_AG_CORRIDA_UNO.match(path)
        if m:
            return self._api_agentes_corrida_uno(m.group(1), m.group(2), user)
        m = _RE_PROJ_AG_ESTADO.match(path)
        if m:
            return self._api_agentes_estado(m.group(1), user)
        m = _RE_PROJ_FICHA.match(path)
        if m:
            return self._api_ficha_get(m.group(1), user)
        m = _RE_PROJ_FICHA_REVS.match(path)
        if m:
            return self._api_ficha_revisiones(m.group(1), user)
        m = _RE_PROJ_FICHA_PROP.match(path)
        if m:
            return self._api_ficha_propuesta(m.group(1), user)
        m = _RE_PROJ_BORRADO_PREVIO.match(path)
        if m:
            return self._api_project_borrado_previo(m.group(1), user)
        # REEDI-PANTALLA: «Levantar el manual» (rutas en lector_levantar_rutas.py)
        m = _RE_LEV_LISTA.match(path)
        if m:
            return _lev_rutas.listar(self, sys.modules[__name__], user, *m.groups())
        m = _RE_LEV_UNO.match(path)
        if m:
            return _lev_rutas.estado(self, sys.modules[__name__], user, *m.groups())
        m = _RE_LEV_RESULTADO.match(path)
        if m:
            return _lev_rutas.resultado(self, sys.modules[__name__], user, *m.groups())
        m = _RE_LEV_EXPORTAR.match(path)
        if m:
            return _lev_rutas.exportar(self, sys.modules[__name__], user, *m.groups())
        m = _RE_PROJ_LECTOR_DOCS.match(path)
        if m:
            return self._api_lector_documentos_listar(m.group(1), user)
        m = _RE_PROJ_LECTOR_LECTURA.match(path)
        if m:
            return self._api_lector_lectura(m.group(1), m.group(2), user)
        m = _RE_PROJ_MAPEADOR_PROC.match(path)  # MAPEADOR: antes que la vieja (esa no admite barras ni mayusculas)
        if m:
            return self._api_mapeador_procesos(m.group(1), m.group(2), user, "GET")
        m = _RE_PROJ_MAPEADOR.match(path)  # MAPEADOR
        if m:
            return self._api_mapeador(m.group(1), m.group(2), user, "GET")
        # REDACTOR-URS: rutas de lectura (el permiso se decide en cada una, antes de leer nada)
        m = _RE_RED_ESTADO.match(path)
        if m:
            return self._red_estado(m.group(1), user)
        m = _RE_IRA_ARMADO.match(path)
        if m:
            return self._ira_armado(m.group(1), user)
        m = _RE_RED_PRECOND.match(path)
        if m:
            return self._red_precondiciones(m.group(1), m.group(2), user)
        m = _RE_RED_TRABAJOS.match(path)
        if m:
            return self._red_trabajos_get(m.group(1), m.group(2), user)
        m = _RE_RED_UNO.match(path)
        if m:
            return self._red_uno(m.group(1), m.group(2), m.group(3), user)
        m = _RE_RED_PROPUESTA.match(path)
        if m:
            return self._red_propuesta(m.group(1), m.group(2), m.group(3), user)
        m = _RE_PROJ_DESCRIPCION.match(path)
        if m:
            return self._api_proyecto_descripcion_get(m.group(1), user)
        m = _RE_PROJ_MEMBERS.match(path)
        if m:
            return self._api_project_members(m.group(1), user)
        m = _RE_PROJ_MEMBERS_CAND.match(path)
        if m:
            return self._api_project_member_candidates(m.group(1), user)
        m = _RE_COHERENCE_PACK.match(path)
        if m:
            return self._api_coherence_pack(m.group(1), user)
        m = _RE_PROJ_DOC_FIRMAS_COMMENTS.match(path)
        if m:
            return self._api_doc_firmas_comments(m.group(1), m.group(2), user)
        m = _RE_EXECUTIONS.match(path)
        if m:
            return self._api_executions_get(m.group(1), user)
        m = _RE_PROJ_EXEC_REPORT.match(path)
        if m:
            return self._api_execution_report(m.group(1), user)
        m = _RE_DICTAMENES.match(path)
        if m:
            return self._api_dictamenes_get(m.group(1), user)
        m = _RE_EVIDENCE_BULK.match(path)
        if m:
            return self._api_evidence_images_get(m.group(1), user)
        m = _RE_EVIDENCE_HISTORIA.match(path)
        if m:
            return self._api_evidence_historia(m.group(1), user)
        m = _RE_EVIDENCE_FILE.match(path)
        if m:
            return self._api_evidence_file_get(m.group(1), m.group(2), user)
        m = _RE_EVIDENCE_ONE.match(path)
        if m:
            return self._api_evidence_image_get(m.group(1), m.group(2), user)
        m = _RE_MOBILE_PHOTOS.match(path)
        if m:
            return self._api_mobile_photos_list(m.group(1), user)
        m = _RE_PROJ_SNAPSHOT.match(path)
        if m:
            return self._api_snapshot_get(m.group(1), user)
        m = _RE_PROJ_REV.match(path)
        if m:
            return self._api_project_rev(m.group(1), user)
        if _RE_MAPEO_LIST.match(path):
            return self._api_mapeo_list(user)
        m = _RE_MAPEO_ONE.match(path)
        if m:
            return self._api_mapeo_get(m.group(1), user)
        m = _RE_ANALYTICS.match(path)
        if m:
            return self._proxy_analytics(m.group(1) or "/", user)
        m = _RE_PROJ_DOC.match(path)
        if m:
            return self._api_doc_get(m.group(1), m.group(2), user)

        # ── Admin API (GET) — requiere rol admin ─────────────────────────────
        if path.startswith("/admin/"):
            if not self._guarda_admin(user):
                return
            if path == "/admin/users":
                return self._admin_users_list(user)
            if path == "/admin/audit-events":
                return self._admin_audit_events(user, export=False)
            if path == "/admin/audit-events/export":
                return self._admin_audit_events(user, export=True)
            if path == "/admin/evidence/storage-status":
                return self._admin_evidence_storage_status(user)
            m = _RE_ADMIN_USER_ID.match(path)
            if m:
                return self._admin_user_get(m.group(1), user)

        # ── Archivos estáticos ────────────────────────────────────────────────
        # En producción: proteger la app principal detrás del auth del servidor.
        # Sin esto, en Railway un usuario sin cookie recibe index.html pero todas
        # las llamadas API fallan con 401 (el login modal de IndexedDB no sirve cookies).
        if _is_auth_required() and path in ("", "/", "/app.html", "/index.html"):
            if not _check_auth(self):
                qs = urlparse(self.path).query
                params = parse_qs(qs)
                mobile = params.get("mobile", [""])[0]
                # Pasar mobile como parámetro propio para evitar ?next=/?mobile=TOKEN
                # que proxies como traefik pueden cortar en el segundo '?'
                if mobile:
                    loc = f"/login.html?mobile={quote(mobile, safe='')}"
                else:
                    loc = "/login.html"
                self.send_response(302)
                self.send_header("Location", loc)
                self.end_headers()
                return
        return self._serve_static()

    def do_POST(self):
        if self._anti_scanner():
            return
        path = urlparse(self.path).path
        if self._csrf_blocked(path):
            return

        # ── Rutas públicas de auth ────────────────────────────────────────────
        if path == "/auth/login":
            return self._handle_auth_login()
        if path == "/auth/logout":
            return self._handle_auth_logout()
        if path == "/auth/change-credentials":
            u = _check_auth(self)
            if not u:
                return self._send_json(401, {"ok": False, "error": "No autenticado"})
            return self._auth_change_credentials(u)
        if path == "/auth/set-signing-pin":
            u = _check_auth(self)
            if not u:
                return self._send_json(401, {"ok": False, "error": "No autenticado"})
            return self._auth_set_signing_pin(u)

        # Mobile sync - sin cookie (usan token propio)
        # C-4: en prod requiere SYNC_ENABLED=true + PUBLIC_URL en el entorno
        if path.startswith("/sync/"):
            if not _SYNC_ENABLED:
                return self._send_json(403, {"ok": False, "error": "Sync no habilitado. Setear SYNC_ENABLED=true y PUBLIC_URL."})

        if path == "/sync/photo":
            return self._handle_sync_photo()

        # ── Bridge servidor-a-servidor con Suite de Revisión y Firmas (nunca cookie) ────────
        m = _RE_BRIDGE_VALIDATE_PUSH.match(path)
        if m:
            if not _verify_bridge_key(self):
                return self._send_json(401, {"ok": False, "error": "No autorizado"})
            return self._api_bridge_validate_and_push(m.group(1), m.group(2))

        # ── Verificar autenticación para el resto ────────────────────────────
        user = _check_auth(self)
        if self._require_auth(user): return

        # ── /api/me/pin ───────────────────────────────────────────────────────
        if path == "/api/me/pin":
            return self._api_me_pin_set(user)

        # ── API de almacenamiento (POST) ──────────────────────────────────────
        if path == "/api/projects":
            return self._api_projects_create(user)
        if path == "/api/projects/import":
            return self._api_project_import(user)
        m = _RE_PROJ_BRANDING.match(path)
        if m:
            return self._api_project_set_branding(m.group(1), user)
        m = _RE_PROJ_INVOLUCRADOS.match(path)
        if m:
            return self._api_project_set_involucrados(m.group(1), user)
        m = _RE_PROJ_MARCA_BLANCA.match(path)
        if m:
            return self._api_project_set_marca_blanca(m.group(1), user)
        m = _RE_PROJ_AG_GAMP.match(path)
        if m:
            return self._api_agente_clasificador_gamp(m.group(1), user)
        m = _RE_PROJ_AG_DECISION.match(path)
        if m:
            return self._api_agente_decision(m.group(1), m.group(2), user)
        m = _RE_PROJ_AG_CONSENT.match(path)
        if m:
            return self._api_agente_consentimiento_dar(m.group(1), user)
        m = _RE_PROJ_AG_CATEGORIA.match(path)
        if m:
            return self._api_agente_categoria(m.group(1), user)
        m = _RE_PROJ_FICHA.match(path)
        if m:
            return self._api_ficha_guardar(m.group(1), user)
        # REEDI-PANTALLA: «Levantar el manual» (rutas en lector_levantar_rutas.py)
        m = _RE_LEV_ESTIMAR.match(path)
        if m:
            return _lev_rutas.estimar(self, sys.modules[__name__], user, *m.groups())
        m = _RE_LEV_INICIAR.match(path)
        if m:
            return _lev_rutas.iniciar(self, sys.modules[__name__], user, *m.groups())
        m = _RE_LEV_CANCELAR.match(path)
        if m:
            return _lev_rutas.cancelar(self, sys.modules[__name__], user, *m.groups())
        m = _RE_LEV_REANUDAR.match(path)
        if m:
            return _lev_rutas.reanudar(self, sys.modules[__name__], user, *m.groups())
        m = _RE_LEV_DECISIONES.match(path)
        if m:
            return _lev_rutas.decidir(self, sys.modules[__name__], user, *m.groups())
        m = _RE_PROJ_LECTOR_DOCS.match(path)
        if m:
            return self._api_lector_documento_alta(m.group(1), user)
        m = _RE_PROJ_LECTOR_REDUCIR.match(path)
        if m:
            return self._api_lector_reducir(m.group(1), m.group(2), user)
        m = _RE_PROJ_LECTOR_SELECCION.match(path)
        if m:
            return self._api_lector_seleccion(m.group(1), m.group(2), user)
        m = _RE_PROJ_LECTOR_PROPONER.match(path)
        if m:
            return self._api_lector_proponer(m.group(1), m.group(2), user)
        m = _RE_PROJ_LECTOR_ACEPTAR.match(path)
        if m:
            return self._api_lector_aceptar_descripcion(m.group(1), m.group(2), user)
        m = _RE_PROJ_MAPEADOR_PROC.match(path)  # MAPEADOR: antes que la vieja (esa no admite barras ni mayusculas)
        if m:
            return self._api_mapeador_procesos(m.group(1), m.group(2), user, "POST")
        m = _RE_PROJ_MAPEADOR.match(path)  # MAPEADOR
        if m:
            return self._api_mapeador(m.group(1), m.group(2), user, "POST")
        # REDACTOR-URS: rutas que gastan o cambian (permiso, interruptor y consentimiento antes de leer el cuerpo)
        m = _RE_IRA_ARMAR.match(path)
        if m:
            return self._ira_armar(m.group(1), user)
        m = _RE_RED_ESTIMAR.match(path)
        if m:
            return self._red_estimar(m.group(1), m.group(2), user)
        m = _RE_RED_TRABAJOS.match(path)
        if m:
            return self._red_trabajos_post(m.group(1), m.group(2), user)
        m = _RE_RED_CANCELAR.match(path)
        if m:
            return self._red_cancelar(m.group(1), m.group(2), m.group(3), user)
        m = _RE_RED_REANUDAR.match(path)
        if m:
            return self._red_reanudar(m.group(1), m.group(2), m.group(3), user)
        m = _RE_RED_REVISION.match(path)
        if m:
            return self._red_revision(m.group(1), m.group(2), m.group(3), user)
        m = _RE_RED_CONFIRMACIONES.match(path)
        if m:
            return self._red_confirmaciones(m.group(1), m.group(2), m.group(3), user)
        m = _RE_RED_GUARDAR.match(path)
        if m:
            return self._red_guardar(m.group(1), m.group(2), m.group(3), user)
        m = _RE_RED_CITAS.match(path)
        if m:
            return self._red_citas(m.group(1), m.group(2), user)
        m = _RE_RED_VERIFICACION.match(path)
        if m:
            return self._red_verificacion(m.group(1), m.group(2), m.group(3), m.group(4), user)
        m = _RE_PROJ_FOLDER.match(path)
        if m:
            return self._api_project_set_folder(m.group(1), user)
        m = _RE_PROJ_FOLDER_IMPORT.match(path)
        if m:
            return self._api_project_folder_import(m.group(1), user)
        if path == "/api/me/last-project":
            return self._api_last_project_set(user)
        m = _RE_PROJ_SNAPSHOT_DELTA.match(path)
        if m:
            return self._api_snapshot_delta(m.group(1), user)
        m = _RE_PROJ_SNAPSHOT.match(path)
        if m:
            return self._api_snapshot_save(m.group(1), user)
        m = _RE_MOBILE_PHOTO_ACT.match(path)
        if m:
            return self._api_mobile_photo_resolver(m.group(1), m.group(2), user, m.group(3))
        m = _RE_EXECUTION_ONE.match(path)
        if m:
            return self._api_execution_upsert(m.group(1), m.group(2), user)
        m = _RE_EVIDENCE_BULK.match(path)
        if m:
            return self._api_evidence_images_upload(m.group(1), user)
        m = _RE_EVIDENCE_BATCH_PROJ.match(path)
        if m:
            return self._api_evidence_batch_project(m.group(1), user)
        m = _RE_EVIDENCE_ONE.match(path)
        if m:
            return self._api_evidence_image_upload(m.group(1), m.group(2), user)
        m = _RE_AEX_REGISTRO.match(path)
        if m:
            return self._api_aex_registro(m.group(1), user)
        m = _RE_DICTAMEN_ONE.match(path)
        if m:
            return self._api_dictamen_confirmar(m.group(1), m.group(2), user)
        m = _RE_ANALYTICS.match(path)
        if m:
            return self._proxy_analytics(m.group(1) or "/", user)
        m = _RE_MAPEO_ONE.match(path)
        if m:
            return self._api_mapeo_save(m.group(1), user)
        if _RE_NOTIFY_DESVIOS.match(path):
            return self._api_notify_desvios(user)
        m = _RE_PROJ_DOC_SEND_FIRMAS.match(path)
        if m:
            return self._api_doc_send_to_firmas(m.group(1), m.group(2), user)
        m = _RE_PROJ_MEMBERS.match(path)
        if m:
            return self._api_project_member_add(m.group(1), user)
        m = _RE_PROJ_DOC.match(path)
        if m:
            return self._api_doc_upsert(m.group(1), m.group(2), user)

        # Accesos por proyecto: los decide la funcion unica (administrar_accesos) antes que la guarda por rol; el
        # administrador miembro los usa, y quien no es miembro recibe 404 sin_acceso como en cualquier proyecto.
        m = _RE_ADMIN_ACCESS.match(path)
        if m:
            return self._admin_access_grant(m.group(1), user)

        # ── Admin API (POST) — requiere rol admin ─────────────────────────────
        if path.startswith("/admin/"):
            if not self._guarda_admin(user):
                return
            if path == "/admin/users":
                return self._admin_user_create(user)
            m = _RE_ADMIN_USR_PIN.match(path)
            if m:
                return self._admin_user_pin_set(m.group(1), user)
            m = _RE_ADMIN_USR_PWD.match(path)
            if m:
                return self._admin_user_set_password(m.group(1), user)
            m = _RE_ADMIN_USR_UNLOCK.match(path)
            if m:
                return self._admin_user_unlock(m.group(1), user)

        # ── Rutas protegidas ─────────────────────────────────────────────────
        if path == "/ai/generate":
            if not self._exigir(_get_db(), user, "usar_ia"):
                return
            ip = self._get_client_ip()
            if not _rate_limit(_AI_ATTEMPTS, ip, _MAX_AI_PER_MIN):
                return self._send_json(429, {"ok": False, "error": "Demasiadas solicitudes. Esperá un momento antes de generar otro documento."})
            if not _AI_ENABLED:
                return self._send_json(503, {"ok": False, "error": "La generación está deshabilitada en este servidor."})

            data = self._read_json_body()
            if data is None:
                return

            # Límites de tamaño de prompt (evitar abuso / DoS por payloads gigantes)
            _MAX_PROMPT_CHARS = 400_000   # ~100k tokens aprox.
            model = str(data.get("model", "claude-sonnet-4-6"))[:64]
            system_prompt = str(data.get("systemPrompt", ""))[:_MAX_PROMPT_CHARS]
            user_prompt   = str(data.get("userPrompt",   ""))[:_MAX_PROMPT_CHARS]

            # Modelo permitido: solo variantes de claude (no permite URL injection)
            _ALLOWED_MODELS = {"claude-sonnet-4-6", "claude-opus-4-8", "claude-haiku-4-5-20251001"}
            if model not in _ALLOWED_MODELS:
                model = "claude-sonnet-4-6"

            if not user_prompt or not user_prompt.strip():
                return self._send_json(400, {"ok": False, "error": "userPrompt requerido"})

            api_key = _get_api_key()
            if not api_key:
                return self._send_json(503, {"ok": False, "error": "Servicio de IA no disponible."})

            # Tope de gasto: se descuenta ANTES de llamar al proveedor y aunque la llamada
            # después falle -- una respuesta cortada a mitad de camino también se factura.
            day, month = _budget_periods()
            exhausted = _budget_take([
                (f"ai:user:{user.get('u', '?')}", day, _AI_DAILY_LIMIT_PER_USER),
                ("ai", day, _AI_DAILY_LIMIT),
                ("ai", month, _AI_MONTHLY_LIMIT),
            ])
            if exhausted:
                # Un solo aviso por día (su propio contador), no uno por pedido rechazado.
                if not _budget_take([("ai:alert", day, 1)]):
                    _send_security_alert(
                        "Tope de generaciones alcanzado",
                        f"<p>Se alcanzó un tope de generación de documentos "
                        f"(usuario <strong>{_html_mod.escape(str(user.get('u', '?')))}</strong>, IP "
                        f"<code>{_html_mod.escape(ip)}</code>). Los pedidos siguientes se rechazan "
                        f"hasta que cambie el período.</p>"
                        f"<p>Topes: {_AI_DAILY_LIMIT_PER_USER}/día por usuario, {_AI_DAILY_LIMIT}/día "
                        f"y {_AI_MONTHLY_LIMIT}/mes en total. Si no fuiste vos, revisá las sesiones activas.</p>"
                    )
                return self._send_json(429, {
                    "ok": False,
                    "error": "Se alcanzó el tope de generaciones del período. Avisale al administrador del sistema.",
                })

            try:
                content, stop_reason = _call_anthropic(api_key, model, system_prompt, user_prompt)
                if stop_reason == "max_tokens":
                    return self._send_json(200, {
                        "ok": False,
                        "truncated": True,
                        "error": f"La respuesta fue cortada por límite de tokens ({AI_MAX_TOKENS}). El documento generado es demasiado largo. Intentá regenerarlo con instrucciones de brevedad.",
                        "partial": content[:2000]
                    })
                return self._send_json(200, {"ok": True, "content": content, "stop_reason": stop_reason})
            except RuntimeError as e:
                # VULN-06: no exponer detalles internos de Anthropic al cliente
                print(f"[AI] Error Anthropic en /ai/generate: {e}")
                return self._send_json(502, {"ok": False, "error": "El servicio de IA no pudo completar la solicitud. Verificá la configuración o intentá nuevamente."})
            except Exception as e:
                print(f"[AI] Error interno en /ai/generate: {e}")
                return self._send_json(500, {"ok": False, "error": "Error interno al generar. Intentá nuevamente."})

        if path == "/sync/session":
            # PC sube la sesion al activar modo movil
            # VULN-02: servidor genera el token; ignorar cualquier token que envíe el cliente
            data = self._read_json_body()
            if data is None:
                return

            # El permiso se decide antes de validar el resto: con proyecto, `registrar_ejecucion` sobre el;
            # sin proyecto, `usar_captura_movil`. Un id con formato invalido NO se degrada a "sin proyecto":
            # se trata como un proyecto que no existe (404 sin_acceso).
            # SEC-FIX-SYNC01: sin esto, cualquier usuario autenticado podía pedir un token
            # móvil para un project_id ajeno y usarlo para escribir fotos en ese proyecto.
            raw_proj_v = data.get("project_id", "") if isinstance(data, dict) else ""
            if raw_proj_v is None:
                raw_proj_v = ""
            if not isinstance(raw_proj_v, str):
                return self._send_json(400, {"error": "project_id inválido"})
            safe_project_id = raw_proj_v      # ADV-10: o vacio, o un id que decidir() acepta (formato valido y existente)
            if safe_project_id:
                if not self._exigir(_get_db(), user, "registrar_ejecucion", safe_project_id):
                    return
            elif not self._exigir(_get_db(), user, "usar_captura_movil"):
                return
            if not isinstance(data, dict):
                return self._send_json(400, {"error": "Body inválido"})
            session_data = data.get("session_data")
            if not session_data:
                return self._send_json(400, {"error": "session_data requerido"})

            # Refresco: la PC reenvia la lista de pruebas con el token que ya tiene. Si es una sesion vigente de esta misma
            # persona y proyecto, se actualiza (antes cada guardado dejaba una sesion nueva). Un token ajeno, vencido o
            # inventado se ignora y se crea una sesion propia (el servidor sigue generando el token).
            propio = data.get("token")
            if isinstance(propio, str) and propio:
                previa = _get_valid_sync_session(propio)
                if (previa and previa.get("created_by") == user.get("u", "unknown")
                        and (previa.get("project_id") or "") == safe_project_id):
                    previa["session_data"] = session_data
                    try:
                        _get_db().execute("UPDATE sync_sessions SET session_data=? WHERE token=?",
                                          (json.dumps(session_data), propio))
                    except Exception as _e:
                        print(f"[SYNC] Error actualizando sesion en DB: {type(_e).__name__}")
                    return self._send_json(200, {"ok": True, "token": propio, "actualizada": True})
            token = secrets.token_urlsafe(32)  # criptográficamente seguro, servidor-generado
            cleanup_expired_sessions()
            if len(SESSIONS) >= MAX_SESSIONS:
                return self._send_json(503, {"error": f"Demasiadas sesiones activas ({MAX_SESSIONS} máx). Intentá más tarde."})
            now = time.time()
            SESSIONS[token] = {
                "session_data": session_data,
                "project_id": safe_project_id,
                "created_at": now,
                "expires_at": now + SESSION_TTL,
                "created_by": user.get("u", "unknown"),    # se revalida contra la base en cada uso (_sync_sesion_vigente)
            }
            # Persistir en DB para sobrevivir reinicios del servidor
            try:
                db = _get_db()
                db.execute(
                    "INSERT INTO sync_sessions (token, session_data, project_id, created_by, created_at, expires_at) "
                    "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(token) DO NOTHING",
                    (token, json.dumps(session_data), safe_project_id,
                     user.get("u", "unknown"), now, now + SESSION_TTL)
                )
            except Exception as _e:
                print(f"[SYNC] Error persistiendo sesion en DB: {_e}")
            best_ip = get_local_ip()
            all_ips = get_all_local_ips()
            if _PUBLIC_URL:
                url_movil = f"{_PUBLIC_URL}/captura/?mobile={token}"
            else:
                # Auto-detectar URL pública desde headers que Railway/Render inyectan
                fwd_host  = self.headers.get("X-Forwarded-Host", "").strip()
                fwd_proto = self.headers.get("X-Forwarded-Proto", "").strip()
                req_host  = self.headers.get("Host", "").strip()
                pub_host  = fwd_host or req_host
                # Solo usar si NO es localhost / IP privada
                import re as _re
                def _is_private(h):
                    h = h.split(":")[0]  # quitar puerto si viene incluido
                    if not h or h == "localhost": return True
                    return bool(_re.match(
                        r'^(10\.|127\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|0\.)', h
                    ))
                if pub_host and not _is_private(pub_host):
                    proto = fwd_proto or "https"
                    url_movil = f"{proto}://{pub_host}/captura/?mobile={token}"
                else:
                    url_movil = f"http://{best_ip}:{self.server.server_port}/captura/?mobile={token}"
            return self._send_json(200, {
                "ok": True,
                "token": token,
                "ip": best_ip,
                "all_ips": all_ips,
                "url_movil": url_movil,
            })

        return self._send_json(404, {"error": "Endpoint no encontrado"})

    # ── Fotos del celular: se guardan al llegar, como evidencia pendiente (paso 1.13) ───────────────────────────

    _SYNC_FOTOS_POR_MIN_TOKEN = 60       # velocidad maxima por sesion movil
    _SYNC_FOTOS_POR_MIN_IP = 240         # y por IP (varios celulares detras de un mismo proxy)
    _MAX_PENDIENTES_PROYECTO = 500       # fotos sin resolver por proyecto
    _RE_CLIENT_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
    _RESULTADOS_FOTO = ("PASA", "PASA CON OBSERVACIONES", "NO PASA", "NO APLICA")

    @staticmethod
    def _texto_corto(valor, maximo):
        return valor.strip()[:maximo] if isinstance(valor, str) else ""

    def _meta_foto_movil(self, data: dict):
        """Metadatos de la foto del celular, acotados y con tipo conocido. None si `resultado` no es uno de los valores validos."""
        t = self._texto_corto
        # Sin resultado del celular queda vacio: un resultado que nadie cargo no se supone PASA.
        resultado = data.get("resultado")
        if resultado is None:
            resultado = ""
        if resultado != "" and resultado not in self._RESULTADOS_FOTO:
            return None
        def _num(v):
            return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
        origen = data.get("sourceType")
        return {
            "description": t(data.get("description"), 2000), "operacion": t(data.get("operacion"), 500),
            "resultado": resultado, "executor": t(data.get("executor"), 200),
            "timestamp": t(data.get("timestamp"), 40), "dimensions": t(data.get("dimensions"), 40),
            "size": t(data.get("size"), 40),
            "sourceType": origen if origen in ("mobile-camera", "mobile-gallery") else "mobile-camera",
            "originalFileName": t(data.get("originalFileName"), 200),
            "cameraMake": t(data.get("cameraMake"), 100), "cameraModel": t(data.get("cameraModel"), 100),
            "captureDate": t(data.get("captureDate"), 40),
            "gpsLatitude": _num(data.get("gpsLatitude")), "gpsLongitude": _num(data.get("gpsLongitude")),
            "gpsLatitudeRef": t(data.get("gpsLatitudeRef"), 2), "gpsLongitudeRef": t(data.get("gpsLongitudeRef"), 2),
            "orientation": data.get("orientation") if isinstance(data.get("orientation"), int) else 1,
        }

    def _err_foto(self, status, reason, msg):
        return self._send_json(status, {"ok": False, "reason": reason, "error": msg})

    def _handle_sync_photo(self):
        """POST /sync/photo (celular, sin cookie, con el token del QR). Guarda la foto YA, de forma durable, como evidencia
        pendiente del proyecto y la prueba de la sesion, con las mismas reglas que cualquier evidencia: tipo real por la
        firma, huella, tope por proyecto, prueba finalizada. Quien y cuando los pone el servidor (la persona que abrio la
        sesion, revalidada en cada foto). Reenviar la misma foto (mismo client_id) no la duplica."""
        ip = self._get_client_ip()
        if not _rate_limit(_SYNC_FOTO_IP, ip, self._SYNC_FOTOS_POR_MIN_IP):
            self.send_response(429)
            self.send_header("Retry-After", "30")
            self.end_headers()
            return
        # Primero lo barato, antes de leer una sola byte del cuerpo: el tamano declarado contra el tope y, si la pagina
        # manda el token por cabecera (X-Sync-Token), su forma y la sesion vigente. Una pagina vieja en cache lo manda
        # solo dentro del JSON: ese camino sigue valido y se comprueba igual, pero despues de leer el cuerpo.
        _tope_cuerpo = 12 * 1024 * 1024
        try:
            _largo = int(self.headers.get("Content-Length", 0) or 0)
        except (ValueError, TypeError):
            _largo = 0
        if _largo > _tope_cuerpo:
            return self._err_foto(413, "foto_grande", "La imagen supera los 8 MB.")
        token_cab = (self.headers.get("X-Sync-Token") or "").strip()
        sess = None
        if token_cab:
            if not _RE_TOKEN_SYNC.match(token_cab):
                return self._send_json(404, {"error": "Sesion no encontrada"})
            sess = _get_valid_sync_session(token_cab)
            if not sess:
                return self._send_json(404, {"error": "Sesion no encontrada"})
        data = self._read_json_body(max_bytes=_tope_cuerpo)
        if data is None:
            return
        if not isinstance(data, dict):
            return self._err_foto(400, "cuerpo_invalido", "Cuerpo inválido.")
        if token_cab:
            token = token_cab
            token_json = data.get("token")
            if token_json not in (None, "") and token_json != token_cab:
                return self._err_foto(400, "token_distinto", "El token de la cabecera y el del cuerpo no coinciden.")
        else:
            token = data.get("token")
            if not isinstance(token, str) or not _RE_TOKEN_SYNC.match(token):
                return self._send_json(404, {"error": "Sesion no encontrada"})
            sess = _get_valid_sync_session(token)
            if not sess:
                return self._send_json(404, {"error": "Sesion no encontrada"})
        if not _rate_limit(_SYNC_FOTO_TOKEN, _sesion_ref(token), self._SYNC_FOTOS_POR_MIN_TOKEN):
            self.send_response(429)
            self.send_header("Retry-After", "20")
            self.end_headers()
            return
        proj = sess.get("project_id") or ""
        if not proj:
            return self._err_foto(409, "sesion_sin_proyecto",
                                  "La sesión no está atada a un proyecto: cerrá la captura móvil en la PC y abrila de nuevo.")
        declarado = data.get("project_id")
        if declarado not in (None, "") and declarado != proj:
            return self._err_foto(409, "otro_proyecto", "La foto es de otro proyecto: no se guardó.")
        raw_test = data.get("testId")
        if isinstance(raw_test, (int, float)) and not isinstance(raw_test, bool):
            raw_test = str(raw_test)
        if not isinstance(raw_test, str) or not raw_test.strip() or len(raw_test) > 100:
            return self._err_foto(400, "prueba_requerida", "Falta elegir la prueba de la foto.")
        test_id = raw_test.strip()
        meta = self._meta_foto_movil(data)
        if meta is None:
            return self._err_foto(400, "resultado_invalido", "El resultado indicado no es válido.")
        paso = data.get("step")
        paso = paso if isinstance(paso, int) and not isinstance(paso, bool) and 0 < paso < 100000 else None
        client_id = data.get("client_id")
        if client_id in (None, ""):
            client_id = secrets.token_hex(12)              # celular viejo: sin identificador no hay reenvio idempotente
        elif not isinstance(client_id, str) or not self._RE_CLIENT_ID.match(client_id):
            return self._err_foto(400, "client_id_invalido", "Identificador de foto inválido.")
        # imagen: data URI base64; el tipo real sale de la firma de los bytes, nunca de lo declarado
        imagen = data.get("image")
        m = re.match(r"^data:image/[a-z0-9.+-]{1,20};base64,", imagen) if isinstance(imagen, str) else None
        if not m:
            return self._err_foto(400, "formato_imagen", "Formato de imagen no permitido. Solo jpeg, png o webp.")
        b64 = imagen[m.end():]
        if len(b64) > (self._MAX_EVIDENCE_BYTES * 4) // 3 + 8:
            return self._err_foto(413, "foto_grande", "La imagen supera los 8 MB.")
        try:
            raw = base64.b64decode(b64, validate=True)
        except Exception:
            return self._err_foto(400, "formato_imagen", "La imagen está dañada o incompleta.")
        if not raw or len(raw) > self._MAX_EVIDENCE_BYTES:
            return self._err_foto(413, "foto_grande", "La imagen supera los 8 MB.")
        tipo = evidence_store.tipo_por_firma(raw)
        if not tipo:
            return self._send_json(415, self._cuerpo_tipo_no_admitido())
        huella = hashlib.sha256(raw).hexdigest()
        declarada = data.get("sha256")
        if declarada not in (None, "") and (not isinstance(declarada, str) or declarada.strip().lower() != huella):
            return self._err_foto(422, "huella_no_coincide",
                                  "La imagen llegó distinta de como se envió (la huella no coincide). Reintentá.")
        db = _get_db()
        # Reenvio: ya la tenemos (en cualquier estado). Se confirma igual, aunque despues se haya finalizado la prueba
        # o se haya llenado el tope: el celular solo necesita saber que no tiene que mandarla de nuevo.
        previa = db.execute("SELECT photo_id, test_id, sha256, size_bytes, status, compound_id FROM mobile_photos "
                            "WHERE project_id=? AND client_id=?", (proj, client_id)).fetchone()
        if previa:
            if previa["sha256"] != huella:
                return self._err_foto(409, "client_id_en_uso", "Ese identificador ya corresponde a otra imagen.")
            return self._send_json(200, {"ok": True, "id": previa["photo_id"], "sha256": huella, "size": len(raw),
                                         "uid": "mov_" + client_id, "status": previa["status"], "repetida": True})
        lista = sess["session_data"].get("tests") if isinstance(sess.get("session_data"), dict) else None
        if not isinstance(lista, list):
            return self._err_foto(422, "sesion_sin_pruebas",
                                  "La sesión no trae la lista de pruebas: cerrá la captura móvil en la PC y abrila de nuevo.")
        ids = {str(t.get("id")) for t in lista if isinstance(t, dict) and t.get("id") is not None}
        if test_id not in ids:
            return self._err_foto(422, "prueba_desconocida", "La prueba de la foto no está en la sesión. Actualizá la lista.")
        cid = f"{evidence_store.limpiar(proj)}_{evidence_store.limpiar(test_id)}_evidence_mov_{client_id}"
        if len(cid) > 300:
            return self._err_foto(400, "prueba_requerida", "El identificador de la prueba es demasiado largo.")
        if self._proyecto_cerrado_rechaza(db, proj, salvo_snapshot=True):   # lo cerrado no recibe fotos: el celular las marca rechazadas, sin reintento
            return
        estado = _estado_finalizado(db, proj)
        bloqueo = _evidencia_bloqueada(estado, proj, cid, False)
        if bloqueo:
            return self._err_foto(409, "finalizado", bloqueo)
        ref = _sesion_ref(token)
        cuenta = db.execute("SELECT COUNT(*) AS n, COALESCE(SUM(size_bytes), 0) AS b FROM mobile_photos "
                            "WHERE session_ref=?", (ref,)).fetchone()
        if int(cuenta["n"]) >= MAX_PHOTOS_PER_SESSION or int(cuenta["b"]) + len(raw) > MAX_SESSION_BYTES:
            return self._err_foto(413, "limite_sesion", "Se alcanzó el límite de fotos de esta sesión. Abrí un QR nuevo en la PC.")
        pend = db.execute("SELECT COUNT(*) AS n FROM mobile_photos WHERE project_id=? AND status='pending'", (proj,)).fetchone()["n"]
        if pend >= self._MAX_PENDIENTES_PROYECTO:
            return self._err_foto(413, "limite_pendientes", "Hay demasiadas fotos sin incorporar en el proyecto: incorporalas o descartalas en la PC.")
        if self._rechazar_si_supera_tope(db, proj, {cid: len(raw)}):
            return
        # Ultima comprobacion antes de guardar: si le quitaron el acceso mientras llegaba la foto, no se guarda.
        if not _sync_sesion_vigente(sess):
            _cerrar_sesion_movil(token)
            return self._send_json(404, {"error": "Sesion no encontrada"})
        creador = sess.get("created_by") or ""
        ahora = time.time()
        res = self._store_evidence(db, cid, proj, raw, tipo, {"u": creador}, ahora)
        if res is None:
            return self._err_foto(500, "no_guardada", "No se pudo guardar la foto. Reintentá.")
        photo_id = f"mp_{int(ahora * 1000)}_{secrets.token_hex(6)}"
        try:
            db.execute("INSERT INTO mobile_photos (photo_id, project_id, test_id, client_id, compound_id, step, sha256, "
                       "size_bytes, meta_json, status, session_ref, created_by, created_at) "
                       "VALUES (?,?,?,?,?,?,?,?,?,'pending',?,?,?) ON CONFLICT DO NOTHING",
                       (photo_id, proj, test_id, client_id, cid, paso, huella, len(raw), json.dumps(meta), ref, creador, ahora))
        except Exception as exc:
            print(f"[SYNC] no se pudo registrar la foto movil: {type(exc).__name__}")
            return self._err_foto(500, "no_guardada", "No se pudo guardar la foto. Reintentá.")
        fila = db.execute("SELECT photo_id, sha256 FROM mobile_photos WHERE project_id=? AND client_id=?",
                          (proj, client_id)).fetchone()
        if not fila or fila["photo_id"] != photo_id:         # otra copia del mismo envio ganó la carrera: esa es la valida
            return self._send_json(200, {"ok": True, "id": fila["photo_id"] if fila else photo_id, "sha256": huella,
                                         "size": len(raw), "uid": "mov_" + client_id, "status": "pending", "repetida": True})
        _auditar(db, {"u": creador}, "evidence_upload", proj, None,
                 f"Recibió 1 foto del celular (queda pendiente de incorporar): {_ids_resumen([cid[len(evidence_store.limpiar(proj)) + 1:]], 1)}"
                 f" (prueba {evidence_store.limpiar(test_id)}, huella {huella[:12]})", ip)
        return self._send_json(200, {"ok": True, "id": photo_id, "sha256": huella, "size": len(raw),
                                     "uid": "mov_" + client_id, "status": "pending", "created_at": ahora})

    def _foto_movil_json(self, r, user, nombres_sa):
        try:
            meta = json.loads(r["meta_json"] or "{}")
        except Exception:
            meta = {}
        out = dict(meta) if isinstance(meta, dict) else {}
        out.update({"id": r["photo_id"], "uid": "mov_" + r["client_id"], "test_id": r["test_id"], "testId": r["test_id"],
                    "step": r["step"], "status": r["status"], "sha256": r["sha256"], "size_bytes": r["size_bytes"],
                    "compound_id": r["compound_id"], "created_at": r["created_at"],
                    "created_by": _enmascarar_actor(r["created_by"], user, nombres_sa),
                    "resolved_by": _enmascarar_actor(r["resolved_by"], user, nombres_sa),
                    "resolved_at": r["resolved_at"], "resolved_note": r["resolved_note"]})
        return out

    def _api_mobile_photos_list(self, proj_id, user):
        """GET /api/projects/{id}/mobile-photos?status=pending|incorporated|discarded|all — el libro de fotos del celular.
        Las pendientes se listan solo si su imagen sigue guardada. Con la sesion de la persona, nunca con el token."""
        db = _get_db()
        if not self._exigir(db, user, "leer_ejecucion", proj_id):
            return
        estado = (parse_qs(urlparse(self.path).query).get("status") or ["pending"])[0]
        if estado not in ("pending", "incorporated", "discarded", "all"):
            return self._send_json(400, {"ok": False, "error": "status inválido"})
        sql = ("SELECT m.* FROM mobile_photos m WHERE m.project_id=?"
               + ("" if estado == "all" else " AND m.status=?")
               + (" AND EXISTS (SELECT 1 FROM evidence_images e WHERE e.compound_id=m.compound_id AND e.project_id=m.project_id)"
                  if estado in ("pending", "incorporated") else "")
               + " ORDER BY m.created_at ASC LIMIT 500")
        rows = db.execute(sql, (proj_id,) if estado == "all" else (proj_id, estado)).fetchall()
        nombres_sa = _nombres_superadmin(db)
        conectado = any(s.get("mobile_connected") and s.get("project_id") == proj_id and s.get("created_by") == user.get("u")
                        and time.time() <= _sync_expira(s) for s in list(SESSIONS.values()))
        return self._send_json(200, {"ok": True, "photos": [self._foto_movil_json(r, user, nombres_sa) for r in rows],
                                     "mobile_connected": bool(conectado), "server_time": time.time()})

    def _api_mobile_photo_resolver(self, proj_id, photo_id, user, accion):
        """POST /api/projects/{id}/mobile-photos/{foto}/incorporate | discard. Incorporar: la imagen ya esta guardada con el
        id de evidencia que la PC adopta; solo se marca. Descartar: se borra la imagen. Ambas quedan en la auditoria."""
        db = _get_db()
        if not self._exigir(db, user, "registrar_ejecucion", proj_id):
            return
        if self._proyecto_cerrado_rechaza(db, proj_id, salvo_snapshot=True):   # cierre por estado o VSR sellado (el snapshot finalizado lo decide la regla de evidencia)
            return
        r = db.execute("SELECT * FROM mobile_photos WHERE photo_id=? AND project_id=?", (photo_id, proj_id)).fetchone()
        if not r:
            return self._err_foto(404, "no_encontrada", "Foto no encontrada.")
        nuevo = "incorporated" if accion == "incorporate" else "discarded"
        if r["status"] != "pending":
            if r["status"] == nuevo and (accion == "discard" or r["resolved_by"] == user.get("u")):
                return self._send_json(200, {"ok": True, "status": nuevo, "ya": True})
            return self._err_foto(409, "ya_resuelta", "Esa foto ya fue incorporada o descartada.")
        cid = r["compound_id"]
        motivo = ""
        if accion == "incorporate":
            if not _evidencia_existe(db, proj_id, cid):
                return self._err_foto(410, "imagen_perdida", "La imagen de esta foto ya no está guardada.")
            bloqueo = _evidencia_bloqueada(_estado_finalizado(db, proj_id), proj_id, cid, True)
            if bloqueo:
                return self._err_foto(409, "finalizado", bloqueo)
        else:
            body = self._read_json_body(max_bytes=64 * 1024)
            if body is None:
                return
            motivo = self._texto_corto(body.get("motivo") if isinstance(body, dict) else "", 200)
        cur = db.execute("UPDATE mobile_photos SET status=?, resolved_by=?, resolved_at=?, resolved_note=? "
                         "WHERE photo_id=? AND status='pending'", (nuevo, user.get("u"), time.time(), motivo or None, photo_id))
        if cur.rowcount != 1:
            return self._err_foto(409, "ya_resuelta", "Esa foto ya fue incorporada o descartada.")
        corto = _ids_resumen([cid[len(evidence_store.limpiar(proj_id)) + 1:]], 1)
        if accion == "incorporate":
            _auditar(db, user, "mobile_photo_incorporate", proj_id, None,
                     f"Incorporó una foto del celular a la prueba {r['test_id']} ({corto}, huella {r['sha256'][:12]})",
                     self._get_client_ip())
        else:
            fila = db.execute("SELECT storage, object_key FROM evidence_images WHERE compound_id=? AND project_id=?",
                              (cid, proj_id)).fetchone()
            if fila and _r2 is not None and _r2.is_configured():
                _r2.delete_image(cid)
            try:
                db.execute("DELETE FROM evidence_images WHERE compound_id=? AND project_id=?", (cid, proj_id))
            except Exception as exc:
                print(f"[SYNC] no se pudo borrar la imagen descartada: {type(exc).__name__}")
            else:
                if fila and (fila["storage"] or "db") in ("disk", "r2") and fila["object_key"]:
                    try:
                        evidence_store.borrar(fila["storage"], fila["object_key"])
                    except Exception as exc:
                        print(f"[Evidence] No se pudo borrar el objeto de una foto descartada: {type(exc).__name__}")
            _auditar(db, user, "mobile_photo_discard", proj_id, None,
                     f"Descartó una foto del celular de la prueba {r['test_id']} ({corto}, huella {r['sha256'][:12]})"
                     + (f": {motivo}" if motivo else ""), self._get_client_ip())
        return self._send_json(200, {"ok": True, "status": nuevo})

    def do_DELETE(self):
        if self._anti_scanner():
            return
        path = urlparse(self.path).path
        if self._csrf_blocked(path):
            return

        # Mobile sync — no cookie required; bloqueado en producción igual que GET/POST
        if path.startswith("/sync/session/"):
            token = path[len("/sync/session/"):]
            found = token in SESSIONS
            SESSIONS.pop(token, None)
            try:
                db = _get_db()
                db.execute("DELETE FROM sync_sessions WHERE token=?", (token,))
            except Exception:
                pass
            return self._send_json(200 if found else 404, {"ok": found})

        # ── Verificar autenticación ───────────────────────────────────────────
        user = _check_auth(self)
        if self._require_auth(user): return

        # ── API de almacenamiento (DELETE) ────────────────────────────────────
        m = _RE_EVIDENCE_ONE.match(path)
        if m:
            return self._api_evidence_delete_one(m.group(1), m.group(2), user)
        m = _RE_EVIDENCE_BULK.match(path)
        if m:
            return self._api_evidence_delete_all(m.group(1), user)
        m = _RE_PROJ_DOC.match(path)
        if m:
            return self._api_doc_delete(m.group(1), m.group(2), user)
        m = _RE_MAPEO_ONE.match(path)
        if m:
            return self._api_mapeo_delete(m.group(1), user)
        m = _RE_PROJ_MEMBER_ONE.match(path)
        if m:
            return self._api_project_member_remove(m.group(1), m.group(2), user)
        m = _RE_PROJ_AG_CONSENT.match(path)
        if m:
            return self._api_agente_consentimiento_retirar(m.group(1), user)
        m = _RE_PROJ_ID.match(path)
        if m:
            return self._api_project_delete(m.group(1), user)

        m = _RE_ADMIN_ACC_P.match(path)
        if m:
            return self._admin_access_revoke(m.group(1), m.group(2), user)

        # ── Admin API (DELETE) — requiere rol admin ───────────────────────────
        if path.startswith("/admin/"):
            if not self._guarda_admin(user):
                return
            m = _RE_ADMIN_USER_ID.match(path)
            if m:
                return self._admin_user_delete(m.group(1), user)

        return self._send_json(404, {"error": "Endpoint no encontrado"})

    def do_PUT(self):
        """Antes esto era un stub que devolvía 405 en blanco para CUALQUIER PUT -- incluido
        el upsert de documentos, que la doc del propio repo (docstring de
        tests/test_revision_workflow.py) sigue describiendo como PUT. El upsert real vive en
        do_POST (_RE_PROJ_DOC -> _api_doc_upsert); acá se replica esa única ruta (mismo
        chequeo de auth que do_POST) para que PUT funcione como está documentado, en vez de
        fallar en silencio. El resto de PUT sigue sin soportarse, pero ahora con un cuerpo
        JSON explicando por qué."""
        if self._anti_scanner():
            return
        path = urlparse(self.path).path
        if self._csrf_blocked(path):
            return
        user = _check_auth(self)
        if self._require_auth(user): return

        m = _RE_EVIDENCE_FILE.match(path)
        if m:
            return self._api_evidence_put(m.group(1), m.group(2), user)
        m = _RE_PROJ_DOC.match(path)
        if m:
            return self._api_doc_upsert(m.group(1), m.group(2), user)
        m = _RE_PROJ_DESCRIPCION.match(path)
        if m:
            return self._api_proyecto_descripcion_put(m.group(1), user)

        return self._send_json(405, {"ok": False, "error": "Método no soportado para esta ruta"})

    def do_TRACE(self):
        self.send_response(405)
        self.end_headers()

    def do_CONNECT(self):
        self.send_response(405)
        self.end_headers()

    def do_PATCH(self):
        if self._anti_scanner():
            return
        path = urlparse(self.path).path
        if self._csrf_blocked(path):
            return
        user = _check_auth(self)
        if self._require_auth(user): return
        if path.startswith("/admin/"):
            if not self._guarda_admin(user):
                return
            m = _RE_ADMIN_USER_ID.match(path)
            if m:
                return self._admin_user_update(m.group(1), user)
        return self._send_json(404, {"error": "Endpoint no encontrado"})


# B1: bounded thread server — caps concurrent OS threads to prevent resource exhaustion.
# ThreadingHTTPServer spawns one OS thread per connection with no limit; 50 concurrent
# connections would create 50 threads. This subclass rejects connections beyond _MAX_THREADS.
_MAX_THREADS = 32

def _con_manejo_global(fn):
    """Envuelve un do_*: una excepcion no prevista responde 500 JSON generico (si aun no se enviaron cabeceras),
    registra en stderr solo el tipo de error, la ruta (sin query) y el lugar del codigo, y cierra la conexion."""
    @functools.wraps(fn)
    def envoltura(self):
        self._cabeceras_enviadas = False
        try:
            return fn(self)
        except (BrokenPipeError, ConnectionError, socket.timeout, TimeoutError):
            self.close_connection = True      # el cliente se fue: nada que responder
        except Exception as e:
            try:
                _ruta = urlparse(self.path).path[:200]
                _tb = traceback.extract_tb(e.__traceback__)
                _donde = f"{os.path.basename(_tb[-1].filename)}:{_tb[-1].lineno}" if _tb else "?"
                sys.stderr.write(f"[ERROR] {type(e).__name__} en {self.command} {_ruta} ({_donde})\n")
                sys.stderr.flush()
            except Exception:
                pass
            self.close_connection = True
            if not getattr(self, "_cabeceras_enviadas", False):
                try:
                    self._send_json(500, {"ok": False, "error": "Error interno"})
                except Exception:
                    pass
    return envoltura


def _marcar_cabeceras(fn):
    @functools.wraps(fn)
    def envoltura(self, *a, **k):
        self._cabeceras_enviadas = True
        return fn(self, *a, **k)
    return envoltura


for _m in ("do_GET", "do_POST", "do_PUT", "do_PATCH", "do_DELETE", "do_OPTIONS", "do_TRACE", "do_CONNECT"):
    setattr(SyncHandler, _m, _con_manejo_global(getattr(SyncHandler, _m)))
SyncHandler.send_response = _marcar_cabeceras(SyncHandler.send_response)


# ── Rechazos con cuerpo: leer y descartar (con tope) antes de responder ───────
# Si se responde un 4xx/5xx y se cierra el socket con el cuerpo del pedido sin leer, Windows manda
# un RST y el cliente ve un error de red en vez del rechazo. Un unico punto: send_response.
# El tope es chico a proposito: sin sesion nadie puede hacer que el servidor lea mas que esto.
_TOPE_DESCARTE_BYTES = 1024 * 1024
_TOPE_DESCARTE_SEGUNDOS = 3.0


class _LectorContado:
    """Envuelve rfile y cuenta los bytes de cuerpo que los manejadores ya consumieron."""
    def __init__(self, f):
        self._f = f
        self.n = 0

    def read(self, *a):
        d = self._f.read(*a)
        self.n += len(d)
        return d

    def read1(self, *a):
        d = self._f.read1(*a)
        self.n += len(d)
        return d

    def readline(self, *a):
        d = self._f.readline(*a)
        self.n += len(d)
        return d

    def __getattr__(self, nombre):
        return getattr(self._f, nombre)


def _setup_contado(self):
    BaseHTTPRequestHandler.setup(self)
    self.rfile = _LectorContado(self.rfile)


def _descartar_cuerpo_pendiente(self):
    """Lee y descarta lo que falte del cuerpo declarado en Content-Length, hasta el tope y con tiempo limite.
    Devuelve True si quedo todo leido; si no, deja la conexion marcada para cerrarse (Connection: close)."""
    self._cuerpo_drenado = True
    cab = getattr(self, "headers", None)
    if cab is None:                      # rechazo antes de leer las cabeceras (linea de pedido rota o demasiado larga)
        return False
    if cab.get("Transfer-Encoding"):     # cuerpo por trozos: no se sabe cuanto falta, se cierra
        return False
    try:
        declarado = int(cab.get("Content-Length", 0) or 0)
    except (TypeError, ValueError):
        return False
    if declarado < 0:
        return False
    leido = self.rfile.n - getattr(self, "_rfile_n0", 0)
    falta = declarado - leido
    if falta <= 0:
        return True
    if falta > _TOPE_DESCARTE_BYTES:
        return False
    limite = time.monotonic() + _TOPE_DESCARTE_SEGUNDOS
    sock = self.connection
    previo = sock.gettimeout()
    try:
        while falta > 0:
            resto = limite - time.monotonic()
            if resto <= 0:
                return False
            sock.settimeout(resto)
            trozo = self.rfile._f.read1(min(falta, 65536)) if hasattr(self.rfile._f, "read1") \
                else self.rfile._f.read(min(falta, 65536))
            if not trozo:
                return False
            falta -= len(trozo)
        return True
    except (OSError, ValueError):
        return False
    finally:
        try:
            sock.settimeout(previo)
        except OSError:
            pass


def _con_descarte(fn):
    @functools.wraps(fn)
    def envoltura(self, codigo, *a, **k):
        if (isinstance(codigo, int) and codigo >= 400 and isinstance(self.rfile, _LectorContado)
                and not getattr(self, "_cuerpo_drenado", False)):
            if codigo == 429:            # quien ya paso el limite de velocidad no merece que se le lea nada: se cierra
                self._cuerpo_drenado = True
                ok = False
            else:
                ok = _descartar_cuerpo_pendiente(self)
            r = fn(self, codigo, *a, **k)
            if not ok:
                self.send_header("Connection", "close")   # tambien marca close_connection
            return r
        return fn(self, codigo, *a, **k)
    return envoltura


def _con_reinicio_de_cuerpo(fn):
    @functools.wraps(fn)
    def envoltura(self):
        self._cuerpo_drenado = False
        self._rfile_n0 = getattr(self.rfile, "n", 0)
        return fn(self)
    return envoltura


SyncHandler.setup = _setup_contado
for _m in ("do_GET", "do_POST", "do_PUT", "do_PATCH", "do_DELETE", "do_OPTIONS", "do_TRACE", "do_CONNECT"):
    setattr(SyncHandler, _m, _con_reinicio_de_cuerpo(getattr(SyncHandler, _m)))
SyncHandler.send_response = _con_descarte(SyncHandler.send_response)


class _BoundedServer(ThreadingHTTPServer):
    """ThreadingHTTPServer with a hard cap on concurrent request threads."""
    daemon_threads = True
    # Cola de conexiones pendientes de accept(): el valor de socketserver (5) se desborda con 20 pedidos simultaneos
    # (el kernel descarta el ACK y el cliente reintenta tras >= 1 s; el reenvio de puertos de Docker Desktop corta
    # esas conexiones sin responder). El kernel la acota con net.core.somaxconn.
    request_queue_size = 128
    _semaphore = threading.Semaphore(_MAX_THREADS)
    # Windows: SO_REUSEADDR deja abrir un puerto que otro proceso ya atiende (queda vivo pero sin
    # recibir nada); alli se usa exclusividad. Linux/Docker conserva reuse_address (reinicio rapido, TIME_WAIT).
    allow_reuse_address = (os.name != "nt")

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # HTTPServer.server_bind -> TCPServer.server_bind (bind) + nombre/puerto del servidor
        super().server_bind()

    def process_request(self, request, client_address):
        if not self._semaphore.acquire(blocking=False):
            try:
                request.close()
            except Exception:
                pass
            return
        t = threading.Thread(target=self._process_bounded, args=(request, client_address))
        t.daemon = True
        t.start()

    def _process_bounded(self, request, client_address):
        try:
            self.finish_request(request, client_address)
        except Exception:
            self.handle_error(request, client_address)
        finally:
            _release_db()
            self._semaphore.release()
            self.shutdown_request(request)


def main():
    # A-4: fail-safe — no arrancar en producción sin AUTH_SECRET_KEY configurada
    if config._IS_PROD and not config._AUTH_SECRET:
        print("[FATAL] ENV=production pero AUTH_SECRET_KEY no está configurada.")
        print("[FATAL] Configurá AUTH_SECRET_KEY como variable de entorno antes de iniciar.")
        sys.exit(1)

    # SEC-FIX-AUTH007: longitud mínima de AUTH_SECRET_KEY (defensa contra brute-force HMAC)
    if config._AUTH_SECRET and len(config._AUTH_SECRET) < 32:
        print("[FATAL] AUTH_SECRET_KEY debe tener al menos 32 caracteres.")
        print("[FATAL] Generá una clave segura: python -c \"import secrets; print(secrets.token_hex(32))\"")
        sys.exit(1)

    # Validar AUDIT_HMAC_KEY solo en producción: debe ser independiente de AUTH_SECRET_KEY.
    # Si comparten la misma clave, comprometer AUTH_SECRET_KEY permite también falsificar
    # el audit trail del Validation Book (ambos riesgos deben ser independientes).
    if config._IS_PROD:
        audit_key_env = os.environ.get("AUDIT_HMAC_KEY", "").strip()
        if not audit_key_env:
            print("[FATAL] AUDIT_HMAC_KEY no está configurada en producción.")
            print("[FATAL] Generá una clave independiente: python -c \"import secrets; print(secrets.token_hex(32))\"")
            print("[FATAL] Configurá AUDIT_HMAC_KEY en Railway Variables antes de iniciar.")
            sys.exit(1)
        if audit_key_env == os.environ.get("AUTH_SECRET_KEY", "").strip():
            print("[FATAL] AUDIT_HMAC_KEY y AUTH_SECRET_KEY no pueden ser iguales en producción.")
            print("[FATAL] Usá claves independientes para auth tokens y audit trail HMAC.")
            sys.exit(1)

    if config._IS_PROD and os.environ.get("AGENTES_GUION", "").strip():
        print("[AGENTES] AGENTES_GUION está definida pero se ignora en producción: los agentes usan siempre el proveedor real.")

    # Crear directorios de datos necesarios
    os.makedirs(DATA_DIR, exist_ok=True)

    # Motor de analisis: libreria dentro de este proceso (sin subproceso ni puerto aparte)
    if _cargar_motor() is not None:
        print("  Motor de análisis: cargado dentro del servidor (sin proceso aparte)")
    else:
        print("  [WARN] Motor de análisis no disponible: el análisis y el context pack responderán 503")

    # Puerto: CLI arg > env var PORT > default 11294
    port_arg = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("PORT", "11294")
    try:
        port = int(port_arg)
    except ValueError:
        port = 11294

    ip = get_local_ip()
    all_ips = get_all_local_ips()
    print("=" * 60)
    print("  Alfa - Servidor de sincronizacion")
    print("=" * 60)
    print(f"  Acceso local (PC):    http://localhost:{port}")
    print(f"  Acceso LAN (celular): http://{ip}:{port}")
    if len(all_ips) > 1:
        print(f"  IPs alternativas detectadas: {', '.join(a for a in all_ips if a != ip)}")
        print(f"  (Si la principal no funciona, prueba con las alternativas)")
    print("=" * 60)
    _mode = _no_auth_mode()
    if _is_auth_required():
        print("  MODO PRODUCCION: Autenticacion activa")
    else:
        print("  MODO LOCAL: Sin autenticacion (AUTH_SECRET_KEY no configurado)")
    if _mode == "local":
        print("  SIN LOGIN (ALLOW_NO_AUTH): activo solo para este equipo (localhost).")
        print("  Los demas equipos de la red NO tienen acceso (reciben 401).")
        print("  OJO: reenvios de puertos locales (tuneles, portproxy, ssh -R) exponen este modo sin login.")
    elif _mode == "lan":
        print("  *** ADVERTENCIA: SIN LOGIN EN LA RED LOCAL (ALLOW_NO_AUTH_LAN=true) ***")
        print("  *** Cualquier equipo de la misma red entra como ADMINISTRADOR. ***")
        print("  *** Usalo solo en una red de confianza y apagalo al terminar.   ***")
    elif os.environ.get("ALLOW_NO_AUTH", "").strip().lower() == "true":
        print("  ALLOW_NO_AUTH ignorado: ENV=production.")
    else:
        print("  Sin login desactivado: se requiere iniciar sesion.")
    import db_adapter as _dba0
    print(f"  Base de datos efectiva: {'PostgreSQL (DATABASE_URL)' if _dba0.USE_PG else _dba0.SQLITE_PATH}")
    print("  IMPORTANTE:")
    print("  - El celular debe estar en la misma red WiFi")
    print("  - Si Windows pregunta por permitir el acceso, click 'Permitir'")
    print("  - NO cierres esta ventana mientras uses la app")
    print("=" * 60)

    import db_adapter as _dba
    try:
        _db_init()
        _ensure_env_users()
        _migrate_to_unified_users()
        _bootstrap_superadmin()
        _migrar_accesos_explicitos(_get_db())   # despues de marcar al superadministrador (no recibe filas)
        _lev_rutas.al_arrancar(_get_db(), sys.modules[__name__])   # REEDI-PANTALLA: lo que quedo a medias pasa a parcial
        _red_rutas.al_arrancar(_get_db(), sys.modules[__name__])   # REDACTORES: idem (audita con el tipo real de cada trabajo)
        db = _get_db()
        n_users = db.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
        if _dba.USE_PG:
            print(f"  PostgreSQL: {_dba.DATABASE_URL.split('@')[-1]}")
        else:
            print(f"  SQLite: {_dba.SQLITE_PATH}")
        print(f"  Usuarios registrados: {n_users}")
    except Exception as _startup_err:
        sys.stderr.write(f"[startup] ERROR en inicialización de DB: {_startup_err}\n")
        import traceback; traceback.print_exc()
        if _dba.USE_PG:
            sys.stderr.write(f"[startup] DATABASE_URL = {_dba.DATABASE_URL[:40]}...\n")
    print("=" * 60)
    print()

    try:
        server = _BoundedServer(("0.0.0.0", port), SyncHandler)
    except OSError as _bind_err:
        sys.stderr.write(f"[FATAL] No se pudo abrir el puerto {port}: otro programa ya lo está usando "
                         f"o no hay permiso ({_bind_err}).\n")
        sys.stderr.write("[FATAL] Cerrá el otro programa o elegí otro puerto (argumento o variable PORT).\n")
        sys.stderr.flush()
        sys.exit(1)
    # Relleno unico de projects.code: en segundo plano, ya con el servidor escuchando (no demora el arranque)
    threading.Thread(target=_backfill_project_codes_thread, name="backfill-project-code", daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")
        server.server_close()


_mp_rutas.vincular(sys.modules[__name__])  # MAPEADOR: las rutas buscan las funciones del servidor en este modulo
_red_rutas.vincular(sys.modules[__name__])  # REDACTORES: idem
_ira_rutas.vincular(sys.modules[__name__])  # IRA: idem


if __name__ == "__main__":
    main()
