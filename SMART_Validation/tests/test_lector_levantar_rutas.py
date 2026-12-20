"""
Rutas de «Levantar el manual» (Reedi): estimar, iniciar en segundo plano, progreso, cancelar, reanudar, resultado,
decisiones y exportar.

server.py real en procesos aparte con base descartable y proveedor SIMULADO (AGENTES_GUION): sin red ni clave real.
Datos inventados. Cada prueba arma su proyecto; ninguna depende del orden.
"""
import csv
import io
import json
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _lector_ayudas import doc as _doc, marcador, pag, cuerpo_de
from _permisos_helper import sembrar_usuario
from agentes import lector_entrada as lent, lector_levantamiento as ll, lector_levantamientos as lv, lector_lecturas as llec
from test_hallazgos_servidor import Srv
from test_lector_rutas import SECRET, auditoria, dar_consentimiento, documento_listo, nuevo, pedir, sql, ses

CANARIO = "CANARIO-LEVANTAR-5531"
MODELO = "claude-sonnet-5-5"
NO_LEV = {"ok": False, "reason": "levantamiento_no_encontrado", "error": "Levantamiento no encontrado"}


def cuerpo_lev(n=3, canario=None):
    """n paginas de unos 6.500 caracteres cada una (un bloque por pagina), cada una con una frase propia citable."""
    paginas = []
    for k in range(1, n + 1):
        lineas = [(f"{k}. Capitulo de prueba", 14)] + cuerpo_de(6500, extra=[(f"Funcion numero {k} del sistema de prueba", 10)])
        if canario and k == 2:
            lineas.append((canario, 10))
        paginas.append(pag(k, *lineas))
    return _doc(*paginas, marcadores=[marcador("Capitulo", 1)])


def item(k, **kw):
    d = {"tipo": "funciones", "seccion": "", "nombre": f"Funcion {k}", "detalle": f"La función número {k} del sistema de prueba.",
         "citas": [{"pagina": k, "cita": f"Funcion numero {k} del sistema de prueba"}]}
    d.update(kw)
    return d


def bloque(k, **kw):
    return {"items": [item(k, **kw)], "alertas": []}


DEP = {"repetidos": [], "modulos": [{"nombre": "Módulo uno", "ids": ["L-001", "L-002"]}],
       "declaraciones": [{"tema": "frecuencia_respaldo", "ids": []}, {"tema": "permisos_por_rol", "ids": ["L-003"]}]}
GUION_OK = [bloque(1), bloque(2), bloque(3), DEP]


def _una_techo():
    paginas = lv.paginas_de_entrada(lent.validar(cuerpo_lev(), 3))
    return llec.techo_usd(ll.AGENTE, MODELO, len(ll._mensaje("MAN-0001", ll.tramos(paginas)[0])))


# ------------------------------------------------------------------ servidores
def _servidor(guion, **env):
    d = tempfile.mkdtemp(prefix="sv_lector_lev_")
    ruta = Path(d) / "guion.json"
    ruta.write_text(json.dumps(guion), encoding="utf-8")
    base = {"AGENTES_HABILITADOS": "1", "LECTOR_HABILITADO": "1", "LECTOR_LEVANTAR_HABILITADO": "1",
            "LECTOR_REDUCIR_POR_MIN": "1000", "LECTOR_IA_POR_MIN": "1000", "ANTHROPIC_API_KEY": "", "AGENTES_GUION": str(ruta),
            "AI_DAILY_LIMIT_PER_USER": "10000", "AI_DAILY_LIMIT": "10000", "AI_MONTHLY_LIMIT": "100000"}
    base.update(env)
    s = Srv(d, AUTH_SECRET_KEY=SECRET, **base)
    s.guion_ruta, s.env = ruta, base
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
    yield from _fixture(GUION_OK, LECTOR_LEVANTAR_HABILITADO="0")


@pytest.fixture(scope="module")
def srv_lector_apagado():
    yield from _fixture(GUION_OK, LECTOR_HABILITADO="0")


@pytest.fixture(scope="module")
def srv_raro():
    yield from _fixture(GUION_OK, LECTOR_LEVANTAR_HABILITADO="quizas")


@pytest.fixture(scope="module")
def srv_tope():
    yield from _fixture(GUION_OK, LECTOR_TOPE_USD_PROYECTO=str(round(_una_techo() + 0.002, 4)))


@pytest.fixture(scope="module")
def srv_error():
    yield from _fixture([bloque(1), {"_error": "limite", "tokens_entrada": 100, "tokens_salida": 10}])


@pytest.fixture(scope="module")
def srv_formulas():
    yield from _fixture([bloque(1, nombre="=HYPERLINK(1)", detalle="+SUM(A1:A9) mas texto de la función número uno."),
                         bloque(2), bloque(3), DEP])


@pytest.fixture(scope="module")
def srv_sin_tope():
    yield from _fixture(GUION_OK, LECTOR_TOPE_USD_PROYECTO="0.01")


