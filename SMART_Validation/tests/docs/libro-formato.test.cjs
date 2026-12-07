// Libro de Validacion, PARTE 2 (formato): el libro tiene el mismo formato DRP que un documento suelto.
// Sin servidor ni puertos: Chromium sin cabeza con los scripts reales y datos sinteticos (tests/docs/_muestra-libro.cjs).
//   A. la TAPA (pagina 1) es azul solido a sangre (background), con logo, DRP ASSURANCE, titulo, sistema, codigo del proyecto, tomo y
//      fecha; sin encabezado ni pie; marca del cliente/partner en la ficha de logos;
//   B. SEPARADORES por bloque del proceso: una pagina azul por bloque, con su titulo y la lista de sus documentos (sigla), sin
//      encabezado ni pie; cada documento (y cada anexo) abre con su propia portada, justo despues de la caratula de su bloque;
//   C. encabezado y pie del tema: encabezado con el titulo del libro; el pie de una pagina interior lleva el codigo y la version
//      DEL documento de esa pagina y "Pagina X de N" continua en todo el PDF (menos tapa, caratulas y contratapa, que van en azul);
//   D. pagina 2: control de cambios y matriz de aprobaciones DEL libro, con quien lo compilo y cuando, sin filas inventadas ni
//      columna de version cuando el libro no tiene una;
//   E. enlaces del indice y de la tabla de contenidos (bloques + documentos) a la pagina real (libro completo, Tomo I y Tomo II);
//   F. estatica: book-builder.js sin colores hex ni tamanos numericos (lo exige tests/docs/pdf-formato-drp.test.cjs);
//   G. «No informad...» no aparece en ningun lado del libro, ni con un proyecto sin codigo, sin sistema y sin sesion.
const fs = require('fs');
const os = require('os');
const path = require('path');
const B = require('../defectos/_base_defectos.cjs');
const E = require('./_informe-evidencias-base.cjs');
const L = require('./_muestra-libro.cjs');
const M = require('./_motor-pdf.cjs');
const c = B.contadores('libro-formato');
const cp = require('child_process');
// Marcadores (outline) del PDF y modo de pagina del catalogo, con PyMuPDF (null si no esta disponible).
function marcadoresDe(pdf) {
  const r = cp.spawnSync('python', ['-I', '-c', "import fitz,sys,json;d=fitz.open(sys.argv[1]);c=d.pdf_catalog();print(json.dumps({'toc':d.get_toc(simple=True),'mode':d.xref_get_key(c,'PageMode')[1]}))", pdf], { encoding: 'utf8' });
  if (r.status !== 0) return null;
  try { return JSON.parse(r.stdout); } catch (e) { return null; }
}

