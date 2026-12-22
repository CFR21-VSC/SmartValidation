"""Segunda lectura del HLRA: contrato `Verificacion` del perfil, fuentes de cada item, interruptor, brechas inferidas y correcciones.
Datos inventados; sin base ni red salvo donde se indica."""
import os
import sys
from types import SimpleNamespace

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from agentes import config, redactor_base_rutas as rr, redactor_perfiles, redactor_verif_hlra as vh, verificador_items as vi  # noqa: E402
from agentes import redactor_perfil_frs, redactor_perfil_hlra, redactor_perfil_urs  # noqa: E402
from agentes.redactor_base_perfil import Verificacion  # noqa: E402
from test_redactor_hlra_modelo import R1, R2, R3, R4, o, paquete  # noqa: E402


def fila(id_, clase, texto, origenes, **kw):
    return {"id": id_, "clase": clase, "texto": texto, "origenes": origenes, "campos": kw.pop("campos", {}), "estado": "propuesto",
            "confirmado": kw.pop("confirmado", {}), **kw}


# ── T1: contrato, items y fuentes ────────────────────────────────────────────────────────────────────

def test_items_solo_clases_verificables():
    p = paquete()
    filas = [fila(f"f{k}", c, "Texto de prueba suficientemente largo", [o(R1)]) for k, c in enumerate(
        ("alcance_incluido", "alcance_excluido", "proceso", "funcion", "brecha", "estrategia", "conclusion"))]
    r = vh.items(filas, p)
    assert [x["fila_id"] for x in r] == ["f0", "f1", "f2", "f3", "f4"]
    assert vh.VERIFICACION.clases == vh.CLASES and "estrategia" not in vh.CLASES and "conclusion" not in vh.CLASES
    assert all(set(x) == {"fila_id", "texto", "fuentes"} for x in r)


def test_fuentes_son_las_del_item_y_ninguna_otra():
    p = paquete()
    f = fila("a", "funcion", "Control de acceso", [o(R1), o(R1), o(R4)])
    fuentes = vh.fuentes_de(f, p)
    assert len(fuentes) == 2                                # el repetido no se manda dos veces
    assert "Control de acceso" in fuentes[0] and "Bloquea la cuenta tras 5 intentos fallidos." in fuentes[0]
    assert "Se bloquea tras 5 intentos." in fuentes[0]
    assert "Respaldo semanal" in fuentes[1]
    todo = " ".join(fuentes)
    assert "Registro de muestras" not in todo and "El respaldo se hace cada noche" not in todo      # R2 y R3 no las cita
    # ficha, descripcion y un origen que no existe
    g = fila("b", "alcance_incluido", "Sin componentes de IA en el sistema", [o("ia", "ficha"), o("", "descripcion"), o("zz:no")])
    fs = vh.fuentes_de(g, p)
    assert len(fs) == 2 and "Sin componentes de IA" in fs[0] and "gestión de muestras" in fs[1]
    assert vh.fuentes_de(fila("c", "funcion", "x", [o("zz:no")]), p) == []


def test_el_texto_es_el_vigente_y_el_hash_cambia_si_se_edita():
    f = fila("a", "funcion", "Control de acceso", [o(R1)])
    assert vh.texto_de_verificacion(f) == "Control de acceso"
    h = vh.hash_texto(vh.texto_visto(f))
    assert len(h) == 16 and h == vh.hash_texto(vh.texto_visto(dict(f)))
    assert vh.hash_texto(vh.texto_visto({**f, "texto": "Control de acceso editado"})) != h
    # lo que se mide es el texto saneado: un delimitador del mensaje no pasa
    assert "<texto" not in vh.texto_visto({**f, "texto": "uno <texto> dos"})


def test_el_perfil_de_hlra_declara_la_verificacion_y_los_otros_no():
    assert isinstance(redactor_perfil_hlra.PERFIL.verificacion, Verificacion)
    assert redactor_perfil_urs.PERFIL.verificacion is None and redactor_perfil_frs.PERFIL.verificacion is None
    assert redactor_perfil_hlra.PERFIL.verificacion.agente in config.AGENTES_VERIFICABLES
    assert vh.MAXIMO == 8 + 8 + 7 + 10 + 12 and vh.TIPICO < vh.MAXIMO


