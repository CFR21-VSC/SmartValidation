// FRS: el validador (VS.validators.FRS) de Alfa y de la copia de Omega con el FRS armado por el redactor (JSON que escribe
// tests/test_redactor_numeracion_documentos.py; imprime RUTA_JSON=...), con el fixture de ejemplo y con casos rotos escritos aca.
// Uso: node tests/ui/frs-generado.test.cjs <ruta-del-json>   (sin argumento, sv_frs_numeracion.json de la carpeta temporal).
// Node puro: vm con un VS minimo; no usa servidor ni navegador.
const fs = require('fs'), os = require('os'), path = require('path'), assert = require('assert');
const N = require('./_numeracion.cjs');
const ruta = process.argv[2] || path.join(os.tmpdir(), 'sv_frs_numeracion.json');
const VSS = { Alfa: N.cargar(), Omega: N.cargar(N.VSDIR_OMEGA) };
const { leerGenerado } = require('./_sello.cjs');      // falla si el JSON es viejo o de otro arbol
const docs = leerGenerado(ruta);
const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'fixtures', 'frs-lims-medicorp.json'), 'utf8'));
const clon = (o) => JSON.parse(JSON.stringify(o));
const tests = [];
const t = (n, f) => tests.push([n, f]);
const tabla = (doc, titulo) => doc.secciones.find((s) => s.titulo === titulo);
const filaId = (doc, id) => doc.secciones.flatMap((s) => s.filas || []).find((f) => Array.isArray(f) && f[0] && f[0].text === id);

