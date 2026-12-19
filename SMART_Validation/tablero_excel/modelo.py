"""Modelo de trazabilidad del tablero: datos del proyecto -> requisitos, riesgos, casos, evidencias, desvios, huecos.

Funciones puras: no tocan la base, la red ni el reloj (la hora llega en la entrada). Nunca lanzan por un dato
raro: un documento ausente, un campo vacio o un id mal formado se muestran como «Sin dato» y quedan anotados en
`observaciones` (hoja «Observaciones del armado»).

Los documentos se leen con las mismas funciones del motor de coherencia (`lector.leer`, `identificadores`,
`riesgo`); la cobertura y los saltos de numeracion se toman del paquete de coherencia (`pack`) cuando llega, en vez
de recalcularlos distinto. Sin paquete, el modelo calcula lo minimo y lo avisa.

Forma de la entrada (todo opcional):
  proyecto   {id, codigo, nombre, sistema, tipo, gamp, cliente, estado, marca_blanca, marca_blanca_nombre}
  documentos [{tipo, codigo, titulo, version, rev, estado, contenido(dict), actualizado(epoch), actualizado_por}]
  firmas     {disponible: bool, documentos: {TIPO: {estado, sealed_at, signers_total, signers_signed}}}
  pruebas    lista de pruebas que guarda el gestor en el proyecto (snapshot)
  ejecuciones [{test_id, status, finalized, executed_by, executed_at, evidence_ids:[...], pasos:n}]
  evidencias  [{id, sha256, size, mime, creada, creada_por}]
  pack        paquete de coherencia (o None)
  emisor, ahora (epoch)
"""
import re
import unicodedata
from datetime import datetime, timedelta, timezone

from . import motor

TZ_AR = timezone(timedelta(hours=-3))          # Argentina no tiene horario de verano
SIN_DATO = "Sin dato"
MAX_OBS = 2000
MAX_TEXTO = 1500

FASE_DE_PROTOCOLO = {"PIQ": "IQ", "POQ": "OQ", "PPQ": "PQ"}
FASE_DE_INFORME = {"IIQ": "IQ", "IOQ": "OQ", "IPQ": "PQ"}
FASES = ("IQ", "OQ", "PQ")

R_CONFORME, R_OBS, R_NO, R_NA, R_PEND, R_OTRO = ("Conforme", "Conforme con observaciones", "No conforme",
                                                 "No aplica", "Pendiente", "Otro resultado")
R_CURSO = "En curso"          # hay trabajo guardado pero la ejecucion no esta finalizada: no cuenta como ejecutado
RESULTADOS = (R_CONFORME, R_OBS, R_NO, R_NA, R_PEND, R_OTRO, R_CURSO)
NIVELES = ("ALTO", "MEDIO", "BAJO")
CRITICIDADES = ("CRÍTICO", "ALTO", "MEDIO", "BAJO")

# ── utilidades de texto ──────────────────────────────────────────────────────

_CTRL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\ufffe\uffff]")


def texto(v, maximo=MAX_TEXTO):
    """Texto de un valor de documento (celda {'text':..}, numero, None). Recortado y sin caracteres de control."""
    if isinstance(v, dict):
        v = v.get("text", "")
    if v is None or isinstance(v, (list, dict, tuple, set, bytes)):
        return ""
    t = _CTRL.sub(" ", str(v)).strip()
    return t[:maximo - 1] + "…" if len(t) > maximo else t


def sin_tildes(s):
    return "".join(c for c in unicodedata.normalize("NFD", str(s or "")) if unicodedata.category(c) != "Mn")


def limpiar_id(s):
    """Mismo saneado que el servidor y el navegador para los ids de evidencia."""
    return re.sub(r"[^a-zA-Z0-9_-]", "_", str(s))


def fecha_hora(epoch):
    """'dd/mm/aaaa HH:MM' en hora de Argentina, o '' si no es una fecha valida."""
    try:
        if isinstance(epoch, bool) or epoch is None or epoch == "":
            return ""
        x = float(epoch)
        if x > 1e11:                       # milisegundos
            x /= 1000.0
        if not (0 < x < 4e9):
            return ""
        return datetime.fromtimestamp(x, TZ_AR).strftime("%d/%m/%Y %H:%M")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def _fecha_dia(epoch):
    f = fecha_hora(epoch)
    return f[:10] if f else ""


def _entero(v):
    try:
        if isinstance(v, bool):
            return None
        f = float(str(v).strip().replace(",", "."))
        return int(f) if f == int(f) else None
    except (TypeError, ValueError, OverflowError):
        return None


def normalizar_resultado(valor):
    """Etiqueta unica del resultado de un caso. Misma regla que la pantalla de ejecuciones (resultadoLegible)."""
    e = sin_tildes(texto(valor)).upper().strip()
    if e in ("", "PENDING", "PENDIENTE", "NONE", "NULL", "SIN EJECUTAR", "EN CURSO", "NO EJECUTADO", "NOT RUN"):
        return R_PEND
    if e in ("PASS", "PASA", "OK", "CONFORME", "APROBADO", "PASSED"):
        return R_CONFORME
    if e in ("OBS", "PASS_OBS", "PASA CON OBSERVACIONES", "CONFORME CON OBSERVACIONES"):
        return R_OBS
    if e in ("FAIL", "NO PASA", "NOK", "NO CONFORME", "FALLA", "FAILED", "RECHAZADO"):
        return R_NO
    if e in ("NA", "N/A", "NO APLICA"):
        return R_NA
    return R_OTRO


def normalizar_criticidad(valor):
    e = sin_tildes(texto(valor)).upper().strip()
    return {"CRITICO": "CRÍTICO", "CRITICA": "CRÍTICO", "ALTO": "ALTO", "ALTA": "ALTO", "MEDIO": "MEDIO", "MEDIA": "MEDIO",
            "BAJO": "BAJO", "BAJA": "BAJO"}.get(e, "")


class Modelo:
    """Resultado de armar_modelo: listas de diccionarios listas para escribir."""

    def __init__(self):
        self.meta = {}
        self.documentos = []
        self.requisitos = []
        self.frs = []
        self.riesgos = []
        self.casos = []
        self.evidencias = []
        self.desvios = []
        self.huecos = []
        self.observaciones = []
        self.kpis = {}
        self.graficos = {}
        self.preliminar = True
        self.motivo_preliminar = ""
        self._obs_omitidas = 0

    def obs(self, tipo, donde, detalle):
        if len(self.observaciones) >= MAX_OBS:
            self._obs_omitidas += 1
            return
        self.observaciones.append({"tipo": tipo, "donde": texto(donde, 200), "detalle": texto(detalle, 600)})


# ── lectura de documentos ────────────────────────────────────────────────────

