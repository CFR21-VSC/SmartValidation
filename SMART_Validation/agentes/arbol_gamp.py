"""Árbol de decisión de la categoría GAMP 5: código puro, sin red ni modelo.

El modelo solo contesta el formulario; la categoría la calcula este módulo.
"""
import json
import os

_RUTA_GUIA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guia_gamp.json")
SIN_DATO = "sin_dato"
# Niveles de adaptación de Q2, de menor a mayor, y la categoría provisional que da cada uno.
ORDEN_ADAPTACION = ["sin_mod", "config_basica", "config_avanzada", "codigo"]
CATEGORIA_POR_ADAPTACION = {"sin_mod": "3", "config_basica": "3", "config_avanzada": "4", "codigo": "5"}
# Categoría provisional de los tipos de sistema que no pasan por Q2 (una herramienta de uso general es 1).
CATEGORIA_POR_TIPO = {"plataforma": "1", "a_medida": "5", "herramienta": "1"}
# Pregunta que decide, en la categoría 4, si hay código a medida; sin su respuesta el árbol la pone en `faltantes`.
PREGUNTA_CODIGO_A_MEDIDA = "Q4_4"


def validar_guia(guia: dict) -> dict:
    ids = [p["id"] for p in guia["preguntas"]]
    if len(set(ids)) != len(ids):
        raise ValueError("guía con identificadores de pregunta repetidos")
    conocidos = set(ids)
    for cat, qids in guia["conjuntos"].items():
        for qid in qids:
            if qid not in conocidos:
                raise ValueError(f"el conjunto {cat} apunta a una pregunta inexistente: {qid}")
    for qid in guia.get("generales", []):
        if qid not in conocidos:
            raise ValueError(f"las generales apuntan a una pregunta inexistente: {qid}")
    informativas = {p["id"] for p in guia["preguntas"] if p.get("informativa")}
    for regla in guia["reclasificaciones"]:
        if regla["pregunta"] not in conocidos:
            raise ValueError(f"reclasificación sobre una pregunta inexistente: {regla['pregunta']}")
        if regla["pregunta"] in informativas:
            raise ValueError(f"una pregunta informativa no puede disparar una reclasificación: {regla['pregunta']}")
    for p in guia["preguntas"]:
        cond = p.get("no_resta_si")
        if cond is not None and cond.get("pregunta") not in conocidos:
            raise ValueError(f"no_resta_si apunta a una pregunta inexistente: {cond.get('pregunta')}")
    en_conjuntos = {q for qids in guia["conjuntos"].values() for q in qids}
    por_id = {p["id"]: p for p in guia["preguntas"]}
    for alerta in guia.get("alertas", []):
        q = alerta.get("pregunta")
        if q not in conocidos:
            raise ValueError(f"alerta sobre una pregunta inexistente: {q}")
        if por_id[q]["tipo"] != "si_no" or not por_id[q].get("informativa"):
            raise ValueError(f"una alerta tiene que ser una pregunta sí/no informativa: {q}")
        if q in en_conjuntos:
            raise ValueError(f"una alerta no puede estar en un conjunto de apoyo: {q}")
        if not alerta.get("codigo") or not alerta.get("mensaje"):
            raise ValueError(f"la alerta {q} necesita código y mensaje")
        if not isinstance(alerta.get("deriva", True), bool):
            raise ValueError(f"la alerta {q} tiene un valor de deriva que no es verdadero o falso")
    return guia


def preguntas_obligatorias(guia: dict) -> list:
    """Las preguntas que el árbol puede poner en `faltantes` según el camino (en el orden de la guía): las de las
    reclasificaciones y la del código a medida en la categoría 4. Sin su respuesta el árbol no puede cerrar el recorrido
    y deriva a una persona; se contestan siempre que el sistema pase por ellas. Q1 y Q2 tienen su propio tratamiento
    (piso y techo). El resto puede quedar en sin_dato barato."""
    deciden = {regla["pregunta"] for regla in guia["reclasificaciones"]} | {PREGUNTA_CODIGO_A_MEDIDA}
    return [p["id"] for p in guia["preguntas"] if p["id"] in deciden]


def cargar_guia() -> dict:
    with open(_RUTA_GUIA, encoding="utf-8") as f:
        return validar_guia(json.load(f))


def textos_para_panel(guia: dict = None) -> dict:
    """Los textos de la guía vigente que el panel necesita para mostrar un recorrido en palabras: por pregunta, su enunciado y,
    si es de opciones, el texto de cada opción. No es parte de lo que se guarda en la corrida: se arma al responder, con la
    guía de ahora (una corrida vieja puede traer preguntas u opciones que ya no están; el panel cae al código)."""
    guia = guia if guia is not None else cargar_guia()
    preguntas = {}
    for p in guia["preguntas"]:
        preguntas[p["id"]] = {"enunciado": p["texto"],
                              "opciones": {o["valor"]: o["texto"] for o in p.get("opciones", [])}}
    return {"version_guia": guia["version"], "preguntas": preguntas}


