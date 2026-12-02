// Task 11: el generador de planillas guarda por la API nueva de documentos (VS.Docs). Lectura estatica del codigo; no usa servidor ni IA.
const fs = require('fs'), path = require('path');
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

const wiz = fs.readFileSync(path.join(__dirname, '..', '..', 'js', 'excel-validator', 'spreadsheet-wizard.js'), 'utf8');
ok(!wiz.includes('JSON.stringify({ type: docType, data: docJson })'), 'spreadsheet-wizard ya no manda {type, data}');
ok(/VS\.Docs\.save/.test(wiz), 'spreadsheet-wizard guarda via VS.Docs.save');
console.log(fallos ? 'generadores: FALLARON ' + fallos : 'generadores: TODO OK');
process.exit(fallos ? 1 : 0);
