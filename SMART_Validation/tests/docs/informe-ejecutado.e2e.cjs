// Informe de pruebas ejecutadas (js/pdf-exportacion.js, variante C): dictamen en la pagina 2, bloque por caso, UNA hoja por captura
// con su tabla de contexto y la huella SHA-256 completa, captura vertical con la tabla al costado, textos largos sin recortar,
// nada fuera de los margenes, texto de usuario como texto (nunca HTML) y las tres salidas (prueba, carpeta y proyecto).
// Sin servidor ni puertos: UN Chromium sin cabeza con los scripts reales, datos ficticios y capturas sinteticas.
const fs = require('fs');
const os = require('os');
const path = require('path');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const E = require('./_informe-evidencias-base.cjs');
const X = require('./_informe-ejecutado-base.cjs');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const info = (m) => console.log('INFO ' + m);
const norm = (s) => String(s).replace(/\s+/g, ' ');

function sinDesborde(pdfPath) {
  const pal = E.palabrasConPosicion(pdfPath);
  if (!pal) return null;
  const malos = [];
  for (const w of pal) {
    if (w.x0 < 41 || w.x1 > 841.89 - 41) malos.push(`p${w.p} "${w.t}" x ${w.x0}-${w.x1}`);
    else if (w.y0 < 595.28 - 50 && w.y1 > 595.28 - 50 + 1) malos.push(`p${w.p} "${w.t}" pisa el pie (y ${w.y0}-${w.y1})`);
  }
  return malos;
}

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_ejecutado_'));
  if (!E.bin('pdftotext')) { info('AVISO: no hay pdftotext (poppler); no se puede leer el PDF'); process.exit(0); }
  let h;
  try {
    h = await E.abrir({ docs: false });
    const ids = await X.sembrarEjecutado(h.page, { estres: true });
    await X.instalarServicios(h.page);
    const guardar = (k, r) => { const f = path.join(tmp, k + '.pdf'); fs.writeFileSync(f, Buffer.from(r.b64, 'base64')); return f; };
    const paginas = (f) => E.textoPorPagina(f);
    const sha = (uri) => crypto.createHash('sha256').update(Buffer.from(uri.slice(uri.indexOf(',') + 1), 'base64')).digest('hex');

    // ---- una prueba con foto vertical y observacion (TC-OQ-002): dictamen, bloque, 3 hojas y conclusion ----
    const rp = await X.exportar(h.page, 'prueba', 'test_2_x');
    ok(rp.ok === true && !rp.sinPdf && !rp.alerts.length, 'prueba: se genera sin error ' + JSON.stringify(rp.alerts));
    const fp = guardar('prueba', rp);
    const pp = paginas(fp);
    ok(pp.length === 7, `prueba de 3 capturas: 7 paginas = portada + dictamen + bloque + 3 hojas + conclusion (salieron ${pp.length})`);
    ok(/DICTAMEN/.test(norm(pp[1]).slice(0, 400)) && /Cumple con.*observaciones/.test(norm(pp[1])), 'prueba: la pagina 2 es el dictamen y propone "Cumple con observaciones"');
    ok(/RESULTADO PROPUESTO POR EL SISTEMA/.test(pp[1]) && /Pendiente de confirmaci/.test(pp[1]), 'prueba: el resultado figura como propuesto por el sistema, pendiente de confirmacion');
    ok(/URS-003/.test(pp[1]) && /RA-003/.test(pp[1]) && /TC-OQ-002/.test(pp[1]) && /Registro de muestras con datos m/.test(pp[1]), 'prueba: la matriz muestra requisito (con su descripcion), riesgo, caso y resultado');
    ok(/TC-OQ-002 .*Registro de muestra desde el celular/.test(pp[2]) && /PASA CON OBSERVACIONES/.test(pp[2]) && /Requisito URS-003/.test(pp[2]) && /Riesgo RA-003 \(MEDIO\)/.test(pp[2]) && /Ejecut. Analista 1/.test(pp[2]), 'prueba: el bloque lleva codigo, titulo, resultado, requisito, riesgo y quien ejecuto');
    ok(/PASO Y ACCI/.test(pp[2]) && /ESPERADO/.test(pp[2]) && /OBTENIDO/.test(pp[2]) && /CAPTURA/.test(pp[2]) && (pp[2].match(/SHA-256 [0-9a-f]{12}/g) || []).length === 3, 'prueba: una fila por paso con las columnas fijas y el comienzo de la huella de cada captura');
    const sheets = pp.filter((t) => /TC-OQ-002 . PASO #\d{3}/.test(t));
    ok(sheets.length === 3, `prueba: una hoja por captura (3 hojas con su titulo, ${sheets.length} halladas)`);
    const imgs = await h.page.evaluate(() => Object.assign({}, window.__imgs));
    const t2 = JSON.parse(await h.page.evaluate(() => localStorage.getItem('vscTestsData_v3'))).tests.find((t) => t.id === 'test_2_x');
    t2.evidences.forEach((ev, i) => {
      const uri = imgs['test_2_x_evidence_' + ev.uid];
      const esperada = sha(uri);
      const hoja = sheets[i] || '';
      ok(hoja.includes(esperada), `prueba: la hoja del paso ${i + 1} lleva la huella SHA-256 COMPLETA (64 caracteres) de la imagen`);
      ok(/Fecha y hora/.test(hoja) && /Subida por\s+Analista 1/.test(hoja) && /30\/11\/2026, \d\d:\d\d:\d\d/.test(hoja), `prueba: la hoja del paso ${i + 1} lleva fecha y hora completas y quien la subio`);
    });
    ok(/Observaciones\s+OBS-001/.test(sheets[0]) && /Descripci.n/.test(sheets[0]) && /Criterio/.test(sheets[0]), 'prueba: la tabla de contexto incluye descripcion, criterio y observaciones');
    ok(/720 x 1280 px/.test(sheets[1]), 'prueba: la hoja de la foto vertical existe y es una sola pagina (con su tabla al costado)');
    // ni indice de huellas completas en el informe: cada huella aparece solo en su hoja (y a lo sumo 12 caracteres en el bloque)
    const todo = norm(pp.join(' '));
    const huellas = t2.evidences.map((ev) => sha(imgs['test_2_x_evidence_' + ev.uid]));
    ok(huellas.every((x) => todo.split(x).length - 1 === 1), 'prueba: no hay indice de huellas completas: cada huella completa aparece una sola vez (en su hoja)');
    const evDe = (hoja) => (norm(hoja).match(/Evidencia (EV-\d{3}) Caso . paso (TC-OQ-\d{3} #\d{3})/) || []).slice(1).join(' ');
    const evPrueba = sheets.map(evDe);
    ok(evPrueba.every((x) => /^EV-\d{3} TC-OQ-002 #\d{3}$/.test(x)) && (pp[2].match(/EV-\d{3} . TC-OQ-002 #\d{3}/g) || []).length === 3, 'prueba: la ficha y la tabla de contexto muestran EV-### y, aparte, "Caso . paso" (' + evPrueba.join(' | ') + ')');
    const desb = sinDesborde(fp);
    if (desb) ok(desb.length === 0, 'prueba: nada se sale de los margenes ni pisa el pie' + (desb.length ? ': ' + desb.slice(0, 3).join(' | ') : ''));

    // origen de la huella: la mitad viene del indice del servidor y la otra se calcula (nota del dictamen)
    ok(/Huella SHA-256 de cada captura.*del servidor.*calculadas al exportar/.test(norm(pp[1])), 'prueba: el dictamen dice de donde sale la huella (servidor o calculada)');
    const nSrv = Number((norm(pp[1]).match(/: (\d+) del servidor/) || [])[1]), nCalc = Number((norm(pp[1]).match(/(\d+) calculadas/) || [])[1]);
    ok(nSrv + nCalc === 3 && nSrv >= 1 && nCalc >= 1, `prueba: ${nSrv} del servidor + ${nCalc} calculadas = 3 capturas`);

    // ---- una prueba que no pasa con NCR cerrada y limitacion aceptada ----
    const rl = await X.exportar(h.page, 'prueba', 'test_4_x');
    const pl = paginas(guardar('limitacion', rl));
    ok(/Cumple con.*limitaciones.*aceptadas/.test(norm(pl[1])) && /NC-001/.test(pl[1]) && /Cerrado, limitaci.n aceptada/.test(norm(pl[1])), 'prueba con NO PASA y NCR cerrada que acepta la limitacion: "Cumple con limitaciones aceptadas" y muestra la NCR');
    ok(/URS-005/.test(pl[1]) && /URS-006/.test(pl[1]), 'prueba con dos requisitos: la matriz lleva una fila por requisito');
    ok(/Cuando una CAPA|Un desv.o se asocia a un caso por el campo "TC Ref"/.test(norm(pl[1])) && /hallazgo del NCR no se asocia/.test(norm(pl[1])), 'prueba: el dictamen explica como se asocia un desvio a un caso y cuantos hallazgos no se pudieron asociar');

    // ---- un caso que no pasa y no tiene NCR ----
    const rn = await X.exportar(h.page, 'prueba', 'test_3_x');
    const pn = paginas(guardar('sin-ncr', rn));
    ok(/No cumple/.test(pn[1]) && /TC-OQ-003/.test(pn[1]) && /Sin NCR vinculada/.test(pn[1]), 'prueba que no pasa y sin NCR: "No cumple" y lo marca "Sin NCR vinculada"');

    // ---- carpeta: dictamen de todos los casos, bloque por caso y una hoja por captura ----
    const rc = await X.exportar(h.page, 'carpeta', 'group_1_a');
    ok(rc.ok === true && !rc.sinPdf, 'carpeta: se genera sin error ' + JSON.stringify(rc.alerts));
    const fc = guardar('carpeta', rc);
    const pc = paginas(fc);
    ok(/DICTAMEN DE LA CARPETA/.test(norm(pc[1]).slice(0, 400)) && /No cumple/.test(pc[1]) && /TC-OQ-003/.test(pc[1]), 'carpeta: la pagina 2 es el dictamen de la carpeta ("No cumple" por TC-OQ-003)');
    ok(['TC-OQ-001', 'TC-OQ-002', 'TC-OQ-003', 'TC-OQ-004', 'TC-OQ-005', 'TC-OQ-006', 'TC-OQ-007', 'TC-OQ-008'].every((t) => new RegExp(t).test(pc[1])), 'carpeta: la matriz de la pagina 2 lleva los 8 casos');
    const nEv = t2 && JSON.parse(await h.page.evaluate(() => localStorage.getItem('vscTestsData_v3'))).tests.reduce((s, t) => s + t.evidences.length, 0);
    const hojasC = pc.filter((t) => /TC-OQ-\d{3} . PASO #\d{3}/.test(t));
    ok(hojasC.length === nEv, `carpeta: una hoja por captura (${nEv} esperadas, ${hojasC.length} halladas): ninguna se parte en dos paginas`);
    const hojaSinHuella = hojasC.filter((t) => !/SHA-256\s+[0-9a-f]{64}/.test(norm(t)) && !/Tabla de datos|No disponible|Tabla/.test(t));
    ok(hojaSinHuella.length === 0, 'carpeta: toda hoja con imagen lleva su huella completa (' + hojaSinHuella.length + ' sin huella)');
    const desbC = sinDesborde(fc);
    if (desbC) ok(desbC.length === 0, 'carpeta: nada se sale de los margenes ni pisa el pie' + (desbC.length ? ': ' + desbC.slice(0, 4).join(' | ') : ''));
    // textos largos completos
    const tc = norm(pc.join(' '));
    ok(tc.includes('FINDESC') && tc.includes('FINOBS') && tc.includes('FINVERT') && tc.includes('FINVOBS'), 'carpeta: descripciones y observaciones largas (apaisada y vertical) aparecen completas');
    ok(['<b>con</b>', '<script>alert(1)</script>', '<img', 'onerror=alert(1)>', '<b>esperado</b>'].every((x) => tc.includes(x)), 'carpeta: el texto de usuario con HTML sale como texto');
    ok(rc.alerts.length === 0, 'carpeta: el texto con HTML no dispara nada (' + rc.alerts.length + ' alertas)');
    ok(/Este caso no tiene|Imagen no disponible/.test(tc) && /Tabla de datos/.test(tc), 'carpeta: la captura faltante dice "Imagen no disponible" y la tabla de datos sale en su hoja');
    // caso de 16 pasos: letra pareja y sin partir mal (encabezado repetido si pasa a otra hoja)
    const bloque6 = pc.filter((t) => /TC-OQ-006 . Caso con muchos pasos/.test(t));
    ok(bloque6.length >= 1, `carpeta: el caso de 16 pasos sale (en ${bloque6.length} pagina/s)`);
    if (bloque6.length > 1) ok(bloque6.every((t) => /PASO Y ACCI/.test(t)), 'carpeta: el caso largo se parte entre filas y repite el encabezado en cada hoja');
    info('carpeta: ' + pc.length + ' paginas; el caso de 16 pasos ocupa ' + bloque6.length);
    // ninguna pagina vacia (solo encabezado y pie)
    const vacias = pc.map((t, i) => [i + 1, norm(t).length]).filter(([i, n]) => i > 1 && n < 140);
    ok(vacias.length === 0, 'carpeta: sin hojas vacias' + (vacias.length ? ' (' + JSON.stringify(vacias) + ')' : ''));

    // ---- proyecto ----
    const rr = await X.exportar(h.page, 'proyecto');
    ok(rr.ok === true && !rr.sinPdf, 'proyecto: se genera sin error ' + JSON.stringify(rr.alerts));
    const pr = paginas(guardar('proyecto', rr));
    ok(/DICTAMEN Y TRAZABILIDAD/.test(norm(pr[1]).slice(0, 400)) && /No cumple/.test(pr[1]), 'proyecto: la pagina 2 es el dictamen con la trazabilidad (despues de la portada)');
    ok(pr.filter((t) => /TC-OQ-\d{3} . PASO #\d{3}/.test(t)).length === nEv, 'proyecto: una hoja por captura');
    const evProyecto = pr.filter((t) => /TC-OQ-002 . PASO #\d{3}/.test(t)).map(evDe);
    ok(evProyecto.join() === evPrueba.join() && evPrueba.every((x) => !/^EV-001 /.test(x)), 'el EV-### de cada captura de la prueba es el mismo en el informe de la prueba y en el del proyecto (' + evProyecto.join(' | ') + ')');

    // ---- sin documento NCR: no se inventan desvios ----
    await X.sembrarEjecutado(h.page, { sinNcr: true });
    await X.instalarServicios(h.page);
    const rs = await X.exportar(h.page, 'prueba', 'test_4_x');
    const ps = paginas(guardar('sin-documento-ncr', rs));
    ok(/No cumple/.test(ps[1]) && /No hay un documento NCR cargado/.test(norm(ps[1])) && /No determinado/.test(ps[1]), 'sin documento NCR: el caso que no pasa queda sin justificar ("No cumple"), dice que los desvios no se pueden determinar');

    // ---- cumple con limitaciones aceptadas en la carpeta (sin el caso que falla sin NCR) ----
    await X.sembrarEjecutado(h.page, { sinFallaSinNcr: true });
    await X.instalarServicios(h.page);
    const rcl = await X.exportar(h.page, 'carpeta', 'group_1_a');
    const pcl = paginas(guardar('carpeta-limitaciones', rcl));
    ok(/Cumple con.*limitaciones.*aceptadas/.test(norm(pcl[1])), 'carpeta sin el fallo sin NCR: "Cumple con limitaciones aceptadas"');

    // ---- confirmacion del dictamen por el administrador (la carpeta cubre TODO el protocolo del ejemplo) ----
    await X.sembrarEjecutado(h.page, {});
    await X.instalarServicios(h.page);
    const marcaP = await h.page.evaluate(() => { const s = JSON.parse(localStorage.getItem('vscTestsData_v3')); return _pdfInfoProtocolos(s, s.tests, {})[0].marca; });
    const propuesto = await h.page.evaluate(() => { const s = JSON.parse(localStorage.getItem('vscTestsData_v3')); return _pdfInfoProtocolos(s, s.tests, {})[0].dictamen.clave; });
    ok(propuesto === 'NO_CUMPLE', 'ejemplo: el sistema propone "No cumple" (hay un caso que no pasa sin NCR)');
    const conCarpeta = async (confs, nombre) => { await h.page.evaluate((c) => { window.__confs = c; }, confs); return paginas(guardar(nombre, await X.exportar(h.page, 'carpeta', 'group_1_a'))); };
    const COMO = { porNombre: 'Ana Revisora', cuando: Math.floor(Date.parse('2026-12-05T14:20:00-03:00') / 1000) };
    const qc = await conCarpeta({ proto1: Object.assign({ valor: 'NO_CUMPLE', propuesto: 'NO_CUMPLE', comentario: '', base: marcaP }, COMO) }, 'conf-igual');
    ok(/DICTAMEN CONFIRMADO POR EL ADMINISTRADOR/.test(norm(qc[1])) && /Dictamen confirmado por Ana Revisora el \d\d\/\d\d\/\d{4} a las \d\d:\d\d/.test(norm(qc[1])) && /Coincide con el resultado propuesto/.test(norm(qc[1])) && !/Pendiente de confirmaci/.test(norm(qc[1])), 'confirmado igual al propuesto: el informe dice "Dictamen confirmado por <nombre> el <fecha>" y que coincide');
    const qd = await conCarpeta({ proto1: Object.assign({ valor: 'CUMPLE_LIMITACIONES', propuesto: 'NO_CUMPLE', comentario: 'Se acepta el fallo del cálculo con el control manual.', base: marcaP }, COMO) }, 'conf-distinto');
    ok(/DICTAMEN CONFIRMADO POR EL ADMINISTRADOR/.test(norm(qd[1])) && /Cumple con/.test(norm(qd[1])) && /limitaciones aceptadas/.test(norm(qd[1])) && /Resultado propuesto por el sistema: No cumple/.test(norm(qd[1])) && /Se acepta el fallo del c.lculo con el control manual/.test(norm(qd[1])), 'confirmado distinto del propuesto: muestra los dos y el comentario');
    ok(!/Protocolo POQ-EJ-001: resultado propuesto/.test(norm(qd[1])), 'cuando la carpeta es el protocolo entero no repite la linea por protocolo');
    const qa = await conCarpeta({ proto1: Object.assign({ valor: 'CUMPLE', propuesto: 'CUMPLE', comentario: '', base: 'abc123' }, COMO) }, 'conf-desactualizada');
    ok(/RESULTADO PROPUESTO POR EL SISTEMA/.test(norm(qa[1])) && /desactualizada/.test(norm(qa[1])) && /confirmar de nuevo/.test(norm(qa[1])) && !/DICTAMEN CONFIRMADO POR EL ADMINISTRADOR/.test(norm(qa[1])), 'resultados cambiados despues de confirmar: vuelve el propuesto con el aviso de desactualizada');
    const qn = await conCarpeta(null, 'conf-sin-servidor');
    ok(/Pendiente de confirmaci/.test(norm(qn[1])) && /No se pudo consultar la confirmaci/.test(norm(qn[1] + ' ' + (qn[2] || ''))), 'sin poder consultar al servidor: propuesto pendiente y la nota lo dice');
    // una prueba sola: el dictamen del protocolo aparece en la tabla por protocolo (el informe cubre solo una parte)
    await h.page.evaluate((c) => { window.__confs = c; }, { proto1: Object.assign({ valor: 'NO_CUMPLE', propuesto: 'NO_CUMPLE', comentario: '', base: marcaP }, COMO) });
    const qt = paginas(guardar('conf-prueba-sola', await X.exportar(h.page, 'prueba', 'test_2_x')));
    ok(/Protocolo POQ-EJ-001 . Protocolo de Calificaci.n Operativa: resultado propuesto/.test(norm(qt[1])) && /Dictamen confirmado por Ana Revisora/.test(norm(qt[1])) && /cubre solo una parte/.test(norm(qt[1])) && /RESULTADO PROPUESTO POR EL SISTEMA/.test(norm(qt[1])), 'prueba suelta: el resultado propuesto es el de la prueba y el protocolo muestra su confirmacion en una linea aparte');
    await h.page.evaluate(() => { window.__confs = undefined; });

    ok(h.logs.length === 0, 'sin errores de pagina' + (h.logs.length ? ': ' + h.logs[0] : ''));
  } catch (e) { console.log('FALLA excepcion: ' + (e && e.stack || e)); fallos++; }
  finally {
    if (h) await h.browser.close().catch(() => {});
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (_) { /* nada */ }
  }
  console.log(fallos ? 'informe-ejecutado: FALLARON ' + fallos : 'informe-ejecutado: TODO OK');
  process.exit(fallos ? 1 : 0);
})();