def _valores_validos(pregunta: dict) -> set:
    if pregunta["tipo"] == "opcion":
        base = {o["valor"] for o in pregunta["opciones"]}
    else:
        base = {"si", "no"}
    return base | {SIN_DATO}


def _humano(categoria, recorrido, faltantes, apoyo, avisos=None, piso=None, techo=None):
    if categoria is not None:
        piso = techo = categoria
    return {"resultado": "requiere_humano", "categoria": categoria, "recorrido": recorrido,
            "faltantes": faltantes, "apoyo": apoyo, "avisos": avisos or [],
            "piso_categoria": piso, "techo_categoria": techo}


def _categorias_por_adaptacion(q1):
    """Un software comercial con código a pedido queda en 4 (se deriva); un equipo con lógica a pedido puede llegar a 5."""
    return {**CATEGORIA_POR_ADAPTACION, "codigo": "4"} if q1 == "software" else CATEGORIA_POR_ADAPTACION


def _piso_y_techo(r, recorrido, q1):
    """Con Q2 sin dato: la categoría provisional de Q2_MIN y de Q2_MAX (sin reclasificaciones)."""
    por_adaptacion = _categorias_por_adaptacion(q1)
    minimo, maximo = r["Q2_MIN"], r["Q2_MAX"]
    if SIN_DATO not in (minimo, maximo) and ORDEN_ADAPTACION.index(minimo) > ORDEN_ADAPTACION.index(maximo):
        recorrido.append("No se puede determinar la adaptación: el mínimo y el máximo informados son incoherentes")
        return None, None
    piso = por_adaptacion.get(minimo)
    techo = por_adaptacion.get(maximo)
    recorrido.append("No se puede determinar la adaptación: como mínimo categoría "
                     f"{piso or 'sin dato'} y como máximo {techo or 'sin dato'}")
    return piso, techo


AVISO_CODIGO_A_MEDIDA = {"codigo": "codigo_a_medida", "mensaje": (
    "Hay código o lógica a medida (dentro del producto o en un componente aparte). El producto configurado queda en "
    "categoría 4; los componentes de categoría 5 se evalúan aparte. Lo decide una persona.")}


AVISO_EQUIPO_LOGICA = {"codigo": "equipo_logica_a_pedido", "mensaje": (
    "Equipo con lógica de control escrita a pedido. Hay dos lecturas posibles: categoría 3, si el equipo se recibió "
    "cerrado y solo se elige un formato, sin poder configurarlo ni salirse de la especificación; o categoría 5, por "
    "ser software hecho a medida. Lo decide QA.")}
AVISO_APLICACION_PLATAFORMA = {"codigo": "aplicacion_sobre_plataforma", "mensaje": (
    "Aplicación propia armada sobre una plataforma comercial sin programar. La plataforma es categoría 1; la "
    "aplicación construida encima se trata como componente de categoría 5 y se evalúa aparte.")}


def _no_resta(pregunta: dict, r: dict) -> bool:
    cond = pregunta.get("no_resta_si")
    return cond is not None and r[cond["pregunta"]] == cond["respuesta"]


def calcular(respuestas: dict, guia: dict) -> dict:
    """Categoría, apoyo y avisos a partir de las respuestas; las alertas (preguntas que derivan) se aplican al final."""
    por_id = {p["id"]: p for p in guia["preguntas"]}
    r = {}
    for qid, p in por_id.items():
        valor = respuestas.get(qid, SIN_DATO)
        if valor not in _valores_validos(p):
            raise ValueError(f"valor no permitido para {qid}")
        r[qid] = valor
    resultado = _calcular(r, guia, por_id)
    for alerta in guia.get("alertas", []):
        if r[alerta["pregunta"]] != "si":
            continue
        deriva = alerta.get("deriva", True)
        resultado["recorrido"].append(f"{alerta['pregunta']} = si → alerta {alerta['codigo']}: no cambia la categoría"
                                      + (", pero se deriva a una persona" if deriva else " ni deriva; solo avisa"))
        resultado["avisos"].append({"codigo": alerta["codigo"], "mensaje": alerta["mensaje"]})
        if deriva:
            resultado["resultado"] = "requiere_humano"
    return resultado


