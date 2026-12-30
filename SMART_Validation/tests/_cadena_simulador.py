"""Proveedor de IA SIMULADO y determinista para la cadena completa de agentes. Corre dentro del proceso del servidor de prueba
(lo instala `_cadena_servidor.py`). Contesta con la forma que pide cada esquema y arma la respuesta SOLO con lo que llega en el mensaje:
si al agente no le llega una fuente, no la puede citar. Cada llamada queda anotada en una bitacora (JSONL) y las fallas se siembran con
«perillas» (un JSON que se relee en cada llamada). Todo el texto es inventado."""
import json
import os
import re
import threading

_CANDADO = threading.Lock()
_ATRIBUTOS = re.compile(r'([\w-]+)="([^"]*)"')


def _bloques(etiqueta: str, texto: str) -> list:
    """[(atributos, cuerpo)] de cada `<etiqueta ...>cuerpo</etiqueta>` del mensaje."""
    patron = re.compile(rf"<{etiqueta}(?=[\s>])([^>]*)>(.*?)</{etiqueta}>", re.S)
    return [(dict(_ATRIBUTOS.findall(a)), c.strip("\n")) for a, c in patron.findall(texto)]


def marca(texto: str) -> str:
    """Las dos palabras inventadas que identifican una funcion (van despues de «ficha»)."""
    m = re.search(r"ficha (\w+) (\w+)", texto or "")
    return f"{m.group(1)} {m.group(2)}" if m else ""


def _minuscula(t: str) -> str:
    return t[:1].lower() + t[1:]


# ── lector ───────────────────────────────────────────────────────────────

def levantamiento(usuario: str, perillas: dict) -> dict:
    items = []
    for attrs, cuerpo in _bloques("pagina", usuario):
        lineas = [x.strip() for x in cuerpo.split("\n") if x.strip()]
        for i, linea in enumerate(lineas[:-1]):
            m = re.fullmatch(r"(\d+\.\d+) Registro (\w+) (\w+)", linea)
            if not m:
                continue
            frase = lineas[i + 1]
            items.append({"tipo": "funciones", "seccion": linea, "nombre": f"Registro {m.group(2)} {m.group(3)}", "detalle": frase[:300],
                          "citas": [{"pagina": int(attrs["n"]), "cita": frase[:200]}]})
    return {"items": items, "alertas": []}


def depuracion(usuario: str, perillas: dict) -> dict:
    modulos = {}
    for attrs, cuerpo in _bloques("item", usuario):
        m = re.search(r"módulo (\w+)", cuerpo)
        if m:
            modulos.setdefault(m.group(1), []).append(attrs["id"])
    return {"repetidos": [], "modulos": [{"nombre": n, "ids": ids} for n, ids in modulos.items() if len(ids) > 1], "declaraciones": []}


# ── Gampi y Mapi ─────────────────────────────────────────────────────────

GAMP = {"Q1": "software", "Q2": "config_avanzada", "Q3_1": "si", "Q3_2": "si", "Q3_3": "si", "Q3_4": "no"}


def gampi(usuario: str, esquema: dict, perillas: dict) -> dict:
    ids = esquema["properties"]["respuestas"]["items"]["properties"]["pregunta_id"]["enum"]
    descripcion = " ".join((_bloques("descripcion_sistema", usuario) or [({}, "")])[0][1].split())
    cita = descripcion[:60].rsplit(" ", 1)[0]
    out = []
    for p in ids:
        opcion = GAMP.get(p, "sin_dato")
        dato = opcion != "sin_dato"
        out.append({"pregunta_id": p, "opcion": opcion, "fundamento": "Lo dice la descripción del sistema." if dato else "",
                    "cita": cita if dato else ""})
    return {"respuestas": out}


_CLAVES_OP = ("op", "paso", "paso_b", "campo", "valor", "accion_dato", "fuera_sistema", "despues_de", "hasta", "salidas", "fuente", "cita",
              "funcion_id", "motivo")


def _op(**kw):
    d = {k: None for k in _CLAVES_OP}
    d["fuente"] = "propuesto"
    d.update(kw)
    return d


