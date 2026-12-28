// Ayuda de las pruebas de numeracion (urs-generado.test.cjs y hlra-generado.test.cjs): carga el renderer real en un vm, arma el contenido pdfMake
// de un documento y lo recorre EN ORDEN para sacar los encabezados principales («N. TITULO»), las subsecciones («N.M ...») y los subencabezados
// de tabla. Node puro: sin navegador ni servidor.
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const VSDIR = path.join(__dirname, '..', '..', 'js', 'validation-suite');
// Omega (la Suite de Firmas) trae su propia copia del renderer: tambien se prueba el documento contra ella.
const VSDIR_OMEGA = path.join(__dirname, '..', '..', 'suite-revision-firmas', 'static', 'js', 'validation-suite');
const ARCHIVOS = ['core/tema-documentos.js', 'core/template-base.js', 'core/shared-renderers.js', 'core/document-renderer.js', 'templates/_iq-shared.js',
  'templates/urs.js', 'templates/hlra.js', 'templates/frs.js', 'templates/vp.js', 'templates/ra.js', 'core/document-validator.js', 'core/tracer.js'];

function cargar(dir) {
  dir = dir || VSDIR;
  const sb = { console, JSON, Math, Number, String, parseInt, isFinite, Set, Map, WeakSet, Date, Array, Object, RegExp, Intl, setTimeout };
  sb.window = sb;
  sb.document = { createElement: () => ({}) };
  vm.createContext(sb);
  for (const rel of ARCHIVOS) { if (fs.existsSync(path.join(dir, rel))) vm.runInContext(fs.readFileSync(path.join(dir, rel), 'utf8'), sb, { filename: rel }); }
  return sb.ValidationSuite;
}

function texto(t) {
  if (t == null) return '';
  if (typeof t === 'string' || typeof t === 'number') return String(t);
  if (Array.isArray(t)) return t.map(texto).join('');
  return texto(t.text);
}

// [{ k: 'h1'|'h2'|'sub'|'desconocido', texto }] en el orden en que salen en el documento
function eventos(nodos, VS) {
  const TH = VS.tema.tamano.h1, TS = VS.tema.tamano.sub;
  const out = [];
  (function ir(n) {
    if (n == null || typeof n !== 'object') return;
    if (Array.isArray(n)) { n.forEach(ir); return; }
    // el renderer le suma 10 x lo que necesita lo que sigue al headlineLevel, y lo QUITA dentro de un bloque unbreakable: ahi el titulo se
    // reconoce por su estilo (tamano y color del tema)
    let nivel = n.headlineLevel ? n.headlineLevel % 10 : 0;
    if (!nivel && typeof n.text === 'string') {
      if (n.fontSize === TH && /^\d+\.\s/.test(n.text)) nivel = 1;
      else if (n.fontSize === TS && n.bold && /^\d+\.\d+\s/.test(n.text)) nivel = 2;   // el HLRA dibuja 2.1/2.2 con su propio color
    }
    const t = typeof n.text !== 'undefined' ? texto(n.text) : '';
    if (nivel === 1 && t) out.push({ k: 'h1', texto: t });
    else if (nivel === 2 && t) out.push({ k: 'h2', texto: t });
    else if (/Tipo de seccion desconocido/.test(t)) out.push({ k: 'desconocido', texto: t });
    if (n.table && Array.isArray(n.table.body)) {
      n.table.body.forEach((fila) => {
        if (!Array.isArray(fila)) return;
        if (fila.length && fila[0] && fila[0].colSpan > 1 && /^\d+\.\d+\s/.test(texto(fila[0].text))) out.push({ k: 'sub', texto: texto(fila[0].text) });
        else fila.forEach(ir);
      });
    }
    ['stack', 'columns', 'ul', 'ol'].forEach((c) => { if (Array.isArray(n[c])) ir(n[c]); });
  })(nodos);
  return out;
}

