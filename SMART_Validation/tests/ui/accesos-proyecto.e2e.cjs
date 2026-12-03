// Prueba e2e de Accesos del proyecto y de Proyectos segun el rol (login real, base aislada, puerto libre).
// Los datos son inventados. Ninguna decision de permiso se prueba en el navegador: el servidor decide y la interfaz solo oculta.
const fs = require('fs'), path = require('path');
const A = require('./_ayuda-pantallas.cjs');
const { execFileSync } = require('child_process');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;

const PX = '11111111-1111-4111-8111-111111111111';
const PY = '22222222-2222-4222-8222-222222222222';
const SEMILLA = `
import sqlite3, sys, json, os, hashlib, time, uuid
db, spec = sys.argv[1], json.loads(sys.argv[2])
def h(p):
    salt = os.urandom(16)
    return 'pbkdf2_sha256$1000$%s$%s' % (salt.hex(), hashlib.pbkdf2_hmac('sha256', p.encode(), salt, 1000).hex())
c = sqlite3.connect(db, timeout=10)
now = time.time()
for pid, name, code in spec['projects']:
    c.execute("INSERT INTO projects (id,name,system_name,cliente,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)", (pid, name, code, 'Cliente de prueba', 'in_progress', now, now))
for u in spec['users']:
    uid = str(uuid.uuid4())
    c.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (uid, u['u'], u['d'], None, h(spec['pass']), u['role'], 1, 1 if u.get('sa') else 0, 0, 0, None, now, now))
    for pid in u.get('projects', []):
        c.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (uid, pid, 'read', now))
c.commit(); c.close()
`;
const SPEC = {
  pass: A.PASS,
  projects: [[PX, 'Planilla de estabilidad', 'PLA-001'], [PY, 'Planilla secundaria', 'PLA-002']],
  users: [
    { u: 'sup', d: 'Superusuario de prueba', role: 'admin', sa: true },
    { u: 'adm', d: 'Administrador uno', role: 'admin', projects: [PX] },
    { u: 'adm2', d: 'Administrador dos', role: 'admin', projects: [PX] },
    { u: 'ana', d: 'Analista uno', role: 'analyst', projects: [PX] },
    { u: 'ana2', d: 'Analista dos', role: 'analyst' },
    { u: 'aud', d: 'Auditor uno', role: 'auditor', projects: [PX] },
    { u: 'aud2', d: 'Auditor dos', role: 'auditor' },
    { u: 'vacio', d: 'Analista sin proyectos', role: 'analyst' },
    { u: 'audvacio', d: 'Auditor sin proyectos', role: 'auditor' }
  ]
};

// Cookie de sesion valida sin pasar por /auth/login (que tiene tope de intentos por minuto).
const cookieDe = (usuario) => execFileSync(A.PY, ['-c',
  'import sys; sys.path.insert(0, sys.argv[1]); import _permisos_helper as h; print(h.cookie_para(sys.argv[2], sys.argv[3], sys.argv[4])["smart_token"])',
  path.join(A.SRV, 'tests'), SESION.db, 'test-secret-' + 'x'.repeat(40), usuario], { encoding: 'utf8' }).trim();
const SESION = { db: null };

