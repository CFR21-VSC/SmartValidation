"""Redactor de FRS, T3: tandas por grupo del URS (un URS, una tanda). Funcion pura; datos inventados."""
import copy

import pytest

from _frs_helper import _fila_urs, paquete_frs
from agentes import redactor_frs_tandas as ta, redactor_urs_tandas as tu


def _p(**kw):
    return paquete_frs(**kw)


def test_cuatro_tandas_del_escenario():
    t = ta.particionar(_p())
    assert [(x["id"], x["clase"], x["grupo"], x["items"], x["pasos"], x["existentes"]) for x in t] == [
        ("T01", "funcional", "Registro de muestras", ["URS-001", "URS-002"], [], []),
        ("T02", "funcional", "Accesos", ["URS-003"], [], []),
        ("T03", "no_funcional", "Auditoría", ["URS-NF-001"], [], []),
        ("T04", "no_funcional", "Desempeño", ["URS-NF-002"], [], [])]


def test_urs_fuera_de_alcance_no_va_a_las_tandas():
    p = _p(urs_extra=[_fila_urs("URS-005", "MAN §1 (pág. 1)", "hacer algo con la muestra", "M", "ALTO")], sin_dato=("URS-005",))
    todos = [i for t in ta.particionar(p) for i in t["items"]]
    assert "URS-004" not in todos and "URS-005" not in todos and len(todos) == 5


def test_cada_urs_en_una_sola_tanda():
    p = _p()
    todos = [i for t in ta.particionar(p) for i in t["items"]]
    assert sorted(todos) == sorted(set(todos)) and set(todos) == {"URS-001", "URS-002", "URS-003", "URS-NF-001", "URS-NF-002"}


def test_verificar_particion_detecta_repetido_perdido_ajeno_y_mezcla():
    p = _p()
    buenas = ta.particionar(p)
    ta.verificar_particion(buenas, p)

    def con(f):
        t = copy.deepcopy(buenas)
        f(t)
        return t

    casos = {"item_repetido": con(lambda t: t[1]["items"].append("URS-001")),
             "item_perdido": con(lambda t: t[0]["items"].pop()),
             "item_ajeno": con(lambda t: t[1]["items"].append("URS-004")),
             "clase_mezclada": con(lambda t: t[2].update(clase="funcional"))}
    for motivo, tandas in casos.items():
        with pytest.raises(ValueError) as e:
            ta.verificar_particion(tandas, p)
        assert str(e.value) == motivo


def test_un_urs_no_funcional_sin_tanda_es_perdido():
    p = _p()
    t = [x for x in ta.particionar(p) if x["clase"] != "no_funcional"]
    with pytest.raises(ValueError, match="item_perdido"):
        ta.verificar_particion(t, p)


def test_grupo_grande_se_parte_sin_perder_ni_repetir(monkeypatch):
    p = _p()
    original = ta.particionar(p)
    monkeypatch.setattr(tu, "TANDA_MAX_CAR", 200)
    partidas = ta.particionar(p)
    assert len(partidas) > len(original) and len([t for t in partidas if t["grupo"] == "Registro de muestras"]) > 1
    ta.verificar_particion(partidas, p)
    assert [i for t in partidas for i in t["items"]] == [i for t in original for i in t["items"]]
    assert [t["id"] for t in partidas] == [f"T{n:02d}" for n in range(1, len(partidas) + 1)]


def test_contexto_de_la_tanda_funcional():
    p = _p()
    t = ta.particionar(p)
    c1, c2 = ta.contexto_de_tanda(t[0], p), ta.contexto_de_tanda(t[1], p)
    assert c1["items"] == ["d1:i1", "d1:i2"] and c1["pasos"] == ["P1"] and c1["interfaces"] == ["interfaces.1"]
    assert c1["hlra"] == ["H1"] and c1["roles"] is True
    assert c2["items"] == ["d1:i3"] and c2["pasos"] == [] and c2["interfaces"] == []


def test_contexto_de_la_tanda_no_funcional_usa_los_items_de_sistema():
    p = _p()
    p["documentos"][0]["items"].append({"ref": "d1:i4", "clave": "i4", "tipo": "respaldo_restauracion", "modulo": "Respaldo", "nombre": "Respaldo diario",
                                        "detalle": "Se realiza un respaldo diario.", "citas": [], "seccion": "7", "pagina": 9, "decision": "usa", "motivo": None})
    t = ta.particionar(p)
    assert ta.contexto_de_tanda(t[2], p)["items"] == ["d1:i4"] and "d1:i4" not in ta.contexto_de_tanda(t[0], p)["items"]


def test_un_paso_fuera_del_sistema_o_ausente_del_mapa_no_va_al_contexto():
    p = _p()
    p["mapa"]["pasos"][0]["fuera_sistema"] = True
    assert ta.contexto_de_tanda(ta.particionar(p)[0], p)["pasos"] == []
    p2 = _p()
    p2["mapa"]["pasos"] = []
    assert ta.contexto_de_tanda(ta.particionar(p2)[0], p2)["pasos"] == []


