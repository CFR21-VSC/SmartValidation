"""Rutas genericas /redactor/{TIPO}/...: el alias redactor-urs es exacto; el tipo sale del trabajo; interruptor por lista.

Reutiliza los servidores y ayudas de test_redactor_urs_rutas (proveedor simulado, base descartable)."""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_redactor_urs_rutas import (_fixture, GUION_OK, crear, esperar, n_trabajos, proyecto_listo, srv, srv_apagado, ruta,  # noqa: F401
                                     srv_limite_guardado, srv_limite_revision, pedir, sql)
import pytest
from _redactor_helper import DESC, salida_hlra, sembrar_hlra  # noqa: E402
from test_lector_rutas import auditoria, ses  # noqa: E402
from test_redactor_hlra_rutas import crear as crear_hlra, esperar as esperar_hlra, listo as listo_hlra  # noqa: E402


def rg(pid, tipo, resto):
    return f"/api/projects/{pid}/redactor/{tipo}/{resto}"


@pytest.fixture(scope="module")
def srv_lista():
    yield from _fixture(GUION_OK, REDACTORES_HABILITADOS="URS", REDACTOR_URS_HABILITADO="0")


@pytest.fixture(scope="module")
def srv_nada():
    yield from _fixture(GUION_OK, REDACTORES_HABILITADOS="NINGUNO")


def test_la_ruta_generica_de_urs_responde_igual_que_el_alias(srv):
    pid = proyecto_listo(srv)
    a = pedir(srv, "adm_a", "POST", ruta(pid, "estimar"), json={"modo": "agregar"})
    b = pedir(srv, "adm_a", "POST", rg(pid, "URS", "estimar"), json={"modo": "agregar"})
    assert a.status_code == b.status_code == 200
    ja, jb = a.json(), b.json()
    for k in ("tandas", "estimado_usd", "maximo_usd", "plan", "urs"):
        assert ja[k] == jb[k]
    pa = pedir(srv, "adm_a", "GET", ruta(pid, "precondiciones")).json()
    pb = pedir(srv, "adm_a", "GET", rg(pid, "URS", "precondiciones")).json()
    assert pa["listo"] == pb["listo"] and pa["faltantes"] == pb["faltantes"] and pb["tipo"] == "URS"


def test_tipo_fuera_de_la_lista_cerrada_no_existe(srv):
    pid = proyecto_listo(srv)
    r = pedir(srv, "adm_a", "GET", rg(pid, "XYZ", "precondiciones"))
    assert r.status_code == 404


def test_tipo_sin_perfil_registrado_404_y_no_gasta(srv):
    pid = proyecto_listo(srv)
    r = pedir(srv, "adm_a", "POST", rg(pid, "FRS", "estimar"), json={"modo": "nuevo"})
    assert r.status_code == 404 and r.json()["reason"] == "tipo_no_disponible" and n_trabajos(srv, pid) == 0


def test_el_tipo_sale_del_trabajo_y_no_de_la_ruta(srv):
    pid = proyecto_listo(srv)
    e = pedir(srv, "adm_a", "POST", ruta(pid, "estimar"), json={"modo": "agregar"}).json()
    c = pedir(srv, "adm_a", "POST", ruta(pid, "trabajos"), json={"modo": "agregar", "confirmo_maximo_usd": e["maximo_usd"]})
    assert c.status_code == 202
    tid = c.json()["trabajo"]["id"]
    esperar(srv, pid, tid)
    assert sql(srv, "SELECT tipo FROM redactor_trabajos WHERE id = ?", (tid,))[0]["tipo"] == "URS"
    r = pedir(srv, "adm_a", "GET", rg(pid, "FRS", f"trabajos/{tid}"))
    assert r.status_code == 409 and r.json()["reason"] == "tipo_no_coincide"       # el trabajo manda, aunque FRS no tenga perfil todavia
    assert pedir(srv, "adm_a", "GET", rg(pid, "URS", f"trabajos/{tid}")).json()["trabajo"]["tipo"] == "URS"


