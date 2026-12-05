// I5: el reporte de ejecuciones no dice «Sin ejecutar» de una prueba que el proyecto guardado muestra finalizada, y describe los
// filtros para la hoja impresa. Node puro: importa el modulo de la pantalla por su ruta (sin DOM).
const path = require('path'), assert = require('assert'), fs = require('fs');
const { extraerFuncion } = require('./_extraer-funcion.cjs');
const RUTA = process.env.SV_FUENTE_REPORTE || path.resolve(__dirname, '..', '..', 'ui', 'screens', 'reporte-ejecuciones.js');
let fallos = 0;
const caso = (n, fn) => { try { fn(); console.log('OK   ' + n); } catch (e) { console.log('FALLA ' + n + ': ' + e.message.split('\n')[0]); fallos++; } };

(async () => {
  // el modulo importa piezas del DOM: se sustituyen por stubs, y resultadoLegible es la real (ui/screens/resumen.js)
  const resumen = fs.readFileSync(path.resolve(__dirname, '..', '..', 'ui', 'screens', 'resumen.js'), 'utf8');
  const cabeza = ['const el = () => ({}), vaciar = () => {}, api = async () => ({}), formatearFecha = (x) => String(x);', extraerFuncion(resumen, 'resultadoLegible'), ''].join(String.fromCharCode(10));
  const fuente = cabeza + fs.readFileSync(RUTA, 'utf8').replace(/^import .*$/gm, '');
  const M = await import('data:text/javascript;base64,' + Buffer.from(fuente).toString('base64'));
  const datos = (ejecuciones, pruebas) => ({ protocolos: [{ id: 'p1', name: 'Proto' }], carpetas: [{ id: 'g1', name: 'Carpeta', protocolId: 'p1' }], pruebas, ejecuciones });
  const prueba = (extra) => Object.assign({ id: 't1', name: 'Prueba 1', groupId: 'g1' }, extra);
  const primera = (est) => est[0].carpetas[0].pruebas[0];

  caso('finalizada en el proyecto y sin fila de ejecucion: muestra el resultado del proyecto con su marca (no «Sin ejecutar»)', () => {
    const t = primera(M.armarEstructura(datos([], [prueba({ finalized: true, resultado: 'PASA' })])));
    assert.notStrictEqual(t.resultado, 'Sin ejecutar');
    assert.strictEqual(t.resultado, 'Pasa');
    assert.strictEqual(t.segunProyecto, true);
    assert.strictEqual(t.finalizada, true);
  });
  caso('sin fila de ejecucion y sin finalizar en el proyecto: sigue «Sin ejecutar»', () => {
    const t = primera(M.armarEstructura(datos([], [prueba({ finalized: false, resultado: '' })])));
    assert.strictEqual(t.resultado, 'Sin ejecutar'); assert.strictEqual(!!t.segunProyecto, false);
  });
  caso('con fila de ejecucion con estado: manda la fila (no se pisa con el proyecto)', () => {
    const t = primera(M.armarEstructura(datos([{ test_id: 't1', status: 'FAIL', finalized: true }], [prueba({ finalized: true, resultado: 'PASA' })])));
    assert.strictEqual(t.resultado, 'No pasa'); assert.strictEqual(!!t.segunProyecto, false);
  });
  caso('describirFiltros: sin filtros y con filtros', () => {
    assert(M.describirFiltros, 'no existe describirFiltros');
    assert(/Sin filtros/.test(M.describirFiltros({ texto: '', resultado: '', protocolo: '', soloObs: false })));
    const d = M.describirFiltros({ texto: 'abc', resultado: 'Pasa', protocolo: 'p1', soloObs: true }, 'PIQ · Proto');
    assert(/Resultado: Pasa/.test(d) && /abc/.test(d) && /PIQ · Proto/.test(d) && /observaciones/i.test(d), d);
  });
  console.log(fallos ? `\n${fallos} caso(s) fallaron` : '\nTodo OK'); process.exit(fallos ? 1 : 0);
})();
