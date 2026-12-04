// La Suite de Firmas lleva una copia del motor de documentos (suite-revision-firmas/static/js/validation-suite/).
// Esta prueba exige que el tema de documentos, las piezas base y las plantillas compartidas sean IDENTICOS en las dos copias
// (byte a byte): un cambio de estilo hecho en una sola copia deja el PDF que se sella distinto del que se ve en Validacion.
// Todo archivo que exista en ambas copias debe ser identico, salvo una lista explicita (con el motivo).
// Sin servidor ni navegador.
const fs = require('fs');
const path = require('path');

const RAIZ = path.resolve(__dirname, '..', '..');
const VAL = path.join(RAIZ, 'js', 'validation-suite');
const FIR = path.join(RAIZ, 'suite-revision-firmas', 'static', 'js', 'validation-suite');

// Archivos que EXISTEN en ambas copias y todavia difieren a proposito. Cada uno con su motivo; achicar esta lista es bueno.
const EXCEPCIONES = {
  'templates/aex.js': 'el anexo de evidencias ya esta en el formato DRP (paso 3); la copia de Firmas es anterior y no se usa para generar AEX alli',
  'templates/vsr.js': 'la copia de Firmas conserva el texto anterior de la decision y de los KPI del VSR y otros anchos (deriva previa, a alinear aparte)',
  'ui/visual-editor.js': 'editor de pantalla (no es PDF): la copia de Firmas oculta encabezado y barra de aprobacion; se revisa aparte',
  'ui/book-preview.js': 'vista previa del Libro: Firmas lleva una version minima'
};
// Archivos que DEBEN estar en ambas copias (tema y piezas base).
const OBLIGATORIOS = [
  'core/tema-documentos.js', 'core/template-base.js', 'core/shared-renderers.js', 'core/document-renderer.js', 'core/book-builder.js'
];

let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };

function listar(base) {
  const out = [];
  (function rec(dir) {
    for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
      const p = path.join(dir, e.name);
      if (e.isDirectory()) rec(p);
      else if (/\.(js|css|md)$/.test(e.name)) out.push(path.relative(base, p).split(path.sep).join('/'));
    }
  })(base);
  return out.sort();
}
// compara sin distinguir fin de linea (el repo puede tener CRLF o LF segun la maquina)
const leer = (p) => fs.readFileSync(p, 'utf8').replace(/\r\n/g, '\n');

for (const rel of OBLIGATORIOS) {
  ok(fs.existsSync(path.join(VAL, rel)) && fs.existsSync(path.join(FIR, rel)), `${rel}: existe en las dos copias`);
}
const enVal = new Set(listar(VAL));
const comunes = listar(FIR).filter(r => enVal.has(r));
let iguales = 0;
for (const rel of comunes) {
  const igual = leer(path.join(VAL, rel)) === leer(path.join(FIR, rel));
  if (igual) { iguales++; continue; }
  if (EXCEPCIONES[rel]) { console.log('INFO ' + rel + ' difiere (excepcion: ' + EXCEPCIONES[rel] + ')'); continue; }
  ok(false, `${rel}: difiere entre la copia de Validacion y la de Firmas`);
}
ok(iguales >= 25, `${iguales} archivos compartidos identicos`);
for (const rel of Object.keys(EXCEPCIONES)) {
  ok(comunes.includes(rel), `excepcion vigente: ${rel} existe en las dos copias (si ya no existe o ya es identico, quitarlo de la lista)`);
  if (comunes.includes(rel)) ok(leer(path.join(VAL, rel)) !== leer(path.join(FIR, rel)), `excepcion ${rel}: sigue difiriendo (si ya es identico, quitarlo de EXCEPCIONES)`);
}
// Las paginas de Firmas que cargan el motor deben cargar el tema ANTES de template-base.js
for (const html of ['approval.html', 'dashboard.html', 'review.html']) {
  const t = fs.readFileSync(path.join(RAIZ, 'suite-revision-firmas', 'static', html), 'utf8');
  const a = t.indexOf('core/tema-documentos.js'), b = t.indexOf('core/template-base.js');
  ok(a > 0 && b > a, `${html}: carga tema-documentos.js antes de template-base.js`);
}
const idx = fs.readFileSync(path.join(RAIZ, 'index.html'), 'utf8');
ok(idx.indexOf('core/tema-documentos.js') > 0 && idx.indexOf('core/tema-documentos.js') < idx.indexOf('core/template-base.js'), 'index.html: carga tema-documentos.js antes de template-base.js');

console.log(fallos ? 'copia-firmas-identica: FALLARON ' + fallos : 'copia-firmas-identica: TODO OK');
process.exit(fallos ? 1 : 0);
