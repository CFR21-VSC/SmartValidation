// Prueba e2e de la navegacion del marco por rol (login real, base aislada, puerto libre).
// Mira solo la navegacion: el servidor todavia puede dejar pasar pedidos que esta tarea no cierra.
const { spawn, execFileSync } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const { chromium } = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
const { listoOFalla } = require(path.resolve(SRV, 'tests', '_listo.cjs'));
const PY = process.env.SV_PYTHON || 'python';
const PASS = 'clave-de-prueba-1';
const prueba = (p) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
// Puerto libre del rango reservado para pruebas de este plan (12700-12749); SV_PUERTO_BASE lo desplaza si hace falta.
const libre = async () => { const d = Number(process.env.SV_PUERTO_BASE) || 12700; for (let p = d; p < d + 50; p++) if (await prueba(p)) return p; throw new Error('sin puerto libre'); };
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

const SEMILLA = `
import sqlite3, sys, json, os, hashlib, time, uuid
db, spec = sys.argv[1], json.loads(sys.argv[2])
def h(p):
    salt = os.urandom(16)
    return 'pbkdf2_sha256$1000$%s$%s' % (salt.hex(), hashlib.pbkdf2_hmac('sha256', p.encode(), salt, 1000).hex())
c = sqlite3.connect(db, timeout=10)
now = time.time()
for pid, name in spec['projects']:
    c.execute("INSERT INTO projects (id,name,system_name,cliente,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)", (pid, name, 'SYS-' + pid[:4], 'Cliente', 'in_progress', now, now))
ids = {}
for u in spec['users']:
    uid = str(uuid.uuid4()); ids[u['u']] = uid
    c.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (uid, u['u'], u['d'], None, h(spec['pass']), u['role'], 1, 1 if u.get('sa') else 0, 0, 0, None, now, now))
    for pid, _ in spec['projects']:
        c.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (uid, pid, 'write', now))
c.commit(); c.close()
`;
const P1 = '11111111-1111-4111-8111-111111111111';
const SPEC = {
  pass: PASS,
  projects: [[P1, 'Control de calidad Emara']],
  users: [
    { u: 'sup', d: 'Federico Bonanno', role: 'admin', sa: true },
    { u: 'adm', d: 'Lucia Fernandez', role: 'admin' },
    { u: 'ana', d: 'Ana Analista', role: 'analyst' },
    { u: 'aud', d: 'Marta Ruiz', role: 'auditor' }
  ]
};

