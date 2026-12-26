"""Redactor del RA: consolidacion. Las tandas redactan de a un requisito y ninguna mira el documento entero; este paso, al final, le pide al
modelo una lectura de TODO el RA. El modelo solo devuelve referencias, valores cerrados y citas textuales cortas (ningun texto de documento);
todo lo que cambia lo decide este modulo de forma determinista y queda anotado en la fila en codigo:

- duplicados: se fusionan en la primera (maximo S/P/D, union de requisitos y citas); el resto se descarta como `duplicado_consolidacion`.
- exclusiones a revisar: no se cambian; quedan senaladas y son el hallazgo `exclusion_indebida` al guardar. El codigo senala ademas, sin
  depender de la lectura, la de un requisito de criticidad alta que ningun riesgo traza (salvo la derivada al IRA y la de un requisito que
  solo delimita el alcance o el entorno).
- control por fila: cada riesgo vivo sin control recibe su respuesta (hasta dos candidatos, o ninguno). El candidato cuya cita esta en la
  fuente queda como aviso `control_no_aprovechado`; despues otra lectura lo juzga (ver `redactor_ra_rehacer`). Aca no cambia puntajes.
- contradicciones: con las dos citas verificadas, marca la fila que la trata o, si ninguna, es el hallazgo `contradiccion_sin_riesgo`.
- circulares: el residual vuelve al inicial.

Falla cerrada: sin una lectura completa, el guardado muestra `consolidacion_no_realizada` (con su salida «guardar igual»).
Funciones puras salvo `verificar_lote` (una llamada, un reintento por forma invalida). Nada de este modulo registra ni copia texto en un error.
"""
import copy
import json
import os
import re
import time

from . import config, lector_lecturas, redactor_afirmaciones as af, redactor_base_almacen as alm, redactor_frs_modelo as fm, redactor_frs_urs as fu_urs
from . import redactor_perfil_frs as pfrs, redactor_ra_control as ctl, redactor_ra_infra as infra, redactor_ra_tandas as tr, versiones

AGENTE = "redactor_ra_consolidar"
PASO = "CONSOLIDA"                   # la entrada del progreso del trabajo
MOTIVOS_EXCLUSION = ("funcion_central", "ya_tiene_riesgos")
AVISOS = ("fusionada", "duplicado_sin_fusionar", "control_no_aprovechado", "contradiccion", "contradiccion_no_confirmada", "severidad_dispar",
          "circular", "exclusion_indebida", "redactado_por_exclusion", "control_sumado")
CITA_MIN, CITA_MAX, FUENTE_MAX = 10, 200, 1500
URS_MAX, _NIVELES = 3, ("S", "P", "D")
CANDIDATOS_MAX = 2                   # controles que la lectura puede proponer para una fila
CRITICIDAD_ALTA = ("CRITICO", "ALTO")      # las del URS; las funciones del HLRA no sirven de señal (hoy todas salen criticas)
_RESIDUALES = (("Pres", "P"), ("Dres", "D"))
_CAMPOS_USO = ("tokens_entrada", "tokens_salida", "tokens_cache_escritura", "tokens_cache_lectura")
_RUTA_PROMPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "redactor_ra.consolidar.txt")
_DELIMITADOR = re.compile(r"<\s*/?\s*(ra|riesgo|requisito|peligro|control|valores|exclusion|motivo|brecha|funcion|fuente)\b", re.IGNORECASE)


def texto_sistema() -> str:
    with open(_RUTA_PROMPT, encoding="utf-8") as f:
        return f.read().rstrip("\n")


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": sorted(props), "additionalProperties": False}


def esquema_salida() -> dict:
    texto = {"type": "string"}
    textos = {"type": "array", "items": texto}

    def lista(nombre):
        return {"type": "array", "items": {"$ref": "#/$defs/" + nombre}}
    lado = {"$ref": "#/$defs/lado"}
    return {**_obj({"duplicados": lista("grupo"), "exclusiones_a_revisar": lista("exclusion"), "controles_por_fila": lista("por_fila"),
                    "contradicciones": lista("contradiccion"), "circulares": textos}),
            "$defs": {"grupo": _obj({"filas": textos}),
                      "exclusion": _obj({"urs": texto, "motivo": {"type": "string", "enum": list(MOTIVOS_EXCLUSION)}}),
                      "por_fila": _obj({"fila": texto, "candidatos": lista("candidato")}),
                      "candidato": _obj({"origen": texto, "cita": texto}),
                      "lado": _obj({"origen": texto, "cita": texto}),
                      "contradiccion": _obj({"a": lado, "b": lado, "fila": texto})}}


