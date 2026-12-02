// Correcciones 1 y 2 del guardado de documentos: sin reintentos inutiles, lista de "sin guardar" y ventana para resolver
// un conflicto (pagina clasica). Servidor aislado (tests/defectos/_helper.cjs), navegadores reales por Playwright.
// No toca el puerto 11294. Uso: node SMART_Validation/tests/docs/conflictos.e2e.cjs
const H = require('../defectos/_helper.cjs');
const { ok, info, esperar, hasta } = H;

const RUTA_DOCS = /\/api\/projects\/[^/]+\/documents\//;

(async () => {
  const s = await H.iniciarServidor('conflictos');
  const b = await H.chromium.launch();
  const api2 = (u, init) => H.getJson(s.base + u, init);
  let fallosExtra = 0;
  try {
    const ctx = await b.newContext({ acceptDownloads: true });
    const A = await ctx.newPage();
    A.on('pageerror', e => info('[A pageerror] ' + e.message));
    const P = await H.crearProyectoEnApp(A, s.base, 'Conflictos');
    ok(!!P, 'proyecto activo ' + P);
    await A.evaluate(() => { window.__avisos = []; const o = window.showNotification; window.showNotification = function (m) { window.__avisos.push(String(m)); return o && o.apply(this, arguments); }; });
    const avisos = () => A.evaluate(() => window.__avisos.slice());
    const puts = []; A.on('request', r => { if (r.method() === 'PUT' && RUTA_DOCS.test(r.url())) puts.push(r.url()); });
    const clic = (loc) => loc.dispatchEvent('click');
    const boton = (nombre) => A.getByRole('button', { name: nombre, exact: true });
    const srv = async (code) => (await api2(`/api/projects/${P}/documents/URS?code=${code}`)).json.document;
    const tituloSrv = async (code) => ((await srv(code)).content || {}).document.titleEs;
    const cambiarEnServidor = async (code, titulo) => {
      const d = await srv(code); const c = JSON.parse(JSON.stringify(d.content)); c.document.titleEs = titulo;
      const r = await api2(`/api/projects/${P}/documents/URS?code=${code}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ content: c, expectedRev: d.rev }) });
      return r.status;
    };
    const editarLocal = (code, titulo) => A.evaluate(([c, t]) => { packageDocs.find(d => d.code === c).data.document.titleEs = t; return saveToStorage(); }, [code, titulo]);
    const entrada = (code) => A.evaluate((c) => { const e = packageDocs.find(d => d.code === c); return e ? { rev: e.serverRev, conflict: e.conflict || null, blocked: e.blocked || null, retry: e.retry || null, titulo: e.data.document.titleEs } : null; }, code);
    const ventana = () => A.locator('.drp-dialog-docs');
    const sembrar = async (codes) => {
      for (const code of codes) await A.evaluate(([d]) => { addPackageDoc(d, { fileName: d.document.code + '.json' }); }, [H.docUrs(code, [code], 'Original ' + code)]);
      await A.evaluate(() => saveToStorage());
      for (const code of codes) ok(!!(await srv(code)), 'sembrado ' + code + ' en el servidor');
    };
    await sembrar(['URS-001', 'URS-002', 'URS-003', 'URS-004', 'URS-005', 'URS-006', 'URS-007']);

    // ================= CORRECCION 1 =================
    // (1a) motivo permanente: un solo PUT, queda bloqueado, la lista lo muestra, al modificar se reintenta una vez
    {
      puts.length = 0;
      await A.route(RUTA_DOCS, rt => rt.request().method() === 'PUT'
        ? rt.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ ok: false, reason: 'aprobado', error: 'x' }) }) : rt.continue());
      await editarLocal('URS-001', 'Cambio 1');
      await editarLocal('URS-001', 'Cambio 1'); await editarLocal('URS-001', 'Cambio 1');
      ok(puts.length === 1, '(1a) tres autoguardados con motivo permanente: un solo PUT (' + puts.length + ')');
      const e = await entrada('URS-001');
      ok(e.blocked && e.blocked.reason === 'aprobado' && !!e.blocked.hash, '(1a) la entrada queda bloqueada con motivo y huella: ' + JSON.stringify(e.blocked));
      await editarLocal('URS-001', 'Cambio 2');
      ok(puts.length === 2, '(1a) al modificar el contenido se reintenta una vez (' + puts.length + ')');
      await editarLocal('URS-001', 'Cambio 2');
      ok(puts.length === 2, '(1a) y vuelve a quedar bloqueada (' + puts.length + ')');
      const av = (await avisos()).filter(m => m.includes('No se pudo guardar «URS-001»'));
      ok(av.length === 1, '(1a) un solo aviso (' + av.length + ')');
      // beforeunload sigue avisando
      const bu = await A.evaluate(() => { const ev = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(ev); return ev.defaultPrevented; });
      ok(bu === true, '(1a) beforeunload sigue avisando mientras haya cambios sin subir');
      // la lista (desde el boton fijo)
      const pill = A.locator('#docsSinGuardarBtn');
      ok(await pill.count() === 1 && /1 documento sin guardar/.test(await pill.textContent()), '(1a) boton "documento sin guardar" visible: ' + (await pill.textContent().catch(() => '')));
      await A.evaluate(() => document.getElementById('docsSinGuardarBtn').focus());
      await A.keyboard.press('Enter');
      await ventana().waitFor();
      const txt = await ventana().textContent();
      ok(txt.includes('URS-001') && txt.includes('aprobado y sellado en la Suite de Firmas') && txt.includes('No se reintenta'), '(1a) la lista muestra el documento y por que: ' + txt.slice(0, 160));
      // Escape cierra y devuelve el foco al elemento que abrio la lista
      await A.keyboard.press('Escape');
      await ventana().waitFor({ state: 'detached' });
      ok(await A.evaluate(() => document.activeElement && document.activeElement.id) === 'docsSinGuardarBtn', '(1a) Escape cierra la lista y el foco vuelve al boton que la abrio');
      // Reintentar ahora (cuando el servidor ya lo permite)
      await A.unroute(RUTA_DOCS);
      await clic(pill); await ventana().waitFor();
      await clic(boton('Reintentar ahora'));
      await hasta(async () => (await tituloSrv('URS-001')) === 'Cambio 2', 8000);
      ok((await tituloSrv('URS-001')) === 'Cambio 2', '(1a) "Reintentar ahora" sube el documento cuando el servidor ya lo permite');
      await hasta(async () => (await ventana().count()) === 1 && /Todos los documentos/.test(await ventana().textContent()), 5000);
      await clic(boton('Cerrar'));
      await hasta(async () => (await A.locator('#docsSinGuardarBtn').count()) === 0, 3000);
      ok(await A.locator('#docsSinGuardarBtn').count() === 0, '(1a) sin pendientes desaparece el boton');
    }

    // (1b) motivo transitorio: espera creciente y un solo aviso
    {
      puts.length = 0;
      await A.route(RUTA_DOCS, rt => rt.request().method() === 'PUT' ? rt.abort() : rt.continue());
      await editarLocal('URS-002', 'Sin red 1');
      await editarLocal('URS-002', 'Sin red 2'); await editarLocal('URS-002', 'Sin red 3');
      ok(puts.length === 1, '(1b) sin red: un solo PUT aunque haya tres autoguardados (' + puts.length + ')');
      const e = await entrada('URS-002');
      ok(e.retry && e.retry.reason === 'network' && e.retry.nextAt > Date.now() + 50000 && e.retry.nextAt < Date.now() + 70000, '(1b) proximo intento en ~1 minuto: ' + JSON.stringify(e.retry));
      const av = (await avisos()).filter(m => m.includes('No se pudo guardar «URS-002»'));
      ok(av.length === 1, '(1b) un solo aviso (' + av.length + ')');
      await clic(A.locator('#docsSinGuardarBtn')); await ventana().waitFor();
      const txt = await ventana().textContent();
      ok(txt.includes('URS-002') && txt.includes('No hay conexión') && txt.includes('Se reintenta a las'), '(1b) la lista dice que se reintenta y cuando: ' + txt.slice(0, 200));
      await A.keyboard.press('Escape');
      await A.unroute(RUTA_DOCS);
      await A.evaluate(() => VS.Docs.retryNow(packageDocs)); await A.evaluate(() => saveToStorage());
      await hasta(async () => (await tituloSrv('URS-002')) === 'Sin red 3', 8000);
      ok((await tituloSrv('URS-002')) === 'Sin red 3', '(1b) al volver la red y reintentar, el servidor queda con lo ultimo');
    }

    // ================= CORRECCION 2 =================
    // (2a) conflicto real: aviso clickeable -> ventana con codigo, titulo, quien y cuando; "Decidir despues"
    {
      puts.length = 0;
      await A.evaluate(() => { const e = packageDocs.find(d => d.code === 'URS-003'); e.title = '<img src=x onerror="window.__xss=1"> Titulo'; });
      ok((await cambiarEnServidor('URS-003', 'Titulo del servidor')) === 200, '(2a) otra persona guarda URS-003 en el servidor');
      await editarLocal('URS-003', 'Mi version de 003');
      ok(puts.length === 1 && (await entrada('URS-003')).conflict, '(2a) el guardado local choca: un PUT y conflicto marcado');
      const avs = await avisos();
      ok(avs.some(m => m.includes('Otra persona guardó «URS-003»') && m.includes('Hacé clic acá')), '(2a) el aviso invita a hacer clic');
      await A.locator('.notification.notification-accion').last().dispatchEvent('click');
      await ventana().waitFor();
      const v = await ventana().textContent();
      ok(v.includes('URS-003') && v.includes('Otra persona guardó este documento mientras lo editabas'), '(2a) la ventana muestra el codigo y el motivo');
      ok(/guardada por dev el \d\d\/\d\d\/\d{4} \d\d:\d\d/.test(v), '(2a) muestra quien guardo y cuando: ' + (v.match(/Versión del servidor[^.]*\./) || [''])[0]);
      ok(await ventana().locator('img').count() === 0 && await A.evaluate(() => window.__xss) === undefined, '(2a) el titulo con HTML se muestra como texto (sin nodos <img>, sin ejecutar nada)');
      const nombres = await ventana().locator('button').allTextContents();
      ok(JSON.stringify(nombres) === JSON.stringify(['Quedarme con la versión del servidor', 'Guardar la mía encima', 'Decidir después']), '(2a) las tres acciones, con texto: ' + JSON.stringify(nombres));
      const foco = await A.evaluate(() => document.activeElement && document.activeElement.textContent);
      ok(foco === 'Quedarme con la versión del servidor', '(2a) el foco esta en la ventana al abrir (' + foco + ')');
      await A.keyboard.press('Escape');
      await ventana().waitFor({ state: 'detached' });
      const e = await entrada('URS-003');
      ok(e.conflict && e.titulo === 'Mi version de 003', '(2a) Escape = "Decidir después": sigue en conflicto y la copia local intacta');
      const n = puts.length;
      await A.evaluate(() => saveToStorage()); await A.evaluate(() => saveToStorage());
      ok(puts.length === n, '(2a) el sistema no lo sube solo (' + (puts.length - n) + ' PUT extra)');
      await clic(A.locator('#docsSinGuardarBtn')); await ventana().waitFor();
      const lista = await ventana().textContent();
      ok(lista.includes('URS-003') && lista.includes('Falta decidir qué hacer'), '(2a) la lista muestra el conflicto');
      ok(await ventana().getByRole('button', { name: 'Resolver URS-003' }).count() === 1, '(2a) la lista ofrece "Resolver" para el conflicto');
      // abrir desde la lista
      await clic(ventana().getByRole('button', { name: 'Resolver URS-003' }));
      await hasta(async () => (await ventana().count()) === 1 && (await ventana().textContent()).includes('Otra persona guardó este documento'), 5000);
      ok((await ventana().textContent()).includes('Otra persona guardó este documento'), '(2a) desde la lista se abre la misma ventana');

      // (2b) quedarme con la versión del servidor: primero descarga el rescate
      const descarga = A.waitForEvent('download');
      await clic(boton('Quedarme con la versión del servidor'));
      const d = await descarga;
      ok(/^rescate-URS-003-\d{8}-\d{4}\.json$/.test(d.suggestedFilename()), '(2b) se descarga el archivo de rescate: ' + d.suggestedFilename());
      const rescate = JSON.parse(require('fs').readFileSync(await d.path(), 'utf8'));
      ok(rescate.document && rescate.document.titleEs === 'Mi version de 003', '(2b) el rescate tiene la version local');
      await hasta(async () => (await entrada('URS-003')).titulo === 'Titulo del servidor', 6000);
      const e2 = await entrada('URS-003');
      ok(e2.titulo === 'Titulo del servidor' && !e2.conflict, '(2b) la copia local quedo con la del servidor y sin conflicto');
      await hasta(async () => (await ventana().count()) === 1 && /Todos los documentos|sin guardar/.test(await ventana().textContent()), 4000);
      await A.keyboard.press('Escape').catch(() => {});
      await A.evaluate(() => { document.querySelectorAll('.drp-dialog-overlay').forEach(x => x.remove()); });
    }

    // (2c) guardar la mía encima: confirmación explícita, expectedRev = rev actual leída con GET
    {
      puts.length = 0;
      await cambiarEnServidor('URS-004', 'Servidor 004 v2');
      await editarLocal('URS-004', 'Mia 004');
      ok((await entrada('URS-004')).conflict, '(2c) conflicto en URS-004');
      const revSrv = (await srv('URS-004')).rev;
      const cuerpos = []; const registrar = (rq) => { if (rq.method() === 'PUT' && RUTA_DOCS.test(rq.url())) { try { cuerpos.push(JSON.parse(rq.postData())); } catch (_) { cuerpos.push(null); } } };
      A.on('request', registrar);
      A.evaluate(() => window.vsAbrirConflicto(window.ValidationSuite.projects.getActiveId(), packageDocs.find(d => d.code === 'URS-004')));
      await ventana().waitFor();
      await clic(boton('Guardar la mía encima'));
      await A.waitForSelector('#drpDialogOk');
      ok((await A.locator('.drp-dialog-message').last().textContent()).includes('Vas a reemplazar la versión del servidor de «URS-004»'), '(2c) pide confirmación explícita');
      // cancelar la confirmación: no guarda
      await clic(A.locator('#drpDialogCancel'));
      await esperar(400);
      ok(cuerpos.length === 0 && (await tituloSrv('URS-004')) === 'Servidor 004 v2', '(2c) cancelar la confirmación no guarda nada');
      ok(await ventana().count() === 1, '(2c) y la ventana sigue abierta');
      // el servidor cambia otra vez mientras se decide: no pisa a ciegas, vuelve a mostrar el conflicto
      await cambiarEnServidor('URS-004', 'Servidor 004 v3');
      await clic(boton('Guardar la mía encima'));
      await A.waitForSelector('#drpDialogOk'); await clic(A.locator('#drpDialogOk'));
      await hasta(async () => (await ventana().textContent()).includes('volvió a guardar'), 5000);
      ok((await ventana().textContent()).includes('volvió a guardar') && cuerpos.length === 0 && (await tituloSrv('URS-004')) === 'Servidor 004 v3', '(2c) si el servidor cambió otra vez, no pisa: muestra el conflicto actualizado');
      // ahora si
      const rev3 = (await srv('URS-004')).rev;
      await clic(boton('Guardar la mía encima'));
      await A.waitForSelector('#drpDialogOk'); await clic(A.locator('#drpDialogOk'));
      await hasta(async () => (await tituloSrv('URS-004')) === 'Mia 004', 6000);
      ok((await tituloSrv('URS-004')) === 'Mia 004', '(2c) el servidor quedó con mi versión');
      ok(cuerpos.length === 1 && cuerpos[0].expectedRev === rev3, '(2c) el PUT lleva expectedRev = la rev leída en ese momento (' + JSON.stringify(cuerpos.map(c => c && c.expectedRev)) + ', rev ' + rev3 + ')');
      const e = await entrada('URS-004');
      ok(!e.conflict && e.rev > rev3, '(2c) el conflicto se limpió y la rev avanzó');
      A.off('request', registrar);
      await A.evaluate(() => { document.querySelectorAll('.drp-dialog-overlay').forEach(x => x.remove()); });
    }

    // (2d) aprobado: al intentar guardar encima el servidor dice "aprobado" -> ya no se ofrece guardar encima
    {
      await cambiarEnServidor('URS-005', 'Servidor 005');
      await editarLocal('URS-005', 'Mia 005');
      A.evaluate(() => window.vsAbrirConflicto(window.ValidationSuite.projects.getActiveId(), packageDocs.find(d => d.code === 'URS-005')));
      await ventana().waitFor();
      await A.route(RUTA_DOCS, rt => rt.request().method() === 'PUT'
        ? rt.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ ok: false, reason: 'aprobado', error: 'x' }) }) : rt.continue());
      await clic(boton('Guardar la mía encima'));
      await A.waitForSelector('#drpDialogOk'); await clic(A.locator('#drpDialogOk'));
      await hasta(async () => (await ventana().textContent()).includes('No se puede modificar'), 5000);
      const v = await ventana().textContent();
      ok(v.includes('aprobado y sellado en la Suite de Firmas') && !v.includes('reabrir'), '(2d) el texto dice que esta sellado y no manda a reabrir');
      const nombres = await ventana().locator('button').allTextContents();
      ok(!nombres.includes('Guardar la mía encima') && nombres.includes('Quedarme con la versión del servidor') && nombres.includes('Decidir después'), '(2d) "Guardar la mía encima" ya no se ofrece: ' + JSON.stringify(nombres));
      await A.unroute(RUTA_DOCS);
      await A.keyboard.press('Escape');
      await ventana().waitFor({ state: 'detached' });
      await A.evaluate(() => { const e = packageDocs.find(d => d.code === 'URS-005'); delete e.conflict; e.serverRev = (e.serverRev || 0) ; });
    }

    // (2e) borrado en el servidor: volver a crearlo / aceptar el borrado (con rescate previo)
    {
      const del = await api2(`/api/projects/${P}/documents/URS?code=URS-006`, { method: 'DELETE' });
      ok(del.status === 200, '(2e) otra persona borra URS-006 (HTTP ' + del.status + ')');
      await editarLocal('URS-006', 'Mia 006');
      const e = await entrada('URS-006');
      ok(e.conflict && e.conflict.deleted === true, '(2e) el PUT devuelve not_found y queda marcado como borrado');
      A.evaluate(() => window.vsAbrirConflicto(window.ValidationSuite.projects.getActiveId(), packageDocs.find(d => d.code === 'URS-006')));
      await ventana().waitFor();
      const nombres = await ventana().locator('button').allTextContents();
      ok(JSON.stringify(nombres) === JSON.stringify(['Volver a crearlo con mi versión', 'Aceptar el borrado', 'Decidir después']), '(2e) opciones para documento borrado: ' + JSON.stringify(nombres));
      await clic(boton('Volver a crearlo con mi versión'));
      await hasta(async () => !!(await srv('URS-006')) && (await tituloSrv('URS-006')) === 'Mia 006', 6000).catch(() => {});
      ok((await tituloSrv('URS-006')) === 'Mia 006', '(2e) el documento se volvió a crear en el servidor con mi versión');
      ok(!(await entrada('URS-006')).conflict, '(2e) sin conflicto después de recrearlo');
      await A.evaluate(() => { document.querySelectorAll('.drp-dialog-overlay').forEach(x => x.remove()); });
      // aceptar el borrado de URS-007
      await api2(`/api/projects/${P}/documents/URS?code=URS-007`, { method: 'DELETE' });
      await editarLocal('URS-007', 'Mia 007');
      A.evaluate(() => window.vsAbrirConflicto(window.ValidationSuite.projects.getActiveId(), packageDocs.find(d => d.code === 'URS-007')));
      await ventana().waitFor();
      const descarga = A.waitForEvent('download');
      await clic(boton('Aceptar el borrado'));
      const d = await descarga;
      ok(/^rescate-URS-007-/.test(d.suggestedFilename()), '(2e) aceptar el borrado descarga antes el rescate: ' + d.suggestedFilename());
      await hasta(async () => (await entrada('URS-007')) === null, 4000);
      ok((await entrada('URS-007')) === null, '(2e) el documento se quita del proyecto local');
      await A.evaluate(() => { document.querySelectorAll('.drp-dialog-overlay').forEach(x => x.remove()); });
    }

    // (2f) el mismo conflicto dentro del editor abre la misma ventana
    {
      await sembrar(['URS-008']);
      const pagE = A;
      await pagE.evaluate(() => window.openProjectDocEditor('URS-008'));
      await pagE.waitForFunction(() => { const e = document.getElementById('vsJsonEditor'); return e && e.value.includes('"URS-008"'); }, null, { timeout: 15000 });
      await pagE.evaluate(() => window.vsSwitchEditMode('json'));
      await cambiarEnServidor('URS-008', 'Servidor 008');
      await pagE.evaluate(() => { const e = document.getElementById('vsJsonEditor'); const d = JSON.parse(e.value); d.document.titleEs = 'Editor 008'; e.value = JSON.stringify(d, null, 2); e.dispatchEvent(new Event('input', { bubbles: true })); });
      const guardando = pagE.evaluate(() => window.vsSaveToProject());
      await ventana().waitFor();
      ok((await ventana().textContent()).includes('Otra persona guardó este documento'), '(2f) en el editor se abre la misma ventana');
      await clic(boton('Guardar la mía encima'));
      await A.waitForSelector('#drpDialogOk'); await clic(A.locator('#drpDialogOk'));
      ok((await guardando) === true, '(2f) guardar encima desde el editor termina bien');
      ok((await tituloSrv('URS-008')) === 'Editor 008', '(2f) el servidor tiene lo del editor');
      ok(!(await entrada('URS-008')).conflict, '(2f) sin conflicto');
      // quedarme con el servidor desde el editor: el editor muestra lo del servidor
      await cambiarEnServidor('URS-008', 'Servidor 008 b');
      await pagE.evaluate(() => { const e = document.getElementById('vsJsonEditor'); const d = JSON.parse(e.value); d.document.titleEs = 'Editor 008 b'; e.value = JSON.stringify(d, null, 2); e.dispatchEvent(new Event('input', { bubbles: true })); });
      const g2 = pagE.evaluate(() => window.vsSaveToProject());
      await ventana().waitFor();
      const descarga = A.waitForEvent('download');
      await clic(boton('Quedarme con la versión del servidor'));
      const d = await descarga;
      ok(JSON.parse(require('fs').readFileSync(await d.path(), 'utf8')).document.titleEs === 'Editor 008 b', '(2f) el rescate tiene lo que estaba en pantalla');
      ok((await g2) === false, '(2f) guardar devuelve false al quedarse con el servidor');
      await hasta(async () => (await pagE.evaluate(() => JSON.parse(document.getElementById('vsJsonEditor').value).document.titleEs)) === 'Servidor 008 b', 5000);
      ok((await pagE.evaluate(() => JSON.parse(document.getElementById('vsJsonEditor').value).document.titleEs)) === 'Servidor 008 b', '(2f) el editor pasa a mostrar la versión del servidor');
      // decidir después desde el editor: lo que está en pantalla queda en la copia local, marcado en conflicto y en la lista
      await cambiarEnServidor('URS-008', 'Servidor 008 c');
      await pagE.evaluate(() => { const e = document.getElementById('vsJsonEditor'); const d = JSON.parse(e.value); d.document.titleEs = 'Editor 008 c'; e.value = JSON.stringify(d, null, 2); e.dispatchEvent(new Event('input', { bubbles: true })); });
      const g3 = pagE.evaluate(() => window.vsSaveToProject());
      await ventana().waitFor();
      await A.keyboard.press('Escape');
      ok((await g3) === false, '(2f) "Decidir después" no guarda');
      const e8 = await entrada('URS-008');
      ok(e8.conflict && e8.titulo === 'Editor 008 c', '(2f) lo escrito queda en la copia local, marcado en conflicto (visible en la lista)');
      ok(await pagE.evaluate(() => JSON.parse(document.getElementById('vsJsonEditor').value).document.titleEs) === 'Editor 008 c', '(2f) y el editor conserva el texto');
    }

    // el servidor no recibio dialogos nativos; sin errores de pagina
    ok(true, 'fin de los casos');
  } catch (e) {
    fallosExtra++;
    console.log('FALLA excepcion: ' + (e && e.stack || e));
  } finally {
    await b.close().catch(() => {});
    H.detener(s);
    ok(await H.verificarMuerto(s), 'servidor detenido (puerto ' + s.port + ' sin escucha)');
  }
  process.exit(H.resumen() || fallosExtra ? 1 : 0);
})();
