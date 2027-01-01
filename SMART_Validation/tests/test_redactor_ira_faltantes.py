"""IRA: puerta de datos faltantes de la ficha, con codigos cerrados y sin texto libre en la salida. Todo el contenido es inventado."""
import json
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
from agentes import redactor_ira_faltantes as fa  # noqa: E402
from ficha import esquema  # noqa: E402

COLUMNAS = ("categoria", "tipo", "nombre", "a_cargo", "guarda_datos_gxp", "detiene_proceso", "redundancia", "deteccion_falla")


def comp(codigo="COMP-SW-01", **cambios):
    c = {"codigo": codigo, "categoria": "software", "tipo": "aplicacion", "nombre": "Aplicacion de ejemplo", "version": "2.0",
         "ubicacion": "Sala de ejemplo", "a_cargo": "cliente", "guarda_datos_gxp": "si", "detiene_proceso": "si", "redundancia": "no",
         "deteccion_falla": "no_se_nota"}
    c.update(cambios)
    return c


def ficha(componentes=None, restauracion="si", nombre="Sistema de ejemplo", categoria="GAMP 4"):
    f = esquema.ficha_vacia()
    for area, clave, valor in (("respaldo", "restauracion_probada", restauracion), ("identificacion", "nombre_sistema", nombre),
                               ("identificacion", "categoria_gamp", categoria)):
        f["areas"][area][clave] = {"valor": valor, "origen": esquema.origen("declarado")}
    f["listas"]["componentes"] = [{"id": f"r{k}", "datos": d, "origen": esquema.origen("declarado")}
                                  for k, d in enumerate([comp()] if componentes is None else componentes)]
    return f


def f(ident, campo, motivo="sin_responder"):
    return {"id": ident, "campo": campo, "motivo": motivo}


def test_ficha_completa_sin_faltantes():
    assert fa.faltantes(ficha()) == []


def test_inventario_vacio():
    assert fa.faltantes(ficha([])) == [f("inventario", "componentes")]
    vacia = {k: None for k in COLUMNAS}
    assert fa.faltantes(ficha([vacia])) == [f("inventario", "componentes")]


def test_columna_sin_responder():
    for col in COLUMNAS:
        for valor in (None, "", "   "):
            assert fa.faltantes(ficha([comp(**{col: valor})])) == [f("COMP-SW-01", col)], col
    sin_clave = comp()
    del sin_clave["redundancia"]
    assert fa.faltantes(ficha([sin_clave])) == [f("COMP-SW-01", "redundancia")]
    assert fa.faltantes(ficha([comp(tipo="algo_fuera_de_la_lista")])) == [f("COMP-SW-01", "tipo")]
    assert fa.faltantes(ficha(nombre=None, categoria=None)) == [f("sistema", "nombre_sistema"), f("sistema", "categoria_gamp")]


def test_no_se_bloquea():
    for col in ("guarda_datos_gxp", "detiene_proceso", "redundancia", "deteccion_falla"):
        assert fa.faltantes(ficha([comp(**{col: "no_se"})])) == [f("COMP-SW-01", col, "no_se")], col
    assert fa.faltantes(ficha(restauracion="no_se")) == [f("sistema", "restauracion_probada", "no_se")]


def test_restauracion_sin_responder():
    assert fa.faltantes(ficha(restauracion=None)) == [f("sistema", "restauracion_probada")]


def test_salida_sin_texto_libre():
    libre = "Nombre secreto del componente"
    r = fa.faltantes(ficha([comp(nombre=libre, version=libre, ubicacion=libre, redundancia=None),
                            comp(codigo=libre, a_cargo=libre)], nombre=libre))
    assert r == [f("COMP-SW-01", "redundancia"), f("inventario", "codigo"), f("inventario", "a_cargo")]
    assert "secreto" not in json.dumps(r)
    assert all(set(x) == {"id", "campo", "motivo"} for x in r)


def test_ficha_vieja_sin_componentes():
    vieja = {"esquema": 1, "areas": {"identificacion": {}}, "listas": {"procesos": []}, "descartes": {}}
    r = fa.faltantes(vieja)
    assert f("inventario", "componentes") in r and f("sistema", "restauracion_probada") in r
    for rara in ({}, None, {"areas": None, "listas": None}, {"listas": {"componentes": ["x", {"datos": 3}]}}):
        assert f("inventario", "componentes") in fa.faltantes(rara)


def test_version_y_ubicacion_son_opcionales():
    assert fa.faltantes(ficha([comp(version=None, ubicacion="")])) == []


def test_exenciones_quitan_solo_lo_declarado():
    d = ficha([comp(redundancia="no_se", deteccion_falla=None)])
    assert fa.faltantes(d, frozenset({("COMP-SW-01", "redundancia")})) == [f("COMP-SW-01", "deteccion_falla")]


def test_componentes_ordenados_por_categoria_y_numero():
    d = ficha([comp("COMP-SEC-01", categoria="seguridad"), comp("COMP-SW-100"), comp("COMP-SW-09"),
               comp("COMP-INF-01", categoria="infraestructura")])
    assert [c["codigo"] for c in fa.componentes_de(d)] == ["COMP-SW-09", "COMP-SW-100", "COMP-INF-01", "COMP-SEC-01"]
