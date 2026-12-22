"""
Tanda final de arreglos de servidor de la Entrega A (Reedi): origen de la descripcion al editar, estado del lector,
corridas de Reedi fuera de la ruta de Gampi, eventos, proyecto borrado a mitad de una lectura, ultima lista, techo en el
listado, cupo diario y tope global de llamadas simultaneas al modelo.

server.py real en procesos aparte (proveedor SIMULADO, base descartable) y, donde hace falta provocar una falla, el
manejador en proceso. Datos inventados. Cada prueba arma sus proyectos.
"""
import json
import sqlite3
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentes import proyecto as ag_proyecto
from test_lector_descripcion_rutas import (GUION_VALIDO, _en_proceso, _fixture, _salida_propuesta, aceptar, cuerpo_aceptar,
                                           cuerpo_con_seleccion, descripcion_actual, fijar_descripcion, n_filas, pedir,
                                           preparar, propuesta_lista, proponer, ruta, texto_de)
from test_lector_rutas import auditoria, sql

TEXTO = "El sistema LIMS Aurora registra y controla las corridas de análisis del Laboratorio Ejemplo. " * 3
HEX32 = "0123456789abcdef0123456789abcdef"


@pytest.fixture(scope="module")
def srv():
    yield from _fixture(GUION_VALIDO)


@pytest.fixture(scope="module")
def srv_apagado_lector():
    yield from _fixture(GUION_VALIDO, LECTOR_HABILITADO="0")


@pytest.fixture(scope="module")
def srv_cupo():
    """Cupo diario por usuario de 2 generaciones, tope del proyecto de USD 0.01 (una sola lectura entra)."""
    yield from _fixture(GUION_VALIDO, AI_DAILY_LIMIT_PER_USER="2", LECTOR_TOPE_USD_PROYECTO="0.01")


def origen_de(s, pid):
    crudo = descripcion_actual(s, pid)["o"]
    return None if crudo is None else json.loads(crudo)


def poner(s, pid, texto):
    r = pedir(s, "adm_a", "PUT", f"/api/projects/{pid}/descripcion", json={"descripcion_sistema": texto})
    assert r.status_code == 200, r.text
    return r


def aceptar_propuesta(s, pid, doc, ids=("A-01", "A-02")):
    from agentes import lector_descripcion as ld
    lec = propuesta_lista(s, pid, doc)
    codigo = sql(s, "SELECT codigo FROM lector_documentos WHERE id = ?", (doc,))[0]["codigo"]
    texto = ld.componer([a for a in lec["salida"]["afirmaciones"] if a["id"] in ids], codigo)
    r = aceptar(s, pid, lec["id"], cuerpo_aceptar(lec, ids, texto=texto))
    assert r.status_code == 200, r.text
    return lec, r.json()


# ------------------------------------------------------------------ 1. el PUT conserva de donde vino el texto
def test_put_sin_cambios_conserva_el_origen(srv):
    s = srv
    pid, doc = preparar(s)
    _lec, j = aceptar_propuesta(s, pid, doc)
    antes = origen_de(s, pid)
    assert antes["tipo"] == "documento"
    poner(s, pid, descripcion_actual(s, pid)["d"])
    assert origen_de(s, pid) == antes


def test_put_con_una_letra_distinta_deja_editado_con_previo(srv):
    s = srv
    pid, doc = preparar(s)
    lec, j = aceptar_propuesta(s, pid, doc)
    texto = descripcion_actual(s, pid)["d"]
    poner(s, pid, texto + "x")
    o = origen_de(s, pid)
    assert o["tipo"] == "editado" and o["por"] == "adm_a"
    assert o["previo"] == {"tipo": "documento", "documento": doc, "lectura": lec["id"], "paginas": [2, 3]}
    assert set(o) == {"tipo", "por", "en", "previo"}
    assert texto not in json.dumps(o)


def test_put_sobre_documento_editado_conserva_su_tipo_en_previo(srv):
    s = srv
    pid, doc = preparar(s)
    lec = propuesta_lista(s, pid, doc)
    editado = texto_de(lec, ("A-01", "A-02", "A-03")) + "\n\nNota propia de la persona."
    assert aceptar(s, pid, lec["id"], cuerpo_aceptar(lec, ("A-01", "A-02", "A-03"), texto=editado)).status_code == 200
    assert origen_de(s, pid)["tipo"] == "documento_editado"
    poner(s, pid, editado + " Otra frase.")
    assert origen_de(s, pid)["previo"] == {"tipo": "documento_editado", "documento": doc, "lectura": lec["id"],
                                           "paginas": [2, 3, 4]}


def test_editar_dos_veces_conserva_el_previo_original(srv):
    s = srv
    pid, doc = preparar(s)
    lec, _ = aceptar_propuesta(s, pid, doc)
    base = descripcion_actual(s, pid)["d"]
    poner(s, pid, base + "1")
    previo = origen_de(s, pid)["previo"]
    poner(s, pid, base + "12")
    o = origen_de(s, pid)
    assert o["tipo"] == "editado" and o["previo"] == previo and previo["lectura"] == lec["id"]
    poner(s, pid, base + "12")        # sin cambios: sigue igual
    assert origen_de(s, pid) == o


def test_put_editado_a_mano_no_inventa_previo_y_borrar_limpia(srv):
    s = srv
    pid, _doc = preparar(s)
    poner(s, pid, TEXTO)
    o = origen_de(s, pid)
    assert o["tipo"] == "editado" and "previo" not in o
    poner(s, pid, TEXTO + "y")
    assert "previo" not in origen_de(s, pid)
    poner(s, pid, None)
    assert descripcion_actual(s, pid) == {"d": None, "o": None}


