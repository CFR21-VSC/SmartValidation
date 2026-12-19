"""Mapa de proceso de Mapi: estructura, validacion y aplicacion de operaciones, origen por campo y huecos.

Todo es funcion pura sobre diccionarios JSON (sin base ni modelo). El modelo NUNCA escribe: propone operaciones y este
modulo valida y aplica las que cumplen las reglas; el resto se descarta y se cuenta por motivo (codigo cerrado, nunca
texto). Los textos que llegan (persona, modelo) son datos no confiables: largo acotado, sin caracteres de control.
"""
import copy
import re
import unicodedata

FORMATO = 1
CAMPOS = ("proceso", "quien", "donde", "dato")
ACCIONES_DATO = ("entra", "crea", "modifica", "sale")
FUENTES_MODELO = ("persona", "ficha", "manual", "propuesto")
ORIGENES = ("persona", "ficha", "manual", "propuesto", "pendiente")
OPS_MODELO = ("agregar_paso", "modificar_paso", "unir_pasos", "conectar", "marcar_decision", "marcar_inicio",
              "marcar_fin", "marcar_pendiente", "vincular_funcion")
OPS_PERSONA = OPS_MODELO + ("quitar_paso", "desconectar", "quitar_decision", "desvincular_funcion")
CLAVES_OP = ("op", "paso", "paso_b", "campo", "valor", "accion_dato", "fuera_sistema", "despues_de", "hasta", "salidas",
             "fuente", "cita", "funcion_id", "motivo")
MAX_PASOS, MAX_SALIDAS, MAX_SALIDAS_SIMPLES, MAX_TURNOS, MAX_OPS_TURNO = 60, 8, 3, 40, 12
TEXTO_MAX, ETIQUETA_MAX, RESPUESTA_MAX, CITA_MIN = 200, 80, 1500, 3

_RE_ID = re.compile(r"P[1-9][0-9]{0,2}", re.ASCII)
_RE_ALIAS = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,15}", re.ASCII)
_RE_FUNCION = re.compile(r"[A-Za-z0-9._:-]{1,40}", re.ASCII)
_DELIM = re.compile(r"<\s*/?\s*(respuesta|estado|huecos|hueco|funciones|ficha|mapa)", re.IGNORECASE)
_ROLES = ("analista", "jefe", "jefa", "responsable", "supervis", "operador", "operari", "gerente", "gerencia", "director",
          "direccion", "calidad", "laboratorio", "sector", "area", "departamento", "administrador", "usuario", "tecnic",
          "auditor", "qa", "qc", "it", "sistemas", "mantenimiento", "produccion", "compras", "deposito", "almacen",
          "recepcion", "planta", "ingenieria", "validacion", "regulatorio", "cliente", "proveedor", "equipo", "comite",
          "coordinador", "encargado", "personal", "rrhh", "logistica", "administracion", "seguridad", "quimic",
          "farmaceutic", "biolog", "microbiolog", "tecnica", "tecnico")


def norm(t) -> str:
    """Comparacion tolerante: NFKD sin tildes, minusculas, espacios colapsados."""
    if not isinstance(t, str):
        return ""
    base = unicodedata.normalize("NFKD", t)
    sin = "".join(c for c in base if not unicodedata.combining(c))
    return " ".join(sin.casefold().split())


def limpiar(t, maximo=TEXTO_MAX):
    """Texto de una linea, sin caracteres de control ni de formato; None si no sirve o excede el largo."""
    if not isinstance(t, str):
        return None
    if any(unicodedata.category(c)[0] == "C" and c not in "\n\t" for c in t):
        return None
    t = " ".join(unicodedata.normalize("NFKC", t).split())
    return t if 1 <= len(t) <= maximo else None


def sanear_respuesta(t):
    """Respuesta de la persona tal como la ve el modelo: sin control/formato, delimitadores neutralizados. None si invalida."""
    if not isinstance(t, str):
        return None
    t = "".join(c for c in unicodedata.normalize("NFKC", t) if c in "\n\t" or unicodedata.category(c)[0] != "C")
    t = "\n".join(" ".join(l.split()) for l in t.splitlines())
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    if not t or len(t) > RESPUESTA_MAX:
        return None
    return neutralizar(t)


def neutralizar(t: str) -> str:
    return _DELIM.sub(lambda m: "‹" + m.group(0)[1:], t)


