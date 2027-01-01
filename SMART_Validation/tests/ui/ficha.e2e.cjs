// Prueba e2e de la pantalla Ficha del sistema en modo lectura (#proyecto/<id>/ficha): login real, base aislada,
// Firmas simulado, datos inventados. El servidor se detiene siempre al terminar.
const fs = require('fs'), path = require('path');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const P1 = '11111111-1111-4111-8111-111111111111';
const P2 = '22222222-2222-4222-8222-222222222222';
const T0 = Math.floor(Date.now() / 1000) - 86400;
const XSS = '<img src=x onerror=window.__ficha_xss=1>';
const CAPTURA = path.resolve(A.SRV, '..', '.superpowers', 'sdd', 'PLAN_ficha_etapa1', 'ficha-lectura.png');

const HLRA = { document: { code: 'HLRA-001' }, secciones: [{ tipo: 'box-resultado-rai', nivel: 'ALTO' }] };
const URS = { document: { code: 'URS-001' }, secciones: [{ titulo: '5.2 USUARIOS DEL SISTEMA', tipo: 'tabla', columnas: ['Rol', 'Descripción'],
  filas: [['Analista de laboratorio', 'Carga datos'], ['Supervisor', 'Revisa'], ['Administrador', 'Configura']] }] };
const FIRMANTE = (t, nombre, rol, orden) => ({ doc_type: t, signed_at: T0, round_status: 'sealed', phase: 'approval', role_label: rol, display_name: nombre,
  signature_name: nombre, username: null, audit_hash: 'b'.repeat(64), json_hash: 'a'.repeat(64), sign_order: orden });

