"""Redactor de FRS: armado del documento por codigo. Funcion pura sobre lo aceptado por la persona.

El modelo solo aporto el texto de cada requisito y los URS que lo originan; aca el codigo hereda el tipo (M/D) y la criticidad de esos URS,
numera `FRS-NNN` y `FRS-IF-NNN` desde el inventario del pack (de a uno, sin saltos ni choques), escribe las filas de 5 celdas que leen el
renderer (templates/frs.js), el validador y el motor, calcula los totales y la cobertura y numera los subencabezados por la posicion real
de cada seccion (numeracion_secciones). Nada se inventa: el protocolo que ninguna fuente dio sale «A definir» y las secciones de
desempeño y de errores se omiten si no hay ninguna fila. Los errores llevan un codigo cerrado y nunca repiten texto de los requisitos.
"""
import copy
import re

from . import codigo_documento, nombres_documentos
from . import numeracion_secciones, redactor_afirmaciones as af, redactor_frs_modelo as mod, redactor_frs_tandas as tn, redactor_frs_urs as fu_urs
from .redactor_urs_documento import (AZUL, CRITICIDAD_COLOR, CRITICIDAD_ROTULO, GRIS, _criticidad_de_celda, _lista_texto, _norm,
                                     _RE_PREFIJO_GRUPO, _txt)

RAZONES = ("inventario_invalido", "item_invalido", "urs_inexistente", "sin_items", "herencia_sin_dato", "modo_no_soportado")
ORDEN_CRITICIDAD = ("MEDIO", "ALTO", "CRITICO")
SEPARADOR_URS = " | "
A_DEFINIR = "A definir"
_RE_NUM_ID = re.compile(r"(FRS(?:-IF)?)-(\d{3,4})", re.ASCII)
_RE_PREFIJO_SISTEMA = re.compile(r"^\s*el\s+sistema\s+(?:implementar[aá]|deber[aá]|debe|permitir[aá])\s+", re.IGNORECASE)


class ErrorDocumento(ValueError):
    """`razon` es un codigo cerrado; el mensaje nunca repite texto de los requisitos ni de las fuentes."""

    def __init__(self, razon: str):
        super().__init__(razon)
        self.razon = razon


# ── Herencia ─────────────────────────────────────────────────────────────────

def heredar(urs_ids: list, urs: dict) -> dict:
    """{"tipo", "criticidad"} del requisito: M si algun URS de origen es M (D solo si todos son D) y la criticidad mas alta."""
    if not isinstance(urs_ids, (list, tuple)) or not urs_ids:
        raise ErrorDocumento("herencia_sin_dato")
    por_id = fu_urs.por_id(urs)
    origen = []
    for i in urs_ids:
        if i not in por_id:
            raise ErrorDocumento("urs_inexistente")
        origen.append(por_id[i])
    return {"tipo": "M" if any(r["tipo"] == "M" for r in origen) else "D",
            "criticidad": max((r["criticidad"] for r in origen), key=ORDEN_CRITICIDAD.index)}


# ── Numeracion ───────────────────────────────────────────────────────────────

def _numero(nextid, prefijo: str) -> int:
    m = _RE_NUM_ID.fullmatch(nextid if isinstance(nextid, str) else "")
    if m is None or m.group(1) != prefijo:
        raise ErrorDocumento("inventario_invalido")
    return int(m.group(2))


def _rango_de_grupos(urs: dict) -> dict:
    """{grupo: posicion} en el orden del URS: primero los grupos funcionales y despues los no funcionales (el orden de las tandas)."""
    rango = {}
    for clase in ("funcional", "no_funcional"):
        for r in urs.get("requisitos") or []:
            if r["clase"] == clase:
                rango.setdefault(r["grupo"] or "", len(rango))
    return rango


def _clave_tanda(t) -> tuple:
    """Las tandas T01..T99, T100..: por largo y despues por texto, para que T100 no quede antes de T11."""
    t = t if isinstance(t, str) else ""
    return (len(t), t)


def _orden_numeracion(items: list, urs: dict) -> list:
    """Funcionales por grupo del URS (y, dentro, por tanda y orden) y despues las interfaces por tanda y orden."""
    rango = _rango_de_grupos(urs)
    pos = {id(it): k for k, it in enumerate(items)}

    def clave(it):
        return (_clave_tanda(it.get("tanda")), it.get("orden") if isinstance(it.get("orden"), int) else 0, pos[id(it)])
    funcionales = sorted((i for i in items if i["clase"] == "funcional"), key=lambda i: (rango.get(i["grupo"], len(rango)),) + clave(i))
    interfaces = sorted((i for i in items if i["clase"] == "interfaz"), key=clave)
    return funcionales + interfaces


def numerar(items: list, urs: dict, inventario: dict, ocupados=()) -> dict:
    """{item_id: «FRS-0NN» | «FRS-IF-0NN»} desde nextId de a 1 en orden estable; nunca un id de `ocupados`. Solo clases funcional e interfaz."""
    ocupados = set(ocupados or ())
    ordenados = _orden_numeracion([i for i in items if i["clase"] in ("funcional", "interfaz")], urs)
    siguiente = {}
    for clase, prefijo in (("funcional", "FRS"), ("interfaz", "FRS-IF")):
        if any(i["clase"] == clase for i in ordenados):
            siguiente[clase] = (prefijo, _numero(((inventario or {}).get(prefijo) or {}).get("nextId"), prefijo))
    ids = {}
    for it in ordenados:
        prefijo, n = siguiente[it["clase"]]
        while f"{prefijo}-{n:03d}" in ocupados:
            n += 1
        ids[it["id"]] = f"{prefijo}-{n:03d}"
        ocupados.add(ids[it["id"]])
        siguiente[it["clase"]] = (prefijo, n + 1)
    return ids


# ── Filas de 5 celdas ────────────────────────────────────────────────────────

def _texto(t: str) -> str:
    """Sin «El sistema implementará/debe…» al inicio y con la primera letra en minuscula (como el URS)."""
    t = _RE_PREFIJO_SISTEMA.sub("", str(t).strip(), count=1).strip()
    primera = re.match(r"[^\W\d_]+", t)
    if primera and len(primera.group(0)) >= 2 and primera.group(0).isupper():
        return t                                  # una sigla inicial (SMS, API, LDAP) no se altera
    return t[:1].lower() + t[1:]


def _celda_id(ident: str) -> dict:
    return {"text": ident, "bold": True, "color": AZUL}


def _celda_urs(urs_ids: list) -> dict:
    return {"text": SEPARADOR_URS.join(urs_ids), "italics": True, "fontSize": 8}


def _celda_crit(crit: str) -> dict:
    return {"text": CRITICIDAD_ROTULO[crit], "bold": True, "alignment": "center", "color": CRITICIDAD_COLOR[crit]}


def fila_requisito(ident: str, urs_ids: list, texto: str, tipo: str, crit: str) -> list:
    return [_celda_id(ident), _celda_urs(urs_ids), _texto(texto),
            {"text": tipo, "bold": True, "alignment": "center", "color": AZUL if tipo == "M" else GRIS}, _celda_crit(crit)]


