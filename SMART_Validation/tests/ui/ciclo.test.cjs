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
  caso('PEOPLE (personal generado) no cuenta como documento ni como pendiente', () => {
    const r = avanceCiclo({ HLRA: 'approved', VP: 'approved', PEOPLE: 'draft', people: 'draft' });
    assert.strictEqual(r.presentes, 2); assert.strictEqual(r.aprobados, 2);
    assert.strictEqual(r.texto, '2 de 2 documentos aprobados');
    const f = avanceCiclo({ HLRA: 'draft', PEOPLE: 'draft' }, { disponible: true, documentos: { HLRA: { estado: 'aprobado' }, PEOPLE: { estado: 'no_enviado' } } });
    assert.strictEqual(f.texto, '1 de 1 documentos aprobados');
    assert.strictEqual(avanceCiclo({ PEOPLE: 'draft' }).texto, 'Sin documentos');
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
  const F = (docs) => ({ disponible: true, documentos: Object.fromEntries(Object.entries(docs).map(([k, v]) => [k, { estado: v }])) });
  caso('con firma disponible: aprobado solo si Firmas dice "aprobado" (el estado local no cuenta)', () => {
    const r = avanceCiclo({ HLRA: 'approved', VP: 'approved' }, F({ HLRA: 'aprobado', VP: 'en_revision' }));
    assert.deepStrictEqual(estados(r)[0], 'en-curso');
    assert.strictEqual(r.aprobados, 1); assert.strictEqual(r.presentes, 2);
    assert.strictEqual(r.texto, '1 de 2 documentos aprobados');
    assert.ok(!('sinDatoFirmas' in r));
  });
  caso('con firma disponible: etapa completa solo si todos sus documentos presentes estan aprobados', () => {
    const r = avanceCiclo({ HLRA: 'draft', VP: 'draft', URS: 'draft' }, F({ HLRA: 'aprobado', VP: 'aprobado', URS: 'en_aprobacion' }));
    assert.deepStrictEqual(estados(r), ['completa', 'en-curso', 'pendiente', 'pendiente', 'pendiente']);
    assert.strictEqual(r.texto, '2 de 3 documentos aprobados');
  });
  caso('con firma disponible y ninguno aprobado: "0 de N documentos aprobados"', () => {
    const r = avanceCiclo({ HLRA: 'draft', VP: 'draft' }, F({ HLRA: 'no_enviado', VP: 'en_revision' }));
    assert.strictEqual(r.texto, '0 de 2 documentos aprobados'); assert.strictEqual(r.aprobados, 0);
  });
  caso('con firma disponible: un documento ausente en la respuesta (omitido) no se cuenta aprobado', () => {
    const r = avanceCiclo({ HLRA: 'approved', VP: 'approved' }, F({ HLRA: 'aprobado' }));
    assert.strictEqual(r.aprobados, 1); assert.deepStrictEqual(estados(r)[0], 'en-curso');
  });
  caso('con firma disponible: tipos en minuscula y estados raros', () => {
    const r = avanceCiclo({ hlra: 'draft', VP: 'draft' }, F({ HLRA: 'aprobado', VP: 'Aprobado' }));
    assert.strictEqual(r.aprobados, 1);
  });
  caso('con firma disponible y sin documentos: "Sin documentos"', () => {
    assert.strictEqual(avanceCiclo({}, F({})).texto, 'Sin documentos');
  });
  caso('sin dato de Firmas: texto "N documentos generados", sinDatoFirmas, y nada aprobado aunque el estado local diga approved', () => {
    const r = avanceCiclo({ HLRA: 'approved', VP: 'approved', URS: 'draft' }, { disponible: false, documentos: {} });
    assert.strictEqual(r.texto, '3 documentos generados'); assert.strictEqual(r.sinDatoFirmas, true);
    assert.strictEqual(r.aprobados, 0);
    assert.deepStrictEqual(estados(r), ['en-curso', 'en-curso', 'pendiente', 'pendiente', 'pendiente']);
    assert.strictEqual(avanceCiclo({ HLRA: 'draft' }, { disponible: false }).texto, '1 documento generado');
  });
  caso('firma invalida (no objeto, sin disponible true) se trata como sin dato', () => {
    assert.strictEqual(avanceCiclo({ HLRA: 'approved' }, { disponible: 'true', documentos: { HLRA: { estado: 'aprobado' } } }).aprobados, 0);
  });
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
