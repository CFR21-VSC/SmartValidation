// Libro de Validacion del gestor (menu «Dossier y libros»): se arma en el navegador con pdfMake.
// Servidor aislado (tests/ui/_ayuda-pantallas.cjs), documentos y capturas INVENTADOS. Escala reducida a proposito (segundos);
// la medicion a escala real (cientos de paginas y de capturas) vive fuera del repo. Comprueba:
//   1. Camino feliz (Libro completo): se descarga UNA vez, el PDF tiene cada imagen UNA sola vez (las capturas del Tomo II
//      y el logo), se arma una sola vez (getBlob, sin download() aparte), el avance se ve en el modal y el modal se cierra.
//   2. Un segundo clic mientras se arma no lanza otro libro.
//   3. Si falla el armado: el modal se cierra, hay un mensaje claro, no se descarga nada y el siguiente intento funciona.
//   4. Tomo I y Tomo II por separado: cada uno se descarga y el Tomo II lleva una imagen por captura.
const path = require('path'), fs = require('fs');
const H = require('./_ayuda-pantallas.cjs');
const L = require('../docs/_muestra-libro.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const TIPOS = ['HLRA', 'URS', 'RA', 'PIQ', 'IIQ', 'VSR'];
const CAPTURAS = 8;
// Un PNG con transparencia (el logo, una captura chica que entra tal cual) lleva ademas su mascara como otro objeto de imagen.
const HOLGURA = 6;

(async () => {
  const srv = await H.arrancar({});
  let browser;
  try {
    browser = await H.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
    const p = await ctx.newPage();
    const errores = []; p.on('pageerror', (e) => errores.push(String(e)));
    await p.goto(srv.base + '/index.html', { waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => typeof downloadBookCompleto === 'function' && window.pdfMake && window.pdfMake.__imgLiviana, null, { timeout: 60000 });

    const docs = L.documentosDeMuestra(TIPOS.concat(['AEX']), ['URS']);
    await p.evaluate(({ docs, n }) => {
      const captura = (i) => {
        const cv = document.createElement('canvas'); cv.width = 800; cv.height = 450; const g = cv.getContext('2d');
        g.fillStyle = 'hsl(' + (i * 41 % 360) + ',35%,90%)'; g.fillRect(0, 0, 800, 450);
        for (let k = 0; k < 30; k++) { g.fillStyle = 'hsl(' + ((i * 17 + k * 31) % 360) + ',55%,' + (35 + k % 40) + '%)'; g.fillRect((k * 71 + i * 19) % 700, (k * 43 + i * 11) % 380, 40 + k, 20 + k % 30); }
        g.fillStyle = '#000'; g.font = '16px sans-serif'; for (let k = 0; k < 12; k++) g.fillText('Captura inventada ' + i + ' linea ' + k + ' ' + (i * 7919 + k * 104729), 12, 24 + k * 22);
        return cv.toDataURL('image/png');
      };
      const aex = docs.find((d) => d.type === 'AEX');
      const tests = aex.data.secciones.find((s) => s.tipo === 'aex-registro-tc').tests;
      for (let i = 0; i < n; i++) {
        const t = tests[i % tests.length]; t.evidencias = t.evidencias || [];
        const id = 'EV-' + String(i + 1).padStart(4, '0');
        t.evidencias.push({ id, image: captura(i), descripcion: 'Captura inventada ' + (i + 1), hash: (id + 'abcdef0123456789').repeat(8).slice(0, 64), criterioRef: 'Paso ' + (i % 5 + 1), timestamp: '2026-09-21 10:00', dictamen: 'PASS' });
      }
      window.packageDocs = docs;
      // Instrumentacion: metodos de pdfMake usados, avance del modal y bloqueo de descargas repetidas
      window.__m = { metodos: {}, avance: [] };
      const orig = pdfMake.createPdf;
      pdfMake.createPdf = function (...a) { const px = orig.apply(this, a); return new Proxy({}, { get: (_t, k) => (...args) => { window.__m.metodos[k] = (window.__m.metodos[k] || 0) + 1; return px[k](...args); } }); };
      new MutationObserver(() => { const t = (document.getElementById('bookGenSubtext') || {}).textContent; if (t && window.__m.avance[window.__m.avance.length - 1] !== t) window.__m.avance.push(t); })
        .observe(document.body, { subtree: true, childList: true, characterData: true });
    }, { docs, n: CAPTURAS });

    const descargas = [];
    p.on('download', async (d) => { const f = path.join(srv.tmp, 'libro-' + descargas.length + '.pdf'); await d.saveAs(f); descargas.push(f); });
    const modalVisible = () => p.evaluate(() => { const m = document.getElementById('modalBookGenerating'); return !!m && m.style.display !== 'none'; });
    const lanzar = async (fn, clics) => {
      await p.evaluate((f) => { window.__m.metodos = {}; window.__m.avance = []; window[f](); }, fn);
      await p.waitForSelector('#bcfBtnConfirm', { state: 'visible' });
      await p.click('#bcfBtnConfirm');
      for (let i = 1; i < (clics || 1); i++) await p.evaluate((f) => { window[f](); }, fn);   // clics repetidos mientras se arma
      await p.waitForFunction(() => { const m = document.getElementById('modalBookGenerating'); return m && m.style.display !== 'none'; }, null, { timeout: 15000 }).catch(() => {});
    };
    const esperarFin = async (ms) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) { if (!(await modalVisible()) && (await p.evaluate(() => (window.__m.metodos.getBlob || 0) > 0 || document.querySelector('.drp-dialog-overlay') !== null))) return true; await new Promise((r) => setTimeout(r, 500)); }
      return false;
    };
    const leer = (f) => { const t = fs.readFileSync(f); const s = t.toString('latin1'); return { bytes: t.length, pdf: s.slice(0, 5) === '%PDF-', imgs: (s.match(/\/Subtype \/Image/g) || []).length, paginas: (s.match(/\/Type \/Page\b(?!s)/g) || []).length }; };

    // ---- 1 y 2. Libro completo, con un clic de mas ----
    await lanzar('downloadBookCompleto', 2);
    ok(await modalVisible(), 'mientras arma, el modal de avance esta visible');
    ok(await esperarFin(240000), 'el armado termina y el modal se cierra');
    await new Promise((r) => setTimeout(r, 1500));
    const m1 = await p.evaluate(() => window.__m);
    ok(descargas.length === 1, 'se descargo exactamente UN PDF aunque se hizo clic dos veces (' + descargas.length + ')');
    ok(!m1.metodos.download && m1.metodos.getBlob === 1, 'se arma una sola vez: getBlob una vez y sin download() aparte (' + JSON.stringify(m1.metodos) + ')');
    ok(m1.avance.some((t) => /Acomodando las páginas/.test(t)) && m1.avance.some((t) => /1 de 2/.test(t)) && m1.avance.some((t) => /2 de 2/.test(t)), 'el avance muestra el acomodo y las dos pasadas (' + m1.avance.length + ' avisos)');
    if (descargas.length) {
      const r = leer(descargas[0]);
      ok(r.pdf && r.paginas > 20, 'es un PDF de varias paginas (' + r.paginas + ')');
      ok(r.imgs <= CAPTURAS + HOLGURA, 'cada imagen entra una vez: ' + r.imgs + ' imagenes para ' + CAPTURAS + ' capturas, el logo y sus mascaras de transparencia (el libro tiene ' + r.paginas + ' paginas con encabezado: con copias serian mas)');
      ok(r.imgs >= CAPTURAS, 'las capturas del Tomo II estan todas (' + r.imgs + ')');
    }

    // ---- 3. Falla: modal cerrado, mensaje claro, nada descargado, y el siguiente intento anda ----
    await p.evaluate(() => { window.__orig = pdfMake.createPdf; window.__n = 0; pdfMake.createPdf = function () { if (++window.__n >= 2) throw new Error('falla simulada del generador'); return window.__orig.apply(this, arguments); }; });
    const antes = descargas.length;
    await lanzar('downloadBookTomoI');
    ok(await esperarFin(60000), 'ante la falla el modal de avance se cierra');
    await p.waitForSelector('.drp-dialog-overlay', { timeout: 10000 }).catch(() => {});
    const msg = await p.evaluate(() => { const e = document.querySelector('.drp-dialog-overlay .drp-dialog-message'); return e ? e.textContent : ''; });
    ok(/No se pudo generar el libro/.test(msg) && /falla simulada/.test(msg), 'hay un mensaje claro con el motivo (' + msg.slice(0, 90) + ')');
    ok(descargas.length === antes, 'no se descargo nada');
    await p.evaluate(() => { const o = document.querySelector('.drp-dialog-overlay'); if (o) o.remove(); pdfMake.createPdf = window.__orig; });
    await lanzar('downloadBookTomoI');
    ok(await esperarFin(180000), 'tras la falla, un nuevo intento arma el libro');
    await new Promise((r) => setTimeout(r, 1500));
    ok(descargas.length === antes + 1, 'y se descarga (Tomo I)');
    if (descargas.length > antes) { const r = leer(descargas[antes]); ok(r.pdf && r.imgs <= 2, 'Tomo I: PDF valido con el logo una vez (' + r.imgs + ' imagenes, ' + r.paginas + ' paginas)'); }

    // ---- 4. Tomo II ----
    await lanzar('downloadBookTomoII');
    ok(await esperarFin(180000), 'el Tomo II termina');
    await new Promise((r) => setTimeout(r, 1500));
    ok(descargas.length === antes + 2, 'y se descarga (Tomo II)');
    if (descargas.length > antes + 1) { const r = leer(descargas[antes + 1]); ok(r.pdf && r.imgs >= CAPTURAS && r.imgs <= CAPTURAS + HOLGURA, 'Tomo II: una imagen por captura (' + r.imgs + ' imagenes, ' + r.paginas + ' paginas)'); }
    ok(errores.length === 0, 'sin errores de pagina' + (errores.length ? ': ' + errores[0] : ''));
  } catch (e) { fallos++; console.log('FALLA excepcion: ' + (e && e.stack || e)); }
  finally {
    if (browser) await browser.close();
    ok(await srv.detener(), 'servidor de prueba detenido');
  }
  console.log(fallos ? '\n' + fallos + ' FALLA(S)' : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
