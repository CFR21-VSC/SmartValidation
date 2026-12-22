"""Alcance de procesos de los redactores (E4 / P2 y D3): se guarda en el trabajo, se valida en el servidor y el worker lo revalida."""
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from agentes import redactor_base_almacen as ba, redactor_fuentes_procesos as rfp  # noqa: E402
from test_redactor_urs_almacen import con, db  # noqa: E402,F401
from test_redactor_base_almacen import KW  # noqa: E402


def test_migracion_alcance_idempotente_sqlite(con, db):
    con.execute("DROP TABLE redactor_items")
    con.execute("DROP TABLE redactor_reservas")
    con.execute("DROP TABLE redactor_trabajos")
    ddl_viejo = ba._DDL.replace(",\n    alcance_json   TEXT NOT NULL DEFAULT '{}'", "")
    assert "alcance_json" not in ddl_viejo
    con.executescript(ddl_viejo)
    con.execute("INSERT INTO redactor_trabajos (id, project_id, clave, huella_fuentes, modo, modelo, versiones_json, estado, plan_json, "
                "tandas_total, tandas_hechas, estimado_usd, techo_usd, gastado_usd, cancelar, progreso_json, descartados_json, creado_por, "
                "creado_en, actualizado_en) VALUES ('a', 'P1', 'k', 'h', 'nuevo', 'm', '{}', 'listo', '[]', 1, 1, 0.1, 1.0, 0, 0, '[]', '{}', "
                "'adm', 1.0, 1.0)")
    with pytest.raises(Exception):
        con.execute("SELECT alcance_json FROM redactor_trabajos")
    ba.crear_tablas(db)
    ba.crear_tablas(db)
    assert con.execute("SELECT alcance_json FROM redactor_trabajos WHERE id = 'a'").fetchone()[0] == "{}"
    assert ba.tabla_disponible() is True


def test_trabajo_guarda_alcance(con, db):
    sin = ba.crear(db, "P1", tipo="URS", **KW)
    assert ba.obtener(db, "P1", sin)["alcance"] == {}
    con.execute("UPDATE redactor_trabajos SET estado = 'cancelado' WHERE id = ?", (sin,))
    con_ = ba.crear(db, "P1", tipo="URS", **{**KW, "clave": "otra"}, alcance={"procesos": ["PR1", "PR3"]})
    assert ba.obtener(db, "P1", con_)["alcance"] == {"procesos": ["PR1", "PR3"]}


# ── validacion del alcance pedido ────────────────────────────────────────────────────────────────

def _mundo():
    from test_redactor_fuentes_procesos import mundo2
    from _procesos_helper import agregar_proceso
    m = mundo2()
    agregar_proceso(m, "PR3", "Reclamos", [("P1", "Recibir", [], False)])
    agregar_proceso(m, "PR4", "Sin cerrar", [("P1", "Hacer", [], False)], mapa_estado="en_curso")
    return m


def test_alcance_ausente_o_vacio_es_todos():
    m = _mundo()
    for v in (None, []):
        assert rfp.validar_alcance(m.db, "P1", v) == ({}, None)


def test_alcance_valido_ordena_y_deja_vacio_si_son_todos():
    m = _mundo()
    assert rfp.validar_alcance(m.db, "P1", ["PR3", "PR1"]) == ({"procesos": ["PR1", "PR3"]}, None)
    assert rfp.validar_alcance(m.db, "P1", ["PR2", "PR3", "PR1"]) == ({}, None)


@pytest.mark.parametrize("valor", ["PR1", [1], ["pr1"], ["PR1", "PR1"], ["PR9"], ["PR4"], ["PR1; DROP"], ["PR" + "1" * 5], {"a": 1}])
def test_estimar_con_procesos_ajenos_codigo_cerrado(valor):
    m = _mundo()
    assert rfp.validar_alcance(m.db, "P1", valor) == (None, "procesos_invalidos")


def test_alcance_con_tope_de_procesos(monkeypatch):
    m = _mundo()
    monkeypatch.setenv("MAPEADOR_PROCESOS_MAX", "1")
    assert rfp.validar_alcance(m.db, "P1", ["PR1", "PR2"]) == (None, "procesos_invalidos")


def test_alcance_con_un_solo_proceso_se_ignora_pero_se_valida():
    from test_redactor_urs_fuentes import mundo_ok
    from _procesos_helper import preparar
    m = mundo_ok()
    preparar(m)
    assert rfp.validar_alcance(m.db, "P1", ["PR1"]) == ({}, None)
    assert rfp.validar_alcance(m.db, "P1", ["PR2"]) == (None, "procesos_invalidos")


# ── el pedido (rutas) ────────────────────────────────────────────────────────────────────────────

def _handler(db):
    from agentes import redactor_base_rutas as rutas

    class H(rutas.RedactorRutas):
        def __init__(self):
            self.salida = []

        def _send_json(self, estado, cuerpo, comprimir=True):
            self.salida.append((estado, cuerpo))
    h = H()
    return h


