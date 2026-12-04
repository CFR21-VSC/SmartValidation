// Defecto de produccion: proyecto grande, navegador sin lugar, "Esta copia esta desactualizada" que vuelve a salir
// despues de "Actualizar desde el servidor" (POST /snapshot 409 en bucle).
//  S1. Navegador con lugar: tras "Actualizar desde el servidor" el siguiente guardado se acepta (sin 409).
//  S2. Navegador casi lleno (no entra la copia base de sincronizacion): lo mismo. La revision del servidor se guarda
//      aunque la base no entre, y el siguiente guardado sale completo con la revision correcta.
//  S3. Navegador sin lugar ni para la copia de trabajo: el usuario ve un mensaje claro (no un bucle) y el servidor no se pisa.
//  S4. Navegador lleno: la edicion A no entra en la copia local pero SI sube al servidor; se recarga la pestana (copia vieja) y
//      se edita B. La revision persistida no puede quedar mas nueva que la copia local: el servidor NUNCA pierde la edicion A
//      y el usuario ve el aviso de copia desactualizada.
//  S5. Navegador lleno: la edicion no entra en la copia local pero SI debe subir al servidor (antes se subia la copia vieja de
//      disco y el aviso "se sigue guardando en el servidor" era falso); tras recargar, la pantalla muestra el cambio.
//  Se imprimen los pesos de vscTestsData_v3, _baseSnap_ y _localBackup_ con un proyecto de ~72 pruebas y ~493 evidencias.
// Servidor aislado (base temporal, puerto alto libre). Un solo Chromium.
const { spawn } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), net = require('net');

const SRV = path.resolve(__dirname, '..', '..');
const { chromium, pythonExe } = require(path.resolve(SRV, 'tests', '_playwright.cjs'));
const { listoOFalla } = require(path.resolve(SRV, 'tests', '_listo.cjs'));
const PY = pythonExe();
const prueba = (p) => new Promise(r => { const s = net.createServer(); s.once('error', () => r(false)); s.listen(p, '127.0.0.1', () => s.close(() => r(true))); });
const libre = async () => { const d = Number(process.env.SV_PUERTO_BASE) || 12990; for (let p = d; p < d + 40; p++) if (await prueba(p)) return p; throw new Error('sin puerto libre'); };
const esperar = (ms) => new Promise(r => setTimeout(r, ms));
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
async function hasta(fn, ms = 15000, paso = 250) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { try { const v = await fn(); if (v) return v; } catch (_) {} await esperar(paso); }
  return null;
}

