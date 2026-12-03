"""Motor de analisis como libreria: puerta unica de entrada para el servidor (y para el envoltorio FastAPI).

Python puro: no importa FastAPI, uvicorn ni pydantic; openpyxl (Excel de ejecucion) se importa recien
cuando llega un Excel. Las validaciones del pedido estan hechas a mano.

`responder(metodo, ruta, cuerpo)` devuelve `(estado_http, dict)` con la misma forma de pedido y de respuesta
que tenia el servicio HTTP (`/health`, `/analyze`, `/coherence-pack`). Nunca lanza: una falla del motor se
devuelve como error JSON en castellano y se registra sin datos de los documentos.
"""
import sys
from typing import Any, Optional

from . import tracer
from .cascade_checker import check_cascade
from .coherence_pack import build_coherence_pack
from .reg_matrix import build_reg_matrix

_SERVICIO = 'smart-validation-analytics'


class PedidoInvalido(ValueError):
    """El pedido no cumple el formato esperado (se responde 422)."""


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
    return project_id, documents


def analizar(cuerpo: Any) -> dict:
    """Analisis completo del ciclo. Entrada: {projectId, documents, executionExcelB64?}."""
    project_id, documents = _campos_comunes(cuerpo)
    excel = cuerpo.get('executionExcelB64')
    if excel is not None and not isinstance(excel, str):
        raise PedidoInvalido('executionExcelB64 tiene que ser texto (Excel en base64) o faltar.')
    result = tracer.analyze(documents, excel)
    cascade = check_cascade(documents)
    reg_mat = build_reg_matrix(documents)
    return {
        'projectId': project_id,
        'status': result['status'],
        'score': result['score'],
        'traceability': result['stats'].model_dump(),
        'matrix': [m.model_dump() for m in result['matrix']],
        'gaps': [g.model_dump() for g in result['gaps']],
        'coherenceIssues': [c.model_dump() for c in result['coherence']],
        'blockingIssues': list(result['blocking']),
        'cascadeIssues': [c.model_dump() for c in cascade],
        'regMatrix': [r.model_dump() for r in reg_mat],
        'executionGaps': [e.model_dump() for e in result['execGaps']],
        'summary': result['summary'],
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
