"""Redactor de URS en segundo plano: tandas, reserva por tanda, reanudar, tope, consentimiento, fuentes y cancelacion.

Sin servidor: trabajador con SQLite en archivo y proveedor SIMULADO. Todo el texto es inventado."""
import json
import os
import sqlite3
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import bitacora, lector_documentos, lector_lecturas, mapeador_almacen  # noqa: E402
from agentes import redactor_urs_almacen as al, redactor_urs_fuentes as fu, redactor_urs_modelo as mod  # noqa: E402
from agentes.proveedor import ProveedorSimulado  # noqa: E402
from agentes.redactor_urs_trabajo import Trabajador  # noqa: E402
from test_agentes_filas_dict import DbDict  # noqa: E402

P = "P1"
MODELO = "claude-sonnet-5-5"
TEXTO_DEL_REQUISITO = "Registrar cada muestra recibida con su código único de laboratorio"
SUFIJOS = (" en la recepción del lote", " luego de terminar el análisis", " antes de liberar el producto terminado")
TEXTO_DEL_MANUAL = "Detalle secreto del manual sobre el ingreso de muestras"


def _item(n):
    return {"ref": f"aaaaaaaa:{n:016x}", "clave": f"{n:016x}", "tipo": "funciones", "modulo": f"Módulo {n}", "nombre": f"Función {n}",
            "detalle": TEXTO_DEL_MANUAL, "citas": [{"pagina": n, "cita": "El sistema permite registrar la muestra."}],
            "seccion": f"{n}.1", "pagina": n, "decision": "usa", "motivo": None}


def paquete(variante=""):
    return {"mapa": {"rev": 1, "pasos": []}, "documentos": [{"documento_id": "d" * 32, "codigo": "MAN-001", "sigla": "MAN" + variante,
                                                              "titulo": "Manual", "version": "1", "levantamiento_id": "l" * 32,
                                                              "items": [_item(1), _item(2), _item(3)], "declaraciones": {}}],
            "hlra": {"funciones": [{"ref": "H1", "funcion": "Función 1", "criticidad": "CRITICO"}], "gaps": []},
            "vp": None, "ficha": {}, "gamp": "4", "sin_decidir": 0}


def tandas(n=3):
    return [{"id": f"T{i:02d}", "clase": "funcional", "grupo": f"Módulo {i}", "items": [_item(i)["ref"]], "pasos": [], "existentes": []}
            for i in range(1, n + 1)]


def salida_ok(tanda_id, hlra_ref=""):
    i = int(tanda_id[1:])
    return {"requisitos": [{"clase": "funcional", "grupo": f"Módulo {i}", "texto": TEXTO_DEL_REQUISITO + SUFIJOS[i - 1],
                            "origenes": [{"tipo": "manual", "ref": _item(i)["ref"]}], "tipo_propuesto": "M",
                            "criticidad_propuesta": "ALTO", "tema": "ninguno", "hlra_ref": hlra_ref, "nota_ref": ""}]}


class Proveedor(ProveedorSimulado):
    """Simulado con un gancho que corre despues de cada llamada (para cancelar o robar la fila en medio del trabajo)."""
    def __init__(self, guion, despues=None):
        super().__init__(guion)
        self._despues = despues

    def pedir(self, **kw):
        try:
            return super().pedir(**kw)
        finally:
            if self._despues:
                self._despues(self.llamadas)


