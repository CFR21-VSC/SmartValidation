// Biblioteca de la prueba de ida y vuelta de exportacion/importacion de proyecto (roundtrip_export.e2e.cjs).
// Solo ayudas: arma un proyecto representativo, vuelca el estado (servidor + navegador) y compara.
// No toca codigo de la aplicacion. Reutiliza _helper.cjs sin modificarlo.
process.env.SV_TMP_BASE = process.env.SV_TMP_BASE ||
  'C:/Users/fjbon/AppData/Local/Temp/claude/663062e186c3064a/0d014408-818f-4973-b2cf-66994723645a/scratchpad/rt';
const H = require('./_helper.cjs');
const fs = require('fs'), path = require('path'), crypto = require('crypto');
const { esperar, hasta, sql, getJson } = H;

const FIX = path.resolve(__dirname, '..', '..', 'js', 'validation-suite', 'fixtures');
const TIPOS = ['urs', 'ra', 'ira', 'piq', 'hlra', 'vp'];            // 6 tipos distintos del paquete
const sha = (s) => crypto.createHash('sha256').update(s).digest('hex');

// Variables que apagan cualquier almacenamiento/servicio externo real.
const ENV_AISLADO = { R2_ENDPOINT_URL: '', R2_ACCESS_KEY_ID: '', R2_SECRET_ACCESS_KEY: '', R2_BUCKET_NAME: '',
  RESEND_API_KEY: '', ANTHROPIC_API_KEY: '', FIRMAS_BASE_URL: '', BRIDGE_API_KEY: '', DATABASE_URL: '' };

async function iniciar(etiqueta, extra) { return H.iniciarServidor(etiqueta, { ...ENV_AISLADO, ...(extra || {}) }); }

// Pagina con dialogos aceptados (prompt/confirm) y registro de mensajes.
async function paginaNueva(browser, base, dialogos) {
  const ctx = await browser.newContext({ acceptDownloads: true });
  const page = await ctx.newPage();
  page.on('dialog', d => { (dialogos || []).push(d.type() + ': ' + d.message().slice(0, 140)); d.accept(d.type() === 'prompt' ? d.defaultValue() : undefined).catch(() => {}); });
  page.on('pageerror', e => console.log('     [pageerror] ' + e.message.slice(0, 160)));
  await page.goto(base + '/index.html', { waitUntil: 'domcontentloaded' }); await esperar(2500);
  return { ctx, page };
}

async function crearProyecto(page, nombre) {
  await page.evaluate((n) => window.ValidationSuite.projects.createNew({ name: n }).catch(() => {}), nombre);
  await esperar(3500); await page.waitForLoadState('domcontentloaded');
  const pid = await hasta(() => page.evaluate(() => window.ValidationSuite.projects.getActiveId()), 15000);
  await esperar(2000);
  return pid;
}

function pngLogoDataUrl() { // PNG 2x2 valido (logo de partner de prueba)
  return 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAYAAABytg0kAAAAFElEQVR4nGP8z8Dwn4GBgYGJAQoAHhgCAh6X4CYAAAAASUVORK5CYII=';
}