def versiones_vigentes() -> dict:
    return {"instrucciones": versiones.huella_texto(texto_sistema())}


# ── el pedido ────────────────────────────────────────────────────────────

def _san(t) -> str:
    return _DELIMITADOR.sub(lambda m: "‹" + m.group(0)[1:], fm._san(t))


def _attr(t) -> str:
    return re.sub(r'["<>&]', "", _san(t))


def _vivas(filas: list, clase: str) -> list:
    return [f for f in filas or [] if f.get("clase") == clase and f.get("estado") != "descartado"]


def _campos(fila: dict) -> dict:
    return alm.campos_vigentes_de(fila)


def _urs(fila: dict) -> list:
    return [u for u in _campos(fila).get("urs") or [] if isinstance(u, str)]


def _fuentes_citables(filas: list, paquete: dict) -> list:
    """[{"tipo","ref","texto"}]: todo item de manual en uso, paso del mapa y requisito del FRS (un control o una contradiccion pueden estar en
    cualquiera) y lo que alguna fila cita."""
    pares = [("manual", i["ref"]) for d in paquete.get("documentos") or [] for i in d["items"] if i.get("decision", "usa") == "usa"]
    pares += [("mapa", p["id"]) for p in (paquete.get("mapa") or {}).get("pasos") or []]
    pares += [("frs", r["id"]) for r in (paquete.get("frs") or {}).get("requisitos") or []]
    # el dato configurado del sistema (la ficha) tambien es un lado posible de una contradiccion
    pares += [("ficha", i["ref"]) for i in (paquete.get("ficha") or {}).get("interfaces") or []]
    pares += [("ficha", "roles_usuarios")] if (paquete.get("ficha") or {}).get("roles_usuarios") else []
    for f in filas:
        for o in list(f.get("origenes") or []) + list(_campos(f).get("origen_peligro") or []):
            if isinstance(o, dict) and o.get("tipo") in ctl.TIPOS_ORIGEN:
                pares.append((o["tipo"], o.get("ref")))
    out = []
    for tipo, ref in dict.fromkeys(pares):
        o = {"tipo": tipo, "ref": ref}
        texto = _san(ctl.texto_del_origen(o, paquete))[:FUENTE_MAX] if ctl.origen_existe(o, paquete) else ""
        if texto.strip():
            out.append({**o, "texto": texto})
    return out


def _bloque_riesgo(rid, fila, por_urs, cids) -> str:
    c = _campos(fila)
    reqs = "\n".join(f'<requisito urs="{_attr(u)}">{_san(por_urs.get(u, ""))}</requisito>' for u in _urs(fila))
    citas = " ".join(cids[(o.get("tipo"), o.get("ref"))] for o in fila.get("origenes") or [] if (o.get("tipo"), o.get("ref")) in cids)
    nums = " ".join(f'{k}="{int(c[k + "_propuesta"])}"' for k in ("S", "P", "D", "Pres", "Dres"))
    pide = "" if c.get("control") else ' pide_control="si"'
    return (f'<riesgo id="{rid}" urs="{_attr(" ".join(_urs(fila)))}" brecha="{_attr(c.get("gap") or "")}" '
            f'contradiccion="{"si" if c.get("contradiccion") else "no"}"{pide}>\n{reqs}\n<peligro>{_san(fila["texto"])}</peligro>\n'
            f'<valores {nums}/>\n<control fuentes="{citas}">{_san(c.get("control") or "")}</control>\n</riesgo>')


def _bloque_exclusion(fila, por_urs) -> str:
    urs = _urs(fila)
    reqs = "\n".join(f'<requisito urs="{_attr(u)}">{_san(por_urs.get(u, ""))}</requisito>' for u in urs)
    return f'<exclusion urs="{_attr(" ".join(urs))}">\n{reqs}\n<motivo>{_san(fila["texto"])}</motivo>\n</exclusion>'


