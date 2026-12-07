// Prueba e2e del panel de conclusiones (panel derecho, solo lectura) de la pagina clasica: directa e incrustada.
// Servidor aislado (sin autenticacion, base y datos en carpeta temporal), datos inventados, un solo navegador.
const fs = require('fs'), path = require('path');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;
const hasta = async (f, ms = 30000, paso = 250) => { const t = Date.now(); while (Date.now() - t < ms) { const v = await f(); if (v) return v; await esperar(paso); } return null; };
const CAPTURAS = process.env.SV_CAPTURAS || '';
const XSS = '<img src=x onerror="window.__xss=1">Texto con etiqueta';

(async () => {
  const s = await A.arrancar({ auth: false });
  let browser;
  try {
    ok(true, 'servidor aislado arriba en ' + s.port);
    browser = await A.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const errores = [];
    const abrir = async (url) => {
      const p = await ctx.newPage();
      p.on('pageerror', e => errores.push(String(e)));
      p.on('console', m => { if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) errores.push('consola: ' + m.text()); });
      await p.goto(s.base + url, { waitUntil: 'domcontentloaded' });
      await p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects, null, { timeout: 30000 });
      return p;
    };

    // Siembra: proyecto con 1 protocolo, 1 carpeta, 2 pruebas; conclusion de proyecto, protocolo, carpeta y prueba 1.
    const sem = await abrir('/index.html');
    await esperar(2500);
    await sem.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Planilla de estabilidad' }).catch(() => {}));
    await esperar(3500); await sem.waitForLoadState('domcontentloaded');
    const PID = await hasta(() => sem.evaluate(() => window.ValidationSuite.projects.getActiveId()));
    ok(!!PID, 'proyecto creado');
    await sem.evaluate(async (xss) => {
      protocols.push({ id: 'p1', code: 'PIQ-001', name: 'Protocolo de instalacion', type: 'IQ', finalized: false, conclusion: 'Conclusion del protocolo de prueba', resultado: 'PASA' });
      groups.push({ id: 'g1', name: 'Carpeta de arranque', protocolId: 'p1', finalized: false, conclusion: 'Conclusion de la carpeta', resultado: 'PASA CON OBSERVACIONES' });
      tests.push({ id: 't1', tcId: 'TC-001', name: 'Prueba uno', groupId: 'g1', finalized: true, evidences: [], conclusion: xss, resultado: 'NO PASA' });
      tests.push({ id: 't2', tcId: 'TC-002', name: 'Prueba dos sin conclusion', groupId: 'g1', finalized: false, evidences: [], conclusion: '', resultado: '' });
      projectData.conclusion = 'Conclusion del cierre del proyecto'; projectData.resultado = 'PASA'; 
      await saveToStorage();
    }, XSS);
    await esperar(2500);
    await sem.close();

    const vacio = async (p) => { await p.evaluate(() => localStorage.removeItem('smartValidation.conclusionsPanel.collapsed')); };

    for (const [etiqueta, url] of [['directa', '/index.html'], ['incrustada', '/index.html?embed=1']]) {
      const p = await abrir(url);
      await hasta(() => p.evaluate(() => typeof tests !== 'undefined' && tests.length === 2), 30000);
      await vacio(p);
      await p.reload({ waitUntil: 'domcontentloaded' });
      await hasta(() => p.evaluate(() => typeof tests !== 'undefined' && tests.length === 2), 30000);
      await esperar(1200);
      const caja = (sel) => p.evaluate((q) => { const e = document.querySelector(q); if (!e) return null; const r = e.getBoundingClientRect(); return { x: r.x, w: r.width, h: r.height, d: getComputedStyle(e).display }; }, sel);

      // Cerrado por defecto: 40 px, sin cuerpo, contador 4 en la pestana.
      const cerrado = await caja('#conclusionsPanel');
      ok(cerrado && Math.round(cerrado.w) === 40, `(${etiqueta}) cerrado mide 40 px (mide ${cerrado && cerrado.w})`);
      ok((await p.locator('#conclusionsPanelCount').innerText()).trim() === '4', `(${etiqueta}) el contador dice 4 aun cerrado`);
      const sidebarCerr = await caja('#appSidebar'); const mainCerr = await caja('.app-main');
      ok(Math.round(cerrado.x + cerrado.w) <= 1280 && Math.round(mainCerr.x + mainCerr.w) <= Math.round(cerrado.x) + 1, `(${etiqueta}) cerrado no tapa el area de trabajo`);
      if (CAPTURAS && etiqueta === 'directa') {
        await hasta(() => p.evaluate(() => { const e = document.getElementById('splashScreen'); return !e || getComputedStyle(e).display === 'none' || getComputedStyle(e).visibility === 'hidden' || e.classList.contains('splash-removed'); }), 20000);
        await esperar(1500);
        await p.screenshot({ path: path.join(CAPTURAS, 'panel-cerrado.png') });
      }

      // Abrir.
      await p.click('#btnToggleConclusions');
      await esperar(500);
      const abierto = await caja('#conclusionsPanel');
      ok(abierto && Math.round(abierto.w) === 320, `(${etiqueta}) abierto mide 320 px (mide ${abierto && abierto.w})`);
      ok(await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), `(${etiqueta}) sin desborde horizontal de la pagina`);
      const m2 = await caja('.app-main');
      ok(m2.w >= 600 && Math.round(m2.x + m2.w) <= Math.round(abierto.x) + 1, `(${etiqueta}) el area de trabajo cede el espacio sin solaparse (ancho ${Math.round(m2.w)})`);
      const tarjetas = await p.evaluate(() => [...document.querySelectorAll('#conclusionsPanelBody .cp-card')].map(c => ({
        nivel: c.className.replace(/cp-card|cp-clickable|cp-current/g, '').trim(),
        nombre: c.querySelector('.cp-name').textContent, texto: c.querySelector('.cp-text').textContent,
        res: (c.querySelector('.cp-res') || {}).textContent || '' })));
      ok(tarjetas.length === 4, `(${etiqueta}) 4 tarjetas (hay ${tarjetas.length})`);
      ok(tarjetas.map(t => t.nivel).join() === 'cp-project,cp-protocol,cp-folder,cp-test', `(${etiqueta}) orden jerarquico proyecto, protocolo, carpeta, prueba (${tarjetas.map(t => t.nivel)})`);
      ok(tarjetas[0].texto === 'Conclusion del cierre del proyecto' && tarjetas[0].res === 'PASA', `(${etiqueta}) tarjeta de proyecto con texto y PASA`);
      ok(tarjetas[1].nombre === 'Protocolo de instalacion' && tarjetas[1].texto === 'Conclusion del protocolo de prueba' && tarjetas[1].res === 'PASA', `(${etiqueta}) tarjeta de protocolo`);
      ok(tarjetas[2].nombre === 'Carpeta de arranque' && tarjetas[2].texto === 'Conclusion de la carpeta' && tarjetas[2].res === 'PASA CON OBSERVACIONES', `(${etiqueta}) tarjeta de carpeta con PASA CON OBSERVACIONES`);
      ok(tarjetas[3].nombre === 'Prueba uno' && tarjetas[3].texto === XSS && tarjetas[3].res === 'NO PASA', `(${etiqueta}) tarjeta de prueba con NO PASA y texto literal`);
      ok(!(await p.evaluate(() => window.__xss)) && await p.locator('#conclusionsPanelBody img').count() === 0, `(${etiqueta}) la etiqueta <img onerror> se ve como texto y no se ejecuta`);
      ok(await p.locator('#conclusionsPanelBody', { hasText: 'Prueba dos' }).count() === 0, `(${etiqueta}) la prueba sin conclusion no aparece`);
      ok(await p.locator('#conclusionsPanelBody .cp-res-fail').count() === 1 && await p.locator('#conclusionsPanelBody .cp-res-obs').count() === 1, `(${etiqueta}) clases de resultado: 1 NO PASA y 1 con observaciones`);
      if (CAPTURAS && etiqueta === 'directa') await p.screenshot({ path: path.join(CAPTURAS, 'panel-abierto.png') });
      if (CAPTURAS && etiqueta === 'incrustada') await p.screenshot({ path: path.join(CAPTURAS, 'panel-abierto-incrustada.png') });

      // Clic en la tarjeta de prueba: selecciona esa prueba.
      ok(await p.evaluate(() => activeTestId !== 't1'), `(${etiqueta}) antes del clic la prueba uno no esta activa`);
      await p.click('#conclusionsPanelBody .cp-test');
      await esperar(600);
      ok(await p.evaluate(() => activeTestId === 't1'), `(${etiqueta}) el clic en la tarjeta de prueba selecciona la prueba uno`);
      ok(await p.locator('#conclusionsPanelBody .cp-test.cp-current').count() === 1, `(${etiqueta}) la tarjeta de la prueba activa queda marcada`);
      ok(await p.locator('#conclusionsPanelBody .cp-project.cp-clickable, #conclusionsPanelBody .cp-folder.cp-clickable').count() === 0, `(${etiqueta}) proyecto y carpeta no son clicables`);

      // Se recuerda al recargar: abierto.
      await p.reload({ waitUntil: 'domcontentloaded' });
      await hasta(() => p.evaluate(() => typeof tests !== 'undefined' && tests.length === 2), 30000);
      await esperar(1200);
      ok(!(await p.evaluate(() => document.getElementById('conclusionsPanel').classList.contains('collapsed'))), `(${etiqueta}) tras recargar sigue abierto`);
      ok(await p.locator('#conclusionsPanelBody .cp-card').count() === 4, `(${etiqueta}) tras recargar siguen las 4 tarjetas`);
      // Cerrar y recargar: cerrado.
      await p.click('#btnToggleConclusions');
      await esperar(500);
      await p.reload({ waitUntil: 'domcontentloaded' });
      await hasta(() => p.evaluate(() => typeof tests !== 'undefined' && tests.length === 2), 30000);
      await esperar(1200);
      ok(await p.evaluate(() => document.getElementById('conclusionsPanel').classList.contains('collapsed')), `(${etiqueta}) cerrado y recargado queda cerrado`);
      ok(Math.round((await caja('#conclusionsPanel')).w) === 40, `(${etiqueta}) recargado cerrado mide 40 px`);

      // Se actualiza al cambiar los datos (enganche a renderTests / renderWorkArea).
      await p.click('#btnToggleConclusions'); await esperar(400);
      await p.evaluate(() => { tests.find(t => t.id === 't2').conclusion = 'Nueva conclusion'; tests.find(t => t.id === 't2').resultado = 'PASA'; renderTests(); });
      await esperar(500);
      ok(await p.locator('#conclusionsPanelBody .cp-card').count() === 5 && (await p.locator('#conclusionsPanelCount').innerText()).trim() === '5', `(${etiqueta}) al redibujar el arbol aparece la quinta conclusion y el contador pasa a 5`);
      await p.close();
    }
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
