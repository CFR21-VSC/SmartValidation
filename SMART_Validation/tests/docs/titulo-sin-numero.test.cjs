// Titulo de seccion sin numero: una seccion con "numero": null es un titulo SIN numero (core/shared-renderers.js, createSectionNumberer).
// Ninguna plantilla puede dibujar «null. TITULO» ni «undefined. TITULO»: el titulo sale solo. Tambien con numero "" o ausente (se numera con el contador).
// Sin servidor: carga el motor en un Chromium sin cabeza (tests/docs/_motor-pdf.cjs), captura la definicion de pdfMake y junta todos los textos.
// Uso: node tests/docs/titulo-sin-numero.test.cjs
const path = require('path');
const M = require('./_motor-pdf.cjs');

let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };

// Tipos con plantilla propia que arma el titulo de seccion (RIQ/ROQ/RPQ comparten release-report.js)
const TIPOS = ['AEX', 'HLRA', 'IOQ', 'POQ', 'PPQ', 'IPQ', 'RRM', 'NCR', 'EVIR', 'EVPROT', 'EVRA', 'RIQ', 'ROQ', 'RPQ', 'LIBRO_FIRMAS', 'MTR', 'VSR',
  'VP', 'URS', 'FRS', 'DS', 'RA', 'IRA', 'PIQ', 'IIQ'];

const documento = (tipo, secciones) => ({
  schemaVersion: '2.0', type: tipo,
  package: { code: 'X-1', systemName: 'Sistema de prueba', systemVersion: '1', systemSubtitle: '', client: 'Cliente', qmsLabel: 'SGC', year: 2026 },
  document: { code: tipo + '-X-1', titleEs: 'DOCUMENTO DE PRUEBA', titleEn: 'TEST DOCUMENT', headerTitle: 'Prueba', version: '1.0', issueDate: '4 diciembre 2026', status: 'Borrador', processOwner: 'Ana', extras: {} },
  controlCambios: [{ version: '1.0', fecha: '2026-12-04T12:00:00', autor: 'Ana', descripcion: 'Emision inicial' }],
  matrizAprobaciones: [{ rol: 'Autor', nombre: 'Ana', iniciales: '', fecha: '2026-12-04T12:00:00' }],
  secciones
});
const sec = (titulo, extra, tipo) => Object.assign({ tipo: tipo === 'LIBRO_FIRMAS' ? 'libro-firmas-aviso' : 'texto', titulo, contenido: 'Texto de ' + titulo, texto: 'Texto de ' + titulo }, extra);

(async () => {
  const m = await M.abrir();
  try {
    await m.page.addScriptTag({ path: path.join(M.SV, 'js', 'validation-suite', 'templates', 'libro-firmas.js') });
    await m.page.evaluate(() => {
      window.__defs = [];
      const orig = pdfMake.createPdf;
      pdfMake.createPdf = function (dd) { window.__defs.push(dd); return orig.apply(this, arguments); };
      window.__textos = (n, out) => {
        out = out || [];
        if (n == null) return out;
        if (typeof n === 'string') { out.push(n); return out; }
        if (typeof n === 'number') { out.push(String(n)); return out; }
        if (Array.isArray(n)) { n.forEach(x => window.__textos(x, out)); return out; }
        if (typeof n === 'object') {
          if (n.text != null) window.__textos(n.text, out);
          ['stack', 'columns', 'ul', 'ol'].forEach(k => { if (n[k]) window.__textos(n[k], out); });
          if (n.table && n.table.body) n.table.body.forEach(f => (f || []).forEach(x => window.__textos(x, out)));
          if (n.toc && n.toc.title) window.__textos(n.toc.title, out);
        }
        return out;
      };
    });
    for (const tipo of TIPOS) {
      const secciones = [
        sec('SECCION NUMERADA', {}, tipo),
        sec('SIN NUMERO NULL', { numero: null }, tipo),
        sec('SIN NUMERO VACIO', { numero: '' }, tipo),
        sec('SIN NUMERO AUSENTE', {}, tipo),
        sec('NUMERO EXPLICITO', { numero: 7 }, tipo)
      ];
      const r = await m.page.evaluate(async (d) => {
        try {
          window.__defs.length = 0;
          await window.ValidationSuite.renderDocument(d, { download: false });
          const dd = window.__defs[window.__defs.length - 1];
          return { ok: true, textos: window.__textos(dd.content).concat(window.__textos(typeof dd.header === 'function' ? null : dd.header)) };
        } catch (e) { return { ok: false, error: String(e && e.message || e) }; }
      }, documento(tipo, secciones));
      if (!r.ok) { ok(false, tipo + ': no se pudo dibujar (' + r.error + ')'); continue; }
      const t = r.textos;
      const malos = t.filter(x => /\b(null|undefined|NaN)\s*\.\s/.test(x) || /\b(null|undefined|NaN)\.\s*[A-Z]/.test(x));
      ok(malos.length === 0, tipo + ': ningun texto con «null.» / «undefined.»' + (malos.length ? ' -> ' + JSON.stringify(malos.slice(0, 3)) : ''));
      ok(t.includes('SIN NUMERO NULL'), tipo + ': numero null -> el titulo sale solo');
      ok(t.some(x => /^\d+\. SIN NUMERO VACIO$/.test(x)) || t.includes('SIN NUMERO VACIO'), tipo + ': numero vacio -> titulo con contador o solo, nunca «null.»');
      ok(t.some(x => /^\d+\. SIN NUMERO AUSENTE$/.test(x)), tipo + ': numero ausente -> se numera con el contador');
      ok(t.includes('7. NUMERO EXPLICITO'), tipo + ': numero explicito se respeta');
    }
  } finally { await m.cerrar(); }
  console.log(fallos ? 'titulo-sin-numero: FALLARON ' + fallos : 'titulo-sin-numero: TODO OK');
  process.exit(fallos ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
