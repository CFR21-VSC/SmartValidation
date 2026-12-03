// Prueba e2e de la navegacion del marco como administrador: encabezado uniforme, acciones, migas, seccion activa,
// foco de teclado y que a 1280 px nada se corte ni se superponga. Datos inventados, base aislada, puerto libre.
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;
const P1 = '11111111-1111-4111-8111-111111111111';
const EMOJI = /[\p{Extended_Pictographic}\u{FE0F}]/u;

const SEMILLA = `
import sqlite3, sys, json, os, hashlib, time, uuid
db, spec = sys.argv[1], json.loads(sys.argv[2])
def h(p):
    salt = os.urandom(16)
    return 'pbkdf2_sha256$1000$%s$%s' % (salt.hex(), hashlib.pbkdf2_hmac('sha256', p.encode(), salt, 1000).hex())
c = sqlite3.connect(db, timeout=10)
now = time.time()
c.execute("INSERT INTO projects (id,name,system_name,cliente,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)", (spec['pid'], 'Planilla de estabilidad', 'PLA-001', 'Cliente de prueba', 'in_progress', now, now))
uid = str(uuid.uuid4())
c.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
          (uid, 'adm', 'Usuario de prueba', None, h(spec['pass']), 'admin', 1, 0, 0, 0, None, now, now))
c.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (uid, spec['pid'], 'read', now))
c.commit(); c.close()
`;

