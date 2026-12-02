// Prueba del orden unico de documentos: ui/orden-documentos.js.
const fs = require('fs'), path = require('path');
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

  console.log(fallos ? 'orden-documentos: FALLARON ' + fallos : 'orden-documentos: TODO OK');
  process.exit(fallos ? 1 : 0);
})();
