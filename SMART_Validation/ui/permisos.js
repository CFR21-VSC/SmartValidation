// Permisos del marco: espejo de la Matriz rol x accion, SOLO para mostrar u ocultar.
// El servidor decide siempre (decidir/_exigir en server.py); nada de aca autoriza nada.
// Modulo puro: sin DOM.

export const ETIQUETA_ROL = { admin: 'Administrador', analyst: 'Analista', auditor: 'Auditor', client: 'Cliente — sin acceso al gestor' };

const esSuper = (sesion) => !!sesion && sesion.role === 'admin' && sesion.isSuperadmin === true;

export function etiquetaRol(sesion) {
  if (!sesion) return '';
  if (sesion.isSuperadmin === true) return 'Superadministrador';
  return ETIQUETA_ROL[sesion.role] || sesion.role || '';
}

// Acciones permitidas por identidad (miembro del proyecto, en las de proyecto). Lo que no figura, no se permite.
const ACCIONES_SA = ['ver_proyecto', 'ver_miembros', 'administrar_accesos', 'borrar_proyecto', 'listar_proyectos',
  'crear_proyecto', 'gestionar_usuarios', 'ver_auditoria', 'configurar_sistema', 'ver_ficha', 'editar_ficha'];
const ACCIONES_ADMIN = ['ver_proyecto', 'ver_miembros', 'administrar_accesos', 'editar_datos_proyecto', 'listar_documentos',
  'leer_documentos', 'escribir_documentos', 'enviar_a_firmas', 'leer_ejecucion', 'registrar_ejecucion', 'borrar_ejecuciones',
  'leer_reporte_ejecuciones', 'exportar_proyecto', 'listar_proyectos', 'crear_proyecto', 'ver_auditoria', 'configurar_sistema',
  'usar_ia', 'usar_analitica', 'usar_captura_movil', 'usar_mapeo', 'ver_ficha', 'editar_ficha', 'confirmar_estado_ficha',
  'emitir_tablero'];
const ACCIONES_ANALISTA = ['ver_proyecto', 'listar_documentos', 'leer_documentos', 'leer_ejecucion', 'registrar_ejecucion',
  'leer_reporte_ejecuciones', 'listar_proyectos', 'usar_captura_movil', 'ver_ficha', 'emitir_tablero'];
const ACCIONES_AUDITOR = ['ver_proyecto', 'leer_reporte_ejecuciones', 'listar_proyectos'];

export function puede(sesion, accion) {
  if (!sesion || typeof accion !== 'string') return false;
  if (esSuper(sesion)) return ACCIONES_SA.includes(accion);
  switch (sesion.role) {
    case 'admin': return ACCIONES_ADMIN.includes(accion);
    case 'analyst': return ACCIONES_ANALISTA.includes(accion);
    case 'auditor': return ACCIONES_AUDITOR.includes(accion);
    default: return false;
  }
}

export function seccionesProyecto(sesion) {
  if (!sesion) return [];
  if (esSuper(sesion)) return ['ficha', 'accesos'];
  switch (sesion.role) {
    case 'admin': return ['ficha', 'mapa', 'redactor-urs', 'resumen', 'documentos', 'ejecucion', 'reporte', 'trazabilidad', 'libro', 'accesos', 'auditoria'];
    case 'analyst': return ['ficha', 'mapa', 'ejecucion', 'reporte'];
    case 'auditor': return ['reporte'];
    default: return [];
  }
}

export function seccionInicialProyecto(sesion) {
  if (!sesion) return null;
  if (esSuper(sesion)) return 'accesos';
  switch (sesion.role) {
    case 'admin': case 'analyst': return 'ficha';
    case 'auditor': return 'reporte';
    default: return null;
  }
}

export function navegacionGeneral(sesion) {
  if (!sesion) return { planillas: false, admin: [] };
  if (esSuper(sesion)) return { planillas: false, admin: ['usuarios', 'auditoria', 'configuracion'] };
  if (sesion.role === 'admin') return { planillas: true, admin: ['auditoria', 'configuracion'] };
  return { planillas: false, admin: [] };
}

// Acciones de la pagina clasica que crean o borran estructura, escriben documentos o descargan el proyecto: el analista no las ve.
// dropSuiteVal:5 es "Captura desde movil" (registrar ejecucion: el analista la tiene). btnExportarJSON (exportar datos del
// proyecto) y dropSuiteVal:13 ("Raw Data (ZIP)") son descargas del proyecto: el analista no descarga proyectos.
// Exportar PDF y Excel quedan visibles.
export const OCULTAS_PARA_ANALISTA = ['btnNuevoProtocolo', 'btnNuevaCarpeta', 'btnNuevaPrueba', 'btnCargarSesion',
  'btnActualizarInforme', 'btnFinalizarProyecto', 'btnReabrirProyecto', 'btnExportarJSON'];

export function accionesClasicas(clave, sesion, acciones) {
  if (sesion && sesion.role === 'analyst' && sesion.isSuperadmin !== true) {
    return acciones.filter((a) => !OCULTAS_PARA_ANALISTA.includes(a));
  }
  return acciones;
}

export function nuevoProyectoNativo(sesion) {
  return esSuper(sesion);
}
