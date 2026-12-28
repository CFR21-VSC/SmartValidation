"""Redactor del RA: la autoverificacion normaliza las fuentes una sola vez por pasada (no una por riesgo) y encuentra exactamente lo mismo.
Datos inventados, sin proveedor. El costo se mide contando llamadas, nunca con el reloj."""
import os
import sys

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

import test_redactor_ra_documento as trd  # noqa: E402
from agentes import redactor_afirmaciones as af, redactor_ra_autoverificar as rav  # noqa: E402

MARCA = "Zumbador"


def paquete_de_prueba():
    p = trd._p()
    p["documentos"][0]["items"][0]["detalle"] = "La sesión queda abierta 45 minutos; el rótulo dice «Estación Ñandú» (modo AUDIT/QZ)"
    p["ficha"] = {"descripcion": f"Equipo {MARCA} con módulo TEMP-R2 y registro «Bitácora de ÁREA»"}
    return p


# (texto del peligro, control, mitigacion). Los terminos presentes y ausentes mezclan acentos, mayusculas, signos, cifras y marcas.
CASOS = (
    ("Pérdida del registro de la muestra sin aviso al analista", "Revisa cada alta", ""),
    ("La sesión queda abierta 45 MINUTOS y el dato se pierde", "Revisa cada alta", ""),
    ("La cuenta queda abierta 90 minutos y el registro se pierde", "Revisa cada alta", ""),
    ("El dato de la muestra va al XYZ y se pierde", "Revisa cada alta", ""),
    ("El módulo TEMP-R2 pierde el dato en AUDIT/QZ", "Revisa cada alta", ""),
    ("La «estacion ñandu» no guarda el dato", "Revisa cada alta", ""),
    ("La «pantalla violeta» no guarda el dato", "Revisa cada alta", ""),
    ("La «bitácora de área» no guarda el dato", "Revisa cada alta", ""),
    ("La muestra se pierde (plazo de 7 días) sin control", "Revisa cada alta", ""),
    ("La muestra se pierde en el Punto de Venta (PV)", "Revisa cada alta", ""),
    ("El dato de la muestra se pierde", "El sistema KRT revisa cada alta", ""),
    ("El dato de la muestra se pierde", "Revisa cada alta en 3 intentos", "Revisión del LOTE BQ cada 12 horas"),
)


def items_de(n=len(CASOS)):
    out = []
    for k in range(n):
        texto, control, mitigacion = CASOS[k % len(CASOS)]
        it = trd.riesgo(f"f{k + 1}", texto=texto, control=control, mitigacion=mitigacion, orden=k)
        it["campos"]["origen_peligro"] = [{"tipo": "manual", "ref": "d1:i1"}]
        out.append(it)
    return out


def ctx_de(items, p):
    return {"items": items, "paquete": p, "ids": {i["id"]: f"RA-{n:03d}" for n, i in enumerate(items, 1)}}


def correr(items, p):
    ctx = ctx_de(items, p)
    return rav.terminos(ctx), rav.premisas(ctx)


# Lo que devolvia la autoverificacion antes de recordar la normalizacion (anotado corriendo estos mismos casos con el codigo anterior).
TERMINOS_ESPERADOS = ["RA-003", "RA-004", "RA-007", "RA-009", "RA-011", "RA-012"]
PREMISAS_ESPERADAS = ["RA-003", "RA-004", "RA-005", "RA-007", "RA-008", "RA-009"]


def test_los_hallazgos_son_los_mismos_que_antes():
    terminos, premisas = correr(items_de(), paquete_de_prueba())
    assert [d for _c, d in terminos] == TERMINOS_ESPERADOS
    assert [d for _c, d in premisas] == PREMISAS_ESPERADAS
    assert {c for c, _d in terminos} == {af.CODIGO_TERMINO} and {c for c, _d in premisas} == {"premisa_sin_fuente"}


def test_coincide_con_la_regla_compartida_sin_memoria(monkeypatch):
    """La referencia es la regla compartida tal cual, sobre las fuentes unidas en un solo texto."""
    items, p = items_de(), paquete_de_prueba()
    con_memoria = correr(items, p)

    def sin_memoria(_cache):
        return lambda t, base, extra=(), comunes=frozenset(): af.claves_sin_fuente(
            t, " ".join(base) if isinstance(base, tuple) else base, extra, comunes)
    monkeypatch.setattr(rav, "_claves_con_memoria", sin_memoria)
    assert correr(items, p) == con_memoria


@pytest.mark.parametrize("partes", [("Ámbito  GENERAL", "", "ΟΔΟΣ Σ", "İstanbul\n dos", "  ́suelto"), ("", ""), ("a", "́", "B")])
def test_normalizar_por_partes_es_igual_que_normalizar_el_texto_unido(partes):
    unido = " ".join(partes)
    assert " ".join(filter(None, map(af.norm, partes))) == af.norm(unido)
    assert af.norm(af.norm(unido)) == af.norm(unido)


def _normalizaciones_de_fuentes(monkeypatch, n):
    """(cuantas veces, cuantos caracteres) se normalizan textos que traen las fuentes del proyecto (la ficha, que ningun riesgo cita)."""
    original, vistos = af.norm, []

    def contar(t):
        if MARCA in str(t):
            vistos.append(len(str(t)))
        return original(t)
    with monkeypatch.context() as m:
        m.setattr(af, "norm", contar)
        rav.terminos(ctx_de(items_de(n), paquete_de_prueba()))
    return len(vistos), sum(vistos)


def test_la_normalizacion_de_las_fuentes_no_crece_con_la_cantidad_de_riesgos(monkeypatch):
    pocos, muchos = _normalizaciones_de_fuentes(monkeypatch, len(CASOS)), _normalizaciones_de_fuentes(monkeypatch, len(CASOS) * 8)
    assert pocos[0] > 0 and muchos == pocos
