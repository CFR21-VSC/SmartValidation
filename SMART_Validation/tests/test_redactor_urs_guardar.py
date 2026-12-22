"""Redactor de URS, T9: guardado como borrador con confirmacion en el servidor y freno del motor.

Sin servidor ni motor: las dependencias del servidor son funciones falsas inyectadas; el almacen es SQLite en archivo.
Todo el texto es inventado."""
import copy
import json
import os
import sys
import threading
from datetime import datetime, timezone

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import redactor_urs_documento as doc, redactor_urs_almacen as al, redactor_urs_fuentes as fu, redactor_urs_guardar as gu  # noqa: E402
from test_redactor_urs_almacen import KW, REQ, con, db  # noqa: E402,F401
from test_redactor_urs_documento import META, PAQUETE, base_con_7_y_una_fuera, inv, rq  # noqa: E402

TEXTO = "Registrar cada muestra recibida con su código único canario-guardar-3317"
AHORA = datetime(2026, 12, 19, tzinfo=timezone.utc)
SIN_DIF = {"CRITICO": [], "MAYOR": [], "MENOR": []}


class Espia:
    def __init__(self, resultado=None):
        self.llamadas, self.ultima, self.resultado = 0, None, resultado

    def __call__(self, *a, **kw):
        self.llamadas += 1
        self.ultima = {"args": a, **kw}
        if callable(self.resultado):
            return self.resultado(*a, **kw)
        return self.resultado


def escritura_ok(db, pid, tipo, payload, expected_rev=None):
    return {"ok": True, "id": "X", "code": "URS-LIMS-001", "doc_type": tipo, "rev": (expected_rev or 0) + 1, "version": 1,
            "changed": True, "created": not expected_rev}


def hlra_guardado():
    """El HLRA guardado del proyecto, el que el PAQUETE de prueba dice: la brecha GAP-002 es la tarjeta de la seccion 13."""
    secs = [{"tipo": "texto", "titulo": f"SECCION {n}", "bloques": [{"texto": "x"}]} for n in range(1, 13)]
    secs.append({"tipo": "tarjeta-gap", "id": "GAP-002", "titulo": "Sin firma electrónica nativa"})
    return {"type": "HLRA", "secciones": secs}


class Fakes:
    """Las dependencias del servidor; cada una cuenta cuantas veces la llamaron."""

    def __init__(self, urs=None, modo_pack=None):
        self.urs = urs
        self.pack = modo_pack or (lambda pid, docs, para: (200, {"idInventory": inv(), "blockingIssues": []}))
        self.escribir = Espia(escritura_ok)
        self.auditar = Espia(True)
        self.eventos = []
        self.analizar = Espia(lambda pid, docs: {"gaps": [], "coherenceIssues": [], "cascadeIssues": []})
        self.diferencias = Espia(lambda a, d: copy.deepcopy(SIN_DIF))
        self.docs = {"HLRA": hlra_guardado()}

    def kw(self, **cambios):
        base = dict(leer_documentos=lambda db, pid: self.docs, leer_fuentes=lambda db, pid: {"ok": True, "paquete": PAQUETE},
                    leer_urs=lambda db, pid: self.urs, calcular_pack=self.pack, analizar=self.analizar, diferencias=self.diferencias,
                    escribir=self.escribir, auditar=lambda *a: self.eventos.append(a) or True,
                    datos_proyecto=lambda db, pid: {"system_name": "LIMS Aurora", "cliente": "Laboratorio Ejemplo"}, ahora=AHORA)
        base.update(cambios)
        return base


@pytest.fixture
def fk():
    return Fakes()


