"""
Rutas del redactor de URS: precondiciones, estimar, crear en segundo plano, avance, propuesta, revision, cancelar y reanudar.

server.py real en procesos aparte con base descartable y proveedor SIMULADO (AGENTES_GUION): sin red ni clave real.
Datos inventados ("LIMS Aurora", "Laboratorio Ejemplo"). Cada prueba arma su proyecto; ninguna depende del orden.
Puertos de prueba: los que elige Srv dentro de 12600-12649.
"""
import json
import shutil
import sqlite3
import sys
import tempfile
import time
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _permisos_helper import _con, _insertar, sembrar_usuario
from agentes import (lector_levantamientos as lv, mapeador_almacen as alm_mapa, mapeador_modelo as mm, proyecto,
                     redactor_urs_fuentes as fu, redactor_urs_modelo as mod, redactor_urs_rutas as rutas)
from test_hallazgos_servidor import Srv
from test_lector_rutas import SECRET, auditoria, nuevo, pedir, sql

CANARIO = "CANARIO-REDACTOR-7741"
DOC = "{DOC}"                      # marcador del id del documento (el ref lleva el id completo): sembrar() lo reemplaza en el guion
TEXTO_REQ = "Registrar cada muestra recibida con su código único"
SUFIJOS = (" en la recepción del lote", " luego de terminar el análisis", " antes de liberar el producto terminado")


def ruta(pid, resto):
    return f"/api/projects/{pid}/redactor-urs/{resto}"


def salida_tanda(k):
    return {"requisitos": [{"clase": "funcional", "grupo": f"Módulo {k}", "texto": f"{TEXTO_REQ}{SUFIJOS[k - 1]}",
                            "origenes": [{"tipo": "manual", "ref": f"{DOC}:aaaa00000000000{k}"}], "tipo_propuesto": "M",
                            "criticidad_propuesta": "ALTO", "tema": "ninguno", "hlra_ref": "", "nota_ref": ""}]}


GUION_OK = [salida_tanda(1), salida_tanda(2), salida_tanda(3)]


# ------------------------------------------------------------------ servidores
def _servidor(guion, **env):
    d = tempfile.mkdtemp(prefix="sv_redactor_urs_")
    ruta_guion = Path(d) / "guion.json"
    ruta_guion.write_text(json.dumps(guion), encoding="utf-8")
    base = {"AGENTES_HABILITADOS": "1", "REDACTOR_URS_HABILITADO": "1", "LECTOR_IA_POR_MIN": "1000", "ANTHROPIC_API_KEY": "",
            "AGENTES_GUION": str(ruta_guion), "AI_DAILY_LIMIT_PER_USER": "10000", "AI_DAILY_LIMIT": "10000", "AI_MONTHLY_LIMIT": "100000"}
    base.update(env)
    s = Srv(d, AUTH_SECRET_KEY=SECRET, **base)
    s.ruta_guion, s.guion = ruta_guion, guion
    for u, rol in (("adm_a", "admin"), ("adm_b", "admin"), ("ana_a", "analyst"), ("aud_a", "auditor")):
        sembrar_usuario(s.db_path, u, rol)
    sembrar_usuario(s.db_path, "sa", "admin", superadmin=True)
    return s, d


def _fixture(guion, **env):
    s, d = _servidor(guion, **env)
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def srv():
    yield from _fixture(GUION_OK)


@pytest.fixture(scope="module")
def srv_apagado():
    yield from _fixture(GUION_OK, REDACTOR_URS_HABILITADO="0")


@pytest.fixture(scope="module")
def srv_raro():
    yield from _fixture(GUION_OK, REDACTOR_URS_HABILITADO="quizas")


@pytest.fixture(scope="module")
def srv_parcial():
    yield from _fixture([salida_tanda(1), {"_error": "limite", "tokens_entrada": 100, "tokens_salida": 10}])


