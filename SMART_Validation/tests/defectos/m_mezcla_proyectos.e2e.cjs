// M — Contenido de un proyecto subido al servidor bajo el id de OTRO proyecto, y subida de imagenes que ignora el 429.
// Nombres inventados: ningun dato real. Servidor aislado (puerto libre, base y carpeta temporales).
// Describe el comportamiento CORRECTO; antes del arreglo FALLAN las aserciones marcadas [CORRECTO].
//
// Escenarios (la pagina clasica sola, sin marco; el cambio de proyecto recarga la pagina):
//   E0  Proyecto con id `__demo_drp_sis_001__` (antes tratado como "demo retirado"): abrirlo lo deja activo y baja el snapshot UNA vez.
//   E1  Una subida diferida (sondeo de 15 s) ya iba en curso cuando switchTo escribio el snapshot destino: no debe subir el
//       contenido del destino bajo el id del origen.
//   E2  Un guardado de la pagina vieja (autoguardado / accion del usuario) en la ventana entre el cambio de id activo y la recarga:
//       no debe escribir lo de la pagina vieja bajo el id nuevo (ni en el servidor ni en las imagenes).
//   E3  Subida de imagenes pendientes: de a pocas en paralelo y, ante un 429, esperar Retry-After sin seguir insistiendo.
const H = require('./_helper.cjs');
const { ok, info, esperar, hasta } = H;
const J = { 'Content-Type': 'application/json' };

const DEMO = '__demo_drp_sis_001__';
const PRUEBA = 'proj_prueba_alfa';
const INICIAL = 'proj_initial_1700000000000';
// PNG de 1x1 (todas las evidencias usan la misma imagen; lo que importa son las claves)
const PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';
const N_IMG = 20;

const prueba = (pref, i, conImagen) => ({ id: `${pref}_t${i}`, tcId: `TC-${i}`, name: `Prueba ${pref} ${i}`, groupId: `${pref}_g1`, finalized: false,
  evidences: conImagen ? [{ uid: `u${i}`, step: 1, isEmpty: false, hasImage: true, description: 'captura' }] : [] });
const instantanea = (pref, nombre, n, conImagen) => ({ version: '3.0', storageMethod: 'indexeddb',
  systemInfo: { nombreSistema: nombre, codigoSistema: pref.toUpperCase(), cliente: 'Cliente Ficticio' },
  protocols: [{ id: `${pref}_p1`, code: `PIQ-${pref}`, name: 'Protocolo', finalized: false }],
  groups: [{ id: `${pref}_g1`, name: 'Carpeta', protocolId: `${pref}_p1`, finalized: false }],
  tests: Array.from({ length: n }, (_, i) => prueba(pref, i + 1, conImagen)), projectData: {}, packageDocs: [] });

async function sembrar(base, id, nombre, snap) {
  const r = await H.getJson(`${base}/api/projects/${encodeURIComponent(id)}/snapshot`, { method: 'POST', headers: J, body: JSON.stringify({ snapshot: snap, projectName: nombre, baseRev: 0 }) });
  if (r.status !== 200) throw new Error('no se pudo sembrar ' + id + ': ' + r.status + ' ' + JSON.stringify(r.json));
}
const snapServidor = async (base, id) => { const r = await H.getJson(`${base}/api/projects/${encodeURIComponent(id)}/snapshot`); return r.json && r.json.snapshot; };
const idsPruebas = (s) => ((s && s.tests) || []).map(t => t.id).sort().join(',');
const activoEn = (p) => p.evaluate(() => localStorage.getItem('vscActiveProjectId')).catch(() => '(pagina en cambio)');

