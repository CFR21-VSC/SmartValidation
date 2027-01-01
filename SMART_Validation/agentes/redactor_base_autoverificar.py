"""Redactores: autoverificacion determinista y obligatoria del documento armado, antes de guardarlo (comun a todos los perfiles).

Se llama desde redactor_base_guardar despues de `armar` y antes de escribir. Recalcula todo desde el documento FINAL y desde las
fuentes (el paquete y los documentos guardados del proyecto); no reutiliza las funciones con que el armador calculo cada dato. Si
encuentra algo, el documento NO se guarda: la ruta responde 422 `autoverificacion` con una lista de {codigo, donde}. `donde` es un id,
un numero de seccion o «seccion N fila K»: nunca texto del documento.

Comprobaciones: (1) estructura, (2) numeracion y menciones, (3) ids con formato, sin duplicados, en secuencia desde el inventario y sin
chocar con los que ya existian, (4) referencias a ids que existen (y estan en alcance si el perfil lo declara), (5) afirmaciones con un
numero comparadas con el recuento real, (6) calculos y herencias, (7) frases prohibidas y normas fuera del catalogo, (8) nada de lo que esta
en alcance queda fuera en silencio. Lo especifico de cada tipo lo aporta el perfil como datos (`Declaracion`), sin ramas por tipo aca.

Las comprobaciones genericas viven en analytics-service/app/autoverificacion.py (funciones puras que tambien usa el analisis del motor).
"""
import copy
import importlib
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import redactor_base_almacen as alm, redactor_hlra_documento as _hd

MAX_HALLAZGOS = 200
CLAVE_ACEPTADOS = "autoverificacion_aceptada"     # hallazgos que la persona decidio guardar igual (se ven despues en el analisis del motor)
_RE_CORRECCION = re.compile(r"[A-Za-z0-9 ×=.,/\-]{1,40}")
_RE_ID = re.compile(r"(?<![A-Za-z0-9])((?:URS-NF|URS|FRS-IF|FRS|RA|TC-IQ|TC-OQ|TC-PQ|COMP-SW|COMP-INF|COMP-SEC|COMP|FC|GAP)-\d{2,4})(?![A-Za-z0-9])")


def generico():
    """El modulo de comprobaciones genericas del motor, cargado como lo hace el HLRA con riesgo.py (una sola vez)."""
    _hd._motor()
    return importlib.import_module("smart_motor_hlra.autoverificacion")


def riesgo():
    _hd._motor()
    return importlib.import_module("smart_motor_hlra.riesgo")


@dataclass(frozen=True)
class Afirmacion:
    """Una frase con numeros que el armador escribe. `patron`: regex cuyos grupos son lo que la frase afirma; `recuento(ctx, seccion)`:
    la tupla con lo que de verdad hay (mismo orden que los grupos; un grupo opcional ausente es None). Se compara texto contra texto."""
    codigo: str
    patron: str
    recuento: Callable
    corregible: bool = True         # False si la cifra es un valor regulatorio (categoria, criticidad, severidad): nunca se corrige sola


@dataclass(frozen=True)
class Declaracion:
    """Lo que un tipo de documento aporta a la autoverificacion."""
    prefijos: tuple = ()            # ids que el documento crea: (prefijo, inicio|None). None = desde nextId del inventario
    refs: dict = field(default_factory=dict)       # familia de id citable -> tipo de documento guardado donde se define (None = en este mismo)
    afirmaciones: tuple = ()        # tuple[Afirmacion]
    calculos: tuple = ()            # callables ctx -> [(codigo, donde)]: valores derivados recalculados
    completitud: tuple = ()         # callables ctx -> [(codigo, donde)]: nada en alcance queda fuera en silencio
    menciones: tuple = ()           # ((regex con un grupo numerico, titulo esperado de la seccion),) para «seccion N» de un texto fijo
    ignorables: tuple = ()          # regex de textos fijos con digitos que NO son afirmaciones (solo para la prueba de «frases sin declarar»)
    cita: object = None             # redactor_afirmaciones.Cita: como se leen y se agregan las fuentes de un item (la correccion de cita_incompleta)
    items: Callable | None = None   # (fila, clave, valor, paquete) -> bool: valida un paso ("item", fila_id, clave, valor); None = ningun paso item vale
    filas: Callable | None = None   # (filas, ref, clave, valor, paquete) -> filas|None: pasos "item" que cambian la lista (quitar, sumar, vincular)
    ids_propios: Callable | None = None     # doc -> ids que el documento define y `ids_definidos` del motor no ve (filas-objeto, como las del FMEA del RA)


