"""Rutas del tablero (logica del manejador HTTP). server.py solo las despacha.

  GET /api/projects/{id}/tablero-excel            descarga el libro (permiso emitir_tablero: administrador y analista del proyecto)
  GET /api/projects/{id}/tablero-excel/verificar  ?sha256=<64 hex> | ?emision=EMI-AAAAMMDD-XXXXXXXX

Decision sobre el cierre de la validacion: SE PERMITE emitir antes de que el informe final este aprobado, y el libro
sale con «PRELIMINAR — validacion no cerrada» en grande (portada, cada hoja, encabezado y pie). Sirve para preparar
auditorias; el definitivo (sin la marca) solo sale cuando el VSR figura aprobado y sellado en Omega. Sin conexion con
Omega la validacion se trata como no cerrada (falla cerrada).

Seguridad: permiso y pertenencia al proyecto los decide `_exigir` ANTES de leer nada; la emision se registra en la
auditoria ANTES de entregar el archivo (si el registro falla, no se entrega); la contrasena de proteccion no existe
fuera de `emision.emitir`.
"""
import re
import threading
import time
import urllib.parse

from . import carga, emision

_CONCURRENTES = threading.BoundedSemaphore(2)      # el armado usa CPU: no mas de dos a la vez
ACCION = "emitir_tablero"


def _json(h, estado, cuerpo, extra=None):
    return h._send_json(estado, cuerpo)


def _entre_sitios(h):
    """True si el navegador declara que el pedido viene de OTRO sitio (la descarga registra una emision y gasta CPU:
    no debe dispararse desde una pagina ajena). Sin la cabecera (herramientas, pruebas) se deja pasar."""
    try:
        return (h.headers.get("Sec-Fetch-Site") or "same-origin").lower() not in ("same-origin", "same-site", "none")
    except Exception:
        return False


def descargar(h, db, proj_id, user, A):
    if not h._exigir(db, user, ACCION, proj_id):
        return
    if _entre_sitios(h):
        return _json(h, 403, {"ok": False, "error": "Pedido de otro sitio rechazado."})
    if not db.execute("SELECT 1 FROM projects WHERE id=?", (proj_id,)).fetchone():
        return _json(h, 404, {"ok": False, "error": "Proyecto no encontrado"})
    if not _CONCURRENTES.acquire(blocking=False):
        return _json(h, 503, {"ok": False, "reason": "ocupado", "error": "Se están armando otros tableros. Probá de nuevo en un momento."})
    try:
        try:
            plazo = time.monotonic() + emision.LIMITE_SEGUNDOS      # un solo reloj para carga, modelo, libro y guardado
            entrada = carga.cargar_entrada(db, proj_id, user, A, plazo=plazo)
            if entrada is None:
                return _json(h, 404, {"ok": False, "error": "Proyecto no encontrado"})
            em = emision.emitir(entrada, plazo=plazo)
        except emision.EmisionError as e:
            estado = {"tiempo_agotado": 504, "demasiado_grande": 413, "snapshot_demasiado_grande": 413,
                      "snapshot_ilegible": 422}.get(e.codigo, 500)
            texto = {"tiempo_agotado": "El tablero tardó demasiado en armarse.",
                     "demasiado_grande": "El tablero resultó demasiado grande para emitirse.",
                     "snapshot_demasiado_grande": "El proyecto guardado en Alfa es demasiado grande para armar el tablero. No se generó el libro.",
                     "snapshot_ilegible": "El proyecto guardado en Alfa no se pudo leer. No se generó el libro."}.get(e.codigo, "No se pudo armar el tablero.")
            return _json(h, estado, {"ok": False, "reason": e.codigo, "error": texto})
        except Exception as e:                       # nunca traceback ni texto del proyecto al cliente ni al registro
            A["log"](f"[tablero] no se pudo armar: {type(e).__name__}")
            return _json(h, 500, {"ok": False, "error": "No se pudo armar el tablero."})
    finally:
        _CONCURRENTES.release()
    # La auditoria va ANTES de entregar: un archivo sin huella registrada no sale.
    registrado = A["auditar"](db, user, emision.ACCION_AUDITORIA, proj_id, emision.DOC_TYPE_AUDITORIA, emision.detalle_auditoria(em), A["ip"](h))
    try:
        db.commit()
    except Exception:
        registrado = False
    if not registrado:
        return _json(h, 500, {"ok": False, "error": "No se pudo registrar la emisión del tablero. No se entrega el archivo."})
    h.send_response(200)
    A["sec_headers"](h)
    h.send_header("Content-Type", emision.MIME_XLSX)
    h.send_header("Content-Disposition", f'attachment; filename="{em.nombre_archivo}"')
    h.send_header("Content-Length", str(len(em.datos)))
    h.send_header("Cache-Control", "no-store")
    h.send_header("Pragma", "no-cache")
    h.send_header("X-Tablero-Emision", em.emision_id)
    h.send_header("X-Tablero-Sha256", em.sha256)
    h.send_header("X-Tablero-Preliminar", "1" if em.preliminar else "0")
    h.send_header("Access-Control-Expose-Headers", "Content-Disposition, X-Tablero-Emision, X-Tablero-Sha256, X-Tablero-Preliminar")
    h.end_headers()
    h.wfile.write(em.datos)


def verificar(h, db, proj_id, user, A):
    if not h._exigir(db, user, ACCION, proj_id):
        return
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(h.path).query)
    sha = (qs.get("sha256") or [None])[0]
    emi = (qs.get("emision") or [None])[0]
    if (sha is None) == (emi is None):
        return _json(h, 400, {"ok": False, "error": "Indicá la huella (sha256) o el identificador de emisión, uno solo."})
    sha = sha.strip().lower() if isinstance(sha, str) else None
    emi = emi.strip().upper() if isinstance(emi, str) else None
    if sha is not None and not emision.RE_SHA.match(sha):
        return _json(h, 400, {"ok": False, "error": "La huella debe tener 64 caracteres hexadecimales."})
    if emi is not None and not emision.RE_EMISION.match(emi):
        return _json(h, 400, {"ok": False, "error": "El identificador de emisión no tiene el formato esperado."})
    encontradas = emision.buscar_emision(db, proj_id, sha256=sha, emision=emi)
    nombres_sa = A["nombres_sa"](db)
    for e in encontradas:
        e["quien"] = A["enmascarar"](e["quien"], user, nombres_sa)
    return _json(h, 200, {"ok": True, "coincide": bool(encontradas), "emisiones": encontradas,
                          "nota": ("La huella figura entre las emisiones registradas de este proyecto." if encontradas
                                   else "No figura en las emisiones registradas de este proyecto: el archivo fue modificado, es de otro proyecto o no salió de Alfa.")})