def _docs_por_tipo(entrada, m):
    """{TIPO: [doc...]} con el contenido saneado por el motor; los ilegibles se anotan."""
    mo = motor.cargar()
    out = {}
    for d in entrada.get("documentos") or []:
        if not isinstance(d, dict):
            continue
        tipo = str(d.get("tipo") or "").upper().strip()
        cont = d.get("contenido")
        if not tipo:
            continue
        if not isinstance(cont, dict) or not cont:
            m.obs("Documento sin contenido", d.get("codigo") or tipo,
                  f"El documento {tipo} no tiene contenido legible: no aporta datos al tablero.")
            cont = {}
        try:
            cont = mo.documentos.sanear({tipo: cont})[0].get(tipo, {})
        except Exception:
            cont = {}
        out.setdefault(tipo, []).append({**d, "tipo": tipo, "contenido": cont, "codigo": texto(d.get("codigo"), 80) or tipo})
    for t in out:
        out[t].sort(key=lambda x: x["codigo"])
    return out


def _donde(doc, reg):
    sec, num = "", ""
    try:
        s = doc["contenido"]["secciones"][reg.seccion]
        sec, num = texto(s.get("titulo"), 70), texto(s.get("numero"), 10)
    except Exception:
        pass
    lugar = f"sección {num}" if num else f"bloque {reg.seccion + 1}"
    return " · ".join([doc["codigo"], lugar + (f" «{sec}»" if sec else ""), f"fila {reg.pos + 1}"])


def _refs(mo, valor, familias):
    try:
        return list(mo.ident.leer_referencias(valor, familias))
    except Exception:
        return []


def _leer(mo, doc, tipo, lista):
    try:
        return mo.lector.leer(doc["contenido"], tipo).registros(lista)
    except Exception:
        return []


def _id_de(mo, reg, m, doc, familias_ok):
    """(clave, mal_formado) del id de un registro; (None, False) si no tiene id utilizable."""
    crudo = reg.id_crudo
    if not crudo:
        return None, False
    if reg.id is not None and reg.id.legible and reg.id.canonico:
        if reg.familia not in familias_ok:
            return None, False
        if not reg.id.exacto:
            m.obs("ID mal formado", _donde(doc, reg),
                  f"«{crudo[:60]}» está escrito fuera del formato canónico; se muestra como {reg.id.canonico}.")
        return reg.id.canonico, not reg.id.exacto
    m.obs("ID ilegible", _donde(doc, reg), f"«{crudo[:60]}» no se puede leer como identificador GxP; se muestra tal cual.")
    return crudo[:60], True


def _leer_requisitos(mo, docs, m):
    out, vistos = [], {}
    for doc in docs.get("URS", []):
        for r in _leer(mo, doc, "URS", "requisitos"):
            clave, malo = _id_de(mo, r, m, doc, ("URS", "URS-NF"))
            if not clave:
                continue
            if clave in vistos:
                m.obs("ID duplicado", _donde(doc, r), f"{clave} ya figura en {vistos[clave]['donde']}: se usa la primera aparición.")
                continue
            crit = normalizar_criticidad(r.valor("criticidad"))
            if texto(r.valor("criticidad")) and not crit:
                m.obs("Criticidad no reconocida", clave, f"«{texto(r.valor('criticidad'), 40)}» no es CRÍTICO/ALTO/MEDIO/BAJO.")
            fila = {"id": clave, "mal_formado": malo, "nf": r.familia == "URS-NF",
                    "descripcion": texto(r.valor("descripcion")), "criticidad": crit or SIN_DATO,
                    "tipo": texto(r.valor("tipo"), 40), "fuente": texto(r.valor("fuente"), 300),
                    "doc": doc["codigo"], "doc_tipo": "URS", "donde": _donde(doc, r), "fuera_alcance": False}
            vistos[clave] = fila
            out.append(fila)
    return out


def _leer_frs(mo, docs, m):
    out, vistos = [], set()
    for doc in docs.get("FRS", []):
        for r in _leer(mo, doc, "FRS", "requisitos"):
            clave, _malo = _id_de(mo, r, m, doc, ("FRS", "FRS-IF"))
            if not clave or clave in vistos:
                continue
            vistos.add(clave)
            urs = r.texto("urs")
            if not urs and isinstance(r.crudo, dict):
                urs = texto(r.crudo.get("urs") or r.crudo.get("ursId") or r.crudo.get("ursOrigen"))
            out.append({"id": clave, "urs": _refs(mo, urs, ("URS", "URS-NF")), "descripcion": texto(r.valor("descripcion")),
                        "criticidad": normalizar_criticidad(r.valor("criticidad")) or SIN_DATO,
                        "doc": doc["codigo"], "donde": _donde(doc, r)})
    return out


def _nivel_de_indice(mo, indice, escala, s):
    """Nivel (ALTO/MEDIO/BAJO) de un indice S x P x D de la escala, con la misma regla del motor."""
    try:
        cfg = mo.riesgo.ESCALAS[escala]
        n = next((n for n, lo, hi in cfg["niveles"] if lo <= indice <= hi), None)
        minimo = cfg.get("s_maxima_minimo")
        if n and minimo and s == cfg["rangos"]["S"][1] and mo.riesgo.rango_nivel(n) < mo.riesgo.rango_nivel(minimo):
            n = minimo
        return n
    except Exception:
        return None


def _leer_riesgos(mo, docs, m):
    out, vistos = [], {}
    for tipo in ("RA", "HLRA"):
        for doc in docs.get(tipo, []):
            try:
                escala = mo.riesgo.escala_de_ra(doc["contenido"])[0]
            except Exception:
                escala = "v1"
            for r in _leer(mo, doc, tipo, "riesgos"):
                clave, _malo = _id_de(mo, r, m, doc, ("RA",))
                if not clave:
                    continue
                if clave in vistos:
                    if tipo == "RA" and vistos[clave]["doc_tipo"] == "RA":
                        m.obs("ID duplicado", _donde(doc, r), f"{clave} ya figura en {vistos[clave]['donde']}.")
                    continue
                nivel = indice = rr = nivel_res = None
                S = P = D = None
                if r.forma == "objeto" and tipo == "RA":
                    c = mo.riesgo.clasificar_riesgo(r.valor("S"), r.valor("P"), r.valor("D"), escala)
                    nivel, indice, S, P, D = c["nivel"], c["indice"], c["S"], c["P"], c["D"]
                    if c["fuera_de_rango"]:
                        m.obs("Riesgo fuera de escala", clave, "; ".join(c["fuera_de_rango"])[:300])
                    rr = _entero(r.valor("RR"))
                    if rr is not None and escala in mo.riesgo.ESCALAS:
                        nivel_res = _nivel_de_indice(mo, rr, escala, S)
                elif r.forma == "fila":
                    nivel = mo.riesgo.nivel_de_texto(r.texto("nivel"))
                urs_raw = r.valor("urs", "")
                if not urs_raw and r.forma == "objeto" and isinstance(r.crudo, dict):
                    urs_raw = r.crudo.get("ursVinculados") or ""
                fila = {"id": clave, "urs": _refs(mo, urs_raw, ("URS", "URS-NF")),
                        "peligro": texto(r.valor("peligro")), "S": S, "P": P, "D": D, "indice": indice,
                        "nivel": nivel or SIN_DATO, "rr": rr, "nivel_res": nivel_res or SIN_DATO,
                        "control": texto(r.valor("control")), "escala": escala,
                        "doc": doc["codigo"], "doc_tipo": tipo, "donde": _donde(doc, r)}
                vistos[clave] = fila
                out.append(fila)
    return out


