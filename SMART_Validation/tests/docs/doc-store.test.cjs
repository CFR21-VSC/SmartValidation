// Prueba de js/doc-store.js (VS.Docs) en Node puro: vm con window/fetch falsos. No usa servidor.
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const SRC = path.join(__dirname, '..', '..', 'js', 'doc-store.js');

function crear(handler, extra) {
  const pedidos = [];
  const eventos = [];
  const sb = {
    console, setTimeout, Promise, JSON, Date, encodeURIComponent,
    CustomEvent: function (name, init) { this.type = name; this.detail = init && init.detail; },
    fetch: async (url, opts) => {
      const body = opts && opts.body ? (typeof opts.body === 'string' ? JSON.parse(opts.body) : opts.body) : undefined;
      const p = { url, method: (opts && opts.method) || 'GET', body, opts };
      pedidos.push(p);
      const r = await handler(p);
      if (r instanceof Error) throw r;
      return { status: r.status, headers: { get: () => null }, json: async () => r.json };
    },
  };
  Object.assign(sb, extra || {});
  sb.window = sb;
  sb.window.dispatchEvent = (e) => eventos.push(e);
  vm.createContext(sb);
  vm.runInContext(fs.readFileSync(SRC, 'utf8'), sb);
  return { D: sb.VS.Docs, pedidos, eventos };
}
const ok = (json) => ({ status: 200, json: Object.assign({ ok: true }, json) });
const deep = (a, b) => assert.strictEqual(JSON.stringify(a), JSON.stringify(b)); // vm: arreglos de otro realm
const tests = [];
const t = (n, f) => tests.push([n, f]);
const entry = (o) => Object.assign({ type: 'URS', code: 'URS-1', data: { type: 'URS', a: 1 } }, o);