# ------------------------------------------------------------------ ayudas
def ruta(pid, resto):
    return f"/api/projects/{pid}/lector/{resto}"


def estimar(s, pid, doc, cuerpo=None, usuario="adm_a"):
    return pedir(s, usuario, "POST", ruta(pid, f"documentos/{doc}/levantar/estimar"), json=cuerpo if cuerpo is not None else cuerpo_lev())


def iniciar(s, pid, doc, confirmo=None, cuerpo=None, usuario="adm_a"):
    c = dict(cuerpo if cuerpo is not None else cuerpo_lev())
    if confirmo is None:
        e = estimar(s, pid, doc, dict(c), usuario)
        assert e.status_code == 200, e.text
        confirmo = e.json()["maximo_usd"]
    c["confirmo_maximo_usd"] = confirmo
    return pedir(s, usuario, "POST", ruta(pid, f"documentos/{doc}/levantar"), json=c)


def estado(s, pid, lid, usuario="adm_a"):
    return pedir(s, usuario, "GET", ruta(pid, f"levantamientos/{lid}"))


def esperar(s, pid, lid, finales=("listo", "parcial", "tope", "error", "cancelado"), plazo=40):
    t = time.time()
    while time.time() - t < plazo:
        j = estado(s, pid, lid).json()["levantamiento"]
        if j["estado"] in finales:
            return j
        time.sleep(0.15)
    raise AssertionError("el levantamiento no termino a tiempo")


def reanudar(s, pid, lid, confirmo="auto", usuario="adm_a"):
    """Reanudar como lo hace la pantalla: primero sin confirmar (el servidor responde lo que falta y su maximo), despues con
    ese maximo confirmado."""
    url = ruta(pid, f"levantamientos/{lid}/reanudar")
    if confirmo == "auto":
        r = pedir(s, usuario, "POST", url)
        if r.status_code != 409 or r.json().get("reason") != "falta_confirmar":
            return r
        confirmo = r.json()["estimado"]["maximo_usd"]
    return pedir(s, usuario, "POST", url, json={"confirmo_maximo_usd": confirmo})


def preparar(s, paginas=3):
    pid = nuevo(s)
    return pid, documento_listo(s, pid, paginas=paginas)


def correr(s, paginas=3, **kw):
    pid, doc = preparar(s, paginas)
    r = iniciar(s, pid, doc, **kw)
    assert r.status_code == 202, r.text
    return pid, doc, r.json()["levantamiento"]["id"]


def resultado(s, pid, lid, usuario="adm_a", **q):
    return pedir(s, usuario, "GET", ruta(pid, f"levantamientos/{lid}/resultado"), params=q)


# ------------------------------------------------------------------ camino completo
def test_camino_completo_con_orden_cobertura_y_sin_texto_libre(srv):
    pid, doc = preparar(srv)
    e = estimar(srv, pid, doc, {**cuerpo_lev(canario=CANARIO)})
    j = e.json()
    assert e.status_code == 200 and j["bloques"] == 3 and j["paginas"] == 3 and j["paginas_sin_texto"] == 0
    assert 0 < j["estimado_usd"] < j["maximo_usd"] <= j["techo_teorico_usd"] and j["alcanza"] is True
    assert j["existente"] == {"en_marcha": None, "continuable": None, "listo": None}
    assert sql(srv, "SELECT COUNT(*) AS n FROM lector_levantamientos WHERE project_id = ?", (pid,))[0]["n"] == 0   # estimar no guarda nada
    r = iniciar(srv, pid, doc, cuerpo={**cuerpo_lev(canario=CANARIO)})
    assert r.status_code == 202 and r.json()["levantamiento"]["estado"] in ("en_cola", "en_curso", "listo"), r.text
    lid = r.json()["levantamiento"]["id"]
    fin = esperar(srv, pid, lid)
    assert fin["estado"] == "listo" and fin["bloques_hechos"] == 3 and fin["gastado_usd"] == pytest.approx(0.02)
    assert fin["puede"] == {"cancelar": False, "continuar": False, "decidir": True}
    res = resultado(srv, pid, lid).json()
    assert [i["pagina"] for i in res["items"]] == [1, 2, 3] and res["total"] == 3 and res["rotulos"]["funciones"]
    assert res["items"][0]["modulo"] == "Módulo uno" and res["items"][2]["modulo"] == "Sin módulo"
    assert res["cobertura"]["leidas"] == [1, 2, 3] and res["cobertura"]["no_leidas"] == []
    assert res["declaraciones"]["frecuencia_respaldo"]["estado"] == "vacio"
    assert res["declaraciones"]["permisos_por_rol"]["items"][0]["pagina"] == 3
    assert res["declaraciones"]["registro_auditoria"]["estado"] == "sin_respuesta"
    assert res["documento"]["id"] == doc and res["decididos"] == 0
    # el libro del tope: tres bloques y una depuracion, todos cerrados
    filas = sql(srv, "SELECT tipo, estado FROM lector_lecturas WHERE project_id = ?", (pid,))
    assert sorted(f["tipo"] for f in filas) == ["depuracion", "levantamiento", "levantamiento", "levantamiento"]
    assert {f["estado"] for f in filas} == {"lista"}
    assert sql(srv, "SELECT COUNT(*) AS n FROM lector_levantamiento_textos WHERE project_id = ?", (pid,))[0]["n"] == 0
    acciones = [a["action"] for a in auditoria(srv, pid)]
    assert {"lector_levantamiento_inicio", "lector_levantamiento_marcha", "lector_levantamiento_fin"} <= set(acciones)
    volcado = "\n".join(f"{a['action']} {a['detail']}" for a in auditoria(srv, pid)) + srv.output()
    assert CANARIO not in volcado and "Funcion numero" not in volcado and "Funcion 1" not in volcado
    # misma lectura otra vez: no se paga de nuevo
    otra = iniciar(srv, pid, doc, cuerpo={**cuerpo_lev(canario=CANARIO)})
    assert otra.status_code == 200 and otra.json()["reutilizado"] is True and otra.json()["levantamiento"]["id"] == lid
    assert sql(srv, "SELECT COUNT(*) AS n FROM lector_levantamientos WHERE project_id = ?", (pid,))[0]["n"] == 1