def fila_interfaz(ident: str, urs_ids: list, texto: str, protocolo: str, crit: str) -> list:
    return [_celda_id(ident), _celda_urs(urs_ids), _texto(texto), {"text": (protocolo or "").strip() or A_DEFINIR, "fontSize": 9}, _celda_crit(crit)]


# ── Cobertura ────────────────────────────────────────────────────────────────

def _vivos(items: list) -> list:
    return [i for i in items if i.get("estado") != "descartado"]


def urs_cubiertos(items: list) -> set:
    """Los URS que cita al menos un requisito con id propio (funcional o de interfaz) que no se descarto. Una fila de desempeño o de
    errores no tiene id y no cuenta como cobertura."""
    return {u for i in _vivos(items) if i.get("clase") in ("funcional", "interfaz") for u in (i.get("campos") or {}).get("urs_origen") or []}


def _con_destino(items: list, urs: dict) -> list:
    """[{id, tipo, criticidad, destino}] de las filas de destino vigentes, en el orden del URS y sin repetir."""
    por_id, visto = fu_urs.por_id(urs), {}
    for i in _vivos(items):
        if i.get("clase") != mod.CLASE_SIN_FUNCION:
            continue
        destino = mod.destino_de(i)
        for u in (i.get("campos") or {}).get("urs_origen") or []:
            if destino and u in por_id:
                visto.setdefault(u, destino)
    return [{"id": u, "tipo": por_id[u]["tipo"], "criticidad": por_id[u]["criticidad"], "destino": visto[u]}
            for u in _ordenar_urs(list(visto), urs)]


def _urs_en_punto_abierto(sin: list, items: list, paquete: dict) -> list:
    """Los URS sin FRS cuya fuente de manual es la de un punto abierto (los del URS guardado o los que este FRS redacto). Se compara en forma
    canonica (item, sigla + seccion + pagina), no por el texto de la columna: el URS escribe «MAN §4.2 (pág. 3)» y el FRS «MAN-X-001 v1 §4.2 pág. 3»."""
    piezas = set()
    for p in (paquete.get("urs") or {}).get("puntos_abiertos") or []:
        piezas |= _de_manual(mod._fuentes_del_punto_urs(p.get("fuente"), paquete))
    for i in items:
        if isinstance(i, dict) and i.get("clase") in af.CLASES_DE_PUNTO and i.get("estado") != "descartado":
            piezas |= _de_manual(mod._fuentes_de_origenes(i.get("origenes") or [], paquete))
    return [r for r in sin if _de_manual(mod._fuentes_del_punto_urs(r.get("fuente"), paquete)) & piezas] if piezas else []


def _de_manual(fuentes) -> set:
    return mod._solo_de_manual(set().union(*fuentes)) if fuentes else set()


def _con_logica(items: list, urs: dict) -> list:
    """[{id, tipo, criticidad}] de los URS con logica no documentada vigentes, en el orden del URS y sin repetir."""
    por_id = fu_urs.por_id(urs)
    ids = [u for i in _vivos(items) if i.get("clase") == mod.CLASE_LOGICA for u in (i.get("campos") or {}).get("urs_origen") or [] if u in por_id]
    return [{"id": u, "tipo": por_id[u]["tipo"], "criticidad": por_id[u]["criticidad"]} for u in _ordenar_urs(ids, urs)]


def cobertura_de(items: list, paquete: dict, tope=None, aparte_puntos=False) -> dict:
    """Informa, no bloquea. Sin `tope` lista todos los URS sin FRS (el documento no corta nada); la pantalla pasa un tope y lee el total real
    en `total_sin_frs`. Un URS en alcance (funcional o no funcional) cuenta como cubierto si lo cita un FRS con id propio."""
    urs = paquete["urs"]
    cubiertos = urs_cubiertos(items)
    con_destino = [d for d in _con_destino(items, urs) if d["id"] not in cubiertos]      # si ademas tiene un requisito, cuenta como cubierto
    declarados = {d["id"] for d in con_destino}
    sin = [r for r in urs.get("requisitos") or [] if r["id"] not in cubiertos and r["id"] not in declarados]
    en_punto = _urs_en_punto_abierto(sin, items, paquete)
    if aparte_puntos:           # lo que ve la persona: un tema que quedo como punto abierto no es un requisito olvidado
        sin = [r for r in sin if r not in en_punto]
    vivos = _vivos(items)
    con_logica = _con_logica(items, urs)
    con_id = [i for i in vivos if i.get("clase") in ("funcional", "interfaz")]
    return {"urs_sin_frs": [{"id": r["id"], "tipo": r["tipo"], "criticidad": r["criticidad"]} for r in (sin if tope is None else sin[:tope])],
            "urs_en_punto_abierto": [{"id": r["id"], "tipo": r["tipo"], "criticidad": r["criticidad"]} for r in en_punto if aparte_puntos][:200],
            "total_en_punto_abierto": len(en_punto) if aparte_puntos else 0,
            "contradicciones_no_declaradas": sum(1 for i in items if isinstance(i, dict) and i.get("clase") == af.CLASE_CONTRADICCION
                                                 and i.get("estado") not in ("descartado", "fuera_alcance")),
            "total_sin_frs": len(sin), "total_urs": len(urs.get("requisitos") or []),
            "urs_obligatorios_sin_frs": sum(1 for r in sin if r["tipo"] == "M"),
            "urs_nf_sin_frs": sum(1 for r in sin if r["clase"] == "no_funcional"),
            "interfaces_sin_frs": _interfaces_sin_frs(vivos, paquete),
            "frs_sin_origen_documental": sum(1 for i in con_id if not i.get("origenes")),
            "urs_con_destino": con_destino if tope is None else con_destino[:tope], "total_con_destino": len(con_destino),
            "total_reglas": sum(1 for i in vivos if i.get("clase") == mod.CLASE_REGLA),
            "urs_logica_no_documentada": con_logica if tope is None else con_logica[:tope], "total_logica_no_documentada": len(con_logica),
            **_sin_fuente(vivos, tope)}


def _sin_fuente(vivos: list, tope=None) -> dict:
    """Los requisitos funcionales sin origen documental (repiten el URS): los ids de URS de cada uno, para que la persona los complete."""
    sin = [list((i.get("campos") or {}).get("urs_origen") or []) for i in vivos if i.get("clase") == "funcional" and not i.get("origenes")]
    return {"requisitos_sin_fuente": sin if tope is None else sin[:tope], "total_requisitos_sin_fuente": len(sin)}


def _nombra(item: dict, ref: str, nombre: str) -> bool:
    return any(o.get("tipo") == "ficha" and o.get("ref") == ref for o in item.get("origenes") or []) or (
        bool(nombre) and _norm(nombre) in _norm(item.get("texto")))


