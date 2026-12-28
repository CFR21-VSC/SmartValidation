"""Redactor del Plan de Validacion (VP): contrato con el modelo, mensaje y verificacion de lo que devuelve (una sola tanda).

El modelo solo escribe el proposito, el alcance (incluido y excluido) y la justificacion de la estrategia, citando fuentes; este modulo
descarta lo que no pasa, contando por motivo, y suma por codigo las filas de responsabilidades y de cronograma que la persona completa
(sin nombres ni fechas inventados). Los datos de las fuentes van al modelo saneados y delimitados como dato. Ningun motivo ni error copia
texto de las fuentes ni del modelo.
"""
import json
import os
import re
from types import SimpleNamespace

from . import config, lector_descripcion as ld, redactor_base_modelo as bm, redactor_hlra_modelo as hm, redactor_urs_modelo as um, versiones
from . import nombres_documentos
from . import redactor_afirmaciones as af, redactor_vp_fuentes as fv

AGENTE, TIPO = "redactor_vp", "VP"
VERSION_INSTRUCCIONES, VERSION_VERIFICACION = "R-VP-INS-0.1", "R-VP-VER-0.1"
CLASES_MODELO = ("proposito", "alcance_incluido", "alcance_excluido", "estrategia")
CLASES = CLASES_MODELO + ("responsable", "cronograma")
GRUPOS = {"proposito": "Propósito", "alcance_incluido": "Alcance incluido", "alcance_excluido": "Alcance excluido",
          "estrategia": "Justificación de la estrategia", "responsable": "Responsabilidades", "cronograma": "Cronograma"}
TOPES = {"proposito": 2, "alcance_incluido": 6, "alcance_excluido": 6, "estrategia": 4}
LARGO_PARRAFO, LARGO_ALCANCE, LARGO_FIJO, LARGO_DATO = (40, 500), (20, 300), (20, 300), 120
LARGO_POR_CLASE = {"proposito": LARGO_PARRAFO, "estrategia": LARGO_PARRAFO, "alcance_incluido": LARGO_ALCANCE,
                   "alcance_excluido": LARGO_ALCANCE, "responsable": LARGO_FIJO, "cronograma": LARGO_FIJO}
ORIGENES_MAX = 4
CAMPOS_EDITABLES = ("nombre", "fecha")
EDITABLES_POR_CLASE = {"responsable": ("nombre",), "cronograma": ("fecha",)}
# «GAMP 5» a secas nombra la guia; «GAMP 3», «GAMP 4» y «categoria N» nombran la categoria del sistema
_RE_GAMP = re.compile(r"(?:\bcategor[ií]a\s*(?:GAMP\s*)?|\bGAMP\s+(?:categor[ií]a\s*)?(?=[34]\b))(\d)", re.IGNORECASE)
_RE_ID_H = re.compile(r"\b(?:H|FC|INC|EXC|PROC|EST)-?\d{1,3}\b")
_RE_DELIMITADOR = re.compile(r"<\s*/?\s*(tanda|sistema|gamp|sin_documentos|item|fuentes)\b", re.IGNORECASE)
_RUTA_PROMPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "redactor_vp.sistema.txt")
_RUTA_CATALOGO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "redactor_vp_catalogo.json")


def catalogo() -> dict:
    with open(_RUTA_CATALOGO, encoding="utf-8") as f:
        cat = json.load(f)
    # «{SIGLA}» al principio de una definicion es el nombre del documento en la lista unica
    cat["definiciones"] = [[t, d.replace("{%s}" % t, nombres_documentos.es(t)) if "{" in d else d] for t, d in cat["definiciones"]]
    return cat


def texto_sistema() -> str:
    with open(_RUTA_PROMPT, encoding="utf-8") as f:
        return f.read().rstrip("\n")


def huella_instrucciones() -> str:
    return versiones.huella_texto(texto_sistema())


def huella_verificacion() -> str:
    """Cubre el esquema, los catalogos, este archivo y las reglas de autoverificacion."""
    with open(os.path.abspath(__file__), encoding="utf-8") as f:
        codigo = f.read()
    with open(_RUTA_CATALOGO, encoding="utf-8") as f:
        fijos = f.read()
    return versiones.huella_texto(json.dumps(esquema_salida(), sort_keys=True) + codigo + fijos + af.texto_de_verificacion("vp"))


def versiones_vigentes() -> dict:
    return {"instrucciones": versiones.pieza(VERSION_INSTRUCCIONES, huella_instrucciones()),
            "verificacion": versiones.pieza(VERSION_VERIFICACION, huella_verificacion())}


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": sorted(props), "additionalProperties": False}


def esquema_salida(calificado: bool = False) -> dict:
    """Los objetos repetidos (origen y afirmacion) van en `$defs`."""
    origen = _obj({"tipo": {"type": "string", "enum": list(fv.TIPOS_UNIDAD)}, "ref": {"type": "string"}})
    afirmacion = _obj({"texto": {"type": "string"}, "origenes": {"type": "array", "items": {"$ref": "#/$defs/origen"}}})
    esquema = _obj({c: {"type": "array", "items": {"$ref": "#/$defs/afirmacion"}} for c in CLASES_MODELO})
    esquema["$defs"] = {"origen": origen, "afirmacion": afirmacion}
    return esquema


