"""
Motor de Paquete de Coherencia GxP — SMART Validation.

Se invoca ANTES de generar cualquier documento nuevo. Analiza todos los
documentos existentes en el proyecto y produce un "Context Pack" que Claude
debe usar para garantizar trazabilidad perfecta:

  1. Inventario de IDs existentes por prefijo (URS, RA, TC-IQ, TC-OQ, TC-PQ)
  2. Próximo ID secuencial disponible (nunca puede haber saltos)
  3. Gaps en secuencias actuales (números que faltan)
  4. IDs válidos para referencias cruzadas
  5. Cobertura actual (qué URS ya tienen TC, cuáles les falta)
  6. Errores de coherencia pre-existentes

Regla GxP fundamental: la secuencia de IDs es un documento auditable.
Un salto (RA-001, RA-003 sin RA-002) es una no-conformidad.
"""

import re
from typing import Any

from .riesgo import (
    riesgos_fuera_de_escala, componentes_ira, leer_hlra, riesgos_evra, escala_de_documento,
)


# ── Patrones de ID (deben coincidir con tracer.py) ────────────────────────────

_URS_RE    = re.compile(r'^URS-(\d{1,9})$')
_URS_NF_RE = re.compile(r'^URS-NF-(\d{1,9})$')
_RA_RE     = re.compile(r'^RA-(\d{1,9})$')
_TC_IQ_RE  = re.compile(r'^TC-IQ-(\d{1,9})$')
_TC_OQ_RE  = re.compile(r'^TC-OQ-(\d{1,9})$')
_TC_PQ_RE  = re.compile(r'^TC-PQ-(\d{1,9})$')
_FRS_RE    = re.compile(r'^FRS-(\d{1,9})$')
_FRS_IF_RE = re.compile(r'^FRS-IF-(\d{1,9})$')
_COMP_RE   = re.compile(r'^COMP-(\d{1,9})$')


# ── Lectura tolerante de ids ──────────────────────────────────────────────────
# El formato canonico es el de los patrones de arriba (prefijo en mayuscula, guiones y 3 digitos).
# Un id "casi correcto" (urs-004, URS-3, URS 005, URS_005) se lee igual y se informa como
# advertencia: asi nunca se pierde en silencio y nextId no puede chocar con el.

_ID_FLEX_RE = re.compile(
    r'^\s*(URS[-_\s]*NF|URS|FRS[-_\s]*IF|FRS|RA|TC[-_\s]*(?:IQ|OQ|PQ)|COMP)[-_\s]*(\d{1,9})\s*$', re.I)
# Algo que empieza como un id pero no se puede leer (ej. "URS-001 a URS-005", "URS-001b").
_ID_LOOKS_RE = re.compile(
    r'^\s*(URS[-_\s]*NF|URS|FRS[-_\s]*IF|FRS|RA|TC[-_\s]*(?:IQ|OQ|PQ)|COMP)[-_\s]*\d', re.I)


def _prefix_canonico(g: str) -> str:
    limpio = re.sub(r'[-_\s]+', '', g).upper()
    for pref in ('URS-NF', 'FRS-IF', 'TC-IQ', 'TC-OQ', 'TC-PQ'):
        if limpio == pref.replace('-', ''):
            return pref
    return limpio


def _parse_id(raw: str):
    """(prefijo, numero, id canonico, ya_estaba_en_formato_canonico) o None si no se puede leer."""
    m = _ID_FLEX_RE.match(str(raw))
    if not m:
        return None
    pref, n = _prefix_canonico(m.group(1)), int(m.group(2))
    canon = f"{pref}-{n:03d}"
    return pref, n, canon, str(raw) == canon


def _family(raw: str):
    """Prefijo canonico al que pertenece un texto que parece un id (aunque este mal formado), o None."""
    p = _parse_id(raw)
    if p:
        return p[0]
    m = _ID_LOOKS_RE.match(str(raw))
    return _prefix_canonico(m.group(1)) if m else None


def _cell(v: Any) -> str:
    if isinstance(v, dict):
        return str(v.get('text', '')).strip()
    return str(v or '').strip()


