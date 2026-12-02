// D3 de la verificacion integral: lo escrito en el editor que no se pudo guardar NO queda solo en la ventana.
// Debe quedar en la copia local, aparecer en "documentos sin guardar", sobrevivir a recargar y subirse solo
// cuando el servidor vuelve (sin conexion) o quedar bloqueado, sin reintentos en bucle, con descarga (aprobado).
// Servidor y proyecto aislados (tests/defectos/_base_defectos.cjs). Nunca toca el servidor real.
// Uso: node SMART_Validation/tests/docs/editor-sin-guardar.e2e.cjs
const fs = require('fs');
const B = require('../defectos/_base_defectos.cjs');
const c = B.contadores('Editor: lo escrito sin guardar');

(async () => {
  const S = await B.levantar();
  let browser;
  try {
    const urs = B.fixture('urs-drp-sis-001'), ra = B.fixture('ra-drp-sis-001');
    const id = await B.crearProyecto(S.base, { name: 'Sin guardar', system_name: 'SG-1', cliente: 'X', gamp_category: '4' }, [urs, ra]);
    const COD = urs.document.code, CRA = ra.document.code;
    browser = await B.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
    const api = (p) => fetch(S.base + '/api/projects/' + id + p).then(async r => ({ status: r.status, json: await r.json().catch(() => null) }));
    const tituloSrv = async (tipo, code) => ((await api('/documents/' + tipo + '?code=' + encodeURIComponent(code))).json.document.content.document || {}).titleEs;
    const RUTA = /\/api\/projects\/[^/]+\/documents\/(URS|RA)\?/;

    async function nueva() {
      const pg = await B.abrirClasica(ctx, S.base, id);
      const st = { puts: 0 };
      pg.on('request', rq => { if (rq.method() === 'PUT' && /\/documents\//.test(rq.url())) st.puts++; });
      return { pg, st };
    }
    async function abrirDoc(pg, code) {
      await pg.evaluate((cod) => window.openProjectDocEditor(cod), code);
      await pg.waitForFunction((cod) => { const e = document.getElementById('vsJsonEditor'); return e && e.value.includes('"' + cod + '"'); }, code, { timeout: 15000 });
      await pg.evaluate(() => window.vsSwitchEditMode('json'));
    }
    const editarTitulo = (pg, t) => pg.evaluate((m) => { const e = document.getElementById('vsJsonEditor'); const d = JSON.parse(e.value); d.document.titleEs = m; e.value = JSON.stringify(d, null, 2); e.dispatchEvent(new Event('input', { bubbles: true })); }, t);
    const guardar = (pg) => pg.evaluate(() => window.vsSaveToProject());
    const pendientes = (pg) => pg.evaluate(() => window.VS.Docs.pending(window.packageDocs).map(x => x.code + ':' + x.state));
    const pastilla = (pg) => pg.evaluate(() => { const b = document.getElementById('docsSinGuardarBtn'); return b ? b.textContent : null; });
    const tituloLS = (pg, code) => pg.evaluate((cod) => { const e = JSON.parse(localStorage.getItem('vscTestsData_v3')).packageDocs.find(d => d.code === cod); return e && e.data.document.titleEs; }, code);

    // ---- (1) sin conexion: lo escrito se conserva, sale en la lista, sobrevive a recargar y sube solo ----
    {
      const { pg, st } = await nueva();
      await pg.route(RUTA, rt => (rt.request().method() === 'PUT' ? rt.abort() : rt.continue()));
      await abrirDoc(pg, COD);
      await editarTitulo(pg, 'ESCRITO-SIN-RED');
      const r = await guardar(pg);
      await B.esperar(500);
      c.ok(r === false, '(1) guardar devuelve false sin conexion');
      c.ok((await pendientes(pg)).join() === COD + ':retry', '(1) aparece en la lista de no guardados con estado retry: ' + JSON.stringify(await pendientes(pg)));
      c.ok(/1 documento sin guardar/.test(await pastilla(pg) || ''), '(1) se ve la pastilla "1 documento sin guardar": ' + await pastilla(pg));
      c.ok(await tituloLS(pg, COD) === 'ESCRITO-SIN-RED', '(1) lo escrito quedo en la copia local persistida (localStorage)');
      c.ok(await tituloSrv('URS', COD) !== 'ESCRITO-SIN-RED', '(1) el servidor todavia no lo tiene');
      const antes = st.puts;
      await B.esperar(4000);
      c.ok(st.puts === antes, '(1) sin bucle de reintentos (' + (st.puts - antes) + ' pedidos extra en 4 s)');

      // se recarga la pagina sin conexion: lo escrito sigue ahi
      await pg.reload({ waitUntil: 'load' });
      await pg.waitForFunction(() => window.SVLegacy && document.readyState === 'complete', null, { timeout: 60000 });
      await B.esperar(2500);
      c.ok((await pendientes(pg)).join() === COD + ':retry', '(1) tras recargar sigue en la lista: ' + JSON.stringify(await pendientes(pg)));
      c.ok(await tituloLS(pg, COD) === 'ESCRITO-SIN-RED', '(1) tras recargar lo escrito sigue en la copia local');

      // vuelve el servidor: se vence la espera y se sube solo (sin tocar nada)
      await pg.unroute(RUTA);
      await pg.evaluate(() => { const e = window.packageDocs.find(d => d.retry); if (e) e.retry.nextAt = Date.now() - 1000; window._vsActualizarSinGuardar(); });
      let subio = false;
      for (let i = 0; i < 20 && !subio; i++) { await B.esperar(500); subio = await tituloSrv('URS', COD) === 'ESCRITO-SIN-RED'; }
      c.ok(subio, '(1) al volver el servidor se sube solo');
      await B.esperar(1800);   // la copia del proyecto (IndexedDB) se refresca 800 ms despues
      c.ok((await pendientes(pg)).length === 0 && await pastilla(pg) === null, '(1) la lista y la pastilla quedan vacias');
      c.ok(await pg.evaluate(() => { const e = JSON.parse(localStorage.getItem('vscTestsData_v3')).packageDocs.find(d => d.type === 'URS'); return !e.retry && !e.conflict && e.serverRev >= 2; }), '(1) la copia local persistida quedo limpia y con la rev nueva: ' + JSON.stringify(await pg.evaluate(() => { const e = JSON.parse(localStorage.getItem('vscTestsData_v3')).packageDocs.find(d => d.type === 'URS'); return [e.serverRev, !!e.retry, !!e.conflict]; })));
      await pg.close();
    }

    // ---- (2) evento "online": reintenta ya, sin esperar el turno ----
    {
      const { pg } = await nueva();
      await pg.route(RUTA, rt => (rt.request().method() === 'PUT' ? rt.abort() : rt.continue()));
      await abrirDoc(pg, CRA);
      await editarTitulo(pg, 'ESCRITO-ONLINE');
      await guardar(pg);
      c.ok((await pendientes(pg)).join() === CRA + ':retry', '(2) RA sin conexion queda en la lista: ' + JSON.stringify(await pendientes(pg)) + JSON.stringify(await pg.evaluate(() => window.packageDocs.map(e => [e.code, e.serverRev, !!e.conflict, !!e.retry, !!e.blocked]))));
      await pg.unroute(RUTA);
      await pg.evaluate(() => window.dispatchEvent(new Event('online')));
      let subio = false;
      for (let i = 0; i < 20 && !subio; i++) { await B.esperar(500); subio = await tituloSrv('RA', CRA) === 'ESCRITO-ONLINE'; }
      c.ok(subio, '(2) con el evento online se sube solo');
      await B.esperar(1800);
      await pg.close();
    }

    // ---- (3) aprobado: bloqueado, sin bucle, con motivo y con descarga de lo escrito ----
    {
      const { pg, st } = await nueva();
      await pg.route(RUTA, rt => (rt.request().method() === 'PUT'
        ? rt.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ ok: false, reason: 'aprobado', error: 'x' }) })
        : rt.continue()));
      await abrirDoc(pg, COD);
      await editarTitulo(pg, 'ESCRITO-APROBADO');
      await guardar(pg);
      await B.esperar(500);
      c.ok((await pendientes(pg)).join() === COD + ':blocked', '(3) aprobado: en la lista como bloqueado: ' + JSON.stringify(await pendientes(pg)));
      c.ok(await tituloLS(pg, COD) === 'ESCRITO-APROBADO', '(3) lo escrito esta en la copia local persistida');
      const antes = st.puts;
      await pg.evaluate(() => window.saveToStorage()); await pg.evaluate(() => window.saveToStorage());
      await B.esperar(3000);
      c.ok(st.puts === antes, '(3) sin reintentos en bucle (' + (st.puts - antes) + ')');
      await pg.evaluate(() => { window.vsAbrirSinGuardar(); });
      await pg.waitForSelector('.drp-dialog-docs', { timeout: 10000 });
      const txt = await pg.evaluate(() => document.querySelector('.drp-dialog-docs').textContent);
      c.ok(/aprobado y sellado/.test(txt) && !/reabr/.test(txt), '(3) el motivo dice aprobado y sellado y no manda a reabrir: ' + txt.slice(0, 200));
      const [dl] = await Promise.all([
        pg.waitForEvent('download', { timeout: 10000 }),
        pg.evaluate(() => document.querySelector('.docs-sin-guardar-descargar').click()),
      ]);
      const bajado = JSON.parse(fs.readFileSync(await dl.path(), 'utf8'));
      c.ok(bajado && bajado.document && bajado.document.titleEs === 'ESCRITO-APROBADO', '(3) se descarga lo escrito (' + dl.suggestedFilename() + ')');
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