def parece_persona(t: str) -> bool:
    """QUIEN es un rol o sector, nunca una persona con nombre: un mail, un telefono o dos o tres palabras capitalizadas sin
    ninguna palabra de rol se rechazan."""
    if "@" in t or sum(c.isdigit() for c in t) >= 7:
        return True
    palabras = t.split()
    if 2 <= len(palabras) <= 3 and all(re.fullmatch(r"[A-ZÁÉÍÓÚÑ][a-záéíóúñü]+", p) for p in palabras):
        return not any(norm(p).startswith(r) for p in palabras for r in _ROLES)
    return False


# ── estructura ──────────────────────────────────────────────────────────────────────────────────────────────────
def campo_vacio() -> dict:
    return {"v": None, "o": None}


def origen(t, turno=None, fuente=None, pagina=None, confirmado=False) -> dict:
    return {"t": t, "turno": turno, "fuente": fuente, "pagina": pagina, "confirmado": bool(confirmado)}


def mapa_vacio() -> dict:
    return {"formato": FORMATO, "estado": "abierto", "turnos": 0, "sig_id": 1, "inicio": None, "pasos": [],
            "conexiones": [], "pregunta_abierta": None}


def paso_nuevo(pid: str, proceso: str, o: dict) -> dict:
    return {"id": pid, "estado": "borrador", "confirmado_por": None, "confirmado_en": None, "fin": False,
            "proceso": {"v": proceso, "o": o}, "quien": campo_vacio(), "donde": {"v": None, "o": None, "fuera": False},
            "dato": {"v": None, "o": None, "accion": None}, "decision": None, "funciones": []}


def buscar(mapa, pid):
    for p in mapa["pasos"]:
        if p["id"] == pid:
            return p
    return None


def valido(mapa) -> bool:
    """Forma minima de un mapa guardado (lo que se lee de la base no se asume bien formado)."""
    try:
        return (isinstance(mapa, dict) and mapa.get("formato") == FORMATO and isinstance(mapa["pasos"], list)
                and isinstance(mapa["conexiones"], list) and isinstance(mapa["sig_id"], int)
                and all(isinstance(p, dict) and _RE_ID.fullmatch(str(p.get("id"))) for p in mapa["pasos"]))
    except (KeyError, TypeError):
        return False


def aristas(mapa) -> list:
    """(desde, hasta, etiqueta) de las conexiones simples y de las salidas de cada decision con destino."""
    ids = {p["id"] for p in mapa["pasos"]}
    out = [(c["desde"], c["hasta"], None) for c in mapa["conexiones"] if c["desde"] in ids and c["hasta"] in ids]
    for p in mapa["pasos"]:
        d = p.get("decision")
        if d:
            out += [(p["id"], s["destino"], s["etiqueta"]) for s in d["salidas"] if s.get("destino") in ids]
    return out


# ── aplicacion de operaciones ───────────────────────────────────────────────────────────────────────────────────
class _Descarte(Exception):
    def __init__(self, motivo):
        super().__init__(motivo)
        self.motivo = motivo


def _resolver(mapa, alias, ref, obligatorio=True):
    if ref is None:
        if obligatorio:
            raise _Descarte("referencia")
        return None
    if not isinstance(ref, str):
        raise _Descarte("referencia")
    if ref in alias:
        return alias[ref]
    if _RE_ID.fullmatch(ref) and buscar(mapa, ref) is not None:
        return ref
    raise _Descarte("paso_inexistente")


_PARADAS = frozenset(("para", "como", "este", "esta", "esto", "desde", "hasta", "entre", "sobre", "luego", "cada", "todo",
                      "toda", "todos", "tambien", "donde", "cuando", "hace", "hacer", "con", "los", "las", "una", "uno"))
CITA_MIN_VERIFICABLE, CITA_MIN_PALABRAS = 12, 2


def _raices(t) -> set:
    """Raices (4 letras) de las palabras significativas: tolera conjugaciones y plurales («recibir» ~ «recibimos»)."""
    return {w[:4] for w in re.findall(r"[a-z0-9]{4,}", norm(t)) if w not in _PARADAS}


