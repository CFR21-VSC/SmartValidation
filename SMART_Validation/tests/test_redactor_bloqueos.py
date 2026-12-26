"""Bloqueos tempranos de los redactores: proyecto cerrado y documento firmado/aprobado, antes de reservar cupo o gastar.

server.py real en proceso aparte con proveedor simulado (como test_redactor_urs_rutas). El bloqueo por documento firmado usa el estado
`approved` de la fila (la misma comprobacion que hace el guardado); sin Omega configurado no hay otro dato. Los casos de «no se pudo
determinar» se prueban contra el modulo con un servidor falso."""
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_redactor_urs_rutas import (_fixture, GUION_OK, crear, esperar, estimar, guardar_req, listo_y_aceptado, n_trabajos,  # noqa: F401,E402
                                     proyecto_listo, ruta, srv, srv_parcial, pedir, sql)
from agentes import config, redactor_base_bloqueo as bq  # noqa: E402


def rg(pid, tipo, resto):
    return f"/api/projects/{pid}/redactor/{tipo}/{resto}"


def sql_w(s, consulta, args=()):
    con = sqlite3.connect(s.db_path)
    con.execute(consulta, args)
    con.commit()
    con.close()


def estado(s, pid):
    r = pedir(s, "adm_a", "GET", f"/api/projects/{pid}/redactor/estado")
    assert r.status_code == 200, r.text
    return {d["tipo"]: d for d in r.json()["documentos"]}


def huella_de_gasto(s, pid):
    return (n_trabajos(s, pid), sql(s, "SELECT COUNT(*) AS n FROM redactor_reservas WHERE project_id = ?", (pid,))[0]["n"],
            sql(s, "SELECT period, counter_key, n FROM usage_counters WHERE counter_key LIKE 'redactor%' ORDER BY period, counter_key"))


def test_el_orden_de_trabajo_se_define_una_sola_vez_en_el_servidor(srv):
    assert config.TIPOS_REDACTOR == ("HLRA", "VP", "URS", "FRS", "DS", "RA", "IRA")
    assert list(estado(srv, proyecto_listo(srv))) == ["HLRA", "VP", "URS", "FRS", "RA"]    # los registrados, en ese orden


def test_proyecto_abierto_y_documento_en_borrador_permiten(srv):
    pid = proyecto_listo(srv)
    est = estado(srv, pid)
    assert est["URS"]["bloqueo"] is None and est["HLRA"]["bloqueo"] is None and est["URS"]["listo"] is True
    assert est["URS"]["documento"]["estado"] == "draft"
    assert estimar(srv, pid).status_code == 200
    assert pedir(srv, "adm_a", "GET", ruta(pid, "precondiciones")).status_code == 200
    assert crear(srv, pid).status_code == 202


