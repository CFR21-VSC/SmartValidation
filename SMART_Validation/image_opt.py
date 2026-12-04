"""
Optimización SIN PÉRDIDA de imágenes de evidencia (PNG) y huellas para integridad.

Las capturas llegan del navegador con una compresión PNG floja (canvas.toDataURL). Se reencodean con
la compresión máxima y SOLO se acepta el resultado si los píxeles son idénticos (se compara el
contenido decodificado) y si pesa menos. Si además un WebP SIN PÉRDIDA (lossless) reproduce los mismos
píxeles y pesa menos del 90 % del PNG, se guarda ese (las capturas de pantalla bajan ~70 %). Nunca se usa
JPEG ni WebP con pérdida: no es admisible como evidencia GxP. Los PDF (pdfMake) solo leen PNG/JPEG: el
cliente reconvierte el WebP a PNG (idéntico) al exportar, y el ZIP del servidor entrega PNG.

Se devuelve la huella SHA-256 de lo recibido (orig_sha256) y de lo guardado (sha256), para poder
demostrar que lo guardado equivale a lo subido. Si Pillow no está disponible, la imagen se guarda tal cual.
"""
import base64
import hashlib
import io
import os
import threading
import time

import evidence_store

try:  # Pillow es opcional: sin él solo se calculan las huellas
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = 50_000_000      # tope anti "bomba de descompresión"
    _PIL = True
except Exception:  # pragma: no cover
    Image = None
    _PIL = False

MIN_GANANCIA = 0.97   # solo se reemplaza si el PNG nuevo pesa menos del 97 % del original
MIN_GANANCIA_WEBP = 0.90  # el WebP sin pérdida solo se usa si pesa menos del 90 % del PNG recibido
MAX_LADO_WEBP = 16383     # límite del formato WebP


def _rgba_bytes(im):
    return im.convert("RGBA").tobytes()


def _webp_sin_perdida(im, raw_len):
    """Bytes de un WebP lossless con píxeles idénticos al de `im`, o None si no conviene/no es verificable."""
    if im.size[0] > MAX_LADO_WEBP or im.size[1] > MAX_LADO_WEBP:
        return None
    buf = io.BytesIO()
    im.convert("RGBA" if ("A" in im.getbands() or im.mode in ("P", "LA", "PA")) else "RGB").save(
        buf, "WEBP", lossless=True, quality=100, method=4, exact=True)
    nuevo = buf.getvalue()
    if len(nuevo) >= raw_len * MIN_GANANCIA_WEBP:
        return None
    chequeo = Image.open(io.BytesIO(nuevo))
    chequeo.load()
    if chequeo.size != im.size or _rgba_bytes(chequeo) != _rgba_bytes(im):
        return None
    return nuevo


def _split(data_uri):
    if not isinstance(data_uri, str) or not data_uri.startswith("data:") or "," not in data_uri:
        return None, None
    head, b64 = data_uri.split(",", 1)
    if ";base64" not in head:
        return None, None
    mime = head[5:].split(";")[0].strip().lower()
    try:
        return mime, base64.b64decode(b64 + "=" * (-len(b64) % 4), validate=False)
    except Exception:
        return None, None


def sha256_data_uri(data_uri):
    """SHA-256 (hex) de los bytes de la imagen de un data URI, o de todo el texto si no se puede decodificar."""
    _mime, raw = _split(data_uri)
    return hashlib.sha256(raw if raw is not None else str(data_uri).encode("utf-8")).hexdigest()


