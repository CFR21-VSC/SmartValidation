"""Trabajador en segundo plano del redactor de URS: el trabajador comun (redactor_base_trabajo) con el perfil de URS.

Conserva el constructor de siempre (`leer_fuentes(db, pid)` sin tipo) para el servidor y las pruebas; todo lo demas vive en la base.
"""
from . import redactor_perfil_urs
from .redactor_base_trabajo import Trabajador as TrabajadorBase


def _perfil_urs(tipo):
    if tipo != "URS":
        raise KeyError(tipo)
    return redactor_perfil_urs.PERFIL


class Trabajador(TrabajadorBase):
    def __init__(self, get_db, release_db, crear_proveedor, auditar, leer_fuentes, consentimiento_vigente, *, espera_s: float = 300.0,
                 tomar_lugar=None, soltar_lugar=None, espera_lugar_s: float = 0.5):
        super().__init__(get_db, release_db, crear_proveedor, auditar, leer_fuentes, consentimiento_vigente,
                         perfiles_de=_perfil_urs, espera_s=espera_s, tomar_lugar=tomar_lugar, soltar_lugar=soltar_lugar,
                         espera_lugar_s=espera_lugar_s)

    def _fuentes_de(self, db, pid, tipo, alcance=None):
        return self._leer_fuentes(db, pid)