def _bloques_de_contexto(paquete: dict) -> list:
    out = [f'<brecha id="{_attr(g["id"])}">{_san(g.get("titulo") or "")}</brecha>' for g in tr.brechas(paquete)]
    out += [f'<funcion id="{_attr(f["ref"])}">{_san(" ".join(str(v) for k, v in f.items() if k != "ref" and isinstance(v, str)))}</funcion>'
            for f in (paquete.get("hlra") or {}).get("funciones") or []]
    return out


def _relacionadas(filas: list) -> list:
    """Grupos de filas que comparten requisitos (componentes), en el orden en que aparecen."""
    grupos = []
    for f in filas:
        urs = set(_urs(f))
        juntos = [g for g in grupos if g["urs"] & urs]
        nuevo = {"urs": urs.union(*[g["urs"] for g in juntos]), "filas": [x for g in juntos for x in g["filas"]] + [f]}
        grupos = [g for g in grupos if g not in juntos] + [nuevo]
    return [g["filas"] for g in grupos]


def partes(filas: list, paquete: dict) -> list:
    """Los lotes de la lectura: uno solo si entra en `RA_CONSOLIDAR_MAX_CAR`; si no, por grupos de requisitos relacionados, con cada fuente en la
    parte cuyas filas mas se le parecen. Nada queda fuera. Cada lote: {"mensaje", "filas": {rid: fila_id}, "fuentes": {cid: fuente},
    "sin_control": [rid] de las filas por las que la respuesta tiene que contestar}."""
    riesgos, exclusiones = _vivas(filas, "riesgo"), _vivas(filas, "exclusion")
    if not riesgos and not exclusiones:
        return []
    por_urs = {r["id"]: r.get("texto") or "" for r in paquete["urs"].get("requisitos") or []}
    fuentes = _fuentes_citables(riesgos, paquete)
    cids = {(f["tipo"], f["ref"]): f"c{n:02d}" for n, f in enumerate(fuentes, 1)}
    rids = {f["id"]: f"r{n:02d}" for n, f in enumerate(riesgos, 1)}
    bloque = {f["id"]: _bloque_riesgo(rids[f["id"]], f, por_urs, cids) for f in riesgos}
    bloque.update({f["id"]: _bloque_exclusion(f, por_urs) for f in exclusiones})
    bloque_fuente = {cids[(f["tipo"], f["ref"])]: f'<fuente id="{cids[(f["tipo"], f["ref"])]}" tipo="{f["tipo"]}">{f["texto"]}</fuente>' for f in fuentes}
    contexto = _bloques_de_contexto(paquete)
    tope = config.RA_CONSOLIDAR_MAX_CAR
    fijo = sum(map(len, contexto))
    todo = fijo + sum(map(len, bloque.values())) + sum(map(len, bloque_fuente.values()))
    lotes = []
    if todo <= tope:
        lotes.append({"filas": riesgos + exclusiones, "fuentes": list(bloque_fuente)})
    else:
        cupo = max(tope - fijo, 0) // 2        # la mitad para filas y la otra para fuentes
        actual, largo = [], 0
        for grupo in _relacionadas(riesgos + exclusiones):
            del_grupo = sum(len(bloque[f["id"]]) for f in grupo)
            for pedazo in ([grupo] if del_grupo <= cupo else [[f] for f in grupo]):
                n = sum(len(bloque[f["id"]]) for f in pedazo)
                if actual and largo + n > cupo:
                    lotes.append({"filas": actual, "fuentes": []})
                    actual, largo = [], 0
                actual, largo = actual + pedazo, largo + n
        lotes.append({"filas": actual, "fuentes": []})
        temas = [tr.raices(" ".join(bloque[f["id"]] for f in l["filas"])) for l in lotes]
        ocupado = [fijo + sum(len(bloque[f["id"]]) for f in l["filas"]) for l in lotes]
        for fu_, cid in zip(fuentes, bloque_fuente):
            palabras, n = tr.raices(fu_["texto"]), len(bloque_fuente[cid])
            orden = sorted(range(len(lotes)), key=lambda i: (-len(palabras & temas[i]), ocupado[i], i))
            destino = next((i for i in orden if ocupado[i] + n <= tope or not lotes[i]["fuentes"]), None)
            if destino is None:        # no entra en ninguna: otra parte con las filas mas parecidas
                base = orden[0]
                lotes.append({"filas": lotes[base]["filas"], "fuentes": []})
                temas.append(temas[base])
                ocupado.append(fijo + sum(len(bloque[f["id"]]) for f in lotes[base]["filas"]))
                destino = len(lotes) - 1
            lotes[destino]["fuentes"].append(cid)
            ocupado[destino] += n
    de_cid = {cid: f for (cid, f) in zip(bloque_fuente, fuentes)}
    return [{"mensaje": "\n".join(["<ra>"] + [bloque[f["id"]] for f in l["filas"]] + contexto + [bloque_fuente[c] for c in l["fuentes"]] + ["</ra>"]),
             "filas": {rids[f["id"]]: f["id"] for f in l["filas"] if f["id"] in rids},
             "sin_control": [rids[f["id"]] for f in l["filas"] if f["id"] in rids and not _campos(f).get("control")],
             "fuentes": {c: de_cid[c] for c in l["fuentes"]}} for l in lotes]


