"""«Levantar el manual» (Reedi) contra PostgreSQL de verdad (READ COMMITTED). Se saltea sin SV_PG_PRUEBA_URL.

Reusa la infraestructura de test_lector_carreras_postgres.py (base descartable en 127.0.0.1, servidor real por HTTP,
disparo simultaneo en modo 'libre' y 'puerta'). Proveedor SIMULADO (AGENTES_GUION): nunca se llama a la IA real.
Casos: (1) el arranque crea las tablas nuevas; (2) dos o mas inicios a la vez del mismo manual -> exactamente un 202;
(3) dos manuales del mismo proyecto a la vez con un tope justo -> lo gastado nunca pasa el tope.
"""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import test_lector_carreras_postgres as base  # noqa: E402
from test_lector_carreras_postgres import SrvPg, disparar, sembrar, url_base, pg  # noqa: E402,F401  (fixtures)

pytestmark = base.pytestmark

if base.URL_PRUEBA:
    from test_lector_levantar_rutas import cuerpo_lev, GUION_OK, _una_techo  # noqa: E402

ENV = {"AGENTES_HABILITADOS": "1", "LECTOR_HABILITADO": "1", "LECTOR_LEVANTAR_HABILITADO": "1",
       "LECTOR_REDUCIR_POR_MIN": "1000", "LECTOR_IA_POR_MIN": "1000", "AI_DAILY_LIMIT_PER_USER": "10000",
       "AI_DAILY_LIMIT": "10000", "AI_MONTHLY_LIMIT": "100000"}


def _servidor(url, extra=None):
    d = tempfile.mkdtemp(prefix="sv_pgl_lev_")
    ruta = os.path.join(d, "guion.json")
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(GUION_OK, f)
    return SrvPg(url, d, extra={**ENV, "AGENTES_GUION": ruta, **(extra or {})}), d


def _doc(s, pid, codigo, paginas=3):
    r = requests.post(f"{s.base}/api/projects/{pid}/lector/documentos", timeout=60, json={
        "codigo": codigo, "titulo": "Manual de prueba", "version": "1", "nombre_archivo": "m.pdf", "paginas": paginas,
        "tamano_bytes": 1000, "huella_archivo": "b" * 64, "autorizo": True})
    assert r.status_code == 200, r.text
    g = requests.get(f"{s.base}/api/projects/{pid}/ficha", timeout=60).json()
    filas = [{"id": f["id"], "datos": f["datos"]} for f in g["ficha"]["listas"]["documentos_cliente"]]
    filas.append({"id": None, "datos": {"codigo": codigo, "titulo": "Manual de prueba"},
                  "fuente": {"tipo": "declarado", "ref": "Cliente"}})
    cuerpo = {"base_rev": g["rev"], "cambios": {"listas": {"documentos_cliente": filas}}}
    if g["rev"] > 0:
        cuerpo["motivo"] = "Documento del cliente agregado."
    assert requests.post(f"{s.base}/api/projects/{pid}/ficha", json=cuerpo, timeout=60).status_code == 200
    return r.json()["documento"]["id"]


def _con_espera(f):
    """El servidor atiende dos cuerpos a la vez: un 429 «ocupado» se reintenta (no cuenta como respuesta). Un 429 «limite» falla en el
    acto: contra PostgreSQL el servidor ignora los *_POR_MIN de ENV y rige el limite real (6 por usuario y minuto), asi que cada caso
    tiene que entrar en esa ventana; reintentarlo dejaba la prueba esperando varios minutos."""
    for _ in range(100):
        r = f()
        if r.status_code == 429 and r.json().get("reason") == "ocupado":
            time.sleep(0.3)
            continue
        assert not (r.status_code == 429 and r.json().get("reason") == "limite"), "el caso no entra en el limite por minuto del servidor"
        return r
    return r


def _estimar(s, pid, doc):
    """El cuerpo para iniciar, con el maximo que mostro el servidor ya confirmado."""
    c = cuerpo_lev()
    e = _con_espera(lambda: requests.post(f"{s.base}/api/projects/{pid}/lector/documentos/{doc}/levantar/estimar", json=c, timeout=120))
    assert e.status_code == 200, e.text
    c["confirmo_maximo_usd"] = e.json()["maximo_usd"]
    return c


def _iniciar(s, pid, doc, cuerpo=None):
    c = _estimar(s, pid, doc) if cuerpo is None else cuerpo
    r = _con_espera(lambda: requests.post(f"{s.base}/api/projects/{pid}/lector/documentos/{doc}/levantar", json=c, timeout=120))
    return r.status_code, r.json()