def mapeador(usuario: str, perillas: dict) -> dict:
    """Un paso por cada «Recibimos <algo> en <puesto> y lo anotamos en <lugar>.» de la respuesta, encadenados."""
    bloques = _bloques("respuesta", usuario)
    texto = bloques[-1][1] if bloques else ""
    ops, n = [], 0
    for n, (que, quien, donde) in enumerate(re.findall(r"Recibimos (.+?) en (.+?) y lo anotamos en (.+?)\.", texto), 1):
        alias = f"n{n}"
        ops += [_op(op="agregar_paso", paso=alias, valor=f"Recibir {que}", fuente="persona", cita=f"Recibimos {que}",
                    despues_de=f"n{n - 1}" if n > 1 else None),
                _op(op="modificar_paso", paso=alias, campo="quien", valor=quien, fuente="persona", cita=quien),
                _op(op="modificar_paso", paso=alias, campo="donde", valor=donde, fuente="persona", cita=donde),
                _op(op="modificar_paso", paso=alias, campo="dato", valor=f"Datos de {que}", accion_dato="crea")]
    if n:
        ops.append(_op(op="marcar_fin", paso=f"n{n}"))
    return {"operaciones": ops, "pregunta": None, "resumen_para_confirmar": "Se recibe y se anota." if n else None}


# ── HLRA y VP ────────────────────────────────────────────────────────────

def _items_de_fuentes(usuario: str) -> list:
    """[(ref, nombre, detalle, tipo)] de los `<item>` de un mensaje de redactor."""
    out = []
    for attrs, cuerpo in _bloques("item", usuario):
        lineas = [x for x in cuerpo.split("\n") if x and not x.startswith("<cita")]
        if "ref" in attrs and len(lineas) >= 2:
            out.append((attrs["ref"], lineas[0], lineas[1], attrs.get("tipo", "")))
    return out


def hlra(usuario: str, esquema: dict, perillas: dict) -> dict:
    items = [i for i in _items_de_fuentes(usuario) if marca(i[2]) and "<" not in i[2] and "‹" not in i[2]]
    org = lambda ref: [{"tipo": "manual", "ref": ref}]      # noqa: E731
    funciones = [{"funcion": nombre, "impacto": detalle, "criticidad": "critica", "verif_oq": "si", "origenes": org(ref)}
                 for ref, nombre, detalle, _ in items[:4]]
    brechas = [{"titulo": f"Control pendiente de {marca(d)}", "descripcion": d, "control": "Revisar el registro cada vez que se usa",
                "impacto": d, "severidad": "mayor", "tema": "ninguno",
                "contradiccion": False, "origenes": org(ref)} for ref, _, d, _t in items[4:6]]
    salida = {"alcance_incluido": [{"texto": d, "origenes": org(r)} for r, _, d, _t in items[:3]], "alcance_excluido": [],
              "procesos": [{"proceso": n, "funcion_sistema": d, "criticidad": "alta", "origenes": org(r)} for r, n, d, _t in items[:2]],
              "funciones": funciones, "brechas": brechas,
              "contexto": [{"factor": f, "nivel": "Alta", "descripcion": "El sistema conserva los registros que usa el proceso descrito."}
                           for f in esquema["properties"]["contexto"]["items"]["properties"]["factor"]["enum"]],
              "indice": {k: {"valor": v, "justificacion": "Los registros del sistema sostienen decisiones del proceso descrito."}
                         for k, v in (("S", 4), ("P", 2), ("D", 2))},
              "estrategia": [{"tipo": "verificar_funcion", "referencia": f["funcion"], "origenes": f["origenes"]} for f in funciones[:3]]}
    if "arbol" in salida or "conclusion" in esquema["properties"]:
        salida["conclusion"] = []
    return {k: v for k, v in salida.items() if k in esquema["properties"]}


def vp(usuario: str, esquema: dict, perillas: dict) -> dict:
    unidades = [(a["tipo"], a["ref"], c) for a, c in _bloques("item", usuario) if "tipo" in a and 25 <= len(c) <= 280 and marca(c)]
    def lista(desde, hasta):
        return [{"texto": t, "origenes": [{"tipo": tipo, "ref": ref}]} for tipo, ref, t in unidades[desde:hasta]]
    return {"proposito": lista(0, 1), "alcance_incluido": lista(1, 3), "alcance_excluido": [], "estrategia": lista(3, 5)}


# ── URS ──────────────────────────────────────────────────────────────────

def urs(usuario: str, perillas: dict) -> dict:
    grupo = (_bloques("grupos", usuario) or [({}, "Otras funciones")])[0][1].strip()
    requisitos = []
    for ref, _nombre, detalle, _tipo in _items_de_fuentes(usuario):
        m = re.fullmatch(r"El sistema (\w+) (.+?) con carácter (\w+) y prioridad (\w+)\..*", detalle, re.S)
        if not m:
            continue
        verbo, resto, caracter, prioridad = m.groups()
        infinitivo = {"registra": "Registrar", "calcula": "Calcular", "aplica": "Aplicar", "envía": "Enviar", "deja": "Dejar"}[verbo]
        requisitos.append({"clase": "funcional", "grupo": grupo, "texto": f"{infinitivo} {resto}",
                           "origenes": [{"tipo": "manual", "ref": ref}], "tipo_propuesto": "M" if caracter == "obligatorio" else "D",
                           "criticidad_propuesta": {"crítica": "CRITICO", "alta": "ALTO", "media": "MEDIO"}[prioridad], "tema": "ninguno",
                           "hlra_ref": "", "nota_ref": "", "carencia": False})
    return {"requisitos": requisitos, "puntos_abiertos": []}


