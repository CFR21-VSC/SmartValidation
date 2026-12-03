// Linea base del PDF de los documentos: para cada documento de ejemplo (tests/fixtures), dibujado por la misma via que usa la
// aplicacion (ValidationSuite.renderDocument, sin servidor), comprueba:
//   1. que se dibuja sin error;
//   2. la cantidad de paginas contra pdf-paginas-base.json (tolerancia +-1; si cambia a proposito, se actualiza el JSON);
//   3. que ninguna tabla llega a pdfMake con el layout perdido (objeto vacio: lo que deja un clon por JSON);
//   4. que ninguna tabla con anchos numericos supera el ancho util de la pagina (suma de anchos + rellenos + lineas);
//   5. que las tablas de ancho completo terminan todas en el mismo borde derecho (tolerancia 1 pt);
//   6. que ningun identificador (TC-OQ-029, URS-001...) ni palabra de encabezado ("Paso") se parte en varios renglones por columna angosta.
// Para registrar las paginas actuales como nueva referencia: node tests/docs/pdf-linea-base.test.cjs --actualizar
const fs = require('fs');
const path = require('path');
const M = require('./_motor-pdf.cjs');

const ARCHIVO_BASE = path.join(__dirname, 'pdf-paginas-base.json');
const actualizar = process.argv.includes('--actualizar');
let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };

(async () => {
  const base = JSON.parse(fs.readFileSync(ARCHIVO_BASE, 'utf8'));
  const m = await M.abrir();
  const medidas = {};
  try {
    for (const nombre of M.listarFixtures()) {
      const r = await m.dibujar(M.leerFixture(nombre));
      ok(r.ok, nombre + ': se dibuja sin error' + (r.ok ? '' : ' (' + r.error + ')'));
      if (!r.ok) continue;
      medidas[nombre] = r.paginas;
      const esperado = base.base[nombre];
      ok(typeof esperado === 'number' && Math.abs(r.paginas - esperado) <= 1,
        `${nombre}: paginas ${r.paginas} (referencia ${esperado})`);
      const perdidos = r.tablas.filter(t => t.layoutPerdido);
      ok(perdidos.length === 0, `${nombre}: ${r.tablas.length} tablas, ${perdidos.length} con el layout perdido` +
        (perdidos.length ? ' (' + perdidos.slice(0, 3).map(t => t.ruta).join(', ') + '...)' : ''));
      const desbordes = r.tablas.filter(t => t.desborda);
      ok(desbordes.length === 0, `${nombre}: ${desbordes.length} tablas pasadas del ancho util (${r.util.toFixed(2)} pt)` +
        (desbordes.length ? ': ' + desbordes.map(t => `${t.ruta} +${t.exceso} pt`).join(', ') : ''));
      const bordes = r.tablas.filter(t => t.soloNumericos && t.disponible === r.util && t.total >= r.util - 40 && t.total < r.util - 1);
      ok(bordes.length === 0, `${nombre}: ${bordes.length} tablas de ancho completo que terminan antes del borde derecho` +
        (bordes.length ? ': ' + bordes.map(t => `${t.ruta} (${t.total} de ${r.util.toFixed(2)})`).join(', ') : ''));
      const partidos = r.tablas.filter(t => t.idsPartidos && t.idsPartidos.length);
      ok(partidos.length === 0, `${nombre}: ${partidos.length} tablas con identificadores partidos` +
        (partidos.length ? ': ' + partidos.slice(0, 3).map(t => `${t.ruta} ${t.idsPartidos[0].texto} necesita ${t.idsPartidos[0].necesita} y tiene ${t.idsPartidos[0].disponible}`).join('; ') : ''));
    }
    // 7. dibujar no debe modificar el documento original (defecto que corrigio el commit 8b5ce99: pdfMake muta los nodos)
    for (const nombre of ['ra-drp-sis-001', 'urs-drp-sis-001', 'poq-drp-sis-001', 'aex-drp-sis-001']) {
      const r = await m.page.evaluate(async (d) => {
        const antes = JSON.stringify(d);
        await window.ValidationSuite.renderDocument(d, { download: false });
        await window.ValidationSuite.renderDocument(d, { download: false });
        return JSON.stringify(d) === antes;
      }, M.leerFixture(nombre));
      ok(r === true, `${nombre}: dibujar dos veces no modifica el documento original`);
    }
    ok(m.errores.length === 0, 'sin errores de pagina' + (m.errores.length ? ': ' + m.errores[0] : ''));
  } finally { await m.cerrar(); }
  if (actualizar) {
    base.base = medidas;
    fs.writeFileSync(ARCHIVO_BASE, JSON.stringify(base, null, 2) + '\n');
    console.log('INFO referencia actualizada en ' + ARCHIVO_BASE);
  }
  console.log(fallos ? 'pdf-linea-base: FALLARON ' + fallos : 'pdf-linea-base: TODO OK');
  process.exit(fallos ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
