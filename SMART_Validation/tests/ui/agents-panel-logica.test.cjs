// Prueba de las funciones puras del panel Agentes: js/agents-panel.js.
const path = require('path');
const { extraerDeArchivo } = require('./_extraer-funcion.cjs');
const SRV = path.resolve(__dirname, '..', '..');
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

const AGENTES = [{ id: 'clasificador-gamp', nombre: 'Gampi', linea: 'Categoría GAMP del sistema', etapas: ['inicio', 'HLRA', 'VP'], clase: 'ap-av-gampi' }];
const NOMBRES = ['etapaDeDocumento', 'agenteDeEtapa', 'calcularPaso', 'disponible', 'contarCaracteres', 'mensajeDeError', 'corridaDesdeRespuesta', 'fraseDePisoYTecho', 'corridaPendiente', 'contarRecortado'];
const codigo = extraerDeArchivo(path.join(SRV, 'js', 'agents-panel.js'), NOMBRES);
let etapaDeDocumento, agenteDeEtapa, calcularPaso, disponible, contarCaracteres, mensajeDeError, corridaDesdeRespuesta, fraseDePisoYTecho, corridaPendiente, contarRecortado;
try { ({ etapaDeDocumento, agenteDeEtapa, calcularPaso, disponible, contarCaracteres, mensajeDeError, corridaDesdeRespuesta, fraseDePisoYTecho, corridaPendiente, contarRecortado } = new Function('AGENTES', codigo + '\nreturn { ' + NOMBRES.join(', ') + ' };')(AGENTES)); }
catch (e) { ok(false, 'se pueden extraer las funciones de js/agents-panel.js (' + e.message + ')'); }

if (etapaDeDocumento) {
  ok(etapaDeDocumento(null) === 'inicio' && etapaDeDocumento({ type: 'hlra' }) === 'HLRA', 'etapa por documento');
  ok(agenteDeEtapa('inicio').id === 'clasificador-gamp' && agenteDeEtapa('VP') && agenteDeEtapa('HLRA'), 'Gampi en inicio, HLRA y VP');
  ok(agenteDeEtapa('URS') === null && agenteDeEtapa('VSR') === null, 'sin agente en las demás etapas');
}

// Estado del servidor (forma de GET /agentes/estado) con valores por defecto de «todo listo».
const est = (c) => Object.assign({ ok: true, permitido: true, puede: true, motivo_no: null,
  descripcion: { presente: true, chars: 300, minimo: 200, maximo: 8000 },
  consentimiento: { dado: true, vigente: true, version_actual: 'v1', texto: 't' } }, c || {});
