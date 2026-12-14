// Prueba e2e de la conversion de PDF a texto en el navegador (js/lector-pdf.js + pdf.js a demanda, worker Blob, sin eval).
// Servidor aislado sin autenticacion; PDF fabricados en _pdf-prueba.cjs (nada real).
const crypto = require('crypto');
const A = require('./_ayuda-pantallas.cjs');
const P = require('./_pdf-prueba.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const CANARIO = 'CANARIO-ZX81-NO-SALIR';

(async () => {
  const s = await A.arrancar({ auth: false });
  let browser;
  try {
    ok(true, 'servidor aislado arriba en ' + s.port);
    browser = await A.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 } });
    const consola = [], errores = [];
    const abrir = async () => {
      const p = await ctx.newPage();
      p.on('pageerror', (e) => errores.push(String(e)));
      p.on('console', (m) => consola.push(m.type() + ': ' + m.text()));
      await p.goto(s.base + '/index.html', { waitUntil: 'domcontentloaded' });
      await p.waitForFunction(() => window.LectorPdf && window.VS && window.VS.Storage, null, { timeout: 30000 });
      return p;
    };
    // Convierte dentro de la pagina: devuelve la conversion o { codigo } y la cantidad de avances.
    const convertir = (p, buf, nombre, opciones) => p.evaluate(async ({ b64, nombre, opciones }) => {
      const bin = atob(b64), u8 = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
      const file = new File([u8], nombre || 'manual.pdf', { type: 'application/pdf' });
      let avances = 0;
      try {
        const c = await window.LectorPdf.convertir(file, Object.assign({ alAvance: () => { avances++; } }, opciones || {}));
        return { c, avances };
      } catch (e) { return { codigo: e && e.codigo, mensaje: e && e.message, avances }; }
    }, { b64: buf.toString('base64'), nombre, opciones });

    const p = await abrir();
    ok(await p.evaluate(() => window.pdfjsLib === undefined && !document.querySelector('script[src*="pdf.min.js"]')), 'al cargar la página pdf.js no está cargado');
    ok(await p.evaluate(() => Object.keys(window.LectorPdf).sort().join(',')) === 'VERSION_PDFJS,cargarBiblioteca,convertir,mensajeDeConversion', 'API pública de LectorPdf');
    ok(await p.evaluate(() => window.LectorPdf.mensajeDeConversion('no_es_pdf')) === 'El archivo no es un PDF.', 'mensajeDeConversion está exportada');

    // Manual de 14 páginas
    const manual = P.pdfManual({ canario: CANARIO });
    const r = await convertir(p, manual, 'manual-aurora.pdf');
    ok(!r.codigo && r.c && r.c.numPaginas === 14 && r.c.paginas.length === 14, 'el manual tiene 14 páginas' + (r.codigo ? ' (error ' + r.codigo + ')' : ''));
    const c = r.c || { paginas: [], marcadores: [] };
    ok(c.huella === crypto.createHash('sha256').update(manual).digest('hex'), 'la huella coincide con el sha256 calculado en Node');
    ok(c.tamano === manual.length && c.nombre === 'manual-aurora.pdf', 'nombre y tamaño del archivo');
    ok(r.avances === 14, 'alAvance se llamó 14 veces (' + r.avances + ')');
    const lineas = (n) => (c.paginas[n - 1] || { lineas: [] }).lineas;
    ok(lineas(5).some((l) => l.t === '1 Descripción general' && l.h === 16), 'la línea «1 Descripción general» tiene h 16 y conserva el acento');
    ok(lineas(5).some((l) => l.t === 'LIMS Aurora - Manual' && l.h === 9), 'el encabezado tiene h 9');
    ok(lineas(5).some((l) => l.t.includes(CANARIO) && l.h === 10), 'el cuerpo tiene h 10 y conserva el texto');
    ok(lineas(1).some((l) => l.t === 'Manual de usuario LIMS Aurora' && l.h === 20) && lineas(1).some((l) => l.t === 'Versión 4.2'), 'carátula');
    ok(lineas(3).filter((l) => /\.{5} \d+$/.test(l.t)).length === 8, 'el índice tiene 8 líneas con puntos de relleno');
    ok(c.paginas.every((pg, i) => pg.n === i + 1) && c.marcadores.length === 0, 'páginas numeradas desde 1; sin marcadores en el manual simple');
    // cada línea pasa la validación del servidor
    ok(c.paginas.every((pg) => pg.lineas.length <= 1000 && pg.lineas.every((l) => l.t.length > 0 && l.t.length <= 2000 && l.h >= 1 && l.h <= 1000 && Number.isFinite(l.h))), 'las líneas cumplen los límites del servidor');

    const estado = await p.evaluate(() => ({ version: window.pdfjsLib.version, worker: window.pdfjsLib.GlobalWorkerOptions.workerSrc, scripts: document.querySelectorAll('script[src*="pdf.min.js"]').length }));
    ok(estado.version === '3.11.174', 'pdf.js 3.11.174 cargado a demanda');
    ok(String(estado.worker).startsWith('blob:'), 'el worker se carga como Blob');
    const r2 = await convertir(p, P.pdfSinTitulos(), 'sin-titulos.pdf');
    ok(!r2.codigo && r2.c.numPaginas === 12 && r2.c.paginas.every((pg) => pg.lineas.every((l) => l.h === 10)), 'una segunda conversión (12 páginas, solo cuerpo)');
    ok(await p.evaluate(() => document.querySelectorAll('script[src*="pdf.min.js"]').length) === 1, 'un solo script de pdf.js aunque se convierta dos veces');
    ok(await p.evaluate(async () => (await window.LectorPdf.cargarBiblioteca()) === window.pdfjsLib), 'cargarBiblioteca devuelve siempre la misma biblioteca');

    // isEvalSupported: false en cada getDocument
    const opciones = await p.evaluate(async (b64) => {
      const lib = await window.LectorPdf.cargarBiblioteca(), vistas = [];
      // getDocument es un getter no configurable: se envuelve la biblioteca entera (la global que lee convertir)
      window.pdfjsLib = Object.create(lib, { getDocument: { value: function (o) { vistas.push({ isEvalSupported: o.isEvalSupported, disableFontFace: o.disableFontFace, useSystemFonts: o.useSystemFonts }); return lib.getDocument.apply(lib, arguments); } } });
      const bin = atob(b64), u8 = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
      await window.LectorPdf.convertir(new File([u8], 'x.pdf'), {});
      window.pdfjsLib = lib;
      return vistas;
    }, P.pdfSinTitulos().toString('base64'));
    ok(opciones.length === 1 && opciones[0].isEvalSupported === false && opciones[0].disableFontFace === true && opciones[0].useSystemFonts === false, 'getDocument recibe isEvalSupported: false (mitigación de CVE-2024-4367)');

    // Marcadores
    const rm = await convertir(p, P.pdfConMarcadores(), 'con-marcadores.pdf');
    const esperados = [['1 Descripción general', 5], ['2 Requisitos de instalación', 6], ['3 Usuarios y roles', 7], ['4 Interfaces con otros sistemas', 8], ['5 Pruebas de aceptación', 9]];
    ok(!rm.codigo && JSON.stringify(rm.c.marcadores.map((m) => [m.titulo, m.pagina])) === JSON.stringify(esperados), 'cinco marcadores con sus páginas');
    ok(rm.c && rm.c.marcadores.every((m) => m.nivel === 0), 'los marcadores son de nivel 0');

    // Rechazos
    const re = await convertir(p, P.pdfEscaneado(), 'escaneado.pdf');
    ok(re.codigo === 'escaneado', 'un PDF sin texto da «escaneado»');
    const rn = await convertir(p, Buffer.from('PK\x03\x04 no es un pdf', 'latin1'), 'falso.pdf');
    ok(rn.codigo === 'no_es_pdf', 'bytes PK con nombre .pdf dan «no_es_pdf»');
    const rd = await convertir(p, P.pdfDanado(), 'danado.pdf');
    ok(rd.codigo === 'ilegible', 'un PDF dañado (cortado antes del árbol de páginas) da «ilegible» (' + rd.codigo + ')');
    const rt = await convertir(p, manual, 'm.pdf', { limites: { max_car_pagina: 50 } });
    ok(rt.codigo === 'demasiado_texto', 'una página por encima de max_car_pagina da «demasiado_texto»');
    const rp = await convertir(p, manual, 'm.pdf', { limites: { max_paginas: 10 } });
    ok(rp.codigo === 'demasiado_texto', 'más páginas que max_paginas da «demasiado_texto»');
    const rc = await convertir(p, manual, 'm.pdf', { limites: { max_car_total: 100 } });
    ok(rc.codigo === 'demasiado_texto', 'más caracteres que max_car_total da «demasiado_texto»');
    const rg = await convertir(p, manual, 'm.pdf', { maxBytes: 1000 });
    ok(rg.codigo === 'demasiado_grande', 'maxBytes se respeta');
    ok(![re, rn, rd, rt, rp, rc, rg].some((x) => /CANARIO|Aurora|Manual/.test(x.mensaje || '')), 'los errores llevan solo el código, sin texto del PDF');

    // Review Focus 5: demasiado grande sin leer el archivo ni cargar pdf.js (página nueva)
    const q = await abrir();
    const grande = await q.evaluate(async () => {
      const file = new File([new Uint8Array(1)], 'enorme.pdf', { type: 'application/pdf' });
      Object.defineProperty(file, 'size', { value: 50 * 1024 * 1024 + 1 });
      let leyo = false;
      file.arrayBuffer = () => { leyo = true; return Promise.reject(new Error('no debía leerse')); };
      try { await window.LectorPdf.convertir(file, {}); return { codigo: null }; } catch (e) { return { codigo: e.codigo, leyo, lib: typeof window.pdfjsLib, scripts: document.querySelectorAll('script[src*="pdf.min.js"]').length }; }
    });
    ok(grande.codigo === 'demasiado_grande' && grande.leyo === false && grande.lib === 'undefined' && grande.scripts === 0, '50 MB + 1 byte: «demasiado_grande» sin leer el archivo y sin cargar pdf.js');
    const noPdf = await convertir(q, Buffer.from('PK\x03\x04xxxxxxxx', 'latin1'), 'falso.pdf');
    ok(noPdf.codigo === 'no_es_pdf' && await q.evaluate(() => typeof window.pdfjsLib) === 'undefined', '«no_es_pdf» tampoco carga pdf.js');
    await q.close();

    // I1: la tarea de carga se destruye cuando getDocument rechaza; M4: topes del arbol de marcadores (dobles de getDocument)
    // (sin eval: la CSP lo prohibe tambien en la prueba) los dobles se eligen por nombre dentro de la pagina
    const doble = (pagina, tipo, nodos) => pagina.evaluate(async ({ tipo, nodos }) => {
      const lib = await window.LectorPdf.cargarBiblioteca();
      let destruidas = 0;
      const destroy = () => { destruidas++; return Promise.resolve(); };
      const fabrica = {
        password: () => ({ promise: Promise.reject(Object.assign(new Error('x'), { name: 'PasswordException' })), destroy }),
        rechazo: () => ({ promise: Promise.reject(new Error('mal')), destroy }),
        lanza: () => { throw new Error('sincrono'); },
        cjk: () => {
          const pag = { getTextContent: async () => ({ items: [{ str: '\u6F22\u5B57'.repeat(20) + ' abcdefghij', transform: [10, 0, 0, 10, 72, 700], width: 200 }] }), cleanup() {} };
          const doc = { numPages: 1, getPage: async () => pag, getOutline: async () => [], getDestination: async () => null, getPageIndex: async () => 0, destroy: async () => {} };
          return { promise: Promise.resolve(doc), destroy };
        },
        arbol: () => {
          const pag = { getTextContent: async () => ({ items: [{ str: 'Texto de relleno suficiente para la pagina', transform: [10, 0, 0, 10, 72, 700], width: 200 }] }), cleanup() {} };
          const doc = { numPages: 1, getPage: async () => pag, getOutline: async () => nodos, getDestination: async () => null, getPageIndex: async () => 0, destroy: async () => {} };
          return { promise: Promise.resolve(doc), destroy };
        }
      }[tipo];
      window.pdfjsLib = Object.create(lib, { getDocument: { value: function () { return fabrica(); } } });
      const file = new File([new TextEncoder().encode('%PDF-1.4 doble')], 'd.pdf');
      let res;
      try { res = { c: await window.LectorPdf.convertir(file, {}) }; } catch (e) { res = { codigo: e.codigo }; }
      window.pdfjsLib = lib;
      res.destruidas = destruidas;
      return res;
    }, { tipo, nodos });
    const rPass = await doble(p, 'password');
    ok(rPass.codigo === 'protegido' && rPass.destruidas === 1, 'protegido (doble de PasswordException): se destruye la tarea de carga (' + rPass.destruidas + ')');
    const rIleg = await doble(p, 'rechazo');
    ok(rIleg.codigo === 'ilegible' && rIleg.destruidas === 1, 'ilegible por rechazo de getDocument: se destruye la tarea de carga (' + rIleg.destruidas + ')');
    const rCjk = await doble(p, 'cjk');
    ok(rCjk.codigo === 'alfabeto_no_soportado', 'un manual con mas del 20 % de caracteres CJK se rechaza en el navegador (' + rCjk.codigo + ')');
    const rLanza = await doble(p, 'lanza');
    ok(rLanza.codigo === 'ilegible', 'un getDocument que lanza en forma sincrona da «ilegible» (' + rLanza.codigo + ')');
    const arbolGrande = Array.from({ length: 25000 }, (_, i) => ({ title: i === 20500 ? 'Tarde' : (i === 5 ? 'Temprano' : ''), dest: [0], items: [] }));
    const rTope = await doble(p, 'arbol', arbolGrande);
    ok(!rTope.codigo && rTope.c.marcadores.length === 1 && rTope.c.marcadores[0].titulo === 'Temprano', 'el arbol de marcadores se corta a los 20.000 nodos visitados (' + JSON.stringify(rTope.c && rTope.c.marcadores) + ')');
    const rVacio = await doble(p, 'arbol', [{ title: '\u200b\u00ad ', dest: [0] }, { title: '\ufb01n', dest: [0] }]);
    ok(!rVacio.codigo && JSON.stringify(rVacio.c.marcadores.map(m => m.titulo)) === '["fin"]', 'un titulo vacio tras normalizar se descarta y los demas se normalizan');

    // M8: archivo vacio; M6: carga fallida de la biblioteca y reintento
    const r0 = await convertir(p, Buffer.alloc(0), 'vacio.pdf');
    ok(r0.codigo === 'no_es_pdf', 'un archivo de 0 bytes da «no_es_pdf»');
    const w = await abrir();
    let bloquear = 'abortar';
    await w.route('**/lib/pdf.min.js*', (ruta) => bloquear === 'abortar' ? ruta.abort() : bloquear === 'vacio' ? ruta.fulfill({ status: 200, contentType: 'text/javascript', body: '/* sin biblioteca */' }) : ruta.continue());
    const intento = () => w.evaluate(async () => { try { await window.LectorPdf.cargarBiblioteca(); return { ok: true }; } catch (e) { return { codigo: e.codigo, scripts: document.querySelectorAll('script[src*="pdf.min.js"]').length }; } });
    const f1 = await intento();
    ok(f1.codigo === 'biblioteca' && f1.scripts === 0, 'carga abortada: «biblioteca» y sin script residual');
    bloquear = 'vacio';
    const f2 = await intento();
    ok(f2.codigo === 'biblioteca' && f2.scripts === 0, 'el script carga pero no define pdfjsLib: «biblioteca» y se quita el nodo (' + f2.scripts + ')');
    bloquear = 'pasar';
    const f3 = await intento();
    ok(f3.ok === true && await w.evaluate(() => document.querySelectorAll('script[src*="pdf.min.js"]').length) === 1, 'el reintento tras fallar carga la biblioteca y deja un solo script');
    await w.close();

    // Consola y almacenamiento
    ok(!consola.some((m) => /Refused to/.test(m)) && errores.length === 0, 'sin errores de CSP ni de página' + (errores.length ? ' ' + JSON.stringify(errores) : ''));
    ok(!consola.some((m) => m.includes(CANARIO)), 'el canario no aparece en ningún mensaje de consola');
    const guardado = await p.evaluate(() => JSON.stringify(Object.assign({}, localStorage)) + JSON.stringify(Object.assign({}, sessionStorage)));
    ok(!guardado.includes(CANARIO), 'el canario no aparece en localStorage ni sessionStorage');
    ok(!consola.some((m) => /^(warning|error): .*(pdf|font|worker)/i.test(m)), 'pdf.js no escribe avisos en la consola');
  } catch (e) {
    console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    const parado = await s.detener();
    ok(parado, 'servidor detenido (puerto ' + s.port + ' sin escucha)');
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
