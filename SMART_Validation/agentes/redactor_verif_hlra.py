"""Segunda lectura de los items del HLRA: lo que este tipo aporta al verificador interno (verificador_items).

Funciones puras sobre las filas del almacen y el paquete de fuentes; no tocan la base ni la red. El HLRA verifica solo las clases que
escribe el modelo (alcance, procesos, funciones y brechas): la estrategia y la conclusion las arma el codigo con plantilla.
Ningun resultado, error ni hallazgo copia texto de un item ni de una fuente: solo ids, conteos y codigos.

Lo que se le muestra al verificador es lo mismo que midio el banco de medicion: del item, su texto (el nombre de la funcion o del
proceso, la descripcion de la brecha); de cada fuente que el item cita, el nombre del item del manual con su detalle y sus citas
(o el valor de la ficha, o la descripcion del sistema). Solo las fuentes que el item cita, ninguna otra.
"""
import re

from . import config, lector_lecturas as ll, redactor_afirmaciones as af, redactor_base_almacen as alm, redactor_hlra_modelo as mod, redactor_urs_modelo as um, verificador_items as vi
from .redactor_base_perfil import Verificacion

AGENTE = "HLRA"
CLASES = ("alcance_incluido", "alcance_excluido", "proceso", "funcion", "brecha")      # estrategia y conclusion las arma el codigo
TIPICO = 20                                                  # items verificados en un HLRA corriente (para el estimado)
MAXIMO = sum(n for c, n in mod.TOPES.items() if c in CLASES)   # tope de items verificables de un HLRA (para el techo)


def texto_de_verificacion(fila: dict) -> str:
    """El texto del item que se le da a la segunda lectura (el vigente: si la persona lo edito, el editado)."""
    return str(fila.get("texto") or "")


def texto_visto(fila: dict) -> str:
    """El texto tal como lo ve el verificador (saneado): sobre este se miden los desplazamientos de los fragmentos."""
    return vi._san(texto_de_verificacion(fila))


def hash_texto(visto: str) -> str:
    return alm.huella_texto_visto(visto)


def _texto_de_origen(o, paquete: dict) -> str | None:
    """Nombre, detalle y citas del item del manual (o el valor de la ficha, la descripcion o el nombre del proceso). None si no existe."""
    try:
        if not isinstance(o, dict) or o.get("tipo") not in mod.TIPOS_ORIGEN_Q:
            return None
        cuerpo = mod._texto_del_origen(o, paquete)
        if o["tipo"] == "manual":
            cuerpo = (str(um._por_ref(paquete)[o["ref"]][1].get("nombre") or "") + " " + cuerpo).strip()
        return cuerpo if cuerpo and cuerpo.strip() else None
    except Exception:
        return None


def fuentes_de(fila: dict, paquete: dict) -> list:
    """Los textos de las fuentes que el item cita (sin repetir, en el orden en que las cita) y ninguna otra. Un origen que ya no
    existe en el paquete no aporta nada."""
    vistos, fuentes = set(), []
    for o in fila.get("origenes") or []:
        t = _texto_de_origen(o, paquete)
        if t is not None and t not in vistos:
            vistos.add(t)
            fuentes.append(t)
    return fuentes


def items(filas: list, paquete: dict) -> list:
    """[{"fila_id", "texto", "fuentes"}] de las filas de las clases verificables, en el orden recibido."""
    return [{"fila_id": f["id"], "texto": texto_de_verificacion(f), "fuentes": fuentes_de(f, paquete)}
            for f in filas if f.get("clase") in CLASES]


# ── Correccion propuesta por el codigo: la fuente candidata ──────────────────────────────────────────────────────────────

CANDIDATAS_MAX = 3
_FICHA_ROTULO = {"identificacion": "identificación", "proveedor": "proveedor", "instalacion": "instalación", "ia": "IA",
                 "mantenimiento": "estado de validación", "roles_usuarios": "roles", "interfaces": "interfaces", "procesos": "procesos"}


def _fragmentos(fila: dict) -> list:
    """Los fragmentos que el verificador marco, leidos del texto tal como lo vio (solo si el texto no cambio desde entonces)."""
    v = (fila.get("confirmado") or {}).get("_verif")
    if not isinstance(v, dict) or v.get("v") not in ("parcial", "no_sostenido") or not v.get("f"):
        return []
    visto = texto_visto(fila)
    if v.get("th") != hash_texto(visto):
        return []
    return [visto[i:f] for i, f in v["f"] if isinstance(i, int) and isinstance(f, int) and 0 <= i < f <= len(visto)]


