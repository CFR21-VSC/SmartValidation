'use strict';
// Prueba del sistema de diseño (Node puro, sin navegador).
const fs = require('fs');
const path = require('path');

const UI = path.join(__dirname, '..', '..', 'ui');
const leer = (f) => fs.readFileSync(path.join(UI, f), 'utf8');
let fallas = 0;
function afirmar(nombre, cond, detalle) {
  if (cond) console.log('OK   ' + nombre);
  else { fallas++; console.log('FALLA ' + nombre + (detalle ? ' -> ' + detalle : '')); }
}
function existe(f) { return fs.existsSync(path.join(UI, f)); }

const RE_HEX = /#[0-9a-fA-F]{3,8}\b/g;
const RE_RGB = /\brgba?\s*\(/i;

// (a) components.css y muestra.html sin colores literales
for (const f of ['components.css', 'muestra.html']) {
  if (!existe(f)) { afirmar('(a) ' + f + ' existe', false); continue; }
  const t = leer(f);
  const hex = t.match(RE_HEX) || [];
  afirmar('(a) ' + f + ' sin hex ni rgb()', hex.length === 0 && !RE_RGB.test(t), hex.join(' '));
}

// (b) tokens.css: como mucho 20 colores distintos
let tokens = '';
if (existe('tokens.css')) {
  tokens = leer('tokens.css');
  const distintos = new Set((tokens.match(RE_HEX) || []).map((c) => c.toLowerCase()));
  afirmar('(b) tokens.css define <= 20 colores distintos', distintos.size <= 20, String(distintos.size));
} else afirmar('(b) tokens.css existe', false);

// (c) las 18 variables de color con sus valores
const COLORES = {
  marino: '#0b2341', 'marino-2': '#17365e', dorado: '#c8921a', fondo: '#f4f5f7',
  superficie: '#ffffff', linea: '#d9dee6', texto: '#0b2341', 'texto-suave': '#54637a',
  bien: '#17623c', 'bien-fondo': '#e3f3ea', atencion: '#7a4f00', 'atencion-fondo': '#fbefd2',
  error: '#a3321f', 'error-fondo': '#fbe6e1', neutro: '#3d4c63', 'neutro-fondo': '#e9edf2',
  'sobre-marino': '#dbe4f0', 'sobre-marino-suave': '#9db0c8',
};
// Token propio de la pantalla de la ficha del sistema (barra de area): se admite como unica variable extra.
const EXTRA = { 'ficha-barra': '#1e3a5f' };
const valorDe = (n) => {
  const m = tokens.match(new RegExp('--sv-' + n + '\\s*:\\s*(#[0-9a-fA-F]{6})\\s*;'));
  return m ? m[1].toLowerCase() : null;
};
for (const [n, v] of Object.entries(COLORES)) {
  afirmar('(c) --sv-' + n + ' = ' + v, valorDe(n) === v, String(valorDe(n)));
}
for (const [n, v] of Object.entries(EXTRA)) {
  afirmar('(c) --sv-' + n + ' = ' + v + ' (token propio de la ficha)', valorDe(n) === v, String(valorDe(n)));
}
const definidas = (tokens.match(/--sv-[a-z0-9-]+\s*:\s*#[0-9a-fA-F]{6}\s*;/g) || []).map((d) => d.split(':')[0].trim());
const esperadas = Object.keys(COLORES).concat(Object.keys(EXTRA)).map((n) => '--sv-' + n).sort();
afirmar('(c) tokens.css define exactamente las 18 variables de color mas el token de la ficha',
  new Set(definidas).size === definidas.length && JSON.stringify([...definidas].sort()) === JSON.stringify(esperadas), String(definidas.length));

// (d) contraste WCAG >= 4.5
function lum(hex) {
  const h = hex.replace('#', '');
  const c = [0, 2, 4].map((i) => parseInt(h.substr(i, 2), 16) / 255)
    .map((v) => (v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4)));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
function contraste(a, b) {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}
const PARES = [
  ['texto', 'superficie'], ['texto-suave', 'superficie'], ['texto-suave', 'fondo'],
  ['superficie', 'marino'], ['sobre-marino', 'marino'], ['sobre-marino-suave', 'marino'],
  ['bien', 'bien-fondo'], ['atencion', 'atencion-fondo'], ['error', 'error-fondo'], ['neutro', 'neutro-fondo'],
];
for (const [a, b] of PARES) {
  const r = contraste(COLORES[a], COLORES[b]);
  afirmar('(d) contraste ' + a + ' / ' + b + ' >= 4.5', r >= 4.5, r.toFixed(2));
}

// (e) como mucho 8 font-size distintos entre los dos CSS
const tamanios = new Set();
for (const f of ['tokens.css', 'components.css']) {
  if (!existe(f)) continue;
  for (const m of leer(f).matchAll(/(?<![-\w])font-size\s*:\s*([^;}]+)/g)) tamanios.add(m[1].trim());
}
afirmar('(e) <= 8 font-size distintos', existe('components.css') && tamanios.size > 0 && tamanios.size <= 8,
  [...tamanios].join(' | '));

// (f) tipografías y licencia
for (const f of ['IBMPlexSans-Regular', 'IBMPlexSans-Medium', 'IBMPlexSans-SemiBold',
  'IBMPlexMono-Regular', 'IBMPlexMono-Medium']) {
  afirmar('(f) fonts/' + f + '.woff2', existe('fonts/' + f + '.woff2'));
}
afirmar('(f) fonts/OFL.txt', existe('fonts/OFL.txt'));

console.log(fallas === 0 ? '\nOK: todas las afirmaciones pasan' : '\n' + fallas + ' afirmaciones fallan');
process.exit(fallas === 0 ? 0 : 1);
