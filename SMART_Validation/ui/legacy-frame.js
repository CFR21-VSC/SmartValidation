// Pagina clasica incrustada en un unico iframe del mismo origen. El iframe se crea una sola vez y nunca
// se reubica en el DOM (moverlo lo recargaria): el contenedor es fijo y solo se oculta o se muestra.
import { el } from './dom.js';

const URL_CLASICA = '/index.html?embed=1';
const LIMITE_MS = 90000;
const AVISO_LENTO_MS = 8000;
export const TEXTO_ABRIENDO = 'Abriendo…';
export const TEXTO_ABRIENDO_LENTO = 'Abriendo… los proyectos grandes pueden tardar';

let marco = null;
let contenedorActual = null;
let estado = 'cargando';
let esperando = [];
let cola = Promise.resolve();
let oyentes = [];
let cargaPropia = false; // la primera carga del iframe la inicio el marco
let aperturas = 0;       // cambios de proyecto iniciados por el marco en curso
let oyentesActividad = [];
let oyenteEstado = null;
let oyentesFlotante = [];
let oyentesDescarga = [];
let oyentesFicha = [];
let textoAbriendo = null;
let relojLento = null;
let seccionPedida = null; // seccion del marco que la clasica debe mostrar (se reaplica si la clasica se recarga)

// Actividad del usuario dentro de la clasica (para el temporizador de inactividad del marco).
export function alActividadClasica(fn) { oyentesActividad.push(fn); }
// Un unico oyente de cambios de estado ('cargando' | 'listo'); registrar otro reemplaza al anterior.
export function alCambiarEstado(fn) { oyenteEstado = fn; }
export function estadoClasica() { return estado; }

// Pedidos de la barra flotante de captura que llegan de la clasica (los atiende ui/captura-flotante.js).
export function alPedidoFlotante(fn) { oyentesFlotante.push(fn); }
// La clasica se esta descargando (recarga o cierre): sus ventanas flotantes quedarian huerfanas.
export function alDescargarClasica(fn) { oyentesDescarga.push(fn); }
// La clasica avisa que la ficha de un proyecto cambio (fn(projectId)). Devuelve la funcion que quita el oyente.
export function alFichaCambiada(fn) {
  oyentesFicha.push(fn);
  return () => { oyentesFicha = oyentesFicha.filter((f) => f !== fn); };
}
// Responde a la clasica con un mensaje de la lista cerrada de la barra flotante (solo ordenes y estado, nunca datos).
export function responderFlotante(ok, motivo) {
  try { if (marco && marco.contentWindow) marco.contentWindow.postMessage({ sv: 'captura-flotante-resultado', ok: ok === true, motivo: ok === true ? '' : String(motivo || 'error') }, location.origin); } catch (_) { /* la clasica ya no esta */ }
}
// Le entrega a la clasica la ventana flotante que abrio el marco (el documento de nivel superior). Devuelve true si la adopto.
export function entregarFlotante(ventana) {
  try {
    const C = marco && marco.contentWindow && marco.contentWindow.SVCaptura;
    return !!(C && typeof C.adoptarFlotante === 'function' && C.adoptarFlotante(ventana) === true);
  } catch (_) { return false; }
}

// El marco avisa (fn(projectId)) cuando la pagina clasica quedo lista por su cuenta
// (se recargo sola o cambio de proyecto desde su propio modal), no por una orden del marco.
export function alRecargarPorSuCuenta(fn) { oyentes.push(fn); }

function marcar(nuevo) {
  estado = nuevo;
  if (contenedorActual) contenedorActual.dataset.estado = nuevo;
  if (textoAbriendo) textoAbriendo.textContent = TEXTO_ABRIENDO;
  clearTimeout(relojLento);
  if (nuevo === 'cargando') {
    relojLento = setTimeout(() => { if (textoAbriendo && estado === 'cargando') textoAbriendo.textContent = TEXTO_ABRIENDO_LENTO; }, AVISO_LENTO_MS);
  }
  if (oyenteEstado) oyenteEstado(nuevo);
}

