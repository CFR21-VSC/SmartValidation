// Prueba e2e de la pantalla Usuarios y accesos (#admin/usuarios) con autenticacion REAL (sin ALLOW_NO_AUTH),
// base aislada en un puerto libre; el servidor se detiene siempre al terminar.
const { spawn, execFileSync } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');
const { chromium } = require('../_playwright.cjs');
const { listoOFalla } = require('../_listo.cjs');

const SRV = path.resolve(__dirname, '..', '..');
const PY = require('../_playwright.cjs').pythonExe();
const SCRATCH = require('../_playwright.cjs').tmpBase('ui').split(path.sep).join('/');
const SHOTS = process.env.SV_SHOTS_DIR || SCRATCH + '/shots-nuevo';
const PASS = 'clave-de-prueba-1';
const libre = () => new Promise(r => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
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
    locked = now + 900 if u.get('locked') else None
    c.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (uid, u['u'], u['d'], u.get('email'), h(u.get('p', '${PASS}')), u['role'], 0 if u.get('susp') else 1, 1 if u.get('sa') else 0, 1 if u.get('pin') else 0, 5 if locked else 0, locked, now, now))
for uname, pid, lvl in spec['access']:
    c.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (ids[uname], pid, lvl, now))
c.commit(); c.close()
`;
const P1 = '11111111-1111-4111-8111-111111111111', P2 = '22222222-2222-4222-8222-222222222222', P3 = '33333333-3333-4333-8333-333333333333';
const SPEC = {
  projects: [[P1, 'Control de calidad Emara'], [P2, 'Sistema de pesaje'], [P3, 'Planilla de estabilidad']],
  users: [
    { u: 'sup', d: 'Federico Bonanno', email: 'federico@example.com', role: 'admin', sa: true },
    { u: 'adm', d: 'Lucía Fernández', role: 'admin' },
    { u: 'aud', d: 'Marta Ruiz', role: 'auditor', susp: true },
    { u: 'cli1', d: 'Pablo Giménez (Emara)', role: 'client', pin: true },
    { u: 'cli2', d: 'Sofía Molina (Emara)', role: 'client', locked: true },
    { u: 'cli3', d: 'Diego Torres (Laboratorio)', role: 'client' }
  ],
  access: [['cli1', P1, 'sign'], ['cli1', P2, 'read'], ['cli2', P1, 'read']]
};

async function login(base, usuario, clave) {
  const r = await fetch(base + '/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: usuario, password: clave || PASS }) });
  if (!r.ok) throw new Error('login ' + usuario + ' ' + r.status + ' ' + await r.text());
  const m = /smart_token=([^;]+)/.exec(r.headers.get('set-cookie') || '');
  if (!m) throw new Error('sin cookie para ' + usuario);
  return m[1];
}

(async () => {
  const port = await libre();
  if ([11294, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const base0 = process.env.SV_TMP_BASE || SCRATCH + '/adm';
  fs.mkdirSync(base0, { recursive: true });
  fs.mkdirSync(SHOTS, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(base0, 'sv_adm_'));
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

    // ---- Archivos nuevos: nada de style=, handlers inline, alert/confirm/prompt, innerHTML ----
    const nuevos = ['ui/screens/admin-usuarios.js', 'ui/usuarios-reglas.js'];
    for (const f of nuevos) {
      const t = fs.readFileSync(path.join(SRV, f), 'utf8');
      const malo = [/style="/, /\son[a-z]+\s*=/i, /\balert\s*\(/, /\bconfirm\s*\(/, /\bprompt\s*\(/, /innerHTML/, /localStorage|sessionStorage/].filter(re => re.test(t));
      ok(malo.length === 0, 'sin style=, handlers inline, alert/confirm/prompt, innerHTML ni almacenamiento local en ' + f + (malo.length ? ' ' + malo : ''));
    }
    const css = fs.readFileSync(path.join(SRV, 'ui/shell.css'), 'utf8');
    ok(!/#[0-9a-fA-F]{3,8}\b|rgba?\s*\(/.test(css), 'shell.css sin colores literales');

    // ---- Reglas del cliente = reglas del servidor ----
    const reglas = await import('data:text/javascript;base64,' + fs.readFileSync(path.join(SRV, 'ui/usuarios-reglas.js')).toString('base64'));
    ok(reglas.REGLAS.claveMin === 8 && reglas.REGLAS.claveMax === 256 && reglas.REGLAS.pinMin === 6 && reglas.REGLAS.pinMax === 8
      && reglas.REGLAS.usuarioMax === 50 && reglas.REGLAS.nombreMax === 100 && reglas.REGLAS.emailMax === 254, 'reglas: clave 8-256, PIN 6-8, usuario 50, nombre 100, correo 254');
    ok(reglas.validarClave('1234567') !== null && reglas.validarClave('12345678') === null && reglas.validarClave(' '.repeat(3) + 'abc') !== null, 'reglas: la clave se mide recortada, minimo 8');
    ok(reglas.validarPin('12345') !== null && reglas.validarPin('123456') === null && reglas.validarPin('12345678') === null && reglas.validarPin('123456789') !== null && reglas.validarPin('12a456') !== null, 'reglas: PIN de 6 a 8 digitos');
    ok(reglas.validarUsuario('') !== null && reglas.validarUsuario('x'.repeat(51)) !== null && reglas.validarUsuario('X'.repeat(50)) === null, 'reglas: usuario obligatorio, hasta 50');
    ok(reglas.validarEmail('') === null && reglas.validarEmail('sin-arroba') !== null && reglas.validarEmail('a@b') === null, 'reglas: correo opcional, con @');

    // ---- Sesiones reales (una por usuario: el servidor admite una sesion activa por cuenta) ----
    const cookieSup = await login(base, 'sup');
    const cookieAdm = await login(base, 'adm');
    browser = await chromium.launch();
    const abrir = async (cookie) => {
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      await ctx.addCookies([{ name: 'smart_token', value: cookie, url: base }]);
      const p = await ctx.newPage();
      p.errores = [];
      p.on('pageerror', e => p.errores.push(String(e)));
      p.peticiones = [];
      p.cuerpos = [];
      p.on('request', r => { if (r.method() === 'POST' && /\/access$/.test(new URL(r.url()).pathname)) p.cuerpos.push(r.postData() || ''); });
      p.on('request', r => { if (r.method() !== 'GET') p.peticiones.push(r.method() + ' ' + new URL(r.url()).pathname); });
      return p;
    };
    const fila = (p, usuario) => p.locator('tbody tr').filter({ has: p.locator('.sv-codigo', { hasText: new RegExp('^' + usuario + '( \\(vos\\))?$') }) });
    const dlg = (p) => p.locator('dialog[open]');
    const enDialogo = (p) => p.evaluate(() => !!document.activeElement.closest('dialog[open]'));
    const aviso = async (p) => (await dlg(p).locator('.sv-aviso--error').innerText()).trim();

    // ===== superadministrador =====
    const p = await abrir(cookieSup);
    await p.goto(base + '/#admin/usuarios', { waitUntil: 'domcontentloaded' });
    await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
    ok((await p.locator('h1').innerText()) === 'Usuarios y accesos', '(listar) h1 "Usuarios y accesos"');
    ok(await p.locator('iframe').count() === 0, '(listar) sin iframe: pantalla propia del marco');
    ok(await p.locator('tbody tr').count() === 6, '(listar) 6 usuarios');
    ok((await p.locator('thead th').allInnerTexts()).map(s => s.trim().toLowerCase()).join('|') === 'nombre|rol|estado|proyectos|acciones', '(listar) columnas Nombre, Rol, Estado, Proyectos, Acciones');
    ok((await fila(p, 'sup').innerText()).includes('Superadministrador'), '(listar) el superadministrador actual esta marcado');
    ok((await fila(p, 'adm').innerText()).includes('Administrador') && (await fila(p, 'adm').innerText()).includes('Ninguno'), '(listar) admin: rol y cantidad de proyectos "Ninguno" (ya no existe "Todos")');
    ok(!(await p.locator('tbody td').allInnerTexts()).some((t) => /Todos/.test(t)), '(listar) ninguna celda dice "Todos"');
    ok((await fila(p, 'cli1').innerText()).includes('No entra a SMART Validation') && (await fila(p, 'cli3').innerText()).includes('No entra a SMART Validation'), '(listar) clientes: columna Proyectos dice "No entra a SMART Validation"');
    ok((await p.locator('select[aria-label="Filtrar por rol"] option').allInnerTexts()).join('|') === 'Todos los roles|Administrador|Analista|Auditor|Cliente — sin acceso al gestor', '(filtro) el filtro de rol ofrece los tres roles y las cuentas cliente existentes');
    ok((await fila(p, 'aud').innerText()).includes('Suspendido') && (await fila(p, 'aud').innerText()).includes('Auditor'), '(listar) auditor suspendido');
    ok(/Bloqueado hasta \d\d:\d\d/.test(await fila(p, 'cli2').innerText()), '(listar) cliente bloqueado muestra "Bloqueado hasta HH:MM"');
    ok(await fila(p, 'cli1').getByRole('button', { name: /^Accesos/ }).count() === 0, '(listar) un cliente no tiene boton "Accesos"');
    ok(await fila(p, 'adm').getByRole('button', { name: /^Accesos/ }).count() === 1 && await fila(p, 'aud').getByRole('button', { name: /^Accesos/ }).count() === 1, '(listar) admin y auditor tienen boton "Accesos"');
    ok(await fila(p, 'cli2').getByRole('button', { name: /^Desbloquear/ }).count() === 1 && await fila(p, 'cli1').getByRole('button', { name: /^Desbloquear/ }).count() === 0, '(listar) "Desbloquear" solo en el bloqueado');
    ok(await p.locator('tbody [aria-disabled="true"]').count() === 2, '(listar) como superadmin solo estan deshabilitadas las acciones sobre uno mismo (suspender, eliminar)');
    await p.screenshot({ path: SHOTS + '/admin-usuarios.png' });
    // filtros
    await p.locator('select[aria-label="Filtrar por rol"]').selectOption('client');
    ok(await p.locator('tbody tr').count() === 3, '(filtro) rol Cliente: 3 usuarios');
    await p.locator('select[aria-label="Filtrar por rol"]').selectOption('');
    await p.getByLabel('Buscar usuarios').fill('lucía');
    ok(await p.locator('tbody tr').count() === 1, '(filtro) busqueda por nombre');
    await p.getByLabel('Buscar usuarios').fill('');

    // accesos del cliente con proyectos (captura)
    await fila(p, 'aud').getByRole('button', { name: /^Accesos/ }).click();
    await p.waitForSelector('dialog[open] .sv-otorgar', { timeout: 10000 });
    ok(await enDialogo(p), '(foco) el foco queda dentro del dialogo');
    ok((await dlg(p).innerText()).includes('Quien tiene acceso ve el proyecto y trabaja en él según su rol.'), '(accesos) texto auxiliar del dialogo');
    ok(await dlg(p).locator('select[aria-label="Nivel de acceso"]').count() === 0 && !/Solo lectura|Puede firmar|Pasar a firma|Pasar a lectura/.test(await dlg(p).innerText()), '(accesos) ya no existe ningun control de nivel lectura/firma');
    p.cuerpos.length = 0;
    await dlg(p).getByLabel('Proyecto').selectOption({ label: 'Control de calidad Emara' });
    await dlg(p).getByRole('button', { name: 'Otorgar acceso' }).click();
    await dlg(p).locator('.sv-acceso').first().waitFor({ timeout: 10000 });
    ok(p.cuerpos.length === 1 && JSON.parse(p.cuerpos[0]).access_level === 'read' && JSON.parse(p.cuerpos[0]).project_id === P1, '(accesos) al otorgar se manda siempre access_level "read"');
    ok(await dlg(p).getByLabel('Proyecto').locator('option', { hasText: 'Control de calidad Emara' }).count() === 0, '(accesos) el diálogo no ofrece proyectos donde ya tiene acceso');
    ok(await dlg(p).locator('.sv-acceso').count() === 1, '(accesos) el auditor tiene 1 proyecto con acceso');
    await p.screenshot({ path: SHOTS + '/admin-usuarios-accesos.png' });
    await p.keyboard.press('Escape');
    await p.waitForSelector('dialog[open]', { state: 'detached', timeout: 5000 });
    ok(await p.evaluate(() => document.activeElement && document.activeElement.textContent === 'Accesos'), '(foco) Escape cierra y el foco vuelve al boton "Accesos"');

    // ===== crear usuario =====
    p.peticiones.length = 0;
    await p.getByRole('button', { name: 'Nuevo usuario' }).click();
    await dlg(p).waitFor();
    ok(await p.evaluate(() => document.activeElement.closest('dialog') && document.activeElement.type === 'text'), '(foco) el foco va al primer campo del dialogo');
    await dlg(p).getByRole('button', { name: 'Crear usuario' }).click();
    ok((await aviso(p)).includes('obligatorio'), '(crear) usuario vacio rechazado en el cliente');
    await dlg(p).getByLabel('Usuario', { exact: true }).fill('nuevo.aud');
    await dlg(p).getByLabel('Rol').selectOption('auditor');
    await dlg(p).getByLabel('Contraseña inicial').fill('corta');
    await dlg(p).getByRole('button', { name: 'Crear usuario' }).click();
    ok((await aviso(p)).includes('al menos 8'), '(crear) contrasena corta rechazada en el cliente: ' + await aviso(p));
    ok(p.peticiones.filter(x => x === 'POST /admin/users').length === 0, '(crear) la contrasena corta no llego al servidor');
    ok(await dlg(p).getByLabel('Contraseña inicial').getAttribute('type') === 'password' && await dlg(p).getByLabel('Contraseña inicial').getAttribute('autocomplete') === 'new-password', '(crear) campo de contrasena type=password autocomplete=new-password');
    ok(/entre 8 y 256/i.test(await dlg(p).innerText()) , '(crear) la ayuda dice 8 y 256');
    await dlg(p).getByLabel('Usuario', { exact: true }).fill('adm');
    await dlg(p).getByLabel('Contraseña inicial').fill('una-clave-larga-1');
    await dlg(p).getByRole('button', { name: 'Crear usuario' }).click();
    await dlg(p).locator('.sv-aviso--error:not([hidden])').waitFor({ timeout: 10000 });
    ok(/ya existe/.test(await aviso(p)) && await dlg(p).count() === 1, '(crear) usuario duplicado: error del servidor "' + await aviso(p) + '" y el dialogo sigue abierto');
    await dlg(p).getByLabel('Usuario', { exact: true }).fill('nuevo.aud');
    await dlg(p).getByLabel('Nombre', { exact: true }).fill('Nora Auditora');
    await dlg(p).getByRole('button', { name: 'Crear usuario' }).click();
    await p.waitForSelector('dialog[open]', { state: 'detached', timeout: 10000 });
    await fila(p, 'nuevo.aud').waitFor();
    ok((await fila(p, 'nuevo.aud').innerText()).includes('Nora Auditora'), '(crear) el usuario nuevo aparece en la tabla');
    ok(await p.locator('.sv-avisos .sv-aviso--bien').innerText() === 'Usuario creado: nuevo.aud.', '(crear) aviso de exito');
    ok(await p.evaluate(() => document.activeElement.textContent === 'Nuevo usuario'), '(foco) al cerrar vuelve a "Nuevo usuario"');
    ok(await p.locator('input[type="password"]').count() === 0, '(secretos) no queda ningun campo de contrasena en el DOM');

    // ===== editar nombre y rol =====
    await fila(p, 'nuevo.aud').getByRole('button', { name: /^Editar/ }).click();
    await dlg(p).getByRole('button', { name: 'Guardar cambios' }).click();
    ok((await aviso(p)).includes('No hay cambios'), '(editar) sin cambios: aviso');
    await dlg(p).getByLabel('Nombre').fill('Nora Administradora');
    await dlg(p).getByLabel('Rol').selectOption('admin');
    await dlg(p).getByRole('button', { name: 'Guardar cambios' }).click();
    await p.waitForSelector('dialog[open]', { state: 'detached', timeout: 10000 });
    await p.waitForFunction(() => document.body.innerText.includes('Nora Administradora'), null, { timeout: 5000 });
    const txt = await fila(p, 'nuevo.aud').innerText();
    ok(txt.includes('Nora Administradora') && txt.includes('Administrador'), '(editar) nombre y rol actualizados');

    // ===== suspender y activar =====
    await fila(p, 'nuevo.aud').getByRole('button', { name: /^Suspender/ }).click();
    await dlg(p).getByRole('button', { name: 'Suspender', exact: true }).click();
    await p.waitForSelector('dialog[open]', { state: 'detached', timeout: 10000 });
    await p.waitForFunction(() => [...document.querySelectorAll('tbody tr')].some(t => t.innerText.includes('nuevo.aud') && t.innerText.includes('Suspendido')), null, { timeout: 5000 });
    ok(true, '(suspender) queda Suspendido');
    await fila(p, 'nuevo.aud').getByRole('button', { name: /^Activar/ }).click();
    await dlg(p).getByRole('button', { name: 'Activar', exact: true }).click();
    await p.waitForSelector('dialog[open]', { state: 'detached', timeout: 10000 });
    await p.waitForFunction(() => [...document.querySelectorAll('tbody tr')].some(t => t.innerText.includes('nuevo.aud') && t.innerText.includes('Activo')), null, { timeout: 5000 });
    ok(true, '(activar) vuelve a Activo');

    // ===== desbloquear =====
    await fila(p, 'cli2').getByRole('button', { name: /^Desbloquear/ }).click();
    await dlg(p).getByRole('button', { name: 'Desbloquear', exact: true }).click();
    await p.waitForSelector('dialog[open]', { state: 'detached', timeout: 10000 });
    await p.waitForFunction(() => ![...document.querySelectorAll('tbody tr')].some(t => t.innerText.includes('cli2') && t.innerText.includes('Bloqueado')), null, { timeout: 5000 });
    ok(true, '(desbloquear) cli2 deja de estar bloqueado');

    // ===== cambiar contrasena =====
    await fila(p, 'nuevo.aud').getByRole('button', { name: /^Cambiar contraseña/ }).click();
    await dlg(p).getByLabel('Contraseña nueva').fill('clave-nueva-123');
    await dlg(p).getByLabel('Repetir contraseña').fill('otra-distinta-1');
    await dlg(p).getByRole('button', { name: 'Cambiar contraseña' }).click();
    ok((await aviso(p)).includes('no coinciden'), '(clave) las dos contrasenas deben coincidir');
    await dlg(p).getByLabel('Repetir contraseña').fill('clave-nueva-123');
    await dlg(p).getByRole('button', { name: 'Cambiar contraseña' }).click();
    await p.waitForSelector('dialog[open]', { state: 'detached', timeout: 10000 });
    let entro = true;
    try { await login(base, 'nuevo.aud', 'clave-nueva-123'); } catch (_) { entro = false; }
    ok(entro, '(clave) la contrasena nueva sirve para ingresar');

    // ===== cuentas cliente existentes: se listan con etiqueta, no se crean nuevas =====
    ok((await fila(p, 'cli1').innerText()).includes('Cliente — sin acceso al gestor'), '(cliente) la cuenta existente se lista con la etiqueta "Cliente — sin acceso al gestor"');
    const crearCli = await p.evaluate(async () => { const r = await fetch('/admin/users', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: 'cliente.nuevo', role: 'client', pin: '123456' }) }); return { s: r.status, j: await r.json() }; });
    ok(crearCli.s === 400 && crearCli.j.code === 'rol_cliente_no_permitido', '(cliente) el servidor rechaza crear una cuenta con rol client (' + crearCli.s + ')');
    const aCli = await p.evaluate(async () => { const l = await (await fetch('/admin/users')).json(); const u = l.users.find((x) => x.username === 'aud'); 
      const r = await fetch('/admin/users/' + u.id, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ role: 'client' }) }); return r.status; });
    ok(aCli === 400, '(cliente) el servidor rechaza cambiar una cuenta a rol client (' + aCli + ')');

    await fila(p, 'cli1').getByRole('button', { name: /^Restablecer PIN/ }).click();
    await dlg(p).getByLabel('PIN nuevo').fill('12345678');
    await dlg(p).getByLabel('Repetir PIN').fill('12345678');
    await dlg(p).getByRole('button', { name: 'Restablecer PIN' }).click();
    await p.waitForSelector('dialog[open]', { state: 'detached', timeout: 10000 });
    ok((await p.locator('.sv-avisos .sv-aviso--bien').innerText()).includes('PIN de cli1 restablecido'), '(PIN) restablecido');

    ok(await fila(p, 'cli1').getByRole('button', { name: /^Accesos/ }).count() === 0, '(cliente) un cliente no tiene boton "Accesos"');
    // una cuenta cliente existente se puede suspender
    await fila(p, 'cli1').getByRole('button', { name: /^Suspender/ }).click();
    await dlg(p).getByRole('button', { name: 'Suspender' }).click();
    await p.waitForSelector('dialog[open]', { state: 'detached', timeout: 10000 });
    await p.waitForFunction(() => [...document.querySelectorAll('tbody tr')].some(t => t.innerText.includes('cli1') && t.innerText.includes('Suspendido')), null, { timeout: 5000 });
    ok(true, '(cliente) la cuenta cliente existente se puede suspender');
    // al editar una cuenta cliente, el selector conserva su rol
    await fila(p, 'cli3').getByRole('button', { name: /^Editar/ }).click();
    ok(await dlg(p).getByLabel('Rol').inputValue() === 'client', '(cliente) al editar una cuenta cliente el selector conserva su rol');
    await p.keyboard.press('Escape');

    // ===== analista: crear con contrasena, accesos =====
    await p.getByRole('button', { name: 'Nuevo usuario' }).click();
    await dlg(p).waitFor();
    ok((await dlg(p).getByLabel('Rol').locator('option').allInnerTexts()).join('|') === 'Administrador|Analista|Auditor', '(analista) el selector de rol ofrece solo Administrador, Analista, Auditor (sin Cliente)');
    ok(await dlg(p).getByLabel('Rol').locator('option').evaluateAll((o) => o.map((x) => x.value).join('|')) === 'admin|analyst|auditor', '(analista) valores internos admin, analyst, auditor');
    await dlg(p).getByLabel('Usuario', { exact: true }).fill('ana.nueva');
    await dlg(p).getByLabel('Nombre', { exact: true }).fill('Ana Analista');
    await dlg(p).getByLabel('Rol').selectOption('analyst');
    ok(await dlg(p).getByLabel('Contraseña inicial').isVisible(), '(analista) el analista se crea con contrasena');
    await dlg(p).getByLabel('Contraseña inicial').fill('una-clave-larga-1');
    await dlg(p).getByRole('button', { name: 'Crear usuario' }).click();
    await p.waitForSelector('dialog[open]', { state: 'detached', timeout: 10000 });
    await fila(p, 'ana.nueva').waitFor();
    ok((await fila(p, 'ana.nueva').innerText()).includes('Analista') && (await fila(p, 'ana.nueva').innerText()).includes('Ninguno'), '(analista) aparece con "Analista" y "Ninguno"');
    ok(await fila(p, 'ana.nueva').getByRole('button', { name: /^Accesos/ }).count() === 1, '(analista) tiene boton "Accesos"');
    await fila(p, 'ana.nueva').getByRole('button', { name: /^Accesos/ }).click();
    await p.waitForSelector('dialog[open] .sv-otorgar', { timeout: 10000 });
    ok((await dlg(p).innerText()).includes('Todavía no tiene acceso'), '(accesos) analista nuevo sin accesos');
    await dlg(p).getByLabel('Proyecto').selectOption({ label: 'Sistema de pesaje' });
    await dlg(p).getByRole('button', { name: 'Otorgar acceso' }).click();
    await dlg(p).locator('.sv-acceso').first().waitFor({ timeout: 10000 });
    ok(await dlg(p).locator('.sv-acceso').count() === 1, '(accesos) acceso otorgado al analista');
    await dlg(p).getByRole('button', { name: /^Revocar acceso/ }).click();
    ok((await dlg(p).innerText()).includes('¿Revocar el acceso?'), '(accesos) la revocacion pide confirmacion dentro del dialogo');
    await dlg(p).getByRole('button', { name: /^Sí, revocar/ }).click();
    await dlg(p).locator('.sv-acceso').waitFor({ state: 'detached', timeout: 10000 });
    ok(true, '(accesos) revocado');
    await dlg(p).getByLabel('Proyecto').selectOption({ label: 'Sistema de pesaje' });
    await dlg(p).getByRole('button', { name: 'Otorgar acceso' }).click();
    await dlg(p).locator('.sv-acceso').first().waitFor({ timeout: 10000 });
    await dlg(p).getByRole('button', { name: 'Cerrar' }).click();
    await p.waitForSelector('dialog[open]', { state: 'detached', timeout: 10000 });
    await p.waitForFunction(() => [...document.querySelectorAll('tbody tr')].some(t => t.innerText.includes('ana.nueva') && t.innerText.includes('1 proyecto')), null, { timeout: 5000 });
    ok(true, '(accesos) al cerrar la tabla muestra "1 proyecto"');
    // auditor: revocar el acceso otorgado al principio
    await fila(p, 'aud').getByRole('button', { name: /^Accesos/ }).click();
    await p.waitForSelector('dialog[open] .sv-lista-accesos', { timeout: 10000 });
    await dlg(p).getByRole('button', { name: /^Revocar acceso/ }).click();
    await dlg(p).getByRole('button', { name: /^Sí, revocar/ }).click();
    await dlg(p).locator('.sv-acceso').waitFor({ state: 'detached', timeout: 10000 });
    await dlg(p).getByRole('button', { name: 'Cerrar' }).click();
    await p.waitForSelector('dialog[open]', { state: 'detached', timeout: 10000 });
    await p.waitForFunction(() => [...document.querySelectorAll('tbody tr')].some(t => t.innerText.includes('aud') && t.innerText.includes('Ninguno') && t.innerText.includes('Auditor')), null, { timeout: 5000 });
    ok(true, '(accesos) auditor: quitado el acceso, vuelve a "Ninguno"');

    // ===== eliminar con confirmacion por nombre =====
    await fila(p, 'cli3').getByRole('button', { name: /^Eliminar/ }).click();
    const borrar = dlg(p).getByRole('button', { name: 'Eliminar usuario' });
    ok(await borrar.isDisabled(), '(eliminar) el boton empieza deshabilitado');
    await dlg(p).getByLabel(/^Para confirmar/).fill('otro');
    ok(await borrar.isDisabled(), '(eliminar) un nombre distinto no habilita');
    await dlg(p).getByLabel(/^Para confirmar/).fill('cli3');
    ok(await borrar.isEnabled(), '(eliminar) el nombre exacto habilita');
    await borrar.click();
    await p.waitForSelector('dialog[open]', { state: 'detached', timeout: 10000 });
    await p.waitForFunction(() => ![...document.querySelectorAll('tbody tr')].some(t => t.innerText.includes('cli3')), null, { timeout: 5000 });
    ok(true, '(eliminar) el usuario desaparece');

    // ===== HTML en el nombre se muestra como texto =====
    const dnXss = '<img src=x onerror="window.__xss=1">';
    const r = await p.evaluate(async (dn) => (await fetch('/admin/users', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: 'xss.user', display_name: dn, role: 'auditor', password: 'clave-de-prueba-1' }) })).status, dnXss);
    ok(r === 201, '(xss) usuario con HTML en el nombre creado por la API');
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
    await esperar(300);
    ok((await p.locator('table.sv-tabla').innerText()).includes('<img src=x'), '(xss) el nombre con HTML se ve como texto');
    ok(await p.locator('table.sv-tabla img').count() === 0 && await p.evaluate(() => window.__xss === undefined), '(xss) ningun <img> y window.__xss indefinido');
    await fila(p, 'xss.user').getByRole('button', { name: /^Editar/ }).click();
    ok(await dlg(p).locator('img').count() === 0 && (await dlg(p).locator('input').first().inputValue()) === dnXss, '(xss) el dialogo tampoco interpreta el HTML');
    await p.keyboard.press('Escape');
    ok(await p.evaluate(() => ({ l: localStorage.length, s: sessionStorage.length })).then(x => x.l === 0 && x.s === 0), '(secretos) nada en localStorage ni sessionStorage');
    ok(!p.peticiones.some((x) => /0{8}-0{4}-4000-8000-0{12}\/unlock$/.test(x)), '(superadmin) ya no hay sonda: ningun POST de desbloqueo sobre un usuario inexistente (' + p.peticiones.join(', ') + ')');
    ok(await p.evaluate(async () => (await (await fetch('/auth/session', { credentials: 'same-origin' })).json()).isSuperadmin) === true, '(superadmin) /auth/session informa isSuperadmin: true');
    ok(p.errores.length === 0, '(superadmin) sin errores de JavaScript' + (p.errores.length ? ': ' + p.errores.join(' | ') : ''));

    // ===== administrador que no es superadministrador =====
    const a = await abrir(cookieAdm);
    // Roles y proyectos privados (Task 4): el administrador ya no ve Usuarios y accesos; el marco lo devuelve a Proyectos.
    await a.goto(base + '/#admin/usuarios', { waitUntil: 'domcontentloaded' });
    await a.waitForFunction(() => location.hash === '#proyectos', null, { timeout: 15000 });
    ok(await a.locator('table.sv-tabla th', { hasText: 'Rol' }).count() === 0 || (await a.locator('h1').innerText()) !== 'Usuarios y accesos', '(admin) #admin/usuarios lo devuelve a #proyectos sin mostrar la pantalla');
    ok(await a.evaluate(async () => (await (await fetch('/auth/session', { credentials: 'same-origin' })).json()).isSuperadmin) === false, '(admin) /auth/session informa isSuperadmin: false');
    ok(a.errores.length === 0, '(admin) sin errores de JavaScript' + (a.errores.length ? ': ' + a.errores.join(' | ') : ''));
    // el servidor es la autoridad aunque se salte la interfaz
    const st = await a.evaluate(async () => (await fetch('/admin/users', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: 'colado', role: 'client' }) })).status);
    ok(st === 403, '(admin) el servidor rechaza con 403 crear usuarios sin ser superadmin (' + st + ')');

    // ===== auditor (no es admin): el servidor responde 403 y la pantalla lo explica =====
    const mk = await p.evaluate(async () => (await fetch('/admin/users', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: 'aud.activo', role: 'auditor', password: 'clave-de-prueba-1' }) })).status);
    ok(mk === 201, '(auditor) auditor activo creado para la prueba');
    const cookieAud = await login(base, 'aud.activo');
    const u = await abrir(cookieAud);
    await u.goto(base + '/#admin/usuarios', { waitUntil: 'domcontentloaded' });
    await u.waitForFunction(() => location.hash === '#proyectos', null, { timeout: 15000 });
    ok(await u.locator('table.sv-tabla th', { hasText: 'Rol' }).count() === 0 && !(await u.getByRole('button', { name: 'Nuevo usuario' }).isVisible()), '(auditor) #admin/usuarios lo devuelve a #proyectos, sin tabla ni acciones');
    ok(u.errores.length === 0, '(auditor) sin errores de JavaScript');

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
