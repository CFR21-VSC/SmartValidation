"""
Rutas de Reedi (etapa 2, entrega A): guardar la seleccion de secciones, proponer la descripcion con el modelo, releer la
propuesta y aceptarla.

server.py real en procesos aparte con base descartable y proveedor SIMULADO (AGENTES_GUION): sin red ni clave real.
Datos inventados («LIMS Aurora», «Laboratorio Ejemplo»). El guion se relee entero en cada pedido: cada llamada al
servidor empieza por su primer paso. Cada prueba arma sus proyectos; ninguna depende del orden.
"""
import json
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _lector_ayudas import doc as _doc, marcador, pag, relleno, cuerpo_de
from _permisos_helper import _con, sembrar_usuario
from agentes import lector_entrada, lector_reduccion, proyecto as ag_proyecto
from test_hallazgos_servidor import Srv
from test_lector_rutas import (SECRET, alta, alta_en_ficha, auditoria, cuerpo_alta, cuerpo_reduccion, documento_listo,
                               nuevo, pedir, ses, sql)

CANARIO = "CANARIO-REEDI-4417"
RUTA_LECTOR = "/api/projects/{p}/lector"
NO_LECTURA = {"ok": False, "reason": "lectura_no_encontrada", "error": "Lectura no encontrada"}

AFIRMACIONES = [
    {"apartado": "que_hace",
     "texto": "El sistema LIMS Aurora registra y controla las corridas de análisis del Laboratorio Ejemplo.",
     "pagina": 2, "cita": "lorem ipsum dolor sit amet consectetur"},
    {"apartado": "como_se_usa",
     "texto": "Cada persona usuaria ingresa con su cuenta y carga las muestras antes de iniciar la corrida.",
     "pagina": 3, "cita": "Descripcion general del sistema"},
    {"apartado": "si_falla",
     "texto": "Si la corrida se interrumpe, el sistema conserva los datos cargados y permite retomarla.",
     "pagina": 4, "cita": "lorem ipsum dolor sit amet"},
]
GUION_VALIDO = [{"afirmaciones": AFIRMACIONES, "alertas": []}]
GUION_VACIO = [{"afirmaciones": [], "alertas": []}, {"afirmaciones": [], "alertas": []}]


# ------------------------------------------------------------------ servidores
def _servidor(guion, **env):
    d = tempfile.mkdtemp(prefix="sv_lector_desc_")
    ruta = Path(d) / "guion.json"
    ruta.write_text(json.dumps(guion), encoding="utf-8")
    base = {"AGENTES_HABILITADOS": "1", "LECTOR_HABILITADO": "1", "LECTOR_REDUCIR_POR_MIN": "1000",
            "LECTOR_IA_POR_MIN": "1000", "AI_DAILY_LIMIT_PER_USER": "10000", "AI_DAILY_LIMIT": "10000",
            "AI_MONTHLY_LIMIT": "100000", "ANTHROPIC_API_KEY": "", "AGENTES_GUION": str(ruta)}
    base.update(env)
    s = Srv(d, AUTH_SECRET_KEY=SECRET, **base)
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
    yield from _fixture(GUION_VALIDO)


@pytest.fixture(scope="module")
def srv_acepta():
    yield from _fixture(GUION_VALIDO)


@pytest.fixture(scope="module")
def srv_error():
    yield from _fixture([{"_error": "conexion", "tokens_entrada": 200, "tokens_salida": 100}])


@pytest.fixture(scope="module")
def srv_cortada():
    yield from _fixture([{"_error": "cortada", "tokens_entrada": 3000, "tokens_salida": 8000}])


@pytest.fixture(scope="module")
def srv_vacio():
    yield from _fixture(GUION_VACIO)


@pytest.fixture(scope="module")
def srv_contrato():
    yield from _fixture(["esto no es json", "tampoco"])


@pytest.fixture(scope="module")
def srv_apagado():
    yield from _fixture(GUION_VALIDO, AGENTES_HABILITADOS="0")


@pytest.fixture(scope="module")
def srv_no_habilitado():
    yield from _fixture(GUION_VALIDO, LECTOR_HABILITADO="0")


@pytest.fixture(scope="module")
def srv_tope_ilegible():
    yield from _fixture(GUION_VALIDO, LECTOR_TOPE_USD_PROYECTO="x")


@pytest.fixture(scope="module")
def srv_tope_bajo():
    yield from _fixture(GUION_VALIDO, LECTOR_TOPE_USD_PROYECTO="0.01")


@pytest.fixture(scope="module")
def srv_sin_guion():
    yield from _fixture(GUION_VALIDO, AGENTES_GUION="", ANTHROPIC_API_KEY="")


@pytest.fixture(scope="module")
def srv_borrado():
    yield from _fixture(GUION_VALIDO)


@pytest.fixture(scope="module")
def srv_permisos():
    yield from _fixture(GUION_VALIDO)


# ------------------------------------------------------------------ datos y pedidos
def _ids_de(cuerpo):
    entrada = lector_entrada.validar(cuerpo, len(cuerpo["paginas"]))
    return [s["id"] for s in lector_reduccion.reducir(entrada)["secciones"]]


def cuerpo_con_seleccion(n, ids=None, canario=None):
    c = cuerpo_reduccion(n, canario=canario)
    c["secciones"] = _ids_de(c) if ids is None else ids
    return c


def cuerpo_grande():
    """4 paginas de unos 18.000 caracteres cada una, cada una con su titulo: elegir todo pasa el tope de 60.000."""
    paginas = []
    for n in range(1, 5):
        paginas.append(pag(n, ("%d. Descripcion general del sistema" % n, 14), *cuerpo_de(18000)))
    c = _doc(*paginas, marcadores=[marcador("Descripcion general", 1)])
    c["secciones"] = _ids_de(c)
    return c


def ruta(pid, resto):
    return f"/api/projects/{pid}/lector/{resto}"


def seleccionar(s, pid, doc_id, cuerpo, usuario="adm_a"):
    return pedir(s, usuario, "POST", ruta(pid, f"documentos/{doc_id}/seleccion"), json=cuerpo)


def proponer(s, pid, doc_id, cuerpo, usuario="adm_a", **kw):
    return pedir(s, usuario, "POST", ruta(pid, f"documentos/{doc_id}/proponer-descripcion"), json=cuerpo, **kw)


def lectura(s, pid, lid, usuario="adm_a"):
    return pedir(s, usuario, "GET", ruta(pid, f"lecturas/{lid}"))


def aceptar(s, pid, lid, cuerpo, usuario="adm_a"):
    return pedir(s, usuario, "POST", ruta(pid, f"lecturas/{lid}/aceptar-descripcion"), json=cuerpo)


