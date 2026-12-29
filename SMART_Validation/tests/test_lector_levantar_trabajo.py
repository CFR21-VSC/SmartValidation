"""Levantamiento en segundo plano: estados, reserva por bloque, cancelar, reanudar, reinicio, depuracion y decisiones.

Sin servidor: trabajador con SQLite en archivo y proveedor SIMULADO. Todo el texto es inventado."""
import json
import os
import sqlite3
import sys
import threading

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import config, lector_documentos as ldocs, lector_lecturas as lec, lector_levantamiento as ll  # noqa: E402
from agentes import lector_levantamientos as lv  # noqa: E402
from agentes.lector_levantar_trabajo import Trabajador  # noqa: E402
from agentes.proveedor import ErrorProveedor, ProveedorSimulado  # noqa: E402
from test_agentes_filas_dict import DbDict  # noqa: E402

P = "P1"
MODELO = "claude-sonnet-5-5"
RELLENO = ("palabra de relleno sin importancia " * 200)[:6800]
FRASES = ["El sistema permite dar de alta muestras nuevas con su código.",
          "La copia de respaldo se hace todos los días a las 2 h.",
          "Solo el administrador puede restaurar una copia completa."]


def paginas(n=3):
    return [{"n": i + 1, "texto": FRASES[i % 3] + "\n" + RELLENO} for i in range(n)]


def item(i, tipo="funciones", nombre=None):
    frase = FRASES[i % 3]
    return {"tipo": tipo, "seccion": "", "nombre": nombre or f"Funcion numero {i}", "detalle": "Detalle de la función número %d del sistema." % i,
            "citas": [{"pagina": i + 1, "cita": frase}]}


def bloque(i, **kw):
    return {"items": [item(i, **kw)], "alertas": []}


DEP_OK = {"repetidos": [], "modulos": [{"nombre": "Muestras", "ids": ["L-001"]}],
          "declaraciones": [{"tema": "frecuencia_respaldo", "ids": []}]}


class Mundo:
    def __init__(self, ruta, guion, tope=None, **kw_trabajador):
        kw_trabajador.setdefault("consentimiento_vigente", lambda db, pid: True)     # el defecto del trabajador falla cerrado
        self.con = sqlite3.connect(ruta, timeout=30, isolation_level=None)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys = ON")
        self.db = DbDict(self.con)
        self.con.execute("CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, updated_at REAL)")
        self.con.execute("INSERT OR IGNORE INTO projects (id, updated_at) VALUES (?, 1.0)", (P,))
        ldocs.crear_tabla(self.con)
        lec.crear_tabla(self.con)
        lv.crear_tablas(self.con)
        t = 1.0
        self.con.execute(
            "INSERT OR IGNORE INTO lector_documentos (id, project_id, codigo, codigo_clave, titulo, nombre_archivo, paginas, "
            "tamano_bytes, huella_archivo, autorizado_por, autorizado_en, autorizacion_texto, autorizacion_version, creado_en) "
            "VALUES (?, ?, 'MAN-001', 'man-001', 'Manual', 'm.pdf', 3, 10, ?, 'adm', ?, 'x', 'v', ?)",
            ("d" * 32, P, "a" * 64, t, t))
        self.prov = ProveedorSimulado(guion)
        self.eventos = []
        self.usuarios = []
        self.t = Trabajador(lambda: self.db, lambda: None, lambda: self.prov,
                            lambda db, u, accion, pid, texto: self.eventos.append((accion, pid, texto)) or self.usuarios.append(u) or True,
                            **kw_trabajador)

    def crear(self, pags=None, techo=1.0):
        pags = pags or paginas()
        h = lv.huella_paginas(pags)
        v = lv.versiones_vigentes()
        self.con.execute("BEGIN IMMEDIATE")
        lid = lv.crear(self.con, P, "d" * 32, paginas=pags, clave=lv.clave_levantamiento(h, v, MODELO), huella_texto=h,
                       modelo=MODELO, versiones=v, bloques=len(ll.tramos(pags)), estimado_usd=0.1, techo_usd=techo,
                       usuario="adm", n_paginas=len(pags))
        self.con.execute("COMMIT")
        return lid

    def correr(self):
        lev = lv.tomar_siguiente(self.db, self.t._duenio)
        assert lev is not None
        return self.t.ejecutar(lev)

    def get(self, lid):
        return lv.obtener(self.db, P, lid)


@pytest.fixture
def mundo(tmp_path, request):
    guion = getattr(request, "param", None) or [bloque(0), bloque(1), bloque(2), DEP_OK]
    m = Mundo(str(tmp_path / "lev.db"), guion)
    yield m
    m.con.close()


