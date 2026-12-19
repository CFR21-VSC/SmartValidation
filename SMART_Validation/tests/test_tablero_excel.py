"""Tablero de trazabilidad (Excel): modelo, hojas, hipervinculos, proteccion, huella y casos incompletos.

Sin servidor ni base de datos real: datos sinteticos (tests/_tablero_sintetico.py). Las rutas HTTP se prueban en
test_tablero_excel_rutas.py.
"""
import copy
import io
import os
import re
import sqlite3
import sys
import time
import zipfile

import openpyxl
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # SMART_Validation/

import _tablero_sintetico as sint
from tablero_excel import emision, libro, modelo, proteccion

SHEETS = ["Tablero", "Trazabilidad", "Casos de prueba", "Evidencias", "Riesgos", "Desvíos", "Documentos", "Huecos",
          "Cómo leer este libro", "Observaciones del armado", "Datos de apoyo"]


def _wb(em):
    return openpyxl.load_workbook(io.BytesIO(em.datos))


def _xml(em):
    z = zipfile.ZipFile(io.BytesIO(em.datos))
    return {n: z.read(n) for n in z.namelist()}


def _valores(ws):
    return [[c.value for c in fila] for fila in ws.iter_rows()]


@pytest.fixture(scope="module")
def em():
    return emision.emitir(sint.entrada_sintetica(40, 80, 120))


@pytest.fixture(scope="module")
def m():
    return modelo.armar_modelo(sint.entrada_sintetica(40, 80, 120))


# ── modelo y conteos ─────────────────────────────────────────────────────────

def test_conteos_del_modelo(m):
    k = m.kpis
    assert (k["requisitos"], k["riesgos"], k["casos"], k["evidencias"]) == (40, 40, 80, 120)
    assert k["desvios"] == 2 and k["desvios_abiertos"] == 1 and k["desvios_cerrados"] == 1
    assert k["sin_cobertura"] == 2                              # URS-NF-002 y URS-NF-004 (1 de cada 20 sin caso)
    assert k["ejecutados"] + k["pendientes"] == k["casos"]
    assert k["pct_ejecutado"] == pytest.approx(k["ejecutados"] / 80)
    assert k["conformes"] + k["no_conformes"] <= k["ejecutados"]
    assert m.preliminar is True


def test_trazabilidad_une_requisito_riesgo_caso_y_desvio(m):
    q = next(x for x in m.requisitos if x["id"] == "URS-001")
    assert q["ras"] == ["RA-001"] and q["frs"] == ["FRS-001"]
    assert q["n_casos"] >= 1
    assert q["cubierto"] is True
    sin = [x for x in m.requisitos if not x["cubierto"]]
    assert {x["id"] for x in sin} == {"URS-NF-002", "URS-NF-004"}
    assert all(x["resultado"] == "Sin caso" for x in sin)
    d = next(x for x in m.desvios if x["id"] == "NC-001")
    assert d["estado"] == "Abierto" and d["casos"] and d["urs"]


def test_resultado_prioridad_ejecucion_sobre_informe():
    e = sint.entrada_sintetica(3, 5, 0)
    m1 = modelo.armar_modelo(e)
    c = next(x for x in m1.casos if x["fuente_resultado"] == "Ejecución en Alfa")
    assert c["ejecutor"] == "Ana Analista" and c["fecha_ejec"]
    # sin ejecuciones, el resultado sale del informe
    e2 = copy.deepcopy(e)
    e2["ejecuciones"], e2["pruebas"] = [], []
    m2 = modelo.armar_modelo(e2)
    assert any(x["fuente_resultado"].startswith("Informe") for x in m2.casos)


@pytest.mark.parametrize("v,esperado", [("PASS", "Conforme"), ("Pasa", "Conforme"), ("OBS", "Conforme con observaciones"),
                                        ("FAIL", "No conforme"), ("No pasa", "No conforme"), ("", "Pendiente"), (None, "Pendiente"),
                                        ("N/A", "No aplica"), ("raro", "Otro resultado")])
def test_normalizar_resultado(v, esperado):
    assert modelo.normalizar_resultado(v) == esperado


