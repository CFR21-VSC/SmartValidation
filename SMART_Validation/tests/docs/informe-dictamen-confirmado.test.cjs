// Confirmacion del dictamen por el administrador, lado del informe (js/pdf-exportacion.js): la marca de resultados, el estado
// de la confirmacion (sin confirmar / vigente / desactualizada), la informacion por protocolo y lo que dice la caja del dictamen.
// Node puro: vm con el tema y el informe reales; sin navegador, sin servidor, sin puertos.
const fs = require('fs'), path = require('path'), vm = require('vm');
const SV = path.resolve(__dirname, '..', '..');

const sb = { console, JSON, Math, Number, String, parseInt, isFinite, Set, Map, Date, Array, Object, RegExp, Intl, setTimeout, clearTimeout, TextEncoder, atob, btoa };
sb.window = sb; sb.document = { createElement: () => ({}) };
vm.createContext(sb);
for (const rel of ['js/validation-suite/core/tema-documentos.js', 'js/pdf-exportacion.js']) vm.runInContext(fs.readFileSync(path.join(SV, rel), 'utf8'), sb, { filename: rel });
const f = (nombre) => vm.runInContext(nombre, sb);
const marca = f('_pdfMarcaResultados'), estado = f('_pdfEstadoConfirmacion'), info = f('_pdfInfoProtocolos'), dictamen = f('_pdfCalcularDictamen'), caja = f('_pdfCajaVeredicto');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const caso = (id, resultado, extra) => Object.assign({ id, resultado, observaciones: 0, ncrs: [] }, extra || {});
const txt = (nodo) => JSON.stringify(nodo);

// ---- marca de resultados ----
const base = [caso('TC-2', 'PASA'), caso('TC-1', 'NO PASA', { ncrs: [{ id: 'NC-1', cerrada: true, justificada: true }] })];
ok(/^[0-9a-f]{8,32}$/.test(marca(base)), 'la marca es hexadecimal corta (la acepta el servidor: 1 a 32 caracteres)');
ok(marca(base) === marca(base.slice().reverse()), 'no depende del orden de los casos');
ok(marca(base) === marca(JSON.parse(JSON.stringify(base))), 'es estable');
ok(marca([caso('TC-1', 'PASA')]) !== marca([caso('TC-1', 'NO PASA')]), 'cambia si cambia el resultado de un caso');
ok(marca([caso('TC-1', 'PASA')]) !== marca([caso('TC-1', 'PASA', { observaciones: 1 })]), 'cambia si el caso pasa a tener observaciones');
ok(marca([caso('TC-1', 'PASA', { observaciones: 1 })]) === marca([caso('TC-1', 'PASA', { observaciones: 3 })]), 'no cambia por la cantidad de observaciones (el dictamen solo mira si hay)');
ok(marca([caso('TC-1', 'NO PASA', { ncrs: [{ id: 'NC-1', cerrada: false, justificada: true }] })]) !== marca([caso('TC-1', 'NO PASA', { ncrs: [{ id: 'NC-1', cerrada: true, justificada: true }] })]), 'cambia si la NCR se cierra');
ok(marca([caso('TC-1', 'NO PASA', { ncrs: [{ id: 'NC-1', cerrada: true, justificada: false }] })]) !== marca([caso('TC-1', 'NO PASA', { ncrs: [{ id: 'NC-1', cerrada: true, justificada: true }] })]), 'cambia si se acepta la limitacion');
ok(marca([caso('TC-1', 'PASA')]) !== marca([caso('TC-1', 'PASA'), caso('TC-2', 'PASA')]), 'cambia si se agrega un caso');
ok(marca([caso('TC-1', 'PASA')]) !== marca([caso('TC-1', 'pasa en otro formato desconocido')]), 'un resultado desconocido es distinto de uno valido');
ok(/^[0-9a-f]+$/.test(marca([])), 'sin casos tambien da una marca');