def _h(codigo, donde):
    return {"codigo": codigo, "donde": str(donde)}


def _num(ident: str) -> int:
    return int(ident.rsplit("-", 1)[1])


def ids_de_familia(doc: dict, familia: str) -> list:
    """Ids DEFINIDOS por el documento (primera celda de las tablas, `id` de las tarjetas) de una familia (URS / URS-NF / FRS / FRS-IF / FC / GAP)."""
    g = generico()
    return [i.upper() for i, _c, _k in g.ids_definidos(doc) if g.familia_de(i.upper()) == familia]


def _secuencia(decl_prefijo, nuevos: list, inventario: dict) -> list:
    prefijo, inicio = decl_prefijo
    out = []
    ent = (inventario or {}).get(prefijo) if isinstance(inventario, dict) else None
    existentes = {_num(x) for x in (ent or {}).get("existing") or [] if isinstance(x, str) and re.fullmatch(r"[A-Z-]+-\d+", x)}
    if inicio is None:
        nxt = (ent or {}).get("nextId")
        m = re.fullmatch(re.escape(prefijo) + r"-(\d{1,5})", nxt if isinstance(nxt, str) else "")
        if not m:
            return [_h("inventario_invalido", prefijo)]
        n = int(m.group(1))
    else:
        n, existentes = inicio, set()
    for ident in sorted(nuevos, key=_num):
        while n in existentes:
            n += 1
        if _num(ident) != n:
            out.append(_h("id_secuencia", ident))
            break
        n += 1
    return out


def _ids_citados_con_donde(g, doc):
    return g.ids_citados(doc)


def autoverificar(perfil, documento, **kw) -> list:
    """Lista de {"codigo", "donde"} (vacia si el documento esta bien). Nunca lanza: una falla de la propia verificacion es un hallazgo
    `autoverificacion_fallo` (se frena el guardado: ante la duda no se escribe)."""
    return verificar(perfil, documento, **kw)[0]


def verificar(perfil, documento, *, paquete=None, inventario=None, base=None, items=None, ids=None, documentos=None, confirmaciones=None,
              verificado=False):
    """(hallazgos, correcciones). correcciones: {(codigo, donde): {"a": valor correcto, "aplicar": [pasos]}} solo donde el codigo calcula
    una correccion determinista; los valores regulatorios nunca tienen. Nunca lanza."""
    decl = getattr(perfil, "autoverificacion", None)
    try:
        hallazgos, fixes = _autoverificar(decl, documento, paquete or {}, inventario or {}, base, items or [], ids or {}, documentos or {},
                                          confirmaciones or {})
        if getattr(perfil, "verificacion", None) is not None:       # solo los tipos con segunda lectura (HLRA): URS y FRS no cambian
            clases = tuple(perfil.verificacion.clases) if verificado else ()      # el trabajo hizo la segunda lectura: lo que entra sin veredicto se frena
            hallazgos = _sumar_verificacion(list(hallazgos), hallazgos_de_verificacion(items or [], clases))
        return hallazgos, fixes
    except Exception as e:      # noqa: BLE001
        print(f"[REDACTOR] la autoverificacion fallo ({type(e).__name__})")
        return [_h("autoverificacion_fallo", "0")], {}


RECORTADOS = "hallazgos_recortados"      # hay mas hallazgos que el tope: el recorte se muestra y se reconoce como cualquier otro


def _sumar_verificacion(cuerpo: list, verifs: list) -> list:
    """Los hallazgos de la segunda lectura no se recortan nunca en silencio: tienen lugar antes que el resto, y si algo no entra (de
    cualquier tipo) queda un hallazgo `hallazgos_recortados` que la persona tiene que ver y reconocer, para que el guardado no de por
    «todo reconocido» una lista incompleta."""
    marca = {"codigo": RECORTADOS, "donde": "0"}
    recortado = any(h["codigo"] == RECORTADOS for h in cuerpo)
    cuerpo = [h for h in cuerpo if h["codigo"] != RECORTADOS]
    if recortado or len(cuerpo) + len(verifs) > MAX_HALLAZGOS:
        verifs = verifs[:MAX_HALLAZGOS - 1]
        return cuerpo[:MAX_HALLAZGOS - 1 - len(verifs)] + verifs + [marca]
    return cuerpo + verifs


