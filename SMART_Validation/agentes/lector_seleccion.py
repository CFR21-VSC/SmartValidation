"""Seleccion de secciones del lector (tabla lector_selecciones): ids, paginas, caracteres y huellas.

Nunca guarda titulos de seccion ni texto del manual. Recibe la conexion que devuelve server._get_db() (sqlite3 o el
adaptador de Postgres, con filas dict): marcadores "?", columnas leidas siempre por nombre. No abre ni cierra
transacciones: `guardar` corre dentro de la de quien llama. El texto por pagina de lo elegido se arma aca (no en
lector_reduccion) para no cambiar la huella de la reduccion.
"""
import hashlib
import json
import re
import time

from agentes import lector_reduccion

RE_ID_SECCION = re.compile(r"s\d{3,4}", re.ASCII)
CLAVES_CUERPO = {"paginas", "marcadores", "secciones"}
MAX_IDS = 2000
MSG_FORMATO = "La selección no tiene el formato esperado."
MSG_INEXISTENTES = "La selección tiene secciones que no existen en esta lectura del manual."
MSG_SIEMPRE = "Las secciones de la carátula e historial van siempre."
MSG_SIN_DOCUMENTO = "El documento no existe en este proyecto."
MSG_TOPE = "La selección supera el tope de 60.000 caracteres."

_DDL = """CREATE TABLE IF NOT EXISTS lector_selecciones (
    documento_id      TEXT PRIMARY KEY REFERENCES lector_documentos(id) ON DELETE CASCADE,
    project_id        TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    huella_entrada    TEXT NOT NULL,
    version_reduccion TEXT NOT NULL,
    huella_reduccion  TEXT NOT NULL,
    secciones_json    TEXT NOT NULL,
    caracteres        INTEGER NOT NULL,
    guardada_por      TEXT NOT NULL,
    guardada_en       REAL NOT NULL,
    largo_mensaje     INTEGER
)"""

_COLUMNAS = ("documento_id, huella_entrada, version_reduccion, huella_reduccion, secciones_json, caracteres, "
             "guardada_por, guardada_en, largo_mensaje")


class ErrorSeleccion(Exception):
    """campo: "cuerpo" | "secciones" | "documento". razon: "tope" | "siempre" | None. El mensaje nunca repite texto recibido."""

    def __init__(self, campo: str, mensaje: str, *, razon: str | None = None):
        super().__init__(mensaje)
        self.campo = campo
        self.mensaje = mensaje
        self.razon = razon


def separar_cuerpo(cuerpo) -> tuple[dict, list[str]]:
    """({"paginas","marcadores"}, ids). Claves exactas; ids: lista de 1 a 2000 cadenas unicas con forma sNNN(N)."""
    if not isinstance(cuerpo, dict) or set(cuerpo) != CLAVES_CUERPO:
        raise ErrorSeleccion("cuerpo", MSG_FORMATO)
    ids = cuerpo["secciones"]
    if not isinstance(ids, list) or not 1 <= len(ids) <= MAX_IDS:
        raise ErrorSeleccion("secciones", MSG_FORMATO)
    for i in ids:
        if not isinstance(i, str) or RE_ID_SECCION.fullmatch(i) is None:
            raise ErrorSeleccion("secciones", MSG_FORMATO)
    if len(set(ids)) != len(ids):
        raise ErrorSeleccion("secciones", MSG_FORMATO)
    return {"paginas": cuerpo["paginas"], "marcadores": cuerpo["marcadores"]}, list(ids)


