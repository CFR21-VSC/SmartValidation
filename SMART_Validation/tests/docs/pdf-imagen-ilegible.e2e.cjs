// El envoltorio de pdfMake de la pantalla clasica (js/logica-modular.js: conversion de imagenes + createPdf): una imagen que no se puede
// leer (WebP o PNG/JPEG danado) se reemplaza por un recuadro «Imagen ilegible (EV-###)» y se avisa cuantas fueron; un error de
// generacion rechaza la promesa (no queda solo en la consola, ni la pantalla esperando para siempre).
// Chromium sin servidor ni puertos. Uso: node SMART_Validation/tests/docs/pdf-imagen-ilegible.e2e.cjs
const fs = require('fs'), path = require('path');
const { chromium } = require('../_playwright.cjs');
const SV = path.resolve(__dirname, '..', '..');
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

function envoltorio() {
  const lm = process.env.SV_LOGICA ? fs.readFileSync(process.env.SV_LOGICA, 'utf8') : require('../_fuentes-gestor.cjs').fuenteGestor();
  const ini = lm.indexOf('const AEX_IMG_LADO_MAX');
  const m = /window\.pdfMake\.__imgLiviana = true;\r?\n\}\)\(\);/.exec(lm.slice(ini));
  return lm.slice(ini, ini + m.index + m[0].length);
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await (await browser.newContext()).newPage();
    page.on('console', (m) => { if (process.env.SV_DEBUG) console.log('[consola]', m.text().slice(0, 300)); });
    await page.route('https://sv.test/**', (r) => r.fulfill({ body: '<html><body></body></html>', contentType: 'text/html' }));
    await page.goto('https://sv.test/');
    for (const s of ['lib/pdfmake.min.js', 'lib/vfs_fonts.js']) await page.addScriptTag({ path: path.join(SV, s) });
    await page.evaluate(() => { window.__drp = []; window.drpAlert = (m, t, tipo) => { window.__drp.push({ m: String(m), t: t || '', tipo: tipo || '' }); return Promise.resolve(); }; });
    await page.addScriptTag({ content: envoltorio() });

    const r = await page.evaluate(async () => {
      const c = document.createElement('canvas'); c.width = 40; c.height = 20; const g = c.getContext('2d'); g.fillStyle = '#1e3a5f'; g.fillRect(0, 0, 40, 20);
      const bueno = c.toDataURL('image/png');
      const def = { content: [
        { text: 'Documento de prueba' },
        { image: bueno, width: 60 },
        { image: 'data:image/webp;base64,AAAAAAAAAAAAAAAA', fit: [100, 60], evidenciaId: 'EV-004' },
        { table: { body: [[{ image: 'data:image/png;base64,AAAAAAAAAAAAAAAA', fit: [100, 60], evidenciaId: 'EV-007' }]] } }
      ] };
      const out = { errorGeneracion: null };
      try {
        const bytes = await new Promise((res, rej) => { const p = window.pdfMake.createPdf(def).getBuffer((b) => res(b)); if (p && p.catch) p.catch(rej); });
        out.bytes = bytes ? bytes.length : 0;
        out.cabecera = bytes ? String.fromCharCode.apply(null, Array.from(bytes.slice(0, 4))) : '';
      } catch (e) { out.errorGeneracion = String(e && e.message || e); }
      const visto = new WeakSet();
      out.def = JSON.stringify(def.content, (k, v) => { if (v && typeof v === 'object') { if (visto.has(v)) return undefined; visto.add(v); } return v; }).replace(/data:image\/[a-z]+;base64,[A-Za-z0-9+/=]+/g, 'IMG');
      await new Promise((r) => setTimeout(r, 100));       // el aviso sale justo despues de terminar la generacion
      out.avisos = window.__drp.slice();
      // un error de generacion de verdad (fuente inexistente) debe rechazar la promesa y no quedar solo en la consola
      const malo = { content: [{ text: 'x', font: 'NoExiste' }] };
      const t0 = Date.now();
      out.rechazo = await Promise.race([
        new Promise((res) => { const p = window.pdfMake.createPdf(malo).getBuffer(() => res('genero')); if (p && p.catch) p.catch((e) => res('rechazo: ' + String(e && e.message || e).slice(0, 80))); }),
        new Promise((res) => setTimeout(() => res('colgado'), 15000))
      ]);
      out.ms = Date.now() - t0;
      // y si quien llama descarta el resultado (createPdf(def).download(nombre)), el error se muestra en pantalla
      window.__drp.length = 0;
      window.pdfMake.createPdf(malo).download('x.pdf');
      await new Promise((r) => setTimeout(r, 1500));
      out.sinManejar = window.__drp.slice();
      return out;
    });
    ok(!r.errorGeneracion && r.bytes > 500 && r.cabecera === '%PDF', 'con imagenes ilegibles el PDF se genera igual (' + r.bytes + ' bytes' + (r.errorGeneracion ? ', error: ' + r.errorGeneracion : '') + ')');
    ok(/Imagen ilegible \(EV-004\)/.test(r.def) && /Imagen ilegible \(EV-007\)/.test(r.def), 'cada imagen ilegible se reemplaza por un recuadro «Imagen ilegible (EV-###)»');
    ok((r.def.match(/"image":/g) || []).length === 1, 'la imagen legible queda como imagen (una sola)');
    ok(r.avisos.length === 1 && /2 imágenes/.test(r.avisos[0].m) && /EV-004/.test(r.avisos[0].m) && /EV-007/.test(r.avisos[0].m), 'se avisa al final cuantas hubo y cuales: ' + JSON.stringify(r.avisos.map(a => a.m)));
    ok(/^rechazo/.test(r.rechazo), 'un error de generacion rechaza la promesa en vez de quedar mudo (' + r.rechazo + ', ' + r.ms + ' ms)');
    ok(r.sinManejar.length === 1 && /No se pudo generar el PDF/.test(r.sinManejar[0].m) && r.sinManejar[0].tipo === 'error', 'un error de generacion que nadie recoge se muestra en pantalla: ' + JSON.stringify(r.sinManejar.map(a => a.m.slice(0, 60))));
  } catch (e) { ok(false, 'excepcion: ' + e.message); }
  finally { await browser.close(); }
  console.log(fallos ? 'pdf-imagen-ilegible: FALLARON ' + fallos : 'pdf-imagen-ilegible: TODO OK');
  process.exit(fallos ? 1 : 0);
})();
