"""
Escala de riesgo unica del sistema (S x P x D).

Hay dos escalas y TODO el motor clasifica con `clasificar_riesgo`; nadie mas tiene umbrales propios.

  v1 (documentos existentes, por defecto): S, P, D de 1 a 3. Indice 1-27.
      BAJO 1-6, MEDIO 7-14, ALTO 15-27.
  v2 (documentos nuevos): S de 1 a 5, P y D de 1 a 3. Indice 1-45.
      BAJO 1-8, MEDIO 9-18, ALTO 20-45 (el 19 no se puede obtener).
      Un riesgo con S = 5 nunca queda en BAJO: como minimo MEDIO.

Todo documento que evalua riesgo (RA, IRA, HLRA, EVRA) declara su escala en `document.escalaRiesgo`
("v1" o "v2"). Sin ese campo es v1. Los analisis ya hechos (v1) no se recalculan ni se migran.

IMPORTANTE: "v1" quiere decir "la escala anterior de ESE documento". Para el RA es S x P x D de 1 a 3; el IRA,
el HLRA y el EVRA tenian calculos propios (P x G x I, IRO de seis factores, matriz Probabilidad x Severidad).
Esos calculos anteriores viven al final de este archivo, como "escalas anteriores", y solo sirven para leer
documentos ya emitidos. Los documentos v2 de los cuatro tipos usan la MISMA funcion `clasificar_riesgo`.
"""

from typing import Any

from . import identificadores as ident

ESCALAS: dict[str, dict] = {
    'v1': {
        'rangos': {'S': (1, 3), 'P': (1, 3), 'D': (1, 3)},
        'niveles': (('BAJO', 1, 6), ('MEDIO', 7, 14), ('ALTO', 15, 27)),
        's_maxima_minimo': None,
    },
    'v2': {
        'rangos': {'S': (1, 5), 'P': (1, 3), 'D': (1, 3)},
        'niveles': (('BAJO', 1, 8), ('MEDIO', 9, 18), ('ALTO', 20, 45)),
        's_maxima_minimo': 'MEDIO',   # S = 5 nunca queda en BAJO
    },
}
ESCALA_POR_DEFECTO = 'v1'

NIVELES = ('BAJO', 'MEDIO', 'ALTO')
_RANGO_NIVEL = {n: i for i, n in enumerate(NIVELES)}

# Profundidad de prueba que exige cada nivel (se expresa por NIVEL, no por numero).
PRUEBA_POR_NIVEL = {
    'ALTO':  'Exhaustiva',   # caso positivo + casos negativos + casos limite
    'MEDIO': 'Estándar',     # prueba dedicada con al menos un caso negativo
    'BAJO':  'Básica',       # cubierto por una prueba general
}
DESCRIPCION_PRUEBA = {
    'ALTO':  'caso positivo, casos negativos y casos limite',
    'MEDIO': 'prueba dedicada con al menos un caso negativo',
    'BAJO':  'cubierto por una prueba general',
}

# Textos que un TC puede traer en su campo de nivel/profundidad -> nivel de riesgo.
# CRÍTICO es un nombre heredado de documentos viejos: equivale al nivel mas alto.
_TEXTO_A_NIVEL = {
    'ALTO': 'ALTO', 'CRÍTICO': 'ALTO', 'CRITICO': 'ALTO', 'EXHAUSTIVA': 'ALTO',
    'MEDIO': 'MEDIO', 'ESTÁNDAR': 'MEDIO', 'ESTANDAR': 'MEDIO',
    'BAJO': 'BAJO', 'BÁSICA': 'BAJO', 'BASICA': 'BAJO',
}


def normalizar_escala(valor: Any) -> str | None:
    """'v1' / 'v2' (acepta mayusculas y espacios); None si no se reconoce."""
    t = str(valor or '').strip().lower()
    return t if t in ESCALAS else None


def escala_de_ra(ra_doc: dict) -> tuple[str, bool]:
    """(escala, declarada_pero_desconocida). Sin campo, v1. Lugar: document.escalaRiesgo."""
    if not isinstance(ra_doc, dict):
        return ESCALA_POR_DEFECTO, False
    bruto = None
    doc = ra_doc.get('document')
    if isinstance(doc, dict) and doc.get('escalaRiesgo') not in (None, ''):
        bruto = doc.get('escalaRiesgo')
    elif ra_doc.get('escalaRiesgo') not in (None, ''):
        bruto = ra_doc.get('escalaRiesgo')
    if bruto is None:
        return ESCALA_POR_DEFECTO, False
    esc = normalizar_escala(bruto)
    return (esc, False) if esc else (ESCALA_POR_DEFECTO, True)


