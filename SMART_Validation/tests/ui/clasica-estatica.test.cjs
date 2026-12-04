// Red de seguridad estatica de la pantalla clasica mientras se parte js/logica-modular.js en js/gestor/*.js
// (etapa 2). Sin navegador ni servidor. Comprueba, sobre logica-modular.js y todos los js/gestor/*.js:
//  1. Sintaxis valida en cada archivo (node --check).
//  2. 'use strict' como primera sentencia de cada archivo de js/gestor/ (los scripts clasicos no lo heredan).
//  3. Sin nombres de primer nivel repetidos entre archivos (un let/const repetido es SyntaxError al cargar y una
//     function repetida se pisa en silencio segun el orden).
//  4. Orden de <script> en index.html: todos los de js/gestor/ entre projects-manager.js y coherencia-bloqueos.js,
//     sin repetidos, y sin archivos de js/gestor/ que index.html no cargue (ni cargados que no existan).
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');
const { archivosGestor } = require('../_fuentes-gestor.cjs');

const SV = path.resolve(__dirname, '..', '..');
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK    ' : 'FALLA ') + m); if (!c) fallos++; };

const archivos = archivosGestor();
const nuevos = archivos.filter((f) => f.startsWith('js/gestor/'));
ok(archivos[0] === 'js/logica-modular.js', 'logica-modular.js es el primero del gestor (' + archivos.length + ' archivos)');

// 1. Sintaxis
for (const f of archivos) {
  let bien = true;
  try { execFileSync(process.execPath, ['--check', path.join(SV, f)], { stdio: 'pipe' }); } catch (e) { bien = false; console.log(String(e.stderr || e).slice(0, 400)); }
  ok(bien, 'node --check ' + f);
}

// 2. 'use strict' primero
function primeraSentencia(texto) {
  let t = texto.replace(/^﻿/, '');
  for (;;) {
    t = t.replace(/^\s+/, '');
    if (t.startsWith('//')) { t = t.replace(/^\/\/[^\n]*/, ''); continue; }
    if (t.startsWith('/*')) { const i = t.indexOf('*/'); t = i < 0 ? '' : t.slice(i + 2); continue; }
    return t;
  }
}
for (const f of archivos) {
  const ini = primeraSentencia(fs.readFileSync(path.join(SV, f), 'utf8'));
  ok(/^(['"])use strict\1\s*;/.test(ini), "'use strict' es la primera sentencia de " + f);
}

// 3. Nombres de primer nivel (a columna 0, como esta formateado el gestor) sin repetir entre archivos
function nombresPrimerNivel(texto) {
  const out = [];
  const lineas = texto.split(/\r?\n/);
  for (const l of lineas) {
    let m = /^(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(/.exec(l);
    if (m) { out.push(['function', m[1]]); continue; }
    m = /^(let|const|var)\s+([A-Za-z_$][\w$]*)\b/.exec(l);
    if (m) { out.push([m[1], m[2]]); continue; }
    m = /^(class)\s+([A-Za-z_$][\w$]*)\b/.exec(l);
    if (m) out.push([m[1], m[2]]);
  }
  return out;
}
// Repetidos que ya existian ANTES de partir el archivo (var/function se pisan sin error). No se agregan nuevos.
const REPETIDOS_CONOCIDOS = new Set(JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'fixtures', 'gestor-repetidos-conocidos.json'), 'utf8')));
const vistos = new Map();
const repetidos = [];
for (const f of archivos) {
  for (const [tipo, nombre] of nombresPrimerNivel(fs.readFileSync(path.join(SV, f), 'utf8'))) {
    if (vistos.has(nombre)) repetidos.push(nombre + ' (' + vistos.get(nombre) + ' y ' + f + ')');
    else vistos.set(nombre, f);
  }
}
const nuevosRepetidos = repetidos.filter((r) => !REPETIDOS_CONOCIDOS.has(r.split(' ')[0]));
ok(nuevosRepetidos.length === 0, 'sin nombres de primer nivel repetidos entre archivos del gestor' + (nuevosRepetidos.length ? ': ' + nuevosRepetidos.join(', ') : ''));
ok(vistos.size > 300, 'se leyeron ' + vistos.size + ' nombres de primer nivel');

// 4. Orden de <script> en index.html
const html = fs.readFileSync(path.join(SV, 'index.html'), 'utf8');
const srcs = [...html.matchAll(/<script\s+src="([^"?]+)(?:\?[^"]*)?"/g)].map((m) => m[1]);
const idx = (s) => srcs.indexOf(s);
ok(idx('js/projects-manager.js') >= 0 && idx('js/logica-modular.js') > idx('js/projects-manager.js'), 'logica-modular.js se carga despues de projects-manager.js');
ok(idx('js/coherencia-bloqueos.js') > idx('js/logica-modular.js'), 'coherencia-bloqueos.js se carga despues de logica-modular.js');
for (const f of nuevos) {
  const i = idx(f);
  ok(i > idx('js/projects-manager.js') && i < idx('js/coherencia-bloqueos.js'), f + ' esta entre projects-manager.js y coherencia-bloqueos.js');
  ok(srcs.filter((s) => s === f).length === 1, f + ' se carga una sola vez');
}
const enIndex = srcs.filter((s) => s.startsWith('js/gestor/'));
ok(enIndex.every((f) => fs.existsSync(path.join(SV, f))), 'todo js/gestor/ cargado por index.html existe');
ok(nuevos.every((f) => enIndex.includes(f)), 'todo archivo de js/gestor/ esta cargado por index.html');

process.exit(fallos ? 1 : 0);
