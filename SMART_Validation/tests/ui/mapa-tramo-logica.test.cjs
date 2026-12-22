// Prueba (Node puro) de los textos y reglas de la edicion por tramo. Sin DOM.
const path = require('path');
const assert = require('assert');
const fs = require('fs');
const cargar = (f) => import('data:text/javascript;base64,' + Buffer.from(fs.readFileSync(path.resolve(__dirname, '..', '..', 'ui', f), 'utf8')).toString('base64'));

(async () => {
  const L = await cargar('mapa-tramo-logica.js');
  let fallos = 0;
  const caso = (n, fn) => { try { fn(); console.log('OK   ' + n); } catch (e) { console.log('FALLA ' + n + ': ' + e.message); fallos++; } };
  const paso = (id, extra) => ({ id, decision: null, fin: false, ...extra });
  const lin = (n) => ({ inicio: 'P1', pasos: Array.from({ length: n }, (_, i) => paso('P' + (i + 1), { fin: i === n - 1 })),
    conexiones: Array.from({ length: n - 1 }, (_, i) => ({ desde: 'P' + (i + 1), hasta: 'P' + (i + 2) })) });

  caso('mensajeDeErrorTramo: por reason, y texto generico para lo desconocido o con markup', () => {
    assert.match(L.mensajeDeErrorTramo({ datos: { reason: 'sin_camino' } }), /No hay un camino/);
    assert.match(L.mensajeDeErrorTramo({ datos: { reason: 'tramo_demasiado_grande' } }), /más de 30 pasos/);
    for (const r of ['tramo_vacio', 'inicio_requerido', 'fin_requerido', 'enganche_faltante', 'enganche_invalido', 'mapa_incoherente', 'tramo_obsoleto',
      'conflicto_rev', 'turno_en_curso', 'proyecto_cerrado', 'proceso_archivado']) assert.ok(L.mensajeDeErrorTramo({ datos: { reason: r } }).length > 10, r);
    assert.strictEqual(L.mensajeDeErrorTramo({ datos: { reason: '<img src=x onerror=1>' } }), 'No se pudo completar la acción.');
    assert.strictEqual(L.mensajeDeErrorTramo({ datos: { reason: 'toString' } }), 'No se pudo completar la acción.');
    assert.strictEqual(L.mensajeDeErrorTramo(null), 'No se pudo completar la acción.');
  });

  caso('textoDescartes: solo codigos conocidos', () => {
    assert.match(L.textoDescartes({ mover_complejo: 1 }), /ramas/);
    assert.strictEqual(L.textoDescartes({ '<b>': 2 }), '');
  });

  caso('textoImpacto: conteo, ids y tope con «y N más»', () => {
    const por = { P1: ['URS-001', 'URS-002', 'URS-003', 'URS-004'], P2: ['URS-003', 'URS-005', 'URS-006', 'URS-007', 'URS-008'] };
    const t = L.textoImpacto({ por_paso: por, items: 8, documentos: [], sin_lectura: [] });
    assert.match(t, /^8 ítems de documentos guardados citan estos pasos: URS-001, URS-002, URS-003, URS-004, URS-005, URS-006 y 2 más\./);
    assert.match(L.textoImpacto({ por_paso: { P1: ['URS-001'] }, items: 1 }), /^1 ítem de documentos guardados cita estos pasos: URS-001\./);
    assert.match(L.textoImpacto({ por_paso: { P1: [] }, items: 0 }), /Ningún ítem/);
  });

  caso('textoImpacto: ids con forma invalida o muy largos se descartan; el texto del servidor no se interpola', () => {
    const t = L.textoImpacto({ por_paso: { P1: ['URS-001', '<img src=x onerror=1>', 'URS-' + '9'.repeat(40)] }, items: 1,
      documentos: [{ tipo: '<b>x</b>', firmado: true }], sin_lectura: ['<script>'] });
    assert.ok(!/[<>]/.test(t), t);
    assert.match(t, /URS-001/);
  });

  caso('textoImpacto: documento firmado, sin saber y sin lectura', () => {
    assert.match(L.textoImpacto({ items: 1, por_paso: { P1: ['URS-001'] }, documentos: [{ tipo: 'URS', firmado: true }] }), /URS está firmado o aprobado: el mapa no lo cambia/);
    assert.match(L.textoImpacto({ items: 1, por_paso: { P1: ['URS-001'] }, documentos: [{ tipo: 'URS', firmado: null }] }), /No se pudo confirmar si el URS está firmado/);
    assert.match(L.textoImpacto({ items: 0, por_paso: {}, sin_lectura: ['URS'] }), /No se pudo leer el documento URS/);
  });

  const vistaUnica = { entradas: [{ desde: 'P2', hacia: 'P3', etiqueta: null }, { desde: 'P2', hacia: 'P4', etiqueta: null }, { desde: 'P8', hacia: 'P4', etiqueta: null }],
    enganches: { candidatos: ['P6'], unico: true, propuestos: [{ desde: 'P2', etiqueta: null, hacia: 'P6' }, { desde: 'P8', etiqueta: null, hacia: 'P6' }] },
    requiere: { inicio: false, fin: false, candidatos_inicio: [], candidatos_fin: [] }, tramo: { pasos: ['P3', 'P4', 'P5'], desde: 'P3', hasta: 'P5' } };
  const vistaVarios = { ...vistaUnica, enganches: { candidatos: ['P6', 'P7'], unico: false, propuestos: [] } };

  caso('enganchesIniciales: una por origen y etiqueta; prellena con un candidato, fuerza elegir con varios', () => {
    const a = L.enganchesIniciales(vistaUnica);
    assert.deepStrictEqual(a, [{ desde: 'P2', etiqueta: null, hacia: 'P6' }, { desde: 'P8', etiqueta: null, hacia: 'P6' }]);
    const b = L.enganchesIniciales(vistaVarios);
    assert.strictEqual(b.length, 2);
    assert.ok(b.every((x) => x.hacia === undefined));
  });

  caso('eleccionCompleta: exige eleccion por entrada, «sin destino» vale, un destino no candidato no', () => {
    assert.strictEqual(L.eleccionCompleta(vistaUnica, L.enganchesIniciales(vistaUnica), null, null).ok, true);
    let r = L.eleccionCompleta(vistaVarios, L.enganchesIniciales(vistaVarios), null, null);
    assert.deepStrictEqual(r, { ok: false, falta: ['enganche:P2', 'enganche:P8'] });
    r = L.eleccionCompleta(vistaVarios, [{ desde: 'P2', etiqueta: null, hacia: 'P6' }, { desde: 'P8', etiqueta: null, hacia: null }], null, null);
    assert.strictEqual(r.ok, true);
    r = L.eleccionCompleta(vistaVarios, [{ desde: 'P2', etiqueta: null, hacia: 'P1' }, { desde: 'P8', etiqueta: null, hacia: null }], null, null);
    assert.deepStrictEqual(r.falta, ['enganche:P2']);
  });

  caso('eleccionCompleta: nuevo inicio y nuevo final obligatorios cuando el servidor los pide', () => {
    const v = { ...vistaUnica, requiere: { inicio: true, fin: true, candidatos_inicio: ['P6'], candidatos_fin: ['P7'] } };
    const e = L.enganchesIniciales(v);
    assert.deepStrictEqual(L.eleccionCompleta(v, e, null, null).falta, ['inicio', 'fin']);
    assert.strictEqual(L.eleccionCompleta(v, e.map((x) => ({ ...x, hacia: null })), 'P6', 'P7').ok, true);
    assert.deepStrictEqual(L.eleccionCompleta(v, e.map((x) => ({ ...x, desde: x.desde === 'P8' ? 'P7' : x.desde })), 'P6', 'P7').falta.includes('fin'), true);
  });

  caso('candidatosMover: solo el caso lineal que el servidor acepta', () => {
    const m = lin(5);
    assert.deepStrictEqual(L.candidatosMover(m, 'P3'), ['P1', 'P4']);                // P2 es su antecesor: ya viene despues
    assert.deepStrictEqual(L.candidatosMover(m, 'P5'), []);                          // final
    const d = lin(5); d.pasos[2].decision = { salidas: [{ destino: 'P4' }, { destino: 'P5' }] };
    assert.deepStrictEqual(L.candidatosMover(d, 'P3'), []);                           // decision
    assert.ok(!L.candidatosMover(d, 'P2').includes('P3'));                            // no se ofrece una decision como destino
    const r = lin(5); r.conexiones.push({ desde: 'P2', hasta: 'P4' });
    assert.deepStrictEqual(L.candidatosMover(r, 'P2'), []);                           // dos salidas
    assert.deepStrictEqual(L.candidatosMover(lin(1), 'P1'), []);
  });

  caso('candidatosConectar: sin si mismo, sin los ya conectados, no decision, tope de 3', () => {
    const m = lin(5);
    assert.deepStrictEqual(L.candidatosConectar(m, 'P2'), ['P1', 'P4', 'P5']);
    const d = lin(5); d.pasos[1].decision = { salidas: [] };
    assert.deepStrictEqual(L.candidatosConectar(d, 'P2'), []);
    const t = lin(6); t.conexiones.push({ desde: 'P1', hasta: 'P3' }, { desde: 'P1', hasta: 'P4' });
    assert.deepStrictEqual(L.candidatosConectar(t, 'P1'), []);
  });

  caso('etiquetaTramo', () => {
    assert.strictEqual(L.etiquetaTramo(vistaUnica), 'P3 a P5 (3 pasos)');
    assert.strictEqual(L.etiquetaTramo({ tramo: { pasos: ['P3'], desde: 'P3', hasta: 'P3' } }), 'P3 (1 paso)');
    assert.strictEqual(L.etiquetaTramo({ tramo: { pasos: ['P3'], desde: '<b>', hasta: 'P3' } }), '');
    assert.strictEqual(L.etiquetaTramo(null), '');
  });

  console.log(fallos ? fallos + ' FALLOS' : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