def foto(s, pid, tid):
    """Todo lo que una ruta rechazada no puede tocar: el trabajo, sus items, las reservas del proyecto, la auditoria y los cupos."""
    return {"trabajo": sql(s, "SELECT * FROM redactor_trabajos WHERE id = ?", (tid,)),
            "items": sql(s, "SELECT * FROM redactor_items WHERE trabajo_id = ? ORDER BY id", (tid,)),
            "reservas": sql(s, "SELECT * FROM redactor_reservas WHERE project_id = ? ORDER BY id", (pid,)),
            "auditoria": auditoria(s, pid),
            "cupos": sql(s, "SELECT period, counter_key, n FROM usage_counters WHERE counter_key LIKE 'redactor%' ORDER BY period, counter_key")}


@pytest.fixture(scope="module")
def srv_hlra():
    yield from _fixture([salida_hlra()])


@pytest.fixture(scope="module")
def srv_solo_urs():
    """Lista de tipos con solo URS: el HLRA queda apagado."""
    yield from _fixture([salida_hlra()], REDACTORES_HABILITADOS="URS")


@pytest.fixture(scope="module")
def srv_cupo_de_tres():
    yield from _fixture([salida_hlra()], REDACTOR_URS_TANDAS_DIA_USUARIO="3")


def test_un_trabajo_de_otro_tipo_responde_409_tipo_no_coincide_en_toda_ruta_y_no_toca_nada(srv_hlra):
    s = srv_hlra
    pid = listo_hlra(s)
    tid = crear_hlra(s, pid)
    assert esperar_hlra(s, pid, tid)["estado"] == "listo"
    item = sql(s, "SELECT id FROM redactor_items WHERE trabajo_id = ? LIMIT 1", (tid,))[0]["id"]
    antes = foto(s, pid, tid)
    base = f"trabajos/{tid}"
    pedidos = (("GET", base, None), ("GET", base + "/propuesta", None), ("POST", base + "/cancelar", {}),
               ("POST", base + "/reanudar", {"confirmo_maximo_usd": 1.0}), ("POST", base + "/reanudar", None),
               ("POST", base + "/revision", {"ids": [item], "decision": "descartar"}),
               ("POST", base + "/confirmaciones", {"valores": {"S": 4}}), ("POST", base + "/guardar", {"confirmo_total": 1}))
    for metodo, resto, cuerpo in pedidos:
        r = pedir(s, "adm_a", metodo, rg(pid, "URS", resto), **({} if cuerpo is None else {"json": cuerpo}))
        assert r.status_code == 409 and r.json()["reason"] == "tipo_no_coincide", (metodo, resto, r.status_code, r.text)
    assert foto(s, pid, tid) == antes
    # y por su propia ruta el mismo trabajo se lee con su tipo
    assert pedir(s, "adm_a", "GET", f"/api/projects/{pid}/redactor/HLRA/{base}").json()["trabajo"]["tipo"] == "HLRA"


def test_un_trabajo_inexistente_sigue_siendo_404(srv_hlra):
    pid = listo_hlra(srv_hlra)
    for metodo, resto, cuerpo in (("GET", "propuesta", None), ("POST", "cancelar", {}), ("POST", "revision", {"ids": ["a" * 32], "decision": "descartar"}),
                                  ("POST", "guardar", {"confirmo_total": 1})):
        r = pedir(srv_hlra, "adm_a", metodo, rg(pid, "URS", f"trabajos/{'0' * 32}/{resto}"), **({} if cuerpo is None else {"json": cuerpo}))
        assert r.status_code == 404 and r.json()["reason"] == "trabajo_no_encontrado", resto


def test_la_lista_manda_sobre_la_variable_vieja(srv_lista):
    pid = proyecto_listo(srv_lista)
    assert pedir(srv_lista, "adm_a", "POST", rg(pid, "URS", "estimar"), json={"modo": "agregar"}).status_code == 200
    assert pedir(srv_lista, "adm_a", "POST", ruta(pid, "estimar"), json={"modo": "agregar"}).status_code == 200


def test_ninguno_apaga_todo_sin_gastar(srv_nada):
    pid = proyecto_listo(srv_nada)
    r = pedir(srv_nada, "adm_a", "POST", rg(pid, "URS", "trabajos"), json={"modo": "agregar", "confirmo_maximo_usd": 1.0})
    assert r.status_code == 503 and r.json()["reason"] == "redactor_urs_no_habilitado" and n_trabajos(srv_nada, pid) == 0
    assert pedir(srv_nada, "adm_a", "GET", f"/api/projects/{pid}/redactor/estado").status_code == 503


