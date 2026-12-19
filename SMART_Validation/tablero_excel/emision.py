"""Emision del tablero: arma el modelo y el libro, lo protege, calcula la huella y deja los datos para la auditoria.

`emitir(entrada)` devuelve una `Emision` con los bytes del .xlsx. El servidor es quien registra la auditoria
(`detalle_auditoria`) ANTES de entregar el archivo: si el registro falla, no se entrega (falla cerrada).
La contrasena de proteccion se genera dentro de `emitir`, se usa y se descarta: no sale de esta funcion.
"""
import hashlib
import io
import re
import secrets
import time
from datetime import datetime

from . import libro, modelo, proteccion

ACCION_AUDITORIA = "tablero_excel_emitido"
DOC_TYPE_AUDITORIA = "TABLERO"
MAX_BYTES = 40 * 1024 * 1024         # tope del archivo final
LIMITE_SEGUNDOS = 90                 # tope de tiempo de armado
ORG_DRP = "DRP Assurance"
RE_SHA = re.compile(r"^[0-9a-f]{64}$")
RE_EMISION = re.compile(r"^EMI-[0-9]{8}-[0-9A-F]{8}$")
MIME_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class EmisionError(RuntimeError):
    """El libro no se pudo armar dentro de los limites (tiempo o tamano)."""

    def __init__(self, codigo, mensaje):
        super().__init__(mensaje)
        self.codigo = codigo


class Emision:
    def __init__(self, datos, sha256, emision_id, preliminar, motivo, conteos, nombre_archivo, segundos):
        self.datos, self.sha256, self.emision_id = datos, sha256, emision_id
        self.preliminar, self.motivo, self.conteos = preliminar, motivo, conteos
        self.nombre_archivo, self.segundos = nombre_archivo, segundos


def _dia_ar(ahora):
    """AAAAMMDD en hora de Argentina (UTC-3), la misma que muestra el libro."""
    return datetime.fromtimestamp(ahora, modelo.TZ_AR).strftime("%Y%m%d")


def _id_emision(ahora):
    dia = _dia_ar(ahora)
    return f"EMI-{dia}-{secrets.token_hex(4).upper()}"


def _nombre_archivo(m, ahora):
    base = re.sub(r"[^A-Za-z0-9_-]+", "-", m.meta["codigo"] or m.meta["nombre"] or "proyecto").strip("-")[:40] or "proyecto"
    return f"Tablero-trazabilidad-{base}-{_dia_ar(ahora)}.xlsx"


def organizacion(meta):
    """Nombre que va en el encabezado y en las propiedades. Marca blanca: el nombre de marca del proyecto (o nada);
    nunca la marca DRP."""
    if meta.get("marca_blanca"):
        return meta.get("marca_blanca_nombre") or ""
    return ORG_DRP


def emitir(entrada, *, limite_s=LIMITE_SEGUNDOS, max_bytes=MAX_BYTES, plazo=None):
    """`plazo`: instante limite (time.monotonic) compartido con la carga; sin el, corre desde ahora `limite_s`."""
    inicio = time.monotonic()
    limite = plazo if plazo is not None else inicio + limite_s

    def _vencido():
        if time.monotonic() > limite:
            raise EmisionError("tiempo_agotado", "El armado del tablero superó el tiempo máximo.")
    ahora = entrada.get("ahora") if isinstance(entrada, dict) and isinstance(entrada.get("ahora"), (int, float)) else time.time()
    entrada = {**(entrada if isinstance(entrada, dict) else {}), "ahora": ahora}
    _vencido()
    m = modelo.armar_modelo(entrada)
    _vencido()
    emision_id = _id_emision(ahora)
    try:
        wb = libro.construir_libro(m, emision_id, organizacion(m.meta), limite=limite)
    except libro.PlazoVencido:
        raise EmisionError("tiempo_agotado", "El armado del tablero superó el tiempo máximo.")
    clave = proteccion.generar_clave()
    _vencido()
    proteccion.proteger(wb, clave)
    del clave                                   # nadie la conoce: no se guarda, no se muestra, no se registra
    _vencido()
    buf = io.BytesIO()
    wb.save(buf)
    _vencido()
    datos = buf.getvalue()
    if len(datos) > max_bytes:
        raise EmisionError("demasiado_grande", "El tablero resultó demasiado grande.")
    k = m.kpis
    conteos = {"requisitos": k["requisitos"], "riesgos": k["riesgos"], "casos": k["casos"], "evidencias": k["evidencias"],
               "desvios": k["desvios"], "huecos": k["huecos"], "observaciones": len(m.observaciones)}
    return Emision(datos, hashlib.sha256(datos).hexdigest(), emision_id, m.preliminar, m.motivo_preliminar, conteos,
                   _nombre_archivo(m, ahora), time.monotonic() - inicio)


def detalle_auditoria(e):
    """Texto del evento de auditoria (codigos y conteos, nada de texto libre del proyecto). Cabe en 500 caracteres."""
    c = e.conteos
    return (f"Tablero {e.emision_id} {'PRELIMINAR' if e.preliminar else 'DEFINITIVO'}: {c['requisitos']} requisitos, "
            f"{c['riesgos']} riesgos, {c['casos']} casos, {c['evidencias']} evidencias, {c['desvios']} desvios, {c['huecos']} huecos, "
            f"{len(e.datos)} bytes, SHA-256 {e.sha256}")


def buscar_emision(db, proj_id, sha256=None, emision=None):
    """Emisiones registradas del proyecto que coinciden con la huella o con el identificador (solo uno de los dos).
    Devuelve una lista de {emision, preliminar, cuando, quien}. Consulta parametrizada; la entrada ya viene validada."""
    if sha256 is not None:
        if not isinstance(sha256, str) or not RE_SHA.match(sha256):
            raise ValueError("huella invalida")
        patron = f"%SHA-256 {sha256}%"
    elif emision is not None:
        if not isinstance(emision, str) or not RE_EMISION.match(emision):
            raise ValueError("identificador invalido")
        patron = f"Tablero {emision} %"
    else:
        raise ValueError("falta huella o identificador")
    filas = db.execute(
        "SELECT username, detail, created_at FROM audit_events WHERE project_id=? AND action=? AND detail LIKE ? "
        "ORDER BY id DESC LIMIT 20", (proj_id, ACCION_AUDITORIA, patron)).fetchall()
    out = []
    for f in filas:
        det = f["detail"] or ""
        mm = re.match(r"Tablero (EMI-[0-9]{8}-[0-9A-F]{8}) (PRELIMINAR|DEFINITIVO)", det)
        hh = re.search(r"SHA-256 ([0-9a-f]{64})", det)
        out.append({"emision": mm.group(1) if mm else None, "preliminar": (mm.group(2) == "PRELIMINAR") if mm else None,
                    "sha256": hh.group(1) if hh else None, "cuando": f["created_at"], "quien": f["username"]})
    return out
