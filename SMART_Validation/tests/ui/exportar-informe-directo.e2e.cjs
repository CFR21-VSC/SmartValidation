// «Exportar proyecto» (el PDF del informe de ejecucion de un protocolo) sale DIRECTO: sin formulario, con los datos que el proyecto ya tiene.
// Parte 1 (sin navegador): la funcion datosDelInformeDesdeElProyecto con varios casos (origen de cada dato, faltantes, determinismo).
// Parte 2 (servidor aislado + un navegador): en la pantalla clasica con datos inventados:
//  (a) proyecto completo: no aparece ningun modal ni formulario y el PDF sale con codigo, version, empresa, GAMP, criticidad, marco,
//      alcance, fechas, personas y la conclusion del CIERRE del protocolo, sin «Proximos pasos» ni la conclusion del proyecto;
//  (b) sin VP (o sin marco regulatorio): aviso que nombra el dato y el documento, y no se genera PDF;
//  (c) protocolo sin finalizar: aviso del cierre, y no se genera PDF.
const fs = require('fs'), path = require('path'), vm = require('vm');
const A = require('./_ayuda-pantallas.cjs');
const { extraerFuncion } = require('./_extraer-funcion.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;
const hasta = async (f, ms = 30000, paso = 250) => { const t = Date.now(); while (Date.now() - t < ms) { const v = await f(); if (v) return v; await esperar(paso); } return null; };

// ---------- Parte 1: la funcion sola ----------
const FUENTE = fs.readFileSync(path.join(A.SRV, 'js', 'pdf-exportacion.js'), 'utf8');
const ctx = {};
vm.createContext(ctx);
const iMsg = FUENTE.indexOf('function _pdfMensajeFaltantes(');   // lleva comillas dentro de expresiones regulares: se corta a mano
vm.runInContext(extraerFuncion(FUENTE, 'datosDelInformeDesdeElProyecto') + '\n' + FUENTE.slice(iMsg, iMsg + FUENTE.slice(iMsg).search(/\n\}\r?\n/) + 2), ctx);
const datos = ctx.datosDelInformeDesdeElProyecto, mensaje = ctx._pdfMensajeFaltantes;
const copia = (o) => JSON.parse(JSON.stringify(o));

// Documentos inventados con la forma de los del paquete.
const hlra = (extra) => ({ type: 'HLRA', code: 'HLRA-FIC', data: { type: 'HLRA', document: Object.assign({ code: 'HLRA-FIC', gampCategory: 'GAMP 4 — Software configurado' }, extra || {}),
  secciones: [{ tipo: 'texto', titulo: 'PROPOSITO' }, { tipo: 'box-resultado-rai', titulo: 'Resultado IRO', calculo: '2 × 3 × 1 = 6', nivel: 'BAJO-MEDIO' }] } });
const vp = (marco, incluido) => ({ type: 'VP', code: 'VP-FIC', data: { type: 'VP', document: { code: 'VP-FIC', normativeFramework: marco },
  secciones: [{ tipo: 'texto', titulo: 'PROPOSITO' }, { tipo: 'lista-incluido-excluido', titulo: 'ALCANCE', incluido: incluido, excluido: ['Fuera del plan'] }] } });
const informe = (cod) => ({ type: 'IOQ', code: cod, data: { type: 'IOQ', document: { code: cod } } });
const protoDoc = (ver) => ({ type: 'POQ', code: 'POQ-FIC-001', data: { type: 'POQ', document: { code: 'POQ-FIC-001' }, package: { systemVersion: ver } } });
const gente = (...p) => ({ type: 'PEOPLE', code: 'PEOPLE', data: { personas: p.map(([nombre, rol]) => ({ nombre, rol })) } });
const base = () => ({
  systemInfo: { nombreSistema: 'Sistema Ficticio', versionSistema: '2.4', cliente: 'Laboratorios Ficticios S.A.', empresa: 'Otra Empresa', revisor: '', aprobador: '' },
  executor: 'Persona Ejecutora',
  protocols: [{ id: 'p1', code: 'POQ-FIC-001', type: 'POQ', finalized: true, conclusion: 'Cierre del protocolo ficticio', resultado: 'PASA', finalizedDate: '2026-03-08T12:00:00.000Z' }],
  groups: [{ id: 'g1', protocolId: 'p1' }],
  tests: [{ id: 't1', groupId: 'g1', finalizedDate: '2026-03-06T15:00:00.000Z', evidences: [{ captureTimestamp: '2026-03-02T13:00:00.000Z', executor: 'Persona Ejecutora' }, { captureTimestamp: '2026-03-04T02:30:00.000Z', isEmpty: false }] }],
  projectData: {},
  packageDocs: [hlra(), vp('ANMAT 4159/2023 | GAMP 5', ['Sistema Ficticio versión 2.4', 'Fase operativa']), informe('IOQ-FIC-777'), gente(['Persona Revisora', 'Revisor de calidad'], ['Persona Aprobadora', 'Aprobador del documento'])]
});
const sinDoc = (st, tipo) => { st.packageDocs = st.packageDocs.filter(d => d.type !== tipo); return st; };
const nombres = (r) => (r.faltantes || []).map(f => f.dato);