async function login(base, usuario) {
  const r = await fetch(base + '/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: usuario, password: PASS }) });
  if (!r.ok) throw new Error('login ' + usuario + ' ' + r.status + ' ' + await r.text());
  const m = /smart_token=([^;]+)/.exec(r.headers.get('set-cookie') || '');
  if (!m) throw new Error('sin cookie para ' + usuario);
  return m[1];
}

(async () => {
  const port = await libre();
  if ([11294, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const tmp = fs.mkdtempSync(path.join(process.env.SV_TMP_BASE || os.tmpdir(), 'sv_roles_'));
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
    execFileSync(PY, ['-c', SEMILLA, dbPath, JSON.stringify(SPEC)]);

    // ---- Archivos nuevos: reglas de la interfaz nueva ----
    for (const f of ['ui/permisos.js', 'ui/screens/proyecto-accesos.js', 'ui/screens/reporte-ejecuciones.js']) {
      const t = fs.readFileSync(path.join(SRV, f), 'utf8');
      const malo = [/style=/, /\bon[a-z]+\s*=/i, /\balert\s*\(/, /\bconfirm\s*\(/, /\bprompt\s*\(/, /innerHTML/].filter(re => re.test(t));
      ok(malo.length === 0, 'sin innerHTML, style=, handlers inline ni alert/confirm/prompt en ' + f + (malo.length ? ' ' + malo : ''));
    }

    browser = await chromium.launch();
    const abrir = async (usuario) => {
      const cookie = await login(base, usuario);
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      await ctx.addCookies([{ name: 'smart_token', value: cookie, url: base }]);
      const p = await ctx.newPage();
      p.errores = [];
      p.on('pageerror', e => p.errores.push(String(e)));
      return p;
    };
    const enlaces = async (p) => (await p.locator('#sv-nav a.sv-nav__item').allInnerTexts()).map(s => s.trim());
    const ir = async (p, hash, esperadoFinal) => {
      await p.evaluate((h) => { location.hash = h; }, hash);
      if (esperadoFinal) await p.waitForFunction((f) => location.hash.endsWith(f), esperadoFinal, { timeout: 15000 });
      await p.waitForSelector('h1', { timeout: 15000 });
      await esperar(300);
    };
    const abrirApp = async (p) => {
      await p.goto(base + '/', { waitUntil: 'domcontentloaded' });
      await p.waitForSelector('#sv-nav .sv-nav__usuario', { timeout: 20000 });
    };
    const rol = async (p) => (await p.locator('.sv-nav__rol').innerText()).trim();

    // ===== analista =====
    const ana = await abrir('ana');
    await abrirApp(ana);
    let nav = await enlaces(ana);
    ok(nav.includes('Proyectos') && !nav.includes('Planillas') && !nav.includes('Usuarios y accesos') && !nav.includes('Auditoría') && !nav.includes('Configuración'), '(analista) sin Planillas ni Administracion: ' + nav.join(' | '));
    ok(await rol(ana) === 'Analista', '(analista) el pie dice Analista');
    await ir(ana, '#proyecto/' + P1 + '/documentos', '/ficha');
    nav = await enlaces(ana);
    ok(nav.includes('Ficha del sistema') && nav.includes('Ejecución') && nav.includes('Reporte de ejecuciones') && !nav.includes('Documentos') && !nav.includes('Resumen') && !nav.includes('Firmas') && !nav.includes('Accesos'), '(analista) en un proyecto solo Ficha, Ejecucion y Reporte: ' + nav.join(' | '));
    ok((await ana.evaluate(() => location.hash)).endsWith('/ficha'), '(analista) #.../documentos termina en .../ficha');
    await ir(ana, '#admin/usuarios', '#proyectos');
    ok(await ana.evaluate(() => location.hash) === '#proyectos', '(analista) #admin/usuarios vuelve a #proyectos');
    await ir(ana, '#planillas', '#proyectos');
    ok(await ana.evaluate(() => location.hash) === '#proyectos', '(analista) #planillas vuelve a #proyectos');
    await ir(ana, '#proyecto/' + P1 + '/reporte');
    ok((await ana.locator('h1').innerText()).trim() === 'Reporte de ejecuciones', '(analista) Reporte de ejecuciones abre la pantalla provisoria');
    ok(ana.errores.length === 0, '(analista) sin errores de JavaScript' + (ana.errores.length ? ': ' + ana.errores.join(' | ') : ''));

    // ===== auditor =====
    const aud = await abrir('aud');
    await abrirApp(aud);
    nav = await enlaces(aud);
    ok(!nav.includes('Planillas') && !nav.includes('Usuarios y accesos'), '(auditor) sin Planillas ni Administracion');
    await ir(aud, '#proyecto/' + P1 + '/ejecucion', '/reporte');
    nav = await enlaces(aud);
    ok(nav.includes('Reporte de ejecuciones') && !nav.includes('Ejecución') && !nav.includes('Documentos'), '(auditor) en un proyecto solo Reporte de ejecuciones: ' + nav.join(' | '));
    ok((await aud.evaluate(() => location.hash)).endsWith('/reporte'), '(auditor) #.../ejecucion termina en .../reporte');
    ok(await rol(aud) === 'Auditor', '(auditor) el pie dice Auditor');
    ok(aud.errores.length === 0, '(auditor) sin errores de JavaScript');

    // ===== superadministrador =====
    const sup = await abrir('sup');
    await abrirApp(sup);
    nav = await enlaces(sup);
    ok(nav.includes('Usuarios y accesos') && nav.includes('Auditoría') && nav.includes('Configuración') && !nav.includes('Planillas'), '(superadmin) ve Usuarios y accesos, sin Planillas: ' + nav.join(' | '));
    ok(await rol(sup) === 'Superadministrador', '(superadmin) el pie dice Superadministrador');
    await ir(sup, '#proyecto/' + P1 + '/ejecucion', '/accesos');
    nav = await enlaces(sup);
    ok(nav.includes('Accesos') && !nav.includes('Ejecución') && !nav.includes('Documentos') && !nav.includes('Reporte de ejecuciones'), '(superadmin) en un proyecto solo Accesos: ' + nav.join(' | '));
    ok(sup.errores.length === 0, '(superadmin) sin errores de JavaScript');

    // ===== administrador =====
    const adm = await abrir('adm');
    await abrirApp(adm);
    nav = await enlaces(adm);
    ok(nav.includes('Planillas') && nav.includes('Auditoría') && nav.includes('Configuración') && !nav.includes('Usuarios y accesos'), '(admin) ve Planillas, sin Usuarios y accesos: ' + nav.join(' | '));
    await ir(adm, '#admin/usuarios', '#proyectos');
    ok(await adm.evaluate(() => location.hash) === '#proyectos', '(admin) #admin/usuarios termina en #proyectos');
    await ir(adm, '#proyecto/' + P1 + '/ejecucion');
    nav = await enlaces(adm);
    ok(['Ficha del sistema', 'Resumen', 'Documentos', 'Ejecución', 'Reporte de ejecuciones', 'Trazabilidad', 'Libro de validación', 'Accesos', 'Auditoría del proyecto'].every(t => nav.includes(t)) && !nav.includes('Firmas'), '(admin) en un proyecto ve las 9 secciones: ' + nav.join(' | '));
    await ir(adm, '#proyecto/' + P1 + '/accesos');
    // la pantalla anterior ya tenia un h1: se espera a que cambie en vez de leerlo a los 300 ms
    const h1Accesos = await adm.waitForFunction(() => { const h = document.querySelector('h1'); return !!h && h.innerText.trim() === 'Accesos'; }, null, { timeout: 15000 }).then(() => true, () => false);
    ok(h1Accesos, '(admin) Accesos abre la pantalla propia');
    ok(await rol(adm) === 'Administrador', '(admin) el pie dice Administrador');
    ok(adm.errores.length === 0, '(admin) sin errores de JavaScript');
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
