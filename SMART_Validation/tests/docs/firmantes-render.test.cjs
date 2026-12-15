// Task 4: bloque "Firmas electronicas" en el PDF del editor, solo cuando data._sealedSigners trae firmantes.
// Servidor aislado, pagina clasica sin proyecto; se captura la definicion que recibe pdfMake.createPdf.
const B = require('../defectos/_base_defectos.cjs');
const c = B.contadores('firmantes-render');

(async () => {
  const S = await B.levantar();
  let browser;
  try {
    const urs = B.fixture('urs-drp-sis-001');
    browser = await B.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const p = await ctx.newPage();
    await p.goto(`${S.base}/index.html?embed=1`, { waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => window.SVLegacy && window.ValidationSuite && document.readyState === 'complete', null, { timeout: 60000 });
    await B.esperar(1500);
    await p.evaluate(() => {
      window.__docDefs = [];
      pdfMake.createPdf = function (dd) { window.__docDefs.push(JSON.stringify(dd)); return { getBlob: (cb) => cb(new Blob(['x'])), open() {}, download() {} }; };
    });
    const render = async (data) => {
      await p.evaluate(async (d) => { await window.ValidationSuite.renderDocument(d, { download: false }); }, data);
      return p.evaluate(() => window.__docDefs[window.__docDefs.length - 1]);
    };
    const HASH = 'ABCDEF0123456789ZZZZ0123456789ABCDEF0123456789ZZZZ0123456789AB';
    // fecha fija (no el reloj): el titulo del bloque depende de la fecha de la ultima firma (corte 2026-12-16 00:00 -03:00)
    const ahora = Math.floor(Date.parse('2026-12-20T12:00:00-03:00') / 1000);
    const CORTE = Math.floor(Date.parse('2026-12-16T00:00:00-03:00') / 1000);
    const f1 = { doc_type: 'URS', round_status: 'sealed', phase: 'approval', signed_at: ahora, role_label: 'Aprobador', display_name: 'Ana Aprobadora', signature_name: 'Ana A.', username: 'ana', audit_hash: HASH };
    const f2 = { doc_type: 'URS', round_status: 'sealed', phase: 'approval', signed_at: ahora, role_label: 'Revisor', display_name: 'Beto Revisor', username: 'beto', json_hash: 'JSONHASH' + HASH };
    const LEY = 'Firmado electrónicamente. El documento sellado no puede modificarse.';

    const a = await render(JSON.parse(JSON.stringify(urs)));
    c.ok(!a.includes('Firmas electrónicas') && !a.includes('Firmado electrónicamente'), '(a) sin _sealedSigners no hay bloque ni leyenda');
    const a2 = await render(Object.assign(JSON.parse(JSON.stringify(urs)), { _sealedSigners: [] }));
    c.ok(a2 === a, '(a2) con _sealedSigners vacio la definicion es identica a la de sin dato');

    const b = await render(Object.assign(JSON.parse(JSON.stringify(urs)), { _sealedSigners: [f1, f2] }));
    c.ok(b.includes('Firmas electrónicas (Omega)'), '(b) titulo del bloque');
    c.ok(b.includes('Ana Aprobadora') && b.includes('Beto Revisor'), '(b) ambos nombres');
    c.ok(b.includes('Ana A.'), '(b) firma en cursiva con signature_name');
    c.ok(b.includes(HASH), '(b) huella completa audit_hash');
    c.ok(b.includes('JSONHASH' + HASH), '(b) json_hash cuando no hay audit_hash');
    c.ok(b.includes(LEY), '(b) leyenda');
    c.ok(b.includes('DancingScript'), '(b) fuente cursiva');

    // titulo segun la fecha de la firma mas reciente: los sellados viejos salen EXACTAMENTE como antes
    const VIEJO = 'Firmas electrónicas (Suite de Revisión y Firmas)';
    const con = (firmas, extra) => render(Object.assign(JSON.parse(JSON.stringify(urs)), { _sealedSigners: firmas }, extra || {}));
    const viejo = await con([Object.assign({}, f1, { signed_at: CORTE - 1 }), Object.assign({}, f2, { signed_at: CORTE - 86400 })]);
    c.ok(viejo.includes(VIEJO) && !viejo.includes('(Omega)'), '(c) sellado anterior al corte: titulo de siempre');
    const justo = await con([Object.assign({}, f1, { signed_at: CORTE })]);
    c.ok(justo.includes('Firmas electrónicas (Omega)') && !justo.includes('Suite de Revisión'), '(c) firma justo en el corte: titulo nuevo');
    const mixto = await con([Object.assign({}, f1, { signed_at: CORTE - 100 }), Object.assign({}, f2, { signed_at: CORTE + 100 })]);
    c.ok(mixto.includes('Firmas electrónicas (Omega)'), '(c) manda la firma mas reciente: una posterior al corte da el titulo nuevo');
    const sinFecha = await con([Object.assign({}, f1, { signed_at: undefined }), Object.assign({}, f2, { signed_at: 'x' })]);
    c.ok(sinFecha.includes(VIEJO), '(c) sin fecha valida: titulo de siempre');
    const blViejo = await con([Object.assign({}, f1, { signed_at: CORTE - 1 })], { _marcaBlanca: true, _marcaBlancaNombre: 'Lab' });
    c.ok(blViejo.includes(VIEJO), '(c) marca blanca con sellado viejo: como estaba antes (titulo de siempre)');
    const blNuevo = await con([Object.assign({}, f1, { signed_at: CORTE + 1 })], { _marcaBlanca: true, _marcaBlancaNombre: 'Lab' });
    c.ok(blNuevo.includes('Firmas electrónicas') && !blNuevo.includes('Omega') && !blNuevo.includes('Suite de Revisión') && !blNuevo.includes('Firmas electrónicas ('), '(c) marca blanca con sellado nuevo: sin paréntesis ni producto');
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); c.fallos++; }
  finally {
    if (browser) await browser.close().catch(() => {});
    c.ok(await S.detener(), 'servidor detenido');
  }
  process.exit(c.fin());
})();
