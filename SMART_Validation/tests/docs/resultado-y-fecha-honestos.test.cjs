// Honestidad de datos en lo que muestra y exporta el gestor, sin servidor ni puertos (Chromium sin cabeza, datos ficticios):
//   1. Un resultado que nadie cargo NO aparece como «PASA»: se ve «Sin resultado» y no suma como aprobado.
//   2. La fecha rotulada «captura» es la de captura real (`captureTimestamp`); sin ella, el rotulo dice «carga» y muestra `timestamp`.
// Uso: node tests/docs/resultado-y-fecha-honestos.test.cjs
const fs = require('fs');
const path = require('path');
const E = require('./_informe-evidencias-base.cjs');
const M = require('./_motor-pdf.cjs');
const { fuenteGestor } = require('../_fuentes-gestor.cjs');

let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };

// ---- estatica: el gestor ya no supone PASA para un resultado no cargado
{
  const lm = fuenteGestor().replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');
  const malos = (lm.match(/resultado\s*\|\|\s*'PASA'/g) || []).length + (lm.match(/resultado:\s*'PASA'/g) || []).length
    + (lm.match(/!evidence\.resultado[^;\n]*=\s*'PASA'/g) || []).length;
  ok(malos === 0, 'logica-modular.js: sin «resultado || \'PASA\'», sin «resultado: \'PASA\'» por defecto ni «si no hay resultado, PASA» (' + malos + ')');
}

// Extrae una funcion de primer nivel (hasta la siguiente declaracion o comentario de bloque en columna 0)
function funcion(src, nombre) {
  const i = src.indexOf('function ' + nombre + '(');
  if (i < 0) throw new Error('no esta ' + nombre);
  const resto = src.slice(i);
  const fin = /\r?\n(?:\/\*\*|function |async function |const |let )/.exec(resto.slice(10));
  return resto.slice(0, fin ? fin.index + 10 : resto.length);
}

