// Prueba e2e del personal del proyecto (registro derivado): entrada al final de la lista de Documentos, vista de las dos tablas,
// edicion de involucrados y que el PEOPLE escrito a mano ya no cuente como pendiente. Base aislada, datos inventados, Firmas simulado.
// Con SV_CAPTURA_PERSONAL=<carpeta> deja las capturas de pantalla.
const fs = require('fs'), path = require('path');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const T0 = Math.floor(Date.now() / 1000) - 86400;
const CAP = process.env.SV_CAPTURA_PERSONAL || '';
const firmante = (t, nombre, user, rol, fase, n) => ({ doc_type: t, round_status: 'sealed', phase: fase, signed_at: T0 + n, role_label: rol, display_name: nombre, signature_name: nombre, username: user, sign_order: n, audit_hash: 'b'.repeat(64), json_hash: 'a'.repeat(64) });

async function crearProyecto(base, nombre, sistema) {
  const r = await fetch(base + '/api/projects', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: nombre, system_name: sistema, cliente: 'Cliente de prueba', gamp_category: '4' }) });
  const j = await r.json();
  if (!j.ok) throw new Error('no se pudo crear ' + nombre);
  const snap = { version: '3.0', systemInfo: { systemName: sistema }, executor: 'Laura Ejecutora', protocols: [], groups: [], tests: [{ id: 't1', name: 'uno', executor: 'Marcos Prueba', evidences: [] }], projectData: {}, packageDocs: [] };
  const s = await fetch(base + '/api/projects/' + j.id + '/snapshot', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ snapshot: snap, projectName: nombre, baseRev: 0 }) });
  if (!s.ok) throw new Error('snapshot ' + s.status);
  return j.id;
}

