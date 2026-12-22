// Diagrama del mapa de proceso: la disposicion es una funcion pura (sin DOM) y el dibujo usa nodos SVG con textContent.
// Carriles por QUIEN, columnas por distancia desde el inicio, rombo en las decisiones, color distinto fuera del sistema.
// Sin librerias externas ni estilos en linea: los colores viven en mapa.css (clases).

const NS = 'http://www.w3.org/2000/svg';
const ETIQUETA_CARRIL = 150, ANCHO_NODO = 168, ALTO_NODO = 56, ALTO_ROMBO = 84, ANCHO_COL = 230, ALTO_CARRIL = 128, MARGEN = 16;
const SIN_ROL = 'Sin asignar';

// Parte un texto en hasta `maxLineas` lineas de hasta `ancho` caracteres; lo que sobra termina en «…».
export function partirTexto(texto, ancho, maxLineas) {
  const palabras = String(texto || '').split(/\s+/).filter(Boolean);
  const lineas = [];
  let actual = '';
  for (const p0 of palabras) {
    const p = p0.length > ancho ? p0.slice(0, ancho - 1) + '…' : p0;
    if (!actual) actual = p;
    else if ((actual + ' ' + p).length <= ancho) actual += ' ' + p;
    else { lineas.push(actual); actual = p; }
  }
  if (actual) lineas.push(actual);
  if (lineas.length > maxLineas) {
    const corte = lineas.slice(0, maxLineas);
    let ultima = corte[maxLineas - 1];
    if (ultima.length > ancho - 1) ultima = ultima.slice(0, ancho - 1);
    corte[maxLineas - 1] = ultima + '…';
    return corte;
  }
  return lineas;
}

function aristasDe(mapa) {
  const ids = new Set(mapa.pasos.map((p) => p.id));
  const out = mapa.conexiones.filter((c) => ids.has(c.desde) && ids.has(c.hasta)).map((c) => ({ desde: c.desde, hasta: c.hasta, etiqueta: null }));
  for (const p of mapa.pasos) {
    if (!p.decision) continue;
    for (const s of p.decision.salidas) if (s.destino && ids.has(s.destino)) out.push({ desde: p.id, hasta: s.destino, etiqueta: s.etiqueta });
  }
  return out;
}

// Columna de cada paso: distancia (en pasos) desde el inicio, sin seguir aristas que vuelven atras. Los que no se alcanzan
// van a continuacion, para que igual se vean (y el hueco «inalcanzable» tenga donde mirarse).
export function columnas(mapa) {
  const aristas = aristasDe(mapa);
  const sig = new Map();
  for (const a of aristas) { if (!sig.has(a.desde)) sig.set(a.desde, []); sig.get(a.desde).push(a.hasta); }
  const col = new Map();
  const cola = [];
  const empezar = (id, c) => { col.set(id, c); cola.push(id); };
  if (mapa.inicio && mapa.pasos.some((p) => p.id === mapa.inicio)) empezar(mapa.inicio, 0);
  while (cola.length) {
    const x = cola.shift();
    for (const h of sig.get(x) || []) if (!col.has(h)) empezar(h, col.get(x) + 1);
  }
  let siguiente = col.size ? Math.max(...col.values()) + 1 : 0;
  for (const p of mapa.pasos) {
    if (col.has(p.id)) continue;
    empezar(p.id, siguiente);
    const resto = [];
    while (cola.length) {
      const x = cola.shift();
      resto.push(x);
      for (const h of sig.get(x) || []) if (!col.has(h)) empezar(h, col.get(x) + 1);
    }
    siguiente = Math.max(siguiente, ...resto.map((i) => col.get(i))) + 1;
  }
  return col;
}

