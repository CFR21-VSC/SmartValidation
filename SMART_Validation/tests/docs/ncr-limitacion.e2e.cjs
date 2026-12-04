// NCR: casilla "limitacion aceptada" con justificacion y control compensatorio (por hallazgo).
// Servidor y proyecto aislados (tests/defectos/_base_defectos.cjs); un solo navegador. Comprueba:
//   A. el editor visual del NCR muestra la casilla por hallazgo y la vuelca al JSON (con justificacion y control);
//   B. un hallazgo que no se toca queda exactamente igual (no aparecen campos nuevos);
//   C. el validador exige la justificacion cuando la limitacion esta aceptada (y que sea verdadero/falso);
//   D. el PDF del NCR muestra la limitacion aceptada con su justificacion y el control, y avisa si falta la justificacion;
//   E. el PDF no interpreta como marcado el texto del usuario (se ve literal).
// Uso: node SMART_Validation/tests/docs/ncr-limitacion.e2e.cjs
const B = require('../defectos/_base_defectos.cjs');
const c = B.contadores('ncr-limitacion');

(async () => {
  const S = await B.levantar();
  let browser;
  try {
    const urs = B.fixture('urs-drp-sis-001');
    const ncr = B.fixture('ncr-drp-sis-001');
    const id = await B.crearProyecto(S.base, { name: 'Proyecto NCR', system_name: 'NCR-1', cliente: 'X', gamp_category: '4' }, [urs]);
    browser = await B.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const pg = await B.abrirClasica(ctx, S.base, id);

    const r = await pg.evaluate(async (ncr) => {
      const VS = window.ValidationSuite;
      const out = {};
      const copia = () => JSON.parse(JSON.stringify(ncr));
      const secReg = (d) => d.secciones.find(s => s.tipo === 'ncr-registro-hallazgos');
      // A/B: render, tocar solo el primer hallazgo, volcar
      const cont = document.createElement('div'); document.body.appendChild(cont);
      VS.visualEditor.render(copia(), cont);
      const cards = cont.querySelectorAll('[data-ncr-lim-idx]');
      out.nCards = cards.length;
      out.nHallazgos = secReg(ncr).hallazgos.length;
      const sinTocar = VS.visualEditor.serialize(copia(), cont);
      out.sinTocarIgual = JSON.stringify(sinTocar) === JSON.stringify(ncr);
      const c0 = cards[0];
      const chk = c0.querySelector('[data-ncr-lim="si"]');
      chk.checked = true; chk.dispatchEvent(new Event('change'));
      out.camposVisibles = c0.querySelector('textarea').parentElement.style.display === 'block';
      c0.querySelector('[data-ncr-lim="justificacion"]').value = '  El proveedor no lo corrige en esta version.  ';
      c0.querySelector('[data-ncr-lim="control"]').value = 'Revision manual en cada reporte.';
      const tocado = VS.visualEditor.serialize(copia(), cont);
      const h = secReg(tocado).hallazgos;
      out.h0 = h[0];
      out.h1Igual = JSON.stringify(h[1]) === JSON.stringify(secReg(ncr).hallazgos[1]);
      // desmarcar en un NCR que ya tenia la limitacion: queda en falso y sin justificacion
      cont.remove();
      const cont2 = document.createElement('div'); document.body.appendChild(cont2);
      const conLim = copia(); Object.assign(secReg(conLim).hallazgos[0], { limitacionAceptada: true, justificacionLimitacion: 'x', controlCompensatorio: 'y' });
      VS.visualEditor.render(conLim, cont2);
      const igual = VS.visualEditor.serialize(JSON.parse(JSON.stringify(conLim)), cont2);
      out.conLimIgual = JSON.stringify(igual) === JSON.stringify(conLim);
      const chk2 = cont2.querySelector('[data-ncr-lim-idx="0"] [data-ncr-lim="si"]');
      chk2.checked = false; chk2.dispatchEvent(new Event('change'));
      out.destildado = secReg(VS.visualEditor.serialize(JSON.parse(JSON.stringify(conLim)), cont2)).hallazgos[0];
      cont2.remove();
      // C: validador
      const v = (hz) => { const d = copia(); secReg(d).hallazgos[0] = Object.assign(secReg(d).hallazgos[0], hz); return VS.validateDocument(d).errors.map(e => e.msg); };
      out.vSin = v({ limitacionAceptada: true });
      out.vEspacios = v({ limitacionAceptada: true, justificacionLimitacion: '   ' });
      out.vOk = v({ limitacionAceptada: true, justificacionLimitacion: 'Se acepta.' });
      out.vTexto = v({ limitacionAceptada: 'si', justificacionLimitacion: 'x' });
      out.vNo = v({});
      // D/E: PDF
      const capturas = [];
      const orig = pdfMake.createPdf.bind(pdfMake);
      pdfMake.createPdf = function (dd) { capturas.push(JSON.stringify(dd.content)); return orig(dd); };
      const pdfDe = async (hz) => { const d = copia(); Object.assign(secReg(d).hallazgos[0], hz); capturas.length = 0; await VS.renderDocument(d, { download: false }); return capturas[0] || ''; };
      out.pdfCon = await pdfDe({ limitacionAceptada: true, justificacionLimitacion: 'Justificacion de prueba <b>no negrita</b>', controlCompensatorio: 'Control de prueba' });
      out.pdfSinJust = await pdfDe({ limitacionAceptada: true });
      out.pdfNada = await pdfDe({});
      return out;
    }, ncr);

    c.ok(r.nCards === r.nHallazgos && r.nCards > 0, 'A) hay una casilla por hallazgo (' + r.nCards + ' de ' + r.nHallazgos + ')');
    c.ok(r.sinTocarIgual, 'B) volcar sin tocar nada devuelve el NCR idéntico');
    c.ok(r.camposVisibles, 'A) al marcar la casilla aparecen los campos de justificación y control');
    c.ok(r.h0.limitacionAceptada === true && r.h0.justificacionLimitacion === 'El proveedor no lo corrige en esta version.' && r.h0.controlCompensatorio === 'Revision manual en cada reporte.', 'A) el volcado trae limitacionAceptada, justificación (recortada) y control: ' + JSON.stringify(r.h0));
    c.ok(r.h1Igual, 'B) el otro hallazgo no cambia');
    c.ok(r.conLimIgual, 'B) un NCR que ya tenía la limitación se vuelca idéntico sin tocarlo');
    c.ok(r.destildado.limitacionAceptada === false && !('justificacionLimitacion' in r.destildado) && !('controlCompensatorio' in r.destildado), 'A) al destildar queda en falso y sin justificación: ' + JSON.stringify(r.destildado));
    const tiene = (arr, re) => arr.some(m => re.test(m));
    c.ok(tiene(r.vSin, /justificacionLimitacion/), 'C) limitacionAceptada sin justificación: el validador da error');
    c.ok(tiene(r.vEspacios, /justificacionLimitacion/), 'C) justificación de solo espacios: error');
    c.ok(!tiene(r.vOk, /Limitaci|limitacion/i), 'C) con justificación no hay error de limitación');
    c.ok(tiene(r.vTexto, /verdadero o falso/), 'C) limitacionAceptada que no es verdadero/falso: error');
    c.ok(!tiene(r.vNo, /Limitaci|limitacion/i), 'C) un NCR sin la casilla (los de hoy) no genera errores nuevos');
    c.ok(/Limitaciones aceptadas/.test(r.pdfCon) && /Justificacion de prueba/.test(r.pdfCon) && /Control de prueba/.test(r.pdfCon), 'D) el PDF del NCR muestra la limitación, su justificación y el control');
    c.ok(r.pdfCon.includes('<b>no negrita</b>'), 'E) el texto con marcado se muestra literal en el PDF');
    c.ok(/SIN JUSTIFICAR/.test(r.pdfSinJust), 'D) sin justificación el PDF lo dice');
    c.ok(!/Limitaciones aceptadas/.test(r.pdfNada), 'D) un NCR sin limitaciones no agrega el bloque');
    await pg.close();
  } finally {
    if (browser) await browser.close().catch(() => {});
    const muerto = await S.detener();
    c.ok(muerto, 'servidor de prueba detenido');
  }
  process.exit(c.fin());
})().catch(e => { console.error(e); process.exit(2); });
