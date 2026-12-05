// Prueba Node pura: un resultado que nadie eligio no aparece como PASA (pagina del celular y resultado general).
const fs = require('fs');
const path = require('path');
const assert = require('assert');
const { extraerFuncion } = require('./_extraer-funcion.cjs');
const raiz = path.join(__dirname, '..', '..');
const leer = (r) => fs.readFileSync(path.join(raiz, r), 'utf8');

// 1) Pagina del celular
const cel = leer('captura/index.html');
const sel = /<select id="mvRes"[^>]*>([\s\S]*?)<\/select>/.exec(cel);
assert(sel, 'falta el selector mvRes');
assert(/<option value="">Elegir resultado…<\/option>/.test(sel[1]), 'mvRes debe traer la opcion vacia');
assert(sel[1].trim().startsWith('<option value="">'), 'la opcion vacia debe ser la primera');
assert(!/selected/.test(sel[1]), 'mvRes no debe traer nada preseleccionado');
const env = extraerFuncion(cel, 'submitPhotos');
assert(env, 'falta submitPhotos');
const iVal = env.indexOf("getElementById('mvRes').value");
const iBloq = env.indexOf('if (!result)');
const iGuardar = env.indexOf('_colaPonerItem');
assert(iVal > 0 && iBloq > iVal && iGuardar > iBloq, 'el envio debe bloquearse sin resultado antes de guardar');
assert(/return;/.test(env.slice(iBloq, iGuardar)), 'el bloqueo debe cortar el envio');
assert(/mvResAviso/.test(cel) && /Elegí un resultado/.test(cel), 'debe haber aviso en pantalla');
assert(/getElementById\('mvRes'\)[\s\S]{0,60}\.value = ''/.test(env) || /selResReset\.value = ''/.test(env), 'tras enviar, el selector vuelve a sin seleccion');

// 2) Resultado general en el gestor
const html = leer('index.html');
const sg = /<select id="testResultado">([\s\S]*?)<\/select>/.exec(html);
assert(sg && sg[1].trim().startsWith('<option value="">Elegir resultado…</option>'), 'testResultado necesita la opcion vacia primera');
const fuente = leer('js/gestor/dialogos.js');
const codigo = extraerFuncion(fuente, 'resultadoGeneralPropuesto');
assert(codigo, 'falta resultadoGeneralPropuesto');
const prop = new Function(codigo + '; return resultadoGeneralPropuesto;')();
const ev = (r, vacio) => ({ resultado: r, isEmpty: !!vacio });
const casos = [
  ['sin evidencias', [], ''],
  ['solo pasos vacios', [ev('', true)], ''],
  ['todas PASA', [ev('PASA'), ev('PASA')], 'PASA'],
  ['una sin resultado', [ev('PASA'), ev('')], ''],
  ['una sin resultado y vacio ignorado', [ev('PASA'), ev('', true)], 'PASA'],
  ['una NO PASA', [ev('PASA'), ev('NO PASA'), ev('')], 'NO PASA'],
  ['una OBS', [ev('PASA'), ev('PASA CON OBSERVACIONES')], 'PASA CON OBSERVACIONES'],
  ['todas NO APLICA', [ev('NO APLICA'), ev('NO APLICA')], 'NO APLICA'],
  ['NO APLICA con PASA', [ev('NO APLICA'), ev('PASA')], ''],
  ['NO PASA gana a OBS', [ev('PASA CON OBSERVACIONES'), ev('NO PASA')], 'NO PASA']
];
for (const [n, e, esp] of casos) assert.strictEqual(prop(e), esp, n);
const uso = leer('js/logica-modular.js');
const fin = extraerFuncion(uso, 'finalizeTest');
assert(/if \(!resultado\)/.test(fin), 'finalizeTest debe exigir elegir el resultado');
console.log('OK resultado-sin-eleccion (' + casos.length + ' casos)');
