// Datos de la pantalla Documentos y del Resumen: nombres de tipo, estado legible y agrupaciones.
// Modulo puro: sin DOM y sin importaciones del navegador.
import { ORDEN_CICLO, compararTipos } from './orden-documentos.js';

export const NOMBRES_TIPO = {
  HLRA: 'Evaluación de riesgo de alto nivel',
  VP: 'Plan de validación',
  URS: 'Especificación de requisitos de usuario',
  FRS: 'Especificación de requisitos funcionales',
  DS: 'Especificación de diseño',
  RA: 'Análisis de riesgos',
  IRA: 'Análisis de riesgos de infraestructura',
  RRM: 'Matriz de requerimientos regulatorios',
  MTR: 'Matriz maestra de trazabilidad',
  PIQ: 'Protocolo de calificación de instalación',
  IIQ: 'Informe de calificación de instalación',
  RIQ: 'Reporte de decisión IQ',
  POQ: 'Protocolo de calificación operacional',
  IOQ: 'Informe de calificación operacional',
  NCR: 'Reporte de no conformidades',
  ROQ: 'Reporte de decisión OQ',
  PPQ: 'Protocolo de calificación de desempeño',
  IPQ: 'Informe de calificación de desempeño',
  RPQ: 'Reporte de decisión PQ',
  VSR: 'Informe de resumen de validación',
  AEX: 'Anexo de evidencias de ejecución',
  EVRA: 'Evaluación de riesgo de planilla',
  EVPROT: 'Protocolo de validación de planilla',
  EVIR: 'Informe de validación de planilla'
};

export function nombreTipo(tipo) {
  return NOMBRES_TIPO[String(tipo == null ? '' : tipo).toUpperCase()] || '';
}

// Estados que se muestran, en el orden del filtro. El valor de "estado" de Firmas llega ya validado por el servidor.
export const ESTADOS = [
  { clave: 'borrador', texto: 'Borrador', tono: 'neutro' },
  { clave: 'revision', texto: 'En revisión', tono: 'atencion' },
  { clave: 'aprobacion', texto: 'En aprobación', tono: 'atencion' },
  { clave: 'aprobado', texto: 'Aprobado', tono: 'bien' },
  { clave: 'sin-dato', texto: 'Sin dato de Omega', tono: 'neutro' }
];
const POR_CLAVE = Object.fromEntries(ESTADOS.map((e) => [e.clave, e]));
const DESCONOCIDO = { clave: 'desconocido', texto: 'Estado no reconocido', tono: 'neutro' };
const DE_FIRMAS = { no_enviado: 'borrador', en_revision: 'revision', en_aprobacion: 'aprobacion', aprobado: 'aprobado' };

const esEntero = (n) => typeof n === 'number' && Number.isInteger(n) && n >= 0;

// doc: fila de GET /documents (con "firma"). Nunca se afirma una aprobacion sin que Firmas lo diga.
// Devuelve { clave, texto, tono, firmas } ("firmas" = "1 de 3 firmas" o null).
export function estadoDocumento(doc, firmaDisponible) {
  const f = doc && doc.firma;
  if (firmaDisponible !== true || !f || typeof f !== 'object') return { ...POR_CLAVE['sin-dato'], firmas: null };
  const clave = DE_FIRMAS[f.estado];
  const base = clave ? POR_CLAVE[clave] : DESCONOCIDO;
  let firmas = null;
  if (clave && clave !== 'borrador' && esEntero(f.signers_total) && esEntero(f.signers_signed) && f.signers_total > 0) {
    firmas = f.signers_signed + ' de ' + f.signers_total + ' firmas';
  }
  return { ...base, firmas };
}

// El registro de personal (tipo PEOPLE) se genera solo: no se firma, no se envia a Firmas y no cuenta como pendiente.
export const TIPO_PERSONAL = 'PEOPLE';
export const ROTULO_PERSONAL = 'Personal — generado automáticamente';
export function esPersonal(doc) {
  return String((doc && (doc.doc_type || doc.type)) || '').toUpperCase() === TIPO_PERSONAL;
}
export function sinPersonal(docs) {
  return (Array.isArray(docs) ? docs : []).filter((d) => !esPersonal(d));
}

export function codigoDe(doc) {
  return String((doc && (doc.code || doc.doc_type)) || '');
}

// Orden oficial (Libro de Validacion): por tipo y, dentro del tipo, por codigo.
export function ordenarDocumentos(docs) {
  return (Array.isArray(docs) ? docs.slice() : []).sort((a, b) => {
    const t = compararTipos(a.doc_type, b.doc_type);
    return t !== 0 ? t : codigoDe(a).localeCompare(codigoDe(b), 'es', { numeric: true });
  });
}

// Tipos del ciclo que todavia no tienen ningun documento, en el orden oficial.
export function tiposSinCrear(docs) {
  const hay = new Set((docs || []).map((d) => String(d.doc_type || '').toUpperCase()));
  return ORDEN_CICLO.filter((t) => !hay.has(t));
}

export function contarPorEstado(docs, firmaDisponible) {
  const cuenta = { borrador: 0, revision: 0, aprobacion: 0, aprobado: 0, 'sin-dato': 0, desconocido: 0 };
  for (const d of docs || []) cuenta[estadoDocumento(d, firmaDisponible).clave]++;
  return cuenta;
}

// Estado de un tipo del ciclo para el Resumen: sin documento, el de su unico documento, o el comun a todos;
// si los documentos del tipo estan en estados distintos, "mixto".
export function estadoDeTipo(docs, tipo, firmaDisponible) {
  const mios = (docs || []).filter((d) => String(d.doc_type || '').toUpperCase() === tipo);
  if (!mios.length) return { clave: 'sin-crear', texto: 'Sin crear', tono: 'neutro', cantidad: 0 };
  const estados = mios.map((d) => estadoDocumento(d, firmaDisponible));
  const iguales = estados.every((e) => e.clave === estados[0].clave);
  if (iguales) return { clave: estados[0].clave, texto: estados[0].texto, tono: estados[0].tono, cantidad: mios.length };
  return { clave: 'mixto', texto: 'Estados distintos', tono: 'atencion', cantidad: mios.length };
}

// Intervalo de refresco: 30 s; solo en localhost una prueba puede acortarlo con ?sv-test-refresco=ms.
export const REFRESCO_MS = 30000;
export function intervaloDeRefresco(search, hostname) {
  if (hostname !== '127.0.0.1' && hostname !== 'localhost') return REFRESCO_MS;
  const n = parseInt(new URLSearchParams(search || '').get('sv-test-refresco'), 10);
  return n >= 100 ? n : REFRESCO_MS;
}