def test_el_origen_con_previo_mal_formado_se_trata_sin_previo():
    class Db:
        def __init__(self, crudo):
            self.crudo = crudo

        def execute(self, *a):
            return self

        def fetchone(self):
            return {"descripcion_origen": self.crudo}

    ok = {"tipo": "editado", "por": "u", "en": 1.0,
          "previo": {"tipo": "documento", "documento": HEX32, "lectura": HEX32, "paginas": [1]}}
    assert ag_proyecto.leer_origen_descripcion(Db(json.dumps(ok)), "p") == ok
    for malo in ({"tipo": "documento", "documento": HEX32, "lectura": HEX32, "paginas": [1], "extra": 1},
                 {"tipo": "editado", "documento": HEX32, "lectura": HEX32, "paginas": [1]},
                 {"tipo": "documento", "documento": "no es id", "lectura": HEX32, "paginas": [1]},
                 {"tipo": "documento", "documento": HEX32, "lectura": HEX32, "paginas": ["1"]},
                 "texto libre", 7, None):
        crudo = {**ok, "previo": malo}
        leido = ag_proyecto.leer_origen_descripcion(Db(json.dumps(crudo)), "p")
        assert leido is not None and "previo" not in leido, malo


def test_guardar_descripcion_rechaza_un_previo_abierto():
    class Db:
        def execute(self, *a):
            raise AssertionError("no debia escribir")

    base = {"tipo": "editado", "por": "u", "en": 1.0}
    for previo in ({"tipo": "documento", "documento": HEX32, "lectura": HEX32, "paginas": [1], "texto": "libre"},
                   {"tipo": "otro", "documento": HEX32, "lectura": HEX32, "paginas": [1]}, "libre", []):
        with pytest.raises(ValueError):
            ag_proyecto.guardar_descripcion(Db(), "p", "texto", {**base, "previo": previo})


# ------------------------------------------------------------------ 2. estado del lector en /agentes/estado
def test_el_estado_informa_si_la_lectura_esta_habilitada(srv, srv_apagado_lector):
    for s, esperado in ((srv, True), (srv_apagado_lector, False)):
        pid = preparar(s)[0]
        j = pedir(s, "adm_a", "GET", f"/api/projects/{pid}/agentes/estado").json()
        assert j["lector"]["lectura_habilitada"] is esperado and j["lector"]["permitido"] is True
        listado = pedir(s, "adm_a", "GET", ruta(pid, "documentos")).json()
        assert (listado["lectura"]["motivo_no"] != "lector_no_habilitado") is esperado


# ------------------------------------------------------------------ 3 y 4. las corridas de Reedi no son de Gampi
def test_la_decision_de_gampi_no_acepta_una_corrida_de_reedi(srv):
    s = srv
    pid, doc = preparar(s)
    cid = propuesta_lista(s, pid, doc)["corrida_id"]
    assert cid
    antes = (descripcion_actual(s, pid), sql(s, "SELECT gamp_category FROM projects WHERE id = ?", (pid,)))
    for cuerpo in ({"decision": "rechazada", "categoria_final": None, "motivo": None},
                   {"decision": "aceptada", "categoria_final": "3", "categoria_vigente_vista": None}):
        r = pedir(s, "adm_a", "POST", f"/api/projects/{pid}/agentes/corridas/{cid}/decision", json=cuerpo)
        assert r.status_code == 404 and r.json() == {"ok": False, "reason": "corrida_no_encontrada",
                                                      "error": "Corrida no encontrada"}, r.text
    fila = sql(s, "SELECT decision FROM agent_runs WHERE id = ?", (cid,))[0]
    assert fila["decision"] is None
    assert antes == (descripcion_actual(s, pid), sql(s, "SELECT gamp_category FROM projects WHERE id = ?", (pid,)))


def test_leer_una_corrida_de_reedi_pide_lo_mismo_que_la_lectura(srv):
    s = srv
    pid, doc = preparar(s)
    lec = propuesta_lista(s, pid, doc)
    url = f"/api/projects/{pid}/agentes/corridas/{lec['corrida_id']}"
    r = pedir(s, "adm_a", "GET", url)
    assert r.status_code == 200 and r.json()["corrida"]["agente"] == "lector_descripcion", r.text
    for u in ("ana_a", "aud_a"):              # leen documentos pero no tienen usar_ia: igual que GET /lector/lecturas/{id}
        asi = pedir(s, u, "GET", ruta(pid, f"lecturas/{lec['id']}"))
        r = pedir(s, u, "GET", url)
        assert r.status_code == asi.status_code and r.status_code in (403, 404), (u, r.status_code, asi.status_code)
        assert r.json().get("corrida") is None
    r = pedir(s, "adm_b", "GET", url)
    assert r.status_code == 404
    r = pedir(s, "sa", "GET", url)
    assert r.status_code == 403


def test_la_corrida_de_reedi_exige_el_permiso_del_lector_y_la_de_gampi_no(monkeypatch):
    """Quien lee documentos pero no usa IA no ve una corrida de Reedi (su salida lleva fragmentos del manual)."""
    import server
    h = object.__new__(server.SyncHandler)
    respuestas, pedidos = [], []
    h._send_json = lambda estado, cuerpo, comprimir=True: respuestas.append((estado, cuerpo))
    h._exigir = lambda db, user, permiso, proj=None: pedidos.append(("exigir", permiso)) or True
    h._exigir_lector = lambda db, user, proj: pedidos.append(("lector", None)) or False
    monkeypatch.setattr(server, "_get_db", lambda: object())
    monkeypatch.setattr(server, "_textos_guia_agentes", lambda: {})
    cid = "a" * 32
    for agente, vio in (("lector_descripcion", True), ("clasificador_gamp", False)):
        respuestas.clear()
        pedidos.clear()
        monkeypatch.setattr(server._ag_bitacora, "obtener", lambda db, c, a=agente: {"id": c, "project_id": "p1", "agente": a})
        h._api_agentes_corrida_uno("p1", cid, {"u": "x"})
        assert (("lector", None) in pedidos) is vio, agente
        assert (respuestas == []) is vio, agente         # negado por el permiso del lector: no se envio la corrida


