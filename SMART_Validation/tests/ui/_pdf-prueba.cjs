// Fabrica PDF de prueba a mano (PDF 1.4, Helvetica estandar, WinAnsiEncoding). Sin dependencias ni PDF reales.
// Todo el texto es inventado.

function escapar(texto) {
  let s = '';
  for (const ch of String(texto)) {
    const c = ch.charCodeAt(0);
    if (ch === '(' || ch === ')' || ch === '\\') s += '\\' + ch;
    else if (c < 32 || c > 126) s += '\\' + (c & 255).toString(8).padStart(3, '0');   // acentos por escape octal WinAnsi (latin1)
    else s += ch;
  }
  return s;
}

// paginas: [[{ texto, tam, y, x }]]; marcadores: [{ titulo, pagina }]; sinTexto: solo un rectangulo por pagina.
function armarPdf(opciones) {
  const o = opciones || {};
  const paginas = o.paginas || [];
  const marcadores = o.marcadores || [];
  const np = paginas.length;
  // Objetos: 1 catalogo, 2 arbol de paginas, 3 fuente, luego (pagina, contenido) por pagina, luego marcadores.
  const idPag = (i) => 4 + 2 * i, idCont = (i) => 5 + 2 * i;
  const base = 4 + 2 * np;                       // primer id libre
  const idOut = marcadores.length ? base : 0;
  const idMarc = (i) => base + 1 + i;
  const objs = {};
  objs[1] = '<< /Type /Catalog /Pages 2 0 R' + (idOut ? ' /Outlines ' + idOut + ' 0 R' : '') + ' >>';
  objs[2] = '<< /Type /Pages /Count ' + np + ' /Kids [' + paginas.map((_, i) => idPag(i) + ' 0 R').join(' ') + '] >>';
  objs[3] = '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>';
  paginas.forEach((lineas, i) => {
    let c = '';
    if (o.sinTexto) c = '0.8 g 72 600 200 100 re f\n';
    else for (const l of lineas) c += 'BT /F1 ' + (l.tam || 10) + ' Tf ' + (l.x || 72) + ' ' + l.y + ' Td (' + escapar(l.texto) + ') Tj ET\n';
    objs[idPag(i)] = '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents ' + idCont(i) + ' 0 R >>';
    objs[idCont(i)] = '<< /Length ' + Buffer.byteLength(c, 'latin1') + ' >>\nstream\n' + c + 'endstream';
  });
  if (idOut) {
    objs[idOut] = '<< /Type /Outlines /First ' + idMarc(0) + ' 0 R /Last ' + idMarc(marcadores.length - 1) + ' 0 R /Count ' + marcadores.length + ' >>';
    marcadores.forEach((m, i) => {
      objs[idMarc(i)] = '<< /Title (' + escapar(m.titulo) + ') /Parent ' + idOut + ' 0 R'
        + (i > 0 ? ' /Prev ' + idMarc(i - 1) + ' 0 R' : '') + (i < marcadores.length - 1 ? ' /Next ' + idMarc(i + 1) + ' 0 R' : '')
        + ' /Dest [' + idPag(m.pagina - 1) + ' 0 R /Fit] >>';
    });
  }
  const total = base + (idOut ? 1 + marcadores.length : 0);   // ids 1..total-1
  let salida = Buffer.from('%PDF-1.4\n%\xe2\xe3\xcf\xd3\n', 'latin1');
  const offs = {};
  for (let id = 1; id < total; id++) {
    offs[id] = salida.length;
    salida = Buffer.concat([salida, Buffer.from(id + ' 0 obj\n' + objs[id] + '\nendobj\n', 'latin1')]);
  }
  const xref = salida.length;
  let t = 'xref\n0 ' + total + '\n0000000000 65535 f \n';
  for (let id = 1; id < total; id++) t += String(offs[id]).padStart(10, '0') + ' 00000 n \n';
  t += 'trailer\n<< /Size ' + total + ' /Root 1 0 R >>\nstartxref\n' + xref + '\n%%EOF\n';
  return Buffer.concat([salida, Buffer.from(t, 'latin1')]);
}

const ENC = { texto: 'LIMS Aurora - Manual', tam: 9, y: 765 };
const pagina = (titulo, cuerpo, sinEncabezado) => {
  const l = sinEncabezado ? [] : [{ ...ENC }];
  let y = 720;
  if (titulo) { l.push({ texto: titulo, tam: 16, y }); y -= 36; }
  for (const c of cuerpo) { l.push({ texto: c, tam: 10, y }); y -= 16; }
  return l;
};
const RELLENO = [
  'Este apartado reune datos de referencia sin relacion con los capitulos anteriores.',
  'Los valores indicados son ejemplos inventados para la prueba automatica del lector.',
  'Cada renglon repite informacion neutra con el unico fin de ocupar espacio en la hoja.',
  'Se incluye una tabla ficticia de equivalencias entre unidades de longitud y de masa.',
  'La numeracion de las figuras continua de forma correlativa hasta el final del documento.'
];

