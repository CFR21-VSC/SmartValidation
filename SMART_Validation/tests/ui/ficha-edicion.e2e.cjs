// Prueba e2e del modo edicion de la ficha del sistema: login real, base aislada, Firmas simulado, datos inventados.
// Cubre motivo, guardado concurrente (dos paginas), conflicto de propuesta, confirmacion del estado, listas y reglas del cliente.
const fs = require('fs'), path = require('path');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const P1 = '11111111-1111-4111-8111-111111111111';
const P2 = '22222222-2222-4222-8222-222222222222';
const P3 = '33333333-3333-4333-8333-333333333333';
const P4 = '44444444-4444-4444-8444-444444444444';
const T0 = Math.floor(Date.now() / 1000) - 86400;
const CANARIO = 'CANARIO-ZXQ-7731';
const MOTIVO = 'Dato confirmado con el cliente.';
const CAPTURA = path.resolve(A.SRV, '..', '.superpowers', 'sdd', 'PLAN_ficha_etapa1', 'ficha-edicion.png');
const HLRA = { document: { code: 'HLRA-001' }, secciones: [{ tipo: 'box-resultado-rai', nivel: 'ALTO' }] };
const URS = { document: { code: 'URS-001' }, secciones: [{ titulo: '5.2 USUARIOS DEL SISTEMA', tipo: 'tabla', columnas: ['Rol', 'Descripción'],
  filas: [['Analista de laboratorio', 'Carga datos'], ['Supervisor', 'Revisa']] }] };

async function api(base, cookie, pid, cuerpo) {
  const r = await fetch(base + '/api/projects/' + pid + '/ficha', { method: cuerpo ? 'POST' : 'GET', headers: { 'Content-Type': 'application/json', Cookie: 'smart_token=' + cookie }, body: cuerpo ? JSON.stringify(cuerpo) : undefined });
  const j = await r.json().catch(() => ({}));
  if (cuerpo && (!r.ok || !j.ok)) throw new Error('no se pudo guardar: ' + r.status + ' ' + JSON.stringify(j));
  return j;
}

