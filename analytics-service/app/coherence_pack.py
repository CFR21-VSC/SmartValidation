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

from typing import Any

from . import alcance as alc
from . import identificadores as ident
from .lector import leer
from .documentos import agrupar_por_tipo, sanear
from .riesgo import (
    riesgos_fuera_de_escala, componentes_ira, leer_hlra, riesgos_evra, escala_de_documento,
)


def _parse_id(raw: str):
    """(prefijo, numero, id canonico, ya_estaba_en_formato_canonico) o None si no se puede leer."""
    i = ident.identificar(raw)
    return (i.familia, i.numero, i.canonico, i.exacto) if i else None


def _family(raw: str):
    """Prefijo canonico al que pertenece un texto que parece un id (aunque este mal formado), o None."""
    p = _parse_id(raw)
    return p[0] if p else ident.parece_id(raw)


# ── Extractores de IDs por tipo de documento ─────────────────────────────────
# Leen con el esquema del tipo (lector.py). Devuelven el id tal cual esta escrito: un id mal formado se informa
# mas abajo y no se pierde. Solo cuentan los registros cuyo id es (o parece) de la familia pedida.

def _crudos(doc: dict, tipo: str, lista: str, familias: tuple) -> list[str]:
    return [r.id_crudo for r in leer(doc, tipo).registros(lista) if r.familia in familias]


def _ids_urs(doc: dict) -> list[str]:
    return _crudos(doc, 'URS', 'requisitos', ('URS', 'URS-NF'))


def _ids_ra(doc: dict, tipo: str = 'RA') -> list[str]:
    return _crudos(doc, tipo, 'riesgos', ('RA',))


def _ids_tc(doc: dict, tipo: str = 'POQ') -> list[str]:
    return _crudos(doc, tipo, 'tcs', ('TC-IQ', 'TC-OQ', 'TC-PQ'))


def _ids_frs(doc: dict) -> list[str]:
    return _crudos(doc, 'FRS', 'requisitos', ('FRS', 'FRS-IF'))


def _ids_comp(doc: dict) -> list[str]:
    return _crudos(doc, 'IRA', 'componentes', ('COMP',) + ident.FAMILIAS_COMP)


# ── Analizador de secuencias ──────────────────────────────────────────────────

