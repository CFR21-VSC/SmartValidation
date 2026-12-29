"""El texto del manual (por pagina) se conserva despues de leerlo bien, solo para el levantamiento vigente de cada documento.

Unidades sobre el almacen (SQLite) y recorrido por las rutas reales con proveedor SIMULADO (AGENTES_GUION): sin red ni clave real.
Datos inventados.
"""
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _frs_helper import req, urs_doc  # noqa: E402
from _redactor_helper import sembrar_documento  # noqa: E402
from agentes import lector_levantamientos as lv  # noqa: E402
from test_lector_levantar_rutas import (GUION_OK, cuerpo_lev, esperar, estimar, iniciar, preparar, resultado,  # noqa: E402
                                        ruta)
from test_lector_levantar_trabajo import DEP_OK, P, Mundo, bloque, paginas  # noqa: E402
from test_lector_rutas import auditoria, pedir, sql  # noqa: E402
from test_redactor_urs_rutas import _fixture  # noqa: E402

DOC = "d" * 32
OK = [bloque(0), bloque(1), bloque(2), DEP_OK]


# ── almacen ────────────────────────────────────────────────────────────────

@pytest.fixture
def mundo(tmp_path):
    m = Mundo(str(tmp_path / "lev.db"), OK * 3)
    yield m
    m.con.close()


def _leer(m, pags=None, techo=1.0):
    lid = m.crear(pags, techo=techo)
    m.correr()
    return lid


def _otras(n=3):
    return [{"n": p["n"], "texto": p["texto"] + "\nversion nueva"} for p in paginas(n)]


def test_al_terminar_bien_el_texto_queda(mundo):
    lid = _leer(mundo)
    assert mundo.get(lid)["estado"] == "listo" and mundo.get(lid)["con_texto"] is True
    assert lv.cargar_texto(mundo.db, lid) == paginas()


def test_cancelado_por_el_trabajador_borra_el_texto(mundo):
    lid = mundo.crear()
    lv.tomar_siguiente(mundo.db, mundo.t._duenio)
    assert lv.finalizar(mundo.db, lid, estado="cancelado", error_codigo=None, gastado_usd=0, duenio=mundo.t._duenio)
    assert lv.cargar_texto(mundo.db, lid) is None


def test_un_levantamiento_nuevo_no_le_quita_el_texto_al_vigente_hasta_reemplazarlo(mundo):
    a = _leer(mundo)
    b = mundo.crear(_otras())
    assert lv.cargar_texto(mundo.db, a) and lv.cargar_texto(mundo.db, b)     # «a» sigue vigente mientras «b» se lee
    mundo.prov._guion[:] = OK
    assert mundo.correr() == "listo"
    assert lv.cargar_texto(mundo.db, a) is None and lv.cargar_texto(mundo.db, b)


def test_si_el_nuevo_se_cancela_el_vigente_conserva_su_texto(mundo):
    a = _leer(mundo)
    b = mundo.crear(_otras())
    assert lv.pedir_cancelacion(mundo.db, P, b) == "cancelado"
    assert lv.cargar_texto(mundo.db, a) and lv.cargar_texto(mundo.db, b) is None


def test_la_limpieza_borra_el_texto_de_lo_que_no_es_vigente_y_de_documentos_retirados(mundo):
    a = _leer(mundo)
    viejo = "f" * 32
    mundo.con.execute("INSERT INTO lector_levantamientos SELECT ?, project_id, documento_id, clave, huella_texto, paginas, caracteres, "
                      "modelo, versiones_json, estado, bloques_total, bloques_hechos, estimado_usd, techo_usd, gastado_usd, cancelar, "
                      "error_codigo, progreso_json, resultado_json, depuracion_json, creado_por, creado_en - 100, actualizado_en, "
                      "terminado_en, duenio, reanudado_por FROM lector_levantamientos WHERE id = ?", (viejo, a))
    mundo.con.execute("INSERT INTO lector_levantamiento_textos VALUES (?, ?, ?)", (viejo, P, lv._comprimir(paginas())))
    lv.purgar_textos(mundo.db)
    assert lv.cargar_texto(mundo.db, viejo) is None and lv.cargar_texto(mundo.db, a)
    mundo.con.execute("UPDATE lector_documentos SET retirado_en = 1.0 WHERE id = ?", (DOC,))
    lv.purgar_textos(mundo.db)
    assert lv.cargar_texto(mundo.db, a) is None


