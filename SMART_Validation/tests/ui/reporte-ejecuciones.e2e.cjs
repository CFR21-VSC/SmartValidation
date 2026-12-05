// Prueba e2e de la pantalla Reporte de ejecuciones (#proyecto/<id>/reporte): servidor aislado con autenticacion real,
// datos inventados genericos. Puertos 13300-13349 (SV_PUERTO_BASE). El servidor se detiene siempre al terminar.
process.env.SV_PUERTO_BASE = process.env.SV_PUERTO_BASE || '13300';
const fs = require('fs'), path = require('path');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const PA = '11111111-1111-4111-8111-111111111111'; // Planilla de estabilidad (con ejecuciones)
const PB = '22222222-2222-4222-8222-222222222222'; // Otro proyecto (sin ejecuciones)
const PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';
const ROTA = 'data:image/png;base64,AAAA';
// Formato real que guarda la clasica en `observations` (js/logica-modular.js, _syncTestExecution).
const meta = (n, extra) => Object.assign({ uid: 'ev_interno_' + n, step: n, description: 'Paso ' + String(n).padStart(3, '0'), resultado: 'PASA', size: '209.4 KB', dimensions: '0x0',
  captureTimestamp: new Date(Date.UTC(2025, 10, 20, 14, n, 0)).toISOString(), timestamp: '', executor: '', observacion: '', operacion: '', usuarioPrueba: '', rolPrueba: '', criterioRef: '' }, extra || {});
const OBS_CLASICA = JSON.stringify({ evidences: [meta(1), meta(2, { description: 'Paso con <img src=x onerror=window.__xss2=1>', observacion: 'Demora de dos segundos' }), meta(3)] });
const XSS = 'Ingreso de lote con <img src=x onerror=window.__xss=1>';

const SEMILLA = [
  'import sqlite3, sys, json, os, hashlib, time, uuid',
  'db, spec = sys.argv[1], json.loads(sys.argv[2])',
  'def h(p):',
  '    salt = os.urandom(16)',
  "    return 'pbkdf2_sha256$1000$%s$%s' % (salt.hex(), hashlib.pbkdf2_hmac('sha256', p.encode(), salt, 1000).hex())",
  'c = sqlite3.connect(db, timeout=10)',
  'now = time.time()',
  "for pid, name, snap in spec['projects']:",
  '    c.execute("INSERT INTO projects (id,name,system_name,cliente,status,snapshot_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)", (pid, name, \'SYS\', \'Cliente\', \'in_progress\', json.dumps(snap), now, now))',
  "for u in spec['users']:",
  '    uid = str(uuid.uuid4())',
  '    c.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (uid, u[\'u\'], u[\'d\'], None, h(spec[\'pass\']), u[\'role\'], 1, 0, 0, 0, None, now, now))',
  "    for pid in u['proy']:",
  '        c.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (uid, pid, \'read\', now))',
  "for e in spec['exec']:",
  '    c.execute("INSERT INTO test_executions (id,project_id,test_id,status,notes,observations,evidence_ids,finalized,executed_by,executed_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)", (e[\'p\'] + \'_\' + e[\'id\'], e[\'p\'], e[\'id\'], e[\'status\'], e.get(\'notes\', \'\'), e.get(\'obs\', \'\'), json.dumps(e.get(\'ev\', [])), e.get(\'fin\', 0), e.get(\'by\'), e[\'at\'], e[\'at\']))',
  "for p, cid, data in spec['img']:",
  '    c.execute("INSERT INTO evidence_images (compound_id,project_id,data,size_bytes,updated_at) VALUES (?,?,?,?,?)", (cid, p, data, len(data), now))',
  'c.commit(); c.close()'
].join('\n');

