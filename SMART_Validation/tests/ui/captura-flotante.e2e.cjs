// Prueba e2e de la barra flotante de captura DENTRO del marco (app.html incrusta la clasica en un iframe).
// Desde un iframe el navegador no deja abrir la ventana Document Picture-in-Picture: la clasica se lo pide al marco
// (mensaje del mismo origen) y el marco se la entrega. Aca la ventana flotante se simula con una ventana emergente
// real (la flotante verdadera no la expone Playwright) y la captura con un contador. Servidor aislado, un solo navegador.
process.env.SV_PUERTO_BASE = process.env.SV_PUERTO_BASE || '12720';
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;
const P1 = '11111111-1111-4111-8111-111111111111';
const SNAP = {
  version: '3.0', systemInfo: { systemName: 'PLA-001', gampCategory: '4', cliente: 'Cliente de prueba' },
  protocols: [{ id: 'pr1', code: 'PIQ-001', name: 'Protocolo de prueba', finalized: false }],
  groups: [{ id: 'g1', name: 'Grupo de prueba', protocolId: 'pr1', finalized: false }],
  tests: [{ id: 't1', tcId: 'TC-IQ-001', name: 'Prueba uno', groupId: 'g1', finalized: false,
    evidences: [{ step: 1, uid: 'u1', description: 'Pendiente', isEmpty: true }, { step: 2, uid: 'u2', description: 'Pendiente', isEmpty: true }] }],
  projectData: {}, packageDocs: []
};