def trabajo(db, n=3, *, modo="nuevo", base_rev=None, descartados=0, decidir=True, estado="listo", proyecto="P1", puntos=()):
    """Un trabajo detenido con n propuestas (mas `descartados` descartadas); por defecto todas aceptadas con tipo y criticidad."""
    kw = {**KW, "modo": modo, "base_rev": base_rev, "huella_fuentes": fu.huella_paquete(PAQUETE)}
    tid = al.crear(db, proyecto, **kw)
    assert al.tomar_siguiente(db, "dueño")["id"] == tid
    refs = ("d1:a", "d1:b", "d2:c")
    reqs = [{**REQ, "texto": f"{TEXTO} número {i} del lote", "origenes": [{"tipo": "manual", "ref": refs[i % 3]}]} for i in range(n + descartados)] + list(puntos)
    assert al.agregar_propuestas(db, tid, proyecto, "T01", reqs, "dueño")
    if estado != "en_curso":
        assert al.finalizar(db, tid, estado=estado, error_codigo=None, gastado_usd=0.1, duenio="dueño")
    ids = [f["id"] for f in al.filas_de(db, tid)]
    if decidir:
        al.decidir(db, proyecto, tid, ids[:n], {"decision": "aceptar", "tipo": "M", "criticidad": "ALTO"}, "adm")
        if descartados:
            al.decidir(db, proyecto, tid, ids[n:], {"decision": "descartar"}, "adm")
    return tid, ids


def guardar(db, tid, fk, total=3, **cambios):
    return gu.guardar(db, "P1", tid, "adm", "ip", confirmo_total=total, **fk.kw(**cambios))


def test_guardar_exige_confirmacion_en_el_servidor(db, fk):
    tid, ids = trabajo(db, 3, decidir=False)
    r = guardar(db, tid, fk, total=3)
    assert r["status"] == 409 and r["reason"] == "faltan_confirmaciones" and fk.escribir.llamadas == 0
    assert (r["sin_tipo"], r["sin_criticidad"], r["sin_decidir"]) == (3, 3, 3)
    al.decidir(db, "P1", tid, ids[:2], {"decision": "aceptar", "tipo": "M", "criticidad": "ALTO"}, "adm")
    assert guardar(db, tid, fk)["sin_decidir"] == 1 and fk.escribir.llamadas == 0


def test_sin_requisitos_aceptados_no_guarda(db, fk):
    tid, ids = trabajo(db, 0, descartados=2, decidir=False)
    al.decidir(db, "P1", tid, ids, {"decision": "descartar"}, "adm")
    r = guardar(db, tid, fk, total=0)
    assert r["reason"] == "sin_requisitos" and r["status"] == 409 and fk.escribir.llamadas == 0


def test_guardar_con_bloqueos_no_escribe(db, fk):
    tid, _ = trabajo(db, 3)
    bloqueo = {"tipo": "id_duplicado", "documento": "URS", "valor": "URS-003", "sugerencia": None, "issue": TEXTO}
    r = guardar(db, tid, fk, calcular_pack=lambda pid, docs, para: (200, {"idInventory": inv(), "blockingIssues": [bloqueo] if "URS" in docs else []}))
    assert r["status"] == 409 and r["reason"] == "bloqueos_de_coherencia" and fk.escribir.llamadas == 0
    assert r["blockingIssues"] == [{"tipo": "id_duplicado", "documento": "URS", "valor": "URS-003"}]
    assert "CANARIO" not in json.dumps(r)                      # nunca el texto del hallazgo ni el de los requisitos


def test_bloqueo_nuevo_critico_del_analisis_frena(db, fk):
    tid, _ = trabajo(db, 3)
    crit = {"bucket": "coherenceIssues", "docType": "URS", "issue": f"texto libre {TEXTO}", "severity": "CRITICO", "tcId": "TC-OQ-001"}
    r = guardar(db, tid, fk, diferencias=lambda a, d: {"CRITICO": [crit], "MAYOR": [], "MENOR": []})
    assert r["reason"] == "bloqueos_de_coherencia" and fk.escribir.llamadas == 0
    assert r["blockingIssues"] == [{"bucket": "coherenceIssues", "docType": "URS", "severity": "CRITICO", "tcId": "TC-OQ-001"}]
    assert "CANARIO" not in json.dumps(r)


