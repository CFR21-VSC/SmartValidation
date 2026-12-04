// Paso 1.6: reconciliación de imágenes al abrir el proyecto y reconexión efectiva (clásica).
//  R1. Imagen solo en IndexedDB, nombrada por la prueba, con la bandera vieja _imgSynced_ ya puesta: al abrir se sube.
//  R2. Dos proyectos en el mismo navegador: la imagen de B no se sube nunca bajo A.
//  R3. Evidencia sin imagen en ningún lado: "falta la imagen", un aviso resumido, la pantalla no se rompe.
//  R4. Copia local con huella distinta a la del servidor: gana el servidor.
//  R5. Servidor sin responder al abrir: no se descarta nada y no hay avisos en cascada.
//  C1. Corte en mitad de una subida (el servidor la recibe, la respuesta se pierde): al volver se reenvía, el servidor no duplica.
//  C2. Corte largo con varias imágenes en cola: indicador "Sin conexión: N...", al volver se envían solas, completas y en
//      orden, y el indicador pasa a "Todo enviado".
//  C3. Cierre y reapertura de la pestaña con la cola pendiente: se envía sola al abrir.
//  C4. El servidor reinicia: lo guardado mientras estuvo caído se envía solo al volver (sin recargar ni tocar nada).
//  C5. Dos pestañas con la misma cola: cada imagen llega una sola vez.
// Servidor aislado en modo desarrollo (base temporal), puerto libre del rango de prueba.
const { spawn } = require('child_process');
const crypto = require('crypto');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const { chromium, pythonExe } = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
const PY = pythonExe();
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
const bytesDe = (uri) => Buffer.from(uri.slice(uri.indexOf(',') + 1), 'base64');

