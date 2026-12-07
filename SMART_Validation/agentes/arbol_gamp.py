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
        # El "salvo" es una condición de la regla, no la pregunta que la dispara: puede ser informativa
        # (no cuenta en el apoyo), pero tiene que existir.
        salvo = regla.get("salvo")
        if salvo is not None and salvo.get("pregunta") not in conocidos:
            raise ValueError(f"el salvo de una reclasificación apunta a una pregunta inexistente: {salvo.get('pregunta')}")
    return guia


def cargar_guia() -> dict:
    with open(_RUTA_GUIA, encoding="utf-8") as f:
        return validar_guia(json.load(f))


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


def _piso_y_techo(r, recorrido):
    """Con Q2 sin dato: la categoría provisional de Q2_MIN y de Q2_MAX (sin reclasificaciones)."""
    minimo, maximo = r["Q2_MIN"], r["Q2_MAX"]
    if SIN_DATO not in (minimo, maximo) and ORDEN_ADAPTACION.index(minimo) > ORDEN_ADAPTACION.index(maximo):
        recorrido.append("No se puede determinar la adaptación: el mínimo y el máximo informados son incoherentes")
        return None, None
    piso = CATEGORIA_POR_ADAPTACION.get(minimo)
    techo = CATEGORIA_POR_ADAPTACION.get(maximo)
    recorrido.append("No se puede determinar la adaptación: como mínimo categoría "
                     f"{piso or 'sin dato'} y como máximo {techo or 'sin dato'}")
    return piso, techo


AVISO_COMPONENTE_APARTE = {"codigo": "componente_aparte", "mensaje": (
    "Hay código o lógica a medida en un componente separado del sistema principal. Ese componente se clasifica "
    "aparte (normalmente categoría 5); la categoría informada corresponde al sistema principal.")}


def calcular(respuestas: dict, guia: dict) -> dict:
    por_id = {p["id"]: p for p in guia["preguntas"]}
    r = {}
    for qid, p in por_id.items():
        valor = respuestas.get(qid, SIN_DATO)
        if valor not in _valores_validos(p):
            raise ValueError(f"valor no permitido para {qid}")
        r[qid] = valor

    recorrido: list = []
    apoyo_vacio = {"a_favor": 0, "en_contra": 0, "sin_dato": 0}

    q1 = r["Q1"]
    if q1 == SIN_DATO:
        return _humano(None, ["Q1 sin dato → no se puede identificar el tipo de sistema"], ["Q1"], apoyo_vacio)
    if q1 in ("software", "equipo"):
        recorrido.append(f"Q1 = {q1} → se evalúa la adaptación")
        q2 = r["Q2"]
        if q2 == SIN_DATO:
            recorrido.append("Q2 sin dato → no se puede determinar el nivel de adaptación")
            piso, techo = _piso_y_techo(r, recorrido)
            return _humano(None, recorrido, ["Q2"], apoyo_vacio, piso=piso, techo=techo)
        actual = CATEGORIA_POR_ADAPTACION[q2]
        recorrido.append(f"Q2 = {q2} → categoría provisional {actual}")
    else:
        actual = {"plataforma": "1", "a_medida": "5", "herramienta": "3"}[q1]
        recorrido.append(f"Q1 = {q1} → categoría provisional {actual}")

    q3 = r["Q3"]
    if q3 == SIN_DATO:
        recorrido.append("Q3 sin dato → no cambia la categoría, pero queda sin informar el rigor de validación")
    else:
        recorrido.append(f"Q3 = {q3} → no cambia la categoría (define el rigor de validación)")

    visitadas = {actual}
    faltantes: list = []
    avisos: list = []
    derivar = False   # una regla no se aplicó por su "salvo": la decisión es de una persona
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
            salvo = regla.get("salvo")
            if salvo is not None and regla["a"] not in visitadas:
                v_salvo = r[salvo["pregunta"]]
                if v_salvo == salvo["respuesta"]:
                    recorrido.append(f"{regla['pregunta']} = {valor} llevaría a la categoría {regla['a']}, pero "
                                     f"{salvo['pregunta']} = {v_salvo} (el código a medida está en un componente aparte) "
                                     "→ no se reclasifica y se deriva a una persona")
                    derivar = True
                    if AVISO_COMPONENTE_APARTE not in avisos:
                        avisos.append(AVISO_COMPONENTE_APARTE)
                    continue
                if v_salvo == SIN_DATO:
                    recorrido.append(f"{regla['pregunta']} = {valor} llevaría a la categoría {regla['a']}, pero "
                                     f"{salvo['pregunta']} sin dato → no se puede decidir y se deriva a una persona")
                    if salvo["pregunta"] not in faltantes:
                        faltantes.append(salvo["pregunta"])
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

    conjunto = guia["conjuntos"][actual]
    apoyo = dict(apoyo_vacio)
    contadas = [q for q in conjunto if not por_id[q].get("informativa")]   # las informativas se preguntan pero no cuentan
    for qid in contadas:
        valor = r[qid]
        if valor == SIN_DATO:
            apoyo["sin_dato"] += 1
        elif valor == por_id[qid]["apoya"]:
            apoyo["a_favor"] += 1
        else:
            apoyo["en_contra"] += 1
    recorrido.append(f"Categoría {actual}: sobre {len(contadas)} preguntas contadas, {apoyo['a_favor']} respuestas a favor, "
                     f"{apoyo['en_contra']} en contra, {apoyo['sin_dato']} sin dato")

    if derivar or faltantes or apoyo["sin_dato"] * 2 > len(contadas) or apoyo["en_contra"] > apoyo["a_favor"]:
        return _humano(actual, recorrido, faltantes, apoyo, avisos)
    return {"resultado": "propuesta", "categoria": actual, "recorrido": recorrido,
            "faltantes": faltantes, "apoyo": apoyo, "avisos": avisos,
            "piso_categoria": actual, "techo_categoria": actual}
