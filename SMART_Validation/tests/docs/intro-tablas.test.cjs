// `intro` de las secciones de tabla (y subsecciones): los generadores (claude-desktop-skills/*-generator.md) lo documentan y todo
// renderer debe dibujarlo como parrafo antes de la tabla, UNA sola vez; sin `intro` el arbol queda igual que antes.
// Sin servidor: Chromium sin cabeza (tests/docs/_motor-pdf.cjs). Datos sinteticos. Uso: node tests/docs/intro-tablas.test.cjs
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
const base = { titulo: 'TITULO DE PRUEBA', columnas: ['A', 'B'], filas: [['uno', 'dos']] };
const info = { titulo: 'TITULO DE PRUEBA', filas: [{ campo: 'Campo', valor: 'Valor' }] };
// [tipo de documento, seccion]
const CASOS = [
  ['URS', 'tabla', base], ['VP', 'tabla', base], ['FRS', 'tabla', base], ['DS', 'tabla', base], ['RA', 'tabla', base], ['IRA', 'tabla', base],
  ['RRM', 'tabla', base], ['MTR', 'tabla', base], ['HLRA', 'tabla', base], ['IIQ', 'tabla', base], ['VSR', 'tabla', base], ['RIQ', 'tabla', base], ['AEX', 'tabla', base],
  ['VP', 'tabla-info', info], ['FRS', 'tabla-info', info], ['URS', 'tabla-info', info], ['HLRA', 'tabla-info', info], ['MTR', 'tabla-info', info],
  ['RRM', 'tabla-norma', base], ['RA', 'tabla-fmea', base], ['VP', 'tabla-decisiones-tc', base], ['HLRA', 'tabla-docs-aplicables', base],
  ['IRA', 'tabla-componentes-ira', base], ['IRA', 'tabla-alcance-piq', base], ['MTR', 'tabla-trazabilidad', base],
  ['VP', 'subseccion', { titulo: '8.1 Subseccion' }], ['MTR', 'subseccion', { titulo: '6.1 Subseccion' }]
];

(async () => {
  const m = await M.abrir();
  try {
    await m.page.evaluate(() => {
      window.__t = (n, o) => { o = o || []; if (n == null) return o; if (typeof n === 'string' || typeof n === 'number') { o.push(String(n)); return o; }
        if (Array.isArray(n)) { n.forEach(x => window.__t(x, o)); return o; }
        if (typeof n === 'object') { if (n.text != null) window.__t(n.text, o); ['stack', 'columns', 'ul', 'ol'].forEach(k => { if (n[k]) window.__t(n[k], o); });
          if (n.table && n.table.body) n.table.body.forEach(f => (f || []).forEach(x => window.__t(x, o))); } return o; };
    });
    const dibujar = (d) => m.page.evaluate((dd) => {
      try { const c = window.ValidationSuite.armarContenidoDocumento(dd, dd.type); return { ok: true, textos: window.__t(c), json: JSON.stringify(c) }; }
      catch (e) { return { ok: false, error: String(e && e.message || e) }; }
    }, d);
    const MARCA = 'INTRO-SINTETICA-QWX';
    for (const [tipo, st, datos] of CASOS) {
      const con = await dibujar(documento(tipo, [Object.assign({ tipo: st, intro: MARCA }, datos)]));
      const sin = await dibujar(documento(tipo, [Object.assign({ tipo: st }, datos)]));
      const vacio = await dibujar(documento(tipo, [Object.assign({ tipo: st, intro: '' }, datos)]));
      if (!con.ok || !sin.ok) { ok(false, `${tipo}/${st}: no se pudo dibujar (${con.error || sin.error})`); continue; }
      const n = con.textos.filter(x => x.includes(MARCA)).length;
      ok(n === 1, `${tipo}/${st}: el intro se dibuja una sola vez (salio ${n})`);
      ok(sin.textos.every(x => !x.includes(MARCA)) && vacio.json === sin.json, `${tipo}/${st}: sin intro (o vacio) el arbol es el mismo`);
    }
  } finally { await m.cerrar(); }
  console.log(fallos ? 'intro-tablas: FALLARON ' + fallos : 'intro-tablas: TODO OK');
  process.exit(fallos ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
