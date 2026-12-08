"""La decisión del clasificador no pisa una categoría vigente sin confirmación y motivo, y guarda el origen
de la categoría. Servidor real con base descartable (datos sintéticos). Reglas: proyecto.evaluar_cambio."""
import threading

import pytest

from test_agentes_rutas import (P1, _fixture_servidor, auditoria, decidir, fila_corrida, gamp_de, guia,   # noqa: F401
                                poner_gamp, sembrar_corrida, ses)
from _permisos_helper import _con
from test_agentes_clasificador import salida_buena

MOTIVO = "El proveedor documenta la validación."


@pytest.fixture(scope="module")
def srv(guia):   # noqa: F811
    yield from _fixture_servidor([salida_buena(guia)])


def origen_de(s, pid=P1):
    con = _con(s.db_path)
    try:
        return dict(con.execute("SELECT gamp_origen, gamp_decidida_por, gamp_decidida_en FROM projects WHERE id=?", (pid,)).fetchone())
    finally:
        con.close()


def otra(cat, *excluir):
    return next(c for c in ("1", "3", "4", "5") if c != cat and c not in excluir)


def test_sin_categoria_previa_decide_y_guarda_origen_y_quien(srv, guia):
    poner_gamp(srv, P1, None)
    cid, cat = sembrar_corrida(srv, P1, guia)
    r = decidir(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat, "categoria_vigente_vista": ""})
    assert r.status_code == 200, r.text
    assert r.json()["gamp_origen"] == f"corrida:{cid}"
    o = origen_de(srv)
    assert o["gamp_origen"] == f"corrida:{cid}" and o["gamp_decidida_por"] == "adm_a"
    assert o["gamp_decidida_en"].endswith("+00:00") and o["gamp_decidida_en"].startswith("20")
    assert gamp_de(srv, P1) == f"GAMP {cat}"


def test_categoria_vigente_distinta_sin_confirmar_da_409_y_no_consume_la_decision(srv, guia):
    cid, cat = sembrar_corrida(srv, P1, guia)
    vig = otra(cat)
    poner_gamp(srv, P1, f"GAMP {vig}")
    antes = origen_de(srv)
    r = decidir(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat, "categoria_vigente_vista": f"GAMP {vig}"})
    assert r.status_code == 409
    j = r.json()
    assert j["ok"] is False and j["reason"] == "requiere_confirmacion" and j["vigente"] == f"GAMP {vig}" and j["nueva"] == f"GAMP {cat}"
    assert fila_corrida(srv, cid)["decision"] is None
    assert gamp_de(srv, P1) == f"GAMP {vig}" and origen_de(srv) == antes
    # la corrida sigue decidible: con confirmación y motivo, el mismo cuerpo entra
    r2 = decidir(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat, "categoria_vigente_vista": f"GAMP {vig}",
                                "confirmar_cambio": True, "motivo": MOTIVO})
    assert r2.status_code == 200, r2.text


@pytest.mark.parametrize("extra", [{"confirmar_cambio": True}, {"confirmar_cambio": True, "motivo": "corto"},
                                   {"confirmar_cambio": True, "motivo": "x" * 501}, {"confirmar_cambio": False, "motivo": MOTIVO}])
def test_confirmada_sin_motivo_o_con_motivo_corto_da_409(srv, guia, extra):
    cid, cat = sembrar_corrida(srv, P1, guia)
    vig = otra(cat)
    poner_gamp(srv, P1, f"GAMP {vig}")
    cuerpo = {"decision": "aceptada", "categoria_final": cat, "categoria_vigente_vista": f"GAMP {vig}", **extra}
    if len(extra.get("motivo", "")) > 500:   # un motivo de más de 500 ya lo corta la validación de campos
        assert decidir(srv, P1, cid, cuerpo).status_code == 400
    else:
        r = decidir(srv, P1, cid, cuerpo)
        assert r.status_code == 409 and r.json()["reason"] == "requiere_confirmacion"
    assert fila_corrida(srv, cid)["decision"] is None and gamp_de(srv, P1) == f"GAMP {vig}"


def test_confirmada_con_motivo_cambia_y_audita_anterior_nueva_y_motivo(srv, guia):
    cid, cat = sembrar_corrida(srv, P1, guia)
    vig = otra(cat)
    poner_gamp(srv, P1, f"GAMP {vig}")
    r = decidir(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat, "categoria_vigente_vista": f"GAMP {vig}",
                               "confirmar_cambio": True, "motivo": MOTIVO})
    assert r.status_code == 200, r.text
    assert gamp_de(srv, P1) == f"GAMP {cat}" and origen_de(srv)["gamp_origen"] == f"corrida:{cid}"
    ev = [e for e in auditoria(srv, "agente_decision", P1) if cid in e["detail"]]
    assert len(ev) == 1
    assert f"anterior: GAMP {vig}" in ev[0]["detail"] and f"nueva: GAMP {cat}" in ev[0]["detail"] and MOTIVO in ev[0]["detail"]


