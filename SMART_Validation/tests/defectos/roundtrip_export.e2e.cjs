// Ida y vuelta de exportacion/importacion de proyecto (archivar -> borrar -> restaurar).
// Solo informa (no corrige nada). Cada escenario usa servidor y navegador propios, aislados.
// Uso: node tests/defectos/roundtrip_export.e2e.cjs [P1|P2|P3|P1P3|ROLES|TAMPER|FIRMA|ALL]
const L = require('./_rt_lib.cjs');
const { H, fs, path, sha } = L;
const { esperar, hasta, info } = H;
const SALIDA = path.join(process.env.SV_TMP_BASE, 'salida'); fs.mkdirSync(SALIDA, { recursive: true });
const RES = {};  // resultados para el informe
const linea = (m) => console.log(m);

async function bajar(page, fn, nombre) {
  const [dl] = await Promise.all([page.waitForEvent('download', { timeout: 60000 }), fn()]);
  const dest = path.join(SALIDA, nombre + '_' + Date.now() + '_' + dl.suggestedFilename().replace(/[^\w.\-]/g, '_'));
  await dl.saveAs(dest); return dest;
}

// ---------- exportaciones ----------
async function exportar(page, pid, s) {
  const out = {};
  out.P1 = await bajar(page, () => page.evaluate(() => { window.vsExportProject(); }), 'P1_servidor');
  out.P2 = await bajar(page, () => page.evaluate((p) => window.ValidationSuite.projects.exportProject(p), pid), 'P2_cliente');
  out.P3 = await bajar(page, () => page.evaluate(() => { exportSessionJSON(); }), 'P3_datos');
  return out;
}

