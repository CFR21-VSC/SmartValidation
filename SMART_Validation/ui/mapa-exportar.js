// Exportar el diagrama del mapa: SVG autocontenido y PNG rasterizado en el navegador. Sin librerias ni recursos externos:
// los estilos se copian como atributos de presentacion (ya resueltos), de modo que el archivo se ve igual fuera de la pagina.
const SVG_NS = 'http://www.w3.org/2000/svg';
const FORMAS = new Set(['path', 'rect', 'polygon', 'text', 'tspan', 'line', 'circle']);
const PROPIEDADES = ['fill', 'stroke', 'stroke-width', 'stroke-dasharray', 'font-family', 'font-size', 'font-weight', 'paint-order', 'text-anchor'];
const ESCALA_PNG = 2;
const LADO_MAX_PNG = 12000;   // pixeles: por encima el canvas de algunos navegadores falla

// Nombre de archivo: codigo del proyecto + fecha, solo caracteres seguros.
export function nombreArchivo(codigo, sufijo, ext, fecha) {
  const limpio = String(codigo || 'proyecto').replace(/[^A-Za-z0-9_-]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 40) || 'proyecto';
  const dia = (fecha || new Date()).toISOString().slice(0, 10);
  return limpio + '_' + sufijo + '_' + dia + '.' + ext;
}

function copiarEstilos(vivo, clon) {
  if (FORMAS.has(vivo.localName)) {
    const cs = getComputedStyle(vivo);
    for (const p of PROPIEDADES) {
      const v = cs.getPropertyValue(p);
      if (!v || v === 'normal') continue;
      if (p === 'stroke-dasharray' && v === 'none') continue;
      clon.setAttribute(p, v);
    }
  }
  for (const a of ['class', 'tabindex', 'role']) clon.removeAttribute(a);
  for (let i = 0; i < vivo.children.length; i += 1) copiarEstilos(vivo.children[i], clon.children[i]);
}

// `vivo` debe estar en el documento (hace falta para resolver los estilos). Devuelve {texto, ancho, alto}.
export function svgAutocontenido(vivo, titulo) {
  const clon = vivo.cloneNode(true);
  copiarEstilos(vivo, clon);
  const vb = (vivo.getAttribute('viewBox') || '0 0 800 600').split(/\s+/).map(Number);
  const ancho = vb[2], alto = vb[3];
  clon.setAttribute('width', String(ancho));
  clon.setAttribute('height', String(alto));
  const fondo = document.createElementNS(SVG_NS, 'rect');
  for (const [k, v] of [['x', '0'], ['y', '0'], ['width', String(ancho)], ['height', String(alto)], ['fill', 'white']]) fondo.setAttribute(k, v);
  const t = document.createElementNS(SVG_NS, 'title');
  t.textContent = titulo || 'Mapa del proceso';
  clon.insertBefore(fondo, clon.firstChild);
  clon.insertBefore(t, clon.firstChild);
  const texto = '<?xml version="1.0" encoding="UTF-8"?>\n' + new XMLSerializer().serializeToString(clon);   // escapa los textos
  return { texto, ancho, alto };
}

export function descargar(blob, nombre) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = nombre;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

export function descargarSvg(svg, nombre) {
  descargar(new Blob([svg.texto], { type: 'image/svg+xml;charset=utf-8' }), nombre);
}

// Rasteriza el SVG autocontenido con un canvas (fondo blanco, escala 2x). Rechaza si el navegador no puede.
export function svgAPng(svg) {
  return new Promise((resolve, reject) => {
    const w = Math.round(svg.ancho * ESCALA_PNG), h = Math.round(svg.alto * ESCALA_PNG);
    if (!(w > 0 && h > 0) || w > LADO_MAX_PNG || h > LADO_MAX_PNG) { reject(new Error('El diagrama es demasiado grande para exportarlo como imagen. Usá el SVG.')); return; }
    const url = URL.createObjectURL(new Blob([svg.texto], { type: 'image/svg+xml;charset=utf-8' }));
    const img = new Image();
    img.addEventListener('load', () => {
      try {
        const c = document.createElement('canvas');
        c.width = w; c.height = h;
        const g = c.getContext('2d');
        g.fillStyle = 'white';
        g.fillRect(0, 0, w, h);
        g.drawImage(img, 0, 0, w, h);
        c.toBlob((b) => { URL.revokeObjectURL(url); if (b) resolve(b); else reject(new Error('No se pudo generar la imagen.')); }, 'image/png');
      } catch (e) { URL.revokeObjectURL(url); reject(new Error('No se pudo generar la imagen.')); }
    });
    img.addEventListener('error', () => { URL.revokeObjectURL(url); reject(new Error('No se pudo generar la imagen.')); });
    img.src = url;
  });
}
