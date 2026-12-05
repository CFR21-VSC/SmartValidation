// Titulos de subseccion («6.1 ...»): vsFormatTitleCasing pasa a formato oracion pero NO puede bajar a minuscula las siglas
// y abreviaturas, tampoco las que llevan barra, punto, signo mas, digitos o parentesis ((FDA), PIC/S, ALCOA+, IQ/OQ/PQ, Disp., N.º).
// Ademas recorre los titulos reales de los generadores: toda diferencia contra el comportamiento anterior debe ser una sigla restaurada.
// Node puro (vm). Uso: node tests/docs/titulo-siglas.test.cjs
const fs = require('fs'), path = require('path'), vm = require('vm');
const VSDIR = path.join(__dirname, '..', '..', 'js', 'validation-suite');
const SKILLS = path.join(__dirname, '..', '..', 'claude-desktop-skills');
let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };

const sb = { console, JSON, Math, Number, String, parseInt, isFinite, Set, Map, Date, Array, Object, RegExp, Intl, setTimeout };
sb.window = sb; sb.document = { createElement: () => ({}) };
vm.createContext(sb);
for (const rel of ['core/tema-documentos.js', 'core/template-base.js']) vm.runInContext(fs.readFileSync(path.join(VSDIR, rel), 'utf8'), sb, { filename: rel });
const fmt = sb.ValidationSuite.templateBase.vsFormatTitleCasing;

// Comportamiento anterior (referencia para detectar cambios no previstos)
const STOP = new Set(['DE', 'EL', 'LA', 'EN', 'CON', 'POR', 'SIN', 'AL', 'DEL', 'LOS', 'LAS', 'UN', 'UNA', 'Y', 'O', 'A', 'ES', 'SE', 'LE', 'LO', 'SU', 'MI', 'TU', 'SI', 'NO', 'PARA', 'ENTRE', 'SOBRE']);
function viejo(s) {
  let first = true;
  return s.split(/(\s+)/).map(t => {
    if (/^\s+$/.test(t)) return t;
    if (STOP.has(t.toUpperCase())) { const l = t.toLowerCase(); if (first) { first = false; return l[0].toUpperCase() + l.slice(1); } return l; }
    if (/^[A-ZÁÉÍÓÚÑ]{2,6}$/.test(t)) { first = false; return t; }
    if (/^[A-Z][A-Z0-9\-]*\d/.test(t)) { first = false; return t; }
    const l = t.toLowerCase(); if (first) { first = false; return l[0].toUpperCase() + l.slice(1); } return l;
  }).join('');
}

const CASOS = [
  ['6.1 Normas (FDA) aplicables', '6.1 Normas (FDA) aplicables'],
  ['6.2 Inspecciones PIC/S y EU GMP', '6.2 Inspecciones PIC/S y EU GMP'],
  ['6.3 Disp. 4159/2023 ANMAT', '6.3 Disp. 4159/2023 ANMAT'],
  ['6.3 DISP. 4159/2023 ANMAT', '6.3 Disp. 4159/2023 ANMAT'],
  ['6.3 Normas segun Disp. 4159/2023', '6.3 Normas segun Disp. 4159/2023'],
  ['6.3 ANÁLISIS NORMATIVO DISP. 4159/2023', '6.3 Análisis normativo Disp. 4159/2023'],
  ['6.4 21 CFR Part 11 y Anexo 11', '6.4 21 CFR Part 11 y anexo 11'],
  ['6.4 21 CFR PART 11', '6.4 21 CFR Part 11'],
  ['6.5 ICH Q9(R1) y GAMP 5', '6.5 ICH Q9(R1) y GAMP 5'],
  ['6.6 Principios ALCOA+ de integridad', '6.6 Principios ALCOA+ de integridad'],
  ['6.7 Calificaciones IQ/OQ/PQ', '6.7 Calificaciones IQ/OQ/PQ'],
  ['6.8 Casos N.º 3 y Nº 4', '6.8 Casos N.º 3 y Nº 4'],
  ['6.9 ANÁLISIS DE LA VALIDACIÓN (COMPLETA)', '6.9 Análisis de la validación (completa)'],
  ['6.10 DATOS/VALIDACIÓN GENERAL', '6.10 Datos/validación general'],
  ['8.1 Installation Qualification (IQ)', '8.1 Installation qualification (IQ)'],
  ['3.2.1 Matriz URS-001 y SOP-ADM §7.1', '3.2.1 Matriz URS-001 y SOP-ADM §7.1']
];
for (const [entrada, esperado] of CASOS) { const r = fmt(entrada); ok(r === esperado, `«${entrada}» -> «${r}»` + (r === esperado ? '' : ` (esperado «${esperado}»)`)); }
ok(fmt('1. introduccion') === '1. INTRODUCCION' && fmt('PREFACIO') === 'PREFACIO', 'nivel 1 y titulos sin numeracion: sin cambios');

// Titulos reales de los generadores
const titulos = new Set();
for (const f of fs.readdirSync(SKILLS).filter(n => n.endsWith('.md'))) {
  const txt = fs.readFileSync(path.join(SKILLS, f), 'utf8');
  for (const m of txt.matchAll(/"titulo"\s*:\s*"(\d+(?:\.\d+)+\s[^"\n]{1,160})"/g)) titulos.add(m[1]);
  for (const m of txt.matchAll(/^#{3,5}\s+(\d+(?:\.\d+)+\s.{1,160})$/gm)) titulos.add(m[1].replace(/\s*\(.*tipo:.*$/, ''));
}
ok(titulos.size >= 12, `se leyeron ${titulos.size} titulos reales de los generadores`);
let distintos = 0, mal = [];
for (const t of titulos) {
  const a = viejo(t.replace(/^(\d+(?:\.\d+)+)\s+/, '')), n = fmt(t).replace(/^(\d+(?:\.\d+)+)\s+/, '');
  if (a === n) continue;
  distintos++;
  const ta = a.split(/(\s+)/), tn = n.split(/(\s+)/), orig = t.replace(/^(\d+(?:\.\d+)+)\s+/, '').split(/(\s+)/);
  for (let i = 0; i < tn.length; i++) {
    if (ta[i] === tn[i]) continue;
    // la diferencia debe ser una sigla/abreviatura restaurada: el token nuevo es el original (o su forma canonica de abreviatura)
    if (!(tn[i] === orig[i] || /^(Disp\.|Part|N\.º)$/.test(tn[i]))) mal.push(`${t} -> ${n}`);
  }
}
ok(mal.length === 0, `${distintos} titulos reales cambian respecto al comportamiento anterior; todos restauran siglas` + (mal.length ? ': ' + mal.slice(0, 5).join(' | ') : ''));
console.log('INFO titulos que cambian:\n  ' + [...titulos].filter(t => viejo(t.replace(/^(\d+(?:\.\d+)+)\s+/, '')) !== fmt(t).replace(/^(\d+(?:\.\d+)+)\s+/, '')).map(t => t + '  =>  ' + fmt(t)).join('\n  '));
console.log(fallos ? 'titulo-siglas: FALLARON ' + fallos : 'titulo-siglas: TODO OK');
process.exit(fallos ? 1 : 0);
