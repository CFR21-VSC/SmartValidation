// Aviso de comentarios pendientes de la Suite de Firmas en el editor: sin lista de comentarios, solo
// "N comentarios pendientes en la Suite de Firmas" (numero real de firmas-comments) y un clic que abre la Suite.
// Servidor aislado; la respuesta de Firmas se simula con page.route.
const B = require('../defectos/_base_defectos.cjs');
const c = B.contadores('firmas-aviso');

(async () => {
  const S = await B.levantar();
  let browser;
  try {
    const urs = B.fixture('urs-drp-sis-001');
    const id = await B.crearProyecto(S.base, { name: 'Proyecto aviso', system_name: 'AV-1', cliente: 'X', gamp_category: '4' }, [urs]);
    browser = await B.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const p = await B.abrirClasica(ctx, S.base, id);
    p.on('dialog', d => d.accept().catch(() => {}));
    c.ok(await p.evaluate(() => !document.getElementById('vsFirmasPanel') && !document.getElementById('vsBtnFirmasComments')
      && typeof window.openFirmasPanel === 'undefined' && typeof window.closeFirmasPanel === 'undefined'), 'ya no existe la lista/ventana de comentarios de Firmas');

    const respuesta = (comments) => p.route('**/api/projects/' + id + '/documents/*/firmas-comments', rt =>
      rt.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, comments }) }));
    await respuesta([{ resolved: 0 }, { resolved: 1 }, { resolved: false }]);
    await p.evaluate(() => window.openProjectDocEditor(window.packageDocs.find(d => d.type === 'URS').code));
    await p.waitForFunction(() => { const e = document.getElementById('vsJsonEditor'); return e && /"type":\s*"URS"/.test(e.value); }, null, { timeout: 15000 });
    await p.waitForFunction(() => { const a = document.getElementById('vsFirmasAviso'); return a && a.style.display !== 'none'; }, null, { timeout: 8000 }).catch(() => {});
    const texto = await p.evaluate(() => { const a = document.getElementById('vsFirmasAviso'); return a && a.style.display !== 'none' ? a.textContent : null; });
    c.ok(texto === '2 comentarios pendientes en la Suite de Firmas', 'el aviso muestra el numero de pendientes: ' + texto);

    await p.evaluate(() => { window.__abiertas = []; window.open = (u) => { window.__abiertas.push(u); return null; }; });
    await p.route('**/api/config', rt => rt.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ firmas_url: 'http://127.0.0.1:1/firmas-prueba' }) }));
    await p.evaluate(() => document.getElementById('vsFirmasAviso').click());
    await B.esperar(500);
    c.ok((await p.evaluate(() => window.__abiertas)).join() === 'http://127.0.0.1:1/firmas-prueba', 'el clic abre la Suite de Firmas configurada');

    await p.unroute('**/api/projects/' + id + '/documents/*/firmas-comments');
    await respuesta([{ resolved: 1 }]);
    await p.evaluate(() => window._vsRefreshFirmasAviso());
    await B.esperar(500);
    c.ok(await p.evaluate(() => document.getElementById('vsFirmasAviso').style.display === 'none'), 'sin pendientes el aviso se oculta');
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); c.fallos++; }
  finally {
    if (browser) await browser.close().catch(() => {});
    c.ok(await S.detener(), 'servidor detenido (puerto ' + S.port + ' sin escucha)');
  }
  process.exit(c.fin());
})();