def test_camino_completo_listo_depurado_y_texto_conservado(mundo):
    lid = mundo.crear()
    assert mundo.get(lid)["estado"] == "en_cola" and lv.cargar_texto(mundo.db, lid)
    assert mundo.correr() == "listo"
    lev = mundo.get(lid)
    assert lev["estado"] == "listo" and lev["bloques_hechos"] == 3 and lev["gastado_usd"] > 0 and lev["progreso"]
    assert lv.cargar_texto(mundo.db, lid) == paginas()       # el texto queda guardado para los redactores
    res = lv.cargar_resultado(mundo.db, P, lid)
    assert res["depuracion"]["resultado"] == "depurado"
    items = lv.items_de(res)
    assert [i["pagina"] for i in items] == [1, 2, 3] and items[0]["modulo"] == "Muestras" and items[1]["modulo"] == "Sin módulo"
    v = lv.vista_resultado(res, {}, limite=2)
    assert len(v["items"]) == 2 and v["total"] == 3 and v["cobertura"]["no_leidas"] == [] and v["declaraciones"]["frecuencia_respaldo"]["estado"] == "vacio"
    assert v["declaraciones"]["registro_auditoria"]["estado"] == "sin_respuesta"
    # el libro del proyecto: tres bloques y una depuracion, todos cerrados, con el costo real
    filas = mundo.con.execute("SELECT tipo, estado, costo_usd, reserva_usd FROM lector_lecturas ORDER BY creado_en").fetchall()
    assert sorted(f["tipo"] for f in filas) == ["depuracion", "levantamiento", "levantamiento", "levantamiento"]
    assert all(f["estado"] == "lista" and f["costo_usd"] > 0 and f["reserva_usd"] > f["costo_usd"] for f in filas)
    assert abs(sum(f["costo_usd"] for f in filas) - lev["gastado_usd"]) < 1e-6
    assert [e[0] for e in mundo.eventos] == ["lector_levantamiento_marcha", "lector_levantamiento_fin"]
    assert all("Funcion numero" not in e[2] and "relleno" not in e[2] for e in mundo.eventos)


def test_un_solo_activo_por_documento_en_la_base(mundo):
    mundo.crear()
    with pytest.raises(lv.ErrorLevantamiento) as e:
        mundo.crear()
    assert e.value.razon == "levantamiento_en_curso"


def test_tomar_siguiente_solo_uno_en_curso(tmp_path):
    m = Mundo(str(tmp_path / "x.db"), [])
    m.con.execute("INSERT OR IGNORE INTO lector_documentos SELECT '" + "e" * 32 + "', project_id, 'MAN-002', 'man-002', titulo, version, nombre_archivo, paginas, tamano_bytes, huella_archivo, autorizado_por, autorizado_en, autorizacion_texto, autorizacion_version, retirado_por, retirado_en, retiro_motivo, creado_en FROM lector_documentos")
    a = m.crear()
    pags2 = paginas(2)
    h = lv.huella_paginas(pags2)
    v = lv.versiones_vigentes()
    m.con.execute("BEGIN IMMEDIATE")
    b = lv.crear(m.con, P, "e" * 32, paginas=pags2, clave="k2", huella_texto=h, modelo=MODELO, versiones=v, bloques=2,
                 estimado_usd=0.1, techo_usd=1.0, usuario="adm", n_paginas=2)
    m.con.execute("COMMIT")
    assert lv.tomar_siguiente(m.db, m.t._duenio)["id"] == a
    assert lv.tomar_siguiente(m.db, m.t._duenio) is None            # hay uno en curso: el otro espera
    assert m.get(b)["estado"] == "en_cola"
    m.con.close()