def test_la_trazabilidad_hacia_abajo_no_frena_pero_la_cascada_si(db, fk):
    """Un URS recien escrito no tiene casos de prueba todavia: el hallazgo `gaps` no es un bloqueo. La cascada si."""
    tid, _ = trabajo(db, 3)
    gap = {"bucket": "gaps", "ursId": "URS-001", "phase": "IQ", "severity": "CRITICO"}
    cascada = {"bucket": "cascadeIssues", "fromDoc": "HLRA", "toDoc": "URS", "severity": "CRITICO"}
    r = guardar(db, tid, fk, diferencias=lambda a, d: {"CRITICO": [gap, cascada], "MAYOR": [], "MENOR": []})
    assert r["reason"] == "bloqueos_de_coherencia" and r["blockingIssues"] == [{"bucket": "cascadeIssues", "fromDoc": "HLRA", "toDoc": "URS", "severity": "CRITICO"}]
    assert fk.escribir.llamadas == 0
    assert guardar(db, tid, fk, diferencias=lambda a, d: {"CRITICO": [gap], "MAYOR": [], "MENOR": []})["ok"] is True


def test_motor_caido_frena_a_diferencia_del_guardado_normal(db, fk):
    tid, _ = trabajo(db, 3)
    for cambio in ({"analizar": lambda *_: None}, {"calcular_pack": lambda *_: (503, {"ok": False})},
                   {"calcular_pack": lambda *_: (200, "no es un pack")}):
        r = guardar(db, tid, fk, **cambio)
        assert r["status"] == 503 and r["reason"] == "motor_no_disponible", cambio
    assert fk.escribir.llamadas == 0
    # el pack del documento armado tambien cuenta: si el segundo calculo cae, no se guarda
    llamadas = []
    r = guardar(db, tid, fk, calcular_pack=lambda pid, d, p: llamadas.append(1) or ((200, {"idInventory": inv(), "blockingIssues": []})
                                                                                    if len(llamadas) == 1 else (504, {})))
    assert r["reason"] == "motor_no_disponible" and fk.escribir.llamadas == 0


def test_total_distinto_si_la_persona_vio_otra_cosa(db, fk):
    tid, _ = trabajo(db, 3)
    for total in (99, 2, True, "3", None):
        r = guardar(db, tid, fk, total=total)
        assert r["reason"] == "total_distinto" and r["total"] == 3, total
    assert fk.escribir.llamadas == 0


def test_agregar_con_urs_cambiado_409_y_no_pisa(db, fk):
    tid, _ = trabajo(db, 3, modo="agregar", base_rev=4)
    fk.urs = {"rev": 5, "contenido": base_con_7_y_una_fuera()}
    r = guardar(db, tid, fk)
    assert r["status"] == 409 and r["reason"] == "urs_cambio" and fk.escribir.llamadas == 0
    fk.urs = None                                              # el URS ya no existe
    assert guardar(db, tid, fk)["reason"] == "urs_cambio"
    fk.urs = {"ambiguo": True}
    assert guardar(db, tid, fk)["reason"] == "urs_cambio"
    assert fk.escribir.llamadas == 0


def test_modo_nuevo_con_urs_existente_409(db, fk):
    tid, _ = trabajo(db, 3, modo="nuevo")
    fk.urs = {"rev": 1, "contenido": base_con_7_y_una_fuera()}
    assert guardar(db, tid, fk)["reason"] == "urs_cambio" and fk.escribir.llamadas == 0


def test_agregar_numera_desde_el_pack_y_no_renumera_ni_toca_fuera_de_alcance(db, fk):
    base = base_con_7_y_una_fuera()
    tid, _ = trabajo(db, 3, modo="agregar", base_rev=4)
    fk.urs = {"rev": 4, "contenido": base}
    fk.pack = lambda pid, docs, para: (200, {"idInventory": inv("URS-009", "URS-NF-001", existing=[f"URS-00{n}" for n in range(1, 9)]),
                                              "blockingIssues": []})
    r = guardar(db, tid, fk, calcular_pack=fk.pack)
    assert r["ok"] and r["ids"] == ["URS-009", "URS-010", "URS-011"] and r["documento"]["rev"] == 5 and r["documento"]["creado"] is False
    ult = fk.escribir.ultima
    assert ult["expected_rev"] == 4 and ult["args"][2] == "URS"
    nuevo = ult["args"][3]
    def con_id(d):
        return [f for s in d["secciones"] if isinstance(s, dict) for f in s.get("filas", [])
                if isinstance(f, list) and doc._RE_ID.fullmatch(doc._txt(f[0]).upper())]
    previos, ahora = con_id(base), con_id(nuevo)
    faltan = [p for p in previos if p not in ahora]
    assert not faltan, faltan                                  # nada renumerado ni borrado, incluida la tabla fuera de alcance
    assert fk.analizar.llamadas == 2 and fk.diferencias.llamadas == 1


