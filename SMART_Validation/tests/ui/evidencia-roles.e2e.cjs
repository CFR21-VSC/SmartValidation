// Task 10 (roles y proyectos privados): la pagina clasica sigue capturando y subiendo evidencias y guardando
// ejecuciones como administrador y como analista (login real), y el auditor NO puede escribir (lo decide el servidor).
// Base aislada, puerto libre del rango de prueba 13100-13149. Nunca toca el servidor real.
const { spawn, execFileSync } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const { chromium } = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
const { listoOFalla } = require(path.resolve(SRV, 'tests', '_listo.cjs'));
const PY = process.env.SV_PYTHON || 'python';
const PASS = 'clave-de-prueba-1';
const prueba = (p) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
const libre = async () => { const d = Number(process.env.SV_PUERTO_BASE) || 13100; for (let p = d; p < d + 50; p++) if (await prueba(p)) return p; throw new Error('sin puerto libre'); };
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
async function hasta(fn, ms = 20000, paso = 400) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { try { const v = await fn(); if (v) return v; } catch (_) {} await esperar(paso); }
  return null;
}

const SEMILLA = `
import sqlite3, sys, json, os, hashlib, time, uuid
db, spec = sys.argv[1], json.loads(sys.argv[2])
def h(p):
    salt = os.urandom(16)
    return 'pbkdf2_sha256$1000$%s$%s' % (salt.hex(), hashlib.pbkdf2_hmac('sha256', p.encode(), salt, 1000).hex())
c = sqlite3.connect(db, timeout=10)
now = time.time()
for pid, name in spec['projects']:
    c.execute("INSERT INTO projects (id,name,system_name,cliente,status,snapshot_json,snapshot_rev,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
              (pid, name, 'SYS', 'Cliente', 'in_progress', json.dumps({'version': '3.0', 'systemInfo': {'nombreSistema': name}, 'protocols': [], 'groups': [], 'tests': [], 'packageDocs': []}), now, now, now))
for u in spec['users']:
    uid = str(uuid.uuid4())
    c.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (uid, u['u'], u['d'], None, h(spec['pass']), u['role'], 1, 0, 0, 0, None, now, now))
    for pid, _ in spec['projects']:
        c.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (uid, pid, 'read', now))
c.commit(); c.close()
`;
const PADM = 'proj_1900000011_aaaaaa', PANA = 'proj_1900000012_bbbbbb', PAUD = 'proj_1900000013_cccccc';
const SPEC = {
  pass: PASS,
  projects: [[PADM, 'Proyecto del administrador'], [PANA, 'Proyecto del analista'], [PAUD, 'Proyecto del auditor']],
  users: [{ u: 'adm', d: 'Lucia Fernandez', role: 'admin' }, { u: 'ana', d: 'Ana Analista', role: 'analyst' },
          { u: 'aud', d: 'Marta Ruiz', role: 'auditor' }]
};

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
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_evrol_'));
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
    browser = await chromium.launch();

    for (const [usuario, pid, puede] of [['adm', PADM, true], ['ana', PANA, true], ['aud', PAUD, false]]) {
      const cookie = await login(base, usuario);
      const errores = [];
      const get = async (ruta) => { const r = await fetch(base + ruta, { headers: { Cookie: 'smart_token=' + cookie } }); return { estado: r.status, json: await r.json().catch(() => null) }; };
      let p = null, ctx = null;
      if (puede) {     // el auditor no usa la pagina clasica (su pantalla es el reporte): solo se verifica lo que el servidor le niega
        ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
        await ctx.addCookies([{ name: 'smart_token', value: cookie, url: base }]);
        p = await ctx.newPage();
        p.on('pageerror', e => errores.push(String(e)));
        await p.goto(base + '/index.html', { waitUntil: 'domcontentloaded' });
        await p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects, null, { timeout: 30000 });
        await esperar(2500);
        await p.evaluate((id) => window.ValidationSuite.projects.switchTo(id).catch(() => {}), pid);
        await esperar(3500); await p.waitForLoadState('domcontentloaded'); await esperar(1500);
        const activo = await hasta(() => p.evaluate(() => window.ValidationSuite.projects.getActiveId()));
        ok(activo === pid, `(${usuario}) la clasica abrio su proyecto (${activo})`);
      }

      // La clasica arma una prueba con una evidencia con imagen, la sube y guarda la ejecucion, como al capturar.
      if (puede) await p.evaluate(async () => {
        protocols.push({ id: 'p1', code: 'PIQ-X', name: 'P', finalized: false });
        groups.push({ id: 'g1', name: 'A', protocolId: 'p1', finalized: false });
        const t = { id: 't1', tcId: 'TC-1', name: 'Prueba', groupId: 'g1', evidences: [], finalized: false, resultado: 'pass' };
        tests.push(t);
        const c = document.createElement('canvas'); c.width = 300; c.height = 200;
        const g = c.getContext('2d'); g.fillStyle = '#39c'; g.fillRect(0, 0, 300, 200);
        const ev = { step: 1, uid: 'u1', description: 'ev', isEmpty: false, image: c.toDataURL('image/png') };
        t.evidences.push(ev);
        await saveImageToDB(evidenceImageKey(t, ev), ev.image);
        await saveToStorage();
        await _syncTestExecution(window.ValidationSuite.projects.getActiveId(), t);   // lo que dispara la clasica al guardar el resultado
      });
      const idx = await hasta(async () => { const r = await get(`/api/projects/${pid}/evidence?index=1`); return r.estado === 200 && Object.keys(r.json.index).length === 1 ? r.json.index : null; }, puede ? 25000 : 6000);
      const ejec = await hasta(async () => { const r = puede ? await get(`/api/projects/${pid}/executions`) : { estado: 403 }; return r.estado === 200 && r.json.executions.length ? r.json.executions : null; }, puede ? 25000 : 3000);
      if (puede) {
        ok(!!idx, `(${usuario}) la imagen quedo en el servidor`);
        ok(!!ejec, `(${usuario}) la ejecucion quedo en el servidor`);
      } else {
        ok(!idx, '(aud) el auditor NO deja imagenes en el servidor');
        const r = await get(`/api/projects/${pid}/executions`);
        ok(r.estado === 403, '(aud) el auditor no lee ejecuciones (403)');
        const rep = await get(`/api/projects/${pid}/execution-report`);
        ok(rep.estado === 200 && rep.json.ok === true, '(aud) el auditor si lee el reporte de ejecuciones');
      }
      if (ctx) await ctx.close();
      ok(errores.length === 0, `(${usuario}) sin errores de pagina` + (errores.length ? ' ' + errores : ''));
    }

    // Modo desarrollo: lo cubre tests/e2e_imagenes_app.cjs (ALLOW_NO_AUTH, identidad dev miembro de todo proyecto).
  } catch (e) { console.log('ERROR', e.stack || e.message); fallos++; }
  finally {
    try { if (browser) await browser.close(); } catch (_) {}
    try { execFileSync('taskkill', ['/PID', String(srv.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) { try { srv.kill(); } catch (__) {} }
  }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
