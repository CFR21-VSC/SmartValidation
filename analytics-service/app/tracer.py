"""
Motor de trazabilidad GxP.
Analiza documentos JSON del ciclo de validación y produce:
  - Matriz URS ↔ RA ↔ TC (IQ / OQ / PQ)
  - Gaps de cobertura y riesgos sin mitigar
  - Problemas de coherencia de protocolos
  - Elementos huérfanos en el Excel de ejecución
"""

import itertools
import sys
import base64
import io
from typing import Any

from . import alcance as alc
from . import identificadores as ident
from .lector import leer, texto as texto_celda
from .documentos import agrupar_por_tipo, sanear, tipo_de_clave
from .riesgo import (
    clasificar_riesgo, escala_de_ra, nivel_de_texto, rango_nivel,
    PRUEBA_POR_NIVEL, DESCRIPCION_PRUEBA, riesgos_fuera_de_escala,
    componentes_ira, leer_hlra, riesgos_evra, nivel_declarado,
)
from .models import (
    TraceabilityGap, CoherenceIssue, ExecutionGap,
    TraceabilityStats, MatrixRow,
)

_MAX_FILAS_EXCEL = 100_000   # filas de la hoja de ejecucion que se leen como maximo


def _id_de(texto, familias) -> str | None:
    """Id canonico de un texto que es un id de alguna de las familias, o None."""
    i = ident.identificar(texto)
    return i.canonico if i and i.familia in familias else None


def _es_nf(urs_id: str) -> bool:
    return ident.prefijo_de(urs_id) == 'URS-NF'


def _ra_ref(valor) -> str:
    """Riesgo que cita un TC: el id canonico si es un id de RA; si no, el texto tal cual."""
    s = str(valor).strip()
    return _id_de(s, ('RA',)) or s


# ── Extractores ──────────────────────────────────────────────────────────────

def _extract_urs_rows(urs_doc: dict) -> list[dict]:
    """Extrae filas de URS: {ursId, description, tipo}.

    Lee la lista `requisitos` del esquema URS (lector.py): la descripcion es la columna que indican los
    encabezados de la tabla o, si no los trae, la tercera (id, fuente, texto); la segunda columna es la referencia
    al procedimiento y solo se usa si la fila no llega a la tercera.
    """
    rows = []
    for r in leer(urs_doc, 'urs').registros('requisitos'):
        urs_id = r.canonico if r.id is not None and r.id.familia in ident.FAMILIAS_URS else None
        if not urs_id:
            continue
        rows.append({'ursId': urs_id, 'description': r.texto('descripcion'), 'tipo': 'NF' if _es_nf(urs_id) else 'F'})
    return rows


def _cabecera(columnas, claves) -> int | None:
    """Posicion de la primera columna cuyo encabezado, en minuscula y sin blancos de los bordes, empieza por alguna de `claves`."""
    if not isinstance(columnas, list):
        return None
    for i, h in enumerate(columnas):
        t = texto_celda(h).lower()
        if t and any(t.startswith(k) for k in claves):
            return i
    return None


def exclusiones_de_ra(ra_doc: dict) -> set[str]:
    """Ids URS de las tablas del RA marcadas `exclusionesRiesgo: true`: requisitos en alcance que el RA excluye del analisis con
    motivo escrito. El URS es la columna de encabezado «URS» (el numero de fila puede ir antes); sin encabezado reconocible, la
    primera celda con forma de id de URS. Sin motivo (la columna «Motivo» o, sin ella, la celda siguiente) no cuenta.
    Nunca lanza: un documento mal formado da un conjunto vacio."""
    try:
        salida: set[str] = set()
        for sec in (ra_doc or {}).get('secciones') or []:
            if not isinstance(sec, dict) or sec.get('tipo') != 'tabla' or sec.get('exclusionesRiesgo') is not True:
                continue
            col_urs, col_motivo = _cabecera(sec.get('columnas'), ('urs',)), _cabecera(sec.get('columnas'), ('motivo',))
            for fila in sec.get('filas') or []:
                if isinstance(fila, dict):
                    celdas, pos_urs, pos_mot = [fila.get('urs'), fila.get('motivo')], 0, 1
                elif isinstance(fila, (list, tuple)):
                    celdas, pos_urs, pos_mot = list(fila), col_urs, col_motivo
                else:
                    continue
                if pos_urs is None or pos_urs >= len(celdas):
                    pos_urs = next((k for k, c in enumerate(celdas) if _id_de(texto_celda(c), ident.FAMILIAS_URS)), None)
                    if pos_urs is None:
                        continue
                urs = _id_de(texto_celda(celdas[pos_urs]), ident.FAMILIAS_URS)
                if urs is None:
                    continue
                if pos_mot is None or pos_mot >= len(celdas):
                    pos_mot = pos_urs + 1
                if pos_mot < len(celdas) and texto_celda(celdas[pos_mot]):
                    salida.add(urs)
        return salida
    except Exception:
        return set()


