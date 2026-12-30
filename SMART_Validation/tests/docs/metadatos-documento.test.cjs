// Metadatos del PDF de un documento suelto: titulo y codigo del documento; autor/creador/productor con la misma regla que el Libro
// (nada de «pdfmake»; en marca blanca, ni «DRP» ni «Alfa»). Tambien: un documento con el codigo igual a la sigla sola y sin
// package.code se dibuja y se valida. Las dos copias del motor (Validacion y Firmas). Chromium sin cabeza, sin servidor; datos inventados.
// Requiere PyMuPDF para leer el PDF.
const fs = require('fs');
const os = require('os');
const path = require('path');
const cp = require('child_process');
const { chromium } = require('../_playwright.cjs');
const M = require('./_motor-pdf.cjs');

let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };

const LEER = "import fitz,sys,json;d=fitz.open(sys.argv[1]);print(json.dumps(d.metadata))";
function metadatos(dir, nombre, buffer) {
  const f = path.join(dir, nombre + '.pdf');
  fs.writeFileSync(f, buffer);
  const r = cp.spawnSync('python', ['-I', '-c', LEER, f], { encoding: 'utf8' });
  if (r.status !== 0) throw new Error('no se pudo leer el PDF (PyMuPDF): ' + String(r.stderr).slice(0, 300));
  return JSON.parse(r.stdout);
}

const documento = (extra) => Object.assign({
  schemaVersion: '1.0', type: 'URS',
  package: { systemName: 'Sistema de Muestra', systemVersion: '1.0', client: 'Cliente de Muestra' },
  document: { code: 'URS', titleEs: 'Requerimientos de Usuario', version: '1.0', status: 'Borrador', processOwner: 'Persona Inventada' },
  controlCambios: [{ version: '1.0', fecha: 'Diciembre 2026', autor: 'usuario.prueba', descripcion: 'Texto libre del control de cambios' }],
  matrizAprobaciones: [], secciones: [],
}, extra || {});

(async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sv-meta-'));
  const m = await M.abrir();
  try {
    const r = await m.dibujar(documento());
    ok(r.ok, 'un documento con codigo «URS» y sin package.code se dibuja' + (r.ok ? '' : ': ' + r.error));
    const x = metadatos(dir, 'normal', r.buffer);
    ok(x.title === 'Requerimientos de Usuario — URS', 'titulo = titulo y codigo del documento (' + x.title + ')');
    ok(x.author === 'DRP Assurance — Alfa' && x.creator === 'DRP Assurance — Alfa', 'autor y creador como en el Libro');
    ok(x.producer === 'DRP Assurance', 'productor como en el Libro (' + x.producer + ')');
    ok(!/pdfmake/i.test(JSON.stringify(x)), 'ningun metadato dice pdfmake');
    ok(!/Persona|usuario\.prueba|libre|\bIA\b|agente|modelo|Claude/i.test(JSON.stringify(x)), 'sin nombres, texto libre ni menciones de IA');
    ok(!x.subject && !x.keywords, 'sin asunto ni palabras clave');

    const rb = await m.dibujar(documento({ _marcaBlanca: true, _marcaBlancaNombre: 'Marca Inventada', document: { code: 'URS-SIS-9', titleEs: 'Requerimientos de Usuario', version: '1.0' } }));
    const y = metadatos(dir, 'blanca', rb.buffer);
    ok(y.title === 'Requerimientos de Usuario — URS-SIS-9', 'marca blanca: titulo con codigo (' + y.title + ')');
    ok(y.author === 'Validation Suite' && y.creator === 'Validation Suite' && y.producer === 'Validation Suite', 'marca blanca: autoria neutra');
    ok(!/DRP|Alfa|pdfmake/i.test(JSON.stringify(y)), 'marca blanca: ni DRP ni Alfa ni pdfmake');

    const v = await m.page.evaluate((d) => window.ValidationSuite.validateDocumentJson(d), documento());
    ok(v.ok, 'la validacion no exige package.code si el documento trae codigo ' + JSON.stringify(v.errors || []));
    const sin = await m.page.evaluate((d) => window.ValidationSuite.validateDocumentJson(d), documento({ document: { titleEs: 'x', version: '1.0' } }));
    ok(!sin.ok && sin.errors.indexOf('Falta package.code') >= 0, 'sin ningun codigo se sigue pidiendo package.code');
    ok(m.errores.length === 0, 'sin errores de pagina ' + m.errores.join(' | '));
  } finally {
    await m.cerrar();
    fs.rmSync(dir, { recursive: true, force: true });
  }
  process.exit(fallos ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
