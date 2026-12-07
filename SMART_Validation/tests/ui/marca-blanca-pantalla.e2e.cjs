// Prueba e2e de la casilla «Marca blanca (sin logos)» del modal Editar proyecto (js/projects-ui.js + index.html): login real, base aislada,
// puerto libre, solo 127.0.0.1. Datos sinteticos.
//   - con la casilla activa el campo de logo queda deshabilitado, con su aclaracion, y el logo guardado NO se borra;
//   - guardar manda el POST /marca-blanca solo si algo cambio, y queda en el servidor con permiso y auditoria;
//   - un nombre invalido (control) lo rechaza el servidor y la pantalla avisa;
//   - el modal se vuelve a abrir con lo guardado.
// Captura de pantalla: SV_SHOTS_DIR (si se define).
const { spawn, execFileSync } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const { chromium } = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
const { listoOFalla } = require(path.resolve(SRV, 'tests', '_listo.cjs'));
const PY = process.env.SV_PYTHON || 'python';
const PASS = 'clave-de-prueba-1';
const prueba = (p) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
const libre = async () => { const d = Number(process.env.SV_PUERTO_BASE) || 12800; for (let p = d; p < d + 50; p++) if (await prueba(p)) return p; throw new Error('sin puerto libre'); };
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const P1 = '11111111-1111-4111-8111-111111111111';
const LOGO = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==';

const SEMILLA = `
import sqlite3, sys, os, hashlib, time, uuid
db, pid, logo = sys.argv[1:4]
def h(p):
    salt = os.urandom(16)
    return 'pbkdf2_sha256$1000$%s$%s' % (salt.hex(), hashlib.pbkdf2_hmac('sha256', p.encode(), salt, 1000).hex())
c = sqlite3.connect(db, timeout=10)
now = time.time()
c.execute("INSERT INTO projects (id,name,system_name,cliente,partner_logo,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)", (pid, 'Proyecto de muestra', 'SYS', 'Cliente de Muestra', logo, 'in_progress', now, now))
uid = str(uuid.uuid4())
c.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
          (uid, 'adm', 'Admin de Muestra', None, h('${PASS}'), 'admin', 1, 0, 0, 0, None, now, now))
c.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (uid, pid, 'read', now))
c.commit(); c.close()
`;