# ── la respuesta ─────────────────────────────────────────────────────────

def _cita(t) -> bool:
    return isinstance(t, str) and len(t) <= 4 * CITA_MAX


def _es(x, claves: dict) -> bool:
    return isinstance(x, dict) and set(x) == set(claves) and all(prueba(x[k]) for k, prueba in claves.items())


def validar(lote: dict, texto):
    """La respuesta como dict, o None si no tiene la forma exacta. Una referencia desconocida no es un error de forma: se ignora al aplicar.
    La excepcion es el control por fila: tiene que venir una entrada por cada fila sin control del lote, sin repetidas ni ajenas."""
    try:
        obj = json.loads(texto) if isinstance(texto, (str, bytes)) else texto
    except (ValueError, RecursionError):
        return None
    cadena = lambda v: isinstance(v, str) and len(v) <= 80      # noqa: E731
    lista_de = lambda prueba: lambda v: isinstance(v, list) and len(v) <= 500 and all(map(prueba, v))      # noqa: E731
    lado = lambda v: _es(v, {"origen": cadena, "cita": _cita})      # noqa: E731
    forma = {"duplicados": lista_de(lambda g: _es(g, {"filas": lista_de(cadena)})),
             "exclusiones_a_revisar": lista_de(lambda e: _es(e, {"urs": cadena, "motivo": lambda v: v in MOTIVOS_EXCLUSION})),
             "controles_por_fila": lista_de(lambda o: _es(o, {"fila": cadena, "candidatos": lambda v: isinstance(v, list) and len(v) <= CANDIDATOS_MAX
                                                              and all(_es(x, {"origen": cadena, "cita": _cita}) for x in v)})),
             "contradicciones": lista_de(lambda c: _es(c, {"a": lado, "b": lado, "fila": cadena})),
             "circulares": lista_de(cadena)}
    if not _es(obj, forma) or sorted(x["fila"] for x in obj["controles_por_fila"]) != sorted(lote["sin_control"]):
        return None
    return obj


def verificar_lote(lote: dict, proveedor, *, modelo: str, tope_usd: float | None = None, reloj=time.monotonic) -> dict:
    """Una llamada por parte y un solo reintento ante forma invalida. {"resultado": verificado|error_contrato|error_proveedor|tope,
    "veredicto": dict|None, "uso", "error": {"codigo"}|None}."""
    if modelo not in config.MODELOS:
        raise ValueError("modelo no permitido")
    sistema, esquema, usuario = texto_sistema(), esquema_salida(), lote["mensaje"]
    uso = {"modelo": modelo, "proveedor": getattr(proveedor, "nombre", "desconocido"), "version_prompt": versiones.huella_texto(sistema),
           "version_guia": None, **{c: 0 for c in _CAMPOS_USO}, "modelo_respondio": None, "versiones": versiones_vigentes(),
           "costo_usd": 0.0, "latencia_ms": 0, "intentos": 0}
    inicio = reloj()

    def cerrar(resultado, veredicto=None, error=None):
        uso["costo_usd"] = config.costo_usd(modelo, *(uso[c] for c in _CAMPOS_USO))
        uso["latencia_ms"] = int((reloj() - inicio) * 1000)
        return {"resultado": resultado, "veredicto": veredicto, "uso": uso, "error": {"codigo": error} if error else None}

    if tope_usd is not None and lector_lecturas.techo_usd(AGENTE, modelo, len(usuario)) > tope_usd + 1e-9:
        return cerrar("tope", error="tope")
    while True:
        uso["intentos"] += 1
        try:
            resp = proveedor.pedir(sistema=sistema, usuario=usuario, esquema=esquema, modelo=modelo,
                                   max_tokens=config.MAX_TOKENS_SALIDA[AGENTE], esfuerzo=config.ESFUERZO_POR_AGENTE[AGENTE],
                                   espera_s=config.ESPERA_S_POR_AGENTE[AGENTE], reintentos=0)
        except Exception as e:      # noqa: BLE001 - la falla queda como codigo cerrado y el guardado lo muestra
            for campo in _CAMPOS_USO:
                uso[campo] += int(getattr(e, campo, 0) or 0)
            c = getattr(e, "codigo", "otro")
            return cerrar("error_proveedor", error=c if isinstance(c, str) else "otro")
        for campo in _CAMPOS_USO:
            uso[campo] += getattr(resp, campo)
        uso["modelo_respondio"] = resp.modelo_respondio or uso["modelo_respondio"]
        veredicto = validar(lote, resp.texto)
        if veredicto is not None:
            return cerrar("verificado", veredicto)
        if uso["intentos"] >= lector_lecturas.INTENTOS_MAX:
            return cerrar("error_contrato", error="contrato")


