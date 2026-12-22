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
# Etiquetas que el codigo ofrece como opciones para la accion del dato (misma fuente que las que reconoce `accion_de_etiqueta`).
ETIQUETAS_ACCION_DATO = {"Entra": "entra", "Se crea": "crea", "Se modifica": "modifica", "Sale": "sale"}
FUENTES_MODELO = ("persona", "ficha", "manual", "propuesto")
ORIGENES = ("persona", "ficha", "manual", "propuesto", "pendiente")
OPS_MODELO = ("agregar_paso", "modificar_paso", "unir_pasos", "conectar", "marcar_decision", "marcar_inicio",
              "marcar_fin", "marcar_pendiente", "vincular_funcion", "copiar_paso")
OPS_PERSONA = OPS_MODELO + ("quitar_paso", "desconectar", "quitar_decision", "desvincular_funcion", "mover_paso")
CLAVES_OP = ("op", "paso", "paso_b", "campo", "valor", "accion_dato", "fuera_sistema", "despues_de", "hasta", "salidas",
             "fuente", "cita", "funcion_id", "motivo")
MAX_PASOS, MAX_SALIDAS, MAX_SALIDAS_SIMPLES, MAX_TURNOS, MAX_OPS_TURNO = 60, 8, 3, 300, 20
TEXTO_MAX, ETIQUETA_MAX, RESPUESTA_MAX = 200, 80, 1500
MOTIVOS_RETIRO = ("quitado", "reemplazado", "descartado")
MAX_ID, MAX_RETIRADOS = 999, 600           # el id mas alto que _RE_ID acepta; tope de la lista de retirados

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
                and all(isinstance(p, dict) and _RE_ID.fullmatch(str(p.get("id"))) for p in mapa["pasos"])
                and ("retirados" not in mapa or _retirados_validos(mapa["retirados"])))
    except (KeyError, TypeError):
        return False


_RE_HUELLA = re.compile(r"[0-9a-f]{64}", re.ASCII)


def _num_id(pid) -> int:
    return int(str(pid)[1:]) if _RE_ID.fullmatch(str(pid)) else 0


def ids_usados(mapa) -> set:
    """Ids de los pasos presentes y de los retirados: ninguno de ellos se vuelve a asignar."""
    return {p["id"] for p in mapa["pasos"]} | {r["id"] for r in (mapa.get("retirados") or [])}


def sig_id_seguro(mapa) -> int:
    """Siguiente numero de paso que nunca coincide con un id presente o retirado (aunque sig_id guardado haya quedado atras)."""
    return max(int(mapa["sig_id"]), max((_num_id(i) for i in ids_usados(mapa)), default=0) + 1)


def retirar(mapa, paso, *, motivo, rev_base, reemplazado_por=()) -> None:
    """Registra un paso retirado (solo agregar): id, motivo, revision base y huella del contenido; nunca su texto. `paso` es
    el dict del paso, que se retira ANTES de borrarlo."""
    from .mapeador_huella import huella_paso
    if motivo not in MOTIVOS_RETIRO:
        raise ValueError("motivo_retiro")
    lista = mapa.setdefault("retirados", [])
    if any(r["id"] == paso["id"] for r in lista):
        return
    lista.append({"id": paso["id"], "rev_base": int(rev_base), "motivo": motivo, "huella": huella_paso(paso),
                  "reemplazado_por": [x for x in reemplazado_por if isinstance(x, str) and _RE_ID.fullmatch(x)]})
    if len(lista) > MAX_RETIRADOS:
        del lista[: len(lista) - MAX_RETIRADOS]


def fusionar_retirados(actual: dict, restaurado: dict) -> dict:
    """Copia de `restaurado` (al volver a una revision o deshacer un turno) con los retirados del mapa vigente sumados a los
    suyos, sin duplicar por id y sin los que vuelven a estar presentes: un id retirado no reaparece ni se reusa. El contador
    de ids tampoco baja."""
    nuevo = copy.deepcopy(restaurado)
    presentes = {p["id"] for p in nuevo["pasos"]}
    vistos, lista = set(), []
    for r in list(nuevo.get("retirados") or []) + list(actual.get("retirados") or []):
        if r["id"] not in presentes and r["id"] not in vistos:
            vistos.add(r["id"])
            lista.append(copy.deepcopy(r))
    if lista:
        nuevo["retirados"] = lista[-MAX_RETIRADOS:]
    else:
        nuevo.pop("retirados", None)
    nuevo["sig_id"] = max(int(actual["sig_id"]), int(nuevo["sig_id"]), sig_id_seguro(nuevo))
    return nuevo