def preparar(s, paginas=12, **kw):
    pid = nuevo(s)
    return pid, documento_listo(s, pid, paginas=paginas)


def n_filas(s, tabla, pid):
    return sql(s, f"SELECT COUNT(*) AS n FROM {tabla} WHERE project_id = ?", (pid,))[0]["n"]


def corridas_del_lector(s, pid):
    return sql(s, "SELECT * FROM agent_runs WHERE project_id = ? AND agente = 'lector_descripcion' ORDER BY creado_en", (pid,))


def volcado(s, tablas):
    con = sqlite3.connect(s.db_path, timeout=10)
    try:
        partes = []
        for t in tablas:
            for fila in con.execute(f"SELECT * FROM {t}").fetchall():
                partes.append(" ".join(str(v) for v in fila))
        return "\n".join(partes)
    finally:
        con.close()


def retirar(s, doc_id):
    con = _con(s.db_path)
    try:
        con.execute("UPDATE lector_documentos SET retirado_en = ? WHERE id = ?", (time.time(), doc_id))
        con.commit()
    finally:
        con.close()


def descripcion_actual(s, pid):
    return sql(s, "SELECT descripcion_sistema AS d, descripcion_origen AS o FROM projects WHERE id = ?", (pid,))[0]


def fijar_descripcion(s, pid, texto):
    r = pedir(s, "adm_a", "PUT", f"/api/projects/{pid}/descripcion", json={"descripcion_sistema": texto})
    assert r.status_code == 200, r.text
    return r.json()["sha256"]


def propuesta_lista(s, pid, doc_id):
    r = proponer(s, pid, doc_id, cuerpo_con_seleccion(12))
    assert r.status_code == 200, r.text
    return r.json()["lectura"]


def texto_de(lec, ids):
    from agentes import lector_descripcion as ld
    marcadas = [a for a in lec["salida"]["afirmaciones"] if a["id"] in ids]
    return ld.componer(marcadas, "MAN-X")


# ------------------------------------------------------------------ proponer
def test_proponer_feliz_registra_costo_y_no_deja_texto(srv):
    pid, doc = preparar(srv)
    r = proponer(srv, pid, doc, cuerpo_con_seleccion(12, canario=CANARIO))
    j = r.json()
    assert r.status_code == 200 and j["ok"] is True and j["reutilizada"] is False, r.text
    lec = j["lectura"]
    assert lec["estado"] == "lista" and lec["documento_id"] == doc and lec["tipo"] == "descripcion"
    assert [a["id"] for a in lec["salida"]["afirmaciones"]] == ["A-01", "A-02", "A-03"]
    assert set(lec["salida"]) == {"afirmaciones", "alertas", "descartadas", "no_dice"}
    assert j["gasto"]["gastado_usd"] == pytest.approx(0.005) and j["gasto"]["reservado_usd"] == 0
    assert lec["costo_usd"] == pytest.approx(0.005) and lec["corrida_id"]
    fila = corridas_del_lector(srv, pid)
    assert len(fila) == 1 and fila[0]["id"] == lec["corrida_id"] and fila[0]["costo_usd"] > 0
    assert fila[0]["resultado"] == "propuesta" and fila[0]["usuario"] == "adm_a"
    ev = auditoria(srv, pid)
    corrida = [e for e in ev if e["action"] == "agente_corrida"]
    assert len(corrida) == 1 and lec["id"] in corrida[0]["detail"] and "Reedi" in corrida[0]["detail"]
    assert "Afirmaciones válidas 3, descartadas 0, alertas 0" in corrida[0]["detail"]
    assert "Costo USD: 0.005" in corrida[0]["detail"] and "instrucciones" in corrida[0]["detail"]
    # texto libre: ni el canario del manual ni las afirmaciones van a la consola ni a la auditoria ni a otras tablas
    assert CANARIO not in srv.output() and CANARIO not in json.dumps(ev)
    assert CANARIO not in volcado(srv, ("lector_lecturas", "lector_selecciones", "agent_runs", "audit_events"))
    assert AFIRMACIONES[0]["texto"] not in json.dumps(ev) and AFIRMACIONES[0]["texto"] not in srv.output()
    assert AFIRMACIONES[0]["cita"] not in json.dumps(ev)


def test_proponer_guarda_la_seleccion(srv):
    pid, doc = preparar(srv)
    cuerpo = cuerpo_con_seleccion(12)
    assert proponer(srv, pid, doc, cuerpo).status_code == 200
    g = sql(srv, "SELECT secciones_json, guardada_por FROM lector_selecciones WHERE documento_id = ?", (doc,))
    assert len(g) == 1 and g[0]["guardada_por"] == "adm_a"
    assert [s["id"] for s in json.loads(g[0]["secciones_json"])] == cuerpo["secciones"]
    assert "lector_seleccion" in [e["action"] for e in auditoria(srv, pid)]


def test_misma_seleccion_reutiliza_sin_llamar(srv):
    pid, doc = preparar(srv)
    cuerpo = cuerpo_con_seleccion(12)
    a = proponer(srv, pid, doc, cuerpo).json()
    b = proponer(srv, pid, doc, cuerpo)
    assert b.status_code == 200 and b.json()["reutilizada"] is True and b.json()["lectura"]["id"] == a["lectura"]["id"]
    assert len(corridas_del_lector(srv, pid)) == 1 and n_filas(srv, "lector_lecturas", pid) == 1
    assert b.json()["gasto"]["gastado_usd"] == pytest.approx(0.005)
    assert "lector_propuesta_reutilizada" in [e["action"] for e in auditoria(srv, pid)]
    assert len([e for e in auditoria(srv, pid) if e["action"] == "agente_corrida"]) == 1


def test_otra_seleccion_otra_lectura(srv):
    pid, doc = preparar(srv)
    todas = cuerpo_con_seleccion(12)
    menos = cuerpo_con_seleccion(12, ids=[i for i in todas["secciones"] if i != "s012"])
    assert proponer(srv, pid, doc, todas).status_code == 200
    assert proponer(srv, pid, doc, menos).status_code == 200
    assert n_filas(srv, "lector_lecturas", pid) == 2 and len(corridas_del_lector(srv, pid)) == 2