# ------------------------------------------------------------------ 5. eventos
def _con_eventos(monkeypatch, server):
    eventos = []
    monkeypatch.setattr(server, "_auditar", lambda db, user, accion, proj, doc, texto, ip: eventos.append((accion, texto)) or True)
    return eventos


def _reserva_colgada(con, doc_id, monto=0.2, desde=3600):
    con.execute("INSERT INTO lector_lecturas (id, project_id, documento_id, tipo, clave, huella_texto, paginas_json, "
                "caracteres, modelo, versiones_json, estado, reserva_usd, creado_por, creado_en) "
                "VALUES (?, 'p1', ?, 'descripcion', ?, ?, '[]', 10, 'claude-sonnet-5-5', '{}', 'en_curso', ?, 'adm_a', ?)",
                ("b" * 32, doc_id, "c" * 64, "d" * 64, monto, time.time() - desde))


def test_la_barrida_de_reservas_vencidas_deja_su_evento(monkeypatch, tmp_path):
    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, lambda *a, **k: _salida_propuesta())
    eventos = _con_eventos(monkeypatch, server)
    _reserva_colgada(con, doc["id"], 0.2)
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    assert h.respuestas[0][0] == 200
    barridas = [t for a, t in eventos if a == "lector_lectura_vencida"]
    assert len(barridas) == 1 and "b" * 32 in barridas[0] and "USD 0.2" in barridas[0]
    assert "MAN-0001" not in barridas[0]


def test_sin_reservas_vencidas_no_hay_evento_de_barrida(monkeypatch, tmp_path):
    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, lambda *a, **k: _salida_propuesta())
    eventos = _con_eventos(monkeypatch, server)
    _reserva_colgada(con, doc["id"], 0.2, desde=10)         # reciente: no vence
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    assert [a for a, _ in eventos if a == "lector_lectura_vencida"] == []


def test_la_barrida_tambien_deja_evento_si_el_tope_rechaza_el_pedido(monkeypatch, tmp_path):
    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, lambda *a, **k: _salida_propuesta())
    eventos = _con_eventos(monkeypatch, server)
    monkeypatch.setenv("LECTOR_TOPE_USD_PROYECTO", "0.2")
    _reserva_colgada(con, doc["id"], 0.2)
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    assert h.respuestas[0][0] == 409 and h.respuestas[0][1]["reason"] == "tope_proyecto"
    assert len([a for a, _ in eventos if a == "lector_lectura_vencida"]) == 1


def test_una_falla_despues_de_reservar_deja_un_evento_de_corrida_fallida(monkeypatch, tmp_path):
    def rota(codigo, paginas, prov, **kw):
        raise RuntimeError("Texto libre del manual que no debe salir")

    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, rota)
    eventos = _con_eventos(monkeypatch, server)
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    assert h.respuestas[0][0] == 500
    lid = con.execute("SELECT id FROM lector_lecturas").fetchone()[0]
    fallas = [t for a, t in eventos if a == "agente_corrida"]
    assert len(fallas) == 1 and lid in fallas[0] and "error interno" in fallas[0] and "USD" in fallas[0]
    assert "Texto libre" not in fallas[0] and "RuntimeError" not in fallas[0]


def test_aceptar_deja_largo_y_huella_de_lo_que_reemplaza(srv):
    s = srv
    pid, doc = preparar(s)
    previa = "Descripción previa escrita por la persona del Laboratorio Ejemplo. " * 5
    sha = fijar_descripcion(s, pid, previa)
    lec = propuesta_lista(s, pid, doc)
    r = aceptar(s, pid, lec["id"], cuerpo_aceptar(lec, vista=sha, reemplazar=True))
    assert r.status_code == 200, r.text
    ev = [e for e in auditoria(s, pid) if e["action"] == "lector_descripcion_aceptada"]
    assert len(ev) == 1
    assert f"Reemplaza una descripción de {len(previa.strip())} caracteres, huella {sha[:12]}" in ev[0]["detail"]
    assert "Descripción previa" not in ev[0]["detail"]
    pid2, doc2 = preparar(s)
    lec2 = propuesta_lista(s, pid2, doc2)
    assert aceptar(s, pid2, lec2["id"], cuerpo_aceptar(lec2)).status_code == 200
    ev2 = [e for e in auditoria(s, pid2) if e["action"] == "lector_descripcion_aceptada"]
    assert "No había descripción previa" in ev2[0]["detail"]


# ------------------------------------------------------------------ 6. el proyecto se borro con la lectura en vuelo
def _borrar_proyecto(con):
    con.execute("DELETE FROM lector_lecturas WHERE project_id = 'p1'")
    con.execute("DELETE FROM lector_documentos WHERE project_id = 'p1'")
    con.execute("DELETE FROM projects WHERE id = 'p1'")


def test_el_proyecto_borrado_durante_el_modelo_no_deja_corrida_ni_filas(monkeypatch, tmp_path):
    estado = {}

    def borra(codigo, paginas, prov, **kw):
        _borrar_proyecto(estado["con"])
        return _salida_propuesta()

    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, borra)
    estado["con"] = con
    corridas, eventos = [], _con_eventos(monkeypatch, server)
    monkeypatch.setattr(server._ag_bitacora, "registrar", lambda *a, **k: corridas.append(1) or "c" * 32)
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    (codigo, cuerpo), = h.respuestas
    assert codigo == 404 and cuerpo["reason"] == "sin_acceso"
    assert corridas == [] and con.execute("SELECT COUNT(*) FROM lector_lecturas").fetchone()[0] == 0
    assert [a for a, _ in eventos if a == "agente_corrida"] == []


