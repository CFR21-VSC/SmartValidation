"""Redactor del RA, T8: pisos de severidad por tema (reglas fijas en datos). Funciones puras; datos inventados."""
import json
import os

import pytest

from _ra_helper import paquete
from agentes import redactor_ra_pisos as pi


def _item(urs_ids, peligro="falla del registro", grupo="Registro de muestras"):
    return {"clase": "riesgo", "grupo": grupo, "texto": peligro, "campos": {"urs": list(urs_ids)}}


def _p(*textos):
    p = paquete()
    p["urs"]["requisitos"] = [{"id": f"URS-{i + 1:03d}", "clase": "funcional", "grupo": "G", "texto": t, "criticidad": "ALTO"} for i, t in enumerate(textos)]
    return p


def test_farmacovigilancia_4():
    p = _p("registrar los eventos adversos informados por los pacientes")
    assert pi.piso_de(_item(["URS-001"]), p) == {"piso": 4, "tema": "farmacovigilancia"}
    assert pi.piso_desde_textos(["Reporte de Farmacovigilancia al regulador"]) == {"piso": 4, "tema": "farmacovigilancia"}
    assert pi.piso_desde_textos(["notificar la reacción adversa"])["tema"] == "farmacovigilancia"


def test_microbiologico_grado_a_4():
    p = _p("registrar el monitoreo microbiológico de la sala Grado A con recuento de UFC")
    assert pi.piso_de(_item(["URS-001"]), p) == {"piso": 4, "tema": "microbiologico"}
    assert pi.piso_desde_textos(["monitoreo microbiologico en area Grado B"])["tema"] == "microbiologico"
    assert pi.piso_desde_textos(["resultados microbiologicos del producto"]) is None


def test_alarma_de_temperatura_4():
    p = _p("emitir una alarma cuando la temperatura de la cámara sale de rango")
    assert pi.piso_de(_item(["URS-001"]), p) == {"piso": 4, "tema": "alarmas"}
    assert pi.piso_desde_textos(["Alarmas del monitoreo de cadena de frío"])["tema"] == "alarmas"


def test_alarma_sola_sin_monitoreo_no():
    assert pi.piso_desde_textos(["mostrar una alarma sonora de bienvenida"]) is None
    assert pi.piso_desde_textos(["la alarmante demora en temperatura ambiente"]) is None
    assert pi.piso_desde_textos(["monitoreo de temperatura sin ningun otro mensaje"]) is None


def test_capacitacion_4():
    p = _p("verificar la capacitación vigente del personal antes de habilitar la tarea")
    assert pi.piso_de(_item(["URS-001"]), p) == {"piso": 4, "tema": "capacitacion"}
    assert pi.piso_desde_textos(["registrar la aptitud de los analistas"])["tema"] == "capacitacion"
    assert pi.piso_desde_textos(["personalizar el color de la pantalla"]) is None
    assert pi.piso_desde_textos(["capacitacion del proveedor externo"]) is None


def test_nunca_5(tmp_path, monkeypatch):
    for t in pi.cargar()["temas"].values():
        assert t["piso"] <= 4
    ruta = tmp_path / "r.json"
    ruta.write_text(json.dumps({"temas": {"x": {"piso": 5, "grupos": [["zzz"]]}}}), encoding="utf-8")
    monkeypatch.setattr(pi, "_RUTA", str(ruta))
    pi.cargar.cache_clear()
    try:
        assert pi.piso_desde_textos(["zzz"]) == {"piso": 4, "tema": "x"}
    finally:
        monkeypatch.undo()
        pi.cargar.cache_clear()


def test_editar_el_peligro_no_saca_el_piso():
    p = _p("emitir una alarma cuando la temperatura de la cámara sale de rango")
    it = _item(["URS-001"], peligro="texto editado sin ninguna palabra clave")
    assert pi.piso_de(it, p) == {"piso": 4, "tema": "alarmas"}
    it["grupo"] = "otro grupo"
    assert pi.piso_de(it, p)["piso"] == 4
    # y el recalculo desde el URS guardado (autoverificacion) da lo mismo
    assert pi.piso_desde_textos([r["texto"] for r in p["urs"]["requisitos"]])["piso"] == 4


def test_peligro_y_grupo_tambien_cuentan():
    p = _p("registrar cada muestra")
    assert pi.piso_de(_item(["URS-001"], peligro="eventos adversos sin registrar"), p)["tema"] == "farmacovigilancia"
    assert pi.piso_de(_item(["URS-001"], grupo="Farmacovigilancia"), p)["tema"] == "farmacovigilancia"


def test_un_fallo_interno_sube_y_none_es_solo_ningun_piso(monkeypatch):
    """Un piso regulatorio no puede fallar en silencio: la excepcion sube (la autoverificacion la convierte en `autoverificacion_fallo`)."""
    import pytest
    p = _p("registrar los eventos adversos informados por los pacientes")

    def roto():
        raise RuntimeError("reglas ilegibles")
    monkeypatch.setattr(pi, "cargar", roto)
    with pytest.raises(RuntimeError):
        pi.piso_desde_textos(["eventos adversos"])
    with pytest.raises(RuntimeError):
        pi.piso_de(_item(["URS-001"]), p)
    monkeypatch.undo()
    with pytest.raises(Exception):
        pi.piso_de(None, None)           # una entrada ilegible tampoco da «sin piso»
    assert pi.piso_de(_item(["URS-001"], peligro="falla del registro", grupo="G"), _p("registrar cada muestra")) is None


