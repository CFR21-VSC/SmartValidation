// Marco de SMART Validation: navegacion lateral, rutas por hash y pantallas.
import { parseRoute, buildHash, SECCIONES_PROYECTO } from './router.js';
import { el, vaciar } from './dom.js';
import { api } from './api.js';
import { ocultarClasica, alRecargarPorSuCuenta, proyectoActivo, nombreProyectoActivo, cerrarSesionClasica, reenviarActividad, alActividadClasica } from './legacy-frame.js';
import { iniciarInactividad, tiemposDePrueba } from './inactividad.js';
import { SECCIONES } from './secciones.js';
import { renderProyectos } from './screens/proyectos.js';
import { renderSeccionClasica } from './screens/seccion-clasica.js';
import { renderAdminUsuarios } from './screens/admin-usuarios.js';
import { renderAdminAuditoria } from './screens/admin-auditoria.js';

const ROLES = { admin: 'Administrador', superadmin: 'Superadministrador', auditor: 'Auditor', client: 'Cliente' };
const TITULOS_PROYECTO = {
  resumen: 'Resumen', documentos: 'Documentos', ejecucion: 'Ejecución', trazabilidad: 'Trazabilidad',
  firmas: 'Firmas', libro: 'Libro de validación', accesos: 'Accesos', auditoria: 'Audit trail'
};

const marco = document.querySelector('.sv-marco');
const nav = document.getElementById('sv-nav');
const principal = document.getElementById('sv-contenido');
const vista = document.getElementById('sv-vista');
const clasica = document.getElementById('sv-clasica');
const botonMenu = document.getElementById('sv-menu');

let usuario = null;
let ticket = 0;
let controlRuta = null; // cancela los pedidos en segundo plano de la pantalla anterior
let avisoPendiente = null;
let primeraVez = true;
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

function renderNav(ruta, proyecto) {
  vaciar(nav);
  nav.appendChild(el('div', { class: 'sv-nav__marca' },
    el('div', { class: 'sv-nav__logo', 'aria-hidden': 'true' }, 'SV'),
    el('div', { class: 'sv-nav__nombre' },
      el('span', { class: 'sv-nav__app' }, 'SMART Validation'),
      el('span', { class: 'sv-nav__org' }, 'DRP Assurance'))));

  if (ruta.vista === 'proyecto') {
    const grupo = el('div', { class: 'sv-nav__grupo' },
      enlace('← Todos los proyectos', '#proyectos', false),
      el('div', { class: 'sv-nav__proyecto' },
        proyecto && (proyecto.code || proyecto.system_name) ? el('span', { class: 'sv-nav__codigo' }, proyecto.code || proyecto.system_name) : null,
        el('span', { class: 'sv-nav__proyecto-nombre' }, (proyecto && proyecto.name) || 'Proyecto'),
        proyecto && proyecto.local ? el('span', { class: 'sv-pildora sv-pildora--neutro' }, 'Solo en este equipo') : null));
    SECCIONES_PROYECTO.forEach((s) => {
      grupo.appendChild(enlace(TITULOS_PROYECTO[s], buildHash({ vista: 'proyecto', proyectoId: ruta.proyectoId, seccion: s }), ruta.seccion === s));
    });
    nav.appendChild(grupo);
  } else {
    nav.appendChild(el('div', { class: 'sv-nav__grupo' },
      enlace('Proyectos', '#proyectos', ruta.vista === 'proyectos' || ruta.vista === 'gestionar'),
      enlace('Planillas', '#planillas', ruta.vista === 'planillas')));
    if (usuario && usuario.role !== 'client') {
      nav.appendChild(el('div', { class: 'sv-nav__grupo' },
        el('span', { class: 'sv-nav__titulo' }, 'Administración'),
        enlace('Usuarios y accesos', '#admin/usuarios', ruta.vista === 'admin' && ruta.seccion === 'usuarios'),
        enlace('Auditoría', '#admin/auditoria', ruta.vista === 'admin' && (ruta.seccion === 'auditoria' || ruta.seccion === 'auditoria-local')),
        enlace('Configuración', '#admin/configuracion', ruta.vista === 'admin' && ruta.seccion === 'configuracion')));
    }
  }

  nav.appendChild(el('div', { class: 'sv-nav__usuario' },
    el('div', { class: 'sv-nav__avatar', 'aria-hidden': 'true' }, iniciales(usuario && usuario.displayName)),
    el('div', { class: 'sv-nav__quien' },
      el('span', { class: 'sv-nav__persona' }, (usuario && (usuario.displayName || usuario.username)) || ''),
      el('span', { class: 'sv-nav__rol' }, ROLES[usuario && usuario.role] || (usuario && usuario.role) || '')),
    el('button', { type: 'button', class: 'sv-nav__salir', on: { click: cerrarSesion } }, 'Cerrar sesión')));
}