def _rotulo(origen: dict, paquete: dict) -> str:
    if origen["tipo"] == "manual":
        d, i = um._por_ref(paquete)[origen["ref"]]
        return f"{d['codigo']}: {i.get('nombre') or origen['ref']}"
    if origen["tipo"] == "ficha":
        grupo = origen["ref"].partition(".")[0]
        return "Ficha: " + _FICHA_ROTULO.get(grupo, grupo)
    return "Descripción del sistema"


def _existe(origen: dict, paquete: dict) -> bool:
    """El origen existe en el paquete (mismo criterio que la verificacion de lo que escribe el modelo)."""
    if origen["tipo"] == "manual":
        return origen["ref"] in um._por_ref(paquete)
    if origen["tipo"] == "ficha":
        return um._valor_ficha(paquete.get("ficha") or {}, origen["ref"]) is not None
    return origen["tipo"] == "descripcion" and origen["ref"] == "D"


def candidatas(fila: dict, paquete: dict) -> list:
    """Hasta tres fuentes del paquete a las que pertenece el termino que el verificador marco (el termino de un item que otra fuente
    trae y ninguna de las que cita): [{"tipo", "ref", "rotulo"}]. Solo propone si el termino esta en una o dos fuentes; si esta en
    muchas es de uso corriente y no se propone nada. Una brecha solo cita items de manual. Sin fragmento marcado, o si el texto cambio
    desde la verificacion, no hay candidatas (la salida es corregir o quitar)."""
    try:
        origenes = [o_ for o_ in fila.get("origenes") or [] if isinstance(o_, dict)]
        vistos = {(o_.get("tipo"), o_.get("ref")) for o_ in origenes}
        out = []
        for frag in _fragmentos(fila):
            sumar, _ambiguo = mod.elementos_de_otra_fuente(frag, origenes, paquete)
            for tipo, ref in sumar:
                o_ = {"tipo": tipo, "ref": "D" if tipo == "descripcion" else ref}
                if (o_["tipo"], o_["ref"]) in vistos or (fila.get("clase") == "brecha" and tipo != "manual") or not _existe(o_, paquete):
                    continue
                vistos.add((o_["tipo"], o_["ref"]))
                out.append({**o_, "rotulo": _rotulo(o_, paquete)})
        return out[:CANDIDATAS_MAX]
    except Exception:
        return []


def agregar_origen(fila: dict, origen, paquete: dict):
    """Los origenes del item con la fuente elegida sumada, o None si no vale: tiene que ser una de las candidatas que calcula el codigo
    (no lo que mande el cliente), existir en el paquete, ser de un tipo valido y no pasar de ORIGENES_MAX."""
    if not isinstance(origen, dict) or set(origen) != {"tipo", "ref"} or origen["tipo"] not in mod.TIPOS_ORIGEN or not isinstance(origen["ref"], str):
        return None
    if not _existe(origen, paquete) or not any(c["tipo"] == origen["tipo"] and c["ref"] == origen["ref"] for c in candidatas(fila, paquete)):
        return None
    nuevos = [dict(x) for x in fila.get("origenes") or []] + [{"tipo": origen["tipo"], "ref": origen["ref"]}]
    return nuevos if mod._forma_origenes(nuevos) else None


def brecha_declarada(campos: dict, textos_origen) -> bool:
    """¿La brecha esta declarada en las fuentes? Si, cuando el modelo marco una contradiccion entre documentos o cuando alguna fuente
    que cita documenta una ausencia («no tiene…», «sin…», «carece de…») cuyo concepto comparte al menos dos raices de cinco letras con el
    titulo o con el control de la brecha. En cualquier otro caso la dedujo el modelo (inferida) y la persona tiene que confirmarla. Falla
    hacia preguntar: ante la duda es inferida."""
    if not isinstance(campos, dict):
        return False
    if campos.get("contradiccion") is True:
        return True
    claves = [af._troncos(af.tokens(af.norm(campos.get(k)))) for k in ("titulo", "control")]
    for base in textos_origen or []:
        for seg in re.split(r"[.;:,()\n]", af.norm(base)):
            for m in af._RE_AUSENCIA.finditer(seg):
                concepto = af._troncos(af.tokens(seg[m.end():])[:6])
                if concepto and any(len(concepto & propios) >= 2 for propios in claves):
                    return True
    return False