// Lo que se verifica sobre un documento ya renderizado. `titulados` = cantidad de secciones del JSON que consumen numero (calculada aparte en Node).
function verificarNumeracion(ev, titulados, etiqueta) {
  const principales = ev.map((e, i) => ({ ...e, i })).filter((e) => e.k === 'h1' && /^\d+\.\s/.test(e.texto));
  const nums = principales.map((e) => parseInt(e.texto, 10));
  assert.deepStrictEqual(nums, nums.map((_, k) => k + 1), etiqueta + ': los encabezados principales no van 1..K seguidos: ' + nums.join(','));
  assert.strictEqual(nums.length, titulados, etiqueta + ': cantidad de encabezados principales vs. secciones con titulo del JSON');
  assert.ok(!ev.some((e) => e.k === 'desconocido'), etiqueta + ': hay una seccion de tipo desconocido');
  const subs = ev.map((e, i) => ({ ...e, i })).filter((e) => (e.k === 'h2' || e.k === 'sub') && /^\d+\.\d+\b/.test(e.texto));
  const porN = {};
  subs.forEach((s) => {
    const [n, m] = s.texto.match(/^(\d+)\.(\d+)/).slice(1).map(Number);
    const ini = principales.find((p) => parseInt(p.texto, 10) === n), sig = principales.find((p) => parseInt(p.texto, 10) === n + 1);
    assert.ok(ini && s.i > ini.i, etiqueta + ': «' + s.texto + '» sale antes de su encabezado ' + n);
    assert.ok(!sig || s.i < sig.i, etiqueta + ': «' + s.texto + '» sale despues del encabezado ' + (n + 1));
    (porN[n] = porN[n] || []).push(m);
  });
  Object.entries(porN).forEach(([n, ms]) => assert.deepStrictEqual(ms, ms.map((_, k) => k + 1), etiqueta + ': subsecciones de ' + n + ': ' + ms.join(',')));
  return { principales: principales.map((e) => e.texto), subs: subs.map((s) => s.texto) };
}

// Misma regla que VS.shared.createSectionNumberer, escrita aparte para contar las secciones que consumen numero.
function titulados(doc) {
  let n = 0;
  (doc.secciones || []).forEach((s) => { if (s && s.tipo !== 'subseccion' && !(s.tipo === 'tabla-firmas-final') && typeof s.numero !== 'number' && !('numero' in s && s.numero === null) && s.titulo) n++; });
  return n;
}

module.exports = { VSDIR, VSDIR_OMEGA, cargar, eventos, verificarNumeracion, titulados };

// Todos los textos visibles del contenido pdfMake, en orden (incluye celdas, listas y columnas).
function textos(nodos) {
  const out = [];
  (function ir(n) {
    if (n == null) return;
    if (typeof n === 'string' || typeof n === 'number') { out.push(String(n)); return; }
    if (Array.isArray(n)) { n.forEach(ir); return; }
    if (Array.isArray(n.text) || (n.text && typeof n.text === 'object')) out.push(texto(n.text)); else ir(n.text);
    ['stack', 'columns', 'ul', 'ol'].forEach((c) => ir(n[c]));
    if (n.table && Array.isArray(n.table.body)) n.table.body.forEach(ir);
  })(nodos);
  return out;
}

// Ninguna seccion vacia: en el JSON, toda lista que trae una seccion tiene elementos (salvo que el contenido venga en la que sigue, sin
// titulo); en el dibujo, ningun encabezado va seguido de otro de igual o mayor nivel (o del final) sin texto en el medio.
function verificarSinVacias(doc, contenido, VS, etiqueta) {
  const secs = doc.secciones || [];
  secs.forEach((s, i) => {
    const sigue = secs[i + 1], continua = sigue && (!sigue.titulo || sigue.numero === null || sigue.tipo === 'subseccion');
    for (const c of ['bloques', 'filas', 'parrafos', 'incluido', 'excluido', 'items', 'columnas']) {
      if (Array.isArray(s[c]) && !(c === 'bloques' && !s[c].length && continua) && !(s.tipo === 'aceptacion-riesgo-residual')) {
        assert.ok(s[c].length, etiqueta + ': «' + (s.titulo || s.tipo) + '» tiene ' + c + ' vacio');
      }
    }
  });
  const todo = textos(contenido).filter((x) => x.trim());
  const enc = eventos(contenido, VS).filter((e) => e.k === 'h1' || e.k === 'h2');
  let desde = 0;
  const pos = enc.map((e) => { const i = todo.indexOf(e.texto, desde); assert.ok(i >= 0, etiqueta + ': no se encontro «' + e.texto + '»'); desde = i + 1; return i; });
  enc.forEach((e, k) => {
    const sig = enc[k + 1];
    if (sig && e.k === 'h1' && sig.k === 'h2') return;
    assert.ok((sig ? pos[k + 1] : todo.length) - pos[k] > 1, etiqueta + ': «' + e.texto + '» no tiene contenido');
  });
}
module.exports.textos = textos;
module.exports.verificarSinVacias = verificarSinVacias;

// Numero que el mapa lateral del editor debe mostrar en cada seccion (o null), escrito aparte de la regla del renderer.
function numerosEsperados(doc) {
  let n = 0;
  return (doc.secciones || []).map((s) => {
    if (s.tipo === 'tabla-firmas-final' && doc.type !== 'AEX') return null;
    if (typeof s.numero === 'number') { n = s.numero; return n; }
    if (s.tipo === 'subseccion' || ('numero' in s && s.numero === null) || !s.titulo) return null;
    return ++n;
  });
}
module.exports.numerosEsperados = numerosEsperados;
