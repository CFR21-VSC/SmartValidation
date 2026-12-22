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
