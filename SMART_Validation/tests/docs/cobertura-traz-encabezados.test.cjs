// Tres retoques de forma, con el motor real y datos sinteticos:
//   1. TRAZABILIDAD DOCUMENTAL: una entrada «recibeDe» sin items es una tarjeta de una sola linea (sin «0 items», sin [manual]/[auto],
//      sin la raya «—»); con items se dibuja la cantidad («1 ítem», «3 ítems»), la etiqueta y la lista;
//   2. MTR: ningun encabezado de la matriz se parte por la mitad de una palabra («Ejecució/n»);
//   3. tarjetas de cobertura (VSR: statsResumen.cobertura; RIQ/ROQ: kpis.cobertura): numero = porcentaje como siempre; texto = la
//      cuenta real («48 de 48») sin «%»; null = la tarjeta no se dibuja (ni «—»).
const M = require('./_motor-pdf.cjs');
const { paginas } = require('./_pdf-texto.cjs');

let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };

// todos los textos de un arbol pdfMake, en orden
const textos = (arbol) => {
  const out = [];
  (function rec(n) {
    if (Array.isArray(n)) return n.forEach(rec);
    if (!n || typeof n !== 'object') { if (typeof n === 'string') out.push(n); return; }
    if (n.text != null) rec(n.text);
    ['stack', 'columns', 'ul', 'ol'].forEach(k => rec(n[k]));
    if (n.table && n.table.body) n.table.body.forEach(f => f.forEach(rec));
  })(arbol);
  return out;
};

