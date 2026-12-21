"""Redactor de FRS: contrato con el modelo, mensaje y verificacion de lo que devuelve (una llamada por tanda).

El modelo devuelve requisitos sueltos (funcionales, de interfaz, de desempeño y de manejo de errores), cada uno con los URS de la tanda
que lo originan y, si hace falta, con su respaldo documental. Este modulo los verifica contra el URS guardado y las fuentes (URS de la
tanda, cifras y valores tecnicos literales, protocolo con origen, sin ids ni normas) y descarta lo que no pasa, contando por motivo.
Numerar, heredar tipo y criticidad, calcular y armar el documento es del codigo (redactor_frs_documento). Los datos de las fuentes van
al modelo saneados y delimitados como dato, nunca como instruccion. Ningun mensaje, motivo ni error copia texto de las fuentes ni del
modelo. Reutiliza (sin editarlas) las funciones de verificacion de redactor_urs_modelo.
"""
import json
import os
import re
from types import SimpleNamespace

from . import lector_descripcion as ld, redactor_base_modelo as bm, redactor_frs_tandas as tf, redactor_frs_urs as fu_urs, versiones
from . import redactor_urs_modelo as um

AGENTE, TIPO = "redactor_frs", "FRS"
VERSION_INSTRUCCIONES, VERSION_VERIFICACION = "R-FRS-INS-0.1", "R-FRS-VER-0.1"
CLASES = ("funcional", "interfaz", "desempeno", "error")
TIPOS_ORIGEN = ("manual", "mapa", "ficha")
LARGO_TEXTO, LARGO_ROTULO, LARGO_NOTIFICACION, LARGO_PROTOCOLO = (20, 300), (5, 120), (10, 200), (2, 60)
URS_MAX, ORIGENES_MAX = 5, 3
MOTIVOS_DESCARTE = ("forma", "clase", "campos_de_clase", "largo", "urs_inexistente", "urs_fuera_de_alcance", "urs_fuera_de_tanda", "ref_inexistente",
                    "ref_fuera_de_tanda", "cifra_sin_origen", "valor_tecnico_sin_origen", "protocolo_sin_origen", "desempeno_sin_cifra",
                    "contiene_id", "norma_citada", "duplicado")
GRUPOS = {"interfaz": "Interfaces", "desempeno": "Desempeño", "error": "Errores y excepciones"}
LARGO_POR_CLASE = {c: LARGO_TEXTO for c in CLASES}

_RUTA_PROMPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "redactor_frs.sistema.txt")
_DELIMITADOR = re.compile(r"<\s*/?\s*(tanda|urs|fuente_urs|fuente|item|cita|paso|interfaz|roles|hlra|funcion|sistema|gamp)\b", re.IGNORECASE)
_CLAVES = frozenset(("clase", "texto", "urs_origen", "origenes", "protocolo", "rotulo", "notificacion"))
_CLAVES_ORIGEN = frozenset(("tipo", "ref"))
_CLAVES_CAMPOS = frozenset(("urs_origen", "protocolo", "rotulo", "notificacion"))
_RE_ID_PROPIO = re.compile(r"\b(?:ALG-?\d|FRS-IF\b|FRS-\d)", re.IGNORECASE)
_RE_CAMEL = re.compile(r"\b[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+\b")
_RE_SNAKE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")
_RE_PRODUCTO_VERSION = re.compile(r"\b[A-Z][A-Za-z]+\s?\d+(?:\.\d+)+")
_RE_ACENTO_GRAVE = re.compile(r"`([^`]{1,80})`")
_RE_PUERTO = re.compile(r":\d{2,5}\b")
_RE_INTERFAZ_REF = re.compile(r"interfaces\.\d{1,3}", re.ASCII)


def texto_sistema() -> str:
    with open(_RUTA_PROMPT, encoding="utf-8") as f:
        return f.read().rstrip("\n")


def huella_instrucciones() -> str:
    return versiones.huella_texto(texto_sistema())


def huella_verificacion() -> str:
    """Cubre el esquema, los parametros y este archivo."""
    with open(os.path.abspath(__file__), encoding="utf-8") as f:
        parametros = json.dumps([LARGO_TEXTO, LARGO_ROTULO, LARGO_NOTIFICACION, LARGO_PROTOCOLO, URS_MAX, ORIGENES_MAX, um.SIMILITUD_DUPLICADO])
        return versiones.huella_texto(json.dumps(esquema_salida(), sort_keys=True) + parametros + f.read())


def versiones_vigentes() -> dict:
    return {"instrucciones": versiones.pieza(VERSION_INSTRUCCIONES, huella_instrucciones()),
            "verificacion": versiones.pieza(VERSION_VERIFICACION, huella_verificacion())}


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": sorted(props), "additionalProperties": False}


