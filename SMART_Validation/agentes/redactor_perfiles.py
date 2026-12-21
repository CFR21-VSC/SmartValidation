"""Registro cerrado de los perfiles de redactor. Un perfil que no esta registrado no se puede usar (las rutas y el trabajador lo
traducen a `tipo_no_disponible`)."""
import threading

from . import config
from .redactor_base_perfil import RE_NOMBRE_CAMPO, TIPOS, CampoConfirmar, Perfil

_PERFILES: dict = {}
_cerrojo = threading.Lock()


def _validar(perfil) -> None:
    if not isinstance(perfil, Perfil):
        raise ValueError("perfil")
    if perfil.tipo not in TIPOS:
        raise ValueError("tipo")
    if perfil.agente not in config.MODELO_POR_AGENTE:
        raise ValueError("agente")
    campos = list(perfil.campos_item)
    try:
        campos += list(perfil.campos_documento({}))
    except Exception:
        pass       # los campos de documento que dependen del paquete se validan al pedirlos
    nombres = []
    for c in campos:
        if not isinstance(c, CampoConfirmar) or not RE_NOMBRE_CAMPO.fullmatch(c.nombre) or c.tipo not in ("opcion", "entero"):
            raise ValueError("campo")
        nombres.append(c.nombre)
    if len(set(nombres)) != len(nombres):
        raise ValueError("campo_repetido")


def registrar(perfil) -> None:
    _validar(perfil)
    with _cerrojo:
        _PERFILES[perfil.tipo] = perfil


def perfil_de(tipo: str) -> Perfil:
    """KeyError si el tipo no esta registrado."""
    with _cerrojo:
        return _PERFILES[tipo]


def registrados() -> tuple:
    with _cerrojo:
        return tuple(t for t in TIPOS if t in _PERFILES)


def olvidar(tipo: str) -> None:
    """Solo para pruebas: saca un perfil del registro."""
    with _cerrojo:
        _PERFILES.pop(tipo, None)


def cargar_por_defecto() -> None:
    from . import redactor_perfil_hlra, redactor_perfil_urs
    registrar(redactor_perfil_urs.PERFIL)
    registrar(redactor_perfil_hlra.PERFIL)