def test_el_proyecto_borrado_antes_de_reservar_no_deja_reserva_huerfana(monkeypatch, tmp_path):
    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, lambda *a, **k: _salida_propuesta())
    llamadas = []
    monkeypatch.setattr(server._ag_lector_desc, "proponer", lambda *a, **k: llamadas.append(1) or _salida_propuesta())
    original = h._lector_guardar_seleccion

    def borra_y_sigue(*a, **k):
        _borrar_proyecto(con)
        return original(*a, **k)

    h._lector_guardar_seleccion = borra_y_sigue
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    (codigo, cuerpo), = h.respuestas
    assert codigo == 404 and llamadas == [] and con.execute("SELECT COUNT(*) FROM lector_lecturas").fetchone()[0] == 0


def test_hay_una_sola_proyecto_existe_y_es_la_del_nucleo_de_permisos():
    import inspect
    import re as _re
    import server
    fuente = Path(server.__file__).read_text(encoding="utf-8")
    assert len(_re.findall(r"^def _proyecto_existe\(", fuente, _re.M)) == 1
    codigo = inspect.getsource(server._proyecto_existe)
    assert "_is_valid_proj_id" in codigo and "isinstance(project_id, str)" in codigo
    assert inspect.getsourcelines(server._proyecto_existe)[1] < inspect.getsourcelines(server.decidir)[1]


def test_gampi_tampoco_registra_la_corrida_de_un_proyecto_borrado():
    import server

    class Db:
        def __init__(self, n):
            self.n = n
            self.consultas = 0

        def execute(self, sql, params):
            assert "FROM projects WHERE id = ?" in sql and params == ("p1",)
            self.consultas += 1
            return self

        def fetchone(self):
            return {"n": self.n} if self.n else None

    assert server._proyecto_existe(Db(1), "p1") is True and server._proyecto_existe(Db(0), "p1") is False
    nunca = Db(1)       # un id que no es de proyecto (o que no es texto) se niega sin consultar la base
    assert server._proyecto_existe(nunca, "../x") is False and server._proyecto_existe(nunca, None) is False
    assert nunca.consultas == 0


def _gampi_en_proceso(monkeypatch, tmp_path, clasificar):
    import server
    con = sqlite3.connect(str(tmp_path / "g.db"), isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE projects (id TEXT PRIMARY KEY)")
    con.execute("INSERT INTO projects (id) VALUES ('p1')")
    h = object.__new__(server.SyncHandler)
    h.respuestas = []
    h._send_json = lambda estado, cuerpo, comprimir=True: h.respuestas.append((estado, cuerpo))
    h._exigir = lambda *a, **k: True
    h._get_client_ip = lambda: "127.0.0.1"
    h._leer_cuerpo_agentes = lambda extra=None: {}
    registradas, eventos = [], []
    monkeypatch.setattr(server, "_get_db", lambda: con)
    monkeypatch.setattr(server, "_rate_limit", lambda *a, **k: True)
    monkeypatch.setattr(server, "_agentes_encendidos", lambda: True)
    monkeypatch.setattr(server, "_budget_take", lambda b: None)
    monkeypatch.setattr(server._red_bloqueo, "del_proyecto", lambda *a, **k: None)   # la base es falsa: sin cierre
    monkeypatch.setattr(server, "_get_api_key", lambda: "k")
    monkeypatch.setattr(server, "_auditar", lambda *a, **k: eventos.append(a[2]) or True)
    monkeypatch.setattr(server, "_textos_guia_agentes", lambda: {})
    monkeypatch.setattr(server._ag_proyecto, "estado_consentimiento", lambda db, p: {"vigente": True})
    monkeypatch.setattr(server._ag_proyecto, "leer_descripcion", lambda db, p: "Descripcion inventada del LIMS Aurora. " * 8)
    monkeypatch.setattr(server._ag_contrato, "validar_entrada", lambda t: t)
    monkeypatch.setattr(server._ag_proveedor, "crear_proveedor", lambda k, p: object())
    monkeypatch.setattr(server._ag_clasificador, "clasificar", clasificar)
    monkeypatch.setattr(server._ag_bitacora, "registrar", lambda *a, **k: registradas.append(1) or "c" * 32)
    return server, h, con, registradas, eventos


def test_gampi_con_el_proyecto_borrado_durante_la_corrida_no_deja_corrida_ni_evento(monkeypatch, tmp_path):
    estado = {}

    def borra(texto, prov):
        estado["con"].execute("DELETE FROM projects WHERE id = 'p1'")
        return {"resultado": "ok", "categoria_propuesta": "3", "uso": {}}

    server, h, con, registradas, eventos = _gampi_en_proceso(monkeypatch, tmp_path, borra)
    estado["con"] = con
    h._api_agente_clasificador_gamp("p1", {"u": "adm_a"})
    (codigo, cuerpo), = h.respuestas
    assert codigo == 404 and cuerpo["reason"] == "sin_acceso"
    assert registradas == [] and eventos == []


def test_gampi_con_el_proyecto_en_pie_registra_la_corrida(monkeypatch, tmp_path):       # control positivo del anterior
    server, h, con, registradas, eventos = _gampi_en_proceso(
        monkeypatch, tmp_path, lambda texto, prov: {"resultado": "ok", "categoria_propuesta": "3", "uso": {}})
    h._api_agente_clasificador_gamp("p1", {"u": "adm_a"})
    assert h.respuestas[0][0] == 200 and registradas == [1] and eventos == ["agente_corrida"]


# ------------------------------------------------------------------ 7 y 8. listado: ultima lista y techo
def test_el_listado_alcanza_la_ultima_lista_aunque_haya_una_posterior_fallida(srv):
    s = srv
    pid, doc = preparar(s)
    lec = propuesta_lista(s, pid, doc)
    from _permisos_helper import _con
    con = _con(s.db_path)
    try:
        con.execute("INSERT INTO lector_lecturas (id, project_id, documento_id, tipo, clave, huella_texto, paginas_json, "
                    "caracteres, modelo, versiones_json, estado, reserva_usd, costo_usd, creado_por, creado_en, terminado_en) "
                    "VALUES (?, ?, ?, 'descripcion', ?, ?, '[]', 10, 'claude-sonnet-5-5', '{}', 'fallida', 0.1, 0.1, "
                    "'adm_a', ?, ?)", ("e" * 32, pid, doc, "f" * 64, "1" * 64, time.time() + 5, time.time() + 6))
        con.commit()
    finally:
        con.close()
    d = pedir(s, "adm_a", "GET", ruta(pid, "documentos")).json()["documentos"][0]
    assert d["ultima_propuesta"]["id"] == "e" * 32 and d["ultima_propuesta"]["estado"] == "fallida"
    assert d["ultima_lista"] == {"id": lec["id"], "estado": "lista", "creado_en": lec["creado_en"], "afirmaciones": 3}


def test_el_listado_sin_propuestas_no_tiene_ultima_lista(srv):
    pid, _doc = preparar(srv)
    d = pedir(srv, "adm_a", "GET", ruta(pid, "documentos")).json()["documentos"][0]
    assert d["ultima_propuesta"] is None and d["ultima_lista"] is None


def test_el_listado_informa_el_techo_de_la_seleccion_guardada_con_la_misma_cuenta(srv):
    from test_lector_descripcion_rutas import seleccionar
    s = srv
    pid, doc = preparar(s)
    d = pedir(s, "adm_a", "GET", ruta(pid, "documentos")).json()["documentos"][0]
    assert d["estimado_usd"] is None and d["techo_usd"] is None        # sin seleccion guardada
    cuerpo = cuerpo_con_seleccion(12)
    sel = seleccionar(s, pid, doc, cuerpo).json()
    d = pedir(s, "adm_a", "GET", ruta(pid, "documentos")).json()["documentos"][0]
    assert d["estimado_usd"] == sel["estimado_usd"] and d["techo_usd"] == sel["techo_usd"] and d["techo_usd"] > 0
    lec = proponer(s, pid, doc, cuerpo).json()["lectura"]
    assert lec["reserva_usd"] == sel["techo_usd"]                      # lo que se reservo es lo que se mostro


# ------------------------------------------------------------------ 9. cupo diario
def _contador_de_cupo(monkeypatch, server, agotado=False):
    tomas = []

    def tomar(buckets):
        tomas.append([b[0] for b in buckets])
        return buckets[0] if agotado and len(tomas) == 1 else None

    monkeypatch.setattr(server, "_budget_take", tomar)
    return tomas


def test_un_409_por_tope_del_proyecto_no_gasta_cupo(monkeypatch, tmp_path):
    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, lambda *a, **k: _salida_propuesta())
    tomas = _contador_de_cupo(monkeypatch, server)
    monkeypatch.setenv("LECTOR_TOPE_USD_PROYECTO", "0.001")
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    assert h.respuestas[0][0] == 409 and h.respuestas[0][1]["reason"] == "tope_proyecto" and tomas == []


