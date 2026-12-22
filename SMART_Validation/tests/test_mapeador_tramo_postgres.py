"""Carreras de la edicion avanzada de Mapi (tramo, editar un mapa cerrado, restaurar) contra PostgreSQL de verdad (READ COMMITTED).
Se saltea sin SV_PG_PRUEBA_URL (Postgres local DESCARTABLE, solo 127.0.0.1). Misma interfaz de conexion que el adaptador del servidor;
los manejadores de las rutas se ejercitan directo, sin proveedor ni red. Datos inventados."""
import json
import os
import sys
import threading
import time
import uuid

import pytest

URL = os.environ.get("SV_PG_PRUEBA_URL", "").strip()
pytestmark = pytest.mark.skipif(not URL, reason="SV_PG_PRUEBA_URL no definida (Postgres de prueba descartable)")
psycopg2 = pytest.importorskip("psycopg2") if URL else None

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agentes import mapeador_almacen as alm, mapeador_modelo as mm, mapeador_procesos as mp, mapeador_rutas as rutas  # noqa: E402
from test_mapeador_procesos_postgres import Pg, url  # noqa: E402,F401  (url: fixture)
from test_mapeador_tramo import linea  # noqa: E402


class _S:
    time = time
    config = type("C", (), {"_IS_PROD": False})
    _db_rollback_quiet = staticmethod(lambda db: None)
    _auditar = staticmethod(lambda *a, **k: True)


@pytest.fixture(autouse=True)
def _servidor_falso(monkeypatch):
    monkeypatch.setattr(rutas, "_S", _S)
    monkeypatch.setattr(rutas, "_funciones", lambda db, pid: [])


def preparar(url, procesos=("PR1",), mapa=None, estado="abierto"):
    c = Pg(url)
    alm.crear_tabla(c)
    mp.asegurar_primero(c, "p1", "ana")
    for codigo in procesos[1:]:
        mp.aplicar(c, "p1", mp.leer_lista(c, "p1")["version"], [{"op": "agregar", "nombre": f"Proceso {codigo}"}], usuario="ana", max_activos=60)
    for cod in procesos:
        m = dict(mapa or linea(10), estado=estado)
        assert alm.guardar(c, "p1", alm.rev_actual(c, "p1", proceso=cod), m, tipo="edicion", turno=0, autor="ana", proceso=cod)
    return c


def llamar(url, metodo, *args, barrera=None):
    h_db = Pg(url)
    envio = {}

    class H(rutas.MapeadorRutas):
        def _send_json(self, estado, cuerpo):
            envio.update(estado=estado, cuerpo=cuerpo)
    try:
        if barrera:
            barrera.wait(timeout=10)
        getattr(H(), metodo)(h_db, "p1", {"u": "ana"}, "ana", "1.1.1.1", *args)
        envio["conexion_sana"] = h_db.estado() != psycopg2.extensions.TRANSACTION_STATUS_INERROR
    finally:
        h_db.close()
    return envio


def en_paralelo(n, fn):
    barrera = threading.Barrier(n)
    salidas = [None] * n

    def hilo(i):
        try:
            salidas[i] = fn(i, barrera)
        except BaseException as e:      # noqa: BLE001
            salidas[i] = e
    hs = [threading.Thread(target=hilo, args=(i,)) for i in range(n)]
    for t in hs:
        t.start()
    for t in hs:
        t.join(60)
    return salidas


def cuerpo_tramo(rev, desde="P3", hasta="P5", enganche="P6"):
    return {"rev": rev, "desde": desde, "hasta": hasta, "incluye_extremos": True,
            "enganches": [{"desde": "P2", "etiqueta": None, "hacia": enganche}], "nuevo_inicio": None, "nuevo_fin": None}


def tipos(c, cod="PR1"):
    return [f["tipo"] for f in c.execute("SELECT tipo FROM mapeador_revisiones WHERE project_id = 'p1' AND proceso = ? ORDER BY rev", (cod,)).fetchall()]


