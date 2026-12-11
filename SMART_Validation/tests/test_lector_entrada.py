"""Validacion de la entrada del lector (agentes/lector_entrada.py). Todo el texto es inventado."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from agentes import lector_entrada as le  # noqa: E402
from _lector_ayudas import doc, pag  # noqa: E402

MSG_PAGINAS = "El texto recibido no corresponde al documento registrado: la cantidad de páginas es distinta."
LINEA_OK = ("texto suficiente para contar", 10)


def test_normalizar_linea():
    assert le.normalizar_linea("  e\ufb01ciencia\u00adtotal \t\x07fin ") == "eficienciatotal fin"   # ligadura, guion blando, control
    assert le.normalizar_linea("\u200b") == ""
    assert le.normalizar_linea("a\u200f\u202ab\u00a0 c") == "ab c"          # marcas de direccion y espacio duro


def test_salida_conserva_los_indices_de_linea():
    e = le.validar(doc(pag(1, ("hola mundo largo de veinte", 10), ("\u200b", 10), ("x" * 30, 10))), 1)
    assert [l["t"] for l in e["paginas"][0]["lineas"]] == ["hola mundo largo de veinte", "", "x" * 30]
    assert e["paginas"][0]["n"] == 1 and e["paginas"][0]["con_texto"] is True
    assert all(isinstance(l["h"], float) for l in e["paginas"][0]["lineas"])


def test_marcadores_normalizados_en_la_salida():
    e = le.validar(doc(pag(1, LINEA_OK), marcadores=[{"titulo": " Introduc\u00adci\u00f3n  ", "pagina": 1, "nivel": 2}]), 1)
    assert e["marcadores"] == [{"titulo": "Introducción", "pagina": 1, "nivel": 2}]


@pytest.mark.parametrize("cuerpo", [
    [], "texto", None, {"paginas": []}, {"marcadores": []},
    {"paginas": [{"n": 2, "lineas": []}], "marcadores": []},
    {"paginas": [{"n": True, "lineas": []}], "marcadores": []},
    {"paginas": [{"n": 1, "lineas": [{"t": "x", "h": True}]}], "marcadores": []},
    {"paginas": [{"n": 1, "lineas": [{"t": "x", "h": 0}]}], "marcadores": []},
    {"paginas": [{"n": 1, "lineas": [{"t": "x", "h": 1001}]}], "marcadores": []},
    {"paginas": [{"n": 1, "lineas": [{"t": "x", "h": float("nan")}]}], "marcadores": []},
    {"paginas": [{"n": 1, "lineas": [{"t": "x", "h": float("inf")}]}], "marcadores": []},
    {"paginas": [{"n": 1, "lineas": [{"t": "x", "h": 10 ** 400}]}], "marcadores": []},
    {"paginas": [{"n": 1, "lineas": [{"t": "x", "h": -(10 ** 400)}]}], "marcadores": []},
    {"paginas": [{"n": 1, "lineas": [{"t": "x", "h": "10"}]}], "marcadores": []},
    {"paginas": [{"n": 1, "lineas": [{"t": 5, "h": 10}]}], "marcadores": []},
    {"paginas": [{"n": 1, "lineas": [{"t": "x", "h": 10, "z": 1}]}], "marcadores": []},
    {"paginas": [{"n": 1, "lineas": [{"h": 10}]}], "marcadores": []},
    {"paginas": [{"n": 1, "lineas": [{"t": "x" * 2001, "h": 10}]}], "marcadores": []},
    {"paginas": [{"n": 1, "lineas": [{"t": "x", "h": 10}] * 1001}], "marcadores": []},
    {"paginas": [{"n": 1, "lineas": "texto"}], "marcadores": []},
    {"paginas": [{"n": 1}], "marcadores": []},
    {"paginas": [{"n": 1, "lineas": [], "z": 1}], "marcadores": []},
    {"paginas": [{"n": 1, "lineas": []}], "marcadores": [{"titulo": "a", "pagina": 2, "nivel": 0}]},
    {"paginas": [{"n": 1, "lineas": []}], "marcadores": [{"titulo": "a", "pagina": 1, "nivel": 10}]},
    {"paginas": [{"n": 1, "lineas": []}], "marcadores": [{"titulo": "a", "pagina": 1, "nivel": -1}]},
    {"paginas": [{"n": 1, "lineas": []}], "marcadores": [{"titulo": "a", "pagina": True, "nivel": 0}]},
    {"paginas": [{"n": 1, "lineas": []}], "marcadores": [{"titulo": "a" * 301, "pagina": 1, "nivel": 0}]},
    {"paginas": [{"n": 1, "lineas": []}], "marcadores": [{"titulo": 7, "pagina": 1, "nivel": 0}]},
    {"paginas": [{"n": 1, "lineas": []}], "marcadores": [{"titulo": "a", "pagina": 1}]},
    {"paginas": [{"n": 1, "lineas": []}], "marcadores": [{"titulo": "a", "pagina": 1, "nivel": 0}] * 2001},
    {"paginas": [{"n": 1, "lineas": []}], "marcadores": "x"},
    {"paginas": [{"n": 1, "lineas": []}], "marcadores": [], "extra": 1},
])
def test_cuerpos_invalidos(cuerpo):
    with pytest.raises(le.ErrorEntrada) as x:
        le.validar(cuerpo, 1)
    assert x.value.razon is None and isinstance(x.value.campo, str) and x.value.campo


def test_cantidad_de_paginas_distinta_de_la_registrada():
    for esperadas in (1, 3):
        with pytest.raises(le.ErrorEntrada) as x:
            le.validar(doc(pag(1, LINEA_OK), pag(2, LINEA_OK)), esperadas)
        assert x.value.campo == "paginas" and str(x.value.mensaje) == MSG_PAGINAS and x.value.razon is None
    with pytest.raises(le.ErrorEntrada):
        le.validar(doc(), 0)                                      # al menos una pagina
    with pytest.raises(le.ErrorEntrada):
        le.validar(doc(pag(1, LINEA_OK), pag(3, LINEA_OK)), 2)    # n no consecutivo


def test_pagina_y_documento_demasiado_largos():
    de_mil = ("x" * 1000, 10)
    assert le.validar(doc(pag(1, *[de_mil] * 20)), 1)               # 20.000 caracteres: justo en el limite
    with pytest.raises(le.ErrorEntrada):
        le.validar(doc(pag(1, *[de_mil] * 21)), 1)                  # 21.000: la pagina se pasa
    n_ok = le.MAX_CAR_TOTAL // le.MAX_CAR_PAGINA                    # paginas llenas que entran justo
    llena = [de_mil] * 20
    assert le.validar(doc(*[pag(i, *llena) for i in range(1, n_ok + 1)]), n_ok)
    with pytest.raises(le.ErrorEntrada):
        le.validar(doc(*[pag(i, *llena) for i in range(1, n_ok + 2)]), n_ok + 1)     # el documento se pasa


def test_limites_de_la_entrada_son_coherentes_con_el_navegador():
    # C9: el cuerpo JSON de 4 MB no llega a cubrir 3.000.000 de caracteres; el tope baja a 2.000.000.
    assert le.MAX_CAR_TOTAL == 2_000_000 and le.MAX_CAR_PAGINA == 20000 and le.MAX_CAR_LINEA == 2000
    assert le.MAX_LINEAS_PAGINA == 1000 and le.MAX_MARCADORES == 2000 and le.MAX_TITULO_MARCADOR == 300 and le.MAX_NIVEL == 9


def test_caracteres_de_formato_no_cuentan_para_el_limite():
    # 20 lineas de 1000 caracteres de ancho cero: normalizadas quedan vacias y la pagina entra
    assert le.validar(doc(pag(1, *[("\u200b" * 1000, 10)] * 20, ("texto suficiente para contar", 10))), 1)


def test_regla_del_80_por_ciento():
    con = [pag(i, LINEA_OK) for i in range(1, 9)]
    ok = le.validar(doc(*con, pag(9), pag(10)), 10)                          # 8 de 10: se acepta
    assert [p["con_texto"] for p in ok["paginas"]] == [True] * 8 + [False] * 2
    with pytest.raises(le.ErrorEntrada) as x:
        le.validar(doc(*con[:7], pag(8), pag(9), pag(10)), 10)               # 7 de 10
    assert x.value.razon == "escaneado" and x.value.campo == "paginas"
    assert x.value.mensaje == "Este PDF parece escaneado. Pedí el original con texto."


def test_pagina_con_pocos_caracteres_no_tiene_texto():
    corto = ("a" * 19, 10)
    e = le.validar(doc(pag(1, LINEA_OK), pag(2, corto), pag(3, ("a" * 10, 10), ("b" * 10, 10)), pag(4, LINEA_OK), pag(5, LINEA_OK),
                       pag(6, LINEA_OK), pag(7, LINEA_OK), pag(8, LINEA_OK), pag(9, LINEA_OK), pag(10, LINEA_OK)), 10)
    assert [p["con_texto"] for p in e["paginas"]][:3] == [True, False, True]      # 19 no alcanza; 10 + 10 si


def test_alfabeto_no_soportado():
    chino = ("系统管理用户权限设置说明" * 3, 10)
    with pytest.raises(le.ErrorEntrada) as x:
        le.validar(doc(*[pag(i, chino) for i in range(1, 6)]), 5)
    assert x.value.razon == "alfabeto_no_soportado" and x.value.campo == "paginas"
    assert "chino, japonés o coreano" in x.value.mensaje
    for muestra in ("ひらがなとカタカナの文書です" * 3, "한국어로 작성된 사용 설명서입니다" * 3):
        with pytest.raises(le.ErrorEntrada) as x:
            le.validar(doc(*[pag(i, (muestra, 10)) for i in range(1, 4)]), 3)
        assert x.value.razon == "alfabeto_no_soportado"


def test_poco_cjk_se_acepta():
    mezcla = ("Manual del sistema 系统管理 con texto en español suficiente", 10)      # 4 de ~50: bajo el 20 %
    assert le.validar(doc(*[pag(i, mezcla) for i in range(1, 4)]), 3)


def test_los_mensajes_no_repiten_el_texto():
    canario = "CANARIO-SECRETO-Q7"
    casos = [
        (doc(pag(1, (canario + "x" * 2000, 10))), 1),
        (doc(pag(1, (canario, 0))), 1),
        (doc(pag(1, (canario, 10)), pag(2, (canario, 10))), 3),
        (doc(pag(1, (canario, 10)), marcadores=[{"titulo": canario * 40, "pagina": 1, "nivel": 0}]), 1),
        (doc(pag(1, (canario, 10)), pag(2), pag(3), pag(4), pag(5)), 5),                 # escaneado
        ({"paginas": [{"n": 1, "lineas": [{"t": canario, "h": 10, "extra": canario}]}], "marcadores": []}, 1),
    ]
    for cuerpo, n in casos:
        with pytest.raises(le.ErrorEntrada) as x:
            le.validar(cuerpo, n)
        assert canario not in str(x.value) and canario not in x.value.mensaje and canario not in repr(x.value) and canario not in x.value.campo
        assert canario not in repr(x.value.args)


def test_cjk_se_corta_apenas_el_rechazo_es_seguro_y_es_rapido():
    import time
    t0 = time.monotonic()
    with pytest.raises(le.ErrorEntrada) as x:
        le.validar(doc(*[pag(i, *[("系" * 1000, 10)] * 20) for i in range(1, 101)]), 100)
    assert x.value.razon == "alfabeto_no_soportado" and time.monotonic() - t0 < 5
