"""Rutas de Mapi con varios procesos contra server.py real (proceso aparte, base descartable, proveedor SIMULADO).
Sin red ni clave real. Datos inventados. Cada prueba arma su proyecto."""
import json
import sqlite3
import sys
import time
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentes import mapeador_modelo as mm
from test_lector_rutas import pedir, sql
from test_mapeador_rutas import (BASE, CUERPOS_ESCRITURA, CANARIO, RESP, _fix, auditoria, estado, nuevo, post, srv,  # noqa: F401  (srv: fixture)
                                 turno, _huella)

MAPA_VACIO = json.dumps(mm.mapa_vacio(), sort_keys=True)


def w(s, consulta, args=()):
    con = sqlite3.connect(s.db_path, timeout=10)
    try:
        con.execute(consulta, args)
        con.commit()
    finally:
        con.close()


def sembrar_procesos(s, pid, *procesos):
    """Filas de procesos sembradas a mano: (codigo, estado). La lista queda en version 1 con el contador al dia."""
    ahora = time.time()
    con = sqlite3.connect(s.db_path, timeout=10)
    try:
        for n, (codigo, est) in enumerate(procesos, 1):
            con.execute("INSERT INTO mapeador_procesos (id, project_id, codigo, nombre, nombre_norm, orden, estado, origen, creado_por, creado_en) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, 'persona', 'adm_a', ?)",
                        (f"{pid}:{codigo}", pid, codigo, f"Proceso {codigo}", f"proceso {codigo.lower()}", n, est, ahora))
        con.execute("INSERT INTO mapeador_procesos_lista (project_id, version, sig_codigo, sig_area, actualizado_en) VALUES (?, 1, ?, 1, ?) "
                    "ON CONFLICT DO NOTHING", (pid, len(procesos) + 1, ahora))
        con.commit()
    finally:
        con.close()


def sembrar_rev(s, pid, rev, proceso, tipo="edicion", mapa=None):
    w(s, "INSERT INTO mapeador_revisiones (id, project_id, rev, mapa_json, tipo, turno, autor, creado_en, proceso) "
         "VALUES (?, ?, ?, ?, ?, 0, 'seed', ?, ?)", (uuid.uuid4().hex, pid, rev, mapa or MAPA_VACIO, tipo, time.time(), proceso))


def mapa_con(*valores):
    m = mm.mapa_vacio()
    o = mm.origen("persona", confirmado=True)
    for v in valores:
        m["sig_id"] += 1
        m["pasos"].append(mm.paso_nuevo(f"P{m['sig_id'] - 1}", v, o))
    return json.dumps(m, sort_keys=True)


GET = ("", "/revisiones", "/contrato", "/contrato.csv", "/tabla.csv")


def test_alias_con_dos_procesos_es_409_en_cada_accion(srv):
    pid = nuevo(srv)
    sembrar_procesos(srv, pid, ("PR1", "activo"), ("PR2", "activo"))
    antes = _huella(srv, pid)
    for ruta in GET:
        r = pedir(srv, "adm_a", "GET", BASE.format(p=pid) + ruta)
        assert r.status_code == 409 and r.json()["reason"] == "proceso_requerido", ruta
    for accion, cuerpo in CUERPOS_ESCRITURA.items():
        r = post(srv, pid, accion, cuerpo)
        assert r.status_code == 409 and r.json()["reason"] == "proceso_requerido", accion
    assert _huella(srv, pid) == antes                       # ni revisiones, ni turnos, ni corridas