def _interfaces_cubiertas(items: list, paquete: dict) -> list:
    ifs = [i for i in items if i.get("clase") == "interfaz"]
    return [f for f in (paquete.get("ficha") or {}).get("interfaces") or [] if any(_nombra(i, f["ref"], f.get("nombre") or "") for i in ifs)]


def _interfaces_sin_frs(vivos: list, paquete: dict) -> list:
    cubiertas = {f["ref"] for f in _interfaces_cubiertas(vivos, paquete)}
    return [{"ref": f["ref"], "nombre": f.get("nombre") or ""} for f in (paquete.get("ficha") or {}).get("interfaces") or [] if f["ref"] not in cubiertas]


# ── Armado ───────────────────────────────────────────────────────────────────

TITULO_FUNCIONALES = "REQUERIMIENTOS FUNCIONALES"
TITULO_INTERFAZ = "REQUERIMIENTOS DE INTERFAZ"
TITULO_DETALLE = "ENTRADAS Y RESULTADOS DE LOS REQUERIMIENTOS FUNCIONALES"
TITULO_DESEMPENO = "REQUERIMIENTOS DE PERFORMANCE"
TITULO_ERRORES = "MANEJO DE ERRORES Y EXCEPCIONES"
TITULO_CRITERIOS = "CRITERIOS DE ACEPTACIÓN DEL FRS"
TITULO_SIN_FUNCION = "REQUERIMIENTOS DE USUARIO QUE NO SE RESUELVEN CON UNA FUNCIÓN DEL SISTEMA"
TITULO_REGLAS = "CÁLCULOS Y REGLAS DEL SISTEMA"
TITULO_LOGICA = "REQUERIMIENTOS CON LÓGICA A CONFIRMAR"
LEYENDA_REGLAS = ("Cada cálculo o regla se verifica contra la página citada antes de usarlo en una prueba, en especial exponentes, "
                  "subíndices, símbolos y unidades, que pueden perderse al extraer el texto del manual.")
ACCION_LOGICA = "Confirmar en el manual completo o verificar el comportamiento en la prueba OQ"
INTRO_LOGICA = ("Requerimientos de usuario que tratan de un cálculo o de una decisión cuya lógica no se encontró en las páginas "
                "consultadas para ese requerimiento. Debe confirmarse en el manual completo o verificarse el comportamiento en la prueba OQ.")
INTRO_DESCARTADA = ("Requerimientos de usuario que tratan de un cálculo o de una decisión y quedaron sin una regla verificada: su lógica no se "
                    "encontró en las páginas consultadas o, donde la fila lo indica, la regla propuesta fue descartada por la verificación. "
                    "Debe confirmarse en el manual completo o verificarse el comportamiento en la prueba OQ.")
ACCION_DESCARTADA = "Se propuso una regla que la verificación descartó ({}). " + ACCION_LOGICA
SIN_PAGINAS = "No recibió ninguna página del manual"
SIN_REGISTRO_PAGINAS = "Sin registro de las páginas consultadas"      # filas guardadas antes de registrarlas
TITULO_ORIGENES = "ORÍGENES POR REQUISITO"
CLAVE_ORIGENES = "origenesPorRequisito"
ROTULO_ORIGEN = {"manual": "Manual", "pagina": "Página", "mapa": "Mapa de procesos", "ficha": "Ficha"}
MARCO_NORMATIVO = "ANMAT 4159/2023 Anexo 6 | 21 CFR Part 11 | EU GMP Annex 11 | GAMP 5"
_MESES = ("Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre")
_CLAVES_PAQUETE = ("code", "systemName", "systemVersion", "systemSubtitle", "client", "qmsLabel", "year")
_SEC, _IF = "\x00SEC", "\x00IF"                  # marcas del numero de seccion; _numerar_subtitulos las reemplaza por la posicion real
_COLS_FUNCIONALES = ["FRS-ID", "URS Origen", "El sistema implementará...", "Tipo", "Criticidad"]
_COLS_INTERFAZ = ["FRS-IF-ID", "URS Origen", "Interfaz", "Protocolo", "Criticidad"]
_RE_ID_URS = re.compile(r"^(URS(?:-NF)?-)(\d+)$")
MIN_RANGO = 3        # desde cuantos ids consecutivos se escribe «URS-021 a URS-034»


def _rangos_urs(ids: list) -> str:
    """TODOS los ids, sin truncar: los consecutivos del mismo tipo (URS-0NN o URS-NF-0NN), de a MIN_RANGO o mas, como «URS-021 a URS-034»;
    el resto uno por uno. Orden: funcionales y despues no funcionales, por numero."""
    partes = []
    for ident in ids:
        m = _RE_ID_URS.match(ident)
        partes.append((m.group(1), int(m.group(2)), len(m.group(2)), ident) if m else ("~", 0, 0, ident))
    partes.sort(key=lambda x: (x[0] != "URS-", x[0], x[1], x[3]))
    out, i = [], 0
    while i < len(partes):
        j = i
        while j + 1 < len(partes) and partes[j][0] != "~" and partes[j + 1][0] == partes[j][0] and partes[j + 1][1] == partes[j][1] + 1:
            j += 1
        if j - i + 1 >= MIN_RANGO:
            out.append(f"{partes[i][3]} a {partes[j][3]}")
        else:
            out += [p[3] for p in partes[i:j + 1]]
        i = j + 1
    return ", ".join(out)


def _validar(items: list) -> None:
    vistos = set()
    for i in items:
        if (not isinstance(i, dict) or not isinstance(i.get("id"), str) or i["id"] in vistos or i.get("clase") not in mod.CLASES
                or not isinstance(i.get("grupo"), str) or not isinstance(i.get("texto"), str) or not i["texto"].strip()
                or not isinstance(i.get("origenes"), list) or not mod.campos_ok(i.get("campos"), i.get("clase"))):
            raise ErrorDocumento("item_invalido")
        vistos.add(i["id"])


def _ordenar_urs(ids: list, urs: dict) -> list:
    orden = {r["id"]: k for k, r in enumerate(urs.get("requisitos") or [])}
    return sorted(dict.fromkeys(ids), key=lambda i: (orden.get(i, len(orden)), i))


def _filas_funcionales(ordenados: list, ids: dict, urs: dict) -> list:
    filas, grupo, n = [], None, 0
    for it in ordenados:
        if it["clase"] != "funcional":
            continue
        if it["grupo"] != grupo:
            grupo, n = it["grupo"], n + 1
            filas.append({"subheader": f"{_SEC}.{n} {grupo.strip() or 'Otras funciones'}"})
        urs_ids = _ordenar_urs(it["campos"]["urs_origen"], urs)
        h = heredar(urs_ids, urs)
        filas.append(fila_requisito(ids[it["id"]], urs_ids, it["texto"], h["tipo"], h["criticidad"]))
    return filas


def _filas_detalle(ordenados: list, ids: dict) -> list:
    """Los funcionales a los que una fuente les dio entradas o resultado; lo que no dio queda con una raya."""
    con = [it for it in ordenados if it["clase"] == "funcional" and (it["campos"].get("entradas") or it["campos"].get("resultado"))]
    return [[str(n), ids[it["id"]], it["campos"].get("entradas") or "—", it["campos"].get("resultado") or "—"] for n, it in enumerate(con, 1)]