def test_estado_por_documento(srv):
    pid = proyecto_listo(srv)
    r = pedir(srv, "adm_a", "GET", f"/api/projects/{pid}/redactor/estado")
    assert r.status_code == 200
    docs = {d["tipo"]: d for d in r.json()["documentos"]}
    assert docs["URS"]["habilitado"] is True and docs["URS"]["listo"] is True and docs["URS"]["trabajo"] is None
    assert set(docs["URS"]["aplica"]) >= {"valor"}


def test_permisos_por_rol(srv):
    """Valores exactos segun la matriz: leer = ver_ficha (administrador y analista); todo lo que cambia o gasta = usar_ia + editar_ficha
    (solo administrador); el auditor no entra a Alfa y quien no es del proyecto no ve que existe."""
    pid = proyecto_listo(srv)
    tid = "0" * 32
    lecturas = (f"/api/projects/{pid}/redactor/estado", rg(pid, "URS", "precondiciones"), rg(pid, "URS", "trabajos"),
                rg(pid, "URS", f"trabajos/{tid}"), rg(pid, "URS", f"trabajos/{tid}/propuesta"))
    escrituras = ((rg(pid, "URS", "estimar"), {"modo": "agregar"}), (rg(pid, "URS", "trabajos"), {"modo": "agregar", "confirmo_maximo_usd": 1.0}),
                  (rg(pid, "URS", f"trabajos/{tid}/cancelar"), {}), (rg(pid, "URS", f"trabajos/{tid}/reanudar"), {"confirmo_maximo_usd": 1.0}),
                  (rg(pid, "URS", f"trabajos/{tid}/revision"), {"ids": ["a" * 32], "decision": "descartar"}),
                  (rg(pid, "URS", f"trabajos/{tid}/confirmaciones"), {"valores": {"S": 1}}),
                  (rg(pid, "URS", f"trabajos/{tid}/guardar"), {"confirmo_total": 1}))
    # lecturas: estado, precondiciones y lista dan 200 a quien tiene ver_ficha; el trabajo y su propuesta (inexistentes) 404; sin ver_ficha 403;
    # quien no es del proyecto no ve que existe (404)
    lectura = {"adm_a": [200, 200, 200, 404, 404], "ana_a": [200, 200, 200, 404, 404], "sa": [200, 200, 200, 404, 404],
               "aud_a": [403] * 5, "adm_b": [404] * 5}
    for u, esperado in lectura.items():
        assert [pedir(srv, u, "GET", r).status_code for r in lecturas] == esperado, u
    # escrituras: solo el administrador del proyecto; analista, auditor y superadministrador 403; ajeno 404
    escritura = {"ana_a": [403] * 7, "aud_a": [403] * 7, "sa": [403] * 7, "adm_b": [404] * 7}
    for u, esperado in escritura.items():
        assert [pedir(srv, u, "POST", r, json=c).status_code for r, c in escrituras] == esperado, u
    assert n_trabajos(srv, pid) == 0


def test_el_estado_sin_ver_ficha_es_403(srv):
    pid = proyecto_listo(srv)
    ruta_ = f"/api/projects/{pid}/redactor/estado"
    assert pedir(srv, "aud_a", "GET", ruta_).status_code == 403
    assert pedir(srv, "adm_a", "GET", ruta_).status_code == 200 and pedir(srv, "ana_a", "GET", ruta_).status_code == 200
    assert pedir(srv, "adm_b", "GET", ruta_).status_code == 404


