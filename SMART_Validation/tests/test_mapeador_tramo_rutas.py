"""Rutas del tramo de Mapi (E1b / B9): vista previa, quitar y deshacer. Servidor real (proceso aparte), base descartable, proveedor
SIMULADO que NUNCA se consume. Datos inventados."""
import json
import sys
import time
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentes import mapeador_modelo as mm
from _permisos_helper import dar_acceso, sembrar_usuario
from test_lector_rutas import pedir, sql
from test_mapeador_rutas import BASE, RESP, _fix, _huella, auditoria, estado, nuevo, post, srv, srv_avanzada_off  # noqa: F401
from test_mapeador_procesos_rutas import getp, postp, rp, sembrar_procesos, sembrar_rev, tipos_rev, w, _clase
from test_mapeador_tramo import linea, mapa_ramas, mk

CAN = "CANARIO-TRAMO-7741"


def js(m):
    return json.dumps(m, sort_keys=True)


def armar(s, mapa, rev=1, tipo="edicion"):
    pid = nuevo(s)
    sembrar_procesos(s, pid, ("PR1", "activo"))
    sembrar_rev(s, pid, rev, "PR1", tipo, js(mapa))
    return pid


def tramo(s, pid, accion, cuerpo, codigo="PR1", usuario="adm_a"):
    return pedir(s, usuario, "POST", rp(pid, codigo, "/tramo/" + accion), json=cuerpo)


def cuerpo_q(desde, hasta, enganches, rev=1, **kw):
    return {"rev": rev, "desde": desde, "hasta": hasta, "incluye_extremos": True,
            "enganches": [{"desde": d, "etiqueta": e, "hacia": h} for d, e, h in enganches], **kw}


def sembrar_urs(s, pid, filas, firmado=False):
    doc = {"document": {"code": "URS-001", "version": "1"}, "secciones": [{"tipo": "tabla", "filas": [
        [i, f, "Texto", "M", "Alta"] for i, f in filas]}]}
    ahora = time.time()
    w(s, "DELETE FROM documents WHERE project_id = ? AND doc_type = 'URS'", (pid,))
    w(s, "INSERT INTO documents (id, project_id, doc_type, code, title, version, rev, status, created_by, created_at, updated_at, json_data) "
         "VALUES (?, ?, 'URS', 'URS-001', 'URS', 1, 1, ?, 'seed', ?, ?, ?)", (f"{pid}_URS", pid, "approved" if firmado else "draft", ahora, ahora, json.dumps(doc)))


def test_vista_previa_no_escribe_y_trae_impacto(srv):
    pid = armar(srv, linea(15))
    sembrar_urs(srv, pid, [("URS-004", "Mapa P12"), ("URS-005", "Mapa PR2 P12"), ("URS-006", "MAN §1")])
    antes = _huella(srv, pid)
    r = tramo(srv, pid, "vista_previa", cuerpo_q("P11", "P13", []))
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["tramo"]["pasos"] == ["P11", "P12", "P13"] and j["impacto"]["por_paso"]["P12"] == ["URS-004"] and j["impacto"]["items"] == 1
    assert j["enganches"]["unico"] is True and j["requiere"]["inicio"] is False and j["reabre_mapa"] is False
    assert j["impacto"]["documentos"] == [{"tipo": "URS", "firmado": False}]
    assert _huella(srv, pid) == antes                                    # no escribio nada, ni turnos ni llamadas
    assert tipos_rev(srv, pid) == ["edicion"]


def test_vista_previa_con_documento_firmado_lo_informa(srv):
    pid = armar(srv, linea(8))
    sembrar_urs(srv, pid, [("URS-001", "Mapa P3")], firmado=True)
    j = tramo(srv, pid, "vista_previa", cuerpo_q("P3", "P4", [])).json()
    assert j["impacto"]["items"] == 1 and j["impacto"]["documentos"][0]["tipo"] == "URS"       # firmado: True o None (Omega), nunca se calla


