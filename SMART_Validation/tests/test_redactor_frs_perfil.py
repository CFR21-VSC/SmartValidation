"""Redactor de FRS, T8: el perfil se registra, valida la forma de sus items, arma la fila publica y delega lo demas. Datos inventados."""
import copy
import os
import re
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import config, redactor_base_perfil as bp, redactor_frs_documento as dfr, redactor_frs_modelo as mod  # noqa: E402
from agentes import redactor_perfil_frs as pf, redactor_perfiles as rp  # noqa: E402
from agentes.redactor_base_perfil import ErrorPerfil  # noqa: E402
from _frs_helper import inventario  # noqa: E402
from test_redactor_frs_documento import META, PAQUETE, items_escenario, por_texto  # noqa: E402


def sin(items, trozo):
    return [i for i in items if trozo not in i["texto"]]


def test_el_perfil_se_registra_y_el_registro_queda_ordenado():
    rp.cargar_por_defecto()
    rp.cargar_por_defecto()
    assert rp.registrados() == ("HLRA", "VP", "URS", "FRS", "RA")
    assert rp.perfil_de("FRS").agente == "redactor_frs" and rp.perfil_de("FRS") is pf.PERFIL
    with pytest.raises(KeyError):
        rp.perfil_de("DS")


def test_el_orden_de_trabajo_es_el_del_dueno():
    assert config.TIPOS_REDACTOR == ("HLRA", "VP", "URS", "FRS", "DS", "RA", "IRA") == bp.TIPOS


def test_aplica_por_categoria():
    assert pf.PERFIL.aplica("3", None) == {"valor": "no", "motivo": "categoria"}
    assert pf.PERFIL.aplica("4", None)["valor"] == "si" and pf.PERFIL.aplica("5", None)["valor"] == "si"
    assert pf.PERFIL.aplica(None, None) == {"valor": "desconocido", "motivo": "categoria_sin_decidir"}


def test_campos_de_item_valida_forma_exacta():
    it = items_escenario()[0]
    assert set(pf.campos_de_item(it)) == {"urs_origen", "protocolo", "rotulo", "notificacion"}
    for cambio in ({"rotulo": None}, {"urs_origen": ["X"]}, {"urs_origen": ["URS-001", 3]}, {"urs_origen": "URS-001"}):
        malo = copy.deepcopy(it)
        if cambio.get("rotulo", 0) is None:
            del malo["campos"]["rotulo"]
        else:
            malo["campos"].update(cambio)
        with pytest.raises(ErrorPerfil) as e:
            pf.campos_de_item(malo)
        assert e.value.codigo == "campos"
    with pytest.raises(ErrorPerfil):
        pf.campos_de_item({"campos": None})


def test_fila_publica_trae_lo_heredado_y_la_fuente():
    items = items_escenario()
    it = next(i for i in items if i["campos"]["urs_origen"] == ["URS-001", "URS-002"])
    fila = pf.fila_publica(it, PAQUETE)
    assert fila["campos"]["tipo_heredado"] == "M" and fila["campos"]["criticidad_heredada"] == "CRITICO"
    assert isinstance(fila["fuente"], str)
    assert "tipo_heredado" not in it["campos"]               # no muta el item
    con_manual = [pf.fila_publica(i, PAQUETE)["fuente"] for i in items if any(o["tipo"] == "manual" for o in i["origenes"])]
    assert con_manual and any("MAN-X-001" in f for f in con_manual)
    sin_paquete = pf.fila_publica(it, None)
    assert "tipo_heredado" not in sin_paquete["campos"] and "fuente" not in sin_paquete


def test_cobertura_informa_los_urs_sin_requisito():
    items = items_escenario()
    c = pf.cobertura(sin(items, "bloqueo de la cuenta"), PAQUETE)
    assert c["urs_sin_frs"] == [{"id": "URS-003", "tipo": "D", "criticidad": "MEDIO"}]
    assert c["urs_obligatorios_sin_frs"] == 0 and c["total_urs"] == 5
    c1 = pf.cobertura([i for i in items if "URS-001" not in i["campos"]["urs_origen"]], PAQUETE)
    assert c1["urs_obligatorios_sin_frs"] == 1
    sin_if = pf.cobertura([i for i in items if i["clase"] != "interfaz"], PAQUETE)
    assert sin_if["interfaces_sin_frs"] == [{"ref": "interfaces.1", "nombre": "Sistema de planta"}]
    assert pf.cobertura(items, PAQUETE)["urs_sin_frs"] == []


def test_un_urs_no_funcional_solo_con_fila_de_desempeno_cuenta_como_sin_frs():
    items = [i for i in items_escenario() if "respuesta de cada consulta" not in i["texto"]]
    c = pf.cobertura(items, PAQUETE)
    assert [u["id"] for u in c["urs_sin_frs"]] == ["URS-NF-002"] and c["urs_nf_sin_frs"] == 1


