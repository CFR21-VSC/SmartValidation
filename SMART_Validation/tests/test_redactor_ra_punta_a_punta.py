"""Punta a punta del redactor del RA por HTTP con el proveedor SIMULADO (AGENTES_GUION): HLRA, URS y FRS guardados -> estimar -> trabajo ->
revision -> confirmar S/P/D (y la mitigacion) -> guardar -> el RA queda guardado, con ids continuos, RI/RR coherentes y el motor de coherencia
sin avisos de requisito sin riesgo. Sin red ni clave real. Datos inventados (LIMS Prueba, roles genericos)."""
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_lector_rutas import auditoria, pedir, sql  # noqa: E402
from test_redactor_ra_rutas import (CONSOLIDACION_SIN_NADA, _riesgo, aceptar_todo, coherencia_sin_nada, confirmacion, crear, decidir, doc_ra, esperar, estimar, guardar,  # noqa: E402
                                    huella_de_gasto, listo, n_trabajos, propuesta, rr, sin_residuales)
from test_redactor_urs_rutas import _fixture  # noqa: E402

PELIGRO_1 = "Una muestra se registra con un codigo repetido y se confunde con otra del mismo lote"
PELIGRO_2 = "Una muestra se da de baja sin motivo y nadie avisa al sistema de planta"
PELIGRO_3 = "Una cuenta queda sin bloquear tras varios intentos fallidos y permite el acceso indebido"
MITIGACION = "Revision de cada baja por el responsable del laboratorio antes de confirmarla"
CONTROL = "El sistema registra cada muestra con su codigo unico"


def guion_completo():
    r1 = _riesgo(["URS-001"], PELIGRO_1, S=4, P=3, D=3)
    r1.update(control=CONTROL, origenes=[{"tipo": "frs", "ref": "FRS-001"}], Dres=2, respaldo_residual="control")        # repite el requisito trazado: no baja nada
    r2 = _riesgo(["URS-002"], PELIGRO_2, S=3, P=2, D=3)
    r2.update(mitigacion=MITIGACION, Dres=2, respaldo_residual="mitigacion")
    return [{"riesgos": [r1, r2], "exclusiones": []},
            {"riesgos": [_riesgo(["URS-003"], PELIGRO_3, S=4)], "exclusiones": []},
            {"riesgos": [], "exclusiones": [{"urs": ["URS-NF-001"], "motivo": "La conservacion del registro no tiene un modo de falla funcional propio"}]},
            {"riesgos": [_riesgo(["URS-NF-002"], "Una consulta tarda demasiado y el analista trabaja con datos desactualizados")], "exclusiones": []},
            CONSOLIDACION_SIN_NADA, coherencia_sin_nada(4)]


@pytest.fixture(scope="module")
def srv():
    yield from _fixture(guion_completo())


