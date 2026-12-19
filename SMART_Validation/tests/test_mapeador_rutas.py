"""Rutas de Mapi contra server.py real (proceso aparte, base descartable, proveedor SIMULADO por AGENTES_GUION).
Sin red ni clave real. Datos inventados. Cada prueba arma su proyecto."""
import json
import shutil
import sys
import tempfile
import threading
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _permisos_helper import sembrar_usuario
from test_hallazgos_servidor import Srv
from test_lector_rutas import SECRET, nuevo, pedir, sql, auditoria

CANARIO = "CANARIO-MAPI-5521"
BASE = "/api/projects/{p}/mapeador"
K = ("op", "paso", "paso_b", "campo", "valor", "accion_dato", "fuera_sistema", "despues_de", "hasta", "salidas", "fuente", "cita",
     "funcion_id", "motivo")


def op(**kw):
    d = {k: None for k in K}
    d["fuente"] = "propuesto"
    d.update(kw)
    return d


RESP = {"operaciones": [
    op(op="agregar_paso", paso="n1", valor="Recibir la muestra", fuente="persona", cita="recibimos la muestra"),
    op(op="modificar_paso", paso="n1", campo="quien", valor="Recepción", fuente="persona", cita="recepcion"),
    op(op="modificar_paso", paso="n1", campo="donde", valor="Planilla de ingreso", fuera_sistema=True, fuente="persona", cita="planilla"),
    op(op="modificar_paso", paso="n1", campo="dato", valor="Datos de la muestra", accion_dato="crea", fuente="propuesto"),
    op(op="marcar_fin", paso="n1"),
],
    "pregunta": {"texto": "¿Quién confirma la recepción?", "sobre_paso": "n1", "campo": "quien", "opciones": ["Calidad", "Producción"]},
    "resumen_para_confirmar": "La muestra se recibe en Recepción."}
TEXTO1 = f"Recibimos la muestra en recepcion y la anotamos en la planilla {CANARIO}"


def _tid():
    return uuid.uuid4().hex


def _servidor(guion, **env):
    d = tempfile.mkdtemp(prefix="sv_mapi_")
    ruta = Path(d) / "guion.json"
    ruta.write_text(json.dumps(guion), encoding="utf-8")
    base = {"AGENTES_HABILITADOS": "1", "MAPEADOR_HABILITADO": "1", "LECTOR_IA_POR_MIN": "1000", "AI_DAILY_LIMIT_PER_USER": "10000",
            "AI_DAILY_LIMIT": "10000", "AI_MONTHLY_LIMIT": "100000", "ANTHROPIC_API_KEY": "", "AGENTES_GUION": str(ruta)}
    base.update(env)
    s = Srv(d, AUTH_SECRET_KEY=SECRET, **base)
    for u, rol in (("adm_a", "admin"), ("adm_b", "admin"), ("ana_a", "analyst"), ("aud_a", "auditor")):
        sembrar_usuario(s.db_path, u, rol)
    sembrar_usuario(s.db_path, "sa", "admin", superadmin=True)
    return s, d


def _fix(guion, **env):
    s, d = _servidor(guion, **env)
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def srv():
    yield from _fix([RESP])


@pytest.fixture(scope="module")
def srv_apagado():
    yield from _fix([RESP], MAPEADOR_HABILITADO="0")


@pytest.fixture(scope="module")
def srv_agentes_apagados():
    yield from _fix([RESP], AGENTES_HABILITADOS="0")


@pytest.fixture(scope="module")
def srv_tope():
    yield from _fix([RESP], LECTOR_TOPE_USD_PROYECTO="0.0001")


@pytest.fixture(scope="module")
def srv_malo():
    yield from _fix(["no es json", "tampoco"])


@pytest.fixture(scope="module")
def srv_error():
    yield from _fix([{"_error": "conexion", "tokens_entrada": 100, "tokens_salida": 10}])


def turno(s, pid, rev, texto=TEXTO1, usuario="adm_a", **extra):
    c = {"rev": rev, "turno_id": _tid(), "texto": texto}
    c.update(extra)
    return pedir(s, usuario, "POST", BASE.format(p=pid) + "/turno", json=c)


