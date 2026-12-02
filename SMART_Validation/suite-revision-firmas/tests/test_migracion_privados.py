"""Task 7, ajuste del dueño: los proyectos que YA existen en Firmas pasan a privados al arrancar,
conservando el acceso de quienes ya participan (migración idempotente con marca, en una sola
transacción). El superadministrador no recibe asignaciones."""
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from app import db as db_mod
from app.db import get_db
from app.main import app
from tests.conftest import accept_signature_consent, make_work_drp

SAMPLE_JSON = {"type": "HLRA", "metadata": {"title": "Análisis"}, "secciones": []}
FLAG = "proyectos_privados_v1"


def _run():
    db_mod._migrate_projects_to_private(get_db())


def _uid_sa():
    return get_db().execute("SELECT id FROM rf_users WHERE is_superadmin=1").fetchone()["id"]


def _user(username, role="drp"):
    uid = str(uuid.uuid4())
    db = get_db()
    db.execute(
        "INSERT INTO rf_users (id, username, email, display_name, role, is_active, created_at, updated_at) "
        "VALUES (?,?,?,?,?,1,?,?)",
        (uid, username, f"{username}@example.com", username, role, time.time(), time.time()),
    )
    db.commit()
    return uid


def _project(pid, created_by="sistema", private=0, owner=None, row=True):
    db = get_db()
    if row:
        db.execute(
            "INSERT INTO rf_projects (id, status, created_by, created_at, updated_at, is_private, owner_user_id) "
            "VALUES (?,'active',?,?,?,?,?)",
            (pid, created_by, time.time(), time.time(), private, owner),
        )
    db.commit()


def _doc(pid, doc_type, loaded_by="suite-documental", review_closed_by=None):
    did = str(uuid.uuid4())
    db = get_db()
    db.execute(
        "INSERT INTO rf_documents (id, project_id, doc_type, json_data, loaded_by, created_at, updated_at, review_closed_by) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (did, pid, doc_type, "{}", loaded_by, time.time(), time.time(), review_closed_by),
    )
    db.commit()
    return did


def _grants(project_id=None):
    sql = "SELECT user_id, project_id, doc_type FROM rf_document_access_grants"
    rows = get_db().execute(sql + (" WHERE project_id=?" if project_id else ""), (project_id,) if project_id else ()).fetchall()
    return {(r["user_id"], r["project_id"], r["doc_type"]) for r in rows}


def _flag_set():
    return bool(get_db().execute("SELECT 1 FROM rf_schema_flags WHERE flag=?", (FLAG,)).fetchone())


# ─── Recorrido de punta a punta por la API ───────────────────────────────────

def test_proyecto_viejo_publico_dos_participantes_y_un_ajeno(drp_client):
    drp_client.post("/auth/set-pin", json={"pin": "9999"})
    accept_signature_consent(drp_client)
    P = "proj-viejo"
    # --- estado "de antes": proyecto PÚBLICO cargado a mano ---
    for dt in ("HLRA", "VP"):
        assert drp_client.put(f"/projects/{P}/documents/{dt}", json={"json_data": SAMPLE_JSON}).status_code == 200
    ana = make_work_drp(drp_client, username="ana-drp", pin="1111")
    beto = make_work_drp(drp_client, username="beto-drp", pin="2222")
    cora = make_work_drp(drp_client, username="cora-drp", pin="3333")  # ajena: nunca participó
    # Ana: asignada a HLRA (antes, el superadmin se la dio) y ya firmó una revisión.
    drp_client.post(f"/users/{ana.uid}/grants", json={"project_id": P, "doc_type": "HLRA"})
    fp = ana.get(f"/projects/{P}/documents/HLRA").json()["content_fingerprint"]
    s = ana.post(f"/projects/{P}/documents/HLRA/review-signatures", json={"pin": "1111", "content_fingerprint": fp})
    assert s.status_code == 200, s.text
    # Beto: sin asignación, pero comentó VP (podía verlo y comentar por ser público).
    c = beto.post(f"/projects/{P}/documents/VP/sections/s1/comments", json={"content": "Hola"})
    assert c.status_code == 200, c.text
    assert cora.get(f"/projects/{P}/documents/HLRA").status_code == 200  # antes: lo veía

    _run()  # arranque con la migración

    row = get_db().execute("SELECT is_private, owner_user_id FROM rf_projects WHERE id=?", (P,)).fetchone()
    assert row["is_private"] == 1 and row["owner_user_id"] is None
    # Ana sigue viendo y firmando lo suyo.
    assert ana.get(f"/projects/{P}/documents/HLRA").status_code == 200
    assert P in [p["id"] for p in ana.get("/projects").json()["projects"]]
    assert ana.post(f"/projects/{P}/documents/HLRA/close-review", json={"pin": "1111"}).status_code == 200
    # Beto sigue viendo y comentando VP.
    assert beto.get(f"/projects/{P}/documents/VP").status_code == 200
    assert beto.post(f"/projects/{P}/documents/VP/sections/s2/comments", json={"content": "Otra"}).status_code == 200
    # Cora, ajena, ya no lo ve: 404 (y no figura en la lista).
    assert cora.get(f"/projects/{P}/documents/HLRA").status_code == 404
    assert cora.get(f"/projects/{P}/documents/VP").status_code == 404
    assert P not in [p["id"] for p in cora.get("/projects").json()["projects"]]
    # Beto no ve HLRA (nunca participó en ese documento): conserva solo lo suyo.
    assert beto.get(f"/projects/{P}/documents/HLRA").status_code == 404

    antes = (_grants(), get_db().execute("SELECT COUNT(*) AS n FROM rf_system_audit_log").fetchone()["n"])
    _run()  # segundo arranque: no cambia nada
    despues = (_grants(), get_db().execute("SELECT COUNT(*) AS n FROM rf_system_audit_log").fetchone()["n"])
    assert antes == despues


