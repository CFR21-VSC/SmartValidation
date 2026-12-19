// Prueba e2e del panel Agentes (panel derecho, esqueleto): pagina clasica directa e incrustada.
// Servidor aislado (sin autenticacion, base y datos en carpeta temporal), datos inventados, un solo navegador.
const fs = require('fs'), path = require('path'), os = require('os');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;
const hasta = async (f, ms = 30000, paso = 250) => { const t = Date.now(); while (Date.now() - t < ms) { const v = await f(); if (v) return v; await esperar(paso); } return null; };
const CAPTURA = process.env.SV_CAPTURA_AGENTES || '';
const CLAVE = 'smartValidation.agentsPanel.collapsed';
const CAP_T16 = process.env.SV_CAPTURA_T16 || '';   // carpeta de las capturas de la tarea 16 (1700x950)

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_agentes_'));
  const guion = path.join(tmp, 'guion.json'), descripcion = path.join(tmp, 'descripcion.txt');
  execFileSync(A.PY, [path.join(__dirname, '_guion_agentes.py'), guion, descripcion]);
  ok(fs.existsSync(guion) && fs.existsSync(descripcion), 'guion y descripcion de prueba escritos');
  ok(A.archivosLimpios(['js/agents-panel.js']).length === 0, 'js/agents-panel.js sin innerHTML, estilos en linea, diálogos ni colores literales');

  const s = await A.arrancar({ auth: false, env: { AGENTES_GUION: guion } });
  let apagado = null, browser;
  try {
    ok(true, 'servidor aislado arriba en ' + s.port);
    browser = await A.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1600, height: 900 } });
    const errores = [];
    // Los bloques de los agentes nacen plegados: esta prueba ejercita el trabajo de Gampi, asi que se lo despliega una vez por pagina.
    // El plegado en si se prueba en panel-plegado.e2e.cjs.
    await ctx.addInitScript(() => {
      let hecho = false;
      const mo = new MutationObserver(() => {
        if (hecho) return;
        const b = document.querySelector('#agentsPanelBody .ap-bloque-gampi .ap-bloque-cab');
        if (b) { hecho = true; if (b.getAttribute('aria-expanded') !== 'true') b.click(); }
      });
      document.addEventListener('DOMContentLoaded', () => mo.observe(document.documentElement, { childList: true, subtree: true }));
    });
    const abrir = async (base, url) => {
      const p = await ctx.newPage();
      p.on('pageerror', e => errores.push(String(e)));
      p.on('console', m => { if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) errores.push('consola: ' + m.text()); });
      await p.goto(base + url, { waitUntil: 'domcontentloaded' });
      await p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects, null, { timeout: 30000 });
      return p;
    };
    const caja = (p, sel) => p.evaluate((q) => { const e = document.querySelector(q); if (!e) return null; const r = e.getBoundingClientRect(); return { x: r.x, w: r.width, h: r.height, d: getComputedStyle(e).display }; }, sel);
    const abrirDoc = (p, tipo) => p.evaluate((t) => {
      const code = t + '-001';
      if (!window.packageDocs.some(d => d.code === code)) window.packageDocs.push({ type: t, code, version: '1', data: { type: t, document: { code, title: 'Documento de prueba' } } });
      openValidationSuite();
      const sel = document.getElementById('vsProjectDocSelector');
      sel.value = 'pkg-' + window.packageDocs.findIndex(d => d.code === code);
      sel.dispatchEvent(new Event('change', { bubbles: true }));
    }, tipo);
    const txt = (p, sel) => p.evaluate((q) => { const e = document.querySelector(q); return e ? e.textContent.trim() : null; }, sel);

    // Siembra: un proyecto con su descripcion guardada.
    const sem = await abrir(s.base, '/index.html');
    await esperar(2500);
    await sem.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Planilla de estabilidad' }).catch(() => {}));
    await esperar(3500); await sem.waitForLoadState('domcontentloaded');
    const PID = await hasta(() => sem.evaluate(() => window.ValidationSuite.projects.getActiveId()));
    ok(!!PID, 'proyecto creado');
    const put = await fetch(s.base + '/api/projects/' + PID + '/descripcion', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ descripcion_sistema: fs.readFileSync(descripcion, 'utf8') }) });
    ok(put.ok, 'descripcion de prueba guardada (HTTP ' + put.status + ')');
    await sem.close();

    for (const [etiqueta, url] of [['directa', '/index.html'], ['incrustada', '/index.html?embed=1']]) {
      let p = await abrir(s.base, url);
      await p.evaluate((k) => localStorage.removeItem(k), CLAVE);
      await p.reload({ waitUntil: 'domcontentloaded' });
      await hasta(() => p.evaluate(() => { const e = document.getElementById('agentsPanel'); return e && !e.hidden; }), 30000);
      ok(await p.evaluate(() => { const e = document.getElementById('agentsPanel'); return !!e && !e.hidden && getComputedStyle(e).display !== 'none'; }), `(${etiqueta}) el panel existe y esta visible`);
      ok(await p.evaluate(() => document.getElementById('agentsPanel').getAttribute('aria-label') === 'Agentes' && document.getElementById('agentsPanelTitle').textContent.trim() === 'Agentes'), `(${etiqueta}) titulo Agentes`);
      await esperar(500);
      ok(Math.round((await caja(p, '#agentsPanel')).w) === 40, `(${etiqueta}) cerrado mide 40 px`);
      ok(await p.getAttribute('#btnToggleAgents', 'aria-expanded') === 'false', `(${etiqueta}) el boton dice cerrado`);

      await p.click('#btnToggleAgents'); await esperar(500);
      const ab = await caja(p, '#agentsPanel');
      ok(Math.round(ab.w) === 320, `(${etiqueta}) abierto mide 320 px (mide ${ab.w})`);
      ok(await p.getAttribute('#btnToggleAgents', 'aria-expanded') === 'true', `(${etiqueta}) el boton dice abierto`);
      ok(await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), `(${etiqueta}) sin desborde horizontal`);

      // Sin documento abierto: etapa «inicio», Gampi.
      ok(await txt(p, '#agentsPanelBody .ap-bloque-gampi .ap-nombre') === 'Gampi', `(${etiqueta}) en el inicio el agente es Gampi`);

      if (CAPTURA && etiqueta === 'directa') {
        await hasta(() => p.evaluate(() => { const e = document.getElementById('splashScreen'); return !e || getComputedStyle(e).display === 'none' || getComputedStyle(e).visibility === 'hidden' || e.classList.contains('splash-removed'); }), 20000);
        await esperar(1500);
        await p.screenshot({ path: CAPTURA });
      }

      // Se recuerda abierto tras recargar.
      await p.reload({ waitUntil: 'domcontentloaded' });
      await hasta(() => p.evaluate(() => { const e = document.getElementById('agentsPanel'); return e && !e.hidden; }), 30000);
      await esperar(800);
      ok(!(await p.evaluate(() => document.getElementById('agentsPanel').classList.contains('collapsed'))), `(${etiqueta}) tras recargar sigue abierto`);

      // Documento HLRA abierto.
      await abrirDoc(p, 'HLRA');
      await hasta(async () => await txt(p, '#agentsPanelBody .ap-bloque-gampi .ap-nombre') === 'Gampi' && await p.evaluate(() => window.vsDocumentoAbierto && (window.vsDocumentoAbierto() || {}).type === 'HLRA'), 10000);
      ok(await p.evaluate(() => (window.vsDocumentoAbierto() || {}).type) === 'HLRA', `(${etiqueta}) vsDocumentoAbierto informa HLRA`);
      ok(await txt(p, '#agentsPanelBody .ap-bloque-gampi .ap-nombre') === 'Gampi' && await txt(p, '#agentsPanelBody .ap-bloque-gampi .ap-linea') === 'Categoría GAMP del sistema', `(${etiqueta}) con HLRA: Gampi y su linea`);
      ok(await p.locator('#agentsPanel .ap-bloque-gampi .ap-avatar .pj-chico img[src="/img/personajes/gampi-chico.svg"]').count() === 1 && await p.locator('#agentsPanel .ap-bloque-gampi .ap-presentacion .pj-mediano img[src="/img/personajes/gampi.svg"]').count() === 1, `(${etiqueta}) Gampi: personaje chico en el encabezado y mediano al desplegar`);
      ok(await p.locator('#agentsPanelBody .ap-vacio').count() === 0, `(${etiqueta}) con HLRA no aparece el aviso de etapa sin agente`);

      // Documento URS abierto: sin agente.
      await p.evaluate(() => { closeValidationSuite(); vsClearEditor(); });   // sin tocar el selector: evita el aviso de cambios sin guardar
      await abrirDoc(p, 'URS');
      await hasta(() => p.locator('#agentsPanelBody .ap-vacio').count(), 10000);
      ok(await txt(p, '#agentsPanelBody .ap-vacio') === 'Esta etapa no tiene agente', `(${etiqueta}) con URS: «Esta etapa no tiene agente»`);
      ok(await p.evaluate(() => { const h = document.getElementById('agentsPanelBody').firstElementChild; return !!h && h.getAttribute('data-agente') === 'lector'; }), `(${etiqueta}) con URS (sin agente en la etapa): Reedi va primero`);
      ok(await p.locator('#agentsPanelBody .ap-bloque-gampi, #agentsPanelBody .ap-card').count() === 0, `(${etiqueta}) con URS el panel no tiene nada mas`);

      // Cerrar el editor vuelve al inicio.
      await p.evaluate(() => closeValidationSuite());
      await hasta(async () => await txt(p, '#agentsPanelBody .ap-bloque-gampi .ap-nombre') === 'Gampi', 10000);
      ok(await txt(p, '#agentsPanelBody .ap-bloque-gampi .ap-nombre') === 'Gampi', `(${etiqueta}) al cerrar el editor vuelve la etapa de inicio`);

      // Regla de espacio: a 1100 px abrir Agentes cierra Conclusiones; a 1700 quedan las dos.
      await p.evaluate(() => { localStorage.setItem('smartValidation.conclusionsPanel.collapsed', '1'); });
      await p.setViewportSize({ width: 1100, height: 900 }); await esperar(400);
      if (!(await p.evaluate(() => document.getElementById('conclusionsPanel').classList.contains('collapsed')))) await p.click('#btnToggleConclusions');
      await p.click('#btnToggleConclusions'); await esperar(500);
      if (await p.evaluate(() => document.getElementById('agentsPanel').classList.contains('collapsed'))) await p.click('#btnToggleAgents');
      await esperar(700);
      ok(await p.evaluate(() => document.getElementById('conclusionsPanel').classList.contains('collapsed') && !document.getElementById('agentsPanel').classList.contains('collapsed')), `(${etiqueta}) a 1100 px abrir Agentes cierra Conclusiones`);
      await p.click('#btnToggleConclusions'); await esperar(700);
      ok(await p.evaluate(() => !document.getElementById('conclusionsPanel').classList.contains('collapsed') && document.getElementById('agentsPanel').classList.contains('collapsed')), `(${etiqueta}) a 1100 px abrir Conclusiones cierra Agentes`);
      // Con la barra lateral abierta, dos paneles dejan 680 px a 1600 y 780 px a 1700: a 1700 caben las dos.
      await p.setViewportSize({ width: 1700, height: 900 }); await esperar(400);
      await p.click('#btnToggleAgents'); await esperar(700);
      ok(await p.evaluate(() => !document.getElementById('conclusionsPanel').classList.contains('collapsed') && !document.getElementById('agentsPanel').classList.contains('collapsed')), `(${etiqueta}) a 1700 px quedan las dos abiertas`);
      await p.close();
    }

    // ── El editor de documentos deja lugar al panel (pantalla ancha) ──
    {
      const CAP_EDITOR = process.env.SV_CAPTURA_EDITOR || '';   // carpeta de las capturas del editor con el panel
      const p = await abrir(s.base, '/index.html');
      await p.evaluate((k) => localStorage.setItem(k, '0'), CLAVE);   // preferencia guardada: abierto
      await p.setViewportSize({ width: 1700, height: 950 });
      await p.reload({ waitUntil: 'domcontentloaded' });
      await hasta(() => p.evaluate(() => { const e = document.getElementById('agentsPanel'); return e && !e.hidden; }), 30000);
      await hasta(() => p.evaluate(() => { const e = document.getElementById('splashScreen'); return !e || getComputedStyle(e).display === 'none' || getComputedStyle(e).visibility === 'hidden' || e.classList.contains('splash-removed'); }), 20000);
      await esperar(1500);
      const bordes = () => p.evaluate(() => {
        const m = document.getElementById('modalValidationSuite').getBoundingClientRect(), a = document.getElementById('agentsPanel').getBoundingClientRect();
        return { mr: m.right, ml: m.left, mw: m.width, pl: a.left, pw: a.width, pt: a.top, pb: a.bottom, vw: window.innerWidth, vh: window.innerHeight };
      });
      const cerrarEditor = async () => { await p.evaluate(() => { closeValidationSuite(); vsClearEditor(); }); await esperar(500); };
      // Tras cerrar el editor: el body no conserva clases del panel y la preferencia guardada es la esperada.
      const sinRastroDelEditor = async (etq, pref) => {
        ok(await p.evaluate(() => !document.body.classList.contains('vs-con-panel') && !document.body.classList.contains('vs-panel-plegado')), etq + ': el body no tiene vs-con-panel ni vs-panel-plegado');
        ok(await p.evaluate((k) => localStorage.getItem(k), CLAVE) === pref, etq + ': la preferencia guardada es ' + pref);
      };
      await abrirDoc(p, 'HLRA'); await esperar(700);
      let b = await bordes();
      ok(Math.abs(b.mr - b.pl) <= 1 && Math.round(b.pw) === 320, `(editor 1700) con el panel abierto el editor termina donde empieza el panel (${b.mr} / ${b.pl}, ancho ${b.pw})`);
      ok(b.pt <= 0 && Math.round(b.pb) === b.vh && b.pl + b.pw >= b.vw - 1, '(editor 1700) el panel ocupa todo el alto y queda pegado a la derecha');
      ok(await p.evaluate(() => { const a = document.getElementById('agentsPanel'), r = a.getBoundingClientRect(); const e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return !!e && a.contains(e); }), '(editor 1700) el panel esta por encima y recibe los clics');
      ok(await p.evaluate(() => getComputedStyle(document.getElementById('agentsPanel')).zIndex === getComputedStyle(document.getElementById('modalValidationSuite')).zIndex), '(editor 1700) el panel esta al mismo nivel que el editor');
      ok(await p.evaluate(() => { const r = document.getElementById('modalValidationSuite').getBoundingClientRect(); const e = document.elementFromPoint(r.right - 4, r.top + 200); return !!e && document.getElementById('modalValidationSuite').contains(e); }), '(editor 1700) en el borde del editor no se ve la aplicacion de abajo');
      if (CAP_EDITOR) await p.screenshot({ path: path.join(CAP_EDITOR, 'editor-con-panel-abierto.png') });
      await p.click('#btnToggleAgents'); await esperar(600);
      b = await bordes();
      ok(Math.abs(b.mr - b.pl) <= 1 && Math.round(b.pw) === 40, `(editor 1700) plegado el editor cede 40 px (${b.mr} / ${b.pl}, ancho ${b.pw})`);
      ok(await p.evaluate((k) => localStorage.getItem(k), CLAVE) === '1', '(editor 1700) plegar a mano se recuerda');
      if (CAP_EDITOR) await p.screenshot({ path: path.join(CAP_EDITOR, 'editor-con-panel-plegado.png') });
      await p.click('#btnToggleAgents'); await esperar(600);
      b = await bordes();
      ok(Math.abs(b.mr - b.pl) <= 1 && Math.round(b.pw) === 320, '(editor 1700) al reabrirlo el editor vuelve a ceder 320 px');
      await cerrarEditor();
      if (CAP_EDITOR) {   // cabecera del panel con 4 pixeles por pixel, para mirar el avatar
        const cdp = await p.context().newCDPSession(p);
        const r = await p.locator('#agentsPanelBody .ap-bloque-gampi .ap-bloque-cab').boundingBox();
        const f = await cdp.send('Page.captureScreenshot', { format: 'png', clip: { x: r.x, y: r.y, width: r.width, height: r.height, scale: 6 } });
        fs.writeFileSync(path.join(CAP_EDITOR, 'avatar-gota.png'), Buffer.from(f.data, 'base64'));
      }
      ok(await p.evaluate(() => { const a = document.getElementById('agentsPanel'); return getComputedStyle(a).position !== 'fixed' && !document.body.classList.contains('vs-con-panel') && !a.classList.contains('collapsed'); }), '(editor 1700) al cerrar el editor el panel vuelve a su lugar y a su estado');
      await sinRastroDelEditor('(editor 1700) tras cerrar', '0');

      // 1300 px: con el panel abierto al editor le quedarian menos de 1100 px, el panel arranca plegado y la preferencia no cambia.
      await p.evaluate((k) => localStorage.setItem(k, '0'), CLAVE);
      await p.setViewportSize({ width: 1300, height: 900 }); await esperar(400);
      await abrirDoc(p, 'HLRA'); await esperar(700);
      b = await bordes();
      ok(await p.evaluate(() => document.getElementById('agentsPanel').classList.contains('collapsed')), '(editor 1300) el panel arranca plegado');
      ok(Math.abs(b.mr - b.pl) <= 1 && Math.round(b.pw) === 40, '(editor 1300) el editor cede 40 px');
      ok(await p.evaluate((k) => localStorage.getItem(k), CLAVE) === '0', '(editor 1300) la preferencia guardada no cambia');
      await p.click('#btnToggleAgents'); await esperar(600);
      b = await bordes();
      ok(Math.abs(b.mr - b.pl) <= 1 && Math.round(b.pw) === 320, '(editor 1300) se puede abrir igual');
      await p.click('#btnToggleAgents'); await esperar(400);
      await p.evaluate((k) => localStorage.setItem(k, '0'), CLAVE);
      await cerrarEditor();
      ok(await p.evaluate(() => !document.getElementById('agentsPanel').classList.contains('collapsed')), '(editor 1300) al cerrar vuelve a la preferencia guardada (abierto)');
      await sinRastroDelEditor('(editor 1300) tras abrir y cerrar a mano', '0');

      // 1300 px, plegado automatico y cierre: la preferencia guardada sigue igual y el body queda limpio.
      await p.evaluate((k) => localStorage.setItem(k, '0'), CLAVE);
      await abrirDoc(p, 'HLRA'); await esperar(700);
      ok(await p.evaluate(() => document.getElementById('agentsPanel').classList.contains('collapsed') && document.body.classList.contains('vs-panel-plegado')), '(editor 1300) otra vez arranca plegado');
      await cerrarEditor();
      await sinRastroDelEditor('(editor 1300) tras el plegado automatico y el cierre', '0');
      ok(await p.evaluate(() => !document.getElementById('agentsPanel').classList.contains('collapsed')), '(editor 1300) tras el plegado automatico, al cerrar vuelve abierto');

      // Plegar a mano con el editor abierto: al cerrar el editor la eleccion se mantiene.
      await p.setViewportSize({ width: 1700, height: 950 }); await esperar(400);
      await p.evaluate((k) => localStorage.setItem(k, '0'), CLAVE);
      await abrirDoc(p, 'HLRA'); await esperar(700);
      await p.click('#btnToggleAgents'); await esperar(500);
      ok(await p.evaluate((k) => localStorage.getItem(k), CLAVE) === '1', '(editor 1700) plegar a mano con el editor abierto se guarda');
      await p.evaluate(() => closeValidationSuite()); await esperar(500);
      await sinRastroDelEditor('(editor 1700) plegado a mano y cierre', '1');
      ok(await p.evaluate(() => document.getElementById('agentsPanel').classList.contains('collapsed')), '(editor 1700) la eleccion manual (plegado) se mantiene al cerrar el editor');
      await p.evaluate(() => vsClearEditor());
      await p.evaluate((k) => localStorage.setItem(k, '0'), CLAVE);
      await p.reload({ waitUntil: 'domcontentloaded' });
      await hasta(() => p.evaluate(() => { const e = document.getElementById('agentsPanel'); return e && !e.hidden; }), 30000);
      await p.setViewportSize({ width: 1300, height: 900 }); await esperar(400);

      // 900 px: el panel no se ve y el editor ocupa todo el ancho.
      await p.setViewportSize({ width: 900, height: 900 }); await esperar(400);
      await abrirDoc(p, 'HLRA'); await esperar(700);
      b = await bordes();
      ok(Math.round(b.ml) === 0 && Math.round(b.mw) === b.vw, `(editor 900) el editor ocupa todo el ancho (${b.mw} de ${b.vw})`);
      ok(await p.evaluate(() => getComputedStyle(document.getElementById('agentsPanel')).display === 'none'), '(editor 900) el panel esta oculto');
      await cerrarEditor();
      await sinRastroDelEditor('(editor 900) tras cerrar', '0');
      await p.close();

      // 1300 px con el editor abierto ANTES de que llegue /agentes/estado: al aparecer el panel se aplica la regla de ancho.
      const t = await ctx.newPage();
      t.on('pageerror', e => errores.push(String(e)));
      let liberar; const compuerta = new Promise((res) => { liberar = res; });
      let retenidos = 0;
      await t.route('**/agentes/estado', async (ruta) => { retenidos++; await compuerta; await ruta.continue().catch(() => {}); });
      await t.setViewportSize({ width: 1300, height: 900 });
      await t.goto(s.base + '/index.html', { waitUntil: 'domcontentloaded' });
      await t.evaluate(([k, pid]) => { localStorage.setItem(k, '0'); localStorage.setItem('vscActiveProjectId', pid); localStorage.setItem('smartValidation.conclusionsPanel.collapsed', '1'); }, [CLAVE, PID]);
      await t.reload({ waitUntil: 'domcontentloaded' });
      await t.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects && typeof window.openValidationSuite === 'function', null, { timeout: 30000 });
      await hasta(() => retenidos > 0, 30000);
      ok(retenidos > 0, '(editor 1300 tardio) el estado del panel esta retenido');
      await abrirDoc(t, 'HLRA');
      await hasta(() => t.evaluate(() => typeof window.vsEditorVisible === 'function' && window.vsEditorVisible()), 10000);
      ok(await t.evaluate(() => document.getElementById('agentsPanel').hidden), '(editor 1300 tardio) con el editor abierto el panel todavia esta oculto');
      liberar();
      await hasta(() => t.evaluate(() => !document.getElementById('agentsPanel').hidden), 30000);
      await esperar(700);
      ok(await t.evaluate(() => document.getElementById('agentsPanel').classList.contains('collapsed')), '(editor 1300 tardio) al aparecer el panel con el editor abierto queda plegado');
      ok(await t.evaluate((k) => localStorage.getItem(k), CLAVE) === '0', '(editor 1300 tardio) la preferencia guardada no cambia');
      await t.evaluate(() => { closeValidationSuite(); vsClearEditor(); }); await esperar(500);
      ok(await t.evaluate(() => !document.body.classList.contains('vs-con-panel') && !document.body.classList.contains('vs-panel-plegado')), '(editor 1300 tardio) tras cerrar el body queda limpio');
      ok(await t.evaluate((k) => localStorage.getItem(k), CLAVE) === '0' && await t.evaluate(() => !document.getElementById('agentsPanel').classList.contains('collapsed')), '(editor 1300 tardio) tras cerrar vuelve a la preferencia (abierto)');
      await t.close();
    }

    // ── Tarjetas de descripcion y consentimiento (proyecto nuevo, sin descripcion) ──
    const TEXTO_BASE = fs.readFileSync(descripcion, 'utf8');
    const TEXTO = '<b>x</b> ' + TEXTO_BASE;   // el HTML pegado debe verse como texto
    const DIR_CAPTURAS = process.env.SV_CAPTURA_TARJETAS || '';
    const sem2 = await abrir(s.base, '/index.html');
    await esperar(2500);
    await sem2.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Sistema de pesadas' }).catch(() => {}));
    await esperar(3500); await sem2.waitForLoadState('domcontentloaded');
    const PID2 = await hasta(() => sem2.evaluate(() => window.ValidationSuite.projects.getActiveId()));
    await sem2.close();
    ok(!!PID2 && PID2 !== PID, 'segundo proyecto creado, sin descripcion');
    const api = async (metodo, ruta, cuerpo) => { const r = await fetch(s.base + '/api/projects/' + PID2 + ruta, { method: metodo, headers: { 'Content-Type': 'application/json' }, body: cuerpo ? JSON.stringify(cuerpo) : undefined }); return { status: r.status, data: await r.json().catch(() => ({})) }; };
    const consola = [];
    const q = await abrir(s.base, '/index.html');
    q.on('console', m => consola.push(m.text()));
    await q.evaluate((k) => { localStorage.setItem(k, '0'); localStorage.setItem('smartValidation.conclusionsPanel.collapsed', '1'); }, CLAVE);   // Conclusiones cerrado: abierto a 1600 px dejaria angosta el area y cerraria Agentes
    await q.reload({ waitUntil: 'domcontentloaded' });
    await hasta(() => q.locator('#agentsPanelBody .ap-card-descripcion textarea').count(), 30000);
    await hasta(() => q.evaluate(() => { const e = document.getElementById('splashScreen'); return !e || getComputedStyle(e).display === 'none' || getComputedStyle(e).visibility === 'hidden' || e.classList.contains('splash-removed'); }), 20000);
    await esperar(800);
    ok(await txt(q, '#agentsPanelBody .ap-card-titulo') === 'Falta la descripción', 'sin descripcion: tarjeta «Falta la descripción»');
    ok(await txt(q, '#agentsPanelBody .ap-contador') === 'Faltan 200 para el mínimo de 200', 'sin descripcion: contador en cero');
    ok(await q.locator('#agentsPanelBody .ap-card-descripcion .ap-btn-primario').isDisabled(), 'con el cuadro vacio no se puede guardar');
    const area = q.locator('#agentsPanelBody textarea');
    await area.fill('a'.repeat(50));
    if (CAP_T16) {   // captura 1700x950 del contador de la descripcion
      await q.setViewportSize({ width: 1700, height: 950 }); await esperar(300);
      await q.screenshot({ path: path.join(CAP_T16, 'task-16-contador.png') });
      await q.setViewportSize({ width: 1600, height: 900 }); await esperar(300);
    }
    ok(await txt(q, '#agentsPanelBody .ap-contador') === 'Faltan 150 para el mínimo de 200', 'escribir 50 caracteres: faltan 150');
    await area.fill('a\u{1F600}b');
    ok(/^Faltan 197 para el mínimo de 200$/.test(await txt(q, '#agentsPanelBody .ap-contador')), 'un emoji cuenta como un caracter');
    await area.fill('a'.repeat(8001));
    ok(await q.locator('#agentsPanelBody .ap-card-descripcion .ap-btn-primario').isDisabled() && /^Sobran 1: el máximo es 8000$/.test(await txt(q, '#agentsPanelBody .ap-contador')), 'sobre 8000 el boton Guardar queda bloqueado');
    // El contador cuenta como el servidor: sin los espacios de los extremos.
    const botonGuardar = q.locator('#agentsPanelBody .ap-card-descripcion .ap-btn-primario');
    await area.fill('a'.repeat(190) + ' '.repeat(15));
    ok(await txt(q, '#agentsPanelBody .ap-contador') === 'Faltan 10 para el mínimo de 200', 'espacios al final no cuentan: 190 y 15 espacios dicen 190');
    await area.fill('   \n  ');
    ok(await botonGuardar.isDisabled() && await txt(q, '#agentsPanelBody .ap-contador') === 'Faltan 200 para el mínimo de 200', 'solo espacios: «Guardar» queda bloqueado y el contador dice 0');
    await area.fill('a'.repeat(8000) + ' ');
    ok(await botonGuardar.isEnabled() && !(await q.locator('#agentsPanelBody .ap-contador-mal').count()), '8000 caracteres y un espacio al final se pueden guardar');
    await area.fill('a'.repeat(50));
    ok((await api('GET', '/descripcion')).data.chars === 0, 'escribir no guarda nada: la base sigue sin descripcion');
    if (DIR_CAPTURAS) { await area.fill(TEXTO_BASE.slice(0, 50)); await q.locator('#agentsPanel').screenshot({ path: path.join(DIR_CAPTURAS, 'task-11-descripcion.png') }); await area.fill('a'.repeat(50)); }

    // Sin respuesta del servidor: aviso y el cuadro conserva lo escrito.
    await q.route('**/descripcion', (r) => r.request().method() === 'PUT' ? r.abort() : r.continue());
    await q.click('#agentsPanelBody .ap-btn-primario');
    await hasta(() => q.locator('#agentsPanelBody .ap-aviso').count(), 10000);
    ok(/No hubo respuesta/.test(await txt(q, '#agentsPanelBody .ap-aviso') || '') && await area.inputValue() === 'a'.repeat(50), 'sin respuesta del servidor: aviso y el cuadro conserva lo escrito');
    await q.unroute('**/descripcion');

    // Guardar con menos de 200 esta permitido, pero sigue en «Falta la descripción».
    await q.click('#agentsPanelBody .ap-btn-primario');
    await hasta(async () => (await api('GET', '/descripcion')).data.chars === 50, 10000);
    ok((await api('GET', '/descripcion')).data.chars === 50, 'guardar 50 caracteres queda permitido (la base tiene 50)');
    await esperar(600);
    ok(await txt(q, '#agentsPanelBody .ap-card-titulo') === 'Falta la descripción' && await txt(q, '#agentsPanelBody .ap-contador') === 'Faltan 150 para el mínimo de 200', 'con 50 guardados sigue en «Falta la descripción»');

    // Pegar la descripcion completa y guardar: pasa al consentimiento.
    await q.locator('#agentsPanelBody textarea').fill(TEXTO);
    await q.click('#agentsPanelBody .ap-btn-primario');
    await hasta(() => q.locator('#agentsPanelBody .ap-card-consentimiento').count(), 10000);
    ok(await txt(q, '#agentsPanelBody .ap-card-titulo') === 'Falta el consentimiento', 'con 300 o mas caracteres pasa a «Falta el consentimiento»');
    const g = await api('GET', '/descripcion');
    ok(g.data.descripcion === TEXTO.trim(), 'la base tiene la descripcion pegada');
    const est = (await api('GET', '/agentes/estado')).data;
    ok(await txt(q, '#agentsPanelBody .ap-card-consentimiento .ap-pre') === est.consentimiento.texto, 'el texto de consentimiento mostrado es el del servidor');
    if (DIR_CAPTURAS) await q.locator('#agentsPanel').screenshot({ path: path.join(DIR_CAPTURAS, 'task-11-consentimiento.png') });
    await q.click('#agentsPanelBody .ap-btn-primario');
    await hasta(() => q.locator('#agentsPanelBody .ap-card-listo').count(), 10000);
    ok(await txt(q, '#agentsPanelBody .ap-card-titulo') === 'Listo para correr', '«Acepto» lleva a «Listo para correr»');
    const est2 = (await api('GET', '/agentes/estado')).data;
    ok(est2.consentimiento.vigente === true && est2.consentimiento.usuario === 'dev', 'la base tiene el consentimiento con usuario dev');
    ok(/^Se envía al proveedor de IA; aceptado el \d{1,2}\/\d{1,2}\/\d{4} por dev$/.test(await txt(q, '#agentsPanelBody .ap-consent-linea') || ''), 'la linea del consentimiento dice fecha y usuario');
    ok(/caracteres$/.test(await txt(q, '#agentsPanelBody .ap-meta') || '') && (await txt(q, '#agentsPanelBody .ap-previa')).startsWith('<b>x</b> '), 'la vista previa muestra el HTML como texto');
    ok(await q.locator('#agentsPanelBody b').count() === 0, 'el HTML pegado no crea elementos en el panel');
    if (DIR_CAPTURAS) await q.locator('#agentsPanel').screenshot({ path: path.join(DIR_CAPTURAS, 'task-11-listo.png') });

    // Editar y cancelar; editar y guardar con el mismo PUT.
    await q.click('#agentsPanelBody .ap-card-listo .ap-btn-secundario');
    await hasta(() => q.locator('#agentsPanelBody textarea').count(), 5000);
    ok(await q.locator('#agentsPanelBody textarea').inputValue() === TEXTO.trim(), 'Editar muestra el texto guardado');
    await q.locator('#agentsPanelBody .ap-btn-secundario').click();
    ok(await q.locator('#agentsPanelBody .ap-card-listo').count() === 1, 'Cancelar vuelve a «Listo para correr»');
    await q.click('#agentsPanelBody .ap-card-listo .ap-btn-secundario');
    await q.locator('#agentsPanelBody textarea').fill(TEXTO + ' Fin.');
    await q.click('#agentsPanelBody .ap-btn-primario');
    await hasta(async () => (await api('GET', '/descripcion')).data.descripcion.endsWith('Fin.'), 10000);
    ok((await api('GET', '/descripcion')).data.descripcion.endsWith('Fin.'), 'Editar y guardar actualiza la descripcion');
    await hasta(() => q.locator('#agentsPanelBody .ap-card-listo').count(), 10000);

    // La descripcion no queda en la consola, en el almacenamiento local ni en la direccion.
    const fraseUnica = 'planillas de papel';
    ok(!consola.some(t => t.includes(fraseUnica)), 'la descripcion no se escribe en la consola');
    ok(await q.evaluate((f) => !JSON.stringify(Object.assign({}, localStorage)).includes(f) && !location.href.includes(f), fraseUnica), 'la descripcion no esta en localStorage ni en la direccion');

    // Retirar el consentimiento vuelve a la tarjeta de consentimiento.
    await q.click('#agentsPanelBody .ap-card-listo .ap-btn-secundario >> nth=1');
    await hasta(() => q.locator('#agentsPanelBody .ap-card-consentimiento').count(), 10000);
    ok(await txt(q, '#agentsPanelBody .ap-card-titulo') === 'Falta el consentimiento' && (await api('GET', '/agentes/estado')).data.consentimiento.dado === false, 'Retirar consentimiento vuelve a su tarjeta y la base queda sin consentimiento');
    await q.click('#agentsPanelBody .ap-btn-primario');
    await hasta(() => q.locator('#agentsPanelBody .ap-card-listo').count(), 10000);

    // Proyecto que solo vive en el navegador (fila borrada en el servidor): mensaje de sincronizar, sin excepcion.
    execFileSync(A.PY, ['-c', "import sqlite3,sys; c=sqlite3.connect(sys.argv[1], timeout=10); c.execute('DELETE FROM projects WHERE id=?', (sys.argv[2],)); c.commit()", s.dbPath, PID2]);
    await q.click('#agentsPanelBody .ap-card-listo .ap-btn-secundario >> nth=1');
    await hasta(() => q.locator('#agentsPanelBody .ap-aviso').count(), 10000);
    ok(await txt(q, '#agentsPanelBody .ap-aviso') === 'Este proyecto todavía no está en el servidor. Sincronizalo (Subir al servidor) y volvé a abrir el panel.', 'proyecto ausente del servidor: mensaje de sincronizar');
    ok(await q.locator('#agentsPanelBody .ap-card-listo').count() === 1, 'con el proyecto ausente la tarjeta sigue en pantalla');
    await q.close();

    // ── Clasificar y resultado ──
    const DIR_RES = process.env.SV_CAPTURA_TARJETAS || '';
    const filasId = (lista, i) => lista[i].id;
    const splashListo = (pg) => hasta(() => pg.evaluate(() => { const e = document.getElementById('splashScreen'); return !e || getComputedStyle(e).display === 'none' || getComputedStyle(e).visibility === 'hidden' || e.classList.contains('splash-removed'); }), 20000);
    // Crea un proyecto en el servidor `srv` con descripcion y consentimiento, y devuelve su id.
    const sembrar = async (srv, nombre, textoDesc) => {
      const pg = await abrir(srv.base, '/index.html');
      await esperar(2500);
      await pg.evaluate((n) => window.ValidationSuite.projects.createNew({ name: n }).catch(() => {}), nombre);
      await esperar(3500); await pg.waitForLoadState('domcontentloaded');
      const id = await hasta(() => pg.evaluate(() => window.ValidationSuite.projects.getActiveId()));
      await pg.close();
      const llamar = async (m, r, c) => { const x = await fetch(srv.base + '/api/projects/' + id + r, { method: m, headers: { 'Content-Type': 'application/json' }, body: c ? JSON.stringify(c) : undefined }); return { status: x.status, data: await x.json().catch(() => ({})) }; };
      await llamar('PUT', '/descripcion', { descripcion_sistema: textoDesc });
      const e0 = (await llamar('GET', '/agentes/estado')).data;
      await llamar('POST', '/agentes/consentimiento', { version: e0.consentimiento.version_actual });
      return { id, llamar };
    };
    const abrirPanel = async (srv, id) => {
      const pg = await abrir(srv.base, '/index.html');
      await pg.evaluate(([k, pid]) => { localStorage.setItem(k, '0'); localStorage.setItem('smartValidation.conclusionsPanel.collapsed', '1'); localStorage.setItem('vscActiveProjectId', pid); }, [CLAVE, id]);
      await pg.reload({ waitUntil: 'domcontentloaded' });
      await hasta(() => pg.locator('#agentsPanelBody .ap-card').count(), 30000);
      await splashListo(pg); await esperar(600);
      return pg;
    };

    const P3 = await sembrar(s, 'Sistema de balanzas', TEXTO_BASE);
    const P4 = await sembrar(s, 'Sistema de etiquetas', TEXTO_BASE);
    ok(!!P3.id && !!P4.id && P3.id !== P4.id, 'dos proyectos listos para clasificar (descripcion y consentimiento)');
    const r3 = await abrirPanel(s, P3.id);
    ok(await r3.evaluate(() => window.ValidationSuite.projects.getActiveId()) === P3.id, 'el navegador tiene abierto el proyecto de la prueba');
    ok(await txt(r3, '#agentsPanelBody .ap-card-titulo') === 'Listo para correr', 'proyecto listo: «Listo para correr»');
    const botonClasificar = r3.locator('#agentsPanelBody .ap-btn-clasificar');
    ok(await botonClasificar.count() === 1 && await botonClasificar.isEnabled() && (await botonClasificar.textContent()).trim() === 'Clasificar', 'el boton «Clasificar» esta habilitado');
    // Mientras corre: boton bloqueado con «Clasificando…»; dos clics seguidos mandan un solo pedido.
    let pedidosPost = 0;
    await r3.route('**/agentes/clasificador-gamp', async (ruta) => { pedidosPost++; await esperar(1500); await ruta.continue(); });
    await r3.evaluate(() => { const b = document.querySelector('#agentsPanelBody .ap-btn-clasificar'); b.click(); b.click(); });
    await esperar(300);
    ok(await r3.locator('#agentsPanelBody .ap-btn-clasificar').isDisabled() && (await txt(r3, '#agentsPanelBody .ap-btn-clasificar')) === 'Clasificando…', 'mientras corre el boton queda bloqueado y dice «Clasificando…»');
    await hasta(() => r3.locator('#agentsPanelBody .ap-card-resultado').count(), 30000);
    await r3.unroute('**/agentes/clasificador-gamp');
    ok(pedidosPost === 1, 'dos clics seguidos mandan un solo pedido (' + pedidosPost + ')');
    const lista3 = (await P3.llamar('GET', '/agentes/corridas')).data.corridas || [];
    ok(lista3.length === 1, 'la bitacora tiene una sola corrida (' + lista3.length + ')');
    const corrida3 = (await P3.llamar('GET', '/agentes/corridas/' + lista3[0].id)).data.corrida;
    const resp3 = corrida3.salida_json.respuestas;
    ok(await txt(r3, '#agentsPanelBody .ap-resultado-categoria') === 'Categoría 3', 'el resultado muestra «Categoría 3»');
    ok(await txt(r3, '#agentsPanelBody .ap-leyenda-borrador') === 'Borrador pendiente de QA', 'la leyenda fija «Borrador pendiente de QA»');
    ok(!/%|confianza/i.test(await txt(r3, '#agentsPanelBody .ap-card-resultado') || ''), 'el resultado no muestra porcentajes ni «confianza»');
    const guiaTextos = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', 'agentes', 'guia_gamp.json'), 'utf8'));
    const enunciadoGuia = (id) => guiaTextos.preguntas.find(p => p.id === id).texto;
    const conDato3 = resp3.filter(x => x.opcion !== 'sin_dato'), sinDato3 = resp3.filter(x => x.opcion === 'sin_dato');
    ok(sinDato3.length > 1 && conDato3.length > 0, 'la corrida de prueba tiene respuestas con dato (' + conDato3.length + ') y varias sin dato (' + sinDato3.length + ')');
    ok((await txt(r3, '#agentsPanelBody details.ap-recorrido > summary')) === 'Recorrido (' + conDato3.length + ' preguntas)', 'el recorrido cuenta las preguntas con dato (' + conDato3.length + ')');
    await r3.click('#agentsPanelBody details.ap-recorrido > summary');
    ok(await r3.locator('#agentsPanelBody details.ap-recorrido .ap-resp').count() === conDato3.length, 'el recorrido tiene una fila por respuesta con dato');
    // En palabras: el enunciado y la opcion de la guia; el codigo queda como cola chica; las de sin dato en una sola linea plegada.
    const q1 = conDato3.find(x => x.pregunta_id === 'Q1');
    const opQ1 = guiaTextos.preguntas.find(p => p.id === 'Q1').opciones.find(o => o.valor === q1.opcion).texto;
    const filaQ1 = r3.locator('#agentsPanelBody details.ap-recorrido .ap-resp').first();
    ok((await filaQ1.locator('.ap-resp-pregunta').textContent()) === enunciadoGuia('Q1') && (await filaQ1.locator('.ap-resp-etiqueta').textContent()) === opQ1.split(':')[0].trim(), 'recorrido: la fila de Q1 dice la pregunta y la opcion en palabras de la guia');
    ok((await filaQ1.locator('.ap-resp-codigo').textContent()).includes('Q1 / ' + q1.opcion), 'recorrido: el codigo queda como cola chica para rastrear');
    ok(!/Q2_MIN —|config basica$/.test(await txt(r3, '#agentsPanelBody details.ap-recorrido .ap-resp-titulo') || ''), 'recorrido: el titulo de la fila ya no es un codigo');
    ok(await r3.locator('#agentsPanelBody details.ap-recorrido .ap-resp-pregunta').filter({ hasText: /^Q\d/ }).count() === 0, 'recorrido: ninguna pregunta se nombra solo por su codigo');
    ok((await txt(r3, '#agentsPanelBody details.ap-sindato > summary')) === sinDato3.length + ' preguntas sin dato en la descripción' && await r3.evaluate(() => !document.querySelector('#agentsPanelBody details.ap-sindato').open), 'recorrido: una linea «' + sinDato3.length + ' preguntas sin dato en la descripción», plegada');
    await r3.click('#agentsPanelBody details.ap-sindato > summary');
    ok(await r3.locator('#agentsPanelBody details.ap-sindato li').count() === sinDato3.length && (await r3.locator('#agentsPanelBody details.ap-sindato li').first().textContent()).includes(enunciadoGuia(sinDato3[0].pregunta_id)), 'recorrido: al abrirla lista cuales son, por su enunciado');
    if (DIR_RES) { await r3.locator('#agentsPanelBody details.ap-recorrido').scrollIntoViewIfNeeded(); await r3.locator('#agentsPanel').screenshot({ path: path.join(DIR_RES, 'task-14-recorrido.png') }); }
    // Los pasos crudos del arbol (con codigos internos) van en un detalle tecnico plegado, al final de la tarjeta.
    const DT = '#agentsPanelBody .ap-card-resultado details.ap-detalle-tecnico';
    ok(await r3.locator(DT).count() === 1 && (await txt(r3, DT + ' > summary')) === 'Detalle técnico (códigos de la guía)' && await r3.evaluate((q) => !document.querySelector(q).open, DT), 'detalle tecnico: un detalle plegado «Detalle técnico (códigos de la guía)»');
    ok(await r3.evaluate((q) => { const c = document.querySelector('#agentsPanelBody .ap-card-resultado'); return c.lastElementChild === document.querySelector(q); }, DT), 'detalle tecnico: es lo ultimo de la tarjeta de resultado');
    ok(await r3.locator('#agentsPanelBody details.ap-recorrido').getByText('Cómo se llegó').count() === 0 && !/Q\d+ = /.test(await r3.evaluate(() => { const d = document.querySelector('#agentsPanelBody details.ap-recorrido'); return d ? d.textContent : ''; })), 'detalle tecnico: el recorrido en palabras ya no trae los pasos con codigos');
    await r3.click(DT + ' > summary');
    ok(/Q\d+ = /.test(await txt(r3, DT) || ''), 'detalle tecnico: al abrirlo estan los pasos con sus codigos (Q1 = ...)');
    await r3.click(DT + ' > summary');
    if (CAP_T16) {   // captura 1700x950 de la tarjeta con el detalle plegado
      await r3.setViewportSize({ width: 1700, height: 950 }); await esperar(400);
      await r3.evaluate(() => { const b = document.getElementById('agentsPanelBody'); b.scrollTop = b.scrollHeight; });
      await r3.screenshot({ path: path.join(CAP_T16, 'task-16-resultado.png') });
      await r3.setViewportSize({ width: 1600, height: 900 }); await esperar(300);
    }
    const conCita = conDato3.filter(x => x.cita);
    ok(conCita.length > 0 && await r3.locator('#agentsPanelBody details.ap-recorrido .ap-resp-cita').count() === conCita.length && await r3.locator('#agentsPanelBody details.ap-recorrido .ap-resp-cita').first().isVisible(), 'cada respuesta con cita la muestra (' + conCita.length + ')');
    if (DIR_RES) await r3.locator('#agentsPanel').screenshot({ path: path.join(DIR_RES, 'task-12-resultado.png') });
    // Al reabrir el panel, la corrida sin decision sigue a la vista (sin pedir otra).
    await r3.reload({ waitUntil: 'domcontentloaded' });
    await hasta(() => r3.locator('#agentsPanelBody .ap-card-resultado').count(), 30000);
    ok(await txt(r3, '#agentsPanelBody .ap-resultado-categoria') === 'Categoría 3' && await r3.locator('#agentsPanelBody details.ap-recorrido').count() === 1, 'al recargar, la corrida sin decision vuelve a mostrarse con su recorrido');
    ok((((await P3.llamar('GET', '/agentes/corridas')).data.corridas) || []).length === 1, 'recargar no crea otra corrida');
    // Cambiar de proyecto (la aplicacion recarga la pagina): el panel muestra el proyecto nuevo, sin rastro del anterior.
    await r3.evaluate((id) => window.ValidationSuite.projects.switchTo(id).catch(() => {}), P4.id);
    await esperar(3000); await r3.waitForLoadState('domcontentloaded');
    await hasta(() => r3.evaluate((id) => window.ValidationSuite.projects.getActiveId() === id, P4.id), 20000);
    await hasta(() => r3.locator('#agentsPanelBody .ap-card-listo').count(), 30000);
    ok(await r3.locator('#agentsPanelBody .ap-card-resultado').count() === 0 && await txt(r3, '#agentsPanelBody .ap-card-titulo') === 'Listo para correr', 'al cambiar de proyecto el panel muestra «Listo para correr» y no el resultado del otro');
    // El texto de la descripcion editado sobrevive a un redibujo del panel.
    await r3.click('#agentsPanelBody .ap-card-listo .ap-btn-secundario');
    await r3.locator('#agentsPanelBody textarea').fill('borrador a medio escribir');
    await r3.evaluate(() => window.AgentsPanel.refresh());
    await esperar(1200);
    ok(await r3.locator('#agentsPanelBody textarea').inputValue() === 'borrador a medio escribir', 'un redibujo del panel (actualizar el estado) no pierde lo escrito en la descripcion');
    await r3.click('#agentsPanelBody .ap-btn-secundario');
    // Sesion vencida: la aplicacion responde con su propio salto al ingreso (el pedido llega como «sin respuesta»); la descripcion no se toca.
    await r3.evaluate(() => { window.__saltos = 0; window.SVNav.toTop = function () { window.__saltos++; }; });
    await r3.route('**/agentes/clasificador-gamp', (ruta) => ruta.fulfill({ status: 401, contentType: 'application/json', body: JSON.stringify({ ok: false, error: 'no autenticado' }) }));
    await r3.click('#agentsPanelBody .ap-btn-clasificar');
    await hasta(() => r3.locator('#agentsPanelBody .ap-card-error').count(), 10000);
    ok(await r3.evaluate(() => window.__saltos) >= 1, '401 simulado: la aplicacion hace su salto al ingreso (stub de SVNav.toTop)');
    ok(await r3.locator('#agentsPanelBody .ap-card-error').count() === 1 && /^No hay conexión con el servidor\.$/.test(await txt(r3, '#agentsPanelBody .ap-card-error .ap-card-texto') || ''), '401 simulado: el panel muestra la tarjeta de error sin romperse');
    ok((await P4.llamar('GET', '/descripcion')).data.descripcion === TEXTO_BASE.trim(), '401 simulado: la descripcion guardada no cambia');
    await r3.unroute('**/agentes/clasificador-gamp');
    await r3.click('#agentsPanelBody .ap-card-error .ap-btn-reintentar');
    await hasta(() => r3.locator('#agentsPanelBody .ap-card-resultado').count(), 30000);
    ok(await txt(r3, '#agentsPanelBody .ap-resultado-categoria') === 'Categoría 3', 'Reintentar despues del error corre y muestra el resultado');
    await r3.close();

    // Guion vacio: el proveedor falla y la tarjeta de error ofrece reintentar.
    const guionVacio = path.join(tmp, 'guion_vacio.json'), descVacio = path.join(tmp, 'desc_vacio.txt');
    execFileSync(A.PY, [path.join(__dirname, '_guion_agentes.py'), guionVacio, descVacio, '--vacio']);
    const sVacio = await A.arrancar({ auth: false, env: { AGENTES_GUION: guionVacio } });
    const sXss = await (async () => { const g = path.join(tmp, 'guion_xss.json'), d = path.join(tmp, 'desc_xss.txt'); execFileSync(A.PY, [path.join(__dirname, '_guion_agentes.py'), g, d, '--xss']); return { g, d }; })();
    try {
      const P5 = await sembrar(sVacio, 'Sistema de rotulado', TEXTO_BASE);
      const r5 = await abrirPanel(sVacio, P5.id);
      await r5.click('#agentsPanelBody .ap-btn-clasificar');
      await hasta(() => r5.locator('#agentsPanelBody .ap-card-error').count(), 20000);
      ok(/^El proveedor de IA no pudo completar la solicitud\.$/.test(await txt(r5, '#agentsPanelBody .ap-card-error .ap-card-texto') || '') && await r5.locator('#agentsPanelBody .ap-btn-reintentar').count() === 1, 'proveedor sin respuesta: tarjeta de error con «Reintentar»');
      if (DIR_RES) await r5.locator('#agentsPanel').screenshot({ path: path.join(DIR_RES, 'task-12-error.png') });
      await r5.click('#agentsPanelBody .ap-btn-reintentar');
      await hasta(async () => (((await P5.llamar('GET', '/agentes/corridas')).data.corridas) || []).length === 2, 20000);
      await hasta(() => r5.locator('#agentsPanelBody .ap-card-error').count(), 20000);
      ok((((await P5.llamar('GET', '/agentes/corridas')).data.corridas) || []).length === 2 && await r5.locator('#agentsPanelBody .ap-card-error').count() === 1, 'Reintentar manda otro pedido (dos corridas) y vuelve a la tarjeta de error');
      // Recargar con la ultima corrida con error: no queda nada pendiente, se vuelve a «Listo para correr».
      await r5.reload({ waitUntil: 'domcontentloaded' });
      await hasta(() => r5.locator('#agentsPanelBody .ap-card-listo').count(), 30000);
      ok(await r5.locator('#agentsPanelBody .ap-card-listo').count() === 1 && await r5.locator('#agentsPanelBody .ap-card-error').count() === 0, 'tras recargar, una corrida con error no queda pendiente');
      await r5.close();
    } finally { await sVacio.detener(); }
    const sXssSrv = await A.arrancar({ auth: false, env: { AGENTES_GUION: sXss.g } });
    try {
      const P6 = await sembrar(sXssSrv, 'Sistema de lotes', fs.readFileSync(sXss.d, 'utf8'));
      const r6 = await abrirPanel(sXssSrv, P6.id);
      await r6.click('#agentsPanelBody .ap-btn-clasificar');
      await hasta(() => r6.locator('#agentsPanelBody .ap-card-resultado').count(), 30000);
      await r6.click('#agentsPanelBody details.ap-recorrido > summary');
      await esperar(500);
      ok(await r6.evaluate(() => window.__xss === undefined), 'con etiquetas en la cita y en el fundamento no se ejecuta nada (window.__xss indefinido)');
      ok(await r6.locator('#agentsPanelBody img:not(.pj-img)').count() === 0, 'ninguna etiqueta img ajena a los personajes dentro del panel');
      ok((await r6.locator('#agentsPanelBody .ap-resp-cita').allTextContents()).some(t => t.includes('<img src=x onerror=window.__xss=1>')), 'la cita se ve como texto literal');
      await r6.close();
    } finally { await sXssSrv.detener(); }


    // ── Decision: aceptar, modificar, rechazar, no pisar, cambiar a mano y pantalla alineada con el servidor ──
    const sDec = await A.arrancar({ auth: false, env: { AGENTES_GUION: guion } });
    try {
      const D1 = await sembrar(sDec, 'Sistema de dosificado', TEXTO_BASE);
      const proyecto = async (id) => ((await (await fetch(sDec.base + '/api/projects/' + id)).json()).project) || {};
      const esperarCat = (id, cat, ms = 30000) => hasta(async () => (await proyecto(id)).gamp_category === cat, ms);
      const MOTIVO = 'Cambia el alcance del sistema';
      const consolaDec = [];
      const d1 = await abrirPanel(sDec, D1.id);
      d1.on('console', m => consolaDec.push(m.text()));
      let snapshots = 0;
      d1.on('request', rq => { if (rq.method() === 'POST' && /\/snapshot/.test(rq.url())) snapshots++; });
      const sel = (c) => '#agentsPanelBody ' + c;
      ok(await d1.evaluate(() => { const e = document.getElementById('categoriaGamp'); return !!e && !e.disabled; }) && await d1.evaluate(() => { const e = document.getElementById('categoriaGampLeyenda'); return !!e && e.hidden; }), 'decision: sin decision el selector esta habilitado y la leyenda oculta');

      // 1) Clasificar: aparecen los tres botones.
      await d1.click(sel('.ap-btn-clasificar'));
      await hasta(() => d1.locator(sel('.ap-card-resultado')).count(), 30000);
      ok(await d1.locator(sel('.ap-card-resultado .ap-btn-aceptar')).count() === 1 && await d1.locator(sel('.ap-card-resultado .ap-btn-modificar')).count() === 1 && await d1.locator(sel('.ap-card-resultado .ap-btn-rechazar')).count() === 1, 'decision: el resultado trae «Aceptar», «Modificar» y «Rechazar»');
      ok(await d1.locator(sel('.ap-btn-aceptar')).isEnabled() && (await txt(d1, sel('.ap-btn-aceptar'))) === 'Aceptar', 'decision: «Aceptar» esta habilitado con una propuesta');
      if (DIR_RES) await d1.locator('#agentsPanel').screenshot({ path: path.join(DIR_RES, 'task-13-decision.png') });

      // 2) Aceptar: un solo pedido aunque se apriete dos veces; botones bloqueados mientras tanto.
      let pedidosDecision = 0;
      await d1.route('**/decision', async (ruta) => { pedidosDecision++; await esperar(1200); await ruta.continue(); });
      await d1.evaluate(() => { const b = document.querySelector('#agentsPanelBody .ap-btn-aceptar'); b.click(); b.click(); });
      await esperar(300);
      ok(await d1.locator(sel('.ap-btn-aceptar')).isDisabled() && await d1.locator(sel('.ap-btn-modificar')).isDisabled() && await d1.locator(sel('.ap-btn-rechazar')).isDisabled(), 'decision: mientras la llamada esta en vuelo los tres botones quedan bloqueados');
      await hasta(() => d1.locator(sel('.ap-card-decidida')).count(), 30000);
      await d1.unroute('**/decision');
      ok(pedidosDecision === 1, 'decision: dos clics seguidos en «Aceptar» mandan un solo pedido (' + pedidosDecision + ')');
      ok(await txt(d1, sel('.ap-card-decidida .ap-decidida-que')) === 'Aceptada: GAMP 3', 'decision: tarjeta «Decidida» dice «Aceptada: GAMP 3»');
      ok(/^Por dev el \d{1,2}\/\d{1,2}\/\d{4}$/.test(await txt(d1, sel('.ap-card-decidida .ap-meta')) || ''), 'decision: la tarjeta «Decidida» dice quien y cuando (dd/mm/aaaa)');
      const lee = () => d1.evaluate(() => { const e = document.getElementById('categoriaGamp'); const l = document.getElementById('categoriaGampLeyenda'); return { v: e.value, d: e.disabled, l: l.textContent, oculta: l.hidden, si: systemInfo.categoriaGamp }; });
      await hasta(async () => (await lee()).d, 15000);
      let pant = await lee();
      ok(pant.v === 'GAMP 3' && pant.d === true && pant.si === 'GAMP 3' && /Definida por decisión del \d{1,2}\/\d{1,2}; se cambia desde el panel de Agentes/.test(pant.l) && !pant.oculta, 'decision: tras aceptar #categoriaGamp vale «GAMP 3», esta bloqueado y la leyenda explica por que (' + pant.l + ')');
      let pr = await proyecto(D1.id);
      ok(pr.gamp_category === 'GAMP 3' && /^corrida:/.test(pr.gamp_origen || ''), 'decision: el servidor tiene «GAMP 3» y gamp_origen «corrida:…»');
      if (DIR_RES) await d1.locator('#agentsPanel').screenshot({ path: path.join(DIR_RES, 'task-13-decidida.png') });
      ok(await d1.locator(sel('.ap-card-categoria')).count() === 1 && /GAMP 3/.test(await txt(d1, sel('.ap-card-categoria .ap-categoria-valor')) || '') && await d1.locator(sel('.ap-btn-cambiar')).count() === 1, 'decision: con decision vigente aparece la tarjeta de la categoria con «Cambiar categoría»');

      // 3) Recargar: sigue igual (la copia local no la pisa).
      await d1.reload({ waitUntil: 'domcontentloaded' });
      await hasta(() => d1.locator(sel('.ap-card')).count(), 30000);
      await splashListo(d1);
      await hasta(async () => (await lee()).d, 15000);
      pant = await lee();
      ok(pant.v === 'GAMP 3' && pant.d === true && pant.si === 'GAMP 3', 'decision: al recargar la pantalla sigue en «GAMP 3» y bloqueada');
      ok((await proyecto(D1.id)).gamp_category === 'GAMP 3', 'decision: al recargar el servidor sigue en «GAMP 3»');

      // 4) La copia local dice otra cosa: el servidor manda y la pantalla vuelve a «GAMP 3», sin ciclos de guardado.
      let envios = 0;
      d1.on('request', rq => { if (rq.method() === 'POST' && /\/snapshot/.test(rq.url())) envios++; });
      await d1.evaluate(async () => { systemInfo.categoriaGamp = 'GAMP 5'; document.getElementById('categoriaGamp').value = 'GAMP 5'; await saveToStorage(); });
      const volvio = await hasta(async () => (await lee()).v === 'GAMP 3' && (await lee()).si === 'GAMP 3', 40000);
      ok(!!volvio, 'decision: la copia local en «GAMP 5» se corrige sola: la pantalla vuelve a «GAMP 3»');
      ok((await proyecto(D1.id)).gamp_category === 'GAMP 3', 'decision: el servidor sigue en «GAMP 3» (la copia local no lo pisa)');
      await esperar(2500);
      const antes = envios;
      await esperar(8000);
      ok(envios === antes && antes >= 1 && antes <= 4, 'decision: sin ciclo de guardado: tras corregirse no hay mas envios en 8 s (' + antes + ' en total, ' + (envios - antes) + ' de mas)');
      ok((await lee()).v === 'GAMP 3' && (await lee()).d === true, 'decision: la pantalla queda estable en «GAMP 3»');

      // 5) Una categoria heredada que no es opcion del selector no se borra ni se cambia: se muestra como texto.
      const hered = await d1.evaluate(() => { const e = document.getElementById('categoriaGamp'); const antes = e.value; aplicarCategoriaGampDelServidor('Categoría vieja del cliente', { origen: null }); return { antes, v: e.value, l: document.getElementById('categoriaGampLeyenda').textContent, o: document.getElementById('categoriaGampLeyenda').hidden, opciones: Array.from(e.options).map(o => o.value).join('|') }; });
      ok(hered.v === hered.antes && /Categoría vieja del cliente/.test(hered.l) && !hered.o && !/Categoría vieja/.test(hered.opciones), 'decision: una categoria heredada fuera de las opciones se muestra como texto y no cambia el selector');
      await d1.evaluate(() => aplicarCategoriaGampDelServidor('GAMP 3', { origen: 'corrida:x' }));

      // 6) Segunda corrida: modificar a 4 pisa una categoria decidida → pide confirmar con motivo.
      await hasta(() => d1.locator(sel('.ap-btn-clasificar')).count(), 10000);   // tras recargar, la corrida decidida ya no esta a la vista
      await d1.click(sel('.ap-btn-clasificar'));
      await hasta(() => d1.locator(sel('.ap-card-resultado .ap-btn-modificar')).count(), 30000);
      await d1.click(sel('.ap-btn-modificar'));
      await hasta(() => d1.locator(sel('.ap-formulario')).count(), 5000);
      ok(await d1.locator(sel('.ap-formulario .ap-btn-enviar')).isDisabled(), 'decision: «Modificar» sin categoria ni motivo no se puede enviar');
      await d1.selectOption(sel('.ap-formulario .ap-select-categoria'), '4');
      await d1.locator(sel('.ap-formulario .ap-motivo')).fill('corto');
      ok(await d1.locator(sel('.ap-formulario .ap-btn-enviar')).isDisabled() && /faltan 5/.test(await txt(d1, sel('.ap-formulario .ap-contador-motivo')) || ''), 'decision: con un motivo de 5 caracteres sigue bloqueado y el contador dice cuantos faltan');
      await d1.locator(sel('.ap-formulario .ap-motivo')).fill('x'.repeat(501));
      ok(await d1.locator(sel('.ap-formulario .ap-btn-enviar')).isDisabled() && /sobran 1/.test(await txt(d1, sel('.ap-formulario .ap-contador-motivo')) || ''), 'decision: con 501 caracteres sigue bloqueado y el contador dice cuantos sobran');
      await d1.locator(sel('.ap-formulario .ap-motivo')).fill(MOTIVO);
      ok(await d1.locator(sel('.ap-formulario .ap-btn-enviar')).isEnabled(), 'decision: con categoria y motivo de 10 a 500 se puede continuar');
      let cuerpoVisto = null, pedidosM = 0;
      await d1.route('**/decision', async (ruta) => { pedidosM++; cuerpoVisto = ruta.request().postDataJSON(); await ruta.continue(); });
      await d1.click(sel('.ap-formulario .ap-btn-enviar'));
      await hasta(() => d1.locator(sel('.ap-card-confirmar')).count(), 10000);
      ok(await txt(d1, sel('.ap-card-confirmar .ap-cambio')) === 'Hoy: GAMP 3 → pasaría a GAMP 4', 'decision: aparece «Hoy: GAMP 3 → pasaría a GAMP 4»');
      ok(pedidosM === 0, 'decision: antes de confirmar no se manda nada');
      if (DIR_RES) await d1.locator('#agentsPanel').screenshot({ path: path.join(DIR_RES, 'task-13-confirmar.png') });
      await d1.locator(sel('.ap-card-confirmar .ap-motivo')).fill('');
      const confirmar = d1.locator(sel('.ap-card-confirmar .ap-btn-confirmar'));
      ok(await confirmar.isDisabled() && (await confirmar.textContent()).trim() === 'Confirmar cambio', 'decision: «Confirmar cambio» sin motivo esta bloqueado');
      await d1.evaluate(() => document.querySelector('#agentsPanelBody .ap-btn-confirmar').click());
      await esperar(600);
      ok(pedidosM === 0 && (await proyecto(D1.id)).gamp_category === 'GAMP 3', 'decision: «Confirmar cambio» sin motivo no envia nada y el servidor sigue en «GAMP 3»');
      // Sin respuesta del servidor: aviso, botones de nuevo habilitados, nada cambia.
      await d1.unroute('**/decision');
      await d1.route('**/decision', (r) => r.abort());
      await d1.locator(sel('.ap-card-confirmar .ap-motivo')).fill(MOTIVO);
      await d1.click(sel('.ap-btn-confirmar'));
      await hasta(() => d1.locator(sel('.ap-aviso')).count(), 10000);
      ok(/No hubo respuesta/.test(await txt(d1, sel('.ap-aviso')) || '') && await d1.locator(sel('.ap-btn-confirmar')).isEnabled() && await d1.locator(sel('.ap-card-confirmar .ap-motivo')).inputValue() === MOTIVO, 'decision: sin respuesta del servidor: aviso y el motivo escrito se conserva');
      await d1.unroute('**/decision');
      await d1.route('**/decision', async (ruta) => { cuerpoVisto = ruta.request().postDataJSON(); await ruta.continue(); });
      await d1.click(sel('.ap-btn-confirmar'));
      await hasta(() => d1.locator(sel('.ap-card-decidida')).count(), 30000);
      await d1.unroute('**/decision');
      ok(cuerpoVisto && cuerpoVisto.decision === 'modificada' && cuerpoVisto.categoria_final === '4' && cuerpoVisto.categoria_vigente_vista === 'GAMP 3' && cuerpoVisto.confirmar_cambio === true && cuerpoVisto.motivo === MOTIVO, 'decision: el pedido lleva la categoria que se vio, confirmar_cambio verdadero y el motivo');
      await esperarCat(D1.id, 'GAMP 4');
      pr = await proyecto(D1.id);
      ok(pr.gamp_category === 'GAMP 4' && /^corrida:/.test(pr.gamp_origen || ''), 'decision: confirmar con motivo cambia el servidor a «GAMP 4»');
      ok(await txt(d1, sel('.ap-card-decidida .ap-decidida-que')) === 'Modificada: GAMP 4' && (await txt(d1, sel('.ap-card-decidida .ap-decidida-motivo')) || '').includes(MOTIVO), 'decision: la tarjeta «Decidida» dice «Modificada: GAMP 4» y el motivo');
      await hasta(async () => (await lee()).v === 'GAMP 4', 15000);
      ok((await lee()).v === 'GAMP 4' && (await lee()).d === true, 'decision: la pantalla pasa a «GAMP 4»');

      // 7) Aceptar una propuesta distinta de la vigente pide confirmar; cancelar no envia; rechazar no toca el proyecto.
      await d1.click(sel('.ap-card-decidida .ap-btn-cerrar'));
      await d1.click(sel('.ap-btn-clasificar'));
      await hasta(() => d1.locator(sel('.ap-card-resultado .ap-btn-aceptar')).count(), 30000);
      await d1.click(sel('.ap-btn-aceptar'));
      await hasta(() => d1.locator(sel('.ap-card-confirmar')).count(), 10000);
      ok(await txt(d1, sel('.ap-card-confirmar .ap-cambio')) === 'Hoy: GAMP 4 → pasaría a GAMP 3' && await d1.locator(sel('.ap-btn-confirmar')).isDisabled(), 'decision: aceptar una propuesta distinta de la vigente pide confirmar con motivo');
      await d1.click(sel('.ap-card-confirmar .ap-btn-cancelar'));
      ok(await d1.locator(sel('.ap-card-confirmar')).count() === 0 && await d1.locator(sel('.ap-btn-aceptar')).count() === 1, 'decision: cancelar vuelve a los tres botones');
      await d1.click(sel('.ap-btn-rechazar'));
      await hasta(() => d1.locator(sel('.ap-formulario .ap-motivo')).count(), 5000);
      ok(await d1.locator(sel('.ap-formulario .ap-btn-enviar')).isEnabled(), 'decision: rechazar con motivo vacio se puede enviar (el motivo es opcional)');
      await d1.click(sel('.ap-formulario .ap-btn-enviar'));
      await hasta(() => d1.locator(sel('.ap-card-decidida')).count(), 30000);
      ok(await txt(d1, sel('.ap-card-decidida .ap-decidida-que')) === 'Rechazada', 'decision: la tarjeta «Decidida» dice «Rechazada»');
      pr = await proyecto(D1.id);
      ok(pr.gamp_category === 'GAMP 4' && (await lee()).v === 'GAMP 4', 'decision: rechazar no cambia el proyecto (servidor y pantalla siguen en «GAMP 4»)');

      // 8) Cambiar categoria a mano.
      await d1.click(sel('.ap-card-decidida .ap-btn-cerrar'));
      await d1.click(sel('.ap-btn-cambiar'));
      await hasta(() => d1.locator(sel('.ap-card-categoria .ap-formulario')).count(), 5000);
      await d1.selectOption(sel('.ap-card-categoria .ap-select-categoria'), '4');
      await d1.locator(sel('.ap-card-categoria .ap-motivo')).fill(MOTIVO);
      ok(await d1.locator(sel('.ap-card-categoria .ap-btn-enviar')).isDisabled(), 'decision: cambiar a la misma categoria que ya tiene no se puede enviar');
      await d1.selectOption(sel('.ap-card-categoria .ap-select-categoria'), '1');
      ok(await txt(d1, sel('.ap-card-categoria .ap-cambio')) === 'Hoy: GAMP 4 → pasaría a GAMP 1' && await d1.locator(sel('.ap-card-categoria .ap-btn-enviar')).isEnabled(), 'decision: cambiar a mano muestra «Hoy: GAMP 4 → pasaría a GAMP 1»');
      await d1.click(sel('.ap-card-categoria .ap-btn-enviar'));
      await esperarCat(D1.id, 'GAMP 1');
      pr = await proyecto(D1.id);
      ok(pr.gamp_category === 'GAMP 1' && pr.gamp_origen === 'manual_panel', 'decision: cambiar a mano deja «GAMP 1» y gamp_origen «manual_panel»');
      await hasta(async () => (await lee()).v === 'GAMP 1', 15000);
      ok((await lee()).v === 'GAMP 1' && (await lee()).d === true && /GAMP 1/.test(await txt(d1, sel('.ap-card-categoria .ap-categoria-valor')) || ''), 'decision: la pantalla y la tarjeta pasan a «GAMP 1»');

      // 9) Dos pestañas: la primera no pisa lo que decidio la segunda.
      await d1.click(sel('.ap-btn-clasificar'));
      await hasta(() => d1.locator(sel('.ap-card-resultado .ap-btn-modificar')).count(), 30000);
      const d2 = await abrirPanel(sDec, D1.id);
      await hasta(() => d2.locator(sel('.ap-card-resultado .ap-btn-aceptar')).count(), 30000);
      ok(await txt(d2, sel('.ap-card-resultado .ap-resultado-categoria')) === 'Categoría 3', 'decision: la segunda pestaña ve la misma corrida pendiente');
      await d2.click(sel('.ap-btn-aceptar'));
      await hasta(() => d2.locator(sel('.ap-card-confirmar')).count(), 10000);
      await d2.locator(sel('.ap-card-confirmar .ap-motivo')).fill(MOTIVO);
      await d2.click(sel('.ap-btn-confirmar'));
      await hasta(() => d2.locator(sel('.ap-card-decidida')).count(), 30000);
      ok((await proyecto(D1.id)).gamp_category === 'GAMP 3', 'decision: la segunda pestaña decidio «GAMP 3»');
      // La primera, sin recargar, ya vio «Hoy: GAMP 1»: decide modificar a 4.
      await d1.click(sel('.ap-btn-modificar'));
      await d1.selectOption(sel('.ap-formulario .ap-select-categoria'), '4');
      await d1.locator(sel('.ap-formulario .ap-motivo')).fill(MOTIVO);
      await d1.click(sel('.ap-formulario .ap-btn-enviar'));
      await hasta(() => d1.locator(sel('.ap-card-confirmar')).count(), 10000);
      ok(await txt(d1, sel('.ap-card-confirmar .ap-cambio')) === 'Hoy: GAMP 1 → pasaría a GAMP 4', 'decision: la primera pestaña todavia muestra «Hoy: GAMP 1»');
      await d1.click(sel('.ap-btn-confirmar'));
      await hasta(async () => (await txt(d1, sel('.ap-card-confirmar .ap-cambio'))) === 'Hoy: GAMP 3 → pasaría a GAMP 4', 15000);
      ok(await txt(d1, sel('.ap-card-confirmar .ap-cambio')) === 'Hoy: GAMP 3 → pasaría a GAMP 4' && /cambió/.test(await txt(d1, sel('.ap-aviso')) || ''), 'decision: el 409 recarga y muestra la comparacion nueva «Hoy: GAMP 3 → pasaría a GAMP 4»');
      ok((await proyecto(D1.id)).gamp_category === 'GAMP 3', 'decision: la primera pestaña no sobrescribio: el servidor sigue en «GAMP 3»');
      // Confirma otra vez: la corrida ya tiene decision (409): se recarga la corrida y no se pisa nada.
      await d1.click(sel('.ap-btn-confirmar'));
      await hasta(() => d1.locator(sel('.ap-card-decidida')).count(), 15000);
      ok(await txt(d1, sel('.ap-card-decidida .ap-decidida-que')) === 'Aceptada: GAMP 3' && /ya tenía una decisión/.test(await txt(d1, sel('.ap-aviso')) || '') && (await proyecto(D1.id)).gamp_category === 'GAMP 3', 'decision: «ya tiene decisión» recarga la corrida (la de la otra pestaña) y no pisa nada');
      await d2.close();

      // 10) Los motivos escritos no quedan en la consola, el almacenamiento local ni la direccion.
      ok(!consolaDec.some(t => t.includes('alcance del sistema')) && await d1.evaluate((f) => !JSON.stringify(Object.assign({}, localStorage)).includes(f) && !location.href.includes(f), 'alcance del sistema'), 'decision: el motivo escrito no esta en la consola, localStorage ni la direccion');
      await d1.close();
    } finally { await sDec.detener(); }

    // ── Corridas anteriores y descripcion cambiada ──
    const sCor = await A.arrancar({ auth: false, env: { AGENTES_GUION: guion } });
    try {
      const K1 = await sembrar(sCor, 'Sistema de pesaje', TEXTO_BASE);
      const proyectoK = async () => ((await (await fetch(sCor.base + '/api/projects/' + K1.id)).json()).project) || {};
      const corridasK = async () => (((await K1.llamar('GET', '/agentes/corridas')).data.corridas) || []);
      const consolaCor = [];
      const k1 = await abrirPanel(sCor, K1.id);
      k1.on('console', m => consolaCor.push(m.text()));
      const sel = (c) => '#agentsPanelBody ' + c;
      ok(await k1.locator(sel('.ap-corridas')).count() === 0, 'corridas: sin corridas no hay seccion «Corridas anteriores»');
      // Corrida 1: aceptada. Corrida 2: queda pendiente.
      await k1.click(sel('.ap-btn-clasificar'));
      await hasta(() => k1.locator(sel('.ap-card-resultado .ap-btn-aceptar')).count(), 30000);
      await k1.click(sel('.ap-btn-aceptar'));
      await hasta(() => k1.locator(sel('.ap-card-decidida')).count(), 30000);
      await k1.click(sel('.ap-card-decidida .ap-btn-cerrar'));
      await k1.click(sel('.ap-btn-clasificar'));
      await hasta(() => k1.locator(sel('.ap-card-resultado .ap-btn-aceptar')).count(), 30000);
      ok((await corridasK()).length === 2, 'corridas: la bitacora tiene dos corridas');
      await k1.reload({ waitUntil: 'domcontentloaded' });
      await hasta(() => k1.locator(sel('.ap-card-resultado')).count(), 30000);
      await hasta(() => k1.locator(sel('.ap-corridas')).count(), 15000);
      await splashListo(k1);
      ok(await txt(k1, sel('details.ap-corridas > summary')) === 'Corridas anteriores (2)', 'corridas: «Corridas anteriores (2)»');
      ok(await k1.evaluate(() => !document.querySelector('#agentsPanelBody details.ap-corridas').open), 'corridas: la seccion llega plegada');
      await k1.click(sel('details.ap-corridas > summary'));
      const filas = await k1.locator(sel('.ap-corrida-fila')).allTextContents();
      ok(filas.length === 2 && /^\d{2}\/\d{2} \d{2}:\d{2} · Categoría 3 · sin decisión$/.test(filas[0].trim()) && /^\d{2}\/\d{2} \d{2}:\d{2} · Categoría 3 · aceptada$/.test(filas[1].trim()), 'corridas: dos filas, la nueva «sin decisión» y la vieja «aceptada» (' + filas.map(f => f.trim()).join(' | ') + ')');
      ok(await k1.locator(sel('.ap-card-resultado .ap-btn-aceptar')).count() === 1, 'corridas: la ultima con propuesta ofrece «Aceptar»');
      // Abrir la primera (la vieja, decidida): recorrido completo con cita.
      await k1.locator(sel('.ap-corrida-fila')).nth(1).click();
      await hasta(() => k1.locator(sel('.ap-card-decidida')).count(), 15000);
      ok(await txt(k1, sel('.ap-card-decidida .ap-decidida-que')) === 'Aceptada: GAMP 3' && await k1.locator(sel('.ap-btn-aceptar')).count() === 0, 'corridas: abrir la vieja muestra «Decidida» y sin botones de decision');
      ok(await k1.evaluate(() => document.querySelector('#agentsPanelBody details.ap-corridas').open), 'corridas: la lista sigue abierta tras abrir una corrida');
      await k1.click(sel('details.ap-recorrido > summary'));
      const conCitaK = (await corridasK()).length ? ((await K1.llamar('GET', '/agentes/corridas/' + filasId(await corridasK(), 1))).data.corrida.salida_json.respuestas || []).filter(x => x.cita).length : 0;
      ok(conCitaK > 0 && await k1.locator(sel('details.ap-recorrido .ap-resp-cita')).count() === conCitaK && await k1.locator(sel('details.ap-recorrido .ap-resp-cita')).first().isVisible(), 'corridas: la corrida vieja muestra su recorrido completo con la cita (' + conCitaK + ')');
      // A 1700x950 con varias tarjetas, el cuerpo se desplaza hasta el final y la ultima tarjeta queda por encima de la barra del boton de plegar.
      await k1.setViewportSize({ width: 1700, height: 950 }); await esperar(400);
      const geo = await k1.evaluate(() => { const b = document.getElementById('agentsPanelBody'); b.scrollTop = b.scrollHeight; const u = b.lastElementChild.getBoundingClientRect(), bar = document.getElementById('btnToggleAgents').getBoundingClientRect(); return { scroll: b.scrollHeight > b.clientHeight, abajo: u.bottom, barra: bar.top, n: document.querySelectorAll('#agentsPanelBody .ap-bloque-gampi .ap-bloque-cuerpo > *').length }; });
      ok(geo.n >= 3 && geo.scroll && geo.abajo <= geo.barra, 'scroll del cuerpo: al llegar al final la ultima tarjeta queda por encima de la barra (' + Math.round(geo.abajo) + ' <= ' + Math.round(geo.barra) + ', ' + geo.n + ' tarjetas)');
      if (CAP_T16) await k1.screenshot({ path: path.join(CAP_T16, 'task-16-scroll.png') });
      await k1.setViewportSize({ width: 1600, height: 900 }); await esperar(300);
      if (DIR_RES) { await k1.click(sel('details.ap-recorrido > summary')); await k1.locator(sel('details.ap-corridas')).scrollIntoViewIfNeeded(); await k1.locator('#agentsPanel').screenshot({ path: path.join(DIR_RES, 'task-14-corridas.png') }); }
      // La nueva vuelve con sus botones.
      await k1.locator(sel('.ap-corrida-fila')).nth(0).click();
      await hasta(() => k1.locator(sel('.ap-card-resultado .ap-btn-aceptar')).count(), 15000);
      ok(await k1.locator(sel('.ap-btn-aceptar')).count() === 1, 'corridas: abrir la ultima con propuesta ofrece «Aceptar»');
      // Editar la descripcion desde el panel.
      await k1.locator(sel('.ap-corrida-fila')).nth(1).click();
      await hasta(() => k1.locator(sel('.ap-card-decidida .ap-btn-cerrar')).count(), 15000);
      await k1.click(sel('.ap-card-decidida .ap-btn-cerrar'));
      await hasta(() => k1.locator(sel('.ap-card-listo')).count(), 10000);
      ok(await k1.locator(sel('.ap-card-cambio')).count() === 0, 'corridas: con la misma descripcion no hay aviso de cambio');
      await k1.click(sel('.ap-card-listo .ap-btn-secundario'));
      await k1.locator(sel('textarea')).fill(TEXTO_BASE + ' Se agrega una balanza de control.');
      await k1.click(sel('.ap-card-descripcion .ap-btn-primario'));
      await hasta(() => k1.locator(sel('.ap-card-cambio')).count(), 15000);
      ok(await txt(k1, sel('.ap-card-cambio .ap-card-titulo')) === 'La descripción cambió desde la última corrida' && await k1.locator(sel('.ap-card-cambio .ap-btn-reclasificar')).count() === 1 && (await txt(k1, sel('.ap-card-cambio .ap-btn-reclasificar'))) === 'Volver a clasificar', 'corridas: aviso «La descripción cambió desde la última corrida» con «Volver a clasificar»');
      ok(await k1.locator(sel('.ap-card-resultado')).count() === 0, 'corridas: con la descripcion cambiada no se muestra sola la corrida pendiente');
      if (DIR_RES) await k1.locator('#agentsPanel').screenshot({ path: path.join(DIR_RES, 'task-14-descripcion-cambio.png') });
      ok((await proyectoK()).gamp_category === 'GAMP 3', 'corridas: editar la descripcion no toca la categoria decidida («GAMP 3»)');
      // La corrida pendiente vieja ya no ofrece «Aceptar».
      await hasta(() => k1.locator(sel('.ap-corrida-fila')).count(), 10000);
      await k1.locator(sel('.ap-corrida-fila')).nth(0).click();
      await hasta(() => k1.locator(sel('.ap-card-resultado')).count(), 15000);
      ok(await k1.locator(sel('.ap-btn-aceptar')).count() === 0 && await k1.locator(sel('.ap-btn-modificar')).count() === 0 && await k1.locator(sel('.ap-btn-rechazar')).count() === 0, 'corridas: tras editar la descripcion la corrida vieja no ofrece decidir');
      ok(/Corrida con una descripción anterior/.test(await txt(k1, sel('.ap-card-resultado')) || ''), 'corridas: la corrida vieja dice «Corrida con una descripción anterior»');
      await k1.click(sel('.ap-card-resultado .ap-btn-cerrar'));
      await hasta(() => k1.locator(sel('.ap-card-listo')).count(), 10000);
      // Volver a clasificar: corrida nueva con la huella nueva.
      const huellaVieja = (await corridasK())[0].entrada_sha256;
      await k1.click(sel('.ap-card-cambio .ap-btn-reclasificar'));
      await hasta(() => k1.locator(sel('.ap-card-resultado .ap-btn-aceptar')).count(), 30000);
      const trasK = await corridasK();
      ok(trasK.length === 3 && trasK[0].entrada_sha256 !== huellaVieja && trasK[0].entrada_sha256 === (await K1.llamar('GET', '/agentes/estado')).data.descripcion.sha256, 'corridas: «Volver a clasificar» crea una corrida con la huella nueva');
      await hasta(() => k1.locator(sel('.ap-card-cambio')).count().then(n => n === 0), 10000);
      ok(await k1.locator(sel('.ap-card-cambio')).count() === 0 && await txt(k1, sel('details.ap-corridas > summary')) === 'Corridas anteriores (3)', 'corridas: tras reclasificar el aviso desaparece y la lista tiene 3');
      ok((await proyectoK()).gamp_category === 'GAMP 3', 'corridas: reclasificar no toca la categoria decidida');
      // Con el panel abierto, un cambio hecho afuera se ve al volver a abrirlo (sin recargar la pagina).
      await k1.click('#btnToggleAgents'); await esperar(500);
      await fetch(sCor.base + '/api/projects/' + K1.id + '/descripcion', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ descripcion_sistema: TEXTO_BASE + ' Otra version del texto.' }) });
      await k1.click('#btnToggleAgents');
      await hasta(() => k1.locator(sel('.ap-card-cambio')).count(), 15000);
      ok(await k1.locator(sel('.ap-card-cambio')).count() === 1 && await k1.locator(sel('.ap-btn-aceptar')).count() === 0, 'corridas: al volver a abrir el panel se ve la descripcion cambiada afuera y «Aceptar» ya no esta');
      ok(!consolaCor.some(t => t.includes('balanza de control') || t.includes('Otra version del texto')) && await k1.evaluate(() => !JSON.stringify(Object.assign({}, localStorage)).includes('balanza de control') && !location.href.includes('balanza')), 'corridas: la descripcion no esta en la consola, localStorage ni la direccion');
      await k1.close();
    } finally { await sCor.detener(); }

    // Derivacion a una persona: «Aceptar» no existe; «Modificar» elige la categoria sin confirmacion previa.
    const guionH = path.join(tmp, 'guion_humano.json'), descH = path.join(tmp, 'desc_humano.txt');
    execFileSync(A.PY, [path.join(__dirname, '_guion_agentes.py'), guionH, descH, '--humano']);
    const sHum = await A.arrancar({ auth: false, env: { AGENTES_GUION: guionH } });
    try {
      const H1 = await sembrar(sHum, 'Sistema de registro', TEXTO_BASE);
      const h1 = await abrirPanel(sHum, H1.id);
      await h1.click('#agentsPanelBody .ap-btn-clasificar');
      await hasta(() => h1.locator('#agentsPanelBody .ap-card-resultado').count(), 30000);
      ok(await txt(h1, '#agentsPanelBody .ap-resultado-categoria') === 'Requiere revisión humana' && await h1.locator('#agentsPanelBody .ap-btn-aceptar').isDisabled(), 'derivacion: «Aceptar» esta bloqueado cuando no hay categoria propuesta');
      ok(await h1.locator('#agentsPanelBody .ap-btn-modificar').isEnabled() && await h1.locator('#agentsPanelBody .ap-btn-rechazar').isEnabled(), 'derivacion: «Modificar» y «Rechazar» estan habilitados');
      await h1.click('#agentsPanelBody .ap-btn-modificar');
      await h1.selectOption('#agentsPanelBody .ap-formulario .ap-select-categoria', '5');
      await h1.locator('#agentsPanelBody .ap-formulario .ap-motivo').fill('La persona de calidad la define como desarrollo a medida');
      await h1.click('#agentsPanelBody .ap-formulario .ap-btn-enviar');
      await hasta(() => h1.locator('#agentsPanelBody .ap-card-decidida').count(), 30000);
      const prH = (await (await fetch(sHum.base + '/api/projects/' + H1.id)).json()).project;
      ok(prH.gamp_category === 'GAMP 5' && /^corrida:/.test(prH.gamp_origen || '') && await h1.locator('#agentsPanelBody .ap-card-confirmar').count() === 0, 'derivacion: sin categoria previa, modificar la fija en «GAMP 5» sin pedir confirmacion');
      await h1.close();
    } finally { await sHum.detener(); }

    // ── Tarea 15: descripcion del sistema en el alta y la edicion; categoria de solo lectura con decision ──
    try {
      const sAlta = await A.arrancar({ auth: false, env: { AGENTES_GUION: guion } });
      try {
        const CAP_ALTA = process.env.SV_CAPTURA_ALTA || '', CAP_EDICION = process.env.SV_CAPTURA_EDICION || '';
        const SEMILLA = 'Planilla de control de lotes con registro de pesadas y firma del analista. ';
        const D300 = SEMILLA.repeat(6).slice(0, 299) + '.';   // 300 caracteres y sin espacios al final
        const splashSeguro = (pg) => hasta(async () => { try { return await pg.evaluate(() => { const e = document.getElementById('splashScreen'); return !e || getComputedStyle(e).display === 'none' || getComputedStyle(e).visibility === 'hidden' || e.classList.contains('splash-removed'); }); } catch (_) { return false; } }, 20000);
        const preparar = async () => {
          const pg = await abrir(sAlta.base, '/index.html');
          await pg.evaluate(([k]) => { localStorage.setItem(k, '0'); localStorage.setItem('smartValidation.conclusionsPanel.collapsed', '1'); }, [CLAVE]);
          await pg.reload({ waitUntil: 'domcontentloaded' });
          await splashSeguro(pg); await esperar(800);
          return pg;
        };
        const crearYEsperar = async (pg) => {
          const antes = await pg.evaluate(() => window.ValidationSuite.projects.getActiveId());
          await pg.click('#wizBtnConfirm');
          await pg.waitForFunction((a) => { const v = window.ValidationSuite && window.ValidationSuite.projects; const id = v && v.getActiveId(); return !!id && id !== a; }, antes, { timeout: 40000 });
          await pg.waitForLoadState('domcontentloaded'); await splashSeguro(pg); await esperar(800);
          return pg.evaluate(() => window.ValidationSuite.projects.getActiveId());
        };
        const desc = async (id) => (await (await fetch(sAlta.base + '/api/projects/' + id + '/descripcion')).json());
        const avisos = (pg) => pg.evaluate(() => Array.from(document.querySelectorAll('#notificationContainer .notification')).map(n => n.textContent));
        const tieneAviso = async (pg, t) => !!(await hasta(async () => (await avisos(pg)).some(x => x.includes(t)), 8000, 150));

        // A: alta con descripcion de 300 caracteres
        const pa = await preparar();
        const consolaA = []; pa.on('console', m => consolaA.push(m.text()));
        await pa.evaluate(() => handleProjectNew());
        await pa.fill('#wizProjectName', 'Sistema del alta');
        ok(await pa.locator('#wizDescripcion').count() === 1 && /Descripción del sistema \(opcional\)/.test(await pa.evaluate(() => document.getElementById('wizDescripcion').closest('div').textContent)), 'alta: el asistente tiene el campo «Descripción del sistema (opcional)»');
        ok(/Si queda vacía, podés completarla después: los agentes la necesitan\./.test(await pa.evaluate(() => document.getElementById('wizDescripcion').closest('div').textContent)), 'alta: la nota explica que se puede completar despues');
        ok(await pa.locator('#wizGampCat').isEnabled(), 'alta: el desplegable de categoria del asistente sigue editable');
        await pa.fill('#wizDescripcion', '😀😀😀');
        ok(await txt(pa, '#wizDescripcionContador') === 'Faltan 197 para el mínimo de 200', 'alta: el contador cuenta un emoji como 1');
        await pa.fill('#wizDescripcion', '   \n  ');
        ok(await txt(pa, '#wizDescripcionContador') === 'Faltan 200 para el mínimo de 200', 'alta: el contador no cuenta los espacios de los extremos (solo espacios = 0)');
        await pa.fill('#wizDescripcion', 'x'.repeat(8001));
        ok(/^Sobran 1: el máximo es 8000$/.test(await txt(pa, '#wizDescripcionContador') || '') && await pa.locator('#wizDescripcionContador.desc-contador-mal').count() === 1, 'alta: el contador avisa cuando sobran caracteres');
        await pa.click('#wizBtnNext');
        ok(await pa.evaluate(() => document.getElementById('wizStep1').style.display !== 'none') && await tieneAviso(pa, 'máximo'), 'alta: con el texto demasiado largo no se pasa al resumen y se avisa');
        await pa.fill('#wizDescripcion', D300);
        if (CAP_ALTA) { await pa.screenshot({ path: CAP_ALTA }); }
        ok(await txt(pa, '#wizDescripcionContador') === '300 caracteres (máximo 8000)', 'alta: el contador dice 300 caracteres y el máximo');
        await pa.click('#wizBtnNext');
        await hasta(() => pa.evaluate(() => document.getElementById('wizStep3').style.display !== 'none'), 5000);
        const resumen = await txt(pa, '#wizSummary');
        ok(/Descripción\s*300 caracteres/.test(resumen || '') && !(resumen || '').includes('Planilla de control'), 'alta: el resumen dice «300 caracteres» y no muestra el texto');
        const idA = await crearYEsperar(pa);
        const dA = await desc(idA);
        ok(!!idA && dA.ok && dA.descripcion === D300 && dA.chars === 300, 'alta: tras crear, GET /descripcion devuelve el texto de 300 caracteres');
        await hasta(() => pa.locator('#agentsPanelBody .ap-card-titulo').count(), 20000);
        ok(await txt(pa, '#agentsPanelBody .ap-card-titulo') === 'Falta el consentimiento', 'alta: el panel arranca en «Falta el consentimiento»');
        ok(!consolaA.some(t => t.includes('Planilla de control')) && await pa.evaluate(() => !JSON.stringify(Object.assign({}, localStorage, sessionStorage)).includes('Planilla de control') && !location.href.includes('Planilla')), 'alta: la descripcion no esta en la consola, el almacenamiento del navegador ni la direccion');
        ok(await pa.evaluate(() => sessionStorage.getItem('smartValidation.avisoDescripcion')) === null, 'alta: sin falla no queda marca de aviso');
        await pa.close();

        // B: alta sin descripcion (y con solo espacios): aviso, el alta sigue y no se manda ningun PUT
        const pb = await preparar();
        const putsB = []; pb.on('request', r => { if (r.method() === 'PUT' && /\/descripcion$/.test(r.url())) putsB.push(r.url()); });
        await pb.evaluate(() => handleProjectNew());
        await pb.fill('#wizProjectName', 'Sistema sin descripcion');
        await pb.fill('#wizDescripcion', '   \n ');
        await pb.click('#wizBtnNext');
        ok(await tieneAviso(pb, 'Conviene completar la descripción del sistema ahora: los agentes la necesitan.'), 'alta sin descripcion: aparece el aviso «Conviene completar la descripción del sistema ahora»');
        ok(/sin completar/.test(await txt(pb, '#wizSummary') || ''), 'alta sin descripcion: el resumen dice que falta');
        const idB = await crearYEsperar(pb);
        const dB = await desc(idB);
        ok(!!idB && dB.ok && dB.descripcion === null && putsB.length === 0, 'alta sin descripcion: el proyecto se crea y no se manda ningun PUT (aunque haya espacios)');
        await hasta(() => pb.locator('#agentsPanelBody .ap-card-titulo').count(), 20000);
        ok(await txt(pb, '#agentsPanelBody .ap-card-titulo') === 'Falta la descripción', 'alta sin descripcion: el panel arranca en «Falta la descripción»');
        await pb.close();

        // C: el PUT de la descripcion falla (500) durante el alta
        const pc = await preparar();
        await pc.route('**/api/projects/*/descripcion', (r) => r.request().method() === 'PUT' ? r.fulfill({ status: 500, contentType: 'application/json', body: '{"ok":false,"error":"Error interno."}' }) : r.continue());
        await pc.evaluate(() => handleProjectNew());
        await pc.fill('#wizProjectName', 'Sistema con falla');
        await pc.fill('#wizDescripcion', D300);
        await pc.click('#wizBtnNext');
        const erroresAntes = errores.length;
        const idC = await crearYEsperar(pc);
        ok(!!idC, 'alta con falla del PUT: el proyecto existe');
        ok(await tieneAviso(pc, 'El proyecto se creó, pero la descripción no se guardó. Cargala desde el panel de Agentes o al editar el proyecto.'), 'alta con falla del PUT: aparece el aviso de que la descripcion no se guardo');
        ok(await pc.evaluate(() => sessionStorage.getItem('smartValidation.avisoDescripcion')) === null, 'alta con falla del PUT: la marca de aviso se borra al leerla');
        ok((await desc(idC)).descripcion === null && errores.length === erroresAntes, 'alta con falla del PUT: no hay descripcion guardada ni excepciones');
        await pc.close();

        // D: edicion con la descripcion y la categoria
        const llamar = async (id, m, r, c) => { const x = await fetch(sAlta.base + '/api/projects/' + id + r, { method: m, headers: { 'Content-Type': 'application/json' }, body: c ? JSON.stringify(c) : undefined }); return { status: x.status, data: await x.json().catch(() => ({})) }; };
        const abrirEdicion = async (id) => {
          const pg = await abrir(sAlta.base, '/index.html');
          await pg.evaluate(([k, pid]) => { localStorage.setItem(k, '0'); localStorage.setItem('smartValidation.conclusionsPanel.collapsed', '1'); localStorage.setItem('vscActiveProjectId', pid); }, [CLAVE, id]);
          await pg.reload({ waitUntil: 'domcontentloaded' });
          await hasta(() => pg.locator('#agentsPanelBody .ap-card').count(), 30000);
          await splashSeguro(pg); await esperar(600);
          return pg;
        };
        const abrirDialogo = async (pg) => {
          await pg.evaluate(() => openEditProject());
          await hasta(() => pg.evaluate(() => getComputedStyle(document.getElementById('modalEditProject')).display !== 'none'), 10000);
          await esperar(600);
        };
        const E1 = await (async () => {   // proyecto con descripcion y consentimiento, sin decision
          const pg = await abrir(sAlta.base, '/index.html');
          await esperar(2500);
          await pg.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Sistema de edicion' }).catch(() => {}));
          await esperar(3500); await pg.waitForLoadState('domcontentloaded');
          const id = await hasta(() => pg.evaluate(() => window.ValidationSuite.projects.getActiveId()));
          await pg.close();
          await llamar(id, 'PUT', '/descripcion', { descripcion_sistema: TEXTO_BASE });
          const e0 = (await llamar(id, 'GET', '/agentes/estado')).data;
          await llamar(id, 'POST', '/agentes/consentimiento', { version: e0.consentimiento.version_actual });
          return id;
        })();
        const pe = await abrirEdicion(E1);
        const putsE = []; pe.on('request', r => { if (r.method() === 'PUT' && /\/descripcion$/.test(r.url())) putsE.push(r.postData()); });
        const consolaE = []; pe.on('console', m => consolaE.push(m.text()));
        await abrirDialogo(pe);
        ok(await pe.locator('#epDescripcion').inputValue() === TEXTO_BASE.trim(), 'edicion: el cuadro trae la descripcion guardada');
        ok(await pe.locator('#epGampCat').isEnabled() && await pe.locator('#epGampCatLeyenda').isHidden(), 'edicion sin decision: la categoria se puede cambiar y no hay leyenda');
        const nuevaDesc = 'Sistema de pesadas con balanzas conectadas, registro automatico de lotes y revision por calidad. '.repeat(3).trim();
        await pe.fill('#epDescripcion', nuevaDesc);
        ok(await txt(pe, '#epDescripcionContador') === [...nuevaDesc].length + ' caracteres (máximo 8000)', 'edicion: el contador cuenta lo escrito');
        await pe.selectOption('#epGampCat', 'GAMP 3');
        await pe.evaluate(() => { window.__refrescos = 0; const o = window.AgentsPanel.refresh; window.AgentsPanel.refresh = function () { window.__refrescos++; return o.apply(this, arguments); }; });
        await pe.click('button[onclick="saveEditProject()"]');
        await hasta(() => pe.evaluate(() => getComputedStyle(document.getElementById('modalEditProject')).display === 'none'), 15000);
        const dE = await desc(E1);
        ok(dE.ok && dE.descripcion === nuevaDesc && putsE.length === 1, 'edicion: cambiar la descripcion hace un PUT y queda guardada');
        ok(await pe.evaluate(() => window.__refrescos) >= 1, 'edicion: despues de guardar se actualiza el panel (refresh)');
        await hasta(() => pe.evaluate((n) => { const m = document.querySelector('#agentsPanelBody .ap-card-listo .ap-meta'); return m && m.textContent.trim() === n; }, [...nuevaDesc].length + ' caracteres'), 10000);
        ok(await txt(pe, '#agentsPanelBody .ap-card-listo .ap-meta') === [...nuevaDesc].length + ' caracteres', 'edicion: el panel muestra la descripcion nueva sin recargar');
        ok(await pe.evaluate(() => JSON.parse(localStorage.getItem('vscTestsData_v3') || '{}').systemInfo.categoriaGamp) === 'GAMP 3', 'edicion sin decision: la categoria elegida se guarda como hasta ahora');
        ok(!consolaE.some(t => t.includes('pesadas')) && await pe.evaluate(() => !JSON.stringify(Object.assign({}, localStorage, sessionStorage)).includes('balanzas conectadas') && !location.href.includes('balanzas')), 'edicion: la descripcion no esta en la consola, el almacenamiento ni la direccion');
        ok(!(await pe.evaluate(() => localStorage.getItem('vscTestsData_v3') || '')).includes('balanzas conectadas'), 'edicion: la descripcion no forma parte del snapshot del proyecto');

        // Sin cambios: ningun PUT. Solo espacios con una descripcion guardada: no la borra.
        putsE.length = 0;
        await abrirDialogo(pe);
        await pe.click('button[onclick="saveEditProject()"]');
        await hasta(() => pe.evaluate(() => getComputedStyle(document.getElementById('modalEditProject')).display === 'none'), 15000);
        ok(putsE.length === 0, 'edicion: sin tocar la descripcion no se manda ningun PUT');
        await abrirDialogo(pe);
        await pe.fill('#epDescripcion', '  \n  ');
        ok(/se mantiene la descripción guardada/.test(await txt(pe, '#epDescripcionContador') || ''), 'edicion: con el cuadro vacio se avisa que la descripcion guardada se mantiene');
        await pe.click('button[onclick="saveEditProject()"]');
        await hasta(() => pe.evaluate(() => getComputedStyle(document.getElementById('modalEditProject')).display === 'none'), 15000);
        ok(putsE.length === 0 && (await desc(E1)).descripcion === nuevaDesc, 'edicion: dejar el cuadro vacio o con espacios no manda PUT ni borra la descripcion');

        // Falla del PUT al editar: el cuadro sigue abierto y avisa
        await abrirDialogo(pe);
        await pe.route('**/api/projects/*/descripcion', (r) => r.request().method() === 'PUT' ? r.fulfill({ status: 500, contentType: 'application/json', body: '{"ok":false,"error":"Error interno."}' }) : r.continue());
        await pe.fill('#epDescripcion', nuevaDesc + ' Texto agregado.');
        await pe.click('button[onclick="saveEditProject()"]');
        ok(await tieneAviso(pe, 'No se pudo guardar la descripción') && await pe.evaluate(() => getComputedStyle(document.getElementById('modalEditProject')).display !== 'none'), 'edicion con falla del PUT: avisa y el cuadro sigue abierto');
        await pe.unroute('**/api/projects/*/descripcion');
        await pe.evaluate(() => closeEditProject());

        // Con decision: categoria de solo lectura, con su leyenda, y el guardado no la escribe
        const cat = await llamar(E1, 'POST', '/agentes/categoria', { categoria: '4', motivo: 'Decision de prueba para el cuadro de edicion', categoria_vigente_vista: null });
        ok(cat.status === 200, 'preparacion: categoria decidida por el servidor (HTTP ' + cat.status + ')');
        await pe.reload({ waitUntil: 'domcontentloaded' });
        await hasta(() => pe.locator('#agentsPanelBody .ap-card').count(), 30000);
        await splashSeguro(pe); await esperar(600);
        await abrirDialogo(pe);
        ok(await pe.locator('#epGampCat').isDisabled() && await pe.locator('#epGampCat').inputValue() === 'GAMP 4', 'edicion con decision: la categoria esta deshabilitada y muestra la vigente');
        if (CAP_EDICION) { await pe.screenshot({ path: CAP_EDICION }); }
        ok(/^Definida por decisión del \d{1,2}\/\d{1,2}; se cambia desde el panel de Agentes$/.test(await txt(pe, '#epGampCatLeyenda') || ''), 'edicion con decision: la leyenda dice desde cuando y donde se cambia');
        await pe.evaluate(() => { const s = document.getElementById('epGampCat'); s.disabled = false; s.value = 'GAMP 1'; });   // manipulacion: el guardado no debe escribirla
        await pe.click('button[onclick="saveEditProject()"]');
        await hasta(() => pe.evaluate(() => getComputedStyle(document.getElementById('modalEditProject')).display === 'none'), 15000);
        ok(await pe.evaluate(() => JSON.parse(localStorage.getItem('vscTestsData_v3') || '{}').systemInfo.categoriaGamp !== 'GAMP 1' && estadoVivoDelProyecto().systemInfo.categoriaGamp === 'GAMP 4'), 'edicion con decision: aunque se manipule el desplegable, el guardado no escribe la categoria');
        ok((await (await fetch(sAlta.base + '/api/projects/' + E1)).json()).project.gamp_category === 'GAMP 4', 'edicion con decision: en el servidor sigue «GAMP 4»');
        await pe.close();
      } finally { await sAlta.detener(); }
    } catch (e) { console.log('FALLA excepcion en la tarea 15: ' + (e && e.stack || e)); fallos++; }

    // Agentes apagados: el panel se ve, con la tarjeta «No disponible».
    apagado = await A.arrancar({ auth: false, env: { AGENTES_GUION: guion, AGENTES_HABILITADOS: '0' } });
    const p2 = await abrir(apagado.base, '/index.html');
    await esperar(2500);
    await p2.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Planilla de lotes' }).catch(() => {}));
    await esperar(3500); await p2.waitForLoadState('domcontentloaded');
    ok(!!(await hasta(() => p2.evaluate(() => window.ValidationSuite.projects.getActiveId()))), 'proyecto creado en el servidor con agentes apagados');
    await p2.evaluate((k) => localStorage.setItem(k, '0'), CLAVE);
    await p2.reload({ waitUntil: 'domcontentloaded' });
    await hasta(() => p2.locator('#agentsPanelBody .ap-nodisponible').count(), 30000);
    await hasta(() => p2.evaluate(() => { const e = document.getElementById('splashScreen'); return !e || getComputedStyle(e).display === 'none' || getComputedStyle(e).visibility === 'hidden' || e.classList.contains('splash-removed'); }), 20000);
    await esperar(800);
    ok(await p2.evaluate(() => !document.getElementById('agentsPanel').hidden), 'agentes apagados: el panel se ve');
    ok(/No disponible/.test(await txt(p2, '#agentsPanelBody .ap-nodisponible') || '') && await txt(p2, '#agentsPanelBody .ap-bloque-gampi .ap-nombre') === 'Gampi', 'agentes apagados: cabecera de Gampi y tarjeta «No disponible»');
    // Apagados: solo la cabecera y la tarjeta «No disponible»; nada de descripcion, consentimiento ni clasificar.
    ok(await p2.locator('#agentsPanelBody .ap-card').count() === 1 && await p2.locator('#agentsPanelBody .ap-nodisponible').count() === 1, 'agentes apagados: la unica tarjeta es «No disponible»');
    ok(await p2.locator('#agentsPanelBody textarea, #agentsPanelBody .ap-card-descripcion, #agentsPanelBody .ap-card-consentimiento, #agentsPanelBody .ap-btn-clasificar, #agentsPanelBody .ap-btn-primario').count() === 0, 'agentes apagados: sin descripcion, sin consentimiento y sin boton de clasificar');
    ok(!/Falta la descripci/.test(await txt(p2, '#agentsPanelBody') || ''), 'agentes apagados: no aparece «Falta la descripcion»');
    await p2.close();

    ok(errores.length === 0, 'sin errores de pagina ni de consola' + (errores.length ? ' ' + JSON.stringify(errores) : ''));
  } catch (e) {
    console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    const parado = await s.detener();
    ok(parado, 'servidor detenido (puerto ' + s.port + ' sin escucha)');
    if (apagado) ok(await apagado.detener(), 'servidor con agentes apagados detenido');
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (_) {}
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