def esquema_salida() -> dict:
    """Sin uniones (ningun tipo anulable ni anyOf) y con cada objeto repetido definido una sola vez en `$defs` y referenciado: el
    proveedor real rechazo por «gramatica demasiado grande» un esquema con el objeto de origen repetido en linea (2026-12-21).
    Todas las claves son obligatorias; las que no corresponden a la clase van como cadena vacia."""
    cad = {"type": "string"}
    origen = _obj({"tipo": {"type": "string", "enum": list(TIPOS_ORIGEN)}, "ref": cad})
    requisito = _obj({"clase": {"type": "string", "enum": list(CLASES)}, "texto": cad, "urs_origen": {"type": "array", "items": cad},
                      "origenes": {"type": "array", "items": {"$ref": "#/$defs/origen"}}, "protocolo": cad, "rotulo": cad, "notificacion": cad})
    return {"type": "object", "properties": {"requisitos": {"type": "array", "items": {"$ref": "#/$defs/requisito"}}},
            "required": ["requisitos"], "additionalProperties": False, "$defs": {"origen": origen, "requisito": requisito}}


# ── Mensaje ──────────────────────────────────────────────────────────────

def _san(t) -> str:
    """Una linea sin caracteres de formato ni de control y con los delimitadores del mensaje (los del URS y los propios) neutralizados."""
    plano = um._sanear(t)
    return _DELIMITADOR.sub(lambda m: "‹" + m.group(0)[1:], plano)


def _attr(t) -> str:
    return re.sub(r'["<>&]', "", _san(t))


def mensaje_usuario(tanda: dict, paquete: dict) -> str:
    """El mensaje de una tanda. No lleva tipo ni criticidad de los URS (los hereda el codigo)."""
    ctx = tf.contexto_de_tanda(tanda, paquete)
    s = paquete["sistema"]
    partes = [f'<tanda id="{_attr(tanda["id"])}" clase="{_attr(tanda["clase"])}" grupo="{_attr(tanda["grupo"])}">',
              "<sistema>\n" + "\n".join(f"{k}: {_san(s.get(k))}" for k in ("nombre", "version", "cliente", "proveedor") if s.get(k)) + "\n</sistema>",
              f"<gamp>{_san(paquete['gamp'])}</gamp>"]
    for r in tf.urs_de_tanda(tanda, paquete):
        partes.append(f'<urs id="{_attr(r["id"])}">{_san(r["texto"])}</urs>')
        if r.get("fuente"):
            partes.append(f'<fuente_urs id="{_attr(r["id"])}">{_san(r["fuente"])}</fuente_urs>')
    por_ref = {i["ref"]: (d, i) for d in paquete.get("documentos") or [] for i in d["items"]}
    for d in paquete.get("documentos") or []:
        refs = [r for r in ctx["items"] if r in por_ref and por_ref[r][0] is d]
        if not refs:
            continue
        partes.append(f'<fuente codigo="{_attr(d["codigo"])}" sigla="{_attr(d["sigla"])}">')
        for r in refs:
            i = por_ref[r][1]
            cuerpo = [_san(i["nombre"]), _san(i["detalle"])]
            cuerpo += [f'<cita pagina="{um._pag(c.get("pagina"))}">{_san(c["cita"])}</cita>' for c in i["citas"]]
            partes.append(f'<item ref="{_attr(r)}" tipo="{_attr(i["tipo"])}" seccion="{_attr(i["seccion"])}" '
                          f'pagina="{um._pag(i.get("pagina"))}">\n' + "\n".join(cuerpo) + "\n</item>")
        partes.append("</fuente>")
    pasos = {p["id"]: p for p in (paquete.get("mapa") or {}).get("pasos") or []}
    for pid in ctx["pasos"]:
        p = pasos[pid]
        partes.append(f'<paso id="{_attr(pid)}">' + "; ".join(f"{k}: {_san(p[k])}" for k in ("proceso", "quien", "donde", "dato") if p.get(k))
                      + "</paso>")
    ficha = paquete.get("ficha") or {}
    for i in ficha.get("interfaces") or []:
        if i["ref"] in ctx["interfaces"]:
            partes.append(f'<interfaz ref="{_attr(i["ref"])}">' + "; ".join(f"{k}: {_san(i[k])}" for k in ("nombre", "sentido", "datos", "situacion")
                                                                            if i.get(k)) + "</interfaz>")
    if ctx["roles"]:
        partes.append("<roles>" + "; ".join(_san(r.get("rol")) + (f" ({r['cantidad']})" if isinstance(r.get("cantidad"), int) else "")
                                            for r in ficha["roles_usuarios"] if r.get("rol")) + "</roles>")
    funciones = {f["ref"]: f for f in (paquete.get("hlra") or {}).get("funciones") or []}
    if ctx["hlra"]:
        partes.append("<hlra>" + "".join(f'<funcion ref="{_attr(r)}">{_san(funciones[r]["funcion"])}</funcion>' for r in ctx["hlra"]) + "</hlra>")
    partes.append("</tanda>")
    return "\n".join(partes)


def estimar(paquete: dict, tandas: list, modelo=None, saldo_usd=None) -> dict:
    return bm.estimar_generico(SimpleNamespace(agente=AGENTE, mensaje_usuario=mensaje_usuario), paquete, tandas, modelo, saldo_usd)
