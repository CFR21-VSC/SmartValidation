"""
Prueba matriz rol x ruta (roles y proyectos privados).

Describe el resultado FINAL del plan: hasta la Task 11 la mayoria de test_matriz falla a proposito.
Entregable de la Task 1: la tabla de rutas (RUTAS), la matriz (MATRIZ), el extractor de rutas por `ast`
(falla cerrado ante formas nuevas de despachar) y el recorrido de todas las identidades contra un server.py real
con base descartable. Nunca toca el servidor real (11294) ni 8090: servidores propios en 12600-12649.

Ajustes del director que prevalecen sobre el plan:
  - administrar_accesos: SA OK; ADM miembro OK solo hacia usuarios analyst/auditor (hacia admin, client o el
    superadministrador: 403 sin_permiso); ADM no miembro 404; ANA/AUD miembros 403; DEV OK.
  - Auditoria: los eventos del superadministrador NO aparecen para quien no es superadministrador.
  - El nombre visible (`d`) sale siempre de la base, nunca del token.
"""
import ast
import http.client
import json
import os
import random
import shutil
import socket
import sqlite3
import sys
import tempfile
import time
import uuid
from pathlib import Path

import pytest
import requests

import test_hallazgos_servidor as _hs
from test_hallazgos_servidor import Srv
from _permisos_helper import (cookie_falsificada_dev, cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario)

ROOT = Path(__file__).resolve().parent.parent
SERVER_PY = ROOT / "server.py"
sys.path.insert(0, str(ROOT))

SECRET = "t" * 40
RANGO_PUERTOS = range(12600, 12650)
PROTOCOLOS = ("PIQ", "POQ", "PPQ", "EVPROT")
RECHAZOS = ("sin_acceso", "sin_permiso", "superadmin_sin_tareas")
PNG_URI = "data:image/png;base64,iVBORw0KGgo="

# ═════════════════════════════ extractor de rutas (ast) ═════════════════════════════


def _tupla_de_textos(nodo):
    if isinstance(nodo, ast.Tuple) and nodo.elts and all(
            isinstance(e, ast.Constant) and isinstance(e.value, str) for e in nodo.elts):
        return [e.value for e in nodo.elts]
    return None


def extraer_rutas(server_py: Path) -> set:
    """Recorre cada do_X de SyncHandler y devuelve {(X, clave)}. Claves: ==ruta, in:a|b, sw:p, ew:s, re:_RE_X, *.
    Cualquier otro uso del nombre `path` que no sepa clasificar lanza ValueError con el numero de linea."""
    arbol = ast.parse(Path(server_py).read_text(encoding="utf-8"))
    tuplas_modulo = {}
    for n in arbol.body:
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            t = _tupla_de_textos(n.value)
            if t is not None:
                tuplas_modulo[n.targets[0].id] = t
    clase = next((n for n in arbol.body if isinstance(n, ast.ClassDef) and n.name == "SyncHandler"), None)
    if clase is None:
        raise ValueError("no hay una clase SyncHandler")
    salida = set()
    for fn in clase.body:
        if not (isinstance(fn, ast.FunctionDef) and fn.name.startswith("do_")):
            continue
        metodo = fn.name[3:]
        salida.add((metodo, "*"))
        tuplas = dict(tuplas_modulo)
        padre = {}
        for n in ast.walk(fn):
            for h in ast.iter_child_nodes(n):
                padre[h] = n
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                t = _tupla_de_textos(n.value)
                if t is not None:
                    tuplas[n.targets[0].id] = t
        for n in ast.walk(fn):
            if not (isinstance(n, ast.Name) and n.id == "path") or isinstance(n.ctx, ast.Store):
                continue                       # `path = urlparse(...).path` es una asignacion, no un uso
            p = padre.get(n)
            donde = f"do_{metodo} linea {n.lineno}"
            if isinstance(p, ast.Compare) and p.left is n and len(p.ops) == 1:
                comp = p.comparators[0]
                if isinstance(p.ops[0], ast.Eq) and isinstance(comp, ast.Constant) and isinstance(comp.value, str):
                    salida.add((metodo, "==" + comp.value))
                    continue
                if isinstance(p.ops[0], ast.In) and _tupla_de_textos(comp) is not None:
                    salida.add((metodo, "in:" + "|".join(_tupla_de_textos(comp))))
                    continue
            elif isinstance(p, ast.Attribute) and p.value is n and p.attr in ("startswith", "endswith"):
                llamada = padre.get(p)
                if isinstance(llamada, ast.Call) and llamada.func is p and len(llamada.args) == 1 \
                        and not llamada.keywords:
                    arg = llamada.args[0]
                    pref = "sw:" if p.attr == "startswith" else "ew:"
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        salida.add((metodo, pref + arg.value))
                        continue
                    if isinstance(arg, ast.Name):          # any(path.startswith(p) for p in NOMBRE)
                        gen = padre.get(llamada)
                        while gen is not None and not isinstance(gen, ast.GeneratorExp):
                            gen = padre.get(gen)
                        resuelto = False
                        if gen is not None:
                            for g in gen.generators:
                                if isinstance(g.target, ast.Name) and g.target.id == arg.id \
                                        and isinstance(g.iter, ast.Name) and g.iter.id in tuplas:
                                    for v in tuplas[g.iter.id]:
                                        salida.add((metodo, pref + v))
                                    resuelto = True
                                    break
                        if resuelto:
                            continue
            elif isinstance(p, ast.Call) and n in p.args:
                f = p.func
                if isinstance(f, ast.Attribute) and f.attr == "match" and isinstance(f.value, ast.Name) \
                        and f.value.id.startswith("_RE_") and len(p.args) == 1:
                    salida.add((metodo, "re:" + f.value.id))
                    continue
                if isinstance(f, ast.Attribute) and f.attr == "_csrf_blocked":
                    continue
            elif isinstance(p, ast.Subscript) and p.value is n:      # path[len(...):]
                continue
            raise ValueError(f"forma de despacho no reconocida en {donde}: revisar el extractor y la tabla de rutas")
    return salida


# ═════════════════════════════ tabla de rutas (Tabla de rutas del plan) ═════════════════════════════

RUTAS: dict = {}
_R: dict = {}      # clave corta del plan (R01..) -> (metodo, clave), solo para mensajes


def _f(nro, metodo, clave, tipo, ruta="", accion=None, cuerpo=None, **extra):
    fila = {"tipo": tipo, "accion": accion, "metodo": metodo, "ruta": ruta, "cuerpo": cuerpo,
            "destructiva": metodo != "GET" and tipo == "accion", "nro": nro}
    fila.update(extra)
    assert (metodo, clave) not in RUTAS, (metodo, clave)
    RUTAS[(metodo, clave)] = fila
    _R[nro] = (metodo, clave)


_PNG = {"data": PNG_URI}
_LOGIN = {"identidades": ("ANON",), "estados_ok": (400, 401, 429)}

# GET
_f("R01", "GET", "==/favicon.ico", "publico", "/favicon.ico")
for _i, _p in enumerate(("/js/", "/css/", "/lib/", "/img/", "/fonts/")):
    _f("R02" + "abcde"[_i], "GET", "sw:" + _p, "publico", _p + "x.js")
