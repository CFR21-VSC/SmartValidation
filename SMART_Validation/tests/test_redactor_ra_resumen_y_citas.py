"""Redactor del RA: conteos por URS, tabla de URS sin riesgo, las dos escalas del resumen y las citas viejas al FRS. Datos inventados
(LIMS Prueba), sin proveedor."""
import copy
import os
import re
import sys

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

import test_redactor_ra_autoverificar as tra  # noqa: E402
import test_redactor_ra_documento as trd  # noqa: E402
from _cadena_invariantes import urs_excluidos_del_ra  # noqa: E402
from agentes import redactor_ra_citas as citas, redactor_ra_fuentes as fr  # noqa: E402

SIN = "REQUERIMIENTOS SIN RIESGO ASOCIADO"
CODIGO = "cita_frs_desactualizada"


def _txt(c):
    return c["text"] if isinstance(c, dict) else c


def _tabla(doc, titulo):
    return [[_txt(c) for c in f] for f in trd.seccion(doc, "tabla", titulo)["filas"]]


def _con_exclusion_de_dos():
    return [i for i in tra.items_base() if i["id"] not in ("f4", "f5")] + [
        trd.exclusion("f6", ("URS-003", "URS-NF-002"), grupo="Accesos")]


# ── 1. conteos por URS ───────────────────────────────────────────────────────

def test_los_requisitos_sin_riesgo_se_cuentan_por_urs():
    doc = trd.armar(_con_exclusion_de_dos())["documento"]
    assert len(_tabla(doc, "REQUISITOS SIN RIESGO FUNCIONAL")) == 1 and len(urs_excluidos_del_ra(doc)) == 2
    alcance = trd.seccion(doc, "lista-incluido-excluido")
    assert any(x.startswith("2 requisito(s) en alcance sin riesgo funcional") for x in alcance["excluido"])
    assert any(x.startswith("2 requisito(s) sin riesgo funcional") for x in trd.seccion(doc, "aceptacion-riesgo-residual")["items"])


def test_la_autoverificacion_cuenta_por_urs():
    h, _fx = tra.ver(_con_exclusion_de_dos())
    assert not [x for x in h if "conteo" in x["codigo"] or "cifra" in x["codigo"] or "afirm" in x["codigo"]], h
    assert h == []


# ── 2. URS sin riesgo asociado ───────────────────────────────────────────────

def test_lista_los_urs_sin_riesgo_con_criticidad_y_exclusion():
    items = [i for i in tra.items_base() if i["id"] != "f5"]
    doc = trd.armar(items)["documento"]
    filas = _tabla(doc, SIN)
    assert [f[:2] for f in filas] == [["1", "URS-003"], ["2", "URS-NF-002"]]
    assert [f[3] for f in filas] == ["Con motivo escrito en «REQUISITOS SIN RIESGO FUNCIONAL»", "Sin exclusión registrada"]
    assert [f[2] for f in filas] == [x["criticidad"] for x in doc["ursSinRiesgo"]]
    assert [(x["urs"], x["exclusion"], x["fila"]) for x in doc["ursSinRiesgo"]] == [
        ("URS-003", "exclusion_con_motivo", 1), ("URS-NF-002", "sin_exclusion", None)]
    assert all(x["criticidad"] for x in doc["ursSinRiesgo"])
    assert not trd.seccion(doc, "tabla", SIN).get("exclusionesRiesgo")


def test_marcador_sin_escribir_no_es_exclusion_registrada():
    marcador = trd.exclusion("f6", ("URS-NF-002",), texto=trd.ta.TEXTO_MARCADOR, marcador=True, grupo="Desempeño")
    doc = trd.armar([i for i in tra.items_base() if i["id"] != "f5"] + [marcador])["documento"]
    assert {x["urs"]: x["exclusion"] for x in doc["ursSinRiesgo"]}["URS-NF-002"] == "exclusion_sin_motivo"


def test_sin_ninguno_la_tabla_lo_dice():
    items = tra.items_base() + [trd.riesgo("f7", ("URS-003",), "Accesos", 3, 2, 2, 2, 2, tanda="T03", texto="Cuenta que no se bloquea")]
    items = [i for i in items if i["id"] != "f4"]
    doc = trd.armar(items)["documento"]
    assert _tabla(doc, SIN) == [["—", "Ninguno", "—", "—"]] and doc["ursSinRiesgo"] == []


# ── coherencia interna y 4. las dos escalas ──────────────────────────────────

@pytest.mark.parametrize("items", [tra.items_base, _con_exclusion_de_dos], ids=("base", "exclusion_doble"))
def test_cada_cifra_del_resumen_sale_de_las_tablas_del_documento(items):
    doc = trd.armar(items())["documento"]
    filas = trd.filas_fmea(doc)
    n = len(filas)
    resumen = _tabla(doc, "RESUMEN DE RESULTADOS")
    for col in range(1, 5):
        assert int(resumen[-1][col]) == sum(int(f[col]) for f in resumen[:-1])

    def nivel(r):
        return "ALTO" if r >= 20 else "MEDIO" if r >= 9 else "BAJO"
    escalas = {f[0]: [int(x) for x in f[1:]] for f in _tabla(doc, "RESUMEN POR ESCALA")}
    assert len(escalas) == 5
    for rotulo, cuentas in escalas.items():
        assert sum(cuentas[:3]) == cuentas[3] == n, rotulo
    ri = [nivel(f["S"] * f["P"] * f["D"]) for f in filas]
    assert escalas["Índice de riesgo inicial (RI)"][:3] == [ri.count(x) for x in ("ALTO", "MEDIO", "BAJO")]
    assert int(resumen[-1][2]) == ri.count("ALTO") and int(resumen[-1][3]) == ri.count("MEDIO")
    rr = [nivel(f["RR"]) for f in filas]
    assert escalas["Índice de riesgo residual (RR)"][:3] == [rr.count(x) for x in ("ALTO", "MEDIO", "BAJO")]
    esperado = [f.get("nivelEsperado") or nivel(f["RR"]) for f in filas]
    assert escalas["Índice de riesgo esperado con la mitigación propuesta"][:3] == [esperado.count(x) for x in ("ALTO", "MEDIO", "BAJO")]
    for rotulo, clave in (("Prioridad GAMP inicial", "prioridad"), ("Prioridad GAMP residual", "prioridadResidual")):
        assert escalas[rotulo][:3] == [[f[clave] for f in filas].count(x) for x in ("alta", "media", "baja")]
    con_riesgo = {u for f in filas for u in f["urs"].split(" | ")}
    sin = {f[1] for f in _tabla(doc, SIN) if f[1] != "Ninguno"}
    total = int(re.search(r"(\d+) requerimientos", doc["document"]["extras"]["Documento base (URS)"]).group(1))
    assert not con_riesgo & sin and len(con_riesgo) + len(sin) == total