// ---- estado de la confirmacion ----
const conf = (extra) => Object.assign({ valor: 'CUMPLE', propuesto: 'CUMPLE', base: marca(base), porNombre: 'Ana Revisora', cuando: 1790000000 }, extra || {});
ok(estado(null, marca(base)) === 'sin' && estado(undefined, marca(base)) === 'sin' && estado({}, marca(base)) === 'sin', 'sin confirmacion: "sin"');
ok(estado(conf(), marca(base)) === 'vigente', 'misma marca: vigente');
ok(estado(conf(), marca([caso('TC-1', 'PASA')])) === 'desactualizada', 'otra marca: desactualizada');
ok(estado(conf({ valor: 'OTRO' }), marca(base)) === 'sin', 'una confirmacion con un valor que no es de los cuatro no se toma en cuenta');
ok(estado('texto', marca(base)) === 'sin' && estado(5, marca(base)) === 'sin', 'una confirmacion que no es un objeto no se toma en cuenta');

// ---- informacion por protocolo ----
const sesion = {
  protocols: [{ id: 'p1', code: 'POQ-1', name: 'Operacional' }, { id: 'p2', code: 'PIQ-1', name: 'Instalacion' }],
  groups: [{ id: 'g1', protocolId: 'p1' }, { id: 'g2', protocolId: 'p1' }, { id: 'g3', protocolId: 'p2' }],
  tests: [
    { id: 't1', tcId: 'TC-OQ-001', name: 'Uno', groupId: 'g1', resultado: 'PASA', evidences: [] },
    { id: 't2', tcId: 'TC-OQ-002', name: 'Dos', groupId: 'g2', resultado: 'PASA CON OBSERVACIONES', evidences: [] },
    { id: 't3', tcId: 'TC-IQ-001', name: 'Tres', groupId: 'g3', resultado: 'PASA', evidences: [] },
    { id: 't4', tcId: 'TC-X', name: 'Sin carpeta', groupId: 'g9', resultado: 'NO PASA', evidences: [] }
  ],
  packageDocs: []
};
const todos = info(sesion, sesion.tests, {});
ok(todos.length === 2 && todos[0].id === 'p1' && todos[1].id === 'p2', 'un renglon por protocolo con pruebas en el alcance, en el orden del proyecto');
ok(todos[0].casos.length === 2 && todos[0].dictamen.clave === 'CUMPLE_OBSERVACIONES' && todos[1].dictamen.clave === 'CUMPLE', 'el dictamen del protocolo se calcula con TODAS sus pruebas (de todas sus carpetas)');
ok(todos[0].completo === true && todos[1].completo === true, 'el alcance cubre todo el protocolo: completo');
ok(todos.every(p => p.estado === 'sin'), 'sin confirmaciones: "sin"');
const soloUna = info(sesion, [sesion.tests[0]], {});
ok(soloUna.length === 1 && soloUna[0].id === 'p1' && soloUna[0].completo === false && soloUna[0].casos.length === 2, 'una sola prueba en el alcance: el protocolo se muestra pero no esta completo, y su dictamen sigue siendo el del protocolo entero');
ok(info(sesion, [sesion.tests[3]], {}).length === 0, 'una prueba sin carpeta o sin protocolo no inventa un protocolo');
const marcaP1 = todos[0].marca;
const conF = { p1: { valor: 'CUMPLE_OBSERVACIONES', propuesto: 'CUMPLE_OBSERVACIONES', base: marcaP1, porNombre: 'Ana Revisora', comentario: '', cuando: 1790000000 } };
ok(info(sesion, sesion.tests, conF)[0].estado === 'vigente' && info(sesion, sesion.tests, conF)[1].estado === 'sin', 'la confirmacion de un protocolo no toca al otro');
const cambiada = JSON.parse(JSON.stringify(sesion)); cambiada.tests[0].resultado = 'NO PASA';
ok(info(cambiada, cambiada.tests, conF)[0].estado === 'desactualizada', 'si cambia el resultado de una prueba, la confirmacion queda desactualizada');
ok(info(sesion, sesion.tests, null)[0].estado === 'sin', 'sin poder consultar al servidor (null): no se inventa una confirmacion');
ok(info(sesion, sesion.tests, { p1: 'basura', p2: { valor: 'CUMPLE' } }).every(p => p.estado === 'sin'), 'confirmaciones mal formadas se ignoran');
const dosPasos = JSON.parse(JSON.stringify(sesion)); dosPasos.tests[1].resultado = 'PASA';
ok(info(dosPasos, dosPasos.tests, conF)[0].estado === 'desactualizada', 'un cambio de resultado que mueve el dictamen tambien la deja desactualizada');