def sostiene(valor, fuente, cita) -> bool:
    """¿La fuente (respuesta de la persona o ficha) sostiene este valor? Dos caminos, nada mas:
    (A) el valor normalizado (4 caracteres o mas) esta contenido en la fuente; o
    (B) la cita (12 caracteres o mas, 2 palabras o mas) esta literal en la fuente Y contiene las raices de todas las palabras
        significativas del valor. Con valor None (conexiones) solo rige lo literal de la cita. Una cita real pero ajena al
        valor, o un valor sin respaldo, no alcanzan."""
    nf = norm(fuente)
    if valor is not None:
        nv = norm(valor)
        if len(nv) >= 4 and nv in nf:
            return True
    c = norm(cita) if isinstance(cita, str) else ""
    if len(c) < CITA_MIN_VERIFICABLE or len(c.split()) < CITA_MIN_PALABRAS or c not in nf:
        return False
    if valor is None:
        return True
    rv = _raices(valor)
    return bool(rv) and rv <= _raices(c)


def _origen_de_op(op, ctx, valor=None):
    """Origen del dato segun la fuente que declara el modelo y lo que el codigo puede comprobar (ver `sostiene`)."""
    if ctx["autoridad"] == "persona":
        return origen("persona", None, "edición directa"), False
    fuente = op.get("fuente")
    if fuente not in FUENTES_MODELO:
        raise _Descarte("fuente")
    if fuente == "persona" and sostiene(valor, ctx["respuesta"], op.get("cita")):
        return origen("persona", ctx["turno"], f"turno {ctx['turno']}"), False
    if fuente == "ficha" and sostiene(valor, ctx["ficha"], op.get("cita")):
        return origen("ficha", None, "ficha del sistema"), False
    if fuente == "manual":
        f = ctx["funciones"].get(op.get("funcion_id"))
        if f:
            return origen("manual", None, f.get("nombre"), f.get("pagina")), False
    return origen("propuesto", ctx["turno"], "propuesto por el agente"), fuente != "propuesto"


def _poner(paso, campo, valor, o, ctx, extra=None):
    actual = paso[campo]
    if ctx["autoridad"] != "persona":
        if paso["estado"] == "confirmado":
            raise _Descarte("paso_confirmado")
        previo = actual.get("o")
        if (actual.get("v") is not None and previo and (previo["t"] in ("persona", "ficha", "manual") or (previo["t"] == "propuesto" and previo.get("confirmado")))
                and norm(actual["v"]) != norm(valor) and o["t"] != "persona"):
            raise _Descarte("pisa_dato")
        if actual.get("v") is not None and norm(actual["v"]) == norm(valor) and previo and previo["t"] != "propuesto" \
                and o["t"] == "propuesto":
            return
    elif paso["estado"] == "confirmado":
        paso["estado"], paso["confirmado_por"], paso["confirmado_en"] = "borrador", None, None
    actual["v"], actual["o"] = valor, o
    for k, v in (extra or {}).items():
        actual[k] = v


def _texto(op, maximo=TEXTO_MAX):
    t = limpiar(op.get("valor"), maximo)
    if t is None:
        raise _Descarte("texto")
    return t


