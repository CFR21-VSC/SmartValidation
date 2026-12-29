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
from . import redactor_afirmaciones as af, redactor_urs_documento as udo, redactor_urs_modelo as um
from . import config, lector_lecturas, redactor_frs_raices as rz

AGENTE, TIPO = "redactor_frs", "FRS"
VERSION_INSTRUCCIONES, VERSION_VERIFICACION = "R-FRS-INS-0.14", "R-FRS-VER-0.40"
CLASE_REGLA = "regla"          # un calculo o una regla de decision del sistema, con nombre, entradas y resultado
CLASES = ("funcional", "interfaz", "desempeno", "error", CLASE_REGLA)
TIPOS_ORIGEN = ("manual", "mapa", "ficha", "pagina")
ORIGENES_DE_REGLA = ("pagina", "manual")          # sin una de estas fuentes no hay regla: nunca se inventa la logica
LARGO_TEXTO, LARGO_ROTULO, LARGO_NOTIFICACION, LARGO_PROTOCOLO = (20, 300), (5, 120), (10, 200), (2, 60)
LARGO_TEXTO_REGLA, LARGO_ENTRADAS, LARGO_RESULTADO = (20, 600), (10, 300), (10, 300)
URS_MAX, ORIGENES_MAX = 8, 3
# Dos reglas son la misma si salen del mismo lugar y dicen lo mismo. Ante la duda no se unen: perder una regla distinta es peor que repetir una.
MOTIVO_REGLA_UNIDA = "regla_repetida_unida"
REGLA_RAICES_COMUNES = 0.85            # de las raices del texto corto, cuantas tiene que tener el largo para darlo por contenido
# lo que el texto normalizado pierde o las raices no ven, y cambia la regla
_RE_SIMBOLOS = re.compile(r"[<>≤≥≠=+×÷*/^√±%]")
_NEGACIONES = frozenset(("no", "sin", "nunca", "ni", "excepto", "salvo"))
_OPERACIONES = ("promedi", "median", "desvi", "suma", "resta", "multipli", "divid", "divisi", "maxim", "minim", "acept", "rechaz", "aprob",
                "aprueb", "mayor", "menor", "super", "inferi", "antes", "despues", "aument", "disminu", "bloque", "desbloque", "habilit",
                "inhabilit")
# Un URS que no se resuelve con una funcion del sistema se cierra con un destino: lo propone el modelo y lo confirma una persona.
CLASE_SIN_FUNCION = "sin_funcion"
DESTINOS = {"procedimiento": "Procedimiento operativo", "infraestructura": "Infraestructura (se evalúa en el IRA)",
            "proveedor": "Proveedor (acuerdo de servicio o documentación)"}
_CLAVES_DESTINO = frozenset(("urs", "destino"))
_CLAVES_CAMPOS_DESTINO = frozenset(("urs_origen", "destino"))
# Un URS que trata de un calculo o de una decision que ninguna fuente describe: queda asentado, a la vista, para que una persona la pida o la defina.
CLASE_LOGICA = "logica_no_documentada"
_CLAVES_LOGICA = frozenset(("urs",))
_CLAVES_CAMPOS_LOGICA = frozenset(("urs_origen",))
MOTIVOS_DESCARTE = ("forma", "clase", "campos_de_clase", "largo", "urs_inexistente", "urs_fuera_de_alcance", "urs_fuera_de_tanda", "ref_inexistente",
                    "ref_fuera_de_tanda", "cifra_sin_origen", "valor_tecnico_sin_origen", "protocolo_sin_origen", "desempeno_sin_cifra",
                    "contiene_id", "norma_citada", "duplicado", "punto_sin_dos_fuentes", "punto_no_neutro", "juicio_de_aptitud", "demasiados_puntos", "duplica_interfaz",
                    "cita_no_literal", "citas_iguales", "sin_hecho_comun", "sin_magnitud_ni_sujeto_comun", "ya_declarado_en_urs", "destino_con_funcion", "item_citado_sin_lugar", "regla_sin_fuente", "logica_con_regla", "pagina_citada_sin_lugar",
                    "pagina_recortada", "fuera_de_modo_logica", "detalle_sin_fuente", "logica_ya_en_regla", "regla_repetida_unida")
GRUPOS = {"interfaz": "Interfaces", "desempeno": "Desempeño", "error": "Errores y excepciones", CLASE_REGLA: "Cálculos y reglas"}
LARGO_POR_CLASE = {**{c: LARGO_TEXTO for c in (*CLASES, *af.CLASES_DE_PUNTO)}, CLASE_REGLA: LARGO_TEXTO_REGLA}
CAMPOS_EDITABLES = ("protocolo", "rotulo", "notificacion", "entradas", "resultado")      # los que la persona puede corregir ademas del texto
EDITABLES_POR_CLASE = {"interfaz": ("protocolo",), "desempeno": ("rotulo",), "error": ("rotulo", "notificacion"),
                       CLASE_REGLA: ("rotulo", "entradas", "resultado")}

_RUTA_PROMPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "redactor_frs.sistema.txt")
_RUTA_PROMPT_Q = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "redactor_frs.calificado.txt")
_DELIMITADOR = re.compile(r"<\s*/?\s*(tanda|urs|fuente_urs|fuente|item|cita|paso|interfaz|roles|hlra|funcion|sistema|gamp|pagina)\b", re.IGNORECASE)
_CLAVES = frozenset(("clase", "texto", "urs_origen", "origenes", "protocolo", "rotulo", "notificacion", "entradas", "resultado"))
_CLAVES_ORIGEN = frozenset(("tipo", "ref"))
_CLAVES_PUNTO = frozenset(("texto", "hecho", "origenes"))
_CLAVES_ORIGEN_CITADO = frozenset(("tipo", "ref", "cita"))
LARGO_HECHO, LARGO_CITA = (3, 60), (8, 250)
_CLAVES_CAMPOS = frozenset(("urs_origen", "protocolo", "rotulo", "notificacion"))
_DETALLE = ("entradas", "resultado")          # en un funcional son opcionales: solo quedan si la fuente citada los dice
_CLAVES_CAMPOS_REGLA = _CLAVES_CAMPOS | set(_DETALLE)
_RE_ID_PROPIO = re.compile(r"\b(?:ALG-?\d|FRS-IF\b|FRS-\d)", re.IGNORECASE)
_RE_CAMEL = re.compile(r"\b[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+\b")
_RE_SNAKE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")
_RE_PRODUCTO_VERSION = re.compile(r"\b[A-Z][A-Za-z]+\s?\d+(?:\.\d+)+")
_RE_ACENTO_GRAVE = re.compile(r"`([^`]{1,80})`")
_RE_PUERTO = re.compile(r":\d{2,5}\b")
_RE_ACRONIMO = re.compile(r"\b[A-Z]{2,6}\b")
_RE_INTERFAZ_REF = re.compile(r"interfaces\.\d{1,3}", re.ASCII)


def texto_sistema() -> str:
    with open(_RUTA_PROMPT, encoding="utf-8") as f:
        return f.read().rstrip("\n")


def texto_sistema_calificado() -> str:
    """Lo que se suma a las instrucciones cuando el proyecto tiene varios procesos."""
    with open(_RUTA_PROMPT_Q, encoding="utf-8") as f:
        return f.read().rstrip("\n")


def huella_instrucciones() -> str:
    """Solo las instrucciones de siempre (lo que el modelo ve con un proceso); el apartado de varios procesos va en la verificacion."""
    return versiones.huella_texto(texto_sistema())


def huella_verificacion() -> str:
    """Cubre el esquema, los parametros y este archivo."""
    with open(os.path.abspath(__file__), encoding="utf-8") as f:
        parametros = json.dumps([LARGO_TEXTO, LARGO_ROTULO, LARGO_NOTIFICACION, LARGO_PROTOCOLO, URS_MAX, ORIGENES_MAX, um.SIMILITUD_DUPLICADO,
                                 LARGO_TEXTO_REGLA, LARGO_ENTRADAS, LARGO_RESULTADO, tf.PAGINAS_MAX_CAR, tf.PAGINA_MAX_CAR, tf.MARCA_RECORTE,
                                 tf.LOGICA_MAX_URS, tf.LOGICA_MAX_TANDAS, tf.LOGICA_AFINIDAD_MINIMA])
        return versiones.huella_texto(json.dumps(esquema_salida(), sort_keys=True) + parametros + texto_sistema_calificado() + f.read() + af.texto_de_verificacion("frs"))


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
                      "origenes": {"type": "array", "items": {"$ref": "#/$defs/origen"}}, "protocolo": cad, "rotulo": cad, "notificacion": cad,
                      "entradas": cad, "resultado": cad})
    origen_citado = _obj({"tipo": {"type": "string", "enum": list(TIPOS_ORIGEN)}, "ref": cad, "cita": cad})
    punto = _obj({"texto": cad, "hecho": cad, "origenes": {"type": "array", "items": {"$ref": "#/$defs/origen_citado"}}})
    sin_funcion = _obj({"urs": cad, "destino": {"type": "string", "enum": list(DESTINOS)}})
    logica = _obj({"urs": cad})
    return {"type": "object", "properties": {"requisitos": {"type": "array", "items": {"$ref": "#/$defs/requisito"}},
                                             "sin_funcion": {"type": "array", "items": {"$ref": "#/$defs/sin_funcion"}},
                                             CLASE_LOGICA: {"type": "array", "items": {"$ref": "#/$defs/logica_no_documentada"}},
                                             "contradicciones": {"type": "array", "items": {"$ref": "#/$defs/contradiccion"}}},
            "required": ["requisitos", "sin_funcion", CLASE_LOGICA, "contradicciones"], "additionalProperties": False,
            "$defs": {"origen": origen, "origen_citado": origen_citado, "requisito": requisito, "sin_funcion": sin_funcion,
                      CLASE_LOGICA: logica, "contradiccion": punto}}


