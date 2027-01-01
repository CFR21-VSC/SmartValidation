"""IRA: autoverificacion del documento armado, antes de guardarlo. Se usa con redactor_base_autoverificar.verificar (DECLARACION).

Recalcula puntajes, niveles, residual, profundidad, evidencia, filas y conteos desde el documento final y desde los componentes de la ficha
(`paquete`), sin las funciones del armador ni sus reglas: las de aca son una segunda escritura. Solo comparte con el la escala unica de
riesgo (riesgo.clasificar_riesgo) y los textos del catalogo, que son datos. Cada hallazgo es {codigo, donde}: `donde` es el codigo del
componente o un numero de seccion, nunca texto libre. Los hallazgos de CODIGOS no tienen «guardar igual» (CODIGOS_SIN_GUARDAR_IGUAL).
"""
import json
import os
import re

from . import redactor_base_autoverificar as ab, versiones

VERSION_VERIFICACION = "R-IRA-VER-0.1"
CODIGOS = ("ira_componente_omitido", "ira_componente_sobra", "ira_categoria_distinta", "ira_puntaje_distinto", "ira_motivo_distinto",
           "ira_texto_distinto", "ira_alcance_omitido", "ira_alcance_sobra", "ira_riesgo_alcance_distinto", "ira_profundidad_distinta",
           "ira_evidencia_distinta", "ira_criterio_distinto", "ira_resumen_distinto", "ira_conclusion_distinta", "ira_seccion_faltante",
           "ira_escala_distinta")
CODIGOS_SIN_GUARDAR_IGUAL = CODIGOS + ("autoverificacion_fallo",)
_AQUI = os.path.dirname(os.path.abspath(__file__))
_RUTA_CATALOGO = os.path.join(_AQUI, "redactor_ira_catalogo.json")
_ARCHIVOS = ("redactor_ira_reglas.py", "redactor_ira_faltantes.py", "redactor_ira_documento.py", "redactor_ira_autoverificar.py",
             "redactor_ira_catalogo.json")
_RE_COMP = re.compile(r"COMP-(?:SW|INF|SEC)-\d{2,4}", re.ASCII)
_NIVELES = ("ALTO", "MEDIO", "BAJO")
_GRUPO_NIVEL = (("aceptado", "BAJO"), ("al_verificar", "MEDIO"), ("no_aceptado", "ALTO"))
_ORDEN = ("software", "infraestructura", "seguridad")


def huella_verificacion() -> str:
    """Cubre las reglas, la puerta de faltantes, el armado, esta verificacion y el catalogo."""
    partes = []
    for nombre in _ARCHIVOS:
        with open(os.path.join(_AQUI, nombre), encoding="utf-8") as f:
            partes.append(f.read())
    return versiones.huella_texto("\0".join(partes))


def _catalogo() -> dict:
    with open(_RUTA_CATALOGO, encoding="utf-8") as f:
        return json.load(f)