# ── lo que hace el servidor ──────────────────────────────────────────────

def _cita_en(cita: str, fuente) -> bool:
    c = af.norm(cita)
    return fuente is not None and len(c) >= CITA_MIN and c in af.norm(fuente["texto"])


def _rotulo(o: dict, paquete: dict) -> str:
    """Como se nombra la fuente en pantalla (la misma cuenta que la columna de fuente del documento)."""
    if o["tipo"] == "frs":
        return o["ref"]
    return pfrs.columna_fuente([o], paquete) or o["tipo"]


def _par(o) -> tuple:
    return o.get("tipo"), o.get("ref")


def _union(a: list, b: list, tope: int) -> list:
    out, vistos = [], set()
    for o in list(a) + list(b):
        if isinstance(o, dict) and _par(o) not in vistos:
            vistos.add(_par(o))
            out.append(o)
    return out[:tope]


class _Cambios:
    def __init__(self, filas):
        self.filas = {f["id"]: f for f in filas}
        self.nuevos = {}                 # fila_id -> [campos, origenes|None]

    def campos(self, fid) -> dict:
        return self.nuevos[fid][0] if fid in self.nuevos else self.filas[fid]["campos"]

    def origenes(self, fid) -> list:
        o = self.nuevos[fid][1] if fid in self.nuevos else None
        return self.filas[fid].get("origenes") or [] if o is None else o

    def editable(self, fid) -> bool:
        return fid in self.filas and self.filas[fid].get("estado") == "propuesto"

    def poner(self, fid, origenes=None, **valores):
        if fid not in self.nuevos:
            self.nuevos[fid] = [copy.deepcopy(self.filas[fid]["campos"]), None]
        self.nuevos[fid][0].update(valores)
        if origenes is not None:
            self.nuevos[fid][1] = origenes

    def avisar(self, fid, aviso: dict):
        actuales = self.campos(fid).get("consolidacion") or []
        if aviso not in actuales:
            self.poner(fid, consolidacion=actuales + [aviso])


def _circulares(cambios, ids):
    for fid in ids:
        if not cambios.editable(fid) or cambios.filas[fid]["clase"] != "riesgo" or not cambios.campos(fid).get("control"):
            continue
        c = cambios.campos(fid)
        bajan = {r: c[r + "_propuesta"] for r, i in _RESIDUALES if c[r + "_propuesta"] < c[i + "_propuesta"]}
        if bajan:
            previo = c.get("recorte")
            cambios.poner(fid, recorte={"motivo": "consolidacion_misma_funcion", **bajan, **({"previo": previo} if previo else {})},
                          **{r + "_propuesta": c[i + "_propuesta"] for r, i in _RESIDUALES if r in bajan})
        cambios.avisar(fid, {"c": "circular"})


