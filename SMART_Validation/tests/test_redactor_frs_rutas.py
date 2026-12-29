"""Rutas del redactor de FRS (por las rutas genericas /redactor/FRS/...): recorrido completo, previos, desactualizado, bloqueos tempranos,
permisos e interruptor. Servidor real en procesos aparte con base descartable y proveedor SIMULADO (AGENTES_GUION): sin red ni clave real.
Datos inventados."""
import json
import sqlite3
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _frs_helper import guion_frs, req, sembrar_frs, urs_doc  # noqa: E402
from agentes import lector_levantamientos as lv  # noqa: E402
from _redactor_helper import sembrar_documento  # noqa: E402
from test_lector_rutas import auditoria, nuevo, pedir, ses, sql  # noqa: E402
from test_redactor_urs_rutas import _fixture  # noqa: E402


def rf(pid, resto, tipo="FRS"):
    return f"/api/projects/{pid}/redactor/{tipo}/{resto}"


@pytest.fixture(scope="module")
def srv():
    yield from _fixture(guion_frs())


@pytest.fixture(scope="module")
def srv_lista():
    yield from _fixture(guion_frs(), REDACTORES_HABILITADOS="URS", REDACTOR_URS_HABILITADO="1")


@pytest.fixture(scope="module")
def srv_tope():
    yield from _fixture(guion_frs(), LECTOR_TOPE_USD_PROYECTO="0.001")


@pytest.fixture(scope="module")
def srv_cupo():
    yield from _fixture(guion_frs(), REDACTOR_URS_TANDAS_DIA_USUARIO="2")


def guion_con_logica():
    """El guion del escenario mas, en la primera tanda, un calculo citado a la pagina que lo describe y un URS con logica no documentada."""
    salidas = guion_frs()
    salidas[0]["requisitos"].append(req("regla", "se toma el prefijo del sector y se le agrega un correlativo de 7 digitos", ("URS-001",),
                                        [{"tipo": "pagina", "ref": "MAN:p3"}], rotulo="Código de muestra",
                                        entradas="prefijo del sector y correlativo", resultado="código único de la muestra"))
    salidas[0]["logica_no_documentada"].append({"urs": "URS-002"})
    return salidas


@pytest.fixture(scope="module")
def srv_logica():
    yield from _fixture(guion_con_logica())


def listo(s, **kw):
    pid = nuevo(s)
    sembrar_frs(s, pid, **kw)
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
    return pedir(s, usuario, "POST", rf(pid, "estimar"), json={"modo": "nuevo"})


def crear(s, pid, usuario="adm_a"):
    e = estimar(s, pid, usuario)
    assert e.status_code == 200, e.text
    c = pedir(s, usuario, "POST", rf(pid, "trabajos"), json={"modo": "nuevo", "confirmo_maximo_usd": e.json()["maximo_usd"]})
    assert c.status_code == 202, c.text
    return c.json()["trabajo"]["id"]


def esperar(s, pid, tid, plazo=40):
    fin = time.time() + plazo
    while time.time() < fin:
        t = pedir(s, "adm_a", "GET", rf(pid, f"trabajos/{tid}")).json()["trabajo"]
        if t["estado"] in ("listo", "parcial", "tope", "error", "cancelado"):
            return t
        time.sleep(0.2)
    raise AssertionError("el trabajo no termino a tiempo")


def propuesta(s, pid, tid):
    r = pedir(s, "adm_a", "GET", rf(pid, f"trabajos/{tid}/propuesta?limite=100"))
    assert r.status_code == 200, r.text
    return r.json()


def decidir(s, pid, tid, ids, decision="aceptar", **extra):
    return pedir(s, "adm_a", "POST", rf(pid, f"trabajos/{tid}/revision"), json={"ids": ids, "decision": decision, **extra})


def aceptar_todo(s, pid, tid):
    filas = propuesta(s, pid, tid)["filas"]
    r = decidir(s, pid, tid, [f["id"] for f in filas])
    assert r.status_code == 200, r.text
    return filas


def guardar(s, pid, tid, total, usuario="adm_a"):
    return pedir(s, usuario, "POST", rf(pid, f"trabajos/{tid}/guardar"), json={"confirmo_total": total})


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


