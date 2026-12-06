// MTR: el «Resumen estadistico» declarado se compara con las filas EN ALCANCE (las excluidas con `alcance: "fuera-del-alcance"` no
// entran), y si el resumen declara tambien identificados / excluidos se validan contra el total de filas y las excluidas.
// Sin ninguna fila marcada se conserva el comportamiento anterior (declarado vs total de filas). Datos sinteticos.
// Uso: node tests/docs/mtr-resumen-alcance.test.cjs
const M = require('./_motor-pdf.cjs');
const path = require('path');
let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };
const documento = (secciones) => ({
  schemaVersion: '2.0', type: 'MTR',
  package: { code: 'X-1', systemName: 'Sistema de prueba', systemVersion: '1', systemSubtitle: '', client: 'Cliente', qmsLabel: 'SGC', year: 2026 },
  document: { code: 'MTR-X-1', titleEs: 'DOCUMENTO DE PRUEBA', titleEn: 'TEST DOCUMENT', headerTitle: 'Prueba', version: '1.0', issueDate: '4 diciembre 2026', status: 'Borrador', processOwner: 'Ana', extras: {} },
  controlCambios: [], matrizAprobaciones: [], secciones
});
const fila = (u, extra) => Object.assign({ ursId: u, descripcion: 'Requisito ' + u, criticidad: 'ALTO', modulo: 'M', raId: 'RA-001', tcIq: '—', tcOq: 'TC-OQ-' + u.slice(-3) }, extra || {});
const FUERA = { alcance: 'fuera-del-alcance', tcOq: '—' };
const filas = (enAlcance, fuera) => [].concat(
  Array.from({ length: enAlcance }, (_, i) => fila('URS-' + String(i + 1).padStart(3, '0'))),
  Array.from({ length: fuera }, (_, i) => fila('URS-' + String(100 + i), FUERA)));
const resumen = (columnas, totales) => ({ tipo: 'tabla', titulo: 'RESUMEN ESTADISTICO POR MODULO', columnas, filas: [['M', 'URS-001', String(totales[0])].concat(totales.slice(1).map(String)), [{ text: 'TOTAL' }, '', { text: String(totales[0]) }].concat(totales.slice(1).map(String))] });

(async () => {
  const m = await M.abrir();
  try {
    await m.page.addScriptTag({ path: path.join(M.SV, 'js', 'validation-suite', 'core', 'document-validator.js') });
    const avisos = (d) => m.page.evaluate((dd) => window.ValidationSuite.validators.MTR(dd).warnings.map(x => x.msg), d);
    const res = (d) => avisos(d).then(w => w.filter(x => /Resumen estad/i.test(x)));
    const mtr = (f, sec) => documento([{ tipo: 'tabla-trazabilidad', titulo: 'MATRIZ', filas: f }, sec]);

    // 48 en alcance + 7 excluidas, el resumen declara 48: sin aviso (antes: «declara 48 URS pero en la matriz hay 55»)
    ok((await res(mtr(filas(48, 7), resumen(['Modulo', 'Rango', 'Total'], [48])))).length === 0, '48 declarados = 48 en alcance (7 excluidas): sin aviso');
    // declara 55 con 7 excluidas: el total declarado no coincide con las filas en alcance
    const a2 = await res(mtr(filas(48, 7), resumen(['Modulo', 'Rango', 'Total'], [55])));
    ok(a2.length === 1 && /55/.test(a2[0]) && /48/.test(a2[0]), 'declara 55 pero en alcance hay 48: avisa con ambas cifras (' + (a2[0] || 'sin aviso') + ')');
    // el resumen declara identificados y excluidos: se validan contra el total de filas y las excluidas
    const cols = ['Modulo', 'Rango', 'En alcance', 'Identificados', 'Excluidos'];
    ok((await res(mtr(filas(48, 7), resumen(cols, [48, 55, 7])))).length === 0, 'identificados 55 y excluidos 7 coinciden: sin aviso');
    const a4 = await res(mtr(filas(48, 7), resumen(cols, [48, 54, 7])));
    ok(a4.length === 1 && /identificad/i.test(a4[0]) && /54/.test(a4[0]) && /55/.test(a4[0]), 'identificados 54 vs 55 filas: avisa (' + (a4[0] || 'sin aviso') + ')');
    const a5 = await res(mtr(filas(48, 7), resumen(cols, [48, 55, 6])));
    ok(a5.length === 1 && /excluid/i.test(a5[0]) && /6/.test(a5[0]) && /7/.test(a5[0]), 'excluidos 6 vs 7 marcadas: avisa (' + (a5[0] || 'sin aviso') + ')');
    // sin ninguna fila marcada: comportamiento anterior (declarado vs total de filas)
    ok((await res(mtr(filas(55, 0), resumen(['Modulo', 'Rango', 'Total'], [55])))).length === 0, 'sin campo alcance, declara 55 y hay 55: sin aviso');
    const a7 = await res(mtr(filas(55, 0), resumen(['Modulo', 'Rango', 'Total'], [48])));
    ok(a7.length === 1 && /48/.test(a7[0]) && /55/.test(a7[0]), 'sin campo alcance, declara 48 y hay 55: avisa como antes (' + (a7[0] || 'sin aviso') + ')');
  } finally { await m.cerrar(); }
  console.log(fallos ? 'mtr-resumen-alcance: FALLARON ' + fallos : 'mtr-resumen-alcance: TODO OK');
  process.exit(fallos ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
