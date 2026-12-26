// Rutas del marco por hash. Funciones puras: sin DOM.
export const SECCIONES_PROYECTO = ['ficha', 'mapa', 'redactar', 'resumen', 'documentos', 'ejecucion', 'reporte', 'trazabilidad', 'libro', 'accesos', 'auditoria'];
// Documentos que se pueden redactar (los mismos tipos del servidor): lo que va en `?doc=` de la sección «redactar».
export const TIPOS_REDACTAR = ['URS', 'FRS', 'DS', 'RA', 'HLRA', 'IRA', 'VP'];
export const SECCIONES_ADMIN = ['usuarios', 'auditoria', 'auditoria-local', 'configuracion'];

// Codigo de un proceso del mapa (PR1, PR2...): el hash lleva siempre el codigo, nunca el nombre.
const RE_PROCESO = /^PR[1-9][0-9]{0,2}$/;

function decodificar(texto) {
  try { return decodeURIComponent(texto); } catch (_) { return null; }
}

// Documento pedido en el enlace (#proyecto/<id>/documentos?doc=<codigo>): texto corto y legible, o null.
function leerDoc(consulta) {
  try {
    const v = new URLSearchParams(consulta).get('doc');
    return v && v.trim() && v.length <= 80 ? v.trim() : null;
  } catch (_) { return null; }
}

export function parseRoute(hash) {
  const crudo = String(hash || '').replace(/^#/, '');
  const corte = crudo.indexOf('?');
  const consulta = corte < 0 ? '' : crudo.slice(corte + 1);
  const partes = (corte < 0 ? crudo : crudo.slice(0, corte)).split('/');
  const vista = partes[0];
  if (vista === 'proyectos') {
    if (partes[1] === 'gestionar') return { vista: 'gestionar' };
    return { vista: 'proyectos' };
  }
  if (vista === 'proyecto') {
    const id = partes[1] ? decodificar(partes[1]) : null;
    if (!id) return { vista: 'proyectos' };
    // 'redactor-urs' es el nombre de antes de la pantalla «Redactar documentos»: abre esa pantalla con el URS elegido.
    if (partes[2] === 'redactor-urs') return { vista: 'proyecto', proyectoId: id, seccion: 'redactar', doc: 'URS' };
    const seccion = SECCIONES_PROYECTO.includes(partes[2]) ? partes[2] : 'ejecucion';
    let doc = seccion === 'documentos' ? leerDoc(consulta) : null;
    if (seccion === 'redactar') { doc = leerDoc(consulta); if (!TIPOS_REDACTAR.includes(doc)) doc = null; }
    if (seccion === 'mapa' && partes.length === 4 && RE_PROCESO.test(partes[3])) return { vista: 'proyecto', proyectoId: id, seccion, proceso: partes[3] };
    return doc ? { vista: 'proyecto', proyectoId: id, seccion, doc } : { vista: 'proyecto', proyectoId: id, seccion };
  }
  if (vista === 'planillas') return { vista: 'planillas' };
  if (vista === 'admin') {
    const seccion = SECCIONES_ADMIN.includes(partes[1]) ? partes[1] : 'usuarios';
    return { vista: 'admin', seccion };
  }
  return { vista: 'proyectos' };
}

export function buildHash(ruta) {
  switch (ruta && ruta.vista) {
    case 'gestionar': return '#proyectos/gestionar';
    case 'proyecto':
      return '#proyecto/' + encodeURIComponent(ruta.proyectoId) + '/' + (ruta.seccion || 'ejecucion')
        + (ruta.seccion === 'mapa' && typeof ruta.proceso === 'string' && RE_PROCESO.test(ruta.proceso) ? '/' + ruta.proceso : '')
        + (ruta.doc && (ruta.seccion === 'documentos' || ruta.seccion === 'redactar') ? '?doc=' + encodeURIComponent(ruta.doc) : '');
    case 'planillas': return '#planillas';
    case 'admin': return '#admin/' + (ruta.seccion || 'usuarios');
    default: return '#proyectos';
  }
}