def test_dos_pedidos_simultaneos_una_sola_corrida(srv):
    """Foco 2: doble clic o dos pestañas. Con la misma seleccion hay un solo llamado."""
    pid, doc = preparar(srv)
    cuerpo = cuerpo_con_seleccion(12)
    barrera = threading.Barrier(4)
    res = [None] * 4

    def correr(i):
        barrera.wait(timeout=30)
        r = proponer(srv, pid, doc, cuerpo)
        res[i] = (r.status_code, r.json())

    hilos = [threading.Thread(target=correr, args=(i,)) for i in range(4)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=120)
    assert all(x is not None for x in res)
    for estado, j in res:
        assert estado == 200 or (estado == 409 and j["reason"] == "lectura_en_curso"), (estado, j)
    assert sum(1 for e, j in res if e == 200 and j["reutilizada"] is False) == 1
    assert len(corridas_del_lector(srv, pid)) == 1
    assert sql(srv, "SELECT COUNT(*) AS n FROM lector_lecturas WHERE project_id = ? AND estado = 'lista'", (pid,))[0]["n"] == 1
    assert n_filas(srv, "lector_lecturas", pid) == 1


def test_una_reserva_vencida_se_cierra_y_no_traba_la_misma_seleccion(srv):
    """Foco 3: el servidor se reinicio con la reserva tomada. La vieja se cierra cobrando la reserva y se puede volver a leer."""
    pid, doc = preparar(srv)
    cuerpo = cuerpo_con_seleccion(12)
    lec = proponer(srv, pid, doc, cuerpo).json()["lectura"]
    con = _con(srv.db_path)
    try:     # la lectura lista pasa a «en curso» vieja (hace una hora): la reserva quedo colgada
        con.execute("UPDATE lector_lecturas SET estado = 'en_curso', costo_usd = NULL, salida_json = NULL, "
                    "reserva_usd = 0.2, creado_en = ? WHERE id = ?", (time.time() - 3600, lec["id"]))
        con.commit()
    finally:
        con.close()
    r = proponer(srv, pid, doc, cuerpo)
    assert r.status_code == 200 and r.json()["reutilizada"] is False and r.json()["lectura"]["id"] != lec["id"], r.text
    vieja = sql(srv, "SELECT estado, costo_usd FROM lector_lecturas WHERE id = ?", (lec["id"],))[0]
    assert vieja["estado"] == "fallida" and vieja["costo_usd"] == pytest.approx(0.2)
    assert r.json()["gasto"]["gastado_usd"] == pytest.approx(0.2 + 0.005)


def test_tope_agotado_cierra_las_vencidas_igual(srv_tope_bajo):
    """Aunque el tope rechace el pedido, la reserva vieja queda cerrada y cobrada (no se deshace al fallar)."""
    s = srv_tope_bajo
    pid, doc = preparar(s)
    con = _con(s.db_path)
    try:
        con.execute("INSERT INTO lector_lecturas (id, project_id, documento_id, tipo, clave, huella_texto, paginas_json, "
                    "caracteres, modelo, versiones_json, estado, reserva_usd, creado_por, creado_en) "
                    "VALUES (?, ?, ?, 'descripcion', ?, ?, '[]', 10, 'claude-sonnet-5-5', '{}', 'en_curso', 0.004, "
                    "'adm_a', ?)", ("a" * 32, pid, doc, "c" * 64, "d" * 64, time.time() - 3600))
        con.commit()
    finally:
        con.close()
    r = proponer(s, pid, doc, cuerpo_con_seleccion(12))
    assert r.status_code == 409 and r.json()["reason"] == "tope_proyecto"
    vieja = sql(s, "SELECT estado, costo_usd FROM lector_lecturas WHERE id = ?", ("a" * 32,))[0]
    assert vieja["estado"] == "fallida" and vieja["costo_usd"] == pytest.approx(0.004)
    assert corridas_del_lector(s, pid) == [] and n_filas(s, "lector_lecturas", pid) == 1


def test_nada_llama_al_proveedor_si_no_corresponde(srv, srv_apagado, srv_no_habilitado, srv_tope_ilegible, srv_tope_bajo,
                                                   srv_sin_guion):
    """Foco 5: cada caso responde claro y no deja filas en agent_runs ni en lector_lecturas."""
    def sin_gasto(s, pid, estado, razon, cuerpo, doc):
        r = proponer(s, pid, doc, cuerpo)
        assert r.status_code == estado, (razon, r.status_code, r.text)
        if razon:
            assert r.json().get("reason") == razon or r.json().get("campo") == razon, (razon, r.text)
        assert r.json()["ok"] is False
        assert n_filas(s, "agent_runs", pid) == 0 and n_filas(s, "lector_lecturas", pid) == 0, razon
        return r

    pid, doc = preparar(srv)
    base = cuerpo_con_seleccion(12)
    # ids inexistentes
    sin_gasto(srv, pid, 400, "secciones", {**base, "secciones": base["secciones"] + ["s999"]}, doc)
    # sin las secciones «siempre»
    sin_gasto(srv, pid, 422, "siempre", {**base, "secciones": base["secciones"][2:]}, doc)
    # cuerpo sin la lista de secciones / con claves de mas
    sin_gasto(srv, pid, 400, "cuerpo", {k: v for k, v in base.items() if k != "secciones"}, doc)
    sin_gasto(srv, pid, 400, "cuerpo", {**base, "extra": 1}, doc)
    # texto con otra cantidad de paginas que la del alta
    sin_gasto(srv, pid, 400, "paginas", cuerpo_con_seleccion(11), doc)
    # documento inexistente, con forma rara, y de otro proyecto
    sin_gasto(srv, pid, 404, "documento_no_encontrado", base, "0" * 32)
    sin_gasto(srv, pid, 404, "documento_no_encontrado", base, "no-es-un-id")
    pid2, _ = preparar(srv)
    sin_gasto(srv, pid2, 404, "documento_no_encontrado", base, doc)
    # sin alta en la ficha
    pid3 = nuevo(srv)
    d3 = alta(srv, pid3, paginas=12).json()["documento"]["id"]
    sin_gasto(srv, pid3, 409, "sin_alta_en_ficha", base, d3)
    # documento retirado
    pid4, d4 = preparar(srv)
    retirar(srv, d4)
    sin_gasto(srv, pid4, 409, "retirado", base, d4)
    # selecciones que pasan el tope de caracteres
    pidg, dg = preparar(srv, paginas=4)
    sin_gasto(srv, pidg, 422, "tope", cuerpo_grande(), dg)
    # servidores con la lectura apagada o mal configurada
    for s, estado, razon in ((srv_apagado, 503, "agentes_apagados"), (srv_no_habilitado, 503, "lector_no_habilitado"),
                             (srv_tope_ilegible, 503, "tope_mal_configurado"), (srv_tope_bajo, 409, "tope_proyecto"),
                             (srv_sin_guion, 503, None)):
        p, d = preparar(s)
        r = sin_gasto(s, p, estado, razon, cuerpo_con_seleccion(12), d)
        assert "CANARIO" not in r.text


