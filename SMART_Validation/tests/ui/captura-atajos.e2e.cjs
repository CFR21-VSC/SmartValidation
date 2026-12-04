// Prueba del capturador de pantalla de la pagina clasica: atajo Espacio/F9, preferencias de nota y avisos,
// banner (interruptores, minimizar) y reglas de la ventana flotante. No pide pantalla real: simula la sesion y
// reemplaza la captura por un contador. Base aislada, nunca toca el servidor real.
const { spawn } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');
const { chromium } = require('../_playwright.cjs');
const { listoOFalla } = require('../_listo.cjs');

const SRV = path.resolve(__dirname, '..', '..');
const PY = require('../_playwright.cjs').pythonExe();
const libre = () => new Promise(r => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)); }); });
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

(async () => {
  const port = process.env.SV_TEST_PORT ? Number(process.env.SV_TEST_PORT) : await libre();
  if (port === 11294 || port === 11295) throw new Error('puerto prohibido');
  const base0 = process.env.SV_TMP_BASE || os.tmpdir();
  fs.mkdirSync(base0, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(base0, 'sv_captura_'));
  const env = { ...process.env, ALLOW_NO_AUTH: 'true', DB_PATH: path.join(tmp, 't.db'), DATA_DIR: tmp,
    DATABASE_URL: '', FIRMAS_BASE_URL: '', BRIDGE_API_KEY: '', PORT: String(port) };
  delete env.AUTH_SECRET_KEY;
  const log = fs.openSync(path.join(tmp, 'server.log'), 'w');
  const srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    let arriba = false;
    try { arriba = await listoOFalla(srv, base, port, path.join(tmp, 'server.log')); } catch (e) { console.log('FALLA ' + e.message); fallos++; }
    ok(arriba, 'servidor aislado arriba en ' + port);
    browser = await chromium.launch();
    const ctx = await browser.newContext();
    const p = await ctx.newPage();
    await p.goto(base + '/index.html?embed=1', { waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => typeof capturaTeclaDecision === 'function' && typeof tests !== 'undefined', null, { timeout: 20000 });
    await esperar(1000);

    // Preparacion: una prueba con 2 pasos vacios, sesion simulada y captura reemplazada por un contador.
    await p.evaluate(() => {
      window.__n = 0;
      window.captureNextEmpty = () => { window.__n++; };
      tests = [{ id: 'T1', name: 'Planilla de estabilidad', evidences: [
        { step: 1, isEmpty: true, description: 'Evidencia pendiente' }, { step: 2, isEmpty: true, description: 'Evidencia pendiente' }] }];
      activeTestId = 'T1';
      captureSession = { stream: { getVideoTracks: () => [{ readyState: 'live' }], getTracks: () => [] }, video: null, active: true, windowName: 'Ventana de prueba' };
      document.body.insertAdjacentHTML('beforeend',
        '<div id="zona-test" style="position:fixed;bottom:0;left:0;z-index:99999;background:#fff">' +
        '<input id="t-input"><textarea id="t-area"></textarea><select id="t-sel"><option>a</option></select>' +
        '<button id="t-btn" type="button">b</button><div id="t-edit" contenteditable="true">x</div>' +
        '<div id="t-rol" role="button" tabindex="0">r</div></div>');
      document.activeElement && document.activeElement.blur();
      localStorage.clear();
    });
    const n = () => p.evaluate(() => window.__n);
    const reset = () => p.evaluate(() => { window.__n = 0; });

    // (1) Espacio con foco fuera de campos captura y no desplaza la pagina
    await p.evaluate(() => document.body.focus());
    await p.keyboard.press('Space');
    ok(await n() === 1, '(1) Espacio con foco en el cuerpo captura una vez');
    const prevenido = await p.evaluate(() => { const e = new KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true }); document.body.dispatchEvent(e); return e.defaultPrevented; });
    ok(prevenido === true && await n() === 2, '(1b) al capturar se llama preventDefault');

    // (2) Espacio dentro de campos/selectores/botones/editables NO captura y conserva su accion normal
    await reset();
    for (const id of ['t-input', 't-area', 't-sel', 't-btn', 't-edit', 't-rol']) {
      await p.focus('#' + id);
      const r = await p.evaluate((i) => { const e = new KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true }); document.getElementById(i).dispatchEvent(e); return e.defaultPrevented; }, id);
      ok(r === false, '(2) Espacio en #' + id + ' no se intercepta');
    }
    await p.focus('#t-input'); await p.keyboard.type('a b');
    ok(await p.inputValue('#t-input') === 'a b', '(2b) se puede escribir espacios en un campo');
    ok(await n() === 0, '(2c) ninguna captura disparada desde campos');

    // (3) repeat se ignora; (4) captura en curso se ignora
    await p.evaluate(() => document.body.focus());
    await p.evaluate(() => { document.body.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', repeat: true, bubbles: true, cancelable: true })); });
    ok(await n() === 0, '(3) event.repeat no captura');
    await p.evaluate(() => { _captureBusy = true; });
    await p.keyboard.press('Space'); await p.keyboard.press('F9');
    ok(await n() === 0, '(4) con una captura en curso, Espacio y F9 se ignoran');
    await p.evaluate(() => { _captureBusy = false; });

    // (5) F9 sigue funcionando, aun dentro de un campo
    await p.focus('#t-input'); await p.keyboard.press('F9');
    ok(await n() === 1, '(5) F9 captura');

    // (6) sin sesion activa Espacio no hace nada
    await reset();
    await p.evaluate(() => { captureSession = { stream: null, video: null, active: false, windowName: '' }; document.body.focus(); });
    const r6 = await p.evaluate(() => { const e = new KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true }); document.body.dispatchEvent(e); return e.defaultPrevented; });
    ok(r6 === false && await n() === 0, '(6) sin sesion, Espacio no captura ni se intercepta');
    await p.evaluate(() => { captureSession = { stream: { getVideoTracks: () => [{ readyState: 'live' }], getTracks: () => [] }, video: null, active: true, windowName: 'Ventana de prueba' }; });

    // (6b) con modificadores no captura
    await p.evaluate(() => { document.body.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', ctrlKey: true, bubbles: true, cancelable: true })); });
    ok(await n() === 0, '(6b) Ctrl+Espacio no captura');

    // (7) ventana flotante: Espacio captura, salvo en un campo
    const flot = await p.evaluate(() => {
      const mk = (tag) => ({ key: ' ', repeat: false, target: { tagName: tag } });
      const ctx = { sesion: true, prueba: true, ocupado: false, enFlotante: true };
      return [capturaTeclaDecision(mk('BUTTON'), ctx).capturar, capturaTeclaDecision(mk('BODY'), ctx).capturar, capturaTeclaDecision(mk('INPUT'), ctx).capturar];
    });
    ok(flot[0] === true && flot[1] === true && flot[2] === false, '(7) flotante: Espacio captura en boton/cuerpo, no en un campo');

    // (8) la nota respeta la preferencia
    const flujo = async (nota) => p.evaluate(async (notaOn) => {
      localStorage.setItem('sv_captura_pedir_nota', notaOn ? '1' : '0');
      const o = { ensure: ensureCaptureSession, grab: grabFrame, fill: smartFillEmptyEvidence, snd: playShutterSound, quick: showQuickNoteInput };
      let pidio = 0;
      ensureCaptureSession = async () => true; grabFrame = async () => ({ dataURL: 'data:image/jpeg;base64,AAAA', width: 2, height: 2 });
      smartFillEmptyEvidence = async () => {}; playShutterSound = () => {}; showQuickNoteInput = async () => { pidio++; return ''; };
      try { await captureForStep(1); } finally {
        ensureCaptureSession = o.ensure; grabFrame = o.grab; smartFillEmptyEvidence = o.fill; playShutterSound = o.snd; showQuickNoteInput = o.quick;
      }
      return { pidio, busy: _captureBusy };
    }, nota);
    // captureNextEmpty esta reemplazada pero captureForStep es la real
    let f = await flujo(false);
    ok(f.pidio === 0 && f.busy === false, '(8) con nota apagada se guarda sin abrir el cuadro');
    f = await flujo(true);
    ok(f.pidio === 1 && f.busy === false, '(8b) con nota encendida (por defecto) se abre el cuadro');
    ok(await p.evaluate(() => { localStorage.clear(); return capturaPref('sv_captura_pedir_nota') && capturaPref('sv_captura_avisos'); }), '(8c) por defecto: nota si, avisos si');

    // (9) avisos: apagados ocultan exitos pero no errores
    const cuenta = () => p.evaluate(() => document.querySelectorAll('#notificationContainer .notification').length);
    await p.evaluate(() => { document.getElementById('notificationContainer').innerHTML = ''; localStorage.setItem('sv_captura_avisos', '0'); });
    await p.evaluate(() => capturaAviso('Sesion iniciada', 'success'));
    ok(await cuenta() === 0, '(9) avisos apagados: no aparece el aviso de exito');
    await p.evaluate(() => capturaAviso('No se pudo capturar', 'error'));
    ok(await cuenta() === 1, '(9b) avisos apagados: el error se muestra igual');
    await p.evaluate(() => { document.getElementById('notificationContainer').innerHTML = ''; localStorage.setItem('sv_captura_avisos', '1'); capturaAviso('Sesion iniciada', 'success'); });
    ok(await cuenta() === 1, '(9c) avisos encendidos: el exito aparece');

    await p.evaluate(() => document.getElementById('zona-test').remove());
    // (10) banner: rotulo del atajo, interruptores y minimizar
    await p.evaluate(() => { localStorage.clear(); updateCaptureSessionBanner(); });
    ok((await p.textContent('.csb-capture-now')).includes('Capturar (Espacio)'), '(10) el boton muestra "Capturar (Espacio)"');
    ok(await p.locator('#capture-session-banner').isVisible(), '(10b) banner visible con sesion');
    ok((await p.textContent('#csb-nota')).includes('sí') && (await p.textContent('#csb-avisos')).includes('sí'), '(10c) interruptores en "si" por defecto');
    await p.click('#csb-nota');
    ok(await p.evaluate(() => localStorage.getItem('sv_captura_pedir_nota')) === '0' && (await p.textContent('#csb-nota')).includes('no'), '(10d) el interruptor Nota guarda la preferencia');
    await p.click('#csb-avisos');
    ok(await p.evaluate(() => localStorage.getItem('sv_captura_avisos')) === '0', '(10e) el interruptor Avisos guarda la preferencia');
    await p.click('#csb-min');
    ok(await p.evaluate(() => document.getElementById('capture-session-banner').classList.contains('csb-minimizado')), '(10f) el banner se minimiza');
    ok(await p.locator('#capture-session-banner .csb-capture-now').isVisible() && await p.locator('#csb-toggles').isHidden(), '(10g) minimizado: queda Capturar y se ocultan los interruptores');
    await p.locator('#capture-session-banner').screenshot({ path: path.join(process.env.SV_CAPTURAS || tmp, 'banner-minimizado.png') });
    await p.click('#csb-min');
    ok(await p.locator('#csb-toggles').isVisible(), '(10h) expandir lo vuelve a mostrar');
    await p.locator('#capture-session-banner').screenshot({ path: path.join(process.env.SV_CAPTURAS || tmp, 'banner-expandido.png') });

    // (11) cuadro de nota: boton "No pedir mas nota" apaga la preferencia
    await p.evaluate(() => { localStorage.clear(); window.__nota = showQuickNoteInput(1); });
    await p.waitForSelector('#qno-never');
    await p.screenshot({ path: path.join(process.env.SV_CAPTURAS || tmp, 'nota-rapida.png') });
    await p.click('#qno-never');
    ok(await p.evaluate(() => localStorage.getItem('sv_captura_pedir_nota')) === '0' && await p.locator('#quick-note-overlay').count() === 0, '(11) "No pedir mas nota" apaga la preferencia y cierra el cuadro');

    // (12) nota desde la flotante: se pide DENTRO de la flotante, no en la pagina principal
    const flujoPip = (desdePip) => p.evaluate(async (dp) => {
      localStorage.setItem('sv_captura_pedir_nota', '1');
      const f = document.createElement('iframe'); f.id = 'fake-pip'; document.body.appendChild(f);
      f.contentDocument.body.innerHTML = '<div id="pip-barra"><button id="pip-btn-capture">c</button></div><div id="pip-nota-fila" hidden>' +
        '<span id="pip-nota-titulo"></span><span id="pip-nota-timer"></span><button id="pip-nota-skip">s</button><input id="pip-nota-input"></div>';
      pipWindow = f.contentWindow;
      const o = { ensure: ensureCaptureSession, grab: grabFrame, fill: smartFillEmptyEvidence, snd: playShutterSound, quick: showQuickNoteInput, pipN: showPipNoteInput, sync: _syncPipWindow };
      let principal = 0, flot = 0;
      ensureCaptureSession = async () => true; grabFrame = async () => ({ dataURL: 'data:image/jpeg;base64,AAAA', width: 2, height: 2 });
      smartFillEmptyEvidence = async () => {}; playShutterSound = () => {}; _syncPipWindow = () => {};
      showQuickNoteInput = async () => { principal++; return ''; }; showPipNoteInput = async () => { flot++; return ''; };
      try { if (dp) _captureDesdePip = true; await captureForStep(1); } finally {
        ensureCaptureSession = o.ensure; grabFrame = o.grab; smartFillEmptyEvidence = o.fill; playShutterSound = o.snd;
        showQuickNoteInput = o.quick; showPipNoteInput = o.pipN; _syncPipWindow = o.sync; pipWindow = null; f.remove();
      }
      return { principal, flot, desdePip: _captureDesdePip };
    }, desdePip);
    let r12 = await flujoPip(true);
    ok(r12.principal === 0 && r12.flot === 1 && r12.desdePip === false, '(12) origen flotante + nota activada: no se abre el cuadro de la pagina principal, se pide en la flotante');
    r12 = await flujoPip(false);
    ok(r12.principal === 1 && r12.flot === 0, '(12b) origen pagina principal: sigue el cuadro de siempre');
    const entrada = (tecla, escribir) => p.evaluate(async ([t, txt]) => {
      const f = document.createElement('iframe'); document.body.appendChild(f);
      f.contentDocument.body.innerHTML = '<div id="pip-barra"><button id="pip-btn-capture">c</button></div><div id="pip-nota-fila" hidden>' +
        '<span id="pip-nota-titulo"></span><span id="pip-nota-timer"></span><button id="pip-nota-skip">s</button><input id="pip-nota-input"></div>';
      pipWindow = f.contentWindow;
      const pr = showPipNoteInput(3);
      const d = f.contentDocument, inp = d.getElementById('pip-nota-input');
      const visible = !d.getElementById('pip-nota-fila').hidden && d.getElementById('pip-barra').hidden;
      const foco = d.activeElement === inp;
      inp.value = txt;
      // Espacio dentro del campo de nota no captura ni se intercepta
      const esp = capturaTeclaDecision({ key: ' ', repeat: false, target: inp }, { sesion: true, prueba: true, ocupado: false, enFlotante: true });
      inp.dispatchEvent(new f.contentWindow.KeyboardEvent('keydown', { key: t, bubbles: true, cancelable: true }));
      const val = await pr;
      const vuelve = d.getElementById('pip-nota-fila').hidden && !d.getElementById('pip-barra').hidden && d.activeElement === d.getElementById('pip-btn-capture');
      pipWindow = null; f.remove();
      return { visible, foco, espCapt: esp.capturar, espPrev: esp.prevenir, val, vuelve };
    }, [tecla, escribir]);
    let n1 = await entrada('Enter', '  observacion de prueba ');
    ok(n1.visible && n1.foco, '(12c) la nota reemplaza la barra y el campo toma el foco');
    ok(n1.espCapt === false && n1.espPrev === false, '(12d) Espacio dentro del campo de nota escribe un espacio (no captura)');
    ok(n1.val === 'observacion de prueba' && n1.vuelve, '(12e) Enter guarda la nota, vuelve la barra y el foco al boton Capturar');
    n1 = await entrada('Escape', 'algo');
    ok(n1.val === '' && n1.vuelve, '(12f) Escape = sin nota y vuelve la barra');
    n1 = await entrada('Enter', '   ');
    ok(n1.val === '', '(12g) nota vacia = sin nota');
  } catch (e) {
    console.log('FALLA excepcion: ' + e.message); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    srv.kill();
    await esperar(300);
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (_) {}
  }
  console.log(fallos ? 'RESULTADO: ' + fallos + ' falla(s)' : 'RESULTADO: todo OK');
  process.exit(fallos ? 1 : 0);
})();
