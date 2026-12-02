// Prueba de js/doc-store.js (VS.Docs) en Node puro: vm con window/fetch falsos. No usa servidor.
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const SRC = path.join(__dirname, '..', '..', 'js', 'doc-store.js');

function crear(handler) {
  const pedidos = [];
  const eventos = [];
  const sb = {
    console, setTimeout, Promise, JSON, Date, encodeURIComponent,
    CustomEvent: function (name, init) { this.type = name; this.detail = init && init.detail; },
    fetch: async (url, opts) => {
      const body = opts && opts.body ? JSON.parse(opts.body) : undefined;
      const p = { url, method: (opts && opts.method) || 'GET', body, opts };
      pedidos.push(p);
      const r = await handler(p);
      if (r instanceof Error) throw r;
      return { status: r.status, headers: { get: () => null }, json: async () => r.json };
    },
  };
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
  const gone = entry({ code: 'GONE', data: { g: 1 }, serverRev: 2, serverCode: 'GONE', serverHash: 'z' });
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

(async () => {
  let fallos = 0;
  for (const [n, f] of tests) {
    try { await f(); console.log('OK   ' + n); } catch (e) { fallos++; console.log('FAIL ' + n + '\n     ' + (e && e.message)); }
  }
  console.log(`\n${tests.length - fallos}/${tests.length} pruebas OK`);
  process.exit(fallos ? 1 : 0);
})();