def test_guardar_texto_solo_en_el_vigente_sin_texto_y_con_la_misma_huella(mundo):
    a = _leer(mundo)
    lv.borrar_texto(mundo.db, a)
    assert lv.guardar_texto_vigente(mundo.db, P, a, _otras()) is False          # otro texto: no
    assert lv.guardar_texto_vigente(mundo.db, "otro", a, paginas()) is False    # otro proyecto: no
    assert lv.guardar_texto_vigente(mundo.db, P, a, paginas()) is True
    assert lv.cargar_texto(mundo.db, a) == paginas()
    assert lv.guardar_texto_vigente(mundo.db, P, a, paginas()) is False         # ya lo tiene
    mundo.prov._guion[:] = OK
    b = _leer(mundo, _otras())
    assert lv.guardar_texto_vigente(mundo.db, P, a, paginas()) is False         # ya no es el vigente
    assert lv.cargar_texto(mundo.db, a) is None and lv.cargar_texto(mundo.db, b)


# ── por las rutas reales ───────────────────────────────────────────────────

@pytest.fixture(scope="module")
def srv():
    yield from _fixture(GUION_OK, LECTOR_HABILITADO="1", LECTOR_LEVANTAR_HABILITADO="1", REDACTORES_HABILITADOS="FRS",
                        LECTOR_REDUCIR_POR_MIN="1000")


def _textos(s, pid):
    return sql(s, "SELECT COUNT(*) AS n FROM lector_levantamiento_textos WHERE project_id = ?", (pid,))[0]["n"]


def _guion(s, pasos):
    s.ruta_guion.write_text(json.dumps(pasos), encoding="utf-8")


def _leer_por_rutas(s):
    _guion(s, GUION_OK)
    pid, doc = preparar(s)
    r = iniciar(s, pid, doc)
    assert r.status_code == 202, r.text
    lid = r.json()["levantamiento"]["id"]
    assert esperar(s, pid, lid)["estado"] == "listo"
    for it in resultado(s, pid, lid).json()["items"]:
        r = pedir(s, "adm_a", "POST", ruta(pid, f"levantamientos/{lid}/decisiones"), json={"clave": it["clave"], "decision": "usa"})
        assert r.status_code == 200, r.text
    import sqlite3
    con = sqlite3.connect(s.db_path, timeout=10)
    con.execute("UPDATE projects SET gamp_category = 'GAMP 4', gamp_origen = 'persona' WHERE id = ?", (pid,))
    con.execute("DELETE FROM documents WHERE project_id = ?", (pid,))       # el URS de relleno del sembrado del proyecto
    con.commit()
    con.close()
    sembrar_documento(s, pid, "URS", urs_doc())
    return pid, doc, lid


def _frs(s, pid, metodo, resto, **kw):
    return pedir(s, "adm_a", metodo, f"/api/projects/{pid}/redactor/FRS/{resto}", **kw)


