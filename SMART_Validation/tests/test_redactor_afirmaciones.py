"""Comprobaciones deterministas de lo que afirman los redactores (modulo puro, datos inventados)."""
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import redactor_afirmaciones as af  # noqa: E402


@pytest.mark.parametrize("texto", [
    "El sistema es viable de validar con un enfoque proporcional al riesgo.",
    "Se concluye que las funciones críticas están descriptas y son verificables.",
    "La viabilidad depende de definir el respaldo.", "Se recomienda validar el sistema.", "El sistema resulta apto para su uso previsto.",
    "Es posible validar el sistema con el proveedor.", "Conviene priorizar el control de acceso."])
def test_juicios_de_viabilidad_aptitud_o_recomendacion_se_detectan(texto):
    assert af.tiene_juicio(texto)


@pytest.mark.parametrize("texto", [
    "El sistema registra cada muestra recibida y conserva el respaldo semanal.",
    "Las funciones críticas se describen con su impacto y su control.", "El manual describe tres roles y un respaldo manual los viernes."])
def test_un_resumen_de_lo_relevado_no_es_un_juicio(texto):
    assert not af.tiene_juicio(texto)


# ── 2.2: terminos que el item agrega y la fuente no trae ─────────────────────────────────────────────────────────
BASE = "La importación de resultados se hace en bloques con normalización. El acceso usa sesión y contraseña. Se guardan hasta 8 caracteres."


@pytest.mark.parametrize("texto,esperado", [
    ("Importar los resultados en formato (CSV) por bloques", ["sigla"]),
    ("Importar los resultados en formato (zip) por bloques", ["entre_marcas"]),
    ("Normalizar con la escala VSMOW-SLAP en bloques", ["sigla"]),
    ("Mostrar el portal QR asociado a cada informe", ["sigla"]),
    ("Guardar hasta 12 caracteres por campo", ["numero"]),
    ("Permitir el efecto «memoria» en la importación", ["entre_marcas"]),
])
def test_terminos_ajenos_a_la_fuente_se_detectan_por_clase(texto, esperado):
    assert sorted(af.terminos_sin_fuente(texto, BASE)) == sorted(esperado)


@pytest.mark.parametrize("texto", [
    "Importar los resultados en bloques con normalización", "Pedir sesión y contraseña (sesión) al acceder", "Guardar hasta ocho caracteres por campo",
    "Guardar hasta 8 caracteres por campo", "Cumplir el URS y el FRS del GAMP 4 según la ANMAT", "Registrar el paso P3 y el PR2 sin ids URS-001 ni FC-01",
    "Importar el paso del SISTEMA de muestras"])
def test_lo_que_figura_en_la_fuente_o_es_del_propio_documento_no_es_hallazgo(texto):
    assert af.terminos_sin_fuente(texto, BASE, extra_permitidos=("Sistema",)) == []


def test_la_comparacion_no_distingue_mayusculas_ni_acentos_y_no_devuelve_texto():
    assert af.terminos_sin_fuente("Usar la SESIÓN con CONTRASEÑA", BASE) == []
    assert set(af.terminos_sin_fuente("Usar (ZZZ) y XYZ y 99 cosas", BASE)) <= {"sigla", "numero", "entre_marcas"}


def test_hallazgos_de_terminos_por_item_con_el_id_del_documento_y_sin_texto():
    ctx = {"paquete": {}, "ids": {"i1": "URS-007"}, "items": [
        {"id": "i1", "clase": "funcional", "orden": 1, "texto": "Importar en formato CSV", "estado": "aceptado"},
        {"id": "i2", "clase": "funcional", "orden": 2, "texto": "Importar en bloques", "estado": "aceptado"},
        {"id": "i3", "clase": "funcional", "orden": 3, "texto": "Importar en formato XML", "estado": "descartado"}]}
    assert af.hallazgos_de_terminos(ctx, lambda it, p: BASE, campos_texto=frozenset()) == [("termino_sin_fuente", "URS-007")]


def test_las_instrucciones_de_los_tres_redactores_traen_la_regla_de_terminos_con_fuente():
    from agentes import redactor_frs_modelo, redactor_hlra_modelo, redactor_urs_modelo
    for m in (redactor_urs_modelo, redactor_frs_modelo, redactor_hlra_modelo):
        t = m.texto_sistema()
        assert "tiene que estar en la fuente que citás" in t and "siglas, palabras en mayúsculas, números con unidad" in t