def test_un_409_por_lectura_en_curso_no_gasta_cupo(monkeypatch, tmp_path):
    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, lambda *a, **k: _salida_propuesta())
    from agentes import lector_lecturas as LL

    def en_curso(*a, **k):
        raise LL.ErrorLectura("lectura_en_curso", "Ya hay una lectura igual en curso.")

    monkeypatch.setattr(server._ag_lector_lect, "reservar", en_curso)
    tomas = _contador_de_cupo(monkeypatch, server)
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    assert h.respuestas[0][0] == 409 and tomas == []


def test_el_cupo_se_toma_con_la_reserva_hecha_y_si_no_alcanza_se_anula_sin_costo(monkeypatch, tmp_path):
    llamadas = []
    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, lambda *a, **k: llamadas.append(1) or _salida_propuesta())
    vistas = []

    def tomar(buckets):
        vistas.append(con.execute("SELECT COUNT(*) FROM lector_lecturas WHERE estado = 'en_curso'").fetchone()[0])
        return buckets[0] if len(vistas) == 1 else None      # el tope diario por usuario esta agotado

    monkeypatch.setattr(server, "_budget_take", tomar)
    monkeypatch.setattr(server, "_send_security_alert", lambda *a, **k: None)
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    (codigo, cuerpo), = h.respuestas
    assert codigo == 429 and cuerpo["reason"] == "tope_generaciones"
    assert vistas[0] == 1                                    # al tomar el cupo la reserva ya existia
    filas = [dict(f) for f in con.execute("SELECT estado, costo_usd, corrida_id, salida_json FROM lector_lecturas")]
    assert llamadas == [] and filas == [{"estado": "fallida", "costo_usd": 0.0, "corrida_id": None, "salida_json": None}]
    assert cuerpo_gasto(con) == 0 and server._LECTOR_MODELO_EN_CURSO == 0


def cuerpo_gasto(con):
    return con.execute("SELECT COALESCE(SUM(costo_usd), 0) FROM lector_lecturas").fetchone()[0]


def test_con_la_misma_lectura_ya_lista_no_se_gasta_cupo_ni_lugar(monkeypatch, tmp_path):
    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, lambda *a, **k: _salida_propuesta())
    tomas = _contador_de_cupo(monkeypatch, server)
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    assert len(tomas) == 1
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    assert h.respuestas[1][1]["reutilizada"] is True and len(tomas) == 1


# ------------------------------------------------------------------ 10. tope global de llamadas simultaneas al modelo
def test_la_config_de_simultaneas_falla_cerrada(monkeypatch):
    from agentes import lector_lecturas as LL
    monkeypatch.delenv("LECTOR_MAX_SIMULTANEAS", raising=False)
    assert LL.max_simultaneas() == 4
    for ok, n in (("1", 1), (" 7 ", 7), ("64", 64), ("", 4)):
        monkeypatch.setenv("LECTOR_MAX_SIMULTANEAS", ok)
        assert LL.max_simultaneas() == n, ok
    for malo in ("0", "-1", "65", "abc", "2.5", "1e1", "٣", "9999", "+3", "0x4"):
        monkeypatch.setenv("LECTOR_MAX_SIMULTANEAS", malo)
        assert LL.max_simultaneas() is None, malo