# ── FRS ──────────────────────────────────────────────────────────────────

def frs(usuario: str, perillas: dict) -> dict:
    items = _items_de_fuentes(usuario)
    paginas = _bloques("pagina", usuario)
    omitir = set(perillas.get("frs_omitir") or [])
    requisitos, sin_funcion, logica = [], [], []
    if 'modo="logica"' in usuario.split("\n", 1)[0]:      # segunda busqueda: solo reglas y lo que sigue sin logica
        for attrs, texto in _bloques("urs", usuario):
            u = attrs.get("id")
            paginas_de_regla = [a["ref"] for a, c in paginas if u in (perillas.get("frs_regla_en_busqueda") or [])]
            if not paginas_de_regla:
                logica.append({"urs": u})
                continue
            requisitos.append({"clase": "regla", "texto": f"El sistema aplica la regla de {_minuscula(texto)}", "urs_origen": [u],
                               "origenes": [{"tipo": "pagina", "ref": paginas_de_regla[0]}], "protocolo": "", "rotulo": "Regla del requisito",
                               "notificacion": "", "entradas": "los datos cargados en el sistema", "resultado": "el resultado informado"})
        return {"requisitos": requisitos, "sin_funcion": [], "logica_no_documentada": logica, "contradicciones": []}
    for attrs, texto in _bloques("urs", usuario):
        u, m = attrs.get("id"), marca(texto)
        if not u or u in omitir or (perillas.get("frs_omitir_en_repesca_no") and attrs.get("x")):
            continue
        if "control manual por procedimiento" in texto:
            sin_funcion.append({"urs": u, "destino": "procedimiento"})
            continue
        if "regla interna no documentada" in texto:      # lleva igual su requisito funcional; aca queda asentado que falta la logica
            logica.append({"urs": u})
        origenes = [{"tipo": "manual", "ref": ref} for ref, _n, d, _t in items if m and m in d][:1]
        origenes += [{"tipo": "pagina", "ref": a["ref"]} for a, c in paginas if m and m in c][:1]
        r = {"clase": "funcional", "texto": f"El sistema permite {_minuscula(texto)}", "urs_origen": [u], "origenes": origenes,
             "protocolo": "", "rotulo": "", "notificacion": "", "entradas": "", "resultado": ""}
        requisitos.append(r)
        if texto.lower().startswith("calcular") and origenes:       # la regla va ademas del requisito funcional que cubre al URS
            requisitos.append({**r, "clase": "regla", "texto": f"El sistema calcula la ficha {m} desde las lecturas ingresadas",
                               "rotulo": f"Cálculo de la ficha {m}", "entradas": f"Las lecturas ingresadas de la ficha {m}",
                               "resultado": f"El valor de la ficha {m}"})
        if perillas.get("frs_ref_ajeno") == u:
            requisitos.append({**r, "texto": f"El sistema conserva {_minuscula(texto)}",
                               "origenes": [{"tipo": "manual", "ref": "d" * 32 + ":" + "0" * 16}]})
        if perillas.get("frs_de_mas") == u:
            requisitos.append({**r, "texto": f"El sistema permite {_minuscula(texto)}", "urs_origen": ["URS-999"]})
    return {"requisitos": requisitos, "sin_funcion": sin_funcion, "logica_no_documentada": logica, "contradicciones": []}


# ── RA ───────────────────────────────────────────────────────────────────

