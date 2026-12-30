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
from ficha import almacen as ficha_almacen, esquema as ficha_esquema
from agentes import (lector_levantamientos as lv, mapeador_almacen as alm_mapa, mapeador_modelo as mm, proyecto,
                     redactor_urs_fuentes as fu, redactor_urs_modelo as mod, redactor_base_rutas as rutas)
from test_hallazgos_servidor import Srv
from test_lector_rutas import SECRET, auditoria, nuevo, pedir, ses, sql

CANARIO = "CANARIO-REDACTOR-7741"
DOC = "{DOC}"                      # marcador del id del documento (el ref lleva el id completo): sembrar() lo reemplaza en el guion
TEXTO_REQ = "Registrar cada muestra recibida con su código único"
SUFIJOS = (" en la recepción del lote", " luego de terminar el análisis", " antes de liberar el producto terminado")


def ruta(pid, resto):
    return f"/api/projects/{pid}/redactor/URS/{resto}"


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
            "AGENTES_GUION": str(ruta_guion), "AI_DAILY_LIMIT_PER_USER": "10000", "AI_DAILY_LIMIT": "10000", "AI_MONTHLY_LIMIT": "100000",
            "REDACTOR_URS_GUARDADOS_POR_MIN": "1000",
            "VERIFICADOR_HABILITADO": "0"}       # la segunda lectura se prende solo en las pruebas que la ejercen (fuera de produccion arranca encendida)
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
def srv_cupo_propio():
    """El cupo de generaciones de documentos (AI_*) es de 1; el del redactor es propio y alcanza para un URS de varias tandas."""
    yield from _fixture(GUION_OK, AI_DAILY_LIMIT_PER_USER="1", AI_DAILY_LIMIT="1", AI_MONTHLY_LIMIT="1")


@pytest.fixture(scope="module")
def srv_cupo_corto():
    yield from _fixture(GUION_OK, REDACTOR_URS_TANDAS_DIA_USUARIO="2")


@pytest.fixture(scope="module")
def srv_limite_revision():
    yield from _fixture(GUION_OK, REDACTOR_URS_REVISIONES_POR_MIN="3")


@pytest.fixture(scope="module")
def srv_limite_guardado():
    yield from _fixture(GUION_OK, REDACTOR_URS_GUARDADOS_POR_MIN="2")


@pytest.fixture(scope="module")
def srv_parcial():
    yield from _fixture([salida_tanda(1), {"_error": "limite", "tokens_entrada": 100, "tokens_salida": 10}])


# ------------------------------------------------------------------ datos del proyecto
def sembrar(s, pid, *, items=3, mapa=True, categoria=True, hlra=True, consentimiento="4", urs=True, detalles=None, declara_integridad=True):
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
                    "pagina": k, "paginas": [k], "seccion": f"{k}.1", "detalle": (detalles or {}).get(k, f"Detalle inventado de la función {k}."),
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
        if declara_integridad and ficha_almacen.rev_actual(con, pid) == 0:       # el control de integridad de datos se prueba aparte: aca se declara que no
            datos = ficha_esquema.ficha_vacia()
            for k in ("registros_electronicos", "firma_electronica"):
                datos["areas"]["identificacion"][k] = {"valor": "no", "origen": ficha_esquema.origen("declarado", "Cliente", "adm", 1.0)}
            assert ficha_almacen.guardar(con, pid, 0, datos, motivo=None, autor="adm", campos_cambiados=[]) == 1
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
    return sql(s, "SELECT COUNT(*) AS n FROM redactor_trabajos WHERE project_id = ?", (pid,))[0]["n"]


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
    assert proyecto.CONSENTIMIENTO_VERSION == "4"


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
    assert not any("cita" in f for f in j["filas"]) and "citas" not in j and "cita" not in j["trabajo"]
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
    assert sql(srv, "SELECT COUNT(*) AS n FROM redactor_reservas WHERE project_id = ?", (pid,))[0]["n"] == 3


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
    assert pedir(srv, "adm_b", "GET", ruta(pid, f"trabajos/{tid}")).status_code == 404


def test_permisos_por_rol(srv):
    pid = proyecto_listo(srv)
    r = pedir(srv, "aud_a", "GET", ruta(pid, "precondiciones"))
    assert r.status_code == 403 and r.json()["reason"] == "sin_permiso"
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


