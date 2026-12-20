"""Almacen del redactor de URS: un trabajo activo por proyecto, libro de reservas en el tope compartido, decisiones y borrado.

SQLite en archivo con filas dict (como el lector). Todo el texto es inventado."""
import os
import pathlib
import re
import sqlite3
import sys
import threading
import time

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import bitacora, gasto_proyecto, lector_documentos, lector_lecturas, mapeador_almacen, redactor_urs_almacen as al  # noqa: E402
from agentes.lector_lecturas import ErrorLectura  # noqa: E402
from test_agentes_filas_dict import DbDict  # noqa: E402

KW = dict(clave="k" * 64, huella_fuentes="h" * 64, modo="nuevo", base_rev=None, modelo="claude-sonnet-5-5",
          versiones={"instrucciones": {"version": "x"}}, plan=[{"id": "T01"}, {"id": "T02"}], estimado_usd=0.3, techo_usd=1.0, usuario="adm")
REQ = {"clase": "funcional", "grupo": "Muestras", "texto": "Registrar cada muestra con su código único de identificación.",
       "origenes": [{"tipo": "manual", "ref": "aaaaaaaa:0123456789abcdef"}], "tipo_propuesto": "M", "criticidad_propuesta": "ALTO",
       "criticidad_hlra": None, "tema": "ninguno", "nota_ref": "", "hlra_ref": ""}


@pytest.fixture
def con(tmp_path):
    c = sqlite3.connect(str(tmp_path / "ra.db"), timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    c.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, updated_at REAL)")
    for p in ("P1", "P2", "OTRO"):
        c.execute("INSERT INTO projects VALUES (?, 1.0)", (p,))
    bitacora.crear_tabla(c)
    mapeador_almacen.crear_tabla(c)
    lector_documentos.crear_tabla(c)
    lector_lecturas.crear_tabla(c)
    al.crear_tablas(c)
    yield c
    c.close()


@pytest.fixture
def db(con):
    return DbDict(con)


def sembrar_propuestas(db, n=3, proyecto="P1", **kw):
    """Un trabajo listo (detenido) con n propuestas; devuelve (trabajo_id, [ids de fila])."""
    tid = al.crear(db, proyecto, **{**KW, **kw})
    t = al.tomar_siguiente(db, "dueño")
    assert t["id"] == tid
    assert al.agregar_propuestas(db, tid, proyecto, "T01", [{**REQ, "texto": f"Registrar la muestra número {i} con su código."} for i in range(n)], "dueño")
    assert al.finalizar(db, tid, estado="listo", error_codigo=None, gastado_usd=0.1, duenio="dueño")
    return tid, [f["id"] for f in al.filas_de(db, tid)]


def test_un_solo_trabajo_activo_por_proyecto(db):
    al.crear(db, "P1", **KW)
    with pytest.raises(al.ErrorRedactor) as e:
        al.crear(db, "P1", **{**KW, "clave": "otra"})
    assert e.value.razon == "trabajo_en_curso" and e.value.estado == 409
    al.crear(db, "P2", **KW)                      # otro proyecto: sin conflicto


def test_el_libro_suma_al_tope_compartido_y_frena_a_los_otros_agentes(db):
    al.reservar(db, "P1", "t1", clave="t1:T01:1", reserva_usd=1.5, tope=2.0, usuario="adm")
    assert gasto_proyecto.gasto_total(db, "P1")["reservado_usd"] == 1.5
    with pytest.raises(ErrorLectura) as e:
        mapeador_almacen.reservar(db, "P1", clave="c" * 32, reserva_usd=1.0, tope=2.0, usuario="adm")
    assert e.value.razon == "tope_proyecto"


def test_el_libro_propio_tambien_respeta_lo_que_reservan_los_otros(db):
    mapeador_almacen.reservar(db, "P1", clave="c" * 32, reserva_usd=1.8, tope=2.0, usuario="adm")
    with pytest.raises(ErrorLectura) as e:
        al.reservar(db, "P1", "t1", clave="t1:T01:1", reserva_usd=0.5, tope=2.0, usuario="adm")
    assert e.value.razon == "tope_proyecto"