def test_leido_el_manual_el_frs_recibe_la_pagina_y_ningun_endpoint_devuelve_el_texto(srv):
    pid, doc, lid = _leer_por_rutas(srv)
    assert _textos(srv, pid) == 1
    p = _frs(srv, pid, "GET", "precondiciones").json()
    assert p["listo"] is True and "manual_sin_texto" not in p["avisos"], p
    # una regla que solo cita la pagina 3: el servidor la acepta solo si esa pagina viajo en el mensaje de la tanda
    regla = req("regla", "se toma el prefijo del sector y se le agrega un correlativo propio", ("URS-001",),
                [{"tipo": "pagina", "ref": "MAN:p3"}], rotulo="Código de muestra", entradas="prefijo del sector y correlativo",
                resultado="código único de la muestra")
    vacia = {"requisitos": [], "sin_funcion": [], "logica_no_documentada": []}
    _guion(srv, [{**vacia, "requisitos": [regla]}] + [vacia] * 20)
    e = _frs(srv, pid, "POST", "estimar", json={"modo": "nuevo"}).json()
    r = _frs(srv, pid, "POST", "trabajos", json={"modo": "nuevo", "confirmo_maximo_usd": e["maximo_usd"]})
    assert r.status_code == 202, r.text
    tid = r.json()["trabajo"]["id"]
    fin = time.time() + 40
    while _frs(srv, pid, "GET", f"trabajos/{tid}").json()["trabajo"]["estado"] in ("en_cola", "en_curso"):
        assert time.time() < fin
        time.sleep(0.2)
    pr = _frs(srv, pid, "GET", f"trabajos/{tid}/propuesta?limite=100").json()
    reglas = [f for f in pr["filas"] if f["clase"] == "regla"]
    assert len(reglas) == 1 and "MAN pág. 3" in reglas[0]["fuente"], pr["trabajo"]["descartados"]
    # ninguna respuesta lleva el texto guardado de las paginas
    frase = cuerpo_lev()["paginas"][0]["lineas"][2]["t"]
    base = f"/api/projects/{pid}"
    respuestas = [json.dumps(pr), json.dumps(p), json.dumps(e)] + [pedir(srv, "adm_a", "GET", base + x).text for x in (
        "/lector/documentos", "/lector/levantamientos", f"/lector/levantamientos/{lid}", f"/lector/levantamientos/{lid}/resultado",
        f"/lector/levantamientos/{lid}/exportar", "/redactor/estado", f"/redactor/FRS/trabajos/{tid}", "/documents",
        "/coherence-pack?for=FRS")]
    assert all(frase not in t and "paginas_z" not in t for t in respuestas)
    assert frase not in json.dumps(auditoria(srv, pid), default=str, ensure_ascii=False)


def test_aviso_de_manual_sin_texto_y_releerlo_lo_guarda_sin_costo(srv):
    pid, doc, lid = _leer_por_rutas(srv)
    import sqlite3
    con = sqlite3.connect(srv.db_path, timeout=10)
    con.execute("DELETE FROM lector_levantamiento_textos WHERE project_id = ?", (pid,))     # leido antes de este cambio
    con.commit()
    con.close()
    time.sleep(0.1)
    p = _frs(srv, pid, "GET", "precondiciones").json()
    assert "manual_sin_texto" in p["avisos"] and p["detalle"]["manual_sin_texto"] == {"n": 1} and p["listo"] is True
    e = estimar(srv, pid, doc).json()
    assert e["existente"]["listo"] == lid and e["falta_texto"] is True
    lecturas = sql(srv, "SELECT COUNT(*) AS n FROM lector_lecturas WHERE project_id = ?", (pid,))[0]["n"]
    r = iniciar(srv, pid, doc)
    assert r.status_code == 200 and r.json()["reutilizado"] is True and r.json()["levantamiento"]["con_texto"] is True, r.text
    assert _textos(srv, pid) == 1
    assert sql(srv, "SELECT COUNT(*) AS n FROM lector_lecturas WHERE project_id = ?", (pid,))[0]["n"] == lecturas   # sin costo
    assert estimar(srv, pid, doc).json()["falta_texto"] is False
    p = _frs(srv, pid, "GET", "precondiciones").json()
    assert "manual_sin_texto" not in p["avisos"] and "manual_sin_texto" not in p["detalle"]
    assert "lector_levantamiento_texto_guardado" in [a["action"] for a in auditoria(srv, pid)]


def test_borrar_el_proyecto_borra_el_texto_de_un_levantamiento_listo(srv):
    pid, doc, lid = _leer_por_rutas(srv)
    assert _textos(srv, pid) == 1
    assert pedir(srv, "sa", "DELETE", f"/api/projects/{pid}").status_code == 200
    assert _textos(srv, pid) == 0