const T0 = 1764000000; // 24/11/2025, fecha fija inventada
const SNAP = {
  version: '3.0',
  protocols: [{ id: 'pr1', name: 'Protocolo de calificación operativa', code: 'POQ-001' }, { id: 'pr2', name: 'Protocolo de calificación de instalación', code: 'PIQ-001' }],
  groups: [{ id: 'g1', name: 'Carga de datos', protocolId: 'pr1' }, { id: 'g2', name: 'Cálculos', protocolId: 'pr1' }, { id: 'g3', name: 'Instalación', protocolId: 'pr2' }],
  tests: [
    { id: 't1', tcId: 'TC-OQ-001', name: 'Ingreso de lote válido', groupId: 'g1' },
    { id: 't2', tcId: 'TC-OQ-002', name: XSS, groupId: 'g1' },
    { id: 't3', tcId: 'TC-OQ-003', name: 'Cálculo de la media', groupId: 'g2' },
    { id: 't4', tcId: 'TC-OQ-004', name: 'Cálculo del desvío', groupId: 'g2' },
    { id: 't5', tcId: 'TC-IQ-001', name: 'Verificación de versión', groupId: 'g3' },
    { id: 't6', tcId: 'TC-IQ-002', name: 'Verificación de macros', groupId: 'g3' }
  ]
};
const SPEC = {
  pass: A.PASS,
  projects: [[PA, 'Planilla de estabilidad', SNAP], [PB, 'Otro proyecto', { version: '3.0', protocols: [], groups: [], tests: [] }]],
  users: [
    { u: 'adm', d: 'Lucia Fernandez', role: 'admin', proy: [PA, PB] },
    { u: 'ana', d: 'Ana Analista', role: 'analyst', proy: [PA] },
    { u: 'aud', d: 'Marta Ruiz', role: 'auditor', proy: [PA, PB] },
    { u: 'fuera', d: 'Pedro Externo', role: 'auditor', proy: [PB] }
  ],
  exec: [
    { p: PA, id: 't1', status: 'PASA', fin: 1, by: 'maria', at: T0, notes: 'Sin novedades en la carga.', ev: ['ev_t1_a', 'ev_t1_b'] },
    { p: PA, id: 't2', status: 'PASA CON OBSERVACIONES', fin: 0, by: 'pedro', at: T0 + 3600, obs: 'Se advirtió demora al guardar el lote.', ev: ['ev_t2_a'] },
    { p: PA, id: 't3', status: 'NO PASA', fin: 0, by: null, at: T0 + 7200, obs: 'Valor fuera del límite de aceptación.' },
    { p: PA, id: 't4', status: '', fin: 0, by: 'dev', at: T0 + 8000, obs: OBS_CLASICA, ev: ['ev_t4_a', 'ev_t4_b', 'ev_t4_c'] },
    { p: PA, id: 't5', status: 'PASA', fin: 1, by: 'ana', at: T0 + 9000 },
    { p: PA, id: 't6', status: '', fin: 0, by: null, at: T0 + 9500, obs: '{"evidences":[{"uid":"ev_cortado' }
  ],
  img: [[PA, 'ev_t1_a', PNG], [PA, 'ev_t1_b', PNG], [PA, 'ev_t2_a', ROTA]]
};

