// Rutas del marco por hash. Funciones puras: sin DOM.
export const SECCIONES_PROYECTO = ['resumen', 'documentos', 'ejecucion', 'reporte', 'trazabilidad', 'firmas', 'libro', 'accesos', 'auditoria'];
export const SECCIONES_ADMIN = ['usuarios', 'auditoria', 'auditoria-local', 'configuracion'];

function decodificar(texto) {
  try { return decodeURIComponent(texto); } catch (_) { return null; }
}

export function parseRoute(hash) {
  const crudo = String(hash || '').replace(/^#/, '');
  const partes = crudo.split('/');
  const vista = partes[0];
  if (vista === 'proyectos') {
    if (partes[1] === 'gestionar') return { vista: 'gestionar' };
    return { vista: 'proyectos' };
  }
  if (vista === 'proyecto') {
    const id = partes[1] ? decodificar(partes[1]) : null;
    if (!id) return { vista: 'proyectos' };
    const seccion = SECCIONES_PROYECTO.includes(partes[2]) ? partes[2] : 'ejecucion';
    return { vista: 'proyecto', proyectoId: id, seccion };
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
      return '#proyecto/' + encodeURIComponent(ruta.proyectoId) + '/' + (ruta.seccion || 'ejecucion');
    case 'planillas': return '#planillas';
    case 'admin': return '#admin/' + (ruta.seccion || 'usuarios');
    default: return '#proyectos';
  }
}