def test_guardado_ok_nuevo_escribe_borrador_una_sola_vez_y_marca(db, fk):
    tid, ids = trabajo(db, 3)
    r = guardar(db, tid, fk)
    llamada = fk.escribir.ultima
    assert r["ok"] and r["agregados"] == 3 and r["ids"] == ["URS-001", "URS-002", "URS-003"] and r["documento"]["creado"] is True
    assert llamada["args"][2] == "URS" and llamada["expected_rev"] == 0                      # 0 = «que no exista todavia»
    payload = llamada["args"][3]
    assert payload["type"] == "URS" and payload["document"]["code"] == "URS-P1"
    assert payload["document"]["status"] == "Borrador" and len(payload["requirementsSummary"]["functionalIds"]) == 3
    t = al.obtener(db, "P1", tid)
    assert t["guardado_en"] is not None and t["guardado_rev"] == 1
    assert {f["urs_id"] for f in al.filas_de(db, tid)} == {"URS-001", "URS-002", "URS-003"}
    r2 = guardar(db, tid, fk)                                  # segundo pedido: nada se vuelve a escribir
    assert r2["status"] == 409 and r2["reason"] == "ya_guardado" and r2["guardado_rev"] == 1 and fk.escribir.llamadas == 1


def test_descartados_no_entran_al_documento_ni_al_total(db, fk):
    tid, _ = trabajo(db, 3, descartados=2)
    assert guardar(db, tid, fk, total=5)["reason"] == "total_distinto"
    r = guardar(db, tid, fk, total=3)
    assert r["ok"] and r["agregados"] == 3
    assert len(fk.escribir.ultima["args"][3]["requirementsSummary"]["functionalIds"]) == 3


def test_fuera_de_alcance_cuenta_en_el_total_y_va_a_la_tabla_marcada(db, fk):
    tid, ids = trabajo(db, 3)
    al.decidir(db, "P1", tid, ids[2:], {"decision": "fuera_alcance"}, "adm")
    r = guardar(db, tid, fk, total=3)
    assert r["ok"] and r["fuera_de_alcance"] == 1
    secs = fk.escribir.ultima["args"][3]["secciones"]
    assert any(isinstance(s, dict) and s.get("alcanceRequisitos") == "fuera-del-alcance" for s in secs)


def test_en_marcha_y_no_listo_no_se_guardan(db, fk):
    tid2, _ = trabajo(db, 1, decidir=False, estado="parcial", proyecto="P2")
    r = gu.guardar(db, "P2", tid2, "adm", "ip", confirmo_total=0, **fk.kw())
    assert r["reason"] == "no_listo"
    tid, _ = trabajo(db, 1, decidir=False, estado="en_curso")
    assert guardar(db, tid, fk, total=0)["reason"] == "en_marcha"
    assert fk.escribir.llamadas == 0


def test_trabajo_de_otro_proyecto_no_se_guarda(db, fk):
    tid, _ = trabajo(db, 3)
    r = gu.guardar(db, "P2", tid, "adm", "ip", confirmo_total=3, **fk.kw())
    assert r["status"] == 404 and r["reason"] == "trabajo_no_encontrado" and fk.escribir.llamadas == 0
    assert gu.guardar(db, "P1", "no-es-un-id", "adm", "ip", confirmo_total=3, **fk.kw())["status"] == 404


def test_fuentes_cambiadas_no_guardan(db, fk):
    tid, _ = trabajo(db, 3)
    otro = copy.deepcopy(PAQUETE)
    otro["gamp"] = "5"
    r = guardar(db, tid, fk, leer_fuentes=lambda db, pid: {"ok": True, "paquete": otro})
    assert r["reason"] == "fuentes_cambiaron" and fk.escribir.llamadas == 0
    assert guardar(db, tid, fk, leer_fuentes=lambda db, pid: {"ok": False, "faltantes": ["hlra_faltante"]})["reason"] == "fuentes_cambiaron"


