// Libro de Validacion y Libro de Firmas: portadas al estilo DRP (azul oscuro, filete y ultima palabra en lima, motivo vectorial, franja
// lima), marca blanca, caratulas que no desbordan, NCR por etapa y Libro de Firmas sin version.
// Sin servidor ni puertos: Chromium sin cabeza con los scripts reales (los dos juegos: Validacion y la copia de la Suite de Firmas) y
// datos sinteticos.
//   A. NCR por etapa (armarBloques): origen DS, origen informe de calificacion, dos NCR (de origenes distintos y del mismo), sin origen,
//      origen fuera del libro; el bloque 5 se llama «Cierre»; el indice maestro y los marcadores del PDF lo reflejan;
//   B. tapa, caratula y contratapa: azul oscuro, titulo con la ultima palabra en lima, franja lima al pie, motivo svg, sin «No informado»;
//   C. marca blanca: ningun logo (ni el de DRP ni el del cliente) y sin texto ni escudo de DRP en tapa, caratulas, contratapa, encabezado,
//      pagina de control y metadatos; solo el nombre de la marca blanca en texto (o nada); el motivo es de anillos;
//   D. una caratula con muchos documentos nunca desborda la pagina (5, 30, 60 y 120 documentos);
//   E. el Libro de Firmas suelto no tiene version (portada, encabezado, pie, control de cambios ni indice del libro) y tiene tapa y contratapa.
const fs = require('fs');
const os = require('os');
const path = require('path');
const cp = require('child_process');
const B = require('../defectos/_base_defectos.cjs');
const L = require('./_muestra-libro.cjs');
const M = require('./_motor-pdf.cjs');
const c = B.contadores('libro-portada-ncr');

// PyMuPDF (opcional): devuelve JSON de lo que imprime un PDF.
function py(codigo, pdf) {
  const r = cp.spawnSync('python', ['-I', '-c', codigo, pdf], { encoding: 'utf8', maxBuffer: 1 << 28 });
  if (r.status !== 0) return null;
  try { return JSON.parse(r.stdout); } catch (e) { return null; }
}
const MARCADORES = "import fitz,sys,json;d=fitz.open(sys.argv[1]);print(json.dumps(d.get_toc(simple=True)))";
// por pagina: numero de paginas, y para cada una el texto y el borde inferior del texto mas bajo
const PAGINAS = "import fitz,sys,json;d=fitz.open(sys.argv[1]);print(json.dumps({'n':len(d),'p':[{'t':p.get_text(),'y':max([b[3] for b in p.get_text('blocks') if b[1]<797] or [0]),'h':p.rect.height,'meta':d.metadata} for p in d]}))";

const stub = (tipo, extra) => ({ type: tipo, data: Object.assign({ type: tipo, package: { code: 'MUE-SIS-001', systemName: 'Sistema de Muestra', client: 'Cliente de Muestra S. A.' }, document: { code: tipo + '-MUE-SIS-001', version: '1.0', titleEs: 'Titulo ' + tipo }, controlCambios: [], matrizAprobaciones: [], secciones: [] }, extra || {}) });
const ncrDe = (origen, code, ref) => stub('NCR', { trazabilidad: { schemaVersion: '2.0', recibeDe: origen ? [Object.assign({ tipo: origen }, ref || {})] : [], alimentaA: [] }, document: { code: code, version: '1.0', titleEs: 'No conformidades ' + code } });