def _esperado(paquete: dict, cat: dict) -> dict:
    """{codigo: lo que el documento tiene que decir de ese componente}, calculado aca desde los datos de la ficha."""
    clasificar = ab.riesgo().clasificar_riesgo
    out = {}
    for c in sorted(paquete["componentes"], key=lambda x: (_ORDEN.index(x["categoria"]), int(x["codigo"].rsplit("-", 1)[1]))):
        tipo = cat["tipos"][c["tipo"]]
        if c["guarda_datos_gxp"] == "si":
            s = {"no": 5, "si": 4}[paquete["restauracion"]]
        else:
            s = {"si": 3, "no": 2}[c["detiene_proceso"]]
        p, d = tipo["p"], 3
        pres = p - 1 if c["redundancia"] == "si" and p > 1 else p
        dres = {"aviso_automatico": 1, "revision_periodica": 2, "no_se_nota": 3}[c["deteccion_falla"]]
        inicial, residual = clasificar(s, p, d, "v2"), clasificar(s, pres, dres, "v2")
        niveles = {"BAJO": ("basica",), "MEDIO": ("basica", "estandar"), "ALTO": ("basica", "estandar", "exhaustiva")}[inicial["nivel"]]
        evidencia = [e for n in niveles for e in tipo["evidencia"][n]]
        evidencia += [tipo["evidencia_redundancia"]] if pres != p else []
        evidencia += [tipo["evidencia_deteccion"]] if dres != d else []
        out[c["codigo"]] = {"categoria": c["categoria"], "puntajes": {"S": s, "P": p, "D": d, "Pres": pres, "Dres": dres},
                            "motivo": next(x["motivo"] for x in cat["severidad"] if x["valor"] == s),
                            "nombre": c["nombre"], "rotulo": tipo["rotulo"],
                            "textos": [f"Versión: {c.get('version') or '—'} ·", f"Ubicación: {c.get('ubicacion') or '—'} ·",
                                       f"A cargo de: {cat['a_cargo'][c['a_cargo']]}", tipo["modo_de_falla"], tipo["efecto"]],
                            "indice": inicial["indice"], "nivel": inicial["nivel"], "nivel_residual": residual["nivel"],
                            "titulo": cat["textos"]["verificacion_nivel"].format(profundidad=cat["profundidades"][niveles[-1]]),
                            "evidencia": ["• " + e for e in evidencia]}
    return out


def _seccion(doc: dict, tipo: str, titulo: str = None):
    """(seccion, numero): las secciones del IRA van todas numeradas, de a una."""
    for n, s in enumerate(doc.get("secciones") or [], 1):
        if isinstance(s, dict) and s.get("tipo") == tipo and (titulo is None or s.get("titulo") == titulo):
            return s, n
    return None, 0


def _donde(ident, numero) -> str:
    return ident if isinstance(ident, str) and _RE_COMP.fullmatch(ident) else str(numero)


def _matriz(ctx) -> list:
    cat = _catalogo()
    esperado = _esperado(ctx["paquete"], cat)
    sec, numero = _seccion(ctx["doc"], "tabla-componentes-ira")
    if sec is None:
        return [("ira_seccion_faltante", "0")]
    out, vistos, categoria = [], set(), None
    rotulos = {v: k for k, v in cat["categorias"].items()}
    for f in sec.get("filas") or []:
        if "subheader" in f:
            categoria = rotulos.get(str(f["subheader"]).split(" ", 1)[-1])
            continue
        ident = f.get("id")
        e = esperado.get(ident)
        if e is None or ident in vistos:
            out.append(("ira_componente_sobra", _donde(ident, numero)))
            continue
        vistos.add(ident)
        if categoria != e["categoria"]:
            out.append(("ira_categoria_distinta", ident))
        if any(f.get(k) != v for k, v in e["puntajes"].items()):
            out.append(("ira_puntaje_distinto", ident))
        if f.get("motivoS") != e["motivo"]:
            out.append(("ira_motivo_distinto", ident))
        descripcion = str(f.get("descripcion") or "")
        if (f.get("componente") != e["nombre"] or f.get("tipo") != e["rotulo"] or f.get("tcIq") != "—"
                or any(t not in descripcion for t in e["textos"])):
            out.append(("ira_texto_distinto", ident))
    return out + [("ira_componente_omitido", i) for i in esperado if i not in vistos]


def _alcance(ctx) -> list:
    cat = _catalogo()
    esperado = _esperado(ctx["paquete"], cat)
    sec, numero = _seccion(ctx["doc"], "tabla-alcance-piq")
    if sec is None:
        return [("ira_seccion_faltante", "0")]
    out, vistos = [], set()
    for f in sec.get("filas") or []:
        ident = f.get("compId")
        e = esperado.get(ident)
        if e is None or ident in vistos:
            out.append(("ira_alcance_sobra", _donde(ident, numero)))
            continue
        vistos.add(ident)
        if f.get("ira") != e["indice"]:
            out.append(("ira_riesgo_alcance_distinto", ident))
        titulo, *lineas = str(f.get("verificacion") or "").split("\n")
        if titulo != e["titulo"]:
            out.append(("ira_profundidad_distinta", ident))
        if lineas != e["evidencia"]:
            out.append(("ira_evidencia_distinta", ident))
        if f.get("criterio") != cat["textos"]["criterio_evidencia"]:
            out.append(("ira_criterio_distinto", ident))
        if f.get("componente") != e["nombre"] or f.get("tcIq") != "—":
            out.append(("ira_texto_distinto", ident))
    return out + [("ira_alcance_omitido", i) for i in esperado if i not in vistos]