def estado(s, pid, usuario="adm_a"):
    return pedir(s, usuario, "GET", BASE.format(p=pid))


def post(s, pid, ruta, cuerpo, usuario="adm_a"):
    return pedir(s, usuario, "POST", BASE.format(p=pid) + "/" + ruta, json=cuerpo)


# ── permisos y alcance ────────────────────────────────────────────────────────────────────────────────────
def test_lectura_y_permisos(srv):
    pid = nuevo(srv)
    r = estado(srv, pid)
    assert r.status_code == 200 and r.json()["rev"] == 0 and r.json()["mapa"]["pasos"] == []
    assert r.json()["puede_editar"] is True and r.json()["huecos"][0]["tipo"] == "sin_pasos"
    assert r.json()["motor"]["habilitado"] is True and r.json()["estimado_usd"] > 0
    assert estado(srv, pid, "ana_a").status_code == 200 and estado(srv, pid, "ana_a").json()["puede_editar"] is False
    assert estado(srv, pid, "aud_a").status_code == 403
    assert estado(srv, pid, "adm_b").status_code == 404        # proyecto ajeno
    assert pedir(srv, None, "GET", BASE.format(p=pid)).status_code == 401
    assert estado(srv, "proj_inexistente", "adm_a").status_code == 404
    for u, esperado in (("ana_a", 403), ("aud_a", 403), ("adm_b", 404)):
        assert turno(srv, pid, 0, usuario=u).status_code == esperado
        assert post(srv, pid, "cerrar", {"rev": 0}, u).status_code == esperado
    assert pedir(srv, None, "POST", BASE.format(p=pid) + "/turno", json={"rev": 0}).status_code == 401
    assert estado(srv, pid, "sa").status_code in (200, 403)
    assert turno(srv, pid, 0, usuario="sa").status_code == 403    # el superadministrador no trabaja dentro del proyecto


# ── un turno completo ──────────────────────────────────────────────────────────────────────────────────────
def test_turno_origen_bitacora_y_sin_texto_libre(srv):
    pid = nuevo(srv)
    r = turno(srv, pid, 0)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["rev"] == 1 and j["aplicadas"] == 5 and j["pregunta"]["opciones"] == ["Calidad", "Producción"]
    p = j["mapa"]["pasos"][0]
    assert p["id"] == "P1" and p["quien"]["o"]["t"] == "persona" and p["donde"]["fuera"] is True
    assert p["dato"]["o"]["t"] == "propuesto" and p["estado"] == "borrador"
    assert any(h["tipo"] == "propuesto_sin_confirmar" for h in j["huecos"])
    filas = sql(srv, "SELECT agente, entrada_chars, entrada_sha256, salida_json, costo_usd FROM agent_runs WHERE project_id = ?", (pid,))
    assert len(filas) == 1 and filas[0]["agente"] == "mapeador" and filas[0]["costo_usd"] > 0
    assert CANARIO not in json.dumps(filas) and CANARIO not in json.dumps(auditoria(srv, pid))
    acciones = {a["action"] for a in auditoria(srv, pid)}
    assert {"agente_corrida", "mapeador_turno"} <= acciones
    t = sql(srv, "SELECT estado, costo_usd FROM mapeador_turnos WHERE project_id = ?", (pid,))
    assert t == [{"estado": "lista", "costo_usd": t[0]["costo_usd"]}] and t[0]["costo_usd"] > 0
    assert sql(srv, "SELECT COUNT(*) AS n FROM mapeador_revisiones WHERE project_id = ?", (pid,))[0]["n"] == 1
    e = estado(srv, pid).json()
    assert e["rev"] == 1 and e["puede_deshacer"] is True and e["motor"]["gastado_usd"] > 0


