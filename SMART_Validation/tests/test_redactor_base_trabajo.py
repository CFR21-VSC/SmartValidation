"""Base comun de redactores, T3: trabajador y reservas genericos. Sin servidor: SQLite en archivo y proveedor SIMULADO."""
import os
import sqlite3
import sys
import time

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from agentes import bitacora, lector_documentos, lector_lecturas, mapeador_almacen, redactor_base_almacen as ba  # noqa: E402
from agentes import redactor_perfiles, redactor_urs_fuentes as fu  # noqa: E402
from agentes.proveedor import ProveedorSimulado  # noqa: E402
from agentes.redactor_base_trabajo import Trabajador  # noqa: E402
from _redactor_perfil_prueba import (MARCA, PAQUETE, PERFIL, PERFIL_VERIF, PLAN, registrar_agente_de_prueba, salida, sostenido,  # noqa: E402
                                     verificacion)
from test_agentes_filas_dict import DbDict  # noqa: E402

MODELO = "claude-sonnet-5-5"


@pytest.fixture(autouse=True)
def _agente(monkeypatch):
    registrar_agente_de_prueba(monkeypatch)


class Mundo:
    def __init__(self, ruta, guion, *, consentimiento=None, tipo_habilitado=None, perfiles_de="prueba", proyectos=("P1", "P2"), **extra):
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
                            tipo_habilitado=tipo_habilitado, **kw, **extra)

    def crear(self, tipo="HLRA", proyecto="P1", clave=None, plan=None, techo=5.0, verifica=False):
        versiones = {**PERFIL.versiones_vigentes(), **({"verificador": {"instrucciones": "x"}} if verifica else {})}
        self.tid = ba.crear(self.db, proyecto, tipo=tipo, clave=clave or f"c{tipo}{proyecto}", huella_fuentes=fu.huella_paquete(PAQUETE),
                            modo="nuevo", base_rev=None, modelo=MODELO, versiones=versiones, plan=plan or PLAN,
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


# ── Segunda lectura (fase de verificacion despues de las tandas) ──────────────────────────────────────────────────────────────

import dataclasses  # noqa: E402

from agentes import gasto_proyecto  # noqa: E402

DOS = ("Funcion critica numero uno de prueba", "Funcion critica numero dos de prueba")


def mundo_v(tmp, guion, *, habilitada=lambda tipo: True, perfil=PERFIL_VERIF, **kw):
    return Mundo(tmp, guion, perfiles_de=lambda t: perfil, verificacion_habilitada=habilitada, **kw)


def verifs(m):
    return {f["texto"]: f["confirmado"].get("_verif") for f in ba.filas_de(m.db, m.tid)}


def test_verifica_despues_de_las_tandas_y_cierra_reserva(tmp):
    m = mundo_v(tmp, [salida(DOS), verificacion(("i01", "sostenido", "ninguno", ()), ("i02", "parcial", "valor_distinto", ("numero dos",)))])
    assert m.t.ejecutar(m.en_curso(verifica=True)) == "listo"
    assert m.prov.llamadas == 2 and "<lote>" in m.prov.usuarios[1] and DOS[0] in m.prov.usuarios[1]
    assert m.prov.sistemas[1].startswith("Sos") or m.prov.sistemas[1] != m.prov.sistemas[0]          # otra instruccion: la del verificador
    v = verifs(m)
    assert v[DOS[0]]["v"] == "sostenido" and v[DOS[1]]["v"] == "parcial" and v[DOS[1]]["f"] == [[DOS[1].index("numero dos"), DOS[1].index("numero dos") + 10]]
    assert len(v[DOS[1]]["th"]) == 16 and v[DOS[1]]["vv"] == ba.VERSION_VERIFICADOR
    claves = sorted(r["clave"].split(":", 1)[1] for r in m.con.execute("SELECT clave FROM redactor_reservas").fetchall())
    assert claves == ["T01:1", "V1:1"]
    assert {r["estado"] for r in m.con.execute("SELECT estado FROM redactor_reservas").fetchall()} == {"lista"}
    assert ba.reservas_abiertas(m.db, "P1", m.tid) == []
    t = ba.obtener(m.db, "P1", m.tid)
    assert t["estado"] == "listo" and t["tandas_hechas"] == 1 and t["progreso"][-1]["tanda"] == "VERIF" and t["progreso"][-1]["resultado"] == "verificado"
    assert t["progreso"][-1]["lotes"] == 1 and t["progreso"][-1]["causas"] == {}
    assert [e[0] for e in m.eventos] == ["redactor_hlra_marcha", "redactor_hlra_verificacion", "redactor_hlra_fin"]
    assert m.con.execute("SELECT COUNT(*) AS n FROM agent_runs WHERE agente = 'verificador'").fetchone()["n"] == 1
    assert ba.resumen_verificacion(ba.filas_de(m.db, m.tid))["parcial"] == 1


def test_un_no_sostenido_se_descarta_y_la_fase_no_toca_lo_demas(tmp):
    m = mundo_v(tmp, [salida(DOS), verificacion(("i01", "no_sostenido", "contradice_la_fuente", ()), ("i02", "sostenido", "ninguno", ()))])
    assert m.t.ejecutar(m.en_curso(verifica=True)) == "listo"
    por = {f["texto"]: f for f in ba.filas_de(m.db, m.tid)}
    assert por[DOS[0]]["estado"] == "descartado" and por[DOS[0]]["decidido_por"] == "segunda_lectura" and por[DOS[1]]["estado"] == "propuesto"


def test_gasto_total_suma_la_verificacion(tmp):
    m = mundo_v(tmp, [salida(DOS), sostenido("i01", "i02")])
    m.t.ejecutar(m.en_curso(verifica=True))
    t = ba.obtener(m.db, "P1", m.tid)
    runs = m.con.execute("SELECT agente, costo_usd FROM agent_runs ORDER BY agente").fetchall()
    assert [r["agente"] for r in runs] == ["redactor_hlra", "verificador"] and all(r["costo_usd"] > 0 for r in runs)
    assert t["gastado_usd"] == pytest.approx(sum(r["costo_usd"] for r in runs))
    assert gasto_proyecto.gasto_total(m.db, "P1")["gastado_usd"] == pytest.approx(t["gastado_usd"])      # nada se cuenta dos veces
    assert gasto_proyecto.gasto_total(m.db, "P1")["reservado_usd"] == 0


def test_tope_deja_sin_verificar_y_trabajo_listo(tmp):
    reserva = _reserva_de_la_tanda()
    m = mundo_v(tmp, [salida(DOS)])
    assert m.t.ejecutar(m.en_curso(verifica=True, techo=reserva)) == "listo"          # entra la redaccion y no la verificacion
    assert m.prov.llamadas == 1 and m.n("redactor_reservas") == 1
    v = verifs(m)
    assert {x["v"] for x in v.values()} == {"sin_verificar"} and {x["c"] for x in v.values()} == {"tope"}
    t = ba.obtener(m.db, "P1", m.tid)
    assert t["estado"] == "listo" and t["error_codigo"] is None and t["progreso"][-1]["causas"] == {"tope": 2} and t["progreso"][-1]["resultado"] == "parcial"
    assert ba.resumen_verificacion(ba.filas_de(m.db, m.tid))["sin_verificar"] == 2


def test_error_proveedor_cobra_reserva_y_sin_verificar(tmp):
    m = mundo_v(tmp, [salida(DOS), {"_error": "conexion"}])
    assert m.t.ejecutar(m.en_curso(verifica=True)) == "listo"
    r = m.con.execute("SELECT estado, reserva_usd, costo_usd FROM redactor_reservas WHERE clave LIKE '%:V1:%'").fetchone()
    assert r["estado"] == "fallida" and r["costo_usd"] == pytest.approx(r["reserva_usd"])        # sin uso informado: se cobra la reserva
    assert {x["c"] for x in verifs(m).values()} == {"error_proveedor"}
    assert ba.reservas_abiertas(m.db, "P1", m.tid) == []
    assert ba.obtener(m.db, "P1", m.tid)["gastado_usd"] > r["reserva_usd"]


def test_un_error_del_proveedor_corta_la_fase_sin_seguir_pagando(tmp):
    textos = tuple(f"Funcion critica numero {k} de prueba" for k in range(1, 17))      # dos lotes
    m = mundo_v(tmp, [salida(textos), {"_error": "conexion"}])
    assert m.t.ejecutar(m.en_curso(verifica=True)) == "listo" and m.prov.llamadas == 2
    assert {x["c"] for x in verifs(m).values()} == {"error_proveedor"} and len(verifs(m)) == 16


def test_respuesta_invalida_un_reintento_y_sin_verificar(tmp):
    m = mundo_v(tmp, [salida(DOS), "esto no es json", "tampoco"])
    assert m.t.ejecutar(m.en_curso(verifica=True)) == "listo"
    assert m.prov.llamadas == 3                                 # redaccion + verificacion + UN reintento
    assert {x["c"] for x in verifs(m).values()} == {"respuesta_invalida"} and all(x["v"] == "sin_verificar" for x in verifs(m).values())


def test_un_item_sin_fuentes_o_demasiado_largo_queda_sin_verificar_a_la_vista(tmp):
    import agentes.redactor_base_perfil as bp
    largo = "Funcion " + "x" * 2100

    def items(filas, paquete):
        return [{"fila_id": f["id"], "texto": f["texto"], "fuentes": [] if "numero uno" in f["texto"] else ["Fuente de prueba"]} for f in filas]
    perfil = dataclasses.replace(PERFIL_VERIF, verificacion=bp.Verificacion(agente="HLRA", clases=("funcion",), items=items))
    m = mundo_v(tmp, [salida((DOS[0], DOS[1], largo)), sostenido("i01")], perfil=perfil)
    assert m.t.ejecutar(m.en_curso(verifica=True)) == "listo"
    v = verifs(m)
    assert v[DOS[0]]["c"] == "lote_invalido" and v[largo]["c"] == "lote_invalido" and v[DOS[1]]["v"] == "sostenido"
    assert m.prov.llamadas == 2


def test_interruptor_apagado_a_mitad_marca_apagado(tmp):
    m = mundo_v(tmp, [salida(DOS)], habilitada=lambda tipo: False)
    assert m.t.ejecutar(m.en_curso(verifica=True)) == "listo"
    assert m.prov.llamadas == 1 and m.n("redactor_reservas") == 1
    assert {x["c"] for x in verifs(m).values()} == {"apagado"} and all(x["v"] != "sostenido" for x in verifs(m).values())


def test_interruptor_apagado_deja_todo_igual_que_antes(tmp):
    """Sin la clave `verificador` del trabajo (o con el tipo sin declaracion) la ejecucion es la de siempre."""
    m = mundo_v(tmp, [salida(DOS)])
    assert m.t.ejecutar(m.en_curso(verifica=False)) == "listo"
    assert m.prov.llamadas == 1 and all(f["confirmado"] == {} for f in ba.filas_de(m.db, m.tid))
    assert [e[0] for e in m.eventos] == ["redactor_hlra_marcha", "redactor_hlra_fin"] and all(p["tanda"] != "VERIF" for p in ba.obtener(m.db, "P1", m.tid)["progreso"])
    m2 = Mundo(str(tmp) + "2", [salida(DOS)], verificacion_habilitada=lambda tipo: True)       # el perfil de prueba no declara verificacion
    assert m2.t.ejecutar(m2.en_curso(verifica=True)) == "listo" and m2.prov.llamadas == 1
    assert all(f["confirmado"] == {} for f in ba.filas_de(m2.db, m2.tid))
    m3 = Mundo(str(tmp) + "3", [salida(DOS)], perfiles_de=lambda t: PERFIL_VERIF)            # el interruptor por defecto del trabajador esta apagado
    assert m3.t.ejecutar(m3.en_curso(verifica=True)) == "listo" and m3.prov.llamadas == 1
    assert {x["c"] for x in verifs(m3).values()} == {"apagado"}


def test_no_repesca_en_pasada_solo_verificar(tmp):
    llamadas = []
    perfil = dataclasses.replace(PERFIL_VERIF, repesca=lambda filas, paquete, tandas: llamadas.append(1) or [])
    reserva = _reserva_de_la_tanda()
    m = mundo_v(tmp, [salida(DOS), sostenido("i01", "i02")], perfil=perfil)
    tid = m.crear(verifica=True, techo=reserva)           # solo entra la redaccion: la verificacion queda sin hacer
    t = ba.tomar_siguiente(m.db, m.t._duenio)
    assert m.t.ejecutar(t) == "listo" and len(llamadas) == 1 and m.prov.llamadas == 1
    assert {x["c"] for x in verifs(m).values()} == {"tope"}
    # «verificar lo pendiente»: reencola desde listo con un maximo mayor; solo verifica (ni repesca ni redaccion)
    assert ba.reencolar(m.db, "P1", tid, "adm", 5.0, desde=("listo",))
    assert m.t.procesar_cola() == 1
    assert len(llamadas) == 1 and m.prov.llamadas == 2 and "<lote>" in m.prov.usuarios[1]
    v = verifs(m)
    assert {x["v"] for x in v.values()} == {"sostenido"} and all("c" not in x for x in v.values())
    t = ba.obtener(m.db, "P1", tid)
    assert t["estado"] == "listo" and t["tandas_hechas"] == 1 and [p["tanda"] for p in t["progreso"]] == ["T01", "VERIF", "VERIF"]
    assert len(ba.filas_de(m.db, tid)) == 2                          # no se duplico nada


def test_una_pasada_de_verificar_no_vuelve_a_verificar_lo_ya_verificado(tmp):
    m = mundo_v(tmp, [salida(DOS), sostenido("i01", "i02")])
    tid = m.crear(verifica=True)
    assert m.t.ejecutar(ba.tomar_siguiente(m.db, m.t._duenio)) == "listo"
    assert ba.reencolar(m.db, "P1", tid, "adm", 5.0, desde=("listo",))
    assert m.t.procesar_cola() == 1 and m.prov.llamadas == 2          # nada pendiente: no llama


def test_cancelar_entre_lotes_deja_pendientes(tmp):
    textos = tuple(f"Funcion critica numero {k} de prueba" for k in range(1, 17))      # 15 + 1
    m = mundo_v(tmp, [salida(textos), sostenido(*[f"i{k:02d}" for k in range(1, 16)]), sostenido("i01")])
    tid = m.crear(verifica=True)
    original = m.t._verificar_lote

    def cancelando(lote, prov, **kw):
        r = original(lote, prov, **kw)
        ba.pedir_cancelacion(m.db, "P1", tid)           # la persona cancela mientras corre el primer lote
        return r
    m.t._verificar_lote = cancelando
    assert m.t.ejecutar(ba.tomar_siguiente(m.db, m.t._duenio)) == "cancelado"
    assert m.prov.llamadas == 2                          # redaccion + un solo lote
    v = verifs(m)
    assert sum(1 for x in v.values() if x) == 15 and sum(1 for x in v.values() if x is None) == 1      # el que falto queda sin veredicto
    assert ba.reservas_abiertas(m.db, "P1", tid) == []


@pytest.mark.parametrize("secuencia", [[True, True, False], [True, True, True, False]])      # antes de pedir lugar y despues de tenerlo
def test_consentimiento_retirado_corta_la_verificacion(tmp, secuencia):
    m = mundo_v(tmp, [salida(DOS)], consentimiento=secuencia)
    assert m.t.ejecutar(m.en_curso(verifica=True)) == "listo" and m.prov.llamadas == 1
    assert {x["c"] for x in verifs(m).values()} == {"sin_consentimiento"}


def test_el_tope_del_proyecto_al_reservar_deja_sin_verificar(tmp, monkeypatch):
    m = mundo_v(tmp, [salida(DOS), sostenido("i01", "i02")])
    tid = m.crear(verifica=True)
    original, llamadas = lector_lecturas.tope_usd, []
    monkeypatch.setattr(lector_lecturas, "tope_usd", lambda: original() if not llamadas.append(1) and len(llamadas) == 1 else 1e-7)      # alcanza para redactar, no para verificar
    assert m.t.ejecutar(ba.tomar_siguiente(m.db, m.t._duenio)) == "listo" and m.prov.llamadas == 1
    assert {x["c"] for x in verifs(m).values()} == {"tope"}
    assert ba.reservas_abiertas(m.db, "P1", tid) == [] and m.n("redactor_reservas") == 1


def test_sin_texto_libre_en_la_segunda_lectura(tmp, capsys):
    perfil = dataclasses.replace(PERFIL_VERIF, verificacion=dataclasses.replace(
        PERFIL_VERIF.verificacion, items=lambda filas, paquete: [{"fila_id": f["id"], "texto": f["texto"], "fuentes": [f"FUENTE con {MARCA}"]} for f in filas]))
    m = mundo_v(tmp, [salida((f"Funcion con la {MARCA} adentro", "Otra funcion de prueba larga")),
                      verificacion(("i01", "parcial", "valor_distinto", (MARCA,)), ("i02", "sostenido", "ninguno", ()))], perfil=perfil)
    assert m.t.ejecutar(m.en_curso(verifica=True)) == "listo"
    fuera = capsys.readouterr()
    assert MARCA not in fuera.out and MARCA not in fuera.err
    assert all(MARCA not in e[2] for e in m.eventos)
    for r in m.con.execute("SELECT * FROM agent_runs").fetchall():
        assert MARCA not in " ".join(str(x) for x in tuple(r))
    for tabla in ("redactor_reservas", "redactor_trabajos"):
        assert all(MARCA not in " ".join(str(x) for x in tuple(r)) for r in m.con.execute(f"SELECT * FROM {tabla}").fetchall())
    v = verifs(m)
    assert MARCA not in str(list(v.values()))               # el veredicto guarda desplazamientos, no el fragmento


def perfil_con_preguntas():
    return dataclasses.replace(PERFIL_VERIF, verificacion=dataclasses.replace(PERFIL_VERIF.verificacion, es_inferida=lambda item, paquete: "numero uno" in item["texto"]))


def test_con_la_segunda_lectura_encendida_la_brecha_inferida_nace_con_su_pregunta(tmp):
    m = mundo_v(tmp, [salida(DOS), sostenido("i01", "i02")], perfil=perfil_con_preguntas())
    assert m.t.ejecutar(m.en_curso(verifica=True)) == "listo"
    por = {f["texto"]: f for f in ba.filas_de(m.db, m.tid)}
    assert por[DOS[0]]["confirmado"]["_pregunta"] == {"inf": True} and "_pregunta" not in por[DOS[1]]["confirmado"]


def test_apagada_o_sin_clave_no_se_escribe_ninguna_marca(tmp):
    m = mundo_v(tmp, [salida(DOS)], perfil=perfil_con_preguntas(), habilitada=lambda tipo: False)
    assert m.t.ejecutar(m.en_curso(verifica=True)) == "listo"
    assert all("_pregunta" not in f["confirmado"] for f in ba.filas_de(m.db, m.tid))
    m2 = mundo_v(str(tmp) + "2", [salida(DOS)], perfil=perfil_con_preguntas())
    assert m2.t.ejecutar(m2.en_curso(verifica=False)) == "listo"
    assert all(f["confirmado"] == {} for f in ba.filas_de(m2.db, m2.tid))


def test_un_fallo_de_es_inferida_pregunta_por_las_brechas(tmp):
    def roto(item, paquete):
        raise RuntimeError("x")
    from agentes.redactor_base_trabajo import Trabajador
    assert Trabajador._marcas_de(dataclasses.replace(PERFIL_VERIF, verificacion=dataclasses.replace(PERFIL_VERIF.verificacion, es_inferida=roto)),
                                 {"clase": "brecha"}, {}) == {"_pregunta": {"inf": True}}
    assert Trabajador._marcas_de(dataclasses.replace(PERFIL_VERIF, verificacion=dataclasses.replace(PERFIL_VERIF.verificacion, es_inferida=roto)),
                                 {"clase": "funcion"}, {}) == {}


# ── Una pasada que solo verifica nunca degrada un trabajo listo (cancelar, error, apagado, reinicio) ───────────────────────────────

def _listo_con_decision(tmp, guion=None, **kw):
    """Un trabajo listo con la redaccion hecha, sin segunda lectura (no alcanzo el maximo) y con una decision de la persona ya tomada."""
    m = mundo_v(tmp, guion if guion is not None else [salida(DOS)], **kw)
    tid = m.crear(verifica=True, techo=_reserva_de_la_tanda())
    assert m.t.ejecutar(ba.tomar_siguiente(m.db, m.t._duenio)) == "listo"
    fila = ba.filas_de(m.db, tid)[0]
    assert ba.decidir(m.db, PERFIL_VERIF, "P1", tid, [fila["id"]], {"decision": "aceptar", "confirmar": {"S": 3}}, "adm") == 1
    return m, tid, fila["id"]


def _reencolar_y_correr(m, tid):
    assert ba.reencolar(m.db, "P1", tid, "adm", 5.0, desde=("listo",))
    return m.t.procesar_cola()


def _sigue_listo_con_su_decision(m, tid, fila_id):
    t = ba.obtener(m.db, "P1", tid)
    assert t["estado"] == "listo" and t["tandas_hechas"] == 1 and t["guardado_en"] is None
    f = next(x for x in ba.filas_de(m.db, tid) if x["id"] == fila_id)
    assert f["estado"] == "aceptado" and f["confirmado"]["S"] == 3 and f["decidido_por"] == "adm"
    assert len(ba.filas_de(m.db, tid)) == 2


def test_i2_cancelar_una_pasada_de_solo_verificar_deja_el_trabajo_listo(tmp):
    m, tid, fid = _listo_con_decision(tmp, [salida(DOS), sostenido("i01", "i02")])
    original = m.t._verificar_lote

    def cancelando(lote, prov, **kw):
        r = original(lote, prov, **kw)
        ba.pedir_cancelacion(m.db, "P1", tid)
        return r
    m.t._verificar_lote = cancelando
    assert _reencolar_y_correr(m, tid) == 1
    _sigue_listo_con_su_decision(m, tid, fid)
    assert ba.reservas_abiertas(m.db, "P1", tid) == []


def test_i2_cancelar_antes_del_primer_lote_tambien_queda_listo(tmp):
    m, tid, fid = _listo_con_decision(tmp)
    assert ba.reencolar(m.db, "P1", tid, "adm", 5.0, desde=("listo",))
    t = ba.tomar_siguiente(m.db, m.t._duenio)
    assert ba.pedir_cancelacion(m.db, "P1", tid) == "cancelando"
    assert m.t.ejecutar(t) == "listo"
    _sigue_listo_con_su_decision(m, tid, fid)


def test_i2_tipo_apagado_sin_proveedor_o_error_interno_dejan_el_trabajo_listo(tmp):
    for k, falla in enumerate(("tipo", "proveedor", "interno")):
        m, tid, fid = _listo_con_decision(f"{tmp}{k}")
        if falla == "tipo":
            m.t._tipo_habilitado = lambda tipo: False
        elif falla == "proveedor":
            def sin_proveedor():
                raise RuntimeError("sin clave")
            m.t._crear_proveedor = sin_proveedor
        else:
            def roto(*a, **kw):
                raise RuntimeError("falla del perfil")
            m.t._armar_lote = roto
        assert _reencolar_y_correr(m, tid) == 1, falla
        _sigue_listo_con_su_decision(m, tid, fid)
        assert ba.obtener(m.db, "P1", tid)["error_codigo"] is None


def test_i2_el_interruptor_apagado_a_mitad_deja_listo_y_lo_no_verificado_reintentable(tmp):
    m, tid, fid = _listo_con_decision(tmp, habilitada=lambda tipo: False)
    assert _reencolar_y_correr(m, tid) == 1
    _sigue_listo_con_su_decision(m, tid, fid)
    assert {x["c"] for x in verifs(m).values()} == {"apagado"}


def test_i2_reinicio_o_colgado_de_una_pasada_de_solo_verificar_vuelven_a_listo_y_de_una_redaccion_a_parcial(tmp):
    m, tid, fid = _listo_con_decision(tmp)
    assert ba.reencolar(m.db, "P1", tid, "adm", 5.0, desde=("listo",)) and ba.tomar_siguiente(m.db, m.t._duenio) is not None
    assert ba.recuperar_al_arrancar(m.db) == [(tid, "P1")]
    _sigue_listo_con_su_decision(m, tid, fid)
    assert ba.reencolar(m.db, "P1", tid, "adm", 5.0, desde=("listo",)) and ba.tomar_siguiente(m.db, m.t._duenio) is not None
    assert ba.vencer_colgados(m.db, time.time() + ba.VENCE_EN_CURSO_S + 5) == [(tid, "P1")]
    _sigue_listo_con_su_decision(m, tid, fid)
    # una redaccion a medias sigue siendo parcial (se puede continuar)
    m2 = mundo_v(f"{tmp}b", [salida(DOS)])
    t2 = m2.crear(verifica=True, plan=PLAN + [{**PLAN[0], "id": "T02"}])
    assert ba.tomar_siguiente(m2.db, m2.t._duenio)["id"] == t2
    ba.recuperar_al_arrancar(m2.db)
    assert ba.obtener(m2.db, "P1", t2)["estado"] == "parcial"


def test_i2_detener_la_verificacion_en_cola_deja_el_trabajo_listo(tmp):
    m, tid, fid = _listo_con_decision(tmp)
    assert ba.reencolar(m.db, "P1", tid, "adm", 5.0, desde=("listo",))
    assert ba.pedir_cancelacion(m.db, "P1", tid) == "detenido"
    _sigue_listo_con_su_decision(m, tid, fid)


# ── Segunda ronda ────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_r4_una_primera_corrida_que_se_rompe_despues_de_la_ultima_tanda_no_queda_listo(tmp):
    """Solo una pasada que viene de `listo` es «solo verificar»: una primera corrida que se rompe al verificar queda visible y reanudable."""
    m = mundo_v(tmp, [salida(DOS)])
    t = m.en_curso(verifica=True)

    def roto(*a, **kw):
        raise RuntimeError("falla del perfil")
    m.t._armar_lote = roto
    assert m.t.ejecutar(t) == "error"
    tr = ba.obtener(m.db, "P1", m.tid)
    assert tr["estado"] == "parcial" and tr["error_codigo"] == "interno" and tr["tandas_hechas"] == 1
    fines = [e for e in m.eventos if e[0].endswith("_fin")]
    assert len(fines) == 1 and "parcial" in fines[0][2] and "interno" in fines[0][2]
    assert ba.reencolar(m.db, "P1", m.tid, "adm", 5.0)          # reanudable


def test_r7_reanudar_con_una_tanda_pendiente_verifica_tambien_lo_aceptado_antes_y_nada_pasa_sin_veredicto(tmp):
    from agentes import redactor_base_autoverificar as av
    plan = [{**PLAN[0], "id": "T01"}, {**PLAN[0], "id": "T02"}]
    m = mundo_v(tmp, [salida(DOS), {"_error": "limite"}])
    tid = m.crear(verifica=True, plan=plan)
    assert m.t.ejecutar(ba.tomar_siguiente(m.db, m.t._duenio)) == "parcial"            # T02 queda de verdad sin redactar
    t = ba.obtener(m.db, "P1", tid)
    assert t["tandas_hechas"] == 1 and t["tandas_total"] == 2
    filas = ba.filas_de(m.db, tid)
    assert len(filas) == 2 and all("_verif" not in f["confirmado"] for f in filas)       # la fase de verificacion no corrio
    assert ba.decidir(m.db, PERFIL_VERIF, "P1", tid, [filas[0]["id"]], {"decision": "aceptar", "confirmar": {"S": 3}}, "adm") == 1
    clases = PERFIL_VERIF.verificacion.clases

    def hallazgos():
        return av.hallazgos_de_verificacion([f for f in ba.filas_de(m.db, tid)], clases)
    assert [h["donde"] for h in hallazgos()] == [filas[0]["id"]]                          # entra sin veredicto: el guardado lo frena
    m.prov._guion = [salida(("Tercera funcion critica de prueba",)), sostenido("i01", "i02", "i03")]
    assert ba.reencolar(m.db, "P1", tid, "adm", 5.0)                                      # reanudar
    assert m.t.procesar_cola() == 1
    t = ba.obtener(m.db, "P1", tid)
    assert t["estado"] == "listo" and t["tandas_hechas"] == 2
    todas = ba.filas_de(m.db, tid)
    assert len(todas) == 3 and all(f["confirmado"].get("_verif", {}).get("v") == "sostenido" for f in todas)     # tambien el aceptado antes
    aceptado = next(f for f in todas if f["id"] == filas[0]["id"])
    assert aceptado["estado"] == "aceptado" and hallazgos() == []