def test_un_tipo_apagado_no_gasta_ni_reserva_ni_audita(srv_solo_urs):
    s = srv_solo_urs
    pid = listo_hlra(s)
    antes = foto(s, pid, "0" * 32)
    tid = "0" * 32
    pedidos = (("GET", "precondiciones", None), ("GET", "trabajos", None), ("GET", f"trabajos/{tid}", None),
               ("GET", f"trabajos/{tid}/propuesta", None), ("POST", "estimar", {"modo": "nuevo"}),
               ("POST", "trabajos", {"modo": "nuevo", "confirmo_maximo_usd": 1.0}), ("POST", f"trabajos/{tid}/cancelar", {}),
               ("POST", f"trabajos/{tid}/reanudar", {"confirmo_maximo_usd": 1.0}),
               ("POST", f"trabajos/{tid}/revision", {"ids": ["a" * 32], "decision": "descartar"}),
               ("POST", f"trabajos/{tid}/confirmaciones", {"valores": {"S": 1}}), ("POST", f"trabajos/{tid}/guardar", {"confirmo_total": 1}))
    for metodo, resto, cuerpo in pedidos:
        r = pedir(s, "adm_a", metodo, rg(pid, "HLRA", resto), **({} if cuerpo is None else {"json": cuerpo}))
        assert r.status_code == 503 and r.json()["reason"] == "redactor_no_habilitado", (resto, r.status_code, r.text)
    assert n_trabajos(s, pid) == 0 and foto(s, pid, tid) == antes          # ni trabajo, ni reserva, ni cupo, ni auditoria
    assert antes["cupos"] == [] or all(f["n"] == 0 for f in antes["cupos"])


def contador(s, clave):
    return int(sql(s, "SELECT COALESCE(SUM(n), 0) AS n FROM usage_counters WHERE counter_key = ?", (clave,))[0]["n"])


def test_el_cupo_de_tandas_es_compartido_entre_tipos(srv_cupo_de_tres):
    """3 tandas por dia y usuario: un HLRA (1 tanda) deja 2, y un URS de 3 tandas ya no entra, aunque sea de otro proyecto y tipo."""
    s = srv_cupo_de_tres
    pid_urs = proyecto_listo(s)
    pid_hlra = listo_hlra(s)               # el ultimo en sembrar es el que deja el guion con sus ids
    tid = crear_hlra(s, pid_hlra)
    assert esperar_hlra(s, pid_hlra, tid)["estado"] == "listo"
    assert contador(s, "redactor_urs:user:adm_a") == 1
    maximo = pedir(s, "adm_a", "POST", ruta(pid_urs, "estimar"), json={"modo": "agregar"}).json()["maximo_usd"]
    r = ses(s, "adm_a").post(s.base + rg(pid_urs, "URS", "trabajos"), json={"modo": "agregar", "confirmo_maximo_usd": maximo}, timeout=60)
    assert r.status_code == 429 and r.json()["reason"] == "tope_generaciones" and "URS" in r.json()["error"]
    assert n_trabajos(s, pid_urs) == 0 and contador(s, "redactor_urs:user:adm_a") == 1


def test_el_tope_de_gasto_del_proyecto_es_compartido_entre_tipos(srv):
    """Lo gastado por un URS baja el saldo que ve el HLRA del mismo proyecto: el tope es uno solo."""
    pid = proyecto_listo(srv)
    saldo0 = pedir(srv, "adm_a", "POST", ruta(pid, "estimar"), json={"modo": "agregar"}).json()["saldo_usd"]
    tid = pedir(srv, "adm_a", "POST", ruta(pid, "trabajos"), json={"modo": "agregar", "confirmo_maximo_usd": pedir(
        srv, "adm_a", "POST", ruta(pid, "estimar"), json={"modo": "agregar"}).json()["maximo_usd"]}).json()["trabajo"]["id"]
    assert esperar(srv, pid, tid)["estado"] == "listo"
    saldo_urs = pedir(srv, "adm_a", "POST", ruta(pid, "estimar"), json={"modo": "agregar"}).json()["saldo_usd"]
    assert saldo_urs < saldo0
    con = sqlite3.connect(srv.db_path)
    con.execute("DELETE FROM documents WHERE project_id = ? AND doc_type = 'HLRA'", (pid,))      # para que el HLRA se pueda estimar de cero
    con.execute("UPDATE projects SET descripcion_sistema = ? WHERE id = ?", (DESC, pid))
    con.commit()
    con.close()
    sembrar_hlra(srv, pid, levantamiento=False, categoria="GAMP 4")
    e = pedir(srv, "adm_a", "POST", rg(pid, "HLRA", "estimar"), json={"modo": "nuevo"})
    assert e.status_code == 200, e.text
    assert e.json()["saldo_usd"] == pytest.approx(saldo_urs)