for (const [app, VS] of Object.entries(VSS)) {
  for (const [nombre, doc] of Object.entries(docs)) {
    t(`[${app}] FRS ${nombre}: el validador lo da por valido y cuenta lo que hay`, () => {
      const v = VS.validators.FRS(doc);
      assert.strictEqual(v.valid, true, JSON.stringify(v.errors));
      assert.strictEqual(JSON.stringify(v.warnings), '[]');
      const total = parseInt(doc.document.extras['Total de FRS'], 10);
      assert.strictEqual(v.summary.total, total);
      assert.strictEqual(v.summary.interfaces, ['sin_interfaces', 'solo_funcionales'].includes(nombre) ? 0 : 1);
      assert.ok(v.summary.ursReferenciados >= 4);
      assert.strictEqual(VS.validateDocument(doc).valid, true);
    });
  }

  for (const [nombre, doc] of Object.entries(docs)) {
    t(`[${app}] FRS ${nombre}: se renderiza, la numeracion va 1..K y 6.n cuelga de la seccion de requerimientos`, () => {
      const ev = N.eventos(VS.armarContenidoDocumento(clon(doc)), VS);
      const r = N.verificarNumeracion(ev, N.titulados(doc), nombre);
      const sec6 = r.principales.find((x) => /^6\.\s/.test(x));
      assert.ok(/REQUERIMIENTOS FUNCIONALES/.test(sec6), nombre + ': ' + sec6);
      const de6 = r.subs.filter((x) => /^6\.\d/.test(x));
      assert.ok(de6.length >= 1, nombre + ': sin subtitulos 6.n');
      assert.ok(!JSON.stringify(VS.renderers.FRS(clon(doc))).includes('desconocido'));
    });
    t(`[${app}] FRS ${nombre}: las tablas con widths suman 455 y la de requisitos tiene cinco columnas`, () => {
      for (const s of doc.secciones.filter((x) => x.tipo === 'tabla' && x.widths)) {
        assert.strictEqual(s.widths.reduce((a, b) => a + b, 0), 455, s.titulo);
        assert.strictEqual(s.widths.length, s.columnas.length, s.titulo);
        s.filas.forEach((f) => { if (Array.isArray(f)) assert.strictEqual(f.length, s.columnas.length, s.titulo); });
      }
      assert.strictEqual(tabla(doc, 'REQUERIMIENTOS FUNCIONALES').columnas.length, 5);
    });
  }
  t(`[${app}] FRS: el renderer deja las filas {subheader} y respeta compact`, () => {
    const d = clon(docs.gamp4_completo);
    const sec = tabla(d, 'REQUERIMIENTOS FUNCIONALES');
    assert.ok(sec.filas.some((f) => f && !Array.isArray(f) && f.subheader), 'el documento trae filas subheader');
    const salida = JSON.stringify(VS.renderers.FRS(d));
    assert.ok(salida.includes(sec.filas.find((f) => f && f.subheader).subheader.replace(/^\d+\.\d+\s*/, '')));
  });

  t(`[${app}] FRS: el fixture frs-lims-medicorp.json no tiene errores`, () => {
    const v = VS.validators.FRS(fixture);
    assert.strictEqual(JSON.stringify(v.errors), '[]');
    assert.ok(v.summary.total > 20 && v.summary.interfaces > 0);
  });

  t(`[${app}] FRS roto: cada defecto da su error y los mensajes no copian el texto del requisito`, () => {
    const base = docs.gamp4_completo;
    const marca = 'TEXTO-SECRETO-DEL-REQUISITO';
    const casos = [
      ['id duplicado', (d) => { filaId(d, 'FRS-002')[0].text = 'FRS-001'; }, /duplicado: FRS-001/],
      ['id con formato invalido', (d) => { filaId(d, 'FRS-002')[0].text = 'FRS-2'; }, /formato invalido/],
      ['sin URS Origen', (d) => { filaId(d, 'FRS-003')[1].text = 'sin origen'; }, /FRS-003 no tiene ningun URS de origen/],
      ['FRS-IF en la tabla de requisitos', (d) => { tabla(d, 'REQUERIMIENTOS FUNCIONALES').filas.push(filaId(d, 'FRS-IF-001')); }, /es de interfaz y esta en la tabla de requerimientos funcionales/],
      ['FRS en la tabla de interfaces', (d) => { tabla(d, 'REQUERIMIENTOS DE INTERFAZ').filas.push(clon(filaId(d, 'FRS-004'))); }, /duplicado: FRS-004|esta en la tabla de interfaces/],
      ['widths 450', (d) => { tabla(d, 'REQUERIMIENTOS FUNCIONALES').widths = [50, 70, 225, 30, 75]; }, /suman 450/],
      ['total que no cierra', (d) => { d.document.extras['Total de FRS'] = '9 requerimientos funcionales (8 funcionales + 1 de interfaz)'; }, /declara 9/],
      ['tipo distinto', (d) => { d.type = 'URS'; }, /no es de tipo FRS/],
      ['sin la seccion de requisitos', (d) => { d.secciones = d.secciones.filter((s) => s.titulo !== 'REQUERIMIENTOS FUNCIONALES'); }, /Falta la seccion de requerimientos funcionales/]
    ];
    for (const [nombre, romper, patron] of casos) {
      const d = clon(base);
      filaId(d, 'FRS-001')[2] = marca;
      romper(d);
      const v = VS.validators.FRS(d);
      assert.strictEqual(v.valid, false, nombre);
      assert.ok(v.errors.some((e) => patron.test(e.msg)), nombre + ': ' + JSON.stringify(v.errors));
      assert.ok(!JSON.stringify(v).includes(marca), nombre + ': el mensaje copia el texto del requisito');
    }
  });

  t(`[${app}] FRS: avisos de tipo, criticidad y texto vacio (no son errores)`, () => {
    const d = clon(docs.gamp4_completo);
    const f = filaId(d, 'FRS-001');
    f[2] = ''; f[3].text = 'X'; f[4].text = 'GRAVE';
    const v = VS.validators.FRS(d);
    assert.strictEqual(v.valid, true);
    assert.strictEqual(v.warnings.length, 3, JSON.stringify(v.warnings));
  });

  t(`[${app}] FRS: «URS-001 | URS-002» y «URS-001, URS-002» se leen igual`, () => {
    const a = clon(docs.gamp4_completo), b = clon(docs.gamp4_completo);
    filaId(a, 'FRS-002')[1].text = 'URS-001 | URS-002';
    filaId(b, 'FRS-002')[1].text = 'URS-001, URS-002';
    const va = VS.validators.FRS(a), vb = VS.validators.FRS(b);
    assert.strictEqual(JSON.stringify(va), JSON.stringify(vb));
    assert.strictEqual(va.valid, true);
    assert.strictEqual(va.summary.ursReferenciados, 5);
  });
}

(async () => {
  let fallos = 0;
  for (const [n, f] of tests) {
    try { await f(); console.log('ok   ' + n); } catch (e) { fallos++; console.log('FAIL ' + n + '\n     ' + (e && e.message)); }
  }
  console.log(`${tests.length - fallos}/${tests.length} ok`);
  process.exit(fallos ? 1 : 0);
})();
