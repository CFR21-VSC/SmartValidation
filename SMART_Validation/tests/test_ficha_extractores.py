import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ficha import extractores  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def leer(nombre):
    with open(os.path.join(FIX, nombre), encoding="utf-8") as f:
        return f.read()


def test_hlra_del_modelo_da_baja():
    r = extractores.criticidad_hlra(leer("hlra-drp-sis-001.json"))
    assert r["valor"] == "baja" and r["ref"].startswith("HLRA") and "HLRA HLRA" not in r["ref"] and r["ref"].endswith("resultado de criticidad")


def test_urs_del_modelo_da_sus_cuatro_roles():
    assert [r["rol"] for r in extractores.roles_urs(leer("urs-drp-sis-001.json"))] == ["Usuario Final", "Auditor QA", "Administrador", "Gerente"]


@pytest.mark.parametrize("nivel,esperado", [("ALTO", "alta"), ("Medio", "media"), ("bajo", "baja"), (" BAJO ", "baja"),
                                           ("CRÍTICO", None), ("", None), (None, None), (3, None), (["ALTO"], None)])
def test_nivel(nivel, esperado):
    doc = {"document": {"code": "H-1"}, "secciones": [{"tipo": "box-resultado-rai", "nivel": nivel}]}
    r = extractores.criticidad_hlra(doc)
    assert (r["valor"] if r else None) == esperado


@pytest.mark.parametrize("raro", [None, "", "{no es json", "[]", "[1,2]", "null", 42, {}, {"secciones": None},
                                  {"secciones": "texto"}, {"secciones": [None, 3, "x", []]}, {"secciones": [{"tipo": None}]},
                                  b"\xff\xfe", "x" * (6 * 1024 * 1024)],
                         ids=lambda v: f"{type(v).__name__}-{len(v) if hasattr(v, '__len__') else v}")
def test_formas_raras_no_lanzan_ni_inventan(raro):
    assert extractores.criticidad_hlra(raro) is None
    assert extractores.roles_urs(raro) == []


def test_dos_resultados_que_se_contradicen_no_se_elige():
    doc = {"secciones": [{"tipo": "box-resultado-rai", "nivel": "ALTO"}, {"tipo": "box-resultado-rai", "nivel": "BAJO"}]}
    assert extractores.criticidad_hlra(doc) is None
    doc["secciones"][1]["nivel"] = "alto"
    assert extractores.criticidad_hlra(doc)["valor"] == "alta"


def test_roles_sin_columna_rol_o_sin_tabla():
    doc = {"secciones": [{"tipo": "subseccion", "titulo": "5.2 USUARIOS DEL SISTEMA"},
                         {"tipo": "tabla", "columnas": ["Perfil", "Acciones"], "filas": [["a", "b"]]}]}
    assert extractores.roles_urs(doc) == []
    assert extractores.roles_urs({"secciones": [{"tipo": "tabla", "columnas": ["Rol"], "filas": [["Analista"]]}]}) == []  # sin título «USUARIOS»


def test_roles_limpian_y_acotan():
    filas = [["  Analista "], ["Analista"], ["<script>alert(1)</script>"], ["a\x00b\x07c"], [""], [None], [5], ["x" * 500]] + [[f"R{i}"] for i in range(100)]
    doc = {"secciones": [{"tipo": "tabla", "titulo": "USUARIOS", "columnas": ["Rol", "Perfil"], "filas": filas}]}
    roles = [r["rol"] for r in extractores.roles_urs(doc)]
    assert roles[0] == "Analista" and roles.count("Analista") == 1
    assert "<script>alert(1)</script>" in roles          # se conserva como texto; la pantalla lo muestra con textContent
    assert "abc" in roles and "" not in roles and len(roles) == 30 and all(len(r) <= 120 for r in roles)
    assert "x" * 120 not in roles and not any(r.startswith("xxx") for r in roles)   # el rol demasiado largo se descarta, no se trunca


def test_filas_con_forma_rara_se_saltan():
    doc = {"secciones": [{"tipo": "tabla", "titulo": "USUARIOS", "columnas": ["Rol"], "filas": "no es lista"}]}
    assert extractores.roles_urs(doc) == []
    doc["secciones"][0]["filas"] = [None, "x", {"a": 1}, [], ["Supervisor"]]
    assert [r["rol"] for r in extractores.roles_urs(doc)] == ["Supervisor"]


def test_json_anidado_hasta_el_limite_no_rompe():
    assert extractores.criticidad_hlra("[" * 100000 + "]" * 100000) is None      # RecursionError de json.loads atrapado


def test_ref_lleva_el_codigo_del_documento_y_sin_codigo_queda_sin_el():
    doc = {"document": {"code": "H-1"}, "secciones": [{"tipo": "box-resultado-rai", "nivel": "MEDIO"}]}
    assert extractores.criticidad_hlra(doc)["ref"] == "HLRA H-1, resultado de criticidad"
    del doc["document"]
    assert extractores.criticidad_hlra(doc)["ref"] == "HLRA, resultado de criticidad"


def _roles(*celdas, titulo="USUARIOS"):
    doc = {"secciones": [{"tipo": "tabla", "titulo": titulo, "columnas": ["Rol"], "filas": [[c] for c in celdas]}]}
    return [r["rol"] for r in extractores.roles_urs(doc)]


def test_blancos_dentro_de_la_celda_separan_palabras():
    assert _roles("Administrador\n(acceso total)", "Auditor\tQA", "Jefe\r\nde Area", "A\u2028B", "C\x0bD") == [
        "Administrador (acceso total)", "Auditor QA", "Jefe de Area", "A B", "C D"]
    assert _roles("a\x00b\x07c", "e\u200bf") == ["abc", "ef"]


def test_duplicados_casi_iguales_conservan_la_primera_grafia():
    assert _roles("Analista", "analista", "ANALISTA ", "Usuario  Final", "usuario final", "Revisión", "revision") == [
        "Analista", "Usuario Final", "Revisión"]


def test_rol_demasiado_largo_se_descarta():
    assert _roles("x" * 121, "y" * 120, "z" * 5000, "Ok") == ["y" * 120, "Ok"]


def test_celda_enorme_no_se_recorre_entera():
    assert _roles(" " * 100000 + "Analista") == []        # recortada antes de limpiar: el rol queda fuera de la ventana
    assert _roles("Analista" + " " * 100000) == ["Analista"]


@pytest.mark.parametrize("vacio", ["-", "--", "—", "–", "N/A", "n/a", "NA", "TBD", "s/d", "S/D", "ninguno", "Ninguna", "?", "."])
def test_marcadores_vacios_no_son_roles(vacio):
    assert _roles(vacio, "Analista") == ["Analista"]


def test_titulo_con_acento_o_mayusculas_distintas():
    assert _roles("Analista", titulo="5.2 Usuários do Sistema") == ["Analista"]
    assert _roles("Analista", titulo="5.2 Usuarios del sistema") == ["Analista"]


def test_ref_no_repite_el_prefijo_hlra():
    doc = {"document": {"code": "HLRA-DRP-SIS-001"}, "secciones": [{"tipo": "box-resultado-rai", "nivel": "BAJO"}]}
    assert extractores.criticidad_hlra(doc)["ref"] == "HLRA-DRP-SIS-001, resultado de criticidad"
