"""Descripción del sistema guardada en el proyecto (columna projects.descripcion_sistema).
El texto nunca se registra: quien llama solo deja largo y huella (D-012)."""
import hashlib
import json
import re
from datetime import datetime, timezone

from . import config
from .contrato_gamp import ErrorContrato

CAMPO = "descripcion_sistema"


def huella(texto: str) -> str:
    """sha256 hex del UTF-8; la misma cuenta que bitacora.registrar."""
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def validar_descripcion(valor):
    """None o texto solo con espacios -> None. Devuelve el texto recortado. No exige el mínimo de la corrida."""
    if valor is None:
        return None
    if not isinstance(valor, str):
        raise ErrorContrato(CAMPO, "La descripción del sistema debe ser un texto.")
    if "\x00" in valor:
        raise ErrorContrato(CAMPO, "La descripción del sistema contiene caracteres no permitidos.")
    texto = valor.strip()
    if not texto:
        return None
    if len(texto) > config.DESCRIPCION_MAX:
        raise ErrorContrato(CAMPO, f"La descripción del sistema es muy larga (máximo {config.DESCRIPCION_MAX} caracteres).")
    return texto


def leer_descripcion(db, project_id: str):
    fila = db.execute("SELECT descripcion_sistema FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not fila:
        return None
    return fila["descripcion_sistema"]


# ------------------------------------------------------------------ origen de la descripción
TIPOS_ORIGEN_DESCRIPCION = ("documento", "documento_editado", "editado")


def asegurar_columna_origen(db) -> None:
    """Migración idempotente de projects.descripcion_origen (NULL = sin registro de origen): sondeo y, solo si falta, ALTER.
    Un fallo no tumba el arranque; se avisa sin detalle."""
    try:
        db.execute("SELECT descripcion_origen FROM projects LIMIT 0")
        return
    except Exception:
        pass
    try:
        db.execute("ALTER TABLE projects ADD COLUMN descripcion_origen TEXT")
    except Exception as e:
        print(f"[AGENTES] No se pudo agregar descripcion_origen: {type(e).__name__}")


def leer_origen_descripcion(db, project_id: str):
    """El origen guardado como dict, o None si no hay (descripción anterior al registro, borrada, ilegible o de un tipo
    desconocido). Nunca lleva texto libre: códigos, ids, páginas, usuario y fecha."""
    try:
        fila = db.execute("SELECT descripcion_origen FROM projects WHERE id = ?", (project_id,)).fetchone()
        crudo = fila["descripcion_origen"] if fila else None
    except Exception:
        # columna ausente u otro fallo de lectura: «sin registro»; en Postgres la consulta fallida aborta la transacción
        try:
            deshacer = getattr(db, "rollback", None)
            if callable(deshacer):
                deshacer()
        except Exception:
            pass
        return None
    if not crudo:
        return None
    try:
        origen = json.loads(crudo)
    except (ValueError, TypeError):
        return None
    if not isinstance(origen, dict) or origen.get("tipo") not in TIPOS_ORIGEN_DESCRIPCION:
        return None
    if "previo" in origen and not (origen["tipo"] == "editado" and _previo_valido(origen["previo"])):
        origen = {k: v for k, v in origen.items() if k != "previo"}     # forma abierta o ajena: no se muestra
    return origen


_RE_ID_ORIGEN = re.compile(r"[0-9a-f]{32}")
_CLAVES_PREVIO = {"tipo", "documento", "lectura", "paginas"}


def _previo_valido(previo) -> bool:
    """Forma cerrada del origen que tenia el texto antes de que una persona lo editara: tipo de documento, ids y paginas."""
    return (isinstance(previo, dict) and set(previo) == _CLAVES_PREVIO
            and previo["tipo"] in ("documento", "documento_editado")
            and all(isinstance(previo[k], str) and _RE_ID_ORIGEN.fullmatch(previo[k]) for k in ("documento", "lectura"))
            and isinstance(previo["paginas"], list) and len(previo["paginas"]) <= 500
            and all(isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in previo["paginas"]))


def guardar_descripcion(db, project_id: str, texto, origen: dict | None = None) -> None:
    """Guarda el texto ya recortado y su origen (JSON o NULL). Con texto None se borran los dos, venga o no origen.
    Sin `origen` el anterior se borra: un texto nuevo sin origen declarado no hereda el de otro. No toca updated_at."""
    if texto is None:
        origen = None
    if origen is not None and (not isinstance(origen, dict) or origen.get("tipo") not in TIPOS_ORIGEN_DESCRIPCION):
        raise ValueError("origen")
    if origen is not None and "previo" in origen and not (origen["tipo"] == "editado" and _previo_valido(origen["previo"])):
        raise ValueError("origen")
    crudo = None if origen is None else json.dumps(origen, ensure_ascii=False, sort_keys=True)
    db.execute("UPDATE projects SET descripcion_sistema = ?, descripcion_origen = ? WHERE id = ?",
               (texto, crudo, project_id))


def origen_editado(usuario: str, ahora: float) -> dict:
    return {"tipo": "editado", "por": usuario, "en": ahora}


def origen_al_editar(actual, mismo_texto: bool, usuario: str, ahora: float) -> dict | None:
    """Origen que queda tras un PUT de la descripcion. Con el mismo texto no cambia nada (puede ser None). Si cambio y venia
    de un manual, queda `editado` con `previo` (tipo, documento, lectura, paginas: ids y numeros, nunca texto); si ya era
    `editado` con `previo`, se conserva ese; si no, `editado` a secas."""
    if mismo_texto:
        return actual
    nuevo = origen_editado(usuario, ahora)
    if isinstance(actual, dict):
        if actual.get("tipo") in ("documento", "documento_editado"):
            previo = {"tipo": actual["tipo"], "documento": actual.get("documento_id"), "lectura": actual.get("lectura_id"),
                      "paginas": actual.get("paginas")}
        elif actual.get("tipo") == "editado":
            previo = actual.get("previo")
        else:
            previo = None
        if _previo_valido(previo):
            nuevo["previo"] = previo
    return nuevo


def origen_desde_lectura(*, lectura: dict, documento: dict, ids: list, editada: bool, usuario: str, ahora: float) -> dict:
    """Origen de una descripción armada con afirmaciones de una lectura. `paginas` son las de esas afirmaciones, únicas y
    ordenadas. ValueError si no hay ids o alguno no es de la lectura."""
    try:
        if not isinstance(ids, list) or not ids or len(set(ids)) != len(ids):
            raise ValueError("ids")
        por_id = {}
        for a in lectura["salida"]["afirmaciones"]:
            if not isinstance(a["pagina"], int) or isinstance(a["pagina"], bool):
                raise ValueError("pagina")
            por_id[a["id"]] = a["pagina"]
        if any(i not in por_id for i in ids):
            raise ValueError("ids")
        return {"tipo": "documento_editado" if editada else "documento", "documento_id": documento["id"],
                "codigo": documento["codigo"], "lectura_id": lectura["id"], "afirmaciones": list(ids),
                "paginas": sorted({por_id[i] for i in ids}), "por": usuario, "en": ahora}
    except ValueError:
        raise
    except (KeyError, TypeError, AttributeError):
        raise ValueError("forma") from None


# ------------------------------------------------------------------ consentimiento por proyecto (D-013)
CONSENTIMIENTO_VERSION = "4"   # cambia cada vez que cambia el texto: un consentimiento de otra versión no vale
CONSENTIMIENTO_TEXTO = """\
Al aceptar, se envían al proveedor de inteligencia artificial que usa la aplicación los datos de este proyecto que cada agente necesita: la descripción del sistema (para proponer la categoría GAMP y leer los manuales), el mapa del proceso confirmado, la ficha del sistema, las funciones y exigencias que se levantaron de los manuales y procedimientos, y el HLRA y el VP (para redactar documentos como el URS). Quien acepta declara que el contrato con el cliente permite ese envío. El texto del manual queda guardado en el proyecto para que los redactores puedan citarlo. Se borra si cancelás la lectura, si reemplazás el documento o si se borra el proyecto. El consentimiento vale solo para este proyecto y se puede retirar cuando quieras. Retirarlo impide nuevos envíos; lo ya hecho se conserva con su fundamento."""


def estado_consentimiento(db, project_id: str) -> dict:
    """dado: hay un consentimiento guardado; vigente: además es de la versión actual del texto."""
    fila = db.execute("SELECT ia_consent_usuario, ia_consent_en, ia_consent_version FROM projects WHERE id = ?",
                      (project_id,)).fetchone()
    usuario, en, version = ((fila["ia_consent_usuario"], fila["ia_consent_en"], fila["ia_consent_version"])
                            if fila else (None, None, None))   # por nombre: en Postgres la fila es un dict
    dado = bool(usuario) and bool(version)
    return {"dado": dado, "vigente": dado and version == CONSENTIMIENTO_VERSION,
            "usuario": usuario, "en": en, "version": version}


def dar_consentimiento(db, project_id: str, usuario: str, version: str) -> bool:
    """False (sin guardar) si la versión no es la del texto vigente."""
    if version != CONSENTIMIENTO_VERSION:
        return False
    db.execute("UPDATE projects SET ia_consent_usuario = ?, ia_consent_en = ?, ia_consent_version = ? WHERE id = ?",
               (usuario, datetime.now(timezone.utc).isoformat(), version, project_id))
    return True


def retirar_consentimiento(db, project_id: str) -> None:
    db.execute("UPDATE projects SET ia_consent_usuario = NULL, ia_consent_en = NULL, ia_consent_version = NULL "
               "WHERE id = ?", (project_id,))


# ------------------------------------------------------------------ categoría GAMP vigente
def normalizar_gamp(valor):
    """«GAMP 4», «4», «Cat 4», «gamp4» -> «GAMP 4». Fuera de 1/3/4/5 (o ilegible) -> None."""
    if valor is None:
        return None
    m = re.fullmatch(r"\s*(?:gamp|cat(?:egor[ií]a)?)?\s*(\d)\s*", str(valor), re.IGNORECASE)
    if not m or m.group(1) not in ("1", "3", "4", "5"):
        return None
    return f"GAMP {m.group(1)}"


def valor_vigente(crudo):
    """Lo que cuenta como categoría en vigor para un valor guardado: «GAMP N» si se normaliza; si no, el texto heredado
    recortado tal cual (una categoría ilegible sigue siendo una categoría y no se pisa sin confirmar). Vacío -> None."""
    if crudo is None:
        return None
    texto = str(crudo).strip()
    if not texto:
        return None
    return normalizar_gamp(texto) or texto


def vista_bien_formada(vista, vigente) -> bool:
    """La categoría que el cliente dice haber visto: vacía, normalizable o igual a la vigente (texto heredado incluido)."""
    return valor_vigente(vista) is None or normalizar_gamp(vista) is not None or valor_vigente(vista) == vigente


def categoria_de_pantalla(sys_info):
    """Categoría GAMP que trae la pantalla en `systemInfo` (sin decisión registrada): `categoriaGamp` y, si no sirve,
    `gampCategory`/`gamp_category`. Solo vale un texto: se recorta; vacío o de otro tipo (número, lista, objeto) no cuenta.
    Se normaliza a «GAMP N» si se reconoce; si no, queda el texto recortado tal cual. Sin nada utilizable -> None."""
    if not isinstance(sys_info, dict):
        return None
    for clave in ("categoriaGamp", "gampCategory", "gamp_category"):
        crudo = sys_info.get(clave)
        if isinstance(crudo, str) and crudo.strip():
            return normalizar_gamp(crudo) or crudo.strip()
    return None


def _snapshot_como_dict(snapshot):
    if isinstance(snapshot, (str, bytes)):
        try:
            snapshot = json.loads(snapshot)
        except (ValueError, TypeError):
            return {}
    return snapshot if isinstance(snapshot, dict) else {}


def categoria_en_vigor(columna, origen, snapshot):
    """LA categoría vigente (la que ven las rutas de los agentes). Con decisión registrada (`origen` no nulo) manda la columna.
    Sin decisión manda lo que la pantalla tiene en el snapshot guardado (`systemInfo.categoriaGamp`, normalizado con las
    reglas de `categoria_de_pantalla` y `valor_vigente`): la sincronización por diferencias de antes no escribía la columna.
    Sin snapshot, o sin categoría en él, se cae a la columna. `snapshot` es el JSON guardado (texto) o ya leído (dict)."""
    if origen is None:
        en_pantalla = valor_vigente(categoria_de_pantalla(_snapshot_como_dict(snapshot).get("systemInfo")))
        if en_pantalla is not None:
            return en_pantalla
    return valor_vigente(columna)


def categoria_vigente(db, project_id: str, fila=None) -> dict:
    """Solo lectura: la categoría en vigor y su decisión. No toca la base. Con `fila` (una fila de `projects` que ya
    trae gamp_category, gamp_origen, gamp_decidida_por, gamp_decidida_en y snapshot_json, leída en este mismo pedido)
    no vuelve a leer el proyecto."""
    if fila is None:
        fila = db.execute("SELECT gamp_category, gamp_origen, gamp_decidida_por, gamp_decidida_en, snapshot_json "
                          "FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not fila:
        return {"vigente": None, "origen": None, "decidida_por": None, "decidida_en": None}
    return {"vigente": categoria_en_vigor(fila["gamp_category"], fila["gamp_origen"], fila["snapshot_json"]),
            "origen": fila["gamp_origen"], "decidida_por": fila["gamp_decidida_por"], "decidida_en": fila["gamp_decidida_en"]}


def leer_categoria_alineada(db, project_id: str):
    """Para las rutas que deciden o cambian la categoría, DENTRO de su transacción y antes de evaluar el cambio. Devuelve
    (existe, columna): el valor CRUDO de la columna después de alinearla. Sin decisión y con la columna distinta de la
    categoría en vigor (la que la pantalla ya tenía en el snapshot), la columna se pone primero en línea con un UPDATE
    condicionado a que siga sin decisión y con el mismo snapshot_rev que se leyó; así el comparar-y-escribir de `escribir_categoria` compara el valor real
    guardado y lo que se audita como «anterior» es lo que la persona veía. Con decisión no cambia nada."""
    fila = db.execute("SELECT gamp_category, gamp_origen, snapshot_json, snapshot_rev FROM projects WHERE id = ?",
                      (project_id,)).fetchone()
    if not fila:
        return False, None
    columna = fila["gamp_category"]
    if fila["gamp_origen"] is None:
        vigente = categoria_en_vigor(columna, None, fila["snapshot_json"])
        if vigente != valor_vigente(columna):
            # la condición vive en el propio SQL (vale igual en SQLite y Postgres): sin decisión Y con el mismo
            # snapshot que se leyó; si un guardado por diferencias se coló en medio, el UPDATE no escribe
            rev = fila["snapshot_rev"]
            if rev is None:
                db.execute("UPDATE projects SET gamp_category = ? WHERE id = ? AND gamp_origen IS NULL "
                           "AND snapshot_rev IS NULL", (vigente, project_id))
            else:
                db.execute("UPDATE projects SET gamp_category = ? WHERE id = ? AND gamp_origen IS NULL "
                           "AND snapshot_rev = ?", (vigente, project_id, rev))
            # se relee: si una decisión se coló entre la lectura y la alineación, el UPDATE no escribió y manda la columna
            fila = db.execute("SELECT gamp_category FROM projects WHERE id = ?", (project_id,)).fetchone()
            columna = fila["gamp_category"] if fila else None
    return True, columna


def aplicar_categoria_a_snapshot(snapshot: dict, categoria) -> None:
    """Pone la categoría del servidor en `systemInfo.categoriaGamp` del snapshot (y en `gampCategory` si esa clave ya
    existe). Crea `systemInfo` si falta. Con categoría None no toca nada. No muta el `systemInfo` que traía: lo copia."""
    if categoria is None:
        return
    info = snapshot.get("systemInfo")
    info = dict(info) if isinstance(info, dict) else {}
    info["categoriaGamp"] = categoria
    if "gampCategory" in info:
        info["gampCategory"] = categoria
    snapshot["systemInfo"] = info


# ------------------------------------------------------------------ no pisar una categoría decidida
MOTIVO_MIN, MOTIVO_MAX = 10, 500


def rechazo_categoria_cambio(vigente) -> dict:
    return {"ok": False, "reason": "categoria_cambio", "vigente": vigente,
            "error": "La categoría del proyecto cambió mientras la mirabas. Revisala y volvé a intentar."}


def evaluar_cambio(vigente, nueva, *, vista, confirmar, motivo):
    """Decide si se puede escribir `nueva` sobre `vigente` (`valor_vigente` de lo guardado; `nueva` es «GAMP N»).
    None = se puede escribir; si no, (estado HTTP, cuerpo). `vista` es lo que el cliente dice haber visto.
    Orden: (1) lo visto ya no es lo vigente; (2) no hay nada que pisar o es la misma; (3) falta confirmación o motivo."""
    if valor_vigente(vista) != vigente:
        return 409, rechazo_categoria_cambio(vigente)
    if vigente is None or vigente == nueva:
        return None
    largo = len(motivo.strip()) if isinstance(motivo, str) else 0
    if confirmar is not True or not (MOTIVO_MIN <= largo <= MOTIVO_MAX):
        return 409, {"ok": False, "reason": "requiere_confirmacion", "vigente": vigente, "nueva": nueva,
                     "error": f"El proyecto ya tiene la categoría {vigente}. Cambiarla exige confirmarlo y un motivo "
                              f"de {MOTIVO_MIN} a {MOTIVO_MAX} caracteres."}
    return None


def escribir_categoria(db, project_id: str, nueva: str, origen: str, usuario: str, *, anterior) -> bool:
    """Comparar y escribir: escribe la categoría, de dónde salió, quién la decidió y cuándo SOLO si lo guardado sigue
    siendo `anterior` (el valor CRUDO que quien llama leyó dentro de su transacción: NULL, vacío, «GAMP N» o texto heredado).
    Devuelve True si escribió; False (sin cambiar nada) si otro la cambió entre la lectura y la escritura, y entonces quien
    llama debe deshacer su transacción. Es lo que hace valer «no pisar» también en Postgres, donde BEGIN no bloquea.
    Quien llama ya evaluó el cambio y audita."""
    ahora = datetime.now(timezone.utc)
    # Comparación segura con NULL y válida en SQLite y Postgres (con `= NULL` no se actualizaría nunca)
    valores = (nueva, origen, usuario, ahora.isoformat(), ahora.timestamp(), project_id)
    if anterior is None:
        cur = db.execute("UPDATE projects SET gamp_category = ?, gamp_origen = ?, gamp_decidida_por = ?, "
                         "gamp_decidida_en = ?, updated_at = ? WHERE id = ? AND gamp_category IS NULL", valores)
    else:
        cur = db.execute("UPDATE projects SET gamp_category = ?, gamp_origen = ?, gamp_decidida_por = ?, "
                         "gamp_decidida_en = ?, updated_at = ? WHERE id = ? AND gamp_category = ?", (*valores, anterior))
    return cur.rowcount == 1
