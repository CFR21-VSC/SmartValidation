"""Base comun de redactores, T2: almacen generico (tipo por trabajo), migracion desde redactor_urs_* y gasto sobre las tablas nuevas."""
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from agentes import gasto_proyecto, redactor_base_almacen as ba  # noqa: E402
from agentes.redactor_base_perfil import CampoConfirmar, Perfil  # noqa: E402
from test_redactor_urs_almacen import con, db  # noqa: E402,F401

KW = dict(clave="k" * 64, huella_fuentes="h" * 64, modo="nuevo", base_rev=None, modelo="claude-sonnet-5-5",
          versiones={"instrucciones": {"version": "x"}}, plan=[{"id": "T01"}], estimado_usd=0.3, techo_usd=1.0, usuario="adm")
PERFIL = Perfil(tipo="HLRA", agente="redactor_urs", documento="HLRA", decisiones=("aceptar", "editar", "descartar", "pendiente"),
                campos_item=(CampoConfirmar("S", "S", "entero", minimo=1, maximo=5, clases=("funcion",)),),
                campos_documento=lambda paquete=None: (CampoConfirmar("P", "P", "entero", minimo=1, maximo=3),))


def item(texto, clase="funcion"):
    return {"clase": clase, "grupo": "G", "texto": texto, "origenes": [{"tipo": "manual", "ref": "aaaaaaaa:0123456789abcdef"}],
            "campos": {"impacto": "alto"}}


def sembrar(db, tipo="HLRA", proyecto="P1", textos=("Funcion uno de prueba para la tabla",
                                                      "Funcion dos de prueba para la tabla"), clases=None, **kw):
    tid = ba.crear(db, proyecto, tipo=tipo, **{**KW, **kw})
    assert ba.tomar_siguiente(db, "d")["id"] == tid
    items = [item(t, (clases or {}).get(i, "funcion")) for i, t in enumerate(textos)]
    assert ba.agregar_items(db, tid, proyecto, "T01", items, "d")
    assert ba.finalizar(db, tid, estado="listo", error_codigo=None, gastado_usd=0.1, duenio="d")
    return tid


def tablas(con_):
    return {r["name"] for r in con_.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}


def test_crear_tablas_es_idempotente(con, db):
    ba.crear_tablas(db)
    ba.crear_tablas(db)
    assert ba.tabla_disponible() is True
    assert {"redactor_trabajos", "redactor_items", "redactor_reservas"} <= tablas(con)


def sembrar_legado(con_, estado_trabajo="listo", estado_reserva="lista", corrida=None):
    con_.executescript(ba.DDL_LEGADO_URS)
    con_.execute("INSERT INTO redactor_urs_trabajos (id, project_id, clave, huella_fuentes, modo, modelo, versiones_json, estado, plan_json, "
                 "tandas_total, tandas_hechas, estimado_usd, techo_usd, gastado_usd, cancelar, progreso_json, descartados_json, "
                 "creado_por, creado_en, actualizado_en, duenio) VALUES (?, 'P1', 'clave-vieja', 'h', 'nuevo', 'm', '{}', ?, '[]', 1, 0, "
                 "0.1, 1.0, 0, 0, '[]', '{}', 'adm', 1.0, 1.0, 'x')", ("a" * 32, estado_trabajo))
    con_.execute("INSERT INTO redactor_urs_propuestas (id, trabajo_id, project_id, tanda, orden, clase, grupo, texto, origenes_json, "
                 "tipo_propuesto, criticidad_propuesta, criticidad_hlra, tema, nota_ref, estado, tipo_confirmado, criticidad_confirmada, "
                 "urs_id) VALUES (?, ?, 'P1', 'T01', 0, 'funcional', 'g', 'Registrar cada muestra con su código', '[]', 'M', 'ALTO', "
                 "'CRITICO', 'ninguno', '', 'aceptado', 'D', 'MEDIO', 'URS-001')", ("b" * 32, "a" * 32))
    con_.execute("INSERT INTO redactor_urs_reservas (id, project_id, trabajo_id, clave, estado, reserva_usd, costo_usd, corrida_id, "
                 "creado_por, creado_en) VALUES (?, 'P1', ?, 'a:T01:1', ?, 0.4, ?, ?, 'adm', 1.0)",
                 ("c" * 32, "a" * 32, estado_reserva, None if estado_reserva == "en_curso" else 0.25, corrida))


def test_migracion_copia_y_es_idempotente(con, db):
    sembrar_legado(con)
    assert ba.migrar_desde_urs(db) == {"trabajos": 1, "items": 1, "reservas": 1}
    t = ba.obtener(db, "P1", "a" * 32)
    assert t["tipo"] == "URS" and t["clave"] == "clave-vieja" and t["revisiones"] == {} and t["propuesta_doc"] == {}
    (it,) = ba.filas_de(db, "a" * 32)
    assert it["id"] == "b" * 32
    assert it["campos"] == {"tipo_propuesto": "M", "criticidad_propuesta": "ALTO", "criticidad_hlra": "CRITICO", "tema": "ninguno",
                            "nota_ref": ""}
    assert it["confirmado"] == {"tipo": "D", "criticidad": "MEDIO"} and it["doc_id"] == "URS-001" and it["tipo"] == "URS"
    antes = {t_: con.execute(f"SELECT COUNT(*) AS n FROM {t_}").fetchone()["n"] for t_ in ("redactor_trabajos", "redactor_items", "redactor_reservas")}
    assert ba.migrar_desde_urs(db) == {"trabajos": 0, "items": 0, "reservas": 0}
    assert antes == {t_: con.execute(f"SELECT COUNT(*) AS n FROM {t_}").fetchone()["n"] for t_ in antes}
    assert con.execute("SELECT COUNT(*) AS n FROM redactor_urs_trabajos").fetchone()["n"] == 1      # las viejas no se borran


