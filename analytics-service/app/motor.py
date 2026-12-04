"""Motor de analisis como libreria: puerta unica de entrada para el servidor (y para el envoltorio FastAPI).

Python puro: no importa FastAPI, uvicorn ni pydantic; openpyxl (Excel de ejecucion) se importa recien
cuando llega un Excel. Las validaciones del pedido estan hechas a mano.

`responder(metodo, ruta, cuerpo)` devuelve `(estado_http, dict)` con la misma forma de pedido y de respuesta
que tenia el servicio HTTP (`/health`, `/analyze`, `/coherence-pack`). Nunca lanza: una falla del motor se
devuelve como error JSON en castellano y se registra sin datos de los documentos.
"""
import base64
import binascii
import io
import sys
import zipfile
from typing import Any, Optional

from . import coherencia_paquete, tracer
from .documentos import sanear
from .cascade_checker import check_cascade
from .coherence_pack import build_coherence_pack
from .reg_matrix import build_reg_matrix

_SERVICIO = 'smart-validation-analytics'


class PedidoInvalido(ValueError):
    """El pedido no cumple el formato esperado (se responde 422)."""


# Topes de entrada (holgados para documentos reales: el mayor de los ejemplos pesa ~520 KB entre 19 documentos).
MAX_LARGO_CADENA = 1_000_000        # caracteres de un texto suelto de un documento
MAX_NODOS = 1_000_000               # valores (objetos, listas, textos, numeros) en todos los documentos
MAX_PROFUNDIDAD = 50                # niveles de anidamiento de los documentos
MAX_EXCEL_BYTES = 5 * 1024 * 1024   # Excel de ejecucion, ya decodificado
MAX_EXCEL_DESCOMPRIMIDO = 50 * 1024 * 1024
MAX_EXCEL_ENTRADAS = 1000
MAX_EXCEL_RAZON = 200               # descomprimido / comprimido, por entrada con mas de 1 MB


def validar_documentos(documents: Any) -> None:
    """Recorre los documentos (sin recursion) y rechaza textos, anidamiento o cantidad de nodos fuera de tope."""
    pila = [(documents, 1)]
    nodos = 0
    while pila:
        valor, nivel = pila.pop()
        nodos += 1
        if nodos > MAX_NODOS:
            raise PedidoInvalido('Los documentos tienen demasiados elementos para analizarlos.')
        if isinstance(valor, str):
            if len(valor) > MAX_LARGO_CADENA:
                raise PedidoInvalido('Los documentos tienen un texto demasiado largo para analizarlo '
                                     f'(máximo {MAX_LARGO_CADENA:,} caracteres seguidos).'.replace(',', '.'))
        elif isinstance(valor, (dict, list, tuple)):
            if nivel > MAX_PROFUNDIDAD:
                raise PedidoInvalido('Los documentos tienen demasiados niveles de anidamiento para analizarlos.')
            if isinstance(valor, dict):
                for k, v in valor.items():
                    if isinstance(k, str) and len(k) > 1000:
                        raise PedidoInvalido('Los documentos tienen un nombre de campo demasiado largo.')
                    pila.append((v, nivel + 1))
            else:
                pila.extend((v, nivel + 1) for v in valor)


def validar_excel(excel_b64: str) -> bytes:
    """Decodifica y revisa el Excel de ejecucion ANTES de abrirlo: tamaño, que sea un zip, cantidad de entradas,
    tamaño total descomprimido y razon de compresion (bomba de descompresion). Devuelve los bytes."""
    if len(excel_b64) > (MAX_EXCEL_BYTES * 4) // 3 + 16:
        raise PedidoInvalido('El Excel de ejecución es demasiado grande (máximo 5 MB).')
    try:
        raw = base64.b64decode(excel_b64, validate=True)
    except (binascii.Error, ValueError):
        raise PedidoInvalido('El Excel de ejecución no está bien codificado.') from None
    if len(raw) > MAX_EXCEL_BYTES:
        raise PedidoInvalido('El Excel de ejecución es demasiado grande (máximo 5 MB).')
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entradas = z.infolist()
    except (zipfile.BadZipFile, OSError, ValueError, EOFError):
        raise PedidoInvalido('El archivo de ejecución no es un Excel (.xlsx) válido.') from None
    if len(entradas) > MAX_EXCEL_ENTRADAS:
        raise PedidoInvalido('El Excel de ejecución tiene demasiados componentes internos.')
    total = 0
    for e in entradas:
        total += e.file_size
        if e.file_size > 1024 * 1024 and e.file_size > MAX_EXCEL_RAZON * max(e.compress_size, 1):
            raise PedidoInvalido('El Excel de ejecución tiene un nivel de compresión sospechoso y no se abrió.')
    if total > MAX_EXCEL_DESCOMPRIMIDO:
        raise PedidoInvalido('El Excel de ejecución es demasiado grande una vez descomprimido (máximo 50 MB).')
    return raw


def salud() -> dict:
    return {'status': 'ok', 'service': _SERVICIO}


