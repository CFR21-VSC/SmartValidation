// Datos ficticios del informe de pruebas ejecutadas (variante C) para el arnes de Chromium de _informe-evidencias-base.cjs:
// casos con requisito, riesgo y procedimiento, capturas sinteticas (apaisadas y verticales), documento de URS y de NCR en el
// paquete documental, y un indice de evidencias del servidor simulado. Lo usan tests/docs/informe-ejecutado.e2e.cjs y el
// generador del PDF de ejemplo. No abre puertos ni toca ninguna base.
const fs = require('fs');
const path = require('path');
const SV = path.resolve(__dirname, '..', '..');

// opts: { sinNcr, sinFallaSinNcr, estres }
async function sembrarEjecutado(page, opts) {
  return page.evaluate(async (opts) => {
    function shot(titulo, vertical, n) {
      const W = vertical ? 720 : 1600, H = vertical ? 1280 : 900;
      const c = document.createElement('canvas'); c.width = W; c.height = H; const g = c.getContext('2d');
      g.fillStyle = '#f4f5f7'; g.fillRect(0, 0, W, H);
      g.fillStyle = '#2b3a4d'; g.fillRect(0, 0, W, 64); g.fillStyle = '#fff'; g.font = 'bold 26px Arial'; g.fillText('SISTEMA DE GESTION DE LABORATORIO - EJEMPLO', 24, 42);
      const x0 = vertical ? 24 : 120, w = W - x0 - 24;
      g.fillStyle = '#fff'; g.fillRect(x0, 100, w, H - 140); g.strokeStyle = '#d9dee6'; g.strokeRect(x0, 100, w, H - 140);
      g.fillStyle = '#1e3a5f'; g.font = 'bold 28px Arial'; g.fillText(titulo, x0 + 20, 150);
      g.font = '20px Arial';
      for (let r = 0; r < (vertical ? 16 : 9); r++) {
        const y = 200 + r * (vertical ? 62 : 56);
        g.fillStyle = r % 2 ? '#f7f8fa' : '#fff'; g.fillRect(x0 + 10, y - 28, w - 20, 46);
        g.fillStyle = '#243447'; g.fillText('Registro ' + (n * 10 + r) + ' - dato de ejemplo', x0 + 24, y);
      }
      return c.toDataURL('image/png');
    }
    const TS = Date.parse('2026-11-30T09:14:07-03:00');
    let uidc = 0;
    window.__imgs = {};
    const lista = [];
    const mk = (idN, tcId, nombre, resultado, urs, ra, nivel, pasos) => {
      const id = 'test_' + idN + '_x';
      const evs = pasos.map((p, i) => {
        const uid = 'u' + (++uidc);
        const e = { step: i + 1, uid, description: p.obtenido, operacion: p.operacion || '', resultado: p.res || 'PASA', executor: 'Analista 1',
          timestamp: new Date(TS + (idN * 3600 + i * 421) * 1000).toISOString(), captureTimestamp: new Date(TS + (idN * 3600 + i * 421) * 1000).toISOString(),
          dimensions: p.vertical ? '720x1280' : '1600x900', size: p.vertical ? '188.2 KB' : '241.7 KB', hasImage: p.tabla ? false : true, criterioRef: 'Paso ' + (i + 1), testCaseRef: tcId,
          observacion: p.obs || '', usuarioPrueba: p.usuario || '', rolPrueba: p.rol || '' };
        if (p.tabla) { e.type = 'table'; e.title = 'Tabla de resultados'; e.hasHeader = true; e.rows = 3; e.cols = 3; e.tableData = [['Parámetro', 'Esperado', 'Obtenido'], ['Tiempo (s)', '<= 3', '1,8'], ['Intentos', '3', '3']]; }
        else if (!p.sinImagen) window.__imgs[id + '_evidence_' + uid] = shot(tcId + ' - paso ' + (i + 1), !!p.vertical, uidc);
        return e;
      });
      return { id, name: nombre, groupId: 'group_1_a', tcId, evidences: evs, finalized: true, resultado, conclusion: 'Conclusión de ejemplo de ' + tcId + '.',
        finalizationDate: new Date(TS + 86400000).toISOString(), executor: 'Analista 1',
        protocolGuidance: { ursVinculados: urs, raVinculado: ra, nivel, procedimiento: pasos.map((p, i) => ({ paso: i + 1, instruccion: p.accion, resultadoEsperado: p.esperado })) } };
    };
    lista.push(mk(1, 'TC-OQ-001', 'Inicio de sesión con usuario válido', 'PASA', ['URS-001'], 'RA-001', 'ALTO', [
      { accion: 'Abrir la pantalla de inicio de sesión', esperado: 'Se muestra el formulario de usuario y contraseña', obtenido: 'Se muestra el formulario de usuario y contraseña' },
      { accion: 'Ingresar usuario y contraseña válidos', esperado: 'Acceso concedido y panel principal visible', obtenido: 'Acceso concedido; panel principal visible', usuario: 'usuario.demo', rol: 'Analista' },
      { accion: 'Verificar el registro del acceso', esperado: 'Evento de inicio de sesión con usuario y hora', obtenido: 'Evento registrado con usuario y hora' }]));
    lista.push(mk(2, 'TC-OQ-002', 'Registro de muestra desde el celular', 'PASA CON OBSERVACIONES', ['URS-003'], 'RA-003', 'MEDIO', [
      { accion: 'Guardar sin completar el campo «Lote»', esperado: 'El sistema impide guardar e indica el campo faltante', obtenido: 'Impide guardar; el aviso aparece en inglés', res: 'PASA CON OBSERVACIONES', obs: 'OBS-001: el aviso de campo faltante aparece en inglés. No afecta la función.' },
      { accion: 'Completar todos los campos y guardar desde el celular', esperado: 'La muestra se guarda con un código único', obtenido: 'Guardada con el código MU-0001 (foto vertical del celular)', vertical: true },
      { accion: 'Buscar la muestra por su código', esperado: 'Se muestra la muestra con los datos cargados', obtenido: 'Se muestra la muestra con los datos cargados' }]));
    if (!opts.sinFallaSinNcr) {
      lista.push(mk(3, 'TC-OQ-003', 'Cálculo de resultado con límites de especificación', 'NO PASA', ['URS-004'], 'RA-004', 'ALTO', [
        { accion: 'Cargar una lectura de 4,500 mg/mL', esperado: 'La lectura es aceptada', obtenido: 'La lectura es aceptada' },
        { accion: 'Cargar una lectura de 0,0125 y revisar el redondeo', esperado: 'Resultado mostrado: 0,013 (3 decimales)', obtenido: 'Resultado mostrado: 0,01 (2 decimales)', res: 'NO PASA' }]));
    }
    lista.push(mk(4, 'TC-OQ-004', 'Exportación de reportes en formato PDF', 'NO PASA', ['URS-005', 'URS-006'], 'RA-005', 'MEDIO', [
      { accion: 'Generar el reporte mensual en PDF', esperado: 'El PDF se descarga con el logo de la organización', obtenido: 'El PDF se descarga sin el logo (limitación conocida del proveedor)', res: 'NO PASA' },
      { accion: 'Verificar los datos del reporte', esperado: 'Los datos coinciden con la pantalla', obtenido: 'Los datos coinciden con la pantalla' }]));
    lista.push(mk(5, 'TC-OQ-005', 'Registro de auditoría de cambios', 'PASA', ['URS-007'], 'RA-007', 'MEDIO', [
      { accion: 'Modificar una muestra existente', esperado: 'El cambio se guarda y pide el motivo', obtenido: 'El cambio se guarda y pide el motivo' },
      { accion: 'Consultar el registro de auditoría', esperado: 'Entrada con valor anterior, nuevo, usuario y hora', obtenido: 'Entrada con valor anterior, nuevo, usuario y hora' }]));
    if (opts.estres) {
      const largo = (t, n) => (t + ' ').repeat(n).trim();
      lista.push(mk(6, 'TC-OQ-006', 'Caso con muchos pasos', 'PASA', ['URS-001', 'URS-003', 'URS-004'], 'RA-001', 'ALTO',
        Array.from({ length: 16 }, (_, i) => ({ accion: 'Acción del paso ' + (i + 1) + ': ' + largo('verificar el comportamiento del sistema', 3), esperado: 'Esperado del paso ' + (i + 1) + ': ' + largo('el sistema responde según lo especificado', 3), obtenido: 'Obtenido del paso ' + (i + 1) + ': ' + largo('respuesta conforme', 4) }))));
      lista.push(mk(7, 'TC-OQ-007', 'Caso <b>con</b> texto "largo" & <script>alert(1)</script>', 'PASA', ['URS-007'], 'RA-007', 'MEDIO', [
        { accion: 'Paso con descripción larga', esperado: 'Texto', obtenido: 'DESCLARGA ' + largo('texto largo de la descripción de la captura para comprobar que no se recorta ni se sale de la hoja', 8) + ' FINDESC', obs: 'OBSLARGA ' + largo('observación extensa', 12) + ' FINOBS' },
        { accion: 'Paso vertical con descripción larga', esperado: 'Texto', obtenido: 'VERTLARGA ' + largo('descripción de la foto vertical del celular con mucho texto', 9) + ' FINVERT', obs: 'VOBS ' + largo('observación de la foto vertical', 10) + ' FINVOBS', vertical: true, operacion: 'Operación con un nombre bastante largo para que la tabla de contexto use varios renglones' },
        { accion: 'Paso con <img src=x onerror=alert(1)> en la acción', esperado: '<b>esperado</b>', obtenido: 'Obtenido normal' }]));
      lista.push(mk(8, 'TC-OQ-008', 'Caso con tabla y captura faltante', 'PASA', ['URS-001'], 'RA-001', 'ALTO', [
        { accion: 'Registrar la tabla de resultados', esperado: 'La tabla coincide', obtenido: 'La tabla coincide', tabla: true },
        { accion: 'Captura que no está disponible', esperado: 'Se ve la pantalla', obtenido: 'No hay imagen guardada', sinImagen: true }]));
    }
    const urs = (id, d) => [{ text: id }, { text: 'SOP-01' }, d, { text: 'M' }, { text: 'ALTO' }];
    const ncr = { type: 'NCR', code: 'NCR-EJ-001', data: { secciones: [
      { tipo: 'ncr-registro-hallazgos', hallazgos: [
        { id: 'NC-001', tipo: 'NC', criticidad: 'Menor', tcRef: 'TC-OQ-004', docOrigen: 'IOQ', descripcion: 'El PDF del reporte se genera sin el logo de la organización; el proveedor confirma que no se puede corregir en esta versión.', fechaApertura: '01/12/2026', limitacionAceptada: true, justificacionLimitacion: 'El proveedor confirma que no se puede corregir en esta versión; se acepta mientras no cambie el formato del reporte.', controlCompensatorio: 'El analista revisa el encabezado de cada reporte antes de distribuirlo.' },
        { id: 'NC-002', tipo: 'NC', criticidad: 'Mayor', tcRef: '', docOrigen: 'IOQ', descripcion: 'Hallazgo sin caso asociado.', fechaApertura: '01/12/2026' }] },
      { tipo: 'ncr-plan-capa', capas: [{ ncId: 'NC-001', estadoCapa: 'CERRADA', fechaCierre: '03/12/2026', verificadoPor: 'Revisor de Calidad' }] }] } };
    const paquete = [{ type: 'URS', code: 'URS-EJ-001', data: { secciones: [{ tipo: 'tabla', filas: [
      urs('URS-001', 'Control de acceso por usuario y contraseña'), urs('URS-003', 'Registro de muestras con datos mínimos obligatorios'),
      urs('URS-004', 'Cálculo correcto del resultado y alerta fuera de límite'), urs('URS-005', 'Exportación de reportes en PDF'),
      urs('URS-006', 'Reportes con la identidad de la organización'), urs('URS-007', 'Registro de auditoría de modificaciones')] }] } }];
    if (!opts.sinNcr) paquete.push(ncr);
    const data = { version: '3.0', systemInfo: { nombreSistema: 'Sistema de Gestión de Laboratorio — Ejemplo', codigoSistema: 'SGL-EJ' }, executor: 'Analista 1',
      protocols: [{ id: 'proto1', code: 'POQ-EJ-001', name: 'Protocolo de Calificación Operativa', type: 'POQ' }],
      groups: [{ id: 'group_1_a', protocolId: 'proto1', name: 'Calificación operativa', finalized: true, resultado: 'PASA', conclusion: 'Conclusión de carpeta de ejemplo.' }],
      tests: lista, projectData: { finalized: true, conclusion: 'Conclusión de proyecto de ejemplo.', resultado: 'PASA' }, packageDocs: paquete, lastSaved: new Date().toISOString() };
    localStorage.setItem('vscTestsData_v3', JSON.stringify(data));
    return lista.map((t) => t.id);
  }, opts || {});
}

