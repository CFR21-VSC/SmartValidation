// Textos de usuario sin escapar en la Suite de Revision y Firmas (hallazgo H-1 del diagnostico 03, area Firmas).
// Levanta el servidor de Firmas (FastAPI, `python` del sistema) con base temporal en un puerto del rango de prueba,
// siembra nombres de proyecto, nombres visibles, tipos de documento, comentarios, version del procedimiento y un
// documento con cargas de ataque, abre sus paginas (dashboard, usuarios, revision con el editor visual, aprobacion,
// procesos) y comprueba que NINGUNA carga se ejecuta (window.__xss queda sin definir) y que el texto se ve literal.
const { spawn, execFileSync } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const FIRMAS = path.join(SRV, 'suite-revision-firmas');
const { chromium } = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
const PY = process.env.SV_PYTHON_FIRMAS || 'python';   // el del sistema (el venv de Validation no trae FastAPI)
const prueba = (p) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
const libre = async () => { const d = Number(process.env.SV_PUERTO_BASE) || 11370; for (let p = d; p < d + 10; p++) if (await prueba(p)) return p; throw new Error('sin puerto libre'); };
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

const marca = (c) => "(window.__xss=window.__xss||[]).push('" + c + "')";
const ph = (c) => '"><img src=x onerror="' + marca(c) + '">\'' + '<script>' + marca(c + '-script') + '</script>';
const CLAVE = 'clave-de-prueba-1';

