"""Rutas del redactor del RA (por las rutas genericas /redactor/RA/...): recorrido, confirmaciones por item, precondiciones, bloqueos,
permisos, interruptor, saldo y autoverificacion con correccion. Servidor real en procesos aparte con base descartable y proveedor
SIMULADO (AGENTES_GUION): sin red ni clave real. Datos inventados (LIMS Prueba, roles genericos)."""
import json
import sqlite3
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _frs_helper import sembrar_frs  # noqa: E402
from _ra_helper import frs_doc, urs_doc  # noqa: E402
from _redactor_helper import sembrar_documento  # noqa: E402
from test_redactor_ra_autoverificar import DE_RESIDUAL  # noqa: E402
from test_lector_rutas import auditoria, nuevo, pedir, sql  # noqa: E402
from test_redactor_urs_rutas import _fixture  # noqa: E402


def rr(pid, resto, tipo="RA"):
    return f"/api/projects/{pid}/redactor/{tipo}/{resto}"


def _riesgo(urs, peligro, S=3, P=2, D=2, fundamento="Afecta la confiabilidad del registro de la muestra en el laboratorio"):
    return {"urs": list(urs), "peligro": peligro, "control": "", "origenes": [], "mitigacion": "", "S": S, "P": P, "D": D, "Pres": P, "Dres": D,
            "respaldo_residual": "ninguno", "fundamento": fundamento, "gap": "", "fc": "",
            "origen_peligro": [{"tipo": "urs", "ref": list(urs)[0]}], "contradiccion": False}


CONSOLIDACION_SIN_NADA = {"duplicados": [], "exclusiones_a_revisar": [], "controles_omitidos": [], "contradicciones": [], "circulares": []}


def coherencia_sin_nada(filas):
    """La ultima lectura (coherencia fila por fila) sin nada que corregir."""
    return {"filas": [{"id": f"r{n:02d}", "inicial_descuenta": "ninguno", "deteccion_inicial": "evidente", "requisitos_ajenos": [], "fundamento": ""} for n in range(1, filas + 1)]}


def guion_ra():
    """Una salida por tanda del escenario: T01 (URS-001 y URS-002), T02 (URS-003), T03 (URS-NF-001, exclusion), T04 (URS-NF-002)."""
    return [
        {"riesgos": [_riesgo(["URS-001"], "Una muestra se registra con un codigo repetido y se confunde con otra del mismo lote", S=4),
                     _riesgo(["URS-002"], "Una muestra se da de baja sin motivo y nadie avisa al sistema de planta")], "exclusiones": []},
        {"riesgos": [_riesgo(["URS-003"], "Una cuenta queda sin bloquear tras varios intentos fallidos y permite el acceso indebido", S=4)],
         "exclusiones": []},
        {"riesgos": [], "exclusiones": [{"urs": ["URS-NF-001"], "motivo": "La conservacion del registro no tiene un modo de falla funcional propio"}]},
        {"riesgos": [_riesgo(["URS-NF-002"], "Una consulta tarda demasiado y el analista trabaja con datos desactualizados")], "exclusiones": []},
        CONSOLIDACION_SIN_NADA, coherencia_sin_nada(4)]


@pytest.fixture(scope="module")
def srv():
    yield from _fixture(guion_ra())


@pytest.fixture(scope="module")
def srv_lista():
    yield from _fixture(guion_ra(), REDACTORES_HABILITADOS="URS", REDACTOR_URS_HABILITADO="1")


@pytest.fixture(scope="module")
def srv_tope():
    yield from _fixture(guion_ra(), LECTOR_TOPE_USD_PROYECTO="0.001")


def listo(s, urs=True, frs=True, urs_contenido=None):
    pid = nuevo(s)
    sembrar_frs(s, pid, urs=False)
    if urs:
        sembrar_documento(s, pid, "URS", urs_contenido or urs_doc())
    if frs:
        sembrar_documento(s, pid, "FRS", frs_doc())
    return pid


def sql_w(s, consulta, args=()):
    con = sqlite3.connect(s.db_path)
    con.execute(consulta, args)
    con.commit()
    con.close()


