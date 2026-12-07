// Paso 4: el Libro de Validacion arma cada documento con el MISMO camino que la exportacion individual (renderDocument + tema).
// Sin servidor ni puertos: Chromium sin cabeza con los scripts reales y fixtures ficticios. Comprueba:
//   A. el arbol de un documento dentro del Libro coincide con el de la exportacion individual (URS, RA, VP, VSR, NCR),
//      incluso con firmas selladas (_sealedSigners) y con flechas (la sustitucion de glifos es la misma);
//   B. el clon de arboles: ningun nodo del Libro es un objeto del documento original ni aparece dos veces en el arbol
//      (pdfMake muta los nodos), y armar el Libro dos veces no modifica los documentos;
//   C. marca de agua por estado: igual que la individual cuando todos los documentos comparten estado; ninguna si difieren
//      o si hay un proyecto activo (como la individual);
//   D. Libro completo en dos pasadas: la tabla de contenidos coincide con la pagina real de cada capitulo y de cada
//      seccion preliminar, "Pagina X de N" global y consecutiva, registro maestro de firmas con las firmas del fixture;
//   E. la fuente (book-builder.js) ya no arma portada/control/trazabilidad por su cuenta.
const fs = require('fs');
const os = require('os');
const path = require('path');
const B = require('../defectos/_base_defectos.cjs');
const E = require('./_informe-evidencias-base.cjs');
const M = require('./_motor-pdf.cjs');
const c = B.contadores('libro-mismo-camino');