def test_sin_lugar_responde_503_lector_ocupado_sin_reservar_ni_gastar_cupo(monkeypatch, tmp_path):
    import server
    estado = {}

    def lento(codigo, paginas, prov, **kw):
        # mientras el primer pedido espera al modelo entra otro, con otra seleccion: no hay lugar
        estado["adentro"] = con_.execute("SELECT COUNT(*) FROM lector_lecturas").fetchone()[0]
        estado["tomas_antes"] = len(tomas)
        h_._lector_guardar_seleccion = lambda *a, **k: ({}, False)
        h_.respuestas_nested = len(h_.respuestas)
        h_._api_lector_proponer("p1", doc_["id"], {"u": "otra"})
        estado["lecturas_despues"] = con_.execute("SELECT COUNT(*) FROM lector_lecturas").fetchone()[0]
        estado["tomas_despues"] = len(tomas)
        return _salida_propuesta()

    server_, h_, con_, doc_ = _en_proceso(monkeypatch, tmp_path, lento)
    tomas = _contador_de_cupo(monkeypatch, server_)
    monkeypatch.setenv("LECTOR_MAX_SIMULTANEAS", "1")
    h_._api_lector_proponer("p1", doc_["id"], {"u": "adm_a"})
    anidada, principal = h_.respuestas
    assert anidada[0] == 503 and anidada[1]["reason"] == "lector_ocupado" and anidada[1]["ok"] is False
    assert principal[0] == 200
    assert estado["adentro"] == 1 and estado["lecturas_despues"] == 1          # la anidada no reservo
    assert estado["tomas_despues"] == estado["tomas_antes"]                  # ni gasto cupo
    assert server_._LECTOR_MODELO_EN_CURSO == 0                               # se libero


def test_el_lugar_se_libera_siempre(monkeypatch, tmp_path):
    def rota(*a, **k):
        raise RuntimeError("x")

    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, rota)
    monkeypatch.setenv("LECTOR_MAX_SIMULTANEAS", "1")
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    assert h.respuestas[0][0] == 500 and server._LECTOR_MODELO_EN_CURSO == 0
    monkeypatch.setattr(server._ag_lector_desc, "proponer", lambda *a, **k: _salida_propuesta())
    con.execute("UPDATE lector_lecturas SET estado = 'fallida', costo_usd = 0.1")
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    assert h.respuestas[1][0] == 200 and server._LECTOR_MODELO_EN_CURSO == 0


def test_simultaneas_mal_configuradas_503_sin_reservar_ni_gastar_cupo(monkeypatch, tmp_path):
    llamadas = []
    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, lambda *a, **k: llamadas.append(1) or _salida_propuesta())
    tomas = _contador_de_cupo(monkeypatch, server)
    for malo in ("0", "abc"):
        monkeypatch.setenv("LECTOR_MAX_SIMULTANEAS", malo)
        h.respuestas.clear()
        h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
        assert h.respuestas[0][0] == 503 and h.respuestas[0][1]["reason"] == "simultaneas_mal_configuradas"
    assert llamadas == [] and tomas == [] and con.execute("SELECT COUNT(*) FROM lector_lecturas").fetchone()[0] == 0


def test_con_postgres_la_conexion_se_suelta_durante_el_modelo_y_se_vuelve_a_tomar(monkeypatch, tmp_path):
    import db_adapter
    eventos = []
    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, lambda *a, **k: eventos.append("modelo") or _salida_propuesta())
    monkeypatch.setattr(db_adapter, "USE_PG", True)
    monkeypatch.setattr(server, "_release_db", lambda: eventos.append("soltar"))
    de_antes = server._get_db
    monkeypatch.setattr(server, "_get_db", lambda: eventos.append("tomar") or de_antes())
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    assert h.respuestas[0][0] == 200
    assert eventos.index("soltar") < eventos.index("modelo") < len(eventos) - 1 - eventos[::-1].index("tomar")
    assert eventos[eventos.index("soltar") + 1] == "modelo" and eventos[eventos.index("modelo") + 1] == "tomar"


def test_con_sqlite_no_se_cierra_la_conexion_durante_el_modelo(monkeypatch, tmp_path):
    import db_adapter
    eventos = []
    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, lambda *a, **k: _salida_propuesta())
    monkeypatch.setattr(db_adapter, "USE_PG", False)
    monkeypatch.setattr(server, "_release_db", lambda: eventos.append("soltar"))
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    assert h.respuestas[0][0] == 200 and eventos == []


# ------------------------------------------------------------------ ronda 2
class _Grabadora:
    """Envuelve la conexion de SQLite y anota cada sentencia, para probar que una conexion ya devuelta no se toca."""
    def __init__(self, con, anotaciones):
        self._con, self.anotaciones = con, anotaciones

    def execute(self, sql, *a):
        self.anotaciones.append(sql.split()[0].upper())
        return self._con.execute(sql, *a)

    def __getattr__(self, nombre):
        return getattr(self._con, nombre)