(async () => {
  let s1 = null, browser = null;
  try {
    const malos = A.archivosLimpios(['ui/screens/personal.js', 'ui/screens/documentos.js', 'ui/documentos-datos.js']);
    ok(malos.length === 0, 'archivos nuevos sin innerHTML, style=, .style., onclick=, alert(, confirm( ni prompt(' + (malos.length ? ': ' + malos : ''));
    s1 = await A.arrancar({ conFirmas: true });
    const { base } = s1;
    const id = await crearProyecto(base, 'Planilla de estabilidad', 'PLA-001');
    const D = (t, code, title, json) => ({ p: id, t, code, title, rev: 1, at: T0, by: 'maria', json: json || { type: t, code, title, secciones: [] } });
    A.sembrar(s1.dbPath, { projects: [], docs: [
      D('HLRA', 'HLRA-001', 'Evaluacion de riesgo de alto nivel'),
      D('URS', 'URS-001', 'Requisitos de usuario'),
      D('PEOPLE', 'PEOPLE-001', 'Personal', { schemaVersion: '1.0', type: 'PEOPLE', packageCode: 'PLA-001', personas: [
        { id: 'p1', nombre: 'Raul Viejo', iniciales: 'RV', rol: 'Revisor', email: 'raul@ejemplo.invalid', esMaestro: true },
        { id: 'p2', nombre: 'Ana Firmante', iniciales: 'AF', rol: 'QA', email: 'ana@ejemplo.invalid' }] })
    ] });
    s1.firmas.docs[id] = [A.sellado('HLRA'), A.sellado('URS')];
    s1.firmas.firmantes[id] = [firmante('HLRA', 'Ana Firmante', 'ana.f', 'Aprobador', 'approval', 1), firmante('URS', 'Ana Firmante', 'ana.f', 'Aprobador', 'approval', 2), firmante('URS', 'Beto Sintetico', 'beto.s', 'QA', 'approval', 3)];

    browser = await A.chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const p = await ctx.newPage();
    const errores = [], dialogos = [], posts = [];
    p.on('pageerror', e => errores.push(String(e)));
    p.on('dialog', d => { dialogos.push(d.message()); d.dismiss().catch(() => {}); });
    p.on('request', r => { if (r.method() === 'POST' && /\/involucrados$/.test(r.url())) posts.push(r.postData()); });
    const foto = async (nombre) => { if (CAP) { fs.mkdirSync(CAP, { recursive: true }); await p.screenshot({ path: path.join(CAP, nombre) }); } };
    const filas = () => p.locator('table.sv-tabla tbody tr');

    // ===== lista de documentos: el PEOPLE viejo no es un documento ni un pendiente; la entrada va al final =====
    await p.goto(base + '/?sv-test-refresco=1500#proyecto/' + id + '/documentos', { waitUntil: 'domcontentloaded' });
    await filas().first().waitFor({ timeout: 15000 });
    const codigos = (await p.locator('table.sv-tabla tbody tr th').allInnerTexts()).map(s => s.trim());
    ok(codigos.join(',') === 'HLRA-001,URS-001', '(lista) el PEOPLE escrito a mano no figura como documento: ' + codigos.join(','));
    ok((await p.locator('.sv-sub').first().innerText()).trim() === '2 documentos, 2 aprobados', '(pendiente) "2 documentos, 2 aprobados": el personal no cuenta como pendiente: ' + await p.locator('.sv-sub').first().innerText());
    const entrada = p.locator('.sv-entrada-personal');
    ok(await entrada.count() === 1 && (await entrada.innerText()).includes('Personal — generado automáticamente'), '(entrada) hay una entrada "Personal — generado automáticamente"');
    const orden = await p.evaluate(() => { const t = document.querySelector('.sv-tabla-caja'), e = document.querySelector('.sv-entrada-personal'), s = document.querySelector('.sv-sin-crear');
      return !!(t.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_FOLLOWING) && !!(e.compareDocumentPosition(s) & Node.DOCUMENT_POSITION_FOLLOWING); });
    ok(orden, '(entrada) va al final de la lista, despues de los documentos');
    ok(await entrada.getByRole('button', { name: 'Ver el personal' }).count() === 1 && await entrada.locator('button').count() === 1, '(entrada) solo se puede abrir: sin quitar, sin enviar a Firmas');
    await foto('01-lista-documentos.png');

    // ===== avance en Proyectos =====
    await p.goto(base + '/#proyectos', { waitUntil: 'domcontentloaded' });
    await p.locator('[data-avance]').first().waitFor({ timeout: 15000 });
    await p.waitForFunction(() => /documentos aprobados/.test(document.querySelector('[data-avance]').innerText), null, { timeout: 15000 });
    ok((await p.locator('[data-avance]').first().innerText()).trim().startsWith('2 de 2 documentos aprobados'), '(pendiente) en Proyectos el avance dice "2 de 2 documentos aprobados": ' + (await p.locator('[data-avance]').first().innerText()).trim());

    // ===== vista del personal =====
    await p.goto(base + '/?sv-test-refresco=1500#proyecto/' + id + '/documentos', { waitUntil: 'domcontentloaded' });
    await p.locator('.sv-entrada-personal').waitFor({ timeout: 15000 });
    await p.getByRole('button', { name: 'Ver el personal' }).click();
    await p.locator('#sv-personal-titulo').waitFor({ timeout: 15000 });
    await p.locator('tr[data-firmante]').first().waitFor({ timeout: 15000 });
    ok((await p.locator('#sv-personal-titulo').innerText()).trim() === 'Personal — generado automáticamente', '(vista) titulo con la marca de generado automaticamente');
    const firm = (await p.locator('tr[data-firmante]').allInnerTexts()).map(s => s.replace(/\s+/g, ' ').trim());
    ok(firm.length === 2 && firm[0].startsWith('Ana Firmante') && firm[0].includes('AF') && firm[0].includes('Aprobador') && firm[0].includes('HLRA (aprobación)') && firm[0].includes('URS (aprobación)'), '(firmantes) una fila por persona con rol y documentos: ' + firm[0]);
    ok(firm[1].startsWith('Beto Sintetico') && firm[1].includes('QA'), '(firmantes) segunda persona: ' + firm[1]);
    ok(await p.locator('tr[data-involucrado]').count() === 0 && (await p.getByText('Todavía no hay involucrados confirmados.').count()) === 1, '(involucrados) sin confirmar: mensaje claro, tabla vacia');
    const prop = (await p.locator('tr[data-propuesto]').allInnerTexts()).map(s => s.replace(/\s+/g, ' ').trim());
    ok(prop.some(t => t.startsWith('Laura Ejecutora')) && prop.some(t => t.startsWith('Marcos Prueba')) && prop.some(t => t.startsWith('Raul Viejo')) && !prop.some(t => t.startsWith('Ana Firmante')), '(propuestos) ejecutores y personas del registro anterior; quien ya firma no se propone: ' + prop.join(' | '));
    ok(!/@|ejemplo\.invalid/.test(await p.locator('#sv-personal-titulo').evaluate(e => e.closest('.sv-zona-personal').innerText)), '(privacidad) no se muestra ningun correo');
    await foto('02-personal-vista.png');

    // ===== edicion de involucrados =====
    await p.locator('#sv-personal-editar').click();
    await p.locator('#sv-personal-editor').waitFor();
    await p.getByRole('button', { name: 'Confirmar a Marcos Prueba' }).click();
    await p.getByRole('button', { name: 'Agregar persona' }).click();
    const filasEd = p.locator('#sv-personal-editor .sv-personal-fila');
    ok(await filasEd.count() === 2, '(editor) confirmar un propuesto y agregar una persona: 2 filas');
    // validacion en pantalla: la persona nueva sin nombre
    await p.locator('#sv-personal-guardar').click();
    ok((await p.locator('#sv-personal-error').innerText()).includes('no tiene nombre') && posts.length === 0, '(editor) un nombre vacio se avisa y no se envia nada');
    await filasEd.nth(1).locator('input').nth(0).fill('Eva <img src=x onerror=alert(1)> Ejemplo');
    await filasEd.nth(1).locator('input').nth(1).fill('Revisora de datos');
    await filasEd.nth(0).locator('input').nth(1).fill('Ejecutor de pruebas');
    await foto('03-personal-edicion.png');
    await p.locator('#sv-personal-guardar').click();
    await p.locator('tr[data-involucrado]').first().waitFor({ timeout: 15000 });
    const inv = (await p.locator('tr[data-involucrado]').allInnerTexts()).map(s => s.replace(/\s+/g, ' ').trim());
    ok(inv.length === 2 && inv[0].startsWith('Marcos Prueba') && inv[0].includes('Ejecutor de pruebas'), '(guardado) los involucrados quedan en su tabla: ' + inv.join(' | '));
    ok(inv[1].includes('<img src=x onerror=alert(1)>') && await p.locator('.sv-zona-personal img').count() === 0 && dialogos.length === 0, '(seguridad) el nombre con marcado se muestra como texto: no se crea ningun elemento ni salta ningun dialogo');
    ok(posts.length === 1 && JSON.parse(posts[0]).involucrados.length === 2, '(guardado) un solo pedido al servidor con la lista');
    const j = await (await fetch(base + '/api/projects/' + id + '/personal')).json();
    ok(j.involucrados.length === 2 && j.firmantes.length === 2 && !j.propuestos.some(x => x.nombre === 'Marcos Prueba'), '(servidor) lo confirmado ya no figura como propuesto');
    await foto('04-personal-con-involucrados.png');

    // ===== Firmas caido =====
    s1.firmas.modo = 'caido';
    await A.esperar(1500);
    await p.getByRole('button', { name: 'Volver a la lista' }).click();
    await p.locator('.sv-entrada-personal').waitFor();
    await p.getByRole('button', { name: 'Ver el personal' }).click();
    await p.locator('#sv-personal-sin-firmas').waitFor({ timeout: 15000 });
    ok((await p.locator('#sv-personal-sin-firmas').innerText()).includes('Sin conexión con la Suite de Firmas') && await p.locator('tr[data-firmante]').count() >= 0, '(firmas caido) aviso explicito, no se afirma "sin firmas"');
    ok(!(await p.getByText('Todavía no hay firmas selladas en Firmas.').count()), '(firmas caido) no dice que no hay firmas');
    s1.firmas.modo = 'ok';

    // ===== volver =====
    await p.getByRole('button', { name: 'Volver a la lista' }).click();
    await p.locator('table.sv-tabla tbody tr').first().waitFor();
    ok(await p.locator('.sv-zona-personal').isHidden() && (await filas().count()) === 2, '(volver) vuelve a la lista de documentos');
    ok(errores.length === 0, 'sin errores de pagina' + (errores.length ? ': ' + errores[0] : ''));
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++; }
  finally {
    if (browser) await browser.close().catch(() => {});
    if (s1) ok(await s1.detener(), 'servidor detenido (puerto ' + s1.port + ' sin escucha)');
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
process.on('unhandledRejection', (e) => { console.log('FALLA rechazo no manejado: ' + (e && e.stack || e)); process.exit(1); });