_CODIGO_DE_VEREDICTO = {"parcial": "verif_parcial", "no_sostenido": "verif_no_sostenido", "sin_verificar": "verif_sin_verificar"}


def hallazgos_de_verificacion(items, clases=()) -> list:
    """Un hallazgo por cada item que entra al documento con un veredicto de la segunda lectura que nadie decidio: `verif_parcial`,
    `verif_no_sostenido` o `verif_sin_verificar`, con `donde` = el id del item (nunca su texto). Un item con decision registrada
    (`_verif.d`) no aparece. Un item de una de las `clases` verificables que entra sin ningun veredicto produce `verif_sin_verificar` (el
    trabajo hacia la segunda lectura: nada entra sin veredicto vigente ni decision). Sin correccion propuesta: se decide en la pantalla de
    revision o se guarda igual con esa lista exacta."""
    out = []
    for f in items or []:
        if not isinstance(f, dict) or f.get("estado") not in ("aceptado", "editado", "fuera_alcance"):
            continue
        v = (f.get("confirmado") or {}).get("_verif")
        if not isinstance(v, dict) and f.get("clase") in clases:
            out.append(_h("verif_sin_verificar", f["id"]))
            continue
        if isinstance(v, dict) and alm.texto_cambio(f):      # el veredicto es de otro texto: ya no vale (se vuelve a verificar o se decide)
            out.append(_h("verif_sin_verificar", f["id"]))
            continue
        if not isinstance(v, dict) or v.get("d"):
            continue
        codigo = _CODIGO_DE_VEREDICTO.get(v.get("v"))
        if codigo:
            out.append(_h(codigo, f["id"]))
    return out


def aplicar_origenes(filas: list, pasos: list, paquete: dict, perfil, cache=None) -> list:
    """Copia de las filas del trabajo con las fuentes que los pasos ("origen", fila_id, tipo, ref) suman a cada item; las filas que se pasan
    no se tocan y lo que se guarda en el trabajo no cambia: la correccion vale solo para armar y verificar el documento. Cada paso se
    vuelve a validar aca con el paquete del propio proyecto, sin confiar en quien lo calculo: la fila existe, el tipo es valido para ese item,
    la fuente existe en el paquete, no esta ya citada (ni heredada), cabe en el tope y trae algo de lo que a la fila le falta. Un paso que
    no valida se omite (el hallazgo sigue). Tampoco se aplica una fuente que es postura de un punto abierto de las filas ni un paso de otro proceso.
    `cache`: el de la verificacion (las raices de cada unidad se calculan una vez). Nunca lanza."""
    from . import redactor_afirmaciones as af
    cfg = getattr(getattr(perfil, "autoverificacion", None), "cita", None)
    nuevas = [dict(f) for f in filas or []]
    if cfg is None:
        return nuevas
    por_id = {f.get("id"): f for f in nuevas if isinstance(f, dict)}
    cache = {} if cache is None else cache
    en_punto = af.origenes_en_punto(nuevas)
    for p in pasos or []:
        try:
            if not (isinstance(p, tuple) and len(p) == 4 and p[0] == "origen" and isinstance(p[2], str) and isinstance(p[3], str)):
                continue
            _o, fid, tipo, ref = p
            fila = por_id.get(fid)
            if fila is None or tipo not in cfg.tipos_de(fila):
                continue
            existentes = [o for o in fila.get("origenes") or [] if isinstance(o, dict)]
            if (tipo, ref) in {(o.get("tipo"), o.get("ref")) for o in existentes} | set(cfg.ya_citados(fila, paquete)):
                continue
            if len(existentes) + 1 > cfg.maximo_de(fila):
                continue
            if not any(u["tipo"] == tipo and u["ref"] == ref for u in af._unidades_con_texto(cache, cfg, paquete)):
                continue        # la fuente no existe en el paquete de este proyecto
            if not af.origen_aporta(fila, tipo, ref, paquete, cfg, cache, en_punto):
                continue
            fila["origenes"] = existentes + [{"tipo": tipo, "ref": ref}]
        except Exception:      # noqa: BLE001 - un paso que no se puede validar no se aplica
            continue
    return nuevas


CLAVES_ITEM = ("S", "P", "D", "Pres", "Dres", "urs", "control", "mitigacion")
_CLAVES_CONFIRMADAS = CLAVES_ITEM[:5]       # van a `confirmado` de la fila
_CLAVES_EDITABLES = ("control", "mitigacion")    # van a `confirmado["campos"]`, donde quedan vigentes por encima de lo propuesto; `urs`, a `campos`


