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
from test_lector_rutas import SECRET, nuevo as _nuevo, pedir, sql, auditoria
from agentes.proyecto import CONSENTIMIENTO_VERSION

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
    op(op="modificar_paso", paso="n1", campo="donde", valor="Planilla", fuera_sistema=True, fuente="persona", cita="en la planilla"),
    op(op="modificar_paso", paso="n1", campo="dato", valor="Datos de la muestra", accion_dato="crea", fuente="propuesto"),
    op(op="marcar_fin", paso="n1"),
],
    "pregunta": {"texto": "¿Quién confirma la recepción?", "sobre_paso": "n1", "campo": "quien", "opciones": ["Calidad", "Producción"]},
    "resumen_para_confirmar": "La muestra se recibe en Recepción."}
TEXTO1 = f"Recibimos la muestra en recepcion y la anotamos en la planilla {CANARIO}"


def nuevo(s, consentimiento=True):
    """Proyecto nuevo con el consentimiento de envio al proveedor ya dado (como exige Gampi), salvo que se pida lo contrario."""
    pid = _nuevo(s)
    if consentimiento:
        con = __import__("_permisos_helper")._con(s.db_path)
        try:
            con.execute("UPDATE projects SET ia_consent_usuario = 'adm_a', ia_consent_en = '2026-12-19T10:00:00+00:00', ia_consent_version = ? "
                        "WHERE id = ?", (CONSENTIMIENTO_VERSION, pid))
            con.commit()
        finally:
            con.close()
    return pid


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
def srv_avanzada_off():
    """Edicion avanzada apagada (como en produccion): un mapa cerrado no se edita, `mover_paso` no existe."""
    yield from _fix([RESP], MAPEADOR_EDICION_AVANZADA_HABILITADA="0")


@pytest.fixture(scope="module")
def srv_procesos_apagado():
    yield from _fix([RESP], MAPEADOR_PROCESOS_HABILITADO="0")


@pytest.fixture(scope="module")
def srv_procesos_encendido():
    yield from _fix([RESP], MAPEADOR_PROCESOS_HABILITADO="1")


@pytest.fixture(scope="module")
def srv_agentes_apagados():
    yield from _fix([RESP], AGENTES_HABILITADOS="0")


@pytest.fixture(scope="module")
def srv_tope():
    yield from _fix([RESP], LECTOR_TOPE_USD_PROYECTO="0.0001")


@pytest.fixture(scope="module")
def srv_limite():
    yield from _fix([RESP], LECTOR_IA_POR_MIN="1")


FUNCIONES = [{"id": "F-01", "nombre": "Alta de muestra", "pagina": 12}, {"id": "F-02", "nombre": "Emisión de informe", "pagina": 30}]


