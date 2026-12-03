// Acciones de la pagina clasica (keys de SVLegacy.listActions()) que corresponden a cada seccion.
// tests/ui/inventario.e2e.cjs verifica que ninguna accion quede afuera.
// 'principales' (opcional): claves que se ven en el encabezado (hasta 4; la primera es la accion primaria, en marino);
// el resto de las acciones de la seccion queda dentro de "Mas acciones". Sin 'principales' se ven las 3 primeras.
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
    acciones: ['btnSuiteProyectos', 'btnCargarPaquete', 'btnRestaurarBackup', 'btnExportarJSON'],
    principales: ['btnSuiteProyectos', 'btnCargarPaquete', 'btnRestaurarBackup']
  },
  // Pantalla propia (ui/screens/resumen.js).
  resumen: { titulo: 'Resumen', acciones: [], nativa: true },
  // Pantalla propia (ui/screens/documentos.js): la lista es nueva; estas acciones siguen en su vista "Editor clasico".
  documentos: {
    titulo: 'Documentos',
    nativa: true,
    acciones: ['btnCargarPaquete', 'btnImportarJSON', ...rango(DOC, 7, 25), DOC + ':38'],
    principales: ['btnCargarPaquete', 'btnImportarJSON', DOC + ':8']
  },
  ejecucion: {
    titulo: 'Ejecución',
    acciones: [
      'btnNuevoProtocolo', 'btnNuevaCarpeta', 'btnNuevaPrueba',
      'btnCapturarPantalla', 'btnSubirImagen', 'btnImportarFotos', 'btnSubirCarpeta', 'btnInsertarTabla', 'btnEvidenciaVacia', VAL + ':5',
      'btnCargarSesion', 'btnGuardarSesion', 'btnExportarAex', 'btnActualizarInforme',
      'btnExportarPDF', 'btnExportarExcel', 'btnExportarJSON', VAL + ':13',
      'btnFinalizarPrueba', 'btnFinalizarCarpeta', 'btnFinalizarProyecto', 'btnReabrirProyecto'
    ],
    principales: ['btnNuevoProtocolo', 'btnNuevaPrueba', 'btnCapturarPantalla', 'btnExportarPDF']
  },
  trazabilidad: { titulo: 'Trazabilidad', acciones: [DOC + ':37', DOC + ':38'], principales: [DOC + ':37', DOC + ':38'] },
  firmas: {
    titulo: 'Firmas',
    acciones: [],
    sinClasica: true,
    aviso: { texto: 'Esta sección se rediseña en una próxima entrega; por ahora las funciones de cada documento están en ', enlace: 'Documentos', destino: { vista: 'proyecto', seccion: 'documentos' } }
  },
  libro: {
    titulo: 'Libro de validación', acciones: [DOC + ':26', ...rango(DOC, 27, 36)],
    principales: [DOC + ':26', DOC + ':28', DOC + ':30', DOC + ':32']
  },
  // Pantalla propia (ui/screens/proyecto-accesos.js).
  accesos: { titulo: 'Accesos', acciones: [], nativa: true },
  // Pantalla propia (ui/screens/reporte-ejecuciones.js).
  reporte: { titulo: 'Reporte de ejecuciones', acciones: [], nativa: true },
  // Pantalla propia (ui/screens/proyecto-auditoria.js): registro del servidor filtrado por proyecto.
  auditoria: { titulo: 'Auditoría del proyecto', acciones: [], nativa: true },
  planillas: { titulo: 'Planillas', acciones: rango(PLAN, 0, 5), principales: rango(PLAN, 0, 3) },
  // Pantalla propia (ui/screens/admin-usuarios.js).
  'admin/usuarios': { titulo: 'Usuarios y accesos', acciones: [], nativa: true },
  // Pantalla propia (ui/screens/admin-auditoria.js): registro central del servidor. El registro local del navegador sigue en la pagina clasica.
  'admin/auditoria': { titulo: 'Registro de auditoría del servidor', acciones: [], nativa: true },
  'admin/auditoria-local': {
    titulo: 'Registro local de este navegador', acciones: [ADM + ':0'], principales: [ADM + ':0'],
    aviso: { texto: 'Este registro guarda solo lo que se hizo en este navegador. El registro central de todos los usuarios está en ', enlace: 'Registro de auditoría del servidor', destino: { vista: 'admin', seccion: 'auditoria' } }
  },
  'admin/configuracion': { titulo: 'Configuración', acciones: [ADM + ':1', ADM + ':2'], principales: [ADM + ':1', ADM + ':2'] }
};
