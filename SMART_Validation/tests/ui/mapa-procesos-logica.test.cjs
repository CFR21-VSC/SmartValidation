// Prueba (Node puro) de los textos y reglas de la lista de procesos. Sin DOM.
const path = require('path');
const assert = require('assert');
const fs = require('fs');

const cargar = (f) => import('data:text/javascript;base64,' + Buffer.from(fs.readFileSync(path.resolve(__dirname, '..', '..', 'ui', f), 'utf8')).toString('base64'));

(async () => {
  const L = await cargar('mapa-procesos-logica.js');
  let fallos = 0;
  const caso = (n, fn) => { try { fn(); console.log('OK   ' + n); } catch (e) { console.log('FALLA ' + n + ': ' + e.message); fallos++; } };
  const proc = (codigo, nombre, extra) => ({ codigo, nombre, orden: Number(codigo.slice(2)), area: null, estado_mapa: 'sin_mapa', ...extra });

  caso('etiquetas de los cuatro estados', () => {
    assert.deepStrictEqual(Object.keys(L.ETIQUETA_ESTADO_MAPA), ['sin_mapa', 'en_conversacion', 'listo_para_cerrar', 'cerrado']);
    assert.strictEqual(L.ETIQUETA_ESTADO_MAPA.sin_mapa, 'Sin mapa');
  });

  caso('textoAviso: por codigo, con conteo y sin interpolar datos del servidor', () => {
    assert.match(L.textoAviso({ codigo: 'proceso_sin_mapa_confirmado', procesos: ['PR1'] }), /^1 proceso todavía/);
    assert.match(L.textoAviso({ codigo: 'proceso_sin_mapa_confirmado', procesos: ['PR1', 'PR2'] }), /^2 procesos todavía/);
    assert.match(L.textoAviso({ codigo: 'nombre_provisorio', procesos: ['PR1'] }), /provisorio/);
    assert.strictEqual(L.textoAviso({ codigo: 'redactores_usan_solo_pr1', procesos: ['PR2'] }), 'Hay algo para revisar en la lista de procesos.');   // aviso retirado
    const raro = L.textoAviso({ codigo: '<img src=x onerror=alert(1)>', procesos: ['<b>'] });
    assert.strictEqual(raro, 'Hay algo para revisar en la lista de procesos.');           // codigo desconocido: texto generico
    assert.ok(!raro.includes('<'));
    assert.strictEqual(L.textoAviso({ codigo: '__proto__' }), 'Hay algo para revisar en la lista de procesos.');
    assert.strictEqual(L.textoAviso({ codigo: 'constructor' }), 'Hay algo para revisar en la lista de procesos.');
    assert.strictEqual(L.textoAviso(null), 'Hay algo para revisar en la lista de procesos.');
  });

  caso('resumenLista', () => {
    assert.strictEqual(L.resumenLista({ resumen: { activos: 2, cerrados: 1 } }), '1 de 2 procesos con mapa cerrado');
    assert.strictEqual(L.resumenLista({ resumen: { activos: 1, cerrados: 0 } }), '0 de 1 proceso con mapa cerrado');
    assert.strictEqual(L.resumenLista({}), '0 de 0 procesos con mapa cerrado');
    assert.strictEqual(L.resumenLista({ resumen: { activos: '<x>', cerrados: 'y' } }), '0 de 0 procesos con mapa cerrado');
  });

  caso('validarNombre: la misma regla que el servidor', () => {
    assert.deepStrictEqual(L.validarNombre('  Alta   de muestras '), { ok: true, valor: 'Alta de muestras' });
    assert.strictEqual(L.validarNombre('').ok, false);
    assert.strictEqual(L.validarNombre('   ').ok, false);
    assert.strictEqual(L.validarNombre('x'.repeat(80)).ok, true);
    assert.strictEqual(L.validarNombre('x'.repeat(81)).ok, false);
    assert.strictEqual(L.validarNombre('con\u0000control').ok, false);
    assert.strictEqual(L.validarNombre('cero\u200bancho').ok, false);
    assert.strictEqual(L.validarNombre(null).ok, false);
    assert.strictEqual(L.validarNombre(5).ok, false);
    assert.strictEqual(L.validarNombre('<img src=x onerror=1>').ok, true);                 // el texto se muestra literal (textContent): no se rechaza
  });

  caso('mensajeDeErrorProcesos: por reason, con codigos desconocidos y sin interpolar', () => {
    for (const r of ['conflicto_lista', 'nombre_repetido', 'limite_procesos', 'turno_en_curso', 'proyecto_cerrado', 'proceso_archivado', 'nombre_invalido']) {
      const m = L.mensajeDeErrorProcesos({ datos: { reason: r } });
      assert.ok(m && m !== 'No se pudo completar la acción.', r);
    }
    assert.strictEqual(L.mensajeDeErrorProcesos({ datos: { reason: '<script>' }, message: '<script>' }), 'No se pudo completar la acción.');
    assert.strictEqual(L.mensajeDeErrorProcesos({ datos: { reason: 'toString' } }), 'No se pudo completar la acción.');
    assert.strictEqual(L.mensajeDeErrorProcesos(null), 'No se pudo completar la acción.');
    assert.strictEqual(L.mensajeDeErrorProcesos({ datos: { reason: 5 } }), 'No se pudo completar la acción.');
  });

  caso('ordenSinMover mueve sin tocar el original y respeta los bordes', () => {
    const o = ['PR1', 'PR2', 'PR3'];
    assert.deepStrictEqual(L.ordenSinMover(o, 0, 2), ['PR2', 'PR3', 'PR1']);
    assert.deepStrictEqual(L.ordenSinMover(o, 2, 0), ['PR3', 'PR1', 'PR2']);
    assert.deepStrictEqual(o, ['PR1', 'PR2', 'PR3']);
    assert.deepStrictEqual(L.ordenSinMover(o, 1, 1), o);
    assert.deepStrictEqual(L.ordenSinMover(o, -1, 1), o);
    assert.deepStrictEqual(L.ordenSinMover(o, 0, 3), o);
    assert.deepStrictEqual(L.ordenSinMover(null, 0, 1), []);
  });

  caso('agruparPorArea con 60 procesos, areas vacias y sin area al final', () => {
    const areas = [{ codigo: 'AR2', nombre: 'Compras', orden: 2 }, { codigo: 'AR1', nombre: 'Finanzas', orden: 1 }, { codigo: 'AR3', nombre: 'Vacia', orden: 3 }];
    const ps = [];
    for (let i = 60; i >= 1; i--) ps.push(proc('PR' + i, 'Proceso ' + i, { area: i <= 20 ? 'AR1' : i <= 40 ? 'AR2' : i <= 55 ? null : 'AR9', estado_mapa: i % 4 === 0 ? 'cerrado' : 'sin_mapa' }));
    const g = L.agruparPorArea(ps, areas);
    assert.deepStrictEqual(g.map((x) => x.area && x.area.codigo), ['AR1', 'AR2', 'AR3', null]);
    assert.strictEqual(g[0].procesos.length, 20); assert.strictEqual(g[1].procesos.length, 20); assert.strictEqual(g[2].procesos.length, 0);
    assert.strictEqual(g[3].procesos.length, 20);                                           // 15 sin area + 5 con un area que ya no existe
    assert.deepStrictEqual(g[0].procesos.map((p) => p.codigo).slice(0, 3), ['PR1', 'PR2', 'PR3']);   // por orden, aunque entren al reves
    assert.strictEqual(g[0].resumen, '5 de 20 cerrados');
    assert.strictEqual(g[2].resumen, '0 de 0 cerrados');
    assert.strictEqual(g.reduce((n, x) => n + x.procesos.length, 0), 60);
    const plano = L.agruparPorArea(ps, []);
    assert.strictEqual(plano.length, 1); assert.strictEqual(plano[0].area, null); assert.strictEqual(plano[0].procesos.length, 60);
    assert.strictEqual(L.agruparPorArea([], [])[0].procesos.length, 0);
  });

  caso('filtrar sin tildes ni mayusculas, por estado y sin guardar nada', () => {
    const ps = [proc('PR1', 'Estabilidades'), proc('PR2', 'Alta de muestras', { estado_mapa: 'cerrado' }), proc('PR3', 'ESTÁBULO de pruebas', { estado_mapa: 'cerrado' }), proc('PR4', 'Reclamos')];
    assert.deepStrictEqual(L.filtrar(ps, { texto: 'estab' }).map((p) => p.codigo), ['PR1', 'PR3']);
    assert.deepStrictEqual(L.filtrar(ps, { texto: '  ESTÁB ' }).map((p) => p.codigo), ['PR1', 'PR3']);
    assert.deepStrictEqual(L.filtrar(ps, { estado: 'cerrado' }).map((p) => p.codigo), ['PR2', 'PR3']);
    assert.deepStrictEqual(L.filtrar(ps, { texto: 'estab', estado: 'cerrado' }).map((p) => p.codigo), ['PR3']);
    assert.deepStrictEqual(L.filtrar(ps, { texto: 'pr4' }).map((p) => p.codigo), ['PR4']);
    assert.strictEqual(L.filtrar(ps, {}).length, 4);
    assert.strictEqual(L.filtrar(ps).length, 4);
    assert.strictEqual(L.filtrar(ps, { texto: 'zzz' }).length, 0);
    assert.strictEqual(L.filtrar(null, { texto: 'a' }).length, 0);
  });

  caso('operacionesMasivas: en el orden elegido, sin repetidos y con tope de 60', () => {
    assert.deepStrictEqual(L.operacionesMasivas('asignar_area', ['PR3', 'PR1', 'PR3'], 'AR2'),
      [{ op: 'proceso_area', codigo: 'PR3', area: 'AR2' }, { op: 'proceso_area', codigo: 'PR1', area: 'AR2' }]);
    assert.deepStrictEqual(L.operacionesMasivas('asignar_area', ['PR1'], null), [{ op: 'proceso_area', codigo: 'PR1', area: null }]);
    assert.deepStrictEqual(L.operacionesMasivas('fuera_alcance', ['PR2', 'PR1']), [{ op: 'fuera_alcance', codigo: 'PR2' }, { op: 'fuera_alcance', codigo: 'PR1' }]);
    assert.deepStrictEqual(L.operacionesMasivas('archivar', ['PR5']), [{ op: 'archivar', codigo: 'PR5' }]);
    const sesenta = Array.from({ length: 60 }, (_, i) => 'PR' + (i + 1));
    assert.strictEqual(L.operacionesMasivas('archivar', sesenta).length, 60);
    assert.throws(() => L.operacionesMasivas('archivar', sesenta.concat('PR61')), RangeError);
    assert.throws(() => L.operacionesMasivas('archivar', []), RangeError);
    assert.throws(() => L.operacionesMasivas('archivar', ['pr1']), RangeError);
    assert.throws(() => L.operacionesMasivas('archivar', ['PR1', '<x>']), RangeError);
    assert.throws(() => L.operacionesMasivas('borrar', ['PR1']), RangeError);
    assert.throws(() => L.operacionesMasivas('asignar_area', ['PR1'], 'x'), RangeError);
    assert.throws(() => L.operacionesMasivas('asignar_area', ['PR1']), RangeError);          // area ausente no es «sin area»: hay que decirlo con null
  });

  // ── E2: funciones de cada proceso ─────────────────────────────────────────────────────────────────────────
  caso('textoAviso de funciones: por codigo y con conteo de ids o de procesos', () => {
    assert.match(L.textoAviso({ codigo: 'funcion_sin_proceso', ids: ['F-1'] }), /^1 función en uso no está en ningún proceso/);
    assert.match(L.textoAviso({ codigo: 'funcion_sin_proceso', ids: ['F-1', 'F-2'] }), /^2 funciones en uso no están en ningún proceso/);
    assert.match(L.textoAviso({ codigo: 'proceso_sin_funciones', procesos: ['PR3'] }), /^1 proceso no tiene funciones/);
    assert.match(L.textoAviso({ codigo: 'proceso_sin_funciones', procesos: ['PR3', 'PR4'] }), /^2 procesos no tienen funciones/);
    assert.match(L.textoAviso({ codigo: 'funcion_huerfana', ids: ['F-9'], procesos: ['PR1'] }), /ya no (está|figura)/);
    assert.ok(!L.textoAviso({ codigo: 'funcion_sin_proceso', ids: ['<b>x</b>'] }).includes('<'));
  });

  caso('mensajeDeErrorProcesos conoce los errores de funciones', () => {
    assert.match(L.mensajeDeErrorProcesos({ datos: { reason: 'funcion_en_uso_en_paso' } }), /Desvinculala primero/);
    assert.match(L.mensajeDeErrorProcesos({ datos: { reason: 'funcion_inexistente' } }), /manual/);
    assert.match(L.mensajeDeErrorProcesos({ datos: { reason: 'limite_funciones' } }), /máximo/);
  });

  caso('marcaOtrosProcesos: «también en PR3, PR4» sin el proceso actual', () => {
    assert.strictEqual(L.marcaOtrosProcesos({ procesos: ['PR1', 'PR3', 'PR4'] }, 'PR1'), 'también en PR3, PR4');
    assert.strictEqual(L.marcaOtrosProcesos({ procesos: ['PR1'] }, 'PR1'), '');
    assert.strictEqual(L.marcaOtrosProcesos({ procesos: [] }, 'PR1'), '');
    assert.strictEqual(L.marcaOtrosProcesos({}, 'PR1'), '');
    assert.strictEqual(L.marcaOtrosProcesos({ procesos: ['PR2', '<b>', 'PR10'] }, 'PR1'), 'también en PR2, PR10');       // lo que no es un codigo no se muestra
  });

  caso('diferenciaDeSeleccion: lo que hay que asignar y quitar, ordenado y sin repetir', () => {
    assert.deepStrictEqual(L.diferenciaDeSeleccion(['F-1', 'F-2'], ['F-2', 'F-3', 'F-3']), { asignar: ['F-3'], quitar: ['F-1'] });
    assert.deepStrictEqual(L.diferenciaDeSeleccion([], []), { asignar: [], quitar: [] });
    assert.deepStrictEqual(L.diferenciaDeSeleccion(['F-2'], ['F-2']), { asignar: [], quitar: [] });
    assert.deepStrictEqual(L.diferenciaDeSeleccion(null, ['F-1']), { asignar: ['F-1'], quitar: [] });
  });

  caso('operacionesDeSeleccion: quitar primero, validar ids y partir en lotes de 10', () => {
    const ops = L.operacionesDeSeleccion('PR2', { asignar: ['F-3'], quitar: ['F-1'] });
    assert.deepStrictEqual(ops, [{ op: 'quitar_funcion', codigo: 'PR2', funcion_id: 'F-1' }, { op: 'asignar_funcion', codigo: 'PR2', funcion_id: 'F-3' }]);
    assert.deepStrictEqual(L.operacionesDeSeleccion('PR2', { asignar: [], quitar: [] }), []);
    assert.throws(() => L.operacionesDeSeleccion('pr2', { asignar: ['F-1'], quitar: [] }), RangeError);
    assert.throws(() => L.operacionesDeSeleccion('PR2', { asignar: ['<x>'], quitar: [] }), RangeError);
    assert.throws(() => L.operacionesDeSeleccion('PR2', { asignar: ['a'.repeat(41)], quitar: [] }), RangeError);
    const muchas = L.operacionesDeSeleccion('PR2', { asignar: Array.from({ length: 25 }, (_, i) => 'F-' + i), quitar: [] });
    const lotes = L.enLotes(muchas, 10);
    assert.deepStrictEqual(lotes.map((l) => l.length), [10, 10, 5]);
    assert.deepStrictEqual(lotes.flat(), muchas);
    assert.deepStrictEqual(L.enLotes([], 10), []);
  });

  caso('filtrarFunciones: busqueda local por nombre sin tildes ni mayusculas, o por id', () => {
    const fs_ = [{ id: 'F-1', nombre: 'Alta de muestra' }, { id: 'F-2', nombre: 'Emisión de informe' }, { id: 'F-3', nombre: null }];
    assert.deepStrictEqual(L.filtrarFunciones(fs_, 'emision').map((f) => f.id), ['F-2']);
    assert.deepStrictEqual(L.filtrarFunciones(fs_, 'F-3').map((f) => f.id), ['F-3']);
    assert.deepStrictEqual(L.filtrarFunciones(fs_, '').map((f) => f.id), ['F-1', 'F-2', 'F-3']);
    assert.deepStrictEqual(L.filtrarFunciones(null, 'x'), []);
  });

  caso('textoFunciones: resumen de la fila del proceso', () => {
    assert.strictEqual(L.textoFunciones({ funciones: [], funciones_confirmadas: false }), 'Sin funciones');
    assert.strictEqual(L.textoFunciones({ funciones: ['F-1'], funciones_confirmadas: false }), '1 función · sin confirmar');
    assert.strictEqual(L.textoFunciones({ funciones: ['F-1', 'F-2'], funciones_confirmadas: true }), '2 funciones · confirmadas');
    assert.strictEqual(L.textoFunciones({}), 'Sin funciones');
  });

  caso('textoMapasIlegibles y el aviso de funciones sin lectura', () => {
    assert.strictEqual(L.textoMapasIlegibles([{ codigo: 'PR1' }, { codigo: 'PR3', mapa_ilegible: true }, { codigo: '<b>', mapa_ilegible: true }, { codigo: 'PR5', mapa_ilegible: true }]),
      'No se pudo leer el mapa de PR3, PR5; el contrato del proyecto no lo incluye.');
    assert.strictEqual(L.textoMapasIlegibles([{ codigo: 'PR1' }]), '');
    assert.strictEqual(L.textoMapasIlegibles(null), '');
    assert.match(L.TEXTO_FUNCIONES_SIN_LECTURA, /No se pudieron leer las funciones del sistema/);
  });

  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
