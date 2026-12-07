"""Marca blanca del proyecto (sin ningun logo en los PDF; solo un nombre en texto), que manda el gestor por el puente.

Campos opcionales del bloque `project`: marca_blanca (booleano exacto) y marca_blanca_nombre (texto de 0 a 80 caracteres sin
caracteres de control). Tolerante: un valor invalido se DESCARTA sin hacer fallar el envio; ausente no toca lo guardado.
Se devuelve en la identidad del proyecto (`proyecto` de signature-book y book-package) y dentro de cada documento que arma el render
(signed-render, book-package) como data._marcaBlanca / _marcaBlancaNombre. Sin marca blanca todo queda exactamente igual.
"""
import json

import pytest

from tests.test_signing_integrity import SAMPLE_JSON, _seal_solo, drp_with_pin  # noqa: F401  (fixture)

KEY = {"X-Bridge-Key": "test-bridge-key"}
BASE = {"code": "ABC-SIS-001", "name": "Proyecto Demo", "system_name": "Sistema Demo"}


def _push(client, project=None, project_id="proj-1"):
    body = {"json_data": SAMPLE_JSON}
    if project is not None:
        body["project"] = project
    return client.put(f"/bridge/projects/{project_id}/documents/HLRA", json=body, headers=KEY)


def _mb(project_id="proj-1"):
    from app.db import get_db
    r = get_db().execute("SELECT marca_blanca, marca_blanca_nombre FROM rf_projects WHERE id=?", (project_id,)).fetchone()
    return None if r is None else (r["marca_blanca"], r["marca_blanca_nombre"])


def test_push_valido_se_guarda_y_se_actualiza(client):
    assert _push(client, {**BASE, "marca_blanca": True, "marca_blanca_nombre": "Laboratorio de Muestra"}).status_code == 200
    assert _mb() == (1, "Laboratorio de Muestra")
    assert _push(client, {"marca_blanca": False}).status_code == 200            # solo la bandera: el nombre no se toca
    assert _mb() == (0, "Laboratorio de Muestra")
    assert _push(client, {"marca_blanca_nombre": ""}).status_code == 200        # nombre vacio: se borra
    assert _mb() == (0, None)
    assert _push(client, {"marca_blanca": True, "marca_blanca_nombre": " con bordes "}).status_code == 200
    assert _mb() == (1, "con bordes")                                            # Firmas recorta (es tolerante); el gestor ya rechaza


def test_push_sin_los_campos_no_toca_lo_guardado(client):
    assert _push(client, {**BASE, "marca_blanca": True, "marca_blanca_nombre": "Marca"}).status_code == 200
    assert _push(client, BASE).status_code == 200                                # cliente viejo: el bloque no los trae
    assert _push(client).status_code == 200                                      # y sin bloque `project`
    assert _mb() == (1, "Marca")


@pytest.mark.parametrize("malo", [
    {"marca_blanca": "true"}, {"marca_blanca": 1}, {"marca_blanca": 0}, {"marca_blanca": [True]}, {"marca_blanca": {"a": 1}},
    {"marca_blanca_nombre": "x" * 81}, {"marca_blanca_nombre": "Mal\x07"}, {"marca_blanca_nombre": "Mal\u202e"},
    {"marca_blanca_nombre": 5}, {"marca_blanca_nombre": ["x"]}, {"marca_blanca_nombre": {"n": "x"}},
])
def test_push_invalido_se_descarta_sin_fallar_el_envio(client, malo):
    assert _push(client, {"marca_blanca": True, "marca_blanca_nombre": "Base Sintetica"}).status_code == 200
    r = _push(client, {**BASE, **malo})
    assert r.status_code == 200, r.text                      # el envio del documento nunca falla por este campo
    assert _mb() == (1, "Base Sintetica")                    # lo invalido no cambia nada
    from app.db import get_db
    assert get_db().execute("SELECT project_code FROM rf_projects WHERE id='proj-1'").fetchone()["project_code"] == "ABC-SIS-001"


def test_el_nombre_no_se_interpreta_como_sql(client):
    evil = "x'; DROP TABLE rf_projects;--"
    assert _push(client, {"marca_blanca": True, "marca_blanca_nombre": evil}).status_code == 200
    assert _mb() == (1, evil)


def test_migracion_idempotente_y_schema():
    from app.db import get_db, _migrate_add_project_marca_blanca
    db = get_db()
    _migrate_add_project_marca_blanca(db)
    _migrate_add_project_marca_blanca(db)
    assert {"marca_blanca", "marca_blanca_nombre"} <= {c[1] for c in db.execute("PRAGMA table_info(rf_projects)")}
    import pathlib
    esquema = (pathlib.Path(__file__).resolve().parents[1] / "app" / "schema.sql").read_text(encoding="utf-8")
    assert "marca_blanca        INTEGER" in esquema and "marca_blanca_nombre TEXT" in esquema