def test_cuerpo_con_claves_de_mas_400_sin_eco(srv):
    pid = proyecto_listo(srv)
    r = pedir(srv, "adm_a", "POST", rg(pid, "URS", "estimar"), json={"modo": "agregar", "extra": "CANARIO-ECO-9"})
    assert r.status_code == 400 and "CANARIO-ECO-9" not in r.text


# ── una sola memoria y un solo juego de limites entre el alias redactor-urs/... y la ruta generica ──

def test_la_memoria_de_fuentes_es_una_sola_entre_alias_y_generica(monkeypatch):
    from agentes import redactor_base_rutas as base, redactor_urs_rutas as alias
    cuenta = []
    lectura = lambda S, db, pid, *tipo: cuenta.append(pid) or {"ok": True, "paquete": {}}    # noqa: E731
    monkeypatch.setattr(base, "leer_fuentes", lectura)
    monkeypatch.setattr(alias, "leer_fuentes", lectura)
    monkeypatch.setattr(base, "_CACHE_FUENTES", {})
    monkeypatch.setattr(alias, "_CACHE_FUENTES", base._CACHE_FUENTES)
    alias.fuentes_en_cache(None, None, "p1")
    base.fuentes_en_cache(None, None, "p1", "URS")
    alias.fuentes_en_cache(None, None, "p1")
    assert cuenta == ["p1"]


def test_el_alias_y_la_generica_comparten_los_mismos_limites_y_memoria():
    from agentes import redactor_base_rutas as base, redactor_urs_rutas as alias
    assert alias._REV_ATTEMPTS is base._REV_ATTEMPTS and alias._GUARDADO_ATTEMPTS is base._GUARDADO_ATTEMPTS
    assert alias._CACHE_FUENTES is base._CACHE_FUENTES and alias._cerrojo is base._cerrojo


def test_el_limite_de_revisiones_y_cancelaciones_es_uno_solo_entre_alias_y_ruta_generica(srv_limite_revision):
    s = srv_limite_revision                       # 3 por minuto por IP
    pid = proyecto_listo(s)
    tid = crear(s, pid).json()["trabajo"]["id"]
    esperar(s, pid, tid)
    rev = {"ids": ["0" * 32], "decision": "descartar"}
    pedidos = [("revision", ruta(pid, f"trabajos/{tid}/revision"), rev), ("revision", rg(pid, "URS", f"trabajos/{tid}/revision"), rev),
               ("cancelar", ruta(pid, f"trabajos/{tid}/cancelar"), {})]
    estados = [ses(s, "adm_a").post(s.base + r, json=c, timeout=60).status_code for _n, r, c in pedidos]
    assert estados == [404, 404, 409]                          # el alias y la generica gastaron el mismo cupo de 3
    for _n, r, c in (pedidos[1], pedidos[0], pedidos[2]):
        resp = ses(s, "adm_a").post(s.base + r, json=c, timeout=60)
        assert resp.status_code == 429 and resp.json()["reason"] == "limite", r


def test_el_limite_de_guardados_es_uno_solo_entre_alias_y_ruta_generica(srv_limite_guardado):
    s = srv_limite_guardado                       # 2 por minuto por IP
    pid = proyecto_listo(s)
    tid = crear(s, pid).json()["trabajo"]["id"]
    esperar(s, pid, tid)
    cuerpo = {"confirmo_total": 0}
    primeros = [ses(s, "adm_a").post(s.base + r, json=cuerpo, timeout=60).status_code
                for r in (ruta(pid, f"trabajos/{tid}/guardar"), rg(pid, "URS", f"trabajos/{tid}/guardar"))]
    assert 429 not in primeros
    for r in (ruta(pid, f"trabajos/{tid}/guardar"), rg(pid, "URS", f"trabajos/{tid}/guardar")):
        resp = ses(s, "adm_a").post(s.base + r, json=cuerpo, timeout=60)
        assert resp.status_code == 429 and resp.json()["reason"] == "limite", r