def test_alias_con_un_archivado_sigue_andando(srv):
    pid = nuevo(srv)
    sembrar_procesos(srv, pid, ("PR1", "activo"), ("PR2", "archivado"))
    r = post(srv, pid, "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "Paso de PR1"}]})
    assert r.status_code == 200 and r.json()["rev"] == 1
    assert sql(srv, "SELECT proceso FROM mapeador_revisiones WHERE project_id = ?", (pid,)) == [{"proceso": "PR1"}]
    sembrar_procesos(srv, nuevo(srv), ("PR1", "archivado"), ("PR2", "activo"))      # el unico activo es PR2 (PR1 archivado): actua sobre PR2
    pid2 = sql(srv, "SELECT project_id FROM mapeador_procesos ORDER BY rowid DESC LIMIT 1")[0]["project_id"]
    r = post(srv, pid2, "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "Paso de PR2"}]})
    assert r.status_code == 200
    assert sql(srv, "SELECT proceso FROM mapeador_revisiones WHERE project_id = ?", (pid2,)) == [{"proceso": "PR2"}]
    assert estado(srv, pid2).json()["proceso"]["codigo"] == "PR2"


def test_alias_sin_activos_con_lista_no_vacia_es_409(srv):
    pid = nuevo(srv)
    sembrar_procesos(srv, pid, ("PR1", "archivado"), ("PR2", "fuera_alcance"))
    assert estado(srv, pid).status_code == 409
    r = post(srv, pid, "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "x"}]})
    assert r.status_code == 409 and r.json()["reason"] == "proceso_requerido"


def test_escribir_persiste_la_fila_de_PR1(srv):
    # proyecto con una revision que dejo una instancia anterior (sin fila de proceso)
    pid = nuevo(srv)
    sembrar_rev(srv, pid, 1, "PR1", mapa=mapa_con("Paso viejo"))
    assert sql(srv, "SELECT COUNT(*) AS n FROM mapeador_procesos WHERE project_id = ?", (pid,))[0]["n"] == 0
    e = estado(srv, pid).json()
    assert e["rev"] == 1 and e["proceso"] == {"codigo": "PR1", "nombre": "Proceso 1", "nombre_provisorio": True, "estado": "activo"}
    assert sql(srv, "SELECT COUNT(*) AS n FROM mapeador_procesos WHERE project_id = ?", (pid,))[0]["n"] == 0      # leer no escribe
    r = post(srv, pid, "editar", {"rev": 1, "operaciones": [{"op": "agregar_paso", "valor": "Otro"}]})
    assert r.status_code == 200 and r.json()["rev"] == 2
    f = sql(srv, "SELECT codigo, estado, origen, nombre_provisorio FROM mapeador_procesos WHERE project_id = ?", (pid,))
    assert f == [{"codigo": "PR1", "estado": "activo", "origen": "migrado", "nombre_provisorio": 1}]
    assert sql(srv, "SELECT version, sig_codigo FROM mapeador_procesos_lista WHERE project_id = ?", (pid,)) == [{"version": 1, "sig_codigo": 2}]
    # proyecto sin mapa: la primera escritura tambien crea la lista
    pid2 = nuevo(srv)
    assert post(srv, pid2, "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "Primero"}]}).status_code == 200
    assert sql(srv, "SELECT codigo FROM mapeador_procesos WHERE project_id = ?", (pid2,)) == [{"codigo": "PR1"}]


def test_deshacer_y_restaurar_no_cruzan_procesos(srv):
    pid = nuevo(srv)
    sembrar_procesos(srv, pid, ("PR1", "activo"), ("PR2", "archivado"))       # PR2 solo aporta revisiones intercaladas
    sembrar_rev(srv, pid, 1, "PR1", "turno", mapa_con("a"))
    sembrar_rev(srv, pid, 2, "PR2", "turno", mapa_con("b1", "b2", "b3"))
    sembrar_rev(srv, pid, 3, "PR1", "turno", mapa_con("a", "a2"))
    sembrar_rev(srv, pid, 4, "PR2", "turno", mapa_con("b1"))
    assert estado(srv, pid).json()["rev"] == 3                                   # la rev vigente es la del proceso, no la del proyecto
    d = post(srv, pid, "deshacer", {"rev": 3})
    assert d.status_code == 200 and [p["proceso"]["v"] for p in d.json()["mapa"]["pasos"]] == ["a"]
    assert d.json()["rev"] == 5                                                  # numeros compartidos con el proyecto (con saltos)
    assert post(srv, pid, "restaurar", {"rev": 5, "desde": 2}).status_code == 404         # la 2 es de PR2
    assert post(srv, pid, "restaurar", {"rev": 5, "desde": 4}).status_code == 404         # la 4 tambien
    assert post(srv, pid, "restaurar", {"rev": 5, "desde": 9}).status_code == 400
    r = post(srv, pid, "restaurar", {"rev": 5, "desde": 3})
    assert r.status_code == 200 and len(r.json()["mapa"]["pasos"]) == 2 and r.json()["rev"] == 6
    assert [x["rev"] for x in pedir(srv, "adm_a", "GET", BASE.format(p=pid) + "/revisiones").json()["revisiones"]] == [6, 5, 3, 1]


def test_turno_en_curso_de_otro_proceso_no_frena_editar_pero_si_otro_turno(srv):
    pid = nuevo(srv)
    sembrar_procesos(srv, pid, ("PR1", "activo"), ("PR2", "archivado"))
    w(srv, "INSERT INTO mapeador_turnos (id, project_id, clave, estado, reserva_usd, creado_por, creado_en, proceso) "
           "VALUES ('t1', ?, ?, 'en_curso', 0.1, 'adm_a', ?, 'PR2')", (pid, uuid.uuid4().hex, time.time()))
    e = estado(srv, pid).json()
    assert e["turno_en_curso"] is True and e["turno_en_curso_proceso"] is False
    r = post(srv, pid, "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "sigue andando"}]})
    assert r.status_code == 200
    r = turno(srv, pid, 1)
    assert r.status_code == 409 and r.json()["reason"] == "turno_en_curso"                  # el cerrojo es del proyecto
    w(srv, "UPDATE mapeador_turnos SET proceso = 'PR1'")
    r = post(srv, pid, "editar", {"rev": 1, "operaciones": [{"op": "agregar_paso", "valor": "ahora no"}]})
    assert r.status_code == 409 and r.json()["reason"] == "turno_en_curso"                  # uno del mismo proceso si frena


def test_el_cierre_de_proyecto_gana_a_la_resolucion(srv):
    pid = nuevo(srv)
    sembrar_procesos(srv, pid, ("PR1", "activo"), ("PR2", "activo"))
    w(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    for accion, cuerpo in CUERPOS_ESCRITURA.items():
        r = post(srv, pid, accion, cuerpo)
        assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", accion
    assert estado(srv, pid).json()["reason"] == "proceso_requerido"                          # la lectura no se bloquea por cierre: pide el proceso


def test_turno_sobre_proceso_archivado_en_el_medio_no_deja_turno_huerfano(srv):
    """Si el unico proceso se archiva entre la resolucion y la reserva, la reserva lo detecta y no deja el turno en curso."""
    pid = nuevo(srv)
    sembrar_procesos(srv, pid, ("PR1", "activo"))
    w(srv, "UPDATE mapeador_procesos SET estado = 'archivado' WHERE project_id = ?", (pid,))
    r = turno(srv, pid, 0)
    assert r.status_code == 409 and r.json()["reason"] == "proceso_requerido"
    assert sql(srv, "SELECT COUNT(*) AS n FROM mapeador_turnos WHERE project_id = ?", (pid,))[0]["n"] == 0


def test_ids_de_paso_estables_entre_revisiones(srv):
    """Un id de paso nunca pasa a nombrar a otro paso y sig_id nunca baja, tras editar, restaurar y deshacer."""
    pid = nuevo(srv)
    vistos, sig_max, rev = {}, 0, 0

    def mirar(j):
        nonlocal sig_max, rev
        assert j["mapa"]["sig_id"] >= sig_max
        sig_max = j["mapa"]["sig_id"]
        for p in j["mapa"]["pasos"]:
            assert vistos.setdefault(p["id"], p["proceso"]["v"]) == p["proceso"]["v"], p["id"]       # el id sigue siendo el mismo paso
        rev = j["rev"]
        return j

    def editar(valor):
        r = post(srv, pid, "editar", {"rev": rev, "operaciones": [{"op": "agregar_paso", "valor": valor}]})
        assert r.status_code == 200
        return mirar(r.json())

    editar("uno"); editar("dos")
    mirar(turno(srv, pid, rev).json())                                  # un turno agrega mas pasos
    mirar(post(srv, pid, "deshacer", {"rev": rev}).json())
    editar("tres")
    mirar(post(srv, pid, "restaurar", {"rev": rev, "desde": 1}).json())
    editar("cuatro")
    mirar(post(srv, pid, "restaurar", {"rev": rev, "desde": 3}).json())
    editar("cinco"); editar("seis")
    mirar(post(srv, pid, "restaurar", {"rev": rev, "desde": 2}).json())
    editar("siete")
    assert len(vistos) >= 7
