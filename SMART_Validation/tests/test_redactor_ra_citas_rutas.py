"""Seguridad de POST .../redactor/RA/citas-frs («Guardar igual» sobre las citas viejas al FRS). Cada rechazo lleva su control positivo: el
mismo pedido, quitada la traba, funciona. Servidor real con base descartable; datos inventados (LIMS Prueba), sin proveedor."""
import concurrent.futures as cf
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _redactor_helper import sembrar_documento  # noqa: E402
from test_lector_rutas import auditoria, pedir, ses, sql  # noqa: E402
from test_redactor_ra_rutas import guion_ra, listo, rr, sql_w  # noqa: E402
from test_redactor_urs_rutas import _fixture  # noqa: E402

ACCION = "redactor_ra_citas_aceptadas"
VIEJAS = ["FRS-098", "FRS-099"]
MALO = {"ids": VIEJAS}


@pytest.fixture(scope="module")
def srv():
    yield from _fixture(guion_ra())


def con_citas_viejas(s):
    """Un proyecto con FRS guardado y un RA guardado que cita dos requisitos que ese FRS no tiene."""
    pid = listo(s)
    sembrar_documento(s, pid, "RA", {
        "schemaVersion": "1.0", "type": "RA", "package": {"code": "P1", "systemName": "Sistema Ejemplo"},
        "document": {"code": "RA-P1", "version": "1.0", "gampCategory": "GAMP 4", "status": "Borrador"},
        "secciones": [{"tipo": "tabla-fmea", "titulo": "MATRIZ DE RIESGOS FMEA",
                       "filas": [{"id": "RA-001", "urs": "URS-001", "peligro": "Dato de prueba", "control": "", "origen": "FRS-099 | FRS-098 | URS-001"}]}]})
    return pid


def ruta(pid):
    return rr(pid, "citas-frs")


def enviar(s, pid, usuario="adm_a", cuerpo=None, **kw):
    return pedir(s, usuario, "POST", ruta(pid), json={"ids": VIEJAS} if cuerpo is None else cuerpo, **kw)


def fila(s, pid):
    return sql(s, "SELECT rev, status, json_data, updated_at FROM documents WHERE project_id = ? AND doc_type = 'RA'", (pid,))[0]


def decisiones(s, pid):
    return [e for e in auditoria(s, pid) if e["action"] == ACCION]


def intacto(s, pid, antes):
    assert dict(fila(s, pid)) == antes and decisiones(s, pid) == []


def control_positivo(s, pid):
    r = enviar(s, pid)
    assert r.status_code == 200 and r.json()["aceptadas"] == 2, r.text
    assert len(decisiones(s, pid)) == 1 and '"cita_frs_desactualizada"' in fila(s, pid)["json_data"]