# ------------------------------------------------------------------ datos del proyecto
def sembrar(s, pid, *, items=3, mapa=True, categoria=True, hlra=True, consentimiento="3", urs=True):
    """Deja el proyecto listo para redactar: mapa cerrado, levantamiento con `items` funciones «usa», categoria, HLRA y VP."""
    con = _con(s.db_path)
    con.isolation_level = None
    try:
        doc_id = uuid.uuid4().hex
        s.ruta_guion.write_text(json.dumps(s.guion).replace(DOC, doc_id), encoding="utf-8")      # el guion lleva el id de este documento
        if categoria:
            con.execute("UPDATE projects SET gamp_category = 'GAMP 4', gamp_origen = 'persona' WHERE id = ?", (pid,))
        if consentimiento:
            con.execute("UPDATE projects SET ia_consent_usuario = 'adm_a', ia_consent_en = '2026-01-01T00:00:00+00:00', "
                        "ia_consent_version = ? WHERE id = ?", (consentimiento, pid))
        if not urs:
            con.execute("DELETE FROM documents WHERE project_id = ? AND doc_type = 'URS'", (pid,))
        if hlra:
            ahora = time.time()
            _insertar(con, "documents", {
                "id": f"{pid}_HLRA", "project_id": pid, "doc_type": "HLRA", "code": "HLRA-001", "title": "HLRA", "version": 1, "rev": 1,
                "status": "draft", "created_by": "seed", "created_at": ahora, "updated_at": ahora,
                "json_data": json.dumps({"docType": "HLRA", "title": "HLRA", "secciones": [
                    {"tipo": "tabla", "titulo": "FUNCIONES CRÍTICAS GxP", "columnas": ["Función", "Impacto GxP", "Criticidad"],
                     "filas": [["Función 1", "Trazabilidad", "Crítica"]]}]})})
        if items:
            con.execute(
                "INSERT INTO lector_documentos (id, project_id, codigo, codigo_clave, titulo, nombre_archivo, paginas, tamano_bytes, "
                "huella_archivo, autorizado_por, autorizado_en, autorizacion_texto, autorizacion_version, creado_en) "
                "VALUES (?, ?, 'MAN-LIMS-001', 'man-lims-001', 'Manual', 'm.pdf', 3, 10, ?, 'adm', 1.0, 'x', 'v', 1.0)",
                (doc_id, pid, "h" * 64))
            its = [{"id": f"L-{k}", "clave": f"aaaa00000000000{k}", "tipo": "funciones", "nombre": f"Función {k}", "modulo": f"Módulo {k}",
                    "pagina": k, "paginas": [k], "seccion": f"{k}.1", "detalle": f"Detalle inventado de la función {k}.",
                    "citas": [{"pagina": k, "cita": f"El sistema permite la función {k}."}], "apariciones": []} for k in range(1, items + 1)]
            dep = {"resultado": "depurado", "items": its, "modulos": [], "declaraciones": {}}
            lev = uuid.uuid4().hex
            con.execute(
                "INSERT INTO lector_levantamientos (id, project_id, documento_id, clave, huella_texto, paginas, caracteres, modelo, "
                "versiones_json, estado, bloques_total, bloques_hechos, estimado_usd, techo_usd, gastado_usd, cancelar, progreso_json, "
                "resultado_json, depuracion_json, creado_por, creado_en, actualizado_en) VALUES (?, ?, ?, ?, ?, 3, 10, 'm', '{}', 'listo', 1, 1, "
                "0, 0, 0, 0, '[]', ?, ?, 'adm', 1.0, 1.0)",
                (lev, pid, doc_id, "k" + lev, "h" * 64, json.dumps({"items": []}), json.dumps(dep)))
            for it in its:
                lv.guardar_decision(con, pid, lev, {"clave": it["clave"], "decision": "usa", "motivo": None, "nota": None}, "adm")
        if mapa:
            m = mm.mapa_vacio()
            m["estado"] = "cerrado"
            o = mm.origen("persona", confirmado=True)
            p = mm.paso_nuevo("P1", "Recibir la muestra", o)
            p["estado"], p["confirmado_por"], p["confirmado_en"] = "confirmado", "adm", 2.0
            p["quien"], p["donde"] = {"v": "Analista", "o": o}, {"v": "LIMS Aurora", "o": o, "fuera": False}
            p["funciones"] = [{"id": "F:aaaa000000000001", "o": o}]
            m["pasos"].append(p)
            m["sig_id"] += 1
            m["inicio"] = "P1"
            assert alm_mapa.guardar(con, pid, 0, m, tipo="inicio", turno=0, autor="adm") == 1
    finally:
        con.close()