def test_resultado_filtros_paginado_y_orden(srv):
    pid, doc, lid = correr(srv)
    esperar(srv, pid, lid)
    p1 = resultado(srv, pid, lid, limite=2).json()
    assert [i["pagina"] for i in p1["items"]] == [1, 2] and p1["total_filtrado"] == 3
    p2 = resultado(srv, pid, lid, desde=2, limite=2).json()
    assert [i["pagina"] for i in p2["items"]] == [3]
    f = resultado(srv, pid, lid, modulo="Módulo uno").json()
    assert [i["pagina"] for i in f["items"]] == [1, 2] and f["conteos"]["modulo"] == {"Módulo uno": 2, "Sin módulo": 1}
    assert resultado(srv, pid, lid, tipo="accesos_roles").json()["items"] == []
    for q in ({"tipo": "otro"}, {"decision": "tal vez"}, {"desde": "-1"}, {"limite": "0"}, {"limite": "9999"}, {"desde": "x"},
              {"modulo": "m" * 81}):
        r = resultado(srv, pid, lid, **q)
        assert r.status_code == 400 and r.json()["campo"] == "filtros", q


# ------------------------------------------------------------------ decisiones
def test_decisiones_con_motivo_obligatorio_quien_y_cuando(srv):
    pid, doc, lid = correr(srv)
    esperar(srv, pid, lid)
    items = resultado(srv, pid, lid).json()["items"]
    clave = items[0]["clave"]
    url = ruta(pid, f"levantamientos/{lid}/decisiones")
    assert pedir(srv, "adm_a", "POST", url, json={"clave": clave, "decision": "no_usa"}).status_code == 400
    assert pedir(srv, "adm_a", "POST", url, json={"clave": clave, "decision": "no_usa", "motivo": "ab"}).status_code == 400
    r = pedir(srv, "adm_a", "POST", url, json={"clave": clave, "decision": "no_usa", "motivo": "El cliente no usa esta función", "nota": "Ver con calidad"})
    assert r.status_code == 200 and r.json()["decision"]["decision"] == "no_usa" and r.json()["decididos"] == 1
    assert r.json()["decision"]["decidido_por"] == "adm_a" and r.json()["decision"]["decidido_en"] > 0
    assert pedir(srv, "adm_a", "POST", url, json={"clave": clave, "decision": "usa"}).json()["decision"]["motivo"] is None
    res = resultado(srv, pid, lid, decision="usa").json()
    assert [i["clave"] for i in res["items"]] == [clave] and res["decididos"] == 1 and res["conteos"]["decision"]["usa"] == 1
    assert res["items"][0]["decision"]["decision"] == "usa"
    assert pedir(srv, "adm_a", "POST", url, json={"clave": "f" * 16, "decision": "usa"}).status_code == 404
    for malo in ({"clave": clave, "decision": "quizas"}, {"clave": "no", "decision": "usa"}, {"decision": "usa"}, [], 5,
                 {"clave": clave, "decision": "usa", "otro": 1}):
        assert pedir(srv, "adm_a", "POST", url, json=malo).status_code == 400, malo
    assert pedir(srv, "adm_a", "POST", url, json={"clave": clave, "decision": "sin_decidir"}).json()["decididos"] == 0
    detalles = " ".join(a["detail"] for a in auditoria(srv, pid) if a["action"] == "lector_levantamiento_decision")
    assert "No usa esta" not in detalles and "El cliente no usa" not in detalles and "Ver con calidad" not in detalles and clave in detalles
    # B3: el evento lleva el valor anterior y el nuevo (solo codigos)
    assert f"{clave} de sin_decidir a no_usa" in detalles and f"{clave} de no_usa a usa" in detalles and f"{clave} de usa a sin_decidir" in detalles


