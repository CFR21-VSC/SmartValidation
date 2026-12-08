// Prueba de las funciones puras del panel Agentes: js/agents-panel.js.
const path = require('path');
const { extraerDeArchivo } = require('./_extraer-funcion.cjs');
const SRV = path.resolve(__dirname, '..', '..');
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

const AGENTES = [{ id: 'clasificador-gamp', nombre: 'Gampi', linea: 'Categoría GAMP del sistema', etapas: ['inicio', 'HLRA', 'VP'], clase: 'ap-av-gampi' }];
const codigo = extraerDeArchivo(path.join(SRV, 'js', 'agents-panel.js'), ['etapaDeDocumento', 'agenteDeEtapa']);
let etapaDeDocumento, agenteDeEtapa;
try { ({ etapaDeDocumento, agenteDeEtapa } = new Function('AGENTES', codigo + '\nreturn { etapaDeDocumento, agenteDeEtapa };')(AGENTES)); }
catch (e) { ok(false, 'se pueden extraer las funciones de js/agents-panel.js (' + e.message + ')'); }

if (etapaDeDocumento) {
  ok(etapaDeDocumento(null) === 'inicio' && etapaDeDocumento({ type: 'hlra' }) === 'HLRA', 'etapa por documento');
  ok(agenteDeEtapa('inicio').id === 'clasificador-gamp' && agenteDeEtapa('VP') && agenteDeEtapa('HLRA'), 'Gampi en inicio, HLRA y VP');
  ok(agenteDeEtapa('URS') === null && agenteDeEtapa('VSR') === null, 'sin agente en las demás etapas');
}
console.log(fallos ? 'agents-panel-logica: FALLARON ' + fallos : 'agents-panel-logica: TODO OK');
process.exit(fallos ? 1 : 0);
