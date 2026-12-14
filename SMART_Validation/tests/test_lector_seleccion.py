"""Seleccion persistida del lector: ids, paginas y huellas; nunca titulos ni texto del manual."""
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import lector_entrada as le
from agentes import lector_reduccion as lr
from agentes import lector_seleccion as ls
from _lector_ayudas import cuerpo_de, doc, pag
from test_agentes_filas_dict import DbDict

P = "P1"
DOC = "d" * 32
CANARIO_TITULO = "TituloCanarioXyz"
LINEA = ("lorem ipsum dolor sit amet consectetur", 10)
CUERPO = doc(pag(1, LINEA))


def _pos(p, l):
    return {"pagina": p, "linea": l}


def _manual():
    """6 paginas de 3 lineas; s001 = pag 1-2 (siempre), s002 = pag 3 y 4 hasta la linea 1, s003 = pag 4 desde la linea 1 a 6."""
    paginas = [pag(n, (f"p{n} linea a de ejemplo", 10), ("", 10), (f"p{n} linea b de ejemplo", 10)) for n in range(1, 7)]
    entrada = le.validar(doc(*paginas), 6)
    sec = lambda i, d, h, pd, ph, car, siempre: {
        "id": f"s{i:03d}", "titulo": CANARIO_TITULO, "desde": _pos(*d), "hasta": _pos(*h), "pagina_desde": pd,
        "pagina_hasta": ph, "caracteres": car, "siempre": siempre}
    secs = [sec(1, (1, 0), (3, 0), 1, 2, 100, True), sec(2, (3, 0), (4, 1), 3, 4, 200, False),
            sec(3, (4, 1), (7, 0), 4, 6, 300, False)]
    return entrada, {"secciones": secs}


def test_separar_cuerpo():
    t, ids = ls.separar_cuerpo({**doc(pag(1, ("hola mundo largo", 10))), "secciones": ["s001"]})
    assert set(t) == {"paginas", "marcadores"} and ids == ["s001"]


@pytest.mark.parametrize("malo", [{"paginas": [], "marcadores": []}, {**CUERPO, "secciones": "s001"},
                                  {**CUERPO, "secciones": ["s001", "s001"]}, {**CUERPO, "secciones": ["../x"]},
                                  {**CUERPO, "secciones": []}, {**CUERPO, "secciones": ["s001"], "extra": 1},
                                  {**CUERPO, "secciones": [1]}, {**CUERPO, "secciones": [f"s{i:04d}" for i in range(2001)]},
                                  {**CUERPO, "secciones": ["s00１"]}, [], None])
def test_cuerpos_invalidos(malo):
    with pytest.raises(ls.ErrorSeleccion) as e:
        ls.separar_cuerpo(malo)
    assert "../x" not in e.value.mensaje


def test_ids_validos_en_el_limite():
    ids = [f"s{i:04d}" for i in range(2000)]
    assert ls.separar_cuerpo({**CUERPO, "secciones": ids})[1] == ids


def test_ids_invalidos():
    _, red = _manual()
    r = red
    with pytest.raises(ls.ErrorSeleccion) as e:
        ls.validar_ids(r, ["s001", "s999"])
    assert e.value.campo == "secciones" and e.value.razon is None
    assert "no existen" in e.value.mensaje and "s999" not in e.value.mensaje
    with pytest.raises(ls.ErrorSeleccion) as e:
        ls.validar_ids(r, ["s002"])
    assert e.value.razon == "siempre" and e.value.mensaje == "Las secciones de la carátula e historial van siempre."
    r2 = {"secciones": [dict(s) for s in r["secciones"]]}
    r2["secciones"][1]["caracteres"] = lr.TOPE_CARACTERES - 200     # la «siempre» (100) tambien cuenta
    r2["secciones"][2]["caracteres"] = 101
    with pytest.raises(ls.ErrorSeleccion) as e:
        ls.validar_ids(r2, ["s001", "s002", "s003"])
    assert e.value.razon == "tope" and e.value.mensaje == "La selección supera el tope de 60.000 caracteres."
    assert CANARIO_TITULO not in e.value.mensaje
    r2["secciones"][2]["caracteres"] = 100                          # justo en el tope
    assert [s["id"] for s in ls.validar_ids(r2, ["s003", "s001", "s002"])] == ["s001", "s002", "s003"]   # orden de documento


