// Seccion 'tabla-firmas-final' (tipo eliminado que traen los proyectos viejos): solo el AEX la dibuja; en el resto no produce «desconocido»,
// no deja titulo huerfano y no corre la numeracion; el dato guardado no se muta (editor y Libro la siguen viendo); un tipo inventado sigue avisando.
// Sin servidor (Chromium sin cabeza, tests/docs/_motor-pdf.cjs). Uso: node tests/docs/firmas-final-vieja.test.cjs
const fs = require('fs');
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
        }
        return out;
      };
    });
    const armar = (d) => m.page.evaluate((d) => {
      try {
        const antes = JSON.stringify(d.secciones);
        const c = window.ValidationSuite.armarContenidoDocumento(d);
        return { ok: true, textos: window.__textos(c), intacto: JSON.stringify(d.secciones) === antes };
      } catch (e) { return { ok: false, error: String(e && e.message || e) }; }
    }, d);
    for (const tipo of TIPOS) {
      const A = sec('PRIMERA', {}, tipo), B = sec('SEGUNDA', {}, tipo), C = sec('TERCERA', {}, tipo);
      const FF = (t) => ({ tipo: 'tabla-firmas-final', titulo: t, firmas: [{ rol: 'QA', nombre: 'Ana', fecha: '2026-12-04' }] });
      const sin = await armar(documento(tipo, [A, B, C]));
      const con = await armar(documento(tipo, [A, FF('FIRMAS VIEJAS MEDIO'), B, C, FF('FIRMAS VIEJAS FINAL')]));
      if (!sin.ok || !con.ok) { ok(false, tipo + ': no se pudo dibujar (' + (sin.error || con.error) + ')'); continue; }
      const aviso = (t) => t.some(x => /desconocido/i.test(x));
      ok(con.intacto, tipo + ': el dato guardado conserva la seccion (no se muta)');
      if (tipo === 'AEX') {
        ok(!aviso(con.textos), 'AEX: la dibuja, sin aviso de desconocido');
        ok(JSON.stringify(con.textos) !== JSON.stringify(sin.textos), 'AEX: con la seccion el contenido cambia (la sigue dibujando)');
      } else {
        ok(!aviso(con.textos), tipo + ': sin aviso «desconocido»');
        ok(!con.textos.some(x => /FIRMAS VIEJAS/.test(x)), tipo + ': sin titulo huerfano');
        ok(JSON.stringify(con.textos) === JSON.stringify(sin.textos), tipo + ': mismo contenido y misma numeracion que sin la seccion');
      }
      const inv = await armar(documento(tipo, [A, { tipo: 'tipo-inventado-xyz', titulo: 'RARA' }]));
      ok(inv.ok && aviso(inv.textos), tipo + ': un tipo inventado sigue dando el aviso');
    }
    // El Libro arma cada capitulo por el mismo camino (VS.armarContenidoDocumento)
    const libro = fs.readFileSync(path.join(M.SV, 'js', 'validation-suite', 'core', 'book-builder.js'), 'utf8');
    ok(/VS\.armarContenidoDocumento\(doc\.data, doc\.type\)/.test(libro), 'book-builder: los capitulos usan armarContenidoDocumento (misma proteccion)');
  } finally { await m.cerrar(); }
  console.log(fallos ? 'firmas-final-vieja: FALLARON ' + fallos : 'firmas-final-vieja: TODO OK');
  process.exit(fallos ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