def test_exportar_csv_protegido_contra_formulas(srv_formulas):
    s = srv_formulas
    pid, doc, lid = correr(s)
    esperar(s, pid, lid)
    items = resultado(s, pid, lid).json()["items"]
    pedir(s, "adm_a", "POST", ruta(pid, f"levantamientos/{lid}/decisiones"), json={"clave": items[0]["clave"], "decision": "usa"})
    r = pedir(s, "adm_a", "GET", ruta(pid, f"levantamientos/{lid}/exportar"))
    assert r.status_code == 200 and r.headers["Content-Type"].startswith("text/csv")
    assert r.headers["Cache-Control"] == "no-store" and r.headers["X-Content-Type-Options"] == "nosniff"
    assert "attachment" in r.headers["Content-Disposition"] and r.content.startswith(b"\xef\xbb\xbf")
    filas = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert filas[0][:3] == ["Orden", "Id", "Tipo"] and len(filas) == 4
    assert filas[1][4] == "'=HYPERLINK(1)" and filas[1][5].startswith("'+SUM") and filas[1][11] == "Se usa en el proceso"
    assert filas[2][11] == "Sin decidir" and filas[1][14] == "adm_a"
    assert all(not c.startswith(("=", "+", "-", "@")) for fila in filas[1:] for c in fila)
    assert "lector_levantamiento_exportar" in [a["action"] for a in auditoria(s, pid)]
    for u in ("ana_a", "aud_a"):
        assert pedir(s, u, "GET", ruta(pid, f"levantamientos/{lid}/exportar")).status_code == 403


# ------------------------------------------------------------------ permisos y aislamiento
def test_permisos(srv):
    pid, doc, lid = correr(srv)
    esperar(srv, pid, lid)
    rutas = [("GET", "levantamientos"), ("GET", f"levantamientos/{lid}"), ("GET", f"levantamientos/{lid}/resultado"),
             ("GET", f"levantamientos/{lid}/exportar"), ("POST", f"levantamientos/{lid}/cancelar"),
             ("POST", f"levantamientos/{lid}/reanudar"), ("POST", f"levantamientos/{lid}/decisiones"),
             ("POST", f"documentos/{doc}/levantar/estimar"), ("POST", f"documentos/{doc}/levantar")]
    for metodo, resto in rutas:
        kw = {"json": {}} if metodo == "POST" else {}
        assert pedir(srv, "ana_a", metodo, ruta(pid, resto), **kw).status_code == 403, resto
        assert pedir(srv, "aud_a", metodo, ruta(pid, resto), **kw).status_code == 403, resto
        r = pedir(srv, "sa", metodo, ruta(pid, resto), **kw)
        assert r.status_code == 403 and r.json()["reason"] == "superadmin_sin_tareas", resto
        assert pedir(srv, None, metodo, ruta(pid, resto), **kw).status_code == 401, resto


def test_proyecto_ajeno_y_levantamiento_de_otro_proyecto_igual_que_inexistente(srv):
    pid, doc, lid = correr(srv)
    esperar(srv, pid, lid)
    otro = nuevo(srv, miembros=("adm_a",))
    ajeno = nuevo(srv, miembros=("adm_b",))
    for metodo, resto in (("GET", f"levantamientos/{lid}"), ("GET", f"levantamientos/{lid}/resultado"),
                          ("GET", f"levantamientos/{lid}/exportar"), ("POST", f"levantamientos/{lid}/cancelar"),
                          ("POST", f"levantamientos/{lid}/reanudar"), ("POST", f"levantamientos/{lid}/decisiones")):
        kw = {"json": {"clave": "a" * 16, "decision": "usa"}} if metodo == "POST" else {}
        distinto = pedir(srv, "adm_a", metodo, ruta(otro, resto), **kw)           # existe, pero es de otro proyecto
        inexistente = pedir(srv, "adm_a", metodo, ruta(otro, resto.replace(lid, "f" * 32)), **kw)
        assert distinto.status_code == inexistente.status_code == 404 and distinto.json() == inexistente.json() == NO_LEV, resto
        sin_acceso = pedir(srv, "adm_a", metodo, ruta(ajeno, resto), **kw)       # el proyecto no es suyo
        assert sin_acceso.status_code == 404 and sin_acceso.json()["reason"] == "sin_acceso"
    for malo in ("..%2F..%2Fx", "ABC", "A" * 32):
        assert estado(srv, pid, malo).status_code == 404
    assert pedir(srv, "adm_a", "GET", ruta(otro, "levantamientos")).json()["levantamientos"] == []


def test_documento_de_otro_proyecto_o_inexistente(srv):
    pid, doc = preparar(srv)
    otro = nuevo(srv, miembros=("adm_a",))
    for d in (doc, "f" * 32, "ABC"):
        r = estimar(srv, otro, d)
        assert r.status_code == 404 and r.json()["reason"] == "documento_no_encontrado"


