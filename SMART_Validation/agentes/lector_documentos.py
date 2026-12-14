"""Registro de los documentos del lector (tabla lector_documentos).

Recibe la conexion que devuelve server._get_db() (sqlite3 o el adaptador de Postgres, con filas dict): marcadores "?",
columnas leidas siempre por nombre. El alta es una sola sentencia INSERT ... SELECT (tope por proyecto), atomica por si
sola; el llamador puede envolverla en una transaccion (el servidor lo hace para serializar por proyecto) y entonces, en
Postgres, una violacion de unicidad aborta esa transaccion y hay que hacer rollback. La unicidad del codigo la garantiza
UNIQUE(project_id, codigo_clave). Este modulo no borra documentos.
Nunca registra ni imprime titulos, nombres de archivo ni contenido; los mensajes de error no repiten lo recibido.
"""
import re
import uuid
from datetime import datetime, timezone

from ficha import esquema
from ficha.edicion import clave_codigo

AUTORIZACION_TEXTO = ("Declaro que tengo autorización para usar este documento en este sistema y para que su contenido "
                      "se envíe al proveedor de inteligencia artificial.")
AUTORIZACION_VERSION = "L-AUT-1"
PDF_MAX_BYTES = 50 * 1024 * 1024
MAX_PAGINAS = 2000
MAX_DOCUMENTOS = 60     # igual que las filas de «Documentos del cliente» (esquema.MAX_FILAS)
RE_CODIGO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{2,39}", re.ASCII)   # se usa con fullmatch
_RE_HUELLA = re.compile(r"[0-9a-f]{64}", re.ASCII)                      # se usa con fullmatch
_RE_ID = re.compile(r"[0-9a-f]{32}", re.ASCII)
_RE_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")
CLAVES_ALTA = {"codigo", "titulo", "version", "nombre_archivo", "paginas", "tamano_bytes", "huella_archivo", "autorizo"}

_DDL = """CREATE TABLE IF NOT EXISTS lector_documentos (
    id                   TEXT PRIMARY KEY,
    project_id           TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    codigo               TEXT NOT NULL,
    codigo_clave         TEXT NOT NULL,
    titulo               TEXT NOT NULL,
    version              TEXT,
    nombre_archivo       TEXT NOT NULL,
    paginas              INTEGER NOT NULL,
    tamano_bytes         INTEGER NOT NULL,
    huella_archivo       TEXT NOT NULL,
    autorizado_por       TEXT NOT NULL,
    autorizado_en        REAL NOT NULL,
    autorizacion_texto   TEXT NOT NULL,
    autorizacion_version TEXT NOT NULL,
    retirado_por         TEXT,
    retirado_en          REAL,
    retiro_motivo        TEXT,
    creado_en            REAL NOT NULL,
    UNIQUE(project_id, codigo_clave)
);
CREATE INDEX IF NOT EXISTS idx_lector_doc_proyecto ON lector_documentos(project_id, creado_en)"""

_INSERTAR = (
    "INSERT INTO lector_documentos (id, project_id, codigo, codigo_clave, titulo, version, nombre_archivo, paginas, "
    "tamano_bytes, huella_archivo, autorizado_por, autorizado_en, autorizacion_texto, autorizacion_version, creado_en) "
    "SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ? "
    "WHERE (SELECT COUNT(*) FROM lector_documentos WHERE project_id = ?) < ?"
)


class ErrorLector(Exception):
    """Entrada o estado invalido. El mensaje nunca repite el texto recibido."""

    def __init__(self, campo: str, mensaje: str, *, estado: int = 400, razon: str | None = None):
        super().__init__(mensaje)
        self.campo = campo
        self.mensaje = mensaje
        self.estado = estado
        self.razon = razon


_TABLA_OK = True    # False si el ultimo crear_tabla de este proceso no dejo la tabla usable (ver crear_tabla)


def tabla_disponible() -> bool:
    return _TABLA_OK


def crear_tabla(db) -> None:
    global _TABLA_OK
    db.executescript(_DDL)  # idempotente; el adaptador de Postgres traduce REAL a DOUBLE PRECISION
    # En PostgreSQL executescript puede tragarse un error: se sondea que la tabla exista. Sin detalle (podria traer datos).
    try:
        db.execute("SELECT id FROM lector_documentos LIMIT 0")
        _TABLA_OK = True
    except Exception as e:
        _TABLA_OK = False
        print(f"[LECTOR] la tabla lector_documentos no quedo creada ({type(e).__name__})")
        try:
            db.execute("ROLLBACK")
        except Exception:
            pass


def _es_violacion_unica(exc: Exception) -> bool:
    """Solo la violacion de UNIQUE cuenta. NOT NULL, CHECK o FK nunca (misma regla que ficha.almacen)."""
    pgcode = getattr(exc, "pgcode", None)
    if pgcode is not None:
        return pgcode == "23505"
    nombre = getattr(exc, "sqlite_errorname", None)
    if nombre is not None:
        return nombre in ("SQLITE_CONSTRAINT_UNIQUE", "SQLITE_CONSTRAINT_PRIMARYKEY")
    return type(exc).__name__ in ("IntegrityError", "UniqueViolation") and "UNIQUE" in str(exc).upper()


def _col_ficha(col: str, valor):
    try:
        return esquema.validar_columna("documentos_cliente", col, valor)
    except esquema.ErrorFicha as exc:
        raise ErrorLector(col, exc.mensaje) from None


def _entero(campo: str, valor, maximo: int, nombre: str) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 1 or valor > maximo:
        raise ErrorLector(campo, f"{nombre} fuera de rango.")
    return valor