def test_migracion_sin_tablas_viejas_no_hace_nada(db):
    assert ba.migrar_desde_urs(db) == {"trabajos": 0, "items": 0, "reservas": 0}
    assert ba.legado_disponible() is False


def test_trabajo_en_curso_migrado_entra_ya_como_parcial(con, db):
    """Lo vivo de la version vieja entra detenido (como lo deja un reinicio): no choca con los indices unicos ni queda para recuperar."""
    sembrar_legado(con, estado_trabajo="en_curso", estado_reserva="en_curso")
    ba.migrar_desde_urs(db)
    assert ba.recuperar_al_arrancar(db) == []
    t = ba.obtener(db, "P1", "a" * 32)
    assert t["estado"] == "parcial" and t["error_codigo"] == "reinicio"
    r = con.execute("SELECT estado, reserva_usd, costo_usd FROM redactor_reservas").fetchone()
    assert r["estado"] == "fallida" and r["costo_usd"] == r["reserva_usd"]


def test_gasto_no_cuenta_dos_veces_lo_migrado(con, db):
    sembrar_legado(con)
    ba.migrar_desde_urs(db)
    una = gasto_proyecto.gasto_total(db, "P1")
    assert una["gastado_usd"] == pytest.approx(0.25)
    ba.migrar_desde_urs(db)
    assert gasto_proyecto.gasto_total(db, "P1") == una          # la segunda copia no suma otra vez


def test_un_activo_por_proyecto_y_tipo(db):
    ba.crear(db, "P1", tipo="URS", **KW)
    ba.crear(db, "P1", tipo="HLRA", **{**KW, "clave": "otra"})
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.crear(db, "P1", tipo="URS", **{**KW, "clave": "tercera"})
    assert e.value.razon == "trabajo_en_curso"
    ba.crear(db, "P2", tipo="URS", **KW)


def test_una_sola_reserva_en_curso_por_proyecto_entre_tipos(db):
    t1 = ba.crear(db, "P1", tipo="URS", **KW)
    t2 = ba.crear(db, "P1", tipo="HLRA", **{**KW, "clave": "otra"})
    ba.reservar(db, "P1", t1, clave=f"{t1}:T01:1", reserva_usd=0.1, tope=5, usuario="adm")
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.reservar(db, "P1", t2, clave=f"{t2}:T01:1", reserva_usd=0.1, tope=5, usuario="adm")
    assert e.value.razon == "reserva_en_curso"
    ba.reservar(db, "P2", t2, clave="otro-proyecto", reserva_usd=0.1, tope=5, usuario="adm")


def test_la_clave_y_el_tipo_no_se_cruzan(db):
    ba.crear(db, "P1", tipo="URS", **KW)
    assert ba.buscar_por_clave(db, "P1", "HLRA", KW["clave"], ba.ACTIVOS) is None
    assert ba.buscar_por_clave(db, "P1", "URS", KW["clave"], ba.ACTIVOS) is not None
    assert ba.listar(db, "P1", tipo="HLRA") == [] and len(ba.listar(db, "P1", tipo="URS")) == 1


def test_pendientes_generico(db):
    tid = sembrar(db)
    ids = [f["id"] for f in ba.filas_de(db, tid)]
    assert ba.pendientes_de_confirmar(db, PERFIL, tid) == {"sin_decidir": 2, "sin_S": 2, "sin_doc_P": 1}
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.decidir(db, PERFIL, "P1", tid, ids[:1], {"decision": "aceptar"}, "ana")
    assert e.value.razon == "falta_confirmar" and e.value.estado == 400
    for malo in ({"S": 9}, {"S": True}, {"S": "3"}, {"X": 1}):
        with pytest.raises(ba.ErrorRedactor) as e:
            ba.decidir(db, PERFIL, "P1", tid, ids[:1], {"decision": "aceptar", "confirmar": malo}, "ana")
        assert e.value.razon == "confirmacion" and e.value.estado == 400
    assert ba.decidir(db, PERFIL, "P1", tid, ids[:1], {"decision": "aceptar", "confirmar": {"S": 4}}, "ana") == 1
    assert ba.pendientes_de_confirmar(db, PERFIL, tid) == {"sin_decidir": 1, "sin_S": 1, "sin_doc_P": 1}
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.confirmar_documento(db, PERFIL, "P1", tid, {"Z": 1}, "ana")
    assert e.value.estado == 400 and e.value.razon == "campo"
    for malo in ({"P": 4}, {"P": "2"}, {}):
        with pytest.raises(ba.ErrorRedactor):
            ba.confirmar_documento(db, PERFIL, "P1", tid, malo, "ana")
    assert ba.confirmar_documento(db, PERFIL, "P1", tid, {"P": 2}, "ana") == {"P": 2}
    assert ba.pendientes_de_confirmar(db, PERFIL, tid)["sin_doc_P"] == 0
    h1 = ba.huella_revision(db, PERFIL, tid)
    ba.confirmar_documento(db, PERFIL, "P1", tid, {"P": 3}, "ana")
    assert ba.huella_revision(db, PERFIL, tid) != h1


def test_clase_sin_campo_exigido_no_pide_confirmacion(db):
    tid = sembrar(db, clases={1: "brecha"})
    por_clase = {f["clase"]: f["id"] for f in ba.filas_de(db, tid)}
    assert ba.pendientes_de_confirmar(db, PERFIL, tid)["sin_S"] == 1
    assert ba.decidir(db, PERFIL, "P1", tid, [por_clase["brecha"]], {"decision": "aceptar"}, "ana") == 1