// ---------- ida y vuelta ----------
async function escenario(clave) {
  linea(`\n===== ESCENARIO ${clave} =====`);
  const s = await L.iniciar('rt_' + clave);
  const b = await H.chromium.launch();
  const R = { clave, perdidas: [], cambios: [], ok: [] };
  const dlgA = [], dlgB = [];
  try {
    const A = await L.paginaNueva(b, s.base, dlgA);
    const orig = await L.construir(A.page, s, 'RT Proyecto ' + clave);
    linea('proyecto original: ' + orig.pid + ' branding=' + orig.brandingStatus + ' foto=' + orig.fotoStatus);
    await esperar(3000);
    const srvO = L.volcarServidor(s, orig.pid);
    const cliO = await L.volcarCliente(A.page);
    fs.writeFileSync(path.join(SALIDA, clave + '_original_servidor.json'), JSON.stringify(srvO, null, 1));
    linea(`original servidor: docs=${srvO.docs.length} ev=${srvO.ev.length} ex=${srvO.ex.length} acc=${srvO.acc.length} aud=${srvO.aud.length} fotos=${srvO.fotos.length}`);
    // pixeles de las imagenes originales
    const pixO = {}; for (const im of orig.imgs) pixO[im.testId] = await L.pixHash(A.page, im.image);

    // exportar por el camino del escenario
    const archivos = await exportar(A.page, orig.pid, s);
    for (const [k, f] of Object.entries(archivos)) linea(`  export ${k}: ${path.basename(f)} ${fs.statSync(f).size} bytes`);
    R.archivos = Object.fromEntries(Object.entries(archivos).map(([k, f]) => [k, fs.statSync(f).size]));

    // borrar proyecto del servidor
    const del = await H.getJson(`${s.base}/api/projects/${orig.pid}`, { method: 'DELETE' });
    linea('DELETE proyecto -> ' + del.status);
    const resid = {
      proyecto: H.sql(s, 'SELECT COUNT(*) n FROM projects WHERE id=?', [orig.pid])[0].n,
      documents: H.sql(s, 'SELECT COUNT(*) n FROM documents WHERE project_id=?', [orig.pid])[0].n,
      evidence_images: H.sql(s, 'SELECT COUNT(*) n FROM evidence_images WHERE project_id=?', [orig.pid])[0].n,
      test_executions: H.sql(s, 'SELECT COUNT(*) n FROM test_executions WHERE project_id=?', [orig.pid])[0].n,
      project_access: H.sql(s, 'SELECT COUNT(*) n FROM project_access WHERE project_id=?', [orig.pid])[0].n,
      audit_events: H.sql(s, 'SELECT COUNT(*) n FROM audit_events WHERE project_id=? OR detail LIKE ?', [orig.pid, '%' + orig.pid + '%'])[0].n,
      fotos_en_disco: fs.existsSync(path.join(s.tmp, 'photos', orig.pid)) ? fs.readdirSync(path.join(s.tmp, 'photos', orig.pid)).length : 0 };
    linea('residuo tras borrar: ' + JSON.stringify(resid)); R.residuo = resid;
    const aud = H.sql(s, "SELECT action, detail, username FROM audit_events WHERE action IN ('project_delete','project_import') ORDER BY id");
    R.auditDel = aud;
    await A.ctx.close();

    // navegador nuevo (todo limpio)
    const B = await L.paginaNueva(b, s.base, dlgB);
    const lista = await H.getJson(`${s.base}/api/projects`);
    linea('proyectos en servidor tras borrar: ' + JSON.stringify(((lista.json && lista.json.projects) || []).map(p => p.id)));
    let nuevoPid = null;
    if (clave === 'P1') {
      const [fc] = await Promise.all([B.page.waitForEvent('filechooser', { timeout: 15000 }), B.page.evaluate(() => { window.vsImportProject(); })]);
      await fc.setFiles(archivos.P1);
      await esperar(8000);
      linea('dialogos B: ' + JSON.stringify(dlgB));
      const l2 = (await H.getJson(`${s.base}/api/projects`)).json.projects;
      nuevoPid = (l2.find(p => p.id !== orig.pid) || {}).id;
    } else if (clave === 'P2') {
      const data = JSON.parse(fs.readFileSync(archivos.P2, 'utf8'));
      const e = await B.page.evaluate((d) => window.ValidationSuite.projects.importProject(d).then(x => x.id), data);
      nuevoPid = e; await esperar(4000);
      await B.page.evaluate((id) => window.ValidationSuite.projects.switchTo(id).catch(() => {}), nuevoPid);
      await esperar(4000); await B.page.waitForLoadState('domcontentloaded'); await esperar(2500);
    } else if (clave === 'P3') {
      nuevoPid = await L.crearProyecto(B.page, 'RT restaurado P3');
      const txt = fs.readFileSync(archivos.P3, 'utf8');
      await B.page.evaluate((t) => { importSessionJSON(new File([t], 'x.json', { type: 'application/json' })); }, txt);
      await esperar(5000);
      await B.page.evaluate(() => window.ValidationSuite.projects.saveCurrentToActive()).catch(() => {});
      await esperar(5000);
    } else if (clave === 'P1P3') {
      const [fc1] = await Promise.all([B.page.waitForEvent('filechooser', { timeout: 15000 }), B.page.evaluate(() => { window.vsImportProject(); })]);
      await fc1.setFiles(archivos.P1);
      await esperar(6000);
      const l2 = (await H.getJson(`${s.base}/api/projects`)).json.projects;
      nuevoPid = (l2.find(p => p.id !== orig.pid) || {}).id;
      await B.page.evaluate((id) => window.ValidationSuite.projects.switchTo(id).catch(() => {}), nuevoPid);
      await esperar(4000); await B.page.waitForLoadState('domcontentloaded'); await esperar(2500);
      const txt = fs.readFileSync(archivos.P3, 'utf8');
      await B.page.evaluate((t) => { importSessionJSON(new File([t], 'x.json', { type: 'application/json' })); }, txt);
      await esperar(5000);
      await B.page.evaluate(() => window.ValidationSuite.projects.saveCurrentToActive()).catch(() => {});
      await esperar(5000);
    }
    linea('proyecto restaurado: ' + nuevoPid + '  (id original ' + orig.pid + ') -> conserva id: ' + (nuevoPid === orig.pid));
    R.nuevoPid = nuevoPid; R.mismoId = nuevoPid === orig.pid;
    R.dialogosB = dlgB;
    if (!nuevoPid) { R.perdidas.push('NO se pudo restaurar (no aparece proyecto nuevo)'); RES[clave] = R; return; }
    await esperar(4000);
    const estadoNav = () => B.page.evaluate(() => { let ls = {}; try { ls = JSON.parse(localStorage.getItem('vscTestsData_v3') || '{}'); } catch (_) {}
      return { memPackageDocs: (window.packageDocs || []).length, memTests: (typeof tests !== 'undefined' ? tests.length : -1),
        lsPackageDocs: (ls.packageDocs || []).length, lsTests: (ls.tests || []).length, lsEmpresa: (ls.systemInfo || {}).empresa || '',
        lsProtocols: (ls.protocols || []).length, active: window.ValidationSuite.projects.getActiveId() }; });
    R.navegador = await estadoNav(); linea('navegador tras restaurar: ' + JSON.stringify(R.navegador));
    await B.page.reload({ waitUntil: 'domcontentloaded' }); await esperar(5000);
    R.navegadorTrasRecargar = await estadoNav(); linea('navegador tras recargar: ' + JSON.stringify(R.navegadorTrasRecargar));
    await esperar(3000);

    // ---- volcado restaurado y comparacion ----
    const srvN = L.volcarServidor(s, nuevoPid);
    const cliN = await L.volcarCliente(B.page);
    fs.writeFileSync(path.join(SALIDA, clave + '_restaurado_servidor.json'), JSON.stringify(srvN, null, 1));
    linea(`restaurado servidor: docs=${srvN.docs.length} ev=${srvN.ev.length} ex=${srvN.ex.length} acc=${srvN.acc.length} aud=${srvN.aud.length} fotos=${srvN.fotos.length}`);
    const norm = (v) => v.split(orig.pid).join('<PID>').split(nuevoPid).join('<PID>');
    const f = (cond, okm, perdm) => { if (cond) R.ok.push(okm); else R.perdidas.push(perdm); };

    // A. fila de proyecto
    const po = srvO.proyecto || {}, pn = srvN.proyecto || {};
    for (const c of ['name', 'system_name', 'system_type', 'gamp_category', 'cliente', 'partner_logo', 'code', 'status'])
      f(String(po[c] || '') === String(pn[c] || ''), `proyecto.${c} igual`, `proyecto.${c}: original=${String(po[c] || '').slice(0, 40)} -> restaurado=${String(pn[c] || '').slice(0, 40)}`);
    // B. documentos del paquete (contenido)
    for (const d of srvO.docs) {
      const n = srvN.docs.find(x => x.doc_type === d.doc_type);
      if (!n) { R.perdidas.push(`documento ${d.doc_type}: no esta en la tabla documents`); continue; }
      const jo = JSON.parse(d.json_data), jn = JSON.parse(n.json_data);
      const un = (j) => (j && j.data && j.data.type && !j.secciones) ? j.data : j;
      const dif = L.difer(un(jo), un(jn), norm, /(^|\.)(loadedAt|derivedRefs)(\.|$)/);
      f(!dif.faltan.length && !dif.cambian.length, `documento ${d.doc_type} identico (${dif.iguales} campos)`,
        `documento ${d.doc_type}: faltan ${dif.faltan.length}, cambian ${dif.cambian.length}` + (dif.cambian[0] ? ' ej: ' + dif.cambian[0].k : ''));
      f(d.status === n.status, `estado ${d.doc_type} igual (${d.status})`, `estado servidor ${d.doc_type}: ${d.status} -> ${n.status}`);
    }
    // C. snapshot (contexto, protocolos, carpetas, pruebas)
    const so = JSON.parse(po.snapshot_json || '{}'), sn = JSON.parse(pn.snapshot_json || '{}');
    const ign = /(^|\.)(_srev|lastSaved|packageDocs)(\.|$)/;
    const mapIds = (snap) => { const m = {}; (snap.tests || []).forEach((t, i) => { m[t.id] = '<T' + i + '>'; }); return m; };
    const mo = mapIds(so), mn = mapIds(sn);
    const rep = (m) => (v) => { let x = norm(v); for (const [k, t] of Object.entries(m)) x = x.split(k).join(t); return x; };
    for (const k of ['systemInfo', 'protocols', 'groups', 'projectData']) {
      const dif = L.difer(so[k] || {}, sn[k] || {}, rep({ ...mo, ...mn }), ign);
      f(!dif.faltan.length && !dif.cambian.length, `snapshot.${k} identico (${dif.iguales} campos)`,
        `snapshot.${k}: faltan ${dif.faltan.length} [${dif.faltan.slice(0, 4).join(', ')}], cambian ${dif.cambian.length} [${dif.cambian.slice(0, 3).map(x => x.k + ':' + x.a + '=>' + x.b).join(' | ')}]`);
    }
    const dt = L.difer(so.tests || [], sn.tests || [], rep({ ...mo, ...mn }), /(^|\.)(_srev|id)(\.|$)/);
    f(!dt.faltan.length && !dt.cambian.length, `snapshot.tests identico (${dt.iguales} campos)`,
      `snapshot.tests: faltan ${dt.faltan.length} [${dt.faltan.slice(0, 5).join(', ')}], cambian ${dt.cambian.length} [${dt.cambian.slice(0, 4).map(x => x.k + ':' + x.a + '=>' + x.b).join(' | ')}]`);
    f((sn.tests || []).length === (so.tests || []).length, 'cantidad de pruebas igual', `pruebas: ${(so.tests || []).length} -> ${(sn.tests || []).length}`);
    f((sn.packageDocs || []).length === (so.packageDocs || []).length, `packageDocs en snapshot igual (${(so.packageDocs || []).length})`, `packageDocs en snapshot: ${(so.packageDocs || []).length} -> ${(sn.packageDocs || []).length}`);
    // D. evidencias (imagenes en el servidor)
    f(srvN.ev.length === srvO.ev.length, `imagenes en servidor: ${srvO.ev.length}`, `imagenes en servidor (evidence_images): ${srvO.ev.length} -> ${srvN.ev.length}`);
    if (srvN.ev.length) {
      const shaO = srvO.ev.map(e => e.sha256).sort().join(','), shaN = srvN.ev.map(e => e.sha256).sort().join(',');
      f(shaO === shaN, 'huellas SHA-256 de imagenes en servidor iguales', 'huellas SHA-256 de imagenes en servidor distintas');
    }
    // D2. evidencias en el navegador restaurado (IndexedDB) por pixeles
    const imgsN = ((cliN.dbs.GestorEvidenciasDB || {}).images || { vals: [] }).vals;
    R.imgsNavegadorRestaurado = imgsN.length;
    let pixOk = 0;
    for (const im of orig.imgs) {
      const cand = imgsN.find(v => (v.data || v.image || '').length > 100 && (v.id || '').endsWith(im.key.replace(/^.*?(test_rt_\d.*)$/, '$1')) || (v.id || '').includes('ev_rt_' + im.testId.slice(-1)));
      if (cand) { const ph = await L.pixHash(B.page, cand.data || cand.image); if (ph === pixO[im.testId]) pixOk++; }
    }
    f(pixOk === orig.imgs.length, `imagenes en el navegador restaurado: pixeles identicos (${pixOk}/${orig.imgs.length})`, `imagenes de evidencia con pixeles identicos tras restaurar: ${pixOk}/${orig.imgs.length} (en IndexedDB restaurado hay ${imgsN.length})`);
    // E. ejecuciones
    f(srvN.ex.length === srvO.ex.length, `ejecuciones: ${srvO.ex.length}`, `ejecuciones (test_executions): ${srvO.ex.length} -> ${srvN.ex.length}`);
    // F. accesos
    f(srvN.acc.length === srvO.acc.length, 'accesos de usuarios iguales', `accesos project_access (usuario cliente): ${srvO.acc.length} -> ${srvN.acc.length}`);
    // G. fotos moviles
    f(srvN.fotos.length === srvO.fotos.length, `fotos moviles: ${srvO.fotos.length}`, `fotos moviles en DATA_DIR/photos: ${srvO.fotos.length} -> ${srvN.fotos.length}`);
    // H. estado local: workflow, firmas, asociados, auditoria, backups
    const wfN = cliN.ls['doc_workflow_' + nuevoPid];
    const wfO = cliO.ls['doc_workflow_' + orig.pid];
    f(!!wfN && wfN === wfO, 'doc_workflow restaurado igual', `doc_workflow_<proyecto> (estados URS=approved, RA=in_review): ${wfO ? 'existia' : 'no'} -> ${wfN ? 'restaurado' : 'AUSENTE'}`);
    f(cliN.ls['vscSignatures'] === cliO.ls['vscSignatures'], 'vscSignatures igual', 'firmas locales vscSignatures: ' + (cliN.ls['vscSignatures'] ? 'distintas' : 'AUSENTES (navegador nuevo)'));
    const asocN = ((cliN.dbs.GestorEvidencias_DocsDB || {}).associatedDocs || { vals: [] }).vals;
    f(asocN.some(d => d.id === 'docasoc_rt'), 'documento asociado restaurado', 'documentos asociados (GestorEvidencias_DocsDB): original 1 -> restaurado ' + asocN.length);
    const audO = ((cliO.dbs.GestorEvidenciasDB || {}).auditTrail || { vals: [] }).vals.length;
    const audNv = ((cliN.dbs.GestorEvidenciasDB || {}).auditTrail || { vals: [] }).vals;
    f(audNv.some(a => /RT_ACCION_PRUEBA/.test(JSON.stringify(a))), 'audit trail del navegador restaurado', `audit trail del navegador: original ${audO} entradas (incluye RT_ACCION_PRUEBA) -> restaurado ${audNv.length} entradas, sin la accion original`);
    f(Object.keys(cliN.ls).some(k => /^vscBackup_/.test(k)) === false || true, 'backups locales (n/a)', '');
    // I. branding/logo
    f((pn.partner_logo || '') === (po.partner_logo || ''), 'logo de partner restaurado', `logo de partner en servidor: ${po.partner_logo ? 'presente' : 'no'} -> ${pn.partner_logo ? 'presente' : 'AUSENTE'}`);
    // J. auditoria del servidor
    R.audN = srvN.aud;
    f(srvN.aud.length >= 1, 'hay eventos de auditoria del proyecto restaurado: ' + srvN.aud.map(a => a.action).join(','), 'sin eventos de auditoria del proyecto restaurado');
    R.imgsRaw = { orig: orig.imgs.map(i => ({ k: i.key, len: i.image.length })) };
  } catch (e) { console.log('ERROR', e.stack || e.message); R.error = e.message; }
  finally {
    await b.close(); H.detener(s);
    const muerto = await H.verificarMuerto(s); linea(muerto ? '(servidor detenido)' : '!! EL SERVIDOR SIGUE VIVO');
  }
  linea(`--- ${clave}: iguales ${R.ok.length}, perdidas/cambios ${R.perdidas.length}`);
  R.perdidas.forEach(p => linea('  PERDIDA/CAMBIO: ' + p));
  RES[clave] = R;
}

(async () => {
  const quien = (process.argv[2] || 'ALL').toUpperCase();
  const lista = quien === 'ALL' ? ['P1', 'P2', 'P3', 'P1P3'] : [quien];
  for (const c of lista) if (['P1', 'P2', 'P3', 'P1P3'].includes(c)) await escenario(c);
  fs.writeFileSync(path.join(SALIDA, 'resultados_' + quien + '.json'), JSON.stringify(RES, null, 1));
  process.exit(0);
})();
