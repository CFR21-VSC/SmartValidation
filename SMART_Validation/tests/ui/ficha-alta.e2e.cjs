// Prueba e2e del alta ampliada: dialogo nativo del superadministrador y asistente clasico. Login real (cookie firmada),
// base aislada, datos inventados. Los valores tecleados no pueden aparecer en URL ni en almacenamiento web.
const fs = require('fs'), path = require('path');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;
const hasta = async (f, ms = 30000, paso = 250) => { const t = Date.now(); while (Date.now() - t < ms) { const v = await f(); if (v) return v; await esperar(paso); } return null; };
const CAPTURA = path.resolve(A.SRV, '..', '.superpowers', 'sdd', 'PLAN_ficha_etapa1', 'ficha-alta.png');
const CLAVE_PANEL = 'smartValidation.agentsPanel.collapsed';
const CANARIO = 'CANARIO-ZXQ-7731';
const PX = '11111111-1111-4111-8111-111111111111';
const SEMILLA = `
import sqlite3, sys, json, os, hashlib, time, uuid
db, spec = sys.argv[1], json.loads(sys.argv[2])
def h(p):
    salt = os.urandom(16)
    return 'pbkdf2_sha256$1000$%s$%s' % (salt.hex(), hashlib.pbkdf2_hmac('sha256', p.encode(), salt, 1000).hex())
c = sqlite3.connect(db, timeout=10)
now = time.time()
c.execute("INSERT INTO projects (id,name,system_name,cliente,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)", (spec['pid'], 'Proyecto base', 'BASE-001', 'Cliente', 'in_progress', now, now))
for u in spec['users']:
    uid = str(uuid.uuid4())
    c.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (uid, u['u'], u['d'], None, h(spec['pass']), u['role'], 1, 1 if u.get('sa') else 0, 0, 0, None, now, now))
    if u.get('acceso'):
        c.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (uid, spec['pid'], 'write', now))
c.commit(); c.close()
`;
const ACCESO = `
import sqlite3, sys, time
db, user, pid = sys.argv[1:4]
c = sqlite3.connect(db, timeout=10)
uid = c.execute("SELECT id FROM users WHERE username=?", (user,)).fetchone()[0]
c.execute("INSERT OR IGNORE INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (uid, pid, 'write', time.time()))
c.commit(); c.close()
`;