def test_decidir_no_toca_trabajo_de_otro_proyecto_ni_activo_ni_guardado(db):
    tid = sembrar(db)
    ids = [f["id"] for f in ba.filas_de(db, tid)]
    assert ba.decidir(db, PERFIL, "P2", tid, ids, {"decision": "descartar"}, "ana") == 0
    assert ba.decidir(db, PERFIL, "P1", tid, ids, {"decision": "descartar"}, "ana") == 2
    assert ba.marcar_guardado(db, tid, rev=3, ids={ids[0]: "H1"}) is True and ba.marcar_guardado(db, tid, rev=4, ids={}) is False
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.decidir(db, PERFIL, "P1", tid, ids, {"decision": "pendiente"}, "ana")
    assert e.value.razon == "ya_guardado"
    assert [f["doc_id"] for f in ba.filas_de(db, tid)][0] == "H1"


def test_propuesta_del_modelo_a_nivel_documento(db):
    tid = ba.crear(db, "P1", tipo="HLRA", **KW)
    ba.tomar_siguiente(db, "d")
    assert ba.guardar_propuesta_documento(db, tid, {"S": {"valor": 3}}, "d") is True
    assert ba.guardar_propuesta_documento(db, tid, {"S": {"valor": 1}}, "otro") is False
    assert ba.obtener(db, "P1", tid)["propuesta_doc"] == {"S": {"valor": 3}}


def test_actualizar_campos_solo_de_un_item_propuesto_de_un_trabajo_en_curso(db):
    tid = ba.crear(db, "P1", tipo="HLRA", **KW)
    assert ba.tomar_siguiente(db, "d")["id"] == tid
    assert ba.agregar_items(db, tid, "P1", "T01", [item("Funcion uno de prueba para la tabla")], "d")
    (fila,) = ba.filas_de(db, tid)
    assert ba.actualizar_campos(db, tid, fila["id"], {"impacto": "medio"}, "d") is True
    assert ba.filas_de(db, tid)[0]["campos"] == {"impacto": "medio"}
    assert ba.actualizar_campos(db, tid, fila["id"], {"impacto": "x"}, "otro") is False         # no es de este trabajador
    assert ba.filas_de(db, tid)[0]["campos"] == {"impacto": "medio"}


def test_actualizar_campos_dice_false_si_el_item_ya_no_esta_propuesto(db):
    tid = ba.crear(db, "P1", tipo="HLRA", **KW)
    assert ba.tomar_siguiente(db, "d")["id"] == tid
    assert ba.agregar_items(db, tid, "P1", "T01", [item("Funcion uno de prueba para la tabla")], "d")
    (fila,) = ba.filas_de(db, tid)
    db.execute("UPDATE redactor_items SET estado = 'aceptado' WHERE id = ?", (fila["id"],))
    assert ba.actualizar_campos(db, tid, fila["id"], {"impacto": "medio"}, "d") is False
    assert ba.actualizar_campos(db, tid, "no-existe", {"impacto": "medio"}, "d") is False
    assert ba.filas_de(db, tid)[0]["campos"] == fila["campos"]


# ── Segunda lectura: veredictos y decisiones en confirmado_json (sin cambio de esquema) ──────────────────────────────────────

import dataclasses  # noqa: E402
import sqlite3  # noqa: E402
import threading  # noqa: E402

from agentes.redactor_base_perfil import Verificacion  # noqa: E402
from test_agentes_filas_dict import DbDict  # noqa: E402

TH = "0123456789abcdef"      # marcador: al guardar un veredicto de prueba se cambia por la huella real del texto de la fila (si no, nace vencido)


@pytest.fixture(autouse=True)
def _huella_real_del_texto(monkeypatch):
    original = ba.guardar_veredictos

    def con_huella(db, perfil, tid, pid, resultados, duenio=None):
        filas = {f["id"]: f for f in ba.filas_de(db, tid)}
        real = {i: ({**r, "th": ba.huella_texto_visto(ba.vi._san(filas[i]["texto"]))} if isinstance(r, dict) and r.get("th") == TH and i in filas else r)
                for i, r in resultados.items()} if isinstance(resultados, dict) else resultados
        return original(db, perfil, tid, pid, real, duenio)
    monkeypatch.setattr(ba, "guardar_veredictos", con_huella)


def _dependientes(fila, filas):
    return [f["id"] for f in filas if f["clase"] == "estrategia" and fila["texto"] in f["texto"]]


def _agregar_origen(fila, origen, paquete):
    if paquete is None or origen not in paquete.get("candidatas", []) or len(fila["origenes"]) >= 3:
        return None
    return fila["origenes"] + [origen]


PERFIL_V = dataclasses.replace(
    PERFIL, campos_item=(CampoConfirmar("S", "S", "entero", minimo=1, maximo=5, clases=("funcion",)),),
    verificacion=Verificacion(agente="HLRA", clases=("funcion", "brecha"), items=lambda filas, paquete: [], dependientes=_dependientes,
                              agregar_origen=_agregar_origen))
NOMBRE = "Control de acceso al sistema"
CAND = {"tipo": "manual", "ref": "bbbbbbbb:0123456789abcdef"}


def veredicto(v="sostenido", m="ninguno", f=(), c=None):
    return {"v": v, "m": m, "f": [list(x) for x in f], "c": c, "th": TH, "vv": "VERIF-INS-0.1/VERIF-VER-0.2"}


