"""Redactor del RA, T4: fuentes y frenos. SQLite en memoria; todo el texto es inventado."""
import copy
import json

from _ra_helper import P, docs_ra_ok, frs_doc, hlra_doc, mundo_ra_ok, urs_doc
from agentes import redactor_ra_fuentes as rf


def reunir(m, docs=None):
    return rf.reunir(m.db, P, docs_ra_ok() if docs is None else docs)


def _solo(r, codigo):
    assert r["ok"] is False and r["faltantes"] == [codigo], r["faltantes"]
    assert r["paquete"] is None


def test_proyecto_completo_arma_el_paquete():
    r = reunir(mundo_ra_ok())
    assert r["ok"] is True and r["faltantes"] == []
    p = r["paquete"]
    assert p["gamp"] == "4" and p["sistema"]["nombre"] == "Sistema Ejemplo"
    assert p["frs"]["existe"] is True
    assert [x["id"] for x in p["frs"]["requisitos"]] == ["FRS-001", "FRS-002", "FRS-003", "FRS-IF-001"]
    assert p["frs"]["requisitos"][1] == {"id": "FRS-002", "urs": ["URS-001", "URS-002"], "texto": "El sistema da de baja una muestra con su motivo.",
                                         "clase": "funcional"}
    assert p["hlra"]["existe"] is False and p["hlra"]["nivel"] is None
    assert [d["codigo"] for d in p["documentos"]] == ["MAN-X-001"] and [x["id"] for x in p["mapa"]["pasos"]] == ["P1", "P2"]
    assert set(p["ficha"]) == {"interfaces", "roles_usuarios"}


def test_gamp4_sin_frs_frena():
    d = docs_ra_ok()
    del d["FRS"]
    _solo(reunir(mundo_ra_ok(), d), "frs_faltante_gamp")


def test_gamp5_sin_frs_frena():
    m = mundo_ra_ok()
    m.categoria("GAMP 5")
    d = docs_ra_ok()
    del d["FRS"]
    d["URS"]["document"]["gampCategory"] = "GAMP 5"
    _solo(reunir(m, d), "frs_faltante_gamp")


def test_gamp3_sin_frs_redacta():
    m = mundo_ra_ok()
    m.categoria("GAMP 3")
    d = docs_ra_ok()
    del d["FRS"]
    d["URS"]["document"]["gampCategory"] = "GAMP 3"
    r = reunir(m, d)
    assert r["ok"] is True and r["paquete"]["gamp"] == "3"
    assert r["paquete"]["frs"] == {"existe": False, "requisitos": []}


def test_frs_guardado_sin_requisitos_legibles_frena_en_gamp_4_y_5():
    for gamp in ("GAMP 4", "GAMP 5"):
        m = mundo_ra_ok()
        m.categoria(gamp)
        d = docs_ra_ok()
        d["URS"]["document"]["gampCategory"] = gamp
        d["FRS"] = {"docType": "FRS", "document": {"gampCategory": gamp}, "secciones": []}
        _solo(reunir(m, d), "frs_sin_requisitos")
    assert "frs_sin_requisitos" in rf.FALTANTES and "frs" in rf.MENSAJE_FRS_SIN_REQUISITOS.lower()


def test_frs_sin_requisitos_en_gamp3_no_frena():
    m = mundo_ra_ok()
    m.categoria("GAMP 3")
    d = docs_ra_ok()
    d["URS"]["document"]["gampCategory"] = "GAMP 3"
    d["FRS"] = {"docType": "FRS", "document": {}, "secciones": []}
    assert reunir(m, d)["ok"] is True


def test_nivel_del_hlra_ilegible_avisa_con_codigo_cerrado(monkeypatch):
    d = docs_ra_ok()
    d["HLRA"] = hlra_doc()

    def roto(_doc):
        raise RuntimeError("TEXTO LIBRE SECRETO")
    monkeypatch.setattr(rf.base_av.riesgo(), "leer_hlra", roto)
    r = reunir(mundo_ra_ok(), d)
    assert r["ok"] is True and "hlra_nivel_ilegible" in r["avisos"] and "hlra_nivel_ilegible" in rf.AVISOS
    assert r["paquete"]["hlra"]["existe"] is True and r["paquete"]["hlra"]["nivel"] is None
    assert "SECRETO" not in json.dumps({k: r[k] for k in ("faltantes", "avisos", "detalle")})
    monkeypatch.undo()
    assert "hlra_nivel_ilegible" not in reunir(mundo_ra_ok(), d)["avisos"]


def test_ra_existente_frena():
    d = docs_ra_ok()
    d["RA"] = {"docType": "RA", "secciones": []}
    _solo(reunir(mundo_ra_ok(), d), "ra_existente")


