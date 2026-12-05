// Informe de IQ: el generador (iiq-generator.md) escribe `criterioObservado`; el renderer solo dibujaba `resultadoObservado` en la rama IQ.
// Ahora dibuja criterioObservado y, si no esta, resultadoObservado (documentos viejos); nunca los dos. IOQ/IPQ (procedimiento) siguen con criterioObservado una sola vez.
// Sin servidor: Chromium sin cabeza (tests/docs/_motor-pdf.cjs). Datos sinteticos. Uso: node tests/docs/iq-criterio-observado.test.cjs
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
const tc = (extra) => Object.assign({ id: 'TC-IQ-001', titulo: 'Caso sintetico', estado: 'PASS', ejecutor: 'Ana', fechaEjecucion: '2026-12-04', firma: 'Ana', criterios: ['Criterio uno'] }, extra);
const seccion = (tipoDoc, extra) => ({ tipo: 'tabla-test-case', titulo: 'CASOS', schemaModo: tipoDoc === 'IIQ' ? 'criterios' : 'procedimiento', tcs: [tc(extra)] });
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
    const cuenta = (t, x) => Array.isArray(t) ? t.filter(s => s.includes(x)).length : -1;
    for (const tipo of ['IIQ', 'IOQ', 'IPQ']) {
      const A = 'CRITERIO-OBS-QWX', B = 'RESULTADO-OBS-QWX';
      const soloA = await textos(documento(tipo, [seccion(tipo, { criterioObservado: A })]));
      ok(cuenta(soloA, A) === 1, tipo + ': criterioObservado se dibuja una sola vez (salio ' + cuenta(soloA, A) + ')');
      const ambos = await textos(documento(tipo, [seccion(tipo, { criterioObservado: A, resultadoObservado: B })]));
      ok(cuenta(ambos, A) === 1 && cuenta(ambos, B) === 0, tipo + ': con los dos campos sale solo criterioObservado, sin duplicar');
      if (tipo === 'IIQ') {
        const soloB = await textos(documento(tipo, [seccion(tipo, { resultadoObservado: B })]));
        ok(cuenta(soloB, B) === 1, 'IIQ: documento viejo con solo resultadoObservado sigue dibujandolo una vez');
      }
    }
  } finally { await m.cerrar(); }
  console.log(fallos ? 'iq-criterio-observado: FALLARON ' + fallos : 'iq-criterio-observado: TODO OK');
  process.exit(fallos ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