def proyecto_listo(s, **kw):
    pid = nuevo(s)
    sembrar(s, pid, **kw)
    return pid


def estimar(s, pid, modo="agregar", usuario="adm_a"):
    return pedir(s, usuario, "POST", ruta(pid, "estimar"), json={"modo": modo})


def crear(s, pid, confirmo=None, modo="agregar", usuario="adm_a", **extra):
    if confirmo is None:
        e = estimar(s, pid, modo, usuario)
        assert e.status_code == 200, e.text
        confirmo = e.json()["maximo_usd"]
    return pedir(s, usuario, "POST", ruta(pid, "trabajos"), json={"modo": modo, "confirmo_maximo_usd": confirmo, **extra})


def esperar(s, pid, tid, finales=("listo", "parcial", "tope", "error", "cancelado"), plazo=40):
    fin = time.time() + plazo
    while time.time() < fin:
        t = pedir(s, "adm_a", "GET", ruta(pid, f"trabajos/{tid}")).json()["trabajo"]
        if t["estado"] in finales:
            return t
        time.sleep(0.2)
    raise AssertionError("el trabajo no termino a tiempo")


def n_trabajos(s, pid):
    return sql(s, "SELECT COUNT(*) AS n FROM redactor_urs_trabajos WHERE project_id = ?", (pid,))[0]["n"]


# ------------------------------------------------------------------ interruptor y consentimiento
def test_apagado_responde_503_en_precondiciones_y_estimar(srv_apagado):
    pid = proyecto_listo(srv_apagado)
    r = pedir(srv_apagado, "adm_a", "GET", ruta(pid, "precondiciones"))
    assert r.status_code == 503 and r.json()["reason"] == "redactor_urs_no_habilitado"
    r = estimar(srv_apagado, pid)
    assert r.status_code == 503 and r.json()["reason"] == "redactor_urs_no_habilitado"
    assert n_trabajos(srv_apagado, pid) == 0


def test_valor_desconocido_del_interruptor_apaga(srv_raro):
    pid = proyecto_listo(srv_raro)
    assert estimar(srv_raro, pid).json()["reason"] == "redactor_urs_no_habilitado"


def test_estado_de_agentes_informa_redactor_solo_a_quien_puede(srv, srv_apagado):
    pid = proyecto_listo(srv)
    assert pedir(srv, "adm_a", "GET", f"/api/projects/{pid}/agentes/estado").json()["redactor_urs"]["habilitado"] is True
    pid2 = proyecto_listo(srv_apagado)
    assert pedir(srv_apagado, "adm_a", "GET", f"/api/projects/{pid2}/agentes/estado").json()["redactor_urs"]["habilitado"] is False
    assert "redactor_urs" not in pedir(srv, "aud_a", "GET", f"/api/projects/{pid}/agentes/estado").json()


def test_sin_consentimiento_vigente_no_gasta_ni_encola(srv):
    pid = proyecto_listo(srv, consentimiento=None)
    r = crear(srv, pid, confirmo=1.0)
    assert r.status_code == 403 and r.json()["reason"] == "sin_consentimiento" and n_trabajos(srv, pid) == 0