def test_huecos_cubren_los_tipos_pedidos(m):
    tipos = {h["tipo"] for h in m.huecos}
    assert "Requisito sin ningún caso de prueba" in tipos
    assert "Caso sin evidencia" in tipos
    assert "Caso no conforme sin desvío" in tipos
    assert all(h["severidad"] in ("Crítico", "Mayor", "Menor") for h in m.huecos)


def test_huecos_toman_el_paquete_de_coherencia_cuando_llega():
    e = sint.entrada_sintetica(5, 4, 3)
    e["pack"] = {"coverage": {"ursWithoutIQ": ["URS-002", "URS-003"], "ursWithoutOQ": ["URS-002"], "ursWithoutPQ": ["URS-002"],
                              "raWithoutTc": ["RA-002"]},
                 "validReferenceIds": {"outOfScopeUrsIds": []},
                 "referenceErrors": [{"tcId": "TC-OQ-001", "issue": "Referencia a URS-999 que NO existe en el URS", "severity": "CRITICO"}],
                 "sequenceGaps": [{"prefix": "RA", "missing": ["RA-004"], "detail": "Secuencia RA tiene saltos"}],
                 "blockingIssues": [{"tipo": "id_mal_formado", "documento": "URS", "valor": "urs-9", "sugerencia": "URS-009"}]}
    mm = modelo.armar_modelo(e)
    por_tipo = {}
    for h in mm.huecos:
        por_tipo.setdefault(h["tipo"], []).append(h)
    assert [h["elemento"] for h in por_tipo["Requisito sin ningún caso de prueba"]] == ["URS-002"]
    assert por_tipo["Requisito sin ningún caso de prueba"][0]["fuente"] == "Motor de coherencia"
    assert por_tipo["Referencia a un ID inexistente"][0]["elemento"] == "TC-OQ-001"
    assert "Saltos o duplicados en la numeración" in por_tipo and "ID mal formado" in por_tipo
    assert not any("no estuvo disponible" in o["detalle"] for o in mm.observaciones)


def test_evidencia_referenciada_que_falta_y_evidencia_huerfana():
    e = sint.entrada_sintetica(5, 4, 6)
    quitada = e["evidencias"].pop(0)                                   # la prueba la referencia pero no esta en el almacen
    e["evidencias"].append({"id": sint.PROYECTO + "_otra_cosa", "sha256": "a" * 64, "size": 10, "mime": "image/png",
                            "creada": time.time(), "creada_por": "x"})   # guardada sin caso
    mm = modelo.armar_modelo(e)
    tipos = {h["tipo"] for h in mm.huecos}
    assert "Evidencia referenciada que falta en el almacén" in tipos and "Evidencia sin caso asociado" in tipos
    ev = next(x for x in mm.evidencias if x["id"] == quitada["id"])
    assert ev["estado"] == "Referenciada, falta en el almacén"
    assert next(x for x in mm.evidencias if x["id"].endswith("otra_cosa"))["estado"] == "Guardada, sin caso asociado"


# ── hojas ────────────────────────────────────────────────────────────────────

def test_hojas_nombres_y_orden(em):
    wb = _wb(em)
    assert wb.sheetnames == SHEETS
    assert all(len(n) <= 31 for n in wb.sheetnames)
    assert wb["Datos de apoyo"].sheet_state == "hidden"
    assert all(wb[n].sheet_state == "visible" for n in SHEETS[:-1])


def test_cada_hoja_tiene_sus_filas_y_encabezados_fijos(em, m):
    wb = _wb(em)
    base = libro.HEAD_ROW + 1
    esperado = {"Trazabilidad": len(m.requisitos), "Casos de prueba": len(m.casos), "Evidencias": len(m.evidencias),
                "Riesgos": len(m.riesgos), "Desvíos": len(m.desvios), "Documentos": len(m.documentos), "Huecos": len(m.huecos),
                "Observaciones del armado": len(m.observaciones)}
    for nombre, n in esperado.items():
        ws = wb[nombre]
        assert ws.max_row == base + n - 1, nombre
        assert ws.freeze_panes and ws.freeze_panes.endswith(str(base)), nombre
        assert ws.auto_filter.ref and ws.auto_filter.ref.startswith(f"A{libro.HEAD_ROW}:"), nombre
        assert ws.print_title_rows.replace("$", "") == f"{libro.HEAD_ROW}:{libro.HEAD_ROW}"
        assert ws.page_setup.orientation == "landscape" and ws.print_area
        assert "Página &P de &N" in (ws.oddFooter.center.text or "")
        assert "SINT-001" in (ws.oddHeader.left.text or "")
    assert esperado["Documentos"] >= 9


