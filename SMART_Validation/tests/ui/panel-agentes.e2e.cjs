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
      ok(await txt(p, '#agentsPanelBody .ap-nombre') === 'Gampi', `(${etiqueta}) en el inicio el agente es Gampi`);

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
      await hasta(async () => await txt(p, '#agentsPanelBody .ap-nombre') === 'Gampi' && await p.evaluate(() => window.vsDocumentoAbierto && (window.vsDocumentoAbierto() || {}).type === 'HLRA'), 10000);
      ok(await p.evaluate(() => (window.vsDocumentoAbierto() || {}).type) === 'HLRA', `(${etiqueta}) vsDocumentoAbierto informa HLRA`);
      ok(await txt(p, '#agentsPanelBody .ap-nombre') === 'Gampi' && await txt(p, '#agentsPanelBody .ap-linea') === 'Categoría GAMP del sistema', `(${etiqueta}) con HLRA: Gampi y su linea`);
      ok(await p.locator('#agentsPanel .ap-avatar svg').count() === 1 && await p.locator('#agentsPanel .ap-avatar svg circle').count() >= 1, `(${etiqueta}) el avatar es un svg dentro del panel`);
      ok(await p.locator('#agentsPanelBody .ap-vacio').count() === 0, `(${etiqueta}) con HLRA no aparece el aviso de etapa sin agente`);

      // Documento URS abierto: sin agente.
      await p.evaluate(() => { closeValidationSuite(); vsClearEditor(); });   // sin tocar el selector: evita el aviso de cambios sin guardar
      await abrirDoc(p, 'URS');
      await hasta(() => p.locator('#agentsPanelBody .ap-vacio').count(), 10000);
      ok(await txt(p, '#agentsPanelBody .ap-vacio') === 'Esta etapa no tiene agente', `(${etiqueta}) con URS: «Esta etapa no tiene agente»`);
      ok(await p.locator('#agentsPanelBody .ap-nombre, #agentsPanelBody .ap-avatar, #agentsPanelBody .ap-card').count() === 0, `(${etiqueta}) con URS el panel no tiene nada mas`);

      // Cerrar el editor vuelve al inicio.
      await p.evaluate(() => closeValidationSuite());
      await hasta(async () => await txt(p, '#agentsPanelBody .ap-nombre') === 'Gampi', 10000);
      ok(await txt(p, '#agentsPanelBody .ap-nombre') === 'Gampi', `(${etiqueta}) al cerrar el editor vuelve la etapa de inicio`);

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
    ok(await p2.evaluate(() => !document.getElementById('agentsPanel').hidden), 'agentes apagados: el panel se ve');
    ok(/No disponible/.test(await txt(p2, '#agentsPanelBody .ap-nodisponible') || '') && await txt(p2, '#agentsPanelBody .ap-nombre') === 'Gampi', 'agentes apagados: cabecera de Gampi y tarjeta «No disponible»');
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