def _retirados_validos(lista) -> bool:
    if not isinstance(lista, list) or len(lista) > MAX_RETIRADOS:
        return False
    vistos = set()
    for r in lista:
        if not isinstance(r, dict) or set(r) != {"id", "rev_base", "motivo", "huella", "reemplazado_por"}:
            return False
        if not _RE_ID.fullmatch(str(r["id"])) or r["id"] in vistos or r["motivo"] not in MOTIVOS_RETIRO:
            return False
        if not isinstance(r["rev_base"], int) or isinstance(r["rev_base"], bool) or not _RE_HUELLA.fullmatch(str(r["huella"])):
            return False
        if not isinstance(r["reemplazado_por"], list) or any(not _RE_ID.fullmatch(str(x)) for x in r["reemplazado_por"]):
            return False
        vistos.add(r["id"])
    return True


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
        if buscar(mapa, alias[ref]) is None:         # el alias apunta a un paso que ya no existe (unido en este turno)
            raise _Descarte("paso_inexistente")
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
    degradado = fuente != "propuesto"
    if degradado and fuente in ("persona", "ficha") and isinstance(ctx.get("degr"), list):
        ctx["degr"].append(_motivo_cita(op.get("cita")))
    return origen("propuesto", ctx["turno"], "propuesto por el agente"), degradado


def _motivo_cita(cita) -> str:
    """Por que una fuente persona/ficha no se pudo verificar y el dato quedo «propuesto» (codigo cerrado, nunca texto)."""
    c = norm(cita) if isinstance(cita, str) else ""
    if not c:
        return "cita_ausente"
    if len(c) < CITA_MIN_VERIFICABLE or len(c.split()) < CITA_MIN_PALABRAS:
        return "cita_corta"
    return "cita_no_literal"


def accion_de_etiqueta(texto):
    """Accion (de ACCIONES_DATO) si `texto` es EXACTAMENTE una etiqueta de accion del dato (las opciones que ofrece el codigo o
    la clave de la accion); None si no. Un valor que solo CONTIENE esas palabras («orden de entrada») no cuenta."""
    t = norm(texto)
    if not t:
        return None
    for etiqueta, accion in ETIQUETAS_ACCION_DATO.items():
        if t in (norm(etiqueta), accion):
            return accion
    return None


def _poner(paso, campo, valor, o, ctx, extra=None):
    actual = paso[campo]
    if ctx.get("libera") and paso["estado"] == "confirmado":
        paso["estado"], paso["confirmado_por"], paso["confirmado_en"] = "borrador", None, None
    if ctx["autoridad"] != "persona" and not ctx.get("libera"):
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


def _copiar_campos(src, dst, ctx):
    """Copia quien, donde, dato y decision del paso origen al nuevo como «propuesto» (la persona los confirma o corrige).
    La decision se copia con sus etiquetas y sin destinos. No se copian conexiones, funciones ni estado."""
    def o_copia():
        return origen("propuesto", ctx["turno"], f"copiado de {src['id']}")
    for c in ("quien", "donde", "dato"):
        if src[c]["v"] is not None:
            dst[c] = {k: v for k, v in copy.deepcopy(src[c]).items()}
            dst[c]["o"] = o_copia()
    d = src.get("decision")
    if d:
        dst["decision"] = {"pregunta": {"v": d["pregunta"]["v"], "o": o_copia()},
                           "salidas": [{"etiqueta": x["etiqueta"], "destino": None, "o": o_copia()} for x in d["salidas"]]}