def test_conflicto_de_revision_y_turno_repetido(srv):
    pid = nuevo(srv)
    tid = _tid()
    assert pedir(srv, "adm_a", "POST", BASE.format(p=pid) + "/turno", json={"rev": 0, "turno_id": tid, "texto": TEXTO1}).status_code == 200
    r = turno(srv, pid, 0)
    assert r.status_code == 409 and r.json()["reason"] == "conflicto_rev" and r.json()["rev"] == 1
    r = pedir(srv, "adm_a", "POST", BASE.format(p=pid) + "/turno", json={"rev": 1, "turno_id": tid, "texto": "otra"})
    assert r.status_code == 409 and r.json()["reason"] == "turno_repetido"
    assert len(sql(srv, "SELECT 1 FROM agent_runs WHERE project_id = ?", (pid,))) == 1       # el rechazado no gasta


def test_responder_con_opcion(srv):
    pid = nuevo(srv)
    turno(srv, pid, 0)
    assert post(srv, pid, "turno", {"rev": 1, "turno_id": _tid(), "opcion": 5}).json()["campo"] == "opcion"
    r = post(srv, pid, "turno", {"rev": 1, "turno_id": _tid(), "opcion": 0})
    assert r.status_code == 200 and r.json()["rev"] == 2


@pytest.mark.parametrize("cuerpo", [
    {}, {"rev": 0}, {"rev": 0, "turno_id": "no-hex", "texto": "a"}, {"rev": 0, "turno_id": "a" * 32},
    {"rev": 0, "turno_id": "a" * 32, "texto": "a", "opcion": 0}, {"rev": 0, "turno_id": "a" * 32, "texto": ""},
    {"rev": 0, "turno_id": "a" * 32, "texto": "x" * 1501}, {"rev": 0, "turno_id": "a" * 32, "texto": 5},
    {"rev": "0", "turno_id": "a" * 32, "texto": "a"}, {"rev": -1, "turno_id": "a" * 32, "texto": "a"},
    {"rev": True, "turno_id": "a" * 32, "texto": "a"}, {"rev": 0, "turno_id": "a" * 32, "texto": "a", "extra": 1},
    {"rev": 0, "turno_id": "a" * 32, "texto": "a\x00‮\x01" * 0 + "\x00"}, [], "texto"])
def test_entradas_invalidas_no_gastan(srv, cuerpo):
    pid = nuevo(srv)
    r = pedir(srv, "adm_a", "POST", BASE.format(p=pid) + "/turno", json=cuerpo)
    assert r.status_code == 400, r.text
    assert sql(srv, "SELECT COUNT(*) AS n FROM mapeador_turnos WHERE project_id = ?", (pid,))[0]["n"] == 0


