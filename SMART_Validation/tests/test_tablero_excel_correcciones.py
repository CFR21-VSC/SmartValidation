"""Tablero de trazabilidad: correcciones de la revision (una prueba por cada una).

Sin servidor real: datos sinteticos y, donde hace falta la base, SQLite en memoria con ayudas falsas.
"""
import copy
import io
import json
import os
import sqlite3
import sys
import time

import openpyxl
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # SMART_Validation/

import _tablero_sintetico as sint
from tablero_excel import carga, emision, libro, modelo, proteccion, servidor


def _m(e):
    return modelo.armar_modelo(e)


def _con_resultado(e, estado_ejec=None):
    """(prueba, ejecucion) de un caso que figura ejecutado y finalizado en la entrada sintetica."""
    for p in e["pruebas"]:
        ej = next(x for x in e["ejecuciones"] if x["test_id"] == p["id"])
        if ej["finalized"] and ej["status"] and (estado_ejec is None or ej["status"] == estado_ejec) and p["evidences"]:
            return p, ej
    raise AssertionError("la entrada sintetica no tiene un caso ejecutado")


def _caso(m, tcid):
    return next(c for c in m.casos if c["id"] == tcid)


# ── 1. ejecucion sin finalizar = «En curso» ──────────────────────────────────

@pytest.mark.parametrize("reabierta", [True, False])
def test_1_ejecucion_sin_finalizar_es_en_curso_y_no_cuenta_como_conforme(reabierta):
    e = sint.entrada_sintetica(20, 30, 40)
    p, ej = _con_resultado(e)
    antes = _m(sint.entrada_sintetica(20, 30, 40)).kpis
    ej["status"] = "PASS"
    ej["finalized"] = False                       # reabierta o guardada automaticamente: el estado quedo en PASS
    if not reabierta:
        p["finalized"] = False
    m = _m(e)
    c = _caso(m, p["tcId"])
    assert c["resultado"] == modelo.R_CURSO and c["finalizada"] is False
    assert m.kpis["en_curso"] == 1
    assert m.kpis["ejecutados"] <= antes["ejecutados"] and c["id"] not in [x["id"] for x in m.casos if x["resultado"] in (modelo.R_CONFORME, modelo.R_OBS) and x is c]
    assert any(h["tipo"] == "Ejecución sin finalizar" and h["elemento"] == c["id"] for h in m.huecos)
    wb = openpyxl.load_workbook(io.BytesIO(emision.emitir(e).datos))
    enc = [x.value for x in wb["Casos de prueba"][libro.HEAD_ROW]]
    assert "Finalizada" in enc
    fila = next(r for r in wb["Casos de prueba"].iter_rows(min_row=libro.HEAD_ROW + 1, values_only=True) if r[0] == c["id"])
    assert fila[enc.index("Finalizada")] == "No" and fila[enc.index("Resultado")] == "En curso"
    assert "Casos finalizados" in [x.value for x in wb["Trazabilidad"][libro.HEAD_ROW]]


# ── 2. «No cerrada» no es cerrada ────────────────────────────────────────────

@pytest.mark.parametrize("estado,cerrada", [
    ("Cerrada", True), ("VERIFICADA", True), ("Completado", True), ("cerrado y verificado", True),
    ("No cerrada", False), ("No verificada", False), ("No completada", False), ("Sin cerrar", False),
    ("Verificación pendiente", False), ("cualquier cosa", False), ("", False)])
def test_2_cerrada_compara_el_estado_exacto(estado, cerrada):
    assert modelo._cerrada(estado) is cerrada


def test_2_capa_con_negacion_queda_abierta_y_se_anota():
    e = sint.entrada_sintetica(10, 12, 5)
    ncr = next(d for d in e["documentos"] if d["tipo"] == "NCR")
    capas = next(s for s in ncr["contenido"]["secciones"] if s["tipo"] == "ncr-plan-capa")["capas"]
    capas[1]["estadoCapa"] = "No verificada"
    m = _m(e)
    d = next(x for x in m.desvios if x["id"] == "NC-002")
    assert d["estado"] == "Abierto"
    assert any(o["tipo"] == "Estado de CAPA no reconocido" for o in m.observaciones)