def _aplicar_inner(mapa, op, ctx, alias):
    nombre = op.get("op")
    if nombre not in (OPS_PERSONA if ctx["autoridad"] == "persona" else OPS_MODELO):
        raise _Descarte("operacion")
    if ctx["autoridad"] != "persona" and mapa.get("estado") == "cerrado":
        raise _Descarte("mapa_cerrado")
    if nombre in ("agregar_paso", "copiar_paso"):
        if len(mapa["pasos"]) >= MAX_PASOS:
            raise _Descarte("tope_pasos")
        copia = nombre == "copiar_paso"
        nom = op.get("motivo") if copia else op.get("paso")      # el alias de un paso copiado viaja en «motivo»
        if nom is not None and (not isinstance(nom, str) or not _RE_ALIAS.fullmatch(nom) or _RE_ID.fullmatch(nom.upper())
                                or nom in alias):
            raise _Descarte("alias")
        origen_id = _resolver(mapa, alias, op.get("paso")) if copia else None
        texto = _texto(op)
        o, degradado = _origen_de_op(op, ctx, texto)
        despues = _resolver(mapa, alias, op.get("despues_de"), False)
        n_id = sig_id_seguro(mapa)
        if n_id > MAX_ID:
            raise _Descarte("tope_ids")
        pid = f"P{n_id}"
        mapa["sig_id"] = n_id + 1
        paso = paso_nuevo(pid, texto, o)
        if copia:
            _copiar_campos(buscar(mapa, origen_id), paso, ctx)
        if despues:
            i = next(k for k, p in enumerate(mapa["pasos"]) if p["id"] == despues)
            mapa["pasos"].insert(i + 1, paso)
            previo = buscar(mapa, despues)
            if ctx["autoridad"] != "persona" and previo["estado"] == "confirmado":
                ctx["avisos"].append("flujo_confirmado")      # el paso se crea, pero sin conectarlo a uno confirmado
            elif ctx["autoridad"] != "persona" and despues in ctx["previos"] and (
                    previo["decision"] or previo["fin"] or any(c["desde"] == despues for c in mapa["conexiones"])):
                ctx["avisos"].append("pisaria_flujo")          # el paso se crea, pero no se toca el flujo de un paso previo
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
    if nombre not in ("quitar_paso",) and ctx["autoridad"] != "persona" and not ctx.get("libera") and paso["estado"] == "confirmado":
        raise _Descarte("paso_confirmado")
    if nombre == "modificar_paso":
        campo = op.get("campo")
        if campo not in CAMPOS:
            raise _Descarte("campo")
        valor = _texto(op)
        if campo == "quien" and parece_persona(valor):
            raise _Descarte("quien_parece_persona")
        if campo == "dato" and accion_de_etiqueta(valor):
            # La etiqueta de una accion («Se crea») nunca es el valor del dato: se fija la accion y el dato queda como estaba.
            acc = op.get("accion_dato")
            if acc is not None and acc not in ACCIONES_DATO:
                raise _Descarte("accion_dato")
            actual = paso["dato"]
            if actual.get("v") is None:
                raise _Descarte("accion_como_valor")
            _poner(paso, "dato", actual["v"], copy.deepcopy(actual["o"]), ctx,
                   {"accion": acc if acc is not None else accion_de_etiqueta(valor)})
            return False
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
        if ctx["autoridad"] != "persona" and not ctx.get("libera") and otro["estado"] == "confirmado":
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
        retirar(mapa, otro, motivo="reemplazado", rev_base=ctx.get("rev_base", 0), reemplazado_por=[pid])
        mapa["pasos"] = [p for p in mapa["pasos"] if p["id"] != otro_id]
        _redirigir(mapa, otro_id, pid)
        for k, v in alias.items():
            if v == otro_id:
                alias[k] = pid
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
        if ctx["autoridad"] != "persona" and not ctx.get("libera") and previa and o["t"] != "persona" and (
                previa["t"] in ("persona", "ficha", "manual") or (previa["t"] == "propuesto" and previa.get("confirmado"))):
            raise _Descarte("pisa_dato")
        paso["decision"] = {"pregunta": {"v": pregunta, "o": o}, "salidas": salidas}
        paso["fin"] = False
        mapa["conexiones"] = [c for c in mapa["conexiones"] if c["desde"] != pid]
        if (ctx["autoridad"] == "persona" or ctx.get("libera")) and paso["estado"] == "confirmado":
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
    if nombre == "mover_paso":
        return _mover_paso(mapa, pid, _resolver(mapa, alias, op.get("despues_de")))
    if nombre == "quitar_paso":
        retirar(mapa, paso, motivo="quitado", rev_base=ctx.get("rev_base", 0))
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