(async () => {
  const s = await H.iniciarServidor('m');
  const b = await H.chromium.launch();
  try {
    await sembrar(s.base, DEMO, 'Sistema Demo Inventado', instantanea('demo', 'Sistema Demo Inventado', 2, false));
    await sembrar(s.base, PRUEBA, 'Sistema Alfa Inventado', instantanea('alfa', 'Sistema Alfa Inventado', N_IMG, true));
    await sembrar(s.base, INICIAL, 'Proyecto inicial Beta Inventado', instantanea('beta', 'Sistema Beta Inventado', 2, false));
    const original = { [DEMO]: idsPruebas(await snapServidor(s.base, DEMO)), [PRUEBA]: idsPruebas(await snapServidor(s.base, PRUEBA)), [INICIAL]: idsPruebas(await snapServidor(s.base, INICIAL)) };
    info('pruebas sembradas: ' + JSON.stringify(original));

    const ctx = await b.newContext();
    const log = [];
    ctx.on('request', (r) => { try { log.push({ t: Date.now(), m: r.method(), u: new URL(r.url()).pathname, ini: r.postData() ? 1 : 0 }); } catch (_) {} });

    // Compuertas: la recarga (GET /index.html) puede retenerse para ensanchar la ventana del cambio; el /rev del sondeo, tambien.
    let compuertaNav = null;           // promesa que retiene la navegacion mientras exista
    const evEvidencia = { n429: 0, t429: 0, intentos: [], activos: 0, maxActivos: 0, fallar: false };
    const sondeo = { armado: false, p: null };
    await ctx.route(/\/index\.html/, async (route) => { if (compuertaNav) await compuertaNav; await route.continue().catch(() => {}); });
    await ctx.route(/\/api\/projects\/[^/]+\/evidence\/[^/]+\/file$/, async (route) => {
      if (route.request().method() !== 'PUT') return route.continue();
      evEvidencia.intentos.push(Date.now());
      if (evEvidencia.fallar && evEvidencia.n429 === 0) {
        evEvidencia.n429++; evEvidencia.t429 = Date.now();
        return route.fulfill({ status: 429, headers: { 'Retry-After': '3' }, body: '' });
      }
      evEvidencia.activos++; evEvidencia.maxActivos = Math.max(evEvidencia.maxActivos, evEvidencia.activos);
      try { await route.continue(); } finally { evEvidencia.activos--; }
    });
    await ctx.route(/\/api\/projects\/[^/]+\/rev$/, async (route) => {
      const id = decodeURIComponent(new URL(route.request().url()).pathname.split('/')[3] || '');
      if (!sondeo.armado || id !== DEMO) return route.continue();
      sondeo.armado = false;
      await sondeo.p(route);
    });

    const p = await ctx.newPage();
    p.on('dialog', d => d.dismiss().catch(() => {}));
    H.limitarPagina(p);
    p.on('pageerror', e => info('[pageerror] ' + e.message));
    const abrirBase = async () => { await p.goto(s.base + '/index.html?embed=1', { waitUntil: 'domcontentloaded' }); await p.waitForFunction(() => window.SVLegacy, null, { timeout: 60000 }); await esperar(2500); };
    const cambiar = async (id) => {
      await Promise.all([p.waitForNavigation({ waitUntil: 'load', timeout: 60000 }), p.evaluate((i) => { window.ValidationSuite.projects.switchTo(i).catch(() => {}); }, id)]);
      await p.waitForFunction(() => window.SVLegacy && document.readyState === 'complete', null, { timeout: 60000 });
      await esperar(2500);
    };
    const pedidos = (re, desde) => log.filter(x => x.t >= (desde || 0) && re.test(x.m + ' ' + x.u));

    // ---------------- E3: imagenes pendientes (primera apertura de PRUEBA: las imagenes estan en este navegador y no en el servidor) ----------------
    await abrirBase();
    // las imagenes locales de PRUEBA (clave estable <prueba>_evidence_<uid>): IndexedDB del navegador, no el servidor
    await cambiar(PRUEBA);
    await p.evaluate(async ([png, n]) => {
      for (let i = 1; i <= n; i++) await saveImageToDB(`alfa_t${i}_evidence_u${i}`, png, { upload: false });
    }, [PNG, N_IMG]);
    evEvidencia.fallar = true;
    const t0 = Date.now();
    await p.reload({ waitUntil: 'load' });                // al abrir, reconciliarImagenes sube lo que falta (a los 3 s)
    await hasta(() => evEvidencia.n429 > 0, 25000, 200);
    await esperar(5500);
    await hasta(() => evEvidencia.intentos.length >= N_IMG + 1, 40000, 500);
    ok(evEvidencia.n429 === 1, 'E3 el servidor (simulado) devolvio un 429 con Retry-After: 3 a la primera subida (intentos=' + evEvidencia.intentos.length + ')');
    // los pedidos que ya estaban en vuelo cuando llego el 429 (hasta 3 en paralelo) salieron antes de conocerlo: se miran los posteriores
    const despues429 = evEvidencia.intentos.filter(t => t > evEvidencia.t429 + 400);
    const primeraDespues = despues429.length ? Math.min(...despues429) - evEvidencia.t429 : Infinity;
    info(`E3 tras el 429: primer pedido nuevo a los ${primeraDespues === Infinity ? '(ninguno)' : primeraDespues + ' ms'}; maximo en paralelo ${evEvidencia.maxActivos}`);
    ok(primeraDespues >= 2700, '[CORRECTO] E3 tras un 429 no sale ningun pedido de imagen hasta pasado el Retry-After (' + primeraDespues + ' ms)');
    ok(evEvidencia.maxActivos <= 3, 'E3 como mucho 3 subidas de imagen en paralelo (' + evEvidencia.maxActivos + ')');
    // Ritmo: las salidas de subidas de imagen (sin contar las que ya estaban en vuelo al llegar el 429) distan >= ~700 ms entre si
    const salidas = evEvidencia.intentos.slice().sort((x, y) => x - y);
    let minimo = Infinity; for (let i = 1; i < salidas.length; i++) minimo = Math.min(minimo, salidas[i] - salidas[i - 1]);
    let maxMinuto = 0; for (let i = 0; i < salidas.length; i++) maxMinuto = Math.max(maxMinuto, salidas.filter(t => t >= salidas[i] && t < salidas[i] + 60000).length);
    info(`E3 ${salidas.length} pedidos de imagen; separacion minima ${minimo} ms; maximo en 60 s: ${maxMinuto}`);
    ok(salidas.length >= N_IMG && minimo >= 600, '[CORRECTO] E3 las subidas salen con ritmo propio (minimo ' + minimo + ' ms entre dos pedidos)');
    ok(maxMinuto <= 90, '[CORRECTO] E3 como mucho 90 subidas de imagen iniciadas por minuto (' + maxMinuto + ')');
    const subidas = await hasta(async () => { const r = await H.getJson(`${s.base}/api/projects/${PRUEBA}/evidence?index=1`); const n = Object.keys((r.json && r.json.index) || {}).length; return n >= N_IMG ? n : 0; }, 40000, 1000);
    ok(!!subidas, '[CORRECTO] E3 pasada la espera, las ' + N_IMG + ' imagenes llegan al servidor (' + (subidas || 'no llegaron') + ')');
    evEvidencia.fallar = false;

    // ---------------- E0: abrir el proyecto con id de "demo retirado" ----------------
    const a0 = log.length;
    await cambiar(DEMO);
    const act0 = await activoEn(p);
    const bajadas = pedidos(/^GET \/api\/projects\/__demo_drp_sis_001__\/snapshot$/, 0).filter((x, i) => log.indexOf(x) >= a0).length;
    ok(act0 === DEMO, '[CORRECTO] E0 el proyecto con id de demo queda como proyecto activo al abrirlo (activo=' + act0 + ')');
    ok(bajadas <= 1, '[CORRECTO] E0 el snapshot del proyecto se baja una sola vez al abrirlo (' + bajadas + ')');
    const tDemo = await p.evaluate(() => (typeof tests !== 'undefined' ? tests.map(t => t.id).sort().join(',') : null));
    ok(tDemo === original[DEMO], 'E0 la pagina muestra las pruebas del proyecto demo (' + tDemo + ')');

    // ---------------- E1: sondeo en vuelo mientras se cambia DEMO -> PRUEBA ----------------
    info('E1: se espera el sondeo de 15 s con el cambio de proyecto en medio');
    sondeo.p = async (route) => {
      let soltar; compuertaNav = new Promise(r => { soltar = r; });
      p.evaluate((i) => { window.ValidationSuite.projects.switchTo(i).catch(() => {}); }, PRUEBA).catch(() => {});
      await hasta(async () => (await activoEn(p)) === PRUEBA, 20000, 100);
      await route.continue().catch(() => {});       // el sondeo sigue ahora, con el snapshot destino ya escrito
      setTimeout(() => { soltar(); compuertaNav = null; }, 4500);
    };
    sondeo.armado = true;
    await hasta(() => !sondeo.armado, 40000, 200);
    await p.waitForNavigation({ waitUntil: 'load', timeout: 60000 }).catch(() => {});
    await esperar(5000);
    const sDemo = await snapServidor(s.base, DEMO), sP1 = await snapServidor(s.base, PRUEBA);
    ok(idsPruebas(sDemo) === original[DEMO], '[CORRECTO] E1 el proyecto demo en el servidor conserva SUS pruebas (' + idsPruebas(sDemo) + ')');
    ok(idsPruebas(sP1) === original[PRUEBA], 'E1 el proyecto alfa en el servidor conserva sus pruebas');
    ok(((sDemo && sDemo.systemInfo) || {}).nombreSistema === 'Sistema Demo Inventado', '[CORRECTO] E1 el proyecto demo conserva su nombre de sistema (' + ((sDemo && sDemo.systemInfo) || {}).nombreSistema + ')');

    // ---------------- E2: guardado de la pagina vieja dentro de la ventana del cambio PRUEBA -> INICIAL ----------------
    await abrirBase();
    ok((await activoEn(p)) === PRUEBA, 'E2 precondicion: el proyecto activo es el alfa');
    const a2 = Date.now();
    let soltar2; compuertaNav = new Promise(r => { soltar2 = r; });
    p.evaluate((i) => { window.ValidationSuite.projects.switchTo(i).catch(() => {}); }, INICIAL).catch(() => {});
    await hasta(async () => (await activoEn(p)) === INICIAL, 20000, 100);
    // La pagina vieja (con las pruebas del alfa en memoria) hace un guardado normal: autoguardado, edicion, etc.
    await p.evaluate(() => saveToStorage()).catch(() => {});
    await esperar(3000);
    soltar2(); compuertaNav = null;
    await p.waitForNavigation({ waitUntil: 'load', timeout: 60000 }).catch(() => {});
    await p.waitForFunction(() => window.SVLegacy && document.readyState === 'complete', null, { timeout: 60000 }).catch(() => {});
    await esperar(9000);             // pasa la reconciliacion de imagenes (3 s) y los reintentos
    const sIni = await snapServidor(s.base, INICIAL), sP2 = await snapServidor(s.base, PRUEBA);
    ok(idsPruebas(sIni) === original[INICIAL], '[CORRECTO] E2 el proyecto inicial en el servidor conserva SUS pruebas (' + idsPruebas(sIni) + ')');
    ok(idsPruebas(sP2) === original[PRUEBA], 'E2 el proyecto alfa conserva sus pruebas');
    const ajenas = log.filter(x => x.t >= a2 && x.m === 'PUT' && x.u.indexOf(`/api/projects/${INICIAL}/evidence/`) === 0 && x.u.indexOf('alfa_t') >= 0);
    ok(ajenas.length === 0, '[CORRECTO] E2 ninguna imagen de pruebas del alfa se sube bajo el id del proyecto inicial (' + ajenas.length + ')');
    const idx = await H.getJson(`${s.base}/api/projects/${INICIAL}/evidence?index=1`);
    ok(Object.keys((idx.json && idx.json.index) || {}).filter(k => k.indexOf('alfa_t') >= 0).length === 0, '[CORRECTO] E2 el servidor no tiene imagenes del alfa bajo el proyecto inicial');
    ok((await activoEn(p)) === INICIAL, 'E2 la pagina quedo en el proyecto inicial');
  } catch (e) { console.log('ERROR', e.stack || e.message); ok(false, 'el script fallo antes de terminar: ' + (e.message || e)); }
  finally {
    await b.close(); H.detener(s);
    const muerto = await H.verificarMuerto(s); console.log(muerto ? '(servidor detenido)' : '!! EL SERVIDOR SIGUE VIVO');
  }
  process.exit(H.resumen() ? 1 : 0);
})();
