"""
Escala de riesgo unica del sistema (S x P x D).

Hay dos escalas y TODO el motor clasifica con `clasificar_riesgo`; nadie mas tiene umbrales propios.

  v1 (documentos existentes, por defecto): S, P, D de 1 a 3. Indice 1-27.
      BAJO 1-6, MEDIO 7-14, ALTO 15-27.
  v2 (documentos nuevos): S de 1 a 5, P y D de 1 a 3. Indice 1-45.
      BAJO 1-8, MEDIO 9-18, ALTO 20-45 (el 19 no se puede obtener).
      Un riesgo con S = 5 nunca queda en BAJO: como minimo MEDIO.

El RA declara su escala en `document.escalaRiesgo` ("v1" o "v2"). Sin ese campo es v1.
Los analisis ya hechos (v1) no se recalculan ni se migran.
"""

from typing import Any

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


def riesgos_fuera_de_escala(ra_doc: dict, riesgos: dict[str, dict]) -> list[dict]:
    """blockingIssues de tipo riesgo_fuera_de_escala para los riesgos leidos del RA."""
    out = []
    for rid, r in riesgos.items():
        for prob in r.get('fueraDeRango', []):
            out.append({
                'tipo': 'riesgo_fuera_de_escala',
                'documento': 'RA',
                'valor': f'{rid}: {prob}',
                'sugerencia': None,
            })
    return out
