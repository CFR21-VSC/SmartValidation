// Prueba de ui/acciones.js (Node puro, modulo ES sin DOM): rotulos legibles y reparto de las acciones clasicas.
const path = require('path');
const fs = require('fs');
const assert = require('assert');

(async () => {
  const fuente = fs.readFileSync(path.resolve(__dirname, '..', '..', 'ui', 'acciones.js'), 'utf8');
  const M = await import('data:text/javascript;base64,' + Buffer.from(fuente).toString('base64'));
  let fallos = 0;
  const caso = (nombre, real, esperado) => {
    try { assert.deepStrictEqual(real, esperado); console.log('OK   ' + nombre); }
    catch (e) { console.log('FALLA ' + nombre + ': ' + JSON.stringify(real) + ' != ' + JSON.stringify(esperado)); fallos++; }
  };

  // rotuloAccion: sin emojis sueltos, sin espacios raros, sin MAYUSCULAS sostenidas; los rotulos ya limpios no cambian
  const r = M.rotuloAccion;
  caso('rotulo limpio no cambia', r('Nuevo protocolo'), 'Nuevo protocolo');
  caso('conserva parentesis y siglas', r('Pegar portapapeles (Ctrl+V)'), 'Pegar portapapeles (Ctrl+V)');
  caso('conserva signos de pregunta', r('¿Qué es el Libro?'), '¿Qué es el Libro?');
  caso('conserva RIQ/ROQ/RPQ', r('RIQ/ROQ/RPQ'), 'RIQ/ROQ/RPQ');
  caso('conserva EVRA con raya', r('EVRA — Evaluación de Riesgo'), 'EVRA — Evaluación de Riesgo');
  caso('quita emoji inicial', r('📄 Exportar PDF'), 'Exportar PDF');
  caso('quita emoji con variante', r('⚙️ Contexto del sistema'), 'Contexto del sistema');
  caso('quita emoji final', r('Guardar sesión 💾'), 'Guardar sesión');
  caso('quita simbolos sueltos iniciales', r('+ Importar proyecto'), 'Importar proyecto');
  caso('quita marca de verificacion', r('✓ Abierto'), 'Abierto');
  caso('junta espacios y saltos', r('  Subir \n  imagen\t'), 'Subir imagen');
  caso('MAYUSCULAS sostenidas pasan a frase', r('ACTUALIZAR INFORME DESDE EJECUCIÓN'), 'Actualizar informe desde ejecución');
  caso('MAYUSCULAS conservan siglas cortas', r('EXPORTAR PDF'), 'Exportar PDF');
  caso('vacio pasa a texto de respaldo', r('  '), 'Acción');
  caso('no-texto pasa a texto de respaldo', r(null), 'Acción');
  caso('solo emoji pasa a texto de respaldo', r('📄'), 'Acción');

  // repartirAcciones: primaria + secundarias visibles + resto en "Mas acciones"
  const disp = ['a', 'b', 'c', 'd', 'e', 'f'].map((k) => ({ key: k, label: k.toUpperCase() }));
  const rep = M.repartirAcciones(['a', 'b', 'c', 'd', 'e', 'f'], disp, ['b', 'c', 'x', 'a']);
  caso('visibles en el orden de principales, solo las que existen', rep.visibles.map((a) => a.key), ['b', 'c', 'a']);
  caso('la primera visible es la primaria', rep.primaria && rep.primaria.key, 'b');
  caso('el resto va a Mas acciones en el orden de la seccion', rep.resto.map((a) => a.key), ['d', 'e', 'f']);
  const rep2 = M.repartirAcciones(['a', 'b'], disp, ['a', 'b']);
  caso('sin resto no hay menu', rep2.resto, []);
  const rep3 = M.repartirAcciones(['a', 'b', 'c', 'd', 'e', 'f'], disp, undefined);
  caso('sin principales: las 3 primeras visibles', rep3.visibles.map((a) => a.key), ['a', 'b', 'c']);
  const rep4 = M.repartirAcciones(['a', 'zz'], disp, ['a']);
  caso('las claves que la clasica no tiene se ignoran', [rep4.visibles.length, rep4.resto.length], [1, 0]);
  const rep5 = M.repartirAcciones(['x'], disp, ['x']);
  caso('sin acciones disponibles: vacio y sin primaria', [rep5.visibles, rep5.resto, rep5.primaria], [[], [], null]);
  const rep6 = M.repartirAcciones(['a', 'b', 'c', 'd', 'e', 'f'], disp, ['a', 'b', 'c', 'd', 'e', 'f']);
  caso('como mucho 4 visibles', rep6.visibles.length, 4);

  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