(async () => {
  const m = await M.abrir();
  try {
    // 1: trazabilidad
    {
      const data = { trazabilidad: { schemaVersion: '2.0', recibeDe: [
        { tipo: 'RIQ', code: 'RIQ-X-001', version: '1.0', fechaCongelado: '2026-12-01', items: [], _auto: false },
        { tipo: 'ROQ', code: 'ROQ-X-001', version: '1.0', fechaCongelado: '2026-12-02', items: ['TC-OQ-001'], _auto: true },
        { tipo: 'MTR', code: 'MTR-X-001', version: '2.0', fechaCongelado: '2026-12-03', items: ['URS-001', 'URS-002', 'URS-003'], _auto: false }
      ], alimentaA: [] } };
      const t = await m.page.evaluate((d) => {
        const VS = window.ValidationSuite;
        const nodos = VS.shared.renderTrazabilidadDetallada(d, VS.templateBase);
        const arr = [];
        (function rec(n) { if (Array.isArray(n)) return n.forEach(rec); if (!n || typeof n !== 'object') { if (typeof n === 'string') arr.push(n); return; } if (n.text != null) rec(n.text); ['stack', 'columns'].forEach(k => rec(n[k])); if (n.table) n.table.body.forEach(f => f.forEach(rec)); })(nodos);
        return arr;
      }, data);
      const todo = t.join('|');
      ok(!/0 items|0 ítems/.test(todo), 'sin items no se dibuja «0 items»');
      ok((todo.match(/\[manual\]/g) || []).length === 1 && (todo.match(/\[auto\]/g) || []).length === 1, 'la etiqueta [manual]/[auto] solo aparece en las entradas con items (1 y 1)');
      ok(!t.some(x => x.trim() === '—'), 'sin items no hay renglon con la raya «—»');
      ok(/1 ítem(?!s)/.test(todo) && /3 ítems/.test(todo) && !/\bitems\b/.test(todo), 'con items: «1 ítem» y «3 ítems» (con tilde)');
      ok(t.includes('TC-OQ-001') && t.some(x => x.includes('URS-001, URS-002, URS-003')), 'con items se dibuja la lista como hoy');
    }
    // 2: encabezados del MTR sin palabra partida
    {
      const mtr = M.leerFixture('mtr-drp-sis-001');
      const r = await m.dibujar(mtr);
      ok(r.ok, 'el MTR de prueba se dibuja');
      const pags = paginas(r.buffer);
      const partida = pags.some(p => /Ejecuci[oó]\s*\n\s*n\b/.test(p) || /Ejecuci[oó]\s*$/m.test(p));
      ok(!partida, 'el encabezado «Fecha ejec.» del MTR no parte una palabra');
      const defTexts = await m.page.evaluate(() => { const o = []; (function rec(n) { if (Array.isArray(n)) return n.forEach(rec); if (n && typeof n === 'object') { if (n.table && n.table.widths && n.table.widths.length === 8) o.push(JSON.stringify(n.table.body[0]).includes('Fecha ejec.')); if (n.table) n.table.body.forEach(f => f.forEach(rec)); ['stack', 'columns'].forEach(k => rec(n[k])); } })(window.__ultimo.definicion.content); return o; });
      ok(defTexts.some(Boolean), 'la columna de fecha se llama «Fecha ejec.»');
    }
    // 3: tarjetas de cobertura
    {
      const arm = async (tipoFixture, tocar) => {
        const d = M.leerFixture(tipoFixture);
        tocar(d);
        return m.page.evaluate((dd) => { const a = window.ValidationSuite.armarContenidoDocumento(dd); const o = []; (function rec(n) { if (Array.isArray(n)) return n.forEach(rec); if (!n || typeof n !== 'object') { if (typeof n === 'string') o.push(n); return; } if (n.text != null) rec(n.text); ['stack', 'columns'].forEach(k => rec(n[k])); if (n.table) n.table.body.forEach(f => f.forEach(rec)); })(a); return o; }, d);
      };
      const vsr = (v, rot) => (d) => { const s = d.secciones.find(x => x.tipo === 'vsr-portada-final'); s.statsResumen = Object.assign({ totalDocs: 17, totalTcs: 70, ncsGestionadas: 2 }, { cobertura: v }, rot ? { coberturaRotulo: rot } : {}); };
      let t = await arm('vsr-drp-sis-001', vsr('48 de 48'));
      ok(t.includes('48 de 48') && !t.some(x => /48 de 48\s?%/.test(x)) && !t.includes('48%'), 'VSR: «48 de 48» sale tal cual y sin «%»');
      ok(t.includes('URS en alcance con caso aprobado'), 'VSR: rotulo por defecto «URS en alcance con caso aprobado» con texto');
      t = await arm('vsr-drp-sis-001', vsr('48 de 48', 'Requisitos verificados'));
      ok(t.includes('Requisitos verificados'), 'VSR: coberturaRotulo reemplaza el rotulo');
      t = await arm('vsr-drp-sis-001', vsr(96));
      ok(t.includes('96%') && t.includes('Cobertura URS'), 'VSR: un numero sigue dibujandose como «96%» con el rotulo de hoy');
      const base = (await arm('vsr-drp-sis-001', vsr('48 de 48'))).filter(x => x === '—').length;
      t = await arm('vsr-drp-sis-001', vsr(null));
      ok(!t.includes('Cobertura URS') && !t.includes('URS en alcance con caso aprobado') && t.filter(x => x === '—').length === base, 'VSR: con null la tarjeta no se dibuja (ni rotulo ni «—»)');
      const kp = (v, rot) => (d) => { const s = d.secciones.find(x => x.tipo === 'release-resumen-ejecutivo'); s.kpis = Object.assign({ totalTcsEjecutados: 15, pass: 15, fail: 0, obs: 0, hallazgosAbiertos: 0 }, { cobertura: v }, rot ? { coberturaRotulo: rot } : {}); };
      for (const f of ['riq-drp-sis-001', 'roq-drp-sis-001']) {
        t = await arm(f, kp('15 de 15'));
        ok(t.includes('15 de 15') && !t.some(x => /%/.test(x) && /15 de 15/.test(x)), f.slice(0, 3).toUpperCase() + ': «15 de 15» sin «%»');
        t = await arm(f, kp(100));
        ok(t.includes('100%') && t.includes('Cobertura %'), f.slice(0, 3).toUpperCase() + ': un numero sigue igual («100%», «Cobertura %»)');
        t = await arm(f, kp(null));
        ok(!t.includes('Cobertura %') && !t.includes('Cobertura de requisitos'), f.slice(0, 3).toUpperCase() + ': con null la tarjeta no se dibuja');
      }
    }
  } finally { await m.cerrar(); }
  console.log(fallos ? '\n' + fallos + ' FALLA(S)' : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
