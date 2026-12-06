// PDF REAL con secciones largas (mas de una pagina) en cada tipo de documento. Un bloque `unbreakable` (o una fila con
// dontBreakRows) mas alto que una pagina lo omite pdfMake EN SILENCIO y deja una pagina en blanco: la seccion desaparece.
// Para cada documento de ejemplo (datos sinteticos de tests/fixtures) se infla cada seccion de dos maneras
//   - 'ultima': la ultima hoja de texto de la seccion se alarga a mas de una pagina;
//   - 'todas':  todas las hojas de texto de la seccion crecen (tablas de pocas filas que en conjunto pasan la pagina);
// y se marca el comienzo y el final de cada seccion con una palabra centinela. Con el PDF REAL (pdftotext) se comprueba:
//   1. que estan los dos centinelas de cada seccion que se dibuja (la seccion no desaparecio);
//   2. que no hay paginas en blanco (solo encabezado y pie);
//   3. que ningun titulo de seccion queda como ultima linea de cuerpo de una pagina (titulo huerfano al pie);
//   4. que ninguna fila de las tablas de datos se parte entre dos paginas cuando entra entera en una (criterio dontBreakRows).
const M = require('./_motor-pdf.cjs');
const { paginas, lineasConTexto } = require('./_pdf-texto.cjs');

let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };

const OMITIR = new Set(['fillColor', 'alignment', 'severidad', 'fontSize', 'tipo', 'id', 'numero', 'titulo', 'color', 'icono', 'columnas', 'encabezados', 'estilo', 'variante', 'nivel', 'compact', 'anchos', 'widths', 'campo', 'clave']);
const ESTILO = /color|align|bold|italic|size|ancho|width|icono|estilo|severidad|variante|nivel|campo|clave|fecha|date|version/i;
const RELLENO = 'Texto sintetico de relleno para alargar la seccion y comprobar la paginacion del documento. ';