class Mundo:
    def __init__(self, ruta, guion, *, techo_trabajo=5.0, gasto_previo=0.0, consentimiento=None, huellas=None, cancelar_tras=None,
                 robar_fila_tras=None, plan=None, **kw_trabajador):
        self.con = sqlite3.connect(ruta, timeout=30, isolation_level=None)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys = ON")
        self.db = DbDict(self.con)
        self.con.execute("CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, updated_at REAL)")
        for p in (P, "P2"):
            self.con.execute("INSERT OR IGNORE INTO projects (id, updated_at) VALUES (?, 1.0)", (p,))
        bitacora.crear_tabla(self.con)
        mapeador_almacen.crear_tabla(self.con)
        lector_documentos.crear_tabla(self.con)
        lector_lecturas.crear_tabla(self.con)
        al.crear_tablas(self.con)
        if gasto_previo:
            self.con.execute("INSERT INTO agent_runs (id, agente, project_id, costo_usd, creado_en) VALUES ('previo', 'mapeador', ?, ?, 'x')",
                             (P, gasto_previo))
        self.plan = plan or tandas()
        self.techo_trabajo = techo_trabajo
        self.consentimiento = list(consentimiento) if consentimiento is not None else None
        self.huellas = list(huellas) if huellas is not None else None
        self.tid = None
        self.prov = Proveedor(guion, despues=self._despues)
        self._cancelar_tras, self._robar_tras = cancelar_tras, robar_fila_tras
        self.eventos = []
        self.t = Trabajador(lambda: self.db, lambda: None, lambda: self.prov,
                            lambda db, u, accion, pid, texto: self.eventos.append((accion, pid, texto)) or True,
                            self.leer_fuentes, self.consent, **kw_trabajador)

    def _despues(self, n):
        if self._cancelar_tras == n:
            al.pedir_cancelacion(self.db, P, self.tid)
        if self._robar_tras == n:
            self.con.execute("UPDATE redactor_trabajos SET duenio = 'otro' WHERE id = ?", (self.tid,))

    def leer_fuentes(self, db, pid):
        v = self.huellas.pop(0) if self.huellas else ""
        return {"ok": True, "faltantes": [], "avisos": [], "paquete": paquete(v)}

    def consent(self, db, pid):
        return self.consentimiento.pop(0) if self.consentimiento else True

    def crear(self, plan=None, huella=None, proyecto=P):
        huella = huella or fu.huella_paquete(paquete(""))
        self.tid = al.crear(self.db, proyecto, clave=f"c{proyecto}{huella[:8]}", huella_fuentes=huella, modo="nuevo", base_rev=None,
                            modelo=MODELO, versiones=mod.versiones_vigentes(), plan=plan or self.plan, estimado_usd=0.1,
                            techo_usd=self.techo_trabajo, usuario="adm")
        return self.tid

    def crear_en_curso(self, plan=None, huella=None):
        self.crear(plan, huella)
        t = al.tomar_siguiente(self.db, self.t._duenio)
        assert t is not None and t["id"] == self.tid
        return t

    def reencolar(self):
        assert al.reencolar(self.db, P, self.tid, "adm", self.techo_trabajo)

    def error(self):
        return al.obtener(self.db, P, self.tid)["error_codigo"]

    def reservas_por_tanda(self):
        out = {}
        for f in self.con.execute("SELECT clave FROM redactor_reservas").fetchall():
            tanda = f["clave"].split(":")[1]
            out[tanda] = out.get(tanda, 0) + 1
        return out

    def reserva_cerrada_cobrada_entera(self):
        f = self.con.execute("SELECT estado, reserva_usd, costo_usd FROM redactor_reservas").fetchone()
        return f["estado"] == "fallida" and abs(f["costo_usd"] - f["reserva_usd"]) < 1e-9


def techo_de_una_tanda():
    t = tandas()[0]
    return lector_lecturas.techo_usd(mod.AGENTE, MODELO, len(mod.mensaje_usuario(t, paquete())))


@pytest.fixture
def tmp(tmp_path):
    return str(tmp_path / "rur.db")


def test_corre_todas_las_tandas_y_deja_la_propuesta(tmp):
    m = Mundo(tmp, [salida_ok("T01"), salida_ok("T02"), salida_ok("T03")])
    assert m.t.ejecutar(m.crear_en_curso()) == "listo"
    assert al.propuesta(m.db, P, m.tid)["total"] == 3 and m.prov.llamadas == 3
    t = al.obtener(m.db, P, m.tid)
    assert t["estado"] == "listo" and t["tandas_hechas"] == 3 and t["gastado_usd"] > 0 and len(t["progreso"]) == 3
    assert [e[0] for e in m.eventos] == ["redactor_urs_marcha", "redactor_urs_fin"]
    assert m.reservas_por_tanda() == {"T01": 1, "T02": 1, "T03": 1}


def test_la_criticidad_del_hlra_manda_sobre_la_del_modelo(tmp):
    m = Mundo(tmp, [salida_ok("T01", hlra_ref="H1")], plan=tandas(1))
    m.t.ejecutar(m.crear_en_curso())
    f = al.filas_de(m.db, m.tid)[0]
    assert f["criticidad_propuesta"] == "CRITICO" and f["criticidad_hlra"] == "CRITICO" and f["criticidad_origen"] == "hlra"