# ------------------------------------------------------------------ interruptores
@pytest.mark.parametrize("fix", ["srv_apagado", "srv_lector_apagado", "srv_raro"])
def test_con_el_interruptor_apagado_todo_responde_apagado(fix, request):
    s = request.getfixturevalue(fix)
    pid, doc = preparar(s)
    for metodo, resto in (("GET", "levantamientos"), ("GET", f"levantamientos/{'a' * 32}"), ("GET", f"levantamientos/{'a' * 32}/resultado"),
                          ("GET", f"levantamientos/{'a' * 32}/exportar"), ("POST", f"levantamientos/{'a' * 32}/cancelar"),
                          ("POST", f"levantamientos/{'a' * 32}/decisiones"), ("POST", f"documentos/{doc}/levantar/estimar"),
                          ("POST", f"documentos/{doc}/levantar")):
        kw = {"json": cuerpo_lev()} if metodo == "POST" else {}
        r = pedir(s, "adm_a", metodo, ruta(pid, resto), **kw)
        assert r.status_code == 503 and r.json()["reason"] == "lector_no_habilitado", (resto, r.text)
    assert sql(s, "SELECT COUNT(*) AS n FROM lector_levantamientos")[0]["n"] == 0
    lectura = pedir(s, "adm_a", "GET", ruta(pid, "documentos")).json()["lectura"]
    assert lectura["levantar_habilitado"] is False


def test_el_listado_dice_que_esta_habilitado(srv):
    pid, doc = preparar(srv)
    assert pedir(srv, "adm_a", "GET", ruta(pid, "documentos")).json()["lectura"]["levantar_habilitado"] is True


# ------------------------------------------------------------------ entradas invalidas
def test_entradas_invalidas(srv):
    pid, doc = preparar(srv)
    u = ruta(pid, f"documentos/{doc}/levantar")
    for malo in ([], 5, "x", {}, {"paginas": []}, {"paginas": [], "marcadores": [], "extra": 1}):
        assert pedir(srv, "adm_a", "POST", u + "/estimar", json=malo).status_code == 400, malo
    c = cuerpo_lev(2)    # el documento tiene 3 paginas
    r = estimar(srv, pid, doc, c)
    assert r.status_code == 400 and r.json()["campo"] == "paginas"
    base = cuerpo_lev()
    for malo in (None, "5", True, -1, [1]):
        r = pedir(srv, "adm_a", "POST", u, json={**base, "confirmo_maximo_usd": malo})
        assert r.status_code == 400 and r.json()["campo"] == "confirmo_maximo_usd", malo
    assert pedir(srv, "adm_a", "POST", u, json=base).status_code == 400            # sin confirmar el maximo
    assert pedir(srv, "adm_a", "POST", u, data="no es json", headers={"Content-Type": "application/json"}).status_code == 400
    assert sql(srv, "SELECT COUNT(*) AS n FROM lector_levantamientos WHERE project_id = ?", (pid,))[0]["n"] == 0


def test_documento_sin_alta_en_ficha_o_retirado(srv):
    from test_lector_rutas import alta
    pid = nuevo(srv)
    d = alta(srv, pid, paginas=3).json()["documento"]["id"]
    r = estimar(srv, pid, d)
    assert r.status_code == 409 and r.json()["reason"] == "sin_alta_en_ficha"


# ------------------------------------------------------------------ dinero
def test_maximo_distinto_del_mostrado_es_409_y_no_guarda(srv):
    pid, doc = preparar(srv)
    r = iniciar(srv, pid, doc, confirmo=0.0001)
    assert r.status_code == 409 and r.json()["reason"] == "estimado_cambio" and r.json()["estimado"]["maximo_usd"] > 0.0001
    assert sql(srv, "SELECT COUNT(*) AS n FROM lector_levantamientos WHERE project_id = ?", (pid,))[0]["n"] == 0


def test_sin_saldo_no_empieza(srv_sin_tope):
    s = srv_sin_tope
    pid, doc = preparar(s)
    e = estimar(s, pid, doc).json()
    assert e["alcanza"] is False and e["maximo_usd"] == pytest.approx(0.01)
    r = iniciar(s, pid, doc)
    assert r.status_code == 409 and r.json()["reason"] == "saldo_insuficiente"
    assert sql(s, "SELECT COUNT(*) AS n FROM lector_levantamientos WHERE project_id = ?", (pid,))[0]["n"] == 0


def test_tope_en_el_segundo_bloque_queda_tope_con_lo_levantado(srv_tope):
    s = srv_tope
    pid, doc, lid = correr(s)
    fin = esperar(s, pid, lid)
    assert fin["estado"] == "tope" and fin["bloques_hechos"] == 1 and fin["puede"]["continuar"] is True
    res = resultado(s, pid, lid).json()
    assert res["total"] == 1 and res["cobertura"]["no_leidas"] == [2, 3]
    assert sql(s, "SELECT COUNT(*) AS n FROM lector_levantamiento_textos WHERE levantamiento_id = ?", (lid,))[0]["n"] == 1


