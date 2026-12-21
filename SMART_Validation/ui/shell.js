// Marco de SMART Validation: navegacion lateral, rutas por hash y pantallas.
import { parseRoute, buildHash } from './router.js';
import { el, vaciar } from './dom.js';
import { api } from './api.js';
import { ocultarClasica, alRecargarPorSuCuenta, proyectoActivo, nombreProyectoActivo, cerrarSesionClasica, reenviarActividad, alActividadClasica } from './legacy-frame.js';
import { iniciarInactividad, tiemposDePrueba } from './inactividad.js';
import { iniciarCapturaFlotante } from './captura-flotante.js';
import { SECCIONES } from './secciones.js';
import { renderProyectos } from './screens/proyectos.js';
import { renderSeccionClasica } from './screens/seccion-clasica.js';
import { renderAdminUsuarios } from './screens/admin-usuarios.js';
import { renderAdminAuditoria } from './screens/admin-auditoria.js';
import { renderProyectoAuditoria } from './screens/proyecto-auditoria.js';
import { renderProyectoAccesos } from './screens/proyecto-accesos.js';
import { renderReporteEjecuciones } from './screens/reporte-ejecuciones.js';
import { renderDocumentos } from './screens/documentos.js';
import { renderResumen } from './screens/resumen.js';
import { renderFicha } from './screens/ficha.js';
import { renderMapaProceso } from './screens/mapa-proceso.js';   // MAPEADOR
import { renderListaProcesos } from './screens/mapa-procesos.js';   // MAPEADOR: lista de procesos (nivel 1)
import { renderRedactar } from './screens/redactar.js';   // REDACTORES
import { etiquetaRol, puede, seccionesProyecto, seccionInicialProyecto, navegacionGeneral, accionesClasicas } from './permisos.js';

const TITULOS_ADMIN = { usuarios: 'Usuarios y accesos', auditoria: 'Auditoría', configuracion: 'Configuración' };
const ETIQUETAS_MENU = { redactar: 'Redactar' };   // el menú usa una etiqueta corta; el título de la pantalla es el de TITULOS_PROYECTO
const TITULO_PROCESOS = 'Procesos del sistema';   // con el interruptor de procesos encendido, «Mapa del proceso» pasa a ser la lista de procesos
const TITULOS_PROYECTO = {
  ficha: 'Ficha del sistema', mapa: 'Mapa del proceso', redactar: 'Redactar documentos', resumen: 'Resumen', documentos: 'Documentos', ejecucion: 'Ejecución', reporte: 'Reporte de ejecuciones', trazabilidad: 'Trazabilidad',
  libro: 'Libro de validación', accesos: 'Accesos', auditoria: 'Auditoría del proyecto'
};

// Logo de Alfa: la letra griega en trazo blanco dentro del escudo de DRP. Decorativo (el nombre va siempre en texto).
function logoAlfa() {
  const NS = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(NS, 'svg');
  for (const [k, v] of Object.entries({ width: '27', height: '30', viewBox: '0 0 32 36', 'aria-hidden': 'true', focusable: 'false' })) svg.setAttribute(k, v);
  const escudo = document.createElementNS(NS, 'path');
  for (const [k, v] of Object.entries({ d: 'M16 2L29 7V19C29 26.500 23.500 31.500 16 34C8.500 31.500 3 26.500 3 19V7Z', fill: 'none', stroke: '#c8921a', 'stroke-width': '2', 'stroke-linejoin': 'round' })) escudo.setAttribute(k, v);
  const g = document.createElementNS(NS, 'g');
  g.setAttribute('transform', 'translate(8.300 9.500) scale(.48)');
  const letra = document.createElementNS(NS, 'path');
  for (const [k, v] of Object.entries({ d: 'M27 6C23 17 18 27 11 27C6 27 4 22 4 16.5C4 11 7 6 11.500 6C18 6 20 17 22 22.500C23 25.500 25 27 28 26', fill: 'none', stroke: '#fff', 'stroke-width': '4.600', 'stroke-linecap': 'round', 'stroke-linejoin': 'round' })) letra.setAttribute(k, v);
  g.appendChild(letra);
  svg.append(escudo, g);
  return svg;
}

