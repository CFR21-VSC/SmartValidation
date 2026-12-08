"""Cambio manual de la categoría GAMP: POST /api/projects/{id}/agentes/categoria (datos sintéticos, servidor real).
Sin corrida, sin IA, con motivo obligatorio y auditoría; sin auditoría no hay cambio."""
import shutil
import threading

import pytest
import requests

from _permisos_helper import _con, sembrar_usuario, dar_acceso
from test_agentes_rutas import (NO_ENCONTRADA, P1, _renombrar, _servidor, auditoria, gamp_de, n_corridas, poner_gamp, ses)

MOTIVO = "Cambio acordado con el responsable de calidad."


@pytest.fixture(scope="module")
def srv():
    s, d = _servidor(None)
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def srv_apagado():
    s, d = _servidor(None, AGENTES_HABILITADOS="false")
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def cambiar(s, cuerpo, pid=P1, usuario="adm_a", **kw):
    return ses(s, usuario).post(f"{s.base}/api/projects/{pid}/agentes/categoria", json=cuerpo, timeout=30, **kw)


def origen_de(s, pid=P1):
    con = _con(s.db_path)
    try:
        return dict(con.execute("SELECT gamp_origen, gamp_decidida_por, gamp_decidida_en FROM projects WHERE id=?", (pid,)).fetchone())
    finally:
        con.close()


def test_cambia_categoria_con_motivo_y_marca_manual_panel(srv):
    poner_gamp(srv, P1, "GAMP 4")
    r = cambiar(srv, {"categoria": "3", "motivo": MOTIVO, "categoria_vigente_vista": "GAMP 4"})
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "gamp_category": "GAMP 3", "gamp_origen": "manual_panel"}
    assert gamp_de(srv, P1) == "GAMP 3"
    o = origen_de(srv)
    assert o["gamp_origen"] == "manual_panel" and o["gamp_decidida_por"] == "adm_a" and o["gamp_decidida_en"].endswith("+00:00")


def test_sin_categoria_previa_tambien_se_puede_fijar(srv):
    poner_gamp(srv, P1, None)
    assert cambiar(srv, {"categoria": "5", "motivo": MOTIVO, "categoria_vigente_vista": None}).status_code == 200
    assert gamp_de(srv, P1) == "GAMP 5"


def test_no_crea_corrida_y_audita_anterior_nueva_motivo_y_usuario(srv):
    poner_gamp(srv, P1, "GAMP 4")
    n, eventos = n_corridas(srv), len(auditoria(srv, "agente_categoria_manual", P1))
    assert cambiar(srv, {"categoria": "1", "motivo": MOTIVO, "categoria_vigente_vista": "GAMP 4"}).status_code == 200
    assert n_corridas(srv) == n
    ev = auditoria(srv, "agente_categoria_manual", P1)
    assert len(ev) == eventos + 1 and ev[-1]["username"] == "adm_a"
    assert ev[-1]["detail"] == f"Categoría anterior: GAMP 4. Categoría nueva: GAMP 1. Motivo: {MOTIVO}."


@pytest.mark.parametrize("motivo", [None, "", "x" * 9, "x" * 501, "   corto   ", 7])
def test_motivo_de_9_o_501_caracteres_da_400_con_campo(srv, motivo):
    poner_gamp(srv, P1, "GAMP 4")
    r = cambiar(srv, {"categoria": "3", "motivo": motivo, "categoria_vigente_vista": "GAMP 4"})
    assert r.status_code == 400 and r.json()["campo"] == "motivo"
    assert gamp_de(srv, P1) == "GAMP 4"


def test_motivo_en_los_limites_se_acepta(srv):
    poner_gamp(srv, P1, "GAMP 4")
    assert cambiar(srv, {"categoria": "3", "motivo": "m" * 10, "categoria_vigente_vista": "GAMP 4"}).status_code == 200
    assert cambiar(srv, {"categoria": "4", "motivo": "m" * 500, "categoria_vigente_vista": "GAMP 3"}).status_code == 200


@pytest.mark.parametrize("categoria", [None, "", "2", "GAMP 3", 3, ["3"]])
def test_categoria_invalida_da_400(srv, categoria):
    poner_gamp(srv, P1, "GAMP 4")
    r = cambiar(srv, {"categoria": categoria, "motivo": MOTIVO, "categoria_vigente_vista": "GAMP 4"})
    assert r.status_code == 400 and r.json()["campo"] == "categoria"
    assert gamp_de(srv, P1) == "GAMP 4"


