// Prueba e2e de la pantalla "Auditoria del proyecto" (#proyecto/<id>/auditoria): registro del SERVIDOR filtrado por proyecto.
// Autenticacion REAL, base descartable en carpeta temporal (DB_PATH), puerto 12730 (o el siguiente libre), solo 127.0.0.1.
const { spawn, execFileSync } = require('child_process');
const fs = require('fs'), path = require('path'), net = require('net');
const { chromium } = require('../_playwright.cjs');
const { listoOFalla } = require('../_listo.cjs');

const SRV = path.resolve(__dirname, '..', '..');
const PY = require('../_playwright.cjs').pythonExe();
const SCRATCH = require('../_playwright.cjs').tmpBase('ui').split(path.sep).join('/');
const SHOTS = process.env.SV_SHOTS_DIR || SCRATCH + '/shots-proyecto-auditoria';
const PASS = 'clave-de-prueba-1';
const prueba = (p) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

const P1 = '11111111-1111-4111-8111-111111111111';
const P2 = '22222222-2222-4222-8222-222222222222';
const P3 = '33333333-3333-4333-8333-333333333333';
const SEMILLA = `
import sqlite3, sys, os, hashlib, time, uuid
db, p1, p2, p3 = sys.argv[1:5]
def h(p):
    salt = os.urandom(16)
    return 'pbkdf2_sha256$1000$%s$%s' % (salt.hex(), hashlib.pbkdf2_hmac('sha256', p.encode(), salt, 1000).hex())
c = sqlite3.connect(db, timeout=10)
now = time.time()
for pid, nombre in [(p1, 'Planilla de estabilidad'), (p2, 'Sistema ajeno'), (p3, 'Proyecto sin movimientos')]:
    c.execute("INSERT INTO projects (id,name,system_name,cliente,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)", (pid, nombre, 'SYS', 'Cliente', 'in_progress', now, now))
for u, role, sa in [('sup', 'admin', 1), ('adm', 'admin', 0), ('adm2', 'admin', 0), ('ana', 'analyst', 0), ('aud', 'auditor', 0)]:
    c.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (str(uuid.uuid4()), u, u, None, h('${PASS}'), role, 1, sa, 1, 0, None, now, now))
for u, ps in [('adm', [p1, p3]), ('adm2', [p2]), ('ana', [p1]), ('aud', [p1])]:
    for p in ps:
        c.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) SELECT id, ?, 'read', ? FROM users WHERE username = ?", (p, now, u))
base = now - 20 * 86400
rows = [(p1, 'URS', 'adm', 'doc_update', "Modificó documento 'URS-001' (tipo URS) (origen: api, rev %d, estado: draft, hash_previo: abc123)" % i, '10.0.0.1', base + i * 60) for i in range(120)]
rows += [
  (p1, None, 'adm', 'entity_finalized', 'tests t1: finalizada', None, base + 9000),
  (p1, None, 'adm', 'snapshot_delta', 'Sincronizó cambios: tests 3, groups 1', None, base + 9001),
  (p1, None, 'adm', 'accion_rara_xyz', '{"campo": "valor", "n": 3}', None, base + 9002),
  (p1, None, 'adm', 'project_branding_set', 'exportSessionJSON() JSON <b>negrita</b>', None, base + 9003),
  (p1, None, 'sup', 'project_branding_set', 'EVENTO-DEL-SUPERADMIN', None, base + 9004),
  (p1, 'AEX', 'ana', 'aex_generado', 'AEX AEX-001 (PIQ): 4 evidencias, 2 pruebas, PDF 1000 bytes, SHA-256 ' + 'a'*64, None, base + 9005),
  (p2, 'URS', 'adm2', 'doc_update', 'EVENTO-DE-OTRO-PROYECTO', None, base + 9006),
  (None, None, 'adm', 'login', 'Inicio de sesión', None, base + 9007),
]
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
  let port = 12730;
  while (!(await prueba(port))) port++;
  if ([11294, 11295, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const base0 = SCRATCH + '/paud';
  fs.mkdirSync(base0, { recursive: true });
  fs.mkdirSync(SHOTS, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(base0, 'sv_paud_'));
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
    execFileSync(PY, ['-c', SEMILLA, dbPath, P1, P2, P3]);

    // ---- revision estatica: nada de style, handlers inline, dialogos nativos, innerHTML, almacenamiento ni colores ----
    for (const f of ['ui/screens/proyecto-auditoria.js', 'ui/auditoria-comun.js']) {
      const t = fs.readFileSync(path.join(SRV, f), 'utf8');
      const malo = [/style="/, /\.style\b/, /\son[a-z]+\s*=/i, /\balert\s*\(/, /\bconfirm\s*\(/, /\bprompt\s*\(/, /innerHTML|outerHTML|insertAdjacentHTML/, /localStorage|sessionStorage/, /#[0-9a-fA-F]{3,8}\b/].filter(re => re.test(t));
      ok(malo.length === 0, 'sin style, handlers inline, dialogos nativos, innerHTML, almacenamiento ni colores en ' + f + (malo.length ? ' ' + malo : ''));
    }
    ok(/encodeURIComponent\(ctx\.proyectoId\)/.test(fs.readFileSync(path.join(SRV, 'ui/screens/proyecto-auditoria.js'), 'utf8')), 'el id de proyecto va con encodeURIComponent');

    browser = await chromium.launch();
    const abrir = async (usuario) => {
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
      await ctx.addCookies([{ name: 'smart_token', value: await login(base, usuario), url: base }]);
      const p = await ctx.newPage();
      p.errores = []; p.metodos = []; p.dialogos = 0;
      p.on('pageerror', e => p.errores.push(String(e)));
      p.on('dialog', d => { p.dialogos++; d.dismiss(); });
      p.on('request', r => { if (r.method() !== 'GET') p.metodos.push(r.method() + ' ' + new URL(r.url()).pathname); });
      return p;
    };
    const hash = (id) => base + '/#proyecto/' + id + '/auditoria';

    // ===== administrador miembro =====
    const p = await abrir('adm');
    let soltar; const frena = new Promise(r => { soltar = r; });
    await p.route('**/admin/audit-events?*', async (route) => { await frena; await route.continue(); });
    await p.goto(hash(P1), { waitUntil: 'domcontentloaded' });
    await p.getByText('Cargando la auditoría…').waitFor({ timeout: 15000 });
    ok(true, '(carga) "Cargando la auditoría…" mientras espera');
    soltar();
    await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
    await p.unroute('**/admin/audit-events?*');
    ok(await p.locator('h1').count() === 1 && (await p.locator('h1').innerText()) === 'Auditoría del proyecto', '(titulo) un solo h1 "Auditoría del proyecto"');
    ok(!(await p.locator('body').innerText()).includes('Audit trail') && !(await p.locator('iframe').isVisible().catch(() => false)), '(titulo) sin cabecera vieja "Audit trail" ni pagina clasica');
    ok((await p.locator('thead th').allInnerTexts()).map(s => s.trim().toLowerCase()).join('|') === 'fecha y hora|acción|persona|sobre qué|detalle', '(tabla) columnas en castellano');
    ok(await p.locator('tbody tr').count() === 50, '(tabla) 50 filas la primera vez');
    const pie = await p.locator('.sv-paginacion').innerText();
    ok(/Mostrando 50 de 125/.test(pie), '(pie) totales: ' + pie.replace(/\n/g, ' '));
    const lineas = await p.locator('tbody tr').first().locator('td').first().evaluate(e => { const r = document.createRange(); r.selectNodeContents(e); return r.getClientRects().length; });
    ok(lineas === 1, '(fecha) fecha y hora en una sola linea (' + lineas + ')');
    const cuerpo = await p.locator('body').innerText();
    ok(!cuerpo.includes('EVENTO-DE-OTRO-PROYECTO') && !cuerpo.includes('EVENTO-DEL-SUPERADMIN') && !cuerpo.includes('Inicio de sesión'), '(aislamiento) ni eventos de otro proyecto, ni del superadministrador, ni globales');
    await p.screenshot({ path: SHOTS + '/auditoria-proyecto.png' });

    // Cargar mas
    await p.getByRole('button', { name: 'Cargar más' }).click();
    await p.waitForFunction(() => document.querySelectorAll('tbody tr').length === 100, null, { timeout: 10000 });
    await p.getByRole('button', { name: 'Cargar más' }).click();
    await p.waitForFunction(() => document.querySelectorAll('tbody tr').length === 125, null, { timeout: 10000 });
    ok(await p.getByRole('button', { name: 'Cargar más' }).isHidden(), '(cargar mas) se agregan de a 50 y al terminar el boton desaparece');
    const txt = await p.locator('tbody').innerText();
    ok(txt.includes('Guardó un documento') && txt.includes('Finalizó un elemento') && txt.includes('Generó el anexo de evidencias (AEX)'), '(acciones) en castellano llano');
    ok(!/doc_update|entity_finalized|aex_generado|snapshot_delta/.test(txt), '(acciones) sin claves tecnicas de acciones conocidas');
    ok(txt.includes('accion_rara_xyz'), '(acciones) clave desconocida visible tal cual');
    ok(txt.includes('La prueba t1 quedó finalizado') || txt.includes('La prueba t1 quedó finalizada') || /prueba t1/.test(txt), '(detalle) finalizacion como frase');
    ok(txt.includes('Cambios en 3 pruebas, 1 carpetas') || /3 pruebas/.test(txt), '(detalle) sincronizacion como frase');
    ok(!/\{"campo"|exportSessionJSON|hash_previo|origen:/.test(txt) && /campo: valor; n: 3/.test(txt), '(detalle) JSON como "clave: valor" y sin datos tecnicos de documentos');
    ok(await p.locator('tbody b').count() === 0 && txt.includes('<b>negrita</b>'), '(seguridad) el HTML del detalle queda como texto');

    // filtros
    await p.getByLabel('Persona').fill('ana');
    await p.getByRole('button', { name: 'Filtrar' }).click();
    await p.waitForFunction(() => document.querySelectorAll('tbody tr').length === 1, null, { timeout: 10000 });
    ok((await p.locator('tbody').innerText()).includes('Anexo de evidencias'), '(filtro) por persona');
    await p.getByLabel('Persona').fill('');
    await p.getByLabel('Acción').selectOption('entity_');
    await p.getByRole('button', { name: 'Filtrar' }).click();
    await p.waitForFunction(() => document.querySelectorAll('tbody tr').length === 1, null, { timeout: 10000 });
    ok((await p.locator('tbody').innerText()).includes('Finalizó'), '(filtro) por accion');
    await p.getByLabel('Acción').selectOption('');
    await p.getByLabel('Texto').fill('negrita');
    await p.getByRole('button', { name: 'Filtrar' }).click();
    await p.waitForFunction(() => document.querySelectorAll('tbody tr').length === 1, null, { timeout: 10000 });
    ok(true, '(filtro) por texto');
    await p.getByLabel('Texto').fill('');
    await p.getByLabel('Desde').fill('2000-01-01');
    await p.getByLabel('Hasta').fill('2000-01-02');
    await p.getByRole('button', { name: 'Filtrar' }).click();
    await p.getByText('Ningún evento coincide con los filtros').waitFor({ timeout: 10000 });
    ok(true, '(filtro) por fechas sin eventos: mensaje de filtros');
    await p.getByLabel('Desde').fill('2030-01-02'); await p.getByLabel('Hasta').fill('2030-01-01');
    await p.getByRole('button', { name: 'Filtrar' }).click();
    ok((await p.locator('.sv-aviso--error').innerText()).includes('Desde'), '(validacion) Desde posterior a Hasta');
    await p.getByRole('button', { name: 'Quitar filtros' }).click();
    await p.waitForFunction(() => document.querySelectorAll('tbody tr').length === 50, null, { timeout: 10000 });
    ok(true, '(filtro) "Quitar filtros" vuelve al listado');

    // exportacion con el filtro de proyecto
    await p.getByLabel('Persona').fill('adm');
    await p.getByRole('button', { name: 'Filtrar' }).click();
    await p.waitForFunction(() => /de 12\d/.test(document.querySelector('.sv-paginacion')?.innerText || ''), null, { timeout: 10000 });
    const enlace = p.getByRole('link', { name: 'Exportar' });
    const href = await enlace.getAttribute('href');
    ok(href.includes('/admin/audit-events/export') && href.includes('project_id=' + P1) && href.includes('usuario=adm'), '(exportar) el enlace lleva el proyecto y los filtros');
    const [descarga] = await Promise.all([p.waitForEvent('download', { timeout: 15000 }), enlace.click()]);
    const archivo = path.join(tmp, 'd.csv'); await descarga.saveAs(archivo);
    const csv = fs.readFileSync(archivo, 'utf8');
    ok(csv.includes(P1) && !csv.includes(P2) && !csv.includes('EVENTO-DE-OTRO-PROYECTO') && !csv.includes('EVENTO-DEL-SUPERADMIN'), '(exportar) el CSV trae solo eventos de este proyecto');
    ok(p.metodos.length === 0 && p.dialogos === 0, '(solo lectura) sin pedidos que modifiquen ni dialogos nativos');

    // error y reintento
    await p.route('**/admin/audit-events?*', (route) => route.fulfill({ status: 500, contentType: 'application/json', body: '{"ok":false,"error":"falla simulada"}' }));
    await p.getByRole('button', { name: 'Quitar filtros' }).click();
    await p.locator('.sv-aviso--error').getByText('No se pudo cargar la auditoría.').waitFor({ timeout: 10000 });
    ok(await p.getByRole('button', { name: 'Reintentar' }).count() === 1, '(error) mensaje y "Reintentar"');
    await p.unroute('**/admin/audit-events?*');
    await p.getByRole('button', { name: 'Reintentar' }).click();
    await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 10000 });
    ok(true, '(error) "Reintentar" recupera');
    const almacen = await p.evaluate(() => JSON.stringify(Object.assign({}, localStorage)) + JSON.stringify(Object.assign({}, sessionStorage)));
    ok(!/EVENTO|doc_update|adm/.test(almacen.replace(/smart[^"]*"[^"]*"/gi, '')) || !almacen.includes('doc_update'), '(seguridad) ningun evento en localStorage/sessionStorage');

    // vacio
    await p.goto(hash(P3), { waitUntil: 'domcontentloaded' });
    await p.getByText('Todavía no hay eventos registrados en este proyecto').waitFor({ timeout: 15000 });
    ok(true, '(vacio) "Todavía no hay eventos registrados en este proyecto"');
    // otro proyecto del que no es miembro
    await p.goto(hash(P2), { waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => location.hash === '#proyectos', null, { timeout: 15000 });
    ok(true, '(aislamiento) proyecto ajeno: el marco lo devuelve a Proyectos');
    ok(p.errores.length === 0, '(admin) sin errores de JavaScript' + (p.errores.length ? ': ' + p.errores : ''));

    // el menu lateral ofrece la seccion y la pantalla es la nueva
    await p.goto(hash(P1), { waitUntil: 'domcontentloaded' });
    await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
    ok(await p.locator('#sv-nav a[href$="/auditoria"][aria-current="page"]').count() === 1, '(menu) "Auditoría del proyecto" activa');

    // ===== foco en el titulo al entrar desde otra seccion =====
    await p.goto(base + '/#proyecto/' + P1 + '/reporte', { waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => document.querySelector('h1')?.innerText === 'Reporte de ejecuciones', null, { timeout: 15000 });
    await p.evaluate(() => { location.hash = location.hash.replace('/reporte', '/auditoria'); });
    await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
    ok(await p.evaluate(() => document.activeElement === document.querySelector('h1')), '(foco) al entrar, el foco queda en el titulo');

    // ===== otro administrador: ve solo lo suyo =====
    const q = await abrir('adm2');
    await q.goto(hash(P2), { waitUntil: 'domcontentloaded' });
    await q.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
    ok(await q.locator('tbody tr').count() === 1 && (await q.locator('tbody').innerText()).includes('EVENTO-DE-OTRO-PROYECTO'), '(adm2) ve los eventos de su proyecto');

    // ===== superadministrador: la seccion no se le ofrece dentro del proyecto; el servidor igual le responde todo =====
    const s = await abrir('sup');
    await s.goto(hash(P1), { waitUntil: 'domcontentloaded' });
    await s.waitForFunction(() => /#proyecto\/[^/]+\/accesos|#proyectos/.test(location.hash), null, { timeout: 15000 });
    ok(!(await s.locator('table.sv-tabla').count()) || !(await s.locator('h1').innerText()).includes('Auditoría del proyecto'), '(superadmin) la seccion no se le ofrece dentro del proyecto (redirige a ' + (await s.evaluate(() => location.hash)) + ')');
    const rs = await s.evaluate(async (id) => (await (await fetch('/admin/audit-events?project_id=' + id)).json()).total, P1);
    ok(rs === 126, '(superadmin) el servidor le devuelve todos los eventos del proyecto (' + rs + ')');

    // ===== analista y auditor: sin la seccion; el servidor rechaza =====
    for (const [u, rol] of [['ana', 'analista'], ['aud', 'auditor']]) {
      const x = await abrir(u);
      await x.goto(hash(P1), { waitUntil: 'domcontentloaded' });
      await x.waitForFunction(() => !/\/auditoria$/.test(location.hash), null, { timeout: 15000 });
      ok(!(await x.locator('table.sv-tabla thead').innerText().catch(() => '')).includes('Persona'), '(' + rol + ') no ve la auditoria; hash ' + (await x.evaluate(() => location.hash)));
      const c = await x.evaluate(async () => (await fetch('/admin/audit-events')).status);
      ok(c === 403, '(' + rol + ') el servidor responde 403 (' + c + ')');
    }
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