# ── Mensaje ──────────────────────────────────────────────────────────────

def _san(t) -> str:
    """Una linea sin caracteres de formato ni de control y con los delimitadores del mensaje (los del URS y los propios) neutralizados."""
    plano = um._sanear(t)
    return _DELIMITADOR.sub(lambda m: "‹" + m.group(0)[1:], plano)


def _attr(t) -> str:
    return re.sub(r'["<>&]', "", _san(t))


def mensaje_usuario(tanda: dict, paquete: dict) -> str:
    """El mensaje de una tanda. No lleva tipo ni criticidad de los URS (los hereda el codigo)."""
    ctx = tf.contexto_de_tanda(tanda, paquete, por_citas=True)
    s = paquete["sistema"]
    modo = f' modo="{tf.MODO_LOGICA}"' if tanda.get("modo") == tf.MODO_LOGICA else ""
    partes = [f'<tanda id="{_attr(tanda["id"])}" clase="{_attr(tanda["clase"])}" grupo="{_attr(tanda["grupo"])}"{modo}>',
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
    for ref in ctx["paginas"]:          # el texto del manual es un dato no confiable: va saneado como los items y sin abrir ni cerrar bloques
        partes.append(f'<pagina ref="{_attr(ref)}">{_san(tf.pagina_de(paquete, ref)["texto"])}</pagina>')
    pasos = {p["id"]: p for p in (paquete.get("mapa") or {}).get("pasos") or []}
    for pid in ctx["pasos"]:
        p = pasos[pid]
        con_proceso = f' proceso="{_attr(p["proceso_codigo"])}"' if paquete.get("calificado") and p.get("proceso_codigo") else ""
        partes.append(f'<paso id="{_attr(pid)}"{con_proceso}>' + "; ".join(f"{k}: {_san(p[k])}" for k in ("proceso", "quien", "donde", "dato") if p.get(k))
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


def _largos_de_logica(paquete: dict, plan: list) -> list:
    """El largo maximo del mensaje de cada tanda de logica que podria hacer falta: todavia no se sabe que URS van a quedar sin logica, asi
    que se cuentan los de mensaje mas largo entre los que tienen paginas candidatas."""
    ids = [u for t in plan for u in t.get("items") or []]
    candidatas = tf.candidatas_de_logica(ids, paquete, tf.consultadas_por_urs(paquete, plan))
    por_id = fu_urs.por_id(paquete["urs"])
    largos = sorted(candidatas, key=lambda u: (-len(str(por_id[u].get("texto"))) - len(str(por_id[u].get("fuente"))), u))
    salida = []
    for k in range(tf.LOGICA_MAX_TANDAS):
        trozo = largos[k * tf.LOGICA_MAX_URS:(k + 1) * tf.LOGICA_MAX_URS]
        if not trozo:
            break
        tanda = {"id": f"B{k + 1:02d}", "clase": "no_funcional", "grupo": "Lógica a confirmar", "items": trozo, "modo": tf.MODO_LOGICA,
                 "paginas_logica": []}
        paginas = {p["ref"]: p for u in trozo for p in candidatas[u]}
        etiquetas = sum(len(f'<pagina ref="{r}"></pagina>') + 1 for r in paginas)
        texto = min(tf.PAGINAS_MAX_CAR, sum(len(_san(p["texto"])) for p in paginas.values()))
        salida.append(len(mensaje_usuario(tanda, paquete)) + texto + etiquetas)
    return salida


def estimar(paquete: dict, tandas: list, modelo=None, saldo_usd=None) -> dict:
    """Las tandas mas, si todavia no estan en el plan, las de la segunda busqueda de logica que podrian hacer falta (no cuentan en `tandas`:
    pueden no lanzarse)."""
    base = bm.estimar_generico(SimpleNamespace(agente=AGENTE, mensaje_usuario=mensaje_usuario), paquete, tandas, modelo, saldo_usd)
    if any(t.get("modo") == tf.MODO_LOGICA for t in tandas):
        return base
    largos = _largos_de_logica(paquete, tandas)
    if not largos:
        return base
    costos = [lector_lecturas.costos(AGENTE, modelo or config.modelo_de(AGENTE), n) for n in largos]
    techo = bm.redondear_arriba(base["techo_usd"] + sum(c["techo_usd"] for c in costos))
    return {**base, "estimado_usd": round(base["estimado_usd"] + sum(c["estimado_usd"] for c in costos), 4), "techo_usd": techo,
            "maximo_usd": techo if saldo_usd is None else round(min(techo, saldo_usd), 4)}


# ── Verificacion ─────────────────────────────────────────────────────────

_GRUPOS_FICHA_SIN_ITEM = ("instalacion", "ia")      # partes de la ficha que no se parten en items: el ref es el grupo entero


def _ficha_valor(paquete: dict, ref: str):
    """El valor de la ficha de un ref `interfaces.N` (la interfaz con ese ref) o `roles_usuarios`; None si no existe."""
    ficha = paquete.get("ficha") or {}
    if ref == "roles_usuarios":
        return ficha.get("roles_usuarios") or None
    if ref in _GRUPOS_FICHA_SIN_ITEM:
        return ficha.get(ref) or None
    return next((i for i in ficha.get("interfaces") or [] if i.get("ref") == ref), None)


def _texto_del_origen(o: dict, paquete: dict) -> str:
    """Solo el texto que respalda cifras y valores: detalle y citas del item (no su nombre), los datos del paso del mapa y los valores
    de la interfaz o de los roles de la ficha. De una pagina, su texto tal como fue al modelo."""
    if o["tipo"] == "pagina":
        pagina = tf.pagina_de(paquete, o["ref"])
        if pagina is None:
            raise KeyError("pagina")
        return pagina["texto"]
    if o["tipo"] == "manual":
        i = um._por_ref(paquete)[o["ref"]][1]
        return " ".join([str(i["detalle"] or "")] + [str(c["cita"] or "") for c in i["citas"]])
    if o["tipo"] == "mapa":
        return um._texto_del_origen(o, paquete)
    v = _ficha_valor(paquete, o["ref"])
    if isinstance(v, dict):
        return " ".join(str(x) for k, x in v.items() if k != "ref")
    return json.dumps(v, ensure_ascii=False, sort_keys=True)


_RE_PIEZA_DE_FUENTE = re.compile(r"^(?:Ficha: .+|Mapa .+|.+ §\S+(?: \(pág\. \d+\))?|.+ pág\. \d+)$")      # una cita de documento, ficha o mapa (no la normativa ni la carencia)


def _refs_de_ficha(grupo: str, paquete: dict) -> list:
    """Los refs validos de una parte de la ficha del paquete: `roles_usuarios`, todos los `interfaces.N` (el URS no distingue cual), o el grupo
    entero (`instalacion`, `ia`). [] si esa parte no esta en el paquete."""
    if grupo == "interfaces":
        return [i["ref"] for i in (paquete.get("ficha") or {}).get("interfaces") or [] if i.get("ref") and _ficha_valor(paquete, i["ref"]) is not None]
    return [grupo] if grupo in ("roles_usuarios",) + _GRUPOS_FICHA_SIN_ITEM and _ficha_valor(paquete, grupo) is not None else []


def _resolver_ficha(pieza: str, paquete: dict) -> tuple:
    """Una pieza «Ficha: <parte>» del URS a los refs de esa parte de la ficha; si no existe en el paquete, vuelve como texto."""
    rotulo = pieza[len("Ficha: "):]
    grupos = [g for g, r in udo.FICHA_ROTULO.items() if r == rotulo]
    refs = _refs_de_ficha(grupos[0], paquete) if grupos else []
    return ([{"tipo": "ficha", "ref": r} for r in refs], None, []) if refs else ([], pieza, [])


def _resolver_pieza(pieza: str, paquete: dict) -> tuple:
    """([{tipo, ref}], texto|None, [documento_id]): una pieza de la columna «Fuente» del URS («MAN §4.2 (pág. 37)», «Mapa P7», «Ficha: roles»)
    resuelta a los items que cita. Lo que no se resuelve a un item unico vuelve como texto (con el codigo del documento si su sigla es unica)."""
    docs = paquete.get("documentos") or []
    if pieza.startswith("Mapa "):
        ids = {p["id"] for p in (paquete.get("mapa") or {}).get("pasos") or []}
        citados = fu_urs._pasos_citados(pieza)
        if citados and all(c in ids for c in citados):
            return [{"tipo": "mapa", "ref": c} for c in citados], None, []
        return [], pieza, []
    if pieza.startswith("Ficha: "):
        return _resolver_ficha(pieza, paquete)
    sigla, mios, sec, pag = fu_urs.leer_pieza_manual(pieza, docs)
    if not mios:
        return [], pieza, []
    candidatos = [it["ref"] for d in mios for it in d["items"] if fu_urs.seccion_y_pagina(it) == (sec, pag)]
    if len(candidatos) == 1:
        return [{"tipo": "manual", "ref": candidatos[0]}], None, []
    if len(mios) == 1:
        d = mios[0]
        resto = pieza[len(sigla):].replace(" (pág. ", " pág. ").rstrip(")")
        return [], str(d["codigo"]) + (f" v{d['version']}" if d.get("version") else "") + resto, [d["documento_id"]]
    return [], pieza, []


def origenes_heredados(item: dict, paquete: dict) -> dict:
    """Las fuentes primarias que respaldan un requisito a traves de los URS que traza, derivadas al leer (lo guardado no cambia):
    {"refs": [{tipo, ref}] (items unicos, sin repetir lo que el requisito ya cita), "piezas": [texto] (lo que no se resuelve a un item unico),
    "documentos": [documento_id] (documentos de las piezas no resueltas)}. Un fallo del resolver deja la pieza como texto, nunca la pierde."""
    salida = {"refs": [], "piezas": [], "documentos": []}
    try:
        por_id = fu_urs.por_id(paquete["urs"])
        urs_ids = campos_vigentes(item).get("urs_origen") or []
    except Exception:      # noqa: BLE001
        return salida
    propios = {(o.get("tipo"), o.get("ref")) for o in item.get("origenes") or [] if isinstance(o, dict)}
    for u in urs_ids:
        for pieza in (x.strip() for x in str((por_id.get(u) or {}).get("fuente") or "").split(" | ")):
            if not _RE_PIEZA_DE_FUENTE.match(pieza):
                continue
            try:
                refs, texto, docs = _resolver_pieza(pieza, paquete)
            except Exception:      # noqa: BLE001 - un resolver que falla no pierde la fuente: queda su texto
                refs, texto, docs = [], pieza, []
            for r in refs:
                if (r["tipo"], r["ref"]) not in propios:
                    propios.add((r["tipo"], r["ref"]))
                    salida["refs"].append(r)
            if texto and texto not in salida["piezas"]:
                salida["piezas"].append(texto)
            salida["documentos"] += [d for d in docs if d not in salida["documentos"]]
    return salida


def _base(urs_ids: list, origenes: list, paquete: dict) -> str:
    """Lo que respalda un requisito: el texto de los URS que cita y lo que dicen los origenes que cita."""
    por_id = fu_urs.por_id(paquete["urs"])
    return " ".join([por_id[i]["texto"] for i in urs_ids if i in por_id] + [_texto_del_origen(o, paquete) for o in origenes])


def _plano(t: str) -> str:
    return " ".join(str(t).split())


def _tecnicos_ok(texto: str, base: str) -> bool:
    """Toda ocurrencia de un identificador tecnico (CamelCase, snake_case, producto con version, texto entre acentos graves, puerto)
    o de un acronimo (2 a 6 letras mayusculas: PDF, SFTP, LDAP...) esta literal en la base; el acronimo, como palabra completa."""
    base = _plano(base)
    for patron in (_RE_CAMEL, _RE_SNAKE, _RE_PRODUCTO_VERSION, _RE_PUERTO):
        if any(_plano(m.group(0)) not in base for m in patron.finditer(texto)):
            return False
    if any(re.search(r"(?<!\w)" + re.escape(m.group(0)) + r"(?!\w)", base, re.IGNORECASE) is None for m in _RE_ACRONIMO.finditer(texto)):
        return False
    return all(_plano(m.group(1)) in base for m in _RE_ACENTO_GRAVE.finditer(texto))


def _cifras_ok(texto: str, base: str) -> bool:
    del_origen = um.figuras_de(base)
    return all(any(n == n2 and (u is None or u == u2) for n2, u2 in del_origen) for n, u in um.figuras_de(texto))


def _palabra_en(valor: str, base: str) -> bool:
    """El valor (sin acentos ni mayusculas ni puntuacion) aparece en la base como palabra o frase completa, no dentro de otra palabra."""
    v = um._norm(valor)
    return bool(v) and re.search(r"(?<!\w)" + re.escape(v) + r"(?!\w)", um._norm(base)) is not None


def campos_vigentes(item: dict) -> dict:
    """Los campos del item con lo que la persona corrigio (guardado en `confirmado["campos"]`) por encima de lo que propuso el modelo."""
    base = dict(item.get("campos") or {})
    editados = (item.get("confirmado") or {}).get("campos")
    if isinstance(editados, dict):
        base.update({k: v for k, v in editados.items() if k in CAMPOS_EDITABLES and isinstance(v, str)})
    return base


def _fuente_norma(urs_ids: list, origenes: list, paquete: dict) -> str:
    """Texto de los URS que cita (ya verificado al redactar el URS: una norma solo pudo entrar por un nombre propio) mas los nombres
    propios de los origenes que cita; el detalle y las citas del manual no habilitan normas."""
    por_id = fu_urs.por_id(paquete["urs"])
    extra = " ".join(por_id[i]["texto"] for i in urs_ids if i in por_id)
    con_nombre = [o for o in origenes if not (isinstance(o, dict) and o.get("tipo") == "pagina")] if isinstance(origenes, list) else origenes
    return um.fuente_norma(con_nombre, paquete, _ficha_valor, extra)          # una pagina no tiene nombre propio


def _sin_id_ni_norma(t: str, fuente: str = ""):
    if um._RE_ID.search(t) or um._RE_GAP.search(t) or _RE_ID_PROPIO.search(t):
        return "contiene_id"
    if um.norma_sin_fuente(t, fuente):
        return "norma_citada"
    return None


def _motivo_con_origen(piezas: list, base: str):
    """Valores tecnicos y cifras de los textos (el texto principal y, si los hay, el rotulo y la notificacion) con origen en la base."""
    for t in piezas:
        if not _tecnicos_ok(t, base):
            return "valor_tecnico_sin_origen"
    for t in piezas:
        if not _cifras_ok(t, base):
            return "cifra_sin_origen"
    return None


def _forma_origenes(o) -> bool:
    return (isinstance(o, list) and len(o) <= ORIGENES_MAX
            and all(isinstance(x, dict) and set(x) == _CLAVES_ORIGEN and isinstance(x["tipo"], str) and x["tipo"] in TIPOS_ORIGEN
                    and isinstance(x["ref"], str) and 0 < len(x["ref"]) <= 80 for x in o))


def _forma(r) -> bool:
    return (isinstance(r, dict) and set(r) == _CLAVES and all(isinstance(r[k], str) for k in ("clase", "texto", "protocolo", "rotulo", "notificacion", "entradas", "resultado"))
            and isinstance(r["urs_origen"], list) and 1 <= len(r["urs_origen"]) <= URS_MAX
            and all(isinstance(x, str) and 0 < len(x) <= 20 for x in r["urs_origen"]) and len(set(r["urs_origen"])) == len(r["urs_origen"])
            and _forma_origenes(r["origenes"]))


def _forma_punto(p) -> bool:
    return (isinstance(p, dict) and set(p) == _CLAVES_PUNTO and isinstance(p["texto"], str) and isinstance(p["hecho"], str)
            and isinstance(p["origenes"], list) and len(p["origenes"]) >= 1
            and all(isinstance(x, dict) and set(x) == _CLAVES_ORIGEN_CITADO and isinstance(x["cita"], str) for x in p["origenes"])
            and _forma_origenes([{"tipo": x["tipo"], "ref": x["ref"]} for x in p["origenes"]]))


_RE_NEGACION_PREVIA = re.compile(r"(?<![a-z0-9])(?:no|ni|nunca|sin|tampoco|jamas)\s+$")


def _cita_en_fuente(cita_n: str, fuente_n: str) -> bool:
    """La cita (ya normalizada) esta en la fuente como palabras completas (no un trozo de «130» ni de una palabra) y, en al menos una de
    sus apariciones, no la precede inmediatamente una negacion que cambie el sentido («no se permite» no respalda «se permite»)."""
    for m in re.finditer(rf"(?<![a-z0-9]){re.escape(cita_n)}(?![a-z0-9])", fuente_n):
        if cita_n.split(" ", 1)[0] in ("no", "ni", "nunca", "sin", "tampoco", "jamas") or not _RE_NEGACION_PREVIA.search(fuente_n[:m.start()]):
            return True
    return False


def _raices_de_contenido(texto) -> set:
    """Raices de 5 letras de las palabras de contenido de un texto: sin numeros, sin palabras comunes y sin palabras de unidad (dias, horas...)."""
    return {w[:5] for w in re.findall(r"[a-z0-9]{5,}", af.norm(texto))
            if not w.isdigit() and w not in af._COMUNES_CARENCIA and w not in um._CANON_UNIDAD}


_RAICES_DEL_PREFIJO = frozenset(("fuent", "difie"))      # «Las fuentes difieren…»: el comienzo de todo punto abierto no es su tema


def _mismo_tema(a: str, b: str) -> bool:
    """¿Dos puntos abiertos tratan del mismo tema? Texto parecido (`um._parecido`) o al menos dos raices de contenido comunes, sin las del
    comienzo neutro («Las fuentes difieren…»)."""
    a, b = " ".join(str(a).split()), " ".join(str(b).split())
    return um._parecido(a, b) or len((_raices_de_contenido(a) & _raices_de_contenido(b)) - _RAICES_DEL_PREFIJO) >= 2


# Raices (5 letras) de palabras genericas del dominio: que dos citas las compartan no dice que hablen de lo mismo.
_RAICES_GENERICAS = frozenset(("usuar", "regis", "infor", "acces", "docum", "proce", "opera", "contr", "valid", "calid", "labor", "equip", "perso",
                               "respo", "manua", "regla", "segur"))
# Palabras de frecuencia o periodicidad por clave canonica (sobre texto normalizado): «respaldo diario» y «respaldo semanal» son dos cuestiones en disputa.
_FRECUENCIAS = {k: re.compile(rf"(?<![a-z0-9]){p}(?![a-z0-9])") for k, p in {
    "diaria": r"diari[oa]s?|a diario|todos los dias|cada dia", "semanal": r"semanal(?:es)?|cada semana|todas las semanas",
    "quincenal": r"quincenal(?:es)?|cada quince dias", "mensual": r"mensual(?:es)?|cada mes|todos los meses",
    "trimestral": r"trimestral(?:es)?|cada trimestre", "semestral": r"semestral(?:es)?|cada semestre", "anual": r"anual(?:es)?|cada ano|todos los anos",
    "horaria": r"horari[oa]s?|cada hora|por hora", "turno": r"por turno|cada turno", "lote": r"por lote|cada lote"}.items()}


def _actores_de(cita: str) -> frozenset:
    t = af.norm(cita)
    return frozenset(k for k, (en_texto, _b) in af._RE_ACTOR.items() if en_texto.search(t))


def _frecuencias_de(cita: str) -> frozenset:
    t = af.norm(cita)
    return frozenset(k for k, r in _FRECUENCIAS.items() if r.search(t))


def _difieren_en(cada_cita) -> bool:
    """Las dos citas nombran algo de esa clase (un actor, una frecuencia) y no lo mismo."""
    a, b = cada_cita
    return bool(a) and bool(b) and a != b


def _figuras_junto_a(cita: str, raiz: str) -> frozenset:
    """Las cifras de las oraciones de la cita donde figura la raiz de contenido."""
    out = set()
    for o in re.split(r"[.;!?\n]+", cita):
        if raiz in _raices_de_contenido(o):
            out |= um.figuras_de(o)
    return frozenset(out)


def _misma_cuestion(hecho: str, citas: list) -> bool:
    """¿Las citas hablan de lo mismo? Sí si comparten al menos dos raices de contenido (el hecho, si tiene raices de contenido, es una de ellas).
    Con una sola raiz comun, si no hay cifras y las citas difieren en un actor (jefe de calidad contra director tecnico) o en una frecuencia
    (diario contra semanal); o si, con cifras de la MISMA unidad y valores distintos, la raiz comun no es generica del dominio y figura en la
    misma oracion que la cifra en las dos citas. La unidad sola no alcanza: 30 dias de historial no se oponen a 90 dias de cambio de clave."""
    por_cita = [_raices_de_contenido(c) for c in citas]
    comunes = set.intersection(*por_cita) if por_cita else set()
    del_hecho = _raices_de_contenido(hecho)
    if not comunes or (del_hecho and not del_hecho & comunes):
        return False
    if len(comunes) >= 2:
        return True
    figuras = [um.figuras_de(c) for c in citas]
    if not any(figuras):
        return len(citas) == 2 and (_difieren_en([_actores_de(c) for c in citas]) or _difieren_en([_frecuencias_de(c) for c in citas]))
    (raiz,) = comunes
    if raiz in _RAICES_GENERICAS:
        return False
    cerca = [_figuras_junto_a(c, raiz) for c in citas]
    return any(ua is not None and ua == ub and na != nb
               for i, fa in enumerate(cerca) for fb in cerca[i + 1:] for na, ua in fa for nb, ub in fb)


def _motivo_contradiccion(p: dict, paquete: dict):
    """Que las dos fuentes hablen del mismo hecho y no digan lo mismo, comprobado por codigo: de cada fuente la cita literal del valor en
    disputa (esta en el texto de esa fuente), las citas distintas entre si, y el hecho comun (una palabra del hecho figura en todas las citas)."""
    hecho, citas = _plano(p["hecho"]), [_plano(x["cita"]) for x in p["origenes"]]
    if ld._tiene_control(p["hecho"]) or not LARGO_HECHO[0] <= len(hecho) <= LARGO_HECHO[1] or any(ld._tiene_control(c) for c in citas):
        return "forma"
    if any(not LARGO_CITA[0] <= len(c) <= LARGO_CITA[1] for c in citas):
        return "cita_no_literal"
    for x, c in zip(p["origenes"], citas):
        try:
            fuente = af.norm(_texto_del_origen({"tipo": x["tipo"], "ref": x["ref"]}, paquete))
        except Exception:      # noqa: BLE001 - un origen que no se puede leer no respalda ninguna cita: falla cerrada
            return "cita_no_literal"
        if not _cita_en_fuente(af.norm(c), fuente):
            return "cita_no_literal"
    if len({af.norm(c) for c in citas}) < len(citas):
        return "citas_iguales"
    raices = lambda t: {w[:5] for w in re.findall(r"[a-z0-9]{5,}", af.norm(t))}      # noqa: E731
    if not raices(hecho).intersection(*[raices(c) for c in citas]):
        return "sin_hecho_comun"
    if not _misma_cuestion(hecho, citas):
        return "sin_magnitud_ni_sujeto_comun"
    return None


def _fuentes_del_origen(o: dict, paquete: dict) -> frozenset:
    """Las formas equivalentes de nombrar la fuente que cita un origen del FRS (el item, o el documento por sigla + seccion + pagina; el paso;
    el grupo de la ficha), para compararla con la que escribe el URS por sigla. Vacio si no se puede leer."""
    from . import redactor_perfil_frs as perfil
    claves = {("txt", perfil.columna_fuente([o], paquete))}
    if o["tipo"] == "manual":
        d, it = next((d, i) for d in paquete.get("documentos") or [] for i in d["items"] if i["ref"] == o["ref"])
        ms = udo._RE_SECCION.match(it.get("seccion") or "")
        pag = it.get("pagina")
        claves |= {("manual", o["ref"]), ("txt", str(d["sigla"]), ms.group(1) if ms else None, str(pag) if isinstance(pag, int) and not isinstance(pag, bool) else None)}
    elif o["tipo"] == "pagina":
        p = tf.pagina_de(paquete, o["ref"])
        claves |= {("pagina", o["ref"]), ("txt", p["sigla"], None, str(p["n"]))}
    elif o["tipo"] == "mapa":
        claves.add(("mapa", o["ref"]))
    elif o["tipo"] == "ficha":
        claves.add(("ficha", o["ref"].partition(".")[0]))
    return frozenset(claves)


def _fuentes_del_punto_urs(fuente, paquete: dict) -> list:
    """Cada cita de documento, mapa o ficha de la fuente de un punto abierto del URS, resuelta como las de `origenes_heredados`: una lista de
    formas equivalentes por fuente (el item o, si no se resuelve a uno solo, la sigla + seccion + pagina; el paso; el grupo de la ficha)."""
    salida = []
    for pieza in (x.strip() for x in str(fuente or "").split(" | ")):
        if not _RE_PIEZA_DE_FUENTE.match(pieza):
            continue
        try:
            refs, _texto, _docs = _resolver_pieza(pieza, paquete)
        except Exception:      # noqa: BLE001 - una pieza que no se resuelve queda por su texto
            refs = []
        if refs:
            salida += [frozenset({(r["tipo"], r["ref"].partition(".")[0] if r["tipo"] == "ficha" else r["ref"]), ("txt", pieza)}) for r in refs]
            continue
        m = fu_urs._RE_PIEZA_MANUAL.match(pieza) if not pieza.startswith(("Mapa ", "Ficha: ")) else None
        claves = {("txt", pieza)}
        if m:
            claves.add(("txt", m.group("sigla"), m.group("sec"), m.group("p1") or m.group("p2")))
        salida.append(frozenset(claves))
    return salida


def _fuentes_de_origenes(origenes: list, paquete: dict) -> list:
    """Una lista de formas equivalentes por cada origen del FRS (como `_fuentes_del_origen`); el origen que no se lee se salta, no tira el resto."""
    out = []
    for o in origenes or []:
        try:
            out.append(_fuentes_del_origen(o, paquete))
        except Exception:      # noqa: BLE001 - un origen ilegible no aporta fuentes
            pass
    return out


def _mismas_fuentes(a: list, b: list) -> bool:
    """¿Dos listas de fuentes (cada una, un conjunto de formas equivalentes) nombran las mismas fuentes, sin importar el formato ni el orden?"""
    return bool(a) and bool(b) and all(any(x & y for y in b) for x in a) and all(any(x & y for x in a) for y in b)


def _solo_de_manual(claves) -> set:
    """Las formas de fuentes de documento: sin el mapa ni la ficha, que comparten muchos requisitos."""
    return {k for k in claves if k[0] not in ("mapa", "ficha") and not (k[0] == "txt" and len(k) == 2 and str(k[1]).startswith(("Mapa ", "Ficha: ")))}


def _ya_en_urs(origenes: list, paquete: dict, texto=None) -> bool:
    """Las fuentes de la contradiccion son las de un punto abierto que el URS ya declaro (las mismas, o un subconjunto de al menos dos): el FRS lo
    hereda, no lo crea. Se compara en forma canonica (documento por sigla + seccion + pagina o por item, paso, grupo de la ficha), no por el texto
    de la columna: el URS escribe «MAN §8.1 (pág. 19)» y el FRS «MAN-X-001 v5.2 §8.1 pág. 19». Ademas de las fuentes, el punto del FRS tiene que
    tratar el mismo tema que el del URS (`_mismo_tema`): con las mismas fuentes pero otro tema es otro punto. Sin `texto` no se puede decir
    que sea el mismo tema y no se descarta."""
    if not isinstance(texto, str):
        return False
    try:
        mias = [_fuentes_del_origen(o, paquete) for o in origenes]
    except Exception:      # noqa: BLE001 - un origen que no se lee no se compara: el punto sigue su camino
        return False
    if len({tuple(sorted(map(repr, m))) for m in mias}) < 2:
        return False
    for p in (paquete.get("urs") or {}).get("puntos_abiertos") or []:
        del_urs = _fuentes_del_punto_urs(p.get("fuente"), paquete)
        golpes = {k for m in mias for k, u in enumerate(del_urs) if m & u}
        if len(golpes) >= 2 and all(any(m & u for u in del_urs) for m in mias) and _mismo_tema(texto, p.get("texto") or ""):
            return True
    return False


def _motivo_punto(texto, origenes: list, ctx: dict, paquete: dict):
    """Un punto abierto describe, con las palabras neutras de siempre, algo en lo que dos fuentes de la tanda difieren: forma, largo,
    dos fuentes distintas que existan en la tanda, neutralidad, sin ids, sin juicio, sin normas, valores tecnicos ni cifras ajenos."""
    if not isinstance(texto, str) or ld._tiene_control(texto):
        return "forma"
    t = _plano(texto)
    if not max(LARGO_TEXTO[0], af.PUNTO_MIN) <= len(t) <= LARGO_TEXTO[1]:
        return "largo"
    if len(af.claves_de_origen(origenes)) < 2:
        return "punto_sin_dos_fuentes"
    motivo = next((m for m in (_motivo_ref(o, ctx, paquete) for o in origenes) if m), None)
    if motivo:
        return motivo
    if not af.es_punto_neutro(t):
        return "punto_no_neutro"
    if af.tiene_juicio(t):
        return "juicio_de_aptitud"
    motivo = _sin_id_ni_norma(t, _fuente_norma([], origenes, paquete))
    if motivo:
        return motivo
    return _motivo_con_origen([t], _base([], origenes, paquete))


def _campos_de_clase_ok(r: dict) -> bool:
    vacio = lambda *claves: all(not r.get(k, "").strip() for k in claves)      # noqa: E731
    lleno = lambda *claves: all(r.get(k, "").strip() for k in claves)          # noqa: E731
    c = r["clase"]
    if c == CLASE_REGLA:
        return lleno("rotulo", "entradas", "resultado") and vacio("protocolo", "notificacion")
    if c == "funcional":
        return vacio("protocolo", "rotulo", "notificacion")
    if not vacio("entradas", "resultado"):
        return False
    if c == "interfaz":
        return vacio("rotulo", "notificacion")
    if c == "desempeno":
        return lleno("rotulo") and vacio("protocolo", "notificacion")
    return lleno("rotulo", "notificacion") and vacio("protocolo")


def _largos_ok(r: dict) -> bool:
    def dentro(t, rango, opcional=False):
        n = len(_plano(t))
        return (opcional and n == 0) or rango[0] <= n <= rango[1]
    return (dentro(r["texto"], LARGO_POR_CLASE.get(r["clase"], LARGO_TEXTO)) and dentro(r["rotulo"], LARGO_ROTULO, True)
            and dentro(r["notificacion"], LARGO_NOTIFICACION, True) and dentro(r["protocolo"], LARGO_PROTOCOLO, True)
            and dentro(r.get("entradas", ""), LARGO_ENTRADAS, True) and dentro(r.get("resultado", ""), LARGO_RESULTADO, True))


def _motivo_urs(ids: list, tanda: dict, paquete: dict):
    urs = paquete["urs"]
    for i in ids:
        if i in urs.get("fuera_de_alcance", ()) or i in urs.get("sin_dato", ()):
            return "urs_fuera_de_alcance"
        if i not in fu_urs.por_id(urs):
            return "urs_inexistente"
        if i not in (tanda.get("items") or ()):
            return "urs_fuera_de_tanda"
    return None


def _motivo_ref(o: dict, ctx: dict, paquete: dict):
    ref = o["ref"]
    if o["tipo"] == "pagina":
        if ref in ctx.get("paginas", ()):
            return None
        return "ref_fuera_de_tanda" if tf.pagina_de(paquete, ref) is not None else "ref_inexistente"
    if o["tipo"] == "manual":
        if ref in ctx["items"]:
            return None
        return "ref_fuera_de_tanda" if ref in um._por_ref(paquete) else "ref_inexistente"
    if o["tipo"] == "mapa":
        if ref in ctx["pasos"]:
            return None
        return "ref_fuera_de_tanda" if any(p["id"] == ref for p in (paquete.get("mapa") or {}).get("pasos") or []) else "ref_inexistente"
    if _ficha_valor(paquete, ref) is None:
        return "ref_inexistente"
    if ref == "roles_usuarios":
        return None if ctx["roles"] else "ref_fuera_de_tanda"
    return None if ref in ctx["interfaces"] else "ref_fuera_de_tanda"


def _nombra_interfaz(texto: str, ctx: dict, paquete: dict) -> bool:
    t = um._norm(texto)
    return any(um._norm(i["nombre"]) in t for i in (paquete.get("ficha") or {}).get("interfaces") or [] if i["ref"] in ctx["interfaces"] and i.get("nombre"))


def _interfaz_duplicada(r: dict, tanda: dict, paquete: dict):
    """El ref de la interfaz de la ficha que un funcional de la tanda no funcional repite sin fuente primaria propia, o None."""
    if tanda.get("clase") != "no_funcional" or r["clase"] != "funcional" or any(o["tipo"] in ("manual", "ficha") for o in r["origenes"]):
        return None
    t = um._norm(r["texto"])
    return next((i.get("ref") for i in (paquete.get("ficha") or {}).get("interfaces") or [] if um._norm(i.get("nombre")) and um._norm(i.get("nombre")) in t), None)


def vincular(vinculos: list, previas) -> tuple:
    """(items a conservar, [(id de fila, campos nuevos)], fusionados). Un funcional que repite una interfaz ya cubierta por un FRS-IF de otra
    tanda no se descarta en silencio: sus URS de origen se suman al FRS-IF que la cubre (si es uno solo, no descartado y con lugar). Si no
    hay uno o hay varios, o ya no entra otro URS, el funcional se conserva: nada queda sin un FRS."""
    sueltos, cambios, fusionados = [], {}, 0
    for v in vinculos:
        cubren = [f for f in previas or [] if f.get("clase") == "interfaz" and f.get("estado") != "descartado"
                  and any(o.get("tipo") == "ficha" and o.get("ref") == v["interfaz"] for o in f.get("origenes") or [])]
        if len(cubren) != 1:
            sueltos.append(v["item"])
            continue
        fila = cubren[0]
        campos = dict(cambios.get(fila["id"]) or fila["campos"])
        nuevos = [u for u in v["item"]["campos"]["urs_origen"] if u not in campos["urs_origen"]]
        if len(campos["urs_origen"]) + len(nuevos) > URS_MAX:
            sueltos.append(v["item"])
            continue
        if nuevos:
            cambios[fila["id"]] = {**campos, "urs_origen": campos["urs_origen"] + nuevos}
        fusionados += 1
    return sueltos, list(cambios.items()), fusionados


def _item_de(r: dict, tanda: dict) -> dict:
    clase = r["clase"]
    campos = {"urs_origen": list(r["urs_origen"]), "protocolo": _plano(r["protocolo"]), "rotulo": _plano(r["rotulo"]),
              "notificacion": _plano(r["notificacion"])}
    if clase == CLASE_REGLA or (clase == "funcional" and any(r[k].strip() for k in _DETALLE)):
        campos.update({k: _plano(r[k]) for k in _DETALLE})
    return {"tanda": tanda["id"], "clase": clase, "grupo": tanda["grupo"] if clase == "funcional" else GRUPOS[clase], "texto": _plano(r["texto"]),
            "origenes": [dict(o) for o in r["origenes"]], "campos": campos}


def _motivo(r, tanda: dict, paquete: dict, ctx: dict):
    """El primer motivo de descarte de un requisito, o None. En este orden: forma, clase, campos de clase, largo, ids y normas,
    URS de la tanda, referencias documentales, interfaz de la ficha, valores tecnicos y cifras con origen, protocolo, desempeño con cifra."""
    if not _forma(r) or any(ld._tiene_control(r[k]) for k in ("texto", "protocolo", "rotulo", "notificacion", "entradas", "resultado")):
        return "forma"
    if r["clase"] not in CLASES:
        return "clase"
    if not _campos_de_clase_ok(r):
        return "campos_de_clase"
    if not _largos_ok(r):
        return "largo"
    piezas = [_plano(r[k]) for k in ("texto", "rotulo", "notificacion", "entradas", "resultado") if r[k].strip()]
    fuente = _fuente_norma(r["urs_origen"] if isinstance(r["urs_origen"], list) else [], r["origenes"], paquete)
    motivo = next((m for m in (_sin_id_ni_norma(t, fuente) for t in piezas + ([_plano(r["protocolo"])] if r["protocolo"].strip() else [])) if m), None)
    if motivo:
        return motivo
    motivo = _motivo_urs(r["urs_origen"], tanda, paquete)
    if motivo:
        return motivo
    motivo = next((m for m in (_motivo_ref(o, ctx, paquete) for o in r["origenes"]) if m), None)
    if motivo:
        return motivo
    if _interfaz_duplicada(r, tanda, paquete):
        return "duplica_interfaz"       # un URS no funcional que repite una interfaz de la ficha: la tanda de interfaces ya la cubre y este no trae fuente primaria propia
    if r["clase"] == "interfaz" and not (any(o["tipo"] == "ficha" and _RE_INTERFAZ_REF.fullmatch(o["ref"]) for o in r["origenes"])
                                         or _nombra_interfaz(r["texto"], ctx, paquete)):
        return "ref_inexistente"
    if r["clase"] == CLASE_REGLA and not any(o["tipo"] in ORIGENES_DE_REGLA for o in r["origenes"]):
        return "regla_sin_fuente"
    base = _base(r["urs_origen"], r["origenes"], paquete)
    motivo = _motivo_con_origen(piezas, base)
    if motivo:
        return motivo
    if r["protocolo"].strip() and not _palabra_en(r["protocolo"], base):
        return "protocolo_sin_origen"
    if r["clase"] == "desempeno" and not um.figuras_de(_plano(r["texto"])):
        return "desempeno_sin_cifra"
    return None


def _detalle_con_fuente(r, paquete: dict, ctx: dict):
    """Las entradas y el resultado de un funcional, comprobados contra lo que dicen los origenes que cita (no contra el URS) con las reglas del
    texto. Si alguno no pasa, o no cita origen, se vacian los dos: el requisito sigue. Devuelve el mismo objeto si no hubo que tocarlo."""
    if not _forma(r) or r["clase"] != "funcional" or not any(r[k].strip() for k in _DETALLE):
        return r
    vaciado = {**r, "entradas": "", "resultado": ""}
    origenes = r["origenes"]
    if not origenes or any(_motivo_ref(o, ctx, paquete) for o in origenes):
        return vaciado
    base, fuente = _base([], origenes, paquete), _fuente_norma([], origenes, paquete)
    for t in (r[k] for k in _DETALLE if r[k].strip()):
        plano = _plano(t)
        if (ld._tiene_control(t) or not LARGO_ENTRADAS[0] <= len(plano) <= LARGO_ENTRADAS[1] or _sin_id_ni_norma(plano, fuente)
                or _motivo_con_origen([plano], base)):
            return vaciado
    return r


def _union_urs(actuales: list, nuevos: list):
    """Los dos grupos de URS en orden y sin repetir, o None si no entran en URS_MAX."""
    union = list(dict.fromkeys([*actuales, *nuevos]))
    return union if len(union) <= URS_MAX else None


def _fusionar_urs(item: dict, urs_ids: list) -> None:
    """Suma al item que se queda los URS de origen de su duplicado (hasta URS_MAX), en orden y sin repetir."""
    actuales = item["campos"]["urs_origen"]
    for u in urs_ids:
        if u not in actuales and len(actuales) < URS_MAX:
            actuales.append(u)


def _destinos(entradas: list, items: list, vinculos: list, tanda: dict, paquete: dict, descartados: dict) -> list:
    """Los items de `sin_funcion` que valen: un URS de la tanda, una sola vez, y que ningun requisito funcional de la respuesta cubra (si
    lo cubre, gana la cobertura). El texto del item es el del URS guardado: del modelo solo entran el id y el destino, de lista cerrada."""
    cubiertos = {u for i in items + [v["item"] for v in vinculos] if i["clase"] == "funcional" for u in i["campos"]["urs_origen"]}
    por_id, vistos, out = fu_urs.por_id(paquete["urs"]), set(), []
    for e in entradas:
        if (not isinstance(e, dict) or set(e) != _CLAVES_DESTINO or not isinstance(e["urs"], str)
                or not isinstance(e["destino"], str) or e["destino"] not in DESTINOS):
            motivo = "forma"
        else:
            motivo = _motivo_urs([e["urs"]], tanda, paquete)
            motivo = motivo or ("destino_con_funcion" if e["urs"] in cubiertos else "duplicado" if e["urs"] in vistos else None)
        if motivo is not None:
            descartados[motivo] = descartados.get(motivo, 0) + 1
            continue
        vistos.add(e["urs"])
        out.append({"tanda": tanda["id"], "clase": CLASE_SIN_FUNCION, "grupo": tanda["grupo"], "texto": _plano(por_id[e["urs"]]["texto"]),
                    "origenes": [], "campos": {"urs_origen": [e["urs"]], "destino": e["destino"]}})
    return out


def _sin_logica(entradas: list, items: list, tanda: dict, paquete: dict, descartados: dict, paginas: list) -> list:
    """Los items de `logica_no_documentada` que valen: un URS de la tanda, una sola vez y sin una regla valida que lo cite en esta misma
    respuesta. El texto del item es el del URS guardado: del modelo solo entra el id. `paginas` son las que llevo el mensaje de la tanda."""
    con_regla = {u for i in items if i["clase"] == CLASE_REGLA for u in i["campos"]["urs_origen"]}
    por_id, vistos, out = fu_urs.por_id(paquete["urs"]), set(), []
    for e in entradas:
        if not isinstance(e, dict) or set(e) != _CLAVES_LOGICA or not isinstance(e["urs"], str):
            motivo = "forma"
        else:
            motivo = _motivo_urs([e["urs"]], tanda, paquete)
            motivo = motivo or ("logica_con_regla" if e["urs"] in con_regla else "duplicado" if e["urs"] in vistos else None)
        if motivo is not None:
            descartados[motivo] = descartados.get(motivo, 0) + 1
            continue
        vistos.add(e["urs"])
        consultadas = _paginas_consultadas(tanda, e["urs"], paquete, paginas)
        grupo = tf.grupo_de_urs(por_id[e["urs"]]) if _es_de_logica(tanda) else tanda["grupo"]
        out.append({"tanda": tanda["id"], "clase": CLASE_LOGICA, "grupo": grupo, "texto": _plano(por_id[e["urs"]]["texto"]),
                    "origenes": [], "campos": {"urs_origen": [e["urs"]], "paginas": consultadas}})
    return out


def _es_repesca(tanda: dict) -> bool:
    return str(tanda.get("id") or "").startswith("R")


def _es_de_logica(tanda: dict) -> bool:
    return tanda.get("modo") == tf.MODO_LOGICA


def _paginas_consultadas(tanda: dict, urs_id: str, paquete: dict, paginas: list) -> list:
    """Las paginas de la tanda; en una repesca, ademas y antes las de la tanda original del URS, que tambien se consultaron; en la segunda
    busqueda, antes todas las que el URS ya habia consultado (van en la tanda)."""
    antes = list((tanda.get("consultadas") or {}).get(urs_id) or []) if _es_de_logica(tanda) else []
    if _es_repesca(tanda):
        original = next((t for t in tf.particionar(paquete, max_urs=tf.TANDA_MAX_URS) if urs_id in t["items"]), None)
        if original is not None:
            antes = tf.contexto_de_tanda(original, paquete, por_citas=True)["paginas"]
    return list(dict.fromkeys([*antes, *paginas]))


def anotar_paginas(tanda: dict, paquete: dict, previas) -> list:
    """[(id de fila, campos)]: un URS que vuelve en una repesca o en la segunda busqueda suma sus paginas a la fila de logica que ya tenia,
    diga lo que diga el modelo esta vez. No muta las entradas."""
    if not (_es_repesca(tanda) or _es_de_logica(tanda)):
        return []
    paginas, cambios = tf.contexto_de_tanda(tanda, paquete, por_citas=True)["paginas"], []
    for f in previas or []:
        c = f.get("campos") or {}
        if f.get("clase") != CLASE_LOGICA or f.get("estado") == "descartado" or "paginas" not in c:
            continue
        if not set(c.get("urs_origen") or []) & set(tanda.get("items") or []):
            continue
        union = list(dict.fromkeys([*c["paginas"], *paginas]))
        if union != c["paginas"]:
            cambios.append((f["id"], {**c, "paginas": union}))
    return cambios


def _descartadas_de(progreso) -> dict:
    """{URS: motivo} de las reglas que la verificacion descarto en las tandas de un trabajo (el primer motivo de cada URS)."""
    salida: dict = {}
    for p in progreso or []:
        for u, m in (p.get("reglas_descartadas") or {}).items():
            salida.setdefault(u, m)
    return salida


def anotar_descartes(filas, progreso) -> list:
    """[(id de fila, campos)]: las filas de «logica a confirmar» de un URS con una regla descartada en cualquier tanda, anterior o posterior
    a la fila. No muta las entradas."""
    por_urs, cambios = _descartadas_de(progreso), []
    for f in filas:
        c = f.get("campos") or {}
        if f.get("clase") != CLASE_LOGICA or f.get("estado") == "descartado" or "descartada" in c:
            continue
        motivo = next((por_urs[u] for u in c.get("urs_origen") or [] if u in por_urs), None)
        if motivo:
            cambios.append((f["id"], {**c, "descartada": motivo}))
    return cambios


def pendientes_de_logica(filas, paquete: dict) -> list:
    """Los URS que van a la segunda busqueda: los que estan en «logica a confirmar» y los criticos que tratan de un calculo o de una decision
    sin regla, sin logica asentada y sin destino. Ninguno que ya cite una regla. Criticos primero; despues, el orden del URS."""
    urs_de = lambda clase: {u for f in filas if f.get("clase") == clase and f.get("estado") != "descartado"      # noqa: E731
                            for u in (f.get("campos") or {}).get("urs_origen") or []}
    con_regla, con_logica, con_destino = urs_de(CLASE_REGLA), urs_de(CLASE_LOGICA), urs_de(CLASE_SIN_FUNCION)
    requisitos = paquete["urs"]["requisitos"]
    ids = [r["id"] for r in requisitos if r["id"] not in con_regla and (r["id"] in con_logica or (
        r["id"] not in con_destino and r.get("criticidad") == "CRITICO" and rz.trata_de_calculo(r.get("texto"))))]
    criticos = {r["id"] for r in requisitos if r.get("criticidad") == "CRITICO"}
    return sorted(ids, key=lambda u: u not in criticos)


def segunda_busqueda(filas, paquete: dict, plan: list, hechas) -> list:
    """Las tandas de logica de un trabajo ([] = nada que buscar o ya se hizo): despues de las tandas y las repescas, una sola vez."""
    if any(_es_de_logica(t) for t in plan):
        return []
    ids = pendientes_de_logica(filas, paquete)
    return tf.tandas_de_logica(ids, paquete, tf.consultadas_por_urs(paquete, plan, hechas)) if ids else []


def logica_ya_en_regla(filas) -> list:
    """[(id de fila, motivo)]: las filas de «logica a confirmar» todavia propuestas cuyo URS ya cita una regla del trabajo."""
    con_regla = {u for f in filas if f.get("clase") == CLASE_REGLA and f.get("estado") != "descartado"
                 for u in (f.get("campos") or {}).get("urs_origen") or []}
    return [(f["id"], "logica_ya_en_regla") for f in filas if f.get("clase") == CLASE_LOGICA and f.get("estado") == "propuesto"
            and set((f.get("campos") or {}).get("urs_origen") or []) & con_regla]


def paquete_de_correccion(paquete: dict, trabajo: dict) -> dict:
    """El paquete mas las paginas que consulto cada URS en el trabajo (tandas, repescas y segunda busqueda), para la correccion que agrega
    una fila de «logica a confirmar». No muta el paquete."""
    hechas = {p.get("tanda") for p in trabajo.get("progreso") or [] if p.get("resultado") == "redactado"}
    return {**paquete, "consultas": tf.consultadas_por_urs(paquete, trabajo.get("plan") or [], hechas),
            "descartadas": _descartadas_de(trabajo.get("progreso"))}


def _lugares(origenes, paquete) -> set:
    """De donde sale una regla: cada pagina o item del manual que cita y, con el paquete, la hoja del documento en que estan."""
    por_ref = um._por_ref(paquete) if paquete else {}
    lugares = set()
    for o in origenes or []:
        if not isinstance(o, dict) or o.get("tipo") not in ORIGENES_DE_REGLA:
            continue
        lugares.add((o["tipo"], o["ref"]))
        if o["tipo"] == "manual" and o["ref"] in por_ref:
            documento, item = por_ref[o["ref"]]
            if isinstance(item.get("pagina"), int):
                lugares.add(("hoja", documento.get("documento_id"), item["pagina"]))
        elif o["tipo"] == "pagina" and paquete:
            pagina = tf.pagina_de(paquete, o["ref"])
            if pagina is not None:
                lugares.add(("hoja", pagina["documento_id"], pagina["n"]))
    return lugares


def _mismo_texto(a: str, b: str) -> bool:
    """Equivalente sin tildes, mayusculas, puntuacion ni espacios, o el corto contenido en el largo por sus raices. Nunca si cambian las
    cifras, los simbolos, las negaciones o la operacion."""
    a, b = _plano(a), _plano(b)
    na, nb = um._norm(a), um._norm(b)
    if (sorted(_RE_SIMBOLOS.findall(a)) != sorted(_RE_SIMBOLOS.findall(b)) or um.cifras_de(a) != um.cifras_de(b)
            or sorted(p for p in na.split() if p in _NEGACIONES) != sorted(p for p in nb.split() if p in _NEGACIONES)):
        return False
    if na.replace(" ", "") == nb.replace(" ", ""):
        return True
    (_c, corto), (_l, largo) = sorted(((len(na), na), (len(nb), nb)))
    raices_c, raices_l = rz.raices(corto), rz.raices(largo)
    if len(raices_c) < rz.AFINIDAD_MINIMA or len(raices_c & raices_l) < REGLA_RAICES_COMUNES * len(raices_c):
        return False
    ops = lambda t: {o for o in _OPERACIONES for p in t.split() if p.startswith(o)}      # noqa: E731
    # si el corto trae algo que el largo no dice, las operaciones de los dos tienen que ser exactamente las mismas
    return ops(corto) == ops(largo) if raices_c - raices_l else ops(corto) <= ops(largo)


def _misma_regla(a: dict, b: dict, paquete=None) -> bool:
    """La misma pagina o item de origen y el mismo texto; el nombre no cuenta (cada tanda la bautiza a su manera)."""
    return bool(_lugares(a.get("origenes"), paquete) & _lugares(b.get("origenes"), paquete)) and _mismo_texto(a["texto"], b["texto"])


def _unir_reglas(queda: dict, otra: dict):
    """{texto, origenes, campos} de las dos en una: la mas larga entera, con los URS de ambas y los origenes de ambas (primero los suyos,
    hasta ORIGENES_MAX). None si los URS no entran en URS_MAX: entonces quedan las dos. No muta las entradas."""
    union = _union_urs(queda["campos"]["urs_origen"], otra["campos"]["urs_origen"])
    if union is None:
        return None
    larga, corta = (otra, queda) if len(otra["texto"]) > len(queda["texto"]) else (queda, otra)
    origenes = []
    for o in [*larga["origenes"], *corta["origenes"]]:
        if o not in origenes:
            origenes.append(dict(o))
    return {"texto": larga["texto"], "origenes": origenes[:ORIGENES_MAX], "campos": {**larga["campos"], "urs_origen": union}}


def _absorber_en(candidatas: list, nueva: dict, paquete=None) -> bool:
    """Une `nueva` a la primera de `candidatas` que sea la misma regla y admita sus URS (la modifica). False si no hay ninguna."""
    for regla in candidatas:
        if regla["clase"] == CLASE_REGLA and _misma_regla(regla, nueva, paquete):
            union = _unir_reglas(regla, nueva)
            if union is not None:
                regla.update(union)
                return True
    return False


def verificar(texto, tanda: dict, paquete: dict) -> dict:
    """{"forma_ok", "items": [item canonico sin id], "documento": {}, "descartados": {motivo: n}}. Un requisito descartado cuenta un
    solo motivo (el primero que falla). `forma_ok` es False solo si la salida entera no se puede leer (dispara el reintento)."""
    vacio = {"forma_ok": False, "items": [], "documento": {}, "descartados": {}}
    try:
        crudo = json.loads(texto) if isinstance(texto, (str, bytes)) else texto
    except (ValueError, RecursionError):
        return vacio
    if (not isinstance(crudo, dict)
            or set(crudo) - {"sin_funcion", CLASE_LOGICA} not in ({"requisitos", "contradicciones"}, {"requisitos"}, {"requisitos", "puntos_abiertos"})
            or not isinstance(crudo["requisitos"], list) or not isinstance(crudo.get("contradicciones", []), list)
            or not isinstance(crudo.get("sin_funcion", []), list) or not isinstance(crudo.get(CLASE_LOGICA, []), list)):
        return vacio
    descartados: dict = {}
    if _es_de_logica(tanda):          # la segunda busqueda solo trae reglas y lo que sigue sin logica
        ajenos = [r for r in crudo["requisitos"] if isinstance(r, dict) and r.get("clase") != CLASE_REGLA]
        sobran = len(ajenos) + len(crudo.get("sin_funcion", [])) + len(crudo.get("contradicciones", []))
        if sobran:
            descartados["fuera_de_modo_logica"] = sobran
        crudo = {**crudo, "requisitos": [r for r in crudo["requisitos"] if r not in ajenos], "sin_funcion": [], "contradicciones": []}
    ctx = tf.contexto_de_tanda(tanda, paquete, por_citas=True)
    items, vistos, vinculos = [], {}, []
    reglas_descartadas: dict = {}       # {URS de la tanda: motivo}: su fila «a confirmar» no puede decir que no se encontro
    for r in crudo["requisitos"]:
        depurado = _detalle_con_fuente(r, paquete, ctx)
        sin_detalle, r = depurado is not r, depurado
        motivo = _motivo(r, tanda, paquete, ctx)
        if sin_detalle and motivo in (None, "duplica_interfaz"):
            descartados["detalle_sin_fuente"] = descartados.get("detalle_sin_fuente", 0) + 1
        if motivo == "duplica_interfaz":         # lo decide `vincular` al unir las tandas: el URS de origen no puede quedar sin FRS
            vinculos.append({"interfaz": _interfaz_duplicada(r, tanda, paquete), "item": _item_de(r, tanda)})
            continue
        if motivo is None and r["clase"] == CLASE_REGLA:
            nueva = _item_de(r, tanda)
            if _absorber_en(items, nueva, paquete):
                descartados[MOTIVO_REGLA_UNIDA] = descartados.get(MOTIVO_REGLA_UNIDA, 0) + 1
            else:
                items.append(nueva)
            continue
        if motivo is None:
            previos = vistos.setdefault(r["clase"], [])
            igual = next((it for t, it in previos if um._parecido(_plano(r["texto"]), t)), None)
            if igual is not None:
                motivo = "duplicado"
                _fusionar_urs(igual, r["urs_origen"])        # el URS del repetido no pierde su trazabilidad
            else:
                previos.append((_plano(r["texto"]), None))      # el item se completa abajo
        if motivo is not None:
            descartados[motivo] = descartados.get(motivo, 0) + 1
            if isinstance(r, dict) and r.get("clase") == CLASE_REGLA and isinstance(r.get("urs_origen"), list):
                for u in r["urs_origen"]:
                    if u in (tanda.get("items") or []):
                        reglas_descartadas.setdefault(u, motivo)
            continue
        items.append(_item_de(r, tanda))
        vistos[r["clase"]][-1] = (vistos[r["clase"]][-1][0], items[-1])
    items += _destinos(crudo.get("sin_funcion", []), items, vinculos, tanda, paquete, descartados)
    items += _sin_logica(crudo.get(CLASE_LOGICA, []), items, tanda, paquete, descartados, ctx.get("paginas") or [])
    for i in items:
        if i["clase"] == CLASE_LOGICA and i["campos"]["urs_origen"][0] in reglas_descartadas:
            i["campos"]["descartada"] = reglas_descartadas[i["campos"]["urs_origen"][0]]
    # Puntos abiertos: lo que las fuentes dicen distinto; sin URS de origen, tipo ni criticidad.
    textos_puntos = []
    for k, p in enumerate(crudo.get("contradicciones", [])):          # una clave «puntos_abiertos» de una respuesta antigua no crea nada
        if not _forma_punto(p):
            motivo = "forma"
        else:
            orig = [{"tipo": x["tipo"], "ref": x["ref"]} for x in p["origenes"]]
            motivo = _motivo_punto(p["texto"], orig, ctx, paquete) or _motivo_contradiccion(p, paquete)
            if motivo is None and _ya_en_urs(orig, paquete, p["texto"]):
                motivo = "ya_declarado_en_urs"
        if motivo is None and k >= af.PUNTO_MAX:
            motivo = "demasiados_puntos"
        if motivo is None and any(um._parecido(_plano(p["texto"]), t) for t in textos_puntos):
            motivo = "duplicado"
        if motivo is not None:
            descartados[motivo] = descartados.get(motivo, 0) + 1
            continue
        textos_puntos.append(_plano(p["texto"]))
        items.append({"tanda": tanda["id"], "clase": af.CLASE_CONTRADICCION, "grupo": tanda["grupo"], "texto": _plano(p["texto"]),
                      "origenes": orig, "campos": {}})
    if ctx.get("citados_recortados"):       # items que citan los URS de la tanda y no entraron bajo el tope: que no pase en silencio
        descartados["item_citado_sin_lugar"] = ctx["citados_recortados"]
    for motivo, clave in (("pagina_citada_sin_lugar", "paginas_sin_lugar"), ("pagina_recortada", "paginas_recortadas")):
        if ctx.get(clave):
            descartados[motivo] = ctx[clave]
    return {"forma_ok": True, "items": items, "documento": {}, "descartados": descartados, "vinculos": vinculos,
            "reglas_descartadas": reglas_descartadas}


def verificar_texto_editado(texto, item: dict, tanda: dict, paquete: dict):
    """Largo, ausencia de ids y normas, valores tecnicos y cifras con origen (y, en un desempeño, la cifra): el motivo de descarte o
    None si el texto que edito la persona vale."""
    if item.get("clase") in af.CLASES_DE_PUNTO:
        ctx = tf.contexto_de_tanda(tanda, paquete, por_citas=True)
        return _motivo_punto(texto, item.get("origenes") or [], ctx, paquete)
    if item.get("clase") in (CLASE_SIN_FUNCION, CLASE_LOGICA):          # es el texto del URS: no se edita aca
        return "forma"
    if not isinstance(texto, str) or ld._tiene_control(texto):
        return "forma"
    t = _plano(texto)
    largo = LARGO_POR_CLASE.get(item.get("clase"), LARGO_TEXTO)
    if not largo[0] <= len(t) <= largo[1]:
        return "largo"
    motivo = _sin_id_ni_norma(t, _fuente_norma((item.get("campos") or {}).get("urs_origen") or [], item.get("origenes") or [], paquete))
    if motivo:
        return motivo
    campos = item.get("campos") or {}
    base = _base(campos.get("urs_origen") or [], item.get("origenes") or [], paquete)
    motivo = _motivo_con_origen([t], base)
    if motivo:
        return motivo
    if item.get("clase") == "desempeno" and not um.figuras_de(t):
        return "desempeno_sin_cifra"
    return None


def fusionar_reglas(items: list, previas, paquete=None) -> tuple:
    """(items a conservar, [(id de fila, campos, origenes, texto)], fusionadas). Una regla que repite la de otra tanda no se pierde: en la
    fila que ya estaba queda la mas larga de las dos, con los URS y los origenes de ambas. Si los URS no entran, se conservan las dos. No
    muta las entradas."""
    reglas = [f for f in previas or [] if f.get("clase") == CLASE_REGLA and f.get("estado") != "descartado"]
    sueltos, cambios, n = [], {}, 0
    for it in items:
        for fila in (reglas if it["clase"] == CLASE_REGLA else ()):
            vigente = cambios.get(fila["id"]) or fila
            union = _unir_reglas(vigente, it) if _misma_regla(vigente, it, paquete) else None
            if union is not None:
                if any(union[k] != vigente[k] for k in union):
                    cambios[fila["id"]] = {**vigente, **union}
                n += 1
                break
        else:
            sueltos.append(it)
    return sueltos, [(i, c["campos"], c["origenes"], c["texto"]) for i, c in cambios.items()], n


def repetidos(items: list, previos, existentes, previas=()) -> tuple:
    """Pasada global al unir tandas: descarta lo casi igual a un requisito ya aceptado en otra tanda (`previos`, textos) o a otro de esta
    lista. Devuelve (aceptados, {"duplicado": n} o {}). `existentes` no se usa: esta version no agrega a un FRS guardado."""
    textos = [_plano(p) for p in previos or [] if isinstance(p, str)]
    # el texto de una fila de destino o de logica es el del URS, y una regla solo se compara con reglas: no cuentan como requisito ya redactado
    for f in previas or []:
        if f.get("clase") in (CLASE_SIN_FUNCION, CLASE_LOGICA, CLASE_REGLA) and _plano(f.get("texto") or "") in textos:
            textos.remove(_plano(f.get("texto") or ""))
    vistos = [(t, None) for t in textos]
    conjuntos = {frozenset(af.claves_de_origen(f.get("origenes"))) for f in previas or [] if f.get("clase") in af.CLASES_DE_PUNTO}
    reglas = [f for f in previas or [] if f.get("clase") == CLASE_REGLA]
    con_logica = {u for f in previas or [] if f.get("clase") == CLASE_LOGICA for u in f["campos"]["urs_origen"]}
    aceptados, n, unidas = [], 0, 0
    for it in items:
        if it["clase"] == CLASE_SIN_FUNCION:
            aceptados.append(it)
            continue
        if it["clase"] == CLASE_LOGICA:
            if it["campos"]["urs_origen"][0] in con_logica:
                n += not str(it.get("tanda") or "").startswith("B")      # la segunda busqueda confirma lo asentado: no es un repetido
                continue
            con_logica.update(it["campos"]["urs_origen"])
            aceptados.append(it)
            continue
        if it["clase"] == CLASE_REGLA:
            # solo se descarta si sus URS quedan en la otra: ya los tiene, o es de esta misma lista y le entran
            if (any(set(it["campos"]["urs_origen"]) <= set(r["campos"]["urs_origen"]) and _misma_regla(r, it) for r in reglas
                    if not any(r is a for a in aceptados)) or _absorber_en(aceptados, it)):
                unidas += 1
                continue
            reglas.append(it)
            aceptados.append(it)
            continue
        if it["clase"] in af.CLASES_DE_PUNTO:          # el mismo conjunto de fuentes es la misma contradiccion, aunque cambie la redaccion o la tanda
            clave = frozenset(af.claves_de_origen(it.get("origenes")))
            if clave and clave in conjuntos:
                n += 1
                continue
            conjuntos.add(clave)
        igual = next(((t, x) for t, x in vistos if um._parecido(it["texto"], t)), None)
        if igual is not None:
            n += 1
            if igual[1] is not None and igual[1]["clase"] == it["clase"] and it["clase"] not in af.CLASES_DE_PUNTO:
                _fusionar_urs(igual[1], it["campos"]["urs_origen"])       # contra lo de otras tandas solo hay texto: se descarta
            continue
        vistos.append((it["texto"], it))
        aceptados.append(it)
    return aceptados, {m: k for m, k in (("duplicado", n), (MOTIVO_REGLA_UNIDA, unidas)) if k}


def verificar_campos_editados(campos, item: dict, tanda: dict, paquete: dict):
    """Motivo cerrado o None: lo que la persona corrige en protocolo, rotulo o notificacion pasa por las mismas verificaciones que el
    texto (forma, largo, sin ids ni normas, valores tecnicos, cifras y acronimos con origen, protocolo como palabra de una fuente)."""
    if not isinstance(campos, dict) or not campos or not set(campos) <= set(CAMPOS_EDITABLES):
        return "forma"
    if any(not isinstance(v, str) or ld._tiene_control(v) for v in campos.values()):
        return "forma"
    if any(k not in EDITABLES_POR_CLASE.get(item.get("clase"), ()) for k in campos):
        return "campos_de_clase"
    nuevos = {**campos_vigentes(item), **{k: _plano(v) for k, v in campos.items()}}
    r = {"clase": item["clase"], "texto": item.get("texto") or "", **{k: nuevos.get(k, "") for k in CAMPOS_EDITABLES}}
    if not _campos_de_clase_ok(r):
        return "campos_de_clase"
    if not _largos_ok(r):
        return "largo"
    editadas = [r[k] for k in campos if r[k]]
    motivo = next((m for m in (_sin_id_ni_norma(t, _fuente_norma(nuevos.get("urs_origen") or [], item.get("origenes") or [], paquete))
                               for t in editadas) if m), None)
    if motivo:
        return motivo
    base = _base(nuevos.get("urs_origen") or [], item.get("origenes") or [], paquete)
    motivo = _motivo_con_origen([r[k] for k in campos if k != "protocolo" and r[k]], base)
    if motivo:
        return motivo
    if "protocolo" in campos and r["protocolo"] and not _palabra_en(r["protocolo"], base):
        return "protocolo_sin_origen"
    return None


def campos_ok(c, clase=None) -> bool:
    """Forma exacta de `campos` de un item (lo usa el perfil): los URS de origen (ids con forma de URS), protocolo, rotulo y notificacion;
    una regla lleva ademas entradas y resultado."""
    claves = _CLAVES_CAMPOS_REGLA if clase == CLASE_REGLA or (clase == "funcional" and isinstance(c, dict) and set(_DETALLE) & set(c)) else _CLAVES_CAMPOS
    return (isinstance(c, dict) and set(c) == claves and all(isinstance(c[k], str) for k in claves - {"urs_origen"})
            and isinstance(c["urs_origen"], list) and 1 <= len(c["urs_origen"]) <= URS_MAX
            and all(isinstance(x, str) and fu_urs.RE_ID_URS.fullmatch(x) for x in c["urs_origen"]) and len(set(c["urs_origen"])) == len(c["urs_origen"]))


def campos_destino_ok(c) -> bool:
    """Forma exacta de `campos` de una fila de destino: un solo URS y un destino de la lista cerrada."""
    return (isinstance(c, dict) and set(c) == _CLAVES_CAMPOS_DESTINO and isinstance(c["destino"], str) and c["destino"] in DESTINOS
            and isinstance(c["urs_origen"], list) and len(c["urs_origen"]) == 1
            and isinstance(c["urs_origen"][0], str) and bool(fu_urs.RE_ID_URS.fullmatch(c["urs_origen"][0])))


def campos_logica_ok(c) -> bool:
    """Forma exacta de `campos` de una fila de logica no documentada: un solo URS y, desde que se registran, las referencias «SIGLA:pN» de las
    paginas que recibio su tanda (las filas guardadas antes no las traen). `descartada` es el codigo del motivo por el que la verificacion
    descarto una regla propuesta para ese URS."""
    if not isinstance(c, dict):
        return False
    paginas = c.get("paginas", [])
    if not isinstance(paginas, list) or not all(isinstance(x, str) and tf._RE_REF_PAGINA.fullmatch(x) for x in paginas):
        return False
    if "descartada" in c and not (isinstance(c["descartada"], str) and c["descartada"] in MOTIVOS_DESCARTE):
        return False
    return (set(c) - {"paginas", "descartada"} == _CLAVES_CAMPOS_LOGICA and isinstance(c["urs_origen"], list) and len(c["urs_origen"]) == 1
            and isinstance(c["urs_origen"][0], str) and bool(fu_urs.RE_ID_URS.fullmatch(c["urs_origen"][0])))


def destino_de(item: dict):
    """El destino vigente de una fila: el que confirmo la persona o, si todavia no, el que propuso el modelo."""
    d = (item.get("confirmado") or {}).get("destino") or (item.get("campos") or {}).get("destino")
    return d if d in DESTINOS else None