def test_estimar_sin_procesos_igual_que_antes():
    m = _mundo()
    h = _handler(m.db)
    assert h._red_alcance(m.db, "P1", {"modo": "nuevo"}) == {} and h.salida == []


def test_estimar_con_procesos_ajenos_400_codigo_cerrado_en_la_ruta():
    m = _mundo()
    h = _handler(m.db)
    assert h._red_alcance(m.db, "P1", {"modo": "nuevo", "procesos": ["PR9"]}) is None
    (estado, cuerpo), = h.salida
    assert estado == 400 and cuerpo["reason"] == "procesos_invalidos" and cuerpo["campo"] == "procesos" and "PR9" not in cuerpo["error"]


def test_la_huella_y_por_lo_tanto_la_clave_cambian_con_el_alcance():
    from test_redactor_urs_fuentes import DOCS_OK
    from agentes import redactor_urs_fuentes as fu
    m = _mundo()
    todos = fu.huella_paquete(fu.reunir(m.db, "P1", DOCS_OK)["paquete"])
    solo = fu.huella_paquete(fu.reunir(m.db, "P1", DOCS_OK, {"procesos": ["PR1", "PR3"]})["paquete"])
    assert todos != solo


# ── D3: el worker revalida el alcance ────────────────────────────────────────────────────────────

def _mundo_worker():
    from agentes import bitacora, lector_lecturas, redactor_urs_fuentes as fu
    from agentes.proveedor import ProveedorSimulado
    from agentes.redactor_base_trabajo import Trabajador
    from _redactor_perfil_prueba import PERFIL, PLAN, salida
    from test_redactor_urs_fuentes import DOCS_OK

    class W:
        pass
    w = W()
    w.m = _mundo()
    w.fu, w.docs = fu, DOCS_OK
    bitacora.crear_tabla(w.m.con)
    lector_lecturas.crear_tabla(w.m.con)
    ba.crear_tablas(w.m.con)
    w.prov = ProveedorSimulado([salida()])
    w.leidas = []

    def leer(db, pid, tipo, alcance=None):
        w.leidas.append(alcance)
        return fu.reunir(w.m.db, pid, DOCS_OK, alcance)
    w.t = Trabajador(lambda: w.m.db, lambda: None, lambda: w.prov, lambda *a: True, leer, lambda db, pid: True, perfiles_de=lambda t: PERFIL)
    alcance = {"procesos": ["PR1", "PR2"]}
    w.alcance = alcance
    w.tid = ba.crear(w.m.db, "P1", tipo="URS", clave="c", huella_fuentes=fu.huella_paquete(fu.reunir(w.m.db, "P1", DOCS_OK, alcance)["paquete"]),
                     modo="nuevo", base_rev=None, modelo="claude-sonnet-5-5", versiones=PERFIL.versiones_vigentes(), plan=PLAN,
                     estimado_usd=0.1, techo_usd=5.0, usuario="adm", alcance=alcance)
    return w


def _correr(w):
    from agentes import redactor_base_almacen as alm
    t = alm.tomar_siguiente(w.m.db, w.t._duenio)
    assert t is not None and t["id"] == w.tid and t["alcance"] == w.alcance
    return w.t.ejecutar(t)


def _estado(w):
    t = ba.obtener(w.m.db, "P1", w.tid)
    return t["estado"], t["error_codigo"]


def test_trabajo_con_alcance_vigente_corre_y_el_worker_pasa_el_alcance():
    w = _mundo_worker()
    assert _correr(w) == "listo" and w.leidas and all(a == w.alcance for a in w.leidas) and w.prov.llamadas == 1


def test_trabajo_alcance_proceso_archivado_corta_sin_gasto():
    w = _mundo_worker()
    w.m.con.execute("UPDATE mapeador_procesos SET estado = 'archivado' WHERE codigo = 'PR2'")
    assert _correr(w) != "listo"
    assert _estado(w) == ("parcial", "fuentes_cambiaron")
    assert w.prov.llamadas == 0 and w.m.con.execute("SELECT COUNT(*) FROM redactor_reservas").fetchone()[0] == 0


def test_trabajo_alcance_proceso_con_otra_revision_fuentes_cambiaron():
    w = _mundo_worker()
    w.m.con.execute("INSERT INTO mapeador_revisiones (id, project_id, rev, mapa_json, tipo, turno, autor, creado_en, proceso) "
                    "SELECT 'x2', project_id, 9, mapa_json, 'edicion', 0, 'adm', 3.0, proceso FROM mapeador_revisiones WHERE proceso = 'PR2'")
    _correr(w)
    assert _estado(w) == ("parcial", "fuentes_cambiaron") and w.prov.llamadas == 0


def test_trabajo_alcance_proceso_fuera_del_alcance_que_cambia_no_corta():
    w = _mundo_worker()
    w.m.con.execute("INSERT INTO mapeador_revisiones (id, project_id, rev, mapa_json, tipo, turno, autor, creado_en, proceso) "
                    "SELECT 'x3', project_id, 9, mapa_json, 'edicion', 0, 'adm', 3.0, proceso FROM mapeador_revisiones WHERE proceso = 'PR3'")
    assert _correr(w) == "listo"