def test_migracion_agrega_las_columnas_a_una_base_existente():
    """Una tabla rf_projects de antes (sin las columnas) las recibe sin perder filas."""
    import sqlite3
    from app.db import _migrate_add_project_marca_blanca
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE rf_projects (id TEXT PRIMARY KEY, partner_name TEXT)")
    con.execute("INSERT INTO rf_projects (id, partner_name) VALUES ('p', 'X')")
    _migrate_add_project_marca_blanca(con)
    r = con.execute("SELECT id, partner_name, marca_blanca, marca_blanca_nombre FROM rf_projects").fetchone()
    assert tuple(r) == ("p", "X", None, None)


def test_identidad_del_proyecto_solo_lleva_la_marca_blanca_si_esta_activa(client, drp_client):
    _push(client, {**BASE})
    sin = drp_client.get("/projects/proj-1/signature-book").json()["proyecto"]
    assert sin == {"projectId": "proj-1", "code": "ABC-SIS-001", "systemName": "Sistema Demo", "client": ""}    # exactamente como antes
    _push(client, {"marca_blanca": False, "marca_blanca_nombre": "Apagada"})
    assert drp_client.get("/projects/proj-1/signature-book").json()["proyecto"] == sin                          # apagada = igual que sin
    _push(client, {"marca_blanca": True, "marca_blanca_nombre": "Laboratorio de Muestra"})
    con = drp_client.get("/projects/proj-1/signature-book").json()["proyecto"]
    assert con == {**sin, "marcaBlanca": True, "marcaBlancaNombre": "Laboratorio de Muestra"}
    from app.routers.book import wrap_signature_book_as_document
    w = wrap_signature_book_as_document({"firmantes": [], "documentos": []}, "proj-1", project_meta=con)
    assert w["_marcaBlanca"] is True and w["_marcaBlancaNombre"] == "Laboratorio de Muestra"
    w0 = wrap_signature_book_as_document({"firmantes": [], "documentos": []}, "proj-1", project_meta=sin)
    assert "_marcaBlanca" not in w0 and "_marcaBlancaNombre" not in w0


def test_book_package_y_signed_render_marcan_los_documentos_solo_con_marca_blanca(drp_with_pin):
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    _seal_solo(drp_with_pin)
    base_pkg = drp_with_pin.get("/projects/proj-1/book-package").json()
    base_doc = drp_with_pin.get("/projects/proj-1/documents/HLRA/signed-render").json()
    for d in base_pkg["documents"]:
        assert "_marcaBlanca" not in d["data"] and "_marcaBlancaNombre" not in d["data"]
    assert "_marcaBlanca" not in base_doc["data"]
    assert "marcaBlanca" not in base_pkg["proyecto"]

    from app.db import get_db
    from app.routers.projects import ensure_project
    db = get_db()
    ensure_project(db, "proj-1", "test")
    db.execute("UPDATE rf_projects SET marca_blanca=1, marca_blanca_nombre=? WHERE id=?", ("Laboratorio de Muestra", "proj-1"))
    db.commit()

    pkg = drp_with_pin.get("/projects/proj-1/book-package").json()
    assert pkg["proyecto"]["marcaBlanca"] is True and pkg["proyecto"]["marcaBlancaNombre"] == "Laboratorio de Muestra"
    assert pkg["documents"] and all(d["data"].get("_marcaBlanca") is True and d["data"].get("_marcaBlancaNombre") == "Laboratorio de Muestra"
                                    for d in pkg["documents"])
    doc = drp_with_pin.get("/projects/proj-1/documents/HLRA/signed-render").json()
    assert doc["data"]["_marcaBlanca"] is True and doc["data"]["_marcaBlancaNombre"] == "Laboratorio de Muestra"

    # lo demas de la respuesta no cambia: mismo documento sin las dos marcas == el de antes
    quitar = lambda d: {k: v for k, v in d.items() if k not in ("_marcaBlanca", "_marcaBlancaNombre")}
    assert [quitar(d["data"]) for d in pkg["documents"] if d["type"] == "HLRA"] == [quitar(d["data"]) for d in base_pkg["documents"] if d["type"] == "HLRA"]

    db.execute("UPDATE rf_projects SET marca_blanca=0 WHERE id=?", ("proj-1",))
    db.commit()
    apagado = drp_with_pin.get("/projects/proj-1/book-package").json()
    assert all("_marcaBlanca" not in d["data"] for d in apagado["documents"]) and "marcaBlanca" not in apagado["proyecto"]