def _por_id(items):
    return {x["id"]: x for x in items}


def _leer_casos(mo, docs, m):
    """Casos definidos en los protocolos (PIQ/POQ/PPQ) + resultado declarado en los informes (IIQ/IOQ/IPQ)."""
    casos, por_id = [], {}
    for tipos, informe in ((FASE_DE_PROTOCOLO, False), (FASE_DE_INFORME, True)):
        for tipo, fase in tipos.items():
            for doc in docs.get(tipo, []):
                for r in _leer(mo, doc, tipo, "tcs"):
                    clave, _malo = _id_de(mo, r, m, doc, ("TC-IQ", "TC-OQ", "TC-PQ"))
                    if not clave:
                        continue
                    c = por_id.get(clave)
                    if c is None and informe:
                        m.obs("Caso en informe sin protocolo", _donde(doc, r),
                              f"{clave} figura en el informe {doc['codigo']} pero no en ningún protocolo cargado.")
                    if c is None:
                        c = {"id": clave, "fase": clave[3:5] if clave.startswith("TC-") else fase,
                             "titulo": "", "grupo": "", "urs": [], "ra": "", "nivel_texto": "", "tipo_tc": "",
                             "protocolo": "", "donde": "", "informe": "", "estado_informe": "", "ejecutor_informe": "",
                             "fecha_informe": "", "dup": 0}
                        por_id[clave] = c
                        casos.append(c)
                    if informe:
                        if not c["informe"]:
                            c["informe"] = doc["codigo"]
                            c["estado_informe"] = texto(r.valor("estado"), 60)
                            c["ejecutor_informe"] = texto(r.valor("ejecutor"), 80)
                            c["fecha_informe"] = texto(r.valor("fechaEjecucion"), 40)
                        continue
                    if not c["protocolo"]:
                        c["protocolo"] = doc["codigo"]
                        c["donde"] = _donde(doc, r)
                    # el resumen (matriz) y el detalle del mismo caso se completan entre si
                    for k, v in (("titulo", texto(r.valor("titulo"), 300)), ("grupo", texto(r.valor("grupo"), 120)),
                                 ("nivel_texto", texto(r.valor("nivel"), 40)), ("tipo_tc", texto(r.valor("tipoTC"), 40))):
                        if v and not c[k]:
                            c[k] = v
                    ra = mo.ident.identificar(r.texto("raVinculado"))
                    if ra is not None and ra.legible and ra.familia == "RA" and not c["ra"]:
                        c["ra"] = ra.canonico
                    for u in _refs(mo, r.valor("ursVinculados", ""), ("URS", "URS-NF")):
                        if u not in c["urs"]:
                            c["urs"].append(u)
    return casos


def _vincular_pruebas(mo, entrada, casos, m):
    """Une cada prueba guardada del gestor con su caso (por ID canonico). Lo que no encaja se agrega como caso propio."""
    por_id = {c["id"]: c for c in casos}
    ejec = {}
    for e in entrada.get("ejecuciones") or []:
        if isinstance(e, dict) and e.get("test_id") is not None:
            ejec[str(e["test_id"])] = e
    usados = set()
    for p in entrada.get("pruebas") or []:
        if not isinstance(p, dict) or p.get("id") is None:
            continue
        tid = str(p["id"])
        raw = texto(p.get("tcId"), 80)
        ident = mo.ident.identificar(raw) if raw else None
        clave = ident.canonico if ident is not None and ident.legible and ident.familia in ("TC-IQ", "TC-OQ", "TC-PQ") else None
        c = por_id.get(clave) if clave else None
        if c is None:
            nuevo = clave or raw or tid
            c = {"id": nuevo, "fase": clave[3:5] if clave else SIN_DATO, "titulo": texto(p.get("name"), 300), "grupo": "",
                 "urs": [], "ra": "", "nivel_texto": "", "tipo_tc": "", "protocolo": "", "donde": "", "informe": "",
                 "estado_informe": "", "ejecutor_informe": "", "fecha_informe": "", "dup": 0, "solo_alfa": True}
            if clave:
                m.obs("Prueba sin caso en protocolo", nuevo, "Hay una prueba en Alfa cuyo ID no figura en ningún protocolo cargado.")
                por_id[clave] = c
            else:
                m.obs("Prueba sin ID de caso", nuevo, "La prueba no tiene un ID TC-IQ/OQ/PQ-nnn legible: se muestra con el nombre que tiene en Alfa.")
            casos.append(c)
        if c.get("test_id"):
            c["dup"] += 1
            m.obs("Prueba repetida", c["id"], f"Más de una prueba de Alfa usa el ID {c['id']}: se usa la primera.")
            continue
        c["test_id"] = tid
        c["prueba"] = p
        c["ejec"] = ejec.get(tid)
        usados.add(tid)
    for tid in ejec:
        if tid not in usados:
            m.obs("Ejecución sin prueba", tid, "Hay una ejecución guardada de una prueba que ya no está en el proyecto: no se incluye como caso.")


def _resolver_resultados(casos):
    """Resultado de cada caso. Si hay una ejecucion en Alfa, ESA manda: ni el proyecto guardado ni el informe pueden
    convertir en conforme un caso que en Alfa esta vacio, pendiente o sin finalizar. Una ejecucion con resultado pero
    sin finalizar (reabierta o autoguardada) es «En curso», no un resultado."""
    for c in casos:
        e = c.get("ejec") or {}
        p = c.get("prueba") or {}
        res, fuente, who, fecha = R_PEND, "Sin ejecutar", "", ""
        quien = texto(e.get("executed_by_name") or e.get("executed_by"), 80)
        if e:
            st = texto(e.get("status"), 60)
            res_st = normalizar_resultado(st) if st else R_PEND
            fin = bool(e.get("finalized"))
            hay_trabajo = bool(res_st != R_PEND or e.get("pasos") or e.get("evidence_ids"))
            if res_st != R_PEND and fin:
                res, fuente, who, fecha = res_st, "Ejecución en Alfa", quien, fecha_hora(e.get("executed_at"))
            elif hay_trabajo and not fin:
                res, fuente, who, fecha = R_CURSO, "En curso en Alfa (sin finalizar)", quien, fecha_hora(e.get("executed_at"))
        elif p.get("finalized") is True and normalizar_resultado(p.get("resultado")) != R_PEND:
            res, fuente = normalizar_resultado(p.get("resultado")), "Proyecto guardado en Alfa"
            fecha = fecha_hora(p.get("finalizedDate"))
        elif c.get("estado_informe") and normalizar_resultado(c["estado_informe"]) != R_PEND:
            res, fuente = normalizar_resultado(c["estado_informe"]), "Informe " + c["informe"]
            who, fecha = c.get("ejecutor_informe", ""), c.get("fecha_informe", "")
        elif p.get("resultado") and normalizar_resultado(p.get("resultado")) != R_PEND:
            res, fuente = R_CURSO, "En curso en Alfa (sin finalizar)"
        c["resultado"], c["fuente_resultado"] = res, fuente
        c["ejecutor"], c["fecha_ejec"] = who, fecha
        c["finalizada"] = res not in (R_PEND, R_CURSO)
        ea = e.get("executed_at")
        c["epoch"] = ea if isinstance(ea, (int, float)) and not isinstance(ea, bool) else None


