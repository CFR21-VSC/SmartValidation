"""Rutas del redactor de HLRA (por las rutas genericas /redactor/HLRA/...): recorrido completo, confirmaciones, existente, permisos,
interruptor. Servidor real en procesos aparte con base descartable y proveedor SIMULADO (AGENTES_GUION): sin red ni clave real."""
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _redactor_helper import CONFIRMACIONES_GAMP4, salida_hlra, sembrar_documento, sembrar_hlra  # noqa: E402
from test_lector_rutas import auditoria, nuevo, pedir, sql  # noqa: E402
from test_redactor_urs_rutas import _fixture  # noqa: E402


def rh(pid, resto):
    return f"/api/projects/{pid}/redactor/HLRA/{resto}"


@pytest.fixture(scope="module")
def srv():
    yield from _fixture([salida_hlra()])


@pytest.fixture(scope="module")
def srv_lista():
    yield from _fixture([salida_hlra()], REDACTORES_HABILITADOS="URS", REDACTOR_URS_HABILITADO="1")


def listo(s, **kw):
    pid = nuevo(s)
    sembrar_hlra(s, pid, **kw)
    return pid


def n_trabajos(s, pid):
    return sql(s, "SELECT COUNT(*) AS n FROM redactor_trabajos WHERE project_id = ?", (pid,))[0]["n"]


def crear(s, pid, usuario="adm_a"):
    e = pedir(s, usuario, "POST", rh(pid, "estimar"), json={"modo": "nuevo"})
    assert e.status_code == 200, e.text
    c = pedir(s, usuario, "POST", rh(pid, "trabajos"), json={"modo": "nuevo", "confirmo_maximo_usd": e.json()["maximo_usd"]})
    assert c.status_code == 202, c.text
    return c.json()["trabajo"]["id"]


def esperar(s, pid, tid, plazo=40):
    fin = time.time() + plazo
    while time.time() < fin:
        t = pedir(s, "adm_a", "GET", rh(pid, f"trabajos/{tid}")).json()["trabajo"]
        if t["estado"] in ("listo", "parcial", "tope", "error", "cancelado"):
            return t
        time.sleep(0.2)
    raise AssertionError("el trabajo no termino a tiempo")


def propuesta(s, pid, tid):
    r = pedir(s, "adm_a", "GET", rh(pid, f"trabajos/{tid}/propuesta?limite=100"))
    assert r.status_code == 200, r.text
    return r.json()


def decidir(s, pid, tid, ids, decision="aceptar", **extra):
    return pedir(s, "adm_a", "POST", rh(pid, f"trabajos/{tid}/revision"), json={"ids": ids, "decision": decision, **extra})


def aceptar_todo(s, pid, tid, criticidad="CRITICO"):
    filas = propuesta(s, pid, tid)["filas"]
    resto = [f["id"] for f in filas if f["clase"] != "funcion"]
    funciones = [f["id"] for f in filas if f["clase"] == "funcion"]
    assert decidir(s, pid, tid, resto).status_code == 200
    r = decidir(s, pid, tid, funciones, confirmar={"criticidad": criticidad})
    assert r.status_code == 200, r.text
    return filas


def confirmar(s, pid, tid, valores=None):
    return pedir(s, "adm_a", "POST", rh(pid, f"trabajos/{tid}/confirmaciones"), json={"valores": valores or dict(CONFIRMACIONES_GAMP4)})


def guardar(s, pid, tid, total, usuario="adm_a"):
    return pedir(s, usuario, "POST", rh(pid, f"trabajos/{tid}/guardar"), json={"confirmo_total": total})


def hasta_listo(s):
    pid = listo(s)
    tid = crear(s, pid)
    assert esperar(s, pid, tid)["estado"] == "listo"
    return pid, tid