def _aplicar_inner(mapa, op, ctx, alias):
    nombre = op.get("op")
    if nombre not in (OPS_PERSONA if ctx["autoridad"] == "persona" else OPS_MODELO):
        raise _Descarte("operacion")
    if ctx["autoridad"] != "persona" and mapa.get("estado") == "cerrado":
        raise _Descarte("mapa_cerrado")
    if nombre == "agregar_paso":
        if len(mapa["pasos"]) >= MAX_PASOS:
            raise _Descarte("tope_pasos")
        nom = op.get("paso")
        if nom is not None and (not isinstance(nom, str) or not _RE_ALIAS.fullmatch(nom) or _RE_ID.fullmatch(nom)
                                or nom in alias):
            raise _Descarte("alias")
        texto = _texto(op)
        o, degradado = _origen_de_op(op, ctx, texto)
        despues = _resolver(mapa, alias, op.get("despues_de"), False)
        pid = f"P{mapa['sig_id']}"
        mapa["sig_id"] += 1
        paso = paso_nuevo(pid, texto, o)
        if despues:
            i = next(k for k, p in enumerate(mapa["pasos"]) if p["id"] == despues)
            mapa["pasos"].insert(i + 1, paso)
            previo = buscar(mapa, despues)
            if ctx["autoridad"] != "persona" and previo["estado"] == "confirmado":
                ctx["avisos"].append("flujo_confirmado")      # el paso se crea, pero sin conectarlo a uno confirmado
            elif not previo["decision"] and not previo["fin"] and sum(c["desde"] == despues for c in mapa["conexiones"]) < MAX_SALIDAS_SIMPLES:
                mapa["conexiones"].append({"desde": despues, "hasta": pid, "o": copy.deepcopy(o)})
        else:
            mapa["pasos"].append(paso)
        if mapa["inicio"] is None and not despues:
            mapa["inicio"] = pid
        if nom:
            alias[nom] = pid
        return degradado
    pid = _resolver(mapa, alias, op.get("paso"))
    paso = buscar(mapa, pid)
    if nombre not in ("quitar_paso",) and ctx["autoridad"] != "persona" and paso["estado"] == "confirmado":
        raise _Descarte("paso_confirmado")
    if nombre == "modificar_paso":
        campo = op.get("campo")
        if campo not in CAMPOS:
            raise _Descarte("campo")
        valor = _texto(op)
        if campo == "quien" and parece_persona(valor):
            raise _Descarte("quien_parece_persona")
        o, degradado = _origen_de_op(op, ctx, valor)
        extra = None
        if campo == "donde":
            fuera = op.get("fuera_sistema")
            if fuera is None:
                fuera = norm(valor).startswith("fuera del sistema") or paso["donde"].get("fuera", False)
            if not isinstance(fuera, bool):
                raise _Descarte("forma")
            extra = {"fuera": fuera}
        elif campo == "dato":
            acc = op.get("accion_dato")
            if acc is not None and acc not in ACCIONES_DATO:
                raise _Descarte("accion_dato")
            extra = {"accion": acc if acc is not None else paso["dato"].get("accion")}
        _poner(paso, campo, valor, o, ctx, extra)
        return degradado
    if nombre == "unir_pasos":
        otro_id = _resolver(mapa, alias, op.get("paso_b"))
        if otro_id == pid:
            raise _Descarte("mismo_paso")
        otro = buscar(mapa, otro_id)
        if ctx["autoridad"] != "persona" and otro["estado"] == "confirmado":
            raise _Descarte("paso_confirmado")
        for c in CAMPOS:
            if paso[c]["v"] is None and otro[c]["v"] is not None:
                paso[c] = copy.deepcopy(otro[c])
        paso["fin"] = paso["fin"] or otro["fin"]
        if paso["decision"] is None and otro["decision"] is not None:
            paso["decision"] = otro["decision"]
        for f in otro["funciones"]:
            if all(f["id"] != g["id"] for g in paso["funciones"]):
                paso["funciones"].append(f)
        mapa["pasos"] = [p for p in mapa["pasos"] if p["id"] != otro_id]
        _redirigir(mapa, otro_id, pid)
        return False
    if nombre == "conectar":
        hasta = _resolver(mapa, alias, op.get("hasta"))
        if paso["decision"]:
            raise _Descarte("es_decision")
        if hasta == pid:
            raise _Descarte("mismo_paso")
        if any(c["desde"] == pid and c["hasta"] == hasta for c in mapa["conexiones"]):
            raise _Descarte("repetida")
        if sum(c["desde"] == pid for c in mapa["conexiones"]) >= MAX_SALIDAS_SIMPLES:
            raise _Descarte("tope_salidas")
        o, degradado = _origen_de_op(op, ctx)
        mapa["conexiones"].append({"desde": pid, "hasta": hasta, "o": o})
        paso["fin"] = False
        return degradado
    if nombre == "marcar_decision":
        pregunta = _texto(op)
        sal = op.get("salidas")
        if not isinstance(sal, list) or not 2 <= len(sal) <= MAX_SALIDAS:
            raise _Descarte("salidas")
        o, degradado = _origen_de_op(op, ctx, pregunta)
        salidas, etiquetas = [], set()
        for s in sal:
            if not isinstance(s, dict) or set(s) != {"etiqueta", "destino"}:
                raise _Descarte("salidas")
            et = limpiar(s["etiqueta"], ETIQUETA_MAX)
            if et is None or norm(et) in etiquetas:
                raise _Descarte("salidas")
            etiquetas.add(norm(et))
            salidas.append({"etiqueta": et, "destino": _resolver(mapa, alias, s["destino"], False), "o": copy.deepcopy(o)})
        previa = (paso["decision"] or {}).get("pregunta", {}).get("o")
        if ctx["autoridad"] != "persona" and previa and o["t"] != "persona" and (
                previa["t"] in ("persona", "ficha", "manual") or (previa["t"] == "propuesto" and previa.get("confirmado"))):
            raise _Descarte("pisa_dato")
        paso["decision"] = {"pregunta": {"v": pregunta, "o": o}, "salidas": salidas}
        paso["fin"] = False
        mapa["conexiones"] = [c for c in mapa["conexiones"] if c["desde"] != pid]
        if ctx["autoridad"] == "persona" and paso["estado"] == "confirmado":
            paso["estado"], paso["confirmado_por"], paso["confirmado_en"] = "borrador", None, None
        return degradado
    if nombre == "marcar_inicio":
        mapa["inicio"] = pid
        return False
    if nombre == "marcar_fin":
        if paso["decision"]:
            raise _Descarte("es_decision")
        paso["fin"] = True
        mapa["conexiones"] = [c for c in mapa["conexiones"] if c["desde"] != pid]
        return False
    if nombre == "marcar_pendiente":
        campo = op.get("campo")
        if campo not in CAMPOS:
            raise _Descarte("campo")
        if paso[campo]["v"] is not None:
            raise _Descarte("ya_tiene_valor")
        paso[campo]["o"] = origen("pendiente", ctx["turno"], "la persona no lo sabe todavía")
        return False
    if nombre == "vincular_funcion":
        fid = op.get("funcion_id")
        if fid not in ctx["funciones"]:
            raise _Descarte("funcion_desconocida")
        if any(f["id"] == fid for f in paso["funciones"]):
            raise _Descarte("repetida")
        o = origen("persona", None, "edición directa") if ctx["autoridad"] == "persona" \
            else origen("propuesto", ctx["turno"], "propuesto por el agente")
        paso["funciones"].append({"id": fid, "o": o})
        return False
    # solo la persona (edicion directa)
    if nombre == "quitar_paso":
        mapa["pasos"] = [p for p in mapa["pasos"] if p["id"] != pid]
        mapa["conexiones"] = [c for c in mapa["conexiones"] if pid not in (c["desde"], c["hasta"])]
        for p in mapa["pasos"]:
            for s in (p["decision"] or {}).get("salidas", []):
                if s["destino"] == pid:
                    s["destino"] = None
        if mapa["inicio"] == pid:
            mapa["inicio"] = None
        return False
    if nombre == "desconectar":
        hasta = _resolver(mapa, alias, op.get("hasta"))
        antes = len(mapa["conexiones"])
        mapa["conexiones"] = [c for c in mapa["conexiones"] if not (c["desde"] == pid and c["hasta"] == hasta)]
        if len(mapa["conexiones"]) == antes:
            raise _Descarte("no_existe")
        return False
    if nombre == "quitar_decision":
        if not paso["decision"]:
            raise _Descarte("no_existe")
        paso["decision"] = None
        return False
    if nombre == "desvincular_funcion":
        antes = len(paso["funciones"])
        paso["funciones"] = [f for f in paso["funciones"] if f["id"] != op.get("funcion_id")]
        if len(paso["funciones"]) == antes:
            raise _Descarte("no_existe")
        return False
    raise _Descarte("operacion")