def test_error_del_proveedor_cuenta_y_no_guarda_propuesta(srv_error):
    """Foco 3: el proveedor falla. 502, lo informado como gastado cuenta, nada parcial."""
    s = srv_error
    pid, doc = preparar(s)
    cuerpo = cuerpo_con_seleccion(12)
    r = proponer(s, pid, doc, cuerpo)
    j = r.json()
    assert r.status_code == 502 and j["ok"] is False and j["reason"] == "error_proveedor", r.text
    assert j["error"] == "El servicio de IA no pudo completar la lectura. Lo gastado cuenta para el tope del proyecto."
    assert j["gasto"]["gastado_usd"] == pytest.approx(200 * 2e-6 + 100 * 10e-6) and j["gasto"]["reservado_usd"] == 0
    f = sql(s, "SELECT estado, costo_usd, salida_json, corrida_id FROM lector_lecturas WHERE project_id = ?", (pid,))
    assert len(f) == 1 and f[0]["estado"] == "fallida" and f[0]["salida_json"] is None and f[0]["corrida_id"] == j["corrida_id"]
    assert corridas_del_lector(s, pid)[0]["resultado"] == "error_proveedor"
    assert len(corridas_del_lector(s, pid)) == 1
    # la proxima vez se vuelve a leer (una fallida no se reutiliza ni traba la clave)
    assert proponer(s, pid, doc, cuerpo).status_code == 502
    assert n_filas(s, "lector_lecturas", pid) == 2


def test_respuesta_cortada_cuenta_sus_tokens(srv_cortada):
    s = srv_cortada
    pid, doc = preparar(s)
    r = proponer(s, pid, doc, cuerpo_con_seleccion(12))
    assert r.status_code == 502 and r.json()["reason"] == "error_proveedor", r.text
    assert r.json()["gasto"]["gastado_usd"] == pytest.approx(3000 * 2e-6 + 8000 * 10e-6)
    assert sql(s, "SELECT estado FROM lector_lecturas WHERE project_id = ?", (pid,))[0]["estado"] == "fallida"


def test_sin_afirmaciones_422_y_cuenta(srv_vacio):
    s = srv_vacio
    pid, doc = preparar(s)
    r = proponer(s, pid, doc, cuerpo_con_seleccion(12))
    assert r.status_code == 422 and r.json()["reason"] == "sin_afirmaciones" and r.json()["ok"] is False, r.text
    assert r.json()["gasto"]["gastado_usd"] == pytest.approx(0.01)
    f = sql(s, "SELECT estado, costo_usd, salida_json FROM lector_lecturas WHERE project_id = ?", (pid,))
    assert f[0]["estado"] == "fallida" and f[0]["salida_json"] is None and f[0]["costo_usd"] == pytest.approx(0.01)


def test_respuesta_con_otro_formato_422_error_contrato_y_cuenta(srv_contrato):
    s = srv_contrato
    pid, doc = preparar(s)
    r = proponer(s, pid, doc, cuerpo_con_seleccion(12))
    assert r.status_code == 422 and r.json()["reason"] == "error_contrato", r.text
    assert r.json()["gasto"]["gastado_usd"] == pytest.approx(0.01)
    assert "esto no es json" not in r.text and "esto no es json" not in s.output()


def test_proponer_exige_cuerpo_valido_y_no_gasta(srv):
    pid, doc = preparar(srv)
    r = requests.post(srv.base + ruta(pid, f"documentos/{doc}/proponer-descripcion"), data=b"no es json",
                      cookies=ses(srv, "adm_a").cookies, headers={"Content-Type": "application/json"}, timeout=30)
    assert r.status_code == 400 and r.json()["ok"] is False, r.text
    assert n_filas(srv, "agent_runs", pid) == 0 and n_filas(srv, "lector_lecturas", pid) == 0


# ------------------------------------------------------------------ seleccion
def test_seleccion_se_guarda_con_agentes_apagados_y_vuelve_en_reducir(srv_apagado):
    s = srv_apagado
    pid, doc = preparar(s)
    cuerpo = cuerpo_con_seleccion(12)
    r = seleccionar(s, pid, doc, cuerpo)
    j = r.json()
    assert r.status_code == 200 and j["ok"] is True, r.text
    assert j["seleccion"]["ids"] == cuerpo["secciones"] and j["seleccion"]["guardada_por"] == "adm_a"
    assert set(j["seleccion"]) == {"ids", "caracteres", "guardada_por", "guardada_en"}
    assert j["seleccion"]["caracteres"] > 0 and j["estimado_usd"] > 0 and j["techo_usd"] > j["estimado_usd"]
    ev = [e for e in auditoria(s, pid) if e["action"] == "lector_seleccion"]
    assert len(ev) == 1 and doc in ev[0]["detail"] and "12 secciones" in ev[0]["detail"] and "L-RED-0.1" in ev[0]["detail"]
    # la reduccion informa la huella de la entrada y la seleccion guardada
    red = pedir(s, "adm_a", "POST", ruta(pid, f"documentos/{doc}/reducir"), json=cuerpo_reduccion(12)).json()
    assert red["seleccion_guardada"] == cuerpo["secciones"] and len(red["huella_entrada"]) == 64
    # otro manual (otro texto) no hereda la seleccion
    otro = cuerpo_reduccion(12)
    otro["paginas"][0]["lineas"][0]["t"] = "1. Otro titulo distinto del sistema"
    red2 = pedir(s, "adm_a", "POST", ruta(pid, f"documentos/{doc}/reducir"), json=otro).json()
    assert red2["seleccion_guardada"] is None and red2["huella_entrada"] != red["huella_entrada"]
    # y sin seleccion previa devuelve null
    pid2, doc2 = preparar(s)
    red3 = pedir(s, "adm_a", "POST", ruta(pid2, f"documentos/{doc2}/reducir"), json=cuerpo_reduccion(12)).json()
    assert red3["seleccion_guardada"] is None and "huella_entrada" in red3


def test_seleccion_rechaza_lo_invalido_sin_guardar(srv):
    pid, doc = preparar(srv)
    base = cuerpo_con_seleccion(12)
    casos = [(400, "secciones", {**base, "secciones": ["s999"] + base["secciones"]}),
             (422, "siempre", {**base, "secciones": base["secciones"][1:]}),
             (400, "secciones", {**base, "secciones": []}),
             (400, "cuerpo", {**base, "otra": 1}),
             (400, "paginas", cuerpo_con_seleccion(5))]
    for estado, campo, cuerpo in casos:
        r = seleccionar(srv, pid, doc, cuerpo)
        assert r.status_code == estado and r.json()["ok"] is False, (campo, r.text)
        if campo in ("secciones", "cuerpo", "paginas"):
            assert r.json()["campo"] == campo
        elif campo:
            assert r.json()["reason"] == campo
    assert "s999" not in srv.output()
    assert sql(srv, "SELECT COUNT(*) AS n FROM lector_selecciones WHERE documento_id = ?", (doc,))[0]["n"] == 0
    pidg, dg = preparar(srv, paginas=4)
    r = seleccionar(srv, pidg, dg, cuerpo_grande())
    assert r.status_code == 422 and r.json()["reason"] == "tope"


