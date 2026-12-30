"""Ficha del sistema: los dos datos de integridad (registros electronicos GxP y firma electronica) y como los lee el redactor del URS.
Datos inventados; sin proveedor real."""
import pytest

from _permisos_helper import _con
from ficha import esquema as e
from agentes import redactor_urs_fuentes as fu, redactor_urs_modelo as mo
from test_ficha_rutas import (_fuente_alta, dato, guardar, leer, nuevo, revisiones_en_base, srv)  # noqa: F401
from test_redactor_urs_fuentes import DOCS_OK, P, mundo_ok, ficha_con_personas

CLAVES = ("identificacion.registros_electronicos", "identificacion.firma_electronica")


@pytest.mark.parametrize("clave", CLAVES)
def test_el_catalogo_los_declara_como_lista_cerrada_si_no_no_se(clave):
    spec = e.catalogo()["campos"][clave]
    assert spec == {"tipo": "lista", "valores": ["si", "no", "no_se"], "editable": True}
    assert e.ficha_vacia()["areas"]["identificacion"][clave.split(".")[1]]["valor"] is None


@pytest.mark.parametrize("clave", CLAVES)
def test_valor_fuera_de_la_lista_es_400_y_un_valor_de_la_lista_guarda_con_su_origen(srv, clave):
    pid = nuevo(srv)
    for malo in ("quizas", "Sí", True, 1):
        r = guardar(srv, pid, {"base_rev": 0, "cambios": {"campos": {clave: _fuente_alta(malo)}}})
        assert r.status_code == 400 and r.json()["campo"] == clave, (malo, r.text)
    assert revisiones_en_base(srv, pid) == []
    assert guardar(srv, pid, {"base_rev": 0, "cambios": {"campos": {clave: _fuente_alta("si")}}}).status_code == 200
    d = dato(leer(srv, pid).json()["ficha"], *clave.split("."))
    assert d["valor"] == "si" and d["origen"]["tipo"] == "declarado" and d["origen"]["por"] == "adm_a" and d["origen"]["en"]


@pytest.mark.parametrize("clave", CLAVES)
def test_sin_permiso_de_edicion_se_rechaza_y_el_administrador_si_puede(srv, clave):
    pid = nuevo(srv)
    cuerpo = {"base_rev": 0, "cambios": {"campos": {clave: _fuente_alta("no")}}}
    for usuario, estado in (("ana_a", 403), ("aud_a", 403), ("cli_a", 401), ("adm_b", 404)):
        assert guardar(srv, pid, cuerpo, usuario=usuario).status_code == estado, usuario
    assert revisiones_en_base(srv, pid) == []
    assert guardar(srv, pid, cuerpo).status_code == 200


def test_en_un_proyecto_cerrado_se_comportan_como_el_resto_de_la_ficha(srv):
    """La ficha no se bloquea tras el cierre (decision del dueno, ver test_proyecto_cerrado_escrituras): tampoco estos dos datos."""
    pid = nuevo(srv)
    con = _con(srv.db_path)
    try:
        con.execute("UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
        con.commit()
    finally:
        con.close()
    cambios = {"instalacion.planta": _fuente_alta("Pilar"), CLAVES[0]: _fuente_alta("si")}
    assert guardar(srv, pid, {"base_rev": 0, "cambios": {"campos": cambios}}).status_code == 200


# ── el paquete del redactor del URS ──────────────────────────────────────

def _paquete(**integridad):
    m = mundo_ok()
    m.con.execute("DELETE FROM ficha_revisiones")
    datos = ficha_con_personas()
    datos["areas"]["identificacion"] = {k: {"valor": v, "origen": e.origen("declarado", "Cliente", "adm", 1.0)} for k, v in integridad.items()}
    m.ficha(datos)
    return fu.reunir(m.db, P, DOCS_OK)["paquete"]


def test_el_paquete_del_urs_lleva_los_dos_datos_y_el_mensaje_al_modelo_no_cambia():
    paq = _paquete(registros_electronicos="no", firma_electronica="si")
    assert paq["ficha"]["integridad"] == {"registros_electronicos": "no", "firma_electronica": "si"}
    sin = _paquete()
    assert "integridad" not in sin["ficha"]
    tanda = {"id": "T01", "clase": "funcional", "grupo": "Muestras", "items": [], "pasos": [], "existentes": []}
    assert mo.mensaje_usuario(tanda, paq) == mo.mensaje_usuario(tanda, sin)


def test_la_declaracion_no_es_una_fuente_citable_ni_crea_una_tanda():
    from agentes import redactor_urs_autoverificar as autov, redactor_urs_tandas as ta
    paq = _paquete(registros_electronicos="si")
    assert mo._valor_ficha(paq["ficha"], "integridad") is None
    assert mo._valor_ficha(paq["ficha"], "integridad.registros_electronicos") is None
    assert "integridad" not in [f["ref"] for f in autov._unidades(paq) if f["tipo"] == "ficha"]
    base = {**paq, "hlra": {**paq["hlra"], "gaps": []},
            "documentos": [{**d, "items": [i for i in d["items"] if i["tipo"] == "funciones"]} for d in paq["documentos"]]}
    sin = ta.particionar({**base, "ficha": {}})
    assert ta.particionar({**base, "ficha": {"integridad": {"registros_electronicos": "si"}}}) == sin