(async () => {
  let s = null, browser = null;
  try {
    const malos = A.archivosLimpios(['ui/screens/proyectos.js', 'ui/ficha-logica.js']);
    ok(malos.length === 0, 'proyectos.js y ficha-logica.js sin innerHTML, estilos en línea, diálogos nativos ni colores literales' + (malos.length ? ': ' + malos : ''));
    const ui = fs.readFileSync(path.join(A.SRV, 'js', 'projects-ui.js'), 'utf8');
    ok(!/innerHTML\s*=[^;]*fichaAlta/.test(ui) && /rows\.push\(\[WIZ_ROTULOS_FICHA\[k\], escapeHtml\(txt\)\]\)/.test(ui), 'asistente clásico: el resumen de los campos nuevos pasa por escapeHtml');
    const man = fs.readFileSync(path.join(A.SRV, 'js', 'projects-manager.js'), 'utf8');
    ok(/L\.armarFichaDeAlta/.test(man) && !/instalacion\.planta/.test(man + ui), 'asistente clásico: usa armarFichaDeAlta de ficha-logica.js (una sola implementación)');

    s = await A.arrancar({ auth: true });
    const spec = { pass: A.PASS, pid: PX, users: [
      { u: 'sup', d: 'Superusuario de prueba', role: 'admin', sa: true },
      { u: 'adm', d: 'Lucía Ríos', role: 'admin', acceso: true }] };
    execFileSync(A.PY, ['-c', SEMILLA, s.dbPath, JSON.stringify(spec)]);
    const cookieDe = (u) => execFileSync(A.PY, ['-c',
      'import sys; sys.path.insert(0, sys.argv[1]); import _permisos_helper as h; print(h.cookie_para(sys.argv[2], sys.argv[3], sys.argv[4])["smart_token"])',
      path.join(A.SRV, 'tests'), s.dbPath, 'test-secret-' + 'x'.repeat(40), u], { encoding: 'utf8' }).trim();
    const cookies = { sup: cookieDe('sup'), adm: cookieDe('adm') };
    const ficha = async (usuario, pid) => (await fetch(s.base + '/api/projects/' + pid + '/ficha', { headers: { Cookie: 'smart_token=' + cookies[usuario] } })).json();
    const proyectos = async (usuario) => (await (await fetch(s.base + '/api/projects', { headers: { Cookie: 'smart_token=' + cookies[usuario] } })).json()).projects || [];

    browser = await A.chromium.launch();
    const urls = [];
    const abrir = async (usuario, ruta) => {
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
      await ctx.addCookies([{ name: 'smart_token', value: cookies[usuario], url: s.base }]);
      const p = await ctx.newPage();
      p.errores = []; p.posts = [];
      p.on('pageerror', (e) => p.errores.push(String(e)));
      p.on('request', (r) => { urls.push(r.url()); if (r.method() === 'POST' && /\/ficha$/.test(r.url())) p.posts.push(r.url()); });
      await p.goto(s.base + ruta, { waitUntil: 'domcontentloaded' });
      return p;
    };

    // ===== (1) superadministrador: dialogo nativo =====
    const sup = await abrir('sup', '/#proyectos');
    await sup.waitForSelector('table.sv-tabla tbody tr', { timeout: 20000 });
    const abrirDialogoNuevo = async (pg) => { await pg.getByRole('button', { name: 'Nuevo proyecto' }).first().click(); await pg.waitForSelector('dialog[open]', { timeout: 5000 }); };
    const dlg = (pg) => pg.locator('dialog[open]');
    const campo = (pg, etiqueta) => dlg(pg).getByLabel(etiqueta, { exact: true });
    await abrirDialogoNuevo(sup);
    for (const e of ['Planta', 'Área', 'Proveedor', 'Tipo de alojamiento', 'Dueño del proceso', 'Dueño del sistema', 'Versión del sistema', '¿Incluye funciones de IA?', '¿Decide algo GxP?', '¿Cambia con el uso?', '¿Se puede desactivar?']) {
      ok(await campo(sup, e).count() === 1, '(SA) el diálogo tiene el campo «' + e + '»');
    }
    const textoDlg = await dlg(sup).innerText();
    ok(/Quién responde por el proceso que usa el sistema\./.test(textoDlg), '(SA) el dueño del proceso trae su explicación en lenguaje llano');
    ok((await campo(sup, 'Tipo de alojamiento').locator('option').allInnerTexts()).join('|') === 'Sin definir|En la planta|Nube del proveedor|Nube del cliente|Híbrido|Otro', '(SA) alojamiento con las etiquetas en español');
    ok((await campo(sup, '¿Decide algo GxP?').locator('option').allInnerTexts()).join('|') === 'Sin responder|Sí|No|No se sabe', '(SA) las preguntas de IA ofrecen Sin responder / Sí / No / No se sabe');
    await dlg(sup).locator('input').first().fill('Gestor de muestras');
    await campo(sup, 'Planta').fill(CANARIO);
    await campo(sup, 'Área').fill('Sala 2');
    await campo(sup, 'Proveedor').fill('Proveedor Ejemplo');
    await campo(sup, 'Tipo de alojamiento').selectOption('nube_proveedor');
    await campo(sup, 'Dueño del proceso').fill('  M. Ríos  ');
    await campo(sup, 'Dueño del sistema').fill('L. Paz');
    await campo(sup, 'Versión del sistema').fill('2.1');
    await campo(sup, '¿Incluye funciones de IA?').selectOption('si');
    await campo(sup, '¿Decide algo GxP?').selectOption('no');
    await campo(sup, '¿Cambia con el uso?').selectOption('no_se');
    await campo(sup, '¿Se puede desactivar?').selectOption('si');
    await sup.screenshot({ path: CAPTURA });
    await dlg(sup).getByRole('button', { name: 'Crear proyecto' }).click();
    await sup.waitForFunction(() => /^#proyecto\/[^/]+\/accesos$/.test(location.hash), null, { timeout: 20000 });
    const idSA = (await sup.evaluate(() => location.hash)).split('/')[1];
    const fSA = await ficha('sup', idSA);
    ok(fSA.rev === 1 && fSA.es_propuesta === false, '(SA) la ficha del proyecto nuevo tiene revisión 1 guardada');
    const esperado = { 'instalacion.planta': CANARIO, 'instalacion.area': 'Sala 2', 'proveedor.razon_social': 'Proveedor Ejemplo', 'instalacion.alojamiento': 'nube_proveedor',
      'responsables.dueno_proceso': 'M. Ríos', 'responsables.dueno_sistema': 'L. Paz', 'identificacion.version_sistema': '2.1',
      'ia.incluye_ia': 'si', 'ia.decide_gxp': 'no', 'ia.cambia_con_uso': 'no_se', 'ia.desactivable': 'si' };
    const malosDatos = Object.entries(esperado).filter(([k, v]) => { const [a, c] = k.split('.'); const d = fSA.ficha.areas[a][c]; return d.valor !== v || d.origen.tipo !== 'declarado' || d.origen.ref !== 'Alta del proyecto' || d.origen.por !== 'sup'; }).map(([k]) => k);
    ok(malosDatos.length === 0, '(SA) los 11 datos quedaron declarados, «Alta del proyecto», con el superadministrador como autor' + (malosDatos.length ? ': ' + malosDatos : ''));
    execFileSync(A.PY, ['-c', ACCESO, s.dbPath, 'adm', idSA]);
    const fAdm = await ficha('adm', idSA);
    ok(fAdm.rev === 1 && fAdm.ficha.areas.instalacion.planta.origen.por === null, '(SA) un administrador ve la misma ficha con el autor oculto (null)');
    ok(sup.posts.length === 1, '(SA) el alta hizo un solo POST …/ficha');

    // ===== (3) sin ningun dato nuevo: ninguna llamada =====
    await sup.goto(s.base + '/#proyectos'); await sup.waitForSelector('table.sv-tabla tbody tr', { timeout: 20000 });
    sup.posts.length = 0;
    await abrirDialogoNuevo(sup);
    await dlg(sup).locator('input').first().fill('Proyecto sin ficha');
    await dlg(sup).getByRole('button', { name: 'Crear proyecto' }).click();
    await sup.waitForFunction(() => /^#proyecto\/[^/]+\/accesos$/.test(location.hash), null, { timeout: 20000 });
    const idSin = (await sup.evaluate(() => location.hash)).split('/')[1];
    const fSin = await ficha('sup', idSin);
    ok(fSin.rev === 0 && fSin.es_propuesta === true && sup.posts.length === 0, '(SA) sin cargar nada nuevo: rev 0, propuesta, y ningún POST …/ficha');

    // ===== (4) valor fuera de la lista cerrada: 400, proyecto creado y aviso =====
    await sup.goto(s.base + '/#proyectos'); await sup.waitForSelector('table.sv-tabla tbody tr', { timeout: 20000 });
    const antes = (await proyectos('sup')).length;
    sup.posts.length = 0;
    await abrirDialogoNuevo(sup);
    await dlg(sup).locator('input').first().fill('Proyecto con valor raro');
    await campo(sup, 'Planta').fill('Pilar');
    await campo(sup, 'Tipo de alojamiento').evaluate((sel) => { const o = document.createElement('option'); o.value = 'inventado'; o.textContent = 'Inventado'; sel.appendChild(o); sel.value = 'inventado'; });
    await dlg(sup).getByRole('button', { name: 'Crear proyecto' }).click();
    await sup.locator('dialog[open] .sv-aviso--error').waitFor({ state: 'visible', timeout: 15000 });
    ok(/El proyecto se creó, pero no se pudieron guardar los datos de la ficha\. Cargalos desde la ficha\./.test(await dlg(sup).locator('.sv-aviso--error').innerText()), '(SA) con un valor fuera de la lista: el diálogo avisa que el proyecto se creó y la ficha no');
    const visible = await sup.evaluate(() => { const d = document.querySelector('dialog[open]').getBoundingClientRect(); const a = document.querySelector('dialog[open] .sv-aviso--error').getBoundingClientRect();
      return a.height > 0 && a.top >= d.top - 1 && a.bottom <= d.bottom + 1; });
    ok(visible, '(SA) tras la falla el aviso queda dentro del área visible del diálogo (aunque se haya pulsado el botón al final del formulario)');
    ok(await dlg(sup).getByRole('button', { name: 'Guardar la ficha' }).count() === 1 && await dlg(sup).locator('input').first().isDisabled(), '(SA) con el proyecto ya creado el botón dice «Guardar la ficha» y el nombre queda deshabilitado');
    ok(sup.posts.length === 1 && (await proyectos('sup')).length === antes + 1, '(SA) el servidor rechazó la ficha (un solo intento) y el proyecto quedó creado');
    const idRaro = (await proyectos('sup')).find((p) => p.name === 'Proyecto con valor raro').id;
    ok((await ficha('sup', idRaro)).rev === 0, '(SA) y no se guardó ninguna revisión');
    await campo(sup, 'Tipo de alojamiento').selectOption('local');
    await dlg(sup).getByRole('button', { name: 'Guardar la ficha' }).click();
    await sup.waitForFunction(() => /^#proyecto\/[^/]+\/accesos$/.test(location.hash), null, { timeout: 20000 });
    ok((await proyectos('sup')).length === antes + 1 && (await ficha('sup', idRaro)).rev === 1, '(SA) reintentar corrige la ficha sin crear un segundo proyecto');
    // respuesta perdida: el servidor guarda la ficha pero el cliente no ve la respuesta; el reintento (409) cuenta como alta correcta
    await sup.goto(s.base + '/#proyectos'); await sup.waitForSelector('table.sv-tabla tbody tr', { timeout: 20000 });
    let cortada = false;
    await sup.route('**/api/projects/*/ficha', async (r) => {
      if (r.request().method() === 'POST' && !cortada) { cortada = true; await r.fetch(); await r.abort(); } else await r.continue();
    });
    await abrirDialogoNuevo(sup);
    await dlg(sup).locator('input').first().fill('Proyecto con respuesta perdida');
    await campo(sup, 'Planta').fill('Pilar');
    await dlg(sup).getByRole('button', { name: 'Crear proyecto' }).click();
    await sup.locator('dialog[open] .sv-aviso--error').waitFor({ state: 'visible', timeout: 15000 });
    const idPerdida = (await proyectos('sup')).find((p) => p.name === 'Proyecto con respuesta perdida').id;
    ok((await ficha('sup', idPerdida)).rev === 1, '(SA) respuesta perdida: el servidor sí guardó la ficha pero el diálogo avisa');
    await dlg(sup).getByRole('button', { name: 'Guardar la ficha' }).click();
    await sup.waitForFunction(() => /^#proyecto\/[^/]+\/accesos$/.test(location.hash), null, { timeout: 20000 });
    ok((await ficha('sup', idPerdida)).rev === 1 && (await proyectos('sup')).filter((p) => p.name === 'Proyecto con respuesta perdida').length === 1, '(SA) el reintento recibe 409, se trata como éxito, sigue al proyecto y no duplica nada');
    await sup.unroute('**/api/projects/*/ficha');
    const almNativo = await sup.evaluate(() => JSON.stringify([Object.entries(localStorage), Object.entries(sessionStorage)]) + location.href);
    ok(!almNativo.includes(CANARIO) && !almNativo.includes('L. Paz') && !urls.some((u) => u.includes(CANARIO) || u.includes('Ríos') || u.includes('Pilar')), 'los valores tecleados no están en la URL ni en el almacenamiento del navegador (nativo)');
    ok(sup.errores.length === 0, 'sin excepciones en la pantalla nativa' + (sup.errores.length ? ': ' + sup.errores : ''));
    await sup.context().close();

    // ===== (2) asistente clasico, administrador =====
    const preparar = async () => {
      const pg = await abrir('adm', '/index.html');
      await pg.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects, null, { timeout: 30000 });
      await pg.evaluate(([k]) => { localStorage.setItem(k, '0'); localStorage.setItem('smartValidation.conclusionsPanel.collapsed', '1'); }, [CLAVE_PANEL]);
      await pg.reload({ waitUntil: 'domcontentloaded' });
      await pg.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects && typeof window.handleProjectNew === 'function', null, { timeout: 30000 });
      await hasta(() => pg.evaluate(() => { const e = document.getElementById('splashScreen'); return !e || getComputedStyle(e).display === 'none' || getComputedStyle(e).visibility === 'hidden' || e.classList.contains('splash-removed'); }), 20000);
      await esperar(800);
      return pg;
    };
    const crearYEsperar = async (pg) => {
      const antesId = await pg.evaluate(() => window.ValidationSuite.projects.getActiveId());
      await pg.click('#wizBtnConfirm');
      await pg.waitForFunction((a) => { const v = window.ValidationSuite && window.ValidationSuite.projects; const id = v && v.getActiveId(); return !!id && id !== a; }, antesId, { timeout: 40000 });
      await pg.waitForLoadState('domcontentloaded'); await esperar(1200);
      return pg.evaluate(() => window.ValidationSuite.projects.getActiveId());
    };
    const pc = await preparar();
    await pc.evaluate(() => handleProjectNew());
    // Causa de la intermitencia (ver historial): el foco inicial del asistente llega 100 ms despues de abrirlo; si la persona (o la
    // prueba) ya esta en otro campo, se lo quitaba y lo tecleado iba al nombre del proyecto. Aqui se fuerza esa secuencia.
    await pc.focus('#wizDuenoSistema'); await esperar(400); await pc.keyboard.insertText('L. Paz');
    ok(await pc.evaluate(() => document.getElementById('wizDuenoSistema').value) === 'L. Paz' && await pc.evaluate(() => document.getElementById('wizProjectName').value) === '', '(clásico) el foco inicial del asistente no le quita el foco a quien ya está escribiendo en otro campo');
    await pc.fill('#wizDuenoSistema', '');
    await pc.fill('#wizProjectName', 'Sistema clásico con ficha');
    const idsCampos = ['wizPlanta', 'wizArea', 'wizProveedor', 'wizAlojamiento', 'wizDuenoProceso', 'wizDuenoSistema', 'wizVersion', 'wizIaIncluye', 'wizIaDecide', 'wizIaCambia', 'wizIaDesactivable'];
    ok((await Promise.all(idsCampos.map((i) => pc.locator('#' + i).count()))).every((n) => n === 1), '(clásico) el paso 1 tiene los 11 campos nuevos');
    await pc.fill('#wizPlanta', CANARIO); await pc.fill('#wizArea', 'Sala 2'); await pc.fill('#wizProveedor', 'Proveedor Ejemplo');
    await pc.selectOption('#wizAlojamiento', 'nube_proveedor');
    await pc.fill('#wizDuenoProceso', ' M. Ríos '); await pc.fill('#wizDuenoSistema', 'L. Paz'); await pc.fill('#wizVersion', '2.1');
    await pc.selectOption('#wizIaIncluye', 'si'); await pc.selectOption('#wizIaDecide', 'no'); await pc.selectOption('#wizIaCambia', 'no_se'); await pc.selectOption('#wizIaDesactivable', 'si');
    await pc.click('#wizBtnNext');
    await hasta(() => pc.evaluate(() => document.getElementById('wizStep3').style.display !== 'none'), 5000);
    const resumen = await pc.locator('#wizSummary').innerText();
    ok(/Planta\s*CANARIO-ZXQ-7731/i.test(resumen) && /Alojamiento\s*Nube del proveedor/i.test(resumen) && /¿Decide algo GxP\?\s*No\b/i.test(resumen), '(clásico) el resumen del paso 2 muestra los datos de la ficha con su etiqueta');
    const posC = []; pc.on('request', (r) => { if (r.method() === 'POST' && /\/ficha$/.test(r.url())) posC.push(r.url()); });
    const idC = await crearYEsperar(pc);
    const fC = await ficha('adm', idC);
    const malosC = Object.entries(esperado).filter(([k, v]) => { const [a, c] = k.split('.'); const d = fC.ficha.areas[a][c]; return d.valor !== v || d.origen.tipo !== 'declarado' || d.origen.ref !== 'Alta del proyecto' || d.origen.por !== 'adm'; }).map(([k]) => k);
    ok(fC.rev === 1 && fC.es_propuesta === false && malosC.length === 0, '(clásico) tras la recarga la ficha tiene los mismos 11 datos, declarados, con el administrador como autor' + (malosC.length ? ': ' + malosC : ''));
    // Excepción explícita: proveedor y versión viven en systemInfo (localStorage vscTestsData_v3); todo lo demás, y la URL, siguen limpios.
    const volcado = () => pc.evaluate(() => {
      let proveedor, version;
      const filas = Object.entries(localStorage).map(([k, v]) => {
        let o = null; try { o = JSON.parse(v); } catch (_) { /* no es JSON */ }
        const dueno = o && typeof o === 'object' ? (o.systemInfo ? o : (o.snap && o.snap.systemInfo ? o.snap : null)) : null;   // copia de trabajo o copia base (_baseSnap_*)
        if (!dueno) return [k, v];
        if (k === 'vscTestsData_v3') { proveedor = dueno.systemInfo.proveedor; version = dueno.systemInfo.versionSistema; }
        dueno.systemInfo.proveedor = ''; dueno.systemInfo.versionSistema = '';   // única excepción permitida
        return [k, JSON.stringify(o)];
      });
      return { texto: JSON.stringify([filas, Object.entries(sessionStorage)]) + location.href, proveedor, version };
    });
    const vC = await volcado();
    const otros = [CANARIO, 'L. Paz', 'Sala 2', 'M. Ríos', 'Proveedor Ejemplo'];
    ok(otros.every((t) => !vC.texto.includes(t)) && !urls.some((u) => u.includes(CANARIO) || u.includes('Proveedor') || u.includes('Ejemplo')), '(clásico) los valores tecleados no están en la URL ni en el almacenamiento del navegador (salvo proveedor y versión dentro de systemInfo)');
    ok(vC.proveedor === 'Proveedor Ejemplo' && vC.version === '2.1', '(clásico) proveedor y versión quedaron en systemInfo (localStorage vscTestsData_v3)');
    const exp = await pc.evaluate(() => { let msg = ''; const antes = window.drpAlert; window.drpAlert = (m) => { msg = String(m); }; document.getElementById('empresa').value = 'Empresa Ejemplo'; document.getElementById('ejecutor').value = 'Ejecutor Ejemplo'; const r = window.validateSystemInfo(); window.drpAlert = antes; return { r, msg, prov: document.getElementById('proveedor').value, ver: document.getElementById('versionSistema').value }; });
    ok(!/Proveedor/.test(exp.msg) && exp.prov === 'Proveedor Ejemplo' && exp.ver === '2.1', '(clásico) alta con proveedor: exportar no pide Proveedor y el formulario muestra proveedor y versión');
    // la ficha guardada es la verdad: un proveedor distinto en el formulario se reemplaza por el de la ficha al reabrir
    await pc.evaluate(async () => { document.getElementById('proveedor').value = 'Proveedor del formulario'; systemInfo.proveedor = 'Proveedor del formulario'; await saveToStorage(); });
    await esperar(3500);
    await pc.reload({ waitUntil: 'domcontentloaded' });
    await hasta(() => pc.evaluate(() => window.ValidationSuite && window.ValidationSuite.projects && document.getElementById('proveedor') && document.getElementById('proveedor').value === 'Proveedor Ejemplo'), 20000);
    await esperar(1500);
    ok(await pc.evaluate(() => document.getElementById('proveedor').value) === 'Proveedor Ejemplo', '(clásico) la ficha guardada gana: un proveedor distinto en el formulario vuelve al de la ficha al reabrir');
    ok(await pc.evaluate(() => sessionStorage.getItem('smartValidation.avisoFicha')) === null, '(clásico) sin falla no queda marca de aviso');
    await pc.context().close();

    // clasico sin ningun dato nuevo: ni llamada ni revision
    const pd = await preparar();
    const posD = []; pd.on('request', (r) => { if (r.method() === 'POST' && /\/ficha$/.test(r.url())) posD.push(r.url()); });
    await pd.evaluate(() => handleProjectNew());
    await pd.fill('#wizProjectName', 'Sistema clásico sin ficha');
    await pd.click('#wizBtnNext');
    await hasta(() => pd.evaluate(() => document.getElementById('wizStep3').style.display !== 'none'), 5000);
    const idD = await crearYEsperar(pd);
    const fD = await ficha('adm', idD);
    ok(fD.rev === 0 && fD.es_propuesta === true && posD.length === 0, '(clásico) sin datos nuevos: rev 0, propuesta y ningún POST …/ficha');
    // proyecto viejo: proveedor y versión solo en la ficha -> al abrir se completan en el formulario
    ok(await pd.evaluate(() => document.getElementById('proveedor').value) === '', '(clásico) proyecto sin proveedor: el formulario arranca vacío');
    const rp = await pd.evaluate(([id]) => window.VS.Storage.ficha(id, 'POST', '', { base_rev: 0, motivo: 'Carga de prueba', cambios: { campos: {
      'proveedor.razon_social': { valor: 'Proveedor Viejo', fuente: { tipo: 'declarado', ref: 'Alta del proyecto' } },
      'identificacion.version_sistema': { valor: '7.0', fuente: { tipo: 'declarado', ref: 'Alta del proyecto' } } } } }), [idD]);
    ok(rp && rp.status === 200, '(clásico) la ficha del proyecto viejo recibe proveedor y versión');
    await pd.reload({ waitUntil: 'domcontentloaded' });
    const completo = await hasta(() => pd.evaluate(() => document.getElementById('proveedor') && document.getElementById('proveedor').value === 'Proveedor Viejo'), 20000);
    ok(!!completo && await pd.evaluate(() => document.getElementById('versionSistema').value) === '7.0', '(clásico) proyecto viejo: proveedor y versión se completan desde la ficha al abrir');
    ok(await pd.evaluate(() => { let m = ''; const a = window.drpAlert; window.drpAlert = (x) => { m = String(x); }; document.getElementById('empresa').value = 'E'; document.getElementById('ejecutor').value = 'X'; const r = window.validateSystemInfo(); window.drpAlert = a; return !/Proveedor/.test(m); }), '(clásico) proyecto viejo: exportar no pide Proveedor');
    await pd.context().close();

    // clasico con valor fuera de la lista cerrada: 400 real del servidor
    const pf = await preparar();
    await pf.evaluate(() => handleProjectNew());
    await pf.fill('#wizProjectName', 'Sistema clásico con valor raro');
    await pf.fill('#wizPlanta', 'Pilar');
    await pf.evaluate(() => { const sel = document.getElementById('wizAlojamiento'); const o = document.createElement('option'); o.value = 'inventado'; o.textContent = 'Inventado'; sel.appendChild(o); sel.value = 'inventado'; });
    await pf.click('#wizBtnNext');
    await hasta(() => pf.evaluate(() => document.getElementById('wizStep3').style.display !== 'none'), 5000);
    const idF = await crearYEsperar(pf);
    const avisoF = await hasta(async () => (await pf.evaluate(() => Array.from(document.querySelectorAll('#notificationContainer .notification')).map((n) => n.textContent))).some((t) => t.includes('El proyecto se creó, pero no se pudieron guardar los datos de la ficha.')), 25000, 200);
    ok(!!idF && !!avisoF && (await ficha('adm', idF)).rev === 0, '(clásico) valor fuera de la lista: el servidor responde 400, el proyecto queda creado, aparece el aviso tras recargar y no hay revisión');
    await pf.context().close();

    // clasico con falla: marca '1', aviso y marca borrada al leerla
    const pe = await preparar();
    await pe.route('**/api/projects/*/ficha', (r) => (r.request().method() === 'POST' ? r.fulfill({ status: 500, contentType: 'application/json', body: '{"ok":false,"error":"Error interno."}' }) : r.continue()));
    await pe.evaluate(() => handleProjectNew());
    await pe.fill('#wizProjectName', 'Sistema clásico con falla');
    await pe.fill('#wizPlanta', 'Pilar');
    await pe.click('#wizBtnNext');
    await hasta(() => pe.evaluate(() => document.getElementById('wizStep3').style.display !== 'none'), 5000);
    const idE = await crearYEsperar(pe);
    const avisoE = await hasta(async () => (await pe.evaluate(() => Array.from(document.querySelectorAll('#notificationContainer .notification')).map((n) => n.textContent))).some((t) => t.includes('El proyecto se creó, pero no se pudieron guardar los datos de la ficha. Cargalos desde la ficha.')), 25000, 200);
    ok(!!idE && !!avisoE, '(clásico) con la ficha fallando el proyecto existe y aparece el aviso');
    ok(await pe.evaluate(() => sessionStorage.getItem('smartValidation.avisoFicha')) === null, '(clásico) la marca se borra al leerla');
    ok((await ficha('adm', idE)).rev === 0, '(clásico) y no hay revisión guardada');
    await pe.context().close();
  } catch (e) {
    console.log('FALLA excepción: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    if (s) { const quedo = await s.detener(); ok(quedo, 'servidor de prueba detenido'); }
  }
  if (fallos) { console.log(fallos + ' caso(s) con fallas'); process.exit(1); }
  console.log('TODO OK');
})();