# ── Extractores de IDs por tipo de documento ─────────────────────────────────

def _ids_urs(doc: dict) -> list[str]:
    ids = []
    for sec in doc.get('secciones', []):
        for fila in sec.get('filas', []):
            if isinstance(fila, list) and fila:
                v = _cell(fila[0])
            elif isinstance(fila, dict):
                v = str(fila.get('id', fila.get('ursId', ''))).strip()
            else:
                continue
            if _family(v) in ('URS', 'URS-NF'):
                ids.append(v)
    return ids


def _ids_ra(doc: dict) -> list[str]:
    ids = []
    for sec in doc.get('secciones', []):
        for fila in sec.get('filas', []):
            if isinstance(fila, dict):
                v = str(fila.get('id', '')).strip()
            elif isinstance(fila, list) and fila:
                v = _cell(fila[0])
            else:
                continue
            if _family(v) == 'RA':
                ids.append(v)
    return ids


def _ids_tc(doc: dict) -> list[str]:
    ids = []
    for sec in doc.get('secciones', []):
        for tc in sec.get('tcs', []):
            v = str(tc.get('tcId', '')).strip()
            if _family(v) in ('TC-IQ', 'TC-OQ', 'TC-PQ'):
                ids.append(v)
    return ids


def _ids_frs(doc: dict) -> list[str]:
    ids = []
    for sec in doc.get('secciones', []):
        for fila in sec.get('filas', []):
            if isinstance(fila, list) and fila:
                v = _cell(fila[0])
            elif isinstance(fila, dict):
                v = str(fila.get('id', fila.get('frsId', ''))).strip()
            else:
                continue
            if _family(v) in ('FRS', 'FRS-IF'):
                ids.append(v)
    return ids


def _ids_comp(doc: dict) -> list[str]:
    ids = []
    for sec in doc.get('secciones', []):
        for fila in sec.get('filas', []):
            v = _cell(fila[0]) if isinstance(fila, list) and fila else ''
            if not v and isinstance(fila, dict):
                v = str(fila.get('id', '')).strip()
            if _family(v) == 'COMP':
                ids.append(v)
    return ids


# ── Analizador de secuencias ──────────────────────────────────────────────────

def _analyze_sequence(prefix: str, raw_ids: list[str]) -> dict:
    """
    Dado un conjunto de IDs con el mismo prefijo, calcula:
    - existing: lista ordenada
    - nums: números extraídos
    - last: último número
    - nextId: próximo ID válido
    - gaps: números faltantes en la secuencia
    - duplicates: IDs repetidos (por id canonico: URS-3 y URS-003 son el mismo)
    - warnings: IDs mal formados o ilegibles (se leen igual si se puede; nunca se pierden en silencio)
    """
    nums: list[int] = []
    seen: dict[str, int] = {}
    warnings: list[dict] = []
    avisados: set[str] = set()
    for raw_id in raw_ids:
        parsed = _parse_id(raw_id)
        if parsed is None:
            if raw_id not in avisados:
                avisados.add(raw_id)
                warnings.append({
                    'raw': raw_id, 'prefix': prefix, 'normalizedTo': None,
                    'issue': f'"{raw_id}" parece un id {prefix} pero no se puede leer; no se cuenta en el inventario.',
                })
            continue
        _pref, n, canon, exact = parsed
        nums.append(n)
        seen[canon] = seen.get(canon, 0) + 1
        if not exact and raw_id not in avisados:
            avisados.add(raw_id)
            warnings.append({
                'raw': raw_id, 'prefix': prefix, 'normalizedTo': canon,
                'issue': f'"{raw_id}" no tiene el formato canonico; se leyo como {canon}.',
            })

    duplicates = [k for k, v in seen.items() if v > 1]
    nums_sorted = sorted(set(nums))

    gaps: list[str] = []
    if nums_sorted:
        for expected in range(1, nums_sorted[-1] + 1):
            if expected not in nums_sorted:
                gaps.append(f"{prefix}-{expected:03d}")

    last = nums_sorted[-1] if nums_sorted else 0
    next_num = last + 1

    # Reconstruir existing en orden
    existing = [f"{prefix}-{n:03d}" for n in nums_sorted]

    return {
        'existing':   existing,
        'count':      len(existing),
        'lastNum':    last,
        'nextId':     f"{prefix}-{next_num:03d}",
        'gaps':       gaps,
        'duplicates': duplicates,
        'warnings':   warnings,
    }