def sembrar_en_curso(db, extra=(), marcas=None):
    """Trabajo EN CURSO con una funcion, una brecha y la viñeta de estrategia que nombra a la funcion; devuelve (tid, {clave: id})."""
    tid = ba.crear(db, "P1", tipo="HLRA", **KW)
    assert ba.tomar_siguiente(db, "d")["id"] == tid
    items = [item(NOMBRE), item("La base no se respalda de forma automática", "brecha"),
             item(f"Verificar en la calificación la función: {NOMBRE}.", "estrategia"), *extra]
    if marcas:
        items[1] = {**items[1], "marcas": marcas}
    assert ba.agregar_items(db, tid, "P1", "T01", items, "d")
    por = {f["clase"]: f["id"] for f in ba.filas_de(db, tid)}
    return tid, por


def fila_de(db, tid, id_):
    return next(f for f in ba.filas_de(db, tid) if f["id"] == id_)


def terminar(db, tid):
    assert ba.finalizar(db, tid, estado="listo", error_codigo=None, gastado_usd=0.1, duenio="d")


def test_veredicto_no_sostenido_descarta_y_lista(db):
    tid, por = sembrar_en_curso(db)
    r = {por["funcion"]: veredicto("no_sostenido", "contradice_la_fuente"), por["brecha"]: veredicto("parcial", "valor_distinto", [(0, 8)])}
    assert ba.guardar_veredictos(db, PERFIL_V, tid, "P1", r, "d") is True
    f, b, e = (fila_de(db, tid, por[c]) for c in ("funcion", "brecha", "estrategia"))
    assert f["estado"] == "descartado" and f["decidido_por"] == "segunda_lectura" and f["confirmado"]["_verif"]["fuera"] is True
    assert f["confirmado"]["_verif"]["v"] == "no_sostenido" and f["confirmado"]["_verif"]["m"] == "contradice_la_fuente"
    assert b["estado"] == "propuesto" and b["confirmado"]["_verif"]["f"] == [[0, 8]] and "fuera" not in b["confirmado"]["_verif"]
    assert e["estado"] == "descartado" and e["confirmado"]["_verif"]["cascada_de"] == por["funcion"] and e["decidido_por"] == "segunda_lectura"
    terminar(db, tid)
    res = ba.resumen_verificacion(ba.filas_de(db, tid))
    assert res["no_sostenido"] == 1 and res["parcial"] == 1 and res["fuera"] == 1 and res["cascada"] == 1 and res["abiertos"] == 1
    # el descartado ya no cuenta como pendiente del guardado
    assert ba.pendientes_de_confirmar(db, PERFIL_V, tid)["sin_decidir"] == 1


def test_guardar_veredictos_exige_que_el_trabajo_siga_siendo_mio(db):
    tid, por = sembrar_en_curso(db)
    assert ba.guardar_veredictos(db, PERFIL_V, tid, "P1", {por["funcion"]: veredicto()}, "otro") is False
    assert ba.guardar_veredictos(db, PERFIL_V, tid, "P2", {por["funcion"]: veredicto()}, "d") is False
    assert "_verif" not in fila_de(db, tid, por["funcion"])["confirmado"]
    terminar(db, tid)
    assert ba.guardar_veredictos(db, PERFIL_V, tid, "P1", {por["funcion"]: veredicto()}, "d") is False      # ya no esta en curso


@pytest.mark.parametrize("malo", [dict(v="quizas"), dict(m="inventado"), dict(f=[(5, 2)]), dict(f=[(0, 1)] * 4), dict(c="rara"),
                                   dict(v="sin_verificar"), dict(v="sostenido", c="tope")])
def test_un_veredicto_mal_formado_no_se_guarda(db, malo):
    tid, por = sembrar_en_curso(db)
    r = {**veredicto(), **malo}
    with pytest.raises(ValueError):
        ba.guardar_veredictos(db, PERFIL_V, tid, "P1", {por["funcion"]: r}, "d")
    assert "_verif" not in fila_de(db, tid, por["funcion"])["confirmado"]


def test_no_pisa_una_decision_de_la_persona_ni_un_veredicto_decidido(db):
    tid, por = sembrar_en_curso(db)
    ba.guardar_veredictos(db, PERFIL_V, tid, "P1", {por["brecha"]: veredicto("parcial", "valor_distinto", [(0, 8)])}, "d")
    terminar(db, tid)
    ba.decidir_verificacion(db, PERFIL_V, "P1", tid, por["brecha"], "guardar_igual", "ana")
    ba.reencolar(db, "P1", tid, "adm", desde=("listo",))
    assert ba.tomar_siguiente(db, "d")["id"] == tid
    assert ba.guardar_veredictos(db, PERFIL_V, tid, "P1", {por["brecha"]: veredicto("no_sostenido", "contradice_la_fuente")}, "d") is True
    b = fila_de(db, tid, por["brecha"])
    assert b["estado"] == "propuesto" and b["confirmado"]["_verif"]["v"] == "parcial" and b["confirmado"]["_verif"]["d"]["salida"] == "guardar_igual"


