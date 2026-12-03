// Prueba e2e del minimo por rol en la pagina clasica (/index.html): login real, base aislada, puerto libre.
// Mira solo lo que se muestra u oculta: el rechazo real lo decide el servidor (Tasks 9 y 10).
const { spawn, execFileSync } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const { chromium } = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
const PY = process.env.SV_PYTHON || 'python';
const PASS = 'clave-de-prueba-1';
const prueba = (p) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
// Rango de puertos de prueba reservado: 12800-12849.
const libre = async () => { const d = Number(process.env.SV_PUERTO_BASE) || 12800; for (let p = d; p < d + 50; p++) if (await prueba(p)) return p; throw new Error('sin puerto libre'); };
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

// Mismos ids que OCULTAS_PARA_ANALISTA de ui/permisos.js y de js/auth-ui.js.
const OCULTAS = ['btnNuevoProtocolo', 'btnNuevaCarpeta', 'btnNuevaPrueba', 'btnCargarSesion',
  'btnActualizarInforme', 'btnFinalizarProyecto', 'btnReabrirProyecto'];
const DOCUMENTALES = ['btnCargarPaquete', 'btnImportarJSON', 'btnRestaurarBackup'];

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
for u in spec['users']:
    uid = str(uuid.uuid4())
    c.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (uid, u['u'], u['d'], None, h(spec['pass']), u['role'], 1, 1 if u.get('sa') else 0, 0, 0, None, now, now))
    if not u.get('sa'):
        for pid, _ in spec['projects']:
            c.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (uid, pid, 'read', now))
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
  const tmp = fs.mkdtempSync(path.join(process.env.SV_TMP_BASE || os.tmpdir(), 'sv_clasica_'));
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
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/health')).ok) { arriba = true; break; } } catch (_) {} await esperar(300); }
    ok(arriba, 'servidor aislado con autenticacion real arriba en ' + port);
    execFileSync(PY, ['-c', SEMILLA, dbPath, JSON.stringify(SPEC)]);

    browser = await chromium.launch();
    const cookies = {};
    const entrar = async (u) => cookies[u] || (cookies[u] = await login(base, u));
    const abrir = async (usuario, embebida) => {
      const cookie = await entrar(usuario);
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      await ctx.addCookies([{ name: 'smart_token', value: cookie, url: base }]);
      const p = await ctx.newPage();
      p.errores = [];
      p.on('pageerror', e => p.errores.push(String(e)));
      await p.goto(base + '/index.html' + (embebida ? '?embed=1' : ''), { waitUntil: 'domcontentloaded' });
      // El chip se pinta cuando auth-sync.js crea la sesion local desde /auth/session.
      await p.waitForFunction(() => {
        const r = document.querySelector('.user-chip-role');
        return r && r.textContent.trim() !== '' && r.textContent.trim() !== '—';
      }, null, { timeout: 20000 });
      return p;
    };
    // true si el elemento existe y se ve (con el menu que lo contiene abierto).
    const visible = (p, id) => p.evaluate((i) => {
      const e = document.getElementById(i);
      if (!e) return false;
      const cs = getComputedStyle(e);
      return cs.display !== 'none' && cs.visibility !== 'hidden';
    }, id);
    // Fuerza abiertos los desplegables de suites para poder medir cada boton por su propio estilo.
    const abrirMenus = async (p) => { await p.addStyleTag({ content: '.tb-dropdown{display:block !important;visibility:visible !important}' }); await esperar(300); };
    const menuUsuarios = (p) => p.evaluate(() => { const e = document.getElementById('menuUserMgmt'); return !!e && e.style.display !== 'none'; });
    const menuFirmas = (p) => p.evaluate(() => { const e = document.getElementById('menuReviewDashboard'); return !!e && e.style.display !== 'none'; });
    const chip = async (p) => (await p.locator('.user-chip-role').innerText()).trim();

    // ===== analista =====
    const ana = await abrir('ana');
    await abrirMenus(ana);
    ok(await chip(ana) === 'Analista', '(analista) el chip dice Analista');
    ok(await ana.evaluate(() => document.body.dataset.rol) === 'analyst', '(analista) body[data-rol]=analyst');
    for (const id of OCULTAS) ok(!(await visible(ana, id)), '(analista) oculto: ' + id);
    for (const id of DOCUMENTALES) ok(!(await visible(ana, id)), '(analista) oculto: ' + id);
    ok(!(await visible(ana, 'dropSuiteDoc')), '(analista) oculto: menu Documental');
    ok(await visible(ana, 'btnCapturarPantalla'), '(analista) visible: btnCapturarPantalla');
    ok(await visible(ana, 'btnSubirImagen'), '(analista) visible: btnSubirImagen');
    ok(!(await menuUsuarios(ana)), '(analista) sin menu de usuarios');
    ok(!(await menuFirmas(ana)), '(analista) sin menu de rondas de revision');
    // El modal Editar proyecto no se abre y avisa.
    await ana.evaluate(() => window.openEditProject());
    await esperar(300);
    ok(!(await ana.evaluate(() => { const m = document.getElementById('modalEditProject'); return !!m && getComputedStyle(m).display !== 'none'; })), '(analista) no se abre Editar proyecto');
    ok(await ana.locator('text=Tu rol no permite editar los datos del proyecto.').count() > 0, '(analista) aviso de rol al intentar editar el proyecto');
    ok(ana.errores.length === 0, '(analista) sin errores de pagina' + (ana.errores.length ? ' ' + ana.errores : ''));

    // ===== administrador (no superadmin) =====
    const adm = await abrir('adm');
    await abrirMenus(adm);
    ok(await chip(adm) === 'Administrador', '(admin) el chip dice Administrador');
    ok(await adm.evaluate(() => document.body.dataset.rol) === 'admin', '(admin) body[data-rol]=admin');
    for (const id of OCULTAS.concat(DOCUMENTALES, ['btnCapturarPantalla', 'dropSuiteDoc'])) ok(await visible(adm, id), '(admin) visible: ' + id);
    ok(!(await menuUsuarios(adm)), '(admin) el menu de usuarios no aparece');
    ok(await menuFirmas(adm), '(admin) ve las rondas de revision');
    ok(adm.errores.length === 0, '(admin) sin errores de pagina' + (adm.errores.length ? ' ' + adm.errores : ''));

    // ===== superadministrador =====
    // El superadministrador y el auditor no navegan la clasica suelta: el servidor los manda al marco nuevo.
    for (const u of ['sup', 'aud']) {
      const r = await fetch(base + '/index.html', { headers: { cookie: 'smart_token=' + await entrar(u) }, redirect: 'manual' });
      ok(r.status === 302 && r.headers.get('location') === '/app.html', '(' + u + ') la clasica suelta redirige al marco nuevo');
    }
    const sup = await abrir('sup', true);
    ok(await chip(sup) === 'Superadministrador', '(superadmin) el chip dice Superadministrador');
    ok(await sup.evaluate(() => document.body.dataset.rol) === 'superadmin', '(superadmin) body[data-rol]=superadmin');
    ok(await menuUsuarios(sup), '(superadmin) ve el menu de usuarios');
    ok(!(await menuFirmas(sup)), '(superadmin) no ve las rondas de revision del sistema viejo');

    // ===== auditor =====
    const aud = await abrir('aud', true);
    ok(await chip(aud) === 'Auditor', '(auditor) el chip dice Auditor');
    ok(await aud.evaluate(() => document.body.dataset.rol) === 'auditor', '(auditor) body[data-rol]=auditor');
    ok(!(await menuUsuarios(aud)), '(auditor) sin menu de usuarios');
  } finally {
    if (browser) await browser.close().catch(() => {});
    srv.kill();
    await esperar(500);
    let sigue = true;
    try { await fetch(`http://127.0.0.1:${port}/health`, { signal: AbortSignal.timeout(1500) }); } catch (_) { sigue = false; }
    ok(!sigue, 'servidor detenido (el puerto ya no responde)');
  }
  console.log(fallos === 0 ? '\nTODO OK' : '\nFALLOS: ' + fallos);
  process.exit(fallos === 0 ? 0 : 1);
})().catch(e => { console.error('ERROR', e); process.exit(2); });
