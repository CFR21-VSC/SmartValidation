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
  if (caso === 'subencabezados-altas') {
    // subencabezados de ancho completo y filas de ~100 pt (8 renglones): entran enteras en una pagina, no deben partirse
    const filas = [[{ text: 'Requisito', bold: true }, { text: 'Evidencia', bold: true }]];
    for (let g = 0; g < 4; g++) {
      filas.push([{ text: 'GRUPO ' + g, colSpan: 2, bold: true, fillColor: '#dddddd' }, {}]);
      for (let r = 0; r < 4; r++) {
        const id = g + '_' + r;
        const medio = Array.from({ length: 6 }, (_, i) => 'renglon ' + i + ' del requisito').join('\n');
        filas.push([{ text: 'FILAINI' + id + '\n' + medio + '\nultimo renglon FILAFIN' + id }, { text: 'Evidencia ' + id }]);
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
    // 3b: lo mismo con filas de ~100 pt (el tope anterior era 80 pt y partia las filas altas del RRM)
    {
      const partidas = [];
      for (let k = 0; k <= 30; k += 3) {
        const pags = await dibujarCaso('subencabezados-altas', k);
        for (let g = 0; g < 4; g++) for (let r = 0; r < 4; r++) {
          const id = g + '_' + r;
          const a = paginaDe(pags, 'FILAINI' + id), b = paginaDe(pags, 'FILAFIN' + id);
          if (a < 0 || b < 0 || a !== b) partidas.push(k + ':' + id);
        }
      }
      ok(partidas.length === 0, 'tabla con subencabezados y filas de ~100 pt: ninguna fila que entra en una pagina se parte' + (partidas.length ? ' (' + partidas.length + ' partidas, p. ej. ' + partidas.slice(0, 4).join(' ') + ')' : ''));
    }
    // 5: la portada con la tabla de datos larga (14-15 filas, algunas de dos renglones) entra siempre en la primera pagina; la que ya entraba no cambia
    {
      const logo = 'data:image/png;base64,' + require('fs').readFileSync(require('path').join(M.SV, 'js', 'validation-suite', 'assets', 'logo-drp.png')).toString('base64');
      const r = await m.page.evaluate(async ([logoUrl]) => {
        const VS = window.ValidationSuite;
        VS.templateBase.setLogoDataUrl(logoUrl);
        const fila = (i, largo) => [{ text: 'Dato ' + i, bold: true, fontSize: 8, alignment: 'center' }, { text: i === 99 ? 'ULTIMAFILA' : ('Valor ' + i + ' ' + 'texto '.repeat(largo)), fontSize: 8, alignment: 'center' }];
        const armar = (n, largas) => {
          const filas = [];
          for (let i = 0; i < n; i++) filas.push(fila(i, largas.includes(i) ? 40 : 2));
          filas.push(fila(99, 1));
          return VS.tema.portadaBloques({ logos: [logoUrl], organizaciones: ['ORGANIZACION'], subtitulo: 'Subtitulo', titulo: 'Titulo del documento', tituloEn: 'Document title',
            sistema: 'SISTEMA DE PRUEBA', sistemaSub: 'Descripcion', filasDatos: filas, anchoDatos: 493 }).concat([{ text: 'PAGINA2MARCA' }]);
        };
        const dibujar = async (content) => {
          const dd = { pageSize: 'A4', pageMargins: VS.tema.pagina.margenes, content, defaultStyle: { fontSize: 10 } };
          return await new Promise(res => window.pdfMake.createPdf(dd).getBuffer(b => res(Array.from(b))));
        };
        const tituloMargen = (c) => { const n = c.find(x => x && typeof x.text === 'string' && x.text === 'TITULO DEL DOCUMENTO'); return n ? n.margin.slice() : null; };
        const out = {};
        for (const [nombre, n, largas] of [['entra', 11, []], ['sobra15', 14, [0, 1, 2, 3, 4, 5]], ['sobra14', 14, [0, 1, 2, 3, 4, 5, 6, 7, 8]]]) {
          const c = armar(n, largas);
          out[nombre] = { buf: await dibujar(c), margenTitulo: tituloMargen(c) };
        }
        return out;
      }, [logo]);
      const { paginas: pg2 } = require('./_pdf-texto.cjs');
      const info = {};
      for (const k of Object.keys(r)) { const ps = pg2(Buffer.from(r[k].buf)); info[k] = { n: ps.length, ult: ps.findIndex(p => p.includes('ULTIMAFILA')), marca: ps.findIndex(p => p.includes('PAGINA2MARCA')), mt: r[k].margenTitulo }; }
      ok(info.entra.ult === 0 && info.entra.mt && info.entra.mt[1] === 26, 'portada que entra: no se toca (titulo conserva su espacio de 26 pt, ultima fila en la pagina 1)');
      ok(info.sobra15.ult === 0 && info.sobra15.marca === 1, 'portada de 15 filas, 6 de ellas de tres renglones: la ultima fila queda en la pagina 1 (pagina ' + (info.sobra15.ult + 1) + ', ' + info.sobra15.n + ' paginas)');
      ok(info.sobra14.ult === 0 && info.sobra14.marca === 1, 'portada de 15 filas, 9 de ellas de tres renglones: la ultima fila queda en la pagina 1 (pagina ' + (info.sobra14.ult + 1) + ')');
    }
    // 6: caja de resultado + linea Ejecutor / Fecha / Firma juntas y rotulo «Hallazgos / Desvios:» con su contenido (documento de ejemplo sintetico del repo)
    {
      const iiq = M.leerFixture('iiq-drp-sis-001');
      const tcSec = iiq.secciones.find(x => x.tipo === 'tabla-test-case');
      const sepFirma = [], rotuloSolo = [];
      for (let k = 0; k <= 60; k += 2) {
        const doc = JSON.parse(JSON.stringify(iiq));
        doc.secciones = [
          { tipo: 'texto', titulo: 'RELLENO', bloques: [{ texto: Array.from({ length: k }, (_, i) => 'Linea de relleno ' + i).join('\n') }] },
          Object.assign({}, tcSec, { tcs: tcSec.tcs.slice(0, 5).map((t, i) => Object.assign({}, t, i === 1 ? { hallazgos: [{ id: 'NC-001', descripcion: 'Hallazgo de prueba.', severidad: 'Menor' }] } : {})) })
        ];
        const r = await m.dibujar(doc);
        if (!r.ok) throw new Error('no dibuja iiq/' + k + ': ' + r.error);
        const ps = paginas(r.buffer);
        ps.forEach((p, i) => {
          const cuerpo = p.split('\n').map(x => x.trim()).filter(Boolean).filter(x => !/^(DRP ASSURANCE|©|Informe de Calificaci|Sistema de Gesti)/.test(x));
          if (cuerpo.length && /^Ejecutor:/.test(cuerpo[0])) sepFirma.push(k + '/p' + (i + 1));
          const ult = cuerpo[cuerpo.length - 1] || '';
          if (/(Hallazgos \/ Desv.os|Resultado de Ejecuci.n|Criterios de verificaci.n):\s*$/.test(ult.replace(/\s{2,}.*/, ''))) rotuloSolo.push(k + '/p' + (i + 1));
        });
      }
      ok(sepFirma.length === 0, 'la linea Ejecutor / Fecha / Firma no queda sola arriba de una pagina (separada de su caja)' + (sepFirma.length ? ' (' + sepFirma.slice(0, 5).join(' ') + ')' : ''));
      ok(rotuloSolo.length === 0, 'ningun rotulo (Resultado / Criterios / Hallazgos) queda como ultima linea de una pagina' + (rotuloSolo.length ? ' (' + rotuloSolo.slice(0, 5).join(' ') + ')' : ''));
    }
    // 7: «resto de caja»: la franja de una fila (criterio de aceptacion, evidencia esperada, resultado observado) que no entra al pie
    // pasa ENTERA a la pagina siguiente; antes pdfMake dibujaba un trozo de su relleno (unos 10 pt) pegado al margen inferior.
    // Se detecta por dibujo con PyMuPDF (si no esta instalado la comprobacion se omite): un relleno ancho y bajo sin texto encima.
    {
      const cp = require('child_process'), fs = require('fs'), os = require('os'), path = require('path');
      let hayFitz = true;
      try { cp.execFileSync('python', ['-c', 'import fitz'], { stdio: 'ignore' }); } catch (e) { hayFitz = false; }
      if (!hayFitz) console.log('OMITIDA comprobacion de dibujo (PyMuPDF no instalado)');
      else {
        const iiq = M.leerFixture('iiq-drp-sis-001');
        const tcSec = iiq.secciones.find(x => x.tipo === 'tabla-test-case');
        const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sv-resto-'));
        const resto = [];
        try {
          for (let k = 0; k <= 62; k += 2) {
            const doc = JSON.parse(JSON.stringify(iiq));
            doc.secciones = [
              { tipo: 'texto', titulo: 'RELLENO', bloques: [{ texto: Array.from({ length: k }, (_, i) => 'Linea de relleno ' + i).join('\n') }] },
              Object.assign({}, tcSec, { tcs: tcSec.tcs.slice(0, 6).map(t => Object.assign({}, t, { criterioAceptacion: 'Criterio corto de aceptacion del caso.', evidenciaEsperada: 'Captura de pantalla del resultado del caso.', criterioObservado: 'Observado conforme al criterio.' })) })
            ];
            const r = await m.dibujar(doc);
            if (!r.ok) throw new Error('no dibuja resto/' + k + ': ' + r.error);
            fs.writeFileSync(path.join(dir, 'k' + k + '.pdf'), r.buffer);
          }
          const py = [
            'import fitz,sys,glob,os',
            "for f in sorted(glob.glob(os.path.join(sys.argv[1],'*.pdf'))):",
            ' d=fitz.open(f)',
            ' for i,pg in enumerate(d):',
            '  if i==0: continue',
            "  tb=pg.get_text('blocks')",
            '  for x in pg.get_drawings():',
            "   r=x['rect']",
            "   if x.get('fill') is not None and r.width>300 and 1.5<r.height<14 and r.y0>70 and not any(b[3]>r.y0+1 and b[1]<r.y1-1 for b in tb): print(os.path.basename(f)+':p'+str(i+1))"
          ].join(String.fromCharCode(10));
          const out = cp.execFileSync('python', ['-c', py, dir], { encoding: 'utf8' }).trim();
          if (out) resto.push(...out.split(String.fromCharCode(10)).map(x => x.trim()).filter(Boolean));
        } finally { fs.rmSync(dir, { recursive: true, force: true }); }
        ok(resto.length === 0, 'ningun relleno de caja queda solo (sin texto) al pie de una pagina' + (resto.length ? ' (' + resto.length + ': ' + resto.slice(0, 5).join(' ') + ')' : ''));
      }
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