@pytest.mark.parametrize("vista", [4, "GAMP 2"])
def test_vista_mal_formada_o_ausente_da_400(srv, vista):
    poner_gamp(srv, P1, "GAMP 4")
    r = cambiar(srv, {"categoria": "3", "motivo": MOTIVO, "categoria_vigente_vista": vista})
    assert r.status_code == 400 and r.json()["campo"] == "categoria_vigente_vista"
    r = cambiar(srv, {"categoria": "3", "motivo": MOTIVO})
    assert r.status_code == 400 and r.json()["campo"] == "categoria_vigente_vista"
    assert gamp_de(srv, P1) == "GAMP 4"


def test_misma_categoria_400_sin_cambio(srv):
    poner_gamp(srv, P1, "GAMP 4")
    eventos = len(auditoria(srv, "agente_categoria_manual", P1))
    r = cambiar(srv, {"categoria": "4", "motivo": MOTIVO, "categoria_vigente_vista": "GAMP 4"})
    assert r.status_code == 400 and r.json()["reason"] == "sin_cambio"
    assert len(auditoria(srv, "agente_categoria_manual", P1)) == eventos


def test_vista_desactualizada_409_con_la_vigente(srv):
    poner_gamp(srv, P1, "GAMP 4")
    for vista in ("GAMP 3", "", None):
        r = cambiar(srv, {"categoria": "5", "motivo": MOTIVO, "categoria_vigente_vista": vista})
        assert r.status_code == 409 and r.json()["reason"] == "categoria_cambio" and r.json()["vigente"] == "GAMP 4", vista
    assert gamp_de(srv, P1) == "GAMP 4"


def test_funciona_con_los_agentes_apagados(srv_apagado):
    poner_gamp(srv_apagado, P1, "GAMP 4")
    r = cambiar(srv_apagado, {"categoria": "3", "motivo": MOTIVO, "categoria_vigente_vista": "GAMP 4"})
    assert r.status_code == 200, r.text
    assert gamp_de(srv_apagado, P1) == "GAMP 3"


def test_permisos(srv):
    sembrar_usuario(srv.db_path, "sup_cm", "admin", superadmin=True)
    dar_acceso(srv.db_path, "sup_cm", P1)
    poner_gamp(srv, P1, "GAMP 4")
    cuerpo = {"categoria": "3", "motivo": MOTIVO, "categoria_vigente_vista": "GAMP 4"}
    for u in ("ana_a", "aud_a", "sup_cm"):
        r = cambiar(srv, cuerpo, usuario=u)
        assert r.status_code == 403 and r.json()["ok"] is False, u
    r = cambiar(srv, cuerpo, usuario="adm_b")
    assert r.status_code == 404 and r.json() == NO_ENCONTRADA
    r = requests.post(f"{srv.base}/api/projects/{P1}/agentes/categoria", json=cuerpo, timeout=15)
    assert r.status_code == 401
    assert gamp_de(srv, P1) == "GAMP 4"
    assert cambiar(srv, cuerpo).status_code == 200      # control positivo


def test_origen_ajeno_se_rechaza(srv):
    poner_gamp(srv, P1, "GAMP 4")
    r = cambiar(srv, {"categoria": "3", "motivo": MOTIVO, "categoria_vigente_vista": "GAMP 4"},
                headers={"Origin": "http://sitio-ajeno.example"})
    assert r.status_code == 403 and gamp_de(srv, P1) == "GAMP 4"


@pytest.mark.parametrize("crudo", ["null", "[1]", '"x"'])
def test_cuerpo_que_no_es_objeto_da_400(srv, crudo):
    r = ses(srv, "adm_a").post(f"{srv.base}/api/projects/{P1}/agentes/categoria", data=crudo,
                               headers={"Content-Type": "application/json"}, timeout=10)
    assert r.status_code == 400 and r.json()["ok"] is False


