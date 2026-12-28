// Marca blanca por proyecto: ningun logo (ni el de DRP ni el del cliente) y, como unica marca, un nombre en texto (o nada).
// Sin servidor ni puertos: Chromium sin cabeza con los scripts reales (los dos juegos: Validacion y la copia de la Suite de Firmas) y
// datos sinteticos.
//   A. libro y documento suelto en marca blanca: por el TEXTO del PDF no aparece «DRP» ni «Assurance» como marca, no hay ninguna imagen
//      (logo) en ninguna pagina y los metadatos no dicen DRP; con y sin nombre; con un logo de cliente cargado tampoco sale;
//   B. las tres formas de activarla (opts, opts.proyecto de Firmas, datos del documento / marca del proyecto del gestor) dan el mismo libro;
//   C. regresion: sin marca blanca (ausente o apagada en cualquiera de esas formas) el libro y el documento quedan IGUALES al camino normal;
//   D. logo interior unificado: en modo normal el encabezado y la portada llevan la marca vectorial nueva (un <svg>, no el raster viejo);
//      un logo propio de la organizacion (configuracion del producto) sigue reemplazandola.
// Requiere PyMuPDF (python -m pip ya instalado en el equipo de desarrollo) para leer el PDF; si falta, avisa y omite esa parte.
const fs = require('fs');
const os = require('os');
const path = require('path');
const cp = require('child_process');
const B = require('../defectos/_base_defectos.cjs');
const L = require('./_muestra-libro.cjs');
const M = require('./_motor-pdf.cjs');
const c = B.contadores('marca-blanca');
// «DRP» o «Assurance» como marca; «Computer Software Assurance» es contenido regulatorio del glosario (no es marca).
const SIN_DRP = /DRP|(?<!Software[ \n])Assurance|\bAlfa\b|\bOmega\b|SMART Validation/i;
// Contenido de los documentos de muestra que menciona «DRP» como dato (no como marca): el formato de un codigo de verificacion y la
// descripcion de la pagina 1 del reporte de un URS. Se quita antes de buscar la marca.
const sinContenido = (t) => t.replace(/logo\s+DRP\s+Assurance/g, '').replace(/DRP-\S*/g, '');
const hayMarca = (t) => SIN_DRP.test(sinContenido(t));
const donde = (t) => { const m = /.{0,40}(DRP|(?<!Software[ \n])Assurance).{0,40}/is.exec(sinContenido(t)); return m ? m[0].replace(/\n/g, ' ') : ''; };

// Donde se imprime la MARCA de un PDF: encabezado y pie de cada pagina, y las paginas enteras de tapa, caratulas, contratapa y portadas
// de documento. El cuerpo de los documentos de muestra puede nombrar a DRP Assurance como DATO del proyecto (no es marca) y no se mira.
const textoDeMarca = (v) => v.t.map((t, i) => {
  if (i === 0 || i === v.n - 1 || /DOCUMENTOS DE ESTE BLOQUE/.test(t)) return t;                    // tapa, contratapa y caratulas: enteras
  if (/Distribución Restringida\s*$/.test(t)) return t.split('Código del Documento')[0] + ' ' + v.z[i];   // portada de un documento: encima de su tabla de datos y el pie
  return v.z[i];                                                                                     // el resto: encabezado y pie
}).join('\n');

const LEER = "import fitz,sys,json;d=fitz.open(sys.argv[1]);print(json.dumps({'n':len(d),'t':[p.get_text() for p in d],'z':[p.get_text(clip=fitz.Rect(0,0,p.rect.width,62))+' '+p.get_text(clip=fitz.Rect(0,p.rect.height-45,p.rect.width,p.rect.height)) for p in d],'img':[len(p.get_images(full=True)) for p in d],'meta':d.metadata}))";
function leer(pdf) {
  const r = cp.spawnSync('python', ['-I', '-c', LEER, pdf], { encoding: 'utf8', maxBuffer: 1 << 28 });
  if (r.status !== 0) return null;
  try { return JSON.parse(r.stdout); } catch (e) { return null; }
}

