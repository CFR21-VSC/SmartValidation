"""Referencias calificadas de proceso (PRn.Pm): modulo puro."""
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import mapeador_refs as r  # noqa: E402


def test_canonica_sin_prefijo_es_pr1():
    assert r.canonica("P7") == "PR1.P7"


def test_canonica_acepta_punto_o_espacio():
    assert r.canonica("PR2.P7") == "PR2.P7" and r.canonica("PR2 P7") == "PR2.P7" and r.canonica("  PR2   P7 ") == "PR2.P7"


@pytest.mark.parametrize("x", ["P0", "P1000", "PR0.P1", "PR1000.P1", "", "basura", None, 7, "PR2.", "PR2.P", "pr2.p7", "PR2.P7 x", "P01"])
def test_canonica_rechaza_p0_p1000_y_basura(x):
    assert r.canonica(x) is None


def test_a_texto_un_proceso_sin_prefijo():
    assert r.a_texto("PR1.P7", False) == "Mapa P7"


def test_a_texto_calificado_con_prefijo():
    assert r.a_texto("PR2.P7", True) == "Mapa PR2 P7" and r.a_texto("PR1.P7", True) == "Mapa PR1 P7"


def test_a_ref_interna():
    assert r.a_ref_interna("PR2.P7", True) == "PR2.P7" and r.a_ref_interna("PR1.P7", False) == "P7"


def test_partes():
    assert r.partes("PR2.P7") == ("PR2", "P7")


def test_idempotente():
    for x in ("P7", "PR2 P7", "PR3.P12"):
        assert r.canonica(r.canonica(x)) == r.canonica(x)


def test_regex_de_cita_encuentra_las_dos_formas():
    assert r.RE_CITA_MAPA.findall("MAN §4 | Mapa P3; Mapa PR2 P7") == [("", "P3"), ("PR2", "P7")]
    assert r.canonicas_de_texto("Mapa P3, Mapa PR2 P3, Mapa P3") == ["PR1.P3", "PR2.P3"]


def test_ref_sin_prefijo_en_modo_calificado_es_ambigua():
    assert r.motivo_de_ref("P7", True) == "ref_ambigua"
    assert r.motivo_de_ref("PR2.P7", True) is None and r.motivo_de_ref("PR2.P7", False) == "ref_calificada_sin_modo"
    assert r.motivo_de_ref("P7", False) is None
    assert r.motivo_de_ref("basura", False) == "ref_invalida" and r.motivo_de_ref(None, True) == "ref_invalida"