def test_validar_ids_con_reduccion_real():
    entrada = le.validar(doc(pag(1, *cuerpo_de(400)), pag(2, *cuerpo_de(400)), pag(3, *cuerpo_de(400))), 3)
    red = lr.reducir(entrada)
    ids = [s["id"] for s in red["secciones"] if s["siempre"]] or [red["secciones"][0]["id"]]
    elegidas = ls.validar_ids(red, ids)
    assert [s["id"] for s in elegidas] == sorted(ids)


def test_paginas_de_seleccion_solo_lo_elegido_y_en_orden():
    entrada, red = _manual()
    elegidas = ls.validar_ids(red, ["s001", "s003"])
    pags = ls.paginas_de_seleccion(entrada, elegidas)
    assert [p["n"] for p in pags] == [1, 2, 4, 5, 6]            # la pagina 3 (solo s002) no aparece
    assert pags[0]["texto"] == "p1 linea a de ejemplo\np1 linea b de ejemplo"          # sin lineas vacias
    assert pags[2] == {"n": 4, "texto": "p4 linea b de ejemplo"}            # pagina compartida: solo la linea de s003
    assert ls.paginas_de_seleccion(entrada, ls.validar_ids(red, ["s001", "s002"]))[2] == {"n": 3, "texto": "p3 linea a de ejemplo\np3 linea b de ejemplo"}
    assert ls.caracteres(pags) == sum(len(p["texto"]) for p in pags)
    assert ls.caracteres([]) == 0


def test_paginas_de_seleccion_pagina_compartida_con_las_dos():
    entrada, red = _manual()
    pags = ls.paginas_de_seleccion(entrada, ls.validar_ids(red, ["s001", "s002", "s003"]))
    assert pags[3] == {"n": 4, "texto": "p4 linea a de ejemplo\np4 linea b de ejemplo"} and len(pags) == 6


def test_huella_entrada_estable_y_sensible():
    a = le.validar(doc(pag(1, ("hola mundo largo de ejemplo", 10))), 1)
    b = le.validar(doc(pag(1, ("hola mundo largo de ejemplo", 10))), 1)
    c = le.validar(doc(pag(1, ("hola mundo largo de ejemplp", 10))), 1)
    assert ls.huella_entrada(a) == ls.huella_entrada(b) and len(ls.huella_entrada(a)) == 64
    assert ls.huella_entrada(a) != ls.huella_entrada(c)


SECS = [{"id": "s001", "titulo": CANARIO_TITULO, "pagina_desde": 1, "pagina_hasta": 2, "caracteres": 100, "siempre": True},
        {"id": "s003", "titulo": CANARIO_TITULO + "2", "pagina_desde": 4, "pagina_hasta": 6, "caracteres": 300, "siempre": False}]


def _con(ruta):
    con = sqlite3.connect(ruta, timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


@pytest.fixture(params=["sqlite", "dict"])
def db(tmp_path, request):
    con = _con(str(tmp_path / "sel.db"))
    con.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, updated_at REAL)")
    con.execute("CREATE TABLE lector_documentos (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE)")
    for pid, did in (("P1", DOC), ("P2", "e" * 32)):
        con.execute("INSERT INTO projects (id, updated_at) VALUES (?, 1.0)", (pid,))
        con.execute("INSERT INTO lector_documentos (id, project_id) VALUES (?, ?)", (did, pid))
    d = con if request.param == "sqlite" else DbDict(con)
    ls.crear_tabla(d)
    yield d
    con.close()


def volcado(db):
    return repr([dict(f) for f in db.execute("SELECT * FROM lector_selecciones").fetchall()])


def test_guardar_reemplaza_y_no_guarda_titulos(db):
    sel = ls.guardar(db, P, DOC, huella_entrada="a" * 64, version_reduccion=lr.version(), secciones=SECS, usuario="adm_a", ahora=1.0)
    assert sel["ids"] == ["s001", "s003"] and sel["caracteres"] == 400
    ls.guardar(db, P, DOC, huella_entrada="b" * 64, version_reduccion=lr.version(), secciones=SECS[:1], usuario="adm_b", ahora=2.0)
    r = ls.obtener(db, P, DOC)
    assert r["ids"] == ["s001"] and r["guardada_por"] == "adm_b" and r["guardada_en"] == 2.0 and r["huella_entrada"] == "b" * 64
    assert db.execute("SELECT COUNT(*) AS n FROM lector_selecciones").fetchone()["n"] == 1
    assert CANARIO_TITULO not in volcado(db)
    assert r["secciones"] == [{"id": "s001", "pagina_desde": 1, "pagina_hasta": 2, "caracteres": 100}]
    assert r["version_reduccion"] == lr.version()