export function disenar(mapa) {
  const col = columnas(mapa);
  const carriles = [];
  const indice = new Map();
  const nombreCarril = (p) => (p.quien && p.quien.v ? p.quien.v : SIN_ROL);
  const orden = [...mapa.pasos].sort((a, b) => col.get(a.id) - col.get(b.id));
  for (const p of orden) {
    const n = nombreCarril(p);
    const clave = n.toLowerCase();
    if (!indice.has(clave)) { indice.set(clave, carriles.length); carriles.push({ nombre: n, y: 0, alto: ALTO_CARRIL }); }
  }
  carriles.forEach((c, i) => { c.y = MARGEN + i * ALTO_CARRIL; });
  const nodos = new Map();
  const usados = new Map(); // celda (columna,carril) -> cuantos, para no apilar dos pasos en el mismo lugar
  let maxCol = 0;
  for (const p of orden) {
    const c = col.get(p.id);
    const k = indice.get(nombreCarril(p).toLowerCase());
    const celda = c + ':' + k;
    const apilados = usados.get(celda) || 0;
    usados.set(celda, apilados + 1);
    const w = ANCHO_NODO, h = p.decision ? ALTO_ROMBO : ALTO_NODO;
    const x = MARGEN + ETIQUETA_CARRIL + 24 + c * ANCHO_COL + apilados * 26;
    const y = carriles[k].y + (ALTO_CARRIL - h) / 2 + apilados * 14;
    maxCol = Math.max(maxCol, c);
    nodos.set(p.id, {
      id: p.id, x, y, w, h, col: c, carril: k, decision: !!p.decision, fuera: !!(p.donde && p.donde.fuera), fin: !!p.fin,
      inicio: mapa.inicio === p.id, confirmado: p.estado === 'confirmado',
      propuesto: ['proceso', 'quien', 'donde', 'dato'].some((f) => p[f] && p[f].o && p[f].o.t === 'propuesto' && !p[f].o.confirmado),
      lineas: partirTexto(p.proceso && p.proceso.v ? p.proceso.v : '(sin descripción)', p.decision ? 20 : 24, p.decision ? 3 : 2)
    });
  }
  const aristas = [];
  for (const a of aristasDe(mapa)) {
    const s = nodos.get(a.desde), t = nodos.get(a.hasta);
    if (!s || !t) continue;
    let d, lx, ly;
    const vuelta = t.col <= s.col;
    if (!vuelta) {
      const x1 = s.x + s.w, y1 = s.y + s.h / 2, x2 = t.x, y2 = t.y + t.h / 2, m = (x2 - x1) / 2;
      d = `M${x1} ${y1} C${x1 + m} ${y1} ${x2 - m} ${y2} ${x2} ${y2}`;
      lx = (x1 + x2) / 2; ly = (y1 + y2) / 2 - 6;
    } else {
      const x1 = s.x + s.w / 2, y1 = s.y + s.h, x2 = t.x + t.w / 2, y2 = t.y + t.h, baja = Math.max(y1, y2) + 34;
      d = `M${x1} ${y1} C${x1} ${baja} ${x2} ${baja} ${x2} ${y2}`;
      lx = (x1 + x2) / 2; ly = baja - 6;
    }
    aristas.push({ desde: a.desde, hasta: a.hasta, etiqueta: a.etiqueta, d, lx, ly, vuelta });
  }
  const ancho = MARGEN * 2 + ETIQUETA_CARRIL + 24 + (maxCol + 1) * ANCHO_COL + 40;
  const alto = MARGEN * 2 + Math.max(1, carriles.length) * ALTO_CARRIL + 40;
  return { ancho, alto, carriles, nodos: [...nodos.values()], aristas };
}

function svg(tag, attrs, texto) {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) n.setAttribute(k, String(v));
  if (texto !== undefined) n.textContent = texto;
  return n;
}

export function descripcionNodo(n) {
  return [n.id, n.lineas.join(' '), n.decision ? 'decisión' : '', n.fuera ? 'fuera del sistema' : '', n.confirmado ? 'confirmado' : 'sin confirmar',
    n.inicio ? 'inicio' : '', n.fin ? 'final' : ''].filter(Boolean).join(', ');
}

