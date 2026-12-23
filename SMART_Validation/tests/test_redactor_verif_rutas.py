"""Segunda lectura del HLRA por las rutas del redactor: estimado que la incluye, trabajo que la hace, rutas de decision, permisos y bloqueos.
Servidor real en procesos aparte con base descartable y proveedor SIMULADO (AGENTES_GUION): sin red ni clave real. Datos inventados."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _redactor_helper import salida_hlra, salida_verificador  # noqa: E402
from test_lector_rutas import auditoria, nuevo, pedir, sql  # noqa: E402
from test_redactor_hlra_rutas import aceptar_todo, crear, decidir, esperar, listo, propuesta, rh  # noqa: E402,F401
from test_redactor_urs_rutas import _fixture  # noqa: E402

GUION_VERIF = [salida_hlra(), salida_verificador(6)]


@pytest.fixture(scope="module")
def srv_v():
    """Segunda lectura encendida; el verificador contesta «sostenido» a los seis items verificables del HLRA de prueba."""
    yield from _fixture(GUION_VERIF, VERIFICADOR_HABILITADO="1")


@pytest.fixture(scope="module")
def srv_off():
    yield from _fixture([salida_hlra()])


def estimar(s, pid):
    r = pedir(s, "adm_a", "POST", rh(pid, "estimar"), json={"modo": "nuevo"})
    assert r.status_code == 200, r.text
    return r.json()


# ── T5: estimado ─────────────────────────────────────────────────────────────────────────────────────

def test_estimar_incluye_verificacion_en_un_solo_numero(srv_v, srv_off):
    on, off = estimar(srv_v, listo(srv_v)), estimar(srv_off, listo(srv_off))
    assert on["verificacion"]["incluida"] is True and on["verificacion"]["estimado_usd"] > 0 and on["verificacion"]["lotes"] >= 1
    assert on["estimado_usd"] == pytest.approx(off["estimado_usd"] + on["verificacion"]["estimado_usd"], abs=1e-4)
    assert on["maximo_usd"] > off["maximo_usd"] and on["techo_teorico_usd"] > off["techo_teorico_usd"]


def test_estimar_apagado_igual_que_antes(srv_off):
    e = estimar(srv_off, listo(srv_off))
    assert "verificacion" not in e


def test_trabajo_con_maximo_de_antes_da_estimado_cambio(srv_v, srv_off):
    maximo_sin = estimar(srv_off, listo(srv_off))["maximo_usd"]
    pid = listo(srv_v)
    r = pedir(srv_v, "adm_a", "POST", rh(pid, "trabajos"), json={"modo": "nuevo", "confirmo_maximo_usd": maximo_sin})
    assert r.status_code == 409 and r.json()["reason"] == "estimado_cambio"
    assert r.json()["estimado"]["verificacion"]["incluida"] is True


def test_el_trabajo_anota_la_segunda_lectura_en_sus_versiones_y_apagado_no(srv_v, srv_off):
    pid = listo(srv_v)
    tid = crear(srv_v, pid)
    v = json.loads(sql(srv_v, "SELECT versiones_json FROM redactor_trabajos WHERE id = ?", (tid,))[0]["versiones_json"])
    assert v["verificador"]["instrucciones"] and v["verificador"]["verificacion"]
    pid2 = listo(srv_off)
    tid2 = crear(srv_off, pid2)
    v2 = json.loads(sql(srv_off, "SELECT versiones_json FROM redactor_trabajos WHERE id = ?", (tid2,))[0]["versiones_json"])
    assert "verificador" not in v2


def test_el_costo_real_entra_en_el_estimado_y_el_gasto_suma_la_segunda_lectura(srv_v):
    """El proveedor simulado cobra una cantidad fija de tokens por llamada (no es un uso realista): lo que se prueba es que el estimado
    y el maximo cubren lo gastado y que el gasto del trabajo incluye la llamada de la segunda lectura."""
    pid = listo(srv_v)
    e = estimar(srv_v, pid)
    tid = crear(srv_v, pid)
    t = esperar(srv_v, pid, tid)
    assert t["estado"] == "listo" and 0 < t["gastado_usd"] <= e["estimado_usd"] and t["gastado_usd"] <= t["maximo_usd"]
    llamadas = sql(srv_v, "SELECT COUNT(*) AS n FROM agent_runs WHERE project_id = ? AND agente IN ('redactor_hlra', 'verificador')",
                    (pid,))[0]["n"]
    assert llamadas == 2                                    # la redaccion y un lote de segunda lectura
    reservas = sql(srv_v, "SELECT estado, clave FROM redactor_reservas WHERE trabajo_id = ?", (tid,))
    assert len(reservas) == 2 and all(r["estado"] != "en_curso" for r in reservas) and any(":V1:" in r["clave"] for r in reservas)


# ── T6: rutas de la segunda lectura ──────────────────────────────────────────────────────────────────

import sqlite3  # noqa: E402
import threading  # noqa: E402

FRAG = "control de acceso del sistema"          # un trozo literal del texto del primer item (alcance incluido)
PARCIAL_1 = {"veredicto": "parcial", "motivo": "termino_de_otra_fuente", "fragmentos": [FRAG]}
NO_SOST_2 = {"veredicto": "no_sostenido", "motivo": "contradice_la_fuente", "fragmentos": []}


def vr(pid, tid, resto):
    return rh(pid, f"trabajos/{tid}/verificacion/{resto}")


def con_guion(s, verif):
    s.guion = [salida_hlra(), verif]


def hecho(s, verif=None):
    """Un trabajo ya redactado y con su segunda lectura hecha (guion: el verificador devuelve `verif`)."""
    con_guion(s, verif if verif is not None else salida_verificador(6))
    pid = listo(s)
    tid = crear(s, pid)
    assert esperar(s, pid, tid)["estado"] == "listo"
    return pid, tid


def filas(s, pid, tid):
    return {f["clase"] + str(k): f for k, f in enumerate(propuesta(s, pid, tid)["filas"])}


def por_clase(s, pid, tid, clase):
    return [f for f in propuesta(s, pid, tid)["filas"] if f["clase"] == clase]


def decidir_v(s, pid, tid, fila_id, salida, usuario="adm_a", **extra):
    return pedir(s, usuario, "POST", vr(pid, tid, "decidir"), json={"id": fila_id, "salida": salida, **extra})


def sql_w(s, consulta, args=()):
    con = sqlite3.connect(s.db_path)
    con.execute(consulta, args)
    con.commit()
    con.close()


def estado_de(s, tid, fila_id):
    return sql(s, "SELECT estado, confirmado_json FROM redactor_items WHERE trabajo_id = ? AND id = ?", (tid, fila_id))[0]


def test_la_propuesta_trae_el_veredicto_la_pregunta_y_los_descartados_por_la_segunda_lectura(srv_v):
    pid, tid = hecho(srv_v, salida_verificador(6, i1=PARCIAL_1, i2=NO_SOST_2))
    p = propuesta(srv_v, pid, tid)
    v = p["verificacion"]
    assert v["activa"] and v["parcial"] == 1 and v["no_sostenido"] == 1 and v["sostenido"] == 4 and v["fuera"] == 1 and v["puede_verificar"] is False
    inc = next(f for f in p["filas"] if f["clase"] == "alcance_incluido")
    assert inc["verif"]["v"] == "parcial" and inc["verif"]["abierto"] is True and inc["verif"]["desactualizado"] is False
    (a, b), = inc["verif"]["fragmentos"]
    assert inc["verif"]["texto_visto"][a:b] == FRAG
    exc = next(f for f in p["filas"] if f["clase"] == "alcance_excluido")
    assert exc["estado"] == "descartado" and exc["verif"]["fuera"] is True
    assert [f["id"] for f in p["descartados_2l"]] == [exc["id"]]
    br = next(f for f in p["filas"] if f["clase"] == "brecha")
    assert br["pregunta"] == {"resp": None, "abierta": True, "por": None, "en": None}
    assert "_verif" not in json.dumps(inc["confirmado"])


def test_decidir_las_salidas_de_un_parcial_y_recuperar_un_descartado(srv_v):
    pid, tid = hecho(srv_v, salida_verificador(6, i1=PARCIAL_1, i2=NO_SOST_2))
    inc = por_clase(srv_v, pid, tid, "alcance_incluido")[0]
    r = decidir_v(srv_v, pid, tid, inc["id"], "guardar_igual")
    assert r.status_code == 200, r.text
    assert r.json()["resultado"]["salida"] == "guardar_igual" and r.json()["verificacion"]["abiertos"] == 1       # queda la pregunta de la brecha
    d = por_clase(srv_v, pid, tid, "alcance_incluido")[0]["verif"]["d"]
    assert d["salida"] == "guardar_igual" and d["por"] == "adm_a"
    exc = por_clase(srv_v, pid, tid, "alcance_excluido")[0]
    r = decidir_v(srv_v, pid, tid, exc["id"], "recuperar")
    assert r.status_code == 200 and por_clase(srv_v, pid, tid, "alcance_excluido")[0]["estado"] == "propuesto"
    assert decidir_v(srv_v, pid, tid, exc["id"], "recuperar").status_code == 409          # ya no esta descartado
    acc = auditoria(srv_v, pid)
    assert any(a["action"] == "redactor_hlra_verif_decision" and "salida guardar_igual" in a["detail"] and "parcial/termino_de_otra_fuente" in a["detail"]
               for a in acc)


def test_decidir_quitar_y_las_tres_respuestas_de_la_pregunta(srv_v):
    pid, tid = hecho(srv_v, salida_verificador(6, i1=PARCIAL_1))
    inc = por_clase(srv_v, pid, tid, "alcance_incluido")[0]
    assert decidir_v(srv_v, pid, tid, inc["id"], "quitar").status_code == 200
    assert por_clase(srv_v, pid, tid, "alcance_incluido")[0]["estado"] == "descartado"
    br = por_clase(srv_v, pid, tid, "brecha")[0]
    est_antes = {f["id"]: f["estado"] for f in propuesta(srv_v, pid, tid)["filas"] if f["clase"] == "estrategia"}
    assert decidir_v(srv_v, pid, tid, br["id"], "responder_no_se").status_code == 200
    p = propuesta(srv_v, pid, tid)
    assert p["verificacion"]["sin_confirmar"] == 1 and br["id"] in [f["id"] for f in p["descartados_2l"]]
    assert {f["id"]: f["estado"] for f in p["filas"] if f["clase"] == "estrategia"} != est_antes          # la viñeta que nombra la brecha se arrastro
    assert decidir_v(srv_v, pid, tid, br["id"], "responder_no").status_code == 200                        # se puede volver a responder
    assert por_clase(srv_v, pid, tid, "brecha")[0]["estado"] == "propuesto"
    assert decidir_v(srv_v, pid, tid, br["id"], "responder_si").status_code == 200
    assert por_clase(srv_v, pid, tid, "brecha")[0]["estado"] == "descartado"


def test_decision_dos_veces_409(srv_v):
    pid, tid = hecho(srv_v, salida_verificador(6, i1=PARCIAL_1))
    inc = por_clase(srv_v, pid, tid, "alcance_incluido")[0]
    assert decidir_v(srv_v, pid, tid, inc["id"], "guardar_igual").status_code == 200
    r = decidir_v(srv_v, pid, tid, inc["id"], "quitar")
    assert r.status_code == 409 and r.json()["reason"] == "ya_decidido"
    assert por_clase(srv_v, pid, tid, "alcance_incluido")[0]["estado"] == "propuesto"          # el segundo pedido no tuvo efecto


def test_dos_decisiones_simultaneas_una_sola_escribe(srv_v):
    pid, tid = hecho(srv_v, salida_verificador(6, i1=PARCIAL_1))
    inc = por_clase(srv_v, pid, tid, "alcance_incluido")[0]
    codigos = []
    hilos = [threading.Thread(target=lambda sal=sal: codigos.append(decidir_v(srv_v, pid, tid, inc["id"], sal).status_code))
             for sal in ("guardar_igual", "quitar")]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert sorted(codigos) == [200, 409]


def test_origen_no_candidato_400_y_cuerpo_con_clave_extra_400(srv_v):
    pid, tid = hecho(srv_v, salida_verificador(6, i1=PARCIAL_1))
    inc = por_clase(srv_v, pid, tid, "alcance_incluido")[0]
    antes = estado_de(srv_v, tid, inc["id"])
    for cuerpo in ({"id": inc["id"], "salida": "confirmar_fuente", "origen": {"tipo": "manual", "ref": "inventado:0000"}},
                   {"id": inc["id"], "salida": "confirmar_fuente", "origen": {"tipo": "manual", "ref": "x", "extra": 1}},
                   {"id": inc["id"], "salida": "confirmar_fuente"},
                   {"id": inc["id"], "salida": "guardar_igual", "origen": {"tipo": "manual", "ref": "x"}},
                   {"id": inc["id"], "salida": "borrar_todo"}, {"id": "no-es-un-id", "salida": "quitar"},
                   {"id": inc["id"], "salida": "quitar", "estado": "aceptado"}, {"id": inc["id"], "salida": 7}, {"salida": "quitar"}):
        r = pedir(srv_v, "adm_a", "POST", vr(pid, tid, "decidir"), json=cuerpo)
        assert r.status_code == 400, (cuerpo, r.status_code, r.text)
    assert estado_de(srv_v, tid, inc["id"]) == antes                       # nada se aplico


def test_sin_permiso_403_proyecto_ajeno_404_y_no_gasta(srv_v):
    from _permisos_helper import dar_acceso, sembrar_usuario
    pid, tid = hecho(srv_v, salida_verificador(6, i1=PARCIAL_1))
    inc = por_clase(srv_v, pid, tid, "alcance_incluido")[0]
    sembrar_usuario(srv_v.db_path, "cli_v", "client")
    dar_acceso(srv_v.db_path, "cli_v", pid)
    esperado = {"aud_a": 403, "ana_a": 403, "sa": 403, "cli_v": 401, "adm_b": 404}
    cuerpos = (("estimar", {}), ("pendientes", {"confirmo_maximo_usd": 1.0}), ("decidir", {"id": inc["id"], "salida": "guardar_igual"}))
    for u, codigo in esperado.items():
        for accion, cuerpo in cuerpos:
            r = pedir(srv_v, u, "POST", vr(pid, tid, accion), json=cuerpo)
            assert r.status_code == codigo, (u, accion, r.status_code)
    assert "d" not in json.loads(estado_de(srv_v, tid, inc["id"])["confirmado_json"])["_verif"]
    assert sql(srv_v, "SELECT COUNT(*) AS n FROM redactor_reservas WHERE trabajo_id = ?", (tid,))[0]["n"] == 2
    # control positivo: el administrador del proyecto si puede
    assert decidir_v(srv_v, pid, tid, inc["id"], "guardar_igual").status_code == 200


def test_trabajo_o_fila_de_otro_proyecto_404(srv_v):
    pid, tid = hecho(srv_v, salida_verificador(6, i1=PARCIAL_1))
    pid2, tid2 = hecho(srv_v, salida_verificador(6, i1=PARCIAL_1))
    inc1 = por_clase(srv_v, pid, tid, "alcance_incluido")[0]
    r = decidir_v(srv_v, pid2, tid, inc1["id"], "quitar")                  # trabajo de otro proyecto
    assert r.status_code == 404
    r = decidir_v(srv_v, pid2, tid2, inc1["id"], "quitar")                 # fila de otro trabajo
    assert r.status_code == 404
    assert pedir(srv_v, "adm_a", "POST", vr(pid2, tid, "estimar"), json={}).status_code == 404
    assert "d" not in json.loads(estado_de(srv_v, tid, inc1["id"])["confirmado_json"])["_verif"]
    assert decidir_v(srv_v, pid, tid, inc1["id"], "quitar").status_code == 200       # positivo


def test_csrf_sin_origen_propio_rechazado(srv_v):
    pid, tid = hecho(srv_v, salida_verificador(6, i1=PARCIAL_1))
    inc = por_clase(srv_v, pid, tid, "alcance_incluido")[0]
    for accion, cuerpo in (("decidir", {"id": inc["id"], "salida": "quitar"}), ("estimar", {}), ("pendientes", {"confirmo_maximo_usd": 1.0})):
        r = pedir(srv_v, "adm_a", "POST", vr(pid, tid, accion), json=cuerpo, headers={"Origin": "https://sitio-ajeno.example"})
        assert r.status_code == 403, (accion, r.status_code)
    assert por_clase(srv_v, pid, tid, "alcance_incluido")[0]["estado"] == "propuesto"


def test_proyecto_cerrado_y_documento_firmado_bloquean_sin_salida(srv_v):
    pid, tid = hecho(srv_v, salida_verificador(6, i1=PARCIAL_1))
    inc = por_clase(srv_v, pid, tid, "alcance_incluido")[0]
    sql_w(srv_v, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    for accion, cuerpo in (("decidir", {"id": inc["id"], "salida": "guardar_igual"}), ("estimar", {}), ("pendientes", {"confirmo_maximo_usd": 1.0})):
        r = pedir(srv_v, "adm_a", "POST", vr(pid, tid, accion), json=cuerpo)
        assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", (accion, r.status_code, r.text)
    assert "d" not in json.loads(estado_de(srv_v, tid, inc["id"])["confirmado_json"])["_verif"]
    pid2, tid2 = hecho(srv_v, salida_verificador(6, i1=PARCIAL_1))
    inc2 = por_clase(srv_v, pid2, tid2, "alcance_incluido")[0]
    sql_w(srv_v, "INSERT INTO documents (id, project_id, doc_type, code, title, version, rev, status, json_data, created_by, created_at, updated_at) "
                 "VALUES (?, ?, 'HLRA', 'HLRA-001', 'HLRA', 1, 1, 'approved', '{}', 'seed', 1, 1)", (f"{pid2}_HLRA", pid2))
    r = decidir_v(srv_v, pid2, tid2, inc2["id"], "guardar_igual")
    assert r.status_code == 409 and r.json()["reason"] in ("documento_firmado", "documento_aprobado"), r.text
    assert "d" not in json.loads(estado_de(srv_v, tid2, inc2["id"])["confirmado_json"])["_verif"]


def test_interruptor_apagado_503_y_el_trabajo_sin_segunda_lectura_se_ve_como_hoy(srv_off, srv_v):
    pid = listo(srv_off)
    tid = crear(srv_off, pid)
    assert esperar(srv_off, pid, tid)["estado"] == "listo"
    for accion, cuerpo in (("estimar", {}), ("pendientes", {"confirmo_maximo_usd": 1.0})):
        r = pedir(srv_off, "adm_a", "POST", vr(pid, tid, accion), json=cuerpo)
        assert r.status_code == 503 and r.json()["reason"] == "verificacion_apagada"
    fila = propuesta(srv_off, pid, tid)["filas"][0]
    r = decidir_v(srv_off, pid, tid, fila["id"], "quitar")
    assert r.status_code == 409 and r.json()["reason"] == "sin_verificacion"
    p = propuesta(srv_off, pid, tid)
    assert "verificacion" not in p and "descartados_2l" not in p and all("verif" not in f and "pregunta" not in f for f in p["filas"])
    assert all(f["estado"] == "propuesto" for f in p["filas"])
    assert sql(srv_off, "SELECT COUNT(*) AS n FROM redactor_reservas WHERE trabajo_id = ?", (tid,))[0]["n"] == 1      # solo la tanda de redaccion


def _con_error_de_proveedor(s):
    s.guion = [salida_hlra(), {"_error": "limite", "tokens_entrada": 10, "tokens_salida": 1}]
    pid = listo(s)
    tid = crear(s, pid)
    assert esperar(s, pid, tid)["estado"] == "listo"
    return pid, tid


def test_estimar_y_verificar_lo_pendiente_gasta_una_vez_y_completa(srv_v):
    pid, tid = _con_error_de_proveedor(srv_v)
    p = propuesta(srv_v, pid, tid)
    assert p["verificacion"]["sin_verificar"] == 6 and p["verificacion"]["por_verificar"] == 6 and p["verificacion"]["puede_verificar"] is True
    assert p["verificacion"]["ultima"]["causas"] == {"error_proveedor": 6}
    e = pedir(srv_v, "adm_a", "POST", vr(pid, tid, "estimar"), json={})
    assert e.status_code == 200 and e.json()["items"] == 6 and e.json()["lotes"] == 1 and e.json()["alcanza"] is True
    assert 0 < e.json()["estimado_usd"] <= e.json()["maximo_usd"]
    antes = sql(srv_v, "SELECT gastado_usd FROM redactor_trabajos WHERE id = ?", (tid,))[0]["gastado_usd"]
    srv_v.ruta_guion.write_text(json.dumps([salida_verificador(6, i1=PARCIAL_1)]), encoding="utf-8")        # el reintento recibe esta respuesta
    pend = pedir(srv_v, "adm_a", "POST", vr(pid, tid, "pendientes"), json={"confirmo_maximo_usd": e.json()["maximo_usd"]})
    assert pend.status_code == 202, pend.text
    t = esperar(srv_v, pid, tid)
    assert t["estado"] == "listo" and t["gastado_usd"] > antes
    v = propuesta(srv_v, pid, tid)["verificacion"]
    assert v["sin_verificar"] == 0 and v["parcial"] == 1 and v["sostenido"] == 5 and v["por_verificar"] == 0 and v["puede_verificar"] is False
    r = pedir(srv_v, "adm_a", "POST", vr(pid, tid, "estimar"), json={})
    assert r.status_code == 409 and r.json()["reason"] == "nada_que_verificar"
    assert all(x["estado"] != "en_curso" for x in sql(srv_v, "SELECT estado FROM redactor_reservas WHERE trabajo_id = ?", (tid,)))


def test_confirmar_maximo_distinto_409_y_sin_maximo_400(srv_v):
    pid, tid = _con_error_de_proveedor(srv_v)
    antes = sql(srv_v, "SELECT gastado_usd, estado FROM redactor_trabajos WHERE id = ?", (tid,))[0]
    r = pedir(srv_v, "adm_a", "POST", vr(pid, tid, "pendientes"), json={"confirmo_maximo_usd": 0.0001})
    assert r.status_code == 409 and r.json()["reason"] == "estimado_cambio" and r.json()["estimado"]["maximo_usd"] > 0.0001
    assert pedir(srv_v, "adm_a", "POST", vr(pid, tid, "pendientes"), json={}).status_code == 400
    assert pedir(srv_v, "adm_a", "POST", vr(pid, tid, "pendientes"), json={"confirmo_maximo_usd": 1, "otro": 1}).status_code == 400
    assert pedir(srv_v, "adm_a", "POST", vr(pid, tid, "pendientes"), json={"confirmo_maximo_usd": "1"}).status_code == 400
    assert sql(srv_v, "SELECT gastado_usd, estado FROM redactor_trabajos WHERE id = ?", (tid,))[0] == antes


def test_dos_pendientes_simultaneos_uno_solo_gasta(srv_v):
    pid, tid = _con_error_de_proveedor(srv_v)
    maximo = pedir(srv_v, "adm_a", "POST", vr(pid, tid, "estimar"), json={}).json()["maximo_usd"]
    srv_v.ruta_guion.write_text(json.dumps([salida_verificador(6)]), encoding="utf-8")
    codigos = []
    hilos = [threading.Thread(target=lambda: codigos.append(pedir(srv_v, "adm_a", "POST", vr(pid, tid, "pendientes"),
                                                                   json={"confirmo_maximo_usd": maximo}).status_code)) for _ in range(2)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert sorted(codigos) == [202, 409], codigos
    assert esperar(srv_v, pid, tid)["estado"] == "listo"
    assert sql(srv_v, "SELECT COUNT(*) AS n FROM redactor_reservas WHERE trabajo_id = ? AND clave LIKE '%:V%'", (tid,))[0]["n"] == 2   # el primer intento y uno solo mas


def test_sin_consentimiento_no_se_gasta(srv_v):
    pid, tid = _con_error_de_proveedor(srv_v)
    maximo = pedir(srv_v, "adm_a", "POST", vr(pid, tid, "estimar"), json={}).json()["maximo_usd"]
    sql_w(srv_v, "UPDATE projects SET ia_consent_version = NULL WHERE id = ?", (pid,))
    r = pedir(srv_v, "adm_a", "POST", vr(pid, tid, "pendientes"), json={"confirmo_maximo_usd": maximo})
    assert r.status_code == 403 and r.json()["reason"] == "sin_consentimiento"
    assert sql(srv_v, "SELECT estado FROM redactor_trabajos WHERE id = ?", (tid,))[0]["estado"] == "listo"


# ── T8: el guardado frena lo que quedo sin verificar ─────────────────────────────────────────────────

def _guardar(s, pid, tid, total, **extra):
    return pedir(s, "adm_a", "POST", rh(pid, f"trabajos/{tid}/guardar"), json={"confirmo_total": total, **extra})


def _aceptar_y_confirmar(s, pid, tid):
    from test_redactor_hlra_rutas import confirmar
    br = por_clase(s, pid, tid, "brecha")[0]          # la brecha inferida se pregunta: la persona dice que no esta resuelta, asi que entra
    assert decidir_v(s, pid, tid, br["id"], "responder_no").status_code == 200
    filas_ = aceptar_todo(s, pid, tid)
    assert confirmar(s, pid, tid).status_code == 200
    return filas_


def test_guardar_con_items_sin_verificar_frena_y_guardar_igual_registra_la_lista_exacta(srv_v):
    pid, tid = _con_error_de_proveedor(srv_v)
    filas_ = _aceptar_y_confirmar(srv_v, pid, tid)
    r = _guardar(srv_v, pid, tid, len(filas_))
    assert r.status_code == 422 and r.json()["reason"] == "autoverificacion" and r.json()["salteable"] is True, r.text
    hs = [h for h in r.json()["hallazgos"] if h["codigo"].startswith("verif_")]
    assert len(hs) == 6 and {h["codigo"] for h in hs} == {"verif_sin_verificar"} and all(len(h["donde"]) == 32 for h in hs)
    assert sql(srv_v, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'HLRA'", (pid,))[0]["n"] == 0
    # una lista parcial no alcanza: vuelve a frenar (nada en blanco ni «todo»)
    r2 = _guardar(srv_v, pid, tid, len(filas_), autoverificacion_aceptada=hs[:2])
    assert r2.status_code == 422
    r3 = _guardar(srv_v, pid, tid, len(filas_), autoverificacion_aceptada=[{"codigo": h["codigo"], "donde": h["donde"]} for h in r.json()["hallazgos"]])
    assert r3.status_code == 200, r3.text
    contenido = json.loads(sql(srv_v, "SELECT json_data FROM documents WHERE project_id = ? AND doc_type = 'HLRA'", (pid,))[0]["json_data"])
    registro = contenido["autoverificacion_aceptada"]
    assert {x["codigo"] for x in registro} == {"verif_sin_verificar"} and len(registro) == 6 and all("fecha" in x for x in registro)
    texto = json.dumps(contenido, ensure_ascii=False)
    assert " IA " not in texto and "asistencia" not in texto.lower() and "segunda lectura" not in texto.lower()          # nada de leyendas en el documento
    assert any(a["action"] == "redactor_hlra_autoverificacion_aceptada" for a in auditoria(srv_v, pid))


def test_guardar_con_la_decision_de_cada_item_no_frena(srv_v):
    pid, tid = _con_error_de_proveedor(srv_v)
    for f in propuesta(srv_v, pid, tid)["filas"]:
        if "verif" in f:
            assert decidir_v(srv_v, pid, tid, f["id"], "guardar_igual").status_code == 200
    filas_ = _aceptar_y_confirmar(srv_v, pid, tid)
    r = _guardar(srv_v, pid, tid, len(filas_))
    assert r.status_code == 200, r.text
    contenido = json.loads(sql(srv_v, "SELECT json_data FROM documents WHERE project_id = ? AND doc_type = 'HLRA'", (pid,))[0]["json_data"])
    assert "autoverificacion_aceptada" not in contenido


def test_aceptar_un_item_con_hallazgo_abierto_409_verif_pendiente_y_aceptar_todo_lo_saltea(srv_v):
    pid, tid = hecho(srv_v, salida_verificador(6, i1=PARCIAL_1))
    inc = por_clase(srv_v, pid, tid, "alcance_incluido")[0]
    r = decidir(srv_v, pid, tid, [inc["id"]])
    assert r.status_code == 409 and r.json()["reason"] == "verif_pendiente"
    assert por_clase(srv_v, pid, tid, "alcance_incluido")[0]["estado"] == "propuesto"
    br = por_clase(srv_v, pid, tid, "brecha")[0]
    assert decidir(srv_v, pid, tid, [br["id"]], confirmar={"severidad": "mayor"}).status_code == 409          # la pregunta de la brecha esta abierta


# ── Correcciones tras la revision independiente ──────────────────────────────────────────────────────

def _sin_veredictos(s, tid, estado=None):
    """Deja a los items del trabajo como si la segunda lectura nunca los hubiera mirado (y, si se pide, el trabajo en otro estado):
    el estado en que queda un trabajo cuya fase de verificacion no corrio."""
    con = sqlite3.connect(s.db_path)
    for fid, conf in con.execute("SELECT id, confirmado_json FROM redactor_items WHERE trabajo_id = ?", (tid,)).fetchall():
        c = json.loads(conf or "{}")
        c.pop("_verif", None)
        con.execute("UPDATE redactor_items SET confirmado_json = ? WHERE id = ?", (json.dumps(c), fid))
    if estado:
        con.execute("UPDATE redactor_trabajos SET estado = ? WHERE id = ?", (estado, tid))
    con.commit()
    con.close()


def _reanudar(s, pid, tid):
    e = pedir(s, "adm_a", "POST", rh(pid, f"trabajos/{tid}/reanudar"), json={})
    assert e.status_code == 409 and e.json()["reason"] == "falta_confirmar", e.text
    r = pedir(s, "adm_a", "POST", rh(pid, f"trabajos/{tid}/reanudar"), json={"confirmo_maximo_usd": e.json()["estimado"]["maximo_usd"]})
    assert r.status_code == 202, r.text


def test_c1_el_guardado_frena_lo_que_entra_sin_veredicto_aunque_el_trabajo_verifique(srv_v):
    pid, tid = hecho(srv_v)
    _sin_veredictos(srv_v, tid)
    filas_ = _aceptar_y_confirmar(srv_v, pid, tid)
    r = _guardar(srv_v, pid, tid, len(filas_))
    assert r.status_code == 422 and r.json()["reason"] == "autoverificacion" and r.json()["salteable"] is True, r.text
    hs = [h for h in r.json()["hallazgos"] if h["codigo"].startswith("verif_")]
    assert len(hs) == 6 and {h["codigo"] for h in hs} == {"verif_sin_verificar"}
    assert sql(srv_v, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'HLRA'", (pid,))[0]["n"] == 0
    r2 = _guardar(srv_v, pid, tid, len(filas_), autoverificacion_aceptada=[{"codigo": h["codigo"], "donde": h["donde"]} for h in r.json()["hallazgos"]])
    assert r2.status_code == 200, r2.text


def test_c1_tanda_que_falla_aceptar_reanudar_y_guardar_no_deja_pasar_nada_sin_verificar(srv_v):
    pid, tid = hecho(srv_v)
    _sin_veredictos(srv_v, tid, estado="parcial")          # la fase de segunda lectura no corrio; la persona acepta lo que ya hay
    filas_ = _aceptar_y_confirmar(srv_v, pid, tid)
    srv_v.ruta_guion.write_text(json.dumps([salida_verificador(6, i1=PARCIAL_1)]), encoding="utf-8")
    p = propuesta(srv_v, pid, tid)["verificacion"]
    assert p["por_verificar"] == 6                           # lo aceptado sin veredicto tambien se verifica
    _reanudar(srv_v, pid, tid)
    assert esperar(srv_v, pid, tid)["estado"] == "listo"
    inc = por_clase(srv_v, pid, tid, "alcance_incluido")[0]
    assert inc["verif"]["v"] == "parcial" and inc["verif"]["abierto"] is True and inc["estado"] == "propuesto"      # no se acepta en silencio
    assert all(f["verif"]["v"] in ("sostenido", "parcial") for f in propuesta(srv_v, pid, tid)["filas"] if "verif" in f)
    r = _guardar(srv_v, pid, tid, len(filas_) - 1)
    assert r.status_code == 409 and r.json()["reason"] == "faltan_confirmaciones", r.text
    assert sql(srv_v, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'HLRA'", (pid,))[0]["n"] == 0


def test_i1_la_api_no_acepta_lo_descartado_por_respuesta_arrastre_o_segunda_lectura(srv_v):
    pid, tid = hecho(srv_v, salida_verificador(6, i2=NO_SOST_2))
    br = por_clase(srv_v, pid, tid, "brecha")[0]
    assert decidir_v(srv_v, pid, tid, br["id"], "responder_no_se").status_code == 200       # descartada, «sin confirmar»
    vinetas = [f for f in propuesta(srv_v, pid, tid)["filas"] if f["clase"] == "estrategia" and f["estado"] == "descartado"]
    assert vinetas and json.loads(estado_de(srv_v, tid, vinetas[0]["id"])["confirmado_json"])["_verif"]["cascada_de"] == br["id"]
    exc = por_clase(srv_v, pid, tid, "alcance_excluido")[0]
    assert exc["estado"] == "descartado" and exc["verif"]["fuera"] is True
    antes = {f["id"]: f["estado"] for f in propuesta(srv_v, pid, tid)["filas"]}
    pedidos = [([br["id"]], "aceptar", {"confirmar": {"severidad": "mayor"}}), ([vinetas[0]["id"]], "aceptar", {}), ([exc["id"]], "aceptar", {}),
               ([exc["id"]], "editar", {"texto": exc["texto"] + " del servicio"})]
    for ids, decision, extra in pedidos:
        r = decidir(srv_v, pid, tid, ids, decision, **extra)
        assert r.status_code == 409 and r.json()["reason"] == "verif_pendiente", (decision, ids, r.status_code, r.text)
    assert {f["id"]: f["estado"] for f in propuesta(srv_v, pid, tid)["filas"]} == antes
    # la brecha respondida «si» tampoco entra; responder «no» si es la salida
    assert decidir_v(srv_v, pid, tid, br["id"], "responder_si").status_code == 200
    assert decidir(srv_v, pid, tid, [br["id"]], confirmar={"severidad": "mayor"}).status_code == 409
    assert decidir_v(srv_v, pid, tid, br["id"], "responder_no").status_code == 200
    assert decidir(srv_v, pid, tid, [br["id"]], confirmar={"severidad": "mayor"}).status_code == 200


def _con_decisiones(s):
    """Un trabajo listo con la segunda lectura hecha y las decisiones de la persona ya tomadas (todo aceptado)."""
    pid, tid = hecho(s)
    br = por_clase(s, pid, tid, "brecha")[0]
    assert decidir_v(s, pid, tid, br["id"], "responder_no").status_code == 200
    aceptar_todo(s, pid, tid)
    return pid, tid


def _estados(s, pid, tid):
    return {f["id"]: (f["estado"], f["confirmado"].get("criticidad") or f["confirmado"].get("severidad")) for f in propuesta(s, pid, tid)["filas"]}


def test_i2_detener_la_verificacion_en_cola_o_con_error_del_proveedor_no_degrada_el_trabajo_listo(srv_v):
    pid, tid = _con_decisiones(srv_v)
    antes = _estados(srv_v, pid, tid)
    sql_w(srv_v, "UPDATE redactor_items SET confirmado_json = REPLACE(confirmado_json, '\"v\": \"sostenido\"', '\"v\": \"sin_verificar\", \"c\": \"tope\"') "
                 "WHERE trabajo_id = ?", (tid,))          # lo no verificado queda a la vista y se puede pedir de nuevo
    # «Verificar lo pendiente» y el proveedor falla: sigue listo
    srv_v.ruta_guion.write_text(json.dumps([{"_error": "limite", "tokens_entrada": 10, "tokens_salida": 1}]), encoding="utf-8")
    maximo = pedir(srv_v, "adm_a", "POST", vr(pid, tid, "estimar"), json={}).json()["maximo_usd"]
    assert pedir(srv_v, "adm_a", "POST", vr(pid, tid, "pendientes"), json={"confirmo_maximo_usd": maximo}).status_code == 202
    t = esperar(srv_v, pid, tid)
    assert t["estado"] == "listo" and t["error"] is None and _estados(srv_v, pid, tid) == antes
    # la pasada queda en cola y la persona la detiene: el trabajo sigue listo con sus decisiones
    sql_w(srv_v, "UPDATE redactor_trabajos SET estado = 'en_cola' WHERE id = ?", (tid,))
    r = pedir(srv_v, "adm_a", "POST", rh(pid, f"trabajos/{tid}/cancelar"))
    assert r.status_code == 200 and r.json()["resultado"] == "detenido" and r.json()["trabajo"]["estado"] == "listo", r.text
    assert _estados(srv_v, pid, tid) == antes
    assert any(a["action"] == "redactor_hlra_cancelar" for a in auditoria(srv_v, pid))


def test_m1_un_veredicto_sobre_un_texto_que_cambio_no_vale_y_se_vuelve_a_verificar(srv_v):
    pid, tid = hecho(srv_v)
    filas_ = _aceptar_y_confirmar(srv_v, pid, tid)
    inc = por_clase(srv_v, pid, tid, "alcance_incluido")[0]
    r = decidir(srv_v, pid, tid, [inc["id"]], "editar", texto=inc["texto"] + " del servicio")
    assert r.status_code == 200, r.text
    inc = por_clase(srv_v, pid, tid, "alcance_incluido")[0]
    assert inc["verif"]["v"] == "sostenido" and inc["verif"]["desactualizado"] is True and "d" not in json.loads(
        estado_de(srv_v, tid, inc["id"])["confirmado_json"])["_verif"]          # editar un sostenido no anota decision
    assert propuesta(srv_v, pid, tid)["verificacion"]["por_verificar"] == 1 and propuesta(srv_v, pid, tid)["verificacion"]["puede_verificar"] is True
    g = _guardar(srv_v, pid, tid, len(filas_))
    assert g.status_code == 422 and g.json()["reason"] == "autoverificacion", g.text
    assert [(h["codigo"], h["donde"]) for h in g.json()["hallazgos"] if h["codigo"].startswith("verif_")] == [("verif_sin_verificar", inc["id"])]
    assert sql(srv_v, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'HLRA'", (pid,))[0]["n"] == 0
    # la salida natural: verificar lo pendiente (un solo item, el editado)
    srv_v.ruta_guion.write_text(json.dumps([salida_verificador(1)]), encoding="utf-8")
    maximo = pedir(srv_v, "adm_a", "POST", vr(pid, tid, "estimar"), json={}).json()
    assert maximo["items"] == 1
    assert pedir(srv_v, "adm_a", "POST", vr(pid, tid, "pendientes"), json={"confirmo_maximo_usd": maximo["maximo_usd"]}).status_code == 202
    assert esperar(srv_v, pid, tid)["estado"] == "listo"
    inc = por_clase(srv_v, pid, tid, "alcance_incluido")[0]
    assert inc["verif"]["desactualizado"] is False and inc["estado"] == "editado"
    assert _guardar(srv_v, pid, tid, len(filas_)).status_code == 200


def test_m2_las_vinetas_arrastradas_dicen_de_que_dependen_y_vuelven_cuando_su_origen_vuelve_a_pendiente(srv_v):
    pid, tid = hecho(srv_v)
    br = por_clase(srv_v, pid, tid, "brecha")[0]
    assert decidir_v(srv_v, pid, tid, br["id"], "responder_si").status_code == 200
    vinetas = [f for f in propuesta(srv_v, pid, tid)["filas"] if f["clase"] == "estrategia" and f["estado"] == "descartado"]
    assert len(vinetas) == 1 and vinetas[0]["cascada_de"] == br["id"]            # la pantalla sabe de que item depende
    assert vinetas[0]["id"] in [f["id"] for f in propuesta(srv_v, pid, tid)["descartados_2l"]]
    # el origen vuelve a pendiente (no responde «no»): lo que se arrastro con el vuelve tambien
    r = decidir(srv_v, pid, tid, [br["id"]], "pendiente")
    assert r.status_code == 200, r.text
    estados = {f["id"]: f["estado"] for f in propuesta(srv_v, pid, tid)["filas"]}
    assert estados[br["id"]] == "propuesto" and estados[vinetas[0]["id"]] == "propuesto"
    assert "cascada_de" not in next(f for f in propuesta(srv_v, pid, tid)["filas"] if f["id"] == vinetas[0]["id"])


def test_m5_lo_arrastrado_vuelve_al_estado_que_la_persona_le_habia_dado(srv_v):
    pid, tid = hecho(srv_v)
    br = por_clase(srv_v, pid, tid, "brecha")[0]
    assert decidir_v(srv_v, pid, tid, br["id"], "responder_no").status_code == 200
    aceptar_todo(srv_v, pid, tid)
    antes = {f["id"]: (f["estado"], f["decidido_por"]) for f in propuesta(srv_v, pid, tid)["filas"]}
    (vineta,) = [f for f in propuesta(srv_v, pid, tid)["filas"] if f["clase"] == "estrategia" and f["texto"].startswith("Cubrir la brecha")]
    assert antes[vineta["id"]][0] == "aceptado"
    assert decidir_v(srv_v, pid, tid, br["id"], "responder_si").status_code == 200
    assert estado_de(srv_v, tid, vineta["id"])["estado"] == "descartado"
    assert decidir_v(srv_v, pid, tid, br["id"], "responder_no").status_code == 200
    despues = {f["id"]: (f["estado"], f["decidido_por"]) for f in propuesta(srv_v, pid, tid)["filas"]}
    assert despues[vineta["id"]] == antes[vineta["id"]] == ("aceptado", "adm_a")          # su decision no se pierde ni se la pisa
    assert despues[br["id"]][0] == "propuesto"


# ── Segunda ronda ────────────────────────────────────────────────────────────────────────────────────

def _vineta_arrastrada(s):
    """Un trabajo listo con la brecha respondida «si» (descartada) y la viñeta que la nombra arrastrada con ella."""
    pid, tid = hecho(s)
    br = por_clase(s, pid, tid, "brecha")[0]
    assert decidir_v(s, pid, tid, br["id"], "responder_si").status_code == 200
    (v,) = [f for f in propuesta(s, pid, tid)["filas"] if f["clase"] == "estrategia" and f["estado"] == "descartado"]
    assert v["cascada_de"] == br["id"]
    return pid, tid, br, v


def test_r1_la_vineta_arrastrada_no_se_acepta_con_dos_llamadas_y_su_salida_es_el_origen(srv_v):
    pid, tid, br, v = _vineta_arrastrada(srv_v)
    # primera llamada: volver a pendiente la arrastrada mientras su origen sigue fuera
    r = decidir(srv_v, pid, tid, [v["id"]], "pendiente")
    assert r.status_code == 409 and r.json()["reason"] == "verif_pendiente", r.text
    assert estado_de(srv_v, tid, v["id"])["estado"] == "descartado"
    assert decidir(srv_v, pid, tid, [v["id"]]).status_code == 409                       # y aceptarla sigue sin poder
    # control positivo: la salida valida es el ORIGEN (volver a pendiente lo restaura) y despues si se acepta
    assert decidir(srv_v, pid, tid, [br["id"]], "pendiente").status_code == 200
    assert estado_de(srv_v, tid, v["id"])["estado"] == "propuesto"
    assert decidir(srv_v, pid, tid, [v["id"]]).status_code == 200
    assert estado_de(srv_v, tid, v["id"])["estado"] == "aceptado"


def test_r1_descartar_la_arrastrada_es_decision_propia_y_el_origen_que_vuelve_no_la_pisa(srv_v):
    pid, tid, br, v = _vineta_arrastrada(srv_v)
    assert decidir(srv_v, pid, tid, [v["id"]], "descartar").status_code == 200
    c = json.loads(estado_de(srv_v, tid, v["id"])["confirmado_json"]).get("_verif", {})
    assert not ({"cascada_de", "antes", "antes_por", "antes_en"} & set(c))
    assert decidir_v(srv_v, pid, tid, br["id"], "responder_no").status_code == 200         # el origen vuelve
    assert estado_de(srv_v, tid, v["id"])["estado"] == "descartado"                       # su decision no se pisa


def test_r3_el_boton_de_verificar_lo_pendiente_solo_cuenta_lo_que_se_puede_armar(srv_v):
    pid, tid = hecho(srv_v)
    inc = por_clase(srv_v, pid, tid, "alcance_incluido")[0]
    sql_w(srv_v, "UPDATE redactor_items SET texto_editado = ?, estado = 'editado' WHERE id = ?", ("x" * 2100, inc["id"]))      # texto que no entra en un lote
    v = propuesta(srv_v, pid, tid)["verificacion"]
    assert v["por_verificar"] == 1 and v["puede_verificar"] is False
    r = pedir(srv_v, "adm_a", "POST", vr(pid, tid, "estimar"), json={})
    assert r.status_code == 409 and r.json()["reason"] == "nada_que_verificar"          # el boton no ofrecia lo que el servidor niega
    # control positivo: un texto que si se arma vuelve a ofrecer el boton
    sql_w(srv_v, "UPDATE redactor_items SET texto_editado = ? WHERE id = ?", (inc["texto"] + " del servicio", inc["id"]))
    v = propuesta(srv_v, pid, tid)["verificacion"]
    assert v["por_verificar"] == 1 and v["puede_verificar"] is True


def test_r2_un_veredicto_adverso_sobre_un_item_ya_aceptado_conserva_quien_y_cuando_lo_habia_decidido(srv_v):
    pid, tid = hecho(srv_v)
    _sin_veredictos(srv_v, tid, estado="parcial")
    _aceptar_y_confirmar(srv_v, pid, tid)
    inc = por_clase(srv_v, pid, tid, "alcance_incluido")[0]
    antes_en = sql(srv_v, "SELECT decidido_en FROM redactor_items WHERE id = ?", (inc["id"],))[0]["decidido_en"]
    srv_v.ruta_guion.write_text(json.dumps([salida_verificador(6, i1=PARCIAL_1)]), encoding="utf-8")
    _reanudar(srv_v, pid, tid)
    assert esperar(srv_v, pid, tid)["estado"] == "listo"
    fila = estado_de(srv_v, tid, inc["id"])
    verif = json.loads(fila["confirmado_json"])["_verif"]
    assert fila["estado"] == "propuesto" and verif["v"] == "parcial"
    assert (verif["antes"], verif["antes_por"], verif["antes_en"]) == ("aceptado", "adm_a", antes_en)
    # resolver el hallazgo no pierde el rastro
    assert decidir_v(srv_v, pid, tid, inc["id"], "guardar_igual").status_code == 200
    verif = json.loads(estado_de(srv_v, tid, inc["id"])["confirmado_json"])["_verif"]
    assert verif["antes_por"] == "adm_a" and verif["d"]["salida"] == "guardar_igual"


def test_r5_el_servidor_informa_que_la_pasada_solo_verifica_con_un_booleano(srv_v, srv_off):
    pid, tid = hecho(srv_v)
    t = propuesta(srv_v, pid, tid)["trabajo"]
    assert t["solo_verifica"] is False                                                   # listo: no hay pasada en marcha
    sql_w(srv_v, "UPDATE redactor_trabajos SET estado = 'en_curso' WHERE id = ?", (tid,))       # en_curso sin dueño: el trabajador no lo toma
    assert propuesta(srv_v, pid, tid)["trabajo"]["solo_verifica"] is True                # sin tandas por redactar y con segunda lectura
    sql_w(srv_v, "UPDATE redactor_trabajos SET estado = 'en_curso', tandas_hechas = 0 WHERE id = ?", (tid,))
    assert propuesta(srv_v, pid, tid)["trabajo"]["solo_verifica"] is False               # todavia redacta
    sql_w(srv_v, "UPDATE redactor_trabajos SET estado = 'listo', tandas_hechas = tandas_total WHERE id = ?", (tid,))
    pid2 = listo(srv_off)                                                                # sin segunda lectura: el campo sigue siendo falso
    tid2 = crear(srv_off, pid2)
    esperar(srv_off, pid2, tid2)
    sql_w(srv_off, "UPDATE redactor_trabajos SET estado = 'en_curso' WHERE id = ?", (tid2,))
    assert propuesta(srv_off, pid2, tid2)["trabajo"]["solo_verifica"] is False