def _mover_paso(mapa, pid, destino) -> bool:
    """Mover `pid` para que vaya justo despues de `destino`: solo el caso lineal (sin decisiones, sin finales, un antecesor y un
    sucesor). Lo demas se descarta con un motivo cerrado: para ramas se usa conectar y desconectar."""
    if destino == pid:
        raise _Descarte("mismo_paso")
    paso, dest = buscar(mapa, pid), buscar(mapa, destino)
    if paso["decision"] or dest["decision"]:
        raise _Descarte("es_decision")
    if paso["fin"] or dest["fin"]:
        raise _Descarte("paso_final")
    ar = aristas(mapa)
    ants = [d for d, h, _ in ar if h == pid]
    sucs = [h for d, h, _ in ar if d == pid]
    sig_dest = [h for d, h, _ in ar if d == destino]
    if len(ants) > 1 or len(sucs) > 1 or len(sig_dest) > 1:
        raise _Descarte("mover_complejo")
    if sig_dest == [pid]:
        raise _Descarte("sin_cambios")
    ant, suc = (ants or [None])[0], (sucs or [None])[0]
    if ant is None and mapa["inicio"] == pid and suc is None:
        raise _Descarte("paso_inicio_sin_sucesor")
    ds = (sig_dest or [None])[0]
    # 1) sacar el paso de donde esta y unir su antecesor con su sucesor
    mapa["conexiones"] = [c for c in mapa["conexiones"] if pid not in (c["desde"], c["hasta"])]
    pant = buscar(mapa, ant) if ant else None
    if pant is not None and pant["decision"]:
        for s_ in pant["decision"]["salidas"]:
            if s_["destino"] == pid:
                s_["destino"] = suc
    elif pant is not None and suc is not None:
        mapa["conexiones"].append({"desde": ant, "hasta": suc, "o": origen("persona", None, "edición directa")})
    if ant is None and mapa["inicio"] == pid:
        mapa["inicio"] = suc
    # 2) ponerlo despues del destino (que seguia a `ds`)
    mapa["conexiones"] = [c for c in mapa["conexiones"] if not (c["desde"] == destino and c["hasta"] == ds)]
    mapa["conexiones"].append({"desde": destino, "hasta": pid, "o": origen("persona", None, "edición directa")})
    if ds is not None:
        mapa["conexiones"].append({"desde": pid, "hasta": ds, "o": origen("persona", None, "edición directa")})
    mapa["pasos"] = [p for p in mapa["pasos"] if p["id"] != pid]
    i = next(k for k, p in enumerate(mapa["pasos"]) if p["id"] == destino)
    mapa["pasos"].insert(i + 1, paso)
    _reabrir(mapa, [x for x in (ant, suc, pid, destino) if x])
    return False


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
    libre = persona or bool(ctx.get("libera"))
    p_ref = op.get("paso") if isinstance(op.get("paso"), str) else None
    b_ref = op.get("paso_b") if isinstance(op.get("paso_b"), str) else None
    pid = alias.get(p_ref, p_ref)
    otro = alias.get(b_ref, b_ref)
    tocar = []
    if nombre == "unir_pasos" and otro and buscar(mapa, otro) is not None:
        refs = _referentes(mapa, otro)
        if not libre and any(buscar(mapa, r)["estado"] == "confirmado" for r in refs):
            raise _Descarte("flujo_confirmado")
        tocar += refs
    if nombre == "quitar_paso" and pid and buscar(mapa, pid) is not None:
        tocar += _referentes(mapa, pid)
    if nombre == "marcar_inicio" and mapa["inicio"]:
        tocar.append(mapa["inicio"])
    if nombre in ("agregar_paso", "copiar_paso") and isinstance(op.get("despues_de"), str):
        tocar.append(alias.get(op["despues_de"], op["despues_de"]))
    degradado = _aplicar_inner(mapa, op, ctx, alias)
    if libre:
        if nombre not in ("agregar_paso", "copiar_paso", "quitar_paso") and pid:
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


def incoherencias(mapa) -> list:
    """Problemas de integridad del mapa (lista de codigos, vacia si esta bien): ids repetidos, conexiones o salidas a pasos
    que no existen, inicio inexistente, conexiones repetidas, conexiones saliendo de una decision o de un final."""
    out = []
    ids = [p["id"] for p in mapa["pasos"]]
    conj = set(ids)
    if len(conj) != len(ids):
        out.append("ids_repetidos")
    if conj & {r["id"] for r in (mapa.get("retirados") or [])}:
        out.append("id_reutilizado")
    if isinstance(mapa.get("sig_id"), int) and mapa["sig_id"] < max((_num_id(i) for i in ids_usados(mapa)), default=0) + 1:
        out.append("sig_id_bajo")
    if mapa.get("inicio") is not None and mapa["inicio"] not in conj:
        out.append("inicio_inexistente")
    vistos = set()
    for c in mapa["conexiones"]:
        if c["desde"] not in conj or c["hasta"] not in conj:
            out.append("conexion_huerfana")
        if (c["desde"], c["hasta"]) in vistos:
            out.append("conexion_repetida")
        vistos.add((c["desde"], c["hasta"]))
    for p in mapa["pasos"]:
        d = p.get("decision")
        if d and any(x.get("destino") is not None and x["destino"] not in conj for x in d["salidas"]):
            out.append("salida_huerfana")
        if d and any(c["desde"] == p["id"] for c in mapa["conexiones"]):
            out.append("decision_con_conexion")
        if p.get("fin") and any(c["desde"] == p["id"] for c in mapa["conexiones"]):
            out.append("final_con_conexion")
    return sorted(set(out))