def test_interfaz_que_ningun_urs_nombra_igual_va_a_una_tanda():
    """Regresion de la corrida real: la interfaz de la ficha no se nombraba en ningun URS y el FRS salio sin FRS-IF."""
    p = _p()
    p["ficha"]["interfaces"][0].update(nombre="Otro sistema externo", datos="Archivos de datos")
    p["urs"]["requisitos"][1]["texto"] = "importar los archivos de datos recibidos"
    t = ta.particionar(p)
    assert ta.interfaces_sin_tanda(p) == []
    assert [ta.contexto_de_tanda(x, p)["interfaces"] for x in t] == [["interfaces.1"], [], [], []]


def test_interfaz_sin_ninguna_coincidencia_va_a_la_primera_tanda_funcional():
    p = _p()
    p["ficha"]["interfaces"][0].update(nombre="Otro sistema externo", datos="")
    t = ta.particionar(p)
    assert ta.interfaces_sin_tanda(p) == []
    assert ta.contexto_de_tanda(t[0], p)["interfaces"] == ["interfaces.1"] and all(ta.contexto_de_tanda(x, p)["interfaces"] == [] for x in t[1:])


def test_interfaz_por_coincidencia_de_datos_prefiere_la_tanda_que_mas_las_nombra():
    p = _p()
    p["ficha"]["interfaces"][0].update(nombre="Otro sistema externo", datos="Cuentas de acceso")
    p["urs"]["requisitos"][2]["texto"] = "bloquear cuentas de acceso tras intentos fallidos"
    t = ta.particionar(p)
    assert ta.contexto_de_tanda(t[1], p)["interfaces"] == ["interfaces.1"] and ta.contexto_de_tanda(t[0], p)["interfaces"] == []


def test_interfaz_con_empate_va_a_la_primera_tanda():
    p = _p()
    p["urs"]["requisitos"][2]["texto"] = "avisar al sistema de planta cuando se bloquea una cuenta"
    t = ta.particionar(p)
    assert ta.contexto_de_tanda(t[0], p)["interfaces"] == ["interfaces.1"] and ta.contexto_de_tanda(t[1], p)["interfaces"] == []


def test_contexto_se_recorta_en_orden(monkeypatch):
    p = _p()
    t = ta.particionar(p)
    monkeypatch.setattr(ta, "CONTEXTO_MAX_CAR", 300)
    assert ta.contexto_de_tanda(t[0], p)["items"] == ["d1:i1"]
    monkeypatch.setattr(ta, "CONTEXTO_MAX_CAR", 10)
    assert ta.contexto_de_tanda(t[0], p)["items"] == []


def test_la_particion_es_determinista_y_no_muta():
    p = _p()
    antes = copy.deepcopy(p)
    assert ta.particionar(p) == ta.particionar(copy.deepcopy(p)) and p == antes


def test_urs_de_tanda_en_orden():
    p = _p()
    assert [r["id"] for r in ta.urs_de_tanda(ta.particionar(p)[0], p)] == ["URS-001", "URS-002"]


# ── varios procesos (E4 / T2) ────────────────────────────────────────────────────────────────────

def _calificado():
    p = _p()
    p["calificado"] = True
    p["procesos"] = [{"codigo": "PR1", "nombre": "Recepcion", "area": None, "orden": 1, "rev": 1, "funciones": []},
                     {"codigo": "PR2", "nombre": "Despacho", "area": None, "orden": 2, "rev": 2, "funciones": []}]
    p["procesos_no_incluidos"] = []
    base = p["mapa"]["pasos"]
    p["mapa"]["pasos"] = [{**base[0], "id": "PR1.P1", "proceso_codigo": "PR1"}, {**base[0], "id": "PR2.P1", "proceso_codigo": "PR2"},
                          {**base[1], "id": "PR2.P2", "proceso_codigo": "PR2"}]
    return p


def test_frs_tandas_un_proceso_identicas():
    p = _p()
    assert ta.particionar(p) == ta.particionar({**p, "procesos": []})
    assert [ta.contexto_de_tanda(x, p)["pasos"] for x in ta.particionar(p)] == [["P1"], [], [], []]


def test_frs_filtra_pasos_citados_por_proceso():
    p = _calificado()
    p["urs"]["requisitos"][0]["mapa"] = ["P1", "PR2.P1", "PR2.P2", "PR3.P9"]      # PR1 sin prefijo, PR2 calificado, PR3 no incluido
    t = ta.particionar(p)
    assert ta.contexto_de_tanda(t[0], p)["pasos"] == ["PR1.P1", "PR2.P1"]       # PR2.P2 es fuera del sistema; PR3.P9 no esta en el paquete
    assert ta.contexto_de_tanda(t[1], p)["pasos"] == []


def test_la_repesca_arma_tandas_propias_solo_con_los_urs_sin_cubrir():
    paquete = _p()
    base = ta.particionar(paquete)
    r = ta.repesca([{"id": "URS-003"}, {"id": "URS-NF-002"}], paquete, base)
    assert [t["id"] for t in r] == ["R01", "R02"] and [t["items"] for t in r] == [["URS-003"], ["URS-NF-002"]]
    assert [t["clase"] for t in r] == ["funcional", "no_funcional"] and all(t["existentes"] == [] and t["pasos"] == [] for t in r)
    assert ta.repesca([], paquete, base) == []
    assert [t["id"] for t in ta.repesca([{"id": "URS-003"}], paquete, base + r)] == ["R03"]
