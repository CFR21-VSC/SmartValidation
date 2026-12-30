"""Redactor de URS: control de solo codigo `integridad_de_datos_sin_requisito`. Un hallazgo por tema de integridad que ningun requisito
toca, solo si la ficha declara registros electronicos o firma electronica. Sin ese dato, un aviso que no frena. Todo el texto es inventado."""
import copy

import pytest

from agentes import redactor_urs_autoverificar as autov, redactor_urs_integridad as integ, redactor_base_guardar as bg
from agentes import redactor_urs_fuentes as fu, redactor_urs_guardar as gu
from agentes.redactor_perfil_urs import PERFIL
from test_redactor_urs_almacen import con, db  # noqa: F401
from test_redactor_urs_documento import PAQUETE
from test_redactor_urs_guardar import Fakes, trabajo

CODIGO = "integridad_de_datos_sin_requisito"
ASUMIDO = "integridad_de_datos_sin_requisito_asumido"
AVISO = "integridad_de_datos_sin_declarar"
SIN_FIRMA = ["pista_de_auditoria", "control_de_acceso", "sesion", "respaldo_y_recuperacion", "fecha_y_hora"]
TODOS = ["pista_de_auditoria", "control_de_acceso", "sesion", "firma_electronica", "respaldo_y_recuperacion", "fecha_y_hora"]
UNO_POR_TEMA = {
    "pista_de_auditoria": "Conservar una pista de auditoría de cada dato",
    "control_de_acceso": "Asignar permisos según el puesto",
    "sesion": "Cerrar la pantalla tras un tiempo de inactividad",
    "firma_electronica": "Permitir firmar cada lote",
    "respaldo_y_recuperacion": "Hacer una copia de seguridad diaria",
    "fecha_y_hora": "Sincronizar el reloj del equipo",
}


SIN_DECLARAR = {**PAQUETE, "ficha": {k: v for k, v in PAQUETE["ficha"].items() if k != "integridad"}}


def declara(registros=None, firma=None):
    d = {k: v for k, v in (("registros_electronicos", registros), ("firma_electronica", firma)) if v is not None}
    return {**SIN_DECLARAR, "ficha": {**SIN_DECLARAR["ficha"], "integridad": d}} if d else SIN_DECLARAR


def ctx(textos, paquete, fuera=()):
    filas = [[f"URS-{i + 1:03d}", t, "Manual", "M", "ALTO"] for i, t in enumerate(textos)]
    secs = [{"tipo": "tabla", "titulo": autov.T_FUNC, "filas": filas}]
    if fuera:
        secs.append({"tipo": "tabla", "titulo": autov.T_EXCL, "alcanceRequisitos": "fuera-del-alcance",
                     "filas": [[f"URS-{900 + i}", t, "Manual", "M", "ALTO"] for i, t in enumerate(fuera)]})
    return {"doc": {"type": "URS", "secciones": secs}, "paquete": paquete}


def temas(textos, paquete, **kw):
    out = autov.integridad(ctx(textos, paquete, **kw))
    assert all(c in (CODIGO, ASUMIDO) for c, _d in out)
    return [d for _c, d in out]


def test_sin_ningun_requisito_del_tema_hay_un_hallazgo_por_tema():
    assert temas(["Imprimir la etiqueta del envase"], declara("si", "si")) == TODOS


@pytest.mark.parametrize("tema", TODOS)
def test_el_tema_que_un_requisito_toca_no_se_senala(tema):
    assert temas([UNO_POR_TEMA[tema]], declara("si", "si")) == [t for t in TODOS if t != tema]


@pytest.mark.parametrize("tema,texto", [
    ("pista_de_auditoria", "Registrar quién, cuándo y qué se cambió"),
    ("pista_de_auditoria", "Mostrar el audit-trail al supervisor"),
    ("pista_de_auditoria", "Mantener el historial de modificaciones"),
    ("control_de_acceso", "Cada persona debe ingresar con contraseña"),
    ("sesion", "Bloquear la cuenta luego de tres intentos fallidos"),
    ("firma_electronica", "Vincular la firma con el registro"),
    ("respaldo_y_recuperacion", "Permitir la restauración de la base"),
    ("respaldo_y_recuperacion", "Resguardar la base cada noche"),
    ("fecha_y_hora", "Guardar el sello de tiempo de la pesada"),
])
def test_otras_formas_de_decir_el_tema(tema, texto):
    assert tema not in temas([texto], declara("si", "si"))


def test_el_firmware_no_es_una_firma():
    assert "firma_electronica" in temas(["Mostrar la version del firmware"], declara("si", "si"))


def test_la_firma_solo_se_mira_si_la_ficha_la_declara():
    assert temas(["Imprimir la etiqueta"], declara("si", "no")) == SIN_FIRMA
    assert temas(["Imprimir la etiqueta"], declara("si")) == SIN_FIRMA
    assert temas(["Imprimir la etiqueta"], declara(firma="si")) == TODOS


@pytest.mark.parametrize("paquete", [declara("no", "no"), declara("no"), declara("no", "no_se")])
def test_con_los_registros_declarados_que_no_y_sin_firma_no_hay_hallazgos(paquete):
    assert temas(["Imprimir la etiqueta"], paquete) == []


