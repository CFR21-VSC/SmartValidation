"""
Rutas de la ficha del sistema: GET /api/projects/{id}/ficha, /ficha/revisiones, /ficha/propuesta y POST /ficha.
server.py real en procesos aparte con base descartable; Firmas simulado (stub HTTP de test_firma_status).
Datos sinteticos. Cada prueba arma sus propios proyectos: ninguna depende de otra ni del orden de ejecucion.

El limite global del servidor es de 200 pedidos por minuto y por IP: por eso las pruebas se reparten en varios servidores
(general, acceso, firmas, canario, carrera, auditoria rota) y cada uno lleva pocos pedidos.
"""
import json
import random
import re
import shutil
import sqlite3
import string
import tempfile
import threading
import time
from pathlib import Path

import pytest
import requests

from _permisos_helper import _con, _insertar, cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario
from test_firma_status import BRIDGE_KEY, Firmas, doc, sellado
from test_hallazgos_servidor import Srv

SECRET = "f" * 40
CANARIO = "CANARIO-ZXQ-7731"
NO_ENCONTRADA = {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"}
FIX = Path(__file__).resolve().parent / "fixtures"
UI_FICHA = Path(__file__).resolve().parent.parent / "ui" / "screens" / "ficha.js"
MOTIVO = "Dato confirmado por el cliente."


# ------------------------------------------------------------------ servidores y datos
def _servidor(**env):
    d = tempfile.mkdtemp(prefix="sv_ficha_rutas_")
    s = Srv(d, AUTH_SECRET_KEY=SECRET, **env)
    for u, rol in (("adm_a", "admin"), ("adm_b", "admin"), ("ana_a", "analyst"), ("aud_a", "auditor"),
                   ("cli_a", "client")):
        sembrar_usuario(s.db_path, u, rol)
    sembrar_usuario(s.db_path, "sa", "admin", superadmin=True)
    return s, d


def _fixture(**env):
    s, d = _servidor(**env)
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def srv():
    yield from _fixture()


@pytest.fixture(scope="module")
def srv_acceso():
    yield from _fixture()


@pytest.fixture(scope="module")
def srv_canario():
    yield from _fixture()


@pytest.fixture(scope="module")
def srv_borrado():
    yield from _fixture()


@pytest.fixture(scope="module")
def srv_carrera():
    yield from _fixture()


@pytest.fixture(scope="module")
def srv_fuentes():
    yield from _fixture()


@pytest.fixture(scope="module")
def srv_auditoria():
    yield from _fixture()


@pytest.fixture(scope="module")
def srv_firmas():
    f = Firmas()
    s, d = _servidor(FIRMAS_BASE_URL=f.url, BRIDGE_API_KEY=BRIDGE_KEY, FIRMA_STATUS_TTL_S="0.01",
                     FIRMA_STATUS_TTL_FALLO_S="0.01")      # cache de Firmas casi nula: cada pedido relee el estado
    s.firmas = f
    yield s
    s.stop()
    f.srv.shutdown()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture()
def firmas(srv_firmas):
    srv_firmas.firmas.reset()
    yield srv_firmas.firmas
    srv_firmas.firmas.reset()


def nuevo(s, miembros=("adm_a", "ana_a", "aud_a", "cli_a")):
    """Proyecto propio de la prueba (id unico), con acceso para los miembros indicados."""
    pid = "proj_19%08d_%s" % (random.randint(0, 99999999), "".join(random.choices(string.ascii_lowercase, k=6)))
    sembrar_proyecto(s.db_path, pid, "Proyecto " + pid[-6:], creado_por="adm_a")
    for u in miembros:
        dar_acceso(s.db_path, u, pid)
    return pid


def ses(s, usuario=None):
    se = requests.Session()
    if usuario:
        se.cookies.update(cookie_para(s.db_path, SECRET, usuario))
    return se


URLS_PEDIDAS = []


def url(s, pid, ruta=""):
    u = f"{s.base}/api/projects/{pid}/ficha{ruta}"
    URLS_PEDIDAS.append(u)
    return u


def _ok_no_429(r):
    assert r.status_code != 429, "el limite global de pedidos por minuto corto la prueba: repartir en otro servidor"
    return r


def leer(s, pid, ruta="", usuario="adm_a"):
    return _ok_no_429(ses(s, usuario).get(url(s, pid, ruta), timeout=30))


def guardar(s, pid, cuerpo, usuario="adm_a"):
    return _ok_no_429(ses(s, usuario).post(url(s, pid), json=cuerpo, timeout=30))


def guardar_crudo(s, pid, crudo, usuario="adm_a"):
    return _ok_no_429(ses(s, usuario).post(url(s, pid), data=crudo, headers={"Content-Type": "application/json"},
                                           timeout=30))


def rev(s, pid):
    return leer(s, pid).json()["rev"]


def sql(s, consulta, params=()):
    con = _con(s.db_path)
    try:
        return [dict(r) for r in con.execute(consulta, params).fetchall()]
    finally:
        con.close()


def revisiones_en_base(s, pid):
    return sql(s, "SELECT rev, datos_json, autor, motivo FROM ficha_revisiones WHERE project_id = ? ORDER BY rev", (pid,))


def tabla_audit(s):
    return json.dumps(sql(s, "SELECT * FROM audit_events"), ensure_ascii=False)


def auditoria(s, accion, pid):
    return sql(s, "SELECT detail, username, project_id FROM audit_events WHERE action = ? AND project_id = ? ORDER BY id",
               (accion, pid))


def campos(valor):
    return {"campos": {k: {"valor": v} for k, v in valor.items()}}


def alta(s, pid, **valores):
    """Primer guardado (revision 1) con los valores indicados (clave 'area.campo' escrita con '__' en lugar de '.')."""
    r = guardar(s, pid, {"base_rev": 0, "cambios": campos({k.replace("__", "."): v for k, v in valores.items()})})
    assert r.status_code == 200 and r.json() == {"ok": True, "rev": 1}, r.text
    return r


def dato(ficha, area, clave):
    return ficha["areas"][area][clave]


# ------------------------------------------------------------------ lectura y guardado basicos
def test_proyecto_sin_ficha_devuelve_la_propuesta(srv):
    pid = nuevo(srv)
    r = leer(srv, pid)
    j = r.json()
    assert r.status_code == 200 and j["rev"] == 0 and j["es_propuesta"] is True
    assert dato(j["ficha"], "identificacion", "nombre_sistema")["valor"] == "S"      # system_name sembrado
    assert j["permisos"] == {"editar": True, "confirmar_estado": True}
    assert set(j["esquema"]) >= {"campos", "listas", "origenes", "estados"}
    assert set(j) >= {"conflictos", "propuesta_hash", "indicadores", "documentos", "resumen_pruebas", "estado",
                      "firmas", "avisos", "ficha"}
    assert j["firmas"] == {"disponible": False} and j["avisos"] == ["sin_firmas"]
    assert j["resumen_pruebas"]["total"] == 1 and j["resumen_pruebas"]["pasan"] == 1       # la ejecucion sembrada
    assert {d["tipo"] for d in j["documentos"]} == {"URS", "PIQ"}
    assert j["estado"] == {"valor": "en_validacion", "propuesta": None, "puede_confirmar": False}
    assert revisiones_en_base(srv, pid) == []        # leer nunca escribe (la ficha se crea por demanda)


def test_primer_guardado_sin_motivo_queda_como_primera_version(srv):
    pid = nuevo(srv)
    r = guardar(srv, pid, {"base_rev": 0, "cambios": {"campos": {
        "instalacion.planta": {"valor": "Pilar", "fuente": {"tipo": "declarado", "ref": "Alta del proyecto"}}}}})
    assert r.status_code == 200 and r.json() == {"ok": True, "rev": 1}
    g = leer(srv, pid).json()
    assert g["rev"] == 1 and g["es_propuesta"] is False
    assert dato(g["ficha"], "instalacion", "planta")["origen"] == {
        "tipo": "declarado", "ref": "Alta del proyecto", "por": "adm_a", "en": pytest.approx(time.time(), abs=60)}
    [r1] = revisiones_en_base(srv, pid)
    assert r1["rev"] == 1 and r1["motivo"] == "Primera versión de la ficha" and r1["autor"] == "adm_a"


def test_alta_con_motivo_explicito_lo_guarda(srv):
    pid = nuevo(srv)
    r = guardar(srv, pid, {"base_rev": 0, "motivo": "Alta del proyecto", "cambios": {"campos": {
        "instalacion.planta": {"valor": "Pilar", "fuente": {"tipo": "declarado", "ref": "Alta del proyecto"}}}}})
    assert r.status_code == 200, r.text
    [r1] = revisiones_en_base(srv, pid)
    assert r1["motivo"] == "Alta del proyecto"


def test_confirmar_estado_sin_motivo_es_400_en_rev_0(srv):
    pid = nuevo(srv)
    r = guardar(srv, pid, {"base_rev": 0, "confirmar_estado": "vigente"})
    assert r.status_code == 400 and r.json()["campo"] == "motivo" and r.json()["error"] == "El motivo es obligatorio.", r.text
    assert revisiones_en_base(srv, pid) == []


def test_el_primer_guardado_sin_cambios_consolida_la_propuesta(srv):
    pid = nuevo(srv)
    assert guardar(srv, pid, {"base_rev": 0}).json() == {"ok": True, "rev": 1}
    g = leer(srv, pid).json()
    assert g["rev"] == 1 and g["es_propuesta"] is False
    assert dato(g["ficha"], "identificacion", "nombre_sistema")["valor"] == "S"


def test_desde_la_revision_2_el_motivo_es_obligatorio(srv):
    pid = nuevo(srv)
    alta(srv, pid, instalacion__planta="Pilar")
    sin_motivo = guardar(srv, pid, {"base_rev": 1, "cambios": campos({"instalacion.area": "Control de Calidad"})})
    assert sin_motivo.status_code == 400 and sin_motivo.json()["campo"] == "motivo"
    assert guardar(srv, pid, {"base_rev": 1, "motivo": "corto", "cambios": {}}).status_code == 400
    ok = guardar(srv, pid, {"base_rev": 1, "motivo": MOTIVO, "cambios": campos({"instalacion.area": "Control de Calidad"})})
    assert ok.status_code == 200 and ok.json() == {"ok": True, "rev": 2}
    assert [r["rev"] for r in revisiones_en_base(srv, pid)] == [1, 2]
    assert revisiones_en_base(srv, pid)[1]["motivo"] == MOTIVO


def test_un_guardado_sin_cambios_desde_la_revision_2_se_rechaza(srv):
    pid = nuevo(srv)
    alta(srv, pid, instalacion__planta="Pilar")
    r = guardar(srv, pid, {"base_rev": 1, "motivo": MOTIVO, "cambios": campos({"instalacion.planta": "Pilar"})})
    assert r.status_code == 400 and r.json()["campo"] == "cambios"
    assert len(revisiones_en_base(srv, pid)) == 1


def test_base_vieja_secuencial_409(srv):
    pid = nuevo(srv)
    alta(srv, pid, instalacion__planta="Pilar")
    assert guardar(srv, pid, {"base_rev": 1, "motivo": MOTIVO, "cambios": campos({"instalacion.area": "QA"})}).status_code == 200
    antes = revisiones_en_base(srv, pid)
    r = guardar(srv, pid, {"base_rev": 1, "motivo": MOTIVO, "cambios": campos({"instalacion.area": "Otra"})})
    assert r.status_code == 409
    j = r.json()
    assert j["ok"] is False and j["reason"] == "revision_cambio" and j["rev_actual"] == 2 and j["error"]
    assert revisiones_en_base(srv, pid) == antes
    assert dato(leer(srv, pid).json()["ficha"], "instalacion", "area")["valor"] == "QA"
    # una base de mas tampoco sirve
    assert guardar(srv, pid, {"base_rev": 7, "motivo": MOTIVO, "cambios": campos({"instalacion.area": "Z"})}).status_code == 409


def test_edicion_manual_se_conserva_y_la_propuesta_nueva_va_a_conflictos(srv):
    pid = nuevo(srv)
    alta(srv, pid, identificacion__version_sistema="9.9")
    con = _con(srv.db_path)
    try:
        con.execute("UPDATE projects SET snapshot_json = ? WHERE id = ?",
                    (json.dumps({"systemInfo": {"versionSistema": "1.0"}, "tests": [], "groups": [], "protocols": []}), pid))
        con.commit()
    finally:
        con.close()
    g = leer(srv, pid).json()
    assert dato(g["ficha"], "identificacion", "version_sistema")["valor"] == "9.9"
    assert [(c["clave"], c["guardado"], c["propuesto"]) for c in g["conflictos"]] == [
        ("identificacion.version_sistema", "9.9", "1.0")]
    cuerpo = {"base_rev": 1, "motivo": MOTIVO, "resoluciones": {"identificacion.version_sistema": "usar_propuesta"}}
    # con una huella de propuesta vieja: 409 propuesta_cambio y no se escribe
    viejo = guardar(srv, pid, {**cuerpo, "propuesta_hash": "0" * 64})
    assert viejo.status_code == 409 and viejo.json()["reason"] == "propuesta_cambio"
    assert len(revisiones_en_base(srv, pid)) == 1
    sin_huella = guardar(srv, pid, cuerpo)
    assert sin_huella.status_code == 409 and sin_huella.json()["reason"] == "propuesta_cambio"
    ok = guardar(srv, pid, {**cuerpo, "propuesta_hash": g["propuesta_hash"]})
    assert ok.status_code == 200 and ok.json() == {"ok": True, "rev": 2}
    g2 = leer(srv, pid).json()
    assert dato(g2["ficha"], "identificacion", "version_sistema")["valor"] == "1.0" and g2["conflictos"] == []


def test_mantener_crea_revision_y_el_conflicto_no_vuelve(srv):
    pid = nuevo(srv)
    alta(srv, pid, identificacion__version_sistema="9.9")
    con = _con(srv.db_path)
    try:
        con.execute("UPDATE projects SET snapshot_json = ? WHERE id = ?",
                    (json.dumps({"systemInfo": {"versionSistema": "1.0"}}), pid))
        con.commit()
    finally:
        con.close()
    g = leer(srv, pid).json()
    assert len(g["conflictos"]) == 1
    r = guardar(srv, pid, {"base_rev": 1, "motivo": MOTIVO, "propuesta_hash": g["propuesta_hash"],
                           "resoluciones": {"identificacion.version_sistema": "mantener"}})
    assert r.status_code == 200 and r.json() == {"ok": True, "rev": 2}      # una resolucion sola igual es una revision
    g2 = leer(srv, pid).json()
    assert g2["rev"] == 2 and g2["conflictos"] == []
    assert dato(g2["ficha"], "identificacion", "version_sistema")["valor"] == "9.9"


def test_listas_se_guardan_y_las_filas_omitidas_siguen_en_la_revision_anterior(srv):
    pid = nuevo(srv)
    filas = [{"id": None, "datos": {"nombre": "Recepcion de muestras", "gxp": "si", "criticidad": "alta"}},
             {"id": None, "datos": {"nombre": "Liberacion de lotes", "gxp": "si", "criticidad": "media"}}]
    assert guardar(srv, pid, {"base_rev": 0, "cambios": {"listas": {"procesos": filas}}}).json() == {"ok": True, "rev": 1}
    g = leer(srv, pid).json()
    guardadas = g["ficha"]["listas"]["procesos"]
    assert [f["datos"]["nombre"] for f in guardadas] == ["Recepcion de muestras", "Liberacion de lotes"]
    assert all(re.fullmatch(r"r[0-9a-f]{8}", f["id"]) and f["origen"]["por"] == "adm_a" for f in guardadas)
    r = guardar(srv, pid, {"base_rev": 1, "motivo": MOTIVO, "cambios": {"listas": {"procesos": [
        {"id": guardadas[0]["id"], "datos": guardadas[0]["datos"]}]}}})
    assert r.status_code == 200 and r.json() == {"ok": True, "rev": 2}
    ahora = leer(srv, pid).json()["ficha"]["listas"]["procesos"]
    assert [f["datos"]["nombre"] for f in ahora] == ["Recepcion de muestras"]
    r1, r2 = revisiones_en_base(srv, pid)
    assert [f["datos"]["nombre"] for f in json.loads(r1["datos_json"])["listas"]["procesos"]] == [
        "Recepcion de muestras", "Liberacion de lotes"]                    # nada se borra: la 1 sigue entera
    assert len(json.loads(r2["datos_json"])["listas"]["procesos"]) == 1
    revs = leer(srv, pid, "/revisiones").json()["revisiones"]
    assert revs[0]["campos_cambiados"] == ["lista:procesos"]


# ------------------------------------------------------------------ revisiones y propuesta
def test_revisiones_descendentes_sin_el_contenido_de_la_ficha(srv):
    pid = nuevo(srv)
    alta(srv, pid, instalacion__planta="Pilar")
    guardar(srv, pid, {"base_rev": 1, "motivo": MOTIVO, "cambios": campos({"instalacion.area": "QA"})})
    r = leer(srv, pid, "/revisiones")
    j = r.json()
    assert r.status_code == 200 and j["ok"] is True
    assert [x["rev"] for x in j["revisiones"]] == [2, 1]
    assert j["revisiones"][0]["autor"] == "adm_a" and j["revisiones"][0]["motivo"] == MOTIVO
    assert j["revisiones"][0]["campos_cambiados"] == ["instalacion.area"]
    assert len(j["revisiones"][0]["huella"]) == 64 and isinstance(j["revisiones"][0]["creado_en"], float)
    assert all("datos" not in x and "datos_json" not in x for x in j["revisiones"])
    assert leer(srv, nuevo(srv), "/revisiones").json() == {"ok": True, "revisiones": [], "autores": {}}


def test_autores_trae_el_nombre_solo_de_quien_figura_en_la_respuesta(srv):
    pid = nuevo(srv)
    alta(srv, pid, instalacion__planta="Pilar")
    g = leer(srv, pid).json()
    assert g["autores"] == {"adm_a": "Nombre adm_a"}
    assert leer(srv, pid, "/revisiones").json()["autores"] == {"adm_a": "Nombre adm_a"}
    assert leer(srv, nuevo(srv)).json()["autores"] == {}          # propuesta sin guardar: nadie figura como autor


def test_autores_omite_al_usuario_que_ya_no_existe_y_al_superadministrador(srv):
    sembrar_usuario(srv.db_path, "adm_temp", "admin")
    pid = nuevo(srv, miembros=("adm_a", "adm_temp"))
    r = guardar(srv, pid, {"base_rev": 0, "cambios": campos({"instalacion.planta": "Pilar"})}, usuario="adm_temp")
    assert r.status_code == 200, r.text
    assert leer(srv, pid).json()["autores"] == {"adm_temp": "Nombre adm_temp"}
    con = _con(srv.db_path)
    try:
        con.execute("DELETE FROM users WHERE username = ?", ("adm_temp",))
        con.commit()
    finally:
        con.close()
    assert leer(srv, pid).json()["autores"] == {}
    assert leer(srv, pid, "/revisiones").json()["autores"] == {}
    pid2 = nuevo(srv)
    r = guardar(srv, pid2, {"base_rev": 0, "cambios": campos({"instalacion.planta": "Pilar"})}, usuario="sa")
    assert r.status_code == 200, r.text
    for ruta in ("", "/revisiones"):
        visto = leer(srv, pid2, ruta, "adm_a").json()
        assert visto["autores"] == {} and "Nombre sa" not in json.dumps(visto)
    assert leer(srv, pid2, "", "sa").json()["autores"] == {"sa": "Nombre sa"}


def test_propuesta_devuelve_la_ficha_armada_con_su_huella(srv):
    pid = nuevo(srv)
    alta(srv, pid, instalacion__planta="Pilar")           # lo guardado no entra en la propuesta
    r = leer(srv, pid, "/propuesta")
    j = r.json()
    assert r.status_code == 200 and set(j) == {"ok", "propuesta", "propuesta_hash"}
    assert set(j["propuesta"]) >= {"ficha", "documentos", "resumen_pruebas", "avisos", "estado_propuesto"}
    assert dato(j["propuesta"]["ficha"], "identificacion", "nombre_sistema")["valor"] == "S"
    assert dato(j["propuesta"]["ficha"], "instalacion", "planta")["valor"] is None
    assert j["propuesta_hash"] == leer(srv, pid).json()["propuesta_hash"]


# ------------------------------------------------------------------ validacion
_RAROS = [
    ("no es objeto (lista)", []),
    ("no es objeto (texto)", "x"),
    ("base_rev texto", {"base_rev": "uno"}),
    ("base_rev negativo", {"base_rev": -1}),
    ("base_rev booleano", {"base_rev": True}),
    ("valor fuera de la lista cerrada", {"base_rev": 0, "cambios": campos({"instalacion.alojamiento": "luna"})}),
    ("categoria GAMP no editable", {"base_rev": 0, "cambios": campos({"identificacion.categoria_gamp": "GAMP 5"})}),
    ("estado no editable", {"base_rev": 0, "cambios": campos({"mantenimiento.estado_validado": "vigente"})}),
    ("campo desconocido", {"base_rev": 0, "cambios": campos({"instalacion.inventado": "x"})}),
    ("project_id en el cuerpo", {"base_rev": 0, "project_id": "proj_1900000302_bbbbbb"}),
    ("texto demasiado largo", {"base_rev": 0, "cambios": campos({"instalacion.planta": "x" * 121})}),
    ("confirmar algo que no es vigente", {"base_rev": 0, "confirmar_estado": "en_validacion"}),
    ("lista desconocida", {"base_rev": 0, "cambios": {"listas": {"inventada": []}}}),
]


@pytest.mark.parametrize("etiqueta,cuerpo", _RAROS, ids=[x[0] for x in _RAROS])
def test_cuerpos_invalidos_400_y_no_escriben(srv, etiqueta, cuerpo):
    pid = nuevo(srv)
    r = guardar(srv, pid, cuerpo)
    assert r.status_code == 400, (etiqueta, r.status_code, r.text)
    j = r.json()
    assert j["ok"] is False and isinstance(j["error"], str) and j["error"]
    assert revisiones_en_base(srv, pid) == []
    assert auditoria(srv, "ficha_guardada", pid) == []


@pytest.mark.parametrize("crudo", ['{"base_rev": 0, "base_rev": 1}', 'null', '{no es json',
                                   '{"base_rev": 0, "cambios": {"campos": {"instalacion.planta": {"valor": "a", "valor": "b"}}}}'],
                         ids=["clave repetida", "null", "json roto", "clave repetida anidada"])
def test_json_con_clave_repetida_nulo_o_roto_es_400(srv, crudo):
    pid = nuevo(srv)
    r = guardar_crudo(srv, pid, crudo)
    assert r.status_code == 400 and r.json()["ok"] is False
    assert revisiones_en_base(srv, pid) == []


def test_cuerpo_demasiado_grande_413(srv):
    pid = nuevo(srv)
    r = guardar_crudo(srv, pid, json.dumps({"base_rev": 0, "motivo": "x" * (130 * 1024)}))
    assert r.status_code == 413 and "128 KB" in r.json()["error"] and "5 MB" not in r.json()["error"]
    assert revisiones_en_base(srv, pid) == []


def test_una_ficha_que_pasa_los_128_kb_es_400_con_campo_ficha_y_no_500(srv):
    pid = nuevo(srv)
    procesos = [{"id": None, "datos": {"nombre": "ñ" * 200, "decision": "ñ" * 300, "justificacion": "ñ" * 300}}
                for _ in range(60)]
    docs = [{"id": None, "datos": {"codigo": "ñ" * 80, "titulo": "ñ" * 200, "version": "ñ" * 40, "elaboro": "ñ" * 120,
                                   "aprobo": "ñ" * 120, "ubicacion": "ñ" * 200}} for _ in range(60)]
    # cada pedido entra en el tope del cuerpo; lo que pasa el tope de la ficha es la suma de los dos. Se mandan como
    # los manda el navegador (UTF-8 sin escapar)
    primero = {"base_rev": 0, "cambios": {"listas": {"procesos": procesos}}}
    segundo = {"base_rev": 1, "motivo": MOTIVO, "cambios": {"listas": {"documentos_cliente": docs}}}
    crudos = [json.dumps(c, ensure_ascii=False).encode("utf-8") for c in (primero, segundo)]
    assert all(len(c) < 128 * 1024 for c in crudos)
    assert guardar_crudo(srv, pid, crudos[0]).status_code == 200
    r = guardar_crudo(srv, pid, crudos[1])
    assert r.status_code == 400, r.text
    assert r.json()["campo"] == "ficha" and r.json()["ok"] is False
    assert len(revisiones_en_base(srv, pid)) == 1


# ------------------------------------------------------------------ concurrencia
def test_dos_guardados_con_la_misma_base_uno_gana_y_el_otro_recibe_409(srv_carrera):
    s = srv_carrera
    for ronda in range(4):
        pid = nuevo(s)
        alta(s, pid, instalacion__planta="Pilar")
        n = 2
        barrera = threading.Barrier(n)
        resultados = [None] * n
        errores = []

        def hilo(i):
            try:
                se = ses(s, "adm_a")
                barrera.wait(timeout=20)
                resultados[i] = se.post(url(s, pid), timeout=30, json={
                    "base_rev": 1, "motivo": MOTIVO, "cambios": campos({"instalacion.area": f"Area {i}"})})
            except BaseException as e:      # noqa: BLE001
                errores.append(repr(e))

        hilos = [threading.Thread(target=hilo, args=(i,)) for i in range(n)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join(60)
        assert not errores, errores
        estados = sorted(r.status_code for r in resultados)
        assert estados == [200, 409], (ronda, estados)
        ganador = next(r for r in resultados if r.status_code == 200).json()
        perdedor = next(r for r in resultados if r.status_code == 409).json()
        assert ganador == {"ok": True, "rev": 2}
        assert perdedor["reason"] == "revision_cambio" and perdedor["rev_actual"] == 2
        assert [r["rev"] for r in revisiones_en_base(s, pid)] == [1, 2]
        assert len(auditoria(s, "ficha_guardada", pid)) == 2        # una auditoria por revision realmente creada


# ------------------------------------------------------------------ permisos y acceso por proyecto
def test_matriz_de_acceso_a_las_cuatro_rutas(srv_acceso):
    s = srv_acceso
    pid = nuevo(s)
    for ruta in ("", "/revisiones", "/propuesta"):
        assert leer(s, pid, ruta, "adm_a").status_code == 200
        assert leer(s, pid, ruta, "ana_a").status_code == 200            # el analista lee
        assert leer(s, pid, ruta, "aud_a").status_code == 403            # el auditor no
        assert leer(s, pid, ruta, "sa").status_code == 200               # el superadministrador lee
        assert leer(s, pid, ruta, "cli_a").status_code == 401            # una sesion de cliente no entra a SMART Validation
        assert _ok_no_429(requests.get(url(s, pid, ruta), timeout=30)).status_code == 401
    cuerpo = {"base_rev": 0, "cambios": campos({"instalacion.planta": "Pilar"})}
    for u, estado in (("ana_a", 403), ("aud_a", 403), ("cli_a", 401)):
        assert guardar(s, pid, cuerpo, usuario=u).status_code == estado, u
    assert _ok_no_429(requests.post(url(s, pid), json=cuerpo, timeout=30)).status_code == 401
    assert revisiones_en_base(s, pid) == []                              # ningun rechazado escribio
    assert guardar(s, pid, cuerpo, usuario="sa").status_code == 200      # el superadministrador edita (§6)


def test_el_analista_ve_la_ficha_pero_no_puede_editar_ni_confirmar(srv_acceso):
    s = srv_acceso
    pid = nuevo(s)
    assert leer(s, pid, "", "ana_a").json()["permisos"] == {"editar": False, "confirmar_estado": False}
    assert leer(s, pid, "", "sa").json()["permisos"] == {"editar": True, "confirmar_estado": False}
    assert leer(s, pid, "", "adm_a").json()["permisos"] == {"editar": True, "confirmar_estado": True}


def test_administrador_de_otro_proyecto_recibe_404_igual_que_un_id_inexistente(srv_acceso):
    s = srv_acceso
    pid = nuevo(s)
    for ruta in ("", "/revisiones", "/propuesta"):
        ajeno = leer(s, pid, ruta, "adm_b")
        inexistente = leer(s, "proj_1900000999_zzzzzz", ruta, "adm_a")
        invalido = leer(s, "no-es-un-id", ruta, "adm_a")
        assert ajeno.status_code == inexistente.status_code == invalido.status_code == 404
        assert ajeno.json() == inexistente.json() == invalido.json() == NO_ENCONTRADA
    cuerpo = {"base_rev": 0, "cambios": campos({"instalacion.planta": "Pilar"})}
    ajeno = guardar(s, pid, cuerpo, usuario="adm_b")
    assert ajeno.status_code == 404 and ajeno.json() == NO_ENCONTRADA
    assert guardar(s, "proj_1900000999_zzzzzz", cuerpo).json() == NO_ENCONTRADA
    assert revisiones_en_base(s, pid) == []


def test_con_acceso_al_proyecto_a_no_se_toca_el_b_ni_adivinando_ids(srv_acceso):
    s = srv_acceso
    sembrar_usuario(s.db_path, "adm_c", "admin")
    pa, pb = nuevo(s, miembros=("adm_c",)), nuevo(s, miembros=("adm_a",))
    secreto = "Planta-solo-de-B-" + "".join(random.choices(string.ascii_lowercase, k=8))
    alta(s, pb, instalacion__planta=secreto)
    for ruta in ("", "/revisiones", "/propuesta"):
        r = leer(s, pb, ruta, "adm_c")
        assert r.status_code == 404 and r.json() == NO_ENCONTRADA and secreto not in r.text
    # escribir en B: por la URL de B, y por la URL de A con el id de B en el cuerpo
    assert guardar(s, pb, {"base_rev": 1, "motivo": MOTIVO, "cambios": campos({"instalacion.area": "Intruso"})},
                   usuario="adm_c").status_code == 404
    r = guardar(s, pa, {"base_rev": 0, "project_id": pb, "cambios": campos({"instalacion.area": "Intruso"})}, usuario="adm_c")
    assert r.status_code == 400
    assert [x["rev"] for x in revisiones_en_base(s, pb)] == [1] and revisiones_en_base(s, pa) == []
    # lo que se guarda en A queda en A: ni aparece en B
    assert guardar(s, pa, {"base_rev": 0, "cambios": campos({"instalacion.area": "Area de A"})}, usuario="adm_c").status_code == 200
    g_b = leer(s, pb, "", "adm_a")
    assert secreto in g_b.text and "Area de A" not in g_b.text
    assert "Area de A" not in leer(s, pb, "/revisiones", "adm_a").text


def test_el_nombre_del_superadministrador_no_se_ve_para_los_demas(srv_acceso):
    s = srv_acceso
    pid = nuevo(s)
    r = guardar(s, pid, {"base_rev": 0, "cambios": campos({"instalacion.planta": "Pilar"})}, usuario="sa")
    assert r.status_code == 200
    visto_por_adm = leer(s, pid, "", "adm_a").json()
    assert dato(visto_por_adm["ficha"], "instalacion", "planta")["origen"]["por"] is None
    assert leer(s, pid, "/revisiones", "adm_a").json()["revisiones"][0]["autor"] is None
    assert '"sa"' not in json.dumps(visto_por_adm)
    assert dato(leer(s, pid, "", "sa").json()["ficha"], "instalacion", "planta")["origen"]["por"] == "sa"
    assert leer(s, pid, "/revisiones", "sa").json()["revisiones"][0]["autor"] == "sa"


# ------------------------------------------------------------------ Firmas
def _agregar_doc(s, pid, tipo, codigo, json_data=None):
    con = _con(s.db_path)
    try:
        _insertar(con, "documents", {
            "id": f"{pid}_{codigo}", "project_id": pid, "doc_type": tipo, "code": codigo, "title": codigo,
            "version": 1, "rev": 1, "status": "draft", "json_data": json_data or json.dumps({"docType": tipo}),
            "created_by": "seed", "created_at": time.time(), "updated_at": time.time()})
        con.commit()
    finally:
        con.close()


def _confirmar(s, pid, base_rev, usuario="adm_a"):
    return guardar(s, pid, {"base_rev": base_rev, "motivo": MOTIVO, "confirmar_estado": "vigente"}, usuario=usuario)


def test_vigente_se_confirma_solo_con_un_vsr_sellado(srv_firmas, firmas):
    s = srv_firmas
    pid = nuevo(s)
    _agregar_doc(s, pid, "VSR", "VSR-001")
    alta(s, pid, instalacion__planta="Pilar")
    # VSR todavia en revision: ni se propone ni se confirma
    firmas.docs[pid] = [doc("VSR")]
    g = leer(s, pid).json()
    assert g["estado"] == {"valor": "en_validacion", "propuesta": None, "puede_confirmar": False}
    r = _confirmar(s, pid, 1)
    assert r.status_code == 409 and r.json()["reason"] == "vsr_no_sellado"
    assert len(revisiones_en_base(s, pid)) == 1
    # VSR sellado
    firmas.docs[pid] = [sellado("VSR")]
    g = leer(s, pid).json()
    assert g["estado"]["propuesta"]["valor"] == "vigente" and g["estado"]["puede_confirmar"] is True
    r = _confirmar(s, pid, 1)
    assert r.status_code == 200 and r.json() == {"ok": True, "rev": 2}
    g2 = leer(s, pid).json()
    assert g2["estado"]["valor"] == "vigente" and g2["estado"]["propuesta"] is None and g2["estado"]["puede_confirmar"] is False
    org = dato(g2["ficha"], "mantenimiento", "estado_validado")["origen"]
    assert org["tipo"] == "documento" and org["por"] == "adm_a" and org["ref"].startswith("VSR sellado en Omega")
    assert leer(s, pid, "/revisiones").json()["revisiones"][0]["campos_cambiados"] == ["mantenimiento.estado_validado"]
    # una segunda confirmacion no repite nada
    r = _confirmar(s, pid, 2)
    assert r.status_code == 409 and r.json()["reason"] == "ya_vigente" and len(revisiones_en_base(s, pid)) == 2
    # auditoria: la revision y la confirmacion, sin valores
    [guardada] = [a for a in auditoria(s, "ficha_guardada", pid) if a["detail"].startswith("Revisión 2.")]
    assert "mantenimiento.estado_validado" in guardada["detail"]
    assert [a["detail"] for a in auditoria(s, "ficha_estado_confirmado", pid)] == ["Revisión 2. Estado: vigente."]


def test_firmas_caida_nunca_confirma_y_la_ficha_igual_abre(srv_firmas, firmas):
    s = srv_firmas
    pid = nuevo(s)
    _agregar_doc(s, pid, "VSR", "VSR-001")
    firmas.docs[pid] = [sellado("VSR")]
    assert leer(s, pid).json()["estado"]["propuesta"]["valor"] == "vigente"
    firmas.modo = "500"
    time.sleep(0.05)
    r = leer(s, pid)
    j = r.json()
    assert r.status_code == 200 and j["firmas"]["disponible"] is False and "sin_firmas" in j["avisos"]
    assert j["estado"] == {"valor": "en_validacion", "propuesta": None, "puede_confirmar": False}
    assert j["avisos"].count("sin_firmas") == 1
    c = _confirmar(s, pid, 0)
    assert c.status_code == 409 and c.json()["reason"] == "firmas_no_disponible"
    assert revisiones_en_base(s, pid) == []
    # tambien sobre una ficha ya guardada
    firmas.modo = "ok"
    time.sleep(0.05)
    alta(s, pid, instalacion__planta="Pilar")
    firmas.modo = "basura"
    time.sleep(0.05)
    assert _confirmar(s, pid, 1).json()["reason"] == "firmas_no_disponible"
    assert dato(leer(s, pid).json()["ficha"], "mantenimiento", "estado_validado")["valor"] == "en_validacion"
    assert len(revisiones_en_base(s, pid)) == 1


def test_dos_vsr_no_permiten_confirmar(srv_firmas, firmas):
    s = srv_firmas
    pid = nuevo(s)
    _agregar_doc(s, pid, "VSR", "VSR-001")
    _agregar_doc(s, pid, "VSR", "VSR-002")
    firmas.docs[pid] = [sellado("VSR")]
    j = leer(s, pid).json()
    assert "varios_vsr" in j["avisos"]
    assert j["estado"] == {"valor": "en_validacion", "propuesta": None, "puede_confirmar": False}
    r = _confirmar(s, pid, 0)
    assert r.status_code == 409 and r.json()["reason"] == "vsr_no_sellado"
    assert revisiones_en_base(s, pid) == []


def test_un_estado_vigente_guardado_vuelve_a_en_validacion_si_firmas_dice_que_ya_no_esta_sellado(srv_firmas, firmas):
    s = srv_firmas
    pid = nuevo(s)
    _agregar_doc(s, pid, "VSR", "VSR-001")
    firmas.docs[pid] = [sellado("VSR")]
    assert _confirmar(s, pid, 0).json() == {"ok": True, "rev": 1}
    assert leer(s, pid).json()["estado"]["valor"] == "vigente"
    # Firmas lo reabre: la ficha lo dice y no sigue «vigente»
    firmas.docs[pid] = [doc("VSR")]
    time.sleep(0.05)
    j = leer(s, pid).json()
    assert j["estado"]["valor"] == "en_validacion" and "vsr_ya_no_sellado" in j["avisos"]
    assert dato(j["ficha"], "mantenimiento", "estado_validado")["valor"] == "en_validacion"
    # Firmas caida: no hay motivo para quitar lo confirmado (y se avisa que falta el dato)
    firmas.modo = "500"
    time.sleep(0.05)
    j = leer(s, pid).json()
    assert j["estado"]["valor"] == "vigente" and "sin_firmas" in j["avisos"] and j["firmas"]["disponible"] is False


def test_confirmar_estado_solo_administrador(srv_firmas, firmas):
    s = srv_firmas
    pid = nuevo(s)
    _agregar_doc(s, pid, "VSR", "VSR-001")
    firmas.docs[pid] = [sellado("VSR")]
    sa = _confirmar(s, pid, 0, usuario="sa")
    assert sa.status_code == 403 and sa.json()["reason"] == "superadmin_sin_tareas"     # edita, pero no confirma
    for u, estado in (("ana_a", 403), ("aud_a", 403), ("cli_a", 401), ("adm_b", 404)):
        assert _confirmar(s, pid, 0, usuario=u).status_code == estado, u
    assert revisiones_en_base(s, pid) == []
    assert _confirmar(s, pid, 0, usuario="adm_a").json() == {"ok": True, "rev": 1}


def test_documentos_aprobados_proponen_criticidad_y_roles(srv_firmas, firmas):
    s = srv_firmas
    pid = nuevo(s)
    con = _con(s.db_path)
    try:
        con.execute("UPDATE documents SET json_data = ? WHERE project_id = ? AND doc_type = 'URS'",
                    ((FIX / "urs-drp-sis-001.json").read_text(encoding="utf-8"), pid))
        con.commit()
    finally:
        con.close()
    _agregar_doc(s, pid, "HLRA", "HLRA-DRP-SIS-001", (FIX / "hlra-drp-sis-001.json").read_text(encoding="utf-8"))
    firmas.docs[pid] = [sellado("HLRA"), sellado("URS")]
    j = leer(s, pid).json()
    crit = dato(j["ficha"], "identificacion", "criticidad_gxp")
    assert crit["valor"] == "baja" and crit["origen"]["tipo"] == "documento"
    roles = j["ficha"]["listas"]["roles_usuarios"]
    assert [r["datos"]["rol"] for r in roles] == ["Usuario Final", "Auditor QA", "Administrador", "Gerente"]
    assert all(r["origen"]["tipo"] == "documento" for r in roles)
    assert {d["tipo"]: d["estado_firma"] for d in j["documentos"]}["HLRA"] == "aprobado"
    # con Firmas caida, ninguno de los dos datos se propone
    firmas.modo = "500"
    time.sleep(0.05)
    caido = leer(s, pid).json()
    assert dato(caido["ficha"], "identificacion", "criticidad_gxp")["valor"] is None
    assert dato(caido["ficha"], "identificacion", "criticidad_gxp")["origen"]["tipo"] == "pendiente"
    assert caido["ficha"]["listas"]["roles_usuarios"] == [] and "sin_firmas" in caido["avisos"]


# ------------------------------------------------------------------ texto libre fuera de logs, auditoria y URLs
def test_el_texto_libre_no_aparece_en_auditoria_log_ni_urls(srv_canario):
    s = srv_canario
    pid = nuevo(s)
    r0 = ses(s, "adm_a").get(url(s, pid), timeout=30)             # el cliente no manda nada de texto en la URL
    assert r0.status_code == 200
    # 1) un cuerpo INVALIDO que lleva el canario en el valor, en una clave, en el motivo y en la lista
    invalidos = [
        {"base_rev": 0, "motivo": f"Motivo {CANARIO} para el cambio.",
         "cambios": campos({"instalacion.alojamiento": f"luna {CANARIO}"})},
        {"base_rev": 0, "cambios": campos({f"instalacion.{CANARIO}": "x"})},
        {"base_rev": 0, f"clave_{CANARIO}": 1},
        {"base_rev": 0, "cambios": {"listas": {"procesos": [{"id": None, "datos": {"nombre": f"P {CANARIO}", "gxp": "tal vez"}}]}}},
        {"base_rev": f"{CANARIO}"},
    ]
    for cuerpo in invalidos:
        r = guardar(s, pid, cuerpo)
        assert r.status_code == 400, r.text
        assert CANARIO not in r.text                      # ni el error lo repite
    assert guardar_crudo(s, pid, '{"base_rev": 0, "x": "' + CANARIO + '", ').status_code == 400   # JSON roto con canario
    assert guardar_crudo(s, pid, '{"base_rev": 0, "motivo": "' + CANARIO + '", "motivo": "b"}').status_code == 400
    assert revisiones_en_base(s, pid) == []
    # 2) un cuerpo VALIDO con el canario en motivo, valores y lista
    alta(s, pid, instalacion__planta="Pilar")
    valido = {"base_rev": 1, "motivo": f"Motivo {CANARIO} para el cambio.",
              "cambios": {"campos": {"proveedor.razon_social": {"valor": f"Proveedor {CANARIO}"},
                                     "ia.detalle": {"valor": f"Detalle {CANARIO}"}},
                          "listas": {"procesos": [{"id": None, "datos": {"nombre": f"Proceso {CANARIO}"}}]}}}
    r = guardar(s, pid, valido)
    assert r.status_code == 200 and r.json() == {"ok": True, "rev": 2}
    # 3) ni auditoria, ni log del servidor, ni ninguna URL que se pidio
    assert CANARIO not in tabla_audit(s)
    salida = s.output()
    assert CANARIO not in salida
    assert f"POST /api/projects/{pid}/ficha" in salida          # el registro si captura cada pedido (y no trae el canario)
    assert URLS_PEDIDAS and all(CANARIO not in u for u in URLS_PEDIDAS)
    detalle = auditoria(s, "ficha_guardada", pid)[-1]["detail"]
    assert "proveedor.razon_social" in detalle and "ia.detalle" in detalle and "lista:procesos" in detalle
    assert re.search(r"Motivo: \d+ caracteres", detalle) and re.search(r"Huella [0-9a-f]{12}\.", detalle)
    assert detalle.startswith("Revisión 2. Campos: ")
    # el dato si vuelve a quien lo pide (y es el unico lugar)
    assert CANARIO in leer(s, pid).text and CANARIO in leer(s, pid, "/revisiones").text


def test_la_consulta_de_la_url_no_llega_al_registro_del_servidor(srv_canario):
    s = srv_canario
    pid = nuevo(s)
    r = ses(s, "adm_a").get(f"{s.base}/api/projects/{pid}/ficha?x={CANARIO}", timeout=30)
    assert r.status_code == 200
    assert CANARIO not in s.output() and CANARIO not in tabla_audit(s)


def test_el_codigo_cliente_de_la_ficha_no_manda_texto_en_la_url():
    if not UI_FICHA.exists():
        pytest.skip("la pantalla de la ficha (ui/screens/ficha.js) se escribe en una tarea posterior")
    fuente = UI_FICHA.read_text(encoding="utf-8")
    for m in re.finditer(r"""(['"`])(/api/projects/[^'"`]*ficha[^'"`]*)\1""", fuente):
        assert "?" not in m.group(2) and "${" not in m.group(2).split("/ficha", 1)[1], m.group(2)
    # las unicas construcciones de URL de la API: la base sin parametros y su sufijo /revisiones
    assert re.findall(r"""['"`](/api/[^'"`]*)['"`]""", fuente) == ["/api/projects/"]
    assert "'/ficha'" in fuente and "encodeURIComponent(ctx.proyectoId)" in fuente
    llamadas = re.findall(r"\bapi\(([^,)]*)", fuente)
    assert llamadas and all(x.strip() in ("base", "base + '/revisiones'") for x in llamadas), llamadas
    assert "`" not in "".join(llamadas) and "?" not in "".join(llamadas)
    assert "localStorage" not in fuente and "sessionStorage" not in fuente


def test_claves_con_nul_o_sustitutos_que_colapsarian_al_sanear_se_rechazan(srv):
    pid = nuevo(srv)
    colapsa = ('{"base_rev": 0, "cambios": {"campos": {"instalacion.planta\\u0000": {"valor": "a"}, '
               '"instalacion.planta": {"valor": "b"}}}}')
    solo_nul = '{"base_rev": 0, "cambios": {"campos": {"instalacion.planta\\u0000": {"valor": "a"}}}}'
    sustituto = '{"base_rev": 0, "cambios": {"campos": {"instalacion.planta\\ud800": {"valor": "a"}}}}'
    for crudo in (colapsa, solo_nul, sustituto):
        assert guardar_crudo(srv, pid, crudo).status_code == 400, crudo
    assert revisiones_en_base(srv, pid) == []


def test_con_base_vieja_la_confirmacion_no_llama_a_firmas(srv_firmas, firmas):
    s = srv_firmas
    pid = nuevo(s)
    _agregar_doc(s, pid, "VSR", "VSR-001")
    firmas.docs[pid] = [sellado("VSR")]
    alta(s, pid, instalacion__planta="Pilar")
    antes = len(firmas.calls)
    r = _confirmar(s, pid, 0)                       # la revision actual es 1: la base 0 es vieja
    assert r.status_code == 409 and r.json()["reason"] == "revision_cambio" and r.json()["rev_actual"] == 1
    assert len(firmas.calls) == antes
    assert len(revisiones_en_base(s, pid)) == 1


def test_un_proyecto_eliminado_responde_el_mismo_404_que_uno_ajeno(srv_acceso):
    """En el modelo no hay «archivado»: un proyecto que dejo de existir es lo unico que el usuario ya no puede ver."""
    s = srv_acceso
    pid, otro = nuevo(s), nuevo(s, miembros=("adm_b",))
    alta(s, pid, instalacion__planta="Pilar")
    con = _con(s.db_path)
    try:
        con.execute("DELETE FROM ficha_revisiones WHERE project_id = ?", (pid,))
        con.execute("DELETE FROM project_access WHERE project_id = ?", (pid,))
        con.execute("DELETE FROM projects WHERE id = ?", (pid,))
        con.commit()
    finally:
        con.close()
    for ruta in ("", "/revisiones", "/propuesta"):
        for u in ("adm_a", "sa"):
            r = leer(s, pid, ruta, u)
            assert r.status_code == 404 and r.json() == NO_ENCONTRADA and r.json() == leer(s, otro, ruta, "adm_a").json(), (ruta, u)
    r = guardar(s, pid, {"base_rev": 0, "cambios": campos({"instalacion.planta": "x"})})
    assert r.status_code == 404 and r.json() == NO_ENCONTRADA


# ------------------------------------------------------------------ auditoria
def test_la_auditoria_lleva_claves_cantidades_y_huella_pero_nunca_valores(srv_acceso):
    s = srv_acceso
    pid = nuevo(s)
    alta(s, pid, instalacion__planta="Pilar", ia__detalle="algo muy particular")
    [a] = auditoria(s, "ficha_guardada", pid)
    assert a["username"] == "adm_a" and a["project_id"] == pid
    assert a["detail"].startswith("Revisión 1. Campos: ") and "instalacion.planta" in a["detail"]
    assert "ia.detalle" in a["detail"] and re.search(r"Motivo: 27 caracteres\. Huella [0-9a-f]{12}\.$", a["detail"])
    assert "Pilar" not in a["detail"] and "algo muy particular" not in a["detail"]
    assert auditoria(srv_acceso, "ficha_estado_confirmado", pid) == []


def _armar_falla_de_auditoria(s, fallos):
    """Las proximas `fallos` escrituras de la auditoria de la ficha fallan (RAISE(FAIL) conserva el descuento del contador)."""
    con = sqlite3.connect(s.db_path)
    try:
        con.executescript(
            "DROP TRIGGER IF EXISTS falla_auditoria; CREATE TABLE IF NOT EXISTS falla_n (n INTEGER); DELETE FROM falla_n;")
        con.execute("INSERT INTO falla_n VALUES (?)", (fallos,))
        con.executescript(
            "CREATE TRIGGER falla_auditoria BEFORE INSERT ON audit_events WHEN NEW.action = 'ficha_guardada' "
            "AND (SELECT n FROM falla_n) > 0 BEGIN UPDATE falla_n SET n = n - 1; SELECT RAISE(FAIL, 'auditoria caida'); END;")
        con.commit()
    finally:
        con.close()


def test_si_la_auditoria_falla_una_vez_se_reintenta_y_la_respuesta_es_normal(srv_auditoria):
    s = srv_auditoria
    pid = nuevo(s)
    _armar_falla_de_auditoria(s, 1)
    r = guardar(s, pid, {"base_rev": 0, "cambios": campos({"instalacion.planta": "Pilar"})})
    assert r.status_code == 200 and r.json() == {"ok": True, "rev": 1}
    assert len(auditoria(s, "ficha_guardada", pid)) == 1


def test_si_la_auditoria_falla_dos_veces_responde_200_con_auditoria_pendiente_y_la_revision_existe(srv_auditoria):
    s = srv_auditoria
    pid = nuevo(s)
    _armar_falla_de_auditoria(s, 2)
    r = guardar(s, pid, {"base_rev": 0, "cambios": campos({"instalacion.planta": f"Pilar {CANARIO}"})})
    assert r.status_code == 200 and r.json() == {"ok": True, "rev": 1, "auditoria_pendiente": True}
    assert [x["rev"] for x in revisiones_en_base(s, pid)] == [1]            # la revision es el registro completo
    assert auditoria(s, "ficha_guardada", pid) == []
    salida = s.output()
    linea = next(l for l in salida.splitlines() if "auditoria pendiente" in l and pid in l)
    assert f"project_id={pid}" in linea and "rev=1" in linea and "usuario=adm_a" in linea and "accion=ficha_guardada" in linea
    assert CANARIO not in salida and "Traceback" not in salida
    assert leer(s, pid).status_code == 200
    _armar_falla_de_auditoria(s, 0)


# ------------------------------------------------------------------ catalogo de acciones
def test_las_tres_acciones_nuevas_estan_en_el_catalogo():
    import server
    assert {"ver_ficha", "editar_ficha", "confirmar_estado_ficha"} <= server.ACCIONES_PROYECTO
    assert "confirmar_estado_ficha" not in server._ACCIONES_SUPERADMIN
    assert {"ver_ficha", "editar_ficha"} <= server._ACCIONES_SUPERADMIN
    assert "ver_ficha" in server._ACCIONES_POR_ROL["analyst"] and "editar_ficha" not in server._ACCIONES_POR_ROL["analyst"]
    assert not {"ver_ficha", "editar_ficha", "confirmar_estado_ficha"} & server._ACCIONES_POR_ROL["auditor"]


# ------------------------------------------------------------------ borrar el proyecto
def test_borrar_el_proyecto_borra_sus_revisiones_y_la_auditoria_las_cuenta_sin_contenido(srv_borrado):
    s = srv_borrado
    pid = nuevo(s)
    alta(s, pid, instalacion__planta=CANARIO)
    r = guardar(s, pid, {"base_rev": 1, "motivo": MOTIVO, "cambios": campos({"instalacion.area": "Sala 2"})})
    assert r.status_code == 200 and r.json()["rev"] == 2, r.text
    assert len(revisiones_en_base(s, pid)) == 2
    d = _ok_no_429(ses(s, "sa").delete(f"{s.base}/api/projects/{pid}", timeout=30))
    assert d.status_code == 200, d.text
    assert revisiones_en_base(s, pid) == []
    [a] = sql(s, "SELECT detail FROM audit_events WHERE action = 'project_delete' AND detail LIKE ?", (f"%{pid}%",))
    assert "2 revisiones de la ficha" in a["detail"]
    assert CANARIO not in a["detail"] and "Sala 2" not in a["detail"] and MOTIVO not in a["detail"]


# ------------------------------------------------------------------ alta ampliada
IA_CLAVES = ("ia.incluye_ia", "ia.decide_gxp", "ia.cambia_con_uso", "ia.desactivable")


def _fuente_alta(valor):
    return {"valor": valor, "fuente": {"tipo": "declarado", "ref": "Alta del proyecto"}}


def test_alta_con_los_campos_nuevos_y_las_cuatro_preguntas_de_ia(srv):
    pid = nuevo(srv)
    cambios = {"instalacion.planta": "Pilar", "instalacion.area": "Sala 2", "proveedor.razon_social": "Proveedor Ejemplo",
               "instalacion.alojamiento": "nube_proveedor", "responsables.dueno_proceso": "M. Ríos",
               "responsables.dueno_sistema": "L. Paz", "identificacion.version_sistema": "2.1",
               "ia.incluye_ia": "si", "ia.decide_gxp": "no", "ia.cambia_con_uso": "no_se", "ia.desactivable": "si"}
    r = guardar(srv, pid, {"base_rev": 0, "motivo": "Alta del proyecto", "cambios": {"campos": {k: _fuente_alta(v) for k, v in cambios.items()}}})
    assert r.status_code == 200 and r.json() == {"ok": True, "rev": 1}, r.text
    g = leer(srv, pid).json()
    for clave, valor in cambios.items():
        a, k = clave.split(".")
        d = dato(g["ficha"], a, k)
        assert d["valor"] == valor and d["origen"]["tipo"] == "declarado" and d["origen"]["ref"] == "Alta del proyecto"
        assert d["origen"]["por"] == "adm_a"
    [r1] = revisiones_en_base(srv, pid)
    assert r1["motivo"] == "Alta del proyecto"


@pytest.mark.parametrize("clave", IA_CLAVES)
def test_las_preguntas_de_ia_rechazan_cualquier_valor_fuera_de_si_no_no_se(srv, clave):
    pid = nuevo(srv)
    for malo in ("quizas", "Sí", "SI", True, 1):
        r = guardar(srv, pid, {"base_rev": 0, "cambios": {"campos": {clave: _fuente_alta(malo)}}})
        assert r.status_code == 400 and r.json()["ok"] is False and r.json()["campo"] == clave, (malo, r.text)
    assert revisiones_en_base(srv, pid) == []


def test_un_alta_sobre_un_proyecto_que_ya_tiene_revision_es_409(srv):
    pid = nuevo(srv)
    alta(srv, pid, instalacion__planta="Pilar")
    r = guardar(srv, pid, {"base_rev": 0, "cambios": {"campos": {"instalacion.area": _fuente_alta("Sala 2")}}})
    assert r.status_code == 409 and r.json()["reason"] == "revision_cambio", r.text
    assert len(revisiones_en_base(srv, pid)) == 1


# ------------------------------------------------------------------ fuente verificada (documento / prueba)
def _caso(s, pid, test_id):
    con = _con(s.db_path)
    try:
        _insertar(con, "test_executions", {"id": f"{pid}_{test_id}", "project_id": pid, "test_id": test_id,
                                           "status": "pass", "notes": "n", "observations": "o", "evidence_ids": "[]",
                                           "finalized": 0, "executed_by": "seed", "executed_at": time.time(),
                                           "updated_at": time.time()})
        con.commit()
    finally:
        con.close()


def _con_fuente(clave, valor, tipo, ref):
    return {"cambios": {"campos": {clave: {"valor": valor, "fuente": {"tipo": tipo, "ref": ref}}}}}


def _g(s, pid, cuerpo, base=0):
    return guardar(s, pid, dict(cuerpo, base_rev=base, motivo=MOTIVO))


def test_fuente_prueba_existente_pasa_e_inexistente_es_400_sin_repetir_lo_tipeado(srv_fuentes):
    s = srv_fuentes
    pid = nuevo(s)
    _caso(s, pid, "TC-OQ-001")
    malo = _g(s, pid, _con_fuente("instalacion.planta", "Pilar", "prueba", "TC-OQ-077"))
    assert malo.status_code == 400 and malo.json()["ok"] is False and malo.json()["campo"] == "instalacion.planta"
    assert "TC-OQ-077" not in malo.text and revisiones_en_base(s, pid) == []
    assert malo.json()["error"] == "La prueba indicada no tiene ejecución registrada en este proyecto."
    assert "casos_prueba" in leer(s, pid).json() and "TC-OQ-001" in leer(s, pid).json()["casos_prueba"]
    ok = _g(s, pid, _con_fuente("instalacion.planta", "Pilar", "prueba", " TC-OQ-001 "))
    assert ok.status_code == 200, ok.text


def test_fuente_documento_del_proyecto_con_detalle_pasa_y_prefijo_enganoso_es_400(srv_fuentes):
    s = srv_fuentes
    pid = nuevo(s)
    r = _g(s, pid, _con_fuente("instalacion.planta", "Pilar", "documento", "URS-0011"))
    assert r.status_code == 400 and r.json()["campo"] == "instalacion.planta" and "Documentos del cliente" in r.json()["error"]
    assert "URS-0011" not in r.text
    r = _g(s, pid, _con_fuente("instalacion.planta", "Pilar", "documento", "URS-001abc"))
    assert r.status_code == 400
    r = _g(s, pid, _con_fuente("instalacion.planta", "Pilar", "documento", "SOP-9, p. 3"))
    assert r.status_code == 400 and revisiones_en_base(s, pid) == []
    r = _g(s, pid, _con_fuente("instalacion.planta", "Pilar", "documento", " urs-001, p. 7 "))
    assert r.status_code == 200, r.text
    d = dato(leer(s, pid).json()["ficha"], "instalacion", "planta")
    assert d["origen"]["tipo"] == "documento" and d["origen"]["ref"] == "urs-001, p. 7"


def test_fuente_documento_del_cliente_cargado_en_el_mismo_guardado_pasa(srv_fuentes):
    s = srv_fuentes
    pid = nuevo(s)
    fila = {"id": None, "datos": {"codigo": "MAN-12", "titulo": "Manual"}, "fuente": {"tipo": "declarado", "ref": "Cliente"}}
    cuerpo = {"cambios": {"campos": {"instalacion.planta": {"valor": "Pilar", "fuente": {"tipo": "documento", "ref": "MAN-12 p. 4"}}},
                          "listas": {"documentos_cliente": [fila]}}}
    r = _g(s, pid, cuerpo)
    assert r.status_code == 200, r.text
    # ya guardado, tambien vale en un guardado posterior
    r = _g(s, pid, _con_fuente("instalacion.area", "Sala", "documento", "MAN-12"), base=1)
    assert r.status_code == 200, r.text
    # una fila quitada en el mismo guardado ya no presta su codigo
    r = _g(s, pid, {"cambios": {"campos": {"instalacion.area": {"valor": "Sala 2", "fuente": {"tipo": "documento", "ref": "MAN-12"}}},
                                "listas": {"documentos_cliente": []}}}, base=2)
    assert r.status_code == 400 and r.json()["campo"] == "instalacion.area"


def test_un_proyecto_ajeno_no_presta_sus_codigos_ni_sus_casos(srv_fuentes):
    s = srv_fuentes
    a, b = nuevo(s), nuevo(s)
    _caso(s, a, "TC-PQ-009")
    con = _con(s.db_path)
    try:
        con.execute("UPDATE documents SET code = ? WHERE project_id = ? AND doc_type = 'URS'", ("URS-ZZ-777", a))
        con.commit()
    finally:
        con.close()
    assert _g(s, b, _con_fuente("instalacion.planta", "Pilar", "prueba", "TC-PQ-009")).status_code == 400
    assert _g(s, b, _con_fuente("instalacion.planta", "Pilar", "documento", "URS-ZZ-777")).status_code == 400
    assert _g(s, a, _con_fuente("instalacion.planta", "Pilar", "documento", "URS-ZZ-777")).status_code == 200


def test_solo_se_verifica_la_fuente_de_lo_que_cambia_y_el_alta_declarada_no_se_afecta(srv_fuentes):
    s = srv_fuentes
    pid = nuevo(s)
    r = guardar(s, pid, {"base_rev": 0, "motivo": "Alta del proyecto", "cambios": {"campos": {"instalacion.planta": _fuente_alta("Pilar")}}})
    assert r.status_code == 200, r.text
    # una revision vieja con fuente que hoy no se podria verificar se conserva intacta si el dato no cambia
    con = _con(s.db_path)
    try:
        fila = con.execute("SELECT datos_json FROM ficha_revisiones WHERE project_id = ? AND rev = 1", (pid,)).fetchone()
        datos = json.loads(fila["datos_json"] if hasattr(fila, "keys") else fila[0])
        datos["areas"]["instalacion"]["planta"]["origen"] = {"tipo": "documento", "ref": "Libre sin codigo", "por": "x", "en": 1.0}
        con.execute("UPDATE ficha_revisiones SET datos_json = ? WHERE project_id = ? AND rev = 1", (json.dumps(datos), pid))
        con.commit()
    finally:
        con.close()
    r = _g(s, pid, {"cambios": {"campos": {"instalacion.planta": {"valor": "Pilar", "fuente": {"tipo": "documento", "ref": "Libre sin codigo"}},
                                           "instalacion.area": {"valor": "Sala", "fuente": {"tipo": "declarado", "ref": "Cliente"}}}}}, base=1)
    assert r.status_code == 200, r.text
    d = dato(leer(s, pid).json()["ficha"], "instalacion", "planta")
    assert d["origen"]["ref"] == "Libre sin codigo"


# ------------------------------------------------------------------ una lectura del snapshot y una consulta a Firmas por pedido
class _DbContador:
    """Envoltorio de una base SQLite que cuenta las consultas que leen el snapshot del proyecto."""

    def __init__(self, con):
        self._con = con
        self.lecturas_snapshot = 0

    def execute(self, sql, params=()):
        if "snapshot_json" in sql:
            self.lecturas_snapshot += 1
        return self._con.execute(sql, params)


def _base_en_memoria():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript("""
        CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT, system_name TEXT, system_type TEXT, cliente TEXT, code TEXT,
            snapshot_json TEXT, gamp_category TEXT, gamp_origen TEXT, gamp_decidida_por TEXT, gamp_decidida_en TEXT);
        CREATE TABLE documents (id TEXT PRIMARY KEY, project_id TEXT, doc_type TEXT, code TEXT, title TEXT, version INTEGER,
            rev INTEGER, json_data TEXT);
        CREATE TABLE test_executions (id TEXT PRIMARY KEY, project_id TEXT, test_id TEXT, status TEXT, finalized INTEGER);
        INSERT INTO projects (id, name, system_name, system_type, cliente, code, snapshot_json)
            VALUES ('p1', 'P', 'S', 'T', 'C', 'X-1', '{"systemInfo": {"categoriaGamp": "4"}}');
        INSERT INTO documents VALUES ('d1', 'p1', 'URS', 'URS-001', 'URS', 1, 1, NULL);
        INSERT INTO test_executions VALUES ('e1', 'p1', 'TC-OQ-001', 'pass', 0);
    """)
    return con


def test_reunir_lee_una_vez_el_snapshot_y_consulta_una_vez_a_firmas_sin_cache_entre_pedidos(monkeypatch):
    import server
    llamadas = []

    def firmas_doble(proj_id, fresh=False):
        llamadas.append(proj_id)
        return {"URS": {"estado": "aprobado", "sealed_at": "2026-01-01T00:00:00Z", "signers_total": 1, "signers_signed": 1}}

    monkeypatch.setattr(server, "_firma_remoto", firmas_doble)
    monkeypatch.setattr(server, "_bridge_get_sealed_signers", lambda proj_id: [])
    monkeypatch.setattr(server, "_HAS_PROJECT_CODE", True)
    db = _DbContador(_base_en_memoria())
    entrada = server.SyncHandler._ficha_reunir(None, db, "p1")
    assert llamadas == ["p1"] and db.lecturas_snapshot == 1
    assert entrada["firmas"]["disponible"] is True and entrada["firmas"]["documentos"]["URS"]["estado"] == "aprobado"
    assert entrada["categoria"]["vigente"] is not None
    server.SyncHandler._ficha_reunir(None, db, "p1")        # otro pedido: vuelve a leer y a consultar (nada se guarda entre pedidos)
    assert llamadas == ["p1", "p1"] and db.lecturas_snapshot == 2


def test_casos_prueba_solo_trae_codigos_que_la_validacion_aceptaria(srv_fuentes):
    s = srv_fuentes
    pid = nuevo(s)          # el proyecto sembrado ya trae un caso «t1», que no tiene forma de codigo de caso
    _caso(s, pid, "TC-IQ-004")
    assert leer(s, pid).json()["casos_prueba"] == ["TC-IQ-004"]


# ------------------------------------------------------------------ componentes
def test_componentes_por_http_el_codigo_lo_pone_el_servidor_y_no_se_reutiliza(srv):
    pid = nuevo(srv)
    fila = {"id": None, "datos": {"categoria": "software", "tipo": "aplicacion", "nombre": "Aplicacion de prueba"}}
    assert guardar(srv, pid, {"base_rev": 0, "cambios": {"listas": {"componentes": [fila, fila]}}}).status_code == 200
    g = leer(srv, pid).json()["ficha"]["listas"]["componentes"]
    assert [f["datos"]["codigo"] for f in g] == ["COMP-SW-01", "COMP-SW-02"]
    r = guardar(srv, pid, {"base_rev": 1, "motivo": MOTIVO, "cambios": {"listas": {"componentes": []}}})
    assert r.status_code == 200, r.text
    malo = {"id": None, "datos": {"categoria": "software", "codigo": CANARIO}}
    r = guardar(srv, pid, {"base_rev": 2, "motivo": MOTIVO, "cambios": {"listas": {"componentes": [malo]}}})
    assert r.status_code == 400 and r.json()["campo"] == "lista:componentes" and CANARIO not in r.text
    r = guardar(srv, pid, {"base_rev": 2, "motivo": MOTIVO, "cambios": {"listas": {"componentes": [fila]}}})
    assert r.status_code == 200, r.text
    assert [f["datos"]["codigo"] for f in leer(srv, pid).json()["ficha"]["listas"]["componentes"]] == ["COMP-SW-03"]