def _filas_interfaz(ordenados: list, ids: dict, urs: dict) -> list:
    filas = []
    for it in ordenados:
        if it["clase"] == "interfaz":
            urs_ids = _ordenar_urs(it["campos"]["urs_origen"], urs)
            filas.append(fila_interfaz(ids[it["id"]], urs_ids, it["texto"], it["campos"]["protocolo"], heredar(urs_ids, urs)["criticidad"]))
    return filas


def _ordenados_por_tanda(items: list, clase: str) -> list:
    pos = {id(i): k for k, i in enumerate(items)}
    return sorted((i for i in items if i["clase"] == clase),
                  key=lambda i: (_clave_tanda(i.get("tanda")), i.get("orden") if isinstance(i.get("orden"), int) else 0, pos[id(i)]))


def _tabla(titulo: str, columnas: list, widths: list, filas: list, intro: str = None, compact: bool = False) -> dict:
    t = {"tipo": "tabla", "titulo": titulo}
    if intro is not None:
        t["intro"] = intro
    if compact:
        t["compact"] = True
    t.update({"columnas": columnas, "widths": widths, "filas": filas})
    return t


def _criterios(hay_interfaces: bool, gamp4: bool, sin_frs: list = (), hay_destinos: bool = False) -> list:
    """El primer criterio dice en su columna de verificacion lo que es cierto hoy: si algun URS en alcance quedo sin FRS, lo nombra."""
    verif = "Matriz de Trazabilidad URS↔FRS"
    if sin_frs:
        ids = [r["id"] for r in sin_frs]
        verif = (f"Pendiente: {len(ids)} URS en alcance sin FRS ({_rangos_urs(ids)}). Matriz de Trazabilidad URS↔FRS")
    cada = "Cada URS en alcance, funcional o no funcional, tiene al menos 1 FRS con identificador propio asociado"
    if hay_destinos:
        cada += " o un destino declarado fuera del FRS"
    filas = [(cada, verif),
             ("Cada FRS es verificable mediante un test case en el POQ", "Trazabilidad FRS↔TC en MTR"),
             ("Cada FRS describe cómo se espera que el sistema se comporte, con los cálculos y las reglas que las fuentes documentan",
              "Revisión de redacción"),
             ("Cada FRS de criticidad CRÍTICA tiene criterios de aceptación cuantitativos", "Revisión Process Owner + QA")]
    if hay_interfaces:
        filas.append(("Las interfaces externas (FRS-IF-XXX) tienen protocolo y frecuencia definidos", f"Sección {_IF}"))
    if gamp4:
        filas.append(("El proveedor confirma la capacidad del producto para implementar todos los FRS", "Acta de revisión técnica con el proveedor"))
    filas.append((f"FRS aprobado antes de iniciar la generación de la {nombres_documentos.es('DS')} (DS)", "Firmas finales"))
    return [[str(n), c, v] for n, (c, v) in enumerate(filas, 1)]


def _numerar_subtitulos(secs: list) -> None:
    """Reemplaza las marcas por el numero real de la seccion contenedora (misma regla que el renderer): el «N.M» de ALCANCE y de los
    subencabezados de la tabla de funcionales, y la referencia a la seccion de interfaces."""
    nums = numeracion_secciones.secciones_numeradas(secs, "FRS")
    n_if = next((n for sec, n in nums if isinstance(sec, dict) and sec.get("titulo") == TITULO_INTERFAZ), None)
    for sec, n in nums:
        if not isinstance(sec, dict):
            continue
        if n is not None:
            for clave in ("subIncluido", "subExcluido"):
                if isinstance(sec.get(clave), str):
                    sec[clave] = sec[clave].replace(_SEC, str(n))
            for f in sec.get("filas") or []:
                if isinstance(f, dict) and isinstance(f.get("subheader"), str):
                    f["subheader"] = f["subheader"].replace(_SEC, str(n))
        for f in sec.get("filas") or []:
            if isinstance(f, list) and len(f) == 3 and isinstance(f[2], str) and _IF in f[2]:
                f[2] = f[2].replace(_IF, str(n_if)) if n_if is not None else f[2].replace(f"Sección {_IF}", "Documento")


def _filas_puntos(puntos: list, paquete: dict) -> list:
    from . import redactor_perfil_frs as perfil          # la columna de fuentes de siempre (el perfil importa este modulo)
    return [[" ".join(p["texto"].split()), p["fuente"] if "fuente" in p else perfil.columna_fuente(p["origenes"], paquete)] for p in puntos]


def _puntos_heredados(items: list, puntos: list, paquete: dict) -> list:
    """Los puntos abiertos del URS guardado cuyas fuentes el FRS tambien usa (por sus propios origenes o por los de los URS que cita): el FRS
    los declara, sin preguntarle al modelo. Un punto que la tanda ya redacto (mismo texto, o las mismas fuentes y el mismo tema) no se repite; con las mismas fuentes y otro tema se heredan los dos. Las fuentes se comparan en forma
    canonica, como en `_urs_en_punto_abierto`."""
    urs = paquete.get("urs") or {}
    del_urs = urs.get("puntos_abiertos") or []
    if not del_urs:
        return []
    usadas = set()
    por_id = fu_urs.por_id(urs)
    for i in items:
        usadas = usadas.union(*mod._fuentes_de_origenes(i.get("origenes") or [], paquete))
        for u in (i.get("campos") or {}).get("urs_origen") or []:
            usadas = usadas.union(*mod._fuentes_del_punto_urs((por_id.get(u) or {}).get("fuente"), paquete))
    propios = [" ".join(p["texto"].split()) for p in puntos]
    conjuntos = [(mod._fuentes_de_origenes(p.get("origenes") or [], paquete), p["texto"]) for p in puntos]      # mismas fuentes y mismo tema: el mismo punto
    out = []
    for p in del_urs:
        fuentes = mod._fuentes_del_punto_urs(p.get("fuente"), paquete)
        if any(f & usadas for f in fuentes) and not any(mod.um._parecido(" ".join(p["texto"].split()), t) for t in propios) \
                and not any(mod._mismas_fuentes(fuentes, c) and mod._mismo_tema(p["texto"], t) for c, t in conjuntos):
            conjuntos.append((fuentes, p["texto"]))
            out.append({"texto": p["texto"], "origenes": [], "fuente": p["fuente"]})
    return out


def _documentos_citados(items: list, paquete: dict) -> list:
    refs = {o["ref"] for i in items for o in i["origenes"] if o.get("tipo") == "manual"}
    docs = {(tn.pagina_de(paquete, o["ref"]) or {}).get("documento_id") for i in items for o in i["origenes"] if o.get("tipo") == "pagina"} - {None}
    for i in items:          # los manuales que cita el URS que cada requisito traza (un punto abierto no traza URS)
        try:
            h = mod.origenes_heredados(i, paquete)
        except Exception:      # noqa: BLE001
            continue
        refs |= {o["ref"] for o in h["refs"] if o["tipo"] == "manual"}
        docs |= set(h["documentos"])
    return [d for d in paquete.get("documentos") or [] if d.get("documento_id") in docs or any(x["ref"] in refs for x in d["items"])]


