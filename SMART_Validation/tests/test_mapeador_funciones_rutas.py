"""Funcion <-> proceso en las rutas de Mapi (E2 / T16 a T19) contra server.py real (proceso aparte, base descartable, proveedor
SIMULADO). Datos inventados."""
import json
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_lector_rutas import pedir, sql
from test_mapeador_rutas import BASE, CANARIO, RESP, _fix, auditoria, nuevo, op, post, turno  # noqa: F401
from test_mapeador_procesos_rutas import editar_lista, lista, postp, w  # noqa: F401

FUNCIONES = [{"id": "F-01", "nombre": "Alta de muestra", "pagina": 12}, {"id": "F-02", "nombre": "Emisión de informe", "pagina": 30},
             {"id": "F-03", "nombre": f"Revisión <b>{CANARIO}</b>", "pagina": 41}]


def _con_funciones(guion):
    """Servidor con funciones simuladas; `s.funciones(lista)` reescribe el archivo (el servidor lo lee en cada pedido)."""
    d = tempfile.mkdtemp(prefix="sv_mapi_fun_")
    ruta = Path(d) / "funciones.json"
    ruta.write_text(json.dumps(FUNCIONES), encoding="utf-8")
    gen = _fix(guion, MAPEADOR_FUNCIONES_SIMULADAS=str(ruta))
    s = next(gen)
    s.funciones = lambda l: ruta.write_text(json.dumps(l), encoding="utf-8")
    s.funciones(FUNCIONES)
    yield s
    try:
        next(gen)
    except StopIteration:
        pass
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def srvf():
    yield from _con_funciones([RESP])


# El modelo propone vincular F-01 y F-02 al paso nuevo.
RESP_FUN = dict(RESP, operaciones=[o for o in RESP["operaciones"] if o["op"] == "agregar_paso"] + [
    op(op="vincular_funcion", paso="n1", funcion_id="F-01"), op(op="vincular_funcion", paso="n1", funcion_id="F-02")])


@pytest.fixture(scope="module")
def srvg():
    yield from _con_funciones([RESP_FUN])


def armar(s, n=2):
    """Proyecto con n procesos activos (PR1..PRn), sin mapas. Devuelve (pid, version de la lista)."""
    s.funciones(FUNCIONES)
    return armar_sin_reset(s, n)


def armar_sin_reset(s, n=2):
    pid = nuevo(s)
    r = editar_lista(s, pid, 0, *[{"op": "agregar", "nombre": f"Proceso numero {i}"} for i in range(1, n + 1)])
    assert r.status_code == 200, r.text
    return pid, r.json()["version"]


def ed(s, pid, version, *ops, usuario="adm_a"):
    return editar_lista(s, pid, version, *ops, usuario=usuario)


def asignaciones(s, pid):
    return [(f["proceso"], f["funcion_id"], f["origen"], f["confirmado_por"], f["quitada_en"] is not None)
            for f in sql(s, "SELECT * FROM mapeador_proceso_funciones WHERE project_id = ? ORDER BY proceso, funcion_id", (pid,))]


def con_paso_y_funcion(s, pid, codigo, fid, rev=0):
    r = postp(s, pid, codigo, "editar", {"rev": rev, "operaciones": [{"op": "agregar_paso", "valor": "Paso uno"},
                                                                     {"op": "vincular_funcion", "paso": "P1", "funcion_id": fid}]})
    assert r.status_code == 200, r.text
    return r.json()


