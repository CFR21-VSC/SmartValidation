// Ayudante: arma un Libro de Validacion de MUESTRA con datos SINTETICOS (sin nombres reales de personas, clientes ni proyectos)
// a partir de los fixtures de tests/fixtures, con el mismo motor que la aplicacion (tests/docs/_motor-pdf.cjs).
// Lo usan tests/docs/libro-formato.test.cjs y el generador de la muestra visual. No abre puertos ni toca ninguna base.
const fs = require('fs');
const path = require('path');
const M = require('./_motor-pdf.cjs');

const CUENTA_SINTETICA = [
  ['Emara SRL', 'Cliente de Muestra S. A.'],
  ['DRP-GAMP Categorizador™', 'Sistema de Muestra'],
  ['Sistema de Categorización GAMP 5', 'Sistema de Gestión de Muestra'],
  ['DRP-SIS-001', 'MUE-SIS-001'],
  ['Ana Pérez', 'Persona de Muestra A'],
  ['Carlos Rodríguez', 'Persona de Muestra B'],
  ['Laura Martínez', 'Persona de Muestra C'],
  ['A. Pérez', 'Persona de Muestra A'],
  ['DRP-GAMP Categorizador', 'Sistema de Muestra'],
  ['categorizador.example.com', 'sistema.example.com'],
  ['lmartinez@extexample.com', 'usuario.muestra@ext-example.com'],
  ['lmartinez@ext-example.com', 'usuario.muestra@ext-example.com']
];

// Aplica los reemplazos sinteticos a todo el JSON (sin tocar el fixture en disco).
function sintetico(data) {
  let t = JSON.stringify(data);
  CUENTA_SINTETICA.forEach(([a, b]) => { t = t.split(a).join(b); });
  return JSON.parse(t);
}

const FIXTURES = {
  HLRA: 'hlra-drp-sis-001', VP: 'vp-drp-sis-001', URS: 'urs-drp-sis-001', RA: 'ra-drp-sis-001', IRA: 'ira-drp-sis-001',
  RRM: 'rrm-drp-sis-001', MTR: 'mtr-drp-sis-001', PIQ: 'piq-drp-sis-001', IIQ: 'iiq-drp-sis-001', RIQ: 'riq-drp-sis-001',
  POQ: 'poq-drp-sis-001', IOQ: 'ioq-drp-sis-001', NCR: 'ncr-drp-sis-001', ROQ: 'roq-drp-sis-001', PPQ: 'ppq-drp-sis-001',
  IPQ: 'ipq-drp-sis-001', RPQ: 'rpq-drp-sis-001', VSR: 'vsr-drp-sis-001', AEX: 'aex-drp-sis-001', EVRA: 'evra-planilla-estabilidad'
};

const EPOCH_A = 1790000000;   // 21/09/2026
const EPOCH_B = 1790100000;   // 22/09/2026

/** Firmas selladas sinteticas (revision y aprobacion) para un tipo de documento. */
function firmasSinteticas(tipo, n) {
  return [
    { doc_type: tipo, round_status: 'sealed', phase: 'review', signed_at: EPOCH_A + n * 3600, role_label: 'Revisor', display_name: 'Revisor de Muestra', signature_name: 'Revisor de Muestra', username: 'revisor_m', audit_hash: ('A' + n.toString(16)).padEnd(2, '0').repeat(32).slice(0, 64) },
    { doc_type: tipo, round_status: 'sealed', phase: 'approval', signed_at: EPOCH_B + n * 3600, role_label: 'Aprobador', display_name: 'Aprobador de Muestra', signature_name: 'Aprobador de Muestra', username: 'aprobador_m', audit_hash: ('B' + n.toString(16)).padEnd(2, '0').repeat(32).slice(0, 64) }
  ];
}

/** Documentos del libro de muestra: tipos = lista de tipos a incluir; firmados = tipos con firmas selladas. */
function documentosDeMuestra(tipos, firmados) {
  return tipos.map((t, i) => {
    const data = sintetico(M.leerFixture(FIXTURES[t]));
    if ((firmados || []).includes(t)) data._sealedSigners = firmasSinteticas(t, i);
    return { type: t, data };
  });
}

const DICTAMENES_MUESTRA = {
  consultado: true,
  protocolos: [
    { rotulo: 'PIQ-001 · Calificación de instalación', estado: 'vigente', etiqueta: 'Cumple', por: 'Administrador de Muestra', cuando: EPOCH_B + 7200 },
    { rotulo: 'POQ-001 · Calificación operativa', estado: 'vigente', etiqueta: 'Cumple con observaciones', por: 'Administrador de Muestra', cuando: EPOCH_B + 9000 }
  ]
};

/** Abre el motor y carga book-builder.js con un logo ficticio. Devuelve { m, P }. */
async function abrirConLibro() {
  const m = await M.abrir();
  const P = m.page;
  await P.addScriptTag({ path: path.join(M.SV, 'js', 'validation-suite', 'core', 'book-builder.js') });
  await P.evaluate(() => {
    const cv = document.createElement('canvas'); cv.width = 120; cv.height = 120;
    const g = cv.getContext('2d'); g.fillStyle = '#1e3a5f'; g.fillRect(0, 0, 120, 120); g.fillStyle = '#c8921a'; g.fillRect(30, 30, 60, 60);
    window.ValidationSuite.templateBase.setLogoDataUrl(cv.toDataURL('image/png'));
  });
  return { m, P };
}

/** Genera el libro (dos pasadas, el mismo camino de la aplicacion) y devuelve { buffer, docDef } (docDef = el de la 2da pasada). */
async function generarLibro(P, docs, opts) {
  const r = await P.evaluate(async ({ docs, opts }) => {
    const VS = window.ValidationSuite;
    try {
      let blob = null;
      VS.bookPreview = { openWithDocDef() {}, attachBlob: (b) => { blob = b; } };
      await VS.bookBuilder.generate(docs, Object.assign({ openInline: true }, opts || {}));
      const dd = window.__ultimo && window.__ultimo.definicion;
      const bytes = Array.from(new Uint8Array(await blob.arrayBuffer()));
      return { ok: true, bytes, paginas: window.__ultimo ? window.__ultimo.paginas : null };
    } catch (e) { return { ok: false, error: String(e && e.message || e) }; }
  }, { docs, opts });
  if (!r.ok) throw new Error('no se pudo generar el libro: ' + r.error);
  return { buffer: Buffer.from(r.bytes), paginas: r.paginas };
}

module.exports = { sintetico, documentosDeMuestra, firmasSinteticas, DICTAMENES_MUESTRA, abrirConLibro, generarLibro, FIXTURES };