def _fila_destino(d: dict) -> list:
    return [_celda_id(d["id"]), {"text": d["tipo"], "bold": True, "alignment": "center", "color": AZUL if d["tipo"] == "M" else GRIS},
            _celda_crit(d["criticidad"]), mod.DESTINOS[d["destino"]]]


def _fila_regla(item: dict, urs: dict, paquete: dict) -> list:
    from . import redactor_perfil_frs as perfil
    c = item["campos"]
    return [c["rotulo"], c["entradas"], item["texto"], c["resultado"], SEPARADOR_URS.join(_ordenar_urs(c["urs_origen"], urs)),
            perfil.columna_fuente(item["origenes"], paquete)]


def _paginas_por_urs(filas_logica: list) -> dict:
    """{urs: [refs de pagina]} de las filas de logica vigentes que las registraron (sin filas registradas, el URS no esta)."""
    out = {}
    for i in _vivos(filas_logica):
        if "paginas" in i["campos"]:
            for u in i["campos"]["urs_origen"]:
                out[u] = list(dict.fromkeys(out.get(u, []) + i["campos"]["paginas"]))
    return out


def _filas_origenes(ordenados: list, ids: dict, paquete: dict) -> list:
    """Una fila por origen de cada requisito: solo tipo y referencia (nunca texto de la fuente). El que no cita ninguna tambien figura."""
    from . import redactor_perfil_frs as perfil
    pares = []
    for it in ordenados:
        propios = []
        for o in it["origenes"]:
            legible = perfil.columna_fuente([o], paquete) if o["tipo"] in ("manual", "pagina") else ""
            propios.append((ids[it["id"]], ROTULO_ORIGEN.get(o["tipo"], o["tipo"]), legible or o["ref"]))
        pares += list(dict.fromkeys(propios)) or [(ids[it["id"]], "—", "Sin fuente propia; se apoya en sus URS de origen")]
    return [[str(n), ident, tipo, ref] for n, (ident, tipo, ref) in enumerate(pares, 1)]


def _pagina_consultada(ref: str, paquete: dict) -> str:
    """La referencia, con la marca si de esa pagina entro solo una parte."""
    return ref + (" (parcial)" if (tn.pagina_de(paquete, ref) or {}).get("recortada") else "")


def _descartadas_por_urs(filas_logica: list) -> dict:
    """{urs: motivo} de las filas de logica vigentes cuyo URS tuvo una regla que la verificacion descarto."""
    return {u: i["campos"]["descartada"] for i in _vivos(filas_logica) if "descartada" in i["campos"] for u in i["campos"]["urs_origen"]}


def _fila_logica(d: dict, paginas: dict, paquete: dict, descartadas: dict) -> list:
    return [_celda_id(d["id"]), {"text": d["tipo"], "bold": True, "alignment": "center", "color": AZUL if d["tipo"] == "M" else GRIS},
            _celda_crit(d["criticidad"]),
            (", ".join(_pagina_consultada(r, paquete) for r in paginas[d["id"]]) or SIN_PAGINAS) if d["id"] in paginas else SIN_REGISTRO_PAGINAS,
            ACCION_DESCARTADA.format(descartadas[d["id"]]) if d["id"] in descartadas else ACCION_LOGICA]


