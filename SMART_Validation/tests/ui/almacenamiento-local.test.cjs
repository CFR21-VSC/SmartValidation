// El guardado local libera copias de resguardo viejas cuando el navegador se queda sin lugar, en orden, y reintenta.
const fs = require('fs'), path = require('path');
// Una sola implementacion: VS.Storage (js/storage-server.js), que usan la copia de trabajo, la revision y la base.
const fuente = fs.readFileSync(path.resolve(__dirname, '..', '..', 'js', 'storage-server.js'), 'utf8').replace(/\r\n/g, '\n');
const m = /function _guardarLiberando\(clave, valor, activo\) \{[\s\S]*?\n  \}\n/.exec(fuente);
if (!m) { console.log('FALLA no se encontro _guardarLiberando'); process.exit(1); }
const envoltorio = require('../_fuentes-gestor.cjs').fuenteGestor();
if (!/S\.guardarLiberando\(clave, valor, activo\)/.test(envoltorio)) { console.log('FALLA guardarLocalLiberando no usa la implementacion unica'); process.exit(1); }
let fallos = 0;
const ok = (c, t) => { console.log((c ? 'OK    ' : 'FALLA ') + t); if (!c) fallos++; };

function almacen(limite, inicial) {
  const d = new Map(Object.entries(inicial));
  const peso = () => [...d].reduce((n, [k, v]) => n + k.length + v.length, 0);
  return {
    get length() { return d.size; },
    key: (i) => [...d.keys()][i] ?? null,
    getItem: (k) => (d.has(k) ? d.get(k) : null),
    removeItem: (k) => { d.delete(k); },
    setItem: (k, v) => {
      const antes = d.has(k) ? k.length + d.get(k).length : 0;
      if (peso() - antes + k.length + v.length > limite) { const e = new Error('lleno'); e.name = 'QuotaExceededError'; throw e; }
      d.set(k, v);
    },
    claves: () => [...d.keys()]
  };
}
function correr(ls, clave, valor, activo) {
  const localStorage = ls; const console = { info() {} };
  return eval('(' + m[0] + ')')(clave, valor, activo);
}
const X = (n) => 'x'.repeat(n);

let ls = almacen(1000, { a: X(100) });
ok(correr(ls, 'vscTestsData_v3', X(300), 'p1') === true && ls.claves().length === 2, 'con lugar guarda sin borrar nada');

ls = almacen(1000, { vscBackup_1: X(300), vscBackup_2: X(300), _baseSnap_p1: X(100), _baseSnap_p2: X(100) });
ok(correr(ls, 'vscTestsData_v3', X(500), 'p1') === true, 'sin lugar: libera y guarda');
ok(!ls.claves().some((k) => k.startsWith('vscBackup_')), 'se liberan primero las copias automaticas');
ok(ls.claves().includes('_baseSnap_p1') && ls.claves().includes('_baseSnap_p2'), 'no toca las bases de sincronizacion si ya alcanzo');

ls = almacen(1000, { _copiaHuerfana_1: X(200), _localBackup_p1: X(100), _localBackup_p2: X(150), _baseSnap_p1: X(100), _baseSnap_p2: X(150), otra: X(20) });
ok(correr(ls, 'vscTestsData_v3', X(300), 'p1') === true, 'libera por etapas hasta que entra');
ok(ls.claves().includes('_baseSnap_p1'), 'nunca borra la base de sincronizacion del proyecto activo');
ok(ls.claves().includes('_localBackup_p1'), 'nunca borra el resguardo del proyecto activo');
ok(ls.claves().includes('_copiaHuerfana_1'), 'nunca borra las copias de datos sin proyecto');
ok(ls.claves().includes('otra'), 'no borra claves ajenas a los resguardos');

// Orden y "solo hasta que entra": 1) copias automaticas, 2) bases de otros, 3) resguardos de otros
ls = almacen(1000, { vscBackup_1: X(200), _baseSnap_p2: X(200), _localBackup_p2: X(200), _baseSnap_p1: X(100) });
ok(correr(ls, 'k', X(380), 'p1') === true && !ls.claves().includes('vscBackup_1') && ls.claves().includes('_baseSnap_p2') && ls.claves().includes('_localBackup_p2'), 'primero las copias automaticas: si alcanza no toca nada mas');
ls = almacen(1000, { vscBackup_1: X(100), _baseSnap_p2: X(200), _localBackup_p2: X(300), _baseSnap_p1: X(100) });
ok(correr(ls, 'k', X(450), 'p1') === true && !ls.claves().includes('_baseSnap_p2') && ls.claves().includes('_localBackup_p2'), 'despues las bases de otros proyectos, antes que sus resguardos');
ls = almacen(1000, { _baseSnap_p2: X(100), _localBackup_p2: X(300), _baseSnap_p1: X(100), _localBackup_p1: X(300) });
ok(correr(ls, 'k', X(450), 'p1') === true && !ls.claves().includes('_localBackup_p2') && ls.claves().includes('_localBackup_p1'), 'por ultimo los resguardos de otros proyectos');
ls = almacen(1000, { _localBackup_p1: X(500), _copiaHuerfana_1: X(400) });
ok(correr(ls, 'k', X(300), 'p1') === false && ls.claves().length === 2, 'si solo queda lo intocable devuelve false y no borra nada');

ls = almacen(1000, { otra: X(900) });
ok(correr(ls, 'vscTestsData_v3', X(700), 'p1') === false && ls.getItem('otra') === X(900), 'si no hay nada que liberar devuelve false sin romper');

ls = almacen(1000, {}); ls.setItem = () => { throw new TypeError('otro error'); };
let lanzo = false; try { correr(ls, 'k', 'v', 'p1'); } catch (_) { lanzo = true; }
ok(lanzo, 'un error que no es de espacio no se oculta');

console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
process.exit(fallos ? 1 : 0);