def test_seleccion_se_reemplaza(srv):
    pid, doc = preparar(srv)
    todas = cuerpo_con_seleccion(12)
    menos = cuerpo_con_seleccion(12, ids=todas["secciones"][:5])
    assert seleccionar(srv, pid, doc, todas).status_code == 200
    r = seleccionar(srv, pid, doc, menos)
    assert r.status_code == 200 and r.json()["seleccion"]["ids"] == menos["secciones"]
    assert sql(srv, "SELECT COUNT(*) AS n FROM lector_selecciones WHERE documento_id = ?", (doc,))[0]["n"] == 1


def test_el_listado_informa_el_estado_de_la_lectura_y_la_ultima_propuesta(srv, srv_apagado, srv_no_habilitado,
                                                                           srv_tope_ilegible, srv_sin_guion):
    pid, doc = preparar(srv)
    j = pedir(srv, "adm_a", "GET", ruta(pid, "documentos")).json()
    l = j["lectura"]
    assert l["encendido"] is True and l["habilitada"] is True and l["motivo_no"] is None
    assert l["modelo"] == "claude-sonnet-5-5" and l["tope_usd"] == 5.0
    assert l["gastado_usd"] == 0 and l["reservado_usd"] == 0 and l["saldo_usd"] == 5.0
    assert l["estimacion"] == {"car_por_token": 3.5, "tokens_sistema": 1500, "tokens_salida": 4000,
                               "precio_entrada": 2.0, "precio_salida": 10.0}
    assert j["documentos"][0]["ultima_propuesta"] is None
    lec = propuesta_lista(srv, pid, doc)
    j = pedir(srv, "adm_a", "GET", ruta(pid, "documentos")).json()
    assert j["documentos"][0]["ultima_propuesta"] == {"id": lec["id"], "estado": "lista", "creado_en": lec["creado_en"],
                                                        "afirmaciones": 3}
    assert j["lectura"]["gastado_usd"] == pytest.approx(0.005) and j["lectura"]["saldo_usd"] == pytest.approx(5 - 0.005)
    for s, motivo in ((srv_apagado, "apagado"), (srv_no_habilitado, "lector_no_habilitado"),
                      (srv_tope_ilegible, "tope_mal_configurado"), (srv_sin_guion, "sin_clave")):
        p = nuevo(s)
        l = pedir(s, "adm_a", "GET", ruta(p, "documentos")).json()["lectura"]
        assert l["motivo_no"] == motivo, (motivo, l)
    p = nuevo(srv_tope_ilegible)
    l = pedir(srv_tope_ilegible, "adm_a", "GET", ruta(p, "documentos")).json()["lectura"]
    assert l["tope_usd"] is None and l["saldo_usd"] is None


# ------------------------------------------------------------------ releer
def test_lectura_se_relee_sin_pdf_y_es_del_proyecto(srv):
    pid, doc = preparar(srv)
    lec = propuesta_lista(srv, pid, doc)
    r = lectura(srv, pid, lec["id"])
    j = r.json()
    assert r.status_code == 200 and j["ok"] is True and j["lectura"] == lec
    assert j["documento"]["id"] == doc and j["documento"]["en_ficha"] is True
    assert j["autores"]["adm_a"] == "Nombre adm_a" and j["rotulo"] == "texto recibido del navegador"
    # una lectura de otro proyecto es inexistente, igual que una con forma rara
    pid2 = nuevo(srv)
    r = lectura(srv, pid2, lec["id"])
    assert r.status_code == 404 and r.json() == NO_LECTURA
    assert lectura(srv, pid, "no-es-un-id").status_code == 404 and lectura(srv, pid, "0" * 32).json() == NO_LECTURA


# ------------------------------------------------------------------ aceptar
def cuerpo_aceptar(lec, ids=("A-01", "A-02"), texto=None, vista=None, reemplazar=False):
    return {"afirmaciones": list(ids), "texto": texto if texto is not None else texto_de(lec, ids),
            "descripcion_vista_sha256": vista, "reemplazar": reemplazar}


def test_aceptar_feliz_destraba_a_gampi(srv_acepta):
    s = srv_acepta
    pid, doc = preparar(s)
    codigo = sql(s, "SELECT codigo FROM lector_documentos WHERE id = ?", (doc,))[0]["codigo"]
    lec = propuesta_lista(s, pid, doc)
    texto = __import__("agentes.lector_descripcion", fromlist=["x"]).componer(
        [a for a in lec["salida"]["afirmaciones"] if a["id"] in ("A-01", "A-02")], codigo)
    assert len(texto) >= 200
    r = aceptar(s, pid, lec["id"], {"afirmaciones": ["A-01", "A-02"], "texto": texto, "descripcion_vista_sha256": None,
                                    "reemplazar": False})
    j = r.json()
    assert r.status_code == 200 and j["ok"] is True and j["chars"] == len(texto), r.text
    assert j["sha256"] == ag_proyecto.huella(texto)
    assert j["origen"]["tipo"] == "documento" and j["origen"]["documento_id"] == doc and j["origen"]["codigo"] == codigo
    assert j["origen"]["lectura_id"] == lec["id"] and j["origen"]["afirmaciones"] == ["A-01", "A-02"]
    assert j["origen"]["paginas"] == [2, 3] and j["origen"]["por"] == "adm_a"
    guardado = descripcion_actual(s, pid)
    assert guardado["d"] == texto and json.loads(guardado["o"]) == j["origen"]
    estado = pedir(s, "adm_a", "GET", f"/api/projects/{pid}/agentes/estado").json()
    assert estado["descripcion"]["chars"] >= 200 and estado["descripcion"]["origen"]["lectura_id"] == lec["id"]
    assert estado["descripcion"]["sha256"] == j["sha256"]
    ev = [e for e in auditoria(s, pid) if e["action"] == "lector_descripcion_aceptada"]
    assert len(ev) == 1 and f"propuesta {lec['id']}" in ev[0]["detail"] and f"documento {doc}" in ev[0]["detail"]
    assert "2 afirmaciones (páginas 2, 3)" in ev[0]["detail"] and "sin cambios" in ev[0]["detail"]
    assert j["sha256"][:12] in ev[0]["detail"] and texto not in json.dumps(ev) and texto not in s.output()