def _num(s):
    n = _entero(s)
    return (0, n) if n is not None else (1, 0)


def _asociar_evidencias(entrada, casos):
    """Evidencias del almacen + referencias de las pruebas -> lista de evidencias con su caso."""
    proj_id = str((entrada.get("proyecto") or {}).get("id") or "")
    pref = limpiar_id(proj_id) + "_"
    almacen = {}
    for ev in entrada.get("evidencias") or []:
        if isinstance(ev, dict) and ev.get("id"):
            almacen[str(ev["id"])] = ev
    por_tid = {limpiar_id(c["test_id"]): c for c in casos if c.get("test_id")}
    evs = {}

    def _alta(cid, caso, **meta):
        e = evs.get(cid)
        if e is None:
            e = {"id": cid, "caso": caso["id"] if caso else "", "paso": "", "descripcion": "", "archivo": "", "capturada": "",
                 "huella": "", "bytes": None, "mime": "", "subida_por": "", "subida_en": "", "almacen": False,
                 "referenciada": False, "test_id": caso.get("test_id", "") if caso else ""}
            evs[cid] = e
        for k, v in meta.items():
            if v not in (None, "") and not e.get(k):
                e[k] = v
        return e

    for c in casos:
        tid = c.get("test_id")
        if not tid:
            continue
        ltid = limpiar_id(tid)
        evidencias_prueba = (c.get("prueba") or {}).get("evidences")
        for ev in evidencias_prueba if isinstance(evidencias_prueba, list) else []:
            if not isinstance(ev, dict) or ev.get("isEmpty"):
                continue
            clave = ev.get("uid") if ev.get("uid") not in (None, "") else ev.get("step")
            if clave in (None, ""):
                continue
            cid = limpiar_id(f"{pref}{ltid}_evidence_{clave}")[:300]
            exif = ev.get("exif") if isinstance(ev.get("exif"), dict) else {}
            e = _alta(cid, c, paso=texto(ev.get("step"), 20), descripcion=texto(ev.get("description") or ev.get("title"), 400),
                      archivo=texto(ev.get("originalFileName") or exif.get("originalFileName"), 200),
                      capturada=texto(ev.get("captureTimestamp") or ev.get("timestamp"), 60))
            e["referenciada"] = True
        ids = (c.get("ejec") or {}).get("evidence_ids")
        for cid in ids if isinstance(ids, list) else []:
            if isinstance(cid, str) and cid:
                _alta(cid[:300], c)["referenciada"] = True
    for cid, row in almacen.items():
        caso = None
        if cid not in evs and cid.startswith(pref) and "_evidence_" in cid:
            caso = por_tid.get(cid[len(pref):].split("_evidence_", 1)[0])
        e = _alta(cid, caso)
        e["almacen"] = True
        e["huella"] = texto(row.get("sha256"), 64)
        sz = row.get("size")
        e["bytes"] = sz if isinstance(sz, int) and not isinstance(sz, bool) else None
        e["mime"] = texto(row.get("mime"), 40)
        e["subida_por"] = texto(row.get("creada_por"), 80)
        e["subida_en"] = fecha_hora(row.get("creada"))
    lista = sorted(evs.values(), key=lambda x: (x["caso"] or "~", _num(x["paso"]), x["id"]))
    por_caso = {}
    for e in lista:
        if e["caso"]:
            e["estado"] = "Guardada" if e["almacen"] else "Referenciada, falta en el almacén"
            por_caso.setdefault(e["caso"], []).append(e)
        else:
            e["estado"] = "Guardada, sin caso asociado"
    for c in casos:
        mis = por_caso.get(c["id"], [])
        c["evidencias"] = [e["id"] for e in mis]
        c["n_evid"] = sum(1 for e in mis if e["almacen"])            # solo las que existen en el almacen
        c["n_evid_faltan"] = sum(1 for e in mis if not e["almacen"])  # referenciadas pero ausentes: se cuentan aparte
    return lista


_ESTADOS_CERRADOS = {"CERRADO", "CERRADA", "VERIFICADO", "VERIFICADA", "COMPLETADO", "COMPLETADA", "CERRADO Y VERIFICADO",
                     "CERRADA Y VERIFICADA", "CERRADO/VERIFICADO", "CERRADA/VERIFICADA", "CLOSED", "VERIFIED", "COMPLETED"}
_ESTADOS_ABIERTOS = {"ABIERTO", "ABIERTA", "PENDIENTE", "EN PROCESO", "EN CURSO", "EN IMPLEMENTACION", "IMPLEMENTADO",
                     "IMPLEMENTADA", "OPEN", "PENDING", "IN PROGRESS"}


def _estado_norm(capa_estado):
    return re.sub(r"\s+", " ", sin_tildes(texto(capa_estado, 80)).upper().replace(".", " ")).strip()


def _cerrada(capa_estado):
    """Cerrado SOLO si el estado normalizado es exactamente uno de la lista: «No cerrada», «No verificada» o un
    valor desconocido NO son cierre."""
    return _estado_norm(capa_estado) in _ESTADOS_CERRADOS


def _reconocida(capa_estado):
    e = _estado_norm(capa_estado)
    return e in _ESTADOS_CERRADOS or e in _ESTADOS_ABIERTOS