def test_vista_desactualizada_da_409_categoria_cambio_con_la_vigente_real(srv, guia):
    cid, cat = sembrar_corrida(srv, P1, guia)
    vista, real = otra(cat), otra(cat, otra(cat))
    poner_gamp(srv, P1, f"GAMP {real}")
    for v in (f"GAMP {vista}", ""):
        r = decidir(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat, "categoria_vigente_vista": v,
                                   "confirmar_cambio": True, "motivo": MOTIVO})
        assert r.status_code == 409 and r.json()["reason"] == "categoria_cambio" and r.json()["vigente"] == f"GAMP {real}", v
    assert fila_corrida(srv, cid)["decision"] is None and gamp_de(srv, P1) == f"GAMP {real}"


def test_misma_categoria_no_pide_confirmacion(srv, guia):
    cid, cat = sembrar_corrida(srv, P1, guia)
    poner_gamp(srv, P1, f"GAMP {cat}")
    r = decidir(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat, "categoria_vigente_vista": f"GAMP {cat}"})
    assert r.status_code == 200, r.text
    assert gamp_de(srv, P1) == f"GAMP {cat}" and origen_de(srv)["gamp_origen"] == f"corrida:{cid}"


def test_rechazada_no_toca_categoria_ni_origen(srv, guia):
    cid, cat = sembrar_corrida(srv, P1, guia)
    poner_gamp(srv, P1, f"GAMP {otra(cat)}")
    antes = origen_de(srv)
    r = decidir(srv, P1, cid, {"decision": "rechazada", "categoria_final": None, "motivo": "No corresponde."})
    assert r.status_code == 200 and r.json()["gamp_origen"] is None
    assert gamp_de(srv, P1) == f"GAMP {otra(cat)}" and origen_de(srv) == antes


@pytest.mark.parametrize("extra, campo", [({}, "categoria_vigente_vista"), ({"categoria_vigente_vista": 4}, "categoria_vigente_vista"),
                                          ({"categoria_vigente_vista": "GAMP 2"}, "categoria_vigente_vista"),
                                          ({"categoria_vigente_vista": "", "confirmar_cambio": "si"}, "confirmar_cambio")])
def test_falta_categoria_vigente_vista_400_pero_no_en_rechazada(srv, guia, extra, campo):
    poner_gamp(srv, P1, None)
    cid, cat = sembrar_corrida(srv, P1, guia)
    r = decidir(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat, **extra})
    assert r.status_code == 400 and r.json()["campo"] == campo
    assert fila_corrida(srv, cid)["decision"] is None
    r2 = decidir(srv, P1, cid, {"decision": "rechazada", "categoria_final": None})   # rechazada no usa el campo
    assert r2.status_code == 200


def test_dos_decisiones_simultaneas_con_vigente_distinta_gana_una(srv, guia):
    # solo la corrida vigente (la más reciente) se puede decidir: las dos decisiones compiten por la misma corrida
    cid2, cat1 = sembrar_corrida(srv, P1, guia)
    vig = otra(cat1)
    poner_gamp(srv, P1, f"GAMP {vig}")
    cuerpos = [(cid2, {"decision": "aceptada", "categoria_final": cat1}),
               (cid2, {"decision": "modificada", "categoria_final": otra(cat1, vig), "motivo": MOTIVO})]
    resultados, barrera = [], threading.Barrier(len(cuerpos))

    def lanzar(cid, cuerpo):
        cuerpo = {**cuerpo, "categoria_vigente_vista": f"GAMP {vig}", "confirmar_cambio": True, "motivo": MOTIVO}
        se = ses(srv, "adm_a")
        barrera.wait()
        resultados.append((cid, cuerpo, se.post(f"{srv.base}/api/projects/{P1}/agentes/corridas/{cid}/decision", json=cuerpo, timeout=60)))

    hilos = [threading.Thread(target=lanzar, args=c) for c in cuerpos]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert sorted(r.status_code for _, _, r in resultados) == [200, 409], [r.text for _, _, r in resultados]
    ganadora = next((cid, c) for cid, c, r in resultados if r.status_code == 200)
    perdedora = next((cid, r) for cid, _, r in resultados if r.status_code == 409)
    assert perdedora[1].json()["reason"] == "categoria_cambio"
    assert gamp_de(srv, P1) == f"GAMP {ganadora[1]['categoria_final']}"
    assert origen_de(srv)["gamp_origen"] == f"corrida:{ganadora[0]}"
    fila = fila_corrida(srv, cid2)
    assert fila["decision"] == ganadora[1]["decision"] and fila["categoria_final"] == ganadora[1]["categoria_final"]   # la perdedora no escribió nada


