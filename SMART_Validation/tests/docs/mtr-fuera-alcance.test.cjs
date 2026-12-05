// MTR: una fila con `alcance: "fuera-del-alcance"` no entra al denominador de cobertura, no genera «URS sin TC-OQ asignado», se informa
// aparte («N fuera del alcance») y se dibuja como «Fuera del alcance», no como pendiente. Sin el campo, el comportamiento anterior
// (texto «diferido / no aplica / fuera del alcance» en fechaEjecucion solo cambia la redaccion del aviso). Datos sinteticos.
// Sin servidor: Chromium sin cabeza (tests/docs/_motor-pdf.cjs). Datos sinteticos. Uso: node tests/docs/mtr-fuera-alcance.test.cjs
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
const fila = (u, oq, extra) => Object.assign({ ursId: u, descripcion: 'Requisito ' + u, criticidad: 'ALTO', modulo: 'M', raId: 'RA-001', tcIq: '—', tcOq: oq }, extra || {});
const mtr = (filas) => Object.assign(documento('MTR', [{ tipo: 'tabla-trazabilidad', titulo: 'MATRIZ', filas }]), { _validacion: { mostrarCaja: true } });
(async () => {
  const m = await M.abrir();
  try {
    await m.page.addScriptTag({ path: require('path').join(M.SV, 'js', 'validation-suite', 'core', 'document-validator.js') });
    await m.page.evaluate(() => {
      window.__t = (n, o) => { o = o || []; if (n == null) return o; if (typeof n === 'string' || typeof n === 'number') { o.push(String(n)); return o; }
        if (Array.isArray(n)) { n.forEach(x => window.__t(x, o)); return o; }
        if (typeof n === 'object') { if (n.text != null) window.__t(n.text, o); ['stack', 'columns', 'ul', 'ol'].forEach(k => { if (n[k]) window.__t(n[k], o); });
          if (n.table && n.table.body) n.table.body.forEach(f => (f || []).forEach(x => window.__t(x, o))); } return o; };
    });
    const validar = (d) => m.page.evaluate((dd) => { const r = window.ValidationSuite.validators.MTR(dd); return { w: r.warnings.map(x => x.msg), i: r.info.map(x => x.msg), s: r.summary }; }, d);
    const textos = (d) => m.page.evaluate((dd) => window.__t(window.ValidationSuite.armarContenidoDocumento(dd, 'MTR')), d);
    const FUERA = 'fuera-del-alcance';

    const r = await validar(mtr([fila('URS-001', 'TC-OQ-001', { fechaEjecucion: '21/03/2026' }), fila('URS-002', 'TC-OQ-002'), fila('URS-003', '—', { alcance: FUERA })]));
    ok(!r.w.some(x => x.includes('URS-003')), 'fila fuera del alcance: sin aviso «URS sin TC-OQ asignado»');
    ok(r.s.ursTotal === 2 && r.s.cobertura === 100 && r.s.fueraDeAlcance === 1, `denominador solo en alcance (ursTotal ${r.s.ursTotal}, cobertura ${r.s.cobertura} %, fuera ${r.s.fueraDeAlcance})`);
    ok(r.i.some(x => /^1 fuera del alcance/.test(x)) && r.i.some(x => x.includes('2/2')), 'el resumen informa aparte «1 fuera del alcance» y la cobertura 2/2');

    // sin el campo nuevo: comportamiento anterior (cuenta en el denominador; el texto solo cambia la redaccion)
    const v = await validar(mtr([fila('URS-001', 'TC-OQ-001'), fila('URS-003', '—', { fechaEjecucion: 'Fuera del alcance' }), fila('URS-004', '—')]));
    ok(v.s.ursTotal === 3 && v.s.cobertura === 33 && v.s.fueraDeAlcance === 0, 'sin el campo, el requisito cuenta en el denominador como antes');
    ok(v.w.some(x => x.includes('URS-003') && x.includes('fuera del alcance según la matriz')) && v.w.some(x => x.includes('URS-004') && x.includes('pendiente de fase OQ')), 'sin el campo: avisos como antes');

    // abuso: valores que no son la marca exacta no excluyen
    for (const valor of ['si', true, 'Fuera del alcance', 'fuera', '']) {
      const a = await validar(mtr([fila('URS-001', 'TC-OQ-001'), fila('URS-003', '—', { alcance: valor })]));
      ok(a.s.ursTotal === 2 && a.s.fueraDeAlcance === 0 && a.w.some(x => x.includes('URS-003')), `alcance ${JSON.stringify(valor)} no excluye`);
    }
    // con TC-OQ mal formado en una fila excluida se sigue validando el formato
    const mal = await m.page.evaluate((dd) => window.ValidationSuite.validators.MTR(dd).errors.map(x => x.msg), mtr([fila('URS-003', 'XX-9', { alcance: FUERA })]));
    ok(mal.some(x => x.includes('TC-OQ con formato inválido')), 'el formato del TC-OQ de una fila excluida se valida igual');

    // PDF: la fila excluida no sale como pendiente y el resumen impreso informa el conteo
    const t = await textos(mtr([fila('URS-001', 'TC-OQ-001', { fechaEjecucion: '2026-03-21' }), fila('URS-002', '—'), fila('URS-003', '—', { alcance: FUERA })]));
    ok(t.filter(x => x === 'Fuera del alcance').length === 1, 'PDF: la fila excluida dice «Fuera del alcance»');
    ok(t.filter(x => /PENDIENTE/.test(x)).length === 1, 'PDF: «pendiente» queda solo para la fila en alcance sin ejecutar');
    ok(t.some(x => /1 fuera del alcance/.test(x)), 'PDF: el resumen de la validacion incluye «1 fuera del alcance»');
  } finally { await m.cerrar(); }
  console.log(fallos ? 'mtr-fuera-alcance: FALLARON ' + fallos : 'mtr-fuera-alcance: TODO OK');
  process.exit(fallos ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
