// Textos de usuario sin escapar en la pagina clasica (hallazgo H-1 del diagnostico 03).
// Siembra un proyecto con cargas de ataque en cada campo de texto que escribe una persona (nombre de prueba, carpeta,
// protocolo, descripcion, ejecutor, titulo de tabla, nombre de archivo, etc.), abre las pantallas clasicas principales
// (ejecucion, arbol de pruebas, detalle, evidencias, comparar, mover, menus, exportacion, dossier, desvios, lista de
// proyectos) y comprueba que NINGUNA carga se ejecuta (window.__xss nunca se define) y que el texto se ve literal.
// Servidor aislado en modo desarrollo (base temporal), puerto libre del rango de prueba. Nunca toca el servidor real.
const { spawn } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const { chromium, pythonExe } = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
const { listoOFalla } = require(path.resolve(SRV, 'tests', '_listo.cjs'));
const PY = pythonExe();
const prueba = (p) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
const libre = async () => { const d = Number(process.env.SV_PUERTO_BASE) || 12930; for (let p = d; p < d + 40; p++) if (await prueba(p)) return p; throw new Error('sin puerto libre'); };
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
async function hasta(fn, ms = 15000, paso = 300) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { try { const v = await fn(); if (v) return v; } catch (_) {} await esperar(paso); }
  return null;
}

const ID_T2 = "t2');(window.__xss=window.__xss||[]).push('test-id');//";
const ID_G2 = "g2');(window.__xss=window.__xss||[]).push('carpeta-id');//";