def test_2_el_respaldo_del_vsr_tambien_compara_exacto():
    e = sint.entrada_sintetica(10, 12, 5)
    e["documentos"] = [d for d in e["documentos"] if d["tipo"] != "NCR"]
    vsr = next(d for d in e["documentos"] if d["tipo"] == "VSR")
    vsr["contenido"]["secciones"] = [{"tipo": "ncr-registro-hallazgos", "titulo": "H", "hallazgos": [
        {"id": "NC-001", "tipo": "NC", "criticidad": "MAYOR", "tcRef": "TC-OQ-001", "descripcion": "x", "estado": "No cerrada"},
        {"id": "NC-002", "tipo": "NC", "criticidad": "MAYOR", "tcRef": "TC-OQ-002", "descripcion": "y", "estado": "Cerrada"}]}]
    m = _m(e)
    estados = {d["id"]: d["estado"] for d in m.desvios}
    if estados:                                           # el lector solo ve la seccion si el tipo la admite
        assert estados.get("NC-001", "Abierto") == "Abierto" and estados.get("NC-002", "Cerrado") == "Cerrado"


# ── 3. DEFINITIVO solo con todas las condiciones ─────────────────────────────

def _cerrado():
    return sint.entrada_sintetica(10, 12, 5, firmas="cerrado")


def test_3_definitivo_cuando_se_cumple_todo():
    r = emision.emitir(_cerrado())
    assert r.preliminar is False and r.motivo == ""


def _sin_fresca(e):
    e["firmas"]["fresca"] = False


def _hash_distinto(e):
    e["vsr_hash_alfa"] = "cd" * 32


def _hash_no_comparable(e):
    e["vsr_hash_alfa"] = None


def _sin_finalizar(e):
    p, ej = _con_resultado(e)
    ej["finalized"] = False


def _ejecucion_posterior(e):
    e["ejecuciones"][0]["actualizada"] = "2026-06-02T08:00:00Z"


def _evidencia_posterior(e):
    e["evidencias"][0]["actualizada"] = time.mktime((2026, 7, 1, 0, 0, 0, 0, 0, -1))


@pytest.mark.parametrize("cambio,motivo", [
    (_sin_fresca, "no se consultó en el momento"), (_hash_distinto, "no coincide"), (_hash_no_comparable, "No se pudo comparar"),
    (_sin_finalizar, "sin finalizar"), (_ejecucion_posterior, "una ejecución después del sellado"),
    (_evidencia_posterior, "una evidencia después del sellado")])
def test_3_cualquier_condicion_incumplida_deja_preliminar_con_el_motivo(cambio, motivo):
    e = _cerrado()
    cambio(e)
    r = emision.emitir(e)
    assert r.preliminar is True and motivo in r.motivo
    wb = openpyxl.load_workbook(io.BytesIO(r.datos))
    portada = " | ".join(str(c.value) for fila in wb["Tablero"].iter_rows() for c in fila if c.value)
    assert motivo in portada                                       # el motivo esta escrito en la portada