def test_quitar_un_tramo_linea_completa(srv):
    pid = armar(srv, linea(8))
    antes = _huella(srv, pid)
    r = tramo(srv, pid, "quitar", cuerpo_q("P3", "P5", [("P2", None, "P6")]))
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["retirados"] == ["P3", "P4", "P5"] and j["rev"] == 2 and j["reabierto"] is False
    assert [p["id"] for p in j["mapa"]["pasos"]] == ["P1", "P2", "P6", "P7", "P8"]
    assert [x["id"] for x in j["mapa"]["retirados"]] == ["P3", "P4", "P5"] and j["huecos"] == mm.huecos(j["mapa"])
    assert tipos_rev(srv, pid) == ["edicion", "tramo"]
    d = _huella(srv, pid)
    assert d[1] == antes[1] and d[2] == antes[2]                         # cero turnos, cero llamadas
    acc = [a for a in auditoria(srv, pid) if a["action"] == "mapeador_tramo"]
    assert len(acc) == 1 and "P3–P5 (3 pasos)" in acc[0]["detail"]


def test_tramo_en_mapa_cerrado_reabre_y_sigue_confirmado_lo_no_tocado(srv):
    m = linea(6)
    m["estado"] = "cerrado"
    pid = armar(srv, m, tipo="cierre")
    j = tramo(srv, pid, "vista_previa", cuerpo_q("P3", "P4", [])).json()
    assert j["reabre_mapa"] is True
    r = tramo(srv, pid, "quitar", cuerpo_q("P3", "P4", [("P2", None, "P5")]))
    assert r.status_code == 200 and r.json()["reabierto"] is True and r.json()["mapa"]["estado"] == "abierto"
    assert tipos_rev(srv, pid) == ["cierre", "reapertura", "tramo"]
    assert {p["id"]: p["estado"] for p in r.json()["mapa"]["pasos"]} == {f"P{i}": "confirmado" for i in (1, 2, 5, 6)}


def test_no_se_puede_cerrar_tras_partir_el_mapa(srv):
    m = mk(6, [("P1", "P2"), ("P2", "P4"), ("P4", "P5"), ("P5", "P6")], fines=("P6",))
    pid = armar(srv, m)
    r = tramo(srv, pid, "quitar", cuerpo_q("P2", "P2", [("P1", None, None)]))
    assert r.status_code == 200 and any(h["bloqueante"] for h in r.json()["huecos"])
    c = post(srv, pid, "cerrar", {"rev": r.json()["rev"]})
    assert c.status_code == 422 and c.json()["reason"] == "huecos_bloqueantes"


def test_dos_tramos_solapados_el_segundo_es_conflicto_rev(srv):
    pid = armar(srv, linea(10))
    assert tramo(srv, pid, "quitar", cuerpo_q("P3", "P5", [("P2", None, "P6")])).status_code == 200
    r = tramo(srv, pid, "quitar", cuerpo_q("P4", "P6", [("P2", None, "P7")]))          # mismo rev=1 que el primero
    assert r.status_code == 409 and r.json()["reason"] == "conflicto_rev" and tipos_rev(srv, pid) == ["edicion", "tramo"]


def test_tramo_sobre_pasos_ya_retirados_es_422(srv):
    pid = armar(srv, linea(10))
    assert tramo(srv, pid, "quitar", cuerpo_q("P3", "P5", [("P2", None, "P6")])).status_code == 200
    r = tramo(srv, pid, "quitar", cuerpo_q("P4", "P6", [("P2", None, "P7")], rev=2))
    assert r.status_code == 422 and r.json()["reason"] == "paso_inexistente" and tipos_rev(srv, pid) == ["edicion", "tramo"]


def test_enganche_faltante_e_invalido_son_422(srv):
    pid = armar(srv, mapa_ramas())
    assert tramo(srv, pid, "quitar", cuerpo_q("P3", "P5", [("P2", None, "P6")])).json()["reason"] == "enganche_faltante"
    assert tramo(srv, pid, "quitar", cuerpo_q("P3", "P5", [("P2", None, "P1"), ("P8", None, "P6")])).json()["reason"] == "enganche_invalido"
    assert tipos_rev(srv, pid) == ["edicion"]


