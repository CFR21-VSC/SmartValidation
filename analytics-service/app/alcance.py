"""Requisitos «fuera del alcance de esta version» (declaracion explicita en el URS).

En una validacion real puede declararse que un requisito no se verifica en esta version: conserva su id (no se
renumera ni se reutiliza), figura en un apartado propio del URS y NO cuenta para la cobertura.

Representacion (minima y explicita): una seccion `tipo: "tabla"` del URS con `"alcanceRequisitos": "fuera-del-alcance"`.
Toda fila de esa tabla con un id de requisito (URS-NNN / URS-NF-NNN) queda excluida. Nada mas excluye:
  - texto «fuera del alcance» en una descripcion, un titulo o una celda de la MTR no excluye;
  - la marca en un documento que no es el URS no cuenta;
  - un id que ademas figura en una tabla de requisitos EN alcance no se excluye (es un id duplicado: el motor de
    coherencia ya lo informa; ante la duda el requisito cuenta en la cobertura).
En la MTR la fila lo declara con `"alcance": "fuera-del-alcance"` (solo sirve para contrastar con el URS).
"""
import re
from typing import Any

from . import identificadores as ident
from .lector import leer

MARCA = 'fuera-del-alcance'
CAMPO_SECCION = 'alcanceRequisitos'
CAMPO_FILA_MTR = 'alcance'

_RE_DIFERIDO = re.compile(r'diferid', re.I)
_RE_TEXTO_FUERA = re.compile(r'fuera\s{1,3}del\s{1,3}alcance', re.I)


def es_marca(valor: Any) -> bool:
    return isinstance(valor, str) and valor.strip().lower() == MARCA


def _marcadas(doc: dict) -> set:
    return {i for i, s in enumerate(doc.get('secciones') or [])
            if isinstance(s, dict) and s.get('tipo') == 'tabla' and es_marca(s.get(CAMPO_SECCION))}


def excluidos_de_documentos(urs_docs: list) -> dict:
    """{id canonico: {'seccion': titulo}} de los requisitos que el URS (o los URS, urs / urs-2...) declara fuera del
    alcance. Un id que figura ademas en una tabla de requisitos en alcance no se excluye."""
    fuera: dict = {}
    en_alcance: set = set()
    for d in urs_docs:
        if not isinstance(d, dict) or not isinstance(d.get('secciones'), list):
            continue
        marcadas = _marcadas(d)
        if not marcadas:
            for r in leer(d, 'urs').registros('requisitos'):
                if r.canonico:
                    en_alcance.add(r.canonico)
            continue
        for r in leer(d, 'urs').registros('requisitos'):
            cid = r.canonico if r.id is not None and r.id.familia in ident.FAMILIAS_URS else None
            if not cid:
                continue
            if r.seccion in marcadas:
                fuera.setdefault(cid, {'seccion': str(d['secciones'][r.seccion].get('titulo') or '')[:120]})
            else:
                en_alcance.add(cid)
    return {k: v for k, v in fuera.items() if k not in en_alcance}


def excluidos_de_urs(urs_doc: Any) -> dict:
    return excluidos_de_documentos([urs_doc])


def fila_mtr_declara(fila_mtr: dict) -> str:
    """Como muestra la MTR a un requisito: 'explicito' (campo `alcance`), 'texto' (dice «fuera del alcance» en el estado o la
    fecha, sin campo), 'diferido' (lo marca diferido) o '' (en alcance / pendiente)."""
    if es_marca(fila_mtr.get('alcance')):
        return 'explicito'
    estado = f"{fila_mtr.get('estado', '')} {fila_mtr.get('fechaEjecucion', '')}"
    if _RE_TEXTO_FUERA.search(estado):
        return 'texto'
    if _RE_DIFERIDO.search(estado):
        return 'diferido'
    return ''


def riesgos_fuera_de_alcance(ra_risks: dict, fuera_alcance) -> list:
    """Ids de los riesgos cuyos requisitos estan TODOS fuera del alcance (y declaran al menos uno): no son hueco ni cuentan como
    mitigados, se informan aparte. Un riesgo ligado a algun requisito en alcance, o sin requisitos declarados, sigue contando."""
    fuera = set(fuera_alcance or ())
    return sorted(rid for rid, r in (ra_risks or {}).items()
                  if r.get('ursIds') and all(u in fuera for u in r['ursIds']))


def _sin_tildes(s: str) -> str:
    for a, b in (('Á', 'A'), ('É', 'E'), ('Í', 'I'), ('Ó', 'O'), ('Ú', 'U')):
        s = s.replace(a, b)
    return s


def normalizar_resultado(valor: Any) -> str:
    """Resultado de un caso (o de una fila de la MTR) en el vocabulario de los generadores: 'PASS', 'OBS', 'FAIL', 'NA' o ''
    (sin resultado / no reconocido). Sin distinguir mayusculas ni tildes: PASS / PASA / PASS con observaciones / OBS /
    FAIL / NO PASA / NA / N/A / No aplica (tambien con un texto detras: «NO APLICA — fuera del alcance»)."""
    s = ' '.join(str(valor if valor is not None else '')[:100].split()).upper()
    s = _sin_tildes(s)
    if s in ('PASS', 'PASA', 'OK', 'CUMPLE', 'APROBADO'):
        return 'PASS'
    if s.startswith(('PASS CON', 'PASA CON', 'PASS C/', 'PASA C/')) or s in ('OBS', 'OBSERVACION', 'OBSERVACIONES'):
        return 'OBS'
    if s in ('FAIL', 'NO PASA', 'FALLA', 'NO CUMPLE') or s.startswith(('FAIL ', 'NO PASA ')):
        return 'FAIL'
    if s in ('NA', 'N/A') or s.startswith(('NO APLICA', 'N/A ', 'NA ')):
        return 'NA'
    return ''
