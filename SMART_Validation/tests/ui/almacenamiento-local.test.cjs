// El guardado local libera copias de resguardo viejas cuando el navegador se queda sin lugar, en orden, y reintenta.
const fs = require('fs'), path = require('path');
const fuente = require('../_fuentes-gestor.cjs').fuenteGestor();   // logica-modular.js + js/gestor/*.js
const m = /function guardarLocalLiberando\(clave, valor\) \{[\s\S]*?\n\}/.exec(fuente);
if (!m) { console.log('FALLA no se encontro guardarLocalLiberando'); process.exit(1); }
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
  const window = { ValidationSuite: { projects: { getActiveId: () => activo } } };
  const localStorage = ls; const console = { info() {} };
  return eval('(' + m[0] + ')')(clave, valor);
}
const X = (n) => 'x'.repeat(n);

let ls = almacen(1000, { a: X(100) });
ok(correr(ls, 'vscTestsData_v3', X(300), 'p1') === true && ls.claves().length === 2, 'con lugar guarda sin borrar nada');

ls = almacen(1000, { vscBackup_1: X(300), vscBackup_2: X(300), _baseSnap_p1: X(100), _baseSnap_p2: X(100) });
ok(correr(ls, 'vscTestsData_v3', X(500), 'p1') === true, 'sin lugar: libera y guarda');
ok(!ls.claves().some((k) => k.startsWith('vscBackup_')), 'se liberan primero las copias automaticas');
ok(ls.claves().includes('_baseSnap_p1') && ls.claves().includes('_baseSnap_p2'), 'no toca las bases de sincronizacion si ya alcanzo');

ls = almacen(1000, { _copiaHuerfana_1: X(300), _localBackup_p2: X(200), _baseSnap_p1: X(150), _baseSnap_p2: X(150), otra: X(50) });
ok(correr(ls, 'vscTestsData_v3', X(700), 'p1') === true, 'libera por etapas hasta que entra');
ok(ls.claves().includes('_baseSnap_p1'), 'nunca borra la base de sincronizacion del proyecto activo');
ok(ls.claves().includes('otra'), 'no borra claves ajenas a los resguardos');

ls = almacen(1000, { otra: X(900) });
ok(correr(ls, 'vscTestsData_v3', X(700), 'p1') === false && ls.getItem('otra') === X(900), 'si no hay nada que liberar devuelve false sin romper');

ls = almacen(1000, {}); ls.setItem = () => { throw new TypeError('otro error'); };
let lanzo = false; try { correr(ls, 'k', 'v', 'p1'); } catch (_) { lanzo = true; }
ok(lanzo, 'un error que no es de espacio no se oculta');

console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
process.exit(fallos ? 1 : 0);
