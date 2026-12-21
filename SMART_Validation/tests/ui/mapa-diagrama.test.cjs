// Prueba (Node puro) de la disposicion del diagrama del mapa y de los textos de presentacion. Sin DOM.
const path = require('path');
const assert = require('assert');
const fs = require('fs');

const cargar = (f) => import('data:text/javascript;base64,' + Buffer.from(fs.readFileSync(path.resolve(__dirname, '..', '..', 'ui', f), 'utf8')).toString('base64'));
const campo = (v, t) => ({ v, o: v ? { t: t || 'persona' } : null });
const paso = (id, proceso, quien, extra) => ({
  id, estado: 'borrador', fin: false, proceso: campo(proceso), quien: campo(quien), donde: { ...campo('LIMS'), fuera: false },
  dato: { ...campo('Muestra'), accion: 'crea' }, decision: null, funciones: [], ...extra
});

(async () => {
  const D = await cargar('mapa-diagrama.js');
  const L = await cargar('mapa-logica.js');
  let fallos = 0;
  const caso = (n, fn) => { try { fn(); console.log('OK   ' + n); } catch (e) { console.log('FALLA ' + n + ': ' + e.message); fallos++; } };

  const mapa = {
    inicio: 'P1', conexiones: [{ desde: 'P1', hasta: 'P2' }, { desde: 'P3', hasta: 'P5' }],
    pasos: [paso('P1', 'Recibir la muestra', 'Recepción'),
      paso('P2', 'Decidir si cumple', 'Analista', { decision: { pregunta: { v: '¿Cumple?', o: { t: 'persona' } }, salidas: [{ etiqueta: 'Sí', destino: 'P3' }, { etiqueta: 'No', destino: 'P4' }] } }),
      paso('P3', 'Registrar', 'Analista', { donde: { ...campo('Planilla'), fuera: true } }),
      paso('P4', 'Rechazar la muestra', 'Recepción', { fin: true }),
      paso('P5', 'Informar', 'Jefe de Calidad', { fin: true }),
      paso('P6', 'Paso suelto', null)]
  };

  caso('el proyecto cerrado se explica con palabras y sin bloqueo no hay texto', () => {
    assert.ok(/cerrado/.test(L.textoBloqueo('proyecto_cerrado')));
    assert.ok(/cerrado/.test(L.mensajeDeError({ datos: { reason: 'proyecto_cerrado' } })));
    assert.ok(L.textoBloqueo('estado_sin_dato').length > 0 && L.textoBloqueo('otro_codigo').length > 0);
    assert.strictEqual(L.textoBloqueo(null), '');
  });

  caso('columnas por distancia desde el inicio; los inalcanzables van despues', () => {
    const c = D.columnas(mapa);
    assert.deepStrictEqual([c.get('P1'), c.get('P2'), c.get('P3'), c.get('P4'), c.get('P5')], [0, 1, 2, 2, 3]);
    assert.ok(c.get('P6') > 3);
  });
  caso('carriles por quien, con «Sin asignar» para el paso sin rol', () => {
    const L1 = D.disenar(mapa);
    assert.deepStrictEqual(L1.carriles.map((c) => c.nombre), ['Recepción', 'Analista', 'Jefe de Calidad', 'Sin asignar']);
    assert.strictEqual(L1.nodos.length, 6);
  });
  caso('decision en rombo, fuera del sistema marcado, aristas con etiqueta', () => {
    const L1 = D.disenar(mapa);
    const n = (id) => L1.nodos.find((x) => x.id === id);
    assert.ok(n('P2').decision && !n('P1').decision && n('P3').fuera && !n('P1').fuera && n('P1').inicio && n('P4').fin);
    assert.deepStrictEqual(L1.aristas.filter((a) => a.etiqueta).map((a) => a.etiqueta).sort(), ['No', 'Sí']);
    assert.strictEqual(L1.aristas.length, 4);
  });
  caso('ningun nodo se superpone con otro', () => {
    const ns = D.disenar(mapa).nodos;
    for (let i = 0; i < ns.length; i++) for (let j = i + 1; j < ns.length; j++) {
      const a = ns[i], b = ns[j];
      const choca = a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
      assert.ok(!choca, a.id + ' choca con ' + b.id);
    }
  });
  caso('mapa vacio y arista a un paso inexistente no rompen', () => {
    assert.strictEqual(D.disenar({ inicio: null, conexiones: [], pasos: [] }).nodos.length, 0);
    const m2 = { inicio: 'P1', conexiones: [{ desde: 'P1', hasta: 'P9' }], pasos: [paso('P1', 'Uno', 'X')] };
    assert.strictEqual(D.disenar(m2).aristas.length, 0);
  });
  caso('ciclo: una arista que vuelve atras no cuelga la disposicion', () => {
    const m3 = { inicio: 'P1', conexiones: [{ desde: 'P1', hasta: 'P2' }, { desde: 'P2', hasta: 'P1' }], pasos: [paso('P1', 'Uno', 'X'), paso('P2', 'Dos', 'X')] };
    const L3 = D.disenar(m3);
    assert.ok(L3.aristas.some((a) => a.vuelta));
  });
  caso('partirTexto parte, acota y marca lo que sobra', () => {
    assert.deepStrictEqual(D.partirTexto('uno dos tres', 7, 3), ['uno dos', 'tres']);
    const t = D.partirTexto('a'.repeat(100) + ' b c d e f g h i j k l m n o p q r s t u v w x y z', 10, 2);
    assert.strictEqual(t.length, 2); assert.ok(t[1].endsWith('…') && t[0].length <= 10);
    assert.deepStrictEqual(D.partirTexto('', 10, 2), []);
  });
  caso('el texto de un paso nunca se interpreta como marcado (solo se arma con textContent)', () => {
    const src = fs.readFileSync(path.resolve(__dirname, '..', '..', 'ui', 'mapa-diagrama.js'), 'utf8') + fs.readFileSync(path.resolve(__dirname, '..', '..', 'ui', 'screens', 'mapa-proceso.js'), 'utf8');
    assert.ok(!/innerHTML|outerHTML|insertAdjacentHTML|document\.write|localStorage|sessionStorage|eval\(/.test(src));
  });
  caso('origen en palabras', () => {
    assert.strictEqual(L.textoOrigen({ t: 'persona', turno: 3 }), 'Lo dijo la persona (turno 3)');
    assert.strictEqual(L.textoOrigen({ t: 'persona', turno: null }), 'Cargado a mano');
    assert.ok(L.textoOrigen({ t: 'propuesto', confirmado: false }).includes('falta confirmar'));
    assert.ok(L.textoOrigen({ t: 'propuesto', confirmado: true, confirmado_por: 'ana' }).includes('ana'));
    assert.strictEqual(L.textoOrigen({ t: 'manual', fuente: 'Alta de muestra', pagina: 12 }), 'Manual: Alta de muestra, p. 12');
    assert.strictEqual(L.textoOrigen(null), 'Sin dato todavía');
    assert.strictEqual(L.tonoOrigen({ t: 'propuesto', confirmado: false }), 'atencion');
  });
  caso('mensajes de error en palabras claras y sin datos del servidor', () => {
    assert.ok(L.mensajeDeError({ datos: { reason: 'conflicto_rev' } }).includes('cambió'));
    assert.strictEqual(L.mensajeDeError({ message: 'x' }), 'x');
    assert.ok(L.formatoUsd(0.0042).startsWith('USD 0,004'));
  });
  caso('textos de cambios y sugerencias: ids y valores, aviso del turno con conteos', () => {
    assert.strictEqual(L.textoCambio({ paso: 'P2', tipo: 'proceso', antes: 'Recibir', despues: 'Recibir y rotular' }), 'P2 · Qué se hace: antes «Recibir» → ahora «Recibir y rotular»');
    assert.ok(L.textoCambio({ paso: 'P1', tipo: 'flujo', antes: null, despues: 'P1>P3' }).includes('(vacío)'));
    assert.ok(L.textoSugerencia({ paso: 'P1', tipo: 'quien', antes: 'Recepción', valor: 'Depósito' }).includes('sugiere «Depósito»'));
    const av = L.avisoDeTurno({ sugeridas: 2, cambios_aplicados: [{ paso: 'P1', tipo: 'quien' }] });
    assert.ok(av.includes('Mapi quiso cambiar 2 datos ya cargados y no se aplicaron') && av.includes('corrigió 1 dato'));
    assert.strictEqual(L.avisoDeTurno({}), '');
  });
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