{
  // Personal generado (firmantes e involucrados): manda sobre el PEOPLE escrito a mano cuando se paso; sin pasarlo queda el camino anterior.
  const personal = { firmantes: [{ nombre: 'Firmante Revisora', roles: ['Revisor'] }, { nombre: 'Firmante Aprobadora', roles: ['Aprobador'] }], involucrados: [{ nombre: 'Persona Involucrada', rol: 'Ejecutora de pruebas' }] };
  const r = datos('p1', base(), personal);
  ok(r.ok === true && r.datos.revisor === 'Firmante Revisora' && r.datos.aprobador === 'Firmante Aprobadora', 'F1b: revisor y aprobador salen de los firmantes del personal generado, no del PEOPLE escrito a mano (' + (r.datos && r.datos.revisor) + ' / ' + (r.datos && r.datos.aprobador) + ')');
  const r2 = datos('p1', base(), { firmantes: [], involucrados: [] });
  ok(r2.ok === true && !r2.datos.revisor && !r2.datos.aprobador, 'F1c: con el personal consultado y sin firmantes, la lista escrita a mano ya no manda');
  const r3 = datos('p1', base(), undefined);
  ok(r3.datos.revisor === 'Persona Revisora' && r3.datos.aprobador === 'Persona Aprobadora', 'F1d: sin consulta del personal queda el camino anterior');
}

