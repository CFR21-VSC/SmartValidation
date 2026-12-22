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


CONFIRMA_POR_CLASE = {"funcion": "criticidad", "proceso": "criticidad_proceso", "brecha": "severidad"}


def aceptar_todo(s, pid, tid, criticidad="CRITICO", proceso="Alta", severidad="mayor"):
    """Acepta todo: la criticidad de cada funcion y de cada proceso y la severidad de cada brecha las fija la persona."""
    filas = propuesta(s, pid, tid)["filas"]
    valores = {"funcion": criticidad, "proceso": proceso, "brecha": severidad}
    sueltos = [f["id"] for f in filas if f["clase"] not in valores]
    assert decidir(s, pid, tid, sueltos).status_code == 200
    for clase, valor in valores.items():
        r = decidir(s, pid, tid, [f["id"] for f in filas if f["clase"] == clase], confirmar={CONFIRMA_POR_CLASE[clase]: valor})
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
    assert {f["clase"] for f in pr["filas"]} == {"alcance_incluido", "alcance_excluido", "proceso", "funcion", "brecha", "estrategia",
                                                  "conclusion"}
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
    est = next(x for x in contenido["secciones"] if x["titulo"] == "ESTRATEGIA DE VALIDACIÓN")["bloques"][0]["bullets"]
    assert est[0] == "Verificar en la calificación la función: Registro de muestras." and len(est) == 3
    assert next(x for x in contenido["secciones"] if x["titulo"] == "CONCLUSIÓN")["parrafos"][1].startswith("Las fuentes relevadas describen")
    assert next(x for x in contenido["secciones"] if x["titulo"] == "PROCESOS GxP IMPACTADOS")["filas"][0][2] == "Alta"
    assert next(x for x in contenido["secciones"] if x["tipo"] == "tarjeta-gap")["severidad"] == "mayor"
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
    ids = {c: [x["id"] for x in filas if x["clase"] == c] for c in ("funcion", "proceso", "brecha")}
    assert decidir(srv, pid, tid, [f["id"] for f in filas if f["clase"] not in ids]).status_code == 200
    r = guardar(srv, pid, tid, len(filas))
    assert r.status_code == 409 and r.json()["reason"] == "faltan_confirmaciones"
    j = r.json()
    assert j["sin_doc_S"] == j["sin_doc_P"] == j["sin_doc_D"] == 1 and j["sin_criticidad"] == 2 and j["sin_doc_juicio_ppq"] == 1
    assert j["sin_doc_juicio_ds"] == 1 and j["sin_doc_ctx_proceso"] == 1
    assert j["sin_criticidad_proceso"] == 1 and j["sin_severidad"] == 1 and j["sin_decidir"] == 4
    # confirmar el campo de OTRA clase no alcanza: el servidor exige el propio de cada una
    ajeno = {"funcion": ("severidad", "mayor"), "proceso": ("criticidad", "CRITICO"), "brecha": ("criticidad_proceso", "Alta")}
    for clase, (campo, valor) in ajeno.items():
        r = decidir(srv, pid, tid, ids[clase], confirmar={campo: valor})
        assert r.status_code == 400 and r.json().get("campo") == "confirmacion", (clase, r.text)
    j = guardar(srv, pid, tid, len(filas)).json()
    assert j["sin_criticidad"] == 2 and j["sin_criticidad_proceso"] == 1 and j["sin_severidad"] == 1 and j["sin_decidir"] == 4
    # decidir una funcion, un proceso o una brecha sin su valor confirmado no se acepta
    for clase, campo, valor in (("funcion", "criticidad", "CRITICO"), ("proceso", "criticidad_proceso", "Media"), ("brecha", "severidad", "menor")):
        assert decidir(srv, pid, tid, ids[clase]).status_code == 400, clase
        assert decidir(srv, pid, tid, ids[clase], confirmar={campo: "inventada"}).status_code == 400, clase
        assert decidir(srv, pid, tid, ids[clase], confirmar={campo: valor}).status_code == 200, clase
    r = guardar(srv, pid, tid, len(filas))
    j = r.json()
    assert j["sin_criticidad"] == j["sin_criticidad_proceso"] == j["sin_severidad"] == 0 and j["sin_doc_S"] == 1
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
    assert p["listo"] is False and p["faltantes"] == ["hlra_existente"] and "hlra_existente" not in p["avisos"]
    assert p["documento"]["existe"] is True
    for ruta, cuerpo in (("estimar", {"modo": "nuevo"}), ("trabajos", {"modo": "nuevo", "confirmo_maximo_usd": 1.0})):
        r = pedir(srv, "adm_a", "POST", rh(pid, ruta), json=cuerpo)
        assert r.status_code == 409 and r.json()["reason"] == "faltan_precondiciones" and r.json()["faltantes"] == ["hlra_existente"], r.text
    est = pedir(srv, "adm_a", "GET", f"/api/projects/{pid}/redactor/estado").json()["documentos"]
    assert next(d for d in est if d["tipo"] == "HLRA")["listo"] is False
    assert n_trabajos(srv, pid) == 0