def _leer_desvios(mo, docs, m):
    out, vistos = [], set()
    for doc in docs.get("NCR", []):
        capas = {}
        for r in _leer(mo, doc, "NCR", "capas"):
            capas.setdefault(r.texto("ncId"), r)
        sin_id = 0
        for r in _leer(mo, doc, "NCR", "hallazgos"):
            nid = r.id_crudo[:60]
            if not nid:
                sin_id += 1
                nid = f"{SIN_DATO} {sin_id}"
                m.obs("Hallazgo sin ID", _donde(doc, r), f"Un hallazgo de {doc['codigo']} no tiene ID: se lista como «{nid}» y se cuenta como abierto.")
            elif nid in vistos:
                k = 2
                while f"{nid} (repetido {k})"[:60] in vistos:
                    k += 1
                m.obs("Hallazgo con ID repetido", _donde(doc, r), f"El ID {nid} figura más de una vez en {doc['codigo']}: se lista aparte como «{nid} (repetido {k})» y se cuenta como abierto.")
                nid = f"{nid} (repetido {k})"[:60]
            vistos.add(nid)
            anomalo = nid.startswith(SIN_DATO + " ") or nid.endswith(")") and " (repetido " in nid
            capa = None if anomalo else capas.get(nid)
            capa_estado = capa.texto("estadoCapa") if capa else ""
            limit = r.valor("limitacionAceptada") is True
            if anomalo:
                estado = "Abierto"           # sin ID propio no se puede ligar a una CAPA: no se da por cerrado
            elif capa is not None and _cerrada(capa_estado):
                estado = "Cerrado"
            elif limit:
                estado = "Aceptado como limitación"
            else:
                estado = "Abierto"
                if capa_estado and not _reconocida(capa_estado):
                    m.obs("Estado de CAPA no reconocido", nid, f"«{capa_estado[:40]}»: se cuenta como abierto hasta que figure como cerrado o verificado.")
            out.append({"id": nid, "tipo": texto(r.valor("tipo"), 40), "criticidad": texto(r.valor("criticidad"), 40) or SIN_DATO,
                        "casos": _refs(mo, r.valor("tcRef", ""), ("TC-IQ", "TC-OQ", "TC-PQ")),
                        "origen": texto(r.valor("docOrigen"), 80), "descripcion": texto(r.valor("descripcion")),
                        "apertura": texto(r.valor("fechaApertura"), 40),
                        "capa_estado": capa_estado or ("Sin CAPA registrada" if capa is None else SIN_DATO),
                        "cierre": capa.texto("fechaCierre") if capa else "", "responsable": capa.texto("responsable") if capa else "",
                        "estado": estado, "doc": doc["codigo"], "donde": _donde(doc, r)})
    if not out:
        for doc in docs.get("VSR", []):
            for r in _leer(mo, doc, "VSR", "hallazgos"):
                nid = r.id_crudo[:60]
                anomalo = not nid or nid in vistos
                if anomalo:
                    k = 1
                    base = nid or SIN_DATO
                    while f"{base} (repetido {k})"[:60] in vistos:
                        k += 1
                    nid = f"{base} (repetido {k})"[:60]
                    m.obs("Hallazgo sin ID o con ID repetido", _donde(doc, r),
                          f"Un hallazgo de {doc['codigo']} no tiene ID propio: se lista como «{nid}» y se cuenta como abierto.")
                vistos.add(nid)
                est = r.texto("estado")
                if est and not _reconocida(est):
                    m.obs("Estado de hallazgo no reconocido", nid, f"«{est[:40]}»: se cuenta como abierto hasta que figure como cerrado o verificado.")
                out.append({"id": nid, "tipo": "", "criticidad": texto(r.valor("criticidad"), 40) or SIN_DATO,
                            "casos": _refs(mo, r.valor("tcRef", ""), ("TC-IQ", "TC-OQ", "TC-PQ")), "origen": doc["codigo"],
                            "descripcion": texto(r.valor("descripcion")), "apertura": "", "capa_estado": est or SIN_DATO, "cierre": "",
                            "responsable": "", "estado": "Cerrado" if (_cerrada(est) and not anomalo) else "Abierto", "doc": doc["codigo"],
                            "donde": _donde(doc, r)})
    return out


# ── documentos y firmas ──────────────────────────────────────────────────────

_ESTADO_OMEGA = {"aprobado": "Aprobado y sellado", "en_aprobacion": "En aprobación", "en_revision": "En revisión",
                 "no_enviado": "No enviado a Omega"}
_ESTADO_ALFA = {"draft": "Borrador", "needs_revision": "Requiere revisión", "approved": "Aprobado (registro antiguo)"}
_ORDEN = ["HLRA", "VP", "URS", "FRS", "DS", "RA", "IRA", "RRM", "MTR", "PIQ", "IIQ", "RIQ", "POQ", "IOQ", "NCR", "ROQ",
          "PPQ", "IPQ", "RPQ", "AEX", "VSR", "EVRA", "EVPROT", "EVIR"]


def _documentos(entrada, docs):
    firmas = entrada.get("firmas") if isinstance(entrada.get("firmas"), dict) else {}
    disponible = bool(firmas.get("disponible"))
    fd = firmas.get("documentos") if isinstance(firmas.get("documentos"), dict) else {}
    cuantos = {t: len(v) for t, v in docs.items()}
    filas = []
    for tipo in sorted(docs, key=lambda t: _ORDEN.index(t) if t in _ORDEN else 99):
        for d in docs[tipo]:
            cont = d["contenido"] if isinstance(d["contenido"], dict) else {}
            cab = cont.get("document") if isinstance(cont.get("document"), dict) else {}
            tr = cont.get("trazabilidad") if isinstance(cont.get("trazabilidad"), dict) else {}
            fe = fd.get(tipo) or fd.get(tipo.lower())
            sello = firmantes = ""
            if not disponible:
                omega = "Sin dato (sin conexión con Omega)"
            elif cuantos[tipo] > 1:
                omega = "Sin dato (hay varios documentos de este tipo)"
            elif not isinstance(fe, dict):
                omega = "Sin dato"
            else:
                omega = _ESTADO_OMEGA.get(fe.get("estado"), SIN_DATO)
                sello = texto(fe.get("sealed_at"), 40)
                if fe.get("signers_total") is not None:
                    firmantes = f"{fe.get('signers_signed', 0)} de {fe.get('signers_total', 0)}"
            filas.append({"tipo": tipo, "codigo": d["codigo"],
                          "titulo": texto(d.get("titulo") or cab.get("headerTitle") or cab.get("titleEs"), 200),
                          "version": texto(cab.get("version") or d.get("version"), 20) or SIN_DATO, "rev": d.get("rev"),
                          "estado_alfa": _ESTADO_ALFA.get(str(d.get("estado") or "").lower(), SIN_DATO),
                          "estado_omega": omega, "sellado": sello, "firmantes": firmantes,
                          "modificado": fecha_hora(d.get("actualizado")), "modificado_por": texto(d.get("actualizado_por"), 80),
                          "recibe_de": ", ".join(str(x) for x in (tr.get("recibeDe") or []) if isinstance(x, str))[:200],
                          "alimenta_a": ", ".join(str(x) for x in (tr.get("alimentaA") or []) if isinstance(x, str))[:200]})
    return filas