def test_recorrido_completo_frs(srv):
    pid = listo(srv)
    p = pedir(srv, "adm_a", "GET", rf(pid, "precondiciones")).json()
    assert p["listo"] is True and p["faltantes"] == [] and p["tipo"] == "FRS" and p["modos"] == ["nuevo"]
    assert [(c["nombre"], c["clases"]) for c in p["campos_item"]] == [("destino", ["sin_funcion"])] and p["campos_documento"] == []
    assert p["largos"] == {**{c: [20, 300] for c in ("funcional", "interfaz", "desempeno", "error")}, "regla": [20, 600], "punto_abierto": [35, 300], "contradiccion_no_declarada": [35, 300]}
    e = estimar(srv, pid).json()
    assert e["tandas"] == 4
    tid = crear(srv, pid)
    t = esperar(srv, pid, tid)
    assert t["estado"] == "listo", (t["error"], t["maximo_usd"], t["gastado_usd"], t["estimado_usd"])
    pr = propuesta(srv, pid, tid)
    assert len(pr["filas"]) == 7 and sorted({f["clase"] for f in pr["filas"]}) == ["desempeno", "funcional", "interfaz"]
    assert all("fuente" in f and f["campos"]["tipo_heredado"] in ("M", "D") for f in pr["filas"])
    assert pr["cobertura"]["urs_sin_frs"] == [] and pr["cobertura"]["total_urs"] == 5
    assert "MAN-LIMS-001" in " ".join(f["fuente"] for f in pr["filas"])
    filas = aceptar_todo(srv, pid, tid)
    r = guardar(srv, pid, tid, len(filas))
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["documento"]["creado"] is True and sorted(j["ids"]) == ["FRS-001", "FRS-002", "FRS-003", "FRS-004", "FRS-005", "FRS-IF-001"]
    fila = sql(srv, "SELECT json_data, status FROM documents WHERE project_id = ? AND doc_type = 'FRS'", (pid,))[0]
    assert fila["status"] == "draft"
    contenido = json.loads(fila["json_data"])
    assert len(contenido["secciones"]) == 10
    assert contenido["document"]["extras"]["Total de FRS"] == "6 requerimientos funcionales (5 funcionales + 1 de interfaz)"
    from agentes import redactor_frs_documento as dfr
    assert [x["id"] for x in dfr.frs_de_documento(contenido)["requisitos"]] == ["FRS-001", "FRS-002", "FRS-003", "FRS-004", "FRS-005", "FRS-IF-001"]


def test_recorrido_con_calculo_y_logica_no_documentada(srv_logica):
    s = srv_logica
    pid = listo(s)
    lev = sql(s, "SELECT id FROM lector_levantamientos WHERE project_id = ?", (pid,))[0]["id"]
    texto = "Al guardar se toma el prefijo del sector y se le agrega un correlativo de 7 digitos."
    sql_w(s, "INSERT INTO lector_levantamiento_textos (levantamiento_id, project_id, paginas_z) VALUES (?, ?, ?)",
          (lev, pid, lv._comprimir([{"n": 3, "texto": texto}])))
    tid = crear(s, pid)
    t = esperar(s, pid, tid)
    assert t["estado"] == "listo", t["error"]
    pr = propuesta(s, pid, tid)
    por_clase = {f["clase"]: f for f in pr["filas"]}
    regla, logica = por_clase["regla"], por_clase["logica_no_documentada"]
    assert "MAN pág. 3" in regla["fuente"] and logica["campos"]["urs_origen"] == ["URS-002"]
    assert pr["cobertura"]["total_reglas"] == 1 and pr["cobertura"]["total_logica_no_documentada"] == 1
    r = decidir(s, pid, tid, [regla["id"]], "editar", texto=regla["texto"], campos={"entradas": "el prefijo del sector y el correlativo"})
    assert r.status_code == 200, r.text
    otras = [f["id"] for f in pr["filas"] if f["id"] != regla["id"]]
    assert decidir(s, pid, tid, otras).status_code == 200
    r = guardar(s, pid, tid, len(pr["filas"]))
    assert r.status_code == 200, r.text
    doc = json.loads(sql(s, "SELECT json_data FROM documents WHERE project_id = ? AND doc_type = 'FRS'", (pid,))[0]["json_data"])
    tablas = {x.get("titulo"): x for x in doc["secciones"]}
    assert tablas["CÁLCULOS Y REGLAS DEL SISTEMA"]["filas"][0][1] == "el prefijo del sector y el correlativo"
    assert tablas["REQUERIMIENTOS CON LÓGICA NO DOCUMENTADA EN LAS FUENTES"]["filas"][0][0]["text"] == "URS-002"
    assert not [a for a in auditoria(s, pid) if "prefijo del sector" in json.dumps(a, default=str, ensure_ascii=False)]


