// Ciclo de validacion: etapas y avance a partir de doc_status ({TIPO: estado}). Modulo puro, sin DOM.
export const ETAPAS = [
  { nombre: 'Planificación', docs: ['HLRA', 'VP'] },
  { nombre: 'Requisitos y riesgo', docs: ['URS', 'FRS', 'DS', 'RA', 'IRA', 'RRM', 'MTR'] },
  { nombre: 'IQ', docs: ['PIQ', 'IIQ', 'RIQ'] },
  { nombre: 'OQ y PQ', docs: ['POQ', 'IOQ', 'ROQ', 'PPQ', 'IPQ', 'RPQ'] },
  { nombre: 'Cierre', docs: ['NCR', 'VSR'] }
];

const APROBADO = 'approved';

// firma (opcional): respuesta de GET /api/projects/{id}/firma-status = { disponible, documentos: {TIPO: {estado}} }.
//  - firma con disponible:true: un documento cuenta como aprobado SOLO si Firmas lo afirma (estado 'aprobado').
//  - firma con disponible:false: Firmas no respondio; no se afirma ninguna aprobacion y se agrega sinDatoFirmas.
//  - sin firma: comportamiento anterior (estado local del documento).
export function avanceCiclo(docStatus, firma) {
  const estados = {};
  if (docStatus && typeof docStatus === 'object') {
    // El personal (PEOPLE) es un registro derivado: no se firma, asi que nunca cuenta como documento ni como pendiente.
    for (const [tipo, estado] of Object.entries(docStatus)) {
      if (String(tipo).toUpperCase() !== 'PEOPLE') estados[String(tipo).toUpperCase()] = estado;
    }
  }
  const hayFirma = !!firma && typeof firma === 'object';
  const conDato = hayFirma && firma.disponible === true;
  const sinDatoFirmas = hayFirma && !conDato;
  const deFirma = {};
  if (conDato && firma.documentos && typeof firma.documentos === 'object') {
    for (const [tipo, d] of Object.entries(firma.documentos)) deFirma[String(tipo).toUpperCase()] = d;
  }
  const aprobado = (t) => {
    if (conDato) return !!deFirma[t] && deFirma[t].estado === 'aprobado';
    if (sinDatoFirmas) return false;
    return estados[t] === APROBADO;
  };
  const tipos = Object.keys(estados);
  const presentes = tipos.length;
  const aprobados = tipos.filter(aprobado).length;
  const etapas = ETAPAS.map((etapa) => {
    const mios = etapa.docs.filter((d) => d in estados);
    let estado = 'pendiente';
    if (mios.length) estado = mios.every(aprobado) ? 'completa' : 'en-curso';
    return { nombre: etapa.nombre, estado };
  });
  // Sin datos de Firmas se informa solo lo que se puede afirmar: cuantos documentos hay.
  let texto = 'Sin documentos';
  if (presentes && (conDato || (!sinDatoFirmas && aprobados))) texto = aprobados + ' de ' + presentes + ' documentos aprobados';
  else if (presentes) texto = presentes === 1 ? '1 documento generado' : presentes + ' documentos generados';
  const r = { etapas, aprobados, presentes, texto };
  if (sinDatoFirmas) r.sinDatoFirmas = true;
  return r;
}