def test_columnas_de_trazabilidad_y_casos(em):
    wb = _wb(em)
    enc = [c.value for c in wb["Trazabilidad"][libro.HEAD_ROW]]
    for col in ("Requisito (URS)", "Requisito(s) FRS", "Riesgo(s) RA y su nivel", "Casos IQ", "Casos OQ", "Casos PQ", "Resultado global",
                "Evidencias", "Desvío(s) NCR", "Deriva de", "Dónde está"):
        assert col in enc, col
    enc = [c.value for c in wb["Casos de prueba"][libro.HEAD_ROW]]
    for col in ("Caso de prueba", "Fase", "Título", "Requisito(s) de origen", "Riesgo de origen", "Criticidad (nivel de riesgo)", "Resultado",
                "Ejecutó", "Fecha y hora de ejecución", "Evidencias", "Dónde encontrar la evidencia", "Desvío asociado"):
        assert col in enc, col
    fila = [c.value for c in wb["Trazabilidad"][libro.HEAD_ROW + 1]]
    assert fila[0] == "URS-001" and "RA-001" in fila[6] and fila[16].startswith("URS-SINT-001")


def test_tablero_portada(em, m):
    ws = _wb(em)["Tablero"]
    textos = " | ".join(str(v) for fila in _valores(ws) for v in fila if v not in (None, ""))
    assert "PRELIMINAR" in textos and "validación no cerrada" in textos
    for t in ("Proyecto sintético", "Sistema Sintético", "Cliente de prueba S.A.", "Admin de Prueba", em.emision_id,
              "Verificable contra el registro de auditoría de Alfa" if False else "verificable contra el registro de auditoría de Alfa"):
        assert t in textos, t
    nums = [v for fila in _valores(ws) for v in fila if isinstance(v, (int, float))]
    for esperado in (40, 80, 120):
        assert esperado in nums
    assert len(ws._charts) == 6                                   # cobertura, fase, riesgos, desvios, evidencias, avance
    assert "URS-SINT-001" in textos and "Aprobado y sellado" in textos and "En revisión" in textos


def test_graficos_solo_con_datos():
    vacio = emision.emitir({"proyecto": {"id": "p", "nombre": "Vacío"}})
    assert len(_wb(vacio)["Tablero"]._charts) == 0
    e = sint.entrada_sintetica(10, 12, 5)
    for d in e["documentos"]:
        if d["tipo"] == "RA":
            for s in d["contenido"]["secciones"]:
                for f in s["filas"]:
                    f.pop("RR", None)
    n = len(_wb(emision.emitir(e))["Tablero"]._charts)
    assert 0 < n < 6                                              # sin riesgo residual no hay grafico de riesgos antes/despues


def test_formato_condicional_con_texto(em):
    ws = _wb(em)["Casos de prueba"]
    reglas = [r for rng in ws.conditional_formatting for r in rng.rules]
    assert len(reglas) >= 8
    # el estado va escrito como texto (no solo color)
    col = [c.value for c in ws["H"][libro.HEAD_ROW:]]
    assert {"Conforme", "No conforme"} <= set(col)


# ── hipervinculos ────────────────────────────────────────────────────────────

def test_hipervinculos_internos_apuntan_a_la_fila_correcta(em):
    wb = _wb(em)
    tz, casos = wb["Trazabilidad"], wb["Casos de prueba"]
    n = 0
    for fila in tz.iter_rows(min_row=libro.HEAD_ROW + 1):
        for c in fila:
            if c.hyperlink is not None and c.hyperlink.location and c.hyperlink.location.startswith("'Casos de prueba'!"):
                ref = c.hyperlink.location.split("!")[1]
                destino = casos[ref]
                if c.column == 1:        # el ID del requisito lleva a un caso que lo cita
                    assert c.value in casos.cell(row=destino.row, column=5).value.split("\n"), (c.coordinate, c.value)
                else:
                    assert destino.value == str(c.value).split("\n")[0], (c.coordinate, c.value, destino.value)
                n += 1
    assert n > 40
    ev = wb["Evidencias"]
    for c in ev["B"][libro.HEAD_ROW:libro.HEAD_ROW + 15]:
        if c.hyperlink is not None:
            assert casos[c.hyperlink.location.split("!")[1]].value == c.value
    for ws in wb:
        for fila in ws.iter_rows():
            for c in fila:
                if c.hyperlink is not None:
                    assert c.hyperlink.location and not c.hyperlink.target, (ws.title, c.coordinate)