def test_cuerpo_mal_formado_es_400(srv):
    pid = armar(srv, linea(6))
    for malo in ({"rev": 1}, {**cuerpo_q("P1", "P2", []), "extra": 1}, {**cuerpo_q("p1", "P2", [])}, {**cuerpo_q("P1", "P2", []), "incluye_extremos": "si"},
                 {**cuerpo_q("P1", "P2", []), "enganches": [{"desde": "P1"}]}, {**cuerpo_q("P1", "P2", []), "enganches": [{"desde": "P1", "etiqueta": None, "hacia": "x"}]},
                 {**cuerpo_q("P1", "P2", []), "nuevo_inicio": 5}, {"rev": "1", "desde": "P1", "hasta": "P2"}):
        assert tramo(srv, pid, "vista_previa", malo).status_code == 400, malo
    assert tipos_rev(srv, pid) == ["edicion"]


def test_deshacer_tramo_devuelve_el_mapa_y_nunca_reusa_ids(srv):
    pid = armar(srv, linea(8))
    q = tramo(srv, pid, "quitar", cuerpo_q("P3", "P5", [("P2", None, "P6")]))
    d = postp(srv, pid, "PR1", "deshacer_tramo", {"rev": q.json()["rev"]})
    assert d.status_code == 200, d.text
    m = d.json()["mapa"]
    assert [p["id"] for p in m["pasos"]] == [f"P{i}" for i in range(1, 9)] and not m.get("retirados")
    assert tipos_rev(srv, pid)[-1] == "restauracion"
    a = post(srv, pid, "editar", {"rev": d.json()["rev"], "operaciones": [{"op": "agregar_paso", "valor": "nuevo"}]})
    assert a.json()["mapa"]["pasos"][-1]["id"] == "P9"                   # el contador no bajo


def test_deshacer_tramo_con_edicion_posterior_es_409_tramo_obsoleto(srv):
    pid = armar(srv, linea(8))
    q = tramo(srv, pid, "quitar", cuerpo_q("P3", "P5", [("P2", None, "P6")]))
    e = post(srv, pid, "editar", {"rev": q.json()["rev"], "operaciones": [{"op": "modificar_paso", "paso": "P1", "campo": "quien", "valor": "Planta"}]})
    r = postp(srv, pid, "PR1", "deshacer_tramo", {"rev": e.json()["rev"]})
    assert r.status_code == 409 and r.json()["reason"] == "tramo_obsoleto"
    assert tipos_rev(srv, pid) == ["edicion", "tramo", "edicion"]


def test_tramo_con_turno_en_curso_es_409_y_no_escribe(srv):
    pid = armar(srv, linea(8))
    w(srv, "INSERT INTO mapeador_turnos (id, project_id, clave, estado, reserva_usd, creado_por, creado_en, proceso) "
           "VALUES (?, ?, ?, 'en_curso', 0.1, 'adm_a', ?, 'PR1')", (uuid.uuid4().hex, pid, uuid.uuid4().hex, time.time()))
    for accion in ("vista_previa", "quitar"):
        r = tramo(srv, pid, accion, cuerpo_q("P3", "P5", [("P2", None, "P6")]))
        assert r.status_code == 409 and r.json()["reason"] == "turno_en_curso"
    assert tipos_rev(srv, pid) == ["edicion"]
    # un turno de OTRO proceso no frena
    w(srv, "UPDATE mapeador_turnos SET proceso = 'PR2'")
    assert tramo(srv, pid, "vista_previa", cuerpo_q("P3", "P5", [])).status_code == 200


