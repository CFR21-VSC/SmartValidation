"""Redactor del RA, T11: el perfil se registra, valida la forma de sus items, arma la fila publica y delega lo demas. Datos inventados."""
import copy

import pytest

from _ra_helper import paquete
from test_redactor_ra_documento import PAQUETE, riesgo, exclusion
from agentes import config, redactor_base_almacen as alm, redactor_perfil_ra as pr, redactor_perfiles as rp, redactor_ra_modelo as mod
from agentes.redactor_base_perfil import ErrorPerfil


def test_registro_incluye_ra():
    rp.cargar_por_defecto()
    rp.cargar_por_defecto()
    assert rp.registrados() == ("HLRA", "VP", "URS", "FRS", "RA")
    assert rp.perfil_de("RA") is pr.PERFIL and pr.PERFIL.agente == "redactor_ra" == mod.AGENTE and pr.PERFIL.documento == "RA"
    assert pr.PERFIL.documentos_arriba == ("URS", "FRS", "HLRA") and pr.PERFIL.frenan_al_guardar == ("URS", "FRS", "HLRA")
    assert pr.PERFIL.campos_editables == ("control", "mitigacion")
    for tabla in (config.MODELO_POR_AGENTE, config.ESFUERZO_POR_AGENTE, config.MAX_TOKENS_SALIDA, config.ESPERA_S_POR_AGENTE, config.TOKENS_SALIDA_TIPICOS):
        assert "redactor_ra" in tabla
    assert config.MODELO_POR_AGENTE["redactor_ra"] == "claude-sonnet-5-5" and config.ESFUERZO_POR_AGENTE["redactor_ra"] == "medium"
    assert config.MAX_TOKENS_SALIDA["redactor_ra"] == 16000 and config.ESPERA_S_POR_AGENTE["redactor_ra"] == 300
    assert config.TOKENS_SALIDA_TIPICOS["redactor_ra"] == 6000


def test_apagado_en_produccion_y_aplica_siempre():
    assert config.redactor_habilitado(True, "RA") is False
    assert pr.PERFIL.aplica("3", None)["valor"] == "si" and pr.PERFIL.aplica(None, None)["valor"] == "si"


def test_campos_item_validos_en_registro():
    rp.olvidar("RA")
    rp.registrar(pr.PERFIL)                      # _validar no lanza
    por_nombre = {c.nombre: c for c in pr.PERFIL.campos_item}
    assert list(por_nombre) == ["S", "P", "D", "Pres", "Dres", "mitigacion"]
    assert (por_nombre["S"].minimo, por_nombre["S"].maximo) == (1, 5)
    assert all((por_nombre[k].minimo, por_nombre[k].maximo) == (1, 3) for k in ("P", "D", "Pres", "Dres"))
    assert all(c.clases == ("riesgo",) for c in pr.PERFIL.campos_item)
    assert por_nombre["mitigacion"].opciones == ("aceptada", "rechazada") and por_nombre["mitigacion"].exige_campo == "mitigacion"
    assert pr.PERFIL.campos_documento() == ()


def test_mitigacion_vacia_no_pide_confirmar():
    it = riesgo("i1", mitigacion="")
    exigidos = [c.nombre for c in alm._campos_exigidos(pr.PERFIL, it)]
    assert exigidos == ["S", "P", "D", "Pres", "Dres"]
    con = riesgo("i2", mitigacion="Doble control de cada alta")
    assert "mitigacion" in [c.nombre for c in alm._campos_exigidos(pr.PERFIL, con)]
    editada = riesgo("i3", mitigacion="", confirmado={"campos": {"mitigacion": "Aviso al jefe"}})
    assert "mitigacion" in [c.nombre for c in alm._campos_exigidos(pr.PERFIL, editada)]
    ex = exclusion("i4")
    assert alm._campos_exigidos(pr.PERFIL, ex) == []