def test_sin_vinculos_externos_ni_macros_ni_formulas(em):
    for nombre, datos in _xml(em).items():
        if nombre.endswith(".rels"):
            assert b"External" not in datos, nombre
        assert not nombre.endswith(".bin") and "vba" not in nombre.lower(), nombre
        if nombre.startswith("xl/worksheets/sheet"):
            assert b"<f>" not in datos and b"<f " not in datos, nombre
    assert b"vbaProject" not in b"".join(_xml(em).values())


# ── proteccion ───────────────────────────────────────────────────────────────

def test_proteccion_en_todas_las_hojas_y_en_el_libro(em):
    wb = _wb(em)
    assert wb.security is not None and wb.security.lockStructure is True
    assert wb.security.workbookAlgorithmName == "SHA-512" and wb.security.workbookSpinCount == proteccion.VUELTAS
    for ws in wb:
        p = ws.protection
        assert p.sheet is True and p.objects is True and p.scenarios is True, ws.title
        assert p.algorithmName == "SHA-512" and p.hashValue and p.saltValue, ws.title
        assert p.password is None                       # nada del esquema viejo, debil
        assert p.autoFilter is False and p.selectLockedCells is False and p.formatColumns is True and p.formatRows is True
        assert p.insertRows and p.deleteRows and p.formatCells and p.sort
    # ninguna celda desbloqueada: nada es editable
    for ws in wb:
        for fila in ws.iter_rows():
            assert all(c.protection.locked for c in fila), ws.title


def test_la_contrasena_no_aparece_en_ningun_lado(monkeypatch):
    capturada = []
    real = proteccion.generar_clave

    def espia():
        c = real()
        capturada.append(c)
        return c
    monkeypatch.setattr(proteccion, "generar_clave", espia)
    e = emision.emitir(sint.entrada_sintetica(10, 12, 5))
    assert len(capturada) == 1 and len(capturada[0]) >= 30
    clave = capturada[0].encode()
    for nombre, datos in _xml(e).items():
        assert clave not in datos, nombre
        assert clave.lower() not in datos.lower(), nombre
    assert clave.decode() not in emision.detalle_auditoria(e)
    assert clave.decode() not in repr(vars(e)).replace(repr(e.datos), "")
    # otra emision, otra clave y otra sal
    e2 = emision.emitir(sint.entrada_sintetica(10, 12, 5))
    assert capturada[0] != capturada[1]
    assert _wb(e).security.workbookSaltValue != _wb(e2).security.workbookSaltValue


def test_hash_de_proteccion_es_reproducible_con_la_clave():
    import base64
    sal = b"0123456789abcdef"
    assert proteccion.calcular_hash("clave", sal, 10) == proteccion.calcular_hash("clave", sal, 10)
    assert proteccion.calcular_hash("clave", sal, 10) != proteccion.calcular_hash("otra", sal, 10)
    assert len(base64.b64decode(proteccion.calcular_hash("clave", sal, 10))) == 64


# ── inyeccion de formulas ────────────────────────────────────────────────────

PELIGROSOS = ["=HYPERLINK(\"http://x\",\"a\")", "+cmd|' /C calc'!A0", "-2+3", "@SUM(1+1)", "\t=1+1", "\r=1+1", "=1+1"]


