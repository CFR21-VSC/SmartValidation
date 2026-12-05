// Subsecciones con `bloques` ([{subtitulo, texto, bullets}], la misma forma que `texto`): el renderer las dibuja (MTR 6.1 y 6.2 las perdian).
// Comun a todas las plantillas que usan shared.renderSubseccion.
// Sin servidor: Chromium sin cabeza (tests/docs/_motor-pdf.cjs). Datos sinteticos. Uso: node tests/docs/subseccion-bloques.test.cjs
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
const TIPOS = ['MTR', 'VP', 'URS', 'RA', 'RRM', 'FRS', 'IRA', 'DS', 'VSR', 'RIQ', 'POQ', 'NCR'];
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
    for (const tipo of TIPOS) {
      const sub = { tipo: 'subseccion', titulo: '6.1 Subseccion de prueba', intro: 'INTRO-QWX', bloques: [{ texto: 'TEXTO-BLOQUE-1-QWX' }, { subtitulo: 'SUBTIT-QWX', texto: 'TEXTO-BLOQUE-2-QWX', bullets: ['VINETA-A-QWX', 'VINETA-B-QWX'] }] };
      const r = await dibujar(documento(tipo, [sub]));
      if (!r.ok) { ok(false, tipo + ': no se pudo dibujar (' + r.error + ')'); continue; }
      const cuenta = (t) => r.textos.filter(x => x.includes(t)).length;
      ok(['TEXTO-BLOQUE-1-QWX', 'SUBTIT-QWX', 'TEXTO-BLOQUE-2-QWX', 'VINETA-A-QWX', 'VINETA-B-QWX', 'INTRO-QWX'].every(t => cuenta(t) === 1), tipo + ': subseccion con bloques e intro dibuja todo, una vez cada texto');
      const solo = await dibujar(documento(tipo, [{ tipo: 'subseccion', titulo: '6.1 Subseccion de prueba' }]));
      const vacio = await dibujar(documento(tipo, [{ tipo: 'subseccion', titulo: '6.1 Subseccion de prueba', bloques: [] }]));
      ok(solo.ok && vacio.ok && solo.json === vacio.json, tipo + ': sin bloques (o lista vacia) el arbol es el mismo que antes');
    }
  } finally { await m.cerrar(); }
  console.log(fallos ? 'subseccion-bloques: FALLARON ' + fallos : 'subseccion-bloques: TODO OK');
  process.exit(fallos ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