def _referentes(mapa, pid) -> list:
    """Pasos cuyas conexiones o salidas de decision llevan a `pid`."""
    ids = {c["desde"] for c in mapa["conexiones"] if c["hasta"] == pid}
    for p in mapa["pasos"]:
        if any(x.get("destino") == pid for x in (p["decision"] or {}).get("salidas", [])):
            ids.add(p["id"])
    return sorted(ids)


def _reabrir(mapa, ids) -> None:
    for i in ids:
        p = buscar(mapa, i)
        if p is not None and p["estado"] == "confirmado":
            p["estado"], p["confirmado_por"], p["confirmado_en"] = "borrador", None, None


def _aplicar_una(mapa, op, ctx, alias):
    """Aplica una operacion. El modelo nunca altera el flujo de un paso confirmado; una edicion directa que toca un paso
    confirmado (o cuyo flujo cambia) lo devuelve a borrador para que una persona lo vuelva a confirmar."""
    nombre = op.get("op")
    persona = ctx["autoridad"] == "persona"
    p_ref = op.get("paso") if isinstance(op.get("paso"), str) else None
    b_ref = op.get("paso_b") if isinstance(op.get("paso_b"), str) else None
    pid = alias.get(p_ref, p_ref)
    otro = alias.get(b_ref, b_ref)
    tocar = []
    if nombre == "unir_pasos" and otro and buscar(mapa, otro) is not None:
        refs = _referentes(mapa, otro)
        if not persona and any(buscar(mapa, r)["estado"] == "confirmado" for r in refs):
            raise _Descarte("flujo_confirmado")
        tocar += refs
    if nombre == "quitar_paso" and pid and buscar(mapa, pid) is not None:
        tocar += _referentes(mapa, pid)
    if nombre == "marcar_inicio" and mapa["inicio"]:
        tocar.append(mapa["inicio"])
    if nombre == "agregar_paso" and isinstance(op.get("despues_de"), str):
        tocar.append(alias.get(op["despues_de"], op["despues_de"]))
    degradado = _aplicar_inner(mapa, op, ctx, alias)
    if persona:
        if nombre not in ("agregar_paso", "quitar_paso") and pid:
            tocar.append(pid)
        _reabrir(mapa, tocar)
    return degradado


