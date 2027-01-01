"""Rutas del IRA armado por codigo (GET .../redactor/IRA/armado y POST .../redactor/IRA/armar): permisos, frenos, reemplazo, «guardar
igual» y auditoria sin texto libre. Servidor real en procesos aparte con base descartable; sin modelo ni red. Datos inventados."""
import json
import sys
import threading
from pathlib import Path

import pytest

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parent))
sys.path.insert(0, str(AQUI))

from _permisos_helper import _con  # noqa: E402
from ficha import almacen as ficha_almacen, esquema as ficha_esquema  # noqa: E402
from test_lector_rutas import auditoria, nuevo, pedir, ses, sql  # noqa: E402
from test_redactor_ira_documento import comp  # noqa: E402
from test_redactor_urs_rutas import _fixture  # noqa: E402

CANARIO = "Canario Siete Particular"


def armado(pid):
    return f"/api/projects/{pid}/redactor/IRA/armado"


def armar_ruta(pid):
    return f"/api/projects/{pid}/redactor/IRA/armar"


@pytest.fixture(scope="module")
def srv():
    """Agentes APAGADOS y el IRA prendido por su nombre: el armado no usa ningun proveedor."""
    yield from _fixture([], REDACTORES_HABILITADOS="IRA", AGENTES_HABILITADOS="0")


@pytest.fixture(scope="module")
def srv_sin_lista():
    yield from _fixture([])


@pytest.fixture(scope="module")
def srv_limite():
    yield from _fixture([], REDACTORES_HABILITADOS="IRA", REDACTOR_URS_GUARDADOS_POR_MIN="2")


def componentes(nombre="Aplicacion de ejemplo " + CANARIO):
    return [comp("COMP-SW-01", "aplicacion", nombre, datos="si"),
            comp("COMP-INF-01", "base_de_datos", "Base de ejemplo", datos="si", redundancia="si", deteccion="aviso_automatico"),
            comp("COMP-SEC-01", "cortafuegos", "Cortafuegos de ejemplo")]


def escribir(s, consulta, params=()):
    con = _con(s.db_path)
    try:
        con.execute(consulta, params)
        con.commit()
    finally:
        con.close()


def poner_ficha(s, pid, comps, restauracion="si"):
    f = ficha_esquema.ficha_vacia()
    for area, clave, valor in (("respaldo", "restauracion_probada", restauracion), ("identificacion", "codigo_sistema", "EJ-001")):
        f["areas"][area][clave] = {"valor": valor, "origen": ficha_esquema.origen("declarado")}
    f["listas"]["componentes"] = [{"id": f"r{k}", "datos": d, "origen": ficha_esquema.origen("declarado")} for k, d in enumerate(comps)]
    con = _con(s.db_path)
    try:
        actual = ficha_almacen.leer_actual(con, pid)
        rev = actual["rev"] if actual else 0
        assert ficha_almacen.guardar(con, pid, rev, f, motivo=None, autor="adm_a", campos_cambiados=[]) == rev + 1
        con.commit()
    finally:
        con.close()


def proyecto(s, comps=None, **kw):
    pid = nuevo(s)
    escribir(s, "UPDATE projects SET gamp_category = '4', gamp_origen = 'manual' WHERE id = ?", (pid,))
    poner_ficha(s, pid, componentes() if comps is None else comps, **kw)
    return pid


def ver(s, pid, usuario="adm_a"):
    return pedir(s, usuario, "GET", armado(pid))


def pedido(s, pid, **cambios):
    v = ver(s, pid).json()
    cuerpo = {"huella": v["huella"], "rev_documento": v["documento"]["rev"] if v["documento"] else 0}
    cuerpo.update(cambios)
    return cuerpo


def armar(s, pid, usuario="adm_a", cuerpo=None, **cambios):
    return pedir(s, usuario, "POST", armar_ruta(pid), json=pedido(s, pid, **cambios) if cuerpo is None else cuerpo)


def iras(s, pid):
    return sql(s, "SELECT * FROM documents WHERE project_id = ? AND UPPER(doc_type) = 'IRA'", (pid,))


def acciones(s, pid):
    return [a["action"] for a in auditoria(s, pid)]