def urs_con_riesgo(ra_doc: Any) -> set[str]:
    """Ids URS que alguna fila de riesgo del RA traza. Se lee fila por fila (no por id de riesgo): si un id de riesgo se repite,
    los requisitos de todas sus filas cuentan. Nunca lanza: un documento mal formado da un conjunto vacio."""
    try:
        salida: set[str] = set()
        for r in leer(ra_doc, 'ra').registros('riesgos'):
            if r.id is not None and r.id.familia == 'RA' and r.forma == 'objeto':
                salida.update(ident.leer_referencias(r.valor('urs', ''), ident.FAMILIAS_URS))
        return salida
    except Exception:
        return set()


def _extract_urs_ids(urs_doc: dict) -> list[str]:
    return [r['ursId'] for r in _extract_urs_rows(urs_doc)]


def _extract_ra_risks(ra_doc: dict) -> dict[str, dict]:
    """
    Retorna { raId: { score: nivel (BAJO/MEDIO/ALTO), ursIds, indice, S, P, D, escala, fueraDeRango } }.
    El nivel sale de riesgo.clasificar_riesgo con la escala que declara el RA (document.escalaRiesgo;
    sin campo, v1). Soporta filas como objetos { id, urs, S, P, D, RR } O como arrays.
    """
    escala, _desconocida = escala_de_ra(ra_doc)
    risks: dict[str, dict] = {}
    for r in leer(ra_doc, 'ra').registros('riesgos'):
        ra_id = r.canonico if r.id is not None and r.id.familia == 'RA' else None
        if not ra_id:
            continue
        if r.forma == 'objeto':
            # Formato objeto: { "id": "RA-001", "urs": "URS-001", "S": 3, "P": 2, "D": 2 }
            urs_ids = ident.leer_referencias(r.valor('urs', ''), ident.FAMILIAS_URS)
            c = clasificar_riesgo(r.valor('S'), r.valor('P'), r.valor('D'), escala)
            risks[ra_id] = {
                'score': c['nivel'] or '', 'ursIds': urs_ids, 'indice': c['indice'], 'escala': escala,
                'S': c['S'], 'P': c['P'], 'D': c['D'], 'fueraDeRango': c['fuera_de_rango'],
                'declaraFuera': alc.es_marca(r.valor('alcance', '')),
            }
        elif r.n_celdas >= 2:
            # Formato array heredado: [{ text: "RA-001" }, ..., { text: "CRÍTICO" }]; no trae los URS de forma fiable
            texto = r.texto('nivel').upper()
            risks[ra_id] = {'score': nivel_de_texto(texto) or texto, 'ursIds': [], 'indice': None,
                            'escala': escala, 'fueraDeRango': []}

    return risks


def _extract_tcs_from_protocol(proto_doc: dict, tipo: str = 'poq') -> list[dict]:
    """
    Extrae TCs de un protocolo (PIQ/POQ/PPQ), con la lista `tcs` del esquema de su tipo.
    Deduplica por tcId para evitar contar TCs que aparecen en múltiples secciones.
    """
    seen: set[str] = set()
    tcs: list[dict] = []
    for r in leer(proto_doc, tipo).registros('tcs'):
        tc_id = r.canonico if r.id is not None and r.id.familia in ident.FAMILIAS_TC else None
        if not tc_id or tc_id in seen:
            continue
        seen.add(tc_id)

        urs_ids = ident.leer_referencias(r.valor('ursVinculados', ''), ident.FAMILIAS_URS)

        phase = 'IQ' if '-IQ-' in tc_id else ('OQ' if '-OQ-' in tc_id else 'PQ')
        tcs.append({
            'tcId':          tc_id,
            'ursVinculados': urs_ids,
            'raVinculado':   _ra_ref(r.texto('raVinculado')),
            'nivel':         r.texto('nivel'),
            'raScore':       r.valor('raScore'),
            'componente':    r.texto('componente'),
            'phase':         phase,
        })
    return tcs


def _extract_mtr_rows(mtr_doc: dict) -> list[dict]:
    """
    Extrae filas de la MTR (lista `filas` del esquema MTR).
    Soporta dos formatos:
      - dict moderno: { ursId, tcIq, tcOq, tcPq, raId, criticidad, modulo, ... }
      - array legacy: [{ text: "URS-001" }, ..., tcIq_cell, tcOq_cell, tcPq_cell]
    Una celda sin dato (ausente o null) se lee como "—" (sin TC asignado), no como el texto "None".
    """
    rows = []
    for r in leer(mtr_doc, 'mtr').registros('filas'):
        urs_id = r.canonico if r.id is not None and r.id.familia in ident.FAMILIAS_URS else None
        if not urs_id:
            continue
        rows.append({
            'ursId': urs_id,
            'tcIQ':  r.texto('tcIq') or '—',
            'tcOQ':  r.texto('tcOq') or '—',
            'tcPQ':  r.texto('tcPq') or '—',
        })
    return rows