def n_trabajos(s, pid):
    return sql(s, "SELECT COUNT(*) AS n FROM redactor_trabajos WHERE project_id = ?", (pid,))[0]["n"]


def huella_de_gasto(s, pid):
    return (n_trabajos(s, pid), sql(s, "SELECT COUNT(*) AS n FROM redactor_reservas WHERE project_id = ?", (pid,))[0]["n"],
            sql(s, "SELECT period, counter_key, n FROM usage_counters WHERE counter_key LIKE 'redactor%' ORDER BY period, counter_key"))


def estimar(s, pid, usuario="adm_a"):
    return pedir(s, usuario, "POST", rr(pid, "estimar"), json={"modo": "nuevo"})


def crear(s, pid):
    e = estimar(s, pid)
    assert e.status_code == 200, e.text
    c = pedir(s, "adm_a", "POST", rr(pid, "trabajos"), json={"modo": "nuevo", "confirmo_maximo_usd": e.json()["maximo_usd"]})
    assert c.status_code == 202, c.text
    return c.json()["trabajo"]["id"]


def esperar(s, pid, tid, plazo=40):
    fin = time.time() + plazo
    while time.time() < fin:
        t = pedir(s, "adm_a", "GET", rr(pid, f"trabajos/{tid}")).json()["trabajo"]
        if t["estado"] in ("listo", "parcial", "tope", "error", "cancelado"):
            return t
        time.sleep(0.2)
    raise AssertionError("el trabajo no termino a tiempo")


def propuesta(s, pid, tid):
    r = pedir(s, "adm_a", "GET", rr(pid, f"trabajos/{tid}/propuesta?limite=100"))
    assert r.status_code == 200, r.text
    return r.json()


def decidir(s, pid, tid, ids, decision="aceptar", **extra):
    return pedir(s, "adm_a", "POST", rr(pid, f"trabajos/{tid}/revision"), json={"ids": ids, "decision": decision, **extra})


def confirmacion(fila, **cambios):
    c = fila["campos"]
    conf = {"S": c["S_propuesta"], "P": c["P_propuesta"], "D": c["D_propuesta"], "Pres": c["Pres_propuesta"], "Dres": c["Dres_propuesta"]}
    if c["mitigacion"]:
        conf["mitigacion"] = "rechazada"
    conf.update(cambios)
    return conf


def aceptar_todo(s, pid, tid, S_por_urs=None):
    filas = propuesta(s, pid, tid)["filas"]
    for f in filas:
        extra = {}
        if f["clase"] == "riesgo":
            cambios = {"S": S_por_urs[f["campos"]["urs"][0]]} if S_por_urs and f["campos"]["urs"][0] in S_por_urs else {}
            extra["confirmar"] = confirmacion(f, **cambios)
        r = decidir(s, pid, tid, [f["id"]], **extra)
        assert r.status_code == 200, r.text
    return filas


# Los dos avisos sobre el residual (criterio de aceptacion y altos sin control) salen en los guiones de estas pruebas, que no los miran:
# cuando son lo unico que queda sin decidir, `guardar` los guarda igual. Sus pruebas: test_redactor_ra_destinos_y_criterio.py.
def sin_residuales(hallazgos):
    return [h for h in hallazgos if h["codigo"] not in DE_RESIDUAL]


def guardar(s, pid, tid, total, usuario="adm_a", **extra):
    def post(cuerpo):
        return pedir(s, usuario, "POST", rr(pid, f"trabajos/{tid}/guardar"), json={"confirmo_total": total, **cuerpo})
    r = post(extra)
    if r.status_code == 422 and r.json().get("reason") == "autoverificacion":
        ya = {(h["codigo"], h["donde"]) for k in ("autoverificacion_aceptada", "corregir") for h in extra.get(k) or []}
        faltan = [h for h in r.json()["hallazgos"] if (h["codigo"], h["donde"]) not in ya]
        if faltan and not sin_residuales(faltan):
            mas = [{"codigo": h["codigo"], "donde": h["donde"]} for h in faltan]
            return post({**extra, "autoverificacion_aceptada": list(extra.get("autoverificacion_aceptada") or []) + mas})
    return r


