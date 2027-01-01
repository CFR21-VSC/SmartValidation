"""Configuración de los agentes: modelos permitidos, precios y topes."""
import os

MODELOS = {  # USD por millón de tokens (entrada, salida). Verificar precios antes de producción.
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}
# Multiplicadores sobre el precio de entrada (caché de 5 minutos).
# Precios de caché: verificado contra la lista oficial el 2026-12-14 (lectura ×0,05 en Sonnet 5.5 y Opus 5.5).
CACHE_ESCRITURA_X = 1.25
CACHE_LECTURA_X = 0.10   # por defecto
CACHE_LECTURA_X_POR_MODELO = {"claude-sonnet-5-5": 0.05, "claude-opus-5-5": 0.05}
MODELO_POR_AGENTE = {"clasificador_gamp": "claude-sonnet-5-5", "lector_descripcion": "claude-sonnet-5-5",
                     "lector_levantamiento": "claude-sonnet-5-5",
                     "lector_depuracion": "claude-sonnet-5-5", "mapeador": "claude-sonnet-5-5",
                     "redactor_urs": "claude-sonnet-5-5", "redactor_hlra": "claude-sonnet-5-5",
                     "redactor_vp": "claude-sonnet-5-5",
                     "redactor_frs": "claude-sonnet-5-5", "redactor_ra": "claude-sonnet-5-5", "redactor_ra_residual": "claude-sonnet-5-5",
                     "redactor_ra_consolidar": "claude-sonnet-5-5", "redactor_ra_coherencia": "claude-sonnet-5-5",
                     "verificador": "claude-sonnet-5-5"}
ESFUERZO_POR_AGENTE = {"clasificador_gamp": "low", "lector_descripcion": "low", "lector_levantamiento": "medium",
                       "lector_depuracion": "medium", "mapeador": "low", "redactor_urs": "medium", "redactor_hlra": "medium",
                       "redactor_vp": "medium",
                       "redactor_frs": "medium", "redactor_ra": "medium", "redactor_ra_residual": "low",
                       "redactor_ra_consolidar": "medium", "redactor_ra_coherencia": "medium",
                       "verificador": "low"}
MAX_TOKENS_SALIDA = {"clasificador_gamp": 6000, "lector_descripcion": 8000, "lector_levantamiento": 16000, "lector_depuracion": 16000,
                     "mapeador": 5000, "redactor_urs": 16000, "redactor_hlra": 12000, "redactor_vp": 8000, "redactor_frs": 16000, "redactor_ra": 16000,
                     "redactor_ra_residual": 4000, "redactor_ra_consolidar": 8000, "redactor_ra_coherencia": 8000,
                     "verificador": 6000}
ESPERA_S_POR_AGENTE = {"clasificador_gamp": 120, "lector_descripcion": 240, "lector_levantamiento": 300, "lector_depuracion": 300,
                       "mapeador": 120, "redactor_urs": 300, "redactor_hlra": 300, "redactor_vp": 300, "redactor_frs": 300, "redactor_ra": 300,
                       "redactor_ra_residual": 180, "redactor_ra_consolidar": 300, "redactor_ra_coherencia": 300,
                       "verificador": 120}   # segundos de espera por llamada
# Reserva del tope de gasto del lector: el estimado es para mostrar; el techo (conservador) es lo que se reserva.
# Techo 2,0 (antes 2,5): la primera medición real dio entre 2,0 y 2,9 caracteres por token (con ~55.000 caracteres,
# 25.511 tokens de entrada contando la caché; con 2,5 el techo daba ~25.000, o sea no era un peor caso).
CAR_POR_TOKEN_ESTIMADO, CAR_POR_TOKEN_TECHO = 3.5, 2.0
TOKENS_SISTEMA_ESTIMADO, TOKENS_SISTEMA_TECHO = 1500, 3000
# Supuestos propios de un agente para el estimado (el techo no cambia). El HLRA es una sola llamada con todo el manual y un sistema largo:
# la corrida real de 2026-12-21 dio 132.283 caracteres de mensaje por 58.916 tokens (2,25 por token) y 4.983 de sistema; salida 5.167.
CAR_POR_TOKEN_ESTIMADO_POR_AGENTE = {"redactor_hlra": 2.25}
TOKENS_SISTEMA_ESTIMADO_POR_AGENTE = {"redactor_hlra": 5000, "verificador": 1200}
TOKENS_SALIDA_TIPICOS = {"lector_descripcion": 4000, "lector_levantamiento": 4000,   # por bloque
                         "lector_depuracion": 5000, "mapeador": 1500, "redactor_urs": 6000, "redactor_hlra": 5200, "redactor_vp": 2500, "redactor_frs": 6000, "redactor_ra": 6000,
                         "redactor_ra_residual": 1200, "redactor_ra_consolidar": 2000, "redactor_ra_coherencia": 3000, "verificador": 1500}   # verificador: por lote de hasta 15 items