{
  const st = base(); const antes = JSON.stringify(st);
  const r = datos('p1', st);
  ok(r.ok === true, 'F1: proyecto completo -> ok');
  const d = r.datos || {};
  ok(d.documentCode === 'IOQ-FIC-777', 'F1: codigo = el del informe IOQ del paquete (' + d.documentCode + ')');
  ok(d.version === '2.4' && d.empresa === 'Laboratorios Ficticios S.A.', 'F1: version y empresa de la ficha (empresa = cliente) (' + d.version + ' / ' + d.empresa + ')');
  ok(d.gampCategory === '4', 'F1: GAMP 4 tomado del HLRA (' + d.gampCategory + ')');
  ok(d.criticidad === 'Bajo-Medio (IRO 6)', 'F1: criticidad del HLRA, Resultado IRO (' + d.criticidad + ')');
  ok(d.marcoRegulatorio === 'ANMAT 4159/2023 | GAMP 5', 'F1: marco regulatorio del VP');
  ok(d.alcance === 'Sistema Ficticio versión 2.4\nFase operativa', 'F1: alcance = lo incluido del VP, una linea por item (' + JSON.stringify(d.alcance) + ')');
  ok(d.fechaInicio === '2026-03-02' && d.fechaFin === '2026-03-06', 'F1: fechas: primera captura y ultima captura o cierre de prueba (' + d.fechaInicio + ' a ' + d.fechaFin + ')');
  ok(d.ejecutor === 'Persona Ejecutora' && d.revisor === 'Persona Revisora' && d.aprobador === 'Persona Aprobadora', 'F1: ejecutor de la ficha, revisor y aprobador del libro de personas');
  ok(r.cierre && r.cierre.alcance === 'protocolo' && r.cierre.conclusion === 'Cierre del protocolo ficticio' && r.cierre.resultado === 'PASA', 'F1: cierre = el del protocolo');
  ok(!('proximosPasos' in d), 'F1: sin proximosPasos');
  ok(JSON.stringify(st) === antes, 'F1: no modifica el estado recibido');
  ok(JSON.stringify(datos('p1', copia(st))) === JSON.stringify(r), 'F1: determinista (misma entrada, mismo resultado)');
}
{ // F2: sin HLRA
  const r = datos('p1', sinDoc(base(), 'HLRA'));
  ok(!r.ok && nombres(r).join() === 'Categoría GAMP,Criticidad GxP' && /HLRA/.test(r.faltantes[0].origen) && /Resultado IRO/.test(r.faltantes[1].origen), 'F2: sin HLRA faltan GAMP y criticidad y se nombra el HLRA (' + nombres(r) + ')');
  const st = sinDoc(base(), 'HLRA'); st.systemInfo.categoriaGamp = 'Categoría 5';
  const r2 = datos('p1', st);
  ok(!r2.ok && nombres(r2).join() === 'Criticidad GxP', 'F2: sin HLRA la categoria sale de la ficha (5) pero la criticidad sigue faltando (' + nombres(r2) + ')');
}
{ // F3: VP
  const r = datos('p1', sinDoc(base(), 'VP'));
  ok(!r.ok && nombres(r).join() === 'Marco regulatorio,Alcance' && r.faltantes.every(f => /plan de validación \(VP\)/.test(f.origen)), 'F3: sin VP faltan marco y alcance, con el VP nombrado');
  const st = base(); st.packageDocs = st.packageDocs.filter(d => d.type !== 'VP').concat([vp('', ['x'])]);
  ok(nombres(datos('p1', st)).join() === 'Marco regulatorio', 'F3: VP sin marco: solo falta el marco');
  const st2 = base(); st2.packageDocs = st2.packageDocs.filter(d => d.type !== 'VP').concat([vp('Marco', [' ', ''])]);
  ok(nombres(datos('p1', st2)).join() === 'Alcance', 'F3: VP con alcance vacio: solo falta el alcance');
}
{ // F4: cierre
  const st = base(); st.protocols[0].finalized = false;
  const r = datos('p1', st);
  ok(!r.ok && nombres(r).join() === 'Cierre del protocolo POQ-FIC-001' && /finalizarlo/.test(r.faltantes[0].origen), 'F4: protocolo sin finalizar -> falta el cierre (' + nombres(r) + ')');
  const st2 = base(); st2.protocols[0].conclusion = '  ';
  ok(nombres(datos('p1', st2)).join() === 'Cierre del protocolo POQ-FIC-001', 'F4: finalizado sin conclusion -> falta el cierre');
  const st3 = base(); st3.protocols = []; st3.projectData = { finalized: true, conclusion: 'Cierre del proyecto', resultado: 'PASA', finalizedDate: '2026-03-09T00:00:00Z' }; st3.groups = [{ id: 'g1' }];
  const r3 = datos(null, st3);
  ok(nombres(r3).join() === 'Código del informe' && !r3.ok, 'F4: sin protocolos: la conclusion es la del proyecto y el codigo del informe falta (' + nombres(r3) + ')');
  const st4 = copia(st3); st4.projectData.finalized = false;
  ok(nombres(datos(null, st4)).includes('Cierre del proyecto'), 'F4: sin protocolos y proyecto sin finalizar -> falta el cierre del proyecto');
}
{ // F5: fechas
  const st = base(); st.tests[0].finalizedDate = undefined;
  const r = datos('p1', st);
  ok(r.ok && r.datos.fechaInicio === '2026-03-02' && r.datos.fechaFin === '2026-03-03', 'F5: solo capturas: la ultima (02:30 UTC) cae el dia anterior en hora de Argentina (' + r.datos.fechaFin + ')');
  const st2 = base(); st2.tests[0].evidences = [{ isEmpty: true, captureTimestamp: '2026-03-01T00:00:00Z' }, { timestamp: '2026-03-01T00:00:00Z' }];
  const r2 = datos('p1', st2);
  ok(r2.ok && r2.datos.fechaInicio === '2026-03-06' && r2.datos.fechaFin === '2026-03-06', 'F5: las evidencias vacias o sin fecha de captura no cuentan; sin capturas valen los cierres de prueba');
  const st3 = base(); st3.tests[0].evidences = []; st3.tests[0].finalizedDate = '';
  ok(nombres(datos('p1', st3)).join() === 'Fechas de inicio y de fin', 'F5: sin ninguna fecha real -> faltan las fechas');
}
{ // F6: personas
  const st = base(); st.executor = ''; st.tests[0].evidences = [{ captureTimestamp: '2026-03-02T13:00:00Z', executor: 'Persona Unica' }, { captureTimestamp: '2026-03-02T14:00:00Z', executor: 'Persona Unica' }];
  ok(datos('p1', st).datos.ejecutor === 'Persona Unica', 'F6: sin ejecutor en la ficha, el unico ejecutor de las evidencias');
  st.tests[0].evidences.push({ captureTimestamp: '2026-03-02T15:00:00Z', executor: 'Otra Persona' });
  ok(nombres(datos('p1', st)).join() === 'Ejecutor', 'F6: dos ejecutores distintos y ninguno en la ficha -> falta el ejecutor');
  const st2 = base(); st2.systemInfo.revisor = 'Revisora de la Ficha'; st2.systemInfo.aprobador = 'Aprobadora de la Ficha';
  const d2 = datos('p1', st2).datos;
  ok(d2.revisor === 'Revisora de la Ficha' && d2.aprobador === 'Aprobadora de la Ficha', 'F6: revisor y aprobador de la ficha tienen prioridad sobre el libro de personas');
  const st3 = base(); st3.packageDocs = st3.packageDocs.filter(d => d.type !== 'PEOPLE').concat([gente(['Revisor A', 'Revisor técnico'], ['Revisor B', 'Revisor de calidad'], ['Persona Elabora', 'Elaboró y aprobó'])]);
  const d3 = datos('p1', st3).datos;
  ok(d3.revisor === '' && d3.aprobador === '', 'F6: dos revisores posibles o un rol «elaboró y aprobó»: no se elige a nadie (revisor/aprobador son opcionales)');
}
{ // F7: codigo y version
  const st = sinDoc(base(), 'IOQ');
  ok(datos('p1', st).datos.documentCode === 'IOQ-FIC-001', 'F7: sin informe en el paquete, el codigo del protocolo POQ pasa a IOQ');
  const st2 = sinDoc(base(), 'IOQ'); st2.protocols[0].code = 'PROTOCOLO-7';
  ok(nombres(datos('p1', st2)).join() === 'Código del informe', 'F7: codigo de protocolo sin la forma PXX- y sin informe -> falta el codigo (no se inventa)');
  const st3 = base(); st3.systemInfo.versionSistema = ''; st3.packageDocs.push(protoDoc('9.9'));
  ok(datos('p1', st3).datos.version === '9.9', 'F7: sin version en la ficha, la del protocolo cargado (package.systemVersion)');
  const st4 = base(); st4.systemInfo.versionSistema = '';
  ok(nombres(datos('p1', st4)).join() === 'Versión del sistema', 'F7: sin version en ningun lado -> falta');
  const st5 = base(); st5.systemInfo.cliente = ''; const d5 = datos('p1', st5).datos;
  ok(d5.empresa === 'Otra Empresa', 'F7: sin cliente, la empresa de la ficha');
}
{ // F8: varios faltantes juntos, escapes y criticidad
  const st = base(); st.packageDocs = []; st.protocols[0].finalized = false; st.systemInfo.versionSistema = ''; st.systemInfo.cliente = ''; st.systemInfo.empresa = ''; st.executor = ''; st.tests[0].evidences[0].executor = '';
  const r = datos('p1', st);
  ok(!r.ok && r.faltantes.length === 8, 'F8: todos los faltantes juntos en una sola respuesta (' + r.faltantes.length + ': ' + nombres(r) + ')');
  ok(r.faltantes.every(f => f.dato && f.origen), 'F8: cada faltante dice el dato y el origen');
  const m = mensaje([{ dato: 'Cierre del protocolo <img src=x onerror=1>', origen: 'el "cierre" & más' }]);
  ok(!/<img/.test(m) && /&lt;img/.test(m) && /&quot;cierre&quot; &amp; más/.test(m), 'F8: el aviso escapa lo que viene de datos');
  const st2 = base(); st2.packageDocs[0] = hlra(); st2.packageDocs[0].data.secciones = [{ tipo: 'box-resultado-rai', nivel: 'ALTO', calculo: 'sin numero' }];
  ok(datos('p1', st2).datos.criticidad === 'Alto', 'F8: criticidad sin valor de IRO legible: solo el nivel');
  ok(!datos('zzz', base()).ok && nombres(datos('zzz', base())).includes('Protocolo'), 'F8: protocolo inexistente -> falta el protocolo');
  const stv = base(); stv.tests = [];
  ok(nombres(datos('p1', stv)).includes('Pruebas ejecutadas'), 'F8: protocolo sin pruebas -> faltan las pruebas');
}

