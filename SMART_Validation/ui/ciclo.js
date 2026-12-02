// Ciclo de validacion: etapas y avance a partir de doc_status ({TIPO: estado}). Modulo puro, sin DOM.
export const ETAPAS = [
  { nombre: 'Planificación', docs: ['HLRA', 'VP'] },
  { nombre: 'Requisitos y riesgo', docs: ['URS', 'FRS', 'DS', 'RA', 'IRA', 'RRM', 'MTR'] },
  { nombre: 'IQ', docs: ['PIQ', 'IIQ', 'RIQ'] },
  { nombre: 'OQ y PQ', docs: ['POQ', 'IOQ', 'ROQ', 'PPQ', 'IPQ', 'RPQ'] },
  { nombre: 'Cierre', docs: ['NCR', 'VSR'] }
];

const APROBADO = 'approved';

export function avanceCiclo(docStatus) {
  const estados = {};
  if (docStatus && typeof docStatus === 'object') {
    for (const [tipo, estado] of Object.entries(docStatus)) estados[String(tipo).toUpperCase()] = estado;
  }
  const tipos = Object.keys(estados);
  const presentes = tipos.length;
  const aprobados = tipos.filter((t) => estados[t] === APROBADO).length;
  const etapas = ETAPAS.map((etapa) => {
    const mios = etapa.docs.filter((d) => d in estados);
    let estado = 'pendiente';
    if (mios.length) estado = mios.every((d) => estados[d] === APROBADO) ? 'completa' : 'en-curso';
    return { nombre: etapa.nombre, estado };
  });
  // Hoy el servidor casi nunca registra "aprobado" (las aprobaciones viven en Firmas): sin aprobados se informa
  // solo lo que se puede afirmar, cuantos documentos hay.
  let texto = 'Sin documentos';
  if (presentes && aprobados) texto = aprobados + ' de ' + presentes + ' documentos aprobados';
  else if (presentes) texto = presentes === 1 ? '1 documento generado' : presentes + ' documentos generados';
  return { etapas, aprobados, presentes, texto };
}