def test_cerrada_con_corrida_no_se_cuenta_dos_veces(db):
    r = al.reservar(db, "P1", "t1", clave="t1:T01:1", reserva_usd=0.5, tope=5, usuario="adm")
    al.cerrar_reserva(db, r, estado="lista", costo_usd=0.2, corrida_id="c" * 32)
    db.execute("INSERT INTO agent_runs (id, agente, project_id, costo_usd, creado_en) VALUES ('c'||substr(hex(randomblob(16)),1,31), 'redactor_urs', 'P1', 0.2, 'x')")
    assert abs(gasto_proyecto.gasto_total(db, "P1")["gastado_usd"] - 0.2) < 1e-9
    r2 = al.reservar(db, "P1", "t1", clave="t1:T02:1", reserva_usd=0.5, tope=5, usuario="adm")
    al.cerrar_reserva(db, r2, estado="lista", costo_usd=0.3, corrida_id=None)          # sin corrida: el costo solo esta en el libro
    assert abs(gasto_proyecto.gasto_total(db, "P1")["gastado_usd"] - 0.5) < 1e-9
    assert al.gasto(db, "P1") == {"gastado_usd": pytest.approx(0.3), "reservado_usd": 0.0}


def test_reserva_con_la_misma_clave_no_se_repite(db):
    r = al.reservar(db, "P1", "t1", clave="t1:T01:1", reserva_usd=0.1, tope=5, usuario="adm")
    al.cerrar_reserva(db, r, estado="fallida", costo_usd=0.1)
    with pytest.raises(al.ErrorRedactor) as e:
        al.reservar(db, "P1", "t1", clave="t1:T01:1", reserva_usd=0.1, tope=5, usuario="adm")
    assert e.value.razon == "reserva_repetida"


def test_una_sola_reserva_abierta_por_proyecto(db):
    al.reservar(db, "P1", "t1", clave="a", reserva_usd=0.1, tope=5, usuario="adm")
    with pytest.raises(al.ErrorRedactor) as e:
        al.reservar(db, "P1", "t1", clave="b", reserva_usd=0.1, tope=5, usuario="adm")
    assert e.value.razon == "reserva_en_curso"
    al.reservar(db, "P2", "t2", clave="a", reserva_usd=0.1, tope=5, usuario="adm")      # otro proyecto: sin conflicto


def test_reservas_vencidas_se_cierran_cobrando_la_reserva(db):
    ahora = time.time()
    r = al.reservar(db, "P1", "t1", clave="a", reserva_usd=0.4, tope=5, usuario="adm", ahora=ahora - 1000)
    barridas = []
    al.cerrar_reserva(db, al.reservar(db, "P1", "t1", clave="b", reserva_usd=0.1, tope=5, usuario="adm", barridas=barridas),
                      estado="lista", costo_usd=0.1)
    assert barridas == [(r, 0.4)]
    fila = db.execute("SELECT estado, costo_usd FROM redactor_urs_reservas WHERE id = ?", (r,)).fetchone()
    assert fila["estado"] == "fallida" and fila["costo_usd"] == 0.4


def test_reservas_de_tanda_numera_los_intentos(db):
    for n in (1, 2):
        r = al.reservar(db, "P1", "t1", clave=f"t1:T01:{n}", reserva_usd=0.1, tope=5, usuario="adm")
        al.cerrar_reserva(db, r, estado="fallida", costo_usd=0.1)
    assert al.reservas_de_tanda(db, "P1", "t1", "T01") == 2 and al.reservas_de_tanda(db, "P1", "t1", "T02") == 0


