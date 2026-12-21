"""Contrato del perfil de un redactor: lo que cada tipo de documento aporta a la base comun.

La base (almacen, trabajador, rutas, guardado) llama a un `Perfil` y nunca conoce un tipo en particular. El perfil es un conjunto de
funciones puras y de datos; no toca la base ni la red. Los errores llevan un codigo cerrado y nunca repiten texto recibido.

Item canonico (lo que circula entre perfil, almacen y rutas):
  {"id", "tanda", "orden", "clase", "grupo", "texto", "origenes": [{"tipo", "ref"}], "campos": {...}, "estado",
   "confirmado": {...}, "doc_id"}
(el almacen agrega "texto_original", "editado", "decidido_por" y "decidido_en" al leerlo).
"""
import re
from dataclasses import dataclass
from typing import Callable

from . import config

TIPOS = config.TIPOS_REDACTOR
RE_NOMBRE_CAMPO = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,30}")
_CATEGORIAS = ("3", "4", "5")


class ErrorPerfil(ValueError):
    """`codigo` cerrado; el mensaje nunca repite texto recibido."""

    def __init__(self, codigo: str):
        super().__init__(codigo)
        self.codigo = codigo


@dataclass(frozen=True)
class CampoConfirmar:
    nombre: str
    rotulo: str
    tipo: str                      # "opcion" | "entero"
    opciones: tuple = ()           # tipo "opcion": valores permitidos (str)
    minimo: int | None = None      # tipo "entero": rango incluido
    maximo: int | None = None
    clases: tuple = ()             # solo campos de item: a que clases de item se exige ((): a todas)

    def valido(self, valor) -> bool:
        if self.tipo == "opcion":
            return isinstance(valor, str) and valor in self.opciones
        if self.tipo == "entero":
            if isinstance(valor, bool) or not isinstance(valor, int):
                return False
            return (self.minimo is None or valor >= self.minimo) and (self.maximo is None or valor <= self.maximo)
        return False

    def se_exige_a(self, clase) -> bool:
        return not self.clases or clase in self.clases

    def publico(self) -> dict:
        return {"nombre": self.nombre, "rotulo": self.rotulo, "tipo": self.tipo, "opciones": list(self.opciones),
                "minimo": self.minimo, "maximo": self.maximo, "clases": list(self.clases)}


_TODAS = {"3": "si", "4": "si", "5": "si"}
MATRIZ_APLICA = {"URS": dict(_TODAS), "HLRA": dict(_TODAS), "RA": dict(_TODAS), "IRA": dict(_TODAS),
                 "FRS": {"3": "no", "4": "si", "5": "si"}, "DS": {"3": "no", "4": "opcional", "5": "si"}}


def aplica_por_categoria(tipo: str, gamp) -> dict:
    """{"valor": si|opcional|no|desconocido, "motivo": siempre|categoria|categoria_sin_decidir} segun la categoria GAMP."""
    fila = MATRIZ_APLICA.get(tipo)
    if fila is None:
        return {"valor": "desconocido", "motivo": "categoria_sin_decidir"}
    if len(set(fila.values())) == 1:
        return {"valor": next(iter(fila.values())), "motivo": "siempre"}
    cat = str(gamp).strip() if gamp is not None else ""
    if cat not in fila:
        return {"valor": "desconocido", "motivo": "categoria_sin_decidir"}
    return {"valor": fila[cat], "motivo": "categoria"}


def _sin_campos(paquete=None) -> tuple:
    return ()


def _aplica_por_defecto(gamp, hlra=None) -> dict:
    return {"valor": "desconocido", "motivo": "categoria_sin_decidir"}


def _ninguno(*_a, **_k):
    raise NotImplementedError


def _sin_avisos(meta) -> list:
    return []


def _sin_cambio(items, paquete=None):
    return items


@dataclass(frozen=True)
class Perfil:
    tipo: str
    agente: str                    # clave de config/bitacora/gasto ("redactor_urs")
    documento: str                 # doc_type guardado
    modos: tuple = ("nuevo",)
    una_tanda: bool = False
    decisiones: tuple = ("aceptar", "editar", "descartar", "pendiente")
    documentos_arriba: tuple = ()          # tipos de `documents` que lee; su revision se guarda en el trabajo
    frenan_al_guardar: tuple = ()          # subconjunto: si cambio, guardar -> 409 desactualizado
    documentos_vecinos: tuple = ()         # tipos de abajo que solo se miran para avisar
    razon_cambio: str = "documento_cambio"
    razon_aprobado: str = "documento_aprobado"
    campos_item: tuple = ()                # tuple[CampoConfirmar]
    confirmar_sueltos: tuple = ()          # nombres de campos_item que la ruta de revision acepta tambien sueltos en el cuerpo (alias URS)
    campos_documento: Callable = _sin_campos    # (paquete) -> tuple[CampoConfirmar]
    aplica: Callable = _aplica_por_defecto      # (gamp, hlra) -> dict como aplica_por_categoria
    fuentes: Callable = _ninguno           # (db, pid, documentos_motor) -> {"ok","faltantes","avisos","paquete"}
    base_de: Callable = _ninguno           # (S, db, pid, modo) -> (base|None, codigo_error|None)
    tandas: Callable = _ninguno            # (paquete, existentes|None) -> list de tandas
    verificar_particion: Callable = _ninguno
    texto_sistema: Callable = _ninguno
    esquema_salida: Callable = _ninguno
    mensaje_usuario: Callable = _ninguno   # (tanda, paquete) -> str
    estimar: Callable = _ninguno           # (paquete, tandas, modelo, saldo_usd) -> dict
    verificar: Callable = _ninguno         # (texto, tanda, paquete) -> {"forma_ok","items","documento","descartados"}
    redactar_tanda: Callable = _ninguno    # (tanda, paquete, proveedor, *, modelo, tope_usd, reloj) -> dict
    verificar_texto_editado: Callable = _ninguno   # (texto, item, tanda, paquete) -> motivo|None
    repetidos: Callable = _ninguno         # (items, previos, existentes) -> (items, {motivo: n})
    enriquecer: Callable = _sin_cambio     # (items, paquete) -> items
    campos_de_item: Callable = _ninguno    # (item) -> dict validado para campos_json; ErrorPerfil si no vale
    fila_publica: Callable = _ninguno      # (item, paquete|None) -> dict que viaja al navegador
    armar: Callable = _ninguno             # (items, paquete, *, inventario, base, meta, confirmaciones) -> {"documento","ids"}
    cobertura: Callable = _ninguno         # (items, paquete) -> dict
    meta_de: Callable = None               # (documentos, pid, usuario, datos_proyecto, ahora) -> portada de un documento nuevo
    avisos_cruzados: Callable = _sin_avisos    # (meta) -> list de codigos
    versiones_vigentes: Callable = _ninguno    # () -> {"instrucciones": {...}, "verificacion": {...}}
    avisos_cruzados: object = None         # callable(meta {tipo: {rev,estado,actualizado_en}|None|{ambiguo}}) -> [codigos]; mira documento + vecinos
    usa_propuesta_doc: bool = False        # el guardado le pasa a `armar` lo que propuso el modelo a nivel documento (kw `propuesta`)