// Arma el proyecto representativo en la pagina A. Devuelve lo que se necesita para comparar despues.
async function construir(page, s, nombre) {
  const pid = await crearProyecto(page, nombre);
  if (!pid) throw new Error('no se creo el proyecto');
  const docs = TIPOS.map(t => JSON.parse(fs.readFileSync(path.join(FIX, `${t}-drp-sis-001.json`), 'utf8')));
  const ctx = {
    empresa: 'DRP Assurance SA', cliente: 'Cliente Final SRL', nombreSistema: 'Sistema RT', codigoSistema: 'RT-001',
    versionSistema: '2.3', categoriaGamp: '4', tipoSistema: 'LIMS', proveedor: 'Proveedor X', revisor: 'Rev Uno',
    aprobador: 'Apr Dos', auditor: 'Aud Tres', fechaInicio: '2026-11-01', fechaCierre: '2026-12-01', notasProyecto: 'Notas de contexto RT',
    ejecutor: 'Ejecutor Cuatro' };
  const r = await page.evaluate(async ([ctx, docs, logo]) => {
    for (const [k, v] of Object.entries(ctx)) {
      const el = document.getElementById(k); if (!el) continue;
      if (el.tagName === 'SELECT') { const o = Array.from(el.options).find(x => x.value && x.value !== '') ; el.value = o ? o.value : ''; }
      else el.value = v;
      el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true }));
    }
    docs.forEach((d, i) => addPackageDoc(d, { fileName: d.type + '.json' }));
    protocols.push({ id: 'p_rt', code: 'PIQ-RT', name: 'Protocolo RT', finalized: false, type: 'IQ' });
    groups.push({ id: 'g_rt', name: 'Carpeta RT', protocolId: 'p_rt', finalized: false });
    const mk = (i, color) => {
      const c = document.createElement('canvas'); c.width = 900; c.height = 500;
      const g = c.getContext('2d'); g.fillStyle = '#fff'; g.fillRect(0, 0, 900, 500);
      for (let k = 0; k < 40; k++) { g.fillStyle = `hsl(${(k * 37 + i * 90) % 360},60%,50%)`; g.fillRect(20 + k * 20, 30 + (k % 7) * 60, 160, 40); }
      g.fillStyle = color; g.font = '28px sans-serif'; g.fillText('Captura RT ' + i, 40, 480);
      return c.toDataURL('image/png');
    };
    const out = [];
    for (let i = 1; i <= 2; i++) {
      const t = { id: 'test_rt_' + i, tcId: 'TC-IQ-00' + i, name: 'Prueba RT ' + i, groupId: 'g_rt', evidences: [],
        finalized: true, conclusion: 'Conclusion ' + i, resultado: i === 1 ? 'PASA' : 'PASA CON OBSERVACIONES' };
      const ev = { step: 1, uid: 'ev_rt_' + i, description: 'Descripcion evidencia ' + i, operacion: 'Operacion ' + i, resultado: 'PASA',
        executor: 'Ejecutor Cuatro', usuarioPrueba: 'usr' + i, rolPrueba: 'Rol' + i, testCaseRef: t.tcId, criterioRef: 'URS-00' + i,
        captureTimestamp: '2026-11-1' + i + 'T10:00:00.000Z', timestamp: '2026-11-1' + i + 'T10:00:00.000Z', observacion: 'Obs ' + i,
        isEmpty: false, image: mk(i, '#000'), size: 12345, dimensions: '900x500' };
      t.evidences.push(ev); tests.push(t);
      await saveImageToDB(evidenceImageKey(t, ev), ev.image);
      out.push({ testId: t.id, key: evidenceImageKey(t, ev), image: ev.image });
    }
    await saveToStorage();
    const pid = window.ValidationSuite.projects.getActiveId();
    for (const t of tests) await _syncTestExecution(pid, t);
    // estado local "sensible": workflow, firmas locales, documento asociado, audit trail
    localStorage.setItem('doc_workflow_' + pid, JSON.stringify({
      URS: { estado: 'approved', updatedAt: '2026-11-20T10:00:00.000Z', updatedBy: 'Aprobador RT', signatures: [{ role: 'approver', name: 'Apr Dos', at: '2026-11-20T10:00:00.000Z' }] },
      RA: { estado: 'in_review', updatedAt: '2026-11-21T10:00:00.000Z', updatedBy: 'Rev Uno', signatures: [] } }));
    localStorage.setItem('vscSignatures', JSON.stringify([{ id: 'signature_rev_1', role: 'revisor', name: 'Rev Uno', image: logo, timestamp: '2026-11-20T09:00:00.000Z' }]));
    await saveDocToDB({ id: 'docasoc_rt', name: 'manual-proveedor.pdf', type: 'application/pdf', size: 100, category: 'manual',
      data: 'data:application/pdf;base64,JVBERi0xLjQK', uploadedAt: '2026-11-05T10:00:00.000Z' });
    try { await window.AuditTrail.logAction('RT_ACCION_PRUEBA', 'test', 'test_rt_1', { x: 1 }, 'Accion de prueba RT'); } catch (_) {}
    try { createAutoBackup(); } catch (_) {}
    return { pid, imgs: out };
  }, [ctx, docs, pngLogoDataUrl()]);
  // sincronizacion completa (lleva paquete a `documents`), branding, usuario cliente con acceso
  await page.evaluate(async (p) => { const snap = JSON.parse(localStorage.getItem('vscTestsData_v3'));
    return window.VS.Storage.syncSnapshot(p, snap, 'RT proyecto'); }, r.pid);
  await esperar(2500);
  const br = await page.evaluate(async ([p, logo]) => (await fetch(`/api/projects/${p}/branding`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ cliente: 'Partner Logo SA', partner_logo: logo }) })).status, [r.pid, pngLogoDataUrl()]);
  const now = Date.now() / 1000;
  sql(s, "INSERT INTO users (id, username, display_name, email, role, is_active, created_by, created_at, updated_at) VALUES (?,?,?,?,?,1,'rt',?,?)",
    ['u_cli_rt', 'cliente.rt', 'Cliente RT', 'c@rt.test', 'client', now, now]);
  sql(s, "INSERT INTO project_access (user_id, project_id, access_level, granted_by, granted_at) VALUES (?,?,?,?,?)", ['u_cli_rt', r.pid, 'sign', 'rt', now]);
  // foto movil (carpeta DATA_DIR/photos/<proyecto>/)
  const ses = await getJson(`${s.base}/sync/session`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_data: { x: 1 }, project_id: r.pid }) });
  let foto = null;
  if (ses.json && ses.json.token) {
    foto = await getJson(`${s.base}/sync/photo`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: ses.json.token, testId: 'test_rt_1', step: 1, image: r.imgs[0].image.replace('data:image/png', 'data:image/png'), description: 'foto movil RT' }) });
  }
  await esperar(1500);
  return { pid: r.pid, imgs: r.imgs, brandingStatus: br, fotoStatus: foto && foto.status, ctx };
}

