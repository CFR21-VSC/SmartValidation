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
from _permisos_helper import dar_acceso, sembrar_usuario
from test_lector_rutas import pedir, sql
from test_mapeador_rutas import (BASE, CUERPOS_ESCRITURA, CANARIO, RESP, _fix, auditoria, estado, nuevo, post, srv,  # noqa: F401  (srv: fixture)
                                 turno, _huella, _fix, srv_avanzada_off)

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


# ── rutas por proceso: /mapeador/procesos/{PRn}/{accion} ──────────────────────────────────────────────────────
def rp(pid, codigo, ruta=""):
    return BASE.format(p=pid) + f"/procesos/{codigo}" + ruta


def getp(s, pid, codigo, ruta="", usuario="adm_a"):
    return pedir(s, usuario, "GET", rp(pid, codigo, ruta))


def postp(s, pid, codigo, accion, cuerpo, usuario="adm_a"):
    return pedir(s, usuario, "POST", rp(pid, codigo, "/" + accion), json=cuerpo)


@pytest.fixture(scope="module")
def srv_procesos_off():
    yield from _fix([RESP], MAPEADOR_PROCESOS_HABILITADO="0")


RECHAZOS = ("sin_acceso", "sin_permiso", "superadmin_sin_tareas")


def _clase(r):
    """OK = paso los controles de permiso (aunque el pedido falle por su contenido); si no, el rechazo exacto."""
    razon = r.json().get("reason") if r.headers.get("content-type", "").startswith("application/json") else None
    if r.status_code == 401:
        return "401"
    if razon in RECHAZOS:
        return {"sin_acceso": "404", "sin_permiso": "403"}.get(razon, razon)
    return "OK"