_f("R03", "GET", "==/health", "publico", "/health")
_f("R04", "GET", "==/api/config", "publico", "/api/config")
_f("R05", "GET", "in:/login|/login.html", "publico", "/login")
_f("R06", "GET", "==/session-ended.html", "publico", "/session-ended.html")
_f("R07", "GET", "==/auth/session", "propio", "/auth/session")
_f("R08", "GET", "sw:/sync/", "guarda", "/sync/x")
_f("R09", "GET", "sw:/sync/session/", "token", "/sync/session/tokeninexistente")
_f("R10", "GET", "sw:/sync/photos/", "token", "/sync/photos/tokeninexistente")
_f("R11a", "GET", "in:/||/client|/client/", "guarda", "/client")
_f("R11b", "GET", "ew:.html", "guarda", "/x.html")
_f("R11c", "GET", "in:/firmas|/firmas/|/firmas/index.html", "guarda", "/firmas")
_f("R11d", "GET", "in:/captura|/captura/|/captura/index.html", "guarda", "/captura")
_f("R11e", "GET", "==/sin-acceso.html", "guarda", "/sin-acceso.html")
_f("R11f", "GET", "in:|/|/app.html|/index.html", "guarda", "/app.html")
_f("R11h", "GET", "==/index.html", "guarda", "/index.html")   # SA y auditor van a /app.html (Task 11)
_f("R11g", "GET", "in:/|", "guarda", "/")      # no figura en la tabla del plan; el servidor la usa (guarda de cliente)
_f("R12", "GET", "==/sync/info", "accion", "/sync/info", "usar_captura_movil")
_f("R13", "GET", "==/api/me", "propio", "/api/me")
_f("R14", "GET", "in:/api/projects|/api/projects/", "accion", "/api/projects", "listar_proyectos")
_f("R15", "GET", "re:_RE_PROJ_EXPORT", "accion", "/api/projects/{P}/export", "exportar_proyecto")
_f("R16", "GET", "re:_RE_PROJ_FOLDER_SCAN", "accion", "/api/projects/{P}/folder-scan", "escribir_documentos")
_f("R17", "GET", "re:_RE_PROJ_ID", "accion", "/api/projects/{P}", "ver_proyecto")
_f("R18", "GET", "re:_RE_PROJ_DOCS", "accion", "/api/projects/{P}/documents", "listar_documentos")
_f("R19", "GET", "re:_RE_PROJ_FIRMA_STATUS", "accion", "/api/projects/{P}/firma-status", "leer_documentos")
_f("R20", "GET", "re:_RE_COHERENCE_PACK", "accion", "/api/projects/{P}/coherence-pack?for=FRS", "leer_documentos")
_f("R21", "GET", "re:_RE_PROJ_DOC_FIRMAS_COMMENTS", "accion", "/api/projects/{P}/documents/URS/firmas-comments",
   "leer_documentos")
_f("R22", "GET", "re:_RE_EXECUTIONS", "accion", "/api/projects/{P}/executions", "leer_ejecucion")
_f("R23", "GET", "re:_RE_EVIDENCE_BULK", "accion", "/api/projects/{P}/evidence?index=1", "leer_reporte_ejecuciones")
_f("R23b", "GET", "re:_RE_EVIDENCE_HISTORIA", "accion", "/api/projects/{P}/evidence-historia", "leer_reporte_ejecuciones")
_f("R24", "GET", "re:_RE_EVIDENCE_ONE", "accion", "/api/projects/{P}/evidence/{C}", "leer_reporte_ejecuciones")
_f("R24b", "GET", "re:_RE_EVIDENCE_FILE", "accion", "/api/projects/{P}/evidence/{C}/file", "leer_reporte_ejecuciones")
_f("R26b", "GET", "re:_RE_MOBILE_PHOTOS", "accion", "/api/projects/{P}/mobile-photos", "leer_ejecucion")      # paso 1.13
_f("R27", "GET", "re:_RE_PROJ_SNAPSHOT", "accion", "/api/projects/{P}/snapshot", "leer_ejecucion")
_f("R28", "GET", "re:_RE_PROJ_REV", "accion", "/api/projects/{P}/rev", "leer_ejecucion")
_f("R29", "GET", "re:_RE_MAPEO_LIST", "accion", "/api/mapeo/projects", "usar_mapeo")
_f("R30", "GET", "re:_RE_MAPEO_ONE", "accion", "/api/mapeo/projects/m1", "usar_mapeo")
_f("R31", "GET", "re:_RE_ANALYTICS", "accion", "/api/analytics/health", "usar_analitica", red_externa=True)
_f("R34", "GET", "re:_RE_PROJ_DOC", "accion", "/api/projects/{P}/documents/{T}", "leer_documentos")
_f("R35", "GET", "re:_RE_PROJ_PEOPLE_BOOK", "accion", "/api/projects/{P}/people-book", "leer_documentos")
_f("R35b", "GET", "re:_RE_PROJ_PERSONAL", "accion", "/api/projects/{P}/personal", "leer_documentos")
_f("R36", "GET", "sw:/admin/", "guarda", "/admin/x")
_f("R37", "GET", "==/admin/users", "accion", "/admin/users", "gestionar_usuarios")
_f("R38", "GET", "==/admin/audit-events", "accion", "/admin/audit-events", "ver_auditoria")
_f("R39", "GET", "==/admin/audit-events/export", "accion", "/admin/audit-events/export", "ver_auditoria")
_f("R39b", "GET", "==/admin/evidence/storage-status", "accion", "/admin/evidence/storage-status", "gestionar_usuarios")
_f("R40", "GET", "re:_RE_ADMIN_USER_ID", "accion", "/admin/users/{U}", "gestionar_usuarios")
_f("R44", "GET", "re:_RE_PROJ_MEMBERS", "accion", "/api/projects/{P}/members", "ver_miembros")      # nueva (Task 11)
_f("R44b", "GET", "re:_RE_PROJ_MEMBERS_CAND", "accion", "/api/projects/{P}/members/candidatos",
   "administrar_accesos")                                                                            # nueva (Task 11)
_f("R45", "GET", "re:_RE_PROJ_EXEC_REPORT", "accion", "/api/projects/{P}/execution-report",
   "leer_reporte_ejecuciones")                                                                       # nueva (Task 10)
_f("R45b", "GET", "re:_RE_DICTAMENES", "accion", "/api/projects/{P}/dictamenes", "leer_reporte_ejecuciones")   # dictamen confirmado
# POST
_f("R46", "POST", "==/auth/login", "publico", "/auth/login", cuerpo={}, **_LOGIN)
_f("R47", "POST", "==/auth/logout", "publico", "/auth/logout", cuerpo={}, identidades=("ANON",))
_f("R48", "POST", "==/auth/change-credentials", "propio", "/auth/change-credentials", cuerpo={})
_f("R49", "POST", "==/auth/set-signing-pin", "propio", "/auth/set-signing-pin", cuerpo={})
_f("R50", "POST", "sw:/sync/", "guarda", "/sync/x", cuerpo={})
_f("R51", "POST", "==/sync/photo", "token", "/sync/photo", cuerpo={})
_f("R52", "POST", "re:_RE_BRIDGE_VALIDATE_PUSH", "servicio", "/api/bridge/projects/{P}/documents/URS/validate-and-push",
   cuerpo={})
_f("R53", "POST", "==/api/me/pin", "propio", "/api/me/pin", cuerpo={})
_f("R54", "POST", "==/api/projects", "accion", "/api/projects", "crear_proyecto", {"name": "N{N}"})
_f("R55", "POST", "==/api/projects/import", "accion", "/api/projects/import", "crear_proyecto",
   {"schemaVersion": "1.0", "project": {"name": "Imp{N}"}, "documents": []})
_f("R56", "POST", "re:_RE_PROJ_BRANDING", "accion", "/api/projects/{P}/branding", "editar_datos_proyecto",
   {"cliente": "X"})
_f("R56b", "POST", "re:_RE_PROJ_INVOLUCRADOS", "accion", "/api/projects/{P}/involucrados", "editar_datos_proyecto",
   {"involucrados": []})
_f("R56c", "POST", "re:_RE_PROJ_MARCA_BLANCA", "accion", "/api/projects/{P}/marca-blanca", "editar_datos_proyecto",
   {"marca_blanca": False, "marca_blanca_nombre": ""})