t('1 save nuevo: PUT con expectedRev 0 y content', async () => {
  const { D, pedidos } = crear(() => ok({ id: 1, code: 'URS-1', doc_type: 'URS', rev: 1, changed: true, created: true }));
  const e = entry();
  const r = await D.save('P', e);
  assert.strictEqual(r.ok, true);
  assert.strictEqual(pedidos.length, 1);
  assert.strictEqual(pedidos[0].method, 'PUT');
  assert.ok(pedidos[0].url.endsWith('/api/projects/P/documents/URS?code=URS-1'), pedidos[0].url);
  assert.strictEqual(pedidos[0].body.expectedRev, 0);
  deep(pedidos[0].body.content, e.data);
  assert.strictEqual(e.serverRev, 1);
  assert.strictEqual(D.isDirty(e), false);
});
t('2 tipo en minusculas va en mayusculas', async () => {
  const { D, pedidos } = crear(() => ok({ code: 'PIQ-1', rev: 1 }));
  await D.save('P', entry({ type: 'piq', code: 'PIQ-1' }));
  assert.ok(pedidos[0].url.includes('/documents/PIQ?'), pedidos[0].url);
});
t('3 codigo con caracteres especiales codificado', async () => {
  const { D, pedidos } = crear(() => ok({ rev: 1 }));
  await D.save('P', entry({ code: 'PIQ MOD/01&x' }));
  assert.ok(pedidos[0].url.endsWith('?code=' + encodeURIComponent('PIQ MOD/01&x')), pedidos[0].url);
});
t('4 409 conflict', async () => {
  const { D } = crear(() => ({ status: 409, json: { ok: false, reason: 'conflict', error: 'x', current_rev: 3 } }));
  const e = entry({ serverRev: 1 });
  const r = await D.save('P', e);
  assert.strictEqual(r.ok, false);
  assert.strictEqual(r.reason, 'conflict');
  assert.strictEqual(r.currentRev, 3);
  assert.strictEqual(e.conflict.currentRev, 3);
});
t('5 syncPackage: solo la sucia sin conflicto', async () => {
  const { D, pedidos, eventos } = crear(() => ok({ code: 'B', rev: 2 }));
  const limpia = entry({ code: 'A', serverRev: 1, serverCode: 'A' }); limpia.serverHash = D.hash(limpia.data);
  const sucia = entry({ code: 'B', serverRev: 1, serverCode: 'B', serverHash: 'otro' });
  const enConf = entry({ code: 'C', serverRev: 1, serverCode: 'C', serverHash: 'otro' });
  enConf.conflict = { currentRev: 5, at: 1, hash: D.hash(enConf.data) };
  const r = await D.syncPackage('P', [limpia, sucia, enConf]);
  assert.strictEqual(pedidos.length, 1);
  deep(r.saved, ['B']);
  assert.ok(eventos.length >= 1 && eventos[0].type === 'vs:docs-sync');
});
t('5b conflicto con contenido cambiado se reintenta', async () => {
  const { D, pedidos } = crear(() => ok({ rev: 6 }));
  const e = entry({ code: 'C', serverRev: 1, serverCode: 'C', serverHash: 'otro' });
  e.conflict = { currentRev: 5, at: 1, hash: 'viejo' };
  await D.syncPackage('P', [e]);
  assert.strictEqual(pedidos.length, 1);
});
t('6 dos syncPackage simultaneos no duplican PUT', async () => {
  const { D, pedidos } = crear(async () => { await new Promise(r => setTimeout(r, 10)); return ok({ code: 'URS-1', rev: 1 }); });
  const e = entry();
  const [a, b] = await Promise.all([D.syncPackage('P', [e]), D.syncPackage('P', [e])]);
  assert.strictEqual(pedidos.length, 1);
  assert.ok(a && b);
});
t('7 error de red', async () => {
  const { D } = crear(() => new Error('boom'));
  const e = entry();
  const r = await D.syncPackage('P', [e]);
  assert.strictEqual(r.failed[0].reason, 'network');
  assert.strictEqual(D.isDirty(e), true);
});
t('8 pull: los cinco casos', async () => {
  const H = (c) => c;
  const srvDocs = {
    NUEVO: { rev: 1, content: { n: 1 } },
    ACT: { rev: 5, content: { v: 2 } },
    SUC: { rev: 5, content: { v: 2 } },
    ADOPT: { rev: 2, content: { same: 1 } },
    RESC: { rev: 3, content: { srv: 1 } },
  };
  const { D, pedidos } = crear((p) => {
    if (p.method === 'GET' && /\/documents$/.test(p.url)) {
      return ok({ docs_sig: 's', documents: Object.keys(srvDocs).map(k => ({ code: k, doc_type: 'URS', title: 't' + k, file_name: 'f', doc_version: '1.0', rev: srvDocs[k].rev })) });
    }
    if (p.method === 'GET') { const k = decodeURIComponent(p.url.split('code=')[1]); return ok({ document: { code: k, doc_type: 'URS', rev: srvDocs[k].rev, content: srvDocs[k].content } }); }
    if (p.method === 'PUT') return ok({ code: decodeURIComponent(p.url.split('code=')[1]), rev: 1, created: true });
    return ok({});
  });
  const act = entry({ code: 'ACT', data: { v: 1 }, serverRev: 4, serverCode: 'ACT' }); act.serverHash = D.hash(act.data);
  const suc = entry({ code: 'SUC', data: { v: 'local' }, serverRev: 4, serverCode: 'SUC', serverHash: 'x' });
  const adopt = entry({ code: 'ADOPT', data: { same: 1 } });
  const rescDataOrig = { loc: 1 };
  const resc = entry({ code: 'RESC', data: rescDataOrig });
  const gone = entry({ code: 'GONE', data: { g: 1 }, serverRev: 2, serverCode: 'GONE' }); gone.serverHash = D.hash(gone.data);
  const up = entry({ code: 'LOCALONLY', data: { l: 1 } });
  const people = { type: 'PEOPLE', code: 'PEOPLE', data: { p: 1 } };
  const arr = [act, suc, adopt, resc, gone, up, people];
  const ref = arr;
  const rep = await D.pull('P', arr);
  assert.strictEqual(arr, ref, 'misma referencia');
  assert.ok(rep.updated.includes('NUEVO'), 'nuevo agregado');
  const nuevo = arr.find(e => e.code === 'NUEVO');
  assert.ok(nuevo && nuevo.serverRev === 1 && nuevo.serverCode === 'NUEVO' && nuevo.data.n === 1);
  assert.ok(rep.updated.includes('ACT') && act.data.v === 2 && act.serverRev === 5);
  deep(rep.conflicts, ['SUC']);
  assert.strictEqual(suc.data.v, 'local');
  assert.ok(suc.conflict && suc.conflict.currentRev === 5);
  deep(rep.adopted, ['ADOPT']);
  assert.strictEqual(adopt.serverRev, 2);
  assert.strictEqual(rep.rescued.length, 1);
  assert.strictEqual(rep.rescued[0].code, 'RESC');
  assert.strictEqual(rep.rescued[0].data, rescDataOrig);
  assert.strictEqual(resc.data.srv, 1);
  deep(rep.removed, ['GONE']);
  assert.ok(!arr.includes(gone));
  deep(rep.uploaded, ['LOCALONLY']);
  const put = pedidos.find(p => p.method === 'PUT');
  assert.strictEqual(put.body.expectedRev, 0);
  assert.ok(arr.includes(people));
  assert.strictEqual(pedidos.filter(p => p.method === 'PUT').length, 1);
});
t('8b pull: misma rev no hace nada', async () => {
  const { D, pedidos } = crear((p) => /\/documents$/.test(p.url) ? ok({ documents: [{ code: 'A', doc_type: 'URS', rev: 4 }] }) : ok({}));
  const e = entry({ code: 'A', serverRev: 4, serverCode: 'A', serverHash: 'x' });
  const rep = await D.pull('P', [e]);
  assert.strictEqual(pedidos.length, 1);
  deep(rep.updated.concat(rep.conflicts, rep.removed), []);
});
t('9 PEOPLE nunca se envia', async () => {
  const { D, pedidos } = crear(() => ok({ rev: 1 }));
  await D.syncPackage('P', [{ type: 'PEOPLE', code: 'PEOPLE', data: { p: 1 } }, { type: 'URS', code: 'X' }]);
  assert.strictEqual(pedidos.length, 0);
});
t('10 remove: 404 cuenta como ok; docsSig', async () => {
  const { D, pedidos } = crear((p) => p.method === 'DELETE' ? { status: 404, json: { ok: false, reason: 'not_found', error: 'x' } } : ok({ docs_sig: 'abc' }));
  const r = await D.remove('P', entry());
  assert.strictEqual(r.ok, true);
  assert.strictEqual(pedidos[0].method, 'DELETE');
  assert.strictEqual(await D.docsSig('P'), 'abc');
});
t('11 hash estable e ignora _srev', async () => {
  const { D } = crear(() => ok({}));
  assert.strictEqual(D.hash({ a: 1, b: { c: 2, d: 3 } }), D.hash({ b: { d: 3, c: 2 }, a: 1 }));
  assert.strictEqual(D.hash({ a: 1, _srev: 9 }), D.hash({ a: 1 }));
  assert.notStrictEqual(D.hash({ a: 1 }), D.hash({ a: 2 }));
});