def test_recorrido_completo_hlra(srv):
    pid = listo(srv)
    p = pedir(srv, "adm_a", "GET", rh(pid, "precondiciones")).json()
    assert p["listo"] is True and p["faltantes"] == [] and p["tipo"] == "HLRA" and p["modos"] == ["nuevo"]
    nombres = [c["nombre"] for c in p["campos_documento"]]
    assert nombres == ["S", "P", "D", "ctx_proceso", "ctx_dato", "ctx_impacto", "ctx_proveedor", "ctx_servicio", "juicio_ppq", "juicio_ds"]
    tid = crear(srv, pid)
    t = esperar(srv, pid, tid)
    assert t["estado"] == "listo", (t["error"], t["maximo_usd"], t["gastado_usd"], t["estimado_usd"])
    pr = propuesta(srv, pid, tid)
    assert {f["clase"] for f in pr["filas"]} == {"alcance_incluido", "alcance_excluido", "proceso", "funcion", "brecha"}
    assert pr["propuesta_doc"]["S"]["valor"] == 4 and pr["propuesta_doc"]["P_sugerida"] == 2 and pr["cobertura"]["total_items_usa"] == 3
    assert all(f["fuente"] for f in pr["filas"]) and "MAN-LIMS-001" in pr["filas"][0]["fuente"]
    filas = aceptar_todo(srv, pid, tid)
    assert confirmar(srv, pid, tid).status_code == 200
    r = guardar(srv, pid, tid, len(filas))
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["documento"]["creado"] is True and sorted(j["ids"]) == ["FC-01", "FC-02", "GAP-001"] and j["avisos"] == []
    contenido = json.loads(sql(srv, "SELECT json_data FROM documents WHERE project_id = ? AND doc_type = 'HLRA'", (pid,))[0]["json_data"])
    assert len(contenido["secciones"]) == 17 and contenido["document"]["escalaRiesgo"] == "v2"
    fc = next(s for s in contenido["secciones"] if s["titulo"] == "FUNCIONES CRÍTICAS GxP")
    assert [f[0] for f in fc["filas"]] == ["FC-01", "FC-02"]
    # el motor lo lee y el redactor de URS lo toma como fuente con los ids FC-NN
    from agentes import redactor_hlra_documento as dh, redactor_urs_fuentes as fu
    lectura = dh._motor().leer_hlra(contenido)
    assert lectura["escala"] == "v2" and lectura["S"] == 4 and lectura["indice"] == 16 and lectura["hayFactores"] is True
    h = fu.hlra_de_documento(contenido)
    assert [f["ref"] for f in h["funciones"]] == ["FC-01", "FC-02"] and [g["id"] for g in h["gaps"]] == ["GAP-001"]
    assert fu.docs_aplicables_de_hlra(contenido)["PPQ"]["estado"] == "No aplica"
    assert sql(srv, "SELECT status FROM documents WHERE project_id = ? AND doc_type = 'HLRA'", (pid,))[0]["status"] == "draft"


def test_guardar_sin_confirmar_sigue_frenado(srv):
    pid, tid = hasta_listo(srv)
    filas = propuesta(srv, pid, tid)["filas"]
    assert decidir(srv, pid, tid, [f["id"] for f in filas if f["clase"] != "funcion"]).status_code == 200
    r = guardar(srv, pid, tid, len(filas))
    assert r.status_code == 409 and r.json()["reason"] == "faltan_confirmaciones"
    j = r.json()
    assert j["sin_doc_S"] == j["sin_doc_P"] == j["sin_doc_D"] == 1 and j["sin_criticidad"] == 2 and j["sin_doc_juicio_ppq"] == 1
    assert j["sin_doc_juicio_ds"] == 1 and j["sin_doc_ctx_proceso"] == 1
    # decidir una funcion sin criticidad no se acepta
    f = [x["id"] for x in filas if x["clase"] == "funcion"]
    assert decidir(srv, pid, tid, f).status_code == 400
    assert decidir(srv, pid, tid, f, confirmar={"criticidad": "CRITICO"}).status_code == 200
    r = guardar(srv, pid, tid, len(filas))
    assert r.json()["sin_criticidad"] == 0 and r.json()["sin_doc_S"] == 1
    assert confirmar(srv, pid, tid, {"S": 4, "P": 2, "D": 2}).status_code == 200
    r = guardar(srv, pid, tid, len(filas))
    assert r.status_code == 409 and r.json()["sin_doc_S"] == 0 and r.json()["sin_doc_ctx_dato"] == 1


def test_confirmaciones_rechaza_campos_y_valores_fuera_de_lista(srv):
    pid, tid = hasta_listo(srv)
    for valores in ({"Z": 1}, {"S": 6}, {"P": "2"}, {"juicio_ds": "Obligatorio"}, {"S": True}, {"ctx_dato": "Muy alta"}):
        r = confirmar(srv, pid, tid, valores)
        assert r.status_code == 400 and r.json()["reason"] == "campo", valores