def test_vigente_para(db):
    v = lr.version()
    assert ls.vigente_para(None, "a" * 64, v) is None
    ls.guardar(db, P, DOC, huella_entrada="a" * 64, version_reduccion=v, secciones=SECS, usuario="u", ahora=1.0)
    sel = ls.obtener(db, P, DOC)
    assert ls.vigente_para(sel, "a" * 64, v) == ["s001", "s003"]
    assert ls.vigente_para(sel, "b" * 64, v) is None
    assert ls.vigente_para(sel, "a" * 64, {"legible": v["legible"], "huella": "0" * 12}) is None
    assert ls.vigente_para(sel, "a" * 64, {"legible": "L-RED-9", "huella": v["huella"]}) is None


def test_otro_proyecto_no_ve_la_seleccion(db):
    ls.guardar(db, P, DOC, huella_entrada="a" * 64, version_reduccion=lr.version(), secciones=SECS, usuario="u", ahora=1.0)
    assert ls.obtener(db, "P2", DOC) is None
    assert ls.obtener(db, P, "e" * 32) is None


def test_borrar_el_documento_borra_la_seleccion(db):
    ls.guardar(db, P, DOC, huella_entrada="a" * 64, version_reduccion=lr.version(), secciones=SECS, usuario="u", ahora=1.0)
    db.execute("DELETE FROM lector_documentos WHERE id = ?", (DOC,))
    assert ls.obtener(db, P, DOC) is None


def test_filas_dict(db):
    assert ls.obtener(db, P, DOC) is None
    ls.guardar(db, P, DOC, huella_entrada="a" * 64, version_reduccion=lr.version(), secciones=SECS, usuario="u")
    assert ls.obtener(db, P, DOC)["ids"] == ["s001", "s003"]


def test_crear_tabla_avisa_si_no_quedo_creada(capsys):
    class Muda:
        def executescript(self, sql):
            pass

        def execute(self, sql, params=()):
            raise RuntimeError("TextoLibreSecreto")

    ls.crear_tabla(Muda())
    salida = capsys.readouterr().out
    assert "lector_selecciones no quedo creada (RuntimeError)" in salida and "TextoLibreSecreto" not in salida
    assert ls.tabla_disponible() is False        # el borrado de proyectos y las rutas saltean la tabla ausente
    ls._TABLA_OK = True


def test_tabla_disponible_vuelve_a_true_si_la_tabla_existe(db):
    ls._TABLA_OK = False
    ls.crear_tabla(db)
    assert ls.tabla_disponible() is True


def test_otro_proyecto_no_pisa_la_fila(db):
    ls.guardar(db, P, DOC, huella_entrada="a" * 64, version_reduccion=lr.version(), secciones=SECS, usuario="u", ahora=1.0)
    antes = volcado(db)
    with pytest.raises(ls.ErrorSeleccion) as e:
        ls.guardar(db, "P2", DOC, huella_entrada="b" * 64, version_reduccion=lr.version(), secciones=SECS[:1],
                   usuario="intruso", ahora=9.0)
    assert e.value.campo == "documento" and DOC not in e.value.mensaje
    assert volcado(db) == antes and ls.obtener(db, "P2", DOC) is None


def _manual_grande():
    paginas = []
    temas = ["Descripcion general", "Funcionalidades", "Instalacion", "Roles", "Interfaces", "Pruebas"]
    for n in range(1, 41):
        lineas = [(f"{n}.1 {temas[n % 6]} del modulo {n}", 14)] + [("lorem ipsum dolor sit amet consectetur adipiscing elit " * 4, 10)] * 12
        paginas.append(pag(n, *lineas))
    return le.validar(doc(*paginas), 40)


def test_la_propuesta_de_la_reduccion_real_pasa_y_una_mas_no():
    entrada = _manual_grande()
    red = lr.reducir(entrada)
    ids = [s["id"] for s in red["secciones"] if s["elegida"]]
    total = sum(s["caracteres"] for s in red["secciones"] if s["elegida"])
    assert total > 0.8 * lr.TOPE_CARACTERES                                   # el texto es grande: la propuesta casi llena el tope
    assert [s["id"] for s in ls.validar_ids(red, ids)] == ids
    fuera = [s for s in red["secciones"] if not s["elegida"]]
    assert fuera and total + fuera[0]["caracteres"] > lr.TOPE_CARACTERES
    with pytest.raises(ls.ErrorSeleccion) as e:
        ls.validar_ids(red, ids + [fuera[0]["id"]])
    assert e.value.razon == "tope"
