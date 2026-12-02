// Task 10 — Editor: guardar, borrar, chips y enviar a Firmas.
// Servidor y proyecto aislados (tests/defectos/_base_defectos.cjs). Nunca toca el servidor real.
// Uso: node SMART_Validation/tests/docs/editor.e2e.cjs
const B = require('../defectos/_base_defectos.cjs');
const c = B.contadores('Editor Task 10');

(async () => {
  const S = await B.levantar();
  let browser;
  try {
    const urs = B.fixture('urs-drp-sis-001'), ra = B.fixture('ra-drp-sis-001'), piq = B.fixture('piq-drp-sis-001');
    const urs2 = JSON.parse(JSON.stringify(urs)); urs2.document.code = 'URS-DRP-SIS-002';
    const piq2 = JSON.parse(JSON.stringify(piq)); piq2.document.code = piq.document.code + '-B';
    const id = await B.crearProyecto(S.base, { name: 'Proyecto Editor', system_name: 'ED-1', cliente: 'X', gamp_category: '4' }, [urs, urs2, ra, piq, piq2]);
    const COD = urs.document.code, COD2 = urs2.document.code;
    browser = await B.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const api = (p, init) => fetch(S.base + '/api/projects/' + id + p, init).then(async r => ({ status: r.status, json: await r.json().catch(() => null) }));
    const srvDoc = async (code) => (await api('/documents/URS?code=' + encodeURIComponent(code))).json;

    // Pagina nueva con avisos, pedidos de escritura y dialogos nativos registrados
    async function nueva() {
      const pg = await B.abrirClasica(ctx, S.base, id);
      const st = { pedidos: [], nativos: [] };
      pg.on('request', rq => { if (rq.method() !== 'GET' && rq.url().includes('/api/projects/' + id)) st.pedidos.push(rq.method() + ' ' + new URL(rq.url()).pathname.replace('/api/projects/' + id, '') + new URL(rq.url()).search); });
      pg.on('dialog', d => { st.nativos.push(d.message().slice(0, 80)); d.accept().catch(() => {}); });
      await pg.evaluate(() => { window.__avisos = []; const o = window.showNotification; window.showNotification = function (m) { window.__avisos.push(String(m)); return o && o.apply(this, arguments); }; });
      st.avisos = () => pg.evaluate(() => window.__avisos.slice());
      return { pg, st };
    }
    async function abrirDoc(pg, code) {
      await pg.evaluate((cod) => window.openProjectDocEditor(cod), code);
      await pg.waitForFunction((cod) => { const e = document.getElementById('vsJsonEditor'); return e && e.value.includes('"' + cod + '"'); }, code, { timeout: 15000 });
      await pg.evaluate(() => window.vsSwitchEditMode('json'));
    }
    const editarTitulo = (pg, m) => pg.evaluate((t) => { const e = document.getElementById('vsJsonEditor'); const d = JSON.parse(e.value); d.document.titleEs = t; e.value = JSON.stringify(d, null, 2); e.dispatchEvent(new Event('input', { bubbles: true })); }, m);
    const editarCodigo = (pg, m) => pg.evaluate((t) => { const e = document.getElementById('vsJsonEditor'); const d = JSON.parse(e.value); d.document.code = t; e.value = JSON.stringify(d, null, 2); e.dispatchEvent(new Event('input', { bubbles: true })); }, m);
    const tituloEditor = (pg) => pg.evaluate(() => JSON.parse(document.getElementById('vsJsonEditor').value).document.titleEs);
    const tituloEntrada = (pg, code) => pg.evaluate((cod) => { const e = window.packageDocs.find(d => d.code === cod); return e && e.data.document.titleEs; }, code);
    const guardar = (pg) => pg.evaluate(() => window.vsSaveToProject());
    const hayAviso = async (st, txt) => (await st.avisos()).some(a => a.includes(txt));
    const RUTA_URS = '**/api/projects/*/documents/URS?*';

    // (a) sin cambios: ningun pedido de escritura y aviso
    {
      const { pg, st } = await nueva();
      await abrirDoc(pg, COD);
      await guardar(pg);
      await B.esperar(500);
      c.ok(st.pedidos.length === 0, '(a) sin cambios no hay pedidos de escritura (' + (st.pedidos.join(', ') || 'ninguno') + ')');
      c.ok(await hayAviso(st, 'No hay cambios'), '(a) aviso "No hay cambios para guardar": ' + JSON.stringify(await st.avisos()));
      await pg.close();
    }

    // (b) conflicto cancelado: dialogo propio, el editor conserva el titulo, el servidor no cambia
    {
      const { pg, st } = await nueva();
      const antes = (await srvDoc(COD)).document.content.document.titleEs;
      await pg.route(RUTA_URS, rt => rt.request().method() === 'PUT'
        ? rt.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ ok: false, reason: 'conflict', error: 'x', current_rev: 99 }) })
        : rt.continue());
      await abrirDoc(pg, COD);
      await editarTitulo(pg, 'TITULO-CONFLICTO');
      const p = guardar(pg);
      await pg.waitForSelector('.drp-dialog-docs', { timeout: 10000 });
      c.ok(await pg.evaluate(() => /Otra persona guard/.test(document.querySelector('.drp-dialog-docs').textContent)), '(b) aparece la ventana de conflicto con "Otra persona guardó"');
      c.ok(st.nativos.length === 0, '(b) no se usa un dialogo nativo');
      await pg.evaluate(() => Array.from(document.querySelectorAll('.drp-dialog-docs button')).find(b => b.textContent === 'Decidir después').click());
      const r = await p;
      c.ok(r === false, '(b) guardar devuelve false al decidir despues');
      c.ok(await tituloEditor(pg) === 'TITULO-CONFLICTO', '(b) el editor conserva el titulo escrito');
      c.ok((await srvDoc(COD)).document.content.document.titleEs === antes, '(b) el servidor no cambio');
      c.ok(await tituloEntrada(pg, COD) === 'TITULO-CONFLICTO', '(b) lo escrito queda en la copia local, marcado en conflicto (no se pierde)');
      await pg.unroute(RUTA_URS);
      await pg.close();
    }

    // (c) conflicto aceptado: reintenta con expectedRev = current_rev y el servidor queda con el titulo
    {
      const { pg, st } = await nueva();
      const rev = (await srvDoc(COD)).document.rev;
      const cuerpos = []; let primero = true;
      await pg.route(RUTA_URS, rt => {
        const rq = rt.request();
        if (rq.method() !== 'PUT') return rt.continue();
        const buf = rq.postDataBuffer(); const raw = buf ? ((rq.headers()['content-encoding'] === 'gzip') ? require('zlib').gunzipSync(buf) : buf) : Buffer.from('{}');
        cuerpos.push(JSON.parse(raw.toString('utf8')));
        if (primero) { primero = false; return rt.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ ok: false, reason: 'conflict', error: 'x', current_rev: rev }) }); }
        return rt.continue();
      });
      await abrirDoc(pg, COD);
      await editarTitulo(pg, 'TITULO-ACEPTADO');
      const p = guardar(pg);
      await pg.waitForSelector('.drp-dialog-docs', { timeout: 10000 });
      await pg.evaluate(() => Array.from(document.querySelectorAll('.drp-dialog-docs button')).find(b => b.textContent === 'Guardar la mía encima').click());
      await pg.waitForSelector('#drpDialogOk', { timeout: 10000 });
      await pg.evaluate(() => document.getElementById('drpDialogOk').click());
      const r = await p;
      c.ok(r === true, '(c) guardar devuelve true al guardar encima');
      c.ok(cuerpos.length === 2 && cuerpos[1].expectedRev === rev, '(c) el segundo PUT lleva expectedRev = current_rev (' + JSON.stringify(cuerpos.map(x => x.expectedRev)) + ', rev ' + rev + ')');
      c.ok((await srvDoc(COD)).document.content.document.titleEs === 'TITULO-ACEPTADO', '(c) el servidor tiene el titulo');
      c.ok(await hayAviso(st, 'Documento guardado en el servidor'), '(c) aviso de exito');
      await pg.unroute(RUTA_URS);
      await pg.close();
    }

    // (d) documento aprobado: aviso, lo escrito se conserva en la entrada local (bloqueado), el texto sigue en el editor
    {
      const { pg, st } = await nueva();
      await pg.route(RUTA_URS, rt => rt.request().method() === 'PUT'
        ? rt.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ ok: false, reason: 'aprobado', error: 'texto del servidor' }) })
        : rt.continue());
      await abrirDoc(pg, COD);
      const antes = await tituloEntrada(pg, COD);
      await editarTitulo(pg, 'TITULO-APROBADO');
      await guardar(pg);
      c.ok(await hayAviso(st, 'aprobado y sellado en la Suite de Firmas'), '(d) aviso "aprobado en la Suite de Firmas": ' + JSON.stringify(await st.avisos()));
      c.ok(await tituloEntrada(pg, COD) === 'TITULO-APROBADO' && antes !== 'TITULO-APROBADO', '(d) lo escrito queda en la copia local (bloqueado, en la lista de no guardados), no se pierde');
      c.ok(await tituloEditor(pg) === 'TITULO-APROBADO', '(d) el editor conserva lo escrito');
      await pg.unroute(RUTA_URS);
      await pg.close();
    }

    // (e) codigo ya usado: aviso, nada cambia
    {
      const { pg, st } = await nueva();
      await abrirDoc(pg, COD);
      await editarCodigo(pg, COD2);
      await guardar(pg);
      c.ok(await hayAviso(st, 'ya lo usa otro documento'), '(e) aviso de codigo en uso: ' + JSON.stringify(await st.avisos()));
      c.ok(await pg.evaluate((cod) => window.packageDocs.some(d => d.code === cod), COD), '(e) la entrada local sigue con su codigo');
      c.ok(await pg.evaluate((cod) => window.VS.Docs.pending(window.packageDocs).some(x => x.code === cod && x.state === 'blocked' && x.reason === 'code_taken'), COD), '(e) lo escrito queda en la lista de no guardados, bloqueado por codigo en uso');
      // se descarta lo escrito (se vuelve a la version del servidor) para no arrastrarlo a los casos siguientes
      await pg.evaluate(async (cod) => { const e = window.packageDocs.find(d => d.code === cod); await window.VS.Docs.adoptServer(window.vsActiveProjectId ? window.vsActiveProjectId() : window.ValidationSuite.projects.getActiveId(), e); await window.saveToStorage(); }, COD);
      await B.esperar(1800);
      const a = await srvDoc(COD), b = await srvDoc(COD2);
      c.ok(a && a.ok && b && b.ok && a.document.content.document.code === COD && b.document.content.document.code === COD2, '(e) el servidor conserva ambos documentos');
      await pg.close();
    }

    // (e2) renombrar a un codigo libre: se renombra la fila, no se crea otra
    {
      const { pg } = await nueva();
      const antes = (await api('/documents')).json.documents.length;
      await abrirDoc(pg, COD2);
      await editarCodigo(pg, 'URS-DRP-SIS-003');
      const r = await guardar(pg);
      const lista = (await api('/documents')).json.documents;
      c.ok(r === true && lista.length === antes, '(e2) renombrar no crea una segunda fila (' + antes + ' -> ' + lista.length + ')');
      c.ok(lista.some(d => d.code === 'URS-DRP-SIS-003') && !lista.some(d => d.code === COD2), '(e2) el servidor tiene el codigo nuevo y no el viejo');
      c.ok(await pg.evaluate(() => window.packageDocs.some(d => d.code === 'URS-DRP-SIS-003') && !window.packageDocs.some(d => d.code === 'URS-DRP-SIS-002')), '(e2) la entrada local apunta al codigo nuevo');
      await pg.close();
    }

    // (g) chips: sin documentos del tipo, plantilla vacia; con documento, el documento; con cambios, confirma
    {
      const { pg } = await nueva();
      await pg.evaluate(() => { [...document.querySelectorAll('.sp-doc-chip')].find(x => x.textContent.trim() === 'HLRA').click(); });
      await pg.waitForFunction(() => /plantilla/i.test(document.getElementById('vsContextBadge').textContent), null, { timeout: 10000 });
      c.ok(await pg.evaluate(() => /Editando plantilla vac/.test(document.getElementById('vsContextBadge').textContent)), '(g) chip HLRA sin HLRA en el proyecto abre la plantilla vacia');
      await pg.close();
    }
    {
      const { pg } = await nueva();
      await pg.evaluate(() => { [...document.querySelectorAll('.sp-doc-chip')].find(x => x.textContent.trim() === 'URS').click(); });
      await pg.waitForFunction(() => /Editando del proyecto/.test(document.getElementById('vsContextBadge').textContent), null, { timeout: 10000 });
      const meta = await pg.evaluate(() => document.getElementById('vsContextBadge').textContent.replace(/\s+/g, ' '));
      c.ok(/Abierto desde el acceso directo URS\. La plantilla vac/.test(meta), '(g) el indicador dice que se abrio desde el acceso directo: ' + meta.slice(-130));
      await pg.evaluate(() => window.vsSwitchEditMode('json'));
      await editarTitulo(pg, 'CAMBIO-SIN-GUARDAR');
      await pg.evaluate(() => { [...document.querySelectorAll('.sp-doc-chip')].find(x => x.textContent.trim() === 'RA').click(); });
      await pg.waitForSelector('.drp-dialog-overlay', { timeout: 10000 });
      c.ok(await pg.evaluate(() => /Hay cambios sin guardar en/.test(document.querySelector('.drp-dialog-message').textContent)), '(g) otro chip con cambios pide confirmar');
      c.ok(await tituloEditor(pg) === 'CAMBIO-SIN-GUARDAR', '(g) con el dialogo abierto el editor no cambia');
      await pg.evaluate(() => document.getElementById('drpDialogCancel').click());
      await B.esperar(300);
      c.ok(await tituloEditor(pg) === 'CAMBIO-SIN-GUARDAR', '(g) cancelar no cambia nada');
      await pg.close();
    }

    // (h) enviar a Firmas con dos PIQ: aviso multi_firmas
    {
      const { pg, st } = await nueva();
      // el segundo PIQ (el mas nuevo) no se manda por ahora; el aviso dice cual si se puede
      await pg.evaluate((cod) => window.openProjectDocEditor(cod), piq2.document.code);
      await pg.waitForFunction((cod) => document.getElementById('vsJsonEditor').value.includes('"' + cod + '"'), piq2.document.code, { timeout: 15000 });
      await pg.evaluate(() => window.vsSendToFirmas());
      await B.esperar(1500);
      c.ok(await hayAviso(st, 'más de un documento PIQ') && await hayAviso(st, 'Por ahora solo se puede enviar «' + piq.document.code + '»'), '(h) aviso de multi_firmas que explica cual se puede enviar: ' + JSON.stringify(await st.avisos()));
      c.ok(st.nativos.length === 0, '(h) sin dialogos nativos (' + st.nativos.join(' | ') + ')');
      c.ok(!st.pedidos.some(p => p.startsWith('PUT')), '(h) sin cambios no se hace PUT antes de enviar (' + st.pedidos.join(', ') + ')');
      await pg.close();
    }

    // (f) borrar desde el selector: DELETE con ?code= y tipo en mayusculas
    {
      const { pg, st } = await nueva();
      await abrirDoc(pg, COD);
      await pg.evaluate(() => { window.vsDeleteSelectedDoc(); });
      await pg.waitForSelector('.drp-dialog-overlay', { timeout: 10000 });
      await pg.evaluate(() => document.getElementById('drpDialogOk').click());
      await B.esperar(2500);
      c.ok(st.pedidos.includes('DELETE /documents/URS?code=' + COD), '(f) DELETE /documents/URS?code=' + COD + ' (pedidos: ' + st.pedidos.join(', ') + ')');
      c.ok((await api('/documents/URS?code=' + COD)).status === 404, '(f) el servidor ya no lo tiene');
      await pg.close();
    }

    // PDF: aviso cuando /people-book falla (una vez por descarga)
    {
      const { pg, st } = await nueva();
      await abrirDoc(pg, 'URS-DRP-SIS-003');
      await pg.evaluate(() => { window.ValidationSuite.renderDocument = async () => null; });
      await pg.route('**/api/projects/*/people-book', rt => rt.fulfill({ status: 200, contentType: 'text/html', body: '<html>no json</html>' }));
      await pg.evaluate(() => window.vsDownloadPDF());
      const av = (await st.avisos()).filter(a => a.includes('No se pudo consultar las firmas: el PDF sale sin firmas electrónicas.'));
      c.ok(av.length === 1, '(pdf) aviso unico cuando people-book no es JSON (' + av.length + ')');
      await pg.unroute('**/api/projects/*/people-book');
      await pg.route('**/api/projects/*/people-book', rt => rt.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, disponible: false, entries: [] }) }));
      await pg.evaluate(() => { window.__avisos.length = 0; });
      await pg.evaluate(() => window.vsDownloadPDF());
      c.ok((await st.avisos()).length === 0, '(pdf) con disponible:false no hay aviso');
      await pg.close();
    }
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); c.fallos++; }
  finally {
    if (browser) await browser.close().catch(() => {});
    const parado = await S.detener();
    c.ok(parado, 'servidor detenido (puerto ' + S.port + ' sin escucha)');
  }
  process.exit(c.fin());
})();
