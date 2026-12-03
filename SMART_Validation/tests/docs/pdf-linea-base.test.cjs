// Linea base del PDF de los documentos: para cada documento de ejemplo (tests/fixtures), dibujado por la misma via que usa la
// aplicacion (ValidationSuite.renderDocument, sin servidor), comprueba:
//   1. que se dibuja sin error;
//   2. la cantidad de paginas contra pdf-paginas-base.json (tolerancia +-1; si cambia a proposito, se actualiza el JSON);
//   3. que ninguna tabla llega a pdfMake con el layout perdido (objeto vacio: lo que deja un clon por JSON);
//   4. que ninguna tabla con anchos numericos supera el ancho util de la pagina (suma de anchos + rellenos + lineas).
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