def ra(usuario: str, perillas: dict) -> dict:
    if "<solo_fuentes>" in usuario:
        return {"riesgos": [], "exclusiones": []}
    omitir = set(perillas.get("ra_omitir") or [])
    juntos = list(perillas.get("ra_excluir_juntos") or [])
    items = _items_de_fuentes(usuario)
    frs_por_urs = {}
    for attrs, texto in _bloques("frs", usuario):
        texto = texto.split("\n<regla")[0]          # las reglas van como hijos: el control que se copia es el requisito
        for u in attrs.get("urs", "").split():
            frs_por_urs.setdefault(u, (attrs["id"], texto))
    urs_del_mensaje = _bloques("urs", usuario) or [({"id": a["urs"]}, c) for a, c in _bloques("repesca", usuario)]
    riesgos, excluidos = [], []
    for attrs, texto in urs_del_mensaje:
        u = attrs.get("id")
        if not u or u in omitir:
            continue
        if u in juntos:
            excluidos.append(u)
            continue
        control, origenes = "", []
        if u in frs_por_urs:
            control, origenes = frs_por_urs[u][1], [{"tipo": "frs", "ref": frs_por_urs[u][0]}]
        m = marca(texto)
        origenes += [{"tipo": "manual", "ref": ref} for ref, _n, d, _t in items if m and m in d][:1]
        riesgos.append({"urs": [u], "peligro": f"Una falla impide {_minuscula(texto)}", "control": control, "origenes": origenes, "mitigacion": "",
                        "S": 4, "P": 2, "D": 2, "Pres": 2, "Dres": 2, "respaldo_residual": "ninguno", "fundamento": "Sin ese registro se pierde el dato del proceso", "gap": "", "fc": "",
                        "origen_peligro": [{"tipo": "urs", "ref": u}], "contradiccion": False})
    exclusiones = [{"urs": excluidos, "motivo": "Se atiende por un procedimiento de la organización y no tiene un modo de falla propio"}] if excluidos else []
    return {"riesgos": riesgos, "exclusiones": exclusiones}


def filas(usuario: str, esquema: dict) -> dict:
    props = esquema["$defs"]["fila"]["properties"]
    if "inicial_descuenta" in props:
        n = len(re.findall(r'id="(r\d+)"', usuario))
        return {"filas": [{"id": f"r{k:02d}", "inicial_descuenta": "ninguno", "deteccion_inicial": "evidente", "requisitos_ajenos": [],
                           "fundamento": ""} for k in range(1, n + 1)]}
    return {"filas": [{"id": i, "efecto": "detecta", "misma_funcion": False, "eludible": False, "cita": "", "impide_esta_falla": "no_aplica",
                       "revela_esta_falla": "si"} for i in re.findall(r'<riesgo id="(r\d+)"', usuario)]}


def responder(usuario: str, esquema: dict, perillas: dict) -> tuple:
    """(nombre del agente, salida)."""
    claves = set(esquema.get("properties") or {})
    if claves == {"items", "alertas"}:
        return "lector", levantamiento(usuario, perillas)
    if "repetidos" in claves:
        return "depuracion", depuracion(usuario, perillas)
    if "respuestas" in claves:
        return "gampi", gampi(usuario, esquema, perillas)
    if "operaciones" in claves:
        return "mapeador", mapeador(usuario, perillas)
    if "resultados" in claves:
        return "verificador", {"resultados": [{"id": i, "veredicto": "sostenido", "motivo": "ninguno", "fragmentos": []}
                                              for i in re.findall(r'<item id="(i\d+)"', usuario)]}
    if "proposito" in claves:
        return "VP", vp(usuario, esquema, perillas)
    if "alcance_incluido" in claves:
        return "HLRA", hlra(usuario, esquema, perillas)
    if "puntos_abiertos" in claves:
        return "URS", urs(usuario, perillas)
    if "contradicciones" in claves and "requisitos" in claves:
        return "FRS", frs(usuario, perillas)
    if "riesgos" in claves:
        return "RA", ra(usuario, perillas)
    if "duplicados" in claves:
        return "RA_consolida", {k: [] for k in claves}
    if "filas" in claves:
        return "RA_filas", filas(usuario, esquema)
    raise AssertionError(f"esquema sin simulador: {sorted(claves)}")


class Simulado:
    nombre = "simulado"

    def pedir(self, *, sistema, usuario, esquema, modelo, max_tokens, esfuerzo=None, espera_s=120, reintentos=2):
        from agentes import proveedor
        try:
            with open(os.environ["CADENA_PERILLAS"], encoding="utf-8") as f:
                perillas = json.load(f)
        except (OSError, ValueError):
            perillas = {}
        try:
            agente, salida = responder(usuario, esquema, perillas)
        except Exception as e:      # una falla del simulador tiene que verse en la bitacora, no perderse en un error del proveedor
            _anotar({"agente": "ERROR", "error": repr(e), "usuario": usuario})
            raise
        texto = json.dumps(salida, ensure_ascii=False)
        _anotar({"agente": agente, "modelo": modelo, "usuario": usuario, "salida": texto})
        entrada, salen = proveedor.TOKENS_SIMULADOS
        return proveedor.Respuesta(texto, entrada, salen, "end_turn", 0, 0, modelo)


def _anotar(registro: dict) -> None:
    with _CANDADO, open(os.environ["CADENA_BITACORA"], "a", encoding="utf-8") as f:
        f.write(json.dumps(registro, ensure_ascii=False) + "\n")
