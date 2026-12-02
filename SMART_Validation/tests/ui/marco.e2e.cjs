// Prueba e2e del marco nuevo (app.html) con base aislada en un puerto libre; el servidor se detiene siempre al terminar.
const { spawn, execFileSync } = require('child_process');
const http = require('http');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');
const { chromium } = require('C:/Users/fjbon/OneDrive/Escritorio/SMART Validation/node_modules/@playwright/test');

const SRV = path.resolve(__dirname, '..', '..');
const PY = process.env.SV_PYTHON || 'C:/Users/fjbon/OneDrive/Escritorio/SMART Validation/SMART_Validation/.venv/Scripts/python.exe';
const libre = () => new Promise(r => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

async function crearProyecto(base, datos) {
  const r = await fetch(base + '/api/projects', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(datos) });
  const j = await r.json();
  if (!j.ok) throw new Error('no se pudo crear ' + datos.name + ': ' + JSON.stringify(j));
  // La pagina clasica solo puede abrir un proyecto que tenga snapshot en el servidor.
  const snap = { version: '3.0', systemInfo: { systemName: datos.system_name || '', gampCategory: datos.gamp_category || '', cliente: datos.cliente || '' },
    protocols: [], groups: [], tests: [], projectData: {}, packageDocs: [] };
  const s = await fetch(base + '/api/projects/' + j.id + '/snapshot', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ snapshot: snap, projectName: datos.name, baseRev: 0 }) });
  if (!s.ok) throw new Error('snapshot ' + s.status);
  return j.id;
}

