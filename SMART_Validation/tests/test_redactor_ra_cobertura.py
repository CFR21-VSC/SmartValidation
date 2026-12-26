"""Redactor del RA: pisos de cobertura por codigo (registro de auditoria). Textos inventados, sin proveedor."""
import os
import sys

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

import test_redactor_ra_autoverificar as ta  # noqa: E402
from _frs_helper import _fila_urs  # noqa: E402
from agentes import redactor_ra_cobertura as cob, redactor_ra_control as ctl, redactor_ra_infra as infra, redactor_ra_modelo as mod  # noqa: E402

PIDEN = ["El sistema mantiene un audit trail de las pesadas", "Debe existir un registro de auditoría de cada alta",
         "Conservar la pista de auditoría de las recetas", "El sistema guarda el historial de cambios de cada ficha",
         "Registrar quién y cuándo modificó un peso", "El sistema registra, para cada corrección, quién la hizo y el valor anterior",
         "Dejar asentado cada borrado de una pesada con quién lo hizo", "Se debe saber quién y cuándo anuló una etiqueta"]
NO_PIDEN = ["El sistema registra cada pesada con su lote", "Muestra quién está conectado", "Permite modificar la receta",
            "El manual indica quién capacita al personal"]
URS_AUDIT = _fila_urs("URS-005", "MAN §1 (pág. 1)", "mantener un registro de auditoría de los cambios de cada muestra", "M", "ALTO")


@pytest.mark.parametrize("texto", PIDEN)
def test_detecta_el_requisito_de_auditoria(texto):
    assert cob.pide_auditoria(texto)


@pytest.mark.parametrize("texto", NO_PIDEN)
def test_no_confunde_otros_requisitos(texto):
    assert not cob.pide_auditoria(texto)


def test_un_requisito_de_auditoria_no_se_excluye_ni_se_deriva_al_ira():
    texto = "El sistema mantiene el audit trail en la base de datos del servidor"
    for motivo in ("El requisito no genera un riesgo funcional en este análisis", "Requisito de infraestructura: se evalúa en el IRA del sistema."):
        assert ctl.exclusion_indebida(motivo, texto) and not ctl.derivada_al_ira(motivo, texto)


def test_un_requisito_de_auditoria_no_es_un_limite_de_alcance():
    assert not infra.delimita_alcance({"grupo": "Alcance", "texto": "Fuera del audit trail no se incluyen otras planillas"})


def test_excluido_queda_como_hallazgo_con_salida():
    items = ta.items_base()
    exc = next(i for i in items if i["clase"] == "exclusion")
    exc["campos"]["urs"] = exc["campos"]["urs"] + ["URS-005"]
    h = ta.ver(items, d=ta.docs(extra=[URS_AUDIT]))[0]
    assert ("exclusion_indebida", "URS-005") in ta.claves(h) and "sin_registro_de_auditoria" not in ta.codigos(h)


def test_sin_requisito_de_auditoria_se_informa_y_con_el_no():
    sin = ta.docs()
    fila = next(f for s in sin["URS"]["secciones"] for f in s.get("filas") or [] if isinstance(f, list) and f[0].get("text") == "URS-001")
    fila[2] = fila[2].replace(" y su historial de cambios", "")
    h = ta.ver(d=sin)[0]
    assert ("sin_registro_de_auditoria", "0") in ta.claves(h)
    items = ta.items_base()
    items[0]["campos"]["urs"] = items[0]["campos"]["urs"] + ["URS-005"]
    assert "sin_registro_de_auditoria" not in ta.codigos(ta.ver(items, d=ta.docs(extra=[URS_AUDIT]))[0])


def test_en_categoria_1_no_se_informa():
    d = ta.docs()
    p = ta.pq(d)
    a = ta.armado(ta.items_base(), p)
    from agentes import redactor_ra_autoverificar as rav
    ctx = {"paquete": {**p, "gamp": "1"}, "documentos": d, "doc": a["documento"]}
    assert rav._g_sin_auditoria(ctx) == []


def test_las_instrucciones_dicen_los_modos_de_falla_de_la_auditoria():
    t = mod.texto_sistema()
    assert "registro de auditoría" in t and "desactivar" in t and "revise" in t
    assert {"redactor_ra_cobertura.py", "redactor_ra_cobertura.json"} <= set(mod._ARCHIVOS_DEL_RA)


# ── el bloqueo que un requisito critico exige ────────────────────────────

TEXTO_BLOQ = "impedir que se cierre una pesada sin la firma del supervisor"


def _req(texto=TEXTO_BLOQ, crit="CRITICO", ident="URS-001"):
    return {"id": ident, "texto": texto, "criticidad": crit, "grupo": "Pesadas"}


@pytest.mark.parametrize("texto", [TEXTO_BLOQ, "bloquear el equipo vencido", "rechazar un peso fuera de tolerancia",
                                   "no permitir borrar una receta en uso", "limitar el acceso a las recetas"])
def test_pide_bloqueo_solo_en_criticos(texto):
    assert cob.pide_bloqueo(_req(texto)) and not cob.pide_bloqueo(_req(texto, "ALTO"))


def test_registrar_o_mostrar_un_limite_no_pide_bloqueo():
    assert not cob.pide_bloqueo(_req("registrar cada pesada con el limite de tolerancia usado"))


@pytest.mark.parametrize("peligro", ["La pesada se cierra sin que el sistema impida la falta de firma del supervisor",
                                     "El sistema permite cerrar una pesada sin firma", "El bloqueo por firma faltante no actúa al cerrar la pesada",
                                     "El cierre sin firma del supervisor se acepta y la pesada queda liberada",
                                     "Se puede cerrar la pesada sin la firma del supervisor"])
def test_reconoce_el_riesgo_de_que_el_bloqueo_no_actua(peligro):
    assert cob.trata_el_bloqueo(peligro, TEXTO_BLOQ)


@pytest.mark.parametrize("peligro", ["La firma del supervisor queda registrada con otra fecha en la pesada",
                                     "El sistema no permite cerrar una pesada que tiene la firma y frena la producción",
                                     "El sistema permite exportar etiquetas viejas"])
def test_otra_falla_no_cubre(peligro):
    assert not cob.trata_el_bloqueo(peligro, TEXTO_BLOQ)


def test_las_palabras_comunes_no_alcanzan_como_objeto():
    assert not cob.trata_el_bloqueo("El equipo permite operar sin clave", "impedir que se pese sin tara")


def test_sin_riesgos_solo_cuenta_si_quedo_excluido():
    p = {"urs": {"requisitos": [_req()]}}
    assert cob.bloqueos_sin_riesgo([], p) == [] and cob.bloqueos_sin_riesgo([], p, {"URS-001"}) == ["URS-001"]
    assert cob.bloqueos_sin_riesgo([(["URS-001"], ["El sistema permite cerrar la pesada sin firma"])], p) == []


URS_BLOQ = _fila_urs("URS-005", "MAN §1 (pág. 1)", TEXTO_BLOQ, "M", "CRÍTICO")


def test_al_guardar_el_bloqueo_sin_riesgo_es_un_hallazgo_y_con_el_riesgo_no():
    items = ta.items_base()
    items[0]["campos"]["urs"] = items[0]["campos"]["urs"] + ["URS-005"]
    d = ta.docs(extra=[URS_BLOQ])
    assert ("bloqueo_sin_riesgo", "URS-005") in ta.claves(ta.ver(items, d=d)[0])
    items[0]["texto"] = "El sistema permite cerrar la pesada sin la firma del supervisor"
    assert "bloqueo_sin_riesgo" not in ta.codigos(ta.ver(items, d=d)[0])