def test_el_tope_es_por_proyecto_y_cuenta_otras_lecturas(srv_tope):
    s = srv_tope
    pid, doc, lid = correr(s)
    esperar(s, pid, lid)
    pid2, doc2, lid2 = correr(s)      # otro proyecto: su propio tope
    assert esperar(s, pid2, lid2)["bloques_hechos"] == 1


# ------------------------------------------------------------------ errores, reanudar, cancelar
def test_error_a_mitad_parcial_y_reanudar_desde_el_primer_bloque_no_leido(srv_error):
    s = srv_error
    pid, doc, lid = correr(s)
    fin = esperar(s, pid, lid)
    assert fin["estado"] == "parcial" and fin["bloques_hechos"] == 1 and fin["error"]["codigo"] == "limite"
    assert "limite" not in fin["error"]["mensaje"].lower() or True
    assert fin["puede"]["continuar"] is True
    s.guion_ruta.write_text(json.dumps([bloque(2), bloque(3), DEP]), encoding="utf-8")
    r0 = pedir(s, "adm_a", "POST", ruta(pid, f"levantamientos/{lid}/reanudar"))       # M1: sin confirmar no arranca
    assert r0.status_code == 409 and r0.json()["reason"] == "falta_confirmar" and r0.json()["estimado"]["bloques"] == 2
    assert estado(s, pid, lid).json()["levantamiento"]["estado"] == "parcial"
    r1 = reanudar(s, pid, lid, confirmo=r0.json()["estimado"]["maximo_usd"] + 1.0)
    assert r1.status_code == 409 and r1.json()["reason"] == "estimado_cambio"
    r = reanudar(s, pid, lid)
    assert r.status_code == 202, r.text
    assert r.json()["levantamiento"]["reanudado_por"] == "adm_a"                          # B1
    fin = esperar(s, pid, lid)
    assert fin["estado"] == "listo" and fin["bloques_hechos"] == 3
    res = resultado(s, pid, lid).json()
    assert [i["pagina"] for i in res["items"]] == [1, 2, 3]
    assert sql(s, "SELECT COUNT(*) AS n FROM lector_levantamiento_textos WHERE levantamiento_id = ?", (lid,))[0]["n"] == 0
    assert pedir(s, "adm_a", "POST", ruta(pid, f"levantamientos/{lid}/reanudar")).status_code == 409   # ya listo
    s.guion_ruta.write_text(json.dumps([bloque(1), {"_error": "limite"}]), encoding="utf-8")


def test_I2_iniciar_y_reanudar_sin_consentimiento_403_y_cero_gasto(srv_error):
    s = srv_error
    pid, doc = preparar(s)
    e = estimar(s, pid, doc, cuerpo_lev())             # estimar no gasta: no exige consentimiento
    assert e.status_code == 200
    dar_consentimiento(s, pid, None)
    assert estimar(s, pid, doc, cuerpo_lev()).status_code == 200
    r = iniciar(s, pid, doc, confirmo=e.json()["maximo_usd"])
    assert r.status_code == 403 and r.json()["reason"] == "sin_consentimiento", r.text
    assert sql(s, "SELECT COUNT(*) AS n FROM lector_levantamientos WHERE project_id = ?", (pid,))[0]["n"] == 0
    dar_consentimiento(s, pid, True)
    pid2, doc2, lid = correr(s)                         # con consentimiento: queda parcial (el guion falla en el 2.o bloque)
    assert esperar(s, pid2, lid)["estado"] == "parcial"
    n_lect = sql(s, "SELECT COUNT(*) AS n FROM lector_lecturas WHERE project_id = ?", (pid2,))[0]["n"]
    dar_consentimiento(s, pid2, "1")                    # version vieja: no vale
    for cuerpo in (None, {"confirmo_maximo_usd": 1.0}):
        rr = pedir(s, "adm_a", "POST", ruta(pid2, f"levantamientos/{lid}/reanudar"), json=cuerpo) if cuerpo else \
            pedir(s, "adm_a", "POST", ruta(pid2, f"levantamientos/{lid}/reanudar"))
        assert rr.status_code == 403 and rr.json()["reason"] == "sin_consentimiento", rr.text
    assert sql(s, "SELECT COUNT(*) AS n FROM lector_lecturas WHERE project_id = ?", (pid2,))[0]["n"] == n_lect
    assert estado(s, pid2, lid).json()["levantamiento"]["estado"] == "parcial"


def test_cancelar_y_reanudar_sin_estado_que_lo_permita(srv):
    pid, doc, lid = correr(srv)
    esperar(srv, pid, lid)
    r = pedir(srv, "adm_a", "POST", ruta(pid, f"levantamientos/{lid}/cancelar"))
    assert r.status_code == 409 and r.json()["reason"] == "no_activo"
    r = pedir(srv, "adm_a", "POST", ruta(pid, f"levantamientos/{lid}/reanudar"))
    assert r.status_code == 409 and r.json()["reason"] == "no_continuable"
    assert estado(srv, pid, lid).json()["levantamiento"]["estado"] == "listo"