def test_permisos_por_subruta(srv):
    """Lectura = ver_ficha; escritura = usar_ia + ver_proyecto + editar_ficha; sin acceso al proyecto 404; el consentimiento, solo en `turno`."""
    for u, rol in (("cli_a", "client"), ("ana_b", "analyst")):
        sembrar_usuario(srv.db_path, u, rol)
    pid = nuevo(srv, consentimiento=False)
    sembrar_procesos(srv, pid, ("PR1", "activo"))
    dar_acceso(srv.db_path, "cli_a", pid)
    # (usuario, esperado en lectura, esperado en escritura)
    casos = [("adm_a", "OK", "OK"), ("ana_a", "OK", "403"), ("aud_a", "403", "403"), ("cli_a", "401", "401"), (None, "401", "401"),
             ("adm_b", "404", "404"), ("ana_b", "404", "403")]          # analista ajeno: sin usar_ia ni editar_ficha, 403 antes que 404
    cuerpos = {**CUERPOS_ESCRITURA}
    for u, lectura, escritura in casos:
        for ruta in ("/estado", "/revisiones", "/contrato", "/contrato.csv", "/tabla.csv"):
            r = pedir(srv, u, "GET", rp(pid, "PR1", ruta))
            assert _clase(r) == lectura, (u, ruta, r.status_code, r.text[:120])
        for accion, cuerpo in cuerpos.items():
            r = postp(srv, pid, "PR1", accion, cuerpo, u)
            assert _clase(r) == escritura, (u, accion, r.status_code, r.text[:120])
    # la lista y su edicion: mismos permisos
    for u, lectura, escritura in casos:
        assert _clase(pedir(srv, u, "GET", BASE.format(p=pid) + "/procesos")) == lectura, (u, "lista")
        for ruta in ("/procesos/contrato", "/procesos/contrato.csv"):                  # el contrato del proyecto: lectura (ver_ficha)
            r = pedir(srv, u, "GET", BASE.format(p=pid) + ruta)
            assert _clase(r) == lectura, (u, ruta, r.status_code, r.text[:120])
        for ruta in ("/procesos/contrato", "/procesos/contrato.csv", "/procesos/contrato/x"):
            assert pedir(srv, "adm_a", "POST", BASE.format(p=pid) + ruta, json={}).status_code == 404       # nunca se escribe por ahi
        r = pedir(srv, u, "POST", BASE.format(p=pid) + "/procesos/editar", json={"version": 0, "operaciones": [{"op": "agregar", "nombre": "x"}]})
        assert _clase(r) == escritura, (u, "editar", r.status_code, r.text[:120])
    # el consentimiento solo lo exige el turno (que llama al modelo): las demas escrituras no
    r = postp(srv, pid, "PR1", "turno", {"rev": 0, "turno_id": uuid.uuid4().hex, "texto": "hola"})
    assert r.status_code == 403 and r.json()["reason"] == "sin_consentimiento"
    r = postp(srv, pid, "PR1", "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "sin consentimiento"}]})
    assert r.status_code == 200
    # un administrador ajeno al proyecto no ve ni siquiera que el proceso existe
    assert pedir(srv, "adm_b", "GET", rp(pid, "PR9", "/estado")).json()["reason"] == "sin_acceso"


@pytest.mark.parametrize("codigo", ["PR0", "pr1", "PR1000", "PR01", "PR", "PR1x", "XX1", "PR1%2F..%2Fx", "PR-1"])
def test_codigo_mal_formado_404(srv, codigo):
    pid = nuevo(srv)
    sembrar_procesos(srv, pid, ("PR1", "activo"))
    antes = _huella(srv, pid)
    r = pedir(srv, "adm_a", "GET", rp(pid, codigo, "/estado"))
    assert r.status_code == 404
    if r.headers.get("content-type", "").startswith("application/json"):
        assert r.json().get("reason") != "proceso_inexistente"                         # ni siquiera llega a mirar la base
    r = postp(srv, pid, codigo, "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "x"}]})
    assert r.status_code == 404
    assert _huella(srv, pid) == antes


def test_rutas_raras_404(srv):
    pid = nuevo(srv)
    sembrar_procesos(srv, pid, ("PR1", "activo"))
    for resto in ("/procesos/PR1", "/procesos/PR1/", "/procesos/PR1/inventada", "/procesos/PR1/estado/x", "/procesos/PR1/../estado", "/procesos//estado"):
        assert pedir(srv, "adm_a", "GET", BASE.format(p=pid) + resto).status_code == 404, resto
        assert pedir(srv, "adm_a", "POST", BASE.format(p=pid) + resto, json={"rev": 0}).status_code == 404, resto
    assert postp(srv, pid, "PR1", "estado", {"rev": 0}).status_code == 404                 # una accion de lectura no se postea
    assert getp(srv, pid, "PR1", "/editar").status_code == 404                              # ni una de escritura se lee


def test_proceso_inexistente_404(srv):
    pid = nuevo(srv)
    sembrar_procesos(srv, pid, ("PR1", "activo"))
    antes = _huella(srv, pid)
    r = getp(srv, pid, "PR9", "/estado")
    assert r.status_code == 404 and r.json()["reason"] == "proceso_inexistente"
    r = postp(srv, pid, "PR9", "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "x"}]})
    assert r.status_code == 404 and r.json()["reason"] == "proceso_inexistente"
    assert _huella(srv, pid) == antes


def test_proceso_archivado_se_lee_y_no_se_escribe(srv):
    pid = nuevo(srv)
    sembrar_procesos(srv, pid, ("PR1", "activo"), ("PR2", "archivado"))
    sembrar_rev(srv, pid, 1, "PR2", mapa=mapa_con("a"))
    e = getp(srv, pid, "PR2", "/estado")
    assert e.status_code == 200 and e.json()["rev"] == 1 and e.json()["proceso"]["estado"] == "archivado"
    assert getp(srv, pid, "PR2", "/revisiones").status_code == 200 and getp(srv, pid, "PR2", "/tabla.csv").status_code == 200
    antes = _huella(srv, pid)
    for accion, cuerpo in CUERPOS_ESCRITURA.items():
        r = postp(srv, pid, "PR2", accion, {**cuerpo, "rev": 1} if accion != "turno" else {**cuerpo, "rev": 1})
        assert r.status_code == 409 and r.json()["reason"] == "proceso_archivado", accion
    assert _huella(srv, pid) == antes


def test_proceso_fuera_de_alcance_se_lee_y_no_se_escribe(srv):
    pid = nuevo(srv)
    sembrar_procesos(srv, pid, ("PR1", "activo"), ("PR2", "fuera_alcance"))
    assert getp(srv, pid, "PR2", "/estado").status_code == 200
    r = postp(srv, pid, "PR2", "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "x"}]})
    assert r.status_code == 409 and r.json()["reason"] == "proceso_fuera_alcance"


def test_procesos_apagado_503_y_alias_sigue_andando(srv_procesos_off):
    s = srv_procesos_off
    pid = nuevo(s)
    sembrar_procesos(s, pid, ("PR1", "activo"))
    antes = _huella(s, pid)
    r = getp(s, pid, "PR1", "/estado")
    assert r.status_code == 503 and r.json()["reason"] == "procesos_no_habilitados"
    for accion, cuerpo in CUERPOS_ESCRITURA.items():
        r = postp(s, pid, "PR1", accion, cuerpo)
        assert r.status_code == 503 and r.json()["reason"] == "procesos_no_habilitados", accion
    assert _huella(s, pid) == antes
    assert getp(s, pid, "PR1", "/estado", "aud_a").status_code == 403           # el permiso se decide antes que el interruptor
    assert estado(s, pid).status_code == 200                                    # la ruta vieja no depende del interruptor
    assert post(s, pid, "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "ruta vieja"}]}).status_code == 200


def test_dos_procesos_tienen_mapas_y_cierres_independientes(srv):
    pid = nuevo(srv)
    sembrar_procesos(srv, pid, ("PR1", "activo"), ("PR2", "activo"))
    t = postp(srv, pid, "PR2", "turno", {"rev": 0, "turno_id": uuid.uuid4().hex, "texto": "Recibimos la muestra"})
    assert t.status_code == 200 and t.json()["rev"] == 1
    r = postp(srv, pid, "PR2", "confirmar", {"rev": 1, "paso": "P1", "accion": "campos"})
    r = postp(srv, pid, "PR2", "confirmar", {"rev": r.json()["rev"], "paso": "P1", "accion": "paso"})
    assert r.status_code == 200
    c = postp(srv, pid, "PR2", "cerrar", {"rev": r.json()["rev"]})
    assert c.status_code == 200 and c.json()["mapa"]["estado"] == "cerrado" and c.json()["rev"] == 4
    # PR1 sigue abierto y vacio, con su propia revision vigente
    e1, e2 = getp(srv, pid, "PR1", "/estado").json(), getp(srv, pid, "PR2", "/estado").json()
    assert (e1["rev"], e1["mapa"]["estado"], e1["mapa"]["pasos"]) == (0, "abierto", [])
    assert (e2["rev"], e2["mapa"]["estado"]) == (4, "cerrado")
    p1 = postp(srv, pid, "PR1", "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "Paso de PR1"}]})
    assert p1.status_code == 200 and p1.json()["rev"] == 5                                       # el contador es del proyecto
    assert getp(srv, pid, "PR2", "/estado").json()["rev"] == 4 and getp(srv, pid, "PR1", "/estado").json()["rev"] == 5
    assert [x["rev"] for x in getp(srv, pid, "PR1", "/revisiones").json()["revisiones"]] == [5]
    assert [x["rev"] for x in getp(srv, pid, "PR2", "/revisiones").json()["revisiones"]] == [4, 3, 2, 1]
    # una revision de PR2 no se edita con la rev de PR1 y viceversa
    assert postp(srv, pid, "PR2", "reabrir", {"rev": 5}).json()["reason"] == "conflicto_rev"
    assert [r["proceso"] for r in sql(srv, "SELECT proceso FROM mapeador_revisiones WHERE project_id = ? ORDER BY rev", (pid,))] == ["PR2", "PR2", "PR2", "PR2", "PR1"]
    # sin texto libre en la auditoria y con el codigo cuando no es PR1
    detalles = [a["detail"] for a in auditoria(srv, pid)]
    assert any("Mapa de proceso PR2 r4" in d for d in detalles) and any(d.startswith("Mapa de proceso r5") for d in detalles)
    assert CANARIO not in json.dumps(detalles)


def test_cada_respuesta_trae_la_rev_vigente_del_proceso(srv):
    pid = nuevo(srv)
    sembrar_procesos(srv, pid, ("PR1", "activo"), ("PR2", "activo"))
    sembrar_rev(srv, pid, 5, "PR1", mapa=mapa_con("a"))
    sembrar_rev(srv, pid, 8, "PR2", mapa=mapa_con("b"))
    assert getp(srv, pid, "PR1", "/estado").json()["rev"] == 5 and getp(srv, pid, "PR2", "/estado").json()["rev"] == 8
    e = postp(srv, pid, "PR1", "editar", {"rev": 5, "operaciones": [{"op": "agregar_paso", "valor": "x"}]}).json()
    assert e["rev"] == 9
    t = postp(srv, pid, "PR2", "turno", {"rev": 8, "turno_id": uuid.uuid4().hex, "texto": "Recibimos la muestra"}).json()
    assert t["rev"] == 10
    assert getp(srv, pid, "PR1", "/estado").json()["rev"] == 9 and getp(srv, pid, "PR2", "/estado").json()["rev"] == 10
    c = postp(srv, pid, "PR1", "editar", {"rev": 8, "operaciones": [{"op": "agregar_paso", "valor": "y"}]})       # rev de PR2 sobre PR1
    assert c.status_code == 409 and c.json()["reason"] == "conflicto_rev"


def test_deshacer_y_restaurar_en_el_segundo_proceso(srv):
    pid = nuevo(srv)
    sembrar_procesos(srv, pid, ("PR1", "activo"), ("PR2", "activo"))
    sembrar_rev(srv, pid, 1, "PR2", "turno", mapa_con("b1"))
    sembrar_rev(srv, pid, 2, "PR1", "turno", mapa_con("a1"))
    sembrar_rev(srv, pid, 3, "PR2", "turno", mapa_con("b1", "b2"))
    d = postp(srv, pid, "PR2", "deshacer", {"rev": 3})
    assert d.status_code == 200 and [p["proceso"]["v"] for p in d.json()["mapa"]["pasos"]] == ["b1"]
    assert postp(srv, pid, "PR2", "restaurar", {"rev": 4, "desde": 2}).status_code == 404          # la 2 es de PR1
    assert postp(srv, pid, "PR2", "restaurar", {"rev": 4, "desde": 3}).status_code == 200


# ── la lista de procesos: GET procesos y POST procesos/editar ──────────────────────────────────────────────────
LISTA = BASE + "/procesos"


def lista(s, pid, usuario="adm_a"):
    return pedir(s, usuario, "GET", LISTA.format(p=pid))


def editar_lista(s, pid, version, *ops, usuario="adm_a"):
    return pedir(s, usuario, "POST", LISTA.format(p=pid) + "/editar", json={"version": version, "operaciones": list(ops)})


def test_lista_vacia_y_con_migrados_por_http(srv):
    pid = nuevo(srv)
    j = lista(srv, pid).json()
    assert j["ok"] and j["version"] == 0 and j["procesos"] == [] and j["avisos"] == [] and j["puede_editar"] is True
    assert j["limites"] == {"procesos_max": 60, "areas_max": 20, "nombre_max": 80} and j["motor"]["habilitado"]
    sembrar_rev(srv, pid, 1, "PR1", mapa=mapa_con("a"))                                  # un mapa de antes de los procesos
    j = lista(srv, pid).json()
    assert [(p["codigo"], p["nombre"], p["nombre_provisorio"], p["rev"], p["pasos"]) for p in j["procesos"]] == [("PR1", "Proceso 1", True, 1, 1)]
    assert {a["codigo"] for a in j["avisos"]} == {"proceso_sin_mapa_confirmado", "nombre_provisorio"}
    assert sql(srv, "SELECT COUNT(*) AS n FROM mapeador_procesos WHERE project_id = ?", (pid,))[0]["n"] == 0        # leer no escribe


def test_editar_agrega_renombra_archiva_reordena_y_audita_sin_nombres(srv):
    pid = nuevo(srv)
    r = editar_lista(srv, pid, 0, {"op": "agregar", "nombre": f"Recepcion {CANARIO}"}, {"op": "agregar", "nombre": "Estabilidades"},
                     {"op": "agregar", "nombre": "Reclamos"})
    assert r.status_code == 200 and r.json()["version"] == 1 and [a["codigo"] for a in r.json()["aplicadas"]] == ["PR1", "PR2", "PR3"], r.text
    assert [p["nombre"] for p in r.json()["procesos"]] == [f"Recepcion {CANARIO}", "Estabilidades", "Reclamos"]
    r = editar_lista(srv, pid, 1, {"op": "renombrar", "codigo": "PR2", "nombre": f"Estabilidades {CANARIO}-2"}, {"op": "archivar", "codigo": "PR3"},
                     {"op": "reordenar", "codigos": ["PR2", "PR1"]})
    assert r.status_code == 200 and r.json()["version"] == 2
    assert [p["codigo"] for p in r.json()["procesos"]] == ["PR2", "PR1"] and [p["codigo"] for p in r.json()["archivados"]] == ["PR3"]
    assert lista(srv, pid).json()["version"] == 2
    acc = [a for a in auditoria(srv, pid) if a["action"] == "mapeador_procesos"]
    assert [a["detail"] for a in acc] == ["Procesos del mapa v1: agregar PR1; agregar PR2; agregar PR3",
                                          "Procesos del mapa v2: renombrar PR2; archivar PR3; reordenar"]
    assert CANARIO not in json.dumps(auditoria(srv, pid)) and "Estabilidades" not in json.dumps(auditoria(srv, pid))
    assert estado(srv, pid).status_code == 409                                  # dos activos: la ruta vieja pide el proceso


def test_conflicto_lista_devuelve_la_lista_vigente(srv):
    pid = nuevo(srv)
    assert editar_lista(srv, pid, 0, {"op": "agregar", "nombre": "Uno"}).status_code == 200
    r = editar_lista(srv, pid, 0, {"op": "agregar", "nombre": "Otro"})
    assert r.status_code == 409 and r.json()["reason"] == "conflicto_lista" and r.json()["version"] == 1
    assert [p["codigo"] for p in r.json()["procesos"]] == ["PR1"]


def test_todo_o_nada_por_http(srv):
    pid = nuevo(srv)
    editar_lista(srv, pid, 0, {"op": "agregar", "nombre": "Uno"})
    antes = lista(srv, pid).json()
    r = editar_lista(srv, pid, 1, {"op": "agregar", "nombre": "Dos"}, {"op": "renombrar", "codigo": "PR1", "nombre": "Nuevo"}, {"op": "archivar", "codigo": "PR7"})
    assert r.status_code == 404 and r.json()["reason"] == "proceso_inexistente"
    assert lista(srv, pid).json() == antes
    assert sql(srv, "SELECT COUNT(*) AS n FROM audit_events WHERE project_id = ? AND action = 'mapeador_procesos'", (pid,))[0]["n"] == 1
    for malo, estado_http, razon in (({"op": "agregar", "nombre": ""}, 422, "nombre_invalido"), ({"op": "agregar", "nombre": "Uno"}, 409, "nombre_repetido"),
                                    ({"op": "inventada"}, 422, "operacion_invalida"), ({"op": "restaurar", "codigo": "PR1"}, 409, "ya_activo"),
                                    ({"op": "proceso_area", "codigo": "PR1", "area": "AR9"}, 422, "area_inexistente")):
        r = editar_lista(srv, pid, 1, malo)
        assert (r.status_code, r.json()["reason"]) == (estado_http, razon), (malo, r.text)


def test_cuerpo_de_editar_validado(srv):
    pid = nuevo(srv)
    antes = _huella(srv, pid)
    for cuerpo in ({}, {"version": 0}, {"operaciones": []}, {"version": 0, "operaciones": []}, {"version": -1, "operaciones": [{"op": "agregar", "nombre": "x"}]},
                   {"version": True, "operaciones": [{"op": "agregar", "nombre": "x"}]}, {"version": "0", "operaciones": [{"op": "agregar", "nombre": "x"}]},
                   {"version": 0, "operaciones": "x"}, {"version": 0, "operaciones": [{"op": "agregar", "nombre": "x"}] * 61},
                   {"version": 0, "operaciones": [{"op": "agregar", "nombre": "x"}], "extra": 1}, [1, 2], "texto", None):
        r = pedir(srv, "adm_a", "POST", LISTA.format(p=pid) + "/editar", json=cuerpo)
        assert r.status_code == 400, (cuerpo if not isinstance(cuerpo, dict) or len(str(cuerpo)) < 80 else "grande", r.text)
    r = pedir(srv, "adm_a", "POST", LISTA.format(p=pid) + "/editar", data=b"no es json", headers={"Content-Type": "application/json"})
    assert r.status_code == 400
    assert sql(srv, "SELECT COUNT(*) AS n FROM mapeador_procesos WHERE project_id = ?", (pid,))[0]["n"] == 0


def test_proyecto_cerrado_bloquea_editar_procesos(srv):
    pid = nuevo(srv)
    editar_lista(srv, pid, 0, {"op": "agregar", "nombre": "Uno"})
    w(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    r = editar_lista(srv, pid, 1, {"op": "agregar", "nombre": "Dos"})
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado"
    j = lista(srv, pid).json()                                                  # la lectura sigue abierta
    assert j["version"] == 1 and j["bloqueo"] == "proyecto_cerrado" and len(j["procesos"]) == 1


def test_archivar_con_turno_en_curso_http_409(srv):
    pid = nuevo(srv)
    editar_lista(srv, pid, 0, {"op": "agregar", "nombre": "Uno"}, {"op": "agregar", "nombre": "Dos"})
    w(srv, "INSERT INTO mapeador_turnos (id, project_id, clave, estado, reserva_usd, creado_por, creado_en, proceso) "
           "VALUES (?, ?, ?, 'en_curso', 0.1, 'adm_a', ?, 'PR1')", (uuid.uuid4().hex, pid, uuid.uuid4().hex, time.time()))
    r = editar_lista(srv, pid, 1, {"op": "archivar", "codigo": "PR1"})
    assert r.status_code == 409 and r.json()["reason"] == "turno_en_curso"
    assert lista(srv, pid).json()["procesos"][0]["turno_en_curso"] is True
    assert editar_lista(srv, pid, 1, {"op": "archivar", "codigo": "PR2"}).status_code == 200


def test_editar_con_procesos_apagado_503(srv_procesos_off):
    pid = nuevo(srv_procesos_off)
    assert lista(srv_procesos_off, pid).status_code == 503
    r = editar_lista(srv_procesos_off, pid, 0, {"op": "agregar", "nombre": "Uno"})
    assert r.status_code == 503 and r.json()["reason"] == "procesos_no_habilitados"


def test_estados_de_la_lista_por_http(srv):
    pid = nuevo(srv)
    editar_lista(srv, pid, 0, *[{"op": "agregar", "nombre": f"P{i}"} for i in range(4)])
    sembrar_rev(srv, pid, 1, "PR2", mapa=mapa_con("a"))
    j = lista(srv, pid).json()
    assert {p["codigo"]: p["estado_mapa"] for p in j["procesos"]} == {"PR1": "sin_mapa", "PR2": "en_conversacion", "PR3": "sin_mapa", "PR4": "sin_mapa"}
    assert next(p for p in j["procesos"] if p["codigo"] == "PR2")["rev"] == 1
    assert "proceso_sin_mapa_confirmado" in {a["codigo"] for a in j["avisos"]} and "redactores_usan_solo_pr1" not in {a["codigo"] for a in j["avisos"]}


def test_restaurar_y_deshacer_por_http_fusionan_retirados(srv):
    """E1b / B3: volver a una revision vieja no revive ni reusa un id retirado, y el contador no baja."""
    pid = nuevo(srv)
    sembrar_procesos(srv, pid, ("PR1", "activo"))
    m3 = json.loads(mapa_con("a", "b", "c"))
    sembrar_rev(srv, pid, 1, "PR1", "edicion", json.dumps(m3, sort_keys=True))
    m_ahora = dict(m3, pasos=m3["pasos"][:2], sig_id=4, retirados=[
        {"id": "P3", "rev_base": 1, "motivo": "quitado", "huella": "b" * 64, "reemplazado_por": []}])
    sembrar_rev(srv, pid, 2, "PR1", "edicion", json.dumps(m_ahora, sort_keys=True))
    r = post(srv, pid, "restaurar", {"rev": 2, "desde": 1})
    assert r.status_code == 200
    m = r.json()["mapa"]
    assert [p["id"] for p in m["pasos"]] == ["P1", "P2", "P3"] and not m.get("retirados") and m["sig_id"] == 4
    a = post(srv, pid, "editar", {"rev": r.json()["rev"], "operaciones": [{"op": "quitar_paso", "paso": "P3"}]})
    assert a.status_code == 200 and a.json()["mapa"]["retirados"][0]["id"] == "P3"
    r2 = post(srv, pid, "editar", {"rev": a.json()["rev"], "operaciones": [{"op": "agregar_paso", "valor": "nuevo"}]})
    assert r2.json()["mapa"]["pasos"][-1]["id"] == "P4"


# ── E1b / B8: editar un mapa cerrado lo reabre solo; interruptor de la edicion avanzada ────────────────────────
def mapa_cerrado_json(n=3, estado="cerrado"):
    """P1->...->Pn, todos confirmados con quien/donde/dato, Pn final."""
    m = mm.mapa_vacio()
    o = mm.origen("persona", confirmado=True)
    for i in range(1, n + 1):
        p = mm.paso_nuevo(f"P{i}", f"Paso {i}", o)
        p["quien"] = {"v": "Calidad", "o": o}
        p["donde"] = {"v": "LIMS", "o": o, "fuera": False}
        p["dato"] = {"v": "Dato", "o": o, "accion": "crea"}
        p["estado"], p["confirmado_por"], p["confirmado_en"] = "confirmado", "ana", 1.0
        p["fin"] = i == n
        m["pasos"].append(p)
    m["sig_id"], m["inicio"], m["estado"] = n + 1, "P1", estado
    m["conexiones"] = [{"desde": f"P{i}", "hasta": f"P{i + 1}", "o": o} for i in range(1, n)]
    return json.dumps(m, sort_keys=True)


def sembrar_cerrado(s, n=3):
    pid = nuevo(s)
    sembrar_procesos(s, pid, ("PR1", "activo"))
    sembrar_rev(s, pid, 1, "PR1", "cierre", mapa_cerrado_json(n))
    return pid


def tipos_rev(s, pid):
    return [f["tipo"] for f in sql(s, "SELECT tipo FROM mapeador_revisiones WHERE project_id = ? ORDER BY rev", (pid,))]


def test_editar_cerrado_lo_reabre_y_conserva_lo_confirmado(srv):
    pid = sembrar_cerrado(srv)
    antes = _huella(srv, pid)
    r = post(srv, pid, "editar", {"rev": 1, "operaciones": [{"op": "modificar_paso", "paso": "P2", "campo": "quien", "valor": "Planta"}]})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["reabierto"] is True and j["rev"] == 3 and j["mapa"]["estado"] == "abierto"
    assert tipos_rev(srv, pid) == ["cierre", "reapertura", "edicion"]
    est = {p["id"]: p["estado"] for p in j["mapa"]["pasos"]}
    assert est == {"P1": "confirmado", "P2": "borrador", "P3": "confirmado"}
    d = _huella(srv, pid)
    assert d[1] == antes[1] and d[2] == antes[2]                     # ningun turno reservado ni llamada al proveedor
    a = auditoria(srv, pid)
    assert any("mapeador_reapertura" in str(x) for x in a) and any("mapeador_edicion" in str(x) for x in a)


def test_editar_cerrado_sin_efecto_no_reabre_ni_escribe(srv):
    pid = sembrar_cerrado(srv)
    r = post(srv, pid, "editar", {"rev": 1, "operaciones": [{"op": "quitar_decision", "paso": "P2"}]})      # P2 no tiene decision
    assert r.status_code == 422 and r.json()["reason"] == "sin_cambios"
    assert tipos_rev(srv, pid) == ["cierre"] and estado(srv, pid).json()["mapa"]["estado"] == "cerrado"


def test_apagado_todo_como_hoy(srv_avanzada_off):
    pid = sembrar_cerrado(srv_avanzada_off)
    r = post(srv_avanzada_off, pid, "editar", {"rev": 1, "operaciones": [{"op": "modificar_paso", "paso": "P2", "campo": "quien", "valor": "X"}]})
    assert r.status_code == 409 and r.json()["reason"] == "mapa_cerrado" and tipos_rev(srv_avanzada_off, pid) == ["cierre"]
    assert estado(srv_avanzada_off, pid).json()["motor"]["edicion_avanzada"] is False
    pid2 = nuevo(srv_avanzada_off)
    sembrar_procesos(srv_avanzada_off, pid2, ("PR1", "activo"))
    sembrar_rev(srv_avanzada_off, pid2, 1, "PR1", "edicion", mapa_cerrado_json(4, "abierto"))
    r = post(srv_avanzada_off, pid2, "editar", {"rev": 1, "operaciones": [{"op": "mover_paso", "paso": "P2", "despues_de": "P3"}]})
    assert r.status_code == 422 and r.json()["descartadas"] == {"operacion": 1}        # «mover_paso» no existe con el interruptor apagado


def test_proyecto_cerrado_bloquea_editar_un_mapa_cerrado(srv):
    pid = sembrar_cerrado(srv)
    w(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    r = post(srv, pid, "editar", {"rev": 1, "operaciones": [{"op": "modificar_paso", "paso": "P2", "campo": "quien", "valor": "X"}]})
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado" and tipos_rev(srv, pid) == ["cierre"]


def test_mover_paso_desde_la_ruta_editar(srv):
    pid = nuevo(srv)
    sembrar_procesos(srv, pid, ("PR1", "activo"))
    sembrar_rev(srv, pid, 1, "PR1", "edicion", mapa_cerrado_json(4, "abierto"))
    r = post(srv, pid, "editar", {"rev": 1, "operaciones": [{"op": "mover_paso", "paso": "P2", "despues_de": "P3"}]})
    assert r.status_code == 200 and r.json()["aplicadas"] == 1
    assert [p["id"] for p in r.json()["mapa"]["pasos"]] == ["P1", "P3", "P2", "P4"]
    assert estado(srv, pid).json()["motor"]["edicion_avanzada"] is True


def test_editar_cerrado_con_turno_en_curso_es_409(srv):
    pid = sembrar_cerrado(srv)
    w(srv, "INSERT INTO mapeador_turnos (id, project_id, clave, estado, reserva_usd, creado_por, creado_en, proceso) "
           "VALUES ('t9', ?, ?, 'en_curso', 0.1, 'adm_a', ?, 'PR1')", (pid, uuid.uuid4().hex, time.time()))
    r = post(srv, pid, "editar", {"rev": 1, "operaciones": [{"op": "modificar_paso", "paso": "P2", "campo": "quien", "valor": "X"}]})
    assert r.status_code == 409 and r.json()["reason"] == "turno_en_curso" and tipos_rev(srv, pid) == ["cierre"]


def test_editar_cerrado_con_conflicto_deja_reabierto_sin_cambios_y_lo_dice(monkeypatch):
    """Foco 6: el segundo guardado choca (otro escribio entre las dos revisiones). Se arma el manejador sin servidor para forzarlo."""
    import sqlite3
    from agentes import bitacora, lector_lecturas, mapeador_almacen as alm, mapeador_procesos as mpr, mapeador_rutas as rutas

    con = sqlite3.connect(":memory:", isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, updated_at REAL)")
    con.execute("INSERT INTO projects VALUES ('p1', 0)")
    bitacora.crear_tabla(con)
    alm.crear_tabla(con)
    lector_lecturas.crear_tabla(con)
    mpr.asegurar_primero(con, "p1", "ana")
    assert alm.guardar(con, "p1", 0, json.loads(mapa_cerrado_json()), tipo="cierre", turno=0, autor="ana") == 1

    class S:
        time = time
        config = type("C", (), {"_IS_PROD": False})
        _db_rollback_quiet = staticmethod(lambda db: None)
        _auditar = staticmethod(lambda *a, **k: True)
    monkeypatch.setattr(rutas, "_S", S)
    monkeypatch.setattr(rutas, "_funciones", lambda db, pid: [])
    envio = {}

    class H(rutas.MapeadorRutas):
        def _send_json(self, estado, cuerpo):
            envio.update(estado=estado, cuerpo=cuerpo)

    original = alm.guardar
    llamadas = []

    def guardar(db, pid, rev_esperada, mapa, **kw):
        llamadas.append(kw["tipo"])
        if kw["tipo"] == "edicion":                       # entre las dos revisiones se cuela otra escritura
            original(db, pid, rev_esperada, alm.leer_actual(db, pid)["mapa"], tipo="confirmacion", turno=0, autor="otra")
        return original(db, pid, rev_esperada, mapa, **kw)
    monkeypatch.setattr(alm, "guardar", guardar)
    H()._mp_sin_modelo(con, "p1", {"u": "ana"}, "ana", "1.1.1.1", "editar",
                       {"rev": 1, "operaciones": [{"op": "modificar_paso", "paso": "P2", "campo": "quien", "valor": "Planta"}]}, "PR1")
    assert envio["estado"] == 409 and envio["cuerpo"]["reason"] == "conflicto_rev" and envio["cuerpo"]["reabierto"] is True
    assert "quedó reabierto" in envio["cuerpo"]["error"] and llamadas == ["reapertura", "edicion"]
    actual = alm.leer_actual(con, "p1")
    assert actual["mapa"]["estado"] == "abierto" and mm.buscar(actual["mapa"], "P2")["quien"]["v"] == "Calidad"      # sin el cambio
