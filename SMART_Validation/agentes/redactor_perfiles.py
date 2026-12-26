"""Registro cerrado de los perfiles de redactor. Un perfil que no esta registrado no se puede usar (las rutas y el trabajador lo
traducen a `tipo_no_disponible`)."""
import threading

from . import config
from .redactor_base_perfil import (DECISIONES_CONOCIDAS, RE_NOMBRE_CAMPO, TEXTO_MAX_TOPE, TIPOS, CampoConfirmar, Perfil, Verificacion)

_PERFILES: dict = {}
_cerrojo = threading.Lock()


def _validar(perfil) -> None:
    if not isinstance(perfil, Perfil):
        raise ValueError("perfil")
    if perfil.tipo not in TIPOS:
        raise ValueError("tipo")
    if perfil.agente not in config.MODELO_POR_AGENTE:
        raise ValueError("agente")
    if (not isinstance(perfil.decisiones, tuple) or not perfil.decisiones or len(set(perfil.decisiones)) != len(perfil.decisiones)
            or any(d not in DECISIONES_CONOCIDAS for d in perfil.decisiones)):
        raise ValueError("decisiones")
    if not set(perfil.frenan_al_guardar) <= set(perfil.documentos_arriba):
        raise ValueError("frenan")
    if isinstance(perfil.texto_max, bool) or not isinstance(perfil.texto_max, int) or not 20 < perfil.texto_max <= TEXTO_MAX_TOPE:
        raise ValueError("texto_max")
    if perfil.largos is not None:
        if not isinstance(perfil.largos, dict) or any(
                not isinstance(c, str) or not isinstance(r, tuple) or len(r) != 2 or any(isinstance(n, bool) or not isinstance(n, int) for n in r)
                or not 1 <= r[0] <= r[1] <= TEXTO_MAX_TOPE for c, r in perfil.largos.items()):
            raise ValueError("largos")
    v = perfil.verificacion
    if v is not None and (not isinstance(v, Verificacion) or v.agente not in config.AGENTES_VERIFICABLES
                          or not isinstance(v.clases, tuple) or not v.clases):
        raise ValueError("verificacion")
    campos = list(perfil.campos_item)
    try:
        campos += list(perfil.campos_documento({}))
    except Exception:
        pass       # los campos de documento que dependen del paquete se validan al pedirlos
    nombres = []
    for c in campos:
        if not isinstance(c, CampoConfirmar) or not RE_NOMBRE_CAMPO.fullmatch(c.nombre) or c.tipo not in ("opcion", "entero"):
            raise ValueError("campo")
        if c.multiple and c.tipo != "opcion":
            raise ValueError("campo")
        if c.tipo == "opcion" and not (callable(c.opciones) or isinstance(c.opciones, tuple)):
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
    from . import redactor_perfil_frs, redactor_perfil_hlra, redactor_perfil_ra, redactor_perfil_urs, redactor_perfil_vp
    registrar(redactor_perfil_urs.PERFIL)
    registrar(redactor_perfil_hlra.PERFIL)
    registrar(redactor_perfil_vp.PERFIL)
    registrar(redactor_perfil_frs.PERFIL)
    registrar(redactor_perfil_ra.PERFIL)