def test_un_item_descartado_no_cubre():
    items = copy.deepcopy(items_escenario())
    for i in items:
        if "URS-001" in i["campos"]["urs_origen"]:
            i["estado"] = "descartado"
    ids = [u["id"] for u in pf.cobertura(items, PAQUETE)["urs_sin_frs"]]
    assert "URS-001" in ids


class _S:
    def __init__(self, r):
        self.r = r

    def _doc_resolve(self, db, pid, tipo, rev):
        assert tipo == "FRS"
        return self.r


def test_base_de_con_falsos():
    assert pf.base_de(_S(({"x": 1}, None)), None, "p", "nuevo") == (None, "frs_existente")
    assert pf.base_de(_S((None, "ambiguo")), None, "p", "nuevo") == (None, "frs_ambiguo")
    assert pf.base_de(_S((None, None)), None, "p", "nuevo") == (None, None)


def test_armar_del_perfil_es_el_del_modulo():
    items = items_escenario()
    a = pf.PERFIL.armar(items, PAQUETE, inventario=inventario(), base=None, meta=META, confirmaciones={})
    b = dfr.armar(items, PAQUETE, inventario=inventario(), base=None, meta=META, confirmaciones={})
    assert a["documento"] == b["documento"] and a["ids"] == b["ids"]


def test_versiones_del_perfil_son_las_del_modulo():
    assert pf.PERFIL.versiones_vigentes() == mod.versiones_vigentes()


def test_los_mensajes_propios_y_sin_campos_a_confirmar():
    assert set(pf.PERFIL.mensajes) == {"frs_existente", "frs_ambiguo"}
    assert [c.nombre for c in pf.PERFIL.campos_item] == ["destino"] and pf.PERFIL.campos_documento(PAQUETE) == () and pf.PERFIL.modos == ("nuevo",)
    assert pf.PERFIL.frenan_al_guardar == ("URS",) and pf.PERFIL.documentos_arriba == ("URS", "HLRA")


def test_el_perfil_no_conoce_otros_tipos():
    import inspect
    fuente = inspect.getsource(pf)
    assert not re.search(r"if\s+\w*tipo\w*\s*==", fuente)


# ── B: el FRS hereda la marca de carencia del URS de origen, calculada por codigo ─────────────────────────────
def test_la_fuente_del_frs_hereda_la_carencia_del_urs_de_origen_sin_tocar_el_paquete():
    items = items_escenario()
    it = next(i for i in items if i["campos"]["urs_origen"] == ["URS-001", "URS-002"])
    paq = copy.deepcopy(PAQUETE)
    antes = copy.deepcopy(paq["urs"])
    assert "carencia" not in pf.fila_publica(it, paq)["fuente"]
    for r in paq["urs"]["requisitos"]:
        if r["id"] == "URS-002":
            r["fuente"] += " | Surge de una carencia documentada"
    antes_marcado = copy.deepcopy(paq["urs"])
    fila = pf.fila_publica(it, paq)
    assert fila["fuente"].endswith("Surge de una carencia documentada") and fila["fuente"].count("Surge de una carencia documentada") == 1
    assert paq["urs"] == antes_marcado and set(antes_marcado) == set(antes)          # el paquete (lo que ve el modelo) no cambia
    otro = next(i for i in items if "URS-002" not in i["campos"]["urs_origen"] and "URS-001" not in i["campos"]["urs_origen"])
    assert "carencia" not in pf.fila_publica(otro, paq)["fuente"]


def test_un_urs_cuyo_tema_es_un_punto_abierto_no_cuenta_como_sin_frs_y_se_informa_aparte():
    import copy
    from agentes import redactor_frs_documento as dfr
    items = sin(items_escenario(), "bloqueo de la cuenta")
    p = copy.deepcopy(PAQUETE)
    u3 = next(r for r in p["urs"]["requisitos"] if r["id"] == "URS-003")
    p["urs"]["puntos_abiertos"] = [{"texto": "Las fuentes difieren sobre algo del bloqueo de la cuenta", "fuente": u3["fuente"].split(" | ")[0] + " | OTRA §1.1 (pág. 2)"}]
    c = pf.cobertura(items, p)
    assert c["urs_sin_frs"] == [] and c["total_sin_frs"] == 0 and c["urs_obligatorios_sin_frs"] == 0
    assert c["urs_en_punto_abierto"] == [{"id": "URS-003", "tipo": "D", "criticidad": "MEDIO"}] and c["total_en_punto_abierto"] == 1
    # el documento sigue listando todo lo que no tiene FRS (la verificacion lo compara con lo citado)
    assert [u["id"] for u in dfr.cobertura_de(items, p)["urs_sin_frs"]] == ["URS-003"]
    # sin puntos, nada cambia
    assert pf.cobertura(items, PAQUETE)["urs_en_punto_abierto"] == []
