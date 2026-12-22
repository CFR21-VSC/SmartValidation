"""Segunda lectura del HLRA por las rutas del redactor: estimado que la incluye, trabajo que la hace, rutas de decision, permisos y bloqueos.
Servidor real en procesos aparte con base descartable y proveedor SIMULADO (AGENTES_GUION): sin red ni clave real. Datos inventados."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _redactor_helper import salida_hlra, salida_verificador  # noqa: E402
from test_lector_rutas import auditoria, nuevo, pedir, sql  # noqa: E402
from test_redactor_hlra_rutas import aceptar_todo, crear, esperar, listo, propuesta, rh  # noqa: E402,F401
from test_redactor_urs_rutas import _fixture  # noqa: E402

GUION_VERIF = [salida_hlra(), salida_verificador(6)]


@pytest.fixture(scope="module")
def srv_v():
    """Segunda lectura encendida; el verificador contesta «sostenido» a los seis items verificables del HLRA de prueba."""
    yield from _fixture(GUION_VERIF, VERIFICADOR_HABILITADO="1")


@pytest.fixture(scope="module")
def srv_off():
    yield from _fixture([salida_hlra()])


def estimar(s, pid):
    r = pedir(s, "adm_a", "POST", rh(pid, "estimar"), json={"modo": "nuevo"})
    assert r.status_code == 200, r.text
    return r.json()


# ── T5: estimado ─────────────────────────────────────────────────────────────────────────────────────

def test_estimar_incluye_verificacion_en_un_solo_numero(srv_v, srv_off):
    on, off = estimar(srv_v, listo(srv_v)), estimar(srv_off, listo(srv_off))
    assert on["verificacion"]["incluida"] is True and on["verificacion"]["estimado_usd"] > 0 and on["verificacion"]["lotes"] >= 1
    assert on["estimado_usd"] == pytest.approx(off["estimado_usd"] + on["verificacion"]["estimado_usd"], abs=1e-4)
    assert on["maximo_usd"] > off["maximo_usd"] and on["techo_teorico_usd"] > off["techo_teorico_usd"]


def test_estimar_apagado_igual_que_antes(srv_off):
    e = estimar(srv_off, listo(srv_off))
    assert "verificacion" not in e


def test_trabajo_con_maximo_de_antes_da_estimado_cambio(srv_v, srv_off):
    maximo_sin = estimar(srv_off, listo(srv_off))["maximo_usd"]
    pid = listo(srv_v)
    r = pedir(srv_v, "adm_a", "POST", rh(pid, "trabajos"), json={"modo": "nuevo", "confirmo_maximo_usd": maximo_sin})
    assert r.status_code == 409 and r.json()["reason"] == "estimado_cambio"
    assert r.json()["estimado"]["verificacion"]["incluida"] is True


def test_el_trabajo_anota_la_segunda_lectura_en_sus_versiones_y_apagado_no(srv_v, srv_off):
    pid = listo(srv_v)
    tid = crear(srv_v, pid)
    v = json.loads(sql(srv_v, "SELECT versiones_json FROM redactor_trabajos WHERE id = ?", (tid,))[0]["versiones_json"])
    assert v["verificador"]["instrucciones"] and v["verificador"]["verificacion"]
    pid2 = listo(srv_off)
    tid2 = crear(srv_off, pid2)
    v2 = json.loads(sql(srv_off, "SELECT versiones_json FROM redactor_trabajos WHERE id = ?", (tid2,))[0]["versiones_json"])
    assert "verificador" not in v2


def test_el_costo_real_entra_en_el_estimado_y_el_gasto_suma_la_segunda_lectura(srv_v):
    """El proveedor simulado cobra una cantidad fija de tokens por llamada (no es un uso realista): lo que se prueba es que el estimado
    y el maximo cubren lo gastado y que el gasto del trabajo incluye la llamada de la segunda lectura."""
    pid = listo(srv_v)
    e = estimar(srv_v, pid)
    tid = crear(srv_v, pid)
    t = esperar(srv_v, pid, tid)
    assert t["estado"] == "listo" and 0 < t["gastado_usd"] <= e["estimado_usd"] and t["gastado_usd"] <= t["maximo_usd"]
    llamadas = sql(srv_v, "SELECT COUNT(*) AS n FROM agent_runs WHERE project_id = ? AND agente IN ('redactor_hlra', 'verificador')",
                    (pid,))[0]["n"]
    assert llamadas == 2                                    # la redaccion y un lote de segunda lectura
    reservas = sql(srv_v, "SELECT estado, clave FROM redactor_reservas WHERE trabajo_id = ?", (tid,))
    assert len(reservas) == 2 and all(r["estado"] != "en_curso" for r in reservas) and any(":V1:" in r["clave"] for r in reservas)