def test_pg_dos_quitar_tramo_a_la_vez_gana_uno(url):
    c = preparar(url)
    res = en_paralelo(8, lambda i, b: llamar(url, "_mp_tramo", "tramo_quitar", cuerpo_tramo(1), "PR1", barrera=b))
    assert all(isinstance(r, dict) for r in res), res
    assert sorted(r["estado"] for r in res) == [200] + [409] * 7, [r["estado"] for r in res]
    assert all(r["cuerpo"].get("reason") == "conflicto_rev" for r in res if r["estado"] == 409)
    assert all(r["conexion_sana"] for r in res)
    assert tipos(c) == ["edicion", "tramo"]
    m = alm.leer_actual(c, "p1")["mapa"]
    assert [r["id"] for r in m["retirados"]] == ["P3", "P4", "P5"] and not ({p["id"] for p in m["pasos"]} & {r["id"] for r in m["retirados"]})
    c.close()


def test_pg_dos_tramos_distintos_en_procesos_distintos_ganan_los_dos(url):
    c = preparar(url, procesos=("PR1", "PR2"))
    res = en_paralelo(2, lambda i, b: llamar(url, "_mp_tramo", "tramo_quitar", cuerpo_tramo(alm.rev_actual(c, "p1", proceso=f"PR{i + 1}")), f"PR{i + 1}", barrera=b))
    assert [r["estado"] for r in res] == [200, 200], res
    assert tipos(c, "PR1") == ["edicion", "tramo"] and tipos(c, "PR2") == ["edicion", "tramo"]
    revs = [f["rev"] for f in c.execute("SELECT rev FROM mapeador_revisiones WHERE project_id = 'p1'").fetchall()]
    assert len(revs) == len(set(revs))
    c.close()


def test_pg_tramo_con_turno_en_curso_es_409_y_no_escribe(url):
    c = preparar(url)
    c.execute("INSERT INTO mapeador_turnos (id, project_id, clave, estado, reserva_usd, creado_por, creado_en, proceso) "
              "VALUES (?, 'p1', ?, 'en_curso', 0.1, 'ana', ?, 'PR1')", (uuid.uuid4().hex, uuid.uuid4().hex, time.time()))
    r = llamar(url, "_mp_tramo", "tramo_quitar", cuerpo_tramo(1), "PR1")
    assert r["estado"] == 409 and r["cuerpo"]["reason"] == "turno_en_curso" and tipos(c) == ["edicion"]
    c.close()


def test_pg_editar_cerrado_dos_a_la_vez(url):
    c = preparar(url, estado="cerrado")
    ops = {"rev": 1, "operaciones": [{"op": "modificar_paso", "paso": "P2", "campo": "quien", "valor": "Planta"}]}
    res = en_paralelo(2, lambda i, b: llamar(url, "_mp_sin_modelo", "editar", ops, "PR1", barrera=b))
    assert sorted(r["estado"] for r in res) == [200, 409], res
    assert tipos(c) == ["edicion", "reapertura", "edicion"]
    m = alm.leer_actual(c, "p1")["mapa"]
    assert m["estado"] == "abierto" and mm.buscar(m, "P2")["quien"]["v"] == "Planta"
    assert all(r["conexion_sana"] for r in res)
    c.close()


def test_pg_retirados_y_sig_id_sobreviven_restaurar_concurrente(url):
    c = preparar(url)
    assert llamar(url, "_mp_tramo", "tramo_quitar", cuerpo_tramo(1), "PR1")["estado"] == 200
    res = en_paralelo(4, lambda i, b: llamar(url, "_mp_sin_modelo", "restaurar", {"rev": 2, "desde": 1}, "PR1", barrera=b))
    assert sorted(r["estado"] for r in res) == [200, 409, 409, 409], res
    m = alm.leer_actual(c, "p1")["mapa"]
    assert mm.valido(m) and not mm.incoherencias(m) and not m.get("retirados")           # P3..P5 volvieron: salen de la lista
    assert m["sig_id"] >= 11 and len(m["pasos"]) == 10
    c.close()