def hasta_listo(s, **kw):
    pid = listo(s, **kw)
    tid = crear(s, pid)
    t = esperar(s, pid, tid)
    assert t["estado"] == "listo", (t["error"], t["maximo_usd"], t["gastado_usd"], t["estimado_usd"])
    return pid, tid


def estado(s, pid):
    r = pedir(s, "adm_a", "GET", f"/api/projects/{pid}/redactor/estado")
    assert r.status_code == 200, r.text
    return {d["tipo"]: d for d in r.json()["documentos"]}


def doc_ra(s, pid):
    return json.loads(sql(s, "SELECT json_data FROM documents WHERE project_id = ? AND doc_type = 'RA'", (pid,))[0]["json_data"])


def test_recorrido_completo_ra(srv):
    pid = listo(srv)
    p = pedir(srv, "adm_a", "GET", rr(pid, "precondiciones")).json()
    assert p["listo"] is True and p["faltantes"] == [] and p["tipo"] == "RA" and p["modos"] == ["nuevo"]
    assert [c["nombre"] for c in p["campos_item"]] == ["S", "P", "D", "Pres", "Dres", "mitigacion"] and p["campos_documento"] == []
    assert p["largos"] == {"riesgo": [30, 300], "exclusion": [20, 300]}
    assert estimar(srv, pid).json()["tandas"] == 4
    tid = crear(srv, pid)
    t = esperar(srv, pid, tid)
    assert t["estado"] == "listo", (t["error"], t["maximo_usd"], t["gastado_usd"], t["estimado_usd"])
    pr = propuesta(srv, pid, tid)
    assert len(pr["filas"]) == 5 and sorted(f["clase"] for f in pr["filas"]) == ["exclusion", "riesgo", "riesgo", "riesgo", "riesgo"]
    riesgos = [f for f in pr["filas"] if f["clase"] == "riesgo"]
    assert all(f["calculado"]["RI"] and f["S_sugerida"] and "fuente" in f and "piso" in f for f in riesgos)
    assert pr["cobertura"]["total_sin_riesgo"] == 0 and pr["cobertura"]["exclusiones"] == 1
    filas = aceptar_todo(srv, pid, tid)
    r = guardar(srv, pid, tid, len(filas))
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["documento"]["creado"] is True and sorted(j["ids"].values() if isinstance(j["ids"], dict) else j["ids"]) == ["RA-001", "RA-002", "RA-003", "RA-004"]
    fila = sql(srv, "SELECT status FROM documents WHERE project_id = ? AND doc_type = 'RA'", (pid,))[0]
    assert fila["status"] == "draft" and doc_ra(srv, pid)["type"] == "RA"


def test_apagado_en_produccion_sin_variable(monkeypatch):
    from agentes import config
    monkeypatch.delenv("REDACTORES_HABILITADOS", raising=False)
    assert config.redactor_habilitado(True, "RA") is False and config.redactor_habilitado(False, "RA") is True
    monkeypatch.setenv("REDACTORES_HABILITADOS", "RA")
    assert config.redactor_habilitado(True, "RA") is True and config.redactor_habilitado(True, "FRS") is False
    monkeypatch.setenv("REDACTORES_HABILITADOS", "RA,XX")
    assert config.redactor_habilitado(True, "RA") is False          # un nombre desconocido apaga todo


def test_ra_apagado_por_lista_falla_cerrado(srv_lista):
    pid = listo(srv_lista)
    for metodo, ruta, cuerpo in (("GET", "precondiciones", None), ("POST", "estimar", {"modo": "nuevo"}),
                                 ("POST", "trabajos", {"modo": "nuevo", "confirmo_maximo_usd": 1.0})):
        r = pedir(srv_lista, "adm_a", metodo, rr(pid, ruta), **({"json": cuerpo} if cuerpo else {}))
        assert r.status_code == 503 and r.json()["reason"] == "redactor_no_habilitado", ruta
    assert n_trabajos(srv_lista, pid) == 0
    est = estado(srv_lista, pid)
    assert est["URS"]["habilitado"] is True and est["RA"]["habilitado"] is False