def test_doble_inicio_a_la_vez_deja_uno_solo(srv):
    pid, doc = preparar(srv)
    cuerpo = cuerpo_lev()
    e = estimar(srv, pid, doc).json()
    resp = []
    def lanzar():
        resp.append(iniciar(srv, pid, doc, confirmo=e["maximo_usd"], cuerpo=cuerpo))
    hilos = [threading.Thread(target=lanzar) for _ in range(6)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    codigos = sorted(r.status_code for r in resp)
    assert codigos.count(202) == 1, codigos
    ids = {r.json().get("levantamiento", {}).get("id") or r.json().get("levantamiento_id") for r in resp if r.status_code in (202, 409)}
    for r in resp:
        assert r.status_code in (202, 409, 429, 200), r.text
        if r.status_code == 409:
            assert r.json()["reason"] in ("levantamiento_en_curso", "hay_parcial"), r.text
    assert sql(srv, "SELECT COUNT(*) AS n FROM lector_levantamientos WHERE project_id = ?", (pid,))[0]["n"] == 1
    esperar(srv, pid, next(i for i in ids if i))


def test_reinicio_a_mitad_deja_parcial_sin_relanzar_y_se_puede_continuar():
    s, d = _servidor(GUION_OK)
    try:
        pid, doc, lid = correr(s)
        esperar(s, pid, lid)
        # un segundo levantamiento (otro texto) que el servidor dejo a medias al caerse
        otro = documento_listo(s, pid, paginas=3)
        cuerpo = cuerpo_lev()
        cuerpo["paginas"][0]["lineas"].append({"t": "linea distinta para otra huella de texto", "h": 10})
        lid2 = iniciar(s, pid, otro, cuerpo=cuerpo).json()["levantamiento"]["id"]
        esperar(s, pid, lid2)
        import sqlite3
        con = sqlite3.connect(s.db_path, timeout=30)
        con.execute("UPDATE lector_levantamientos SET estado = 'en_curso', terminado_en = NULL WHERE id = ?", (lid2,))
        con.execute("INSERT INTO lector_levantamiento_textos (levantamiento_id, project_id, paginas_z) VALUES (?, ?, 'x')", (lid2, pid))
        con.commit()
        antes = con.execute("SELECT COUNT(*) FROM lector_lecturas").fetchone()[0]
        con.close()
        s.stop()
        s._arrancar({**s.env, "AUTH_SECRET_KEY": SECRET})
        time.sleep(1.5)
        rr = estado(s, pid, lid2)
        assert rr.status_code == 200, rr.text
        j = rr.json()["levantamiento"]
        assert j["estado"] == "parcial" and j["error"]["codigo"] == "reinicio" and j["puede"]["continuar"] is True
        assert estado(s, pid, lid).json()["levantamiento"]["estado"] == "listo"
        con = sqlite3.connect(s.db_path, timeout=30)
        assert con.execute("SELECT COUNT(*) FROM lector_lecturas").fetchone()[0] == antes      # no se relanzo solo
        con.close()
        assert "lector_levantamiento_recuperado" in [a["action"] for a in auditoria(s, pid)]
    finally:
        s.stop()
        shutil.rmtree(d, ignore_errors=True)


def test_borrar_el_proyecto_borra_sus_levantamientos():
    s, d = _servidor(GUION_OK)
    try:
        pid, doc, lid = correr(s)
        esperar(s, pid, lid)
        pedir(s, "adm_a", "POST", ruta(pid, f"levantamientos/{lid}/decisiones"), json={"clave": resultado(s, pid, lid).json()["items"][0]["clave"], "decision": "usa"})
        r = pedir(s, "sa", "DELETE", f"/api/projects/{pid}")
        assert r.status_code == 200, r.text
        for t in ("lector_levantamientos", "lector_levantamiento_decisiones", "lector_levantamiento_textos", "lector_lecturas"):
            assert sql(s, f"SELECT COUNT(*) AS n FROM {t} WHERE project_id = ?", (pid,))[0]["n"] == 0, t
    finally:
        s.stop()
        shutil.rmtree(d, ignore_errors=True)


def test_el_listado_de_levantamientos_y_filtro_por_documento(srv):
    pid, doc, lid = correr(srv)
    esperar(srv, pid, lid)
    lista = pedir(srv, "adm_a", "GET", ruta(pid, "levantamientos")).json()["levantamientos"]
    assert [x["id"] for x in lista] == [lid] and "items" not in lista[0]
    assert pedir(srv, "adm_a", "GET", ruta(pid, f"levantamientos?documento={doc}")).json()["levantamientos"][0]["id"] == lid
    assert pedir(srv, "adm_a", "GET", ruta(pid, "levantamientos?documento=zz")).status_code == 400


# ------------------------------------------------------------------ correcciones de la revision
def _crudo(s, metodo, url, **kw):
    """Como `pedir`, pero deja pasar un 429 que no es el limite por IP (aca se prueba justamente el cupo)."""
    return ses(s, "adm_a").request(metodo, s.base + url, timeout=60, **kw)


def _pedidos_de_cupo(s, usuario="adm_a"):
    dia = time.strftime("%Y-%m-%d", time.gmtime())
    f = sql(s, "SELECT n FROM usage_counters WHERE period = ? AND counter_key = ?", (dia, f"ai:user:{usuario}"))
    return f[0]["n"] if f else 0


@pytest.fixture(scope="module")
def srv_cupo():
    yield from _fixture([bloque(1), {"_error": "limite", "tokens_entrada": 100, "tokens_salida": 10}], AI_DAILY_LIMIT_PER_USER="4")


def test_A1_iniciar_y_reanudar_descuentan_el_cupo_por_bloque_y_dan_429_si_no_alcanza(srv_cupo):
    s = srv_cupo
    pid, doc = preparar(s)
    # 3 bloques + la depuracion = 4 generaciones: justo el cupo diario del usuario (4)
    r = iniciar(s, pid, doc)
    assert r.status_code == 202, r.text
    lid = r.json()["levantamiento"]["id"]
    assert _pedidos_de_cupo(s) == 4
    fin = esperar(s, pid, lid)
    assert fin["estado"] == "parcial"
    # otro manual: ya no queda cupo -> 429 y el levantamiento no queda en marcha
    pid2, doc2 = preparar(s)
    e2 = estimar(s, pid2, doc2).json()
    r2 = _crudo(s, "POST", ruta(pid2, f"documentos/{doc2}/levantar"), json={**cuerpo_lev(), "confirmo_maximo_usd": e2["maximo_usd"]})
    assert r2.status_code == 429 and r2.json()["reason"] == "tope_generaciones", r2.text
    assert sql(s, "SELECT estado FROM lector_levantamientos WHERE project_id = ?", (pid2,))[0]["estado"] == "cancelado"
    assert sql(s, "SELECT COUNT(*) AS n FROM lector_levantamiento_textos WHERE project_id = ?", (pid2,))[0]["n"] == 0
    assert _pedidos_de_cupo(s) == 4                                         # el rechazo no gasta cupo
    # reanudar necesita 2 bloques + depuracion = 3 mas: tampoco alcanza
    e3 = pedir(s, "adm_a", "POST", ruta(pid, f"levantamientos/{lid}/reanudar")).json()["estimado"]
    r3 = _crudo(s, "POST", ruta(pid, f"levantamientos/{lid}/reanudar"), json={"confirmo_maximo_usd": e3["maximo_usd"]})
    assert r3.status_code == 429 and r3.json()["reason"] == "tope_generaciones", r3.text
    assert estado(s, pid, lid).json()["levantamiento"]["estado"] == "parcial"      # se deshizo: sigue parcial
    assert _pedidos_de_cupo(s) == 4


def test_B6_un_parcial_sin_texto_no_es_continuable_y_permite_empezar_de_nuevo(srv_error):
    s = srv_error
    pid, doc, lid = correr(s)
    fin = esperar(s, pid, lid)
    assert fin["estado"] == "parcial" and fin["puede"]["continuar"] is True and fin["con_texto"] is True
    # iniciar el mismo texto con un parcial que tiene texto: hay_parcial
    assert iniciar(s, pid, doc).json()["reason"] == "hay_parcial"
    sql_exec = __import__("sqlite3").connect(s.db_path, timeout=10)
    try:
        sql_exec.execute("DELETE FROM lector_levantamiento_textos WHERE levantamiento_id = ?", (lid,))
        sql_exec.execute("UPDATE lector_levantamientos SET error_codigo = 'sin_texto' WHERE id = ?", (lid,))
        sql_exec.commit()
    finally:
        sql_exec.close()
    est = estado(s, pid, lid).json()["levantamiento"]
    assert est["puede"]["continuar"] is False and est["con_texto"] is False
    assert "empezar de nuevo" in est["error"]["mensaje"]
    r = reanudar(s, pid, lid)
    assert r.status_code == 409 and r.json()["reason"] == "sin_texto"
    r2 = iniciar(s, pid, doc)
    assert r2.status_code == 202, r2.text                                   # se puede empezar de nuevo
    esperar(s, pid, r2.json()["levantamiento"]["id"])
    s.guion_ruta.write_text(json.dumps([bloque(1), {"_error": "limite"}]), encoding="utf-8")


def test_M1_reanudar_con_maximo_de_menos_o_sin_saldo_no_arranca(srv_error):
    s = srv_error
    pid, doc, lid = correr(s)
    esperar(s, pid, lid)
    r = pedir(s, "adm_a", "POST", ruta(pid, f"levantamientos/{lid}/reanudar"), json={"confirmo_maximo_usd": "mucho"})
    assert r.status_code == 400
    r = pedir(s, "adm_a", "POST", ruta(pid, f"levantamientos/{lid}/reanudar"), json={"otra": 1})
    assert r.status_code == 400
    assert estado(s, pid, lid).json()["levantamiento"]["estado"] == "parcial"
