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


def test_archivo_json_existe_con_sus_temas():
    assert os.path.exists(pi._RUTA)
    assert set(pi.cargar()["temas"]) == {"farmacovigilancia", "microbiologico", "alarmas", "capacitacion", "trazabilidad", "tecnovigilancia", "habilitaciones"}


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


# ── quinto piso: perdida de trazabilidad de un registro critico (2026-12-24) ────────────────────

@pytest.mark.parametrize("texto", [
    "El resultado se sobrescribe sin conservar el valor anterior",
    "La aprobación se hace con un usuario genérico y no se sabe quién decidió",
    "Se pierde la trazabilidad entre la muestra y su origen",
    "El registro pierde el vínculo con el lote que lo originó",
    "El rastro de auditoría se puede apagar durante la carga de datos crudos",
    "No queda registro de quién cambió la disposición",
    "No se puede reconstruir la historia del desvío",
    "La calibración se modifica sin dejar rastro",
    "Las firmas salen de una cuenta compartida y la liberación queda sin autor",
])
def test_perdida_de_trazabilidad_de_un_registro_critico_4(texto):
    assert pi.piso_de(_item(["URS-001"], peligro=texto, grupo="G"), _p("guardar lo cargado")) == {"piso": 4, "tema": "trazabilidad"}


@pytest.mark.parametrize("texto", [
    "La matriz de trazabilidad no cubre una especificación",
    "La trazabilidad de requisitos queda incompleta para la liberación de la versión",
    "El registro de auditoría del servidor de correo se llena y deja de rotar",
    "El sistema no está disponible cuando hay que cargar el resultado del lote",
    "La cuenta compartida de la impresora queda bloqueada",
])
def test_la_trazabilidad_no_dispara_de_mas(texto):
    assert pi.piso_de(_item(["URS-001"], peligro=texto, grupo="G"), _p("guardar lo cargado")) is None


def test_una_matriz_de_trazabilidad_no_tapa_una_perdida_real():
    t = "La matriz de trazabilidad está al día, pero el resultado se modifica sin dejar rastro"
    assert pi.piso_desde_textos([t]) == {"piso": 4, "tema": "trazabilidad"}


# ── el piso rige para la falla principal del tema, no para las funciones accesorias ──────────────

@pytest.mark.parametrize("urs, peligro", [
    ("asignar material de capacitación al personal", "La confirmación de lectura del material de capacitación queda con fecha equivocada"),
    ("recibir los eventos adversos", "La carta de acuse del reporte de evento adverso sale con el nombre mal escrito"),
    ("emitir una alarma de temperatura", "El historial de alarmas de temperatura se muestra desordenado"),
    ("emitir una alarma de temperatura", "El reconocimiento de la alarma de temperatura queda asentado dos veces"),
    ("registrar la capacitación del personal", "El listado de capacitación del personal omite una columna al exportar"),
    ("registrar el monitoreo microbiológico", "El reporte de gestión del monitoreo microbiológico no se puede imprimir"),
])
def test_una_funcion_accesoria_no_lleva_piso(urs, peligro):
    assert pi.piso_de(_item(["URS-001"], peligro=peligro, grupo="G"), _p(urs)) is None


@pytest.mark.parametrize("urs, peligro, tema", [
    ("asignar material de capacitación al personal", "Sin confirmación de lectura queda no habilitado y opera igual el personal", "capacitacion"),
    ("registrar la capacitación del personal", "El listado muestra como vigente al personal con la capacitación vencida", "capacitacion"),
    ("recibir los eventos adversos", "El acuse sale pero el caso queda fuera de plazo y el evento adverso no se reporta", "farmacovigilancia"),
    ("emitir una alarma de temperatura", "La alarma de temperatura queda inhibida desde el historial", "alarmas"),
    ("emitir una alarma de temperatura", "Desde el reconocimiento de la alarma se desactiva el aviso de temperatura", "alarmas"),
    ("emitir una alarma de temperatura", "La alarma de temperatura no se dispara y el historial queda vacío", "alarmas"),
    ("registrar el monitoreo microbiológico", "El listado omite un recuento microbiológico que supera el límite", "microbiologico"),
    # en la duda (sin termino accesorio) el piso se mantiene
    ("emitir una alarma de temperatura", "La alarma de temperatura llega con un texto confuso", "alarmas"),
])
def test_la_falla_principal_mantiene_el_piso(urs, peligro, tema):
    assert pi.piso_de(_item(["URS-001"], peligro=peligro, grupo="G"), _p(urs)) == {"piso": 4, "tema": tema}


def test_un_urs_con_funcion_accesoria_no_saca_el_piso_de_un_riesgo_principal():
    p = _p("emitir una alarma de temperatura y exportar el historial")
    assert pi.piso_de(_item(["URS-001"], peligro="La excursión pasa inadvertida para el operador"), p)["tema"] == "alarmas"


