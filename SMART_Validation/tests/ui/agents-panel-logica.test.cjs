// Prueba de las funciones puras del panel Agentes: js/agents-panel.js.
const path = require('path');
const { extraerDeArchivo } = require('./_extraer-funcion.cjs');
const SRV = path.resolve(__dirname, '..', '..');
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

const AGENTES = [{ id: 'clasificador-gamp', nombre: 'Gampi', linea: 'Categoría GAMP del sistema', etapas: ['inicio', 'HLRA', 'VP'], clase: 'ap-av-gampi' }];
const NOMBRES = ['etapaDeDocumento', 'agenteDeEtapa', 'calcularPaso', 'disponible', 'contarCaracteres'];
const codigo = extraerDeArchivo(path.join(SRV, 'js', 'agents-panel.js'), NOMBRES);
let etapaDeDocumento, agenteDeEtapa, calcularPaso, disponible, contarCaracteres;
try { ({ etapaDeDocumento, agenteDeEtapa, calcularPaso, disponible, contarCaracteres } = new Function('AGENTES', codigo + '\nreturn { ' + NOMBRES.join(', ') + ' };')(AGENTES)); }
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
    ['con propuesta sin decision', est(), { corrida: { categoria_propuesta: 4, decision: null } }, 'resultado'],
    ['con decision', est(), { corrida: { categoria_propuesta: 4, decision: { decision: 'aceptada' } } }, 'decidida'],
    ['con error', est(), { corrida: { error: 'sin_respuesta' } }, 'error'],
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
console.log(fallos ? 'agents-panel-logica: FALLARON ' + fallos : 'agents-panel-logica: TODO OK');
process.exit(fallos ? 1 : 0);