def sin_texto_libre(s, pid, *textos):
    rastro = json.dumps(auditoria(s, pid), ensure_ascii=False, default=str)
    registro = Path(s.log_path).read_text(encoding="utf-8", errors="replace") if getattr(s, "log_path", None) else ""
    for t in (CANARIO,) + textos:
        assert t not in rastro and t not in registro


# ── recorrido ────────────────────────────────────────────────────────────────

def test_funciona_con_agentes_apagados_y_crea_borrador(srv):
    pid = proyecto(srv)
    v = ver(srv, pid)
    assert v.status_code == 200, v.text
    v = v.json()
    assert v["ok"] and v["listo"] and v["faltantes"] == [] and v["documento"] is None and v["bloqueo"] is None
    assert v["conteos"] == {"componentes": 3, "software": 1, "infraestructura": 1, "seguridad": 1} and len(v["huella"]) >= 16
    r = armar(srv, pid)
    assert r.status_code == 200, r.text
    assert r.json()["documento"]["creado"] is True and r.json()["documento"]["rev"] == 1 and r.json()["componentes"] == 3
    fila = iras(srv, pid)
    assert len(fila) == 1 and fila[0]["status"] == "draft"
    doc = json.loads(fila[0]["json_data"])
    assert doc["type"] == "IRA" and CANARIO in fila[0]["json_data"]
    assert acciones(srv, pid).count("ira_armar") == 1
    detalle = next(a["detail"] for a in auditoria(srv, pid) if a["action"] == "ira_armar")
    assert "R-IRA-CAT-0.1" in detalle and "R-IRA-VER-0.1" in detalle and "3 componente" in detalle
    assert "Cortafuegos de ejemplo" not in detalle
    sin_texto_libre(srv, pid)
    assert ver(srv, pid).json()["documento"] == {"rev": 1, "estado": "draft"}


def test_estado_general_marca_el_ira_por_codigo(srv):
    pid = proyecto(srv)
    r = pedir(srv, "adm_a", "GET", f"/api/projects/{pid}/redactor/estado")
    assert r.status_code == 200, r.text
    ira = [d for d in r.json()["documentos"] if d["tipo"] == "IRA"]
    assert len(ira) == 1 and ira[0]["por_codigo"] is True and ira[0]["habilitado"] is True and ira[0]["listo"] is True
    assert pedir(srv, "adm_a", "GET", f"/api/projects/{pid}/agentes/estado").json()["redactores"]["IRA"] is True


def test_reemplazo_pide_confirmacion_y_conserva_un_solo_documento(srv):
    pid = proyecto(srv)
    assert armar(srv, pid).status_code == 200
    antes = iras(srv, pid)[0]["json_data"]
    poner_ficha(srv, pid, componentes("Aplicacion renombrada"))
    for cambios in ({}, {"confirmo_reemplazo": False}):
        r = armar(srv, pid, **cambios)
        assert r.status_code == 409 and r.json()["reason"] == "falta_confirmar_reemplazo", r.text
    assert iras(srv, pid)[0]["json_data"] == antes
    r = armar(srv, pid, confirmo_reemplazo=True)
    assert r.status_code == 200, r.text
    assert r.json()["documento"] == {"code": r.json()["documento"]["code"], "rev": 2, "creado": False}
    assert len(iras(srv, pid)) == 1 and "Aplicacion renombrada" in iras(srv, pid)[0]["json_data"]
    assert acciones(srv, pid).count("ira_armar") == 2


def test_repetir_el_mismo_pedido_no_pisa_ni_duplica(srv):
    pid = proyecto(srv)
    cuerpo = pedido(srv, pid, confirmo_reemplazo=True)
    assert armar(srv, pid, cuerpo=cuerpo).status_code == 200
    r = armar(srv, pid, cuerpo=cuerpo)
    assert r.status_code == 409 and r.json()["reason"] == "documento_cambio", r.text
    assert len(iras(srv, pid)) == 1 and iras(srv, pid)[0]["rev"] == 1 and acciones(srv, pid).count("ira_armar") == 1