# ── 2.4: «no debe» no es un control del sistema ──────────────────────────────────────────────────────────────────
def test_un_control_del_sistema_que_la_fuente_no_dice_es_hallazgo():
    fuente = "El analista no debe modificar los resultados una vez firmados."
    assert af.control_sin_fuente("Impedir que el analista modifique los resultados firmados", fuente)
    assert af.control_sin_fuente("Bloquear la edición de resultados firmados", fuente)
    assert af.control_sin_fuente("Restringir la modificación de resultados a los supervisores", fuente)
    assert not af.control_sin_fuente("Registrar la firma de los resultados", fuente)
    assert not af.control_sin_fuente("Impedir la modificación de resultados firmados", "El sistema impide modificar resultados firmados.")
    assert not af.control_sin_fuente("Bloquear la cuenta tras 5 intentos", "La cuenta se bloquea tras 5 intentos fallidos.")


def test_hallazgos_de_controles_por_item_con_su_id_y_sin_texto():
    ctx = {"paquete": {}, "ids": {"a": "URS-011"}, "items": [{"id": "a", "texto": "Impedir la edición de resultados firmados", "estado": "aceptado"},
                                                               {"id": "b", "texto": "Registrar la firma", "estado": "aceptado"}]}
    assert af.hallazgos_de_controles(ctx, lambda it, p: "El analista no debe editar resultados.") == [("control_sin_fuente", "URS-011")]


def test_las_instrucciones_de_los_tres_redactores_separan_la_regla_para_la_persona_del_control_del_sistema():
    from agentes import redactor_frs_modelo, redactor_hlra_modelo, redactor_urs_modelo
    for m in (redactor_urs_modelo, redactor_frs_modelo, redactor_hlra_modelo):
        assert "«no debe»" in m.texto_sistema() and "lo impide, lo bloquea o lo restringe" in m.texto_sistema()


def test_las_instrucciones_tratan_una_contradiccion_entre_fuentes_como_punto_abierto():
    from agentes import redactor_frs_modelo, redactor_hlra_modelo, redactor_urs_modelo
    for m in (redactor_urs_modelo, redactor_frs_modelo, redactor_hlra_modelo):
        t = m.texto_sistema()
        assert "se contradicen en un hecho" in t and ("punto abierto que resuelve la persona" in t or "Los puntos abiertos los declara el URS" in t)
    assert "brecha con contradiccion true" in redactor_hlra_modelo.texto_sistema()


@pytest.mark.parametrize("fuente", [
    "No se puede editar un resultado una vez firmado.", "El sistema no permite editar resultados firmados.", "No es posible editar un resultado firmado.",
    "Solo el supervisor puede editar un resultado firmado.", "Los resultados firmados quedan inaccesibles para su edición."])
def test_una_fuente_que_niega_la_posibilidad_habilita_el_control_del_sistema(fuente):
    assert not af.control_sin_fuente("Impedir la edición de resultados firmados", fuente)


@pytest.mark.parametrize("fuente", ["El analista no debe editar resultados firmados.", "Los resultados firmados se registran con fecha.",
                                    "El supervisor revisa y puede comentar los resultados."])
def test_sin_negacion_de_posibilidad_el_control_sigue_siendo_hallazgo(fuente):
    assert af.control_sin_fuente("Impedir la edición de resultados firmados", fuente)


def test_bloques_como_sustantivo_no_es_un_control():
    assert not af.control_sin_fuente("Importar los resultados en bloques de diez muestras", "Los resultados se importan por lotes.")
    assert af.control_sin_fuente("Bloquear la edición de resultados", "Los resultados se importan en bloques.")


# ── carencia sin marcar: el requisito pide lo contrario de una ausencia que la fuente documenta ──────────────────────────────────
@pytest.mark.parametrize("texto,fuente", [
    ("Conservar la versión anterior de un resultado corregido", "El resultado se corrige sin conservar la versión anterior."),
    ("Conservar la versión anterior de cada resultado", "Al corregir un resultado no se conserva la versión anterior."),
    ("Cifrar en reposo la base de datos del sistema", "La base de datos funciona sin cifrado en reposo."),
    ("Registrar la dirección de origen real de cada acceso", "El sistema no tiene registro de la dirección de origen real."),
    ("Realizar copias de respaldo automáticas de los datos", "El proveedor carece de copias de respaldo automáticas.")])