def aplicar_items(filas: list, pasos: list, paquete: dict, perfil) -> list:
    """Copia de las filas con los pasos ("item", fila_id, clave, valor) aplicados: S, P, D, Pres y Dres van a `confirmado`; control y mitigacion, a
    `confirmado["campos"]` (lo vigente: una edicion previa de la persona no tapa la correccion); urs, a `campos`. Las filas que se pasan no se tocan y lo guardado en el trabajo no cambia: vale solo para armar y verificar.
    Cada paso lo valida el perfil (`autoverificacion.items`, con el paquete del propio proyecto): sin validador, o si no valida, se omite
    (el hallazgo sigue). Un paso que cambia la lista (quitar, sumar o vincular filas) lo resuelve `autoverificacion.filas`. Nunca lanza."""
    nuevas = [dict(f) for f in filas or [] if isinstance(f, dict)]
    decl = getattr(perfil, "autoverificacion", None)
    valida, de_lista = getattr(decl, "items", None), getattr(decl, "filas", None)
    if valida is None and de_lista is None:
        return nuevas
    por_id = {f.get("id"): f for f in nuevas}
    for p in pasos or []:
        try:
            if not (isinstance(p, tuple) and len(p) == 4 and p[0] == "item" and isinstance(p[2], str)):
                continue
            _i, fid, clave, valor = p
            if de_lista is not None:
                cambiadas = de_lista(nuevas, fid, clave, valor, paquete)
                if cambiadas is not None:
                    nuevas = list(cambiadas)
                    por_id = {f.get("id"): f for f in nuevas}
                    continue
            if valida is None or clave not in CLAVES_ITEM:
                continue
            fila = por_id.get(fid)
            if fila is None or valida(fila, clave, valor, paquete) is not True:
                continue
            if clave in _CLAVES_EDITABLES:
                conf = fila.get("confirmado") if isinstance(fila.get("confirmado"), dict) else {}
                fila["confirmado"] = {**conf, "campos": {**(conf.get("campos") if isinstance(conf.get("campos"), dict) else {}), clave: valor}}
                continue
            donde = "confirmado" if clave in _CLAVES_CONFIRMADAS else "campos"
            fila[donde] = {**(fila.get(donde) if isinstance(fila.get(donde), dict) else {}), clave: valor}
        except Exception:      # noqa: BLE001 - un paso que no se puede validar no se aplica
            continue
    return nuevas


def aplicar_correcciones(documento: dict, correcciones: list) -> dict:
    """Copia del documento con los pasos aplicados. Paso ("texto", viejo, nuevo): toda cadena igual a `viejo` pasa a `nuevo`;
    ("campo", tipo_de_seccion, clave, nuevo): esa clave de las secciones de ese tipo; ("fila", id, columna, nuevo): la celda de esa
    columna de la fila cuyo primer texto es ese id (solo esa fila)."""
    doc = copy.deepcopy(documento)
    textos = {p[1]: p[2] for c in correcciones for p in c["aplicar"] if p[0] == "texto"}
    campos = [p for c in correcciones for p in c["aplicar"] if p[0] == "campo"]
    filas = {p[1]: p for c in correcciones for p in c["aplicar"] if p[0] == "fila"}      # ("fila", id de la fila, columna, texto nuevo de esa celda)

    def rec(x, prof=0):
        if prof > 12:
            return x
        if isinstance(x, str):
            return textos.get(x, x)
        if isinstance(x, dict):
            for k in list(x):
                x[k] = rec(x[k], prof + 1)
            for _t, tipo, clave, nuevo in campos:
                if x.get("tipo") == tipo and clave in x:
                    x[clave] = nuevo
            return x
        if isinstance(x, list):
            if filas and x and isinstance(x[0], (str, dict)):
                p = filas.get(str(x[0].get("text") if isinstance(x[0], dict) else x[0]).strip().upper())
                if p and len(x) > p[2]:
                    x = list(x)
                    x[p[2]] = ({**x[p[2]], "text": p[3]} if isinstance(x[p[2]], dict) else p[3])
                    return [v if i == p[2] else rec(v, prof + 1) for i, v in enumerate(x)]
            return [rec(v, prof + 1) for v in x]
        return x
    return rec(doc)


