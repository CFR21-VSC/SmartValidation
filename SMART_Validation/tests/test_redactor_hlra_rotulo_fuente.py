"""Control `rotulo_de_fuente_distinto` del HLRA: una brecha que nombra su fuente con un tipo de documento («el procedimiento», «el manual») que no es el de
ninguna fuente citada. Datos inventados; el hallazgo lleva solo codigo e id."""
import copy
import json
import os
import re
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

import _autoverificar_helper as H  # noqa: E402
import test_redactor_hlra_documento as th  # noqa: E402
from agentes import redactor_base_autoverificar as av, redactor_hlra_autoverificar as hav, redactor_hlra_documento as do  # noqa: E402
from test_redactor_base_guardar import Mundo, _huella, _perfil_con, listo, rev  # noqa: E402,F401
from test_redactor_urs_almacen import con, db  # noqa: E402,F401
from test_redactor_hlra_modelo import R3, R4  # noqa: E402

CODIGO = "rotulo_de_fuente_distinto"
MAN, SOP = {"tipo": "manual", "ref": R3}, {"tipo": "manual", "ref": R4}       # d1 = manual (sigla MAN), d2 = procedimiento (sigla SOP-USO)
TITULO = "El procedimiento no define la frecuencia del respaldo"


def caso(descripcion, origenes, titulo=TITULO, control="Definir una sola frecuencia de respaldo documentada.", impacto="Posible pérdida de datos.",
         estrategia=True, ajustar=None):
    items = th.items_base(0)
    b = th.brecha(6)
    b["texto"], b["campos"] = descripcion, {**b["campos"], "titulo": titulo, "control": control, "impacto": impacto}
    b["origenes"] = origenes
    items.append(b)
    if estrategia:
        items += [th.item(20, "estrategia", f"Cubrir la brecha: {titulo}."), th.item(21, "estrategia", "Verificar en la calificación la función: Control de acceso."),
                  th.item(22, "estrategia", "Verificar en la calificación la función: Registro de muestras.")]
    items.append(th.item(23, "conclusion", do.armar_conclusion(items, th.paquete())["texto"]))      # la conclusion que arma el codigo, con el titulo
    c = H.caso_hlra(items)
    if ajustar:
        ajustar(c["paquete"])
    return c


def hallazgos(c, doc=None):
    kw = {k: v for k, v in c.items() if k not in ("tipo", "documento", "reqs")}
    hs, fixes = av.verificar(H.PERFILES["HLRA"], doc if doc is not None else c["documento"], **kw)
    return [h for h in hs if h["codigo"] == CODIGO], fixes


def test_brecha_que_dice_procedimiento_y_cita_un_manual_da_hallazgo_con_donde_gap():
    c = caso("Según el procedimiento, el respaldo se hace cada noche.", [MAN])
    hs, fixes = hallazgos(c)
    assert [(h["codigo"], h["donde"]) for h in hs] == [(CODIGO, "GAP-001")]
    assert re.fullmatch(r"GAP-\d{3}", hs[0]["donde"])


def test_si_cita_manual_y_sop_y_dice_procedimiento_no_hay_hallazgo():
    assert hallazgos(caso("Según el procedimiento, el respaldo se hace cada noche.", [MAN, SOP]))[0] == []
    assert hallazgos(caso("Según el procedimiento, el respaldo se hace cada noche.", [SOP]))[0] == []


def test_procedimiento_como_sustantivo_generico_no_da_hallazgo():
    c = caso("El procedimiento de respaldo no está automatizado y el manual no lo cubre.", [MAN], titulo="Respaldo sin automatizar en el sistema",
             control="Documentar el procedimiento para el respaldo del sistema.")
    assert hallazgos(c)[0] == []


def test_documento_indeterminado_no_emite():
    def indeterminado(p):
        p["documentos"][0].update(sigla="DOC", codigo="ZZ-001", titulo="Documento general")
    assert hallazgos(caso("Según el procedimiento, el respaldo se hace cada noche.", [MAN], ajustar=indeterminado))[0] == []
    assert hallazgos(caso("Según el procedimiento, el respaldo se hace cada noche.", [MAN, SOP], ajustar=indeterminado))[0] == []

    def derivado(p):          # un DOC cuyo titulo empieza con un rotulo se juzga por ese rotulo
        p["documentos"][0].update(sigla="DOC", codigo="ZZ-001", titulo="Manual de uso")
    assert [h["donde"] for h in hallazgos(caso("Según el procedimiento, el respaldo es nocturno.", [MAN], ajustar=derivado))[0]] == ["GAP-001"]