def _salidas_de(mapa, pid):
    p = buscar(mapa, pid)
    return (frozenset(c["hasta"] for c in mapa["conexiones"] if c["desde"] == pid),
            None if not p or not p["decision"] else tuple((x["etiqueta"], x["destino"]) for x in p["decision"]["salidas"]))


_PROTEGE = ("pisa_dato", "paso_confirmado", "flujo_confirmado")
_CAMBIA_ALGO = ("modificar_paso", "marcar_decision", "conectar", "unir_pasos", "marcar_inicio", "marcar_fin")
MAX_SUGERENCIAS = 30


def _txt_aristas(mapa, pid):
    return ", ".join(sorted(f"{pid}>{c['hasta']}" for c in mapa["conexiones"] if c["desde"] == pid)) or None


def _cambios_previos(base, nuevo, previos) -> list:
    """Cambios sobre lo que ya tenia valor o flujo antes del turno (pasos en `previos`). Llenar un campo vacio, completar un
    destino que faltaba o conectar un paso sin salida NO son cambios. Cada cambio: {paso, tipo, antes, despues}."""
    out = []
    if base["inicio"] is not None and nuevo["inicio"] != base["inicio"]:
        out.append({"paso": base["inicio"], "tipo": "inicio", "antes": base["inicio"], "despues": nuevo["inicio"]})
    for p in base["pasos"]:
        if p["id"] not in previos:
            continue
        q = buscar(nuevo, p["id"])
        if q is None:
            out.append({"paso": p["id"], "tipo": "union", "antes": p["id"], "despues": None})
            continue
        for c in CAMPOS:
            if p[c]["v"] is not None and q[c]["v"] != p[c]["v"]:
                out.append({"paso": p["id"], "tipo": c, "antes": p[c]["v"], "despues": q[c]["v"]})
        d0, d1 = p["decision"], q["decision"]
        if d0:
            if not d1 or d1["pregunta"]["v"] != d0["pregunta"]["v"]:
                out.append({"paso": p["id"], "tipo": "decision", "antes": d0["pregunta"]["v"], "despues": d1["pregunta"]["v"] if d1 else None})
            elif [x["etiqueta"] for x in d0["salidas"]] != [x["etiqueta"] for x in d1["salidas"]] or any(
                    x0["destino"] is not None and x1["destino"] != x0["destino"] for x0, x1 in zip(d0["salidas"], d1["salidas"])):
                out.append({"paso": p["id"], "tipo": "decision", "antes": d0["pregunta"]["v"], "despues": d1["pregunta"]["v"]})
        out0 = {c["hasta"] for c in base["conexiones"] if c["desde"] == p["id"]}
        out1 = {c["hasta"] for c in nuevo["conexiones"] if c["desde"] == p["id"]}
        if (out0 and out1 != out0) or (p["fin"] and not q["fin"]):
            out.append({"paso": p["id"], "tipo": "flujo", "antes": _txt_aristas(base, p["id"]), "despues": _txt_aristas(nuevo, p["id"])})
    return out


def _estructura(p) -> tuple:
    return (p["decision"], p["fin"], p["estado"], p["funciones"], [p[c] for c in CAMPOS])


def _restaurar_de(base, nuevo, previos, cambios) -> tuple:
    """(items, ) del registro de cambios con lo necesario para deshacer cada uno exactamente."""
    items = []
    estructurales = [c for c in cambios if c["tipo"] not in CAMPOS]
    for c in cambios:
        if c["tipo"] in CAMPOS:
            p = buscar(base, c["paso"])
            items.append({**c, "restaurar": {"campo": c["tipo"], "objeto": copy.deepcopy(p[c["tipo"]])}})
    if estructurales:
        tocados = {c["paso"] for c in estructurales}
        for p in base["pasos"]:
            if p["id"] in previos:
                q = buscar(nuevo, p["id"])
                if q is None or _estructura(p) != _estructura(q):
                    tocados.add(p["id"])
        orden = [p["id"] for p in base["pasos"]]
        snap = {i: {"paso": copy.deepcopy(buscar(base, i)), "indice": orden.index(i)} for i in sorted(tocados) if buscar(base, i)}
        items.append({**estructurales[0], "restaurar": {
            "pasos": snap, "conexiones": [copy.deepcopy(c) for c in base["conexiones"] if c["desde"] in snap or c["hasta"] in snap],
            "inicio": base["inicio"], "con_inicio": any(c["tipo"] == "inicio" for c in estructurales)}})
    return items