def _secciones(items: list, ordenados: list, ids: dict, paquete: dict, nombre: str, cob: dict, puntos=(), destinos=(), paginas_logica=None, descartadas=None) -> list:
    urs, gamp4 = paquete["urs"], str(paquete["gamp"]) == "4"
    ficha = paquete.get("ficha") or {}
    funcionales = [i for i in ordenados if i["clase"] == "funcional"]
    n_f, n_if = len(funcionales), sum(1 for i in ordenados if i["clase"] == "interfaz")
    grupos = list(dict.fromkeys(i["grupo"].strip() or "Otras funciones" for i in funcionales))
    desempeno = _ordenados_por_tanda(items, "desempeno")
    errores = _ordenados_por_tanda(items, "error")
    total_urs, cubiertos = cob["total_urs"], cob["total_urs"] - len(cob["urs_sin_frs"]) - len(cob["urs_con_destino"])
    nf = sum(1 for r in urs["requisitos"] if r["clase"] == "no_funcional")
    n_total = n_f + n_if
    codigo_urs = f"{urs['codigo']} v{urs['version']}".strip()

    incluido = [f"Módulos del sistema: {_lista_texto(grupos)}." if grupos else "Funcionalidad descrita en el URS del sistema."]
    if n_if:
        nombres = [f["nombre"] for f in _interfaces_cubiertas([i for i in items if i["clase"] == "interfaz"], paquete) if f.get("nombre")]
        incluido.append("Interfaces con otros sistemas: " + _lista_texto(nombres) + "." if nombres
                        else f"Interfaces con otros sistemas: {n_if} requerimiento(s) de interfaz.")
    if ficha.get("roles_usuarios"):
        incluido.append("Roles de usuario: " + _lista_texto([x["rol"] for x in ficha["roles_usuarios"] if x.get("rol")]) + ".")
    excluido = []
    fuera = urs.get("fuera_de_alcance") or []
    if fuera:
        excluido.append(f"{len(fuera)} requisito(s) de usuario fuera del alcance del URS de referencia ({_rangos_urs(fuera)}).")
    excluido.append("Infraestructura subyacente del sistema (servidores, red y copias de seguridad): se cubre con la calificación de la infraestructura (IRA).")
    if gamp4:
        excluido.append("Customizaciones del código fuente del proveedor: no se admiten en un sistema configurado (GAMP 4).")

    responsabilidades = [
        ["Process Owner", "Validar que cada FRS refleje el comportamiento esperado según el URS."],
        ["Validador", "Descomponer los URS en FRS verificables y confirmar su trazabilidad."],
        ["Revisor Técnico / IT", "Verificar la viabilidad técnica, las dependencias y la coordinación con el proveedor."],
        ["QA / Revisor Regulatorio", "Validar que los FRS de cumplimiento cubran los requisitos regulatorios aplicables."]]
    if gamp4:
        responsabilidades.append(["Proveedor (Vendor)", "Confirmar la capacidad del producto para implementar cada FRS."])
    definiciones = [[f"FRS ({nombres_documentos.es('FRS')})", "Requerimiento técnico verificable que describe una función específica del sistema."],
                    ["URS-FRS Trazabilidad", "Vínculo bidireccional entre cada URS y los FRS que lo implementan."],
                    ["Configuración GxP", "Parámetros configurables del sistema que afectan funciones relevantes para GxP."]]
    if gamp4:
        definiciones.append(["Vendor", "Proveedor del software comercial."])
    definiciones += [["Audit Trail", "Registro electrónico cronológico no modificable de las acciones sobre los datos."],
                     ["TC — Test Case", "Caso de prueba del protocolo de calificación operacional (POQ) que verifica el cumplimiento de uno o más FRS."]]
    if n_if:
        definiciones.append(["FRS-IF", "Requerimiento de interfaz: describe el intercambio de datos con otro sistema."])

    ratio = f"1:{n_total / total_urs:.1f}" if total_urs else "—"
    referencia = {"tipo": "tabla-info", "titulo": "REFERENCIA AL URS", "labelWidth": 170,
                  "intro": f"Este FRS deriva del documento {codigo_urs}. Los datos clave del URS que guían las decisiones técnicas de este documento son:",
                  "filas": [{"campo": "URS de referencia", "valor": codigo_urs, "boldValor": True, "colorValor": "primary"},
                            {"campo": "Total URS de origen", "valor": f"{total_urs - nf} URS funcionales + {nf} URS no funcionales = {total_urs} URS"},
                            {"campo": "FRS generados", "valor": f"{n_total} FRS; {cubiertos} de {total_urs} URS con al menos un requisito",
                             "boldValor": True, "colorValor": "accent"},
                            {"campo": "Ratio URS:FRS", "valor": ratio},
                            {"campo": "Categoría GAMP", "valor": f"GAMP {paquete['gamp']}"},
                            {"campo": "Trazabilidad bidireccional",
                             "valor": "Cada FRS referencia su URS de origen. Cada URS lista sus FRS asociados (en MTR)."}]}

    secs = [
        {"tipo": "texto", "titulo": "PROPÓSITO", "bloques": [
            {"texto": f"El presente documento especifica los requerimientos funcionales (FRS) de {nombre}. Traduce cada requerimiento de usuario (URS) en "
                      "requerimientos verificables que describen cómo se espera que el sistema los cumpla, incluidos los cálculos y las reglas de "
                      "decisión cuando las fuentes los documentan. No es obligatorio un requisito por cada URS: lo exigible es la trazabilidad de "
                      "cada requisito con los URS que le dan origen."},
            {"texto": "Sirve como entrada directa para la especificación de diseño (DS) y para el protocolo de calificación operacional (POQ). La "
                      "trazabilidad URS → FRS → caso de prueba es bidireccional: cada FRS indica el URS que lo origina en la columna «URS Origen»."}]},
        {"tipo": "lista-incluido-excluido", "titulo": "ALCANCE", "subIncluido": f"{_SEC}.1 Incluido", "incluido": incluido,
         "subExcluido": f"{_SEC}.2 Excluido", "excluido": excluido},
        {"tipo": "tabla", "titulo": "RESPONSABILIDADES", "columnas": ["Rol", "Responsabilidad en este FRS"], "widths": [160, 295],
         "filas": responsabilidades},
        {"tipo": "tabla", "titulo": "DEFINICIONES", "columnas": ["Término", "Definición"], "widths": [125, 330], "filas": definiciones},
        referencia,
        _tabla(TITULO_FUNCIONALES, _COLS_FUNCIONALES, [50, 70, 230, 30, 75], _filas_funcionales(ordenados, ids, urs), compact=True,
               intro="Cada FRS describe una función técnica específica del sistema y se refiere a los URS de origen de la columna «URS Origen». "
                     "El tipo y la criticidad son los de esos URS.")]
    detalle = _filas_detalle(ordenados, ids)
    if detalle:
        secs.append(_tabla(TITULO_DETALLE, ["#", "Requisito", "Entradas", "Resultado"], [25, 60, 185, 185], detalle, compact=True,
                           intro="Qué datos toma y qué produce cada función, cuando la fuente citada lo dice."))
    if n_if:
        secs.append(_tabla(TITULO_INTERFAZ, _COLS_INTERFAZ, [60, 70, 175, 80, 70], _filas_interfaz(ordenados, ids, urs), compact=True,
                           intro="Interfaces externas del sistema. El protocolo que ninguna fuente documenta figura como «A definir»."))
    if desempeno:
        secs.append(_tabla(TITULO_DESEMPENO, ["Métrica", "Objetivo", "Justificación / Origen"], [165, 120, 170],
                           [[d["campos"]["rotulo"], d["texto"], SEPARADOR_URS.join(_ordenar_urs(d["campos"]["urs_origen"], urs))] for d in desempeno],
                           intro="Cuantificación de la capacidad y los tiempos esperados del sistema, con el URS no funcional que los origina."))
    if errores:
        secs.append(_tabla(TITULO_ERRORES, ["Tipo de error", "Comportamiento esperado", "Notificación"], [140, 200, 115],
                           [[e["campos"]["rotulo"], e["texto"], e["campos"]["notificacion"]] for e in errores],
                           intro="Comportamiento esperado del sistema ante condiciones de error."))
    reglas = _ordenados_por_tanda(items, mod.CLASE_REGLA)
    if reglas:
        secs.append(_tabla(TITULO_REGLAS, ["Nombre", "Entradas", "Regla", "Resultado", "URS", "Origen"], [70, 75, 130, 80, 50, 50],
                           [_fila_regla(r, urs, paquete) for r in reglas], compact=True,
                           intro="Cálculos y reglas de decisión del sistema, tal como los describe la fuente citada en la columna «Origen». " + LEYENDA_REGLAS))
    if destinos:          # todos los declarados, tambien el que ademas tiene un requisito: la autoverificacion lo lee de aca
        secs.append(_tabla(TITULO_SIN_FUNCION, ["URS", "Tipo", "Criticidad", "Destino"], [80, 40, 75, 260], [_fila_destino(d) for d in destinos],
                           intro="Requerimientos de usuario que se cumplen fuera del sistema. No tienen FRS: cada uno declara dónde se atiende."))
    if cob["urs_logica_no_documentada"]:
        secs.append(_tabla(TITULO_LOGICA, ["URS", "Tipo", "Criticidad", "Páginas consultadas", "Acción"], [70, 30, 65, 125, 165],
                           [_fila_logica(d, paginas_logica or {}, paquete, descartadas or {}) for d in cob["urs_logica_no_documentada"]], compact=True,
                           intro=INTRO_DESCARTADA if descartadas else INTRO_LOGICA))
    if puntos:
        secs.append(_tabla(af.TITULO_PUNTOS, ["Punto abierto", "Fuentes"], [330, 125], _filas_puntos(puntos, paquete), intro=af.INTRO_PUNTOS))
    secs.append(_tabla(TITULO_CRITERIOS, ["#", "Criterio", "Verificación"], [25, 290, 140], _criterios(bool(n_if), gamp4, cob["urs_sin_frs"], bool(destinos))))
    referencias = [[codigo_urs, "Especificación de Requerimientos de Usuario (URS)"]]
    if (paquete.get("hlra") or {}).get("existe"):
        referencias.append(["HLRA del paquete de validación", nombres_documentos.es("HLRA")])
    referencias += [[d["codigo"] + (f" v{d['version']}" if d.get("version") else ""), d.get("titulo") or "Documento fuente del sistema"]
                    for d in _documentos_citados(list(items) + list(puntos), paquete)]
    referencias += [["Disposición ANMAT 4159/2023, Anexo 6", "Sistemas informatizados"],
                    ["ISPE GAMP 5 (2.ª edición)", "A Risk-Based Approach to Compliant GxP Computerized Systems"],
                    ["ICH Q9(R1)", "Quality Risk Management"], ["21 CFR Part 11", "Electronic Records; Electronic Signatures"],
                    ["EU GMP Annex 11", "Computerised Systems"]]
    secs.append({"tipo": "tabla", "titulo": "REFERENCIAS", "columnas": ["Código / Referencia", "Título"], "widths": [180, 275], "filas": referencias})
    secs.append(_tabla(TITULO_ORIGENES, ["#", "Requisito", "Tipo de origen", "Referencia"], [25, 80, 90, 260],
                       _filas_origenes(ordenados, ids, paquete), compact=True,
                       intro="Anexo. Fuentes registradas para cada requisito funcional y de interfaz, además de sus URS de origen."))
    _numerar_subtitulos(secs)
    return secs


