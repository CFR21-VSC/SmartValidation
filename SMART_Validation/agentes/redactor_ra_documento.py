"""Redactor del RA, T9: armado del documento por codigo. Funcion pura sobre lo aceptado por la persona.

El modelo solo aporto el peligro, el control y la mitigacion de cada riesgo; aca el codigo numera `RA-NNN` desde el inventario del pack (de a
uno, sin saltos ni choques), calcula el nivel y el residual con `redactor_ra_calculo` (una mitigacion que la persona no acepto no baja nada y
no se escribe), arma las filas que leen el renderer (templates/ra.js), el validador y el motor, y calcula los totales y la conclusion. La tabla
de exclusiones lleva el numero de fila en la primera celda (nunca el id del URS: el RA no define ids URS) y solo las exclusiones con motivo
escrito: un marcador sin editar no es una exclusion. El documento no lleva ninguna leyenda sobre IA ni sobre revision humana. Los errores
llevan un codigo cerrado y nunca repiten texto de los riesgos.
"""
import copy
import re

from . import nombres_documentos
from . import redactor_base_autoverificar as ab, redactor_frs_documento as fdoc, redactor_frs_urs as fu_urs, redactor_ra_calculo as ca
from . import numeracion_secciones, redactor_ra_citas as citas, redactor_ra_infra as infra, redactor_ra_modelo as rm, redactor_ra_tandas as tr
from .redactor_urs_documento import _lista_texto

RAZONES = ("modo_no_soportado", "sin_items", "item_invalido")
SEPARADOR_URS = " | "
TITULO_FMEA = "MATRIZ DE RIESGOS FMEA"
TITULO_EXCLUSIONES = "REQUISITOS SIN RIESGO FUNCIONAL"
TITULO_RESUMEN = "RESUMEN DE RESULTADOS"
TITULO_ACEPTACION = "ACEPTACIÓN FORMAL DEL RIESGO RESIDUAL"
TITULO_SIN_RIESGO = "REQUERIMIENTOS SIN RIESGO ASOCIADO"
TITULO_ESCALAS = "RESUMEN POR ESCALA"
NOTA_ESCALAS = ("Este resumen usa dos escalas distintas y sus recuentos no tienen por qué coincidir. El índice de riesgo (inicial RI = S × P × D, "
                "residual RR y esperado con la mitigación propuesta) se clasifica en ALTO, MEDIO y BAJO: lo usan las columnas RI y RR de esta tabla, la conclusión y la aceptación. La "
                "prioridad GAMP (severidad y probabilidad dan la clase de riesgo; la clase y la detectabilidad dan la prioridad) se expresa en "
                "alta, media y baja: es la que figura en cada fila de la matriz.")
_EXCLUSION = {"sin_exclusion": "Sin exclusión registrada", "exclusion_sin_motivo": "Exclusión sin motivo escrito"}
TEXTO_INFRAESTRUCTURA = "Riesgos de infraestructura: se evalúan en el IRA."
NOTA_SEVERIDAD = "LA SEVERIDAD NO PUEDE DISMINUIRSE CON MITIGACIÓN, YA QUE ES INHERENTE AL PELIGRO ASOCIADO Y NO ES POSIBLE DE MITIGAR."
MARCO_NORMATIVO = "ANMAT 4159/2023 Anexo 6 | 21 CFR Part 11 | EU GMP Annex 11 | GAMP 5"
RR_ACEPTABLE = 8
CRITERIO = (f"Criterio de aceptación del riesgo residual, según la tabla de niveles: un riesgo BAJO (RR ≤ {RR_ACEPTABLE}) se acepta; un riesgo MEDIO se "
            "acepta cuando su mitigación se verifica con un caso de prueba dedicado en la calificación operacional (OQ); un riesgo ALTO no se acepta: "
            "requiere un control existente documentado o rediseñar. Un riesgo que hoy queda en MEDIO o ALTO y cuyo nivel esperado con la mitigación "
            "es BAJO o MEDIO se acepta solo al verificarla.")
GRUPOS = ("aceptado", "al_verificar", "falta_mitigacion", "no_aceptado")
_FRASE_GRUPO = {          # (con 1 riesgo, con varios)
    "aceptado": ("se acepta con RR BAJO", "se aceptan con RR BAJO"),
    "al_verificar": ("se acepta cuando su mitigación se verifique con un caso de prueba dedicado en la OQ",
                     "se aceptan cuando su mitigación se verifique con un caso de prueba dedicado en la OQ"),
    "falta_mitigacion": ("queda con RR MEDIO sin mitigación registrada y todavía no se acepta",
                         "quedan con RR MEDIO sin mitigación registrada y todavía no se aceptan"),
    "no_aceptado": ("no se acepta, porque sigue en ALTO con lo registrado en este documento, y requiere un control existente documentado o rediseñar",
                    "no se aceptan, porque siguen en ALTO con lo registrado en este documento, y requieren un control existente documentado o "
                    "rediseñar")}