def _autoriza(op, ctx, alias) -> bool:
    """¿La persona respalda este cambio sobre lo ya cargado? (a) es el campo exacto de la pregunta abierta; o (b) la operacion
    declara fuente «persona» y la verificacion de origen la sostiene con la ultima respuesta (valor o cita literal)."""
    nombre = op.get("op")
    ref = op.get("paso") if isinstance(op.get("paso"), str) else None
    pid = alias.get(ref, ref)
    ab_paso, ab_campo = ctx["abierta"]
    if pid is not None and pid == ab_paso and ((nombre == "modificar_paso" and op.get("campo") == ab_campo)
                                               or (nombre == "marcar_decision" and ab_campo == "decision")):
        return True
    if op.get("fuente") != "persona":
        return False
    valor = limpiar(op.get("valor")) if nombre in ("modificar_paso", "marcar_decision") else None
    if nombre in ("modificar_paso", "marcar_decision") and valor is None:
        return False
    return sostiene(valor, ctx["respuesta"], op.get("cita"))


def _tipo_de(op) -> str:
    n = op.get("op")
    if n == "modificar_paso" and op.get("campo") in CAMPOS:
        return op["campo"]
    return {"marcar_decision": "decision", "unir_pasos": "union", "marcar_inicio": "inicio"}.get(n, "flujo")


def _sugerencia_de(op, alias, base, cambios) -> dict:
    """Cambio sugerido por el modelo sobre lo ya cargado (no se aplica). La operacion se guarda con ids reales para que la
    persona pueda aceptarla despues como edicion propia."""
    r = {k: op.get(k) for k in CLAVES_OP}
    for k in ("paso", "paso_b", "despues_de", "hasta"):
        if isinstance(r[k], str):
            r[k] = alias.get(r[k], r[k])
    if isinstance(r["salidas"], list):
        r["salidas"] = [{"etiqueta": x.get("etiqueta"), "destino": alias.get(x.get("destino"), x.get("destino"))} if isinstance(x, dict) else x
                        for x in r["salidas"]]
    pid = r["paso"] if isinstance(r["paso"], str) and _RE_ID.fullmatch(r["paso"]) else None
    antes = cambios[0]["antes"] if cambios else None
    if antes is None and pid and buscar(base, pid):
        p = buscar(base, pid)
        if op.get("op") == "modificar_paso" and op.get("campo") in CAMPOS:
            antes = p[op["campo"]]["v"]
        elif op.get("op") == "marcar_decision" and p["decision"]:
            antes = p["decision"]["pregunta"]["v"]
    return {"paso": pid, "tipo": _tipo_de(op), "antes": antes, "valor": limpiar(op.get("valor")), "op": r}


def _aplicar_modelo(base, op, ctx, alias):
    """Aplica una operacion del modelo. Devuelve (trabajo, degradado, cambios_con_restaurar, sugerencia, alias2).
    Lo que ya tenia valor o flujo solo cambia si la persona lo respalda (ver _autoriza); si no, queda como sugerencia."""
    nombre = op.get("op")
    protegido, intento = False, None
    for libera in (False, True):
        trabajo, alias2 = copy.deepcopy(base), dict(alias)
        ctx["libera"] = libera
        try:
            degradado = _aplicar_una(trabajo, op, ctx, alias2)
        except _Descarte as e:
            ctx["libera"] = False
            if libera or e.motivo not in _PROTEGE:
                raise
            protegido = True
            if not _autoriza(op, ctx, alias):
                return None, False, [], _sugerencia_de(op, alias, base, []), alias
            continue
        ctx["libera"] = False
        cambios = _cambios_previos(base, trabajo, ctx["previos"])
        if libera:
            break
        if not cambios and not protegido:
            return trabajo, degradado, [], None, alias2
        if not _autoriza(op, ctx, alias):
            return None, False, [], _sugerencia_de(op, alias, base, cambios), alias
        # autorizado: se vuelve a aplicar con la mano libre (reabre los pasos confirmados que toca)
    items = _restaurar_de(base, trabajo, ctx["previos"], cambios)
    return trabajo, degradado, items, None, alias2


