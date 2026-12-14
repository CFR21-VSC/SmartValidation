"""
Tanda final de arreglos de servidor de la Entrega A (Reedi): origen de la descripcion al editar, estado del lector,
corridas de Reedi fuera de la ruta de Gampi, eventos, proyecto borrado a mitad de una lectura, ultima lista, techo en el
listado, cupo diario y tope global de llamadas simultaneas al modelo.

server.py real en procesos aparte (proveedor SIMULADO, base descartable) y, donde hace falta provocar una falla, el
manejador en proceso. Datos inventados. Cada prueba arma sus proyectos.
"""
import json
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


def test_gampi_tampoco_registra_la_corrida_de_un_proyecto_borrado():
    import server
    assert hasattr(server, "_proyecto_existe")

    class Db:
        def __init__(self, n):
            self.n = n

        def execute(self, sql, params):
            assert "FROM projects WHERE id = ?" in sql and params == ("p1",)
            return self

        def fetchone(self):
            return {"n": self.n} if self.n else None

    assert server._proyecto_existe(Db(1), "p1") is True and server._proyecto_existe(Db(0), "p1") is False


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
    original = server._ag_lector_lect.reservar
    from agentes import lector_lecturas as LL

    def en_curso(*a, **k):
        raise LL.ErrorLectura("lectura_en_curso", "Ya hay una lectura igual en curso.")

    monkeypatch.setattr(server._ag_lector_lect, "reservar", en_curso)
    tomas = _contador_de_cupo(monkeypatch, server)
    h._api_lector_proponer("p1", doc["id"], {"u": "adm_a"})
    assert h.respuestas[0][0] == 409 and tomas == []
    del original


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