_MESES = fdoc._MESES
_CLAVES_PAQUETE = fdoc._CLAVES_PAQUETE
_SEC = "\x00SEC"     # marca del numero de la seccion de la matriz; _numerar_subtitulos la reemplaza por la posicion real (misma regla que el renderer)
_RE_NUM_ID = re.compile(r"RA-(\d{3,4})", re.ASCII)
_RANGOS = {"S": (1, 5), "P": (1, 3), "D": (1, 3), "Pres": (1, 3), "Dres": (1, 3)}
_ESCALA_S = (("Muy baja", "Sin impacto en la calidad del producto, la seguridad del paciente ni la integridad de datos GxP."),
             ("Baja", "Impacto indirecto en el proceso GxP; el resultado auditable queda comprometido parcialmente."),
             ("Media", "Impacto directo en la validez del reporte, la integridad de datos o una categorización incorrecta, corregible antes de afectar al producto."),
             ("Alta", "Impacto directo en la calidad del producto o en registros GxP críticos: datos alterados o perdidos pero recuperables, o una decisión "
                      "de calidad basada en un resultado incorrecto."),
             ("Muy alta", "Impacto directo en la seguridad del paciente, o pérdida o alteración no recuperable de datos GxP críticos."))
_ESCALA_P = (("Baja", "El fallo es improbable bajo uso normal."), ("Media", "El fallo puede ocurrir ocasionalmente."),
             ("Alta", "El fallo es probable o ha ocurrido en sistemas similares."))
_ESCALA_D = (("Alta detección", "El fallo es obvio e inmediatamente visible para el usuario."),
             ("Media detección", "El fallo puede pasar desapercibido en algunos casos."),
             ("Baja detección", "El fallo puede no detectarse hasta impactar un proceso GxP downstream."))
_ACCION_NIVEL = {"BAJO": "Aceptable. Monitoreo estándar.", "MEDIO": "Mitigación obligatoria. TC dedicado en OQ.",
                 "ALTO": "Requiere control compensatorio documentado."}


class ErrorDocumento(ValueError):
    """`razon` es un codigo cerrado; el mensaje nunca repite texto de los riesgos ni de las fuentes."""

    def __init__(self, razon: str):
        super().__init__(razon)
        self.razon = razon


# ── Validacion de la entrada ─────────────────────────────────────────────────