def aplicar_operaciones(mapa, operaciones, *, autoridad="modelo", turno=None, respuesta="", ficha="", funciones=None, abierta=None, rev_base=0):
    """Aplica las operaciones validas sobre una COPIA del mapa. Devuelve (mapa_nuevo, {"aplicadas": n, "descartadas":
    {motivo: n}, "degradadas": n}). `degradadas`: aplicadas cuyo origen declarado no se pudo verificar (quedan «propuesto»).
    autoridad="persona" es la edicion directa: sin modelo, origen siempre «persona»."""
    nuevo = copy.deepcopy(mapa)
    ctx = {"autoridad": autoridad, "turno": turno, "respuesta": respuesta or "", "ficha": ficha or "", "rev_base": rev_base,
           "funciones": {f["id"]: f for f in (funciones or [])}}
    res = {"aplicadas": 0, "descartadas": {}, "degradadas": 0, "degradadas_por": {}}
    ctx["avisos"] = []
    ctx["degr"] = []
    ctx["previos"] = {p["id"] for p in mapa["pasos"]}
    ab = abierta if isinstance(abierta, dict) else {}
    ctx["abierta"] = (ab.get("sobre_paso"), ab.get("campo"))
    alias = {}
    cambios_turno, sugeridas = [], []
    base_pasos = {p["id"] for p in mapa["pasos"]}
    for op in operaciones if isinstance(operaciones, list) else []:
        trabajo = copy.deepcopy(nuevo)
        items, alias2 = [], None
        try:
            if not isinstance(op, dict) or any(k not in CLAVES_OP for k in op):
                raise _Descarte("forma")
            if autoridad != "persona" and set(op) != set(CLAVES_OP):
                raise _Descarte("forma")
            if autoridad == "persona":
                degradado = _aplicar_una(trabajo, op, ctx, alias)
            else:
                trabajo, degradado, items, sug, alias2 = _aplicar_modelo(nuevo, op, ctx, alias)
                if sug is not None:
                    sugeridas.append(sug)
                    res["sugeridas"] = res.get("sugeridas", 0) + 1
                    ctx["avisos"] = []
                    continue
            if set(incoherencias(trabajo)) - set(incoherencias(nuevo)):
                raise _Descarte("mapa_incoherente")
        except _Descarte as e:
            ctx["libera"] = False
            ctx["avisos"] = []
            ctx["degr"] = []
            res["descartadas"][e.motivo] = res["descartadas"].get(e.motivo, 0) + 1
            continue
        nuevo = trabajo
        if alias2 is not None:
            alias.update(alias2)
        cambios_turno += items
        for motivo in ctx["avisos"]:
            res["descartadas"][motivo] = res["descartadas"].get(motivo, 0) + 1
        ctx["avisos"] = []
        res["aplicadas"] += 1
        res["degradadas"] += 1 if degradado else 0
        for motivo in ctx["degr"]:
            res["degradadas_por"][motivo] = res["degradadas_por"].get(motivo, 0) + 1
        ctx["degr"] = []
    if autoridad != "persona":
        for i, it in enumerate(cambios_turno, 1):
            it["id"] = f"C{i}"
            it["turno"] = turno
        res["items"] = cambios_turno
        res["sugerencias"] = sugeridas
        res["agregados"] = [p["id"] for p in nuevo["pasos"] if p["id"] not in base_pasos]
        res["reabiertos"] = [p["id"] for p in mapa["pasos"] if p["estado"] == "confirmado" and buscar(nuevo, p["id"])
                             and buscar(nuevo, p["id"])["estado"] != "confirmado"]
        res["cambios"] = [{"paso": c["paso"], "tipo": c["tipo"]} for c in cambios_turno][:20]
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
    opciones = list(ETIQUETAS_ACCION_DATO) if t == "sin_accion_dato" else None
    return {"texto": texto, "sobre_paso": paso, "campo": campo, "opciones": opciones}