async function correr(raiz, nombre) {
  let h = null;
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_mb_'));
  const T = (t) => `[${nombre}] ${t}`;
  try {
    h = await L.abrirConLibro();
    const P = h.page || h.P;
    if (raiz === 'firmas') {
      const dir = path.join(M.SV, 'suite-revision-firmas', 'static', 'js', 'validation-suite');
      for (const f of ['core/tema-documentos.js', 'core/nombres-documentos.js', 'core/template-base.js', 'core/shared-renderers.js', 'core/document-renderer.js', 'core/book-builder.js']) await P.addScriptTag({ path: path.join(dir, f) });
    }
    await P.addScriptTag({ path: path.join(M.SV, raiz === 'firmas' ? 'suite-revision-firmas/static/js/validation-suite' : 'js/validation-suite', 'templates', 'libro-firmas.js') });
    const docs = L.documentosDeMuestra(['URS', 'VP', 'RA', 'PIQ', 'NCR'], ['URS']);
    const PROY = { code: 'MUE-SIS-001', systemName: 'Sistema de Muestra', client: 'Cliente de Muestra S. A.' };
    const LOGO_CLIENTE = await P.evaluate(() => window.VS_LOGO_DATAURL);      // un PNG sintetico (cuadrado azul y dorado)

    const libroPdf = (opts, ds) => P.evaluate(async ({ docs, opts }) => {
      const VS = window.ValidationSuite;
      let blob = null;
      VS.bookPreview = { openWithDocDef() {}, attachBlob: (b) => { blob = b; } };
      await VS.bookBuilder.generate(docs, Object.assign({ openInline: true, tomo: 1, compiladoPor: 'Usuario de Muestra' }, opts));
      return { bytes: Array.from(new Uint8Array(await blob.arrayBuffer())) };
    }, { docs: ds || docs, opts });
    // huella de la definicion del libro (sin generar el PDF): contenido, fondo, encabezado, pie y metadatos
    const huella = (opts, ds) => P.evaluate(({ docs, opts }) => {
      const dd = window.ValidationSuite.bookBuilder.buildDocDefinition(docs, Object.assign({ tomo: 1, compiladoPor: 'Usuario de Muestra', _compiladoEn: 1790000000000 }, opts));
      const tam = { width: 595, height: 842 };
      return JSON.stringify([dd.content, dd.background(1, tam), dd.background(3, tam), dd.header(7, 60), dd.footer(7, 60), dd.info]);
    }, { docs: ds || docs, opts });
    const docPdf = (data, opts) => P.evaluate(async ({ data, opts }) => {
      const blob = await window.ValidationSuite.renderDocument(data, Object.assign({ download: false }, opts));
      return Array.from(new Uint8Array(await blob.arrayBuffer()));
    }, { data, opts });
    const ver = (bytes, nom) => { const f = path.join(tmp, nom); fs.writeFileSync(f, Buffer.from(bytes)); if (process.env.MB_DUMP) fs.copyFileSync(f, process.env.MB_DUMP + nom); return leer(f); };
    const conLogoCliente = (ds) => ds.map(d => Object.assign({}, d, { data: Object.assign({}, d.data, { _partnerBranding: { name: 'Cliente Socio de Muestra', logo: LOGO_CLIENTE } }) }));

    // ============ A. por el texto del PDF ============
    for (const [etiqueta, nom] of [['con nombre', 'Laboratorio de Muestra'], ['sin nombre', '']]) {
      const opts = { marcaBlanca: true, marcaBlancaNombre: nom, proyecto: PROY };
      const libro = await libroPdf(opts, conLogoCliente(docs));          // con un logo de cliente cargado: tampoco debe salir
      const v = ver(libro.bytes, 'libro-' + nombre + '-' + etiqueta.replace(' ', '_') + '.pdf');
      if (!v) { c.info('AVISO: no hay PyMuPDF; se omite la lectura del PDF'); break; }
      const texto = textoDeMarca(v);
      c.ok(v.n > 10, T(`A libro en marca blanca (${etiqueta}): se genera (${v.n} paginas)`));
      c.ok(!hayMarca(texto), T(`A libro en marca blanca (${etiqueta}): el texto de marca impreso (tapa, caratulas, contratapa, portadas, encabezados y pies) no dice «DRP» ni «Assurance»`) + (hayMarca(texto) ? ' -> ' + donde(texto) : ''));
      c.ok(v.img.every(n => n === 0), T(`A libro en marca blanca (${etiqueta}): ninguna pagina lleva imagenes (ni el logo de DRP ni el del cliente)`));
      c.ok(!/Cliente Socio de Muestra/i.test(texto), T(`A libro en marca blanca (${etiqueta}): tampoco sale el nombre del cliente socio`));
      c.ok(!hayMarca(JSON.stringify(v.meta)), T(`A libro en marca blanca (${etiqueta}): los metadatos del PDF no dicen DRP`));
      if (nom) {
        c.ok(/L\s*A\s*B\s*O\s*R\s*A\s*T\s*O\s*R\s*I\s*O\s+D\s*E\s+M\s*U\s*E\s*S\s*T\s*R\s*A/.test(v.t[0]) && /LABORATORIO DE MUESTRA/.test(v.t[2]) && /© \d{4} Laboratorio de Muestra/.test(v.t[2]), T('A libro en marca blanca con nombre: va en la tapa (mayusculas espaciadas), el encabezado y el pie'));
      } else {
        c.ok(!/©/.test(v.t[2]) && !/© \d{4}\s*\n/.test(texto), T('A libro en marca blanca sin nombre: el pie no deja un © suelto'));
        c.ok(!/^\s*[—·\-]\s|\s[—·]\s*\n/m.test(v.t[2].split('\n').slice(0, 6).join('\n')), T('A libro en marca blanca sin nombre: el encabezado no deja guiones ni separadores sueltos'));
      }

      const d1 = await docPdf(Object.assign({}, docs[0].data, { _partnerBranding: { name: 'Cliente Socio de Muestra', logo: LOGO_CLIENTE } }), { marcaBlanca: true, marcaBlancaNombre: nom });
      const vd = ver(d1, 'doc.pdf');
      const td = textoDeMarca(vd);
      c.ok(!hayMarca(td) && vd.img.every(n => n === 0) && !/Cliente Socio de Muestra/i.test(td.replace(/Cliente de Muestra S\. A\./g, '')), T(`A documento suelto en marca blanca (${etiqueta}): sin «DRP», sin imagenes y sin el cliente socio`));
      c.ok(nom ? (/LABORATORIO DE MUESTRA/.test(vd.t[0]) && /© \d{4} Laboratorio de Muestra — Documento Controlado/.test(vd.t[0]) && /LABORATORIO DE MUESTRA/.test(vd.t[3]) && /© \d{4} Laboratorio de Muestra/.test(vd.t[3]))
        : (/Documento Controlado — Distribución Restringida/.test(vd.t[0]) && !/©/.test(vd.t[0]) && !/©/.test(vd.t[3])), T(`A documento suelto en marca blanca (${etiqueta}): portada, encabezado y pie ${nom ? 'llevan el nombre' : 'no llevan nombre ni © suelto'}`));
    }

    // Libro de Firmas suelto en marca blanca (tapa y contratapa propias)
    {
      const wrapped = await P.evaluate(() => window.ValidationSuite.libroFirmas.wrapSignatureBookAsDoc({ firmantes: [], documentos: [{ tipo: 'URS', sellado: true, fecha_sellado: '2026-09-21', pdf_hash: 'a'.repeat(64), json_hash: 'b'.repeat(64), firmas_revision: [], firmas_aprobacion: [] }] }, { code: 'MUE-SIS-001', systemName: 'Sistema de Muestra', client: 'Cliente de Muestra S. A.', projectId: 'p1', marcaBlanca: true, marcaBlancaNombre: 'Laboratorio de Muestra' }));
      c.ok(wrapped._marcaBlanca === true && wrapped._marcaBlancaNombre === 'Laboratorio de Muestra', T('A el Libro de Firmas armado desde la identidad del proyecto hereda la marca blanca y su nombre'));
      const v = ver(await docPdf(wrapped, {}), 'lf.pdf');
      if (v) {
        const t = textoDeMarca(v);
        c.ok(!hayMarca(t) && v.img.every(n => n === 0) && /L\s*A\s*B\s*O\s*R\s*A\s*T\s*O\s*R\s*I\s*O/.test(v.t[0]) && /LABORATORIO DE MUESTRA/.test(v.t[v.n - 2] + v.t[v.n - 1]), T('A Libro de Firmas en marca blanca: sin «DRP», sin imagenes, con el nombre en tapa y contratapa'));
      }
    }

    // Nombres de producto (Alfa / Omega) en el texto del libro y del capitulo de firmas: en marca blanca, la forma neutra; sin ella, Omega y Alfa.
    {
      const info = { consultado: true, motivo: '', entries: [{ doc_type: 'URS', phase: 'approval', signed_at: 1790000000, role_label: 'Aprobador', display_name: 'Ana Aprobadora', audit_hash: 'a'.repeat(64) }] };
      const caida = { consultado: false, motivo: 'sin respuesta', entries: [] };
      const cap = (i, mb) => P.evaluate(({ i, mb }) => JSON.stringify(window.ValidationSuite.libroFirmas.armarDocDesdeFirmas(i, { projectId: 'p', code: 'MUE', ahora: 1790000000000, marcaBlanca: mb })), { i, mb });
      for (const i of [info, caida]) {
        const bl = await cap(i, true), nm = await cap(i, false);
        c.ok(!/Omega|Alfa|Suite de Firmas|SMART/.test(bl) && /el sistema de firmas|del sistema de firmas/.test(bl), T('A capitulo de firmas en marca blanca (' + (i.consultado ? 'con firmas' : 'sin firmas') + '): forma neutra, sin Omega ni Alfa'));
        c.ok(/Omega/.test(nm) && !/Suite de Firmas/.test(nm), T('A capitulo de firmas normal (' + (i.consultado ? 'con firmas' : 'sin firmas') + '): nombra a Omega'));
      }
      const defin = (mb) => huella(Object.assign({ proyecto: PROY, firmasInformadas: info }, mb ? { marcaBlanca: true, marcaBlancaNombre: 'Laboratorio de Muestra' } : {}));
      const dbl = await defin(true), dnm = await defin(false);
      c.ok(!/Omega|Alfa|Suite de Firmas|SMART Validation/.test(dbl), T('A definicion del libro en marca blanca (prefacio y registro de firmas): no nombra a Omega ni a Alfa'));
      c.ok(/Omega/.test(dnm) && /Alfa/.test(dnm) && !/Suite de Firmas|suite de validación/.test(dnm), T('A definicion del libro normal: el prefacio y el registro nombran a Omega y a Alfa'));
      c.ok(/"creator":"DRP Assurance — Alfa"/.test(dnm) && /"creator":"Validation Suite"/.test(dbl), T('A metadatos del libro: normal DRP Assurance — Alfa; marca blanca el valor neutro de siempre'));
    }

    // ============ B. tres formas de activarla dan el mismo libro ============
    {
      const ref = (await huella({ marcaBlanca: true, marcaBlancaNombre: 'Laboratorio de Muestra', proyecto: PROY }));
      const porProyecto = (await huella({ proyecto: Object.assign({ marcaBlanca: true, marcaBlancaNombre: 'Laboratorio de Muestra' }, PROY) }));
      const porDatos = (await huella({ proyecto: PROY }, docs.map(d => Object.assign({}, d, { data: Object.assign({}, d.data, { _marcaBlanca: true, _marcaBlancaNombre: 'Laboratorio de Muestra' }) }))));
      const porGestor = (await huella({ proyecto: PROY }, docs.map(d => Object.assign({}, d, { data: Object.assign({}, d.data, { _partnerBranding: { name: 'Cliente de Muestra S. A.', logo: null, marcaBlanca: true, marcaBlancaNombre: 'Laboratorio de Muestra' } }) }))));
      c.ok(ref === porProyecto, T('B activarla con opts.proyecto (asi la entrega la Suite de Firmas) da el mismo libro que con opts'));
      c.ok(ref === porDatos, T('B activarla con _marcaBlanca en los documentos da el mismo libro'));
      c.ok(ref === porGestor, T('B activarla con la marca del proyecto del gestor (_partnerBranding.marcaBlanca, aun sin logo) da el mismo libro'));
    }

    // ============ C. regresion: sin marca blanca todo igual ============
    {
      const base = (await huella({ proyecto: PROY }));
      const apagadas = [
        (await huella({ proyecto: PROY, marcaBlanca: false })),
        (await huella({ proyecto: Object.assign({ marcaBlanca: false, marcaBlancaNombre: 'No Debe Salir' }, PROY) })),
        (await huella({ proyecto: PROY }, docs.map(d => Object.assign({}, d, { data: Object.assign({}, d.data, { _marcaBlanca: false, _marcaBlancaNombre: 'No Debe Salir' }) })))),
        (await huella({ proyecto: PROY }, docs.map(d => Object.assign({}, d, { data: Object.assign({}, d.data, { _marcaBlanca: 'true', _partnerBranding: undefined }) }))))
      ];
      c.ok(apagadas.every(x => x === base) && !/No Debe Salir/.test(base), T('C libro: marca blanca ausente, apagada o con un valor que no es booleano exacto = el libro normal, identico'));
      c.ok(/DRP/.test(base), T('C libro normal: conserva la marca de DRP (control)'));
      const norm = JSON.stringify(await P.evaluate(async (d) => { const r = await window.ValidationSuite.renderDocument(d, { download: false }); return r.size; }, docs[0].data));
      const apag = JSON.stringify(await P.evaluate(async (d) => { const r = await window.ValidationSuite.renderDocument(Object.assign({}, d, { _marcaBlanca: false, _marcaBlancaNombre: 'X' }), { download: false, marcaBlanca: false }); return r.size; }, docs[0].data));
      c.ok(norm === apag, T('C documento suelto: marca blanca apagada = el documento normal (mismo tamaño de PDF)'));
    }

    // ============ D. logo interior unificado ============
    {
      const r = await P.evaluate((docs0) => {
        const VS = window.ValidationSuite, tb = VS.templateBase;
        const d = JSON.parse(JSON.stringify(docs0));
        const cab = tb.buildPageHeader(d, 2, 5), portada = tb.buildCoverPage(d);
        const buscar = (n, f, out) => { out = out || []; if (n == null || typeof n !== 'object') return out; if (Array.isArray(n)) { n.forEach(x => buscar(x, f, out)); return out; } if (f(n)) out.push(n); Object.keys(n).forEach(k => { if (typeof n[k] === 'object') buscar(n[k], f, out); }); return out; };
        const cabSvg = buscar(cab, n => typeof n.svg === 'string'), cabImg = buscar(cab, n => typeof n.image === 'string');
        const porSvg = buscar(portada, n => typeof n.svg === 'string'), porImg = buscar(portada, n => typeof n.image === 'string');
        const color = VS.tema.color.primario;
        // un logo propio de la organizacion (configuracion del producto) reemplaza la marca vectorial
        tb.setLogoDataUrl('data:image/png;base64,AAAA', true);
        const cab2 = tb.buildPageHeader(d, 2, 5);
        const propio = buscar(cab2, n => n.image === 'data:image/png;base64,AAAA').length;
        const propioSvg = buscar(cab2, n => typeof n.svg === 'string').length;
        return { cabSvg: cabSvg.length, cabImg: cabImg.length, porSvg: porSvg.length, porImg: porImg.length, color, svgOk: cabSvg[0] && cabSvg[0].svg.indexOf(color) >= 0 && cabSvg[0].svg.indexOf('fill="#') >= 0, ancho: cabSvg[0] && cabSvg[0].width, propio, propioSvg };
      }, docs[0].data);
      c.ok(r.cabSvg === 1 && r.cabImg === 0 && r.svgOk, T('D encabezado normal: un solo logo, la marca vectorial (svg) en el azul oscuro de la paleta, sin imagen raster'));
      c.ok(r.porSvg === 1 && r.porImg === 0, T('D portada de documento normal: la misma marca vectorial, sin imagen raster'));
      c.ok(r.propio === 1 && r.propioSvg === 0, T('D un logo propio de la organizacion (configuracion del producto) sigue reemplazando a la marca vectorial'));
      const conCliente = await P.evaluate((d0) => {
        const VS = window.ValidationSuite, tb = VS.templateBase; tb.setLogoDataUrl('data:image/png;base64,AAAA');
        const d = JSON.parse(JSON.stringify(d0)); d._partnerBranding = { name: 'Cliente Socio', logo: 'data:image/png;base64,BBBB' };
        const s = JSON.stringify(tb.buildPageHeader(d, 2, 5));
        return { svg: (s.match(/"svg":/g) || []).length, img: (s.match(/"image":"data:image\/png;base64,BBBB"/g) || []).length };
      }, docs[0].data);
      c.ok(conCliente.svg === 1 && conCliente.img === 1, T('D con logo de cliente: sale a la par de la marca vectorial, como siempre'));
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