# Agentes de IA: la corrida pide usar_ia (global) Y acceso al proyecto, asi que no encaja en una sola accion de la matriz:
# la fila lleva su esperado por identidad (ADM_NO: usar_ia si, pero el proyecto no es suyo -> 404; el resto, 403 por usar_ia).
_f("R56d", "GET", "re:_RE_PROJ_AG_CORRIDAS", "accion", "/api/projects/{P}/agentes/corridas", "leer_documentos")
_f("R56e", "POST", "re:_RE_PROJ_AG_GAMP", "accion", "/api/projects/{P}/agentes/clasificador-gamp", None, {},
   esperado={"SA": "SA", "ADM": "OK", "ADM_NO": "404", "ANA": "403", "ANA_NO": "403", "AUD": "403", "AUD_NO": "403",
             "CLI": "401", "RARO": "403", "ANON": "401"})
# La decision exige leer_documentos (el superadministrador no trabaja dentro de los proyectos) Y editar_datos_proyecto.
_f("R56f", "POST", "re:_RE_PROJ_AG_DECISION", "accion", "/api/projects/{P}/agentes/corridas/" + "0" * 32 + "/decision",
   "leer_documentos", {"decision": "rechazada", "categoria_final": None})
# Leer una corrida completa: leer_documentos (el superadministrador queda afuera, D-034); la corrida "0"*32 no existe.
_f("R56l", "GET", "re:_RE_PROJ_AG_CORRIDA_UNO", "accion", "/api/projects/{P}/agentes/corridas/" + "0" * 32,
   "leer_documentos")
# La descripcion exige leer_documentos (el superadministrador queda afuera, D-034) ademas de ver/editar el proyecto.
_f("R56g", "GET", "re:_RE_PROJ_DESCRIPCION", "accion", "/api/projects/{P}/descripcion", "leer_documentos")
_f("R56h", "PUT", "re:_RE_PROJ_DESCRIPCION", "accion", "/api/projects/{P}/descripcion", "leer_documentos",
   {"descripcion_sistema": None})
# Consentir y retirar: usar_ia + editar_datos_proyecto (acción compuesta, como R56e).
_ESP_CONSENT = {"SA": "SA", "ADM": "OK", "ADM_NO": "404", "ANA": "403", "ANA_NO": "403", "AUD": "403", "AUD_NO": "403",
                "CLI": "401", "RARO": "403", "ANON": "401"}
_f("R56i", "POST", "re:_RE_PROJ_AG_CONSENT", "accion", "/api/projects/{P}/agentes/consentimiento", None,
   {"version": "1"}, esperado=_ESP_CONSENT)
_f("R56j", "DELETE", "re:_RE_PROJ_AG_CONSENT", "accion", "/api/projects/{P}/agentes/consentimiento", None,
   esperado=_ESP_CONSENT)
# Cambio manual de la categoria: leer_documentos + editar_datos_proyecto (el superadministrador queda afuera, D-034).
# Como la decision, el acceso al proyecto se mira primero: quien no es del proyecto recibe 404 (no se revela que existe).
_f("R56m", "POST", "re:_RE_PROJ_AG_CATEGORIA", "accion", "/api/projects/{P}/agentes/categoria", None, {},
   esperado={"SA": "SA", "ADM": "OK", "ADM_NO": "404", "ANA": "403", "ANA_NO": "404", "AUD": "403", "AUD_NO": "404",
             "CLI": "401", "RARO": "404", "ANON": "401"})
# Estado del panel: ver_proyecto; a quien no tiene usar_ia le contesta 200 con permitido false.
_f("R56k", "GET", "re:_RE_PROJ_AG_ESTADO", "accion", "/api/projects/{P}/agentes/estado", "ver_proyecto")
# Ficha del sistema: leer (tres rutas GET) y guardar. El cuerpo vacio del POST se rechaza con 400 despues de decidir el permiso.
_f("R56n", "GET", "re:_RE_PROJ_FICHA", "accion", "/api/projects/{P}/ficha", "ver_ficha")
_f("R56o", "GET", "re:_RE_PROJ_FICHA_REVS", "accion", "/api/projects/{P}/ficha/revisiones", "ver_ficha")
_f("R56p", "GET", "re:_RE_PROJ_FICHA_PROP", "accion", "/api/projects/{P}/ficha/propuesta", "ver_ficha")
_f("R56q", "POST", "re:_RE_PROJ_FICHA", "accion", "/api/projects/{P}/ficha", "editar_ficha", {})
# Lector de manuales: usar_ia primero (global), luego acceso al proyecto y editar_ficha; el superadministrador queda afuera.
_f("R56r", "GET", "re:_RE_PROJ_LECTOR_DOCS", "accion", "/api/projects/{P}/lector/documentos", None, esperado=_ESP_CONSENT)
_f("R56s", "POST", "re:_RE_PROJ_LECTOR_DOCS", "accion", "/api/projects/{P}/lector/documentos", None, {}, esperado=_ESP_CONSENT)
_f("R56t", "POST", "re:_RE_PROJ_LECTOR_REDUCIR", "accion", "/api/projects/{P}/lector/documentos/" + "0" * 32 + "/reducir",
   None, {}, esperado=_ESP_CONSENT)
# Reedi (lector, etapa 2): las mismas condiciones que el lector (usar_ia, acceso al proyecto, editar_ficha). Aceptar la
# descripcion suma editar_datos_proyecto y leer_documentos (los de PUT /descripcion): el orden de rechazos de las
# identidades de la matriz es el mismo, por eso comparten el esperado.
_f("R56u", "POST", "re:_RE_PROJ_LECTOR_SELECCION", "accion", "/api/projects/{P}/lector/documentos/" + "0" * 32 + "/seleccion",
   None, {}, esperado=_ESP_CONSENT)
_f("R56v", "POST", "re:_RE_PROJ_LECTOR_PROPONER", "accion", "/api/projects/{P}/lector/documentos/" + "0" * 32 + "/proponer-descripcion",
   None, {}, esperado=_ESP_CONSENT)
_f("R56w", "GET", "re:_RE_PROJ_LECTOR_LECTURA", "accion", "/api/projects/{P}/lector/lecturas/" + "0" * 32, None,
   esperado=_ESP_CONSENT)
_f("R56x", "POST", "re:_RE_PROJ_LECTOR_ACEPTAR", "accion", "/api/projects/{P}/lector/lecturas/" + "0" * 32 + "/aceptar-descripcion",
   None, {}, esperado=_ESP_CONSENT)