CODIGOS_DE_CONTENIDO = frozenset(("norma_no_tabulada", "norma_punto_inexistente", "texto_basura", "marca_sin_resolver", "frase_prohibida",
                                  "id_formato"))


def _vaciar(x, viejas: set, prof: int = 0):
    """Copia de `x` donde toda cadena que esta en `viejas` queda vacia."""
    if prof > 14:
        return x
    if isinstance(x, str):
        return "" if x in viejas else x
    if isinstance(x, dict):
        return {k: (v if k in ("tipo", "titulo") else _vaciar(v, viejas, prof + 1)) for k, v in x.items()}   # el titulo da el numero de seccion del hallazgo
    if isinstance(x, list):
        return [_vaciar(v, viejas, prof + 1) for v in x]
    return x


def _autoverificar(decl, doc, paquete, inventario, base, items, ids, documentos, confirmaciones) -> list:
    g = generico()
    fixes = {}
    ctx = {"doc": doc, "paquete": paquete, "inventario": inventario, "base": base, "items": items, "ids": ids, "documentos": documentos,
           "confirmaciones": confirmaciones, "g": g, "fixes": fixes}
    out = []
    # genericas (1, 2, 3 formato, 7); lo que el documento base ya traia no se le imputa a este armado
    ajenos = {k: v for k, v in documentos.items() if isinstance(v, dict)}
    if isinstance(base, dict):
        previos = {(h["codigo"], h["donde"]) for h in g.verificar_documento(base, documentos=ajenos)}
        # Los hallazgos de contenido (normas, basura, marcas, frases, formato de id) se descuentan por el texto: toda cadena que el
        # documento base ya traia se vacia antes de verificar, asi un problema viejo no tapa uno nuevo de la misma tabla ni se corre
        # de seccion cuando se inserta una tabla en el medio.
        viejas = set(g._cadenas(base))
        sin_lo_previo = _vaciar(doc, viejas)
        out += [h for h in g.verificar_documento(sin_lo_previo, documentos=ajenos) if h["codigo"] in CODIGOS_DE_CONTENIDO]
        out += [h for h in g.verificar_documento(doc, documentos=ajenos)
                if h["codigo"] not in CODIGOS_DE_CONTENIDO and (h["codigo"], h["donde"]) not in previos]
    else:
        out += g.verificar_documento(doc, documentos=ajenos)
    if decl is None:
        return _cerrar(out, fixes, g, doc)
    definidos = {i.upper() for i, _c, _k in g.ids_definidos(doc)} | _propios(decl, doc)
    previos_ids = {i.upper() for i, _c, _k in g.ids_definidos(base)} if isinstance(base, dict) else set()
    # 3. ids: duplicados en todo el documento, secuencia desde el inventario, sin chocar con los existentes
    for pref in decl.prefijos:
        fam = pref[0]
        todos = ids_de_familia(doc, fam)
        previos_f = [i.upper() for i, _c, _k in g.ids_definidos(base)] if isinstance(base, dict) else []
        for ident in sorted({x for x in todos if todos.count(x) > 1 and todos.count(x) > previos_f.count(x)}):
            out.append(_h("id_duplicado", ident))
        nuevos = sorted({x for x in todos if x not in previos_ids}, key=_num)
        existentes = {x.upper() for x in ((inventario.get(fam) or {}).get("existing") or []) if isinstance(x, str)} - previos_ids
        for ident in nuevos:
            if ident in existentes:
                out.append(_h("id_preexistente", ident))
        out += _secuencia(pref, [x for x in nuevos if x not in existentes], inventario)
    asignados = {v.upper() for v in ids.values() if isinstance(v, str)}
    for ident in sorted(asignados - definidos):
        out.append(_h("id_asignado_ausente", ident))
    familias_nuevas = {p[0] for p in decl.prefijos}
    for ident in sorted(x for x in definidos - previos_ids if g.familia_de(x) in familias_nuevas and x not in asignados and not isinstance(base, dict)):
        out.append(_h("id_sin_item", ident))
    # 4. referencias
    out += _referencias(decl, ctx, definidos)
    # 2. menciones con titulo (solo en un documento nuevo: el texto de un base no es de este armado)
    if base is None:
        titulos = g.titulos_numerados(doc)
        for patron, titulo in decl.menciones:
            for sec, cont, _n in g._con_portada(doc):
                for t in g._cadenas(sec):
                    for m in re.finditer(patron, t):
                        n = int(m.group(1))
                        if g._norm(titulos.get(n)) != g._norm(titulo):
                            out.append(_h("mencion_seccion_otro_titulo", f"{cont} -> {n}"))
                            otros = [k for k, v in titulos.items() if g._norm(v) == g._norm(titulo)]
                            if len(otros) == 1:
                                for cod in ("mencion_seccion_otro_titulo",) + (() if n in titulos else ("mencion_seccion_inexistente",)):
                                    _fijar(fixes, (cod, f"{cont} -> {n}"), str(otros[0]), t, m.span(1), str(otros[0]))
    # 5. afirmaciones
    for a in decl.afirmaciones:
        rx = re.compile(a.patron)
        for sec, cont, _n in g._con_portada(doc):
            for t in g._cadenas(sec):
                for m in rx.finditer(t):
                    esperado = tuple(None if v is None else str(v) for v in a.recuento(ctx, sec))
                    if tuple(m.groups()) != esperado:
                        out.append(_h(a.codigo, cont))
                        if a.corregible and all((e is None) == (v is None) for e, v in zip(esperado, m.groups())):
                            _fijar_grupos(fixes, (a.codigo, str(cont)), t, m, esperado)
    # 6 y 8. calculos y completitud que declara el perfil; lo previo de un documento base queda intacto
    for fn in tuple(decl.calculos) + tuple(decl.completitud):
        out += [_h(c, d) for c, d in fn(ctx)]
    if isinstance(base, dict):
        out += _base_intacta(g, base, doc)
    vistos, unicos = set(), []
    for h in out:
        k = (h["codigo"], h["donde"])
        if k not in vistos:
            vistos.add(k)
            unicos.append(h)
    return _cerrar(unicos, fixes, g, doc)