def _omitidos(cambios, pedidos, paquete):
    for fid, fuente, cita in pedidos:
        if not cambios.editable(fid) or not _cita_en(cita, fuente):
            continue
        if cambios.campos(fid).get("control") and _par(fuente) in {_par(o) for o in cambios.origenes(fid)}:
            continue        # la fila ya usa esa fuente como control
        cambios.avisar(fid, {"c": "control_no_aprovechado", "fuente": _rotulo(fuente, paquete), "cita": cita.strip()[:CITA_MAX],
                             "origen": {"tipo": fuente["tipo"], "ref": fuente["ref"]}})


def _contradicciones(cambios, pedidas, paquete) -> tuple:
    """(registro para el trabajo, {fila_id confirmadas})."""
    registro, confirmadas, vistas = [], set(), set()
    for a, cita_a, b, cita_b, fid in pedidas:
        if a is None or b is None or _par(a) == _par(b) or not _cita_en(cita_a, a) or not _cita_en(cita_b, b) \
                or frozenset((_par(a), _par(b))) in vistas:
            continue
        vistas.add(frozenset((_par(a), _par(b))))
        if fid not in cambios.filas or cambios.filas[fid]["clase"] != "riesgo":
            fid = next((i for i, f in cambios.filas.items() if f["clase"] == "riesgo" and f.get("estado") != "descartado"
                        and {_par(a), _par(b)} <= {_par(o) for o in cambios.campos(i).get("origen_peligro") or []}), "")
        lados = {k: {"fuente": _rotulo(o, paquete), "cita": t.strip()[:CITA_MAX]} for k, o, t in (("a", a, cita_a), ("b", b, cita_b))}
        registro.append({"fila": fid, **lados})
        if not fid:
            continue
        confirmadas.add(fid)
        if cambios.editable(fid):
            citas = _union(cambios.campos(fid).get("origen_peligro") or [],
                           [{"tipo": o["tipo"], "ref": o["ref"]} for o in (a, b)], ctl.CITAS_FILA_MAX)
            cambios.poner(fid, contradiccion=True, origen_peligro=citas)
            cambios.avisar(fid, {"c": "contradiccion"})
    return registro, confirmadas


def _fusionar(cambios, grupos, descartar: list) -> list:
    fusiones, hechas = [], set()
    orden = {fid: n for n, fid in enumerate(cambios.filas)}
    for grupo in grupos:
        ids = sorted({i for i in grupo if i not in hechas and cambios.editable(i) and cambios.filas[i]["clase"] == "riesgo"}, key=orden.get)
        if len(ids) < 2:
            continue
        primera, sumadas = ids[0], []
        for otra in ids[1:]:
            a, b = cambios.campos(primera), cambios.campos(otra)
            urs = list(dict.fromkeys(a["urs"] + b["urs"]))
            fuera = set(urs[URS_MAX:])
            cubiertos = {u for i, f in cambios.filas.items() if i not in ids and i not in hechas and f.get("estado") != "descartado"
                         for u in cambios.campos(i).get("urs") or []}
            distintas = any(a.get(k) and b.get(k) and a[k] != b[k] for k in ("gap", "fc"))
            if fuera - cubiertos or distintas:      # fusionar dejaria un requisito, una brecha o una funcion sin riesgo: quedan las dos, avisado
                cambios.avisar(otra, {"c": "duplicado_sin_fusionar"})
                continue
            nuevos = {"urs": urs[:URS_MAX], "contradiccion": bool(a.get("contradiccion") or b.get("contradiccion")),
                      "origen_peligro": _union(a.get("origen_peligro") or [], b.get("origen_peligro") or [], ctl.CITAS_FILA_MAX),
                      **{k: a[k] or b[k] for k in ("gap", "fc", "mitigacion")}}
            for k in _NIVELES:
                nuevos[k + "_propuesta"] = max(a[k + "_propuesta"], b[k + "_propuesta"])
            for r, i in _RESIDUALES:      # una baja ya leida se conserva; lo que no bajaba sigue sin bajar con el inicial nuevo
                bajaba = a[r + "_propuesta"] < a[i + "_propuesta"]
                nuevos[r + "_propuesta"] = a[r + "_propuesta"] if bajaba else nuevos[i + "_propuesta"]
            omitido = b.get("control") and not a.get("control")
            origenes = _union(cambios.origenes(primera), [] if omitido else cambios.origenes(otra), ctl.CITAS_FILA_MAX)
            cambios.poner(primera, origenes=origenes, **nuevos)
            for aviso in b.get("consolidacion") or []:
                cambios.avisar(primera, aviso)
            if omitido and cambios.origenes(otra):
                cambios.avisar(primera, {"c": "control_no_aprovechado", "fuente": "control de una fila fusionada",
                                         "cita": str(b["control"])[:CITA_MAX]})
            descartar.append((otra, primera))
            cambios.nuevos.pop(otra, None)
            hechas.add(otra)
            sumadas.append(otra)
        if sumadas:
            hechas.add(primera)
            cambios.avisar(primera, {"c": "fusionada", "n": len(sumadas)})
            fusiones.append({"en": primera, "n": len(sumadas)})
    return fusiones