def test_sin_tema_none():
    p = _p("registrar cada muestra con su código único")
    assert pi.piso_de(_item(["URS-001"]), p) is None
    assert pi.piso_de(_item([]), p) is None
    assert pi.piso_de({}, p) is None
    assert pi.piso_desde_textos([]) is None
    assert pi.piso_desde_textos([None, 5]) is None


def test_gana_el_mayor_piso_y_el_primero_en_empate(tmp_path, monkeypatch):
    ruta = tmp_path / "r.json"
    ruta.write_text(json.dumps({"temas": {"a": {"piso": 3, "grupos": [["uno"]]}, "b": {"piso": 4, "grupos": [["uno"]]},
                                          "c": {"piso": 4, "grupos": [["uno"]]}}}), encoding="utf-8")
    monkeypatch.setattr(pi, "_RUTA", str(ruta))
    pi.cargar.cache_clear()
    try:
        assert pi.piso_desde_textos(["uno"]) == {"piso": 4, "tema": "b"}
    finally:
        monkeypatch.undo()
        pi.cargar.cache_clear()


def test_subir_al_piso():
    assert pi.con_piso(2, {"piso": 4, "tema": "alarmas"}) == 4
    assert pi.con_piso(5, {"piso": 4, "tema": "alarmas"}) == 5
    assert pi.con_piso(2, None) == 2


def test_archivo_json_existe_con_los_cuatro_temas():
    assert os.path.exists(pi._RUTA)
    assert set(pi.cargar()["temas"]) == {"farmacovigilancia", "microbiologico", "alarmas", "capacitacion"}


def test_editar_el_peligro_no_saca_el_piso_aunque_el_urs_no_diga_la_palabra():
    p = _p("registrar las lecturas de la cámara")
    editado = {**_item(["URS-001"], peligro="Falla el aviso de la cámara sin respuesta"), "texto_original": "Falla la alarma de temperatura de la cámara sin respuesta"}
    assert pi.piso_de(editado, p) == {"piso": 4, "tema": "alarmas"}              # el piso sale tambien de lo que propuso el modelo
    assert pi.piso_de(_item(["URS-001"], peligro="Falla el aviso de la cámara sin respuesta"), p) is None
    assert pi.piso_de({**editado, "texto_original": 5}, p) is None               # un original ilegible no suma ni rompe


def test_sinonimos_de_alarma_alerta_y_aviso_con_temperatura_humedad_o_monitoreo():
    for t in ("alerta de temperatura de la cámara", "avisos de humedad fuera de rango", "aviso ante una excursión de temperatura",
              "alertas del monitoreo de la cadena de frío", "emitir un aviso cuando la lectura sale de rango y hay una excursión"):
        assert (pi.piso_desde_textos([t]) or {}).get("tema") == "alarmas", t
    for t in ("aviso de vencimiento de contraseña", "alerta de nueva versión disponible", "avisar al analista de la baja de una muestra",
              "aviso de baja de una muestra"):
        assert pi.piso_desde_textos([t]) is None, t


def test_sinonimos_de_capacitacion_formacion_entrenamiento_y_calificacion_del_personal():
    for t in ("registrar la formación del personal", "controlar el entrenamiento de cada analista", "vigencia de la calificación del personal"):
        assert (pi.piso_desde_textos([t]) or {}).get("tema") == "capacitacion", t
    for t in ("formación de lotes de producción", "calificación del equipo de planta", "entrenamiento del modelo estadístico"):
        assert pi.piso_desde_textos([t]) is None, t


def test_sinonimos_microbiologicos_bioburden_carga_microbiana_y_biocarga():
    for t in ("monitoreo del bioburden en la sala", "recuento de la carga microbiana", "muestreo de biocarga del producto"):
        assert (pi.piso_desde_textos([t]) or {}).get("tema") == "microbiologico", t
    assert pi.piso_desde_textos(["informe del bioburden del lote"]) is None


# ── sinonimos genericos de los cuatro temas ──────────────────────────────────

@pytest.mark.parametrize("texto, tema", [
    ("registrar cada caso grave recibido por el centro de atención", "farmacovigilancia"),
    ("los casos graves se derivan el mismo día", "farmacovigilancia"),
    ("un caso no grave se clasifica y se archiva", "farmacovigilancia"),
    ("los casos no graves se revisan por lote", "farmacovigilancia"),
    ("enviar la constancia al notificador", "farmacovigilancia"),
    ("avisar cuando el valor de conductividad supera el límite de alerta", "alarmas"),
    ("emitir un aviso al superar el límite de acción del agua", "alarmas"),
    ("generar una alerta al superar el límite de acción del agua", "alarmas"),
    ("revisar los límites de alerta del agua purificada", "alarmas"),
    ("el usuario deja la confirmación de lectura del procedimiento", "capacitacion"),
])
def test_sinonimos_de_los_temas(texto, tema):
    piso = pi.piso_desde_textos([texto])
    assert (piso or {}).get("tema") == tema


@pytest.mark.parametrize("texto", [
    "cerrar el caso de soporte más grave de la semana",
    "notificar el vencimiento de la licencia a la autoridad del área",
    "respetar el límite de crédito del proveedor y avisar al comprador",
    "la confirmación de lectura del código de barras en el depósito",
    "el límite de acción comercial del mes",
])
def test_sinonimos_no_disparan_fuera_del_tema(texto):
    assert pi.piso_desde_textos([texto]) is None
