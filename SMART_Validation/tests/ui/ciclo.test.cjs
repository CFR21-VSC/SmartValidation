// Prueba de ciclo.js (Node puro): etapas del ciclo de validacion y avance a partir de doc_status.
const path = require('path');
const assert = require('assert');

(async () => {
  const fuente = require('fs').readFileSync(path.resolve(__dirname, '..', '..', 'ui', 'ciclo.js'), 'utf8');
  const { ETAPAS, avanceCiclo } = await import('data:text/javascript;base64,' + Buffer.from(fuente).toString('base64'));
  let fallos = 0;
  const caso = (nombre, fn) => {
    try { fn(); console.log('OK   ' + nombre); } catch (e) { console.log('FALLA ' + nombre + ': ' + e.message); fallos++; }
  };
  const estados = (r) => r.etapas.map((e) => e.estado);

  caso('ETAPAS: 5 etapas en orden con sus documentos', () => {
    assert.deepStrictEqual(ETAPAS.map((e) => e.nombre), ['Planificación', 'Requisitos y riesgo', 'IQ', 'OQ y PQ', 'Cierre']);
    assert.deepStrictEqual(ETAPAS[0].docs, ['HLRA', 'VP']);
    assert.deepStrictEqual(ETAPAS[1].docs, ['URS', 'FRS', 'DS', 'RA', 'IRA', 'RRM', 'MTR']);
    assert.deepStrictEqual(ETAPAS[2].docs, ['PIQ', 'IIQ', 'RIQ']);
    assert.deepStrictEqual(ETAPAS[3].docs, ['POQ', 'IOQ', 'ROQ', 'PPQ', 'IPQ', 'RPQ']);
    assert.deepStrictEqual(ETAPAS[4].docs, ['NCR', 'VSR']);
  });
  caso('sin documentos: todo pendiente y texto "Sin documentos"', () => {
    const r = avanceCiclo({});
    assert.deepStrictEqual(estados(r), ['pendiente', 'pendiente', 'pendiente', 'pendiente', 'pendiente']);
    assert.strictEqual(r.aprobados, 0); assert.strictEqual(r.presentes, 0); assert.strictEqual(r.texto, 'Sin documentos');
  });
  caso('undefined y null se tratan como sin documentos', () => {
    assert.strictEqual(avanceCiclo(undefined).texto, 'Sin documentos');
    assert.strictEqual(avanceCiclo(null).presentes, 0);
  });
  caso('etapa completa: todos los presentes aprobados (aunque falten otros tipos)', () => {
    const r = avanceCiclo({ HLRA: 'approved' });
    assert.deepStrictEqual(estados(r), ['completa', 'pendiente', 'pendiente', 'pendiente', 'pendiente']);
    assert.strictEqual(r.texto, '1 de 1 documentos aprobados');
  });
  caso('etapa en curso: alguno presente sin aprobar', () => {
    const r = avanceCiclo({ HLRA: 'approved', VP: 'draft', URS: 'draft', FRS: 'approved' });
    assert.deepStrictEqual(estados(r), ['en-curso', 'en-curso', 'pendiente', 'pendiente', 'pendiente']);
    assert.strictEqual(r.aprobados, 2); assert.strictEqual(r.presentes, 4);
    assert.strictEqual(r.texto, '2 de 4 documentos aprobados');
  });
  caso('ciclo completo', () => {
    const todos = {};
    ETAPAS.forEach((e) => e.docs.forEach((d) => { todos[d] = 'approved'; }));
    const r = avanceCiclo(todos);
    assert.deepStrictEqual(estados(r), ['completa', 'completa', 'completa', 'completa', 'completa']);
    assert.strictEqual(r.aprobados, 20); assert.strictEqual(r.presentes, 20);
  });
  caso('tipos fuera de las etapas cuentan en totales pero no en etapas', () => {
    const r = avanceCiclo({ EVRA: 'approved', EVPROT: 'draft', EVIR: 'draft' });
    assert.deepStrictEqual(estados(r), ['pendiente', 'pendiente', 'pendiente', 'pendiente', 'pendiente']);
    assert.strictEqual(r.aprobados, 1); assert.strictEqual(r.presentes, 3);
    assert.strictEqual(r.texto, '1 de 3 documentos aprobados');
  });
  caso('estado desconocido o needs_revision no cuenta como aprobado', () => {
    const r = avanceCiclo({ PIQ: 'needs_revision', IIQ: 'approved', RIQ: 'Aprobado' });
    assert.deepStrictEqual(estados(r)[2], 'en-curso');
    assert.strictEqual(r.aprobados, 1);
  });
  caso('claves en minuscula se normalizan', () => {
    assert.deepStrictEqual(estados(avanceCiclo({ vp: 'approved' }))[0], 'completa');
  });
  caso('cada etapa trae su nombre', () => {
    assert.deepStrictEqual(avanceCiclo({}).etapas.map((e) => e.nombre), ETAPAS.map((e) => e.nombre));
  });
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