def _severidad_dispar(cambios, fuera: set):
    vivas = [i for i, f in cambios.filas.items() if i not in fuera and f["clase"] == "riesgo" and f.get("estado") != "descartado"]
    claves = {i: {(u, _par(o)) for u in cambios.campos(i).get("urs") or [] for o in cambios.campos(i).get("origen_peligro") or []
                  if o.get("tipo") != "urs"} for i in vivas}
    severidad = {i: alm.campos_vigentes_de({**cambios.filas[i], "campos": cambios.campos(i)}).get("S_propuesta") for i in vivas}
    for n, a in enumerate(vivas):
        for b in vivas[n + 1:]:
            if claves[a] & claves[b] and severidad[a] != severidad[b]:
                for i in (a, b):
                    if cambios.editable(i):
                        cambios.avisar(i, {"c": "severidad_dispar"})


def _criticas_sin_riesgo(cambios, fuera: set, paquete: dict) -> list:
    """[(fila_id, urs_id)] de las exclusiones escritas sobre un requisito de criticidad alta del URS que ningun riesgo vivo traza, que no
    se derivan al IRA y que piden una funcion (no solo delimitan el alcance o el entorno). No depende de lo que diga la lectura."""
    requisitos = {r["id"]: r for r in (paquete.get("urs") or {}).get("requisitos") or []}
    trazados = {u for i, f in cambios.filas.items() if i not in fuera and f["clase"] == "riesgo" and f.get("estado") != "descartado"
                for u in cambios.campos(i).get("urs") or []}
    out = []
    for fid, f in cambios.filas.items():
        if f["clase"] != "exclusion" or not cambios.editable(fid) or cambios.campos(fid).get("marcador"):
            continue
        for u in _urs(f):
            r = requisitos.get(u)
            if r and r.get("criticidad") in CRITICIDAD_ALTA and u not in trazados and not infra.delimita_alcance(r) \
                    and not ctl.derivada_al_ira(f.get("texto"), r.get("texto"), r.get("grupo")):
                out.append((fid, u))
    return out


def revisar_criticas(filas: list, paquete: dict) -> dict:
    """{fila_id: campos nuevos} de las exclusiones que, al terminar la cadena, dejan sin riesgo a un requisito de criticidad alta y todavia no
    estaban senaladas: quedan avisadas, con su hallazgo al guardar."""
    cambios = _Cambios(filas)
    for fid, _u in _criticas_sin_riesgo(cambios, set(), paquete):
        if not any(a.get("c") == "exclusion_indebida" for a in cambios.campos(fid).get("consolidacion") or []):
            cambios.avisar(fid, {"c": "exclusion_indebida", "m": "funcion_central"})
    return {fid: campos for fid, (campos, _o) in cambios.nuevos.items()}