(async () => {
  const s = await A.arrancar({ auth: true });
  SESION.db = s.dbPath;
  let browser;
  try {
    ok(true, 'servidor aislado con autenticacion real arriba en ' + s.port);
    execFileSync(A.PY, ['-c', SEMILLA, s.dbPath, JSON.stringify(SPEC)]);

    // ---- reglas de la interfaz nueva ----
    const malos = A.archivosLimpios(['ui/screens/proyecto-accesos.js', 'ui/screens/proyectos.js']);
    ok(malos.length === 0, 'sin innerHTML, style=, handlers inline, alert/confirm/prompt ni colores literales' + (malos.length ? ': ' + malos.join(' | ') : ''));
    for (const f of ['ui/screens/proyecto-accesos.js', 'ui/screens/proyectos.js']) {
      const t = fs.readFileSync(path.join(A.SRV, f), 'utf8');
      ok(!/localStorage|sessionStorage|indexedDB/.test(t), 'sin almacenamiento del navegador en ' + f);
      ok(!/\bfetch\s*\(/.test(t), 'las llamadas al servidor pasan por api() en ' + f);
    }
    const accTxt = fs.readFileSync(path.join(A.SRV, 'ui/screens/proyecto-accesos.js'), 'utf8');
    ok(/encodeURIComponent/.test(accTxt) && !/['"`]\/api\/projects\/['"`]\s*\+\s*(?!encodeURIComponent)[a-z]/.test(accTxt), 'los ids de las rutas de accesos usan encodeURIComponent');

    browser = await A.chromium.launch();
    let nativos = 0;
    const abrir = async (usuario, ancho) => {
      const cookie = cookieDe(usuario);
      const ctx = await browser.newContext({ viewport: { width: ancho || 1440, height: 900 } });
      await ctx.addCookies([{ name: 'smart_token', value: cookie, url: s.base }]);
      const p = await ctx.newPage();
      p.errores = []; p.pedidos = [];
      p.on('pageerror', e => p.errores.push(String(e)));
      p.on('dialog', d => { nativos++; d.dismiss().catch(() => {}); });
      p.on('request', r => p.pedidos.push(r.method() + ' ' + new URL(r.url()).pathname));
      await p.goto(s.base + '/#proyectos', { waitUntil: 'domcontentloaded' });
      await p.waitForSelector('#sv-nav .sv-nav__usuario', { timeout: 20000 });
      return p;
    };
    const ir = async (p, hash) => {
      await p.evaluate((h) => { location.hash = h; }, hash);
      await p.waitForSelector('h1', { timeout: 15000 });
      await esperar(300);
    };
    const filas = (p) => p.locator('table.sv-tabla tbody tr');
    const porId = (p, id) => p.evaluate(async (i) => (await (await fetch('/api/projects/' + i + '/members')).json()), id);
    const nombres = async (p) => (await filas(p).locator('th, td:first-child').allInnerTexts()).map(t => t.trim());

    // ===================== superadministrador =====================
    const sup = await abrir('sup');
    await sup.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
    ok(await sup.getByRole('button', { name: 'Nuevo proyecto' }).count() >= 1, '(SA) Proyectos ofrece "Nuevo proyecto"');
    ok(await sup.getByRole('button', { name: 'Más acciones de proyectos' }).count() === 0, '(SA) sin "Más acciones de proyectos"');
    const cab = (await sup.locator('table.sv-tabla thead th').allInnerTexts()).map(t => t.trim().toLowerCase());
    ok(!cab.includes('avance'), '(SA) sin columna Avance (el servidor no manda doc_status): ' + cab.join('|'));
    ok(cab.includes('acceso'), '(SA) con columna Acceso');
    ok(await sup.locator('a.sv-enlace-fila').first().getAttribute('href') !== null && (await sup.locator('a.sv-enlace-fila').first().getAttribute('href')).endsWith('/accesos'), '(SA) el enlace de cada fila lleva a .../accesos');
    ok(!sup.pedidos.some(x => /firma-status/.test(x)), '(SA) no se piden estados a Firmas');
    ok(/Sin personas asignadas/.test(await filas(sup).first().innerText()) || /Sin personas asignadas|1 persona|personas/.test(await sup.locator('table.sv-tabla').innerText()), '(SA) la columna Acceso usa el texto nuevo');
    ok(!/Solo administradores/.test(await sup.locator('table.sv-tabla').innerText()), '(SA) ya no dice "Solo administradores"');

    // Nuevo proyecto nativo
    await sup.getByRole('button', { name: 'Nuevo proyecto' }).first().click();
    await sup.waitForSelector('dialog[open]', { timeout: 5000 });
    ok(await sup.locator('dialog[open] input').count() >= 3, '(SA) "Nuevo proyecto" abre un dialogo propio con campos');
    const hashAntes = await sup.evaluate(() => location.hash);
    await sup.locator('dialog[open]').getByRole('button', { name: 'Crear proyecto' }).click();
    await esperar(400);
    ok(await sup.locator('dialog[open] .sv-aviso--error').isVisible() && await sup.evaluate(() => location.hash) === hashAntes, '(SA) sin nombre no se crea: se muestra el error en el dialogo');
    ok(!sup.pedidos.includes('POST /api/projects'), '(SA) sin nombre no se envia ningun pedido');
    await sup.locator('dialog[open] input').first().fill('Planilla nueva de prueba');
    const campos = sup.locator('dialog[open] input');
    await campos.nth(1).fill('Cliente de prueba');
    await campos.nth(2).fill('PLA-009');
    await sup.locator('dialog[open]').getByRole('button', { name: 'Crear proyecto' }).click();
    await sup.waitForFunction(() => /^#proyecto\/[^/]+\/accesos$/.test(location.hash), null, { timeout: 15000 });
    ok(true, '(SA) crear el proyecto lleva a #proyecto/<id>/accesos');
    await sup.waitForSelector('.sv-vacio', { timeout: 15000 });
    const idNuevo = (await sup.evaluate(() => location.hash)).split('/')[1];
    ok((await sup.locator('h1').innerText()).trim() === 'Accesos', '(SA) titulo Accesos');
    ok(/Este proyecto lo ven solo las personas de esta lista\. Cada una trabaja según su rol\./.test(await sup.locator('#sv-vista').innerText()), '(SA) texto fijo de privacidad');
    ok(/Todavía nadie tiene acceso a este proyecto\./.test(await sup.locator('.sv-vacio').innerText()), '(SA) lista vacia: "Todavía nadie tiene acceso a este proyecto."');
    ok(await sup.evaluate(() => document.activeElement && document.activeElement.tagName === 'H1'), '(SA) el foco queda en el titulo al entrar');

    // Sumar persona
    const btnSumar = sup.getByRole('button', { name: 'Sumar persona' });
    await btnSumar.click();
    await sup.waitForSelector('dialog[open] select', { timeout: 5000 });
    const opciones = (await sup.locator('dialog[open] select option').allInnerTexts()).map(t => t.trim());
    ok(opciones.some(o => /Analista dos/.test(o)) && opciones.some(o => /Auditor dos/.test(o)) && opciones.some(o => /Administrador dos/.test(o)) && !opciones.some(o => /Superusuario/.test(o)), '(SA) el selector ofrece lo que devuelve el servidor (administradores, analistas y auditores; nunca el superadministrador): ' + opciones.join(' | '));
    await sup.keyboard.press('Escape');
    await sup.waitForSelector('dialog[open]', { state: 'detached', timeout: 3000 });
    ok(await sup.evaluate(() => document.activeElement && document.activeElement.textContent.trim() === 'Sumar persona'), '(SA) al cerrar el dialogo el foco vuelve a "Sumar persona"');
    await btnSumar.click();
    await sup.waitForSelector('dialog[open] select');
    await sup.locator('dialog[open] select').selectOption({ label: opciones.find(o => /Analista dos/.test(o)) });
    await sup.locator('dialog[open]').getByRole('button', { name: 'Sumar' }).click();
    await sup.waitForSelector('table.sv-tabla tbody tr', { timeout: 10000 });
    ok(await filas(sup).count() === 1 && /Analista dos/.test(await filas(sup).first().innerText()) && /Analista/.test(await filas(sup).first().innerText()), '(SA) tras sumar al analista la tabla lo muestra con su rol');
    ok(/^\d{2}\/\d{2}\/\d{4} \d{2}:\d{2}$/.test((await filas(sup).first().locator('td').nth(2).innerText()).trim()), '(SA) columna Desde con fecha dd/mm/aaaa hh:mm');
    await sup.getByRole('button', { name: 'Sumar persona' }).click();
    await sup.waitForSelector('dialog[open] select');
    await sup.locator('dialog[open] select').selectOption({ label: (await sup.locator('dialog[open] select option').allInnerTexts()).map(t => t.trim()).find(o => /Auditor dos/.test(o)) });
    await sup.locator('dialog[open]').getByRole('button', { name: 'Sumar' }).click();
    await sup.waitForFunction(() => document.querySelectorAll('table.sv-tabla tbody tr').length === 2, null, { timeout: 10000 });
    ok(true, '(SA) se suma tambien al auditor');
    const miembros = await porId(sup, idNuevo);
    ok(miembros.ok && miembros.members.length === 2 && miembros.members.every(m => m.username !== 'sup' && m.display_name !== 'Superusuario de prueba'), '(SA) el servidor confirma 2 miembros y el superadministrador no figura');

    // Error del servidor en el dialogo (se simula una respuesta 404 con su mensaje)
    await sup.route('**/members', async (r) => { if (r.request().method() === 'POST') await r.fulfill({ status: 404, contentType: 'application/json', body: '{"ok":false,"error":"Usuario no encontrado"}' }); else await r.continue(); });
    await sup.getByRole('button', { name: 'Sumar persona' }).click();
    await sup.waitForSelector('dialog[open] select');
    if (await sup.locator('dialog[open] select option').count()) {
      await sup.locator('dialog[open]').getByRole('button', { name: 'Sumar' }).click();
      await sup.waitForSelector('dialog[open] .sv-aviso--error', { timeout: 5000 });
      ok(/Usuario no encontrado/.test(await sup.locator('dialog[open] .sv-aviso--error').innerText()), '(SA) un 404 del servidor se muestra con su mensaje en .sv-aviso--error');
    } else ok(false, '(SA) quedaban candidatos para probar el error');
    await sup.keyboard.press('Escape');
    await sup.unroute('**/members');

    // Quitar acceso
    const filaAna = filas(sup).filter({ hasText: 'Analista dos' });
    await filaAna.getByRole('button', { name: /Quitar acceso/ }).click();
    await sup.waitForSelector('dialog[open]', { timeout: 5000 });
    ok(/Analista dos/.test(await sup.locator('dialog[open]').innerText()), '(SA) el dialogo de confirmacion nombra a la persona');
    await sup.locator('dialog[open]').getByRole('button', { name: 'Cancelar' }).click();
    await sup.waitForSelector('dialog[open]', { state: 'detached', timeout: 3000 });
    ok(await filas(sup).count() === 2, '(SA) cancelar no quita a nadie');
    await filaAna.getByRole('button', { name: /Quitar acceso/ }).click();
    await sup.waitForSelector('dialog[open]');
    await sup.locator('dialog[open]').getByRole('button', { name: 'Quitar acceso' }).click();
    await sup.waitForFunction(() => document.querySelectorAll('table.sv-tabla tbody tr').length === 1, null, { timeout: 10000 });
    ok(!/Analista dos/.test(await sup.locator('table.sv-tabla').innerText()), '(SA) tras confirmar, la persona desaparece de la lista');
    ok((await porId(sup, idNuevo)).members.length === 1, '(SA) el servidor confirma que quedo 1 miembro');
    ok(await sup.evaluate(() => document.activeElement && document.activeElement.isConnected && document.activeElement !== document.body), '(SA) tras quitar, el foco no se pierde');
    ok(nativos === 0, '(SA) ningun dialogo nativo (alert/confirm/prompt)');
    ok(sup.errores.length === 0, '(SA) sin errores de JavaScript' + (sup.errores.length ? ': ' + sup.errores.join(' | ') : ''));

    // Datos de usuarios nunca en el almacenamiento del navegador
    const guardado = await sup.evaluate(() => JSON.stringify([Object.entries(localStorage), Object.entries(sessionStorage)]));
    ok(!/Auditor dos|Analista dos|Superusuario/.test(guardado), '(SA) sin datos de usuarios en localStorage ni sessionStorage');
    await sup.context().close();

    // ===================== administrador miembro =====================
    const adm = await abrir('adm');
    await adm.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
    ok(await filas(adm).count() === 1 && /Planilla de estabilidad/.test(await filas(adm).first().innerText()), '(ADM) ve solo su proyecto (el otro no figura)');
    ok(!/Planilla secundaria/.test(await adm.locator('table.sv-tabla').innerText()), '(ADM) el proyecto ajeno no aparece');
    ok(await adm.getByRole('button', { name: 'Nuevo proyecto' }).count() >= 1 && await adm.getByRole('button', { name: 'Más acciones de proyectos' }).count() === 1, '(ADM) ve "Nuevo proyecto" y "Más acciones de proyectos"');
    const cabA = (await adm.locator('table.sv-tabla thead th').allInnerTexts()).map(t => t.trim().toLowerCase());
    ok(cabA.includes('avance') && cabA.includes('acceso'), '(ADM) columnas Avance y Acceso: ' + cabA.join('|'));
    ok(/3 personas|4 personas|personas/.test(await filas(adm).first().innerText()), '(ADM) Acceso cuenta personas');
    ok(adm.pedidos.some(x => /firma-status/.test(x)), '(ADM) con doc_status del servidor, se piden estados a Firmas');
    ok((await adm.locator('a.sv-enlace-fila').first().getAttribute('href')).endsWith('/ejecucion'), '(ADM) el enlace de cada fila lleva a .../ejecucion');
    await adm.getByRole('button', { name: 'Nuevo proyecto' }).first().click();
    await adm.waitForFunction(() => location.hash === '#proyectos/gestionar', null, { timeout: 8000 });
    ok(await adm.locator('dialog[open]').count() === 0, '(ADM) "Nuevo proyecto" abre el asistente clasico, no el dialogo nativo');
    await ir(adm, '#proyecto/' + PX + '/accesos');
    await adm.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
    ok(await filas(adm).count() === 4, '(ADM) Accesos lista a las 4 personas del proyecto: ' + (await filas(adm).locator('td:first-child .sv-fuerte').allInnerTexts()).join(' | '));
    ok(!/Superusuario/.test(await adm.locator('#sv-vista').innerText()), '(ADM) el superadministrador no figura');
    ok(await adm.getByRole('button', { name: 'Sumar persona' }).count() === 1, '(ADM) puede "Sumar persona"');
    ok(await filas(adm).filter({ hasText: 'Administrador dos' }).getByRole('button', { name: /Quitar acceso/ }).count() === 0, '(ADM) la fila de otro administrador no ofrece "Quitar acceso"');
    ok(await filas(adm).filter({ hasText: 'Administrador uno' }).getByRole('button', { name: /Quitar acceso/ }).count() === 0, '(ADM) su propia fila tampoco');
    ok(await filas(adm).filter({ hasText: 'Analista uno' }).getByRole('button', { name: /Quitar acceso/ }).count() === 1 && await filas(adm).filter({ hasText: 'Auditor uno' }).getByRole('button', { name: /Quitar acceso/ }).count() === 1, '(ADM) analista y auditor si ofrecen "Quitar acceso"');
    ok(!/pedíselo a quien administra/.test(await adm.locator('#sv-vista').innerText()), '(ADM) con candidatos disponibles no se muestra el texto de solo lectura');
    await adm.getByRole('button', { name: 'Sumar persona' }).click();
    await adm.waitForSelector('dialog[open] select');
    await adm.locator('dialog[open] select').selectOption({ label: (await adm.locator('dialog[open] select option').allInnerTexts()).map(t => t.trim()).find(o => /Auditor dos/.test(o)) });
    await adm.locator('dialog[open]').getByRole('button', { name: 'Sumar' }).click();
    await adm.waitForFunction(() => document.querySelectorAll('table.sv-tabla tbody tr').length === 5, null, { timeout: 10000 });
    ok(true, '(ADM) suma a un auditor');
    await filas(adm).filter({ hasText: 'Auditor dos' }).getByRole('button', { name: /Quitar acceso/ }).click();
    await adm.waitForSelector('dialog[open]');
    await adm.locator('dialog[open]').getByRole('button', { name: 'Quitar acceso' }).click();
    await adm.waitForFunction(() => document.querySelectorAll('table.sv-tabla tbody tr').length === 4, null, { timeout: 10000 });
    ok(true, '(ADM) quita a un auditor');
    // Si el servidor rechaza, se muestra su mensaje
    await adm.route(/\/members\/[^/]+$/, async (r) => { if (r.request().method() === 'DELETE') await r.fulfill({ status: 403, contentType: 'application/json', body: '{"ok":false,"error":"No tenés permiso para esta acción."}' }); else await r.continue(); });
    await filas(adm).filter({ hasText: 'Auditor uno' }).getByRole('button', { name: /Quitar acceso/ }).click();
    await adm.waitForSelector('dialog[open]');
    await adm.locator('dialog[open]').getByRole('button', { name: 'Quitar acceso' }).click();
    await adm.waitForSelector('dialog[open] .sv-aviso--error', { timeout: 5000 });
    ok(/No tenés permiso/.test(await adm.locator('dialog[open] .sv-aviso--error').innerText()) && await filas(adm).count() === 4, '(ADM) un 403 del servidor se muestra y la lista no cambia');
    await adm.keyboard.press('Escape');
    await adm.unroute(/\/members\/[^/]+$/);
    // Si los candidatos no se pueden pedir: solo lectura con el texto del plan
    await ir(adm, '#proyectos');
    await adm.route('**/members/candidatos', (r) => r.fulfill({ status: 403, contentType: 'application/json', body: '{"ok":false,"error":"sin_permiso"}' }));
    await ir(adm, '#proyecto/' + PX + '/accesos');
    await adm.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
    ok(/Para sumar o quitar personas, pedíselo a quien administra el sistema\./.test(await adm.locator('#sv-vista').innerText()), '(ADM) sin lista de candidatos: texto de solo lectura');
    ok(await adm.getByRole('button', { name: 'Sumar persona' }).count() === 0 && await adm.getByRole('button', { name: /Quitar acceso/ }).count() === 0, '(ADM) sin lista de candidatos: sin botones de gestion');
    await adm.unroute('**/members/candidatos');
    // Error al cargar la lista: Reintentar
    await adm.route('**/members', (r) => r.request().method() === 'GET' ? r.fulfill({ status: 500, contentType: 'application/json', body: '{"ok":false,"error":"falla simulada"}' }) : r.continue());
    await ir(adm, '#proyecto/' + PX + '/resumen');
    await ir(adm, '#proyecto/' + PX + '/accesos');
    await adm.getByRole('button', { name: 'Reintentar' }).waitFor({ timeout: 10000 });
    ok(await adm.locator('.sv-aviso--error').isVisible(), '(ADM) error al cargar la lista: aviso con "Reintentar"');
    await adm.unroute('**/members');
    await adm.getByRole('button', { name: 'Reintentar' }).click();
    await adm.waitForSelector('table.sv-tabla tbody tr', { timeout: 10000 });
    ok(true, '(ADM) tras Reintentar vuelve la lista');
    ok(nativos === 0, '(ADM) ningun dialogo nativo');
    ok(adm.errores.length === 0, '(ADM) sin errores de JavaScript' + (adm.errores.length ? ': ' + adm.errores.join(' | ') : ''));
    await adm.context().close();

    // ===================== analista =====================
    const ana = await abrir('ana');
    await ana.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
    ok(await ana.getByRole('button', { name: 'Nuevo proyecto' }).count() === 0 && await ana.getByRole('button', { name: 'Más acciones de proyectos' }).count() === 0, '(analista) sin "Nuevo proyecto" ni "Más acciones"');
    const cabN = (await ana.locator('table.sv-tabla thead th').allInnerTexts()).map(t => t.trim().toLowerCase());
    ok(!cabN.includes('avance') && !cabN.includes('acceso'), '(analista) sin columnas Avance ni Acceso: ' + cabN.join('|'));
    ok((await ana.locator('a.sv-enlace-fila').first().getAttribute('href')).endsWith('/ejecucion'), '(analista) la fila lleva a .../ejecucion');
    ok(!ana.pedidos.some(x => /firma-status/.test(x)), '(analista) no se piden estados a Firmas');
    ok(await filas(ana).count() === 1, '(analista) ve solo su proyecto');
    await ana.context().close();

    // ===================== auditor =====================
    const aud = await abrir('aud');
    await aud.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
    ok(await aud.getByRole('button', { name: 'Nuevo proyecto' }).count() === 0, '(auditor) sin "Nuevo proyecto"');
    ok((await aud.locator('a.sv-enlace-fila').first().getAttribute('href')).endsWith('/reporte'), '(auditor) la fila lleva a .../reporte');
    await aud.context().close();

    // ===================== sin proyectos =====================
    for (const u of ['vacio', 'audvacio']) {
      const v = await abrir(u);
      await v.waitForSelector('.sv-vacio', { timeout: 15000 });
      ok(/Todavía no tenés acceso a ningún proyecto\.\s+Pedile acceso a quien administra el sistema\./.test(await v.locator('.sv-vacio').innerText()) && await v.getByRole('button', { name: 'Nuevo proyecto' }).count() === 0, '(' + u + ') estado vacio con el pedido de acceso y sin "Nuevo proyecto"');
      await v.context().close();
    }
    ok(nativos === 0, 'ningun dialogo nativo en toda la prueba');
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
