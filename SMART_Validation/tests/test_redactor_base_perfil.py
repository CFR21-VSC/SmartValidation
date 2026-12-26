"""Base comun de redactores, T1: contrato del perfil, registro cerrado y perfil URS. Funciones puras; datos inventados."""
import os
import subprocess
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)
sys.path.insert(0, AQUI)

from agentes import config, redactor_perfiles as rp, redactor_urs_documento as doc, redactor_urs_modelo as mod, versiones  # noqa: E402
from agentes import redactor_perfil_urs as pu  # noqa: E402
from agentes.redactor_base_perfil import CampoConfirmar, ErrorPerfil, Perfil, aplica_por_categoria  # noqa: E402
from test_redactor_urs_documento import META, PAQUETE, inv, rq  # noqa: E402
from test_redactor_urs_modelo import PAQUETE as PAQ_MOD, TANDA, req, salida  # noqa: E402


@pytest.fixture(autouse=True)
def _registro_limpio():
    antes = dict(rp._PERFILES)
    rp._PERFILES.clear()
    yield
    rp._PERFILES.clear()
    rp._PERFILES.update(antes)


def test_campo_confirmar_valida_opcion_y_entero():
    s = CampoConfirmar("S", "S", "entero", minimo=1, maximo=5)
    assert s.valido(5) is True and s.valido(1) is True
    assert s.valido(6) is False and s.valido(0) is False
    assert s.valido(True) is False and s.valido("3") is False and s.valido(3.0) is False
    o = CampoConfirmar("tipo", "Tipo", "opcion", ("M", "D"))
    assert o.valido("M") is True and o.valido("X") is False and o.valido(None) is False and o.valido(1) is False


def test_registrar_rechaza_tipo_agente_y_campos_invalidos():
    base = pu.PERFIL
    for malo in (Perfil(tipo="XYZ", agente="redactor_urs", documento="X"),
                 Perfil(tipo="FRS", agente="no_existe", documento="FRS"),
                 Perfil(tipo="FRS", agente="redactor_urs", documento="FRS", campos_item=(CampoConfirmar("1x", "x", "opcion", ("a",)),)),
                 Perfil(tipo="FRS", agente="redactor_urs", documento="FRS",
                        campos_item=(CampoConfirmar("a", "a", "opcion", ("a",)), CampoConfirmar("a", "b", "opcion", ("b",))))):
        with pytest.raises(ValueError):
            rp.registrar(malo)
    rp.registrar(base)
    assert rp.registrados() == ("URS",)


def test_registro_cerrado_y_ordenado():
    rp.cargar_por_defecto()
    rp.cargar_por_defecto()
    assert rp.registrados() == ("HLRA", "VP", "URS", "FRS", "RA")
    with pytest.raises(KeyError):
        rp.perfil_de("DS")
    assert rp.perfil_de("URS") is pu.PERFIL
    assert config.TIPOS_REDACTOR == ("HLRA", "VP", "URS", "FRS", "DS", "RA", "IRA")


def test_aplica_por_categoria():
    assert aplica_por_categoria("FRS", "3")["valor"] == "no"
    assert aplica_por_categoria("FRS", "4")["valor"] == "si"
    assert aplica_por_categoria("DS", "4")["valor"] == "opcional"
    assert aplica_por_categoria("DS", "5")["valor"] == "si"
    assert aplica_por_categoria("HLRA", None) == {"valor": "si", "motivo": "siempre"}
    assert aplica_por_categoria("FRS", None) == {"valor": "desconocido", "motivo": "categoria_sin_decidir"}
    assert aplica_por_categoria("FRS", "4")["motivo"] == "categoria"
    assert aplica_por_categoria("FRS", "1")["valor"] == "desconocido"


