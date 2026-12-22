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

const textoDeEstado = (r) => r.descripcion;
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
  let browser, s2 = null, s3 = null;
  try {
    ok(true, 'servidor aislado arriba en ' + s.port);
    browser = await A.chromium.launch();
    const errores = [], consola = [], pedidos = [], respuestas = [];
    let cur = s;                                   // servidor con el que hablan los ayudantes (el segundo bloque usa otro)
    const abrirPagina = async () => {
      const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
      const p = await ctx.newPage();
      p.on('pageerror', (e) => errores.push(String(e)));
      p.on('console', (m) => { consola.push(m.type() + ': ' + m.text()); if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) errores.push('consola: ' + m.text()); });
      p.on('request', (r) => pedidos.push({ m: r.method(), u: r.url() }));
      p.on('response', (r) => respuestas.push({ m: r.request().method(), u: r.url(), st: r.status() }));
      await p.goto(cur.base + '/index.html', { waitUntil: 'domcontentloaded' });
      await p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects && window.LectorManual, null, { timeout: 30000 });
      return p;
    };
    const txt = (p, sel) => p.evaluate((q) => { const e = document.querySelector(q); return e ? e.textContent.trim() : null; }, sel);
    const api = (m, ruta, cuerpo) => fetch(cur.base + '/api/projects/' + ruta, { method: m, headers: { 'Content-Type': 'application/json' }, body: cuerpo ? JSON.stringify(cuerpo) : undefined }).then((r) => r.json());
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
    const cargarManual = async (p, codigo, titulo) => {
      await p.click('.lm-nuevo');
      await p.setInputFiles('#lmArchivo', { name: 'manual-aurora.pdf', mimeType: 'application/pdf', buffer: pdfManual() });
      await p.fill('#lmCodigo', codigo); await p.fill('#lmTitulo2', titulo || 'Manual de usuario'); await p.fill('#lmVersion', '4.2'); await p.fill('#lmMotivo', MOTIVO);
      await p.setChecked('#lmAutorizo', true);
      await p.click('.lm-enviar');
      return !!(await hasta(() => p.locator('.lm-contador').count(), 90000));
    };
    const propuestaHasta = async (p) => { await p.click('.lm-proponer'); return !!(await hasta(() => p.locator('.lm-afirmacion').count(), 60000)); };
    let simulados503 = 0;                          // los 503 que fabrica una ruta de la prueba (no del servidor)
    const proponerPosts = () => pedidos.filter((q) => q.m === 'POST' && /\/proponer-descripcion$/.test(new URL(q.u).pathname));

    // ── Proyecto 1: recorrido completo ─────────────────────────────────
    const PID = await crearProyecto('Planilla de lotes');
    ok(!!PID, 'proyecto creado');
    // Reedi solo lee con el consentimiento vigente del proyecto (exigido desde 445ee55): se da por la ruta de siempre, con la version que informa el servidor.
    const estadoAg = await api('GET', PID + '/agentes/estado');
    ok((await api('POST', PID + '/agentes/consentimiento', { version: estadoAg.consentimiento.version_actual })).ok === true, 'el proyecto da el consentimiento vigente para que Reedi pueda proponer');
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
    const docsLista = (await api('GET', PID + '/lector/documentos')).documentos;
    ok(typeof docsLista[0].estimado_usd === 'number' && typeof docsLista[0].techo_usd === 'number' && (await txt(p, '.lm-costo')).includes('≈ USD ' + docsLista[0].estimado_usd.toFixed(2).replace('.', ',') + ' ·'), 'tras guardar, el estimado mostrado es el del servidor (' + docsLista[0].estimado_usd + ')');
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
    ok(await p.evaluate(() => document.activeElement && document.activeElement.classList.contains('lm-titulo-prop')), 'a11y: al aparecer la propuesta el foco va a su encabezado');
    ok(await p.evaluate(() => Array.from(document.querySelectorAll('.lm-af-casilla')).every((c) => { const d = document.getElementById(c.getAttribute('aria-describedby')); return !!d && /p\. \d+/.test(d.textContent) && d.textContent.includes('«'); })), 'a11y: cada casilla describe su página y su cita (aria-describedby)');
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
    ok(await p.evaluate(() => document.activeElement && document.activeElement.id === 'lmDescripcion'), 'a11y: al aparecer el texto armado el foco va al área de texto');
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
    // Respuesta demorada: con el guardado en vuelo no se puede volver ni cerrar, y el resultado se atiende igual.
    await p.route('**/aceptar-descripcion', async (ruta) => { await esperar(2500); await ruta.continue(); });
    // La persona retira el consentimiento antes de aceptar: aceptar la descripcion no envia nada al proveedor, y Gampi vuelve a pedirlo.
    ok((await api('DELETE', PID + '/agentes/consentimiento')).ok === true, 'la persona retira el consentimiento antes de aceptar la descripcion');
    await p.click('.lm-guardar-desc');
    ok(await p.locator('.lm-cerrar').isDisabled() && await p.locator('.lm-volver-prop').isDisabled(), 'guardado en vuelo: «Cerrar» y «Volver» deshabilitados');
    await p.keyboard.press('Escape');
    ok(await p.locator('.lm-velo').count() === 1, 'guardado en vuelo: Escape no cierra el diálogo');
    ok(await hasta(async () => (await p.locator('.lm-velo').count()) === 0, 30000), 'aceptada: el diálogo se cierra');
    await p.unroute('**/aceptar-descripcion');

    // Gampi destrabado sin recargar.
    ok(!!(await hasta(() => p.evaluate(() => document.activeElement && document.activeElement.matches('[data-agente="clasificador-gamp"] .ap-bloque-cab')), 10000)), 'a11y: tras aceptar el foco queda en el encabezado del bloque de Gampi (existe tras el refresco)');
    ok(!!(await hasta(async () => await txt(p, '[data-agente="clasificador-gamp"] .ap-estado-corto') === 'Falta el consentimiento', 20000)), 'sin recargar: Gampi pasa de «Falta la descripción» a «Falta el consentimiento»');
    ok(/^Propuesta por Reedi desde MAN-LIMS \(p\. 5, 7\) y corregida y aceptada por \S+ el \d{2}\/\d{2}\/\d{4}\.$/.test(await txt(p, '.ap-card-consentimiento .ap-origen') || ''), 'el panel muestra el origen: «Propuesta por Reedi desde MAN-LIMS (p. 5, 7) y corregida y aceptada por …» (' + (await txt(p, '.ap-card-consentimiento .ap-origen')) + ')');
    ok(await p.locator('.ap-corridas').count() === 0, 'la lectura de Reedi no aparece en «Corridas anteriores» de Gampi');
    const est = await api('GET', PID + '/agentes/estado');
    ok(est.descripcion.chars >= 200 && est.descripcion.origen && est.descripcion.origen.tipo === 'documento_editado' && est.descripcion.origen.codigo === 'MAN-LIMS', 'el servidor guardó la descripción con su origen');
    ok(/^Cargá el manual del proveedor y elegí qué secciones leer\.$/.test(await txt(p, '[data-agente="lector"] .ap-lector-texto') || ''), 'Reedi ya no ofrece proponer: el texto pasa a «Cargá el manual…»');
    // Editada a mano sobre la propuesta: el origen nuevo con `previo` (el código se resuelve con los manuales cargados).
    await api('PUT', PID + '/descripcion', { descripcion_sistema: textoDeEstado(await api('GET', PID + '/descripcion')) + ' Ajuste manual hecho por la persona de calidad.' });
    await p.evaluate(() => window.AgentsPanel.refresh());
    ok(!!(await hasta(async () => /^Editada a mano por \S+ sobre la propuesta de Reedi desde MAN-LIMS \(p\. 5, 7\) el \d{2}\/\d{2}\/\d{4}\.$/.test(await txt(p, '.ap-card-consentimiento .ap-origen') || ''), 15000)), 'origen con previo: «Editada a mano por … sobre la propuesta de Reedi desde MAN-LIMS (p. 5, 7)» (' + (await txt(p, '.ap-card-consentimiento .ap-origen')) + ')');
    if (await p.getAttribute('[data-agente="clasificador-gamp"] .ap-bloque-cab', 'aria-expanded') !== 'true') await p.click('[data-agente="clasificador-gamp"] .ap-bloque-cab');
    await capturar(p, 'reedi-a6-3.png');

    // Corridas: una de Gampi seguida de una de Reedi (la de Reedi es la más nueva). Gampi puede decidir y su historial no la muestra.
    const textoActual = (await api('GET', PID + '/descripcion')).descripcion;
    const sembrar = (agente) => execFileSync(A.PY, ['-I', path.join(__dirname, '_sembrar_corrida.py'), s.dbPath, PID, agente, 'dev'], { input: Buffer.from(textoActual, 'utf8') }).toString().trim();
    sembrar('clasificador_gamp'); await esperar(50); sembrar('lector_descripcion');
    await p.click('.ap-card-consentimiento .ap-btn-primario');
    ok(!!(await hasta(() => p.locator('.ap-btn-aceptar:not([disabled])').count(), 20000)), 'con una corrida de Reedi más nueva, Gampi igual puede decidir su corrida («Aceptar» disponible)');
    ok(/\(1\)/.test(await txt(p, '.ap-corridas summary') || ''), 'el historial de Gampi cuenta solo su corrida (' + (await txt(p, '.ap-corridas summary')) + ')');
    const filtradas = (await api('GET', PID + '/agentes/corridas?agente=clasificador_gamp')).corridas;
    ok(filtradas.length === 1 && filtradas[0].agente === 'clasificador_gamp' && (await api('GET', PID + '/agentes/corridas')).corridas.length === 3, 'la ruta filtra por agente (1 de Gampi; 3 en total)');
    ok(pedidos.some((q) => /\/agentes\/corridas\?agente=clasificador_gamp$/.test(q.u)), 'el panel pide las corridas con agente=clasificador_gamp');

    // Estados cortos de Gampi a 320 px: ninguno se parte dentro de una palabra ni tapa el nombre.
    const medidas = await p.evaluate(() => {
      const cab = document.querySelector('[data-agente="clasificador-gamp"] .ap-bloque-cab'), est = cab.querySelector('.ap-estado-corto'), textos = cab.querySelector('.ap-textos');
      const original = est.textContent;
      const salida = { ancho: Math.round(document.getElementById('agentsPanel').getBoundingClientRect().width), filas: [] };
      for (const t of ['Falta la descripción', 'Falta el consentimiento', 'Requiere revisión humana', 'Categoría propuesta: 5', 'No se pudo clasificar', 'Lista para clasificar']) {
        est.textContent = t;
        const nodo = est.firstChild, partidas = [];
        for (const m of t.matchAll(/\S+/g)) { const r = document.createRange(); r.setStart(nodo, m.index); r.setEnd(nodo, m.index + m[0].length); if (r.getClientRects().length > 1) partidas.push(m[0]); }
        const a = est.getBoundingClientRect(), b = textos.getBoundingClientRect();
        salida.filas.push({ t, partidas, solapa: a.left < b.right - 1, desborda: est.scrollWidth > est.clientWidth + 1 });
      }
      est.textContent = original;
      return salida;
    });
    ok(medidas.ancho === 320, 'el panel abierto mide 320 px (' + medidas.ancho + ')');
    ok(medidas.filas.every((f) => f.partidas.length === 0 && !f.desborda), 'ningún estado corto se parte dentro de una palabra ni desborda: ' + medidas.filas.map((f) => f.t + (f.partidas.length ? ' [PARTIDA: ' + f.partidas.join(',') + ']' : '')).join(' | '));
    ok(medidas.filas.every((f) => !f.solapa), 'ningún estado corto se superpone con el nombre del agente');
    if (CAPTURAS) { await prepararCaptura(p); await p.locator('#agentsPanel').screenshot({ path: path.join(CAPTURAS, 'reedi-a6-estados.png') }); }

    // «Ver la última propuesta»: sin pedir el PDF, con las afirmaciones otra vez sin marcar.
    // Una lectura fallida más nueva (simulada en la lista) no esconde «Ver la última propuesta» (ultima_lista).
    await p.route('**/api/projects/*/lector/documentos', async (ruta) => {
      if (ruta.request().method() !== 'GET') return ruta.fallback();
      const resp = await ruta.fetch(); const j = await resp.json();
      j.documentos.forEach((d) => { d.ultima_propuesta = Object.assign({}, d.ultima_propuesta, { estado: 'fallida' }); });
      await ruta.fulfill({ response: resp, json: j });
    });
    await p.click('[data-agente="lector"] .ap-bloque-cab');
    await p.click('[data-agente="lector"] .ap-btn-lector');
    await p.waitForSelector('.lm-dialogo'); await hasta(() => p.locator('.lm-doc').count());
    ok(await p.locator('.lm-ver-propuesta').count() === 1 && /no terminó/.test(await txt(p, '.lm-estado-lectura') || ''), 'con una lectura fallida más nueva: sigue «Ver la última propuesta» y se avisa de la fallida');
    await p.unroute('**/api/projects/*/lector/documentos');
    const antesLectura = pedidos.length;
    await p.click('.lm-ver-propuesta');
    ok(!!(await hasta(() => p.locator('.lm-afirmacion').count(), 30000)), '«Ver la última propuesta» abre la propuesta');
    const nuevos = pedidos.slice(antesLectura).filter((q) => /\/api\/projects\//.test(q.u));
    ok(nuevos.some((q) => q.m === 'GET' && /\/lector\/lecturas\/[0-9a-f]+$/.test(new URL(q.u).pathname)) && !nuevos.some((q) => /\/reducir$|\/proponer-descripcion$/.test(new URL(q.u).pathname)), 'sin pedir el PDF ni volver a proponer: un GET de la lectura');
    ok(await p.locator('.lm-af-casilla:checked').count() === 0 && await p.locator('.lm-reutilizada').count() === 0, 'la propuesta releída vuelve con las afirmaciones sin marcar');

    // 409 lectura_en_curso en pantalla y cómo se retoma.
    await p.click('.lm-volver-prop'); await hasta(() => p.locator('.lm-doc').count());
    const [selector2] = await Promise.all([p.waitForEvent('filechooser'), p.click('.lm-elegir')]);
    await selector2.setFiles({ name: 'manual-aurora.pdf', mimeType: 'application/pdf', buffer: pdfManual() });
    await hasta(() => p.locator('.lm-contador').count(), 60000);
    await p.route('**/proponer-descripcion', (ruta) => ruta.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ ok: false, reason: 'lectura_en_curso', error: 'Hay una lectura en curso.' }) }));
    await p.click('.lm-proponer');
    await hasta(() => p.locator('.lm-aviso').count());
    ok(/^Ya hay una lectura de estas secciones en curso, tal vez en otra pestaña o de otra persona\. Esperá a que termine y abrí la lista de manuales\.$/.test(await txt(p, '.lm-aviso') || '') && await p.locator('.lm-proponer').isEnabled(), '409 lectura_en_curso: mensaje claro y la selección sigue a la mano');
    await p.unroute('**/proponer-descripcion');
    await p.route('**/proponer-descripcion', (ruta) => { simulados503++; return ruta.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ ok: false, reason: 'lector_ocupado', error: 'ocupado' }) }); });
    await p.click('.lm-proponer');
    ok(!!(await hasta(async () => /^Reedi está ocupado con otras lecturas; probá de nuevo en unos minutos\. No se cobró nada\.$/.test(await txt(p, '.lm-aviso') || ''), 10000)), '503 lector_ocupado: «Reedi está ocupado con otras lecturas…» sin cobro');

    // I-2: si proponer falla, la selección que el servidor tiene guardada no cambia (no se toma la de la pantalla como guardada).
    const estGuardado = (await api('GET', PID + '/lector/documentos')).documentos[0].estimado_usd;
    let modoLista = null;
    await p.route('**/api/projects/*/lector/documentos', async (ruta) => {
      if (ruta.request().method() !== 'GET') return ruta.continue();
      const r = await ruta.fetch(); const j = await r.json();
      if (modoLista && Array.isArray(j.documentos)) j.documentos.forEach(modoLista);
      return ruta.fulfill({ response: r, json: j });
    });
    modoLista = (d) => { d.estimado_usd = 7.77; };
    await p.evaluate(() => document.querySelectorAll('.lm-descartadas').forEach((d) => { d.open = true; }));
    await p.locator('.lm-seccion', { hasText: 'Pruebas de aceptación' }).locator('.lm-sec-casilla').check();
    await p.click('.lm-proponer');
    ok(!!(await hasta(async () => /ocupado/.test(await txt(p, '.lm-aviso') || ''), 10000)), 'proponer con otra selección en pantalla y 503: vuelve a las secciones con el aviso');
    ok(!/7,77/.test(await txt(p, '.lm-costo') || '') && await p.locator('.lm-seccion', { hasText: 'Pruebas de aceptación' }).locator('.lm-sec-casilla').isChecked(), 'tras la falla, la selección de la pantalla no pasa a figurar como guardada (el costo no sale del servidor)');
    await p.locator('.lm-seccion', { hasText: 'Pruebas de aceptación' }).locator('.lm-sec-casilla').uncheck();
    ok((await txt(p, '.lm-costo') || '').includes('≈ USD ' + estGuardado.toFixed(2).replace('.', ',') + ' ·'), 'al volver a la selección guardada, el costo es el del servidor para esa selección');
    // M-2 / M-4: sin techo numérico del servidor, con lo elegido igual a lo guardado, no se habilita.
    const reabrir = async () => {
      await p.click('.lm-volver'); await hasta(() => p.locator('.lm-doc').count());
      const [sel] = await Promise.all([p.waitForEvent('filechooser'), p.click('.lm-elegir')]);
      await sel.setFiles({ name: 'manual-aurora.pdf', mimeType: 'application/pdf', buffer: pdfManual() });
      await hasta(() => p.locator('.lm-contador').count(), 60000);
    };
    const MOTIVO_TECHO = 'No se pudo confirmar el máximo que puede costar esta lectura. Guardá la selección de nuevo o reintentá más tarde.';
    for (const [nombre, mod] of [['null', (d) => { d.techo_usd = null; }], ['texto', (d) => { d.techo_usd = '4.9'; }], ['ausente', (d) => { delete d.techo_usd; }]]) {
      modoLista = mod;
      await reabrir();
      ok(await p.locator('.lm-proponer').isDisabled() && (await txt(p, '.lm-motivo-no')) === MOTIVO_TECHO, 'techo_usd ' + nombre + ': «Proponer la descripción» queda deshabilitado con el motivo');
    }
    modoLista = null;
    await p.unroute('**/api/projects/*/lector/documentos');
    await reabrir();
    ok(await p.locator('.lm-proponer').isEnabled(), 'con el techo del servidor otra vez a la vista, se puede proponer');
    await p.unroute('**/proponer-descripcion');
    await p.click('.lm-volver'); await hasta(() => p.locator('.lm-doc').count());
    await p.click('.lm-ver-propuesta');
    ok(!!(await hasta(() => p.locator('.lm-afirmacion').count(), 30000)), 'se retoma con «Ver la última propuesta»');

    // Reemplazo con la descripción actual a la vista: otra persona la cambia, se la mira, se tilda y se acepta.
    await p.check('.lm-af-casilla[data-id="A-01"]'); await p.check('.lm-af-casilla[data-id="A-02"]');
    await p.click('.lm-armar');
    await p.waitForSelector('.lm-desc-area');
    ok(/^Descripción actual: \d+ caracteres · editada a mano por \S+ sobre la propuesta de Reedi desde MAN-LIMS \(p\. 5, 7\) el \d{2}\/\d{2}\/\d{4}\.$/.test(await txt(p, '.lm-actual-linea') || ''), 'junto a la casilla: caracteres y origen de la descripción actual (' + (await txt(p, '.lm-actual-linea')) + ')');
    ok(await p.locator('.lm-reemplazar').count() === 1 && await p.locator('.lm-guardar-desc').isDisabled(), 'sin tildar «Reemplazar la descripción actual» no se puede guardar');
    ok(await p.locator('.lm-actual-texto').isHidden(), 'la descripción actual no se muestra hasta pedirla');
    const otra = 'Descripción vigente escrita por otra persona con LIMS Aurora del Laboratorio Ejemplo: gestiona muestras y ensayos del laboratorio de control de calidad y se usa con cuentas personales por roles. ' + IMG;
    await api('PUT', PID + '/descripcion', { descripcion_sistema: otra });
    const shaOtra = (await api('GET', PID + '/descripcion')).sha256;
    await p.click('.lm-ver-actual');
    await hasta(() => p.locator('.lm-actual-texto:not([hidden])').count());
    ok((await txt(p, '.lm-actual-texto')) === otra && await p.locator('.lm-dialogo img').count() === 0 && await p.evaluate(() => window.__xss === undefined), '«Ver la descripción actual»: texto plano (la etiqueta se ve literal, sin imagen)');
    ok(/editada a mano por .* sobre la propuesta de Reedi/.test(await txt(p, '.lm-actual-linea') || ''), 'al verla, la línea sigue con su origen real (editada a mano sobre la propuesta)');
    ok(await p.locator('.lm-guardar-desc').isDisabled(), 'aun habiéndola visto, sin tildar no se puede guardar');
    await p.check('.lm-reemplazar');
    ok(await p.locator('.lm-guardar-desc').isEnabled(), 'tildado «Reemplazar»: se puede guardar');
    await capturar(p, 'reedi-a6-4.png');
    const pedidoAceptar = p.waitForRequest((q) => q.method() === 'POST' && /aceptar-descripcion$/.test(q.url()));
    await p.click('.lm-guardar-desc');
    const cuerpoAceptar = JSON.parse((await pedidoAceptar).postData());
    ok(cuerpoAceptar.descripcion_vista_sha256 === shaOtra && cuerpoAceptar.reemplazar === true, 'la huella enviada es la de lo que se vio al pedir el texto, con reemplazar true');
    ok(await hasta(async () => (await p.locator('.lm-velo').count()) === 0, 30000), 'reemplazo aceptado: el diálogo se cierra');
    const est2 = await api('GET', PID + '/agentes/estado');
    ok(est2.descripcion.sha256 !== shaOtra && est2.descripcion.origen && est2.descripcion.origen.tipo === 'documento' && est2.descripcion.origen.codigo === 'MAN-LIMS', 'la base tiene la descripción nueva con origen de documento');

    // ── Proyecto 2: la descripción cambia mientras se revisa (foco 4) ──
    const PID2 = await crearProyecto('Planilla de estabilidad');
    await api('POST', PID2 + '/agentes/consentimiento', { version: (await api('GET', PID2 + '/agentes/estado')).consentimiento.version_actual });      // Reedi solo propone con el consentimiento vigente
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
    ok(respuestas.filter((r) => /\/api\/projects\//.test(r.u) && r.st >= 500).length === simulados503 && simulados503 === 2 && respuestas.filter((r) => r.st >= 500 && !/proponer-descripcion$/.test(r.u)).length === 0, 'las únicas respuestas 5xx son los ' + simulados503 + ' 503 simulados a propósito (cantidad exacta)');
    ok(errores.length === 0, 'sin errores de página ni de consola' + (errores.length ? ' ' + JSON.stringify(errores) : ''));

    // ── Segundo servidor: alertas, «no dice» y descartadas dibujadas como texto ──
    const guion2 = path.join(tmp, 'guion2.json');
    fs.writeFileSync(guion2, JSON.stringify([{ afirmaciones: [AFIRMACIONES[0], { apartado: 'que_hace', texto: 'Esta afirmación dice algo que no figura en la página indicada del manual.', pagina: 5, cita: 'texto que no está en ninguna página del manual' }],
      alertas: [{ pagina: 5, cita: 'Nota: ' + IMG + ' aviso de prueba' }] }]), 'utf8');
    s2 = await A.arrancar({ auth: false, env: { AGENTES_HABILITADOS: '1', LECTOR_HABILITADO: '1', AGENTES_GUION: guion2, ANTHROPIC_API_KEY: '', LECTOR_REDUCIR_POR_MIN: '1000', LECTOR_IA_POR_MIN: '1000', AI_DAILY_LIMIT_PER_USER: '10000', AI_DAILY_LIMIT: '10000', AI_MONTHLY_LIMIT: '100000' } });
    cur = s2;
    const PID3 = await crearProyecto('Planilla de insumos');
    await api('POST', PID3 + '/agentes/consentimiento', { version: (await api('GET', PID3 + '/agentes/estado')).consentimiento.version_actual });      // Reedi solo propone con el consentimiento vigente
    p = await abrirProyectoEnPanel(PID3);
    await p.click('[data-agente="lector"] .ap-bloque-cab');
    await p.click('[data-agente="lector"] .ap-btn-lector');
    await p.waitForSelector('.lm-dialogo'); await hasta(() => p.locator('.lm-nuevo').count());
    ok(await cargarManual(p, 'MAN-LIMS', 'Manual ' + IMG), 'servidor 2: manual cargado (título con etiqueta HTML)');
    ok(await propuestaHasta(p), 'servidor 2: propuesta a la vista');
    ok(await p.locator('.lm-afirmacion').count() === 1 && await p.locator('.lm-alerta').count() === 1, 'una afirmación válida y una alerta');
    ok((await txt(p, '.lm-alerta')) === 'El manual trae texto que parece una orden para el agente (p. 5): «Nota: ' + IMG + ' aviso de prueba». Revisá la propuesta con más cuidado.', 'la alerta se dibuja como texto, con la etiqueta literal');
    ok((await txt(p, '.lm-descartadas-prop')) === '1 afirmación no pasó la verificación y no se muestra.', 'descartadas: «1 afirmación no pasó la verificación y no se muestra.»');
    ok((await txt(p, '[data-apartado="como_se_usa"] .lm-no-dice')) === 'El manual no dice «Cómo se usa»: completalo vos.' && (await txt(p, '[data-apartado="si_falla"] .lm-no-dice')) === 'El manual no dice «Si falla»: completalo vos.', '«El manual no dice …: completalo vos.» en los dos apartados sin datos');
    ok(await p.locator('.lm-dialogo img').count() === 0 && await p.evaluate(() => window.__xss === undefined), 'ninguna etiqueta del manual se vuelve imagen ni se ejecuta');
    await p.click('.lm-volver-prop'); await p.click('.lm-volver'); await hasta(() => p.locator('.lm-doc').count());
    ok((await txt(p, '.lm-doc-titulo')) === 'Manual ' + IMG && await p.locator('.lm-dialogo img').count() === 0, 'el título del manual con etiqueta se ve literal en la lista');
    ok(errores.length === 0, 'servidor 2: sin errores de página ni de consola' + (errores.length ? ' ' + JSON.stringify(errores) : ''));

    // ── Tercer servidor: lectura de Reedi apagada ──
    s3 = await A.arrancar({ auth: false, env: { AGENTES_HABILITADOS: '1', LECTOR_HABILITADO: '0', AGENTES_GUION: guion, ANTHROPIC_API_KEY: '', LECTOR_REDUCIR_POR_MIN: '1000' } });
    cur = s3;
    const PID4 = await crearProyecto('Planilla de reactivos');
    p = await abrirProyectoEnPanel(PID4);
    ok((await api('GET', PID4 + '/agentes/estado')).lector.lectura_habilitada === false, 'servidor 3: el estado informa lectura_habilitada false');
    await p.click('[data-agente="lector"] .ap-bloque-cab');
    ok(await txt(p, '[data-agente="lector"] .ap-lector-texto') === 'Cargá el manual del proveedor y elegí qué secciones leer.', 'lectura apagada: Reedi no promete la propuesta (texto de la etapa 1)');
    await p.click('[data-agente="clasificador-gamp"] .ap-bloque-cab');
    ok(await txt(p, '[data-agente="clasificador-gamp"] .ap-estado-corto') === 'Falta la descripción' && await p.locator('.ap-btn-proponer').count() === 0, 'lectura apagada: «Falta la descripción» sin el botón «Proponer desde un manual»');
    // «Guardar descripción» deshabilitado mientras el texto sea igual al guardado.
    const aGuardar = 'Descripción de LIMS Aurora del Laboratorio Ejemplo: registra muestras y ensayos, se usa con cuentas personales por roles y, si falla, se restaura desde la copia diaria del servidor del laboratorio. Las cuentas se crean y se dan de baja desde el panel de administración de la planta.';
    await api('PUT', PID4 + '/descripcion', { descripcion_sistema: aGuardar });
    await p.evaluate(() => window.AgentsPanel.refresh());
    await hasta(() => p.locator('.ap-card-consentimiento .ap-btn-primario').count());
    await p.click('.ap-card-consentimiento .ap-btn-primario');
    await hasta(() => p.locator('.ap-card-listo').count());
    await p.click('.ap-card-listo .ap-btn-secundario:has-text("Editar")');
    await hasta(() => p.locator('.ap-textarea').count());
    ok(await p.inputValue('.ap-textarea') === aGuardar && await p.locator('.ap-card-descripcion .ap-btn-primario').isDisabled(), '«Guardar descripción» deshabilitado con el texto igual al guardado');
    await p.fill('.ap-textarea', aGuardar + ' Cambio.');
    ok(await p.locator('.ap-card-descripcion .ap-btn-primario').isEnabled(), 'con el texto cambiado se puede guardar');
    await p.fill('.ap-textarea', aGuardar + '   ');
    ok(await p.locator('.ap-card-descripcion .ap-btn-primario').isDisabled(), 'volver al texto guardado (solo espacios de más) lo deshabilita de nuevo');
    ok(await txt(p, '#ap-sin-cambios') === 'No hay cambios para guardar.' && await p.locator('.ap-card-descripcion .ap-btn-primario').getAttribute('aria-describedby') === 'ap-sin-cambios', 'deshabilitado por texto igual: se explica «No hay cambios para guardar.» y el botón la referencia (aria-describedby)');
    await p.fill('.ap-textarea', aGuardar + ' Cambio.');
    ok(await txt(p, '#ap-sin-cambios') === '', 'con cambios la explicación desaparece');
    // I-1: el diálogo con la lectura apagada no promete la propuesta ni un costo; guardar la selección sigue andando.
    await p.evaluate((pid) => window.LectorManual.abrir(pid), PID4);
    await p.waitForSelector('.lm-dialogo'); await hasta(() => p.locator('.lm-nuevo').count());
    ok(await cargarManual(p, 'MAN-APAGADA'), 'servidor 3: con la lectura apagada se carga el manual y aparecen las secciones');
    ok(await p.locator('.lm-proponer').count() === 0 && !/cuesta/.test(await txt(p, '.lm-dialogo') || '') && ((await txt(p, '.lm-costo')) || '') === '', 'lectura apagada: no hay botón «Proponer la descripción» ni «cuesta ≈ USD»');
    ok((await txt(p, '.lm-motivo-no')) === 'La lectura de manuales no está habilitada en este sistema.' && await p.locator('.lm-motivo-no').isVisible(), 'lectura apagada: una sola línea con el motivo');
    await p.locator('.lm-secciones-van .lm-seccion', { hasText: 'Pruebas de aceptación' }).locator('.lm-sec-casilla').uncheck();
    const rSel3 = p.waitForResponse((r) => r.request().method() === 'POST' && /\/seleccion$/.test(new URL(r.url()).pathname));
    await p.click('.lm-guardar-sel');
    ok((await rSel3).status() === 200 && !!(await hasta(async () => /quedó guardada/.test(await txt(p, '#notificationContainer') || ''), 10000)), 'lectura apagada: «Guardar selección» sigue funcionando');
    ok(errores.length === 0, 'servidor 3: sin errores de página ni de consola' + (errores.length ? ' ' + JSON.stringify(errores) : ''));
  } catch (e) {
    ok(false, 'excepción: ' + (e && e.stack || e));
  } finally {
    if (browser) await browser.close();
    const cerrado = await s.detener();
    ok(cerrado, 'servidor de prueba cerrado');
    if (s2) ok(await s2.detener(), 'segundo servidor de prueba cerrado');
    if (s3) ok(await s3.detener(), 'tercer servidor de prueba cerrado');
  }
  console.log(fallos ? '\n' + fallos + ' FALLA(S)' : '\nTodo OK');
  process.exit(fallos ? 1 : 0);
})();
