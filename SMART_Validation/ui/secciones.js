// Acciones de la pagina clasica (keys de SVLegacy.listActions()) que corresponden a cada seccion.
// tests/ui/inventario.e2e.cjs verifica que ninguna accion quede afuera.
// 'aviso' (opcional): para secciones sin acciones propias todavia; 'destino' es la ruta donde estan hoy.
const VAL = 'dropSuiteVal';
const DOC = 'dropSuiteDoc';
const PLAN = 'dropSuitePlan';
const ADM = 'dropSuiteAdmin';
const rango = (menu, desde, hasta) => {
  const salida = [];
  for (let i = desde; i <= hasta; i++) salida.push(menu + ':' + i);
  return salida;
};

export const SECCIONES = {
  gestionar: {
    titulo: 'Gestionar proyectos',
    acciones: ['btnSuiteProyectos', 'btnCargarPaquete', 'btnRestaurarBackup', 'btnExportarJSON']
  },
  resumen: {
    titulo: 'Resumen',
    acciones: [],
    aviso: { texto: 'Esta sección se rediseña en una próxima entrega; por ahora las funciones del proyecto están en ', enlace: 'Ejecución', destino: { vista: 'proyecto', seccion: 'ejecucion' } }
  },
  // Pantalla propia (ui/screens/documentos.js): la lista es nueva; estas acciones siguen en su vista "Editor clasico".
  documentos: {
    titulo: 'Documentos',
    nativa: true,
    acciones: ['btnCargarPaquete', 'btnImportarJSON', ...rango(DOC, 7, 25), DOC + ':27', DOC + ':39']
  },
  ejecucion: {
    titulo: 'Ejecución',
    acciones: [
      'btnNuevoProtocolo', 'btnNuevaCarpeta', 'btnNuevaPrueba',
      'btnCapturarPantalla', 'btnSubirImagen', 'btnImportarFotos', 'btnSubirCarpeta', 'btnInsertarTabla', 'btnEvidenciaVacia', VAL + ':5',
      'btnCargarSesion', 'btnGuardarSesion', 'btnExportarAex', 'btnActualizarInforme',
      'btnExportarPDF', 'btnExportarExcel', 'btnExportarJSON', VAL + ':13',
      'btnFinalizarPrueba', 'btnFinalizarCarpeta', 'btnFinalizarProyecto', 'btnReabrirProyecto'
    ]
  },
  trazabilidad: { titulo: 'Trazabilidad', acciones: [DOC + ':38', DOC + ':39'] },
  firmas: {
    titulo: 'Firmas',
    acciones: [],
    aviso: { texto: 'Esta sección se rediseña en una próxima entrega; por ahora las funciones de cada documento están en ', enlace: 'Documentos', destino: { vista: 'proyecto', seccion: 'documentos' } }
  },
  libro: { titulo: 'Libro de validación', acciones: [DOC + ':26', ...rango(DOC, 28, 37)] },
  // Pantalla propia (ui/screens/proyecto-accesos.js).
  accesos: { titulo: 'Accesos', acciones: [], nativa: true },
  // Pantalla propia (ui/screens/reporte-ejecuciones.js).
  reporte: { titulo: 'Reporte de ejecuciones', acciones: [], nativa: true },
  auditoria: { titulo: 'Audit trail', acciones: [ADM + ':1'] },
  planillas: { titulo: 'Planillas', acciones: rango(PLAN, 0, 5) },
  // Pantalla propia (ui/screens/admin-usuarios.js): reemplaza la accion clasica dropSuiteAdmin:0 (ver REEMPLAZADAS en inventario.e2e.cjs).
  'admin/usuarios': { titulo: 'Usuarios y accesos', acciones: [], nativa: true },
  // Pantalla propia (ui/screens/admin-auditoria.js): registro central del servidor. El registro local del navegador sigue en la pagina clasica.
  'admin/auditoria': { titulo: 'Registro de auditoría del servidor', acciones: [], nativa: true },
  'admin/auditoria-local': {
    titulo: 'Registro local de este navegador', acciones: [ADM + ':1'],
    aviso: { texto: 'Este registro guarda solo lo que se hizo en este navegador. El registro central de todos los usuarios está en ', enlace: 'Registro de auditoría del servidor', destino: { vista: 'admin', seccion: 'auditoria' } }
  },
  'admin/configuracion': { titulo: 'Configuración', acciones: [ADM + ':2', ADM + ':3'] }
};