def _analyze_sequence(prefix: str, raw_ids: list[str]) -> dict:
    """
    Dado un conjunto de IDs con el mismo prefijo, calcula:
    - existing: lista ordenada
    - nums: números extraídos
    - last: último número
    - nextId: próximo ID válido
    - gaps: números faltantes en la secuencia (nunca en COMP-SW/INF/SEC: la ficha no reutiliza un código borrado)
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
    if nums_sorted and prefix not in ident.FAMILIAS_COMP:
        for expected in range(1, nums_sorted[-1] + 1):
            if expected not in nums_sorted:
                gaps.append(ident.canonico(prefix, expected))

    last = nums_sorted[-1] if nums_sorted else 0
    next_num = last + 1

    # Reconstruir existing en orden
    existing = [ident.canonico(prefix, n) for n in nums_sorted]

    return {
        'existing':   existing,
        'count':      len(existing),
        'lastNum':    last,
        'nextId':     ident.canonico(prefix, next_num),
        'gaps':       gaps,
        'duplicates': duplicates,
        'warnings':   warnings,
    }


# ── Extracción de referencias cruzadas (qué URS cita cada RA / TC) ───────────

def _ra_urs_links(ra_doc: dict, tipo: str = 'RA') -> dict[str, list[str]]:
    """RA-ID → [URS-IDs que cita]"""
    links: dict[str, list[str]] = {}
    for r in leer(ra_doc, tipo).registros('riesgos'):
        if r.id is None or r.id.familia != 'RA':
            continue
        if r.forma == 'fila':
            if r.n_celdas < 2:
                continue
            urs_raw = r.texto('urs')
        else:
            urs_raw = r.valor('urs', '')
        links[r.id.canonico] = ident.leer_referencias(urs_raw, ident.FAMILIAS_URS)
    return links


def _tc_links(doc: dict, tipo: str = 'POQ') -> list[dict]:
    """Lista de {tcId, ursVinculados, raVinculado} por TC en protocolos."""
    tcs = []
    for r in leer(doc, tipo).registros('tcs'):
        if r.id is None or r.id.familia not in ('TC-IQ', 'TC-OQ', 'TC-PQ'):
            continue
        urs_ids = ident.leer_referencias(r.valor('ursVinculados', ''), ident.FAMILIAS_URS)
        ra = ident.identificar(r.texto('raVinculado'))
        ra_id = ra.canonico if ra and ra.familia == 'RA' else ''
        tcs.append({'tcId': r.id.canonico, 'ursVinculados': urs_ids, 'raVinculado': ra_id})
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
    documents = {str(k).upper(): v for k, v in sanear(documents)[0].items()}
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

    # Documentos repetidos del mismo tipo ('urs-2', 'piq-mod1'): se leen todos, el base primero.
    grupos = agrupar_por_tipo(documents)
    for doc_type, doc in [(t, d) for t in DOC_ORDER for d in grupos.get(t.lower(), [])]:

        if doc_type == 'URS':
            ids_doc = _ids_urs(doc)
            for v in ids_doc:
                (all_urs_nf if _family(v) == 'URS-NF' else all_urs).append(v)

        elif doc_type == 'FRS':
            ids_doc = _ids_frs(doc)
            for v in ids_doc:
                (all_frs_if if _family(v) == 'FRS-IF' else all_frs).append(v)

        elif doc_type in ('HLRA', 'RA'):
            ids_doc = _ids_ra(doc, doc_type)
            all_ra.extend(ids_doc)
            ra_urs_links.update(_ra_urs_links(doc, doc_type))

        elif doc_type == 'IRA':
            ids_doc = _ids_comp(doc)
            all_comp.extend(ids_doc)

        elif doc_type in ('PIQ', 'POQ', 'PPQ', 'IOQ'):
            tcs = ids_doc = _ids_tc(doc, doc_type)
            for v in tcs:
                fam = _family(v)
                clave = (_parse_id(v) or (None, None, v))[2]   # id canonico (o el texto, si no se puede leer)
                if fam == 'TC-IQ' and clave not in _seen_iq:
                    all_tc_iq.append(v); _seen_iq.add(clave)
                elif fam == 'TC-OQ' and clave not in _seen_oq:
                    all_tc_oq.append(v); _seen_oq.add(clave)
                elif fam == 'TC-PQ' and clave not in _seen_pq:
                    all_tc_pq.append(v); _seen_pq.add(clave)
            all_tc_details.extend(_tc_links(doc, doc_type))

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
    # Componentes: una secuencia por categoria, mas la heredada COMP-NNN.
    seqs_comp = {f: _analyze_sequence(f, [v for v in all_comp if _family(v) == f]) for f in ident.FAMILIAS_COMP}
    seq_comp   = _analyze_sequence('COMP', [v for v in all_comp if _family(v) not in ident.FAMILIAS_COMP])

    id_warnings: list[dict] = [
        w for seq in (seq_urs, seq_urs_nf, seq_ra, seq_tc_iq, seq_tc_oq, seq_tc_pq, seq_frs, seq_frs_if,
                      *seqs_comp.values(), seq_comp)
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
    for seq in (seq_urs, seq_urs_nf, seq_ra, seq_tc_iq, seq_tc_oq, seq_tc_pq, seq_frs, seq_frs_if,
                *seqs_comp.values(), seq_comp):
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
    for d in grupos.get('ra', []):
        blocking.extend(riesgos_fuera_de_escala(d, _extract_ra_risks(d), 'RA'))
    ira_doc = documents.get('IRA')
    for d in grupos.get('ira', []):
        blocking.extend(riesgos_fuera_de_escala(d, componentes_ira(d), 'IRA'))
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
            fase = ident.prefijo_de(tc['tcId'])
            if fase == 'TC-IQ':  urs_with_iq.add(urs_id)
            elif fase == 'TC-OQ': urs_with_oq.add(urs_id)
            elif fase == 'TC-PQ': urs_with_pq.add(urs_id)
        if tc['raVinculado']:
            ra_with_tc.add(tc['raVinculado'])

    all_urs_ids = seq_urs['existing'] + seq_urs_nf['existing']
    all_ra_ids  = seq_ra['existing']

    # Requisitos declarados fuera del alcance en el URS: siguen siendo ids validos (la secuencia no se rompe), pero no
    # se piden como «sin cobertura». Se lee solo del URS, que ya es parte de lo que lee este pack.
    fuera_alcance = sorted(alc.excluidos_de_documentos(grupos.get('urs', [])))
    urs_without_iq = [u for u in all_urs_ids if u not in urs_with_iq and u not in fuera_alcance]
    urs_without_oq = [u for u in all_urs_ids if u not in urs_with_oq and u not in fuera_alcance]
    urs_without_pq = [u for u in all_urs_ids if u not in urs_with_pq and u not in fuera_alcance]
    # Riesgos cuyos requisitos estan todos fuera del alcance: siguen siendo ids validos pero no se piden «sin caso».
    from .tracer import _extract_ra_risks as _riesgos_ra
    ra_riesgos = {}
    for d in grupos.get('ra', []):
        ra_riesgos.update(_riesgos_ra(d))
    ra_fuera = alc.riesgos_fuera_de_alcance(ra_riesgos, fuera_alcance)
    ra_without_tc  = [r for r in all_ra_ids  if r not in ra_with_tc and r not in ra_fuera]
    # Requisitos en alcance que ningun riesgo traza ni el RA excluye con motivo.
    from .tracer import exclusiones_de_ra as _exclusiones_ra, urs_con_riesgo as _urs_con_riesgo_ra
    urs_con_riesgo = {u for d in ra_riesgos.values() for u in d['ursIds']}
    urs_con_riesgo |= {u for d in grupos.get('ra', []) for u in _urs_con_riesgo_ra(d)}
    urs_excluidos_ra = {u for d in grupos.get('ra', []) for u in _exclusiones_ra(d)}
    urs_without_ra = [u for u in all_urs_ids
                      if u not in urs_con_riesgo and u not in urs_excluidos_ra and u not in fuera_alcance]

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
        if ra_id and ra_id not in all_ra_ids:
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
        ('FRS', seq_frs), ('FRS-IF', seq_frs_if), *seqs_comp.items(),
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
    if fuera_alcance:
        generating_constraints['outOfScopeUrs'] = fuera_alcance
        generating_constraints['absoluteRules'] = generating_constraints['absoluteRules'] + [
            "Los URS de 'outOfScopeUrs' estan declarados fuera del alcance: conservan su id pero no llevan TC ni cuentan para la "
            "cobertura. En la MTR marcar su fila con \"alcance\": \"fuera-del-alcance\"."]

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
            **seqs_comp,
            'COMP':   seq_comp,
        },
        'validReferenceIds': {
            'allUrsIds':    all_urs_ids,
            'allRaIds':     all_ra_ids,
            'allFrsIds':    seq_frs['existing'] + seq_frs_if['existing'],
            'raUrsLinks':   ra_urs_links,
            'outOfScopeUrsIds': fuera_alcance,
            'outOfScopeRaIds': ra_fuera,
        },
        'coverage': {
            'ursWithIQ':    sorted(urs_with_iq),
            'ursWithoutIQ': urs_without_iq,
            'ursWithOQ':    sorted(urs_with_oq),
            'ursWithoutOQ': urs_without_oq,
            'ursOutOfScope': fuera_alcance,
            'ursWithPQ':    sorted(urs_with_pq),
            'ursWithoutPQ': urs_without_pq,
            'ursWithoutRa': urs_without_ra,
            'raWithTc':     sorted(ra_with_tc),
            'raWithoutTc':  ra_without_tc,
            'raOutOfScope': ra_fuera,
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
