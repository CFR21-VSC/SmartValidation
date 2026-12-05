// ZIP de imagenes («Raw Data», executeZipExport en js/logica-modular.js): rutas unicas, faltantes declaradas, rotulos honestos.
// Carga la funcion real desde el fuente (sin navegador ni servidor) con el DOM y los datos del gestor simulados. Datos inventados.
// Uso: node tests/docs/zip-raw-data.test.cjs
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const RAIZ = path.resolve(__dirname, '..', '..');
const JSZip = require(path.join(RAIZ, 'lib', 'jszip.min.js'));
const C = require(path.join(RAIZ, 'js', 'validation-suite', 'core', 'aex-custodia.js'));

let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };

const fuente = fs.readFileSync(path.join(RAIZ, 'js', 'logica-modular.js'), 'utf8').replace(/\r\n/g, '\n');
const ini = fuente.indexOf('async function executeZipExport()');
const fin = fuente.indexOf('\n/* ====', ini);
if (ini < 0 || fin < 0) { console.log('FALLA no se encontro executeZipExport'); process.exit(1); }
const codigo = fuente.slice(ini, fin);

const PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';
const png = (n) => PNG + '';   // misma imagen: lo que se cuenta son archivos, no contenido

async function correr(escenario) {
  const el = (extra) => Object.assign({ style: {}, value: '', checked: true, disabled: false, textContent: '' }, extra || {});
  const els = {
    zipFileName: el({ value: 'RawData_prueba' }), zipScope: el({ value: escenario.scope || 'all' }),
    zipIncludeMetadata: el(), zipIncludeIndex: el(), zipFolderChoice: el({ value: escenario.folderId || '' }),
    zipProgress: el(), zipProgressBar: el(), zipProgressText: el(), btnExportZip: el(), projectName: el({ value: 'Proyecto de prueba' })
  };
  const avisos = []; let blobGuardado = null;
  const ctx = {
    console, JSZip, Blob, URL, setTimeout, Promise, Date, JSON, String, Math,
    document: { getElementById: (id) => els[id] || null, createElement: () => ({ click() {} }), body: { appendChild() {}, removeChild() {} } },
    window: {
      ValidationSuite: { aexCustodia: C },
      showSaveFilePicker: async () => ({ createWritable: async () => ({ write: async (b) => { blobGuardado = b; }, close: async () => {} }) })
    },
    showNotification: (m, t) => avisos.push({ m, t }), closeModal() {}, showModal() {},
    groups: escenario.groups, protocols: escenario.protocols, tests: escenario.tests,
    loadEvidenceImage: async (t, e) => { if (e.demora) await new Promise((r) => setTimeout(r, e.demora)); if (e.fallar) throw new Error('almacenamiento no disponible'); return e.cargable || null; },
    imagenAPng: async (x) => x
  };
  vm.createContext(ctx);
  vm.runInContext(codigo + '\nthis.__f = executeZipExport;', ctx);
  await ctx.__f();
  const zip = blobGuardado ? await JSZip.loadAsync(Buffer.from(await blobGuardado.arrayBuffer())) : null;
  return { zip, avisos, indice: ctx.window._lastZipIndex || '' };
}

const ev = (step, desc, extra) => Object.assign({ step, description: desc, image: png(), resultado: 'PASA', timestamp: 1764000000000 }, extra || {});

