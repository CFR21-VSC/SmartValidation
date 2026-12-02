"""
Task 1 del guardado de documentos: esquema por codigo y una sola forma de json_data.
Todo corre contra bases descartables en carpetas temporales; nunca contra la base real.
"""
import glob
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from test_hallazgos_servidor import Srv  # noqa: E402  (servidor real en proceso aparte)

# ── DDL "legado": como estaban projects y documents antes de la migracion ──
LEGACY_PROJECTS = """
CREATE TABLE projects (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, system_name TEXT, system_type TEXT,
    gamp_category TEXT, cliente TEXT, status TEXT DEFAULT 'in_progress', snapshot_json TEXT,
    created_by TEXT, created_at REAL, updated_at REAL
);"""
LEGACY_DOCUMENTS = """
CREATE TABLE documents (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    doc_type TEXT NOT NULL,
    version INTEGER DEFAULT 1,
    status TEXT DEFAULT 'draft',
    json_data TEXT NOT NULL,
    created_by TEXT, created_at REAL, updated_at REAL,
    UNIQUE(project_id, doc_type)
);"""

WRAPPED_URS = {
    "type": "URS", "code": "URS-DOC", "version": "1.0", "title": "Titulo cliente",
    "data": {"type": "URS", "document": {"code": "URS-DOC", "titleEs": "Titulo URS"}, "secciones": [1, 2]},
    "fileName": "urs.json", "loadedAt": "2026-01-01", "derivedRefs": None,
}
RAW_RA = {"type": "RA", "document": {"code": "RA-DOC"}, "secciones": []}
RAW_IRA = {"type": "IRA", "document": {}, "secciones": []}
CORRUPT_FRS = "{esto no es json"


def _make_legacy(path, rows, projects=("proj_a",)):
    """rows: lista de (id, project_id, doc_type, json_data_str)."""
    con = sqlite3.connect(path)
    con.executescript(LEGACY_PROJECTS + LEGACY_DOCUMENTS)
    for p in projects:
        con.execute("INSERT INTO projects (id, name, created_at, updated_at) VALUES (?, ?, 1, 1)", (p, p))
    for i, (did, pid, dtype, raw) in enumerate(rows):
        con.execute("INSERT INTO documents (id, project_id, doc_type, status, json_data, created_at, updated_at) "
                    "VALUES (?, ?, ?, 'draft', ?, ?, ?)", (did, pid, dtype, raw, 10 + i, 10 + i))
    con.commit()
    con.close()


def _legacy4(path):
    _make_legacy(path, [
        ("d1", "proj_a", "URS", json.dumps(WRAPPED_URS)),
        ("d2", "proj_a", "RA", json.dumps(RAW_RA)),
        ("d3", "proj_a", "IRA", json.dumps(RAW_IRA)),
        ("d4", "proj_a", "FRS", CORRUPT_FRS),
    ])


def _connect(path):
    """Conexion a una base que un servidor recien matado dejo en WAL: en Windows las primeras lecturas
    pueden dar 'disk I/O error' hasta que se liberan los archivos -shm/-wal; se reintenta."""
    ultimo = None
    for _ in range(20):
        con = sqlite3.connect(path, timeout=10)
        try:
            con.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
            return con
        except sqlite3.OperationalError as e:
            ultimo = e
            con.close()
            time.sleep(0.5)
    raise ultimo


def _rows(path, sql="SELECT * FROM documents ORDER BY rowid", params=()):
    con = _connect(path)
    con.row_factory = sqlite3.Row
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


@pytest.fixture()
def tmp():
    d = tempfile.mkdtemp(prefix="smart_validation_test_docsmig_")
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture()
def srvmod():
    import server
    return server


