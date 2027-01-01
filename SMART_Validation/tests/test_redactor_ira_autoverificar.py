"""IRA: la autoverificacion recalcula desde el documento armado y el paquete de la ficha, sin las cuentas del armador. Todo inventado."""
import os
import re
import sys
from types import SimpleNamespace

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)
from agentes import redactor_base_autoverificar as ab, redactor_ira_autoverificar as av, versiones  # noqa: E402
from test_redactor_ira_documento import armar, comp, componentes, paquete, sec  # noqa: E402

PERFIL = SimpleNamespace(autoverificacion=av.DECLARACION, verificacion=None)


def hallazgos(doc, p=None):
    return ab.verificar(PERFIL, doc, paquete=paquete() if p is None else p)[0]


def codigos(doc, p=None):
    return {(h["codigo"], h["donde"]) for h in hallazgos(doc, p)}


def matriz(doc, ident):
    return next(f for f in sec(doc, "tabla-componentes-ira")["filas"] if f.get("id") == ident)


def alcance(doc, ident):
    return next(f for f in sec(doc, "tabla-alcance-piq")["filas"] if f["compId"] == ident)


@pytest.mark.parametrize("p", [paquete(), paquete(restauracion="si"), paquete([componentes()[4]]), paquete(componentes()[-3:])],
                         ids=["sin_restauracion", "con_restauracion", "uno", "solo_seguridad"])
def test_documento_correcto_sin_hallazgos(p):
    assert hallazgos(armar(p), p) == []


@pytest.mark.parametrize("clave", ["S", "P", "D", "Pres", "Dres"])
def test_detecta_puntaje_alterado(clave):
    doc = armar()
    fila = matriz(doc, "COMP-INF-02")
    fila[clave] = 1 if fila[clave] != 1 else 2
    assert ("ira_puntaje_distinto", "COMP-INF-02") in codigos(doc)


def test_detecta_riesgo_del_alcance_y_motivo_alterados():
    doc = armar()
    alcance(doc, "COMP-SW-01")["ira"] = 12
    matriz(doc, "COMP-SW-02")["motivoS"] = "Guarda datos GxP."
    assert codigos(doc) == {("ira_riesgo_alcance_distinto", "COMP-SW-01"), ("ira_motivo_distinto", "COMP-SW-02")}


def test_detecta_componente_omitido():
    doc = armar()
    s = sec(doc, "tabla-componentes-ira")
    s["filas"] = [f for f in s["filas"] if f.get("id") != "COMP-INF-03"]
    assert ("ira_componente_omitido", "COMP-INF-03") in codigos(doc)
    doc = armar()
    s = sec(doc, "tabla-alcance-piq")
    s["filas"] = [f for f in s["filas"] if f["compId"] != "COMP-SEC-02"]
    assert codigos(doc) == {("ira_alcance_omitido", "COMP-SEC-02")}


def test_detecta_componente_que_sobra_o_repetido_y_categoria_cambiada():
    doc = armar()
    s = sec(doc, "tabla-componentes-ira")
    s["filas"].append(dict(matriz(doc, "COMP-SW-01")))
    assert {c for c, _d in codigos(doc)} >= {"ira_componente_sobra"}
    p = paquete(componentes()[:-1])
    assert ("ira_componente_sobra", "COMP-SEC-03") in codigos(armar(), p)
    doc = armar()
    filas = sec(doc, "tabla-componentes-ira")["filas"]
    movida = filas.pop(1)
    filas.append(movida)
    assert ("ira_categoria_distinta", "COMP-SW-01") in codigos(doc)


def test_detecta_profundidad_distinta():
    doc = armar()
    f = alcance(doc, "COMP-INF-01")
    f["verificacion"] = f["verificacion"].replace("Verificación Exhaustiva", "Verificación Básica")
    assert codigos(doc) == {("ira_profundidad_distinta", "COMP-INF-01")}
    doc = armar()
    f = alcance(doc, "COMP-INF-01")
    f["verificacion"] = "\n".join(f["verificacion"].split("\n")[:-1])           # falta la evidencia de la deteccion
    assert codigos(doc) == {("ira_evidencia_distinta", "COMP-INF-01")}
    doc = armar()
    alcance(doc, "COMP-INF-01")["criterio"] = "Conforme."
    assert codigos(doc) == {("ira_criterio_distinto", "COMP-INF-01")}