def test_dos_pedidos_a_la_vez_dejan_un_solo_documento(srv):
    pid = proyecto(srv)
    cuerpo, respuestas = pedido(srv, pid), []
    sesiones = [ses(srv, "adm_a"), ses(srv, "adm_a")]
    hilos = [threading.Thread(target=lambda se=se: respuestas.append(se.post(srv.base + armar_ruta(pid), json=cuerpo, timeout=60)))
             for se in sesiones]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert sorted(r.status_code for r in respuestas) == [200, 409], [r.text for r in respuestas]
    assert len(iras(srv, pid)) == 1 and acciones(srv, pid).count("ira_armar") == 1


def test_actualiza_con_rev_vieja_409(srv):
    pid = proyecto(srv)
    assert armar(srv, pid).status_code == 200
    r = armar(srv, pid, rev_documento=7, confirmo_reemplazo=True)
    assert r.status_code == 409 and r.json()["reason"] == "documento_cambio", r.text


def test_ficha_cambiada_409(srv):
    pid = proyecto(srv)
    cuerpo = pedido(srv, pid)
    poner_ficha(srv, pid, componentes("Otro nombre"))
    r = armar(srv, pid, cuerpo=cuerpo)
    assert r.status_code == 409 and r.json()["reason"] == "fuentes_cambiaron", r.text
    assert iras(srv, pid) == []


def test_falta_dato_409_solo_codigos(srv):
    comps = componentes()
    comps[0]["redundancia"] = "no_se"
    pid = proyecto(srv, comps)
    v = ver(srv, pid).json()
    falta = [{"id": "COMP-SW-01", "campo": "redundancia", "motivo": "no_se"}]
    assert v["listo"] is False and v["faltantes"] == falta and v["huella"] is None and v["conteos"] is None
    r = armar(srv, pid, cuerpo={"huella": "0" * 64, "rev_documento": 0})
    assert r.status_code == 409 and r.json()["reason"] == "faltan_datos" and r.json()["faltantes"] == falta, r.text
    assert CANARIO not in r.text and CANARIO not in ver(srv, pid).text and iras(srv, pid) == []


# ── permisos y frenos ────────────────────────────────────────────────────────

def test_sin_sesion_y_sin_permiso(srv):
    pid = proyecto(srv)
    cuerpo = pedido(srv, pid)
    assert pedir(srv, None, "GET", armado(pid)).status_code == 401
    assert armar(srv, pid, None, cuerpo=cuerpo).status_code == 401
    for usuario in ("ana_a", "aud_a"):
        r = armar(srv, pid, usuario, cuerpo=cuerpo)
        assert r.status_code == 403, (usuario, r.text)
    assert iras(srv, pid) == []


def test_otro_proyecto_es_indistinguible_de_inexistente(srv):
    pid = proyecto(srv)
    cuerpo = pedido(srv, pid)
    for destino in (pid, "proj_1900000000_zzzzzz"):
        g = ver(srv, destino, "adm_b")
        p = pedir(srv, "adm_b", "POST", armar_ruta(destino), json=cuerpo)
        assert g.status_code == 404 and p.status_code == 404, (g.text, p.text)
        assert CANARIO not in g.text + p.text
    assert iras(srv, pid) == []


def test_origen_ajeno_403(srv):
    pid = proyecto(srv)
    r = pedir(srv, "adm_a", "POST", armar_ruta(pid), json=pedido(srv, pid), headers={"Origin": "https://ajeno.example"})
    assert r.status_code == 403 and iras(srv, pid) == [], r.text


def _sin_salida(s, pid, cuerpo, razon):
    r = armar(s, pid, cuerpo={**cuerpo, "confirmo_reemplazo": True,
                              "autoverificacion_aceptada": [{"codigo": "texto_basura", "donde": "3"}], "motivo": "Revisado a mano"})
    assert r.status_code == 409 and r.json()["reason"] == razon and "salteable" not in r.json(), r.text