async function correr(raiz, nombre) {
  let h = null;
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_portada_'));
  try {
    h = await L.abrirConLibro();
    const P = h.page || h.P;
    // la copia de Firmas: se cargan sus tres archivos del motor encima (mismo namespace) para probar tambien esa copia
    if (raiz === 'firmas') {
      const dir = path.join(M.SV, 'suite-revision-firmas', 'static', 'js', 'validation-suite');
      for (const f of ['core/tema-documentos.js', 'core/nombres-documentos.js', 'core/template-base.js', 'core/shared-renderers.js', 'core/document-renderer.js', 'core/book-builder.js']) await P.addScriptTag({ path: path.join(dir, f) });
    }
    await P.addScriptTag({ path: path.join(M.SV, raiz === 'firmas' ? 'suite-revision-firmas/static/js/validation-suite' : 'js/validation-suite', 'templates', 'libro-firmas.js') });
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
    });
    const T = (t) => `[${nombre}] ${t}`;

    // ============ A. NCR por etapa ============
    {
      const r = await P.evaluate(({ ncrs }) => {
        const BB = window.ValidationSuite.bookBuilder;
        const mk = (t, code) => ({ type: t, data: { document: { code: code || t + '-X' }, trazabilidad: t === 'NCR' ? ncrs[code] : undefined } });
        const orden = (tipos) => BB.armarBloques(tipos.map(t => (typeof t === 'string' ? mk(t) : mk('NCR', t.ncr))), []).map(b => ({ n: b.n, titulo: b.def.titulo, docs: b.docs.map(e => (e.doc.type === 'NCR' ? e.doc.data.document.code : e.doc.type)) }));
        const base = ['VP', 'URS', 'DS', 'RA', 'PIQ', 'IIQ', 'POQ', 'IOQ', 'ROQ', 'VSR'];
        const conNcr = (...cods) => base.slice(0, base.length - 1).concat(cods.map(x => ({ ncr: x })), ['VSR']);
        return {
          ds: orden(conNcr('N-DS')), oq: orden(conNcr('N-IOQ')), dos: orden(conNcr('N-DS', 'N-IOQ')), mismo: orden(conNcr('N-IOQ', 'N-IOQ2')),
          sin: orden(conNcr('N-SIN')), fuera: orden(conNcr('N-IPQ')), titulos: BB.BLOQUES_DEF.map(b => b.titulo)
        };
      }, {
        ncrs: {
          'N-DS': { recibeDe: [{ tipo: 'DS' }] }, 'N-IOQ': { recibeDe: [{ tipo: 'IOQ' }] }, 'N-IOQ2': { recibeDe: [{ tipo: 'IOQ' }] },
          'N-SIN': { recibeDe: [] }, 'N-IPQ': { recibeDe: [{ tipo: 'IPQ' }] }
        }
      });
      const bloqueDe = (res, cod) => res.find(b => b.docs.includes(cod));
      const pos = (res, cod) => [].concat(...res.map(b => b.docs)).indexOf(cod);
      c.ok(r.titulos[r.titulos.length - 2] === 'Cierre' && r.titulos.indexOf('Desvíos y cierre') < 0, T('A el bloque 5 se llama «Cierre» (y ya no «Desvíos y cierre»)'));
      c.ok(pos(r.ds, 'N-DS') === pos(r.ds, 'DS') + 1 && bloqueDe(r.ds, 'N-DS') === bloqueDe(r.ds, 'DS') && bloqueDe(r.ds, 'DS').titulo === 'Requisitos, diseño y riesgo', T('A un NCR que nace de una DS va justo despues de la DS y en el bloque de la DS'));
      c.ok(pos(r.oq, 'N-IOQ') === pos(r.oq, 'IOQ') + 1 && bloqueDe(r.oq, 'N-IOQ').titulo === 'Calificación', T('A un NCR que nace de un informe de calificacion (IOQ) va justo despues de ese informe, en Calificacion'));
      c.ok(pos(r.dos, 'N-DS') === pos(r.dos, 'DS') + 1 && pos(r.dos, 'N-IOQ') === pos(r.dos, 'IOQ') + 1 && bloqueDe(r.dos, 'N-DS') !== bloqueDe(r.dos, 'N-IOQ'), T('A dos NCR de origenes distintos: cada uno tras su origen y en su bloque'));
      c.ok(pos(r.mismo, 'N-IOQ') === pos(r.mismo, 'IOQ') + 1 && pos(r.mismo, 'N-IOQ2') === pos(r.mismo, 'IOQ') + 2, T('A dos NCR del mismo origen quedan juntos tras el, en su orden'));
      c.ok(bloqueDe(r.sin, 'N-SIN').titulo === 'Cierre' && pos(r.sin, 'N-SIN') === pos(r.sin, 'VSR') - 1, T('A un NCR sin origen declarado queda en su posicion de siempre (bloque Cierre, antes del VSR)'));
      c.ok(bloqueDe(r.fuera, 'N-IPQ').titulo === 'Cierre', T('A un NCR cuyo origen (IPQ) no esta en el libro queda en su posicion de siempre'));
      c.ok([r.ds, r.oq, r.dos, r.mismo, r.sin, r.fuera].every(res => res.every((b, k) => b.n === k + 1)) && r.ds.every(b => b.docs.length > 0), T('A los bloques siguen numerados sin huecos y ninguno queda vacio'));
    }

    // indice maestro y marcadores del PDF real: el NCR de origen IOQ va tras el IOQ
    {
      const docs = L.documentosDeMuestra(['URS', 'VP', 'PIQ', 'IIQ', 'POQ', 'IOQ', 'ROQ', 'NCR', 'VSR'], ['URS']);
      const res = await P.evaluate(async ({ docs }) => {
        const VS = window.ValidationSuite;
        try {
          let blob = null;
          VS.bookPreview = { openWithDocDef() {}, attachBlob: (b) => { blob = b; } };
          await VS.bookBuilder.generate(docs, { openInline: true, tomo: 1 });
          const dd = window.__ultimo.definicion;
          const idx = VS.bookBuilder.armarBloques(VS.bookBuilder.sortPackageDocs(docs).tomo1, []);
          const filas = [];
          const rec = (n) => { if (!n || typeof n !== 'object') return; if (Array.isArray(n)) return n.forEach(rec); if (n.table && n.table.body && n.table.body[0] && n.table.body[0].some(x => x && x.text === 'Creación')) n.table.body.slice(1).forEach(f => filas.push(String(f[2].text))); ['stack', 'columns'].forEach(k => n[k] && rec(n[k])); };
          rec(dd.content);
          return { ok: true, bytes: Array.from(new Uint8Array(await blob.arrayBuffer())), filas, orden: idx.map(b => b.docs.map(e => e.doc.type)) };
        } catch (e) { return { ok: false, error: String(e && e.message || e) }; }
      }, { docs });
      c.ok(res.ok, T('A se genera un libro con un NCR de origen IOQ') + (res.ok ? '' : ' ' + res.error));
      if (res.ok) {
        const planos = [].concat(...res.orden);
        c.ok(planos.indexOf('NCR') === planos.indexOf('IOQ') + 1, T('A en el orden del libro el NCR va justo despues del IOQ (' + planos.join(' ') + ')'));
        const iNcr = res.filas.findIndex(x => /^NCR/.test(x)), iIoq = res.filas.findIndex(x => /^IOQ/.test(x));
        c.ok(iNcr >= 0 && iNcr === iIoq + 1, T('A el indice maestro lista el NCR justo despues del IOQ (' + res.filas.join(', ') + ')'));
        const pdf = path.join(tmp, 'ncr.pdf'); fs.writeFileSync(pdf, Buffer.from(res.bytes));
        const mk = py(MARCADORES, pdf);
        if (!mk) c.info('AVISO: no hay PyMuPDF; se omite la comprobacion de marcadores');
        else {
          const hijos = mk.filter(x => x[0] === 2).map(x => x[1]);
          const a = hijos.findIndex(x => /^IOQ/.test(x)), b = hijos.findIndex(x => /^NCR/.test(x));
          const pa = mk.filter(x => x[0] === 2)[a], pb = mk.filter(x => x[0] === 2)[b];
          c.ok(a >= 0 && b === a + 1 && pb[2] > pa[2], T('A los marcadores del PDF ponen el NCR justo despues del IOQ y en una pagina posterior'));
        }
      }
    }

    // ============ B / C. tapa, caratula, contratapa; marca blanca ============
    const generar = (opts, conMarca) => P.evaluate(({ docs, opts, conMarca }) => {
      const VS = window.ValidationSuite;
      const ds = conMarca ? docs.map(d => Object.assign({}, d, { data: Object.assign({}, d.data, { _partnerBranding: { name: 'Marca Socia de Muestra', logo: window.VS_LOGO_DATAURL } }) })) : docs;
      const dd = VS.bookBuilder.buildDocDefinition(ds, Object.assign({ tomo: 1, proyecto: { code: 'MUE-SIS-001', systemName: 'Sistema de Muestra', client: 'Cliente de Muestra S. A.' }, compiladoPor: 'Usuario de Muestra' }, opts));
      const fin = dd.content.findIndex(n => n && n.pageBreak === 'after');
      const tapa = dd.content.slice(0, fin + 1);
      const sep = dd.content.findIndex(n => n && n.id === 'book-sep-1');
      const cara = dd.content.slice(sep, dd.content.findIndex((n, i) => i > sep && n && n.pageBreak === 'after') + 1);
      const ifin = dd.content.findIndex(n => n && n.id === 'book-fin');
      const contra = dd.content.slice(ifin);
      const ctl = dd.content.slice(fin + 1, fin + 40);
      const json = (x) => JSON.stringify(x);
      const bg = dd.background(1, { width: 595, height: 842 });
      const K = VS.tema.caratulaLibro;
      const tituloLima = (nodos) => { let ok = false; const rec = (n) => { if (!n || typeof n !== 'object') return; if (Array.isArray(n)) return n.forEach(rec); if (Array.isArray(n.text) && n.text.length > 1 && n.text[n.text.length - 1].color === K.lima && n.text[0].color === K.texto) ok = true; ['stack', 'columns', 'text'].forEach(k => n[k] && rec(n[k])); }; rec(nodos); return ok; };
      return {
        tapa: json(tapa), cara: json(cara), contra: json(contra), control: json(ctl), header: json(dd.header(7, 60)), footer: json(dd.footer(7, 60)), info: json(dd.info),
        bg: json(bg), bgMotivo: bg && bg.stack && bg.stack.some(n => typeof n.svg === 'string') ? bg.stack.find(n => typeof n.svg === 'string').svg : '',
        franja: bg && bg.stack && bg.stack.some(n => n.canvas && n.canvas[0] && n.canvas[0].color === K.lima), fondo: bg && bg.stack && bg.stack[0].canvas[0].color === K.fondo && bg.stack[0].canvas[0].w === 595,
        limaTapa: tituloLima(tapa), limaCara: tituloLima(cara), limaContra: tituloLima(contra), textosTapa: window.__textos(tapa), textosCara: window.__textos(cara), textosContra: window.__textos(contra),
        imgsTapa: (JSON.stringify(tapa).match(/"image":"data:/g) || []).length, K: { fondo: K.fondo, lima: K.lima }
      };
    }, { docs: L.documentosDeMuestra(['URS', 'VP', 'RA', 'AEX'], ['URS', 'VP']), opts, conMarca });

    const drp = await generar({}, false);
    c.ok(drp.fondo && drp.franja && /<svg/.test(drp.bgMotivo) && drp.K.fondo !== '#ffffff' && drp.K.lima.toLowerCase() === '#bfdf37', T('B el fondo es azul oscuro pleno a sangre, con franja lima y un motivo svg'));
    c.ok(drp.limaTapa && drp.limaCara && drp.limaContra, T('B el titulo de la tapa, de la caratula y de la contratapa lleva su ultima palabra en lima'));
    c.ok(drp.textosTapa.some(t => /^Libro de\s*\nValidaci/.test(t) || /Validaci/.test(t)) && drp.textosTapa.includes('DRP') && drp.textosTapa.includes('ASSURANCE'), T('B la tapa lleva DRP / ASSURANCE (marca vectorial) y el titulo Libro de Validacion'));
    c.ok(['MUE-SIS-001', 'Sistema de Muestra', 'Cliente de Muestra S. A.', 'Tomo I — Ciclo de validación'].every(t => drp.textosTapa.includes(t)) && drp.textosTapa.some(t => /^\d{2}\/\d{2}\/\d{4}$/.test(t)), T('B la tapa conserva sistema, codigo, organizacion, contenido y fecha de compilacion'));
    c.ok(drp.textosCara.includes('BLOQUE 1') && drp.textosCara.includes('DOCUMENTOS DE ESTE BLOQUE') && !/No informad/i.test(drp.tapa + drp.cara + drp.contra), T('B la caratula lleva «BLOQUE N», su titulo y la lista; nada dice «No informado»'));
    c.ok(/Proyecto MUE-SIS-001/.test(drp.contra) && /Compilado el/.test(drp.contra), T('B la contratapa conserva proyecto y fecha de compilacion'));
    c.ok(drp.imgsTapa === 0, T('B sin marca de cliente la tapa no lleva imagenes: la marca de DRP es vectorial'));

    const blanca = await generar({ marcaBlanca: true }, false);
    const sinDrp = (j) => !/DRP/i.test(j);
    c.ok(sinDrp(blanca.tapa) && sinDrp(blanca.cara) && sinDrp(blanca.contra), T('C marca blanca: tapa, caratula y contratapa sin «DRP»'));
    c.ok(sinDrp(blanca.header) && sinDrp(blanca.footer) && sinDrp(blanca.control) && sinDrp(blanca.info), T('C marca blanca: encabezado, pie, pagina de control y metadatos del PDF sin «DRP»'));
    c.ok(blanca.imgsTapa === 0 && !/"image":"data:/.test(blanca.header) && !/svg/.test(blanca.tapa.replace(/"svg":"<svg[^"]*"/g, '')) , T('C marca blanca: sin logo en la tapa ni en el encabezado'));
    c.ok(blanca.bgMotivo !== drp.bgMotivo && /circle/.test(blanca.bgMotivo) && !/M100 50 L143/.test(blanca.bgMotivo), T('C marca blanca: el motivo de fondo son anillos concentricos (sin el escudo)'));
    c.ok(/ASSURANCE/.test(drp.tapa) && !/ASSURANCE/.test(blanca.tapa), T('C la version DRP conserva su marca (control)'));
    const conMarca = await generar({ marcaBlanca: true }, true);
    c.ok(conMarca.imgsTapa === 0 && !/MARCA SOCIA DE MUESTRA/i.test(conMarca.tapa + conMarca.header + conMarca.footer) && sinDrp(conMarca.tapa) && !/"image":"data:/.test(conMarca.header + conMarca.tapa + conMarca.cara + conMarca.contra), T('C marca blanca con marca del cliente cargada: tampoco sale el logo ni el nombre del cliente (ningun logo) y nada de DRP'));
    const conNombre = await generar({ marcaBlanca: true, marcaBlancaNombre: 'Marca de Prueba' }, true);
    c.ok(conNombre.textosTapa.includes('MARCA DE PRUEBA') && conNombre.textosCara.includes('MARCA DE PRUEBA') && conNombre.textosContra.includes('MARCA DE PRUEBA') && sinDrp(conNombre.tapa + conNombre.cara + conNombre.contra), T('C marca blanca con nombre: arriba a la izquierda de tapa, caratula y contratapa va solo el nombre, en mayusculas'));
    c.ok(/MARCA DE PRUEBA/.test(conNombre.header) && /Marca de Prueba/.test(conNombre.footer) && sinDrp(conNombre.header + conNombre.footer + conNombre.info), T('C marca blanca con nombre: el encabezado y el pie llevan el nombre en lugar de DRP Assurance'));
    c.ok(!/MARCA DE PRUEBA/.test(blanca.tapa) && blanca.textosTapa.every(t => !/^MARCA/.test(t)), T('C marca blanca sin nombre: no se imprime ningun nombre'));
    c.ok(!/©/.test(blanca.footer) && /Libro de Validaci/.test(blanca.footer) && !/ — Libro/.test(blanca.header), T('C marca blanca sin nombre: el pie no deja el simbolo © suelto ni el encabezado un hueco con guion'));
    const drpCliente = await generar({}, true);
    c.ok(drpCliente.imgsTapa === 1 && /MARCA SOCIA DE MUESTRA/.test(drpCliente.tapa) && /ASSURANCE/.test(drpCliente.tapa), T('C en version DRP, con marca del cliente salen las dos'));

    // ============ D. caratulas con muchos documentos ============
    {
      const r = await P.evaluate(async () => {
        const VS = window.ValidationSuite, T = VS.tema;
        const out = [];
        for (const n of [5, 30, 60, 120, 300]) {
          const lista = []; for (let i = 0; i < n; i++) lista.push({ sigla: i % 7 === 0 ? '' : ['URS', 'FRS', 'IOQ', 'EVRA'][i % 4], texto: 'Documento de muestra numero ' + (i + 1) + (i % 3 === 0 ? ' con un titulo bastante mas largo para probar el ajuste de renglones' : '') });
          const nodos = T.libroCaratula({ id: 'book-sep-1', etiqueta: 'Bloque 4', titulo: 'Planificación y evaluación previa de muestra', descripcion: 'Descripción de ejemplo del bloque, con dos renglones o más para medir la altura que ocupa en la carátula.', rotuloLista: 'Documentos de este bloque', lista: lista });
          const dd = { pageSize: 'A4', pageMargins: T.pagina.margenes, content: nodos.slice(0, -1), tableLayouts: T.layouts, background: (p, tam) => T.paginaAzul({ tam: tam, izquierda: 'X', derecha: 'Y' }) };
          const blob = await new Promise((res, rej) => { try { const r = pdfMake.createPdf(dd).getBlob(res); if (r && r.catch) r.catch(rej); } catch (e) { rej(e); } });
          out.push({ n, bytes: Array.from(new Uint8Array(await blob.arrayBuffer())) });
        }
        return out;
      });
      for (const x of r) {
        const pdf = path.join(tmp, 'car-' + x.n + '.pdf'); fs.writeFileSync(pdf, Buffer.from(x.bytes));
        const info = py(PAGINAS, pdf);
        if (!info) { c.info('AVISO: no hay PyMuPDF; se omite la comprobacion de desborde'); break; }
        const franjaY = info.p[0].h - 44;
        const texto = info.p.map(p => p.t).join('\n');
        c.ok(info.n === 1, T(`D ${x.n} documentos: la caratula es una sola pagina (${info.n})`));
        c.ok(info.p[0].y <= franjaY, T(`D ${x.n} documentos: el texto de la lista termina sobre la franja lima (borde inferior ${Math.round(info.p[0].y)} de ${Math.round(franjaY)})`));
        c.ok(x.n > 60 ? (texto.indexOf('numero ' + x.n) >= 0 || /y \d+ documentos más/.test(texto)) : (texto.match(/Documento de/g) || []).length === x.n, T(x.n > 60 ? `D ${x.n} documentos: estan todos o la lista dice cuantos faltan («y N documentos más»)` : `D ${x.n} documentos: estan todos impresos (el ultimo tambien)`));
      }
    }

    // ============ E. Libro de Firmas sin version ============
    {
      const r = await P.evaluate(async () => {
        const VS = window.ValidationSuite;
        try {
          const wrapped = VS.libroFirmas.wrapSignatureBookAsDoc({ firmantes: [], documentos: [{ tipo: 'URS', sellado: true, fecha_sellado: '2026-09-21', pdf_hash: 'a'.repeat(64), json_hash: 'b'.repeat(64), firmas_revision: [], firmas_aprobacion: [] }] }, { code: 'MUE-SIS-001', systemName: 'Sistema de Muestra', client: 'Cliente de Muestra S. A.', projectId: 'p1' });
          const armado = VS.libroFirmas.armarDocDesdeFirmas({ consultado: true, motivo: '', entries: [] }, { projectId: 'p1', code: 'MUE-SIS-001', systemName: 'S', client: 'C', compiladoPor: 'Usuario de Muestra', version: '9.9', ahora: Date.now(), tipos: ['URS'] });
          const val = VS.validateDocumentJson(wrapped);
          const blob = await VS.renderDocument(wrapped, { download: false });
          const blobB = await VS.renderDocument(wrapped, { download: false, marcaBlanca: true });
          const contenidoArmado = JSON.stringify(VS.armarContenidoDocumento(armado));
          // el capitulo dentro del libro: columna Ver del indice maestro vacia para el Libro de Firmas
          let libro = null; VS.bookPreview = { openWithDocDef() {}, attachBlob: (b) => { libro = b; } };
          await VS.bookBuilder.generate([{ type: 'LIBRO_FIRMAS', data: wrapped }, { type: 'URS', data: { type: 'URS', package: wrapped.package, document: { code: 'URS-X', version: '1.0', titleEs: 'Requisitos' }, controlCambios: [], matrizAprobaciones: [], secciones: [] } }], { openInline: true, tomo: 1 });
          return { ok: true, version: wrapped.document.version, armadoVersion: armado.document.version, ccVersion: armado.controlCambios[0].version, val, bytes: Array.from(new Uint8Array(await blob.arrayBuffer())), bytesB: Array.from(new Uint8Array(await blobB.arrayBuffer())), libro: Array.from(new Uint8Array(await libro.arrayBuffer())), contenidoArmado };
        } catch (e) { return { ok: false, error: String(e && e.stack || e) }; }
      });
      c.ok(r.ok, T('E se arma el Libro de Firmas suelto') + (r.ok ? '' : ' ' + r.error));
      if (r.ok) {
        c.ok(r.version === '' && r.armadoVersion === '' && r.ccVersion === undefined && r.val.ok, T('E el documento del Libro de Firmas no declara version y igual valida (no «v1.0» fijo, ni la del paquete)'));
        const pdf = path.join(tmp, 'lf.pdf'); fs.writeFileSync(pdf, Buffer.from(r.bytes));
        const info = py(PAGINAS, pdf);
        if (!info) c.info('AVISO: no hay PyMuPDF; se omite la lectura del PDF del Libro de Firmas');
        else {
          const todo = info.p.map(p => p.t).join('\n');
          c.ok(info.p[0].t.replace(/\s+/g, '').indexOf('Librode') >= 0 && /Firmas/.test(info.p[0].t) && /Fin del libro de/.test(info.p[info.n - 1].t), T('E el Libro de Firmas suelto abre con su tapa («Libro de Firmas») y cierra con su contratapa'));
          c.ok(!/\bv\d+\.\d+/.test(todo) && !/vv1/.test(todo) && !/Versi[oó]n\s*\n?\s*\d/.test(todo) && !/\bVer\b/.test(todo), T('E el PDF del Libro de Firmas no imprime version en ningun lado (portada, encabezado, pie, control)'));
          c.ok(info.p.slice(1, -1).every(p => /Página \d+ de \d+/.test(p.t)) && !/Página/.test(info.p[0].t) && !/Página/.test(info.p[info.n - 1].t), T('E las hojas interiores llevan su pie con pagina X de N y la tapa y la contratapa no'));
          const b = path.join(tmp, 'lfb.pdf'); fs.writeFileSync(b, Buffer.from(r.bytesB));
          const ib = py(PAGINAS, b);
          c.ok(ib && !/DRP/i.test(ib.p.map(p => p.t).join('\n')), T('E Libro de Firmas suelto en marca blanca: ningun «DRP» impreso'));
          const lb = path.join(tmp, 'lb.pdf'); fs.writeFileSync(lb, Buffer.from(r.libro));
          const il = py(PAGINAS, lb);
          const pagIdx = il && il.p.findIndex(p => /ÍNDICE MAESTRO/.test(p.t));
          c.ok(il && pagIdx >= 0 && !/Libro de Firmas[^\n]*\bv\d/.test(il.p[pagIdx].t), T('E en el indice maestro del libro la fila del Libro de Firmas no lleva version'));
        }
      }
    }
    c.ok(h.m.errores.length === 0, T('sin errores de pagina') + (h.m.errores.length ? ': ' + h.m.errores[0] : ''));
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); c.fallos++; }
  finally {
    if (h && h.m) await h.m.cerrar().catch(() => {});
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (e) { /* nada */ }
  }
}

(async () => {
  await correr('gestor', 'Validacion');
  await correr('firmas', 'Firmas');
  process.exit(c.fin());
})();
