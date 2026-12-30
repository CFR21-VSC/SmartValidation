"""Redactor de FRS: tope de URS por tanda, dos rondas de repesca y aviso de obligatorios o criticos sin requisito. Datos inventados."""
import os
import sys

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

import _autoverificar_helper as H  # noqa: E402
from _frs_helper import _fila_urs, urs_doc  # noqa: E402
from agentes import (redactor_base_autoverificar as av, redactor_perfil_frs as pfrs, redactor_perfiles,  # noqa: E402
                     redactor_frs_tandas as ta, redactor_ra_tandas as ra_ta)

tf = H.tf
CODIGO = "urs_obligatorio_sin_frs"
RESTO = "urs_obligatorio_sin_frs_resto"


def _extra(n, tipo="D", crit="MEDIO"):
    return [_fila_urs(f"URS-{100 + i}", "MAN §1 (pág. 1)", f"hacer la cosa número {i}", tipo, crit) for i in range(n)]


def _paquete_141():
    return tf.paquete_frs(urs_extra=_extra(136))        # 141 URS en alcance, casi todos en el grupo «Accesos»


def test_ninguna_tanda_del_plan_supera_el_tope_de_urs():
    p = _paquete_141()
    plan = pfrs.PERFIL.tandas(p, None)
    assert ta.TANDA_MAX_URS == 15
    assert max(len(t["items"]) for t in plan) == 15
    assert sum(len(t["items"]) for t in plan) == 141
    assert len([t for t in plan if t["grupo"] == "Accesos"]) == 10       # 137 URS del grupo
    ta.verificar_particion(plan, p)
    assert [t["id"] for t in plan] == [f"T{n:02d}" for n in range(1, len(plan) + 1)]


def test_la_repesca_respeta_el_tope_y_lleva_su_ronda():
    p = _paquete_141()
    plan = pfrs.PERFIL.tandas(p, None)
    r1 = pfrs.PERFIL.repesca_informada([], p, plan, [], 1)
    r2 = pfrs.PERFIL.repesca_informada([], p, plan + r1, [], 2)
    for ronda, nuevas in ((1, r1), (2, r2)):
        assert max(len(t["items"]) for t in nuevas) == 15 and sum(len(t["items"]) for t in nuevas) == 141
        assert {t["ronda"] for t in nuevas} == {ronda}
    assert not {t["id"] for t in r1} & {t["id"] for t in r2}


def test_dos_rondas_solo_para_el_frs():
    assert pfrs.PERFIL.rondas_repesca == 2
    redactor_perfiles.cargar_por_defecto()
    for tipo in ("URS", "HLRA", "VP"):
        assert redactor_perfiles.perfil_de(tipo).rondas_repesca == 1, tipo


def test_el_ra_tambien_tiene_tope_de_urs_y_el_reparto_base_no():
    p = _paquete_141()
    assert max(len(t["items"]) for t in ta.particionar(p)) > 15
    assert max(len(t["items"]) for t in ra_ta.particionar(p)) <= 15
    assert max(len(t["items"]) for t in ta.repesca([{"id": r["id"]} for r in p["urs"]["requisitos"]], p, [])) > 15


def test_la_interfaz_cae_en_una_tanda_del_plan_con_tope():
    """El reparto de interfaces se calcula sobre la misma particion que el plan (con tope): no se pierde ni se duplica."""
    extra = _extra(40) + [_fila_urs("URS-190", "MAN §2 (pág. 2)", "enviar avisos al sistema de planta y recibir del sistema de planta", "D", "MEDIO")]
    p = tf.paquete_frs(urs_extra=extra)
    plan = pfrs.PERFIL.tandas(p, None)
    con_interfaz = [t["id"] for t in plan if ta.contexto_de_tanda(t, p)["interfaces"]]
    assert len(con_interfaz) == 1
    tanda = next(t for t in plan if t["id"] == con_interfaz[0])
    assert any("sistema de planta" in r["texto"] for r in ta.urs_de_tanda(tanda, p))


def test_la_estimacion_cuenta_las_tandas_del_plan_nuevo():
    p = _paquete_141()
    plan = pfrs.PERFIL.tandas(p, None)
    e = pfrs.PERFIL.estimar(p, plan, None, None)
    sin_tope = pfrs.PERFIL.estimar(p, ta.particionar(p), None, None)
    assert e["tandas"] == len(plan) > sin_tope["tandas"]
    assert e["estimado_usd"] > sin_tope["estimado_usd"] and e["maximo_usd"] > sin_tope["maximo_usd"]


# ── aviso de obligatorios o criticos sin requisito ──────────────────────────

def _caso(extra):
    p = tf.paquete_frs(urs_extra=extra)
    r = tf.armar(items=tf.items_escenario(), paquete=p)
    return {"tipo": "FRS", "documento": r["documento"], "paquete": p, "inventario": tf.inventario(), "base": None,
            "items": tf.items_escenario(), "ids": r["ids"], "documentos": {"URS": urs_doc(extra_funcionales=extra)}, "confirmaciones": {}}


def _hs(c):
    return [(h["codigo"], h["donde"]) for h in H.verificar(c)]


def test_un_obligatorio_o_un_critico_sin_frs_es_hallazgo_aunque_figure_como_pendiente():
    c = _caso([_fila_urs("URS-100", "MAN §1 (pág. 1)", "hacer la cosa uno", "M", "MEDIO"),
               _fila_urs("URS-101", "MAN §1 (pág. 1)", "hacer la cosa dos", "D", "CRÍTICO"),
               _fila_urs("URS-102", "MAN §1 (pág. 1)", "hacer la cosa tres", "D", "ALTO")])
    assert _hs(c) == [(CODIGO, "URS-100"), (CODIGO, "URS-101")]
    assert av.verificar(pfrs.PERFIL, c["documento"], **{k: v for k, v in c.items() if k not in ("tipo", "documento")})[1] == {}       # sin correccion


def test_los_deseables_no_criticos_sin_frs_no_son_hallazgo():
    assert _hs(_caso(_extra(30))) == []


def test_sin_pendientes_no_hay_hallazgo():
    assert _hs(_caso([])) == []


def test_con_muchos_sin_frs_la_lista_se_acota_y_queda_con_salida():
    """«Guardar igual» manda de vuelta a lo sumo 200: la lista no puede superar ese tope o el documento no se podria guardar."""
    hs = _hs(_caso(_extra(250, "M", "ALTO")))
    assert [c for c, _d in hs].count(CODIGO) == 100 and hs[-1] == (RESTO, "0") and len(hs) == 101
