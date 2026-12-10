"""Lectores tolerantes de documentos aprobados (HLRA y URS).

Reciben el json_data tal como está en la tabla documents (texto o ya objeto)
y devuelven el dato solo si está claramente; ante cualquier duda, None / [].
Nunca lanzan.
"""
import json
import unicodedata

# Tope del documento: caracteres si llega como texto, bytes si llega como bytes.
MAX_LARGO_DOCUMENTO = 5 * 1024 * 1024
MAX_ROLES = 30
MAX_LARGO_TEXTO = 120          # caracteres de un rol; uno más largo se descarta
MAX_LARGO_CELDA = 1000         # la celda se recorta a esto antes de limpiarla
_SIN_DATO = {"na", "n/a", "tbd", "s/d", "ninguno", "ninguna", "nada", "null", "none"}

_NIVELES = {"alto": "alta", "medio": "media", "bajo": "baja"}


def _cargar(json_data):
    try:
        if isinstance(json_data, (str, bytes, bytearray)):
            if len(json_data) > MAX_LARGO_DOCUMENTO:
                return None
            if not isinstance(json_data, str):
                json_data = bytes(json_data).decode("utf-8")
            json_data = json.loads(json_data)
        return json_data if isinstance(json_data, dict) else None
    except Exception:  # incluye RecursionError y UnicodeDecodeError
        return None


def _secciones(doc):
    s = doc.get("secciones") if doc else None
    if not isinstance(s, list):
        return []
    return [x for x in s if isinstance(x, dict)]


def _plano(texto):
    """Minúsculas y sin acentos, para comparar."""
    t = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in t if not unicodedata.combining(c)).casefold().strip()


def _limpio(texto):
    """Blancos (saltos, tabulaciones, Zl/Zp) a un espacio y colapsados; se quitan
    los controles no blancos e invisibles (Cc, Cf, Cs, Co, Cn)."""
    salida = []
    for c in texto:
        if c.isspace() or unicodedata.category(c) in ("Zs", "Zl", "Zp"):
            salida.append(" ")
        elif unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co", "Cn"):
            salida.append(c)
    return " ".join("".join(salida).split())


def _rol_de_celda(celda):
    """Texto limpio del rol, o None si está vacío, es un marcador de «sin dato» o es demasiado largo."""
    rol = _limpio(celda[:MAX_LARGO_CELDA])
    if not rol or len(rol) > MAX_LARGO_TEXTO:
        return None
    clave = _plano(rol)
    if clave in _SIN_DATO or not any(c.isalnum() for c in clave):
        return None
    return rol


def criticidad_hlra(json_data):
    try:
        doc = _cargar(json_data)
        valores = set()
        for s in _secciones(doc):
            if s.get("tipo") != "box-resultado-rai":
                continue
            nivel = s.get("nivel")
            valores.add(_NIVELES.get(_plano(nivel)) if isinstance(nivel, str) else None)
        if len(valores) != 1 or None in valores:
            return None
        codigo = ""
        d = doc.get("document")
        if isinstance(d, dict) and isinstance(d.get("code"), str):
            codigo = _limpio(d["code"][:MAX_LARGO_CELDA])[:MAX_LARGO_TEXTO]
        if not codigo:
            prefijo = "HLRA"
        elif _plano(codigo).startswith("hlra"):
            prefijo = codigo
        else:
            prefijo = "HLRA " + codigo
        ref = prefijo + ", resultado de criticidad"
        return {"valor": valores.pop(), "ref": ref}
    except Exception:
        return None


def _es_tabla_de_roles(s):
    cols = s.get("columnas")
    return (s.get("tipo") == "tabla" and isinstance(cols, list) and bool(cols)
            and isinstance(cols[0], str) and _plano(cols[0]) == "rol")


def _titulo_usuarios(s):
    t = s.get("titulo")
    return isinstance(t, str) and "usuarios" in _plano(t)


def roles_urs(json_data):
    try:
        secs = _secciones(_cargar(json_data))
        tablas = []
        for i, s in enumerate(secs):
            if _titulo_usuarios(s):
                if _es_tabla_de_roles(s):
                    tablas.append(s)
                elif i + 1 < len(secs) and _es_tabla_de_roles(secs[i + 1]):
                    tablas.append(secs[i + 1])
        roles, vistos = [], set()
        for t in tablas:
            filas = t.get("filas")
            if not isinstance(filas, list):
                continue
            for fila in filas:
                if not isinstance(fila, list) or not fila or not isinstance(fila[0], str):
                    continue
                rol = _rol_de_celda(fila[0])
                if rol and _plano(rol) not in vistos:
                    vistos.add(_plano(rol))
                    roles.append({"rol": rol})
                    if len(roles) >= MAX_ROLES:
                        return roles
        return roles
    except Exception:
        return []