if (calcularPaso) {
  const filas = [
    ['sin estado', null, {}, 'no_disponible'],
    ['sin permiso (permitido false)', est({ permitido: false, puede: false, motivo_no: 'sin_permiso' }), {}, 'no_disponible'],
    ['sin bloque de descripcion', { ok: true, permitido: true, puede: true }, {}, 'no_disponible'],
    ['descripcion ausente', est({ descripcion: { presente: false, chars: 0, minimo: 200, maximo: 8000 } }), {}, 'sin_descripcion'],
    ['descripcion de 199', est({ descripcion: { presente: true, chars: 199, minimo: 200, maximo: 8000 } }), {}, 'sin_descripcion'],
    ['descripcion de 200 sin consentimiento vigente', est({ descripcion: { presente: true, chars: 200 }, consentimiento: { dado: true, vigente: false } }), {}, 'sin_consentimiento'],
    ['listo para correr', est(), {}, 'listo'],
    ['listo con vista sin corrida', est(), { corrida: null }, 'listo'],
    ['con propuesta sin decision', est(), { corrida: { resultado: 'propuesta', categoria: '4', decision: null, error: null } }, 'resultado'],
    ['requiere revision humana sin decision', est(), { corrida: { resultado: 'requiere_humano', categoria: null, decision: null, error: null } }, 'resultado'],
    ['con decision', est(), { corrida: { resultado: 'propuesta', categoria: '4', decision: 'aceptada', error: null } }, 'decidida'],
    ['con error', est(), { corrida: { error: { texto: 'x', reintentar: true } } }, 'error'],
    ['corrida con error de contrato', est(), { corrida: { resultado: 'error_contrato', decision: null, error: { texto: 'x', reintentar: true } } }, 'error'],
    ['agentes apagados no cambia el paso (sin descripcion)', est({ puede: false, motivo_no: 'apagado', descripcion: { presente: false, chars: 0 } }), {}, 'sin_descripcion'],
    ['sin clave no cambia el paso (sin consentimiento)', est({ puede: false, motivo_no: 'sin_clave', consentimiento: { vigente: false } }), {}, 'sin_consentimiento'],
    ['apagado con todo cargado sigue en listo', est({ puede: false, motivo_no: 'apagado' }), {}, 'listo']
  ];
  filas.forEach(([nombre, e, v, esperado]) => { const r = calcularPaso(e, v); ok(r === esperado, 'calcularPaso: ' + nombre + ' -> ' + esperado + (r === esperado ? '' : ' (dio ' + r + ')')); });
  ok(disponible(est()) === true && disponible(est({ puede: false, motivo_no: 'apagado' })) === false && disponible(null) === false && disponible(est({ puede: undefined })) === false, 'disponible: solo con puede === true');
}
if (contarCaracteres) {
  ok(contarCaracteres('a\u{1F600}b') === 3 && contarCaracteres('') === 0 && contarCaracteres('abc') === 3, 'contarCaracteres cuenta los caracteres de mas de 16 bits como uno');
}

