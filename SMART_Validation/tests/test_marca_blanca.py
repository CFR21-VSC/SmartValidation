"""
Marca blanca del proyecto (POST /api/projects/{id}/marca-blanca {marca_blanca: bool, marca_blanca_nombre: str}):
permiso por rol, validacion estricta (rechaza, no corrige), auditoria con valor anterior y nuevo, no borra el logo guardado,
lectura en GET /api/projects/{id} y viaje por el puente de Firmas (solo si fue configurada; apagada tambien viaja).
Firmas simulado (stub HTTP con PUT); server.py real con base descartable. Datos sinteticos.
"""
import json
import shutil
import tempfile

import pytest
import requests

from _permisos_helper import _con, cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario
from test_hallazgos_servidor import Srv
from test_people_book import BRIDGE_KEY
from test_personal import Firmas

SECRET = "m" * 40
P1 = "proj_1900000201_aaaaaa"
P2 = "proj_1900000202_bbbbbb"
LOGO = "data:image/png;base64,iVBORw0KGgo="


@pytest.fixture(scope="module")
def ent():
    d = tempfile.mkdtemp(prefix="sv_marca_blanca_")
    f = Firmas()
    s = Srv(d, AUTH_SECRET_KEY=SECRET, FIRMAS_BASE_URL=f.url, BRIDGE_API_KEY=BRIDGE_KEY)
    for u, rol in (("adm_a", "admin"), ("adm_b", "admin"), ("ana_a", "analyst"), ("aud_a", "auditor"), ("cli_a", "client")):
        sembrar_usuario(s.db_path, u, rol)
    for p in (P1, P2):
        sembrar_proyecto(s.db_path, p, "Proyecto " + p[-6:], creado_por="adm_a")
    for u in ("adm_a", "ana_a", "aud_a", "cli_a"):
        dar_acceso(s.db_path, u, P1)
    dar_acceso(s.db_path, "adm_a", P2)
    dar_acceso(s.db_path, "adm_b", "ninguno")
    yield s, f
    s.stop()
    f.srv.shutdown()
    shutil.rmtree(d, ignore_errors=True)


def ses(s, usuario):
    se = requests.Session()
    se.cookies.update(cookie_para(s.db_path, SECRET, usuario))
    return se


def post_mb(s, pid, cuerpo, usuario="adm_a"):
    return ses(s, usuario).post(f"{s.base}/api/projects/{pid}/marca-blanca", json=cuerpo, timeout=15)


def _fila(s, pid):
    con = _con(s.db_path)
    r = con.execute("SELECT marca_blanca, marca_blanca_nombre, partner_logo FROM projects WHERE id=?", (pid,)).fetchone()
    con.close()
    return dict(r)


def _reset(s, pid):
    con = _con(s.db_path)
    con.execute("UPDATE projects SET marca_blanca=NULL, marca_blanca_nombre=NULL WHERE id=?", (pid,))
    con.commit()
    con.close()


def test_guarda_y_lee_marca_blanca(ent):
    s, f = ent
    _reset(s, P1)
    r = post_mb(s, P1, {"marca_blanca": True, "marca_blanca_nombre": "Laboratorio de Muestra"})
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "marca_blanca": True, "marca_blanca_nombre": "Laboratorio de Muestra"}
    fila = _fila(s, P1)
    assert fila["marca_blanca"] == 1 and fila["marca_blanca_nombre"] == "Laboratorio de Muestra"
    p = ses(s, "adm_a").get(f"{s.base}/api/projects/{P1}", timeout=10).json()["project"]
    assert p["marca_blanca"] is True and p["marca_blanca_nombre"] == "Laboratorio de Muestra"
    lista = ses(s, "adm_a").get(f"{s.base}/api/projects/", timeout=10).json()["projects"]
    item = next(x for x in lista if x["id"] == P1)
    assert item["marca_blanca"] is True and item["marca_blanca_nombre"] == "Laboratorio de Muestra"
    # apagar: queda en falso y el nombre puede quedar guardado
    assert post_mb(s, P1, {"marca_blanca": False, "marca_blanca_nombre": ""}).status_code == 200
    p = ses(s, "adm_a").get(f"{s.base}/api/projects/{P1}", timeout=10).json()["project"]
    assert p["marca_blanca"] is False and p["marca_blanca_nombre"] == ""