def test_reanudar_no_repite_tandas_hechas(tmp):
    m = Mundo(tmp, [salida_ok("T01"), {"_error": "limite"}, salida_ok("T02"), salida_ok("T03")])
    assert m.t.ejecutar(m.crear_en_curso()) == "parcial"
    assert m.error() == "limite"
    m.reencolar()
    assert m.t.procesar_cola() == 1
    assert al.obtener(m.db, P, m.tid)["estado"] == "listo"
    assert m.prov.llamadas == 4 and m.reservas_por_tanda() == {"T01": 1, "T02": 2, "T03": 1}      # T01 no se volvio a cobrar
    assert al.propuesta(m.db, P, m.tid)["total"] == 3


def test_el_maximo_confirmado_no_se_pasa(tmp):
    m = Mundo(tmp, [salida_ok("T01")] * 3, techo_trabajo=techo_de_una_tanda() + 1e-4)
    assert m.t.ejecutar(m.crear_en_curso()) == "tope" and m.prov.llamadas == 1 and m.error() == "maximo"


def test_tope_del_proyecto_frena_y_no_llama(tmp):
    m = Mundo(tmp, [salida_ok("T01")], gasto_previo=4.99)            # tope 5
    assert m.t.ejecutar(m.crear_en_curso()) == "tope" and m.prov.llamadas == 0
    assert m.error() == "tope_proyecto" and m.reservas_por_tanda() == {}


def test_consentimiento_retirado_frena_antes_de_la_tanda(tmp):
    m = Mundo(tmp, [salida_ok("T01"), salida_ok("T02")], consentimiento=[True, True, True, False])    # dos miradas por tanda: vigente en la 1.a, retirado en la 2.a
    assert m.t.ejecutar(m.crear_en_curso()) == "parcial" and m.error() == "sin_consentimiento" and m.prov.llamadas == 1


def test_fuentes_que_cambian_a_mitad_frenan(tmp):
    m = Mundo(tmp, [salida_ok("T01"), salida_ok("T02")], huellas=["", "x"])
    assert m.t.ejecutar(m.crear_en_curso()) == "parcial" and m.error() == "fuentes_cambiaron" and m.prov.llamadas == 1


def test_fuentes_que_ya_no_cumplen_las_precondiciones_frenan(tmp):
    m = Mundo(tmp, [salida_ok("T01")])
    m.leer_fuentes = lambda db, pid: {"ok": False, "faltantes": ["mapa_sin_cerrar"], "avisos": [], "paquete": None}
    m.t._leer_fuentes = m.leer_fuentes
    assert m.t.ejecutar(m.crear_en_curso()) == "parcial" and m.error() == "fuentes_cambiaron" and m.prov.llamadas == 0


def test_cancelar_entre_tandas_cancela_y_no_gasta_mas(tmp):
    m = Mundo(tmp, [salida_ok("T01"), salida_ok("T02")], cancelar_tras=1)
    assert m.t.ejecutar(m.crear_en_curso()) == "cancelado" and m.prov.llamadas == 1
    assert al.obtener(m.db, P, m.tid)["tandas_hechas"] == 1


def test_error_del_proveedor_cobra_la_reserva_si_no_hay_costo(tmp):
    m = Mundo(tmp, [{"_error": "conexion"}])
    assert m.t.ejecutar(m.crear_en_curso()) == "error"
    assert m.reserva_cerrada_cobrada_entera() is True and m.error() == "otro"


def test_error_con_costo_cobra_solo_lo_real(tmp):
    m = Mundo(tmp, [{"_error": "limite", "tokens_entrada": 1000, "tokens_salida": 100}])
    m.t.ejecutar(m.crear_en_curso())
    f = m.con.execute("SELECT costo_usd, reserva_usd FROM redactor_reservas").fetchone()
    assert 0 < f["costo_usd"] < f["reserva_usd"] * 0.1


