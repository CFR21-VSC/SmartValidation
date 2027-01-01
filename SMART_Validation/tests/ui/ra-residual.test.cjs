// RA con Pres/Dres/mitigacion opcionales por fila: renderer y validador reales. Node puro (vm con un VS minimo); no usa servidor.
// Uso: node tests/ui/ra-residual.test.cjs
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const VSDIR = path.join(__dirname, '..', '..', 'js', 'validation-suite');

function cargar() {
  const sb = { console, JSON, Math, Number, String, parseInt, isFinite, Set, Map, Date, Array, Object, RegExp, Intl, setTimeout };
  sb.window = sb;
  sb.document = { createElement: () => ({}) };
  vm.createContext(sb);
  for (const rel of ['core/tema-documentos.js', 'core/template-base.js', 'core/shared-renderers.js', 'core/document-renderer.js', 'templates/ra.js', 'core/document-validator.js']) {
    vm.runInContext(fs.readFileSync(path.join(VSDIR, rel), 'utf8'), sb, { filename: rel });
  }
  return sb.ValidationSuite;
}
const VS = cargar();
const tests = [];
const t = (n, f) => tests.push([n, f]);

const base = () => ({ id: 'RA-001', urs: 'URS-001', peligro: 'Pérdida de datos del LIMS Prueba', S: 3, P: 2, D: 2, control: 'Respaldo diario', RR: 12 });
const doc = (filas, extra) => ({
  document: { escalaRiesgo: 'v2' },
  secciones: [{ tipo: 'tabla-fmea', titulo: 'MATRIZ DE RIESGOS FMEA', filas }].concat(extra || []),
});
// cuerpo de la primera tabla FMEA del contenido renderizado
const cuerpo = (d) => {
  const hallada = [];
  const rec = (n) => {
    if (!n || typeof n !== 'object') return;
    if (Array.isArray(n)) return n.forEach(rec);
    if (n.table && Array.isArray(n.table.body) && n.table.body[0] && n.table.body[0].length === 9) hallada.push(n.table.body);
    Object.values(n).forEach(rec);
  };
  rec(VS.renderers.RA(d));
  assert.ok(hallada.length >= 1, 'no se encontro la tabla FMEA');
  return hallada[0];
};

t('fila sin Pres/Dres renderiza idéntica', () => {
  const ref = JSON.stringify(cuerpo(doc([base()])));
  const conVacios = Object.assign(base(), { mitigacion: '', Pres: null, Dres: undefined });
  assert.strictEqual(JSON.stringify(cuerpo(doc([conVacios]))), ref);
  assert.ok(!ref.includes('res.'), 'no debe mostrar linea residual');
  assert.ok(!ref.includes('Mitigación adicional'));
});

t('fila con Pres/Dres muestra la línea residual', () => {
  const f = Object.assign(base(), { Pres: 1, Dres: 2, mitigacion: 'Alarma de cuota', RR: 6 });
  const s = JSON.stringify(cuerpo(doc([f])));
  assert.ok(s.includes('P res. 1 · D res. 2'), s);
  assert.ok(s.includes('Mitigación adicional: Alarma de cuota'), s);
  assert.strictEqual(cuerpo(doc([f]))[1].length, 9);
});

t('el origen del peligro se muestra bajo el peligro; sin él la celda es la de siempre', () => {
  const s = JSON.stringify(cuerpo(doc([Object.assign(base(), { origen: 'MAN-X-001 §4.2 | URS-001' })])));
  assert.ok(s.includes('Origen: MAN-X-001 §4.2 | URS-001'), s);
  const sin = JSON.stringify(cuerpo(doc([base()])));
  assert.strictEqual(JSON.stringify(cuerpo(doc([Object.assign(base(), { origen: '' })]))), sin);
  assert.ok(!sin.includes('Origen:'));
});