const marco = document.querySelector('.sv-marco');
const nav = document.getElementById('sv-nav');
const principal = document.getElementById('sv-contenido');
const vista = document.getElementById('sv-vista');
const clasica = document.getElementById('sv-clasica');
const botonMenu = document.getElementById('sv-menu');
// Ruta de navegacion (migas): arriba del contenido, antes de la vista. Se arma en renderNav.
const migas = el('nav', { class: 'sv-migas', 'aria-label': 'Ruta de navegación', hidden: true });
principal.insertBefore(migas, vista);

let usuario = null;
let ticket = 0;
let controlRuta = null; // cancela los pedidos en segundo plano de la pantalla anterior
let avisoPendiente = null;
let primeraVez = true;
let mapeadorActivo = false;   // MAPEADOR: lo informa el servidor (agentes/estado); sin dato, la seccion no se muestra
let procesosActivo = false;   // MAPEADOR: varios procesos por proyecto (interruptor aparte); apagado, la pantalla de siempre
let redactarActivo = false;   // REDACTORES: igual, por agentes/estado (alguno de los tipos encendido)
let rutaActual = null;
let idAlEntrar = null;

function enlace(texto, hash, activo, extra) {
  return el('a', { class: 'sv-nav__item', href: hash, 'aria-current': activo ? 'page' : null }, texto, extra || null);
}

function iniciales(nombre) {
  const letras = String(nombre || '?').trim().split(/\s+/).slice(0, 2).map((p) => p.charAt(0).toUpperCase());
  return letras.join('') || '?';
}

async function cerrarSesion() {
  try { await api('/auth/logout', { metodo: 'POST', cuerpo: {} }); } catch (_) { /* igual se va al login */ }
  cerrarSesionClasica();
  location.replace('/login.html');
}

// Migas: donde estoy y como volver. En Proyectos no hacen falta. El ultimo tramo es la pagina actual.
function renderMigas(ruta, proyecto) {
  vaciar(migas);
  let tramos = null;
  if (ruta.vista === 'proyecto') {
    tramos = [['Proyectos', '#proyectos'],
      [(proyecto && proyecto.name) || 'Proyecto', buildHash({ vista: 'proyecto', proyectoId: ruta.proyectoId, seccion: seccionInicial() })],
      [TITULOS_PROYECTO[ruta.seccion] || 'Sección', null]];
  } else if (ruta.vista === 'gestionar') {
    tramos = [['Proyectos', '#proyectos'], ['Gestionar proyectos', null]];
  } else if (ruta.vista === 'admin') {
    tramos = [['Administración', null], [ruta.seccion === 'auditoria-local' ? 'Registro local' : (TITULOS_ADMIN[ruta.seccion] || 'Sección'), null]];
  }
  migas.hidden = !tramos;
  if (!tramos) return;
  migas.appendChild(el('ol', { class: 'sv-migas__lista' }, tramos.map(([texto, hash], i) => {
    const ultimo = i === tramos.length - 1;
    return el('li', { class: 'sv-migas__item' }, hash && !ultimo
      ? el('a', { href: hash }, texto)
      : el('span', { class: ultimo ? 'sv-migas__actual' : null, 'aria-current': ultimo ? 'page' : null }, texto));
  })));
}