(async () => {
  const port = await libre();
  if ([11294, 11295, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_esc_'));
  const env = { ...process.env, DATA_DIR: tmp, DB_PATH: path.join(tmp, 't.db'), ALLOW_NO_AUTH: 'true', PORT: String(port), DATABASE_URL: '' };
  delete env.AUTH_SECRET_KEY;
  const log = fs.openSync(path.join(tmp, 'server.log'), 'w');
  const srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    let arriba = false;
    try { arriba = await listoOFalla(srv, base, port, path.join(tmp, 'server.log')); } catch (e) { console.log('FALLA ' + e.message); fallos++; }
    ok(arriba, 'servidor aislado arriba en ' + port);
    browser = await chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const p = await ctx.newPage();
    const errores = [];
    p.on('pageerror', e => errores.push(String(e)));
    p.on('dialog', d => { if (d.type() === 'beforeunload') { d.accept().catch(() => {}); return; } errores.push('dialogo: ' + d.message()); d.dismiss().catch(() => {}); });
    await p.goto(base + '/index.html', { waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects, null, { timeout: 30000 });
    await esperar(2500);
    const NOMBRE_PROYECTO = 'Planilla de estabilidad "><img src=x onerror="(window.__xss=window.__xss||[]).push(' + "'proyecto-nombre'" + ')">';
    await p.evaluate((n) => window.ValidationSuite.projects.createNew({ name: n }).catch(() => {}), NOMBRE_PROYECTO);
    await esperar(3500); await p.waitForLoadState('domcontentloaded');
    const PID = await hasta(() => p.evaluate(() => window.ValidationSuite.projects.getActiveId()));
    ok(!!PID, 'proyecto creado (' + PID + ')');

    // Siembra: cada campo lleva su propia carga para saber cual se ejecuto.
    await p.evaluate(({ ID_T2, ID_G2 }) => {
      // Dos formas de ataque por campo: una rompe el HTML (etiqueta con onerror, cierre de atributo) y la otra intenta
      // salir de una cadena JS dentro de onclick="f('...')". Cada una anota en window.__xss el campo que se ejecuto.
      const marca = (c) => "(window.__xss=window.__xss||[]).push('" + c + "')";
      const ph = (c) => '"><img src=x onerror="' + marca(c) + '"><script>' + marca(c + '-script') + '</script>';
      
      protocols.push({ id: 'p1', code: 'PIQ-' + ph('proto-code'), name: ph('proto-nombre'), type: 'IQ', finalized: false });
      groups.push({ id: 'g1', name: ph('carpeta-nombre'), protocolId: 'p1', finalized: false });
      groups.push({ id: ID_G2, name: 'Carpeta con id raro', protocolId: 'p1', finalized: false });
      const c = document.createElement('canvas'); c.width = 120; c.height = 80;
      c.getContext('2d').fillStyle = '#39c'; c.getContext('2d').fillRect(0, 0, 120, 80);
      const img = c.toDataURL('image/png');
      const ev = (step, extra) => Object.assign({ step, uid: 'u' + step, isEmpty: false, image: img, resultado: 'PASA', timestamp: new Date().toISOString(),
        size: '1 KB', dimensions: '120x80', executor: ph('ev-ejecutor'), description: ph('ev-descripcion'), operacion: ph('ev-operacion'),
        usuarioPrueba: ph('ev-usuario'), rolPrueba: ph('ev-rol'), criterioRef: ph('ev-criterio'), testName: ph('ev-testname') }, extra || {});
      const t1 = { id: 't1', tcId: 'TC-' + ph('test-tcid'), name: ph('test-nombre'), groupId: 'g1', finalized: false, evidences: [
        ev(1, { exif: { originalFileName: ph('exif-archivo'), relativePath: ph('exif-ruta'), cameraMake: ph('exif-marca'), cameraModel: ph('exif-modelo') } }),
        ev(2, { isEmpty: true, image: null, description: ph('placeholder-descripcion') }),
        ev(3, { type: 'table', image: null, title: ph('tabla-titulo'), rows: 1, cols: 1, tableHTML: '<table><tr><td>celda ' + ph('tabla-celda') + '</td></tr></table>', executor: ph('tabla-ejecutor') }),
        ev(4, { image: null, hasImage: true, _imgFailed: true, description: ph('fallida-descripcion') }),
        ev(5, { resultado: 'NO PASA', description: ph('nopasa-descripcion'), observaciones: ph('nopasa-obs') }),
        ev(6, { description: ph('sexta-descripcion') }) ] };
      const t2 = { id: ID_T2, tcId: 'TC-2', name: 'Prueba con id raro', groupId: ID_G2, finalized: false, evidences: [ev(1)] };
      const t3 = { id: 't3', tcId: 'TC-3', name: ph('suelta-nombre'), groupId: '', finalized: false, evidences: [ev(1, { resultado: 'NO PASA' })] };
      tests.push(t1, t2, t3);
      const set = (id, v) => { const e = document.getElementById(id); if (e) e.value = v; };
      set('empresa', ph('sistema-empresa')); set('nombreSistema', ph('sistema-nombre')); set('proveedor', ph('sistema-proveedor')); set('ejecutor', ph('sistema-ejecutor'));
      packageDocs.length = 0;
      packageDocs.push({ id: 'pd1', type: 'PIQ', code: 'PIQ-' + ph('doc-codigo'), title: ph('doc-titulo'), version: ph('doc-version'), status: 'draft', data: {} });
    }, { ID_T2, ID_G2 });
    await p.evaluate(async () => { await saveToStorage(); });
    await esperar(1500);
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects, null, { timeout: 30000 });
    await esperar(3000);

    const nPruebas = await p.evaluate(() => tests.length);
    ok(nPruebas === 3, 'la siembra sobrevivio a la recarga (' + nPruebas + ' pruebas)');
    const LIT = /onerror=/;     // el texto del ataque aparece tal cual (como texto) y no como etiqueta
    const literal = async (msg, sel) => {
      const t = await p.evaluate((q) => Array.from(document.querySelectorAll(q)).map(e => e.textContent).join(' | '), sel);
      ok(LIT.test(t), 'se ve literal: ' + msg);
    };
    const intento = async (nombre, fn) => { try { await p.evaluate(fn, { ID_T2, ID_G2 }); } catch (e) { errores.push(nombre + ': ' + e.message); } await esperar(500); };

    // 1. Arbol y detalle de la prueba
    await intento('arbol', () => { renderTests(); });
    await intento('detalle', () => { selectTest('t1'); });
    await esperar(800);
    const textoDetalle = await p.evaluate(() => (document.getElementById('workArea') || {}).textContent || '');
    ok(/<img src=x onerror/.test(textoDetalle), 'el nombre de la prueba y las descripciones se ven literales en el detalle');
    const textoArbol = await p.evaluate(() => (document.getElementById('testsList') || {}).textContent || '');
    ok(/<img src=x onerror/.test(textoArbol), 'los nombres de protocolo, carpeta y prueba se ven literales en el arbol');

    // 2. Menus contextuales y mover (ids con comillas incluidos)
    await intento('menu-prueba', () => { showTestContextMenu({ stopPropagation() {}, pageX: 5, pageY: 5 }, 't1'); });
    await intento('menu-prueba-id-raro', ({ ID_T2 }) => { showTestContextMenu({ stopPropagation() {}, pageX: 5, pageY: 5 }, ID_T2); });
    await intento('menu-protocolo', () => { showProtocolContextMenu({ stopPropagation() {}, pageX: 5, pageY: 5 }, 'p1'); });
    await intento('menu-carpeta', ({ ID_G2 }) => { showGroupContextMenu({ stopPropagation() {}, pageX: 5, pageY: 5 }, ID_G2); });
    await intento('mover-prueba', () => { showMoveTestModal('t1'); });
    await literal('el modal de mover prueba (nombre de carpeta)', '#customModal');
    await intento('cerrar', () => { closeCustomModal(); });
    await intento('mover-prueba-2', ({ ID_T2 }) => { showMoveTestModal(ID_T2); });
    await intento('cerrar', () => { closeCustomModal(); });
    await intento('mover-evidencia', () => { selectTest('t1'); showMoveEvidenceModal(0); });
    await literal('el modal de mover evidencia (nombre de prueba)', '#customModal');
    await intento('cerrar', () => { closeCustomModal(); });
    await intento('insertar-antes', () => { showInsertBeforeModal(0); });
    await intento('cerrar', () => { try { closeCustomModal(); } catch (e) {} });
    await intento('tipo-protocolo', () => { editProtocolType('p1'); });
    await literal('el modal de tipo de protocolo', '#customModal');
    await intento('cerrar', () => { try { closeCustomModal(); } catch (e) {} });

    // 3. Evidencias: pantalla completa, comparar
    await intento('pantalla-completa', () => { openEvidenceFullsize('t1', 1); });
    await intento('cerrar', () => { closeEvidenceFullsize(); });
    await intento('comparar-selector', () => { openCompareModal(1); });
    await literal('el selector de comparar (descripcion)', '#compare-picker-overlay');
    await intento('comparar', () => { renderCompareModal(1, 5); });
    await literal('la comparacion (descripcion)', '#compare-modal');
    await intento('limpiar', () => { document.querySelectorAll('#compare-modal,#compare-picker-overlay').forEach(e => e.remove()); });

    // 4. Exportacion, dossier, desvios, proyectos
    await intento('selectores-exportacion', () => { populateTestSelector(); populateFolderSelector(); });
    const opciones = await p.evaluate(() => Array.from(document.querySelectorAll('#testSelector option, #folderSelector option')).map(o => o.textContent).join(' | '));
    ok(/onerror=/.test(opciones), 'se ve literal: las opciones de los selectores de exportacion');
    await intento('zip', () => { openZipExportModal(); });
    await intento('dossier', () => { openDossierPanel(); renderPackagePanel(); });
    await literal('el panel del paquete (codigo del documento)', '#packageList');
    await intento('desvios', () => { updateDesviosBadge(); showDesviosPanel(); });
    await literal('el panel de desvios', '#desviosList');
    await intento('proyectos', () => { if (window.ValidationSuite.projectsUI && window.ValidationSuite.projectsUI.openModal) window.ValidationSuite.projectsUI.openModal(); });
    await esperar(1500);
    // Pantalla de proyecto: la lista de proyectos del servidor
    await intento('proyectos-lista', () => { const b = document.querySelector('[onclick*="openProjectsModal"],#btnProyectos,#btnProjects'); if (b) b.click(); });
    await esperar(1500);
    await intento('tabla-editor', () => { selectTest('t1'); editTable(2); });
    await esperar(800);

    // Recorrido por las pruebas con un click real (la de id raro prueba el onclick del arbol)
    await intento('click-id-raro', ({ ID_T2 }) => { selectTest(ID_T2); });
    // click real en el menu de la prueba de id raro y en su opcion "Mover a carpeta": el id con comillas debe llegar entero
    const clickReal = await p.evaluate(() => {
      const it = Array.from(document.querySelectorAll('.test-item')).find(e => /Prueba con id raro/.test(e.textContent));
      const b = it && it.querySelector('.test-menu-btn'); if (b) { b.click(); return true; } return false; });
    ok(clickReal, 'se pudo hacer click en el menu de la prueba con id raro del arbol');
    await esperar(300);
    const abrio = await p.evaluate(() => { const b = Array.from(document.querySelectorAll('.context-menu button')).find(x => /Mover a carpeta/.test(x.textContent)); if (!b) return false; b.click(); return !!document.getElementById('customModal'); });
    ok(abrio, 'la opcion del menu con id raro funciona (el id llega entero a la funcion)');
    await esperar(800);

    // El saneado de tablas no se deja tapar la propiedad `attributes` (un <form> con un hijo name="attributes")
    const saneado = await p.evaluate(() => sanitizarHtmlTabla(
      '<form onmouseover="window.__xss=[\'form\']"><input name="attributes"><table><tr><td onclick="x()">a</td></tr></table></form>' +
      '<button form="f1" formaction="https://x.invalid/">z</button><div onmouseover="x()"><noscript><p title="</noscript><img src=x onerror=x()>"></noscript>b</div><table><tr><td>c</td></tr></table>'));
    ok(!/onmouseover|onclick|onerror|<form|<noscript|formaction| form=/i.test(saneado), 'el saneado de tablas quita manejadores, <form> y <noscript> (' + saneado.slice(0, 120) + ')');
    ok(/<td>c<\/td>/.test(saneado), 'el saneado de tablas conserva la tabla');

    const xss = await p.evaluate(() => window.__xss);
    ok(xss === undefined, 'ninguna carga se ejecuto (window.__xss ' + (xss === undefined ? 'sin definir' : 'DEFINIDO por: ' + JSON.stringify([...new Set(xss)])) + ')');
    ok(errores.filter(e => /dialogo/.test(e)).length === 0, 'ninguna carga abrio un dialogo ' + errores.filter(e => /dialogo/.test(e)).join(' | '));
    if (errores.length) console.log('  (avisos no fatales: ' + errores.slice(0, 6).join(' | ') + ')');
  } catch (e) { console.log('ERROR', e.stack || e.message); fallos++; }
  finally {
    try { if (browser) await browser.close(); } catch (_) {}
    try { require('child_process').execFileSync('taskkill', ['/PID', String(srv.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) { try { srv.kill(); } catch (__) {} }
  }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