t('la prioridad GAMP sale bajo RI y RR; sin ella las celdas son las de siempre', () => {
  const sin = JSON.stringify(cuerpo(doc([base()])));
  assert.ok(!sin.includes('Prio.'));
  assert.strictEqual(JSON.stringify(cuerpo(doc([Object.assign(base(), { prioridad: 'rara' })]))), sin);
  const s = JSON.stringify(cuerpo(doc([Object.assign(base(), { prioridad: 'alta', prioridadResidual: 'media' })])));
  assert.ok(s.includes('Prio.\\nAlta') && s.includes('Prio.\\nMedia'), s);
});

t('el residual esperado sale bajo la mitigación; sin él o sin mitigación no sale', () => {
  const esperado = { PresEsperado: 1, DresEsperado: 2, RREsperado: 6, nivelEsperado: 'BAJO' };
  const f = Object.assign(base(), { Pres: 2, Dres: 2, mitigacion: 'Bloqueo del alta', mitigacionPendiente: true }, esperado);
  const s = JSON.stringify(cuerpo(doc([f])));
  assert.ok(s.includes('RR esperado con la mitigación: 6 (BAJO) — P 1 · D 2'), s);
  for (const sin of [Object.assign({}, f, { RREsperado: undefined }), Object.assign({}, f, { nivelEsperado: 'otro' }), Object.assign({}, f, { mitigacion: '' })]) {
    assert.ok(!JSON.stringify(cuerpo(doc([sin]))).includes('RR esperado'));
  }
});

t('validador avisa RR distinto de S×Pres×Dres', () => {
  const v = VS.validators.RA(doc([Object.assign(base(), { Pres: 1, Dres: 2, RR: 12 })]));
  assert.strictEqual(v.valid, true);
  assert.ok(v.warnings.some((w) => /S.*Pres.*Dres/.test(w.msg)), JSON.stringify(v.warnings));
  const ok = VS.validators.RA(doc([Object.assign(base(), { Pres: 1, Dres: 2, RR: 6 })]));
  assert.strictEqual(ok.warnings.length, 0);
});

t('validador avisa residual mayor que inicial', () => {
  const v = VS.validators.RA(doc([Object.assign(base(), { Pres: 3, Dres: 2, RR: 18 })]));
  assert.ok(v.warnings.some((w) => /residual/i.test(w.msg) && /P/.test(w.msg)), JSON.stringify(v.warnings));
  const v2 = VS.validators.RA(doc([Object.assign(base(), { Pres: 2, Dres: 3, RR: 18 })]));
  assert.ok(v2.warnings.some((w) => /residual/i.test(w.msg) && /D/.test(w.msg)), JSON.stringify(v2.warnings));
  // sin Pres/Dres: ningun aviso nuevo
  assert.strictEqual(VS.validators.RA(doc([base()])).warnings.length, 0);
});

t('tabla de exclusiones se dibuja como tabla común', () => {
  const tabla = (flag) => Object.assign({ tipo: 'tabla', titulo: 'Requisitos sin riesgo', columnas: ['URS', 'Motivo'], filas: [['1', 'No aplica al alcance del LIMS Prueba']] }, flag ? { exclusionesRiesgo: true } : {});
  const a = JSON.stringify(VS.renderers.RA(doc([base()], [tabla(true)])));
  const b = JSON.stringify(VS.renderers.RA(doc([base()], [tabla(false)])));
  assert.strictEqual(a, b);
  assert.ok(a.includes('No aplica al alcance del LIMS Prueba'));
  assert.ok(!a.includes('Tipo de seccion desconocido'));
  const v = VS.validators.RA(doc([base()], [tabla(true)]));
  assert.strictEqual(v.valid, true);
  assert.strictEqual(v.summary.riesgosTotal, 1);
});

let fallos = 0;
for (const [n, f] of tests) {
  try { f(); console.log('ok   ' + n); } catch (e) { fallos++; console.log('FALLA ' + n + ' :: ' + (e && e.message ? e.message.slice(0, 300) : e)); }
}
console.log(`${tests.length - fallos}/${tests.length}`);
process.exit(fallos ? 1 : 0);