def _esperar_fin(pg, pid, plazo=90):
    limite = time.time() + plazo
    while time.time() < limite:
        n = pg.uno("SELECT COUNT(*) AS n FROM lector_levantamientos WHERE project_id = ? AND estado IN ('en_cola','en_curso')",
                   (pid,))["n"]
        if n == 0:
            return
        time.sleep(0.3)
    raise AssertionError("el levantamiento no termino a tiempo")


@pytest.fixture(scope="module")
def srv_lev(url_base):
    s, d = _servidor(url_base)
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def srv_solo(url_base):
    """Un servidor por caso: la ventana del limite por minuto arranca vacia."""
    s, d = _servidor(url_base)
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def test_arranque_crea_las_tablas_del_levantamiento(srv_lev, pg):
    for t in ("lector_levantamientos", "lector_levantamiento_textos", "lector_levantamiento_decisiones"):
        assert pg.uno("SELECT to_regclass(?) AS t", (t,))["t"] == t


@pytest.mark.parametrize("modo", ["libre", "puerta", "libre", "puerta"])
def test_inicios_simultaneos_del_mismo_manual_solo_uno_arranca(srv_solo, url_base, pg, modo):
    pid = sembrar(pg)
    doc = _doc(srv_solo, pid, "MAN-0001")
    cuerpo = _estimar(srv_solo, pid, doc)       # una sola estimacion: lo simultaneo son los cuatro inicios
    res = disparar(srv_solo, url_base, pid, [lambda: _iniciar(srv_solo, pid, doc, cuerpo) for _ in range(4)], modo)
    estados = sorted(e for e, _ in res)
    assert estados.count(202) == 1, res
    for e, j in res:
        if e != 202:       # los demas: 409 «ya hay uno en marcha», o 200 «reutilizado» si el primero ya termino
            assert (e == 409 and j.get("reason") in ("levantamiento_en_curso", "hay_parcial")) or (e == 200 and j.get("reutilizado")), (e, j)
    _esperar_fin(pg, pid)
    assert pg.uno("SELECT COUNT(*) AS n FROM lector_levantamientos WHERE project_id = ?", (pid,))["n"] == 1


def test_dos_manuales_a_la_vez_no_pasan_el_tope(url_base, pg):
    tope = round(_una_techo() + 0.002, 4)
    s, d = _servidor(url_base, {"LECTOR_TOPE_USD_PROYECTO": str(tope)})
    try:
        pid = sembrar(pg)
        docs = [_doc(s, pid, "MAN-000%d" % i) for i in (1, 2)]
        res = disparar(s, url_base, pid, [lambda x=x: _iniciar(s, pid, x) for x in docs], "libre")
        assert all(e in (202, 409) for e, _ in res), res
        _esperar_fin(pg, pid)
        gastado = pg.uno("SELECT COALESCE(SUM(gastado_usd), 0) AS g FROM lector_levantamientos WHERE project_id = ?", (pid,))["g"]
        assert float(gastado) <= tope + 1e-9
        assert pg.uno("SELECT COUNT(*) AS n FROM lector_lecturas WHERE project_id = ? AND estado = 'en_curso'", (pid,))["n"] == 0
    finally:
        s.stop()
        shutil.rmtree(d, ignore_errors=True)


def test_el_texto_queda_al_terminar_se_puede_volver_a_guardar_y_la_limpieza_corre(srv_lev, pg):
    pid = sembrar(pg)
    doc = _doc(srv_lev, pid, "MAN-0001")
    assert _iniciar(srv_lev, pid, doc)[0] == 202
    _esperar_fin(pg, pid)
    contar = "SELECT COUNT(*) AS n FROM lector_levantamiento_textos WHERE project_id = ?"
    assert pg.uno(contar, (pid,))["n"] == 1
    from agentes import lector_levantamientos as lv
    lv.purgar_textos(pg)
    assert pg.uno(contar, (pid,))["n"] == 1                       # el del vigente no se toca
    pg.execute("DELETE FROM lector_levantamiento_textos WHERE project_id = ?", (pid,))
    estado, j = _iniciar(srv_lev, pid, doc)                       # releer el mismo manual: lo guarda sin volver a pagar
    assert estado == 200 and j["reutilizado"] is True and j["levantamiento"]["con_texto"] is True, j
    assert pg.uno(contar, (pid,))["n"] == 1