@pytest.mark.parametrize("como", ["status", "snapshot", "vsr"])
def test_proyecto_cerrado_bloquea_todo_sin_gastar(srv, como):
    pid = proyecto_listo(srv)
    tid = crear(srv, pid).json()["trabajo"]["id"]
    assert esperar(srv, pid, tid)["estado"] == "listo"
    antes = huella_de_gasto(srv, pid)
    if como == "status":
        sql_w(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    elif como == "snapshot":
        sql_w(srv, "UPDATE projects SET snapshot_json = ? WHERE id = ?", ('{"projectData": {"finalized": true}}', pid))
    else:
        sql_w(srv, "INSERT INTO documents (id, project_id, doc_type, code, title, version, rev, status, json_data, created_by, created_at, updated_at) "
                   "VALUES (?, ?, 'VSR', 'VSR-001', 'VSR', 1, 1, 'approved', '{}', 'seed', 1, 1)", (f"{pid}_VSR", pid))
    est = estado(srv, pid)
    assert {t: d["bloqueo"] for t, d in est.items()} == {"HLRA": "proyecto_cerrado", "URS": "proyecto_cerrado", "FRS": "proyecto_cerrado", "RA": "proyecto_cerrado",
                                                      "VP": None}      # apagado sin REDACTORES_HABILITADOS: no informa bloqueo
    assert est["URS"]["listo"] is False and est["URS"]["trabajo"]["id"] == tid        # lo ya propuesto sigue a la vista
    pedidos = (("GET", rg(pid, "URS", "precondiciones"), None), ("POST", rg(pid, "URS", "estimar"), {"modo": "agregar"}),
               ("POST", rg(pid, "URS", "trabajos"), {"modo": "agregar", "confirmo_maximo_usd": 1.0}),
               ("POST", rg(pid, "URS", f"trabajos/{tid}/reanudar"), {"confirmo_maximo_usd": 1.0}),
               ("GET", rg(pid, "HLRA", "precondiciones"), None))
    for metodo, r_, cuerpo in pedidos:
        r = pedir(srv, "adm_a", metodo, r_, **({} if cuerpo is None else {"json": cuerpo}))
        assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", (r_, r.status_code, r.text)
    assert huella_de_gasto(srv, pid) == antes


def test_documento_firmado_bloquea_solo_su_tipo_sin_gastar(srv):
    pid = proyecto_listo(srv)
    sql_w(srv, "UPDATE documents SET status = 'approved' WHERE project_id = ? AND doc_type = 'URS'", (pid,))
    antes = huella_de_gasto(srv, pid)
    est = estado(srv, pid)
    assert est["URS"]["bloqueo"] == "documento_firmado" and est["HLRA"]["bloqueo"] is None
    assert est["URS"]["documento"]["estado"] == "approved"
    for metodo, r_, cuerpo in (("GET", rg(pid, "URS", "precondiciones"), None), ("POST", rg(pid, "URS", "estimar"), {"modo": "agregar"}),
                               ("POST", rg(pid, "URS", "trabajos"), {"modo": "agregar", "confirmo_maximo_usd": 1.0})):
        r = pedir(srv, "adm_a", metodo, r_, **({} if cuerpo is None else {"json": cuerpo}))
        assert r.status_code == 409 and r.json()["reason"] == "documento_firmado", (r_, r.text)
    assert huella_de_gasto(srv, pid) == antes
    assert pedir(srv, "adm_a", "GET", rg(pid, "HLRA", "precondiciones")).status_code == 200          # el otro tipo sigue disponible


def test_reanudar_con_el_documento_firmado_no_gasta(srv_parcial):
    s = srv_parcial
    pid = proyecto_listo(s)
    tid = crear(s, pid).json()["trabajo"]["id"]
    assert esperar(s, pid, tid)["estado"] == "parcial"
    sql_w(s, "UPDATE documents SET status = 'approved' WHERE project_id = ? AND doc_type = 'URS'", (pid,))
    antes = huella_de_gasto(s, pid)
    r = pedir(s, "adm_a", "POST", ruta(pid, f"trabajos/{tid}/reanudar"), json={"confirmo_maximo_usd": 1.0})
    assert r.status_code == 409 and r.json()["reason"] == "documento_firmado"
    assert huella_de_gasto(s, pid) == antes and sql(s, "SELECT estado FROM redactor_trabajos WHERE id = ?", (tid,))[0]["estado"] == "parcial"


def test_un_trabajo_en_curso_no_se_guarda_si_el_documento_pasa_a_firmado(srv):
    pid = proyecto_listo(srv)
    tid = listo_y_aceptado(srv, pid)
    sql_w(srv, "UPDATE documents SET status = 'approved' WHERE project_id = ? AND doc_type = 'URS'", (pid,))
    rev = sql(srv, "SELECT rev FROM documents WHERE project_id = ? AND doc_type = 'URS'", (pid,))[0]["rev"]
    r = guardar_req(srv, pid, tid)
    assert r.status_code == 409 and r.json()["reason"] == "urs_aprobado", r.text
    assert sql(srv, "SELECT rev FROM documents WHERE project_id = ? AND doc_type = 'URS'", (pid,))[0]["rev"] == rev
    assert pedir(srv, "adm_a", "GET", ruta(pid, f"trabajos/{tid}/propuesta")).status_code == 200      # leerlo sigue siendo posible


# ------------------------------------------------------------------ no se pudo determinar: no se habilita
class _S:
    """Servidor falso: lo que el modulo le pide a server.py."""
    def __init__(self, lock="libre", status="in_progress", finalizado=False, falla=False):
        self.lock, self.status, self.finalizado, self.falla = lock, status, finalizado, falla

    def _estado_finalizado(self, db, pid):
        if self.falla:
            raise RuntimeError("x")
        return {"proyecto": self.finalizado}

    def _doc_resolve(self, db, pid, tipo, codigo):
        return None, None

    def _doc_lock_state(self, db, pid, tipo, row, fresh=True):
        return self.lock


class _Db:
    def __init__(self, status):
        self.status = status

    def execute(self, *a):
        class R:
            def fetchone(r):
                return None if self.status is None else {"status": self.status}
        return R()


def test_modulo_proyecto_abierto_y_documento_libre_habilitan():
    assert bq.de(_S(), _Db("in_progress"), "p", "URS") is None
    assert bq.de(_S(), _Db("approved"), "p", "URS") is None        # `approved` del proyecto no es cerrado


@pytest.mark.parametrize("estado_", ["closed", "archived", "finalized", "completed", " CLOSED "])
def test_modulo_estados_de_cierre(estado_):
    assert bq.de(_S(), _Db(estado_), "p", "URS") == "proyecto_cerrado"


def test_modulo_firmado_y_sin_dato_fallan_cerrado():
    assert bq.del_documento(_S(lock="aprobado"), _Db("in_progress"), "p", "URS") == "documento_firmado"
    assert bq.del_documento(_S(lock="sin_dato"), _Db("in_progress"), "p", "URS") == "firmas_sin_dato"
    assert bq.del_documento(_S(lock="raro"), _Db("in_progress"), "p", "URS") == "estado_sin_dato"
    assert bq.de(_S(lock="sin_dato"), _Db("in_progress"), "p", "URS") == "firmas_sin_dato"     # el VSR tampoco se pudo confirmar
    assert bq.de(_S(lock="aprobado"), _Db("in_progress"), "p", "URS") == "proyecto_cerrado"    # VSR sellado cierra el proyecto
    assert bq.de(_S(falla=True), _Db("in_progress"), "p", "URS") == "estado_sin_dato"
    assert bq.de(_S(), _Db(None), "p", "URS") == "estado_sin_dato"                             # el proyecto no se encuentra


def test_modulo_ningun_codigo_sin_status_ni_mensaje():
    assert set(bq.ESTADO_HTTP) == set(bq.MENSAJES)
    assert all(c < 600 for c in bq.ESTADO_HTTP.values())
    assert "asistencia" not in " ".join(bq.MENSAJES.values()).lower()


def test_guardar_en_proyecto_cerrado_409_sin_escribir_y_abierto_si_guarda(srv):
    pid = proyecto_listo(srv)
    tid = listo_y_aceptado(srv, pid)
    rev = sql(srv, "SELECT rev FROM documents WHERE project_id = ? AND doc_type = 'URS'", (pid,))[0]["rev"]
    sql_w(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    r = guardar_req(srv, pid, tid)
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", r.text
    assert sql(srv, "SELECT rev FROM documents WHERE project_id = ? AND doc_type = 'URS'", (pid,))[0]["rev"] == rev
    assert pedir(srv, "adm_a", "GET", ruta(pid, f"trabajos/{tid}")).json()["trabajo"]["guardado"] is False
    sql_w(srv, "UPDATE projects SET status = 'in_progress' WHERE id = ?", (pid,))        # control positivo
    assert guardar_req(srv, pid, tid).status_code == 200


def test_guardar_igual_y_corregir_no_saltan_el_cierre_y_el_pedido_valida_forma_y_tamano(srv):
    pid = proyecto_listo(srv)
    tid = listo_y_aceptado(srv, pid)
    rev = sql(srv, "SELECT rev FROM documents WHERE project_id = ? AND doc_type = 'URS'", (pid,))[0]["rev"]
    lista = [{"codigo": "total_frs", "donde": "1"}]
    sql_w(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    for extra in ({"autoverificacion_aceptada": lista}, {"corregir": lista}, {"autoverificacion_aceptada": lista, "corregir": lista}):
        r = guardar_req(srv, pid, tid, **extra)
        assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", r.text
    assert sql(srv, "SELECT rev FROM documents WHERE project_id = ? AND doc_type = 'URS'", (pid,))[0]["rev"] == rev
    sql_w(srv, "UPDATE projects SET status = 'in_progress' WHERE id = ?", (pid,))
    malos = ("todo", [["total_frs", "1"]], [{"codigo": "total_frs"}], [{"codigo": "Total Frs", "donde": "1"}],
             [{"codigo": "total_frs", "donde": "texto libre del documento"}], [{"codigo": "total_frs", "donde": "1", "extra": 1}],
             lista * 201)
    for campo in ("autoverificacion_aceptada", "corregir"):
        for malo in malos:
            r = guardar_req(srv, pid, tid, **{campo: malo})
            assert r.status_code == 400 and r.json()["campo"] == campo, (campo, malo, r.text)
    assert pedir(srv, "adm_a", "GET", ruta(pid, f"trabajos/{tid}")).json()["trabajo"]["guardado"] is False
    # un documento bien armado no tiene hallazgos: una lista aceptada que sobra no cambia nada y no deja rastro
    r = guardar_req(srv, pid, tid, autoverificacion_aceptada=lista)
    assert r.status_code == 200 and "autoverificacion_aceptada" not in r.json(), r.text