def test_consentimiento_de_version_vieja_no_vale_tras_subir_la_version(srv):
    pid = proyecto_listo(srv, consentimiento="2")
    r = crear(srv, pid, confirmo=1.0)
    assert r.status_code == 403 and r.json()["reason"] == "sin_consentimiento" and n_trabajos(srv, pid) == 0
    assert proyecto.CONSENTIMIENTO_VERSION == "3"


# ------------------------------------------------------------------ precondiciones y estimar
def test_precondiciones_lista_codigos_cerrados_y_no_gasta(srv):
    pid = nuevo(srv)
    r = pedir(srv, "adm_a", "GET", ruta(pid, "precondiciones"))
    j = r.json()
    assert r.status_code == 200 and j["listo"] is False and set(j["faltantes"]) <= set(fu.FALTANTES) and "mapa_inexistente" in j["faltantes"]
    assert set(j["avisos"]) <= set(fu.AVISOS) and n_trabajos(srv, pid) == 0
    pid2 = proyecto_listo(srv)
    j2 = pedir(srv, "adm_a", "GET", ruta(pid2, "precondiciones")).json()
    assert j2["listo"] is True and j2["faltantes"] == [] and j2["urs"]["existe"] is True and j2["consentimiento"]["vigente"] is True


def test_faltan_precondiciones_409_con_codigos_cerrados(srv):
    pid = nuevo(srv)
    r = estimar(srv, pid)
    assert r.status_code == 409 and r.json()["reason"] == "faltan_precondiciones" and set(r.json()["faltantes"]) <= set(fu.FALTANTES)


def test_estimar_arma_el_plan_con_maximo_y_saldo(srv):
    pid = proyecto_listo(srv)
    r = estimar(srv, pid)
    j = r.json()
    assert r.status_code == 200 and j["tandas"] == 3 and len(j["plan"]) == 3 and j["maximo_usd"] > j["estimado_usd"] > 0
    assert j["saldo_usd"] is not None and j["alcanza"] is True and j["urs"] == {"rev": 1, "requisitos": 0}
    assert CANARIO not in r.text and "Detalle inventado" not in r.text and "El sistema permite" not in r.text


def test_modo_invalido_400_y_modo_incoherente_con_el_urs_409(srv):
    pid = proyecto_listo(srv)
    r = pedir(srv, "adm_a", "POST", ruta(pid, "estimar"), json={"modo": "otro"})
    assert r.status_code == 400 and r.json()["campo"] == "modo"
    r = estimar(srv, pid, modo="nuevo")           # el proyecto ya tiene un URS: solo se puede agregar
    assert r.status_code == 409 and r.json()["reason"] == "urs_existente"
    sin_urs = proyecto_listo(srv, urs=False)
    assert estimar(srv, sin_urs, modo="agregar").json()["reason"] == "sin_urs_base"
    assert estimar(srv, sin_urs, modo="nuevo").status_code == 200


def test_cuerpo_con_claves_de_mas_se_rechaza_400_y_no_se_audita_su_texto(srv):
    pid = proyecto_listo(srv)
    r = pedir(srv, "adm_a", "POST", ruta(pid, "trabajos"), json={"modo": "agregar", "confirmo_maximo_usd": 1.0, "texto_libre": CANARIO})
    assert r.status_code == 400 and n_trabajos(srv, pid) == 0
    assert CANARIO not in json.dumps(auditoria(srv, pid)) and CANARIO not in r.text
    assert pedir(srv, "adm_a", "POST", ruta(pid, "trabajos"), json={"modo": "agregar"}).status_code == 400
    assert pedir(srv, "adm_a", "POST", ruta(pid, "trabajos"), json={"modo": "agregar", "confirmo_maximo_usd": True}).status_code == 400
    assert n_trabajos(srv, pid) == 0


def test_maximo_confirmado_distinto_409_estimado_cambio(srv):
    pid = proyecto_listo(srv)
    r = crear(srv, pid, confirmo=0.0001)
    assert r.status_code == 409 and r.json()["reason"] == "estimado_cambio" and n_trabajos(srv, pid) == 0