// Devuelve un <svg>. alElegir(id) se llama al hacer clic o Enter sobre un paso.
export function dibujar(mapa, alElegir, sufijoId = '', resaltados = null) {
  const L = disenar(mapa);
  const raiz = svg('svg', { class: 'sv-mapa-svg', viewBox: `0 0 ${L.ancho} ${L.alto}`, width: L.ancho, height: L.alto, role: 'group',
    'aria-label': 'Diagrama del proceso' });
  const defs = svg('defs');
  const marca = svg('marker', { id: 'sv-flecha' + sufijoId, viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: 'auto-start-reverse' });
  marca.appendChild(svg('path', { d: 'M0 0 L10 5 L0 10 z', class: 'sv-mapa-flecha' }));
  defs.appendChild(marca);
  raiz.appendChild(defs);
  L.carriles.forEach((c, i) => {
    raiz.appendChild(svg('rect', { class: 'sv-mapa-carril sv-mapa-carril--' + (i % 2 ? 'b' : 'a'), x: 0, y: c.y, width: L.ancho, height: c.alto }));
    const g = svg('text', { class: 'sv-mapa-carril__nombre', x: MARGEN, y: c.y + c.alto / 2 });
    partirTexto(c.nombre, 18, 3).forEach((linea, k) => g.appendChild(svg('tspan', { x: MARGEN, dy: k ? 15 : 0 }, linea)));
    raiz.appendChild(g);
  });
  for (const a of L.aristas) {
    raiz.appendChild(svg('path', { class: 'sv-mapa-arista', d: a.d, 'marker-end': 'url(#sv-flecha' + sufijoId + ')' }));
    if (a.etiqueta) raiz.appendChild(svg('text', { class: 'sv-mapa-arista__etiqueta', x: a.lx, y: a.ly, 'text-anchor': 'middle' }, partirTexto(a.etiqueta, 18, 1)[0]));
  }
  for (const n of L.nodos) {
    const clases = ['sv-mapa-nodo', n.fuera ? 'sv-mapa-nodo--fuera' : 'sv-mapa-nodo--dentro', n.confirmado ? 'sv-mapa-nodo--confirmado' : 'sv-mapa-nodo--borrador'];
    if (n.propuesto) clases.push('sv-mapa-nodo--propuesto');
    if (resaltados && resaltados.includes(n.id)) clases.push('sv-mapa-tramo');      // los pasos del tramo que se va a quitar
    const g = svg('g', { class: clases.join(' '), tabindex: 0, role: 'button', 'aria-label': descripcionNodo(n), 'data-paso': n.id });
    if (n.decision) {
      const cx = n.x + n.w / 2, cy = n.y + n.h / 2;
      g.appendChild(svg('polygon', { class: 'sv-mapa-forma', points: `${cx},${n.y} ${n.x + n.w},${cy} ${cx},${n.y + n.h} ${n.x},${cy}` }));
    } else {
      g.appendChild(svg('rect', { class: 'sv-mapa-forma', x: n.x, y: n.y, width: n.w, height: n.h, rx: n.fin || n.inicio ? 26 : 6 }));
    }
    g.appendChild(svg('text', { class: 'sv-mapa-nodo__id', x: n.x + 8, y: n.y + 13 }, n.id));
    const t = svg('text', { class: 'sv-mapa-nodo__texto', x: n.x + n.w / 2, y: n.y + n.h / 2 - (n.lineas.length - 1) * 7 + 4, 'text-anchor': 'middle' });
    n.lineas.forEach((linea, k) => t.appendChild(svg('tspan', { x: n.x + n.w / 2, dy: k ? 14 : 0 }, linea)));
    g.appendChild(t);
    if (alElegir) {
      g.addEventListener('click', () => alElegir(n.id));
      g.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); alElegir(n.id); } });
    }
    raiz.appendChild(g);
  }
  return raiz;
}
