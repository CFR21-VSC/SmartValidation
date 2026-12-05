// I1 (pantalla): la importacion de proyecto por el servidor muestra el resumen real y avisa el alcance (solo documentos).
// SV_FUENTE_SUITE = otra copia de suite-ui.js (para ver el "antes").
const path = require('path'), vm = require('vm'), assert = require('assert'), fs = require('fs');
const { extraerFuncion } = require('./_extraer-funcion.cjs');
const ARCH = process.env.SV_FUENTE_SUITE || path.resolve(__dirname, '..', '..', 'js', 'validation-suite', 'ui', 'suite-ui.js');
const src = fs.readFileSync(ARCH, 'utf8');
let fallos = 0;
const caso = (n, fn) => { try { fn(); console.log('OK   ' + n); } catch (e) { console.log('FALLA ' + n + ': ' + e.message.split('\n')[0]); fallos++; } };

const motivos = /var _VS_MOTIVOS_OMITIDO = \{[^}]*\};/.exec(src);
const f = extraerFuncion(src, 'vsResumenImportacion');
const ctx = {}; vm.createContext(ctx);
if (f) vm.runInContext((motivos ? motivos[0] : '') + '\n' + f + '\nthis.r = vsResumenImportacion;', ctx);

caso('el resumen cuenta importados, omitidos con motivo (incluido el limite de 500) y aprobados pasados a borrador', () => {
  assert(ctx.r, 'no existe vsResumenImportacion');
  const x = ctx.r({ project_name: 'P', doc_count: 3, skipped: [{ docType: 'URS', code: 'URS-9', reason: 'limite_500_documentos' }, { docType: 'RA', reason: 'type_mismatch' }],
    reset_to_draft: [{ docType: 'FRS', code: 'FRS-1', status_original: 'approved' }] });
  assert(/importados: 3/.test(x.texto) && /omitidos: 2/.test(x.texto), x.texto);
  assert(/URS-9.*500/.test(x.texto) && /no coincide/.test(x.texto), x.texto);
  assert(/FRS-1/.test(x.texto) && /borrador/.test(x.texto), x.texto);
  assert(/no se importaron pruebas, evidencias ni im/i.test(x.texto), x.texto);
  assert.strictEqual(x.hayAvisos, true);
});
caso('el dialogo de importar y el aviso de exportar dicen que solo viajan documentos', () => {
  assert(/Este archivo trae solo documentos del paquete: no incluye pruebas, evidencias ni im/.test(src), 'falta el aviso en el dialogo de importar');
  assert(/Proyecto exportado: .*no incluye pruebas, evidencias ni im/.test(src), 'falta el aviso al exportar');
});
console.log(fallos ? `\n${fallos} caso(s) fallaron` : '\nTodo OK'); process.exit(fallos ? 1 : 0);