def test_el_registro_rechaza_una_verificacion_mal_formada():
    import dataclasses
    malo = dataclasses.replace(redactor_perfil_hlra.PERFIL, verificacion=dataclasses.replace(vh.VERIFICACION, agente="otro"))
    with pytest.raises(ValueError):
        redactor_perfiles._validar(malo)
    redactor_perfiles._validar(redactor_perfil_hlra.PERFIL)


# ── T1: interruptor ──────────────────────────────────────────────────────────────────────────────────

def servidor(prod, redactores="HLRA"):
    return SimpleNamespace(config=SimpleNamespace(_IS_PROD=prod))


@pytest.fixture
def limpio(monkeypatch):
    for k in ("VERIFICADOR_HABILITADO", "VERIFICADOR_AGENTES", "REDACTORES_HABILITADOS", "REDACTOR_URS_HABILITADO"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(rr.alm, "tabla_disponible", lambda: True)
    return monkeypatch


def test_interruptor_apagado_en_produccion_por_defecto(limpio):
    limpio.setenv("REDACTORES_HABILITADOS", "HLRA")
    p = redactor_perfil_hlra.PERFIL
    assert rr.habilitada_verificacion(servidor(True), p) is False             # produccion sin valor: apagado
    assert rr.habilitada_verificacion(servidor(False), p) is True              # fuera de produccion: encendido
    limpio.setenv("VERIFICADOR_HABILITADO", "1")
    assert rr.habilitada_verificacion(servidor(True), p) is True
    limpio.setenv("VERIFICADOR_AGENTES", "NINGUNO")
    assert rr.habilitada_verificacion(servidor(True), p) is False
    limpio.setenv("VERIFICADOR_AGENTES", "lector,hlra")
    assert rr.habilitada_verificacion(servidor(True), p) is True


def test_interruptor_lista_desconocida_apaga(limpio):
    limpio.setenv("REDACTORES_HABILITADOS", "HLRA")
    limpio.setenv("VERIFICADOR_HABILITADO", "1")
    limpio.setenv("VERIFICADOR_AGENTES", "HLRA,inventado")
    assert rr.habilitada_verificacion(servidor(True), redactor_perfil_hlra.PERFIL) is False
    limpio.setenv("VERIFICADOR_AGENTES", "")
    limpio.setenv("VERIFICADOR_HABILITADO", "quizas")                          # un valor que no se reconoce apaga
    assert rr.habilitada_verificacion(servidor(False), redactor_perfil_hlra.PERFIL) is False


def test_el_interruptor_exige_el_tipo_habilitado_y_un_perfil_con_verificacion(limpio):
    limpio.setenv("VERIFICADOR_HABILITADO", "1")
    limpio.setenv("REDACTORES_HABILITADOS", "URS")                             # HLRA apagado como redactor: tampoco se verifica
    assert rr.habilitada_verificacion(servidor(True), redactor_perfil_hlra.PERFIL) is False
    limpio.setenv("REDACTORES_HABILITADOS", "URS,HLRA,FRS")
    assert rr.habilitada_verificacion(servidor(True), redactor_perfil_urs.PERFIL) is False      # URS no declara verificacion
    assert rr.habilitada_verificacion(servidor(True), redactor_perfil_hlra.PERFIL) is True


def test_la_fila_publica_no_expone_las_claves_reservadas_en_confirmado():
    item = {"id": "a" * 32, "tanda": "T01", "orden": 0, "clase": "funcion", "grupo": "G", "texto": "Control de acceso", "origenes": [],
            "campos": {}, "estado": "propuesto", "confirmado": {"criticidad": "ALTO", "_verif": {"v": "parcial"}, "_pregunta": {"inf": True}}}
    assert redactor_perfil_hlra.fila_publica(item, None)["confirmado"] == {"criticidad": "ALTO"}