(async () => {
  let s = null, browser = null;
  try {
    const malos = A.archivosLimpios(['ui/ficha-logica.js', 'ui/screens/ficha.js']);
    ok(malos.length === 0, 'archivos sin innerHTML, style=, .style., onclick=, alert(, confirm(, prompt( ni colores literales' + (malos.length ? ': ' + malos : ''));
    const fuente = fs.readFileSync(path.join(A.SRV, 'ui', 'screens', 'ficha.js'), 'utf8');
    ok(!/localStorage|sessionStorage|console\./.test(fuente), 'ficha.js no usa localStorage, sessionStorage ni consola');

    s = await A.arrancar({ auth: true, conFirmas: true });
    const D = (p, t, code, json) => ({ p, t, code, title: code, rev: 1, at: T0 - 100, by: 'maria', json });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: [[P1, 'Planilla de estabilidad', 'LAB-014'], [P3, 'Sistema de pesadas', 'LAB-020'], [P4, 'Gestor de muestras', 'LAB-030']],
      users: [{ u: 'adm', d: 'Lucía Ríos', role: 'admin' }, { u: 'ana', d: 'Ana Paz', role: 'analyst' }],
      docs: [D(P1, 'HLRA', 'HLRA-001', HLRA), D(P1, 'URS', 'URS-001', URS), D(P1, 'VSR', 'VSR-001', { secciones: [] }), D(P3, 'VSR', 'VSR-001', { secciones: [] })] });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: [[P2, 'Proyecto ajeno', 'OTRO-001']], users: [{ u: 'admb', d: 'Beto Gil', role: 'admin' }] });
    s.firmas.docs[P1] = [A.sellado('HLRA'), A.sellado('URS'), A.enAprobacion('VSR')];
    s.firmas.docs[P3] = [A.sellado('VSR')];

    browser = await A.chromium.launch();
    const cookies = {};
    for (const u of ['adm', 'ana', 'admb']) cookies[u] = await A.login(s.base, u);
    const urlsPedidas = [];
    const abrir = async (usuario, ancho) => {
      const c = await browser.newContext({ viewport: { width: ancho || 1280, height: 900 } });
      await c.addCookies([{ name: 'smart_token', value: cookies[usuario], url: s.base }]);
      const pg = await c.newPage();
      pg.errores = []; pg.consola = []; pg.posts = [];
      pg.on('pageerror', (e) => pg.errores.push(String(e)));
      pg.on('console', (m) => { if (m.type() === 'error') pg.consola.push(m.text()); });
      pg.on('request', (r) => { urlsPedidas.push(r.url()); if (r.method() === 'POST' && /\/ficha$/.test(r.url())) pg.posts.push(r.postData()); });
      return pg;
    };
    const abrirFicha = async (pg, id) => {
      await pg.goto(s.base + '/#proyecto/' + (id || P1) + '/ficha', { waitUntil: 'domcontentloaded' });
      await pg.locator('.sv-ficha-hoja').waitFor({ timeout: 20000 });
    };
    const recargar = async (pg) => { await pg.reload({ waitUntil: 'domcontentloaded' }); await pg.locator('.sv-ficha-hoja').waitFor({ timeout: 20000 }); };
    const fila = (pg, clave) => pg.locator('.sv-ficha-fila[data-clave="' + clave + '"]');
    const control = (pg, clave) => fila(pg, clave).locator('.sv-ficha-fila__dato').locator('input, textarea, select').first();
    const lista = (pg, nombre) => pg.locator('.sv-ficha-lista[data-lista="' + nombre + '"]');
    const celda = (pg, etiqueta) => pg.locator('[aria-label="' + etiqueta + '"]');
    const editar = async (pg) => { await pg.locator('.sv-ficha-acciones button', { hasText: 'Editar' }).click(); await pg.locator('.sv-ficha-edicion').waitFor(); };
    const guardarBtn = (pg) => pg.locator('.sv-ficha-edicion button', { hasText: 'Guardar cambios' });
    const dialogo = (pg) => pg.locator('dialog.sv-dialogo[open]');
    const versionTxt = async (pg) => (await pg.locator('.sv-ficha-codigo').innerText()).toLowerCase();
    const guardarConMotivo = async (pg, motivo) => {
      await guardarBtn(pg).click();
      await dialogo(pg).waitFor();
      await dialogo(pg).locator('textarea').fill(motivo);
      await dialogo(pg).locator('button[type="submit"]').click();
      await dialogo(pg).waitFor({ state: 'detached', timeout: 15000 });
    };

    // ===== analista y administrador de otro proyecto: sin edicion =====
    const an = await abrir('ana');
    await abrirFicha(an);
    ok(await an.locator('button', { hasText: 'Editar' }).count() === 0 && await an.locator('button', { hasText: 'Confirmar estado' }).count() === 0, '(analista) no ve Editar ni Confirmar estado');
    await an.context().close();

    // ===== alta con la ficha armada (rev 0): se guarda sin pedir motivo =====
    const antesStorage = {};
    const p4 = await abrir('adm');
    await abrirFicha(p4, P4);
    antesStorage.k = await p4.evaluate(() => JSON.stringify([Object.keys(localStorage), Object.keys(sessionStorage)]));
    ok(await p4.locator('.sv-ficha-acciones button', { hasText: 'Editar' }).count() === 1, '(administrador) ve el botón Editar');
    await editar(p4);
    ok(await guardarBtn(p4).isDisabled(), '(edición) sin cambios, Guardar cambios queda deshabilitado');
    ok(await p4.locator('.sv-ficha-acciones button').count() === 0, '(edición) la cabecera no ofrece Editar ni Actualizar mientras se edita');
    ok(await fila(p4, 'identificacion.categoria_gamp').locator('input, select, textarea').count() === 0 && await fila(p4, 'mantenimiento.estado_validado').locator('input, select, textarea').count() === 0,
      '(edición) la categoría GAMP y el estado validado no se editan');
    await control(p4, 'proveedor.razon_social').fill('Aurora Software S.R.L.');
    await control(p4, 'proveedor.soporte').fill('Respuesta en 8 h hábiles');
    await control(p4, 'proveedor.evaluacion').selectOption('aprobada');
    await control(p4, 'proveedor.evaluacion_fecha').fill('2025-01-02');
    await control(p4, 'instalacion.alojamiento').selectOption('nube_proveedor');
    await control(p4, 'instalacion.planta').fill('Pilar');
    await control(p4, 'instalacion.area').fill('Control de Calidad');
    await control(p4, 'responsables.dueno_proceso').fill('Jefatura de Control de Calidad');
    await control(p4, 'responsables.dueno_sistema').fill('Sistemas');
    await control(p4, 'ia.incluye_ia').selectOption('si');
    await control(p4, 'ia.decide_gxp').selectOption('no');
    await control(p4, 'ia.cambia_con_uso').selectOption('no_se');
    await control(p4, 'ia.desactivable').selectOption('si');
    await control(p4, 'ia.detalle').fill('Sugiere el orden de las muestras.');
    await fila(p4, 'instalacion.planta').locator('.sv-ficha-fuente__tipo').selectOption('documento');
    await fila(p4, 'instalacion.planta').locator('.sv-ficha-fuente__ref').fill('Manual de instalación, p. 7');
    await lista(p4, 'procesos').getByRole('button', { name: 'Agregar fila' }).click();
    await celda(p4, 'Proceso, fila 1').fill('Carga y cálculo de resultados');
    await celda(p4, 'GxP, fila 1').selectOption('si');
    await celda(p4, 'Criticidad, fila 1').selectOption('alta');
    await lista(p4, 'interfaces').getByRole('button', { name: 'Agregar fila' }).click();
    await celda(p4, 'Interfaz, fila 1').fill('Balanzas analíticas');
    await celda(p4, 'Sentido, fila 1').selectOption('entrada');
    await celda(p4, 'Datos que intercambia, fila 1').fill('Pesadas');
    await celda(p4, 'Situación, fila 1').selectOption('validada');
    await lista(p4, 'interfaces').getByRole('button', { name: 'Agregar fila' }).click();
    await celda(p4, 'Interfaz, fila 2').fill('Cromatografía');
    await lista(p4, 'documentos_cliente').getByRole('button', { name: 'Agregar fila' }).click();
    await celda(p4, 'Código, fila 1').fill('POE-CC-031');
    await celda(p4, 'Documento, fila 1').fill('Procedimiento de uso del sistema');
    await celda(p4, 'Fecha, fila 1').fill('2026-03-01');
    ok(/datos con cambios/.test(await p4.locator('.sv-ficha-edicion__texto').innerText()) && !(await guardarBtn(p4).isDisabled()), '(edición) la barra cuenta los datos con cambios y habilita Guardar');
    if (fs.existsSync(path.dirname(CAPTURA))) {
      await p4.addStyleTag({ content: '#sv-contenido{overflow:visible!important}.sv-marco{height:auto!important;min-height:0!important}' }).catch(() => {});
      await p4.screenshot({ path: CAPTURA, fullPage: true });
      ok(fs.existsSync(CAPTURA), '(captura) modo edición guardado en ' + CAPTURA);
    }
    const desborde = await p4.locator('.sv-ficha-tabla-caja').evaluateAll((n) => n.filter((x) => x.scrollWidth > x.clientWidth + 1).length);
    ok(desborde === 0, '(1280 px) en edición ninguna tabla deja columnas fuera de vista: ' + desborde);
    // fuente verificada: un documento que nadie cargó se rechaza, el error aparece en ese dato y nada se guarda
    const refPlanta = fila(p4, 'instalacion.planta').locator('.sv-ficha-fuente__ref');
    await refPlanta.focus();
    const ofrecidos = await fila(p4, 'instalacion.planta').locator('datalist option').evaluateAll((n) => n.map((x) => x.value));
    ok(ofrecidos.includes('POE-CC-031') && (await refPlanta.getAttribute('list')) !== null, '(fuente) la referencia ofrece los documentos del cliente de la ficha en edición: ' + ofrecidos);
    await guardarBtn(p4).click();
    await fila(p4, 'instalacion.planta').locator('.sv-ficha-error:not([hidden])').waitFor({ timeout: 15000 });
    const errFuente = await fila(p4, 'instalacion.planta').locator('.sv-ficha-error').innerText();
    ok(/Documentos del cliente/.test(errFuente) && !errFuente.includes('Manual de instalación') && await p4.locator('.sv-ficha-edicion').count() === 1, '(fuente) el servidor rechaza el documento inexistente y el error se ve en ese dato: ' + errFuente);
    await refPlanta.fill('POE-CC-031, p. 7');
    await guardarBtn(p4).click();
    await p4.locator('.sv-ficha-edicion').waitFor({ state: 'detached', timeout: 15000 });
    await p4.locator('.sv-ficha-notas').waitFor({ timeout: 15000 });
    ok(await dialogo(p4).count() === 0, '(alta) con la ficha sin guardar no se pide motivo');
    ok((await p4.locator('.sv-ficha-notas').innerText()).includes('Cambios guardados. Versión 1.') && (await versionTxt(p4)).includes('versión 1'), '(alta) aviso de guardado y versión 1: ' + (await p4.locator('.sv-ficha-notas').innerText()).trim());
    ok(await p4.locator('.sv-ficha-edicion').count() === 0 && await p4.locator('.sv-ficha input, .sv-ficha select, .sv-ficha textarea').count() === 0, '(alta) vuelve a la lectura');
    ok(JSON.parse(p4.posts[p4.posts.length - 1]).base_rev === 0 && JSON.parse(p4.posts[p4.posts.length - 1]).motivo === undefined && !/origen|"por"|"en"/.test(p4.posts[p4.posts.length - 1]), '(alta) el pedido va con base 0, sin motivo y sin origen, autor ni fecha');
    await p4.reload({ waitUntil: 'domcontentloaded' });
    await p4.locator('.sv-ficha-hoja').waitFor({ timeout: 20000 });
    const txt = (clave) => fila(p4, clave).innerText();
    ok((await txt('proveedor.razon_social')).includes('Aurora Software S.R.L.') && (await txt('proveedor.razon_social')).includes('Editado por Lucía Ríos (adm) el '), '(guardado) proveedor con su origen «Editado por Nombre (usuario)»');
    ok((await txt('proveedor.evaluacion')).includes('Aprobada') && (await txt('proveedor.evaluacion_fecha')).includes('02/01/2025'), '(guardado) lista cerrada y fecha');
    ok((await txt('instalacion.alojamiento')).includes('Nube del proveedor') && (await txt('instalacion.planta')).includes('Pilar') && (await txt('instalacion.planta')).includes('Documento: POE-CC-031, p. 7'), '(guardado) alojamiento, planta y la fuente declarada');
    ok((await txt('responsables.dueno_proceso')).includes('Jefatura de Control de Calidad') && (await txt('responsables.dueno_sistema')).includes('Sistemas'), '(guardado) dueños');
    ok((await txt('ia.incluye_ia')).includes('Sí') && (await txt('ia.decide_gxp')).includes('No') && (await txt('ia.cambia_con_uso')).includes('No se sabe') && (await txt('ia.desactivable')).includes('Sí'), '(guardado) las cuatro preguntas de IA');
    ok((await p4.locator('section[data-area="procesos"]').innerText()).includes('Carga y cálculo de resultados') && (await p4.locator('section[data-area="procesos"]').innerText()).includes('Alta'), '(guardado) proceso');
    ok(await p4.locator('section[data-area="interfaces"] tbody tr').count() === 2 && (await p4.locator('section[data-area="interfaces"]').innerText()).includes('Balanzas analíticas'), '(guardado) las dos interfaces');
    ok((await p4.locator('section[data-area="documentos"]').innerText()).includes('POE-CC-031') && (await p4.locator('section[data-area="documentos"]').innerText()).includes('01/03/2026'), '(guardado) documento del cliente');

    // ===== quitar una fila (queda fuera de la versión nueva) =====
    await editar(p4);
    await lista(p4, 'interfaces').getByRole('button', { name: /Quitar la fila 2/ }).click();
    ok(await lista(p4, 'interfaces').locator('tbody tr[data-fila]').count() === 1, '(listas) Quitar saca la fila del formulario');
    await guardarConMotivo(p4, 'Se quita una interfaz que no corresponde.');
    ok(await p4.locator('section[data-area="interfaces"] tbody tr').count() === 1 && (await versionTxt(p4)).includes('versión 2'), '(listas) la versión nueva no trae la fila quitada');
    await p4.locator('.sv-ficha-historial summary').click();
    ok(await p4.locator('.sv-ficha-historial tbody tr').count() === 2, '(listas) la versión anterior sigue en el historial');
    // agregar usuarios por rol exige la huella de la propuesta
    await editar(p4);
    await lista(p4, 'roles_usuarios').getByRole('button', { name: 'Agregar fila' }).click();
    await celda(p4, 'Rol, fila 1').fill('Operador');
    await celda(p4, 'Cantidad de usuarios, fila 1').fill('3');
    await guardarConMotivo(p4, 'Se carga la cantidad de usuarios por rol.');
    const rolTxt = await p4.locator('section[data-area="responsables"]').innerText();
    ok(rolTxt.includes('Operador') && /Operador\s+3/.test(rolTxt), '(listas) usuarios por rol con su cantidad');
    ok(!p4.posts.slice(1).some((x) => /origen/.test(x)), '(pedidos) ningún pedido manda origen');
    await p4.context().close();

    // ===== motivo, base de la ficha y dos páginas =====
    await api(s.base, cookies.adm, P1, { base_rev: 0, cambios: { campos: { 'instalacion.planta': { valor: 'Pilar' } } } });
    const a = await abrir('adm'); const b = await abrir('adm');
    await abrirFicha(a); await abrirFicha(b);
    await editar(a);
    await control(a, 'instalacion.planta').fill('Campana');
    await control(a, 'instalacion.area').fill('Control de Calidad');
    await guardarBtn(a).click();
    await dialogo(a).waitFor();
    await dialogo(a).locator('textarea').fill('x'.repeat(9));
    await dialogo(a).locator('button[type="submit"]').click();
    ok((await dialogo(a).innerText()).includes('El motivo debe tener entre 10 y 500 caracteres') && a.posts.length === 0, '(motivo) con 9 caracteres no se envía y se explica el límite');
    await dialogo(a).locator('textarea').fill('x'.repeat(501));
    await dialogo(a).locator('button[type="submit"]').click();
    ok((await dialogo(a).innerText()).includes('El motivo debe tener entre 10 y 500 caracteres') && a.posts.length === 0, '(motivo) con 501 caracteres tampoco');
    await dialogo(a).locator('textarea').fill(MOTIVO);
    await dialogo(a).locator('button[type="submit"]').click();
    await dialogo(a).waitFor({ state: 'detached', timeout: 15000 });
    await a.locator('.sv-ficha-notas').waitFor();
    ok((await versionTxt(a)).includes('versión 2') && (await a.locator('.sv-ficha-notas').innerText()).includes('Versión 2'), '(motivo) con un motivo válido guarda y muestra la versión 2');
    await a.locator('.sv-ficha-historial summary').click();
    ok((await a.locator('.sv-ficha-historial tbody tr').first().innerText()).includes(MOTIVO) && (await a.locator('.sv-ficha-historial tbody tr').first().innerText()).includes('Lucía Ríos (adm)'), '(historial) la fila trae el motivo y «Nombre (usuario)»');
    // B no recargó: sigue en la versión 1
    await editar(b);
    await control(b, 'instalacion.planta').fill('Zárate');
    await control(b, 'ia.detalle').fill('Texto tecleado por la segunda persona.');
    await guardarConMotivo(b, 'Se corrige la planta del sistema.');
    await guardarBtn(b).click();
    await dialogo(b).waitFor();
    ok(await dialogo(b).locator('textarea').inputValue() === 'Se corrige la planta del sistema.', '(409) el motivo tipeado se precarga al reabrir el diálogo');
    await dialogo(b).locator('button', { hasText: 'Cancelar' }).click();
    ok((await b.locator('.sv-ficha-notas').innerText()).includes('Alguien guardó la ficha mientras la editabas. Tus cambios siguen acá; revisá los que quedan marcados antes de guardar de nuevo.'), '(409) aviso de que alguien guardó la ficha');
    ok(await b.locator('.sv-ficha-edicion').count() === 1 && await control(b, 'ia.detalle').inputValue() === 'Texto tecleado por la segunda persona.' && await control(b, 'instalacion.planta').inputValue() === 'Zárate', '(409) lo que la persona tecleó sigue en los campos');
    ok(await control(b, 'instalacion.area').inputValue() === 'Control de Calidad', '(409) lo que no tocó se actualizó con lo del servidor');
    ok(await fila(b, 'instalacion.planta').evaluate((e) => e.classList.contains('sv-ficha-fila--cambiada')) && !(await fila(b, 'ia.detalle').evaluate((e) => e.classList.contains('sv-ficha-fila--cambiada'))), '(409) queda marcado solo el campo que también cambió la otra persona');
    ok((await versionTxt(b)).includes('versión 2'), '(409) la pantalla pasó a la versión 2');
    await guardarConMotivo(b, 'Se corrige la planta del sistema.');
    const tras = await api(s.base, cookies.adm, P1);
    ok(tras.rev === 3 && tras.ficha.areas.instalacion.planta.valor === 'Zárate' && tras.ficha.areas.instalacion.area.valor === 'Control de Calidad' && tras.ficha.areas.ia.detalle.valor === 'Texto tecleado por la segunda persona.', '(409) al volver a guardar queda la versión 3 con los datos de ambas personas');
    const consolaB = b.consola.filter((m) => !/status of 409/.test(m));   // el navegador registra solo el 409 esperado
    ok(b.errores.length === 0 && consolaB.length === 0, '(consola) sin errores tras el 409' + (b.errores.concat(consolaB).length ? ': ' + b.errores.concat(consolaB) : ''));
    await b.context().close();

    // ===== cancelar con cambios pide confirmación =====
    await editar(a);
    await control(a, 'instalacion.area').fill('Otra área');
    await a.locator('.sv-ficha-edicion button', { hasText: 'Cancelar' }).click();
    await dialogo(a).waitFor();
    ok((await dialogo(a).innerText()).includes('Hay cambios sin guardar'), '(cancelar) con cambios pide confirmar el descarte');
    await dialogo(a).locator('button', { hasText: 'Seguir editando' }).click();
    ok(await a.locator('.sv-ficha-edicion').count() === 1 && await control(a, 'instalacion.area').inputValue() === 'Otra área', '(cancelar) «Seguir editando» conserva lo tecleado');
    await a.locator('.sv-ficha-edicion button', { hasText: 'Cancelar' }).click();
    await dialogo(a).waitFor();
    await dialogo(a).locator('button[type="submit"]').click();
    await dialogo(a).waitFor({ state: 'detached' });
    ok(await a.locator('.sv-ficha-edicion').count() === 0 && (await fila(a, 'instalacion.area').innerText()).includes('Control de Calidad'), '(cancelar) descartar vuelve a la lectura sin tocar nada');
    ok((await api(s.base, cookies.adm, P1)).rev === 3, '(cancelar) no se guardó nada');

    // ===== respuestas del servidor simuladas: 400 junto al campo, auditoría pendiente =====
    await a.reload({ waitUntil: 'domcontentloaded' });
    await a.locator('.sv-ficha-hoja').waitFor({ timeout: 20000 });
    await editar(a);
    await control(a, 'instalacion.planta').fill('Escobar');
    await a.route('**/api/projects/' + P1 + '/ficha', async (route) => {
      if (route.request().method() !== 'POST') return route.continue();
      return route.fulfill({ status: 400, json: { ok: false, campo: 'instalacion.planta', error: 'Texto demasiado largo.' } });
    });
    await guardarConMotivo(a, MOTIVO);
    ok(await fila(a, 'instalacion.planta').locator('.sv-ficha-error').isVisible() && (await fila(a, 'instalacion.planta').locator('.sv-ficha-error').innerText()) === 'Texto demasiado largo.', '(400) el mensaje del servidor aparece junto al campo');
    ok(await a.locator('.sv-ficha-edicion').count() === 1 && await control(a, 'instalacion.planta').inputValue() === 'Escobar', '(400) sigue en edición con lo tecleado');
    await a.unroute('**/api/projects/' + P1 + '/ficha');
    await a.route('**/api/projects/' + P1 + '/ficha', async (route) => {
      if (route.request().method() !== 'POST') return route.continue();
      const r = await route.fetch();
      const j = await r.json();
      return route.fulfill({ response: r, json: { ...j, auditoria_pendiente: true } });
    });
    await guardarConMotivo(a, MOTIVO);
    const notasAud = (await a.locator('.sv-ficha-notas').innerText()).replace(/\s+/g, ' ');
    ok(notasAud.includes('El cambio quedó guardado. El registro de auditoría se completará más tarde.') && notasAud.includes('Cambios guardados. Versión 4.'), '(auditoría) aviso sobrio de que el cambio quedó guardado: ' + notasAud);
    await a.unroute('**/api/projects/' + P1 + '/ficha');

    // ===== conflicto con la propuesta del sistema =====
    await api(s.base, cookies.adm, P1, { base_rev: 4, motivo: MOTIVO, cambios: { campos: { 'identificacion.version_sistema': { valor: '4.0' } } } });
    const fijarVersionDelProyecto = (v) => execFileSync(A.PY, ['-c', "import sqlite3,sys,json; c=sqlite3.connect(sys.argv[1]); c.execute('UPDATE projects SET snapshot_json=? WHERE id=?', (json.dumps({'systemInfo': {'versionSistema': sys.argv[3]}}), sys.argv[2])); c.commit(); c.close()", s.dbPath, P1, v]);
    fijarVersionDelProyecto('4.5');
    await recargar(a);
    ok(await a.locator('.sv-ficha-conflictos').count() === 1 && await a.locator('.sv-ficha-conflictos button').count() === 0, '(conflicto) en lectura se avisa sin botones');
    await editar(a);
    const caja = a.locator('.sv-ficha-conflictos li[data-clave="identificacion.version_sistema"]');
    const cajaTxt = (await caja.innerText()).replace(/\s+/g, ' ');
    ok(/lo que cargaste/i.test(cajaTxt) && cajaTxt.includes('4.0') && /lo que propone el sistema, desde/i.test(cajaTxt) && cajaTxt.includes('4.5'), '(conflicto) muestra las dos versiones: ' + cajaTxt);
    ok(await caja.getByRole('button', { name: 'Quedarme con lo mío' }).count() === 1 && await caja.getByRole('button', { name: 'Usar lo del sistema' }).count() === 1, '(conflicto) dos botones de resolución');
    ok(await fila(a, 'identificacion.version_sistema').locator('input').count() === 0, '(conflicto) el dato en conflicto no se edita hasta resolverlo');
    await caja.getByRole('button', { name: 'Quedarme con lo mío' }).click();
    ok(await caja.getByRole('button', { name: 'Quedarme con lo mío' }).getAttribute('aria-pressed') === 'true' && await caja.getByRole('button', { name: 'Usar lo del sistema' }).getAttribute('aria-pressed') === 'false', '(conflicto) la elección queda marcada');
    ok(/1 conflicto resuelto/.test(await a.locator('.sv-ficha-edicion__texto').innerText()) && !(await guardarBtn(a).isDisabled()), '(conflicto) la barra cuenta el conflicto resuelto');
    await guardarConMotivo(a, 'Se conserva la versión informada por el cliente.');
    ok(await a.locator('.sv-ficha-conflictos').count() === 0 && (await fila(a, 'identificacion.version_sistema').innerText()).includes('4.0'), '(conflicto) «Quedarme con lo mío» descarta y el conflicto no vuelve');
    await a.reload({ waitUntil: 'domcontentloaded' });
    await a.locator('.sv-ficha-hoja').waitFor();
    ok(await a.locator('.sv-ficha-conflictos').count() === 0, '(conflicto) al recargar el conflicto sigue resuelto');
    fijarVersionDelProyecto('4.6');
    await a.reload({ waitUntil: 'domcontentloaded' });
    await a.locator('.sv-ficha-hoja').waitFor();
    ok(await a.locator('.sv-ficha-conflictos').count() === 1, '(conflicto) otro valor propuesto vuelve a plantear el conflicto');
    await editar(a);
    await a.locator('.sv-ficha-conflictos li').getByRole('button', { name: 'Usar lo del sistema' }).click();
    await guardarConMotivo(a, 'Se adopta la versión del sistema.');
    const vs = await fila(a, 'identificacion.version_sistema').innerText();
    ok(vs.includes('4.6') && vs.includes('Declarado: Datos del proyecto') && vs.includes('por Lucía Ríos (adm)'), '(conflicto) «Usar lo del sistema» cambia el valor y el origen nombra a quien eligió: ' + vs.replace(/\s+/g, ' '));
    ok(await a.locator('.sv-ficha-conflictos').count() === 0, '(conflicto) ya no queda conflicto');

    // ===== 409 por propuesta cambiada (simulado sobre una elección real) =====
    fijarVersionDelProyecto('4.7');
    await recargar(a);
    await editar(a);
    await control(a, 'instalacion.area').fill('Laboratorio');
    await a.route('**/api/projects/' + P1 + '/ficha', async (route) => {
      if (route.request().method() !== 'POST') return route.continue();
      return route.fulfill({ status: 409, json: { ok: false, reason: 'propuesta_cambio', campo: 'propuesta_hash', error: 'La propuesta cambió mientras editabas.' } });
    });
    await guardarConMotivo(a, MOTIVO);
    await a.unroute('**/api/projects/' + P1 + '/ficha');
    ok((await a.locator('.sv-ficha-notas').innerText()).includes('El sistema actualizó su propuesta mientras editabas') && await control(a, 'instalacion.area').inputValue() === 'Laboratorio', '(409 propuesta) se recargan los conflictos y se conserva lo tecleado');
    await a.locator('.sv-ficha-edicion button', { hasText: 'Cancelar' }).click();
    await dialogo(a).waitFor();
    await dialogo(a).locator('button[type="submit"]').click();
    await dialogo(a).waitFor({ state: 'detached' });

    // ===== estado: confirmar «vigente» =====
    ok(await a.locator('.sv-ficha-acciones button', { hasText: 'Confirmar estado vigente' }).count() === 0, '(estado) con el VSR en aprobación no aparece el botón');
    s.firmas.docs[P1] = [A.sellado('HLRA'), A.sellado('URS'), A.sellado('VSR')];
    await A.esperar(1600);
    await a.locator('.sv-ficha-acciones button', { hasText: 'Actualizar' }).click();
    await a.locator('.sv-ficha-acciones button', { hasText: 'Confirmar estado vigente' }).waitFor({ timeout: 15000 });
    ok(true, '(estado) con el VSR sellado en Firmas aparece «Confirmar estado vigente»');
    s.firmas.modo = 'caido';
    await A.esperar(1600);
    await a.locator('.sv-ficha-acciones button', { hasText: 'Actualizar' }).click();
    await a.locator('.sv-ficha-hoja').waitFor();
    await A.esperar(300);
    ok(await a.locator('.sv-ficha-acciones button', { hasText: 'Confirmar estado vigente' }).count() === 0, '(estado) con Firmas caído el botón no aparece');
    s.firmas.modo = 'ok';
    await A.esperar(1600);
    await a.locator('.sv-ficha-acciones button', { hasText: 'Actualizar' }).click();
    await a.locator('.sv-ficha-acciones button', { hasText: 'Confirmar estado vigente' }).waitFor({ timeout: 15000 });
    // 409 simulado: el servidor dice que el VSR ya no está sellado; el estado mostrado no cambia
    await a.route('**/api/projects/' + P1 + '/ficha', async (route) => {
      if (route.request().method() !== 'POST') return route.continue();
      return route.fulfill({ status: 409, json: { ok: false, reason: 'vsr_no_sellado', campo: 'confirmar_estado', error: 'El informe de validación todavía no está aprobado en Firmas.' } });
    });
    await a.locator('.sv-ficha-acciones button', { hasText: 'Confirmar estado vigente' }).click();
    await dialogo(a).waitFor();
    ok((await dialogo(a).innerText()).includes('Firmas informa que el informe de cierre está sellado. ¿Confirmás que el sistema queda vigente?'), '(estado) el diálogo pregunta con el texto de Firmas');
    await dialogo(a).locator('textarea').fill(MOTIVO);
    await dialogo(a).locator('button[type="submit"]').click();
    await dialogo(a).locator('.sv-aviso--error').waitFor({ state: 'visible' });
    ok((await dialogo(a).locator('.sv-aviso--error').innerText()).includes('todavía no está aprobado en Firmas') && (await a.locator('.sv-ficha-sello').innerText()).toLowerCase().includes('en validación'), '(estado) 409 vsr_no_sellado: aviso en español y el estado mostrado no cambia');
    await a.unroute('**/api/projects/' + P1 + '/ficha');
    await dialogo(a).locator('button[type="submit"]').click();
    await dialogo(a).waitFor({ state: 'detached', timeout: 15000 });
    ok((await a.locator('.sv-ficha-sello').innerText()).toLowerCase().includes('vigente') && !(await a.locator('.sv-ficha-sello').innerText()).toLowerCase().includes('en validación'), '(estado) tras confirmar el sello pasa a «Vigente»');
    ok(await a.locator('.sv-ficha-acciones button', { hasText: 'Confirmar estado vigente' }).count() === 0, '(estado) ya vigente: el botón desaparece');
    const cuerpoConfirmar = JSON.parse(a.posts[a.posts.length - 1]);
    ok(cuerpoConfirmar.confirmar_estado === 'vigente' && Object.keys(cuerpoConfirmar.cambios.campos).length === 0 && Object.keys(cuerpoConfirmar.cambios.listas).length === 0, '(estado) el pedido lleva cambios vacíos y confirmar_estado');
    await a.context().close();

    // ===== estado con ficha sin guardar (rev 0): confirmar pide motivo siempre =====
    const c3 = await abrir('adm');
    await abrirFicha(c3, P3);
    await c3.locator('.sv-ficha-acciones button', { hasText: 'Confirmar estado vigente' }).click();
    await dialogo(c3).waitFor();
    ok(await dialogo(c3).locator('textarea').count() === 1, '(estado) con la ficha sin guardar también se pide motivo');
    const postsC3 = c3.posts.length;
    await dialogo(c3).locator('button[type="submit"]').click();
    ok((await dialogo(c3).innerText()).includes('El motivo debe tener entre 10 y 500 caracteres') && c3.posts.length === postsC3, '(estado) sin motivo no se envía');
    await dialogo(c3).locator('textarea').fill(MOTIVO);
    await dialogo(c3).locator('button[type="submit"]').click();
    await dialogo(c3).waitFor({ state: 'detached', timeout: 15000 });
    ok((await c3.locator('.sv-ficha-sello').innerText()).toLowerCase().includes('vigente'), '(estado) se confirma desde una ficha sin guardar, con motivo');
    const revC3 = await (await fetch(s.base + '/api/projects/' + P3 + '/ficha/revisiones', { headers: { Cookie: 'smart_token=' + cookies.adm } })).json();
    ok(JSON.stringify(revC3).includes(MOTIVO) && !JSON.stringify(revC3).includes('Alta del proyecto'), '(estado) el historial lleva el motivo escrito, no «Alta del proyecto»');
    await c3.context().close();

    // ===== reglas del cliente: nada de texto libre en URL ni almacenamiento =====
    const t = await abrir('adm');
    await abrirFicha(t, P3);
    await editar(t);
    await control(t, 'proveedor.razon_social').fill(CANARIO);
    await control(t, 'proveedor.soporte').fill(CANARIO + ' soporte');
    await guardarConMotivo(t, 'Motivo ' + CANARIO);
    ok(!urlsPedidas.some((u) => u.includes(CANARIO) || u.includes(encodeURIComponent(CANARIO))), '(URL) ningún pedido lleva el texto escrito en la URL');
    ok(!(await t.evaluate(() => location.href)).includes(CANARIO), '(URL) la dirección de la página no lleva el texto');
    const despuesStorage = await t.evaluate(() => JSON.stringify([Object.keys(localStorage), Object.keys(sessionStorage), Object.values(localStorage), Object.values(sessionStorage)]));
    ok(!despuesStorage.includes(CANARIO) && JSON.stringify(JSON.parse(despuesStorage).slice(0, 2)) === antesStorage.k, '(almacenamiento) localStorage y sessionStorage no guardan nada de la ficha');
    ok(urlsPedidas.filter((u) => /\/api\/projects\/[^/]+\/ficha/.test(u)).every((u) => /\/api\/projects\/[0-9a-f-]+\/ficha(\/revisiones)?$/.test(u)), '(URL) las únicas rutas de la ficha son /ficha y /ficha/revisiones, sin parámetros');
    ok(t.errores.length === 0 && t.consola.length === 0, '(consola) sin errores' + (t.errores.concat(t.consola).length ? ': ' + t.errores.concat(t.consola) : ''));
    ok(a.errores.length === 0, '(consola) sin errores de página en la sesión principal' + (a.errores.length ? ': ' + a.errores : ''));
    await t.context().close();
    const log = fs.existsSync(path.join(s.tmp, 'server.log')) ? fs.readFileSync(path.join(s.tmp, 'server.log'), 'utf8') : '';
    ok(!log.includes(CANARIO), '(registro) el texto escrito no aparece en el registro del servidor');
  } catch (e) {
    ok(false, 'la prueba terminó con una excepción: ' + (e && e.stack || e));
  } finally {
    if (browser) await browser.close().catch(() => {});
    if (s) ok(await s.detener(), 'el servidor de prueba se detuvo');
  }
  if (fallos) { console.log(fallos + ' falla(s)'); process.exit(1); }
  console.log('TODO OK');
})();