def _entero(v: Any) -> int | None:
    if isinstance(v, bool):
        return None
    try:
        f = float(str(v).strip().replace(',', '.'))
    except (TypeError, ValueError):
        return None
    return int(f) if f == int(f) else None


def clasificar_riesgo(s: Any, p: Any, d: Any, escala: str = ESCALA_POR_DEFECTO) -> dict:
    """Unica funcion que convierte S, P, D en nivel.

    Devuelve {escala, S, P, D, indice, nivel, fuera_de_rango}. Si algun valor falta, no es un
    entero o esta fuera del rango de la escala, `nivel` e `indice` son None y `fuera_de_rango`
    lista cada problema (ej. "S=7 (rango 1-5)").
    """
    esc = normalizar_escala(escala) or ESCALA_POR_DEFECTO
    cfg = ESCALAS[esc]
    vals = {'S': _entero(s), 'P': _entero(p), 'D': _entero(d)}
    crudos = {'S': s, 'P': p, 'D': d}
    problemas = []
    for k, (lo, hi) in cfg['rangos'].items():
        v = vals[k]
        if v is None:
            etiqueta = 'sin valor' if crudos[k] in (None, '') else f'"{crudos[k]}" no es un numero entero'
            problemas.append(f'{k}: {etiqueta} (rango {lo}-{hi})')
        elif not lo <= v <= hi:
            problemas.append(f'{k}={v} (rango {lo}-{hi})')
    if problemas:
        return {'escala': esc, **vals, 'indice': None, 'nivel': None, 'fuera_de_rango': problemas}

    indice = vals['S'] * vals['P'] * vals['D']
    nivel = next((n for n, lo, hi in cfg['niveles'] if lo <= indice <= hi), None)
    minimo = cfg['s_maxima_minimo']
    if minimo and vals['S'] == cfg['rangos']['S'][1] and _RANGO_NIVEL[nivel] < _RANGO_NIVEL[minimo]:
        nivel = minimo
    return {'escala': esc, **vals, 'indice': indice, 'nivel': nivel, 'fuera_de_rango': []}


def nivel_de_texto(texto: Any) -> str | None:
    """Nivel de riesgo (BAJO/MEDIO/ALTO) que expresa un texto de nivel o profundidad, o None."""
    return _TEXTO_A_NIVEL.get(str(texto or '').strip().upper())


def rango_nivel(nivel: str | None) -> int:
    return _RANGO_NIVEL.get(nivel or '', -1)


def riesgos_fuera_de_escala(ra_doc: dict, riesgos: dict[str, dict], documento: str = 'RA') -> list[dict]:
    """blockingIssues de tipo riesgo_fuera_de_escala para los riesgos leidos de un documento (RA, IRA, HLRA, EVRA)."""
    out = []
    for rid, r in riesgos.items():
        for prob in r.get('fueraDeRango', []):
            out.append({
                'tipo': 'riesgo_fuera_de_escala',
                'documento': documento,
                'valor': f'{rid}: {prob}',
                'sugerencia': None,
            })
    return out


# Escala de un documento cualquiera (RA, IRA, HLRA, EVRA): mismo campo, mismo criterio.
escala_de_documento = escala_de_ra


# ── Lectura de IRA, HLRA y EVRA ──────────────────────────────────────────────
# Cada lector devuelve, por elemento evaluado, el mismo diccionario que `clasificar_riesgo` mas
# `fueraDeRango` (lista), `escala` y los datos propios del documento.

def _res(c: dict, escala: str, **extra) -> dict:
    return {'escala': escala, 'S': c.get('S'), 'P': c.get('P'), 'D': c.get('D'),
            'indice': c['indice'], 'nivel': c['nivel'], 'fueraDeRango': c['fuera_de_rango'], **extra}