def _epoch(v):
    """Segundos desde 1970 de un numero (segundos o milisegundos) o de un texto ISO 8601; None si no se entiende."""
    try:
        if isinstance(v, bool) or v is None or v == "":
            return None
        if isinstance(v, (int, float)):
            x = float(v)
            return x / 1000.0 if x > 1e11 else x
        t = str(v).strip().replace("Z", "+00:00")
        d = datetime.fromisoformat(t)
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.timestamp()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _sin_finalizar(entrada):
    n = 0
    for e in entrada.get("ejecuciones") or []:
        if not isinstance(e, dict) or e.get("finalized"):
            continue
        st = texto(e.get("status"), 60)
        if (st and normalizar_resultado(st) != R_PEND) or e.get("pasos") or e.get("evidence_ids"):
            n += 1
    return n


def _preliminar(documentos, entrada=None):
    """DEFINITIVO solo si TODO esto se cumple; si no, PRELIMINAR con el motivo (que va en la portada):
    1) un unico VSR aprobado y sellado segun Omega, consultado en el momento de emitir (sin cache);
    2) la huella sellada en Omega coincide con el VSR actual de Alfa (si no se puede comparar, no se afirma);
    3) ninguna ejecucion sin finalizar;
    4) ninguna ejecucion ni evidencia modificada despues del sellado."""
    entrada = entrada if isinstance(entrada, dict) else {}
    vsr = [d for d in documentos if d["tipo"] == "VSR"]
    if not vsr:
        return True, "Sin informe final de validación (VSR) cargado."
    if len(vsr) > 1:
        return True, "Hay varios informes finales (VSR): no se puede confirmar cuál rige."
    e = vsr[0]["estado_omega"]
    if e.startswith("Sin dato"):
        return True, "No se pudo confirmar en Omega que el informe final (VSR) esté aprobado."
    if e != "Aprobado y sellado":
        return True, f"El informe final (VSR) no está aprobado: {e.lower()}."
    firmas = entrada.get("firmas") if isinstance(entrada.get("firmas"), dict) else {}
    if firmas.get("fresca") is not True:
        return True, "El estado del VSR en Omega no se consultó en el momento de emitir el tablero."
    h_omega, h_alfa = entrada.get("vsr_hash_omega"), entrada.get("vsr_hash_alfa")
    if not (isinstance(h_omega, str) and h_omega and isinstance(h_alfa, str) and h_alfa):
        return True, "No se pudo comparar el VSR de Alfa con el que se selló en Omega."
    if h_omega.lower() != h_alfa.lower():
        return True, "El VSR de Alfa no coincide con el que se selló en Omega (cambió después del sellado)."
    n = _sin_finalizar(entrada)
    if n:
        return True, f"Hay {n} ejecución(es) de prueba sin finalizar."
    sello = _epoch(vsr[0].get("sellado"))
    if sello is None:
        return True, "No se pudo confirmar la fecha de sellado del VSR."
    for lista, clave, que in ((entrada.get("ejecuciones"), "actualizada", "una ejecución"),
                              (entrada.get("evidencias"), "actualizada", "una evidencia")):
        for x in lista or []:
            t = _epoch(x.get(clave)) if isinstance(x, dict) else None
            if t is not None and t > sello + 1:
                return True, f"Se modificó {que} después del sellado del VSR."
    return False, ""


# ── trazabilidad, huecos, indicadores ────────────────────────────────────────

_PEOR = {R_NO: 6, R_OTRO: 5, R_CURSO: 4, R_PEND: 3, R_OBS: 2, R_CONFORME: 1, R_NA: 0}


def _resultado_global(cs):
    if not cs:
        return "Sin caso"
    return max((c["resultado"] for c in cs), key=lambda r: _PEOR.get(r, 0))


def _nivel_max(niveles):
    for n in NIVELES:
        if n in niveles:
            return n
    return SIN_DATO


def _armar_trazabilidad(reqs, frs, riesgos, casos, desvios, fuera):
    ras = _por_id(riesgos)
    por_urs_frs, por_urs_ra, por_urs_caso, por_ra_caso, por_caso_desvio = {}, {}, {}, {}, {}
    for f in frs:
        for u in f["urs"]:
            por_urs_frs.setdefault(u, []).append(f["id"])
    for r in riesgos:
        for u in r["urs"]:
            por_urs_ra.setdefault(u, []).append(r["id"])
    for c in casos:
        for u in c["urs"]:
            por_urs_caso.setdefault(u, []).append(c)
        if c["ra"]:
            por_ra_caso.setdefault(c["ra"], []).append(c)
    for d in desvios:
        for tc in d["casos"]:
            por_caso_desvio.setdefault(tc, []).append(d["id"])
    for c in casos:
        c["desvios"] = por_caso_desvio.get(c["id"], [])
    for q in reqs:
        cs = por_urs_caso.get(q["id"], [])
        ra_ids = list(por_urs_ra.get(q["id"], []))
        for c in cs:
            if c["ra"] and c["ra"] not in ra_ids:
                ra_ids.append(c["ra"])
        q["fuera_alcance"] = q["id"] in fuera
        q["frs"] = por_urs_frs.get(q["id"], [])
        q["ras"] = ra_ids
        q["nivel_max"] = _nivel_max([ras[r]["nivel"] for r in ra_ids if r in ras])
        q["casos"] = {f: [c["id"] for c in cs if c["fase"] == f] for f in FASES}
        q["otros_casos"] = [c["id"] for c in cs if c["fase"] not in FASES]
        q["n_casos"] = len(cs)
        q["n_finalizados"] = sum(1 for c in cs if c.get("finalizada"))
        q["resultado"] = "Fuera del alcance" if q["fuera_alcance"] else _resultado_global(cs)
        q["n_evid"] = sum(c.get("n_evid", 0) for c in cs)
        ds = []
        for c in cs:
            for d in c["desvios"]:
                if d not in ds:
                    ds.append(d)
        q["desvios"] = ds
        q["cubierto"] = bool(cs)
    for r in riesgos:
        cs = por_ra_caso.get(r["id"], [])
        r["casos"] = [c["id"] for c in cs]
        r["resultado"] = _resultado_global(cs)
        r["n_evid"] = sum(c.get("n_evid", 0) for c in cs)