# Levantar el manual (Reedi, REEDI-PANTALLA): las mismas condiciones que el lector (usar_ia, acceso, editar_ficha) y, despues,
# el interruptor LECTOR_LEVANTAR_HABILITADO (503 si esta apagado: no cuenta como rechazo de permiso).
_LV = "/api/projects/{P}/lector/"
_f("R56y1", "GET", "re:_RE_LEV_LISTA", "accion", _LV + "levantamientos", None, esperado=_ESP_CONSENT)
_f("R56y2", "GET", "re:_RE_LEV_UNO", "accion", _LV + "levantamientos/" + "0" * 32, None, esperado=_ESP_CONSENT)
_f("R56y3", "GET", "re:_RE_LEV_RESULTADO", "accion", _LV + "levantamientos/" + "0" * 32 + "/resultado", None, esperado=_ESP_CONSENT)
_f("R56y4", "GET", "re:_RE_LEV_EXPORTAR", "accion", _LV + "levantamientos/" + "0" * 32 + "/exportar", None, esperado=_ESP_CONSENT)
_f("R56z1", "POST", "re:_RE_LEV_ESTIMAR", "accion", _LV + "documentos/" + "0" * 32 + "/levantar/estimar", None, {}, esperado=_ESP_CONSENT)
_f("R56z2", "POST", "re:_RE_LEV_INICIAR", "accion", _LV + "documentos/" + "0" * 32 + "/levantar", None, {}, esperado=_ESP_CONSENT)
_f("R56z3", "POST", "re:_RE_LEV_CANCELAR", "accion", _LV + "levantamientos/" + "0" * 32 + "/cancelar", None, {}, esperado=_ESP_CONSENT)
_f("R56z4", "POST", "re:_RE_LEV_REANUDAR", "accion", _LV + "levantamientos/" + "0" * 32 + "/reanudar", None, {}, esperado=_ESP_CONSENT)
_f("R56z5", "POST", "re:_RE_LEV_DECISIONES", "accion", _LV + "levantamientos/" + "0" * 32 + "/decisiones", None, {}, esperado=_ESP_CONSENT)
# Mapi (mapeador): leer = ver_ficha; todo lo que cambia o gasta = usar_ia + ver_proyecto + editar_ficha (como el lector).
_f("R56m1", "GET", "re:_RE_PROJ_MAPEADOR", "accion", "/api/projects/{P}/mapeador", "ver_ficha")
_f("R56m2", "POST", "re:_RE_PROJ_MAPEADOR", "accion", "/api/projects/{P}/mapeador/turno", None, {}, esperado=_ESP_CONSENT)
# Redactor de URS: leer = ver_ficha; estimar, crear, cancelar, reanudar y revisar = usar_ia + ver_proyecto + editar_ficha (como Mapi y el lector).
_RU = "/api/projects/{P}/redactor-urs/"
_f("R56r1", "GET", "re:_RE_RUR_PRECOND", "accion", _RU + "precondiciones", "ver_ficha")
_f("R56r2", "POST", "re:_RE_RUR_ESTIMAR", "accion", _RU + "estimar", None, {}, esperado=_ESP_CONSENT)
_f("R56r3", "GET", "re:_RE_RUR_TRABAJOS", "accion", _RU + "trabajos", "ver_ficha")
_f("R56r4", "POST", "re:_RE_RUR_TRABAJOS", "accion", _RU + "trabajos", None, {}, esperado=_ESP_CONSENT)
_f("R56r5", "GET", "re:_RE_RUR_UNO", "accion", _RU + "trabajos/" + "0" * 32, "ver_ficha")
_f("R56r6", "GET", "re:_RE_RUR_PROPUESTA", "accion", _RU + "trabajos/" + "0" * 32 + "/propuesta", "ver_ficha")
_f("R56r7", "POST", "re:_RE_RUR_CANCELAR", "accion", _RU + "trabajos/" + "0" * 32 + "/cancelar", None, {}, esperado=_ESP_CONSENT)
_f("R56r8", "POST", "re:_RE_RUR_REANUDAR", "accion", _RU + "trabajos/" + "0" * 32 + "/reanudar", None, {}, esperado=_ESP_CONSENT)
_f("R56r9", "POST", "re:_RE_RUR_REVISION", "accion", _RU + "trabajos/" + "0" * 32 + "/revision", None, {}, esperado=_ESP_CONSENT)
# Guardar el URS: los de redactar mas escribir_documentos (el analista y el auditor no); sin consentimiento (no sale nada al proveedor).
_f("R56r10", "POST", "re:_RE_RUR_GUARDAR", "accion", _RU + "trabajos/" + "0" * 32 + "/guardar", None, {}, esperado=_ESP_CONSENT)
# Redactores genericos /redactor/{TIPO}/...: mismos permisos que el alias de URS.
_RG = "/api/projects/{P}/redactor/"
_RGT = _RG + "FRS/"
_f("R57g1", "GET", "re:_RE_RED_ESTADO", "accion", _RG + "estado", "ver_ficha")
_f("R57g2", "GET", "re:_RE_RED_PRECOND", "accion", _RGT + "precondiciones", "ver_ficha")
_f("R57g3", "POST", "re:_RE_RED_ESTIMAR", "accion", _RGT + "estimar", None, {}, esperado=_ESP_CONSENT)
_f("R57g4", "GET", "re:_RE_RED_TRABAJOS", "accion", _RGT + "trabajos", "ver_ficha")
_f("R57g5", "POST", "re:_RE_RED_TRABAJOS", "accion", _RGT + "trabajos", None, {}, esperado=_ESP_CONSENT)
_f("R57g6", "GET", "re:_RE_RED_UNO", "accion", _RGT + "trabajos/" + "0" * 32, "ver_ficha")
_f("R57g7", "GET", "re:_RE_RED_PROPUESTA", "accion", _RGT + "trabajos/" + "0" * 32 + "/propuesta", "ver_ficha")
_f("R57g8", "POST", "re:_RE_RED_CANCELAR", "accion", _RGT + "trabajos/" + "0" * 32 + "/cancelar", None, {}, esperado=_ESP_CONSENT)
_f("R57g9", "POST", "re:_RE_RED_REANUDAR", "accion", _RGT + "trabajos/" + "0" * 32 + "/reanudar", None, {}, esperado=_ESP_CONSENT)
_f("R57g10", "POST", "re:_RE_RED_REVISION", "accion", _RGT + "trabajos/" + "0" * 32 + "/revision", None, {}, esperado=_ESP_CONSENT)
_f("R57g11", "POST", "re:_RE_RED_CONFIRMACIONES", "accion", _RGT + "trabajos/" + "0" * 32 + "/confirmaciones", None, {}, esperado=_ESP_CONSENT)
_f("R57g12", "POST", "re:_RE_RED_GUARDAR", "accion", _RGT + "trabajos/" + "0" * 32 + "/guardar", None, {}, esperado=_ESP_CONSENT)
# Tablero Excel: emitir_tablero (se decide antes de leer nada).
_f("R15b", "GET", "re:_RE_TABLERO_EXCEL", "accion", "/api/projects/{P}/tablero-excel", "emitir_tablero")
_f("R15c", "GET", "re:_RE_TABLERO_EXCEL_VERIFICAR", "accion", "/api/projects/{P}/tablero-excel/verificar?sha256=" + "0" * 64,
   "emitir_tablero")
_f("R57", "POST", "re:_RE_PROJ_FOLDER", "accion", "/api/projects/{P}/folder", "escribir_documentos",
   {"path": "no-existe-zz"})
_f("R58", "POST", "re:_RE_PROJ_FOLDER_IMPORT", "accion", "/api/projects/{P}/folder-import", "escribir_documentos", {})
_f("R59", "POST", "==/api/me/last-project", "accion", "/api/me/last-project", "ver_proyecto", {"projectId": "{P}"})
_f("R60", "POST", "re:_RE_PROJ_SNAPSHOT_DELTA", "accion", "/api/projects/{P}/snapshot/delta", "registrar_ejecucion",
   {"baseRev": 0, "changes": {}})
_f("R61", "POST", "re:_RE_PROJ_SNAPSHOT", "accion", "/api/projects/{P}/snapshot", "registrar_ejecucion",
   {"snapshot": {"systemInfo": {}, "tests": [], "groups": [], "protocols": []}})
_f("R62", "POST", "re:_RE_EXECUTION_ONE", "accion", "/api/projects/{P}/executions/TC-IQ-001", "registrar_ejecucion",
   {"status": "pass", "notes": "x"})
_f("R63", "POST", "re:_RE_EVIDENCE_BULK", "accion", "/api/projects/{P}/evidence", "registrar_ejecucion",
   {"images": {"{P}_TC-IQ-002_1": PNG_URI}})
_f("R64", "POST", "re:_RE_EVIDENCE_BATCH_PROJ", "accion", "/api/projects/{P}/evidence/batch",
   "leer_reporte_ejecuciones", {"ids": ["{C}"]})
_f("R65b", "POST", "re:_RE_MOBILE_PHOTO_ACT", "accion", "/api/projects/{P}/mobile-photos/x/discard", "registrar_ejecucion", {})
_f("R65", "POST", "re:_RE_EVIDENCE_ONE", "accion", "/api/projects/{P}/evidence/{C}", "registrar_ejecucion", _PNG)
_f("R66", "POST", "re:_RE_ANALYTICS", "accion", "/api/analytics/coherence-pack", "usar_analitica", {},
   red_externa=True)