function renderNav(ruta, proyecto) {
  renderMigas(ruta, proyecto);
  vaciar(nav);
  nav.appendChild(el('div', { class: 'sv-nav__marca' },
    el('div', { class: 'sv-nav__logo', 'aria-hidden': 'true' }, logoAlfa()),
    el('div', { class: 'sv-nav__nombre' },
      el('span', { class: 'sv-nav__app' }, 'Alfa'),
      el('span', { class: 'sv-nav__org' }, 'DRP Assurance'))));

  if (ruta.vista === 'proyecto') {
    nav.appendChild(el('div', { class: 'sv-nav__grupo' },
      el('a', { class: 'sv-nav__item sv-nav__volver', href: '#proyectos' },
        el('span', { class: 'sv-nav__flecha', 'aria-hidden': 'true' }, '←'), 'Todos los proyectos'),
      el('div', { class: 'sv-nav__proyecto', role: 'group', 'aria-label': 'Proyecto abierto' },
        proyecto && (proyecto.code || proyecto.system_name) ? el('span', { class: 'sv-nav__codigo' }, proyecto.code || proyecto.system_name) : null,
        el('span', { class: 'sv-nav__proyecto-nombre' }, (proyecto && proyecto.name) || 'Proyecto'),
        proyecto && proyecto.local ? el('span', { class: 'sv-pildora sv-pildora--neutro' }, 'Solo en este equipo') : null)));
    const secciones = seccionesProyecto(usuario).filter((s) => (s !== 'mapa' || mapeadorActivo) && (s !== 'redactar' || redactarActivo));   // MAPEADOR, REDACTORES
    if (secciones.length) {
      nav.appendChild(el('div', { class: 'sv-nav__grupo', role: 'group', 'aria-labelledby': 'sv-nav-secciones' },
        el('span', { class: 'sv-nav__titulo', id: 'sv-nav-secciones' }, 'Secciones'),
        secciones.map((s) => enlace((s === 'mapa' && procesosActivo) ? TITULO_PROCESOS : (ETIQUETAS_MENU[s] || TITULOS_PROYECTO[s]), buildHash({ vista: 'proyecto', proyectoId: ruta.proyectoId, seccion: s }), ruta.seccion === s))));
    }
  } else {
    const general = navegacionGeneral(usuario);
    nav.appendChild(el('div', { class: 'sv-nav__grupo' },
      enlace('Proyectos', '#proyectos', ruta.vista === 'proyectos' || ruta.vista === 'gestionar'),
      general.planillas ? enlace('Planillas', '#planillas', ruta.vista === 'planillas') : null));
    if (general.admin.length) {
      nav.appendChild(el('div', { class: 'sv-nav__grupo' },
        el('span', { class: 'sv-nav__titulo' }, 'Administración'),
        general.admin.map((s) => enlace(TITULOS_ADMIN[s], '#admin/' + s, ruta.vista === 'admin'
          && (ruta.seccion === s || (s === 'auditoria' && ruta.seccion === 'auditoria-local'))))));
    }
  }

  nav.appendChild(el('div', { class: 'sv-nav__usuario' },
    el('div', { class: 'sv-nav__avatar', 'aria-hidden': 'true' }, iniciales(usuario && usuario.displayName)),
    el('div', { class: 'sv-nav__quien' },
      el('span', { class: 'sv-nav__persona' }, (usuario && (usuario.displayName || usuario.username)) || ''),
      el('span', { class: 'sv-nav__rol' }, etiquetaRol(usuario))),
    el('button', { type: 'button', class: 'sv-nav__salir', on: { click: cerrarSesion } }, 'Cerrar sesión')));
}

function cerrarMenu() {
  marco.classList.remove('sv-marco--menu');
  botonMenu.setAttribute('aria-expanded', 'false');
}

// Seccion con la que se abre un proyecto segun el rol.
function seccionInicial() {
  return seccionInicialProyecto(usuario) || 'ejecucion';
}

// Rutas que el rol no puede ver: devuelve el hash al que hay que ir, o null si puede quedarse.
function redireccion(ruta) {
  if (ruta.vista === 'proyecto') {
    if (!seccionesProyecto(usuario).includes(ruta.seccion)) {
      const inicial = seccionInicialProyecto(usuario);
      return inicial ? buildHash({ vista: 'proyecto', proyectoId: ruta.proyectoId, seccion: inicial }) : null;
    }
  } else if (ruta.vista === 'admin') {
    // El registro local del navegador cuelga de Auditoría: se permite a quien ve Auditoría.
    const clave = ruta.seccion === 'auditoria-local' ? 'auditoria' : ruta.seccion;
    if (!navegacionGeneral(usuario).admin.includes(clave)) return '#proyectos';
  } else if (ruta.vista === 'planillas') {
    if (!navegacionGeneral(usuario).planillas) return '#proyectos';
  } else if (ruta.vista === 'gestionar') {
    if (!puede(usuario, 'crear_proyecto')) return '#proyectos';
  }
  return null;
}