if (mensajeDeError) {
  const T = (nombre, st, d, texto, reint) => { const r = mensajeDeError(st, d); ok(r && r.texto === texto && r.reintentar === reint, 'mensajeDeError: ' + nombre + (r ? '' : ' (null)')); };
  T('sin respuesta', null, null, 'No hay conexión con el servidor.', true);
  T('401', 401, {}, 'La sesión venció. Volvé a ingresar; lo que escribiste se conserva.', false);
  T('400 sin_descripcion', 400, { reason: 'sin_descripcion', campo: 'descripcion_sistema', error: 'El proyecto no tiene descripción del sistema.' }, 'El proyecto no tiene descripción del sistema.', false);
  T('400 con campo', 400, { campo: 'descripcion_sistema', error: 'Muy corta.' }, 'Muy corta.', false);
  T('403 sin consentimiento', 403, { reason: 'sin_consentimiento', error: 'x' }, 'Falta el consentimiento de este proyecto.', false);
  T('403 sin permiso', 403, { ok: false }, 'No tenés permiso para usar agentes en este proyecto.', false);
  T('429', 429, {}, 'Se alcanzó un tope de uso. Probá más tarde o avisá al administrador.', false);
  T('502', 502, { corrida_id: 'a' }, 'El proveedor de IA no pudo completar la solicitud.', true);
  T('503', 503, { reason: 'agentes_apagados' }, 'Los agentes no están disponibles en este servidor.', false);
  T('200 error_contrato', 200, { ok: true, resultado: 'error_contrato' }, 'El modelo no devolvió un formulario válido; derivar a QA.', true);
  T('500', 500, { ok: false }, 'Error interno del agente.', true);
  T('otro', 418, {}, 'Error interno del agente.', true);
}
if (corridaDesdeRespuesta) {
  const salida = { resultado: 'propuesta', categoria_propuesta: '3', recorrido: ['a', 'b'], respuestas: [{ pregunta_id: 'Q1', opcion: 'software', fundamento: 'f', cita: 'c' }], faltantes: ['Q2'],
    avisos: [{ codigo: 'X', mensaje: 'm' }], piso_categoria: '3', techo_categoria: '3' };
  const fresca = corridaDesdeRespuesta(Object.assign({ ok: true, corrida_id: 'abc' }, salida));
  ok(fresca && fresca.id === 'abc' && fresca.resultado === 'propuesta' && fresca.categoria === '3' && fresca.piso === '3' && fresca.techo === '3' && fresca.respuestas.length === 1 && fresca.recorrido.length === 2 && fresca.faltantes[0] === 'Q2' && fresca.avisos[0].mensaje === 'm' && fresca.decision === null && fresca.error === null, 'corridaDesdeRespuesta: respuesta del POST');
  const guardada = corridaDesdeRespuesta({ ok: true, corrida: { id: 'xyz', resultado: 'requiere_humano', categoria_propuesta: null, decision: 'rechazada', salida_json: Object.assign({}, salida, { resultado: 'requiere_humano', categoria_propuesta: null, piso_categoria: '3', techo_categoria: '5' }) } });
  ok(guardada && guardada.id === 'xyz' && guardada.resultado === 'requiere_humano' && guardada.categoria === null && guardada.piso === '3' && guardada.techo === '5' && guardada.decision === 'rechazada' && guardada.respuestas.length === 1, 'corridaDesdeRespuesta: corrida guardada (GET /corridas/{id})');
  const errC = corridaDesdeRespuesta({ ok: true, corrida_id: 'e1', resultado: 'error_contrato', categoria_propuesta: null, respuestas: [], recorrido: [], faltantes: [], avisos: [] });
  ok(errC && errC.error && errC.error.reintentar === true && /derivar a QA/.test(errC.error.texto), 'corridaDesdeRespuesta: error_contrato trae su error');
  const errG = corridaDesdeRespuesta({ ok: true, corrida: { id: 'e2', resultado: 'error_contrato', categoria_propuesta: null, decision: null, salida_json: null } });
  ok(errG && errG.error && errG.respuestas.length === 0 && errG.recorrido.length === 0, 'corridaDesdeRespuesta: corrida guardada con error y sin salida');
  ok(corridaDesdeRespuesta(null) === null && corridaDesdeRespuesta({}) === null && corridaDesdeRespuesta({ ok: true, corrida: null }) === null, 'corridaDesdeRespuesta: sin datos devuelve null');
}
if (fraseDePisoYTecho) {
  ok(fraseDePisoYTecho('3', '5') === 'categoría mínima 3, máxima 5', 'frase de piso y techo distintos');
  ok(fraseDePisoYTecho('4', '4') === 'categoría 4', 'frase con piso igual al techo');
  ok(fraseDePisoYTecho(null, null) === '' && fraseDePisoYTecho('3', null) === 'categoría mínima 3', 'frase sin datos o solo piso');
}
if (contarRecortado) {
  ok(contarRecortado('a'.repeat(190) + ' '.repeat(15)) === 190 && contarRecortado('  hola \n') === 4, 'contarRecortado: no cuenta los espacios de los extremos');
  ok(contarRecortado('   \n\t ') === 0 && contarRecortado('') === 0, 'contarRecortado: solo espacios cuenta cero');
  ok(contarRecortado(' a b ') === 3 && contarRecortado(' \u{1F600} ') === 1, 'contarRecortado: respeta los espacios del medio y los caracteres de mas de 16 bits');
}
if (corridaPendiente) {
  const u = (c) => est({ ultima_corrida: Object.assign({ id: 'a', resultado: 'propuesta', categoria_propuesta: '3', decision: null }, c) });
  ok(corridaPendiente(u()) === 'a' && corridaPendiente(u({ resultado: 'requiere_humano' })) === 'a', 'corridaPendiente: propuesta o derivación sin decisión');
  ok(corridaPendiente(u({ decision: 'aceptada' })) === null && corridaPendiente(u({ resultado: 'error_contrato' })) === null && corridaPendiente(est()) === null && corridaPendiente(est({ ultima_corrida: null })) === null && corridaPendiente(null) === null, 'corridaPendiente: con decisión, con error o sin corrida no hay pendiente');
}
console.log(fallos ? 'agents-panel-logica: FALLARON ' + fallos : 'agents-panel-logica: TODO OK');
process.exit(fallos ? 1 : 0);