_f("R70", "POST", "re:_RE_MAPEO_ONE", "accion", "/api/mapeo/projects/m1", "usar_mapeo", {"name": "x", "state": {}})
_f("R71", "POST", "re:_RE_NOTIFY_DESVIOS", "accion", "/api/notify-desvios", "registrar_ejecucion",
   {"projectId": "{P}", "desvios": []})
_f("R72", "POST", "re:_RE_PROJ_DOC_SEND_FIRMAS", "accion", "/api/projects/{P}/documents/URS/send-to-firmas",
   "enviar_a_firmas", {})
_f("R73", "POST", "re:_RE_PROJ_DOC", "accion", "/api/projects/{P}/documents/{T}", "escribir_documentos", {})
_f("R74", "POST", "sw:/admin/", "guarda", "/admin/x", cuerpo={})
_f("R75", "POST", "==/admin/users", "accion", "/admin/users", "gestionar_usuarios",
   {"username": "nuevo_{N}", "display_name": "X", "password": "Clave-valida-123", "role": "analyst"})
_f("R77", "POST", "re:_RE_ADMIN_USR_PIN", "accion", "/admin/users/{U}/pin", "gestionar_usuarios", {"pin": "123456"})
_f("R78", "POST", "re:_RE_ADMIN_USR_PWD", "accion", "/admin/users/{U}/password", "gestionar_usuarios",
   {"password": "Clave-valida-123"})
_f("R79", "POST", "re:_RE_ADMIN_USR_UNLOCK", "accion", "/admin/users/{U}/unlock", "gestionar_usuarios", {})
_f("R80", "POST", "re:_RE_ADMIN_ACCESS", "accion", "/admin/users/{U}/access", "administrar_accesos",
   {"project_id": "{P}"})
_f("R80b", "POST", "re:_RE_PROJ_MEMBERS", "accion", "/api/projects/{P}/members", "administrar_accesos",
   {"user_id": "{U}"})                                                                               # nueva (Task 11)
_f("R81", "POST", "==/ai/generate", "accion", "/ai/generate", "usar_ia", {})
_f("R83", "POST", "==/sync/session", "accion", "/sync/session", "registrar_ejecucion",
   {"session_data": {"x": 1}, "project_id": "{P}"})
_f("R97b", "POST", "re:_RE_DICTAMEN_ONE", "accion", "/api/projects/{P}/dictamenes/protocol_x", "confirmar_dictamen",
   {"valor": "CUMPLE", "propuesto": "CUMPLE", "base": "abc123"})                                       # solo administrador
_f("R97", "POST", "re:_RE_AEX_REGISTRO", "accion", "/api/projects/{P}/aex-registro", "registrar_ejecucion",
   {"codigo": "AEX-1", "protocolo": "", "evidencias": 3, "pruebas": 1, "pdf_sha256": "a" * 64,
    "pdf_bytes": 100, "ancho_max": 1600, "calidad": 0.7})      # ruta nueva (rama fase1-aex), fuera de la tabla del plan
# DELETE
_f("R84", "DELETE", "sw:/sync/session/", "token", "/sync/session/tokeninexistente")
_f("R85", "DELETE", "re:_RE_EVIDENCE_ONE", "accion", "/api/projects/{P}/evidence/{C}", "registrar_ejecucion")
_f("R86", "DELETE", "re:_RE_EVIDENCE_BULK", "accion", "/api/projects/{P}/evidence", "borrar_ejecuciones")
_f("R87", "DELETE", "re:_RE_PROJ_DOC", "accion", "/api/projects/{P}/documents/{T}", "escribir_documentos")
_f("R88", "DELETE", "re:_RE_MAPEO_ONE", "accion", "/api/mapeo/projects/m1", "usar_mapeo")
_f("R89b", "GET", "re:_RE_PROJ_BORRADO_PREVIO", "accion", "/api/projects/{P}/borrado-previo", "borrar_proyecto")
_f("R89", "DELETE", "re:_RE_PROJ_ID", "accion", "/api/projects/{P}", "borrar_proyecto")
_f("R90", "DELETE", "sw:/admin/", "guarda", "/admin/x")
_f("R91", "DELETE", "re:_RE_ADMIN_ACC_P", "accion", "/admin/users/{U}/access/{P}", "administrar_accesos")
_f("R91b", "DELETE", "re:_RE_PROJ_MEMBER_ONE", "accion", "/api/projects/{P}/members/{U}", "administrar_accesos")
_f("R92", "DELETE", "re:_RE_ADMIN_USER_ID", "accion", "/admin/users/{U}", "gestionar_usuarios")
# PUT / PATCH
_f("R93", "PUT", "re:_RE_PROJ_DOC", "accion", "/api/projects/{P}/documents/{T}", "escribir_documentos", {})
_f("R93b", "PUT", "re:_RE_EVIDENCE_FILE", "accion", "/api/projects/{P}/evidence/{C}/file", "registrar_ejecucion", {})
_f("R94", "PATCH", "sw:/admin/", "guarda", "/admin/x", cuerpo={})
_f("R95", "PATCH", "re:_RE_ADMIN_USER_ID", "accion", "/admin/users/{U}", "gestionar_usuarios",
   {"display_name": "Otro"})
# R96: una fila por metodo
for _m in ("GET", "POST", "PUT", "PATCH", "DELETE"):
    _f("R96" + _m[0], _m, "*", "metodo", "/api/no-existe-zz", cuerpo={} if _m != "GET" else None)
_f("R96O", "OPTIONS", "*", "metodo", "/api/no-existe-zz", estado_fijo=204)
_f("R96T", "TRACE", "*", "metodo", "/api/no-existe-zz", estado_fijo=405)
_f("R96C", "CONNECT", "*", "metodo", "/api/no-existe-zz", estado_fijo=405)

# ═════════════════════════════ matriz identidad x accion ═════════════════════════════

IDENTIDADES = ("SA", "ADM", "ADM_NO", "ANA", "ANA_NO", "AUD", "AUD_NO", "CLI", "RARO", "ANON")

# accion: (SA, ADM miembro, ANA miembro, AUD miembro, DEV, no miembro / CLI / RARO)
_PROYECTO = {
    "ver_proyecto":             ("OK", "OK", "OK",  "OK",  "OK", "404"),
    "ver_miembros":             ("OK", "OK", "403", "403", "OK", "404"),
    "administrar_accesos":      ("OK", "OK", "403", "403", "OK", "404"),   # ajuste del director
    "editar_datos_proyecto":    ("OK", "OK", "403", "403", "OK", "404"),
    "listar_documentos":        ("SA", "OK", "OK",  "403", "OK", "404"),
    "leer_documentos":          ("SA", "OK", "403", "403", "OK", "404"),   # ANA: solo protocolos (prueba aparte)
    "escribir_documentos":      ("SA", "OK", "403", "403", "OK", "404"),
    "enviar_a_firmas":          ("SA", "OK", "403", "403", "OK", "404"),
    "leer_ejecucion":           ("SA", "OK", "OK",  "403", "OK", "404"),
    "registrar_ejecucion":      ("SA", "OK", "OK",  "403", "OK", "404"),
    "borrar_ejecuciones":       ("SA", "OK", "403", "403", "OK", "404"),
    "leer_reporte_ejecuciones": ("SA", "OK", "OK",  "OK",  "OK", "404"),
    "exportar_proyecto":        ("SA", "OK", "403", "403", "OK", "404"),
    "emitir_tablero":           ("SA", "OK", "OK",  "403", "OK", "404"),   # tablero Excel: administrador y analista
    "confirmar_dictamen":       ("SA", "OK", "403", "403", "OK", "404"),   # confirmar el dictamen de un protocolo: solo administrador
    "ver_ficha":                ("OK", "OK", "OK",  "403", "OK", "404"),   # la ficha del sistema: el auditor no la ve
    "editar_ficha":             ("OK", "OK", "403", "403", "OK", "404"),   # el superadministrador si la edita (no trabaja en lo demas)
    "confirmar_estado_ficha":   ("SA", "OK", "403", "403", "OK", "404"),   # confirmar «vigente»: solo administrador
    "borrar_proyecto":          ("OK", "403", "403", "403", "403", "403"),
}
# accion: (SA, ADM, ANA, AUD, DEV, CLI / RARO)
_GLOBAL = {
    "listar_proyectos":    ("OK", "OK", "OK",  "OK",  "OK", "403"),
    "crear_proyecto":      ("OK", "OK", "403", "403", "OK", "403"),
    "gestionar_usuarios":  ("OK", "403", "403", "403", "403", "403"),
    "ver_auditoria":       ("OK", "OK", "403", "403", "OK", "403"),
    "configurar_sistema":  ("OK", "OK", "403", "403", "OK", "403"),
    "usar_ia":             ("SA", "OK", "403", "403", "OK", "403"),
    "usar_analitica":      ("SA", "OK", "403", "403", "OK", "403"),
    "usar_captura_movil":  ("SA", "OK", "OK",  "403", "OK", "403"),
    "usar_mapeo":          ("SA", "OK", "403", "403", "OK", "403"),
}
ACCIONES_PROYECTO_MATRIZ = frozenset(_PROYECTO)
ACCIONES_GLOBALES_MATRIZ = frozenset(_GLOBAL)