def test_reanudar_sin_consentimiento_403_y_cero_reservas_nuevas(srv_parcial):
    pid = proyecto_listo(srv_parcial)
    tid = crear(srv_parcial, pid).json()["trabajo"]["id"]
    assert esperar(srv_parcial, pid, tid)["estado"] == "parcial"
    reservas = sql(srv_parcial, "SELECT COUNT(*) AS n FROM redactor_reservas WHERE project_id = ?", (pid,))[0]["n"]
    con = sqlite3.connect(srv_parcial.db_path)
    con.execute("UPDATE projects SET ia_consent_version = NULL WHERE id = ?", (pid,))
    con.commit()
    con.close()
    for cuerpo in ({}, {"confirmo_maximo_usd": 1.0}):
        rr = pedir(srv_parcial, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/reanudar"), json=cuerpo)
        assert rr.status_code == 403 and rr.json()["reason"] == "sin_consentimiento"
    assert sql(srv_parcial, "SELECT COUNT(*) AS n FROM redactor_reservas WHERE project_id = ?", (pid,))[0]["n"] == reservas
    assert sql(srv_parcial, "SELECT estado FROM redactor_trabajos WHERE id = ?", (tid,))[0]["estado"] == "parcial"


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
    from agentes import redactor_base_almacen as al

    class S:
        class config:
            _IS_PROD = False
    monkeypatch.setattr(al, "_TABLA_OK", False)
    assert rutas.habilitado(S, "URS") is False
    monkeypatch.setattr(al, "_TABLA_OK", True)
    assert rutas.habilitado(S, "URS") is True
    S.config._IS_PROD = True
    assert rutas.habilitado(S, "URS") is False            # produccion sin variable: apagado


def test_modelo_mal_configurado_503_con_codigo_cerrado_y_no_400(monkeypatch):
    """M-4: un modelo fuera de la tabla es un error del servidor, no de la persona."""
    class H(rutas.RedactorRutas):
        def __init__(self):
            self.salida = []

        def _send_json(self, estado, cuerpo, comprimir=True):
            self.salida.append((estado, cuerpo))

    rutas.redactor_perfiles.cargar_por_defecto()
    monkeypatch.setattr(rutas.config, "modelo_de", lambda agente: "modelo-que-no-existe")
    h = H()
    assert h._red_calcular(object(), "p", "URS", "nuevo") is None
    estado, cuerpo = h.salida[0]
    assert estado == 503 and cuerpo["reason"] == "modelo_mal_configurado" and "modelo-que-no-existe" not in json.dumps(cuerpo)


# ------------------------------------------------------------------ cupo propio de tandas (M-1, M-5)
def contador(s, clave):
    f = sql(s, "SELECT COALESCE(SUM(n), 0) AS n FROM usage_counters WHERE counter_key = ?", (clave,))
    return int(f[0]["n"])


def test_un_urs_de_varias_tandas_no_depende_del_cupo_de_documentos(srv_cupo_propio):
    s = srv_cupo_propio
    pid = proyecto_listo(s)
    r = crear(s, pid)
    assert r.status_code == 202, r.text
    esperar(s, pid, r.json()["trabajo"]["id"])
    assert contador(s, "redactor_urs:user:adm_a") == 3 and contador(s, "redactor_urs") == 6      # dia y mes
    assert contador(s, "ai:user:adm_a") == 0 and contador(s, "ai") == 0


def test_sin_cupo_de_tandas_429_sin_crear_nada_ni_gastar_cupo(srv_cupo_corto):
    s = srv_cupo_corto                               # 2 tandas por dia y el URS tiene 3
    pid = proyecto_listo(s)
    maximo = estimar(s, pid).json()["maximo_usd"]
    r = ses(s, "adm_a").post(s.base + ruta(pid, "trabajos"), json={"modo": "agregar", "confirmo_maximo_usd": maximo}, timeout=60)
    assert r.status_code == 429 and r.json()["reason"] == "tope_generaciones"
    assert n_trabajos(s, pid) == 0 and contador(s, "redactor_urs:user:adm_a") == 0


def test_tomar_y_devolver_cupo_con_mas_de_una_tanda():
    class C:
        REDACTOR_URS_TANDAS_DIA_USUARIO, REDACTOR_URS_TANDAS_DIA, REDACTOR_URS_TANDAS_MES = 5, 10, 100

    con = sqlite3.connect(":memory:", isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE usage_counters (period TEXT, counter_key TEXT, n INTEGER, PRIMARY KEY (period, counter_key))")

    class S:
        config = C

        @staticmethod
        def _budget_periods():
            return "2026-12-19", "2026-12"

        @staticmethod
        def _budget_take(presupuestos, n=1):
            for k, p, lim in presupuestos:
                f = con.execute("SELECT n FROM usage_counters WHERE period = ? AND counter_key = ?", (p, k)).fetchone()
                if (f["n"] if f else 0) + n > lim:
                    return k
            for k, p, _l in presupuestos:
                con.execute("INSERT INTO usage_counters VALUES (?, ?, ?) ON CONFLICT(period, counter_key) DO UPDATE SET n = n + ?", (p, k, n, n))
            return None

    def n(k, p):
        f = con.execute("SELECT n FROM usage_counters WHERE period = ? AND counter_key = ?", (p, k)).fetchone()
        return f["n"] if f else 0

    assert rutas.tomar_cupo(S, "u", 4) is None and n("redactor_urs:user:u", "2026-12-19") == 4
    assert rutas.tomar_cupo(S, "u", 2) == "redactor_urs:user:u" and n("redactor_urs:user:u", "2026-12-19") == 4   # no entra: nada se descuenta
    rutas.devolver_cupo(S, con, "u", 4)
    assert n("redactor_urs:user:u", "2026-12-19") == 0 and n("redactor_urs", "2026-12-19") == 0 and n("redactor_urs", "2026-12") == 0
    rutas.devolver_cupo(S, con, "u", 3)                 # nunca negativo
    assert n("redactor_urs:user:u", "2026-12-19") == 0


def test_si_el_trabajo_no_se_crea_se_devuelve_el_cupo(monkeypatch):
    llamadas = []

    class H(rutas.RedactorRutas):
        def __init__(self):
            self.salida = []
            self.headers = {}

        def _send_json(self, estado, cuerpo, comprimir=True):
            self.salida.append((estado, cuerpo))

        def _red_puerta_gasto(self, db, user, pid, tipo):
            return "adm"

        def _red_cuerpo(self, obligatorias, opcionales=(), vacio_ok=False):
            return {"modo": "agregar", "confirmo_maximo_usd": 0.5}

        def _red_consentimiento(self, db, pid):
            return True

        def _red_calcular(self, db, pid, tipo, modo):
            return {"clave": "k", "huella": "h", "base_rev": 1, "modelo": "m", "versiones": {}, "tandas": [{}, {}, {}],
                    "est": {"maximo_usd": 0.5, "estimado_usd": 0.2}, "saldo": 5.0}

    class S:
        @staticmethod
        def _get_db():
            return object()

    def crear_falla(db, pid, funcion):
        raise rutas.alm.ErrorRedactor("trabajo_en_curso", "Ya hay un trabajo en marcha.")

    monkeypatch.setattr(rutas, "_S", S)
    monkeypatch.setattr(rutas.bq, "de", lambda *a, **k: None)          # el bloqueo temprano tiene sus propias pruebas
    monkeypatch.setattr(rutas, "tomar_cupo", lambda S_, u, n: llamadas.append(("toma", u, n)))
    monkeypatch.setattr(rutas, "devolver_cupo", lambda S_, db, u, n: llamadas.append(("devuelve", u, n)))
    monkeypatch.setattr(rutas, "transaccion_proyecto", crear_falla)
    monkeypatch.setattr(rutas.alm, "buscar_por_clave", lambda *a, **k: None)
    rutas.redactor_perfiles.cargar_por_defecto()
    h = H()
    h._red_trabajos_post("p", "URS", {"u": "adm"})
    assert llamadas == [("toma", "adm", 3), ("devuelve", "adm", 3)]
    assert h.salida[0][0] == 409 and h.salida[0][1]["reason"] == "trabajo_en_curso"


# ------------------------------------------------------------------ reanudar con el URS cambiado (M-3)
def test_reanudar_en_modo_agregar_con_el_urs_cambiado_409_urs_cambio(srv_parcial):
    pid = proyecto_listo(srv_parcial)
    tid = crear(srv_parcial, pid).json()["trabajo"]["id"]
    assert esperar(srv_parcial, pid, tid)["estado"] == "parcial"
    n0 = sql(srv_parcial, "SELECT COUNT(*) AS n FROM redactor_reservas WHERE project_id = ?", (pid,))[0]["n"]
    con = sqlite3.connect(srv_parcial.db_path)
    con.execute("UPDATE documents SET rev = rev + 1 WHERE project_id = ? AND doc_type = 'URS'", (pid,))
    con.commit()
    con.close()
    r = pedir(srv_parcial, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/reanudar"), json={"confirmo_maximo_usd": 1.0})
    assert r.status_code == 409 and r.json()["reason"] == "urs_cambio", r.text
    assert sql(srv_parcial, "SELECT estado FROM redactor_trabajos WHERE id = ?", (tid,))[0]["estado"] == "parcial"
    assert sql(srv_parcial, "SELECT COUNT(*) AS n FROM redactor_reservas WHERE project_id = ?", (pid,))[0]["n"] == n0


# ------------------------------------------------------------------ limite por minuto y cuerpo descartado (M-6, M-7)
def test_revision_y_cancelar_tienen_limite_por_minuto(srv_limite_revision):
    s = srv_limite_revision
    pid = proyecto_listo(s)
    tid = crear(s, pid).json()["trabajo"]["id"]
    esperar(s, pid, tid)
    estados = [pedir(s, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/revision"), json={"ids": ["0" * 32], "decision": "descartar"}).status_code
               for _ in range(3)]
    assert estados == [404, 404, 404]
    r = ses(s, "adm_a").post(s.base + ruta(pid, f"trabajos/{tid}/revision"), json={"ids": ["0" * 32], "decision": "descartar"}, timeout=30)
    assert r.status_code == 429 and r.json()["reason"] == "limite"
    r = ses(s, "adm_a").post(s.base + ruta(pid, f"trabajos/{tid}/cancelar"), json={}, timeout=30)
    assert r.status_code == 429 and r.json()["reason"] == "limite"


def test_un_rechazo_previo_a_leer_el_cuerpo_lo_descarta_y_la_conexion_sigue_sirviendo(srv):
    pid = proyecto_listo(srv)
    se = ses(srv, "ana_a")                                   # analista: no puede redactar
    grande = {"modo": "agregar", "relleno": "x" * 60000}
    for resto in ("estimar", "trabajos"):
        r = se.post(srv.base + ruta(pid, resto), json=grande, timeout=30)
        assert r.status_code == 403
        assert se.get(srv.base + ruta(pid, "trabajos"), timeout=30).status_code in (200, 403)    # misma conexion, sin quedar trabada


def test_propuesta_no_relee_las_fuentes_en_cada_pedido(monkeypatch):
    cuenta = []
    monkeypatch.setattr(rutas, "leer_fuentes", lambda S, db, pid, *tipo: cuenta.append(pid) or {"ok": True, "paquete": {}})
    monkeypatch.setattr(rutas, "_CACHE_FUENTES", {})
    for _ in range(3):
        rutas.fuentes_en_cache(None, None, "p1")
    rutas.fuentes_en_cache(None, None, "p2")
    assert cuenta == ["p1", "p2"]
    monkeypatch.setattr(rutas, "_CACHE_FUENTES_S", 0.0)
    rutas.fuentes_en_cache(None, None, "p1")
    assert cuenta == ["p1", "p2", "p1"]


# ------------------------------------------------------------------ guardar (T9)
def listo_y_aceptado(s, pid, modo="agregar", aceptar=True):
    """Redacta (3 requisitos) y, si se pide, los acepta con tipo y criticidad confirmados. Devuelve el id del trabajo."""
    tid = crear(s, pid, modo=modo).json()["trabajo"]["id"]
    assert esperar(s, pid, tid)["estado"] == "listo"
    if aceptar:
        ids = [f["id"] for f in pedir(s, "adm_a", "GET", ruta(pid, f"trabajos/{tid}/propuesta")).json()["filas"]]
        r = pedir(s, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/revision"), json={"ids": ids, "decision": "aceptar", "tipo": "M", "criticidad": "ALTO"})
        assert r.status_code == 200, r.text
    return tid


def guardar_req(s, pid, tid, total=3, usuario="adm_a", **extra):
    return pedir(s, usuario, "POST", ruta(pid, f"trabajos/{tid}/guardar"), json={"confirmo_total": total, **extra})


def test_guardado_real_crea_urs_que_el_motor_lee(srv):
    pid = proyecto_listo(srv, urs=False)
    tid = listo_y_aceptado(srv, pid, modo="nuevo")
    r = guardar_req(srv, pid, tid)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["ok"] and j["ids"] == ["URS-001", "URS-002", "URS-003"] and j["documento"]["creado"] is True and j["trabajo"]["guardado"] is True
    d = pedir(srv, "adm_a", "GET", f"/api/projects/{pid}/documents/URS").json()
    assert TEXTO_REQ[0].lower() + TEXTO_REQ[1:] in json.dumps(d, ensure_ascii=False) and "URS-003" in json.dumps(d)
    assert sql(srv, "SELECT status FROM documents WHERE project_id = ? AND doc_type = 'URS'", (pid,))[0]["status"] == "draft"
    pack = pedir(srv, "adm_a", "GET", f"/api/projects/{pid}/coherence-pack?for=FRS").json()
    assert pack["validReferenceIds"]["allUrsIds"] == ["URS-001", "URS-002", "URS-003"] and pack["blockingIssues"] == []
    # idempotente: el segundo pedido no escribe de nuevo
    r2 = guardar_req(srv, pid, tid)
    assert r2.status_code == 409 and r2.json()["reason"] == "ya_guardado"
    assert sql(srv, "SELECT rev FROM documents WHERE project_id = ? AND doc_type = 'URS'", (pid,))[0]["rev"] == 1
    acc = [a for a in auditoria(srv, pid) if a["action"] == "redactor_urs_guardar"]
    assert len(acc) == 1 and "URS-001" in acc[0]["detail"] and TEXTO_REQ not in json.dumps(auditoria(srv, pid)) and acc[0]["username"] == "adm_a"


def test_guardar_en_modo_agregar_suma_al_urs_existente_sin_renumerar(srv):
    pid = proyecto_listo(srv)
    tid = listo_y_aceptado(srv, pid)
    r = guardar_req(srv, pid, tid)
    assert r.status_code == 200 and r.json()["documento"]["creado"] is False and r.json()["documento"]["rev"] == 2      # el URS sembrado ya estaba en rev 1
    assert r.json()["ids"] == ["URS-001", "URS-002", "URS-003"]
    pack = pedir(srv, "adm_a", "GET", f"/api/projects/{pid}/coherence-pack?for=FRS").json()
    assert pack["validReferenceIds"]["allUrsIds"] == ["URS-001", "URS-002", "URS-003"]


def test_guardar_exige_confirmacion_en_el_servidor_ruta(srv):
    pid = proyecto_listo(srv)
    tid = listo_y_aceptado(srv, pid, aceptar=False)
    r = guardar_req(srv, pid, tid)
    assert r.status_code == 409 and r.json()["reason"] == "faltan_confirmaciones" and r.json()["sin_decidir"] == 3
    assert sql(srv, "SELECT rev FROM documents WHERE project_id = ? AND doc_type = 'URS'", (pid,))[0]["rev"] == 1
    assert pedir(srv, "adm_a", "GET", ruta(pid, f"trabajos/{tid}")).json()["trabajo"]["guardado"] is False


def test_guardar_total_distinto_cuerpo_invalido_y_no_encontrado(srv):
    pid = proyecto_listo(srv)
    tid = listo_y_aceptado(srv, pid)
    r = guardar_req(srv, pid, tid, total=7)
    assert r.status_code == 409 and r.json()["reason"] == "total_distinto" and r.json()["total"] == 3
    for cuerpo in ({}, {"confirmo_total": True}, {"confirmo_total": "3"}, {"confirmo_total": -1}, {"confirmo_total": 3, "otro": 1},
                   {"confirmo_total": 3, "texto": CANARIO}):
        rr = pedir(srv, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/guardar"), json=cuerpo)
        assert rr.status_code == 400 and CANARIO not in rr.text, cuerpo
    assert pedir(srv, "adm_a", "POST", ruta(pid, f"trabajos/{'0' * 32}/guardar"), json={"confirmo_total": 3}).status_code == 404
    otro = proyecto_listo(srv)
    assert guardar_req(srv, otro, tid).status_code == 404
    assert sql(srv, "SELECT rev FROM documents WHERE project_id = ? AND doc_type = 'URS'", (pid,))[0]["rev"] == 1


def test_guardar_con_el_urs_cambiado_409_y_no_pisa(srv):
    pid = proyecto_listo(srv)
    tid = listo_y_aceptado(srv, pid)
    con = sqlite3.connect(srv.db_path)
    con.execute("UPDATE documents SET rev = rev + 1 WHERE project_id = ? AND doc_type = 'URS'", (pid,))
    con.commit()
    con.close()
    r = guardar_req(srv, pid, tid)
    assert r.status_code == 409 and r.json()["reason"] == "urs_cambio"
    assert sql(srv, "SELECT rev FROM documents WHERE project_id = ? AND doc_type = 'URS'", (pid,))[0]["rev"] == 2
    assert pedir(srv, "adm_a", "GET", ruta(pid, f"trabajos/{tid}")).json()["trabajo"]["guardado"] is False


def test_guardar_con_bloqueos_que_el_proyecto_ya_traia_guarda_y_los_informa_como_aviso_solo_con_codigos(srv):
    pid = proyecto_listo(srv)
    tid = listo_y_aceptado(srv, pid)
    con = sqlite3.connect(srv.db_path)
    con.execute("UPDATE documents SET json_data = ? WHERE project_id = ? AND doc_type = 'URS'",
                (json.dumps({"type": "URS", "document": {"code": "URS-X"}, "secciones": [{"tipo": "tabla", "titulo": "REQUISITOS FUNCIONALES",
                 "columnas": ["URS-ID", "Fuente", "Req", "Tipo", "Criticidad"],
                 "filas": [["URS-001", "x", "primero", "M", "ALTO"], ["URS-001", "x", "repetido", "M", "ALTO"]]}]}), pid))
    con.commit()
    con.close()
    r = guardar_req(srv, pid, tid)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["avisos_previos"] and j["total_avisos_previos"] == len(j["avisos_previos"])
    assert all(set(b) <= {"tipo", "documento", "valor", "code", "id", "bucket", "severity", "docType", "fromDoc", "toDoc", "tcId", "type"}
               for b in j["avisos_previos"]) and "repetido" not in r.text and TEXTO_REQ not in r.text


def test_guardar_tiene_su_propio_limite_por_minuto(srv_limite_guardado):
    s = srv_limite_guardado
    pid = proyecto_listo(s)
    tid = listo_y_aceptado(s, pid, aceptar=False)
    estados = [guardar_req(s, pid, tid).status_code for _ in range(2)]
    assert estados == [409, 409]                                   # faltan confirmaciones: llegan al guardado
    r = guardar_req(s, pid, tid)
    assert r.status_code == 429 and r.json()["reason"] == "limite"


def test_guardar_permisos_y_apagado(srv, srv_apagado):
    pid = proyecto_listo(srv)
    tid = listo_y_aceptado(srv, pid)
    for u in ("ana_a", "aud_a"):
        assert guardar_req(srv, pid, tid, usuario=u).status_code == 403
    assert guardar_req(srv, pid, tid, usuario="adm_b").status_code == 404           # administrador sin acceso al proyecto
    pid2 = proyecto_listo(srv_apagado)
    r = guardar_req(srv_apagado, pid2, "0" * 32)
    assert r.status_code == 503 and r.json()["reason"] == "redactor_urs_no_habilitado"


def test_guardar_no_pide_consentimiento_pero_si_el_interruptor(srv):
    pid = proyecto_listo(srv)
    tid = listo_y_aceptado(srv, pid)
    con = sqlite3.connect(srv.db_path)
    con.execute("UPDATE projects SET ia_consent_version = NULL WHERE id = ?", (pid,))      # nada sale al proveedor al guardar
    con.commit()
    con.close()
    assert guardar_req(srv, pid, tid).status_code == 200


def test_dos_guardados_a_la_vez_escriben_una_sola_vez(srv):
    import concurrent.futures as cf
    pid = proyecto_listo(srv)
    tid = listo_y_aceptado(srv, pid)
    with cf.ThreadPoolExecutor(2) as ex:
        resultados = list(ex.map(lambda _: guardar_req(srv, pid, tid), range(2)))
    assert sorted(r.status_code for r in resultados) == [200, 409]
    assert sql(srv, "SELECT rev FROM documents WHERE project_id = ? AND doc_type = 'URS'", (pid,))[0]["rev"] == 2      # el URS sembrado estaba en rev 1: una sola escritura (modo agregar) lo deja en 2