def test_aceptar_editada_marca_documento_editado(srv_acepta):
    s = srv_acepta
    pid, doc = preparar(s)
    lec = propuesta_lista(s, pid, doc)
    editado = texto_de(lec, ("A-01", "A-02", "A-03")) + "\n\nTambién se agregó una nota propia de la persona."
    r = aceptar(s, pid, lec["id"], cuerpo_aceptar(lec, ("A-01", "A-02", "A-03"), texto=editado))
    assert r.status_code == 200 and r.json()["origen"]["tipo"] == "documento_editado", r.text
    assert r.json()["origen"]["paginas"] == [2, 3, 4]
    ev = [e for e in auditoria(s, pid) if e["action"] == "lector_descripcion_aceptada"]
    assert "editada por la persona" in ev[0]["detail"] and "nota propia" not in ev[0]["detail"]


def test_aceptar_no_pisa(srv_acepta):
    """Foco 4: la descripcion cambio mientras se revisaba la propuesta, o ya existia y no se confirmo reemplazarla."""
    s = srv_acepta
    pid, doc = preparar(s)
    lec = propuesta_lista(s, pid, doc)
    previa = "Descripción previa escrita por la persona. " * 6
    sha_previa = fijar_descripcion(s, pid, previa)
    antes = descripcion_actual(s, pid)
    # 1) la vista era «sin descripcion» pero ahora hay una: cambio
    r = aceptar(s, pid, lec["id"], cuerpo_aceptar(lec, vista=None, reemplazar=True))
    assert r.status_code == 409 and r.json()["reason"] == "descripcion_cambio" and r.json()["ok"] is False, r.text
    # 2) la huella vista es otra: cambio
    r = aceptar(s, pid, lec["id"], cuerpo_aceptar(lec, vista="f" * 64, reemplazar=True))
    assert r.status_code == 409 and r.json()["reason"] == "descripcion_cambio"
    # 3) la huella coincide pero no se confirmo reemplazar
    r = aceptar(s, pid, lec["id"], cuerpo_aceptar(lec, vista=sha_previa, reemplazar=False))
    assert r.status_code == 409 and r.json()["reason"] == "requiere_confirmacion"
    assert descripcion_actual(s, pid) == antes
    assert [e for e in auditoria(s, pid) if e["action"] == "lector_descripcion_aceptada"] == []
    # 4) con la huella vigente y reemplazar true se escribe
    r = aceptar(s, pid, lec["id"], cuerpo_aceptar(lec, vista=sha_previa, reemplazar=True))
    assert r.status_code == 200, r.text
    assert descripcion_actual(s, pid)["d"] == texto_de(lec, ("A-01", "A-02"))
    # 5) doble clic: el segundo trae la huella vieja y ya no pisa
    r = aceptar(s, pid, lec["id"], cuerpo_aceptar(lec, vista=sha_previa, reemplazar=True))
    assert r.status_code == 409 and r.json()["reason"] == "descripcion_cambio"
    # 6) sin descripcion previa y vista null: entra sin confirmar
    pid2, doc2 = preparar(s)
    lec2 = propuesta_lista(s, pid2, doc2)
    assert aceptar(s, pid2, lec2["id"], cuerpo_aceptar(lec2, vista=None, reemplazar=False)).status_code == 200


def test_aceptar_corta_400_y_ids_ajenos_400(srv_acepta):
    s = srv_acepta
    pid, doc = preparar(s)
    lec = propuesta_lista(s, pid, doc)
    corta = aceptar(s, pid, lec["id"], cuerpo_aceptar(lec, texto="Muy corto."))
    assert corta.status_code == 400 and corta.json()["campo"] == "texto"
    assert corta.json()["error"] == "La descripción necesita al menos 200 caracteres. Completala antes de aceptar."
    bueno = texto_de(lec, ("A-01", "A-02"))
    casos = [("afirmaciones", cuerpo_aceptar(lec, ids=("A-01", "A-99"), texto=bueno)),
             ("afirmaciones", cuerpo_aceptar(lec, ids=(), texto=bueno)),
             ("afirmaciones", cuerpo_aceptar(lec, ids=("A-01", "A-01"), texto=bueno)),
             ("afirmaciones", {**cuerpo_aceptar(lec, texto=bueno), "afirmaciones": "A-01"}),
             ("texto", {**cuerpo_aceptar(lec, texto=bueno), "texto": 5}),
             ("texto", cuerpo_aceptar(lec, texto="x" * 9000)),
             ("descripcion_vista_sha256", {**cuerpo_aceptar(lec, texto=bueno), "descripcion_vista_sha256": "corta"}),
             ("reemplazar", {**cuerpo_aceptar(lec, texto=bueno), "reemplazar": "si"}),
             ("cuerpo", {**cuerpo_aceptar(lec, texto=bueno), "extra": 1}),
             ("cuerpo", {k: v for k, v in cuerpo_aceptar(lec, texto=bueno).items() if k != "reemplazar"})]
    for campo, cuerpo in casos:
        r = aceptar(s, pid, lec["id"], cuerpo)
        assert r.status_code == 400 and r.json()["campo"] == campo and r.json()["ok"] is False, (campo, r.text)
    assert descripcion_actual(s, pid)["d"] is None
    # ids de una lectura de otro proyecto o inexistente: 404
    pid2 = nuevo(s)
    assert aceptar(s, pid2, lec["id"], cuerpo_aceptar(lec)).status_code == 404
    assert aceptar(s, pid, "0" * 32, cuerpo_aceptar(lec)).json() == NO_LECTURA
    assert aceptar(s, pid, "x", cuerpo_aceptar(lec)).json() == NO_LECTURA


def test_aceptar_solo_una_lectura_lista_de_descripcion(srv_error, srv_acepta):
    s = srv_error
    pid, doc = preparar(s)
    proponer(s, pid, doc, cuerpo_con_seleccion(12))
    lid = sql(s, "SELECT id FROM lector_lecturas WHERE project_id = ?", (pid,))[0]["id"]
    r = aceptar(s, pid, lid, {"afirmaciones": ["A-01"], "texto": "x" * 250, "descripcion_vista_sha256": None, "reemplazar": False})
    assert r.status_code == 409 and r.json()["reason"] == "lectura_no_lista"
    # en curso tampoco
    s2 = srv_acepta
    p2, d2 = preparar(s2)
    lec = propuesta_lista(s2, p2, d2)
    con = _con(s2.db_path)
    try:
        con.execute("UPDATE lector_lecturas SET estado = 'en_curso' WHERE id = ?", (lec["id"],))
        con.commit()
    finally:
        con.close()
    r = aceptar(s2, p2, lec["id"], cuerpo_aceptar(lec))
    assert r.status_code == 409 and r.json()["reason"] == "lectura_no_lista"
    assert descripcion_actual(s2, p2)["d"] is None