def test_pendiente_conserva_veredicto_y_borra_decision(db):
    tid, por = sembrar_en_curso(db, marcas={"_pregunta": {"inf": True}})
    ba.guardar_veredictos(db, PERFIL_V, tid, "P1", {por["brecha"]: veredicto("parcial", "valor_distinto", [(0, 8)])}, "d")
    terminar(db, tid)
    ba.decidir_verificacion(db, PERFIL_V, "P1", tid, por["brecha"], "guardar_igual", "ana")
    ba.responder_pregunta(db, PERFIL_V, "P1", tid, por["brecha"], "no", "ana")
    ba.decidir(db, PERFIL_V, "P1", tid, [por["brecha"]], {"decision": "aceptar"}, "ana")
    assert fila_de(db, tid, por["brecha"])["estado"] == "aceptado"
    assert ba.decidir(db, PERFIL_V, "P1", tid, [por["brecha"]], {"decision": "pendiente"}, "ana") == 1
    b = fila_de(db, tid, por["brecha"])
    assert b["estado"] == "propuesto" and b["decidido_por"] is None
    assert b["confirmado"]["_verif"] == {k: v for k, v in b["confirmado"]["_verif"].items() if k != "d"} and b["confirmado"]["_verif"]["v"] == "parcial"
    assert "d" not in b["confirmado"]["_verif"] and b["confirmado"]["_pregunta"] == {"inf": True}      # la decision y la respuesta se borran
    # una fila sin marcas queda con {} como siempre
    ba.decidir(db, PERFIL_V, "P1", tid, [por["estrategia"]], {"decision": "aceptar"}, "ana")
    ba.decidir(db, PERFIL_V, "P1", tid, [por["estrategia"]], {"decision": "pendiente"}, "ana")
    assert db.execute("SELECT confirmado_json FROM redactor_items WHERE id = ?", (por["estrategia"],)).fetchone()["confirmado_json"] == "{}"


def test_aceptar_con_verif_abierta_409(db):
    tid, por = sembrar_en_curso(db, marcas={"_pregunta": {"inf": True}})
    ba.guardar_veredictos(db, PERFIL_V, tid, "P1", {por["funcion"]: veredicto("parcial", "valor_distinto", [(0, 8)]),
                                                    por["brecha"]: veredicto("sostenido")}, "d")
    terminar(db, tid)
    perfil_fa = dataclasses.replace(PERFIL_V, decisiones=PERFIL_V.decisiones + ("fuera_alcance",))
    for decision in ("aceptar", "fuera_alcance"):
        with pytest.raises(ba.ErrorRedactor) as e:
            ba.decidir(db, perfil_fa, "P1", tid, [por["funcion"]], {"decision": decision, "confirmar": {"S": 3}}, "ana")
        assert e.value.razon == "verif_pendiente" and e.value.estado == 409
    assert fila_de(db, tid, por["funcion"])["estado"] == "propuesto"
    # la pregunta abierta de una brecha frena aceptar y editar, aunque su veredicto sea sostenido
    for decision in ({"decision": "aceptar"}, {"decision": "editar", "texto": "La base se respalda a mano una vez por semana"}):
        with pytest.raises(ba.ErrorRedactor) as e:
            ba.decidir(db, PERFIL_V, "P1", tid, [por["brecha"]], decision, "ana")
        assert e.value.razon == "verif_pendiente"
    # corregir (editar) es una salida del parcial y queda anotada; descartar tambien
    assert ba.decidir(db, PERFIL_V, "P1", tid, [por["funcion"]], {"decision": "editar", "texto": "Control de acceso al sistema editado", "confirmar": {"S": 3}}, "ana") == 1
    assert fila_de(db, tid, por["funcion"])["confirmado"]["_verif"]["d"]["salida"] == "corregido"
    assert ba.decidir(db, PERFIL_V, "P1", tid, [por["brecha"]], {"decision": "descartar"}, "ana") == 1
    assert fila_de(db, tid, por["brecha"])["estado"] == "descartado" and "d" not in fila_de(db, tid, por["brecha"])["confirmado"]["_verif"]   # sostenido: nada que anotar
    assert ba.decidir(db, PERFIL_V, "P1", tid, [por["estrategia"]], {"decision": "descartar"}, "ana") == 1


def test_sin_verificar_no_frena_aceptar(db):
    tid, por = sembrar_en_curso(db)
    ba.guardar_veredictos(db, PERFIL_V, tid, "P1", {por["funcion"]: veredicto("sin_verificar", "ninguno", c="tope")}, "d")
    terminar(db, tid)
    assert ba.decidir(db, PERFIL_V, "P1", tid, [por["funcion"]], {"decision": "aceptar", "confirmar": {"S": 3}}, "ana") == 1


def test_confirmar_cliente_no_puede_escribir_claves_reservadas(db):
    tid, por = sembrar_en_curso(db)
    terminar(db, tid)
    for malo in ({"_verif": {"d": {"salida": "guardar_igual"}}}, {"_pregunta": {"resp": "si"}}, {"S": 3, "_verif": {}}):
        with pytest.raises(ba.ErrorRedactor) as e:
            ba.decidir(db, PERFIL_V, "P1", tid, [por["funcion"]], {"decision": "aceptar", "confirmar": malo}, "ana")
        assert e.value.razon == "confirmacion" and e.value.estado == 400
    assert fila_de(db, tid, por["funcion"])["confirmado"] == {}