t('12 401: llama al manejo de sesion de Storage, no pierde nada y marca sessionExpired', async () => {
  const llamadas = [];
  const { D } = crear(() => ({ status: 401, json: { ok: false, code: 'SESSION' } }),
    { VS: { Storage: { handleUnauthorized: (j) => llamadas.push(j) } } });
  const e = entry();
  const r = await D.syncPackage('P', [e]);
  assert.strictEqual(r.failed[0].reason, 'unauthorized');
  assert.strictEqual(llamadas.length, 1);
  assert.strictEqual(D.sessionExpired, true);
  assert.strictEqual(D.isDirty(e), true, 'sigue sucia: se reintenta despues del ingreso');
  assert.strictEqual(e.data.a, 1);
});
t('13 cuerpos grandes se comprimen con Storage.gzip; chicos no', async () => {
  const { D, pedidos } = crear(() => ok({ code: 'URS-1', rev: 1 }), { VS: { Storage: { gzip: async () => new Uint8Array([1, 2, 3]) } } });
  await D.save('P', entry({ data: { type: 'URS', big: 'x'.repeat(9000) } }));
  assert.ok(pedidos[0].body instanceof Uint8Array, 'cuerpo gzip');
  assert.strictEqual(pedidos[0].opts.headers['Content-Encoding'], 'gzip');
  await D.save('P', entry({ code: 'B', data: { type: 'URS', a: 1 } }));
  assert.strictEqual(pedidos[1].opts.headers['Content-Encoding'], undefined);
  assert.strictEqual(typeof pedidos[1].opts.body, 'string');
});
t('13b sin gzip disponible (o que devuelve null) se manda sin comprimir', async () => {
  const { D, pedidos } = crear(() => ok({ code: 'URS-1', rev: 1 }), { VS: { Storage: { gzip: async () => null } } });
  await D.save('P', entry({ data: { type: 'URS', big: 'x'.repeat(9000) } }));
  assert.strictEqual(typeof pedidos[0].opts.body, 'string');
});
t('14 reintento identico con rev vieja (ok, changed:false) es guardado correcto', async () => {
  const { D } = crear(() => ok({ code: 'URS-1', rev: 7, changed: false }));
  const e = entry({ serverRev: 2, serverCode: 'URS-1' });
  const r = await D.syncPackage('P', [e]);
  deep(r.saved, ['URS-1']);
  assert.strictEqual(e.serverRev, 7);
  assert.strictEqual(D.isDirty(e), false);
  assert.ok(!e.conflict);
});
t('15 tipos del servidor en minuscula se normalizan a mayuscula', async () => {
  const { D } = crear((p) => /\/documents$/.test(p.url)
    ? ok({ documents: [{ code: 'A', doc_type: 'urs', rev: 1, doc_version: '1' }] })
    : ok({ document: { code: 'A', doc_type: 'urs', rev: 1, content: { z: 1 } } }));
  const arr = [];
  await D.pull('P', arr);
  assert.strictEqual(arr[0].type, 'URS');
  const e = entry({ type: 'urs', code: 'A', serverRev: 1, serverCode: 'A', serverHash: 'x' });
  const arr2 = [e];
  const { D: D2 } = crear((p) => /\/documents$/.test(p.url)
    ? ok({ documents: [{ code: 'A', doc_type: 'URS', rev: 3, doc_version: '1' }] })
    : ok({ document: { code: 'A', doc_type: 'URS', rev: 3, content: { z: 2 } } }));
  e.serverHash = D2.hash(e.data);
  await D2.pull('P', arr2);
  assert.strictEqual(arr2.length, 1, 'misma entrada aunque difiera la caja del tipo');
  assert.strictEqual(e.type, 'URS');
  assert.strictEqual(e.data.z, 2);
});
t('16 pull: documento borrado en el servidor con cambios locales sin subir se rescata, no se pierde', async () => {
  const { D } = crear((p) => /\/documents$/.test(p.url) ? ok({ documents: [] }) : ok({}));
  const sucia = entry({ code: 'G', data: { g: 'mio' }, serverRev: 2, serverCode: 'G', serverHash: 'otro' });
  const limpia = entry({ code: 'H', data: { h: 1 }, serverRev: 2, serverCode: 'H' }); limpia.serverHash = D.hash(limpia.data);
  const arr = [sucia, limpia];
  const rep = await D.pull('P', arr);
  deep(rep.removed.slice().sort(), ['G', 'H']);
  assert.strictEqual(rep.rescued.length, 1);
  assert.strictEqual(rep.rescued[0].code, 'G');
  assert.strictEqual(rep.rescued[0].reason, 'borrada');
  assert.strictEqual(rep.rescued[0].data.g, 'mio');
});
t('17 pull no quita entradas mientras hay una subida en vuelo (alta reciente)', async () => {
  let soltar;
  const espera = new Promise((r) => { soltar = r; });
  const { D } = crear(async (p) => {
    if (p.method === 'PUT') { await espera; return ok({ code: 'NUEVA', rev: 1, created: true }); }
    return ok({ documents: [] });
  });
  const e = entry({ code: 'NUEVA' });
  const sync = D.syncPackage('P', [e]);
  await new Promise((r) => setTimeout(r, 5));
  const arr = [entry({ code: 'NUEVA', serverRev: 1, serverCode: 'NUEVA', serverHash: 'x' })];
  const rep = await D.pull('P', arr);
  assert.strictEqual(arr.length, 1);
  deep(rep.removed, []);
  soltar(); await sync;
});
t('18 pull: trae contenidos con maximo 4 pedidos a la vez', async () => {
  let activos = 0, maxActivos = 0;
  const docs = Array.from({ length: 10 }, (_, i) => ({ code: 'D' + i, doc_type: 'URS', rev: 1, doc_version: '1' }));
  const { D } = crear(async (p) => {
    if (/\/documents$/.test(p.url)) return ok({ documents: docs });
    activos++; maxActivos = Math.max(maxActivos, activos);
    await new Promise((r) => setTimeout(r, 10));
    activos--;
    const k = decodeURIComponent(p.url.split('code=')[1]);
    return ok({ document: { code: k, doc_type: 'URS', rev: 1, content: { k } } });
  });
  const arr = [];
  const rep = await D.pull('P', arr);
  assert.strictEqual(arr.length, 10);
  assert.strictEqual(rep.updated.length, 10);
  assert.ok(maxActivos <= 4 && maxActivos >= 2, 'concurrencia ' + maxActivos);
  assert.strictEqual(arr[3].data.k, 'D3');
});
t('19 pull: si el usuario edita mientras se trae el contenido, no se pisa (conflicto)', async () => {
  const e = entry({ code: 'A', data: { v: 1 }, serverRev: 1, serverCode: 'A' });
  const { D } = crear(async (p) => {
    if (/\/documents$/.test(p.url)) return ok({ documents: [{ code: 'A', doc_type: 'URS', rev: 2, doc_version: '1' }] });
    e.data = { v: 'editado mientras tanto' };
    return ok({ document: { code: 'A', doc_type: 'URS', rev: 2, content: { v: 2 } } });
  });
  e.serverHash = D.hash({ v: 1 });
  const rep = await D.pull('P', [e]);
  deep(rep.conflicts, ['A']);
  assert.strictEqual(e.data.v, 'editado mientras tanto');
  assert.ok(e.conflict);
});

