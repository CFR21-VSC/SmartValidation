"""Contrato del clasificador: valida lo que entra, arma el esquema y valida lo que devuelve el modelo."""
import json
import re

from . import config


class ErrorContrato(Exception):
    """Entrada inválida. El mensaje nunca repite el texto recibido."""

    def __init__(self, campo: str, mensaje: str):
        super().__init__(mensaje)
        self.campo = campo
        self.mensaje = mensaje


def validar_entrada(descripcion) -> str:
    campo = "descripcion_sistema"
    if not isinstance(descripcion, str):
        raise ErrorContrato(campo, "La descripción del sistema debe ser un texto.")
    if "\x00" in descripcion:
        raise ErrorContrato(campo, "La descripción del sistema contiene caracteres no permitidos.")
    texto = descripcion.strip()
    if len(texto) < config.DESCRIPCION_MIN:
        raise ErrorContrato(campo, f"La descripción del sistema es muy corta (mínimo {config.DESCRIPCION_MIN} caracteres).")
    if len(texto) > config.DESCRIPCION_MAX:
        raise ErrorContrato(campo, f"La descripción del sistema es muy larga (máximo {config.DESCRIPCION_MAX} caracteres).")
    return texto


def esquema_salida(guia: dict) -> dict:
    # Sin minLength/maxLength/pattern: los largos los controla validar_salida.
    return {
        "type": "object",
        "properties": {
            "respuestas": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "pregunta_id": {"type": "string", "enum": [p["id"] for p in guia["preguntas"]]},
                        "opcion": {"type": "string"},
                        "fundamento": {"type": "string"},
                        "cita": {"type": "string"},
                    },
                    "required": ["pregunta_id", "opcion", "fundamento", "cita"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["respuestas"],
        "additionalProperties": False,
    }


_PALABRA = re.compile(r"[^\W_]+")


def _normalizar(texto: str) -> str:
    return " ".join(texto.split()).lower()


def _cita_sustancial(cita_norm: str) -> bool:
    return len(cita_norm) >= config.CITA_MIN and len(_PALABRA.findall(cita_norm)) >= config.CITA_MIN_PALABRAS


def validar_salida(texto: str, guia: dict, descripcion: str) -> tuple[dict, list[str]]:
    try:
        datos = json.loads(texto)
    except (ValueError, TypeError):
        return {}, ["json"]
    if not isinstance(datos, dict) or not isinstance(datos.get("respuestas"), list):
        return {}, ["json"]

    por_id = {p["id"]: p for p in guia["preguntas"]}
    descripcion_norm = _normalizar(descripcion)
    vistas: set = set()
    validas: dict = {}
    fallidos: list = []

    def fallar(etiqueta):
        if etiqueta not in fallidos and len(fallidos) < config.MAX_CAMPOS_FALLIDOS:
            fallidos.append(etiqueta)

    for fila in datos["respuestas"]:
        qid = fila.get("pregunta_id") if isinstance(fila, dict) else None
        if not isinstance(qid, str) or qid not in por_id:
            fallar("respuestas[?]")   # nunca se copia lo que mandó el modelo: la etiqueta viaja al reintento, al cliente y a la base
            continue
        if qid in vistas:
            fallar(f"respuestas[{qid}]")
            continue
        vistas.add(qid)

        pregunta = por_id[qid]
        opciones = ({o["valor"] for o in pregunta["opciones"]} if pregunta["tipo"] == "opcion"
                    else {"si", "no"}) | {"sin_dato"}
        opcion, fundamento, cita = fila.get("opcion"), fila.get("fundamento"), fila.get("cita")
        malos = []
        if not isinstance(opcion, str) or opcion not in opciones:
            malos.append("opcion")
        # Con sin_dato no hay nada que fundamentar (causa de los reintentos de la corrida del 2026-12-08: el modelo
        # dejaba el fundamento vacío en las preguntas que no aplican): puede ir vacío, pero sigue siendo un texto acotado.
        # Toda otra respuesta exige fundamento y, abajo, cita textual verificada (D-003).
        if not isinstance(fundamento, str) or len(fundamento.strip()) > config.FUNDAMENTO_MAX:
            malos.append("fundamento")
        elif not fundamento.strip() and opcion != "sin_dato":
            malos.append("fundamento")
        if not isinstance(cita, str):
            malos.append("cita")
        else:
            c = cita.strip()
            if len(c) > config.CITA_MAX:
                malos.append("cita")
            elif "opcion" not in malos:
                if opcion == "sin_dato":
                    if c:
                        malos.append("cita")
                else:
                    c_norm = _normalizar(c)
                    if not _cita_sustancial(c_norm) or c_norm not in descripcion_norm:
                        malos.append("cita")
        for campo in malos:
            fallar(f"respuestas[{qid}].{campo}")
        if not malos:
            validas[qid] = {"pregunta_id": qid, "opcion": opcion, "fundamento": fundamento.strip(), "cita": cita.strip()}

    for qid in por_id:
        if qid not in vistas:
            fallar(f"respuestas[{qid}]")
    return validas, fallidos
