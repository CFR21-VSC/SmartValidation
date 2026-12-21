// Prueba e2e de la pantalla «Procesos del sistema» (#proyecto/<id>/mapa con el interruptor de procesos encendido).
// Login real, base aislada, proveedor SIMULADO. Datos inventados. El servidor se detiene siempre al terminar.
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const P1 = '11111111-1111-4111-8111-111111111111';
const XSS = 'Control <img src=x onerror=window.__xss=1>';

(async () => {
  let s = null, browser = null;
  try {
    const malos = A.archivosLimpios(['ui/mapa-procesos-logica.js', 'ui/screens/mapa-procesos.js']);
    ok(malos.length === 0, 'archivos nuevos limpios' + (malos.length ? ': ' + malos : ''));
    s = await A.arrancar({ auth: true, env: { AGENTES_HABILITADOS: '1', MAPEADOR_HABILITADO: '1', MAPEADOR_PROCESOS_HABILITADO: '1', ANTHROPIC_API_KEY: '' } });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: [[P1, 'Planilla de estabilidad', 'LAB-014']],
      users: [{ u: 'adm', d: 'Administrador', role: 'admin', projects: [P1] }], docs: [], exec: [] });
    browser = await A.chromium.launch();
    const c = await browser.newContext({ viewport: { width: 1400, height: 900 } });
    await c.addCookies([{ name: 'smart_token', value: await A.login(s.base, 'adm'), url: s.base }]);
    const p = await c.newPage();
    p.errores = [];
    p.on('pageerror', (e) => p.errores.push(String(e)));
    await p.goto(s.base + '/#proyecto/' + P1 + '/mapa', { waitUntil: 'domcontentloaded' });
    await p.locator('.sv-procs').waitFor({ timeout: 20000 });
    ok((await p.locator('h1').textContent()).includes('Procesos del sistema'), 'con procesos encendido la seccion es «Procesos del sistema»');
    await p.fill('.sv-procs__agregar input', XSS);
    await p.click('.sv-procs__agregar button[type=submit]');
    await p.locator('tr[data-proceso="PR1"]').waitFor({ timeout: 20000 });
    ok((await p.locator('tr[data-proceso]').count()) === 1, 'el primer proceso agregado es PR1');
    ok((await p.locator('tr[data-proceso="PR1"] img').count()) === 0 && (await p.evaluate(() => window.__xss)) === undefined, 'el nombre con HTML se ve como texto');
    await p.fill('.sv-procs__agregar input', 'Recepcion de muestras');
    await p.click('.sv-procs__agregar button[type=submit]');
    await p.locator('tr[data-proceso="PR2"]').waitFor({ timeout: 20000 });
    await p.click('tr[data-proceso="PR2"] button[aria-label="Subir PR2"]');
    await esperarOrden(p, ['PR2', 'PR1']);
    ok(true, 'subir un proceso cambia el orden');
    await p.click('tr[data-proceso="PR2"] button[aria-label="Archivar PR2"]');
    await p.click('dialog button:has-text("Archivar")');
    await p.locator('.sv-procs__lateral li[data-proceso="PR2"]').waitFor({ timeout: 20000 });
    ok((await p.locator('tr[data-proceso="PR2"]').count()) === 0, 'archivar saca el proceso de la lista de trabajo');
    await p.click('button[aria-label="Restaurar PR2"]');
    await p.locator('tr[data-proceso="PR2"]').waitFor({ timeout: 20000 });
    ok(true, 'restaurar lo devuelve a la lista');
    await p.click('tr[data-proceso="PR1"] a:has-text("Mapear")');
    await p.locator('.sv-mapa-chat').waitFor({ timeout: 20000 });
    ok(/mapa\/PR1$/.test(await p.evaluate(() => location.hash)), 'Mapear abre #proyecto/<id>/mapa/PR1');
    ok(p.errores.length === 0, 'sin errores de consola' + (p.errores.length ? ': ' + p.errores : ''));
  } catch (e) {
    ok(false, 'excepcion: ' + e.message);
  } finally {
    if (browser) await browser.close();
    if (s) await s.detener();
  }
  console.log(fallos ? fallos + ' FALLOS' : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();

async function esperarOrden(p, codigos) {
  await p.waitForFunction((cs) => JSON.stringify([...document.querySelectorAll('tr[data-proceso]')].map((t) => t.dataset.proceso)) === JSON.stringify(cs), codigos, { timeout: 20000 });
}
