// Prueba e2e del lector de manuales en el panel de Agentes: tarjeta, diálogo de carga, alta en la ficha, reducción y pantalla A.
// Servidor aislado sin autenticación y con los agentes apagados (el lector no usa al proveedor de IA); PDF fabricados (nada real).
const fs = require('fs'), path = require('path');
const { execFileSync } = require('child_process');
const A = require('./_ayuda-pantallas.cjs');
const P = require('./_pdf-prueba.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const esperar = A.esperar;
const hasta = async (f, ms = 30000, paso = 200) => { const t = Date.now(); while (Date.now() - t < ms) { const v = await f(); if (v) return v; await esperar(paso); } return null; };
const CANARIO = 'CANARIO-PDF-5531';
const CLAVE_PANEL = 'smartValidation.agentsPanel.collapsed';
const AUT = 'Declaro que tengo autorización para usar este documento en este sistema y para que su contenido se envíe al proveedor de inteligencia artificial.';

// Manual con secciones grandes (para pasar el tope de 60.000 caracteres): cuatro capítulos de seis páginas con renglones distintos.
function pdfGrande() {
  const palabras = 'sistema laboratorio muestra ensayo informe usuario registro instalación servidor resultado'.split(' ');
  const paginas = [[{ texto: 'Manual de usuario LIMS Aurora', tam: 20, y: 600 }], [{ texto: 'Historial de versiones', tam: 16, y: 720 }, { texto: 'Versión 4.2 - correcciones menores.', tam: 10, y: 690 }]];
  ['1 Descripción general', '2 Requisitos de instalación', '3 Usuarios y roles', '4 Interfaces con otros sistemas'].forEach((titulo, c) => {
    for (let pg = 0; pg < 6; pg++) {
      const lineas = [];
      let y = 720;
      if (pg === 0) { lineas.push({ texto: titulo, tam: 16, y }); y -= 30; }
      for (let i = 0; y > 60; i++, y -= 14) {
        let t = 'Renglon ' + c + '-' + pg + '-' + i + ':';
        for (let k = 0; t.length < 84; k++) t += ' ' + palabras[(c + pg + i + k) % palabras.length];
        lineas.push({ texto: t, tam: 10, y });
      }
      paginas.push(lineas);
    }
  });
  return P.armarPdf({ paginas });
}

// Igual que P.pdfManual pero con capítulos de cuatro renglones (el del manual de prueba de «Usuarios y roles» es «casi vacío» para el lector).
function pdfManualLargo(canario) {
  const enc = { texto: 'LIMS Aurora - Manual', tam: 9, y: 765 };
  const pag = (titulo, cuerpo) => { const l = [{ ...enc }]; let y = 720; if (titulo) { l.push({ texto: titulo, tam: 16, y }); y -= 36; } for (const c of cuerpo) { l.push({ texto: c, tam: 10, y }); y -= 16; } return l; };
  const relleno = ['Este apartado reune datos de referencia sin relacion con los capitulos anteriores.', 'Los valores indicados son ejemplos inventados para la prueba automatica del lector.', 'Cada renglon repite informacion neutra con el unico fin de ocupar espacio en la hoja.'];
  const ps = [[{ ...enc }, { texto: 'Manual de usuario LIMS Aurora', tam: 20, y: 600 }, { texto: 'Versión 4.2', tam: 10, y: 560 }],
    pag('Historial de versiones', ['Versión 4.2 - corrección de errores menores en informes.', 'Versión 4.1 - mejoras de rendimiento en la búsqueda.', 'Versión 4.0 - primera edición del manual.']),
    pag('Índice', ['1 Descripción general ..... 5', '2 Requisitos de instalación ..... 6', '3 Usuarios y roles ..... 7', '4 Interfaces con otros sistemas ..... 8', '5 Pruebas de aceptación ..... 9', '6 Anexo ..... 10', 'Glosario ..... 14', 'Bibliografía ..... 14']),
    pag('Aviso legal', ['Este manual es propiedad de su editor y se entrega junto con el producto para uso interno de quien lo adquiere.', 'Queda prohibida su reproducción total o parcial sin autorización escrita previa del titular de los derechos.', 'El editor no asume responsabilidad por el uso indebido del producto ni por la interpretación de este documento.', 'Las marcas mencionadas pertenecen a sus respectivos titulares y se nombran solo con fines de identificación.']),
    pag('1 Descripción general', ['El sistema gestiona muestras, ensayos y resultados de un laboratorio de control de calidad.', 'Permite registrar cada muestra desde su recepción hasta la emisión del informe final.', 'Referencia interna: ' + canario + '.']),
    pag('2 Requisitos de instalación', ['El servidor necesita un equipo con memoria suficiente y espacio libre en disco.', 'Los puestos de trabajo usan un navegador actualizado y una resolución mínima de pantalla.']),
    pag('3 Usuarios y roles', ['Existen los roles analista, revisor y administrador, cada uno con permisos distintos.', 'Cada usuario accede con una cuenta personal e intransferible.', 'El administrador crea las cuentas y asigna los roles de cada persona del laboratorio.', 'Los permisos de cada rol se revisan una vez al año con el responsable de calidad.']),
    pag('4 Interfaces con otros sistemas', ['El sistema intercambia datos con instrumentos y con el sistema de gestión mediante archivos.', 'Cada intercambio queda registrado con fecha, hora y responsable.']),
    pag('5 Pruebas de aceptación', ['Antes de la puesta en marcha se ejecuta un conjunto de pruebas acordadas con el usuario.', 'Los resultados se archivan junto con el informe de la instalación.'])];
  for (let i = 0; i < 5; i++) ps.push(pag(i === 0 ? '6 Anexo' : null, relleno));
  return P.armarPdf({ paginas: ps });
}

const volcado = (dbPath, aguja) => execFileSync(A.PY, ['-c', [
  'import sqlite3, sys', 'c = sqlite3.connect(sys.argv[1]); a = sys.argv[2]; n = 0',
  "for (t,) in c.execute(\"select name from sqlite_master where type='table'\").fetchall():",
  '    for fila in c.execute(\'select * from "%s"\' % t).fetchall():',
  '        for v in fila:', '            if v is not None and a in (v.decode("latin1") if isinstance(v, bytes) else str(v)): n += 1',
  'print(n)'].join('\n'), dbPath, aguja]).toString().trim();

(async () => {
  ok(A.archivosLimpios(['js/lector-manual.js']).length === 0, 'js/lector-manual.js sin innerHTML, estilos en línea, manejadores ni colores literales');
  const s = await A.arrancar({ auth: false, env: { AGENTES_HABILITADOS: '0', LECTOR_REDUCIR_POR_MIN: '1000' } });
  let browser;
  try {
    ok(true, 'servidor aislado arriba en ' + s.port);
    browser = await A.chromium.launch();
    const errores = [], consola = [], pedidos = [];
    const abrirPagina = async (ancho) => {
      const ctx = await browser.newContext({ viewport: { width: ancho || 1600, height: 900 } });
      // Los bloques de los agentes nacen plegados: aqui se despliega el de Reedi una vez por pagina (el plegado se prueba en panel-plegado.e2e.cjs).
      await ctx.addInitScript(() => {
        let hecho = false;
        const mo = new MutationObserver(() => {
          if (hecho) return;
          const b = document.querySelector('#agentsPanelBody .ap-bloque-lector .ap-bloque-cab');
          if (b) { hecho = true; if (b.getAttribute('aria-expanded') !== 'true') b.click(); }
        });
        document.addEventListener('DOMContentLoaded', () => mo.observe(document.documentElement, { childList: true, subtree: true }));
      });
      const p = await ctx.newPage();
      p.on('pageerror', (e) => errores.push(String(e)));
      p.on('console', (m) => { consola.push(m.type() + ': ' + m.text()); if (m.type() === 'error' && !/Failed to load resource|fonts\.g/.test(m.text())) errores.push('consola: ' + m.text()); });
      p.on('request', (r) => pedidos.push({ m: r.method(), u: r.url(), h: r.headers() }));
      await p.goto(s.base + '/index.html', { waitUntil: 'domcontentloaded' });
      await p.waitForFunction(() => window.ValidationSuite && window.ValidationSuite.projects && window.LectorManual, null, { timeout: 30000 });
      return p;
    };
    const txt = (p, sel) => p.evaluate((q) => { const e = document.querySelector(q); return e ? e.textContent.trim() : null; }, sel);
    const todo = (p, sel) => p.evaluate((q) => Array.from(document.querySelectorAll(q)).map((e) => e.textContent.trim()).join(' | '), sel);
    const api = (m, ruta) => fetch(s.base + '/api/projects/' + ruta, { method: m }).then((r) => r.json());
    const lectorPosts = () => pedidos.filter((q) => q.m === 'POST' && /\/lector\/documentos$/.test(new URL(q.u).pathname));

    // Proyecto creado desde la pantalla (como en el e2e del panel).
    const sem = await abrirPagina();
    await esperar(2500);
    await sem.evaluate(() => window.ValidationSuite.projects.createNew({ name: 'Planilla de lotes' }).catch(() => {}));
    await esperar(3500); await sem.waitForLoadState('domcontentloaded');
    const PID = await hasta(() => sem.evaluate(() => window.ValidationSuite.projects.getActiveId()));
    ok(!!PID, 'proyecto creado');
    await sem.context().close();

    const p = await abrirPagina();
    await p.evaluate((k) => localStorage.setItem(k, '0'), CLAVE_PANEL);
    await p.reload({ waitUntil: 'domcontentloaded' });
    await p.waitForFunction(() => window.LectorManual, null, { timeout: 30000 });
    await hasta(() => p.locator('#agentsPanelBody .ap-btn-lector').count(), 30000);
    await esperar(1500);   // la pantalla de bienvenida termina de cerrarse
    ok(/No disponible/.test(await txt(p, '#agentsPanelBody .ap-nodisponible') || ''), 'agentes apagados: sigue la tarjeta «No disponible»');
    ok(await txt(p, '.ap-bloque-lector .ap-nombre') === 'Reedi' && await txt(p, '.ap-bloque-lector .ap-linea') === 'Manuales del proveedor' && await txt(p, '.ap-btn-lector') === 'Leer un manual', 'agentes apagados: el bloque «Reedi · Manuales del proveedor» con «Leer un manual»');
    ok(/^Cargá el manual del proveedor y elegí qué secciones leer\.$/.test(await txt(p, '.ap-lector-texto') || ''), 'texto de la tarjeta con los agentes apagados: no promete la propuesta (texto de la etapa 1)');
    const abrirDialogo = async () => { await p.click('.ap-btn-lector'); await p.waitForSelector('.lm-dialogo'); await hasta(() => p.locator('.lm-nuevo').count()); };
    const llenar = async (o) => {
      if (o.pdf) await p.setInputFiles('#lmArchivo', { name: o.nombre || 'manual-aurora.pdf', mimeType: 'application/pdf', buffer: o.pdf });
      if (o.codigo !== undefined) await p.fill('#lmCodigo', o.codigo);
      if (o.titulo !== undefined) await p.fill('#lmTitulo2', o.titulo);
      if (o.version !== undefined) await p.fill('#lmVersion', o.version);
      if (o.motivo !== undefined) await p.fill('#lmMotivo', o.motivo);
      if (o.autorizo !== undefined) await p.setChecked('#lmAutorizo', o.autorizo);
    };
    const habilitado = () => p.evaluate(() => { const b = document.querySelector('.lm-enviar'); return !!b && !b.disabled; });

    // Dialogo: accesibilidad basica, foco y cierre.
    await abrirDialogo();
    ok(await p.evaluate(() => { const d = document.querySelector('.lm-dialogo'); return d.getAttribute('role') === 'dialog' && d.getAttribute('aria-modal') === 'true' && document.getElementById(d.getAttribute('aria-labelledby')).textContent.trim() === 'Manuales del proveedor' && d.tagName === 'DIV'; }), 'el diálogo es un div con role dialog, aria-modal y aria-labelledby');
    ok(/Datos y huella recibidos del navegador; el servidor no vio el PDF/.test(await txt(p, '.lm-dialogo') || '') && !/verificado/.test(await txt(p, '.lm-dialogo') || ''), 'la lista lleva el rótulo «recibidos del navegador» y no dice «verificado»');
    await p.keyboard.press('Escape');
    ok(await p.locator('.lm-velo').count() === 0, 'Escape cierra el diálogo');
    ok(await p.evaluate(() => document.activeElement && document.activeElement.classList.contains('ap-btn-lector')), 'al cerrar, el foco vuelve al botón del panel');
    await abrirDialogo();
    await p.click('.lm-cerrar');
    ok(await p.locator('.lm-velo').count() === 0, '«Cerrar» cierra el diálogo');

    // Validación del formulario.
    await abrirDialogo();
    await p.click('.lm-nuevo');
    ok(!(await habilitado()), 'formulario vacío: el botón queda deshabilitado');
    await llenar({ pdf: pdfManualLargo(CANARIO), codigo: 'AB', titulo: 'Manual de usuario', version: '4.2', motivo: 'Alta del manual del proveedor.', autorizo: true });
    ok(!(await habilitado()) && /3 a 40/.test(await txt(p, '.lm-error[data-campo="codigo"]') || ''), 'código «AB»: botón deshabilitado y error del campo a la vista');
    await llenar({ codigo: 'MAN-LIMS', autorizo: false });
    ok(!(await habilitado()) && /autorización/.test(await txt(p, '.lm-error[data-campo="autorizo"]') || ''), 'sin la casilla: botón deshabilitado y error de la autorización');
    ok(await txt(p, '.lm-texto-casilla') === AUT, 'la casilla lleva el texto de autorización del servidor');
    // A3: la autorización es por documento: tildada, al cambiar de PDF vuelve a quedar sin tildar
    await llenar({ autorizo: true });
    ok(await habilitado() && await p.isChecked('#lmAutorizo'), 'tildada la casilla con todo completo: el botón se habilita');
    await p.setInputFiles('#lmArchivo', { name: 'otro-manual.pdf', mimeType: 'application/pdf', buffer: pdfManualLargo('OTRO') });
    ok(!(await p.isChecked('#lmAutorizo')) && !(await habilitado()), 'al cambiar de PDF la casilla se destilda y el botón queda deshabilitado');
    await p.click('.lm-cerrar');

    // PDF escaneado: no se llama al servidor.
    await abrirDialogo();
    await p.click('.lm-nuevo');
    const antes = lectorPosts().length;
    await llenar({ pdf: P.pdfEscaneado(), nombre: 'escaneado.pdf', codigo: 'MAN-ESC', titulo: 'Escaneado', version: '1', motivo: 'Alta del manual escaneado.', autorizo: true });
    await p.click('.lm-enviar');
    await hasta(() => p.locator('.lm-aviso').count());
    ok(/Este PDF parece escaneado\. Pedí el original con texto\./.test(await txt(p, '.lm-aviso') || ''), 'PDF escaneado: «Este PDF parece escaneado. Pedí el original con texto.»');
    ok(lectorPosts().length === antes, 'PDF escaneado: ningún POST a /lector/documentos');
    await p.click('.lm-cerrar');

    // Alta completa con doble clic.
    await abrirDialogo();
    await p.click('.lm-nuevo');
    await llenar({ pdf: pdfManualLargo(CANARIO), codigo: 'MAN-LIMS', titulo: 'Manual de usuario', version: '4.2', motivo: 'Alta del manual del proveedor.', autorizo: true });
    ok(await habilitado(), 'con todo completo el botón se habilita');
    const desde = pedidos.length;
    await p.dblclick('.lm-enviar');
    ok(!!(await hasta(() => p.locator('.lm-contador').count(), 60000)), 'aparece la pantalla A');
    const mios = pedidos.slice(desde).filter((q) => /\/api\/projects\//.test(q.u)).map((q) => q.m + ' ' + new URL(q.u).pathname.replace(/\/api\/projects\/[^/]+/, '').replace(/[0-9a-f]{32}/, '<id>'));
    ok(mios.filter((x) => x === 'POST /lector/documentos').length === 1, 'doble clic: exactamente un POST /lector/documentos (' + mios.join(', ') + ')');
    const secuencia = mios.filter((x) => /^(POST \/lector\/documentos|GET \/ficha|POST \/ficha|POST \/lector\/documentos\/<id>\/reducir)$/.test(x));
    ok(JSON.stringify(secuencia) === JSON.stringify(['POST /lector/documentos', 'GET /ficha', 'POST /ficha', 'POST /lector/documentos/<id>/reducir']), 'orden: alta, GET ficha, POST ficha, reducir (' + secuencia.join(' > ') + ')');
    const ficha = await api('GET', PID + '/ficha');
    const filas = (ficha.ficha.listas.documentos_cliente || []).filter((f) => f.datos && f.datos.codigo === 'MAN-LIMS');
    ok(filas.length === 1 && filas[0].datos.titulo === 'Manual de usuario' && filas[0].datos.version === '4.2', 'la ficha tiene la fila «MAN-LIMS» en documentos_cliente');
    const revs = await api('GET', PID + '/ficha/revisiones');
    ok(revs.revisiones.some((r) => r.motivo === 'Alta del manual del proveedor.'), 'la revisión de la ficha lleva el motivo tecleado');

    // Pantalla A.
    const pantalla = await txt(p, '.lm-dialogo');
    ok(/texto recibido del navegador/.test(pantalla) && !/verificado/.test(pantalla), 'pantalla A: «texto recibido del navegador» y nunca «verificado»');
    ok(/MAN-LIMS v4\.2 · 14 páginas · huella [0-9a-f]{4}…[0-9a-f]{2} · cargado por \S.* el \d{2}\/\d{2}\/\d{4} \d{2}:\d{2} — huella calculada en tu navegador/.test(pantalla), 'pantalla A: cabecera del documento con huella corta y «cargado por … el …» (' + pantalla.slice(0, 220) + ')');
    ok(/Se leerían \d+ de \d+ secciones · [\d.]+ de 60\.000 caracteres/.test(pantalla) && !/próxima etapa/.test(pantalla) && await p.locator('.lm-guardar-sel').count() === 1 && await p.locator('.lm-proponer').count() === 0 && ((await txt(p, '.lm-costo')) || '') === '' && /Los agentes están apagados en este sistema/.test(await txt(p, '.lm-motivo-no') || ''), 'pantalla A: contador, «Guardar selección» y sin «Proponer» ni costo, con su motivo (agentes apagados)');
    const van = await txt(p, '.lm-secciones-van'), noVan = await txt(p, '.lm-descartadas');
    ok(['Descripción general', 'Requisitos de instalación', 'Usuarios y roles', 'Interfaces con otros sistemas', 'Pruebas de aceptación'].every((t) => van.includes(t)), 'pantalla A: las cinco secciones del manual están elegidas (' + van.slice(0, 160) + ')');
    ok(/Aviso legal/.test(noVan) && /Índice/.test(noVan) && /índice o legal/.test(noVan) && /Secciones que NO van \(\d+\)/.test(noVan), 'pantalla A: «Aviso legal» e «Índice» en «Secciones que NO van» con «índice o legal»');
    ok(await p.locator('.lm-secciones-van .lm-sec-casilla:disabled:checked').count() >= 1 && /siempre se incluye \(carátula e historial\)/.test(van), 'pantalla A: las páginas 1-2 van siempre, con la casilla tildada y deshabilitada');
    ok(/p\. \d+-?\d* /.test(van) && /\d car\./.test(van) && /← /.test(van), 'pantalla A: cada sección muestra páginas, caracteres y apartado');
    // Con los agentes apagados «Guardar selección» anda: se pulsa el botón y el servidor contesta 200.
    const rSel = p.waitForResponse((r) => r.request().method() === 'POST' && /\/lector\/documentos\/[0-9a-f]+\/seleccion$/.test(new URL(r.url()).pathname));
    await p.click('.lm-guardar-sel');
    ok((await rSel).status() === 200, 'agentes apagados: «Guardar selección» pulsado, el servidor contesta 200');
    ok(await p.locator('.lm-aviso:not(.lm-aviso-tope)').count() === 0, 'agentes apagados: guardar la selección no deja avisos de error');
    ok(await p.evaluate(() => Array.from(document.querySelectorAll('#agentsPanelBody .ap-bloque')).map((b) => b.getAttribute('data-agente')).join(',')) === 'lector,clasificador-gamp', 'agentes apagados: Reedi va antes que Gampi');
    // Quitar y sumar cambia el contador en los caracteres de la sección.
    const lecturaContador = async () => { const t = await txt(p, '.lm-contador'); const m = /· ([\d.]+) de/.exec(t); return { n: Number(/(\d+) de \d+ secciones/.exec(t)[1]), car: Number(m[1].replace(/\./g, '')) }; };
    const fila = p.locator('.lm-secciones-van .lm-seccion', { hasText: 'Usuarios y roles' });
    const carFila = Number(/([\d.]+) car\./.exec(await fila.locator('.lm-sec-car').textContent())[1].replace(/\./g, ''));
    const c0 = await lecturaContador();
    await fila.locator('.lm-sec-casilla').uncheck();
    const c1 = await lecturaContador();
    ok(c1.n === c0.n - 1 && c0.car - c1.car === carFila, 'quitar una sección baja el contador en sus caracteres (' + carFila + ')');
    await fila.locator('.lm-sec-casilla').check();
    const c2 = await lecturaContador();
    ok(c2.n === c0.n && c2.car === c0.car, 'sumarla de vuelta restaura el contador');
    const filaIdx = p.locator('.lm-descartadas .lm-seccion', { hasText: 'Aviso legal' });
    await p.evaluate(() => { document.querySelector('.lm-descartadas').open = true; });
    await filaIdx.locator('.lm-sec-casilla').check();
    ok((await lecturaContador()).n === c0.n + 1, 'una sección que NO iba se puede sumar');
    await p.click('.lm-volver');
    await hasta(() => p.locator('.lm-doc').count());
    const lista = await txt(p, '.lm-dialogo');
    ok(/MAN-LIMS v4\.2 · 14 páginas · huella/.test(lista) && /Autorizado por .+ el \d{2}\/\d{2}\/\d{4} \d{2}:\d{2}/.test(lista) && /Datos y huella recibidos del navegador/.test(lista), 'lista: cabecera, «Autorizado por … el …» y rótulo de origen');
    ok(await p.locator('.lm-elegir').count() === 1 && !/Falta el alta/.test(lista), 'lista: «Elegir secciones» para el documento ya dado de alta');

    // «Elegir secciones» de un documento existente: mismo PDF y otro PDF.
    const elegirCon = async (buf, nombre) => {
      const [selector] = await Promise.all([p.waitForEvent('filechooser'), p.click('.lm-elegir')]);
      await selector.setFiles({ name: nombre, mimeType: 'application/pdf', buffer: buf });
    };
    const antesRed = pedidos.filter((q) => /\/reducir$/.test(new URL(q.u).pathname)).length;
    await elegirCon(pdfManualLargo(CANARIO), 'manual-aurora.pdf');
    ok(!!(await hasta(() => p.locator('.lm-contador').count(), 60000)), 'mismo PDF: vuelve la pantalla A');
    await p.click('.lm-volver'); await hasta(() => p.locator('.lm-doc').count());
    const medio = pedidos.filter((q) => /\/reducir$/.test(new URL(q.u).pathname)).length;
    await elegirCon(P.pdfSinTitulos(), 'otro.pdf');
    await hasta(() => p.locator('.lm-aviso').count());
    ok(/Este archivo no es el que se registró con el código MAN-LIMS \(la huella no coincide\)\. Elegí el mismo PDF o cargalo como documento nuevo\./.test(await txt(p, '.lm-aviso') || ''), 'otro PDF: «Este archivo no es el que se registró…»');
    ok(pedidos.filter((q) => /\/reducir$/.test(new URL(q.u).pathname)).length === medio && medio === antesRed + 1, 'otro PDF: ningún POST a reducir');

    // Documento nuevo sin títulos: aviso de partición.
    await p.click('.lm-nuevo');
    await llenar({ pdf: P.pdfSinTitulos(), nombre: 'sin-titulos.pdf', codigo: 'MAN-PLANO', titulo: 'Manual sin títulos', version: '1.0', motivo: 'Alta del manual sin títulos.', autorizo: true });
    await p.click('.lm-enviar');
    await hasta(() => p.locator('.lm-contador').count(), 60000);
    ok(/Este manual no tiene títulos reconocibles: se partió cada 5 páginas\. Revisá la selección con más cuidado\./.test(await txt(p, '.lm-dialogo') || ''), 'sin títulos: aviso de partición cada 5 páginas');
    await p.click('.lm-volver'); await hasta(() => p.locator('.lm-doc').count());

    // Páginas sin texto (se acepta con más del 80 % con texto) y tope de tamaño.
    await p.click('.lm-nuevo');
    const conBlancas = P.armarPdf({ paginas: Array.from({ length: 12 }, (_, i) => (i === 5 || i === 9) ? [] : [{ texto: 'Pagina ' + (i + 1) + ' con texto suficiente para contar como pagina con contenido.', tam: 10, y: 700 }, { texto: 'Segundo renglon de la pagina ' + (i + 1) + ' sin ningun dato real.', tam: 10, y: 680 }]) });
    await llenar({ pdf: conBlancas, nombre: 'blancas.pdf', codigo: 'MAN-BLANCAS', titulo: 'Con hojas en blanco', version: '1.0', motivo: 'Alta del manual con hojas en blanco.', autorizo: true });
    await p.click('.lm-enviar');
    await hasta(() => p.locator('.lm-contador').count(), 60000);
    ok(/Páginas sin texto: 6, 10\./.test(await txt(p, '.lm-dialogo') || ''), 'páginas sin texto: aviso «Páginas sin texto: 6, 10.»');
    await p.click('.lm-volver'); await hasta(() => p.locator('.lm-doc').count());
    await p.click('.lm-nuevo');
    await llenar({ pdf: pdfGrande(), nombre: 'grande.pdf', codigo: 'MAN-GRANDE', titulo: 'Manual grande', version: '2.0', motivo: 'Alta del manual de secciones grandes.', autorizo: true });
    await p.click('.lm-enviar');
    await hasta(() => p.locator('.lm-contador').count(), 90000);
    await p.evaluate(() => { document.querySelector('.lm-descartadas').open = true; });
    const porTope = p.locator('.lm-descartadas .lm-seccion', { hasText: 'tope de tamaño' }).first();
    ok(await porTope.count() === 1 && /tope de tamaño \d+/.test(await txt(p, '.lm-descartadas-titulo') || ''), 'tope: hay una sección fuera por «tope de tamaño» y el resumen la cuenta');
    const cT0 = await lecturaContador();
    await porTope.locator('.lm-sec-casilla').click();
    ok(await porTope.locator('.lm-sec-casilla').isChecked() === false && (await lecturaContador()).car === cT0.car, 'sumar una sección que pasa el tope no la tilda ni cambia el contador');
    ok(/Superás el tope de 60\.000 caracteres\. Quitá otra sección antes de sumar esta\./.test(await txt(p, '.lm-aviso-tope') || ''), 'sumar pasando el tope muestra el aviso del tope');
    ok(cT0.car <= 60000, 'el contador nunca supera 60.000 (' + cT0.car + ')');
    await p.click('.lm-cerrar');

    // Alta en la ficha que falla dos veces (409): aviso, «Falta el alta» y reintento desde la lista.
    await p.route('**/api/projects/*/ficha', async (ruta) => {
      if (ruta.request().method() !== 'POST') return ruta.fallback();
      await ruta.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ ok: false, reason: 'revision_cambio', error: 'La ficha cambió mientras tanto.' }) });
    });
    await abrirDialogo();
    await p.click('.lm-nuevo');
    await llenar({ pdf: pdfManualLargo(CANARIO), nombre: 'otro-manual.pdf', codigo: 'MAN-FALLA', titulo: 'Manual que falla', version: '3.0', motivo: 'Alta del manual que falla.', autorizo: true });
    const postsFicha0 = pedidos.filter((q) => q.m === 'POST' && /\/ficha$/.test(new URL(q.u).pathname)).length;
    await p.click('.lm-enviar');
    await hasta(() => p.locator('.lm-doc').count(), 60000);
    const listaF = await txt(p, '.lm-dialogo');
    ok(/El documento quedó registrado, pero no se pudo dar de alta en la ficha: La ficha cambió mientras tanto\. Reintentalo desde la lista\./.test(listaF), 'ficha con 409: aviso «El documento quedó registrado, pero no se pudo dar de alta en la ficha…»');
    ok(pedidos.filter((q) => q.m === 'POST' && /\/ficha$/.test(new URL(q.u).pathname)).length === postsFicha0 + 2, 'ficha con 409: un solo reintento (dos POST /ficha)');
    ok(/Falta el alta en «Documentos del cliente» de la ficha/.test(listaF) && await p.locator('.lm-alta-ficha').count() === 1, 'la lista muestra «Falta el alta…» y «Dar de alta en la ficha»');
    await p.unroute('**/api/projects/*/ficha');
    await p.click('.lm-alta-ficha');
    await p.fill('#lmMotivoFicha', 'Alta en la ficha tras el fallo.');
    await p.click('.lm-enviar-ficha');
    await hasta(() => p.locator('.lm-elegir').count());
    const pend = (await api('GET', PID + '/lector/documentos')).documentos.find((d) => d.codigo === 'MAN-FALLA');
    ok(!!pend && pend.en_ficha === true && await p.locator('.lm-alta-ficha').count() === 0, '«Dar de alta en la ficha» con un motivo lo resuelve (en_ficha true)');
    await p.click('.lm-cerrar');

    // B2 y A5: reducción que no responde y alta con auditoría pendiente (respuestas interceptadas)
    await p.route('**/api/projects/*/lector/documentos/*/reducir', (ruta) => ruta.abort());
    await abrirDialogo();
    await p.click('.lm-nuevo');
    await llenar({ pdf: pdfManualLargo(CANARIO), nombre: 'vence.pdf', codigo: 'MAN-VENCE', titulo: 'Manual que vence', version: '5.0', motivo: 'Alta del manual que vence.', autorizo: true });
    await p.click('.lm-enviar');
    await hasta(() => p.locator('.lm-doc').count(), 60000);
    ok(/La reducción tardó más de lo esperado\. Volvé a elegir el archivo y probá de nuevo\./.test(await txt(p, '.lm-aviso') || ''), 'reducir sin respuesta: aviso «La reducción tardó más de lo esperado…»');
    await p.unroute('**/api/projects/*/lector/documentos/*/reducir');
    await p.click('.lm-cerrar');
    await p.route('**/api/projects/*/lector/documentos', async (ruta) => {
      if (ruta.request().method() !== 'POST') return ruta.fallback();
      const r = await ruta.fetch();
      const j = await r.json();
      j.auditoria_pendiente = true;
      await ruta.fulfill({ response: r, json: j });
    });
    try {
      await abrirDialogo();
      await p.click('.lm-nuevo');
      await llenar({ pdf: pdfManualLargo(CANARIO), nombre: 'audit.pdf', codigo: 'MAN-AUDIT', titulo: 'Manual con auditoría pendiente', version: '6.0', motivo: 'Alta del manual con auditoría pendiente.', autorizo: true });
      await p.click('.lm-enviar');
      await hasta(() => p.locator('.lm-contador').count(), 60000);
      ok(/El cambio quedó guardado\. El registro de auditoría se completará más tarde\./.test(await txt(p, '.lm-aviso') || ''), 'auditoria_pendiente en el alta: el diálogo muestra el aviso de atención');
      await p.unroute('**/api/projects/*/lector/documentos');
      // M1: el aviso es de esa acción; al empezar otra carga desaparece de todas las vistas
      await p.click('.lm-volver');
      await hasta(() => p.locator('.lm-doc').count());
      await p.click('.lm-nuevo');
      await llenar({ pdf: pdfManualLargo(CANARIO), nombre: 'audit2.pdf', codigo: 'MAN-AUDIT2', titulo: 'Segundo manual sin aviso', version: '6.1', motivo: 'Alta del segundo manual.', autorizo: true });
      await p.click('.lm-enviar');
      await hasta(() => p.locator('.lm-contador').count(), 60000);
      ok(await p.locator('.lm-aviso:not(.lm-aviso-tope)').count() === 0 && !/auditoría se completará/.test(await txt(p, '.lm-dialogo') || ''), 'el aviso de auditoría pendiente no se arrastra a la carga siguiente');
      await p.click('.lm-volver');
      await hasta(() => p.locator('.lm-doc').count());
      ok(await p.locator('.lm-aviso').count() === 0, 'ni a la lista posterior');
      await p.click('.lm-cerrar');
    } finally {
      await p.unroute('**/api/projects/*/lector/documentos').catch(() => {});
    }

    // B1: sin proyecto activo no abre y avisa
    await p.evaluate(() => { window.__avisos = []; const o = window.showNotification; window.__o = o; window.showNotification = (t) => { window.__avisos.push(t); }; window.__g = window.ValidationSuite.projects.getActiveId; window.ValidationSuite.projects.getActiveId = () => null; });
    await p.click('.ap-btn-lector');
    ok(await p.locator('.lm-velo').count() === 0 && (await p.evaluate(() => window.__avisos)).includes('Elegí un proyecto'), 'sin proyecto activo: no abre el diálogo y avisa «Elegí un proyecto»');
    await p.evaluate(() => { window.showNotification = window.__o; window.ValidationSuite.projects.getActiveId = window.__g; });

    // Privacidad del canario.
    const urls = pedidos.map((q) => q.u).join('\n');
    ok(!urls.includes(CANARIO) && !(await p.evaluate(() => location.href)).includes(CANARIO), 'el canario no está en ninguna URL pedida ni en location.href');
    ok(!(await p.evaluate((c) => { let hit = false; for (const st of [localStorage, sessionStorage]) for (let i = 0; i < st.length; i++) { const k = st.key(i); if (k.includes(c) || String(st.getItem(k)).includes(c)) hit = true; } return hit; }, CANARIO)), 'el canario no está en localStorage ni sessionStorage');
    ok(!consola.some((l) => l.includes(CANARIO)) && !consola.some((l) => /Referencia interna|Descripción general/.test(l)), 'el canario ni el texto del manual aparecen en la consola');
    const log = fs.readFileSync(path.join(s.tmp, 'server.log'), 'utf8');
    ok(!log.includes(CANARIO), 'el canario no está en el log del servidor');
    ok(volcado(s.dbPath, CANARIO) === '0', 'el canario no está en la base (volcada tabla por tabla)');
    ok(volcado(s.dbPath, 'MAN-LIMS') !== '0', 'control positivo del volcado: el código del manual sí está en la base');
    ok(await p.locator('.lm-velo').count() === 0, 'cerrar el diálogo deja el documento sin .lm-velo');
    ok(errores.length === 0, 'sin errores de página ni de consola' + (errores.length ? ' ' + JSON.stringify(errores) : ''));

    // Anchos: el diálogo no desborda horizontalmente.
    for (const ancho of [1600, 1280]) {
      await p.setViewportSize({ width: ancho, height: 900 });
      await esperar(500);
      await p.click('.ap-btn-lector');
      await hasta(() => p.locator('.lm-doc').count());
      const medida = await p.evaluate(() => { const d = document.querySelector('.lm-dialogo'); return { ancho: d.getBoundingClientRect().width, desborde: d.scrollWidth > d.clientWidth, pagina: document.documentElement.scrollWidth > window.innerWidth }; });
      ok(!medida.desborde && !medida.pagina && medida.ancho <= ancho, 'a ' + ancho + ' px el diálogo no desborda (mide ' + Math.round(medida.ancho) + ')');
      await p.click('.lm-cerrar');
    }
  } catch (e) {
    console.log('FALLA excepción: ' + (e && e.stack || e)); fallos++;
  } finally {
    if (browser) await browser.close().catch(() => {});
    ok(await s.detener(), 'servidor detenido (puerto ' + s.port + ' sin escucha)');
  }
  console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
  process.exit(fallos ? 1 : 0);
})();