def optimizar_data_uri(data_uri):
    """Devuelve (data_uri_a_guardar, info). info: orig_sha256, sha256, orig_bytes, bytes, optimizado."""
    mime, raw = _split(data_uri)
    if raw is None:
        h = hashlib.sha256(str(data_uri).encode("utf-8")).hexdigest()
        return data_uri, {"orig_sha256": h, "sha256": h, "orig_bytes": len(str(data_uri)), "bytes": len(str(data_uri)), "optimizado": False}
    h0 = hashlib.sha256(raw).hexdigest()
    info = {"orig_sha256": h0, "sha256": h0, "orig_bytes": len(raw), "bytes": len(raw), "optimizado": False}
    if not _PIL or mime != "image/png":
        return data_uri, info
    try:
        im = Image.open(io.BytesIO(raw))
        im.load()
        web = _webp_sin_perdida(im, len(raw))
        if web is not None:
            info.update(sha256=hashlib.sha256(web).hexdigest(), bytes=len(web), optimizado=True, formato="webp")
            return "data:image/webp;base64," + base64.b64encode(web).decode("ascii"), info
        buf = io.BytesIO()
        im.save(buf, "PNG", optimize=True, compress_level=9)
        nuevo = buf.getvalue()
        if len(nuevo) >= len(raw) * MIN_GANANCIA:
            return data_uri, info
        chequeo = Image.open(io.BytesIO(nuevo))
        chequeo.load()
        if chequeo.mode != im.mode or chequeo.size != im.size or chequeo.tobytes() != im.tobytes():
            return data_uri, info                      # los píxeles no coinciden: se conserva el original
        info.update(sha256=hashlib.sha256(nuevo).hexdigest(), bytes=len(nuevo), optimizado=True)
        return "data:image/png;base64," + base64.b64encode(nuevo).decode("ascii"), info
    except Exception:
        return data_uri, info


def a_png_bytes(data_uri):
    """Bytes PNG de una imagen guardada (WebP sin pérdida -> PNG con los mismos píxeles). None si no se puede."""
    mime, raw = _split(data_uri)
    if raw is None:
        return None
    if mime == "image/png":
        return raw
    if not _PIL:
        return None
    try:
        im = Image.open(io.BytesIO(raw))
        im.load()
        buf = io.BytesIO()
        im.save(buf, "PNG", optimize=False, compress_level=6)
        return buf.getvalue()
    except Exception:
        return None


# ── Compresion unica, SIN perdida, en el servidor (paso 1.6/compresion) ──────────────────────────────────────────
# El navegador sube la captura tal cual; el servidor verifica la huella de lo recibido y comprime UNA vez, con el mejor
# metodo sin perdida disponible (WebP lossless de esfuerzo maximo). Solo se acepta el resultado si los pixeles decodifican
# IDENTICOS al original y si pesa menos; si no, se guardan los bytes recibidos. Falla siempre hacia "guardar sin comprimir":
# la imagen nunca se pierde. Limites para que no se pueda usar para tumbar el servidor: pixeles, tiempo y concurrencia.
MIN_BYTES = 2048              # un PNG mas chico que esto se guarda tal cual (no vale la pena)
MAX_PIXELES = 12_000_000      # mas que esto no se decodifica (memoria: varias copias de 4 bytes por pixel); se guarda tal cual
MAX_BYTES_ENTRADA = 16 * 1024 * 1024
LIMITE_SEGUNDOS = 20.0        # tiempo maximo que espera el pedido por la compresion; si se pasa, se guarda tal cual
ESPERA_PUERTA = 2.0           # cuanto espera un turno si ya hay otras comprimiendo
MAX_CONCURRENTES = 1               # una a la vez: cada compresion tiene varias copias de la imagen en memoria
GANANCIA_MINIMA = 0.97        # lo comprimido debe pesar menos del 97 % de lo recibido
_PUERTA = threading.BoundedSemaphore(MAX_CONCURRENTES)
_aviso_sin_pillow_dado = False


def _tipo_firma(raw):
    return evidence_store.tipo_por_firma(raw) or "application/octet-stream"


def _mismos_pixeles(a, b):
    """True si las dos imagenes (PIL) tienen el mismo tamano y los mismos valores RGBA, pixel a pixel."""
    return a.size == b.size and a.convert("RGBA").tobytes() == b.convert("RGBA").tobytes()


def _metodo_webp(pixeles):
    """Esfuerzo del codificador WebP sin perdida. Medido: el metodo 6 (el maximo) pesa lo mismo que el 5 en capturas y
    fotos, pero tarda de 20 a 50 veces mas; por eso el tope razonable es 5 (4 para imagenes enormes)."""
    return 5 if pixeles <= 8_000_000 else 4