def es_inferida(fila: dict, paquete: dict) -> bool:
    """Una brecha es inferida cuando no esta declarada en las fuentes que cita (la decide el codigo, nunca el modelo). Las demas clases
    no se preguntan. Sin paquete no se sabe: se pregunta."""
    if fila.get("clase") != "brecha":
        return False
    campos = fila.get("campos") or {}
    try:
        return not brecha_declarada(campos, fuentes_de(fila, paquete) if paquete else [])
    except Exception:
        return True


def dependientes(fila: dict, filas: list) -> list:
    """Ids de las viñetas de estrategia que nombran a esta funcion o brecha (el texto lo arma el codigo con plantilla: se compara con
    el texto original). Si el item se descarta, esas viñetas hablarian de algo que ya no esta en el documento."""
    clase = fila.get("clase")
    if clase == "funcion":
        nombres = {fila.get("texto_original"), fila.get("texto")}
        tipos = [t for t in mod.PLANTILLAS_ESTRATEGIA if t != "cubrir_brecha"]
    elif clase == "brecha":
        nombres, tipos = {(fila.get("campos") or {}).get("titulo")}, ["cubrir_brecha"]
    else:
        return []
    esperados = {af.norm(mod.PLANTILLAS_ESTRATEGIA[t].format(n)) for t in tipos for n in nombres if isinstance(n, str) and n}
    return [f["id"] for f in filas if f.get("clase") == "estrategia" and af.norm(f.get("texto_original") or f.get("texto")) in esperados]


# ── Estimado de la segunda lectura ────────────────────────────────────────────────────────────────────────────────────

def _fuente_mas_larga(paquete: dict) -> int:
    """El largo de la fuente mas larga que un item puede citar (item del manual con detalle y citas, ficha o descripcion), tope del verificador."""
    largo = len(str(paquete.get("descripcion") or ""))
    try:
        for ref in um._por_ref(paquete):
            t = _texto_de_origen({"tipo": "manual", "ref": ref}, paquete)
            largo = max(largo, len(vi._san(t or "")))
    except Exception:
        pass
    return min(max(largo, 200), vi.FUENTE_MAX)


def _costo_de_items(n: int, por_item: int, modelo: str) -> tuple:
    """(estimado, techo, lotes) de verificar `n` items de `por_item` caracteres cada uno, en lotes de hasta LOTE_MAX."""
    estimado = techo = 0.0
    lotes = 0
    restantes = n
    while restantes > 0:
        k = min(restantes, vi.LOTE_MAX)
        restantes -= k
        lotes += 1
        c = ll.costos(vi.AGENTE, modelo, k * por_item)
        estimado += c["estimado_usd"]
        techo += c["techo_usd"]
    return estimado, techo, lotes


def estimar(paquete: dict, modelo_v=None, saldo_usd=None) -> dict:
    """Lo que cuesta la segunda lectura de un HLRA, para sumarlo al estimado y al maximo que confirma la persona. El estimado supone un
    HLRA corriente (TIPICO items); el techo, uno lleno (MAXIMO). Cada item pesa su texto (hasta LARGO_TEXTO) mas tres fuentes del largo de la
    mas larga del paquete (ORIGENES_MAX). Una sola cuenta: la misma de la reserva por lote del trabajador."""
    modelo_v = modelo_v or config.modelo_de(vi.AGENTE)
    if modelo_v not in config.MODELOS:
        raise ValueError("modelo no permitido")
    por_item = mod.LARGO_TEXTO[1] + mod.ORIGENES_MAX * _fuente_mas_larga(paquete)
    est, _t, lotes = _costo_de_items(TIPICO, por_item, modelo_v)
    _e, techo, _l = _costo_de_items(MAXIMO, por_item, modelo_v)
    return {"estimado_usd": round(est, 4), "techo_usd": round(techo, 4), "lotes": lotes, "items_estimados": TIPICO}


VERIFICACION = Verificacion(agente=AGENTE, clases=CLASES, items=items, dependientes=dependientes, es_inferida=es_inferida,
                            candidatas=candidatas, agregar_origen=agregar_origen,
                            tipico=TIPICO, maximo=MAXIMO, estimar=estimar)
