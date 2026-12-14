// Prueba de las funciones puras de js/lector-pdf.js (conversion de PDF a texto en el navegador).
const fs = require('fs'), path = require('path');
const { extraerDeArchivo } = require('./_extraer-funcion.cjs');
const A = require('./_ayuda-pantallas.cjs');
const SRV = path.resolve(__dirname, '..', '..');
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const ruta = path.join(SRV, 'js', 'lector-pdf.js');
const NOMBRES = ['lineasDePagina', 'paginaConTexto', 'esEscaneado', 'empiezaComoPdf', 'excedeTopes', 'mensajeDeConversion', 'proporcionCjk', 'esAlfabetoNoSoportado'];
let lineasDePagina, paginaConTexto, esEscaneado, empiezaComoPdf, excedeTopes, mensajeDeConversion, esAlfabetoNoSoportado, fuente = '';
try {
  fuente = fs.readFileSync(ruta, 'utf8');
  const codigo = extraerDeArchivo(ruta, NOMBRES);
  ({ lineasDePagina, paginaConTexto, esEscaneado, empiezaComoPdf, excedeTopes, mensajeDeConversion, esAlfabetoNoSoportado } =
    new Function(codigo + '\nreturn { ' + NOMBRES.join(', ') + ' };')());
} catch (e) { ok(false, 'se pueden extraer las funciones de js/lector-pdf.js (' + e.message + ')'); }