# ─── Idempotencia y marca ─────────────────────────────────────────────────────

def test_no_reotorga_lo_que_despues_se_quita(drp_client):
    ana = _user("ana")
    _project("p1", created_by="sistema")
    did = _doc("p1", "HLRA")
    get_db().execute(
        "INSERT INTO rf_section_comments (document_id, section_key, content, user_id, username, created_at) "
        "VALUES (?,?,?,?,?,?)", (did, "s", "x", ana, "ana", time.time()),
    )
    get_db().commit()
    _run()
    assert (ana, "p1", "HLRA") in _grants()
    assert _flag_set()
    get_db().execute("DELETE FROM rf_document_access_grants WHERE user_id=?", (ana,))
    get_db().commit()
    _run()  # con la marca puesta no vuelve a darle acceso
    assert _grants() == set()


def test_no_toca_proyectos_creados_despues_de_la_migracion(drp_client):
    _run()
    _project("nuevo-publico", created_by="alguien")
    _doc("nuevo-publico", "HLRA")
    _run()
    assert not get_db().execute("SELECT is_private FROM rf_projects WHERE id='nuevo-publico'").fetchone()["is_private"]


# ─── Quiénes cuentan como participantes ───────────────────────────────────────

def _seed_comment_uid(did, uid, uname):
    get_db().execute(
        "INSERT INTO rf_section_comments (document_id, section_key, content, user_id, username, created_at) "
        "VALUES (?,?,?,?,?,?)", (did, "s", "x", uid, uname, time.time()))


def _seed_comment_username_only(did, uid, uname):
    get_db().execute(
        "INSERT INTO rf_section_comments (document_id, section_key, content, user_id, username, created_at) "
        "VALUES (?,?,?,NULL,?,?)", (did, "s", "x", uname, time.time()))


def _seed_correction(did, uid, uname):
    get_db().execute(
        "INSERT INTO rf_section_corrections (document_id, section_key, content, updated_by, updated_at) "
        "VALUES (?,?,?,?,?)", (did, "s", "x", uname, time.time()))


def _seed_review_sig(did, uid, uname):
    get_db().execute(
        "INSERT INTO rf_review_signatures (document_id, user_id, username, signed_at) VALUES (?,?,?,?)",
        (did, uid, uname, time.time()))


def _seed_approval_signer(did, uid, uname):
    rid = str(uuid.uuid4())
    get_db().execute(
        "INSERT INTO rf_approval_rounds (id, document_id, status, created_by, created_at) VALUES (?,?,?,?,?)",
        (rid, did, "open", "otro", time.time()))
    get_db().execute(
        "INSERT INTO rf_approval_signers (round_id, user_id, username, sign_order) VALUES (?,?,?,1)",
        (rid, uid, uname))


def _seed_round_creator(did, uid, uname):
    get_db().execute(
        "INSERT INTO rf_approval_rounds (id, document_id, status, created_by, created_at) VALUES (?,?,?,?,?)",
        (str(uuid.uuid4()), did, "cancelled", uname, time.time()))


def _seed_loaded_by(did, uid, uname):
    get_db().execute("UPDATE rf_documents SET loaded_by=? WHERE id=?", (uname, did))


def _seed_review_closed_by(did, uid, uname):
    get_db().execute("UPDATE rf_documents SET review_closed_by=? WHERE id=?", (uname, did))


@pytest.mark.parametrize("seed", [
    _seed_comment_uid, _seed_comment_username_only, _seed_correction, _seed_review_sig,
    _seed_approval_signer,
])
def test_cada_fuente_de_participacion_conserva_el_acceso_a_ese_documento(drp_client, seed):
    uid = _user("persona")
    ajeno = _user("ajeno")
    _project("p1")
    d1 = _doc("p1", "HLRA")
    _doc("p1", "VP")
    seed(d1, uid, "persona")
    get_db().commit()
    _run()
    assert _grants("p1") == {(uid, "p1", "HLRA")}
    assert all(g[0] != ajeno for g in _grants())