def componentes_ira(ira_doc: dict) -> dict[str, dict]:
    """{ compId: {escala, indice, nivel, S, P, D, fueraDeRango} } de la matriz de componentes del IRA.

    v2: la fila trae S, P, D y se clasifica con `clasificar_riesgo`.
    v1 (sin escalaRiesgo): la fila trae P, G, I (escala anterior del IRA).
    """
    escala, _ = escala_de_documento(ira_doc)
    out: dict[str, dict] = {}
    for sec in (ira_doc or {}).get('secciones', []):
        if sec.get('tipo') != 'tabla-componentes-ira':
            continue
        for fila in sec.get('filas', []):
            if not isinstance(fila, dict) or fila.get('subheader') is not None:
                continue
            cid = str(fila.get('id', '')).strip()
            if not ident.normalizar_texto(cid).startswith('COMP-'):   # prefijo, como hasta ahora (COMP-SW-01 se lee)
                continue
            if escala == 'v2':
                out[cid] = _res(clasificar_riesgo(fila.get('S'), fila.get('P'), fila.get('D'), 'v2'), 'v2')
            else:
                out[cid] = _ira_v1(fila.get('P'), fila.get('G'), fila.get('I'))
    return out


def leer_hlra(hlra_doc: dict) -> dict:
    """Resultado del analisis de criticidad del HLRA: {escala, indice, nivel, S, P, D, fueraDeRango, declarado}.

    v2: la seccion `formula-rai` trae tres factores con var S, P, D (los factores descriptivos van aparte,
    en `entradas`, y no se multiplican). v1: producto de todos los `factores[].valor` (IRO anterior).
    `declarado` es el nivel escrito en la seccion `box-resultado-rai` (o None).
    """
    escala, _ = escala_de_documento(hlra_doc)
    factores = None
    declarado = None
    for sec in (hlra_doc or {}).get('secciones', []):
        if factores is None and isinstance(sec.get('factores'), list) and sec.get('factores'):
            factores = sec['factores']
        if sec.get('tipo') == 'box-resultado-rai' and declarado is None:
            declarado = str(sec.get('nivel') or '').strip() or None
    if factores is None:
        return {'escala': escala, 'indice': None, 'nivel': None, 'S': None, 'P': None, 'D': None,
                'fueraDeRango': [], 'declarado': declarado, 'hayFactores': False}
    if escala == 'v2':
        por_var = {str(f.get('var', '')).strip().upper(): f.get('valor') for f in factores if isinstance(f, dict)}
        r = _res(clasificar_riesgo(por_var.get('S'), por_var.get('P'), por_var.get('D'), 'v2'), 'v2')
    else:
        r = _iro_v1([f.get('valor') for f in factores if isinstance(f, dict) and 'valor' in f])
    r['declarado'] = declarado
    r['hayFactores'] = True
    return r


def riesgos_evra(evra_doc: dict) -> dict[str, dict]:
    """{ riesgoId: {inherente: {...}, residual: {...}|None, escala, fueraDeRango, declarado*} } del EVRA.

    v2: severidad (1-5), probabilidad y detectabilidad (1-3); el residual repite la severidad (no se reduce
    con controles) y trae probabilidadResidual y detectabilidadResidual. v1: matriz Probabilidad x Severidad.
    """
    escala, _ = escala_de_documento(evra_doc)
    out: dict[str, dict] = {}
    for sec in (evra_doc or {}).get('secciones', []):
        if sec.get('tipo') != 'tabla-riesgos':
            continue
        for r in sec.get('riesgos', []):
            if not isinstance(r, dict):
                continue
            rid = str(r.get('id', '')).strip()
            if not rid:
                continue
            if escala == 'v2':
                inh = _res(clasificar_riesgo(r.get('severidad'), r.get('probabilidad'), r.get('detectabilidad'), 'v2'), 'v2')
                res = None
                if r.get('probabilidadResidual') not in (None, '') or r.get('detectabilidadResidual') not in (None, ''):
                    res = _res(clasificar_riesgo(r.get('severidad'),
                                                 r.get('probabilidadResidual', r.get('probabilidad')),
                                                 r.get('detectabilidadResidual', r.get('detectabilidad')), 'v2'), 'v2')
                falta = list(inh['fueraDeRango']) + [f'residual: {p}' for p in (res['fueraDeRango'] if res else [])]
            else:
                inh = _evra_v1(r.get('probabilidad'), r.get('severidad'))
                res = None
                falta = list(inh['fueraDeRango'])
            out[rid] = {'escala': escala, 'inherente': inh, 'residual': res, 'fueraDeRango': falta,
                        'declaradoInherente': r.get('riesgoInherente'), 'declaradoResidual': r.get('riesgoResidual'),
                        'P': r.get('probabilidad'), 'Pres': r.get('probabilidadResidual'),
                        'D': r.get('detectabilidad'), 'Dres': r.get('detectabilidadResidual')}
    return out


