"""Funcion <-> proceso en las rutas de Mapi (E2 / T16 a T19) contra server.py real (proceso aparte, base descartable, proveedor
SIMULADO). Datos inventados."""
import json
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_lector_rutas import pedir, sql
from test_mapeador_rutas import BASE, CANARIO, RESP, _fix, auditoria, nuevo, post  # noqa: F401
from test_mapeador_procesos_rutas import editar_lista, lista, postp, w  # noqa: F401

FUNCIONES = [{"id": "F-01", "nombre": "Alta de muestra", "pagina": 12}, {"id": "F-02", "nombre": "Emisión de informe", "pagina": 30},
             {"id": "F-03", "nombre": f"Revisión <b>{CANARIO}</b>", "pagina": 41}]


@pytest.fixture(scope="module")
def srvf():
    """Servidor con funciones simuladas; `s.funciones(lista)` reescribe el archivo (el servidor lo lee en cada pedido)."""
    d = tempfile.mkdtemp(prefix="sv_mapi_fun_")
    ruta = Path(d) / "funciones.json"
    ruta.write_text(json.dumps(FUNCIONES), encoding="utf-8")
    gen = _fix([RESP], MAPEADOR_FUNCIONES_SIMULADAS=str(ruta))
    s = next(gen)
    s.funciones = lambda l: ruta.write_text(json.dumps(l), encoding="utf-8")
    s.funciones(FUNCIONES)
    yield s
    try:
        next(gen)
    except StopIteration:
        pass
    shutil.rmtree(d, ignore_errors=True)


def armar(s, n=2):
    """Proyecto con n procesos activos (PR1..PRn), sin mapas. Devuelve (pid, version de la lista)."""
    s.funciones(FUNCIONES)
    pid = nuevo(s)
    r = editar_lista(s, pid, 0, *[{"op": "agregar", "nombre": f"Proceso numero {i}"} for i in range(1, n + 1)])
    assert r.status_code == 200, r.text
    return pid, r.json()["version"]


def op(s, pid, version, *ops, usuario="adm_a"):
    return editar_lista(s, pid, version, *ops, usuario=usuario)


def asignaciones(s, pid):
    return [(f["proceso"], f["funcion_id"], f["origen"], f["confirmado_por"], f["quitada_en"] is not None)
            for f in sql(s, "SELECT * FROM mapeador_proceso_funciones WHERE project_id = ? ORDER BY proceso, funcion_id", (pid,))]


def con_paso_y_funcion(s, pid, codigo, fid, rev=0):
    r = postp(s, pid, codigo, "editar", {"rev": rev, "operaciones": [{"op": "agregar_paso", "valor": "Paso uno"},
                                                                     {"op": "vincular_funcion", "paso": "P1", "funcion_id": fid}]})
    assert r.status_code == 200, r.text
    return r.json()


