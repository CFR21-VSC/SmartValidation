// DEFECTO A — "Firmantes sellados que nunca llegan al PDF".
// HOY FALLA (3 comprobaciones):
//  1) vsDownloadPDF / vsDownloadAllPDFs piden GET /api/projects/{id}/people-book y server.py no tiene esa ruta (la unica "people-book"
//     esta en la app de Firmas, con otra forma: /projects/{p}/documents/{t}/people-book y devuelve {events}, no {entries}); el servidor
//     contesta no-JSON/404 y el codigo lo traga en silencio (.catch(() => null)).
//  2) Aunque la ruta existiera, el PDF del editor no usa _sealedSigners: solo lo lee js/pdf-exportacion.js (exportacion de evidencias
//     clasica); ni document-renderer.js, ni template-base.js ni los templates lo leen. Se simula la respuesta del puente con page.route
//     y el firmante sellado igual no aparece en el PDF.
//  3) El render directo con data._sealedSigners tampoco muestra al firmante.
// Esta prueba esta escrita como el comportamiento CORRECTO (un documento con aprobacion sellada sale del editor con el firmante y el
// sello); pasara cuando se corrija.
const B = require('./_base_defectos.cjs');
const c = B.contadores('A firmantes en el PDF');

(async () => {
  const S = await B.levantar();
  let browser;
  try {
    const urs = B.fixture('urs-drp-sis-001');
    const id = await B.crearProyecto(S.base, { name: 'Proyecto A', system_name: 'A-1', cliente: 'X', gamp_category: '4' }, [urs]);

    // 1) la ruta del servidor
    const r = await fetch(`${S.base}/api/projects/${id}/people-book`);
    const txt = await r.text();
    let json = null; try { json = JSON.parse(txt); } catch (_) {}
    c.info(`GET /api/projects/{id}/people-book -> HTTP ${r.status}, content-type ${r.headers.get('content-type')}, cuerpo: ${txt.slice(0, 100).replace(/\s+/g, ' ')}`);
    c.ok(r.status === 200 && json && json.ok === true, '1) la ruta /api/projects/{id}/people-book existe y responde {ok:true} (HTTP ' + r.status + ')');

    browser = await B.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const NOMBRE = 'Firmante Sellado Prueba';
    const HASH = 'ABCDEF0123456789ZZZZ';
    const ahora = Math.floor(Date.now() / 1000);
    const entrada = { doc_type: 'URS', round_status: 'sealed', phase: 'approval', signed_at: ahora, role_label: 'Aprobador',
      display_name: NOMBRE, username: 'firmante.prueba', audit_hash: HASH };

    const p = await B.abrirClasica(ctx, S.base, id);
    p.on('dialog', d => d.accept().catch(() => {}));
    // captura el documento que se le entrega a pdfMake en lugar de generar el PDF
    await p.evaluate(() => {
      window.__docDefs = [];
      pdfMake.createPdf = function (dd) { window.__docDefs.push(JSON.stringify(dd)); return { getBlob: (cb) => cb(new Blob(['x'])), open() {}, download() {} }; };
    });
    const textosFirma = (s) => (s.match(/"text":"[^"]*(?:[Ff]irm|[Ss]ell|Aprob)[^"]*"/g) || []).slice(0, 8);

    // 3) render directo con _sealedSigners
    await p.evaluate(async ([u, e]) => { await window.ValidationSuite.renderDocument(Object.assign({}, u, { _sealedSigners: [e] }), { download: false }); }, [urs, entrada]);
    const directo = await p.evaluate(() => window.__docDefs[window.__docDefs.length - 1]);
    c.info('texto de firmas en el PDF (render directo): ' + JSON.stringify(textosFirma(directo)));
    c.ok(directo.includes(NOMBRE) || directo.includes(HASH), '3) el render con _sealedSigners muestra al firmante o su sello');

    // 2) el editor con la ruta simulada
    await p.route('**/api/projects/' + id + '/people-book', rt => rt.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, entries: [entrada] }) }));
    await p.evaluate(() => window.openProjectDocEditor(window.packageDocs.find(d => d.type === 'URS').code));
    await p.waitForFunction(() => { const e = document.getElementById('vsJsonEditor'); return e && /"type":\s*"URS"/.test(e.value); }, null, { timeout: 15000 });
    await p.evaluate(() => { window.__docDefs.length = 0; });
    await p.evaluate(() => window.vsDownloadPDF());
    await B.esperar(1500);
    const delEditor = await p.evaluate(() => window.__docDefs[window.__docDefs.length - 1] || '');
    c.ok(delEditor.length > 0, '2) vsDownloadPDF genero un PDF');
    c.info('texto de firmas en el PDF del editor: ' + JSON.stringify(textosFirma(delEditor)));
    c.ok(delEditor.includes(NOMBRE) || delEditor.includes(HASH), '2) con el puente simulado devolviendo un firmante sellado, el PDF del editor lo muestra');

    // Descargar todos
    await p.evaluate(() => { window.__docDefs.length = 0; });
    await p.evaluate(() => window.vsDownloadAllPDFs());
    await B.esperar(2500);
    const todos = await p.evaluate(() => window.__docDefs.join('\n'));
    c.ok(todos.includes(NOMBRE) || todos.includes(HASH), '2b) vsDownloadAllPDFs tampoco incluye al firmante sellado');
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); c.fallos++; }
  finally {
    if (browser) await browser.close().catch(() => {});
    const parado = await S.detener();
    c.ok(parado, 'servidor detenido (puerto ' + S.port + ' sin escucha)');
  }
  process.exit(c.fin());
})();
