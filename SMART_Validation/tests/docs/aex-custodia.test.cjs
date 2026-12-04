// Logica pura del AEX (registro de custodia): identificadores, controles de completitud, historia y manifiesto.
// Sin servidor ni navegador. Datos inventados.   Uso: node tests/docs/aex-custodia.test.cjs
const path = require('path');
const crypto = require('crypto');
const C = require(path.resolve(__dirname, '..', '..', 'js', 'validation-suite', 'core', 'aex-custodia.js'));

let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };
const sha = (s) => crypto.createHash('sha256').update(s).digest('hex');
const sha256Texto = async (t) => sha(t);

const ev = (o) => Object.assign({ cid: 'p_' + (o.tcId || 'x') + '_evidence_' + Math.random().toString(36).slice(2, 8), tcId: 'TC-OQ-001', paso: 1,
  hash: sha(String(Math.random())), hashVerificado: true, origen: 'pc' }, o);

(async () => {
  // ---- identificadores
  {
    const entrada = [ev({ tcId: 'TC-OQ-010', paso: 1 }), ev({ tcId: 'TC-OQ-002', paso: 2 }), ev({ tcId: 'TC-OQ-002', paso: null }), ev({ tcId: 'TC-OQ-002', paso: 1 })];
    const copia = JSON.stringify(entrada);
    const r = C.asignarIdentificadores(entrada);
    ok(JSON.stringify(entrada) === copia, 'asignarIdentificadores no modifica la entrada');
    ok(r.map((e) => e.id).join() === 'EV-001,EV-002,EV-003,EV-004', 'identificadores consecutivos EV-001..EV-004');
    ok(r.map((e) => e.tcId + '/' + e.paso).join() === 'TC-OQ-002/1,TC-OQ-002/2,TC-OQ-002/null,TC-OQ-010/1', 'orden por caso (natural: 2 antes que 10), paso y sin paso al final del caso');
    const dos = C.asignarIdentificadores(entrada.slice().reverse());
    ok(dos.map((e) => e.tcId + '/' + e.paso).join() === r.map((e) => e.tcId + '/' + e.paso).join(), 'el orden no depende del orden de carga (salvo empates)');
    const mil = C.asignarIdentificadores(Array.from({ length: 1200 }, () => ev({})));
    ok(mil[0].id === 'EV-0001' && mil[1199].id === 'EV-1200', 'con mas de 999 evidencias el ancho crece (EV-0001)');
  }

  // ---- paso de referencia, origen, formatos
  ok(C.pasoDeReferencia('Paso 3') === 3 && C.pasoDeReferencia('TC-OQ-001 / paso 12') === 12 && C.pasoDeReferencia('') === null && C.pasoDeReferencia('criterio 2') === null, 'pasoDeReferencia lee solo «paso N»');
  ok(C.origenDe({ sourceType: 'mobile-camera' }) === 'celular' && C.origenDe({ sourceType: 'mobile-gallery' }) === 'celular', 'origen: foto de celular');
  ok(C.origenDe({ exif: { originalFileName: 'a.png' } }) === 'archivo' && C.origenDe({}) === 'pc' && C.origenDe(null) === 'pc', 'origen: archivo subido y captura de PC');
  ok(C.tamanoLegible(12700) === '12,4 KB' && C.tamanoLegible(null) === '—', 'tamano legible con coma decimal');
  ok(/^\d\d\/\d\d\/\d{4} \d\d:\d\d:\d\d$/.test(C.fechaHora(1764000000000)) && C.fechaHora(null) === '—' && /^\d\d\/\d\d\/2025/.test(C.fechaHora(1764000000, true)), 'fecha y hora legible (milisegundos o segundos)');

  // ---- controles: todo conforme
  const pasos = [{ tcId: 'TC-OQ-001', paso: 1 }, { tcId: 'TC-OQ-001', paso: 2 }];
  const buenas = C.asignarIdentificadores([ev({ paso: 1 }), ev({ paso: 2 })]);
  let cs = C.controles(buenas, pasos);
  const por = (cs0, k) => cs0.find((c) => c.clave === k);
  ok(cs.length === 5 && cs.every((c) => c.estado === 'Conforme'), 'con datos completos los 5 controles dan Conforme');
  ok(por(cs, 'pasosSinEvidencia').resultado === '2 de 2' && por(cs, 'huellaRecalculada').resultado === '2 de 2' && por(cs, 'fotosCelular').resultado === 'ninguna', 'resultados «n de m»');

  // ---- controles: cada problema por separado
  const h = sha('misma');
  const mal = C.asignarIdentificadores([
    ev({ tcId: 'TC-OQ-002', paso: 1, hash: h }),                       // repetida
    ev({ tcId: 'TC-OQ-002', paso: null, hash: h }),                    // repetida y sin paso
    ev({ tcId: 'TC-OQ-002', paso: 9 }),                                // paso que el caso no tiene
    ev({ tcId: 'TC-OQ-002', paso: 2, hashVerificado: false }),         // huella distinta
    ev({ tcId: 'TC-OQ-002', paso: 3, hashVerificado: null }),          // sin comparar
    ev({ tcId: 'TC-OQ-002', paso: 4, hash: null, hashVerificado: null }), // sin imagen
    ev({ tcId: 'TC-OQ-002', paso: 5, origen: 'celular', hashVerificado: true }),
    ev({ tcId: 'TC-OQ-002', paso: 6, origen: 'celular', hashVerificado: false })
  ]);
  const esp = [1, 2, 3, 4, 5, 6, 7].map((p) => ({ tcId: 'TC-OQ-002', paso: p }));   // el paso 7 no tiene evidencia
  cs = C.controles(mal, esp);
  ok(por(cs, 'pasosSinEvidencia').estado === 'Revisar' && por(cs, 'pasosSinEvidencia').resultado === '6 de 7' && /TC-OQ-002 · paso 7/.test(por(cs, 'pasosSinEvidencia').detalle), 'paso sin evidencia: Revisar y nombra el paso');
  ok(por(cs, 'evidenciasSinPaso').estado === 'Revisar' && /EV-00\d \(TC-OQ-002 · sin paso\)/.test(por(cs, 'evidenciasSinPaso').detalle) && por(cs, 'evidenciasSinPaso').resultado === '6 de 8', 'evidencia sin paso y con paso inexistente: Revisar');
  ok(por(cs, 'huellasRepetidas').estado === 'Revisar' && /tienen la misma huella/.test(por(cs, 'huellasRepetidas').detalle) && por(cs, 'huellasRepetidas').resultado === '6 de 8', 'huella repetida: Revisar y dice cuales');
  ok(por(cs, 'huellaRecalculada').estado === 'Revisar' && /no coincide/.test(por(cs, 'huellaRecalculada').detalle) && /sin comparar/.test(por(cs, 'huellaRecalculada').detalle) && /sin imagen/.test(por(cs, 'huellaRecalculada').detalle), 'huella: distinta, sin comparar y sin imagen se distinguen');
  ok(por(cs, 'fotosCelular').estado === 'Revisar' && por(cs, 'fotosCelular').resultado === '1 de 2', 'foto de celular sin verificar: Revisar');
  ok(C.resumen(mal, { filas: [] }, cs).puntosARevisar === 5, 'el resumen cuenta los puntos a revisar');
  ok(C.controles(buenas, []).find((c) => c.clave === 'pasosSinEvidencia').estado === 'Revisar', 'sin pasos cargados no se afirma que esta todo bien (Revisar, no comprobable)');
  ok(C.controles([], pasos).find((c) => c.clave === 'pasosSinEvidencia').resultado === '0 de 2', 'sin evidencias: 0 de 2 pasos');

  // ---- historia
  const cidAId = { p_t1_evidence_u1: 'EV-001', p_t1_evidence_u2: 'EV-002', p_t2_evidence_u3: 'EV-003' };
  const ctx = { cidAId, casoDePrueba: { t1: 'TC-OQ-001', t2: 'TC-OQ-002' } };
  const eventos = [
    { accion: 'evidence_replace', cuando: 100, quien: 'Ana', n: 1, sin_detalle: 0, items: [{ id: 'p_t1_evidence_u1', prueba: 't1', huella_anterior: 'aaaaaaaaaaaa', huella_nueva: 'bbbbbbbbbbbb' }] },   // en ejecucion: no figura
    { accion: 'execution_finalize', cuando: 200, quien: 'Ana', prueba: 't1', prueba_id: 't1' },
    { accion: 'entity_reopened', cuando: 300, quien: 'Ana', tipo: 'tests', entidad: 't1', entidad_id: 't1' },
    { accion: 'evidence_replace', cuando: 400, quien: 'Beto', n: 2, sin_detalle: 1, items: [{ id: 'p_t1_evidence_u2', prueba: 't1', huella_anterior: 'cccccccccccc', huella_nueva: 'dddddddddddd' }] },   // tras finalizar: figura
    { accion: 'evidence_replace', cuando: 410, quien: 'Beto', n: 1, sin_detalle: 0, items: [{ id: 'p_t2_evidence_u3', prueba: 't2', huella_anterior: '111111111111', huella_nueva: '222222222222' }] },   // t2 nunca finalizada: no figura
    { accion: 'evidence_delete', cuando: 500, quien: 'Beto', id: 'p_t1_evidence_u9', prueba: 't1', prueba_id: 't1', huella: 'eeeeeeeeeeee' },
    { accion: 'evidence_delete', cuando: 510, quien: null, id: 'p_t2_evidence_u8', prueba: 't2', prueba_id: 't2', huella: 'ffffffffffff' }   // t2 nunca finalizada: no figura
  ];
  let hs = C.historia(eventos, ctx);
  ok(C.MODO_HISTORIA === 'tras-finalizacion' && hs.modo === 'tras-finalizacion', 'el modo por defecto es «tras-finalizacion»');
  ok(hs.filas.length === 2, 'solo figuran el reemplazo y la retirada hechos tras finalizar y reabrir (' + hs.filas.length + ')');
  ok(hs.filas[0].accion === 'Reemplazada' && hs.filas[0].ev === 'EV-002' && hs.filas[0].caso === 'TC-OQ-001' && hs.filas[0].anterior === 'cccccccccccc' && hs.filas[0].nueva === 'dddddddddddd' && hs.filas[0].quien === 'Beto', 'reemplazo: evidencia, caso, quien y las huellas de 12 caracteres tal cual');
  ok(hs.filas[1].accion === 'Retirada' && hs.filas[1].ev === '(retirada)' && hs.filas[1].anterior === 'eeeeeeeeeeee' && hs.filas[1].nueva === null, 'retirada: sin inventar la huella nueva');
  ok(hs.sinDetalle === 1 + 0 + 0 || hs.sinDetalle === 1, 'cuenta lo que el registro de auditoria no permite identificar (' + hs.sinDetalle + ')');
  ok(!hs.filas.some((f) => /motivo/i.test(JSON.stringify(f))), 'la historia no lleva motivo');
  hs = C.historia(eventos, ctx, 'todos');
  ok(hs.filas.length === 5, 'modo «todos»: 5 filas, tambien los hechos mientras se ejecutaba (' + hs.filas.length + ')');
  hs = C.historia(eventos, ctx, 'apagada');
  ok(hs.filas.length === 0 && hs.modo === 'apagada', 'modo «apagada»: sin filas');
  // sin ninguna finalizacion en el registro no aparece nada (y no se inventa)
  hs = C.historia(eventos.filter((e) => !/finalize|reopened/.test(e.accion)), ctx);
  ok(hs.filas.length === 0, 'sin eventos de finalizacion no hay historia');
  // finalizacion por el canal de snapshot (entity_finalized de una prueba) tambien cuenta
  hs = C.historia([{ accion: 'entity_finalized', cuando: 1, tipo: 'tests', entidad: 't2', entidad_id: 't2' }].concat(eventos.slice(4, 5)), ctx);
  ok(hs.filas.length === 1 && hs.filas[0].ev === 'EV-003', 'entity_finalized de la prueba habilita la historia de esa prueba');
  // finalizar OTRA cosa (una carpeta) no habilita la prueba
  hs = C.historia([{ accion: 'entity_finalized', cuando: 1, tipo: 'groups', entidad: 'g1', entidad_id: 'g1' }].concat(eventos.slice(4, 5)), ctx);
  ok(hs.filas.length === 0, 'finalizar una carpeta no cuenta como finalizar la prueba');
  // id recortado por la auditoria: se resuelve solo si es unico
  ok(C.resolverId('p_t1_evidence_u', ['p_t1_evidence_u1', 'p_t1_evidence_u2']) === null && C.resolverId('p_t1_evidence_u1', ['p_t1_evidence_u1']) === 'p_t1_evidence_u1' && C.resolverId('p_t3', ['p_t3_evidence_a']) === 'p_t3_evidence_a', 'un id recortado se resuelve solo si coincide con uno unico');
  // retirada de todo
  hs = C.historia([{ accion: 'execution_finalize', cuando: 1, prueba_id: 't1' }, { accion: 'evidence_delete_all', cuando: 2, quien: 'Ana' }], ctx);
  ok(hs.filas.length === 1 && hs.filas[0].accion === 'Retiradas todas', 'borrado de todo el proyecto despues de una finalizacion figura');

  // ---- manifiesto
  {
    const evs = C.asignarIdentificadores([ev({ tcId: 'TC-OQ-002', paso: 1, hash: 'b'.repeat(64) }), ev({ tcId: 'TC-OQ-001', paso: 1, hash: 'a'.repeat(64) }), ev({ tcId: 'TC-OQ-003', paso: 1, hash: null })]);
    const t = C.manifiestoTexto(evs);
    ok(t === 'EV-001 ' + 'a'.repeat(64) + '\nEV-002 ' + 'b'.repeat(64) + '\n', 'manifiesto: una linea «identificador huella» por evidencia con huella, en orden de identificador');
    const h1 = await C.huellaManifiesto(evs, sha256Texto);
    ok(h1 === sha(t) && /^[0-9a-f]{64}$/.test(h1), 'la huella del conjunto es el SHA-256 de ese texto');
    const cambiada = evs.map((e) => Object.assign({}, e)); cambiada[0].hash = 'c'.repeat(64);
    ok((await C.huellaManifiesto(cambiada, sha256Texto)) !== h1, 'si cambia una huella, cambia la del conjunto');
    const barajada = evs.slice().reverse();
    ok((await C.huellaManifiesto(barajada, sha256Texto)) === h1, 'no depende del orden en que se le pasen las evidencias');
  }

  // ---- referencia de la evidencia: «paso N», criterio, texto libre o nada (caso con y sin procedimiento)
  {
    const CRIT = ['El servicio inicia sin errores.', 'La version instalada coincide con la especificada.', 'Los permisos del directorio son los definidos'];
    const e1 = (criterioRef, n) => ({ cid: 'c' + n, criterioRef, image: null, hash: sha('h' + n), hashVerificado: true });
    const r = C.construir({ pruebas: [
      { testId: 'iq', tcId: 'TC-IQ-001', pasos: [], criterios: CRIT, evidencias: [
        e1(CRIT[1], 1), e1('  la version INSTALADA coincide con la especificada ', 2), e1('Criterio 3', 3), e1('', 4), e1('Observacion libre del ejecutor', 5),
        e1('<script>alert(1)</script> ' + 'x'.repeat(80), 6)] },
      { testId: 'iq1', tcId: 'TC-IQ-002', pasos: [], criterios: ['Unico criterio.'], evidencias: [e1('unico criterio', 7), e1('Criterio aceptación', 8)] },
      { testId: 'oq', tcId: 'TC-OQ-001', pasos: [1, 2, 3], criterios: ['Todo conforme'], evidencias: [e1('Paso 2', 9), e1('', 10), e1('Criterio aceptación', 11), e1('todo conforme', 12)] }
    ] });
    const por = (tc, i) => r.evidencias.filter((e) => e.tcId === tc)[i];
    const iq = (i) => por('TC-IQ-001', i);
    ok(iq(0).refTxt === 'criterio 2' && iq(1).refTxt === 'criterio 2', 'IQ: el texto completo del criterio (tolerante a espacios y mayusculas) da «criterio N»');
    ok(iq(2).refTxt === 'criterio 3', 'IQ: «Criterio 3» da «criterio 3»');
    ok(!iq(3).refTxt && iq(3).referencia === 'TC-IQ-001', 'IQ sin referencia: solo el caso, nunca «sin paso»');
    ok(iq(4).refTxt === 'Observacion libre del ejecutor', 'IQ con texto libre: se muestra ese texto');
    const largo = iq(5).refTxt;
    ok(largo.length <= 40 && /…$/.test(largo) && !/[<>]/.test(largo), 'texto libre largo: recortado a 40 caracteres con «…» y sin HTML');
    ok(por('TC-IQ-002', 0).refTxt === 'criterio de aceptación' && por('TC-IQ-002', 1).refTxt === 'criterio de aceptación', 'caso con un solo criterio: «criterio de aceptación»');
    const oq = r.evidencias.filter((e) => e.tcId === 'TC-OQ-001');
    ok(oq.map((e) => e.refTxt).join('|') === 'paso 2|sin paso|criterio de aceptación|criterio de aceptación', 'OQ: «paso 2», criterio de aceptacion (con su texto o con la etiqueta) y «sin paso» solo si esta vacio');
    ok(!r.evidencias.some((e) => e.tcId !== 'TC-OQ-001' && /sin paso/i.test(e.referencia)), 'ningun caso sin pasos dice «sin paso»');
    const c2 = r.controles.find((c) => c.clave === 'evidenciasSinPaso');
    ok(c2.estado === 'Revisar' && c2.resultado === '3 de 4' && /EV-\d+ \(TC-OQ-001/.test(c2.detalle) && !/TC-IQ/.test(c2.detalle), 'control de pasos: solo evalua las evidencias de casos con pasos');
    ok(/8 evidencias.*sin procedimiento/.test(c2.detalle), 'el detalle dice cuantas quedaron fuera del control y por que');
    const marcasSin = r.evidencias.filter((e) => e.marcas.indexOf('Sin paso') >= 0).map((e) => e.tcId);
    ok(marcasSin.length === 1 && marcasSin[0] === 'TC-OQ-001', 'la marca «Sin paso» solo aparece en casos con pasos');
    // proyecto sin ningun caso con pasos
    const s = C.construir({ pruebas: [{ testId: 'iq', tcId: 'TC-IQ-001', pasos: [], criterios: CRIT, evidencias: [e1('', 20), e1(CRIT[0], 21)] }] });
    const c3 = s.controles.find((c) => c.clave === 'evidenciasSinPaso');
    ok(c3.resultado === 'no comprobable' && c3.estado === 'Revisar' && s.evidencias.every((e) => e.marcas.indexOf('Sin paso') < 0), 'ningun caso con pasos: control «no comprobable» y sin marcas');
    // casos con pasos, pero todas las evidencias son de casos sin pasos: no hay que evaluar, no es «0 de 0» conforme
    const d = C.construir({ pruebas: [
      { testId: 'oq', tcId: 'TC-OQ-001', pasos: [1, 2], criterios: CRIT, evidencias: [] },
      { testId: 'iq', tcId: 'TC-IQ-001', pasos: [], criterios: CRIT, evidencias: [e1('', 40), e1(CRIT[0], 41)] }] });
    const c4 = d.controles.find((c) => c.clave === 'evidenciasSinPaso');
    ok(c4.resultado === 'no comprobable' && c4.estado === 'Revisar' && !/0 de 0/.test(c4.resultado), 'casos con pasos y ninguna evidencia evaluable: «no comprobable» (Revisar), no «0 de 0» conforme');
    // el orden de los identificadores no cambia
    const tres = [e1('Paso 2', 30), e1('', 31), e1('Paso 1', 32)];
    const ids = C.identificadoresPorEvidencia([{ testId: 'iq', tcId: 'TC-IQ-001', evidencias: tres }]);
    ok(tres.map((x) => ids.get(x)).join() === 'EV-002,EV-003,EV-001', 'identificadores: misma clave de orden (caso, paso con nulos al final, carga)');
  }

  // ---- armar de punta a punta
  {
    const a = C.armar({ evidencias: [ev({ tcId: 'TC-OQ-001', paso: 1, cid: 'p_t1_evidence_u1' })], pasosEsperados: [{ tcId: 'TC-OQ-001', paso: 1 }], eventos: [], casoDePrueba: {} });
    ok(a.evidencias[0].id === 'EV-001' && a.controles.length === 5 && a.resumen.puntosARevisar === 0 && /^EV-001 /.test(a.manifiestoTexto), 'armar devuelve identificadores, controles, resumen y manifiesto');
  }

  console.log(fallos === 0 ? '\naex-custodia: todo OK' : '\naex-custodia: ' + fallos + ' FALLA(S)');
  process.exit(fallos === 0 ? 0 : 1);
})();