// Solo se aceptan avisos del mismo origen Y de la ventana de nuestro iframe.
window.addEventListener('message', (e) => {
  if (e.origin !== location.origin) return;
  if (!marco || e.source !== marco.contentWindow) return;
  const datos = e.data;
  if (datos && datos.sv === 'actividad') { oyentesActividad.forEach((f) => f()); return; }
  if (datos && datos.sv === 'captura-flotante') { oyentesFlotante.forEach((f) => f(datos)); return; }
  if (datos && datos.sv === 'ficha-cambio') {
    // Solo importa el id (una cadena corta): el aviso no trae datos de la ficha y nada de lo que trae se usa para armar HTML, direcciones ni codigo.
    if (typeof datos.projectId === 'string' && datos.projectId.length > 0 && datos.projectId.length <= 100) oyentesFicha.slice().forEach((f) => f(datos.projectId));
    return;
  }
  if (!datos || datos.sv !== 'legacy-ready') return;
  aplicarSeccion();
  marcar('listo');
  const propio = cargaPropia || aperturas > 0;
  cargaPropia = false;
  if (!propio) oyentes.forEach((f) => f(datos.projectId || null));
  const lista = esperando;
  esperando = [];
  lista.forEach((f) => f(datos));
});

function siguienteListo(limiteMs) {
  return new Promise((resolver, rechazar) => {
    const alListo = (datos) => { clearTimeout(reloj); resolver(datos); };
    const reloj = setTimeout(() => {
      esperando = esperando.filter((f) => f !== alListo);
      rechazar(new Error('La pantalla clásica tardó demasiado en abrir'));
    }, limiteMs);
    esperando.push(alListo);
  });
}

function legacy() {
  try { return (marco && marco.contentWindow && marco.contentWindow.SVLegacy) || null; } catch (_) { return null; }
}

// Le dice a la clasica en que seccion esta el marco: muestra solo lo de esa seccion y cierra las ventanas de la anterior.
function aplicarSeccion() {
  const L = legacy();
  if (!L || !seccionPedida || typeof L.setSection !== 'function') return;
  try { L.setSection(seccionPedida); } catch (_) { /* la clasica sigue funcionando sin el ajuste */ }
  // La ficha pudo cambiar en su pantalla: proveedor y version del formulario clasico son su espejo.
  try { if (typeof L.refrescarFicha === 'function') L.refrescarFicha(); } catch (_) { /* sin espejo: queda lo que mostraba */ }
}

export function fijarSeccion(clave) {
  seccionPedida = clave || null;
  if (estado === 'listo') aplicarSeccion();
}

// Cierra toda ventana o panel abierto en la clasica (sin descartar lo que haya en el editor).
export function cerrarVentanas() {
  const L = legacy();
  if (!L || typeof L.closeAll !== 'function') return;
  try { L.closeAll(); } catch (_) { /* nada que cerrar */ }
}

export function ocultarClasica() {
  if (contenedorActual) contenedorActual.hidden = true;
}

export async function mostrarClasica(contenedor) {
  contenedorActual = contenedor;
  contenedor.hidden = false;
  let primera = null;
  if (!marco) {
    marcar('cargando');
    cargaPropia = true;
    primera = siguienteListo(LIMITE_MS);
    primera.catch(() => {});
    marco = el('iframe', { class: 'sv-clasica__marco', src: URL_CLASICA, title: 'Sección del sistema' });
    // Si la clasica se recarga sola, se muestra "Abriendo…" hasta el siguiente legacy-ready.
    marco.addEventListener('load', () => {
      try {
        const loc = marco.contentWindow.location;
        // Sesion vencida: el servidor redirigio el iframe al login. El login se abre en la ventana de arriba.
        if (loc.href.indexOf('about:') !== 0 && loc.pathname !== '/index.html') {
          window.location.replace('/login.html');
          return;
        }
        marco.contentWindow.addEventListener('beforeunload', () => { oyentesDescarga.forEach((f) => f()); marcar('cargando'); });
      } catch (_) { /* otro origen: no aplica */ }
    });
    textoAbriendo = el('div', { class: 'sv-abriendo', role: 'status' }, TEXTO_ABRIENDO);
    contenedor.append(textoAbriendo, marco);
    marcar('cargando');
  } else {
    contenedor.dataset.estado = estado;
  }
  if (estado !== 'listo') await (primera || siguienteListo(LIMITE_MS));
  const L = legacy();
  if (!L) throw new Error('La pantalla clásica no está disponible');
  return L;
}

