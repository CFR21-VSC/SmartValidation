// Textos de usuario sin escapar en las ventanas de cuentas y accesos (hallazgo H-1, area cuentas): nombres visibles de
// personas y nombres de proyecto con cargas de ataque (etiqueta con onerror, comillas simples y dobles) en Proyectos,
// Usuarios y accesos (lista y ventana de accesos), Accesos del proyecto, Auditoria y el panel lateral. Login real,
// base aislada. Comprueba que window.__xss queda sin definir, que no se abre ningun dialogo y que el texto se ve literal.
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;
const marca = (c) => "(window.__xss=window.__xss||[]).push('" + c + "')";
const ph = (c) => '"><img src=x onerror="' + marca(c) + '">\'';
const PX = '11111111-1111-4111-8111-111111111111';

(async () => {
  const s = await A.arrancar({ auth: true });
  let browser;
  try {
    ok(true, 'servidor aislado con autenticacion real arriba en ' + s.port);
    A.sembrar(s.dbPath, { pass: A.PASS, projects: [[PX, 'Planilla de estabilidad ' + ph('proyecto-nombre'), 'PLA-001']],
      users: [{ u: 'sup', d: 'Superusuario ' + ph('usuario-sup'), role: 'admin' }, { u: 'adm', d: 'Administrador ' + ph('usuario-adm'), role: 'admin' },
        { u: 'ana', d: 'Analista ' + ph('usuario-ana'), role: 'analyst' }, { u: 'aud', d: 'Auditor ' + ph('usuario-aud'), role: 'auditor' }] });
    execFileSync(A.PY, ['-c', "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute(\"UPDATE users SET is_superadmin=1 WHERE username='sup'\"); c.commit()", s.dbPath]);
    const cookie = await A.login(s.base, 'sup');
    browser = await A.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    await ctx.addCookies([{ name: 'smart_token', value: cookie, url: s.base }]);
    const p = await ctx.newPage();
    const errores = [];
    p.on('pageerror', e => errores.push(String(e)));
    p.on('dialog', d => { errores.push('dialogo: ' + d.message()); d.dismiss().catch(() => {}); });
    const ir = async (hash) => { await p.evaluate((h) => { location.hash = h; }, hash); await p.waitForSelector('h1', { timeout: 15000 }); await esperar(900); };
    const literal = async (msg) => ok(/<img src=x onerror=/.test(await p.evaluate(() => document.body.textContent)), 'se ve literal: ' + msg);

    await p.goto(s.base + '/#proyectos', { waitUntil: 'domcontentloaded' });
    await p.waitForSelector('#sv-nav .sv-nav__usuario', { timeout: 20000 });
    await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
    await esperar(600);
    await literal('el nombre del proyecto y de la persona en el panel lateral y la lista de Proyectos');

    await ir('#admin/usuarios');
    await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
    await literal('los nombres visibles en Usuarios y accesos');
    const abrio = await p.evaluate(() => { const b = Array.from(document.querySelectorAll('button')).find(x => /^Accesos/.test(x.textContent.trim())); if (b) { b.click(); return true; } return false; });
    ok(abrio, 'se abrio la ventana de accesos de una persona');
    await esperar(1200);
    await literal('el nombre del proyecto y de la persona en la ventana de accesos');
    await p.keyboard.press('Escape'); await esperar(300);

    await ir('#proyecto/' + PX + '/accesos');
    await p.waitForSelector('table.sv-tabla tbody tr, .sv-vacio', { timeout: 15000 }).catch(() => {});
    await esperar(800);
    await literal('los nombres en Accesos del proyecto');
    await ir('#proyecto/' + PX + '/auditoria'); await esperar(600);
    await ir('#admin/auditoria'); await esperar(600);
    await ir('#proyecto/' + PX + '/resumen'); await esperar(600);

    const x = await p.evaluate(() => window.__xss);
    ok(x === undefined, 'ninguna carga se ejecuto (window.__xss ' + (x === undefined ? 'sin definir' : 'DEFINIDO por: ' + JSON.stringify([...new Set(x)])) + ')');
    ok(errores.filter(e => /dialogo/.test(e)).length === 0, 'ninguna carga abrio un dialogo ' + errores.filter(e => /dialogo/.test(e)).join(' | '));
    if (errores.length) console.log('  (avisos no fatales: ' + errores.slice(0, 6).join(' | ') + ')');
  } catch (e) { console.log('ERROR', e.stack || e.message); fallos++; }
  finally {
    try { if (browser) await browser.close(); } catch (_) {}
    await s.detener();
  }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
