"""sv/basedatos.py y sv/limites.py (etapa 2, paso S3): identidad de lo re-exportado y un solo candado compartido."""
import importlib


def test_server_reexporta_las_mismas_funciones_de_basedatos():
    import server
    from sv import basedatos
    for nombre in ("_get_db", "_release_db", "_db_rollback_quiet", "_contar", "_cond_rev"):
        assert getattr(server, nombre) is getattr(basedatos, nombre), nombre


def test_server_comparte_con_limites_las_mismas_tablas_y_el_mismo_candado():
    import server
    from sv import limites
    for nombre in ("_RATE_LIMIT_LOCK", "_LOGIN_ATTEMPTS", "_AI_ATTEMPTS", "_GENERIC_ATTEMPTS", "_SIGN_ATTEMPTS",
                   "_GLOBAL_ATTEMPTS", "_BANNED_IPS", "_BUDGET_LOCK", "_rate_limit", "_budget_take", "_budget_periods"):
        assert getattr(server, nombre) is getattr(limites, nombre), nombre


def test_el_candado_de_sesiones_moviles_es_el_de_limites():
    """cleanup_expired_sessions (en server.py hoy, en sync_movil mas adelante) usa el candado de limites: debe ser UNO."""
    import server
    from sv import limites
    src = importlib.import_module("server")
    assert src._RATE_LIMIT_LOCK is limites._RATE_LIMIT_LOCK


def test_rate_limit_sigue_siendo_una_ventana_por_ip():
    from sv import limites
    almacen = {}
    assert [limites._rate_limit(almacen, "1.2.3.4", 2) for _ in range(3)] == [True, True, False]
    assert limites._rate_limit(almacen, "5.6.7.8", 2) is True


def test_budget_take_usa_la_base_del_dueño(monkeypatch):
    """Un parche sobre sv.basedatos._get_db llega a _budget_take: si no se puede contar, se bloquea."""
    from sv import basedatos, limites

    def _falla():
        raise RuntimeError("sin base")
    monkeypatch.setattr(basedatos, "_get_db", _falla)
    assert limites._budget_take([("k", "2026-12", 1)]) == "error"