def test_con_postgres_si_no_se_puede_retomar_la_conexion_no_se_toca_la_base_y_el_lugar_se_libera(monkeypatch, tmp_path):
    import db_adapter
    anotaciones, salidas = [], []
    estado = {}

    def modelo(*a, **k):
        estado["despues_del_modelo"] = len(anotaciones)
        return _salida_propuesta()

    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, modelo)
    grabadora = _Grabadora(con, anotaciones)
    llamadas = []

    def get_db():
        llamadas.append(1)
        if estado.get("soltada"):
            raise ConnectionError("Texto libre del manual que no debe salir")
        return grabadora

    monkeypatch.setattr(db_adapter, "USE_PG", True)
    monkeypatch.setattr(server, "_get_db", get_db)
    monkeypatch.setattr(server, "_release_db", lambda: estado.__setitem__("soltada", True))
    monkeypatch.setattr(server, "_db_rollback_quiet", lambda db: anotaciones.append("ROLLBACK-QUIET"))
    monkeypatch.setattr(server, "_auditar", lambda *a, **k: salidas.append(a) or True)
    monkeypatch.setattr(server._ag_bitacora, "registrar", lambda *a, **k: anotaciones.append("REGISTRAR") or "c" * 32)
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    (codigo, cuerpo), = h.respuestas
    assert codigo == 500 and cuerpo["ok"] is False and "Texto libre" not in json.dumps(cuerpo)
    assert len(anotaciones) == estado["despues_del_modelo"]            # ni una sentencia mas sobre la conexion vieja
    assert salidas == [] or all(a[2] != "agente_corrida" for a in salidas)
    assert server._LECTOR_MODELO_EN_CURSO == 0
    assert con.execute("SELECT estado FROM lector_lecturas").fetchone()[0] == "en_curso"      # vence sola a los 15 minutos


def test_con_postgres_si_el_modelo_falla_y_no_se_puede_retomar_tampoco_se_toca_la_base(monkeypatch, tmp_path):
    import db_adapter
    anotaciones, estado = [], {}

    def rota(*a, **k):
        estado["n"] = len(anotaciones)
        raise RuntimeError("x")

    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, rota)
    grabadora = _Grabadora(con, anotaciones)

    def get_db():
        if estado.get("soltada"):
            raise ConnectionError("x")
        return grabadora

    monkeypatch.setattr(db_adapter, "USE_PG", True)
    monkeypatch.setattr(server, "_get_db", get_db)
    monkeypatch.setattr(server, "_release_db", lambda: estado.__setitem__("soltada", True))
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    assert h.respuestas[0][0] == 500 and len(anotaciones) == estado["n"] and server._LECTOR_MODELO_EN_CURSO == 0


def test_el_envoltorio_de_postgres_devuelto_al_pool_queda_inutilizable():
    """Sin conectar a nada: db_adapter se importa en un proceso aparte con una URL de Postgres falsa y un pool de juguete."""
    import os
    import subprocess
    codigo = (
        "import db_adapter as d\n"
        "devueltas = []\n"
        "class Pool:\n"
        "    def putconn(self, raw, close=False): devueltas.append(raw)\n"
        "class Raw:\n"
        "    autocommit = False\n"
        "d._pg_pool = Pool()\n"
        "c = d._PGConn(Raw())\n"
        "c.close()\n"
        "assert len(devueltas) == 1\n"
        "try:\n"
        "    c.execute('SELECT 1')\n"
        "    raise SystemExit('uso una conexion devuelta')\n"
        "except RuntimeError:\n"
        "    pass\n"
        "c.commit(); c.rollback()\n"
        "c.close()\n"
        "assert len(devueltas) == 1\n"
        "print('ok')\n")
    env = {**os.environ, "DATABASE_URL": "postgresql://u:p@127.0.0.1:1/x", "SV_SIN_DOTENV": "1"}
    r = subprocess.run([sys.executable, "-c", codigo], cwd=str(Path(__file__).resolve().parent.parent), env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stderr[-500:]


# M1
class _DbAlter:
    def __init__(self, sondeos):
        self.sondeos, self.llamadas = list(sondeos), []

    def executescript(self, _):
        pass

    def execute(self, sql, *a):
        self.llamadas.append(sql)
        if sql.startswith("ALTER"):
            raise RuntimeError("duplicate column name")
        if "largo_mensaje" in sql and sql.startswith("SELECT"):
            if self.sondeos.pop(0) == "falla":
                raise RuntimeError("no such column")


def test_si_el_alter_falla_pero_otro_proceso_ya_agrego_la_columna_la_tabla_sigue_disponible(monkeypatch):
    from agentes import lector_seleccion as LS
    monkeypatch.setattr(LS, "_TABLA_OK", True)
    db = _DbAlter(["falla", "ok"])
    LS.crear_tabla(db)
    assert LS.tabla_disponible() is True and sum(1 for s in db.llamadas if "largo_mensaje" in s and s.startswith("SELECT")) == 2


def test_si_el_alter_falla_y_la_columna_sigue_sin_estar_la_tabla_no_esta_disponible(monkeypatch):
    from agentes import lector_seleccion as LS
    monkeypatch.setattr(LS, "_TABLA_OK", True)
    LS.crear_tabla(_DbAlter(["falla", "falla"]))
    assert LS.tabla_disponible() is False


# M3
class _DbCierraOtro:
    """Antes del UPDATE de vencidas, 'otro proceso' cierra una de las dos reservas colgadas."""
    def __init__(self, con, id_ajena):
        self._con, self.id_ajena, self.hecho = con, id_ajena, False

    def execute(self, sql, *a):
        if not self.hecho and sql.startswith("UPDATE lector_lecturas SET estado = 'fallida'"):
            self.hecho = True
            self._con.execute("UPDATE lector_lecturas SET estado = 'lista', costo_usd = 0.01, terminado_en = 1.0 WHERE id = ?",
                              (self.id_ajena,))
        return self._con.execute(sql, *a)

    def __getattr__(self, nombre):
        return getattr(self._con, nombre)


def test_el_evento_de_vencidas_nombra_solo_las_que_el_update_cerro(tmp_path):
    from agentes import lector_lecturas as LL
    con = sqlite3.connect(str(tmp_path / "m3.db"), isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, updated_at REAL)")
    con.execute("INSERT INTO projects (id, updated_at) VALUES ('p1', 1.0)")
    from agentes import lector_documentos as LD
    LD.crear_tabla(con)
    LL.crear_tabla(con)
    doc = LD.registrar(con, "p1", {"codigo": "MAN-0001", "titulo": "T", "version": None, "nombre_archivo": "m.pdf",
                                  "paginas": 3, "tamano_bytes": 10, "huella_archivo": "a" * 64}, usuario="adm_a")
    for i, letra in enumerate("bc"):
        con.execute("INSERT INTO lector_lecturas (id, project_id, documento_id, tipo, clave, huella_texto, paginas_json, "
                    "caracteres, modelo, versiones_json, estado, reserva_usd, creado_por, creado_en) "
                    "VALUES (?, 'p1', ?, 'descripcion', ?, ?, '[]', 10, 'm', '{}', 'en_curso', 0.2, 'adm_a', ?)",
                    (letra * 32, doc["id"], letra * 64, "d" * 64, time.time() - 3600))
    barridas = []
    LL.reservar(_DbCierraOtro(con, "b" * 32), "p1", doc["id"], tipo="descripcion", clave="e" * 64, huella_texto="f" * 64,
                paginas=[1], caracteres=10, modelo="m", versiones={}, reserva_usd=0.1, tope=5.0, usuario="adm_a",
                barridas=barridas)
    assert barridas == [("c" * 32, 0.2)]


# M2/M4/M5
def test_la_rama_tope_proyecto_informa_la_auditoria_pendiente(monkeypatch, tmp_path):
    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, lambda *a, **k: _salida_propuesta())
    h._lector_guardar_seleccion = lambda *a, **k: ({}, True)
    monkeypatch.setenv("LECTOR_TOPE_USD_PROYECTO", "0.001")
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    (codigo, cuerpo), = h.respuestas
    assert codigo == 409 and cuerpo["reason"] == "tope_proyecto" and cuerpo["auditoria_pendiente"] is True


