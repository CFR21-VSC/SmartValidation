"""Las instrucciones de los redactores no pueden usar como ejemplo frases de los casos que se miden (contaminacion de la medicion).
La lista de frases reservadas son huellas de trigramas (tests/datos/frases_reservadas.sha256), no texto; ver tests/_generar_frases_reservadas.py."""
import glob
import os
import sys

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import _frases_reservadas as fr  # noqa: E402

PROMPTS = sorted(glob.glob(os.path.join(os.path.dirname(AQUI), "agentes", "prompts", "redactor_*.txt")))


def test_hay_instrucciones_y_huellas_reservadas_que_comparar():
    assert len(PROMPTS) == 11
    assert len(fr.cargar()) > 1000


@pytest.mark.parametrize("ruta", PROMPTS, ids=[os.path.basename(p) for p in PROMPTS])
def test_ninguna_instruccion_trae_frases_reservadas_del_conjunto_de_referencia(ruta):
    with open(ruta, encoding="utf-8") as f:
        choques = fr.choques(f.read(), fr.cargar())
    assert not choques, f"{os.path.basename(ruta)} usa frases del conjunto de referencia: {choques}"


def test_el_detector_encuentra_una_frase_copiada_y_no_una_distinta():
    caso = "El respaldo de datos se hace de forma automática cada noche y se verifica el cifrado en reposo del volumen."
    reservadas = fr.huellas_de(caso)
    assert fr.choques("Por ejemplo, un cifrado en reposo del volumen", reservadas)
    assert fr.choques("La calibración de una balanza se vence cada trimestre", reservadas) == []
    assert all(len(h) == 12 for h in reservadas) and not any("respaldo" in h for h in reservadas)


def test_las_huellas_no_guardan_texto():
    with open(fr.RUTA_HUELLAS, encoding="utf-8") as f:
        lineas = [l.strip() for l in f if l.strip()]
    assert all(len(l) == 12 and all(c in "0123456789abcdef" for c in l) for l in lineas)


# ── dominios reservados: raices genericas que no pueden aparecer en las instrucciones (son los dominios de los casos que se miden) ──
DOMINIOS_RESERVADOS = ("capacit", "instructor", "temperatur", "camara", "sensor", "isotop", "laser", "respaldo nocturno", "cifrado en reposo", "depuracion")
INSTRUCCIONES_DE_AGENTES = sorted(PROMPTS + glob.glob(os.path.join(os.path.dirname(AQUI), "agentes", "prompts", "mapeador*.txt")))


def _plano(t):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


@pytest.mark.parametrize("ruta", INSTRUCCIONES_DE_AGENTES, ids=[os.path.basename(p) for p in INSTRUCCIONES_DE_AGENTES])
def test_las_instrucciones_no_usan_dominios_reservados(ruta):
    with open(ruta, encoding="utf-8") as f:
        t = _plano(f.read())
    assert [d for d in DOMINIOS_RESERVADOS if d in t] == [], os.path.basename(ruta)


def test_el_detector_de_dominios_reservados_funciona():
    assert [d for d in DOMINIOS_RESERVADOS if d in _plano("La Cámara frigorífica y el Láser")] == ["camara", "laser"]