@pytest.fixture(scope="module")
def srv_funciones():
    d = tempfile.mkdtemp(prefix="sv_mapi_fun_")
    ruta = Path(d) / "funciones.json"
    ruta.write_text(json.dumps(FUNCIONES), encoding="utf-8")
    yield from _fix([RESP], MAPEADOR_FUNCIONES_SIMULADAS=str(ruta))
    shutil.rmtree(d, ignore_errors=True)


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
def test_edicion_confirmacion_cierre_y_reapertura(srv_avanzada_off):
    srv = srv_avanzada_off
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
    assert r.json()["mapa"]["turnos"] == 1          # el contador de turnos nunca baja: deshacer no da turnos gratis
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
    assert estado(srv_apagado, pid).status_code == 503 and estado(srv_apagado, pid).json()["reason"] == "mapeador_no_habilitado"
    for ruta, c in (("turno", {"rev": 0, "turno_id": _tid(), "texto": "a"}), ("editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "x"}]})):
        r = post(srv_apagado, pid, ruta, c)
        assert r.status_code == 503 and r.json()["reason"] == "mapeador_no_habilitado"
    assert sql(srv_apagado, "SELECT COUNT(*) AS n FROM mapeador_revisiones")[0]["n"] == 0


def test_agentes_apagados(srv_agentes_apagados):
    pid = nuevo(srv_agentes_apagados)
    for u in ("adm_a", "ana_a"):
        for ruta in ("", "/revisiones", "/contrato", "/contrato.csv", "/tabla.csv"):
            r = pedir(srv_agentes_apagados, u, "GET", BASE.format(p=pid) + ruta)
            assert r.status_code == 503 and r.json()["reason"] == "mapeador_no_habilitado", (u, ruta)
    for ruta, c in (("turno", {"rev": 0, "turno_id": _tid(), "texto": "a"}), ("editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "x"}]}),
                    ("cerrar", {"rev": 0}), ("confirmar", {"rev": 0, "paso": "P1", "accion": "paso"}), ("deshacer", {"rev": 0}), ("reabrir", {"rev": 0})):
        r = post(srv_agentes_apagados, pid, ruta, c)
        assert r.status_code == 503 and r.json()["reason"] == "mapeador_no_habilitado", ruta
    assert pedir(srv_agentes_apagados, "aud_a", "GET", BASE.format(p=pid)).status_code == 403          # el permiso se decide antes
    assert sql(srv_agentes_apagados, "SELECT COUNT(*) AS n FROM mapeador_revisiones")[0]["n"] == 0
    est = pedir(srv_agentes_apagados, "adm_a", "GET", f"/api/projects/{pid}/agentes/estado").json()
    assert est["mapeador"] == {"habilitado": False, "procesos": False}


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


def test_proyecto_borrado_borra_el_mapa_y_sus_turnos(srv):
    pid, otro = nuevo(srv), nuevo(srv)
    assert turno(srv, pid, 0).status_code == 200 and turno(srv, otro, 0).status_code == 200
    r = pedir(srv, "sa", "DELETE", f"/api/projects/{pid}")
    assert r.status_code == 200, r.text
    assert sql(srv, "SELECT COUNT(*) AS n FROM mapeador_revisiones WHERE project_id = ?", (pid,))[0]["n"] == 0
    assert sql(srv, "SELECT COUNT(*) AS n FROM mapeador_turnos WHERE project_id = ?", (pid,))[0]["n"] == 0
    assert sql(srv, "SELECT COUNT(*) AS n FROM mapeador_revisiones WHERE project_id = ?", (otro,))[0]["n"] == 1      # el de otro proyecto sigue
    assert any(a["action"] == "agente_corrida" for a in auditoria(srv, pid))                                       # la auditoria no se borra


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


# ── revision independiente ────────────────────────────────────────────────────────────────────────────────────
def test_solo_turno_consume_el_cupo_de_ia_por_minuto(srv_limite):
    pid = nuevo(srv_limite)
    assert turno(srv_limite, pid, 0).status_code == 200
    r = turno(srv_limite, pid, 1)
    assert r.status_code == 429 and r.json()["reason"] == "limite"
    rev = 1
    for i in range(8):        # las ediciones manuales siguen andando: no usan el cupo de IA
        r = post(srv_limite, pid, "editar", {"rev": rev, "operaciones": [{"op": "agregar_paso", "valor": f"Paso manual {i}"}]})
        assert r.status_code == 200, r.text
        rev = r.json()["rev"]
    assert post(srv_limite, pid, "confirmar", {"rev": rev, "paso": "P1", "accion": "campos"}).status_code == 200


def test_turno_exige_el_consentimiento_de_gampi(srv):
    pid = nuevo(srv, consentimiento=False)
    e = estado(srv, pid).json()
    assert e["consentimiento"] == {"vigente": False, "puede_darlo": True}
    r = turno(srv, pid, 0)
    assert r.status_code == 403 and r.json()["reason"] == "sin_consentimiento"
    assert sql(srv, "SELECT COUNT(*) AS n FROM mapeador_turnos WHERE project_id = ?", (pid,))[0]["n"] == 0
    assert sql(srv, "SELECT COUNT(*) AS n FROM agent_runs WHERE project_id = ?", (pid,))[0]["n"] == 0
    assert post(srv, pid, "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "Paso a mano"}]}).status_code == 200   # a mano no envia nada
    r = pedir(srv, "adm_a", "POST", f"/api/projects/{pid}/agentes/consentimiento", json={"version": CONSENTIMIENTO_VERSION})   # el mismo camino que Gampi
    assert r.status_code == 200
    assert estado(srv, pid).json()["consentimiento"]["vigente"] is True
    assert turno(srv, pid, 1).status_code == 200


def test_operacion_sin_cambios_no_crea_revision(srv):
    pid = nuevo(srv)
    assert turno(srv, pid, 0).status_code == 200
    antes = sql(srv, "SELECT COUNT(*) AS n FROM mapeador_revisiones WHERE project_id = ?", (pid,))[0]["n"]
    r = post(srv, pid, "editar", {"rev": 1, "operaciones": [{"op": "marcar_inicio", "paso": "P1"}]})      # P1 ya es el inicio
    assert r.status_code == 200 and r.json()["sin_cambios"] is True and r.json()["rev"] == 1
    r = post(srv, pid, "confirmar", {"rev": 1, "paso": "P1", "accion": "reabrir"})                        # ya estaba en borrador
    assert r.status_code == 200 and r.json()["sin_cambios"] is True
    assert sql(srv, "SELECT COUNT(*) AS n FROM mapeador_revisiones WHERE project_id = ?", (pid,))[0]["n"] == antes
    assert not [a for a in auditoria(srv, pid) if a["action"] in ("mapeador_edicion", "mapeador_confirmacion")]


def test_deshacer_no_da_turnos_gratis(srv):
    pid = nuevo(srv)
    post(srv, pid, "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "Paso base"}]})
    r = turno(srv, pid, 1).json()
    assert r["mapa"]["turnos"] == 1
    d = post(srv, pid, "deshacer", {"rev": r["rev"]}).json()
    assert d["mapa"]["turnos"] == 1                                  # no vuelve a 0
    r2 = post(srv, pid, "turno", {"rev": d["rev"], "turno_id": _tid(), "texto": TEXTO1}).json()
    assert r2["mapa"]["turnos"] == 2


def test_con_funciones_conocidas_cobertura_y_vinculo(srv_funciones):
    pid = nuevo(srv_funciones)
    assert estado(srv_funciones, pid).json()["funciones_conocidas"] == 2
    assert turno(srv_funciones, pid, 0).status_code == 200
    r = post(srv_funciones, pid, "editar", {"rev": 1, "operaciones": [{"op": "vincular_funcion", "paso": "P1", "funcion_id": "F-99"}]})
    assert r.status_code == 422 and r.json()["descartadas"] == {"funcion_desconocida": 1}
    r = post(srv_funciones, pid, "editar", {"rev": 1, "operaciones": [{"op": "vincular_funcion", "paso": "P1", "funcion_id": "F-01"}]})
    assert r.status_code == 200 and r.json()["mapa"]["pasos"][0]["funciones"][0]["id"] == "F-01"
    post(srv_funciones, pid, "confirmar", {"rev": 2, "paso": "P1", "accion": "campos"})
    post(srv_funciones, pid, "confirmar", {"rev": 3, "paso": "P1", "accion": "paso"})
    c = pedir(srv_funciones, "adm_a", "GET", BASE.format(p=pid) + "/contrato").json()["contrato"]
    assert c["pasos"][0]["funciones"] == ["F-01"] and c["cobertura_manual"]["pasos_sin_funcion"] == []
    assert [f["id"] for f in c["cobertura_manual"]["funciones_sin_paso"]] == ["F-02"]
    assert pedir(srv_funciones, "adm_a", "GET", BASE.format(p=pid) + "/contrato.csv").status_code == 200


def test_el_peor_caso_del_servidor_cabe_en_la_espera_de_la_interfaz():
    from agentes import config, mapeador_conversacion as conv
    peor = conv.PLAZO_REINTENTO_S + config.ESPERA_S_POR_AGENTE["mapeador"]
    interfaz_ms = int(next(l for l in (Path(__file__).resolve().parent.parent / "ui" / "screens" / "mapa-proceso.js").read_text(encoding="utf-8").splitlines()
                           if "limiteMs:" in l).split("limiteMs:")[1].split(",")[0])
    assert peor * 1000 < interfaz_ms


# ── cupos propios de Mapi, cambios del turno, sugerencias y volver a una revision ────────────────────────────────
RESP_SUG = {"operaciones": [op(op="modificar_paso", paso="P1", campo="quien", valor="Deposito central", fuente="propuesto"),
                            op(op="agregar_paso", paso="n1", valor="Archivar el registro", despues_de="P1", fuente="propuesto")],
            "pregunta": None, "resumen_para_confirmar": "Creo que quien es Deposito central."}


@pytest.fixture(scope="module")
def srv_sug():
    yield from _fix([RESP_SUG])


@pytest.fixture(scope="module")
def srv_cupo_usuario():
    yield from _fix([RESP], MAPEADOR_TURNOS_DIA_USUARIO="2")


@pytest.fixture(scope="module")
def srv_cupo_dia():
    yield from _fix([RESP], MAPEADOR_TURNOS_DIA="1")


@pytest.fixture(scope="module")
def srv_cupo_mes():
    yield from _fix([RESP], MAPEADOR_TURNOS_MES="1")


def turno_crudo(s, pid, rev, usuario="adm_a"):
    """Como `turno`, pero sin el atajo que exige que un 429 sea el limite por minuto (aca se prueban otros 429)."""
    from test_lector_rutas import ses
    return ses(s, usuario).request("POST", s.base + BASE.format(p=pid) + "/turno", timeout=60,
                                   json={"rev": rev, "turno_id": _tid(), "texto": TEXTO1})


def _contador(s, clave):
    f = sql(s, "SELECT COALESCE(SUM(n), 0) AS n FROM usage_counters WHERE counter_key = ?", (clave,))
    return int(f[0]["n"])


def test_el_turno_no_descuenta_de_los_cupos_de_documentos_y_usa_los_propios(srv):
    pid = nuevo(srv)
    antes = (_contador(srv, "ai"), _contador(srv, "ai:user:adm_a"), _contador(srv, "mapa"), _contador(srv, "mapa:user:adm_a"))
    assert turno(srv, pid, 0).status_code == 200
    assert (_contador(srv, "ai"), _contador(srv, "ai:user:adm_a")) == antes[:2]
    assert _contador(srv, "mapa") == antes[2] + 2 and _contador(srv, "mapa:user:adm_a") == antes[3] + 1      # dia y mes del sistema, y el del usuario
    e = estado(srv, pid).json()
    assert e["turnos_uso"] == {"hoy": antes[3] + 1, "limite_dia": 300} and e["limites"]["turnos"] == 300


def test_tope_de_turnos_por_usuario_dice_cual_y_cuando_se_renueva(srv_cupo_usuario):
    s = srv_cupo_usuario
    pid = nuevo(s)
    assert turno(s, pid, 0).status_code == 200
    r = post(s, pid, "editar", {"rev": 1, "operaciones": [{"op": "quitar_paso", "paso": "P1"}]})
    assert turno_crudo(s, pid, r.json()["rev"]).status_code == 200
    r = turno_crudo(s, pid, 3)
    assert r.status_code == 429 and r.json()["reason"] == "tope_turnos_usuario"
    assert "tu tope" in r.json()["error"] and "mañana" in r.json()["error"] and "adm_" not in r.json()["error"]


def test_tope_de_turnos_del_sistema_por_dia_y_por_mes(srv_cupo_dia, srv_cupo_mes):
    for s, motivo, palabra in ((srv_cupo_dia, "tope_turnos_sistema_dia", "hoy"), (srv_cupo_mes, "tope_turnos_sistema_mes", "mes")):
        pid = nuevo(s)
        assert turno(s, pid, 0).status_code == 200
        r = turno_crudo(s, pid, 1)
        assert r.status_code == 429 and r.json()["reason"] == motivo and palabra in r.json()["error"]
        assert sql(s, "SELECT COUNT(*) AS n FROM mapeador_turnos WHERE project_id = ? AND estado = 'en_curso'", (pid,))[0]["n"] == 0   # la reserva se libero


def test_sugerencia_no_toca_lo_cargado_y_se_acepta_o_descarta_a_mano(srv_sug):
    s = srv_sug
    pid = nuevo(s)
    r = post(s, pid, "editar", {"rev": 0, "operaciones": [
        {"op": "agregar_paso", "valor": "Recibir la muestra"},
        {"op": "modificar_paso", "paso": "P1", "campo": "quien", "valor": "Recepción"}]})
    assert r.status_code == 200
    j = turno(s, pid, r.json()["rev"], texto="no se, quiza otra cosa").json()
    assert j["sugeridas"] == 1 and j["mapa"]["pasos"][0]["quien"]["v"] == "Recepción"      # lo previo queda
    assert [p["id"] for p in j["mapa"]["pasos"]] == ["P1", "P2"]                               # lo nuevo si se agrega
    sg = j["mapa"]["sugerencias"]
    assert len(sg) == 1 and sg[0]["id"] == "S1" and sg[0]["antes"] == "Recepción" and sg[0]["valor"] == "Deposito central"
    assert j["mapa"]["cambios"]["agregados"] == ["P2"] and j["mapa"]["cambios"]["items"] == []
    # el contrato para los redactores no incluye las sugerencias
    cont = pedir(s, "adm_a", "GET", BASE.format(p=pid) + "/contrato").json()["contrato"]
    assert "Deposito central" not in json.dumps(cont, ensure_ascii=False)
    a = post(s, pid, "aceptar_sugerencia", {"rev": j["rev"], "sugerencia": "S1"})
    assert a.status_code == 200, a.text
    p1 = a.json()["mapa"]["pasos"][0]["quien"]
    assert p1["v"] == "Deposito central" and p1["o"]["t"] == "persona" and a.json()["mapa"]["sugerencias"] == []
    assert post(s, pid, "aceptar_sugerencia", {"rev": a.json()["rev"], "sugerencia": "S1"}).status_code == 404
    assert post(s, pid, "aceptar_sugerencia", {"rev": a.json()["rev"], "sugerencia": "x; DROP"}).status_code == 400
    # descartar
    e = post(s, pid, "editar", {"rev": a.json()["rev"], "operaciones": [{"op": "modificar_paso", "paso": "P1", "campo": "quien", "valor": "Compras"}]})
    j2 = turno(s, pid, e.json()["rev"], texto="otra vez").json()
    assert j2["mapa"]["sugerencias"] and j2["mapa"]["pasos"][0]["quien"]["v"] == "Compras"
    d = post(s, pid, "descartar_sugerencia", {"rev": j2["rev"], "sugerencia": j2["mapa"]["sugerencias"][0]["id"]})
    assert d.status_code == 200 and d.json()["mapa"]["sugerencias"] == []
    assert not [x for x in auditoria(s, pid) if "Deposito" in json.dumps(x, ensure_ascii=False)]       # sin texto libre en auditoria


def test_volver_a_una_revision_crea_una_nueva_sin_borrar_historia(srv):
    pid = nuevo(srv)
    assert turno(srv, pid, 0).status_code == 200
    r = post(srv, pid, "editar", {"rev": 1, "operaciones": [{"op": "agregar_paso", "valor": "Otro paso"}]})
    r2 = post(srv, pid, "editar", {"rev": 2, "operaciones": [{"op": "agregar_paso", "valor": "Y otro mas"}]})
    assert r.status_code == 200 and r2.status_code == 200 and len(r2.json()["mapa"]["pasos"]) == 3
    v = post(srv, pid, "restaurar", {"rev": 3, "desde": 1})
    assert v.status_code == 200 and v.json()["rev"] == 4 and [p["id"] for p in v.json()["mapa"]["pasos"]] == ["P1"]
    assert v.json()["mapa"]["turnos"] >= 1
    n = sql(srv, "SELECT COUNT(*) AS n FROM mapeador_revisiones WHERE project_id = ?", (pid,))[0]["n"]
    assert n == 4                                                                 # nada se borro
    for malo in (0, 9, True, "1"):
        assert post(srv, pid, "restaurar", {"rev": 4, "desde": malo}).status_code == 400
    assert post(srv, pid, "restaurar", {"rev": 4, "desde": 2}, "ana_a").status_code == 403


RESP_COR = {"operaciones": [op(op="modificar_paso", paso="P1", campo="quien", valor="Supervisor de planta", fuente="persona",
                               cita="en realidad lo hace el supervisor de planta")],
            "pregunta": None, "resumen_para_confirmar": "Corregí quién hace el paso 1."}


@pytest.fixture(scope="module")
def srv_cor():
    yield from _fix([RESP_COR])


def test_correccion_de_la_persona_se_aplica_queda_registrada_y_se_deshace_por_item(srv_cor):
    s = srv_cor
    pid = nuevo(s)
    r = post(s, pid, "editar", {"rev": 0, "operaciones": [
        {"op": "agregar_paso", "valor": "Recibir la muestra"},
        {"op": "modificar_paso", "paso": "P1", "campo": "quien", "valor": "Recepción"}]})
    j = turno(s, pid, r.json()["rev"], texto="perdon, en realidad lo hace el supervisor de planta").json()
    assert j["mapa"]["pasos"][0]["quien"]["v"] == "Supervisor de planta" and j["sugeridas"] == 0
    assert j["cambios_aplicados"] == [{"paso": "P1", "tipo": "quien"}]
    it = j["mapa"]["cambios"]["items"][0]
    assert it["id"] == "C1" and it["antes"] == "Recepción" and it["despues"] == "Supervisor de planta"
    d = post(s, pid, "deshacer_cambio", {"rev": j["rev"], "cambio": "C1"})
    assert d.status_code == 200 and d.json()["mapa"]["pasos"][0]["quien"]["v"] == "Recepción"
    assert d.json()["mapa"]["cambios"]["items"] == []
    assert post(s, pid, "deshacer_cambio", {"rev": d.json()["rev"], "cambio": "C1"}).status_code == 404
    assert post(s, pid, "deshacer_cambio", {"rev": d.json()["rev"], "cambio": "../x"}).status_code == 400
    assert post(s, pid, "deshacer_cambio", {"rev": d.json()["rev"], "cambio": "C1"}, "ana_a").status_code == 403
    texto_audit = json.dumps(auditoria(s, pid), ensure_ascii=False)
    assert "Supervisor" not in texto_audit and "Recepción" not in texto_audit


# ── proyecto cerrado y ids de paso (Mapi) ────────────────────────────────────────────────────────────────
def _sql_w(s, consulta, args=()):
    import sqlite3
    con = sqlite3.connect(s.db_path)
    con.execute(consulta, args)
    con.commit()
    con.close()


CUERPOS_ESCRITURA = {"turno": {"rev": 0, "turno_id": "t" * 32, "texto": "Recibimos la muestra"}, "editar": {"rev": 0, "operaciones": []},
                     "confirmar": {"rev": 0, "paso": "P1", "accion": "paso"}, "cerrar": {"rev": 0}, "reabrir": {"rev": 0},
                     "deshacer": {"rev": 0}, "deshacer_cambio": {"rev": 0, "cambio": "C1"},
                     "aceptar_sugerencia": {"rev": 0, "sugerencia": "S1"}, "descartar_sugerencia": {"rev": 0, "sugerencia": "S1"},
                     "restaurar": {"rev": 0, "desde": 0}}


def _huella(s, pid):
    return [sql(s, f"SELECT COUNT(*) AS n FROM {t} WHERE project_id = ?", (pid,))[0]["n"]
            for t in ("mapeador_revisiones", "mapeador_turnos", "agent_runs")]


@pytest.mark.parametrize("accion", sorted(CUERPOS_ESCRITURA))
def test_proyecto_cerrado_bloquea_cada_escritura_de_mapi(srv, accion):
    pid = nuevo(srv)
    _sql_w(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    antes = _huella(srv, pid)
    r = post(srv, pid, accion, CUERPOS_ESCRITURA[accion])
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", r.text
    assert _huella(srv, pid) == antes
    assert estado(srv, pid).status_code == 200            # la lectura sigue abierta


@pytest.mark.parametrize("como", ["archived", "finalized", "completed", "vsr"])
def test_cada_estado_cerrado_bloquea_el_turno(srv, como):
    pid = nuevo(srv)
    if como == "vsr":
        _sql_w(srv, "INSERT INTO documents (id, project_id, doc_type, code, title, version, rev, status, json_data, created_by, created_at, "
                    "updated_at) VALUES (?, ?, 'VSR', 'VSR-001', 'VSR', 1, 1, 'approved', '{}', 'seed', 1, 1)", (f"{pid}_VSR", pid))
    else:
        _sql_w(srv, "UPDATE projects SET status = ? WHERE id = ?", (como, pid))
    antes = _huella(srv, pid)
    r = post(srv, pid, "turno", CUERPOS_ESCRITURA["turno"])
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado"
    assert _huella(srv, pid) == antes


def test_proyecto_cerrado_se_lee_igual_y_el_bloqueo_precede_al_cuerpo_y_al_ritmo(srv):
    pid = nuevo(srv)
    _sql_w(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    for ruta in ("", "/revisiones"):
        assert pedir(srv, "adm_a", "GET", BASE.format(p=pid) + ruta).status_code in (200, 404)
    assert estado(srv, pid).status_code == 200
    # un cuerpo malformado no cambia la respuesta: se bloquea antes de leerlo, y la conexion sigue usable
    r = pedir(srv, "adm_a", "POST", BASE.format(p=pid) + "/turno", data=b"no es json", headers={"Content-Type": "application/json"})
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado"
    assert estado(srv, pid).status_code == 200


def test_ids_de_paso_no_se_reutilizan_al_deshacer(srv):
    pid = nuevo(srv)
    post(srv, pid, "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "Paso base"}]})
    r = turno(srv, pid, 1).json()                     # el turno agrega P2
    ids = [p["id"] for p in r["mapa"]["pasos"]]
    assert ids == ["P1", "P2"]
    d = post(srv, pid, "deshacer", {"rev": r["rev"]}).json()
    assert [p["id"] for p in d["mapa"]["pasos"]] == ["P1"] and d["mapa"]["sig_id"] >= 3
    e = post(srv, pid, "editar", {"rev": d["rev"], "operaciones": [{"op": "agregar_paso", "valor": "Otro paso"}]}).json()
    assert [p["id"] for p in e["mapa"]["pasos"]] == ["P1", "P3"]


def test_ids_de_paso_no_se_reutilizan_al_restaurar(srv):
    pid = nuevo(srv)
    rev = 0
    for v in ("uno", "dos", "tres"):
        rev = post(srv, pid, "editar", {"rev": rev, "operaciones": [{"op": "agregar_paso", "valor": v}]}).json()["rev"]
    r = post(srv, pid, "restaurar", {"rev": rev, "desde": 1}).json()          # la revision con solo P1
    assert [p["id"] for p in r["mapa"]["pasos"]] == ["P1"] and r["mapa"]["sig_id"] == 4
    e = post(srv, pid, "editar", {"rev": r["rev"], "operaciones": [{"op": "agregar_paso", "valor": "cuatro"}]}).json()
    assert [p["id"] for p in e["mapa"]["pasos"]] == ["P1", "P4"]


def test_estado_informa_el_bloqueo_por_proyecto_cerrado(srv):
    pid = nuevo(srv)
    assert estado(srv, pid).json()["bloqueo"] is None
    _sql_w(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    assert estado(srv, pid).json()["bloqueo"] == "proyecto_cerrado"


def test_estado_expone_mapeador_procesos(srv_procesos_apagado, srv_procesos_encendido, srv_apagado):
    for s, esperado in ((srv_procesos_apagado, False), (srv_procesos_encendido, True)):
        pid = nuevo(s)
        est = pedir(s, "adm_a", "GET", f"/api/projects/{pid}/agentes/estado").json()
        assert est["mapeador"] == {"habilitado": True, "procesos": esperado}
    # Con Mapi apagado, los procesos tampoco se ofrecen aunque su interruptor este encendido.
    pid = nuevo(srv_apagado)
    est = pedir(srv_apagado, "adm_a", "GET", f"/api/projects/{pid}/agentes/estado").json()
    assert est["mapeador"]["procesos"] is False


@pytest.fixture(scope="module")
def srv_error_sin_uso():
    yield from _fix([{"_error": "conexion"}])


def test_error_de_conexion_sin_uso_informado_cobra_la_reserva(srv_error_sin_uso):
    """Igual que Reedi y los redactores: no hay forma de saber si el proveedor lo curso, asi que se cuenta la reserva entera."""
    s = srv_error_sin_uso
    pid = nuevo(s)
    r = turno(s, pid, 0)
    assert r.status_code == 502 and r.json()["reason"] == "error_proveedor"
    t = sql(s, "SELECT estado, reserva_usd FROM mapeador_turnos WHERE project_id = ?", (pid,))
    assert len(t) == 1 and t[0]["estado"] == "fallida"
    gastado = sql(s, "SELECT COALESCE(SUM(costo_usd), 0) AS c FROM agent_runs WHERE project_id = ?", (pid,))[0]["c"]
    assert gastado == pytest.approx(t[0]["reserva_usd"]) and gastado > 0
