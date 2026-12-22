"""FRS: los URS en alcance sin FRS se listan TODOS en el documento (en rangos compactos si son muchos) y la autoverificacion los lee
completos y recuenta el total. Datos inventados."""
import copy
import os
import re
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

import _autoverificar_helper as H  # noqa: E402
from _frs_helper import _fila_urs, urs_doc  # noqa: E402
from agentes import redactor_frs_documento as fdo  # noqa: E402

tf = H.tf


def caso(n, salto=1):
    extra = [_fila_urs(f"URS-{100 + salto * i}", "MAN §1 (pág. 1)", f"hacer la cosa número {i}", "D", "MEDIO") for i in range(n)]
    p = tf.paquete_frs(urs_extra=extra)
    r = tf.armar(items=tf.items_escenario(), paquete=p)
    return {"tipo": "FRS", "documento": r["documento"], "paquete": p, "inventario": tf.inventario(), "base": None,
            "items": tf.items_escenario(), "ids": r["ids"], "documentos": {"URS": urs_doc(extra_funcionales=extra)}, "confirmaciones": {}}


def fila_pendiente(d):
    for s in d["secciones"]:
        for f in s.get("filas") or []:
            if isinstance(f, list) and len(f) == 3 and isinstance(f[2], str) and f[2].startswith("Pendiente:"):
                return f
    return None


@pytest.mark.parametrize("salto", [1, 2])
@pytest.mark.parametrize("n", [0, 1, 20, 21, 67])
def test_pendientes_completos_sin_hallazgos_falsos(n, salto):
    c = caso(n, salto)
    f = fila_pendiente(c["documento"])
    assert (f is None) == (n == 0)
    if f:
        assert f[2].startswith(f"Pendiente: {n} URS en alcance sin FRS (") and "…" not in f[2]
    assert H.verificar(c) == [], H.verificar(c)


def test_los_rangos_son_compactos_y_cubren_todo():
    assert fdo._rangos_urs([f"URS-{n:03d}" for n in range(21, 35)]) == "URS-021 a URS-034"
    assert fdo._rangos_urs(["URS-001", "URS-002", "URS-005"]) == "URS-001, URS-002, URS-005"
    assert fdo._rangos_urs(["URS-NF-001", "URS-NF-002", "URS-NF-003", "URS-004"]) == "URS-004, URS-NF-001 a URS-NF-003"


def test_un_pendiente_omitido_del_texto_sigue_dando_hallazgo_y_el_total_se_recuenta():
    c = caso(30, 2)
    d = copy.deepcopy(c["documento"])
    f = fila_pendiente(d)
    f[2] = f[2].replace("URS-100, ", "", 1)
    hs = {(h["codigo"], h["donde"]) for h in H.verificar(c, doc=d)}
    assert ("urs_en_alcance_fuera_en_silencio", "URS-100") in hs, hs
    d2 = copy.deepcopy(c["documento"])
    f2 = fila_pendiente(d2)
    f2[2] = f2[2].replace("Pendiente: 30 ", "Pendiente: 12 ", 1)
    assert any(h["codigo"] in ("cobertura_declarada_falsa", "pendientes_total") for h in H.verificar(c, doc=d2))


def test_con_255_urs_y_5_cubiertos_el_documento_dice_la_verdad():
    from agentes import redactor_frs_documento as d
    c = caso(250)
    f = fila_pendiente(c["documento"])
    assert f[2].startswith("Pendiente: 250 URS en alcance sin FRS (URS-100 a URS-349)"), f[2][:90]
    texto = " ".join(H.av.generico()._cadenas(c["documento"])) if hasattr(H, "av") else str(c["documento"])
    total = len(c["paquete"]["urs"]["requisitos"])
    assert f"{total - 250} de {total} URS con al menos un requisito" in texto
    assert H.verificar(c) == [], H.verificar(c)
    cob = d.cobertura_de(c["items"], c["paquete"])
    assert len(cob["urs_sin_frs"]) == 250 and cob["total_sin_frs"] == 250
    pantalla = d.cobertura_de(c["items"], c["paquete"], tope=200)
    assert len(pantalla["urs_sin_frs"]) == 200 and pantalla["total_sin_frs"] == 250
