// Correccion 3 — El editor visual no altera el contenido al volcarlo al JSON.
// Carga cada documento de ejemplo del repo en la vista documento, lo vuelca sin tocar nada y compara campo por campo.
// Uso: node SMART_Validation/tests/docs/editor-fidelidad.e2e.cjs
const fs = require('fs'), path = require('path');
const B = require('../defectos/_base_defectos.cjs');
const c = B.contadores('Editor fidelidad');

(async () => {
  const S = await B.levantar();
  let browser;
  try {
    const archivos = fs.readdirSync(B.FIX).filter(f => f.endsWith('.json') && !f.startsWith('people') && !f.startsWith('evidence-iq'));
    const docs = archivos.map(f => ({ f, d: JSON.parse(fs.readFileSync(path.join(B.FIX, f), 'utf8')) })).filter(x => x.d && x.d.type && x.d.secciones);
    const urs = B.fixture('urs-drp-sis-001');
    const id = await B.crearProyecto(S.base, { name: 'Fidelidad', system_name: 'F-1', cliente: 'X', gamp_category: '4' }, [urs]);
    browser = await B.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const pg = await B.abrirClasica(ctx, S.base, id);

    // A) render + serialize de cada ejemplo: debe devolver el mismo contenido
    const resultados = await pg.evaluate((lista) => {
      const diff = (a, b, ruta, out) => {
        if (a === b) return;
        if (a === null || b === null || typeof a !== 'object' || typeof b !== 'object') { out.push(ruta + ': ' + JSON.stringify(a) + ' -> ' + JSON.stringify(b)); return; }
        if (Array.isArray(a) !== Array.isArray(b)) { out.push(ruta + ': tipo distinto'); return; }
        const ks = new Set([...Object.keys(a), ...Object.keys(b)]);
        ks.forEach(k => {
          if (!(k in b)) out.push(ruta + '.' + k + ': SE PIERDE (' + JSON.stringify(a[k]).slice(0, 40) + ')');
          else if (!(k in a)) out.push(ruta + '.' + k + ': SE AGREGA (' + JSON.stringify(b[k]).slice(0, 40) + ')');
          else diff(a[k], b[k], ruta + '.' + k, out);
        });
      };
      const res = {};
      lista.forEach(({ f, d }) => {
        const cont = document.createElement('div');
        document.body.appendChild(cont);
        const dif = [];
        try {
          window.ValidationSuite.visualEditor.render(d, cont);
          const out = window.ValidationSuite.visualEditor.serialize(JSON.parse(JSON.stringify(d)), cont);
          diff(d, JSON.parse(JSON.stringify(out)), '$', dif);
        } catch (e) { dif.push('EXCEPCION ' + e.message + ' ' + String(e.stack).split(String.fromCharCode(10)).slice(1, 3).join(' / ')); }
        cont.remove();
        res[f] = dif;
      });
      return res;
    }, docs);
    const resumen = {};
    docs.forEach(({ f, d }) => {
      const dif = resultados[f];
      c.ok(dif.length === 0, 'A) ' + f + ' (' + d.type + ') vuelca igual' + (dif.length ? ': ' + dif.length + ' diferencias; ej: ' + dif.slice(0, 4).join(' | ') : ''));
      dif.forEach(x => { const k = x.replace(/\$\.secciones\.\d+/g, '$.secciones[n]').replace(/\.(filas|casos|tests|items)\.\d+/g, '.$1[n]').replace(/\.\d+/g, '[n]').replace(/: .*$/, m => /SE PIERDE/.test(m) ? ': SE PIERDE' : /SE AGREGA/.test(m) ? ': SE AGREGA' : ': CAMBIA'); resumen[k] = (resumen[k] || 0) + 1; });
    });
    c.info('Resumen de campos distintos: ' + JSON.stringify(resumen));

    // B) en el editor real: abrir en vista documento y guardar sin tocar nada no cambia el contenido
    for (const tipo of ['urs-drp-sis-001', 'ra-drp-sis-001', 'piq-drp-sis-001', 'poq-drp-sis-001', 'vsr-drp-sis-001']) {
      const orig = B.fixture(tipo);
      const volcado = await pg.evaluate(async (d) => {
        window.openProjectDocEditor && 0;
        const ed = document.getElementById('vsJsonEditor');
        ed.value = JSON.stringify(d, null, 2);
        window.vsSwitchEditMode('visual');
        await new Promise(r => setTimeout(r, 300));
        return window.vsCurrentEditorTextForTest ? null : document.getElementById('vsJsonEditor').value;
      }, orig).catch(() => null);
      // el editor visual se vuelca con vsApplyVisualToJSON/vsCurrentEditorText (interno): se usa el cambio a modo tecnico
      const tecnico = await pg.evaluate(async () => { window.vsSwitchEditMode('json'); await new Promise(r => setTimeout(r, 200)); return document.getElementById('vsJsonEditor').value; });
      let ok = false, det = '';
      try { const out = JSON.parse(tecnico); ok = JSON.stringify(out) === JSON.stringify(orig); det = ok ? '' : 'distinto'; } catch (e) { det = 'JSON invalido'; }
      c.ok(ok, 'B) ' + tipo + ' pasa por vista documento -> modo tecnico sin cambios' + (det ? ' (' + det + ')' : ''));
    }
    // C) editar una sola cosa solo cambia esa cosa; los campos desconocidos sobreviven
    const piq = B.fixture('piq-drp-sis-001');
    piq.secciones.forEach(s => {
      if (s.tipo === 'tabla-info' && s.filas && s.filas[0]) s.filas[0].campoRaro = { x: 1 };
      if (s.tipo === 'texto' && s.bloques && s.bloques[0]) s.bloques[0].campoRaro = 'r';
      if (s.tipo === 'tabla-test-case' && s.tcs && s.tcs[0]) s.tcs[0].campoRaro = [1, 2];
    });
    const r = await pg.evaluate((d) => {
      const cont = document.createElement('div'); document.body.appendChild(cont);
      const V = window.ValidationSuite.visualEditor;
      V.render(d, cont);
      const tc = cont.querySelector('.ve-tc-card [data-field="estado"]'); tc.value = 'PASS';
      const t = cont.querySelector('.ve-doc-title'); t.textContent = 'Titulo nuevo';
      const out = JSON.parse(JSON.stringify(V.serialize(JSON.parse(JSON.stringify(d)), cont)));
      cont.remove();
      return out;
    }, piq);
    const cambios = [];
    const cmp = (a, b, ruta) => {
      if (JSON.stringify(a) === JSON.stringify(b)) return;
      if (a && b && typeof a === 'object' && typeof b === 'object') { new Set([...Object.keys(a), ...Object.keys(b)]).forEach(k => cmp(a[k], b[k], ruta + '.' + k)); return; }
      cambios.push(ruta);
    };
    cmp(piq, r, '$');
    const tcPath = (() => { const i = piq.secciones.findIndex(s => s.tipo === 'tabla-test-case'); return '$.secciones.' + i + '.tcs.0.estado'; })();
    c.ok(cambios.length === 2 && cambios.includes('$.document.titleEs') && cambios.includes(tcPath), 'C) editar titulo y un estado cambia solo eso: ' + JSON.stringify(cambios));
    c.ok(JSON.stringify(r).includes('"campoRaro"') && r.secciones.some(s => s.tcs && s.tcs[0] && JSON.stringify(s.tcs[0].campoRaro) === '[1,2]') &&
      r.secciones.some(s => s.tipo === 'texto' && s.bloques && s.bloques[0].campoRaro === 'r') &&
      r.secciones.some(s => s.tipo === 'tabla-info' && s.filas && s.filas[0].campoRaro && s.filas[0].campoRaro.x === 1), 'C) los campos que el editor no conoce se conservan (fila de tabla-info, bloque de texto, TC)');
    // D) documento real del proyecto abierto en vista documento: sin cambios = sin cambios, y no sale ningun pedido de escritura
    const pg2 = await B.abrirClasica(ctx, S.base, id);
    const pedidos = [];
    pg2.on('request', rq => { if (rq.method() !== 'GET' && rq.url().includes('/api/projects/' + id)) pedidos.push(rq.method()); });
    await pg2.evaluate((cod) => window.openProjectDocEditor(cod), urs.document.code);
    await pg2.waitForFunction((cod) => { const e = document.getElementById('vsJsonEditor'); return e && e.value.includes('"' + cod + '"'); }, urs.document.code, { timeout: 15000 });
    await pg2.evaluate(() => window.vsSwitchEditMode('visual'));
    await B.esperar(600);
    c.ok(await pg2.evaluate(() => window.vsIsDirty()) === false, 'D) URS abierto en vista documento: sin cambios no es "con cambios"');
    await pg2.evaluate(() => window.vsSaveToProject());
    await B.esperar(500);
    c.ok(pedidos.length === 0, 'D) guardar sin tocar nada no escribe en el servidor (' + (pedidos.join(',') || 'ninguno') + ')');
    await pg2.evaluate(() => { const t = document.querySelector('.ve-doc-title'); t.textContent = 'Titulo editado'; });
    c.ok(await pg2.evaluate(() => window.vsIsDirty()) === true, 'D) cambiar el titulo en la vista documento se detecta');
    await pg2.close();
    await pg.close();
  } finally {
    if (browser) await browser.close().catch(() => {});
    const muerto = await S.detener();
    c.ok(muerto, 'servidor de prueba detenido');
  }
  process.exit(c.fin());
})().catch(e => { console.error(e); process.exit(2); });