(async () => {
  const port = await libre();
  if ([11294, 11295, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'rf_esc_'));
  const env = { ...process.env, RF_DB_PATH: path.join(tmp, 'rf.db'), RF_AUTH_SECRET_KEY: 'secreto-de-prueba-' + 'x'.repeat(30), RF_PBKDF2_ITERS: '1000',
    RF_SUPERADMIN_USERNAME: 'superprueba', RF_SUPERADMIN_PASSWORD: CLAVE, RF_SUPERADMIN_EMAIL: 'super@example.com', RF_SUPERADMIN_DISPLAY: 'Superusuario de prueba',
    RF_APP_BASE_URL: 'http://127.0.0.1:' + port, BRIDGE_API_KEY: 'clave-puente-de-prueba', RESEND_API_KEY: '', DATABASE_URL: '', ENV: 'development' };
  delete env.RF_DATABASE_URL;
  const log = fs.openSync(path.join(tmp, 'firmas.log'), 'w');
  const srv = spawn(PY, ['-u', '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', String(port)], { cwd: FIRMAS, env, stdio: ['ignore', log, log] });
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    let arriba = false;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/health')).ok) { arriba = true; break; } } catch (_) {} await esperar(300); }
    ok(arriba, 'servidor de Firmas aislado arriba en ' + port);
    browser = await chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const api = async (metodo, ruta, data) => {
      const r = await ctx.request.fetch(base + ruta, { method: metodo, data, headers: { 'Content-Type': 'application/json' } });
      return { status: r.status(), body: await r.text() };
    };
    const login = await api('POST', '/auth/login', { username: 'superprueba', password: CLAVE });
    ok(login.status === 200, 'login del superadmin (' + login.status + ')');
    ok((await api('POST', '/auth/set-pin', { pin: '123456', current_pin: '' })).status === 200, 'PIN de firma del superadmin configurado');

    // ---- Siembra ----
    const PID = 'PRO-001';
    ok((await api('POST', '/projects', { id: PID })).status === 200, 'proyecto creado');
    const ren = await api('PATCH', `/projects/${PID}/display-name`, { display_name: 'Planilla de estabilidad ' + ph('proyecto-nombre') });
    ok(ren.status === 200, 'nombre visible del proyecto cargado (' + ren.status + ')');
    const DOC_RARO = 'X"><img src=x onerror="' + marca('doc-tipo') + '">' + "'";   // sin '/': va en la ruta
    const docEditor = {
      package: { client: 'Cliente de prueba', systemName: 'Sistema de prueba' },
      document: { titleEs: 'Documento ' + ph('doc-titulo'), code: 'URS-001', version: '1.0' },
      secciones: [
        { tipo: 'tabla-test-case', titulo: ph('sec-titulo'), schemaModo: 'procedimiento', tcs: [
          { tcId: 'TC-OQ-001', titulo: ph('tc-titulo'), nivel: 'ALTO', procedimiento: [ { paso: 1, instruccion: ph('paso-instruccion'), resultadoEsperado: ph('paso-esperado') } ], criterioAceptacion: ph('tc-criterio') } ] },
        { tipo: 'seccion-sin-vista-propia', titulo: 'Seccion generica', [ph('clave-generica')]: [1, 2, 3] },
        { tipo: 'texto', titulo: 'Texto', bloques: [ { subtitulo: ph('bloque-sub'), texto: ph('bloque-texto'), bullets: [ph('bloque-vineta')] } ] }
      ]
    };
    ok((await api('PUT', `/projects/${PID}/documents/URS`, { json_data: docEditor })).status === 200, 'documento URS cargado');
    const rDoc = await api('PUT', `/projects/${PID}/documents/${encodeURIComponent(DOC_RARO)}`, { json_data: { document: { titleEs: 'Otro' }, secciones: [] } });
    ok(rDoc.status === 200, 'documento con tipo de nombre raro cargado (' + rDoc.status + ')');
    const rUser = await api('POST', '/users', { username: 'usuario.prueba', email: 'usuario.prueba@example.com', display_name: 'Usuario de prueba ' + ph('usuario-nombre'), role: 'cliente' });
    ok(rUser.status === 200, 'usuario con nombre visible de ataque creado (' + rUser.status + ')');
    const uid = JSON.parse(rUser.body).user_id;
    await api('POST', `/users/${uid}/grants`, { project_id: PID, doc_type: 'URS' });
    const rCom = await api('POST', `/projects/${PID}/documents/URS/sections/sec-0/comments`, { content: 'Comentario ' + ph('comentario') });
    ok(rCom.status === 200, 'comentario de ataque cargado (' + rCom.status + ')');
    const rSop = await api('PUT', '/sop', { name: 'Procedimiento ' + ph('sop-nombre'), max_rework_count: 2, stages: [
      { key: 'carga_a_revision', label: 'Carga ' + ph('sop-etapa'), max_hours: 24 }, { key: 'revision_a_cierre', label: 'Revision', max_hours: 48 },
      { key: 'cierre_a_ronda', label: 'Ronda', max_hours: 24 }, { key: 'ronda_a_sellado', label: 'Sellado', max_hours: 24 } ] });
    console.log('  (PUT /sop ->', rSop.status, rSop.status !== 200 ? rSop.body.slice(0, 160) : '', ')');

    const p = await ctx.newPage();
    const errores = [];
    p.on('pageerror', e => errores.push(String(e)));
    p.on('dialog', d => { errores.push('dialogo: ' + d.message()); d.dismiss().catch(() => {}); });
    const xss = async (donde) => {
      const v = await p.evaluate(() => window.__xss);
      ok(v === undefined, 'ninguna carga se ejecuto en ' + donde + (v === undefined ? '' : ' (DEFINIDO por: ' + JSON.stringify([...new Set(v)]) + ')'));
    };
    const texto = (sel) => p.evaluate((q) => Array.from(document.querySelectorAll(q)).map(e => e.textContent).join(' | '), sel);
    const literal = async (msg, sel) => ok(/<img src=x onerror=/.test(await texto(sel)), 'se ve literal: ' + msg);

    // ---- Dashboard ----
    await p.goto(base + '/app/dashboard.html', { waitUntil: 'domcontentloaded' });
    await p.waitForSelector('.rf-project-item', { timeout: 15000 });
    await esperar(800);
    await literal('el nombre del proyecto en la lista', '#project-list, .rf-project-item');
    await literal('el comentario pendiente en el aviso de entrada', '#pending-alert-list');
    await p.evaluate(() => { const b = document.getElementById('pending-alert-backdrop'); if (b) b.style.display = 'none'; });
    await p.click('.rf-project-item');
    await p.waitForSelector('table.rf-table', { timeout: 15000 });
    await literal('el nombre del proyecto y el tipo de documento en el detalle', 'main, #main, .rf-main, body');
    for (const q of ['.access-toggle-btn', '.pb-open-btn']) {
      const b = p.locator(q).first();
      if (await b.count()) { await b.click(); await esperar(900); }
    }
    await literal('el nombre visible del usuario en el panel de accesos', 'body');
    await p.evaluate(() => { const b = document.getElementById('btn-dossier'); if (b) b.click(); }); await esperar(900);
    await p.evaluate(() => { const b = document.getElementById('btn-sys-audit'); if (b) b.click(); }); await esperar(900);
    await p.evaluate(() => { const b = document.getElementById('btn-rename-project'); if (b) b.click(); }); await esperar(500);
    await xss('el dashboard (proyectos, documentos, accesos, dossier, auditoria)');

    // ---- Usuarios ----
    await p.goto(base + '/app/users.html', { waitUntil: 'domcontentloaded' });
    await p.waitForSelector('table tbody tr', { timeout: 15000 });
    await p.check('#show-inactive-toggle'); await esperar(800);   // el usuario de prueba nunca entro: figura como inactivo
    await literal('el nombre visible en la tabla de usuarios', 'table tbody');
    await p.evaluate(() => { const b = document.querySelector('.manage-grants-btn'); if (b) b.click(); }); await esperar(1200);
    await xss('la pantalla de usuarios y su ventana de accesos');

    // ---- Revision (editor visual, esquema, comentarios) ----
    await p.goto(base + `/app/review.html?project=${PID}&doc=URS`, { waitUntil: 'domcontentloaded' });
    await p.waitForSelector('#visual-editor-body .ve-section', { timeout: 20000 }).catch(() => {});
    await esperar(1500);
    await p.evaluate(() => document.querySelectorAll('details').forEach(d => { d.open = true; }));
    await literal('los pasos del procedimiento en el editor visual', '#visual-editor-body');
    await literal('el titulo de la seccion en el indice', '#outline-body, #outlineBody, body');
    await literal('el comentario en el panel de correcciones', '#corrections-body, #correctionsBody, body');
    await xss('la revision (editor visual, indice y comentarios)');

    // ---- Aprobacion ----
    await p.goto(base + `/app/approval.html?project=${PID}&doc=URS`, { waitUntil: 'domcontentloaded' });
    await esperar(2000);
    await xss('la pantalla de aprobacion');

    // ---- Procesos ----
    await p.goto(base + '/app/process-mining.html', { waitUntil: 'domcontentloaded' });
    await esperar(2000);
    await xss('la pantalla de procesos');

    ok(errores.filter(e => /dialogo/.test(e)).length === 0, 'ninguna carga abrio un dialogo ' + errores.filter(e => /dialogo/.test(e)).join(' | '));
    if (errores.length) console.log('  (avisos no fatales: ' + errores.slice(0, 6).join(' | ') + ')');
  } catch (e) { console.log('ERROR', e.stack || e.message); fallos++; }
  finally {
    try { if (browser) await browser.close(); } catch (_) {}
    try { execFileSync('taskkill', ['/PID', String(srv.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) { try { srv.kill(); } catch (__) {} }
  }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
