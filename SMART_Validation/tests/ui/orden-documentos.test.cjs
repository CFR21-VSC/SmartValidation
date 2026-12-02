// Prueba del orden unico de documentos: ui/orden-documentos.js y el asistente (wizard-state.js).
const fs = require('fs'), path = require('path'), vm = require('vm');
const SRV = path.resolve(__dirname, '..', '..');
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

(async () => {
  const CICLO = 'HLRA VP URS FRS DS RA IRA RRM MTR PIQ IIQ RIQ POQ IOQ NCR ROQ PPQ IPQ RPQ VSR'.split(' ');
  let m = null;
  try { m = await import('data:text/javascript;base64,' + fs.readFileSync(path.join(SRV, 'ui', 'orden-documentos.js')).toString('base64')); }
  catch (e) { ok(false, 'se puede importar ui/orden-documentos.js (' + e.message + ')'); }
  if (m) {
    ok(JSON.stringify(m.ORDEN_CICLO) === JSON.stringify(CICLO), 'ORDEN_CICLO tiene los 20 tipos en el orden canonico');
    ok(JSON.stringify(m.ORDEN_ANEXOS) === JSON.stringify(['AEX', 'EVRA', 'EVPROT', 'EVIR']), 'ORDEN_ANEXOS correcto');
    ok(m.compararTipos('NCR', 'ROQ') < 0, 'NCR va antes que ROQ');
    ok(m.compararTipos('ZZZ', 'VSR') > 0, 'un tipo desconocido va despues de VSR');
    ok(m.compararTipos('AEX', 'VSR') > 0, 'AEX va despues de VSR');
    ok(m.compararTipos('EVRA', 'AEX') > 0, 'EVRA va despues de AEX');
    ok(m.compararTipos('ZZZ', 'AAA') > 0 && m.compararTipos('AAA', 'ZZZ') < 0, 'desconocidos entre si: alfabetico');
    ok(m.compararTipos('URS', 'URS') === 0, 'iguales comparan 0');
  }

  // wizard-state.js en un vm con window falso
  const store = {};
  const ls = { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: k => { delete store[k]; } };
  const win = { localStorage: ls };
  win.window = win;
  const ctx = vm.createContext({ window: win, localStorage: ls, console, setTimeout, clearTimeout });
  vm.runInContext(fs.readFileSync(path.join(SRV, 'js/ai-generator/wizard-state.js'), 'utf8'), ctx, { filename: 'wizard-state.js' });
  const WS = win.ValidationSuite && win.ValidationSuite.AIGenerator && win.ValidationSuite.AIGenerator.WizardState;
  ok(!!WS, 'wizard-state.js expone WizardState');
  if (WS) {
    const ACTUAL = 'hlra vp urs frs ds ra ira rrm piq iiq riq poq ioq roq ppq ipq rpq mtr ncr vsr'.split(' ');
    ok(JSON.stringify(WS.getActiveCascade({ moduleInstances: [] })) === JSON.stringify(ACTUAL), 'la secuencia de generacion NO cambio');
    ok(JSON.stringify(Array.from(WS.CASCADE_ORDER)) === JSON.stringify(CICLO.map(t => t.toLowerCase())), 'CASCADE_ORDER = orden canonico en minusculas');
  }
  console.log(fallos ? 'orden-documentos: FALLARON ' + fallos : 'orden-documentos: TODO OK');
  process.exit(fallos ? 1 : 0);
})();
