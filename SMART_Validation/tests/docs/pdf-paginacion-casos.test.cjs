// Paginacion del PDF REAL con casos SINTETICOS (sin material privado). Se registra un renderer de prueba que devuelve contenido
// armado a mano, se barre el largo del relleno que lo precede (para que el caso caiga justo en el pie de una pagina) y con el
// PDF real (pdftotext) se comprueba:
//   1. un rotulo («Resultado de Ejecucion:», «Criterios de verificacion:») nunca queda al pie con su contenido en la pagina siguiente;
//   2. la caja de resultado (una sola fila, chica) no se parte entre dos paginas;
//   3. una tabla con subencabezados de ancho completo y filas chicas no parte ninguna fila entre dos paginas;
//   4. la paginacion de un documento no depende de que otro documento se haya dibujado antes (la necesidad de un titulo viaja en
//      el propio titulo: antes era una tabla global por texto que se contaminaba entre documentos y el Libro ganaba paginas).
const M = require('./_motor-pdf.cjs');
const { paginas } = require('./_pdf-texto.cjs');

let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };

// Lo que se ejecuta DENTRO de la pagina: arma el contenido de cada caso con el relleno k.
function armar(caso, k) {
  const relleno = { text: Array.from({ length: k }, (_, i) => 'Linea de relleno ' + i).join('\n'), fontSize: 10 };
  const rotulo = (t) => ({ text: t, bold: true, fontSize: 10, margin: [0, 6, 0, 6] });
  const T = window.ValidationSuite.tema;
  if (caso === 'resultado') {
    return [relleno, rotulo('Resultado de Ejecución:'), {
      table: { widths: ['*'], body: [[{ stack: [
        { text: 'BOXINI Estado: PASS', fontSize: 10 },
        { text: 'Resultado observado: texto de la observacion del resultado del caso de prueba que ocupa un renglon BOXFIN', fontSize: 9 }
      ], margin: [12, 8, 12, 8] }]] },
      layout: 'noBorders', margin: [0, 0, 0, 8]
    }, { text: 'Cierre del caso', fontSize: 10 }];
  }
  if (caso === 'criterios') {
    const filas = [[{ text: 'Criterio', bold: true }, { text: 'Resultado', bold: true }]];
    for (let i = 0; i < 6; i++) filas.push([{ text: 'CRITERIO' + i + ' texto del criterio de verificacion ' + i }, { text: 'Esperado ' + i }]);
    return [relleno, rotulo('Criterios de verificación:'), { table: { widths: ['*', 120], body: filas, headerRows: 1 } }, { text: 'Cierre', fontSize: 10 }];
  }
  if (caso === 'subencabezados') {
    // tabla de normas: encabezado + subencabezados de ancho completo + filas de 3 renglones (filas que entran enteras en una pagina)
    const filas = [[{ text: 'Requisito', bold: true }, { text: 'Evidencia', bold: true }]];
    for (let g = 0; g < 6; g++) {
      filas.push([{ text: 'GRUPO ' + g, colSpan: 2, bold: true, fillColor: '#dddddd' }, {}]);
      for (let r = 0; r < 5; r++) {
        const id = g + '_' + r;
        filas.push([{ text: 'FILAINI' + id + '\nsegundo renglon del requisito\ntercer renglon FILAFIN' + id }, { text: 'Evidencia ' + id }]);
      }
    }
    return [relleno, { table: { widths: [300, '*'], body: filas, headerRows: 1 } }];
  }
  if (caso === 'titulo-largo') {
    // titulo + tres notas cortas (la necesidad que anota el titulo es alta)
    return [relleno, ...T.h1('REFERENCIAS DE PRUEBA'), { text: 'Nota uno de la seccion. ' + 'x'.repeat(10), fontSize: 10 }, { text: 'Nota dos de la seccion.', fontSize: 10 }, { text: 'Nota tres de la seccion.', fontSize: 10 }, { text: 'FINDOC', fontSize: 10 }];
  }
  if (caso === 'titulo-corto') {
    // el MISMO texto de titulo, pero con una sola nota corta (necesidad baja)
    return [relleno, ...T.h1('REFERENCIAS DE PRUEBA'), { text: 'Una nota corta. FINDOC', fontSize: 10 }];
  }
  return [];
}

const paginaDe = (pags, marca) => pags.findIndex(p => p.includes(marca));

