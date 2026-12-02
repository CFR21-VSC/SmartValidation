// Complemento de roundtrip_export.e2e.cjs: roles, integridad/manipulacion, importar sobre existente, limites, hash del archivo ZIP,
// Tomo III. Solo informa. Uso: node tests/defectos/roundtrip_extra.e2e.cjs [ROLES|TAMPER|EXTRA|ALL]
const L = require('./_rt_lib.cjs');
const { H, fs, path, sha } = L;
const { esperar } = H;
const crypto = require('crypto');
const SALIDA = path.join(process.env.SV_TMP_BASE, 'salida'); fs.mkdirSync(SALIDA, { recursive: true });
const out = {}; const linea = (m) => console.log(m);
const pb = (pw) => { const salt = crypto.randomBytes(16); const dk = crypto.pbkdf2Sync(pw, salt, 600000, 32, 'sha256'); return `pbkdf2_sha256$600000$${salt.toString('hex')}$${dk.toString('hex')}`; };


// Servidor con login real (el helper compartido borra AUTH_SECRET_KEY, por eso se arranca aparte; mismas precauciones de aislamiento).
async function iniciarAuth(etiqueta, extra) {
  const { spawn } = require('child_process'); const net = require('net'); const os = require('os');
  const port = await new Promise(r => { const sv = net.createServer(); sv.listen(0, '127.0.0.1', () => { const p = sv.address().port; sv.close(() => r(p)); }); });
  if ([11294, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const tmp = fs.mkdtempSync(path.join(process.env.SV_TMP_BASE, etiqueta + '_'));
  const env = { ...process.env, ...L.ENV_AISLADO, DB_PATH: path.join(tmp, 't.db'), DATA_DIR: tmp, PORT: String(port), ...extra };
  const log = fs.openSync(path.join(tmp, 'server.log'), 'w');
  const proc = spawn(H.PY, ['-u', 'server.py', String(port)], { cwd: H.SRV, env, stdio: ['ignore', log, log] });
  const base = `http://127.0.0.1:${port}`; let up = false;
  for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/health')).ok) { up = true; break; } } catch (_) {} await esperar(300); }
  if (!up) { H.detener({ proc }); throw new Error('no arranco ' + tmp); }
  return { proc, port, base, tmp, db: path.join(tmp, 't.db') };
}

async function roles() {
  linea('\n===== ROLES =====');
  const env = { AUTH_SECRET_KEY: crypto.randomBytes(32).toString('hex'), ALLOW_NO_AUTH: 'false', ENV: '',
    USER1_NAME: 'adm', USER1_HASH: pb('Passw0rd-adm'), USER1_ROLE: 'admin',
    USER2_NAME: 'aud', USER2_HASH: pb('Passw0rd-aud'), USER2_ROLE: 'auditor',
    USER3_NAME: 'cli', USER3_HASH: pb('Passw0rd-cli'), USER3_ROLE: 'client' };
  const s = await iniciarAuth('roles', env);
  const R = {};
  try {
    const login = async (u, p) => { const r = await fetch(s.base + '/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: u, password: p }) });
      const sc = r.headers.get('set-cookie') || ''; return { status: r.status, cookie: sc.split(';')[0] }; };
    const ses = { adm: await login('adm', 'Passw0rd-adm'), aud: await login('aud', 'Passw0rd-aud'), cli: await login('cli', 'Passw0rd-cli') };
    linea('logins: ' + JSON.stringify(Object.fromEntries(Object.entries(ses).map(([k, v]) => [k, v.status]))));
    const call = async (who, method, url, body) => { const r = await fetch(s.base + url, { method, headers: { 'Content-Type': 'application/json', Cookie: ses[who].cookie }, body: body ? JSON.stringify(body) : undefined });
      let j = null; try { j = await r.json(); } catch (_) {} return { status: r.status, json: j }; };
    const cr = await call('adm', 'POST', '/api/projects', { name: 'Proyecto roles' });
    const pid = cr.json.id; linea('proyecto creado ' + cr.status + ' ' + pid);
    await call('adm', 'PUT', `/api/projects/${pid}/documents/URS`, JSON.parse(fs.readFileSync(path.join(L.FIX, 'urs-drp-sis-001.json'), 'utf8')));
    const uid = H.sql(s, "SELECT id FROM users WHERE username='cli'")[0].id;
    H.sql(s, "INSERT INTO project_access (user_id, project_id, access_level, granted_by, granted_at) VALUES (?,?,?,?,?)", [uid, pid, 'sign', 'rt', Date.now() / 1000]);
    const bundle = (await call('adm', 'GET', `/api/projects/${pid}/export`)).json;
    for (const who of ['adm', 'aud', 'cli']) {
      const e = await call(who, 'GET', `/api/projects/${pid}/export`);
      const i = await call(who, 'POST', '/api/projects/import', bundle);
      R[who] = { export: e.status, import: i.status, importId: i.json && i.json.project_id };
    }
    const sinSesion = await fetch(s.base + `/api/projects/${pid}/export`); R.sinSesion = { export: sinSesion.status };
    const d = {}; for (const who of ['cli', 'aud']) d[who] = (await call(who, 'DELETE', `/api/projects/${pid}`)).status;
    R.delete = d;
    const ev = H.sql(s, "SELECT action, username, project_id FROM audit_events WHERE action LIKE 'project_%' OR action LIKE '%export%' ORDER BY id");
    R.auditoria = ev; linea(JSON.stringify(R, null, 1));
    // el export de un proyecto, esta registrado?
    R.exportAuditado = ev.some(x => /export/i.test(x.action));
    const dd = (await call('adm', 'DELETE', `/api/projects/${pid}`)).status; R.delete.adm = dd;
    R.auditoriaTrasBorrar = H.sql(s, "SELECT action, username, project_id, detail FROM audit_events WHERE action IN ('project_delete','project_import') ORDER BY id");
    linea('exportAuditado=' + R.exportAuditado + ' borrar(adm)=' + dd + ' ' + JSON.stringify(R.auditoriaTrasBorrar));
  } catch (e) { console.log('ERROR', e.stack || e.message); R.error = e.message; }
  finally { H.detener(s); linea((await H.verificarMuerto(s)) ? '(servidor detenido)' : '!! SIGUE VIVO'); }
  out.ROLES = R;
}

async function manipulacion() {
  linea('\n===== INTEGRIDAD / MANIPULACION =====');
  const s = await L.iniciar('tamper'); const b = await H.chromium.launch(); const R = {}; const dl = [];
  try {
    const A = await L.paginaNueva(b, s.base, dl);
    const o = await L.construir(A.page, s, 'RT integridad');
    const f = await new Promise(async (res) => { const [d] = await Promise.all([A.page.waitForEvent('download'), A.page.evaluate(() => { window.vsExportProject(); })]); const p = path.join(SALIDA, 'tamper_base.project.json'); await d.saveAs(p); res(p); });
    const f2 = await new Promise(async (res) => { const [d] = await Promise.all([A.page.waitForEvent('download'), A.page.evaluate((p) => window.ValidationSuite.projects.exportProject(p), o.pid)]); const p = path.join(SALIDA, 'tamper_base_P2.json'); await d.saveAs(p); res(p); });
    const bundle = JSON.parse(fs.readFileSync(f, 'utf8'));
    R.p1_clavesDeIntegridad = Object.keys(bundle).filter(k => /hash|sha|sign|manifest|checksum|hmac/i.test(k));
    R.p1_claves = Object.keys(bundle); const b2 = JSON.parse(fs.readFileSync(f2, 'utf8')); R.p2_claves = Object.keys(b2).concat(Object.keys(b2.project));
    R.p2_clavesDeIntegridad = R.p2_claves.filter(k => /hash|sha|sign|manifest|checksum|hmac/i.test(k));
    // 1) edicion de 1 byte en un documento: se importa sin avisos
    const mod = JSON.parse(JSON.stringify(bundle));
    const urs = mod.documents.find(d => d.docType === 'URS'); const raw = JSON.stringify(urs.content);
    urs.content = JSON.parse(raw.replace('URS-001', 'URS-0O1'));
    // 2) estados falsos: aprobado + workflow con firmas falsas
    mod.documents.forEach(d => { d.status = 'approved'; });
    mod.workflow = { URS: { estado: 'locked', updatedAt: '2020-01-01T00:00:00.000Z', updatedBy: 'Firmante Falso', signatures: [{ role: 'approver', name: 'Firmante Falso', at: '2020-01-01T00:00:00.000Z' }] },
      RA: { estado: 'approved', updatedAt: '2020-01-01T00:00:00.000Z', updatedBy: 'Firmante Falso', signatures: [] } };
    // 3) documentos no validos: contenido arbitrario, tipo invalido, contenido gigante
    mod.documents.push({ docType: 'XXX', version: 99, status: 'draft', content: { hola: 'esto no es un documento GxP' } });
    mod.documents.push({ docType: 'bad type!', content: { a: 1 } });
    mod.documents.push({ docType: 'GRANDE', content: { relleno: 'x'.repeat(5.2 * 1024 * 1024) } });
    mod.project.name = 'Proyecto falsificado';
    const r = await H.getJson(`${s.base}/api/projects/import`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(mod) });
    R.import = { status: r.status, doc_count: r.json && r.json.doc_count, enviados: mod.documents.length, workflowDevuelto: r.json && Object.keys(r.json.workflow || {}) };
    const nuevo = r.json.project_id;
    const filas = H.sql(s, 'SELECT doc_type, status, version, length(json_data) n FROM documents WHERE project_id=? ORDER BY doc_type', [nuevo]);
    R.filasServidor = filas;
    R.contenidoEditado = JSON.parse(H.sql(s, "SELECT json_data FROM documents WHERE project_id=? AND doc_type='URS'", [nuevo])[0].json_data) && /URS-0O1/.test(H.sql(s, "SELECT json_data FROM documents WHERE project_id=? AND doc_type='URS'", [nuevo])[0].json_data);
    R.contenidoArbitrarioAceptado = filas.some(x => x.doc_type === 'XXX');
    R.contenidoGigante = filas.some(x => x.doc_type === 'GRANDE');
    R.auditImport = H.sql(s, "SELECT detail FROM audit_events WHERE action='project_import' AND project_id=?", [nuevo]);
    linea(JSON.stringify(R, null, 1));
    // 4) por la interfaz: el workflow falso queda en el navegador y cambia el estado de documentos
    const tmpf = path.join(SALIDA, 'tamper_falso.project.json');
    mod.documents = mod.documents.filter(d => !['GRANDE'].includes(d.docType)); fs.writeFileSync(tmpf, JSON.stringify(mod));
    const B = await L.paginaNueva(b, s.base, dl);
    const [fc] = await Promise.all([B.page.waitForEvent('filechooser', { timeout: 15000 }), B.page.evaluate(() => { window.vsImportProject(); })]);
    await fc.setFiles(tmpf); await esperar(8000);
    const l = (await H.getJson(`${s.base}/api/projects`)).json.projects; const ids = l.map(p => p.id);
    const nid = ids.find(i => i !== o.pid && i !== nuevo);
    R.ui = await B.page.evaluate((id) => ({ ls: localStorage.getItem('doc_workflow_' + id), estadoURS: (window.DocWorkflow.getState('URS', id) || {}).estado, estadoRA: (window.DocWorkflow.getState('RA', id) || {}).estado, firmas: ((window.DocWorkflow.getState('URS', id) || {}).signatures || []).length }), nid);
    linea('UI importar falsificado: ' + JSON.stringify(R.ui));
    // 5) P2 manipulado: resultados y firmas cambiados + snapshot gigante (>5 MB)
    const m2 = JSON.parse(JSON.stringify(b2)); m2.project.snapshot.tests.forEach(t => { t.resultado = 'PASA'; t.conclusion = 'FALSIFICADO'; t.finalized = true; });
    m2.project.name = 'P2 falsificado'; m2.project.snapshot.projectData = { finalized: true, conclusion: 'Aprobado (falso)', resultado: 'PASA' };
    const e2 = await B.page.evaluate((d) => window.ValidationSuite.projects.importProject(d).then(x => ({ id: x.id, name: x.name })), m2); await esperar(4000);
    const sn = await H.getJson(`${s.base}/api/projects/${e2.id}/snapshot`);
    R.p2_falsificadoAceptado = { id: e2.id, name: e2.name, servidor: sn.json && sn.json.snapshot && sn.json.snapshot.projectData };
    const g = JSON.parse(JSON.stringify(b2)); g.project.snapshot.projectData.conclusion = 'y'.repeat(5.5 * 1024 * 1024); g.project.name = 'P2 gigante';
    const e3 = await B.page.evaluate((d) => window.ValidationSuite.projects.importProject(d).then(x => ({ id: x.id, name: x.name })).catch(er => ({ error: String(er) })), g); await esperar(4000);
    const sn3 = e3.id ? await H.getJson(`${s.base}/api/projects/${e3.id}/snapshot`) : null;
    R.p2_gigante = { importLocal: e3, snapshotEnServidorStatus: sn3 && sn3.status, dialogos: dl.slice(-3) };
    linea('P2 falsificado: ' + JSON.stringify(R.p2_falsificadoAceptado) + '\nP2 gigante: ' + JSON.stringify(R.p2_gigante));
  } catch (e) { console.log('ERROR', e.stack || e.message); R.error = e.message; }
  finally { await b.close(); H.detener(s); linea((await H.verificarMuerto(s)) ? '(servidor detenido)' : '!! SIGUE VIVO'); }
  out.TAMPER = R;
}

async function extra() {
  linea('\n===== EXTRA: importar sobre existente, hash del ZIP de carpeta, Tomo III =====');
  const s = await L.iniciar('extra'); const b = await H.chromium.launch(); const R = {}; const dl = [];
  try {
    const A = await L.paginaNueva(b, s.base, dl);
    const o = await L.construir(A.page, s, 'RT extra');
    const f1 = await new Promise(async (res) => { const [d] = await Promise.all([A.page.waitForEvent('download'), A.page.evaluate(() => { window.vsExportProject(); })]); const p = path.join(SALIDA, 'extra_P1.json'); await d.saveAs(p); res(p); });
    const bundle = JSON.parse(fs.readFileSync(f1, 'utf8'));
    const orig0 = H.volcarServidor ? null : null;
    const antes = L.volcarServidor(s, o.pid);
    const i1 = await H.getJson(`${s.base}/api/projects/import`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(bundle) });
    const i2 = await H.getJson(`${s.base}/api/projects/import`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(bundle) });
    const despues = L.volcarServidor(s, o.pid);
    R.importSobreExistente = { idBundle: bundle.project.id, nuevo1: i1.json.project_id, nuevo2: i2.json.project_id, originalIntacto: JSON.stringify(antes.docs) === JSON.stringify(despues.docs) && antes.ev.length === despues.ev.length,
      proyectosEnServidor: (await H.getJson(`${s.base}/api/projects`)).json.projects.map(p => p.name + ' [' + p.id.slice(0, 14) + ']') };
    // P2 sobre existente
    const f2 = await new Promise(async (res) => { const [d] = await Promise.all([A.page.waitForEvent('download'), A.page.evaluate((p) => window.ValidationSuite.projects.exportProject(p), o.pid)]); const p = path.join(SALIDA, 'extra_P2.json'); await d.saveAs(p); res(p); });
    const e2 = await A.page.evaluate((d) => window.ValidationSuite.projects.importProject(d).then(x => ({ id: x.id, name: x.name })), JSON.parse(fs.readFileSync(f2, 'utf8')));
    R.p2SobreExistente = e2; await esperar(3000);
    // hash del ZIP de carpeta del proyecto (VS.projectFolder)
    R.zipCarpeta = await A.page.evaluate(async () => {
      const VS = window.ValidationSuite; const doc = packageDocs[0].data;
      await VS.projectFolder.saveDoc('RTPKG', doc, 'Firmante RT');
      const { blob, manifest } = await VS.projectFolder.exportZip('RTPKG');
      const zip = await JSZip.loadAsync(blob); const names = Object.keys(zip.files);
      const e = manifest.entries[0]; const txt = await zip.file(e.paths.document).async('string');
      const h = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(txt)))).map(x => x.toString(16).padStart(2, '0')).join('');
      return { archivos: names, hashManifiesto: e.hash, hashRecalculadoDelArchivo: h, coincide: e.hash === h, manifiestoFirmado: names.some(n => /sig|\.p7|\.asc/i.test(n) && !/signature\.json$/.test(n)) };
    });
    // Tomo III (necesita AEX)
    R.tomo3 = await A.page.evaluate(async (aex) => {
      const pkg = packageDocs.slice(); pkg.push({ type: 'AEX', code: aex.document.code, version: '1', title: 'AEX', data: aex });
      const r = await window.ValidationSuite.tomoIII.generate(pkg, { onProgress() {} });
      const zip = await JSZip.loadAsync(r.blob);
      return { archivos: Object.keys(zip.files).slice(0, 12), total: Object.keys(zip.files).length, stats: r.manifest.stats, claves: Object.keys(r.manifest) };
    }, JSON.parse(fs.readFileSync(path.join(L.FIX, 'aex-drp-sis-001.json'), 'utf8'))).catch(e => ({ error: String(e).slice(0, 200) }));
    linea(JSON.stringify(R, null, 1));
  } catch (e) { console.log('ERROR', e.stack || e.message); R.error = e.message; }
  finally { await b.close(); H.detener(s); linea((await H.verificarMuerto(s)) ? '(servidor detenido)' : '!! SIGUE VIVO'); }
  out.EXTRA = R;
}

(async () => {
  const q = (process.argv[2] || 'ALL').toUpperCase();
  if (q === 'ALL' || q === 'ROLES') await roles();
  if (q === 'ALL' || q === 'TAMPER') await manipulacion();
  if (q === 'ALL' || q === 'EXTRA') await extra();
  fs.writeFileSync(path.join(SALIDA, 'extra_' + q + '.json'), JSON.stringify(out, null, 1));
  process.exit(0);
})();