def _campos_comunes(cuerpo: Any) -> tuple:
    if not isinstance(cuerpo, dict):
        raise PedidoInvalido('El pedido tiene que ser un objeto JSON.')
    project_id = cuerpo.get('projectId')
    if not isinstance(project_id, str):
        raise PedidoInvalido('Falta projectId (texto) en el pedido.')
    documents = cuerpo.get('documents')
    if not isinstance(documents, dict):
        raise PedidoInvalido('Falta documents (objeto con los documentos por tipo) en el pedido.')
    if len(project_id) > 1000:
        raise PedidoInvalido('projectId es demasiado largo.')
    validar_documentos(documents)
    return project_id, documents


def analizar(cuerpo: Any) -> dict:
    """Analisis completo del ciclo. Entrada: {projectId, documents, executionExcelB64?}."""
    project_id, documents = _campos_comunes(cuerpo)
    excel = cuerpo.get('executionExcelB64')
    if excel is not None and not isinstance(excel, str):
        raise PedidoInvalido('executionExcelB64 tiene que ser texto (Excel en base64) o faltar.')
    if excel:
        validar_excel(excel)
    result = tracer.analyze(documents, excel)
    cascade = check_cascade(documents)
    reg_mat = build_reg_matrix(documents)
    # Coherencia del paquete: avisos que no bloquean nada; bajan la nota de forma moderada (ver PENALIZACION_NOTA).
    paquete = coherencia_paquete.verificar(documents)
    # Documentos con forma imposible: se saltean (los modulos los ignoran) y se anotan en las notas ya existentes.
    for clave in sanear(documents)[1]:
        paquete['notas'].append(f'Se salteó el documento "{clave}": no tiene forma de documento (se esperaba un objeto).')
    score = result['score']
    if result['status'] != 'NO_DATA' and paquete['penalizacion']:
        score = max(0, score - paquete['penalizacion'])
    resumen = result['summary']
    if paquete['hallazgos']:
        resumen += (' | ' if resumen else '') + f'{len(paquete["hallazgos"])} avisos de coherencia del paquete'
    return {
        'projectId': project_id,
        'status': result['status'],
        'score': score,
        'traceability': result['stats'].model_dump(),
        'matrix': [m.model_dump() for m in result['matrix']],
        'gaps': [g.model_dump() for g in result['gaps']],
        'coherenceIssues': [c.model_dump() for c in result['coherence']],
        'blockingIssues': list(result['blocking']),
        'cascadeIssues': [c.model_dump() for c in cascade],
        'regMatrix': [r.model_dump() for r in reg_mat],
        'executionGaps': [e.model_dump() for e in result['execGaps']],
        'summary': resumen,
        'coherenciaPaquete': paquete,
    }


def paquete_coherencia(cuerpo: Any) -> dict:
    """Context Pack de coherencia. Entrada: {projectId, documents, generatingFor?}."""
    project_id, documents = _campos_comunes(cuerpo)
    generating_for = cuerpo.get('generatingFor', '')
    if generating_for is None:
        generating_for = ''
    if not isinstance(generating_for, str):
        raise PedidoInvalido('generatingFor tiene que ser texto (tipo de documento a generar) o faltar.')
    return build_coherence_pack(documents=documents, project_id=project_id, generating_for=generating_for)


_RUTAS = {
    ('GET', '/health'): lambda cuerpo: salud(),
    ('POST', '/analyze'): analizar,
    ('POST', '/coherence-pack'): paquete_coherencia,
}
_METODOS_POR_RUTA: dict = {}
for (_m, _r) in _RUTAS:
    _METODOS_POR_RUTA.setdefault(_r, []).append(_m)


def responder(metodo: str, ruta: str, cuerpo: Optional[Any]) -> tuple:
    """(estado, dict) para una llamada al motor. No lanza nunca."""
    metodo = (metodo or '').upper()
    ruta = (ruta or '/').split('?', 1)[0].rstrip('/') or '/'
    funcion = _RUTAS.get((metodo, ruta))
    if funcion is None:
        if ruta in _METODOS_POR_RUTA:
            return 405, {'ok': False, 'error': 'Método no permitido para esta ruta del motor de análisis.'}
        return 404, {'ok': False, 'error': 'Ruta del motor de análisis inexistente.'}
    try:
        return 200, funcion(cuerpo)
    except PedidoInvalido as e:
        return 422, {'ok': False, 'error': str(e)}
    except Exception as e:  # noqa: BLE001 - el motor nunca debe tirar abajo a quien lo llama
        # Solo el nombre de la excepcion: el texto puede traer fragmentos de los documentos.
        try:
            sys.stderr.write(f'[motor] {metodo} {ruta} fallo: {type(e).__name__}\n')
        except Exception:  # noqa: BLE001
            pass
        return 500, {'ok': False,
                     'error': 'El motor de análisis no pudo procesar los documentos. '
                              'Revisá que no tengan formatos raros y volvé a intentar.'}
