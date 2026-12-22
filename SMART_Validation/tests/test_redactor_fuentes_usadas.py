"""Registro append-only de las revisiones de cada proceso que uso un documento redactado (E4 / U1 y U2). Datos inventados."""
import json
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from agentes import mapeador_huella, redactor_base_guardar as bg, redactor_fuentes_usadas as rfu  # noqa: E402
from test_redactor_base_guardar import Mundo as MundoGuardar, listo, PAQUETE  # noqa: E402,F401
from test_redactor_urs_almacen import con, db  # noqa: E402,F401
from test_redactor_urs_fuentes import DOCS_OK, P, mundo_ok  # noqa: E402
from test_redactor_fuentes_procesos import mundo2  # noqa: E402
from agentes import redactor_urs_fuentes as fu  # noqa: E402


@pytest.fixture(autouse=True)
def _huella(monkeypatch):
    monkeypatch.setattr(bg.fu, "huella_paquete", lambda p: "h" * 64)
    monkeypatch.setattr(rfu, "_TABLA_OK", False)       # lo que fija crear_tabla no se filtra a otras pruebas


@pytest.fixture()
def tabla(db, monkeypatch):
    rfu.crear_tabla(db)
    assert rfu.tabla_disponible()
    return db


def test_migracion_idempotente_sqlite(db):
    rfu.crear_tabla(db)
    rfu.crear_tabla(db)
    assert rfu.tabla_disponible() is True
    assert db.execute("SELECT COUNT(*) AS n FROM redactor_fuentes_usadas").fetchone()["n"] == 0


def test_registra_tambien_con_un_proceso(db):
    m = mundo_ok()
    rfu.crear_tabla(m.db)
    paquete = fu.reunir(m.db, P, DOCS_OK)["paquete"]
    assert rfu.registrar(m.db, P, "URS", 3, paquete) == 1
    (fila,) = rfu.leer(m.db, P, "URS", 3)
    assert fila["proceso"] == "PR1" and fila["proceso_rev"] == paquete["mapa"]["rev"] and sorted(fila["huellas"]) == ["P1", "P2"]


def test_guardar_registra_una_fila_por_proceso():
    m = mundo2()
    rfu.crear_tabla(m.db)
    paquete = fu.reunir(m.db, P, DOCS_OK)["paquete"]
    assert rfu.registrar(m.db, P, "URS", 1, paquete) == 2
    por = {f["proceso"]: f for f in rfu.leer(m.db, P, "URS", 1)}
    assert set(por) == {"PR1", "PR2"} and por["PR2"]["proceso_rev"] == 2 and sorted(por["PR2"]["huellas"]) == ["P1", "P2"]
    assert por["PR2"]["funciones"] == paquete["procesos"][1]["funciones"] and por["PR2"]["funciones"]


def test_registro_es_append_only_y_reintentar_no_duplica():
    m = mundo2()
    rfu.crear_tabla(m.db)
    paquete = fu.reunir(m.db, P, DOCS_OK)["paquete"]
    assert rfu.registrar(m.db, P, "URS", 1, paquete) == 2
    assert rfu.registrar(m.db, P, "URS", 1, paquete) == 0
    assert m.db.execute("SELECT COUNT(*) AS n FROM redactor_fuentes_usadas").fetchone()["n"] == 2
    # el codigo no tiene ninguna sentencia que actualice o borre filas del registro
    fuente = open(os.path.join(os.path.dirname(AQUI), "agentes", "redactor_fuentes_usadas.py"), encoding="utf-8").read().upper()
    assert "UPDATE REDACTOR_FUENTES_USADAS" not in fuente and "DELETE FROM REDACTOR_FUENTES_USADAS" not in fuente


def test_huellas_son_por_paso():
    m = mundo2()
    rfu.crear_tabla(m.db)
    paquete = fu.reunir(m.db, P, DOCS_OK)["paquete"]
    rfu.registrar(m.db, P, "URS", 1, paquete)
    from agentes import mapeador_almacen as alm
    mapa = alm.leer_rev(m.db, P, 2, proceso="PR2")["mapa"]
    esperado = {p["id"]: mapeador_huella.huella_paso(p) for p in mapa["pasos"]}
    por = {f["proceso"]: f for f in rfu.leer(m.db, P, "URS", 1)}
    assert por["PR2"]["huellas"] == esperado and all(len(h) == 64 for h in esperado.values())
    assert "Despachar" not in json.dumps(por) and "Analista" not in json.dumps(por)       # nunca el texto de un paso


def test_documento_viejo_sin_registro():
    m = mundo_ok()
    rfu.crear_tabla(m.db)
    assert rfu.leer(m.db, P, "URS", 7) is None
    paquete = fu.reunir(m.db, P, DOCS_OK)["paquete"]
    rfu.registrar(m.db, P, "URS", 8, paquete)
    assert rfu.leer(m.db, P, "URS", 7) is None and rfu.leer(m.db, P, "HLRA", 8) is None


def test_la_tabla_ausente_no_rompe_y_se_informa():
    m = mundo_ok()
    assert rfu.leer(m.db, P, "URS", 1) is None
    with pytest.raises(Exception):
        rfu.registrar(m.db, P, "URS", 1, fu.reunir(m.db, P, DOCS_OK)["paquete"])


def test_falla_al_registrar_no_deja_documento_a_medias(db, tabla, monkeypatch):
    """El documento ya esta escrito cuando se registra: si el registro falla, el guardado responde ok con la marca de registro pendiente
    (y lo audita) en vez de callarlo; nada se reescribe."""
    mg = MundoGuardar()
    tid = listo(db)
    monkeypatch.setattr(bg.rfu, "registrar", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("falla")))
    r = mg.guardar(db, tid)
    assert r["ok"] is True and r["registro_fuentes_pendiente"] is True and len(mg.escrito) == 1
    assert any("registro de fuentes" in str(e[-1]).lower() for e in mg.eventos)


def test_guardar_registra_las_fuentes_del_paquete(db, tabla):
    mg = MundoGuardar()
    tid = listo(db)
    paquete = {**PAQUETE, "calificado": True, "procesos": [{"codigo": "PR1", "nombre": "Uno", "rev": 4, "funciones": []},
                                                         {"codigo": "PR2", "nombre": "Dos", "rev": 5, "funciones": ["d1:x"]}]}
    r = mg.guardar(db, tid, paquete=paquete)
    assert r["ok"] and "registro_fuentes_pendiente" not in r
    assert {f["proceso"]: f["proceso_rev"] for f in rfu.leer(db, "P1", "HLRA", r["documento"]["rev"])} == {"PR1": 4, "PR2": 5}