# Segunda lectura de los residuales del RA: filas por llamada, y los supuestos del estimado (filas que bajan por tanda y largo de un lote).
RA_RESIDUAL_LOTE = 8
RA_RESIDUAL_FILAS_POR_TANDA, RA_RESIDUAL_CARACTERES = 4, 16000
# Consolidacion del RA: largo maximo del mensaje de una llamada (si no entra, se parte por requisitos relacionados) y lo que supone el estimado.
RA_CONSOLIDAR_MAX_CAR = 80000
RA_CONSOLIDAR_CARACTERES = 40000
RA_REHACER_TANDAS, RA_REHACER_LOTES = 2, 1      # lugar en el maximo confirmado para lo que la consolidacion manda rehacer
# Coherencia del RA (ultima lectura): filas por llamada, y los supuestos del estimado (filas por tanda y largo de un lote).
RA_COHERENCIA_LOTE = 8
RA_COHERENCIA_FILAS_POR_TANDA, RA_COHERENCIA_CARACTERES = 4, 24000
# Levantamiento: caracteres de texto por bloque (una llamada); una página más larga va sola.
LEVANTAMIENTO_BLOQUE_CAR = 12000
# Depuración: largo máximo (caracteres) del mensaje con la lista de ítems; más que eso se rechaza sin gastar (no se parte).
DEPURACION_MAX_CAR = 150000
# El lector no inicia un segundo intento si ya pasaron tantos segundos (la reserva vence a los 900 s).
LECTOR_PLAZO_REINTENTO_S = 300
DESCRIPCION_MIN, DESCRIPCION_MAX = 200, 8000   # caracteres
# Documentos que puede redactar un redactor (lista cerrada: la usan el interruptor, las rutas y el registro de perfiles).
# El orden es el orden real de trabajo y el unico lugar donde se define: el selector de la pantalla respeta el que devuelve el servidor.
TIPOS_REDACTOR = ("HLRA", "VP", "URS", "FRS", "DS", "RA", "IRA")
# Redactores que arrancan apagados tambien fuera de produccion: solo se prenden nombrandolos en REDACTORES_HABILITADOS.
REDACTORES_APAGADOS_SIN_LISTA = ("VP", "IRA")
FUNDAMENTO_MAX, CITA_MAX = 300, 200
CITA_MIN, CITA_MIN_PALABRAS = 15, 3             # una cita con menos que esto no sostiene una respuesta
MAX_CAMPOS_FALLIDOS = 60


def habilitados(es_produccion: bool) -> bool:
    """Interruptor AGENTES_HABILITADOS. Sin la variable: encendido fuera de producción, apagado en producción.
    Un valor que no se reconoce apaga (falla cerrada)."""
    valor = os.environ.get("AGENTES_HABILITADOS", "").strip().lower()
    if not valor:
        return not es_produccion
    return valor in ("1", "true", "yes", "si", "on")


def lector_habilitado(es_produccion: bool) -> bool:
    """Interruptor LECTOR_HABILITADO (misma regla que habilitados()): sin valor, encendido fuera de producción y
    apagado en producción; un valor que no se reconoce apaga."""
    valor = os.environ.get("LECTOR_HABILITADO", "").strip().lower()
    if not valor:
        return not es_produccion
    return valor in ("1", "true", "yes", "si", "on")


def mapeador_habilitado(es_produccion: bool) -> bool:
    """Interruptor MAPEADOR_HABILITADO (misma regla que lector_habilitado): sin valor, encendido fuera de producción y
    apagado en producción; un valor que no se reconoce apaga."""
    valor = os.environ.get("MAPEADOR_HABILITADO", "").strip().lower()
    if not valor:
        return not es_produccion
    return valor in ("1", "true", "yes", "si", "on")


def mapeador_procesos_habilitado(es_produccion: bool) -> bool:
    """Interruptor MAPEADOR_PROCESOS_HABILITADO (varios procesos por proyecto; misma regla que mapeador_habilitado): sin valor,
    encendido fuera de producción y apagado en producción; un valor que no se reconoce apaga."""
    valor = os.environ.get("MAPEADOR_PROCESOS_HABILITADO", "").strip().lower()
    if not valor:
        return not es_produccion
    return valor in ("1", "true", "yes", "si", "on")


def mapeador_edicion_avanzada_habilitada(es_produccion: bool) -> bool:
    """Interruptor MAPEADOR_EDICION_AVANZADA_HABILITADA: editar un mapa cerrado (lo reabre solo), mover pasos y quitar tramos.
    Misma regla que mapeador_habilitado: sin valor, encendido fuera de produccion y apagado en produccion."""
    valor = os.environ.get("MAPEADOR_EDICION_AVANZADA_HABILITADA", "").strip().lower()
    if not valor:
        return not es_produccion
    return valor in ("1", "true", "yes", "si", "on")


PROCESOS_MAX_DEFECTO, PROCESOS_MAX_RANGO = 60, (1, 200)
AREAS_MAX = 20