@pytest.mark.parametrize("seed", [_seed_round_creator, _seed_loaded_by, _seed_review_closed_by, None])
def test_crear_cargar_o_abrir_la_ronda_no_da_asignaciones(drp_client, seed):
    """El creador/cargador que no revisó ni firmó nada NO recibe asignaciones por eso: el
    proyecto queda privado para que el superadministrador asigne."""
    emi = _user("emi")
    _project("p1", created_by="emi")
    d1 = _doc("p1", "HLRA")
    _doc("p1", "VP")
    if seed:
        seed(d1, emi, "emi")
        get_db().commit()
    _run()
    assert _grants() == set()
    assert get_db().execute("SELECT is_private FROM rf_projects WHERE id='p1'").fetchone()["is_private"] == 1


def test_el_superadmin_no_recibe_asignaciones(drp_client):
    sa = _uid_sa()
    sa_name = get_db().execute("SELECT username FROM rf_users WHERE id=?", (sa,)).fetchone()["username"]
    _project("p1", created_by=sa_name)
    d = _doc("p1", "HLRA", loaded_by=sa_name, review_closed_by=sa_name)
    _seed_comment_uid(d, sa, sa_name)
    _seed_review_sig(d, sa, sa_name)
    get_db().commit()
    _run()
    assert _grants() == set()
    assert get_db().execute("SELECT is_private FROM rf_projects WHERE id='p1'").fetchone()["is_private"] == 1


def test_servicio_y_nombres_sin_cuenta_se_ignoran(drp_client):
    _project("p1", created_by="sistema")
    _doc("p1", "HLRA", loaded_by="suite-documental")
    _run()
    assert _grants() == set()


def test_coincidencia_de_usuario_sin_distinguir_mayusculas(drp_client):
    uid = _user("maria")
    _project("p1")
    d = _doc("p1", "HLRA")
    _seed_comment_username_only(d, None, "Maria")
    get_db().commit()
    _run()
    assert (uid, "p1", "HLRA") in _grants()


def test_documentos_sin_fila_de_proyecto_tambien_pasan_a_privados(drp_client):
    _project("huerfano", row=False)
    _doc("huerfano", "HLRA")
    _run()
    row = get_db().execute("SELECT is_private, owner_user_id, status FROM rf_projects WHERE id='huerfano'").fetchone()
    assert row["is_private"] == 1 and row["owner_user_id"] is None and row["status"] == "active"


def test_no_toca_proyectos_que_ya_eran_privados(drp_client):
    sa = _uid_sa()
    emi = _user("emi")
    _project("priv", created_by="emi", private=1, owner=sa)
    _doc("priv", "HLRA", loaded_by="emi")
    _run()
    row = get_db().execute("SELECT is_private, owner_user_id FROM rf_projects WHERE id='priv'").fetchone()
    assert row["is_private"] == 1 and row["owner_user_id"] == sa
    assert _grants() == set()


def test_proyecto_publico_con_dueno_conserva_el_dueno(drp_client):
    emi = _user("emi")
    _project("p1", private=0, owner=emi)
    _doc("p1", "HLRA")
    _run()
    row = get_db().execute("SELECT is_private, owner_user_id FROM rf_projects WHERE id='p1'").fetchone()
    assert row["is_private"] == 1 and row["owner_user_id"] == emi


def test_deja_un_evento_de_auditoria_por_proyecto(drp_client):
    _project("p1", created_by="emi")
    _doc("p1", "HLRA")
    _run()
    ev = get_db().execute(
        "SELECT description FROM rf_system_audit_log WHERE project_id='p1' AND event_type='project_made_private'"
    ).fetchall()
    assert len(ev) == 1


# ─── Atomicidad ───────────────────────────────────────────────────────────────

class _Falla:
    """Conexión que delega todo y revienta al escribir la auditoría (última escritura de la
    migración): todo lo anterior tiene que deshacerse."""
    def __init__(self, real):
        self._real = real

    def __getattr__(self, name):
        return getattr(self._real, name)

    def execute(self, sql, params=()):
        if "rf_system_audit_log" in sql and sql.lstrip().upper().startswith("INSERT"):
            raise RuntimeError("falla simulada")
        return self._real.execute(sql, params)


def test_si_falla_a_mitad_no_queda_nada_a_medias(drp_client):
    emi = _user("emi")
    _project("p1")
    d = _doc("p1", "HLRA")
    _seed_comment_uid(d, emi, "emi")
    get_db().commit()
    with pytest.raises(RuntimeError):
        db_mod._migrate_projects_to_private(_Falla(get_db()))
    assert _grants() == set()
    assert not get_db().execute("SELECT is_private FROM rf_projects WHERE id='p1'").fetchone()["is_private"]
    assert not _flag_set()
    _run()  # el reintento sí la completa
    assert (emi, "p1", "HLRA") in _grants() and _flag_set()
