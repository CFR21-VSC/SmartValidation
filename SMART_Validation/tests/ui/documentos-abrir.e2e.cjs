// Prueba e2e de "Abrir" en Documentos: abre ESE documento en el editor clasico embebido (#proyecto/<id>/documentos?doc=<codigo>).
// Servidor aislado en 13150-13199 (base y datos temporales), datos inventados; el servidor se detiene siempre al terminar.
process.env.SV_PUERTO_BASE = process.env.SV_PUERTO_BASE || '13150';
const fs = require('fs'), path = require('path');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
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
  let s1 = null, browser = null;
  try {
    const malos = A.archivosLimpios(['ui/screens/documentos.js', 'ui/router.js']);
    ok(malos.length === 0, 'archivos sin innerHTML, style=, .style., onclick=, alert(, confirm( ni prompt(' + (malos.length ? ': ' + malos : ''));
    const lim = fs.readFileSync(path.join(A.SRV, 'ui', 'legacy-frame.js'), 'utf8');
    ok(!/innerHTML|style\s*=|\.style\b|\balert\s*\(|\bconfirm\s*\(/.test(lim), 'legacy-frame.js sigue sin innerHTML, estilos en línea ni diálogos del navegador');

    s1 = await A.arrancar({ conFirmas: false });
    console.log('servidor (desarrollo) puerto ' + s1.port + ' pid ' + s1.pid);
    ok(s1.port >= 13150 && s1.port <= 13199, 'servidor aislado en el rango 13150-13199: ' + s1.port);
    const { base } = s1;
    const id1 = await crearProyecto(base, 'Planilla de prueba', 'PLA-001');
    const D = (t, code, title, at) => ({ p: id1, t, code, title, rev: 1, at, json: { type: t, code, title, secciones: [] } });
    A.sembrar(s1.dbPath, { projects: [], docs: [
      D('VP', 'VP-001', 'Plan de validación de prueba', T0 - 3000),
      D('URS', 'URS-001', 'Requisitos de usuario principales', T0 - 2000),
      D('URS', 'URS-002', 'Requisitos adicionales de reportes', T0 - 1000)
    ] });

    browser = await A.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const p = await ctx.newPage();
    const errores = [];
    p.on('pageerror', e => errores.push(String(e)));
    const filas = () => p.locator('table.sv-tabla tbody tr');
    const fila = (c) => p.locator('table.sv-tabla tbody tr', { has: p.locator('th', { hasText: new RegExp('^\\s*' + c + '\\s*$') }) });
    const marco = () => p.frames().find(f => f !== p.mainFrame());
    const hash = () => p.evaluate(() => decodeURIComponent(location.hash));
    const editorCodigo = () => marco().evaluate(() => { try { return JSON.parse(document.getElementById('vsJsonEditor').value).code; } catch (_) { return null; } });
    const esperarEditor = async (codigo) => {
      await marco().waitForSelector('#modalValidationSuite', { state: 'visible', timeout: 30000 });
      await marco().waitForFunction((c) => { try { return JSON.parse(document.getElementById('vsJsonEditor').value).code === c; } catch (_) { return false; } }, codigo, { timeout: 30000 });
    };
    const aVista = async () => { await p.getByRole('button', { name: 'Lista', exact: true }).click(); await filas().first().waitFor({ timeout: 15000 }); };

    await p.goto(base + '/#proyecto/' + id1 + '/documentos', { waitUntil: 'domcontentloaded' });
    await filas().first().waitFor({ timeout: 15000 });
    ok(await filas().count() === 3, '(lista) 3 documentos, dos del mismo tipo (URS)');

    // ===== Abrir un documento concreto =====
    await fila('URS-002').getByRole('button', { name: 'Abrir' }).click();
    await p.getByText('Abriendo «URS-002» en el editor…').waitFor({ timeout: 5000 }).catch(() => {});
    await esperarEditor('URS-002');
    ok(await editorCodigo() === 'URS-002', '(abrir) con dos URS, "Abrir" en URS-002 muestra URS-002 en el editor');
    ok(await p.locator('.sv-avisos .sv-cargando').count() === 0, '(abrir) el indicador de carga desaparece al terminar');
    ok(/#proyecto\/[^/]+\/documentos\?doc=URS-002$/.test(await hash()), '(enlace) la dirección queda en ?doc=URS-002: ' + await hash());
    ok(await p.locator('h1').count() === 1 && (await p.locator('h1').innerText()) === 'Documentos', '(abrir) sigue un solo h1 "Documentos"');

    // ===== volver a la lista no pierde nada, y abrir el otro del mismo tipo =====
    await aVista();
    ok(!/\?doc=/.test(await hash()), '(enlace) en la lista la dirección vuelve a #.../documentos');
    ok(await editorCodigo() === 'URS-002', '(lista) el editor conserva el documento abierto mientras se ve la lista');
    await fila('URS-001').getByRole('button', { name: 'Abrir' }).click();
    await esperarEditor('URS-001');
    ok(await editorCodigo() === 'URS-001', '(abrir) luego "Abrir" en URS-001 muestra URS-001 (no el primero del tipo ni el anterior)');
    await aVista();
    await fila('VP-001').getByRole('button', { name: 'Abrir' }).click();
    await esperarEditor('VP-001');
    ok(await editorCodigo() === 'VP-001', '(abrir) VP-001 abre VP-001');

    // ===== cambios sin guardar de otro documento: no se pierden =====
    await marco().evaluate(() => {
      document.getElementById('vsEditModeJson').click();
      const ed = document.getElementById('vsJsonEditor');
      ed.value = ed.value.replace('Plan de validación de prueba', 'TEXTO EDITADO SIN GUARDAR');
      ed.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await aVista();
    await fila('URS-002').getByRole('button', { name: 'Abrir' }).click();
    const aviso = p.locator('.sv-avisos [role="alert"]').filter({ hasText: 'cambios sin guardar' });
    await aviso.waitFor({ timeout: 30000 });
    const txt = (await aviso.innerText()).replace(/\s+/g, ' ');
    ok(txt.includes('URS-002') && /Guardalos o descartalos/.test(txt), '(sin guardar) el aviso dice el motivo y qué hacer: ' + txt);
    ok(await editorCodigo() === 'VP-001' && (await marco().evaluate(() => document.getElementById('vsJsonEditor').value)).includes('TEXTO EDITADO SIN GUARDAR'), '(sin guardar) el editor sigue en VP-001 con lo escrito intacto');
    ok(!/\?doc=/.test(await hash()), '(sin guardar) el enlace no queda apuntando a un documento que no se abrió');
    await aviso.getByRole('button', { name: 'Volver a la lista' }).click();
    await filas().first().waitFor({ timeout: 15000 });
    ok(await p.locator('.sv-avisos [role="alert"]').count() === 0, '(sin guardar) "Volver a la lista" limpia el aviso');
    // abrir el MISMO documento que se está editando no lo recarga ni pisa lo escrito
    await fila('VP-001').getByRole('button', { name: 'Abrir' }).click();
    await p.waitForSelector('#sv-clasica[data-estado="listo"]', { timeout: 30000 });
    await A.esperar(800);
    ok((await marco().evaluate(() => document.getElementById('vsJsonEditor').value)).includes('TEXTO EDITADO SIN GUARDAR'), '(sin guardar) abrir el mismo documento no pisa los cambios');
    await aVista();

    // ===== documento inexistente =====
    await p.evaluate((i) => { location.hash = '#proyecto/' + i + '/documentos?doc=NOEXISTE-999'; }, id1);
    const noHay = p.locator('.sv-avisos [role="alert"]').filter({ hasText: 'NOEXISTE-999' });
    await noHay.waitFor({ timeout: 30000 });
    const t2 = (await noHay.innerText()).replace(/\s+/g, ' ');
    ok(/No se encontró/.test(t2) && /elegí otro documento/.test(t2), '(inexistente) aviso claro con qué hacer: ' + t2);
    await noHay.getByRole('button', { name: 'Volver a la lista' }).click();
    await filas().first().waitFor({ timeout: 15000 });
    ok(await filas().count() === 3, '(inexistente) "Volver a la lista" muestra la lista completa');

    // ===== recargar con el enlace vuelve al mismo documento =====
    const p2 = await ctx.newPage();
    p2.on('pageerror', e => errores.push(String(e)));
    await p2.goto(base + '/#proyecto/' + id1 + '/documentos?doc=URS-002', { waitUntil: 'domcontentloaded' });
    const m2 = () => p2.frames().find(f => f !== p2.mainFrame());
    const abre = async (pg, mf, codigo) => {
      await pg.waitForFunction(() => document.querySelector('iframe'), null, { timeout: 60000 });
      await mf().waitForSelector('#modalValidationSuite', { state: 'visible', timeout: 60000 });
      await mf().waitForFunction((c) => { try { return JSON.parse(document.getElementById('vsJsonEditor').value).code === c; } catch (_) { return false; } }, codigo, { timeout: 30000 });
    };
    await abre(p2, m2, 'URS-002');
    ok(true, '(enlace) abrir la dirección con ?doc=URS-002 muestra ese documento en el editor');
    await p2.reload({ waitUntil: 'domcontentloaded' });
    await abre(p2, m2, 'URS-002');
    ok(/\?doc=URS-002$/.test(decodeURIComponent(await p2.evaluate(() => location.hash))), '(enlace) recargar la página vuelve al mismo documento (URS-002) y conserva el enlace');
    await p2.getByRole('button', { name: 'Lista', exact: true }).click();
    await p2.locator('table.sv-tabla tbody tr').first().waitFor({ timeout: 15000 });
    ok(await p2.locator('table.sv-tabla tbody tr').count() === 3, '(enlace) desde el enlace recargado, "Lista" vuelve a mostrar la tabla');
    // el enlace puede traer solo el tipo (así llega «Redactar documentos»): con un único documento de ese tipo se abre ese
    await p2.evaluate((i) => { location.hash = '#proyecto/' + i + '/documentos?doc=VP'; }, id1);
    await abre(p2, m2, 'VP-001');
    ok(/\?doc=VP-001$/.test(decodeURIComponent(await p2.evaluate(() => location.hash))), '(tipo) ?doc=VP abre el único VP (VP-001) y la dirección pasa a su código');
    await p2.close();

    ok(errores.length === 0, 'sin errores de JavaScript' + (errores.length ? ': ' + errores.join(' | ') : ''));
    await ctx.close();
  } catch (e) {
    console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    if (s1) ok(await s1.detener(), 'servidor detenido (puerto ' + s1.port + ' sin escucha)');
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
process.on('unhandledRejection', (e) => { console.log('FALLA rechazo no manejado: ' + (e && e.stack || e)); process.exit(1); });