def test_errores_de_escritura_tienen_codigo_cerrado_y_no_marcan(db, fk):
    tid, _ = trabajo(db, 3)
    casos = ((409, "conflict", "urs_cambio"), (409, "aprobado", "urs_aprobado"), (503, "firmas_sin_dato", "firmas_sin_dato"),
             (500, "internal", "error_escritura"), (409, "code_taken", "error_escritura"))
    for status, reason, esperado in casos:
        r = guardar(db, tid, fk, escribir=lambda *a, **k: {"ok": False, "status": status, "reason": reason, "error": TEXTO})
        assert r["reason"] == esperado and r["ok"] is False, reason
        assert "CANARIO" not in json.dumps(r)
    assert al.obtener(db, "P1", tid)["guardado_en"] is None                 # sin escribir no se marca


def test_dos_pedidos_a_la_vez_escriben_una_sola_vez(con, db, fk):
    import sqlite3
    import time
    from test_agentes_filas_dict import DbDict
    tid, _ = trabajo(db, 3)
    ruta = con.execute("PRAGMA database_list").fetchone()[2]
    resultados, barrera = [], threading.Barrier(2)

    def lento(*a, **k):
        time.sleep(0.3)
        return escritura_ok(*a, **k)

    fk.escribir = Espia(lento)

    def pedir():
        c = sqlite3.connect(ruta, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        try:
            barrera.wait()
            resultados.append(guardar(DbDict(c), tid, fk, escribir=fk.escribir))
        finally:
            c.close()

    hilos = [threading.Thread(target=pedir) for _ in range(2)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert sorted(r.get("reason", "ok") for r in resultados) == ["ok", "ya_guardado"] and fk.escribir.llamadas == 1


def test_auditoria_lleva_ids_y_conteos_no_texto(db, fk):
    tid, _ = trabajo(db, 3)
    guardar(db, tid, fk)
    assert len(fk.eventos) == 1
    _db, usuario, accion, pid, texto = fk.eventos[0]
    assert (usuario, accion, pid) == ("adm", "redactor_urs_guardar", "P1")
    assert "CANARIO" not in texto and "Registrar cada" not in texto
    assert "URS-001" in texto and "3 requisito(s)" in texto and tid in texto


def test_meta_de_un_urs_nuevo_sale_del_hlra_y_del_proyecto():
    docs = {"HLRA": {"document": {"code": "HLRA-LIMS-007", "processOwner": "Dueño Ejemplo"},
                     "package": {"code": "LIMS-007", "systemName": "LIMS Aurora", "client": "Laboratorio Ejemplo", "year": 2026,
                                 "inyectado": "no"}}}
    m = gu.meta_de(docs, "proj_1", "adm", None, AHORA)
    assert m["codigo"] == "URS-LIMS-007" and m["fecha"] == "Diciembre 2026" and m["autor"] == "adm" and m["proceso_owner"] == "Dueño Ejemplo"
    assert m["package"] == {"code": "LIMS-007", "systemName": "LIMS Aurora", "client": "Laboratorio Ejemplo", "year": 2026}
    sin = gu.meta_de({}, "proj_1 raro/..", "adm", {"system_name": "LIMS Aurora", "cliente": "Laboratorio Ejemplo"}, AHORA)
    assert sin["codigo"] == "URS-proj_1-raro-.." and sin["package"] == {"systemName": "LIMS Aurora", "client": "Laboratorio Ejemplo"}
    assert gu.meta_de({}, "p", "adm", {"system_name": "<img src=x>"}, AHORA)["package"] == {}


def test_razones_cerradas_cubren_todo_lo_que_devuelve():
    import inspect
    fuente = inspect.getsource(gu)
    usadas = set(__import__("re").findall(r'_error\(\d+, "([a-z_]+)"', fuente))
    assert usadas <= set(gu.RAZONES)


# ── Revision final ───────────────────────────────────────────────────────

def test_bloqueo_preexistente_no_frena_y_se_informa_como_aviso_sin_texto(db, fk):
    tid, _ = trabajo(db, 3)
    previo = {"tipo": "id_duplicado", "documento": "URS", "valor": "URS-003", "issue": TEXTO}
    r = guardar(db, tid, fk, calcular_pack=lambda pid, docs, para: (200, {"idInventory": inv(), "blockingIssues": [previo]}))
    assert r["ok"] is True and fk.escribir.llamadas == 1
    assert r["avisos_previos"] == [{"tipo": "id_duplicado", "documento": "URS", "valor": "URS-003"}] and r["total_avisos_previos"] == 1
    assert "CANARIO" not in json.dumps(r)


def test_un_bloqueo_nuevo_junto_a_uno_preexistente_frena_solo_por_el_nuevo(db, fk):
    tid, _ = trabajo(db, 3)
    previo = {"tipo": "id_duplicado", "documento": "URS", "valor": "URS-003", "issue": TEXTO}
    nuevo = {"tipo": "ref_inexistente", "documento": "URS", "valor": "URS-004", "issue": TEXTO}
    r = guardar(db, tid, fk, calcular_pack=lambda pid, docs, para: (200, {"idInventory": inv(), "blockingIssues": [previo] + ([nuevo] if "URS" in docs else [])}))
    assert r["reason"] == "bloqueos_de_coherencia" and r["blockingIssues"] == [{"tipo": "ref_inexistente", "documento": "URS", "valor": "URS-004"}]
    assert r["total_bloqueos"] == 1 and fk.escribir.llamadas == 0


@pytest.mark.parametrize("intercalada", ("descartar", "criticidad", "pendiente"))
def test_decision_intercalada_entre_la_lectura_y_la_escritura_no_escribe(db, fk, intercalada):
    tid, ids = trabajo(db, 3)
    cambios = {"descartar": {"decision": "descartar"}, "criticidad": {"decision": "aceptar", "tipo": "M", "criticidad": "MEDIO"},
               "pendiente": {"decision": "pendiente"}}
    hecho = []

    def analizar(pid, docs):
        if not hecho:                                   # justo despues de la primera lectura: otra persona decide
            hecho.append(al.decidir(db, "P1", tid, [ids[0]], cambios[intercalada], "otra"))
        return {"gaps": [], "coherenceIssues": [], "cascadeIssues": []}

    r = guardar(db, tid, fk, analizar=analizar)
    assert hecho == [1] and r["status"] == 409 and r["reason"] == "total_distinto" and fk.escribir.llamadas == 0
    assert al.obtener(db, "P1", tid)["guardado_en"] is None


def test_decision_sobre_un_trabajo_ya_guardado_se_rechaza(db, fk):
    tid, ids = trabajo(db, 3)
    assert guardar(db, tid, fk)["ok"]
    with pytest.raises(al.ErrorRedactor) as e:
        al.decidir(db, "P1", tid, [ids[0]], {"decision": "descartar"}, "otra")
    assert e.value.razon == "ya_guardado"


def test_la_ruta_de_revision_toma_el_cerrojo_del_guardado():
    import inspect
    from agentes import redactor_base_rutas as rutas
    fuente = inspect.getsource(rutas.RedactorRutas._red_revision)
    assert "_cerrojo_de" in fuente


def test_expected_rev_real_urs_creado_entre_la_lectura_y_la_escritura(tmp_path):
    """Con el _doc_write verdadero del servidor (base descartable): un URS que aparece entre la lectura y la escritura da 409
    `urs_cambio` y no se pisa."""
    import subprocess
    codigo = (
        "import json, sys, sqlite3\n"
        "sys.path.insert(0, 'tests')\n"
        "import server\n"
        "server._db_init()\n"
        "db = server._get_db()\n"
        "db.execute(\"INSERT INTO projects (id, name) VALUES ('P1', 'Proyecto de prueba')\")\n"
        "db.commit() if hasattr(db, 'commit') else None\n"
        "from agentes import redactor_urs_almacen as al\n"
        "al.crear_tablas(db)\n"
        "from test_redactor_urs_guardar import trabajo, Fakes, hlra_guardado\n"
        "from agentes import redactor_urs_guardar as gu\n"
        "tid, _ = trabajo(db, 3)\n"
        "fk = Fakes()\n"
        "ajeno = {'type': 'URS', 'document': {'code': 'URS-AJENO'}, 'secciones': []}\n"
        "def doc_write(d, p, tipo, payload, expected_rev=None):\n"
        "    return server._doc_write(d, p, tipo, payload, code=None, expected_rev=expected_rev, username='adm', ip='ip', source='api', requested_status='draft')\n"
        "def leer_docs(d, p):\n"
        "    if not fk.docs.get('_ya'):\n"
        "        fk.docs['_ya'] = True\n"
        "        r = doc_write(d, p, 'URS', ajeno)\n"
        "        assert r.get('ok'), r\n"
        "    return {'HLRA': hlra_guardado()}\n"
        "r = gu.guardar(db, 'P1', tid, 'adm', 'ip', confirmo_total=3, **fk.kw(leer_documentos=leer_docs, escribir=doc_write))\n"
        "fila = db.execute(\"SELECT rev, json_data FROM documents WHERE project_id = 'P1' AND doc_type = 'URS'\").fetchone()\n"
        "print(json.dumps({'reason': r.get('reason'), 'status': r.get('status'), 'rev': fila['rev'], 'code': json.loads(fila['json_data'])['document']['code']}))\n")
    import os
    import sys
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {**os.environ, "DATA_DIR": str(tmp_path), "DB_PATH": str(tmp_path / "t.db"), "DATABASE_URL": "", "FIRMAS_BASE_URL": "",
           "BRIDGE_API_KEY": "", "PORT": "1", "SV_SIN_DOTENV": "1"}
    p = subprocess.run([sys.executable, "-c", codigo], cwd=raiz, env=env, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout[-1500:] + p.stderr[-1500:]
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out == {"reason": "urs_cambio", "status": 409, "rev": 1, "code": "URS-AJENO"}


def _punto(*refs):
    from agentes import redactor_afirmaciones as af
    return {"tanda": "T01", "clase": af.CLASE_PUNTO, "grupo": "Muestras", "texto": "Las fuentes difieren sobre el alta de cada muestra recibida",
            "origenes": [{"tipo": "manual", "ref": r} for r in refs]}


def test_un_punto_abierto_aceptado_se_guarda_en_su_seccion_sin_pedir_tipo_ni_criticidad(db, fk):
    from agentes import redactor_afirmaciones as af
    tid, ids = trabajo(db, 1, puntos=[_punto("d1:b", "d2:c")])          # el requisito cita d1:a
    pid = [f["id"] for f in al.filas_de(db, tid) if f["clase"] == af.CLASE_PUNTO]
    al.decidir(db, "P1", tid, pid, {"decision": "aceptar"}, "adm")
    r = guardar(db, tid, fk, total=2)
    assert r["ok"] and r["agregados"] == 2 and r["ids"] == ["URS-001"], r
    secs = fk.escribir.ultima["args"][3]["secciones"]
    (s,) = [x for x in secs if x.get("titulo") == af.TITULO_PUNTOS]
    assert s["filas"][0][0] == _punto()["texto"]
    assert al.filas_de(db, tid)[-1]["urs_id"] is None


def test_un_requisito_que_cita_una_fuente_de_un_punto_abierto_frena_el_guardado_con_su_id(db, fk):
    from agentes import redactor_afirmaciones as af
    tid, ids = trabajo(db, 1, puntos=[_punto("d1:a", "d2:c")])          # el requisito cita d1:a, que el punto da por contradictoria
    pid = [f["id"] for f in al.filas_de(db, tid) if f["clase"] == af.CLASE_PUNTO]
    al.decidir(db, "P1", tid, pid, {"decision": "aceptar"}, "adm")
    r = guardar(db, tid, fk, total=2)
    assert r["status"] == 422 and r["reason"] == "autoverificacion" and fk.escribir.llamadas == 0
    assert r["hallazgos"] == [{"codigo": af.CODIGO_ORIGEN_EN_PUNTO, "donde": "URS-001"}]
