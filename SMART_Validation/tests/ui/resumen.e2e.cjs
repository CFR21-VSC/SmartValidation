// Prueba e2e de la pantalla Resumen del proyecto (#proyecto/<id>/resumen): base aislada, datos inventados,
// Firmas simulado; el servidor se detiene siempre al terminar.
const path = require('path');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const P1 = '11111111-1111-4111-8111-111111111111';
const P2 = '22222222-2222-4222-8222-222222222222';
const T0 = Math.floor(Date.now() / 1000) - 86400;

(async () => {
  let s1 = null, s2 = null, browser = null;
  try {
    const malos = A.archivosLimpios(['ui/screens/resumen.js', 'ui/screens/documentos.js', 'ui/documentos-datos.js']);
    ok(malos.length === 0, 'archivos nuevos sin innerHTML, style=, .style., onclick=, alert(, confirm( ni prompt(' + (malos.length ? ': ' + malos : ''));

    // Autenticacion real para ver tambien a los otros roles; el administrador entra con su cookie.
    s1 = await A.arrancar({ auth: true, conFirmas: true });
    console.log('servidor puerto ' + s1.port + ' pid ' + s1.pid);
    ok(true, 'servidor aislado arriba en ' + s1.port);
    const D = (t, code, title, rev, at, by) => ({ p: P1, t, code, title, rev, at, by });
    A.sembrar(s1.dbPath, { pass: A.PASS, projects: [[P1, 'Control de calidad Emara'], [P2, 'Proyecto vacio']],
      users: [{ u: 'adm', d: 'Lucia', role: 'admin' }, { u: 'ana', d: 'Ana', role: 'analyst' }, { u: 'aud', d: 'Marta', role: 'auditor' }],
      docs: [
        D('RA', 'RA-001', 'Análisis de riesgos del sistema', 2, T0 - 5000, 'pedro'),
        D('URS', 'URS-002', 'Requisitos adicionales de reportes', 1, T0 - 4000, 'maria'),
        D('EVRA', 'EVRA-001', 'Evaluación de la planilla de cálculo', 1, T0 - 3000, 'maria'),
        D('HLRA', 'HLRA-001', 'Evaluación de riesgo de alto nivel', 3, T0 - 2000, 'pedro'),
        D('VP', 'VP-001', 'Plan de validación del sistema', 4, T0 - 1000, 'lucia'),
        D('URS', 'URS-001', 'Requisitos de usuario principales', 5, T0 - 500, 'maria'),
        D('FRS', 'FRS-001', 'Requisitos funcionales', 1, T0 - 100, 'maria')
      ],
      exec: [
        { p: P1, id: 'TC-001', status: 'PASA', fin: 1 }, { p: P1, id: 'TC-002', status: 'PASA', fin: 1 },
        { p: P1, id: 'TC-003', status: 'NO PASA' }, { p: P1, id: 'TC-004', status: 'PASA CON OBSERVACIONES' },
        { p: P1, id: 'TC-005', status: '' }
      ] });
    s1.firmas.docs[P1] = [A.sellado('HLRA'), A.enAprobacion('VP'), A.enRevision('RA'), A.enRevision('URS')];

    browser = await A.chromium.launch();
    const cookie = await A.login(s1.base, 'adm');
    const abrir = async (ck, ancho) => {
      const c = await browser.newContext({ viewport: { width: ancho || 1440, height: 900 } });
      await c.addCookies([{ name: 'smart_token', value: ck, url: s1.base }]);
      const pg = await c.newPage();
      pg.errores = []; pg.metodos = [];
      pg.on('pageerror', e => pg.errores.push(String(e)));
      pg.on('request', r => { if (r.method() !== 'GET') pg.metodos.push(r.method() + ' ' + new URL(r.url()).pathname); });
      return pg;
    };
    const p = await abrir(cookie);
    const tarjeta = (t) => p.locator('section.sv-tarjeta', { has: p.locator('h2', { hasText: t }) });

    // carga
    let soltar; const frena = new Promise(r => { soltar = r; });
    await p.route('**/api/projects/' + P1 + '/executions', async (route) => { await frena; await route.continue(); });
    await p.goto(s1.base + '/#proyecto/' + P1 + '/resumen', { waitUntil: 'domcontentloaded' });
    await p.getByText('Cargando el resumen…').waitFor({ timeout: 15000 });
    ok(true, '(carga) se muestra "Cargando el resumen…"');
    soltar();
    await p.locator('section.sv-tarjeta').first().waitFor({ timeout: 15000 });
    await p.unroute('**/api/projects/' + P1 + '/executions');
    ok((await p.locator('h1').innerText()) === 'Resumen' && await p.locator('h1').getAttribute('tabindex') === '-1', '(titulo) h1 "Resumen" con tabindex -1');
    ok(await p.locator('section.sv-tarjeta').count() === 4, '(tarjetas) cuatro tarjetas');
    ok(!(await p.locator('iframe').isVisible().catch(() => false)), '(sin clásica) pantalla propia del marco');

    // Documentos del ciclo
    const doc = (await tarjeta('Documentos del ciclo').innerText()).replace(/\s+/g, ' ');
    ok(doc.includes('5 de 20 tipos del ciclo con documento'), '(documentos) "5 de 20 tipos del ciclo con documento"');
    const cifra = async (card, rotulo) => (await card.locator('.sv-cifra', { hasText: rotulo }).locator('.sv-cifra__valor').innerText()).trim();
    const cd = tarjeta('Documentos del ciclo');
    ok(await cifra(cd, 'Borrador') === '1' && await cifra(cd, 'En revisión') === '1' && await cifra(cd, 'En aprobación') === '1' && await cifra(cd, 'Aprobado') === '1',
      '(documentos) Borrador 1, En revisión 1, En aprobación 1, Aprobado 1 (los anexos no cuentan en el ciclo)');
    ok(await cifra(cd, 'Sin dato de Firmas') === '2', '(documentos) las dos URS aparecen como "Sin dato de Firmas"');
    const tipos = await cd.locator('li.sv-tipo-item').allInnerTexts();
    ok(tipos.length === 20 && tipos[0].startsWith('HLRA') && tipos[2].startsWith('URS') && tipos[19].startsWith('VSR'), '(documentos) lista corta de 20 tipos en orden oficial');
    ok(/HLRA\s+Aprobado/.test(tipos[0]) && /DS\s+Sin crear/.test(tipos[4]) && /URS\s+Sin dato de Firmas/.test(tipos[2]), '(documentos) cada tipo con su estado en texto: ' + tipos.slice(0, 5).map(s => s.replace(/\s+/g, ' ')).join(' | '));
    ok((await cd.getByRole('link', { name: 'Ver documentos' }).getAttribute('href')) === '#proyecto/' + P1 + '/documentos', '(documentos) enlace "Ver documentos"');

    // Ejecucion
    const ce = tarjeta('Ejecución');
    ok(await cifra(ce, 'Pruebas ejecutadas') === '4' && await cifra(ce, 'Finalizadas') === '2', '(ejecución) 4 pruebas ejecutadas (una sin resultado no cuenta), 2 finalizadas');
    const resEj = (await ce.innerText()).replace(/\s+/g, ' ');
    ok(resEj.includes('Pasa: 2') && resEj.includes('No pasa: 1') && resEj.includes('Pasa con observaciones: 1'), '(ejecución) resultados: ' + resEj);
    ok((await ce.getByRole('link', { name: 'Ir a Ejecución' }).getAttribute('href')) === '#proyecto/' + P1 + '/ejecucion', '(ejecución) enlace "Ir a Ejecución"');

    // Firmas
    const cf = tarjeta('Firmas');
    ok(await cifra(cf, 'Esperando firma') === '2' && await cifra(cf, 'Aprobados') === '1', '(firmas) 2 esperando firma (VP y RA), 1 aprobado');

    // Ultima actividad
    const act = await tarjeta('Última actividad').locator('li').allInnerTexts();
    ok(act.length === 5 && act[0].includes('FRS-001') && act[1].includes('URS-001') && act[2].includes('VP-001'), '(actividad) los 5 cambios más recientes, el último primero');
    ok(/\d\d\/\d\d\/\d{4} \d\d:\d\d/.test(act[0]) && act[0].includes('maria') && act[2].includes('lucia'), '(actividad) fecha y quién');
    await p.screenshot({ path: path.join(s1.tmp, 'resumen.png') });
    ok(p.metodos.length === 0, '(solo lectura) no hizo pedidos que modifiquen datos' + (p.metodos.length ? ': ' + p.metodos : ''));

    // navegar por el enlace
    await cd.getByRole('link', { name: 'Ver documentos' }).click();
    await p.waitForFunction(() => document.querySelector('h1') && document.querySelector('h1').innerText === 'Documentos', null, { timeout: 15000 });
    ok(true, '(enlace) "Ver documentos" lleva a Documentos');
    await p.evaluate((i) => { location.hash = '#proyecto/' + i + '/resumen'; }, P1);
    await p.locator('section.sv-tarjeta').first().waitFor({ timeout: 15000 });

    // Ejecucion no disponible: solo esa tarjeta lo dice
    await p.route('**/api/projects/' + P1 + '/executions', (route) => route.fulfill({ status: 500, contentType: 'application/json', body: '{"ok":false,"error":"falla simulada"}' }));
    await p.getByRole('button', { name: 'Actualizar' }).click();
    await p.getByText('No se pudo cargar la ejecución.').waitFor({ timeout: 15000 });
    ok(await tarjeta('Documentos del ciclo').count() === 1 && (await tarjeta('Documentos del ciclo').innerText()).includes('5 de 20'), '(error de ejecución) la tarjeta lo dice y los documentos siguen a la vista');
    await p.unroute('**/api/projects/' + P1 + '/executions');

    // Firmas caido
    s1.firmas.modo = 'caido';
    await A.esperar(1500);
    await p.getByRole('button', { name: 'Actualizar' }).click();
    await p.getByText('Sin conexión con la Suite de Firmas').waitFor({ timeout: 15000 });
    ok(true, '(firmas caído) la tarjeta Firmas dice "Sin conexión con la Suite de Firmas"');
    ok(!(await tarjeta('Documentos del ciclo').innerText()).includes('Aprobado'), '(firmas caído) los documentos no afirman aprobaciones');
    ok((await tarjeta('Documentos del ciclo').innerText()).includes('Sin dato de Firmas'), '(firmas caído) la tarjeta de documentos lo reconoce');
    s1.firmas.modo = 'ok';

    // error general y reintento
    await p.route('**/api/projects/' + P1 + '/documents', (route) => route.fulfill({ status: 500, contentType: 'application/json', body: '{"ok":false,"error":"falla simulada"}' }));
    await p.getByRole('button', { name: 'Actualizar' }).click();
    await p.getByText('No se pudo cargar el resumen.').waitFor({ timeout: 15000 });
    ok(await p.getByRole('button', { name: 'Reintentar' }).count() === 1, '(error) mensaje claro y botón "Reintentar"');
    await p.unroute('**/api/projects/' + P1 + '/documents');
    await A.esperar(1200);
    await p.getByRole('button', { name: 'Reintentar' }).click();
    await p.locator('section.sv-tarjeta').first().waitFor({ timeout: 15000 });
    ok(true, '(error) "Reintentar" recupera el resumen');

    // vacio
    await p.evaluate((i) => { location.hash = '#proyecto/' + i + '/resumen'; }, P2);
    await p.getByText('Este proyecto todavía no tiene documentos ni pruebas ejecutadas').waitFor({ timeout: 15000 });
    ok(await p.locator('section.sv-tarjeta').count() === 0, '(vacío) estado vacío claro');
    ok(p.errores.length === 0, '(admin) sin errores de JavaScript' + (p.errores.length ? ': ' + p.errores.join(' | ') : ''));
    await p.context().close();

    // 1280
    const q = await abrir(cookie, 1280);
    await q.goto(s1.base + '/#proyecto/' + P1 + '/resumen', { waitUntil: 'domcontentloaded' });
    await q.locator('section.sv-tarjeta').first().waitFor({ timeout: 15000 });
    ok(!(await q.evaluate(() => { const m = document.getElementById('sv-contenido'); return m.scrollWidth > m.clientWidth + 1; })), '(1280) la pantalla no desborda en horizontal');
    await q.context().close();

    // roles
    for (const [u, destino] of [['ana', '/ejecucion$'], ['aud', '/reporte$']]) {
      const pg = await abrir(await A.login(s1.base, u));
      await pg.goto(s1.base + '/#proyecto/' + P1 + '/resumen', { waitUntil: 'domcontentloaded' });
      await pg.waitForFunction((r) => new RegExp(r).test(location.hash), destino, { timeout: 15000 });
      ok(await pg.locator('section.sv-tarjeta').count() === 0 && (await pg.locator('#sv-nav').innerText()).indexOf('Resumen') < 0, '(' + u + ') #.../resumen lo devuelve a su sección, sin tarjetas ni enlace en el menú');
      await pg.context().close();
    }
  } catch (e) {
    console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    for (const s of [s1, s2]) if (s) ok(await s.detener(), 'servidor detenido (puerto ' + s.port + ' sin escucha)');
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
process.on('unhandledRejection', (e) => { console.log('FALLA rechazo no manejado: ' + (e && e.stack || e)); process.exit(1); });
