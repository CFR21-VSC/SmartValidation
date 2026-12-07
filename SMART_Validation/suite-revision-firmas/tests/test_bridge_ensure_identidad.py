"""PUT /bridge/projects/{id}: ahora puede llevar el bloque `project` (identidad) y `branding` (cliente/logo),
con las mismas funciones y reglas que el envío de un documento, también cuando el proyecto ya existía."""
import json

import pytest
from fastapi.testclient import TestClient

from app.db import get_db
from app.main import app

KEY = {"X-Bridge-Key": "test-bridge-key"}
IDENT = {"code": "ABC-SIS-001", "name": "Proyecto Demo", "system_name": "Sistema Demo",
         "involucrados": [{"nombre": "Ana Demo", "rol": "QA"}], "marca_blanca": True, "marca_blanca_nombre": "Lab Muestra"}
LOGO = "data:image/png;base64,iVBORw0KGgo="


def _put(client, pid="p-id", **body):
    return client.put(f"/bridge/projects/{pid}", json=body, headers=KEY)


def _row(pid="p-id"):
    return get_db().execute("SELECT * FROM rf_projects WHERE id=?", (pid,)).fetchone()


def test_proyecto_nuevo_con_identidad_y_branding(client):
    r = _put(client, display_name="Nombre Inicial", project=IDENT, branding={"name": "Cliente Demo", "logo": LOGO},
             sender_email="nadie@example.com")
    assert r.status_code == 200 and r.json()["created"] is True
    f = _row()
    assert f["is_private"] == 1                                   # nace privado
    assert f["display_name"] == "Nombre Inicial"                  # el nombre inicial manda sobre el de la identidad
    assert (f["project_code"], f["system_name"]) == ("ABC-SIS-001", "Sistema Demo")
    assert json.loads(f["involucrados"]) == [{"nombre": "Ana Demo", "rol": "QA"}]
    assert (f["marca_blanca"], f["marca_blanca_nombre"]) == (1, "Lab Muestra")
    assert (f["partner_name"], f["partner_logo"]) == ("Cliente Demo", LOGO)


def test_proyecto_existente_se_actualiza_sin_pisar_display_name(client):
    assert _put(client, display_name="Puesto a mano").json()["created"] is True
    r = _put(client, display_name="Otro", project=IDENT, branding={"name": "C2", "logo": None})
    assert r.status_code == 200 and r.json()["created"] is False
    f = _row()
    assert f["display_name"] == "Puesto a mano"
    assert f["project_code"] == "ABC-SIS-001" and f["marca_blanca"] == 1
    assert (f["partner_name"], f["partner_logo"]) == ("C2", None)
    # segundo cambio: la marca blanca se apaga y el resto no se toca
    assert _put(client, project={"marca_blanca": False}).status_code == 200
    f = _row()
    assert f["marca_blanca"] == 0 and f["project_code"] == "ABC-SIS-001" and f["partner_name"] == "C2"


def test_existente_con_nombre_vacio_toma_el_de_la_identidad(client):
    assert _put(client).json()["created"] is True
    assert _put(client, project={"name": "Desde Identidad"}).status_code == 200
    assert _row()["display_name"] == "Desde Identidad"


@pytest.mark.parametrize("malo", [
    {"marca_blanca": "true"}, {"marca_blanca_nombre": "x" * 81}, {"marca_blanca_nombre": "Mal\x07"},
    {"involucrados": "no-es-lista"}, {"involucrados": [1, 2]},
])
def test_identidad_invalida_se_descarta_sin_fallar(client, malo):
    assert _put(client, project={"marca_blanca": True, "marca_blanca_nombre": "Base"}).status_code == 200
    r = _put(client, project={**malo})
    assert r.status_code == 200, r.text
    f = _row()
    assert (f["marca_blanca"], f["marca_blanca_nombre"]) == (1, "Base")


def test_sin_bloque_project_todo_igual_que_antes(client):
    r = _put(client, display_name="Solo Nombre")
    assert r.status_code == 200 and r.json() == {"ok": True, "created": True}
    f = _row()
    assert f["project_code"] is None and f["marca_blanca"] is None and f["partner_name"] is None
    assert _put(client, display_name="Solo Nombre").json() == {"ok": True, "created": False}
    assert _row()["partner_name"] is None


def test_sin_token_o_con_token_malo_se_rechaza_y_no_escribe(client):
    for h in ({}, {"X-Bridge-Key": "incorrecta"}):
        r = TestClient(app).put("/bridge/projects/p-nuevo", json={"project": IDENT}, headers=h)
        assert r.status_code in (401, 403)
    assert _row("p-nuevo") is None


def test_el_codigo_no_se_interpreta_como_sql(client):
    assert _put(client, project={"code": "X'; DROP TABLE rf_projects;--"}).status_code == 200
    assert _row()["project_code"] == "X'; DROP TABLE rf_projects;--"
