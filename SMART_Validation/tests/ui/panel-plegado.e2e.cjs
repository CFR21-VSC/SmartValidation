// Prueba e2e del panel de Agentes plegable: un bloque por agente (Reedi primero, Gampi después), plegados por defecto,
// uno abierto a la vez, teclado, aria, estado corto de cada encabezado y el de Reedi tras cargar manuales.
// Servidor aislado sin autenticación; PDF fabricados (nada real); no se llama a ningún proveedor de IA.
const fs = require('fs'), path = require('path'), os = require('os');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');
const P = require('./_pdf-prueba.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;
const hasta = async (f, ms = 30000, paso = 200) => { const t = Date.now(); while (Date.now() - t < ms) { const v = await f(); if (v) return v; await esperar(paso); } return null; };
const CLAVE_PANEL = 'smartValidation.agentsPanel.collapsed';
const CAPTURAS = process.env.SV_CAPTURAS_PLEGADO || '';

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_plegado_'));
  const guion = path.join(tmp, 'guion.json'), descripcion = path.join(tmp, 'descripcion.txt');
  execFileSync(A.PY, [path.join(__dirname, '_guion_agentes.py'), guion, descripcion]);
  const s = await A.arrancar({ auth: false, env: { AGENTES_GUION: guion, LECTOR_REDUCIR_POR_MIN: '1000' } });
  let browser;
  try {
    ok(true, 'servidor aislado arriba en ' + s.port);
    browser = await A.chromium.launch();
    const errores = [], pedidos = [];
    const abrirPagina = async () => {
      const ctx = await browser.newContext({ viewport: { width: 1600, height: 900 } });
      const p = await ctx.newPage();
      p.on('pageerror', (e) => errores.push(String(e)));
      p.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) errores.push('consola: ' + m.text()); });
      p.on('request', (r) => pedidos.push({ m: r.method(), u: r.url() }));
      await p.goto(s.base + '/index.html', { waitUntil: 'domcontentloaded' });
      await p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects && window.LectorManual, null, { timeout: 30000 });
      return p;
    };
    const txt = (p, sel) => p.evaluate((q) => { const e = document.querySelector(q); return e ? e.textContent.trim() : null; }, sel);
    const exp = (p, id) => p.getAttribute('[data-agente="' + id + '"] .ap-bloque-cab', 'aria-expanded');
    const prepararCaptura = async (p) => {
      await hasta(() => p.evaluate(() => { const e = document.getElementById('splashScreen'); return !e || getComputedStyle(e).display === 'none' || getComputedStyle(e).visibility === 'hidden' || e.classList.contains('splash-removed'); }), 20000);
      await p.evaluate(() => { const n = document.getElementById('notificationContainer'); if (n) n.replaceChildren(); });
      await esperar(600);
    };
    const visible = (p, sel) => p.evaluate((q) => { const e = document.querySelector(q); if (!e) return false; const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; }, sel);

    const sem = await abrirPagina();
    await esperar(2500);
    await sem.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Planilla de lotes' }).catch(() => {}));
    await esperar(3500); await sem.waitForLoadState('domcontentloaded');
    const PID = await hasta(() => sem.evaluate(() => window.ValidationSuite.projects.getActiveId()));
    ok(!!PID, 'proyecto creado');
    await sem.context().close();

    const p = await abrirPagina();
    await p.evaluate((k) => localStorage.setItem(k, '0'), CLAVE_PANEL);
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => window.LectorManual, null, { timeout: 30000 });
    await hasta(() => p.locator('#agentsPanelBody .ap-bloque').count(), 30000);
    await hasta(() => txt(p, '[data-agente="lector"] .ap-estado-corto'), 15000);
    await esperar(1500);
    const claves0 = await p.evaluate(() => Object.keys(localStorage).sort().join(','));

    // Orden, encabezados y plegado por defecto.
    const ids = await p.evaluate(() => Array.from(document.querySelectorAll('#agentsPanelBody .ap-bloque')).map((b) => b.getAttribute('data-agente')));
    ok(JSON.stringify(ids) === JSON.stringify(['lector', 'clasificador-gamp']), 'orden: Reedi primero y Gampi después (' + ids.join(', ') + ')');
    ok(await txt(p, '[data-agente="lector"] .ap-nombre') === 'Reedi' && await txt(p, '[data-agente="lector"] .ap-linea') === 'Manuales del proveedor', 'encabezado de Reedi: nombre y línea');
    ok(await p.locator('[data-agente="lector"] .ap-avatar .pj-chico img[src="/img/personajes/reedi-chico.svg"]').count() === 1 && await p.locator('.ap-avatar-mono').count() === 0, 'Reedi: personaje chico (sin monograma)');
    ok(await txt(p, '[data-agente="clasificador-gamp"] .ap-nombre') === 'Gampi' && await txt(p, '[data-agente="clasificador-gamp"] .ap-linea') === 'Categoría GAMP del sistema', 'encabezado de Gampi: como antes');
    const tam = await p.evaluate(() => ['[data-agente="lector"] .ap-avatar .pj-chico', '[data-agente="clasificador-gamp"] .ap-avatar .pj-chico'].map((q) => { const r = document.querySelector(q).getBoundingClientRect(); return Math.round(r.width) + 'x' + Math.round(r.height); }).join(' '));
    ok(tam === '36x36 36x36', 'los dos personajes chicos miden lo mismo (' + tam + ')');
    ok(await exp(p, 'lector') === 'false' && await exp(p, 'clasificador-gamp') === 'false', 'los dos bloques nacen plegados (aria-expanded false)');
    ok(!(await visible(p, '[data-agente="lector"] .ap-btn-lector')) && !(await visible(p, '[data-agente="clasificador-gamp"] .ap-card')), 'plegados: el trabajo no se ve');
    ok(await p.evaluate(() => Array.from(document.querySelectorAll('#agentsPanelBody .ap-bloque-cab')).every((b) => b.tagName === 'BUTTON' && b.type === 'button' && !!document.getElementById(b.getAttribute('aria-controls')))), 'cada encabezado es un button con aria-controls hacia su cuerpo');
    ok(await txt(p, '[data-agente="lector"] .ap-estado-corto') === 'Sin manuales', 'estado de Reedi sin manuales: «Sin manuales»');
    ok(await txt(p, '[data-agente="clasificador-gamp"] .ap-estado-corto') === 'Falta la descripción', 'estado de Gampi: «Falta la descripción»');

    // Abrir y cerrar con el mouse; uno a la vez.
    await p.click('[data-agente="lector"] .ap-bloque-cab');
    ok(await exp(p, 'lector') === 'true' && await visible(p, '[data-agente="lector"] .ap-btn-lector') && /Reedi propone la descripción del sistema/.test(await txt(p, '[data-agente="lector"] .ap-lector-texto') || ''), 'clic en Reedi: se despliega y muestra el texto y «Leer un manual»');
    await p.click('[data-agente="clasificador-gamp"] .ap-bloque-cab');
    ok(await exp(p, 'clasificador-gamp') === 'true' && await exp(p, 'lector') === 'false' && !(await visible(p, '[data-agente="lector"] .ap-btn-lector')) && await visible(p, '[data-agente="clasificador-gamp"] textarea'), 'clic en Gampi: se abre y Reedi se pliega (uno a la vez)');
    await p.click('[data-agente="clasificador-gamp"] .ap-bloque-cab');
    ok(await exp(p, 'clasificador-gamp') === 'false' && !(await visible(p, '[data-agente="clasificador-gamp"] textarea')), 'segundo clic en Gampi: se pliega');

    // Teclado.
    await p.focus('[data-agente="lector"] .ap-bloque-cab');
    await p.keyboard.press('Enter');
    ok(await exp(p, 'lector') === 'true', 'Enter sobre el encabezado de Reedi lo despliega');
    await p.keyboard.press('Space');
    ok(await exp(p, 'lector') === 'false', 'Espacio sobre el encabezado de Reedi lo pliega');
    ok(await p.evaluate(() => document.activeElement && document.activeElement.classList.contains('ap-bloque-cab')), 'el foco se queda en el encabezado');
    ok(await p.evaluate(() => { const b = document.querySelector('[data-agente="lector"] .ap-bloque-cab'); b.focus(); const c = getComputedStyle(b); return c.outlineStyle !== 'none' && parseFloat(c.outlineWidth) >= 2; }), 'foco visible en el encabezado');

    // Lo escrito en Gampi sobrevive a plegar y desplegar.
    await p.click('[data-agente="clasificador-gamp"] .ap-bloque-cab');
    await p.fill('[data-agente="clasificador-gamp"] textarea', 'Texto de prueba');
    await p.click('[data-agente="lector"] .ap-bloque-cab');
    await p.click('[data-agente="clasificador-gamp"] .ap-bloque-cab');
    ok(await p.inputValue('[data-agente="clasificador-gamp"] textarea') === 'Texto de prueba', 'lo escrito en la descripción se conserva al plegar y desplegar');
    await p.fill('[data-agente="clasificador-gamp"] textarea', '');

    // Reedi: cargar un manual y ver el estado y la lista.
    await p.click('[data-agente="lector"] .ap-bloque-cab');
    const cargar = async (codigo) => {
      await p.click('.ap-btn-lector'); await p.waitForSelector('.lm-dialogo'); await hasta(() => p.locator('.lm-nuevo').count());
      await p.click('.lm-nuevo');
      await p.setInputFiles('#lmArchivo', { name: 'manual.pdf', mimeType: 'application/pdf', buffer: P.pdfManual() });
      await p.fill('#lmCodigo', codigo); await p.fill('#lmTitulo2', 'Manual de ' + codigo); await p.fill('#lmVersion', '1'); await p.fill('#lmMotivo', 'Alta del manual del proveedor.');
      await p.setChecked('#lmAutorizo', true);
      await p.click('.lm-enviar');
      await hasta(() => p.locator('.lm-contador, .lm-docs').count(), 60000);
      ok(await txt(p, '[data-agente="lector"] .ap-estado-corto') !== null, 'con el diálogo abierto el encabezado sigue visible');
      await p.keyboard.press('Escape');
      await hasta(() => p.locator('.lm-velo').count().then((n) => n === 0));
    };
    await cargar('MAN-UNO');
    ok(await hasta(async () => await txt(p, '[data-agente="lector"] .ap-estado-corto') === '1 manual', 8000) === true, 'tras cargar un manual: «1 manual»');
    ok(/MAN-UNO · \d+ páginas?/.test(await txt(p, '[data-agente="lector"] .ap-lector-lista') || ''), 'la lista de Reedi muestra código y páginas');
    ok(await exp(p, 'lector') === 'true', 'Reedi sigue desplegado tras cargar el manual');
    await cargar('MAN-DOS');
    ok(await hasta(async () => await txt(p, '[data-agente="lector"] .ap-estado-corto') === '2 manuales', 8000) === true, 'tras cargar otro manual: «2 manuales»');
    ok(await p.locator('[data-agente="lector"] .ap-lector-doc').count() === 2, 'la lista de Reedi tiene dos filas');
    if (CAPTURAS) { await prepararCaptura(p); await p.screenshot({ path: path.join(CAPTURAS, 'panel-plegado-2.png'), clip: await p.evaluate(() => { const r = document.getElementById('agentsPanel').getBoundingClientRect(); return { x: r.x, y: 0, width: r.width, height: 520 }; }) }); }

    // Nada nuevo en el almacenamiento del navegador; ni texto libre en las URL.
    const claves1 = await p.evaluate(() => Object.keys(localStorage).sort().join(','));
    ok(claves0 === claves1, 'el plegado no guarda nada en el almacenamiento del navegador');
    ok(!pedidos.some((q) => /MAN-UNO|MAN-DOS|Manual%20de|Texto%20de%20prueba/.test(q.u)), 'ninguna URL lleva texto libre');

    // Recarga: vuelve todo plegado y el estado de Reedi viene del servidor (2 manuales).
    await p.reload({ waitUntil: 'domcontentloaded' });
    await hasta(() => p.locator('#agentsPanelBody .ap-bloque').count(), 30000);
    ok(await hasta(async () => await txt(p, '[data-agente="lector"] .ap-estado-corto') === '2 manuales', 15000) === true, 'tras recargar: «2 manuales»');
    ok(await exp(p, 'lector') === 'false' && await exp(p, 'clasificador-gamp') === 'false', 'tras recargar todo vuelve plegado');
    if (CAPTURAS) { await prepararCaptura(p); await p.screenshot({ path: path.join(CAPTURAS, 'panel-plegado-1.png'), clip: await p.evaluate(() => { const r = document.getElementById('agentsPanel').getBoundingClientRect(); return { x: r.x, y: 0, width: r.width, height: 320 }; }) }); }

    ok(errores.length === 0, 'sin errores de consola ni de página' + (errores.length ? ': ' + errores.slice(0, 3).join(' | ') : ''));
  } catch (e) {
    ok(false, 'excepcion: ' + e.message);
  } finally {
    if (browser) await browser.close().catch(() => {});
    ok(await s.detener(), 'servidor detenido');
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