# ── T16 ────────────────────────────────────────────────────────────────────────────────────────────────────
def test_asignar_la_misma_funcion_a_dos_procesos_quitar_y_reasignar(srvf):
    pid, v = armar(srvf)
    r = ed(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"}, {"op": "asignar_funcion", "codigo": "PR2", "funcion_id": "F-01"})
    assert r.status_code == 200 and r.json()["version"] == v + 1, r.text
    assert asignaciones(srvf, pid) == [("PR1", "F-01", "persona", None, False), ("PR2", "F-01", "persona", None, False)]
    r = ed(srvf, pid, v + 1, {"op": "quitar_funcion", "codigo": "PR1", "funcion_id": "F-01"})
    assert r.status_code == 200
    assert asignaciones(srvf, pid)[0][4] is True and asignaciones(srvf, pid)[1][4] is False
    r = ed(srvf, pid, v + 2, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"})
    assert r.status_code == 200 and asignaciones(srvf, pid)[0] == ("PR1", "F-01", "persona", None, False)
    r = ed(srvf, pid, v + 3, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"})          # ya activa: idempotente
    assert r.status_code == 200 and len(asignaciones(srvf, pid)) == 2


def test_quitar_con_paso_vigente_es_422_pero_un_paso_retirado_no_bloquea(srvf):
    pid, v = armar(srvf, 1)
    j = con_paso_y_funcion(srvf, pid, "PR1", "F-01")
    ed(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"})
    r = ed(srvf, pid, v + 1, {"op": "quitar_funcion", "codigo": "PR1", "funcion_id": "F-01"})
    assert r.status_code == 422 and r.json()["reason"] == "funcion_en_uso_en_paso"
    assert asignaciones(srvf, pid)[0][4] is False
    # el paso se quita (queda retirado: ya no esta en el mapa) y la funcion deja de bloquear
    q = postp(srvf, pid, "PR1", "editar", {"rev": j["rev"], "operaciones": [{"op": "agregar_paso", "valor": "Otro"}, {"op": "quitar_paso", "paso": "P1"}]})
    assert q.status_code == 200, q.text
    r = ed(srvf, pid, v + 1, {"op": "quitar_funcion", "codigo": "PR1", "funcion_id": "F-01"})
    assert r.status_code == 200, r.text


def test_funcion_desconocida_o_mal_formada_es_422(srvf):
    pid, v = armar(srvf, 1)
    for fid in ("F-99", "x y", "", "a" * 41, None, 5):
        r = ed(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": fid})
        assert r.status_code == 422 and r.json()["reason"] in ("funcion_inexistente", "operacion_invalida"), (fid, r.text)
    assert asignaciones(srvf, pid) == [] and lista(srvf, pid).json()["version"] == v


def test_editar_un_paso_con_funcion_no_asignada_la_asigna_y_lo_informa(srvf):
    pid, v = armar(srvf, 1)
    j = con_paso_y_funcion(srvf, pid, "PR1", "F-02")
    assert j["funciones_asignadas_automaticamente"] == ["F-02"]
    assert asignaciones(srvf, pid) == [("PR1", "F-02", "paso", None, False)]
    r = postp(srvf, pid, "PR1", "editar", {"rev": j["rev"], "operaciones": [{"op": "modificar_paso", "paso": "P1", "campo": "quien", "valor": "Calidad"}]})
    assert r.status_code == 200 and r.json()["funciones_asignadas_automaticamente"] == []        # ya estaba


def test_confirmar_funciones_fija_usuario_y_fecha_y_audita_solo_codigos(srvf):
    pid, v = armar(srvf, 2)
    ed(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"}, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-03"})
    r = ed(srvf, pid, v + 1, {"op": "confirmar_funciones", "codigo": "PR1"})
    assert r.status_code == 200, r.text
    filas = sql(srvf, "SELECT confirmado_por, confirmado_en FROM mapeador_proceso_funciones WHERE project_id = ?", (pid,))
    assert {f["confirmado_por"] for f in filas} == {"adm_a"} and all(f["confirmado_en"] for f in filas)
    det = json.dumps([a["detail"] for a in auditoria(srvf, pid) if a["action"] == "mapeador_procesos"])
    assert "asignar_funcion PR1" in det and "confirmar_funciones PR1" in det and CANARIO not in det and "F-01" not in det


def test_cerrado_archivado_y_fuera_de_alcance_bloquean(srvf):
    pid, v = armar(srvf, 3)
    ed(srvf, pid, v, {"op": "archivar", "codigo": "PR2"}, {"op": "fuera_alcance", "codigo": "PR3"})
    for codigo, razon in (("PR2", "proceso_archivado"), ("PR3", "proceso_fuera_alcance"), ("PR9", "proceso_inexistente")):
        for o in ({"op": "asignar_funcion", "codigo": codigo, "funcion_id": "F-01"}, {"op": "confirmar_funciones", "codigo": codigo}):
            r = ed(srvf, pid, v + 1, o)
            assert r.json()["reason"] == razon and r.status_code in (404, 409), (o, r.text)
    assert asignaciones(srvf, pid) == []
    w(srvf, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    r = ed(srvf, pid, v + 1, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"})
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado" and asignaciones(srvf, pid) == []


def test_limite_de_funciones_por_proceso(srvf):
    pid, v = armar(srvf, 1)
    srvf.funciones([{"id": f"G-{i:03d}", "nombre": "n", "pagina": 1} for i in range(205)])
    for i in range(0, 200, 50):
        r = ed(srvf, pid, v, *[{"op": "asignar_funcion", "codigo": "PR1", "funcion_id": f"G-{k:03d}"} for k in range(i, i + 50)][:50])
        assert r.status_code == 200, r.text
        v = r.json()["version"]
    r = ed(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "G-200"})
    assert r.status_code == 422 and r.json()["reason"] == "limite_funciones"


def test_dos_pedidos_con_la_misma_version_no_pierden_ninguna_asignacion(srvf):
    pid, v = armar(srvf, 2)
    a = ed(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"})
    b = ed(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR2", "funcion_id": "F-02"})
    assert a.status_code == 200 and b.status_code == 409 and b.json()["reason"] == "conflicto_lista"
    assert len(asignaciones(srvf, pid)) == 1                                  # la perdedora no escribio nada
    b = ed(srvf, pid, b.json()["version"], {"op": "asignar_funcion", "codigo": "PR2", "funcion_id": "F-02"})
    assert b.status_code == 200 and len(asignaciones(srvf, pid)) == 2


# ── T17: avisos y funciones en GET procesos ─────────────────────────────────────────────────────────────────
def avisos(s, pid):
    return {a["codigo"]: a for a in lista(s, pid).json()["avisos"]}


def test_funcion_sin_proceso_aparece_y_desaparece_al_asignar(srvf):
    pid, v = armar(srvf)
    j = lista(srvf, pid).json()
    assert avisos(srvf, pid)["funcion_sin_proceso"]["ids"] == ["F-01", "F-02", "F-03"]
    assert [(f["id"], f["pagina"], f["procesos"]) for f in j["funciones"]] == [("F-01", 12, []), ("F-02", 30, []), ("F-03", 41, [])]
    ed(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"}, {"op": "asignar_funcion", "codigo": "PR2", "funcion_id": "F-02"},
       {"op": "asignar_funcion", "codigo": "PR2", "funcion_id": "F-03"})
    j = lista(srvf, pid).json()
    assert "funcion_sin_proceso" not in avisos(srvf, pid)
    assert {f["id"]: f["procesos"] for f in j["funciones"]} == {"F-01": ["PR1"], "F-02": ["PR2"], "F-03": ["PR2"]}
    assert [(p["codigo"], p["funciones"], p["funciones_confirmadas"]) for p in j["procesos"]] == [("PR1", ["F-01"], False), ("PR2", ["F-02", "F-03"], False)]
    srvf.funciones(FUNCIONES + [{"id": "F-04", "nombre": "Nueva", "pagina": 50}])                  # se suma una funcion en uso
    assert avisos(srvf, pid)["funcion_sin_proceso"]["ids"] == ["F-04"]


def test_proceso_sin_funciones_no_bloquea(srvf):
    pid, v = armar(srvf)
    ed(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"})
    assert avisos(srvf, pid)["proceso_sin_funciones"]["procesos"] == ["PR2"]
    r = postp(srvf, pid, "PR2", "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "Se mapea igual"}]})
    assert r.status_code == 200


def test_proceso_sin_funciones_no_avisa_si_no_hay_funciones_en_uso(srvf):
    pid, v = armar(srvf)
    srvf.funciones([])
    assert "proceso_sin_funciones" not in avisos(srvf, pid) and "funcion_sin_proceso" not in avisos(srvf, pid)


def test_huerfana_se_calcula_sin_borrar(srvf):
    pid, v = armar(srvf)
    ed(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"}, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-02"})
    srvf.funciones([f for f in FUNCIONES if f["id"] != "F-01"])                      # F-01 sale del manual
    a = avisos(srvf, pid)
    assert a["funcion_huerfana"]["ids"] == ["F-01"] and a["funcion_huerfana"]["procesos"] == ["PR1"]
    assert len(asignaciones(srvf, pid)) == 2                                             # la fila sigue
    assert lista(srvf, pid).json()["procesos"][0]["funciones"] == ["F-01", "F-02"]


def test_funcion_en_paso_confirmado_cuenta_como_confirmada(srvf):
    pid, v = armar(srvf, 1)
    j = con_paso_y_funcion(srvf, pid, "PR1", "F-01")
    assert lista(srvf, pid).json()["procesos"][0]["funciones_confirmadas"] is False
    m = postp(srvf, pid, "PR1", "editar", {"rev": j["rev"], "operaciones": [
        {"op": "modificar_paso", "paso": "P1", "campo": "quien", "valor": "Calidad"}, {"op": "modificar_paso", "paso": "P1", "campo": "donde", "valor": "LIMS"},
        {"op": "modificar_paso", "paso": "P1", "campo": "dato", "valor": "Muestra", "accion_dato": "crea"}]})
    assert m.status_code == 200, m.text
    c = postp(srvf, pid, "PR1", "confirmar", {"rev": m.json()["rev"], "paso": "P1", "accion": "campos"})
    c = postp(srvf, pid, "PR1", "confirmar", {"rev": c.json()["rev"], "paso": "P1", "accion": "paso"})
    assert c.status_code == 200, c.text
    j = lista(srvf, pid).json()
    assert j["procesos"][0]["funciones_confirmadas"] is True
    assert {f["id"]: f["confirmada_en"] for f in j["funciones"]}["F-01"] == {"PR1": True}
    assert {f["id"]: f["confirmada_en"] for f in j["funciones"]}["F-02"] == {}
    # una asignada sin paso queda sin confirmar hasta que alguien confirme
    ed(srvf, pid, j["version"], {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-02"})
    assert lista(srvf, pid).json()["procesos"][0]["funciones_confirmadas"] is False
    v2 = lista(srvf, pid).json()["version"]
    ed(srvf, pid, v2, {"op": "confirmar_funciones", "codigo": "PR1"})
    assert lista(srvf, pid).json()["procesos"][0]["funciones_confirmadas"] is True


def test_archivar_un_proceso_deja_sus_funciones_sin_proceso(srvf):
    pid, v = armar(srvf)
    ed(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"}, {"op": "asignar_funcion", "codigo": "PR2", "funcion_id": "F-01"},
       {"op": "asignar_funcion", "codigo": "PR2", "funcion_id": "F-02"})
    assert avisos(srvf, pid)["funcion_sin_proceso"]["ids"] == ["F-03"]
    ed(srvf, pid, v + 1, {"op": "archivar", "codigo": "PR2"})
    a = avisos(srvf, pid)
    assert a["funcion_sin_proceso"]["ids"] == ["F-02", "F-03"] and "funcion_huerfana" not in a


def test_los_avisos_traen_solo_codigos_e_ids(srvf):
    pid, v = armar(srvf)
    ed(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-03"})
    for a in lista(srvf, pid).json()["avisos"]:
        assert CANARIO not in json.dumps(a) and "Revisión" not in json.dumps(a), a


# ── T18: el turno conversa solo con las funciones del proceso cuando hay varios ──────────────────────────────
def turno_pr(s, pid, codigo, rev=0):
    import uuid
    return pedir(s, "adm_a", "POST", BASE.format(p=pid) + f"/procesos/{codigo}/turno",
                 json={"rev": rev, "turno_id": uuid.uuid4().hex, "texto": "Recibimos la muestra"})


def ids_vinculados(r):
    return sorted(f["id"] for p in r.json()["mapa"]["pasos"] for f in p["funciones"])


def test_con_dos_procesos_el_modelo_ve_solo_las_asignadas(srvg):
    pid, v = armar(srvg)
    ed(srvg, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"}, {"op": "asignar_funcion", "codigo": "PR2", "funcion_id": "F-02"})
    r = turno_pr(srvg, pid, "PR1")
    assert r.status_code == 200, r.text
    assert ids_vinculados(r) == ["F-01"] and r.json()["descartadas"] == {"funcion_desconocida": 1}      # F-02 no es de PR1: el modelo no la ofrece


def test_con_un_proceso_ve_todas(srvg):
    pid, v = armar(srvg, 1)
    r = turno_pr(srvg, pid, "PR1")
    assert r.status_code == 200 and ids_vinculados(r) == ["F-01", "F-02"] and not r.json()["descartadas"]
    # tambien por la ruta vieja (un solo proceso activo)
    pid2, _ = armar(srvg, 1)
    r = turno(srvg, pid2, 0)
    assert r.status_code == 200 and ids_vinculados(r) == ["F-01", "F-02"]


def test_proceso_sin_asignadas_conversa_sin_funciones_y_el_estado_lo_dice(srvg):
    pid, v = armar(srvg)
    e = pedir(srvg, "adm_a", "GET", BASE.format(p=pid) + "/procesos/PR1/estado").json()
    assert e["funciones_asignadas"] == 0 and e["funciones_conocidas"] == 3
    r = turno_pr(srvg, pid, "PR1")
    assert r.status_code == 200 and ids_vinculados(r) == [] and r.json()["descartadas"] == {"funcion_desconocida": 2}
    ed(srvg, pid, v, {"op": "asignar_funcion", "codigo": "PR2", "funcion_id": "F-03"})
    assert pedir(srvg, "adm_a", "GET", BASE.format(p=pid) + "/procesos/PR2/estado").json()["funciones_asignadas"] == 1


def test_con_un_proceso_asignadas_es_lo_real_y_para_turno_son_todas(srvg):
    pid, v = armar(srvg, 1)
    e = pedir(srvg, "adm_a", "GET", BASE.format(p=pid) + "/procesos/PR1/estado").json()
    assert e["funciones_asignadas"] == 0 and e["funciones_para_turno"] == 3 and e["funciones_conocidas"] == 3
    ed(srvg, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"})
    e = pedir(srvg, "adm_a", "GET", BASE.format(p=pid) + "/procesos/PR1/estado").json()
    assert e["funciones_asignadas"] == 1 and e["funciones_para_turno"] == 3


def test_editar_a_mano_si_puede_vincular_cualquiera_y_asigna(srvg):
    pid, v = armar(srvg)
    r = postp(srvg, pid, "PR1", "editar", {"rev": 0, "operaciones": [{"op": "agregar_paso", "valor": "Paso"},
                                                                     {"op": "vincular_funcion", "paso": "P1", "funcion_id": "F-02"}]})
    assert r.status_code == 200 and r.json()["funciones_asignadas_automaticamente"] == ["F-02"] and r.json()["mapa"]["pasos"][0]["funciones"][0]["id"] == "F-02"


def test_la_estimacion_refleja_el_mensaje_restringido(srvg):
    srvg.funciones([{"id": f"H-{i:03d}", "nombre": "Funcion con un nombre bastante largo para pesar " * 2, "pagina": i} for i in range(60)])
    try:
        uno, _ = armar_sin_reset(srvg, 1)
        todas = pedir(srvg, "adm_a", "GET", BASE.format(p=uno) + "/procesos/PR1/estado").json()["estimado_usd"]
        dos, v = armar_sin_reset(srvg, 2)
        ed(srvg, dos, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "H-001"})
        e = pedir(srvg, "adm_a", "GET", BASE.format(p=dos) + "/procesos/PR1/estado").json()
        assert e["funciones_asignadas"] == 1 and e["funciones_conocidas"] == 60 and e["estimado_usd"] < todas
    finally:
        srvg.funciones(FUNCIONES)


# ── T19: contrato del proyecto (mapa-proceso/2) ──────────────────────────────────────────────────────────────
def contrato(s, pid, ruta="/contrato"):
    return pedir(s, "adm_a", "GET", BASE.format(p=pid) + "/procesos" + ruta)


def test_contrato_del_proyecto_por_http_y_el_1_no_cambia(srvf):
    pid, v = armar(srvf, 3)
    ed(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"}, {"op": "asignar_funcion", "codigo": "PR2", "funcion_id": "F-02"},
       {"op": "fuera_alcance", "codigo": "PR3"})
    j = con_paso_y_funcion(srvf, pid, "PR1", "F-01")
    c = contrato(srvf, pid).json()["contrato"]
    assert c["formato"] == "mapa-proceso/2" and [p["codigo"] for p in c["procesos"]] == ["PR1", "PR2"] and c["procesos_fuera_de_alcance"] == ["PR3"]
    assert c["funciones_sin_proceso"] == [{"id": "F-03", "nombre": f"Revisión <b>{CANARIO}</b>", "pagina": 41}]
    assert c["procesos"][0]["rev"] == j["rev"] and c["procesos"][0]["funciones"] == ["F-01"]
    # el contrato /1 de cada proceso es el mismo que da la ruta por proceso
    uno = pedir(srvf, "adm_a", "GET", rp_(pid, "PR1", "/contrato")).json()["contrato"]
    assert uno["formato"] == "mapa-proceso/1" and c["procesos"][0]["contrato"]["pasos"] == uno["pasos"] and c["procesos"][0]["contrato"]["rev"] == uno["rev"]
    csv = contrato(srvf, pid, "/contrato.csv")
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    assert "filename=\"mapa-proyecto-contrato.csv\"" in csv.headers.get("content-disposition", "") and csv.text.lstrip("\ufeff").startswith("formato,proceso_codigo,proceso_nombre")


def rp_(pid, codigo, ruta):
    return BASE.format(p=pid) + f"/procesos/{codigo}{ruta}"


def test_el_contrato_del_proyecto_no_escribe_y_pide_el_interruptor(srvf):
    pid, v = armar(srvf, 2)
    from test_mapeador_rutas import _huella
    antes = _huella(srvf, pid)
    assert contrato(srvf, pid).status_code == 200 and _huella(srvf, pid) == antes
    assert asignaciones(srvf, pid) == []


# ── la fuente de funciones caida y un mapa ilegible no se callan ─────────────────────────────────────────────
def test_funciones_sin_lectura_se_informa_en_la_lista_y_en_el_mapa(srvf):
    pid, v = armar(srvf, 2)
    try:
        srvf.funciones({"falla": True})
        j = lista(srvf, pid).json()
        assert j["funciones_sin_lectura"] is True and j["funciones"] == [] and not any(a["codigo"].startswith("funcion") for a in j["avisos"])
        e = pedir(srvf, "adm_a", "GET", BASE.format(p=pid) + "/procesos/PR1/estado").json()
        assert e["funciones_sin_lectura"] is True and e["funciones_conocidas"] == 0
    finally:
        srvf.funciones(FUNCIONES)
    assert lista(srvf, pid).json()["funciones_sin_lectura"] is False
    assert pedir(srvf, "adm_a", "GET", BASE.format(p=pid) + "/procesos/PR1/estado").json()["funciones_sin_lectura"] is False


def test_contrato_con_un_mapa_ilegible_no_es_500_y_dice_cual(srvf):
    from test_mapeador_procesos_rutas import sembrar_rev
    pid, v = armar(srvf, 2)
    con_paso_y_funcion(srvf, pid, "PR1", "F-01")
    sembrar_rev(srvf, pid, 50, "PR2", mapa="no es json {")
    r = contrato(srvf, pid)
    assert r.status_code == 200, r.text
    c = r.json()["contrato"]
    assert c["procesos_ilegibles"] == ["PR2"] and [p["codigo"] for p in c["procesos"]] == ["PR1"]
    csv = contrato(srvf, pid, "/contrato.csv")
    assert csv.status_code == 200 and "# No se pudo leer el mapa de: PR2" in csv.text
    assert [p for p in lista(srvf, pid).json()["procesos"] if p["codigo"] == "PR2"][0]["mapa_ilegible"] is True