def test_editar_el_peligro_a_algo_accesorio_no_saca_el_piso():
    p = _p("emitir una alarma de temperatura")
    it = {**_item(["URS-001"], peligro="El historial se muestra desordenado"), "texto_original": "La excursión de temperatura pasa sin alarma"}
    assert pi.piso_de(it, p) == {"piso": 4, "tema": "alarmas"}


# ── sin arrastre por sistema ────────────────────────────────────────────────────────────────────

def test_el_sistema_no_arrastra_piso_a_un_riesgo_que_no_trata_del_tema():
    p = _p("guardar la configuración de la pantalla")
    p["sistema"]["nombre"] = "Sistema de farmacovigilancia y eventos adversos"
    p["sistema"]["descripcion"] = "farmacovigilancia"
    p["hlra"]["funciones"] = [{"ref": "FC-01", "funcion": "Farmacovigilancia", "criticidad": "CRITICO"}]
    it = _item(["URS-001"], peligro="La preferencia de pantalla no se conserva", grupo="Configuración")
    it["campos"]["fc"] = "FC-01"
    assert pi.piso_de(it, p) is None


# ── autoria y constancia ─────────────────────────────────────────────────────

@pytest.mark.parametrize("texto", [
    "No se puede atribuir el asiento de cada muestra a una persona",
    "Una sesión compartida impide atribuir quién liberó el lote",
    "Se impide reconstruir el resultado del ensayo",
    "Los asientos quedan sin usuarios propios en la disposición del lote",
    "No queda constancia del cambio de la especificación",
    "El resultado se sobrescribe con el siguiente",
    "La disposición queda sin identificar al usuario",
    "Nadie sabe quién lo hizo en el registro de calibración",
    "El lote se asienta sin fecha y hora",
    "Se pierde el origen del dato del certificado de análisis",
    "Una cuenta de administrador compartida cambia datos GxP",
    "La desviación menor se corrige y no queda constancia",
])
def test_perder_autoria_o_constancia_de_un_registro_critico_lleva_piso(texto):
    assert pi.piso_desde_textos([texto]) == {"piso": 4, "tema": "trazabilidad"}


@pytest.mark.parametrize("texto", [
    "La matriz de trazabilidad no muestra el resultado de la prueba",
    "La trazabilidad de requisitos no cubre el ensayo del lote",
    "Una sesión compartida del comedor deja ver el menú",
    "Se registra la fecha y hora de cada muestra",
    "El origen del dato de la muestra se muestra en pantalla",
    "No queda constancia del color elegido para el menú",
])
def test_autoria_sin_registro_critico_o_matriz_de_requisitos_no_llevan_piso(texto):
    assert pi.piso_desde_textos([texto]) is None


# ── accesorios ───────────────────────────────────────────────────────────────

def test_una_alarma_reconocida_es_accesoria():
    urs = ["emitir una alarma cuando la humedad del depósito sale de rango"]
    for peligro in ("La alarma reconocida queda sin comentario de cierre", "Una alerta reconocida se archiva sin nota"):
        assert pi.piso_desde_textos(urs + [peligro], [peligro]) is None
    peligro = "No se dispara la alarma y la alarma reconocida anterior la tapa"
    assert pi.piso_desde_textos(urs + [peligro], [peligro]) == {"piso": 4, "tema": "alarmas"}


@pytest.mark.parametrize("texto", [
    "Conservar los legajos de formación del personal durante el plazo fijado",
    "La retención de las constancias de entrenamiento de cada operador dura lo pactado",
])
def test_la_exclusion_de_un_requisito_accesorio_del_tema_no_se_marca(texto):
    assert pi.piso_de_requisito(texto, "G") is None


@pytest.mark.parametrize("texto,tema", [
    ("Impedir que un operador sin entrenamiento firme y conservar el intento", "capacitacion"),
    ("Bloquear la tarea al personal con la formación vencida y conservar el historial", "capacitacion"),
    ("Registrar la formación del personal", "capacitacion"),
    ("Avisar cuando la humedad del depósito salga de rango y guardar el reconocimiento de la alarma", "alarmas"),
    ("Exportar el rastro de auditoría de los lotes", "trazabilidad"),
])
def test_la_exclusion_de_la_funcion_principal_del_tema_se_sigue_marcando(texto, tema):
    assert pi.piso_de_requisito(texto, "G")["tema"] == tema


# ── terminos genericos de la tercera corrida ─────

@pytest.mark.parametrize("texto", [
    "El pedido sale sin la revision de la formula y no se puede saber con cual se armo el lote",
    "La ficha omite el origen del peso, lo que impide saber de que equipo salio el resultado",
    "El cambio de ubicacion del lote no permite rastrear donde estuvo",
    "El historial del equipo omite el patron usado y no se puede demostrar la trazabilidad de la calibracion",
    "El listado de la muestra omite al responsable: no se puede saber quien fue ni reconstruir el paso"])