def test_proyecto_sin_configurar_lee_falso_y_vacio(ent):
    s, f = ent
    _reset(s, P2)
    p = ses(s, "adm_a").get(f"{s.base}/api/projects/{P2}", timeout=10).json()["project"]
    assert p["marca_blanca"] is False and p["marca_blanca_nombre"] == ""


def test_permisos_por_rol_y_proyecto(ent):
    s, f = ent
    _reset(s, P1)
    cuerpo = {"marca_blanca": True, "marca_blanca_nombre": "Marca Permitida"}
    assert post_mb(s, P1, cuerpo, "adm_a").status_code == 200            # control positivo
    _reset(s, P1)
    for u in ("ana_a", "aud_a", "cli_a", "adm_b"):
        r = post_mb(s, P1, {"marca_blanca": True, "marca_blanca_nombre": "Intruso"}, u)
        assert r.status_code in (401, 403, 404), (u, r.status_code)
    assert _fila(s, P1)["marca_blanca"] is None and _fila(s, P1)["marca_blanca_nombre"] is None
    assert requests.post(f"{s.base}/api/projects/{P1}/marca-blanca", json=cuerpo, timeout=10).status_code in (401, 403)


CASOS_INVALIDOS = [
    {"marca_blanca": True},                                                    # falta el nombre
    {"marca_blanca_nombre": "X"},                                              # falta la bandera
    {"marca_blanca": True, "marca_blanca_nombre": "X", "otro": 1},             # clave de mas
    {"marca_blanca": "true", "marca_blanca_nombre": "X"},                      # tipo exacto
    {"marca_blanca": 1, "marca_blanca_nombre": "X"},
    {"marca_blanca": None, "marca_blanca_nombre": "X"},
    {"marca_blanca": True, "marca_blanca_nombre": None},
    {"marca_blanca": True, "marca_blanca_nombre": 5},
    {"marca_blanca": True, "marca_blanca_nombre": ["X"]},
    {"marca_blanca": True, "marca_blanca_nombre": "x" * 81},
    {"marca_blanca": True, "marca_blanca_nombre": "Mal\x07nombre"},
    {"marca_blanca": True, "marca_blanca_nombre": "Mal\u202enombre"},
    {"marca_blanca": True, "marca_blanca_nombre": "linea\nnueva"},
    {"marca_blanca": True, "marca_blanca_nombre": " con espacios "},           # no se corrige: se rechaza
    {"marca_blanca": True, "marca_blanca_nombre": "<b>x</b>" + "y" * 80},
]


@pytest.mark.parametrize("cuerpo", CASOS_INVALIDOS)
def test_invalidos_se_rechazan_y_no_cambian_nada(ent, cuerpo):
    s, f = ent
    _reset(s, P1)
    assert post_mb(s, P1, {"marca_blanca": True, "marca_blanca_nombre": "Base Sintetica"}).status_code == 200
    r = post_mb(s, P1, cuerpo)
    assert r.status_code == 400, (cuerpo, r.status_code, r.text)
    fila = _fila(s, P1)
    assert fila["marca_blanca"] == 1 and fila["marca_blanca_nombre"] == "Base Sintetica"


@pytest.mark.parametrize("cuerpo", [[], "texto", 5])
def test_cuerpo_que_no_es_objeto_se_rechaza(ent, cuerpo):
    s, f = ent
    r = ses(s, "adm_a").post(f"{s.base}/api/projects/{P1}/marca-blanca", data=json.dumps(cuerpo),
                             headers={"Content-Type": "application/json"}, timeout=10)
    assert r.status_code == 400, (cuerpo, r.status_code)