def test_guardar_exige_confirmacion_en_el_servidor(db):
    tid, ids = sembrar_propuestas(db, n=3)
    with pytest.raises(al.ErrorRedactor) as e:
        al.decidir(db, "P1", tid, ids[:1], {"decision": "aceptar"}, "adm")          # sin tipo ni criticidad
    assert e.value.razon == "falta_confirmar" and e.value.estado == 400
    assert al.pendientes_de_confirmar(db, tid) == {"sin_tipo": 3, "sin_criticidad": 3, "sin_decidir": 3}
    assert al.decidir(db, "P1", tid, ids, {"decision": "aceptar", "tipo": "M", "criticidad": "ALTO"}, "adm") == 3
    assert al.pendientes_de_confirmar(db, tid) == {"sin_tipo": 0, "sin_criticidad": 0, "sin_decidir": 0}


def test_confirmar_todo_o_nada_si_una_fila_no_tiene_confirmacion(db):
    tid, ids = sembrar_propuestas(db, n=2)
    al.decidir(db, "P1", tid, ids[:1], {"decision": "aceptar", "tipo": "D", "criticidad": "MEDIO"}, "adm")
    with pytest.raises(al.ErrorRedactor):
        al.decidir(db, "P1", tid, ids, {"decision": "aceptar"}, "adm")          # la segunda no tiene tipo ni criticidad
    estados = {f["id"]: f["estado"] for f in al.filas_de(db, tid)}
    assert estados[ids[0]] == "aceptado" and estados[ids[1]] == "propuesto"


def test_decidir_solo_toca_filas_del_trabajo_y_proyecto(db):
    tid, ids = sembrar_propuestas(db, n=2)
    assert al.decidir(db, "OTRO", tid, ids, {"decision": "descartar"}, "adm") == 0
    assert al.decidir(db, "P1", tid, ["0" * 32], {"decision": "descartar"}, "adm") == 0
    assert all(f["estado"] == "propuesto" for f in al.filas_de(db, tid))


def test_descartar_no_exige_confirmacion_y_sale_de_los_pendientes(db):
    tid, ids = sembrar_propuestas(db, n=2)
    assert al.decidir(db, "P1", tid, ids, {"decision": "descartar"}, "adm") == 2
    assert al.pendientes_de_confirmar(db, tid) == {"sin_tipo": 0, "sin_criticidad": 0, "sin_decidir": 0}


def test_fuera_de_alcance_exige_confirmacion_y_pendiente_la_borra(db):
    tid, ids = sembrar_propuestas(db, n=1)
    with pytest.raises(al.ErrorRedactor) as e:
        al.decidir(db, "P1", tid, ids, {"decision": "fuera_alcance"}, "adm")
    assert e.value.razon == "falta_confirmar"
    al.decidir(db, "P1", tid, ids, {"decision": "fuera_alcance", "tipo": "M", "criticidad": "CRITICO"}, "adm")
    f = al.filas_de(db, tid)[0]
    assert f["estado"] == "fuera_alcance" and f["tipo_confirmado"] == "M" and f["criticidad_confirmada"] == "CRITICO"
    al.decidir(db, "P1", tid, ids, {"decision": "pendiente"}, "adm")
    f = al.filas_de(db, tid)[0]
    assert f["estado"] == "propuesto" and f["tipo_confirmado"] is None and f["criticidad_confirmada"] is None


def test_editar_guarda_el_texto_en_una_sola_fila(db):
    tid, ids = sembrar_propuestas(db, n=2)
    datos = {"decision": "editar", "texto": "Registrar cada muestra con su código único y su fecha.", "tipo": "M", "criticidad": "ALTO"}
    with pytest.raises(al.ErrorRedactor) as e:
        al.decidir(db, "P1", tid, ids, datos, "adm")
    assert e.value.razon == "ids"
    assert al.decidir(db, "P1", tid, ids[:1], datos, "adm") == 1
    f = al.filas_de(db, tid)[0]
    assert f["estado"] == "editado" and f["texto"] == datos["texto"] and f["texto_original"] != datos["texto"]
    with pytest.raises(al.ErrorRedactor) as e:
        al.decidir(db, "P1", tid, ids[:1], {**datos, "texto": "corto"}, "adm")
    assert e.value.razon == "texto" and e.value.estado == 400