def test_texto_que_empieza_con_simbolo_de_formula_queda_literal():
    e = sint.entrada_sintetica(8, 8, 2)
    urs = next(d for d in e["documentos"] if d["tipo"] == "URS")["contenido"]
    filas = [f for f in urs["secciones"][0]["filas"] if isinstance(f, list)]
    for fila, mal in zip(filas, PELIGROSOS):
        fila[2] = mal
    ra = next(d for d in e["documentos"] if d["tipo"] == "RA")["contenido"]
    ra["secciones"][0]["filas"][1]["peligro"] = "=SUM(A1:A9)"
    e["proyecto"]["nombre"] = "=cmd()"
    e["proyecto"]["cliente"] = "@cliente"
    e["emisor"] = "+emisor"
    em2 = emision.emitir(e)
    wb = _wb(em2)
    for ws in wb:
        for fila in ws.iter_rows():
            for c in fila:
                assert c.data_type != "f", (ws.title, c.coordinate, c.value)
    vals = {c.value for fila in wb["Trazabilidad"].iter_rows() for c in fila if isinstance(c.value, str)}
    for mal in PELIGROSOS[:5]:
        assert mal.strip() in {v.strip() for v in vals}, mal           # el texto esta, sin interpretarse
    assert "=SUM(A1:A9)" in {c.value for fila in wb["Riesgos"].iter_rows() for c in fila}
    for nombre, datos in _xml(em2).items():
        if nombre.startswith("xl/worksheets/sheet"):
            assert b"<f>" not in datos and b"<f " not in datos, nombre


def test_poner_escribe_literal_y_limpia_caracteres_ilegales():
    wb = openpyxl.Workbook()
    ws = wb.active
    for i, t in enumerate(PELIGROSOS + ["texto\x00con\x0bcontrol", "x" * 50000], 1):
        c = libro.poner(ws, i, 1, t)
        assert c.data_type == "s"
    assert len(ws.cell(row=len(PELIGROSOS) + 2, column=1).value) <= libro.MAX_CELDA
    assert "\x00" not in ws.cell(row=len(PELIGROSOS) + 1, column=1).value
    buf = io.BytesIO()
    wb.save(buf)                                                      # no levanta IllegalCharacterError


# ── marca blanca ─────────────────────────────────────────────────────────────

def _todo_el_texto(em):
    return b"\n".join(v for n, v in _xml(em).items() if n.endswith(".xml") or n.endswith(".rels")).decode("utf-8", "replace")


def test_marca_drp_por_defecto(em):
    wb = _wb(em)
    assert wb.properties.creator == "DRP Assurance" and wb.properties.lastModifiedBy == "DRP Assurance"
    assert "DRP Assurance" in _todo_el_texto(em)


def test_marca_blanca_sin_drp_en_ningun_lado():
    e = sint.entrada_sintetica(10, 12, 5, proyecto_extra={"marca_blanca": True, "marca_blanca_nombre": "Marca Propia S.A."})
    r = emision.emitir(e)
    texto = _todo_el_texto(r)
    assert "DRP" not in texto and "drp" not in texto.lower()
    wb = _wb(r)
    assert wb.properties.creator == "Marca Propia S.A."
    assert "Marca Propia S.A." in (wb["Casos de prueba"].oddFooter.left.text or "")
    e2 = sint.entrada_sintetica(10, 12, 5, proyecto_extra={"marca_blanca": True, "marca_blanca_nombre": ""})
    r2 = emision.emitir(e2)
    assert "DRP" not in _todo_el_texto(r2) and _wb(r2).properties.creator == "Alfa"


# ── preliminar / definitivo ──────────────────────────────────────────────────

def _celdas(ws):
    return " | ".join(str(v) for fila in _valores(ws) for v in fila if v not in (None, ""))


@pytest.mark.parametrize("firmas,preliminar,motivo", [
    ("sin", True, "No se pudo confirmar en Omega"), ("parcial", True, "no está aprobado"), ("cerrado", False, "")])
def test_preliminar_o_definitivo(firmas, preliminar, motivo):
    r = emision.emitir(sint.entrada_sintetica(10, 12, 5, firmas=firmas))
    assert r.preliminar is preliminar
    wb = _wb(r)
    for ws in (wb["Tablero"], wb["Casos de prueba"], wb["Huecos"]):
        t = _celdas(ws)
        assert ("PRELIMINAR — validación no cerrada" in t) is preliminar, ws.title
    assert ("PRELIMINAR" in (wb["Tablero"].oddHeader.center.text or "")) is preliminar
    assert ("PRELIMINAR" in (wb["Tablero"].oddFooter.left.text or "")) is preliminar
    if motivo:
        assert motivo in r.motivo
    if not preliminar:
        assert "Versión definitiva" in _celdas(wb["Tablero"])
        assert "Aprobado y sellado" in _celdas(wb["Documentos"])


