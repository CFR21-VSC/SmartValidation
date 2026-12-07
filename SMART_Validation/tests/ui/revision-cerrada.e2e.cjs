// Revision cerrada / firmada (Suite de Firmas, review.html): con la revision cerrada la pantalla queda en solo
// previsualizacion (sin cajas de comentario, sin Cargar/Descartar, sin editor por secciones) y los comentarios previos
// se ven en solo lectura; quien ya firmo su revision con la ronda abierta ve los comentarios sin cajas y con un aviso;
// la vista abierta sigue como siempre. Levanta el servidor de Firmas aislado (base temporal, puerto del rango de prueba).
// SV_CAPTURAS_DIR (opcional): carpeta donde dejar capturas de cada vista.
const { spawn, execFileSync } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const FIRMAS = path.join(SRV, 'suite-revision-firmas');
const { chromium } = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
const PY = process.env.SV_PYTHON_FIRMAS || 'python';
const CAP = process.env.SV_CAPTURAS_DIR || '';
const prueba = (p) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
const libre = async () => { const d = Number(process.env.SV_PUERTO_BASE) || 11380; for (let p = d; p < d + 10; p++) if (await prueba(p)) return p; throw new Error('sin puerto libre'); };
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const CLAVE = 'clave-de-prueba-1';
const PID = 'PRO-001';
const DOC = { type: 'HLRA', metadata: { title: 'Analisis de riesgos de prueba' }, secciones: [
  { titulo: 'Proposito', contenido: 'Texto de prueba de la primera seccion.' },
  { titulo: 'Alcance', contenido: 'Texto de prueba de la segunda seccion.' } ] };