// ── Correccion 1 y 2: reintentos, lista de no guardados y resolucion de conflictos ─────────────
const fallo = (status, reason, extra) => ({ status, json: Object.assign({ ok: false, reason, error: 'texto del servidor' }, extra || {}) });
const sucia = (o) => entry(Object.assign({ code: 'A', serverRev: 1, serverCode: 'A', serverHash: 'otro' }, o || {}));
const PERMANENTES = [['aprobado', 409], ['too_large', 413], ['type_mismatch', 400], ['invalid_code', 400], ['code_taken', 409], ['multi_disabled', 409], ['multi_firmas', 409], ['ambiguous', 409]];

t('20 motivo permanente: queda bloqueada con motivo y huella; no se reintenta hasta que cambie el contenido', async () => {
  for (const [reason, status] of PERMANENTES) {
    const { D, pedidos } = crear(() => fallo(status, reason));
    const e = sucia();
    const r1 = await D.syncPackage('P', [e]);
    assert.strictEqual(pedidos.length, 1, reason);
    assert.strictEqual(e.blocked.reason, reason);
    assert.strictEqual(e.blocked.hash, D.hash(e.data));
    deep(r1.failed.map(f => f.reason), [reason]);
    await D.syncPackage('P', [e]); await D.syncPackage('P', [e]);
    assert.strictEqual(pedidos.length, 1, reason + ': sin reintentos mientras el contenido no cambie');
    e.data = { type: 'URS', a: 2 };
    await D.syncPackage('P', [e]);
    assert.strictEqual(pedidos.length, 2, reason + ': al modificarlo se reintenta una vez');
    assert.strictEqual(e.blocked.hash, D.hash(e.data), 'la huella nueva');
    await D.syncPackage('P', [e]);
    assert.strictEqual(pedidos.length, 2, reason + ': y vuelve a quedar bloqueada');
  }
});
t('21 motivo transitorio: espera creciente 1, 2, 5, 10 min (tope 10) y no se reintenta antes', async () => {
  for (const [status, reason] of [[0, 'network'], [503, 'firmas_sin_dato'], [500, 'internal'], [504, 'timeout']]) {
    let ahora = 1000000;
    const { D, pedidos } = crear(() => (status === 0 ? new Error('red') : fallo(status, reason)));
    D.now = () => ahora;
    const e = sucia();
    const espera = [];
    for (let i = 0; i < 6; i++) {
      await D.syncPackage('P', [e]);
      const n = pedidos.length;
      assert.strictEqual(n, i + 1, reason + ' intento ' + i);
      espera.push((e.retry.nextAt - ahora) / 60000);
      await D.syncPackage('P', [e]);              // otro autoguardado enseguida: no sube
      assert.strictEqual(pedidos.length, n, reason + ' no reintenta en cada autoguardado');
      ahora = e.retry.nextAt;                     // llega la hora
    }
    deep(espera, [1, 2, 5, 10, 10, 10]);
  }
});
t('21b transitoria: el aviso sale una sola vez (los fallos siguientes no vienen marcados como primeros)', async () => {
  let ahora = 0;
  const { D, eventos } = crear(() => new Error('red'));
  D.now = () => ahora;
  const e = sucia();
  await D.syncPackage('P', [e]);
  assert.strictEqual(eventos[0].detail.failed[0].first, true, 'el primero si');
  const antes = eventos.length;
  ahora = e.retry.nextAt; await D.syncPackage('P', [e]);
  const nuevos = eventos.slice(antes).filter(ev => (ev.detail.failed || []).some(f => f.first));
  assert.strictEqual(nuevos.length, 0, 'el segundo fallo no es "first"');
});
t('22 al guardar bien se limpian bloqueo y espera; retryNow las limpia sin esperar', async () => {
  let ok1 = false;
  const { D, pedidos } = crear(() => (ok1 ? ok({ code: 'A', rev: 2 }) : fallo(409, 'aprobado')));
  const e = sucia();
  await D.syncPackage('P', [e]);
  assert.ok(e.blocked);
  ok1 = true;
  await D.syncPackage('P', [e]);
  assert.strictEqual(pedidos.length, 1, 'sigue bloqueada aunque el servidor ya lo permita');
  assert.strictEqual(D.retryNow([e]), 1);
  assert.strictEqual(e.blocked, undefined);
  await D.syncPackage('P', [e]);
  assert.strictEqual(pedidos.length, 2);
  assert.strictEqual(e.blocked, undefined); assert.strictEqual(e.retry, undefined);
  assert.strictEqual(D.isDirty(e), false);
});
t('23 pending: lista que no esta guardado, el estado y el porque', async () => {
  const { D } = crear(() => ok({}));
  const limpia = entry({ code: 'L', serverRev: 1, serverCode: 'L' }); limpia.serverHash = D.hash(limpia.data);
  const conf = sucia({ code: 'C' }); conf.conflict = { currentRev: 3, at: 1, hash: D.hash(conf.data), updatedBy: 'ana', updatedAt: '2026-01-01' };
  const blo = sucia({ code: 'B' }); blo.blocked = { reason: 'aprobado', hash: D.hash(blo.data), error: 'x', at: 1 };
  const viejoBlo = sucia({ code: 'V' }); viejoBlo.blocked = { reason: 'aprobado', hash: 'otra', error: 'x', at: 1 };
  const ret = sucia({ code: 'R' }); ret.retry = { reason: 'network', fails: 2, nextAt: 99, error: 'x' };
  const nueva = entry({ code: 'N' });
  const peo = { type: 'PEOPLE', code: 'PEOPLE', data: { a: 1 } };
  const p = D.pending([limpia, conf, blo, viejoBlo, ret, nueva, peo]);
  deep(p.map(x => x.code + ':' + x.state + ':' + (x.reason || '')), ['C:conflict:conflict', 'B:blocked:aprobado', 'V:pending:', 'R:retry:network', 'N:pending:']);
  assert.strictEqual(p[0].updatedBy, 'ana');
  assert.strictEqual(p[3].nextAt, 99);
});
t('24 409 conflict guarda quien y cuando; 404 en PUT marca documento borrado', async () => {
  const { D } = crear(() => fallo(409, 'conflict', { current_rev: 4, updated_by: 'ana', updated_at: '2026-02-03 10:00:00' }));
  const e = sucia();
  const r = await D.syncPackage('P', [e]);
  assert.strictEqual(e.conflict.updatedBy, 'ana');
  assert.strictEqual(e.conflict.updatedAt, '2026-02-03 10:00:00');
  assert.strictEqual(e.conflict.currentRev, 4);
  deep(r.conflicts, ['A']);
  const { D: D2, pedidos } = crear(() => fallo(404, 'not_found'));
  const e2 = sucia();
  const r2 = await D2.syncPackage('P', [e2]);
  assert.strictEqual(e2.conflict.deleted, true);
  deep(r2.conflicts, ['A']);
  await D2.syncPackage('P', [e2]);
  assert.strictEqual(pedidos.length, 1, 'no se reintenta solo');
});
t('25 overwrite: lee la rev actual con GET y guarda con expectedRev = esa rev', async () => {
  const { D, pedidos } = crear((p) => p.method === 'GET'
    ? ok({ document: { code: 'A', doc_type: 'URS', rev: 7, updated_by: 'ana', updated_at: 'ayer', content: { z: 1 } } })
    : ok({ code: 'A', rev: 8, changed: true }));
  const e = sucia(); e.conflict = { currentRev: 7, at: 1, hash: D.hash(e.data) };
  const r = await D.overwrite('P', e, { shownRev: 7 });
  assert.strictEqual(r.ok, true);
  deep(pedidos.map(p => p.method), ['GET', 'PUT']);
  assert.strictEqual(pedidos[1].body.expectedRev, 7);
  assert.strictEqual(e.serverRev, 8); assert.strictEqual(e.conflict, undefined);
});
t('25b overwrite: si el servidor cambio otra vez, no pisa: devuelve changed con el conflicto actualizado', async () => {
  const { D, pedidos } = crear(() => ok({ document: { code: 'A', doc_type: 'URS', rev: 9, updated_by: 'beto', updated_at: 'hoy', content: { z: 2 } } }));
  const e = sucia(); e.conflict = { currentRev: 7, at: 1, hash: D.hash(e.data), updatedBy: 'ana' };
  const r = await D.overwrite('P', e, { shownRev: 7 });
  assert.strictEqual(r.ok, false); assert.strictEqual(r.reason, 'changed');
  assert.strictEqual(pedidos.length, 1, 'ningun PUT');
  assert.strictEqual(e.conflict.currentRev, 9); assert.strictEqual(e.conflict.updatedBy, 'beto');
});
t('25c overwrite: aprobado se informa; documento borrado (GET 404) se informa', async () => {
  const { D } = crear((p) => p.method === 'GET'
    ? ok({ document: { code: 'A', doc_type: 'URS', rev: 7, content: {} } })
    : fallo(409, 'aprobado'));
  const e = sucia();
  const r = await D.overwrite('P', e, { shownRev: 7 });
  assert.strictEqual(r.reason, 'aprobado');
  assert.strictEqual(e.blocked.reason, 'aprobado');
  const { D: D2, pedidos } = crear(() => fallo(404, 'not_found'));
  const r2 = await D2.overwrite('P', sucia(), { shownRev: 7 });
  assert.strictEqual(r2.reason, 'not_found');
  assert.strictEqual(pedidos.length, 1);
});
t('26 adoptServer reemplaza la copia local por la del servidor y limpia marcas; recreate usa expectedRev 0', async () => {
  const { D, pedidos } = crear((p) => p.method === 'GET'
    ? ok({ document: { code: 'A', doc_type: 'URS', rev: 7, title: 'T', file_name: 'f.json', doc_version: '2', content: { type: 'URS', srv: true } } })
    : ok({ code: 'A', rev: 1, created: true }));
  const e = sucia(); e.conflict = { currentRev: 7, at: 1, hash: 'x' }; e.blocked = { reason: 'aprobado', hash: 'x' }; e.retry = { nextAt: 5 };
  const r = await D.adoptServer('P', e);
  assert.strictEqual(r.ok, true);
  assert.strictEqual(e.data.srv, true); assert.strictEqual(e.serverRev, 7);
  assert.ok(!e.conflict && !e.blocked && !e.retry);
  assert.strictEqual(D.isDirty(e), false);
  const e2 = sucia(); e2.conflict = { deleted: true, at: 1, hash: 'x' };
  const r2 = await D.recreate('P', e2);
  assert.strictEqual(r2.ok, true);
  assert.strictEqual(pedidos[pedidos.length - 1].body.expectedRev, 0);
  assert.ok(!e2.conflict); assert.strictEqual(e2.serverRev, 1);
});