def validar_alta(cuerpo) -> dict:
    if not isinstance(cuerpo, dict) or set(cuerpo) != CLAVES_ALTA:
        raise ErrorLector("cuerpo", "El pedido no tiene los campos esperados.")
    codigo = cuerpo["codigo"]
    if not isinstance(codigo, str) or RE_CODIGO.fullmatch(codigo.strip()) is None:
        raise ErrorLector("codigo", "El código debe tener de 3 a 40 letras, números, punto, guion o guion bajo.")
    titulo = _col_ficha("titulo", cuerpo["titulo"])
    if not titulo:
        raise ErrorLector("titulo", "Falta el título.")
    version = _col_ficha("version", cuerpo["version"])
    nombre = cuerpo["nombre_archivo"]
    if not isinstance(nombre, str):
        raise ErrorLector("nombre_archivo", "El nombre del archivo no es válido.")
    nombre = nombre.strip()
    if (not 1 <= len(nombre) <= 200 or _RE_CONTROL.search(nombre) or not nombre.lower().endswith(".pdf")):
        raise ErrorLector("nombre_archivo", "El nombre del archivo no es válido.")
    paginas = _entero("paginas", cuerpo["paginas"], MAX_PAGINAS, "La cantidad de páginas")
    tamano = _entero("tamano_bytes", cuerpo["tamano_bytes"], PDF_MAX_BYTES, "El tamaño")
    huella = cuerpo["huella_archivo"]
    if not isinstance(huella, str) or _RE_HUELLA.fullmatch(huella) is None:
        raise ErrorLector("huella_archivo", "La huella del archivo no es válida.")
    if cuerpo["autorizo"] is not True:
        raise ErrorLector("autorizo", "Falta la autorización de uso del documento.")
    return {"codigo": codigo.strip(), "titulo": titulo, "version": version, "nombre_archivo": nombre,
            "paginas": paginas, "tamano_bytes": tamano, "huella_archivo": huella, "autorizo": True}


def _documento(fila) -> dict:
    return {"id": fila["id"], "codigo": fila["codigo"], "titulo": fila["titulo"], "version": fila["version"],
            "nombre_archivo": fila["nombre_archivo"], "paginas": int(fila["paginas"]),
            "tamano_bytes": int(fila["tamano_bytes"]), "huella_archivo": fila["huella_archivo"],
            "autorizado_por": fila["autorizado_por"], "autorizado_en": float(fila["autorizado_en"]),
            "autorizacion_version": fila["autorizacion_version"], "retirado": fila["retirado_en"] is not None,
            "creado_en": float(fila["creado_en"])}


def registrar(db, project_id: str, datos: dict, *, usuario: str, ahora: float | None = None) -> dict:
    """Alta atomica (una sola sentencia). Puede llamarse dentro de una transaccion del llamador; en Postgres una violacion de
    unicidad la aborta: el llamador debe hacer rollback (no valida: llamar antes a validar_alta)."""
    ahora = datetime.now(timezone.utc).timestamp() if ahora is None else float(ahora)
    doc_id = uuid.uuid4().hex
    try:
        cur = db.execute(_INSERTAR, (
            doc_id, project_id, datos["codigo"], clave_codigo(datos["codigo"]), datos["titulo"], datos["version"],
            datos["nombre_archivo"], datos["paginas"], datos["tamano_bytes"], datos["huella_archivo"], usuario,
            ahora, AUTORIZACION_TEXTO, AUTORIZACION_VERSION, ahora, project_id, MAX_DOCUMENTOS))
    except Exception as exc:
        if not _es_violacion_unica(exc):
            raise
        raise ErrorLector("codigo", "Ya hay un documento con ese código en este proyecto.", estado=409,
                          razon="codigo_repetido") from None
    if cur.rowcount != 1:
        raise ErrorLector("codigo", "El proyecto ya tiene el máximo de documentos del lector.", estado=409,
                          razon="tope_documentos")
    return obtener(db, project_id, doc_id)


def obtener(db, project_id: str, documento_id: str):
    if not isinstance(documento_id, str) or _RE_ID.fullmatch(documento_id) is None:
        return None
    fila = db.execute(
        "SELECT id, codigo, titulo, version, nombre_archivo, paginas, tamano_bytes, huella_archivo, autorizado_por, "
        "autorizado_en, autorizacion_version, retirado_en, creado_en FROM lector_documentos "
        "WHERE id = ? AND project_id = ?", (documento_id, project_id)).fetchone()
    return None if fila is None else _documento(fila)


def listar(db, project_id: str) -> list:
    filas = db.execute(
        "SELECT id, codigo, titulo, version, nombre_archivo, paginas, tamano_bytes, huella_archivo, autorizado_por, "
        "autorizado_en, autorizacion_version, retirado_en, creado_en FROM lector_documentos "
        "WHERE project_id = ? ORDER BY creado_en, id", (project_id,)).fetchall()
    return [_documento(f) for f in filas]


def codigos_en_ficha(datos_ficha) -> set:
    """Claves (clave_codigo) de los codigos cargados en listas.documentos_cliente de la ficha."""
    listas = datos_ficha.get("listas") if isinstance(datos_ficha, dict) else None
    filas = listas.get("documentos_cliente") if isinstance(listas, dict) else None
    claves = set()
    for fila in filas if isinstance(filas, list) else ():
        datos = fila.get("datos") if isinstance(fila, dict) else None
        clave = clave_codigo(datos.get("codigo")) if isinstance(datos, dict) else ""
        if clave:
            claves.add(clave)
    return claves


def conflicto_de_codigo(clave: str, *, en_ficha: set, del_proyecto: set):
    if clave in en_ficha:
        return "codigo_en_ficha"
    if clave in del_proyecto:
        return "codigo_de_documento"
    return None
