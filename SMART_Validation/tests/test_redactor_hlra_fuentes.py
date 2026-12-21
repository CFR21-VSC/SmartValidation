"""Redactor de HLRA, T7: fuentes y requisitos previos. SQLite en memoria; todo el texto es inventado."""
import json

import pytest

from _hlra_helper import DESCRIPCION, DOC_MAN, MundoHlra, P, item, mundo_hlra_ok
from agentes import redactor_hlra_fuentes as fh


def reunir(m, docs=None):
    return fh.reunir(m.db, P, docs or {})


def test_proyecto_completo_arma_el_paquete():
    m = mundo_hlra_ok()
    r = reunir(m)
    assert r["ok"] is True and r["faltantes"] == []
    p = r["paquete"]
    assert p["gamp"] == "4" and p["arbol"]["preguntas"] and p["arbol"]["conclusion"] == "GAMP 4"
    assert p["sistema"]["nombre"] == "Sistema Ejemplo" and p["sistema"]["cliente"] == "Cliente Ejemplo"
    assert p["sistema"]["codigo"] == "HLRA-P1" and p["sistema"]["version"] == "" and p["sistema"]["proveedor"] == ""
    texto = json.dumps(p, ensure_ascii=False)
    assert "TEXTO-FUNDAMENTO-SECRETO" not in texto and "TEXTO-CITA-SECRETA" not in texto
    assert p["descripcion"].startswith("Sistema de gestión")


def test_version_y_proveedor_salen_de_la_ficha_si_estan():
    m = mundo_hlra_ok()
    f = {"esquema": 1, "areas": {"identificacion": {"version_sistema": {"valor": "2.4", "origen": {"tipo": "declarado"}}},
                                 "proveedor": {"razon_social": {"valor": "Proveedor Ejemplo SA", "origen": {"tipo": "declarado"}}},
                                 "responsables": {"dueno_proceso": {"valor": "Persona Ejemplo", "origen": {"tipo": "declarado"}}}},
         "listas": {}, "descartes": {}}
    from ficha import almacen as fa
    actual = fa.leer_actual(m.db, P)
    assert fa.guardar(m.db, P, actual["rev"], f, motivo=None, autor="adm", campos_cambiados=[]) == actual["rev"] + 1
    s = reunir(m)["paquete"]["sistema"]
    assert s["version"] == "2.4" and s["proveedor"] == "Proveedor Ejemplo SA" and s["dueno_proceso"] == "Persona Ejemplo"


def _solo(m, codigo):
    r = reunir(m)
    assert r["ok"] is False and r["faltantes"] == [codigo], r["faltantes"]


def test_faltantes_cerrados():
    m = mundo_hlra_ok()
    m.descripcion("corta")
    _solo(m, "descripcion_faltante")
    m = mundo_hlra_ok()
    m.con.execute("UPDATE projects SET gamp_category = NULL, gamp_origen = NULL WHERE id = ?", (P,))
    _solo(m, "categoria_sin_decidir")
    m = mundo_hlra_ok()
    m.categoria("GAMP 1")
    _solo(m, "categoria_fuera_de_matriz")
    m = mundo_hlra_ok()
    m.con.execute("DELETE FROM lector_levantamientos")
    _solo(m, "sin_levantamiento_listo")
    m = mundo_hlra_ok()
    m.con.execute("DELETE FROM agent_runs")
    _solo(m, "gampi_sin_corrida_aceptada")
    assert set(fh.FALTANTES) == {"descripcion_faltante", "categoria_sin_decidir", "categoria_fuera_de_matriz",
                                 "sin_levantamiento_listo", "gampi_sin_corrida_aceptada"}


def test_solo_items_sin_decidir_no_alcanza():
    m = MundoHlra()
    m.categoria()
    m.descripcion()
    m.gampi()
    m.documento(DOC_MAN, "MAN-LIMS-001")
    m.levantamiento("1" * 32, DOC_MAN, [item("aaaa000000000001", "Alta de muestras")], {})
    _solo(m, "sin_levantamiento_listo")


def test_corrida_modificada_o_rechazada_no_sirve():
    for decision in ("modificada", "rechazada", None):
        m = mundo_hlra_ok()
        m.con.execute("DELETE FROM agent_runs")
        m.gampi(decision=decision)
        _solo(m, "gampi_sin_corrida_aceptada")
    m = mundo_hlra_ok()
    m.con.execute("DELETE FROM agent_runs")
    m.gampi(categoria="5", final="5")             # aceptada pero de otra categoria que la vigente
    _solo(m, "gampi_sin_corrida_aceptada")
    m = mundo_hlra_ok()
    m.con.execute("DELETE FROM agent_runs")
    m.gampi(resultado="requiere_humano")
    _solo(m, "gampi_sin_corrida_aceptada")


def test_no_exige_mapa_ni_urs_ni_vp():
    r = reunir(mundo_hlra_ok())
    assert r["ok"] is True and "mapa" not in r["paquete"]


def test_avisos():
    m = mundo_hlra_ok(sin_decidir=1)
    r = reunir(m)
    assert "items_sin_decidir" in r["avisos"] and r["paquete"]["sin_decidir"] == 1
    m = mundo_hlra_ok()
    r = fh.reunir(m.db, P, {"HLRA": {"secciones": []}})
    assert "hlra_existente" in r["avisos"] and set(r["avisos"]) <= set(fh.AVISOS)


def test_ficha_vacia_avisa():
    m = MundoHlra()
    m.categoria()
    m.descripcion()
    m.gampi()
    m.documento(DOC_MAN, "MAN-LIMS-001")
    m.levantamiento("1" * 32, DOC_MAN, [item("aaaa000000000001", "Alta de muestras")], {"aaaa000000000001": "usa"})
    r = reunir(m)
    assert r["ok"] and "ficha_vacia" in r["avisos"]


def test_los_ids_de_item_del_paquete_son_los_de_items_por_documento():
    m = mundo_hlra_ok()
    refs = {i["ref"] for d in reunir(m)["paquete"]["documentos"] for i in d["items"]}
    assert f"{DOC_MAN}:aaaa000000000001" in refs and all(":" in r for r in refs)


def test_huella_cambia_con_la_descripcion_y_no_con_el_orden_de_claves():
    m = mundo_hlra_ok()
    p = reunir(m)["paquete"]
    h = fh.huella_paquete(p)
    assert fh.huella_paquete(dict(reversed(list(p.items())))) == h
    m.descripcion(DESCRIPCION + " Una frase más.")
    assert fh.huella_paquete(reunir(m)["paquete"]) != h


def test_arbol_sin_dato_no_se_muestra_y_texto_corto():
    m = mundo_hlra_ok()
    a = reunir(m)["paquete"]["arbol"]
    respuestas = [x["respuesta"] for x in a["preguntas"]]
    assert "Software comercial" in respuestas and not any(len(r) > 120 for r in respuestas)