(async () => {
  const h = await E.abrir();
  const P = h.page;
  try {
    // ---------- 1. resultado no cargado ----------
    await P.addScriptTag({ content: [
      "window.escUsuario = window.escapeHtml; window.numSeguro = (n) => Number(n) || 0;",
      "window.formatDateTime24h = (s) => 'F(' + s + ')'; window.tests = []; window.activeTestId = null;",
      "window.evidenceImageKey = (t, e) => 't_' + e.step; window._estadoImagenes = new Map(); window._textoEstadoImagen = () => '';",
      "window.escapeJsAttr = (s) => String(s); window.lockReasonForTest = () => ''; window.isTestLocked = () => false; window.imagenDeEvidencia = () => '';",
      funcion(fuenteGestor(), 'renderEvidenceItem')
    ].join('\n') });
    const html = await P.evaluate(() => {
      const base = { step: 1, isEmpty: false, description: 'd', operacion: 'o', image: 'data:image/png;base64,AAAA', timestamp: '2026-12-01T10:00:00Z' };
      const t = { id: 't1', finalized: false, evidences: [] };
      const r = {};
      try { r.sin = renderEvidenceItem(Object.assign({}, base, { resultado: '' }), 0, t); } catch (e) { r.err = String(e && e.message); }
      try { r.nada = renderEvidenceItem(Object.assign({}, base, { resultado: undefined }), 0, t); } catch (e) { r.err = String(e && e.message); }
      try { r.con = renderEvidenceItem(Object.assign({}, base, { resultado: 'PASA' }), 0, t); } catch (e) { r.err = String(e && e.message); }
      return r;
    });
    ok(!html.err, 'renderEvidenceItem corre en el arnes' + (html.err ? ': ' + html.err : ''));
    const badge = (h2) => { const m = /<span class="evidence-resultado ([^"]*)">([^<]*)<\/span>/.exec(h2 || ''); return m ? { clase: m[1], txt: m[2] } : null; };
    const bs = badge(html.sin), bn = badge(html.nada), bc = badge(html.con);
    ok(bs && bs.txt === 'Sin resultado' && !/\bpasa\b/.test(bs.clase), 'un paso con resultado vacio se muestra «Sin resultado», no «PASA» ' + JSON.stringify(bs));
    ok(bn && bn.txt === 'Sin resultado', 'un paso sin la clave resultado se muestra «Sin resultado» ' + JSON.stringify(bn));
    ok(bc && bc.txt === 'PASA' && bc.clase === 'pasa', 'un paso con PASA cargado sigue mostrandose PASA ' + JSON.stringify(bc));
    ok(html.sin && /Carga: F\(2026-12-01T10:00:00Z\)/.test(html.sin) && !/Captura:/.test(html.sin), 'sin fecha de captura, el paso rotula «Carga:» (y no «Captura:»)');

    // contadores: una prueba o evidencia sin resultado no suma como aprobada
    const est = await P.evaluate(() => ({
      pruebas: _pdfEstadisticasPruebas([{ resultado: 'PASA' }, { resultado: '' }, {}, { resultado: 'NO PASA' }]),
      txt: [_pdfResultadoTexto(''), _pdfResultadoTexto(undefined), _pdfResultadoTexto('PASA')]
    }));
    ok(est.pruebas.pasa === 1 && est.pruebas.sinResultado === 2 && est.pruebas.noPasa === 1, 'los totales de pruebas no cuentan como aprobada la que no tiene resultado ' + JSON.stringify(est.pruebas));
    ok(est.txt[0] === 'Sin resultado' && est.txt[1] === 'Sin resultado' && est.txt[2] === 'PASA', 'el texto de resultado del PDF dice «Sin resultado» cuando no hay');
    const ficha = await P.evaluate(() => JSON.stringify(_pdfFichaCaptura({ step: 1, resultado: '', timestamp: '2026-12-01T10:00:00Z' }, {}, 80)));
    ok(/Sin resultado/.test(ficha) && !/"PASA"/.test(ficha), 'la ficha de la captura del PDF dice «Sin resultado»');

    // ---------- 2. rotulo de la fecha ----------
    const fichas = await P.evaluate(() => {
      const f = (ev) => JSON.stringify(_pdfFichaCaptura(ev, {}, 80));
      return { conCaptura: f({ step: 1, resultado: 'PASA', timestamp: '2026-12-05T10:00:00Z', captureTimestamp: '2026-11-20T08:30:00Z' }),
               sinCaptura: f({ step: 1, resultado: 'PASA', timestamp: '2026-12-05T10:00:00Z' }) };
    });
    ok(/Fecha captura/.test(fichas.conCaptura) && !/Fecha de carga/.test(fichas.conCaptura), 'ficha PDF con captureTimestamp: rotulo «Fecha captura»');
    ok(/Fecha de carga/.test(fichas.sinCaptura) && !/Fecha captura/.test(fichas.sinCaptura), 'ficha PDF sin captureTimestamp: rotulo «Fecha de carga»');
    const celdas = await P.evaluate(() => {
      const t = (ev) => JSON.stringify(_pdfTablaEvidencias([{ evidencias: [ev] }], 'X'));
      return { con: t({ step: 1, resultado: 'PASA', timestamp: '2026-12-05T10:00:00Z', captureTimestamp: '2026-11-20T08:30:00Z' }),
               sin: t({ step: 1, resultado: 'PASA', timestamp: '2026-12-05T10:00:00Z' }) };
    });
    ok(!/\(carga\)/.test(celdas.con) && /\(carga\)/.test(celdas.sin), 'tabla de evidencias del PDF: la fecha lleva «(carga)» solo cuando no hay fecha de captura');

    // AEX (detalle por evidencia)
    const m = await M.abrir();
    try {
      const aex = M.leerFixture('aex-drp-sis-001');
      const doc = await m.page.evaluate((a) => {
        const cv = document.createElement('canvas'); cv.width = 60; cv.height = 40; const g = cv.getContext('2d'); g.fillStyle = '#888'; g.fillRect(0, 0, 60, 40);
        const img = cv.toDataURL('image/png');
        const reg = a.secciones.find((s) => s.tipo === 'aex-registro-tc');
        const base = { dictamen: 'PASS', image: img, dimensions: { width: 60, height: 40 } };
        reg.tests[0].evidencias = [
          Object.assign({}, base, { descripcion: 'CON-CAPTURA', timestamp: '2026-11-20T08:30:00Z', captureTimestamp: '2026-11-20T08:30:00Z' }),
          Object.assign({}, base, { descripcion: 'SIN-CAPTURA', timestamp: '2026-12-05T10:00:00Z', captureTimestamp: '' })
        ];
        return a;
      }, aex);
      const r = await m.dibujar(doc);
      ok(r.ok, 'el AEX se dibuja' + (r.ok ? '' : ': ' + r.error));
      if (r.ok) {
        const filas = await m.page.evaluate(() => {
          const out = [];
          (function rec(n) { if (n == null || typeof n !== 'object') return; if (Array.isArray(n)) { n.forEach(rec); return; }
            if (n.table && n.table.body) n.table.body.forEach((f) => { const t = JSON.stringify(f); if (/Fecha (captura|de carga)/.test(t)) out.push(t); });
            Object.keys(n).forEach((k) => { if (k !== 'image') rec(n[k]); }); })(window.__ultimo.definicion.content);
          return out;
        });
        const todo = filas.join('\n');
        ok(/Fecha captura/.test(todo) && /Fecha de carga/.test(todo), 'AEX: la evidencia con captureTimestamp sale con «Fecha captura» y la que no lo tiene con «Fecha de carga»');
        ok(/Fecha captura[\s\S]{0,400}?2026-11-20/.test(todo) && /Fecha de carga[\s\S]{0,400}?2026-12-05/.test(todo), 'AEX: cada rotulo acompana la fecha que corresponde');
      }
    } finally { await m.cerrar(); }
  } catch (e) { console.log('ERROR de la prueba:', e.stack || e); fallos++; }
  finally { await h.browser.close(); }
  console.log(fallos ? '\n' + fallos + ' FALLA(S)' : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