def test_fila_perdida_no_sigue_gastando(tmp):
    m = Mundo(tmp, [salida_ok("T01"), salida_ok("T02")], robar_fila_tras=1)
    assert m.t.ejecutar(m.crear_en_curso()) == "perdido" and m.prov.llamadas == 1
    assert al.propuesta(m.db, P, m.tid)["total"] == 0            # lo de una fila que ya no es del trabajador no se escribe


def test_un_solo_trabajo_en_curso_en_todo_el_servidor(tmp):
    m = Mundo(tmp, [])
    a = m.crear(proyecto=P)
    b = m.crear(proyecto="P2")
    assert al.tomar_siguiente(m.db, "x")["id"] == a and al.tomar_siguiente(m.db, "x") is None
    assert al.obtener(m.db, "P2", b)["estado"] == "en_cola"


def test_nada_de_texto_libre_en_auditoria_ni_consola(tmp, capsys):
    m = Mundo(tmp, [salida_ok("T01")], plan=tandas(1))
    m.t.ejecutar(m.crear_en_curso())
    todo = " ".join(t for _a, _p, t in m.eventos) + capsys.readouterr().out
    assert TEXTO_DEL_REQUISITO not in todo and TEXTO_DEL_MANUAL not in todo


def test_corrida_registrada_con_huella_y_tamano_sin_texto(tmp):
    m = Mundo(tmp, [salida_ok("T01")], plan=tandas(1))
    m.t.ejecutar(m.crear_en_curso())
    fila = m.con.execute("SELECT entrada_sha256, entrada_chars, salida_json, agente FROM agent_runs WHERE agente = 'redactor_urs'").fetchone()
    assert fila["agente"] == "redactor_urs" and len(fila["entrada_sha256"]) == 64 and fila["entrada_chars"] > 0
    assert TEXTO_DEL_REQUISITO not in (fila["salida_json"] or "") and "requisitos" in json.loads(fila["salida_json"])
    r = m.con.execute("SELECT corrida_id, estado FROM redactor_reservas").fetchone()
    assert r["estado"] == "lista" and r["corrida_id"]


def test_el_gasto_no_se_cuenta_dos_veces_con_la_corrida_registrada(tmp):
    from agentes import gasto_proyecto
    m = Mundo(tmp, [salida_ok("T01"), salida_ok("T02")], plan=tandas(2))
    m.t.ejecutar(m.crear_en_curso())
    g = gasto_proyecto.gasto_total(m.db, P)
    assert abs(g["gastado_usd"] - al.obtener(m.db, P, m.tid)["gastado_usd"]) < 1e-6 and g["reservado_usd"] == 0.0


def test_requisitos_descartados_se_cuentan_por_motivo_y_no_entran(tmp):
    malo = salida_ok("T01")
    malo["requisitos"].append({**malo["requisitos"][0], "texto": "Registrar la muestra y esperar 99 minutos antes de cerrarla"})
    m = Mundo(tmp, [malo], plan=tandas(1))
    m.t.ejecutar(m.crear_en_curso())
    t = al.obtener(m.db, P, m.tid)
    assert t["descartados"] == {"cifra_sin_origen": 1} and al.propuesta(m.db, P, m.tid)["total"] == 1


def test_error_de_contrato_corta_la_tanda_y_no_guarda_propuestas(tmp):
    m = Mundo(tmp, ["no es json", "tampoco"], plan=tandas(1))
    assert m.t.ejecutar(m.crear_en_curso()) == "error" and m.error() == "contrato"
    assert al.propuesta(m.db, P, m.tid)["total"] == 0


def test_recuperar_cola_en_curso_con_mi_token_se_cierra(tmp):
    m = Mundo(tmp, [])
    tid = m.crear()
    al.tomar_siguiente(m.db, m.t._duenio)
    r = al.reservar(m.db, P, tid, clave=f"{tid}:T01:1", reserva_usd=0.3, tope=5, usuario="adm")
    assert m.t.procesar_cola() == 0                  # el resto se cierra al arrancar la vuelta
    t = al.obtener(m.db, P, tid)
    assert t["estado"] == "error" and t["error_codigo"] == "interno"
    f = m.con.execute("SELECT estado, costo_usd FROM redactor_reservas WHERE id = ?", (r,)).fetchone()
    assert f["estado"] == "fallida" and f["costo_usd"] == 0.3