def test_detecta_texto_de_la_fila_distinto():
    for clave, valor in (("componente", "Otro nombre"), ("tipo", "Red"), ("descripcion", "Sin datos."), ("tcIq", "TC-IQ-001")):
        doc = armar()
        matriz(doc, "COMP-SW-01")[clave] = valor
        assert ("ira_texto_distinto", "COMP-SW-01") in codigos(doc), clave


def test_detecta_conteos_del_resumen_y_de_la_conclusion():
    doc = armar()
    sec(doc, "tabla", "RESUMEN DE RESULTADOS")["filas"][0][1]["text"] = "3"
    assert codigos(doc) == {("ira_resumen_distinto", "4")}
    doc = armar()
    doc["document"]["extras"]["Componentes evaluados"] = "9 (3 Software / 3 Infraestructura / 3 Seguridad)"
    assert codigos(doc) == {("ira_resumen_distinto", "0")}
    for viejo, nuevo in (("3 de los 8", "2 de los 8"), ("COMP-INF-02, ", ""), ("ALTO 3", "ALTO 2"), ("un componente", "el componente"),
                         ("se aceptan con riesgo residual BAJO", "se acepta con riesgo residual BAJO")):
        doc = armar()
        c = sec(doc, "caja-conclusion")
        c["parrafos"] = [t.replace(viejo, nuevo) for t in c["parrafos"]]
        assert codigos(doc) == {("ira_conclusion_distinta", "6")}, viejo
    for cambio in (lambda p: p[:-1], lambda p: p + ["Todos los componentes quedan aceptados."], lambda p: p + p[-1:]):
        doc = armar()
        c = sec(doc, "caja-conclusion")
        c["parrafos"] = cambio(c["parrafos"])
        assert codigos(doc) == {("ira_conclusion_distinta", "6")}


def test_detecta_seccion_faltante_y_escala():
    doc = armar()
    doc["secciones"] = [s for s in doc["secciones"] if s["tipo"] != "tabla-alcance-piq"]
    assert "ira_seccion_faltante" in {c for c, _d in codigos(doc)}
    doc = armar()
    del doc["document"]["escalaRiesgo"]
    assert codigos(doc) == {("ira_escala_distinta", "0")}


def test_el_texto_libre_da_hallazgos_genericos_y_ningun_donde_lo_repite():
    p = paquete([comp("COMP-SW-01", "otro", "Modulo None ISO 9001 secreto")])
    h = hallazgos(armar(p), p)
    assert {x["codigo"] for x in h} == {"texto_basura", "norma_no_tabulada"}
    assert not any("secreto" in x["donde"] for x in h)
    assert not {x["codigo"] for x in h} & set(av.CODIGOS_SIN_GUARDAR_IGUAL)


def test_codigos_propios_cerrados_y_sin_guardar_igual():
    assert set(av.CODIGOS_SIN_GUARDAR_IGUAL) == set(av.CODIGOS) | {"autoverificacion_fallo"}
    assert all(re.fullmatch(r"ira_[a-z_]+", c) for c in av.CODIGOS)
    assert codigos(armar(), {"componentes": [{}]}) == {("autoverificacion_fallo", "0")}


def test_no_usa_las_cuentas_del_armador():
    with open(av.__file__, encoding="utf-8") as f:
        importa = [l for l in f.read().split("\n") if l.startswith(("import ", "from "))]
    assert not [l for l in importa if re.search(r"redactor_ira_(reglas|documento|faltantes|fuentes)", l)]


def test_version_registrada():
    assert av.VERSION_VERIFICACION == "R-IRA-VER-0.1"
    assert versiones.registrada("redactor_ira.verificacion", av.VERSION_VERIFICACION, av.huella_verificacion())