def _calcular(r: dict, guia: dict, por_id: dict) -> dict:

    recorrido: list = []
    apoyo_vacio = {"a_favor": 0, "en_contra": 0, "sin_dato": 0}

    q1 = r["Q1"]
    codigo_a_medida = False   # producto comercial configurado con código a medida: queda en 4 y deriva
    if q1 == SIN_DATO:
        return _humano(None, ["Q1 sin dato → no se puede identificar el tipo de sistema"], ["Q1"], apoyo_vacio)
    if q1 == "aplicacion_plataforma":
        recorrido.append("Q1 = aplicacion_plataforma → la plataforma es categoría 1; la aplicación armada encima "
                         "se trata como componente de categoría 5 y se evalúa aparte → se deriva a una persona")
        return _humano("1", recorrido, [], apoyo_vacio, [AVISO_APLICACION_PLATAFORMA])
    if q1 in ("software", "equipo"):
        recorrido.append(f"Q1 = {q1} → se evalúa la adaptación")
        q2 = r["Q2"]
        if q2 == SIN_DATO:
            recorrido.append("Q2 sin dato → no se puede determinar el nivel de adaptación")
            piso, techo = _piso_y_techo(r, recorrido, q1)
            return _humano(None, recorrido, ["Q2"], apoyo_vacio, piso=piso, techo=techo)
        actual = _categorias_por_adaptacion(q1)[q2]
        recorrido.append(f"Q2 = {q2} → categoría provisional {actual}")
        if q1 == "software" and q2 == "codigo":
            codigo_a_medida = True
        if q1 == "equipo" and q2 == "codigo":
            recorrido.append("Equipo con lógica de control escrita a pedido: puede ser categoría 3 (equipo cerrado del que "
                             "solo se elige un formato) o 5 (software a medida) → se deriva a una persona, sin categoría propuesta")
            return _humano(None, recorrido, [], apoyo_vacio, [AVISO_EQUIPO_LOGICA], piso="3", techo="5")
    else:
        actual = CATEGORIA_POR_TIPO[q1]
        recorrido.append(f"Q1 = {q1} → categoría provisional {actual}")

    q3 = r["Q3"]
    if q3 == SIN_DATO:
        recorrido.append("Q3 sin dato → no cambia la categoría, pero queda sin informar el rigor de validación")
    else:
        recorrido.append(f"Q3 = {q3} → no cambia la categoría (define el rigor de validación)")

    visitadas = {actual}
    faltantes: list = []
    avisos: list = []
    cambio = True
    while cambio:
        cambio = False
        for regla in guia["reclasificaciones"]:
            if regla["de"] != actual:
                continue
            valor = r[regla["pregunta"]]
            if valor == SIN_DATO:
                if regla["pregunta"] not in faltantes:
                    faltantes.append(regla["pregunta"])
                continue
            if valor != regla["respuesta"]:
                continue
            if regla["a"] in visitadas:
                recorrido.append(f"{regla['pregunta']} = {valor} llevaría a la categoría {regla['a']}, "
                                 "ya visitada → se ignora")
                continue
            recorrido.append(f"{regla['pregunta']} = {valor} → pasa de categoría {actual} a {regla['a']}")
            actual = regla["a"]
            visitadas.add(actual)
            cambio = True
            break

    if actual == "4":
        valor = r[PREGUNTA_CODIGO_A_MEDIDA]
        if valor == "si":
            codigo_a_medida = True
        elif valor == SIN_DATO and not codigo_a_medida and PREGUNTA_CODIGO_A_MEDIDA not in faltantes:
            faltantes.append(PREGUNTA_CODIGO_A_MEDIDA)
    if codigo_a_medida:
        recorrido.append("Hay código a medida en un producto comercial configurado → queda en categoría 4, se avisa que los "
                         "componentes de categoría 5 se evalúan aparte y se deriva a una persona")
        avisos.append(AVISO_CODIGO_A_MEDIDA)

    conjunto = guia["conjuntos"][actual]
    apoyo = dict(apoyo_vacio)
    contadas = [q for q in conjunto if not por_id[q].get("informativa")]   # las informativas se preguntan pero no cuentan
    for qid in contadas:
        valor = r[qid]
        if valor == SIN_DATO:
            if not _no_resta(por_id[qid], r):   # D-057: la vía que no hace falta tampoco cuenta como sin dato
                apoyo["sin_dato"] += 1
        elif valor == por_id[qid].get("apoya_en", {}).get(actual, por_id[qid]["apoya"]):
            apoyo["a_favor"] += 1
        elif _no_resta(por_id[qid], r):
            continue   # una de las dos vías hacia la categoría: que no se dé la otra no pesa en contra
        else:
            apoyo["en_contra"] += 1
    recorrido.append(f"Categoría {actual}: sobre {len(contadas)} preguntas contadas, {apoyo['a_favor']} respuestas a favor, "
                     f"{apoyo['en_contra']} en contra, {apoyo['sin_dato']} sin dato")

    if codigo_a_medida or faltantes or apoyo["sin_dato"] * 2 > len(contadas) or apoyo["en_contra"] > apoyo["a_favor"]:
        return _humano(actual, recorrido, faltantes, apoyo, avisos)
    return {"resultado": "propuesta", "categoria": actual, "recorrido": recorrido,
            "faltantes": faltantes, "apoyo": apoyo, "avisos": avisos,
            "piso_categoria": actual, "techo_categoria": actual}
