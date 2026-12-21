"""Base comun de redactores, T3: trabajador y reservas genericos. Sin servidor: SQLite en archivo y proveedor SIMULADO."""
import os
import sqlite3
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from agentes import bitacora, lector_documentos, lector_lecturas, mapeador_almacen, redactor_base_almacen as ba  # noqa: E402
from agentes import redactor_perfiles, redactor_urs_fuentes as fu  # noqa: E402
from agentes.proveedor import ProveedorSimulado  # noqa: E402
from agentes.redactor_base_trabajo import Trabajador  # noqa: E402
from _redactor_perfil_prueba import MARCA, PAQUETE, PERFIL, PLAN, registrar_agente_de_prueba, salida  # noqa: E402
from test_agentes_filas_dict import DbDict  # noqa: E402

MODELO = "claude-sonnet-5-5"


@pytest.fixture(autouse=True)
def _agente(monkeypatch):
    registrar_agente_de_prueba(monkeypatch)


class Mundo:
    def __init__(self, ruta, guion, *, consentimiento=None, tipo_habilitado=None, perfiles_de="prueba", proyectos=("P1", "P2")):
        self.con = sqlite3.connect(ruta, timeout=30, isolation_level=None)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys = ON")
        self.db = DbDict(self.con)
        self.con.execute("CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, updated_at REAL)")
        for p in proyectos:
            self.con.execute("INSERT OR IGNORE INTO projects (id, updated_at) VALUES (?, 1.0)", (p,))
        for m in (bitacora, mapeador_almacen, lector_documentos, lector_lecturas):
            m.crear_tabla(self.con)
        ba.crear_tablas(self.con)
        self.prov = ProveedorSimulado(guion)
        self.consentimiento = list(consentimiento) if consentimiento is not None else None
        self.eventos = []
        kw = {} if perfiles_de is None else {"perfiles_de": (lambda t: PERFIL) if perfiles_de == "prueba" else perfiles_de}
        self.t = Trabajador(lambda: self.db, lambda: None, lambda: self.prov,
                            lambda db, u, accion, pid, texto: self.eventos.append((accion, pid, texto)) or True,
                            lambda db, pid, tipo: {"ok": True, "faltantes": [], "avisos": [], "paquete": PAQUETE},
                            lambda db, pid: self.consentimiento.pop(0) if self.consentimiento else True,
                            tipo_habilitado=tipo_habilitado, **kw)

    def crear(self, tipo="HLRA", proyecto="P1", clave=None, plan=None, techo=5.0):
        self.tid = ba.crear(self.db, proyecto, tipo=tipo, clave=clave or f"c{tipo}{proyecto}", huella_fuentes=fu.huella_paquete(PAQUETE),
                            modo="nuevo", base_rev=None, modelo=MODELO, versiones=PERFIL.versiones_vigentes(), plan=plan or PLAN,
                            estimado_usd=0.1, techo_usd=techo, usuario="adm")
        return self.tid

    def en_curso(self, **kw):
        self.crear(**kw)
        t = ba.tomar_siguiente(self.db, self.t._duenio)
        assert t is not None and t["id"] == self.tid
        return t

    def n(self, tabla):
        return self.con.execute(f"SELECT COUNT(*) AS n FROM {tabla}").fetchone()["n"]


@pytest.fixture
def tmp(tmp_path):
    return str(tmp_path / "rbt.db")


def test_un_trabajo_de_otro_tipo_usa_su_perfil(tmp):
    m = Mundo(tmp, [salida()])
    assert m.t.ejecutar(m.en_curso()) == "listo"
    assert m.prov.sistemas == ["Sistema de prueba HLRA"] and "HLRA de prueba" in m.prov.usuarios[0]
    (f,) = ba.filas_de(m.db, m.tid)
    assert f["tipo"] == "HLRA" and f["campos"] == {"impacto": "alto"} and f["estado"] == "propuesto"
    t = ba.obtener(m.db, "P1", m.tid)
    assert t["tipo"] == "HLRA" and t["estado"] == "listo" and t["tandas_hechas"] == 1 and t["progreso"][0]["requisitos"] == 1