if (lineasDePagina) {
  const it = (str, x, y, h, width) => ({ str, transform: [h, 0, 0, h, x, y], width, height: h });
  const bytes = (s) => Uint8Array.from(Array.from(s, (c) => c.charCodeAt(0)));
  const pag = (con) => ({ n: 1, lineas: [{ t: con ? 'x'.repeat(30) : 'x'.repeat(5), h: 10 }] });
  const diez = (conTexto) => Array.from({ length: 10 }, (_, i) => pag(i < conTexto));
  const L = { max_car_pagina: 20000, max_car_total: 2000000, max_lineas_pagina: 1000 };

  ok(eq(lineasDePagina([it('Hola', 72, 700, 10, 20), it('mundo', 95, 700.8, 10, 25), it('Título', 72, 680, 16, 40)]),
        [{ t: 'Hola mundo', h: 10 }, { t: 'Título', h: 16 }]), 'agrupa por altura y une con espacio');
  ok(eq(lineasDePagina([it('ab', 72, 700, 10, 10), it('cd', 82.5, 700, 10, 10)]), [{ t: 'abcd', h: 10 }]), 'sin hueco no agrega espacio');
  ok(eq(lineasDePagina([it('   ', 72, 700, 10, 5)]), []), 'ítems en blanco no hacen líneas');
  ok(eq(lineasDePagina([it('cd', 95, 700, 10, 10), it('ab ', 72, 700, 10, 20)]), [{ t: 'ab cd', h: 10 }]), 'ordena por x y no duplica un espacio ya presente');
  ok(eq(lineasDePagina([it('abc', 72, 700, 10.26, 20)]), [{ t: 'abc', h: 10.3 }]), 'la altura se redondea a un decimal');
  ok(eq(lineasDePagina([it('a', 72, 700, 10, 5), it('b', 72, 690, 10, 5)]).map(l => l.t), ['a', 'b']), 'líneas separadas por más que la tolerancia');

  // C7: límites con que el servidor rechaza todo el cuerpo
  const larga = lineasDePagina([it(('palabra ').repeat(900).trim(), 72, 700, 10, 3000)]);
  ok(larga.length >= 4 && larga.every(l => l.t.length <= 2000 && l.h === 10), 'una línea de más de 2000 caracteres se parte en espacios');
  ok(larga.map(l => l.t).join(' ') === ('palabra ').repeat(900).trim(), 'partir una línea larga no pierde texto');
  const sinEsp = lineasDePagina([it('z'.repeat(4500), 72, 700, 10, 3000)]);
  ok(sinEsp.length === 3 && sinEsp.every(l => l.t.length <= 2000) && sinEsp.map(l => l.t).join('') === 'z'.repeat(4500), 'una palabra enorme sin espacios se corta sin perder texto');
  const h0 = lineasDePagina([{ str: 'cero', transform: [0, 0, 0, 0, 72, 700], width: 20, height: 0 }]);
  ok(h0.length === 1 && h0[0].h === 1, 'una altura 0 se acota a 1');
  ok(lineasDePagina([it('grande', 72, 700, 5000, 20)])[0].h === 1000, 'una altura enorme se acota a 1000');
  ok(lineasDePagina([{ str: 'nan', transform: [NaN, 0, 0, NaN, 72, 700], width: 10, height: NaN }])[0].h === 1, 'una altura no finita se acota a 1');
  ok(eq(lineasDePagina([{ str: 'sin pos', transform: [10, 0, 0, 10, NaN, 700], width: 10 }]), []), 'un ítem con posición no finita se descarta');
  ok(lineasDePagina([it('a​b\u0007c', 72, 700, 10, 20)])[0].t === 'ab c', 'se quitan ceros de ancho y controles');

  // M1/M2: misma normalización que el servidor (Cf y sustitutos sueltos fuera, controles a espacio, NFKC antes de contar y partir)
  ok(lineasDePagina([it('a\u00adb\u202ac\u2061d\u2064e', 72, 700, 10, 20)])[0].t === 'abcde', 'se quitan los caracteres de formato Unicode (Cf), no solo una lista corta');
  ok(lineasDePagina([it('x\ud800y', 72, 700, 10, 20)])[0].t === 'xy', 'se quitan los sustitutos sueltos');
  ok(lineasDePagina([it('\ufb01n', 72, 700, 10, 20)])[0].t === 'fin', 'NFKC: una ligadura se expande');
  const lig = lineasDePagina([it('\ufb01'.repeat(1500), 72, 700, 10, 3000)]);
  ok(lig.length === 2 && lig.every(l => l.t.length <= 2000) && lig.map(l => l.t).join('') === 'fi'.repeat(1500), 'las ligaduras se expanden antes de partir en 2000');
  ok(paginaConTexto([{ t: 'x'.repeat(19) }]) === false && paginaConTexto([{ t: 'x'.repeat(20) }]) === true, '20 caracteres no blancos');
  ok(paginaConTexto([{ t: 'x '.repeat(20) }]) === true && paginaConTexto([{ t: 'x '.repeat(10) }]) === false && paginaConTexto([{ t: ' '.repeat(50) }]) === false, 'los blancos no cuentan');
  ok(esEscaneado(diez(8)) === false && esEscaneado(diez(7)) === true && esEscaneado([]) === true, 'regla del 80 %');
  ok(empiezaComoPdf(bytes('%PDF-1.4')) && !empiezaComoPdf(bytes('PK\x03\x04')) && !empiezaComoPdf(bytes('%PDF')), 'firma del PDF');

  ok(eq(excedeTopes([{ n: 3, lineas: [{ t: 'x'.repeat(20001) }] }], L), { pagina: 3 }), 'página demasiado larga');
  ok(excedeTopes([{ n: 1, lineas: [{ t: 'x'.repeat(20000) }] }], L) === null, 'una página justo en el tope pasa');
  ok(eq(excedeTopes([{ n: 2, lineas: Array.from({ length: 1001 }, () => ({ t: 'a' })) }], L), { pagina: 2 }), 'más de 1000 líneas en una página');
  ok(excedeTopes([{ n: 2, lineas: Array.from({ length: 1000 }, () => ({ t: 'a' })) }], L) === null, '1000 líneas pasan');
  const muchas = Array.from({ length: 101 }, (_, i) => ({ n: i + 1, lineas: [{ t: 'x'.repeat(20000) }] }));
  ok(eq(excedeTopes(muchas, L), { total: true }), 'total de caracteres por encima del tope (2.000.000)');
  ok(excedeTopes(muchas.slice(0, 100), L) === null, 'total justo en el tope pasa');
  ok(excedeTopes([{ n: 1, lineas: [{ t: 'x'.repeat(30000) }] }], { max_car_pagina: 40000, max_car_total: 2000000, max_lineas_pagina: 1000 }) === null, 'respeta los límites que recibe');

  // A4: misma regla que el servidor (mas del 20 % de los caracteres no blancos en rangos CJK; la base excluye solo el espacio)
  const cj = (n) => '\u6F22'.repeat(n), pg1 = (t) => [{ n: 1, lineas: [{ t, h: 10 }] }];
  ok(esAlfabetoNoSoportado(pg1(cj(21) + 'a'.repeat(79))) === true && esAlfabetoNoSoportado(pg1(cj(20) + 'a'.repeat(80))) === false, 'CJK: mas del 20 % si, justo 20 % no');
  ok(esAlfabetoNoSoportado(pg1(cj(10) + ' '.repeat(500) + 'a'.repeat(40))) === false && esAlfabetoNoSoportado(pg1(cj(10) + ' '.repeat(500) + 'a'.repeat(39))) === true, 'los espacios no cuentan en la base');
  ok(esAlfabetoNoSoportado(pg1('\u3042\u30A2\uAC00\u{20000}a')) === true && esAlfabetoNoSoportado(pg1('\u00e1\u00f1 texto latino')) === false && esAlfabetoNoSoportado([]) === false, 'hiragana, katakana, hangul y plano 2 cuentan (un par sustituto es un caracter); texto latino y vacio no');
  const codigos = ['demasiado_grande', 'no_es_pdf', 'protegido', 'ilegible', 'escaneado', 'demasiado_texto', 'biblioteca', 'alfabeto_no_soportado'];
  ok(mensajeDeConversion('alfabeto_no_soportado') === 'El manual está en un alfabeto que el lector todavía no procesa.', 'mensaje de alfabeto no soportado');
  ok(mensajeDeConversion('escaneado') === 'Este PDF parece escaneado. Pedí el original con texto.', 'mensaje de escaneado');
  ok(mensajeDeConversion('demasiado_grande') === 'El PDF supera los 50 MB.' && mensajeDeConversion('biblioteca') === 'No se pudo cargar el lector de PDF. Recargá la página.', 'otros mensajes');
  ok(codigos.every(c => mensajeDeConversion(c).length > 10) && mensajeDeConversion('inexistente') === mensajeDeConversion('ilegible'), 'todos los códigos tienen mensaje y uno desconocido cae en «ilegible»');
}

ok(fuente.length > 0 && A.archivosLimpios(['js/lector-pdf.js']).length === 0, 'sin innerHTML, on…=, .style, diálogos ni colores');
ok(fuente.length > 0 && !/console\.|localStorage|sessionStorage|indexedDB/.test(fuente), 'no escribe en consola ni en almacenamiento');
ok(!/\beval\s*\(|new Function|document\.write/.test(fuente), 'sin eval, new Function ni document.write');
ok(/isEvalSupported:\s*false/.test(fuente) && !/isEvalSupported:\s*true/.test(fuente), 'getDocument se llama siempre con isEvalSupported: false');
ok(/VERSION_PDFJS\s*=\s*'3\.11\.174'/.test(fuente) && /text\/javascript/.test(fuente) && /createObjectURL/.test(fuente), 'versión fijada y worker como Blob');
ok(/lector-pdf\.js\?v=\w+/.test(fs.readFileSync(path.join(SRV, 'index.html'), 'utf8')), 'index.html carga js/lector-pdf.js');
ok(!/pdf\.min\.js/.test(fs.readFileSync(path.join(SRV, 'index.html'), 'utf8')), 'index.html no carga pdf.js (es a demanda)');

console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
process.exit(fallos ? 1 : 0);