(async () => {
  const port = await libre();
  if ([11294, 11295, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_recon_'));
  const env = { ...process.env, DATA_DIR: tmp, DB_PATH: path.join(tmp, 't.db'), ALLOW_NO_AUTH: 'true', PORT: String(port), DATABASE_URL: '' };
  delete env.AUTH_SECRET_KEY;
  let srv = null;
  const levantar = async () => {
    const log = fs.openSync(path.join(tmp, 'server.log'), 'a');
    srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/health')).ok) return srv.exitCode === null; /* si el proceso murio, otro servidor ocupa el puerto */ } catch (_) {} await esperar(300); }
    return false;
  };
  const bajar = async () => { if (srv) { srv.kill(); srv = null; await esperar(800); } };
  const base = `http://127.0.0.1:${port}`;
  let browser;
  const J = async (u) => (await fetch(base + u)).json();
  try {
    ok(await levantar(), 'servidor aislado arriba en ' + port);
    browser = await chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const abrir = async (url) => {
      const p = await ctx.newPage();
      p.on('dialog', (d) => d.accept().catch(() => {}));
      p.on('pageerror', (e) => console.log('  [pageerror] ' + String(e.message).slice(0, 160)));
      await p.goto(base + (url || '/index.html'), { waitUntil: 'domcontentloaded' });
      await p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects, null, { timeout: 30000 });
      await esperar(2500);
      return p;
    };
    const crear = async (p, nombre) => {
      await p.evaluate((n) => window.ValidationSuite.projects.createNew({ name: n }).catch(() => {}), nombre);
      await esperar(3500); await p.waitForLoadState('domcontentloaded');
      const id = await hasta(() => p.evaluate(() => window.ValidationSuite.projects.getActiveId()));
      await p.waitForFunction(() => typeof saveToStorage === 'function', null, { timeout: 30000 });
      await esperar(2000);
      return id;
    };
    // PNG de 24x24 de un color según n (distinto para cada n): los bytes son únicos
    const png = (p, n) => p.evaluate((n) => { const c = document.createElement('canvas'); c.width = 24; c.height = 24; const g = c.getContext('2d'); g.fillStyle = `rgb(${(n * 37) % 256},${(n * 91) % 256},${(n * 53) % 256})`; g.fillRect(0, 0, 24, 24); g.fillStyle = '#fff'; g.fillRect(n % 20, 3, 3, 3); return c.toDataURL('image/png'); }, n);
    // Prueba con una evidencia con imagen. `donde`: 'local' (solo IndexedDB), 'nada' (ninguna copia).
    const sembrar = (p, tid, uid, img, donde) => p.evaluate(async ([tid, uid, img, donde]) => {
      if (!protocols.length) protocols.push({ id: 'p1', code: 'PIQ-001', name: 'Protocolo', type: 'IQ', finalized: false });
      if (!groups.length) groups.push({ id: 'g1', name: 'Carpeta', protocolId: 'p1', finalized: false });
      const t = { id: tid, tcId: 'TC-' + tid, name: 'Prueba ' + tid, groupId: 'g1', finalized: false, evidences: [] };
      tests.push(t);
      const ev = createEvidenceSlot({ step: 1, uid, image: null, description: 'Paso 1', operacion: 'Op', resultado: 'ok', isEmpty: false, hasImage: true, timestamp: new Date().toISOString() });
      t.evidences.push(ev);
      const k = evidenceImageKey(t, ev);
      if (donde === 'local') await saveImageToDB(k, img, { upload: false });
      await saveToStorage();
      return k;
    }, [tid, uid, img, donde]);
    const indice = async (pid) => (await J(`/api/projects/${pid}/evidence?index=1`)).index || {};
    const enIndice = async (pid, tid, uid) => { const i = await indice(pid); const k = Object.keys(i).find(x => x.endsWith(`${tid}_evidence_${uid}`)); return k ? i[k] : null; };
    const guardar = (k, img) => p0().evaluate(([k, img]) => saveImageToDB(k, img).catch((e) => 'err:' + e.message), [k, img]);
    let pActual = null;
    const p0 = () => pActual;
    const indicador = () => pActual.evaluate(() => { const e = document.getElementById('_pendingSyncIndicator'); return e ? e.textContent : ''; });
    const avisos = () => pActual.evaluate(() => [...document.querySelectorAll('.notification')].map(n => n.textContent));
    const colaEv = () => pActual.evaluate(async () => (await _pendingSyncAll()).filter(i => i.kind === 'evidence').length);
    const reabrir = async () => { await pActual.reload({ waitUntil: 'domcontentloaded' }); await pActual.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects, null, { timeout: 30000 }); await esperar(9000); };

    // Registro de PUT confirmados, en orden de respuesta
    const puts = [];
    ctx.on('response', async (r) => {
      const rq = r.request();
      if (rq.method() === 'PUT' && /\/evidence\/[^/]+\/file$/.test(new URL(r.url()).pathname)) {
        puts.push({ cid: decodeURIComponent(new URL(r.url()).pathname.split('/evidence/')[1].replace(/\/file$/, '')), status: r.status() });
      }
    });

    pActual = await abrir();
    const A = await crear(pActual, 'Proyecto A');
    ok(!!A, 'proyecto A creado');

    // ===== R1. Solo en IndexedDB, con la bandera vieja ya puesta =====
    const imgR1 = await png(pActual, 1);
    await sembrar(pActual, 'tR1', 'uR1', imgR1, 'local');
    await esperar(3000);
    ok(!(await enIndice(A, 'tR1', 'uR1')), 'R1. antes de abrir: la imagen está solo en este navegador');
    await pActual.evaluate((a) => { localStorage.setItem('_imgSynced_' + a, '1'); }, A);
    await reabrir();
    const eR1 = await hasta(() => enIndice(A, 'tR1', 'uR1'), 15000);
    ok(!!eR1 && (eR1.sha256 === sha(bytesDe(imgR1)) || eR1.orig_sha256 === sha(bytesDe(imgR1))), 'R1. al abrir se sube aunque la bandera vieja esté puesta (la huella es la de la imagen local)');
    ok((await indicador()) === '' || /Todo enviado/.test(await indicador()), 'R1. sin pendientes en el indicador (' + (await indicador()) + ')');

    // ===== R4. Copia local con huella distinta a la del servidor: gana el servidor =====
    const imgSrv = await png(pActual, 2), imgLoc = await png(pActual, 3);
    const kR4 = await sembrar(pActual, 'tR4', 'uR4', imgSrv, 'local');
    await pActual.evaluate(([k, img]) => window.VS.Storage.putEvidence(k, img, window.ValidationSuite.projects.getActiveId()), [kR4, imgSrv]);
    ok(!!(await hasta(() => enIndice(A, 'tR4', 'uR4'), 8000)), 'R4. la imagen del servidor está');
    // Otro navegador/versión dejó una copia distinta en este IndexedDB (sin pasar por la cola)
    await pActual.evaluate(([k, img]) => saveImageToDB(k, img, { upload: false }), [kR4, imgLoc]);
    const antes = await pActual.evaluate((k) => getImageFromDB(k, { serverFallback: false }), kR4);
    ok(antes === imgLoc, 'R4. (preparación) la copia local es distinta de la del servidor');
    const nPutsR4 = puts.length;
    await pActual.evaluate((a) => reconciliarImagenes(a), A);
    const despues = await pActual.evaluate((k) => getImageFromDB(k, { serverFallback: false }), kR4);
    ok(despues !== imgLoc && sha(bytesDe(despues)) === (await enIndice(A, 'tR4', 'uR4')).sha256, 'R4. la copia local se pisó con la del servidor');
    ok(puts.length === nPutsR4, 'R4. y no se subió la local (no había nada pendiente)');

    // ===== R3. Sin imagen en ningún lado =====
    await sembrar(pActual, 'tR3', 'uR3', null, 'nada');
    await sembrar(pActual, 'tR3b', 'uR3b', null, 'nada');
    await pActual.evaluate((a) => reconciliarImagenes(a), A);
    const faltantes = await pActual.evaluate(() => [...window._imagenesFaltantes]);
    ok(faltantes.some(k => k.includes('tR3_evidence_uR3')) && faltantes.some(k => k.includes('tR3b_evidence_uR3b')), 'R3. las dos evidencias sin imagen quedan marcadas "falta la imagen"');
    const av = (await avisos()).filter(t => /sin imagen/.test(t));
    ok(av.length === 1 && /2 evidencia/.test(av[0]), 'R3. un solo aviso resumido (' + JSON.stringify(av) + ')');
    ok(await pActual.evaluate(() => { renderWorkArea(); return true; }), 'R3. la pantalla sigue andando');
    ok((await indicador()) === '' || /Todo enviado/.test(await indicador()), 'R3. y no cuentan como "sin enviar"');

    // ===== R2. Dos proyectos en el mismo navegador =====
    const imgB = await png(pActual, 4);
    const B = await crear(pActual, 'Proyecto B');
    await sembrar(pActual, 'tB1', 'uB1', imgB, 'local');
    await esperar(3000);
    // vuelve a A: la imagen de B (en el mismo IndexedDB) no debe subirse bajo A
    await pActual.evaluate((a) => window.ValidationSuite.projects.switchTo(a), A).catch(() => {});
    await esperar(8000);
    await pActual.evaluate((a) => reconciliarImagenes(a), A).catch(() => {});
    const idxA = Object.keys(await indice(A));
    ok(!idxA.some(k => k.includes('tB1')), 'R2. el proyecto A no recibe la imagen del proyecto B (ni al abrir ni al reconciliar)');
    ok(!(await enIndice(B, 'tB1', 'uB1')), 'R2. (y la de B sigue sin subir mientras B no está abierto)');
    const activo2 = await hasta(() => pActual.evaluate(() => window.ValidationSuite.projects.getActiveId()));
    ok(activo2 === A, 'R2. de vuelta en el proyecto A (' + activo2 + ')');
    await pActual.waitForFunction(() => typeof saveToStorage === 'function' && Array.isArray(tests), null, { timeout: 30000 });
    await esperar(1500);
    await pActual.evaluate((b) => window.ValidationSuite.projects.switchTo(b), B).catch(() => {});
    await esperar(8000);
    ok(!!(await hasta(() => enIndice(B, 'tB1', 'uB1'), 15000)), 'R2. al abrir B, la imagen de B llega a B');
    await pActual.evaluate((a) => window.ValidationSuite.projects.switchTo(a), A).catch(() => {});
    await esperar(8000);
    await pActual.waitForFunction(() => typeof saveToStorage === 'function' && Array.isArray(tests), null, { timeout: 30000 });

    // ===== R6. Clave antigua por paso: no genera ninguna subida =====
    await sembrar(pActual, 'tR6', 'uR6', null, 'nada');
    await pActual.evaluate(async (img) => { await saveImageToDB('tR6_evidence_1', img, { upload: false }); }, await png(pActual, 7));   // clave antigua (paso 1)
    const nR6 = puts.length;
    await pActual.evaluate((a) => reconciliarImagenes(a), A);
    await esperar(1500);
    ok(puts.length === nR6 && !(await enIndice(A, 'tR6', 'uR6')), 'R6. una clave antigua por paso presente no genera ninguna subida');
    ok(await pActual.evaluate(() => [...window._imagenesFaltantes].some(k => k.includes('tR6_evidence_uR6'))), 'R6. y la evidencia queda marcada "falta la imagen"');

    // ===== R5. Servidor sin responder al abrir =====
    const kR5 = await sembrar(pActual, 'tR5', 'uR5', await png(pActual, 5), 'local');
    await esperar(2500);
    const avisosAntes = (await avisos()).length;
    await ctx.route(new RegExp(`/api/projects/${A}/evidence\\?index=1`), (r) => r.abort('connectionreset'));
    const rr5 = await pActual.evaluate((a) => reconciliarImagenes(a), A);
    ok(rr5 && rr5.sinServidor === true, 'R5. sin respuesta del servidor la reconciliación no hace nada');
    ok(await pActual.evaluate((k) => getImageFromDB(k, { serverFallback: false }).then(x => !!x), kR5), 'R5. no se descartó ninguna copia local');
    ok((await avisos()).length === avisosAntes, 'R5. sin avisos en cascada');
    await ctx.unroute(new RegExp(`/api/projects/${A}/evidence\\?index=1`));
    await pActual.evaluate((a) => reconciliarImagenes(a), A);
    ok(!!(await hasta(() => enIndice(A, 'tR5', 'uR5'), 12000)), 'R5. con el servidor de vuelta se reconcilia y la imagen llega');

    // ===== C1. Corte en mitad de una subida =====
    const imgC1 = await png(pActual, 6);
    const kC1 = await sembrar(pActual, 'tC1', 'uC1', null, 'nada');
    let cortes = 0;
    const rutaC1 = /\/evidence\/[^/?]*tC1_evidence_uC1\/file$/;
    await ctx.route(rutaC1, async (r) => { cortes++; try { await r.fetch(); } catch (_) {} await r.abort('connectionreset'); });   // el servidor la recibe, la respuesta se pierde
    const nC1 = puts.length;
    await guardar(kC1, imgC1);
    ok(!!(await hasta(() => enIndice(A, 'tC1', 'uC1'), 8000)), 'C1. el servidor recibió la imagen aunque la respuesta se perdió');
    ok(!!(await hasta(async () => /sin enviar/i.test(await indicador()), 8000)), 'C1. el navegador no la da por confirmada: "N sin enviar" (' + (await indicador()) + ')');
    ok(cortes >= 1, 'C1. hubo un corte');
    await ctx.unroute(rutaC1);
    await esperar(1500);
    ok(!!(await hasta(async () => (await colaEv()) === 0, 25000)), 'C1. al volver la conexión se reenvía sola y la cola queda vacía');
    ok(/Todo enviado/.test(await indicador()) || (await indicador()) === '', 'C1. el indicador pasa a "Todo enviado" (' + (await indicador()) + ')');
    const sub201 = puts.slice(nC1).filter(x => x.cid.endsWith('tC1_evidence_uC1') && x.status === 201).length;
    const sub200 = puts.slice(nC1).filter(x => x.cid.endsWith('tC1_evidence_uC1') && x.status === 200).length;
    ok(sub201 <= 1 && sub200 >= 1, 'C1. el reenvío fue idempotente: la segunda vez el servidor respondió 200 sin duplicar (201:' + sub201 + ', 200:' + sub200 + ')');
    ok(Object.keys(await indice(A)).filter(k => k.includes('tC1_evidence_uC1')).length === 1, 'C1. una sola imagen en el servidor');

    // ===== C2. Corte largo con varias imágenes en cola =====
    const N = 5;
    const ks = [];
    for (let i = 0; i < N; i++) ks.push(await sembrar(pActual, 'tC2_' + i, 'uC2_' + i, null, 'nada'));
    await esperar(1500);
    await ctx.setOffline(true);
    await esperar(800);
    const nC2 = puts.length;
    for (let i = 0; i < N; i++) { await guardar(ks[i], await png(pActual, 10 + i)); await esperar(150); }
    ok(!!(await hasta(async () => (await colaEv()) === N, 10000)), 'C2. sin conexión las ' + N + ' imágenes quedan en la cola (' + (await colaEv()) + ')');
    const ind = await indicador();
    ok(/Sin conexión/.test(ind) && new RegExp(String(N)).test(ind), 'C2. el indicador dice "Sin conexión: ' + N + ' ... sin enviar" (' + ind + ')');
    ok(puts.length === nC2, 'C2. mientras está caída no llega nada');
    await ctx.setOffline(false);
    ok(!!(await hasta(async () => (await colaEv()) === 0, 30000)), 'C2. al volver la conexión se envían todas solas (cola: ' + (await colaEv()) + ')');
    for (let i = 0; i < N; i++) ok(!!(await enIndice(A, 'tC2_' + i, 'uC2_' + i)), 'C2. llegó la imagen ' + (i + 1) + ' de ' + N);
    const ordenes = puts.slice(nC2).filter(x => x.status === 201).map(x => (/tC2_(\d)_/.exec(x.cid) || [])[1]).filter(Boolean).map(Number);
    ok(ordenes.length === N && ordenes.every((v, i) => i === 0 || v > ordenes[i - 1]), 'C2. se enviaron en el orden en que se hicieron (' + ordenes.join(',') + ')');
    ok(!!(await hasta(async () => /Todo enviado/.test(await indicador()) || (await indicador()) === '', 8000)), 'C2. el indicador pasa a "Todo enviado" (' + (await indicador()) + ')');
    await esperar(6500);
    ok((await indicador()) === '', 'C2. y después desaparece');

    // ===== C3. Cierre y reapertura de la pestaña con la cola pendiente =====
    const ks3 = [];
    for (let i = 0; i < 3; i++) ks3.push(await sembrar(pActual, 'tC3_' + i, 'uC3_' + i, null, 'nada'));
    await esperar(2500);
    await ctx.setOffline(true);
    await esperar(500);
    for (let i = 0; i < 3; i++) { await guardar(ks3[i], await png(pActual, 20 + i)); await esperar(150); }
    ok(!!(await hasta(async () => (await colaEv()) === 3, 8000)), 'C3. tres imágenes en la cola sin conexión');
    await esperar(1500);
    await pActual.close();
    await ctx.setOffline(false);
    pActual = await abrir();
    await pActual.waitForFunction(() => typeof saveToStorage === 'function' && Array.isArray(tests), null, { timeout: 30000 });
    ok(!!(await hasta(async () => (await colaEv()) === 0, 40000)), 'C3. al reabrir la pestaña la cola pendiente se envía sola');
    for (let i = 0; i < 3; i++) ok(!!(await enIndice(A, 'tC3_' + i, 'uC3_' + i)), 'C3. llegó la imagen ' + (i + 1) + ' de 3');

    // ===== C4. El servidor reinicia =====
    const ks4 = [];
    for (let i = 0; i < 2; i++) ks4.push(await sembrar(pActual, 'tC4_' + i, 'uC4_' + i, null, 'nada'));
    await esperar(3000);
    await bajar();
    for (let i = 0; i < 2; i++) { await guardar(ks4[i], await png(pActual, 30 + i)); await esperar(300); }
    ok(!!(await hasta(async () => (await colaEv()) === 2, 12000)), 'C4. con el servidor caído las imágenes quedan en la cola');
    ok(/sin enviar/i.test(await indicador()), 'C4. el indicador lo dice (' + (await indicador()) + ')');
    const nC4 = puts.length;
    ok(await levantar(), 'C4. el servidor vuelve a arrancar');
    ok(!!(await hasta(async () => (await colaEv()) === 0, 45000)), 'C4. el navegador se da cuenta solo y envía lo pendiente (sin recargar)');
    for (let i = 0; i < 2; i++) ok(!!(await enIndice(A, 'tC4_' + i, 'uC4_' + i)), 'C4. llegó la imagen ' + (i + 1) + ' de 2');
    ok(puts.slice(nC4).filter(x => x.status === 201).length === 2, 'C4. exactamente 2 altas nuevas');

    // ===== C5. Dos pestañas con la misma cola =====
    const p2 = await abrir();
    await p2.waitForFunction(() => typeof saveToStorage === 'function' && Array.isArray(tests), null, { timeout: 30000 });
    const ks5 = [];
    for (let i = 0; i < 4; i++) ks5.push(await sembrar(pActual, 'tC5_' + i, 'uC5_' + i, null, 'nada'));
    await esperar(2500);
    await ctx.setOffline(true);
    await esperar(500);
    for (let i = 0; i < 4; i++) { await guardar(ks5[i], await png(pActual, 40 + i)); await esperar(150); }
    ok(!!(await hasta(async () => (await colaEv()) === 4, 8000)), 'C5. cuatro imágenes en la cola compartida');
    const nC5 = puts.length;
    await ctx.setOffline(false);
    ok(!!(await hasta(async () => (await colaEv()) === 0, 40000)), 'C5. las dos pestañas dejan la cola vacía');
    await esperar(2500);
    const nuevos = puts.slice(nC5).filter(x => /tC5_/.test(x.cid));
    const por = {}; nuevos.filter(x => x.status === 201).forEach(x => { por[x.cid] = (por[x.cid] || 0) + 1; });
    ok(Object.keys(por).length === 4 && Object.values(por).every(v => v === 1), 'C5. cada imagen se dio de alta una sola vez (' + JSON.stringify(Object.values(por)) + ')');
    ok(nuevos.length <= 5, 'C5. y casi sin envíos repetidos (' + nuevos.length + ' envíos para 4 imágenes)');
    await p2.close();
  } catch (e) {
    console.log('FALLA excepción: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    if (srv) srv.kill();
    await esperar(500);
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (_) {}
  }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