def test_juicio_ds_no_existe_en_gamp_5_ni_ppq_en_gamp_5(srv):
    pid = listo(srv, categoria="GAMP 5")
    tid = crear(srv, pid)
    assert esperar(srv, pid, tid)["estado"] == "listo"
    nombres = [c["nombre"] for c in pedir(srv, "adm_a", "GET", rh(pid, "precondiciones")).json()["campos_documento"]]
    assert "juicio_ds" not in nombres and "juicio_ppq" not in nombres
    assert confirmar(srv, pid, tid, {"juicio_ds": "Opcional"}).status_code == 400
    pid3 = listo(srv, categoria="GAMP 3")
    nombres3 = [c["nombre"] for c in pedir(srv, "adm_a", "GET", rh(pid3, "precondiciones")).json()["campos_documento"]]
    assert "juicio_ppq" in nombres3 and "juicio_ds" not in nombres3


def test_hlra_existente_409(srv):
    pid = listo(srv)
    sembrar_documento(srv, pid, "HLRA", {"docType": "HLRA", "secciones": []})
    p = pedir(srv, "adm_a", "GET", rh(pid, "precondiciones")).json()
    assert p["listo"] is True and "hlra_existente" in p["avisos"] and p["documento"]["existe"] is True
    for ruta, cuerpo in (("estimar", {"modo": "nuevo"}), ("trabajos", {"modo": "nuevo", "confirmo_maximo_usd": 1.0})):
        r = pedir(srv, "adm_a", "POST", rh(pid, ruta), json=cuerpo)
        assert r.status_code == 409 and r.json()["reason"] == "hlra_existente", r.text
    assert n_trabajos(srv, pid) == 0


def test_faltan_precondiciones_con_codigos_cerrados(srv):
    from agentes import redactor_hlra_fuentes as fh
    pid = listo(srv, descripcion=False, gampi=False, levantamiento=False)
    r = pedir(srv, "adm_a", "POST", rh(pid, "estimar"), json={"modo": "nuevo"})
    j = r.json()
    assert r.status_code == 409 and j["reason"] == "faltan_precondiciones"
    assert set(j["faltantes"]) == {"descripcion_faltante", "sin_levantamiento_listo", "gampi_sin_corrida_aceptada"} <= set(fh.FALTANTES)
    assert n_trabajos(srv, pid) == 0


def test_confirmar_dos_veces_gana_la_ultima_y_cambia_la_huella(srv):
    pid, tid = hasta_listo(srv)
    aceptar_todo(srv, pid, tid)
    assert confirmar(srv, pid, tid, {"S": 3}).json()["confirmaciones"]["S"] == 3
    a = confirmar(srv, pid, tid, {"S": 5}).json()
    assert a["confirmaciones"]["S"] == 5 and a["pendientes"]["sin_doc_S"] == 0


def test_cobertura_informa_y_no_bloquea(srv):
    pid, tid = hasta_listo(srv)
    pr = propuesta(srv, pid, tid)
    cob = pr["cobertura"]
    assert cob["total_items_usa"] == 3 and isinstance(cob["items_usa_sin_funcion_critica"], list)
    assert all(set(x) == {"ref"} for x in cob["items_usa_sin_funcion_critica"])
    filas = aceptar_todo(srv, pid, tid)
    confirmar(srv, pid, tid)
    assert guardar(srv, pid, tid, len(filas)).status_code == 200


def test_el_hlra_guardado_pasa_el_freno_del_motor_y_lo_lee_el_motor(srv):
    pid, tid = hasta_listo(srv)
    filas = aceptar_todo(srv, pid, tid)
    confirmar(srv, pid, tid)
    assert guardar(srv, pid, tid, len(filas)).status_code == 200
    pack = pedir(srv, "adm_a", "GET", f"/api/projects/{pid}/coherence-pack?for=URS").json()
    assert not pack.get("blockingIssues") and not pack.get("sequenceGaps")


def test_sin_texto_libre_en_auditoria(srv):
    pid, tid = hasta_listo(srv)
    filas = aceptar_todo(srv, pid, tid)
    confirmar(srv, pid, tid)
    guardar(srv, pid, tid, len(filas))
    ev = [e for e in auditoria(srv, pid) if e["action"].startswith("redactor_hlra_")]
    assert {e["action"] for e in ev} >= {"redactor_hlra_inicio", "redactor_hlra_revision", "redactor_hlra_confirmaciones", "redactor_hlra_guardar"}
    texto = " ".join(e["detail"] for e in ev)
    for tabu in ("Control de acceso", "Respaldo sin evidencia", "Recepción de muestras", "Detalle inventado"):
        assert tabu not in texto
    assert "FC-01" in texto and "GAP-001" in texto


