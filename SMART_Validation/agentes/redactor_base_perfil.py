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
DECISIONES_CONOCIDAS = ("aceptar", "editar", "descartar", "fuera_alcance", "pendiente")   # las que el almacen sabe aplicar
MAX_ELEMENTOS_MULTIPLE = 100       # tope de elementos de un valor de lista
TEXTO_MAX_DEFECTO, TEXTO_MAX_TOPE = 300, 2000


class ErrorPerfil(ValueError):
    """`codigo` cerrado; el mensaje nunca repite texto recibido."""

    def __init__(self, codigo: str):
        super().__init__(codigo)
        self.codigo = codigo


@dataclass(frozen=True)
class CampoConfirmar:
    """Un dato que la persona confirma en el servidor. `opciones` es una tupla fija o una funcion `opciones(paquete)` que da la lista
    viva (ids de URS, de FRS, de componentes...): sin paquete una lista viva no vale (falla cerrada). Con `multiple` el valor es
    una lista sin repetidos y cada elemento tiene que estar entre las opciones."""
    nombre: str
    rotulo: str
    tipo: str                      # "opcion" | "entero"
    opciones: object = ()          # tipo "opcion": tupla de str o callable(paquete) -> tupla de str
    minimo: int | None = None      # tipo "entero": rango incluido
    maximo: int | None = None
    clases: tuple = ()             # solo campos de item: a que clases de item se exige ((): a todas)
    multiple: bool = False         # tipo "opcion": el valor es una lista de opciones
    mensaje: str = ""              # texto del 400 cuando el valor no vale (vacio: el generico con el rotulo)
    exige_campo: str = ""          # solo campos de item: se exige unicamente si `campos[exige_campo]` es un texto no vacio ("": siempre)

    @property
    def dinamico(self) -> bool:
        return callable(self.opciones)

    def opciones_de(self, paquete=None) -> tuple:
        """Las opciones vigentes. Una lista viva sin paquete, que falla o que no es una lista de str da (): nada vale."""
        if not callable(self.opciones):
            return tuple(self.opciones)
        if paquete is None:
            return ()
        try:
            r = self.opciones(paquete)
        except Exception:
            return ()
        return tuple(r) if isinstance(r, (list, tuple)) and all(isinstance(x, str) for x in r) else ()

    def valido(self, valor, paquete=None) -> bool:
        if self.tipo == "opcion":
            opciones = self.opciones_de(paquete)
            if self.multiple:
                return (isinstance(valor, list) and 1 <= len(valor) <= MAX_ELEMENTOS_MULTIPLE and len(set(map(str, valor))) == len(valor)
                        and all(isinstance(v, str) and v in opciones for v in valor))
            return isinstance(valor, str) and valor in opciones
        if self.tipo == "entero":
            if isinstance(valor, bool) or not isinstance(valor, int):
                return False
            return (self.minimo is None or valor >= self.minimo) and (self.maximo is None or valor <= self.maximo)
        return False

    def se_exige_a(self, clase, campos=None) -> bool:
        if self.clases and clase not in self.clases:
            return False
        if not self.exige_campo:
            return True
        valor = campos.get(self.exige_campo) if isinstance(campos, dict) else None
        return isinstance(valor, str) and bool(valor.strip())

    def publico(self, paquete=None) -> dict:
        return {"nombre": self.nombre, "rotulo": self.rotulo, "tipo": self.tipo, "opciones": list(self.opciones_de(paquete)),
                "minimo": self.minimo, "maximo": self.maximo, "clases": list(self.clases), "multiple": self.multiple,
                "exige_campo": self.exige_campo}


@dataclass(frozen=True)
class Verificacion:
    """Lo que un tipo de documento aporta a la segunda lectura de sus items (el verificador interno). Funciones puras, sin base ni red.
    `agente`: nombre del interruptor (config.AGENTES_VERIFICABLES). `clases`: las clases de item que se verifican (el resto lo arma el
    codigo con plantilla). `items(filas, paquete) -> [{"fila_id", "texto", "fuentes": [str]}]`: solo filas de `clases`; la fila que no
    se puede armar (sin fuentes) sale con `fuentes` vacio y la base la deja sin verificar. `dependientes(fila, filas) -> [fila_id]`:
    filas que dependen de esta y se descartan con ella. `es_inferida(fila, paquete) -> bool`: la brecha la dedujo el modelo y no
    esta declarada en las fuentes (se pregunta). `candidatas(fila, paquete) -> [{"tipo","ref","rotulo"}]` y
    `agregar_origen(fila, origen, paquete) -> [origenes]|None`: la correccion que propone el codigo. `tipico`/`maximo`: items por
    documento para el estimado y para el techo. `estimar`: lo que cuesta la segunda lectura de un documento, calculado con el paquete real."""
    agente: str
    clases: tuple
    items: Callable
    dependientes: Callable = lambda fila, filas: []
    es_inferida: Callable = lambda fila, paquete: False
    candidatas: Callable = lambda fila, paquete: []
    agregar_origen: Callable = lambda fila, origen, paquete: None
    tipico: int = 20
    maximo: int = 60
    estimar: Callable = None       # (paquete, modelo_verificador, saldo_usd) -> {"estimado_usd", "techo_usd", "lotes", "items_estimados"}; None = no suma costo