MATRIZ = {i: {} for i in IDENTIDADES + ("DEV",)}
for _a, (_sa, _adm, _ana, _aud, _dev, _otro) in _PROYECTO.items():
    MATRIZ["SA"][_a], MATRIZ["DEV"][_a] = _sa, _dev
    MATRIZ["ADM"][_a], MATRIZ["ANA"][_a], MATRIZ["AUD"][_a] = _adm, _ana, _aud
    for _i in ("ADM_NO", "ANA_NO", "AUD_NO", "CLI", "RARO"):
        MATRIZ[_i][_a] = _otro
    MATRIZ["ANON"][_a] = "401"
for _a, (_sa, _adm, _ana, _aud, _dev, _otro) in _GLOBAL.items():
    MATRIZ["SA"][_a], MATRIZ["DEV"][_a] = _sa, _dev
    MATRIZ["ADM"][_a] = MATRIZ["ADM_NO"][_a] = _adm
    MATRIZ["ANA"][_a] = MATRIZ["ANA_NO"][_a] = _ana
    MATRIZ["AUD"][_a] = MATRIZ["AUD_NO"][_a] = _aud
    MATRIZ["CLI"][_a] = MATRIZ["RARO"][_a] = _otro
    MATRIZ["ANON"][_a] = "401"


def esperado(fila, ident):
    tipo = fila["tipo"]
    if tipo == "publico":
        return "OK"
    # Los clientes ya no entran a SMART Validation: una sesion de cliente (preexistente) se trata como
    # sesion invalida en toda ruta que pide autenticacion -> 401, igual que ANON (ver test_cliente_sesion_cerrada.py).
    if ident == "CLI" and not (tipo == "metodo" and (fila["metodo"] == "OPTIONS" or "estado_fijo" in fila)):
        return "401"
    if tipo == "propio":
        return "401" if ident == "ANON" else "OK"
    if tipo == "metodo":
        if fila["metodo"] == "OPTIONS" or "estado_fijo" in fila:
            return "OK"
        return "401" if ident == "ANON" else "OK"
    if "esperado" in fila:
        return fila["esperado"][ident]
    return MATRIZ[ident][fila["accion"]]


# ═════════════════════════════ servidores y casos ═════════════════════════════

USUARIOS = {   # username -> (rol, superadmin)
    "sa_u": ("admin", True), "adm_a": ("admin", False), "adm_b": ("admin", False),
    "ana_a": ("analyst", False), "ana_b": ("analyst", False), "aud_a": ("auditor", False),
    "aud_b": ("auditor", False), "cli_a": ("client", False), "raro_a": ("rol_raro", False),
}
IDENT_USUARIO = {"SA": "sa_u", "ADM": "adm_a", "ADM_NO": "adm_b", "ANA": "ana_a", "ANA_NO": "ana_b",
                 "AUD": "aud_a", "AUD_NO": "aud_b", "CLI": "cli_a", "RARO": "raro_a"}
MIEMBROS = ("adm_a", "ana_a", "aud_a", "cli_a", "raro_a")


def _puerto_del_rango():
    """Puerto del rango que NADIE usa: ni escucha en 127.0.0.1 ni tiene tomado el comodin 0.0.0.0 (otros agentes
    levantan servidores con 0.0.0.0; en Windows un bind a 127.0.0.1 no lo detectaria)."""
    candidatos = list(RANGO_PUERTOS)
    random.shuffle(candidatos)
    for p in candidatos:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as c:
            c.settimeout(0.3)
            if c.connect_ex(("127.0.0.1", p)) == 0:
                continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                s.bind(("0.0.0.0", p))
            except OSError:
                continue
        return p
    raise RuntimeError("no hay puertos libres en 12600-12649")


def _levantar(tmp, **env):
    """Levanta server.py en un puerto libre del rango; reintenta si el proceso muere (puerto ganado por otro)."""
    original = _hs._free_port
    _hs._free_port = _puerto_del_rango
    try:
        for _ in range(6):
            srv = Srv(tmp, ANTHROPIC_API_KEY="", **env)
            time.sleep(0.6)
            if srv.proc.poll() is None:
                return srv
            srv.stop()
        raise RuntimeError("no se pudo levantar server.py en el rango 12600-12649")
    finally:
        _hs._free_port = original


class Entorno:
    def __init__(self, dev=False):
        self.dev = dev
        self.tmp = tempfile.mkdtemp(prefix="sv_matriz_")
        self.srv = _levantar(self.tmp, **({"ALLOW_NO_AUTH": "true"} if dev else {"AUTH_SECRET_KEY": SECRET}))
        self.db = self.srv.db_path
        self.n = 0
        for u, (rol, sa) in USUARIOS.items():     # el servidor ya creo el esquema; se siembra sin pasar por la API
            sembrar_usuario(self.db, u, rol, superadmin=sa)
        self._verificar_que_es_nuestro()

    def _verificar_que_es_nuestro(self):
        """Falla cerrado si en ese puerto contesta OTRO servidor (otra base): un proyecto sembrado aca tiene que verse."""
        self.n += 1
        P = f"proj_{1700000000 + self.n}_{uuid.uuid4().hex[:6]}"
        sembrar_proyecto(self.db, P, "Verif")
        estado, cont = enviar(self, "GET", f"/api/projects/{P}", None, self.cookie("SA") if not self.dev else None)
        assert estado == 200 and P.encode() in cont, f"el servidor del puerto {self.srv.port} no usa la base de prueba"

    def cerrar(self):
        self.srv.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def caso(self, creado_por=None, ejecutado_por="seed"):
        """Proyecto NUEVO por caso, con miembros adm_a/ana_a/aud_a/cli_a/raro_a y un usuario destino (analista)."""
        self.n += 1
        P = f"proj_{1800000000 + self.n}_{uuid.uuid4().hex[:6]}"
        sembrar_proyecto(self.db, P, "P" + P[-6:], creado_por=creado_por, ejecutado_por=ejecutado_por)
        for u in MIEMBROS:
            dar_acceso(self.db, u, P)
        dest = f"tgt_{self.n}_{uuid.uuid4().hex[:4]}"
        U = sembrar_usuario(self.db, dest, "analyst")
        dar_acceso(self.db, dest, P)
        return {"P": P, "C": f"{P}_TC-IQ-001_1", "T": "URS", "U": U, "N": f"{self.n}{uuid.uuid4().hex[:4]}",
                "dest": dest}

    def cookie(self, ident):
        if ident == "ANON" or self.dev:
            return {}
        return cookie_para(self.db, SECRET, IDENT_USUARIO[ident])

    def con(self):
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        return c