def _comprimir(raw, limite_t):
    """Devuelve (bytes, motivo): bytes comprimidos y verificados, o (None, motivo) si hay que guardar el original.
    Candidatos: WebP sin perdida y el mismo PNG con la compresion mas fuerte de zlib; gana el mas chico (el PNG si queda
    a menos de 5 % del WebP, porque no necesita conversion para los PDF)."""
    if Image is None:
        return None, "sin_pillow"
    try:
        im = Image.open(io.BytesIO(raw))
        if im.format != "PNG":
            return None, "no_es_png"
        w, h = im.size
        if w * h > MAX_PIXELES:
            return None, "demasiados_pixeles"
        if w > MAX_LADO_WEBP or h > MAX_LADO_WEBP:
            return None, "lado_grande"
        if getattr(im, "n_frames", 1) > 1:
            return None, "animada"
        if im.mode not in ("1", "L", "LA", "P", "RGB", "RGBA"):
            return None, "modo_no_admitido"        # 16 bits y otros: no se tocan
        if "gamma" in im.info or "chromaticity" in im.info:
            return None, "color_con_metadatos"
        im.load()
        con_alfa = "A" in im.getbands() or "transparency" in im.info
        base = im.convert("RGBA" if con_alfa else "RGB")
        icc = {"icc_profile": im.info["icc_profile"]} if im.info.get("icc_profile") else {}
        candidatos = []                               # (bytes, es_png)
        buf = io.BytesIO()
        base.save(buf, "WEBP", lossless=True, quality=100, method=_metodo_webp(w * h), exact=True, **icc)
        candidatos.append((buf.getvalue(), False))
        if time.perf_counter() < limite_t:
            b2 = io.BytesIO()
            base.save(b2, "PNG", optimize=True, compress_level=9, **icc)
            candidatos.append((b2.getvalue(), True))
        if time.perf_counter() > limite_t:
            return None, "tiempo"
        web, png = candidatos[0][0], (candidatos[1][0] if len(candidatos) > 1 else None)
        elegido = png if png is not None and len(png) <= len(web) * 1.05 else web
        if len(elegido) >= len(raw) * GANANCIA_MINIMA:
            return None, "no_mas_chica"
        chequeo = Image.open(io.BytesIO(elegido))
        chequeo.load()
        if not _mismos_pixeles(im, chequeo):
            return None, "verificacion"
        return elegido, ""
    except Exception as exc:                      # imagen rota, truncada, bomba, etc.: se guarda tal cual
        return None, "ilegible:" + type(exc).__name__


def comprimir_sin_perdida(raw):
    """Comprime UNA vez, sin perdida, los bytes de una captura. Siempre devuelve un dict
    {bytes, mime, comprimida, motivo, recibido_bytes, ms}: si no se pudo o no conviene, `bytes` son los recibidos."""
    global _aviso_sin_pillow_dado
    t0 = time.perf_counter()
    mime_in = _tipo_firma(raw)

    def tal_cual(motivo):
        return {"bytes": raw, "mime": mime_in, "comprimida": False, "motivo": motivo, "recibido_bytes": len(raw),
                "ms": round((time.perf_counter() - t0) * 1000, 1)}
    if os.environ.get("EVIDENCE_COMPRESS", "1").strip().lower() in ("0", "false", "no", "off"):
        return tal_cual("apagada")
    if mime_in != "image/png":
        return tal_cual("no_es_png")                 # JPEG y WebP ya vienen comprimidos: se guardan tal cual
    if len(raw) < MIN_BYTES:
        return tal_cual("chica")
    if len(raw) > MAX_BYTES_ENTRADA:
        return tal_cual("grande")
    if not _PIL:
        if not _aviso_sin_pillow_dado:
            _aviso_sin_pillow_dado = True
            print("[Evidence] Aviso: Pillow no esta disponible; las capturas se guardan sin comprimir.")
        return tal_cual("sin_pillow")
    if not _PUERTA.acquire(timeout=ESPERA_PUERTA):
        return tal_cual("ocupado")                   # ya hay otras comprimiendo: esta se guarda tal cual
    resultado = {}

    def tarea():
        try:
            resultado["r"] = _comprimir(raw, time.perf_counter() + LIMITE_SEGUNDOS)
        except Exception as exc:  # pragma: no cover
            resultado["r"] = (None, "ilegible:" + type(exc).__name__)
        finally:
            _PUERTA.release()                        # la puerta se suelta cuando la tarea termina de verdad
    t = threading.Thread(target=tarea, daemon=True)
    t.start()
    t.join(LIMITE_SEGUNDOS)
    if t.is_alive() or "r" not in resultado:
        return tal_cual("tiempo")
    comprimidos, motivo = resultado["r"]
    if comprimidos is None:
        return tal_cual(motivo)
    return {"bytes": comprimidos, "mime": _tipo_firma(comprimidos), "comprimida": True, "motivo": "",
            "recibido_bytes": len(raw), "ms": round((time.perf_counter() - t0) * 1000, 1)}