def test_proyecto_cerrado(srv):
    pid = proyecto(srv)
    cuerpo = pedido(srv, pid)
    escribir(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    _sin_salida(srv, pid, cuerpo, "proyecto_cerrado")
    v = ver(srv, pid).json()
    assert v["bloqueo"] == "proyecto_cerrado" and iras(srv, pid) == []


def test_documento_aprobado_no_se_reemplaza(srv):
    pid = proyecto(srv)
    assert armar(srv, pid).status_code == 200
    escribir(srv, "UPDATE documents SET status = 'approved' WHERE project_id = ? AND doc_type = 'IRA'", (pid,))
    antes = iras(srv, pid)[0]["json_data"]
    poner_ficha(srv, pid, componentes("Otro nombre"))
    v = ver(srv, pid).json()
    assert v["bloqueo"] == "documento_firmado" and v["documento"] == {"rev": 1, "estado": "approved"}
    _sin_salida(srv, pid, pedido(srv, pid), "documento_firmado")
    assert iras(srv, pid)[0]["json_data"] == antes and acciones(srv, pid).count("ira_armar") == 1


def test_apagado_sin_lista(srv_sin_lista):
    pid = proyecto(srv_sin_lista)
    for r in (ver(srv_sin_lista, pid), armar(srv_sin_lista, pid, cuerpo={"huella": "0" * 64, "rev_documento": 0})):
        assert r.status_code == 503 and r.json()["reason"] == "redactor_no_habilitado", r.text
    assert iras(srv_sin_lista, pid) == []
    assert pedir(srv_sin_lista, "adm_a", "GET", f"/api/projects/{pid}/agentes/estado").json()["redactores"]["IRA"] is False
    e = pedir(srv_sin_lista, "adm_a", "GET", f"/api/projects/{pid}/redactor/estado")
    assert "IRA" not in [d["tipo"] for d in e.json().get("documentos", [])]


def test_limite_por_minuto(srv_limite):
    pid = proyecto(srv_limite)
    cuerpo = {"huella": "0" * 64, "rev_documento": 0}
    codigos = [armar(srv_limite, pid, cuerpo=cuerpo).status_code for _ in range(3)]
    assert codigos == [409, 409, 429]


# ── cuerpo ───────────────────────────────────────────────────────────────────

def test_el_cliente_no_manda_el_documento(srv):
    pid = proyecto(srv)
    base = pedido(srv, pid)
    inyectado = {"type": "IRA", "secciones": [{"tipo": "texto", "titulo": "INYECTADO"}]}
    for extra in ({"documento": inyectado}, {"json_data": inyectado}, {"status": "approved"}, {"aceptar_todo": True}):
        r = armar(srv, pid, cuerpo={**base, **extra})
        assert r.status_code == 400, (extra, r.text)
    assert iras(srv, pid) == []


@pytest.mark.parametrize("cambio", [{"huella": 5}, {"huella": "x" * 500}, {"rev_documento": -1}, {"rev_documento": True},
                                    {"rev_documento": "0"}, {"confirmo_reemplazo": "si"}, {"motivo": 7}, {"motivo": "a" * 301},
                                    {"autoverificacion_aceptada": "todo"}, {"autoverificacion_aceptada": [{"codigo": "x"}]}])
def test_cuerpo_invalido_400(srv, cambio):
    pid = proyecto(srv)
    r = armar(srv, pid, cuerpo={**pedido(srv, pid), **cambio})
    assert r.status_code == 400, r.text
    assert iras(srv, pid) == []


def test_cuerpo_grande_413(srv):
    pid = proyecto(srv)
    r = armar(srv, pid, cuerpo={"huella": "0" * 64, "rev_documento": 0, "motivo": "a" * 600_000})
    assert r.status_code == 413 and iras(srv, pid) == [], r.text[:200]


# ── «guardar igual» ──────────────────────────────────────────────────────────

def test_hallazgo_sin_guardar_igual_y_con_motivo_una_sola_vez(srv):
    pid = proyecto(srv, componentes("Modulo None ISO 9001 " + CANARIO))
    r = armar(srv, pid)
    assert r.status_code == 422 and r.json()["reason"] == "autoverificacion" and r.json()["salteable"] is True, r.text
    hallazgos = r.json()["hallazgos"]
    assert {h["codigo"] for h in hallazgos} == {"texto_basura", "norma_no_tabulada"}
    assert all(h["componentes"] == ["COMP-SW-01"] for h in hallazgos), hallazgos
    assert CANARIO not in r.text and iras(srv, pid) == []
    aceptados = [{"codigo": h["codigo"], "donde": h["donde"]} for h in hallazgos]
    parcial = armar(srv, pid, autoverificacion_aceptada=aceptados[:1], motivo="Nombre real del modulo")
    assert parcial.status_code == 422 and parcial.json()["nuevos"] == len(aceptados) - 1 and iras(srv, pid) == []
    for motivo in (None, "", "   "):
        extra = {} if motivo is None else {"motivo": motivo}
        s = armar(srv, pid, autoverificacion_aceptada=aceptados, **extra)
        assert s.status_code == 400 and s.json()["campo"] == "motivo" and iras(srv, pid) == [], s.text
    motivo = "Nombre real del modulo " + CANARIO
    ok = armar(srv, pid, autoverificacion_aceptada=aceptados, motivo=motivo)
    assert ok.status_code == 200, ok.text
    assert ok.json()["total_autoverificacion_aceptada"] == 4
    registro = json.loads(iras(srv, pid)[0]["json_data"])["autoverificacion_aceptada"]
    assert sorted((x["codigo"], x["donde"]) for x in registro) == sorted((a["codigo"], a["donde"]) for a in aceptados)
    assert all(x["motivo"] == motivo and x["fecha"] for x in registro)
    otra = armar(srv, pid, confirmo_reemplazo=True, autoverificacion_aceptada=aceptados, motivo=motivo)
    assert otra.status_code == 200 and otra.json()["cambiado"] is False, otra.text
    assert acciones(srv, pid).count("ira_autoverificacion_aceptada") == 1 and acciones(srv, pid).count("ira_armar") == 1
    assert len(json.loads(iras(srv, pid)[0]["json_data"])["autoverificacion_aceptada"]) == 4
    sin_texto_libre(srv, pid, "Nombre real del modulo", "ISO 9001")


# ── falla cerrada ────────────────────────────────────────────────────────────

def test_excepcion_inesperada_500_sin_traza_ni_escritura(srv):
    pid = proyecto(srv)
    cuerpo = pedido(srv, pid)
    escribir(srv, "INSERT INTO ficha_revisiones (id, project_id, rev, datos_json, huella, campos_cambiados, motivo, autor, creado_en) "
                  "VALUES (?, ?, 99, ?, 'x', '[]', NULL, 'seed', 1)", ("f99" + pid, pid, "{ roto " + CANARIO))
    for r in (ver(srv, pid), armar(srv, pid, cuerpo=cuerpo)):
        assert r.status_code == 500 and r.json()["ok"] is False, r.text
        assert "Traceback" not in r.text and CANARIO not in r.text and "JSONDecodeError" not in r.text
    assert iras(srv, pid) == []
    sin_texto_libre(srv, pid)


@pytest.mark.parametrize("falla", ["pack", "analisis", "bloqueo_nuevo"])
def test_el_motor_caido_o_un_bloqueo_nuevo_no_guardan(falla):
    from agentes import redactor_ira_guardar as gi, redactor_ira_fuentes as fi, redactor_urs_fuentes as fu
    from test_redactor_ira_documento import _mundo_con_ficha
    m, pid, _rev = _mundo_con_ficha(componentes())
    huella = fu.huella_paquete(fi.reunir(m.db, pid, {})["paquete"])
    escritos = []

    def pack(_pid, docs, _para):
        if falla == "pack":
            return 500, {}
        bloqueos = [{"code": "x_duplicado", "id": "COMP-SW-01"}] if falla == "bloqueo_nuevo" and "IRA" in docs else []
        return 200, {"idInventory": {}, "blockingIssues": bloqueos}

    r = gi.guardar(m.db, pid, "adm", huella=huella, rev_documento=0, confirmo_reemplazo=False, aceptados=[], motivo="",
                   leer_documentos=lambda d, p: {}, leer_documento=lambda d, p, t, con=False: None, datos_proyecto=lambda d, p: {},
                   calcular_pack=pack, analizar=lambda p, docs: None if falla == "analisis" else {},
                   diferencias=lambda a, b: {}, escribir=lambda *a, **k: escritos.append(1), auditar=lambda *a: False)
    razon = "bloqueos_de_coherencia" if falla == "bloqueo_nuevo" else "motor_no_disponible"
    assert r["ok"] is False and r["reason"] == razon and escritos == []