def nivel_declarado(texto: Any) -> str | None:
    """Nivel (BAJO/MEDIO/ALTO) que expresa un texto declarado; 'Bajo-Medio' (IRO anterior) se lee como MEDIO."""
    t = str(texto or '').strip().upper().replace('_', '-')
    if t in ('BAJO-MEDIO', 'BAJO / MEDIO'):
        return 'MEDIO'
    return t if t in NIVELES else None


# ── Escalas anteriores (v1) de IRA, HLRA y EVRA ──────────────────────────────
# SOLO para leer documentos ya emitidos (sin `escalaRiesgo`). No se usan en documentos nuevos y no se
# deben copiar a otro lado: cualquier lectura de riesgo de un documento v1 pasa por estas tres funciones.

def _ira_v1(p: Any, g: Any, i: Any) -> dict:
    """IRA anterior: P (proceso GxP) x G (gravedad de fallo) x I (integridad de datos), 1-3 cada uno.
    BAJO 1-4, MEDIO 5-8, ALTO 9-27."""
    vals = {'P': _entero(p), 'G': _entero(g), 'I': _entero(i)}
    problemas = []
    for k, v in vals.items():
        if v is None:
            problemas.append(f'{k}: sin valor o no es un numero entero (rango 1-3)')
        elif not 1 <= v <= 3:
            problemas.append(f'{k}={v} (rango 1-3)')
    if problemas:
        return {'escala': 'v1', **vals, 'indice': None, 'nivel': None, 'fueraDeRango': problemas}
    n = vals['P'] * vals['G'] * vals['I']
    return {'escala': 'v1', **vals, 'indice': n, 'fueraDeRango': [],
            'nivel': 'BAJO' if n <= 4 else 'MEDIO' if n <= 8 else 'ALTO'}


def _iro_v1(valores: list) -> dict:
    """HLRA anterior: IRO = producto de los seis factores (P, G, D, I, PR, S), 1-3 cada uno.
    BAJO 1-50, BAJO-MEDIO o MEDIO 51-200 (se lee como MEDIO), ALTO 201-486."""
    ints = [_entero(v) for v in valores]
    problemas = []
    for n, (v, bruto) in enumerate(zip(ints, valores), start=1):
        if v is None:
            problemas.append(f'factor {n}: sin valor o no es un numero entero (rango 1-3)')
        elif not 1 <= v <= 3:
            problemas.append(f'factor {n}={v} (rango 1-3)')
    if not ints or any(v is None for v in ints):
        return {'escala': 'v1', 'indice': None, 'nivel': None, 'S': None, 'P': None, 'D': None, 'fueraDeRango': problemas}
    n = 1
    for v in ints:
        n *= v
    nivel = None if problemas else ('BAJO' if n <= 50 else 'MEDIO' if n <= 200 else 'ALTO')
    return {'escala': 'v1', 'indice': n, 'nivel': nivel, 'S': None, 'P': None, 'D': None, 'fueraDeRango': problemas}


_MATRIZ_EVRA_V1 = {   # (probabilidad, severidad) -> riesgo
    ('ALTA', 'BAJA'): 'MEDIO', ('ALTA', 'MEDIA'): 'ALTO', ('ALTA', 'ALTA'): 'ALTO',
    ('MEDIA', 'BAJA'): 'BAJO', ('MEDIA', 'MEDIA'): 'MEDIO', ('MEDIA', 'ALTA'): 'ALTO',
    ('BAJA', 'BAJA'): 'BAJO', ('BAJA', 'MEDIA'): 'BAJO', ('BAJA', 'ALTA'): 'MEDIO',
}


def _evra_v1(prob: Any, sev: Any) -> dict:
    """EVRA anterior: matriz Probabilidad x Severidad de tres valores (Baja, Media, Alta)."""
    p, s = str(prob or '').strip().upper(), str(sev or '').strip().upper()
    problemas = [f'{k}: "{v}" no es Baja, Media ni Alta' for k, v in (('probabilidad', p), ('severidad', s))
                 if v not in ('BAJA', 'MEDIA', 'ALTA')]
    if problemas:
        return {'escala': 'v1', 'S': None, 'P': None, 'D': None, 'indice': None, 'nivel': None, 'fueraDeRango': problemas}
    return {'escala': 'v1', 'S': None, 'P': None, 'D': None, 'indice': None,
            'nivel': _MATRIZ_EVRA_V1[(p, s)], 'fueraDeRango': []}