def test_permisos_hlra(srv):
    pid, tid = hasta_listo(srv)
    for u in ("aud_a",):
        assert pedir(srv, u, "POST", rh(pid, "estimar"), json={"modo": "nuevo"}).status_code == 403
        assert pedir(srv, u, "POST", rh(pid, f"trabajos/{tid}/confirmaciones"), json={"valores": {"S": 3}}).status_code == 403
        assert pedir(srv, u, "POST", rh(pid, f"trabajos/{tid}/revision"), json={"ids": ["a" * 32], "decision": "aceptar"}).status_code == 403
        assert guardar(srv, pid, tid, 1, usuario=u).status_code == 403
    assert pedir(srv, "adm_b", "GET", rh(pid, "precondiciones")).status_code in (403, 404)       # sin acceso al proyecto
    assert pedir(srv, "adm_b", "POST", rh(pid, "estimar"), json={"modo": "nuevo"}).status_code in (403, 404)


def test_tipo_no_coincide_con_el_trabajo(srv):
    pid, tid = hasta_listo(srv)
    r = pedir(srv, "adm_a", "GET", f"/api/projects/{pid}/redactor/URS/trabajos/{tid}")
    assert r.status_code in (404, 409)
    assert pedir(srv, "adm_a", "GET", rh(pid, f"trabajos/{tid}")).json()["trabajo"]["tipo"] == "HLRA"


def test_hlra_apagado_por_lista(srv_lista):
    pid = listo(srv_lista)
    for metodo, ruta, cuerpo in (("GET", "precondiciones", None), ("POST", "estimar", {"modo": "nuevo"}),
                                 ("POST", "trabajos", {"modo": "nuevo", "confirmo_maximo_usd": 1.0})):
        r = pedir(srv_lista, "adm_a", metodo, rh(pid, ruta), **({"json": cuerpo} if cuerpo else {}))
        assert r.status_code == 503 and r.json()["reason"] == "redactor_no_habilitado", ruta
    assert n_trabajos(srv_lista, pid) == 0
    estado = pedir(srv_lista, "adm_a", "GET", f"/api/projects/{pid}/redactor/estado").json()["documentos"]
    por_tipo = {d["tipo"]: d for d in estado}
    assert por_tipo["URS"]["habilitado"] is True and por_tipo["HLRA"]["habilitado"] is False


def test_aviso_vp_desactualizado_es_funcion_pura():
    from agentes import redactor_perfil_hlra as ph
    f = ph.avisos_cruzados
    assert f({"HLRA": {"actualizado_en": 20.0}, "VP": {"actualizado_en": 10.0}}) == ["vp_desactualizado"]
    assert f({"HLRA": {"actualizado_en": 10.0}, "VP": {"actualizado_en": 20.0}}) == []
    assert f({"HLRA": {"actualizado_en": 10.0}, "VP": None}) == [] and f({"HLRA": None, "VP": {"actualizado_en": 1.0}}) == []
    assert f({"HLRA": {"ambiguo": True}, "VP": {"actualizado_en": 1.0}}) == [] and f({}) == [] and f(None) == []
    assert f({"HLRA": {"actualizado_en": "x"}, "VP": {"actualizado_en": 1.0}}) == []


def test_guardar_avisa_si_el_vp_es_anterior_y_el_estado_lo_muestra(srv):
    pid, tid = hasta_listo(srv)
    sembrar_documento(srv, pid, "VP", {"docType": "VP", "secciones": []}, actualizado=time.time() - 3600)
    filas = aceptar_todo(srv, pid, tid)
    assert confirmar(srv, pid, tid).status_code == 200
    r = guardar(srv, pid, tid, len(filas))
    assert r.status_code == 200, r.text
    assert r.json()["avisos"] == ["vp_desactualizado"]
    est = pedir(srv, "adm_a", "GET", f"/api/projects/{pid}/redactor/estado").json()["documentos"]
    assert next(d for d in est if d["tipo"] == "HLRA")["avisos_cruzados"] == ["vp_desactualizado"]
    assert next(d for d in est if d["tipo"] == "URS")["avisos_cruzados"] == []