def test_el_control_no_tiene_correccion_automatica_y_ofrece_solo_volver_y_guardar_igual():
    c = caso("Según el procedimiento, el respaldo se hace cada noche.", [MAN], control="Ajustar el respaldo según el procedimiento vigente.")
    hs, fixes = hallazgos(c)
    assert [h["donde"] for h in hs] == ["GAP-001"] and (CODIGO, "GAP-001") not in fixes


def test_el_control_no_es_un_campo_que_mira_el_control():
    c = caso("El respaldo se hace cada noche.", [MAN], titulo="Respaldo sin frecuencia definida", control="Ajustar el respaldo según el procedimiento vigente.")
    assert hallazgos(c)[0] == []


@pytest.mark.parametrize("descripcion,hay", [
    ("El ingreso manual no exige doble verificación.", False),
    ("La carga manual requiere un paso extra de revisión.", False),
    ("El registro manual indica la fecha del respaldo.", False),
    ("Según manual, el respaldo se hace cada noche.", True),
    ("El manual no define la frecuencia del respaldo.", True),
    ("Según el manual, el respaldo se hace cada noche.", True),
    ("Dicho manual indica el respaldo nocturno.", True),
])
def test_manual_es_rotulo_solo_con_determinante_o_contexto_de_fuente(descripcion, hay):
    c = caso(descripcion, [SOP], titulo="Respaldo con frecuencia distinta", control="Definir una sola frecuencia de respaldo documentada.")
    assert [h["donde"] for h in hallazgos(c)[0]] == (["GAP-001"] if hay else [])


def test_un_o_una_no_es_contexto_previo_de_fuente():
    c = caso("Según un procedimiento interno, el respaldo es nocturno.", [MAN], titulo="Respaldo con frecuencia distinta")
    assert hallazgos(c)[0] == []


def test_guardar_igual_registra_el_hallazgo(db):
    c = caso("Según el procedimiento, el respaldo se hace cada noche.", [MAN])
    base = {"doc": c["documento"], "paquete": c["paquete"], "inventario": {}, "base": None, "items": c["items"], "ids": c["ids"],
            "documentos": {}, "confirmaciones": c["confirmaciones"], "g": av.generico()}

    def calculo(ctx):
        return hav.rotulo_de_fuente({**base, "fixes": ctx["fixes"]})
    perfil = _perfil_con("Texto sin cifra.", corregible=False, calculo=calculo)
    tid = listo(db, revisiones={"URS": 3})
    m = Mundo(arriba=rev(3))
    r = m.guardar(db, tid, perfil=perfil)
    assert r["status"] == 422 and r["hallazgos"] == [{"codigo": CODIGO, "donde": "GAP-001"}] and m.escrito == []
    r = m.guardar(db, tid, perfil=perfil, aceptados=[(CODIGO, "GAP-001")])
    assert r["ok"] is True and r["autoverificacion_aceptada"] == [{"codigo": CODIGO, "donde": "GAP-001"}]
    assert m.payloads[0][av.CLAVE_ACEPTADOS][0]["codigo"] == CODIGO
    assert all("procedimiento" not in str(e[4]) for e in m.eventos) and any(CODIGO in str(e[4]) for e in m.eventos)


def test_el_hallazgo_no_copia_texto():
    c = caso("Según el procedimiento, el respaldo se hace cada noche.", [MAN])
    hs, fixes = hallazgos(c)
    assert hs and all(set(h) == {"codigo", "donde"} for h in hs)
    for h in hs:
        assert re.fullmatch(r"GAP-\d{3}", h["donde"])
        assert "procedimiento" not in json.dumps(h, ensure_ascii=False).lower()
    assert (CODIGO, "GAP-001") not in fixes
    assert copy.deepcopy(c["documento"]) == c["documento"]