def test_limite_justo_80_y_nombre_vacio_se_aceptan(ent):
    s, f = ent
    _reset(s, P1)
    assert post_mb(s, P1, {"marca_blanca": True, "marca_blanca_nombre": "n" * 80}).status_code == 200
    assert post_mb(s, P1, {"marca_blanca": True, "marca_blanca_nombre": ""}).status_code == 200
    assert _fila(s, P1)["marca_blanca"] == 1 and _fila(s, P1)["marca_blanca_nombre"] is None


def test_proyecto_inexistente_404(ent):
    s, f = ent
    r = post_mb(s, "proj_1900000299_zzzzzz", {"marca_blanca": True, "marca_blanca_nombre": ""})
    assert r.status_code in (403, 404)


def test_auditoria_con_valor_anterior_y_nuevo(ent):
    s, f = ent
    _reset(s, P1)
    post_mb(s, P1, {"marca_blanca": True, "marca_blanca_nombre": "Uno Sintetico"})
    post_mb(s, P1, {"marca_blanca": False, "marca_blanca_nombre": "Dos Sintetico"})
    con = _con(s.db_path)
    filas = con.execute("SELECT username, detail FROM audit_events WHERE project_id=? AND action='project_marca_blanca_set' "
                        "ORDER BY id DESC LIMIT 2", (P1,)).fetchall()
    con.close()
    ultimo, anterior = filas[0]["detail"], filas[1]["detail"]
    assert filas[0]["username"] == "adm_a"
    assert ultimo.index("Uno Sintetico") < ultimo.index("Dos Sintetico")              # antes, despues
    assert '"marca_blanca": true' in ultimo.split("Después:")[0] and '"marca_blanca": false' in ultimo.split("Después:")[1]
    assert '"marca_blanca": false' in anterior.split("Después:")[0] and "Uno Sintetico" in anterior.split("Después:")[1]


def test_activar_no_borra_el_logo_guardado(ent):
    s, f = ent
    _reset(s, P1)
    r = ses(s, "adm_a").post(f"{s.base}/api/projects/{P1}/branding", json={"cliente": "Cliente Sintetico", "partner_logo": LOGO}, timeout=10)
    assert r.status_code == 200, r.text
    assert post_mb(s, P1, {"marca_blanca": True, "marca_blanca_nombre": "Marca"}).status_code == 200
    assert _fila(s, P1)["partner_logo"] == LOGO
    assert post_mb(s, P1, {"marca_blanca": False, "marca_blanca_nombre": "Marca"}).status_code == 200
    assert _fila(s, P1)["partner_logo"] == LOGO


# ── puente ───────────────────────────────────────────────────────────────────────────────────────────────────
def _enviar(s, pid, tipo="URS"):
    return ses(s, "adm_a").post(f"{s.base}/api/projects/{pid}/documents/{tipo}/send-to-firmas", timeout=15)


def test_el_envio_por_el_puente_lleva_la_marca_blanca(ent):
    s, f = ent
    f.reset(); _reset(s, P2)
    assert _enviar(s, P2).status_code == 200
    proyecto = f.puts[-1][1]["project"]
    assert "marca_blanca" not in proyecto and "marca_blanca_nombre" not in proyecto     # nunca configurada: no se manda
    post_mb(s, P2, {"marca_blanca": True, "marca_blanca_nombre": "Laboratorio de Muestra"})
    f.puts.clear()
    assert _enviar(s, P2).status_code == 200
    proyecto = f.puts[-1][1]["project"]
    assert proyecto["marca_blanca"] is True and proyecto["marca_blanca_nombre"] == "Laboratorio de Muestra"
    post_mb(s, P2, {"marca_blanca": False, "marca_blanca_nombre": ""})
    f.puts.clear()
    _enviar(s, P2)
    proyecto = f.puts[-1][1]["project"]
    assert proyecto["marca_blanca"] is False and proyecto["marca_blanca_nombre"] == ""   # apagada tambien viaja: Firmas la apaga
