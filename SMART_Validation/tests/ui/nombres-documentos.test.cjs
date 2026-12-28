// Una sola lista de nombres de documento (js/validation-suite/core/nombres-documentos.json) y su copia para el navegador.
// Node puro, sin navegador ni servidor. Uso: node tests/ui/nombres-documentos.test.cjs. Corre en la bateria desde tests/test_nombres_documentos.py.
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const RAIZ = path.resolve(__dirname, '..', '..');
const leer = (r) => fs.readFileSync(path.join(RAIZ, r), 'utf8');
const COPIAS = ['js/validation-suite/core/', 'suite-revision-firmas/static/js/validation-suite/core/'];
const LISTA = JSON.parse(leer(COPIAS[0] + 'nombres-documentos.json')).documentos;

const tests = [];
const t = (n, f) => tests.push([n, f]);

t('la copia para el navegador dice lo mismo que la lista (en Alfa y en Omega)', () => {
  for (const dir of COPIAS) {
    const sb = {}; sb.window = sb; vm.createContext(sb);
    vm.runInContext(leer(dir + 'nombres-documentos.js'), sb);
    assert.deepStrictEqual(JSON.parse(JSON.stringify(sb.SV_NOMBRES_DOCUMENTOS)), LISTA, dir + 'nombres-documentos.js difiere de nombres-documentos.json');
    assert.deepStrictEqual(JSON.parse(leer(dir + 'nombres-documentos.json')).documentos, LISTA, dir);
  }
  for (const [sigla, n] of Object.entries(LISTA)) assert.ok(n.es && n.en && Object.keys(n).length === 2, sigla);
});
t('toda sigla en uso esta en la lista', () => {
  const comillas = (s) => [...s.matchAll(/["']([A-Z]{2,8})["']/g)].map((m) => m[1]);
  const orden = leer('ui/orden-documentos.js');
  const tramo = (s, ini, fin) => { const i = s.indexOf(ini); assert.ok(i >= 0, ini); return s.slice(i, s.indexOf(fin, i)); };
  const usadas = {
    'ui (ciclo)': comillas(tramo(orden, 'export const ETAPAS_DOCUMENTOS', '];')),
    'ui (anexos)': comillas(tramo(orden, 'export const ORDEN_ANEXOS', ']')),
    'ui (redactar)': [...tramo(leer('ui/redactar-logica.js'), 'export const ROTULO_DOC', '};').matchAll(/(\w+): '/g)].map((m) => m[1]),
    'TIPOS_REDACTOR': comillas(tramo(leer('agentes/config.py'), 'TIPOS_REDACTOR =', ')')),
    'matriz del HLRA': JSON.parse(leer('agentes/redactor_hlra_matriz.json')).documentos.map((d) => d.sigla),
    'libro': comillas(tramo(leer(COPIAS[0] + 'book-builder.js'), 'const PHASE_ORDER', 'const AEX_TYPES')).filter((s) => s !== 'LIBRO'),
  };
  for (const [donde, siglas] of Object.entries(usadas)) {
    assert.ok(siglas.length >= 5 || donde === 'ui (anexos)', donde + ': no se leyeron las siglas');
    assert.deepStrictEqual(siglas.filter((s) => !(s in LISTA)), [], donde + ': siglas que no estan en la lista');
  }
});
t('los titulos escritos en index.html son los de la lista', () => {
  const titulos = [...leer('index.html').matchAll(/title="([A-Z]{2,6}) — ([^"]+)"/g)].filter((m) => m[1] in LISTA);
  assert.ok(titulos.length >= 2);
  for (const [, sigla, nombre] of titulos) assert.strictEqual(nombre, LISTA[sigla].es, sigla);
});
t('ningun nombre equivocado vuelve a aparecer fuera de las pruebas', () => {
  const MALOS = /Risk Register Matrix|Risk Reduction Matrix|Risk Reduction Measures|Master Test Report|Master Traceability Report/i;
  const AFUERA = new Set(['tests', 'node_modules', '__pycache__', 'data', 'docs-privados', 'lib', 'docs']);
  const malos = [];
  let vistos = 0;
  (function andar(dir) {
    for (const e of fs.readdirSync(path.join(RAIZ, dir), { withFileTypes: true })) {
      const r = dir ? dir + '/' + e.name : e.name;
      if (e.name.startsWith('.') || AFUERA.has(e.name)) continue;
      if (e.isDirectory()) andar(r);
      else if (/\.(js|py|html|json|md|txt)$/.test(e.name)) { vistos++; if (MALOS.test(leer(r))) malos.push(r); }
    }
  })('');
  assert.ok(vistos > 200, 'archivos revisados: ' + vistos);
  assert.deepStrictEqual(malos, []);
});

let fallos = 0;
for (const [n, f] of tests) { try { f(); console.log('OK   ' + n); } catch (e) { fallos++; console.log('FALLA ' + n + '\n     ' + String(e.message).slice(0, 600)); } }
console.log(fallos ? fallos + ' fallos de ' + tests.length : 'todo ok (' + tests.length + ' pruebas)');
process.exit(fallos ? 1 : 0);
