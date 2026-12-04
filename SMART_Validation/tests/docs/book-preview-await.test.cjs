// El Libro regenera el AEX con buildAexFromGestor, que es async: la llamada debe llevar await
// (sin await devolvia una Promesa, aexDinamico.type era undefined y el AEX nunca se reemplazaba).
const fs = require('fs'), path = require('path');
const src = fs.readFileSync(path.join(__dirname, '..', '..', 'js', 'validation-suite', 'ui', 'book-preview.js'), 'utf8');
const gestor = require('../_fuentes-gestor.cjs').fuenteGestor();   // logica-modular.js + js/gestor/*.js
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
ok(/async function buildAexFromGestor\s*\(/.test(gestor), 'buildAexFromGestor es async');
const llamadas = src.match(/[^\n]*global\.drpBuildAexFromGestor\(\)[^\n]*/g) || [];
ok(llamadas.length >= 1, 'book-preview llama a drpBuildAexFromGestor');
ok(llamadas.every(l => /await\s+global\.drpBuildAexFromGestor\(\)/.test(l)), 'cada llamada lleva await');
process.exit(fallos ? 1 : 0);
