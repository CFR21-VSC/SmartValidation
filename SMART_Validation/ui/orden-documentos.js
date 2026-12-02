// Orden canonico de los documentos del ciclo de validacion (modulo puro, sin DOM).
// Referencia: PHASE_ORDER de js/validation-suite/core/book-builder.js (el orden del libro).

export const ORDEN_CICLO = [
  'HLRA', 'VP', 'URS', 'FRS', 'DS',
  'RA', 'IRA', 'RRM', 'MTR',
  'PIQ', 'IIQ', 'RIQ',
  'POQ', 'IOQ', 'NCR', 'ROQ',
  'PPQ', 'IPQ', 'RPQ',
  'VSR',
];

export const ORDEN_ANEXOS = ['AEX', 'EVRA', 'EVPROT', 'EVIR'];

const ORDEN_TOTAL = ORDEN_CICLO.concat(ORDEN_ANEXOS);

// Compara dos tipos: primero el ciclo, luego los anexos y, al final, los desconocidos (alfabeticos entre si).
export function compararTipos(a, b) {
  const x = String(a == null ? '' : a).toUpperCase();
  const y = String(b == null ? '' : b).toUpperCase();
  const ia = ORDEN_TOTAL.indexOf(x);
  const ib = ORDEN_TOTAL.indexOf(y);
  if (ia >= 0 && ib >= 0) return ia - ib;
  if (ia >= 0) return -1;
  if (ib >= 0) return 1;
  return x < y ? -1 : x > y ? 1 : 0;
}