// ---------- Parte 2: la pantalla ----------
(async () => {
  const s = await A.arrancar({ auth: false });
  let browser;
  try {
    ok(true, 'servidor aislado arriba en ' + s.port);
    browser = await A.chromium.launch();
    const contexto = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const errores = [];
    const p = await contexto.newPage();
    p.on('pageerror', e => errores.push(String(e)));
    p.on('console', m => { if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) errores.push('consola: ' + m.text()); });
    await p.goto(s.base + '/index.html', { waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects, null, { timeout: 30000 });
    await esperar(2500);
    await p.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Planilla ficticia' }).catch(() => {}));
    await esperar(3500); await p.waitForLoadState('domcontentloaded');
    ok(!!(await hasta(() => p.evaluate(() => window.ValidationSuite.projects.getActiveId()))), 'proyecto creado');
    await hasta(() => p.evaluate(() => typeof exportProject === 'function' && typeof packageDocs !== 'undefined'));

    ok(await p.evaluate(() => !document.getElementById('modalExportProject') && !document.getElementById('projectDocCode') && !document.getElementById('btnConfirmExportProject')), 'el formulario de exportar proyecto ya no existe en la pagina');
    ok(await p.evaluate(() => ['prefillProjectExportModal', 'validateAndGetProjectExportData', 'saveProjectExportDefaults', 'getExportConfigFromUI', 'updateProjectCharCounters'].every(n => typeof window[n] === 'undefined')), 'las funciones del formulario ya no existen');

    // Escenario inventado: dos protocolos (POQ finalizado, PIQ sin finalizar), HLRA, VP, informe IOQ y libro de personas.
    const armar = (op) => p.evaluate((o) => {
      const ponerCampo = (i, v) => { const e = document.getElementById(i); if (e) e.value = v; };
      ponerCampo('empresa', 'Otra Empresa S.A.'); ponerCampo('cliente', 'Laboratorios Ficticios S.A.'); ponerCampo('nombreSistema', 'Sistema Ficticio');
      ponerCampo('codigoSistema', 'SIS-FIC'); ponerCampo('versionSistema', '2.4'); ponerCampo('ejecutor', 'Persona Ejecutora'); ponerCampo('revisor', 'Persona Revisora'); ponerCampo('aprobador', '');
      protocols.length = 0; groups.length = 0; tests.length = 0; packageDocs.length = 0;
      protocols.push({ id: 'p1', code: 'POQ-FIC-001', name: 'Protocolo operativo ficticio', type: 'POQ', finalized: true, conclusion: 'Conclusion del cierre del protocolo operativo ficticio.', resultado: 'PASA', finalizedDate: '2026-03-08T12:00:00.000Z' });
      protocols.push({ id: 'p2', code: 'PIQ-FIC-001', name: 'Protocolo de instalacion ficticio', type: 'PIQ', finalized: false, conclusion: '', resultado: '' });
      groups.push({ id: 'g1', name: 'Carpeta operativa', protocolId: 'p1', finalized: true, conclusion: 'Conclusion de carpeta ficticia', resultado: 'PASA' });
      groups.push({ id: 'g2', name: 'Carpeta de instalacion', protocolId: 'p2', finalized: false, conclusion: '', resultado: '' });
      const mk = (id, nombre, gid, cap, fin) => ({ id, name: nombre, tcId: 'TC-' + id, groupId: gid, finalized: true, resultado: 'PASA', conclusion: 'Conclusion de la prueba ficticia', finalizedDate: fin, executor: 'Persona Ejecutora',
        evidences: [{ step: 1, uid: 'u' + id, description: 'Paso ficticio', operacion: 'Operacion', resultado: 'PASA', executor: 'Persona Ejecutora', captureTimestamp: cap, timestamp: cap, hasImage: false, isEmpty: false }] });
      tests.push(mk('t1', 'Prueba uno', 'g1', '2026-03-02T13:00:00.000Z', '2026-03-06T15:00:00.000Z'));
      tests.push(mk('t3', 'Prueba de instalacion', 'g2', '2026-02-20T13:00:00.000Z', '2026-02-21T13:00:00.000Z'));
      activeProtocolId = 'p1';
      const doc = (type, code, data) => packageDocs.push({ type, code, version: '1.0', title: code, data: Object.assign({ type }, data), fileName: '', loadedAt: '2026-03-01T00:00:00Z', derivedRefs: null });
      doc('HLRA', 'HLRA-FIC', { document: { code: 'HLRA-FIC', gampCategory: 'GAMP 4 — Software configurado' }, secciones: [{ tipo: 'box-resultado-rai', titulo: 'Resultado IRO', calculo: '2 × 3 × 1 = 6', nivel: 'BAJO-MEDIO' }] });
      if (!o.sinVP) doc('VP', 'VP-FIC', { document: { code: 'VP-FIC', normativeFramework: o.sinMarco ? '' : 'Marco normativo ficticio: GAMP 5 y principios de integridad de datos' }, secciones: [{ tipo: 'lista-incluido-excluido', titulo: 'ALCANCE', incluido: ['Alcance ficticio linea uno', 'Alcance ficticio linea dos'], excluido: [] }] });
      doc('IOQ', 'IOQ-FIC-777', { document: { code: 'IOQ-FIC-777' } });
      doc('PEOPLE', 'PEOPLE', { personas: [{ nombre: 'Persona Aprobadora', rol: 'Aprobador del documento' }] });
      projectData.finalized = true; projectData.conclusion = 'Conclusion del PROYECTO que no debe salir en el informe'; projectData.resultado = 'PASA'; projectData.finalizedDate = '2026-03-09T12:00:00.000Z';
      // captura del documento que arma pdfMake, observador de modales y avisos
      window.__def = null; window.__fin = null; window.__nombre = null; window.__modales = [];
      window.pdfMake.createPdf = (d) => { window.__def = JSON.stringify(d); return { download(n) { window.__nombre = n; } }; };
      window.showWatermarkPicker = () => Promise.resolve(null);
      if (!window.__obs) {
        window.__obs = new MutationObserver((ms) => ms.forEach((m) => { const t = m.target; if (t.classList && t.classList.contains('modal') && t.classList.contains('active')) window.__modales.push(t.id); }));
        window.__obs.observe(document.body, { subtree: true, attributes: true, attributeFilter: ['class'] });
      }
    }, op || {});
    const exportar = async (codigoProtocolo) => {
      await p.evaluate(() => { document.querySelectorAll('.drp-dialog-overlay').forEach(e => e.remove()); exportProject().then((r) => { window.__fin = r === undefined ? 'undef' : String(r); }); });
      const boton = p.locator('button', { hasText: codigoProtocolo }).first();
      await boton.waitFor({ timeout: 20000 });
      await boton.click();
      await hasta(() => p.evaluate(() => window.__fin !== null || !!document.querySelector('.drp-dialog-message')), 30000, 200);
    };
    // cierra el aviso (exportProject espera el Aceptar) y deja terminar la exportacion
    const aceptar = async () => { await p.evaluate(() => { const b = document.getElementById('drpDialogOk'); if (b) b.click(); }); await hasta(() => p.evaluate(() => window.__fin !== null), 15000, 200); };
    const aviso = () => p.evaluate(() => { const m = document.querySelector('.drp-dialog-message'); const t = document.querySelector('.drp-dialog-title'); return m ? { msg: m.textContent, html: m.innerHTML, titulo: t ? t.textContent : '' } : null; });

    // (a) proyecto completo
    await armar();
    await exportar('POQ-FIC-001');
    const av0 = await aviso();   // el unico aviso posible es el de la imagen que falta (las evidencias inventadas no llevan imagen)
    await aceptar();
    const def = await p.evaluate(() => window.__def);
    ok(!!def, '(a) se genero el PDF');
    ok((await p.evaluate(() => window.__fin)) === 'true' && !!(await p.evaluate(() => window.__nombre)), '(a) exportProject devolvio true y se descargo un archivo (' + (await p.evaluate(() => window.__nombre)) + ')');
    ok((await p.evaluate(() => window.__modales)).length === 0, '(a) no se abrio ningun modal ni formulario durante la exportacion');
    ok(!av0 || (/Faltó 1 imagen/.test(av0.msg) && !/Faltan datos/.test(av0.titulo)), '(a) no hubo aviso de datos faltantes' + (av0 ? ' (solo el de la imagen inventada: ' + av0.msg.slice(0, 60) + ')' : ''));
    const t = def || '';
    const tiene = (x, m) => ok(t.includes(x), '(a) el PDF lleva ' + m + ' (' + x + ')');
    tiene('IOQ-FIC-777', 'el codigo del informe');
    tiene('2.4', 'la version del sistema');
    tiene('Laboratorios Ficticios S.A.', 'la empresa');
    tiene('Cat. 4 - Bajo-Medio (IRO 6)', 'categoria GAMP y criticidad');
    tiene('Marco normativo ficticio: GAMP 5 y principios de integridad de datos', 'el marco regulatorio del VP');
    tiene('Alcance ficticio linea uno\\nAlcance ficticio linea dos', 'el alcance del VP');
    tiene('2026-03-02', 'la fecha de inicio'); tiene('2026-03-06', 'la fecha de fin');
    tiene('Persona Ejecutora', 'el ejecutor'); tiene('Persona Revisora', 'el revisor'); tiene('Persona Aprobadora', 'el aprobador (libro de personas)');
    tiene('Conclusion del cierre del protocolo operativo ficticio.', 'la conclusion del cierre del protocolo');
    tiene('CONCLUSIÓN DEL CIERRE DEL PROTOCOLO', 'el titulo de la hoja de cierre');
    ok(!/PRÓXIMOS PASOS/i.test(t) && !/PROXIMOS PASOS/i.test(t), '(a) el PDF no tiene «Próximos pasos»');
    ok(!t.includes('Conclusion del PROYECTO'), '(a) la conclusion del proyecto no sale en el informe del protocolo');
    ok(!t.includes('Prueba de instalacion'), '(a) solo las pruebas del protocolo elegido');

    // (a2) sin informe en el paquete: el codigo sale del protocolo
    await armar(); await p.evaluate(() => { const i = packageDocs.findIndex(d => d.type === 'IOQ'); packageDocs.splice(i, 1); });
    await exportar('POQ-FIC-001'); await aceptar();
    ok(((await p.evaluate(() => window.__def)) || '').includes('IOQ-FIC-001'), '(a2) sin informe en el paquete, el codigo es el del protocolo con I (IOQ-FIC-001)');

    // (b) sin VP
    await armar({ sinVP: true });
    await exportar('POQ-FIC-001');
    let av = await aviso();
    await aceptar();
    ok(!(await p.evaluate(() => window.__def)) && (await p.evaluate(() => window.__fin)) === 'null', '(b) sin VP: no se genera el PDF y exportProject devuelve null');
    ok(av && /Marco regulatorio/.test(av.msg) && /Alcance/.test(av.msg) && /plan de validación \(VP\)/.test(av.msg), '(b) sin VP: el aviso nombra el marco, el alcance y el VP: ' + (av && av.msg.slice(0, 220)));
    ok(av && !/Código|Versión|Empresa|Ejecutor|GAMP|Criticidad|Cierre/.test(av.msg.replace(/Marco regulatorio|Alcance/g, '')), '(b) sin VP: no lista datos que si estan');
    ok(av && /^Faltan datos/.test(av.titulo), '(b) titulo del aviso: ' + (av && av.titulo));
    ok((await p.evaluate(() => window.__modales)).length === 0, '(b) sin formularios tampoco cuando falta un dato');
    // (b2) VP sin marco
    await armar({ sinMarco: true });
    await exportar('POQ-FIC-001');
    av = await aviso();
    await aceptar();
    ok(!(await p.evaluate(() => window.__def)) && av && /Marco regulatorio/.test(av.msg) && !/Alcance/.test(av.msg), '(b2) VP sin marco: avisa solo del marco y no genera el PDF');

    // (c) protocolo sin finalizar
    await armar();
    await exportar('PIQ-FIC-001');
    av = await aviso();
    await aceptar();
    ok(!(await p.evaluate(() => window.__def)) && av && /Cierre del protocolo PIQ-FIC-001/.test(av.msg) && /finalizarlo/.test(av.msg), '(c) protocolo sin finalizar: avisa que falta su cierre y no genera el PDF: ' + (av && av.msg.slice(0, 200)));

    ok(errores.length === 0, 'sin errores de pagina ni de consola' + (errores.length ? ' ' + JSON.stringify(errores) : ''));
  } catch (e) {
    console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    const parado = await s.detener();
    ok(parado, 'servidor detenido (puerto ' + s.port + ' sin escucha)');
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