def huella_entrada(entrada: dict) -> str:
    canon = json.dumps(entrada, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def validar_ids(reduccion: dict, ids: list[str]) -> list[dict]:
    """Secciones elegidas, en orden de documento. Falla sin repetir ids ni titulos."""
    pedidos = set(ids)
    por_id = {s["id"]: s for s in reduccion["secciones"]}
    if not pedidos <= por_id.keys():
        raise ErrorSeleccion("secciones", MSG_INEXISTENTES)
    elegidas = [s for s in reduccion["secciones"] if s["id"] in pedidos]
    if any(s["siempre"] and s["id"] not in pedidos for s in reduccion["secciones"]):
        raise ErrorSeleccion("secciones", MSG_SIEMPRE, razon="siempre")
    if sum(s["caracteres"] for s in elegidas) > lector_reduccion.TOPE_CARACTERES:    # todo lo elegido, como _seleccionar
        raise ErrorSeleccion("secciones", MSG_TOPE, razon="tope")
    return elegidas


def paginas_de_seleccion(entrada: dict, secciones: list[dict]) -> list[dict]:
    """[{"n","texto"}] en orden de pagina: lineas no vacias de las secciones elegidas (desde inclusive, hasta exclusivo)."""
    paginas = entrada["paginas"]
    por_pagina: dict[int, list[str]] = {}
    for s in secciones:
        d, h = s["desde"], s["hasta"]
        for n in range(d["pagina"], min(h["pagina"], len(paginas)) + 1):
            lineas = paginas[n - 1]["lineas"]
            ini = d["linea"] if n == d["pagina"] else 0
            fin = h["linea"] if n == h["pagina"] else len(lineas)
            textos = [l["t"] for l in lineas[ini:fin] if l["t"].strip()]
            if textos:
                por_pagina.setdefault(n, []).extend(textos)
    return [{"n": n, "texto": "\n".join(por_pagina[n])} for n in sorted(por_pagina)]


def caracteres(paginas: list[dict]) -> int:
    return sum(len(p["texto"]) for p in paginas)


_TABLA_OK = True


def tabla_disponible() -> bool:
    """False si el sondeo del arranque no encontro la tabla (el borrado de proyectos y las rutas la saltean)."""
    return _TABLA_OK


def crear_tabla(db) -> None:
    global _TABLA_OK
    db.executescript(_DDL)      # idempotente
    # En PostgreSQL executescript puede tragarse un error: se sondea que la tabla exista. Sin detalle (podria traer datos).
    try:
        db.execute("SELECT documento_id FROM lector_selecciones LIMIT 0")
        _TABLA_OK = True
    except Exception as e:
        _TABLA_OK = False
        print(f"[LECTOR] la tabla lector_selecciones no quedo creada ({type(e).__name__})")
        try:
            db.execute("ROLLBACK")
        except Exception:
            pass
        return
    # Migracion idempotente de largo_mensaje (NULL = selecciones guardadas antes de registrarlo): sondeo y, si falta, ALTER.
    try:
        db.execute("SELECT largo_mensaje FROM lector_selecciones LIMIT 0")
    except Exception:
        try:
            db.execute("ROLLBACK")
        except Exception:
            pass
        try:
            db.execute("ALTER TABLE lector_selecciones ADD COLUMN largo_mensaje INTEGER")
        except Exception as e:
            # Pudo ser otro proceso agregandola a la vez: se vuelve a sondear y solo si sigue faltando la tabla no sirve.
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            try:
                db.execute("SELECT largo_mensaje FROM lector_selecciones LIMIT 0")
            except Exception:
                _TABLA_OK = False
                print(f"[LECTOR] no se pudo agregar largo_mensaje a lector_selecciones ({type(e).__name__})")


def guardar(db, project_id, documento_id, *, huella_entrada: str, version_reduccion: dict, secciones: list[dict],
            usuario: str, largo_mensaje: int | None = None, ahora: float | None = None) -> dict:
    """`largo_mensaje`: largo del mensaje que se le manda al modelo con esta seleccion (el mismo numero con el que se calcula
    el estimado y el techo); None si quien llama no lo sabe."""
    if largo_mensaje is not None and (isinstance(largo_mensaje, bool) or not isinstance(largo_mensaje, int) or largo_mensaje < 0):
        raise ValueError("largo_mensaje")
    ahora = time.time() if ahora is None else ahora
    minimas = [{"id": s["id"], "pagina_desde": s["pagina_desde"], "pagina_hasta": s["pagina_hasta"],
                "caracteres": s["caracteres"]} for s in secciones]
    db.execute(
        "INSERT INTO lector_selecciones (documento_id, project_id, huella_entrada, version_reduccion, huella_reduccion, "
        "secciones_json, caracteres, guardada_por, guardada_en, largo_mensaje) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(documento_id) DO UPDATE SET huella_entrada = excluded.huella_entrada, "
        "version_reduccion = excluded.version_reduccion, huella_reduccion = excluded.huella_reduccion, "
        "secciones_json = excluded.secciones_json, caracteres = excluded.caracteres, "
        "guardada_por = excluded.guardada_por, guardada_en = excluded.guardada_en, "
        "largo_mensaje = excluded.largo_mensaje "
        "WHERE lector_selecciones.project_id = excluded.project_id",
        (documento_id, project_id, huella_entrada, version_reduccion["legible"],
         version_reduccion["huella"], json.dumps(minimas, ensure_ascii=False, separators=(",", ":")),
         sum(m["caracteres"] for m in minimas), usuario, ahora, largo_mensaje))
    guardada = obtener(db, project_id, documento_id)
    if guardada is None:        # el documento es de otro proyecto: no se toca nada y no se revela
        raise ErrorSeleccion("documento", MSG_SIN_DOCUMENTO)
    return guardada


def obtener(db, project_id: str, documento_id: str) -> dict | None:
    fila = db.execute(f"SELECT {_COLUMNAS} FROM lector_selecciones WHERE documento_id = ? AND project_id = ?",
                      (documento_id, project_id)).fetchone()
    if fila is None:
        return None
    secciones = json.loads(fila["secciones_json"])
    return {"ids": [s["id"] for s in secciones], "secciones": secciones, "caracteres": fila["caracteres"],
            "huella_entrada": fila["huella_entrada"],
            "version_reduccion": {"legible": fila["version_reduccion"], "huella": fila["huella_reduccion"]},
            "guardada_por": fila["guardada_por"], "guardada_en": fila["guardada_en"],
            "largo_mensaje": fila["largo_mensaje"]}


def vigente_para(seleccion: dict | None, huella_entrada: str, version_reduccion: dict) -> list[str] | None:
    if seleccion is None or seleccion["huella_entrada"] != huella_entrada:
        return None
    v = seleccion["version_reduccion"]
    if v["legible"] != version_reduccion.get("legible") or v["huella"] != version_reduccion.get("huella"):
        return None
    return list(seleccion["ids"])