def mapeador_procesos_max() -> int:
    """Tope técnico de procesos activos por proyecto (MAPEADOR_PROCESOS_MAX, 1 a 200). Un valor que no es un entero decimal
    simple o está fuera de rango vuelve al valor por defecto (60)."""
    valor = os.environ.get("MAPEADOR_PROCESOS_MAX", "").strip()
    if not (valor.isascii() and valor.isdigit()):
        return PROCESOS_MAX_DEFECTO
    n = int(valor)
    return n if PROCESOS_MAX_RANGO[0] <= n <= PROCESOS_MAX_RANGO[1] else PROCESOS_MAX_DEFECTO


def lector_levantar_habilitado(es_produccion: bool) -> bool:
    """Interruptor LECTOR_LEVANTAR_HABILITADO (misma regla que lector_habilitado()). Solo cuenta si ademas esta encendido
    LECTOR_HABILITADO: quien llama exige los dos."""
    valor = os.environ.get("LECTOR_LEVANTAR_HABILITADO", "").strip().lower()
    if not valor:
        return not es_produccion
    return valor in ("1", "true", "yes", "si", "on")


def redactor_urs_habilitado(es_produccion: bool) -> bool:
    """Interruptor REDACTOR_URS_HABILITADO (misma regla que lector_habilitado()): sin valor, encendido fuera de producción
    y apagado en producción; un valor que no se reconoce apaga."""
    valor = os.environ.get("REDACTOR_URS_HABILITADO", "").strip().lower()
    if not valor:
        return not es_produccion
    return valor in ("1", "true", "yes", "si", "on")


def redactor_habilitado(es_produccion: bool, tipo: str) -> bool:
    """Interruptor por documento. REDACTORES_HABILITADOS (lista separada por comas, sin distinguir mayusculas; NINGUNO apaga todo)
    manda. Un nombre que no esta en TIPOS_REDACTOR apaga todo (falla cerrada). Sin lista: URS sigue a REDACTOR_URS_HABILITADO y los
    demas quedan encendidos fuera de produccion y apagados en produccion."""
    if tipo not in TIPOS_REDACTOR:
        return False
    valor = os.environ.get("REDACTORES_HABILITADOS", "").strip()
    if not valor:
        if tipo in REDACTORES_APAGADOS_SIN_LISTA:
            return False
        return redactor_urs_habilitado(es_produccion) if tipo == "URS" else not es_produccion
    nombres = [x.strip().upper() for x in valor.split(",")]
    if nombres == ["NINGUNO"]:
        return False
    if any(n not in TIPOS_REDACTOR for n in nombres):
        return False
    return tipo in nombres


# Segunda lectura por item (verificador_items). Los nombres validos del interruptor por agente: el lector (Reedi) y los redactores.
AGENTES_VERIFICABLES = ("lector", "HLRA", "URS", "FRS")


def verificador_habilitado(es_produccion: bool) -> bool:
    """Interruptor VERIFICADOR_HABILITADO (misma regla que lector_habilitado): sin valor, encendido fuera de produccion y
    apagado en produccion; un valor que no se reconoce apaga. Por si solo no elige agente: ver verificador_agente_habilitado."""
    valor = os.environ.get("VERIFICADOR_HABILITADO", "").strip().lower()
    if not valor:
        return not es_produccion
    return valor in ("1", "true", "yes", "si", "on")


def verificador_agente_habilitado(es_produccion: bool, agente: str) -> bool:
    """La segunda lectura corre para `agente` solo si VERIFICADOR_HABILITADO esta encendido Y el agente esta permitido.
    VERIFICADOR_AGENTES (lista separada por comas, sin distinguir mayusculas; NINGUNO apaga todo): un nombre que no esta en
    AGENTES_VERIFICABLES apaga todo (falla cerrada). Sin lista: todos los agentes verificables siguen al interruptor general."""
    if agente not in AGENTES_VERIFICABLES or not verificador_habilitado(es_produccion):
        return False
    valor = os.environ.get("VERIFICADOR_AGENTES", "").strip()
    if not valor:
        return True
    nombres = [x.strip().upper() for x in valor.split(",")]
    if nombres == ["NINGUNO"]:
        return False
    validos = {a.upper() for a in AGENTES_VERIFICABLES}
    if any(n not in validos for n in nombres):
        return False
    return agente.upper() in nombres


def modelo_de(agente: str) -> str:
    """El modelo de la tabla; la variable AGENTE_<AGENTE>_MODELO lo cambia solo si el valor está permitido."""
    cambio = os.environ.get(f"AGENTE_{agente.upper()}_MODELO", "").strip()
    if cambio in MODELOS:
        return cambio
    return MODELO_POR_AGENTE[agente]


def costo_usd(modelo: str, tokens_entrada: int, tokens_salida: int,
              tokens_cache_escritura: int = 0, tokens_cache_lectura: int = 0) -> float:
    precio_entrada, precio_salida = MODELOS[modelo]
    total = (tokens_entrada * precio_entrada + tokens_salida * precio_salida
             + tokens_cache_escritura * precio_entrada * CACHE_ESCRITURA_X
             + tokens_cache_lectura * precio_entrada * CACHE_LECTURA_X_POR_MODELO.get(modelo, CACHE_LECTURA_X))
    return round(total / 1_000_000, 6)