def test_sin_urs_frena_antes_de_gastar(srv):
    pid = listo(srv, urs=False)
    antes = huella_de_gasto(srv, pid)
    p = pedir(srv, "adm_a", "GET", rf(pid, "precondiciones")).json()
    assert p["listo"] is False and "urs_faltante" in p["faltantes"]
    r = estimar(srv, pid)
    assert r.status_code == 409 and r.json()["reason"] == "faltan_precondiciones" and r.json()["faltantes"] == ["urs_faltante"]
    r = pedir(srv, "adm_a", "POST", rf(pid, "trabajos"), json={"modo": "nuevo", "confirmo_maximo_usd": 1.0})
    assert r.status_code == 409 and r.json()["reason"] == "faltan_precondiciones"
    assert huella_de_gasto(srv, pid) == antes and n_trabajos(srv, pid) == 0


def test_gamp_3_frena_antes_de_gastar(srv):
    pid = listo(srv)
    sql_w(srv, "UPDATE projects SET gamp_category = 'GAMP 3' WHERE id = ?", (pid,))
    antes = huella_de_gasto(srv, pid)
    r = estimar(srv, pid)
    assert r.status_code == 409 and r.json()["reason"] == "faltan_precondiciones" and r.json()["faltantes"] == ["frs_no_aplica_gamp"]
    d = estado(srv, pid)["FRS"]
    assert d["aplica"] == {"valor": "no", "motivo": "categoria"} and d["listo"] is False
    assert huella_de_gasto(srv, pid) == antes