// ---- la caja del dictamen ----
const dProp = dictamen([caso('TC-1', 'PASA')]);                // Cumple
const pinfo = (extra) => Object.assign({ id: 'p1', rotulo: 'POQ-1', dictamen: dProp, estado: 'sin', completo: true, confirmacion: null }, extra || {});
const sin = txt(caja(dProp, pinfo()));
ok(/RESULTADO PROPUESTO POR EL SISTEMA/.test(sin) && /Pendiente de confirmaci/.test(sin) && !/Dictamen confirmado por/.test(sin), 'sin confirmar: resultado propuesto y pendiente de confirmacion');
ok(/RESULTADO PROPUESTO POR EL SISTEMA/.test(txt(caja(dProp, null))) && /Pendiente de confirmaci/.test(txt(caja(dProp, null))), 'sin informacion de protocolo (alcance parcial): igual que sin confirmar');
const vig = txt(caja(dProp, pinfo({ estado: 'vigente', confirmacion: { valor: 'CUMPLE', propuesto: 'CUMPLE', comentario: '', porNombre: 'Ana Revisora', cuando: 1790000000 } })));
ok(/DICTAMEN CONFIRMADO POR EL ADMINISTRADOR/.test(vig) && /Dictamen confirmado por Ana Revisora el \d{2}\/\d{2}\/\d{4}/.test(vig) && /Coincide con el resultado propuesto/.test(vig) && !/Pendiente de confirmaci/.test(vig), 'confirmado igual al propuesto: "Dictamen confirmado por <nombre> el <fecha>" y dice que coincide');
const dif = txt(caja(dProp, pinfo({ estado: 'vigente', confirmacion: { valor: 'NO_CUMPLE', propuesto: 'CUMPLE', comentario: 'Hay una falla que el sistema no ve.', porNombre: 'Ana Revisora', cuando: 1790000000 } })));
ok(/No cumple/.test(dif) && /Resultado propuesto por el sistema: Cumple/.test(dif) && /Hay una falla que el sistema no ve\./.test(dif) && /Dictamen confirmado por Ana Revisora/.test(dif), 'confirmado distinto del propuesto: muestra ambos y el comentario');
const des = txt(caja(dProp, pinfo({ estado: 'desactualizada', confirmacion: { valor: 'NO_CUMPLE', propuesto: 'CUMPLE', comentario: 'x', porNombre: 'Ana Revisora', cuando: 1790000000 } })));
ok(/RESULTADO PROPUESTO POR EL SISTEMA/.test(des) && /desactualizada/.test(des) && /confirmar de nuevo/.test(des) && !/DICTAMEN CONFIRMADO POR EL ADMINISTRADOR/.test(des), 'desactualizada: vuelve a mostrar el propuesto con el aviso');
const html = txt(caja(dProp, pinfo({ estado: 'vigente', confirmacion: { valor: 'NO_CUMPLE', propuesto: 'CUMPLE', comentario: '<script>alert(1)</script>', porNombre: '<img src=x onerror=alert(1)>', cuando: 1790000000 } })));
ok(html.includes('<script>alert(1)</script>') && html.includes('<img src=x onerror=alert(1)>'), 'el comentario y el nombre con marcado salen como texto literal (nodos de texto de pdfMake)');

console.log(fallos ? 'informe-dictamen-confirmado: FALLARON ' + fallos : 'informe-dictamen-confirmado: TODO OK');
process.exit(fallos ? 1 : 0);