t('27 409 bloqueos_de_coherencia: es permanente, NO es un conflicto de version y lleva la lista del servidor', async () => {
  const lista = [{ tipo: 'id_mal_formado', documento: 'URS', valor: 'URS-1', sugerencia: 'URS-001' }];
  const { D, pedidos, eventos } = crear(() => fallo(409, 'bloqueos_de_coherencia', { blockingIssues: lista }));
  const e = sucia({ code: 'RA-001', type: 'RA' });
  const r1 = await D.syncPackage('P', [e]);
  assert.ok(!e.conflict, 'no se confunde con el conflicto de version');
  deep(r1.conflicts, []);
  deep(r1.failed.map(f => f.reason), ['bloqueos_de_coherencia']);
  deep(r1.failed[0].blockingIssues, lista);
  assert.strictEqual(r1.failed[0].first, true);
  assert.strictEqual(e.blocked.reason, 'bloqueos_de_coherencia');
  deep(e.blocked.blockingIssues, lista);
  assert.ok(D.PERMANENTES.indexOf('bloqueos_de_coherencia') >= 0);
  await D.syncPackage('P', [e]); await D.syncPackage('P', [e]);
  assert.strictEqual(pedidos.length, 1, 'no se reintenta mientras el contenido no cambie');
  const ev = eventos.find(x => x.type === 'vs:docs-sync');
  deep(ev.detail.failed[0].blockingIssues, lista);
  const p = D.pending([e]);
  assert.strictEqual(p[0].state, 'blocked'); assert.strictEqual(p[0].reason, 'bloqueos_de_coherencia');
  deep(p[0].blockingIssues, lista);
});

(async () => {
  let fallos = 0;
  for (const [n, f] of tests) {
    try { await f(); console.log('OK   ' + n); } catch (e) { fallos++; console.log('FAIL ' + n + '\n     ' + (e && e.message)); }
  }
  console.log(`\n${tests.length - fallos}/${tests.length} pruebas OK`);
  process.exit(fallos ? 1 : 0);
})();