def test_perfil_urs_no_cambia_lo_envuelto():
    P = pu.PERFIL
    assert P.esquema_salida() == mod.esquema_salida()
    assert P.texto_sistema() == mod.texto_sistema()
    v = P.versiones_vigentes()
    assert v == mod.versiones_vigentes()
    assert versiones.registrada("redactor_urs.instrucciones", v["instrucciones"]["legible"], v["instrucciones"]["huella"])
    assert versiones.registrada("redactor_urs.verificacion", v["verificacion"]["legible"], v["verificacion"]["huella"])
    r = subprocess.run(["git", "diff", "--stat", "--", "agentes/redactor_urs_modelo.py", "agentes/redactor_urs_documento.py",
                        "agentes/prompts/redactor_urs.sistema.txt"], cwd=RAIZ, capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == ""


def test_perfil_urs_ida_y_vuelta_de_requisitos():
    plano = mod.verificar(salida(req("Registrar cada intento de acceso fallido en el historial")), TANDA, PAQ_MOD)
    assert plano["forma_ok"] and len(plano["requisitos"]) == 1
    r = plano["requisitos"][0]
    item = pu.a_item(r)
    assert item["campos"]["tipo_propuesto"] == "M" and item["campos"]["criticidad_propuesta"] == "ALTO"
    assert item["clase"] == "funcional" and item["texto"] == r["texto"] and item["origenes"] == r["origenes"]
    assert pu.campos_de_item(item) == {"tipo_propuesto": "M", "criticidad_propuesta": "ALTO", "criticidad_hlra": None,
                                       "tema": "ninguno", "nota_ref": "", "carencia": False}
    v = pu.verificar(salida(req("Registrar cada intento de acceso fallido en el historial")), TANDA, PAQ_MOD)
    assert v["forma_ok"] and v["documento"] == {} and v["items"] == [item]
    # canonico del almacen -> plano de hoy: mismas claves y valores
    alm_item = {**item, "id": "a" * 32, "orden": 0, "estado": "aceptado", "confirmado": {"tipo": "M", "criticidad": "ALTO"},
                "doc_id": "URS-001", "texto_original": item["texto"], "editado": False, "decidido_por": "ana", "decidido_en": 1.0}
    plano_fila = pu.a_plano(alm_item)
    assert plano_fila["tipo_propuesto"] == "M" and plano_fila["tipo_confirmado"] == "M" and plano_fila["urs_id"] == "URS-001"
    assert plano_fila["criticidad_origen"] == "agente" and plano_fila["texto_original"] == item["texto"]
    assert pu.fila_publica(alm_item, None) == plano_fila and "fuente" in pu.fila_publica(alm_item, PAQ_MOD)


def test_campos_de_item_invalido_lanza_error_con_codigo():
    with pytest.raises(ErrorPerfil) as e:
        pu.campos_de_item({"campos": {"tipo_propuesto": "Z"}})
    assert e.value.codigo == "campos"


def test_perfil_urs_enriquece_con_la_criticidad_del_hlra():
    item = pu.a_item(mod.verificar(salida(req("Registrar cada intento de acceso fallido en el historial", hlra_ref="H1",
                                              criticidad_propuesta="MEDIO")), TANDA, PAQ_MOD)["requisitos"][0])
    out = pu.enriquecer([item], PAQ_MOD)[0]
    assert out["campos"]["criticidad_propuesta"] == "CRITICO" and out["campos"]["criticidad_hlra"] == "CRITICO"


def test_perfil_urs_armar_da_el_mismo_documento():
    reqs = [rq("r1"), rq("r2", "dar de baja una muestra con su motivo", origenes=[{"tipo": "manual", "ref": "d1:b"}], tipo="D", crit="MEDIO",
               fuera=True)]
    items = [{"id": r["req_id"], "tanda": "T01", "orden": i, "clase": r["clase"], "grupo": r["grupo"], "texto": r["texto"],
              "origenes": r["origenes"], "campos": {"tema": r["tema"], "nota_ref": r["nota_ref"]},
              "estado": "fuera_alcance" if r["fuera_alcance"] else "aceptado",
              "confirmado": {"tipo": r["tipo"], "criticidad": r["criticidad"]}, "doc_id": None} for i, r in enumerate(reqs)]
    esperado = doc.armar(reqs, PAQUETE, inventario=inv(), base=None, meta=META)
    obtenido = pu.PERFIL.armar(items, PAQUETE, inventario=inv(), base=None, meta=META, confirmaciones={})
    assert obtenido["documento"] == esperado["documento"] and obtenido["ids"] == esperado["ids"]


# ── campo que se exige solo bajo una condicion (exige_campo) ─────────────────────────────────────────────────────
from agentes import redactor_base_almacen as _alm  # noqa: E402

_COND = CampoConfirmar("Pres", "P residual", "entero", minimo=1, maximo=3, exige_campo="mitigacion")


def _fila(campos, confirmado=None, clase="funcion"):
    return {"id": "i1", "clase": clase, "estado": "propuesto", "campos": campos, "confirmado": confirmado or {}}


def test_exige_campo_vacio_no_pide():
    assert _COND.se_exige_a("funcion", {}) is False and _COND.se_exige_a("funcion", {"mitigacion": ""}) is False
    assert _COND.se_exige_a("funcion", {"mitigacion": "   "}) is False and _COND.se_exige_a("funcion", None) is False
    assert _COND.se_exige_a("funcion", {"mitigacion": 5}) is False
    perfil = Perfil(tipo="FRS", agente="redactor_urs", documento="FRS", campos_item=(_COND,))
    assert _alm._pendientes(perfil, [_fila({"mitigacion": ""})], {})["sin_Pres"] == 0
    assert _alm._campos_exigidos(perfil, _fila({})) == []


def test_exige_campo_con_texto_pide():
    assert _COND.se_exige_a("funcion", {"mitigacion": "Doble verificacion"}) is True
    perfil = Perfil(tipo="FRS", agente="redactor_urs", documento="FRS", campos_item=(_COND,))
    assert _alm._pendientes(perfil, [_fila({"mitigacion": "Doble verificacion"})], {})["sin_Pres"] == 1
    assert _alm._pendientes(perfil, [_fila({"mitigacion": "x"}, {"Pres": 1})], {})["sin_Pres"] == 0
    assert [c.nombre for c in _alm._campos_exigidos(perfil, _fila({"mitigacion": "x"}))] == ["Pres"]
    con_clase = CampoConfirmar("Pres", "P", "entero", minimo=1, maximo=3, clases=("otra",), exige_campo="mitigacion")
    assert con_clase.se_exige_a("funcion", {"mitigacion": "x"}) is False       # la clase sigue valiendo


def test_sin_exige_campo_el_comportamiento_es_el_de_siempre():
    c = CampoConfirmar("S", "S", "entero", minimo=1, maximo=5, clases=("funcion",))
    assert c.se_exige_a("funcion") is True and c.se_exige_a("funcion", {}) is True and c.se_exige_a("otra") is False
    assert CampoConfirmar("S", "S", "entero").se_exige_a("lo_que_sea", {"x": 1}) is True


def test_publico_trae_exige_campo():
    assert _COND.publico()["exige_campo"] == "mitigacion"
    assert CampoConfirmar("S", "S", "entero").publico()["exige_campo"] == ""