def test_urs_cambio_frena_con_desactualizado(srv):
    pid, tid = hasta_listo(srv)
    filas = aceptar_todo(srv, pid, tid)
    nuevo_urs = urs_doc(extra_funcionales=[])
    nuevo_urs["secciones"][0]["bloques"][0]["texto"] = "Texto editado."          # cambia el contenido y la revision del URS
    sql_w(srv, "UPDATE documents SET json_data = ?, rev = rev + 1, updated_at = ? WHERE project_id = ? AND doc_type = 'URS'",
          (json.dumps(nuevo_urs), time.time() + 5, pid))
    r = guardar(srv, pid, tid, len(filas))
    assert r.status_code == 409 and r.json()["reason"] == "desactualizado" and r.json()["documentos"] == ["URS"], r.text
    assert estado(srv, pid)["FRS"]["desactualizado"] == ["URS"]
    assert sql(srv, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'FRS'", (pid,))[0]["n"] == 0


def test_urs_fuera_de_alcance_nunca_llega_al_proveedor(srv):
    pid, tid = hasta_listo(srv)
    pr = propuesta(srv, pid, tid)
    texto = json.dumps(pr, ensure_ascii=False)
    assert "URS-004" not in texto
    from agentes import redactor_frs_modelo as mod, redactor_frs_tandas as tn
    from _frs_helper import paquete_frs
    paquete = paquete_frs()
    for t in tn.particionar(paquete):
        assert "URS-004" not in mod.mensaje_usuario(t, paquete)


def test_frs_existente_409(srv):
    pid = listo(srv)
    sembrar_documento(srv, pid, "FRS", {"docType": "FRS", "secciones": []})
    antes = huella_de_gasto(srv, pid)
    p = pedir(srv, "adm_a", "GET", rf(pid, "precondiciones")).json()
    assert p["listo"] is False and p["faltantes"] == ["frs_existente"]
    for ruta, cuerpo in (("estimar", {"modo": "nuevo"}), ("trabajos", {"modo": "nuevo", "confirmo_maximo_usd": 1.0})):
        r = pedir(srv, "adm_a", "POST", rf(pid, ruta), json=cuerpo)
        assert r.status_code == 409 and r.json()["reason"] == "faltan_precondiciones" and r.json()["faltantes"] == ["frs_existente"], r.text
    assert huella_de_gasto(srv, pid) == antes


def test_proyecto_cerrado_y_frs_firmado_bloquean_sin_gastar(srv):
    pid, tid = hasta_listo(srv)
    antes = huella_de_gasto(srv, pid)
    sql_w(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    est = estado(srv, pid)
    assert est["FRS"]["bloqueo"] == "proyecto_cerrado" and est["FRS"]["listo"] is False
    for metodo, ruta, cuerpo in (("GET", "precondiciones", None), ("POST", "estimar", {"modo": "nuevo"}),
                                 ("POST", "trabajos", {"modo": "nuevo", "confirmo_maximo_usd": 1.0}),
                                 ("POST", f"trabajos/{tid}/reanudar", {"confirmo_maximo_usd": 1.0})):
        r = pedir(srv, "adm_a", metodo, rf(pid, ruta), **({} if cuerpo is None else {"json": cuerpo}))
        assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", (ruta, r.status_code, r.text)
    assert huella_de_gasto(srv, pid) == antes
    # un FRS aprobado bloquea solo al FRS: el URS sigue ofreciendose en otro proyecto
    pid2 = listo(srv)
    sembrar_documento(srv, pid2, "FRS", {"docType": "FRS", "secciones": []})
    sql_w(srv, "UPDATE documents SET status = 'approved' WHERE project_id = ? AND doc_type = 'FRS'", (pid2,))
    antes2 = huella_de_gasto(srv, pid2)
    est2 = estado(srv, pid2)
    assert est2["FRS"]["bloqueo"] == "documento_firmado" and est2["URS"]["bloqueo"] is None
    for metodo, ruta, cuerpo in (("GET", "precondiciones", None), ("POST", "estimar", {"modo": "nuevo"}),
                                 ("POST", "trabajos", {"modo": "nuevo", "confirmo_maximo_usd": 1.0})):
        r = pedir(srv, "adm_a", metodo, rf(pid2, ruta), **({} if cuerpo is None else {"json": cuerpo}))
        assert r.status_code == 409 and r.json()["reason"] == "documento_firmado", (ruta, r.status_code, r.text)
    assert huella_de_gasto(srv, pid2) == antes2


def test_guardar_dos_veces_409_ya_guardado(srv):
    pid, tid = hasta_listo(srv)
    filas = aceptar_todo(srv, pid, tid)
    assert guardar(srv, pid, tid, len(filas)).status_code == 200
    r = guardar(srv, pid, tid, len(filas))
    assert r.status_code == 409 and r.json()["reason"] == "ya_guardado", r.text
    assert sql(srv, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'FRS'", (pid,))[0]["n"] == 1


def test_guardar_sin_decidir_algo_frena(srv):
    pid, tid = hasta_listo(srv)
    filas = propuesta(srv, pid, tid)["filas"]
    assert decidir(srv, pid, tid, [f["id"] for f in filas[1:]]).status_code == 200
    r = guardar(srv, pid, tid, len(filas))
    assert r.status_code == 409 and r.json()["reason"] == "faltan_confirmaciones" and r.json()["sin_decidir"] == 1, r.text
    assert sql(srv, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'FRS'", (pid,))[0]["n"] == 0


def test_descartar_un_item_cambia_los_ids_y_la_cobertura(srv):
    pid, tid = hasta_listo(srv)
    filas = propuesta(srv, pid, tid)["filas"]
    uno = next(f for f in filas if f["campos"]["urs_origen"] == ["URS-003"])
    assert decidir(srv, pid, tid, [uno["id"]], "descartar").status_code == 200
    assert decidir(srv, pid, tid, [f["id"] for f in filas if f["id"] != uno["id"]]).status_code == 200
    assert [u["id"] for u in propuesta(srv, pid, tid)["cobertura"]["urs_sin_frs"]] == ["URS-003"]
    r = guardar(srv, pid, tid, len(filas) - 1)               # el descartado no cuenta en lo que se guarda
    assert r.status_code == 200, r.text
    assert sorted(r.json()["ids"]) == ["FRS-001", "FRS-002", "FRS-003", "FRS-004", "FRS-IF-001"]


def test_el_frs_guardado_pasa_el_freno_del_motor_y_lo_lee_el_motor(srv):
    pid, tid = hasta_listo(srv)
    filas = aceptar_todo(srv, pid, tid)
    assert guardar(srv, pid, tid, len(filas)).status_code == 200
    pack = pedir(srv, "adm_a", "GET", f"/api/projects/{pid}/coherence-pack?for=RA").json()
    assert not pack.get("blockingIssues") and not pack.get("sequenceGaps")
    assert pack["idInventory"]["FRS"]["nextId"] == "FRS-006" and pack["idInventory"]["FRS-IF"]["nextId"] == "FRS-IF-002"


def test_sin_texto_libre_en_auditoria(srv):
    pid, tid = hasta_listo(srv)
    filas = aceptar_todo(srv, pid, tid)
    guardar(srv, pid, tid, len(filas))
    ev = [e for e in auditoria(srv, pid) if e["action"].startswith("redactor_frs_")]
    assert {e["action"] for e in ev} >= {"redactor_frs_inicio", "redactor_frs_revision", "redactor_frs_guardar"}
    texto = " ".join(e["detail"] for e in ev)
    for tabu in ("código único", "bloqueo de la cuenta", "auditoría durante", "Tiempo de respuesta", "sistema de planta"):
        assert tabu not in texto
    assert "FRS-001" in texto or "FRS-IF-001" in texto


def test_permisos_frs(srv):
    from _permisos_helper import dar_acceso, sembrar_usuario
    pid, tid = hasta_listo(srv)
    sembrar_usuario(srv.db_path, "cli_a", "client")
    dar_acceso(srv.db_path, "cli_a", pid)
    dar_acceso(srv.db_path, "ana_a", pid)
    escrituras = ((rf(pid, "estimar"), {"modo": "nuevo"}), (rf(pid, "trabajos"), {"modo": "nuevo", "confirmo_maximo_usd": 1.0}),
                  (rf(pid, f"trabajos/{tid}/revision"), {"ids": ["a" * 32], "decision": "aceptar"}),
                  (rf(pid, f"trabajos/{tid}/guardar"), {"confirmo_total": 1}))
    lecturas = (rf(pid, "precondiciones"), rf(pid, f"trabajos/{tid}"), rf(pid, f"trabajos/{tid}/propuesta"))
    esperado_escritura = {"aud_a": 403, "ana_a": 403, "sa": 403, "cli_a": 401, "adm_b": 404}
    esperado_lectura = {"aud_a": 403, "ana_a": 200, "sa": 200, "cli_a": 401, "adm_b": 404}
    for u, codigo in esperado_escritura.items():
        assert [pedir(srv, u, "POST", r, json=c).status_code for r, c in escrituras] == [codigo] * 4, u
    for u, codigo in esperado_lectura.items():
        assert [pedir(srv, u, "GET", r).status_code for r in lecturas] == [codigo] * 3, u
    assert n_trabajos(srv, pid) == 1
    assert sql(srv, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'FRS'", (pid,))[0]["n"] == 0


def test_tipo_no_coincide_con_el_trabajo(srv):
    pid, tid = hasta_listo(srv)
    r = pedir(srv, "adm_a", "GET", rf(pid, f"trabajos/{tid}", tipo="URS"))
    assert r.status_code in (404, 409)
    assert pedir(srv, "adm_a", "GET", rf(pid, f"trabajos/{tid}")).json()["trabajo"]["tipo"] == "FRS"


def test_frs_apagado_por_lista(srv_lista):
    pid = listo(srv_lista)
    for metodo, ruta, cuerpo in (("GET", "precondiciones", None), ("POST", "estimar", {"modo": "nuevo"}),
                                 ("POST", "trabajos", {"modo": "nuevo", "confirmo_maximo_usd": 1.0})):
        r = pedir(srv_lista, "adm_a", metodo, rf(pid, ruta), **({"json": cuerpo} if cuerpo else {}))
        assert r.status_code == 503 and r.json()["reason"] == "redactor_no_habilitado", ruta
    assert n_trabajos(srv_lista, pid) == 0
    est = estado(srv_lista, pid)
    assert est["URS"]["habilitado"] is True and est["FRS"]["habilitado"] is False


def test_cupo_y_tope_son_compartidos(srv_cupo):
    """El cupo de tandas del dia es por usuario y de todos los redactores: dos tandas ya gastadas en un proyecto agotan el FRS (4 tandas)."""
    pid = listo(srv_cupo)
    r = estimar(srv_cupo, pid)
    assert r.status_code == 200
    c = ses(srv_cupo, "adm_a").post(srv_cupo.base + rf(pid, "trabajos"), json={"modo": "nuevo", "confirmo_maximo_usd": r.json()["maximo_usd"]},
                                    timeout=60)
    assert c.status_code == 429 and c.json()["reason"] == "tope_generaciones", c.text
    assert n_trabajos(srv_cupo, pid) == 0


def test_el_tope_de_gasto_del_proyecto_frena_antes_de_gastar(srv_tope):
    """El tope en dolares del proyecto es de todos los lectores y redactores: con un saldo que no alcanza no se crea ni reserva nada."""
    pid = listo(srv_tope)
    antes = huella_de_gasto(srv_tope, pid)
    e = estimar(srv_tope, pid)
    assert e.status_code == 200 and e.json()["alcanza"] is False and e.json()["tope_usd"] == 0.001
    c = pedir(srv_tope, "adm_a", "POST", rf(pid, "trabajos"), json={"modo": "nuevo", "confirmo_maximo_usd": e.json()["maximo_usd"]})
    assert c.status_code == 409 and c.json()["reason"] == "saldo_insuficiente", c.text
    assert huella_de_gasto(srv_tope, pid) == antes and n_trabajos(srv_tope, pid) == 0


def test_un_urs_en_alcance_sin_dato_frena_con_su_id_y_sin_gastar(srv):
    pid = listo(srv, urs=False)
    doc = urs_doc()
    doc["secciones"][1]["filas"][4][4] = {"text": "???"}               # la criticidad de URS-003 no se lee
    sembrar_documento(srv, pid, "URS", doc)
    antes = huella_de_gasto(srv, pid)
    p = pedir(srv, "adm_a", "GET", rf(pid, "precondiciones")).json()
    assert p["listo"] is False and p["faltantes"] == ["urs_sin_dato"] and p["detalle"] == {"urs_sin_dato": {"ids": ["URS-003"], "otros": 0}}
    r = estimar(srv, pid)
    assert r.status_code == 409 and r.json()["faltantes"] == ["urs_sin_dato"] and r.json()["detalle"]["urs_sin_dato"]["ids"] == ["URS-003"]
    assert "bloquear la cuenta" not in r.text
    est = estado(srv, pid)["FRS"]
    assert est["listo"] is False and est["detalle"]["urs_sin_dato"]["ids"] == ["URS-003"]
    assert huella_de_gasto(srv, pid) == antes and n_trabajos(srv, pid) == 0


def test_la_persona_corrige_el_protocolo_y_la_metrica_y_llega_al_documento(srv):
    pid, tid = hasta_listo(srv)
    filas = propuesta(srv, pid, tid)["filas"]
    iface = next(f for f in filas if f["clase"] == "interfaz")
    desemp = next(f for f in filas if f["clase"] == "desempeno")
    ok = [f["id"] for f in filas if f["id"] not in (iface["id"], desemp["id"])]
    assert decidir(srv, pid, tid, ok).status_code == 200
    antes = propuesta(srv, pid, tid)["filas"]
    # lo que no esta en una fuente, lo que no corresponde a la clase y lo que no es del perfil se rechaza sin tocar nada
    for cuerpo, campo in (({"protocolo": "REST"}, "campos"), ({"rotulo": "Otro"}, "campos"), ({"nombre": "x"}, "campos"), ({"protocolo": "21 CFR Part 11"}, "campos")):
        r = decidir(srv, pid, tid, [iface["id"]], "editar", texto=iface["texto"], campos=cuerpo)
        assert r.status_code == 400 and r.json()["campo"] == campo, (cuerpo, r.text)
    r = decidir(srv, pid, tid, [iface["id"]], "aceptar", campos={"protocolo": ""})
    assert r.status_code == 400 and r.json()["campo"] == "campos"                          # solo la edicion lleva datos corregidos
    r = decidir(srv, pid, tid, [f["id"] for f in filas[:2]], "editar", texto=iface["texto"], campos={"protocolo": ""})
    assert r.status_code == 400 and r.json()["campo"] == "ids"                              # se edita un requisito por vez
    assert propuesta(srv, pid, tid)["filas"] == antes
    r = decidir(srv, pid, tid, [iface["id"]], "editar", texto=iface["texto"], campos={"protocolo": "baja"})   # palabra de URS-002
    assert r.status_code == 200, r.text
    r = decidir(srv, pid, tid, [desemp["id"]], "editar", texto=desemp["texto"], campos={"rotulo": "Tiempo de consulta"})
    assert r.status_code == 200, r.text
    nuevas = {f["id"]: f for f in propuesta(srv, pid, tid)["filas"]}
    assert nuevas[iface["id"]]["campos"]["protocolo"] == "baja" and nuevas[desemp["id"]]["campos"]["rotulo"] == "Tiempo de consulta"
    g = guardar(srv, pid, tid, len(filas))
    assert g.status_code == 200, g.text
    doc = json.loads(sql(srv, "SELECT json_data FROM documents WHERE project_id = ? AND doc_type = 'FRS'", (pid,))[0]["json_data"])
    tabla = {x.get("titulo"): x for x in doc["secciones"]}
    assert tabla["REQUERIMIENTOS DE INTERFAZ"]["filas"][0][3]["text"] == "baja"
    assert tabla["REQUERIMIENTOS DE PERFORMANCE"]["filas"][0][0] == "Tiempo de consulta"
    assert all("Tiempo de consulta" not in x["detail"] and "protocolo" not in x["detail"] for x in auditoria(srv, pid))      # solo ids y conteos


def test_volver_a_pendiente_deshace_lo_corregido(srv):
    pid, tid = hasta_listo(srv)
    iface = next(f for f in propuesta(srv, pid, tid)["filas"] if f["clase"] == "interfaz")
    assert decidir(srv, pid, tid, [iface["id"]], "editar", texto=iface["texto"], campos={"protocolo": "baja"}).status_code == 200
    assert next(f for f in propuesta(srv, pid, tid)["filas"] if f["id"] == iface["id"])["campos"]["protocolo"] == "baja"
    assert decidir(srv, pid, tid, [iface["id"]], "pendiente").status_code == 200
    f = next(f for f in propuesta(srv, pid, tid)["filas"] if f["id"] == iface["id"])
    assert f["campos"]["protocolo"] == "" and f["estado"] == "propuesto" and f["texto"] == f["texto_original"]


def _guion_con_omision(repesca_cubre: bool):
    """El guion de siempre, pero la tanda T02 vuelve vacia (el modelo se olvida de URS-003); despues vienen las salidas de la repesca."""
    g = guion_frs()
    g[1] = {"requisitos": [], "sin_funcion": []}
    if repesca_cubre:
        g.append({"requisitos": _salida_t02(), "sin_funcion": []})
    else:
        g += [{"requisitos": [], "sin_funcion": []}, {"requisitos": [], "sin_funcion": []}]        # las dos rondas vuelven vacias
    return g


def _salida_t02():
    import copy
    from _frs_helper import salidas_por_tanda
    reqs = copy.deepcopy(salidas_por_tanda()["T02"])
    for r in reqs:
        for o in r["origenes"]:
            o["ref"] = {"d1:i3": "{DOC}:aaaa000000000003"}.get(o["ref"], o["ref"])
    return reqs


@pytest.fixture(scope="module")
def srv_omision():
    yield from _fixture(_guion_con_omision(True))


@pytest.fixture(scope="module")
def srv_omision_persistente():
    yield from _fixture(_guion_con_omision(False))


def test_un_urs_omitido_se_repesca_una_vez_y_llega_al_documento(srv_omision):
    pid = listo(srv_omision)
    tid = crear(srv_omision, pid)
    t = esperar(srv_omision, pid, tid)
    assert t["estado"] == "listo", (t["error"], t["maximo_usd"], t["gastado_usd"], t["estimado_usd"])
    assert [x["tanda"] for x in t["progreso"]][-1] == "R01"
    assert t["tandas_total"] == 5 and t["tandas_hechas"] == 5
    pr = propuesta(srv_omision, pid, tid)
    assert pr["cobertura"]["urs_sin_frs"] == [] and pr["cobertura"]["total_sin_frs"] == 0
    filas = aceptar_todo(srv_omision, pid, tid)
    r = guardar(srv_omision, pid, tid, len(filas))
    assert r.status_code == 200, r.text
    contenido = json.loads(sql(srv_omision, "SELECT json_data FROM documents WHERE project_id = ? AND doc_type = 'FRS'", (pid,))[0]["json_data"])
    texto = json.dumps(contenido, ensure_ascii=False)
    assert "Pendiente: " not in texto and "URS-003" in texto


def test_si_las_dos_rondas_de_repesca_no_lo_cubren_queda_declarado_y_no_hay_tercera(srv_omision_persistente):
    s = srv_omision_persistente
    pid = listo(s)
    tid = crear(s, pid)
    t = esperar(s, pid, tid)
    assert t["estado"] == "listo", (t["error"], t["maximo_usd"], t["gastado_usd"], t["estimado_usd"])
    assert [x["tanda"] for x in t["progreso"]][-2:] == ["R01", "R02"] and t["tandas_total"] == 6
    pr = propuesta(s, pid, tid)
    assert [u["id"] for u in pr["cobertura"]["urs_sin_frs"]] == ["URS-003"]


@pytest.fixture(scope="module")
def srv_omision_obligatorio():
    g = guion_frs()
    g[2] = {"requisitos": [], "sin_funcion": []}                                   # la tanda T03 se olvida de URS-NF-001 (obligatorio y critico)
    yield from _fixture(g + [{"requisitos": [], "sin_funcion": []}, {"requisitos": [], "sin_funcion": []}])


def test_un_obligatorio_sin_frs_frena_al_guardar_y_se_puede_guardar_igual(srv_omision_obligatorio):
    s = srv_omision_obligatorio
    pid, tid = hasta_listo(s)
    filas = aceptar_todo(s, pid, tid)
    r = guardar(s, pid, tid, len(filas))
    assert r.status_code == 422, r.text
    d = r.json()
    assert d["hallazgos"] == [{"codigo": "urs_obligatorio_sin_frs", "donde": "URS-NF-001"}] and d["salteable"] is True
    assert sql(s, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'FRS'", (pid,))[0]["n"] == 0
    r = pedir(s, "adm_a", "POST", rf(pid, f"trabajos/{tid}/guardar"),
              json={"confirmo_total": len(filas), "autoverificacion_aceptada": d["hallazgos"]})
    assert r.status_code == 200, r.text
    assert r.json()["total_autoverificacion_aceptada"] == 1
    asiento = [e for e in auditoria(s, pid) if e["action"] == "redactor_frs_autoverificacion_aceptada"]
    assert len(asiento) == 1 and "urs_obligatorio_sin_frs x1" in asiento[0]["detail"]


def test_frs_quitado_se_puede_volver_a_redactar_sin_tocar_el_trabajo_guardado(srv):
    pid, tid = hasta_listo(srv)
    # sin guardar, las mismas fuentes siguen reutilizando lo ya redactado (no se paga dos veces)
    assert estimar(srv, pid).json()["existente"]["listo"] == tid
    r = pedir(srv, "adm_a", "POST", rf(pid, "trabajos"), json={"modo": "nuevo", "confirmo_maximo_usd": 1.0})
    assert r.status_code == 200 and r.json()["reutilizado"] is True and r.json()["trabajo"]["id"] == tid
    filas = aceptar_todo(srv, pid, tid)
    assert guardar(srv, pid, tid, len(filas)).status_code == 200
    r = estimar(srv, pid)          # con el documento presente no se vuelve a redactar
    assert r.status_code == 409 and r.json()["faltantes"] == ["frs_existente"], r.text

    def foto():
        return (sql(srv, "SELECT * FROM redactor_trabajos WHERE id = ?", (tid,)),
                sql(srv, "SELECT * FROM redactor_reservas WHERE trabajo_id = ? ORDER BY id", (tid,)),
                sql(srv, "SELECT * FROM redactor_items WHERE trabajo_id = ? ORDER BY id", (tid,)))
    antes = [[dict(f) for f in x] for x in foto()]
    r = pedir(srv, "adm_a", "DELETE", f"/api/projects/{pid}/documents/FRS")
    assert r.status_code == 200, r.text

    e = estimar(srv, pid)
    assert e.status_code == 200, e.text
    assert e.json()["existente"] == {"en_marcha": None, "continuable": None, "listo": None}
    nuevo_tid = crear(srv, pid)
    assert nuevo_tid != tid
    assert esperar(srv, pid, nuevo_tid)["estado"] == "listo"
    assert estimar(srv, pid).json()["existente"]["listo"] == nuevo_tid          # el nuevo, sin guardar, si se reutiliza
    filas = aceptar_todo(srv, pid, nuevo_tid)
    r = guardar(srv, pid, nuevo_tid, len(filas))
    assert r.status_code == 200 and r.json()["documento"]["creado"] is True, r.text
    assert [[dict(f) for f in x] for x in foto()] == antes and antes[1]          # el trabajo viejo y su gasto, intactos


# ── URS sin funcion del sistema: el destino lo propone el modelo y lo confirma la persona ─────

@pytest.fixture(scope="module")
def srv_destino():
    g = guion_frs()
    g[1] = {"requisitos": [], "sin_funcion": [{"urs": "URS-003", "destino": "proveedor"}]}
    yield from _fixture(g)


def test_el_destino_se_confirma_o_se_cambia_y_llega_al_documento(srv_destino):
    s = srv_destino
    pid, tid = hasta_listo(s)
    t = pedir(s, "adm_a", "GET", rf(pid, f"trabajos/{tid}")).json()["trabajo"]
    assert t["tandas_total"] == 4                                     # con destino no hay repesca
    pr = propuesta(s, pid, tid)
    fila = next(f for f in pr["filas"] if f["clase"] == "sin_funcion")
    assert fila["campos"]["destino"] == "proveedor" and fila["confirmado"] == {}
    assert pr["pendientes"]["sin_destino"] == 1 and pr["cobertura"]["total_con_destino"] == 1 and pr["cobertura"]["total_sin_frs"] == 0
    assert decidir(s, pid, tid, [fila["id"]]).status_code == 400      # aceptar sin confirmar el destino no vale
    assert decidir(s, pid, tid, [fila["id"]], confirmar={"destino": "otro"}).status_code == 400
    assert decidir(s, pid, tid, [fila["id"]], "editar", texto="otro texto suficientemente largo",
                   confirmar={"destino": "proveedor"}).status_code == 400
    otras = [f["id"] for f in pr["filas"] if f["id"] != fila["id"]]
    assert decidir(s, pid, tid, otras).status_code == 200
    r = decidir(s, pid, tid, [fila["id"]], confirmar={"destino": "infraestructura"})
    assert r.status_code == 200 and r.json()["pendientes"]["sin_destino"] == 0, r.text
    r = guardar(s, pid, tid, len(pr["filas"]))
    assert r.status_code == 200, r.text
    doc = sql(s, "SELECT json_data FROM documents WHERE project_id = ? AND doc_type = 'FRS'", (pid,))[0]["json_data"]
    assert "Infraestructura (se evalúa en el IRA)" in json.dumps(json.loads(doc), ensure_ascii=False) and "Pendiente: " not in doc


def test_descartar_la_fila_de_destino_deja_el_urs_sin_frs(srv_destino):
    s = srv_destino
    pid, tid = hasta_listo(s)
    fila = next(f for f in propuesta(s, pid, tid)["filas"] if f["clase"] == "sin_funcion")
    assert decidir(s, pid, tid, [fila["id"]], "descartar").status_code == 200
    cob = propuesta(s, pid, tid)["cobertura"]
    assert [u["id"] for u in cob["urs_sin_frs"]] == ["URS-003"] and cob["total_con_destino"] == 0