function cerrarMenu() {
  marco.classList.remove('sv-marco--menu');
  botonMenu.setAttribute('aria-expanded', 'false');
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
  }

  renderNav(ruta, proyecto);
  document.title = 'SMART Validation';
  const aviso = avisoPendiente;
  avisoPendiente = null;

  if (ruta.vista === 'proyectos') {
    principal.classList.remove('sv-contenido--clasica');
    ocultarClasica();
    document.title = 'Proyectos · SMART Validation';
    titulo = await renderProyectos({
      vista, aviso,
      irAProyecto: (id) => { location.hash = buildHash({ vista: 'proyecto', proyectoId: id, seccion: 'ejecucion' }); },
      nuevoProyecto: () => { location.hash = buildHash({ vista: 'gestionar' }); },
      gestionarProyectos: () => { location.hash = buildHash({ vista: 'gestionar' }); },
      vigente, senal
    });
  } else if (ruta.vista === 'admin' && ruta.seccion === 'usuarios') {
    // Pantalla propia del marco (reemplaza la accion clasica 'Gestionar usuarios').
    principal.classList.remove('sv-contenido--clasica');
    ocultarClasica();
    document.title = 'Usuarios y accesos · SMART Validation';
    titulo = await renderAdminUsuarios({ vista, usuario, vigente });
  } else if (ruta.vista === 'admin' && ruta.seccion === 'auditoria') {
    // Pantalla propia del marco: registro central del servidor (el local de este navegador sigue en 'auditoria-local').
    principal.classList.remove('sv-contenido--clasica');
    ocultarClasica();
    document.title = 'Registro de auditoría del servidor · SMART Validation';
    titulo = await renderAdminAuditoria({ vista, vigente });
  } else {
    principal.classList.add('sv-contenido--clasica');
    let clave;
    let subtitulo = null;
    if (ruta.vista === 'proyecto') { clave = ruta.seccion; subtitulo = proyecto && proyecto.name; }
    else if (ruta.vista === 'admin') clave = 'admin/' + ruta.seccion;
    else clave = ruta.vista;
    const def = SECCIONES[clave] || { titulo: 'Sección', acciones: [] };
    document.title = def.titulo + ' · SMART Validation';
    let aviso = null;
    if (def.aviso) {
      const d = def.aviso.destino;
      aviso = { texto: def.aviso.texto, enlace: def.aviso.enlace,
        hash: buildHash(d.vista === 'proyecto' ? { vista: 'proyecto', proyectoId: ruta.proyectoId, seccion: d.seccion } : d) };
    }
    titulo = await renderSeccionClasica({
      vista, clasica, titulo: def.titulo, subtitulo, acciones: def.acciones, aviso,
      alMostrar: () => { if (vigente() && ruta.vista === 'gestionar') idAlEntrar = proyectoActivo(); },
      proyectoId: ruta.vista === 'proyecto' ? ruta.proyectoId : null,
      autoEjecutar: ruta.vista === 'gestionar' ? 'btnSuiteProyectos' : null,
      vigente,
      alFallarProyecto: () => irAProyectos('No se pudo abrir el proyecto')
    });
  }
  if (vigente() && titulo && !primeraVez) titulo.focus({ preventScroll: true });
  primeraVez = false;
}

// La clasica se recargo por su cuenta (p. ej. abrieron otro proyecto desde su modal): el marco la sigue.
alRecargarPorSuCuenta((idNuevo) => {
  if (!idNuevo || !rutaActual) return;
  const cambio = (rutaActual.vista === 'proyecto' && rutaActual.proyectoId !== idNuevo)
    || (rutaActual.vista === 'gestionar' && idNuevo !== idAlEntrar);
  if (cambio) location.hash = buildHash({ vista: 'proyecto', proyectoId: idNuevo, seccion: 'ejecucion' });
});

function activarInactividad() {
  const inact = iniciarInactividad({
    ...(tiemposDePrueba(location.search, location.hostname) || {}),
    alCerrar: cerrarSesion,
    reenviar: reenviarActividad
  });
  alActividadClasica(() => inact.registrar());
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
    usuario = { username: sesion.username, displayName: sesion.displayName, role: sesion.role };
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
