// Paso 1.5 (cliente): subida directa de cada imagen, confirmada una por una con la huella, y bandeja de salida visible.
//  1. Subida confirmada: PUT binario con X-Content-SHA256 igual al SHA-256 de lo enviado; el servidor devuelve la misma huella.
//  2. IndexedDB roto: la imagen llega igual al servidor (se sube desde memoria) y queda confirmada.
//  3. El navegador sube la captura TAL CUAL (sin comprimir) con la huella de lo que envía; el servidor comprime UNA vez, sin
//     pérdida (con Pillow), responde las dos huellas (sha256_recibido y sha256) y la imagen guardada es idéntica pixel a pixel.
//     Sin Pillow en el servidor de prueba esa parte se informa como SIN VERIFICAR (no falla).
//  4. Servidor caído (503), corte de red y huella distinta: la imagen queda en la bandeja (visible, avisa al cerrar) y se
//     reintenta con espera creciente; al volver el servidor se confirma sola. Nunca se pierde.
//  5. Rechazo del servidor (403, 409, 413): visible, un solo aviso y sin reintentos.
//  6. Reenvío idéntico idempotente (201 y después 200) y dos imágenes seguidas del mismo id: queda la última.
//  7. Servidor sin la ruta nueva (404 sin motivo): cae al POST JSON y se confirma.
//  8. Los textos que vienen del usuario se escapan en la bandeja.
// Servidor aislado en modo desarrollo (base temporal), puerto libre del rango de prueba.
const { spawn } = require('child_process');
const crypto = require('crypto');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const { chromium, pythonExe } = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
const PY = pythonExe();
let CON_PILLOW = false;
try { require('child_process').execFileSync(PY, ['-c', 'import PIL'], { stdio: 'ignore' }); CON_PILLOW = true; } catch (_) { CON_PILLOW = false; }
const prueba = (p) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
const libre = async () => { const d = Number(process.env.SV_PUERTO_BASE) || 12930; for (let p = d; p < d + 40; p++) if (await prueba(p)) return p; throw new Error('sin puerto libre'); };
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
async function hasta(fn, ms = 15000, paso = 250) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { try { const v = await fn(); if (v) return v; } catch (_) {} await esperar(paso); }
  return null;
}
const sha = (buf) => crypto.createHash('sha256').update(buf).digest('hex');
// PNG de 1x1 (68 bytes) y otro distinto
const PNG1 = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==';
const PNG2 = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==';
const MSG_TOPE = /límite|limite/i;

