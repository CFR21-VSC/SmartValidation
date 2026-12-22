"""Cuantos items de documentos guardados citan los pasos de un tramo (E1b / B7). Base en memoria, datos inventados."""
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentes import mapeador_citas as mc


def db_con(*docs):
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("CREATE TABLE documents (project_id TEXT, doc_type TEXT, json_data TEXT)")
    for pid, tipo, js in docs:
        db.execute("INSERT INTO documents VALUES (?, ?, ?)", (pid, tipo, js if isinstance(js, str) else json.dumps(js)))
    return db


def urs(*filas):
    return {"document": {"code": "URS-001", "version": "1"}, "secciones": [{"tipo": "tabla", "filas": [
        [i, f, "Texto del requisito", "M", "Alta"] for i, f in filas]}]}


def test_cita_sin_proceso_es_PR1_y_con_proceso_se_respeta():
    doc = urs(("URS-001", "Mapa P7"), ("URS-002", "Mapa PR1 P7"), ("URS-003", "Mapa PR2 P7"), ("URS-004", "Mapa P7 | MAN §4.2"),
              ("URS-005", "Mapa P70"), ("URS-006", "MAN §1.1"))
    db = db_con(("p1", "URS", doc))
    r1 = mc.citas_de_pasos(db, "p1", "PR1", ["P7"])
    assert r1["por_paso"] == {"P7": ["URS-001", "URS-002", "URS-004"]} and r1["items"] == 3
    r2 = mc.citas_de_pasos(db, "p1", "PR2", ["P7"])
    assert r2["por_paso"] == {"P7": ["URS-003"]} and r2["items"] == 1
    assert mc.citas_de_pasos(db, "p1", "PR1", ["P70"])["por_paso"] == {"P70": ["URS-005"]}


def test_un_item_con_dos_pasos_cuenta_una_vez_y_aparece_en_ambos():
    db = db_con(("p1", "URS", urs(("URS-001", "Mapa P3 | Mapa P4"), ("URS-002", "Mapa P4"))))
    r = mc.citas_de_pasos(db, "p1", "PR1", ["P3", "P4"])
    assert r["por_paso"] == {"P3": ["URS-001"], "P4": ["URS-001", "URS-002"]} and r["items"] == 2


def test_documento_ilegible_se_informa_no_se_calla():
    db = db_con(("p1", "URS", "esto no es json {"))
    r = mc.citas_de_pasos(db, "p1", "PR1", ["P1"])
    assert r["items"] == 0 and r["sin_lectura"] == ["URS"]
    db2 = db_con(("p1", "URS", {"algo": "raro"}))
    assert mc.citas_de_pasos(db2, "p1", "PR1", ["P1"])["sin_lectura"] == ["URS"]


def test_sin_documentos_devuelve_ceros():
    r = mc.citas_de_pasos(db_con(), "p1", "PR1", ["P1", "P2"])
    assert r == {"por_paso": {"P1": [], "P2": []}, "items": 0, "documentos": [], "sin_lectura": []}


def test_ids_de_item_invalidos_se_descartan():
    db = db_con(("p1", "URS", urs(("URS-001", "Mapa P1"), ("URS-9", "Mapa P1"), ("X<img>", "Mapa P1"))))
    assert mc.citas_de_pasos(db, "p1", "PR1", ["P1"])["por_paso"] == {"P1": ["URS-001"]}


def test_no_consulta_otro_proyecto():
    db = db_con(("otro", "URS", urs(("URS-001", "Mapa P1"))))
    assert mc.citas_de_pasos(db, "p1", "PR1", ["P1"])["items"] == 0


def test_firmado_se_informa_y_none_si_no_se_pudo_saber():
    db = db_con(("p1", "URS", urs(("URS-001", "Mapa P1"))))
    assert mc.citas_de_pasos(db, "p1", "PR1", ["P1"], firmado=lambda t: True)["documentos"] == [{"tipo": "URS", "firmado": True}]
    assert mc.citas_de_pasos(db, "p1", "PR1", ["P1"], firmado=lambda t: None)["documentos"] == [{"tipo": "URS", "firmado": None}]
    assert mc.citas_de_pasos(db, "p1", "PR1", ["P2"], firmado=lambda t: True)["documentos"] == []     # no cita: no aparece


def test_citas_de_pasos_cuenta_calificada_y_sin_prefijo_en_pr1():
    db = db_con(("p1", "URS", urs(("URS-001", "Mapa P3"), ("URS-002", "Mapa PR1 P3"), ("URS-003", "Mapa PR2 P3 | Mapa P3"))))
    assert mc.citas_de_pasos(db, "p1", "PR1", ["P3"])["por_paso"] == {"P3": ["URS-001", "URS-002", "URS-003"]}
    assert mc.citas_de_pasos(db, "p1", "PR2", ["P3"])["por_paso"] == {"P3": ["URS-003"]}