def test_proyecto_cerrado(srv):
    pid = con_citas_viejas(srv)
    antes = dict(fila(srv, pid))
    estado = sql(srv, "SELECT status FROM projects WHERE id = ?", (pid,))[0]["status"]
    sql_w(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    r = enviar(srv, pid)
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", r.text
    intacto(srv, pid, antes)
    sql_w(srv, "UPDATE projects SET status = ? WHERE id = ?", (estado, pid))
    control_positivo(srv, pid)


def test_ra_aprobado(srv):
    pid = con_citas_viejas(srv)
    sql_w(srv, "UPDATE documents SET status = 'approved' WHERE project_id = ? AND doc_type = 'RA'", (pid,))
    antes = dict(fila(srv, pid))
    r = enviar(srv, pid)
    assert r.status_code == 409 and r.json()["reason"] == "documento_aprobado", r.text
    intacto(srv, pid, antes)
    sql_w(srv, "UPDATE documents SET status = 'draft' WHERE project_id = ? AND doc_type = 'RA'", (pid,))
    control_positivo(srv, pid)


@pytest.mark.parametrize("usuario,codigo", [("ana_a", 403), ("aud_a", 403), ("sa", 403), ("adm_b", 404)])
def test_sin_permiso_o_de_otro_proyecto(srv, usuario, codigo):
    pid = con_citas_viejas(srv)
    antes = dict(fila(srv, pid))
    r = enviar(srv, pid, usuario)
    assert r.status_code == codigo, (r.status_code, r.text)
    intacto(srv, pid, antes)
    control_positivo(srv, pid)


def test_sin_sesion(srv):
    pid = con_citas_viejas(srv)
    antes = dict(fila(srv, pid))
    r = enviar(srv, pid, usuario=None)
    assert r.status_code == 401, (r.status_code, r.text)
    intacto(srv, pid, antes)
    control_positivo(srv, pid)


@pytest.mark.parametrize("cabeceras", [{"Origin": "https://sitio-ajeno.example"}, {"Origin": "null"}, {"Referer": "https://sitio-ajeno.example/x"}],
                         ids=("origin_ajeno", "origin_null", "referer_ajeno"))
def test_origen_ajeno(srv, cabeceras):
    pid = con_citas_viejas(srv)
    antes = dict(fila(srv, pid))
    r = enviar(srv, pid, headers=cabeceras)
    assert r.status_code == 403 and r.json()["error"] == "Origen no permitido", (r.status_code, r.text)
    intacto(srv, pid, antes)
    r = enviar(srv, pid, headers={"Origin": srv.base})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("cuerpo", [
    {"ids": "FRS-099"}, {"ids": None}, {"ids": {}}, {"ids": []}, {"ids": [f"FRS-{n:03d}" for n in range(501)]}, {"ids": [99]},
    {"ids": ["URS-001"]}, {"ids": ["frs-099"]}, {"ids": ["FRS-9"]}, {"ids": ["FRS-099<script>"]}, {"ids": ["FRS-099' OR '1'='1"]},
    {"ids": ["FRS-099\nFRS-098"]}, {"ids": VIEJAS, "extra": "x"}, {}, []],
    ids=("texto", "nulo", "objeto", "vacia", "mas_de_500", "numero", "otro_prefijo", "minusculas", "corto", "html", "sql", "salto", "campo_de_mas",
         "sin_ids", "no_objeto"))
def test_ids_mal_formados(srv, cuerpo):
    pid = con_citas_viejas(srv)
    antes = dict(fila(srv, pid))
    r = enviar(srv, pid, cuerpo=cuerpo)
    assert r.status_code == 400, (r.status_code, r.text)
    intacto(srv, pid, antes)
    control_positivo(srv, pid)


@pytest.mark.parametrize("ids", [["FRS-099"], VIEJAS + ["FRS-001"], ["FRS-097", "FRS-099"], ["FRS-099", "FRS-099"]],
                         ids=("falta_una", "sobra_una", "otra", "repetida"))
def test_ids_que_no_son_las_pendientes(srv, ids):
    pid = con_citas_viejas(srv)
    antes = dict(fila(srv, pid))
    r = enviar(srv, pid, cuerpo={"ids": ids})
    assert r.status_code == 409 and r.json()["reason"] == "citas_cambiaron", r.text
    intacto(srv, pid, antes)
    control_positivo(srv, pid)


def test_repetir_el_pedido_asienta_una_sola_vez(srv):
    pid = con_citas_viejas(srv)
    control_positivo(srv, pid)
    antes = dict(fila(srv, pid))
    r = enviar(srv, pid)
    assert r.status_code == 409 and r.json()["reason"] == "citas_cambiaron", r.text
    assert dict(fila(srv, pid)) == antes and len(decisiones(srv, pid)) == 1
    assert antes["json_data"].count('"cita_frs_desactualizada"') == 2          # una por cita, no por pedido


def test_dos_pedidos_a_la_vez_escriben_una_sola_vez(srv):
    for _vuelta in range(3):
        pid = con_citas_viejas(srv)
        rev = fila(srv, pid)["rev"]
        sesiones = [ses(srv, "adm_a") for _ in range(2)]
        with cf.ThreadPoolExecutor(2) as ex:
            res = list(ex.map(lambda s_: s_.post(srv.base + ruta(pid), json={"ids": VIEJAS}, timeout=60), sesiones))
        assert sorted(r.status_code for r in res) == [200, 409], [r.text for r in res]
        assert fila(srv, pid)["rev"] == rev + 1 and len(decisiones(srv, pid)) == 1


def test_la_auditoria_solo_lleva_conteo_y_revision(srv):
    pid = con_citas_viejas(srv)
    control_positivo(srv, pid)
    detalle = decisiones(srv, pid)[0]["detail"]
    assert re.fullmatch(r"La persona decidio guardar el RA igual, con 2 cita\(s\) desactualizada\(s\) \(rev \d+\)\.", detalle), detalle