def test_turno_en_curso_bloquea_otro_turno_y_la_edicion(srv):
    pid = nuevo(srv)
    import time as _t
    con = __import__("_permisos_helper")._con(srv.db_path)
    try:
        con.execute("INSERT INTO mapeador_turnos (id, project_id, clave, estado, reserva_usd, creado_por, creado_en) "
                    "VALUES (?, ?, ?, 'en_curso', 0.01, 'adm_b', ?)", (uuid.uuid4().hex, pid, _tid(), _t.time()))
        con.commit()
    finally:
        con.close()
    r = turno(srv, pid, 0)
    assert r.status_code == 409 and r.json()["reason"] == "turno_en_curso"
    r = post(srv, pid, "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "x"}]})
    assert r.status_code == 409 and r.json()["reason"] == "turno_en_curso"
    assert estado(srv, pid).json()["turno_en_curso"] is True


def test_dos_turnos_a_la_vez_gana_uno_solo(srv):
    pid = nuevo(srv)
    res = []

    def uno():
        res.append(turno(srv, pid, 0))
    hilos = [threading.Thread(target=uno) for _ in range(2)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    codigos = sorted(r.status_code for r in res)
    assert codigos == [200, 409], [r.text for r in res]
    assert estado(srv, pid).json()["rev"] == 1
    assert len(sql(srv, "SELECT 1 FROM mapeador_revisiones WHERE project_id = ?", (pid,))) == 1


# ── edicion directa, confirmacion, cierre, deshacer ───────────────────────────────────────────────────────
def test_edicion_confirmacion_cierre_y_reapertura(srv):
    pid = nuevo(srv)
    assert turno(srv, pid, 0).status_code == 200
    r = post(srv, pid, "cerrar", {"rev": 1})
    assert r.status_code == 422 and r.json()["reason"] == "huecos_bloqueantes"
    r = post(srv, pid, "confirmar", {"rev": 1, "paso": "P1", "accion": "paso"})
    assert r.status_code == 422 and r.json()["reason"] == "propuestos_sin_confirmar"   # el dato propuesto exige confirmacion explicita
    r = post(srv, pid, "confirmar", {"rev": 1, "paso": "P1", "accion": "campos"})
    assert r.status_code == 200 and r.json()["rev"] == 2
    assert r.json()["mapa"]["pasos"][0]["dato"]["o"]["confirmado_por"] == "adm_a"
    r = post(srv, pid, "confirmar", {"rev": 2, "paso": "P1", "accion": "paso"})
    assert r.status_code == 200 and r.json()["mapa"]["pasos"][0]["estado"] == "confirmado"
    r = post(srv, pid, "editar", {"rev": 3, "operaciones": [{"op": "modificar_paso", "paso": "P1", "campo": "quien", "valor": "Calidad"}]})
    assert r.status_code == 200 and r.json()["mapa"]["pasos"][0]["estado"] == "borrador"   # editar un paso confirmado lo reabre
    assert r.json()["mapa"]["pasos"][0]["quien"]["o"]["t"] == "persona"
    post(srv, pid, "confirmar", {"rev": 4, "paso": "P1", "accion": "paso"})
    r = post(srv, pid, "cerrar", {"rev": 5})
    assert r.status_code == 200 and r.json()["mapa"]["estado"] == "cerrado"
    assert post(srv, pid, "editar", {"rev": 6, "operaciones": [{"op": "agregar_paso", "valor": "x"}]}).json()["reason"] == "mapa_cerrado"
    assert turno(srv, pid, 6).json()["reason"] == "mapa_cerrado"
    r = post(srv, pid, "reabrir", {"rev": 6})
    assert r.status_code == 200 and r.json()["mapa"]["estado"] == "abierto"
    assert [x["tipo"] for x in pedir(srv, "adm_a", "GET", BASE.format(p=pid) + "/revisiones").json()["revisiones"]][:2] == ["reapertura", "cierre"]
    assert post(srv, pid, "reabrir", {"rev": 7}).json()["reason"] == "no_cerrado"
    assert {"mapeador_edicion", "mapeador_confirmacion", "mapeador_cierre", "mapeador_reapertura"} <= {a["action"] for a in auditoria(srv, pid)}


def test_edicion_directa_validaciones(srv):
    pid = nuevo(srv)
    r = post(srv, pid, "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "Paso uno"}, {"op": "agregar_paso", "valor": "Paso dos", "despues_de": "P1"}]})
    assert r.status_code == 200 and [p["id"] for p in r.json()["mapa"]["pasos"]] == ["P1", "P2"]
    assert r.json()["mapa"]["pasos"][0]["proceso"]["o"]["t"] == "persona"
    for malo in ({"rev": 1, "operaciones": []}, {"rev": 1, "operaciones": "x"}, {"rev": 1, "operaciones": [{"op": "agregar_paso", "valor": "x"}] * 21},
                 {"rev": 1}):
        assert post(srv, pid, "editar", malo).status_code == 400
    r = post(srv, pid, "editar", {"rev": 1, "operaciones": [{"op": "modificar_paso", "paso": "P1", "campo": "quien", "valor": "Juan Pérez"}]})
    assert r.status_code == 422 and r.json()["descartadas"] == {"quien_parece_persona": 1}
    assert post(srv, pid, "confirmar", {"rev": 1, "paso": "P9", "accion": "paso"}).status_code == 404
    assert post(srv, pid, "confirmar", {"rev": 1, "paso": "P1", "accion": "x"}).status_code == 400
    assert post(srv, pid, "confirmar", {"rev": 1, "paso": "P1", "accion": "paso"}).json()["reason"] == "campo_vacio"
    assert post(srv, pid, "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "z"}]}).json()["reason"] == "conflicto_rev"


def test_deshacer_solo_el_ultimo_turno(srv):
    pid = nuevo(srv)
    assert post(srv, pid, "deshacer", {"rev": 0}).json()["reason"] == "nada_que_deshacer"
    post(srv, pid, "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "Paso base"}]})
    assert turno(srv, pid, 1).status_code == 200
    r = post(srv, pid, "deshacer", {"rev": 2})
    assert r.status_code == 200 and r.json()["rev"] == 3 and [p["id"] for p in r.json()["mapa"]["pasos"]] == ["P1"]
    assert r.json()["mapa"]["turnos"] == 0
    assert post(srv, pid, "deshacer", {"rev": 3}).json()["reason"] == "nada_que_deshacer"
    assert len(sql(srv, "SELECT 1 FROM mapeador_revisiones WHERE project_id = ?", (pid,))) == 3      # solo agrega
    assert len(sql(srv, "SELECT 1 FROM agent_runs WHERE project_id = ?", (pid,))) == 1              # el gasto no se devuelve


# ── contrato y exportaciones ─────────────────────────────────────────────────────────────────────────────
def test_contrato_y_csv(srv):
    pid = nuevo(srv)
    turno(srv, pid, 0)
    post(srv, pid, "confirmar", {"rev": 1, "paso": "P1", "accion": "campos"})
    post(srv, pid, "confirmar", {"rev": 2, "paso": "P1", "accion": "paso"})
    c = pedir(srv, "adm_a", "GET", BASE.format(p=pid) + "/contrato").json()["contrato"]
    assert c["formato"] == "mapa-proceso/1" and c["rev"] == 3 and c["pasos"][0]["id"] == "P1" and c["pasos"][0]["fuera_sistema"] is True
    assert c["cobertura_manual"]["funciones_sin_paso"] is None
    for ruta in ("/contrato.csv", "/tabla.csv"):
        r = pedir(srv, "ana_a", "GET", BASE.format(p=pid) + ruta)
        assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store" and "nosniff" in r.headers["X-Content-Type-Options"]
        assert r.headers["Content-Type"].startswith("text/csv") and "attachment" in r.headers["Content-Disposition"]
    assert pedir(srv, "aud_a", "GET", BASE.format(p=pid) + "/contrato").status_code == 403
    assert pedir(srv, "adm_b", "GET", BASE.format(p=pid) + "/tabla.csv").status_code == 404
    assert pedir(srv, "adm_a", "GET", BASE.format(p=pid) + "/otra").status_code == 404


# ── interruptores, tope y fallas del modelo ──────────────────────────────────────────────────────────────
def test_interruptor_apagado(srv_apagado):
    pid = nuevo(srv_apagado)
    assert estado(srv_apagado, pid).json()["motor"]["motivo_no"] == "mapeador_no_habilitado"
    for ruta, c in (("turno", {"rev": 0, "turno_id": _tid(), "texto": "a"}), ("editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "x"}]})):
        r = post(srv_apagado, pid, ruta, c)
        assert r.status_code == 503 and r.json()["reason"] == "mapeador_no_habilitado"
    assert sql(srv_apagado, "SELECT COUNT(*) AS n FROM mapeador_revisiones")[0]["n"] == 0


def test_agentes_apagados(srv_agentes_apagados):
    pid = nuevo(srv_agentes_apagados)
    assert estado(srv_agentes_apagados, pid).json()["motor"]["motivo_no"] == "apagado"
    r = turno(srv_agentes_apagados, pid, 0)
    assert r.status_code == 503 and r.json()["reason"] == "agentes_apagados"
    assert post(srv_agentes_apagados, pid, "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "x"}]}).status_code == 200   # edicion a mano no usa IA


def test_tope_del_proyecto(srv_tope):
    pid = nuevo(srv_tope)
    r = turno(srv_tope, pid, 0)
    assert r.status_code == 409 and r.json()["reason"] == "tope_proyecto"
    assert sql(srv_tope, "SELECT COUNT(*) AS n FROM agent_runs WHERE project_id = ?", (pid,))[0]["n"] == 0
    assert sql(srv_tope, "SELECT COUNT(*) AS n FROM mapeador_turnos WHERE project_id = ?", (pid,))[0]["n"] == 0


def test_tope_compartido_con_otros_agentes(srv):
    """Lo gastado por cualquier agente del proyecto (agent_runs) cuenta para el tope de Mapi."""
    pid = nuevo(srv)
    con = __import__("_permisos_helper")._con(srv.db_path)
    try:
        con.execute("INSERT INTO agent_runs (id, agente, project_id, usuario, costo_usd, creado_en) VALUES (?, 'clasificador_gamp', ?, 'adm_a', 4.999, '2026-12-19T10:00:00.000000Z')",
                    (uuid.uuid4().hex, pid))
        con.commit()
    finally:
        con.close()
    assert estado(srv, pid).json()["motor"]["gastado_usd"] >= 4.999
    r = turno(srv, pid, 0)
    assert r.status_code == 409 and r.json()["reason"] == "tope_proyecto"


def test_respuesta_invalida_del_modelo_cobra_y_no_cambia_el_mapa(srv_malo):
    pid = nuevo(srv_malo)
    r = turno(srv_malo, pid, 0)
    assert r.status_code == 422 and r.json()["reason"] == "error_contrato"
    assert estado(srv_malo, pid).json()["rev"] == 0
    assert sql(srv_malo, "SELECT estado FROM mapeador_turnos WHERE project_id = ?", (pid,)) == [{"estado": "fallida"}]
    assert sql(srv_malo, "SELECT COUNT(*) AS n FROM agent_runs WHERE project_id = ?", (pid,))[0]["n"] == 1
    r = turno(srv_malo, pid, 0)           # y se puede reintentar: el cerrojo se liberó
    assert r.status_code == 422


def test_error_del_proveedor(srv_error):
    pid = nuevo(srv_error)
    r = turno(srv_error, pid, 0)
    assert r.status_code == 502 and r.json()["reason"] == "error_proveedor" and "conexion" not in r.text
    assert estado(srv_error, pid).json()["rev"] == 0


def test_proyecto_borrado_borra_el_mapa(srv):
    pid = nuevo(srv)
    turno(srv, pid, 0)
    r = pedir(srv, "adm_a", "DELETE", f"/api/projects/{pid}")
    if r.status_code in (200, 204):
        assert sql(srv, "SELECT COUNT(*) AS n FROM mapeador_revisiones WHERE project_id = ?", (pid,))[0]["n"] == 0
        assert sql(srv, "SELECT COUNT(*) AS n FROM mapeador_turnos WHERE project_id = ?", (pid,))[0]["n"] == 0


def test_e2e_corto_conversacion(srv):
    """Turno simulado, respuesta por opcion, edicion a mano, confirmacion y cierre; sin huecos bloqueantes al final."""
    pid = nuevo(srv)
    t = turno(srv, pid, 0).json()
    assert t["pregunta"]["texto"]
    t = post(srv, pid, "turno", {"rev": t["rev"], "turno_id": _tid(), "opcion": 0}).json()
    # el guion simulado repite siempre lo mismo: se quita a mano el paso repetido (edicion directa, sin modelo)
    r = post(srv, pid, "editar", {"rev": t["rev"], "operaciones": [{"op": "quitar_paso", "paso": "P2"}]}).json()
    r = post(srv, pid, "confirmar", {"rev": r["rev"], "paso": "P1", "accion": "campos"}).json()
    r = post(srv, pid, "confirmar", {"rev": r["rev"], "paso": "P1", "accion": "paso"}).json()
    assert not [h for h in r["huecos"] if h["bloqueante"]], r["huecos"]
    r = post(srv, pid, "cerrar", {"rev": r["rev"]})
    assert r.status_code == 200