def test_aceptar_o_fuera_de_alcance_no_borra_el_texto_editado_y_pendiente_si(db):
    tid, ids = sembrar_propuestas(db, n=1)
    nuevo = "Registrar cada muestra con su código único y su fecha."
    al.decidir(db, "P1", tid, ids, {"decision": "editar", "texto": nuevo, "tipo": "M", "criticidad": "ALTO"}, "adm")
    for decision in ("aceptar", "fuera_alcance", "aceptar"):
        al.decidir(db, "P1", tid, ids, {"decision": decision}, "adm")
        f = al.filas_de(db, tid)[0]
        assert f["texto"] == nuevo and f["editado"] is True, decision
    al.decidir(db, "P1", tid, ids, {"decision": "pendiente"}, "adm")
    f = al.filas_de(db, tid)[0]
    assert f["editado"] is False and f["texto"] == f["texto_original"] and f["estado"] == "propuesto"


def test_decision_y_valores_cerrados(db):
    tid, ids = sembrar_propuestas(db, n=1)
    for datos in ({"decision": "borrar"}, {"decision": "aceptar", "tipo": "X", "criticidad": "ALTO"},
                  {"decision": "aceptar", "tipo": "M", "criticidad": "ENORME"}, {"decision": "aceptar", "extra": 1}):
        with pytest.raises(al.ErrorRedactor) as e:
            al.decidir(db, "P1", tid, ids, datos, "adm")
        assert e.value.estado == 400


def test_no_se_decide_con_el_trabajo_en_marcha_ni_ya_guardado(db):
    tid = al.crear(db, "P1", **KW)
    with pytest.raises(al.ErrorRedactor) as e:
        al.decidir(db, "P1", tid, ["0" * 32], {"decision": "descartar"}, "adm")
    assert e.value.razon == "en_marcha" and e.value.estado == 409
    al.pedir_cancelacion(db, "P1", tid)
    tid2, ids = sembrar_propuestas(db, n=1, proyecto="P2")
    al.decidir(db, "P2", tid2, ids, {"decision": "aceptar", "tipo": "M", "criticidad": "ALTO"}, "adm")
    assert al.marcar_guardado(db, tid2, rev=3, ids={ids[0]: "URS-001"}) is True
    with pytest.raises(al.ErrorRedactor) as e:
        al.decidir(db, "P2", tid2, ids, {"decision": "pendiente"}, "adm")
    assert e.value.razon == "ya_guardado"


def test_propuestas_de_un_trabajo_perdido_no_se_agregan(db):
    tid = al.crear(db, "P1", **KW)
    al.tomar_siguiente(db, "dueño")
    al.finalizar(db, tid, estado="cancelado", error_codigo=None, gastado_usd=0, duenio=None)
    assert al.agregar_propuestas(db, tid, "P1", "T01", [REQ], "dueño") is False
    tid2 = al.crear(db, "P1", **KW)
    al.tomar_siguiente(db, "dueño")
    assert al.agregar_propuestas(db, tid2, "P1", "T01", [REQ], "otro") is False          # no es el dueño
    assert al.agregar_propuestas(db, tid2, "P2", "T01", [REQ], "dueño") is False         # no es el proyecto


def test_agregar_de_nuevo_la_misma_tanda_reemplaza_lo_que_quedo_a_medias(db):
    tid = al.crear(db, "P1", **KW)
    al.tomar_siguiente(db, "dueño")
    al.agregar_propuestas(db, tid, "P1", "T01", [REQ, REQ], "dueño")
    al.agregar_propuestas(db, tid, "P1", "T01", [REQ], "dueño")
    assert len(al.filas_de(db, tid)) == 1