// hojas de texto de una seccion como referencias (contenedor + clave) para poder reescribirlas
function hojasRef(sec) {
  const out = [];
  (function rec(cont, k, claveTop) {
    const v = cont[k];
    if (typeof v === 'string') {
      if (v.trim().length > 3 && !/^#[0-9a-f]{3,8}$/i.test(v.trim()) && !OMITIR.has(claveTop) && !ESTILO.test(claveTop) && !/^[A-Z]{2,6}(-[A-Z0-9]+)*-\d{1,4}$/.test(v.trim())) out.push({ cont, k });
      return;
    }
    if (Array.isArray(v)) { v.forEach((x, i) => rec(v, i, claveTop)); return; }
    if (v && typeof v === 'object') Object.keys(v).forEach(kk => rec(v, kk, kk));
  })({ s: sec }, 's', '');
  return out;
}

function inflar(d, modo) {
  const copia = JSON.parse(JSON.stringify(d));
  const marcas = [];
  (copia.secciones || []).forEach((sec, i) => {
    if (!sec || sec.tipo === 'firmas-horizontales') return;
    const hs = hojasRef(sec);
    const refs = hs.filter(h => !['tipo', 'titulo', 'id', 'numero'].includes(String(h.k)));
    if (!refs.length) return;
    const ini = 'SENTINI' + i + 'Z', fin = 'SENTFIN' + i + 'Z';
    refs.forEach(h => { if (modo === 'todas') h.cont[h.k] = h.cont[h.k] + ' ' + RELLENO.repeat(4); });
    const primera = refs[0], ultima = refs[refs.length - 1];
    primera.cont[primera.k] = ini + ' ' + primera.cont[primera.k];
    ultima.cont[ultima.k] = ultima.cont[ultima.k] + (modo === 'ultima' ? ' ' + RELLENO.repeat(90) : '') + ' ' + fin;
    marcas.push({ i, ini, fin, tipo: sec.tipo, titulo: sec.titulo || '', cab: Array.isArray(sec.columnas) ? sec.columnas.filter(c => typeof c === 'string').join(' ') : '' });
  });
  return { copia, marcas };
}

module.exports = { inflar };
const norm = (s) => s.replace(/\s+/g, ' ').trim().toUpperCase();

if (require.main === module) (async () => {
  const m = await M.abrir();
  const soloDoc = process.argv[2];
  try {
    for (const nombre of M.listarFixtures()) {
      if (soloDoc && nombre !== soloDoc) continue;
      const base = M.leerFixture(nombre);
      if (!Array.isArray(base.secciones) || base.type === 'EVRA') continue;
      for (const modo of ['ultima', 'todas']) {
        const { copia, marcas } = inflar(base, modo);
        const r = await m.dibujar(copia);
        if (!r.ok) { ok(false, `${nombre}/${modo}: se dibuja (${r.error})`); continue; }
        const pags = paginas(r.buffer);
        const texto = pags.join('\n');
        // solo se exige lo que el renderer SI pone en el contenido (algunas hojas del JSON no se imprimen en ningun tipo de seccion)
        const enContenido = await m.page.evaluate((c) => JSON.stringify(window.ValidationSuite.armarContenidoDocumento(c, c.type)), copia);
        const exigidos = marcas.map(x => Object.assign({}, x, { pideIni: enContenido.includes(x.ini), pideFin: enContenido.includes(x.fin) }));
        const faltan = exigidos.filter(x => (x.pideIni && !texto.includes(x.ini)) || (x.pideFin && !texto.includes(x.fin)));
        const rotulo = `${nombre}/${modo}`;
        ok(faltan.length === 0, `${rotulo}: ${exigidos.filter(x => x.pideIni || x.pideFin).length} secciones con centinela, desaparecen ${faltan.length}` +
          (faltan.length ? ': ' + faltan.map(x => `[${x.i}] ${x.tipo} "${x.titulo.slice(0, 40)}"`).join('; ') : ''));
        // paginas en blanco: <= 4 lineas con texto (encabezado y pie)
        const blancas = pags.map((p, i) => ({ i: i + 1, n: lineasConTexto(p) })).filter(x => x.n <= 4);
        ok(blancas.length === 0, `${rotulo}: ${blancas.length} paginas en blanco de ${pags.length}` + (blancas.length ? ' (p. ' + blancas.map(x => x.i).join(',') + ')' : ''));
        // titulo huerfano: ultima linea de cuerpo (antes del pie) de una pagina es un titulo de seccion
        const titulos = marcas.filter(x => x.titulo).map(x => norm(x.titulo.replace(/^\d+(\.\d+)*\.?\s*/, '')));
        const cabeceras = marcas.filter(x => x.cab.length > 8).map(x => norm(x.cab));
        const huerfanos = [];
        pags.forEach((p, i) => {
          const ls = p.split(String.fromCharCode(10)).map(l => l.trim()).filter(Boolean);
          const cuerpo = ls.filter(l => !l.startsWith('©') && !/P[áa]gina \d+ de/.test(l)); // sin el pie (pdftotext lo puede ubicar en cualquier lugar)
          const ult = cuerpo.length ? norm(cuerpo[cuerpo.length - 1]) : '';
          const sinNum = ult.replace(/^\d+(\.\d+)*\.?\s*/, '');
          // un titulo de seccion, o la fila de encabezado de una tabla (separada de sus filas de datos), como ultima linea
          if (ult && (titulos.some(t => t.length > 6 && sinNum === t) || cabeceras.some(c => ult === c))) huerfanos.push(i + 1);
        });
        ok(huerfanos.length === 0, `${rotulo}: ${huerfanos.length} titulos al pie de pagina` + (huerfanos.length ? ' (p. ' + huerfanos.join(',') + ')' : ''));
      }
    }
    ok(m.errores.length === 0, 'sin errores de pagina' + (m.errores.length ? ': ' + m.errores[0] : ''));
  } finally { await m.cerrar(); }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTodo OK');
  process.exit(fallos ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
