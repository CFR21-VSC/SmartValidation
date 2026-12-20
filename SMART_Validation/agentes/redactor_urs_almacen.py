"""Almacen del redactor de URS: fachada sobre el almacen comun (redactor_base_almacen) con el tipo fijo «URS» y los requisitos planos
de la primera version.

Mantiene los nombres y las firmas de siempre (trabajos, propuestas de requisitos, decisiones de tipo y criticidad, libro de reservas);
cada funcion convierte entre el requisito plano y el item canonico del almacen comun (ver redactor_perfil_urs) y delega. Las tablas
son las genericas `redactor_trabajos`, `redactor_items` y `redactor_reservas`; las `redactor_urs_*` viejas quedan sin uso.
Nada de este modulo imprime ni audita texto libre; los errores llevan un codigo cerrado.
"""
import json  # noqa: F401  (se re-exporta a quien lo pidiera por este modulo)

from . import redactor_base_almacen as base, redactor_perfil_urs as pu
from .lector_lecturas import ErrorLectura, _es_violacion_unica, tope_usd  # noqa: F401  (mismo tope del proyecto)
from .redactor_base_almacen import (ACTIVOS, CONTINUABLES, LIMITE_DEFECTO, LIMITE_MAX, MAX_LISTA, RE_ID, TEXTO_MAX, TEXTO_MIN,  # noqa: F401
                                    VENCE_EN_CURSO_S, VENCE_RESERVA_S, ErrorRedactor, cerrar_reserva, desencolar, en_curso_de, finalizar,
                                    gasto, gasto_proyecto_total, guardar_avance, latido, pedir_cancelacion, recuperar_al_arrancar,
                                    refrescar_reserva, reencolar, reservar, reservas_abiertas, reservas_de_tanda, situacion,
                                    legado_disponible, tabla_disponible, tomar_siguiente, usuario_de, vencer_colgados)

AGENTE = base.AGENTE_URS
TIPO = "URS"
ESTADOS = base.ESTADOS
DECISIONES = pu.PERFIL.decisiones
ESTADOS_PROPUESTA = base.ESTADOS_ITEM
MODOS = base.MODOS
TIPOS = ("M", "D")
CRITICIDADES = ("CRITICO", "ALTO", "MEDIO")
crear_tablas = base.crear_tablas
migrar_desde_urs = base.migrar_desde_urs
DDL_LEGADO_URS = base.DDL_LEGADO_URS


# ── Trabajos ────────────────────────────────────────────────────────────────

def crear(db, project_id, *, clave: str, huella_fuentes: str, modo: str, base_rev, modelo: str, versiones: dict, plan: list,
          estimado_usd: float, techo_usd: float, usuario: str, revisiones=None) -> str:
    return base.crear(db, project_id, tipo=TIPO, clave=clave, huella_fuentes=huella_fuentes, modo=modo, base_rev=base_rev,
                      modelo=modelo, versiones=versiones, plan=plan, estimado_usd=estimado_usd, techo_usd=techo_usd,
                      usuario=usuario, revisiones=revisiones)


def obtener(db, project_id, trabajo_id):
    t = base.obtener(db, project_id, trabajo_id)
    return t if t is not None and t["tipo"] == TIPO else None


def listar(db, project_id, limite=MAX_LISTA) -> list:
    return base.listar(db, project_id, limite, tipo=TIPO)


def buscar_por_clave(db, project_id, clave: str, estados: tuple):
    return base.buscar_por_clave(db, project_id, TIPO, clave, estados)


# ── Propuesta de requisitos ─────────────────────────────────────────────────

def agregar_propuestas(db, trabajo_id, project_id, tanda_id: str, requisitos: list, duenio=None) -> bool:
    return base.agregar_items(db, trabajo_id, project_id, tanda_id, [pu.a_item(r) for r in requisitos], duenio)


def filas_de(db, trabajo_id) -> list:
    return [pu.a_plano(i) for i in base.filas_de(db, trabajo_id)]


def propuesta(db, project_id, trabajo_id, *, grupo=None, tanda=None, desde=0, limite=LIMITE_DEFECTO) -> dict:
    p = base.propuesta(db, pu.PERFIL, project_id, trabajo_id, grupo=grupo, tanda=tanda, desde=desde, limite=limite)
    p = {k: v for k, v in p.items() if k not in ("confirmaciones", "propuesta_doc")}
    p["filas"] = [pu.a_plano(i) for i in p["filas"]]
    return p


def pendientes_de_confirmar(db, trabajo_id) -> dict:
    return base.pendientes_de_confirmar(db, pu.PERFIL, trabajo_id)


def huella_revision(db, trabajo_id) -> str:
    return base.huella_revision(db, pu.PERFIL, trabajo_id)


def decidir(db, project_id, trabajo_id, ids: list, datos: dict, usuario: str) -> int:
    """Aplica una decision a los requisitos `ids`. aceptar, editar y fuera_alcance exigen tipo y criticidad confirmados (del cuerpo
    o ya guardados): todo o nada."""
    if (not isinstance(datos, dict) or not set(datos) <= {"decision", "texto", "tipo", "criticidad"}
            or datos.get("decision") not in DECISIONES):
        raise ErrorRedactor("decision", "La decisión no es válida.", estado=400, campo="decision")
    if not isinstance(ids, list) or not ids or any(not isinstance(i, str) or RE_ID.fullmatch(i) is None for i in ids) \
            or len(set(ids)) != len(ids):
        raise ErrorRedactor("ids", "Los requisitos elegidos no son válidos.", estado=400, campo="ids")
    if datos.get("tipo") is not None and datos["tipo"] not in TIPOS:
        raise ErrorRedactor("tipo", "El tipo no es válido.", estado=400, campo="tipo")
    if datos.get("criticidad") is not None and datos["criticidad"] not in CRITICIDADES:
        raise ErrorRedactor("criticidad", "La criticidad no es válida.", estado=400, campo="criticidad")
    nuevo = {k: datos[k] for k in ("decision", "texto") if k in datos}
    confirmar = {k: datos[k] for k in ("tipo", "criticidad") if datos.get(k) is not None}
    if confirmar:
        nuevo["confirmar"] = confirmar
    t = base.obtener(db, project_id, trabajo_id)
    if t is not None and t["tipo"] != TIPO:
        return 0
    return base.decidir(db, pu.PERFIL, project_id, trabajo_id, ids, nuevo, usuario)


def marcar_guardado(db, trabajo_id, *, rev: int, ids: dict) -> bool:
    """Marca el trabajo como guardado (una sola vez) y anota el id URS de cada fila. False si ya estaba guardado."""
    return base.marcar_guardado(db, trabajo_id, rev=rev, ids=ids)