@dataclass(frozen=True)
class Derivado:
    """Una clase de item cuyo texto arma el codigo con los demas items (p. ej. la conclusion del HLRA): lo que se muestra y se guarda
    siempre sale de los items vigentes. `calcular(filas, paquete)` -> {"texto", "origenes"}; `huella(filas)` -> str: cambia cuando cambia
    el conjunto de items que ese texto nombra (la usa la persona al editarlo para saber despues si quedo desactualizado)."""
    clase: str
    calcular: Callable
    huella: Callable


_TODAS = {"3": "si", "4": "si", "5": "si"}
MATRIZ_APLICA = {"URS": dict(_TODAS), "HLRA": dict(_TODAS), "RA": dict(_TODAS), "IRA": dict(_TODAS), "VP": dict(_TODAS),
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


def _sin_cambio(items, paquete=None):
    return items


def _sin_repesca(filas, paquete, tandas):
    """Sin repesca: lo que el modelo no devolvio no se vuelve a pedir."""
    return []


def _sin_vinculos(vinculos, previas=()):
    """Lo que no se vincula a otra fila se conserva: (items a conservar, cambios de filas, fusionados)."""
    return [v["item"] for v in vinculos or []], [], 0


def _sin_anotacion(tanda, paquete, previas=()):
    """Ninguna fila de otra tanda cambia por haberse redactado esta."""
    return []


def _sin_segunda_busqueda(filas, paquete, plan, hechas):
    return []


def _sin_descartes_anotados(filas, progreso) -> list:
    return []


def _nada_que_retirar(filas):
    return []


def _paquete_igual(paquete, trabajo):
    return paquete


def _sin_fusion(items, previas=(), paquete=None):
    """Nada se fusiona con las filas de otras tandas: (items, [], 0)."""
    return list(items), [], 0


@dataclass(frozen=True)
class Perfil:
    tipo: str
    agente: str                    # clave de config/bitacora/gasto ("redactor_urs")
    documento: str                 # doc_type guardado
    modos: tuple = ("nuevo",)
    decisiones: tuple = ("aceptar", "editar", "descartar", "pendiente")
    documentos_arriba: tuple = ()          # tipos de `documents` que lee; su revision se guarda en el trabajo
    frenan_al_guardar: tuple = ()          # subconjunto: si cambio, guardar -> 409 desactualizado
    documentos_vecinos: tuple = ()         # tipos de abajo que solo se miran para avisar
    razon_cambio: str = "documento_cambio"
    razon_aprobado: str = "documento_aprobado"
    texto_max: int = TEXTO_MAX_DEFECTO     # largo maximo de un texto editado por la persona (el minimo es el de la base)
    largos: dict | None = None             # {clase: (minimo, maximo)} del texto de cada clase; la pantalla lo muestra y valida con estos numeros
    mensajes: dict | None = None           # textos propios que pisan los de la base ({codigo: "texto con {doc}"}); None = los de la base
    campos_item: tuple = ()                # tuple[CampoConfirmar]
    confirmar_sueltos: tuple = ()          # nombres de campos_item que la ruta de revision acepta tambien sueltos en el cuerpo (alias URS)
    campos_editables: tuple = ()           # nombres de campos de texto de `campos` que la persona puede corregir al editar (lista cerrada)
    verificar_campos_editados: Callable = _ninguno    # (campos, item, tanda, paquete) -> motivo|None
    campos_documento: Callable = _sin_campos    # (paquete) -> tuple[CampoConfirmar]
    aplica: Callable = _aplica_por_defecto      # (gamp, hlra) -> dict como aplica_por_categoria
    fuentes: Callable = _ninguno           # (db, pid, documentos_motor) -> {"ok","faltantes","avisos","paquete"}
    base_de: Callable = _ninguno           # (S, db, pid, modo) -> (base|None, codigo_error|None)
    tandas: Callable = _ninguno            # (paquete, existentes|None) -> list de tandas
    verificar_particion: Callable = _ninguno
    texto_sistema: Callable = _ninguno
    esquema_salida: Callable = _ninguno
    texto_sistema_calificado: Callable | None = None   # () -> str que se suma a las instrucciones con varios procesos (None = no hay)
    esquema_calificado: Callable | None = None         # () -> esquema con varios procesos (None = el de siempre)
    mensaje_usuario: Callable = _ninguno   # (tanda, paquete) -> str
    estimar: Callable = _ninguno           # (paquete, tandas, modelo, saldo_usd) -> dict
    verificar: Callable = _ninguno         # (texto, tanda, paquete) -> {"forma_ok","items","documento","descartados"}
    redactar_tanda: Callable = _ninguno    # (tanda, paquete, proveedor, *, modelo, tope_usd, reloj) -> dict
    verificar_texto_editado: Callable = _ninguno   # (texto, item, tanda, paquete) -> motivo|None
    repetidos: Callable = _ninguno         # (items, previos, existentes, previas=filas de las otras tandas) -> (items, {motivo: n})
    vincular: Callable = _sin_vinculos     # (vinculos, filas de otras tandas) -> (items a conservar, [(id de fila, campos nuevos)], fusionados)
    fusionar: Callable = _sin_fusion       # (items, filas de otras tandas, paquete=) -> (items a conservar, [(id de fila, campos[, origenes, texto])], fusionados)
    motivo_fusion: str = "duplicado"       # con que motivo se cuentan los que `fusionar` unio
    anotar_tanda: Callable = _sin_anotacion   # (tanda redactada, paquete, filas de otras tandas) -> [(id de fila, campos nuevos)]
    anotar_descartes: Callable = _sin_descartes_anotados   # (filas del trabajo, progreso) -> [(id de fila, campos nuevos)]
    # busqueda optativa tras las repescas: (filas, paquete, plan, tandas hechas) -> tandas con `modo` (si no entran en el gasto o fallan,
    # el trabajo termina igual)
    segunda_busqueda: Callable = _sin_segunda_busqueda
    retirar: Callable = _nada_que_retirar  # (filas del trabajo) -> [(id de fila, motivo)] que otra tanda dejo sin objeto
    paquete_de_correccion: Callable = _paquete_igual      # (paquete, trabajo) -> lo que ven las correcciones de fila al guardar
    repesca: Callable = _sin_repesca       # (filas del trabajo, paquete, tandas del plan) -> tandas nuevas para lo que quedo sin cubrir ([] = nada)
    rondas_repesca: int = 1               # cuantas veces como maximo se vuelve a pedir lo que quedo sin cubrir en un trabajo
    repesca_informada: Callable | None = None   # (filas, paquete, plan, progreso, ronda) -> tandas; reemplaza a `repesca`
    marcadores: Callable | None = None     # (filas, paquete, plan, tandas hechas) -> items que se suman al terminar la repesca
    enriquecer: Callable = _sin_cambio     # (items, paquete) -> items
    campos_de_item: Callable = _ninguno    # (item) -> dict validado para campos_json; ErrorPerfil si no vale
    fila_publica: Callable = _ninguno      # (item, paquete|None) -> dict que viaja al navegador
    armar: Callable = _ninguno             # (items, paquete, *, inventario, base, meta, confirmaciones) -> {"documento","ids"}
    cobertura: Callable = _ninguno         # (items, paquete) -> dict
    meta_de: Callable = None               # (documentos, pid, usuario, datos_proyecto, ahora) -> portada de un documento nuevo
    versiones_vigentes: Callable = _ninguno    # () -> {"instrucciones": {...}, "verificacion": {...}}
    citas: object = None                   # modulo de las citas a otro documento guardado (con_revision, pendientes, asentar); None = no hay
    avisos_de_paquete: object = None       # callable(paquete) -> [codigos] que no frenan: lo que no se pudo controlar
    avisos_cruzados: object = None         # callable(meta {tipo: {rev,estado,actualizado_en}|None|{ambiguo}}) -> [codigos]; mira documento + vecinos
    autoverificacion: object = None        # Declaracion de redactor_base_autoverificar: lo que este tipo aporta a la autoverificacion (None = solo las genericas)
    verificacion: object = None            # Verificacion: lo que este tipo aporta a la segunda lectura de items (None = no se verifica)
    residual: object = None                # modulo con la segunda lectura obligatoria de residuales (marcar, armar_lote, verificar_lote...); None = no hay
    consolidacion: object = None           # modulo que lee el documento entero al final (partes, verificar_lote, aplicar, hallazgos, hecha); None = no hay
    rehacer: object = None                 # modulo con lo que se rehace de lo que senala la consolidacion (exige `consolidacion`); None = no
    coherencia: object = None              # modulo con la lectura final de cada fila en su estado final (pendientes, armar_lote, aplicar...); None = no hay
    derivado: object = None                # Derivado: una clase de item que arma el codigo con los otros (None = ninguna)
    usa_propuesta_doc: bool = False        # el guardado le pasa a `armar` lo que propuso el modelo a nivel documento (kw `propuesta`)
