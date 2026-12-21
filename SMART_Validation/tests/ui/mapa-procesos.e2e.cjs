// Prueba e2e de la pantalla «Procesos del sistema» (#proyecto/<id>/mapa con el interruptor de procesos encendido).
// Login real, base aislada, proveedor SIMULADO. Datos inventados. El servidor se detiene siempre al terminar.
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const P1 = '11111111-1111-4111-8111-111111111111';
const XSS = 'Control <img src=x onerror=window.__xss=1>';

(async () => {
  let s = null, browser = null, p = null;
  try {
    const malos = A.archivosLimpios(['ui/mapa-procesos-logica.js', 'ui/screens/mapa-procesos.js']);
    ok(malos.length === 0, 'archivos nuevos limpios' + (malos.length ? ': ' + malos : ''));
    s = await A.arrancar({ auth: true, env: { AGENTES_HABILITADOS: '1', MAPEADOR_HABILITADO: '1', MAPEADOR_PROCESOS_HABILITADO: '1', ANTHROPIC_API_KEY: '' } });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: [[P1, 'Planilla de estabilidad', 'LAB-014']],
      users: [{ u: 'adm', d: 'Administrador', role: 'admin', projects: [P1] }, { u: 'ana', d: 'Analista', role: 'analyst', projects: [P1] }], docs: [], exec: [] });
    browser = await A.chromium.launch();
    const c = await browser.newContext({ viewport: { width: 1400, height: 900 } });
    await c.addCookies([{ name: 'smart_token', value: await A.login(s.base, 'adm'), url: s.base }]);
    p = await c.newPage();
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
    // 4 areas y 40 procesos (alta por la API, en una sola solicitud): grupos, busqueda y acciones masivas
    const post = (cuerpo) => p.evaluate(async ([pid, c]) => {
      const r = await fetch('/api/projects/' + pid + '/mapeador/procesos/editar', { method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin', body: JSON.stringify(c) });
      return r.json();
    }, [P1, cuerpo]);
    let v = await p.evaluate(async (pid) => (await fetch('/api/projects/' + pid + '/mapeador/procesos', { credentials: 'same-origin' })).json(), P1);
    let r = await post({ version: v.version, operaciones: ['Calidad', 'Planta', 'Logistica', 'Soporte'].map((nombre) => ({ op: 'area_agregar', nombre })) });
    ok(r.ok === true, 'se crean 4 areas');
    r = await post({ version: r.version, operaciones: Array.from({ length: 38 }, (_, i) => ({ op: 'agregar', nombre: 'Proceso de prueba ' + (i + 1) })) });
    ok(r.ok === true && r.procesos.length === 40, 'hay 40 procesos');
    r = await post({ version: r.version, operaciones: r.procesos.slice(0, 10).map((x, i) => ({ op: 'proceso_area', codigo: x.codigo, area: 'AR' + (1 + (i % 4)) })) });
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.locator('details.sv-procs__grupo').first().waitFor({ timeout: 20000 });
    ok((await p.locator('details.sv-procs__grupo').count()) === 5, 'cuatro areas con procesos y el grupo sin area');
    await p.fill('.sv-procs__filtro input[type=search]', 'prueba 12');
    ok((await p.locator('tr[data-proceso]').count()) === 1, 'la busqueda filtra por nombre en memoria');
    await p.fill('.sv-procs__filtro input[type=search]', '');
    await p.locator('tr[data-proceso="PR3"] input[type=checkbox]').check();
    await p.locator('tr[data-proceso="PR4"] input[type=checkbox]').check();
    ok((await p.locator('.sv-procs__masiva').isVisible()) && (await p.locator('.sv-procs__masiva strong').first().textContent()).startsWith('2 procesos'), 'la barra masiva cuenta los elegidos');
    await p.click('.sv-procs__masiva button:has-text("Fuera de alcance")');
    await p.locator('.sv-procs__lateral li[data-proceso="PR3"]').waitFor({ timeout: 20000 });
    ok((await p.locator('.sv-procs__lateral li[data-proceso="PR4"]').count()) === 1, 'dos procesos pasan a fuera de alcance en un solo pedido');
    await p.click('button[aria-label="Volver a activar PR3"]');
    await p.locator('tr[data-proceso="PR3"]').waitFor({ timeout: 20000 });
    ok(true, 'volver a activar lo devuelve a la lista');
    await p.click('tr[data-proceso="PR1"] a:has-text("Mapear")');
    await p.locator('.sv-mapa-chat').waitFor({ timeout: 20000 });
    ok(/mapa\/PR1$/.test(await p.evaluate(() => location.hash)), 'Mapear abre #proyecto/<id>/mapa/PR1');
    await p.locator('.sv-procs__barra:not([hidden]) select').waitFor({ timeout: 20000 });
    ok((await p.locator('.sv-procs__barra').textContent()).includes('PR1'), 'el mapa de un proceso muestra la barra con su codigo');
    await p.selectOption('.sv-procs__barra select', 'PR2');
    await p.waitForFunction(() => /mapa\/PR2$/.test(location.hash), null, { timeout: 20000 });
    ok(true, 'el selector cambia de proceso');
    await p.locator('.sv-mapa button:has-text("Revisiones")').first().click();
    await p.locator('text=pueden tener saltos').waitFor({ timeout: 20000 }).catch(() => {});
    ok((await p.locator('text=pueden tener saltos').count()) === 1, 'la pestana de revisiones avisa que los numeros se comparten');
    await p.click('.sv-procs__barra a:has-text("Procesos")');
    await p.locator('.sv-procs').waitFor({ timeout: 20000 });
    ok(true, 'la barra vuelve a la lista');
    // proceso archivado: el mapa se ve pero no se edita
    const leer = () => p.evaluate(async (pid) => (await fetch('/api/projects/' + pid + '/mapeador/procesos', { credentials: 'same-origin' })).json(), P1);
    v = await leer();
    r = await post({ version: v.version, operaciones: [{ op: 'archivar', codigo: 'PR5' }] });
    ok(r.ok === true, 'se archiva PR5');
    await p.goto(s.base + '/#proyecto/' + P1 + '/mapa/PR5', { waitUntil: 'domcontentloaded' });
    await p.locator('.sv-mapa-chat').waitFor({ timeout: 20000 });
    ok((await p.locator('.sv-mapa-chat textarea').isDisabled()) && (await p.locator('.sv-procs__barra').textContent()).includes('archivado'), 'un proceso archivado se ve en solo lectura con su aviso');
    // dos pestañas: la segunda tiene la lista vieja y recibe el aviso de conflicto con la lista vigente
    await p.goto(s.base + '/#proyecto/' + P1 + '/mapa', { waitUntil: 'domcontentloaded' });
    await p.locator('.sv-procs__agregar input').first().waitFor({ timeout: 20000 });
    const p2 = await c.newPage();
    await p2.goto(s.base + '/#proyecto/' + P1 + '/mapa', { waitUntil: 'domcontentloaded' });
    await p2.locator('.sv-procs__agregar input').first().waitFor({ timeout: 20000 });
    v = await leer();
    await post({ version: v.version, operaciones: [{ op: 'agregar', nombre: 'Alta desde otra pestana' }] });
    await p2.fill('.sv-procs__agregar input', 'Alta en la pestana vieja');
    await p2.click('.sv-procs__agregar button[type=submit]');
    await p2.locator('.sv-aviso:has-text("cambió desde que la abriste")').waitFor({ timeout: 20000 });
    ok((await p2.locator('tr:has-text("Alta desde otra pestana")').count()) === 1 && (await p2.locator('tr:has-text("Alta en la pestana vieja")').count()) === 0, 'conflicto de lista: se muestra la lista vigente y no se guarda lo viejo');
    await p2.close();
    // tope de procesos activos
    v = await leer();
    const activos = v.procesos.filter((x) => x.estado === 'activo').length;
    r = await post({ version: v.version, operaciones: Array.from({ length: 60 - activos }, (_, i) => ({ op: 'agregar', nombre: 'Relleno ' + (i + 1) })) });
    ok(r.ok === true, 'la lista llega a 60 procesos activos');
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.locator('.sv-procs__agregar input').first().waitFor({ timeout: 20000 });
    await p.fill('.sv-procs__agregar input', 'Uno de mas');
    await p.click('.sv-procs__agregar button[type=submit]');
    await p.locator('.sv-aviso--error:has-text("máximo de procesos")').waitFor({ timeout: 20000 });
    ok(true, 'pasado el tope aparece el mensaje del maximo');
    // analista: ve la lista sin controles de edicion
    const ca = await browser.newContext({ viewport: { width: 1400, height: 900 } });
    await ca.addCookies([{ name: 'smart_token', value: await A.login(s.base, 'ana'), url: s.base }]);
    const pa = await ca.newPage();
    await pa.goto(s.base + '/#proyecto/' + P1 + '/mapa', { waitUntil: 'domcontentloaded' });
    await pa.locator('.sv-procs tr[data-proceso]').first().waitFor({ timeout: 20000 });
    ok((await pa.locator('.sv-procs__agregar, .sv-procs button:has-text("Archivar"), .sv-procs input[type=checkbox]').count()) === 0, 'el analista ve la lista sin controles de edicion');
    await ca.close();
    ok(p.errores.length === 0, 'sin errores de consola' + (p.errores.length ? ': ' + p.errores : ''));
  } catch (e) {
    ok(false, 'excepcion: ' + e.message);
    if (p) { try { console.log('HASH', await p.evaluate(() => location.hash)); console.log('TEXTO', (await p.locator('main').innerText()).slice(0, 600)); console.log('ERRORES', p.errores); } catch (_) {} }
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