def test_terminos_de_trazabilidad_nuevos(texto):
    assert pi.piso_desde_textos([texto], [texto]) == {"piso": 4, "tema": "trazabilidad"}, texto


@pytest.mark.parametrize("texto", [
    "No se puede saber el color del rotulo de la sala", "El listado de la muestra tarda en abrirse",
    "El historial del equipo se ve en letra chica"])
def test_los_terminos_nuevos_no_disparan_de_mas(texto):
    assert pi.piso_desde_textos([texto], [texto]) is None, texto


@pytest.mark.parametrize("texto", [
    "Dar aviso cuando la lectura queda fuera de los limites", "La alerta por un valor fuera de limite no llega",
    "El aviso de un valor fuera de los limites se pierde"])
def test_alarma_de_valor_fuera_de_limites(texto):
    assert pi.piso_desde_textos([texto], [texto]) == {"piso": 4, "tema": "alarmas"}, texto


def test_un_control_en_proceso_fuera_de_limites_sin_aviso_no_es_alarma():
    assert pi.piso_desde_textos(["Cargar el control en proceso y marcar el peso fuera de los limites"]) is None


# ── criterios del dueno (2026-12-25) ──


@pytest.mark.parametrize("requisito, peligro", [
    ("registrar los incidentes de cada dispositivo medico en tecnovigilancia", "Un incidente del dispositivo no se registra y no se evalua"),
    ("enviar al organismo el reporte de tecnovigilancia", "El incidente con el producto medico se reporta fuera de plazo"),
    ("cargar las novedades de tecnovigilancia", "Una novedad grave queda sin reportar")])
def test_tecnovigilancia_piso_4_para_su_falla_principal(requisito, peligro):
    p = _p(requisito)
    assert pi.piso_de(_item(["URS-001"], peligro), p) == {"piso": 4, "tema": "tecnovigilancia"}
    assert pi.piso_de_requisito(requisito) == {"piso": 4, "tema": "tecnovigilancia"}


def test_tecnovigilancia_sin_su_falla_principal_no_tiene_piso():
    p = _p("registrar los incidentes de cada dispositivo medico en tecnovigilancia")
    assert pi.piso_de(_item(["URS-001"], "La pantalla de tecnovigilancia tarda en abrir"), p) is None


@pytest.mark.parametrize("peligro", ["Se pierde el historial de habilitaciones de un operador",
                                     "Al renovar se sobrescribe la calificacion anterior del personal y se borra lo que tenia vigente antes"])
def test_perdida_del_historial_de_habilitaciones_piso_4(peligro):
    p = _p("conservar el historial de habilitaciones y calificaciones del personal")
    assert pi.piso_de(_item(["URS-001"], peligro), p) == {"piso": 4, "tema": "habilitaciones"}


def test_historial_de_habilitaciones_sin_perdida_o_de_un_equipo_no_tiene_ese_piso():
    p = _p("consultar el historial de habilitaciones del personal")
    assert pi.piso_de(_item(["URS-001"], "El listado de habilitaciones del operador se ordena mal"), p) is None
    assert pi.piso_desde_textos(["se pierde el historial de calificaciones del equipo"], ["se pierde el historial"]) is None


@pytest.mark.parametrize("texto", ["controlar la aptitud de salud del personal para areas limpias",
                                   "registrar el apto medico y la aptitud medica de cada operador",
                                   "verificar la aptitud para areas limpias del operador"])
def test_la_aptitud_de_salud_no_dispara_el_piso_de_capacitacion(texto):
    assert pi.piso_desde_textos([texto]) is None


def test_la_aptitud_de_salud_no_hereda_el_piso_del_requisito_que_tambien_pide_capacitacion():
    p = _p("verificar la capacitacion del personal y su aptitud de salud antes de la tarea")
    assert pi.piso_de(_item(["URS-001"], "Una persona sin aptitud de salud vigente ingresa al area"), p) is None
    assert pi.piso_de(_item(["URS-001"], "Una persona sin capacitacion vigente ejecuta la tarea"), p)["tema"] == "capacitacion"


def test_la_version_de_las_preguntas_de_una_evaluacion_no_es_registro_critico():
    req = "registrar el resultado de la evaluacion de capacitacion y la version de las preguntas"
    peligro = "No se registra la version de las preguntas de la evaluacion y no se puede reconstruir con cual se rindio el resultado"
    assert (pi.piso_de(_item(["URS-001"], peligro), _p(req)) or {}).get("tema") != "trazabilidad"
    otro = "No se registra quien rindio la evaluacion ni con que version de preguntas, y no se puede reconstruir el resultado"
    assert pi.piso_de(_item(["URS-001"], otro), _p(req))["tema"] == "trazabilidad"
