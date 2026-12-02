// DEFECTO B — "Guardar desde el editor a veces no manda nada al servidor".
// HOY FALLA: vsSaveToProject (suite-ui.js) solo hace PUT /api/projects/{id}/documents/{tipo} si _activeSrvProjectId tiene valor, y esa
// variable solo se asigna dentro de vsInitFolderStrip, que solo corren vsDoLoadProject (cargar un proyecto desde el editor) y el
// importador de proyecto; ninguno de los caminos normales de apertura del editor la asigna. El guardado actualiza la copia local, avisa
// "Doc guardado en el proyecto" (exito) y el documento NO queda en el servidor (el reenvio del snapshot es por diferencias y no incluye
// packageDocs). Esta prueba esta escrita como el comportamiento CORRECTO: editar un documento del proyecto y guardar debe hacer el PUT
// y dejar el contenido nuevo en el servidor, con cualquier camino de apertura. Pasara cuando se corrija.
const B = require('./_base_defectos.cjs');
const c = B.contadores('B guardar editor');

(async () => {
  const S = await B.levantar();
  let browser;
  const tabla = [];
  try {
    const urs = B.fixture('urs-drp-sis-001'), ra = B.fixture('ra-drp-sis-001');
    const id = await B.crearProyecto(S.base, { name: 'Proyecto B', system_name: 'B-1', cliente: 'X', gamp_category: '4' }, [urs, ra]);
    browser = await B.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const CODIGO = urs.document.code;

    // Prepara: registra pedidos de escritura, alertas y avisos. 'fr' es la pagina o el frame de la clasica.
    async function instrumentar(pg, fr) {
      const pedidos = [], alertas = [];
      pg.on('request', rq => { if (rq.method() !== 'GET' && rq.url().includes('/api/projects/' + id)) pedidos.push(rq.method() + ' ' + new URL(rq.url()).pathname.replace('/api/projects/' + id, '')); });
      pg.on('dialog', d => { alertas.push(d.message().slice(0, 120)); d.accept().catch(() => {}); });
      await fr.evaluate(() => { window.__avisos = []; const o = window.showNotification; window.showNotification = function (m, t) { window.__avisos.push(String(m)); return o && o.apply(this, arguments); }; });
      return { pedidos, alertas };
    }
    // Edita el titulo del URS en el editor (modo JSON) y aprieta "Guardar al proyecto".
    async function editarYGuardar(fr, marca) {
      await fr.waitForFunction(() => { const e = document.getElementById('vsJsonEditor'); return e && /"type":\s*"URS"/.test(e.value); }, null, { timeout: 15000 });
      await fr.evaluate(() => window.vsSwitchEditMode('json'));
      await fr.evaluate((m) => {
        const e = document.getElementById('vsJsonEditor'); const d = JSON.parse(e.value);
        d.document.titleEs = m; e.value = JSON.stringify(d, null, 2); e.dispatchEvent(new Event('input', { bubbles: true }));
      }, marca);
      const habilitado = await fr.evaluate(() => !document.getElementById('vsBtnSaveToProject').disabled);
      await fr.evaluate(() => document.getElementById('vsBtnSaveToProject').click());
      await B.esperar(10000); // el reenvio del snapshot es diferido; se espera de sobra para no culpar a un retraso
      return habilitado;
    }
    async function verAvisos(fr) { return fr.evaluate(() => window.__avisos.slice()); }

    const caminos = [
      { nombre: 'Boton "Abrir editor + preview" y elegir el documento', abrir: async (fr) => {
        await fr.evaluate(() => window.SVLegacy.runAction('dropSuiteDoc:8'));
        await fr.waitForSelector('#modalValidationSuite', { state: 'visible', timeout: 10000 });
        await fr.evaluate(() => { const s = document.getElementById('vsProjectDocSelector'); const o = [...s.options].find(x => /URS/.test(x.text)); s.value = o.value; s.dispatchEvent(new Event('change', { bubbles: true })); });
      } },
      { nombre: 'Chip "URS" y despues elegir el documento del proyecto', chip: true, abrir: async (fr) => {
        await fr.evaluate(() => { const b = [...document.querySelectorAll('.sp-doc-chip')].find(x => x.textContent.trim() === 'URS'); b.click(); });
        await fr.waitForSelector('#modalValidationSuite', { state: 'visible', timeout: 10000 });
        await fr.waitForFunction(() => /template|plantilla/i.test(document.getElementById('vsContextBadge').textContent), null, { timeout: 10000 });
        await fr.evaluate(() => { const s = document.getElementById('vsProjectDocSelector'); const o = [...s.options].find(x => /URS/.test(x.text)); s.value = o.value; s.dispatchEvent(new Event('change', { bubbles: true })); });
      } },
      { nombre: 'Panel del paquete: lapiz openProjectDocEditor(code)', abrir: async (fr) => {
        await fr.evaluate((cod) => window.openProjectDocEditor(cod), CODIGO);
        await fr.waitForSelector('#modalValidationSuite', { state: 'visible', timeout: 10000 });
      } },
    ];

    // Caminos 1-3: pagina clasica sola, recargada para cada camino (estado limpio)
    for (let i = 0; i < caminos.length; i++) {
      const cam = caminos[i];
      const pg = await B.abrirClasica(ctx, S.base, id);
      const { pedidos, alertas } = await instrumentar(pg, pg);
      const marca = 'EDITADO-CAMINO-' + (i + 1);
      await cam.abrir(pg);
      const habilitado = await editarYGuardar(pg, marca);
      const avisos = await verAvisos(pg);
      const srv = await B.docServidor(S.base, id, 'URS');
      const titulo = srv && srv.document && srv.document.titleEs;
      const hizoPut = pedidos.some(r => r === 'PUT /documents/URS');
      tabla.push({ camino: cam.nombre, boton: habilitado, put: hizoPut, enServidor: titulo === marca, pedidos: pedidos.join(', ') || '(ninguno)', usuarioVe: avisos.concat(alertas).join(' | ') });
      c.ok(habilitado, 'camino ' + (i + 1) + ': el boton "Guardar al proyecto" esta habilitado');
      c.ok(hizoPut, 'camino ' + (i + 1) + ' (' + cam.nombre + '): hubo PUT /documents/URS (pedidos: ' + (pedidos.join(', ') || 'ninguno') + ')');
      c.ok(titulo === marca, 'camino ' + (i + 1) + ': el servidor tiene el contenido editado (titulo en servidor: ' + titulo + ')');
      await pg.close();
    }

    // Camino 4: desde el marco nuevo, SVLegacy.runAction (lo que usa el boton de la barra de acciones)
    {
      const { p, marco } = await B.abrirMarco(ctx, S.base, id, 'documentos');
      const { pedidos, alertas } = await instrumentar(p, marco);
      const marca = 'EDITADO-CAMINO-4';
      await marco.evaluate(() => window.SVLegacy.runAction('dropSuiteDoc:8'));
      await marco.waitForSelector('#modalValidationSuite', { state: 'visible', timeout: 10000 });
      await marco.evaluate(() => { const s = document.getElementById('vsProjectDocSelector'); const o = [...s.options].find(x => /URS/.test(x.text)); s.value = o.value; s.dispatchEvent(new Event('change', { bubbles: true })); });
      const habilitado = await editarYGuardar(marco, marca);
      const avisos = await verAvisos(marco);
      const srv = await B.docServidor(S.base, id, 'URS');
      const titulo = srv && srv.document && srv.document.titleEs;
      const hizoPut = pedidos.some(r => r === 'PUT /documents/URS');
      tabla.push({ camino: 'Marco nuevo: SVLegacy.runAction (Abrir editor + preview)', boton: habilitado, put: hizoPut, enServidor: titulo === marca, pedidos: pedidos.join(', ') || '(ninguno)', usuarioVe: avisos.concat(alertas).join(' | ') });
      c.ok(habilitado, 'camino 4: el boton "Guardar al proyecto" esta habilitado');
      c.ok(hizoPut, 'camino 4 (marco nuevo): hubo PUT /documents/URS (pedidos: ' + (pedidos.join(', ') || 'ninguno') + ')');
      c.ok(titulo === marca, 'camino 4: el servidor tiene el contenido editado (titulo en servidor: ' + titulo + ')');
      await p.close();
    }

    console.log('\nTABLA camino | boton habilitado | PUT | contenido en servidor | pedidos de escritura | lo que ve el usuario');
    tabla.forEach(t => console.log(`${t.camino} | ${t.boton} | ${t.put ? 'si' : 'NO'} | ${t.enServidor ? 'si' : 'NO'} | ${t.pedidos} | ${t.usuarioVe}`));
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); c.fallos++; }
  finally {
    if (browser) await browser.close().catch(() => {});
    const parado = await S.detener();
    c.ok(parado, 'servidor detenido (puerto ' + S.port + ' sin escucha)');
  }
  process.exit(c.fin());
})();