def armar(items: list, paquete: dict, *, inventario: dict, base=None, meta: dict, confirmaciones=None, puntos=None) -> dict:
    """{"documento", "ids": {item_id: id}}. `items`: los requisitos aceptados o editados (canonicos, con id de fila). Sin `base`: esta
    version no agrega a un FRS existente. `puntos`: [{texto, origenes}] que las fuentes dejan abiertos (tabla «PUNTOS ABIERTOS» antes de los
    criterios de aceptacion). No muta ninguna entrada."""
    if base is not None:
        raise ErrorDocumento("modo_no_soportado")
    items = copy.deepcopy(items)
    puntos = copy.deepcopy(list(puntos or []))
    for i in items:
        if isinstance(i, dict) and isinstance(i.get("campos"), dict):
            i["campos"] = mod.campos_vigentes(i)         # lo que la persona corrigio en protocolo, rotulo o notificacion
    urs = paquete["urs"]
    filas_destino = [i for i in items if isinstance(i, dict) and i.get("clase") == mod.CLASE_SIN_FUNCION]
    filas_logica = [i for i in items if isinstance(i, dict) and i.get("clase") == mod.CLASE_LOGICA]
    items = [i for i in items if i not in filas_destino and i not in filas_logica]
    _validar(items)
    conocidos = fu_urs.por_id(urs)
    for i in filas_logica:
        if not mod.campos_logica_ok(i.get("campos")):
            raise ErrorDocumento("item_invalido")
        if i["campos"]["urs_origen"][0] not in conocidos:
            raise ErrorDocumento("urs_inexistente")
    for i in filas_destino:
        if not mod.campos_destino_ok(i.get("campos")) or mod.destino_de(i) is None:
            raise ErrorDocumento("item_invalido")
        if i["campos"]["urs_origen"][0] not in conocidos:
            raise ErrorDocumento("urs_inexistente")
    destinos = _con_destino(filas_destino, urs)
    ocupados = set()
    for prefijo in ("FRS", "FRS-IF"):
        ocupados |= set(((inventario or {}).get(prefijo) or {}).get("existing") or [])
    if not any(i["clase"] in ("funcional", "interfaz") for i in items):
        raise ErrorDocumento("sin_items")
    puntos = puntos + _puntos_heredados(items, puntos, paquete)
    ids = numerar(items, urs, inventario, ocupados)
    ordenados = _orden_numeracion([i for i in items if i["clase"] in ("funcional", "interfaz")], urs)
    n_f = sum(1 for i in ordenados if i["clase"] == "funcional")
    n_if = len(ordenados) - n_f
    pkg = {"code": "", "systemName": "", "systemVersion": "", "systemSubtitle": "", "client": "", "qmsLabel": "Sistema de Gestión de Calidad GxP",
           "year": None}
    pkg.update(meta.get("package") or {})
    nombre = pkg.get("systemName") or (paquete.get("sistema") or {}).get("nombre") or "el sistema"
    cob = cobertura_de(items + filas_destino + filas_logica, paquete)
    roles = ["Validador", "Process Owner", "Revisor Técnico / IT", "Jefe de Validaciones", "Gerente QA"]
    if str(paquete["gamp"]) == "4":
        roles.append("Proveedor (Vendor)")
    doc = {
        "schemaVersion": "1.0", "type": "FRS", "package": pkg,
        "document": {"code": meta["codigo"], **nombres_documentos.portada("FRS"),
                     "version": meta["version"], "issueDate": meta["fecha"], "status": "Borrador", "processOwner": meta["proceso_owner"],
                     "gampCategory": f"GAMP {paquete['gamp']}", "normativeFramework": MARCO_NORMATIVO,
                     "extras": {"Documento base (URS)": f"{urs['codigo']} v{urs['version']}".strip(),
                                "Total de FRS": f"{n_f + n_if} requerimientos funcionales ({n_f} funcionales + {n_if} de interfaz)",
                                "Tipo de Validación": ("Prospectiva — Sistema configurado por proveedor" if str(paquete["gamp"]) == "4"
                                                       else "Prospectiva — Custom")}},
        "controlCambios": [{"version": meta["version"], "fecha": meta["fecha"], "autor": meta["autor"], "descripcion": "Versión inicial."}],
        "matrizAprobaciones": [{"rol": r, "nombre": "", "iniciales": "", "fecha": ""} for r in roles],
        "trazabilidad": {"recibeDe": ["URS"], "alimentaA": ["DS", "POQ", "MTR"]},
        "secciones": _secciones(items, ordenados, ids, paquete, nombre, cob, puntos, destinos, _paginas_por_urs(filas_logica),
                                _descartadas_por_urs(filas_logica)),
        CLAVE_ORIGENES: {ids[i["id"]]: [{"tipo": o["tipo"], "ref": o["ref"]} for o in i["origenes"]] for i in ordenados}}
    return {"documento": doc, "ids": ids}


def meta_de(documentos, pid, usuario, datos_proyecto, ahora) -> dict:
    """Portada de un FRS nuevo, desde el URS guardado (codigo FRS-<sufijo> segun codigo_documento, responsable y datos del paquete) y la ficha del proyecto.
    Nada del modelo."""
    urs = (documentos or {}).get("URS") if isinstance((documentos or {}).get("URS"), dict) else {}
    paquete = urs.get("package") if isinstance(urs.get("package"), dict) else {}
    seccion = urs.get("document") if isinstance(urs.get("document"), dict) else {}
    pkg = {k: paquete[k] for k in _CLAVES_PAQUETE if isinstance(paquete.get(k), (str, int)) and not isinstance(paquete.get(k), bool)}
    datos = datos_proyecto or {}
    for clave, campo in (("systemName", "system_name"), ("client", "cliente")):
        v = datos.get(campo)
        if not pkg.get(clave) and isinstance(v, str) and 0 < len(v) <= 200 and re.fullmatch(r"[A-Za-z0-9._\- ]+", v):
            pkg[clave] = v
    m = re.fullmatch(r"URS-([A-Za-z0-9._\-]{1,70})", seccion.get("code") if isinstance(seccion.get("code"), str) else "")
    suf = codigo_documento.sufijo(datos.get("codigo_sistema"), m.group(1) if m else "", pid, pkg.get("code"))
    codigo_documento.fijar_en_paquete(pkg, suf)
    codigo = codigo_documento.codigo("FRS", suf)
    owner = seccion.get("processOwner") if isinstance(seccion.get("processOwner"), str) else ""
    return {"codigo": codigo[:80], "version": "1.0", "fecha": f"{_MESES[ahora.month - 1]} {ahora.year}", "autor": usuario, "proceso_owner": owner,
            "package": pkg}