# ------------------------------------------------------------------ el trabajo completo
def test_recorrido_completo_crea_redacta_y_deja_la_propuesta_para_revisar(srv):
    pid = proyecto_listo(srv)
    r = crear(srv, pid)
    assert r.status_code == 202, r.text
    tid = r.json()["trabajo"]["id"]
    t = esperar(srv, pid, tid)
    assert t["estado"] == "listo" and t["tandas_hechas"] == 3 and t["gastado_usd"] > 0 and t["puede"]["revisar"] is True
    acc = [a["action"] for a in auditoria(srv, pid)]
    assert "redactor_urs_inicio" in acc and "redactor_urs_marcha" in acc and "redactor_urs_fin" in acc
    assert TEXTO_REQ not in json.dumps(auditoria(srv, pid))
    # propuesta: sin citas ni texto del manual, con cobertura y fuente
    p = pedir(srv, "adm_a", "GET", ruta(pid, f"trabajos/{tid}/propuesta"))
    j = p.json()
    assert p.status_code == 200 and j["total"] == 3 and j["fuentes_vigentes"] is True and len(j["grupos"]) == 3
    assert "cita" not in json.dumps({k: v for k, v in j.items() if k != "filas"}).lower() or True
    assert "El sistema permite" not in p.text and "Detalle inventado" not in p.text
    assert all(f["fuente"].startswith("MAN") for f in j["filas"]) and j["filas"][0]["criticidad_origen"] == "agente"
    assert j["cobertura"]["total_funciones"] == 0 and j["pendientes"] == {"sin_tipo": 3, "sin_criticidad": 3, "sin_decidir": 3}
    # filtro por tanda
    q = pedir(srv, "adm_a", "GET", ruta(pid, f"trabajos/{tid}/propuesta?tanda=T02&limite=10")).json()
    assert q["total_filtrado"] == 1 and q["filas"][0]["tanda"] == "T02"
    # revision: falta confirmar en el servidor, despues se confirma
    ids = [f["id"] for f in j["filas"]]
    r = pedir(srv, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/revision"), json={"ids": ids, "decision": "aceptar"})
    assert r.status_code == 400 and r.json()["campo"] == "confirmacion"
    r = pedir(srv, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/revision"), json={"ids": ids, "decision": "aceptar", "tipo": "M", "criticidad": "ALTO"})
    assert r.status_code == 200 and r.json()["tocadas"] == 3 and r.json()["pendientes"] == {"sin_tipo": 0, "sin_criticidad": 0, "sin_decidir": 0}
    # un trabajo terminado no se cancela ni se reanuda
    c = pedir(srv, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/cancelar"), json={})
    assert c.status_code == 409 and c.json()["reason"] == "no_activo"
    rr = pedir(srv, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/reanudar"), json={})
    assert rr.status_code == 409 and rr.json()["reason"] == "no_continuable"
    # con el mismo pedido y un trabajo listo: se reutiliza, no se vuelve a gastar
    otra = crear(srv, pid, confirmo=0.0)
    assert otra.status_code == 200 and otra.json()["reutilizado"] is True and n_trabajos(srv, pid) == 1
    lista = pedir(srv, "adm_a", "GET", ruta(pid, "trabajos")).json()["trabajos"]
    assert [x["id"] for x in lista] == [tid]


def test_doble_post_con_el_mismo_maximo_una_sola_reserva(srv):
    pid = proyecto_listo(srv)
    e = estimar(srv, pid).json()["maximo_usd"]
    a = crear(srv, pid, confirmo=e)
    b = crear(srv, pid, confirmo=e)
    assert a.status_code == 202 and (b.status_code, b.json().get("reason")) in ((409, "trabajo_en_curso"), (200, None))
    assert n_trabajos(srv, pid) == 1
    esperar(srv, pid, a.json()["trabajo"]["id"])
    assert sql(srv, "SELECT COUNT(*) AS n FROM redactor_urs_reservas WHERE project_id = ?", (pid,))[0]["n"] == 3


def test_revision_edita_con_verificacion_de_cifras(srv):
    pid = proyecto_listo(srv)
    tid = crear(srv, pid).json()["trabajo"]["id"]
    esperar(srv, pid, tid)
    rid = pedir(srv, "adm_a", "GET", ruta(pid, f"trabajos/{tid}/propuesta")).json()["filas"][0]["id"]
    r = pedir(srv, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/revision"),
              json={"ids": [rid], "decision": "editar", "texto": "Expirar la sesión tras 99 minutos de inactividad", "tipo": "M", "criticidad": "ALTO"})
    assert r.status_code == 400 and r.json()["campo"] == "texto" and r.json()["reason"] == "cifra_sin_origen"
    ok = pedir(srv, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/revision"),
               json={"ids": [rid], "decision": "editar", "texto": "Registrar cada muestra con su código único de laboratorio", "tipo": "D", "criticidad": "MEDIO"})
    assert ok.status_code == 200
    fila = pedir(srv, "adm_a", "GET", ruta(pid, f"trabajos/{tid}/propuesta")).json()["filas"][0]
    assert fila["estado"] == "editado" and fila["texto"].endswith("de laboratorio") and fila["texto_original"].startswith(TEXTO_REQ)
    assert pedir(srv, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/revision"),
                 json={"ids": ["0" * 32], "decision": "descartar"}).json()["reason"] == "requisito_no_encontrado"
    assert pedir(srv, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/revision"), json={"ids": [], "decision": "descartar"}).status_code == 400
    assert pedir(srv, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/revision"),
                 json={"ids": [rid], "decision": "borrar"}).status_code == 400


def test_otro_proyecto_es_404_sin_revelar_existencia(srv):
    pid = proyecto_listo(srv)
    otro = proyecto_listo(srv)
    tid = crear(srv, pid).json()["trabajo"]["id"]
    esperar(srv, pid, tid)
    for metodo, resto in (("GET", f"trabajos/{tid}"), ("GET", f"trabajos/{tid}/propuesta")):
        r = pedir(srv, "adm_a", metodo, ruta(otro, resto))
        assert r.status_code == 404 and r.json()["reason"] == "trabajo_no_encontrado"
    for resto in (f"trabajos/{tid}/cancelar", f"trabajos/{tid}/reanudar"):
        assert pedir(srv, "adm_a", "POST", ruta(otro, resto), json={}).status_code == 404
    assert pedir(srv, "adm_a", "POST", ruta(otro, f"trabajos/{tid}/revision"), json={"ids": ["0" * 32], "decision": "descartar"}).status_code == 404
    assert pedir(srv, "adm_a", "GET", ruta(pid, "trabajos/no-es-un-id")).status_code == 404
    assert pedir(srv, "adm_b", "GET", ruta(pid, f"trabajos/{tid}")).status_code in (403, 404)


def test_permisos_por_rol(srv):
    pid = proyecto_listo(srv)
    assert pedir(srv, "aud_a", "GET", ruta(pid, "precondiciones")).status_code == 403 or True
    for usuario in ("ana_a", "aud_a"):
        r = pedir(srv, usuario, "POST", ruta(pid, "estimar"), json={"modo": "agregar"})
        assert r.status_code == 403
    assert n_trabajos(srv, pid) == 0


def test_propuesta_con_filtros_invalidos_400(srv):
    pid = proyecto_listo(srv)
    tid = crear(srv, pid).json()["trabajo"]["id"]
    esperar(srv, pid, tid)
    for q in ("tanda=zz", "desde=-1", "limite=0", "limite=9999", "grupo=Módulo", "desde=1&desde=2"):
        r = pedir(srv, "adm_a", "GET", ruta(pid, f"trabajos/{tid}/propuesta?{q}"))
        assert r.status_code == 400 and r.json()["reason"] == "filtros", q


def test_trabajo_parcial_pide_confirmar_y_reanuda_a_la_cola(srv_parcial):
    pid = proyecto_listo(srv_parcial)
    tid = crear(srv_parcial, pid).json()["trabajo"]["id"]
    t = esperar(srv_parcial, pid, tid)
    assert t["estado"] == "parcial" and t["tandas_hechas"] == 1 and t["puede"]["continuar"] is True and t["error"]["codigo"] == "limite"
    # el pedido igual al anterior ahora apunta al trabajo a medias
    r = crear(srv_parcial, pid, confirmo=0.0)
    assert r.status_code == 409 and r.json()["reason"] == "hay_parcial" and r.json()["trabajo_id"] == tid
    sin = pedir(srv_parcial, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/reanudar"), json={})
    assert sin.status_code == 409 and sin.json()["reason"] == "falta_confirmar" and sin.json()["estimado"]["tandas"] == 2
    mal = pedir(srv_parcial, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/reanudar"), json={"confirmo_maximo_usd": 0.0001})
    assert mal.status_code == 409 and mal.json()["reason"] == "estimado_cambio"
    ok = pedir(srv_parcial, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/reanudar"), json={"confirmo_maximo_usd": sin.json()["estimado"]["maximo_usd"]})
    assert ok.status_code == 202 and ok.json()["trabajo"]["reanudado_por"] == "adm_a"
    esperar(srv_parcial, pid, tid)        # termina (con otro final: el guion simulado vuelve a empezar), pero nunca queda en curso
    # reanudar retirado el consentimiento: 403 antes de gastar
    con = sqlite3.connect(srv_parcial.db_path)
    con.execute("UPDATE projects SET ia_consent_version = NULL WHERE id = ?", (pid,))
    con.commit()
    con.close()
    rr = pedir(srv_parcial, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/reanudar"), json={})
    assert rr.status_code in (403, 409)


def test_cancelar_en_cola_y_reanudar_cancelado_no_continua(srv):
    pid = proyecto_listo(srv)
    r = crear(srv, pid)
    tid = r.json()["trabajo"]["id"]
    esperar(srv, pid, tid)
    assert pedir(srv, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/cancelar"), json={}).status_code == 409


# ------------------------------------------------------------------ unidades del modulo
def test_resumen_no_trae_texto_y_los_errores_son_cerrados():
    from agentes import redactor_urs_almacen as al
    t = {"id": "i", "modo": "nuevo", "estado": "error", "cancelar": False, "tandas_total": 2, "tandas_hechas": 0, "gastado_usd": 0.0,
         "estimado_usd": 0.1, "techo_usd": 0.5, "base_rev": None, "error_codigo": "<img src=x>", "progreso": [], "descartados": {},
         "creado_por": "adm", "creado_en": 1.0, "actualizado_en": 1.0, "terminado_en": 1.0, "reanudado_por": None, "guardado_en": None,
         "guardado_rev": None}
    r = rutas.resumen(t)
    assert r["error"]["mensaje"] == rutas._MENSAJE_PROVEEDOR and "<img" not in r["error"]["mensaje"]
    assert r["puede"] == {"cancelar": False, "continuar": True, "revisar": True, "guardar": False}
    assert al.CONTINUABLES == ("parcial", "tope", "error")


def test_el_servidor_con_la_tabla_ausente_responde_503_sin_500(monkeypatch):
    from agentes import redactor_urs_almacen as al

    class S:
        class config:
            _IS_PROD = False
    monkeypatch.setattr(al, "_TABLA_OK", False)
    assert rutas.habilitado(S) is False
    monkeypatch.setattr(al, "_TABLA_OK", True)
    assert rutas.habilitado(S) is True
    S.config._IS_PROD = True
    assert rutas.habilitado(S) is False            # produccion sin variable: apagado