(async () => {
  const port = await libre();
  if ([11294, 11295, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const tmp = fs.mkdtempSync(path.join(process.env.SV_TMP_BASE || os.tmpdir(), 'sv_mblanca_'));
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
    execFileSync(PY, ['-c', SEMILLA, dbPath, P1, LOGO]);
    const r = await fetch(base + '/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: 'adm', password: PASS }) });
    const cookie = /smart_token=([^;]+)/.exec(r.headers.get('set-cookie') || '')[1];

    browser = await chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    await ctx.addCookies([{ name: 'smart_token', value: cookie, url: base }]);
    const p = await ctx.newPage();
    const errores = []; const posts = [];
    p.on('pageerror', e => errores.push(String(e)));
    p.on('request', q => { if (q.method() === 'POST') posts.push(new URL(q.url()).pathname); });
    await p.goto(base + '/index.html', { waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => { const x = document.querySelector('.user-chip-role'); return x && x.textContent.trim() !== '' && x.textContent.trim() !== '—'; }, null, { timeout: 20000 });
    // el proyecto activo es el sembrado; no se guarda nada local
    await p.evaluate((id) => { const VS = window.ValidationSuite; VS.projects.getActiveId = () => id; VS.projects.saveCurrentToActive = async () => {}; VS.projects.pestanaDesactualizada = () => false; }, P1);

    const estado = () => p.evaluate(() => ({
      casilla: document.getElementById('epMarcaBlanca').checked,
      nombre: document.getElementById('epMarcaBlancaNombre').value, nombreActivo: !document.getElementById('epMarcaBlancaNombre').disabled,
      logoDeshabilitado: document.getElementById('epPartnerLogoFile').disabled, quitarDeshabilitado: document.getElementById('epPartnerLogoQuitar').disabled,
      aviso: getComputedStyle(document.getElementById('epMarcaBlancaAviso')).display !== 'none' ? document.getElementById('epMarcaBlancaAviso').textContent.trim() : '',
      logoVisible: getComputedStyle(document.getElementById('epPartnerLogoPreview')).display !== 'none'
    }));
    const servidor = () => fetch(base + '/api/projects/' + P1, { headers: { cookie: 'smart_token=' + cookie } }).then(x => x.json()).then(j => j.project);

    await p.evaluate(() => window.openEditProject());
    await p.waitForFunction(() => document.getElementById('modalEditProject').style.display === 'flex', null, { timeout: 10000 });
    await esperar(600);
    let e = await estado();
    ok(!e.casilla && !e.logoDeshabilitado && !e.nombreActivo && e.aviso === '' && e.logoVisible, 'al abrir, sin marca blanca: casilla apagada, logo habilitado y visible, nombre deshabilitado');
    ok((await p.locator('#epMarcaBlancaBloque label').first().innerText()).includes('Marca blanca (sin logos)'), 'la casilla se llama «Marca blanca (sin logos)»');
    ok((await p.locator('label[for="epMarcaBlancaNombre"]').textContent()).includes('Nombre que se imprime'), 'el campo se llama «Nombre que se imprime»');

    await p.locator('#epMarcaBlanca').check();
    await p.locator('#epMarcaBlancaNombre').fill('Laboratorio de Muestra');
    e = await estado();
    ok(e.casilla && e.logoDeshabilitado && e.quitarDeshabilitado && e.nombreActivo && e.aviso.startsWith('En marca blanca no se imprimen logos'), 'con la casilla activa: logo y «Quitar» deshabilitados, aclaracion visible y nombre habilitado');
    ok(e.logoVisible, 'con la casilla activa el logo guardado sigue a la vista (no se borra)');
    if (process.env.SV_SHOTS_DIR) {
      fs.mkdirSync(process.env.SV_SHOTS_DIR, { recursive: true });
      await p.evaluate(() => { const sp = document.getElementById('splashScreen'); if (sp) sp.style.display = 'none'; document.querySelectorAll('.sv-toast,#toastContainer').forEach(n => { n.style.display = 'none'; }); });
      await p.locator('#epMarcaBlancaBloque').scrollIntoViewIfNeeded();
      await p.screenshot({ path: path.join(process.env.SV_SHOTS_DIR, 'pantalla-casilla-marca-blanca.png') });
    }
    await p.evaluate(() => window.saveEditProject());
    await p.waitForFunction(() => document.getElementById('modalEditProject').style.display === 'none', null, { timeout: 15000 });
    await esperar(500);
    let s = await servidor();
    ok(s.marca_blanca === true && s.marca_blanca_nombre === 'Laboratorio de Muestra', 'quedo guardada en el servidor (casilla y nombre)');
    ok(s.partner_logo === LOGO, 'el logo del cliente sigue guardado');
    ok(posts.filter(x => /\/marca-blanca$/.test(x)).length === 1, 'se mando un solo POST /marca-blanca');
    const aud = execFileSync(PY, ['-c', "import sqlite3,sys;c=sqlite3.connect(sys.argv[1]);print(c.execute(\"select count(*) from audit_events where action='project_marca_blanca_set' and username='adm'\").fetchone()[0])", dbPath], { encoding: 'utf8' }).trim();
    ok(aud === '1', 'el cambio quedo en la auditoria a nombre del administrador');

    // reabrir: precarga lo guardado; guardar sin cambios no manda nada
    await p.evaluate(() => window.openEditProject());
    await p.waitForFunction(() => document.getElementById('modalEditProject').style.display === 'flex', null, { timeout: 10000 });
    await esperar(600);
    e = await estado();
    ok(e.casilla && e.nombre === 'Laboratorio de Muestra' && e.logoDeshabilitado, 'al reabrir: casilla activa, nombre precargado y logo deshabilitado');
    const antes = posts.filter(x => /\/marca-blanca$/.test(x)).length;
    await p.evaluate(() => window.saveEditProject());
    await p.waitForFunction(() => document.getElementById('modalEditProject').style.display === 'none', null, { timeout: 15000 });
    await esperar(300);
    ok(posts.filter(x => /\/marca-blanca$/.test(x)).length === antes, 'guardar sin cambiar la marca blanca no manda el POST');

    // apagar: el logo vuelve a habilitarse y el servidor lo registra
    await p.evaluate(() => window.openEditProject());
    await p.waitForFunction(() => document.getElementById('modalEditProject').style.display === 'flex', null, { timeout: 10000 });
    await esperar(600);
    await p.locator('#epMarcaBlanca').uncheck();
    e = await estado();
    ok(!e.casilla && !e.logoDeshabilitado && !e.quitarDeshabilitado && e.aviso === '' && !e.nombreActivo, 'al apagar la casilla: logo habilitado otra vez, sin aclaracion');
    await p.evaluate(() => window.saveEditProject());
    await p.waitForFunction(() => document.getElementById('modalEditProject').style.display === 'none', null, { timeout: 15000 });
    await esperar(500);
    s = await servidor();
    ok(s.marca_blanca === false && s.partner_logo === LOGO, 'apagada en el servidor y el logo intacto');

    // un nombre que el servidor rechaza (caracter de control): la pantalla avisa y lo guardado no cambia
    await p.evaluate(() => window.openEditProject());
    await p.waitForFunction(() => document.getElementById('modalEditProject').style.display === 'flex', null, { timeout: 10000 });
    await esperar(600);
    await p.locator('#epMarcaBlanca').check();
    await p.locator('#epMarcaBlancaNombre').evaluate(el => { el.value = 'Mal\u0007nombre'; });
    await p.evaluate(() => window.saveEditProject());
    await p.waitForFunction(() => document.getElementById('modalEditProject').style.display === 'none', null, { timeout: 15000 });
    await esperar(800);
    s = await servidor();
    ok(s.marca_blanca === false, 'un nombre con caracteres de control se rechaza en el servidor y no cambia nada');
    ok(await p.locator('text=No se pudo guardar la marca blanca').count() > 0, 'la pantalla avisa que no se pudo guardar la marca blanca');
    ok(errores.length === 0, 'sin errores de pagina' + (errores.length ? ' ' + errores : ''));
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