// sha256DeDataUri (la funcion real de logica-modular.js), el trazador real y un indice de evidencias del servidor simulado que
// reconoce la mitad de las capturas (las demas quedan con la huella calculada al exportar).
async function instalarServicios(page) {
  const lm = fs.readFileSync(path.join(SV, 'js', 'logica-modular.js'), 'utf8');
  const i = lm.indexOf('async function sha256DeDataUri');
  const j = lm.indexOf('window.sha256DeDataUri = sha256DeDataUri;');
  await page.addScriptTag({ content: lm.slice(i, j) + 'window.sha256DeDataUri = sha256DeDataUri;' });
  await page.addScriptTag({ path: path.join(SV, 'js', 'validation-suite', 'core', 'tracer.js') });
  await page.evaluate(async () => {
    window.ValidationSuite.projects = { getActiveId: () => 'PROY-EJ' };
    const indice = {};
    window.__indiceServidor = indice;
    let n = 0;
    for (const k of Object.keys(window.__imgs)) {
      if (n++ % 2 === 0) { const h = await window.sha256DeDataUri(window.__imgs[k]); indice[('PROY-EJ_' + k).replace(/[^a-zA-Z0-9_-]/g, '_').substring(0, 300)] = { sha256: h, size: 1000 }; }
    }
    window.VS = { Storage: { fetchEvidenceIndex: async () => indice, fetchDictamenes: async () => (window.__confs === undefined ? {} : window.__confs) } };
  });
}

// Ejecuta una salida del informe ('prueba' con id, 'carpeta' con id o 'proyecto') y devuelve { ok, b64, alerts }
async function exportar(page, modo, id) {
  return page.evaluate(async ([modo, id]) => {
    window.__out = null; window.__alerts = [];
    let ok;
    if (modo === 'prueba') ok = await exportTest(id);
    else if (modo === 'carpeta') ok = await exportFolder(id);
    else ok = await exportProject();
    const t1 = performance.now();
    while (!window.__out && ok !== false && performance.now() - t1 < 120000) await new Promise((x) => setTimeout(x, 100));
    if (!window.__out) return { ok, sinPdf: true, alerts: window.__alerts };
    const b = window.__out.bytes;
    const b64 = await new Promise((rs) => { const fr = new FileReader(); fr.onload = () => rs(fr.result.split(',')[1]); fr.readAsDataURL(new Blob([b])); });
    return { ok, b64, alerts: window.__alerts };
  }, [modo, id || '']);
}

module.exports = { sembrarEjecutado, instalarServicios, exportar };