def test_hlra_ambiguo_tambien_frena_antes_de_gastar(srv):
    """Dos HLRA en el proyecto: no se elige uno; el redactor no estima ni crea ningun trabajo."""
    from _permisos_helper import _con, _insertar
    pid = listo(srv)
    sembrar_documento(srv, pid, "HLRA", {"docType": "HLRA", "secciones": []})
    con = _con(srv.db_path)
    try:
        _insertar(con, "documents", {"id": f"{pid}_HLRA2", "project_id": pid, "doc_type": "HLRA", "code": "HLRA-002", "title": "HLRA", "version": 1,
                                     "rev": 1, "status": "draft", "created_by": "seed", "created_at": 1.0, "updated_at": 1.0,
                                     "json_data": json.dumps({"docType": "HLRA", "secciones": []})})
        con.commit()
    finally:
        con.close()
    p = pedir(srv, "adm_a", "GET", rh(pid, "precondiciones")).json()
    assert p["listo"] is False and p["documento"]["ambiguo"] is True and p["documento"]["existe"] is True
    r = pedir(srv, "adm_a", "POST", rh(pid, "estimar"), json={"modo": "nuevo"})
    assert r.status_code == 409 and r.json()["reason"] == "faltan_precondiciones" and r.json()["faltantes"] == ["hlra_existente"], r.text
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
    """Valores exactos por rol. Todo lo que cambia o gasta pide usar_ia + editar_ficha y guardar ademas escribir_documentos: solo el
    administrador del proyecto tiene las tres. El analista tiene ver_ficha y nada mas; el superadministrador tiene editar_ficha pero no
    usar_ia (la mitad del par); un cliente con acceso no tiene sesion de Alfa (401: el rol ya no se asigna) y quien no es del proyecto no lo ve."""
    from _permisos_helper import dar_acceso, sembrar_usuario
    pid, tid = hasta_listo(srv)
    sembrar_usuario(srv.db_path, "cli_a", "client")
    dar_acceso(srv.db_path, "cli_a", pid)
    dar_acceso(srv.db_path, "ana_a", pid)
    escrituras = ((rh(pid, "estimar"), {"modo": "nuevo"}), (rh(pid, "trabajos"), {"modo": "nuevo", "confirmo_maximo_usd": 1.0}),
                  (rh(pid, f"trabajos/{tid}/revision"), {"ids": ["a" * 32], "decision": "aceptar"}),
                  (rh(pid, f"trabajos/{tid}/confirmaciones"), {"valores": {"S": 3}}), (rh(pid, f"trabajos/{tid}/guardar"), {"confirmo_total": 1}))
    lecturas = (rh(pid, "precondiciones"), rh(pid, f"trabajos/{tid}"), rh(pid, f"trabajos/{tid}/propuesta"))
    esperado_escritura = {"aud_a": 403, "ana_a": 403, "sa": 403, "cli_a": 401, "adm_b": 404}
    esperado_lectura = {"aud_a": 403, "ana_a": 200, "sa": 200, "cli_a": 401, "adm_b": 404}
    for u, codigo in esperado_escritura.items():
        assert [pedir(srv, u, "POST", r, json=c).status_code for r, c in escrituras] == [codigo] * 5, u
    for u, codigo in esperado_lectura.items():
        assert [pedir(srv, u, "GET", r).status_code for r in lecturas] == [codigo] * 3, u
    assert n_trabajos(srv, pid) == 1                     # el del arranque: ninguno de estos pedidos creo, gasto ni guardo nada
    assert sql(srv, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'HLRA'", (pid,))[0]["n"] == 0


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


def test_el_texto_del_aviso_del_vp_pide_revisar_y_no_afirma():
    from agentes import redactor_perfil_hlra as ph
    texto = ph.AVISOS_CRUZADOS_TEXTO["vp_desactualizado"]
    assert set(ph.AVISOS_CRUZADOS_TEXTO) == {"vp_desactualizado"} and "revisá si el vp sigue vigente" in texto.lower()
    assert "desactualizado" not in texto.lower()


def test_los_campos_de_item_publicos_exigen_severidad_y_criticidad_de_proceso():
    from agentes import redactor_perfil_hlra as ph
    publicos = {c.nombre: c.publico() for c in ph.PERFIL.campos_item}
    assert publicos["criticidad"]["clases"] == ["funcion"] and publicos["criticidad"]["opciones"] == ["CRITICO", "ALTO", "MEDIO"]
    assert publicos["criticidad_proceso"]["clases"] == ["proceso"] and publicos["criticidad_proceso"]["opciones"] == ["Alta", "Media", "Baja"]
    assert publicos["severidad"]["clases"] == ["brecha"] and publicos["severidad"]["opciones"] == ["menor", "mayor", "critico", "info"]


def test_la_pantalla_recibe_el_largo_de_cada_clase_del_servidor(srv):
    """M2: el rango de largo del texto editable sale del perfil y viaja en precondiciones y en la propuesta; el servidor rechaza lo que no cumple."""
    from agentes import redactor_hlra_modelo as mh
    pid, tid = hasta_listo(srv)
    pre = pedir(srv, "adm_a", "GET", rh(pid, "precondiciones")).json()["largos"]
    pro = propuesta(srv, pid, tid)["largos"]
    esperado = {c: list(r) for c, r in mh.LARGO_POR_CLASE.items()}
    assert pre == pro == esperado
    assert pre["funcion"] == [5, 120] and pre["proceso"] == [5, 120] and pre["conclusion"] == [60, 600] and pre["brecha"] == [20, 300]
    filas = propuesta(srv, pid, tid)["filas"]
    fun = next(f for f in filas if f["clase"] == "funcion")
    largo = "Registrar cada muestra recibida con su codigo unico en el sistema " * 3          # 200 caracteres: pasa en una brecha, no en una funcion
    r = decidir(srv, pid, tid, [fun["id"]], "editar", texto=largo, confirmar={"criticidad": "CRITICO"})
    assert r.status_code == 400 and r.json()["reason"] == "largo", r.text
    from agentes import redactor_perfil_urs as pu
    assert pu.PERFIL.largos == {"funcional": (20, 300), "no_funcional": (20, 300), "punto_abierto": (35, 300)}


def test_gamp_3_informa_todos_los_pendientes_del_documento(srv):
    """Con GAMP 3 el guardado sin confirmar nada cuenta S, P, D, los cinco factores de contexto y el juicio de PPQ (no el de DS)."""
    pid = listo(srv, categoria="GAMP 3")
    tid = crear(srv, pid)
    assert esperar(srv, pid, tid)["estado"] == "listo"
    filas = propuesta(srv, pid, tid)["filas"]
    j = guardar(srv, pid, tid, len(filas)).json()
    assert j["reason"] == "faltan_confirmaciones"
    docs = {k for k in j if k.startswith("sin_doc_")}
    assert docs == {"sin_doc_S", "sin_doc_P", "sin_doc_D", "sin_doc_ctx_proceso", "sin_doc_ctx_dato", "sin_doc_ctx_impacto",
                    "sin_doc_ctx_proveedor", "sin_doc_ctx_servicio", "sin_doc_juicio_ppq"}, sorted(docs)
    assert all(j[k] == 1 for k in docs)