def _entero(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _validar(items: list, urs: dict) -> None:
    en_alcance = fu_urs.por_id(urs)
    vistos = set()
    for i in items:
        if (not isinstance(i, dict) or not isinstance(i.get("id"), str) or i["id"] in vistos or i.get("clase") not in rm.CLASES
                or not isinstance(i.get("grupo"), str) or not isinstance(i.get("texto"), str) or not i["texto"].strip()
                or not isinstance(i.get("origenes"), list) or not rm.campos_ok(i.get("campos"))
                or not isinstance(i.get("confirmado") if i.get("confirmado") is not None else {}, dict)
                or any(u not in en_alcance for u in i["campos"]["urs"])):
            raise ErrorDocumento("item_invalido")
        vistos.add(i["id"])
        if i["clase"] == "riesgo":
            v = ca.valores(i)
            if any(not _entero(v[k]) or not _RANGOS[k][0] <= v[k] <= _RANGOS[k][1] for k in _RANGOS):
                raise ErrorDocumento("item_invalido")


# ── Numeracion ───────────────────────────────────────────────────────────────

def _numero(inventario) -> int:
    siguiente = ((inventario or {}).get("RA") or {}).get("nextId") if isinstance(inventario, dict) else None
    m = _RE_NUM_ID.fullmatch(siguiente if isinstance(siguiente, str) else "")
    if m is None:
        raise ErrorDocumento("item_invalido")
    return int(m.group(1))


def _orden(items: list, urs=None) -> list:
    """Por grupo (en el orden del URS; un grupo que el URS no conoce, despues y por aparicion) y, dentro, por tanda y orden. Las tandas de
    repesca (R..) quedan con su grupo, despues de las de la pasada original."""
    pos = {id(it): k for k, it in enumerate(items)}

    def clave(it):
        t = it.get("tanda")
        return (str(t).startswith("R"), fdoc._clave_tanda(t), it.get("orden") if _entero(it.get("orden")) else 0, pos[id(it)])
    rango = dict(fdoc._rango_de_grupos(urs)) if isinstance(urs, dict) else {}
    for it in sorted(items, key=clave):
        rango.setdefault(it["grupo"], len(rango))
    return sorted(items, key=lambda it: (rango[it["grupo"]],) + clave(it))


def numerar(items: list, inventario: dict, *, urs=None, ocupados=()) -> dict:
    """{item_id: «RA-0NN»} de los riesgos vivos, desde nextId de a 1 y sin chocar con `existing` ni con `ocupados`. Las exclusiones no llevan id."""
    ocupados = set(ocupados or ()) | set(((inventario or {}).get("RA") or {}).get("existing") or [])
    n = _numero(inventario)
    ids = {}
    for it in _orden([i for i in items if i.get("clase") == "riesgo" and i.get("estado") != "descartado"], urs):
        while f"RA-{n:03d}" in ocupados:
            n += 1
        ids[it["id"]] = f"RA-{n:03d}"
        ocupados.add(ids[it["id"]])
        n += 1
    return ids


# ── Filas ────────────────────────────────────────────────────────────────────

def _fuente(item: dict, paquete: dict) -> str:
    """«MAN-X-001 v1 §4.2 pág. 3 | FRS-001»: la columna de fuentes de siempre y los FRS citados; solo origenes que existen."""
    from . import redactor_perfil_frs as perfil          # el perfil importa el armador del FRS: import local, como en el FRS
    vivos = [o for o in ca.ctl.origenes_de(item) if isinstance(o, dict) and ca._existe(o, paquete)]
    columna = perfil.columna_fuente([o for o in vivos if o["tipo"] != "frs"], paquete)
    partes = ([columna] if columna else []) + [o["ref"] for o in vivos if o["tipo"] == "frs" and o["ref"] not in (columna or "")]
    return " | ".join(partes)


def columna_origen(citas, paquete: dict) -> str:
    """De donde sale el peligro: «MAN-X-001 v1 §4.2 pág. 3 | FRS-001 | URS-001 | GAP-001». Solo citas que existen."""
    from . import redactor_perfil_frs as perfil          # import local, como en `_fuente`
    vivas = [o for o in citas or [] if ca.ctl.cita_existe(o, paquete)]
    columna = perfil.columna_fuente([o for o in vivas if o["tipo"] in ("manual", "mapa", "ficha")], paquete)
    partes = ([columna] if columna else []) + [o["ref"] for t in ("frs", "urs", "gap") for o in vivas if o["tipo"] == t]
    return " | ".join(dict.fromkeys(partes))


def _control(item: dict, paquete: dict) -> str:
    """El control existente solo se escribe si esta citado (texto y una fuente que existe); con su fuente al final."""
    if not ca.control_citado(item, paquete):
        return ""
    fuente = _fuente(item, paquete)
    return ca._vigente(item, "control") + (f" (fuente: {fuente})" if fuente else "")


def _fila(item: dict, ident: str, paquete: dict, urs: dict) -> dict:
    v, c = ca.valores(item), ca.calcular(item, paquete)
    fila = {"id": ident, "urs": SEPARADOR_URS.join(fdoc._ordenar_urs(item["campos"]["urs"], urs)), "peligro": item["texto"].strip(),
            "S": v["S"], "P": v["P"], "D": v["D"], "control": _control(item, paquete), "RR": c["RR"], "Pres": c["Pres"], "Dres": c["Dres"]}
    for clave, valor in (("prioridad", c["prioridad"]), ("prioridadResidual", c["prioridad_residual"])):
        if valor:
            fila[clave] = valor
    if ca.mitigacion_aceptada(item):
        fila["mitigacion"] = ca._vigente(item, "mitigacion")
        if (c["Pres"], c["Dres"]) == (v["P"], v["D"]):       # no baja el residual: el documento la rotula como pendiente de implementar
            fila["mitigacionPendiente"] = True
            fila.update(ca.esperado(item, paquete))
    origen = columna_origen(item["campos"].get("origen_peligro"), paquete)
    if origen:
        fila["origen"] = origen
    return fila


def _letra(n: int) -> str:
    return chr(ord("A") + n) if n < 26 else str(n + 1)


def _modulos(riesgos: list, ids: dict) -> list:
    """[(grupo, [items])] en el orden de los ids (los grupos son contiguos por construccion)."""
    por_grupo = {}
    for it in sorted(riesgos, key=lambda i: ids[i["id"]]):
        por_grupo.setdefault(it["grupo"].strip() or "Otras funciones", []).append(it)
    return list(por_grupo.items())


def _filas_fmea(modulos: list, ids: dict, paquete: dict, urs: dict) -> list:
    filas = []
    for k, (grupo, items) in enumerate(modulos):
        cubiertos = fdoc._ordenar_urs([u for it in items for u in it["campos"]["urs"]], urs)
        filas.append({"subheader": f"{_SEC}.{k + 1} {grupo} ({fdoc._rangos_urs(cubiertos)})"})
        filas += [_fila(it, ids[it["id"]], paquete, urs) for it in items]
    return filas


def _exclusiones(items: list, urs: dict) -> list:
    """Las exclusiones vivas con motivo escrito, con el numero de fila en la primera celda; un marcador sin editar no entra."""
    escritas = [i for i in items if i["clase"] == "exclusion" and i.get("estado") != "descartado" and tr._exclusion_escrita(i)]
    return [[str(n), SEPARADOR_URS.join(fdoc._ordenar_urs(i["campos"]["urs"], urs)), " ".join(i["texto"].split())] for n, i in enumerate(escritas, 1)]


def _al_ira(paquete: dict, riesgos: list, exclusiones: list, urs: dict) -> list:
    """La fila de exclusion, con motivo fijo, de los requisitos que el FRS mando a infraestructura: se evaluan en el IRA."""
    ya = {u for i in riesgos for u in i["campos"]["urs"]} | {u for _n, texto, _m in exclusiones for u in texto.split(SEPARADOR_URS)}
    fuera = [u for u in paquete.get("urs_al_ira") or [] if u not in ya]
    if not fuera:
        return []
    return [[str(len(exclusiones) + 1), SEPARADOR_URS.join(fdoc._ordenar_urs(fuera, urs)), infra.MOTIVO_AL_IRA]]


# ── Secciones ────────────────────────────────────────────────────────────────

def _numerar_subtitulos(secs: list) -> None:
    """Los subencabezados de grupo de la matriz FMEA salen «N.M grupo» con el N real de la seccion que los contiene."""
    for sec, n in numeracion_secciones.secciones_numeradas(secs, "RA"):
        if isinstance(sec, dict):
            for f in sec.get("filas") or []:
                if isinstance(f, dict) and isinstance(f.get("subheader"), str):
                    f["subheader"] = f["subheader"].replace(_SEC, str(n) if n is not None else "")


def _escalas() -> dict:
    niveles = [{"rango": f"{lo}-{hi}", "nivel": nombre, "accion": _ACCION_NIVEL[nombre]} for nombre, lo, hi in ab.riesgo().ESCALAS["v2"]["niveles"]]
    return {"tipo": "escalas-fmea",
            "escalaS": [{"valor": n, "nivel": a, "descripcion": b} for n, (a, b) in enumerate(_ESCALA_S, 1)],
            "escalaP": [{"valor": n, "nivel": a, "descripcion": b} for n, (a, b) in enumerate(_ESCALA_P, 1)],
            "escalaD": [{"valor": n, "nivel": a, "descripcion": b} for n, (a, b) in enumerate(_ESCALA_D, 1)],
            "niveles": niveles,
            "nota": "Un riesgo con S = 5 nunca queda en BAJO (como mínimo MEDIO). Objetivo de mitigación: todos los riesgos con RI ALTO (≥20) deberán "
                    "reducirse a RR MEDIO o BAJO. La SEVERIDAD nunca se reduce con mitigación: es propiedad inherente del peligro."}


def _centro(texto, negrita=False, relleno=None) -> dict:
    celda = {"text": str(texto), "alignment": "center"}
    if negrita:
        celda["bold"] = True
    if relleno:
        celda["fillColor"] = relleno
    return celda


def _resumen(modulos: list, calculos: dict) -> list:
    filas, total = [], [0, 0, 0, 0]
    for k, (grupo, items) in enumerate(modulos):
        cuenta = [len(items), sum(1 for i in items if calculos[i["id"]]["nivel"] == "ALTO"), sum(1 for i in items if calculos[i["id"]]["nivel"] == "MEDIO"),
                  sum(1 for i in items if calculos[i["id"]]["nivel_residual"] == "ALTO")]
        total = [a + b for a, b in zip(total, cuenta)]
        filas.append([f"{_letra(k)} — {grupo}"] + [_centro(c) for c in cuenta])
    filas.append([{"text": "TOTAL", "bold": True, "fillColor": "#EAF1F8"}] + [_centro(c, True, "#EAF1F8") for c in total])
    return filas


def _sin_riesgo(items: list, exclusiones: list, urs: dict) -> list:
    """Los URS en alcance que ningun riesgo traza, con su criticidad y el codigo de su exclusion (`fila`: la de la tabla de exclusiones)."""
    con = {u for i in items if i["clase"] == "riesgo" for u in i["campos"]["urs"]}
    fila_de = {}
    for numero, texto_urs, _motivo in exclusiones:
        for u in texto_urs.split(SEPARADOR_URS):
            fila_de.setdefault(u, int(numero))
    pendientes = {u for i in items if i["clase"] == "exclusion" for u in i["campos"]["urs"]}
    return [{"urs": r["id"], "criticidad": r.get("criticidad") or "",
             "exclusion": "exclusion_con_motivo" if r["id"] in fila_de else "exclusion_sin_motivo" if r["id"] in pendientes else "sin_exclusion",
             "fila": fila_de.get(r["id"])}
            for r in urs.get("requisitos") or [] if r["id"] not in con]


def _tabla_sin_riesgo(sin_riesgo: list) -> dict:
    filas = [[str(n), x["urs"], x["criticidad"] or "—",
              f"Con motivo escrito en «{TITULO_EXCLUSIONES}»" if x["fila"] else _EXCLUSION[x["exclusion"]]]
             for n, x in enumerate(sin_riesgo, 1)]
    return {"tipo": "tabla", "titulo": TITULO_SIN_RIESGO, "columnas": ["N.º", "URS", "Criticidad", "Exclusión registrada"],
            "widths": [35, 80, 70, 270],
            "intro": "Requisitos de usuario en alcance que ningún riesgo de la matriz traza, con la criticidad heredada del URS y la exclusión "
                     "registrada de cada uno.",
            "filas": filas or [["—", "Ninguno", "—", "—"]]}


def _resumen_escalas(calculos: dict, esperados: dict) -> list:
    """`esperados`: {item_id: nivel}; sin cuenta esperada vale el residual."""
    filas = []
    calculos = {k: {**c, "nivel_esperado": esperados.get(k) or c["nivel_residual"]} for k, c in calculos.items()}
    for rotulo, clave, niveles in (("Índice de riesgo inicial (RI)", "nivel", ("ALTO", "MEDIO", "BAJO")),
                                   ("Índice de riesgo residual (RR)", "nivel_residual", ("ALTO", "MEDIO", "BAJO")),
                                   ("Índice de riesgo esperado con la mitigación propuesta", "nivel_esperado", ("ALTO", "MEDIO", "BAJO")),
                                   ("Prioridad GAMP inicial", "prioridad", ("alta", "media", "baja")),
                                   ("Prioridad GAMP residual", "prioridad_residual", ("alta", "media", "baja"))):
        valores = [c[clave] for c in calculos.values()]
        cuentas = [valores.count(n) for n in niveles]
        filas.append([rotulo] + [_centro(c) for c in cuentas + [sum(cuentas)]])
    return filas


def _listar(ids: list) -> str:
    return _lista_texto(ids[:20]) + (f" y {len(ids) - 20} más" if len(ids) > 20 else "")


def _grupo(residual: str, con_mitigacion: bool, esperado: str) -> str:
    """El grupo de aceptacion de un riesgo (`GRUPOS`). `esperado`: el nivel con la mitigacion, o el residual si no hay cuenta."""
    if residual == "BAJO":
        return "aceptado"
    if con_mitigacion:
        return "no_aceptado" if esperado == "ALTO" else "al_verificar"
    return "falta_mitigacion" if residual == "MEDIO" else "no_aceptado"


def _frases_de_grupos(n: int, grupos: dict) -> list:
    """Una frase por grupo con riesgos: cuantos son y cuales."""
    return [f"{len(grupos[g])} de los {n} riesgos {_FRASE_GRUPO[g][len(grupos[g]) > 1]}: {_listar(grupos[g])}." for g in GRUPOS if grupos[g]]


def _todos_bajo(n: int, grupos: dict) -> bool:
    return len(grupos["aceptado"]) == n


def _conclusion(n: int, ri_alto: int, grupos: dict) -> list:
    p1 = ("Ningún riesgo presenta RI ALTO antes de los controles." if not ri_alto
          else f"{ri_alto} de los {n} riesgos {'presenta' if ri_alto == 1 else 'presentan'} RI ALTO antes de los controles.")
    if _todos_bajo(n, grupos):
        return [p1, "Todos los riesgos tienen RR BAJO tras los controles citados y las mitigaciones aceptadas."]
    return [p1] + _frases_de_grupos(n, grupos)


def _aceptacion(n: int, grupos: dict, exclusiones: int) -> dict:
    if _todos_bajo(n, grupos):
        conclusion = (f"En base al análisis realizado, el riesgo residual de los {n} peligros identificados es BAJO (RR ≤ {RR_ACEPTABLE}) tras los controles "
                      "citados y las mitigaciones aceptadas. Se concluye que:")
        items = [f"Ningún riesgo identificado supera RR = {RR_ACEPTABLE} (BAJO) tras mitigación."]
    else:
        conclusion = f"{CRITERIO} Con ese criterio, sobre los {n} peligros identificados se concluye que:"
        items = _frases_de_grupos(n, grupos)
    items.append(f"Los {n} riesgos identificados se trazan a casos de prueba de la calificación según su nivel.")
    if exclusiones:
        items.append(f"{exclusiones} requisito(s) sin riesgo funcional tienen su motivo escrito en este documento.")
    return {"tipo": "aceptacion-riesgo-residual", "titulo": TITULO_ACEPTACION, "conclusion": conclusion, "items": items, "firmas": [],
            "rolesPlaceholder": ["Process Owner", "Gerente QA"]}


def _documentos_citados(riesgos: list, paquete: dict) -> list:
    refs, docs = set(), set()
    for i in riesgos:
        refs |= {o["ref"] for o in ca.ctl.origenes_de(i) if o.get("tipo") == "manual"}
        h = rm.origenes_heredados(i, paquete)
        refs |= {o["ref"] for o in h["refs"] if o["tipo"] == "manual"}
        docs |= set(h["documentos"])
    return [d for d in paquete.get("documentos") or [] if d.get("documento_id") in docs or any(x["ref"] in refs for x in d["items"])]


def _secciones(riesgos: list, ids: dict, paquete: dict, nombre: str, exclusiones: list, calculos: dict, modulos: list, sin_riesgo: list) -> list:
    urs = paquete["urs"]
    codigo_urs = f"{urs['codigo']} v{urs['version']}".strip()
    grupos = [g for g, _ in modulos]
    fuera = urs.get("fuera_de_alcance") or []
    esperados = {i["id"]: ca.esperado(i, paquete).get("nivelEsperado") for i in riesgos}
    grupos_de_aceptacion = {g: [] for g in GRUPOS}
    for i in sorted(riesgos, key=lambda x: ids[x["id"]]):
        residual = calculos[i["id"]]["nivel_residual"]
        grupos_de_aceptacion[_grupo(residual, ca.mitigacion_aceptada(i), esperados[i["id"]] or residual)].append(ids[i["id"]])
    ri_alto = sum(1 for i in riesgos if calculos[i["id"]]["nivel"] == "ALTO")
    excluidos = sum(1 for x in sin_riesgo if x["exclusion"] == "exclusion_con_motivo")       # URS distintos, no filas de la tabla
    incluido = [f"Módulos del sistema: {_lista_texto(grupos)}." if grupos else "Funcionalidad descrita en el URS del sistema.",
                f"{len(riesgos)} modo(s) de falla de las funciones del sistema, evaluados con FMEA y trazados a los requisitos de usuario (URS)."]
    excluido = [TEXTO_INFRAESTRUCTURA]
    if fuera:
        excluido.append(f"{len(fuera)} requisito(s) de usuario fuera del alcance del URS de referencia ({fdoc._rangos_urs(fuera)}).")
    if excluidos:
        excluido.append(f"{excluidos} requisito(s) en alcance sin riesgo funcional, con su motivo en la sección «{TITULO_EXCLUSIONES}».")
    secs = [
        {"tipo": "texto", "titulo": "PROPÓSITO", "bloques": [
            {"texto": f"El presente documento identifica y evalúa los riesgos operativos de {nombre} mediante el análisis de modos de falla y sus efectos "
                      "(FMEA), conforme a ICH Q9 (R1) y GAMP 5. Cada riesgo está vinculado a uno o más requerimientos de usuario (URS) de origen, de modo "
                      "que la trazabilidad es bidireccional."},
            {"texto": "Los controles que se citan son los del sistema, descritos en los documentos fuente del proyecto, o las mitigaciones aceptadas en este "
                      "documento. Un control que ninguna fuente respalda no reduce el riesgo."}]},
        {"tipo": "lista-incluido-excluido", "titulo": "ALCANCE", "subIncluido": "2.1 Incluido", "incluido": incluido,
         "subExcluido": "2.2 Excluido", "excluido": excluido},
        {"tipo": "texto", "titulo": "METODOLOGÍA FMEA", "bloques": [
            {"texto": "Para cada función se identifican los modos de falla, se evalúan la severidad (S), la probabilidad (P) y la detectabilidad (D) iniciales, sin "
                      "considerar controles; se citan los controles existentes y las mitigaciones, y se calcula con ellos el riesgo residual (RR). El riesgo "
                      "inicial es RI = S × P × D y el residual RR = S × P residual × D residual."},
            {"texto": "La severidad es inherente al peligro y no se reduce con mitigación. La probabilidad y la detectabilidad residuales solo bajan con un "
                      "control existente citado en las fuentes o con una mitigación aceptada."},
            {"texto": "Para una mitigación propuesta que todavía no baja el residual se calcula además el riesgo esperado una vez implementada y verificada: "
                      "una mitigación preventiva baja un paso la probabilidad y una detectiva o de aviso automático mejora la detectabilidad, como máximo hasta media detección."}]},
        {"tipo": "subseccion", "titulo": "3.1 Escalas de puntuación"},
        _escalas(),
        {"tipo": "tabla-fmea", "titulo": TITULO_FMEA,
         "intro": "Cada riesgo está mapeado a su URS de origen. Las columnas S, P y D representan severidad, probabilidad y detectabilidad en estado inicial (sin controles). "
                  "RR es el riesgo residual tras los controles citados y las mitigaciones aceptadas; la línea «P res. · D res.» bajo el RR muestra la "
                  "probabilidad y la detectabilidad residuales. Bajo una mitigación propuesta que todavía no baja el residual, la línea «RR esperado con la "
                  "mitigación» muestra el índice, el nivel, la probabilidad y la detectabilidad esperados al implementarla y verificarla.",
         "filas": _filas_fmea(modulos, ids, paquete, urs), "notaInferior": NOTA_SEVERIDAD}]
    if exclusiones:
        secs.append({"tipo": "tabla", "titulo": TITULO_EXCLUSIONES, "exclusionesRiesgo": True, "columnas": ["N.º", "URS", "Motivo"], "widths": [35, 90, 330],
                     "intro": "Requisitos de usuario en alcance que no generan un riesgo funcional, con el motivo escrito de cada uno.", "filas": exclusiones})
    secs += [
        _tabla_sin_riesgo(sin_riesgo),
        {"tipo": "tabla", "titulo": TITULO_RESUMEN,
         "intro": "La siguiente tabla muestra, por módulo, los riesgos evaluados, los que tienen RI ALTO o MEDIO antes de los controles y los que quedan "
                  "con RR ALTO tras ellos. " + NOTA_ESCALAS,
         "columnas": ["Módulo", "Riesgos evaluados", "RI ALTO (≥20)", "RI MEDIO (9-18)", "RR ALTO"], "widths": [165, 80, 70, 80, 60],
         "filas": _resumen(modulos, calculos)},
        {"tipo": "tabla", "titulo": TITULO_ESCALAS, "columnas": ["Escala", "ALTO / alta", "MEDIO / media", "BAJO / baja", "Total"],
         "widths": [215, 60, 60, 60, 60], "intro": "Los mismos riesgos, contados en cada una de las dos escalas.", "filas": _resumen_escalas(calculos, esperados)},
        {"tipo": "caja-conclusion", "parrafos": _conclusion(len(riesgos), ri_alto, grupos_de_aceptacion)},
        _aceptacion(len(riesgos), grupos_de_aceptacion, excluidos)]
    referencias = [[codigo_urs, "Especificación de Requerimientos de Usuario (URS)"]]
    if (paquete.get("frs") or {}).get("existe"):
        referencias.append(["FRS del paquete de validación", "Especificación de Requerimientos Funcionales"])
    if (paquete.get("hlra") or {}).get("existe"):
        referencias.append(["HLRA del paquete de validación", nombres_documentos.es("HLRA")])
    referencias += [[d["codigo"] + (f" v{d['version']}" if d.get("version") else ""), d.get("titulo") or "Documento fuente del sistema"]
                    for d in _documentos_citados(riesgos, paquete)]
    referencias += [["ICH Q9(R1)", "Quality Risk Management"], ["ISPE GAMP 5 (2.ª edición)", "A Risk-Based Approach to Compliant GxP Computerized Systems"],
                    ["Disposición ANMAT 4159/2023, Anexo 6", "Sistemas informatizados"], ["21 CFR Part 11", "Electronic Records; Electronic Signatures"],
                    ["EU GMP Annex 11", "Computerised Systems"]]
    secs.append({"tipo": "tabla", "titulo": "REFERENCIAS", "columnas": ["Código / Referencia", "Título"], "widths": [180, 275], "filas": referencias})
    _numerar_subtitulos(secs)
    return secs


def armar(items: list, paquete: dict, *, inventario: dict, base=None, meta: dict, confirmaciones=None) -> dict:
    """{"documento", "ids": {item_id: «RA-0NN»}}. `items`: los riesgos y las exclusiones aceptados o editados (canonicos, con id de fila). Sin
    `base`: esta version no agrega a un RA existente. Un item descartado no entra. `confirmaciones` se acepta por simetria con los otros
    redactores: lo confirmado viaja en cada item. No muta ninguna entrada."""
    if base is not None:
        raise ErrorDocumento("modo_no_soportado")
    items = [i for i in copy.deepcopy(list(items or [])) if not (isinstance(i, dict) and i.get("estado") == "descartado")]
    urs = paquete["urs"]
    _validar(items, urs)
    riesgos = [i for i in items if i["clase"] == "riesgo"]
    if not riesgos:
        raise ErrorDocumento("sin_items")
    ids = numerar(riesgos, inventario, urs=urs)
    modulos = _modulos(riesgos, ids)
    calculos = {i["id"]: ca.calcular(i, paquete) for i in riesgos}
    exclusiones = _exclusiones(items, urs)
    exclusiones += _al_ira(paquete, riesgos, exclusiones, urs)
    sin_riesgo = _sin_riesgo(items, exclusiones, urs)
    pkg = {"code": "", "systemName": "", "systemVersion": "", "systemSubtitle": "", "client": "", "qmsLabel": "Sistema de Gestión de Calidad GxP",
           "year": None}
    pkg.update(meta.get("package") or {})
    nombre = pkg.get("systemName") or (paquete.get("sistema") or {}).get("nombre") or "el sistema"
    hay_frs = bool((paquete.get("frs") or {}).get("existe"))
    doc = {
        "schemaVersion": "1.0", "type": "RA", "package": pkg,
        "document": {"code": meta["codigo"], **nombres_documentos.portada("RA"), "version": meta["version"], "issueDate": meta["fecha"], "status": "Borrador",
                     "processOwner": meta["proceso_owner"], "gampCategory": f"GAMP {paquete['gamp']}", "normativeFramework": MARCO_NORMATIVO,
                     "escalaRiesgo": "v2",
                     "extras": {"Documento base (URS)": f"{urs['codigo']} v{urs['version']} — {len(urs.get('requisitos') or [])} requerimientos".strip(),
                                "Metodología": "FMEA — ICH Q9 R1 — GAMP 5 2da Ed.",
                                "Total riesgos evaluados": f"{len(riesgos)} riesgos operativos funcionales"}},
        "controlCambios": [{"version": meta["version"], "fecha": meta["fecha"], "autor": meta["autor"], "descripcion": "Versión inicial."}],
        "matrizAprobaciones": [{"rol": r, "nombre": "", "iniciales": "", "fecha": ""}
                               for r in ("Validador", "Process Owner", "Jefe de Validaciones", "Gerente QA")],
        "trazabilidad": {"recibeDe": ["HLRA", "VP", "URS"] + (["FRS"] if hay_frs else []), "alimentaA": ["IRA", "MTR", "POQ"]},
        "secciones": _secciones(riesgos, ids, paquete, nombre, exclusiones, calculos, modulos, sin_riesgo)}
    doc["ursSinRiesgo"] = sin_riesgo
    if hay_frs:
        doc[citas.CLAVE] = citas.referencia(doc, paquete["frs"]["requisitos"])
    return {"documento": doc, "ids": ids}


def meta_de(documentos, pid, usuario, datos_proyecto, ahora) -> dict:
    """Portada de un RA nuevo, desde el URS guardado (codigo RA-<sufijo>, responsable y datos del paquete) y la ficha del proyecto. Nada del modelo."""
    m = fdoc.meta_de(documentos, pid, usuario, datos_proyecto, ahora)
    m["codigo"] = ("RA-" + m["codigo"][len("FRS-"):])[:80]
    return m