// ---- volcados ----
function volcarServidor(s, pid) {
  const proy = sql(s, 'SELECT * FROM projects WHERE id=?', [pid]);
  const docs = sql(s, 'SELECT doc_type, version, status, json_data, created_by FROM documents WHERE project_id=? ORDER BY doc_type', [pid]);
  const ev = sql(s, 'SELECT compound_id, size_bytes, sha256, orig_sha256, data FROM evidence_images WHERE project_id=? ORDER BY compound_id', [pid]);
  const ex = sql(s, 'SELECT test_id, status, notes, observations, evidence_ids, finalized, executed_by FROM test_executions WHERE project_id=? ORDER BY test_id', [pid]);
  const acc = sql(s, 'SELECT u.username, pa.access_level FROM project_access pa JOIN users u ON u.id=pa.user_id WHERE pa.project_id=?', [pid]);
  const aud = sql(s, 'SELECT action, detail, username FROM audit_events WHERE project_id=? ORDER BY id', [pid]);
  const photoDir = path.join(s.tmp, 'photos', pid);
  const fotos = fs.existsSync(photoDir) ? fs.readdirSync(photoDir) : [];
  return { proyecto: proy[0] || null, docs, ev, ex, acc, aud, fotos };
}

async function volcarCliente(page) {
  return page.evaluate(async () => {
    const ls = {}; for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); ls[k] = localStorage.getItem(k); }
    const dbs = {}; const lista = (indexedDB.databases ? await indexedDB.databases() : []);
    for (const info of lista) {
      const db = await new Promise((res, rej) => { const r = indexedDB.open(info.name); r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error); });
      dbs[info.name] = {};
      for (const sn of Array.from(db.objectStoreNames)) {
        const tx = db.transaction(sn, 'readonly'), st = tx.objectStore(sn);
        const [keys, vals] = await Promise.all([new Promise(r => { const q = st.getAllKeys(); q.onsuccess = () => r(q.result); }),
          new Promise(r => { const q = st.getAll(); q.onsuccess = () => r(q.result); })]);
        dbs[info.name][sn] = { keys, vals };
      }
      db.close();
    }
    return { ls, dbs };
  });
}

// ---- comparacion ----
const VOLATIL = /(^|\.)(created_at|updated_at|loadedAt|lastOpenedAt|exportedAt|exportDate|_srev|snapshot_rev|serverRev|lastSaved|timestamp|savedAt|createdAt|updatedAt|executed_at|granted_at|ts|id|folder_path|stats)(\.|$)/;
function aplanar(o, pre, out, ign) {
  out = out || {};
  if (o === null || typeof o !== 'object') { out[pre] = o; return out; }
  if (Array.isArray(o)) { if (!o.length) out[pre] = '[]'; o.forEach((v, i) => aplanar(v, pre + '[' + i + ']', out, ign)); return out; }
  const ks = Object.keys(o); if (!ks.length) out[pre] = '{}';
  ks.forEach(k => { const p = pre ? pre + '.' + k : k; if (ign && ign.test(p)) return; aplanar(o[k], p, out, ign); });
  return out;
}
// Diferencias entre dos objetos (aplanados). `norm` reescribe strings (ids regenerados).
function difer(a, b, norm, ign) {
  const fa = aplanar(a, '', {}, ign), fb = aplanar(b, '', {}, ign);
  const n = (v) => (typeof v === 'string' && norm) ? norm(v) : v;
  const res = { faltan: [], extra: [], cambian: [], iguales: 0 };
  for (const k of Object.keys(fa)) {
    if (!(k in fb)) res.faltan.push(k);
    else if (JSON.stringify(n(fa[k])) !== JSON.stringify(n(fb[k]))) res.cambian.push({ k, a: String(fa[k]).slice(0, 80), b: String(fb[k]).slice(0, 80) });
    else res.iguales++;
  }
  for (const k of Object.keys(fb)) if (!(k in fa)) res.extra.push(k);
  return res;
}

// Pixel-hash de una data URI de imagen, calculado en el navegador (canvas).
async function pixHash(page, dataUri) {
  return page.evaluate(async (u) => {
    if (!u) return null;
    const img = new Image(); await new Promise((r, j) => { img.onload = r; img.onerror = j; img.src = u; });
    const c = document.createElement('canvas'); c.width = img.naturalWidth; c.height = img.naturalHeight;
    const g = c.getContext('2d'); g.drawImage(img, 0, 0);
    const d = g.getImageData(0, 0, c.width, c.height).data;
    const h = await crypto.subtle.digest('SHA-256', d);
    return Array.from(new Uint8Array(h)).map(b => b.toString(16).padStart(2, '0')).join('') + ':' + c.width + 'x' + c.height;
  }, dataUri);
}

module.exports = { H, fs, path, sha, iniciar, paginaNueva, crearProyecto, construir, volcarServidor, volcarCliente, difer, aplanar, pixHash, pngLogoDataUrl,
  FIX, TIPOS, ENV_AISLADO, VOLATIL };