(async () => {
  const port = await libre();
  if ([11294, 11295, 8090, 8765].includes(port)) throw new Error('puerto prohibido');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_desact_'));
  const env = { ...process.env, DATA_DIR: tmp, DB_PATH: path.join(tmp, 't.db'), ALLOW_NO_AUTH: 'true', PORT: String(port), DATABASE_URL: '' };
  delete env.AUTH_SECRET_KEY;
  const base = `http://127.0.0.1:${port}`;
  const logPath = path.join(tmp, 'server.log');
  const log = fs.openSync(logPath, 'a');
  const srv = spawn(PY, ['-u', 'server.py', String(port)], { cwd: SRV, env, stdio: ['ignore', log, log] });
  let browser;
  const J = async (u) => (await fetch(base + u)).json();
  try {
    await listoOFalla(srv, base, port, logPath, 60000);
    browser = await chromium.launch();

    // Abre un navegador con un proyecto grande y finalizado ya subido al servidor.
    async function prepararProyecto(nombre) {
      console.log('\n=== ' + nombre + ' ===');
      const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
      const p = await ctx.newPage();
      const dialogos = [];
      const codigos = [];
      p.on('dialog', async (d) => { dialogos.push(d.message()); await d.accept().catch(() => {}); });
      p.on('response', (r) => { const u = new URL(r.url()); if (r.request().method() === 'POST' && /\/snapshot(\/delta)?$/.test(u.pathname)) codigos.push(r.status()); });
      p.on('console', (m) => { if (/sync|almacenamiento|projects|Error/i.test(m.text())) console.log('  [consola] ' + m.text().slice(0, 200)); });
      p.on('pageerror', (e) => console.log('  [pageerror] ' + String(e.message).slice(0, 160)));
      const listo = () => p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects && typeof saveToStorage === 'function', null, { timeout: 30000 });
      await p.goto(base + '/index.html', { waitUntil: 'domcontentloaded' });
      await listo(); await esperar(2500);
      await p.evaluate((n) => window.ValidationSuite.projects.createNew({ name: n }).catch(() => {}), 'Proyecto grande ' + nombre);
      await esperar(3500); await p.waitForLoadState('domcontentloaded');
      const id = await hasta(() => p.evaluate(() => window.ValidationSuite.projects.getActiveId()));
      await listo(); await esperar(2000);

      // Proyecto grande y finalizado: 3 protocolos, 72 pruebas, ~493 evidencias (solo metadatos).
      await p.evaluate(() => {
        protocols.length = 0; groups.length = 0; tests.length = 0;
        ['IQ', 'OQ', 'PQ'].forEach((tipo, i) => protocols.push({ id: 'p' + i, code: tipo + '-00' + (i + 1), name: 'Protocolo ' + tipo, type: tipo, finalized: true }));
        for (let g = 0; g < 9; g++) groups.push({ id: 'g' + g, name: 'Carpeta ' + g, protocolId: 'p' + (g % 3), finalized: true });
        for (let t = 0; t < 72; t++) {
          const test = { id: 't' + t, tcId: 'TC-' + t, name: 'Prueba ' + t + ' de verificacion del sistema', groupId: 'g' + (t % 9), finalized: true, status: 'passed', evidences: [] };
          const n = t < 5 ? 8 : 7;
          for (let e = 0; e < n; e++) {
            test.evidences.push(createEvidenceSlot({ step: e + 1, description: 'Paso ' + (e + 1) + ': se verifica el comportamiento esperado del sistema segun el requisito', operacion: 'Operacion ' + e, resultado: 'Resultado conforme al criterio de aceptacion', isEmpty: false, hasImage: true, timestamp: new Date().toISOString() }));
          }
          tests.push(test);
        }
      });
      const nEv = await p.evaluate(() => tests.reduce((s, t) => s + t.evidences.length, 0));
      await p.evaluate(() => saveToStorage());
      await esperar(5000);
      const rev1 = await p.evaluate((i) => window.VS.Storage.getBaseRev(i), id);
      const pesos = () => p.evaluate((i) => { const g = (k) => (localStorage.getItem(k) || '').length; return { snapshot: g('vscTestsData_v3'), base: g('_baseSnap_' + i), backup: g('_localBackup_' + i), rev: localStorage.getItem('_serverRev_' + i) }; }, id);
      const w0 = await pesos();
      console.log('  evidencias sembradas: ' + nEv + '; pesos (caracteres): ' + JSON.stringify(w0));
      ok(rev1 > 0 && w0.snapshot > 0, nombre + ': proyecto grande subido al servidor (rev ' + rev1 + ')');
      return { ctx, p, id, listo, dialogos, codigos, w0, rev1, pesos };
    }

    // Un escenario completo. `libreMult`: lugar libre que queda en localStorage antes de "Actualizar", en multiplos del
    // tamano del snapshot (null = sin relleno).
    async function escenario(nombre, libreMult) {
      const { ctx, p, id, listo, dialogos, codigos, w0, rev1, pesos } = await prepararProyecto(nombre);
      // Otra sesion avanza el servidor (cambia el nombre de una prueba con la revision correcta).
      const sv = await J(`/api/projects/${id}/snapshot`);
      sv.snapshot.tests[0].name = 'Nombre cambiado por otra sesion';
      // Sin lugar: la version del servidor es mas grande que la copia local (otra sesion agrego pruebas)
      if (libreMult === 0) for (let k = 0; k < 900; k++) sv.snapshot.tests.push({ id: 'x' + k, tcId: 'TC-X' + k, name: 'Prueba agregada por otra sesion ' + 'z'.repeat(1000), groupId: 'g0', evidences: [] });
      const rp = await fetch(base + `/api/projects/${id}/snapshot`, { method: 'POST', headers: { 'Content-Type': 'application/json', Origin: base }, body: JSON.stringify({ snapshot: sv.snapshot, baseRev: sv.rev }) });
      const rpj = await rp.json().catch(() => ({}));
      ok(rp.status === 200 && rpj.rev > rev1, nombre + ': otra sesion subio una version mas nueva (' + rp.status + ', rev ' + rpj.rev + ')');
      const revSrv = (await J(`/api/projects/${id}/rev`)).rev;

      // Esta copia: sin base de sincronizacion (como en un navegador al que no le entra) y, segun el escenario, sin lugar.
      await p.evaluate((i) => { localStorage.removeItem('_baseSnap_' + i); }, id);
      if (libreMult !== null) {
        const libreChars = Math.floor(w0.snapshot * libreMult);
        await p.evaluate((libre) => {
          const trozo = 'x'.repeat(2000); let n = 0;
          try { for (;;) { localStorage.setItem('_relleno_' + n, trozo); n++; } } catch (_) {}
          const quitar = Math.ceil(libre / 2020);
          for (let k = 0; k < quitar; k++) localStorage.removeItem('_relleno_' + (n - 1 - k));
        }, libreChars);
      }
      await p.reload({ waitUntil: 'domcontentloaded' });
      await listo(); await esperar(3000);
      // Guardado desde la copia atrasada: el servidor lo rechaza
      codigos.length = 0;
      await p.evaluate(() => { tests[1].name += ' (editado local)'; return saveToStorage(); });
      const hubo409 = await hasta(() => p.evaluate(() => !!document.getElementById('_snapshotConflictBanner')), 20000);
      ok(!!hubo409, nombre + ': la copia atrasada ve el cartel rojo (codigos ' + JSON.stringify(codigos) + ')');
      const libreAntes = await p.evaluate(() => { let n = 0; const t = 'y'.repeat(1000); try { for (;;) { localStorage.setItem('_sonda_' + n, t); n++; } } catch (_) {} for (let k = 0; k < n; k++) localStorage.removeItem('_sonda_' + k); return n * 1000; });
      console.log('  lugar libre estimado antes de actualizar: ~' + libreAntes + ' caracteres');

      // Boton "Actualizar desde el servidor"
      codigos.length = 0;
      await p.evaluate(() => document.getElementById('_btnConflictReload').click());
      await esperar(9000);
      await listo().catch(() => {});
      const revLocal = await p.evaluate((i) => window.VS.Storage.getBaseRev(i), id);
      const w1 = await pesos();
      console.log('  despues de actualizar: revision local ' + revLocal + ' vs servidor ' + revSrv + '; pesos ' + JSON.stringify(w1) + '; dialogos ' + JSON.stringify(dialogos));
      return { p, ctx, id, revSrv, revLocal, codigos, dialogos, w1 };
    }

    // Edicion posterior: no debe haber conflicto
    async function editarYVer(e) {
      e.codigos.length = 0;
      await e.p.evaluate(() => { document.getElementById('notasProyecto').value = 'editado tras actualizar'; return saveToStorage(); });
      await esperar(9000);
      const cartel = await e.p.evaluate(() => !!document.getElementById('_snapshotConflictBanner'));
      const sv = await J(`/api/projects/${e.id}/snapshot`);
      return { cartel, sv, codigos: e.codigos.slice() };
    }

    // S4. Navegador lleno: otra sesion sube la edicion A; esta pestana la trae por diferencias (la revision nueva llega) pero
    // la copia local con A no entra; se recarga (copia vieja) y se edita B. El servidor nunca debe perder la edicion A.
    {
      const { ctx, p, id, listo, codigos, rev1 } = await prepararProyecto('S4 lleno');
      const sv = await J(`/api/projects/${id}/snapshot`);
      sv.snapshot.tests[1].name = 'EDICION-A ' + 'a'.repeat(700000);
      const rp = await fetch(base + `/api/projects/${id}/snapshot`, { method: 'POST', headers: { 'Content-Type': 'application/json', Origin: base }, body: JSON.stringify({ snapshot: sv.snapshot, baseRev: sv.rev }) });
      ok(rp.status === 200, 'S4: otra sesion subio la edicion A (' + rp.status + ')');
      // Navegador lleno (la base de sincronizacion de este proyecto si esta guardada)
      await p.evaluate(() => {
        const trozo = 'x'.repeat(2000); let n = 0;
        try { for (;;) { localStorage.setItem('_relleno_' + n, trozo); n++; } } catch (_) {}
        localStorage.removeItem('_relleno_' + (n - 1));
      });
      // Sondeo de la pantalla: sincroniza por diferencias y trae lo de la otra sesion
      codigos.length = 0;
      await p.evaluate((i) => { const snap = JSON.parse(localStorage.getItem('vscTestsData_v3')); return window.VS.Storage.syncProject(i, snap, undefined, { force: true }); }, id);
      await esperar(6000);
      const copiaA = await p.evaluate(() => (localStorage.getItem('vscTestsData_v3') || '').indexOf('EDICION-A'));
      ok(copiaA < 0, 'S4: la copia local persistida no tiene la edicion A (no entro)');
      const persistida = await p.evaluate((i) => parseFloat(localStorage.getItem('_serverRev_' + i)) || 0, id);
      ok(persistida <= rev1 + 1e-6, 'S4: la revision persistida (' + persistida + ') no es mas nueva que la de la copia persistida (' + rev1 + ')');
      // Recarga con la copia vieja y edicion B
      await p.reload({ waitUntil: 'domcontentloaded' });
      await listo(); await esperar(3000);
      codigos.length = 0;
      const antesDeB = await p.evaluate(() => String(tests[1].name).slice(0, 9));
      await p.evaluate(() => { tests[1].name = 'EDICION-B'; return saveToStorage(); });
      await esperar(9000);
      const svB = await J(`/api/projects/${id}/snapshot`);
      ok(/^EDICION-A/.test(svB.snapshot.tests[1].name), 'S4: el servidor NO perdio la edicion A tras la edicion B (tiene "' + String(svB.snapshot.tests[1].name).slice(0, 12) + '", codigos ' + JSON.stringify(codigos) + ')');
      // Dos finales correctos tras recargar con la copia vieja: el aviso de copia desactualizada (409), o que la pantalla ya
      // haya traido sola la edicion A del servidor ANTES de que la persona edite (la base y la copia quedaron coherentes y
      // la sincronizacion por diferencias la baja). Lo que no puede pasar es editar sobre datos viejos sin enterarse.
      const aviso = await p.evaluate(() => !!document.getElementById('_snapshotConflictBanner'));
      ok(aviso || antesDeB === 'EDICION-A', 'S4: tras recargar hay aviso de copia desactualizada o la pantalla ya muestra lo del servidor antes de editar (aviso ' + aviso + ', pantalla antes de editar "' + antesDeB + '")');
      await ctx.close();
    }

    // S5. Navegador lleno: la edicion sube al servidor desde memoria y vuelve tras recargar
    {
      const { ctx, p, id, listo, codigos } = await prepararProyecto('S5 lleno');
      await p.evaluate((i) => {
        // sin nada que liberar (copias automaticas, bases de otros proyectos): lo unico que ocupa lugar es lo que no se puede soltar
        Object.keys(localStorage).filter((k) => k.startsWith('vscBackup_') || (k.startsWith('_baseSnap_') && k !== '_baseSnap_' + i)).forEach((k) => localStorage.removeItem(k));
        const trozo = 'x'.repeat(2000); let n = 0;
        try { for (;;) { localStorage.setItem('_relleno_' + n, trozo); n++; } } catch (_) {}
        localStorage.removeItem('_relleno_' + (n - 1));
      }, id);
      codigos.length = 0;
      await p.evaluate(() => { protocols.push({ id: 'pS5', code: 'IQ-S5', name: 'Protocolo S5', type: 'IQ', finalized: false }); groups.push({ id: 'gS5', name: 'Carpeta S5', protocolId: 'pS5', finalized: false }); tests.push({ id: 'tS5', tcId: 'TC-S5', name: 'PRUEBA-S5 ' + 'n'.repeat(100000), groupId: 'gS5', finalized: false, evidences: [] }); return saveToStorage(); });
      const enServidor = await hasta(async () => ((await J(`/api/projects/${id}/snapshot`)).snapshot.tests || []).some((t) => t.id === 'tS5' && /^PRUEBA-S5/.test(t.name)), 20000);
      ok(!!enServidor, 'S5: con el navegador lleno el cambio LLEGA al servidor (codigos ' + JSON.stringify(codigos) + ')');
      const copia = await p.evaluate(() => (localStorage.getItem('vscTestsData_v3') || '').indexOf('PRUEBA-S5'));
      ok(copia < 0, 'S5: la copia de disco no entro (sigue vieja): lo subido salio de memoria');
      await p.reload({ waitUntil: 'domcontentloaded' });
      await listo(); await esperar(3000);
      let ve = await hasta(() => p.evaluate(() => tests.some((t) => t.id === 'tS5' && /^PRUEBA-S5/.test(t.name))), 25000);
      if (!ve && await p.evaluate(() => !!document.getElementById('_btnConflictReload'))) {
        await p.evaluate(() => document.getElementById('_btnConflictReload').click());
        await esperar(9000); await listo();
        ve = await hasta(() => p.evaluate(() => tests.some((t) => t.id === 'tS5' && /^PRUEBA-S5/.test(t.name))), 15000);
      }
      ok(!!ve, 'S5: tras recargar y bajar del servidor, la pantalla muestra el cambio');
      await ctx.close();
    }

    // S1. Con lugar
    let e = await escenario('S1 con lugar', null);
    // El contador del lateral cuenta las evidencias de las pruebas (antes decia "0 Evidencias" con cientos cargadas)
    const contador = await e.p.evaluate(() => ({ texto: (document.getElementById('statEvidences') || {}).textContent, real: tests.reduce((s, t) => s + t.evidences.filter(x => !x.isEmpty).length, 0) }));
    ok(contador.real > 400 && contador.texto === contador.real + ' Evidencias', 'S1: el contador del lateral dice "' + contador.texto + '" y hay ' + contador.real + ' evidencias');
    let r = await editarYVer(e);
    ok(e.revLocal >= e.revSrv - 1e-6, 'S1: despues de actualizar la revision local es la del servidor');
    ok(!r.cartel && !r.codigos.includes(409), 'S1: el siguiente guardado no da 409 ni cartel (codigos ' + JSON.stringify(r.codigos) + ')');
    ok((r.sv.snapshot.systemInfo || {}).notasProyecto === 'editado tras actualizar', 'S1: la edicion llego al servidor');
    ok(r.sv.snapshot.tests[0].name === 'Nombre cambiado por otra sesion', 'S1: lo de la otra sesion se conserva');
    await e.ctx.close();

    // S2. Navegador casi lleno: la copia de trabajo entra, la base de sincronizacion no
    e = await escenario('S2 casi lleno', 0.3);
    r = await editarYVer(e);
    ok(e.revLocal >= e.revSrv - 1e-6, 'S2: despues de actualizar la revision local es la del servidor (' + e.revLocal + ' vs ' + e.revSrv + ')');
    ok(!r.cartel && !r.codigos.includes(409), 'S2: el siguiente guardado no da 409 ni cartel (codigos ' + JSON.stringify(r.codigos) + ')');
    ok((r.sv.snapshot.systemInfo || {}).notasProyecto === 'editado tras actualizar', 'S2: la edicion llego al servidor');
    ok(r.sv.snapshot.tests[0].name === 'Nombre cambiado por otra sesion', 'S2: lo de la otra sesion se conserva');
    await e.ctx.close();

    // S3. Sin lugar ni para la copia de trabajo: mensaje claro, sin bucle, servidor intacto
    e = await escenario('S3 sin lugar', 0);
    const svS3 = await J(`/api/projects/${e.id}/snapshot`);
    ok(svS3.snapshot.tests[0].name === 'Nombre cambiado por otra sesion' && !/editado local/.test(svS3.snapshot.tests[1].name), 'S3: el servidor no se piso');
    const msgS3 = e.dialogos.join(' | ') + ' ' + (await e.p.evaluate(() => [...document.querySelectorAll('.notification, .drp-dialog-message, #_snapshotConflictBanner')].map(n => n.textContent).join(' | ')));
    console.log('  boton: ' + await e.p.evaluate(() => { const b = document.getElementById('_btnConflictReload'); return b ? b.textContent + ' / deshabilitado=' + b.disabled : 'sin boton'; }));
    console.log('  mensajes visibles: ' + msgS3.slice(0, 400));
    ok(/lugar|espacio|almacenamiento/i.test(msgS3), 'S3: el usuario ve un mensaje claro sobre la falta de lugar en el navegador');
    await e.ctx.close();
  } catch (err) { console.log('ERROR', err && err.stack || err); fallos++; }
  finally {
    try { if (browser) await browser.close(); } catch (_) {}
    try { srv.kill(); } catch (_) {}
  }
  console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})();