def test_campos_de_item_valida_forma_exacta():
    r, e = riesgo("i1"), exclusion("i2")
    assert pr.campos_de_item(r) == r["campos"] and pr.campos_de_item(e) == e["campos"]
    malos = []
    for k in ("fundamento", "S_propuesta", "urs"):
        m = copy.deepcopy(r)
        del m["campos"][k]
        malos.append(m)
    m = copy.deepcopy(r)
    m["campos"]["S_propuesta"] = True
    malos.append(m)
    m = copy.deepcopy(r)
    m["campos"]["urs"] = ["X"]
    malos.append(m)
    m = copy.deepcopy(e)
    m["campos"]["marcador"] = "si"
    malos.append(m)
    malos.append({"campos": None})
    for m in malos:
        with pytest.raises(ErrorPerfil) as ex:
            pr.campos_de_item(m)
        assert ex.value.codigo == "campos"


def test_fila_publica_trae_calculo_y_piso():
    p = copy.deepcopy(PAQUETE)
    it = riesgo("i1", urs=("URS-001",), S=3, P=3, D=3, Pres=1, Dres=1, control="Revisa cada alta")
    fila = pr.fila_publica(it, p)
    assert fila["id"] == "i1" and fila["clase"] == "riesgo" and fila["campos"]["urs"] == ["URS-001"]
    c = fila["calculado"]
    assert c["RI"] == 27 and c["nivel"] == "ALTO" and c["respaldo"] == "control" and c["RR"] == 3 and c["nivel_residual"] == "BAJO"
    assert fila["S_sugerida"] == 4 and fila["piso"] is None
    assert isinstance(fila["fuente"], str) and "MAN-X-001" in fila["fuente"] and fila["origenes_heredados"] is not None
    assert "calculado" not in it and "fuente" not in it
    sin_paquete = pr.fila_publica(it, None)
    assert "fuente" not in sin_paquete and "calculado" not in sin_paquete and sin_paquete["id"] == "i1"


def test_fila_publica_con_piso_y_edicion():
    p = copy.deepcopy(PAQUETE)
    p["urs"]["requisitos"][0]["texto"] = "registrar cada evento adverso para la farmacovigilancia"
    it = riesgo("i1", urs=("URS-001",), S=2, control="")
    fila = pr.fila_publica(it, p)
    assert fila["piso"]["piso"] == 4 and fila["piso"]["tema"]
    editado = riesgo("i2", mitigacion="", control="", confirmado={"campos": {"mitigacion": "Doble control"}})
    assert pr.fila_publica(editado, p)["campos"]["mitigacion"] == "Doble control"


def test_fila_publica_nunca_lanza():
    roto = riesgo("i1")
    roto["campos"]["urs"] = [None]
    fila = pr.fila_publica(roto, {"urs": None})
    assert fila["id"] == "i1" and fila["fuente"] == ""
    ex = pr.fila_publica(exclusion("i2"), PAQUETE)
    assert "calculado" not in ex and ex["campos"]["marcador"] is False


def test_cobertura_y_repesca_son_las_del_ra():
    filas = [riesgo("i1", urs=("URS-001",))]
    c = pr.PERFIL.cobertura(filas, PAQUETE)
    assert c["total_sin_riesgo"] == len(PAQUETE["urs"]["requisitos"]) - 1 and {"id": "URS-001"} not in c["urs_sin_riesgo"]


def test_base_de_un_ra_existente_no_se_redacta_otra_vez():
    class S:
        def __init__(self, row, err):
            self.r = (row, err)

        def _doc_resolve(self, db, pid, tipo, rev):
            assert tipo == "RA"
            return self.r
    assert pr.base_de(S(None, None), None, "p", "nuevo") == (None, None)
    assert pr.base_de(S({"id": 1}, None), None, "p", "nuevo") == (None, "ra_existente")
    assert pr.base_de(S(None, "x"), None, "p", "nuevo") == (None, "ra_ambiguo")


def test_fila_publica_avisa_cuando_el_riesgo_cuelga_solo_de_alcance_o_entorno():
    p = copy.deepcopy(PAQUETE)
    it = riesgo("i1", urs=("URS-001",))
    assert "aviso_alcance" not in pr.fila_publica(it, p)
    p["urs"]["requisitos"][0].update(grupo="Alcance", texto="controlar las muestras desde el ingreso hasta el descarte")
    fila = pr.fila_publica(it, p)
    assert fila["aviso_alcance"] == "cuelga_solo_de_delimitacion" and "aviso_alcance" not in fila["campos"]
    assert "aviso_alcance" not in pr.fila_publica(exclusion("i2"), p)
