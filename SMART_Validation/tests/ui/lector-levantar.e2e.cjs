// Prueba e2e de «Levantar el manual» (Reedi): estimar y confirmar el costo, seguir el avance, ver el resultado en orden de página
// con lo que Reedi no encontró, decidir ítem por ítem (con motivo obligatorio en «No se usa») y recuperar la decisión al volver.
// Servidor aislado sin autenticación con proveedor SIMULADO (AGENTES_GUION): nunca el proveedor real. PDF fabricado; datos inventados.
// Capturas opcionales: SV_CAPTURAS_REEDI=<carpeta> deja levantar-1.png ... levantar-3.png.
const fs = require('fs'), path = require('path'), os = require('os');
const A = require('./_ayuda-pantallas.cjs');
const P = require('./_pdf-prueba.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;
const hasta = async (f, ms = 30000, paso = 200) => { const t = Date.now(); while (Date.now() - t < ms) { const v = await f(); if (v) return v; await esperar(paso); } return null; };
const CLAVE_PANEL = 'smartValidation.agentsPanel.collapsed';
const CAPTURAS = process.env.SV_CAPTURAS_REEDI || '';
const MOTIVO = 'Alta del manual del proveedor.';
const IMG = '<img src=x onerror=window.__xss=1>';
const CANARIO = 'CANARIO-PDF-7742';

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


const item = (tipo, nombre, detalle, pagina, cita) => ({ tipo, seccion: '', nombre, detalle, citas: [{ pagina, cita }] });
const BLOQUE = { items: [
  item('funciones', 'Registro de muestras', 'Permite registrar cada muestra desde su recepción hasta el informe final.', 5, 'Permite registrar cada muestra desde su recepción hasta la emisión del informe final'),
  item('requisitos_sistema', 'Requisitos del servidor', 'El servidor necesita un equipo con memoria y espacio libre en disco.', 6, 'El servidor necesita un equipo con memoria suficiente y espacio libre en disco'),
  item('accesos_roles', 'Roles de usuario', 'Existen los roles analista, revisor y administrador con permisos distintos.', 7, 'Existen los roles analista, revisor y administrador'),
  item('funciones', 'Intercambio de archivos', 'Cada intercambio de archivos queda registrado con fecha, hora y responsable.', 8, 'Cada intercambio queda registrado con fecha, hora y responsable')], alertas: [] };
const DEP = { repetidos: [], modulos: [{ nombre: 'Muestras', ids: ['L-001', 'L-004'] }, { nombre: 'Seguridad', ids: ['L-003'] }],
  declaraciones: [{ tema: 'frecuencia_respaldo', ids: [] }, { tema: 'roles_perfiles', ids: ['L-003'] }] };

(async () => {
  ok(A.archivosLimpios(['js/lector-levantar.js', 'js/agents-panel.js', 'css/tema/lector-levantar.css'].filter((f) => f.endsWith('.js'))).length === 0, 'js/lector-levantar.js y js/agents-panel.js sin innerHTML, estilos en línea, manejadores ni colores literales');
  ok(!/#[0-9a-fA-F]{3,8}\b|\bstyle\s*=/.test(fs.readFileSync(path.join(A.SRV, 'css/tema/lector-levantar.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')), 'css/tema/lector-levantar.css solo usa variables del tema (sin colores literales)');
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_levantar_'));
  const guion = path.join(tmp, 'guion.json');
  fs.writeFileSync(guion, JSON.stringify([BLOQUE, DEP]), 'utf8');
  const s = await A.arrancar({ auth: false, env: { AGENTES_HABILITADOS: '1', LECTOR_HABILITADO: '1', LECTOR_LEVANTAR_HABILITADO: '1', AGENTES_GUION: guion, ANTHROPIC_API_KEY: '', LECTOR_REDUCIR_POR_MIN: '1000', LECTOR_IA_POR_MIN: '1000', AI_DAILY_LIMIT_PER_USER: '10000', AI_DAILY_LIMIT: '10000', AI_MONTHLY_LIMIT: '100000' } });
  let browser;
  try {
    ok(true, 'servidor aislado arriba en ' + s.port);
    browser = await A.chromium.launch();
    const errores = [], pedidos = [];
    const abrirPagina = async () => {
      const ctx = await browser.newContext({ viewport: { width: 1500, height: 1000 } });
      const p = await ctx.newPage();
      p.on('pageerror', (e) => errores.push(String(e)));
      p.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) errores.push('consola: ' + m.text()); });
      p.on('request', (r) => pedidos.push({ m: r.method(), u: r.url() }));
      await p.goto(s.base + '/index.html', { waitUntil: 'domcontentloaded' });
      await p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects && window.LectorManual && window.LectorLevantar, null, { timeout: 30000 });
      return p;
    };
    const txt = (p, sel) => p.evaluate((q) => { const e = document.querySelector(q); return e ? e.textContent.trim() : null; }, sel);
    const crearProyecto = async (nombre) => {
      const sem = await abrirPagina();
      await esperar(2500);
      await sem.evaluate((n) => window.ValidationSuite.projects.createNew({ name: n }).catch(() => {}), nombre);
      await esperar(3500); await sem.waitForLoadState('domcontentloaded');
      const pid = await hasta(() => sem.evaluate(() => window.ValidationSuite.projects.getActiveId()));
      await sem.context().close();
      return pid;
    };
    const abrirProyectoEnPanel = async (pid) => {
      const p = await abrirPagina();
      await p.evaluate(([k, id]) => { localStorage.setItem(k, '0'); localStorage.setItem('vscActiveProjectId', id); }, [CLAVE_PANEL, pid]);
      await p.reload({ waitUntil: 'domcontentloaded' });
      await p.waitForFunction(() => window.LectorLevantar, null, { timeout: 30000 });
      await hasta(() => p.locator('#agentsPanelBody .ap-bloque').count(), 30000);
      await hasta(() => p.locator('.ap-btn-lector').count(), 15000);
      await esperar(1500);
      if (!(await p.locator('.ap-btn-lector').isVisible())) await p.click('[data-agente="lector"] .ap-bloque-cab');   // el bloque de Reedi arranca plegado
      await p.locator('.ap-btn-lector').waitFor({ state: 'visible' });
      return p;
    };
    const capturar = async (p, nombre) => { if (CAPTURAS) { await esperar(500); await p.screenshot({ path: path.join(CAPTURAS, nombre) }); } };

    const PID = await crearProyecto('Planilla de lotes');
    ok(!!PID, 'proyecto creado');
    // Reedi solo lee con el consentimiento vigente del proyecto (exigido desde 445ee55): se da por la ruta de siempre, con la version que informa el servidor.
    const llamarAgentes = (m, r, c) => fetch(s.base + '/api/projects/' + PID + r, { method: m, headers: { 'Content-Type': 'application/json' }, body: c ? JSON.stringify(c) : undefined }).then((x) => x.json());
    const estadoAg = await llamarAgentes('GET', '/agentes/estado');
    ok((await llamarAgentes('POST', '/agentes/consentimiento', { version: estadoAg.consentimiento.version_actual })).ok === true, 'el proyecto da el consentimiento vigente para que Reedi pueda leer');
    let p = await abrirProyectoEnPanel(PID);
    ok(await p.locator('.ap-btn-levantar').count() === 1, 'el panel de Reedi ofrece «Levantar el manual» (el servidor lo informa habilitado)');

    // Cargar el manual con el diálogo de siempre y cerrarlo.
    await p.click('.ap-btn-lector');
    await p.waitForSelector('.lm-dialogo'); await hasta(() => p.locator('.lm-nuevo').count());
    await p.click('.lm-nuevo');
    await p.setInputFiles('#lmArchivo', { name: 'manual-aurora.pdf', mimeType: 'application/pdf', buffer: pdfManual() });
    await p.fill('#lmCodigo', 'MAN-LEV'); await p.fill('#lmTitulo2', 'Manual de usuario'); await p.fill('#lmVersion', '4.2'); await p.fill('#lmMotivo', MOTIVO);
    await p.setChecked('#lmAutorizo', true);
    await p.click('.lm-enviar');
    ok(!!(await hasta(() => p.locator('.lm-contador').count(), 90000)), 'manual cargado y dado de alta en la ficha');
    await p.click('.lm-cerrar');
    await hasta(async () => (await p.locator('.lm-velo').count()) === 0, 10000);

    // Levantar: elegir el PDF, ver el costo y confirmar (doble clic = un solo pedido).
    await p.click('.ap-btn-levantar');
    await p.waitForSelector('.lm-dialogo'); await hasta(() => p.locator('.lv-levantar').count());
    ok(/Reedi lee el manual completo/.test(await txt(p, '.lv-intro') || ''), 'la pantalla explica qué hace Reedi sin jerga');
    const [selector] = await Promise.all([p.waitForEvent('filechooser'), p.click('.lv-levantar')]);
    await selector.setFiles({ name: 'manual-aurora.pdf', mimeType: 'application/pdf', buffer: pdfManual() });
    ok(!!(await hasta(() => p.locator('.lv-empezar').count(), 60000)), 'aparece la pantalla del costo');
    const costo = await txt(p, '.lv-costo');
    ok(/Costo estimado: USD \d+,\d{2}/.test(costo) && /Máximo posible: USD \d+,\d{2}/.test(costo) && /bloque por bloque/.test(costo), 'estimado y máximo, con la explicación (' + costo.slice(0, 60) + '…)');
    ok(/El manual tiene 14 páginas .* en 1 bloque/.test(await txt(p, '.lv-paginas') || ''), 'cuántas páginas y bloques');
    ok(/Tope de gasto del proyecto: USD 5,00/.test(await txt(p, '.lv-saldo') || ''), 'tope y saldo del proyecto');
    await capturar(p, 'levantar-1.png');
    const antes = pedidos.filter((q) => q.m === 'POST' && /\/levantar$/.test(new URL(q.u).pathname)).length;
    await p.dblclick('.lv-empezar');
    ok(!!(await hasta(() => p.locator('.lv-contador').count(), 60000)), 'termina y aparece el resultado');
    ok(pedidos.filter((q) => q.m === 'POST' && /\/levantar$/.test(new URL(q.u).pathname)).length === antes + 1, 'doble clic: exactamente un POST levantar');

    // Resultado en orden de página.
    const nombres = await p.evaluate(() => Array.from(document.querySelectorAll('.lv-item')).map((e) => e.querySelector('.lv-item-nombre').firstChild.textContent));
    ok(JSON.stringify(nombres) === JSON.stringify(['Registro de muestras', 'Requisitos del servidor', 'Roles de usuario', 'Intercambio de archivos']), 'ítems en orden de página (' + nombres.join(' | ') + ')');
    ok(/Qué no encontró Reedi en el manual/.test(await txt(p, '.lv-falto-titulo') || '') && /No se encontró en lo levantado: Frecuencia del respaldo\. Confirmalo en el manual antes de citarlo\./.test(await txt(p, '.lv-vacios') || ''), 'cuadro «Qué no encontró Reedi» con el aviso de confirmar en el manual');
    ok(/A confirmar/.test(await p.evaluate(() => { const d = document.querySelector('.lv-donde'); if (d) d.open = true; return d ? d.textContent : ''; })), 'lo declarado muestra «A confirmar»');
    ok(/Sin respuesta de Reedi \(no significa que falten en el manual\)/.test(await txt(p, '.lv-mudos') || ''), '«sin respuesta» separado de «no encontró»');
    ok(/Decididos: 0 de 4/.test(await txt(p, '.lv-contador') || ''), 'contador de decididos');
    ok(await p.locator('.lv-item').first().locator('blockquote').innerText().then((t) => /^p\. 5: Permite registrar/.test(t)), 'cada ítem muestra su cita con la página');
    await capturar(p, 'levantar-2.png');
    // Filtros: por tipo y por módulo, sin alterar el orden.
    await p.click('.lv-filtro-tipo[data-tipo="funciones"]');
    await hasta(async () => (await p.locator('.lv-item').count()) === 2);
    ok(await p.locator('.lv-item').count() === 2 && await p.locator('.lv-filtro-tipo[data-tipo="funciones"]').getAttribute('aria-pressed') === 'true', 'filtro por tipo: dos funciones, botón presionado');
    await p.selectOption('#lvModulo', 'Muestras');
    await hasta(async () => (await p.locator('.lv-item').count()) === 2);
    ok(await p.locator('.lv-item').count() === 2, 'filtro por módulo: sigue en orden de página');
    await p.click('.lv-filtro-tipo[data-tipo=""]'); await hasta(async () => (await p.locator('.lv-item').count()) === 2);
    await p.selectOption('#lvModulo', '');
    await hasta(async () => (await p.locator('.lv-item').count()) === 4);

    // Decisiones: «No se usa» exige motivo.
    const primero = p.locator('.lv-item').first();
    await primero.locator('input[type=radio][value="no_usa"]').check();
    ok(await primero.locator('.lv-motivo').isVisible(), 'al elegir «No se usa» aparece el motivo');
    await primero.locator('.lv-guardar').click();
    ok(/al menos 5 caracteres/.test(await primero.locator('.lv-guardado').innerText()), 'sin motivo no se guarda y se explica por qué');
    await primero.locator('.lv-motivo').fill('Esta planta no registra muestras en este sistema');
    await primero.locator('.lv-nota').fill('Confirmar con calidad');
    await primero.locator('.lv-guardar').click();
    ok(!!(await hasta(async () => /Decidido por .* el \d{2}\/\d{2}\/\d{4}/.test(await primero.locator('.lv-guardado').innerText()), 10000)), 'guardada: dice quién y cuándo');
    const segundo = p.locator('.lv-item').nth(2);
    await segundo.locator('input[type=radio][value="usa"]').check();
    await segundo.locator('.lv-guardar').click();
    await hasta(async () => /Decididos: 2 de 4/.test(await txt(p, '.lv-contador') || ''));
    ok(/Decididos: 2 de 4/.test(await txt(p, '.lv-contador') || ''), 'el contador sube a 2 de 4');
    await capturar(p, 'levantar-3.png');
    // Teclado: los controles de una decisión se alcanzan con Tab y el botón se activa con Enter/Espacio.
    await segundo.locator('input[type=radio][value="usa"]').focus();
    await p.keyboard.press('Tab');
    ok(await p.evaluate(() => document.activeElement && document.activeElement.type === 'text' || document.activeElement.classList.contains('lv-nota')), 'accesible con teclado: Tab avanza por los campos de la decisión');

    // Cobertura y CSV.
    ok(await p.locator('.lv-cob table tr').count() === 15, 'tabla de cobertura: una fila por página (14) más el encabezado');
    const [descarga] = await Promise.all([p.waitForEvent('download'), p.click('.lv-csv')]);
    const csv = fs.readFileSync(await descarga.path(), 'utf8');
    ok(/^﻿?Orden,Id,Tipo/.test(csv) && /Se usa en el proceso/.test(csv) && /No se usa/.test(csv), 'se descarga el CSV con las decisiones');
    await p.context().close();

    // Volver más tarde: la decisión sigue ahí.
    p = await abrirProyectoEnPanel(PID);
    await p.click('.ap-btn-levantar');
    await hasta(() => p.locator('.lv-ver-resultado').count());
    ok(/terminado/.test(await txt(p, '.lv-estado-corto') || ''), 'la lista dice que el último levantamiento terminó');
    await p.click('.lv-ver-resultado');
    ok(!!(await hasta(() => p.locator('.lv-contador').count(), 30000)) && /Decididos: 2 de 4/.test(await txt(p, '.lv-contador') || ''), 'al volver, las decisiones persisten');
    ok(/Esta planta no registra muestras/.test(await p.locator('.lv-item').first().locator('.lv-motivo').inputValue()), 'el motivo vuelve cargado');
    ok(errores.length === 0, 'sin errores de página ni de consola' + (errores.length ? ' ' + JSON.stringify(errores) : ''));
  } catch (e) {
    ok(false, 'excepción: ' + (e && e.stack || e));
  } finally {
    if (browser) await browser.close();
    ok(await s.detener(), 'servidor de prueba cerrado');
  }
  console.log(fallos ? '\n' + fallos + ' FALLA(S)' : '\nTodo OK');
  process.exit(fallos ? 1 : 0);
})();
