// Anexo de evidencias (AEX): la caja "Resultado / Observado" de un caso de prueba.
//   1. Si entra en una hoja, no se parte: "Resultado:" y "Ejecutor:" (primera y ultima linea de la caja) quedan en la misma hoja,
//      para observaciones de distintos largos (la caja cae en distintos lugares de la hoja).
//   2. Si es mas larga que una hoja, no se pierde texto ni quedan hojas en blanco: se parte de forma prolija
//      (toda la observacion esta en el PDF, en orden, y la ultima linea "Ejecutor:" cierra la caja).
// Sin servidor: Chromium sin cabeza con los scripts reales y el fixture ficticio del AEX.
const fs = require('fs');
const os = require('os');
const path = require('path');
const B = require('../defectos/_base_defectos.cjs');
const E = require('./_informe-evidencias-base.cjs');
const M = require('./_motor-pdf.cjs');
const c = B.contadores('aex-caja-resultado');

const palabras = (n, pref) => Array.from({ length: n }, (_, i) => pref + String(i + 1).padStart(4, '0')).join(' ');

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_aexcaja_'));
  let m = null;
  try {
    m = await M.abrir();
    if (!E.pdftotextPoppler()) { c.info('AVISO: no hay pdftotext (poppler); no se puede verificar'); return; }
    const dibujar = async (modificar) => {
      const aex = M.leerFixture('aex-drp-sis-001');
      const reg = aex.secciones.find(s => s.tipo === 'aex-registro-tc');
      modificar(reg);
      const r = await m.dibujar(aex);
      if (!r.ok) return { error: r.error };
      const f = path.join(tmp, 'aex.pdf'); fs.writeFileSync(f, r.buffer);
      return { pags: E.textoPorPagina(f) };
    };

    // 1. observaciones de largos distintos (de 1 a 12 renglones): la caja cae en distintos puntos de la hoja
    for (const paso of [0, 1, 2]) {
      const r = await dibujar((reg) => reg.tests.forEach((t, i) => {
        t.resultado = t.resultado || { estado: 'PASS', ejecutor: 'Ejecutor de prueba', fecha: '01/01/2026', firma: 'EP' };
        t.resultado.criterioObservado = palabras(8 + ((i * 7 + paso * 13) % 14) * 12, 'o' + i + 'x');
      }));
      c.ok(!r.error, `1.${paso + 1} se dibuja sin error` + (r.error ? ': ' + r.error : ''));
      if (r.error) continue;
      const partidas = [];
      let total = 0;
      r.pags.forEach((t, i) => {
        const a = (t.match(/Resultado:/g) || []).length, e = (t.match(/Ejecutor:/g) || []).length;
        total += a;
        if (a !== e) partidas.push(`hoja ${i + 1}: ${a} "Resultado:" y ${e} "Ejecutor:"`);
      });
      c.ok(total === 15, `1.${paso + 1} las 15 cajas estan en el PDF (${total})`);
      c.ok(partidas.length === 0, `1.${paso + 1} ninguna caja se parte entre hojas (${r.pags.length} hojas)` + (partidas.length ? ': ' + partidas.join('; ') : ''));
    }

    // 2. una observacion mas larga que una hoja (unas 1100 palabras)
    const largo = await dibujar((reg) => { reg.tests[1].resultado.criterioObservado = palabras(1100, 'obs'); });
    c.ok(!largo.error, '2 la observacion larga se dibuja sin error' + (largo.error ? ': ' + largo.error : ''));
    if (!largo.error) {
      const todo = largo.pags.join('\n');
      const hallados = new Set(todo.match(/obs\d{4}/g) || []);
      c.ok(hallados.size === 1100, `2 no se pierde texto: ${hallados.size} de 1100 palabras de la observacion estan en el PDF`);
      const orden = (todo.match(/obs\d{4}/g) || []).every((x, i, a) => i === 0 || x > a[i - 1]);
      c.ok(orden, '2 la observacion se lee en orden');
      const enHojas = largo.pags.map((t, i) => ((t.match(/obs\d{4}/g) || []).length ? i + 1 : 0)).filter(Boolean);
      c.ok(enHojas.length >= 2, '2 la caja larga se parte entre hojas (' + enHojas.join(', ') + ')');
      const vacias = largo.pags.map((t, i) => ({ i: i + 1, n: t.replace(/\s+/g, ' ').trim().length })).filter(x => x.n < 120);
      c.ok(vacias.length === 0, '2 ninguna hoja queda en blanco' + (vacias.length ? ' (hojas ' + vacias.map(x => x.i).join(', ') + ')' : ''));
      const iUlt = largo.pags.findIndex(t => /obs1100/.test(t));
      c.ok(iUlt >= 0 && /Ejecutor:/.test(largo.pags[iUlt]), '2 el cierre de la caja ("Ejecutor:") esta en la hoja donde termina la observacion');
    }
    // 3. largos intermedios, en torno al limite de lo que entra en una hoja: nunca se pierde texto
    for (const n of [300, 420, 480, 520, 600]) {
      const r = await dibujar((reg) => { reg.tests[1].resultado.criterioObservado = palabras(n, 'mid'); });
      const hallados = r.pags ? new Set(r.pags.join('\n').match(/mid\d{4}/g) || []).size : -1;
      c.ok(hallados === n, `3 observacion de ${n} palabras: ${hallados} en el PDF`);
    }
    c.ok(m.errores.length === 0, 'sin errores de pagina' + (m.errores.length ? ': ' + m.errores[0] : ''));
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); c.fallos++; }
  finally {
    if (m) await m.cerrar().catch(() => {});
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (e) { /* nada */ }
  }
  process.exit(c.fin());
})();