def test_decision_de_verificacion_una_sola_vez_y_salidas(db):
    tid, por = sembrar_en_curso(db)
    ba.guardar_veredictos(db, PERFIL_V, tid, "P1", {por["funcion"]: veredicto("parcial", "valor_distinto", [(0, 8)]),
                                                    por["brecha"]: veredicto("sin_verificar", c="error_proveedor")}, "d")
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.decidir_verificacion(db, PERFIL_V, "P1", tid, por["funcion"], "guardar_igual", "ana")
    assert e.value.razon == "en_marcha"
    terminar(db, tid)
    for malo in ("inventada", "recuperar", None):
        with pytest.raises(ba.ErrorRedactor) as e:
            ba.decidir_verificacion(db, PERFIL_V, "P1", tid, por["funcion"], malo, "ana")
        assert e.value.razon == "salida" and e.value.estado == 400
    assert ba.decidir_verificacion(db, PERFIL_V, "P2", tid, por["funcion"], "guardar_igual", "ana") is None      # otro proyecto
    r = ba.decidir_verificacion(db, PERFIL_V, "P1", tid, por["funcion"], "guardar_igual", "ana")
    assert r == {"id": por["funcion"], "estado": "propuesto", "salida": "guardar_igual"}
    d = fila_de(db, tid, por["funcion"])["confirmado"]["_verif"]["d"]
    assert d["salida"] == "guardar_igual" and d["por"] == "ana" and d["en"] > 0
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.decidir_verificacion(db, PERFIL_V, "P1", tid, por["funcion"], "quitar", "bea")
    assert e.value.razon == "ya_decidido" and e.value.estado == 409
    assert fila_de(db, tid, por["funcion"])["estado"] == "propuesto" and fila_de(db, tid, por["funcion"])["confirmado"]["_verif"]["d"]["por"] == "ana"
    # sin veredicto para decidir
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.decidir_verificacion(db, PERFIL_V, "P1", tid, por["estrategia"], "guardar_igual", "ana")
    assert e.value.razon == "sin_verificacion"
    # quitar descarta el item y arrastra la viñeta que lo nombra
    assert ba.decidir_verificacion(db, PERFIL_V, "P1", tid, por["brecha"], "quitar", "ana")["estado"] == "descartado"
    assert fila_de(db, tid, por["brecha"])["estado"] == "descartado" and fila_de(db, tid, por["brecha"])["decidido_por"] == "ana"


def test_confirmar_fuente_agrega_el_origen_solo_si_el_perfil_lo_acepta(db):
    tid, por = sembrar_en_curso(db)
    ba.guardar_veredictos(db, PERFIL_V, tid, "P1", {por["funcion"]: veredicto("parcial", "termino_de_otra_fuente", [(0, 8)])}, "d")
    terminar(db, tid)
    antes = fila_de(db, tid, por["funcion"])["origenes"]
    for origen, paquete in ((CAND, None), ({"tipo": "manual", "ref": "cccccccc:0123456789abcdef"}, {"candidatas": [CAND]}), (None, {"candidatas": [CAND]})):
        with pytest.raises(ba.ErrorRedactor) as e:
            ba.decidir_verificacion(db, PERFIL_V, "P1", tid, por["funcion"], "confirmar_fuente", "ana", origen=origen, paquete=paquete)
        assert e.value.razon == "origen" and e.value.estado == 400
    assert fila_de(db, tid, por["funcion"])["origenes"] == antes and "d" not in fila_de(db, tid, por["funcion"])["confirmado"]["_verif"]
    ba.decidir_verificacion(db, PERFIL_V, "P1", tid, por["funcion"], "confirmar_fuente", "ana", origen=CAND, paquete={"candidatas": [CAND]})
    f = fila_de(db, tid, por["funcion"])
    assert f["origenes"] == antes + [CAND] and f["confirmado"]["_verif"]["d"]["origen"] == CAND