def test_hilos_a_la_vez_solo_uno_toma(tmp_path):
    m = Mundo(str(tmp_path / "h.db"), [])
    m.crear()
    ganadores = []
    def tomar():
        con = sqlite3.connect(str(tmp_path / "h.db"), timeout=30, isolation_level=None)
        con.row_factory = sqlite3.Row
        r = lv.tomar_siguiente(DbDict(con))
        if r:
            ganadores.append(r["id"])
        con.close()
    hilos = [threading.Thread(target=tomar) for _ in range(6)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert len(ganadores) == 1
    m.con.close()


@pytest.mark.parametrize("mundo", [[bloque(0), {"_error": "limite", "tokens_entrada": 50, "tokens_salida": 5}]], indirect=True)
def test_error_a_mitad_deja_parcial_y_se_reanuda_desde_el_primer_bloque_no_leido(mundo):
    lid = mundo.crear()
    assert mundo.correr() == "parcial"
    lev = mundo.get(lid)
    assert lev["estado"] == "parcial" and lev["error_codigo"] == "limite" and lev["bloques_hechos"] == 1
    assert lv.cargar_texto(mundo.db, lid)                      # sigue el texto para poder continuar
    res = lv.cargar_resultado(mundo.db, P, lid)["resultado"]
    assert res["leidas"] == [1] and res["cobertura"]["no_leidas"] == [2, 3]
    gastado = lev["gastado_usd"]
    mundo.prov._guion.extend([bloque(1), bloque(2), DEP_OK])
    assert lv.reencolar(mundo.db, P, lid) is True
    assert mundo.correr() == "listo"
    lev2 = mundo.get(lid)
    assert lev2["bloques_hechos"] == 3 and lev2["gastado_usd"] > gastado
    assert [u for u in mundo.prov.usuarios[1:] if 'pagina n="1"' in u] == []   # no volvio a leer la pagina 1
    assert len(lv.items_de(lv.cargar_resultado(mundo.db, P, lid))) == 3


def test_tope_en_el_segundo_bloque_deja_tope_con_lo_levantado(mundo, monkeypatch):
    una = lec.techo_usd(ll.AGENTE, MODELO, len(ll._mensaje("MAN-001", [paginas()[0]])))
    monkeypatch.setenv("LECTOR_TOPE_USD_PROYECTO", str(round(una + 0.001, 4)))   # entra el primer bloque, no el segundo
    lid = mundo.crear()
    assert mundo.correr() == "tope"
    lev = mundo.get(lid)
    assert lev["estado"] == "tope" and lev["bloques_hechos"] == 1 and mundo.prov.llamadas == 1
    assert len(lv.items_de(lv.cargar_resultado(mundo.db, P, lid))) == 1


def test_el_tope_cuenta_con_lo_reservado_por_otros(mundo, monkeypatch):
    una = lec.techo_usd(ll.AGENTE, MODELO, len(ll._mensaje("MAN-001", [paginas()[0]])))
    monkeypatch.setenv("LECTOR_TOPE_USD_PROYECTO", str(round(una * 1.5, 4)))
    mundo.con.execute("BEGIN IMMEDIATE")
    lec.reservar(mundo.con, P, "d" * 32, tipo="descripcion", clave="otra", huella_texto="h" * 64, paginas=[1], caracteres=10,
                 modelo=MODELO, versiones={}, reserva_usd=una, tope=100.0, usuario="otro")
    mundo.con.execute("COMMIT")
    lid = mundo.crear()
    assert mundo.correr() == "tope" and mundo.get(lid)["bloques_hechos"] == 0 and mundo.prov.llamadas == 0


def test_cancelar_en_cola_borra_el_texto_y_en_curso_para_al_terminar_el_bloque(mundo):
    lid = mundo.crear()
    assert lv.pedir_cancelacion(mundo.db, P, lid) == "cancelado"
    assert mundo.get(lid)["estado"] == "cancelado" and lv.cargar_texto(mundo.db, lid) is None
    assert lv.pedir_cancelacion(mundo.db, P, lid) is None     # idempotente: ya no estaba activo
    lid2 = mundo.crear()
    lev = lv.tomar_siguiente(mundo.db, mundo.t._duenio)
    assert lv.pedir_cancelacion(mundo.db, P, lid2) == "cancelando"
    assert mundo.t.ejecutar(lev) == "cancelado"
    assert mundo.get(lid2)["estado"] == "cancelado" and mundo.prov.llamadas == 0


def test_cancelar_a_mitad_conserva_lo_pagado(tmp_path):
    m = Mundo(str(tmp_path / "c.db"), [bloque(0), bloque(1)])
    lid = m.crear()
    orig = m.prov.pedir
    def pedir(**kw):
        r = orig(**kw)
        lv.pedir_cancelacion(m.db, P, lid)       # la persona cancela mientras se lee el primer bloque
        return r
    m.prov.pedir = pedir
    assert m.correr() == "cancelado"
    lev = m.get(lid)
    assert lev["bloques_hechos"] == 1 and lev["gastado_usd"] > 0 and m.prov.llamadas == 1
    assert len(lv.items_de(lv.cargar_resultado(m.db, P, lid))) == 1
    m.con.close()


def test_reinicio_deja_parcial_sin_relanzar_y_cierra_reservas_abiertas(mundo):
    lid = mundo.crear()
    lv.tomar_siguiente(mundo.db, mundo.t._duenio)
    mundo.con.execute("BEGIN IMMEDIATE")
    lec.reservar(mundo.con, P, "d" * 32, tipo="levantamiento", clave="x1", huella_texto="h" * 64, paginas=[1], caracteres=10,
                 modelo=MODELO, versiones={}, reserva_usd=0.3, tope=100.0, usuario="adm")
    mundo.con.execute("COMMIT")
    tocados = lv.recuperar_al_arrancar(mundo.db)
    assert tocados == [(lid, P)]
    lev = mundo.get(lid)
    assert lev["estado"] == "parcial" and lev["error_codigo"] == "reinicio"
    assert lv.tomar_siguiente(mundo.db, mundo.t._duenio) is None                # nada se relanza solo
    f = mundo.con.execute("SELECT estado, costo_usd FROM lector_lecturas WHERE clave = 'x1'").fetchone()
    assert f["estado"] == "fallida" and f["costo_usd"] == 0.3
    assert lv.recuperar_al_arrancar(mundo.db) == []             # idempotente
    assert lv.reencolar(mundo.db, P, lid) and lv.reencolar(mundo.db, P, lid) is False


@pytest.mark.parametrize("mundo", [[bloque(0), bloque(1), bloque(2), {"_error": "conexion"}, {"_error": "conexion"}]], indirect=True)
def test_si_la_depuracion_falla_queda_el_resultado_sin_depurar(mundo):
    lid = mundo.crear()
    assert mundo.correr() == "listo"
    res = lv.cargar_resultado(mundo.db, P, lid)
    assert res["depuracion"]["resultado"] == "sin_depurar"
    assert len(lv.items_de(res)) == 3 and lv.vista_resultado(res, {})["declaraciones"] is None


def test_si_la_depuracion_no_entra_en_el_tope_queda_sin_depurar(mundo, monkeypatch):
    una = lec.techo_usd(ll.AGENTE, MODELO, len(ll._mensaje("MAN-001", [paginas()[0]])))
    monkeypatch.setenv("LECTOR_TOPE_USD_PROYECTO", str(round(una + 0.05, 4)))     # entran los tres bloques, no la depuracion
    from agentes import lector_depuracion as ldep
    real = ldep.estimar
    monkeypatch.setattr(ldep, "estimar", lambda *a, **k: {**real(*a, **k), "techo_usd": 5.0})
    lid = mundo.crear()
    assert mundo.correr() == "listo"
    res = lv.cargar_resultado(mundo.db, P, lid)
    assert res["depuracion"]["resultado"] == "sin_depurar" and res["depuracion"]["error"]["codigo"] == "tope"
    assert mundo.prov.llamadas == 3


def test_excepcion_inesperada_cobra_la_reserva_y_deja_parcial(mundo, monkeypatch):
    def mal(*a, **k):
        raise RuntimeError("CANARIO-NO-SALIR")
    monkeypatch.setattr(ll, "levantar", mal)
    lid = mundo.crear()
    assert mundo.correr() == "error"
    lev = mundo.get(lid)
    assert lev["estado"] == "error" and lev["error_codigo"] == "interno"
    f = mundo.con.execute("SELECT estado, costo_usd, reserva_usd FROM lector_lecturas").fetchall()
    assert len(f) == 1 and f[0]["estado"] == "fallida" and f[0]["costo_usd"] == f[0]["reserva_usd"]


def test_sin_proveedor_deja_error_sin_gastar(tmp_path):
    m = Mundo(str(tmp_path / "p.db"), [])
    def sin():
        raise ErrorProveedor("sin_clave")
    m.t._crear_proveedor = sin
    lid = m.crear()
    assert m.correr() == "error" and m.get(lid)["error_codigo"] == "sin_proveedor"
    m.con.close()


def test_decisiones_validacion_upsert_y_orden(mundo):
    lid = mundo.crear()
    mundo.correr()
    res = lv.cargar_resultado(mundo.db, P, lid)
    items = lv.items_de(res)
    clave = items[1]["clave"]
    with pytest.raises(lv.ErrorLevantamiento) as e:
        lv.validar_decision({"clave": clave, "decision": "no_usa", "motivo": "ab"})
    assert e.value.estado == 400
    for malo in ({"clave": "zz", "decision": "usa"}, {"clave": clave, "decision": "quizas"}, {"clave": clave}, [],
                 {"clave": clave, "decision": "usa", "extra": 1}, {"clave": clave, "decision": "usa", "nota": "a\x00b"}):
        with pytest.raises(lv.ErrorLevantamiento):
            lv.validar_decision(malo)
    d = lv.validar_decision({"clave": clave, "decision": "no_usa", "motivo": "  No aplica   a este sistema ", "nota": "x"})
    assert d["motivo"] == "No aplica a este sistema"
    lv.guardar_decision(mundo.db, P, lid, d, "ana")
    d2 = lv.validar_decision({"clave": clave, "decision": "usa", "motivo": "ignorado"})
    assert d2["motivo"] is None
    lv.guardar_decision(mundo.db, P, lid, d2, "beto")
    guardadas = lv.decisiones(mundo.db, lid)
    assert guardadas[clave]["decision"] == "usa" and guardadas[clave]["decidido_por"] == "beto" and guardadas[clave]["decidido_en"] > 0
    v = lv.vista_resultado(res, guardadas, decision="usa")
    assert [i["clave"] for i in v["items"]] == [clave] and v["decididos"] == 1 and v["conteos"]["decision"]["sin_decidir"] == 2
    v2 = lv.vista_resultado(res, guardadas, tipo="funciones")      # los filtros no cambian el orden
    assert [i["pagina"] for i in v2["items"]] == [1, 2, 3]
    lv.guardar_decision(mundo.db, P, lid, lv.validar_decision({"clave": clave, "decision": "sin_decidir"}), "beto")
    assert lv.decisiones(mundo.db, lid) == {}


def test_estimar_total_incluye_depuracion_y_se_acota_al_saldo():
    pags = paginas()
    a = lv.estimar_total("MAN-001", pags, MODELO, None)
    assert a["bloques"] == 3 and a["estimado_usd"] > a["estimado_depuracion_usd"] > 0 and a["maximo_usd"] == a["techo_teorico_usd"]
    assert a["techo_teorico_usd"] > a["estimado_usd"]
    b = lv.estimar_total("MAN-001", pags, MODELO, 0.5)
    assert b["maximo_usd"] == 0.5
    with pytest.raises(ValueError):
        lv.estimar_total("../x", pags, MODELO, None)


# ======================================================================================================================
# Correcciones de la revision (A1, A2, M1-M7, B1, B3, B5, B6)
# ======================================================================================================================
def _reserva_bloque(i=0):
    return lec.techo_usd(ll.AGENTE, MODELO, len(ll._mensaje("MAN-001", ll.tramos(paginas())[i])))


def test_A1_espera_lugar_sin_reservar_y_lo_suelta_siempre(tmp_path):
    visto = {"pedidos": 0, "tomados": 0, "soltados": 0, "reservas_mientras_esperaba": []}
    m = Mundo(str(tmp_path / "a1.db"), [bloque(0), bloque(1), bloque(2), DEP_OK], espera_lugar_s=0.01,
              tomar_lugar=lambda: _tomar(visto, m), soltar_lugar=lambda: visto.__setitem__("soltados", visto["soltados"] + 1))
    lid = m.crear()
    assert m.correr() == "listo"
    assert visto["reservas_mientras_esperaba"] and all(n == 0 for n in visto["reservas_mientras_esperaba"])   # esperando no reserva
    assert visto["tomados"] == visto["soltados"] == 4                     # tres bloques + la depuracion
    assert m.get(lid)["estado"] == "listo"
    m.con.close()


def _tomar(visto, m):
    visto["pedidos"] += 1
    if visto["pedidos"] % 3 != 0:           # dos veces no hay lugar y a la tercera si
        visto["reservas_mientras_esperaba"].append(m.con.execute("SELECT COUNT(*) AS n FROM lector_lecturas WHERE estado = 'en_curso'").fetchone()["n"])
        return False
    visto["tomados"] += 1
    return True


def test_A1_el_lugar_se_suelta_tambien_si_el_modelo_revienta(tmp_path, monkeypatch):
    soltados = []
    m = Mundo(str(tmp_path / "a1b.db"), [bloque(0)], soltar_lugar=lambda: soltados.append(1))
    monkeypatch.setattr(ll, "levantar", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    m.crear()
    assert m.correr() == "error" and soltados == [1]
    m.con.close()


def test_A2_cada_bloque_se_llama_con_el_tope_de_su_reserva(mundo, monkeypatch):
    vistos = []
    real = ll.levantar
    monkeypatch.setattr(ll, "levantar", lambda *a, **k: vistos.append(k.get("tope_usd")) or real(*a, **k))
    mundo.crear()
    assert mundo.correr() == "listo"
    assert len(vistos) == 3 and all(v is not None and v > 0 for v in vistos)
    assert vistos[0] == pytest.approx(_reserva_bloque(0))


def test_A2_si_el_bloque_se_pasa_de_su_reserva_queda_parcial(mundo, monkeypatch):
    real = ll.levantar
    monkeypatch.setattr(ll, "levantar", lambda c, p, prov, **k: real(c, p, prov, **{**k, "tope_usd": 0.00001}))
    lid = mundo.crear()
    assert mundo.correr() == "parcial"
    lev = mundo.get(lid)
    assert lev["estado"] == "parcial" and lev["error_codigo"] == "tope_bloque" and mundo.prov.llamadas == 0


def test_M1_no_se_pasa_del_maximo_confirmado(tmp_path):
    m = Mundo(str(tmp_path / "m1.db"), [bloque(0), bloque(1), bloque(2), DEP_OK])
    lid = m.crear(techo=_reserva_bloque(0) + 0.0005)      # entra la reserva del primer bloque, no la del segundo (gastado + reserva)
    assert m.correr() == "tope"
    lev = m.get(lid)
    assert lev["estado"] == "tope" and lev["error_codigo"] == "maximo" and lev["bloques_hechos"] == 1 and m.prov.llamadas == 1
    m.con.close()


def test_M1_con_techo_menor_que_un_bloque_no_llama_al_modelo(tmp_path):
    m = Mundo(str(tmp_path / "m1b.db"), [bloque(0)])
    lid = m.crear(techo=0.0001)
    assert m.correr() == "tope" and m.get(lid)["error_codigo"] == "maximo" and m.prov.llamadas == 0
    assert m.con.execute("SELECT COUNT(*) AS n FROM lector_lecturas").fetchone()["n"] == 0
    m.con.close()


def test_M1_reencolar_pone_el_techo_nuevo_y_el_usuario_que_reanuda(mundo):
    lid = mundo.crear(techo=0.0001)
    mundo.correr()
    assert lv.reencolar(mundo.db, P, lid, "beto", 2.5)
    lev = mundo.get(lid)
    assert lev["techo_usd"] == 2.5 and lev["reanudado_por"] == "beto" and lev["estado"] == "en_cola"


def test_M2_si_la_fila_ya_no_esta_en_curso_el_trabajador_deja_de_gastar_y_de_escribir(tmp_path):
    m = Mundo(str(tmp_path / "m2.db"), [bloque(0), bloque(1), bloque(2), DEP_OK])
    lid = m.crear()
    orig = m.prov.pedir
    def pedir(**kw):
        r = orig(**kw)
        m.con.execute("UPDATE lector_levantamientos SET estado = 'parcial', error_codigo = 'colgado', duenio = NULL WHERE id = ?", (lid,))
        return r
    m.prov.pedir = pedir
    assert m.correr() == "perdido"
    lev = m.get(lid)
    assert lev["estado"] == "parcial" and lev["bloques_hechos"] == 0 and m.prov.llamadas == 1   # no pisa y no sigue
    assert lv.guardar_avance(m.db, lid, bloques_total=3, bloques_hechos=2, gastado_usd=1.0, progreso=[], resultado={}) is False
    assert lv.hay_cancelacion(m.db, lid) is True
    m.con.close()


def test_M2_un_duenio_distinto_no_puede_guardar_ni_cerrar(mundo):
    lid = mundo.crear()
    lv.tomar_siguiente(mundo.db, "yo")
    assert lv.guardar_avance(mundo.db, lid, bloques_total=3, bloques_hechos=1, gastado_usd=0.1, progreso=[], resultado={}, duenio="otro") is False
    assert lv.finalizar(mundo.db, lid, estado="parcial", error_codigo=None, gastado_usd=0, duenio="otro") is False
    assert lv.situacion(mundo.db, lid, "otro") == "perdido" and lv.situacion(mundo.db, lid, "yo") == "sigo"
    assert lv.finalizar(mundo.db, lid, estado="parcial", error_codigo=None, gastado_usd=0, duenio="yo") is True


def test_M3_si_finalizar_falla_la_vuelta_siguiente_lo_cierra(tmp_path, monkeypatch):
    m = Mundo(str(tmp_path / "m3.db"), [bloque(0), bloque(1), bloque(2), DEP_OK])
    lid = m.crear()
    real = lv.finalizar
    fallos = {"n": 0}
    def mal(*a, **k):
        fallos["n"] += 1
        raise RuntimeError("se cayo la base")
    monkeypatch.setattr(lv, "finalizar", mal)
    assert m.correr() == "error"
    assert m.get(lid)["estado"] == "en_curso" and m.get(lid)["duenio"] == m.t._duenio     # quedo trabada...
    monkeypatch.setattr(lv, "finalizar", real)
    m.t.procesar_cola()                                                                # ...y la proxima vuelta la cierra
    assert m.get(lid)["estado"] in ("parcial", "error") and m.get(lid)["error_codigo"] == "interno"
    assert m.con.execute("SELECT COUNT(*) AS n FROM lector_lecturas WHERE estado = 'en_curso'").fetchone()["n"] == 0
    m.con.close()


def test_M3_un_en_curso_sin_latido_se_da_por_colgado_y_la_cola_sigue(mundo):
    a = mundo.crear()
    lv.tomar_siguiente(mundo.db, "otro-proceso")
    mundo.con.execute("UPDATE lector_levantamientos SET actualizado_en = ? WHERE id = ?", (lv.ahora() - lv.VENCE_EN_CURSO_S - 5, a))
    assert lv.vencer_colgados(mundo.db) == [(a, P)]
    lev = mundo.get(a)
    assert lev["estado"] == "parcial" and lev["error_codigo"] == "colgado"
    assert lv.latido(mundo.db, a) is False                        # ya no es en_curso


def test_M3_tomar_siguiente_libera_al_colgado_antes_de_tomar(tmp_path):
    m = Mundo(str(tmp_path / "m3c.db"), [])
    a = m.crear()
    lv.tomar_siguiente(m.db, "x")
    m.con.execute("UPDATE lector_levantamientos SET actualizado_en = 1.0 WHERE id = ?", (a,))
    assert lv.tomar_siguiente(m.db, "y") is None and m.get(a)["estado"] == "parcial"
    assert lv.reencolar(m.db, P, a) and lv.tomar_siguiente(m.db, "y")["id"] == a      # y se puede continuar
    m.con.close()


def test_M4_cada_intento_al_modelo_renueva_la_reserva_y_el_latido(mundo):
    lid = mundo.crear()
    lev = lv.tomar_siguiente(mundo.db, mundo.t._duenio)
    mundo.con.execute("BEGIN IMMEDIATE")
    l_id = lec.reservar(mundo.con, P, "d" * 32, tipo="levantamiento", clave="k", huella_texto="h" * 64, paginas=[1], caracteres=1,
                        modelo=MODELO, versiones={}, reserva_usd=0.3, tope=100.0, usuario="adm")
    mundo.con.execute("COMMIT")
    mundo.con.execute("UPDATE lector_lecturas SET creado_en = 1.0 WHERE id = ?", (l_id,))
    mundo.con.execute("UPDATE lector_levantamientos SET actualizado_en = 1.0 WHERE id = ?", (lid,))
    mundo.t._latir(lid, l_id)
    assert mundo.con.execute("SELECT creado_en FROM lector_lecturas WHERE id = ?", (l_id,)).fetchone()["creado_en"] > 1e9
    assert mundo.get(lid)["actualizado_en"] > 1e9 and lev["id"] == lid


def test_M4_el_proveedor_late_antes_de_cada_intento(mundo, monkeypatch):
    latidos = []
    monkeypatch.setattr(mundo.t, "_latir", lambda lid, lectura: latidos.append(lectura))
    mundo.crear()
    assert mundo.correr() == "listo"
    assert len(latidos) == mundo.prov.llamadas == 4          # un latido por cada llamada al modelo (3 bloques + depuracion)


def test_M4_si_la_reserva_ya_estaba_cerrada_se_anota_la_diferencia(mundo):
    lid = mundo.crear()
    lev = lv.tomar_siguiente(mundo.db, mundo.t._duenio)
    mundo.con.execute("BEGIN IMMEDIATE")
    l_id = lec.reservar(mundo.con, P, "d" * 32, tipo="levantamiento", clave="k", huella_texto="h" * 64, paginas=[1], caracteres=1,
                        modelo=MODELO, versiones={}, reserva_usd=0.3, tope=100.0, usuario="adm")
    mundo.con.execute("COMMIT")
    lec.cerrar(mundo.con, l_id, estado="fallida", costo_usd=0.3, corrida_id=None, salida=None)    # la barrio un vencimiento
    mundo.t._cerrar_libro(lev, mundo.db, l_id, True, 0.5, 0.3)
    ev = [e for e in mundo.eventos if e[0] == "lector_levantamiento_diferencia"]
    assert len(ev) == 1 and "0.2" in ev[0][2] and lid in ev[0][2]
    mundo.t._cerrar_libro(lev, mundo.db, l_id, True, 0.2, 0.3)       # sin diferencia: no hay evento nuevo
    assert len([e for e in mundo.eventos if e[0] == "lector_levantamiento_diferencia"]) == 1


def test_M4_los_barridos_del_trabajador_quedan_auditados(mundo):
    lid = mundo.crear()
    lev = lv.tomar_siguiente(mundo.db, mundo.t._duenio)
    mundo.t._barridas(lev, [("a" * 32, 0.12), ("b" * 32, 0.3)])
    ev = [e for e in mundo.eventos if e[0] == "lector_levantamiento_barrido"]
    assert len(ev) == 1 and "0.42" in ev[0][2] and "a" * 32 in ev[0][2] and lid in ev[0][2]
    mundo.t._barridas(lev, [])
    assert len([e for e in mundo.eventos if e[0] == "lector_levantamiento_barrido"]) == 1


@pytest.mark.parametrize("mundo", [[{"_error": "conexion"}, {"_error": "conexion"}]], indirect=True)
def test_M5_un_bloque_que_termina_en_conexion_sin_costo_cobra_la_reserva(mundo):
    lid = mundo.crear()
    assert mundo.correr() == "error"
    f = mundo.con.execute("SELECT estado, costo_usd, reserva_usd FROM lector_lecturas").fetchall()
    assert len(f) == 1 and f[0]["estado"] == "fallida" and f[0]["costo_usd"] == pytest.approx(f[0]["reserva_usd"])
    assert mundo.get(lid)["gastado_usd"] == pytest.approx(f[0]["reserva_usd"])


def test_M6_al_arrancar_lo_que_tenia_cancelacion_pedida_queda_cancelado_sin_texto(mundo):
    lid = mundo.crear()
    lv.tomar_siguiente(mundo.db, mundo.t._duenio)
    assert lv.pedir_cancelacion(mundo.db, P, lid) == "cancelando"
    assert lv.recuperar_al_arrancar(mundo.db) == [(lid, P)]
    assert mundo.get(lid)["estado"] == "cancelado" and lv.cargar_texto(mundo.db, lid) is None


def test_M6_el_texto_de_lo_que_quedo_a_medias_vence_a_los_7_dias(mundo):
    lid = mundo.crear(techo=0.0001)
    mundo.correr()
    assert mundo.get(lid)["estado"] == "tope" and mundo.get(lid)["con_texto"] is True
    assert lv.vencer_textos(mundo.db) == []                                   # reciente: no
    mundo.con.execute("UPDATE lector_levantamientos SET actualizado_en = ? WHERE id = ?", (lv.ahora() - lv.VENCE_TEXTO_S - 5, lid))
    assert lv.vencer_textos(mundo.db) == [(lid, P)]
    lev = mundo.get(lid)
    assert lev["con_texto"] is False and lev["error_codigo"] == "sin_texto" and lv.cargar_texto(mundo.db, lid) is None
    assert lv.reencolar(mundo.db, P, lid) is False                              # sin texto no se continua
    assert lv.vencer_textos(mundo.db) == []


def test_M6_al_crear_uno_nuevo_se_borra_el_texto_de_los_anteriores_no_activos(mundo):
    a = mundo.crear(techo=0.0001)
    mundo.correr()                                           # queda en tope, con texto guardado
    assert lv.cargar_texto(mundo.db, a)
    b = mundo.crear(pags=paginas(2))
    assert lv.cargar_texto(mundo.db, a) is None and lv.cargar_texto(mundo.db, b)


def _res_depurado():
    items = [{"id": "L-001", "clave": "c1" * 8, "nombre": "Alta de muestras", "tipo": "funciones", "pagina": 1, "detalle": "x", "citas": [],
              "paginas": [1], "modulo": "Muestras", "apariciones": [{"id": "L-001"}, {"id": "L-002"}]},
             {"id": "L-003", "clave": "c3" * 8, "nombre": "Baja", "tipo": "funciones", "pagina": 2, "detalle": "x", "citas": [],
              "paginas": [2], "modulo": "Muestras", "apariciones": []}]
    return {"resultado": {"items": []}, "depuracion": {"resultado": "depurado", "items": items, "modulos": [], "declaraciones": {},
                                                       "absorbidos": {"c2" * 8: "c1" * 8}}}


def _dec(d):
    return {"decision": d, "motivo": None, "nota": None, "decidido_por": "ana", "decidido_en": 5.0}


def test_M7_la_decision_del_absorbido_pasa_al_que_lo_absorbe_si_no_tiene():
    res = _res_depurado()
    ef, avisos = lv.decisiones_efectivas(res, {"c2" * 8: _dec("usa")})
    assert ef["c1" * 8]["decision"] == "usa" and ef["c1" * 8]["heredada"] is True and avisos == []
    v = lv.vista_resultado(res, {"c2" * 8: _dec("usa")})
    assert v["decididos"] == 1 and v["items"][0]["decision"]["decision"] == "usa"      # cuenta una sola vez y solo claves presentes


def test_M7_si_el_que_absorbe_ya_tenia_otra_queda_la_suya_y_se_avisa():
    res = _res_depurado()
    ef, avisos = lv.decisiones_efectivas(res, {"c2" * 8: _dec("usa"), "c1" * 8: _dec("incorrecto")})
    assert ef["c1" * 8]["decision"] == "incorrecto" and avisos == [{"clave": "c1" * 8, "nombre": "Alta de muestras"}]
    assert lv.vista_resultado(res, {"c2" * 8: _dec("usa"), "c1" * 8: _dec("incorrecto")})["avisos_decision"] == avisos
    ef, avisos = lv.decisiones_efectivas(res, {"c2" * 8: _dec("usa"), "c1" * 8: _dec("usa")})
    assert avisos == []                                                                  # iguales: nada que avisar


def test_M7_las_decisiones_de_claves_que_ya_no_estan_no_cuentan(mundo):
    res = _res_depurado()
    v = lv.vista_resultado(res, {"huerfana00000000": _dec("usa"), "c3" * 8: _dec("no_usa")})
    assert v["decididos"] == 1 and v["conteos"]["decision"]["sin_decidir"] == 1


def test_M7_el_absorbido_se_registra_al_depurar(mundo):
    guion = [bloque(0, nombre="Alta de muestras"), bloque(1, nombre="Registro de muestras"), bloque(2),
             {"repetidos": [{"nombre": "Alta de muestras", "ids": ["L-001", "L-002"]}], "modulos": [], "declaraciones": []}]
    mundo.prov = ProveedorSimulado(guion)
    lid = mundo.crear()
    assert mundo.correr() == "listo"
    dep = lv.cargar_resultado(mundo.db, P, lid)["depuracion"]
    assert dep["resultado"] == "depurado" and len(dep["items"]) == 2 and len(dep["absorbidos"]) == 1
    absorbido, queda = next(iter(dep["absorbidos"].items()))
    assert queda == dep["items"][0]["clave"] and absorbido != queda


def test_B1_las_reservas_y_los_eventos_son_de_quien_reanudo(mundo):
    lid = mundo.crear(techo=0.0001)
    mundo.correr()
    assert lv.reencolar(mundo.db, P, lid, "beto", 5.0)
    mundo.prov._guion.extend([bloque(0), bloque(1), bloque(2), DEP_OK])
    assert mundo.correr() == "listo"
    assert mundo.usuarios[-2:] == ["beto", "beto"]
    assert {f["creado_por"] for f in mundo.con.execute("SELECT creado_por FROM lector_lecturas")} == {"beto"}
    assert mundo.get(lid)["creado_por"] == "adm"


def test_B5_cancelar_durante_la_depuracion_se_respeta(tmp_path):
    m = Mundo(str(tmp_path / "b5.db"), [bloque(0), bloque(1), bloque(2), DEP_OK])
    lid = m.crear()
    orig = m.prov.pedir
    def pedir(**kw):
        r = orig(**kw)
        if m.prov.llamadas == 4:                     # la llamada de la depuracion
            lv.pedir_cancelacion(m.db, P, lid)
        return r
    m.prov.pedir = pedir
    assert m.correr() == "cancelado"
    assert m.get(lid)["estado"] == "cancelado" and lv.cargar_texto(m.db, lid) is None
    assert len(lv.items_de(lv.cargar_resultado(m.db, P, lid))) == 3        # lo levantado queda
    m.con.close()


def test_B5_pos_no_se_repite_ni_salta(mundo):
    guion = [{"items": [item(0, nombre="Uno"), item(0, nombre="Dos")], "alertas": []}, bloque(1), bloque(2), DEP_OK]
    mundo.prov = ProveedorSimulado(guion)
    lid = mundo.crear()
    mundo.correr()
    # (con depuracion los items cambian; se mira el resultado crudo del levantamiento)
    crudo = lv.cargar_resultado(mundo.db, P, lid)["resultado"]["items"]
    assert [i["pos"] for i in crudo] == list(range(len(crudo)))


def test_B5_sin_cola_el_trabajador_no_consulta_hasta_que_lo_despiertan(tmp_path, monkeypatch):
    import time
    m = Mundo(str(tmp_path / "b5c.db"), [], espera_s=300.0)
    llamadas = []
    monkeypatch.setattr(m.t, "procesar_cola", lambda: llamadas.append(1) or 0)
    m.t.arrancar()
    time.sleep(0.6)
    assert len(llamadas) == 1                          # miro la cola una vez al arrancar y se durmio
    time.sleep(0.6)
    assert len(llamadas) == 1
    m.t.despertar()
    time.sleep(0.6)
    assert len(llamadas) == 2
    m.t.detener()
    m.con.close()


def test_B6_sin_texto_no_es_continuable_y_el_resumen_lo_dice(mundo):
    lid = mundo.crear(techo=0.0001)
    mundo.correr()
    assert mundo.get(lid)["con_texto"] is True
    lv.borrar_texto(mundo.db, lid)
    assert mundo.get(lid)["con_texto"] is False and lv.reencolar(mundo.db, P, lid) is False


def test_consentimiento_retirado_a_mitad_deja_parcial_sin_gastar_mas(tmp_path):
    """I-2: el trabajador mira el consentimiento antes de CADA llamada al modelo; sin el, queda parcial y no gasta."""
    vigente = {"v": True}
    llamadas = []

    def consent(db, pid):
        llamadas.append(pid)
        if len(llamadas) == 3:            # se retira despues del primer bloque (dos miradas por bloque)
            vigente["v"] = False
        return vigente["v"]

    m = Mundo(str(tmp_path / "c.db"), [bloque(0), bloque(1), bloque(2), DEP_OK], consentimiento_vigente=consent)
    try:
        lid = m.crear()
        assert m.correr() == "parcial"
        lev = m.get(lid)
        assert lev["estado"] == "parcial" and lev["error_codigo"] == "sin_consentimiento" and lev["bloques_hechos"] == 1
        filas = m.con.execute("SELECT estado FROM lector_lecturas").fetchall()
        assert [f["estado"] for f in filas] == ["lista"]                  # una sola reserva: la del primer bloque
    finally:
        m.con.close()


def test_sin_consentimiento_desde_el_inicio_no_reserva_ni_llama(tmp_path):
    m = Mundo(str(tmp_path / "c2.db"), [bloque(0), bloque(1), bloque(2), DEP_OK], consentimiento_vigente=lambda db, pid: False)
    try:
        lid = m.crear()
        assert m.correr() == "error"
        assert m.get(lid)["error_codigo"] == "sin_consentimiento"
        assert m.con.execute("SELECT COUNT(*) AS n FROM lector_lecturas").fetchone()["n"] == 0
    finally:
        m.con.close()


def test_consentimiento_por_defecto_falla_cerrado():
    from agentes.lector_levantar_trabajo import Trabajador as T
    t = T(lambda: None, lambda: None, lambda: None, lambda *a: True)
    assert t._consentimiento(None, "P") is False


def test_consentimiento_retirado_mientras_espera_lugar_no_reserva_ni_llama(tmp_path):
    vigente, soltados = {"n": 0}, []

    def consent(db, pid):
        vigente["n"] += 1
        return vigente["n"] < 2           # la 1.a mirada pasa; la de justo antes de reservar ya no

    m = Mundo(str(tmp_path / "c3.db"), [bloque(0), bloque(1), bloque(2), DEP_OK], consentimiento_vigente=consent,
              soltar_lugar=lambda: soltados.append(1))
    try:
        lid = m.crear()
        assert m.correr() == "error" and m.get(lid)["error_codigo"] == "sin_consentimiento"
        assert m.con.execute("SELECT COUNT(*) AS n FROM lector_lecturas").fetchone()["n"] == 0 and soltados == [1]
    finally:
        m.con.close()