function manualPaginas(opciones) {
  const canario = (opciones && opciones.canario) || 'CANARIO-NO-DEBE-SALIR';
  const ps = [];
  ps.push([{ ...ENC }, { texto: 'Manual de usuario LIMS Aurora', tam: 20, y: 600 }, { texto: 'Versión 4.2', tam: 10, y: 560 }]);
  ps.push(pagina('Historial de versiones', ['Versión 4.2 - corrección de errores menores en informes.', 'Versión 4.1 - mejoras de rendimiento en la búsqueda.', 'Versión 4.0 - primera edición del manual.']));
  ps.push(pagina('Índice', [
    '1 Descripción general ..... 5', '2 Requisitos de instalación ..... 6', '3 Usuarios y roles ..... 7', '4 Interfaces con otros sistemas ..... 8',
    '5 Pruebas de aceptación ..... 9', '6 Anexo ..... 10', 'Glosario ..... 14', 'Bibliografía ..... 14']));
  ps.push(pagina('Aviso legal', [
    'Este manual es propiedad de su editor y se entrega junto con el producto para uso interno de quien lo adquiere.',
    'Queda prohibida su reproducción total o parcial sin autorización escrita previa del titular de los derechos.',
    'El editor no asume responsabilidad por el uso indebido del producto ni por la interpretación de este documento.',
    'Las marcas mencionadas pertenecen a sus respectivos titulares y se nombran solo con fines de identificación.']));
  ps.push(pagina('1 Descripción general', [
    'El sistema gestiona muestras, ensayos y resultados de un laboratorio de control de calidad.',
    'Permite registrar cada muestra desde su recepción hasta la emisión del informe final.',
    'Referencia interna: ' + canario + '.']));
  ps.push(pagina('2 Requisitos de instalación', ['El servidor necesita un equipo con memoria suficiente y espacio libre en disco.', 'Los puestos de trabajo usan un navegador actualizado y una resolución mínima de pantalla.']));
  ps.push(pagina('3 Usuarios y roles', ['Existen los roles analista, revisor y administrador, cada uno con permisos distintos.', 'Cada usuario accede con una cuenta personal e intransferible.']));
  ps.push(pagina('4 Interfaces con otros sistemas', ['El sistema intercambia datos con instrumentos y con el sistema de gestión mediante archivos.', 'Cada intercambio queda registrado con fecha, hora y responsable.']));
  ps.push(pagina('5 Pruebas de aceptación', ['Antes de la puesta en marcha se ejecuta un conjunto de pruebas acordadas con el usuario.', 'Los resultados se archivan junto con el informe de la instalación.']));
  for (let i = 0; i < 5; i++) ps.push(pagina(i === 0 ? '6 Anexo' : null, RELLENO));
  return ps;
}

function pdfManual(opciones) {
  return armarPdf({ paginas: manualPaginas(opciones) });
}

function pdfSinTitulos() {
  const ps = [];
  for (let i = 0; i < 12; i++) ps.push(pagina(null, RELLENO, true));
  return armarPdf({ paginas: ps });
}

function pdfEscaneado() {
  return armarPdf({ paginas: [[], [], [], [], []], sinTexto: true });
}

function pdfConMarcadores() {
  return armarPdf({
    paginas: manualPaginas(),
    marcadores: [
      { titulo: '1 Descripción general', pagina: 5 }, { titulo: '2 Requisitos de instalación', pagina: 6 }, { titulo: '3 Usuarios y roles', pagina: 7 },
      { titulo: '4 Interfaces con otros sistemas', pagina: 8 }, { titulo: '5 Pruebas de aceptación', pagina: 9 }]
  });
}

// PDF danado: cortado antes del arbol /Pages (sin catalogo completo, sin xref).
function pdfDanado() {
  const b = pdfManual().toString('latin1');
  const corte = b.indexOf('/Type /Pages');
  return Buffer.from(b.slice(0, corte), 'latin1');   // se corta antes del arbol /Pages: sin xref ni catalogo completo
}

module.exports = { armarPdf, pdfManual, pdfSinTitulos, pdfEscaneado, pdfConMarcadores, pdfDanado };