def test_la_nota_nombra_las_dos_escalas():
    intro = trd.seccion(trd.armar()["documento"], "tabla", "RESUMEN DE RESULTADOS")["intro"]
    assert "índice de riesgo" in intro and "prioridad GAMP" in intro and "RI = S × P × D" in intro


# ── 3. citas viejas al FRS ───────────────────────────────────────────────────

def _frs(*reqs):
    return {"type": "FRS", "secciones": [{"tipo": "tabla", "titulo": "REQUERIMIENTOS FUNCIONALES", "columnas": ["ID", "URS", "Requerimiento"],
                                          "filas": [[i, u, t] for i, u, t in reqs]}]}


def _ra_que_cita(*ids):
    return {"secciones": [{"tipo": "tabla-fmea", "filas": [{"id": "RA-001", "control": "Valida (fuente: " + " | ".join(ids) + ")"}]}]}


def test_citas_viejas_por_id_texto_o_urs():
    antes = [{"id": "FRS-001", "urs": ["URS-001"], "texto": "Valida el alta"}, {"id": "FRS-002", "urs": ["URS-002"], "texto": "Anota"},
             {"id": "FRS-003", "urs": ["URS-003"], "texto": "Bloquea"}]
    ra = _ra_que_cita("FRS-001", "FRS-002", "FRS-003")
    ra["frsReferencia"] = citas.referencia(ra, antes)
    assert citas.desactualizadas(ra, antes) == []
    despues = [dict(antes[0], texto="Valida la baja"), dict(antes[1], urs=["URS-001"])]
    assert [i for i, _h in citas.desactualizadas(ra, despues)] == ["FRS-001", "FRS-002", "FRS-003"]
    del ra["frsReferencia"]                                  # sin referencia guardada solo se sabe si el id existe
    assert [i for i, _h in citas.desactualizadas(ra, despues)] == ["FRS-003"]


def test_guardar_igual_calla_el_aviso_hasta_que_el_frs_vuelva_a_cambiar():
    antes = [{"id": "FRS-001", "urs": ["URS-001"], "texto": "Valida el alta"}]
    ra = _ra_que_cita("FRS-001")
    ra["frsReferencia"] = citas.referencia(ra, antes)
    despues = [dict(antes[0], texto="Valida la baja")]
    decidido = citas.asentar(ra, citas.pendientes(ra, despues), "2026-12-29")
    assert citas.pendientes(decidido, despues) == [] and "autoverificacion_aceptada" not in ra
    assert decidido["autoverificacion_aceptada"][0]["codigo"] == CODIGO and decidido["secciones"] == ra["secciones"]
    assert [i for i, _h in citas.pendientes(decidido, [dict(antes[0], texto="Valida el cambio")])] == ["FRS-001"]


def _items_con_frs():
    items = tra.items_base()
    items[0]["origenes"].append({"tipo": "frs", "ref": "FRS-001"})
    return items


def test_el_ra_guarda_la_referencia_y_la_revision_del_frs():
    p = trd._p()
    assert any(r["id"] == "FRS-001" for r in p["frs"]["requisitos"])
    doc = trd.armar(_items_con_frs(), p)["documento"]
    assert [x["id"] for x in doc["frsReferencia"]["requisitos"]] == ["FRS-001"]
    assert citas.con_revision(doc, {"FRS": 3})["frsReferencia"]["revision"] == 3
    assert "frsReferencia" not in trd.armar(tra.items_base(), trd._p(frs=False))["documento"]


def test_la_autoverificacion_lista_las_citas_que_ya_no_corresponden():
    d = tra.docs()
    items = _items_con_frs()
    arm = tra.armado(items, tra.pq(d))
    d["FRS"] = _frs(("FRS-009", "URS-001", "El sistema valida cada alta"))
    h, fx = tra.ver(items, d=d, arm=arm)
    assert (CODIGO, "FRS-001") in tra.claves(h) and (CODIGO, "FRS-001") not in fx


def test_las_fuentes_avisan_las_citas_viejas_del_ra_guardado():
    class _Db:
        def execute(self, *a):
            raise AssertionError("no se usa")
    aviso = fr._avisar_citas({"RA": _ra_que_cita("FRS-001", "FRS-002"), "FRS": _frs(("FRS-001", "URS-001", "Valida"))})
    assert aviso == {"ids": ["FRS-002"], "otros": 0} and CODIGO in fr.AVISOS
    assert fr._avisar_citas({"FRS": _frs()}) is None
