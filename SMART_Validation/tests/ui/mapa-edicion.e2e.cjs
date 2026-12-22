// e2e de la edicion manual del mapa (E1b): conectar, desconectar, unir, mover y editar un mapa cerrado (se reabre solo).
// Login real, base aislada, proveedor SIMULADO que nunca se consume. Datos inventados. El servidor se detiene siempre al terminar.
const A = require('./_ayuda-pantallas.cjs');
const { crear } = require('./_mapa-api.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const P1 = '11111111-1111-4111-8111-111111111111';
const XSS = 'Revisar <img src=x onerror=window.__xss=1>';

(async () => {
  let s = null, browser = null;
  try {
    const malos = A.archivosLimpios(['ui/mapa-tramo-logica.js', 'ui/screens/mapa-proceso.js']);
    ok(malos.length === 0, 'archivos limpios' + (malos.length ? ': ' + malos : ''));
    s = await A.arrancar({ auth: true, env: { AGENTES_HABILITADOS: '1', MAPEADOR_HABILITADO: '1', MAPEADOR_PROCESOS_HABILITADO: '0', ANTHROPIC_API_KEY: '' } });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: [[P1, 'Planilla de estabilidad', 'LAB-014']],
      users: [{ u: 'adm', d: 'Administrador', role: 'admin', projects: [P1] }], docs: [], exec: [] });
    browser = await A.chromium.launch();
    const c = await browser.newContext({ viewport: { width: 1400, height: 900 } });
    await c.addCookies([{ name: 'smart_token', value: await A.login(s.base, 'adm'), url: s.base }]);
    const p = await c.newPage();
    p.errores = [];
    p.on('pageerror', (e) => p.errores.push(String(e)));
    p.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) p.errores.push(m.text()); });
    await p.goto(s.base + '/', { waitUntil: 'domcontentloaded' });
    const api = crear(p, P1, '');
    await api.lineal(5, { cerrar: true, textos: [null, XSS] });
    await p.goto(s.base + '/#proyecto/' + P1 + '/mapa', { waitUntil: 'domcontentloaded' });
    await p.locator('svg.sv-mapa-svg [data-paso="P3"]').waitFor({ timeout: 20000 });
    ok((await p.locator('button:has-text("Reabrir el mapa")').count()) === 1, 'el mapa abre cerrado');
    ok(await p.evaluate(() => window.__xss === undefined), 'el texto con marcado no se ejecuta');
    await p.click('svg.sv-mapa-svg [data-paso="P2"]');
    ok((await p.locator('.sv-mapa-detalle').textContent()).includes('<img src=x onerror=window.__xss=1>'), 'el marcado se ve literal en el detalle');
    await p.click('svg.sv-mapa-svg [data-paso="P3"]');
    ok((await p.locator('.sv-mapa-detalle button:has-text("Conectar con")').isEnabled()) && (await p.locator('button:has-text("Mover (va después")').count()) === 1,
      'con la edicion avanzada un mapa cerrado ofrece los botones de edicion');
    // mover: el primer cambio en un mapa cerrado avisa que se reabre
    await p.click('.sv-mapa-detalle button:has-text("Mover (va después")');
    await p.locator('dialog:has-text("Si editás, el mapa se reabre")').waitFor({ timeout: 10000 });
    await p.click('dialog button:has-text("Editar y reabrir")');
    await p.locator('dialog:has-text("Mover el paso P3")').waitFor({ timeout: 10000 });
    await p.selectOption('dialog select', 'P1');
    await p.click('dialog button:has-text("Mover")');
    await p.locator('.sv-aviso:has-text("Se reabrió el mapa")').waitFor({ timeout: 20000 });
    let e = await api.estado();
    ok(e.mapa.estado === 'abierto' && e.mapa.pasos.map((x) => x.id).join() === 'P1,P3,P2,P4,P5', 'el paso se movio y el mapa quedo abierto: ' + e.mapa.pasos.map((x) => x.id).join());
    ok(e.mapa.pasos.filter((x) => x.estado === 'borrador').map((x) => x.id).sort().join() === 'P1,P2,P3,P4' && e.mapa.pasos.find((x) => x.id === 'P5').estado === 'confirmado',
      'los pasos tocados vuelven a borrador y el resto sigue confirmado');
    // conectar y desconectar
    await p.click('svg.sv-mapa-svg [data-paso="P3"]');
    await p.click('.sv-mapa-detalle button:has-text("Conectar con")');
    await p.selectOption('dialog select', 'P5');
    await p.click('dialog button:has-text("Conectar")');
    await p.waitForFunction(() => document.querySelectorAll('dialog').length === 0, null, { timeout: 20000 });
    e = await api.estado();
    ok(e.mapa.conexiones.some((x) => x.desde === 'P3' && x.hasta === 'P5'), 'conectar P3 con P5');
    await p.click('svg.sv-mapa-svg [data-paso="P3"]');
    await p.click('.sv-mapa-detalle button:has-text("Desconectar de")');
    await p.selectOption('dialog select', 'P5');
    await p.click('dialog button:has-text("Desconectar")');
    await p.waitForFunction(() => document.querySelectorAll('dialog').length === 0, null, { timeout: 20000 });
    e = await api.estado();
    ok(!e.mapa.conexiones.some((x) => x.desde === 'P3' && x.hasta === 'P5'), 'desconectar P3 de P5');
    // unir: exige confirmacion explicita
    await p.click('svg.sv-mapa-svg [data-paso="P4"]');
    await p.click('.sv-mapa-detalle button:has-text("Unir con")');
    await p.selectOption('dialog select', 'P5');
    await p.click('dialog button:has-text("Unir")');
    ok((await p.locator('dialog .sv-aviso--error').textContent()).includes('Confirmá que entendés'), 'unir sin tildar la confirmacion no se envia');
    await p.check('dialog input[type=checkbox]');
    await p.click('dialog button:has-text("Unir")');
    await p.waitForFunction(() => document.querySelectorAll('dialog').length === 0, null, { timeout: 20000 });
    e = await api.estado();
    ok(e.mapa.pasos.length === 4 && !e.mapa.pasos.some((x) => x.id === 'P5'), 'unir deja un solo paso y el otro desaparece');
    ok(p.errores.length === 0, 'sin errores de consola' + (p.errores.length ? ': ' + p.errores.join(' | ') : ''));
  } catch (err) {
    ok(false, 'excepcion: ' + err.message);
  } finally {
    if (browser) await browser.close().catch(() => {});
    if (s) ok(await s.detener(), 'el servidor de prueba se detuvo');
  }
  console.log(fallos ? fallos + ' FALLOS' : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
