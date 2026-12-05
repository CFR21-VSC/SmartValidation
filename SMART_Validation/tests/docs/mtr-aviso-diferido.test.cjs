// Validador de MTR (core/document-validator.js): una URS sin TC-OQ cuya fila declara estado de exclusion (diferido / no aplica / N/A)
// no se avisa como «pendiente de fase OQ»; sin estado declarado el aviso queda como siempre. No cambia conteos ni cobertura.
// Node puro (vm con un VS minimo), datos inventados. Uso: node tests/docs/mtr-aviso-diferido.test.cjs
const fs = require('fs'), path = require('path'), vm = require('vm');
const VSDIR = path.join(__dirname, '..', '..', 'js', 'validation-suite');
let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };

const sb = { console, JSON, Math, Number, String, parseInt, isFinite, Set, Map, Date, Array, Object, RegExp, Intl, setTimeout };
sb.window = sb; sb.document = { createElement: () => ({}) };
vm.createContext(sb);
for (const rel of ['core/tema-documentos.js', 'core/template-base.js', 'core/shared-renderers.js', 'core/document-renderer.js', 'core/document-validator.js']) {
  vm.runInContext(fs.readFileSync(path.join(VSDIR, rel), 'utf8'), sb, { filename: rel });
}
const VS = sb.ValidationSuite;
const fila = (id, tcOq, estado) => Object.assign({ ursId: id, descripcion: 'Requisito ' + id, criticidad: 'ALTO', modulo: 'M', raId: 'RA-001', tcIq: '—', tcOq }, estado === undefined ? {} : { fechaEjecucion: estado });
const avisos = (filas) => VS.validators.MTR({ secciones: [{ tipo: 'tabla-trazabilidad', filas }] });
const textoDe = (r, id) => r.warnings.filter(w => w.msg.includes('"' + id + '"')).map(w => w.msg).join('|');

const r = avisos([
  fila('URS-001', 'TC-OQ-001', '21/03/2026'),
  fila('URS-014', '—', 'Diferido'),
  fila('URS-015', '—', 'DIFERIDA a versión productiva'),
  fila('URS-016', '—', 'No aplica'),
  fila('URS-017', '—', 'N/A demo'),
  fila('URS-018', '--', 'n/a'),
  fila('URS-019', '—', 'Diferído'),
  fila('URS-020', '—'),
  fila('URS-021', '—', '15/04/2026'),
  fila('URS-022', '—', 'Pendiente'),
  fila('URS-023', '—', 'Fuera del alcance de esta versión')
]);
ok(textoDe(r, 'URS-014') === 'URS sin TC-OQ asignado: "URS-014" — diferido según la matriz', 'diferido: aviso «diferido según la matriz» (' + textoDe(r, 'URS-014') + ')');
['URS-015', 'URS-016', 'URS-017', 'URS-018', 'URS-019'].forEach(id => ok(/según la matriz/.test(textoDe(r, id)) && !/pendiente de fase OQ/.test(textoDe(r, id)), id + ': exclusion declarada no dice «pendiente de fase OQ»'));
ok(/no aplica según la matriz/.test(textoDe(r, 'URS-016')), 'No aplica: el aviso dice «no aplica según la matriz»');
ok(/N\/A según la matriz/.test(textoDe(r, 'URS-017')), 'N/A: el aviso dice «N/A según la matriz»');
['URS-020', 'URS-021', 'URS-022'].forEach(id => ok(textoDe(r, id) === 'URS sin TC-OQ asignado: "' + id + '" — pendiente de fase OQ', id + ': sin estado de exclusion queda «pendiente de fase OQ»'));
ok(textoDe(r, 'URS-023') === 'URS sin TC-OQ asignado: "URS-023" — fuera del alcance según la matriz', 'fuera del alcance: el aviso lo dice (' + textoDe(r, 'URS-023') + ')');
ok(r.warnings.length === 10, 'cada URS sin TC-OQ sigue generando su aviso (10)');
ok(r.summary.ursTotal === 11 && r.summary.cobertura === 9, 'conteos y cobertura sin cambios (11 URS, 9%)');
console.log(fallos ? '\n' + fallos + ' FALLA(S)' : '\nTodo OK');
process.exit(fallos ? 1 : 0);