# ── Extracción de referencias cruzadas (qué URS cita cada RA / TC) ───────────

def _ra_urs_links(ra_doc: dict) -> dict[str, list[str]]:
    """RA-ID → [URS-IDs que cita]"""
    links: dict[str, list[str]] = {}
    for sec in ra_doc.get('secciones', []):
        for fila in sec.get('filas', []):
            if isinstance(fila, dict):
                ra_id = str(fila.get('id', '')).strip()
                urs_raw = str(fila.get('urs', fila.get('ursVinculados', '')))
            elif isinstance(fila, list) and len(fila) >= 2:
                ra_id = _cell(fila[0])
                urs_raw = _cell(fila[1])
            else:
                continue
            if not _RA_RE.match(ra_id):
                continue
            refs = [u.strip() for u in re.split(r'[|,;/\s]+', urs_raw)
                    if (_URS_RE.match(u.strip()) or _URS_NF_RE.match(u.strip()))]
            links[ra_id] = refs
    return links


def _tc_links(doc: dict) -> list[dict]:
    """Lista de {tcId, ursVinculados, raVinculado} por TC en protocolos."""
    tcs = []
    for sec in doc.get('secciones', []):
        for tc in sec.get('tcs', []):
            tc_id = str(tc.get('tcId', '')).strip()
            parsed = _parse_id(tc_id)
            if not parsed or parsed[0] not in ('TC-IQ', 'TC-OQ', 'TC-PQ'):
                continue
            tc_id = parsed[2]
            urs_raw = tc.get('ursVinculados', tc.get('ursId', ''))
            if isinstance(urs_raw, list):
                urs_ids = [u for u in urs_raw if _URS_RE.match(str(u)) or _URS_NF_RE.match(str(u))]
            else:
                urs_ids = [u.strip() for u in re.split(r'[,;/\s]+', str(urs_raw))
                           if _URS_RE.match(u.strip()) or _URS_NF_RE.match(u.strip())]
            ra_id = str(tc.get('raVinculado', tc.get('raId', ''))).strip()
            tcs.append({'tcId': tc_id, 'ursVinculados': urs_ids, 'raVinculado': ra_id})
    return tcs


# ── Constructor del Context Pack ──────────────────────────────────────────────