def test_proyecto_cerrado_bloquea_vista_previa_quitar_y_deshacer(srv):
    pid = armar(srv, linea(8))
    w(srv, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    for r in (tramo(srv, pid, "vista_previa", cuerpo_q("P3", "P5", [])), tramo(srv, pid, "quitar", cuerpo_q("P3", "P5", [("P2", None, "P6")])),
              postp(srv, pid, "PR1", "deshacer_tramo", {"rev": 1})):
        assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado"
    assert tipos_rev(srv, pid) == ["edicion"]


def test_proceso_archivado_y_fuera_de_alcance_son_solo_lectura(srv):
    pid = nuevo(srv)
    sembrar_procesos(srv, pid, ("PR1", "activo"), ("PR2", "archivado"), ("PR3", "fuera_alcance"))
    for cod in ("PR2", "PR3"):
        sembrar_rev(srv, pid, 1 if cod == "PR2" else 2, cod, "edicion", js(linea(6)))
        r = tramo(srv, pid, "quitar", cuerpo_q("P3", "P4", [("P2", None, "P5")], rev=1 if cod == "PR2" else 2), codigo=cod)
        assert r.status_code == 409 and r.json()["reason"] in ("proceso_archivado", "proceso_fuera_alcance"), cod


def test_la_ruta_vieja_no_ofrece_tramo(srv):
    pid = armar(srv, linea(6))
    for accion in ("tramo_vista_previa", "tramo_quitar", "deshacer_tramo"):
        r = post(srv, pid, accion, cuerpo_q("P3", "P4", []))
        assert r.status_code == 404, accion
    assert tipos_rev(srv, pid) == ["edicion"]


def test_interruptor_apagado_404(srv_avanzada_off):
    pid = armar(srv_avanzada_off, linea(6))
    assert tramo(srv_avanzada_off, pid, "vista_previa", cuerpo_q("P3", "P4", [])).status_code == 404
    assert tramo(srv_avanzada_off, pid, "quitar", cuerpo_q("P3", "P4", [("P2", None, "P5")])).status_code == 404
    assert postp(srv_avanzada_off, pid, "PR1", "deshacer_tramo", {"rev": 1}).status_code == 404
    assert tipos_rev(srv_avanzada_off, pid) == ["edicion"]


def test_permisos_de_las_subrutas_del_tramo(srv):
    for u, rol in (("cli_a", "client"), ("ana_b", "analyst")):
        sembrar_usuario(srv.db_path, u, rol)
    pid = armar(srv, linea(6))
    dar_acceso(srv.db_path, "cli_a", pid)
    casos = [("adm_a", "OK"), ("ana_a", "403"), ("aud_a", "403"), ("cli_a", "401"), (None, "401"), ("adm_b", "404"), ("ana_b", "403")]
    cuerpos = {"tramo/vista_previa": cuerpo_q("P3", "P4", []), "tramo/quitar": cuerpo_q("P3", "P4", [("P2", None, "P5")], rev=9),
               "deshacer_tramo": {"rev": 9}}
    for u, esperado in casos:
        for ruta, c in cuerpos.items():
            r = pedir(srv, u, "POST", rp(pid, "PR1", "/" + ruta), json=c)
            assert _clase(r) == esperado, (u, ruta, r.status_code, r.text[:100])
    consentimiento = [f["n"] for f in sql(srv, "SELECT COUNT(*) AS n FROM agent_runs WHERE project_id = ?", (pid,))]
    assert consentimiento == [0]                                          # ninguna de estas rutas pide consentimiento ni llama al modelo


def test_auditoria_sin_texto_libre(srv):
    m = linea(8)
    mm.buscar(m, "P4")["proceso"]["v"] = f"Paso con {CAN}"
    pid = armar(srv, m)
    assert tramo(srv, pid, "quitar", cuerpo_q("P3", "P5", [("P2", None, "P6")])).status_code == 200
    assert CAN not in json.dumps(auditoria(srv, pid))
    filas = sql(srv, "SELECT mapa_json FROM mapeador_revisiones WHERE project_id = ? AND tipo = 'tramo'", (pid,))
    retirados = json.loads(filas[0]["mapa_json"])["retirados"]
    assert CAN not in json.dumps(retirados) and len(retirados) == 3


def test_estado_informa_el_tipo_de_la_ultima_revision(srv):
    pid = armar(srv, linea(8))
    assert getp(srv, pid, "PR1", "/estado").json()["ultima_revision_tipo"] == "edicion"
    q = tramo(srv, pid, "quitar", cuerpo_q("P3", "P5", [("P2", None, "P6")]))
    assert getp(srv, pid, "PR1", "/estado").json()["ultima_revision_tipo"] == "tramo"
    post(srv, pid, "editar", {"rev": q.json()["rev"], "operaciones": [{"op": "modificar_paso", "paso": "P1", "campo": "quien", "valor": "Planta"}]})
    assert getp(srv, pid, "PR1", "/estado").json()["ultima_revision_tipo"] == "edicion"
    vacio = nuevo(srv)
    assert getp(srv, vacio, "PR1", "/estado").json().get("ultima_revision_tipo") is None