def _propios(decl, doc) -> set:
    """Los ids que el perfil declara definidos por el documento aunque el motor no los vea (se usan para asignados y referencias)."""
    fn = getattr(decl, "ids_propios", None)
    return {str(i).upper() for i in fn(doc)} if fn is not None else set()


def _cerrar(hallazgos: list, fixes: dict, g, doc) -> tuple:
    """Recorta, suma las correcciones de las menciones genericas y deja solo las de hallazgos que existen."""
    try:
        _fix_menciones(g, doc, fixes)
    except Exception:      # noqa: BLE001 - sin correccion propuesta, el hallazgo igual se informa
        pass
    if len(hallazgos) > MAX_HALLAZGOS:      # el recorte no es silencioso: queda un hallazgo que lo dice
        hallazgos = hallazgos[:MAX_HALLAZGOS - 1] + [{"codigo": RECORTADOS, "donde": "0"}]
    claves = {(h["codigo"], h["donde"]) for h in hallazgos}
    return hallazgos, {k: v for k, v in fixes.items() if k in claves and _RE_CORRECCION.fullmatch(v["a"])}


def _fijar(fixes: dict, clave: tuple, a: str, texto: str, span: tuple, nuevo: str) -> None:
    f = fixes.setdefault(clave, {"a": a, "aplicar": []})
    f["aplicar"].append(("texto", texto, texto[:span[0]] + nuevo + texto[span[1]:]))


def _fijar_grupos(fixes: dict, clave: tuple, texto: str, m, esperado: tuple) -> None:
    nuevo = texto
    for i in range(len(esperado), 0, -1):
        if esperado[i - 1] is not None and m.group(i) is not None:
            a, b = m.span(i)
            nuevo = nuevo[:a] + esperado[i - 1] + nuevo[b:]
    f = fixes.setdefault(clave, {"a": " / ".join(e for e in esperado if e is not None), "aplicar": []})
    f["aplicar"].append(("texto", texto, nuevo))


def _fix_menciones(g, doc: dict, fixes: dict) -> None:
    """«sección N» a una sección que no existe o que tiene otro titulo: si el titulo que dice el texto es el de UNA sola seccion, el numero
    correcto es ese. Si no hay una sola, no se propone nada."""
    titulos = g.titulos_numerados(doc)
    for s, cont, _n in g._con_portada(doc):
        for t in g._cadenas(s):
            for m in g._RE_MENCION.finditer(t[:20000]):
                if (m.group("doc") or "").upper() not in ("", str(doc.get("type") or "").upper()):
                    continue
                n = int(m.group("n"))
                citado = g._RE_TITULO_CITADO.match(m.group("resto") or "")
                if not citado or (n in titulos and g._norm(citado.group(1)) == g._norm(titulos[n])):
                    continue
                otros = [k for k, v in titulos.items() if g._norm(v) == g._norm(citado.group(1))]
                if len(otros) == 1:
                    for cod in ("mencion_seccion_otro_titulo",) + (() if n in titulos else ("mencion_seccion_inexistente",)):
                        _fijar(fixes, (cod, f"{cont} -> {n}"), str(otros[0]), t, m.span("n"), str(otros[0]))