async function publicar(base, cookie, pid, cuerpo) {
  const r = await fetch(base + '/api/projects/' + pid + '/ficha', { method: 'POST', headers: { 'Content-Type': 'application/json', Cookie: 'smart_token=' + cookie }, body: JSON.stringify(cuerpo) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok || !j.ok) throw new Error('no se pudo guardar la ficha de prueba: ' + r.status + ' ' + JSON.stringify(j));
  return j;
}

(async () => {
  let s = null, browser = null;
  try {
    // Reglas de la interfaz nueva y del cliente de la ficha
    const malos = A.archivosLimpios(['ui/ficha-logica.js', 'ui/screens/ficha.js']);
    ok(malos.length === 0, 'archivos nuevos sin innerHTML, style=, .style., onclick=, alert(, confirm(, prompt( ni colores literales' + (malos.length ? ': ' + malos : ''));
    const fuente = fs.readFileSync(path.join(A.SRV, 'ui', 'screens', 'ficha.js'), 'utf8');
    ok(!/localStorage|sessionStorage/.test(fuente), 'ficha.js no usa localStorage ni sessionStorage');
    const urls = [...fuente.matchAll(/['"`]\/api\/[^'"`]*['"`]/g)].map((m) => m[0]);
    ok(urls.length === 1 && urls[0] === "'/api/projects/'" && /'\/api\/projects\/' \+ encodeURIComponent\(ctx\.proyectoId\) \+ '\/ficha'/.test(fuente) && /base \+ '\/revisiones'/.test(fuente) && !/\bapi\([^)]*\$\{/.test(fuente),
      'las únicas rutas son /api/projects/<id>/ficha y /ficha/revisiones, sin valores de la ficha en la URL');
    ok(!/\.innerText\s*=|document\.write/.test(fuente), 'ficha.js no escribe marcado');

    s = await A.arrancar({ auth: true, conFirmas: true });
    ok(true, 'servidor aislado con autenticación real arriba en ' + s.port);
    const D = (t, code, title, json) => ({ p: P1, t, code, title, rev: 1, at: T0 - 100, by: 'maria', json });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: [[P1, 'Planilla de estabilidad', 'LAB-014']],
      users: [{ u: 'adm', d: 'Lucía Ríos', role: 'admin' }, { u: 'ana', d: 'Ana Paz', role: 'analyst' }, { u: 'aud', d: 'Marta Vera', role: 'auditor' }, { u: 'sup', d: 'Superusuario de prueba', role: 'admin' }],
      docs: [D('HLRA', 'HLRA-001', 'Evaluación de riesgo de alto nivel', HLRA), D('URS', 'URS-001', 'Requisitos de usuario', URS), D('VP', 'VP-001', 'Plan de validación del sistema', { secciones: [] })],
      exec: [{ p: P1, id: 'TC-IQ-002', status: 'PASA', fin: 1 }, { p: P1, id: 'TC-OQ-033', status: 'NO PASA' }, { p: P1, id: 'TC-OQ-026', status: '' }] });
    A.sembrar(s.dbPath, { pass: A.PASS, projects: [[P2, 'Proyecto ajeno', 'OTRO-001']], users: [{ u: 'admb', d: 'Beto Gil', role: 'admin' }] });
    execFileSync(A.PY, ['-c', "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute('UPDATE users SET is_superadmin=1 WHERE username=?', (sys.argv[2],)); c.commit(); c.close()", s.dbPath, 'sup']);
    s.firmas.docs[P1] = [A.sellado('HLRA'), A.sellado('URS'), A.enAprobacion('VP')];
    s.firmas.firmantes[P1] = [FIRMANTE('HLRA', 'M. Ríos', 'Elaboró', 1), FIRMANTE('HLRA', 'A. Vera', 'Aprobó', 2)];

    browser = await A.chromium.launch();
    const cookies = {};
    for (const u of ['adm', 'ana', 'aud', 'sup', 'admb']) cookies[u] = await A.login(s.base, u);
    const abrir = async (usuario, ancho) => {
      const c = await browser.newContext({ viewport: { width: ancho || 1280, height: 900 } });
      await c.addCookies([{ name: 'smart_token', value: cookies[usuario], url: s.base }]);
      const pg = await c.newPage();
      pg.errores = []; pg.metodos = []; pg.urlsFicha = []; pg.dialogos = [];
      pg.on('pageerror', (e) => pg.errores.push(String(e)));
      pg.on('dialog', (d) => { pg.dialogos.push(d.message()); d.dismiss().catch(() => {}); });
      pg.on('request', (r) => {
        const u = new URL(r.url());
        if (r.method() !== 'GET' && !/^\/(auth|api\/audit)/.test(u.pathname)) pg.metodos.push(r.method() + ' ' + u.pathname);
        if (/\/ficha/.test(u.pathname)) pg.urlsFicha.push(r.method() + ' ' + u.pathname + u.search);
      });
      return pg;
    };
    const ficha = (pg) => pg.locator('.sv-ficha');
    const abrirFicha = async (pg, id) => {
      await pg.goto(s.base + '/#proyecto/' + (id || P1) + '/ficha', { waitUntil: 'domcontentloaded' });
      await pg.locator('.sv-ficha-hoja').waitFor({ timeout: 20000 });
    };
    const areas = (pg) => pg.locator('section.sv-ficha-area').evaluateAll((n) => n.map((x) => x.getAttribute('data-area')));
    const area = (pg, a) => pg.locator('section.sv-ficha-area[data-area="' + a + '"]');

    // ===== administrador: ficha armada, todavia sin guardar =====
    const p = await abrir('adm');
    await abrirFicha(p);
    ok((await p.locator('h1').innerText()) === 'Ficha del sistema' && await p.locator('h1').getAttribute('tabindex') === '-1', '(título) h1 "Ficha del sistema" con tabindex -1');
    const rotulosTira = (await p.locator('.sv-ficha-tira small').allInnerTexts()).map((t) => t.trim().toLowerCase());
    ok(rotulosTira.join('|') === 'categoría gamp|criticidad gxp|versión validada|próxima revisión|origen comprobado', '(tira) los cinco indicadores: ' + rotulosTira.join('|'));
    ok(JSON.stringify(await areas(p)) === JSON.stringify(['identificacion', 'instalacion', 'proveedor', 'responsables', 'procesos', 'interfaces', 'documentos', 'mantenimiento', 'ia', 'componentes', 'respaldo', 'acceso', 'proteccion', 'hora', 'entornos']), '(áreas) 1 a 15 en orden');
    const titulos = (await p.locator('.sv-ficha-area__barra').allInnerTexts()).map((t) => t.replace(/\s+/g, ' ').trim().toLowerCase());
    ok(titulos.join('|') === '1 identificación|2 instalación y ubicación|3 proveedor|4 responsables y usuarios|5 procesos que soporta|6 interfaces con otros sistemas|7 documentos del sistema|8 mantenimiento del estado validado|9 uso de inteligencia artificial|10 componentes del sistema|11 respaldo y restauración|12 control de acceso|13 protección de los datos|14 hora del sistema|15 entornos', '(áreas) títulos con número en la barra: ' + titulos.join('|'));
    const barra = await p.locator('.sv-ficha-area__barra').first().evaluate((e) => { const c = getComputedStyle(e); return { fondo: c.backgroundColor, texto: c.color }; });
    ok(barra.fondo !== 'rgba(0, 0, 0, 0)' && barra.texto === 'rgb(255, 255, 255)', '(áreas) la barra del encabezado va llena, con letra blanca: ' + barra.fondo);
    ok(!(await ficha(p).innerText()).match(/Anexo 6|ANMAT/) && await p.locator('section.sv-ficha-area[data-area="anexo6"]').count() === 0, '(áreas) no aparece el Anexo 6');
    // area 8: solo el estado validado, sin recuadro vacio
    const a8 = area(p, 'mantenimiento');
    ok(await a8.locator('.sv-ficha-fila').count() === 1 && await a8.locator('table').count() === 0 && (await a8.innerText()).includes('En validación') && (await a8.innerText()).includes('El resto se completa en la etapa de mantenimiento'),
      '(área 8) solo el estado validado y el texto de la etapa de mantenimiento, sin tablas ni recuadros vacíos');
    ok(await a8.locator('.sv-ficha-area__cuerpo > *').count() === 2, '(área 8) el cuerpo tiene exactamente la fila del estado y la nota');
    // origen bajo cada valor
    const filas = await p.locator('.sv-ficha-fila').count();
    ok(filas > 15 && await p.locator('.sv-ficha-fila .sv-ficha-fila__dato > .sv-ficha-valor + .sv-ficha-origen').count() === filas, '(origen) cada una de las ' + filas + ' filas lleva su línea de origen debajo del valor');
    ok((await p.locator('.sv-ficha-origen').first().innerText()).startsWith('↳ '), '(origen) la línea de origen empieza con ↳');
    ok(await area(p, 'instalacion').locator('.sv-ficha-valor--pendiente', { hasText: 'Pendiente' }).count() >= 2, '(pendiente) los campos vacíos dicen Pendiente');
    ok((await ficha(p).innerText()).includes('Esta ficha todavía no se guardó. Revisala y guardala para empezar el historial.'), '(propuesta) leyenda de ficha sin guardar');
    ok((await p.locator('.sv-ficha-codigo').innerText()).includes('sin guardar') && (await p.locator('.sv-ficha-codigo').innerText()).startsWith('FS-LAB-014'), '(encabezado) código FS-… y "sin guardar"');
    ok((await p.locator('.sv-ficha-sello').innerText()).replace(/\s+/g, ' ').toLowerCase().includes('estado validado en validación'), '(sello) "Estado validado" con el estado');
    ok(await p.locator('.sv-ficha-sello').evaluate((e) => getComputedStyle(e).borderTopWidth !== '0px' && getComputedStyle(e.firstElementChild).borderTopWidth !== '0px'), '(sello) doble filete');
    ok(await p.locator('.sv-ficha-historial').count() === 1 && await p.locator('.sv-ficha-historial table').count() === 0, '(historial) plegable y sin filas todavía');
    // categoria de solo lectura
    ok(await area(p, 'identificacion').locator('.sv-ficha-nota', { hasText: 'la categoría se cambia desde la clasificación GAMP del panel de agentes' }).count() === 1, '(GAMP) la pantalla dice que se cambia por su flujo y no acá');
    ok(await ficha(p).locator('button, input, select, textarea').count() === 0, '(lectura) sin controles de edición dentro de la ficha');
    // datos del documento aprobado
    ok((await area(p, 'identificacion').innerText()).includes('Alta') && (await area(p, 'identificacion').innerText()).includes('Documento: HLRA-001'), '(HLRA) criticidad Alta con su origen en el documento');
    const roles = (await area(p, 'responsables').locator('table tbody tr td:first-child').allInnerTexts()).map((t) => t.trim());
    ok(roles.join(',') === 'Analista de laboratorio,Supervisor,Administrador', '(URS) usuarios por rol del documento aprobado: ' + roles.join(','));
    const docs = await area(p, 'documentos').locator('table').first().locator('tbody tr').count();
    ok(docs === 3 && (await area(p, 'documentos').innerText()).includes('M. Ríos (Elaboró)'), '(documentos) tabla de documentos del proyecto con firmantes: ' + docs + ' filas');
    const pruebasTxt = await area(p, 'documentos').locator('.sv-ficha-resumen-pruebas').innerText();
    ok(pruebasTxt === '2 de 3 pruebas ejecutadas: 1 pasan, 1 no pasan, 0 con observaciones. Finalizadas: 1.', '(pruebas) el resumen de pruebas aparece en el área 7: ' + pruebasTxt);
    ok((await p.locator('.sv-ficha-tira').innerText()).replace(/\s+/g, ' ').toLowerCase().includes('origen comprobado'), '(tira) incluye Origen comprobado');
    const origenTira = (await p.locator('.sv-ficha-tira__celda').last().innerText()).replace(/\s+/g, ' ');
    ok(/^Origen comprobado \d+ \/ \d+ datos con fuente/i.test(origenTira), '(tira) el origen comprobado muestra n / total: ' + origenTira);
    ok(p.errores.length === 0 && p.dialogos.length === 0, '(consola) sin errores de página ni diálogos' + (p.errores.length ? ': ' + p.errores : ''));

    // ===== con revisiones guardadas =====
    await publicar(s.base, cookies.adm, P1, { base_rev: 0, cambios: { campos: { 'instalacion.planta': { valor: 'Pilar' }, 'proveedor.razon_social': { valor: XSS },
      'instalacion.alojamiento': { valor: 'nube_proveedor', fuente: { tipo: 'documento', ref: 'URS-001, p. 7' } } } } });
    const imgsAntes = await p.locator('img').count();
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.locator('.sv-ficha-hoja').waitFor({ timeout: 20000 });
    ok((await p.locator('.sv-ficha-codigo').innerText()).toLowerCase().includes('versión 1 de la ficha') && !(await ficha(p).innerText()).includes('todavía no se guardó'), '(versión) "versión 1 de la ficha" y sin la leyenda de propuesta');
    const filaPlanta = p.locator('.sv-ficha-fila[data-clave="instalacion.planta"]');
    ok((await filaPlanta.locator('.sv-ficha-valor').innerText()) === 'Pilar' && (await filaPlanta.locator('.sv-ficha-origen').innerText()).includes('Editado por Lucía Ríos (adm) el '), '(origen) la planta cargada muestra su origen: ' + await filaPlanta.locator('.sv-ficha-origen').innerText());
    const filaAloj = p.locator('.sv-ficha-fila[data-clave="instalacion.alojamiento"]');
    ok((await filaAloj.innerText()).includes('Nube del proveedor') && (await filaAloj.innerText()).includes('Documento: URS-001, p. 7'), '(origen) lista cerrada con etiqueta y fuente declarada');
    const filaProv = p.locator('.sv-ficha-fila[data-clave="proveedor.razon_social"]');
    ok((await filaProv.locator('.sv-ficha-valor').innerText()) === XSS && await p.locator('img').count() === imgsAntes && await p.locator('.sv-ficha img').count() === 0, '(escape) un dato con marcado se ve como texto literal y no crea ningún img');
    ok(!(await p.evaluate(() => window.__ficha_xss === 1)), '(escape) el marcado no se ejecutó');
    ok(await p.locator('.sv-ficha-historial').evaluate((d) => d.tagName === 'DETAILS' && !d.open), '(historial) plegable y cerrado');
    await p.locator('.sv-ficha-historial summary').click();
    ok(await p.locator('.sv-ficha-historial tbody tr').count() === 1, '(historial) una fila con la versión 1');
    const hist = (await p.locator('.sv-ficha-historial tbody tr').first().innerText()).replace(/\s+/g, ' ');
    ok(/^1 /.test(hist) && hist.includes(' Lucía Ríos (adm) ') && hist.includes('Primera versión de la ficha') && !hist.includes('Alta del proyecto'), '(historial) versión, autor y motivo (primer guardado sin motivo): ' + hist);

    // Se guarda una segunda version rica para la captura y para mirar tablas
    await publicar(s.base, cookies.adm, P1, { base_rev: 1, motivo: 'Se completan los datos del sistema.', cambios: {
      campos: { 'identificacion.nombre_sistema': { valor: 'LIMS Aurora' }, 'identificacion.codigo_sistema': { valor: 'LAB-SIS-014' },
        'identificacion.cliente': { valor: 'Laboratorio Ejemplo S.A.' }, 'identificacion.funcion_gxp': { valor: 'LIMS: registro de resultados analíticos y liberación de lotes' },
        'identificacion.version_sistema': { valor: '4.2.1', fuente: { tipo: 'prueba', ref: 'TC-IQ-002' } },
        'instalacion.area': { valor: 'Control de Calidad', fuente: { tipo: 'declarado', ref: 'Cliente' } },
        'proveedor.razon_social': { valor: 'Aurora Software S.R.L.', fuente: { tipo: 'declarado', ref: 'Cliente' } },
        'proveedor.evaluacion': { valor: 'aprobada_con_condiciones' }, 'proveedor.evaluacion_fecha': { valor: '2025-01-02' },
        'proveedor.soporte': { valor: 'Respuesta en 8 h hábiles', fuente: { tipo: 'documento', ref: 'HLRA-001, cl. 6' } },
        'responsables.dueno_proceso': { valor: 'Jefatura de Control de Calidad', fuente: { tipo: 'declarado', ref: 'Cliente' } },
        'responsables.dueno_sistema': { valor: 'Sistemas' },
        'ia.incluye_ia': { valor: 'si', fuente: { tipo: 'documento', ref: 'VP-001, p. 48' } }, 'ia.decide_gxp': { valor: 'no', fuente: { tipo: 'prueba', ref: 'TC-OQ-033' } },
        'ia.cambia_con_uso': { valor: 'no_se' } },
      listas: {
        procesos: [{ id: null, datos: { nombre: 'Carga y cálculo de resultados', gxp: 'si', criticidad: 'alta', decision: 'Cumple / no cumple especificación', justificacion: null } },
          { id: null, datos: { nombre: 'Estadísticas e indicadores', gxp: 'no', criticidad: null, decision: null, justificacion: 'Fuera de alcance, justificado en el plan' } }],
        interfaces: [{ id: null, datos: { nombre: 'Balanzas analíticas', sentido: 'entrada', datos: 'Pesadas', situacion: 'validada' }, fuente: { tipo: 'prueba', ref: 'TC-OQ-026' } },
          { id: null, datos: { nombre: 'Cromatografía', sentido: 'entrada', datos: 'Resultados de ensayo', situacion: 'sin_validar' } }],
        documentos_cliente: [{ id: null, datos: { codigo: 'POE-CC-031', titulo: 'Procedimiento de uso del sistema', version: '4.0', elaboro: 'L. Paz', aprobo: 'A. Vera', fecha: '2026-03-01', ubicacion: 'Gestor documental del cliente' } }]
      } } });
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.locator('.sv-ficha-hoja').waitFor({ timeout: 20000 });
    ok((await p.locator('.sv-ficha-codigo').innerText()).toLowerCase().includes('versión 2'), '(versión) tras guardar de nuevo: versión 2');
    ok((await p.locator('.sv-ficha-nombre').innerText()) === 'LIMS Aurora' && (await p.locator('.sv-ficha-codigo').innerText()).startsWith('FS-LAB-SIS-014'), '(encabezado) nombre y código del sistema');
    ok((await area(p, 'procesos').locator('tbody tr').count()) === 2 && (await area(p, 'interfaces').locator('tbody tr').count()) === 2, '(tablas) procesos e interfaces con sus filas');
    ok(await area(p, 'interfaces').locator('.sv-ficha-estado--sin_validar').count() === 1 && await area(p, 'interfaces').locator('.sv-ficha-estado--validada').count() === 1, '(interfaces) la situación sin validar y la validada se distinguen');
    ok((await area(p, 'documentos').innerText()).includes('POE-CC-031'), '(documentos del cliente) aparecen en el área 7');
    ok((await area(p, 'proveedor').innerText()).includes('02/01/2025') && (await area(p, 'proveedor').innerText()).includes('Aprobada con condiciones'), '(valores) fecha dd/mm/aaaa y lista cerrada con etiqueta');
    ok(await p.locator('.sv-ficha-historial').evaluate((d) => !d.open), '(historial) vuelve plegado tras recargar');
    await p.locator('.sv-ficha-historial summary').click();
    ok(await p.locator('.sv-ficha-historial tbody tr').count() === 2 && (await p.locator('.sv-ficha-historial tbody tr').first().innerText()).includes('Se completan los datos del sistema.'), '(historial) dos filas, la más nueva primero');
    // ancho amplio: captura de la pantalla terminada
    const sinDesborde = async (pg) => pg.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth && document.body.scrollWidth <= window.innerWidth);
    ok(await sinDesborde(p), '(1280 px) sin desborde horizontal de la página');
    await p.locator('.sv-ficha-historial summary').click();
    if (fs.existsSync(path.dirname(CAPTURA))) {
      await p.addStyleTag({ content: '#sv-contenido{overflow:visible!important}.sv-marco{height:auto!important;min-height:0!important}' }).catch(() => {});
      await p.screenshot({ path: CAPTURA, fullPage: true });
      ok(fs.existsSync(CAPTURA), '(captura) pantalla completa guardada en ' + CAPTURA);
    }

    // ===== avisos, conflictos y Firmas, tal como los devuelve el servidor =====
    const q = await abrir('adm');
    await q.route('**/api/projects/' + P1 + '/ficha', async (route) => {
      const r = await route.fetch();
      const j = await r.json();
      j.avisos = ['varios_vsr', 'varios_hlra', 'varios_urs', 'vsr_ya_no_sellado', 'varios_vsr', 'inventado'];
      j.conflictos = [{ clave: 'instalacion.alojamiento', guardado: 'local', propuesto: 'hibrido', origen_propuesto: { tipo: 'documento', ref: 'x' } },
        { clave: 'lista:roles_usuarios', guardado: [{ rol: 'Analista' }], propuesto: [{ rol: 'Analista' }, { rol: 'Gerente' }], origen_propuesto: { tipo: 'documento', ref: 'x' } }];
      await route.fulfill({ response: r, json: j });
    });
    await abrirFicha(q);
    const avisosTxt = (await q.locator('.sv-avisos .sv-aviso').allInnerTexts()).map((t) => t.trim());
    ok(avisosTxt.length === 4 && avisosTxt.every((t) => !/_|inventado/.test(t)) && avisosTxt.some((t) => /más de un informe de cierre/.test(t)) && avisosTxt.some((t) => /evaluación de riesgo de alto nivel/.test(t))
      && avisosTxt.some((t) => /requisitos de usuario/.test(t)) && avisosTxt.some((t) => /ya no figura como aprobado/.test(t)), '(avisos) los del servidor en castellano claro, sin repetir ni códigos: ' + avisosTxt.length);
    const conf = (await q.locator('.sv-ficha-conflictos').innerText()).replace(/\s+/g, ' ');
    ok(conf.includes('El sistema propone otro valor. Se resuelve al editar.') && conf.includes('Alojamiento') && conf.includes('guardado: En la planta; el sistema propone: Híbrido') && conf.includes('Analista, Gerente'), '(conflictos) lista de solo lectura con aviso: ' + conf);
    ok(await q.locator('.sv-ficha-conflictos button').count() === 0, '(conflictos) sin botones: se resuelven al editar (otra tarea)');
    await q.context().close();

    // ===== error de carga con texto fijo, «Actualizar» sin cargas dobles, fecha sin partir =====
    const er = await abrir('adm');
    await er.route('**/api/projects/' + P1 + '/ficha', (route) => route.fulfill({ status: 500, json: { ok: false, error: 'DETALLE-INTERNO-77' } }));
    await er.goto(s.base + '/#proyecto/' + P1 + '/ficha', { waitUntil: 'domcontentloaded' });
    await er.locator('.sv-aviso--error').waitFor({ timeout: 20000 });
    const txtError = await er.locator('.sv-aviso--error').innerText();
    ok(txtError.includes('No se pudo cargar la ficha') && !txtError.includes('DETALLE-INTERNO-77'), '(error de carga) texto fijo, sin el mensaje del servidor: ' + txtError.replace(/\s+/g, ' '));
    await er.context().close();
    const dd = await abrir('adm');
    let pedidos = 0;
    await dd.route('**/api/projects/' + P1 + '/ficha', async (route) => { pedidos++; await A.esperar(600); await route.continue(); });
    await abrirFicha(dd);
    const pedidosInicio = pedidos;
    const btnAct = dd.locator('.sv-cabecera button', { hasText: 'Actualizar' });
    await btnAct.click(); await btnAct.click(); await btnAct.click();
    await dd.locator('.sv-ficha-hoja').waitFor({ timeout: 20000 });
    await A.esperar(1500);
    ok(pedidos - pedidosInicio === 1, '(actualizar) tres clics seguidos lanzan una sola carga: ' + (pedidos - pedidosInicio));
    const celdaFecha = area(dd, 'documentos').locator('table').nth(1).locator('tbody tr td', { hasText: '01/03/2026' }).first();
    ok(await celdaFecha.evaluate((e) => getComputedStyle(e).whiteSpace === 'nowrap'), '(fecha) la fecha del documento del cliente no se parte');
    await dd.context().close();

    // ===== Firmas caído =====
    s.firmas.modo = 'caido';
    await A.esperar(1500);
    const f = await abrir('adm');
    await abrirFicha(f);
    ok((await ficha(f).innerText()).includes('Sin conexión con Omega: algunos datos pueden estar incompletos'), '(Firmas caído) la ficha abre con el aviso');
    ok((await area(f, 'documentos').innerText()).includes('Sin dato de Omega'), '(Firmas caído) los documentos dicen "Sin dato de Omega", nunca aprobado');
    await f.context().close();
    s.firmas.modo = 'ok';
    await A.esperar(1500);

    // ===== entrada del proyecto, foco y anchos =====
    const e = await abrir('adm');
    await e.goto(s.base + '/#proyectos', { waitUntil: 'domcontentloaded' });
    await e.waitForSelector('table.sv-tabla tbody tr', { timeout: 20000 });
    await e.locator('table.sv-tabla tbody tr', { hasText: 'Planilla de estabilidad' }).first().click();
    await e.waitForFunction((id) => location.hash === '#proyecto/' + id + '/ficha', P1, { timeout: 10000 });
    ok(true, '(entrada) clic en la fila del proyecto: abre en la ficha para el administrador');
    await e.locator('.sv-ficha-hoja').waitFor({ timeout: 20000 });
    ok(await e.evaluate(() => document.activeElement && document.activeElement.tagName === 'H1'), '(foco) el foco inicial queda en el h1');
    ok(await sinDesborde(e), '(1280 px) sin desborde tras entrar desde la lista');
    ok((await e.locator('.sv-nav__item').allInnerTexts()).map((t) => t.trim()).includes('Ficha del sistema'), '(navegación) "Ficha del sistema" figura entre las secciones');
    ok(e.urlsFicha.filter((u) => /\/api\//.test(u)).length === 2 && e.urlsFicha.filter((u) => /\/api\//.test(u)).every((u) => /^GET \/api\/projects\/[0-9a-f-]+\/ficha(\/revisiones)?$/.test(u)), '(red) solo GET a /ficha y /ficha/revisiones, sin parámetros: ' + [...new Set(e.urlsFicha)].join(' ; '));
    ok(e.metodos.length === 0, '(solo lectura) la pantalla no hizo pedidos que modifiquen datos' + (e.metodos.length ? ': ' + e.metodos : ''));
    const guardado = await e.evaluate(() => JSON.stringify([Object.entries(localStorage), Object.entries(sessionStorage)]));
    ok(!/Pilar|Aurora|ficha/i.test(guardado), '(almacenamiento) nada de la ficha en localStorage ni sessionStorage');
    await e.context().close();

    for (const ancho of [390, 1280]) {
      const m = await abrir('adm', ancho);
      await m.goto(s.base + '/#proyectos', { waitUntil: 'domcontentloaded' });
      await m.waitForSelector('table.sv-tabla tbody tr', { timeout: 20000 });
      await m.evaluate((id) => { location.hash = '#proyecto/' + id + '/ficha'; }, P1);
      await m.locator('.sv-ficha-hoja').waitFor({ timeout: 20000 });
      ok(await sinDesborde(m), '(' + ancho + ' px) sin desborde horizontal de la página');
      ok(await m.evaluate(() => document.activeElement && document.activeElement.tagName === 'H1'), '(' + ancho + ' px) el foco inicial queda en el h1');
      await m.context().close();
    }

    // ===== analista, auditor, administrador de otro proyecto y superadministrador =====
    const an = await abrir('ana');
    await an.goto(s.base + '/#proyectos', { waitUntil: 'domcontentloaded' });
    await an.waitForSelector('table.sv-tabla tbody tr', { timeout: 20000 });
    await an.locator('table.sv-tabla tbody tr', { hasText: 'Planilla de estabilidad' }).first().click();
    await an.waitForFunction((id) => location.hash === '#proyecto/' + id + '/ficha', P1, { timeout: 10000 });
    await an.locator('.sv-ficha-hoja').waitFor({ timeout: 20000 });
    ok(await ficha(an).locator('button').count() === 0 && !(await an.locator('#sv-vista').innerText()).match(/Editar|Guardar|Confirmar/), '(analista) ve la ficha, entrando por ella, sin botones de editar');
    ok(await an.locator('.sv-barra-acciones button').count() === 0, '(analista) sin acciones de edición en la barra');
    await an.context().close();

    const au = await abrir('aud');
    await au.goto(s.base + '/#proyecto/' + P1 + '/ficha', { waitUntil: 'domcontentloaded' });
    await au.waitForFunction((id) => location.hash === '#proyecto/' + id + '/reporte', P1, { timeout: 15000 });
    ok(await au.locator('.sv-ficha').count() === 0 && au.urlsFicha.filter((u) => /\/api\//.test(u)).length === 0, '(auditor) cae en su sección (reporte) y no pide la ficha');
    await au.context().close();

    const ob = await abrir('admb');
    await ob.goto(s.base + '/#proyecto/' + P1 + '/ficha', { waitUntil: 'domcontentloaded' });
    await ob.getByText('No existe o no tenés acceso a ese proyecto.').waitFor({ timeout: 15000 });
    ok(await ob.evaluate(() => location.hash) === '#proyectos' && await ob.locator('.sv-ficha').count() === 0, '(otro proyecto) vuelve a la lista con el aviso de acceso');
    await ob.context().close();

    const su = await abrir('sup');
    await abrirFicha(su);
    ok((await su.locator('h1').innerText()) === 'Ficha del sistema', '(superadministrador) puede ver la ficha');
    await su.goto(s.base + '/#proyectos', { waitUntil: 'domcontentloaded' });
    await su.waitForSelector('table.sv-tabla tbody tr', { timeout: 20000 });
    const enlaceSA = su.locator('a.sv-enlace-fila', { hasText: 'Planilla de estabilidad' }).first();
    const hrefSA = await enlaceSA.getAttribute('href');
    ok(/\/accesos$/.test(hrefSA || ''), '(superadministrador) su inicio sigue siendo Accesos: ' + hrefSA);
    await enlaceSA.click();
    await su.waitForFunction((id) => location.hash === '#proyecto/' + id + '/accesos', P1, { timeout: 10000 });
    ok(true, '(superadministrador) al abrir un proyecto entra en Accesos');
    await su.context().close();

    ok(p.errores.length === 0 && p.dialogos.length === 0, '(consola) sin errores de página tras toda la prueba' + (p.errores.length ? ': ' + p.errores : ''));
  } catch (e) {
    ok(false, 'la prueba terminó con una excepción: ' + (e && e.stack || e));
  } finally {
    if (browser) await browser.close().catch(() => {});
    if (s) ok(await s.detener(), 'el servidor de prueba se detuvo');
  }
  if (fallos) { console.log(fallos + ' falla(s)'); process.exit(1); }
  console.log('TODO OK');
})();