async function abrirInterno(id) {
  if (!marco) throw new Error('La pantalla clásica no está cargada');
  if (estado !== 'listo') await siguienteListo(LIMITE_MS);
  const L = legacy();
  if (!L) throw new Error('La pantalla clásica no está disponible');
  if (L.activeProjectId() === id) return;
  marcar('cargando');
  aperturas++;
  const listo = siguienteListo(LIMITE_MS);
  listo.catch(() => {});
  const falloCambio = new Promise((_, rechazar) => {
    Promise.resolve().then(() => L.switchProject(id)).catch((e) => {
      marcar('listo');
      rechazar(e);
    });
  });
  falloCambio.catch(() => {});
  try {
    await Promise.race([listo, falloCambio]);
  } catch (e) {
    if (estado !== 'listo') marcar('listo');
    throw e;
  } finally {
    aperturas--;
  }
  const despues = legacy();
  if (!despues || despues.activeProjectId() !== id) throw new Error('No se pudo abrir el proyecto');
}

// Las aperturas se encadenan: nunca hay dos cambios de proyecto a la vez.
export function abrirProyecto(id) {
  const p = cola.then(() => abrirInterno(id));
  cola = p.catch(() => {});
  return p;
}

export function proyectoActivo() {
  const L = legacy();
  try { return L ? L.activeProjectId() : null; } catch (_) { return null; }
}

export function listarAcciones() {
  const L = legacy();
  return L ? L.listActions() : [];
}

// Espera a que la clasica este lista (hasta el plazo) antes de ejecutar la accion.
export async function ejecutar(key) {
  if (estado !== 'listo') {
    try { await siguienteListo(LIMITE_MS); } catch (_) { return false; }
  }
  const L = legacy();
  return L ? Promise.resolve(L.runAction(key)) : false;
}

// Abre un documento del proyecto en el editor de la clasica (espera a que este lista). Nunca lanza:
// devuelve { ok: true } o { ok: false, reason }.
export async function abrirDocumento(datos) {
  if (estado !== 'listo') {
    try { await siguienteListo(LIMITE_MS); } catch (_) { return { ok: false, reason: 'tarde' }; }
  }
  const L = legacy();
  if (!L || typeof L.openDocument !== 'function') return { ok: false, reason: 'editor_no_disponible' };
  try {
    const r = await L.openDocument(datos);
    return r && typeof r === 'object' ? r : { ok: false, reason: 'error' };
  } catch (_) { return { ok: false, reason: 'error' }; }
}

export async function nombreProyectoActivo() {
  const L = legacy();
  try { return L && L.activeProjectName ? await L.activeProjectName() : null; } catch (_) { return null; }
}

// Limpieza local de la sesion dentro de la clasica (la misma que hace su propio "Cerrar sesion").
export function cerrarSesionClasica() {
  try {
    const L = legacy();
    if (L && L.logoutLocal) { L.logoutLocal(); return; }
    const VS = marco && marco.contentWindow && marco.contentWindow.ValidationSuite;
    if (VS && VS.auth && VS.auth.logout) VS.auth.logout();
  } catch (_) { /* si falla, igual se va al login */ }
}

// Avisa a la clasica que hubo actividad en el marco (reinicia su temporizador de inactividad).
export function reenviarActividad() {
  try { if (marco && marco.contentWindow) marco.contentWindow.postMessage({ sv: 'actividad' }, location.origin); } catch (_) {}
}