def _referencias(decl, ctx, definidos) -> list:
    g, doc, documentos = ctx["g"], ctx["doc"], ctx["documentos"]
    out, vistos = [], set()
    universos = {}
    for fam, tipo in decl.refs.items():
        if tipo is None:
            universos[fam] = set(definidos)
        else:
            guardado = documentos.get(tipo)
            universos[fam] = definidos | ({i.upper() for i, _c, _k in g.ids_definidos(guardado)} if isinstance(guardado, dict) else set())
    for ident, cont in g.ids_citados(doc):
        fam = g.familia_de(ident)
        if fam in universos and ident not in universos[fam] and ident not in vistos:
            vistos.add(ident)
            out.append(_h("ref_inexistente", ident))
    return out


def _base_intacta(g, base: dict, doc: dict) -> list:
    """Todo id que ya estaba en el documento base sigue con su fila exacta."""
    def filas(d):
        r = {}
        for s in d.get("secciones") or []:
            if isinstance(s, dict):
                for f in s.get("filas") or []:
                    if isinstance(f, list) and f and g._RE_PARECE_ID.match(g._texto_celda(f[0])):
                        r[g._texto_celda(f[0]).upper()] = f
        return r
    antes, despues = filas(base), filas(doc)
    return [_h("fila_previa_alterada", i) for i, f in antes.items() if despues.get(i) != f]


# ── apoyo para las pruebas: numeros de los textos fijos que ninguna afirmacion declara ──────────────────────────

_RE_NEUTRO = [re.compile(p) for p in (
    r"\b4159/\d{4}\b",
    r"(?<![A-Za-z0-9])(?:URS-NF|URS|FRS-IF|FRS|RA|TC-IQ|TC-OQ|TC-PQ|COMP|FC|GAP)-\d{2,4}", r"\b\d+\.\d+\b", r"§\s*\d+", r"\bv\d+(?:\.\d+)*",
    r"GAMP\s*\d", r"\b(?:19|20)\d{2}\b", r"\b4159/\d{4}\b", r"\b21 CFR\b|\bPart 11\b|\bAnnex 11\b|\bICH Q9\b|\bR1\b", r"\d+\.ª|\d+da\b", r"#[0-9A-Fa-f]{6}",
    r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-\d{2,4}\b", r"\bv\d+\b", r"[Ss]ección \d+", r"\bPto\.\s*\d+", r"Anexo \d+", r"pág\. \d+", r"§\s*\d+(?:\.\d+)*", r"\bP\d+\b", r"\bQ\d+\b", r"\bPage \d+", r"^\d{1,2}$", r"\bOQ\b|\bIQ\b|\bPQ\b")]


def numeros_sin_declarar(doc: dict, decl: Declaracion, textos_usuario: Optional[list] = None, base: Optional[dict] = None) -> list:
    """[(seccion, texto)] de cada cadena del documento que tiene un digito que no es un id, un «N.M», una norma, una version ni un ano, que no
    contiene texto del usuario y que ninguna afirmacion del perfil (ni sus `ignorables`) declara. Una frase nueva con un numero aparece aca."""
    g = generico()
    usuario = [g._norm(t)[:25] for t in (textos_usuario or []) if isinstance(t, str) and t.strip()]
    declaradas = [re.compile(a.patron) for a in decl.afirmaciones] + [re.compile(p) for p in decl.ignorables]
    previas = set(g._cadenas(base)) if isinstance(base, dict) else set()
    out = []
    for sec, cont, _n in g._con_portada(doc):
        for t in g._cadenas(sec):
            if t in previas:
                continue
            if not any(c.isdigit() for c in t) or any(u and u in g._norm(t) for u in usuario):
                continue
            resto = t
            for rx in _RE_NEUTRO:
                resto = rx.sub(" ", resto)
            if not any(c.isdigit() for c in resto):
                continue
            if any(d.search(t) for d in declaradas):
                continue
            out.append((cont, t))
    return out
