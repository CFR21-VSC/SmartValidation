// Prueba e2e del espejo ficha <-> formulario clasico (Proveedor y Version): la ficha guardada es la verdad.
// Login real (cookie firmada), base aislada, datos inventados.
const path = require('path');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;
const hasta = async (f, ms = 20000, paso = 200) => { const t = Date.now(); while (Date.now() - t < ms) { const v = await f(); if (v) return v; await esperar(paso); } return null; };
const SEMILLA = `
import sqlite3, sys, json, os, hashlib, time, uuid
db, spec = sys.argv[1], json.loads(sys.argv[2])
def h(p):
    salt = os.urandom(16)
    return 'pbkdf2_sha256$1000$%s$%s' % (salt.hex(), hashlib.pbkdf2_hmac('sha256', p.encode(), salt, 1000).hex())
c = sqlite3.connect(db, timeout=10)
now = time.time()
for pid in spec['pids']:
    c.execute("INSERT INTO projects (id,name,system_name,cliente,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)", (pid, 'Proyecto ' + pid[:2], 'BASE-001', 'Cliente', 'in_progress', now, now))
for u in spec['users']:
    uid = str(uuid.uuid4())
    c.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (uid, u['u'], u['d'], None, h(spec['pass']), u['role'], 1, 0, 0, 0, None, now, now))
    for pid in spec['pids']:
        c.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (uid, pid, 'write', now))
c.commit(); c.close()
`;
const FUENTE = { tipo: 'declarado', ref: 'Alta del proyecto' };