def _mtr_declaraciones(mtr_doc: dict) -> dict[str, list[str]]:
    """{ursId: [como lo muestra cada fila de la MTR]} (alcance.fila_mtr_declara). Solo sirve para contrastar con el URS."""
    out: dict[str, list[str]] = {}
    for r in leer(mtr_doc, 'mtr').registros('filas'):
        urs_id = r.canonico if r.id is not None and r.id.familia in ident.FAMILIAS_URS else None
        if urs_id:
            out.setdefault(urs_id, []).append(alc.fila_mtr_declara(
                {'alcance': r.texto('alcance'), 'estado': r.texto('estado'), 'fechaEjecucion': r.texto('fechaEjecucion')}))
    return out


def _resultados_de_informes(documents: dict) -> dict[str, set]:
    """{tcId: {resultados}} de los informes de ejecucion (IIQ / IOQ / IPQ): 'PASS', 'OBS', 'FAIL', 'NA' o '' (sin resultado)."""
    out: dict[str, set] = {}
    for k, d in documents.items():
        t = tipo_de_clave(k)
        if t not in ('iiq', 'ioq', 'ipq'):
            continue
        for r in leer(d, t).registros('tcs'):
            if r.canonico and r.id.familia in ident.FAMILIAS_TC:
                out.setdefault(r.canonico, set()).add(alc.normalizar_resultado(r.texto('estado')))
    return out


def _mtr_resultados(mtr_doc: dict) -> dict[str, set]:
    """{ursId: {resultados que escribe la fila de la MTR en `estado` o `fechaEjecucion`}} (una fecha sola no es un resultado)."""
    out: dict[str, set] = {}
    for r in leer(mtr_doc, 'mtr').registros('filas'):
        urs_id = r.canonico if r.id is not None and r.id.familia in ident.FAMILIAS_URS else None
        if urs_id:
            out.setdefault(urs_id, set()).update(
                {alc.normalizar_resultado(r.texto('estado')), alc.normalizar_resultado(r.texto('fechaEjecucion'))} - {''})
    return out


# ── Análisis principal ────────────────────────────────────────────────────────

