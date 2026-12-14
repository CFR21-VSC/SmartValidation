// Prueba e2e de la propuesta de descripción de Reedi: elegir secciones, guardarlas, ver el costo, pedir la propuesta (doble clic = un solo pedido),
// revisar afirmación por afirmación con su cita, armar, corregir, aceptar y ver el panel destrabado (Gampi) sin recargar.
// Servidor aislado sin autenticación con proveedor SIMULADO (AGENTES_GUION): nunca el proveedor real. PDF fabricado; datos inventados.
// Capturas opcionales: SV_CAPTURAS_REEDI=<carpeta> deja reedi-a6-1.png, -2.png y -3.png.
const fs = require('fs'), path = require('path'), os = require('os');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');
const P = require('./_pdf-prueba.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;
const hasta = async (f, ms = 30000, paso = 200) => { const t = Date.now(); while (Date.now() - t < ms) { const v = await f(); if (v) return v; await esperar(paso); } return null; };
const CANARIO = 'CANARIO-PDF-7742';
const CLAVE_PANEL = 'smartValidation.agentsPanel.collapsed';
const CAPTURAS = process.env.SV_CAPTURAS_REEDI || '';
const IMG = '<img src=x onerror=window.__xss=1>';
const MOTIVO = 'Alta del manual del proveedor.';

// Manual de 14 páginas: 5 = descripción general, 7 = usuarios y roles, 8 = interfaces. La página 5 trae una etiqueta HTML como texto.
function pdfManual() {
  const enc = { texto: 'LIMS Aurora - Manual', tam: 9, y: 765 };
  const pag = (titulo, cuerpo) => { const l = [{ ...enc }]; let y = 720; if (titulo) { l.push({ texto: titulo, tam: 16, y }); y -= 36; } for (const c of cuerpo) { l.push({ texto: c, tam: 10, y }); y -= 16; } return l; };
  const relleno = ['Este apartado reune datos de referencia sin relacion con los capitulos anteriores.', 'Los valores indicados son ejemplos inventados para la prueba automatica del lector.', 'Cada renglon repite informacion neutra con el unico fin de ocupar espacio en la hoja.'];
  const ps = [[{ ...enc }, { texto: 'Manual de usuario LIMS Aurora', tam: 20, y: 600 }, { texto: 'Versión 4.2', tam: 10, y: 560 }],
    pag('Historial de versiones', ['Versión 4.2 - corrección de errores menores en informes.', 'Versión 4.1 - mejoras de rendimiento en la búsqueda.', 'Versión 4.0 - primera edición del manual.']),
    pag('Índice', ['1 Descripción general ..... 5', '2 Requisitos de instalación ..... 6', '3 Usuarios y roles ..... 7', '4 Interfaces con otros sistemas ..... 8', '5 Pruebas de aceptación ..... 9', '6 Anexo ..... 10', 'Glosario ..... 14', 'Bibliografía ..... 14']),
    pag('Aviso legal', ['Este manual es propiedad de su editor y se entrega junto con el producto para uso interno de quien lo adquiere.', 'Queda prohibida su reproducción total o parcial sin autorización escrita previa del titular de los derechos.', 'El editor no asume responsabilidad por el uso indebido del producto ni por la interpretación de este documento.', 'Las marcas mencionadas pertenecen a sus respectivos titulares y se nombran solo con fines de identificación.']),
    pag('1 Descripción general', ['El sistema gestiona muestras, ensayos y resultados de un laboratorio de control de calidad.', 'Permite registrar cada muestra desde su recepción hasta la emisión del informe final.', 'Nota: ' + IMG + ' aviso de prueba del manual.', 'Referencia interna: ' + CANARIO + '.']),
    pag('2 Requisitos de instalación', ['El servidor necesita un equipo con memoria suficiente y espacio libre en disco.', 'Los puestos de trabajo usan un navegador actualizado y una resolución mínima de pantalla.']),
    pag('3 Usuarios y roles', ['Existen los roles analista, revisor y administrador, cada uno con permisos distintos.', 'Cada usuario accede con una cuenta personal e intransferible.', 'El administrador crea las cuentas y asigna los roles de cada persona del laboratorio.', 'Los permisos de cada rol se revisan una vez al año con el responsable de calidad.']),
    pag('4 Interfaces con otros sistemas', ['El sistema intercambia datos con instrumentos y con el sistema de gestión mediante archivos.', 'Cada intercambio queda registrado con fecha, hora y responsable.']),
    pag('5 Pruebas de aceptación', ['Antes de la puesta en marcha se ejecuta un conjunto de pruebas acordadas con el usuario.', 'Los resultados se archivan junto con el informe de la instalación.'])];
  for (let i = 0; i < 5; i++) ps.push(pag(i === 0 ? '6 Anexo' : null, relleno));
  return P.armarPdf({ paginas: ps });
}

const AFIRMACIONES = [
  { apartado: 'que_hace', texto: 'El sistema LIMS Aurora gestiona las muestras, los ensayos y los resultados de un laboratorio de control de calidad del Laboratorio Ejemplo.', pagina: 5, cita: 'gestiona muestras, ensayos y resultados de un laboratorio' },
  { apartado: 'como_se_usa', texto: 'Cada persona usuaria ingresa con una cuenta personal y tiene el rol de analista, revisor o administrador según la tarea que le toca.', pagina: 7, cita: 'Existen los roles analista, revisor y administrador' },
  { apartado: 'que_hace', texto: IMG + ' registra cada muestra desde la recepción hasta el informe final, según dice una nota del manual.', pagina: 5, cita: 'Nota: ' + IMG + ' aviso de prueba' },
  { apartado: 'si_falla', texto: 'Cada intercambio de archivos con otros sistemas queda registrado con la fecha, la hora y la persona responsable.', pagina: 8, cita: 'Cada intercambio queda registrado con fecha, hora y responsable' }
];

const consultar = (dbPath, sql) => execFileSync(A.PY, ['-I', '-c', 'import sqlite3, sys; c = sqlite3.connect(sys.argv[1]); print(c.execute(sys.argv[2]).fetchone()[0])', dbPath, sql]).toString().trim();
const volcado = (dbPath, aguja) => execFileSync(A.PY, ['-I', '-c', [
  'import sqlite3, sys', 'c = sqlite3.connect(sys.argv[1]); a = sys.argv[2]; n = 0',
  "for (t,) in c.execute(\"select name from sqlite_master where type='table'\").fetchall():",
  '    for fila in c.execute(\'select * from "%s"\' % t).fetchall():',
  '        for v in fila:', '            if v is not None and a in (v.decode("latin1") if isinstance(v, bytes) else str(v)): n += 1',
  'print(n)'].join('\n'), dbPath, aguja]).toString().trim();

(async () => {
  ok(A.archivosLimpios(['js/lector-manual.js', 'js/agents-panel.js']).length === 0, 'js/lector-manual.js y js/agents-panel.js sin innerHTML, estilos en línea, manejadores ni colores literales');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_propuesta_'));
  const guion = path.join(tmp, 'guion.json');
  fs.writeFileSync(guion, JSON.stringify([{ afirmaciones: AFIRMACIONES, alertas: [] }]), 'utf8');
  const s = await A.arrancar({ auth: false, env: { AGENTES_HABILITADOS: '1', LECTOR_HABILITADO: '1', AGENTES_GUION: guion, ANTHROPIC_API_KEY: '', LECTOR_REDUCIR_POR_MIN: '1000', LECTOR_IA_POR_MIN: '1000', AI_DAILY_LIMIT_PER_USER: '10000', AI_DAILY_LIMIT: '10000', AI_MONTHLY_LIMIT: '100000' } });
  let browser;
  try {
    ok(true, 'servidor aislado arriba en ' + s.port);
    browser = await A.chromium.launch();
    const errores = [], consola = [], pedidos = [], respuestas = [];
    const abrirPagina = async () => {
      const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
      const p = await ctx.newPage();
      p.on('pageerror', (e) => errores.push(String(e)));
      p.on('console', (m) => { consola.push(m.type() + ': ' + m.text()); if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) errores.push('consola: ' + m.text()); });
      p.on('request', (r) => pedidos.push({ m: r.method(), u: r.url() }));
      p.on('response', (r) => respuestas.push({ m: r.request().method(), u: r.url(), st: r.status() }));
      await p.goto(s.base + '/index.html', { waitUntil: 'domcontentloaded' });
      await p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects && window.LectorManual, null, { timeout: 30000 });
      return p;
    };
    const txt = (p, sel) => p.evaluate((q) => { const e = document.querySelector(q); return e ? e.textContent.trim() : null; }, sel);
    const api = (m, ruta, cuerpo) => fetch(s.base + '/api/projects/' + ruta, { method: m, headers: { 'Content-Type': 'application/json' }, body: cuerpo ? JSON.stringify(cuerpo) : undefined }).then((r) => r.json());
    const crearProyecto = async (nombre) => {
      const sem = await abrirPagina();
      await esperar(2500);
      await sem.evaluate((n) => window.ValidationSuite.projects.createNew({ name: n }).catch(() => {}), nombre);
      await esperar(3500); await sem.waitForLoadState('domcontentloaded');
      const pid = await hasta(() => sem.evaluate(() => window.ValidationSuite.projects.getActiveId()));
      await sem.context().close();
      return pid;
    };
    const prepararCaptura = async (p) => {
      await hasta(() => p.evaluate(() => { const e = document.getElementById('splashScreen'); return !e || getComputedStyle(e).display === 'none' || getComputedStyle(e).visibility === 'hidden' || e.classList.contains('splash-removed'); }), 20000);
      await p.evaluate(() => { const n = document.getElementById('notificationContainer'); if (n) n.replaceChildren(); });
      await esperar(600);
    };
    const capturar = async (p, nombre) => { if (CAPTURAS) { await prepararCaptura(p); await p.screenshot({ path: path.join(CAPTURAS, nombre) }); } };
    const abrirProyectoEnPanel = async (pid) => {
      const p = await abrirPagina();
      await p.evaluate(([k, pid]) => { localStorage.setItem(k, '0'); localStorage.setItem('vscActiveProjectId', pid); }, [CLAVE_PANEL, pid]);
      await p.reload({ waitUntil: 'domcontentloaded' });
      await p.waitForFunction(() => window.LectorManual, null, { timeout: 30000 });
      await hasta(() => p.locator('#agentsPanelBody .ap-bloque').count(), 30000);
      await hasta(() => txt(p, '[data-agente="clasificador-gamp"] .ap-estado-corto'), 15000);
      await esperar(1500);
      return p;
    };
    const cargarManual = async (p, codigo) => {
      await p.click('.lm-nuevo');
      await p.setInputFiles('#lmArchivo', { name: 'manual-aurora.pdf', mimeType: 'application/pdf', buffer: pdfManual() });
      await p.fill('#lmCodigo', codigo); await p.fill('#lmTitulo2', 'Manual de usuario'); await p.fill('#lmVersion', '4.2'); await p.fill('#lmMotivo', MOTIVO);
      await p.setChecked('#lmAutorizo', true);
      await p.click('.lm-enviar');
      return !!(await hasta(() => p.locator('.lm-contador').count(), 90000));
    };
    const propuestaHasta = async (p) => { await p.click('.lm-proponer'); return !!(await hasta(() => p.locator('.lm-afirmacion').count(), 60000)); };
    const proponerPosts = () => pedidos.filter((q) => q.m === 'POST' && /\/proponer-descripcion$/.test(new URL(q.u).pathname));

    // ── Proyecto 1: recorrido completo ─────────────────────────────────
    const PID = await crearProyecto('Planilla de lotes');
    ok(!!PID, 'proyecto creado');
    let p = await abrirProyectoEnPanel(PID);

    const ids = await p.evaluate(() => Array.from(document.querySelectorAll('#agentsPanelBody .ap-bloque')).map((b) => b.getAttribute('data-agente')));
    ok(JSON.stringify(ids) === JSON.stringify(['lector', 'clasificador-gamp']), 'panel sin descripción: Reedi antes que Gampi (' + ids.join(', ') + ')');
    ok(await txt(p, '[data-agente="clasificador-gamp"] .ap-estado-corto') === 'Falta la descripción', 'Gampi: «Falta la descripción»');
    await p.click('[data-agente="clasificador-gamp"] .ap-bloque-cab');
    ok(await txt(p, '.ap-btn-proponer') === 'Proponer desde un manual', 'la tarjeta «Falta la descripción» ofrece «Proponer desde un manual»');
    await p.click('.ap-btn-proponer');
    await p.waitForSelector('.lm-dialogo');
    await hasta(() => p.locator('.lm-nuevo').count());
    ok(/Elegí el manual del que Reedi va a proponer la descripción del sistema/.test(await txt(p, '.lm-objetivo') || ''), 'el diálogo abre con el aviso del objetivo «descripción»');

    ok(await cargarManual(p, 'MAN-LIMS'), 'cargado el manual: aparece la pantalla de secciones');
    let pantalla = await txt(p, '.lm-dialogo');
    ok(/Proponer la descripción cuesta ≈ USD \d+,\d{2} · saldo del proyecto USD 5,00 de 5/.test(pantalla), 'costo estimado y saldo del proyecto (' + (await txt(p, '.lm-costo')) + ')');
    ok(await p.locator('.lm-guardar-sel').count() === 1 && await p.locator('.lm-proponer').isEnabled(), 'están «Guardar selección» y «Proponer la descripción» habilitado');
    ok(!/próxima etapa/.test(pantalla), 'ya no dice que la lectura llega en la próxima etapa');
    await capturar(p, 'reedi-a6-1.png');

    // Guardar la selección (sin «Pruebas de aceptación») y recuperarla al volver.
    const filaPrueba = p.locator('.lm-secciones-van .lm-seccion', { hasText: 'Pruebas de aceptación' });
    await filaPrueba.locator('.lm-sec-casilla').uncheck();
    const rGuardar = p.waitForResponse((r) => r.request().method() === 'POST' && /\/seleccion$/.test(new URL(r.url()).pathname));
    await p.click('.lm-guardar-sel');
    ok((await rGuardar).status() === 200, 'Guardar selección: el servidor contesta 200');
    await p.click('.lm-volver'); await hasta(() => p.locator('.lm-doc').count());
    ok(await p.locator('.lm-ver-propuesta').count() === 0, 'sin propuesta previa no hay «Ver la última propuesta»');
    const [selector] = await Promise.all([p.waitForEvent('filechooser'), p.click('.lm-elegir')]);
    await selector.setFiles({ name: 'manual-aurora.pdf', mimeType: 'application/pdf', buffer: pdfManual() });
    ok(!!(await hasta(() => p.locator('.lm-contador').count(), 60000)), 'elegir de nuevo: vuelve la pantalla de secciones');
    ok(await p.locator('.lm-secciones-van .lm-seccion', { hasText: 'Pruebas de aceptación' }).count() === 1 && await p.locator('.lm-secciones-van .lm-seccion', { hasText: 'Pruebas de aceptación' }).locator('.lm-sec-casilla').isChecked() === false, 'la selección guardada vuelve preseleccionada (sin «Pruebas de aceptación»)');

    // Doble clic en «Proponer»: un solo pedido y un solo llamado al modelo.
    const antes = proponerPosts().length;
    await p.dblclick('.lm-proponer');
    ok(!!(await hasta(() => p.locator('.lm-afirmacion').count(), 60000)), 'aparece la propuesta');
    ok(proponerPosts().length === antes + 1, 'doble clic: exactamente un POST proponer-descripcion');
    ok(consultar(s.dbPath, 'select count(*) from agent_runs') === '1', 'doble clic: una sola corrida del modelo en la base');

    // La propuesta.
    pantalla = await txt(p, '.lm-dialogo');
    ok(/^.*Según el texto del manual cargado por \S.* el \d{2}\/\d{2}\/\d{4} \d{2}:\d{2} \(texto recibido del navegador; el servidor no vio el PDF\)\./s.test(pantalla) && !/verificado/.test(pantalla), 'rótulo obligatorio sobre lo que sale del manual y nunca «verificado»');
    ok(await p.locator('.lm-af-casilla').count() === 4 && await p.locator('.lm-af-casilla:checked').count() === 0, 'cuatro afirmaciones, todas sin marcar');
    ok(!/marcar todas|seleccionar todas/i.test(pantalla), 'no hay «marcar todas»');
    const af1 = await p.locator('.lm-afirmacion[data-id="A-01"]').innerText();
    ok(/gestiona las muestras/.test(af1) && /p\. 5/.test(af1) && /«gestiona muestras, ensayos y resultados de un laboratorio»/.test(af1), 'cada afirmación lleva su página y su cita entre comillas, al lado');
    ok(await txt(p, '[data-apartado="si_falla"] .lm-si-falla-nota') === 'El impacto de una falla en el proceso GxP lo escribís vos: el manual no lo sabe.', 'en «Si falla», la nota del impacto GxP');
    ok(await p.locator('.lm-dialogo img').count() === 0 && await p.evaluate(() => window.__xss === undefined), 'foco 1: la etiqueta del manual se ve como texto, sin imagen ni ejecución');
    ok((await p.locator('.lm-afirmacion[data-id="A-03"]').innerText()).includes(IMG) && (await p.locator('.lm-afirmacion[data-id="A-03"] .lm-af-cita').innerText()).includes(IMG), 'foco 1: la afirmación y la cita con <img …> aparecen literales');
    ok(await p.locator('.lm-armar').isDisabled(), '«Armar la descripción con las marcadas» deshabilitado sin marcas');
    await capturar(p, 'reedi-a6-2.png');

    await p.check('.lm-af-casilla[data-id="A-01"]');
    await p.check('.lm-af-casilla[data-id="A-02"]');
    await p.click('.lm-armar');
    await p.waitForSelector('.lm-desc-area');
    const armado = await p.inputValue('.lm-desc-area');
    ok(armado.startsWith('Qué hace: El sistema LIMS Aurora gestiona') && armado.includes('(MAN-LIMS, p. 5).') && armado.includes('\n\nCómo se usa: Cada persona usuaria') && armado.includes('(MAN-LIMS, p. 7).') && !armado.includes(IMG), 'la descripción armada solo trae lo marcado, con código y página');
    ok(/\d+ caracteres \(máximo 8000\)/.test(await txt(p, '.lm-desc-contador') || '') && await p.locator('.lm-reemplazar').count() === 0, 'contador 200/8000 y sin casilla de reemplazo (el proyecto no tenía descripción)');
    // Cambiar las marcadas después de armar obliga a armar de nuevo.
    await p.check('.lm-af-casilla[data-id="A-04"]');
    ok(await p.locator('.lm-desactualizada').isVisible() && await p.locator('.lm-guardar-desc').isDisabled(), 'cambiar las marcadas tras armar: aviso y guardar deshabilitado');
    await p.uncheck('.lm-af-casilla[data-id="A-04"]');
    await p.click('.lm-armar');
    ok(await p.inputValue('.lm-desc-area') === armado && await p.locator('.lm-guardar-desc').isEnabled(), 'armar de nuevo restaura el texto y habilita guardar');
    await p.fill('.lm-desc-area', armado + ' Si el sistema falla, la persona de calidad decide el impacto en el proceso.');
    await p.click('.lm-guardar-desc');
    ok(await hasta(async () => (await p.locator('.lm-velo').count()) === 0, 30000), 'aceptada: el diálogo se cierra');

    // Gampi destrabado sin recargar.
    ok(!!(await hasta(async () => await txt(p, '[data-agente="clasificador-gamp"] .ap-estado-corto') === 'Falta el consentimiento', 20000)), 'sin recargar: Gampi pasa de «Falta la descripción» a «Falta el consentimiento»');
    ok(/^Propuesta por Reedi desde MAN-LIMS \(p\. 5, 7\) y corregida y aceptada por \S+ el \d{2}\/\d{2}\/\d{4}\.$/.test(await txt(p, '.ap-card-consentimiento .ap-origen') || ''), 'el panel muestra el origen: «Propuesta por Reedi desde MAN-LIMS (p. 5, 7) y corregida y aceptada por …» (' + (await txt(p, '.ap-card-consentimiento .ap-origen')) + ')');
    ok(await p.locator('.ap-corridas').count() === 0, 'la lectura de Reedi no aparece en «Corridas anteriores» de Gampi');
    const est = await api('GET', PID + '/agentes/estado');
    ok(est.descripcion.chars >= 200 && est.descripcion.origen && est.descripcion.origen.tipo === 'documento_editado' && est.descripcion.origen.codigo === 'MAN-LIMS', 'el servidor guardó la descripción con su origen');
    ok(/^Cargá el manual del proveedor y elegí qué secciones leer\.$/.test(await txt(p, '[data-agente="lector"] .ap-lector-texto') || ''), 'Reedi ya no ofrece proponer: el texto pasa a «Cargá el manual…»');
    if (await p.getAttribute('[data-agente="clasificador-gamp"] .ap-bloque-cab', 'aria-expanded') !== 'true') await p.click('[data-agente="clasificador-gamp"] .ap-bloque-cab');
    await capturar(p, 'reedi-a6-3.png');

    // «Ver la última propuesta»: sin pedir el PDF, con las afirmaciones otra vez sin marcar.
    await p.click('[data-agente="lector"] .ap-bloque-cab');
    await p.click('[data-agente="lector"] .ap-btn-lector');
    await p.waitForSelector('.lm-dialogo'); await hasta(() => p.locator('.lm-doc').count());
    const antesLectura = pedidos.length;
    await p.click('.lm-ver-propuesta');
    ok(!!(await hasta(() => p.locator('.lm-afirmacion').count(), 30000)), '«Ver la última propuesta» abre la propuesta');
    const nuevos = pedidos.slice(antesLectura).filter((q) => /\/api\/projects\//.test(q.u));
    ok(nuevos.some((q) => q.m === 'GET' && /\/lector\/lecturas\/[0-9a-f]+$/.test(new URL(q.u).pathname)) && !nuevos.some((q) => /\/reducir$|\/proponer-descripcion$/.test(new URL(q.u).pathname)), 'sin pedir el PDF ni volver a proponer: un GET de la lectura');
    ok(await p.locator('.lm-af-casilla:checked').count() === 0 && await p.locator('.lm-reutilizada').count() === 0, 'la propuesta releída vuelve con las afirmaciones sin marcar');
    // Con descripción ya cargada, aceptar pide confirmar el reemplazo.
    await p.check('.lm-af-casilla[data-id="A-01"]');
    await p.click('.lm-armar');
    await p.waitForSelector('.lm-desc-area');
    await p.fill('.lm-desc-area', (await p.inputValue('.lm-desc-area')).padEnd(220, ' x'));
    ok(await p.locator('.lm-reemplazar').count() === 1 && await p.locator('.lm-guardar-desc').isDisabled(), 'con descripción previa: casilla «Reemplazar la descripción actual» y guardar deshabilitado hasta tildarla');
    await p.click('.lm-cerrar');

    // ── Proyecto 2: la descripción cambia mientras se revisa (foco 4) ──
    const PID2 = await crearProyecto('Planilla de estabilidad');
    ok(!!PID2 && PID2 !== PID, 'segundo proyecto creado');
    await p.close(); await p.context().close();
    p = await abrirProyectoEnPanel(PID2);
    await p.click('[data-agente="lector"] .ap-bloque-cab');
    await p.click('[data-agente="lector"] .ap-btn-lector');
    await p.waitForSelector('.lm-dialogo'); await hasta(() => p.locator('.lm-nuevo').count());
    ok(await cargarManual(p, 'MAN-LIMS'), 'proyecto 2: manual cargado');
    ok(await propuestaHasta(p), 'proyecto 2: propuesta a la vista');
    await p.check('.lm-af-casilla[data-id="A-01"]'); await p.check('.lm-af-casilla[data-id="A-02"]');
    await p.click('.lm-armar'); await p.waitForSelector('.lm-desc-area');
    const ajena = 'Descripción escrita por otra persona mientras se revisaba la propuesta. '.repeat(4);
    const put = await api('PUT', PID2 + '/descripcion', { descripcion_sistema: ajena });
    ok(put.ok !== false, 'otra persona guarda la descripción por la API mientras se revisa');
    const antesSha = (await api('GET', PID2 + '/agentes/estado')).descripcion.sha256;
    await p.click('.lm-guardar-desc');
    ok(!!(await hasta(() => p.locator('.lm-aviso-guardar:not([hidden])').count(), 20000)), 'aparece un aviso al guardar');
    ok(/Alguien cambió la descripción del proyecto mientras revisabas la propuesta\. No se guardó nada\./.test(await txt(p, '.lm-aviso-guardar') || ''), 'foco 4: aviso de descripción cambiada («No se guardó nada»)');
    const despues = (await api('GET', PID2 + '/agentes/estado')).descripcion;
    ok(despues.sha256 === antesSha && (despues.origen === null || despues.origen.tipo === 'editado'), 'foco 4: la descripción de la base no cambió');
    await p.click('.lm-cerrar');

    // ── Privacidad ──
    const urls = pedidos.map((q) => q.u).join('\n');
    ok(!urls.includes(CANARIO) && !urls.includes('Qu%C3%A9%20hace') && !urls.includes('gestiona'), 'el canario y el texto de las afirmaciones no están en ninguna URL pedida');
    ok(!(await p.evaluate((c) => { let hit = false; for (const st of [localStorage, sessionStorage]) for (let i = 0; i < st.length; i++) { const k = st.key(i); if (k.includes(c) || String(st.getItem(k)).includes(c) || String(st.getItem(k)).includes('gestiona')) hit = true; } return hit; }, CANARIO)), 'nada del manual en localStorage ni sessionStorage');
    ok(!consola.some((l) => l.includes(CANARIO) || /gestiona|Existen los roles/.test(l)), 'nada del manual en la consola');
    const log = fs.readFileSync(path.join(s.tmp, 'server.log'), 'utf8');
    ok(!log.includes(CANARIO) && !/Existen los roles/.test(log), 'nada del manual en el log del servidor');
    ok(volcado(s.dbPath, CANARIO) === '0', 'el canario no está en la base (volcada tabla por tabla)');
    ok(volcado(s.dbPath, 'MAN-LIMS') !== '0', 'control positivo del volcado: el código del manual sí está en la base');
    ok(respuestas.filter((r) => /\/api\/projects\//.test(r.u) && r.st >= 500).length === 0, 'ninguna respuesta 5xx del servidor');
    ok(errores.length === 0, 'sin errores de página ni de consola' + (errores.length ? ' ' + JSON.stringify(errores) : ''));
  } catch (e) {
    ok(false, 'excepción: ' + (e && e.stack || e));
  } finally {
    if (browser) await browser.close();
    const cerrado = await s.detener();
    ok(cerrado, 'servidor de prueba cerrado');
  }
  console.log(fallos ? '\n' + fallos + ' FALLA(S)' : '\nTodo OK');
  process.exit(fallos ? 1 : 0);
})();