def _huecos(m, reqs, riesgos, casos, evidencias, pack, fuera):
    h = m.huecos

    def add(tipo, sev, elemento, detalle, doc="", fuente="Tablero"):
        h.append({"tipo": tipo, "severidad": sev, "elemento": texto(elemento, 80), "detalle": texto(detalle, 500),
                  "documento": texto(doc, 120), "fuente": fuente})

    req_ids = {q["id"] for q in reqs}
    ra_ids = {r["id"] for r in riesgos}
    cov = pack.get("coverage") if isinstance(pack, dict) and isinstance(pack.get("coverage"), dict) else None
    if cov:
        sin = set(cov.get("ursWithoutIQ") or []) & set(cov.get("ursWithoutOQ") or []) & set(cov.get("ursWithoutPQ") or [])
        sin_ra = list(cov.get("raWithoutTc") or [])
        fuente = "Motor de coherencia"
    else:
        sin = {q["id"] for q in reqs if not q["n_casos"] and q["id"] not in fuera}
        sin_ra = [r["id"] for r in riesgos if not r["casos"]]
        fuente = "Tablero"
        m.obs("Motor de coherencia no disponible", "Huecos", "La cobertura y las referencias se calcularon con las relaciones propias del tablero.")
    por_req = _por_id(reqs)
    por_ra = _por_id(riesgos)
    for u in sorted(sin):
        q = por_req.get(u)
        grave = q is not None and q["criticidad"] in ("CRÍTICO", "ALTO")
        add("Requisito sin ningún caso de prueba", "Crítico" if grave else "Mayor", u,
            "Ningún caso IQ/OQ/PQ cita este requisito." + (f" Criticidad {q['criticidad']}." if q else ""), q["doc"] if q else "", fuente)
    for r in sin_ra:
        rr = por_ra.get(r)
        alto = rr is not None and rr["nivel"] == "ALTO"
        add("Riesgo ALTO sin caso de prueba" if alto else "Riesgo sin caso de prueba", "Crítico" if alto else "Mayor", r,
            "Ningún caso de prueba referencia este riesgo.", rr["doc"] if rr else "", fuente)
    for c in casos:
        if not c["urs"]:
            add("Caso sin requisito", "Menor" if c.get("solo_alfa") else "Mayor", c["id"],
                "Prueba en Alfa sin caso en protocolo ni requisito asociado." if c.get("solo_alfa") else "El caso no cita ningún requisito (URS).",
                c["protocolo"])
        if c["n_evid"] == 0 and c["resultado"] != R_NA:
            ejecutado = c["resultado"] not in (R_PEND, R_CURSO)
            add("Caso sin evidencia", "Crítico" if ejecutado else "Menor", c["id"],
                f"Caso con resultado «{c['resultado']}» y ninguna evidencia asociada." if ejecutado else "Todavía sin evidencia (caso pendiente).",
                c["protocolo"])
        if c["resultado"] == R_CURSO:
            add("Ejecución sin finalizar", "Mayor", c["id"],
                "La prueba tiene datos guardados pero no está finalizada (reabierta o guardada automáticamente): no cuenta como ejecutada.", c["protocolo"])
        if c["resultado"] == R_NO and not c["desvios"]:
            add("Caso no conforme sin desvío", "Crítico", c["id"], "El caso no pasó y ningún desvío (NCR) lo cita.", c["protocolo"])
        if c.get("n_evid_faltan"):
            add("Evidencia referenciada que falta en el almacén", "Crítico", c["id"],
                f"{c['n_evid_faltan']} evidencia(s) que la prueba referencia no están guardadas en el servidor.", c["protocolo"])
        if not cov:
            for u in c["urs"]:
                if u not in req_ids:
                    add("Referencia a un requisito inexistente", "Crítico", c["id"], f"Cita {u}, que no existe en el URS.", c["protocolo"])
            if c["ra"] and c["ra"] not in ra_ids:
                add("Referencia a un riesgo inexistente", "Crítico", c["id"], f"Cita {c['ra']}, que no existe en el RA.", c["protocolo"])
    for e in evidencias:
        if not e["caso"]:
            add("Evidencia sin caso asociado", "Menor", e["id"], "Está guardada en el servidor pero ninguna prueba la referencia.")
    if isinstance(pack, dict):
        for er in pack.get("referenceErrors") or []:
            if isinstance(er, dict):
                add("Referencia a un ID inexistente", "Crítico", er.get("tcId") or er.get("raId") or "", er.get("issue") or "", "", "Motor de coherencia")
        for g in pack.get("sequenceGaps") or []:
            if isinstance(g, dict):
                add("Saltos o duplicados en la numeración", "Crítico", g.get("prefix") or "", g.get("detail") or "", "", "Motor de coherencia")
        for b in pack.get("blockingIssues") or []:
            if isinstance(b, dict):
                tipo = {"id_duplicado": "ID duplicado", "id_mal_formado": "ID mal formado"}.get(b.get("tipo"), "Problema de coherencia")
                sug = f" Sugerencia: {b['sugerencia']}." if b.get("sugerencia") else ""
                add(tipo, "Crítico", b.get("valor") or b.get("id") or "",
                    (texto(b.get("detalle") or b.get("issue") or b.get("tipo")) + sug).strip(), b.get("documento") or "", "Motor de coherencia")
    orden = {"Crítico": 0, "Mayor": 1, "Menor": 2}
    h.sort(key=lambda x: (orden.get(x["severidad"], 3), x["tipo"], x["elemento"]))