def test_precondiciones_gamp4_sin_frs(srv):
    pid = listo(srv, frs=False)
    antes = huella_de_gasto(srv, pid)
    p = pedir(srv, "adm_a", "GET", rr(pid, "precondiciones")).json()
    assert p["listo"] is False and p["faltantes"] == ["frs_faltante_gamp"], p
    r = estimar(srv, pid)
    assert r.status_code == 409 and r.json()["reason"] == "faltan_precondiciones" and r.json()["faltantes"] == ["frs_faltante_gamp"]
    r = pedir(srv, "adm_a", "POST", rr(pid, "trabajos"), json={"modo": "nuevo", "confirmo_maximo_usd": 1.0})
    assert r.status_code == 409 and r.json()["reason"] == "faltan_precondiciones"
    assert huella_de_gasto(srv, pid) == antes and n_trabajos(srv, pid) == 0


def test_confirmar_S_entero_por_item(srv):
    pid, tid = hasta_listo(srv)
    fila = next(f for f in propuesta(srv, pid, tid)["filas"] if f["clase"] == "riesgo")
    assert decidir(srv, pid, tid, [fila["id"]], confirmar=confirmacion(fila, S=5)).status_code == 200
    nueva = next(f for f in propuesta(srv, pid, tid)["filas"] if f["id"] == fila["id"])
    assert nueva["confirmado"]["S"] == 5 and nueva["estado"] == "aceptado" and nueva["calculado"]["RI"] == 5 * fila["campos"]["P_propuesta"] * fila["campos"]["D_propuesta"]


@pytest.mark.parametrize("cambio", [{"S": 9}, {"S": 0}, {"S": "3"}, {"S": True}, {"P": 4}, {"Dres": 0}, {"Pres": 1.5}])
def test_confirmar_S_fuera_de_rango_400(srv, cambio):
    pid, tid = hasta_listo(srv)
    fila = next(f for f in propuesta(srv, pid, tid)["filas"] if f["clase"] == "riesgo")
    antes = propuesta(srv, pid, tid)["filas"]
    r = decidir(srv, pid, tid, [fila["id"]], confirmar=confirmacion(fila, **cambio))
    assert r.status_code == 400, r.text
    assert propuesta(srv, pid, tid)["filas"] == antes