function mostrarSinAcceso(ruta) {
  renderNav(ruta, null);
  principal.classList.remove('sv-contenido--clasica');
  ocultarClasica();
  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, 'Sin acceso');
  vaciar(vista);
  vista.append(
    el('div', { class: 'sv-cabecera' }, el('div', { class: 'sv-cabecera__titulos' }, titulo)),
    el('div', { class: 'sv-aviso', role: 'note' }, 'Tu cuenta no tiene acceso a Alfa.'));
  return titulo;
}

// Titulo de la pestaña del navegador: seccion · proyecto · SMART Validation.
function tituloProyecto(proyecto) {
  return proyecto && proyecto.name ? ' · ' + proyecto.name : '';
}

function irAProyectos(aviso) {
  avisoPendiente = aviso || null;
  if (location.hash === '#proyectos') enrutar(); else location.hash = '#proyectos';
}

// Error de red o 5xx al abrir un proyecto: no se expulsa al usuario, se ofrece reintentar.
function mostrarErrorConexion(ruta, reintentar) {
  renderNav(ruta, null);
  principal.classList.remove('sv-contenido--clasica');
  ocultarClasica();
  vaciar(vista);
  vista.appendChild(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' },
    'No se pudo conectar con el servidor. ',
    el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: reintentar } }, 'Reintentar')));
}

