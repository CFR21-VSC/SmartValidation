// caja-conclusion: los generadores documentan `titulo` (p. ej. «CONCLUSIÓN»); toda plantilla lo imprime una vez, con numero del contador
// o sin numero si `numero` es null. Antes RA, IRA, PIQ, IIQ, FRS y DS lo descartaban.
// Sin servidor: Chromium sin cabeza (tests/docs/_motor-pdf.cjs). Datos sinteticos. Uso: node tests/docs/caja-conclusion-titulo.test.cjs
const M = require('./_motor-pdf.cjs');
let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };

const documento = (tipo, secciones) => ({
  schemaVersion: '2.0', type: tipo,
  package: { code: 'X-1', systemName: 'Sistema de prueba', systemVersion: '1', systemSubtitle: '', client: 'Cliente', qmsLabel: 'SGC', year: 2026 },
  document: { code: tipo + '-X-1', titleEs: 'DOCUMENTO DE PRUEBA', titleEn: 'TEST DOCUMENT', headerTitle: 'Prueba', version: '1.0', issueDate: '4 diciembre 2026', status: 'Borrador', processOwner: 'Ana', extras: {} },
  controlCambios: [{ version: '1.0', fecha: '2026-12-04T12:00:00', autor: 'Ana', descripcion: 'Emision inicial' }],
  matrizAprobaciones: [{ rol: 'Autor', nombre: 'Ana', iniciales: '', fecha: '2026-12-04T12:00:00' }],
  secciones
});
const TIPOS = ['HLRA', 'VP', 'URS', 'FRS', 'DS', 'RA', 'IRA', 'RRM', 'MTR', 'PIQ', 'IIQ', 'POQ', 'IOQ', 'PPQ', 'IPQ', 'NCR', 'RIQ', 'ROQ', 'RPQ', 'VSR', 'AEX', 'EVRA', 'EVPROT', 'EVIR'];
(async () => {
  const m = await M.abrir();
  try {
    await m.page.evaluate(() => {
      window.__t = (n, o) => { o = o || []; if (n == null) return o; if (typeof n === 'string' || typeof n === 'number') { o.push(String(n)); return o; }
        if (Array.isArray(n)) { n.forEach(x => window.__t(x, o)); return o; }
        if (typeof n === 'object') { if (n.text != null) window.__t(n.text, o); ['stack', 'columns', 'ul', 'ol'].forEach(k => { if (n[k]) window.__t(n[k], o); });
          if (n.table && n.table.body) n.table.body.forEach(f => (f || []).forEach(x => window.__t(x, o))); } return o; };
    });
    const textos = (d) => m.page.evaluate((dd) => { try { return window.__t(window.ValidationSuite.armarContenidoDocumento(dd, dd.type)); } catch (e) { return 'ERR ' + e.message; } }, d);
    for (const tipo of TIPOS) {
      const t = await textos(documento(tipo, [
        { tipo: 'texto', titulo: 'ANTES', contenido: 'x' },
        { tipo: 'caja-conclusion', titulo: 'CONCLUSION-CON-NUMERO', parrafos: ['Parrafo de prueba'] },
        { tipo: 'caja-conclusion', titulo: 'CONCLUSION-SIN-NUMERO', numero: null, parrafos: ['Otro parrafo'] },
        { tipo: 'texto', titulo: 'DESPUES', contenido: 'x' }]));
      if (!Array.isArray(t)) { ok(false, tipo + ': ' + t); continue; }
      const cuenta = (x) => t.filter(s => s.includes(x)).length;
      ok(t.some(s => /^\d+\. CONCLUSION-CON-NUMERO$/.test(s)), tipo + ': el titulo de la caja se imprime con su numero');
      ok(t.includes('CONCLUSION-SIN-NUMERO') && cuenta('CONCLUSION-SIN-NUMERO') === 1, tipo + ': con numero null el titulo sale solo, una vez');
      ok(t.includes('3. DESPUES') || t.some(s => /^3\. DESPUES$/.test(s)), tipo + ': la numeracion siguiente no tiene huecos');
      ok(t.includes('Parrafo de prueba') && t.includes('Otro parrafo'), tipo + ': los parrafos se siguen dibujando');
    }
  } finally { await m.cerrar(); }
  console.log(fallos ? 'caja-conclusion-titulo: FALLARON ' + fallos : 'caja-conclusion-titulo: TODO OK');
  process.exit(fallos ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