def test_guarda_la_propuesta_a_nivel_documento(tmp):
    m = Mundo(tmp, [salida(s=3)])
    m.t.ejecutar(m.en_curso())
    assert ba.obtener(m.db, "P1", m.tid)["propuesta_doc"] == {"S": {"valor": 3}}


def test_tipo_apagado_no_gasta(tmp):
    m = Mundo(tmp, [salida()], tipo_habilitado=lambda t: False)
    assert m.t.ejecutar(m.en_curso()) == "error"
    t = ba.obtener(m.db, "P1", m.tid)
    assert t["estado"] == "error" and t["error_codigo"] == "apagado"
    assert m.prov.llamadas == 0 and m.n("redactor_reservas") == 0 and m.n("agent_runs") == 0


def test_tipo_no_registrado_cierra_en_error_sin_gastar(tmp):
    redactor_perfiles.olvidar("FRS")
    m = Mundo(tmp, [salida()], perfiles_de=None)
    assert m.t.ejecutar(m.en_curso(tipo="FRS")) == "error"
    t = ba.obtener(m.db, "P1", m.tid)
    assert t["estado"] == "error" and t["error_codigo"] == "interno" and m.prov.llamadas == 0 and m.n("redactor_reservas") == 0


def test_una_reserva_en_curso_serializa_dos_tipos(tmp):
    m = Mundo(tmp, [salida()])
    a = m.crear(tipo="URS", proyecto="P1")
    b = m.crear(tipo="HLRA", proyecto="P2")
    primero = ba.tomar_siguiente(m.db, "d")
    assert primero["id"] == a
    assert ba.tomar_siguiente(m.db, "d") is None                  # mientras el primero esta en curso no entrega el segundo
    assert ba.finalizar(m.db, a, estado="listo", error_codigo=None, gastado_usd=0, duenio="d")
    assert ba.tomar_siguiente(m.db, "d")["id"] == b


def test_reanudar_no_repite_tandas_hechas_en_otro_tipo(tmp):
    plan = [{**PLAN[0], "id": "T01"}, {**PLAN[0], "id": "T02"}]
    m = Mundo(tmp, [salida(("Primera funcion de prueba hecha",)), {"_error": "limite"}, salida(("Segunda funcion de prueba hecha",))])
    assert m.t.ejecutar(m.en_curso(plan=plan)) == "parcial"
    assert ba.obtener(m.db, "P1", m.tid)["error_codigo"] == "limite"
    assert ba.reencolar(m.db, "P1", m.tid, "adm", 5.0)
    assert m.t.procesar_cola() == 1
    assert ba.obtener(m.db, "P1", m.tid)["estado"] == "listo" and m.prov.llamadas == 3
    claves = [r["clave"].split(":")[1] for r in m.con.execute("SELECT clave FROM redactor_reservas").fetchall()]
    assert sorted(claves) == ["T01", "T02", "T02"]            # T01 no se volvio a cobrar
    assert len(ba.filas_de(m.db, m.tid)) == 2


def test_consentimiento_retirado_frena_antes_de_la_tanda(tmp):
    plan = [{**PLAN[0], "id": "T01"}, {**PLAN[0], "id": "T02"}]
    m = Mundo(tmp, [salida(), salida()], consentimiento=[True, True, True, False])
    assert m.t.ejecutar(m.en_curso(plan=plan)) == "parcial" and m.prov.llamadas == 1
    assert ba.obtener(m.db, "P1", m.tid)["error_codigo"] == "sin_consentimiento"


def test_la_auditoria_de_urs_conserva_sus_acciones(tmp):
    from agentes import redactor_perfil_urs
    m = Mundo(tmp, [salida()])
    m.t.ejecutar(m.en_curso())
    assert [e[0] for e in m.eventos] == ["redactor_hlra_marcha", "redactor_hlra_fin"]
    assert redactor_perfil_urs.PERFIL.agente == "redactor_urs"           # el trabajador de URS usa f"{agente}_marcha": redactor_urs_marcha