def test_sin_vsr_es_preliminar():
    e = sint.entrada_sintetica(5, 5, 2, firmas="cerrado")
    e["documentos"] = [d for d in e["documentos"] if d["tipo"] != "VSR"]
    r = emision.emitir(e)
    assert r.preliminar and "VSR" in r.motivo


# ── proyectos incompletos / vacios ───────────────────────────────────────────

@pytest.mark.parametrize("entrada", [None, {}, {"proyecto": None, "documentos": "x"}, {"proyecto": {}, "documentos": [None, 5, {"tipo": None}]},
                                     {"proyecto": {"id": "p"}, "pruebas": "no", "ejecuciones": [None], "evidencias": [1, {"id": None}]}])
def test_proyecto_vacio_o_roto_no_rompe(entrada):
    r = emision.emitir(entrada)
    wb = _wb(r)
    assert wb.sheetnames == SHEETS
    obs = _celdas(wb["Observaciones del armado"])
    assert "Proyecto sin datos de trazabilidad" in obs
    assert "Sin dato" in _celdas(wb["Trazabilidad"])
    assert r.preliminar and r.conteos["requisitos"] == 0


def test_documentos_incompletos_y_ids_mal_formados():
    e = sint.entrada_sintetica(6, 4, 2)
    urs = next(d for d in e["documentos"] if d["tipo"] == "URS")["contenido"]
    filas = [f for f in urs["secciones"][0]["filas"] if isinstance(f, list)]
    filas[0][0] = {"text": "urs-1"}                                   # mal formado pero legible
    filas[1][0] = {"text": "URS-001b"}                                # ilegible
    filas[2][0] = {"text": filas[3][0]["text"]}                       # duplicado
    filas[4][4] = {"text": "rarísimo"}                                # criticidad desconocida
    e["documentos"] = [d for d in e["documentos"] if d["tipo"] not in ("RA", "NCR", "VSR")]
    e["documentos"].append({"tipo": "IOQ", "codigo": "IOQ-X", "contenido": {"secciones": "basura"}})
    e["documentos"].append({"tipo": "FRS", "codigo": "FRS-X", "contenido": None})
    r = emision.emitir(e)
    wb = _wb(r)
    tipos = {c.value for c in wb["Observaciones del armado"]["B"][libro.HEAD_ROW:]}
    assert {"ID mal formado", "ID ilegible", "ID duplicado", "Criticidad no reconocida", "Documento faltante", "Documento sin contenido"} <= tipos
    assert r.preliminar and wb["Riesgos"].max_row == libro.HEAD_ROW + 1          # fila «Sin dato»
    assert "Sin dato" in _celdas(wb["Riesgos"])
    assert "Sin dato" in _celdas(wb["Desvíos"])


def test_lista_de_observaciones_con_tope():
    e = sint.entrada_sintetica(3, 3, 0)
    urs = next(d for d in e["documentos"] if d["tipo"] == "URS")["contenido"]
    urs["secciones"][0]["filas"] += [[{"text": f"urs-{i}x"}, "f", "d", "M", "ALTO"] for i in range(modelo.MAX_OBS + 50)]
    mm = modelo.armar_modelo(e)
    assert len(mm.observaciones) <= modelo.MAX_OBS + 1
    assert mm.observaciones[-1]["tipo"] == "Observaciones omitidas"


# ── huella, emision y verificacion ───────────────────────────────────────────

def test_huella_e_identificador(em):
    import hashlib
    assert em.sha256 == hashlib.sha256(em.datos).hexdigest()
    assert re.fullmatch(r"EMI-\d{8}-[0-9A-F]{8}", em.emision_id)
    assert em.sha256.encode() not in b"".join(_xml(em).values())                # la huella no puede contenerse a si misma
    assert em.emision_id in _celdas(_wb(em)["Tablero"]) and em.emision_id in _celdas(_wb(em)["Cómo leer este libro"])
    assert "Verificable contra el registro de auditoría de Alfa" in _celdas(_wb(em)["Cómo leer este libro"])
    d = emision.detalle_auditoria(em)
    assert em.sha256 in d and em.emision_id in d and "PRELIMINAR" in d and len(d) < 500
    assert "Proyecto sintético" not in d and "Cliente de prueba" not in d        # solo codigos y conteos
    otra = emision.emitir(sint.entrada_sintetica(40, 80, 120))
    assert otra.emision_id != em.emision_id and otra.sha256 != em.sha256