# ── T16 ────────────────────────────────────────────────────────────────────────────────────────────────────
def test_asignar_la_misma_funcion_a_dos_procesos_quitar_y_reasignar(srvf):
    pid, v = armar(srvf)
    r = op(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"}, {"op": "asignar_funcion", "codigo": "PR2", "funcion_id": "F-01"})
    assert r.status_code == 200 and r.json()["version"] == v + 1, r.text
    assert asignaciones(srvf, pid) == [("PR1", "F-01", "persona", None, False), ("PR2", "F-01", "persona", None, False)]
    r = op(srvf, pid, v + 1, {"op": "quitar_funcion", "codigo": "PR1", "funcion_id": "F-01"})
    assert r.status_code == 200
    assert asignaciones(srvf, pid)[0][4] is True and asignaciones(srvf, pid)[1][4] is False
    r = op(srvf, pid, v + 2, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"})
    assert r.status_code == 200 and asignaciones(srvf, pid)[0] == ("PR1", "F-01", "persona", None, False)
    r = op(srvf, pid, v + 3, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"})          # ya activa: idempotente
    assert r.status_code == 200 and len(asignaciones(srvf, pid)) == 2


def test_quitar_con_paso_vigente_es_422_pero_un_paso_retirado_no_bloquea(srvf):
    pid, v = armar(srvf, 1)
    j = con_paso_y_funcion(srvf, pid, "PR1", "F-01")
    op(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"})
    r = op(srvf, pid, v + 1, {"op": "quitar_funcion", "codigo": "PR1", "funcion_id": "F-01"})
    assert r.status_code == 422 and r.json()["reason"] == "funcion_en_uso_en_paso"
    assert asignaciones(srvf, pid)[0][4] is False
    # el paso se quita (queda retirado: ya no esta en el mapa) y la funcion deja de bloquear
    q = postp(srvf, pid, "PR1", "editar", {"rev": j["rev"], "operaciones": [{"op": "agregar_paso", "valor": "Otro"}, {"op": "quitar_paso", "paso": "P1"}]})
    assert q.status_code == 200, q.text
    r = op(srvf, pid, v + 1, {"op": "quitar_funcion", "codigo": "PR1", "funcion_id": "F-01"})
    assert r.status_code == 200, r.text


def test_funcion_desconocida_o_mal_formada_es_422(srvf):
    pid, v = armar(srvf, 1)
    for fid in ("F-99", "x y", "", "a" * 41, None, 5):
        r = op(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": fid})
        assert r.status_code == 422 and r.json()["reason"] in ("funcion_inexistente", "operacion_invalida"), (fid, r.text)
    assert asignaciones(srvf, pid) == [] and lista(srvf, pid).json()["version"] == v


def test_editar_un_paso_con_funcion_no_asignada_la_asigna_y_lo_informa(srvf):
    pid, v = armar(srvf, 1)
    j = con_paso_y_funcion(srvf, pid, "PR1", "F-02")
    assert j["funciones_asignadas_automaticamente"] == ["F-02"]
    assert asignaciones(srvf, pid) == [("PR1", "F-02", "paso", None, False)]
    r = postp(srvf, pid, "PR1", "editar", {"rev": j["rev"], "operaciones": [{"op": "modificar_paso", "paso": "P1", "campo": "quien", "valor": "Calidad"}]})
    assert r.status_code == 200 and r.json()["funciones_asignadas_automaticamente"] == []        # ya estaba


def test_confirmar_funciones_fija_usuario_y_fecha_y_audita_solo_codigos(srvf):
    pid, v = armar(srvf, 2)
    op(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"}, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-03"})
    r = op(srvf, pid, v + 1, {"op": "confirmar_funciones", "codigo": "PR1"})
    assert r.status_code == 200, r.text
    filas = sql(srvf, "SELECT confirmado_por, confirmado_en FROM mapeador_proceso_funciones WHERE project_id = ?", (pid,))
    assert {f["confirmado_por"] for f in filas} == {"adm_a"} and all(f["confirmado_en"] for f in filas)
    det = json.dumps([a["detail"] for a in auditoria(srvf, pid) if a["action"] == "mapeador_procesos"])
    assert "asignar_funcion PR1" in det and "confirmar_funciones PR1" in det and CANARIO not in det and "F-01" not in det


def test_cerrado_archivado_y_fuera_de_alcance_bloquean(srvf):
    pid, v = armar(srvf, 3)
    op(srvf, pid, v, {"op": "archivar", "codigo": "PR2"}, {"op": "fuera_alcance", "codigo": "PR3"})
    for codigo, razon in (("PR2", "proceso_archivado"), ("PR3", "proceso_fuera_alcance"), ("PR9", "proceso_inexistente")):
        for o in ({"op": "asignar_funcion", "codigo": codigo, "funcion_id": "F-01"}, {"op": "confirmar_funciones", "codigo": codigo}):
            r = op(srvf, pid, v + 1, o)
            assert r.json()["reason"] == razon and r.status_code in (404, 409), (o, r.text)
    assert asignaciones(srvf, pid) == []
    w(srvf, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    r = op(srvf, pid, v + 1, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"})
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado" and asignaciones(srvf, pid) == []


def test_limite_de_funciones_por_proceso(srvf):
    pid, v = armar(srvf, 1)
    srvf.funciones([{"id": f"G-{i:03d}", "nombre": "n", "pagina": 1} for i in range(205)])
    for i in range(0, 200, 50):
        r = op(srvf, pid, v, *[{"op": "asignar_funcion", "codigo": "PR1", "funcion_id": f"G-{k:03d}"} for k in range(i, i + 50)][:50])
        assert r.status_code == 200, r.text
        v = r.json()["version"]
    r = op(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "G-200"})
    assert r.status_code == 422 and r.json()["reason"] == "limite_funciones"


def test_dos_pedidos_con_la_misma_version_no_pierden_ninguna_asignacion(srvf):
    pid, v = armar(srvf, 2)
    a = op(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR1", "funcion_id": "F-01"})
    b = op(srvf, pid, v, {"op": "asignar_funcion", "codigo": "PR2", "funcion_id": "F-02"})
    assert a.status_code == 200 and b.status_code == 409 and b.json()["reason"] == "conflicto_lista"
    assert len(asignaciones(srvf, pid)) == 1                                  # la perdedora no escribio nada
    b = op(srvf, pid, b.json()["version"], {"op": "asignar_funcion", "codigo": "PR2", "funcion_id": "F-02"})
    assert b.status_code == 200 and len(asignaciones(srvf, pid)) == 2