def test_el_requisito_que_pide_lo_contrario_de_una_ausencia_documentada_es_hallazgo(texto, fuente):
    assert af.carencia_sin_marcar(texto, fuente)


@pytest.mark.parametrize("texto,fuente", [
    ("Registrar errores de importación", "Importa los archivos sin errores."),                       # un solo concepto en común
    ("Conservar la versión anterior de un resultado", "Cada resultado guarda la versión anterior con su fecha."),   # la fuente no niega
    ("No conservar la versión anterior de un resultado", "Se corrige sin conservar la versión anterior."),          # el requisito tambien niega
    ("Impedir la corrección de la versión anterior", "Se corrige sin conservar la versión anterior."),              # restringe, no pide lo contrario
    ("Exportar los resultados en una planilla", "El sistema funciona sin conexión a internet.")])
def test_sin_ausencia_documentada_sobre_lo_mismo_no_es_hallazgo(texto, fuente):
    assert not af.carencia_sin_marcar(texto, fuente)


# ── punto abierto sin tema comun: las dos fuentes tienen que hablar de lo mismo ───────────────────────────────────
@pytest.mark.parametrize("texto,bases,esperado", [
    ("Las fuentes difieren sobre la frecuencia del respaldo del sistema", ["El respaldo se hace cada noche.", "El respaldo se hace cada semana."], False),
    ("Las fuentes difieren sobre la frecuencia del respaldo del sistema", ["El respaldo se hace cada noche.", "La contraseña vence cada 90 días."], True),
    ("Las fuentes difieren sobre el cifrado de las comunicaciones", ["La base usa cifrado en reposo.", "No hay cifrado en reposo."], False),
    ("Las fuentes difieren sobre la ubicación del servidor central", ["Los usuarios reciben avisos.", "Los avisos se envían por correo."], True),
])
def test_punto_sin_tema_comun(texto, bases, esperado):
    assert af.punto_sin_tema_comun(texto, bases) is esperado


# ── una lista de roles no es «permisos diferenciados» ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("texto,fuente,esperado", [
    ("El sistema debe asignar permisos diferenciados a cada rol de usuario", "Roles de usuario: encargado, operario y auditor.", True),
    ("Restringir el acceso por rol a las funciones del sistema", "Roles de usuario: encargado, operario y auditor.", True),
    ("El sistema debe contar con acceso diferenciado para encargado y operario", "Roles: encargado y operario.", True),
    ("Los perfiles segregados por rol para operario y encargado", "Roles: encargado y operario.", True),
    ("El sistema debe contar con los roles encargado y operario", "Roles: encargado y operario.", False),
    ("El sistema debe asignar permisos diferenciados a cada rol de usuario", "Cada rol tiene permisos diferenciados según su función.", False),
    ("Registrar el acceso de cada usuario al sistema", "Roles: encargado y operario.", False),
])
def test_control_sin_fuente_en_permisos_diferenciados_por_rol(texto, fuente, esperado):
    assert af.control_sin_fuente(texto, fuente) is esperado


# ── el mismo par de fuentes es el mismo punto abierto ───────────────────────────────────────────────────────────────
def test_deduplicar_puntos_por_el_conjunto_de_origenes_conserva_el_primero():
    a = {"texto": "Las fuentes difieren sobre la frecuencia del respaldo", "origenes": [{"tipo": "manual", "ref": "d1:a"}, {"tipo": "manual", "ref": "d2:b"}]}
    b = {"texto": "Las fuentes difieren sobre cada cuanto se hace el respaldo", "origenes": [{"tipo": "manual", "ref": "d2:b"}, {"tipo": "manual", "ref": "d1:a"}]}
    c = {"texto": "Las fuentes difieren sobre otra cosa distinta del sistema", "origenes": [{"tipo": "manual", "ref": "d1:a"}, {"tipo": "manual", "ref": "d3:c"}]}
    assert af.deduplicar_puntos([a, b, c, dict(a)]) == [a, c]
    assert af.deduplicar_puntos([]) == []
