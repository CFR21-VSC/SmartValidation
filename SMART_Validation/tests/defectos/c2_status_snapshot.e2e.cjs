// C2 — El snapshot completo pisa `status` con draft.
// ESTADO: las aserciones de C2 PASAN contra el server.py del worktree (arreglo en curso) y FALLAN contra HEAD
// (SV_SRV_DIR=<export de HEAD>). La ultima asercion ([EXTRA]) HOY FALLA en ambos: un snapshot completo reescribe el
// contenido de un documento 'approved' sin cambiar su estado ni su version (hallazgo nuevo, no es C2).
// Describe el comportamiento CORRECTO: un guardado completo del cliente (que no manda estado por documento) no cambia
// el estado que el servidor ya tenia (p. ej. needs_revision). Solo API: el cliente real no manda `status` en sus entradas.
const H = require('./_helper.cjs');
const { ok, info, esperar } = H;
const J = { 'Content-Type': 'application/json' };

(async () => {
  const s = await H.iniciarServidor('c2');
  const b = await H.chromium.launch();
  try {
    info('servidor probado desde: ' + H.SRV);
    const mk = await H.getJson(s.base + '/api/projects', { method: 'POST', headers: J, body: JSON.stringify({ name: 'C2', system_name: 'C2-001', cliente: 'X', gamp_category: '4' }) });
    const P = mk.json.id;
    const full = async (docs) => {
      const rev = (await H.getJson(`${s.base}/api/projects/${P}/rev`)).json;
      const snap = { version: '3.0', systemInfo: { systemName: 'C2-001' }, protocols: [], groups: [], tests: [], projectData: {}, packageDocs: docs };
      return H.getJson(`${s.base}/api/projects/${P}/snapshot`, { method: 'POST', headers: J, body: JSON.stringify({ snapshot: snap, projectName: 'C2', baseRev: rev && rev.rev || 0 }) });
    };
    // el `type` del contrato tiene que coincidir con el tipo de la ruta/entrada (el servidor rechaza type_mismatch)
    const contratoDe = (type, code, titulo) => Object.assign(H.docUrs(code, ['URS-001'], titulo), { type });
    const entrada = (type, code, titulo, extra) => Object.assign({ type, code, version: '1.0', title: titulo, data: contratoDe(type, code, titulo), fileName: type + '.json', loadedAt: new Date().toISOString() }, extra || {});
    const estado = (t) => H.sql(s, 'SELECT status, version, json_data FROM documents WHERE project_id=? AND doc_type=?', [P, t])[0];

    ok((await full([])).status === 200, 'alta del proyecto con snapshot vacio');
    // 1) el documento existe y queda en needs_revision (lo pone el flujo de revision via PUT)
    let r = await H.getJson(`${s.base}/api/projects/${P}/documents/URS`, { method: 'PUT', headers: J, body: JSON.stringify({ status: 'needs_revision', content: H.docUrs('URS-DOC', ['URS-001'], 'v1') }) });
    ok(r.status === 200 && estado('URS').status === 'needs_revision', 'precondicion: URS en needs_revision (PUT)');

    // 2) guardado completo del cliente real: la entrada NO trae `status`
    r = await full([entrada('URS', 'URS-DOC', 'editado por el cliente')]);
    ok(r.status === 200, 'guardado completo aceptado (' + r.status + ')');
    let e = estado('URS');
    info('estado tras el snapshot completo: ' + e.status);
    ok(e.status === 'needs_revision', '[CORRECTO] el snapshot completo conserva needs_revision (el cliente no manda estado)');
    ok(e.json_data.includes('editado por el cliente'), 'el contenido si se actualizo desde el snapshot');

    // 3) el cliente manda explicitamente un estado: se respeta pero se normaliza (nunca 'approved')
    r = await full([entrada('URS', 'URS-DOC', 'otra', { status: 'approved' })]);
    e = estado('URS'); info('cliente manda status=approved -> servidor guarda: ' + e.status);
    ok(e.status !== 'approved', 'un cliente no puede aprobar via snapshot (queda ' + e.status + ')');

    // 4) EXTRA: documento APROBADO en el servidor (se marca en la base aislada, como hace Firmas) y llega un snapshot completo
    const putFrs = await H.getJson(`${s.base}/api/projects/${P}/documents/FRS`, { method: 'PUT', headers: J, body: JSON.stringify({ status: 'draft', content: contratoDe('FRS', 'FRS-DOC', 'FRS aprobado v1') }) });
    ok(putFrs.status === 200, 'precondicion [EXTRA]: FRS creado por PUT (' + putFrs.status + ')');
    H.sql(s, "UPDATE documents SET status='approved' WHERE project_id=? AND doc_type='FRS'", [P]);
    const antes = estado('FRS');
    ok(antes && antes.status === 'approved', 'precondicion [EXTRA]: FRS marcado aprobado en la base');
    await full([entrada('URS', 'URS-DOC', 'x'), entrada('FRS', 'FRS-DOC', 'FRS PISADO por el snapshot')]);
    const desp = estado('FRS');
    info(`EXTRA documento aprobado: estado ${antes.status}->${desp.status}, version ${antes.version}->${desp.version}, contenido cambiado: ${antes.json_data !== desp.json_data}`);
    ok(!(desp.status === 'approved' && antes.json_data !== desp.json_data),
       '[EXTRA, CORRECTO] un snapshot no reescribe el contenido de un documento aprobado dejandolo "aprobado" (PUT si abre un ciclo nuevo y sube la version)');
  } catch (e) { console.log('ERROR', e.stack || e.message); process.exitCode = 1; ok(false, 'el script fallo antes de terminar todas las comprobaciones: ' + (e.message || e)); }
  finally {
    await b.close(); H.detener(s);
    const muerto = await H.verificarMuerto(s); console.log(muerto ? '(servidor detenido)' : '!! EL SERVIDOR SIGUE VIVO');
  }
  process.exit(H.resumen() ? 1 : 0);
})();