def test_si_la_auditoria_falla_se_vuelve_atras_todo(srv):
    poner_gamp(srv, P1, "GAMP 4")
    antes = origen_de(srv)
    _renombrar(srv, "audit_events", "audit_events_guardada")
    try:
        r = cambiar(srv, {"categoria": "3", "motivo": MOTIVO, "categoria_vigente_vista": "GAMP 4"})
        assert r.status_code == 500 and r.json()["ok"] is False
        assert "Traceback" not in r.text and "audit_events" not in r.text
    finally:
        _renombrar(srv, "audit_events_guardada", "audit_events")
    assert gamp_de(srv, P1) == "GAMP 4" and origen_de(srv) == antes
    # control positivo: con la auditoría de vuelta, el mismo cambio entra
    assert cambiar(srv, {"categoria": "3", "motivo": MOTIVO, "categoria_vigente_vista": "GAMP 4"}).status_code == 200


def test_dos_cambios_simultaneos_con_la_misma_vista_gana_uno(srv):
    poner_gamp(srv, P1, "GAMP 4")
    cuerpos = [{"categoria": c, "motivo": MOTIVO, "categoria_vigente_vista": "GAMP 4"} for c in ("1", "3", "5", "1", "3", "5")]
    resultados, barrera = [], threading.Barrier(len(cuerpos))

    def lanzar(cuerpo):
        se = ses(srv, "adm_a")
        barrera.wait()
        resultados.append((cuerpo, se.post(f"{srv.base}/api/projects/{P1}/agentes/categoria", json=cuerpo, timeout=60)))

    hilos = [threading.Thread(target=lanzar, args=(c,)) for c in cuerpos]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert sorted(r.status_code for _, r in resultados) == [200] + [409] * (len(cuerpos) - 1)
    ganador = next(c for c, r in resultados if r.status_code == 200)
    assert gamp_de(srv, P1) == f"GAMP {ganador['categoria']}"
    assert all(r.json()["reason"] == "categoria_cambio" for _, r in resultados if r.status_code == 409)


def test_categoria_heredada_que_no_normaliza_exige_confirmacion_y_se_audita_cruda(srv):
    poner_gamp(srv, P1, "Categoría IV")
    cuerpo = {"categoria": "3", "motivo": MOTIVO, "categoria_vigente_vista": "Categoría IV"}
    r = cambiar(srv, {**cuerpo, "categoria_vigente_vista": ""})
    assert r.status_code == 409 and r.json()["reason"] == "categoria_cambio" and r.json()["vigente"] == "Categoría IV"
    assert gamp_de(srv, P1) == "Categoría IV"
    eventos = len(auditoria(srv, "agente_categoria_manual", P1))
    r = cambiar(srv, cuerpo)
    assert r.status_code == 200, r.text
    assert gamp_de(srv, P1) == "GAMP 3"
    ev = auditoria(srv, "agente_categoria_manual", P1)
    assert len(ev) == eventos + 1 and ev[-1]["detail"].startswith("Categoría anterior: Categoría IV. ")


def test_si_la_escritura_comparada_no_se_aplica_da_409_y_no_escribe_ni_audita(srv):
    """Simula en SQLite al otro escritor que en Postgres (sin bloqueo) ganaria entre la lectura y la escritura: un disparador
    descarta el UPDATE del cambio manual, asi que el comparar-y-escribir devuelve que no se aplico (0 filas)."""
    poner_gamp(srv, P1, "GAMP 4")
    antes = origen_de(srv)
    n_aud = len(auditoria(srv, "agente_categoria_manual", P1))
    con = _con(srv.db_path)
    try:
        con.execute("CREATE TRIGGER t_no_se_aplica BEFORE UPDATE ON projects WHEN NEW.gamp_origen = 'manual_panel' "
                    "BEGIN SELECT RAISE(IGNORE); END")
        con.commit()
    finally:
        con.close()
    try:
        r = cambiar(srv, {"categoria": "3", "motivo": MOTIVO, "categoria_vigente_vista": "GAMP 4"})
    finally:
        con = _con(srv.db_path)
        try:
            con.execute("DROP TRIGGER t_no_se_aplica")
            con.commit()
        finally:
            con.close()
    assert r.status_code == 409, r.text
    assert r.json()["reason"] == "categoria_cambio" and r.json()["vigente"] == "GAMP 4"
    assert gamp_de(srv, P1) == "GAMP 4" and origen_de(srv) == antes
    assert len(auditoria(srv, "agente_categoria_manual", P1)) == n_aud
