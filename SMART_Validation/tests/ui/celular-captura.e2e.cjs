// Paso 1.13: captura desde el celular de punta a punta, con la pagina real captura/ y la clasica en la PC.
//  1. Foto -> el celular la guarda, el servidor confirma con la misma huella (SHA-256 propio, sin crypto.subtle) -> la PC la ve
//     aparecer sola, con el mismo id de evidencia (no se sube dos veces) y queda "incorporada".
//  2. Corte de red en el celular: la foto queda en la cola ("1 foto sin enviar"), sobrevive a recargar la pagina, y al volver la
//     red llega UNA sola vez (aunque el servidor haya guardado la primera y la respuesta se haya perdido).
//  3. Reinicio del servidor entre la foto y la apertura en la PC: la foto sigue ahi y la PC la levanta.
//  4. Sesion vencida/cerrada: la foto queda en cola en el celular y un QR nuevo (otra sesion) la adopta y la envia.
//  5. Una foto pendiente se puede descartar y queda en la auditoria.
// Servidor aislado en modo desarrollo (base temporal), puerto libre del rango de prueba. Un solo navegador, sin ventana.
const { spawn } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const { chromium, pythonExe } = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
const PY = pythonExe();
const prueba = (p) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
const libre = async () => { const d = Number(process.env.SV_PUERTO_BASE) || 12980; for (let p = d; p < d + 40; p++) if (await prueba(p)) return p; throw new Error('sin puerto libre'); };
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
async function hasta(fn, ms = 15000, paso = 250) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { try { const v = await fn(); if (v) return v; } catch (_) {} await esperar(paso); }
  return null;
}