def test_faltantes_cerrados():
    r = reunir(mundo_ra_ok(), {})
    assert r["ok"] is False and r["faltantes"] == ["urs_faltante", "frs_faltante_gamp"] and r["paquete"] is None
    d = docs_ra_ok()
    d["urs-2"] = urs_doc()
    _solo(reunir(mundo_ra_ok(), d), "urs_ambiguo")
    d = docs_ra_ok()
    d["frs-2"] = frs_doc()
    _solo(reunir(mundo_ra_ok(), d), "frs_ambiguo")
    d = docs_ra_ok()
    d["URS"]["secciones"] = [s for s in d["URS"]["secciones"] if s.get("alcanceRequisitos")]
    _solo(reunir(mundo_ra_ok(), d), "urs_sin_requisitos")
    m = mundo_ra_ok()
    m.con.execute("UPDATE projects SET gamp_category = NULL, gamp_origen = NULL WHERE id = ?", (P,))
    _solo(reunir(m), "categoria_sin_decidir")
    m = mundo_ra_ok()
    m.categoria("GAMP 1")
    _solo(reunir(m), "categoria_fuera_de_matriz")
    m = mundo_ra_ok()
    m.categoria("GAMP 5")
    _solo(reunir(m), "gamp_distinto_del_urs")


def test_urs_sin_dato_frena_con_ids():
    d = docs_ra_ok()
    d["URS"]["secciones"][1]["filas"][1][4] = {"text": "???"}
    r = reunir(mundo_ra_ok(), d)
    _solo(r, "urs_sin_dato")
    assert r["detalle"] == {"urs_sin_dato": {"ids": ["URS-001"], "otros": 0}}
    assert "urs_sin_dato" in rf.FALTANTES and "urs_sin_dato" not in rf.AVISOS


def test_hlra_faltante_solo_avisa():
    r = reunir(mundo_ra_ok())
    assert r["ok"] and "hlra_faltante" in r["avisos"]
    d = docs_ra_ok()
    d["HLRA"] = hlra_doc()
    assert "hlra_faltante" not in reunir(mundo_ra_ok(), d)["avisos"]


def test_frs_que_cita_urs_inexistente_avisa():
    d = docs_ra_ok()
    d["FRS"] = frs_doc(extra=[[{"text": "FRS-004"}, {"text": "URS-099"}, "El sistema hace algo.", {"text": "M"}, {"text": "ALTO"}]])
    r = reunir(mundo_ra_ok(), d)
    assert r["ok"] and "frs_cita_urs_inexistente" in r["avisos"] and "URS-099" not in json.dumps(r["avisos"])
    assert "frs_cita_urs_inexistente" not in reunir(mundo_ra_ok())["avisos"]


def test_ficha_sin_nombres_de_personas():
    texto = json.dumps(reunir(mundo_ra_ok())["paquete"], ensure_ascii=False)
    assert "Pérez" not in texto and "Planta Norte" not in texto and "confirmado_por" not in texto


def test_paquete_hlra_trae_gaps_y_nivel():
    d = docs_ra_ok()
    d["HLRA"] = hlra_doc(4, 2, 2)
    h = reunir(mundo_ra_ok(), d)["paquete"]["hlra"]
    assert h["existe"] is True and h["nivel"] == "MEDIO"
    assert [f["funcion"] for f in h["funciones"]] == ["Registro de muestras", "Reportes"]
    assert [g["id"] for g in h["gaps"]] == ["GAP-001"]


def test_ningun_codigo_repite_texto_de_fuente():
    d = docs_ra_ok()
    d["URS"]["secciones"][1]["filas"][1][4] = {"text": "???"}
    d["FRS"] = frs_doc(extra=[[{"text": "FRS-004"}, {"text": "URS-099"}, "Texto secreto del FRS.", {"text": "M"}, {"text": "ALTO"}]])
    for docs in (d, docs_ra_ok()):
        r = reunir(mundo_ra_ok(), docs)
        salida = json.dumps({k: r[k] for k in ("faltantes", "avisos", "detalle")}, ensure_ascii=False)
        assert "secreto" not in salida and "registrar cada muestra" not in salida
        assert set(r["faltantes"]) <= set(rf.FALTANTES) and set(r["avisos"]) <= set(rf.AVISOS)


def test_no_muta_los_documentos_del_motor():
    d = docs_ra_ok()
    d["HLRA"] = hlra_doc()
    antes = copy.deepcopy(d)
    reunir(mundo_ra_ok(), d)
    assert d == antes


def test_huella_estable():
    p = reunir(mundo_ra_ok())["paquete"]
    h = rf.huella_paquete(p)
    assert len(h) == 64 and h == rf.huella_paquete(json.loads(json.dumps(p, sort_keys=True)))