def test_decision_una_sola_vez_en_carrera(con, db, tmp_path):
    tid, por = sembrar_en_curso(db)
    ba.guardar_veredictos(db, PERFIL_V, tid, "P1", {por["funcion"]: veredicto("parcial", "valor_distinto", [(0, 8)])}, "d")
    terminar(db, tid)
    ruta = con.execute("PRAGMA database_list").fetchone()[2]
    barrera, salidas = threading.Barrier(2), []

    def correr(usuario, salida):
        c = sqlite3.connect(ruta, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        try:
            barrera.wait(10)
            try:
                salidas.append((usuario, ba.decidir_verificacion(DbDict(c), PERFIL_V, "P1", tid, por["funcion"], salida, usuario)))
            except ba.ErrorRedactor as e:
                salidas.append((usuario, e.razon))
        finally:
            c.close()
    hilos = [threading.Thread(target=correr, args=(u, s)) for u, s in (("ana", "guardar_igual"), ("bea", "quitar"))]
    [h.start() for h in hilos]
    [h.join(30) for h in hilos]
    ok = [s for s in salidas if isinstance(s[1], dict)]
    assert len(salidas) == 2 and len(ok) == 1 and [s[1] for s in salidas if not isinstance(s[1], dict)] == ["ya_decidido"]
    f = fila_de(db, tid, por["funcion"])
    assert f["confirmado"]["_verif"]["d"]["por"] == ok[0][0] and f["estado"] == ("descartado" if ok[0][1]["salida"] == "quitar" else "propuesto")


def test_responder_pregunta_y_cambiar_la_respuesta(db):
    tid, por = sembrar_en_curso(db, marcas={"_pregunta": {"inf": True}})
    terminar(db, tid)
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.responder_pregunta(db, PERFIL_V, "P1", tid, por["brecha"], "quizas", "ana")
    assert e.value.razon == "respuesta" and e.value.estado == 400
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.responder_pregunta(db, PERFIL_V, "P1", tid, por["funcion"], "si", "ana")            # no es una brecha inferida
    assert e.value.razon == "sin_pregunta"
    assert ba.pendientes_de_confirmar(db, PERFIL_V, tid)["sin_decidir"] == 3
    assert ba.responder_pregunta(db, PERFIL_V, "P1", tid, por["brecha"], "no_se", "ana")["estado"] == "descartado"
    b = fila_de(db, tid, por["brecha"])
    assert b["estado"] == "descartado" and b["confirmado"]["_pregunta"]["resp"] == "no_se" and ba.resumen_verificacion(ba.filas_de(db, tid))["sin_confirmar"] == 1
    assert ba.responder_pregunta(db, PERFIL_V, "P1", tid, por["brecha"], "no", "bea")["estado"] == "propuesto"      # re-respondible
    assert fila_de(db, tid, por["brecha"])["estado"] == "propuesto" and ba.resumen_verificacion(ba.filas_de(db, tid))["preguntas"] == 0
    assert ba.decidir(db, PERFIL_V, "P1", tid, [por["brecha"]], {"decision": "aceptar"}, "ana") == 1
    assert ba.responder_pregunta(db, PERFIL_V, "P1", tid, por["brecha"], "si", "ana")["estado"] == "descartado"       # hasta guardar
    assert ba.marcar_guardado(db, tid, rev=1, ids={}) is True
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.responder_pregunta(db, PERFIL_V, "P1", tid, por["brecha"], "no", "ana")
    assert e.value.razon == "ya_guardado"


def test_recuperar_restaura_dependientes(db):
    tid, por = sembrar_en_curso(db)
    ba.guardar_veredictos(db, PERFIL_V, tid, "P1", {por["funcion"]: veredicto("no_sostenido", "ausencia_o_exclusividad")}, "d")
    terminar(db, tid)
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.recuperar(db, "P1", tid, por["estrategia"], "ana")           # lo arrastrado se recupera con su origen
    assert e.value.razon == "no_recuperable"
    assert ba.recuperar(db, "P2", tid, por["funcion"], "ana") is None
    assert ba.recuperar(db, "P1", tid, por["funcion"], "ana") == {"id": por["funcion"], "estado": "propuesto"}
    f, e_ = fila_de(db, tid, por["funcion"]), fila_de(db, tid, por["estrategia"])
    assert f["estado"] == "propuesto" and f["decidido_por"] is None and "fuera" not in f["confirmado"]["_verif"]
    assert f["confirmado"]["_verif"]["d"]["salida"] == "recuperado" and f["confirmado"]["_verif"]["v"] == "no_sostenido"
    assert e_["estado"] == "propuesto" and e_["confirmado"] == {} and e_["decidido_por"] is None
    assert ba.decidir(db, PERFIL_V, "P1", tid, [por["funcion"]], {"decision": "aceptar", "confirmar": {"S": 2}}, "ana") == 1      # ya tiene decision
    with pytest.raises(ba.ErrorRedactor):
        ba.recuperar(db, "P1", tid, por["funcion"], "ana")             # ya no esta descartado por la segunda lectura
    ba.marcar_guardado(db, tid, rev=1, ids={})
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.recuperar(db, "P1", tid, por["funcion"], "ana")
    assert e.value.razon == "ya_guardado"


def test_agregar_items_reinserta_sin_perder_decididos(db):
    tid, por = sembrar_en_curso(db)
    ba.guardar_veredictos(db, PERFIL_V, tid, "P1", {por["funcion"]: veredicto("no_sostenido", "valor_distinto")}, "d")
    terminar(db, tid)
    ba.decidir(db, PERFIL_V, "P1", tid, [por["brecha"]], {"decision": "aceptar"}, "ana")
    ba.reencolar(db, "P1", tid, "adm", desde=("listo",))
    assert ba.tomar_siguiente(db, "d")["id"] == tid
    assert ba.agregar_items(db, tid, "P1", "T01", [item("Otra funcion nueva de prueba", "funcion")], "d")
    estados = {f["id"]: f["estado"] for f in ba.filas_de(db, tid)}
    assert estados[por["brecha"]] == "aceptado" and estados[por["funcion"]] == "descartado"           # lo decidido sigue
    assert por["estrategia"] not in estados or estados[por["estrategia"]] == "descartado"
    assert sorted(f["texto"] for f in ba.filas_de(db, tid) if f["estado"] == "propuesto") == ["Otra funcion nueva de prueba"]


def test_las_marcas_al_insertar_son_solo_reservadas(db):
    tid = ba.crear(db, "P1", tipo="HLRA", **KW)
    ba.tomar_siguiente(db, "d")
    marcas = {"_pregunta": {"inf": True}, "S": 4, "_otra": {"x": 1}, "_verif": "texto"}
    assert ba.agregar_items(db, tid, "P1", "T01", [{**item("Funcion de prueba larga"), "marcas": marcas}, item("Otra de prueba larga")], "d")
    a, b = ba.filas_de(db, tid)
    assert a["confirmado"] == {"_pregunta": {"inf": True}} and b["confirmado"] == {}


def test_reencolar_desde_listo_solo_si_se_pide(db):
    tid, por = sembrar_en_curso(db)
    terminar(db, tid)
    assert ba.reencolar(db, "P1", tid, "adm") is False                          # listo no es continuable por defecto
    with pytest.raises(ValueError):
        ba.reencolar(db, "P1", tid, "adm", desde=("en_curso",))
    assert ba.reencolar(db, "P1", tid, "adm", 2.0, desde=("listo", "parcial")) is True
    t = ba.obtener(db, "P1", tid)
    assert t["estado"] == "en_cola" and t["techo_usd"] == 2.0 and t["reanudado_por"] == "adm"


def test_filas_por_verificar_toma_lo_sin_veredicto_y_lo_reintentable(db):
    tid, por = sembrar_en_curso(db, extra=(item("Otra brecha de prueba larga", "brecha"), item("Tercera brecha de prueba", "brecha")))
    b = [f["id"] for f in ba.filas_de(db, tid) if f["clase"] == "brecha"]
    ba.guardar_veredictos(db, PERFIL_V, tid, "P1", {b[0]: veredicto("sostenido"), b[1]: veredicto("sin_verificar", c="tope"),
                                                    b[2]: veredicto("sin_verificar", c="no_juzgable")}, "d")
    pend = ba.filas_por_verificar(ba.filas_de(db, tid), ("funcion", "brecha"))
    assert sorted(f["id"] for f in pend) == sorted([por["funcion"], b[1]])      # la estrategia no es de una clase verificable
    assert ba.filas_por_verificar(ba.filas_de(db, tid), ("funcion",)) == [fila_de(db, tid, por["funcion"])]


def test_la_tabla_no_cambia_y_la_huella_ve_la_decision(db, con):
    columnas = [r["name"] for r in con.execute("PRAGMA table_info(redactor_items)").fetchall()]
    assert columnas == ["id", "trabajo_id", "project_id", "tipo", "tanda", "orden", "clase", "grupo", "texto", "origenes_json", "campos_json",
                        "estado", "texto_editado", "confirmado_json", "decidido_por", "decidido_en", "doc_id"]
    tid, por = sembrar_en_curso(db)
    ba.guardar_veredictos(db, PERFIL_V, tid, "P1", {por["funcion"]: veredicto("parcial", "valor_distinto", [(0, 8)])}, "d")
    terminar(db, tid)
    h = ba.huella_revision(db, PERFIL_V, tid)
    ba.decidir_verificacion(db, PERFIL_V, "P1", tid, por["funcion"], "guardar_igual", "ana")
    assert ba.huella_revision(db, PERFIL_V, tid) != h


def test_m2_volver_a_pendiente_el_origen_quitado_restaura_lo_que_se_arrastro(db):
    tid, por = sembrar_en_curso(db)
    ba.guardar_veredictos(db, PERFIL_V, tid, "P1", {por["funcion"]: veredicto("parcial", "valor_distinto", [(0, 8)])}, "d")
    terminar(db, tid)
    assert ba.decidir_verificacion(db, PERFIL_V, "P1", tid, por["funcion"], "quitar", "ana")["estado"] == "descartado"
    assert fila_de(db, tid, por["estrategia"])["estado"] == "descartado"
    assert ba.decidir(db, PERFIL_V, "P1", tid, [por["funcion"]], {"decision": "pendiente"}, "ana") == 1
    assert fila_de(db, tid, por["funcion"])["estado"] == "propuesto" and fila_de(db, tid, por["estrategia"])["estado"] == "propuesto"
    assert "cascada_de" not in fila_de(db, tid, por["estrategia"])["confirmado"].get("_verif", {})


# ── campos vigentes: lo que la persona edita (confirmado["campos"]) manda sobre lo propuesto ─────────────────────────
PERFIL_MIT = dataclasses.replace(
    PERFIL, tipo="RA", documento="RA", decisiones=("aceptar", "editar", "descartar", "pendiente"),
    campos_item=(CampoConfirmar("mitigacion", "Mitigacion", "opcion", opciones=("aceptada", "rechazada"), exige_campo="mitigacion"),),
    campos_editables=("mitigacion", "control"))


def _sembrar_mit(db, mitigacion):
    tid = ba.crear(db, "P1", tipo="RA", **KW)
    assert ba.tomar_siguiente(db, "d")["id"] == tid
    it = {**item("Riesgo de prueba para la mitigacion"), "campos": {"mitigacion": mitigacion}}
    assert ba.agregar_items(db, tid, "P1", "T01", [it], "d")
    assert ba.finalizar(db, tid, estado="listo", error_codigo=None, gastado_usd=0.1, duenio="d")
    return tid, ba.filas_de(db, tid)[0]["id"]


def test_vigente_propuesta_vacia_y_la_persona_escribe_una_se_exige_decidir(db):
    tid, fid = _sembrar_mit(db, "")
    assert ba.pendientes_de_confirmar(db, PERFIL_MIT, tid)["sin_mitigacion"] == 0
    # editar con una mitigacion nueva en el mismo cuerpo: exige aceptarla o rechazarla en esa misma llamada
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.decidir(db, PERFIL_MIT, "P1", tid, [fid], {"decision": "editar", "texto": "Riesgo editado de prueba largo", "campos": {"mitigacion": "Doble control"}}, "ana")
    assert e.value.razon == "falta_confirmar"
    assert ba.decidir(db, PERFIL_MIT, "P1", tid, [fid], {"decision": "editar", "texto": "Riesgo editado de prueba largo",
                                                         "campos": {"mitigacion": "Doble control"}, "confirmar": {"mitigacion": "aceptada"}}, "ana") == 1
    assert ba.pendientes_de_confirmar(db, PERFIL_MIT, tid)["sin_mitigacion"] == 0      # ya confirmada
    (fila,) = ba.filas_de(db, tid)
    assert fila["confirmado"]["campos"]["mitigacion"] == "Doble control" and fila["campos"]["mitigacion"] == ""


def test_vigente_propuesta_con_mitigacion_y_la_persona_la_borra_no_se_exige(db):
    tid, fid = _sembrar_mit(db, "Doble verificacion")
    assert ba.pendientes_de_confirmar(db, PERFIL_MIT, tid)["sin_mitigacion"] == 1
    # la persona la borra al editar: ya no hay mitigacion vigente, no se exige confirmar nada
    assert ba.decidir(db, PERFIL_MIT, "P1", tid, [fid], {"decision": "editar", "texto": "Riesgo editado de prueba largo", "campos": {"mitigacion": ""}}, "ana") == 1
    assert ba.pendientes_de_confirmar(db, PERFIL_MIT, tid)["sin_mitigacion"] == 0


def test_vigentes_de_item_une_propuesto_y_editado():
    f = {"campos": {"a": "1", "b": "2"}, "confirmado": {"campos": {"b": ""}}}
    assert ba.campos_vigentes_de(f) == {"a": "1", "b": ""}
    assert ba.campos_vigentes_de({"campos": {"a": "1"}, "confirmado": {"campos": "basura"}}, {"c": "3"}) == {"a": "1", "c": "3"}
    assert ba.campos_vigentes_de({}) == {}