def _escala(ctx) -> list:
    documento = ctx["doc"].get("document") or {}
    return [] if documento.get("escalaRiesgo") == "v2" else [("ira_escala_distinta", "0")]


def _resumen(ctx) -> list:
    cat = _catalogo()
    esperado = list(_esperado(ctx["paquete"], cat).values())
    out = []
    por_categoria = [[e for e in esperado if e["categoria"] == k] for k in _ORDEN]
    declarado = (ctx["doc"].get("document") or {}).get("extras") or {}
    texto = f"{len(esperado)} (" + " / ".join(f"{len(g)} {cat['categorias'][k]}" for g, k in zip(por_categoria, _ORDEN)) + ")"
    if declarado.get("Componentes evaluados") != texto:
        out.append(("ira_resumen_distinto", "0"))
    sec, numero = _seccion(ctx["doc"], "tabla", cat["textos"]["seccion_resumen"])
    if sec is None:
        return out + [("ira_seccion_faltante", "0")]
    filas = [[str(c.get("text") if isinstance(c, dict) else c) for c in f] for f in sec.get("filas") or []]
    nombres = [cat["categorias"][k] for k in _ORDEN] + ["TOTAL"]
    reales = [[nombre, str(len(g))] + [str(sum(1 for e in g if e[clave] == n)) for clave in ("nivel", "nivel_residual") for n in _NIVELES]
              for nombre, g in zip(nombres, por_categoria + [esperado])]
    if filas != reales:
        out.append(("ira_resumen_distinto", str(numero)))
    return out


def _grupo_declarado(parrafo: str, textos: dict, total: int):
    """(grupo, [ids]) si el parrafo es la frase de un grupo, con su cantidad y su numero gramatical coherentes con los ids; si no, None."""
    for grupo, _nivel in _GRUPO_NIVEL:
        for plural, frase in enumerate(textos["grupos"][grupo]):
            cabeza, marca, cola = parrafo.partition(f" {frase}: ")
            if not marca:
                continue
            ids = _RE_COMP.findall(cola)
            sujeto = "El único componente evaluado" if total == 1 else f"{len(ids)} de los {total} componentes"
            if cabeza != sujeto or cola != ", ".join(ids) + "." or bool(plural) != (len(ids) > 1):
                return None
            return grupo, ids
    return None


def _conclusion(ctx) -> list:
    cat = _catalogo()
    textos = cat["textos"]
    esperado = _esperado(ctx["paquete"], cat)
    sec, numero = _seccion(ctx["doc"], "caja-conclusion")
    if sec is None:
        return [("ira_seccion_faltante", "0")]
    mal = [("ira_conclusion_distinta", str(numero))]
    parrafos = sec.get("parrafos") or []
    niveles = [e["nivel"] for e in esperado.values()]
    inicial = textos["conclusion_inicial"].format(total=len(esperado), alto=niveles.count("ALTO"), medio=niveles.count("MEDIO"),
                                                  bajo=niveles.count("BAJO"))
    if parrafos[:2] != [textos["criterio_aceptacion"], inicial]:
        return mal
    declarados = [_grupo_declarado(str(p), textos, len(esperado)) for p in parrafos[2:]]
    if any(d is None for d in declarados):
        return mal
    reales = [(g, [i for i, e in esperado.items() if e["nivel_residual"] == n]) for g, n in _GRUPO_NIVEL]
    return [] if declarados == [(g, ids) for g, ids in reales if ids] else mal


DECLARACION = ab.Declaracion(calculos=(_escala, _resumen, _conclusion), completitud=(_matriz, _alcance))