(async () => {
  const port = await libre();
  if ([11294, 11295, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_subida_'));
  const env = { ...process.env, EVIDENCE_COMPRESS: '1', DATA_DIR: tmp, DB_PATH: path.join(tmp, 't.db'), ALLOW_NO_AUTH: 'true', PORT: String(port), DATABASE_URL: '' };
  delete env.AUTH_SECRET_KEY;
  const log = fs.openSync(path.join(tmp, 'server.log'), 'w');
  const srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  const base = `http://127.0.0.1:${port}`;
  let browser;
  const J = async (u) => (await fetch(base + u)).json();
  try {
    let arriba = false;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/health')).ok) { arriba = true; break; } } catch (_) {} await esperar(300); }
    ok(arriba, 'servidor aislado arriba en ' + port);
    browser = await chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const p = await ctx.newPage();
    p.on('dialog', (d) => d.accept().catch(() => {}));
    await p.goto(base + '/index.html', { waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects, null, { timeout: 30000 });
    await esperar(2500);
    await p.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Subida confirmada' }).catch(() => {}));
    await esperar(3500); await p.waitForLoadState('domcontentloaded');
    const A = await hasta(() => p.evaluate(() => window.ValidationSuite.projects.getActiveId()));
    await p.waitForFunction(() => typeof saveToStorage === 'function', null, { timeout: 30000 });
    await esperar(2000);
    ok(!!A, 'proyecto de prueba creado');

    // PUT registrados (cuerpo y encabezados) y POST JSON registrados
    const puts = [], posts = [];
    ctx.on('request', (r) => {
      const u = new URL(r.url());
      if (r.method() === 'PUT' && /\/evidence\/[^/]+\/file$/.test(u.pathname)) {
        const b = r.postDataBuffer();
        puts.push({ path: u.pathname, sha: (r.headers()['x-content-sha256'] || ''), ctype: r.headers()['content-type'] || '', bytes: b ? b.length : 0, calc: b ? sha(b) : '' });
      }
      if (r.method() === 'POST' && /\/evidence\/[^/?]+$/.test(u.pathname)) posts.push(u.pathname);
    });
    const indice = async () => (await J(`/api/projects/${A}/evidence?index=1`)).index || {};
    const clave = (tid, uid) => `${tid}_evidence_${uid}`;
    const enIndice = async (tid, uid) => { const i = await indice(); const k = Object.keys(i).find(x => x.endsWith(clave(tid, uid))); return k ? i[k] : null; };
    // Prueba con una evidencia con imagen (sin subir todavía); devuelve la clave de la imagen
    const sembrar = (tid, uid, nombre) => p.evaluate(async ([tid, uid, nombre]) => {
      if (!protocols.length) protocols.push({ id: 'p1', code: 'PIQ-001', name: 'Protocolo', type: 'IQ', finalized: false });
      if (!groups.length) groups.push({ id: 'g1', name: 'Carpeta', protocolId: 'p1', finalized: false });
      const t = { id: tid, tcId: 'TC-' + tid, name: nombre || ('Prueba ' + tid), groupId: 'g1', finalized: false, evidences: [] };
      tests.push(t);
      const ev = createEvidenceSlot({ step: 1, uid, image: null, description: 'Paso 1', operacion: 'Op', resultado: 'ok', isEmpty: false, hasImage: true, timestamp: new Date().toISOString() });
      t.evidences.push(ev);
      return evidenceImageKey(t, ev);
    }, [tid, uid, nombre]);
    const estado = (k) => p.evaluate((k) => { const e = window._estadoImagenes && window._estadoImagenes.get(k); return e ? e.estado : null; }, k);
    const motivo = (k) => p.evaluate((k) => { const e = window._estadoImagenes && window._estadoImagenes.get(k); return e ? (e.motivo || '') : ''; }, k);
    const colaEv = () => p.evaluate(async () => (await _pendingSyncAll()).filter(i => i.kind === 'evidence').map(i => ({ key: i.key, attempts: i.attempts || 0, nextAt: i.nextAt || 0, agotado: !!i.agotado })));
    const avisos = () => p.evaluate(() => [...document.querySelectorAll('.notification')].map(n => n.textContent));
    const indicador = () => p.evaluate(() => { const e = document.getElementById('_pendingSyncIndicator'); return e ? e.textContent : ''; });
    const guardar = (k, img) => p.evaluate(([k, img]) => saveImageToDB(k, img).catch((e) => 'err:' + e.message), [k, img]);
    // PNG "tipo captura" (con detalle, para que el WebP sin pérdida valga la pena): se arma en la página
    const pngGrande = (w, h, semilla) => p.evaluate(async ([w, h, semilla]) => {
      const c = document.createElement('canvas'); c.width = w; c.height = h; const g = c.getContext('2d');
      g.fillStyle = '#f4f6f9'; g.fillRect(0, 0, w, h);
      let s = semilla;
      for (let i = 0; i < 2500; i++) {
        s = (s * 1103515245 + 12345) & 0x7fffffff;
        g.fillStyle = 'rgb(' + ((s >> 3) & 255) + ',' + ((s >> 7) & 255) + ',' + ((s >> 11) & 255) + ')';
        g.fillRect((s >> 5) % w, (s >> 9) % h, 4 + (s % 40), 3 + (s % 22));
      }
      g.fillStyle = '#0b2341'; g.font = '16px Arial';
      for (let r = 0; r < 20; r++) g.fillText('Planilla de estabilidad PLA-001 - Usuario de prueba - fila ' + r, 20, 40 + r * 22);
      return c.toDataURL('image/png');
    }, [w, h, semilla]);
    const bytesDe = (uri) => Buffer.from(uri.slice(uri.indexOf(',') + 1), 'base64');

    // ===== 1. Subida confirmada =====
    const k1 = await sembrar('t1', 'u1');
    const n0 = puts.length;
    await guardar(k1, PNG1);
    ok(!!(await hasta(() => enIndice('t1', 'u1'), 12000)), '1. la imagen llegó al servidor');
    const e1 = await enIndice('t1', 'u1');
    const pu = puts.slice(n0);
    ok(pu.length === 1 && pu[0].sha && pu[0].sha === pu[0].calc, '1. un PUT binario con X-Content-SHA256 igual al SHA-256 de lo enviado');
    ok(e1 && e1.sha256 === sha(bytesDe(PNG1)), '1. la huella del servidor es la de los bytes enviados (no cambió nada en el camino)');
    ok((await estado(k1)) === null, '1. confirmada: no queda en la bandeja');
    ok((await indicador()) === '' || /Todo enviado/.test(await indicador()), '1. sin pendientes en el indicador');
    ok(posts.length === 0, '1. no se usó el POST JSON');

    // ===== 2. IndexedDB roto =====
    const k2 = await sembrar('t2', 'u2');
    await p.evaluate(() => { window.__putOrig = IDBObjectStore.prototype.put; IDBObjectStore.prototype.put = function () { throw new Error('IndexedDB roto de prueba'); }; });
    const r2 = await guardar(k2, PNG2);
    ok(!!(await hasta(() => enIndice('t2', 'u2'), 12000)), '2. con IndexedDB roto la imagen llega igual al servidor');
    ok((await hasta(async () => (await estado(k2)) === null, 8000)) !== null, '2. y no queda marcada como pendiente');
    ok(typeof r2 === 'string' && /roto/.test(r2), '2. el error local se informa a quien llamó (' + r2 + ')');

    // Con IndexedDB roto y el servidor caído: la imagen se retiene en memoria y se confirma al volver el servidor
    const k2b = await sembrar('t2b', 'u2b');
    await ctx.route(/\/evidence\/[^/?]*t2b_evidence_u2b\/file$/, (r) => r.fulfill({ status: 503, contentType: 'application/json', body: '{"ok":false,"reason":"almacenamiento"}' }));
    await guardar(k2b, PNG1);
    ok(!!(await hasta(async () => (await estado(k2b)) === 'pendiente', 8000)), '2. servidor caído + IndexedDB roto: queda pendiente en memoria');
    await ctx.unroute(/\/evidence\/[^/?]*t2b_evidence_u2b\/file$/);
    await p.evaluate(() => _flushPendingSyncQueue(true));
    ok(!!(await hasta(() => enIndice('t2b', 'u2b'), 12000)), '2. al volver el servidor la imagen retenida en memoria se sube');
    ok((await estado(k2b)) === null, '2. y queda confirmada');
    await p.evaluate(() => { IDBObjectStore.prototype.put = window.__putOrig; });

    // ===== 3. El navegador sube tal cual; el servidor comprime una sola vez, sin pérdida =====
    const grande = await pngGrande(1280, 720, 7);
    const k3 = await sembrar('t3', 'u3');
    const n3 = puts.length;
    await guardar(k3, grande);
    ok(!!(await hasta(() => enIndice('t3', 'u3'), 15000)), '3. la captura grande llegó al servidor');
    const e3 = await enIndice('t3', 'u3');
    const p3 = puts.slice(n3);
    const bytesPng = bytesDe(grande).length;
    ok(p3.length === 1 && p3[0].sha === p3[0].calc && p3[0].sha === sha(bytesDe(grande)), '3. un solo envío, con la huella de lo que se envía');
    ok(p3.length === 1 && p3[0].ctype === 'image/png' && p3[0].bytes === bytesPng, '3. el navegador NO comprime: se envió el PNG original (' + bytesPng + ' bytes)');
    ok((await estado(k3)) === null, '3. confirmada por sha256_recibido');
    if (CON_PILLOW) {
      ok(e3 && e3.orig_sha256 === p3[0].calc && e3.sha256 !== p3[0].calc && e3.mime !== 'image/png' && e3.size < bytesPng * 0.9,
        '3. el servidor comprimió una vez: guarda otra huella (sha256) y recuerda la recibida (orig_sha256); ' + bytesPng + ' -> ' + (e3 && e3.size));
      const iguales = await p.evaluate(async ([k, png]) => {
        const guardada = await window.VS.Storage.fetchEvidenceByCompoundId(window.ValidationSuite.projects.getActiveId(), _evidenceCompoundId(k));
        const cargar = (u) => new Promise((ok, mal) => { const im = new Image(); im.onload = () => ok(im); im.onerror = mal; im.src = u; });
        const [a, b] = [await cargar(png), await cargar(guardada)];
        if (a.naturalWidth !== b.naturalWidth || a.naturalHeight !== b.naturalHeight) return false;
        const px = (im) => { const c = document.createElement('canvas'); c.width = im.naturalWidth; c.height = im.naturalHeight; const g = c.getContext('2d'); g.drawImage(im, 0, 0); return g.getImageData(0, 0, c.width, c.height).data; };
        const d1 = px(a), d2 = px(b); for (let i = 0; i < d1.length; i++) if (d1[i] !== d2[i]) return false; return true;
      }, [k3, grande]).catch(() => false);
      ok(iguales, '3. la imagen guardada es idéntica pixel por pixel a la captura original (sin pérdida)');
    } else {
      console.log('SIN VERIFICAR 3. compresión del servidor: el Python de prueba no tiene Pillow (se prueba en la imagen Docker)');
      ok(e3 && e3.sha256 === p3[0].calc, '3. sin Pillow el servidor guarda tal cual (misma huella)');
    }
    // Reenvío de la misma captura: idempotente (misma huella guardada, sin recomprimir)
    const n3b = puts.length;
    await guardar(k3, grande);
    await hasta(async () => puts.length > n3b, 8000);
    await esperar(500);
    const e3b = await enIndice('t3', 'u3');
    ok(puts.length === n3b + 1 && puts[n3b].sha === p3[0].sha && e3b && e3b.sha256 === e3.sha256, '3. reenviar la misma captura da la misma huella guardada');
    ok((await estado(k3)) === null, '3. y sigue confirmada');
    ok(pu[0].ctype === 'image/png' && pu[0].bytes === bytesDe(PNG1).length, '3. una imagen chica se sube igual: el PNG original');
    const jpeg = await p.evaluate(() => { const c = document.createElement('canvas'); c.width = 640; c.height = 480; const g = c.getContext('2d'); g.fillStyle = '#336'; g.fillRect(0, 0, 640, 480); g.fillStyle = '#fc0'; g.fillRect(50, 50, 300, 200); return c.toDataURL('image/jpeg', 0.8); });
    const k3j = await sembrar('t3j', 'u3j');
    const n3j = puts.length;
    await guardar(k3j, jpeg);
    await hasta(async () => puts.length > n3j, 8000);
    ok(puts.length === n3j + 1 && puts[n3j].ctype === 'image/jpeg' && puts[n3j].bytes === bytesDe(jpeg).length, '3. un JPEG se envía tal cual');
    await esperar(800);
    const e3j = await enIndice('t3j', 'u3j');
    ok(e3j && e3j.sha256 === sha(bytesDe(jpeg)), '3. y el servidor lo guarda tal cual (el JPEG no se recomprime)');
    // El cliente adopta la huella guardada: si el servidor responde sha256_recibido correcto y sha256 distinto, se confirma con la guardada
    const k3c = await sembrar('t3c', 'u3c');
    const hAdop = await p.evaluate(async ([k, img]) => {
      const pid = window.ValidationSuite.projects.getActiveId();
      const f = window.fetch; const antes = f.bind(window);
      window.fetch = async (u, o) => { const r = await antes(u, o); if (o && o.method === 'PUT') { return new Response(JSON.stringify({ ok: true, sha256: 'a'.repeat(64), sha256_recibido: o.headers['X-Content-SHA256'], size: 1 }), { status: 200, headers: { 'Content-Type': 'application/json' } }); } return r; };
      try { const r = await window.VS.Storage.putEvidence(k, img, pid); return { ok: r.ok, sha: r.sha256, env: r.sha256Enviada }; } finally { window.fetch = f; }
    }, [k3c, PNG1]);
    ok(hAdop.ok && hAdop.sha === 'a'.repeat(64) && hAdop.env === sha(bytesDe(PNG1)), '3. el cliente confirma por sha256_recibido y adopta sha256 (la guardada) como huella de la evidencia');

    // ===== 4. Servidor caído / corte de red / huella distinta =====
    const k4 = await sembrar('t4', 'u4', 'Prueba <img src=x onerror="window.__xss=1"> escapada');
    await p.evaluate(() => { activeTestId = 't4'; });
    const rutaT4 = /\/evidence\/[^/?]*t4_evidence_u4\/file$/;
    await ctx.route(rutaT4, (r) => r.fulfill({ status: 503, contentType: 'application/json', body: '{"ok":false,"reason":"almacenamiento"}' }));
    const n4 = puts.length;
    await guardar(k4, PNG1);
    ok(!!(await hasta(async () => (await estado(k4)) === 'pendiente', 8000)), '4. un 503 deja la imagen "pendiente" (sin enviar)');
    ok((await colaEv()).some(i => i.key === 'evidence:' + k4), '4. y guardada en la cola de reintentos');
    ok(/sin (enviar|sincronizar)/i.test(await indicador()) && /1/.test(await indicador()), '4. el indicador cuenta 1 (' + (await indicador()) + ')');
    const beforeUnload = await p.evaluate(() => { const ev = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(ev); return ev.defaultPrevented; });
    ok(beforeUnload, '4. al cerrar la pestaña con imágenes sin enviar el navegador avisa');
    // Insignia en la evidencia y bandeja con el nombre escapado
    await p.evaluate(() => { renderWorkArea(); });
    await esperar(500);
    const insignia = await p.evaluate((k) => { const e = document.querySelector('[data-evid-estado="' + k + '"]'); return e ? e.textContent : null; }, k4);
    ok(insignia && /sin enviar/i.test(insignia), '4. la evidencia muestra una insignia "Sin enviar" (' + insignia + ')');
    await p.evaluate(() => document.getElementById('_pendingSyncIndicator').click());
    await esperar(400);
    const panel = await p.evaluate(() => { const e = document.getElementById('_bandejaSalida'); return e ? { texto: e.textContent, imgs: e.querySelectorAll('img').length, filas: e.querySelectorAll('.bandeja-fila').length } : null; });
    ok(panel && panel.filas >= 1 && /escapada/.test(panel.texto), '4. la bandeja de salida lista la imagen con el nombre de su prueba');
    ok(panel && panel.imgs === 0 && !(await p.evaluate(() => window.__xss)), '4. el texto del usuario se muestra escapado (sin elementos inyectados)');
    // Espera creciente
    await p.evaluate(() => _flushPendingSyncQueue(true));
    let cola = await colaEv(); let q = cola.find(i => i.key === 'evidence:' + k4);
    const espera1 = q ? q.nextAt - Date.now() : 0;
    ok(q && q.attempts === 1 && espera1 > 30000, '4. tras un fallo hay espera antes del siguiente intento (' + Math.round(espera1 / 1000) + ' s)');
    await p.evaluate(() => _flushPendingSyncQueue(true));
    cola = await colaEv(); q = cola.find(i => i.key === 'evidence:' + k4);
    ok(q && q.attempts === 2 && (q.nextAt - Date.now()) > espera1 + 20000, '4. la espera crece con cada intento fallido');
    const nP = puts.length;
    await p.evaluate(() => _flushPendingSyncQueue());
    ok(puts.length === nP, '4. sin forzar, no se reintenta antes de tiempo');
    // Vuelve el servidor
    await ctx.unroute(rutaT4);
    await p.evaluate(() => _flushPendingSyncQueue(true));
    ok(!!(await hasta(() => enIndice('t4', 'u4'), 12000)), '4. al volver el servidor la imagen se sube sola');
    ok((await estado(k4)) === null && !(await colaEv()).some(i => i.key === 'evidence:' + k4), '4. confirmada: sale de la bandeja y de la cola');
    ok((await indicador()) === '' || /Todo enviado/.test(await indicador()), '4. el indicador pasa a "Todo enviado" o desaparece');

    // corte de red
    const k4r = await sembrar('t4r', 'u4r');
    const rutaR = /\/evidence\/[^/?]*t4r_evidence_u4r\/file$/;
    await ctx.route(rutaR, (r) => r.abort('connectionreset'));
    await guardar(k4r, PNG1);
    ok(!!(await hasta(async () => (await estado(k4r)) === 'pendiente', 8000)), '4. corte de red: queda pendiente');
    await p.evaluate(() => _flushPendingSyncQueue(true));
    q = (await colaEv()).find(i => i.key === 'evidence:' + k4r);
    ok(q && q.attempts === 1 && q.nextAt - Date.now() > 30000, '4. corte de red: reintento con espera creciente');
    await ctx.unroute(rutaR);
    await p.evaluate(() => _flushPendingSyncQueue(true));
    ok(!!(await hasta(() => enIndice('t4r', 'u4r'), 12000)), '4. vuelve la red: se sube');

    // huella distinta (el servidor dice haber guardado otra cosa)
    const k4h = await sembrar('t4h', 'u4h');
    const rutaH = /\/evidence\/[^/?]*t4h_evidence_u4h\/file$/;
    await ctx.route(rutaH, (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, sha256: '0'.repeat(64), size: 3 }) }));
    await guardar(k4h, PNG1);
    ok(!!(await hasta(async () => (await estado(k4h)) === 'pendiente', 8000)), '4. si el servidor devuelve otra huella NO se da por confirmada: queda en la bandeja');
    ok(/no coincide|distinta|confirmar/i.test(await motivo(k4h)), '4. con un mensaje claro (' + (await motivo(k4h)) + ')');
    ok((await colaEv()).some(i => i.key === 'evidence:' + k4h), '4. y sigue en la cola de reintentos');
    await ctx.unroute(rutaH);
    await p.evaluate(() => _flushPendingSyncQueue(true));
    ok(!!(await hasta(() => enIndice('t4h', 'u4h'), 12000)), '4. con el servidor bien, se confirma');
    // 422 del servidor (la imagen llegó distinta): visible y en la bandeja
    const k4x = await sembrar('t4x', 'u4x');
    const rutaX = /\/evidence\/[^/?]*t4x_evidence_u4x\/file$/;
    await ctx.route(rutaX, (r) => r.fulfill({ status: 422, contentType: 'application/json', body: '{"ok":false,"reason":"huella_no_coincide","error":"La imagen llegó distinta"}' }));
    await guardar(k4x, PNG1);
    ok(!!(await hasta(async () => (await estado(k4x)) === 'pendiente', 8000)), '4. 422 huella_no_coincide: queda en la bandeja (se reintenta con espera)');
    await ctx.unroute(rutaX);
    await p.evaluate(() => _flushPendingSyncQueue(true));
    ok(!!(await hasta(() => enIndice('t4x', 'u4x'), 12000)), '4. y se sube cuando llega bien');

    // ===== 5. Rechazos definitivos =====
    for (const [codigo, razon, texto, tid, uid] of [[413, 'tope_proyecto', 'El proyecto llegó al límite de almacenamiento', 't5a', 'u5a'], [403, 'sin_permiso', 'Acceso denegado', 't5b', 'u5b'], [409, 'finalizado', 'No se pudo cambiar la evidencia porque la prueba está finalizada. Reabrila para modificarla.', 't5c', 'u5c']]) {
      const kk = await sembrar(tid, uid);
      const ruta = new RegExp('/evidence/[^/?]*' + tid + '_evidence_' + uid + '/file$');
      await ctx.route(ruta, (r) => r.fulfill({ status: codigo, contentType: 'application/json', body: JSON.stringify({ ok: false, reason: razon, error: texto }) }));
      const nn = puts.length;
      await guardar(kk, PNG1);
      ok(!!(await hasta(async () => (await estado(kk)) === 'error', 8000)), '5. ' + codigo + ': la imagen queda marcada con error (visible)');
      ok(((await motivo(kk)) || '').length > 5, '5. ' + codigo + ': con un motivo legible (' + (await motivo(kk)) + ')');
      ok(!(await colaEv()).some(i => i.key === 'evidence:' + kk), '5. ' + codigo + ': no queda en la cola de reintentos');
      await p.evaluate(() => _flushPendingSyncQueue(true)); await p.evaluate(() => _flushPendingSyncQueue(true));
      ok(puts.length - nn === 1, '5. ' + codigo + ': sin reintentos (un solo envío)');
      const av = await avisos();
      ok(av.some(t => t.includes(texto)), '5. ' + codigo + ': aviso con el mensaje del servidor');
      await ctx.unroute(ruta);
    }
    // el rechazo sigue visible en la bandeja (hasta que se reemplace)
    ok(/error|no se pudo/i.test(await indicador()) || (await indicador()).length > 0, '5. los rechazos siguen visibles en el indicador (' + (await indicador()) + ')');

    // ===== 6. Idempotencia y reemplazo =====
    const k6 = await sembrar('t6', 'u6');
    const r6a = await p.evaluate(async ([k, img]) => { const r = await window.VS.Storage.putEvidence(k, img, window.ValidationSuite.projects.getActiveId()); return { status: r.status, ok: r.ok, sha: r.sha256 }; }, [k6, PNG1]);
    const r6b = await p.evaluate(async ([k, img]) => { const r = await window.VS.Storage.putEvidence(k, img, window.ValidationSuite.projects.getActiveId()); return { status: r.status, ok: r.ok, sha: r.sha256 }; }, [k6, PNG1]);
    ok(r6a.ok && r6a.status === 201 && r6b.ok && r6b.status === 200 && r6a.sha === r6b.sha, '6. reenvío idéntico: 201 y después 200, misma huella, ambos confirmados (' + r6a.status + '/' + r6b.status + ')');
    const k6r = await sembrar('t6r', 'u6r');
    await p.evaluate(([k, a, b]) => { saveImageToDB(k, a); saveImageToDB(k, b); }, [k6r, PNG1, PNG2]);
    await esperar(3000);
    const e6 = await enIndice('t6r', 'u6r');
    ok(e6 && e6.sha256 === sha(bytesDe(PNG2)), '6. dos imágenes seguidas del mismo id: queda la última');

    // ===== 7. Servidor sin la ruta nueva =====
    const k7 = await sembrar('t7', 'u7');
    const rutaN = /\/evidence\/[^/?]*t7_evidence_u7\/file$/;
    await ctx.route(rutaN, (r) => r.fulfill({ status: 404, contentType: 'application/json', body: '{"error":"Not found"}' }));
    const nPost = posts.length;
    await guardar(k7, PNG1);
    ok(!!(await hasta(() => enIndice('t7', 'u7'), 12000)), '7. sin la ruta nueva (404 sin motivo) la imagen se sube por el POST JSON');
    ok(posts.length === nPost + 1, '7. con un solo POST');
    ok((await estado(k7)) === null, '7. y queda confirmada');
    await ctx.unroute(rutaN);
    // un 404 con motivo (sin acceso) NO cae al POST: es un rechazo
    const k7b = await sembrar('t7b', 'u7b');
    const rutaN2 = /\/evidence\/[^/?]*t7b_evidence_u7b\/file$/;
    await ctx.route(rutaN2, (r) => r.fulfill({ status: 404, contentType: 'application/json', body: '{"ok":false,"reason":"sin_acceso","error":"Proyecto no encontrado"}' }));
    const nPost2 = posts.length;
    await guardar(k7b, PNG1);
    await esperar(1500);
    ok(posts.length === nPost2 && (await estado(k7b)) === 'error', '7. un 404 "sin_acceso" no cae al POST: es un rechazo visible');
    await ctx.unroute(rutaN2);

    // ===== 9. La captura desde el celular sigue igual (QR, /sync/...) y su foto se sube confirmada =====
    const k9 = await sembrar('t9', 'u9');
    await p.evaluate(() => { const t = tests.find(x => x.id === 't9'); t.evidences = []; activeTestId = 't9'; });
    const tok = await p.evaluate(async () => {
      const r = await fetch('/sync/session', { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_data: { k: 1 }, project_id: window.ValidationSuite.projects.getActiveId() }) });
      const j = await r.json(); mobileSyncToken = j.token; mobileSyncLastTimestamp = 0; return j.token;
    });
    ok(!!tok, '9. la sesión de captura móvil se crea (ruta /sync/session)');
    const foto = await p.evaluate(() => { const c = document.createElement('canvas'); c.width = 320; c.height = 240; const g = c.getContext('2d'); g.fillStyle = '#365'; g.fillRect(0, 0, 320, 240); g.fillStyle = '#fd0'; g.fillRect(30, 30, 120, 90); return c.toDataURL('image/jpeg', 0.8); });
    const rf = await fetch(base + '/sync/photo', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token: tok, image: foto, testId: 't9', step: 1 }) });
    ok(rf.status === 200, '9. el celular (sin sesión, con el token) sube la foto a /sync/photo');
    const n9 = puts.length;
    await p.evaluate(() => pollMobilePhotos());
    const ev9 = await hasta(() => p.evaluate(() => { const t = tests.find(x => x.id === 't9'); return t && t.evidences.some(e => e.image && e.sourceType === 'mobile-camera'); }), 8000);
    ok(!!ev9, '9. la PC levanta la foto del celular como evidencia');
    const e9 = await hasta(async () => { const i = await indice(); const k = Object.keys(i).find(x => x.includes('t9_evidence_')); return k ? i[k] : null; }, 12000);
    ok(e9 && e9.sha256 === sha(bytesDe(foto)) && puts.length === n9 + 1 && puts[n9].ctype === 'image/jpeg', '9. la foto se sube confirmada, tal cual llegó del celular (JPEG, misma huella)');
    await p.evaluate(() => { try { stopMobileCapture(true); } catch (_) {} });
    await fetch(base + '/sync/session/' + tok, { method: 'DELETE' }).catch(() => {});

    // ===== 10. Sin crypto.subtle (página sin https): la huella se calcula igual con el SHA-256 de respaldo =====
    const k10 = await sembrar('t10', 'u10');
    const n10 = puts.length;
    const grande10 = await pngGrande(640, 480, 11);
    await p.evaluate(() => { Object.defineProperty(window.crypto, 'subtle', { get() { return undefined; }, configurable: true }); });
    await guardar(k10, grande10);
    await hasta(async () => puts.length > n10, 15000);
    await p.evaluate(() => { delete window.crypto.subtle; });
    const e10 = await hasta(() => enIndice('t10', 'u10'), 12000);
    ok(puts.length === n10 + 1 && puts[n10].sha === puts[n10].calc && e10 && (e10.orig_sha256 || e10.sha256) === puts[n10].calc, '10. sin crypto.subtle la huella sigue siendo la correcta (SHA-256 de respaldo) y el servidor la confirma');

    const paginaErrores = await p.evaluate(() => window.__xss || 0);
    ok(!paginaErrores, '8. ningún texto del usuario se ejecutó como código');
  } catch (e) {
    console.log('FALLA excepción: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    srv.kill();
    await esperar(500);
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (_) {}
  }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
