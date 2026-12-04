"""
evidence_store.py -- capa de almacenamiento de las imagenes de evidencia (paso 1.1).

Tres destinos con la misma interfaz:
  db    el contenido vive en la columna `data` de la fila (data URI), como hasta ahora. No hay objeto externo.
  disk  archivos bajo <DATA_DIR>/evidencias/. Pensado para desarrollo local: en produccion el disco del
        contenedor es efimero, por eso `elegir_destino` nunca lo elige junto a Postgres.
  r2    objetos en el bucket de Cloudflare R2 (r2_adapter.py).

Las claves de objeto son `ev/{proyecto}/{compound_id}/{sha256}` (la miniatura lleva `.thumb.webp` detras de la
huella): como la clave lleva la huella, reemplazar es atomico (se escribe el objeto nuevo, se actualiza la fila y
recien despues se borra el viejo).

Este modulo no decide permisos ni toca la base: solo guarda, lee y borra objetos. Ninguna operacion cae a otro
destino en silencio: si un destino externo falla, `guardar` levanta AlmacenamientoError.
"""
import hashlib
import os
import re
import threading

PREFIJO_BASE = "ev"
MAX_SEGMENTO = 200               # largo maximo de un tramo de la clave (los sistemas de archivos admiten 255)
_SEGMENTO = re.compile(r"^[A-Za-z0-9_.-]{1,%d}$" % MAX_SEGMENTO)
_SHA = re.compile(r"^[0-9a-f]{64}$")
_PREFIJO = re.compile(r"^[A-Za-z0-9_./-]*$")
DESTINOS = ("db", "disk", "r2")


class ClaveInvalida(ValueError):
    """La clave o el prefijo no es admisible (salida de la carpeta, caracteres raros, vacia)."""


class AlmacenamientoError(RuntimeError):
    """El destino externo no pudo guardar o verificar el objeto."""


def limpiar(texto) -> str:
    """Mismo saneado que usa el servidor y el navegador para los ids de evidencia."""
    return re.sub(r"[^a-zA-Z0-9_-]", "_", str(texto))


def clave_objeto(proyecto, compound_id, sha256, miniatura=False) -> str:
    """ev/{proyecto}/{compound_id}/{sha256}[.thumb.webp]"""
    if not isinstance(sha256, str) or not _SHA.match(sha256):
        raise ClaveInvalida("la huella debe ser SHA-256 en hexadecimal minusculas")
    clave = "/".join((PREFIJO_BASE, limpiar(proyecto), limpiar(compound_id)[:300], sha256 + (".thumb.webp" if miniatura else "")))
    _segmentos(clave)
    return clave