def analyze(documents: dict[str, Any], excel_b64: str | None) -> dict:
    # Contrato de claves: se aceptan los tipos en mayuscula o minuscula ('URS' o 'urs').
    documents = {str(k).lower(): v for k, v in sanear(documents)[0].items()}

    gaps: list[TraceabilityGap]     = []
    coherence: list[CoherenceIssue] = []
    exec_gaps: list[ExecutionGap]   = []

    # Documentos repetidos del mismo tipo ('urs-2', 'ra-2', ...): se leen todos, el base primero.
    grupos = agrupar_por_tipo(documents)
    urs_docs, ra_docs, mtr_docs = grupos.get('urs', []), grupos.get('ra', []), grupos.get('mtr', [])
    ra_doc = documents.get('ra', {})

    urs_rows    = [r for d in urs_docs for r in _extract_urs_rows(d)]
    urs_row_map = {r['ursId']: r for r in urs_rows}
    # Requisitos que el URS declara «fuera del alcance de esta version» (alcance.py): no son hueco, ni huerfano, ni entran
    # al denominador de la cobertura; se informan aparte.
    fuera_alcance = alc.excluidos_de_documentos(urs_docs)
    all_urs_ids = set(urs_row_map.keys()) - set(fuera_alcance)
    ra_risks: dict[str, dict] = {}
    for d in ra_docs:
        ra_risks.update(_extract_ra_risks(d))
    mtr_rows    = [r for d in mtr_docs for r in _extract_mtr_rows(d)]
    # IRA, HLRA y EVRA se leen con la misma escala unica que el RA (riesgo.py).
    ira_doc     = documents.get('ira',  {})
    ira_comps: dict = {}
    for d in grupos.get('ira', []):
        ira_comps.update(componentes_ira(d))
    hlra_res    = leer_hlra(documents.get('hlra', {}))
    evra_risks: dict = {}
    for d in grupos.get('evra', []):
        evra_risks.update(riesgos_evra(d))

    # Recopilar TCs de todos los protocolos (con deduplicación interna por protocolo)
    proto_keys = [k for k in documents if tipo_de_clave(k) in ('piq', 'poq', 'ppq')]
    all_tcs: list[dict] = []
    global_seen: set[str] = set()
    for k in proto_keys:
        for tc in _extract_tcs_from_protocol(documents[k], k):
            if tc['tcId'] not in global_seen:
                global_seen.add(tc['tcId'])
                all_tcs.append(tc)

    tcs_by_id   = {tc['tcId']: tc for tc in all_tcs}

    # Cobertura desde TCs (ursVinculados explícitos en el protocolo)
    urs_with_tc: set[str] = set()
    for tc in all_tcs:
        urs_with_tc.update(tc['ursVinculados'])

    # Cobertura desde MTR (fuente canónica GxP): agrega URS con TC-OQ o TC-IQ asignado.
    # Un URS en la MTR con cualquier TC asignado cuenta como cubierto —
    # la MTR es el documento de trazabilidad oficial, su criterio prevalece.
    NOT_ASSIGNED = {'', '—', '-', '--', 'n/a', 'na'}
    # Solo cuenta si algun TC citado existe en un protocolo (si no hay protocolos no se puede verificar y cuenta
    # como antes). Lo que la MTR cita y no existe queda en `mtr_rota` y se dice en el hueco.
    mtr_rota: dict[str, list[str]] = {}
    for row in mtr_rows:
        if row['tcOQ'].lower() not in NOT_ASSIGNED or row['tcIQ'].lower() not in NOT_ASSIGNED:
            citados = {i.canonico for celda in (row['tcOQ'], row['tcIQ'])
                       for i in ident.extraer(celda, ident.FAMILIAS_TC, rangos=True) if i.legible}
            if not tcs_by_id or citados & set(tcs_by_id):
                urs_with_tc.add(row['ursId'])
            else:
                crudos = [c for c in (row['tcOQ'], row['tcIQ']) if c.lower() not in NOT_ASSIGNED]
                mtr_rota.setdefault(row['ursId'], []).extend(sorted(citados) or crudos)

    tc_by_phase: dict[str, int] = {'IQ': 0, 'OQ': 0, 'PQ': 0}
    for tc in all_tcs:
        tc_by_phase[tc['phase']] = tc_by_phase.get(tc['phase'], 0) + 1

    # ── Alcance: el URS y la MTR tienen que decir lo mismo ─────────────────
    mtr_por_urs: dict[str, list[dict]] = {}
    for row in mtr_rows:
        mtr_por_urs.setdefault(row['ursId'], []).append(row)
    resultados = _resultados_de_informes(documents)
    mtr_res: dict[str, set] = {}
    for d in mtr_docs:
        for u, v in _mtr_resultados(d).items():
            mtr_res.setdefault(u, set()).update(v)
    declara: dict[str, list[str]] = {}
    for d in mtr_docs:
        for u, v in _mtr_declaraciones(d).items():
            declara.setdefault(u, []).extend(v)
    for u in sorted(fuera_alcance):
        casos = {tc['tcId'] for tc in all_tcs if u in tc['ursVinculados']}
        for row in mtr_por_urs.get(u, []):
            casos |= {i.canonico for celda in (row['tcOQ'], row['tcIQ'], row['tcPQ'])
                      for i in ident.extraer(celda, ident.FAMILIAS_TC, rangos=True) if i.legible}
        if casos:
            # La practica correcta es conservar el caso con su id y que resulte «No aplica»: se mira el resultado.
            aprobados = [t for t in sorted(casos) if resultados.get(t, set()) & {'PASS', 'OBS'}]
            fallidos = [t for t in sorted(casos) if 'FAIL' in resultados.get(t, set())]
            sin_resultado = [t for t in sorted(casos) if not (resultados.get(t, set()) - {''})]
            de_mtr = mtr_res.get(u, set())
            if aprobados or fallidos or de_mtr & {'PASS', 'OBS', 'FAIL'}:
                que = ('con resultado aprobado' if (aprobados or de_mtr & {'PASS', 'OBS'}) and not fallidos
                       else 'con un fallo')
                lista = ', '.join((aprobados + fallidos)[:5]) or 'fila de la MTR'
                coherence.append(CoherenceIssue(
                    docType='URS',
                    issue=(f'{u}: el URS lo declara fuera del alcance pero tiene un caso {que} ({lista}). O esta en alcance o no '
                           f'lo esta: un resultado no se esconde excluyendo el requisito.'),
                    severity='MAYOR',
                ))
            elif sin_resultado:
                coherence.append(CoherenceIssue(
                    docType='URS',
                    issue=(f'{u}: el requisito esta fuera del alcance: el caso ({", ".join(sin_resultado[:5])}) debera resultar '
                           f'No aplica o retirarse.'),
                    severity='MENOR',
                ))
        elif mtr_por_urs.get(u) and not any(x in ('explicito', 'texto') for x in declara.get(u, [])):
            coherence.append(CoherenceIssue(
                docType='MTR',
                issue=(f'{u}: el URS lo declara fuera del alcance pero la MTR lo muestra como en alcance o pendiente. '
                       f'Marca la fila de la MTR con "alcance": "{alc.MARCA}" (o quita la fila).'),
                severity='MAYOR',
            ))
    for u in sorted(mtr_por_urs):
        if u not in fuera_alcance and any(x in ('explicito', 'texto') for x in declara.get(u, [])):
            coherence.append(CoherenceIssue(
                docType='MTR',
                issue=(f'{u}: la MTR lo muestra fuera del alcance pero el URS no lo excluye, por eso sigue contando en la '
                       f'cobertura. Para excluirlo, declaralo en el URS (tabla con "alcanceRequisitos": "{alc.MARCA}").'),
                severity='MAYOR',
            ))

    # Riesgos cuyos requisitos estan TODOS fuera del alcance: no son hueco ni cuentan como mitigados (se informan aparte).
    # El que decide es el URS; la marca del RA solo se contrasta (aviso si no coinciden).
    riesgos_fuera = alc.riesgos_fuera_de_alcance(ra_risks, fuera_alcance)
    for rid in sorted(ra_risks):
        r = ra_risks[rid]
        urs_en_alcance = [u for u in r['ursIds'] if u not in fuera_alcance]
        if r.get('declaraFuera') and urs_en_alcance:
            coherence.append(CoherenceIssue(
                docType='RA',
                issue=(f'{rid}: el RA lo marca fuera del alcance pero sus requisitos {", ".join(urs_en_alcance[:5])} siguen en alcance, '
                       f'por eso el riesgo sigue contando. O el riesgo esta en alcance o hay que excluir esos requisitos en el URS.'),
                severity='MAYOR',
            ))
        elif rid in riesgos_fuera and not r.get('declaraFuera'):
            coherence.append(CoherenceIssue(
                docType='RA',
                issue=(f'{rid}: todos sus requisitos ({", ".join(r["ursIds"][:5])}) estan fuera del alcance pero el RA no lo marca. '
                       f'Marca la fila del RA con "alcance": "{alc.MARCA}" (o vincula el riesgo a un requisito en alcance).'),
                severity='MENOR',
            ))

    # Mapa inverso RA → URS y URS → RA
    ra_to_urs: dict[str, list[str]] = {rid: d['ursIds'] for rid, d in ra_risks.items()}
    urs_to_ra: dict[str, list[str]] = {}
    for ra_id, data in ra_risks.items():
        for u in data['ursIds']:
            urs_to_ra.setdefault(u, []).append(ra_id)

    # Requisito en alcance sin riesgo en el RA ni exclusion con motivo (solo si hay un RA que traza requisitos).
    if ra_docs and any(d['ursIds'] for d in ra_risks.values()):
        excluidos_ra = {u for d in ra_docs for u in exclusiones_de_ra(d)}
        con_riesgo_ra = {u for d in ra_docs for u in urs_con_riesgo(d)}
        for u in sorted(all_urs_ids):
            if u not in urs_to_ra and u not in con_riesgo_ra and u not in excluidos_ra:
                coherence.append(CoherenceIssue(
                    docType='RA',
                    issue=f'{u}: requisito en alcance sin riesgo en el RA ni exclusión con motivo.',
                    severity='MENOR' if _es_nf(u) else 'MAYOR',
                ))
    elif ra_docs and all_urs_ids:
        # RA anterior (o sin la columna de requisitos): no se puede decir que requisito quedo sin riesgo; se avisa una sola vez.
        coherence.append(CoherenceIssue(
            docType='RA',
            issue='El RA no vincula sus riesgos con ningún requisito del URS: no se puede comprobar que cada requisito en alcance tenga riesgo o exclusión con motivo.',
            severity='MENOR',
        ))

    # ── Gap 1: URS sin ningún TC ──────────────────────────────────────────
    # URS-NF (no funcionales) normalmente se verifican por auditoría de
    # configuración / performance / seguridad, no por IQ/OQ clásicos.
    # Se reportan como MENOR para no distorsionar el score.
    for urs_id in sorted(all_urs_ids - urs_with_tc):
        is_nf = _es_nf(urs_id)
        gaps.append(TraceabilityGap(
            ursId=urs_id,
            description=(
                f'{urs_id} no tiene TC asignado en la MTR ni en los protocolos.'
                + (' (Req. No Funcional — verificación alternativa aceptable)' if is_nf else '')
                + (f' La MTR cita {", ".join(dict.fromkeys(mtr_rota[urs_id]))}, que no existe en ningún protocolo.'
                   if urs_id in mtr_rota else '')
            ),
            phase='MTR',
            severity='MENOR' if is_nf else 'CRITICO',
        ))

    # TC sin URS no es un hallazgo: un TC puede verificar infraestructura
    # o componentes sin mapear 1:1 a un URS (es válido GxP).
    orphaned_tc = [tc['tcId'] for tc in all_tcs if not tc['ursVinculados']]

    # ── Gap 3: Riesgos RA sin TC mitigante ───────────────────────────────
    ra_ids_mitigated = {tc['raVinculado'] for tc in all_tcs if tc['raVinculado']}
    ra_universo = {rid: v for rid, v in ra_risks.items() if rid not in set(riesgos_fuera)}
    unmitigated = [rid for rid in ra_universo if rid not in ra_ids_mitigated]
    for rid in unmitigated:
        score = ra_risks[rid]['score'] or 'sin nivel'
        sev   = {'ALTO': 'CRITICO', 'MEDIO': 'MAYOR'}.get(score, 'MENOR')
        gaps.append(TraceabilityGap(
            ursId=rid,
            description=f'Riesgo {rid} ({score}) sin caso de prueba mitigante.',
            phase='RA',
            severity=sev,
        ))

    # ── Gap 4: Coherencia profundidad TC vs nivel de riesgo ──────────────
    # La profundidad se expresa por NIVEL (riesgo.PRUEBA_POR_NIVEL), no por numero:
    # ALTO = caso positivo + negativos + limites; MEDIO = prueba dedicada con al menos un
    # caso negativo; BAJO = cubierto por una prueba general.
    # Solo se flaggea sub-testing. Si el TC declara mayor profundidad no es un defecto GxP.
    for tc in all_tcs:
        ra_id = tc['raVinculado']
        if not ra_id or ra_id not in ra_risks:
            continue
        req = nivel_de_texto(ra_risks[ra_id]['score'])
        actual = nivel_de_texto(tc['nivel'])
        if not req or not actual:
            continue
        if rango_nivel(actual) < rango_nivel(req):
            coherence.append(CoherenceIssue(
                docType='Protocolo',
                tcId=tc['tcId'],
                issue=(f'{tc["tcId"]}: profundidad "{PRUEBA_POR_NIVEL[actual]}" insuficiente — '
                       f'{ra_id} ({req}) requiere "{PRUEBA_POR_NIVEL[req]}" ({DESCRIPCION_PRUEBA[req]}).'),
                severity='MAYOR',
            ))

    # ── Gap 4b: raScore declarado por el TC vs S×P×D del riesgo que referencia ──
    # Advertencia (no bloqueante). OQ/PQ se comparan con el RA vinculado; IQ, con el componente del IRA
    # (ver Gap 4c). Un raScore que no es un numero entero tambien se informa.
    def _num(v):
        try:
            f = float(str(v).strip().replace(',', '.'))
            return int(f) if f == int(f) else f
        except (TypeError, ValueError):
            return None

    for tc in all_tcs:
        ra_id = tc['raVinculado']
        if tc['phase'] == 'IQ' or ra_id not in ra_risks or tc.get('raScore') in (None, ''):
            continue
        indice = ra_risks[ra_id].get('indice')
        if indice is None:
            continue
        if _num(tc['raScore']) != indice:
            coherence.append(CoherenceIssue(
                docType='Protocolo',
                tcId=tc['tcId'],
                issue=(f'{tc["tcId"]}: declara raScore {tc["raScore"]} pero {ra_id} tiene S×P×D = {indice} '
                       f'(escala {ra_risks[ra_id]["escala"]}).'),
                severity='MENOR',
            ))

    # ── Gap 4c: casos de prueba de IQ contra el componente del IRA ──────────────
    # Misma regla que OQ/PQ, con el IRA: el raScore es el indice del componente y la profundidad se
    # dimensiona por NIVEL (ALTO exhaustiva, MEDIO estandar, BAJO basica). Solo se avisa sub-testing.
    for tc in all_tcs:
        comp = ira_comps.get(tc.get('componente', ''))
        if tc['phase'] != 'IQ' or not comp or comp.get('indice') is None:
            continue
        if tc.get('raScore') not in (None, '') and _num(tc['raScore']) != comp['indice']:
            coherence.append(CoherenceIssue(
                docType='Protocolo',
                tcId=tc['tcId'],
                issue=(f'{tc["tcId"]}: declara raScore {tc["raScore"]} pero el IRA da a {tc["componente"]} '
                       f'un indice {comp["indice"]} (escala {comp["escala"]}).'),
                severity='MENOR',
            ))
        req, actual = comp.get('nivel'), nivel_de_texto(tc['nivel'])
        if req and actual and rango_nivel(actual) < rango_nivel(req):
            coherence.append(CoherenceIssue(
                docType='Protocolo',
                tcId=tc['tcId'],
                issue=(f'{tc["tcId"]}: profundidad "{PRUEBA_POR_NIVEL[actual]}" insuficiente — '
                       f'{tc["componente"]} ({req}) requiere "{PRUEBA_POR_NIVEL[req]}" ({DESCRIPCION_PRUEBA[req]}).'),
                severity='MAYOR',
            ))

    # ── Gap 4d: nivel declarado vs nivel calculado (solo escala v2) ──────────────
    # En documentos con la escala anterior el nivel escrito a mano (HLRA) no siempre coincide con el
    # calculo: no se avisa para no generar alarmas nuevas sobre documentos ya emitidos.
    if hlra_res['escala'] == 'v2' and hlra_res['nivel'] and hlra_res['declarado']:
        if nivel_declarado(hlra_res['declarado']) != hlra_res['nivel']:
            coherence.append(CoherenceIssue(
                docType='HLRA',
                issue=(f'HLRA: declara nivel {hlra_res["declarado"]} pero S×P×D = {hlra_res["indice"]} '
                       f'da {hlra_res["nivel"]} (escala v2).'),
                severity='MAYOR',
            ))
    for rid, r in evra_risks.items():
        if r['escala'] != 'v2':
            continue
        for etiqueta, calc, decl in (('inherente', r['inherente'], r['declaradoInherente']),
                                     ('residual', r['residual'], r['declaradoResidual'])):
            if calc and calc['nivel'] and decl not in (None, '') and nivel_declarado(decl) != calc['nivel']:
                coherence.append(CoherenceIssue(
                    docType='EVRA',
                    issue=(f'{rid}: declara riesgo {etiqueta} {decl} pero S×P×D = {calc["indice"]} '
                           f'da {calc["nivel"]} (escala v2).'),
                    severity='MAYOR',
                ))
        res = r['residual']
        if res and res['indice'] is not None and r['inherente']['indice'] is not None and res['indice'] > r['inherente']['indice']:
            coherence.append(CoherenceIssue(
                docType='EVRA',
                issue=f'{rid}: el riesgo residual (indice {res["indice"]}) es mayor que el inherente '
                      f'(indice {r["inherente"]["indice"]}); un control no puede aumentar el riesgo.',
                severity='MENOR',
            ))
    # ── Gap 5: MTR vs protocolos ──────────────────────────────────────────
    if mtr_rows and all_tcs:
        mtr_urs_ids = {r['ursId'] for r in mtr_rows}
        for urs_id in sorted(urs_with_tc - mtr_urs_ids - set(fuera_alcance)):
            gaps.append(TraceabilityGap(
                ursId=urs_id,
                description=f'{urs_id} tiene TC en protocolo pero no está en la MTR.',
                phase='MTR',
                severity='MAYOR',
            ))

    # ── Gap 6: Excel de ejecución ─────────────────────────────────────────
    if excel_b64:
        try:
            import openpyxl   # perezoso: solo se carga cuando llega un Excel de ejecucion
            raw = base64.b64decode(excel_b64)
            wb  = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            ws  = wb.active
            rows_iter = ws.iter_rows(values_only=True)
            headers   = [str(h or '').strip() for h in next(rows_iter, [])]
            tc_col    = next((h for h in headers if 'tc' in h.lower() or 'caso' in h.lower()), None)
            res_col   = next((h for h in headers if 'result' in h.lower() or 'estado' in h.lower()), None)

            if tc_col and res_col:
                tc_idx, res_idx  = headers.index(tc_col), headers.index(res_col)
                executed_ids: set[str] = set()
                valid_results = {'PASA', 'NO PASA', 'PASA CON OBSERVACIONES', 'N/A'}

                for row in itertools.islice(rows_iter, _MAX_FILAS_EXCEL):
                    tc_id  = str((row[tc_idx] if tc_idx < len(row) else '') or '').strip()
                    result = str((row[res_idx] if res_idx < len(row) else '') or '').strip().upper()
                    if tc_id:
                        executed_ids.add(ident.normalizar(tc_id) or tc_id)
                    if _id_de(tc_id, ident.FAMILIAS_TC) and result not in valid_results:
                        exec_gaps.append(ExecutionGap(tcId=tc_id, docType='Ejecución', issue='RESULTADO_INVALIDO'))

                for tc_id in sorted(set(tcs_by_id.keys()) - executed_ids):
                    exec_gaps.append(ExecutionGap(
                        tcId=tc_id,
                        docType=tcs_by_id[tc_id]['phase'],
                        issue='SIN_RESULTADO',
                    ))
        except Exception as e:
            # Solo el nombre de la excepcion al registro: el texto puede traer datos del archivo.
            sys.stderr.write(f'[motor] Excel de ejecucion no procesable: {type(e).__name__}\n')
            coherence.append(CoherenceIssue(docType='Excel', issue='No se pudo leer el Excel de ejecución. '
                                            'Revisá que sea un .xlsx válido y volvé a cargarlo.', severity='MENOR'))

    # ── Matriz de trazabilidad ────────────────────────────────────────────
    matrix: list[MatrixRow] = []
    for urs_id in sorted(all_urs_ids):
        tcs_for_urs = [tc for tc in all_tcs if urs_id in tc['ursVinculados']]
        tc_iq = sorted({tc['tcId'] for tc in tcs_for_urs if tc['phase'] == 'IQ'})
        tc_oq = sorted({tc['tcId'] for tc in tcs_for_urs if tc['phase'] == 'OQ'})
        tc_pq = sorted({tc['tcId'] for tc in tcs_for_urs if tc['phase'] == 'PQ'})
        ra_ids = urs_to_ra.get(urs_id, [])
        ra_id  = ra_ids[0] if ra_ids else '—'
        ra_scr = ra_risks[ra_id]['score'] if ra_id != '—' else '—'
        urs_meta = urs_row_map.get(urs_id, {})
        matrix.append(MatrixRow(
            ursId=urs_id,
            description=urs_meta.get('description', ''),
            tipo=urs_meta.get('tipo', 'F'),
            raVinculado=ra_id,
            raScore=ra_scr,
            tcIQ=tc_iq,
            tcOQ=tc_oq,
            tcPQ=tc_pq,
            covered=bool(tcs_for_urs),
            covIQ=bool(tc_iq),
            covOQ=bool(tc_oq),
            covPQ=bool(tc_pq),
        ))

    # Riesgos fuera de la escala declarada, en RA, IRA, HLRA y EVRA (bloquean el documento siguiente).
    blocking = riesgos_fuera_de_escala(documents.get('ra', {}), ra_risks, 'RA')
    blocking += riesgos_fuera_de_escala(ira_doc, ira_comps, 'IRA')
    if hlra_res['fueraDeRango']:
        blocking += riesgos_fuera_de_escala({}, {'IRO': hlra_res}, 'HLRA')
    blocking += riesgos_fuera_de_escala(documents.get('evra', {}), evra_risks, 'EVRA')

    # ── Score y status ────────────────────────────────────────────────────
    # Score: 70% cobertura URS + 30% mitigación de riesgos + penalización por
    # issues de profundidad (max -10 pts). Se premia que lo crítico esté cubierto.
    urs_total_n  = max(len(all_urs_ids), 1)
    ra_total_n   = max(len(ra_risks), 1)
    urs_cov_pct  = len(urs_with_tc & all_urs_ids) / urs_total_n
    risk_mit_pct = (len(ra_risks) - len(unmitigated)) / ra_total_n if ra_risks else 1.0
    depth_penalty = min(10, len(coherence))
    exec_penalty  = min(10, len(exec_gaps))
    base_score   = int(urs_cov_pct * 70 + risk_mit_pct * 30)
    score        = 0 if not all_urs_ids else max(0, base_score - depth_penalty - exec_penalty)

    # Riesgos críticos/altos sin mitigar = GAPS_FOUND
    critical_risks_unmitigated = any(ra_risks[r]['score'] == 'ALTO' for r in unmitigated)
    # Solo los URS funcionales sin TC son GAPS_FOUND.
    # Los URS-NF sin TC son WARNINGS (verificación alternativa aceptable).
    uncovered = all_urs_ids - urs_with_tc
    urs_func_uncovered  = any(not _es_nf(u) for u in uncovered)
    urs_nf_uncovered    = any(_es_nf(u) for u in uncovered)

    # Sin ningun URS reconocido no hay cobertura que medir: no es "100 %", es "sin datos".
    no_data = not all_urs_ids

    if no_data:
        status = 'NO_DATA'
    elif urs_func_uncovered or critical_risks_unmitigated:
        status = 'GAPS_FOUND'
    elif urs_nf_uncovered or coherence or exec_gaps or unmitigated:
        status = 'WARNINGS'
    else:
        status = 'OK'

    urs_covered = len(urs_with_tc & all_urs_ids)
    urs_total   = len(all_urs_ids)

    stats = TraceabilityStats(
        ursTotal=urs_total,
        ursWithTC=urs_covered,
        ursCoverage=round(urs_covered / urs_total * 100, 1) if urs_total else 0.0,
        orphanedURS=sorted(all_urs_ids - urs_with_tc),
        orphanedTC=orphaned_tc,
        risksMitigated=len(ra_universo) - len(unmitigated),
        risksTotal=len(ra_universo),
        unmitigatedRisks=unmitigated,
        tcByPhase=tc_by_phase,
    )

    parts = []
    if status == 'NO_DATA':
        reconocidos = sorted(k for k in documents
                             if tipo_de_clave(k) in ('urs', 'ra', 'mtr', 'piq', 'poq', 'ppq'))
        if not reconocidos:
            parts.append('Sin datos: no se recibio ningun documento de los tipos que analiza '
                         '(URS, RA, MTR, PIQ, POQ, PPQ), por eso no se calculo la cobertura.')
        else:
            parts.append('Sin datos: no se encontro ningun requisito URS en los documentos recibidos '
                         f'({", ".join(reconocidos)}), por eso no se calculo la cobertura.')
    elif status == 'OK':
        parts = [f'Trazabilidad completa — {urs_covered}/{urs_total} URS cubiertos, {len(ra_universo)} riesgos mitigados ✓']
        if fuera_alcance:
            parts.append(f'{len(fuera_alcance)} requisitos fuera del alcance de esta version (no cuentan para la cobertura)')
        if riesgos_fuera:
            parts.append(f'{len(riesgos_fuera)} riesgos fuera del alcance (sus requisitos estan excluidos; no cuentan como mitigados)')
    else:
        parts.append(f'Cobertura URS: {stats.ursCoverage}% ({urs_covered}/{urs_total})')
        if stats.orphanedURS:
            parts.append(f'{len(stats.orphanedURS)} URS sin ningún TC asignado')
        parts.append(f'Riesgos mitigados: {len(ra_universo) - len(unmitigated)}/{len(ra_universo)}')
        if unmitigated:
            parts.append(f'{len(unmitigated)} riesgos sin mitigar')
        if coherence:
            parts.append(f'{len(coherence)} observaciones de coherencia')
        if blocking:
            parts.append('hay riesgos fuera de la escala declarada (ver blockingIssues)')
        if exec_gaps:
            parts.append(f'{len(exec_gaps)} gaps en ejecución')
        if fuera_alcance:
            parts.append(f'{len(fuera_alcance)} requisitos fuera del alcance de esta version (no cuentan para la cobertura)')
        if riesgos_fuera:
            parts.append(f'{len(riesgos_fuera)} riesgos fuera del alcance (sus requisitos estan excluidos; no cuentan como mitigados)')

    return {
        'stats':     stats,
        'matrix':    matrix,
        'gaps':      gaps,
        'coherence': coherence,
        'blocking':  blocking,
        'fueraDeAlcance': {'cantidad': len(fuera_alcance), 'ids': sorted(fuera_alcance)},
        'riesgosFueraDeAlcance': {'cantidad': len(riesgos_fuera), 'ids': riesgos_fuera},
        'execGaps':  exec_gaps,
        'score':     score,
        'status':    status,
        'summary':   ' | '.join(parts),
    }
