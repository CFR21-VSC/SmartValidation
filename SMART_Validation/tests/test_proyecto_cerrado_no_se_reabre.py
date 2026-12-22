"""Lo cerrado no se reabre ni se edita: un proyecto finalizado no vuelve a abierto por el snapshot completo, el canal por
diferencias ni el estado, y sus datos de proyecto no cambian; la correccion va por adenda. Cerrar sigue funcionando.
server.py real en proceso aparte, base descartable."""
import json
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_documents_api import _con, _audit, _sql, proyecto, srv  # noqa: F401,E402
from test_snapshot_documents import guardar, pid_nuevo  # noqa: E402


def _fila(s, pid):
    c = _con(s)
    try:
        r = c.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
        return dict(r) if r else None
    finally:
        c.close()

CERRADO = {"projectData": {"finalized": True, "conclusion": "ok"}}


def _rev(s, pid):
    return requests.get(f"{s.base}/api/projects/{pid}/rev", timeout=10).json()["rev"]


def _delta(s, pid, changes):
    return requests.post(f"{s.base}/api/projects/{pid}/snapshot/delta", timeout=15,
                         json={"baseRev": _rev(s, pid), "changes": changes})


def _snap(s, pid):
    f = requests.get(f"{s.base}/api/projects/{pid}/snapshot", timeout=10).json()
    return f.get("snapshot") or f


def _guardado(s, pid):
    return _fila(s, pid)["snapshot_json"]


def _cerrado(s):
    pid = pid_nuevo()
    assert guardar(s, pid).status_code == 200
    assert guardar(s, pid, extra=CERRADO).status_code == 200            # abierto -> cerrado funciona
    return pid


def _eventos(s, pid):
    return _audit(s, pid, "snapshot_cierre_rechazado")


def test_snapshot_completo_no_reabre_un_proyecto_cerrado(srv):
    pid = _cerrado(srv)
    antes = _guardado(srv, pid)
    r = guardar(srv, pid, extra={"projectData": {"finalized": False}})
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado" and r.json()["ok"] is False, r.text
    assert _guardado(srv, pid) == antes
    ev = _eventos(srv, pid)
    assert len(ev) == 1 and "conclusion" not in json.dumps(ev, default=str)


def test_delta_no_reabre_ni_cambia_datos_de_un_proyecto_cerrado(srv):
    pid = _cerrado(srv)
    antes = _guardado(srv, pid)
    for meta in ({"projectData": {"finalized": False}}, {"systemInfo": {"systemName": "Otro"}},
                 {"exportConfig": {"x": 1}}, {"projectData": {"finalized": True, "conclusion": "cambiada"}}):
        r = _delta(srv, pid, {"meta": meta})
        assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", (meta, r.text)
    assert _guardado(srv, pid) == antes
    assert len(_eventos(srv, pid)) == 4


