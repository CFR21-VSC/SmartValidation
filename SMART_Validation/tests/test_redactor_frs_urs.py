"""Redactor de FRS, T1: lector del URS guardado. Funcion pura sobre el JSON; datos inventados."""
import copy
import os
import sys

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import redactor_frs_urs as fu  # noqa: E402
from _frs_helper import _fila_urs, urs_doc  # noqa: E402


def test_lee_los_urs_en_alcance_con_grupo_tipo_y_criticidad():
    urs = fu.urs_de_documento(urs_doc())
    assert fu.ids_en_alcance(urs) == ["URS-001", "URS-002", "URS-003", "URS-NF-001", "URS-NF-002"]
    p = fu.por_id(urs)
    assert p["URS-002"] == {"id": "URS-002", "clase": "funcional", "grupo": "Registro de muestras",
                            "texto": "dar de baja una muestra con su motivo y avisar al sistema de planta", "fuente": "MAN §4.5 (pág. 6)",
                            "tipo": "M", "criticidad": "ALTO", "mapa": []}
    assert p["URS-001"]["mapa"] == ["P1"]
    assert p["URS-NF-001"]["clase"] == "no_funcional" and p["URS-NF-001"]["grupo"] == "Auditoría"
    assert p["URS-003"]["tipo"] == "D" and p["URS-003"]["criticidad"] == "MEDIO"


def test_urs_fuera_de_alcance_no_entra():
    urs = fu.urs_de_documento(urs_doc())
    assert urs["fuera_de_alcance"] == ["URS-004"] and "URS-004" not in fu.ids_en_alcance(urs)


def test_urs_sin_tipo_o_criticidad_va_a_sin_dato():
    d = urs_doc(extra_funcionales=[_fila_urs("URS-005", "MAN §1 (pág. 1)", "hacer algo con la muestra", "M", "CRÍTICO")])
    fila = d["secciones"][1]["filas"][-1]
    fila[4] = {"text": "???"}
    urs = fu.urs_de_documento(d)
    assert urs["sin_dato"] == ["URS-005"] and "URS-005" not in fu.ids_en_alcance(urs)
    fila[4] = {"text": "ALTO"}
    fila[3] = {"text": "X"}
    assert fu.urs_de_documento(d)["sin_dato"] == ["URS-005"]


def test_id_repetido_se_queda_con_el_primero():
    d = urs_doc(extra_funcionales=[_fila_urs("URS-001", "MAN §1 (pág. 1)", "otro texto distinto para el mismo id", "D", "MEDIO")])
    urs = fu.urs_de_documento(d)
    assert urs["repetidos"] == 1 and fu.por_id(urs)["URS-001"]["texto"] == "registrar cada muestra con su código único"
    assert fu.ids_en_alcance(urs).count("URS-001") == 1


def test_codigo_y_version_salen_del_documento():
    urs = fu.urs_de_documento(urs_doc())
    assert (urs["codigo"], urs["version"], urs["gamp"]) == ("URS-P1", "1.0", "4")


def test_documento_no_valido_da_vacio():
    for malo in (None, {"secciones": "x"}, [], {"secciones": [None, 3, {"tipo": "tabla", "filas": "x"}]}, "texto"):
        r = fu.urs_de_documento(malo)
        assert r["requisitos"] == [] and r["fuera_de_alcance"] == [] and r["sin_dato"] == []


def test_no_muta_el_documento():
    d = urs_doc()
    antes = copy.deepcopy(d)
    fu.urs_de_documento(d)
    assert d == antes


def test_frs_urs_lee_mapa_PR2_P7():
    doc = urs_doc(extra_funcionales=[_fila_urs("URS-004", "Mapa PR2 P7 | Mapa P1 | Mapa PR1 P2", "registrar el despacho", "M", "ALTO")])
    r = fu.por_id(fu.urs_de_documento(doc))["URS-004"]
    assert r["mapa"] == ["PR2.P7", "P1", "P2"]


def test_frs_urs_texto_existente_no_cambia():
    r = fu.por_id(fu.urs_de_documento(urs_doc()))
    assert r["URS-001"]["mapa"] == ["P1"] and r["URS-002"]["mapa"] == []