# ── cambios del turno y sugerencias (los resuelve una persona) ──────────────────────────────────────────────────
def registrar_turno(mapa, res, turno) -> dict:
    """Guarda en el mapa lo que el modelo cambio en este turno (con lo necesario para deshacer cada cambio) y suma sus
    sugerencias pendientes (sin repetir, con tope). `res` es lo que devolvio aplicar_operaciones del modelo."""
    nuevo = copy.deepcopy(mapa)
    nuevo["cambios"] = {"turno": turno, "agregados": res.get("agregados", []), "reabiertos": res.get("reabiertos", []),
                        "items": res.get("items", [])}
    pend = list(nuevo.get("sugerencias") or [])
    de_mas = 0
    for sg in res.get("sugerencias", []):
        if any(x["op"] == sg["op"] for x in pend):
            continue
        if len(pend) >= MAX_SUGERENCIAS:
            de_mas += 1
            continue
        n = int(nuevo.get("sig_sug") or 1)
        nuevo["sig_sug"] = n + 1
        pend.append({"id": f"S{n}", "turno": turno, **sg})
    nuevo["sugerencias"] = pend
    return nuevo, de_mas


def _validar_o_error(antes, despues):
    if set(incoherencias(despues)) - set(incoherencias(antes)):
        raise ValueError("mapa_invalido")
    return despues


def deshacer_cambio(mapa, cambio_id) -> dict:
    """Restaura un cambio aplicado por el modelo en el ultimo turno al estado anterior exacto. ValueError con codigo:
    cambio_inexistente | cambio_obsoleto (lo tocaron despues) | mapa_invalido."""
    reg = mapa.get("cambios") or {}
    item = next((x for x in reg.get("items", []) if x.get("id") == cambio_id), None)
    if item is None:
        raise ValueError("cambio_inexistente")
    nuevo = copy.deepcopy(mapa)
    r = item["restaurar"]
    if "campo" in r:
        p = buscar(nuevo, item["paso"])
        if p is None or p[r["campo"]]["v"] != item["despues"]:
            raise ValueError("cambio_obsoleto")
        p[r["campo"]] = copy.deepcopy(r["objeto"])
    else:
        snap = r["pasos"]
        ids = set(snap)
        conex = [c for c in nuevo["conexiones"] if c["desde"] not in ids and c["hasta"] not in ids]
        pasos = [p for p in nuevo["pasos"] if p["id"] not in ids]
        for i in sorted(snap, key=lambda k: snap[k]["indice"]):
            pasos.insert(min(snap[i]["indice"], len(pasos)), copy.deepcopy(snap[i]["paso"]))
        nuevo["pasos"] = pasos
        nuevo["conexiones"] = conex + copy.deepcopy(r["conexiones"])
        if nuevo.get("retirados"):                  # deshacer una union devuelve el paso: deja de estar retirado (un id no esta presente y retirado)
            quedan = [x for x in nuevo["retirados"] if x["id"] not in ids]
            if quedan:
                nuevo["retirados"] = quedan
            else:
                nuevo.pop("retirados")
        if r.get("con_inicio"):
            nuevo["inicio"] = r["inicio"]
        _validar_o_error(mapa, nuevo)
    nuevo["cambios"] = dict(reg, items=[x for x in reg["items"] if x["id"] != cambio_id])
    return nuevo


def _sugerencia(mapa, sid):
    s = next((x for x in mapa.get("sugerencias") or [] if x.get("id") == sid), None)
    if s is None:
        raise ValueError("sugerencia_inexistente")
    return s


def aceptar_sugerencia(mapa, sid, funciones=None) -> dict:
    """La persona acepta un cambio sugerido: se aplica como edicion suya (origen persona). ValueError: sugerencia_inexistente |
    sugerencia_obsoleta (el dato ya cambio o el paso no existe) | mapa_invalido."""
    s = _sugerencia(mapa, sid)
    p = buscar(mapa, s["paso"]) if s.get("paso") else None
    if s.get("paso") and p is None:
        raise ValueError("sugerencia_obsoleta")
    if s["tipo"] in CAMPOS and p is not None and s.get("antes") is not None and p[s["tipo"]]["v"] != s["antes"]:
        raise ValueError("sugerencia_obsoleta")
    nuevo, res = aplicar_operaciones(mapa, [s["op"]], autoridad="persona", funciones=funciones)
    if res["aplicadas"] == 0:
        raise ValueError("mapa_invalido" if "mapa_incoherente" in res["descartadas"] else "sugerencia_obsoleta")
    nuevo["sugerencias"] = [x for x in nuevo.get("sugerencias") or [] if x["id"] != sid]
    return nuevo


def descartar_sugerencia(mapa, sid) -> dict:
    _sugerencia(mapa, sid)
    return dict(mapa, sugerencias=[x for x in mapa["sugerencias"] if x["id"] != sid])
