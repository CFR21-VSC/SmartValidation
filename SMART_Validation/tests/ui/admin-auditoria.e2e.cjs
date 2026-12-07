// Prueba e2e de la pantalla Registro de auditoria del servidor (#admin/auditoria) con autenticacion REAL
// (sin ALLOW_NO_AUTH), base aislada en un puerto libre; el servidor se detiene siempre al terminar.
const { spawn, execFileSync } = require('child_process');
const fs = require('fs'), path = require('path'), net = require('net');
const { chromium } = require('../_playwright.cjs');
const { listoOFalla } = require('../_listo.cjs');

const SRV = path.resolve(__dirname, '..', '..');
const PY = require('../_playwright.cjs').pythonExe();
const SCRATCH = require('../_playwright.cjs').tmpBase('ui').split(path.sep).join('/');
const SHOTS = process.env.SV_SHOTS_DIR || SCRATCH + '/shots-auditoria';
const PASS = 'clave-de-prueba-1';
const libre = () => new Promise(r => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

const P1 = '11111111-1111-4111-8111-111111111111';
const SEMILLA = `
import sqlite3, sys, os, hashlib, time, uuid
db, p1 = sys.argv[1], sys.argv[2]
def h(p):
    salt = os.urandom(16)
    return 'pbkdf2_sha256$1000$%s$%s' % (salt.hex(), hashlib.pbkdf2_hmac('sha256', p.encode(), salt, 1000).hex())
c = sqlite3.connect(db, timeout=10)
now = time.time()
c.execute("INSERT INTO projects (id,name,system_name,cliente,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)", (p1, 'Control de calidad Emara', 'SYS-1111', 'Cliente', 'in_progress', now, now))
# 'sup' es el superadministrador (ve todo el registro); 'adm' es un administrador con acceso solo a P1: no ve
# los eventos globales ni los del superadministrador (Task 11)
for u, role, sa in [('sup', 'admin', 1), ('adm', 'admin', 0), ('aud', 'auditor', 0), ('cli', 'client', 0)]:
    c.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (str(uuid.uuid4()), u, u, None, h('${PASS}'), role, 1, sa, 1, 0, None, now, now))
# roles y proyectos privados: el administrador ve solo los proyectos donde tiene acceso explicito
c.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) SELECT id, ?, 'read', ? FROM users WHERE username = 'adm'", (p1, now))
base = now - 30 * 86400
rows = [(p1, 'URS', 'maria', 'doc_update', 'Actualizó URS v%d' % i, '10.0.0.1', base + i * 60) for i in range(120)]
rows += [(None, None, 'pedro', 'admin_user_create', "=CMD()", '10.0.0.2', base + 5000), (None, None, 'pedro', 'accion_rara_xyz', '<b>negrita</b>', None, base + 5001)]
c.executemany("INSERT INTO audit_events (project_id,doc_type,username,action,detail,ip,created_at) VALUES (?,?,?,?,?,?,?)", rows)
c.commit(); c.close()
`;

async function login(base, usuario) {
  const r = await fetch(base + '/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: usuario, password: PASS }) });
  if (!r.ok) throw new Error('login ' + usuario + ' ' + r.status);
  const m = /smart_token=([^;]+)/.exec(r.headers.get('set-cookie') || '');
  if (!m) throw new Error('sin cookie para ' + usuario);
  return m[1];
}

(async () => {
  const port = await libre();
  if ([11294, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const base0 = SCRATCH + '/aud';
  fs.mkdirSync(base0, { recursive: true });
  fs.mkdirSync(SHOTS, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(base0, 'sv_aud_'));
  const dbPath = path.join(tmp, 't.db');
  const env = { ...process.env, DB_PATH: dbPath, DATA_DIR: tmp, DATABASE_URL: '', FIRMAS_BASE_URL: '', BRIDGE_API_KEY: '', RESEND_API_KEY: '',
    AUTH_SECRET_KEY: 'test-secret-' + 'x'.repeat(40), PORT: String(port) };
  delete env.ALLOW_NO_AUTH; delete env.ALLOW_NO_AUTH_LAN;
  const log = fs.openSync(path.join(tmp, 'server.log'), 'w');
  const srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    let arriba = false;
    try { arriba = await listoOFalla(srv, base, port, path.join(tmp, 'server.log')); } catch (e) { console.log('FALLA ' + e.message); fallos++; }
    ok(arriba, 'servidor aislado con autenticacion real arriba en ' + port);
    execFileSync(PY, ['-c', SEMILLA, dbPath, P1]);

    // ---- Codigo nuevo: nada de style=, handlers inline, alert/confirm/prompt, innerHTML ----
    for (const f of ['ui/screens/admin-auditoria.js']) {
      const t = fs.readFileSync(path.join(SRV, f), 'utf8');
      const malo = [/style="/, /\.style\b/, /\son[a-z]+\s*=/i, /\balert\s*\(/, /\bconfirm\s*\(/, /\bprompt\s*\(/, /innerHTML|outerHTML|insertAdjacentHTML/, /localStorage|sessionStorage/, /#[0-9a-fA-F]{3,8}\b/].filter(re => re.test(t));
      ok(malo.length === 0, 'sin style, handlers inline, alert/confirm/prompt, innerHTML, almacenamiento ni colores en ' + f + (malo.length ? ' ' + malo : ''));
    }
    const css = fs.readFileSync(path.join(SRV, 'ui/shell.css'), 'utf8');
    ok(!/#[0-9a-fA-F]{3,8}\b|rgba?\s*\(/.test(css), 'shell.css sin colores literales');

    const cookieAdm = await login(base, 'sup');
    browser = await chromium.launch();
    const abrir = async (cookie) => {
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
      await ctx.addCookies([{ name: 'smart_token', value: cookie, url: base }]);
      const p = await ctx.newPage();
      p.errores = [];
      p.on('pageerror', e => p.errores.push(String(e)));
      p.metodos = [];
      p.on('request', r => { if (r.method() !== 'GET') p.metodos.push(r.method() + ' ' + new URL(r.url()).pathname); });
      return p;
    };

    // ===== administrador =====
    const p = await abrir(cookieAdm);
    // estado de carga: se demora la primera respuesta
    let soltar;
    const frena = new Promise(r => { soltar = r; });
    await p.route('**/admin/audit-events?*', async (route) => { await frena; await route.continue(); });
    await p.goto(base + '/#admin/auditoria', { waitUntil: 'domcontentloaded' });
    await p.getByText('Cargando el registro…').waitFor({ timeout: 15000 });
    ok(true, '(carga) se muestra "Cargando el registro…" mientras espera');
    soltar();
    await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
    ok((await p.locator('h1').innerText()) === 'Registro de auditoría del servidor', '(listar) h1 "Registro de auditoría del servidor"');
    ok((await p.locator('.sv-nota').innerText()).includes('registro central') && (await p.locator('.sv-nota').innerText()).includes('todos los usuarios'), '(listar) aclara que es el registro central de todos los usuarios');
    ok(await p.locator('iframe').isVisible().catch(() => false) === false, '(listar) sin pagina clasica: pantalla propia del marco');
    ok((await p.locator('thead th').allInnerTexts()).map(s => s.trim().toLowerCase()).join('|') === 'fecha y hora|usuario|acción|proyecto|detalle', '(listar) columnas Fecha y hora, Usuario, Acción, Proyecto, Detalle');
    ok(await p.locator('tbody tr').count() === 50, '(listar) 50 filas por pagina');
    const primera = await p.locator('tbody tr').first().innerText();
    ok(/^\d\d\/\d\d\/\d{4} \d\d:\d\d:\d\d/.test(primera), '(listar) fecha y hora legibles (' + primera.split('\n')[0] + ')');
    ok(/Mostrando 1–50 de \d+/.test(await p.locator('.sv-paginacion').innerText()), '(listar) "Mostrando 1–50 de N"');
    await p.screenshot({ path: SHOTS + '/admin-auditoria.png' });

    // filtro por usuario: 120 de maria => 3 paginas (50/50/20)
    await p.getByLabel('Usuario').fill('maria');
    await p.getByRole('button', { name: 'Filtrar' }).click();
    await p.getByText('Mostrando 1–50 de 120').waitFor({ timeout: 10000 });
    const txt = await p.locator('tbody tr').first().innerText();
    ok(txt.includes('Guardó un documento') && txt.includes('Control de calidad Emara') && txt.includes('Actualizó URS v119'), '(filtro) acción en lenguaje legible, nombre del proyecto y detalle; más nueva primero');
    ok(!txt.includes('doc_update'), '(filtro) no se muestra el código interno de la acción conocida');
    // paginacion
    ok(await p.getByRole('button', { name: 'Anterior' }).isDisabled(), '(paginación) "Anterior" deshabilitado en la primera página');
    await p.getByRole('button', { name: 'Siguiente' }).click();
    await p.getByText('Mostrando 51–100 de 120').waitFor({ timeout: 10000 });
    await p.getByRole('button', { name: 'Siguiente' }).click();
    await p.getByText('Mostrando 101–120 de 120').waitFor({ timeout: 10000 });
    ok(await p.locator('tbody tr').count() === 20 && await p.getByRole('button', { name: 'Siguiente' }).isDisabled(), '(paginación) última página: 20 filas y "Siguiente" deshabilitado');
    await p.getByRole('button', { name: 'Anterior' }).click();
    await p.getByText('Mostrando 51–100 de 120').waitFor({ timeout: 10000 });
    ok(true, '(paginación) "Anterior" vuelve');

    // acción + proyecto + fechas
    await p.getByLabel('Usuario').fill('');
    await p.getByLabel('Acción').selectOption('admin_');
    await p.getByRole('button', { name: 'Filtrar' }).click();
    await p.waitForFunction(() => /de 1\b/.test(document.querySelector('.sv-paginacion')?.innerText || ''), null, { timeout: 10000 });
    const adm = await p.locator('tbody tr').first().innerText();
    ok(adm.includes('Creó un usuario') && adm.includes('=CMD()'), '(filtro) por grupo de acciones; el detalle se muestra como texto');
    await p.getByLabel('Acción').selectOption('');
    await p.getByLabel('Usuario').fill('pedro');
    await p.getByRole('button', { name: 'Filtrar' }).click();
    await p.waitForFunction(() => /de 2\b/.test(document.querySelector('.sv-paginacion')?.innerText || ''), null, { timeout: 10000 });
    ok((await p.locator('tbody').innerText()).includes('accion_rara_xyz') && await p.locator('tbody b').count() === 0, '(filtro) acción desconocida se muestra tal cual y el HTML del detalle queda como texto');
    await p.getByLabel('Usuario').fill('');
    await p.getByLabel('Proyecto').selectOption(P1);
    await p.getByRole('button', { name: 'Filtrar' }).click();
    await p.getByText('Mostrando 1–50 de 120').waitFor({ timeout: 10000 });
    ok(true, '(filtro) por proyecto');
    await p.getByLabel('Proyecto').selectOption('');
    await p.getByLabel('Desde').fill('2000-01-01');
    await p.getByLabel('Hasta').fill('2000-01-02');
    await p.getByRole('button', { name: 'Filtrar' }).click();
    await p.getByText('Ningún evento coincide con los filtros').waitFor({ timeout: 10000 });
    ok(true, '(vacío) fechas sin eventos: "Ningún evento coincide con los filtros"');
    await p.getByLabel('Desde').fill('2030-01-02');
    await p.getByLabel('Hasta').fill('2030-01-01');
    await p.getByRole('button', { name: 'Filtrar' }).click();
    ok(await p.locator('.sv-aviso--error').count() === 1 && (await p.locator('.sv-aviso--error').innerText()).includes('Desde'), '(validación) "Desde" posterior a "Hasta" se explica sin llamar al servidor');
    await p.getByRole('button', { name: 'Quitar filtros' }).click();
    await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 10000 });
    ok(await p.locator('tbody tr').count() === 50 && await p.getByLabel('Usuario').inputValue() === '', '(filtro) "Quitar filtros" vuelve al listado completo');

    // CSV: el enlace lleva los mismos filtros y descarga un CSV real
    await p.getByLabel('Usuario').fill('pedro');
    await p.getByRole('button', { name: 'Filtrar' }).click();
    await p.waitForFunction(() => /de 2\b/.test(document.querySelector('.sv-paginacion')?.innerText || ''), null, { timeout: 10000 });
    const enlaceCsv = p.getByRole('link', { name: 'Descargar CSV' });
    ok((await enlaceCsv.getAttribute('href')).includes('/admin/audit-events/export') && (await enlaceCsv.getAttribute('href')).includes('usuario=pedro'), '(CSV) el enlace "Descargar CSV" lleva los filtros activos');
    const [descarga] = await Promise.all([p.waitForEvent('download', { timeout: 15000 }), enlaceCsv.click()]);
    const archivo = path.join(tmp, 'descarga.csv');
    await descarga.saveAs(archivo);
    const csv = fs.readFileSync(archivo, 'utf8').replace(/^\ufeff/, '');
    ok(descarga.suggestedFilename().endsWith('.csv') && csv.split('\r\n')[0] === 'id,fecha_hora_utc,usuario,accion,proyecto,documento,detalle,ip', '(CSV) se descarga un .csv con encabezados');
    ok(csv.includes("'=CMD()") && !/(^|,)=CMD/.test(csv), '(CSV) la celda que empieza con "=" queda neutralizada');
    await p.getByRole('button', { name: 'Quitar filtros' }).click();

    // sin escrituras: la pantalla solo hace GET
    ok(p.metodos.length === 0, '(solo lectura) la pantalla no hizo ningun pedido que modifique datos' + (p.metodos.length ? ': ' + p.metodos : ''));

    // error y reintento
    await p.route('**/admin/audit-events?*', (route) => route.fulfill({ status: 500, contentType: 'application/json', body: '{"ok":false,"error":"falla simulada"}' }));
    await p.getByRole('button', { name: 'Filtrar' }).click();
    await p.locator('.sv-aviso--error').getByText('No se pudo cargar el registro.').waitFor({ timeout: 10000 });
    ok(await p.getByRole('button', { name: 'Reintentar' }).count() === 1, '(error) mensaje claro y botón "Reintentar"');
    await p.unroute('**/admin/audit-events?*');
    await p.getByRole('button', { name: 'Reintentar' }).click();
    await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 10000 });
    ok(true, '(error) "Reintentar" recupera el listado');

    // navegacion al registro local (clasico) y vuelta
    await p.getByRole('link', { name: 'Registro local de este navegador' }).click();
    await p.waitForFunction(() => location.hash === '#admin/auditoria-local');
    await p.waitForFunction(() => document.querySelector('h1')?.innerText === 'Registro local de este navegador', null, { timeout: 15000 });
    await p.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
    ok(await p.locator('iframe').isVisible(), '(local) el registro local abre la vista clasica existente');
    ok(await p.locator('.sv-barra-acciones button').count() >= 1, '(local) conserva su botón de acción clasico');
    await p.locator('.sv-aviso a').click();
    await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
    ok((await p.locator('h1').innerText()) === 'Registro de auditoría del servidor', '(local) el enlace del aviso vuelve al registro del servidor');
    const navAud = p.locator('#sv-nav a[href="#admin/auditoria"]');
    ok(await navAud.getAttribute('aria-current') === 'page' && (await navAud.innerText()).trim() === 'Auditoría', '(menú) "Auditoría" activo');
    ok(p.errores.length === 0, '(admin) sin errores de JavaScript' + (p.errores.length ? ': ' + p.errores.join(' | ') : ''));

    // ===== auditor: el servidor responde 403 y la pantalla lo explica =====
    const cookieAud = await login(base, 'aud');
    const u = await abrir(cookieAud);
    await u.goto(base + '/#admin/auditoria', { waitUntil: 'domcontentloaded' });
    // Roles y proyectos privados (Task 4): el auditor ya no entra a Auditoría; el marco lo devuelve a Proyectos.
    await u.waitForFunction(() => location.hash === '#proyectos', null, { timeout: 15000 });
    ok((await u.locator('h1').innerText()).trim() !== 'Registro de auditoría del servidor' && !(await u.getByRole('link', { name: 'Descargar CSV' }).isVisible()), '(auditor) #admin/auditoria lo devuelve a #proyectos, sin tabla ni descarga');
    ok(u.errores.length === 0, '(auditor) sin errores de JavaScript');
    const rc = await u.evaluate(async () => (await fetch('/admin/audit-events/export')).status);
    ok(rc === 403, '(auditor) el servidor rechaza el CSV con 403 (' + rc + ')');

    // ===== cliente =====
    const lcli = await fetch(base + '/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: 'cli', password: PASS }) });
    ok(lcli.status === 403 && !(lcli.headers.get('set-cookie') || '').includes('smart_token='), '(cliente) el login de una cuenta cliente responde 403 y no entrega cookie (' + lcli.status + ')');
    const sc = await fetch(base + '/admin/audit-events');
    ok(sc.status === 401, '(sin sesión) el servidor responde 401 (' + sc.status + ')');
  } catch (e) {
    console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    try { execFileSync('taskkill', ['/PID', String(srv.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) { try { srv.kill(); } catch (__) {} }
    await esperar(500);
    let sigue = false; try { sigue = (await fetch(base + '/health')).ok; } catch (_) {}
    ok(!sigue, 'servidor detenido (puerto ' + port + ' sin escucha)');
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