const FIRMANTES = [
  { doc_type: 'URS', round_status: 'sealed', phase: 'approval', signed_at: 1790000000, role_label: 'Aprobador', display_name: 'Usuario de prueba A', username: 'prueba_a', audit_hash: 'ABCDEF0123456789'.repeat(4) },
  { doc_type: 'URS', round_status: 'sealed', phase: 'approval', signed_at: 1790000100, role_label: 'Revisor', display_name: 'Usuario de prueba B', signature_name: 'U. B.', username: 'prueba_b', json_hash: 'FEDCBA9876543210'.repeat(4) }
];

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_libro_'));
  let m = null;
  try {
    m = await M.abrir();
    const P = m.page;
    await P.addScriptTag({ path: path.join(M.SV, 'js', 'validation-suite', 'core', 'book-builder.js') });
    await P.evaluate(() => {
      const cv = document.createElement('canvas'); cv.width = 40; cv.height = 40;
      const g = cv.getContext('2d'); g.fillStyle = '#1e3a5f'; g.fillRect(0, 0, 40, 40);
      window.ValidationSuite.templateBase.setLogoDataUrl(cv.toDataURL('image/png'));
      // Serializacion con funciones (el layout lleva funciones): se compara su texto.
      window.__ser = (v) => JSON.stringify(v, (k, x) => typeof x === 'function' ? 'fn:' + x.toString() : x);
      // Captura la definicion que recibe pdfMake ANTES de que la mute (la individual).
      const orig = pdfMake.createPdf.bind(pdfMake);
      window.__capturas = [];
      pdfMake.createPdf = function (dd) { window.__capturas.push({ ser: window.__ser(dd.content), wm: dd.watermark ? window.__ser(dd.watermark) : null }); return orig(dd); };
    });

    const fx = (n) => M.leerFixture(n);
    // firma sellada vigente (la que informa la Suite de Firmas): el registro maestro del Libro lee _sealedSigners / firmas-horizontales
    const firmaSellada = { doc_type: 'URS', round_status: 'sealed', phase: 'approval', signed_at: 1790000000, role_label: 'Aprobador', display_name: 'Usuario de prueba C', username: 'prueba_c', audit_hash: 'ABCDEF0123456789'.repeat(4) };
    const conFirmas = (d) => { const x = JSON.parse(JSON.stringify(d)); x._sealedSigners = [firmaSellada]; return x; };
    const conFlechas = (d) => { const x = JSON.parse(JSON.stringify(d)); x.document.titleEs = (x.document.titleEs || 'Documento') + ' (A → B ↔ C)'; return x; };
    const casos = [
      ['urs', fx('urs-drp-sis-001')],
      ['ra', fx('ra-drp-sis-001')],
      ['vp', fx('vp-drp-sis-001')],
      ['vsr', fx('vsr-drp-sis-001')],
      ['ncr', fx('ncr-drp-sis-001')],
      ['urs + firmas selladas', Object.assign(JSON.parse(JSON.stringify(fx('urs-drp-sis-001'))), { _sealedSigners: FIRMANTES })],
      ['urs con flechas', conFlechas(fx('urs-drp-sis-001'))]
    ];

    // ---------- A. mismo arbol ----------
    for (const [nombre, data] of casos) {
      const r = await P.evaluate(async (d) => {
        try {
          window.__capturas.length = 0;
          await window.ValidationSuite.renderDocument(JSON.parse(JSON.stringify(d)), { download: false });
          const indiv = window.__capturas[0].ser;
          const VS = window.ValidationSuite;
          const dd = VS.bookBuilder.buildDocDefinition([{ type: d.type, data: JSON.parse(JSON.stringify(d)) }], { tomo: 1 });
          const i = dd.content.findIndex(n => n && n.id === 'book-doc-0');
          // sin divisor: el documento abre con su propia portada (su primer bloque lleva el ancla); luego el salto de pagina final del capitulo
          const j = dd.content.findIndex(n => n && n.id === 'book-fin') - 1;
          const trozo = dd.content.slice(i, j);
          const n0 = Object.assign({}, trozo[0]); delete n0.id; delete n0.headlineLevel; trozo[0] = n0;
          const libro = window.__ser(trozo);
          return { ok: true, igual: indiv === libro, ni: indiv.length, nl: libro.length, indiv, libro };
        } catch (e) { return { ok: false, error: String(e && e.message || e) }; }
      }, data);
      c.ok(r.ok, `A ${nombre}: se arma en el Libro` + (r.ok ? '' : ' (' + r.error + ')'));
      if (!r.ok) continue;
      let dif = '';
      if (!r.igual) { let k = 0; while (k < r.indiv.length && r.indiv[k] === r.libro[k]) k++; dif = ` (difieren desde el caracter ${k}: individual "${r.indiv.slice(k, k + 70)}" / libro "${r.libro.slice(k, k + 70)}")`; }
      c.ok(r.igual, `A ${nombre}: arbol del documento en el Libro = arbol de la exportacion individual (${r.ni} / ${r.nl} caracteres)${dif}`);
    }
    const hayFlecha = await P.evaluate((d) => {
      const VS = window.ValidationSuite;
      const dd = VS.bookBuilder.buildDocDefinition([{ type: d.type, data: JSON.parse(JSON.stringify(d)) }], { tomo: 1 });
      const i = dd.content.findIndex(n => n && n.id === 'book-doc-0');
      const seg = JSON.stringify(dd.content.slice(i, dd.content.findIndex(n => n && n.id === 'book-fin') - 1));
      return { flecha: /[→↔]/.test(seg), ascii: seg.includes('A -> B <-> C') };
    }, casos[6][1]);
    c.ok(!hayFlecha.flecha && hayFlecha.ascii, 'A flechas: en el Libro salen como "->" y "<->" (sin el cuadrito), igual que en la individual');

    // ---------- B. clon de arboles ----------
    const clon = await P.evaluate((datos) => {
      const VS = window.ValidationSuite;
      const docs = datos.map(d => ({ type: d.type, data: JSON.parse(JSON.stringify(d)) }));
      const antes = JSON.stringify(docs);
      const dd1 = VS.bookBuilder.buildDocDefinition(docs, { tomo: 1 });
      const dd2 = VS.bookBuilder.buildDocDefinition(docs, { tomo: 1 });
      const despues = JSON.stringify(docs);
      // objetos del documento original
      const originales = new Set();
      const rec0 = (n) => { if (n && typeof n === 'object') { if (originales.has(n)) return; originales.add(n); Object.keys(n).forEach(k => rec0(n[k])); } };
      docs.forEach(d => rec0(d.data));
      // nodos del Libro: compartidos con el documento o repetidos
      const vistos = new Set(); const compartidos = []; const repetidos = [];
      const rec = (n, ruta) => {
        if (n === null || typeof n !== 'object') return;
        if (originales.has(n)) compartidos.push(ruta);
        if (vistos.has(n)) { repetidos.push(ruta); return; }
        vistos.add(n);
        Object.keys(n).forEach(k => rec(n[k], ruta + '/' + k));
      };
      const i0 = dd1.content.findIndex(n => n && n.id === 'book-doc-0');
      rec(dd1.content.slice(i0), 'c');
      // dos armados no comparten ningun nodo
      const set1 = new Set(); const rec1 = (n) => { if (n && typeof n === 'object') { if (set1.has(n)) return; set1.add(n); Object.keys(n).forEach(k => rec1(n[k])); } };
      rec1(dd1.content);
      let entre = 0; const rec2 = (n) => { if (n && typeof n === 'object') { if (set1.has(n)) entre++; Object.keys(n).forEach(k => rec2(n[k])); } };
      rec2(dd2.content);
      return { igual: antes === despues, compartidos: compartidos.slice(0, 3), nComp: compartidos.length, repetidos: repetidos.slice(0, 3), nRep: repetidos.length, entre };
    }, [casos[0][1], casos[1][1], casos[2][1]]);
    c.ok(clon.igual, 'B armar el Libro no modifica los documentos');
    c.ok(clon.nComp === 0, `B ningun nodo del Libro es un objeto del documento original (${clon.nComp})` + (clon.nComp ? ': ' + clon.compartidos.join(', ') : ''));
    c.ok(clon.nRep === 0, `B ningun nodo aparece dos veces en el arbol de los capitulos (${clon.nRep})` + (clon.nRep ? ': ' + clon.repetidos.join(', ') : ''));
    c.ok(clon.entre === 0, `B dos armados del Libro no comparten ningun nodo (${clon.entre})`);

    // ---------- C. marca de agua por estado ----------
    const wm = await P.evaluate(async (datos) => {
      const VS = window.ValidationSuite;
      const con = (d, estado) => { const x = JSON.parse(JSON.stringify(d)); x.document.status = estado; return { type: x.type, data: x }; };
      const indiv = async (d) => { window.__capturas.length = 0; await VS.renderDocument(JSON.parse(JSON.stringify(d.data)), { download: false }); return window.__capturas[0].wm; };
      const libro = (docs) => { const dd = VS.bookBuilder.buildDocDefinition(docs, { tomo: 1 }); return dd.watermark ? window.__ser(dd.watermark) : null; };
      const aprob = datos.map(d => con(d, 'Aprobado'));
      const rev = datos.map(d => con(d, 'En revision'));
      const mixto = [con(datos[0], 'Aprobado'), con(datos[1], 'En revision')];
      const borr = datos.map(d => con(d, 'Borrador'));
      return {
        aprobIndiv: await indiv(aprob[0]), aprobLibro: libro(aprob),
        revIndiv: await indiv(rev[0]), revLibro: libro(rev),
        mixto: libro(mixto), borr: libro(borr)
      };
    }, [casos[0][1], casos[1][1], casos[2][1]]);
    // La marca del Libro es la misma de la individual (texto, tamano, angulo, opacidad) salvo el color: va en el azul del libro para que
    // no se vea sobre la tapa, las caratulas y la contratapa (pdfMake la dibuja en todas las paginas).
    const sinColor = (j) => { const o = JSON.parse(j); const col = o.color; delete o.color; return [JSON.stringify(o), col]; };
    const aprobL = wm.aprobLibro && sinColor(wm.aprobLibro), aprobI = wm.aprobIndiv && sinColor(wm.aprobIndiv);
    const revL = wm.revLibro && sinColor(wm.revLibro), revI = wm.revIndiv && sinColor(wm.revIndiv);
    c.ok(wm.aprobIndiv && wm.aprobIndiv.includes('APROBADO') && aprobL && aprobL[0] === aprobI[0] && aprobL[1] === '#203b4f', 'C todos aprobados: el Libro lleva la misma marca de agua APROBADO que la individual (en el azul del libro)');
    c.ok(wm.revIndiv && wm.revIndiv.includes('REVISI') && revL && revL[0] === revI[0] && revL[1] === '#203b4f', 'C todos en revision: el Libro lleva la misma marca EN REVISION que la individual (en el azul del libro)');
    c.ok(wm.mixto === null, 'C estados distintos: el Libro no lleva marca de agua global');
    c.ok(wm.borr === null, 'C borradores: sin marca de agua');
    const wmProy = await P.evaluate(async (d) => {
      const VS = window.ValidationSuite;
      VS.projects = { getActiveId: () => 'PRY-FICTICIO' };
      try {
        const dd = VS.bookBuilder.buildDocDefinition([{ type: d.type, data: JSON.parse(JSON.stringify(d)) }], { tomo: 1 });
        return dd.watermark ? 'con marca' : null;
      } finally { delete VS.projects; }
    }, casos[0][1]);
    c.ok(wmProy === null, 'C con proyecto activo el Libro no lleva marca de estado (igual que la individual)');

    // ---------- C2. glifos que la fuente no cubre (flechas) tambien en lo propio del Libro ----------
    const glifos = await P.evaluate((d) => {
      const VS = window.ValidationSuite;
      const dd = VS.bookBuilder.buildDocDefinition([{ type: d.type, data: JSON.parse(JSON.stringify(d)) }], { tomo: 1 });
      const todo = JSON.stringify(dd.content) + JSON.stringify(dd.footer(7, 60)) + JSON.stringify(dd.header(7, 60));
      return (todo.match(/[\u2191\u2192\u2194]/g) || []).length;
    }, casos[0][1]);
    c.ok(glifos === 0, 'C2 el Libro (preliminares, encabezado y pie) no lleva flechas que la fuente no dibuja (' + glifos + ')');

    // ---------- D. Libro completo (dos pasadas) ----------
    const docsLibro = [
      { type: 'URS', data: conFirmas(fx('urs-drp-sis-001')) },
      { type: 'RA', data: fx('ra-drp-sis-001') },
      { type: 'VP', data: fx('vp-drp-sis-001') },
      { type: 'AEX', data: fx('aex-drp-sis-001') }
    ];
    const pdfPath = path.join(tmp, 'libro.pdf');
    const gen = await P.evaluate(async (docs) => {
      const VS = window.ValidationSuite;
      try {
        VS.bookPreview = { openWithDocDef: () => {}, attachBlob: (blob) => { window.__blobLibro = blob; } };
        await VS.bookBuilder.generate(docs, { openInline: true, coverCliente: 'Cliente de prueba' });
        const bytes = Array.from(new Uint8Array(await window.__blobLibro.arrayBuffer()));
        return { ok: true, bytes };
      } catch (e) { return { ok: false, error: String(e && e.message || e) }; }
    }, docsLibro);
    c.ok(gen.ok, 'D el Libro completo se genera' + (gen.ok ? '' : ' (' + gen.error + ')'));
    if (gen.ok) {
      fs.writeFileSync(pdfPath, Buffer.from(gen.bytes));
      const pags = E.textoPorPagina(pdfPath);
      if (!pags) { c.info('AVISO: no hay pdftotext (poppler); se omiten las comprobaciones por texto'); }
      else {
        const n = pags.length;
        c.info('Libro: ' + n + ' paginas');
        // numeracion global: "Pagina X de N" en cada pagina salvo la portada, X consecutivo
        let malas = [];
        for (let p = 2; p <= n; p++) {
          if ((/B ?L ?O ?Q ?U ?E\s+\d/.test(pags[p - 1].slice(0, 400)) && !/P[aá]gina \d+ de/.test(pags[p - 1])) || /Compilado el \d{2}/.test(pags[p - 1])) continue;   // caratulas y contratapa: azules, sin pie
          const mm = /P[aá]gina (\d+) de (\d+)/.exec(pags[p - 1]);
          if (!mm || +mm[1] !== p || +mm[2] !== n) malas.push(p + ':' + (mm ? mm[0] : 'sin numero'));
        }
        c.ok(malas.length === 0, `D numeracion global "Pagina X de ${n}" consecutiva en todas las hojas (menos la tapa, las caratulas de bloque y la contratapa)` + (malas.length ? ': ' + malas.slice(0, 4).join(', ') : ''));
        // TOC: pagina real de cada capitulo y de cada preliminar
        const iToc = pags.findIndex(t => /TABLA DE CONTENIDOS/.test(t));
        c.ok(iToc >= 0, 'D existe la tabla de contenidos (pagina ' + (iToc + 1) + ')');
        const tocTexto = iToc >= 0 ? pags[iToc] : '';
        const numeroEnToc = (re) => { const l = tocTexto.split('\n').find(x => re.test(x)); const mm = l && /(\d+)\s*$/.exec(l.trim()); return mm ? +mm[1] : null; };
        const paginaDe = (re, desde) => { for (let p = (desde || 1); p <= n; p++) if (re.test(pags[p - 1])) return p; return null; };
        // sin hoja divisoria: el capitulo empieza en la portada del propio documento (tiene "Codigo de Inventario" y el codigo del documento)
        const capitulos = ['VP', 'URS', 'RA', 'AEX'].map(t => [t, new RegExp('(?=[\\s\\S]*C.digo de Inventario)(?=[\\s\\S]*\\b' + t + '-DRP-SIS-001\\b)')]);
        for (const [tipo, re] of capitulos) {
          const real = paginaDe(re, iToc + 1);
          const enToc = numeroEnToc(new RegExp('\\b' + tipo + ' [\\u2014-] '));
          c.ok(real != null && enToc === real, `D TOC: capitulo ${tipo} figura en la pagina ${enToc} y empieza en la ${real}`);
        }
        const prelims = [['Tapa del libro', 1], ['Control de cambios y aprobaciones del libro', paginaDe(/CONTROL DE CAMBIOS/)], ['Prefacio', paginaDe(/PREFACIO/)], ['Glosario de T', paginaDe(/GLOSARIO/)], ['Marco Regulatorio', paginaDe(/MARCO REGULATORIO/)], ['ndice Maestro', paginaDe(/[ÍI]NDICE MAESTRO\s*$/m, iToc + 1)], ['Registro Maestro de Firmas', paginaDe(/REGISTRO MAESTRO DE FIRMAS/, iToc + 1)]];
        for (const [rotulo, real] of prelims) {
          const enToc = numeroEnToc(new RegExp(rotulo));
          c.ok(real != null && enToc === real, `D TOC: "${rotulo}" figura en la pagina ${enToc} y esta en la ${real}`);
        }
        // registro maestro de firmas con la firma del fixture
        const iReg = paginaDe(/REGISTRO MAESTRO DE FIRMAS/, iToc + 1);
        c.ok(iReg != null && /Usuario de prueba C/.test(pags[iReg - 1]) && /Total: 1 firma/.test(pags[iReg - 1]), 'D registro maestro de firmas: lista la firma del documento (pagina ' + iReg + ')');
        // Marca de agua del Libro: todos aprobados => APROBADO en las hojas (no se puede leer como texto: se verifica en la definicion)
      }
    }
    const wmLibro = await P.evaluate((docs) => { const dd = window.ValidationSuite.bookBuilder.buildDocDefinition(docs, {}); return dd.watermark ? dd.watermark.text : null; }, docsLibro);
    c.ok(wmLibro === 'APROBADO', 'D el Libro de documentos aprobados lleva la marca APROBADO (' + wmLibro + ')');
    c.ok(m.errores.length === 0, 'sin errores de pagina' + (m.errores.length ? ': ' + m.errores[0] : ''));

    // ---------- E. el constructor del Libro ya no duplica el armado ----------
    const src = fs.readFileSync(path.join(M.SV, 'js', 'validation-suite', 'core', 'book-builder.js'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');
    c.ok(!/renderTrazabilidadDetallada|\.buildCoverPage\(/.test(src) && (src.match(/buildControlAndApprovalsPage/g) || []).length === 0, 'E book-builder.js no arma la portada ni la trazabilidad de los documentos por su cuenta (la tapa y la pagina 2 son del propio libro, sin version ni autor inventados)');
    c.ok(/armarContenidoDocumento/.test(src), 'E book-builder.js usa el armado comun (armarContenidoDocumento)');
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); c.fallos++; }
  finally {
    if (m) await m.cerrar().catch(() => {});
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (e) { /* nada */ }
  }
  process.exit(c.fin());
})();
