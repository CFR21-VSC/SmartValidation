// Borrar un campo en el editor visual: lo que el usuario deja vacio queda vacio en el documento guardado.
// (A) Cajas de ejecucion de TC (resultadoReal, criterioObservado, ejecutor, fechaEjecucion) en varios tipos de documento.
// (B) El mismo borrado en cada clase de campo editable (encabezado, secciones, tablas, listas, firmas...), buscando cada campo por un marcador unico.
// (C) Los tres casos: campo no mostrado (se conserva), mostrado y no tocado (identico), mostrado y vaciado (vacio).
// Uso: node SMART_Validation/tests/docs/editor-borrado-campos.e2e.cjs
const fs = require('fs'), path = require('path');
const B = require('../defectos/_base_defectos.cjs');
const c = B.contadores('Editor borrado de campos');

const CAMPOS_TC = ['resultadoReal', 'criterioObservado', 'ejecutor', 'fechaEjecucion'];

// Documento sintetico con un marcador unico en cada campo editable.
function docSintetico() {
  const gap = { tipo: 'tarjeta-gap', titulo: 'M_gap_t' };
  ['id', 'norma', 'descripcion', 'severidad', 'severidadLabel', 'impacto', 'control', 'aceptacion'].forEach(k => { gap[k] = 'M_gap_' + k; });
  const gapRrm = { tipo: 'tarjeta-gap-rrm' };
  ['id', 'norma', 'requisito', 'descripcion', 'impacto', 'severidad', 'accion'].forEach(k => { gapRrm[k] = 'M_rrm_' + k; });
  return {
    type: 'URS', schemaVersion: 1,
    document: { code: 'M_h_code', version: 'M_h_version', issueDate: 'M_h_issue', status: 'M_h_status', titleEs: 'M_h_title', extras: { Clave: 'M_h_extraV' } },
    package: { systemName: 'M_h_sys', client: 'M_h_client' },
    controlCambios: [{ version: 'M_cc_version', fecha: 'M_cc_fecha', autor: 'M_cc_autor', descripcion: 'M_cc_desc' }],
    matrizAprobaciones: [{ rol: 'M_ma_rol', nombre: 'M_ma_nombre', iniciales: 'M_ma_ini', fecha: 'M_ma_fecha' }],
    secciones: [
      { tipo: 'texto', titulo: 'M_tx_titulo', bloques: [{ subtitulo: 'M_tx_sub', texto: 'M_tx_texto', bullets: ['M_tx_bullet'] }] },
      { tipo: 'lista-incluido-excluido', titulo: 'M_li_titulo', subIncluido: 'M_li_subI', incluido: ['M_li_inc'], subExcluido: 'M_li_subE', excluido: ['M_li_exc'] },
      { tipo: 'tabla', titulo: 'M_tb_titulo', columnas: ['M_tb_col1', 'M_tb_col2'], filas: [['M_tb_c11', 'M_tb_c12'], [{ text: 'M_tb_text' }, { contenido: 'M_tb_contenido' }], [5, 'M_tb_c32'], { subheader: 'M_tb_subheader' }] },
      { tipo: 'tabla', titulo: 'T2', columnas: ['ColA', 'ColB'], filas: [{ ColA: 'M_to_a', ColB: 'M_to_b' }] },
      { tipo: 'tabla-info', titulo: 'M_ti_titulo', filas: [{ campo: 'M_ti_campo', valor: 'M_ti_valor', boldValor: true }] },
      { tipo: 'tabla-info', titulo: 'M_tl_titulo', campos: [{ label: 'M_tl_label', value: 'M_tl_value' }] },
      { tipo: 'subseccion', titulo: 'M_ss_titulo', intro: 'M_ss_intro' },
      { tipo: 'caja-nota', titulo: 'M_cn_titulo', parrafos: ['M_cn_p1', 'M_cn_p2'] },
      { tipo: 'arbol-decision-gamp', titulo: 'M_ar_titulo', intro: 'M_ar_intro', preguntas: [{ pregunta: 'M_ar_preg', respuesta: 'M_ar_resp' }] },
      { tipo: 'caja-resultado', titulo: 'M_cr_titulo', subtitulo: 'M_cr_sub' },
      { tipo: 'tabla-docs-aplicables', titulo: 'M_td_titulo', intro: 'M_td_intro', filas: [{ documento: 'M_td_doc', estado: 'M_td_est', aplicacion: 'M_td_apl' }] },
      gap, gapRrm,
      { tipo: 'tabla-firmas-final', titulo: 'M_tf_titulo', intro: 'M_tf_intro', rolesPlaceholder: ['M_tf_rol1', 'M_tf_rol2'] },
      { tipo: 'vsr-decision-final', titulo: 'M_vs_titulo', decision: 'APROBADO', textoFormal: 'M_vs_texto', validez: 'M_vs_validez' }
    ]
  };
}