async function enrutar() {
  const mio = ++ticket;
  if (controlRuta) controlRuta.abort();
  controlRuta = new AbortController();
  const senal = controlRuta.signal;
  const vigente = () => mio === ticket;
  const ruta = parseRoute(location.hash);
  rutaActual = ruta;
  idAlEntrar = null;
  cerrarMenu();
  let titulo = null;
  let proyecto = null;

  // La interfaz solo oculta: el servidor rechaza igual. Aca se evita mostrar pantallas que el rol no usa.
  const destino = redireccion(ruta);
  if (destino) { location.replace(destino); return; }
  if (ruta.vista === 'proyecto' && !seccionInicialProyecto(usuario)) {
    const t = mostrarSinAcceso(ruta);
    if (vigente() && !primeraVez) t.focus({ preventScroll: true });
    primeraVez = false;
    return;
  }

  if (ruta.vista === 'proyecto') {
    try {
      const datos = await api('/api/projects/' + encodeURIComponent(ruta.proyectoId));
      proyecto = datos.project || null;
    } catch (e) {
      if (!vigente()) return;
      if (e && e.estado === 401) return;
      if (e && (e.estado === 403 || e.estado === 404)) {
        // Proyecto que solo existe en este equipo (p. ej. el demo): si la clasica ya lo tiene activo, se muestra igual.
        if (proyectoActivo() === ruta.proyectoId) {
          const nombre = await nombreProyectoActivo();
          if (!vigente()) return;
          proyecto = { name: nombre || 'Proyecto local', local: true };
        } else {
          irAProyectos('No existe o no tenés acceso a ese proyecto.');
          return;
        }
      } else {
        mostrarErrorConexion(ruta, enrutar);
        return;
      }
    }
    if (!vigente()) return;
    // MAPEADOR: el interruptor del servidor decide si la seccion existe; ante cualquier falla queda oculta.
    mapeadorActivo = false;
    procesosActivo = false;
    redactarActivo = false;
    try {
      const est = await api('/api/projects/' + encodeURIComponent(ruta.proyectoId) + '/agentes/estado', { senal });
      mapeadorActivo = !!(est && est.mapeador && est.mapeador.habilitado);
      procesosActivo = mapeadorActivo && !!(est.mapeador.procesos);
      redactarActivo = !!(est && est.redactores && typeof est.redactores === 'object' && Object.values(est.redactores).some((v) => v === true));
    } catch (_) { mapeadorActivo = false; procesosActivo = false; redactarActivo = false; }
    if (!vigente()) return;
    if ((ruta.seccion === 'mapa' && !mapeadorActivo) || (ruta.seccion === 'redactar' && !redactarActivo)) {
      location.hash = buildHash({ vista: 'proyecto', proyectoId: ruta.proyectoId, seccion: seccionInicial() });
      return;
    }
  }

  renderNav(ruta, proyecto);
  document.title = 'Alfa';
  const aviso = avisoPendiente;
  avisoPendiente = null;

  if (ruta.vista === 'proyectos') {
    principal.classList.remove('sv-contenido--clasica');
    ocultarClasica();
    document.title = 'Proyectos · Alfa';
    titulo = await renderProyectos({
      vista, aviso, usuario,
      alCrearProyecto: (id) => { location.hash = buildHash({ vista: 'proyecto', proyectoId: id, seccion: 'accesos' }); },
      irAProyecto: (id) => { location.hash = buildHash({ vista: 'proyecto', proyectoId: id, seccion: seccionInicial() }); },
      nuevoProyecto: () => { location.hash = buildHash({ vista: 'gestionar' }); },
      gestionarProyectos: () => { location.hash = buildHash({ vista: 'gestionar' }); },
      vigente, senal
    });
  } else if (ruta.vista === 'admin' && ruta.seccion === 'usuarios') {
    // Pantalla propia del marco.
    principal.classList.remove('sv-contenido--clasica');
    ocultarClasica();
    document.title = 'Usuarios y accesos · Alfa';
    titulo = await renderAdminUsuarios({ vista, usuario, vigente });
  } else if (ruta.vista === 'admin' && ruta.seccion === 'auditoria') {
    // Pantalla propia del marco: registro central del servidor (el local de este navegador sigue en 'auditoria-local').
    principal.classList.remove('sv-contenido--clasica');
    ocultarClasica();
    document.title = 'Registro de auditoría del servidor · Alfa';
    titulo = await renderAdminAuditoria({ vista, vigente });
  } else if (ruta.vista === 'proyecto' && (ruta.seccion === 'accesos' || ruta.seccion === 'reporte' || ruta.seccion === 'auditoria' || ruta.seccion === 'ficha' || ruta.seccion === 'mapa' || ruta.seccion === 'redactar')) {
    // Pantallas propias del marco (provisorias hasta las Tasks 12 y 13).
    principal.classList.remove('sv-contenido--clasica');
    ocultarClasica();
    document.title = (ruta.seccion === 'mapa' && procesosActivo ? TITULO_PROCESOS : TITULOS_PROYECTO[ruta.seccion]) + tituloProyecto(proyecto) + ' · Alfa';
    // `proceso`: codigo del proceso de la ruta (solo con el interruptor de procesos encendido; si no, null y rutas viejas).
    const ctx = { vista, proyectoId: ruta.proyectoId, proyecto, usuario, vigente, senal, doc: ruta.doc || null,
                  proceso: procesosActivo && ruta.seccion === 'mapa' ? (ruta.proceso || null) : null, procesosActivo };
    titulo = ruta.seccion === 'accesos' ? await renderProyectoAccesos(ctx)
      : ruta.seccion === 'ficha' ? await renderFicha(ctx)
      : ruta.seccion === 'mapa' ? await (procesosActivo && !ctx.proceso ? renderListaProcesos(ctx) : renderMapaProceso(ctx))   // MAPEADOR: con varios procesos, primero la lista
      : ruta.seccion === 'redactar' ? await renderRedactar(ctx)   // REDACTORES
      : ruta.seccion === 'auditoria' ? await renderProyectoAuditoria(ctx) : await renderReporteEjecuciones(ctx);
  } else if (ruta.vista === 'proyecto' && (ruta.seccion === 'documentos' || ruta.seccion === 'resumen')) {
    // Pantallas propias del marco. Documentos puede mostrar la clasica dentro de si misma (modoClasica).
    principal.classList.remove('sv-contenido--clasica');
    ocultarClasica();
    document.title = TITULOS_PROYECTO[ruta.seccion] + tituloProyecto(proyecto) + ' · Alfa';
    const ctx = {
      vista, clasica, proyectoId: ruta.proyectoId, proyecto, usuario, vigente, senal, doc: ruta.doc || null,
      modoClasica: (activo) => { if (vigente()) principal.classList.toggle('sv-contenido--clasica', activo); },
      alFallarProyecto: () => irAProyectos('No se pudo abrir el proyecto')
    };
    titulo = ruta.seccion === 'documentos' ? await renderDocumentos(ctx) : await renderResumen(ctx);
  } else {
    let clave;
    let subtitulo = null;
    if (ruta.vista === 'proyecto') { clave = ruta.seccion; subtitulo = proyecto && proyecto.name; }
    else if (ruta.vista === 'admin') clave = 'admin/' + ruta.seccion;
    else clave = ruta.vista;
    const def = SECCIONES[clave] || { titulo: 'Sección', acciones: [] };
    principal.classList.toggle('sv-contenido--clasica', !def.sinClasica);
    document.title = def.titulo + (ruta.vista === 'proyecto' ? tituloProyecto(proyecto) : '') + ' · Alfa';
    let aviso = null;
    if (def.aviso) {
      const d = def.aviso.destino;
      aviso = { texto: def.aviso.texto, enlace: def.aviso.enlace,
        hash: buildHash(d.vista === 'proyecto' ? { vista: 'proyecto', proyectoId: ruta.proyectoId, seccion: d.seccion } : d) };
    }
    titulo = await renderSeccionClasica({
      vista, clasica, seccion: clave.replace(/\//g, '-'), sinClasica: def.sinClasica === true, titulo: def.titulo, subtitulo, acciones: accionesClasicas(clave, usuario, def.acciones), principales: def.principales, aviso,
      alMostrar: () => { if (vigente() && ruta.vista === 'gestionar') idAlEntrar = proyectoActivo(); },
      proyectoId: ruta.vista === 'proyecto' ? ruta.proyectoId : null,
      vigente,
      alFallarProyecto: () => irAProyectos('No se pudo abrir el proyecto')
    });
  }
  if (vigente()) principal.scrollTop = 0;   // cada seccion empieza arriba
  if (vigente() && titulo && !primeraVez) titulo.focus({ preventScroll: true });
  primeraVez = false;
}

// La clasica se recargo por su cuenta (p. ej. abrieron otro proyecto desde su modal): el marco la sigue.
alRecargarPorSuCuenta((idNuevo) => {
  if (!idNuevo || !rutaActual) return;
  const cambio = (rutaActual.vista === 'proyecto' && rutaActual.proyectoId !== idNuevo)
    || (rutaActual.vista === 'gestionar' && idNuevo !== idAlEntrar);
  if (cambio) location.hash = buildHash({ vista: 'proyecto', proyectoId: idNuevo, seccion: seccionInicial() });
});

function activarInactividad() {
  const inact = iniciarInactividad({
    ...(tiemposDePrueba(location.search, location.hostname) || {}),
    alCerrar: cerrarSesion,
    reenviar: reenviarActividad
  });
  alActividadClasica(() => inact.registrar());
  iniciarCapturaFlotante();
}

async function iniciar() {
  botonMenu.addEventListener('click', () => {
    const abierto = marco.classList.toggle('sv-marco--menu');
    botonMenu.setAttribute('aria-expanded', abierto ? 'true' : 'false');
    if (abierto) { const primero = nav.querySelector('a'); if (primero) primero.focus(); }
  });
  // El enlace "Saltar al contenido" no puede cambiar el hash (es la ruta del marco): solo mueve el foco.
  document.getElementById('sv-saltar').addEventListener('click', (e) => {
    e.preventDefault();
    principal.focus();
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && marco.classList.contains('sv-marco--menu')) { cerrarMenu(); botonMenu.focus(); }
  });
  window.addEventListener('hashchange', enrutar);
  try {
    const sesion = await api('/auth/session');
    usuario = { username: sesion.username, displayName: sesion.displayName, role: sesion.role, isSuperadmin: sesion.isSuperadmin === true };
  } catch (e) {
    if (e.estado === 401) return;
    vaciar(vista);
    vista.appendChild(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' },
      'No se pudo verificar la sesión. ',
      el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => location.reload() } }, 'Reintentar')));
    return;
  }
  activarInactividad();
  await enrutar();
}

iniciar();