(async () => {
  // ---------- Z1: rutas unicas ----------
  {
    const protocols = [{ id: 'p1', code: 'PROT-1' }];
    const groups = [{ id: 'g1', name: 'Modulo de acceso', protocolId: 'p1' }, { id: 'g2', name: 'Modulo/de acceso', protocolId: 'p1' }];
    const largo = 'Verificar el acceso de usuarios con perfil restringido al modulo ';
    const tests = [
      { id: 'test_1_aaaaaa', tcId: 'TC-OQ-001', name: 'Login / OK', groupId: 'g1', evidences: [ev(1, 'Pantalla inicial'), ev(1, 'Pantalla inicial'), ev(2, 'Otra')] },
      { id: 'test_2_bbbbbb', tcId: 'TC-OQ-002', name: 'Login ? OK', groupId: 'g1', evidences: [ev(1, 'Pantalla inicial')] },
      { id: 'test_3_cccccc', tcId: 'TC-OQ-003', name: 'Login / OK', groupId: 'g2', evidences: [ev(1, 'Pantalla inicial')] },
      { id: 'test_4_dddddd', tcId: 'TC-OQ-004', name: largo + 'A', groupId: 'g1', evidences: [ev(1, 'x')] },
      { id: 'test_5_eeeeee', tcId: '', name: largo + 'B', groupId: 'g1', evidences: [ev(1, 'x')] }
    ];
    const total = tests.reduce((s, t) => s + t.evidences.length, 0);
    const r = await correr({ groups, protocols, tests });
    const imgs = Object.keys(r.zip.files).filter((n) => /\.png$/.test(n));
    ok(imgs.length === total, `Z1: el ZIP trae las ${total} imagenes sin pisar ninguna (trae ${imgs.length})`);
    const n = (r.avisos.map((a) => a.m).join(' ').match(/(\d+) imagenes/) || [])[1];
    ok(Number(n) === imgs.length, `Z1: el aviso (${n}) coincide con los archivos del ZIP (${imgs.length})`);
    const metas = Object.keys(r.zip.files).filter((x) => /_metadata\.json$/.test(x));
    ok(metas.length === tests.length, `Z1: un _metadata.json por prueba (${metas.length} de ${tests.length})`);
    let sumaMeta = 0; for (const m of metas) sumaMeta += JSON.parse(await r.zip.file(m).async('string')).evidences.length;
    ok(sumaMeta === total, `Z1: los _metadata.json suman las ${total} evidencias (suman ${sumaMeta})`);
  }

  // ---------- Z2: faltantes, rotulos, fecha, alcance ----------
  {
    const protocols = [{ id: 'p1', code: 'PROT-1' }];
    const groups = [{ id: 'g1', name: 'Carpeta', protocolId: 'p1' }];
    const tests = [{ id: 'test_9_zzzzzz', tcId: 'TC-OQ-009', name: 'Caso con faltantes', groupId: 'g1', evidences: [
      ev(1, 'Buena'),
      { step: 2, description: 'Sin imagen en el servidor', hasImage: true, id: 'EV-77', resultado: 'PASA' },
      { step: 3, description: 'Almacenamiento caido', hasImage: true, fallar: true, resultado: 'PASA' },
      ev(4, 'Ultima captura', { resultado: '', timestamp: 'no-es-fecha' })
    ] }];
    const r = await correr({ groups, protocols, tests });
    const msg = r.avisos.map((a) => a.m).join(' | ');
    ok(/2 de 4 imagenes; faltan 2/.test(msg), 'Z2: el aviso dice «2 de 4 imagenes; faltan 2» (dice: ' + msg + ')');
    const f = r.zip.file('FALTANTES.txt');
    ok(!!f, 'Z2: el ZIP incluye FALTANTES.txt');
    if (f) {
      const t = await f.async('string');
      ok(/Caso con faltantes/.test(t) && /EV-77/.test(t) && /almacenamiento no disponible/.test(t) && /(paso|Paso)\D{0,3}2/.test(t) && /(paso|Paso)\D{0,3}3/.test(t), 'Z2: FALTANTES.txt nombra caso, paso, identificador y motivo de cada una');
    }
    ok(/Resultado: Sin resultado/.test(r.indice) && (r.indice.match(/Resultado: PASA/g) || []).length === 1, 'Z2: la evidencia sin resultado se rotula «Sin resultado» en el indice (no «PASA»)');
    const metaTxt = await r.zip.file(Object.keys(r.zip.files).find((x) => /_metadata\.json$/.test(x))).async('string');
    const ev4 = (JSON.parse(metaTxt).evidences || []).find((e) => e.step === 4);
    ok(ev4 && ev4.resultado === 'Sin resultado', 'Z2: el metadata dice «Sin resultado» para la que no tiene resultado (dice: ' + (ev4 && ev4.resultado) + ')');
    ok(!/Invalid Date/.test(r.indice) && /Fecha: —/.test(r.indice), 'Z2: la fecha invalida sale «—», no «Invalid Date»');
    ok(!/\p{Extended_Pictographic}/u.test(r.indice), 'Z2: el indice no lleva emojis');
  }
  {
    const r = await correr({ scope: 'folder', folderId: '', groups: [{ id: 'g1', name: 'C', protocolId: 'p1' }], protocols: [{ id: 'p1', code: 'P' }],
      tests: [{ id: 't1', tcId: 'TC-1', name: 'x', groupId: 'g1', evidences: [ev(1, 'a')] }] });
    ok(r.zip === null, 'Z2: alcance «carpeta» sin carpeta elegida no exporta nada');
    ok(r.avisos.some((a) => /carpeta/i.test(a.m)), 'Z2: ... y avisa que falta elegir la carpeta');
  }
  // ---------- Z3: STORE para las imagenes, orden y faltantes intactos con carga en paralelo ----------
  {
    const protocols = [{ id: 'p1', code: 'PROT-1' }];
    const groups = [{ id: 'g1', name: 'Carpeta', protocolId: 'p1' }];
    // Las primeras tardan mas que las ultimas (en paralelo terminan en otro orden); la del medio falla; dos comparten paso y descripcion.
    const evs = [];
    for (let i = 1; i <= 9; i++) {
      if (i === 5) evs.push({ step: 5, description: 'Falla del medio', hasImage: true, fallar: true, demora: 5, id: 'EV-5', resultado: 'PASA' });
      else evs.push({ step: i === 7 ? 6 : i, description: (i === 6 || i === 7) ? 'Paso 6 repetido' : 'Paso ' + i, hasImage: true, cargable: PNG, demora: (10 - i) * 4, resultado: 'PASA', timestamp: 1764000000000 });
    }
    const tests = [{ id: 'test_1_aaaaaa', tcId: 'TC-OQ-001', name: 'Caso en paralelo', groupId: 'g1', evidences: evs }];
    const r = await correr({ groups, protocols, tests });
    const imgs = Object.keys(r.zip.files).filter((n) => /\.png$/.test(n));
    ok(imgs.length === 8, `Z3: 8 imagenes en el ZIP (la del medio falta) (${imgs.length})`);
    const pngBytes = Buffer.from(PNG.split(',')[1], 'base64');
    let stores = 0, iguales = 0;
    for (const n of imgs) {
      if (r.zip.files[n]._data.compression.magic === '\x00\x00') stores++;
      if (Buffer.compare(await r.zip.file(n).async('nodebuffer'), pngBytes) === 0) iguales++;
    }
    ok(stores === imgs.length, `Z3: las imagenes van en STORE (${stores} de ${imgs.length})`);
    ok(iguales === imgs.length, 'Z3: el contenido de cada imagen es el original');
    const meta = JSON.parse(await r.zip.file(Object.keys(r.zip.files).find((x) => /_metadata\.json$/.test(x))).async('string'));
    ok(JSON.stringify(meta.evidences.map((e) => e.step)) === JSON.stringify([1, 2, 3, 4, 6, 6, 8, 9]), 'Z3: el orden de los pasos en el metadata es el original (' + meta.evidences.map((e) => e.step).join(',') + ')');
    ok(meta.evidences.map((e) => e.file).filter((f) => /Paso 6 repetido/.test(f)).join() === 'PASO_006_Paso 6 repetido.png,PASO_006_Paso 6 repetido_2.png', 'Z3: el nombre repetido recibe el sufijo _2 en orden');
    const f = await r.zip.file('FALTANTES.txt').async('string');
    ok(/1\. Caso: TC-OQ-001/.test(f) && /EV-5/.test(f) && /almacenamiento no disponible/.test(f) && !/2\. Caso/.test(f), 'Z3: FALTANTES.txt declara solo la imagen del medio, con su motivo');
    ok(/Incluidas: 8 de 9\. Faltan: 1\./.test(f), 'Z3: el conteo de faltantes es el de siempre');
    const orden = r.indice.split('\n').filter((l) => /Archivo:/.test(l)).map((l) => l.trim());
    ok(orden.length === 8 && /PASO_001/.test(orden[0]) && /PASO_009/.test(orden[7]), 'Z3: el indice lista los archivos en el orden original');
  }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTodo OK');
  process.exit(fallos ? 1 : 0);
})().catch((e) => { console.error('ERROR', e); process.exit(2); });