def _open_autocommit(path):
    con = sqlite3.connect(path, isolation_level=None, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


# ═════════════════════════ helpers puros ═════════════════════════

def test_normalize_unwraps_snapshot_entry_preserving_key_order(srvmod):
    inner = {"z": 1, "type": "URS", "document": {"code": "U"}, "secciones": [], "a": 2}
    entrada = {"type": "URS", "code": "URS-001", "version": "1", "title": "T", "data": inner,
               "fileName": "u.json", "loadedAt": "x", "derivedRefs": None}
    contrato, meta = srvmod._normalize_doc_payload(entrada)
    assert contrato is entrada["data"]
    assert list(contrato.keys()) == ["z", "type", "document", "secciones", "a"]
    assert meta == {"code": "URS-001", "title": "T", "file_name": "u.json"}
    crudo = {"type": "RA", "document": {}, "secciones": []}
    c2, m2 = srvmod._normalize_doc_payload(crudo)
    assert c2 is crudo and m2 == {}
    c3, m3 = srvmod._normalize_doc_payload({"type": "URS", "data": {}})
    assert c3 == {} and m3 == {}
    for malo in (None, [], "x", 3):
        assert srvmod._normalize_doc_payload(malo) == (None, {})


def test_doc_code_of_fallbacks(srvmod):
    assert srvmod._doc_code_of({"document": {"code": " A-1 "}, "package": {"code": "P"}}, "URS") == "A-1"
    assert srvmod._doc_code_of({"document": {}, "package": {"code": "P-9"}}, "URS") == "P-9"
    assert srvmod._doc_code_of({"document": {"code": ""}}, "URS") == "URS"
    assert srvmod._doc_code_of({}, "FRS") == "FRS"


def test_title_dumps_and_valid_code(srvmod):
    assert srvmod._doc_title_of({"document": {"titleEn": "En", "headerTitle": "H"}}) == "H"
    assert srvmod._doc_title_of({"document": {}}) is None
    assert srvmod._doc_dumps({"a": "ñ", "b": 1}) == '{"a": "ñ", "b": 1}'
    assert srvmod._is_valid_doc_code("URS-001") and srvmod._is_valid_doc_code("X.1_a")
    assert not srvmod._is_valid_doc_code("-x") and not srvmod._is_valid_doc_code("a b")
    assert not srvmod._is_valid_doc_code("a" * 81) and not srvmod._is_valid_doc_code(None)


# ═════════════════════════ migracion con servidor real ═════════════════════════

def test_legacy_db_migrates_on_startup(tmp):
    db_path = os.path.join(tmp, "smart_validation.db")
    _legacy4(db_path)
    antes = len(_rows(db_path))
    srv = Srv(tmp)
    try:
        log = srv.output()
    finally:
        srv.stop()
    cols = {r["name"] for r in _rows(db_path, "PRAGMA table_info(documents)")}
    assert {"code", "title", "file_name", "rev", "updated_by"} <= cols
    por_tipo = {r["doc_type"]: r for r in _rows(db_path)}
    assert len(por_tipo) == antes == 4          # ninguna fila se pierde
    assert por_tipo["URS"]["code"] == "URS-DOC"
    assert por_tipo["RA"]["code"] == "RA-DOC"
    assert por_tipo["IRA"]["code"] == "IRA"
    assert por_tipo["FRS"]["code"] == "FRS"
    urs = json.loads(por_tipo["URS"]["json_data"])
    assert "secciones" in urs and "data" not in urs
    assert por_tipo["URS"]["title"] == "Titulo URS"
    assert por_tipo["URS"]["file_name"] == "urs.json"
    assert por_tipo["FRS"]["json_data"] == CORRUPT_FRS      # byte a byte
    assert all(r["rev"] == 1 for r in por_tipo.values())
    assert len(glob.glob(os.path.join(tmp, "respaldo-documentos-por-codigo-*.db"))) == 1
    assert "[DB] documentos por codigo" in log and "reconstruida" in log
    # el respaldo conserva las 4 filas originales
    bk = glob.glob(os.path.join(tmp, "respaldo-documentos-por-codigo-*.db"))[0]
    assert len(_rows(bk)) == 4


def test_two_docs_same_type_allowed_unique_by_code(tmp):
    db_path = os.path.join(tmp, "smart_validation.db")
    _legacy4(db_path)
    _make_extra = _connect(db_path)
    _make_extra.execute("INSERT INTO projects (id, name, created_at, updated_at) VALUES ('proj_b', 'b', 1, 1)")
    _make_extra.commit()
    _make_extra.close()
    Srv(tmp).stop()
    con = _connect(db_path)
    try:
        def ins(did, pid, code):
            con.execute("INSERT INTO documents (id, project_id, doc_type, code, json_data) "
                        "VALUES (?, ?, 'PIQ', ?, '{}')", (did, pid, code))
        ins("p1", "proj_a", "PIQ-MOD01")
        ins("p2", "proj_a", "PIQ-MOD02")          # mismo tipo, otro codigo: permitido
        with pytest.raises(sqlite3.IntegrityError):
            ins("p3", "proj_a", "PIQ-MOD01")       # mismo codigo en el mismo proyecto
        ins("p4", "proj_b", "PIQ-MOD01")           # mismo codigo en otro proyecto: permitido
        con.commit()
    finally:
        con.close()


def test_migration_idempotent(tmp):
    db_path = os.path.join(tmp, "smart_validation.db")
    _legacy4(db_path)
    Srv(tmp).stop()
    primera = [tuple(r) for r in _rows(db_path)]
    srv = Srv(tmp)
    try:
        log2 = srv.output()
    finally:
        srv.stop()
    assert [tuple(r) for r in _rows(db_path)] == primera
    assert len(glob.glob(os.path.join(tmp, "respaldo-documentos-por-codigo-*.db"))) == 1
    assert "reconstruida" not in log2
    assert "relleno de" not in log2


def test_fresh_db_has_final_schema_and_no_backup(tmp):
    Srv(tmp).stop()
    db_path = os.path.join(tmp, "smart_validation.db")
    ddl = _rows(db_path, "SELECT sql FROM sqlite_master WHERE name='documents'")[0][0]
    assert "UNIQUE(project_id, doc_type)" not in ddl
    idx = {r["name"] for r in _rows(db_path, "SELECT name FROM sqlite_master WHERE type='index'")}
    assert {"idx_doc_proj_code", "idx_doc_proj_type_nu"} <= idx and "idx_doc_proj_type" not in idx
    assert glob.glob(os.path.join(tmp, "respaldo-documentos-por-codigo-*.db")) == []


def test_code_collision_in_backfill(tmp):
    db_path = os.path.join(tmp, "smart_validation.db")
    _make_legacy(db_path, [
        ("d1", "proj_a", "URS", json.dumps({"type": "URS", "document": {"code": "X-1"}, "secciones": []})),
        ("d2", "proj_a", "FRS", json.dumps({"type": "FRS", "document": {"code": "X-1"}, "secciones": []})),
    ])
    srv = Srv(tmp)
    try:
        log = srv.output()
    finally:
        srv.stop()
    codes = {r["doc_type"]: r["code"] for r in _rows(db_path)}
    assert codes == {"URS": "X-1", "FRS": "X-1-FRS"}
    assert "colision" in log and "X-1-FRS" in log


def test_invalid_code_is_sanitized(tmp):
    db_path = os.path.join(tmp, "smart_validation.db")
    _make_legacy(db_path, [
        ("d1", "proj_a", "URS", json.dumps({"type": "URS", "document": {"code": "Mi codigo/raro"}, "secciones": []})),
    ])
    Srv(tmp).stop()
    assert _rows(db_path)[0]["code"] == "Mi-codigo-raro"


# ═════════════════════════ en proceso (helpers y degradacion) ═════════════════════════

def test_heal_null_codes(tmp, srvmod):
    db_path = os.path.join(tmp, "smart_validation.db")
    _legacy4(db_path)
    db = _open_autocommit(db_path)
    try:
        assert srvmod._ensure_documents_by_code(db) is True
        db.execute("INSERT INTO documents (id, project_id, doc_type, json_data) VALUES (?, 'proj_a', 'PIQ', ?)",
                   ("n1", json.dumps({"type": "PIQ", "document": {"code": "PIQ-MOD09", "titleEs": "Prot"},
                                      "secciones": []})))
        assert srvmod._heal_null_codes(db, "proj_a") == 1
        r = db.execute("SELECT code, title FROM documents WHERE id='n1'").fetchone()
        assert (r["code"], r["title"]) == ("PIQ-MOD09", "Prot")
        assert srvmod._heal_null_codes(db, "proj_a") == 0
    finally:
        db.close()


class _FailingDb:
    """Envuelve una conexion real y hace fallar las sentencias que contengan `needle`."""

    def __init__(self, real, needle):
        self._real, self._needle = real, needle

    def execute(self, sql, *a):
        if self._needle in sql:
            raise sqlite3.OperationalError("falla inyectada")
        return self._real.execute(sql, *a)


def test_degrades_without_crashing(tmp, srvmod):
    db_path = os.path.join(tmp, "smart_validation.db")
    _legacy4(db_path)
    real = _open_autocommit(db_path)
    try:
        wrapped = _FailingDb(real, "RENAME TO documents_old_v1")
        assert srvmod._ensure_documents_by_code(wrapped) is True   # no lanza
        assert srvmod._DOCS_BY_CODE is True
        assert srvmod._DOCS_MULTI_PER_TYPE is False
        # la tabla quedo como estaba (revertida): mismas 4 filas, sin documents_old_v1
        assert real.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 4
        names = {r[0] for r in real.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "documents_old_v1" not in names
        assert real.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        real.close()


def test_backup_failure_prevents_rebuild(tmp, srvmod):
    db_path = os.path.join(tmp, "smart_validation.db")
    _legacy4(db_path)
    real = _open_autocommit(db_path)
    try:
        wrapped = _FailingDb(real, "VACUUM INTO")
        assert srvmod._ensure_documents_by_code(wrapped) is True
        assert srvmod._DOCS_MULTI_PER_TYPE is False
        ddl = real.execute("SELECT sql FROM sqlite_master WHERE name='documents'").fetchone()[0]
        assert "UNIQUE(project_id, doc_type)" in ddl          # no se reconstruyo
        assert real.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 4
        assert glob.glob(os.path.join(tmp, "respaldo-documentos-por-codigo-*.db")) == []
    finally:
        real.close()


def test_leftover_old_table_is_not_touched(tmp, srvmod, capsys):
    db_path = os.path.join(tmp, "smart_validation.db")
    _legacy4(db_path)
    real = _open_autocommit(db_path)
    try:
        real.execute("CREATE TABLE documents_old_v1 (x TEXT)")
        assert srvmod._ensure_documents_by_code(real) is True
        assert srvmod._DOCS_MULTI_PER_TYPE is False
        assert "ADVERTENCIA" in capsys.readouterr().out
        assert real.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 4
    finally:
        real.close()


def test_full_migration_in_process_keeps_row_count_and_sets_flags(tmp, srvmod):
    db_path = os.path.join(tmp, "smart_validation.db")
    _legacy4(db_path)
    real = _open_autocommit(db_path)
    try:
        antes = real.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        assert srvmod._ensure_documents_by_code(real) is True
        assert srvmod._DOCS_BY_CODE is True and srvmod._DOCS_MULTI_PER_TYPE is True
        assert real.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == antes
        assert srvmod._ensure_documents_by_code(real) is True    # idempotente
        assert real.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == antes
    finally:
        real.close()


def test_orphan_documents_survive_rebuild_and_fk_is_restored(tmp, srvmod):
    """Bases reales tienen documentos con project_id sin proyecto: no se pierden ni abortan la migracion."""
    db_path = os.path.join(tmp, "smart_validation.db")
    _make_legacy(db_path, [
        ("d1", "proj_a", "URS", json.dumps(RAW_RA)),
        ("d2", "proj_huerfano", "FRS", json.dumps(RAW_IRA)),
    ])
    real = _open_autocommit(db_path)
    try:
        assert real.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert srvmod._ensure_documents_by_code(real) is True
        assert srvmod._DOCS_MULTI_PER_TYPE is True          # se reconstruyo
        assert real.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 2
        assert real.execute("SELECT COUNT(*) FROM documents WHERE project_id='proj_huerfano'").fetchone()[0] == 1
        assert real.execute("PRAGMA foreign_keys").fetchone()[0] == 1     # restaurado
        assert real.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        real.close()


# ═════════════════════════ PostgreSQL (conexion falsa) ═════════════════════════

class _FakeCursor:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


class _FakePg:
    def __init__(self, rows):
        self.rows, self.sqls = rows, []

    def execute(self, sql, params=()):
        self.sqls.append(sql)
        return _FakeCursor(self.rows if "pg_constraint" in sql else [])


def test_pg_drop_type_uniques_uses_catalog_names(srvmod):
    db = _FakePg([{"conname": "documents_project_id_doc_type_key"}])
    assert srvmod._pg_drop_type_uniques(db) == ["documents_project_id_doc_type_key"]
    assert "DROP INDEX IF EXISTS idx_doc_proj_type" in db.sqls
    assert 'ALTER TABLE documents DROP CONSTRAINT "documents_project_id_doc_type_key"' in db.sqls
    sin = _FakePg([])
    assert srvmod._pg_drop_type_uniques(sin) == []
    assert not any("DROP CONSTRAINT" in s for s in sin.sqls)