def build_coherence_pack(
    documents:        dict[str, Any],
    project_id:       str = '',
    generating_for:   str = '',
) -> dict:
    """
    Entrada: dict doc_type → documento JSON (misma firma que AnalyzeRequest.documents).
    Salida: Context Pack completo para inyectar en el prompt de generación.
    """

    # Contrato de claves: se aceptan los tipos en mayuscula o minuscula ('URS' o 'urs').
    documents = {str(k).upper(): v for k, v in (documents or {}).items()}
    generating_for = str(generating_for or '').strip().upper()

    # 1. Cosechar todos los IDs por prefijo
    all_urs:   list[str] = []
    all_urs_nf: list[str] = []
    all_ra:    list[str] = []
    all_tc_iq: list[str] = []
    all_tc_oq: list[str] = []
    all_tc_pq: list[str] = []
    all_frs:   list[str] = []
    all_frs_if: list[str] = []
    all_comp:  list[str] = []

    ra_urs_links:   dict[str, list[str]] = {}
    all_tc_details: list[dict] = []

    # Deduplicar TCs cross-documento: el mismo TC-OQ-001 en POQ e IOQ es esperado,
    # no es un duplicado real. Solo contar cada tcId una vez en el inventario.
    _seen_iq: set[str] = set()
    _seen_oq: set[str] = set()
    _seen_pq: set[str] = set()

    DOC_ORDER = ('URS', 'FRS', 'HLRA', 'RA', 'IRA',
                 'PIQ', 'POQ', 'PPQ', 'IOQ',
                 'MTR', 'VSR', 'ROQ')

    # Documentos donde aparece cada id leido (tal cual esta escrito y en forma canonica),
    # para decir en que documento esta cada problema.
    origen: dict[str, set] = {}
    exactos: set[str] = set()   # ids que aparecen escritos en formato canonico

    for doc_type in DOC_ORDER:
        doc = documents.get(doc_type)
        if not doc or not isinstance(doc, dict):
            continue

        if doc_type == 'URS':
            ids_doc = _ids_urs(doc)
            for v in ids_doc:
                (all_urs_nf if _family(v) == 'URS-NF' else all_urs).append(v)

        elif doc_type == 'FRS':
            ids_doc = _ids_frs(doc)
            for v in ids_doc:
                (all_frs_if if _family(v) == 'FRS-IF' else all_frs).append(v)

        elif doc_type in ('HLRA', 'RA'):
            ids_doc = _ids_ra(doc)
            all_ra.extend(ids_doc)
            ra_urs_links.update(_ra_urs_links(doc))

        elif doc_type == 'IRA':
            ids_doc = _ids_comp(doc)
            all_comp.extend(ids_doc)

        elif doc_type in ('PIQ', 'POQ', 'PPQ', 'IOQ'):
            tcs = ids_doc = _ids_tc(doc)
            for v in tcs:
                fam = _family(v)
                clave = (_parse_id(v) or (None, None, v))[2]   # id canonico (o el texto, si no se puede leer)
                if fam == 'TC-IQ' and clave not in _seen_iq:
                    all_tc_iq.append(v); _seen_iq.add(clave)
                elif fam == 'TC-OQ' and clave not in _seen_oq:
                    all_tc_oq.append(v); _seen_oq.add(clave)
                elif fam == 'TC-PQ' and clave not in _seen_pq:
                    all_tc_pq.append(v); _seen_pq.add(clave)
            all_tc_details.extend(_tc_links(doc))

        else:
            ids_doc = []

        for v in ids_doc:
            origen.setdefault(v, set()).add(doc_type)
            p = _parse_id(v)
            if p:
                origen.setdefault(p[2], set()).add(doc_type)
                if p[3]:
                    exactos.add(v)

    # 2. Analizar secuencias (detectar gaps, duplicados, próximo ID)
    seq_urs    = _analyze_sequence('URS',    all_urs)
    seq_urs_nf = _analyze_sequence('URS-NF', all_urs_nf)
    seq_ra     = _analyze_sequence('RA',     all_ra)
    seq_tc_iq  = _analyze_sequence('TC-IQ',  all_tc_iq)
    seq_tc_oq  = _analyze_sequence('TC-OQ',  all_tc_oq)
    seq_tc_pq  = _analyze_sequence('TC-PQ',  all_tc_pq)
    seq_frs    = _analyze_sequence('FRS',    all_frs)
    seq_frs_if = _analyze_sequence('FRS-IF', all_frs_if)
    seq_comp   = _analyze_sequence('COMP',   all_comp)

    id_warnings: list[dict] = [
        w for seq in (seq_urs, seq_urs_nf, seq_ra, seq_tc_iq, seq_tc_oq, seq_tc_pq, seq_frs, seq_frs_if, seq_comp)
        for w in seq['warnings']
    ]

    # Ids mal formados o duplicados: frenan la generacion del documento siguiente hasta corregirlos.
    blocking: list[dict] = []
    for w in id_warnings:
        sug = w['normalizedTo']
        if sug in exactos and sug != w['raw']:
            sug = None   # ya existe ese id escrito bien: no se puede deducir cual corresponde
        blocking.append({
            'tipo': 'id_mal_formado',
            'documento': ', '.join(sorted(origen.get(w['raw'], ()))),
            'valor': w['raw'],
            'sugerencia': sug,
        })
    for seq in (seq_urs, seq_urs_nf, seq_ra, seq_tc_iq, seq_tc_oq, seq_tc_pq, seq_frs, seq_frs_if, seq_comp):
        for dup in seq['duplicates']:
            blocking.append({
                'tipo': 'id_duplicado',
                'documento': ', '.join(sorted(origen.get(dup, ()))),
                'valor': dup,
                'sugerencia': None,
            })

    # Riesgos del RA con S, P o D fuera del rango de la escala declarada (document.escalaRiesgo).
    # Lo mismo para IRA, HLRA y EVRA: la escala es una sola (riesgo.py).
    from .tracer import _extract_ra_risks
    ra_doc = documents.get('RA')
    if isinstance(ra_doc, dict) and ra_doc:
        blocking.extend(riesgos_fuera_de_escala(ra_doc, _extract_ra_risks(ra_doc), 'RA'))
    ira_doc = documents.get('IRA')
    if isinstance(ira_doc, dict) and ira_doc:
        blocking.extend(riesgos_fuera_de_escala(ira_doc, componentes_ira(ira_doc), 'IRA'))
    hlra_doc = documents.get('HLRA')
    if isinstance(hlra_doc, dict) and hlra_doc:
        hl = leer_hlra(hlra_doc)
        if hl['fueraDeRango']:
            blocking.extend(riesgos_fuera_de_escala({}, {'IRO': hl}, 'HLRA'))
    evra_doc = documents.get('EVRA')
    if isinstance(evra_doc, dict) and evra_doc:
        blocking.extend(riesgos_fuera_de_escala(evra_doc, riesgos_evra(evra_doc), 'EVRA'))

    # Escala declarada por cada documento que evalua riesgo (los protocolos declaran la del documento de origen).
    risk_scales = {t: escala_de_documento(documents[t])[0] for t in ('RA', 'IRA', 'HLRA', 'EVRA')
                   if isinstance(documents.get(t), dict) and documents.get(t)}

    # 3. Calcular cobertura de URS
    urs_with_iq:  set[str] = set()
    urs_with_oq:  set[str] = set()
    urs_with_pq:  set[str] = set()
    ra_with_tc:   set[str] = set()

    for tc in all_tc_details:
        for urs_id in tc['ursVinculados']:
            if _TC_IQ_RE.match(tc['tcId']):  urs_with_iq.add(urs_id)
            elif _TC_OQ_RE.match(tc['tcId']): urs_with_oq.add(urs_id)
            elif _TC_PQ_RE.match(tc['tcId']): urs_with_pq.add(urs_id)
        if tc['raVinculado'] and _RA_RE.match(tc['raVinculado']):
            ra_with_tc.add(tc['raVinculado'])

    all_urs_ids = seq_urs['existing'] + seq_urs_nf['existing']
    all_ra_ids  = seq_ra['existing']

    urs_without_iq = [u for u in all_urs_ids if u not in urs_with_iq]
    urs_without_oq = [u for u in all_urs_ids if u not in urs_with_oq]
    urs_without_pq = [u for u in all_urs_ids if u not in urs_with_pq]
    ra_without_tc  = [r for r in all_ra_ids  if r not in ra_with_tc]

    # 4. Detectar referencias cruzadas inválidas en TCs existentes
    reference_errors: list[dict] = []
    for tc in all_tc_details:
        for urs_id in tc['ursVinculados']:
            if urs_id not in all_urs_ids:
                reference_errors.append({
                    'tcId':  tc['tcId'],
                    'issue': f"Referencia a {urs_id} que NO existe en el URS",
                    'severity': 'CRITICO',
                })
        ra_id = tc['raVinculado']
        if ra_id and _RA_RE.match(ra_id) and ra_id not in all_ra_ids:
            reference_errors.append({
                'tcId':  tc['tcId'],
                'issue': f"Referencia a {ra_id} que NO existe en el RA",
                'severity': 'CRITICO',
            })

    # 5. Detectar RA con referencias URS inválidas
    for ra_id, urs_refs in ra_urs_links.items():
        for urs_id in urs_refs:
            if urs_id not in all_urs_ids:
                reference_errors.append({
                    'raId':  ra_id,
                    'issue': f"Referencia a {urs_id} que NO existe en el URS",
                    'severity': 'CRITICO',
                })

    # 6. Recopilar todos los gaps de secuencia
    sequence_gaps: list[dict] = []
    for name, seq in [
        ('URS', seq_urs), ('URS-NF', seq_urs_nf), ('RA', seq_ra),
        ('TC-IQ', seq_tc_iq), ('TC-OQ', seq_tc_oq), ('TC-PQ', seq_tc_pq),
        ('FRS', seq_frs), ('FRS-IF', seq_frs_if),
    ]:
        if seq['gaps']:
            sequence_gaps.append({
                'prefix':  name,
                'missing': seq['gaps'],
                'severity': 'CRITICO',
                'detail': (
                    f"Secuencia {name} tiene saltos: faltan {seq['gaps']}. "
                    "Un auditor GxP marcará esto como NC."
                ),
            })
        if seq['duplicates']:
            sequence_gaps.append({
                'prefix':    name,
                'duplicates': seq['duplicates'],
                'severity':  'CRITICO',
                'detail':    f"IDs duplicados en {name}: {seq['duplicates']}",
            })

    # 7. Armar constraints de generación por tipo de documento
    generating_constraints = _constraints_for(
        generating_for,
        seq_urs, seq_urs_nf, seq_ra,
        seq_tc_iq, seq_tc_oq, seq_tc_pq,
        seq_frs, seq_frs_if,
        all_urs_ids, all_ra_ids,
    )

    # Sin ningun documento de los tipos que aportan ids, los inventarios vacios significan
    # "no hay datos", no "la secuencia esta completa".
    no_data = not any(isinstance(documents.get(t), dict) and documents.get(t) for t in DOC_ORDER)

    pack = {
        'projectId':        project_id,
        'generatingFor':    generating_for,
        'noData':           no_data,
        'idInventory': {
            'URS':    seq_urs,
            'URS-NF': seq_urs_nf,
            'RA':     seq_ra,
            'TC-IQ':  seq_tc_iq,
            'TC-OQ':  seq_tc_oq,
            'TC-PQ':  seq_tc_pq,
            'FRS':    seq_frs,
            'FRS-IF': seq_frs_if,
            'COMP':   seq_comp,
        },
        'validReferenceIds': {
            'allUrsIds':    all_urs_ids,
            'allRaIds':     all_ra_ids,
            'allFrsIds':    seq_frs['existing'] + seq_frs_if['existing'],
            'raUrsLinks':   ra_urs_links,
        },
        'coverage': {
            'ursWithIQ':    sorted(urs_with_iq),
            'ursWithoutIQ': urs_without_iq,
            'ursWithOQ':    sorted(urs_with_oq),
            'ursWithoutOQ': urs_without_oq,
            'ursWithPQ':    sorted(urs_with_pq),
            'ursWithoutPQ': urs_without_pq,
            'raWithTc':     sorted(ra_with_tc),
            'raWithoutTc':  ra_without_tc,
        },
        'sequenceGaps':      sequence_gaps,
        'referenceErrors':   reference_errors,
        'idWarnings':        id_warnings,
        'blockingIssues':    blocking,
        'generationConstraints': generating_constraints,
        'isClean': not sequence_gaps and not reference_errors and not blocking,
    }
    pack['riskScales'] = risk_scales
    # Documento que se va a generar -> escala que debe declarar en document.escalaRiesgo.
    origen_escala = {'PIQ': 'IRA', 'IIQ': 'IRA', 'RIQ': 'IRA', 'POQ': 'RA', 'IOQ': 'RA', 'ROQ': 'RA',
                     'PPQ': 'RA', 'IPQ': 'RA', 'RPQ': 'RA'}
    if generating_for in ('RA', 'IRA', 'HLRA', 'EVRA'):
        pack['generationConstraints']['escalaRiesgo'] = 'v2'      # documento nuevo: siempre v2
    elif generating_for in origen_escala and origen_escala[generating_for] in risk_scales:
        pack['generationConstraints']['escalaRiesgo'] = risk_scales[origen_escala[generating_for]]
    if no_data:
        pack['note'] = ('Sin datos: no se recibio ningun documento de los tipos que aportan ids '
                        f'({", ".join(DOC_ORDER)}). Los inventarios estan vacios porque no hay '
                        'informacion, no porque las secuencias esten completas.')
    return pack


