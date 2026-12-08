// Prueba e2e del panel Agentes (panel derecho, esqueleto): pagina clasica directa e incrustada.
// Servidor aislado (sin autenticacion, base y datos en carpeta temporal), datos inventados, un solo navegador.
const fs = require('fs'), path = require('path'), os = require('os');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;
const hasta = async (f, ms = 30000, paso = 250) => { const t = Date.now(); while (Date.now() - t < ms) { const v = await f(); if (v) return v; await esperar(paso); } return null; };
const CAPTURA = process.env.SV_CAPTURA_AGENTES || '';
const CLAVE = 'smartValidation.agentsPanel.collapsed';

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_agentes_'));
  const guion = path.join(tmp, 'guion.json'), descripcion = path.join(tmp, 'descripcion.txt');
  execFileSync(A.PY, [path.join(__dirname, '_guion_agentes.py'), guion, descripcion]);
  ok(fs.existsSync(guion) && fs.existsSync(descripcion), 'guion y descripcion de prueba escritos');
  ok(A.archivosLimpios(['js/agents-panel.js']).length === 0, 'js/agents-panel.js sin innerHTML, estilos en linea, diálogos ni colores literales');

  const s = await A.arrancar({ auth: false, env: { AGENTES_GUION: guion } });
  let apagado = null, browser;
  try {
    ok(true, 'servidor aislado arriba en ' + s.port);
    browser = await A.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1600, height: 900 } });
    const errores = [];
    const abrir = async (base, url) => {
      const p = await ctx.newPage();
      p.on('pageerror', e => errores.push(String(e)));
      p.on('console', m => { if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) errores.push('consola: ' + m.text()); });
      await p.goto(base + url, { waitUntil: 'domcontentloaded' });
      await p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects, null, { timeout: 30000 });
      return p;
    };
    const caja = (p, sel) => p.evaluate((q) => { const e = document.querySelector(q); if (!e) return null; const r = e.getBoundingClientRect(); return { x: r.x, w: r.width, h: r.height, d: getComputedStyle(e).display }; }, sel);
    const abrirDoc = (p, tipo) => p.evaluate((t) => {
      const code = t + '-001';
      if (!window.packageDocs.some(d => d.code === code)) window.packageDocs.push({ type: t, code, version: '1', data: { type: t, document: { code, title: 'Documento de prueba' } } });
      openValidationSuite();
      const sel = document.getElementById('vsProjectDocSelector');
      sel.value = 'pkg-' + window.packageDocs.findIndex(d => d.code === code);
      sel.dispatchEvent(new Event('change', { bubbles: true }));
    }, tipo);
    const txt = (p, sel) => p.evaluate((q) => { const e = document.querySelector(q); return e ? e.textContent.trim() : null; }, sel);

    // Siembra: un proyecto con su descripcion guardada.
    const sem = await abrir(s.base, '/index.html');
    await esperar(2500);
    await sem.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Planilla de estabilidad' }).catch(() => {}));
    await esperar(3500); await sem.waitForLoadState('domcontentloaded');
    const PID = await hasta(() => sem.evaluate(() => window.ValidationSuite.projects.getActiveId()));
    ok(!!PID, 'proyecto creado');
    const put = await fetch(s.base + '/api/projects/' + PID + '/descripcion', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ descripcion_sistema: fs.readFileSync(descripcion, 'utf8') }) });
    ok(put.ok, 'descripcion de prueba guardada (HTTP ' + put.status + ')');
    await sem.close();

    for (const [etiqueta, url] of [['directa', '/index.html'], ['incrustada', '/index.html?embed=1']]) {
      let p = await abrir(s.base, url);
      await p.evaluate((k) => localStorage.removeItem(k), CLAVE);
      await p.reload({ waitUntil: 'domcontentloaded' });
      await hasta(() => p.evaluate(() => { const e = document.getElementById('agentsPanel'); return e && !e.hidden; }), 30000);
      ok(await p.evaluate(() => { const e = document.getElementById('agentsPanel'); return !!e && !e.hidden && getComputedStyle(e).display !== 'none'; }), `(${etiqueta}) el panel existe y esta visible`);
      ok(await p.evaluate(() => document.getElementById('agentsPanel').getAttribute('aria-label') === 'Agentes' && document.getElementById('agentsPanelTitle').textContent.trim() === 'Agentes'), `(${etiqueta}) titulo Agentes`);
      await esperar(500);
      ok(Math.round((await caja(p, '#agentsPanel')).w) === 40, `(${etiqueta}) cerrado mide 40 px`);
      ok(await p.getAttribute('#btnToggleAgents', 'aria-expanded') === 'false', `(${etiqueta}) el boton dice cerrado`);

      await p.click('#btnToggleAgents'); await esperar(500);
      const ab = await caja(p, '#agentsPanel');
      ok(Math.round(ab.w) === 320, `(${etiqueta}) abierto mide 320 px (mide ${ab.w})`);
      ok(await p.getAttribute('#btnToggleAgents', 'aria-expanded') === 'true', `(${etiqueta}) el boton dice abierto`);
      ok(await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), `(${etiqueta}) sin desborde horizontal`);

      // Sin documento abierto: etapa «inicio», Gampi.
      ok(await txt(p, '#agentsPanelBody .ap-nombre') === 'Gampi', `(${etiqueta}) en el inicio el agente es Gampi`);

      if (CAPTURA && etiqueta === 'directa') {
        await hasta(() => p.evaluate(() => { const e = document.getElementById('splashScreen'); return !e || getComputedStyle(e).display === 'none' || getComputedStyle(e).visibility === 'hidden' || e.classList.contains('splash-removed'); }), 20000);
        await esperar(1500);
        await p.screenshot({ path: CAPTURA });
      }

      // Se recuerda abierto tras recargar.
      await p.reload({ waitUntil: 'domcontentloaded' });
      await hasta(() => p.evaluate(() => { const e = document.getElementById('agentsPanel'); return e && !e.hidden; }), 30000);
      await esperar(800);
      ok(!(await p.evaluate(() => document.getElementById('agentsPanel').classList.contains('collapsed'))), `(${etiqueta}) tras recargar sigue abierto`);

      // Documento HLRA abierto.
      await abrirDoc(p, 'HLRA');
      await hasta(async () => await txt(p, '#agentsPanelBody .ap-nombre') === 'Gampi' && await p.evaluate(() => window.vsDocumentoAbierto && (window.vsDocumentoAbierto() || {}).type === 'HLRA'), 10000);
      ok(await p.evaluate(() => (window.vsDocumentoAbierto() || {}).type) === 'HLRA', `(${etiqueta}) vsDocumentoAbierto informa HLRA`);
      ok(await txt(p, '#agentsPanelBody .ap-nombre') === 'Gampi' && await txt(p, '#agentsPanelBody .ap-linea') === 'Categoría GAMP del sistema', `(${etiqueta}) con HLRA: Gampi y su linea`);
      ok(await p.locator('#agentsPanel .ap-avatar svg').count() === 1 && await p.locator('#agentsPanel .ap-avatar svg circle').count() >= 1, `(${etiqueta}) el avatar es un svg dentro del panel`);
      ok(await p.locator('#agentsPanelBody .ap-vacio').count() === 0, `(${etiqueta}) con HLRA no aparece el aviso de etapa sin agente`);

      // Documento URS abierto: sin agente.
      await p.evaluate(() => { closeValidationSuite(); vsClearEditor(); });   // sin tocar el selector: evita el aviso de cambios sin guardar
      await abrirDoc(p, 'URS');
      await hasta(() => p.locator('#agentsPanelBody .ap-vacio').count(), 10000);
      ok(await txt(p, '#agentsPanelBody .ap-vacio') === 'Esta etapa no tiene agente', `(${etiqueta}) con URS: «Esta etapa no tiene agente»`);
      ok(await p.locator('#agentsPanelBody .ap-nombre, #agentsPanelBody .ap-avatar, #agentsPanelBody .ap-card').count() === 0, `(${etiqueta}) con URS el panel no tiene nada mas`);

      // Cerrar el editor vuelve al inicio.
      await p.evaluate(() => closeValidationSuite());
      await hasta(async () => await txt(p, '#agentsPanelBody .ap-nombre') === 'Gampi', 10000);
      ok(await txt(p, '#agentsPanelBody .ap-nombre') === 'Gampi', `(${etiqueta}) al cerrar el editor vuelve la etapa de inicio`);

      // Regla de espacio: a 1100 px abrir Agentes cierra Conclusiones; a 1700 quedan las dos.
      await p.evaluate(() => { localStorage.setItem('smartValidation.conclusionsPanel.collapsed', '1'); });
      await p.setViewportSize({ width: 1100, height: 900 }); await esperar(400);
      if (!(await p.evaluate(() => document.getElementById('conclusionsPanel').classList.contains('collapsed')))) await p.click('#btnToggleConclusions');
      await p.click('#btnToggleConclusions'); await esperar(500);
      if (await p.evaluate(() => document.getElementById('agentsPanel').classList.contains('collapsed'))) await p.click('#btnToggleAgents');
      await esperar(700);
      ok(await p.evaluate(() => document.getElementById('conclusionsPanel').classList.contains('collapsed') && !document.getElementById('agentsPanel').classList.contains('collapsed')), `(${etiqueta}) a 1100 px abrir Agentes cierra Conclusiones`);
      await p.click('#btnToggleConclusions'); await esperar(700);
      ok(await p.evaluate(() => !document.getElementById('conclusionsPanel').classList.contains('collapsed') && document.getElementById('agentsPanel').classList.contains('collapsed')), `(${etiqueta}) a 1100 px abrir Conclusiones cierra Agentes`);
      // Con la barra lateral abierta, dos paneles dejan 680 px a 1600 y 780 px a 1700: a 1700 caben las dos.
      await p.setViewportSize({ width: 1700, height: 900 }); await esperar(400);
      await p.click('#btnToggleAgents'); await esperar(700);
      ok(await p.evaluate(() => !document.getElementById('conclusionsPanel').classList.contains('collapsed') && !document.getElementById('agentsPanel').classList.contains('collapsed')), `(${etiqueta}) a 1700 px quedan las dos abiertas`);
      await p.close();
    }

    // ── Tarjetas de descripcion y consentimiento (proyecto nuevo, sin descripcion) ──
    const TEXTO_BASE = fs.readFileSync(descripcion, 'utf8');
    const TEXTO = '<b>x</b> ' + TEXTO_BASE;   // el HTML pegado debe verse como texto
    const DIR_CAPTURAS = process.env.SV_CAPTURA_TARJETAS || '';
    const sem2 = await abrir(s.base, '/index.html');
    await esperar(2500);
    await sem2.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Sistema de pesadas' }).catch(() => {}));
    await esperar(3500); await sem2.waitForLoadState('domcontentloaded');
    const PID2 = await hasta(() => sem2.evaluate(() => window.ValidationSuite.projects.getActiveId()));
    await sem2.close();
    ok(!!PID2 && PID2 !== PID, 'segundo proyecto creado, sin descripcion');
    const api = async (metodo, ruta, cuerpo) => { const r = await fetch(s.base + '/api/projects/' + PID2 + ruta, { method: metodo, headers: { 'Content-Type': 'application/json' }, body: cuerpo ? JSON.stringify(cuerpo) : undefined }); return { status: r.status, data: await r.json().catch(() => ({})) }; };
    const consola = [];
    const q = await abrir(s.base, '/index.html');
    q.on('console', m => consola.push(m.text()));
    await q.evaluate((k) => { localStorage.setItem(k, '0'); localStorage.setItem('smartValidation.conclusionsPanel.collapsed', '1'); }, CLAVE);   // Conclusiones cerrado: abierto a 1600 px dejaria angosta el area y cerraria Agentes
    await q.reload({ waitUntil: 'domcontentloaded' });
    await hasta(() => q.locator('#agentsPanelBody .ap-card-descripcion textarea').count(), 30000);
    await hasta(() => q.evaluate(() => { const e = document.getElementById('splashScreen'); return !e || getComputedStyle(e).display === 'none' || getComputedStyle(e).visibility === 'hidden' || e.classList.contains('splash-removed'); }), 20000);
    await esperar(800);
    ok(await txt(q, '#agentsPanelBody .ap-card-titulo') === 'Falta la descripción', 'sin descripcion: tarjeta «Falta la descripción»');
    ok(await txt(q, '#agentsPanelBody .ap-contador') === '0 de 200 caracteres (faltan 200)', 'sin descripcion: contador en cero');
    ok(await q.locator('#agentsPanelBody .ap-card-descripcion .ap-btn-primario').isDisabled(), 'con el cuadro vacio no se puede guardar');
    const area = q.locator('#agentsPanelBody textarea');
    await area.fill('a'.repeat(50));
    ok(await txt(q, '#agentsPanelBody .ap-contador') === '50 de 200 caracteres (faltan 150)', 'escribir 50 caracteres: faltan 150');
    await area.fill('a\u{1F600}b');
    ok(/^3 de 200 caracteres \(faltan 197\)$/.test(await txt(q, '#agentsPanelBody .ap-contador')), 'un emoji cuenta como un caracter');
    await area.fill('a'.repeat(8001));
    ok(await q.locator('#agentsPanelBody .ap-card-descripcion .ap-btn-primario').isDisabled() && /sobran 1\)/.test(await txt(q, '#agentsPanelBody .ap-contador')), 'sobre 8000 el boton Guardar queda bloqueado');
    await area.fill('a'.repeat(50));
    ok((await api('GET', '/descripcion')).data.chars === 0, 'escribir no guarda nada: la base sigue sin descripcion');
    if (DIR_CAPTURAS) { await area.fill(TEXTO_BASE.slice(0, 50)); await q.locator('#agentsPanel').screenshot({ path: path.join(DIR_CAPTURAS, 'task-11-descripcion.png') }); await area.fill('a'.repeat(50)); }

    // Sin respuesta del servidor: aviso y el cuadro conserva lo escrito.
    await q.route('**/descripcion', (r) => r.request().method() === 'PUT' ? r.abort() : r.continue());
    await q.click('#agentsPanelBody .ap-btn-primario');
    await hasta(() => q.locator('#agentsPanelBody .ap-aviso').count(), 10000);
    ok(/No hubo respuesta/.test(await txt(q, '#agentsPanelBody .ap-aviso') || '') && await area.inputValue() === 'a'.repeat(50), 'sin respuesta del servidor: aviso y el cuadro conserva lo escrito');
    await q.unroute('**/descripcion');

    // Guardar con menos de 200 esta permitido, pero sigue en «Falta la descripción».
    await q.click('#agentsPanelBody .ap-btn-primario');
    await hasta(async () => (await api('GET', '/descripcion')).data.chars === 50, 10000);
    ok((await api('GET', '/descripcion')).data.chars === 50, 'guardar 50 caracteres queda permitido (la base tiene 50)');
    await esperar(600);
    ok(await txt(q, '#agentsPanelBody .ap-card-titulo') === 'Falta la descripción' && await txt(q, '#agentsPanelBody .ap-contador') === '50 de 200 caracteres (faltan 150)', 'con 50 guardados sigue en «Falta la descripción»');

    // Pegar la descripcion completa y guardar: pasa al consentimiento.
    await q.locator('#agentsPanelBody textarea').fill(TEXTO);
    await q.click('#agentsPanelBody .ap-btn-primario');
    await hasta(() => q.locator('#agentsPanelBody .ap-card-consentimiento').count(), 10000);
    ok(await txt(q, '#agentsPanelBody .ap-card-titulo') === 'Falta el consentimiento', 'con 300 o mas caracteres pasa a «Falta el consentimiento»');
    const g = await api('GET', '/descripcion');
    ok(g.data.descripcion === TEXTO.trim(), 'la base tiene la descripcion pegada');
    const est = (await api('GET', '/agentes/estado')).data;
    ok(await txt(q, '#agentsPanelBody .ap-card-consentimiento .ap-pre') === est.consentimiento.texto, 'el texto de consentimiento mostrado es el del servidor');
    if (DIR_CAPTURAS) await q.locator('#agentsPanel').screenshot({ path: path.join(DIR_CAPTURAS, 'task-11-consentimiento.png') });
    await q.click('#agentsPanelBody .ap-btn-primario');
    await hasta(() => q.locator('#agentsPanelBody .ap-card-listo').count(), 10000);
    ok(await txt(q, '#agentsPanelBody .ap-card-titulo') === 'Listo para correr', '«Acepto» lleva a «Listo para correr»');
    const est2 = (await api('GET', '/agentes/estado')).data;
    ok(est2.consentimiento.vigente === true && est2.consentimiento.usuario === 'dev', 'la base tiene el consentimiento con usuario dev');
    ok(/^Se envía al proveedor de IA; aceptado el \d{1,2}\/\d{1,2}\/\d{4} por dev$/.test(await txt(q, '#agentsPanelBody .ap-consent-linea') || ''), 'la linea del consentimiento dice fecha y usuario');
    ok(/caracteres$/.test(await txt(q, '#agentsPanelBody .ap-meta') || '') && (await txt(q, '#agentsPanelBody .ap-previa')).startsWith('<b>x</b> '), 'la vista previa muestra el HTML como texto');
    ok(await q.locator('#agentsPanelBody b').count() === 0, 'el HTML pegado no crea elementos en el panel');
    if (DIR_CAPTURAS) await q.locator('#agentsPanel').screenshot({ path: path.join(DIR_CAPTURAS, 'task-11-listo.png') });

    // Editar y cancelar; editar y guardar con el mismo PUT.
    await q.click('#agentsPanelBody .ap-card-listo .ap-btn-secundario');
    await hasta(() => q.locator('#agentsPanelBody textarea').count(), 5000);
    ok(await q.locator('#agentsPanelBody textarea').inputValue() === TEXTO.trim(), 'Editar muestra el texto guardado');
    await q.locator('#agentsPanelBody .ap-btn-secundario').click();
    ok(await q.locator('#agentsPanelBody .ap-card-listo').count() === 1, 'Cancelar vuelve a «Listo para correr»');
    await q.click('#agentsPanelBody .ap-card-listo .ap-btn-secundario');
    await q.locator('#agentsPanelBody textarea').fill(TEXTO + ' Fin.');
    await q.click('#agentsPanelBody .ap-btn-primario');
    await hasta(async () => (await api('GET', '/descripcion')).data.descripcion.endsWith('Fin.'), 10000);
    ok((await api('GET', '/descripcion')).data.descripcion.endsWith('Fin.'), 'Editar y guardar actualiza la descripcion');
    await hasta(() => q.locator('#agentsPanelBody .ap-card-listo').count(), 10000);

    // La descripcion no queda en la consola, en el almacenamiento local ni en la direccion.
    const fraseUnica = 'planillas de papel';
    ok(!consola.some(t => t.includes(fraseUnica)), 'la descripcion no se escribe en la consola');
    ok(await q.evaluate((f) => !JSON.stringify(Object.assign({}, localStorage)).includes(f) && !location.href.includes(f), fraseUnica), 'la descripcion no esta en localStorage ni en la direccion');

    // Retirar el consentimiento vuelve a la tarjeta de consentimiento.
    await q.click('#agentsPanelBody .ap-card-listo .ap-btn-secundario >> nth=1');
    await hasta(() => q.locator('#agentsPanelBody .ap-card-consentimiento').count(), 10000);
    ok(await txt(q, '#agentsPanelBody .ap-card-titulo') === 'Falta el consentimiento' && (await api('GET', '/agentes/estado')).data.consentimiento.dado === false, 'Retirar consentimiento vuelve a su tarjeta y la base queda sin consentimiento');
    await q.click('#agentsPanelBody .ap-btn-primario');
    await hasta(() => q.locator('#agentsPanelBody .ap-card-listo').count(), 10000);

    // Proyecto que solo vive en el navegador (fila borrada en el servidor): mensaje de sincronizar, sin excepcion.
    execFileSync(A.PY, ['-c', "import sqlite3,sys; c=sqlite3.connect(sys.argv[1], timeout=10); c.execute('DELETE FROM projects WHERE id=?', (sys.argv[2],)); c.commit()", s.dbPath, PID2]);
    await q.click('#agentsPanelBody .ap-card-listo .ap-btn-secundario >> nth=1');
    await hasta(() => q.locator('#agentsPanelBody .ap-aviso').count(), 10000);
    ok(await txt(q, '#agentsPanelBody .ap-aviso') === 'Este proyecto todavía no está en el servidor. Sincronizalo (Subir al servidor) y volvé a abrir el panel.', 'proyecto ausente del servidor: mensaje de sincronizar');
    ok(await q.locator('#agentsPanelBody .ap-card-listo').count() === 1, 'con el proyecto ausente la tarjeta sigue en pantalla');
    await q.close();

    // Agentes apagados: el panel se ve, con la tarjeta «No disponible».
    apagado = await A.arrancar({ auth: false, env: { AGENTES_GUION: guion, AGENTES_HABILITADOS: '0' } });
    const p2 = await abrir(apagado.base, '/index.html');
    await esperar(2500);
    await p2.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Planilla de lotes' }).catch(() => {}));
    await esperar(3500); await p2.waitForLoadState('domcontentloaded');
    ok(!!(await hasta(() => p2.evaluate(() => window.ValidationSuite.projects.getActiveId()))), 'proyecto creado en el servidor con agentes apagados');
    const descTexto = fs.readFileSync(descripcion, 'utf8');
    await p2.evaluate((k) => localStorage.setItem(k, '0'), CLAVE);
    await p2.reload({ waitUntil: 'domcontentloaded' });
    await hasta(() => p2.locator('#agentsPanelBody .ap-nodisponible').count(), 30000);
    await hasta(() => p2.evaluate(() => { const e = document.getElementById('splashScreen'); return !e || getComputedStyle(e).display === 'none' || getComputedStyle(e).visibility === 'hidden' || e.classList.contains('splash-removed'); }), 20000);
    await esperar(800);
    ok(await p2.evaluate(() => !document.getElementById('agentsPanel').hidden), 'agentes apagados: el panel se ve');
    ok(/No disponible/.test(await txt(p2, '#agentsPanelBody .ap-nodisponible') || '') && await txt(p2, '#agentsPanelBody .ap-nombre') === 'Gampi', 'agentes apagados: cabecera de Gampi y tarjeta «No disponible»');
    // Apagados: la descripcion y el consentimiento siguen a mano (solo «Clasificar» quedara bloqueado).
    ok(await p2.locator('#agentsPanelBody .ap-card-descripcion textarea').count() === 1, 'agentes apagados: la tarjeta de descripcion se puede usar');
    await p2.locator('#agentsPanelBody textarea').fill(descTexto);
    await p2.click('#agentsPanelBody .ap-btn-primario');
    await hasta(() => p2.locator('#agentsPanelBody .ap-card-consentimiento').count(), 10000);
    ok(await p2.locator('#agentsPanelBody .ap-nodisponible').count() === 1 && await p2.locator('#agentsPanelBody .ap-card-consentimiento').count() === 1, 'agentes apagados: guardar la descripcion pasa al consentimiento y el aviso sigue');
    await p2.click('#agentsPanelBody .ap-card-consentimiento .ap-btn-primario');
    await hasta(() => p2.locator('#agentsPanelBody .ap-card-listo').count(), 10000);
    ok(await p2.locator('#agentsPanelBody .ap-nodisponible').count() === 1 && await p2.locator('#agentsPanelBody .ap-card-listo').count() === 1 && await txt(p2, '#agentsPanelBody .ap-card-listo .ap-card-titulo') === 'Descripción y consentimiento al día', 'agentes apagados: el consentimiento se puede dar y la tarjeta queda al dia (sin «Listo para correr»)');
    await p2.close();

    ok(errores.length === 0, 'sin errores de pagina ni de consola' + (errores.length ? ' ' + JSON.stringify(errores) : ''));
  } catch (e) {
    console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    const parado = await s.detener();
    ok(parado, 'servidor detenido (puerto ' + s.port + ' sin escucha)');
    if (apagado) ok(await apagado.detener(), 'servidor con agentes apagados detenido');
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (_) {}
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