def _redirigir(mapa, viejo, nuevo):
    vistos, conex = set(), []
    for c in mapa["conexiones"]:
        d, h = (nuevo if c["desde"] == viejo else c["desde"]), (nuevo if c["hasta"] == viejo else c["hasta"])
        if d != h and (d, h) not in vistos:
            vistos.add((d, h))
            conex.append({**c, "desde": d, "hasta": h})
    mapa["conexiones"] = conex
    for p in mapa["pasos"]:
        for s in (p["decision"] or {}).get("salidas", []):
            if s["destino"] == viejo:
                s["destino"] = nuevo
    if mapa["inicio"] == viejo:
        mapa["inicio"] = nuevo


def aplicar_operaciones(mapa, operaciones, *, autoridad="modelo", turno=None, respuesta="", ficha="", funciones=None):
    """Aplica las operaciones validas sobre una COPIA del mapa. Devuelve (mapa_nuevo, {"aplicadas": n, "descartadas":
    {motivo: n}, "degradadas": n}). `degradadas`: aplicadas cuyo origen declarado no se pudo verificar (quedan «propuesto»).
    autoridad="persona" es la edicion directa: sin modelo, origen siempre «persona»."""
    nuevo = copy.deepcopy(mapa)
    ctx = {"autoridad": autoridad, "turno": turno, "respuesta": respuesta or "", "ficha": ficha or "",
           "funciones": {f["id"]: f for f in (funciones or [])}}
    res = {"aplicadas": 0, "descartadas": {}, "degradadas": 0}
    ctx["avisos"] = []
    alias = {}
    for op in operaciones if isinstance(operaciones, list) else []:
        trabajo = copy.deepcopy(nuevo)
        try:
            if not isinstance(op, dict) or any(k not in CLAVES_OP for k in op):
                raise _Descarte("forma")
            if autoridad != "persona" and set(op) != set(CLAVES_OP):
                raise _Descarte("forma")
            degradado = _aplicar_una(trabajo, op, ctx, alias)
        except _Descarte as e:
            res["descartadas"][e.motivo] = res["descartadas"].get(e.motivo, 0) + 1
            continue
        nuevo = trabajo
        for motivo in ctx["avisos"]:
            res["descartadas"][motivo] = res["descartadas"].get(motivo, 0) + 1
        ctx["avisos"] = []
        res["aplicadas"] += 1
        res["degradadas"] += 1 if degradado else 0
    res["alias"] = alias
    return nuevo, res


# ── confirmacion (solo personas) ────────────────────────────────────────────────────────────────────────────────
def campos_propuestos(paso, mapa=None) -> list:
    """Campos, vinculos y (si se pasa el mapa) conexiones salientes cuyo origen es «propuesto» y todavia nadie confirmo."""
    out = []
    for c in CAMPOS:
        o = paso[c].get("o")
        if paso[c]["v"] is not None and o and o["t"] == "propuesto" and not o.get("confirmado"):
            out.append(c)
    d = paso.get("decision")
    if d and (sin_confirmar(d["pregunta"]["o"]) or any(sin_confirmar(x["o"]) for x in d["salidas"])):
        out.append("decision")
    out += [f"funcion:{f['id']}" for f in paso["funciones"] if f["o"]["t"] == "propuesto" and not f["o"].get("confirmado")]
    if mapa is not None:
        out += [f"conexion:{c['desde']}>{c['hasta']}" for c in mapa["conexiones"]
                if c["desde"] == paso["id"] and c["o"]["t"] == "propuesto" and not c["o"].get("confirmado")]
    return out


def sin_confirmar(o) -> bool:
    return bool(o) and o["t"] == "propuesto" and not o.get("confirmado")