(async () => {
  const s = await A.arrancar({ auth: true });
  let browser;
  try {
    ok(true, 'servidor aislado con autenticacion real arriba en ' + s.port);
    execFileSync(A.PY, ['-c', SEMILLA, s.dbPath, JSON.stringify({ pid: P1, pass: A.PASS })]);
    const cookie = await A.login(s.base, 'adm');
    const snap = { version: '3.0', systemInfo: { systemName: 'PLA-001', gampCategory: '4', cliente: 'Cliente de prueba' }, protocols: [], groups: [], tests: [], projectData: {}, packageDocs: [] };
    const r = await fetch(s.base + '/api/projects/' + P1 + '/snapshot', { method: 'POST', headers: { 'Content-Type': 'application/json', Cookie: 'smart_token=' + cookie, Origin: s.base }, body: JSON.stringify({ snapshot: snap, projectName: 'Planilla de estabilidad', baseRev: 0 }) });
    ok(r.ok, 'proyecto de prueba con snapshot');

    browser = await A.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 720 } });
    await ctx.addCookies([{ name: 'smart_token', value: cookie, url: s.base }]);
    const p = await ctx.newPage();
    const errores = [];
    p.on('pageerror', e => errores.push(String(e)));
    await p.goto(s.base + '/#proyectos', { waitUntil: 'domcontentloaded' });
    await p.waitForSelector('#sv-nav .sv-nav__usuario', { timeout: 20000 });

    const rutas = [
      ['proyectos', '#proyectos', 'Proyectos', false],
      ['gestionar', '#proyectos/gestionar', 'Gestionar proyectos', true],
      ['planillas', '#planillas', 'Planillas', true],
      ['admin/auditoria', '#admin/auditoria', 'Registro de auditoría del servidor', false],
      ['admin/auditoria-local', '#admin/auditoria-local', 'Registro local de este navegador', true],
      ['admin/configuracion', '#admin/configuracion', 'Configuración', true]
    ];
    const titulos = { resumen: 'Resumen', documentos: 'Documentos', ejecucion: 'Ejecución', reporte: 'Reporte de ejecuciones', trazabilidad: 'Trazabilidad', firmas: 'Firmas', libro: 'Libro de validación', accesos: 'Accesos', auditoria: 'Auditoría del proyecto' };
    for (const [sec, t] of Object.entries(titulos)) rutas.push(['proyecto/' + sec, '#proyecto/' + P1 + '/' + sec, t, ['trazabilidad', 'libro', 'ejecucion', 'auditoria'].includes(sec)]);

    for (const [clave, hash, titulo, clasica] of rutas) {
      await p.evaluate((h) => { location.hash = h; }, hash);
      await p.waitForFunction((t) => { const h = document.querySelector('h1'); return h && h.innerText.trim() === t; }, titulo, { timeout: 20000 });
      if (clasica) { try { await p.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 }); } catch (_) {} }
      await esperar(500);
      const rot = '(' + clave + ') ';
      ok(await p.locator('h1').count() === 1, rot + 'un solo h1 "' + titulo + '"');
      const m = await p.evaluate(() => {
        const rect = (e) => { const b = e.getBoundingClientRect(); return { l: b.left, r: b.right, t: b.top, b: b.bottom }; };
        const c = document.getElementById('sv-contenido');
        const tit = document.querySelector('.sv-cabecera__titulos');
        const acc = document.querySelector('.sv-cabecera > .sv-barra-acciones:not([hidden])');
        const cruza = tit && acc ? (() => { const a = rect(tit), b = rect(acc); return !(a.r <= b.l + 1 || b.r <= a.l + 1 || a.b <= b.t + 1 || b.b <= a.t + 1); })() : false;
        const botones = acc ? Array.from(acc.querySelectorAll('button, summary')).filter(x => !x.closest('.sv-mas__panel')) : [];
        const salen = botones.filter(x => { const b = x.getBoundingClientRect(); return b.right > window.innerWidth + 0.5 || b.left < 0; }).length;
        const salir = rect(document.querySelector('.sv-nav__salir'));
        const items = document.querySelectorAll('#sv-nav a.sv-nav__item');
        const ultimo = rect(items[items.length - 1]);
        const pie = rect(document.querySelector('.sv-nav__usuario'));
        return {
          desborde: c.scrollWidth - c.clientWidth,
          cruza, salen,
          primarios: acc ? acc.querySelectorAll(':scope > .sv-btn--primario').length : 0,
          textos: acc ? Array.from(acc.querySelectorAll('button, summary')).map(x => x.textContent.trim()) : [],
          ultimoLibre: ultimo.b <= pie.t + 0.5,
          salirVisible: salir.b <= window.innerHeight + 0.5 && salir.t >= 0,
          actuales: Array.from(document.querySelectorAll('#sv-nav [aria-current="page"]')).map(x => x.textContent.trim()),
          migas: document.querySelector('.sv-migas') && !document.querySelector('.sv-migas').hidden ? Array.from(document.querySelectorAll('.sv-migas li')).map(x => x.textContent.trim()) : null,
          migasActual: document.querySelector('.sv-migas [aria-current="page"]') ? document.querySelector('.sv-migas [aria-current="page"]').textContent.trim() : null,
          titulo: document.title
        };
      });
      ok(m.desborde <= 0, rot + 'sin desborde horizontal a 1280 px');
      ok(!m.cruza, rot + 'las acciones no se superponen con el titulo');
      ok(m.salen === 0, rot + 'las acciones no se salen de la ventana');
      ok(m.primarios <= 1, rot + 'a lo sumo una accion primaria en marino (' + m.primarios + ')');
      ok(!m.textos.some(x => EMOJI.test(x) || x === ''), rot + 'rotulos sin emojis ni vacios: ' + m.textos.join(' | '));
      ok(m.ultimoLibre, rot + 'el último enlace del menú no queda tapado por el pie a 1280x720');
      ok(m.salirVisible, rot + '"Cerrar sesión" se ve completo a 1280x720');
      ok(m.actuales.length === (clave === 'proyectos' || clave === 'gestionar' || clave === 'planillas' || clave.startsWith('admin') ? 1 : 1), rot + 'un solo elemento activo en el menú: ' + m.actuales.join(' | '));
      if (clave.startsWith('proyecto/')) {
        ok(m.actuales[0] === titulo, rot + 'el menú marca la sección (aria-current): ' + m.actuales[0]);
        ok(m.migas && m.migas[0] === 'Proyectos' && /Planilla de estabilidad/.test(m.migas[1]) && m.migasActual === titulo, rot + 'migas: ' + (m.migas || []).join(' > '));
        ok(m.titulo.includes(titulo) && m.titulo.includes('Planilla de estabilidad'), rot + 'el título de la pestaña dice sección y proyecto: ' + m.titulo);
      }
    }

    // Menu "Mas acciones": se abre, se recorre con flechas, Escape lo cierra y devuelve el foco
    await p.evaluate((h) => { location.hash = h; }, '#proyecto/' + P1 + '/ejecucion');
    await p.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
    await p.waitForSelector('.sv-cabecera details.sv-mas summary', { timeout: 10000 });
    const resumen = p.locator('.sv-cabecera details.sv-mas summary');
    ok((await resumen.innerText()).trim() === 'Más acciones', '(menu) "Más acciones" sin contador');
    await resumen.focus();
    await p.keyboard.press('Enter');
    ok(await p.locator('.sv-mas__panel').first().isVisible(), '(menu) Enter abre el panel');
    const caja = await p.locator('.sv-mas__panel').first().boundingBox();
    ok(caja && caja.x >= 0 && caja.x + caja.width <= 1280, '(menu) el panel queda dentro de la ventana a 1280 px');
    await p.keyboard.press('Tab');
    await p.keyboard.press('ArrowDown');
    ok(await p.evaluate(() => document.activeElement && document.activeElement.classList.contains('sv-mas__item')), '(menu) las flechas recorren las acciones del panel');
    await p.keyboard.press('Escape');
    ok(!(await p.locator('.sv-mas__panel').first().isVisible()), '(menu) Escape cierra el panel');
    ok(await p.evaluate(() => document.activeElement && document.activeElement.tagName === 'SUMMARY'), '(menu) y devuelve el foco a "Más acciones"');
    await resumen.click();
    await p.mouse.click(700, 500);
    ok(!(await p.locator('.sv-mas__panel').first().isVisible()), '(menu) un clic afuera cierra el panel');

    // Foco: desde el titulo, el siguiente Tab llega a la primera accion del encabezado
    await p.locator('h1').evaluate((h) => h.focus());
    await p.keyboard.press('Tab');
    ok(await p.evaluate(() => { const a = document.activeElement; return !!a && !!a.closest('.sv-cabecera > .sv-barra-acciones'); }), '(foco) del titulo, Tab va a las acciones del encabezado');
    const anillo = await p.evaluate(() => { const a = document.activeElement; const e = getComputedStyle(a); return e.outlineStyle !== 'none' && parseFloat(e.outlineWidth) >= 2; });
    ok(anillo, '(foco) el control enfocado muestra un anillo de foco visible');
    await p.locator('#sv-nav a.sv-nav__item').first().focus();
    ok(await p.evaluate(() => { const e = getComputedStyle(document.activeElement); return e.outlineStyle !== 'none' && parseFloat(e.outlineWidth) >= 2; }), '(foco) los enlaces del menú lateral muestran foco visible');

    // Documentos: pestañas bajo el encabezado y acciones a la derecha
    await p.evaluate((h) => { location.hash = h; }, '#proyecto/' + P1 + '/documentos');
    await p.waitForFunction(() => document.querySelector('h1') && document.querySelector('h1').innerText === 'Documentos', null, { timeout: 15000 });
    await esperar(500);
    ok(await p.locator('.sv-cabecera + .sv-tabs').count() === 1, '(documentos) las pestañas Lista / Editor clásico van bajo el encabezado');
    await p.getByRole('button', { name: 'Editor clásico', exact: true }).click();
    await p.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
    await p.waitForSelector('.sv-cabecera > .sv-barra-acciones .sv-btn--primario', { timeout: 10000 });
    ok(await p.locator('.sv-cabecera > .sv-barra-acciones .sv-btn--primario').count() === 1, '(documentos) en el editor, las acciones clásicas están en el encabezado con una primaria');
    ok(await p.getByRole('button', { name: 'Editor clásico', exact: true }).getAttribute('aria-pressed') === 'true', '(documentos) la pestaña activa lo indica (aria-pressed)');

    // 800 px: el menu pasa a boton y sigue sin desbordar
    await p.setViewportSize({ width: 800, height: 700 });
    await p.evaluate((h) => { location.hash = h; }, '#proyecto/' + P1 + '/accesos');
    await esperar(800);
    ok(await p.evaluate(() => { const c = document.getElementById('sv-contenido'); return c.scrollWidth - c.clientWidth <= 0; }), '(800 px) sin desborde horizontal');
    ok(errores.length === 0, 'sin errores de JavaScript' + (errores.length ? ': ' + errores.join(' | ') : ''));
  } catch (e) {
    console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    ok(await s.detener(), 'servidor detenido (puerto ' + s.port + ' sin escucha)');
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