def test_cerrado_por_estado_tampoco_cambia_datos_de_proyecto(srv):
    pid = pid_nuevo()
    assert guardar(srv, pid).status_code == 200
    _sql(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    r = guardar(srv, pid, extra={"systemInfo": {"systemName": "Otro"}})
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", r.text
    r = _delta(srv, pid, {"meta": {"systemInfo": {"systemName": "Otro"}}})
    assert r.status_code == 409


def test_lo_que_no_cambia_el_cierre_sigue_pasando(srv):
    pid = _cerrado(srv)
    assert guardar(srv, pid, extra=CERRADO).status_code == 200                     # mismo snapshot: sin error
    assert _delta(srv, pid, {"meta": {"projectData": {"finalized": True, "conclusion": "ok"}}}).status_code == 200
    assert _delta(srv, pid, {"tests": {"upsert": [], "remove": []}}).status_code == 200
    assert _eventos(srv, pid) == []


def test_proyecto_abierto_edita_sus_datos_y_cierra_por_delta(srv):
    pid = pid_nuevo()
    assert guardar(srv, pid).status_code == 200
    assert _delta(srv, pid, {"meta": {"systemInfo": {"systemName": "Nuevo"}}}).status_code == 200
    assert guardar(srv, pid, extra={"systemInfo": {"systemName": "Otro mas"}}).status_code == 200
    assert _delta(srv, pid, {"meta": {"projectData": {"finalized": True}}}).status_code == 200
    assert _delta(srv, pid, {"meta": {"projectData": {"finalized": False}}}).status_code == 409


def test_reabrir_una_prueba_de_proyecto_abierto_sigue_siendo_trabajo_en_curso(srv):
    pid = pid_nuevo()
    assert guardar(srv, pid, extra={"tests": [{"id": "t1", "finalized": True}]}).status_code == 200
    assert _delta(srv, pid, {"tests": {"upsert": [{"id": "t1", "finalized": False}], "remove": []}}).status_code == 200
    assert _eventos(srv, pid) == []


def test_una_prueba_finalizada_de_proyecto_cerrado_no_se_reabre(srv):
    pid = pid_nuevo()
    assert guardar(srv, pid, extra={"tests": [{"id": "t1", "finalized": True}]}).status_code == 200
    _sql(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    r = _delta(srv, pid, {"tests": {"upsert": [{"id": "t1", "finalized": False}], "remove": []}})
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", r.text


# ---- entidades y ejecutor de un proyecto cerrado: ni cambian, ni se quitan, ni se agregan (guardado completo y por diferencias)
BASE_CERRADA = {"projectData": {"finalized": True, "conclusion": "ok"}, "executor": {"name": "Ana"},
                "tests": [{"id": "t1", "finalized": True, "name": "Uno"}, {"id": "t2", "finalized": True, "name": "Dos"}],
                "groups": [{"id": "g1", "finalized": True}], "protocols": [{"id": "p1", "finalized": True}]}


def _cerrado_con_entidades(s):
    pid = pid_nuevo()
    assert guardar(s, pid, extra=BASE_CERRADA).status_code == 200
    return pid


def _variante(**cambios):
    import copy
    d = copy.deepcopy(BASE_CERRADA)
    d.update(cambios)
    return d


def test_guardado_completo_de_proyecto_cerrado_no_cambia_quita_ni_agrega_entidades_ni_executor(srv):
    pid = _cerrado_con_entidades(srv)
    antes = _guardado(srv, pid)
    variantes = {
        "cambia una prueba": _variante(tests=[{"id": "t1", "finalized": True, "name": "Cambiada"}, BASE_CERRADA["tests"][1]]),
        "quita una prueba": _variante(tests=[BASE_CERRADA["tests"][0]]),
        "agrega una prueba": _variante(tests=BASE_CERRADA["tests"] + [{"id": "t3", "finalized": True}]),
        "quita la carpeta": _variante(groups=[]),
        "agrega un protocolo": _variante(protocols=BASE_CERRADA["protocols"] + [{"id": "p2", "finalized": True}]),
        "cambia el ejecutor": _variante(executor={"name": "Otra"}),
    }
    for nombre, extra in variantes.items():
        r = guardar(srv, pid, extra=extra)
        assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", (nombre, r.text)
    assert _guardado(srv, pid) == antes
    assert len(_eventos(srv, pid)) == len(variantes)


def test_guardado_completo_identico_o_solo_reordenado_de_proyecto_cerrado_sigue_andando(srv):
    pid = _cerrado_con_entidades(srv)
    assert guardar(srv, pid, extra=BASE_CERRADA).status_code == 200
    assert guardar(srv, pid, extra=_variante(tests=list(reversed(BASE_CERRADA["tests"])))).status_code == 200
    assert _eventos(srv, pid) == []


def test_delta_de_proyecto_cerrado_no_da_alta_ni_baja_ni_cambia_entidades_ni_executor(srv):
    pid = _cerrado_con_entidades(srv)
    antes = _guardado(srv, pid)
    for cambios in ({"tests": {"upsert": [{"id": "t9", "finalized": True}], "remove": []}},
                    {"groups": {"upsert": [{"id": "g9", "finalized": False}], "remove": []}},
                    {"meta": {"executor": {"name": "Otra"}}}):
        r = _delta(srv, pid, cambios)
        assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", (cambios, r.text)
    assert _guardado(srv, pid) == antes
    for cambios in ({"tests": {"upsert": [], "remove": ["t1"]}},                  # lo finalizado ya era inmutable: conflicto, sin cambio
                    {"protocols": {"upsert": [{"id": "p1", "finalized": True, "x": 1}], "remove": []}}):
        r = _delta(srv, pid, cambios)
        assert r.status_code == 200 and r.json()["conflicts"] and _guardado(srv, pid) == antes


def test_delta_de_proyecto_cerrado_por_estado_no_borra_una_prueba_abierta(srv):
    pid = pid_nuevo()
    assert guardar(srv, pid, extra={"tests": [{"id": "t1", "name": "Uno"}]}).status_code == 200
    _sql(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    antes = _guardado(srv, pid)
    r = _delta(srv, pid, {"tests": {"upsert": [], "remove": ["t1"]}})
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", r.text
    assert _guardado(srv, pid) == antes


def test_proyecto_abierto_sigue_cambiando_entidades_y_cerrando_con_ellas(srv):
    pid = pid_nuevo()
    assert guardar(srv, pid, extra={"tests": [{"id": "t1", "name": "Uno"}]}).status_code == 200
    assert guardar(srv, pid, extra={"tests": [{"id": "t1", "name": "Uno bis"}, {"id": "t2"}]}).status_code == 200
    assert _delta(srv, pid, {"tests": {"upsert": [{"id": "t3"}], "remove": ["t2"]}}).status_code == 200
    assert guardar(srv, pid, extra={"tests": [{"id": "t1", "finalized": True}], "projectData": {"finalized": True}}).status_code == 200


def test_ids_repetidos_en_un_guardado_de_proyecto_cerrado_cuentan_como_cambio(srv):
    """Con dos entidades del mismo id no gana «la ultima» en la comparacion: la pantalla usa la primera, asi que se guardaria otra cosa."""
    pid = _cerrado_con_entidades(srv)
    antes = _guardado(srv, pid)
    alterada = {"id": "t1", "finalized": True, "name": "ALTERADA"}
    for tests in ([alterada, BASE_CERRADA["tests"][0], BASE_CERRADA["tests"][1]],
                  [BASE_CERRADA["tests"][0], BASE_CERRADA["tests"][1], alterada],
                  BASE_CERRADA["tests"] + [BASE_CERRADA["tests"][0]]):
        r = guardar(srv, pid, extra=_variante(tests=tests))
        assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", (tests, r.text)
    assert _guardado(srv, pid) == antes
    assert guardar(srv, pid, extra=BASE_CERRADA).status_code == 200            # el guardado identico sigue andando


def _stored(s, pid):
    return json.loads(_guardado(s, pid))


def test_plegar_una_carpeta_o_protocolo_no_es_un_cambio_de_un_proyecto_cerrado_y_no_se_persiste(srv):
    """`collapsed` es estado de pantalla, no dato GxP: no dispara el rechazo, y en un proyecto cerrado queda el valor guardado."""
    pid = _cerrado_con_entidades(srv)
    antes = _stored(srv, pid)
    plegado = _variante(groups=[{"id": "g1", "finalized": True, "collapsed": True}],
                        protocols=[{"id": "p1", "finalized": True, "collapsed": True}])
    r = guardar(srv, pid, extra=plegado)
    assert r.status_code == 200, r.text
    des = _stored(srv, pid)
    assert "collapsed" not in des["groups"][0] and "collapsed" not in des["protocols"][0], des
    assert [g.get("name") for g in des["groups"]] == [g.get("name") for g in antes["groups"]]
    assert _eventos(srv, pid) == []
    # por diferencias tambien
    r = _delta(srv, pid, {"groups": {"upsert": [{"id": "g1", "finalized": True, "collapsed": True}], "remove": []}})
    assert r.status_code == 200, r.text
    assert "collapsed" not in _stored(srv, pid)["groups"][0]
    # y lo que si es contenido sigue rechazado aunque venga con collapsed
    r = guardar(srv, pid, extra=_variante(groups=[{"id": "g1", "finalized": True, "collapsed": True, "name": "otro"}]))
    assert r.status_code == 409, r.text


def test_en_un_proyecto_abierto_collapsed_si_se_guarda(srv):
    pid = pid_nuevo()
    assert guardar(srv, pid, extra={"groups": [{"id": "g1", "name": "G"}]}).status_code == 200
    assert guardar(srv, pid, extra={"groups": [{"id": "g1", "name": "G", "collapsed": True}]}).status_code == 200
    assert _stored(srv, pid)["groups"][0]["collapsed"] is True


def test_guardado_completo_de_proyecto_cerrado_conserva_las_claves_no_comparadas_que_ya_tenia(srv):
    """Una clave de primer nivel que no se compara no se persiste ni se pisa en un proyecto cerrado (no entran claves extra)."""
    pid = _cerrado_con_entidades(srv)
    antes = _stored(srv, pid)
    r = guardar(srv, pid, extra=_variante(clave_nueva={"x": 1}, otra="y"))
    assert r.status_code == 200, r.text
    des = _stored(srv, pid)
    assert "clave_nueva" not in des and "otra" not in des, des
    assert set(des) == set(antes), (set(des), set(antes))
    # un proyecto abierto si las guarda
    pid2 = pid_nuevo()
    assert guardar(srv, pid2, extra={"clave_nueva": {"x": 1}}).status_code == 200
    assert _stored(srv, pid2)["clave_nueva"] == {"x": 1}
