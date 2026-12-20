// Prueba de ui/permisos.js (Node puro, modulo ES sin DOM): espejo de la Matriz, solo para mostrar u ocultar.
const path = require('path');
const fs = require('fs');
const assert = require('assert');

(async () => {
  const fuente = fs.readFileSync(path.resolve(__dirname, '..', '..', 'ui', 'permisos.js'), 'utf8');
  const P = await import('data:text/javascript;base64,' + Buffer.from(fuente).toString('base64'));
  let fallos = 0;
  const caso = (nombre, real, esperado) => {
    try { assert.deepStrictEqual(real, esperado); console.log('OK   ' + nombre); }
    catch (e) { console.log('FALLA ' + nombre + ': ' + JSON.stringify(real) + ' != ' + JSON.stringify(esperado)); fallos++; }
  };

  const SA = { role: 'admin', isSuperadmin: true };
  const ADM = { role: 'admin', isSuperadmin: false };
  const ANA = { role: 'analyst', isSuperadmin: false };
  const AUD = { role: 'auditor', isSuperadmin: false };
  const CLI = { role: 'client', isSuperadmin: false };
  const RARO = { role: 'operador', isSuperadmin: false };

  const completas = ['ficha', 'mapa', 'redactor-urs', 'resumen', 'documentos', 'ejecucion', 'reporte', 'trazabilidad', 'libro', 'accesos', 'auditoria'];
  caso('secciones SA', P.seccionesProyecto(SA), ['ficha', 'accesos']);
  caso('secciones admin', P.seccionesProyecto(ADM), completas);
  caso('secciones analyst', P.seccionesProyecto(ANA), ['ficha', 'mapa', 'ejecucion', 'reporte']);
  caso('secciones auditor', P.seccionesProyecto(AUD), ['reporte']);
  caso('secciones client', P.seccionesProyecto(CLI), []);
  caso('secciones rol desconocido', P.seccionesProyecto(RARO), []);
  caso('secciones sin sesion', P.seccionesProyecto(null), []);

  caso('inicial SA', P.seccionInicialProyecto(SA), 'accesos');
  caso('inicial admin', P.seccionInicialProyecto(ADM), 'ficha');
  caso('inicial analyst', P.seccionInicialProyecto(ANA), 'ficha');
  caso('inicial auditor', P.seccionInicialProyecto(AUD), 'reporte');
  caso('inicial client', P.seccionInicialProyecto(CLI), null);
  caso('inicial desconocido', P.seccionInicialProyecto(RARO), null);

  caso('navegacion SA', P.navegacionGeneral(SA), { planillas: false, admin: ['usuarios', 'auditoria', 'configuracion'] });
  caso('navegacion admin', P.navegacionGeneral(ADM), { planillas: true, admin: ['auditoria', 'configuracion'] });
  caso('navegacion analyst', P.navegacionGeneral(ANA), { planillas: false, admin: [] });
  caso('navegacion auditor', P.navegacionGeneral(AUD), { planillas: false, admin: [] });
  caso('navegacion client', P.navegacionGeneral(CLI), { planillas: false, admin: [] });
  caso('navegacion desconocido', P.navegacionGeneral(RARO), { planillas: false, admin: [] });

  caso('etiqueta SA', P.etiquetaRol(SA), 'Superadministrador');
  caso('etiqueta admin', P.etiquetaRol(ADM), 'Administrador');
  caso('etiqueta analyst', P.etiquetaRol(ANA), 'Analista');
  caso('etiqueta auditor', P.etiquetaRol(AUD), 'Auditor');
  caso('etiqueta client', P.etiquetaRol(CLI), 'Cliente — sin acceso al gestor');
  caso('etiqueta desconocido', P.etiquetaRol(RARO), 'operador');
  caso('isSuperadmin solo cuenta si es true exacto', P.etiquetaRol({ role: 'admin', isSuperadmin: 1 }), 'Administrador');

  caso('nuevoProyectoNativo SA', P.nuevoProyectoNativo(SA), true);
  caso('nuevoProyectoNativo admin', P.nuevoProyectoNativo(ADM), false);
  caso('nuevoProyectoNativo analyst', P.nuevoProyectoNativo(ANA), false);

  // puede(): espejo de la Matriz
  caso('puede administrar_accesos SA', P.puede(SA, 'administrar_accesos'), true);
  caso('puede administrar_accesos admin (ajuste del director)', P.puede(ADM, 'administrar_accesos'), true);
  caso('puede administrar_accesos analyst', P.puede(ANA, 'administrar_accesos'), false);
  caso('puede administrar_accesos auditor', P.puede(AUD, 'administrar_accesos'), false);
  caso('puede borrar_proyecto SA', P.puede(SA, 'borrar_proyecto'), true);
  caso('puede borrar_proyecto admin', P.puede(ADM, 'borrar_proyecto'), false);
  caso('puede gestionar_usuarios SA', P.puede(SA, 'gestionar_usuarios'), true);
  caso('puede gestionar_usuarios admin', P.puede(ADM, 'gestionar_usuarios'), false);
  caso('puede escribir_documentos admin', P.puede(ADM, 'escribir_documentos'), true);
  caso('puede escribir_documentos SA (sin tareas)', P.puede(SA, 'escribir_documentos'), false);
  caso('puede escribir_documentos analyst', P.puede(ANA, 'escribir_documentos'), false);
  caso('ver_ficha: SA, admin y analista; no auditor ni cliente', [SA, ADM, ANA, AUD, CLI, RARO].map((s) => P.puede(s, 'ver_ficha')), [true, true, true, false, false, false]);
  caso('editar_ficha: SA y admin', [SA, ADM, ANA, AUD, CLI].map((s) => P.puede(s, 'editar_ficha')), [true, true, false, false, false]);
  caso('confirmar_estado_ficha: solo admin', [SA, ADM, ANA, AUD, CLI].map((s) => P.puede(s, 'confirmar_estado_ficha')), [false, true, false, false, false]);
  caso('puede registrar_ejecucion analyst', P.puede(ANA, 'registrar_ejecucion'), true);
  caso('puede registrar_ejecucion auditor', P.puede(AUD, 'registrar_ejecucion'), false);
  caso('puede borrar_ejecuciones analyst', P.puede(ANA, 'borrar_ejecuciones'), false);
  caso('puede exportar_proyecto analyst', P.puede(ANA, 'exportar_proyecto'), false);
  caso('puede leer_reporte_ejecuciones auditor', P.puede(AUD, 'leer_reporte_ejecuciones'), true);
  caso('puede leer_reporte_ejecuciones SA', P.puede(SA, 'leer_reporte_ejecuciones'), false);
  caso('puede ver_miembros SA', P.puede(SA, 'ver_miembros'), true);
  caso('puede ver_miembros analyst', P.puede(ANA, 'ver_miembros'), false);
  caso('puede crear_proyecto admin', P.puede(ADM, 'crear_proyecto'), true);
  caso('puede crear_proyecto analyst', P.puede(ANA, 'crear_proyecto'), false);
  caso('puede ver_auditoria admin', P.puede(ADM, 'ver_auditoria'), true);
  caso('puede ver_auditoria auditor', P.puede(AUD, 'ver_auditoria'), false);
  caso('puede usar_captura_movil analyst', P.puede(ANA, 'usar_captura_movil'), true);
  caso('puede usar_captura_movil auditor', P.puede(AUD, 'usar_captura_movil'), false);
  caso('puede usar_ia SA', P.puede(SA, 'usar_ia'), false);
  caso('client no puede nada', ['ver_proyecto', 'listar_proyectos', 'leer_reporte_ejecuciones', 'crear_proyecto'].some((a) => P.puede(CLI, a)), false);
  caso('rol desconocido no puede nada', ['ver_proyecto', 'listar_proyectos', 'leer_reporte_ejecuciones'].some((a) => P.puede(RARO, a)), false);
  caso('sin sesion no puede nada', P.puede(null, 'ver_proyecto'), false);
  caso('accion desconocida: falla cerrado', P.puede(ADM, 'accion_inventada'), false);

  // acciones clasicas
  const todas = ['btnNuevoProtocolo', 'btnNuevaCarpeta', 'btnNuevaPrueba', 'btnCapturarPantalla', 'btnSubirImagen', 'dropSuiteVal:5',
    'btnCargarSesion', 'btnGuardarSesion', 'btnExportarAex', 'btnActualizarInforme', 'btnExportarPDF', 'btnExportarJSON', 'dropSuiteVal:13',
    'btnFinalizarPrueba', 'btnFinalizarCarpeta', 'btnFinalizarProyecto', 'btnReabrirProyecto'];
  const paraAna = P.accionesClasicas('ejecucion', ANA, todas);
  caso('analista: ninguna oculta queda en ejecucion', P.OCULTAS_PARA_ANALISTA.filter((k) => paraAna.includes(k)), []);
  caso('analista conserva btnCapturarPantalla', paraAna.includes('btnCapturarPantalla'), true);
  caso('analista conserva Captura desde movil (dropSuiteVal:5)', paraAna.includes('dropSuiteVal:5'), true);
  caso('analista no ve exportar proyecto (JSON)', paraAna.includes('btnExportarJSON'), false);
  caso('analista conserva AEX y Raw Data (ZIP)', paraAna.includes('btnExportarAex') && paraAna.includes('dropSuiteVal:13'), true);
  caso('analista conserva exportar PDF', paraAna.includes('btnExportarPDF'), true);
  caso('analista conserva exportar Excel', P.accionesClasicas('ejecucion', ANA, ['btnExportarExcel']).includes('btnExportarExcel'), true);
  const html = fs.readFileSync(path.resolve(__dirname, '..', '..', 'index.html'), 'utf8');
  caso('index.html tiene id btnExportarJSON y la opcion 13 "Raw Data (ZIP)"', html.includes('id="btnExportarJSON"') && /Raw Data \(ZIP\)/.test(html), true);
  caso('analista conserva guardar sesion y finalizar prueba', paraAna.includes('btnGuardarSesion') && paraAna.includes('btnFinalizarPrueba'), true);
  caso('admin recibe todas las acciones', P.accionesClasicas('ejecucion', ADM, todas), todas);
  caso('auditor recibe lo mismo que se le pasa', P.accionesClasicas('ejecucion', AUD, todas), todas);
  caso('lista de ocultas exacta', P.OCULTAS_PARA_ANALISTA,
    ['btnNuevoProtocolo', 'btnNuevaCarpeta', 'btnNuevaPrueba', 'btnCargarSesion', 'btnActualizarInforme', 'btnFinalizarProyecto', 'btnReabrirProyecto', 'btnExportarJSON']);
  caso('ETIQUETA_ROL', P.ETIQUETA_ROL, { admin: 'Administrador', analyst: 'Analista', auditor: 'Auditor', client: 'Cliente — sin acceso al gestor' });

  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
