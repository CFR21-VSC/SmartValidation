// Abrir o elegir una prueba en la pantalla de Ejecucion no es un cambio: sin editar nada no hay cambios sin enviar, no sale
// el aviso de «modificados en otra sesion» y no se manda ningun pedido de ejecucion ni de guardado. Una prueba finalizada
// tampoco se puede editar en pantalla. Servidor aislado (base temporal, puerto alto libre). Datos inventados.
// Uso: node tests/ui/abrir-prueba-sin-cambios.e2e.cjs
const { spawn } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const { chromium, pythonExe } = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
const { listoOFalla } = require(path.resolve(SRV, 'tests', '_listo.cjs'));
const PY = pythonExe();
const prueba = (p) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
const libre = async () => { const d = Number(process.env.SV_PUERTO_BASE) || 13300; for (let p = d; p < d + 40; p++) if (await prueba(p)) return p; throw new Error('sin puerto libre'); };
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
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_abrir_'));
  const env = { ...process.env, DATA_DIR: tmp, DB_PATH: path.join(tmp, 't.db'), ALLOW_NO_AUTH: 'true', PORT: String(port), DATABASE_URL: '' };
  delete env.AUTH_SECRET_KEY;
  const base = `http://127.0.0.1:${port}`;
  const logPath = path.join(tmp, 'server.log');
  const log = fs.openSync(logPath, 'a');
  const srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  let browser;
  try {
    await listoOFalla(srv, base, port, logPath, 60000);
    browser = await chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const p = await ctx.newPage();
    p.on('dialog', (d) => d.accept().catch(() => {}));
    p.on('pageerror', (e) => console.log('  [pageerror] ' + String(e.message).slice(0, 160)));
    const posts = [];
    p.on('request', (r) => { const u = new URL(r.url()); if (r.method() === 'POST' && /\/(executions\/[^/]+|snapshot|snapshot\/delta)$/.test(u.pathname)) posts.push(u.pathname.replace(/proj_[^/]+/, 'P')); });
    const listo = () => p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects && typeof saveToStorage === 'function', null, { timeout: 30000 });
    await p.goto(base + '/index.html', { waitUntil: 'domcontentloaded' });
    await listo(); await esperar(2500);
    await p.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Proyecto abrir pruebas' }).catch(() => {}));
    await esperar(3500); await p.waitForLoadState('domcontentloaded');
    await hasta(() => p.evaluate(() => window.ValidationSuite.projects.getActiveId()));
    await listo(); await esperar(2000);
    // 2 pruebas finalizadas con una evidencia de las de antes (sin uid, con paso) y 2 en curso con su lugar de evidencia vacio ya creado
    await p.evaluate(() => {
      protocols.length = 0; groups.length = 0; tests.length = 0;
      protocols.push({ id: 'p0', code: 'IQ-001', name: 'Protocolo IQ', type: 'IQ', finalized: false });
      groups.push({ id: 'g0', name: 'Carpeta', protocolId: 'p0', finalized: false });
      for (let t = 0; t < 4; t++) {
        const fin = t < 2;
        tests.push({ id: 't' + t, tcId: 'TC-' + t, name: 'Prueba ' + t, groupId: 'g0', finalized: fin, resultado: fin ? 'passed' : '', conclusion: fin ? 'texto' : '',
          evidences: fin ? [{ step: 1, hasImage: true, description: 'Paso uno', resultado: 'passed', timestamp: '2026-01-01 10:00' }]
            : [{ uid: 'ev_semilla_' + t, step: 1, description: 'Evidencia pendiente', isEmpty: true, hasImage: false }] });
      }
    });
    await p.evaluate(() => saveToStorage());
    await esperar(6000);
    // Recargar: es lo que pasa al volver a abrir el proyecto
    await p.reload({ waitUntil: 'domcontentloaded' }); await listo(); await esperar(5000);
    posts.length = 0;
    const antes = await p.evaluate(() => JSON.stringify(tests.filter((t) => t.finalized).map((t) => t.evidences.map((e) => e.uid || null))));
    for (const id of ['t0', 't1', 't2', 't3', 't0']) {
      await p.evaluate((i) => selectTest(i), id);
      await esperar(1500);
    }
    await esperar(5000);
    ok(posts.length === 0, 'elegir pruebas sin editar no manda ningun pedido (' + JSON.stringify(posts) + ')');
    const avisos = await p.evaluate(() => [...document.querySelectorAll('.notification')].map((n) => n.textContent));
    ok(!avisos.some((a) => /modificad|no se pudo enviar|no se pudieron enviar/i.test(a)), 'no sale ningun aviso de modificacion (' + JSON.stringify(avisos) + ')');
    const pend = await p.evaluate(() => _pendingSyncAll().then((a) => a.length));
    ok(pend === 0, 'no hay cambios pendientes en la cola');
    ok(!(await p.evaluate(() => { const e = document.getElementById('_pendingSyncIndicator'); return e ? e.textContent : ''; })), 'no aparece la insignia de cambios sin enviar');
    const despues = await p.evaluate(() => JSON.stringify(tests.filter((t) => t.finalized).map((t) => t.evidences.map((e) => e.uid || null))));
    ok(antes === despues, 'las pruebas finalizadas no cambiaron al abrirlas (no se les inventa identificador a las evidencias viejas)');

    // Una prueba finalizada no se puede editar en pantalla
    await p.evaluate(() => selectTest('t0')); await esperar(1500);
    await p.evaluate(() => { tests[0].evidences[0]._imgFailed = true; renderWorkArea(); }); await esperar(300);
    const editables = await p.evaluate(() => [...document.querySelectorAll('#workArea input:not([type=hidden]), #workArea textarea, #workArea select')]
      .filter((e) => !e.disabled && !e.readOnly).map((e) => (e.id || e.className || e.tagName) + ':' + e.type));
    ok(editables.length === 0, 'una prueba finalizada no tiene campos editables (' + JSON.stringify(editables) + ')');
    const botones = await p.evaluate(() => [...document.querySelectorAll('#workArea button')].filter((b) => !b.disabled).map((b) => b.textContent.trim().slice(0, 30)));
    ok(!botones.some((b) => /Eliminar|Editar|Cambiar|Duplicar|Mover|Insertar/.test(b)), 'una prueba finalizada no ofrece botones para cambiar o borrar evidencias (' + JSON.stringify(botones) + ')');
    // Una edicion real en una prueba NO finalizada sigue enviandose: se edita una evidencia por el cuadro de edicion y despues se cambia de prueba
    await p.evaluate(() => selectTest('t3')); await esperar(1500);
    posts.length = 0;
    await p.evaluate(() => {
      editEvidence(0);
      document.getElementById('editDescription').value = 'Descripcion escrita por la persona';
      document.getElementById('editOperacion').value = 'Operacion probada';
      return saveEditedEvidence();
    });
    await esperar(3000);
    ok(posts.some((x) => /\/executions\/t3$/.test(x)), 'una edicion real de una prueba en curso manda su ejecucion (' + JSON.stringify(posts) + ')');
    await p.evaluate(() => selectTest('t2')); await esperar(2500);
    ok(posts.filter((x) => /\/executions\//.test(x)).length === 1, 'cambiar de prueba despues no manda otra ejecucion');
    ok((await p.evaluate(() => tests[3].evidences[0].description)) === 'Descripcion escrita por la persona', 'lo editado sigue en la prueba');
    await ctx.close();
  } catch (err) { console.log('ERROR', err && err.stack || err); fallos++; }
  finally {
    try { if (browser) await browser.close(); } catch (_) {}
    try { srv.kill(); } catch (_) {}
  }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