(async () => {
  const port = await libre();
  if ([11294, 11295, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  if (CAP) fs.mkdirSync(CAP, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'rf_cer_'));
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
    const mk = async () => {
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const api = async (metodo, ruta, data) => {
        const r = await ctx.request.fetch(base + ruta, { method: metodo, data, headers: { 'Content-Type': 'application/json' } });
        let body = null; try { body = await r.json(); } catch (_) {}
        return { status: r.status(), body };
      };
      return { ctx, api };
    };
    const sup = await mk();
    ok((await sup.api('POST', '/auth/login', { username: 'superprueba', password: CLAVE })).status === 200, 'login del superadmin');
    ok((await sup.api('POST', '/auth/set-pin', { pin: '123456', current_pin: '' })).status === 200, 'PIN del superadmin');
    const invitar = async (username, role, pin) => {
      const u = await sup.api('POST', '/users', { username, email: username + '@example.com', display_name: username, role });
      const token = u.body.invite_link.split('token=')[1];
      const c = await mk();
      const acc = await c.api('POST', '/invite/accept', { token, password: 'password123', pin });
      ok(acc.status === 200, 'cuenta ' + username + ' (' + role + ') creada (' + acc.status + ')');
      ok((await c.api('POST', '/auth/signature-consent', { version: 'v1' })).status === 200, 'consentimiento de ' + username);
      c.uid = u.body.user_id; c.username = username;
      return c;
    };
    const asignar = async (c, doc) => ok((await sup.api('POST', `/users/${c.uid}/grants`, { project_id: PID, doc_type: doc })).status === 200, `${c.username} asignado a ${doc}`);
    const drp = await invitar('revisora', 'drp', '9999');
    const ana = await invitar('ana', 'cliente', '1234');
    const beto = await invitar('beto', 'cliente', '1234');
    const D = (t) => `/projects/${PID}/documents/${t}`;
    for (const t of ['URS', 'FRS', 'VP']) {
      ok((await sup.api('PUT', D(t), { json_data: { ...DOC, type: 'HLRA' } })).status === 200, 'documento ' + t + ' cargado');
      for (const c of [drp, ana, beto]) await asignar(c, t);
    }
    const huella = async (t) => (await sup.api('GET', D(t))).body.content_fingerprint;
    const comentar = async (c, t, sec, texto) => { const r = await c.api('POST', `${D(t)}/sections/${sec}/comments`, { content: texto }); ok(r.status === 200, `comentario en ${t}`); return r.body.comment.id; };
    const resolver = async (t, sec, id) => ok((await sup.api('PATCH', `${D(t)}/sections/${sec}/comments/${id}/resolve`)).status === 200, 'comentario resuelto');

    // URS: ronda abierta; ana firmo, beto no.  FRS: revision cerrada con comentarios.  VP: revision cerrada sin comentarios.
    const c1 = await comentar(beto, 'URS', 'sec-0', 'Observacion de beto sobre el proposito');
    await resolver('URS', 'sec-0', c1);
    ok((await ana.api('POST', `${D('URS')}/review-signatures`, { pin: '1234', role_label: 'Revisor', content_fingerprint: await huella('URS') })).status === 200, 'ana firma la revision de URS');
    const c2 = await comentar(beto, 'FRS', 'sec-0', 'Falta precisar el proposito');
    const c3 = await comentar(ana, 'FRS', 'sec-1', 'Alcance incompleto');
    await resolver('FRS', 'sec-0', c2); await resolver('FRS', 'sec-1', c3);
    ok((await drp.api('POST', `${D('FRS')}/close-review`, { pin: '9999' })).status === 200, 'revision de FRS cerrada');
    ok((await drp.api('POST', `${D('VP')}/close-review`, { pin: '9999' })).status === 200, 'revision de VP cerrada');

    const abrir = async (c, t, extra) => {
      const p = await c.ctx.newPage();
      const errores = [];
      p.on('pageerror', e => errores.push(String(e)));
      p.on('dialog', d => d.dismiss().catch(() => {}));
      await p.goto(base + `/app/review.html?project=${PID}&doc=${t}`, { waitUntil: 'domcontentloaded' });
      await p.waitForFunction(() => document.getElementById('signers-summary') && !/Cargando/.test(document.getElementById('signers-summary').textContent), null, { timeout: 20000 });
      await esperar(2500);
      p.errores = errores;
      return p;
    };
    const visible = (p, sel) => p.evaluate((q) => { const e = document.querySelector(q); return !!e && !!(e.offsetWidth || e.offsetHeight); }, sel);
    const cuenta = (p, sel) => p.evaluate((q) => document.querySelectorAll(q).length, sel);
    const cap = async (p, nombre) => { if (CAP) await p.screenshot({ path: path.join(CAP, nombre + '.png') }); };
    const sinCajas = async (p, donde) => {
      ok(await cuenta(p, '#corrections-body textarea') === 0, donde + ': no hay cajas de texto de comentario');
      ok(await cuenta(p, '.rv-submit-comment-btn, .rv-submit-reply-btn, .rv-reply-btn, .rv-resolve-btn') === 0, donde + ': no hay Guardar comentario / Responder / Marcar resuelto');
    };

    // ---- Revision cerrada con comentarios (DRP) ----
    let p = await abrir(drp, 'FRS');
    ok(!(await visible(p, '#btn-load-doc')) && !(await visible(p, '#visual-editor-cancel')) && !(await visible(p, '#visual-editor-save')) && !(await visible(p, '#btn-download-doc')), 'cerrada: sin Cargar / Descargar / Descartar / Guardar cambios');
    ok(await cuenta(p, '#visual-editor-body *') === 0, 'cerrada: no se armo el editor por secciones');
    ok(!(await visible(p, '#visual-editor-wrap')) && !(await visible(p, '#outline-body')), 'cerrada: ni editor ni Estructura a la vista');
    ok(await visible(p, '#pdf-iframe') && /^blob:/.test(await p.evaluate(() => document.getElementById('pdf-iframe').src)), 'cerrada: la previsualizacion del documento carga');
    ok(/Revisión cerrada/.test(await p.evaluate(() => document.getElementById('btn-close-review').textContent)), 'cerrada: «Revisión cerrada» en la barra');
    const btn = await p.evaluate(() => document.getElementById('btn-toggle-comments').textContent);
    ok(/Comentarios de la revisión \(2\)/.test(btn), 'cerrada: el boton dice «Comentarios de la revisión (2)» (' + btn + ')');
    await cap(p, '1-cerrada-con-comentarios-vista-documento');
    await p.click('#btn-toggle-comments'); await esperar(300);
    const lista = await p.evaluate(() => document.getElementById('corrections-body').textContent);
    ok(/Falta precisar el proposito/.test(lista) && /Alcance incompleto/.test(lista), 'cerrada: los comentarios previos se ven en solo lectura');
    await sinCajas(p, 'cerrada (comentarios)');
    await cap(p, '2-cerrada-con-comentarios-lista');
    await p.click('#btn-toggle-comments'); await esperar(300);
    ok(await visible(p, '#pdf-iframe'), 'cerrada: se vuelve a la previsualizacion');
    // intento directo contra la API desde la propia pagina: el servidor lo rechaza
    const directo = await p.evaluate(async (u) => { const r = await fetch(u, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ content: 'colado' }) }); return r.status; }, `/projects/${PID}/documents/FRS/sections/sec-0/comments`);
    ok(directo === 409, 'cerrada: el servidor rechaza un comentario directo (409, fue ' + directo + ')');
    ok(p.errores.length === 0, 'cerrada: sin errores de pagina ' + p.errores.join(' | '));
    await p.close();

    // ---- Revision cerrada vista por un cliente ----
    p = await abrir(beto, 'FRS');
    await sinCajas(p, 'cerrada (cliente)');
    ok(!(await visible(p, '#visual-editor-wrap')), 'cerrada (cliente): sin editor');
    await p.close();

    // ---- Revision cerrada sin comentarios ----
    p = await abrir(drp, 'VP');
    ok(!(await visible(p, '#btn-toggle-comments')), 'cerrada sin comentarios: no hay boton ni panel de comentarios');
    ok(await visible(p, '#pdf-iframe'), 'cerrada sin comentarios: la previsualizacion carga');
    await sinCajas(p, 'cerrada sin comentarios');
    await cap(p, '3-cerrada-sin-comentarios');
    await p.close();

    // ---- Quien ya firmo, con la ronda abierta ----
    p = await abrir(ana, 'URS');
    ok(/Ya firmaste la revisión/.test(await p.evaluate(() => document.getElementById('btn-sign-review').textContent)), 'firmante: «Ya firmaste la revisión» en la barra');
    await p.click('#btn-toggle-comments'); await esperar(300);
    const txt = await p.evaluate(() => document.getElementById('corrections-body').textContent);
    ok(/Ya firmaste la revisión: no se pueden agregar comentarios/.test(txt), 'firmante: aviso corto en el panel de comentarios');
    ok(/Observacion de beto/.test(txt), 'firmante: ve los comentarios existentes');
    await sinCajas(p, 'firmante');
    await cap(p, '4-firmante-ronda-abierta-comentarios');
    await p.click('#btn-toggle-comments'); await esperar(300);
    await cap(p, '5-firmante-ronda-abierta-documento');
    ok(await cuenta(p, '#visual-editor-body .ve-section') > 0 && !(await visible(p, '#visual-editor-save')) && !(await visible(p, '#btn-load-doc')), 'firmante: ve el documento sin poder editarlo');
    await p.close();

    // ---- Vista abierta normal (beto no firmo) ----
    p = await abrir(beto, 'URS');
    ok(/💬 Comentarios$/.test(await p.evaluate(() => document.getElementById('btn-toggle-comments').textContent.trim())) && /Estructura/.test(await p.evaluate(() => document.body.textContent)) && await visible(p, '#visual-editor-body'), 'abierta: Estructura, editor y boton «Comentarios» como siempre');
    await p.click('#btn-toggle-comments'); await esperar(300);
    ok(await cuenta(p, '#corrections-body textarea.rv-corr-textarea') === 2 && await cuenta(p, '.rv-submit-comment-btn') === 2, 'abierta: una caja y «Guardar comentario» por seccion');
    await p.fill('#corrections-body textarea.rv-corr-textarea >> nth=1', 'comentario nuevo de beto');
    await p.click('.rv-submit-comment-btn >> nth=1'); await esperar(1200);
    ok(/comentario nuevo de beto/.test(await p.evaluate(() => document.getElementById('corrections-body').textContent)), 'abierta: guardar un comentario funciona');
    await cap(p, '6-abierta-normal-comentarios');
    await p.close();
    p = await abrir(drp, 'URS');
    ok(await visible(p, '#btn-download-doc'), 'abierta (DRP): Descargar visible');
    await cap(p, '7-abierta-normal-drp');
    await p.close();

    // ---- Reabrir: todo vuelve ----
    ok((await sup.api('POST', `${D('FRS')}/reopen`, { reason: 'prueba de reapertura' })).status === 200, 'FRS reabierto');
    p = await abrir(beto, 'FRS');
    await p.click('#btn-toggle-comments'); await esperar(300);
    ok(await cuenta(p, '#corrections-body textarea.rv-corr-textarea') === 2, 'reabierta: vuelven las cajas de comentario');
    await p.close();

    // ---- Panel ----
    const dash = await sup.ctx.newPage();
    await dash.goto(base + '/app/dashboard.html', { waitUntil: 'domcontentloaded' });
    await dash.waitForSelector('.rf-project-item', { timeout: 15000 });
    await dash.evaluate(() => { const b = document.getElementById('pending-alert-backdrop'); if (b) b.style.display = 'none'; });
    await dash.click('.rf-project-item');
    await dash.waitForSelector('table.rf-table', { timeout: 15000 });
    await esperar(600);
    const enlaces = await dash.evaluate(() => Array.from(document.querySelectorAll('table.rf-table tbody tr')).map(tr => tr.cells[1].textContent.trim() + '|' + (Array.from(tr.querySelectorAll('a[href^="review.html"]')).map(a => a.textContent.trim()).join(','))));
    console.log('  enlaces del panel:', JSON.stringify(enlaces));
    ok(enlaces.some(e => /VP/.test(e) && /Ver documento/.test(e)), 'panel: documento con revision cerrada dice «Ver documento»');
    ok(enlaces.some(e => /URS/.test(e) && /Revisar/.test(e)) && enlaces.some(e => /FRS/.test(e) && /Revisar/.test(e)), 'panel: documentos abiertos siguen diciendo «Revisar»');
    await cap(dash, '8-panel');
  } catch (e) { console.log('ERROR', e.stack || e.message); fallos++; }
  finally {
    try { if (browser) await browser.close(); } catch (_) {}
    try { execFileSync('taskkill', ['/PID', String(srv.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) { try { srv.kill(); } catch (__) {} }
  }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