def test_propuesta_pagina_agrupa_y_cuenta(db):
    tid = al.crear(db, "P1", **KW)
    al.tomar_siguiente(db, "dueño")
    al.agregar_propuestas(db, tid, "P1", "T01", [REQ, REQ], "dueño")
    al.agregar_propuestas(db, tid, "P1", "T02", [{**REQ, "grupo": "Respaldo"}], "dueño")
    al.finalizar(db, tid, estado="listo", error_codigo=None, gastado_usd=0, duenio="dueño")
    p = al.propuesta(db, "P1", tid)
    assert p["total"] == 3 and [g["grupo"] for g in p["grupos"]] == ["Muestras", "Respaldo"] and p["grupos"][0]["pendientes"] == 2
    assert p["estados"]["propuesto"] == 3
    q = al.propuesta(db, "P1", tid, grupo="Respaldo", desde=0, limite=1)
    assert q["total_filtrado"] == 1 and len(q["filas"]) == 1 and q["filas"][0]["grupo"] == "Respaldo"
    assert al.propuesta(db, "OTRO", tid)["total"] == 0


def test_marcar_guardado_una_sola_vez(db):
    tid, ids = sembrar_propuestas(db, n=1)
    assert al.marcar_guardado(db, tid, rev=3, ids={ids[0]: "URS-001"}) is True and al.marcar_guardado(db, tid, rev=4, ids={}) is False
    t = al.obtener(db, "P1", tid)
    assert t["guardado_rev"] == 3 and t["guardado_en"] is not None and al.filas_de(db, tid)[0]["urs_id"] == "URS-001"


def test_tomar_siguiente_solo_uno_en_curso(db):
    a = al.crear(db, "P1", **KW)
    al.crear(db, "P2", **KW)
    assert al.tomar_siguiente(db, "x")["id"] == a and al.tomar_siguiente(db, "x") is None


def test_situacion_latido_y_avance_solo_del_dueno(db):
    tid = al.crear(db, "P1", **KW)
    al.tomar_siguiente(db, "yo")
    assert al.situacion(db, tid, "yo") == "sigo" and al.situacion(db, tid, "otro") == "perdido"
    assert al.latido(db, tid, "yo") is True and al.latido(db, tid, "otro") is False
    assert al.pedir_cancelacion(db, "P1", tid) == "cancelando" and al.situacion(db, tid, "yo") == "cancelar"
    assert al.guardar_avance(db, tid, tandas_hechas=1, gastado_usd=0.1, progreso=[{"tanda": "T01"}], descartados={"largo": 1}, duenio="otro") is False
    assert al.guardar_avance(db, tid, tandas_hechas=1, gastado_usd=0.1, progreso=[{"tanda": "T01"}], descartados={"largo": 1}, duenio="yo") is True
    t = al.obtener(db, "P1", tid)
    assert t["tandas_hechas"] == 1 and t["progreso"] == [{"tanda": "T01"}] and t["descartados"] == {"largo": 1}


def test_cancelar_en_cola_cancela_de_una_vez_y_reanudar_vuelve_a_la_cola(db):
    a = al.crear(db, "P1", **KW)
    assert al.pedir_cancelacion(db, "P1", a) == "cancelado" and al.pedir_cancelacion(db, "P1", a) is None
    b = al.crear(db, "P1", **{**KW, "clave": "otra"})
    al.tomar_siguiente(db, "yo")
    al.finalizar(db, b, estado="parcial", error_codigo="conexion", gastado_usd=0.1, duenio="yo")
    assert al.reencolar(db, "P1", b, "ana", 2.0) is True and al.obtener(db, "P1", b)["estado"] == "en_cola"
    assert al.obtener(db, "P1", b)["techo_usd"] == 2.0 and al.reencolar(db, "P1", b, "ana", 2.0) is False
    assert al.desencolar(db, "P1", b) is True and al.obtener(db, "P1", b)["estado"] == "parcial"


def test_un_trabajo_guardado_no_se_reanuda(db):
    tid, ids = sembrar_propuestas(db, n=1)
    al.decidir(db, "P1", tid, ids, {"decision": "aceptar", "tipo": "M", "criticidad": "ALTO"}, "adm")
    al.marcar_guardado(db, tid, rev=1, ids={})
    assert al.reencolar(db, "P1", tid, "ana", 1.0) is False         # estaba listo: no continuable de todos modos