# ── Mensaje ──────────────────────────────────────────────────────────────

def _san(t) -> str:
    return _RE_DELIMITADOR.sub(lambda m: "‹" + m.group(0)[1:], um._sanear(t))


def _attr(t) -> str:
    return re.sub(r'["<>&]', "", _san(t))


def siglas_que_no_aplican(paquete: dict) -> frozenset:
    """Documentos que el HLRA guardado marca «No aplica»."""
    fuera = {d["sigla"] for d in paquete.get("documentos_hlra") or [] if af.norm(d["estado"]) == "no aplica"}
    if "PPQ" in fuera:
        fuera |= {"IPQ", "RPQ", "PQ"}
    return frozenset(fuera)


def mensaje_usuario(tanda: dict, paquete: dict) -> str:
    s = paquete["sistema"]
    partes = [f'<tanda id="{_attr(tanda["id"])}">',
              "<sistema>\n" + "\n".join(f"{k}: {_san(s.get(k))}" for k in ("nombre", "version", "cliente", "proveedor") if s.get(k))
              + "\n</sistema>",
              f"<gamp>{_san(paquete['gamp'])}</gamp>",
              f"<sin_documentos>{', '.join(sorted(siglas_que_no_aplican(paquete))) or 'ninguno'}</sin_documentos>"]
    pedidos = {tuple(x) for x in tanda["items"]}
    partes.append("<fuentes>")
    for u in paquete["unidades"]:
        if (u["tipo"], u["ref"]) in pedidos:
            partes.append(f'<item tipo="{_attr(u["tipo"])}" ref="{_attr(u["ref"])}">{_san(u["texto"])}</item>')
    partes += ["</fuentes>", "</tanda>"]
    return "\n".join(partes)


def estimar(paquete: dict, tandas_: list, modelo=None, saldo_usd=None) -> dict:
    return bm.estimar_generico(SimpleNamespace(agente=AGENTE, mensaje_usuario=mensaje_usuario), paquete, tandas_, modelo, saldo_usd)


def tandas(paquete: dict, existentes=None) -> list:
    return [{"id": "T01", "clase": "vp", "grupo": "VP", "items": [[u["tipo"], u["ref"]] for u in paquete["unidades"]], "pasos": [],
             "existentes": []}]


def verificar_particion(tandas_: list, paquete: dict) -> None:
    refs = [(u["tipo"], u["ref"]) for u in paquete["unidades"]]
    if len(tandas_) != 1 or sorted(tuple(x) for x in tandas_[0].get("items") or []) != sorted(refs) or len(set(refs)) != len(refs):
        raise ValueError("particion invalida")


# ── Verificacion ─────────────────────────────────────────────────────────

def unidades_por_clave(paquete: dict) -> dict:
    return {(u["tipo"], u["ref"]): u for u in paquete.get("unidades") or []}


def base_de_origenes(origenes: list, paquete: dict) -> str:
    """El texto de las fuentes citadas, mas la categoria GAMP y el nombre y la version del sistema (datos de todo el plan)."""
    u = unidades_por_clave(paquete)
    s = paquete["sistema"]
    fijo = f"GAMP {paquete['gamp']} {s.get('nombre', '')} {s.get('version', '')}"
    return " ".join([fijo] + [u[(o.get("tipo"), o.get("ref"))]["texto"] for o in origenes or [] if (o.get("tipo"), o.get("ref")) in u])


def permitidos(paquete: dict) -> list:
    return [str(paquete["sistema"].get("nombre") or ""), "IRO", "CAPA", "NCR"]


def gamp_contradicho(texto: str, paquete: dict) -> bool:
    return any(n != str(paquete["gamp"]) for n in _RE_GAMP.findall(str(texto)))


def motivo_texto(texto, clase: str, origenes: list, paquete: dict):
    """Motivo cerrado por el que un texto de una afirmacion no vale, o None."""
    if not isinstance(texto, str) or ld._tiene_control(texto):
        return "forma"
    t = " ".join(texto.split())
    lo, hi = LARGO_POR_CLASE.get(clase, LARGO_ALCANCE)
    if not lo <= len(t) <= hi:
        return "largo"
    base = base_de_origenes(origenes, paquete)
    if gamp_contradicho(t, paquete):
        return "gamp_distinto"
    if um._RE_ID.search(t) or um._RE_GAP.search(t) or _RE_ID_H.search(t) or um.norma_sin_fuente(t, ""):
        return "id_o_norma"
    del_origen = um.figuras_de(base)
    if not all(any(n == n2 and (u is None or u == u2) for n2, u2 in del_origen) for n, u in um.figuras_de(t)):
        return "cifra_sin_origen"
    if af.tiene_juicio(t):
        return af.CODIGO_JUICIO
    if clase != "alcance_excluido" and set(hm.siglas_nombradas(t)) & siglas_que_no_aplican(paquete):
        return "documento_no_aplica"
    if af.terminos_sin_fuente(t, base, permitidos(paquete)):
        return "termino_sin_fuente"
    return None