def _kpis(m):
    reqs, riesgos, casos, evidencias, desvios, huecos = m.requisitos, m.riesgos, m.casos, m.evidencias, m.desvios, m.huecos
    n = len(casos)
    ejec = [c for c in casos if c["resultado"] not in (R_PEND, R_CURSO)]
    conf = [c for c in ejec if c["resultado"] in (R_CONFORME, R_OBS)]
    m.kpis = {
        "requisitos": len(reqs), "requisitos_alcance": sum(1 for q in reqs if not q["fuera_alcance"]),
        "riesgos": len(riesgos), "riesgos_altos": sum(1 for r in riesgos if r["nivel"] == "ALTO"),
        "casos": n, "ejecutados": len(ejec), "conformes": len(conf),
        "no_conformes": sum(1 for c in casos if c["resultado"] == R_NO),
        "pendientes": sum(1 for c in casos if c["resultado"] == R_PEND),
        "en_curso": sum(1 for c in casos if c["resultado"] == R_CURSO),
        "pct_ejecutado": (len(ejec) / n) if n else None,
        "pct_conforme": (len(conf) / len(ejec)) if ejec else None,
        "evidencias": sum(1 for e in evidencias if e["almacen"]),
        "evidencias_faltan": sum(1 for e in evidencias if e["caso"] and not e["almacen"]), "casos_sin_evidencia": sum(1 for c in casos if c["n_evid"] == 0),
        "desvios": len(desvios), "desvios_abiertos": sum(1 for d in desvios if d["estado"] == "Abierto"),
        "desvios_cerrados": sum(1 for d in desvios if d["estado"] == "Cerrado"),
        "sin_cobertura": sum(1 for x in huecos if x["tipo"] == "Requisito sin ningún caso de prueba"),
        "huecos": len(huecos), "huecos_criticos": sum(1 for x in huecos if x["severidad"] == "Crítico"),
    }
    g = m.graficos
    cob = {c: [0, 0] for c in list(CRITICIDADES) + [SIN_DATO]}
    for q in reqs:
        if q["fuera_alcance"]:
            continue
        cob[q["criticidad"] if q["criticidad"] in cob else SIN_DATO][0 if q["cubierto"] else 1] += 1
    g["cobertura"] = [(c, a, b) for c, (a, b) in cob.items() if a or b]
    por_fase = []
    for f in FASES:
        cs = [c for c in casos if c["fase"] == f]
        if cs:
            por_fase.append((f, sum(1 for c in cs if c["resultado"] == R_CONFORME), sum(1 for c in cs if c["resultado"] == R_OBS),
                             sum(1 for c in cs if c["resultado"] == R_NO),
                             sum(1 for c in cs if c["resultado"] in (R_PEND, R_OTRO)), sum(1 for c in cs if c["resultado"] == R_NA),
                             sum(1 for c in cs if c["resultado"] == R_CURSO)))
    g["resultado_fase"] = por_fase
    if any(r["rr"] is not None and r["nivel_res"] != SIN_DATO for r in riesgos):
        g["riesgos"] = [(nv, sum(1 for r in riesgos if r["nivel"] == nv), sum(1 for r in riesgos if r["nivel_res"] == nv)) for nv in NIVELES]
        sin_rr = sum(1 for r in riesgos if r["rr"] is None or r["nivel_res"] == SIN_DATO)
        if sin_rr:                                  # sin RR no es «mitigado»: va en su propia categoria
            g["riesgos"].append((SIN_DATO, sum(1 for r in riesgos if r["nivel"] == SIN_DATO), sin_rr))
    else:
        g["riesgos"] = []
    g["desvios"] = [(e, sum(1 for d in desvios if d["estado"] == e)) for e in ("Abierto", "Cerrado", "Aceptado como limitación")
                    if any(d["estado"] == e for d in desvios)]
    cub = [("0", lambda x: x == 0), ("1", lambda x: x == 1), ("2", lambda x: x == 2), ("3 a 4", lambda x: 3 <= x <= 4), ("5 o más", lambda x: x >= 5)]
    g["evid_por_caso"] = [(t, sum(1 for c in casos if f(c["n_evid"]))) for t, f in cub] if casos else []
    dias = {}
    for c in ejec:
        d = _fecha_dia(c.get("epoch")) if c.get("epoch") else ""
        if d:
            dias[d] = dias.get(d, 0) + 1
    acum, serie = 0, []
    for d in sorted(dias, key=lambda s: (s[6:10], s[3:5], s[0:2])):
        acum += dias[d]
        serie.append((d, dias[d], acum))
    g["avance"] = serie if len(serie) >= 2 else []


def armar_modelo(entrada):
    """Arma el modelo completo. Nunca lanza por datos raros del proyecto."""
    m = Modelo()
    entrada = entrada if isinstance(entrada, dict) else {}
    proy = entrada.get("proyecto") if isinstance(entrada.get("proyecto"), dict) else {}
    ahora = entrada.get("ahora")
    m.meta = {"proyecto_id": texto(proy.get("id"), 80), "codigo": texto(proy.get("codigo"), 60),
              "nombre": texto(proy.get("nombre"), 200) or SIN_DATO, "sistema": texto(proy.get("sistema"), 200) or SIN_DATO,
              "tipo": texto(proy.get("tipo"), 100), "gamp": texto(proy.get("gamp"), 60),
              "cliente": texto(proy.get("cliente"), 200) or SIN_DATO, "estado": texto(proy.get("estado"), 60),
              "marca_blanca": bool(proy.get("marca_blanca")), "marca_blanca_nombre": texto(proy.get("marca_blanca_nombre"), 80),
              "emisor": texto(entrada.get("emisor"), 120) or SIN_DATO, "emitido": fecha_hora(ahora) or SIN_DATO, "ahora": ahora}
    try:
        mo = motor.cargar()
    except Exception as exc:
        m.obs("Motor de lectura no disponible", "Armado",
              f"No se pudo cargar el lector de documentos ({type(exc).__name__}): el libro sale sin datos de documentos.")
        mo = None
    reqs, frs, riesgos, casos, evidencias, desvios = [], [], [], [], [], []
    if mo is None:
        m.preliminar, m.motivo_preliminar = True, "No se pudo leer ningún documento."
    else:
        docs = _docs_por_tipo(entrada, m)
        m.documentos = _documentos(entrada, docs)
        m.preliminar, m.motivo_preliminar = _preliminar(m.documentos, entrada)
        for t in ("URS", "RA", "POQ"):
            if t not in docs:
                m.obs("Documento faltante", t, f"El proyecto no tiene un documento {t}: lo que depende de él queda en «{SIN_DATO}».")
        reqs = _leer_requisitos(mo, docs, m)
        frs = _leer_frs(mo, docs, m)
        riesgos = _leer_riesgos(mo, docs, m)
        casos = _leer_casos(mo, docs, m)
        _vincular_pruebas(mo, entrada, casos, m)
        _resolver_resultados(casos)
        evidencias = _asociar_evidencias(entrada, casos)
        desvios = _leer_desvios(mo, docs, m)
    pack = entrada.get("pack") if isinstance(entrada.get("pack"), dict) else None
    fuera = set((pack.get("validReferenceIds") or {}).get("outOfScopeUrsIds") or []) if pack else set()
    ras = _por_id(riesgos)
    for c in casos:
        n = ras.get(c["ra"], {}).get("nivel") if c["ra"] else None
        if not n or n == SIN_DATO:
            n = mo.riesgo.nivel_de_texto(c["nivel_texto"]) if mo is not None else None
        c["criticidad"] = n or SIN_DATO
    _armar_trazabilidad(reqs, frs, riesgos, casos, desvios, fuera)
    por_caso = _por_id(casos)
    for d in desvios:
        d["urs"] = sorted({u for tc in d["casos"] for u in por_caso.get(tc, {}).get("urs", [])})
        d["ra"] = sorted({por_caso[tc]["ra"] for tc in d["casos"] if tc in por_caso and por_caso[tc]["ra"]})
        for tc in d["casos"]:
            if tc not in por_caso:
                m.obs("Desvío cita un caso inexistente", d["id"], f"{tc} no figura en ningún protocolo ni entre las pruebas de Alfa.")
    for e in evidencias:
        c = por_caso.get(e["caso"])
        e["urs"] = c["urs"] if c else []
        e["ra"] = c["ra"] if c else ""
    m.requisitos, m.frs, m.riesgos, m.casos, m.evidencias, m.desvios = reqs, frs, riesgos, casos, evidencias, desvios
    _huecos(m, reqs, riesgos, casos, evidencias, pack, fuera)
    _kpis(m)
    if not reqs and not casos:
        m.obs("Proyecto sin datos de trazabilidad", "Armado", "No hay requisitos ni casos de prueba: el libro sale con las hojas vacías.")
    if m._obs_omitidas:
        m.observaciones.append({"tipo": "Observaciones omitidas", "donde": "Armado",
                                "detalle": f"Hay {m._obs_omitidas} observaciones más que no se listan (tope de {MAX_OBS})."})
    return m
