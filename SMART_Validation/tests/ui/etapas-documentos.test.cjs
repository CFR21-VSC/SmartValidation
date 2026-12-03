// Prueba de las etapas de documentos: ui/orden-documentos.js (ETAPAS_DOCUMENTOS, agruparPorEtapa). Sin navegador.
const fs = require('fs'), path = require('path');
const SRV = path.resolve(__dirname, '..', '..');
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

(async () => {
  const CICLO = 'HLRA VP URS FRS DS RA IRA RRM MTR PIQ IIQ RIQ POQ IOQ NCR ROQ PPQ IPQ RPQ VSR'.split(' ');
  const m = await import('data:text/javascript;base64,' + fs.readFileSync(path.join(SRV, 'ui', 'orden-documentos.js')).toString('base64'));
  const planos = m.ETAPAS_DOCUMENTOS.reduce((a, e) => a.concat(e.tipos), []);
  ok(planos.length === 20 && new Set(planos).size === 20, 'las etapas cubren 20 tipos sin repetir');
  ok(JSON.stringify([...planos].sort()) === JSON.stringify([...CICLO].sort()), 'son exactamente los 20 tipos del ciclo');
  ok(JSON.stringify(planos) === JSON.stringify(CICLO) && JSON.stringify(m.ORDEN_CICLO) === JSON.stringify(CICLO), 'aplanadas dan el orden canónico y ORDEN_CICLO sale de ellas');
  ok(m.ETAPAS_DOCUMENTOS.map((e) => e.nombre).join('|') === 'Planificación y requisitos|Análisis de riesgos|Calificación de instalación|Calificación operacional|Calificación de desempeño|Cierre', 'nombres y orden de las 6 etapas');
  ok(m.ETAPAS_DOCUMENTOS.every((e) => e.clave && e.tipos.length), 'cada etapa tiene clave y al menos un tipo');
  ok(m.agruparPorEtapa(CICLO).length === 6, 'todos los tipos: 6 grupos');
  ok(m.agruparPorEtapa([]).length === 0 && m.agruparPorEtapa(null).length === 0, 'sin tipos: ningún grupo');
  const g = m.agruparPorEtapa(['VSR', 'ira', 'DS', 'XXX']);
  ok(JSON.stringify(g.map((x) => x.clave + ':' + x.tipos.join(','))) === JSON.stringify(['planificacion:DS', 'riesgos:IRA', 'cierre:VSR']), 'agrupa en orden del libro, ignora desconocidos y omite grupos vacíos');
  console.log(fallos ? 'etapas-documentos: FALLARON ' + fallos : 'etapas-documentos: TODO OK');
  process.exit(fallos ? 1 : 0);
})();