(async () => {
  let s = null, browser = null;
  try {
    s = await A.arrancar({ auth: true });
    execFileSync(A.PY, ['-c', SEMILLA, s.dbPath, JSON.stringify({ pass: A.PASS, pids: [], users: [{ u: 'adm', d: 'Lucía Ríos', role: 'admin' }] })]);
    const cookie = execFileSync(A.PY, ['-c',
      'import sys; sys.path.insert(0, sys.argv[1]); import _permisos_helper as h; print(h.cookie_para(sys.argv[2], sys.argv[3], sys.argv[4])["smart_token"])',
      path.join(A.SRV, 'tests'), s.dbPath, 'test-secret-' + 'x'.repeat(40), 'adm'], { encoding: 'utf8' }).trim();
    const H = { Cookie: 'smart_token=' + cookie, 'Content-Type': 'application/json' };
    const fichaDe = async (pid) => (await fetch(s.base + '/api/projects/' + pid + '/ficha', { headers: H })).json();
    const guardar = async (pid, rev, campos) => (await fetch(s.base + '/api/projects/' + pid + '/ficha', { method: 'POST', headers: H, body: JSON.stringify({ base_rev: rev, motivo: 'Carga de prueba', cambios: { campos } }) })).json();
    const dato = (f, a, c) => f.ficha.areas[a][c];

    browser = await A.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    await ctx.addCookies([{ name: 'smart_token', value: cookie, url: s.base }]);
    const pg = await ctx.newPage();
    const errores = [], posts = [], urls = [];
    pg.on('pageerror', (e) => errores.push(String(e)));
    pg.on('request', (r) => { urls.push(r.url()); if (r.method() === 'POST' && /\/ficha$/.test(r.url())) posts.push(r.url()); });
    await pg.goto(s.base + '/index.html', { waitUntil: 'domcontentloaded' });
    const listo = () => pg.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects && window.SVFichaEspejo && window.SVFichaEspejo.activo && typeof window.saveToStorage === 'function', null, { timeout: 30000 });
    await listo();
    await pg.evaluate(() => { localStorage.setItem('smartValidation.agentsPanel.collapsed', '0'); localStorage.setItem('smartValidation.conclusionsPanel.collapsed', '1'); });
    await pg.reload({ waitUntil: 'domcontentloaded' });
    await pg.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects && typeof window.handleProjectNew === 'function', null, { timeout: 30000 });
    await esperar(2500);
    // El proyecto se crea con el asistente clasico (queda en el servidor con acceso para adm); sin datos de ficha: rev 0.
    const crear = async (p, nombre) => {
      await p.evaluate(() => handleProjectNew());
      await hasta(() => p.evaluate(() => document.activeElement && document.activeElement.id === 'wizProjectName'), 5000, 50);
      await p.fill('#wizProjectName', nombre);
      await p.click('#wizBtnNext');
      await hasta(() => p.evaluate(() => document.getElementById('wizStep3').style.display !== 'none'), 5000);
      const antes = await p.evaluate(() => window.ValidationSuite.projects.getActiveId());
      await p.click('#wizBtnConfirm');
      await p.waitForFunction((a) => { const v = window.ValidationSuite && window.ValidationSuite.projects; const id = v && v.getActiveId(); return !!id && id !== a; }, antes, { timeout: 40000 });
      await p.waitForLoadState('domcontentloaded');
      await p.waitForFunction(() => window.SVFichaEspejo && window.SVFichaEspejo.activo && typeof window.saveToStorage === 'function', null, { timeout: 30000 });
      await esperar(2500);
      return p.evaluate(() => window.ValidationSuite.projects.getActiveId());
    };
    const PA = await crear(pg, 'Sistema espejo');
    ok((await fichaDe(PA)).rev === 0, 'proyecto de prueba creado sin ficha guardada');
    let rev = (await guardar(PA, 0, { 'proveedor.razon_social': { valor: 'Prov Ficha', fuente: FUENTE }, 'identificacion.version_sistema': { valor: '1.0', fuente: FUENTE } })).rev;
    ok(rev === 1, 'ficha de partida guardada (revisión 1)');

    const campo = (id) => pg.evaluate((i) => document.getElementById(i).value, id);
    const sysInfo = (id) => pg.evaluate((i) => systemInfo[i], id);
    const poner = (id, v, ev) => pg.evaluate(([i, val, e]) => { const el = document.getElementById(i); el.value = val; if (e.includes('input')) el.dispatchEvent(new Event('input', { bubbles: true })); if (e.includes('change')) el.dispatchEvent(new Event('change', { bubbles: true })); }, [id, v, ev]);
    const avisos = () => pg.evaluate(() => Array.from(document.querySelectorAll('#notificationContainer .notification')).map((n) => n.textContent));
    const refrescar = async () => { await pg.evaluate(() => window.SVLegacy ? window.SVLegacy.refrescarFicha() : window.SVFichaEspejo.activo.traer()); await pg.evaluate(() => window.SVFichaEspejo.activo.traer()); };

    // (1) la ficha gana al abrir, aunque systemInfo tuviera otro valor
    await pg.evaluate(async () => { document.getElementById('proveedor').value = 'Viejo'; systemInfo.proveedor = 'Viejo'; document.getElementById('versionSistema').value = '0.1'; systemInfo.versionSistema = '0.1'; await saveToStorage(); });
    await pg.reload({ waitUntil: 'domcontentloaded' });
    await listo();
    const gana = await hasta(async () => (await campo('proveedor')) === 'Prov Ficha');
    ok(!!gana && await campo('versionSistema') === '1.0' && await sysInfo('proveedor') === 'Prov Ficha' && await sysInfo('versionSistema') === '1.0', '(1) al abrir, la ficha gana: el formulario y systemInfo muestran proveedor y versión de la ficha');

    // (2) editar en el formulario: solo al salir del campo, con origen declarado y el usuario de la sesión
    posts.length = 0;
    await poner('proveedor', 'Prov Nuevo', ['input']);
    await esperar(1500);
    ok(posts.length === 0 && (await fichaDe(PA)).rev === rev, '(2) mientras se teclea (evento input) no se guarda nada en la ficha');
    await poner('proveedor', 'Prov Nuevo', ['change']);
    const guardado = await hasta(async () => (await fichaDe(PA)).rev === rev + 1);
    const f2 = await fichaDe(PA);
    ok(!!guardado && dato(f2, 'proveedor', 'razon_social').valor === 'Prov Nuevo', '(2) al salir del campo la ficha guarda el proveedor (una revisión nueva)');
    const o2 = dato(f2, 'proveedor', 'razon_social').origen;
    ok(o2.tipo === 'declarado' && o2.por === 'adm' && posts.length === 1, '(2) con origen «declarado», autor adm y un solo POST');
    ok(dato(f2, 'identificacion', 'version_sistema').valor === '1.0', '(2) la versión no se toca');
    rev = f2.rev;
    ok(await campo('proveedor') === 'Prov Nuevo', '(2) el formulario conserva lo guardado');
    posts.length = 0;
    await poner('proveedor', 'Prov Nuevo', ['change']);
    await esperar(1000);
    ok(posts.length === 0, '(2) salir del campo sin haber cambiado nada no hace ningún POST');

    // (3) editar en la ficha (otra vista): el formulario lo muestra al refrescar y al reabrir
    const g3 = await guardar(PA, rev, { 'proveedor.razon_social': { valor: 'Desde la ficha', fuente: FUENTE } });
    rev = g3.rev;
    await refrescar();
    ok(await hasta(async () => (await campo('proveedor')) === 'Desde la ficha', 8000) && await sysInfo('proveedor') === 'Desde la ficha', '(3) lo editado en la pantalla de la ficha se ve en el formulario (refresco sin recargar)');
    const g3b = await guardar(PA, rev, { 'identificacion.version_sistema': { valor: '3.3', fuente: FUENTE } });
    rev = g3b.rev;
    await pg.reload({ waitUntil: 'domcontentloaded' }); await listo();
    ok(!!(await hasta(async () => (await campo('versionSistema')) === '3.3')), '(3) y al reabrir el proyecto');

    // (4) el servidor rechaza (403 simulado): el campo vuelve al valor de la ficha y se avisa
    await pg.route('**/api/projects/*/ficha', (r) => (r.request().method() === 'POST' ? r.fulfill({ status: 403, contentType: 'application/json', body: '{"ok":false,"error":"Sin permiso"}' }) : r.continue()));
    await poner('proveedor', 'No debe quedar', ['input', 'change']);
    const revertido = await hasta(async () => (await campo('proveedor')) === 'Desde la ficha', 8000);
    ok(!!revertido && await sysInfo('proveedor') === 'Desde la ficha', '(4) sin permiso: el campo vuelve al valor de la ficha (también en systemInfo)');
    ok((await avisos()).some((t) => /No tenés permiso para cambiar la ficha/.test(t) && !t.includes('No debe quedar')), '(4) y aparece un aviso corto, sin repetir lo tecleado');
    await pg.unroute('**/api/projects/*/ficha');
    // sin conexión (pedido abortado)
    await pg.route('**/api/projects/*/ficha', (r) => (r.request().method() === 'POST' ? r.abort() : r.continue()));
    await poner('versionSistema', '9.9', ['input', 'change']);
    ok(!!(await hasta(async () => (await campo('versionSistema')) === '3.3', 15000)) && (await avisos()).some((t) => /sin conexión/.test(t)), '(4) sin conexión: el campo vuelve al valor de la ficha y avisa');
    await pg.unroute('**/api/projects/*/ficha');
    // 400 real del servidor (versión demasiado larga)
    await poner('versionSistema', 'v'.repeat(120), ['input', 'change']);
    ok(!!(await hasta(async () => (await campo('versionSistema')) === '3.3', 15000)) && (await avisos()).some((t) => /La ficha no aceptó «Versión»/.test(t)), '(4) valor que la ficha no acepta (400 real): vuelve y avisa');
    ok((await fichaDe(PA)).rev === rev, '(4) ningún rechazo dejó una revisión nueva');

    // (5) conflicto: otra persona guardó otro dato -> se reintenta y se guarda; otra persona cambió este mismo dato -> vuelve
    const g5 = await guardar(PA, rev, { 'instalacion.planta': { valor: 'Planta X', fuente: FUENTE } });
    rev = g5.rev;
    await poner('versionSistema', '4.0', ['input', 'change']);
    const reint = await hasta(async () => dato(await fichaDe(PA), 'identificacion', 'version_sistema').valor === '4.0');
    const f5 = await fichaDe(PA);
    ok(!!reint && dato(f5, 'instalacion', 'planta').valor === 'Planta X' && f5.rev === rev + 1, '(5) la ficha cambió en otro dato: se reintenta con la revisión nueva, se guarda y no se pierde lo del otro');
    rev = f5.rev;
    const g5b = await guardar(PA, rev, { 'proveedor.razon_social': { valor: 'Otra persona', fuente: FUENTE } });
    rev = g5b.rev;
    await poner('proveedor', 'Mía', ['input', 'change']);
    ok(!!(await hasta(async () => (await campo('proveedor')) === 'Otra persona', 15000)) && (await avisos()).some((t) => /La ficha cambió mientras tanto/.test(t)), '(5) la ficha cambió este mismo dato: el campo vuelve al valor de la ficha y avisa');
    ok((await fichaDe(PA)).rev === rev, '(5) sin revisión nueva');

    // (6) vaciar: se propaga como dato retirado y no reaparece solo
    await poner('proveedor', '', ['input', 'change']);
    const vacio = await hasta(async () => dato(await fichaDe(PA), 'proveedor', 'razon_social').valor === null);
    const f6 = await fichaDe(PA);
    ok(!!vacio && dato(f6, 'proveedor', 'razon_social').origen.tipo === 'editado' && dato(f6, 'proveedor', 'razon_social').origen.por === 'adm', '(6) vaciar el campo retira el dato en la ficha (origen editado por adm)');
    rev = f6.rev;
    await pg.reload({ waitUntil: 'domcontentloaded' }); await listo();
    await esperar(2500);
    ok(await campo('proveedor') === '' && await campo('versionSistema') === '4.0', '(6) al reabrir el proveedor sigue vacío (no reaparece) y la versión se conserva');

    // (7) dato que la ficha nunca tuvo: el formulario conserva lo suyo y no hace POST al abrir

    // (8) proyecto sin ficha guardada (solo propuesta): se edita local, sin POST
    const posts2 = [];
    pg.on('request', (r) => { if (r.method() === 'POST' && /\/ficha$/.test(r.url())) posts2.push(r.url()); });
    const idP2 = await crear(pg, 'Sistema sin ficha');
    ok(idP2 !== PA && (await fichaDe(idP2)).es_propuesta === true, '(8) segundo proyecto sin ficha guardada');
    posts2.length = 0;
    await poner('proveedor', 'Solo local', ['input', 'change']);
    await esperar(3000);
    ok(posts2.length === 0 && await campo('proveedor') === 'Solo local' && (await fichaDe(idP2)).rev === 0, '(8) sin ficha guardada: el formulario queda como siempre y no se llama a la ficha');
    await pg.reload({ waitUntil: 'domcontentloaded' }); await listo(); await esperar(2500);
    ok(await campo('proveedor') === 'Solo local', '(8) y el valor local se conserva al reabrir');
    // (7) ficha guardada que nunca tuvo el dato: el formulario conserva el suyo (no se vacía) y no hace falta ningún POST
    ok((await guardar(idP2, 0, { 'instalacion.planta': { valor: 'Planta Z', fuente: FUENTE } })).ok === true, '(7) la ficha del segundo proyecto se guarda solo con la planta');
    await pg.reload({ waitUntil: 'domcontentloaded' }); await listo(); await esperar(3000);
    ok(await campo('proveedor') === 'Solo local' && (await fichaDe(idP2)).rev === 1, '(7) la ficha nunca tuvo proveedor: el formulario conserva el suyo y no hay revisión nueva');

    const todo = JSON.stringify(urls);
    ok(!todo.includes('Prov') && !todo.includes('Otra persona'), 'los valores no aparecen en ninguna URL');
    ok(errores.length === 0, 'sin excepciones en la clásica' + (errores.length ? ': ' + errores : ''));
    await ctx.close();
  } catch (e) {
    console.log('FALLA excepción: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    if (s) { const quedo = await s.detener(); ok(quedo, 'servidor de prueba detenido'); }
  }
  if (fallos) { console.log(fallos + ' caso(s) con fallas'); process.exit(1); }
  console.log('TODO OK');
})();