const TIPOS = ['URS', 'VP', 'RA', 'AEX'];

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_libfmt_'));
  let h = null;
  try {
    h = await L.abrirConLibro();
    const P = h.page || h.P;
    await P.evaluate(() => {
      window.__textos = (n, out) => {
        out = out || [];
        if (n == null) return out;
        if (typeof n === 'string') { out.push(n); return out; }
        if (Array.isArray(n)) { n.forEach(x => window.__textos(x, out)); return out; }
        if (typeof n === 'object') {
          if (n.text != null) window.__textos(n.text, out);
          ['stack', 'columns', 'ul', 'ol'].forEach(k => { if (n[k]) window.__textos(n[k], out); });
          if (n.table && n.table.body) n.table.body.forEach(f => (f || []).forEach(x => window.__textos(x, out)));
        }
        return out;
      };
      // recorrido por la estructura de contenido (no por todas las propiedades: pdfMake agrega referencias circulares al armar el PDF)
      window.__nodos = (n, f, out) => {
        out = out || [];
        if (n == null || typeof n !== 'object') return out;
        if (Array.isArray(n)) { n.forEach(x => window.__nodos(x, f, out)); return out; }
        if (f(n)) out.push(n);
        ['stack', 'columns', 'ul', 'ol'].forEach(k => { if (Array.isArray(n[k])) window.__nodos(n[k], f, out); });
        if (n.text && typeof n.text === 'object') window.__nodos(n.text, f, out);
        if (n.table && Array.isArray(n.table.body)) n.table.body.forEach(fila => (fila || []).forEach(x => window.__nodos(x, f, out)));
        return out;
      };
      window.__tablaCon = (content, rotulo) => window.__nodos(content, n => n.table && n.table.body && (n.table.body[0] || []).some(x => x && typeof x.text === 'string' && x.text === rotulo))[0] || null;
    });
    const docs = (tipos) => L.documentosDeMuestra(tipos || TIPOS, ['URS', 'VP']);

    // ============ A. tapa azul ============
    {
      const r = await P.evaluate(({ docs }) => {
        const VS = window.ValidationSuite, T = VS.tema;
        const dd = VS.bookBuilder.buildDocDefinition(docs, { tomo: 1, proyecto: { code: 'MUE-SIS-001', systemName: 'Sistema de Muestra', client: 'Cliente de Muestra S. A.' }, compiladoPor: 'Usuario de Muestra' });
        const fin = dd.content.findIndex(n => n && n.pageBreak === 'after');
        const tapa = dd.content.slice(0, fin + 1);
        const imgs = window.__nodos(tapa, n => typeof n.image === 'string');
        const textos = window.__textos(tapa);
        const bg1 = dd.background(1, { width: 595, height: 842 });
        const bg5 = dd.background(5, { width: 595, height: 842 });
        const conMarca = docs.map(d => Object.assign({}, d, { data: Object.assign({}, d.data, { _partnerBranding: { name: 'Marca Socia de Muestra', logo: window.VS_LOGO_DATAURL } }) }));
        const dd2 = VS.bookBuilder.buildDocDefinition(conMarca, { tomo: 1 });
        const p2 = dd2.content.slice(0, dd2.content.findIndex(n => n && n.pageBreak === 'after') + 1);
        const rect = bg1 && bg1.stack && bg1.stack[0].canvas && bg1.stack[0].canvas[0];
        return {
          logos: imgs.length, titulo: textos.some(t => /Validaci/.test(t)) && textos.some(t => /Libro de/.test(t)), org: textos.includes('DRP') && textos.includes('ASSURANCE'),
          sistema: textos.includes('Sistema de Muestra'), codigo: textos.includes('MUE-SIS-001'), cliente: textos.includes('Cliente de Muestra S. A.'),
          contenido: textos.includes('Tomo I — Ciclo de validación'), fecha: textos.some(t => /^\d{2}\/\d{2}\/\d{4}$/.test(t)),
          rect: !!rect && rect.type === 'rect' && rect.color === T.caratulaLibro.fondo && rect.w === 595 && rect.h === 842 && JSON.stringify(bg1.stack[0].absolutePosition) === '{"x":0,"y":0}',
          bg5: bg5 == null, dosLogos: window.__nodos(p2, n => typeof n.image === 'string').length, dosOrg: window.__textos(p2).some(t => t.indexOf('MARCA SOCIA DE MUESTRA') >= 0),
          azulMarino: /^#[0-9a-f]{6}$/i.test(T.caratulaLibro.fondo)
        };
      }, { docs: docs() });
      c.ok(r.rect && r.azulMarino && r.bg5, 'A la tapa va en azul marino solido a sangre (background de la pagina 1); las paginas comunes no llevan fondo');
      c.ok(r.logos === 0 && r.org && r.titulo, 'A la tapa lleva la marca vectorial DRP / ASSURANCE (sin imagen) y el titulo Libro de Validacion');
      c.ok(r.sistema && r.codigo && r.cliente && r.contenido && r.fecha, 'A la tapa lleva el sistema, el codigo del proyecto, la organizacion, el tomo y la fecha de compilacion');
      c.ok(r.dosLogos === 1 && r.dosOrg, 'A con marca de cliente/partner la tapa lleva la marca DRP y el logo y el nombre del cliente, sin recuadro');
    }

    // ============ B-E. el PDF real ============
    for (const caso of [['libro completo', undefined, TIPOS], ['Tomo I solo', 1, TIPOS], ['Tomo II solo', 2, TIPOS]]) {
      const [nombre, tomo, tipos] = caso;
      const ds = docs(tipos);
      const res = await P.evaluate(async ({ docs, tomo }) => {
        const VS = window.ValidationSuite;
        try {
          let blob = null;
          VS.bookPreview = { openWithDocDef() {}, attachBlob: (b) => { blob = b; } };
          await VS.bookBuilder.generate(docs, { openInline: true, tomo: tomo, compiladoPor: 'Usuario de Muestra', dictamenes: { consultado: true, protocolos: [{ rotulo: 'PIQ-001', estado: 'vigente', etiqueta: 'Cumple', por: 'Administrador de Muestra', cuando: 1790000000 }] } });
          const dd = window.__ultimo.definicion;
          const T = VS.tema;
          const sorted = VS.bookBuilder.sortPackageDocs(docs);
          const orden = (tomo === 2 ? [] : sorted.tomo1).concat(tomo === 1 ? [] : sorted.tomo2).map(d => ({ code: d.data.document.code, version: d.data.document.version, type: d.type }));
          const idx = window.__tablaCon(dd.content, 'Creación');
          const enlacesIdx = idx.table.body.slice(1).map(f => f[2].linkToPage || null);
          const enlacesIdxDest = idx.table.body.slice(1).map(f => f[2].linkToDestination || null);
          const ps = { width: 595, height: 842 };
          const toc = window.__nodos(dd.content, n => typeof n.linkToPage === 'number' && n.text && /—/.test(String(n.text)) && !/^BLOQUE \d+ — /.test(String(n.text))).map(n => n.linkToPage);
          const control = window.__tablaCon(dd.content, 'Fecha'), matriz = window.__tablaCon(dd.content, 'Rol');
          const bloques = VS.bookBuilder.armarBloques(sorted.tomo1.filter(() => tomo !== 2), sorted.tomo2.filter(() => tomo !== 1)).map(b => ({ n: b.n, titulo: b.def.titulo, siglas: b.docs.map(e => e.doc.type), primero: b.docs[0].doc.data.document.code }));
          const tocBloques = window.__nodos(dd.content, n => typeof n.linkToPage === 'number' && /^BLOQUE \d+ — /.test(String(n.text))).map(n => n.linkToPage);
          const sepPaginas = Object.keys(dd._sepPages || {}).map(Number);
          const fondoSep = sepPaginas.map(pn => !!dd.background(pn, ps) && dd.header(pn, 60) == null && dd.footer(pn, 99) == null);
          const encab = JSON.stringify(dd.header(7, 60));
          const bytes = Array.from(new Uint8Array(await blob.arrayBuffer()));
          const textosTodos = window.__textos(dd.content);
          return {
            ok: true, bytes, orden, enlacesIdx, enlacesIdxDest, toc, chapterMap: dd._chapterMap,
            filasControl: control ? control.table.body.length : 0, filasMatriz: matriz ? matriz.table.body.length : 0,
            encab: encab, bloques, tocBloques, sepPaginas, fondoSep,
            contratapaAzul: !!dd.background(dd._finPage, ps) && dd.header(dd._finPage, 60) == null && dd.footer(dd._finPage, 99) == null
          };
        } catch (e) { return { ok: false, error: String(e && e.message || e) }; }
      }, { docs: ds, tomo });
      c.ok(res.ok, `${nombre}: se genera` + (res.ok ? '' : ' (' + res.error + ')'));
      if (!res.ok) continue;
      const pdf = path.join(tmp, 'libro-' + String(tomo || 'c') + '.pdf');
      fs.writeFileSync(pdf, Buffer.from(res.bytes));
      const pags = E.textoPorPagina(pdf);
      if (!pags) { c.info('AVISO: no hay pdftotext; se omiten las comprobaciones por texto'); continue; }
      const N = pags.length;
      c.info(`${nombre}: ${N} paginas`);

      // B. separadores por bloque + cada capitulo abre con su portada
      let desde = 2;
      const inicios = res.orden.map(d => { for (let p = desde; p <= N; p++) if (/C.digo de Inventario/.test(pags[p - 1]) && (() => { const t = pags[p - 1].replace(/\s+/g, ' '); return new RegExp('(^|[^A-Z])' + d.code + ' ').test(t.slice(0, 900)); })()) { desde = p + 1; return p; } return null; });
      c.ok(inicios.every(p => p != null), `B (${nombre}) cada documento abre con su propia portada (paginas ${inicios.join(', ')})`);
      const reBloque = (n) => new RegExp('B ?L ?O ?Q ?U ?E\\s+' + n + '\\b');
      const sepDe = res.bloques.map(b => pags.findIndex((t, k) => k > 8 && reBloque(b.n).test(t.slice(0, 400)) && !/TABLA DE CONTENIDOS|ÍNDICE MAESTRO/.test(t)) + 1);
      c.ok(res.bloques.length > 0 && sepDe.every(p => p > 0), `B (${nombre}) hay una caratula por bloque (${res.bloques.map(b => b.titulo).join(' / ')}) en las paginas ${sepDe.join(', ')}`);
      c.ok(res.bloques.every((b, k) => { const t = pags[sepDe[k] - 1]; return t.indexOf(b.titulo) >= 0 && b.siglas.every(sg => new RegExp('(^|\\s)' + sg + '(\\s|$)', 'm').test(t)); }), `B (${nombre}) cada caratula lleva el titulo de su bloque y la sigla de cada documento que contiene`);
      c.ok(res.bloques.every((b, k) => { const i0 = res.orden.findIndex(d => d.code === b.primero); return inicios[i0] === sepDe[k] + 1; }), `B (${nombre}) el primer documento de cada bloque abre en la hoja siguiente a su caratula`);
      c.ok(sepDe.every(p => !/P.gina \d+ de \d+/.test(pags[p - 1]) && !/Libro de Validaci.n .{1,3} Sistema de Muestra/.test(pags[p - 1])), `B (${nombre}) las caratulas no llevan encabezado ni pie`);
      c.ok(res.fondoSep.length === res.bloques.length && res.fondoSep.every(Boolean) && JSON.stringify(res.sepPaginas.sort((a, b) => a - b)) === JSON.stringify(sepDe), `B (${nombre}) cada caratula esta registrada y pintada en azul sin encabezado ni pie (${res.sepPaginas.join(',')})`);
      const iReg = pags.findIndex(t => /REGISTRO (MAESTRO )?DE FIRMAS/.test(t) && !/TABLA DE CONTENIDOS/.test(t));
      c.ok(iReg >= 0 && sepDe[0] > iReg + 1 && inicios[0] === sepDe[0] + 1, `B (${nombre}) la primera caratula viene despues del registro de firmas (hoja ${sepDe[0]}, registro ${iReg + 1})`);
      c.ok(res.contratapaAzul && /Compilado el \d{2}/.test(pags[N - 1]) && !/P.gina \d+ de \d+/.test(pags[N - 1]), `B (${nombre}) la contratapa tambien es azul, sin encabezado ni pie`);

      // C. numeracion continua y pie con el documento de la pagina
      const malas = [];
      const azules = new Set(sepDe.concat([N]));
      for (let p = 2; p <= N; p++) { if (azules.has(p)) continue; const m = /P.gina (\d+) de (\d+)/.exec(pags[p - 1]); if (!m || +m[1] !== p || +m[2] !== N) malas.push(p + ':' + (m ? m[0] : 'sin numero')); }
      c.ok(malas.length === 0, `C (${nombre}) "Pagina X de ${N}" continua en todas las hojas desde la 2 (salvo caratulas y contratapa)` + (malas.length ? ': ' + malas.slice(0, 4).join(', ') : ''));
      const sinCodigo = [];
      res.orden.forEach((d, i) => {
        const sigueCaratula = sepDe.includes(inicios[i + 1] - 1);          // el documento siguiente abre otro bloque: antes va su caratula
        const fin = i + 1 < inicios.length ? inicios[i + 1] - (sigueCaratula ? 2 : 1) : N - 1;   // la ultima pagina es la contratapa
        for (let p = inicios[i]; p <= fin; p++) {
          const linea = pags[p - 1].split('\n').find(l => /P.gina \d+ de \d+/.test(l)) || '';
          if (linea.indexOf(d.code + ' v' + d.version) < 0) sinCodigo.push(p + ':' + d.code);
        }
      });
      c.ok(sinCodigo.length === 0, `C (${nombre}) el pie de cada hoja de un documento lleva el codigo y la version DE ESE documento` + (sinCodigo.length ? ': ' + sinCodigo.slice(0, 4).join(', ') : ''));
      c.ok(!pags.some(t => /Compilado por DRP Assurance Validation Suite/.test(t)), `C (${nombre}) el pie propio anterior ya no existe`);
      const interior = inicios[0] + 1;
      c.ok(/Libro de Validaci.n .{1,3} Sistema de Muestra/.test(pags[interior - 1]) && /MUE-SIS-001/.test(pags[interior - 1]), `C (${nombre}) el encabezado de una hoja interior lleva el titulo del libro y el codigo del paquete`);
      c.ok(!/Libro de Validaci.n .{1,3} Sistema de Muestra/.test(pags[inicios[0] - 1]), `C (${nombre}) la portada de cada documento no lleva encabezado (como el documento suelto)`);
      c.ok(res.encab.indexOf('Libro de Validación — Sistema de Muestra') >= 0 && res.encab.indexOf('"canvas"') >= 0, `C (${nombre}) el encabezado es el del tema (logo, organizacion, titulo, filete)`);
      c.ok(/CONTROL DE CAMBIOS/.test(pags[1]) && /MATRIZ DE APROBACIONES/.test(pags[1]), `D (${nombre}) la pagina 2 es el control de cambios y la matriz de aprobaciones del libro`);
      c.ok(!/Versi.n/.test(pags[1].split('MATRIZ')[0].replace(/[\s\S]*CONTROL DE CAMBIOS/, '')) && /Edici.n del \d{2}\/\d{2}\/\d{4} \d{2}:\d{2}/.test(pags[1]), `D (${nombre}) sin version real del libro no hay columna de version: la descripcion dice «Edicion del DD/MM/AAAA HH:MM»`);
      c.ok(res.filasControl === 2 && res.filasMatriz === 2, `D (${nombre}) una sola fila de datos en cada una: sin filas inventadas (${res.filasControl - 1} y ${res.filasMatriz - 1})`);
      c.ok(/Usuario de Muestra/.test(pags[1]) && /\d{2}\/\d{2}\/\d{4}/.test(pags[1]) && /DICTAMEN POR PROTOCOLO/.test(pags[1]) && /Administrador de Muestra/.test(pags[1]), `D (${nombre}) la pagina 2 dice quien compilo el libro, cuando, y el dictamen confirmado`);

      // E. enlaces a la pagina real de cada portada
      c.ok(JSON.stringify(res.enlacesIdx) === JSON.stringify(inicios), `E (${nombre}) los enlaces del indice maestro van a la pagina real de cada portada (${res.enlacesIdx.join(',')} / ${inicios.join(',')})`);
      c.ok(JSON.stringify(res.toc.slice().sort((a, b) => a - b)) === JSON.stringify(inicios.slice().sort((a, b) => a - b)), `E (${nombre}) los enlaces de la tabla de contenidos van a la pagina real de cada portada (${res.toc.join(',')})`);
      c.ok(JSON.stringify(res.tocBloques) === JSON.stringify(sepDe), `E (${nombre}) la tabla de contenidos lista los bloques como primer nivel y enlaza a la pagina real de cada caratula (${res.tocBloques.join(',')} / ${sepDe.join(',')})`);
      c.ok(!/No informad/i.test(pags.join('\n')), `G (${nombre}) «No informad...» no aparece en ninguna pagina del libro`);

      // H. marcadores del PDF: bloques como primer nivel, sus documentos debajo, preliminares; abre con el panel de marcadores
      const mk = marcadoresDe(pdf);
      if (!mk) c.info('AVISO: no hay PyMuPDF; se omite la comprobacion de marcadores');
      else {
        const toc = mk.toc;
        const bl = toc.filter(x => x[0] === 1 && /^Bloque \d+ . /.test(x[1]));
        c.ok(mk.mode === '/UseOutlines', `H (${nombre}) el PDF abre con el panel de marcadores (PageMode ${mk.mode})`);
        c.ok(JSON.stringify(bl.map(x => x[2])) === JSON.stringify(sepDe) && bl.every((x, k) => x[1].indexOf('Bloque ' + res.bloques[k].n) === 0), `H (${nombre}) un marcador de primer nivel por bloque, en la pagina de su caratula (${bl.map(x => x[2]).join(',')} / ${sepDe.join(',')})`);
        const docsMk = toc.filter(x => x[0] === 2);
        c.ok(docsMk.length === res.orden.length && JSON.stringify(docsMk.map(x => x[2])) === JSON.stringify(inicios) && docsMk.every((x, k) => x[1].indexOf(res.orden[k].type) === 0 || /Libro de Firmas/.test(x[1])), `H (${nombre}) cada documento es un marcador de segundo nivel en la pagina de su portada (${docsMk.map(x => x[2]).join(',')})`);
        const pre = ['Tapa del libro', 'Control de cambios', 'Prefacio', 'Glosario', 'Marco regulatorio', 'Tabla de contenidos', 'ndice maestro'];
        c.ok(pre.every(t => toc.some(x => x[0] === 1 && x[1].indexOf(t) >= 0)) && toc.some(x => x[0] === 1 && /Registro maestro de firmas/.test(x[1])) && toc.some(x => x[1] === 'Fin del libro'), `H (${nombre}) los marcadores incluyen las partes preliminares, el indice y el cierre`);
        const tocPag = toc.find(x => x[1] === 'Tabla de contenidos'), idxPag = toc.find(x => /ndice maestro/.test(x[1]));
        c.ok(tocPag && /TABLA DE CONTENIDOS/.test(pags[tocPag[2] - 1]) && idxPag && /NDICE MAESTRO/.test(pags[idxPag[2] - 1]), `H (${nombre}) los marcadores de la tabla de contenidos y del indice caen en sus paginas reales`);
      }
      c.ok(res.enlacesIdxDest.every(x => x == null), `E (${nombre}) en la 2da pasada los enlaces son a pagina (no a destinos con nombre que algunos visores ignoran)`);
    }

    // sin dictamenes, sin sesion, sin codigo ni nombre de sistema (peor caso de la Suite de Firmas): el libro sale sin «No informado»
    {
      const sinDatos = docs(['URS', 'VP']).map(d => { if (d.data.package) { d.data.package.code = ''; d.data.package.systemName = ''; d.data.package.client = ''; } return d; });
      const r = await P.evaluate(async ({ docs }) => {
        const VS = window.ValidationSuite;
        try {
          let blob = null;
          VS.bookPreview = { openWithDocDef() {}, attachBlob: (b) => { blob = b; } };
          await VS.bookBuilder.generate(docs, { openInline: true, tomo: 1 });
          return { ok: true, bytes: Array.from(new Uint8Array(await blob.arrayBuffer())), enc: JSON.stringify(window.__ultimo.definicion.header(7, 60)) };
        } catch (e) { return { ok: false, error: String(e && e.message || e) }; }
      }, { docs: sinDatos });
      c.ok(r.ok, 'sin estado vivo, sesion, codigo ni sistema (Libro 1 de Firmas) el libro se genera' + (r.ok ? '' : ' (' + r.error + ')'));
      if (r.ok) {
        const pdf = path.join(tmp, 'firmas.pdf'); fs.writeFileSync(pdf, Buffer.from(r.bytes));
        const pags = E.textoPorPagina(pdf);
        if (pags) {
          c.ok(!/No informad/i.test(pags.join('\n')), 'G sin ningun dato del proyecto, «No informad...» no aparece en ninguna pagina');
          c.ok(!/Dictamen no disponible|DICTAMEN POR PROTOCOLO/.test(pags[0] + pags[1]), 'sin dictamenes la tapa y la pagina 2 no hablan de dictamen (la seccion no se imprime)');
          c.ok(/CONTROL DE CAMBIOS/.test(pags[1]) && !/Autor/.test(pags[1]) && !/MATRIZ DE APROBACIONES/.test(pags[1]), 'sin usuario de sesion la pagina 2 omite el autor y la matriz de aprobaciones (no inventa un compilador)');
          c.ok(r.enc.indexOf('"text":""') >= 0 || r.enc.indexOf('Sistema') < 0, 'el encabezado va sin el codigo ni el sistema que no existen');
        }
      }
    }

    // ============ F. estatica ============
    const src = fs.readFileSync(path.join(M.SV, 'js', 'validation-suite', 'core', 'book-builder.js'), 'utf8');
    const sinCom = src.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '').replace(/\s\/\/ .*$/gm, '');
    c.ok(!/#[0-9A-Fa-f]{6}\b|#[0-9A-Fa-f]{3}\b/.test(sinCom) && !/fontSize:\s*\d/.test(sinCom), 'F book-builder.js sin colores hex ni tamanos de letra numericos');
    c.ok(!/buildTomo2Cover|buildDocDivider|bluePages|coverDesign|sobrePrimario|libroTipo|libroDivisor|Compilado por DRP/.test(sinCom), 'F book-builder.js sin restos de las portadas azules, los divisores ni el pie propio');
    const tema = fs.readFileSync(path.join(M.SV, 'js', 'validation-suite', 'core', 'tema-documentos.js'), 'utf8');
    c.ok(!/sobrePrimario|libroTipo|libroDivisor|libroTitulo|libroSubtitulo/.test(tema), 'F el tema ya no lleva los valores de las portadas y divisores azules del libro');
    c.ok(h.m.errores.length === 0, 'sin errores de pagina' + (h.m.errores.length ? ': ' + h.m.errores[0] : ''));
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); c.fallos++; }
  finally {
    if (h && h.m) await h.m.cerrar().catch(() => {});
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (e) { /* nada */ }
  }
  process.exit(c.fin());
})();
