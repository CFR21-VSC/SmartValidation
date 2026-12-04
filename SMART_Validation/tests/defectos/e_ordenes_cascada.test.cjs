// DEFECTO E — "Seis ordenes de cascada distintos" (analisis estatico, sin navegador ni servidor).
// HOY FALLA: los seis listados (mas otros dos que no estaban en el relevamiento: js/validation-suite/templates/vsr.js y
// suite-revision-firmas/app/doc_order.py) no coinciden entre si. La prueba extrae cada lista del codigo fuente, imprime la tabla comparativa y
// exige el comportamiento CORRECTO: todos los listados del ciclo (20 tipos) en el mismo orden. Pasara cuando se unifiquen.
const fs = require('fs'), path = require('path');
const SRV = path.resolve(__dirname, '..', '..');
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const { fuenteGestor } = require('../_fuentes-gestor.cjs');
// El gestor puede estar partido en js/gestor/*.js: 'js/logica-modular.js' devuelve todo el texto del gestor junto.
const leer = (r) => r === 'js/logica-modular.js' ? fuenteGestor() : fs.readFileSync(path.join(SRV, r), 'utf8');

// Devuelve los tipos (mayusculas) del primer arreglo literal que aparece despues de 'ancla'.
function lista(archivo, ancla, cierre) {
  const t = leer(archivo); const i = t.indexOf(ancla);
  if (i < 0) throw new Error('no se encontro ' + ancla + ' en ' + archivo);
  const j = t.indexOf(cierre || '];', i);
  return (t.slice(i, j).match(/['"][A-Za-z_]{2,12}['"]/g) || []).map(s => s.slice(1, -1).toUpperCase());
}
const tomos = (() => { // tomos: se aplanan en orden
  const t = leer('js/logica-modular.js'); const i = t.indexOf('const TOMOS_CONFIG'); const j = t.indexOf('];', i);
  const bloque = t.slice(i, j);
  return [...bloque.matchAll(/docs:\s*\[([^\]]*)\]/g)].map(m => (m[1].match(/'([A-Z]+)'/g) || []).map(s => s.replace(/'/g, '')));
})();

const ordenes = {
  '3 suite-ui.js (selector del editor)': lista('js/validation-suite/ui/suite-ui.js', "const ORDER = ['HLRA'", '];'),
  '4 logica-modular.js (panel lateral)': lista('js/logica-modular.js', "const ORDER = ['HLRA'", '];'),
  '5 logica-modular.js TOMOS_CONFIG (dossier)': tomos.flat(),
  '6 book-builder.js (libro de validacion)': lista('js/validation-suite/core/book-builder.js', 'const PHASE_ORDER'),
  '7 vsr.js (informe final, no estaba en el relevamiento)': lista('js/validation-suite/templates/vsr.js', "const PHASE_ORDER = ['HLRA'", '];'),
  '8 doc_order.py (listado de Firmas, no estaba en el relevamiento)': lista('suite-revision-firmas/app/doc_order.py', 'DOC_TYPE_ORDER', ']'),
  '9 ui/orden-documentos.js (marco)': (() => { // el marco arma ORDEN_CICLO a partir de las etapas: se aplanan sus tipos, mas los anexos
    const t = leer('ui/orden-documentos.js'); const i = t.indexOf('export const ETAPAS_DOCUMENTOS'); const j = t.indexOf('];', i);
    if (i < 0) throw new Error('no se encontro ETAPAS_DOCUMENTOS en ui/orden-documentos.js');
    const ciclo = [...t.slice(i, j).matchAll(/tipos:\s*\[([^\]]*)\]/g)].flatMap(m => (m[1].match(/'([A-Z]+)'/g) || []).map(x => x.replace(/'/g, '')));
    return ciclo.concat(lista('ui/orden-documentos.js', 'export const ORDEN_ANEXOS'));
  })(),
};
const CICLO = ['HLRA', 'VP', 'URS', 'FRS', 'DS', 'RA', 'IRA', 'RRM', 'MTR', 'PIQ', 'IIQ', 'RIQ', 'POQ', 'IOQ', 'ROQ', 'PPQ', 'IPQ', 'RPQ', 'NCR', 'VSR'];

console.log('TABLA: lista | tipos del ciclo ausentes | otros tipos | posicion de MTR / NCR / RIQ en el orden relativo del ciclo');
const proyectadas = {};
for (const [n, l] of Object.entries(ordenes)) {
  const ciclo = l.filter(t => CICLO.includes(t));
  proyectadas[n] = ciclo;
  const faltan = CICLO.filter(t => !ciclo.includes(t));
  const extra = l.filter(t => !CICLO.includes(t));
  console.log(`${n} | faltan: ${faltan.join(',') || '-'} | extra: ${extra.join(',') || '-'} | MTR #${ciclo.indexOf('MTR') + 1} NCR #${ciclo.indexOf('NCR') + 1} RIQ #${ciclo.indexOf('RIQ') + 1}`);
  console.log('    ' + l.join(' '));
}

console.log('');
const refN = '6 book-builder.js (libro de validacion)';
const ref = proyectadas[refN];
for (const [n, p] of Object.entries(proyectadas)) {
  if (n === refN) continue;
  const esperado = n.startsWith('7') ? ref.filter(t => t !== 'VSR') : ref; // el VSR no se lista a si mismo
  const igual = JSON.stringify(p) === JSON.stringify(esperado);
  ok(igual, n + ' tiene los 20 tipos del ciclo en el mismo orden que el libro' + (igual ? '' : ' (difiere: ' + (p.length < esperado.length ? 'faltan ' + esperado.filter(t => !p.includes(t)).join(',') : 'orden distinto') + ')'));
}
ok(CICLO.every(t => tomos.flat().includes(t)), 'los tomos cubren los 20 tipos del ciclo');
const fuera = ['AEX', 'EVRA', 'EVPROT', 'EVIR'].filter(t => !tomos.flat().includes(t));
ok(fuera.length === 0, 'los tomos del dossier muestran tambien AEX y EVRA/EVPROT/EVIR (hoy no aparecen: ' + fuera.join(',') + ')');
console.log(fallos ? 'E ordenes: FALLARON ' + fallos : 'E ordenes: TODO OK');
process.exit(fallos ? 1 : 0);
