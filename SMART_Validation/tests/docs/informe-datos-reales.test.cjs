// Defectos encontrados al revisar el informe de pruebas ejecutadas y el AEX con datos reales (js/pdf-exportacion.js,
// js/validation-suite/core/aex-custodia.js). Node puro: vm con el codigo real; datos sinteticos, sin navegador ni servidor.
// Regla de fondo: nunca se muestra un dato inventado o por defecto como si fuera real; si falta, «—» / «Sin resultado».
const fs = require('fs'), path = require('path'), vm = require('vm');
const SV = path.resolve(__dirname, '..', '..');
const sb = { console, JSON, Math, Number, String, parseInt, isFinite, Set, Map, WeakMap, Date, Array, Object, RegExp, Intl, setTimeout, clearTimeout, TextEncoder, atob, btoa };
sb.window = sb; sb.document = { createElement: () => ({}) };
vm.createContext(sb);
for (const rel of ['js/validation-suite/core/tema-documentos.js', 'js/validation-suite/core/aex-custodia.js', 'js/pdf-exportacion.js']) vm.runInContext(fs.readFileSync(path.join(SV, rel), 'utf8'), sb, { filename: rel });
const AC = sb.ValidationSuite.aexCustodia;
const f = (n) => vm.runInContext(n, sb);

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const j = (x) => JSON.stringify(x);
const fechaAr = (iso) => new Date(iso).toLocaleDateString('es-AR', { day: '2-digit', month: '2-digit', year: 'numeric' });
const hoyAr = fechaAr(new Date());

// ---- A. fecha de finalizacion: la app escribe finalizedDate; nunca la fecha de exportar ----
{
  const ctx = { projectName: 'P', protocol: 'OQ', section: 'S', folderName: 'S', executorGlobal: 'X' };
  const vieja = '2026-03-15T15:00:00.000Z';
  const conc = (t) => j(f('buildTestConclusionPage')(t, ctx, true));
  ok(conc({ name: 'T', finalized: true, resultado: 'PASA', finalizedDate: vieja }).includes(fechaAr(vieja)), 'A: la conclusion de la prueba muestra la fecha de finalizedDate');
  ok(conc({ name: 'T', finalized: true, resultado: 'PASA', finalizationDate: vieja }).includes(fechaAr(vieja)), 'A: acepta finalizationDate de datos viejos');
  const sin = conc({ name: 'T', finalized: true, resultado: 'PASA' });
  ok(!sin.includes(hoyAr) && /Fecha de finalizaci[^"]*","—"|"—"/.test(sin) && sin.includes('"—"'), 'A: sin fecha guardada muestra «—», no la fecha de exportar (' + hoyAr + ')');
  const portada = (tests) => j(f('buildProjectCoverPage')({ systemInfo: { nombreSistema: 'S' }, tests, groups: [] }, { totalEvidences: 1, totalGroups: 1, totalTests: tests.length }, {}));
  ok(portada([{ finalized: true, finalizedDate: vieja }]).includes(fechaAr(vieja)), 'A: la portada del proyecto toma la fecha de finalizedDate');
  const pSin = portada([{ finalized: true }]);
  ok(!pSin.includes('"' + hoyAr + '"') || !/Fecha de finalizaci/.test(pSin), 'A: portada con todo finalizado pero sin fecha: no rotula la fecha de hoy como finalizacion');
}

// ---- C. sinonimos historicos del resultado (una sola normalizacion) ----
{
  const n = f('_pdfResultadoNorm');
  const casos = { 'Falla': 'NO PASA', 'FALLA': 'NO PASA', 'No cumple': 'NO PASA', 'NOK': 'NO PASA', 'FAIL': 'NO PASA', 'PASÓ': 'PASA', 'Paso': 'PASA', 'OK': 'PASA', 'Pasa': 'PASA',
    'Pasa con obs.': 'PASA CON OBSERVACIONES', 'PASA CON OBS': 'PASA CON OBSERVACIONES', 'Pasa con observaciones': 'PASA CON OBSERVACIONES', 'N/A': 'NO APLICA', 'No aplica': 'NO APLICA' };
  Object.keys(casos).forEach(k => ok(n(k) === casos[k], 'C: «' + k + '» -> ' + casos[k] + ' (da «' + n(k) + '»)'));
  ['', null, undefined, 'Pendiente', 'En curso', 'xyz', 'Pasa parcialmente'].forEach(k => ok(n(k) === '', 'C: «' + k + '» no es inequivoco: queda sin resultado'));
}

console.log(fallos ? 'informe-datos-reales: FALLARON ' + fallos : 'informe-datos-reales: TODO OK');
process.exit(fallos ? 1 : 0);