def test_la_rama_tope_proyecto_sin_pendiente_no_agrega_el_campo(monkeypatch, tmp_path):
    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, lambda *a, **k: _salida_propuesta())
    monkeypatch.setenv("LECTOR_TOPE_USD_PROYECTO", "0.001")
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    assert "auditoria_pendiente" not in h.respuestas[0][1]


def test_la_falla_tras_registrar_la_corrida_lleva_su_id_en_el_evento(monkeypatch, tmp_path):
    server, h, con, doc = _en_proceso(monkeypatch, tmp_path, lambda *a, **k: _salida_propuesta())
    eventos = _con_eventos(monkeypatch, server)

    def rota(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(server._ag_lector_lect, "cerrar", rota)
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    assert h.respuestas[0][0] == 500
    fallas = [t for a, t in eventos if a == "agente_corrida"]
    assert len(fallas) == 1 and ("Corrida " + "c" * 32) in fallas[0] and "Corrida -" not in fallas[0]


def test_los_comentarios_del_lector_dicen_lo_que_hacen():
    import inspect
    import server
    src = inspect.getsource(server.SyncHandler._lector_anular)
    assert "se borra" not in src and "fallida" in src
    assert "no queda fila" not in inspect.getsource(server.SyncHandler._lector_proponer)


# permiso de GET corrida de Reedi con permisos reales
def _handler_de_corridas(monkeypatch, tmp_path, agente):
    import server
    con = sqlite3.connect(str(tmp_path / "pc.db"), isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE projects (id TEXT PRIMARY KEY)")
    con.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT, is_active INTEGER)")
    con.execute("CREATE TABLE project_access (user_id INTEGER, project_id TEXT)")
    con.execute("INSERT INTO projects (id) VALUES ('p1')")
    for i, u in enumerate(("solo_docs", "adm_a"), 1):
        con.execute("INSERT INTO users VALUES (?, ?, 1)", (i, u))
        con.execute("INSERT INTO project_access VALUES (?, 'p1')", (i,))
    h = object.__new__(server.SyncHandler)
    h.respuestas = []
    h._send_json = lambda estado, cuerpo, comprimir=True: h.respuestas.append((estado, cuerpo))
    monkeypatch.setattr(server, "_get_db", lambda: con)
    monkeypatch.setattr(server, "_textos_guia_agentes", lambda: {})
    monkeypatch.setattr(server._ag_bitacora, "obtener", lambda db, c: {"id": c, "project_id": "p1", "agente": agente})
    # un rol que lee documentos y NO tiene usar_ia, editar_ficha ni nada del lector (ningun rol real lo tiene)
    monkeypatch.setitem(server._ACCIONES_POR_ROL, "solo_docs", frozenset({"ver_proyecto", "leer_documentos"}))
    return server, h


def test_el_permiso_de_leer_una_corrida_de_reedi_es_el_del_lector_con_permisos_reales(monkeypatch, tmp_path):
    cid = "a" * 32
    server, h = _handler_de_corridas(monkeypatch, tmp_path, "lector_descripcion")
    solo_docs = {"u": "solo_docs", "r": "solo_docs"}
    assert server.decidir(server._get_db(), solo_docs, "leer_documentos", "p1") == server.PERMITIDO
    for accion in ("usar_ia", "editar_ficha"):
        assert server.decidir(server._get_db(), solo_docs, accion, "p1") != server.PERMITIDO
    h._api_agentes_corrida_uno("p1", cid, solo_docs)
    (codigo, cuerpo), = h.respuestas
    assert codigo == 403 and cuerpo.get("corrida") is None
    h.respuestas.clear()                                         # control positivo: quien tiene los permisos del lector la lee
    h._api_agentes_corrida_uno("p1", cid, {"u": "adm_a", "r": "admin"})
    assert h.respuestas[0][0] == 200 and h.respuestas[0][1]["corrida"]["agente"] == "lector_descripcion"


def test_la_corrida_de_gampi_la_lee_quien_solo_lee_documentos(monkeypatch, tmp_path):      # contraste: Gampi no pide el permiso del lector
    server, h = _handler_de_corridas(monkeypatch, tmp_path, "clasificador_gamp")
    h._api_agentes_corrida_uno("p1", "a" * 32, {"u": "solo_docs", "r": "solo_docs"})
    assert h.respuestas[0][0] == 200