def test_repetidos_entre_tandas_y_contra_todo_el_urs_existente_se_descartan(tmp):
    repetido = salida_ok("T01")
    t2 = salida_ok("T02")
    t2["requisitos"][0]["texto"] = repetido["requisitos"][0]["texto"]                    # igual al de la tanda 1
    plan = tandas()
    plan[0]["existentes"] = [{"id": "URS-001", "texto": TEXTO_DEL_REQUISITO + SUFIJOS[2]}]      # existente de OTRO grupo que T03
    m = Mundo(tmp, [repetido, t2, salida_ok("T03")], plan=plan)
    assert m.t.ejecutar(m.crear_en_curso()) == "listo"
    assert [f["texto"] for f in al.filas_de(m.db, m.tid)] == [repetido["requisitos"][0]["texto"]]
    t = al.obtener(m.db, P, m.tid)
    assert t["descartados"] == {"duplicado": 1, "existente": 1}
    assert [p["requisitos"] for p in t["progreso"]] == [1, 0, 0]


# ── Revision final ───────────────────────────────────────────────────────

def test_consentimiento_retirado_mientras_espera_lugar_no_reserva_ni_llama(tmp):
    """Se vuelve a mirar justo antes de reservar: si se retiro mientras esperaba lugar, no hay reserva ni llamada y el lugar se suelta."""
    lugares = {"tomados": 0, "soltados": 0}

    def tomar():
        lugares["tomados"] += 1
        return True

    def soltar():
        lugares["soltados"] += 1

    m = Mundo(tmp, [salida_ok("T01")], consentimiento=[True, False], tomar_lugar=tomar, soltar_lugar=soltar)
    assert m.t.ejecutar(m.crear_en_curso()) == "parcial" and m.error() == "sin_consentimiento"
    assert m.prov.llamadas == 0 and m.reservas_por_tanda() == {} and lugares["tomados"] == lugares["soltados"] == 1


def test_repetido_de_una_fila_descartada_por_la_persona_no_se_pierde(tmp):
    """`previos` solo trae lo que sigue en pie: una fila que la persona descarto no hace «duplicado» a la de la tanda siguiente."""
    t1 = salida_ok("T01")
    t2 = salida_ok("T02")
    t2["requisitos"][0]["texto"] = t1["requisitos"][0]["texto"]
    m = Mundo(tmp, [t1, {"_error": "limite"}, t2])
    assert m.t.ejecutar(m.crear_en_curso()) == "parcial"
    primera = al.filas_de(m.db, m.tid)[0]["id"]
    assert al.decidir(m.db, P, m.tid, [primera], {"decision": "descartar"}, "adm") == 1
    m.reencolar()
    assert m.t.procesar_cola() == 1
    vivas = [f for f in al.filas_de(m.db, m.tid) if f["estado"] != "descartado"]
    assert [f["tanda"] for f in vivas] == ["T02"]


def test_repetido_de_una_fila_viva_sigue_siendo_duplicado(tmp):
    t1 = salida_ok("T01")
    t2 = salida_ok("T02")
    t2["requisitos"][0]["texto"] = t1["requisitos"][0]["texto"]
    m = Mundo(tmp, [t1, {"_error": "limite"}, t2])
    assert m.t.ejecutar(m.crear_en_curso()) == "parcial"
    m.reencolar()
    assert m.t.procesar_cola() == 1
    assert [f["tanda"] for f in al.filas_de(m.db, m.tid)] == ["T01"]


def test_una_tanda_con_todo_descartado_no_queda_como_redactada_en_silencio(tmp):
    """La tanda 2 devolvio un item y la pasada global lo descarto (repetido): el progreso lo marca y el resumen lo expone."""
    from agentes import redactor_base_rutas as rr
    repetido = salida_ok("T01")
    t2 = salida_ok("T02")
    t2["requisitos"][0]["texto"] = repetido["requisitos"][0]["texto"]
    m = Mundo(tmp, [repetido, t2, salida_ok("T03")], plan=tandas())
    assert m.t.ejecutar(m.crear_en_curso()) == "listo"
    t = al.obtener(m.db, P, m.tid)
    assert [bool(p.get("sin_aceptados")) for p in t["progreso"]] == [False, True, False]
    assert [bool(p["sin_aceptados"]) for p in rr.resumen(t)["progreso"]] == [False, True, False]