def test_get_proyecto_expone_el_origen_de_la_categoria(srv, guia):
    poner_gamp(srv, P1, None)
    cid, cat = sembrar_corrida(srv, P1, guia)
    assert decidir(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat, "categoria_vigente_vista": ""}).status_code == 200
    r = ses(srv, "adm_a").get(f"{srv.base}/api/projects/{P1}", timeout=15)
    p = r.json()["project"]
    assert p["gamp_category"] == f"GAMP {cat}" and p["gamp_origen"] == f"corrida:{cid}"
    assert p["gamp_decidida_por"] == "adm_a" and p["gamp_decidida_en"].endswith("+00:00")


def test_categoria_heredada_que_no_normaliza_cuenta_como_vigente(srv, guia):
    cid, cat = sembrar_corrida(srv, P1, guia)
    poner_gamp(srv, P1, "Categoría IV")
    cuerpo = {"decision": "aceptada", "categoria_final": cat, "categoria_vigente_vista": "Categoría IV"}
    r = decidir(srv, P1, cid, cuerpo)
    assert r.status_code == 409 and r.json()["reason"] == "requiere_confirmacion" and r.json()["vigente"] == "Categoría IV"
    assert gamp_de(srv, P1) == "Categoría IV" and fila_corrida(srv, cid)["decision"] is None
    r = decidir(srv, P1, cid, {**cuerpo, "categoria_vigente_vista": ""})
    assert r.status_code == 409 and r.json()["reason"] == "categoria_cambio" and r.json()["vigente"] == "Categoría IV"
    r = decidir(srv, P1, cid, {**cuerpo, "confirmar_cambio": True, "motivo": MOTIVO})
    assert r.status_code == 200, r.text
    assert gamp_de(srv, P1) == f"GAMP {cat}"
    ev = [e for e in auditoria(srv, "agente_decision", P1) if cid in e["detail"]]
    assert len(ev) == 1 and "anterior: Categoría IV" in ev[0]["detail"]


def test_si_la_categoria_cambia_entre_la_lectura_y_la_escritura_da_409_y_no_consume_la_decision(srv, guia):
    """Simula en SQLite el entrelazado que en Postgres (sin bloqueo) pasaría entre dos pedidos: un disparador cambia la
    categoría justo después de consumir la decisión y antes de escribirla. La escritura es comparar-y-escribir: no pisa,
    deshace todo (la decisión queda sin consumir) y no deja auditoría."""
    cid, cat = sembrar_corrida(srv, P1, guia)
    poner_gamp(srv, P1, "GAMP 4")
    n_aud = len(auditoria(srv, "agente_decision", P1))
    con = _con(srv.db_path)
    try:
        con.execute("CREATE TRIGGER t_otro_escritor AFTER UPDATE ON agent_runs BEGIN "
                    "UPDATE projects SET gamp_category = 'GAMP 1' WHERE id = '" + P1 + "'; END")
        con.commit()
    finally:
        con.close()
    try:
        nueva = otra(cat, "1", "4") if cat != "4" else "3"
        r = decidir(srv, P1, cid, {"decision": "modificada", "categoria_final": nueva, "categoria_vigente_vista": "GAMP 4",
                                   "confirmar_cambio": True, "motivo": MOTIVO})
    finally:
        con = _con(srv.db_path)
        try:
            con.execute("DROP TRIGGER t_otro_escritor")
            con.commit()
        finally:
            con.close()
    assert r.status_code == 409, r.text
    # el disparador corre dentro de la misma transacción, así que el ROLLBACK también deshace su cambio (un escritor real
    # ya habría confirmado el suyo); lo que importa: se informa la categoría vigente después de deshacer, y no se pisó
    assert r.json()["reason"] == "categoria_cambio" and r.json()["vigente"] == gamp_de(srv, P1) == "GAMP 4"
    assert fila_corrida(srv, cid)["decision"] is None          # el ROLLBACK deshizo también el consumo de la decisión
    assert len(auditoria(srv, "agente_decision", P1)) == n_aud
