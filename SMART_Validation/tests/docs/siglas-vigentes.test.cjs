// Siglas vigentes: el INDICE de riesgo se llama IRO (nombre viejo RAI) y RA es solo el documento de Analisis de Riesgo; el RRM era MCN.
// 1) Ningun generador, plantilla, validador ni fixture de plantilla vacia usa los nombres viejos como nombre de documento o de indice
//    (salvo lineas que los citan para PROHIBIRLOS). 2) El rotulo del indice en `extras` es «IRO Global (HLRA)»; el viejo «RA Global (HLRA)»
//    sigue dibujandose en documentos ya emitidos (ningun codigo lee la clave: es solo un rotulo).
// Uso: node tests/docs/siglas-vigentes.test.cjs
const fs = require('fs'), path = require('path');
const M = require('./_motor-pdf.cjs');
let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };
const SV = M.SV;

const ARCHIVOS = [];
const agregar = (dir, re) => { for (const e of fs.readdirSync(dir, { withFileTypes: true })) { const p = path.join(dir, e.name); if (e.isDirectory()) agregar(p, re); else if (re.test(e.name)) ARCHIVOS.push(p); } };
for (const f of fs.readdirSync(path.join(SV, 'claude-desktop-skills'))) if (/-generator\.md$/.test(f)) ARCHIVOS.push(path.join(SV, 'claude-desktop-skills', f));
agregar(path.join(SV, 'js', 'validation-suite'), /\.(js|json|md)$/);
const PROHIBE = /legacy|prohibid|no usar|nunca|ex-MCN|\(no |no RA|no RAI|no IRAI|no MCN|no PV|no IF|⚠|siglas inconsistentes|nombre viejo/i;
const MALOS = [[/RA Global/, 'RA Global (el indice es IRO)'], [/\bRAI\b/, 'RAI (indice: IRO; documento: RA)'], [/\bIRAI\b/, 'IRAI (documento: IRA)'],
  [/\bMCN\b/, 'MCN (documento: RRM)'], [/\bNOTIF\b/, 'NOTIF'], [/\bRAI-\d|RAI-<CODE>/, 'id RAI-NNN (formato canonico RA-NNN)']];
for (const f of ARCHIVOS) {
  if (/\.min\.js$|[\/]lib[\/]/.test(f)) continue;
  const lineas = fs.readFileSync(f, 'utf8').split(/\r?\n/);
  const malas = [];
  lineas.forEach((l, i) => { if (PROHIBE.test(l)) return; for (const [re, que] of MALOS) if (re.test(l)) malas.push(`${i + 1}: ${que}`); });
  ok(malas.length === 0, path.relative(SV, f).split(path.sep).join('/') + ': sin siglas viejas' + (malas.length ? ' -> ' + malas.slice(0, 3).join(' | ') : ''));
}

const documento = (extras) => ({
  schemaVersion: '2.0', type: 'RRM',
  package: { code: 'X-1', systemName: 'Sistema de prueba', systemVersion: '1', systemSubtitle: '', client: 'Cliente', qmsLabel: 'SGC', year: 2026 },
  document: { code: 'RRM-X-1', titleEs: 'DOCUMENTO DE PRUEBA', titleEn: 'TEST DOCUMENT', headerTitle: 'Prueba', version: '1.0', issueDate: '4 diciembre 2026', status: 'Borrador', processOwner: 'Ana', extras },
  controlCambios: [{ version: '1.0', fecha: '2026-12-04T12:00:00', autor: 'Ana', descripcion: 'Emision inicial' }],
  matrizAprobaciones: [{ rol: 'Autor', nombre: 'Ana', iniciales: '', fecha: '2026-12-04T12:00:00' }],
  secciones: [{ tipo: 'texto', titulo: 'X', contenido: 'x' }]
});
(async () => {
  const m = await M.abrir();
  try {
    for (const clave of ['IRO Global (HLRA)', 'RA Global (HLRA)']) {
      const r = await m.page.evaluate((d) => { try { return JSON.stringify(window.ValidationSuite.armarContenidoDocumento(d, 'RRM')); } catch (e) { return 'ERR ' + e.message; } }, documento({ [clave]: '32 — Bajo-Medio' }));
      ok(!r.startsWith('ERR') && r.includes(clave) && r.includes('32 — Bajo-Medio'), `un documento con la clave «${clave}» se dibuja con su rotulo`);
    }
  } finally { await m.cerrar(); }
  console.log(fallos ? 'siglas-vigentes: FALLARON ' + fallos : 'siglas-vigentes: TODO OK');
  process.exit(fallos ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