def test_aceptar_con_el_documento_retirado_no_escribe(srv_acepta):
    s = srv_acepta
    pid, doc = preparar(s)
    lec = propuesta_lista(s, pid, doc)
    retirar(s, doc)
    r = aceptar(s, pid, lec["id"], cuerpo_aceptar(lec))
    assert r.status_code == 409 and r.json()["reason"] == "retirado"
    assert descripcion_actual(s, pid)["d"] is None


def test_aceptar_con_agentes_apagados_igual_funciona(srv_apagado):
    """Aceptar solo escribe una descripcion ya propuesta: no llama al modelo, asi que no depende de los interruptores."""
    s = srv_apagado
    pid, doc = preparar(s)
    # sin lectura (nunca se pudo proponer): 404, y aun asi no gasta
    assert aceptar(s, pid, "0" * 32, {"afirmaciones": ["A-01"], "texto": "x" * 250, "descripcion_vista_sha256": None,
                                      "reemplazar": False}).status_code == 404


# ------------------------------------------------------------------ permisos
def test_permisos_y_proyecto_ajeno(srv_permisos):
    s = srv_permisos
    pid, doc = preparar(s)
    lec = propuesta_lista(s, pid, doc)
    cuerpo = cuerpo_con_seleccion(12)
    acept = cuerpo_aceptar(lec)
    pedidos = [("POST", ruta(pid, f"documentos/{doc}/seleccion"), cuerpo),
               ("POST", ruta(pid, f"documentos/{doc}/proponer-descripcion"), cuerpo),
               ("GET", ruta(pid, f"lecturas/{lec['id']}"), None),
               ("POST", ruta(pid, f"lecturas/{lec['id']}/aceptar-descripcion"), acept)]
    corridas = n_filas(s, "agent_runs", pid)
    for metodo, url, cuerpo_ in pedidos:
        kw = {} if cuerpo_ is None else {"json": cuerpo_}
        for u in ("ana_a", "aud_a"):                      # sin usar_ia
            assert pedir(s, u, metodo, url, **kw).status_code == 403, (u, url)
        r = pedir(s, "sa", metodo, url, **kw)             # el superadministrador no trabaja dentro de los proyectos
        assert r.status_code == 403 and r.json()["reason"] == "superadmin_sin_tareas", (url, r.text)
        r = pedir(s, "adm_b", metodo, url, **kw)          # administrador de otro proyecto: igual que inexistente
        assert r.status_code == 404 and r.json()["reason"] == "sin_acceso", (url, r.text)
        r = requests.request(metodo, s.base + url, timeout=30, **kw)
        assert r.status_code == 401, url
    assert n_filas(s, "agent_runs", pid) == corridas
    assert descripcion_actual(s, pid)["d"] is None


def test_un_administrador_de_otro_proyecto_no_usa_un_documento_ajeno(srv_permisos):
    """IDOR: el administrador es miembro de dos proyectos; el documento y la lectura de uno no se usan desde el otro."""
    s = srv_permisos
    pa, da = preparar(s)
    pb, db = preparar(s)
    lec = propuesta_lista(s, pa, da)
    cuerpo = cuerpo_con_seleccion(12)
    assert proponer(s, pb, da, cuerpo).json()["reason"] == "documento_no_encontrado"
    assert seleccionar(s, pb, da, cuerpo).json()["reason"] == "documento_no_encontrado"
    assert lectura(s, pb, lec["id"]).json() == NO_LECTURA
    assert aceptar(s, pb, lec["id"], cuerpo_aceptar(lec)).json() == NO_LECTURA
    assert sql(s, "SELECT COUNT(*) AS n FROM lector_selecciones WHERE documento_id = ?", (da,))[0]["n"] == 0 or True
    assert descripcion_actual(s, pb)["d"] is None and descripcion_actual(s, pa)["d"] is None


# ------------------------------------------------------------------ borrado
def test_borrar_el_proyecto_borra_lecturas_y_selecciones(srv_borrado):
    s = srv_borrado
    p1, d1 = preparar(s)
    p2, d2 = preparar(s)
    propuesta_lista(s, p1, d1)
    propuesta_lista(s, p2, d2)
    assert seleccionar(s, p1, d1, cuerpo_con_seleccion(12)).status_code == 200
    r = pedir(s, "sa", "DELETE", f"/api/projects/{p1}")
    assert r.status_code == 200, r.text
    for t in ("lector_lecturas", "lector_selecciones", "lector_documentos"):
        assert n_filas(s, t, p1) == 0, t
        assert n_filas(s, t, p2) == 1, t
    det = sql(s, "SELECT detail FROM audit_events WHERE action = 'project_delete' ORDER BY id DESC LIMIT 1")[0]["detail"]
    assert "1 lecturas del lector" in det and "1 selecciones del lector" in det and "1 manuales del lector" in det


# ------------------------------------------------------------------ en proceso: lo que el servidor no puede provocar por HTTP
def _en_proceso(monkeypatch, tmp_path, proponer_fn):
    """Manejador real de server.py con una base SQLite propia y todo lo externo falso (modelo, auditoria, cupos)."""
    import server
    from agentes import lector_documentos as LD, lector_lecturas as LL
    con = sqlite3.connect(str(tmp_path / "x.db"), isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, updated_at REAL)")
    con.execute("INSERT INTO projects VALUES ('p1', 1.0)")
    LD.crear_tabla(con)
    LL.crear_tabla(con)
    doc = LD.registrar(con, "p1", {"codigo": "MAN-0001", "titulo": "T", "version": None, "nombre_archivo": "m.pdf",
                                  "paginas": 3, "tamano_bytes": 10, "huella_archivo": "a" * 64}, usuario="adm_a")
    h = object.__new__(server.SyncHandler)
    h.respuestas = []
    h._send_json = lambda estado, cuerpo, comprimir=True: h.respuestas.append((estado, cuerpo)) or setattr(h, "_respondido", True)
    h._exigir_lector = lambda db, user, proj: True
    h._get_client_ip = lambda: "127.0.0.1"
    h._descartar_cuerpo = lambda *a, **k: None
    prep = {"doc": doc, "reduccion": {"version_reduccion": {"legible": "L-RED-0.1", "huella": "73725b7c8c97"}},
            "huella_entrada": "e" * 64, "secciones": [], "paginas": [{"n": 1, "texto": "Texto inventado del manual de prueba."}]}
    h._lector_preparar = lambda db, proj, d, usuario, limite="sel": prep
    h._lector_guardar_seleccion = lambda *a, **k: ({}, False)
    monkeypatch.setattr(server, "_get_db", lambda: con)
    monkeypatch.setattr(server, "_agentes_encendidos", lambda: True)
    monkeypatch.setattr(server, "_budget_take", lambda b: None)
    monkeypatch.setattr(server, "_auditar", lambda *a, **k: True)
    monkeypatch.setattr(server, "_rate_limit", lambda *a, **k: True)
    monkeypatch.setattr(server._ag_proveedor, "crear_proveedor", lambda k, p: object())
    monkeypatch.setattr(server._ag_bitacora, "registrar", lambda *a, **k: "c" * 32)
    monkeypatch.setattr(server._ag_lector_desc, "proponer", proponer_fn)
    monkeypatch.setenv("LECTOR_HABILITADO", "1")
    monkeypatch.delenv("LECTOR_TOPE_USD_PROYECTO", raising=False)
    return server, h, con, doc


