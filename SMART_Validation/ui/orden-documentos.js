// Orden canonico de los documentos del ciclo de validacion (modulo puro, sin DOM).
// Referencia: PHASE_ORDER de js/validation-suite/core/book-builder.js (el orden del libro).

// Etapas del ciclo, en el orden del Libro de validacion (dato unico: de aca sale ORDEN_CICLO y la pantalla Documentos).
export const ETAPAS_DOCUMENTOS = [
  { clave: 'planificacion', nombre: 'Planificación y requisitos', tipos: ['HLRA', 'VP', 'URS', 'FRS', 'DS'] },
  { clave: 'riesgos', nombre: 'Análisis de riesgos', tipos: ['RA', 'IRA', 'RRM', 'MTR'] },
  { clave: 'iq', nombre: 'Calificación de instalación', tipos: ['PIQ', 'IIQ', 'RIQ'] },
  { clave: 'oq', nombre: 'Calificación operacional', tipos: ['POQ', 'IOQ', 'NCR', 'ROQ'] },
  { clave: 'pq', nombre: 'Calificación de desempeño', tipos: ['PPQ', 'IPQ', 'RPQ'] },
  { clave: 'cierre', nombre: 'Cierre', tipos: ['VSR'] },
];

export const ORDEN_CICLO = ETAPAS_DOCUMENTOS.reduce((acc, e) => acc.concat(e.tipos), []);

// Reparte una lista de tipos por etapa (en el orden del libro); las etapas sin tipos no aparecen.
export function agruparPorEtapa(tipos) {
  const set = new Set((tipos || []).map((t) => String(t == null ? '' : t).toUpperCase()));
  return ETAPAS_DOCUMENTOS
    .map((e) => ({ clave: e.clave, nombre: e.nombre, tipos: e.tipos.filter((t) => set.has(t)) }))
    .filter((g) => g.tipos.length);
}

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
