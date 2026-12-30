"""Compatibilidad de E4: con el mapeador apagado o con un solo proceso activo, lo que ve el modelo (paquete, huella, tandas, esquema,
instrucciones y mensajes) es identico a antes de los procesos. Los sellos se fijaron con el codigo previo a E4; si uno cambia, cambio
el contenido que ve el modelo en modo de un proceso y hay que decirlo (y subir la version de las instrucciones)."""
import hashlib
import json
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from _frs_helper import docs_ok, mundo_frs_ok  # noqa: E402
from _hlra_helper import mundo_hlra_ok  # noqa: E402
from agentes import redactor_perfil_frs, redactor_perfil_hlra, redactor_perfil_urs  # noqa: E402
from test_redactor_urs_fuentes import DOCS_OK, P, mundo_ok  # noqa: E402


def _h(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str).encode()).hexdigest()[:16]


def _huella(perfil, paquete):
    from agentes import redactor_urs_fuentes as fu
    return fu.huella_paquete(paquete)


def _sellos(perfil, mundo, docs):
    r = perfil.fuentes(mundo.db, P, docs)
    assert r["ok"], r
    paq = r["paquete"]
    tandas = perfil.tandas(paq, None)
    return {"paquete": _h(paq), "huella": _huella(perfil, paq), "tandas": _h(tandas), "esquema": _h(perfil.esquema_salida()),
            "sistema": _h(perfil.texto_sistema()), "mensajes": _h([perfil.mensaje_usuario(t, paq) for t in tandas]),
            "n_tandas": len(tandas)}


ESCENARIOS = {
    "URS": (redactor_perfil_urs.PERFIL, mundo_ok, lambda: DOCS_OK),
    "FRS": (redactor_perfil_frs.PERFIL, mundo_frs_ok, docs_ok),
    "HLRA": (redactor_perfil_hlra.PERFIL, mundo_hlra_ok, lambda: {}),
}
SELLOS = {'FRS': {'paquete': 'e6e182e876b0affd', 'huella': '16321e001df15413bf25bfcd9c3eab3cdf31c9bd99dce8d9890cd21af6d59476', 'tandas': '55df1df4fcbf8222', 'esquema': 'cda4bc8d198f677f', 'sistema': '16aa587e05ace86d', 'mensajes': 'fe0ccae868407102', 'n_tandas': 4},
          'HLRA': {'paquete': 'e4892c2fa7f8315e', 'huella': '7a71ff44773cc1647b45933dcc057b3dbaf0758c4384c761a3e31a3374c959e9', 'tandas': '650f0a4383c0e082', 'esquema': '8081d7e50a0574b4', 'sistema': 'a88eacbf9c6a714a', 'mensajes': 'a7bddcc2454ea7e6', 'n_tandas': 1},
          'URS': {'paquete': '931d1ce43d2ed876', 'huella': '653ad6bf94a800bb8e3e442da75659c8a8d5988c2772f5bb23161cef16aa906c', 'tandas': '3e7dea40bf601eae', 'esquema': 'ac0d58d458d94458', 'sistema': 'e120a308f4ae2303', 'mensajes': 'de8a59bdf10f12b2', 'n_tandas': 3}}


@pytest.mark.parametrize("tipo", sorted(ESCENARIOS))
def test_lo_que_ve_el_modelo_es_identico_al_de_antes(tipo):
    perfil, mundo, docs = ESCENARIOS[tipo]
    assert _sellos(perfil, mundo(), docs()) == SELLOS[tipo]