# Fase de calificacion de cada tipo de documento que lleva casos de prueba (protocolo, informe de
# ejecucion o reporte de liberacion). Tabla explicita: no se deduce por subcadenas del nombre.
_FASE_POR_TIPO = {
    'PIQ': 'IQ', 'IIQ': 'IQ', 'RIQ': 'IQ',
    'POQ': 'OQ', 'IOQ': 'OQ', 'ROQ': 'OQ',
    'PPQ': 'PQ', 'IPQ': 'PQ', 'RPQ': 'PQ',
}
_FOCO_POR_FASE = {
    'IQ': 'Verificar instalación física: hardware, software, infraestructura, accesos',
    'OQ': 'Verificar funcionamiento operacional: funcionalidades, flujos, alertas, cálculos',
    'PQ': 'Verificar rendimiento en condiciones reales de producción',
}


def _constraints_for(
    doc_type: str,
    seq_urs, seq_urs_nf, seq_ra,
    seq_tc_iq, seq_tc_oq, seq_tc_pq,
    seq_frs, seq_frs_if,
    all_urs_ids: list[str],
    all_ra_ids:  list[str],
) -> dict:
    """Reglas específicas para cada tipo de documento a generar."""

    base = {
        'absoluteRules': [
            "Todos los IDs deben ser secuenciales sin saltos. Si el último es X-005, el siguiente es X-006.",
            "Solo se pueden referenciar IDs que existen en 'validReferenceIds'.",
            "Cada TC debe vincular ≥ 1 URS ID existente y ≥ 1 RA ID existente.",
            "No inventar IDs que no estén asignados por este Context Pack.",
            "El texto de los TCs debe ser 100% coherente con la descripción del URS vinculado.",
        ],
    }

    doc_type = str(doc_type or '').strip().upper()
    fase = _FASE_POR_TIPO.get(doc_type)
    if fase:
        seq = {'IQ': seq_tc_iq, 'OQ': seq_tc_oq, 'PQ': seq_tc_pq}[fase]
        prefijo = f'TC-{fase}'
        base.update({
            'nextTcId':      seq['nextId'],
            'lastTcId':      f"{prefijo}-{seq['lastNum']:03d}" if seq['lastNum'] else None,
            'tcPrefix':      prefijo,
            'ursIdsToUse':   all_urs_ids,
            'raIdsToUse':    all_ra_ids,
            'focusOn':       _FOCO_POR_FASE[fase],
        })
    elif doc_type == 'RA':
        base.update({
            'nextRaId':    seq_ra['nextId'],
            'ursIdsToUse': all_urs_ids,
            'focusOn':     'Cada riesgo debe vincularse a ≥ 1 URS ID existente',
        })
    elif doc_type == 'URS':
        base.update({
            'nextUrsId':   seq_urs['nextId'],
            'nextUrsNfId': seq_urs_nf['nextId'],
            'nextUrNfId':  seq_urs_nf['nextId'],   # nombre historico (errata); se mantiene por compatibilidad
            'focusOn':     'Requisitos funcionales (URS-NNN) y no funcionales (URS-NF-NNN)',
        })
    elif doc_type == 'FRS':
        base.update({
            'nextFrsId':    seq_frs['nextId'],
            'nextFrsIfId':  seq_frs_if['nextId'],
            'ursIdsToUse':  all_urs_ids,
            'focusOn':      'Cada requisito FRS debe trazar a ≥ 1 URS existente en columna "URS Origen"',
        })
    elif doc_type == 'MTR':
        base.update({
            'ursIdsToUse': all_urs_ids,
            'raIdsToUse':  all_ra_ids,
            'focusOn':     'La MTR es la fuente canónica GxP. Cada fila = un URS. Completar tcIQ, tcOQ, tcPQ con IDs existentes',
        })

    return base
