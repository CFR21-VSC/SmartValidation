"""Ayudas de las pruebas del redactor del VP: un HLRA armado por el propio redactor de HLRA y una salida de modelo inventada."""
import copy

from test_redactor_hlra_documento import armar as armar_hlra


def hlra_ejemplo(gamp="4", **kw):
    if gamp == "4":
        kw.setdefault("ppq", "Obligatorio")
    return copy.deepcopy(armar_hlra(gamp=gamp, **kw)["documento"])


def o(ref, tipo="hlra"):
    return {"tipo": tipo, "ref": ref}


def salida_vp(**cambios):
    s = {"proposito": [{"texto": "El plan busca demostrar que el sistema registra las muestras y controla el acceso de sus usuarios.",
                        "origenes": [o("FC-01"), o("FC-02")]}],
         "alcance_incluido": [{"texto": "Registro de muestras y control de acceso del sistema", "origenes": [o("FC-01"), o("FC-02")]}],
         "alcance_excluido": [{"texto": "Infraestructura externa del servicio", "origenes": [o("EXC-1")]}],
         "estrategia": [{"texto": "Las pruebas se concentran en el control de acceso y en el registro de muestras, las funciones de "
                                  "mayor criticidad del análisis.", "origenes": [o("FC-01"), o("FC-02")]}]}
    s.update(cambios)
    return s