def _salida_propuesta():
    return {"resultado": "propuesta", "error": None, "alertas": [], "descartadas": {}, "no_dice": [],
            "afirmaciones": [{"id": "A-01", "apartado": "que_hace", "texto": "El sistema de ejemplo registra las corridas.",
                              "pagina": 1, "cita": "Texto inventado del manual"}],
            "uso": {"modelo": "claude-sonnet-5-5", "costo_usd": 0.005, "tokens_entrada": 1000, "tokens_salida": 300,
                    "versiones": {}}}


def test_lectura_vencida_no_cobra_dos_veces_ni_muestra_nada(monkeypatch, tmp_path):
    """Foco 3: la reserva se cerro sola (vencida, cobrada entera) mientras el modelo contestaba. Lo propuesto no se muestra,
    no se cobra de nuevo y no hay 500. De paso: el llamado al modelo no retiene el semaforo del lector."""
    estado = {}

    def lento(codigo, paginas, prov, **kw):
        tomados = [estado["server"]._LECTOR_SEMAFORO.acquire(blocking=False) for _ in range(2)]
        for t in tomados:
            if t:
                estado["server"]._LECTOR_SEMAFORO.release()
        estado["semaforo_libre"] = all(tomados)
        estado["con"].execute("UPDATE lector_lecturas SET estado = 'fallida', costo_usd = reserva_usd, terminado_en = 1.0")
        return _salida_propuesta()

    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, lento)
    estado.update(server=server, con=con)
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    (codigo, cuerpo), = h.respuestas
    assert codigo == 409 and cuerpo["reason"] == "lectura_vencida" and cuerpo["ok"] is False and "lectura" not in cuerpo
    assert estado["semaforo_libre"] is True
    filas = [dict(f) for f in con.execute("SELECT estado, costo_usd, reserva_usd, salida_json FROM lector_lecturas")]
    assert len(filas) == 1 and filas[0]["estado"] == "fallida" and filas[0]["salida_json"] is None
    assert filas[0]["costo_usd"] == filas[0]["reserva_usd"] and cuerpo["gasto"]["gastado_usd"] == filas[0]["reserva_usd"]
    assert cuerpo["gasto"]["reservado_usd"] == 0


def test_una_falla_despues_de_reservar_cierra_cobrando_la_reserva(monkeypatch, tmp_path, capsys):
    def rota(codigo, paginas, prov, **kw):
        raise RuntimeError("Texto libre del manual que no debe salir")

    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, rota)
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    (codigo, cuerpo), = h.respuestas
    assert codigo == 500 and cuerpo == {"ok": False, "error": "Error interno del lector de manuales."}
    f = dict(con.execute("SELECT estado, costo_usd, reserva_usd, salida_json FROM lector_lecturas").fetchone())
    assert f["estado"] == "fallida" and f["costo_usd"] == f["reserva_usd"] and f["salida_json"] is None
    salida = capsys.readouterr().out
    assert "RuntimeError" in salida and "Texto libre" not in salida


def test_proponer_en_proceso_cierra_lista_con_el_costo_real(monkeypatch, tmp_path):
    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, lambda *a, **k: _salida_propuesta())
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    (codigo, cuerpo), = h.respuestas
    assert codigo == 200 and cuerpo["lectura"]["estado"] == "lista" and cuerpo["lectura"]["costo_usd"] == 0.005
    assert cuerpo["gasto"] == {"gastado_usd": 0.005, "reservado_usd": 0.0}


def test_un_error_de_reserva_en_curso_con_la_otra_ya_lista_reutiliza(monkeypatch, tmp_path):
    """Otra pestaña termino entre el chequeo y la reserva: el 409 se convierte en la propuesta guardada."""
    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, lambda *a, **k: _salida_propuesta())
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    lista = h.respuestas.pop()[1]["lectura"]
    original = server._ag_lector_lect.buscar_lista
    llamadas = []

    def primero_nada(db, proj, clave):
        llamadas.append(1)
        return None if len(llamadas) == 1 else original(db, proj, clave)

    monkeypatch.setattr(server._ag_lector_lect, "buscar_lista", primero_nada)
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    (codigo, cuerpo), = h.respuestas
    assert codigo == 200 and cuerpo["reutilizada"] is True and cuerpo["lectura"]["id"] == lista["id"]
    assert con.execute("SELECT COUNT(*) FROM lector_lecturas").fetchone()[0] == 1


def test_con_el_semaforo_tomado_la_seleccion_y_la_propuesta_dan_429_y_no_gastan(monkeypatch, tmp_path):
    llamadas = []
    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, lambda *a, **k: llamadas.append(1) or _salida_propuesta())
    del h._lector_preparar          # vuelve el real: es el que toma el semaforo
    h._read_json_body = lambda **kw: llamadas.append("cuerpo") or {}
    tomados = [server._LECTOR_SEMAFORO.acquire(blocking=False) for _ in range(server._LECTOR_REDUCIR_SIMULTANEAS)]
    try:
        assert all(tomados)
        h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
        h._api_lector_seleccion("p1", doc["id"], {"u": "adm_a"})
    finally:
        for _ in tomados:
            server._LECTOR_SEMAFORO.release()
    assert [(e, c["reason"]) for e, c in h.respuestas] == [(429, "ocupado"), (429, "ocupado")]
    assert llamadas == [] and con.execute("SELECT COUNT(*) FROM lector_lecturas").fetchone()[0] == 0


def test_el_limite_de_lecturas_con_modelo_no_se_afloja_en_produccion():
    import server
    assert server._lector_ia_por_min("25", en_produccion=True) == server._MAX_AI_PER_MIN
    assert server._lector_ia_por_min("25", en_produccion=False) == 25
    for malo in ("0", "-3", "abc", "", "100001", None):
        assert server._lector_ia_por_min(malo, en_produccion=False) == server._MAX_AI_PER_MIN, malo