def aristas_publicables(mapa) -> list:
    """Como `aristas`, pero sin las conexiones ni salidas de decision propuestas por el agente que nadie confirmo."""
    ids = {p["id"] for p in mapa["pasos"]}
    out = [(c["desde"], c["hasta"], None) for c in mapa["conexiones"]
           if c["desde"] in ids and c["hasta"] in ids and not sin_confirmar(c["o"])]
    for p in mapa["pasos"]:
        d = p.get("decision")
        if d and not sin_confirmar(d["pregunta"]["o"]):
            out += [(p["id"], s["destino"], s["etiqueta"]) for s in d["salidas"] if s.get("destino") in ids and not sin_confirmar(s["o"])]
    return out


def confirmar_campos(mapa, pid, usuario, ahora) -> dict:
    """La persona acepta lo propuesto de un paso: el origen sigue siendo «propuesto» pero queda confirmado por ella."""
    nuevo = copy.deepcopy(mapa)
    paso = buscar(nuevo, pid)
    if paso is None:
        raise ValueError("paso")
    marca = {"confirmado": True, "confirmado_por": usuario, "confirmado_en": ahora}
    for c in CAMPOS:
        o = paso[c].get("o")
        if o and o["t"] == "propuesto":
            o.update(marca)
    d = paso.get("decision")
    if d:
        for o in [d["pregunta"]["o"]] + [s["o"] for s in d["salidas"]]:
            if o["t"] == "propuesto":
                o.update(marca)
    for f in paso["funciones"]:
        if f["o"]["t"] == "propuesto":
            f["o"].update(marca)
    for c in nuevo["conexiones"]:
        if c["desde"] == pid and c["o"]["t"] == "propuesto":
            c["o"].update(marca)
    return nuevo


def confirmar_paso(mapa, pid, usuario, ahora) -> dict:
    """Confirma el paso entero. Falla (ValueError con el motivo) si quedan campos vacios sin marcar, propuestos sin
    confirmar o un paso sin QUIEN/DONDE/DATO."""
    paso = buscar(mapa, pid)
    if paso is None:
        raise ValueError("paso")
    if campos_propuestos(paso, mapa):
        raise ValueError("propuestos_sin_confirmar")
    if paso["estado"] == "confirmado":
        return mapa      # ya estaba confirmado: nada cambia (ni se vuelve a sellar con otra fecha)
    for c in CAMPOS:
        if paso[c]["v"] is None and not (paso[c]["o"] and paso[c]["o"]["t"] == "pendiente"):
            raise ValueError("campo_vacio")
    nuevo = copy.deepcopy(mapa)
    p = buscar(nuevo, pid)
    p["estado"], p["confirmado_por"], p["confirmado_en"] = "confirmado", usuario, ahora
    return nuevo


def reabrir_paso(mapa, pid) -> dict:
    nuevo = copy.deepcopy(mapa)
    p = buscar(nuevo, pid)
    if p is None:
        raise ValueError("paso")
    p["estado"], p["confirmado_por"], p["confirmado_en"] = "borrador", None, None
    return nuevo


# ── huecos: la completitud la decide el codigo ───────────────────────────────────────────────────────────────────
ROTULO = {"proceso": "qué se hace", "quien": "quién", "donde": "dónde", "dato": "dato"}
_PRIO = {"sin_pasos": 5, "sin_inicio": 10, "sin_fin": 20, "salida_sin_destino": 30, "decision_incompleta": 35,
         "inalcanzable": 40, "sin_salida": 45, "sin_quien": 50, "sin_dato": 60, "sin_donde": 70,
         "propuesto_sin_confirmar": 80, "sin_confirmar": 90, "sin_accion_dato": 95, "pendiente": 100}
_AVISOS = ("sin_accion_dato", "pendiente")


def _alcanzables(mapa) -> set:
    if mapa["inicio"] is None:
        return set()
    sig = {}
    for d, h, _ in aristas(mapa):
        sig.setdefault(d, []).append(h)
    visto, pila = set(), [mapa["inicio"]]
    while pila:
        x = pila.pop()
        if x not in visto:
            visto.add(x)
            pila += sig.get(x, [])
    return visto