def con_hlra(s, **kw):
    pid = listo(s, **kw)         # el escenario ya trae el HLRA guardado (sembrar_frs)
    assert sql(s, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'HLRA'", (pid,))[0]["n"] == 1
    return pid


def hasta_listo(s, **kw):
    pid = con_hlra(s, **kw)
    tid = crear(s, pid)
    t = esperar(s, pid, tid)
    assert t["estado"] == "listo", (t["error"], t["maximo_usd"], t["gastado_usd"], t["estimado_usd"])
    return pid, tid


def confirmar_todo(s, pid, tid, S_por_urs=None, aceptar_mitigacion=True):
    filas = propuesta(s, pid, tid)["filas"]
    for f in filas:
        extra = {}
        if f["clase"] == "riesgo":
            u = f["campos"]["urs"][0]
            cambios = {"S": S_por_urs[u]} if S_por_urs and u in S_por_urs else {}
            if f["campos"]["mitigacion"] and aceptar_mitigacion:
                cambios["mitigacion"] = "aceptada"
            extra["confirmar"] = confirmacion(f, **cambios)
        assert decidir(s, pid, tid, [f["id"]], **extra).status_code == 200
    return filas


def filas_fmea(s, pid):
    sec = next(x for x in doc_ra(s, pid)["secciones"] if x.get("tipo") == "tabla-fmea")
    return [f for f in sec["filas"] if isinstance(f, dict) and f.get("id")]


def test_trabajo_completo_simulado(srv):
    pid = con_hlra(srv)
    e = estimar(srv, pid)
    assert e.status_code == 200 and e.json()["tandas"] == 4
    tid = crear(srv, pid)
    t = esperar(srv, pid, tid)
    assert t["estado"] == "listo", json.dumps(t, ensure_ascii=False)[:3000]
    filas = confirmar_todo(srv, pid, tid, S_por_urs={"URS-003": 5})
    for f in propuesta(srv, pid, tid)["filas"]:
        if f["clase"] == "riesgo":
            c = f["confirmado"]
            assert f["calculado"]["RI"] == c["S"] * c["P"] * c["D"]          # el indice inicial lo calcula el servidor con lo confirmado
    r = guardar(srv, pid, tid, len(filas))
    assert r.status_code == 200, r.text
    assert sorted(r.json()["ids"].values() if isinstance(r.json()["ids"], dict) else r.json()["ids"]) == ["RA-001", "RA-002", "RA-003", "RA-004"]
    fmea = filas_fmea(srv, pid)
    assert [f["id"] for f in fmea] == ["RA-001", "RA-002", "RA-003", "RA-004"]
    por_urs = {f["urs"]: f for f in fmea}
    for f in fmea:
        assert f["RR"] == f["S"] * f["Pres"] * f["Dres"] and f["Pres"] <= f["P"] and f["Dres"] <= f["D"] and f["RR"] >= f["S"]
    assert (por_urs["URS-001"]["Pres"], por_urs["URS-001"]["Dres"]) == (3, 3) and por_urs["URS-001"]["control"] == ""     # control circular: se retira, residual = inicial
    assert por_urs["URS-002"]["Dres"] == 2 and MITIGACION in json.dumps(por_urs["URS-002"], ensure_ascii=False)   # mitigacion aceptada
    assert por_urs["URS-003"]["S"] == 5 and por_urs["URS-003"]["RR"] == 5 * por_urs["URS-003"]["P"] * por_urs["URS-003"]["D"]    # sin control ni mitigacion: no baja
    pack = pedir(srv, "adm_a", "GET", f"/api/projects/{pid}/coherence-pack?for=IRA").json()
    assert pack["coverage"]["ursWithoutRa"] == [] and "sin riesgo" not in json.dumps(pack, ensure_ascii=False), pack      # cubiertos y excluido
    assert not pack.get("blockingIssues") and not pack.get("sequenceGaps")


URS_ALARMAS = "notificar cada alarma de temperatura de la camara de muestras"


def _urs_con_alarmas():
    from _ra_helper import urs_doc
    urs = urs_doc()
    urs["secciones"][1]["filas"][4][2] = URS_ALARMAS
    return urs


def test_piso_alarmas_frena_y_la_correccion_sube_a_4(srv):
    pid, tid = hasta_listo(srv, urs_contenido=_urs_con_alarmas())
    filas = confirmar_todo(srv, pid, tid, S_por_urs={"URS-003": 2})
    r = guardar(srv, pid, tid, len(filas))
    assert r.status_code == 422 and r.json()["reason"] == "autoverificacion", r.text
    piso = [h for h in r.json()["hallazgos"] if h["codigo"] == "severidad_bajo_piso"]
    assert piso and r.json()["salteable"] is True
    assert sql(srv, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'RA'", (pid,))[0]["n"] == 0
    r = guardar(srv, pid, tid, len(filas), corregir=[{"codigo": h["codigo"], "donde": h["donde"]} for h in piso])
    assert r.status_code == 200, r.text
    assert next(f for f in filas_fmea(srv, pid) if f["urs"] == "URS-003")["S"] == 4


def test_guardar_igual_deja_la_decision_una_sola_vez(srv):
    pid, tid = hasta_listo(srv, urs_contenido=_urs_con_alarmas())
    filas = confirmar_todo(srv, pid, tid, S_por_urs={"URS-003": 2})
    hall = [h for h in guardar(srv, pid, tid, len(filas)).json()["hallazgos"] if h["codigo"] == "severidad_bajo_piso"]
    r = guardar(srv, pid, tid, len(filas), autoverificacion_aceptada=[{"codigo": h["codigo"], "donde": h["donde"]} for h in hall])
    assert r.status_code == 200, r.text
    assert next(f for f in filas_fmea(srv, pid) if f["urs"] == "URS-003")["S"] == 2          # se guarda lo que la persona dejo
    assert len([e for e in auditoria(srv, pid) if e["action"] == "redactor_ra_autoverificacion_aceptada"]) == 1
    assert guardar(srv, pid, tid, len(filas)).status_code == 409                          # ya guardado: no se vuelve a asentar
    assert len([e for e in auditoria(srv, pid) if e["action"] == "redactor_ra_autoverificacion_aceptada"]) == 1


def test_gamp4_sin_frs_frena_sin_gastar(srv):
    pid = listo(srv, frs=False)
    antes = huella_de_gasto(srv, pid)
    r = estimar(srv, pid)
    assert r.status_code == 409 and r.json()["faltantes"] == ["frs_faltante_gamp"], r.text
    c = pedir(srv, "adm_a", "POST", rr(pid, "trabajos"), json={"modo": "nuevo", "confirmo_maximo_usd": 1.0})
    assert c.status_code == 409 and c.json()["reason"] == "faltan_precondiciones"
    assert huella_de_gasto(srv, pid) == antes and n_trabajos(srv, pid) == 0


def guion_control_sin_origen():
    g = guion_completo()
    g[0]["riesgos"][0]["origenes"] = []                  # el modelo afirma un control que no cita ninguna fuente
    return g


@pytest.fixture(scope="module")
def srv_sin_origen():
    yield from _fixture(guion_control_sin_origen())


def test_control_sin_ninguna_fuente_no_baja_el_residual(srv_sin_origen):
    s = srv_sin_origen
    pid = con_hlra(s)
    tid = crear(s, pid)
    assert esperar(s, pid, tid)["estado"] == "listo"
    fila = next(f for f in propuesta(s, pid, tid)["filas"] if f["clase"] == "riesgo" and f["campos"]["urs"] == ["URS-001"])
    assert fila["campos"]["control"] == "" and fila["origenes"] == []                      # el control sin fuente no se escribe como existente
    assert fila["calculado"]["respaldo"] == "ninguno" and fila["calculado"]["RR"] == fila["calculado"]["RI"]
    assert fila["campos"]["recorte"]["motivo"] == "sin_control"            # la propuesta ya salio en el inicial, y lo dice
    filas = confirmar_todo(s, pid, tid, aceptar_mitigacion=False)          # la persona confirma lo propuesto
    r = guardar(s, pid, tid, len(filas))
    assert r.status_code == 422, r.text                                    # sin control ni mitigacion no baja, y se dice
    hall = sin_residuales(r.json()["hallazgos"])
    assert [h["codigo"] for h in hall] == ["residual_sin_control"]            # solo la baja que dependia de la mitigacion rechazada
    assert guardar(s, pid, tid, len(filas), corregir=[{"codigo": h["codigo"], "donde": h["donde"]} for h in hall]).status_code == 200
    f1 = next(f for f in filas_fmea(s, pid) if f["urs"] == "URS-001")
    assert f1["control"] == "" and f1["RR"] == f1["S"] * f1["P"] * f1["D"]


def test_si_la_fuente_del_control_cambia_antes_de_guardar_no_se_guarda(srv):
    pid, tid = hasta_listo(srv)
    filas = confirmar_todo(srv, pid, tid)
    con = sqlite3.connect(srv.db_path)
    fila = con.execute("SELECT json_data FROM documents WHERE project_id = ? AND doc_type = 'FRS'", (pid,)).fetchone()
    nuevo = json.loads(fila[0])
    nuevo["secciones"][0]["filas"] = [f for f in nuevo["secciones"][0]["filas"] if not (isinstance(f, list) and f[0]["text"] == "FRS-001")]
    con.execute("UPDATE documents SET json_data = ? WHERE project_id = ? AND doc_type = 'FRS'", (json.dumps(nuevo), pid))
    con.commit()
    con.close()
    r = guardar(srv, pid, tid, len(filas))
    assert r.status_code == 409 and r.json()["reason"] == "fuentes_cambiaron", r.text      # falla cerrado: nada se guarda con fuentes viejas
    assert sql(srv, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'RA'", (pid,))[0]["n"] == 0


# ── consolidacion del documento entero ───────────────────────────────────

def guion_consolida():
    g = guion_completo()
    g[-2] = {**CONSOLIDACION_SIN_NADA, "exclusiones_a_revisar": [{"urs": "URS-NF-001", "motivo": "funcion_central"}],
             "duplicados": [{"filas": ["r01", "r99"]}]}
    g.insert(-1, {"_error": "limite"})        # el pedido dirigido del requisito senalado falla: la exclusion queda como estaba
    return g


@pytest.fixture(scope="module")
def srv_consolida():
    yield from _fixture(guion_consolida())


def test_la_exclusion_senalada_se_ve_en_la_revision_y_frena_hasta_guardar_igual(srv_consolida):
    s = srv_consolida
    pid, tid = hasta_listo(s)
    pr = propuesta(s, pid, tid)
    c = pr["trabajo"]["consolidacion"]
    assert c["resultado"] == "consolidado" and c["fusiones"] == [] and c["exclusiones"] == [{"urs": "URS-NF-001", "m": "funcion_central"}]
    assert "CONSOLIDA" not in [p["tanda"] for p in pr["trabajo"]["progreso"]]
    excl = next(f for f in pr["filas"] if f["clase"] == "exclusion")
    assert excl["campos"]["consolidacion"] == [{"c": "exclusion_indebida", "m": "funcion_central"}]
    filas = confirmar_todo(s, pid, tid)
    r = guardar(s, pid, tid, len(filas))
    assert r.status_code == 422 and r.json()["salteable"] is True, r.text
    assert [(h["codigo"], h["donde"]) for h in sin_residuales(r.json()["hallazgos"])] == [("exclusion_indebida", "URS-NF-001")]
    assert guardar(s, pid, tid, len(filas), autoverificacion_aceptada=[{"codigo": "exclusion_indebida", "donde": "URS-NF-001"}]).status_code == 200


def guion_sin_consolidar():
    g = guion_completo()
    g[-2] = {"_error": "limite"}        # la lectura del documento entero falla; la de coherencia se hace igual
    return g


@pytest.fixture(scope="module")
def srv_sin_consolidar():
    yield from _fixture(guion_sin_consolidar())


def test_si_la_consolidacion_falla_el_ra_queda_y_el_guardado_lo_dice(srv_sin_consolidar):
    s = srv_sin_consolidar
    pid, tid = hasta_listo(s)
    assert propuesta(s, pid, tid)["trabajo"]["consolidacion"]["resultado"] == "no_realizada"
    filas = confirmar_todo(s, pid, tid)
    r = guardar(s, pid, tid, len(filas))
    assert r.status_code == 422, r.text
    hall = [{"codigo": h["codigo"], "donde": h["donde"]} for h in sin_residuales(r.json()["hallazgos"])]
    assert hall == [{"codigo": "consolidacion_no_realizada", "donde": "0"}]
    assert guardar(s, pid, tid, len(filas), autoverificacion_aceptada=hall).status_code == 200
    assert len(filas_fmea(s, pid)) == 4


# ── lo que la consolidacion senala se rehace, y la infraestructura queda para el IRA ──────────────────────────────

PELIGRO_INFRA = "La caida del servicio en la nube del proveedor deja sin acceso a las consultas"
PELIGRO_NUEVO = "Un registro de auditoria se purga antes del plazo y no se puede reconstruir el historial"
CITA_FRS = "registra cada muestra con su código único"


def guion_rehecho():
    consulta = _riesgo(["URS-NF-002"], "Una consulta muestra datos viejos y el analista decide con ellos", S=2, P=1, D=1)
    omitidos = [{"fila": "r02", "origen": f"c{n:02d}", "cita": CITA_FRS} for n in range(1, 13)]      # solo la fuente que la trae cuenta
    return [{"riesgos": [_riesgo(["URS-001"], PELIGRO_1, S=4), _riesgo(["URS-002"], PELIGRO_2, S=3, P=2, D=3)], "exclusiones": []},
            {"riesgos": [_riesgo(["URS-003"], PELIGRO_3, S=4)], "exclusiones": []},
            {"riesgos": [], "exclusiones": [{"urs": ["URS-NF-001"], "motivo": "La conservacion del registro no tiene un modo de falla funcional propio"}]},
            {"riesgos": [consulta, _riesgo(["URS-NF-002"], PELIGRO_INFRA)], "exclusiones": []},
            {**CONSOLIDACION_SIN_NADA, "exclusiones_a_revisar": [{"urs": "URS-NF-001", "motivo": "funcion_central"}], "controles_omitidos": omitidos},
            {"riesgos": [_riesgo(["URS-NF-001"], PELIGRO_NUEVO, S=4)], "exclusiones": []},
            {"filas": [{"id": "r01", "efecto": "detecta", "misma_funcion": False, "eludible": False, "cita": CITA_FRS,
                        "impide_esta_falla": "no_aplica", "revela_esta_falla": "si"}]}, coherencia_sin_nada(5)]


@pytest.fixture(scope="module")
def srv_rehecho():
    yield from _fixture(guion_rehecho())


def test_lo_senalado_se_rehace_y_la_infraestructura_queda_para_el_ira(srv_rehecho):
    s = srv_rehecho
    pid, tid = hasta_listo(s)
    p = propuesta(s, pid, tid)
    assert p["cobertura"]["pendientes_ira"] == [{"urs": ["URS-NF-002"], "texto": PELIGRO_INFRA}]
    assert p["trabajo"]["descartados"] == {"infraestructura_al_ira": 1, "exclusion_reemplazada": 1}
    cons = p["trabajo"]["consolidacion"]
    assert [x["r"] for x in cons["exclusiones"]] == ["riesgo_redactado"] and [x["r"] for x in cons["controles"]] == ["sumado"]
    vivas = [f for f in p["filas"] if f["estado"] != "descartado"]
    assert [f["clase"] for f in vivas] == ["riesgo"] * 5
    for f in vivas:
        assert decidir(s, pid, tid, [f["id"]], confirmar=confirmacion(f)).status_code == 200
    r = guardar(s, pid, tid, 5)
    assert r.status_code == 200, r.text
    fmea = filas_fmea(s, pid)
    assert [f["id"] for f in fmea] == [f"RA-{n:03d}" for n in range(1, 6)]
    con_control = next(f for f in fmea if f["urs"] == "URS-002")
    assert CITA_FRS in con_control["control"] and "FRS-001" in con_control["control"] and (con_control["D"], con_control["Dres"]) == (3, 2)
    texto = json.dumps(doc_ra(s, pid), ensure_ascii=False)
    assert PELIGRO_INFRA not in texto and PELIGRO_NUEVO in texto and "REQUISITOS SIN RIESGO FUNCIONAL" not in texto


# ── la coherencia de cada fila con su estado final ───────────────────────────

FUNDAMENTO_NUEVO = "Afecta el registro de la muestra y nada lo revela hasta que el dato se vuelve a usar en el laboratorio"


def guion_coherencia():
    g = guion_completo()
    g[-1]["filas"][2].update(inicial_descuenta="D", fundamento=FUNDAMENTO_NUEVO)        # la tercera trae D = 2
    return g


@pytest.fixture(scope="module")
def srv_coherencia():
    yield from _fixture(guion_coherencia())


def test_la_coherencia_corrige_el_inicial_reescribe_el_fundamento_y_llega_al_documento(srv_coherencia):
    s = srv_coherencia
    pid, tid = hasta_listo(s)
    p = propuesta(s, pid, tid)
    c = p["trabajo"]["coherencia"]
    assert (c["resultado"], c["reescritos"], c["corregidos"]) == ("leida", 1, 2) and "leidas" not in c     # una por el codigo (inicial 2 sin sustento) y una por la lectura
    assert "COHERENCIA" not in [x["tanda"] for x in p["trabajo"]["progreso"]]
    fila = next(f for f in p["filas"] if f["campos"].get("coherencia"))
    assert fila["campos"]["D_propuesta"] == 3 and fila["campos"]["fundamento"] == FUNDAMENTO_NUEVO and fila["campos"]["fundamento_previo"]
    filas = confirmar_todo(s, pid, tid)
    r = guardar(s, pid, tid, len(filas))
    assert r.status_code == 200, r.text


def guion_sin_coherencia():
    g = guion_completo()
    g[-1] = {"_error": "limite"}
    return g


@pytest.fixture(scope="module")
def srv_sin_coherencia():
    yield from _fixture(guion_sin_coherencia())


def test_si_la_coherencia_falla_el_guardado_lo_dice_y_tiene_salida(srv_sin_coherencia):
    s = srv_sin_coherencia
    pid, tid = hasta_listo(s)
    assert propuesta(s, pid, tid)["trabajo"]["coherencia"]["resultado"] == "no_realizada"
    filas = confirmar_todo(s, pid, tid)
    r = guardar(s, pid, tid, len(filas))
    assert r.status_code == 422 and r.json()["salteable"] is True, r.text
    hall = [{"codigo": h["codigo"], "donde": h["donde"]} for h in sin_residuales(r.json()["hallazgos"])]
    assert hall == [{"codigo": "coherencia_no_realizada", "donde": "0"}]
    assert guardar(s, pid, tid, len(filas), autoverificacion_aceptada=hall).status_code == 200


def test_citas_al_frs_viejas_se_avisan_y_guardar_igual_queda_registrado_una_vez(srv):
    pid, tid = hasta_listo(srv)
    filas = confirmar_todo(srv, pid, tid)
    r = guardar(srv, pid, tid, len(filas))
    if r.status_code == 422:
        r = guardar(srv, pid, tid, len(filas), autoverificacion_aceptada=[{"codigo": h["codigo"], "donde": h["donde"]} for h in r.json()["hallazgos"]])
    assert r.status_code == 200, r.text
    ra = doc_ra(srv, pid)
    assert ra["frsReferencia"]["revision"] >= 1
    citas_url, pre_url = rr(pid, "citas-frs"), rr(pid, "precondiciones")
    assert "cita_frs_desactualizada" not in pedir(srv, "adm_a", "GET", pre_url).json()["avisos"]
    # el RA pasa a citar un requisito (como lo haria una edicion) que el FRS vigente no tiene
    next(x for x in ra["secciones"] if x.get("tipo") == "tabla-fmea")["filas"][1]["origen"] = "FRS-099 | URS-001"
    con = sqlite3.connect(srv.db_path)
    con.execute("UPDATE documents SET json_data = ? WHERE project_id = ? AND doc_type = 'RA'", (json.dumps(ra), pid))
    con.commit()
    con.close()
    import time
    time.sleep(6)                   # la memoria corta de las fuentes mostradas
    pre = pedir(srv, "adm_a", "GET", pre_url).json()
    assert "cita_frs_desactualizada" in pre["avisos"] and pre["detalle"]["cita_frs_desactualizada"]["ids"] == ["FRS-099"]

    assert pedir(srv, "adm_a", "POST", citas_url, json={"ids": ["FRS-001"]}).json()["reason"] == "citas_cambiaron"
    assert pedir(srv, "adm_a", "POST", citas_url, json={"ids": "FRS-099"}).status_code == 400
    r = pedir(srv, "adm_a", "POST", citas_url, json={"ids": ["FRS-099"]})
    assert r.status_code == 200 and r.json()["aceptadas"] == 1, r.text
    decididas = [x for x in doc_ra(srv, pid)["autoverificacion_aceptada"] if x["codigo"] == "cita_frs_desactualizada"]
    assert [x["donde"] for x in decididas] == ["FRS-099"]
    assert pedir(srv, "adm_a", "POST", citas_url, json={"ids": ["FRS-099"]}).status_code == 409
    assert len([e for e in auditoria(srv, pid) if e["action"] == "redactor_ra_citas_aceptadas"]) == 1
    time.sleep(6)
    assert "cita_frs_desactualizada" not in pedir(srv, "adm_a", "GET", pre_url).json()["avisos"]
