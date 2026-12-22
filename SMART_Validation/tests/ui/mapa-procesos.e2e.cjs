// Prueba e2e de la pantalla «Procesos del sistema» (#proyecto/<id>/mapa con el interruptor de procesos encendido).
// Login real, base aislada, proveedor SIMULADO. Datos inventados. El servidor se detiene siempre al terminar.
const A = require('./_ayuda-pantallas.cjs');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { execFileSync } = require('child_process');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const P1 = '11111111-1111-4111-8111-111111111111';
const XSS = 'Control <img src=x onerror=window.__xss=1>';
const FUN_XSS = 'Informe <img src=x onerror=window.__xss=2>';
const FUNCIONES = [{ id: 'F-01', nombre: 'Alta de muestra', pagina: 12 }, { id: 'F-02', nombre: FUN_XSS, pagina: 30 }];

(async () => {
  let s = null, browser = null, p = null, carpetaFun = null;
  try {
    const malos = A.archivosLimpios(['ui/mapa-procesos-logica.js', 'ui/screens/mapa-procesos.js']);
    ok(malos.length === 0, 'archivos nuevos limpios' + (malos.length ? ': ' + malos : ''));
    carpetaFun = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_e2e_fun_'));
    const archivoFun = path.join(carpetaFun, 'funciones.json');
    fs.writeFileSync(archivoFun, JSON.stringify(FUNCIONES));
    s = await A.arrancar({ auth: true, env: { AGENTES_HABILITADOS: '1', MAPEADOR_HABILITADO: '1', MAPEADOR_PROCESOS_HABILITADO: '1', ANTHROPIC_API_KEY: '', MAPEADOR_FUNCIONES_SIMULADAS: archivoFun } });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: [[P1, 'Planilla de estabilidad', 'LAB-014']],
      users: [{ u: 'adm', d: 'Administrador', role: 'admin', projects: [P1] }, { u: 'ana', d: 'Analista', role: 'analyst', projects: [P1] }], docs: [], exec: [] });
    browser = await A.chromium.launch();
    const c = await browser.newContext({ viewport: { width: 1400, height: 900 } });
    await c.addCookies([{ name: 'smart_token', value: await A.login(s.base, 'adm'), url: s.base }]);
    p = await c.newPage();
    p.errores = [];
    p.on('pageerror', (e) => p.errores.push(String(e)));
    await p.goto(s.base + '/#proyecto/' + P1 + '/mapa', { waitUntil: 'domcontentloaded' });
    await p.locator('.sv-procs').waitFor({ timeout: 20000 });
    ok((await p.locator('h1').textContent()).includes('Procesos del sistema'), 'con procesos encendido la seccion es «Procesos del sistema»');
    await p.fill('.sv-procs__agregar input', XSS);
    await p.click('.sv-procs__agregar button[type=submit]');
    await p.locator('tr[data-proceso="PR1"]').waitFor({ timeout: 20000 });
    ok((await p.locator('tr[data-proceso]').count()) === 1, 'el primer proceso agregado es PR1');
    ok((await p.locator('tr[data-proceso="PR1"] img').count()) === 0 && (await p.evaluate(() => window.__xss)) === undefined, 'el nombre con HTML se ve como texto');
    await p.fill('.sv-procs__agregar input', 'Recepcion de muestras');
    await p.click('.sv-procs__agregar button[type=submit]');
    await p.locator('tr[data-proceso="PR2"]').waitFor({ timeout: 20000 });
    await p.click('tr[data-proceso="PR2"] button[aria-label="Subir PR2"]');
    await esperarOrden(p, ['PR2', 'PR1']);
    ok(true, 'subir un proceso cambia el orden');
    await p.click('tr[data-proceso="PR2"] button[aria-label="Archivar PR2"]');
    await p.click('dialog button:has-text("Archivar")');
    await p.locator('.sv-procs__lateral li[data-proceso="PR2"]').waitFor({ timeout: 20000 });
    ok((await p.locator('tr[data-proceso="PR2"]').count()) === 0, 'archivar saca el proceso de la lista de trabajo');
    await p.click('button[aria-label="Restaurar PR2"]');
    await p.locator('tr[data-proceso="PR2"]').waitFor({ timeout: 20000 });
    ok(true, 'restaurar lo devuelve a la lista');
    // 4 areas y 40 procesos (alta por la API, en una sola solicitud): grupos, busqueda y acciones masivas
    const post = (cuerpo) => p.evaluate(async ([pid, c]) => {
      const r = await fetch('/api/projects/' + pid + '/mapeador/procesos/editar', { method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin', body: JSON.stringify(c) });
      return r.json();
    }, [P1, cuerpo]);
    let v = await p.evaluate(async (pid) => (await fetch('/api/projects/' + pid + '/mapeador/procesos', { credentials: 'same-origin' })).json(), P1);
    let r = await post({ version: v.version, operaciones: ['Calidad', 'Planta', 'Logistica', 'Soporte'].map((nombre) => ({ op: 'area_agregar', nombre })) });
    ok(r.ok === true, 'se crean 4 areas');
    r = await post({ version: r.version, operaciones: Array.from({ length: 38 }, (_, i) => ({ op: 'agregar', nombre: 'Proceso de prueba ' + (i + 1) })) });
    ok(r.ok === true && r.procesos.length === 40, 'hay 40 procesos');
    r = await post({ version: r.version, operaciones: r.procesos.slice(0, 10).map((x, i) => ({ op: 'proceso_area', codigo: x.codigo, area: 'AR' + (1 + (i % 4)) })) });
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.locator('details.sv-procs__grupo').first().waitFor({ timeout: 20000 });
    ok((await p.locator('details.sv-procs__grupo').count()) === 5, 'cuatro areas con procesos y el grupo sin area');
    await p.fill('.sv-procs__filtro input[type=search]', 'prueba 12');
    ok((await p.locator('tr[data-proceso]').count()) === 1, 'la busqueda filtra por nombre en memoria');
    await p.fill('.sv-procs__filtro input[type=search]', '');
    await p.locator('tr[data-proceso="PR3"] input[type=checkbox]').check();
    await p.locator('tr[data-proceso="PR4"] input[type=checkbox]').check();
    ok((await p.locator('.sv-procs__masiva').isVisible()) && (await p.locator('.sv-procs__masiva strong').first().textContent()).startsWith('2 procesos'), 'la barra masiva cuenta los elegidos');
    await p.click('.sv-procs__masiva button:has-text("Fuera de alcance")');
    await p.locator('.sv-procs__lateral li[data-proceso="PR3"]').waitFor({ timeout: 20000 });
    ok((await p.locator('.sv-procs__lateral li[data-proceso="PR4"]').count()) === 1, 'dos procesos pasan a fuera de alcance en un solo pedido');
    await p.click('button[aria-label="Volver a activar PR3"]');
    await p.locator('tr[data-proceso="PR3"]').waitFor({ timeout: 20000 });
    ok(true, 'volver a activar lo devuelve a la lista');
    await p.click('tr[data-proceso="PR1"] a:has-text("Mapear")');
    await p.locator('.sv-mapa-chat').waitFor({ timeout: 20000 });
    ok(/mapa\/PR1$/.test(await p.evaluate(() => location.hash)), 'Mapear abre #proyecto/<id>/mapa/PR1');
    await p.locator('.sv-procs__barra:not([hidden]) select').waitFor({ timeout: 20000 });
    ok((await p.locator('.sv-procs__barra').textContent()).includes('PR1'), 'el mapa de un proceso muestra la barra con su codigo');
    await p.selectOption('.sv-procs__barra select', 'PR2');
    await p.waitForFunction(() => /mapa\/PR2$/.test(location.hash), null, { timeout: 20000 });
    ok(true, 'el selector cambia de proceso');
    await p.locator('.sv-mapa button:has-text("Revisiones")').first().click();
    await p.locator('text=pueden tener saltos').waitFor({ timeout: 20000 }).catch(() => {});
    ok((await p.locator('text=pueden tener saltos').count()) === 1, 'la pestana de revisiones avisa que los numeros se comparten');
    await p.click('.sv-procs__barra a:has-text("Procesos")');
    await p.locator('.sv-procs').waitFor({ timeout: 20000 });
    ok(true, 'la barra vuelve a la lista');
    // proceso archivado: el mapa se ve pero no se edita
    const leer = () => p.evaluate(async (pid) => (await fetch('/api/projects/' + pid + '/mapeador/procesos', { credentials: 'same-origin' })).json(), P1);
    v = await leer();
    r = await post({ version: v.version, operaciones: [{ op: 'archivar', codigo: 'PR5' }] });
    ok(r.ok === true, 'se archiva PR5');
    await p.goto(s.base + '/#proyecto/' + P1 + '/mapa/PR5', { waitUntil: 'domcontentloaded' });
    await p.locator('.sv-mapa-chat').waitFor({ timeout: 20000 });
    await p.locator('.sv-procs__barra:has-text("archivado")').waitFor({ timeout: 20000 }).catch(() => {});      // el aviso llega con la lectura del proceso: se espera, no se supone
    ok((await p.locator('.sv-mapa-chat textarea').isDisabled()) && (await p.locator('.sv-procs__barra').textContent()).includes('archivado'), 'un proceso archivado se ve en solo lectura con su aviso');
    // dos pestañas: la segunda tiene la lista vieja y recibe el aviso de conflicto con la lista vigente
    await p.goto(s.base + '/#proyecto/' + P1 + '/mapa', { waitUntil: 'domcontentloaded' });
    await p.locator('.sv-procs__agregar input').first().waitFor({ timeout: 20000 });
    const p2 = await c.newPage();
    await p2.goto(s.base + '/#proyecto/' + P1 + '/mapa', { waitUntil: 'domcontentloaded' });
    await p2.locator('.sv-procs__agregar input').first().waitFor({ timeout: 20000 });
    v = await leer();
    await post({ version: v.version, operaciones: [{ op: 'agregar', nombre: 'Alta desde otra pestana' }] });
    await p2.fill('.sv-procs__agregar input', 'Alta en la pestana vieja');
    await p2.click('.sv-procs__agregar button[type=submit]');
    await p2.locator('.sv-aviso:has-text("cambió desde que la abriste")').waitFor({ timeout: 20000 });
    ok((await p2.locator('tr:has-text("Alta desde otra pestana")').count()) === 1 && (await p2.locator('tr:has-text("Alta en la pestana vieja")').count()) === 0, 'conflicto de lista: se muestra la lista vigente y no se guarda lo viejo');
    await p2.close();
    // tope de procesos activos
    v = await leer();
    const activos = v.procesos.filter((x) => x.estado === 'activo').length;
    r = await post({ version: v.version, operaciones: Array.from({ length: 60 - activos }, (_, i) => ({ op: 'agregar', nombre: 'Relleno ' + (i + 1) })) });
    ok(r.ok === true, 'la lista llega a 60 procesos activos');
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.locator('.sv-procs__agregar input').first().waitFor({ timeout: 20000 });
    await p.fill('.sv-procs__agregar input', 'Uno de mas');
    await p.click('.sv-procs__agregar button[type=submit]');
    await p.locator('.sv-aviso--error:has-text("máximo de procesos")').waitFor({ timeout: 20000 });
    ok(true, 'pasado el tope aparece el mensaje del maximo');
    // ── funciones de cada proceso (E2): sin proceso, asignar a dos procesos, «tambien en», confirmar, quitar la vinculada ─────────
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.locator('.sv-procs__sin-proceso').waitFor({ timeout: 20000 });
    ok((await p.locator('.sv-procs__sin-proceso summary').textContent()).includes('(2)') && (await p.locator('.sv-procs__avisos').textContent()).includes('2 funciones en uso no están en ningún proceso'),
      'el aviso y el panel muestran las 2 funciones en uso sin proceso');
    ok((await p.locator('.sv-procs__sin-proceso img').count()) === 0 && (await p.evaluate(() => window.__xss)) === undefined
      && (await p.locator('.sv-procs__sin-proceso').textContent()).includes('<img src=x'), 'el nombre de una funcion con marcado se ve como texto');
    await p.selectOption('li[data-funcion="F-01"] select', 'PR1');
    await p.click('li[data-funcion="F-01"] button:has-text("Asignar")');
    await p.locator('dialog[open]').waitFor({ timeout: 20000 });
    ok(await p.locator('dialog input[data-funcion="F-01"]').isChecked(), 'el dialogo abre con la funcion elegida marcada');
    await p.click('dialog button:has-text("Guardar")');
    await p.locator('dialog[open]').waitFor({ state: 'detached', timeout: 20000 });
    await p.waitForFunction(() => document.querySelector('tr[data-proceso="PR1"] .sv-procs__funciones').textContent.includes('1 función · sin confirmar'), null, { timeout: 20000 });
    ok((await p.locator('.sv-procs__sin-proceso summary').textContent()).includes('(1)'), 'asignar una funcion la saca del panel de sin proceso');
    await p.click('button[aria-label="Funciones de PR2"]');
    await p.locator('dialog[open]').waitFor({ timeout: 20000 });
    ok((await p.locator('dialog li[data-funcion="F-01"]').textContent()).includes('también en PR1'), 'en el dialogo de PR2 la funcion de PR1 dice «también en PR1»');
    await p.locator('dialog input[data-funcion="F-01"]').check();
    await p.locator('dialog input[data-funcion="F-02"]').check();
    await p.fill('dialog input[type=search]', 'alta');
    ok((await p.locator('dialog li[data-funcion="F-02"]').isHidden()) && (await p.locator('dialog li[data-funcion="F-01"]').isVisible()), 'el buscador filtra las funciones en memoria');
    await p.click('dialog button:has-text("Guardar")');
    await p.locator('dialog[open]').waitFor({ state: 'detached', timeout: 20000 });
    await p.waitForFunction(() => document.querySelector('tr[data-proceso="PR2"] .sv-procs__funciones').textContent.includes('2 funciones'), null, { timeout: 20000 });
    ok(await p.locator('.sv-procs__sin-proceso').count() === 0, 'sin funciones sueltas el panel desaparece');
    await p.click('button[aria-label="Funciones de PR1"]');
    await p.locator('dialog[open]').waitFor({ timeout: 20000 });
    ok((await p.locator('dialog li[data-funcion="F-01"]').textContent()).includes('también en PR2'), 'el dialogo de PR1 dice «también en PR2»');
    await p.locator('dialog label:has-text("Confirmo las funciones") input').check();
    await p.click('dialog button:has-text("Guardar")');
    await p.locator('dialog[open]').waitFor({ state: 'detached', timeout: 20000 });
    await p.waitForFunction(() => document.querySelector('tr[data-proceso="PR1"] .sv-procs__funciones').textContent.includes('1 función · confirmadas'), null, { timeout: 20000 });
    ok(true, 'confirmar las funciones de un proceso fija la marca');
    // una funcion vinculada a un paso no se puede quitar: «desvinculala primero»
    const rv = await p.evaluate(async (pid) => {
      const r = await fetch('/api/projects/' + pid + '/mapeador/procesos/PR1/editar', { method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin',
        body: JSON.stringify({ rev: 0, operaciones: [{ op: 'agregar_paso', valor: 'Paso con funcion' }, { op: 'vincular_funcion', paso: 'P1', funcion_id: 'F-01' }] }) });
      return r.status;
    }, P1);
    ok(rv === 200, 'se vincula F-01 a un paso de PR1');
    await p.click('button[aria-label="Funciones de PR1"]');
    await p.locator('dialog[open]').waitFor({ timeout: 20000 });
    await p.locator('dialog input[data-funcion="F-01"]').uncheck();
    await p.click('dialog button:has-text("Guardar")');
    await p.locator('dialog .sv-aviso--error:has-text("Desvinculala primero")').waitFor({ timeout: 20000 });
    ok(true, 'quitar una funcion vinculada a un paso muestra «Desvinculala primero»');
    await p.click('dialog button:has-text("Cancelar")');
    // una funcion nueva en el manual aparece como aviso y desaparece al asignarla
    fs.writeFileSync(path.join(carpetaFun, 'funciones.json'), JSON.stringify([...FUNCIONES, { id: 'F-03', nombre: 'Baja de muestra', pagina: 40 }]));
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.locator('.sv-procs__sin-proceso').waitFor({ timeout: 20000 });
    ok((await p.locator('.sv-procs__avisos').textContent()).includes('1 función en uso no está en ningún proceso'), 'una funcion nueva del manual dispara el aviso de funcion sin proceso');
    await p.selectOption('li[data-funcion="F-03"] select', 'PR2');
    await p.click('li[data-funcion="F-03"] button:has-text("Asignar")');
    await p.locator('dialog[open]').waitFor({ timeout: 20000 });
    await p.click('dialog button:has-text("Guardar")');
    await p.locator('dialog[open]').waitFor({ state: 'detached', timeout: 20000 });
    await p.waitForFunction(() => !document.querySelector('.sv-procs__sin-proceso'), null, { timeout: 20000 });
    ok(!(await p.locator('.sv-procs__avisos').textContent()).includes('no está en ningún proceso'), 'asignarla hace desaparecer el aviso');
    // ── T22: avisos de cobertura en la lista y en el mapa del proceso, y el contrato del proyecto ──────────────────────────────
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.locator('.sv-procs__avisos').waitFor({ timeout: 20000 });
    let avisosTxt = await p.locator('.sv-procs__avisos').textContent();
    ok(/todavía no tienen el mapa cerrado/.test(avisosTxt) && /procesos no tienen funciones asignadas/.test(avisosTxt), 'la lista avisa los procesos sin mapa cerrado y los procesos sin funciones');
    fs.writeFileSync(path.join(carpetaFun, 'funciones.json'), JSON.stringify([FUNCIONES[0], { id: 'F-03', nombre: 'Baja de muestra', pagina: 40 }]));    // F-02 sale del manual
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.locator('.sv-procs__avisos').waitFor({ timeout: 20000 });
    ok(/1 función asignada ya no figura entre las que se usan en el manual/.test(await p.locator('.sv-procs__avisos').textContent()), 'una funcion que sale del manual queda como huerfana');
    ok((await p.locator('button[aria-label="Funciones de PR2"]').count()) === 1, 'la huerfana no borra nada: el proceso sigue con sus funciones');
    await p.click('button[aria-label="Funciones de PR2"]');
    await p.locator('dialog[open]').waitFor({ timeout: 20000 });
    ok((await p.locator('dialog li[data-funcion="F-02"]').textContent()).includes('Ya no figura en el manual'), 'el dialogo marca la huerfana para poder quitarla');
    await p.click('dialog button:has-text("Cancelar")');
    // nivel 2: un proceso sin funciones se puede mapear y avisa; uno con funciones muestra la cantidad
    await p.goto(s.base + '/#proyecto/' + P1 + '/mapa/PR3', { waitUntil: 'domcontentloaded' });
    await p.locator('.sv-procs__barra:not([hidden])').waitFor({ timeout: 20000 });
    const barra3 = await p.locator('.sv-procs__barra').textContent();
    ok(barra3.includes('Funciones del proceso: 0') && barra3.includes('Este proceso no tiene funciones asignadas'), 'el mapa de un proceso sin funciones lo avisa');
    ok(await p.locator('.sv-mapa button:has-text("Agregar paso")').isEnabled(), 'sin funciones el proceso igual se puede mapear');
    await p.click('.sv-procs__barra a:has-text("Asignar funciones")');
    await p.locator('.sv-procs').waitFor({ timeout: 20000 });
    ok(!/mapa\/PR/.test(await p.evaluate(() => location.hash)), 'el aviso lleva a la lista para asignarlas');
    await p.goto(s.base + '/#proyecto/' + P1 + '/mapa/PR2', { waitUntil: 'domcontentloaded' });
    await p.locator('.sv-procs__barra:not([hidden])').waitFor({ timeout: 20000 });
    ok((await p.locator('.sv-procs__barra').textContent()).includes('Funciones del proceso: 3') && !(await p.locator('.sv-procs__barra').textContent()).includes('no tiene funciones'),
      'un proceso con funciones muestra la cantidad y no avisa');
    // contrato del proyecto: se descarga y trae solo lo esperado (sin pasos sin confirmar ni nombres de procesos sin filas)
    await p.goto(s.base + '/#proyecto/' + P1 + '/mapa', { waitUntil: 'domcontentloaded' });
    await p.locator('a:has-text("Descargar contrato del proyecto")').waitFor({ timeout: 20000 });
    const [descarga] = await Promise.all([p.waitForEvent('download', { timeout: 20000 }), p.click('a:has-text("Descargar contrato del proyecto")')]);
    const texto = fs.readFileSync(await descarga.path(), 'utf8').replace(/^\ufeff/, '');
    ok(descarga.suggestedFilename() === 'mapa-proyecto-contrato.csv' && texto.startsWith('formato,proceso_codigo,proceso_nombre'), 'el contrato del proyecto se descarga con un nombre sin datos de la persona');
    ok(!texto.includes('Paso con funcion') && !texto.includes('<img') && !texto.includes('Control'), 'el contrato no trae pasos sin confirmar ni nombres de procesos sin filas');
    // ── nada queda en silencio: funciones sin lectura y mapa ilegible ───────────────────────────────────────────────────────
    const ARCHIVO_FUN = path.join(carpetaFun, 'funciones.json');
    const buenas = fs.readFileSync(ARCHIVO_FUN, 'utf8');
    fs.writeFileSync(ARCHIVO_FUN, JSON.stringify({ falla: true }));
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.locator('[data-sin-lectura]').waitFor({ timeout: 20000 });
    ok((await p.locator('[data-sin-lectura]').textContent()).includes('No se pudieron leer las funciones del sistema; los avisos de cobertura no están disponibles'), 'la lista avisa que no se pudieron leer las funciones');
    ok(!/no está en ningún proceso|no tienen funciones|ya no figura/.test(await p.locator('.sv-procs__avisos').textContent().catch(() => '')), 'sin lectura no se inventan avisos de cobertura');
    await p.goto(s.base + '/#proyecto/' + P1 + '/mapa/PR2', { waitUntil: 'domcontentloaded' });
    await p.locator('.sv-procs__barra [data-sin-lectura]').waitFor({ timeout: 20000 });
    ok(true, 'el mapa del proceso tambien lo avisa');
    fs.writeFileSync(ARCHIVO_FUN, buenas);
    await p.click('.sv-procs__barra [data-sin-lectura] button:has-text("Reintentar")');
    await p.waitForFunction(() => !document.querySelector('.sv-procs__barra [data-sin-lectura]'), null, { timeout: 20000 });
    ok(true, 'Reintentar en el mapa lee de nuevo y el aviso se va');
    await p.goto(s.base + '/#proyecto/' + P1 + '/mapa', { waitUntil: 'domcontentloaded' });
    await p.locator('.sv-procs').waitFor({ timeout: 20000 });
    fs.writeFileSync(ARCHIVO_FUN, JSON.stringify({ falla: true }));
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.locator('[data-sin-lectura]').waitFor({ timeout: 20000 });
    fs.writeFileSync(ARCHIVO_FUN, buenas);
    await p.click('[data-sin-lectura] button:has-text("Reintentar")');
    await p.waitForFunction(() => !document.querySelector('[data-sin-lectura]'), null, { timeout: 20000 });
    ok(true, 'Reintentar en la lista lee de nuevo y el aviso se va');
    // un mapa guardado que no se puede leer: la lista dice cual y el contrato se arma igual con el resto
    execFileSync(A.PY, ['-I', '-c', "import sqlite3,sys,uuid,time\nc=sqlite3.connect(sys.argv[1],timeout=10)\nc.execute(\"INSERT INTO mapeador_revisiones (id,project_id,rev,mapa_json,tipo,turno,autor,creado_en,proceso) SELECT ?,?,COALESCE(MAX(rev),0)+1,'no es json {','edicion',0,'seed',?,'PR3' FROM mapeador_revisiones WHERE project_id=?\",(uuid.uuid4().hex,sys.argv[2],time.time(),sys.argv[2]))\nc.commit()", s.dbPath, P1]);
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.locator('[data-ilegibles]').waitFor({ timeout: 20000 });
    ok((await p.locator('[data-ilegibles]').textContent()).includes('No se pudo leer el mapa de PR3; el contrato del proyecto no lo incluye'), 'la lista dice que proceso tiene el mapa ilegible');
    const [descarga2] = await Promise.all([p.waitForEvent('download', { timeout: 20000 }), p.click('a:has-text("Descargar contrato del proyecto")')]);
    ok(fs.readFileSync(await descarga2.path(), 'utf8').includes('# No se pudo leer el mapa de: PR3'), 'el contrato se descarga igual y deja la nota de lo que no pudo leer');
    // analista: ve la lista sin controles de edicion
    const ca = await browser.newContext({ viewport: { width: 1400, height: 900 } });
    await ca.addCookies([{ name: 'smart_token', value: await A.login(s.base, 'ana'), url: s.base }]);
    const pa = await ca.newPage();
    await pa.goto(s.base + '/#proyecto/' + P1 + '/mapa', { waitUntil: 'domcontentloaded' });
    await pa.locator('.sv-procs tr[data-proceso]').first().waitFor({ timeout: 20000 });
    ok((await pa.locator('.sv-procs__agregar, .sv-procs button:has-text("Archivar"), .sv-procs input[type=checkbox], .sv-procs button[aria-label^="Funciones de"], .sv-procs__sin-proceso').count()) === 0, 'el analista ve la lista sin controles de edicion');
    await ca.close();
    ok(p.errores.length === 0, 'sin errores de consola' + (p.errores.length ? ': ' + p.errores : ''));
  } catch (e) {
    ok(false, 'excepcion: ' + e.message);
    if (p) { try { console.log('HASH', await p.evaluate(() => location.hash)); console.log('TEXTO', (await p.locator('main').innerText()).slice(0, 600)); console.log('ERRORES', p.errores); } catch (_) {} }
  } finally {
    if (browser) await browser.close();
    if (s) await s.detener();
    if (carpetaFun) fs.rmSync(carpetaFun, { recursive: true, force: true });
  }
  console.log(fallos ? fallos + ' FALLOS' : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();

async function esperarOrden(p, codigos) {
  await p.waitForFunction((cs) => JSON.stringify([...document.querySelectorAll('tr[data-proceso]')].map((t) => t.dataset.proceso)) === JSON.stringify(cs), codigos, { timeout: 20000 });
}