(async () => {
  const S = await B.levantar();
  let browser;
  try {
    const archivos = fs.readdirSync(B.FIX).filter(f => f.endsWith('.json') && !f.startsWith('people') && !f.startsWith('evidence-iq'));
    const docs = archivos.map(f => ({ f, d: JSON.parse(fs.readFileSync(path.join(B.FIX, f), 'utf8')) })).filter(x => x.d && x.d.type && x.d.secciones);
    const urs = B.fixture('urs-drp-sis-001');
    const id = await B.crearProyecto(S.base, { name: 'Borrado', system_name: 'B-1', cliente: 'X', gamp_category: '4' }, [urs]);
    browser = await B.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const pg = await B.abrirClasica(ctx, S.base, id);

    // ---------- A) cajas de ejecucion de TC ----------
    const resA = await pg.evaluate(({ lista, CAMPOS }) => {
      const V = window.ValidationSuite.visualEditor;
      const clon = (x) => JSON.parse(JSON.stringify(x));
      const vaciar = (e) => { if (e.tagName === 'INPUT' || e.tagName === 'TEXTAREA') e.value = ''; else e.textContent = ''; };
      const escribir = (e, v) => { if (e.tagName === 'INPUT' || e.tagName === 'TEXTAREA') e.value = v; else e.textContent = v; };
      const diffRutas = (a, b, ruta, out) => {
        if (JSON.stringify(a) === JSON.stringify(b)) return;
        if (a && b && typeof a === 'object' && typeof b === 'object' && Array.isArray(a) === Array.isArray(b)) {
          new Set([...Object.keys(a), ...Object.keys(b)]).forEach(k => diffRutas(a[k], b[k], ruta + '.' + k, out)); return;
        }
        out.push(ruta);
      };
      const salida = [];
      lista.forEach(({ f, d }) => {
        const secIdx = (d.secciones || []).findIndex(s => s.tipo === 'tabla-test-case' && Array.isArray(s.tcs) && s.tcs.length);
        if (secIdx < 0) return;
        const base = clon(d);
        const tcs = base.secciones[secIdx].tcs;
        // PIQ/POQ/PPQ no traen valores de ejecucion: se siembran en el primer TC; los que ya traen valor se respetan.
        const fijados = [];
        CAMPOS.forEach(k => { if (!tcs.some(t => t[k])) { tcs[0][k] = 'M_sembrado_' + k; fijados.push(k); } });
        CAMPOS.forEach(k => {
          const i = tcs.findIndex(t => t[k]);
          const run = (accion) => {
            const cont = document.createElement('div'); document.body.appendChild(cont);
            V.render(base, cont);
            const card = cont.querySelectorAll('.ve-tabla-tc-list .ve-tc-card, .ve-tc-card')[i] || null;
            const tarjetas = cont.querySelectorAll('[data-section-idx="' + secIdx + '"] .ve-tc-card');
            const t = tarjetas[i];
            let out = null, err = null;
            try { accion(t); out = clon(V.serialize(clon(base), cont)); } catch (e) { err = e.message; }
            cont.remove();
            return { out, err, hay: !!t };
          };
          const r = run(t => vaciar(t.querySelector('[data-field="' + k + '"]')));
          const dif = []; if (r.out) diffRutas(base, r.out, '$', dif);
          const ruta = '$.secciones.' + secIdx + '.tcs.' + i + '.' + k;
          const valor = r.out ? r.out.secciones[secIdx].tcs[i][k] : undefined;
          const tieneClave = r.out ? Object.prototype.hasOwnProperty.call(r.out.secciones[secIdx].tcs[i], k) : false;
          // nuevo valor
          const r2 = run(t => escribir(t.querySelector('[data-field="' + k + '"]'), 'NUEVO ' + k));
          const v2 = r2.out ? r2.out.secciones[secIdx].tcs[i][k] : undefined;
          // sin tocar
          const r3 = run(() => {});
          const dif3 = []; if (r3.out) diffRutas(base, r3.out, '$', dif3);
          salida.push({ f, tipo: d.type, k, i, err: r.err || r2.err || r3.err, hay: r.hay, valor, tieneClave, dif, ruta, v2, dif3, sembrado: fijados.includes(k) });
        });
      });
      return salida;
    }, { lista: docs, CAMPOS: CAMPOS_TC });
    const tiposA = new Set(resA.map(x => x.tipo));
    c.info('A) documentos con cajas de ejecucion probados: ' + [...tiposA].join(', '));
    c.ok(tiposA.size >= 2, 'A) al menos dos tipos de documento con cajas de ejecucion (' + [...tiposA].join(',') + ')');
    for (const x of resA) {
      const et = 'A) ' + x.f + ' (' + x.tipo + ') TC#' + x.i + ' ' + x.k + (x.sembrado ? ' [sembrado]' : '');
      c.ok(!x.err && x.hay, et + ': el TC se encuentra en el editor' + (x.err ? ' ERR ' + x.err : ''));
      c.ok(x.tieneClave && x.valor === '', et + ': al vaciarlo queda vacio y conserva la clave (queda ' + JSON.stringify(x.valor) + ')');
      c.ok(x.dif.length === 1 && x.dif[0] === x.ruta, et + ': vaciarlo cambia solo esa ruta (' + x.dif.join(',') + ')');
      c.ok(x.v2 === 'NUEVO ' + x.k, et + ': escribir un valor nuevo lo guarda');
      c.ok(x.dif3.length === 0, et + ': sin tocar queda identico (' + x.dif3.join(',') + ')');
    }

    // ---------- A2) campo ausente: sin tocar no se agrega; si el usuario escribe, se agrega ----------
    const a2 = await pg.evaluate(({ d, CAMPOS }) => {
      const V = window.ValidationSuite.visualEditor;
      const clon = (x) => JSON.parse(JSON.stringify(x));
      const base = clon(d);
      const si = base.secciones.findIndex(s => s.tipo === 'tabla-test-case');
      CAMPOS.forEach(k => { delete base.secciones[si].tcs[0][k]; });
      const cont = document.createElement('div'); document.body.appendChild(cont);
      V.render(base, cont);
      const sin = clon(V.serialize(clon(base), cont)).secciones[si].tcs[0];
      const t0 = cont.querySelectorAll('[data-section-idx="' + si + '"] .ve-tc-card')[0];
      const e = t0.querySelector('[data-field="ejecutor"]'); e.value = 'Ana';
      const con = clon(V.serialize(clon(base), cont)).secciones[si].tcs[0];
      cont.remove();
      return { sin: CAMPOS.map(k => k in sin), con };
    }, { d: B.fixture('piq-drp-sis-001'), CAMPOS: CAMPOS_TC });
    c.ok(a2.sin.every(x => x === false), 'A2) campos que no existian y no se tocaron no se agregan');
    c.ok(a2.con.ejecutor === 'Ana' && !('fechaEjecucion' in a2.con), 'A2) escribir un campo ausente lo agrega y no agrega los demas');

    // ---------- B) borrado en cada clase de campo editable ----------
    const resB = await pg.evaluate((orig) => {
      const V = window.ValidationSuite.visualEditor;
      const clon = (x) => JSON.parse(JSON.stringify(x));
      const marcadores = new Set();
      const rutas = {};
      (function rec(v, ruta) {
        if (typeof v === 'string' && /^M_/.test(v)) { marcadores.add(v); rutas[v] = ruta; }
        else if (v && typeof v === 'object') Object.keys(v).forEach(k => rec(v[k], ruta.concat(Array.isArray(v) ? Number(k) : k)));
      })(orig, []);
      const en = (o, ruta) => ruta.reduce((a, k) => (a === undefined || a === null ? undefined : a[k]), o);
      const res = [];
      marcadores.forEach(m => {
        const cont = document.createElement('div'); document.body.appendChild(cont);
        V.render(orig, cont);
        const ed = Array.from(cont.querySelectorAll('input, textarea, [contenteditable="true"]')).find(e => {
          const v = (e.tagName === 'INPUT' || e.tagName === 'TEXTAREA') ? e.value : e.textContent;
          return v === m;
        });
        let r = { m, ruta: rutas[m], editable: !!ed };
        if (ed) {
          if (ed.tagName === 'INPUT' || ed.tagName === 'TEXTAREA') ed.value = ''; else ed.textContent = '';
          try {
            const out = clon(V.serialize(clon(orig), cont));
            const txt = JSON.stringify(out);
            r.guardado = !txt.includes('"' + m + '"');
            r.otrosIntactos = Array.from(marcadores).filter(x => x !== m).every(x => txt.includes('"' + x + '"'));
            const ruta = rutas[m];
            r.valor = en(out, ruta);
            r.padre = en(out, ruta.slice(0, -1));
            r.claveConservada = r.padre !== undefined && r.padre !== null && Object.prototype.hasOwnProperty.call(r.padre, ruta[ruta.length - 1]);
            r.esElementoDeLista = typeof ruta[ruta.length - 1] === 'number' && ['bullets', 'incluido', 'excluido', 'parrafos', 'rolesPlaceholder'].includes(String(ruta[ruta.length - 2]));
          } catch (e) { r.err = e.message; }
        }
        cont.remove();
        res.push(r);
      });
      return res;
    }, docSintetico());
    let nB = 0;
    for (const r of resB) {
      nB++;
      const et = 'B) ' + r.m.replace(/^M_/, '') + ' [' + r.ruta.join('.') + ']';
      if (!r.editable) { c.info(et + ': no es un campo editable en el editor (se conserva por ser de solo lectura)'); continue; }
      c.ok(!r.err && r.guardado, et + ': vaciarlo se guarda' + (r.err ? ' ERR ' + r.err : ''));
      c.ok(r.otrosIntactos, et + ': no altera ningun otro campo');
      if (r.esElementoDeLista) c.info(et + ': elemento de lista vaciado se quita de la lista (decision de diseno)');
      else c.ok(r.claveConservada && r.valor === '', et + ': queda vacio conservando la clave (queda ' + (r.claveConservada ? JSON.stringify(r.valor) : 'sin clave') + ')');
    }
    c.info('B) campos con marcador revisados: ' + nB);

    // ---------- C) sin tocar nada el documento sintetico queda identico; las filas que se vacian por completo ----------
    const cSin = await pg.evaluate((orig) => {
      const V = window.ValidationSuite.visualEditor;
      const cont = document.createElement('div'); document.body.appendChild(cont);
      V.render(orig, cont);
      const out = V.serialize(JSON.parse(JSON.stringify(orig)), cont);
      cont.remove();
      return JSON.stringify(out) === JSON.stringify(orig);
    }, docSintetico());
    c.ok(cSin, 'C) el documento sintetico completo vuelca identico sin tocar nada');
    await pg.close();
  } finally {
    if (browser) await browser.close().catch(() => {});
    const muerto = await S.detener();
    c.ok(muerto, 'servidor de prueba detenido');
  }
  process.exit(c.fin());
})().catch(e => { console.error(e); process.exit(2); });