@pytest.fixture(scope="module")
def env():
    e = Entorno()
    yield e
    e.cerrar()


@pytest.fixture(scope="module")
def env_dev():
    e = Entorno(dev=True)
    yield e
    e.cerrar()


def _sustituir(valor, caso):
    if isinstance(valor, str):
        for k, v in (("{P}", caso["P"]), ("{C}", caso["C"]), ("{T}", caso["T"]), ("{U}", caso["U"]),
                     ("{N}", caso["N"])):
            valor = valor.replace(k, v)
        return valor
    if isinstance(valor, dict):
        return {_sustituir(k, caso): _sustituir(v, caso) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_sustituir(v, caso) for v in valor]
    return valor


def enviar(entorno, metodo, ruta, cuerpo=None, cookies=None, cabeceras=None):
    if metodo in ("TRACE", "CONNECT"):       # requests no los maneja bien: http.client directo
        c = http.client.HTTPConnection("127.0.0.1", entorno.srv.port, timeout=15)
        try:
            c.request(metodo, ruta)
            return c.getresponse().status, b""
        finally:
            c.close()
    h = dict(cabeceras or {})
    if cookies:
        h["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    kw = {"json": cuerpo} if cuerpo is not None else {}
    r = requests.request(metodo, entorno.srv.base + ruta, headers=h, allow_redirects=False, timeout=40, **kw)
    return r.status_code, r.content


def _reason(contenido):
    try:
        d = json.loads(contenido)
        return d.get("reason") if isinstance(d, dict) else None
    except Exception:
        return None


def _juzgar(estado, contenido, esp, ctx):
    reason = _reason(contenido)
    cuerpo = contenido[:300]
    if esp == "OK":
        assert estado != 401 and reason not in RECHAZOS, f"{ctx}: esperaba OK y vino {estado} {cuerpo!r}"
    elif esp == "401":
        assert estado == 401, f"{ctx}: esperaba 401 y vino {estado} {cuerpo!r}"
    elif esp == "404":
        assert (estado, reason) == (404, "sin_acceso"), f"{ctx}: esperaba 404 sin_acceso, vino {estado} {cuerpo!r}"
    elif esp == "403":
        assert (estado, reason) == (403, "sin_permiso"), f"{ctx}: esperaba 403 sin_permiso, vino {estado} {cuerpo!r}"
    elif esp == "SA":
        assert (estado, reason) == (403, "superadmin_sin_tareas"), \
            f"{ctx}: esperaba 403 superadmin_sin_tareas, vino {estado} {cuerpo!r}"
    else:
        raise AssertionError("esperado desconocido " + esp)


def _correr_caso(entorno, fila, ident):
    esp = esperado(fila, ident)
    caso = entorno.caso()
    ruta = _sustituir(fila["ruta"], caso)
    cuerpo = _sustituir(fila["cuerpo"], caso)
    ctx = f"{fila['metodo']} {ruta} como {ident}"
    if fila["tipo"] == "metodo" and "estado_fijo" in fila:
        estado, _ = enviar(entorno, fila["metodo"], ruta, cuerpo, entorno.cookie(ident))
        assert estado == fila["estado_fijo"], f"{ctx}: esperaba {fila['estado_fijo']} y vino {estado}"
        return
    estado, contenido = enviar(entorno, fila["metodo"], ruta, cuerpo, entorno.cookie(ident))
    if "estados_ok" in fila:
        assert estado in fila["estados_ok"], f"{ctx}: vino {estado}"
        return
    if fila.get("por_lote"):                                   # un id sin permiso se omite (null), no corta
        if ident in ("ANON", "CLI"):
            return _juzgar(estado, contenido, "401", ctx)
        assert estado == 200, f"{ctx}: esperaba 200 y vino {estado} {contenido[:200]!r}"
        d = json.loads(contenido)
        permitido = esp == "OK"
        if fila["por_lote"] == "results":
            assert (d["results"].get(caso["C"]) is not None) is permitido, f"{ctx}: results={d['results']!r}"
        else:
            assert (d.get("saved", 0) > 0) is permitido, f"{ctx}: saved={d.get('saved')!r}"
        return
    _juzgar(estado, contenido, esp, ctx)


_TIPOS_MATRIZ = ("accion", "publico", "propio", "metodo")


def _casos(con_dev):
    out = []
    for (metodo, clave), fila in RUTAS.items():
        if fila["tipo"] not in _TIPOS_MATRIZ:
            continue
        if con_dev:
            if "identidades" in fila:
                continue
            out.append(pytest.param(fila, id=f"{metodo}-{clave}"))
        else:
            for ident in fila.get("identidades", IDENTIDADES):
                out.append(pytest.param(fila, ident, id=f"{metodo}-{clave}-{ident}"))
    return out


@pytest.mark.parametrize("fila,ident", _casos(False))
def test_matriz(env, fila, ident):
    _correr_caso(env, fila, ident)


@pytest.mark.parametrize("fila", _casos(True))
def test_matriz_dev(env_dev, fila):
    estado_esp = "OK" if "esperado" in fila else (
        esperado(fila, "ADM") if fila["tipo"] != "accion" else MATRIZ["DEV"][fila["accion"]])
    caso = env_dev.caso()
    ruta, cuerpo = _sustituir(fila["ruta"], caso), _sustituir(fila["cuerpo"], caso)
    ctx = f"{fila['metodo']} {ruta} como DEV"
    estado, contenido = enviar(env_dev, fila["metodo"], ruta, cuerpo)
    if "estado_fijo" in fila:
        assert estado == fila["estado_fijo"], f"{ctx}: vino {estado}"
    elif "estados_ok" in fila:
        assert estado in fila["estados_ok"], f"{ctx}: vino {estado}"
    elif fila.get("por_lote"):
        assert estado == 200, f"{ctx}: vino {estado}"
        d = json.loads(contenido)
        if fila["por_lote"] == "results":
            assert d["results"].get(caso["C"]) is not None, ctx
        else:
            assert d.get("saved", 0) > 0, ctx
    else:
        _juzgar(estado, contenido, estado_esp, ctx)


# ═════════════════════════════ consistencia con server.py ═════════════════════════════


def test_toda_ruta_del_servidor_tiene_fila():
    en_server = extraer_rutas(SERVER_PY)
    en_tabla = set(RUTAS)
    sin_fila = sorted(en_server - en_tabla)
    sin_ruta = sorted(en_tabla - en_server)
    assert not sin_fila and not sin_ruta, (
        "rutas sin fila en RUTAS: %s | filas sin ruta en server.py : %s" % (sin_fila, sin_ruta))


def test_toda_accion_de_la_tabla_existe_en_el_servidor():
    import server
    del_servidor = set(getattr(server, "ACCIONES_PROYECTO", ())) | set(getattr(server, "ACCIONES_GLOBALES", ()))
    de_la_tabla = {f["accion"] for f in RUTAS.values() if f["accion"]} | set(MATRIZ["SA"])
    assert de_la_tabla == del_servidor, (
        "solo en la tabla: %s | solo en server.py: %s" % (sorted(de_la_tabla - del_servidor),
                                                          sorted(del_servidor - de_la_tabla)))


# ═════════════════════════════ pruebas puntuales ═════════════════════════════


def _get(entorno, ident, ruta, caso=None):
    return enviar(entorno, "GET", ruta, None, entorno.cookie(ident))


def test_analista_lee_protocolos_y_nada_mas(env):
    c = env.caso()
    P = c["P"]
    e, b = _get(env, "ANA", f"/api/projects/{P}/documents/PIQ")
    _juzgar(e, b, "OK", "ANA lee PIQ")
    e, b = _get(env, "ANA", f"/api/projects/{P}/documents/URS")
    _juzgar(e, b, "403", "ANA lee URS")
    e, b = _get(env, "ANA", f"/api/projects/{P}/documents")
    assert e == 200, (e, b[:200])
    d = json.loads(b)
    lista = d.get("documents", d) if isinstance(d, dict) else d
    tipos = {x.get("doc_type") or x.get("docType") for x in lista}
    assert tipos and tipos <= set(PROTOCOLOS), tipos
    e, b = enviar(env, "PUT", f"/api/projects/{P}/documents/PIQ", {}, env.cookie("ANA"))
    _juzgar(e, b, "403", "ANA escribe PIQ")


def test_ajeno_e_inexistente_son_indistinguibles(env):
    c = env.caso()
    for sufijo in ("", "/documents/URS", "/executions", "/execution-report"):
        real = _get(env, "ADM_NO", f"/api/projects/{c['P']}{sufijo}")
        falso = _get(env, "ADM_NO", f"/api/projects/no-existe-123{sufijo}")
        assert real == falso, f"{sufijo or '/'}: ajeno={real!r} inexistente={falso!r}"


def test_token_con_clave_dev_inyectada_no_es_dev(env):
    c = env.caso()
    ck = cookie_falsificada_dev(env.db, SECRET, "ana_b")      # ana_b NO es miembro
    e, b = enviar(env, "GET", f"/api/projects/{c['P']}", None, ck)
    _juzgar(e, b, "404", "token con __dev")


def test_bridge_sin_clave_401(env):
    c = env.caso()
    e, b = enviar(env, "POST", f"/api/bridge/projects/{c['P']}/documents/URS/validate-and-push", {})
    assert e == 401, (e, b[:200])


def _textos(obj):
    return json.dumps(obj, ensure_ascii=False)


def _filas_con(obj, clave):
    if isinstance(obj, dict):
        if clave in obj:
            yield obj
        for v in obj.values():
            yield from _filas_con(v, clave)
    elif isinstance(obj, list):
        for v in obj:
            yield from _filas_con(v, clave)


def test_superadmin_no_figura_en_listas(env):
    c = env.caso(creado_por="sa_u", ejecutado_por="sa_u")
    P = c["P"]
    con = env.con()
    try:
        ahora = time.time()
        for usuario, accion in (("sa_u", "crear_proyecto"), ("adm_a", "editar_proyecto")):
            con.execute("INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) "
                        "VALUES (?,?,?,?,?,?,?)", (P, None, usuario, accion, "detalle", "203.0.113.7", ahora))
        con.commit()
    finally:
        con.close()
    for nombre, ruta in (("lista", "/api/projects"), ("proyecto", f"/api/projects/{P}"),
                         ("miembros", f"/api/projects/{P}/members")):
        e, b = _get(env, "ADM", ruta)
        assert e == 200, f"{nombre}: {e} {b[:200]!r}"
        assert b"sa_u" not in b and "Superadministraci".encode() not in b, f"{nombre} menciona al superadministrador"
    e, b = _get(env, "ADM", f"/api/projects/{P}/executions")
    assert e == 200, (e, b[:200])
    filas = [f for f in _filas_con(json.loads(b), "executed_by")]
    assert filas and all(f["executed_by"] is None for f in filas), filas
    # auditoria: el administrador no ve eventos del superadministrador (ni enmascarados); el SA si
    e, b = _get(env, "ADM", "/admin/audit-events")
    assert e == 200, (e, b[:200])
    assert b"sa_u" not in b and "Superadministraci".encode() not in b, "ADM ve eventos del superadministrador"
    assert b"adm_a" in b, "ADM debe ver los eventos de sus proyectos"
    e, b = _get(env, "ADM", "/admin/audit-events?usuario=sa_u")
    assert e == 200 and not list(_filas_con(json.loads(b), "username")), (e, b[:300])
    e, b = _get(env, "ADM", "/admin/audit-events/export")
    assert e == 200 and b"sa_u" not in b and "Superadministraci".encode() not in b, "export de ADM revela al SA"
    e, b = _get(env, "SA", "/admin/audit-events?usuario=sa_u")
    assert e == 200, (e, b[:200])
    assert any(f["username"] == "sa_u" for f in _filas_con(json.loads(b), "username")), \
        "el superadministrador debe ver sus propios eventos"


def test_nombre_visible_sale_de_la_base(env):
    ck = cookie_para(env.db, SECRET, "adm_a", display="Nombre Falso Del Token")
    e, b = enviar(env, "GET", "/auth/session", None, ck)
    assert e == 200, (e, b[:200])
    assert b"Nombre Falso Del Token" not in b, "el nombre visible vino del token"
    assert b"Nombre adm_a" in b, b[:300]


def test_admin_solo_asigna_analistas_y_auditores(env):
    c = env.caso()
    P = c["P"]
    destinos = {
        "admin": sembrar_usuario(env.db, f"dest_adm_{c['N']}", "admin"),
        "client": sembrar_usuario(env.db, f"dest_cli_{c['N']}", "client"),
        "superadmin": None,
        "analyst": sembrar_usuario(env.db, f"dest_ana_{c['N']}", "analyst"),
        "auditor": sembrar_usuario(env.db, f"dest_aud_{c['N']}", "auditor"),
    }
    con = env.con()
    try:
        destinos["superadmin"] = con.execute("SELECT id FROM users WHERE username='sa_u'").fetchone()["id"]
    finally:
        con.close()
    for rol, uid in destinos.items():
        permitido = rol in ("analyst", "auditor")
        for metodo, ruta, cuerpo in (("POST", f"/admin/users/{uid}/access", {"project_id": P}),
                                     ("DELETE", f"/admin/users/{uid}/access/{P}", None)):
            e, b = enviar(env, metodo, ruta, cuerpo, env.cookie("ADM"))
            _juzgar(e, b, "OK" if permitido else "403", f"ADM {metodo} acceso hacia {rol}")


# ═════════════════════════════ el extractor ═════════════════════════════

_SINTETICO_BASE = '''
import re
_RE_X = re.compile("^/x$")
class SyncHandler:
    def do_GET(self):
        path = urlparse(self.path).path
        PREFIJOS = ("/a/", "/b/")
%s
        t = path[1:]
        if self._csrf_blocked(path):
            return
'''


def _sintetico(tmp_path, cuerpo):
    f = tmp_path / "server_sintetico.py"
    lineas = "\n".join("        " + ln for ln in cuerpo.strip().splitlines())
    f.write_text(_SINTETICO_BASE % lineas, encoding="utf-8")
    return f


def test_extractor_reconoce_todas_las_formas(tmp_path):
    f = _sintetico(tmp_path, '''
if path == "/ok": pass
if path in ("/u", "/v"): pass
if path.startswith("/s/"): pass
if path.endswith(".html"): pass
if _RE_X.match(path): pass
if any(path.startswith(p) for p in PREFIJOS): pass
''')
    assert extraer_rutas(f) == {("GET", "*"), ("GET", "==/ok"), ("GET", "in:/u|/v"), ("GET", "sw:/s/"),
                                ("GET", "ew:.html"), ("GET", "re:_RE_X"), ("GET", "sw:/a/"), ("GET", "sw:/b/")}


def test_extractor_falla_ante_forma_desconocida(tmp_path):
    f = _sintetico(tmp_path, 'if path.lower() == "/x": pass')
    with pytest.raises(ValueError, match=r"linea \d+"):
        extraer_rutas(f)
    for forma in ('if "/x" in path: pass', 'if path != "/x": pass', 'if len(path) > 3: pass',
                  'if path in RUTAS_QUE_NO_SE_RESUELVEN: pass'):
        with pytest.raises(ValueError, match=r"linea \d+"):
            extraer_rutas(_sintetico(tmp_path, forma))