(async () => {
  const s = await A.arrancar({ auth: true });
  let browser;
  try {
    ok(s.port >= 12720 && s.port < 12770, 'servidor aislado en el puerto de prueba ' + s.port);
    A.sembrar(s.dbPath, { pass: A.PASS, users: [{ u: 'adm', d: 'Usuario de prueba', role: 'admin' }], projects: [[P1, 'Planilla de estabilidad', 'PLA-001']] });
    const cookie = await A.login(s.base, 'adm');
    const r = await fetch(s.base + '/api/projects/' + P1 + '/snapshot', { method: 'POST', headers: { 'Content-Type': 'application/json', Cookie: 'smart_token=' + cookie, Origin: s.base }, body: JSON.stringify({ snapshot: SNAP, projectName: 'Planilla de estabilidad', baseRev: 0 }) });
    ok(r.ok, 'proyecto de prueba con snapshot');

    browser = await A.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    await ctx.addCookies([{ name: 'smart_token', value: cookie, url: s.base }]);
    const p = await ctx.newPage();
    const errores = [];
    p.on('pageerror', e => errores.push(String(e)));
    const popups = [];
    ctx.on('page', pg => { if (pg !== p) popups.push(pg); });
    await p.goto(s.base + '/app.html#proyectos', { waitUntil: 'domcontentloaded' });
    await p.waitForSelector('#sv-nav .sv-nav__usuario', { timeout: 20000 });
    await p.evaluate((h) => { location.hash = h; }, '#proyecto/' + P1 + '/ejecucion');
    await p.waitForSelector('iframe.sv-clasica__marco', { state: 'visible', timeout: 30000 });
    const frame = () => p.frames().find(f => /index\.html/.test(f.url()));
    await p.waitForFunction(() => { const c = document.querySelector('.sv-clasica'); return c && c.dataset.estado === 'listo'; }, null, { timeout: 60000 }).catch(() => {});
    const f = frame();
    await f.waitForFunction(() => typeof capturaTeclaDecision === 'function' && typeof tests !== 'undefined' && !!window.SVCaptura, null, { timeout: 30000 });
    ok(await f.evaluate(() => window.parent !== window), 'la clasica corre dentro de un iframe del marco');

    // --- PiP simulado en el documento de nivel superior (el marco) ---
    await p.evaluate(() => {
      window.__pip = { llamadas: 0, orden: [], modo: 'ok' };
      const dpip = {
        window: null,
        requestWindow: async () => {
          window.__pip.llamadas++; window.__pip.orden.push('pip');
          if (window.__pip.modo === 'rechaza') { const e = new Error('sin gesto'); e.name = 'NotAllowedError'; throw e; }
          const w = window.open('about:blank', '_blank', 'width=260,height=70');
          dpip.window = w; return w;
        }
      };
      Object.defineProperty(window, 'documentPictureInPicture', { configurable: true, value: dpip });
    });
    // Sesion de captura simulada + captura reemplazada por un contador
    const preparar = () => f.evaluate(() => {
      window.__n = 0; window.captureNextEmpty = () => { window.__n++; };
      tests = [{ id: 'T1', name: 'Prueba uno', evidences: [{ step: 1, isEmpty: true, description: 'Evidencia pendiente' }, { step: 2, isEmpty: true, description: 'Evidencia pendiente' }] }];
      activeTestId = 'T1';
      captureSession = { stream: { getVideoTracks: () => [{ readyState: 'live' }], getTracks: () => [] }, video: null, active: true, windowName: 'Ventana de prueba' };
      localStorage.clear();
      updateCaptureSessionBanner();
    });
    await preparar();
    const banner = f.locator('#capture-session-banner');
    ok(await banner.isVisible(), '(1) la barra de sesion se ve en el marco');
    const boton = f.locator('#capture-session-banner .csb-pip');
    ok((await boton.textContent()).trim() === 'Llevar a la otra ventana', '(1b) el boton se llama "Llevar a la otra ventana"');
    ok(await boton.isEnabled(), '(1c) el boton esta habilitado');
    ok(/Llevar a la otra ventana/.test(await f.locator('#csb-ayuda').textContent()), '(1d) hay una linea de ayuda que lo senala');
    ok(await f.evaluate(() => { const r = document.querySelector('.csb-pip').compareDocumentPosition(document.getElementById('csb-manual')); return !!(r & Node.DOCUMENT_POSITION_FOLLOWING); }), '(1e) el boton va antes que los controles de captura');
    ok(await f.evaluate(() => capturaPref(CAPTURA_PREF_FLOTANTE_AUTO)) === true, '(1f) "Flotante auto" es si por defecto');

    // (2) pedido desde el iframe: llega al marco, se abre la flotante y la barra se lleva
    const esperaPopup = () => new Promise((res) => { const t = setInterval(() => { if (popups.length) { clearInterval(t); res(popups[popups.length - 1]); } }, 50); setTimeout(() => { clearInterval(t); res(null); }, 6000); });
    const [pop] = await Promise.all([esperaPopup(), boton.click()]);
    ok(!!pop, '(2) al tocar "Llevar a la otra ventana" el marco abre la ventana flotante');
    ok(await p.evaluate(() => window.__pip.llamadas) === 1, '(2b) el marco la pidio una sola vez');
    await pop.waitForSelector('#pip-btn-capture', { timeout: 6000 });
    ok(true, '(2c) la barra (boton Capturar) se dibujo dentro de la flotante');
    ok(/Paso 001 \/ 2/.test(await pop.textContent('#pip-paso')), '(2d) la flotante muestra el paso a capturar');
    await f.waitForFunction(() => document.getElementById('capture-session-banner').classList.contains('csb-llevada'), null, { timeout: 3000 });
    ok((await boton.textContent()).trim() === 'Traer de vuelta', '(2e) en la clasica el boton pasa a "Traer de vuelta"');
    ok(await f.locator('#csb-manual').isHidden(), '(2f) la barra completa ya no ocupa lugar en SMART Validation');

    // (3) clics y teclas de la flotante disparan la captura en la clasica
    await pop.click('#pip-btn-capture');
    ok(await f.evaluate(() => window.__n) === 1, '(3) clic en Capturar de la flotante captura en la clasica');
    await pop.focus('#pip-btn-capture'); await pop.keyboard.press('Space');
    ok(await f.evaluate(() => window.__n) === 2, '(3b) Espacio en la flotante captura (una sola vez)');
    await pop.keyboard.press('F9');
    ok(await f.evaluate(() => window.__n) === 3, '(3c) F9 en la flotante captura');
    await pop.click('#pip-btn-nota');
    ok(await f.evaluate(() => capturaPref(CAPTURA_PREF_NOTA)) === false && /no/.test(await pop.textContent('#pip-btn-nota')), '(3d) el interruptor de Nota funciona dentro de la flotante');
    await pop.click('#pip-btn-nota');

    // (4) cerrar la flotante con su X: la barra vuelve y la sesion sigue
    await pop.close();
    await f.waitForFunction(() => !document.getElementById('capture-session-banner').classList.contains('csb-llevada'), null, { timeout: 4000 });
    ok(await f.evaluate(() => captureSession.active === true && pipWindow === null), '(4) al cerrar la flotante la sesion sigue y no queda referencia');
    ok(await f.locator('#csb-manual').isVisible() && (await boton.textContent()).trim() === 'Llevar a la otra ventana', '(4b) la barra vuelve a SMART Validation');

    // (5) se puede volver a llevar, y "Traer de vuelta" la cierra
    popups.length = 0;
    const [pop2] = await Promise.all([esperaPopup(), boton.click()]);
    ok(!!pop2 && await p.evaluate(() => window.__pip.llamadas) === 2, '(5) se puede volver a llevar la barra');
    await pop2.waitForSelector('#pip-btn-capture');
    await f.waitForFunction(() => document.getElementById('capture-session-banner').classList.contains('csb-llevada'));
    await boton.click();
    await f.waitForFunction(() => !document.getElementById('capture-session-banner').classList.contains('csb-llevada'), null, { timeout: 4000 });
    ok(pop2.isClosed() || await pop2.evaluate(() => window.closed).catch(() => true), '(5b) "Traer de vuelta" cierra la flotante');

    // (6) al terminar la sesion se cierra la flotante
    popups.length = 0;
    const [pop3] = await Promise.all([esperaPopup(), boton.click()]);
    await pop3.waitForSelector('#pip-btn-capture');
    await f.evaluate(() => stopCaptureSession(true));
    await esperar(600);
    ok(pop3.isClosed(), '(6) al terminar la sesion se cierra la flotante');

    // (7) mensajes que el marco debe ignorar: otro origen / otra ventana / tipo no permitido
    await preparar();
    const antes = await p.evaluate(() => window.__pip.llamadas);
    await p.evaluate(() => { window.postMessage({ sv: 'captura-flotante', accion: 'abrir' }, '*'); }); // del propio marco, no del iframe
    await p.evaluate(() => new Promise((res) => {
      const i = document.createElement('iframe'); i.setAttribute('sandbox', 'allow-scripts');
      i.srcdoc = '<script>parent.postMessage({sv:"captura-flotante",accion:"abrir"},"*")<\/script>';
      i.onload = () => setTimeout(res, 400); document.body.appendChild(i);
    }));
    await f.evaluate(() => { parent.postMessage({ sv: 'captura-flotante', accion: 'cerrar' }, location.origin); parent.postMessage({ sv: 'captura-flotante' }, location.origin); parent.postMessage({ sv: 'otra-cosa', accion: 'abrir' }, location.origin); });
    await esperar(500);
    ok(await p.evaluate(() => window.__pip.llamadas) === antes, '(7) origen invalido, otra ventana o tipo/accion no permitidos se ignoran (no abre nada)');
    ok(popups.length === 0 || popups.every(x => x.isClosed()), '(7b) no quedo ninguna flotante abierta');

    // (8) rechazo del navegador (sin gesto): no hay error de pagina, hay aviso y la barra queda donde estaba
    await p.evaluate(() => { window.__pip.modo = 'rechaza'; });
    await boton.click();
    await esperar(600);
    ok(await f.evaluate(() => !document.getElementById('capture-session-banner').classList.contains('csb-llevada') && pipWindow === null), '(8) si el navegador rechaza, la barra queda en SMART Validation');
    ok(/No se pudo abrir la barra flotante/.test(await f.evaluate(() => document.body.innerText)), '(8b) se avisa que no se pudo abrir');
    await p.evaluate(() => { window.__pip.modo = 'ok'; });

    // (9) al iniciar la sesion se pide la flotante ANTES del selector de pantalla (mismo gesto)
    await f.evaluate(() => {
      captureSession = { stream: null, video: null, active: false, windowName: '' };
      updateCaptureSessionBanner();
      const c = document.createElement('canvas'); c.width = 16; c.height = 16; const g = c.getContext('2d'); let k = 0; setInterval(() => { g.fillStyle = (k++ % 2) ? '#000' : '#fff'; g.fillRect(0, 0, 16, 16); }, 100);
      navigator.mediaDevices.getDisplayMedia = async () => { parent.__pip.orden.push('gdm'); if (window.__cancela) { const e = new Error('cancelado'); e.name = 'AbortError'; throw e; } return c.captureStream(5); };
    });
    popups.length = 0;
    await p.evaluate(() => { window.__pip.orden.length = 0; });
    const iniciada = await Promise.race([f.evaluate(() => ensureCaptureSession()), esperar(15000).then(() => 'colgado')]);
    ok(iniciada === true, '(9) la sesion se inicia');
    ok(JSON.stringify(await p.evaluate(() => window.__pip.orden)) === '["pip","gdm"]', '(9b) la flotante se pide antes del selector de pantalla');
    await esperar(300);
    ok(await f.evaluate(() => pipWindow !== null && !pipWindow.closed), '(9c) la flotante queda abierta al iniciar la sesion');
    await f.evaluate(() => stopCaptureSession(true));
    await esperar(500);

    // (9d) selector cancelado: se cierra la flotante
    await f.evaluate(() => { window.__cancela = true; });
    popups.length = 0;
    const cancelada = await Promise.race([f.evaluate(() => ensureCaptureSession()), esperar(15000).then(() => 'colgado')]);
    await esperar(500);
    ok(cancelada === false && await f.evaluate(() => pipWindow === null || pipWindow.closed), '(9d) si se cancela el selector, la flotante abierta de antemano se cierra');
    await f.evaluate(() => { window.__cancela = false; });

    // (9e) preferencia "flotante auto" apagada: no la abre sola y deja la ayuda
    await f.evaluate(() => localStorage.setItem('sv_captura_flotante_auto', '0'));
    await p.evaluate(() => { window.__pip.orden.length = 0; });
    await Promise.race([f.evaluate(() => ensureCaptureSession()), esperar(15000).then(() => 'colgado')]);
    ok(JSON.stringify(await p.evaluate(() => window.__pip.orden)) === '["gdm"]', '(9e) con "Flotante auto: no" no se abre sola');
    ok(/Llevar a la otra ventana/.test(await f.locator('#csb-ayuda').textContent()), '(9f) queda la ayuda de una linea para llevarla a mano');
    await f.evaluate(() => { localStorage.removeItem('sv_captura_flotante_auto'); stopCaptureSession(true); });

    // (10) recargar la clasica cierra la flotante (sus botones ya no tendrian quien los atienda)
    await preparar();
    popups.length = 0;
    const [pop4] = await Promise.all([esperaPopup(), boton.click()]);
    await pop4.waitForSelector('#pip-btn-capture');
    await f.evaluate(() => { location.reload(); });
    await esperar(1500);
    ok(pop4.isClosed(), '(10) al recargarse la clasica se cierra la flotante');
    await p.waitForFunction(() => { const c = document.querySelector('.sv-clasica'); return c && c.dataset.estado === 'listo'; }, null, { timeout: 60000 }).catch(() => {});

    // (11) navegador sin Document Picture-in-Picture: aviso claro, boton deshabilitado, sin error de pagina
    const f2 = frame();
    await f2.waitForFunction(() => typeof capturaTeclaDecision === 'function' && !!window.SVCaptura, null, { timeout: 30000 });
    await f2.evaluate(() => {
      for (let o = window; o; o = Object.getPrototypeOf(o)) { try { delete o.documentPictureInPicture; } catch (_) {} }
      tests = [{ id: 'T1', name: 'Prueba uno', evidences: [{ step: 1, isEmpty: true, description: 'x' }] }]; activeTestId = 'T1';
      captureSession = { stream: { getVideoTracks: () => [{ readyState: 'live' }], getTracks: () => [] }, video: null, active: true, windowName: 'Ventana de prueba' };
      updateCaptureSessionBanner();
    });
    ok(await f2.evaluate(() => !('documentPictureInPicture' in window)), '(11) (preparacion) el navegador simulado no tiene la ventana flotante');
    const b2 = f2.locator('#capture-session-banner .csb-pip');
    ok(await b2.isDisabled(), '(11b) el boton queda deshabilitado');
    ok(/Chrome o Edge/.test(await f2.locator('#csb-ayuda').textContent()) && /ráfaga automática/.test(await f2.locator('#csb-ayuda').textContent()), '(11c) se muestra la ayuda: usa Chrome o Edge, o la rafaga automatica');
    ok(/Chrome o Edge/.test(await b2.getAttribute('title')), '(11d) el boton lo explica en su ayuda');
    await f2.evaluate(() => { openCapturePiP(); });
    await esperar(300);
    ok(/Tu navegador no permite la barra flotante/.test(await f2.evaluate(() => document.body.innerText)), '(11e) pedirla igual muestra el aviso (no falla en silencio)');
    ok(await f2.evaluate(() => pipWindow === null), '(11f) no se abre nada');

    ok(errores.length === 0, '(12) ningun error de pagina durante toda la prueba' + (errores.length ? ': ' + errores.join(' | ') : ''));
  } finally {
    if (browser) await browser.close();
    ok(await s.detener(), 'servidor de prueba detenido');
  }
  console.log(fallos ? '\nFALLARON ' + fallos : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
