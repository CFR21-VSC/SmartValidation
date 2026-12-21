// Prueba (Node puro) de los personajes de los agentes: js/personajes.js y los .svg de img/personajes/.
const fs = require('fs');
const path = require('path');
const SRV = path.resolve(__dirname, '..', '..');
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA ') + m); if (!c) fallos++; };

// DOM minimo: lo justo para que crear() arme nodos.
function nodo(tag) {
  const n = { tag, children: [], attrs: {}, className: '', _cls: new Set(),
    appendChild(h) { this.children.push(h); return h; }, setAttribute(k, v) { this.attrs[k] = String(v); },
    classList: { toggle(c, si) { if (si) n._cls.add(c); else n._cls.delete(c); } } };
  return n;
}
global.document = { createElement: nodo };
const P = require(path.join(SRV, 'js', 'personajes.js'));

const IDS = ['gampi', 'reedi', 'mapi', 'requi', 'riski'], TAMS = ['chico', 'mediano', 'grande'];
const NOMBRES = { gampi: 'Gampi', reedi: 'Reedi', mapi: 'Mapi', requi: 'Requi', riski: 'Riski' };
for (const id of IDS) for (const t of TAMS) {
  const c = P.crear(id, t), img = c.children[0];
  const archivo = path.join(SRV, 'img', 'personajes', path.basename(img.src));
  ok(c.className === `pj pj-${t} pj-${id}` && img.alt === NOMBRES[id] && fs.existsSync(archivo), `${id} ${t}: elemento con alt «${NOMBRES[id]}» y archivo ${path.basename(img.src)} existente`);
  ok(img.src.endsWith(t === 'chico' ? id + '-chico.svg' : id + '.svg'), `${id} ${t}: el chico usa la variante compacta`);
  const d = P.crear(id, t, { decorativo: true });
  ok(d.children[0].alt === '' && d.attrs['aria-hidden'] === 'true', `${id} ${t}: decorativo con alt vacío y aria-hidden`);
}
ok(P.crear('mapi', 'mediano', { pensando: true })._cls.has('pj-pensando') && !P.crear('mapi', 'mediano')._cls.has('pj-pensando'), 'el estado «pensando» se enciende solo si se pide');
let lanza = 0; try { P.crear('otro', 'chico'); } catch (e) { lanza++; } try { P.crear('mapi', 'enorme'); } catch (e) { lanza++; }
ok(lanza === 2, 'un personaje o tamaño desconocido falla en vez de armar una ruta');

// Archivos .svg: bien formados, con título, sin scripts, sin recursos externos, sin ids (no hay nada que repetir entre instancias).
for (const id of IDS) for (const suf of ['', '-chico']) {
  const f = id + suf + '.svg', t = fs.readFileSync(path.join(SRV, 'img', 'personajes', f), 'utf8');
  const abre = (t.match(/<[a-zA-Z]/g) || []).length, cierra = (t.match(/<\/[a-zA-Z]+>|\/>/g) || []).length;
  ok(/^<svg xmlns="http:\/\/www\.w3\.org\/2000\/svg" viewBox="0 0 \d+ \d+"/.test(t) && t.trim().endsWith('</svg>') && abre === cierra, `${f}: SVG bien formado (${abre} etiquetas)`);
  ok(t.includes('<title>' + NOMBRES[id] + '</title>'), `${f}: título «${NOMBRES[id]}»`);
  ok(!/<script|onload|href=|url\(|\sid=|style=|<image|<foreignObject/i.test(t), `${f}: sin scripts, recursos externos, ids ni estilos en línea`);
  const colores = new Set((t.match(/#[0-9A-Fa-f]{6}\b/g) || []).map((x) => x.toUpperCase()));
  ok([...colores].every((c) => ['#203B4F', '#2F5573', '#5F829C', '#BFDF37', '#C3D0DC', '#FFFFFF', '#F4F7FA'].includes(c)), `${f}: solo colores de la paleta de marca (sin dorado)`);
}
// Compartido por las dos interfaces: la página clásica lo carga como script y el marco nuevo lo importa.
const html = fs.readFileSync(path.join(SRV, 'index.html'), 'utf8'), mapa = fs.readFileSync(path.join(SRV, 'ui', 'screens', 'mapa-proceso.js'), 'utf8');
ok(/<script src="js\/personajes\.js/.test(html) && /import '\/js\/personajes\.js'/.test(mapa), 'misma fuente en index.html (script) y en la pantalla del mapa (import)');
const css = fs.readFileSync(path.join(SRV, 'css', 'personajes.css'), 'utf8');
ok(/@media \(prefers-reduced-motion: no-preference\)[^}]*animation/.test(css) && !/^\s*\.pj[^{]*\{[^}]*animation/m.test(css.replace(/@media[\s\S]*?\n\}/g, '')), 'las animaciones solo existen dentro de prefers-reduced-motion: no-preference');
console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTodo bien');
process.exit(fallos ? 1 : 0);