def _db_auditoria():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("CREATE TABLE audit_events (id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT, doc_type TEXT, username TEXT, "
               "action TEXT, detail TEXT, ip TEXT, created_at REAL)")
    return db


def test_verificacion_contra_las_emisiones_registradas(em):
    db = _db_auditoria()
    db.execute("INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) VALUES (?,?,?,?,?,?,?)",
               ("pA", "TABLERO", "adm", emision.ACCION_AUDITORIA, emision.detalle_auditoria(em), "ip", time.time()))
    db.execute("INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) VALUES (?,?,?,?,?,?,?)",
               ("pB", "TABLERO", "otro", emision.ACCION_AUDITORIA, emision.detalle_auditoria(em), "ip", time.time()))
    db.execute("INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) VALUES (?,?,?,?,?,?,?)",
               ("pA", "AEX", "adm", "aex_generado", "SHA-256 " + em.sha256, "ip", time.time()))
    r = emision.buscar_emision(db, "pA", sha256=em.sha256)
    assert len(r) == 1 and r[0]["emision"] == em.emision_id and r[0]["quien"] == "adm" and r[0]["preliminar"] is True
    assert emision.buscar_emision(db, "pA", emision=em.emision_id)[0]["sha256"] == em.sha256
    assert emision.buscar_emision(db, "pC", sha256=em.sha256) == []                # de otro proyecto no figura
    alterado = bytearray(em.datos)
    alterado[100] ^= 1
    import hashlib
    assert emision.buscar_emision(db, "pA", sha256=hashlib.sha256(bytes(alterado)).hexdigest()) == []
    for malo in ("x", "A" * 64, "a" * 63, "' OR 1=1 --", None, 5):
        with pytest.raises(ValueError):
            emision.buscar_emision(db, "pA", sha256=malo)
    for malo in ("EMI-1", "emi-20261219-AAAAAAAA", "EMI-20261219-AAAAAAA%"):
        with pytest.raises(ValueError):
            emision.buscar_emision(db, "pA", emision=malo)
    with pytest.raises(ValueError):
        emision.buscar_emision(db, "pA")


def test_propiedades_del_archivo(em):
    p = _wb(em).properties
    assert p.title.startswith("Tablero de trazabilidad - SINT-001")
    assert p.creator == "DRP Assurance"
    assert "Admin de Prueba" not in "".join(str(getattr(p, k) or "") for k in ("title", "subject", "creator", "lastModifiedBy", "description", "keywords"))
    assert em.emision_id in p.description


def test_nombre_de_archivo_saneado():
    e = sint.entrada_sintetica(3, 3, 0, proyecto_extra={"codigo": "../../Eti<>:\"/\\|?*quetas ñ"})
    r = emision.emitir(e)
    assert re.fullmatch(r"Tablero-trazabilidad-[A-Za-z0-9_-]+-\d{8}\.xlsx", r.nombre_archivo), r.nombre_archivo


def test_limites_de_tiempo_y_de_tamano():
    e = sint.entrada_sintetica(20, 20, 10)
    with pytest.raises(emision.EmisionError) as x:
        emision.emitir(e, limite_s=-1)
    assert x.value.codigo == "tiempo_agotado"
    with pytest.raises(emision.EmisionError) as y:
        emision.emitir(e, max_bytes=1000)
    assert y.value.codigo == "demasiado_grande"


def test_abrir_con_openpyxl_no_da_errores_ni_advertencias(em):
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        wb = openpyxl.load_workbook(io.BytesIO(em.datos))
        for ws in wb:
            list(ws.iter_rows())


def test_proyecto_grande_tiempo_y_tamano():
    e = sint.entrada_sintetica(300, 600, 2000)
    t0 = time.time()
    r = emision.emitir(e)
    seg = time.time() - t0
    print(f"\n[TABLERO GRANDE] 300 requisitos, 600 casos, 2000 evidencias: {seg:.1f} s, {len(r.datos) / 1024:.0f} KB, conteos={r.conteos}")
    assert r.conteos["requisitos"] == 300 and r.conteos["casos"] == 600 and r.conteos["evidencias"] == 2000
    assert seg < 60 and len(r.datos) < 10 * 1024 * 1024
    wb = _wb(r)
    assert wb["Evidencias"].max_row == libro.HEAD_ROW + 2000