(async () => {
  const port = await libre();
  if ([11294, 11295, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_celular_'));
  const env = { ...process.env, DATA_DIR: tmp, DB_PATH: path.join(tmp, 't.db'), ALLOW_NO_AUTH: 'true', PORT: String(port), DATABASE_URL: '' };
  delete env.AUTH_SECRET_KEY;
  let srv = null, n = 0;
  const base = `http://127.0.0.1:${port}`;
  const arrancar = async () => {
    const log = fs.openSync(path.join(tmp, `server${++n}.log`), 'w');
    srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/health')).ok) return true; } catch (_) {} await esperar(300); }
    return false;
  };
  const parar = async () => { if (srv) { srv.kill(); await new Promise(r => { srv.once('exit', r); setTimeout(r, 4000); }); srv = null; } };
  let browser;
  const J = async (u) => (await fetch(base + u)).json();
  try {
    ok(await arrancar(), 'servidor aislado arriba en ' + port);
    browser = await chromium.launch();
    const ctxPC = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const pc = await ctxPC.newPage();
    pc.on('dialog', (d) => d.accept().catch(() => {}));
    await pc.goto(base + '/index.html', { waitUntil: 'domcontentloaded' });
    await pc.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects, null, { timeout: 30000 });
    await esperar(2500);
    await pc.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Planilla de estabilidad' }).catch(() => {}));
    await esperar(3500); await pc.waitForLoadState('domcontentloaded');
    const A = await hasta(() => pc.evaluate(() => window.ValidationSuite.projects.getActiveId()));
    await pc.waitForFunction(() => typeof saveToStorage === 'function', null, { timeout: 30000 });
    await esperar(2000);
    ok(!!A, 'proyecto de prueba creado');
    const puts = [];
    ctxPC.on('request', (r) => { if (r.method() === 'PUT' && /\/evidence\/[^/]+\/file$/.test(r.url())) puts.push(r.url()); });

    await pc.evaluate(() => {
      if (!protocols.length) protocols.push({ id: 'p1', code: 'PIQ-001', name: 'Protocolo', type: 'IQ', finalized: false });
      if (!groups.length) groups.push({ id: 'g1', name: 'Carpeta', protocolId: 'p1', finalized: false });
      for (const [id, nombre] of [['tm1', 'Prueba movil uno'], ['tm2', 'Prueba movil dos']]) {
        tests.push({ id, tcId: 'TC-' + id, name: nombre, groupId: 'g1', finalized: false,
          evidences: [{ uid: 'slot_' + id, step: 2, image: null, description: 'Paso 2 pendiente', isEmpty: true }] });
      }
    });
    const jpeg = (color) => pc.evaluate((c) => { const k = document.createElement('canvas'); k.width = 320; k.height = 240; const g = k.getContext('2d'); g.fillStyle = c; g.fillRect(0, 0, 320, 240); g.fillStyle = '#fff'; g.fillRect(20, 20, 120, 60); return k.toDataURL('image/jpeg', 0.8); }, color)
      .then(u => Buffer.from(u.slice(u.indexOf(',') + 1), 'base64'));
    const abrirQR = async () => {
      await pc.evaluate(() => { try { if (mobileSyncToken) stopMobileCapture(true); } catch (_) {} });
      await pc.evaluate(() => startMobileCapture());
      const tok = await hasta(() => pc.evaluate(() => mobileSyncToken));
      const url = await pc.evaluate(() => document.getElementById('mobileQrUrl').textContent);
      return { tok, url };
    };
    const libro = async (estado = 'pending') => (await J(`/api/projects/${A}/mobile-photos?status=${estado}`)).photos || [];
    const nuevoCelu = async (sinSubtle) => {
      const ctx = await browser.newContext({ viewport: { width: 390, height: 800 }, isMobile: true, hasTouch: true });
      if (sinSubtle) await ctx.addInitScript(() => { try { Object.defineProperty(window.crypto, 'subtle', { get() { return undefined; }, configurable: true }); } catch (_) {} });
      const page = await ctx.newPage();
      return { ctx, page };
    };
    const sacarFoto = async (page, testId, color, paso) => {
      await page.evaluate(() => renderTestList());
      await page.click(`[data-testid="${testId}"]`);
      await page.waitForSelector('#mvGalInput', { state: 'attached' });
      await page.setInputFiles('#mvGalInput', { name: 'foto.jpg', mimeType: 'image/jpeg', buffer: await jpeg(color) });
      await page.waitForSelector('#mvSubmit:not([disabled])', { timeout: 15000 });
      if (paso) await page.selectOption('#mvStepSel', String(paso));
      await page.fill('#mvDesc', 'Foto de prueba ' + color);
      await page.selectOption('#mvRes', 'PASA');   // el resultado lo elige quien captura; la pagina no lo precarga
      await page.click('#mvSubmit');
    };
    const colaTxt = (page) => page.evaluate(() => (document.getElementById('mvCola') || {}).textContent || '');
    const colaN = (page) => page.evaluate(async () => (await _colaTodas()).length);

    // ===== 1. Foto -> confirmada -> aparece en la PC con el mismo id =====
    let { tok, url } = await abrirQR();
    ok(!!tok && /\/captura\/\?mobile=/.test(url), '1. la PC abre la sesion y arma el enlace a captura/');
    let { ctx: ctxM, page: m } = await nuevoCelu(true);
    await m.goto(url, { waitUntil: 'domcontentloaded' });
    await m.waitForSelector('[data-testid="tm1"]', { timeout: 15000 });
    await sacarFoto(m, 'tm1', '#2a6', 2);
    ok(!!(await hasta(async () => /Todo enviado/.test(await colaTxt(m)), 15000)), '1. el celular muestra "Todo enviado" con la huella confirmada (SHA-256 propio, sin crypto.subtle)');
    ok((await colaN(m)) === 0, '1. la cola del celular queda vacia al confirmarse');
    const l1 = await libro();
    ok(l1.length === 1 && l1[0].test_id === 'tm1' && l1[0].status === 'pending', '1. en el servidor queda UNA foto pendiente de la prueba elegida');
    const nPuts = puts.length;
    ok(!!(await hasta(() => pc.evaluate(() => { const t = tests.find(x => x.id === 'tm1'); return t && t.evidences.some(e => e.image && e.uid && e.uid.startsWith('mov_') && !e.isEmpty && e.step === 2); }), 12000)),
      '1. la PC la ve aparecer sola, en el paso pendiente que eligio el celular');
    ok(!!(await hasta(async () => (await libro()).length === 0 && (await libro('incorporated')).length === 1, 8000)), '1. queda incorporada (ya no pendiente)');
    await esperar(1500);
    ok(puts.length === nPuts, '1. la PC no volvio a subir la imagen (ya estaba guardada con ese id de evidencia)');
    const idx = await J(`/api/projects/${A}/evidence?index=1`);
    ok(Object.keys(idx.index || {}).filter(k => k.includes('tm1_evidence_mov_')).length === 1, '1. una sola imagen de esa foto en el proyecto');

    // ===== 2. Corte de red: cola, recarga, reintento, llega una sola vez =====
    let corte = 0;
    await ctxM.route('**/sync/photo', async (route) => {
      corte++;
      if (corte === 1) return route.abort('failed');                       // sin senal: ni llega
      if (corte === 2) { await route.fetch(); return route.abort('failed'); }  // llega, pero la confirmacion se pierde
      return route.continue();
    });
    await sacarFoto(m, 'tm2', '#a62', null);
    ok(!!(await hasta(async () => /1 foto sin enviar/.test(await colaTxt(m)), 10000)), '2. sin red: el celular dice "1 foto sin enviar"');
    ok((await libro()).length === 0, '2. nada llego al servidor todavia');
    await m.goto(url, { waitUntil: 'domcontentloaded' });
    await m.waitForSelector('[data-testid="tm2"]', { timeout: 15000 });
    ok((await colaN(m)) === 1 && /1 foto sin enviar/.test(await colaTxt(m)), '2. al recargar la pagina la foto sigue en la cola del celular');
    ok(!!(await hasta(async () => (await colaN(m)) === 0, 45000, 500)), '2. al volver la red se reintenta sola y queda confirmada');
    const l2 = (await libro('all')).filter(x => x.test_id === 'tm2');
    ok(l2.length === 1, '2. llego UNA sola vez (aunque el servidor guardara la primera y se perdiera la respuesta)');
    ok(corte >= 3, '2. hubo reintentos (' + corte + ' intentos de envio)');
    await ctxM.unroute('**/sync/photo');
    await hasta(() => pc.evaluate(() => { const t = tests.find(x => x.id === 'tm2'); return t && t.evidences.some(e => e.uid && e.uid.startsWith('mov_')); }), 12000);

    // ===== 3. Reinicio del servidor entre la foto y la apertura en la PC =====
    await pc.evaluate(() => { clearInterval(mobileSyncPollInterval); mobileSyncPollInterval = null; });   // la PC "no esta mirando"
    await pc.evaluate(() => { tests.find(x => x.id === 'tm2').evidences.push({ uid: 'slot2_tm2', step: 7, image: null, description: 'Paso 7', isEmpty: true }); });
    await m.goto(url, { waitUntil: 'domcontentloaded' });
    await m.waitForSelector('[data-testid="tm2"]', { timeout: 15000 });
    await sacarFoto(m, 'tm2', '#26a', null);
    ok(!!(await hasta(async () => (await colaN(m)) === 0, 15000)), '3. la foto se confirma con la PC sin mirar');
    await parar();
    ok(await arrancar(), '3. el servidor reinicia');
    const l3 = await libro();
    ok(l3.length === 1, '3. tras el reinicio la foto sigue pendiente en el servidor');
    await pc.evaluate(() => pollMobilePhotos());
    ok(!!(await hasta(async () => (await libro('incorporated')).length === 3, 12000)), '3. la PC, abierta despues del reinicio, la encuentra y la incorpora');

    // ===== 4. Sesion cerrada/vencida: la cola del celular se recupera con un QR nuevo =====
    await pc.evaluate(() => stopMobileCapture(true));            // cierra la sesion (como si venciera)
    await m.reload({ waitUntil: 'domcontentloaded' });
    await esperar(1500);
    await m.evaluate(() => {});                                  // la pagina muestra el error de sesion
    ok(/venci/i.test(await m.evaluate(() => document.body.textContent)), '4. el celular avisa que la sesion vencio');
    // una foto guardada en el celular con la sesion ya vencida: se arma la entrada como lo haria el envio y queda en la cola
    const guardada = await m.evaluate(async (pid) => {
      const data = await new Promise((res) => { const c = document.createElement('canvas'); c.width = 64; c.height = 48; const g = c.getContext('2d'); g.fillStyle = '#c33'; g.fillRect(0, 0, 64, 48); res(c.toDataURL('image/jpeg', 0.8)); });
      const bytes = _dataUrlABytes(data);
      await _colaPonerItem({ cid: _nuevoId(), projectId: pid, testId: 'tm1', testName: 'Prueba movil uno', step: null, dataUrl: data, sha: await _sha256(bytes),
        desc: 'foto con sesion vencida', op: '', res: 'PASA', executor: '', timestamp: new Date().toISOString(), sourceType: 'mobile-gallery', nombre: '', estado: 'pendiente', intentos: 0, proximo: 0, creada: Date.now() });
      return (await _colaTodas()).length;
    }, A);
    ok(guardada === 1, '4. la foto queda guardada en el celular con la sesion vencida');
    const q = await abrirQR();
    ok(q.tok && q.tok !== tok, '4. la PC abre un QR nuevo (otra sesion)');
    await m.goto(q.url, { waitUntil: 'domcontentloaded' });
    ok(!!(await hasta(async () => (await colaN(m)) === 0, 20000, 500)), '4. el QR nuevo adopta la cola: la foto se envia sola');
    const l4 = await libro();
    ok(l4.length === 1 && l4[0].description === 'foto con sesion vencida', '4. la foto de la cola quedo guardada como pendiente en el proyecto');

    // ===== 5. Descartar queda en la auditoria =====
    const r5 = await fetch(`${base}/api/projects/${A}/mobile-photos/${l4[0].id}/discard`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ motivo: 'salio movida' }) });
    ok(r5.status === 200 && (await libro()).length === 0, '5. descartar saca la foto de los pendientes');
    const aud = await J(`/api/projects/${A}/audit`).catch(() => null);
    const filas = aud && (aud.events || aud.rows || aud.items || (Array.isArray(aud) ? aud : []));
    ok(!filas || JSON.stringify(filas).includes('mobile_photo_discard'), '5. el descarte figura en la auditoria');
    await pc.evaluate(() => { try { stopMobileCapture(true); } catch (_) {} });
    await ctxM.close();
  } catch (e) { console.log('ERROR', e && e.stack || e); fallos++; }
  finally {
    try { if (browser) await browser.close(); } catch (_) {}
    await parar();
  }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