def test_riesgo_sin_confirmar_no_se_guarda(srv):
    pid, tid = hasta_listo(srv)
    filas = propuesta(srv, pid, tid)["filas"]
    assert decidir(srv, pid, tid, [f["id"] for f in filas if f["clase"] == "exclusion"]).status_code == 200
    r = decidir(srv, pid, tid, [f["id"] for f in filas if f["clase"] == "riesgo"][:1])
    assert r.status_code == 400 and r.json()["reason"] == "falta_confirmar", r.text      # aceptar un riesgo exige confirmar S, P, D, Pres y Dres
    g = guardar(srv, pid, tid, len(filas))
    assert g.status_code == 409 and g.json()["reason"] == "faltan_confirmaciones", g.text
    assert sql(srv, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'RA'", (pid,))[0]["n"] == 0


def test_sin_permiso_403(srv):
    from _permisos_helper import dar_acceso, sembrar_usuario
    pid, tid = hasta_listo(srv)
    sembrar_usuario(srv.db_path, "cli_a", "client")
    dar_acceso(srv.db_path, "cli_a", pid)
    dar_acceso(srv.db_path, "ana_a", pid)
    escrituras = ((rr(pid, "estimar"), {"modo": "nuevo"}), (rr(pid, "trabajos"), {"modo": "nuevo", "confirmo_maximo_usd": 1.0}),
                  (rr(pid, f"trabajos/{tid}/revision"), {"ids": ["a" * 32], "decision": "aceptar"}),
                  (rr(pid, f"trabajos/{tid}/guardar"), {"confirmo_total": 1}))
    lecturas = (rr(pid, "precondiciones"), rr(pid, f"trabajos/{tid}"), rr(pid, f"trabajos/{tid}/propuesta"))
    esperado_escritura = {"aud_a": 403, "ana_a": 403, "sa": 403, "cli_a": 401}
    esperado_lectura = {"aud_a": 403, "ana_a": 200, "sa": 200, "cli_a": 401}
    for u, codigo in esperado_escritura.items():
        assert [pedir(srv, u, "POST", r, json=c).status_code for r, c in escrituras] == [codigo] * 4, u
    for u, codigo in esperado_lectura.items():
        assert [pedir(srv, u, "GET", r).status_code for r in lecturas] == [codigo] * 3, u
    assert n_trabajos(srv, pid) == 1
    assert sql(srv, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'RA'", (pid,))[0]["n"] == 0


def test_otro_proyecto_404(srv):
    pid, tid = hasta_listo(srv)
    for metodo, ruta, cuerpo in (("GET", "precondiciones", None), ("GET", f"trabajos/{tid}", None), ("GET", f"trabajos/{tid}/propuesta", None),
                                 ("POST", "estimar", {"modo": "nuevo"}), ("POST", "trabajos", {"modo": "nuevo", "confirmo_maximo_usd": 1.0}),
                                 ("POST", f"trabajos/{tid}/revision", {"ids": ["a" * 32], "decision": "aceptar"}),
                                 ("POST", f"trabajos/{tid}/guardar", {"confirmo_total": 1})):
        r = pedir(srv, "adm_b", metodo, rr(pid, ruta), **({} if cuerpo is None else {"json": cuerpo}))
        assert r.status_code == 404, (ruta, r.status_code)
    assert n_trabajos(srv, pid) == 1


def test_proyecto_cerrado_409(srv):
    pid, tid = hasta_listo(srv)
    filas = aceptar_todo(srv, pid, tid)
    antes = huella_de_gasto(srv, pid)
    sql_w(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    est = estado(srv, pid)
    assert est["RA"]["bloqueo"] == "proyecto_cerrado" and est["RA"]["listo"] is False
    for metodo, ruta, cuerpo in (("GET", "precondiciones", None), ("POST", "estimar", {"modo": "nuevo"}),
                                 ("POST", "trabajos", {"modo": "nuevo", "confirmo_maximo_usd": 1.0}),
                                 ("POST", f"trabajos/{tid}/guardar", {"confirmo_total": len(filas)})):
        r = pedir(srv, "adm_a", metodo, rr(pid, ruta), **({} if cuerpo is None else {"json": cuerpo}))
        assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", (ruta, r.status_code, r.text)
    assert huella_de_gasto(srv, pid) == antes
    assert sql(srv, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'RA'", (pid,))[0]["n"] == 0


def test_ra_firmado_no_se_escribe(srv):
    pid = listo(srv)
    sembrar_documento(srv, pid, "RA", {"docType": "RA", "secciones": []})
    sql_w(srv, "UPDATE documents SET status = 'approved' WHERE project_id = ? AND doc_type = 'RA'", (pid,))
    antes = huella_de_gasto(srv, pid)
    assert estado(srv, pid)["RA"]["bloqueo"] == "documento_firmado"
    for metodo, ruta, cuerpo in (("GET", "precondiciones", None), ("POST", "estimar", {"modo": "nuevo"}),
                                 ("POST", "trabajos", {"modo": "nuevo", "confirmo_maximo_usd": 1.0})):
        r = pedir(srv, "adm_a", metodo, rr(pid, ruta), **({} if cuerpo is None else {"json": cuerpo}))
        assert r.status_code == 409 and r.json()["reason"] == "documento_firmado", (ruta, r.status_code, r.text)
    assert huella_de_gasto(srv, pid) == antes
    assert json.loads(sql(srv, "SELECT json_data FROM documents WHERE project_id = ? AND doc_type = 'RA'", (pid,))[0]["json_data"]) == {"docType": "RA", "secciones": []}


def test_ra_existente_no_se_redacta_otra_vez(srv):
    pid = listo(srv)
    sembrar_documento(srv, pid, "RA", {"docType": "RA", "secciones": []})
    r = estimar(srv, pid)
    assert r.status_code == 409 and r.json()["faltantes"] == ["ra_existente"], r.text


def test_sin_saldo_no_encola(srv_tope):
    pid = listo(srv_tope)
    antes = huella_de_gasto(srv_tope, pid)
    e = estimar(srv_tope, pid)
    assert e.status_code == 200 and e.json()["alcanza"] is False and e.json()["tope_usd"] == 0.001
    c = pedir(srv_tope, "adm_a", "POST", rr(pid, "trabajos"), json={"modo": "nuevo", "confirmo_maximo_usd": e.json()["maximo_usd"]})
    assert c.status_code == 409 and c.json()["reason"] == "saldo_insuficiente", c.text
    assert huella_de_gasto(srv_tope, pid) == antes and n_trabajos(srv_tope, pid) == 0


def test_guardar_con_corregir_sube_al_piso(srv):
    urs = urs_doc()
    urs["secciones"][1]["filas"][4][2] = "notificar cada evento adverso del producto para la farmacovigilancia"
    pid, tid = hasta_listo(srv, urs_contenido=urs)
    filas = aceptar_todo(srv, pid, tid, S_por_urs={"URS-003": 2})
    r = guardar(srv, pid, tid, len(filas))
    assert r.status_code == 422 and r.json()["reason"] == "autoverificacion", r.text
    hall = r.json()["hallazgos"]
    piso = [h for h in hall if h["codigo"] == "severidad_bajo_piso"]
    assert piso and piso[0]["donde"].startswith("RA-") and r.json()["salteable"] is True
    assert sql(srv, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'RA'", (pid,))[0]["n"] == 0
    r = guardar(srv, pid, tid, len(filas), corregir=[{"codigo": h["codigo"], "donde": h["donde"]} for h in piso])
    assert r.status_code == 200, r.text
    fmea = next(s for s in doc_ra(srv, pid)["secciones"] if s.get("tipo") == "tabla-fmea")
    fila = next(f for f in fmea["filas"] if isinstance(f, dict) and f.get("urs") == "URS-003")
    assert fila["S"] == 4


def test_guardar_igual_asienta_una_vez(srv):
    urs = urs_doc()
    urs["secciones"][1]["filas"][4][2] = "notificar cada evento adverso del producto para la farmacovigilancia"
    pid, tid = hasta_listo(srv, urs_contenido=urs)
    filas = aceptar_todo(srv, pid, tid, S_por_urs={"URS-003": 2})
    r = guardar(srv, pid, tid, len(filas))
    hall = [h for h in r.json()["hallazgos"] if h["codigo"] == "severidad_bajo_piso"]
    r = guardar(srv, pid, tid, len(filas), autoverificacion_aceptada=[{"codigo": h["codigo"], "donde": h["donde"]} for h in hall])
    assert r.status_code == 200, r.text
    ev = [e for e in auditoria(srv, pid) if e["action"] == "redactor_ra_autoverificacion_aceptada"]
    assert len(ev) == 1
    assert guardar(srv, pid, tid, len(filas)).status_code == 409


def test_auditoria_sin_texto_libre(srv, capfd):
    pid, tid = hasta_listo(srv)
    filas = aceptar_todo(srv, pid, tid)
    assert guardar(srv, pid, tid, len(filas)).status_code == 200
    ev = [e for e in auditoria(srv, pid) if e["action"].startswith("redactor_ra_")]
    assert {e["action"] for e in ev} >= {"redactor_ra_inicio", "redactor_ra_revision", "redactor_ra_guardar"}
    texto = " ".join(e["detail"] for e in ev) + capfd.readouterr().out
    for tabu in ("codigo repetido", "acceso indebido", "datos desactualizados", "sistema de planta", "conservacion del registro", "confiabilidad"):
        assert tabu not in texto
    assert "RA-001" in texto
