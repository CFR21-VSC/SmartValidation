// Pantalla clasica de Documentos: el 409 `proyecto_cerrado` se muestra con su motivo (como el de documento firmado) y no se reintenta.
// Node puro, sin navegador: carga _vsMotivoTexto de js/logica-modular.js y la lista PERMANENTES de js/doc-store.js.
const fs = require('fs'), path = require('path'), assert = require('assert'), vm = require('vm');
const js = (f) => fs.readFileSync(path.join(__dirname, '..', '..', 'js', f), 'utf8');
const logica = js('logica-modular.js');
const ini = logica.indexOf('function _vsMotivoTexto');
assert.ok(ini > 0, 'no se encontro _vsMotivoTexto');
const fin = ini + /\r?\n\}\r?\n/.exec(logica.slice(ini)).index + 3;
const sb = {};
vm.createContext(sb);
vm.runInContext(logica.slice(ini, fin) + '\nthis.f = _vsMotivoTexto;', sb);
const datos = sb.f('proyecto_cerrado_datos');
assert.ok(/cerrado/.test(datos) && /no se guard/.test(datos) && /adenda/.test(datos), datos);
const cerrado = sb.f('proyecto_cerrado'), firmado = sb.f('aprobado'), generico = sb.f('algo_raro');
assert.ok(/cerrado/.test(cerrado) && /adenda/.test(cerrado), cerrado);
assert.notStrictEqual(cerrado, generico, 'el proyecto cerrado cae en el mensaje generico');
assert.ok(firmado.length > 0);
const m = /const PERMANENTES = \[([^\]]*)\]/.exec(js('doc-store.js'));
assert.ok(m && /"proyecto_cerrado"/.test(m[1]) && /"aprobado"/.test(m[1]), 'proyecto_cerrado debe ser un motivo permanente (sin reintentos) como aprobado');
console.log('OK   proyecto cerrado: motivo con palabras y sin reintentos');
// El motivo no promete lo que hoy no se puede hacer: ni «reabrir» ni «documento nuevo» (la adenda es externa a este proyecto).
for (const t of [cerrado, datos]) assert.ok(!/reabr|documento nuevo/i.test(t) && /fuera de este proyecto/.test(t), t);
console.log('OK   los motivos de proyecto cerrado no prometen reabrir ni un documento nuevo');