def _forma(r) -> bool:
    return (isinstance(r, dict) and set(r) == {"texto", "origenes"} and isinstance(r["texto"], str) and isinstance(r["origenes"], list)
            and 1 <= len(r["origenes"]) <= ORIGENES_MAX
            and all(isinstance(o, dict) and set(o) == {"tipo", "ref"} and isinstance(o["tipo"], str) and isinstance(o["ref"], str)
                    for o in r["origenes"]))


def filas_de_codigo(paquete: dict) -> list:
    """Las filas de responsabilidades y de cronograma: las pone el codigo con los datos que faltan vacios. El unico nombre que se
    precarga es el dueno del proceso que la persona cargo en la ficha."""
    cat = catalogo()
    aplican = {d["sigla"] for d in paquete.get("documentos_hlra") or [] if af.norm(d["estado"]) != "no aplica"}
    out = []
    for r in cat["responsabilidades"]:
        nombre = paquete["sistema"].get("dueno_proceso", "") if r["rol"] == "Process Owner" else ""
        out.append({"clase": "responsable", "grupo": GRUPOS["responsable"], "texto": r["texto"], "origenes": [],
                    "campos": {"rol": r["rol"], "nombre": nombre}})
    for e in cat["etapas"]:
        documentos = [x for x in e["documentos"] if x in aplican]
        if documentos:
            out.append({"clase": "cronograma", "grupo": GRUPOS["cronograma"], "texto": e["texto"], "origenes": [],
                        "campos": {"etapa": e["etapa"], "documentos": ", ".join(documentos), "fecha": ""}})
    return out


def verificar(texto, tanda: dict, paquete: dict) -> dict:
    """{"forma_ok", "items": [item canonico sin id], "documento": {}, "descartados": {motivo: n}}."""
    vacio = {"forma_ok": False, "items": [], "documento": {}, "descartados": {}}
    try:
        crudo = json.loads(texto) if isinstance(texto, (str, bytes)) else texto
    except (ValueError, RecursionError):
        return vacio
    if not isinstance(crudo, dict) or set(crudo) != set(CLASES_MODELO) or any(not isinstance(crudo[c], list) for c in CLASES_MODELO):
        return vacio
    descartados: dict = {}
    conocidas = {tuple(x) for x in tanda["items"]}
    items = []

    def descartar(motivo, n=1):
        descartados[motivo] = descartados.get(motivo, 0) + n

    for clase in CLASES_MODELO:
        aceptados, vistos = [], []
        for r in crudo[clase]:
            if not _forma(r):
                descartar("forma")
                continue
            origenes = [dict(o) for o in r["origenes"]]
            motivo = "ref_inexistente" if any((o["tipo"], o["ref"]) not in conocidas for o in origenes) else None
            motivo = motivo or motivo_texto(r["texto"], clase, origenes, paquete)
            if motivo:
                descartar(motivo)
                continue
            limpio = " ".join(r["texto"].split())
            if any(um._parecido(limpio, x) for x in vistos):
                descartar("duplicado")
                continue
            vistos.append(limpio)
            aceptados.append({"clase": clase, "grupo": GRUPOS[clase], "texto": limpio, "campos": {}, "origenes": origenes})
        if len(aceptados) > TOPES[clase]:
            descartar("largo", len(aceptados) - TOPES[clase])
        items += aceptados[:TOPES[clase]]
    if not items:
        return {**vacio, "descartados": descartados}
    items += filas_de_codigo(paquete)
    for it in items:
        it["tanda"] = tanda["id"]
    return {"forma_ok": True, "items": items, "documento": {}, "descartados": descartados}


def verificar_texto_editado(texto, item: dict, tanda: dict, paquete: dict):
    clase = item.get("clase")
    if clase in CLASES_MODELO:
        return motivo_texto(texto, clase, item.get("origenes") or [], paquete)
    if not isinstance(texto, str) or ld._tiene_control(texto):
        return "forma"
    t = " ".join(texto.split())
    if not LARGO_FIJO[0] <= len(t) <= LARGO_FIJO[1]:
        return "largo"
    if um._RE_ID.search(t) or um.norma_sin_fuente(t, ""):
        return "id_o_norma"
    return None


def verificar_campos_editados(campos, item: dict, tanda: dict, paquete: dict):
    """El nombre o la fecha que escribe la persona: corto, de una linea, y solo en la clase que lo tiene."""
    if not isinstance(campos, dict) or not campos or any(not isinstance(v, str) or ld._tiene_control(v) for v in campos.values()):
        return "forma"
    if any(k not in EDITABLES_POR_CLASE.get(item.get("clase"), ()) for k in campos):
        return "campos_de_clase"
    return "largo" if any(len(v) > LARGO_DATO for v in campos.values()) else None


def repetidos(items: list, previos, existentes, previas=()) -> tuple:
    """Una sola tanda: los duplicados ya se descartaron en verificar()."""
    return items, {}