def huecos(mapa) -> list:
    """Lista ordenada por importancia. `bloqueante` impide cerrar el mapa. Textos fijos (nunca texto libre del mapa)."""
    out = []

    def h(tipo, texto, paso=None, campo=None):
        out.append({"id": f"{tipo}:{paso or '-'}:{campo or '-'}", "tipo": tipo, "paso": paso, "campo": campo,
                    "bloqueante": tipo not in _AVISOS, "prioridad": _PRIO[tipo], "texto": texto})

    pasos = mapa["pasos"]
    if not pasos:
        h("sin_pasos", "Todavía no hay ningún paso en el mapa.")
        return out
    if mapa["inicio"] is None:
        h("sin_inicio", "No está marcado con qué paso empieza el proceso.")
    if not any(p["fin"] for p in pasos):
        h("sin_fin", "No hay ningún paso marcado como final del proceso.")
    alc = _alcanzables(mapa)
    con_salida = {d for d, _, _ in aristas(mapa)}
    for p in pasos:
        n = p["id"]
        if mapa["inicio"] is not None and n not in alc:
            h("inalcanzable", f"Al paso {n} no se llega desde el inicio.", n)
        if not p["fin"] and not p["decision"] and n not in con_salida:
            h("sin_salida", f"El paso {n} no lleva a ningún otro paso y no está marcado como final.", n)
        d = p["decision"]
        if d:
            if len(d["salidas"]) < 2:
                h("decision_incompleta", f"La decisión del paso {n} tiene menos de dos salidas.", n, "decision")
            for s in d["salidas"]:
                if s["destino"] is None or buscar(mapa, s["destino"]) is None:
                    h("salida_sin_destino", f"La decisión del paso {n} tiene una salida que no lleva a ningún paso.", n, "decision")
                    break
        for campo, tipo in (("quien", "sin_quien"), ("dato", "sin_dato"), ("donde", "sin_donde")):
            f = p[campo]
            if f["v"] is None:
                if f["o"] and f["o"]["t"] == "pendiente":
                    h("pendiente", f"El paso {n} tiene pendiente: {ROTULO[campo]}.", n, campo)
                else:
                    h(tipo, f"El paso {n} no tiene {'' if campo == 'dato' else ''}{ROTULO[campo]}.", n, campo)
        if p["dato"]["v"] is not None and p["dato"].get("accion") is None:
            h("sin_accion_dato", f"En el paso {n} falta aclarar si el dato entra, se crea, se modifica o sale.", n, "dato")
        for c in campos_propuestos(p, mapa):
            h("propuesto_sin_confirmar", f"En el paso {n} hay algo propuesto por el agente que nadie confirmó.", n, c)
        if p["estado"] != "confirmado":
            h("sin_confirmar", f"El paso {n} todavía no fue confirmado por una persona.", n)
    out.sort(key=lambda x: (x["prioridad"], x["paso"] or "", x["campo"] or ""))
    return out


def pregunta_de_hueco(hueco) -> dict | None:
    """Pregunta fija para un hueco (la usa el codigo cuando el modelo no formula una)."""
    if hueco is None:
        return None
    t, p = hueco["tipo"], hueco["paso"]
    textos = {
        "sin_pasos": ("¿Qué proceso querés mapear? Contame con qué paso empieza.", None, "proceso"),
        "sin_inicio": ("¿Con qué paso empieza el proceso?", None, "proceso"),
        "sin_fin": ("¿Cómo termina el proceso? ¿Cuál es el último paso?", None, "proceso"),
        "salida_sin_destino": (f"En la decisión del paso {p}, ¿a qué paso lleva cada salida?", p, "decision"),
        "decision_incompleta": (f"En la decisión del paso {p}, ¿cuáles son las salidas posibles?", p, "decision"),
        "inalcanzable": (f"¿Qué paso lleva al paso {p}?", p, "proceso"),
        "sin_salida": (f"Después del paso {p}, ¿qué sigue? ¿O es el final del proceso?", p, "proceso"),
        "sin_quien": (f"En el paso {p}, ¿qué rol o sector lo hace?", p, "quien"),
        "sin_dato": (f"En el paso {p}, ¿qué dato entra, se crea, se modifica o sale?", p, "dato"),
        "sin_donde": (f"En el paso {p}, ¿dónde se hace: en qué sistema o pantalla, o fuera del sistema (papel, planilla)?", p, "donde"),
        "propuesto_sin_confirmar": (f"Revisá lo propuesto en el paso {p}: ¿lo confirmás o lo corregís?", p, hueco["campo"]),
        "sin_confirmar": (f"¿Confirmás el paso {p}?", p, None),
        "sin_accion_dato": (f"En el paso {p}, ¿el dato entra, se crea, se modifica o sale?", p, "dato"),
    }
    if t not in textos:
        return None
    texto, paso, campo = textos[t]
    opciones = ["Entra", "Se crea", "Se modifica", "Sale"] if t == "sin_accion_dato" else None
    return {"texto": texto, "sobre_paso": paso, "campo": campo, "opciones": opciones}