def test_buscar_por_clave_y_obtener_con_id_invalido(db):
    a = al.crear(db, "P1", **KW)
    assert al.buscar_por_clave(db, "P1", KW["clave"], al.ACTIVOS)["id"] == a and al.buscar_por_clave(db, "P2", KW["clave"], al.ACTIVOS) is None
    assert al.obtener(db, "P1", "no-es-un-id") is None and al.obtener(db, "P2", a) is None


def test_recuperar_al_arrancar_pasa_a_parcial_y_cierra_reservas(db):
    tid = al.crear(db, "P1", **KW)
    al.tomar_siguiente(db, "yo")
    al.reservar(db, "P1", tid, clave="a", reserva_usd=0.4, tope=5, usuario="adm")
    assert al.recuperar_al_arrancar(db) == [(tid, "P1")]
    assert al.obtener(db, "P1", tid)["error_codigo"] == "reinicio" and al.obtener(db, "P1", tid)["estado"] == "parcial"
    assert al.gasto(db, "P1") == {"gastado_usd": pytest.approx(0.4), "reservado_usd": 0.0}


def test_vencer_colgados(db):
    tid = al.crear(db, "P1", **KW)
    al.tomar_siguiente(db, "yo")
    assert al.vencer_colgados(db, time.time() + al.VENCE_EN_CURSO_S + 5) == [(tid, "P1")]
    t = al.obtener(db, "P1", tid)
    assert t["estado"] == "parcial" and t["error_codigo"] == "colgado"


def test_borrar_proyecto_borra_las_tres_tablas(db):
    tid, ids = sembrar_propuestas(db, n=2)
    r = al.reservar(db, "P1", tid, clave="a", reserva_usd=0.1, tope=5, usuario="adm")
    al.cerrar_reserva(db, r, estado="lista", costo_usd=0.1)
    tablas = ("redactor_urs_propuestas", "redactor_urs_reservas", "redactor_urs_trabajos")
    assert all(db.execute(f"SELECT COUNT(*) AS n FROM {t} WHERE project_id = ?", ("P1",)).fetchone()["n"] > 0 for t in tablas)
    for t in tablas:     # el mismo orden de server.py: hijas antes que el trabajo
        db.execute(f"DELETE FROM {t} WHERE project_id = ?", ("P1",))
    db.execute("DELETE FROM projects WHERE id = ?", ("P1",))
    assert all(db.execute(f"SELECT COUNT(*) AS n FROM {t}").fetchone()["n"] == 0 for t in tablas)


def test_borrar_el_proyecto_arrastra_trabajos_y_propuestas_por_cascada(db):
    sembrar_propuestas(db, n=2)
    db.execute("DELETE FROM projects WHERE id = 'P1'")
    assert db.execute("SELECT COUNT(*) AS n FROM redactor_urs_trabajos").fetchone()["n"] == 0
    assert db.execute("SELECT COUNT(*) AS n FROM redactor_urs_propuestas").fetchone()["n"] == 0


def test_dos_creaciones_simultaneas_una_sola_gana(tmp_path):
    ruta = str(tmp_path / "carrera.db")
    c0 = sqlite3.connect(ruta, isolation_level=None)
    c0.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, updated_at REAL)")
    c0.execute("INSERT INTO projects VALUES ('P1', 1.0)")
    c0.row_factory = sqlite3.Row
    al.crear_tablas(c0)
    resultados, barrera = [], threading.Barrier(2)

    def intentar(clave):
        c = sqlite3.connect(ruta, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        barrera.wait()
        try:
            al.crear(DbDict(c), "P1", **{**KW, "clave": clave})
            resultados.append("ok")
        except al.ErrorRedactor as e:
            resultados.append(e.razon)
        finally:
            c.close()
    hilos = [threading.Thread(target=intentar, args=(f"k{i}",)) for i in range(2)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    c0.close()
    assert sorted(resultados) == ["ok", "trabajo_en_curso"]


def test_sql_solo_parametrizado():
    fuente = pathlib.Path(al.__file__).read_text(encoding="utf-8")
    assert not re.search(r"execute\(\s*f?[\"'][^\"']*(%s|\{[^}]*(project_id|trabajo_id|clave|usuario)[^}]*\})", fuente)