def aplicar(filas: list, respuestas: list, paquete: dict, *, completa: bool) -> dict:
    """Determinista. `respuestas`: [(lote, veredicto)] de las partes leidas; `completa`: se leyeron todas. Devuelve {"campos": {fila_id: (campos,
    origenes|None)}, "descartar": [(fila_id, fila_id_que_la_absorbe)], "informe": {"fusiones", "contradicciones", "exclusiones", "avisos"}}.
    Solo cambia filas todavia propuestas."""
    cambios = _Cambios(filas)
    circulares, omitidos, contradicciones, grupos, exclusiones = [], [], [], [], {}
    for lote, v in respuestas:
        fila, fuente = lote["filas"].get, lote["fuentes"].get
        circulares += [fila(r) for r in v["circulares"] if fila(r)]
        omitidos += [(fila(o["fila"]), fuente(x["origen"]), x["cita"]) for o in v["controles_por_fila"] for x in o["candidatos"]]
        contradicciones += [(fuente(c["a"]["origen"]), c["a"]["cita"], fuente(c["b"]["origen"]), c["b"]["cita"], fila(c["fila"]))
                            for c in v["contradicciones"]]
        grupos += [[fila(r) for r in g["filas"] if fila(r)] for g in v["duplicados"]]
        for e in v["exclusiones_a_revisar"]:
            exclusiones.setdefault(e["urs"], e["motivo"])
    # un requisito que solo delimita el alcance o el entorno no pide una funcion: su exclusion no se rehace aunque la lectura la senale
    requisitos = {r["id"]: r for r in (paquete.get("urs") or {}).get("requisitos") or []}
    exclusiones = {u: m for u, m in exclusiones.items() if not (requisitos.get(u) and infra.delimita_alcance(requisitos[u]))}
    _circulares(cambios, circulares)
    _omitidos(cambios, omitidos, paquete)
    registro, confirmadas = _contradicciones(cambios, contradicciones, paquete)
    senaladas = []
    for fid, f in cambios.filas.items():
        if f["clase"] != "exclusion" or f.get("estado") == "descartado":
            continue
        urs = [u for u in _urs(f) if u in exclusiones]
        if urs and cambios.editable(fid):
            cambios.avisar(fid, {"c": "exclusion_indebida", "m": exclusiones[urs[0]]})
            senaladas += [{"urs": u, "m": exclusiones[u]} for u in urs if u not in {x["urs"] for x in senaladas}]
    descartar = []
    fusiones = _fusionar(cambios, grupos, descartar)
    absorbidas = dict(descartar)
    for fid, u in _criticas_sin_riesgo(cambios, set(absorbidas), paquete):
        if u not in {x["urs"] for x in senaladas}:      # lo que la lectura ya senalo conserva su motivo
            cambios.avisar(fid, {"c": "exclusion_indebida", "m": "funcion_central"})
            senaladas.append({"urs": u, "m": "funcion_central"})
    registro = [{**c, "fila": absorbidas.get(c["fila"], c["fila"])} for c in registro]
    confirmadas = {absorbidas.get(i, i) for i in confirmadas}
    fuera = set(absorbidas)
    if completa:
        for fid, f in cambios.filas.items():
            if f["clase"] == "riesgo" and fid not in fuera and fid not in confirmadas and cambios.editable(fid) \
                    and cambios.campos(fid).get("contradiccion"):
                cambios.avisar(fid, {"c": "contradiccion_no_confirmada"})
    _severidad_dispar(cambios, fuera)
    avisos = {}
    for fid, (campos, _o) in cambios.nuevos.items():
        for a in campos.get("consolidacion") or []:
            avisos[a["c"]] = avisos.get(a["c"], 0) + 1
    return {"campos": {fid: tuple(v) for fid, v in cambios.nuevos.items()}, "descartar": descartar,
            "informe": {"fusiones": fusiones, "contradicciones": registro, "exclusiones": senaladas, "avisos": avisos}}


# ── el guardado ──────────────────────────────────────────────────────────

def entrada(progreso: list):
    return next((p for p in reversed(progreso or []) if p.get("tanda") == PASO), None)


def hecha(progreso: list) -> bool:
    return (entrada(progreso) or {}).get("resultado") == "consolidado"


def hallazgos(trabajo: dict, items: list) -> list:
    """[(codigo, donde)] que la consolidacion suma a la autoverificacion del guardado. Todos tienen la salida «guardar igual»."""
    e = entrada((trabajo or {}).get("progreso"))
    out = [] if e and e.get("resultado") == "consolidado" else [("consolidacion_no_realizada", "0")]
    out += [("contradiccion_sin_riesgo", f"C{n}") for n, c in enumerate((e or {}).get("contradicciones") or [], 1) if not c.get("fila")]
    for f in items or []:
        if f.get("clase") == "exclusion" and f.get("estado") != "descartado" \
                and any(a.get("c") == "exclusion_indebida" for a in _campos(f).get("consolidacion") or []):
            senalados = {x.get("urs") for x in (e or {}).get("exclusiones") or []}
            urs = [u for u in _urs(f) if u in senalados] or _urs(f)[:1]
            out += [("exclusion_indebida", u) for u in urs if fu_urs.RE_ID_URS.fullmatch(u)]
    return out