(async () => {
  const port = await libre();
  if (port === 11294) throw new Error('puerto prohibido');
  const base0 = process.env.SV_TMP_BASE || os.tmpdir();
  fs.mkdirSync(base0, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(base0, 'sv_marco_'));
  // Firmas simulado (servidor HTTP minimo): el estado de aprobacion se pregunta a Firmas, nunca se lee de la base local.
  const CLAVE = 'clave-puente-' + Math.random().toString(16).slice(2);
  const firmas = { modo: 'ok', docs: {} };    // docs: id de proyecto -> documentos que "devuelve" Firmas
  const sellado = (t) => ({ doc_type: t, status: 'locked', locked: true, review_closed: true, approval_round: 'sealed', sealed_at: '2026-12-02T15:04:05+00:00', json_hash: 'a'.repeat(64), signers_total: 2, signers_signed: 2 });
  const enRevision = (t) => ({ doc_type: t, status: 'in_review', locked: false, review_closed: false, approval_round: null, sealed_at: null, json_hash: null, signers_total: 0, signers_signed: 0 });
  const firmasSrv = http.createServer((req, res) => {
    const m = /^\/bridge\/projects\/([^/]+)\/documents-status$/.exec(req.url);
    if (req.headers['x-bridge-key'] !== CLAVE || !m) { res.writeHead(401, { 'Content-Type': 'application/json' }); return res.end('{"detail":"no"}'); }
    if (firmas.modo === 'caido') { res.writeHead(503, { 'Content-Type': 'application/json' }); return res.end('{"detail":"caido"}'); }
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ ok: true, documents: firmas.docs[decodeURIComponent(m[1])] || [] }));
  });
  await new Promise((r) => firmasSrv.listen(0, '127.0.0.1', r));
  const env = { ...process.env, ALLOW_NO_AUTH: 'true', DB_PATH: path.join(tmp, 't.db'), DATA_DIR: tmp,
    DATABASE_URL: '', FIRMAS_BASE_URL: 'http://127.0.0.1:' + firmasSrv.address().port, BRIDGE_API_KEY: CLAVE, FIRMA_STATUS_TTL_S: '1', FIRMA_STATUS_TTL_FALLO_S: '1', PORT: String(port) };
  delete env.AUTH_SECRET_KEY;
  const log = fs.openSync(path.join(tmp, 'server.log'), 'w');
  const srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    let arriba = false;
    for (let i = 0; i < 80; i++) { try { if ((await fetch(base + '/health')).ok) { arriba = true; break; } } catch (_) {} await esperar(300); }
    ok(arriba, 'servidor aislado arriba en ' + port);
    const idSeguro = await crearProyecto(base, { name: 'Control de calidad Emara', system_name: 'EMQC-001', cliente: 'Emara', gamp_category: '4' });
    const idXss = await crearProyecto(base, { name: '<img src=x onerror="window.__xss=1">', system_name: 'XSS-001', cliente: '<b>Cliente</b>', gamp_category: '3' });
    // Documentos del ciclo para la columna Avance: se crean por la API. Lo aprobado lo dice Firmas (HLRA y VP sellados);
    // en la base local URS figura "approved" a proposito: sin Firmas que lo afirme NO debe contar como aprobado.
    for (const t of ['HLRA', 'VP', 'URS', 'EVRA']) {
      const r = await fetch(base + '/api/projects/' + idSeguro + '/documents/' + t, { method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status: 'draft', content: { type: t } }) });
      if (!r.ok) throw new Error('PUT ' + t + ' ' + r.status);
    }
    execFileSync(PY, ['-c', 'import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute("UPDATE documents SET status=\'approved\' WHERE project_id=? AND doc_type IN (\'URS\')", (sys.argv[2],)); c.commit(); c.close()', path.join(tmp, 't.db'), idSeguro]);
    firmas.docs[idSeguro] = [sellado('HLRA'), sellado('VP'), enRevision('URS')];
    browser = await chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const p = await ctx.newPage();
    const errores = [];
    p.on('pageerror', e => errores.push(String(e)));

    // (a)
    await p.goto(base + '/', { waitUntil: 'domcontentloaded' });
    await p.waitForSelector('h1', { timeout: 10000 });
    ok((await p.locator('h1').first().innerText()) === 'Proyectos', '(a) h1 "Proyectos"');
    ok(await p.locator('iframe').count() === 0, '(a) sin iframe en el DOM');
    ok(!/null|undefined/.test(await p.locator('#sv-contenido').innerText()), '(a) la pantalla no muestra "null" ni "undefined"');
    ok(await p.locator('nav[aria-label="Navegación principal"]').isVisible(), '(a) navegacion principal visible');

    // (b)
    await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 10000 });
    ok(await p.locator('table.sv-tabla tbody tr').count() === 2, '(b) la tabla lista 2 proyectos');
    await esperar(300);
    ok(await p.evaluate(() => window.__xss === undefined), '(b) window.__xss indefinido (HTML del nombre no se ejecuta)');
    ok((await p.locator('table.sv-tabla').innerText()).includes('<img src=x'), '(b) el nombre con HTML se ve como texto');
    ok(await p.locator('table.sv-tabla img').count() === 0, '(b) ningun <img> dentro de la tabla');
    // Avance del ciclo y acceso. La tabla se pinta primero y el estado de Firmas llega despues, fila por fila.
    await p.waitForFunction(() => /2 de 4 documentos aprobados/.test(document.querySelector('table.sv-tabla').innerText), null, { timeout: 10000 });
    const cabeceras = (await p.locator('table.sv-tabla thead th').allInnerTexts()).map(s => s.trim());
    ok(cabeceras.join('|').toLowerCase() === 'proyecto|cliente|gamp|avance|estado|acceso|última actividad', '(avance) columnas: ' + cabeceras.join('|'));
    const filaAv = p.locator('table.sv-tabla tbody tr', { hasText: 'Control de calidad' });
    const etiqueta = await filaAv.locator('[role="img"]').getAttribute('aria-label');
    ok(etiqueta === 'Avance del ciclo: Planificación completa, Requisitos y riesgo en curso, IQ pendiente, OQ y PQ pendiente, Cierre pendiente. 2 de 4 documentos aprobados.', '(avance) aria-label en palabras: ' + etiqueta);
    ok((await filaAv.locator('.sv-etapas__texto').innerText()).trim() === '2 de 4 documentos aprobados', '(avance) texto bajo la barra');
    ok(await filaAv.locator('.sv-etapas__seg--completa').count() === 1 && await filaAv.locator('.sv-etapas__seg--en-curso').count() === 1 && await filaAv.locator('.sv-etapas__seg').count() === 5, '(avance) 5 segmentos: 1 completa, 1 en curso');
    const filaSin = p.locator('table.sv-tabla tbody tr', { hasText: 'XSS-001' });
    ok((await filaSin.locator('.sv-etapas__texto').innerText()).trim() === 'Sin documentos', '(avance) proyecto sin documentos: "Sin documentos"');
    ok(/Cierre pendiente\. Sin documentos\.$/.test(await filaSin.locator('[role="img"]').getAttribute('aria-label')), '(avance) aria-label de un proyecto sin documentos');
    ok((await filaAv.locator('td').nth(5).innerText()).trim() === 'Solo administradores', '(acceso) sin accesos explicitos: "Solo administradores"');
    ok(await filaAv.locator('.sv-etapas__sin-dato').count() === 0, '(firmas) con Firmas disponible no aparece "Sin dato de Firmas"');
    // URS figura "approved" en la base local pero Firmas lo tiene en revision: no cuenta (2 aprobados, no 3)
    ok((await filaAv.locator('.sv-etapas__texto').innerText()).trim() === '2 de 4 documentos aprobados', '(firmas) el estado local "approved" de URS no cuenta como aprobado');
    // Firmas caido: la tabla sigue usable, no se afirma ninguna aprobacion y se dice por que
    firmas.modo = 'caido';
    await esperar(1300);   // vence el cache (TTL 1 s en esta prueba)
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 10000 });
    await p.waitForFunction(() => document.querySelectorAll('.sv-etapas__sin-dato').length >= 1, null, { timeout: 10000 });
    const filaCaida = p.locator('table.sv-tabla tbody tr', { hasText: 'Control de calidad' });
    ok((await filaCaida.locator('.sv-etapas__texto').innerText()).trim() === '4 documentos generados', '(firmas caido) texto "4 documentos generados", sin "aprobados"');
    ok((await filaCaida.locator('.sv-etapas__sin-dato').innerText()).trim() === 'Sin dato de Firmas', '(firmas caido) "Sin dato de Firmas" bajo la barra');
    ok(/Sin dato de Firmas\.$/.test(await filaCaida.locator('[role="img"]').getAttribute('aria-label')), '(firmas caido) aria-label de la barra lo dice');
    ok(await filaCaida.locator('.sv-etapas__seg--completa').count() === 0, '(firmas caido) ninguna etapa figura completa');
    await p.fill('input[type=search]', 'emqc');
    ok(await p.locator('table.sv-tabla tbody tr').count() === 1, '(firmas caido) la tabla sigue usable: el filtro funciona');
    await p.fill('input[type=search]', '');
    ok(await p.locator('table.sv-tabla tbody tr', { hasText: 'Control de calidad' }).locator('.sv-etapas__sin-dato').count() === 1, '(firmas caido) tras filtrar sigue el aviso');
    firmas.modo = 'ok';
    await esperar(1300);
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => /2 de 4 documentos aprobados/.test(document.querySelector('table.sv-tabla') ? document.querySelector('table.sv-tabla').innerText : ''), null, { timeout: 10000 });
    ok(true, '(firmas) al volver Firmas se recupera "2 de 4 documentos aprobados"');
    await p.fill('input[type=search]', 'emqc');
    ok(await p.locator('table.sv-tabla tbody tr').count() === 1, '(b) el filtro de texto reduce a 1 fila');
    await p.fill('input[type=search]', '');
    ok(/^\d{2}\/\d{2}\/\d{4} \d{2}:\d{2}$/.test((await p.locator('table.sv-tabla tbody tr').first().locator('td').last().innerText()).trim()), '(b) fecha dd/mm/aaaa hh:mm');

    // (c)
    await p.locator('table.sv-tabla tbody tr', { hasText: 'Emara' }).first().locator('td').nth(1).click();
    await p.waitForFunction((id) => location.hash === '#proyecto/' + id + '/ejecucion', idSeguro, { timeout: 5000 });
    ok(true, '(c) hash #proyecto/<id>/ejecucion');
    await p.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
    ok(await p.locator('iframe').count() === 1, '(c) exactamente un iframe');
    const marco = p.frames().find(f => f !== p.mainFrame());
    ok(await marco.evaluate(() => window.SVLegacy.activeProjectId()) === idSeguro, '(c) activeProjectId() es el proyecto elegido');
    ok(await p.locator('iframe').isVisible(), '(c) el iframe esta visible cuando termina de abrir');
    await p.waitForSelector('.sv-barra-acciones button', { timeout: 5000 });
    ok(await p.locator('.sv-barra-acciones > button').count() === 8, '(c) ejecucion muestra 8 acciones visibles');
    ok(await p.locator('details.sv-mas summary').isVisible(), '(c) hay "Mas acciones" para el resto');
    await p.locator('details.sv-mas summary').click();
    ok(await p.locator('details.sv-mas .sv-mas__panel button').first().isVisible(), '(c) el panel de mas acciones se despliega');
    await p.keyboard.press('Escape');
    await p.locator('details.sv-mas summary').click();
    // la barra de acciones dispara la accion real de la clasica: "Nuevo protocolo" abre #modalNewProtocol dentro del iframe
    ok(!(await marco.locator('#modalNewProtocol').isVisible()), '(c) antes del clic el modal "Nuevo protocolo" esta cerrado');
    await p.locator('.sv-barra-acciones > button', { hasText: 'Nuevo protocolo' }).click();
    await marco.waitForSelector('#modalNewProtocol', { state: 'visible', timeout: 8000 });
    ok(await marco.locator('#modalNewProtocol').isVisible(), '(c) el boton "Nuevo protocolo" de la barra abre #modalNewProtocol dentro del iframe');
    await marco.evaluate(() => { document.getElementById('modalNewProtocol').classList.remove('active'); });
    ok(await p.locator('h1').innerText() === 'Ejecución', '(c) titulo de la seccion');
    ok(await p.locator('nav a[aria-current="page"]').innerText() === 'Ejecución', '(c) item activo del menu lateral');

    // (d)
    await marco.evaluate(() => { window.__marca = 'viva'; });
    await p.evaluate(() => { location.hash = '#proyecto/' + location.hash.split('/')[1] + '/documentos'; });
    await p.waitForFunction(() => document.querySelector('h1') && document.querySelector('h1').innerText === 'Documentos', null, { timeout: 8000 });
    await p.evaluate(() => { location.hash = '#proyecto/' + location.hash.split('/')[1] + '/ejecucion'; });
    await p.waitForFunction(() => document.querySelector('h1') && document.querySelector('h1').innerText === 'Ejecución', null, { timeout: 8000 });
    await esperar(500);
    ok(await p.locator('iframe').count() === 1, '(d) sigue habiendo un solo iframe');
    ok(await marco.evaluate(() => window.__marca) === 'viva', '(d) el iframe no se recargo al cambiar de seccion');

    // volver a proyectos oculta el iframe sin destruirlo y cambiar de proyecto lo reutiliza
    await p.evaluate(() => { location.hash = '#proyectos'; });
    await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 8000 });
    ok(await p.locator('iframe').count() === 1 && !(await p.locator('iframe').isVisible()), '(d) en Proyectos el iframe queda oculto, no destruido');
    await p.locator('table.sv-tabla tbody tr', { hasText: 'XSS-001' }).locator('td').nth(1).click();
    await p.waitForFunction((id) => location.hash === '#proyecto/' + id + '/ejecucion', idXss, { timeout: 5000 });
    await p.waitForFunction((id) => { const f = document.querySelector('iframe'); try { return f.contentWindow.SVLegacy.activeProjectId() === id; } catch (_) { return false; } }, idXss, { timeout: 40000 });
    await p.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
    ok(await p.locator('iframe').count() === 1, '(d) cambiar de proyecto reutiliza el iframe (sigue habiendo uno)');
    ok(await p.evaluate(() => window.__xss === undefined), '(d) window.__xss sigue indefinido en el marco');
    ok((await p.locator('nav .sv-nav__proyecto-nombre').innerText()).includes('<img src=x'), '(d) nombre del proyecto en el menu como texto');

    // Nuevo proyecto
    await p.evaluate(() => { location.hash = '#proyectos'; });
    await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 8000 });
    await p.getByRole('button', { name: 'Nuevo proyecto' }).first().click();
    await p.waitForFunction(() => location.hash === '#proyectos/gestionar', null, { timeout: 5000 });
    await p.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
    const marco2 = p.frames().find(f => f !== p.mainFrame());
    await marco2.waitForSelector('#modalProyectos', { state: 'visible', timeout: 10000 });
    ok(await marco2.locator('#modalProyectos').isVisible(), '(d) "Nuevo proyecto" abre #modalProyectos en la clasica');

    // (h) la clasica cambia de proyecto por su cuenta: el marco la sigue
    const idOtro = idXss;
    const h = await ctx.newPage();
    await h.goto(base + '/#proyectos/gestionar', { waitUntil: 'domcontentloaded' });
    await h.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
    await h.locator('iframe').waitFor({ state: 'visible', timeout: 10000 });
    const marcoH = h.frames().find(x => x !== h.mainFrame());
    const antes = await marcoH.evaluate(() => window.SVLegacy.activeProjectId());
    const destino = antes === idOtro ? idSeguro : idOtro;
    ok(await h.locator('.sv-aviso--error').count() === 0, '(h) en #proyectos/gestionar no hay aviso de error');
    await marcoH.evaluate((id) => { window.SVLegacy.switchProject(id); }, destino);
    await h.waitForFunction((id) => location.hash === '#proyecto/' + id + '/ejecucion', destino, { timeout: 40000 });
    ok(true, '(h) el hash del marco pasa a #proyecto/<otro id>/ejecucion');
    await h.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
    const nombreDestino = destino === idOtro ? '<img src=x onerror="window.__xss=1">' : 'Control de calidad Emara';
    await h.waitForFunction((n) => { const e = document.querySelector('nav .sv-nav__proyecto-nombre'); return e && e.innerText === n; }, nombreDestino, { timeout: 10000 });
    ok(true, '(h) el menu lateral muestra "' + nombreDestino + '"');
    ok(await h.locator('iframe').count() === 1, '(h) sigue habiendo un solo iframe');
    // y sin bucle: el hash queda estable
    await esperar(1500);
    ok(await h.evaluate(() => location.hash) === '#proyecto/' + destino + '/ejecucion', '(h) el hash queda estable (sin bucle)');
    // recarga propia de la clasica con el mismo proyecto: muestra "Abriendo…" y vuelve
    const marcoH2 = h.frames().find(x => x !== h.mainFrame());
    await marcoH2.evaluate(() => { setTimeout(() => location.reload(), 50); });
    await h.waitForSelector('#sv-clasica[data-estado="cargando"]', { timeout: 10000 });
    ok(await h.locator('.sv-abriendo').isVisible(), '(h) mientras la clasica recarga se ve "Abriendo…"');
    await h.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
    ok(await h.evaluate(() => location.hash) === '#proyecto/' + destino + '/ejecucion', '(h) tras la recarga el hash no cambia');

    // (e)
    const e = await ctx.newPage();
    await e.goto(base + '/#proyecto/no-existe/ejecucion', { waitUntil: 'domcontentloaded' });
    await e.waitForFunction(() => location.hash === '#proyectos', null, { timeout: 15000 });
    ok(true, '(e) id inexistente termina en #proyectos');
    await e.waitForSelector('.sv-aviso--error', { timeout: 5000 });
    ok(await e.locator('.sv-aviso--error').first().isVisible(), '(e) aviso de error visible');
    ok(/No existe o no tenés acceso/.test(await e.locator('.sv-aviso--error').first().innerText()), '(e) aviso "No existe o no tenés acceso"');
    ok(await e.locator('iframe').count() === 0, '(e) no queda iframe en blanco');

    // (f)
    const f = await ctx.newPage();
    await f.route('**/api/projects', r => r.fulfill({ status: 500, contentType: 'application/json', body: '{"ok":false,"error":"falla simulada"}' }));
    await f.goto(base + '/#proyectos', { waitUntil: 'domcontentloaded' });
    await f.getByRole('button', { name: 'Reintentar' }).waitFor({ timeout: 10000 });
    ok(await f.getByRole('button', { name: 'Reintentar' }).isVisible(), '(f) GET /api/projects 500: se ve "Reintentar"');
    await f.unroute('**/api/projects');
    await f.getByRole('button', { name: 'Reintentar' }).click();
    await f.waitForSelector('table.sv-tabla tbody tr', { timeout: 8000 });
    ok(await f.locator('table.sv-tabla tbody tr').count() === 2, '(f) tras Reintentar se listan los proyectos');

    // sesion vencida
    const s = await ctx.newPage();
    await s.route('**/auth/session', r => r.fulfill({ status: 401, contentType: 'application/json', body: '{"ok":false}' }));
    await s.goto(base + '/', { waitUntil: 'domcontentloaded' });
    await s.waitForURL('**/login.html', { timeout: 8000 }).catch(() => {});
    ok(/\/login\.html$/.test(new URL(s.url()).pathname), '(sesion) 401 en /auth/session lleva a /login.html');

    // estado vacio no aplica (hay datos); responsive
    const m = await ctx.newPage();
    await m.setViewportSize({ width: 800, height: 700 });
    await m.goto(base + '/#proyectos', { waitUntil: 'domcontentloaded' });
    await m.waitForSelector('table.sv-tabla tbody tr', { timeout: 10000 });
    ok(await m.locator('#sv-menu').isVisible(), '(responsive) boton de menu visible bajo 900px');
    ok(!(await m.locator('#sv-nav').isVisible()), '(responsive) la navegacion lateral esta colapsada');
    await m.locator('#sv-menu').click();
    ok(await m.locator('#sv-nav').isVisible(), '(responsive) el boton abre la navegacion');
    ok(await m.locator('#sv-menu').getAttribute('aria-expanded') === 'true', '(responsive) aria-expanded=true');
    await m.setViewportSize({ width: 1440, height: 900 });
    ok(!(await m.locator('#sv-menu').isVisible()), '(responsive) con ancho de escritorio no hay boton de menu');


    // ---- Correcciones de la revision ----
    const sinSnapshot = await (async () => {
      const r = await fetch(base + '/api/projects', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: 'Sin snapshot', system_name: 'NOSNAP-1', cliente: 'X', gamp_category: '4' }) });
      return (await r.json()).id;
    })();
    const stubLogin = (pg) => pg.route('**/login.html', r => r.fulfill({ contentType: 'text/html', body: '<!doctype html><title>login</title><p>login</p>' }));
    const marcoDe = (pg) => pg.frames().find(f => f !== pg.mainFrame());

    // (5) proyecto que existe en la API pero no se puede abrir, con el iframe ya creado
    const n = await ctx.newPage();
    await n.goto(base + '/#proyecto/' + idSeguro + '/ejecucion', { waitUntil: 'domcontentloaded' });
    await n.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
    ok(await n.locator('iframe').isVisible(), '(5) con el iframe ya creado y visible');
    await n.evaluate((id) => { location.hash = '#proyecto/' + id + '/ejecucion'; }, sinSnapshot);
    await n.waitForFunction(() => location.hash === '#proyectos', null, { timeout: 100000 });
    await n.waitForSelector('.sv-aviso--error', { timeout: 10000 });
    ok(await n.locator('.sv-aviso--error').first().isVisible(), '(5) proyecto sin snapshot: aviso visible');
    ok(await n.locator('iframe').count() === 1 && !(await n.locator('iframe').isVisible()), '(5) vuelve a #proyectos con el iframe oculto');

    // (7) error de red/5xx al abrir un proyecto: mensaje de conexion con Reintentar y no se expulsa
    const r5 = await ctx.newPage();
    await r5.route('**/api/projects/' + idSeguro, r => r.fulfill({ status: 500, contentType: 'application/json', body: '{"ok":false,"error":"caida simulada"}' }));
    await r5.goto(base + '/#proyecto/' + idSeguro + '/ejecucion', { waitUntil: 'domcontentloaded' });
    await r5.getByRole('button', { name: 'Reintentar' }).waitFor({ timeout: 10000 });
    ok(/No se pudo conectar con el servidor/.test(await r5.locator('.sv-aviso--error').innerText()), '(7) 5xx: "No se pudo conectar con el servidor"');
    ok(await r5.evaluate(() => location.hash) === '#proyecto/' + idSeguro + '/ejecucion', '(7) 5xx: no expulsa al usuario (el hash no cambia)');
    await r5.unroute('**/api/projects/' + idSeguro);
    await r5.getByRole('button', { name: 'Reintentar' }).click();
    await r5.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
    ok(await r5.locator('h1').innerText() === 'Ejecución', '(7) tras Reintentar abre la seccion');

    // (7) apertura lenta: pasados 8 s cambia el texto
    const lento = await ctx.newPage();
    await lento.route('**/index.html*', async r => { await esperar(9500); await r.continue(); });
    await lento.goto(base + '/#proyecto/' + idSeguro + '/ejecucion', { waitUntil: 'domcontentloaded' });
    await lento.waitForSelector('.sv-abriendo', { state: 'attached', timeout: 10000 });
    ok((await lento.locator('.sv-abriendo').textContent()).trim() === 'Abriendo…', '(7) al empezar el texto es "Abriendo…"');
    await lento.waitForFunction(() => /pueden tardar/.test(document.querySelector('.sv-abriendo').textContent), null, { timeout: 12000 });
    ok(/los proyectos grandes pueden tardar/.test(await lento.locator('.sv-abriendo').textContent()), '(7) pasados 8 s: "Abriendo… los proyectos grandes pueden tardar"');
    await lento.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 60000 });
    ok(!(await lento.locator('.sv-abriendo').isVisible()), '(7) al abrir, el texto de espera desaparece');
    await lento.close();

    // (6) barra deshabilitada mientras carga, y ejecutar() espera a que este lista
    const b = await ctx.newPage();
    await b.goto(base + '/#proyecto/' + idSeguro + '/ejecucion', { waitUntil: 'domcontentloaded' });
    await b.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
    await b.waitForSelector('.sv-barra-acciones > button', { timeout: 5000 });
    ok(await b.locator('.sv-barra-acciones > button').first().isEnabled(), '(6) con la clasica lista los botones estan habilitados');
    await marcoDe(b).evaluate(() => { setTimeout(() => location.reload(), 50); });
    await b.waitForSelector('#sv-clasica[data-estado="cargando"]', { timeout: 10000 });
    ok(await b.locator('.sv-barra-acciones > button').first().isDisabled(), '(6) mientras data-estado="cargando" los botones estan disabled');
    const resultado = await b.evaluate(async () => { const m = await import('/ui/legacy-frame.js'); return m.ejecutar('btnNuevoProtocolo'); });
    ok(resultado === true, '(6) ejecutar() espera a que la clasica este lista y ejecuta la accion');
    await b.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
    ok(await marcoDe(b).locator('#modalNewProtocol').isVisible(), '(6) la accion pedida durante la carga se ejecuto al terminar');
    ok(await b.locator('.sv-barra-acciones > button').first().isEnabled(), '(6) al terminar de cargar los botones vuelven a estar habilitados');

    // (4) proyecto demo (solo local): "Cargar demo" deja el marco en la seccion del demo, sin aviso de error
    const d = await ctx.newPage();
    await d.goto(base + '/#proyecto/' + idSeguro + '/documentos', { waitUntil: 'domcontentloaded' });
    await d.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
    await d.locator('details.sv-mas summary').click();
    await d.getByRole('button', { name: 'Cargar demo DRP-SIS-001' }).click();
    await d.waitForFunction(() => /^#proyecto\/__demo_drp_sis_001__\//.test(location.hash), null, { timeout: 60000 });
    await d.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 60000 });
    await esperar(1500);
    const hashDemo = await d.evaluate(() => location.hash);
    ok(hashDemo === '#proyecto/__demo_drp_sis_001__/ejecucion', '(4) el marco queda en la seccion del demo (' + hashDemo + ')');
    ok(await d.locator('.sv-aviso--error').count() === 0, '(4) sin aviso de error');
    ok(await d.locator('iframe').isVisible(), '(4) el iframe esta visible');
    ok(await d.locator('nav .sv-pildora--neutro').innerText() === 'Solo en este equipo', '(4) la navegacion marca "Solo en este equipo"');
    const nombreDemo = await d.locator('nav .sv-nav__proyecto-nombre').innerText();
    ok(nombreDemo.trim().length > 0 && nombreDemo !== 'Proyecto', '(4) la navegacion muestra un nombre para el demo: "' + nombreDemo + '"');

    // (1) sesion vencida con el iframe abierto: el login se abre en la ventana de arriba
    for (const variante of ['redireccion del servidor', 'solo el marco (login sin frame-buster)']) {
      const v = await ctx.newPage();
      await v.goto(base + '/#proyecto/' + idSeguro + '/ejecucion', { waitUntil: 'domcontentloaded' });
      await v.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
      if (variante !== 'redireccion del servidor') await stubLogin(v);
      await v.route('**/index.html*', r => r.fulfill({ status: 302, headers: { location: '/login.html' } }));
      await marcoDe(v).evaluate(() => { setTimeout(() => location.reload(), 50); });
      await v.waitForURL('**/login.html', { timeout: 15000 }).catch(() => {});
      ok(/\/login\.html$/.test(new URL(v.url()).pathname), '(1) ' + variante + ': la ventana de arriba termina en /login.html (' + v.url() + ')');
      ok(v.frames().length === 1, '(1) ' + variante + ': el login no queda dentro de un iframe');
      await v.close();
    }

    // (2) inactividad (tiempos de prueba solo en 127.0.0.1/localhost)
    const aviso = 2500, cierre = 6000;
    const url = base + '/?sv-test-inactividad=' + aviso + ',' + cierre + '#proyecto/' + idSeguro + '/ejecucion';
    const t = await ctx.newPage();
    await t.goto(base + '/#proyectos', { waitUntil: 'domcontentloaded' });
    await t.waitForSelector('table.sv-tabla', { timeout: 10000 });
    const tp = await t.evaluate(async () => {
      const m = await import('/ui/inactividad.js');
      return [m.tiemposDePrueba('?sv-test-inactividad=1000,2000', 'example.com'), m.tiemposDePrueba('?sv-test-inactividad=1000,2000', '127.0.0.1'), m.tiemposDePrueba('', 'localhost'), m.AVISO_MS, m.CIERRE_MS];
    });
    await t.close();
    ok(tp[0] === null, '(2) el parametro de prueba se ignora fuera de localhost');
    ok(tp[1] && tp[1].avisoMs === 1000 && tp[1].cierreMs === 2000, '(2) el parametro de prueba se acepta en 127.0.0.1');
    ok(tp[2] === null && tp[3] === 540000 && tp[4] === 600000, '(2) sin parametro rigen 9 y 10 minutos');

    // (2a) actividad en el iframe evita el cierre
    const ia = await ctx.newPage();
    const logouts = [];
    ia.on('request', rq => { if (rq.url().endsWith('/auth/logout')) logouts.push(rq.method()); });
    await stubLogin(ia);
    // el iframe avisa como maximo cada 5 s: el aviso de esta prueba debe ser mayor que ese intervalo
    const avisoA = 7000, cierreA = 9500;
    await ia.goto(base + '/?sv-test-inactividad=' + avisoA + ',' + cierreA + '#proyecto/' + idSeguro + '/ejecucion', { waitUntil: 'domcontentloaded' });
    await ia.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
    const caja = await ia.locator('iframe').boundingBox();
    const hasta = Date.now() + cierreA + 3000;
    let paso = 0;
    while (Date.now() < hasta) { await ia.mouse.move(caja.x + 200 + (paso++ % 50), caja.y + 200); await esperar(400); }
    ok(!/login\.html/.test(ia.url()), '(2a) con actividad dentro del iframe la sesion no se cierra');
    ok(await ia.locator('dialog.sv-dialogo[open]').count() === 0, '(2a) y no aparece el aviso');
    ok(logouts.length === 0, '(2a) no hubo POST /auth/logout');

    // (2b) sin actividad: aviso con "Seguir trabajando" y luego cierre
    const ib = await ctx.newPage();
    const logoutsB = [];
    ib.on('request', rq => { if (rq.url().endsWith('/auth/logout')) logoutsB.push(rq.method()); });
    await stubLogin(ib);
    await ib.exposeFunction('__loLocal', () => { logoutsB.push('local'); });
    await ib.goto(url, { waitUntil: 'domcontentloaded' });
    await ib.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
    await marcoDe(ib).evaluate(() => {
      const VS = window.ValidationSuite; const o = VS.auth.logout;
      VS.auth.logout = function () { window.__loLocal(); return o.apply(this, arguments); };
    });
    await ib.locator('dialog.sv-dialogo[open]').waitFor({ timeout: aviso + 4000 });
    ok(/Tu sesión se va a cerrar por inactividad/.test(await ib.locator('dialog.sv-dialogo').innerText()), '(2b) sin actividad aparece el aviso previo en la ventana de arriba');
    ok(await ib.getByRole('button', { name: 'Seguir trabajando' }).isVisible(), '(2b) el aviso tiene "Seguir trabajando"');
    await ib.waitForURL('**/login.html', { timeout: cierre + 4000 });
    ok(/\/login\.html$/.test(new URL(ib.url()).pathname), '(2b) al vencer el tiempo se va a /login.html');
    ok(logoutsB.includes('POST'), '(2b) hace el POST /auth/logout como "Cerrar sesión"');
    ok(logoutsB.includes('local'), '(2b) llama a ValidationSuite.auth.logout() dentro de la clasica');

    // (2c) "Seguir trabajando" reinicia el temporizador
    const ic = await ctx.newPage();
    await stubLogin(ic);
    await ic.goto(base + '/?sv-test-inactividad=' + aviso + ',' + cierre + '#proyectos', { waitUntil: 'domcontentloaded' });
    await ic.locator('dialog.sv-dialogo[open]').waitFor({ timeout: aviso + 4000 });
    await ic.getByRole('button', { name: 'Seguir trabajando' }).click();
    ok(await ic.locator('dialog.sv-dialogo').count() === 0, '(2c) "Seguir trabajando" cierra el aviso');
    await esperar(1500);
    ok(!/login\.html/.test(ic.url()), '(2c) y la sesion sigue abierta');
    await ic.locator('dialog.sv-dialogo[open]').waitFor({ timeout: aviso + 4000 });
    ok(true, '(2c) el temporizador se reinicio: el aviso vuelve a aparecer mas tarde');

    // (8) "Cerrar sesion" del marco
    const lo = await ctx.newPage();
    const eventos = [];
    lo.on('request', rq => { if (rq.url().endsWith('/auth/logout')) eventos.push('POST:' + rq.method()); });
    await stubLogin(lo);
    await lo.exposeFunction('__loLocal', () => { eventos.push('local'); });
    await lo.goto(base + '/#proyecto/' + idSeguro + '/ejecucion', { waitUntil: 'domcontentloaded' });
    await lo.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
    await marcoDe(lo).evaluate(() => {
      const VS = window.ValidationSuite; const o = VS.auth.logout;
      VS.auth.logout = function () { window.__loLocal(); return o.apply(this, arguments); };
    });
    await lo.getByRole('button', { name: 'Cerrar sesión' }).click();
    await lo.waitForURL('**/login.html', { timeout: 10000 });
    ok(eventos.includes('POST:POST') && eventos.includes('local'), '(8) Cerrar sesión hace el POST y limpia la sesión local de la clasica (' + eventos.join(',') + ')');

    // (10) accesibilidad
    const ac = await ctx.newPage();
    await ac.goto(base + '/#proyecto/' + idSeguro + '/ejecucion', { waitUntil: 'domcontentloaded' });
    await ac.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 40000 });
    await ac.waitForSelector('.sv-barra-acciones button', { timeout: 5000 });
    ok(await ac.locator('[role="toolbar"]').count() === 0, '(10) la barra de acciones no usa role="toolbar"');
    await ac.evaluate(() => { document.activeElement && document.activeElement.blur(); });
    await ac.keyboard.press('Tab');
    ok(await ac.evaluate(() => document.activeElement.id) === 'sv-saltar', '(10) el primer Tab llega a "Saltar al contenido"');
    const caja2 = await ac.locator('#sv-saltar').boundingBox();
    ok(caja2 && caja2.y >= 0, '(10) el enlace "Saltar al contenido" se ve al enfocarlo');
    const hashAntes = await ac.evaluate(() => location.hash);
    await ac.keyboard.press('Enter');
    ok(await ac.evaluate(() => document.activeElement.id) === 'sv-contenido', '(10) Enter lleva el foco a #sv-contenido');
    ok(await ac.evaluate(() => location.hash) === hashAntes, '(10) y no cambia la ruta (hash)');
    await ac.setViewportSize({ width: 800, height: 700 });
    await ac.locator('#sv-menu').click();
    ok(await ac.evaluate(() => document.activeElement.tagName === 'A' && document.activeElement.closest('nav') !== null), '(10) al abrir el menu movil el foco va al primer enlace de la navegacion');
    await ac.keyboard.press('Escape');
    ok(await ac.locator('#sv-menu').getAttribute('aria-expanded') === 'false' && !(await ac.locator('#sv-nav').isVisible()), '(10) Escape cierra el menu movil');
    ok(await ac.evaluate(() => document.activeElement.id) === 'sv-menu', '(10) y devuelve el foco al boton de menu');

    // (g)
    const archivos = ['app.html', ...['shell.css', 'shell.js', 'router.js', 'api.js', 'legacy-frame.js', 'dom.js', 'secciones.js', 'inactividad.js', 'ciclo.js',
      'screens/proyectos.js', 'screens/seccion-clasica.js'].map(a => 'ui/' + a)];
    const prohibidos = ['style="', ' onclick=', 'alert(', 'confirm(', 'prompt(', 'innerHTML'];
    for (const a of archivos) {
      const t = fs.readFileSync(path.join(SRV, a), 'utf8');
      const hallados = prohibidos.filter(x => t.includes(x));
      ok(hallados.length === 0, '(g) ' + a + ' sin ' + (hallados.join(' ') || 'construcciones prohibidas'));
    }
    const colores = /#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(/;
    for (const a of ['ui/shell.css', 'app.html']) {
      ok(!colores.test(fs.readFileSync(path.join(SRV, a), 'utf8')), '(g) ' + a + ' sin colores literales');
    }
    ok(errores.length === 0, 'sin errores de JavaScript en la pagina principal' + (errores.length ? ': ' + errores.join(' | ') : ''));
  } catch (e) {
    console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    try { firmasSrv.close(); } catch (_) {}
    try { execFileSync('taskkill', ['/PID', String(srv.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (_) { try { srv.kill(); } catch (__) {} }
    await esperar(500);
    let sigue = false; try { sigue = (await fetch(base + '/health')).ok; } catch (_) {}
    ok(!sigue, 'servidor detenido (puerto ' + port + ' sin escucha)');
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