# ── Lector del FRS guardado (lo que el DS lee) ───────────────────────────────

_RE_ID_FRS = re.compile(r"FRS(?:-IF)?-\d{3,4}", re.ASCII)
_RE_GAMP = re.compile(r"GAMP\s*([345])\b", re.IGNORECASE)
_TITULOS_DESEMPENO = (_norm(TITULO_DESEMPENO), _norm("REQUERIMIENTOS DE DESEMPEÑO"))
GRUPO_INTERFACES = "Interfaces"


def frs_de_documento(doc) -> dict:
    """Lee el FRS guardado (el JSON, no el resumen del motor): {"codigo","version","gamp","requisitos": [{"id","clase","grupo","urs","texto","tipo",
    "criticidad","protocolo"}], "desempeno": [{"rotulo","objetivo","urs"}], "errores": [{"rotulo","comportamiento","notificacion"}], "grupos",
    "interfaces", "reglas": [{"rotulo","entradas","texto","resultado","urs","origen"}], "urs_logica_a_confirmar": [URS], "repetidos",
    "ignoradas"}. Lee los ids de «URS Origen» por patron (acepta « | » y «, »). Una fila de la tabla de
    requisitos sin un id valido no entra y se cuenta en `ignoradas`. El tipo de una interfaz queda vacio: su tabla no lo trae. No lanza."""
    salida = {"codigo": "", "version": "", "gamp": "", "requisitos": [], "desempeno": [], "errores": [], "grupos": [], "interfaces": [],
              "reglas": [], "urs_logica_a_confirmar": [], "repetidos": 0, "ignoradas": 0}
    if not isinstance(doc, dict):
        return salida
    try:
        d = doc.get("document") if isinstance(doc.get("document"), dict) else {}
        salida["codigo"], salida["version"] = _txt(d.get("code"))[:80], _txt(d.get("version"))[:20]
        m = _RE_GAMP.search(_txt(d.get("gampCategory")))
        salida["gamp"] = m.group(1) if m else ""
        vistos = set()
        for sec in doc.get("secciones") or []:
            if not isinstance(sec, dict) or sec.get("tipo") != "tabla" or not isinstance(sec.get("filas"), list):
                continue
            titulo = _norm(sec.get("titulo"))
            cols = [_norm(c) for c in sec.get("columnas") or [] if isinstance(c, str)]
            if titulo in (_norm(TITULO_FUNCIONALES), _norm(TITULO_INTERFAZ)) or (cols and cols[0] in ("frs-id", "frs-if-id")):
                _leer_requisitos(sec, salida, vistos)
            elif titulo in _TITULOS_DESEMPENO:
                for f in sec["filas"]:
                    if isinstance(f, list) and len(f) >= 2 and _txt(f[0]):
                        salida["desempeno"].append({"rotulo": _txt(f[0]), "objetivo": _txt(f[1]),
                                                    "urs": list(dict.fromkeys(fu_urs.RE_ID_URS.findall(_txt(f[2]).upper() if len(f) > 2 else "")))})
            elif titulo == _norm(TITULO_ERRORES):
                for f in sec["filas"]:
                    if isinstance(f, list) and len(f) >= 2 and _txt(f[0]):
                        salida["errores"].append({"rotulo": _txt(f[0]), "comportamiento": _txt(f[1]), "notificacion": _txt(f[2]) if len(f) > 2 else ""})
            elif titulo == _norm(TITULO_REGLAS):
                for f in sec["filas"]:
                    if isinstance(f, list) and len(f) >= 5 and _txt(f[2]):
                        salida["reglas"].append({"rotulo": _txt(f[0]), "entradas": _txt(f[1]), "texto": _txt(f[2]), "resultado": _txt(f[3]),
                                                 "urs": list(dict.fromkeys(fu_urs.RE_ID_URS.findall(_txt(f[4]).upper()))),
                                                 "origen": _txt(f[5]) if len(f) > 5 else ""})
            elif titulo == _norm(TITULO_LOGICA):
                for f in sec["filas"]:
                    if isinstance(f, list) and f:
                        salida["urs_logica_a_confirmar"] += [u for u in fu_urs.RE_ID_URS.findall(_txt(f[0]).upper())
                                                             if u not in salida["urs_logica_a_confirmar"]]
        salida["grupos"] = list(dict.fromkeys(r["grupo"] for r in salida["requisitos"] if r["clase"] == "funcional" and r["grupo"]))
        salida["interfaces"] = [r["id"] for r in salida["requisitos"] if r["clase"] == "interfaz"]
    except Exception:
        return {"codigo": "", "version": "", "gamp": "", "requisitos": [], "desempeno": [], "errores": [], "grupos": [], "interfaces": [],
                "reglas": [], "urs_logica_a_confirmar": [], "repetidos": 0, "ignoradas": 0}
    return salida


def _leer_requisitos(sec: dict, salida: dict, vistos: set) -> None:
    grupo = ""
    for f in sec["filas"]:
        if isinstance(f, dict) and "subheader" in f:
            grupo = _RE_PREFIJO_GRUPO.sub("", str(f["subheader"])).strip()
            continue
        if not isinstance(f, list) or not f:
            continue
        ident = _txt(f[0]).upper()
        if not _RE_ID_FRS.fullmatch(ident):
            salida["ignoradas"] += 1
            continue
        if ident in vistos:
            salida["repetidos"] += 1
            continue
        vistos.add(ident)
        es_if = ident.startswith("FRS-IF-")
        celda3 = _txt(f[3]) if len(f) > 3 else ""
        salida["requisitos"].append({
            "id": ident, "clase": "interfaz" if es_if else "funcional", "grupo": GRUPO_INTERFACES if es_if else grupo,
            "urs": list(dict.fromkeys(fu_urs.RE_ID_URS.findall(_txt(f[1]).upper() if len(f) > 1 else ""))),
            "texto": _txt(f[2]) if len(f) > 2 else "",
            "tipo": "" if es_if else (celda3.upper() if celda3.upper() in ("M", "D") else ""),
            "criticidad": _criticidad_de_celda(f[4]) if len(f) > 4 else "",
            "protocolo": "" if not es_if or _norm(celda3) == _norm(A_DEFINIR) else celda3})