(async () => {
  let s = null, browser = null;
  try {
    const malos = [];
    const fuente = fs.readFileSync(path.join(A.SRV, 'ui', 'screens', 'reporte-ejecuciones.js'), 'utf8');
    for (const [n, re] of [['innerHTML', /innerHTML|outerHTML|insertAdjacentHTML/], ['style=', /style\s*=/], ['.style.', /\.style\b/], ['onclick=', /\bon[a-z]+\s*=/i],
      ['alert(', /\balert\s*\(/], ['confirm(', /\bconfirm\s*\(/], ['prompt(', /\bprompt\s*\(/], ['color literal', /#[0-9a-fA-F]{3,8}\b/]]) if (re.test(fuente)) malos.push(n);
    ok(malos.length === 0, 'archivo sin innerHTML, style=, .style., onclick=, alert(, confirm(, prompt( ni colores literales' + (malos.length ? ': ' + malos : ''));
    ok(A.archivosLimpios(['ui/screens/reporte-ejecuciones.js']).length === 0, 'revision comun de la interfaz nueva');
    ok(!/#[0-9a-fA-F]{3,8}\b|rgba?\s*\(/.test(fs.readFileSync(path.join(A.SRV, 'ui', 'shell.css'), 'utf8')), 'shell.css (incluida la hoja de impresion) sin colores literales');

    s = await A.arrancar({ auth: true });
    console.log('servidor aislado puerto ' + s.port + ' pid ' + s.pid);
    ok(s.port >= 13300 && s.port < 13350, 'puerto en el rango 13300-13349: ' + s.port);
    execFileSync(A.PY, ['-c', SEMILLA, s.dbPath, JSON.stringify(SPEC)]);
    const base = s.base;
    browser = await A.chromium.launch();

    const cookies = {};
    const entrar = async (usuario, hash, ancho) => {
      // El login tiene tope de 5 por minuto: una sesion por usuario, reutilizada.
      const cookie = cookies[usuario] || (cookies[usuario] = await A.login(base, usuario));
      const c = await browser.newContext({ viewport: { width: ancho || 1440, height: 900 } });
      await c.addCookies([{ name: 'smart_token', value: cookie, url: base }]);
      const pg = await c.newPage();
      const pedidos = { imagenes: [], reporte: [], otros: [], errores: [] };
      pg.on('pageerror', (e) => pedidos.errores.push(String(e)));
      pg.on('request', (r) => {
        const u = new URL(r.url());
        if (/\/api\/projects\/[^/]+\/evidence\/[^/]+$/.test(u.pathname)) pedidos.imagenes.push(u.pathname);
        else if (/execution-report$/.test(u.pathname)) pedidos.reporte.push(u.pathname);
        if (r.method() !== 'GET') pedidos.otros.push(r.method() + ' ' + u.pathname);
      });
      await pg.goto(base + '/' + hash, { waitUntil: 'domcontentloaded' });
      return { c, pg, pedidos };
    };
    const cifras = (pg) => pg.evaluate(() => Object.fromEntries([...document.querySelectorAll('.sv-cifra')].map((n) => [n.querySelector('dt').textContent.trim(), n.querySelector('dd').textContent.trim()])));
    const HASH = '#proyecto/' + PA + '/reporte';

    // ===== roles: administrador, analista y auditor miembros ven el reporte =====
    for (const u of ['adm', 'ana', 'aud']) {
      const { c, pg, pedidos } = await entrar(u, HASH);
      await pg.locator('.sv-rep-fila').first().waitFor({ timeout: 15000 });
      const n = await cifras(pg);
      const esperado = { 'Pruebas totales': '6', 'Ejecutadas': '4', 'Pasa': '2', 'No pasa': '1', 'Pasa con observaciones': '1', 'En curso': '1', 'Sin ejecutar': '1', 'Finalizadas': '2' };
      ok(Object.entries(esperado).every(([k, v]) => n[k] === v), '(' + u + ') resumen en numeros coincide con lo sembrado: ' + JSON.stringify(n));
      ok(await pg.locator('h1').innerText() === 'Reporte de ejecuciones', '(' + u + ') titulo "Reporte de ejecuciones"');
      ok((await pg.locator('.sv-sub').first().innerText()).includes('Planilla de estabilidad'), '(' + u + ') subtitulo con el nombre del proyecto');
      ok(/Generado el \d\d\/\d\d\/\d{4} \d\d:\d\d/.test(await pg.locator('.sv-rep-generado').innerText()), '(' + u + ') fecha y hora de generacion');
      ok(pedidos.imagenes.length === 0 && pedidos.reporte.length === 1, '(' + u + ') al abrir NO se pidio ninguna imagen (1 pedido del reporte, 0 de imagenes)');
      ok(pedidos.otros.length === 0, '(' + u + ') ningun pedido que no sea GET: ' + pedidos.otros.join(','));
      await c.close();
    }

    // ===== un no miembro no =====
    const fuera = await entrar('fuera', HASH);
    await fuera.pg.waitForFunction(() => !/\/reporte$/.test(location.hash), null, { timeout: 15000 });
    ok(await fuera.pg.locator('.sv-rep-fila').count() === 0 && (await fuera.pg.locator('body').innerText()).includes('No existe o no tenés acceso a ese proyecto.'), '(no miembro) vuelve a la lista con el aviso y sin datos del reporte');
    const rf = await fuera.pg.evaluate(async (p) => (await fetch('/api/projects/' + p + '/execution-report')).status, PA);
    ok(rf === 404, '(no miembro) el servidor responde 404: ' + rf);
    await fuera.c.close();

    // ===== auditor: agrupacion, filtros, evidencias, dialogo =====
    const { c, pg: p, pedidos } = await entrar('aud', HASH, 1440);
    await p.locator('.sv-rep-fila').first().waitFor({ timeout: 15000 });
    const filas = p.locator('.sv-rep-fila');
    const titulos = (await p.locator('.sv-rep-protocolo > h2, .sv-rep-carpeta > h3').allInnerTexts()).map((t) => t.replace(/\s+/g, ' ').trim());
    ok(titulos.length === 5 && titulos[0].includes('Protocolo de calificación operativa') && titulos[0].includes('POQ-001') && titulos[1].includes('Carga de datos') && titulos[2].includes('Cálculos') && titulos[3].includes('Protocolo de calificación de instalación') && titulos[4].includes('Instalación'),
      '(agrupacion) protocolo > carpeta > prueba en el orden del trabajo: ' + titulos.join(' | '));
    ok(await p.locator('.sv-rep-protocolo').first().locator('.sv-rep-carpeta').count() === 2 && await p.locator('.sv-rep-carpeta').first().locator('.sv-rep-fila').count() === 2, '(agrupacion) dos carpetas en el primer protocolo y dos pruebas en la primera carpeta');
    const fila = (id) => p.locator('.sv-rep-fila', { hasText: id });
    const t = async (id) => (await fila(id).innerText()).replace(/\s+/g, ' ');
    ok((await t('TC-OQ-001')).includes('Ingreso de lote válido') && (await t('TC-OQ-001')).includes('Pasa') && (await t('TC-OQ-001')).includes('maria') && /\d\d\/\d\d\/\d{4} \d\d:\d\d/.test(await t('TC-OQ-001')) && (await t('TC-OQ-001')).includes('Sin novedades en la carga.'), '(fila) identificador, nombre, resultado, quien, cuando y notas');
    ok((await t('TC-OQ-001')).includes('Finalizada: Sí') && (await t('TC-OQ-002')).includes('Finalizada: No'), '(fila) finalizada dicha con texto');
    ok((await t('TC-OQ-002')).includes('Pasa con observaciones') && (await t('TC-OQ-002')).includes('Se advirtió demora al guardar el lote.'), '(fila) pasa con observaciones y su texto');
    ok((await t('TC-OQ-003')).includes('No pasa') && (await t('TC-OQ-003')).includes('Valor fuera del límite') && (await t('TC-OQ-003')).includes('—'), '(fila) no pasa; ejecutor del superadministrador/ausente se ve "—"');
    ok((await t('TC-IQ-002')).includes('Sin ejecutar') && !(await t('TC-IQ-002')).includes('evidences'), '(fila) prueba sin nada registrado (JSON cortado incluido) dice "Sin ejecutar" y no muestra el JSON');
    {
      // defecto reportado: JSON crudo de la clasica en la columna de notas, "Sin ejecutar" con pasos y "dev" como ejecutor
      const f4 = (await t('TC-OQ-004'));
      ok(!/evidences|uid|ev_interno|dimensions|captureTimestamp|[{}]|criterioRef/.test(f4), '(defecto) la fila no muestra JSON ni claves internas: ' + f4);
      ok(f4.includes('En curso') && f4.includes('3 pasos, 3 pasan') && !f4.includes('Sin ejecutar'), '(defecto) con pasos y sin estado propio dice "En curso: 3 pasos, 3 pasan", no "Sin ejecutar"');
      ok(f4.includes('Finalizada: No') && f4.includes('Modo desarrollo') && !/dev/.test(f4.replace('Modo desarrollo', '')), '(defecto) el ejecutor "dev" se ve "Modo desarrollo"');
      ok((await t('TC-IQ-001')).includes('Ana Analista'), '(ejecuto) con usuario real se muestra el nombre visible');
      ok((await t('TC-OQ-001')).includes('maria'), '(ejecuto) sin nombre visible se muestra el usuario');
      const verPasos = fila('TC-OQ-004').getByRole('button', { name: /Ver pasos \(3\)/ });
      ok(await verPasos.getAttribute('aria-expanded') === 'false' && await p.locator('.sv-rep-pasos').first().isHidden(), '(pasos) lista cerrada al abrir');
      await verPasos.click();
      const lista = p.locator('.sv-rep-pasos').first();
      await lista.waitFor({ state: 'visible', timeout: 5000 });
      const txt = (await lista.innerText()).replace(/\s+/g, ' ');
      ok(await lista.locator('li').count() === 3 && txt.includes('Paso 001') && txt.includes('Demora de dos segundos') && /20\/11\/2025 \d\d:\d\d/.test(txt) && (await lista.locator('.sv-pildora--bien').count()) === 3, '(pasos) tres pasos con numero, descripcion, pildora Pasa, observacion y fecha local: ' + txt);
      ok(!/evidences|uid|ev_interno|dimensions|[{}]/.test(txt) && await p.evaluate(() => window.__xss2 === undefined && !document.querySelector('img[src="x"]')), '(pasos) sin JSON ni claves internas y la descripcion con etiqueta es texto');
      ok(await verPasos.getAttribute('aria-expanded') === 'true', '(pasos) aria-expanded=true');
      await verPasos.click();
      ok(await lista.isHidden(), '(pasos) se vuelve a cerrar');
    }
    ok((await p.locator('body').innerText()).includes('<img src=x onerror=window.__xss=1>') && await p.evaluate(() => window.__xss === undefined && !document.querySelector('img[src="x"]')), '(XSS) el nombre con etiqueta se ve como texto y no se ejecuta');
    ok((await p.locator('.sv-rep-contador').innerText()).includes('6 de 6'), '(contador) "6 de 6"');

    // filtros
    await p.getByLabel('Resultado', { exact: true }).selectOption({ label: 'No pasa' });
    ok(await filas.count() === 1 && (await p.locator('.sv-rep-contador').innerText()).includes('1 de 6'), '(filtro) resultado No pasa: 1 de 6');
    await p.getByLabel('Resultado', { exact: true }).selectOption({ label: 'Sin ejecutar' });
    ok(await filas.count() === 1, '(filtro) resultado Sin ejecutar: 1');
    await p.getByLabel('Resultado', { exact: true }).selectOption({ label: 'En curso' });
    ok(await filas.count() === 1 && await fila('TC-OQ-004').count() === 1, '(filtro) resultado En curso: 1');
    await p.getByLabel('Resultado', { exact: true }).selectOption('');
    await p.getByLabel('Protocolo', { exact: true }).selectOption({ label: 'PIQ-001 · Protocolo de calificación de instalación' });
    ok(await filas.count() === 2 && await fila('TC-IQ-001').count() === 1 && await p.locator('.sv-rep-protocolo').count() === 1, '(filtro) protocolo de instalacion: 2 pruebas, un solo protocolo');
    await p.getByLabel('Protocolo', { exact: true }).selectOption('');
    await p.getByLabel('Buscar', { exact: true }).fill('tc-oq-004');
    ok(await filas.count() === 1 && await fila('TC-OQ-004').count() === 1, '(filtro) texto por identificador (sin distinguir mayusculas)');
    await p.getByLabel('Buscar', { exact: true }).fill('media');
    ok(await filas.count() === 1 && await fila('TC-OQ-003').count() === 1, '(filtro) texto por nombre');
    await p.getByLabel('Buscar', { exact: true }).fill('');
    await p.getByLabel('Solo con observaciones').check();
    ok(await filas.count() === 3 && await fila('TC-OQ-002').count() === 1 && await fila('TC-OQ-003').count() === 1 && await fila('TC-OQ-004').count() === 1, '(filtro) solo con observaciones: 3 (incluye la observacion de un paso)');
    await p.getByLabel('Buscar', { exact: true }).fill('zzz');
    await p.getByText('Ninguna prueba coincide con los filtros').waitFor({ timeout: 5000 });
    ok((await p.locator('.sv-rep-contador').innerText()).includes('0 de 6'), '(filtro) sin coincidencias: mensaje y contador 0 de 6');
    await p.getByLabel('Buscar', { exact: true }).fill('');
    await p.getByLabel('Solo con observaciones').uncheck();
    ok(await filas.count() === 6, '(filtro) al limpiar vuelven las 6 pruebas');

    // evidencias a demanda
    ok(pedidos.imagenes.length === 0, '(evidencia) tras filtrar sigue sin haberse pedido ninguna imagen');
    const ver1 = fila('TC-OQ-001').getByRole('button', { name: /Ver evidencia \(2\)/ });
    ok(await ver1.getAttribute('aria-expanded') === 'false', '(evidencia) "Ver evidencia (2)" cerrado');
    await ver1.click();
    await p.locator('.sv-rep-miniatura img').first().waitFor({ timeout: 10000 });
    await p.waitForFunction(() => document.querySelectorAll('.sv-rep-miniatura img').length === 2 && [...document.querySelectorAll('.sv-rep-miniatura img')].every((i) => i.complete && i.naturalWidth > 0), null, { timeout: 10000 });
    ok(pedidos.imagenes.length === 2 && pedidos.imagenes.every((u) => /ev_t1_[ab]$/.test(u)), '(evidencia) al desplegar se pidieron SOLO las 2 imagenes de esa prueba: ' + pedidos.imagenes.join(','));
    ok(await ver1.getAttribute('aria-expanded') === 'true', '(evidencia) aria-expanded=true al desplegar');
    ok(await p.locator('.sv-rep-miniatura img').first().getAttribute('alt') === 'Evidencia ev_t1_a' && (await p.locator('.sv-rep-miniatura img').first().getAttribute('src')).startsWith('data:image/'), '(evidencia) miniatura con texto alternativo con el identificador y src data:image/');
    await ver1.click();
    await ver1.click();
    ok(pedidos.imagenes.length === 2, '(evidencia) cerrar y volver a abrir no repite los pedidos');

    // dialogo
    const mini = p.locator('.sv-rep-miniatura').first();
    await mini.focus();
    await p.keyboard.press('Enter');
    const dlg = p.locator('dialog.sv-dialogo[open]');
    await dlg.waitFor({ timeout: 5000 });
    ok(await dlg.locator('img').getAttribute('alt') === 'Evidencia ev_t1_a' && (await dlg.locator('h2').innerText()).includes('ev_t1_a'), '(dialogo) imagen grande con alt y titulo con el identificador');
    ok(await p.evaluate(() => !!document.activeElement && document.activeElement.closest('dialog') !== null), '(dialogo) el foco entra al dialogo');
    await p.keyboard.press('Escape');
    await p.waitForFunction(() => !document.querySelector('dialog[open]'));
    ok(await p.evaluate(() => document.activeElement && document.activeElement.classList.contains('sv-rep-miniatura') && document.activeElement.querySelector('img').alt === 'Evidencia ev_t1_a'), '(dialogo) Escape cierra y el foco vuelve a la miniatura');
    await mini.click();
    await dlg.waitFor({ timeout: 5000 });
    await dlg.getByRole('button', { name: 'Cerrar' }).click();
    ok(await dlg.count() === 0, '(dialogo) el boton Cerrar tambien cierra');

    // imagen que no carga
    await fila('TC-OQ-002').getByRole('button', { name: /Ver evidencia \(1\)/ }).click();
    await p.getByText(/No se pudo mostrar la evidencia ev_t2_a/).waitFor({ timeout: 10000 });
    ok(true, '(evidencia) una imagen que no carga lo dice con su identificador');
    ok(await fila('TC-IQ-002').getByRole('button').count() === 0 && (await t('TC-IQ-002')).includes('Sin evidencias'), '(evidencia) una prueba sin evidencias ni pasos no ofrece boton');

    // solo lectura absoluta
    const controles = await p.evaluate(() => {
      const v = document.getElementById('sv-vista');
      return {
        botones: [...v.querySelectorAll('button')].filter((b) => !b.closest('dialog')).map((b) => b.textContent.trim()),
        formularios: v.querySelectorAll('form, textarea, input[type=submit], input[type=file], [contenteditable]').length,
        enlaces: v.querySelectorAll('a').length,
        entradas: [...v.querySelectorAll('input')].map((i) => i.type)
      };
    });
    ok(controles.botones.every((b) => b === '' || /^(Actualizar|Imprimir|Ver evidencia.*|Ocultar evidencia.*|Ver pasos.*)$/.test(b)), '(solo lectura) botones solo de consulta: ' + [...new Set(controles.botones)].join(' | '));
    ok(controles.formularios === 0 && controles.enlaces === 0 && controles.entradas.every((x) => x === 'text' || x === 'search' || x === 'checkbox'), '(solo lectura) sin formularios, subidas ni enlaces a otras secciones');
    const nav = await p.locator('#sv-nav').innerText();
    ok(!/Documentos|Resumen|Accesos|Ejecución\b/.test(nav.replace('Reporte de ejecuciones', '')), '(auditor) el menu no ofrece secciones que no tiene');
    ok(pedidos.otros.length === 0 && pedidos.errores.length === 0, '(solo lectura) toda la sesion sin pedidos de escritura ni errores de pagina ' + pedidos.errores.join(';'));

    // teclado: los filtros y los botones se alcanzan con Tab
    await p.getByLabel('Buscar', { exact: true }).focus();
    await p.keyboard.press('Tab'); await p.keyboard.press('Tab'); await p.keyboard.press('Tab');
    ok(await p.evaluate(() => document.activeElement.tagName) !== 'BODY', '(teclado) Tab recorre los filtros');

    // impresion
    await p.getByLabel('Resultado', { exact: true }).selectOption({ label: 'Pasa' });
    await p.emulateMedia({ media: 'print' });
    ok(await p.evaluate(() => getComputedStyle(document.getElementById('sv-nav')).display === 'none' && getComputedStyle(document.querySelector('.sv-rep-filtros')).display === 'none'), '(impresion) sin barra lateral ni filtros');
    ok(await p.evaluate(() => { const m = document.getElementById('sv-contenido'); return m.scrollHeight <= m.clientHeight + 2; }), '(impresion) el contenido no queda recortado en una sola pantalla');
    // al imprimir: todo desplegado y una linea con los filtros aplicados y la fecha de emision
    await p.evaluate(() => window.dispatchEvent(new Event('beforeprint')));
    const antesImp = await p.evaluate(() => ({ ocultos: [...document.querySelectorAll('.sv-rep-detalle')].filter((x) => x.hidden && x.querySelector('li')).length,
      linea: (document.querySelector('.sv-rep-impresion') || {}).textContent || '', lineaVisible: getComputedStyle(document.querySelector('.sv-rep-impresion')).display }));
    ok(antesImp.ocultos === 0, '(impresion) al imprimir no queda ninguna fila de pasos o evidencias oculta');
    ok(/Emitido el/.test(antesImp.linea) && /Resultado: Pasa/.test(antesImp.linea), '(impresion) la hoja lleva la fecha de emision y el filtro aplicado: ' + antesImp.linea);
    ok(antesImp.lineaVisible === 'block', '(impresion) la linea de filtros se ve al imprimir');
    await p.evaluate(() => window.dispatchEvent(new Event('afterprint')));
    await p.emulateMedia({ media: 'screen' });
    await p.getByLabel('Resultado', { exact: true }).selectOption({ label: 'Todos' });

    // capturas y desborde
    fs.mkdirSync(path.join(A.SRV, '..', '..', '..', 'docs-privados', 'tablero-avance', 'img'), { recursive: true });
    await p.getByLabel('Buscar', { exact: true }).fill('');
    await p.waitForTimeout(400);
    const destino = process.env.SV_CAPTURA || path.join(s.tmp, 'pantalla-reporte.png');
    await p.screenshot({ path: destino });
    console.log('INFO  captura: ' + destino);
    await c.close();
    const c12 = await entrar('aud', HASH, 1280);
    await c12.pg.locator('.sv-rep-fila').first().waitFor({ timeout: 15000 });
    ok(await c12.pg.evaluate(() => { const m = document.getElementById('sv-contenido'); return m.scrollWidth <= m.clientWidth + 1; }), '(1280) la pantalla no desborda en horizontal');
    await c12.c.close();

    // ===== vacio, error con reintento, 413 =====
    const vacio = await entrar('adm', '#proyecto/' + PB + '/reporte');
    await vacio.pg.getByText('Todavía no hay ejecuciones registradas en este proyecto.').waitFor({ timeout: 15000 });
    ok(await vacio.pg.locator('.sv-rep-fila').count() === 0, '(vacio) mensaje y sin tabla');
    await vacio.c.close();

    const ck = cookies.aud;
    const cx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    await cx.addCookies([{ name: 'smart_token', value: ck, url: base }]);
    const q = await cx.newPage();
    let fallar = true;
    await q.route('**/api/projects/' + PA + '/execution-report', async (route) => {
      if (fallar) return route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ ok: false, error: 'Falla simulada del servidor.' }) });
      return route.continue();
    });
    let soltar; const frena = new Promise((r) => { soltar = r; });
    await q.route('**/api/projects/' + PB + '/execution-report', async (route) => { await frena; await route.continue(); });
    await q.goto(base + '/#proyecto/' + PB + '/reporte', { waitUntil: 'domcontentloaded' });
    await q.getByText('Cargando el reporte…').waitFor({ timeout: 15000 });
    ok(true, '(carga) se muestra "Cargando el reporte…"');
    soltar();
    await q.goto(base + '/' + HASH, { waitUntil: 'domcontentloaded' });
    await q.getByText('Falla simulada del servidor.').waitFor({ timeout: 15000 });
    const reint = q.getByRole('button', { name: 'Reintentar' });
    ok(await reint.count() === 1, '(error) mensaje del servidor y boton Reintentar');
    fallar = false;
    await reint.click();
    await q.locator('.sv-rep-fila').first().waitFor({ timeout: 15000 });
    ok(await q.locator('.sv-rep-fila').count() === 6, '(error) Reintentar carga el reporte');
    await q.unroute('**/api/projects/' + PA + '/execution-report');
    await q.route('**/api/projects/' + PA + '/execution-report', (route) => route.fulfill({ status: 413, contentType: 'application/json', body: JSON.stringify({ ok: false, reason: 'too_large', error: 'El reporte es demasiado grande para mostrarse.' }) }));
    await q.getByRole('button', { name: 'Actualizar' }).click();
    await q.getByText('El reporte es demasiado grande para mostrarse.').waitFor({ timeout: 15000 });
    ok(true, '(413) se muestra el texto del servidor');
    await cx.close();
  } catch (e) {
    console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    if (s) ok(await s.detener(), 'servidor detenido (puerto ' + s.port + ' sin escucha)');
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
process.on('unhandledRejection', (e) => { console.log('FALLA rechazo no manejado: ' + (e && e.stack || e)); process.exit(1); });