def tipo_por_firma(datos: bytes):
    """Tipo MIME derivado de los primeros bytes (PNG, JPEG, WebP) o None. Ignora cualquier tipo declarado."""
    if not isinstance(datos, (bytes, bytearray)):
        return None
    if datos[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if datos[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if datos[:4] == b"RIFF" and datos[8:12] == b"WEBP":
        return "image/webp"
    return None


def dimensiones(datos: bytes):
    """(ancho, alto) leidos de la cabecera de un PNG, JPEG o WebP, o None si no se pueden determinar. Solo
    lee estructura (no decodifica pixeles): no necesita Pillow ni gasta memoria."""
    try:
        tipo = tipo_por_firma(datos)
        if tipo == "image/png" and len(datos) >= 24:
            return int.from_bytes(datos[16:20], "big"), int.from_bytes(datos[20:24], "big")
        if tipo == "image/webp" and len(datos) >= 30:
            fmt = datos[12:16]
            if fmt == b"VP8X":
                return 1 + int.from_bytes(datos[24:27], "little"), 1 + int.from_bytes(datos[27:30], "little")
            if fmt == b"VP8L" and datos[20] == 0x2F:
                bits = int.from_bytes(datos[21:25], "little")
                return 1 + (bits & 0x3FFF), 1 + ((bits >> 14) & 0x3FFF)
            if fmt == b"VP8 " and datos[23:26] == b"\x9d\x01\x2a":
                return int.from_bytes(datos[26:28], "little") & 0x3FFF, int.from_bytes(datos[28:30], "little") & 0x3FFF
        if tipo == "image/jpeg":
            i, n = 2, len(datos)
            while i + 9 < n:
                if datos[i] != 0xFF:
                    i += 1
                    continue
                marca = datos[i + 1]
                if marca == 0xFF:
                    i += 1
                    continue
                if marca in (0xD8, 0x01) or 0xD0 <= marca <= 0xD7:
                    i += 2
                    continue
                largo = int.from_bytes(datos[i + 2:i + 4], "big")
                if 0xC0 <= marca <= 0xCF and marca not in (0xC4, 0xC8, 0xCC):
                    return int.from_bytes(datos[i + 7:i + 9], "big"), int.from_bytes(datos[i + 5:i + 7], "big")
                i += 2 + max(largo, 2)
    except Exception:
        return None
    return None


def _tramo_ok(t):
    return t not in ("", ".", "..") and bool(_SEGMENTO.match(t))


def _segmentos(clave, prefijo=False):
    """Valida una clave (o un prefijo) y devuelve sus tramos. Sin tramos vacios, '.', '..', barras invertidas,
    rutas absolutas ni unidades de disco. Un prefijo puede terminar en '/' o en el comienzo de un nombre."""
    if not isinstance(clave, str) or not clave or len(clave) > 700 or clave.startswith("/"):
        raise ClaveInvalida("clave vacia, demasiado larga o absoluta")
    tramos = clave.split("/")
    if prefijo:
        if not _PREFIJO.match(clave):
            raise ClaveInvalida("caracteres no admitidos en el prefijo")
        ultimo = tramos[-1]                         # '' si termina en '/'; si no, comienzo de nombre
        if ultimo in (".", "..") or len(ultimo) > MAX_SEGMENTO:
            raise ClaveInvalida("prefijo no admitido")
        tramos = tramos[:-1] + ([ultimo] if ultimo else [])
        controlar = tramos[:-1] if ultimo else tramos
    else:
        controlar = tramos
    if not controlar and not tramos:
        raise ClaveInvalida("prefijo vacio")
    if not all(_tramo_ok(t) for t in controlar):
        raise ClaveInvalida("tramo no admitido en la clave")
    return tramos


# ── destinos ────────────────────────────────────────────────────────────────────────────────────────────────

class DestinoDb:
    """El contenido vive en la fila: no hay objetos que guardar, leer ni borrar."""
    nombre = "db"
    externo = False

    def put(self, clave, datos, mime):
        return None

    def get(self, clave):
        return None

    def head(self, clave):
        return None

    def delete(self, clave):
        return False

    def delete_prefix(self, prefijo):
        return 0

    def list_prefix(self, prefijo):
        return []


class DestinoDisco:
    nombre = "disk"
    externo = True

    def __init__(self, data_dir):
        self.base = os.path.join(os.path.abspath(data_dir), "evidencias")
        self._lock = threading.Lock()

    def _real_base(self):
        return os.path.realpath(self.base)

    def _ruta(self, clave, prefijo=False):
        tramos = _segmentos(clave, prefijo)
        ruta = os.path.join(self.base, *tramos)
        real, base = os.path.realpath(ruta), self._real_base()
        if real != base and not real.startswith(base + os.sep):
            raise ClaveInvalida("la ruta sale de la carpeta de evidencias")
        return ruta

    def put(self, clave, datos, mime):
        ruta = self._ruta(clave)
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        carpeta_real, base_real = os.path.realpath(os.path.dirname(ruta)), self._real_base()
        if carpeta_real != base_real and not carpeta_real.startswith(base_real + os.sep):
            raise ClaveInvalida("la ruta sale de la carpeta de evidencias")
        tmp = "%s.tmp-%d-%d" % (ruta, os.getpid(), threading.get_ident())
        try:
            with open(tmp, "wb") as f:
                f.write(datos)
            os.replace(tmp, ruta)                  # atomico: nunca queda un archivo a medias bajo la clave
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    def get(self, clave):
        ruta = self._ruta(clave)
        if os.path.islink(ruta) or not os.path.isfile(ruta):
            return None
        try:
            with open(ruta, "rb") as f:
                datos = f.read()
        except OSError:
            return None
        return datos, (tipo_por_firma(datos) or "application/octet-stream")

    def head(self, clave):
        ruta = self._ruta(clave)
        if os.path.islink(ruta) or not os.path.isfile(ruta):
            return None
        try:
            with open(ruta, "rb") as f:
                inicio = f.read(16)
            return {"size": os.path.getsize(ruta), "mime": tipo_por_firma(inicio) or "application/octet-stream"}
        except OSError:
            return None

    def delete(self, clave):
        ruta = self._ruta(clave)
        if os.path.islink(ruta) or not os.path.isfile(ruta):
            return False
        try:
            os.remove(ruta)
        except OSError:
            return False
        self._podar(os.path.dirname(ruta))
        return True

    def list_prefix(self, prefijo):
        self._ruta(prefijo, prefijo=True)          # valida
        directorio_clave = prefijo.rpartition("/")[0]
        raiz = self._ruta(directorio_clave) if directorio_clave else self.base
        if not os.path.isdir(raiz) or os.path.islink(raiz):
            return []
        base = self._real_base()
        claves = []
        for carpeta, subdirs, archivos in os.walk(raiz, followlinks=False):
            subdirs[:] = [d for d in subdirs if not os.path.islink(os.path.join(carpeta, d))]
            for nombre in archivos:
                ruta = os.path.join(carpeta, nombre)
                if os.path.islink(ruta) or ".tmp-" in nombre:
                    continue
                real = os.path.realpath(ruta)
                if not real.startswith(base + os.sep):
                    continue
                clave = os.path.relpath(real, base).replace(os.sep, "/")
                if clave.startswith(prefijo):
                    claves.append(clave)
        return sorted(claves)

    def delete_prefix(self, prefijo):
        n = 0
        for clave in self.list_prefix(prefijo):
            if self.delete(clave):
                n += 1
        return n

    def _podar(self, carpeta):
        """Quita carpetas vacias hacia arriba sin pasar de la carpeta base."""
        base = self._real_base()
        carpeta = os.path.realpath(carpeta)
        while carpeta.startswith(base + os.sep):
            try:
                os.rmdir(carpeta)                  # solo si esta vacia
            except OSError:
                break
            carpeta = os.path.dirname(carpeta)


class DestinoR2:
    nombre = "r2"
    externo = True

    def __init__(self, r2):
        self.r2 = r2

    def _listo(self):
        return self.r2 is not None and self.r2.is_configured()

    def put(self, clave, datos, mime):
        _segmentos(clave)
        if not self._listo() or not self.r2.put_bytes(clave, datos, mime):
            raise AlmacenamientoError("R2 no pudo guardar el objeto")

    def get(self, clave):
        _segmentos(clave)
        return self.r2.get_bytes(clave) if self._listo() else None

    def head(self, clave):
        _segmentos(clave)
        return self.r2.head_object(clave) if self._listo() else None

    def delete(self, clave):
        _segmentos(clave)
        return bool(self._listo() and self.r2.delete_image(clave))

    def delete_prefix(self, prefijo):
        _segmentos(prefijo, prefijo=True)
        return self.r2.delete_prefix(prefijo) if self._listo() else 0

    def list_prefix(self, prefijo):
        _segmentos(prefijo, prefijo=True)
        return self.r2.list_prefix(prefijo) if self._listo() else []

    def responde(self):
        """True si el bucket contesta. Sin `ping` en el modulo, se asume que no se puede comprobar (False)."""
        ping = getattr(self.r2, "ping", None)
        return bool(self._listo() and ping and ping())


# ── configuracion y funciones del modulo ───────────────────────────────────────────────────────────────────

_cfg = {"data_dir": None, "r2": None}
_DB = DestinoDb()


def configurar(data_dir, r2=None):
    """Define la carpeta de datos (disco) y el modulo de R2. Llamar una vez al arrancar el servidor."""
    _cfg["data_dir"], _cfg["r2"] = data_dir, r2


def destino(nombre):
    if nombre == "db":
        return _DB
    if nombre == "disk":
        if not _cfg["data_dir"]:
            raise AlmacenamientoError("el almacenamiento en disco no esta configurado")
        return DestinoDisco(_cfg["data_dir"])
    if nombre == "r2":
        return DestinoR2(_cfg["r2"])
    raise ValueError("destino desconocido: %r" % (nombre,))


def elegir_destino(env, database_url, r2_configurado) -> str:
    """'db', 'disk' o 'r2' segun EVIDENCE_STORAGE (auto|db|disk|r2). En `auto`: R2 si esta configurado; si no, `db`
    cuando la base es Postgres y `disk` solo en SQLite local. Nunca disco junto a Postgres (disco efimero) y nunca
    r2 sin credenciales: en esos casos devuelve `db`. Un valor desconocido equivale a `auto`."""
    pedido = str((env or {}).get("EVIDENCE_STORAGE") or "auto").strip().lower()
    pg = str(database_url or "").startswith(("postgres://", "postgresql://"))
    if pedido not in ("auto", "db", "disk", "r2"):
        pedido = "auto"
    if pedido == "db":
        return "db"
    if pedido == "r2":
        return "r2" if r2_configurado else "db"
    if pedido == "disk":
        return "db" if pg else "disk"
    if r2_configurado:
        return "r2"
    return "db" if pg else "disk"


def guardar(nombre, clave, datos: bytes, mime) -> dict:
    """Guarda los bytes en el destino y verifica leyendo el tamano de vuelta. Devuelve los valores para la fila:
    {storage, object_key, size, mime}. En `db` no escribe nada: quien llama guarda el data URI en la fila (object_key
    None). Si el destino externo falla levanta AlmacenamientoError; nunca cae a otro destino."""
    if not isinstance(datos, (bytes, bytearray)):
        raise TypeError("datos debe ser bytes")
    d = destino(nombre)
    if not d.externo:
        return {"storage": "db", "object_key": None, "size": len(datos), "mime": mime}
    d.put(clave, bytes(datos), mime)
    h = d.head(clave)
    if not h or h.get("size") != len(datos):
        raise AlmacenamientoError("el objeto guardado no coincide en tamano")
    return {"storage": nombre, "object_key": clave, "size": len(datos), "mime": mime}


def leer(nombre, clave):
    """(bytes, tipo) o None si el objeto no existe / el destino no responde / el destino es `db`."""
    return destino(nombre).get(clave)


def existe(nombre, clave) -> bool:
    return destino(nombre).head(clave) is not None


def borrar(nombre, clave) -> bool:
    return destino(nombre).delete(clave)


def borrar_prefijo(nombre, prefijo) -> int:
    return destino(nombre).delete_prefix(prefijo)


def listar_prefijo(nombre, prefijo):
    return destino(nombre).list_prefix(prefijo)