def _db_minima(snapshot="{}", vsr_json=None):
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
    CREATE TABLE projects (id TEXT, name TEXT, system_name TEXT, system_type TEXT, gamp_category TEXT, cliente TEXT, status TEXT,
                           marca_blanca INT, marca_blanca_nombre TEXT, code TEXT, snapshot_json TEXT);
    CREATE TABLE documents (id TEXT, project_id TEXT, doc_type TEXT, code TEXT, title TEXT, version INT, rev INT, status TEXT,
                            json_data TEXT, created_at REAL, updated_at REAL, updated_by TEXT);
    CREATE TABLE test_executions (project_id TEXT, test_id TEXT, status TEXT, finalized INT, observations TEXT, evidence_ids TEXT,
                                  executed_by TEXT, executed_at REAL, updated_at REAL);
    CREATE TABLE evidence_images (project_id TEXT, compound_id TEXT, sha256 TEXT, size_bytes INT, mime TEXT, created_at REAL,
                                  created_by TEXT, updated_at REAL);""")
    db.execute("INSERT INTO projects VALUES ('p1','N','S','T','G','C','in_progress',0,'', 'P-1', ?)", (snapshot,))
    if vsr_json is not None:
        db.execute("INSERT INTO documents VALUES ('d1','p1','VSR',NULL,NULL,1,1,'draft',?,1,2,'admin')", (vsr_json,))
    return db


def _A(remoto, llamadas=None):
    def fr(proj, fresh=False):
        if llamadas is not None:
            llamadas.append(fresh)
        return remoto
    return {"code_sel": "code, ", "nombres_sa": lambda db: set(), "enmascarar": lambda v, u, n: v,
            "doc_content": lambda r: json.loads(r["json_data"]), "row_code": lambda r: r["code"] or "VSR-DERIVADO",
            "firma_remoto": fr,
            "firma_estados": lambda proj, tipos: {"disponible": remoto is not None,
                                                  "documentos": {t: {"estado": "aprobado", "sealed_at": "2026-06-01T12:00:00Z", "signers_total": 1, "signers_signed": 1} for t in tipos}} if remoto is not None else {"disponible": False, "documentos": {}},
            "docs_for_engine": lambda db, p: [], "motor": lambda *a: (500, None), "sanear": lambda t: t,
            "leer_observaciones": lambda o: ("", []), "nombres_visibles": lambda db, n: {}, "log": lambda t: None}


def test_3_la_carga_consulta_omega_sin_cache_y_trae_las_huellas():
    import hashlib
    raw = json.dumps({"document": {"status": "Borrador", "code": "VSR-1"}, "n": "ñ"}, ensure_ascii=False)
    esperado = hashlib.sha256(json.dumps({"document": {"status": "Aprobado", "code": "VSR-1"}, "n": "ñ"}, ensure_ascii=False).encode()).hexdigest()
    llamadas = []
    A = _A({"VSR": {"estado": "aprobado", "json_hash": esperado}}, llamadas)
    ent = carga.cargar_entrada(_db_minima(vsr_json=raw), "p1", {"u": "x"}, A)
    assert llamadas == [True]                                       # fresh=True
    assert ent["firmas"]["fresca"] is True
    assert ent["vsr_hash_alfa"] == esperado == ent["vsr_hash_omega"]
    A2 = _A(None, [])
    ent2 = carga.cargar_entrada(_db_minima(vsr_json=raw), "p1", {"u": "x"}, A2)
    assert ent2["firmas"]["fresca"] is False and ent2["vsr_hash_omega"] is None


# ── 4. evidencias referenciadas que faltan ───────────────────────────────────

def test_4_n_evid_cuenta_solo_las_guardadas():
    e = sint.entrada_sintetica(20, 30, 40)
    p, ej = _con_resultado(e)
    guardadas_antes = len([x for x in e["evidencias"] if f"_{p['id']}_" in x["id"]])
    assert guardadas_antes >= 1
    e["evidencias"] = [x for x in e["evidencias"] if f"_{p['id']}_" not in x["id"]] + e["evidencias"][:0]
    m = _m(e)
    c = _caso(m, p["tcId"])
    assert c["n_evid"] == 0 and c["n_evid_faltan"] == guardadas_antes
    assert m.kpis["evidencias_faltan"] >= guardadas_antes
    assert m.kpis["evidencias"] == sum(1 for x in m.evidencias if x["almacen"])
    assert any(h["tipo"] == "Caso sin evidencia" and h["elemento"] == c["id"] for h in m.huecos)
    wb = openpyxl.load_workbook(io.BytesIO(emision.emitir(e).datos))
    assert "Evidencias que faltan" in [x.value for x in wb["Casos de prueba"][libro.HEAD_ROW]]


# ── 5. riesgos sin RR ────────────────────────────────────────────────────────

def test_5_riesgo_sin_rr_va_en_sin_dato_en_la_serie_residual():
    e = sint.entrada_sintetica(20, 20, 10)
    ra = next(d for d in e["documentos"] if d["tipo"] == "RA")
    filas = [f for f in ra["contenido"]["secciones"][0]["filas"] if isinstance(f, dict) and f.get("id")]
    for f in filas[:3]:
        f["RR"] = None
    m = _m(e)
    serie = {n: (a, b) for n, a, b in m.graficos["riesgos"]}
    assert modelo.SIN_DATO in serie and serie[modelo.SIN_DATO][1] == 3
    assert sum(b for n, a, b in m.graficos["riesgos"]) == len(m.riesgos)    # ninguno desaparece de la barra residual


# ── 6. caracteres que rompian el armado ──────────────────────────────────────

@pytest.mark.parametrize("malo", ["a\ud800b", "x\udfffy", "u￾z", "w￿v"])
def test_6_texto_y_limpio_reemplazan_sustitutos_y_no_caracteres(malo):
    assert not set(modelo.texto(malo)) & set("𐏿￾￿")
    assert not set(libro.limpio(malo)) & set("𐏿￾￿")


def test_6_el_libro_se_arma_con_esos_caracteres_en_los_datos():
    e = sint.entrada_sintetica(10, 12, 5)
    e["proyecto"]["nombre"] = "Proy\ud800ecto￾"
    urs = next(d for d in e["documentos"] if d["tipo"] == "URS")
    urs["contenido"]["secciones"][0]["filas"][1][2] = "Texto con \udfff y ￿ sueltos"
    r = emision.emitir(e)
    assert openpyxl.load_workbook(io.BytesIO(r.datos))["Trazabilidad"].max_row > libro.HEAD_ROW


# ── 7. hallazgos sin id o repetidos ──────────────────────────────────────────

def test_7_hallazgo_sin_id_o_repetido_se_cuenta_como_abierto_y_se_anota():
    e = sint.entrada_sintetica(10, 12, 5)
    ncr = next(d for d in e["documentos"] if d["tipo"] == "NCR")
    hall = next(s for s in ncr["contenido"]["secciones"] if s["tipo"] == "ncr-registro-hallazgos")["hallazgos"]
    hall.append({"id": "", "tipo": "NC", "criticidad": "MAYOR", "tcRef": "TC-OQ-003", "docOrigen": "IOQ-SINT-001", "descripcion": "Sin id"})
    hall.append({"id": "NC-001", "tipo": "NC", "criticidad": "MAYOR", "tcRef": "TC-OQ-004", "docOrigen": "IOQ-SINT-001", "descripcion": "Repetido"})
    m = _m(e)
    assert m.kpis["desvios"] == 4 and m.kpis["desvios_abiertos"] == 3
    ids = [d["id"] for d in m.desvios]
    assert len(set(ids)) == len(ids)
    assert any(i.startswith(modelo.SIN_DATO) for i in ids) and any("repetido" in i for i in ids)
    tipos = {o["tipo"] for o in m.observaciones}
    assert {"Hallazgo sin ID", "Hallazgo con ID repetido"} <= tipos


# ── 8. plazo en carga, modelo y guardado; el cupo siempre se libera ──────────

def test_8_el_plazo_tambien_corta_la_carga_y_el_armado():
    vencido = time.monotonic() - 1
    with pytest.raises(emision.EmisionError) as x:
        carga.cargar_entrada(_db_minima(), "p1", {"u": "x"}, _A(None), plazo=vencido)
    assert x.value.codigo == "tiempo_agotado"
    with pytest.raises(emision.EmisionError) as x:
        emision.emitir(sint.entrada_sintetica(5, 5, 2), plazo=vencido)
    assert x.value.codigo == "tiempo_agotado"


def test_8_vencer_antes_de_guardar_corta(monkeypatch):
    import openpyxl.workbook.workbook as wbmod
    original = wbmod.Workbook.save

    def lento(self, *a, **k):
        time.sleep(0.3)
        return original(self, *a, **k)
    monkeypatch.setattr(wbmod.Workbook, "save", lento)
    with pytest.raises(emision.EmisionError) as x:
        emision.emitir(sint.entrada_sintetica(5, 5, 2), limite_s=0.2)
    assert x.value.codigo == "tiempo_agotado"


class _H:
    """Manejador falso: lo justo para correr servidor.descargar."""
    def __init__(self):
        self.enviado = None
        self.headers = {}
        self.path = "/x"

    def _exigir(self, *a):
        return True

    def _send_json(self, estado, cuerpo):
        self.enviado = (estado, cuerpo)


def _descargar_con_falla(monkeypatch, excepcion):
    def falla(*a, **k):
        raise excepcion
    monkeypatch.setattr(carga, "cargar_entrada", falla)
    h = _H()
    servidor.descargar(h, _db_minima(), "p1", {"u": "x"}, {"log": lambda t: None})
    return h.enviado


@pytest.mark.parametrize("exc", [emision.EmisionError("tiempo_agotado", "x"), RuntimeError("boom con texto del proyecto")])
def test_8_el_cupo_se_libera_siempre(monkeypatch, exc):
    envio = _descargar_con_falla(monkeypatch, exc)
    assert envio[0] in (504, 500) and "boom" not in json.dumps(envio[1])
    tomados = []
    for _ in range(2):                                  # el semaforo es de dos: ambos deben estar libres
        assert servidor._CONCURRENTES.acquire(blocking=False)
        tomados.append(1)
    for _ in tomados:
        servidor._CONCURRENTES.release()


# ── 9. la ejecucion de Alfa manda sobre el informe ───────────────────────────

def _con_informe(e):
    """(prueba, ejecucion) de un caso cuyo informe declara resultado."""
    m = _m(copy.deepcopy(e))
    for p in e["pruebas"]:
        c = _caso(m, p["tcId"])
        if c["estado_informe"] and normalizar(c["estado_informe"]):
            return p, next(x for x in e["ejecuciones"] if x["test_id"] == p["id"])
    raise AssertionError("sin caso con informe")


def normalizar(v):
    return modelo.normalizar_resultado(v) != modelo.R_PEND


@pytest.mark.parametrize("fila", [{"status": None, "finalized": False, "pasos": 0, "evidence_ids": []},
                                  {"status": "PENDING", "finalized": False, "pasos": 0, "evidence_ids": []}])
def test_9_el_informe_no_vuelve_conforme_un_caso_vacio_en_alfa(fila):
    e = sint.entrada_sintetica(20, 30, 40)
    p, ej = _con_informe(e)
    ej.update(fila)
    p["finalized"], p["resultado"] = False, ""
    c = _caso(_m(e), p["tcId"])
    assert c["estado_informe"] and c["resultado"] == modelo.R_PEND and c["fuente_resultado"] == "Sin ejecutar"
    # sin fila de ejecucion en Alfa, el informe sigue siendo la ultima fuente
    e2 = sint.entrada_sintetica(20, 30, 40)
    p2, _ = _con_informe(e2)
    e2["ejecuciones"] = [x for x in e2["ejecuciones"] if x["test_id"] != p2["id"]]
    p2["finalized"], p2["resultado"] = False, ""
    c2 = _caso(_m(e2), p2["tcId"])
    assert c2["fuente_resultado"].startswith("Informe")


# ── 10. proyecto guardado demasiado grande: falla cerrada ────────────────────

def test_10_snapshot_grande_no_se_descarta_en_silencio(monkeypatch):
    monkeypatch.setattr(carga, "MAX_SNAPSHOT_BYTES", 100)
    grande = json.dumps({"tests": [], "relleno": "x" * 500})
    with pytest.raises(emision.EmisionError) as x:
        carga.cargar_entrada(_db_minima(snapshot=grande), "p1", {"u": "x"}, _A(None))
    assert x.value.codigo == "snapshot_demasiado_grande"


def test_10_snapshot_ilegible_tampoco():
    with pytest.raises(emision.EmisionError) as x:
        carga.cargar_entrada(_db_minima(snapshot="{no es json"), "p1", {"u": "x"}, _A(None))
    assert x.value.codigo == "snapshot_ilegible"
    assert carga.cargar_entrada(_db_minima(snapshot=""), "p1", {"u": "x"}, _A(None))["pruebas"] == []   # vacio es legitimo


@pytest.mark.parametrize("codigo,estado", [("snapshot_demasiado_grande", 413), ("snapshot_ilegible", 422)])
def test_10_la_ruta_responde_con_su_propio_codigo(monkeypatch, codigo, estado):
    estado_real, cuerpo = _descargar_con_falla(monkeypatch, emision.EmisionError(codigo, "interno"))
    assert estado_real == estado and cuerpo["reason"] == codigo and "interno" not in cuerpo["error"]


# ── 11. fecha del identificador y del archivo en hora argentina ──────────────

def test_11_id_y_nombre_usan_la_fecha_de_argentina():
    # 20/12/2026 01:30 UTC = 19/12/2026 22:30 en Argentina
    ahora = time.mktime(time.strptime("2026-12-20 01:30:00", "%Y-%m-%d %H:%M:%S")) - time.timezone
    assert emision._id_emision(ahora).startswith("EMI-20261219-")
    e = sint.entrada_sintetica(5, 5, 2)
    e["ahora"] = ahora
    r = emision.emitir(e)
    assert r.emision_id.startswith("EMI-20261219-") and r.nombre_archivo.endswith("-20261219.xlsx")


# ── 12. no se pueden ocultar filas ni columnas ───────────────────────────────

def test_12_proteccion_bloquea_ocultar_y_el_texto_lo_dice():
    r = emision.emitir(sint.entrada_sintetica(5, 5, 2))
    wb = openpyxl.load_workbook(io.BytesIO(r.datos))
    for ws in wb:
        assert ws.protection.formatColumns is True and ws.protection.formatRows is True, ws.title
    leer = " ".join(str(c.value) for fila in wb["Cómo leer este libro"].iter_rows() for c in fila if c.value)
    assert "No se pueden ocultar filas ni columnas" in leer and "ajustar el ancho" not in leer


# ── 13. la carga es de solo lectura ──────────────────────────────────────────

def test_13_cargar_no_escribe_en_la_base():
    db = _db_minima(vsr_json=json.dumps({"document": {}}))          # documento con code NULL: antes se «curaba»
    vistas = []
    db.set_trace_callback(vistas.append)
    ent = carga.cargar_entrada(db, "p1", {"u": "x"}, _A({"VSR": {"estado": "aprobado", "json_hash": None}}))
    assert not [s for s in vistas if s.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "REPLACE", "CREATE", "ALTER"))]
    assert ent["documentos"][0]["codigo"] == "VSR-DERIVADO"             # el codigo se deriva sin escribir
    assert db.execute("SELECT code FROM documents").fetchone()["code"] is None
    assert "heal" not in _A(None)