def test_sin_texto_libre_en_logs_ni_auditoria(tmp, capsys):
    m = Mundo(tmp, [salida((f"Funcion con la {MARCA} adentro",))])
    m.t.ejecutar(m.en_curso())
    fuera = capsys.readouterr()
    assert MARCA not in fuera.out and MARCA not in fuera.err
    assert all(MARCA not in e[2] for e in m.eventos)
    assert MARCA not in str(m.con.execute("SELECT salida_json FROM agent_runs").fetchall()[0][0]) if m.n("agent_runs") else True


def test_un_error_del_perfil_cierra_el_trabajo_sin_filtrar_texto(tmp, capsys):
    """campos_de_item que falla: error interno con el nombre de la clase, nunca el texto."""
    from agentes.redactor_base_perfil import ErrorPerfil
    import dataclasses

    def malo(item):
        raise ErrorPerfil("campos")
    p = dataclasses.replace(PERFIL, campos_de_item=malo)
    m = Mundo(tmp, [salida((f"Funcion con la {MARCA} adentro",))], perfiles_de=lambda t: p)
    assert m.t.ejecutar(m.en_curso()) in ("error", "parcial")
    t = ba.obtener(m.db, "P1", m.tid)
    assert t["estado"] in ("error", "parcial") and t["error_codigo"] == "interno"
    assert MARCA not in capsys.readouterr().out
    assert m.n("redactor_reservas") == 1 and m.con.execute("SELECT estado FROM redactor_reservas").fetchone()["estado"] in ("lista", "fallida")


def _reserva_de_la_tanda():
    return lector_lecturas.techo_usd(PERFIL.agente, MODELO, len(PERFIL.mensaje_usuario(PLAN[0], PAQUETE)))


def test_el_tope_del_trabajo_se_compara_sin_redondear(tmp):
    """Lo confirmado como maximo no se pasa ni por una fraccion: con el maximo exacto corre; un pelo por debajo, no gasta."""
    reserva = _reserva_de_la_tanda()
    m = Mundo(tmp, [salida()])
    assert m.t.ejecutar(m.en_curso(techo=reserva)) == "listo" and m.prov.llamadas == 1
    m = Mundo(str(tmp) + "2", [salida()])
    assert m.t.ejecutar(m.en_curso(techo=reserva - 1e-7)) == "tope"       # antes (redondeo a 4 decimales y margen de 1e-6) pasaba
    t = ba.obtener(m.db, "P1", m.tid)
    assert t["estado"] == "tope" and t["error_codigo"] == "maximo" and m.prov.llamadas == 0 and m.n("redactor_reservas") == 0


def test_el_maximo_confirmado_se_redondea_hacia_arriba():
    from agentes import redactor_base_modelo as bm
    assert bm.redondear_arriba(0.12341) == 0.1235 and bm.redondear_arriba(0.1234) == 0.1234 and bm.redondear_arriba(0.12340000000001) == 0.1234
    assert bm.redondear_arriba(0.0) == 0.0 and bm.redondear_arriba(1.00001) == 1.0001
    # un valor apenas por encima de un escalon (4e-7 de escalon) sube al siguiente: nunca queda por debajo de lo que puede costar
    assert bm.redondear_arriba(0.12340004) == 0.1235 and bm.redondear_arriba(0.12340000004) == 0.1235 and bm.redondear_arriba(5.00000004) == 5.0001
    e = bm.estimar_generico(PERFIL, PAQUETE, PLAN, MODELO)
    bruto = sum(lector_lecturas.costos(PERFIL.agente, MODELO, len(PERFIL.mensaje_usuario(t, PAQUETE)))["techo_usd"] for t in PLAN)
    assert e["techo_usd"] >= bruto - 1e-9 and e["techo_usd"] - bruto < 0.0001 + 1e-9 and e["maximo_usd"] == e["techo_usd"]
    assert bm.estimar_generico(PERFIL, PAQUETE, PLAN, MODELO, saldo_usd=0.0)["maximo_usd"] == 0.0
