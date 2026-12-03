// Prueba e2e de la pantalla Documentos del proyecto (#proyecto/<id>/documentos): base aislada, datos inventados,
// Firmas simulado; el servidor se detiene siempre al terminar.
const fs = require('fs'), path = require('path');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const P1 = '11111111-1111-4111-8111-111111111111';
const P2 = '22222222-2222-4222-8222-222222222222';
const T0 = Math.floor(Date.now() / 1000) - 86400;

async function crearProyecto(base, nombre, sistema) {
  const r = await fetch(base + '/api/projects', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: nombre, system_name: sistema, cliente: 'Cliente de prueba', gamp_category: '4' }) });
  const j = await r.json();
  if (!j.ok) throw new Error('no se pudo crear ' + nombre);
  const snap = { version: '3.0', systemInfo: { systemName: sistema }, protocols: [], groups: [], tests: [], projectData: {}, packageDocs: [] };
  const s = await fetch(base + '/api/projects/' + j.id + '/snapshot', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ snapshot: snap, projectName: nombre, baseRev: 0 }) });
  if (!s.ok) throw new Error('snapshot ' + s.status);
  return j.id;
}

(async () => {
  let s1 = null, s2 = null, browser = null;
  try {
    // Reglas de la interfaz nueva: sin innerHTML, style=, .style., handlers en linea ni alert/confirm/prompt
    const malos = A.archivosLimpios(['ui/screens/documentos.js', 'ui/documentos-datos.js', 'ui/screens/resumen.js']);
    ok(malos.length === 0, 'archivos nuevos sin innerHTML, style=, .style., onclick=, alert(, confirm( ni prompt(' + (malos.length ? ': ' + malos : ''));

    s1 = await A.arrancar({ conFirmas: true });
    console.log('servidor 1 (desarrollo) puerto ' + s1.port + ' pid ' + s1.pid);
    ok(true, 'servidor aislado arriba en ' + s1.port);
    const { base } = s1;
    const id1 = await crearProyecto(base, 'Planilla de estabilidad', 'PLA-001');
    const id2 = await crearProyecto(base, 'Proyecto vacio', 'VACIO-001');
    // Insertados a proposito en desorden: la tabla debe mostrarlos en el orden oficial.
    const D = (t, code, title, rev, at, by) => ({ p: id1, t, code, title, rev, at, by, json: { type: t, code, title, secciones: [] } });
    A.sembrar(s1.dbPath, { projects: [], docs: [
      D('RA', 'RA-001', 'Análisis de riesgos del sistema', 2, T0 - 5000, 'pedro'),
      D('URS', 'URS-002', 'Requisitos adicionales de reportes', 1, T0 - 4000, 'maria'),
      D('EVRA', 'EVRA-001', 'Evaluación de la planilla de cálculo', 1, T0 - 3000, 'maria'),
      D('HLRA', 'HLRA-001', 'Evaluación de riesgo de alto nivel', 3, T0 - 2000, 'pedro'),
      D('VP', 'VP-001', 'Plan de validación del sistema', 4, T0 - 1000, 'lucia'),
      D('URS', 'URS-001', 'Requisitos de usuario principales', 5, T0 - 500, 'maria'),
      D('FRS', 'FRS-001', 'Requisitos funcionales', 1, T0 - 100, 'maria')
    ] });
    s1.firmas.docs[id1] = [A.sellado('HLRA'), A.enAprobacion('VP'), A.enRevision('RA'), A.enRevision('URS')];

    browser = await A.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const p = await ctx.newPage();
    const errores = [], metodos = [], revs = [];
    p.on('pageerror', e => errores.push(String(e)));
    p.on('request', r => {
      if (r.method() !== 'GET') metodos.push(r.method() + ' ' + new URL(r.url()).pathname);
      // Solo el marco principal: el editor clasico (iframe oculto) consulta /rev por su cuenta y no depende de esta pantalla.
      if (r.frame() === p.mainFrame() && /\/api\/projects\/[^/]+\/rev$/.test(new URL(r.url()).pathname)) revs.push(Date.now());
    });
    const filas = () => p.locator('table.sv-tabla tbody tr');
    const codigos = () => p.locator('table.sv-tabla tbody tr th').allInnerTexts().then(a => a.map(s => s.trim()));
    const ir = async (hash) => { await p.goto(base + '/?sv-test-refresco=1500' + hash, { waitUntil: 'domcontentloaded' }); };

    // ===== orden, columnas, estados =====
    let soltar; const frena = new Promise(r => { soltar = r; });
    await p.route('**/api/projects/' + id1 + '/documents', async (route) => { await frena; await route.continue(); });
    await ir('#proyecto/' + id1 + '/documentos');
    await p.getByText('Cargando documentos…').waitFor({ timeout: 15000 });
    ok(true, '(carga) se muestra "Cargando documentos…"');
    soltar();
    await filas().first().waitFor({ timeout: 15000 });
    await p.unroute('**/api/projects/' + id1 + '/documents');
    ok((await p.locator('h1').innerText()) === 'Documentos' && await p.locator('h1').getAttribute('tabindex') === '-1', '(titulo) h1 "Documentos" con tabindex -1');
    ok((await p.locator('.sv-sub').first().innerText()).trim() === '7 documentos, 1 aprobado', '(contexto) "7 documentos, 1 aprobado": ' + await p.locator('.sv-sub').first().innerText());
    ok(!(await p.locator('iframe').isVisible().catch(() => false)), '(lista) no hay pagina clasica a la vista');
    ok((await p.locator('thead th').allInnerTexts()).map(s => s.trim().toLowerCase()).join('|') === 'código|tipo|título|estado|versión|última modificación|acciones', '(tabla) columnas con encabezados reales');
    const cods = await codigos();
    ok(cods.join(',') === 'HLRA-001,VP-001,URS-001,URS-002,FRS-001,RA-001,EVRA-001', '(orden) orden oficial del Libro de Validación: ' + cods.join(','));
    ok(await filas().count() === 7, '(varios del mismo tipo) URS-001 y URS-002 son dos filas');
    const fila = (c) => p.locator('table.sv-tabla tbody tr', { has: p.locator('th', { hasText: new RegExp('^\\s*' + c + '\\s*$') }) });
    const texto = async (c) => (await fila(c).innerText()).replace(/\s+/g, ' ');
    ok((await texto('HLRA-001')).includes('Aprobado') && (await texto('HLRA-001')).includes('2 de 2 firmas'), '(estado) HLRA-001 Aprobado, 2 de 2 firmas');
    ok((await texto('VP-001')).includes('En aprobación') && (await texto('VP-001')).includes('1 de 3 firmas'), '(estado) VP-001 En aprobación, 1 de 3 firmas');
    ok((await texto('RA-001')).includes('En revisión'), '(estado) RA-001 En revisión');
    ok((await texto('FRS-001')).includes('Borrador'), '(estado) FRS-001 Borrador (Firmas no lo recibió)');
    ok((await texto('URS-001')).includes('Sin dato de Firmas') && (await texto('URS-002')).includes('Sin dato de Firmas'), '(estado) dos URS: Sin dato de Firmas (Firmas identifica por tipo)');
    ok((await texto('URS-001')).includes('Especificación de requisitos de usuario') && (await texto('URS-001')).includes('Requisitos de usuario principales'), '(tipo y título) sigla, nombre legible y título');
    ok(/\b5\b/.test(await texto('URS-001')) && /\b4\b/.test(await texto('VP-001')), '(versión) muestra la rev: URS-001 = 5, VP-001 = 4');
    ok((await texto('VP-001')).includes('lucia') && /\d\d\/\d\d\/\d{4} \d\d:\d\d/.test(await texto('VP-001')), '(última modificación) fecha y quién');
    ok(await p.locator('table.sv-tabla tbody button').count() === 7, '(abrir) un botón "Abrir" por fila');
    // Sin crear: tipos del ciclo sin documento, en el orden oficial
    const faltan = ['DS', 'IRA', 'RRM', 'MTR', 'PIQ', 'IIQ', 'RIQ', 'POQ', 'IOQ', 'NCR', 'ROQ', 'PPQ', 'IPQ', 'RPQ', 'VSR'];
    ok((await p.locator('h2').innerText()).trim() === 'Todavía sin crear (15)', '(sin crear) título "Todavía sin crear (15)"');
    const lista = (await p.locator('.sv-sin-crear .sv-faltantes__sigla').allInnerTexts()).map(s => s.trim());
    ok(lista.join(',') === faltan.join(','), '(sin crear) 15 tipos en orden oficial: ' + lista.join(','));
    const grupos = async () => p.evaluate(() => [...document.querySelectorAll('.sv-sin-crear .sv-faltantes__grupo')].map(g => g.querySelector('h3').textContent.trim() + ': ' + [...g.querySelectorAll('.sv-faltantes__sigla')].map(x => x.textContent.trim()).join(',')));
    ok((await grupos()).join(' | ') === 'Planificación y requisitos: DS | Análisis de riesgos: IRA,RRM,MTR | Calificación de instalación: PIQ,IIQ,RIQ | Calificación operacional: POQ,IOQ,NCR,ROQ | Calificación de desempeño: PPQ,IPQ,RPQ | Cierre: VSR', '(sin crear) cada tipo en su etapa y en el orden del libro; las etapas sin faltantes no aparecen (HLRA, VP, URS, FRS, RA creados): ' + (await grupos()).join(' | '));
    ok((await p.locator('.sv-faltantes__avance').innerText()).trim() === '5 de 20 tipos creados', '(sin crear) resumen "5 de 20 tipos creados"');
    ok(await p.locator('details.sv-faltantes').evaluate(d => d.open), '(sin crear) con pocos documentos creados la sección está abierta');
    ok((await p.locator('.sv-faltantes__ayuda').innerText()).includes('Importar docs al proyecto') && await p.locator('.sv-sin-crear button, .sv-sin-crear a').count() === 0 && await p.locator('.sv-sin-crear summary').count() === 1, '(sin crear) línea de ayuda que nombra las acciones de arriba; sin botones inventados, solo el control de plegar');
    const col = await p.evaluate(() => { const u = document.querySelector('.sv-faltantes__lista'); return { cols: getComputedStyle(u).gridTemplateColumns.split(' ').length, desborda: u.scrollWidth > u.clientWidth }; });
    ok(col.cols === 3 && !col.desborda, '(sin crear) a 1440 px la lista va en 3 columnas parejas: ' + col.cols);
    await p.screenshot({ path: path.join(s1.tmp, 'lista.png') });

    // ===== datos del modulo (estado desconocido) =====
    const raro = await p.evaluate(async () => {
      const m = await import('/ui/documentos-datos.js');
      return [m.estadoDocumento({ firma: { estado: 'raro' } }, true).texto, m.estadoDocumento({ firma: null }, true).texto, m.estadoDocumento({ firma: { estado: 'aprobado' } }, false).texto];
    });
    ok(raro[0] === 'Estado no reconocido' && raro[1] === 'Sin dato de Firmas' && raro[2] === 'Sin dato de Firmas', '(estado) uno desconocido tiene texto por defecto; sin Firmas nunca se afirma aprobado: ' + raro.join(' | '));

    // ===== filtros =====
    await p.getByLabel('Buscar').fill('urs');
    ok(await filas().count() === 2, '(filtro) "urs" deja las dos URS');
    await p.getByLabel('Buscar').fill('requisitos funcionales');
    ok(await filas().count() === 1 && (await codigos())[0] === 'FRS-001', '(filtro) por título/tipo: FRS-001');
    await p.getByLabel('Buscar').fill('');
    await p.getByLabel('Estado').selectOption('aprobado');
    ok(await filas().count() === 1 && (await codigos())[0] === 'HLRA-001', '(filtro) estado Aprobado: solo HLRA-001');
    await p.getByLabel('Estado').selectOption('sin-dato');
    ok(await filas().count() === 2, '(filtro) estado "Sin dato de Firmas": 2');
    await p.getByLabel('Buscar').fill('zzz');
    await p.getByText('Ningún documento coincide con los filtros').waitFor({ timeout: 5000 });
    ok(true, '(filtro) sin coincidencias: mensaje claro');
    await p.getByLabel('Buscar').fill('');
    await p.getByLabel('Estado').selectOption('');
    ok(await filas().count() === 7, '(filtro) al limpiar vuelven las 7 filas');

    // ===== teclado: Tab llega a los botones Abrir y el foco se ve =====
    await fila('HLRA-001').getByRole('button', { name: 'Abrir' }).focus();
    ok(await fila('HLRA-001').getByRole('button', { name: 'Abrir' }).evaluate(e => document.activeElement === e), '(teclado) el botón Abrir recibe el foco');

    ok(metodos.length === 0, '(solo lectura) la lista (antes de abrir la clásica) no hizo pedidos que modifiquen datos' + (metodos.length ? ': ' + metodos : ''));

    // ===== Abrir: lleva al editor clásico con ESE documento (el detalle está en documentos-abrir.e2e.cjs) =====
    await fila('URS-001').getByRole('button', { name: 'Abrir' }).click();
    await p.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 60000 });
    ok(await p.locator('iframe').isVisible(), '(abrir) muestra la clásica embebida');
    const mc = p.frames().find(f => f !== p.mainFrame());
    await mc.waitForFunction(() => { try { return JSON.parse(document.getElementById('vsJsonEditor').value).code === 'URS-001'; } catch (_) { return false; } }, null, { timeout: 30000 });
    ok(true, '(abrir) el editor clásico muestra URS-001');
    ok(await p.locator('h1').count() === 1 && (await p.locator('h1').innerText()) === 'Documentos', '(abrir) sigue un solo h1 "Documentos"');
    const { SECCIONES } = await import('data:text/javascript;base64,' + fs.readFileSync(path.join(A.SRV, 'ui', 'secciones.js')).toString('base64'));
    const esperadas = SECCIONES.documentos.acciones;
    const marcoClasico = p.frames().find(f => f !== p.mainFrame());
    const etiquetas = new Map((await marcoClasico.evaluate(() => window.SVLegacy.listActions())).map(a => [a.key, a.label]));
    await p.waitForSelector('.sv-cabecera .sv-barra-acciones button', { timeout: 10000 });
    const rotulos = await p.locator('.sv-cabecera .sv-barra-acciones button').allTextContents();
    await p.locator('.sv-cabecera details.sv-mas summary').click();
    const rotulosTodos = (await p.locator('.sv-cabecera .sv-barra-acciones button').allTextContents()).map(s => s.trim());
    const faltanAcc = esperadas.filter(k => !rotulosTodos.includes(etiquetas.get(k)));
    ok(esperadas.length >= 20 && faltanAcc.length === 0, '(clásica) la barra conserva las ' + esperadas.length + ' acciones de Documentos' + (faltanAcc.length ? ' - FALTAN ' + faltanAcc : ''));
    ok(rotulos.length > 0, '(clásica) barra de acciones visible');
    // volver a la lista
    await p.getByRole('button', { name: 'Lista', exact: true }).click();
    await filas().first().waitFor({ timeout: 15000 });
    ok(!(await p.locator('iframe').isVisible()) && await filas().count() === 7, '(alternar) "Lista" oculta la clásica y muestra la tabla');
    // acción de la lista: dispara la función clásica
    await p.getByRole('button', { name: 'Abrir editor + preview' }).click();
    await p.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 60000 });
    await marcoClasico.waitForSelector('#modalValidationSuite', { state: 'visible', timeout: 20000 });
    ok(true, '(acción) "Abrir editor + preview" de la lista cambia a la clásica y abre el editor');
    await marcoClasico.evaluate(() => { document.getElementById('modalValidationSuite').style.display = 'none'; });
    await p.getByRole('button', { name: 'Lista', exact: true }).click();
    await filas().first().waitFor({ timeout: 15000 });
    ok(await p.getByRole('button', { name: 'Importar docs al proyecto' }).count() === 1 && await p.getByRole('button', { name: 'Agregar doc al proyecto' }).count() === 1, '(acciones) la lista ofrece Importar docs / Agregar doc con sus nombres');

    // ===== refresco por docs_sig =====
    A.sembrar(s1.dbPath, { projects: [], docs: [{ p: id1, t: 'DS', code: 'DS-001', title: 'Diseño agregado en otra sesión', rev: 1, at: T0, by: 'ana' }] });
    await fila('DS-001').waitFor({ timeout: 15000 });
    ok(await filas().count() === 8, '(refresco) un documento nuevo aparece solo al cambiar docs_sig');
    ok((await p.locator('h2').innerText()).trim() === 'Todavía sin crear (14)', '(refresco) "sin crear" baja a 14');
    // se corta al salir
    await p.evaluate(() => { location.hash = '#proyectos'; });
    await p.waitForSelector('table.sv-tabla tbody tr', { timeout: 10000 });
    await A.esperar(600);
    const antes = revs.length;
    await A.esperar(4500);
    ok(revs.length === antes, '(refresco) al salir de la pantalla no se sigue consultando /rev (' + (revs.length - antes) + ' pedidos)');

    // ===== error de red y reintento =====
    await p.route('**/api/projects/' + id1 + '/documents', (route) => route.fulfill({ status: 500, contentType: 'application/json', body: '{"ok":false,"error":"falla simulada"}' }));
    await p.evaluate((i) => { location.hash = '#proyecto/' + i + '/documentos'; }, id1);
    await p.getByText('No se pudo cargar la lista.').waitFor({ timeout: 15000 });
    ok(await p.getByRole('button', { name: 'Reintentar' }).count() === 1, '(error) mensaje claro y botón "Reintentar"');
    await p.unroute('**/api/projects/' + id1 + '/documents');
    await p.getByRole('button', { name: 'Reintentar' }).click();
    await filas().first().waitFor({ timeout: 15000 });
    ok(await filas().count() === 8, '(error) "Reintentar" recupera la lista');

    // ===== Firmas caído =====
    s1.firmas.modo = 'caido';
    await A.esperar(1500);
    await p.reload({ waitUntil: 'domcontentloaded' });
    await filas().first().waitFor({ timeout: 15000 });
    const estados = await p.locator('table.sv-tabla tbody tr td:nth-child(4)').allInnerTexts();
    ok(estados.length === 8 && estados.every(t => t.trim() === 'Sin dato de Firmas'), '(firmas caído) todas las filas dicen "Sin dato de Firmas"');
    ok((await p.locator('.sv-aviso--atencion').innerText()).includes('Sin conexión con la Suite de Firmas'), '(firmas caído) aviso explícito');
    ok((await p.locator('.sv-sub').first().innerText()).includes('aprobados: sin dato de Firmas'), '(firmas caído) el contexto no afirma aprobados');
    s1.firmas.modo = 'ok';

    // ===== proyecto sin documentos =====
    await p.evaluate((i) => { location.hash = '#proyecto/' + i + '/documentos'; }, id2);
    await p.getByText('Este proyecto todavía no tiene documentos').waitFor({ timeout: 15000 });
    ok(await p.locator('table.sv-tabla').count() === 0, '(vacío) estado vacío sin tabla');
    ok((await p.locator('h2').innerText()).trim() === 'Todavía sin crear (20)', '(vacío) se ve todo el ciclo como "sin crear" (20)');
    ok((await p.locator('.sv-faltantes__avance').innerText()).trim() === '0 de 20 tipos creados' && await p.locator('.sv-faltantes__grupo').count() === 6, '(vacío) "0 de 20 tipos creados" y las 6 etapas');
    ok(await p.locator('.sv-vacio').count() === 1 && !(await p.locator('.sv-filtros').isVisible()), '(vacío) un solo estado vacío y sin filtros inútiles');
    await p.screenshot({ path: path.join(s1.tmp, 'vacio.png') });

    ok(errores.length === 0, '(admin) sin errores de JavaScript' + (errores.length ? ': ' + errores.join(' | ') : ''));
    await ctx.close();

    // ===== 1280 de ancho =====
    const c2 = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const q = await c2.newPage();
    await q.goto(base + '/#proyecto/' + id1 + '/documentos', { waitUntil: 'domcontentloaded' });
    await q.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
    const desborda = await q.evaluate(() => { const m = document.getElementById('sv-contenido'); return m.scrollWidth > m.clientWidth + 1; });
    ok(!desborda, '(1280) la pantalla no desborda en horizontal');
    const sc = await q.evaluate(() => { const e = document.querySelector('.sv-sin-crear'); const u = document.querySelector('.sv-faltantes__lista'); return { ancho: e.scrollWidth === e.clientWidth, cols: getComputedStyle(u).gridTemplateColumns.split(' ').length }; });
    ok(sc.ancho && sc.cols === 2, '(1280) "sin crear" no desborda (scrollWidth === clientWidth) y va en 2 columnas: ' + sc.cols);
    await q.evaluate((i) => { location.hash = '#proyecto/' + i + '/documentos'; }, id2);
    await q.getByRole('heading', { name: 'Todavía sin crear (20)' }).waitFor({ timeout: 15000 });
    const sv = await q.evaluate(() => { const e = document.querySelector('.sv-sin-crear'); const m = document.getElementById('sv-contenido'); return e.scrollWidth === e.clientWidth && m.scrollWidth <= m.clientWidth + 1; });
    ok(sv, '(1280) proyecto vacío con 20 faltantes: nada desborda');
    await q.evaluate(() => { const d = document.querySelector('details.sv-faltantes'); d.open = false; });
    ok(await q.locator('.sv-faltantes__grupo').first().isVisible() === false, '(plegar) al plegar se oculta el detalle y queda el encabezado con el resumen');
    await c2.close();

    // ===== roles: analista y auditor no llegan =====
    s2 = await A.arrancar({ auth: true });
    console.log('servidor 2 (autenticacion real) puerto ' + s2.port + ' pid ' + s2.pid);
    A.sembrar(s2.dbPath, { pass: A.PASS, projects: [[P1, 'Planilla de estabilidad'], [P2, 'Otro']], docs: [{ p: P1, t: 'URS', code: 'URS-001', title: 'Requisitos', rev: 1, at: T0 }],
      users: [{ u: 'adm', d: 'Lucia', role: 'admin' }, { u: 'ana', d: 'Ana', role: 'analyst' }, { u: 'aud', d: 'Marta', role: 'auditor' }] });
    const entrar = async (u, hash, esperaHash) => {
      const cookie = await A.login(s2.base, u);
      const c = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      await c.addCookies([{ name: 'smart_token', value: cookie, url: s2.base }]);
      const pg = await c.newPage();
      await pg.goto(s2.base + '/' + hash, { waitUntil: 'domcontentloaded' });
      await pg.waitForFunction((r) => new RegExp(r).test(location.hash), esperaHash, { timeout: 15000 });
      return { c, pg };
    };
    for (const [u, destino] of [['ana', '/ejecucion$'], ['aud', '/reporte$']]) {
      const { c, pg } = await entrar(u, '#proyecto/' + P1 + '/documentos', destino);
      ok(await pg.locator('table.sv-tabla tbody tr th').count() === 0 && (await pg.locator('#sv-nav').innerText()).indexOf('Documentos') < 0, '(' + u + ') #.../documentos lo devuelve a su sección, sin lista ni enlace en el menú');
      const rc = await pg.evaluate(async (i) => (await fetch('/api/projects/' + i + '/documents')).status, P1);
      // Hallazgo para el servidor (no se toca server.py aca): GET /documents solo exige acceso al proyecto, no el rol; se informa sin afirmarlo como correcto.
      console.log('INFO  (' + u + ') GET /documents responde ' + rc + ' (la pantalla no se le ofrece; el servidor no filtra por rol en este endpoint)');
      await c.close();
    }
    const adm = await entrar('adm', '#proyecto/' + P1 + '/documentos', '/documentos$');
    await adm.pg.waitForSelector('table.sv-tabla tbody tr', { timeout: 15000 });
    ok(await adm.pg.locator('table.sv-tabla tbody tr').count() === 1, '(admin con autenticación real) ve la lista');
    await adm.c.close();
  } catch (e) {
    console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    for (const s of [s1, s2]) if (s) ok(await s.detener(), 'servidor detenido (puerto ' + s.port + ' sin escucha)');
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
process.on('unhandledRejection', (e) => { console.log('FALLA rechazo no manejado: ' + (e && e.stack || e)); process.exit(1); });