(async () => {
  const m = await M.abrir();
  try {
    const base = M.leerFixture('hlra-drp-sis-001');
    await m.page.evaluate((fn) => {
      window.__armar = new Function('return ' + fn)();
      window.ValidationSuite.registerRenderer('TST', () => window.__contenido || []);
    }, armar.toString());
    const dibujarCaso = async (caso, k) => {
      await m.page.evaluate(([c, kk]) => { window.__contenido = window.__armar(c, kk); }, [caso, k]);
      const r = await m.dibujar(Object.assign({}, JSON.parse(JSON.stringify(base)), { type: 'TST', secciones: [] }));
      if (!r.ok) throw new Error('no dibuja ' + caso + '/' + k + ': ' + r.error);
      return paginas(r.buffer);
    };

    // 1 y 2: rotulo + caja de resultado
    {
      const malRotulo = [], malCaja = [];
      for (let k = 20; k <= 66; k += 1) {
        const pags = await dibujarCaso('resultado', k);
        const pRot = pags.findIndex(p => /Resultado de Ejecuci.n:/.test(p)), pIni = paginaDe(pags, 'BOXINI'), pFin = paginaDe(pags, 'BOXFIN');
        if (pRot < 0 || pIni < 0 || pFin < 0) { malRotulo.push(k + ' (falta texto)'); continue; }
        if (pRot !== pIni) malRotulo.push(k);
        if (pIni !== pFin) malCaja.push(k);
      }
      ok(malRotulo.length === 0, 'rotulo «Resultado de Ejecución:» siempre en la misma pagina que su caja' + (malRotulo.length ? ' (falla con relleno ' + malRotulo.join(',') + ')' : ''));
      ok(malCaja.length === 0, 'la caja de resultado no se parte entre paginas' + (malCaja.length ? ' (se parte con relleno ' + malCaja.join(',') + ')' : ''));
    }
    // rotulo + tabla de criterios
    {
      const mal = [];
      for (let k = 20; k <= 66; k += 1) {
        const pags = await dibujarCaso('criterios', k);
        const pRot = pags.findIndex(p => /Criterios de verificaci.n:/.test(p)), pIni = paginaDe(pags, 'CRITERIO0');
        if (pRot < 0 || pIni < 0 || pRot !== pIni) mal.push(k);
      }
      ok(mal.length === 0, 'rotulo «Criterios de verificación:» siempre en la misma pagina que su primera fila' + (mal.length ? ' (falla con relleno ' + mal.join(',') + ')' : ''));
    }
    // 3: tabla con subencabezados de ancho completo: ninguna fila partida
    {
      const partidas = [];
      for (let k = 0; k <= 30; k += 3) {
        const pags = await dibujarCaso('subencabezados', k);
        for (let g = 0; g < 6; g++) for (let r = 0; r < 5; r++) {
          const id = g + '_' + r;
          const a = paginaDe(pags, 'FILAINI' + id + '\n') >= 0 ? paginaDe(pags, 'FILAINI' + id + '\n') : pags.findIndex(p => new RegExp('FILAINI' + id + '(\\D|$)').test(p));
          const b = pags.findIndex(p => p.includes('FILAFIN' + id));
          if (a < 0 || b < 0 || a !== b) partidas.push(k + ':' + id);
        }
      }
      ok(partidas.length === 0, 'tabla con subencabezados de ancho completo: ninguna fila chica se parte entre paginas' + (partidas.length ? ' (' + partidas.length + ' partidas, p. ej. ' + partidas.slice(0, 4).join(' ') + ')' : ''));
    }
    // 4: la necesidad de un titulo viaja EN el titulo; lo que se armo antes para otro documento (titulo del mismo texto) no la cambia
    {
      const r = await m.page.evaluate(([doc]) => {
        const VS = window.ValidationSuite;
        const pagina = VS.tema.pagina; window.__contenido = window.__armar('titulo-largo', 40);
        const hijos = [];
        (function rec(n) { if (Array.isArray(n)) n.forEach(rec); else if (n && typeof n === 'object') { if (n.headlineLevel && JSON.stringify(n.text || '').includes('REFERENCIAS DE PRUEBA')) hijos.push(n); ['stack', 'columns'].forEach(k => rec(n[k])); } })(
          VS.armarContenidoDocumento(Object.assign({}, doc, { type: 'TST', secciones: [] }), 'TST'));
        const top = 690;     // dentro del cuerpo, pero con una nota de ~90 pt a continuacion ya no entra en la pagina
        const sigue = [{ startPosition: { top: pagina.umbralTitulo - 60 } }];
        const conNecesidad = hijos[0] ? VS.tema.pageBreakBefore({ text: hijos[0].text, headlineLevel: hijos[0].headlineLevel, startPosition: { top } }, sigue) : null;
        // el mismo texto de titulo, pero de otro documento (sin lo que sigue): no debe heredar la necesidad del primero
        const sinNecesidad = VS.tema.pageBreakBefore({ text: hijos[0] ? hijos[0].text : 'x', headlineLevel: 1, startPosition: { top } }, sigue);
        return { titulos: hijos.length, conNecesidad, sinNecesidad };
      }, [base]);
      ok(r.titulos === 1 && r.conNecesidad === true, 'el titulo con contenido alto a continuacion pasa a la pagina siguiente (la necesidad viaja en el titulo)');
      ok(r.sinNecesidad === false, 'otro titulo del mismo texto sin necesidad anotada no hereda la del documento armado antes');
    }
  } finally { await m.cerrar(); }
  console.log(fallos ? '\n' + fallos + ' FALLA(S)' : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
