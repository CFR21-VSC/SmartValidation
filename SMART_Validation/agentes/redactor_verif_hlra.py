"""Segunda lectura de los items del HLRA: lo que este tipo aporta al verificador interno (verificador_items).

Funciones puras sobre las filas del almacen y el paquete de fuentes; no tocan la base ni la red. El HLRA verifica solo las clases que
escribe el modelo (alcance, procesos, funciones y brechas): la estrategia y la conclusion las arma el codigo con plantilla.
Ningun resultado, error ni hallazgo copia texto de un item ni de una fuente: solo ids, conteos y codigos.

Lo que se le muestra al verificador es lo mismo que midio el banco de medicion: del item, su texto (el nombre de la funcion o del
proceso, la descripcion de la brecha); de cada fuente que el item cita, el nombre del item del manual con su detalle y sus citas
(o el valor de la ficha, o la descripcion del sistema). Solo las fuentes que el item cita, ninguna otra.
"""
import hashlib

from . import redactor_hlra_modelo as mod, redactor_urs_modelo as um, verificador_items as vi
from .redactor_base_perfil import Verificacion

AGENTE = "HLRA"
CLASES = ("alcance_incluido", "alcance_excluido", "proceso", "funcion", "brecha")      # estrategia y conclusion las arma el codigo
TIPICO = 20                                                  # items verificados en un HLRA corriente (para el estimado)
MAXIMO = sum(n for c, n in mod.TOPES.items() if c in CLASES)   # tope de items verificables de un HLRA (para el techo)
# Causas extra de un item sin verificar que no son del nucleo (viven en `_verif.c`, el nucleo no cambia).
CAUSAS_EXTRA = ("lote_invalido", "apagado")
CAUSAS_REINTENTABLES = ("tope", "error_proveedor", "respuesta_invalida", "apagado")   # las que «Verificar lo pendiente» vuelve a intentar


def texto_de_verificacion(fila: dict) -> str:
    """El texto del item que se le da a la segunda lectura (el vigente: si la persona lo edito, el editado)."""
    return str(fila.get("texto") or "")


def texto_visto(fila: dict) -> str:
    """El texto tal como lo ve el verificador (saneado): sobre este se miden los desplazamientos de los fragmentos."""
    return vi._san(texto_de_verificacion(fila))


def hash_texto(visto: str) -> str:
    return hashlib.sha256(visto.encode("utf-8")).hexdigest()[:16]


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


VERIFICACION = Verificacion(agente=AGENTE, clases=CLASES, items=items, tipico=TIPICO, maximo=MAXIMO)