def test_lo_que_esta_fuera_del_alcance_no_cuenta():
    assert "pista_de_auditoria" in temas(["Imprimir la etiqueta"], declara("si"), fuera=(UNO_POR_TEMA["pista_de_auditoria"],))


@pytest.mark.parametrize("paquete,sale", [
    (declara(), True), (declara("no_se"), True), (declara("si"), True), (declara("no"), True), (declara("si", "no_se"), True),
    (declara(firma="no"), False), (declara("si", "no"), False), (declara("si", "si"), False), (declara("no", "no"), False),
    (declara(firma="si"), False),
])
def test_aviso_solo_cuando_la_firma_no_esta_declarada(paquete, sale):
    assert integ.avisos(paquete) == ([AVISO] if sale else [])


def codigos(paquete):
    return {(d, c) for c, d in autov.integridad(ctx(["Imprimir la etiqueta del envase"], paquete))}


@pytest.mark.parametrize("registros", [None, "no_se"])
def test_registros_sin_declarar_se_asume_que_si_y_el_hallazgo_lo_dice(registros):
    assert codigos(declara(registros)) == {(t, ASUMIDO) for t in SIN_FIRMA}
    assert codigos(declara(registros, "no")) == {(t, ASUMIDO) for t in SIN_FIRMA}
    assert codigos(declara(registros, "si")) == {(t, ASUMIDO) for t in SIN_FIRMA} | {("firma_electronica", CODIGO)}


def test_con_los_registros_declarados_el_hallazgo_no_dice_que_se_asume():
    assert codigos(declara("si")) == {(t, CODIGO) for t in SIN_FIRMA}
    assert codigos(declara("no", "si")) == {(t, CODIGO) for t in TODOS}
    assert codigos(declara("no")) == set() and codigos(declara("no", "no")) == set()


def test_sin_paquete_no_hay_ficha_que_leer():
    assert codigos(None) == set()


def test_el_codigo_asumido_pasa_el_filtro_de_los_hallazgos_aceptados():
    assert bg.normalizar_hallazgos([{"codigo": ASUMIDO, "donde": "sesion"}]) == [(ASUMIDO, "sesion")]


def test_esta_en_la_declaracion_de_autoverificacion_y_no_tiene_correccion():
    assert autov.integridad in autov.DECLARACION.calculos


# ── guardado ────────────────────────────────────────────────────────────────

def _guardar(db, fk, tid, paquete, **kw):
    return gu.bg.guardar(db, PERFIL, "P1", tid, "adm", "0", confirmo_total=3, leer_documentos=lambda d, p: fk.docs,
                         leer_fuentes=lambda d, p: {"ok": True, "paquete": paquete},
                         leer_documento=lambda d, p, tipo, con=False: fk.urs, calcular_pack=fk.pack, analizar=fk.analizar,
                         diferencias=fk.diferencias, escribir=fk.escribir, auditar=lambda *a: fk.eventos.append(a) or True,
                         datos_proyecto=lambda d, p: {"system_name": "LIMS Aurora", "cliente": "Laboratorio Ejemplo"}, meta_de=gu.meta_de, **kw)


def _trabajo_con(db, paquete):
    tid, _ids = trabajo(db)
    db.execute("UPDATE redactor_trabajos SET huella_fuentes = ? WHERE id = ?", (fu.huella_paquete(paquete), tid))
    return tid


def test_sin_firma_declarada_se_guarda_y_queda_el_aviso(db):
    fk, paquete = Fakes(), declara("no")
    r = _guardar(db, fk, _trabajo_con(db, paquete), paquete)
    assert r["ok"] and r["avisos"] == [AVISO] and fk.escribir.llamadas == 1


def test_sin_dato_en_la_ficha_el_guardado_pide_decidir_sobre_lo_asumido(db):
    fk = Fakes()
    r = _guardar(db, fk, _trabajo_con(db, SIN_DECLARAR), SIN_DECLARAR)
    assert r["status"] == 422 and r["salteable"] and fk.escribir.llamadas == 0
    assert {h["codigo"] for h in r["hallazgos"]} == {ASUMIDO}


def test_guardar_igual_registra_la_decision_una_vez_y_solo_al_escribir(db):
    fk, paquete = Fakes(), declara("si", "si")
    tid = _trabajo_con(db, paquete)
    r = _guardar(db, fk, tid, paquete)
    assert r["status"] == 422 and r["reason"] == "autoverificacion" and r["salteable"] and fk.escribir.llamadas == 0
    mios = [h for h in r["hallazgos"] if h["codigo"] == CODIGO]
    assert mios and all("correccion" not in h for h in mios)
    acc = lambda: [e for e in fk.eventos if e[2].endswith("_autoverificacion_aceptada")]
    assert acc() == []
    aceptados = bg.normalizar_hallazgos([{"codigo": h["codigo"], "donde": h["donde"]} for h in r["hallazgos"]])
    r2 = _guardar(db, fk, tid, paquete, aceptados=aceptados)
    assert r2["ok"] and r2["avisos"] == [] and len(acc()) == 1
    assert _guardar(db, fk, tid, paquete, aceptados=aceptados)["reason"] == "ya_guardado" and len(acc()) == 1
    escrito = fk.escribir.ultima["args"][3]
    registrados = [(x["codigo"], x["donde"]) for x in escrito["autoverificacion_aceptada"] if x["codigo"] == CODIGO]
    assert len(registrados) == len(set(registrados)) == len(mios)
