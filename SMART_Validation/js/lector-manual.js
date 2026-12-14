/* Lector de manuales (etapa 1): diálogo del panel de Agentes.
   Elegir el PDF, convertirlo en el navegador (js/lector-pdf.js), autorizar su uso, darlo de alta, darlo de alta en «Documentos
   del cliente» de la ficha y pedir la reducción del texto. Muestra la pantalla A: qué secciones se leerían.

   Privacidad: el PDF nunca sale del navegador; solo viaja el texto ya convertido. Todo texto que viene del PDF o del servidor
   (títulos de sección, nombre de archivo, avisos) entra por nodos de texto, nunca como HTML. Nada del manual va a la consola,
   al almacenamiento del navegador, a una dirección ni a un mensaje de error. Todo vive en memoria mientras el diálogo está abierto
   y se descarta al cerrarlo; la selección de secciones no se guarda en esta etapa.

   Las funciones puras (validación, cuerpos de los pedidos, selección, textos) son `function nombre(...)` sin constantes externas
   para poder probarlas aisladas (tests/ui/lector-logica.test.cjs). */
(function () {
    'use strict';

    // ── Funciones puras ───────────────────────────────────────────────────

    function largoEnCaracteres(texto) {
        return Array.from(String(texto === null || texto === undefined ? '' : texto)).length;
    }

    /** Clave para comparar códigos: sin espacios de más y sin distinguir mayúsculas (el servidor compara igual). */
    function claveDeCodigo(codigo) {
        return String(codigo === null || codigo === undefined ? '' : codigo).normalize('NFKC').replace(/\s+/g, ' ').trim().toLowerCase();
    }

    /** Mismas reglas que el servidor. v = {archivo:{name,size}|null, codigo, titulo, version, motivo, autorizo}. */
    function validarFormulario(v, limites) {
        const L = limites || {};
        const maxBytes = typeof L.pdf_max_bytes === 'number' ? L.pdf_max_bytes : 50 * 1024 * 1024;
        const motivoMin = typeof L.motivo_min === 'number' ? L.motivo_min : 10;
        const motivoMax = typeof L.motivo_max === 'number' ? L.motivo_max : 500;
        const errores = {};
        const f = v || {};
        const a = f.archivo;
        if (!a || typeof a.name !== 'string') errores.archivo = 'Elegí el PDF del manual.';
        else if (!/\.pdf$/i.test(a.name)) errores.archivo = 'El archivo tiene que ser un PDF.';
        else if (a.name.length > 200) errores.archivo = 'El nombre del archivo es demasiado largo (máximo 200 caracteres).';
        else if (!(a.size > 0)) errores.archivo = 'El archivo está vacío.';
        else if (a.size > maxBytes) errores.archivo = 'El PDF supera los ' + Math.round(maxBytes / (1024 * 1024)) + ' MB.';
        let re = null;
        try { re = new RegExp(typeof L.codigo === 'string' ? L.codigo : '^[A-Za-z0-9][A-Za-z0-9._-]{2,39}$'); } catch (e) { re = null; }
        const codigo = String(f.codigo === null || f.codigo === undefined ? '' : f.codigo).trim();
        if (!re || !re.test(codigo)) errores.codigo = 'El código debe tener de 3 a 40 letras, números, punto o guion.';
        const titulo = String(f.titulo === null || f.titulo === undefined ? '' : f.titulo).trim();
        if (!titulo) errores.titulo = 'Falta el título.';
        else if (largoEnCaracteres(titulo) > 200) errores.titulo = 'El título supera los 200 caracteres.';
        const version = String(f.version === null || f.version === undefined ? '' : f.version).trim();
        if (largoEnCaracteres(version) > 40) errores.version = 'La versión supera los 40 caracteres.';
        const nMotivo = largoEnCaracteres(String(f.motivo === null || f.motivo === undefined ? '' : f.motivo).trim());
        if (nMotivo < motivoMin || nMotivo > motivoMax) errores.motivo = 'El motivo tiene que tener entre ' + motivoMin + ' y ' + motivoMax + ' caracteres.';
        if (f.autorizo !== true) errores.autorizo = 'Marcá la autorización de uso para continuar.';
        return { ok: Object.keys(errores).length === 0, errores: errores };
    }

    /** Cuerpo exacto de POST /lector/documentos (8 claves). */
    function cuerpoAlta(v, conversion) {
        return {
            codigo: String(v.codigo).trim(),
            titulo: String(v.titulo).trim(),
            version: String(v.version === null || v.version === undefined ? '' : v.version).trim(),
            nombre_archivo: String(conversion.nombre || (v.archivo && v.archivo.name) || ''),
            paginas: conversion.numPaginas,
            tamano_bytes: conversion.tamano,
            huella_archivo: conversion.huella,
            autorizo: true
        };
    }

    /** Cuerpo de POST /ficha que suma el documento a «Documentos del cliente». Devuelve null si el código ya está en la lista. */
    function cuerpoAltaFicha(respFicha, doc, motivo) {
        const ficha = (respFicha && respFicha.ficha) || {};
        const lista = ficha.listas && Array.isArray(ficha.listas.documentos_cliente) ? ficha.listas.documentos_cliente : [];
        const clave = claveDeCodigo(doc.codigo);
        const filas = [];
        for (let i = 0; i < lista.length; i++) {
            const fila = lista[i] || {};
            const datos = fila.datos && typeof fila.datos === 'object' ? fila.datos : {};
            if (claveDeCodigo(datos.codigo) === clave) return null;
            filas.push({ id: fila.id, datos: Object.assign({}, datos) });
        }
        filas.push({ id: null, datos: { codigo: doc.codigo, titulo: doc.titulo, version: doc.version || '' } });
        return { base_rev: respFicha.rev, motivo: String(motivo).trim(), cambios: { listas: { documentos_cliente: filas } } };
    }

    /** Cuerpo de POST /lector/documentos/<id>/reducir. */
    function cuerpoReduccion(conversion) {
        return { paginas: conversion.paginas, marcadores: conversion.marcadores };
    }

    /** elegidas: Set de ids. Cuenta todo lo elegido (las que siempre van, incluidas). */
    function estadoSeleccion(secciones, elegidas, tope) {
        let n = 0, caracteres = 0;
        const lista = Array.isArray(secciones) ? secciones : [];
        for (let i = 0; i < lista.length; i++) {
            if (elegidas.has(lista[i].id)) { n++; caracteres += lista[i].caracteres; }
        }
        return { n: n, total: lista.length, caracteres: caracteres, excede: caracteres > tope };
    }

    /** false si sumar la sección pasa el tope. Una sección ya elegida se puede mantener siempre. */
    function puedeSumar(seccion, secciones, elegidas, tope) {
        if (elegidas.has(seccion.id)) return true;
        let actual = 0;
        for (let i = 0; i < secciones.length; i++) if (elegidas.has(secciones[i].id)) actual += secciones[i].caracteres;
        return actual + seccion.caracteres <= tope;
    }

    function formatoMiles(n) {
        const s = String(Math.round(Number(n) || 0));
        let salida = '';
        for (let i = 0; i < s.length; i++) {
            if (i > 0 && (s.length - i) % 3 === 0) salida += '.';
            salida += s.charAt(i);
        }
        return salida;
    }

    function rangoPaginas(desde, hasta) {
        return desde === hasta ? 'p. ' + desde : 'p. ' + desde + '-' + hasta;
    }

    function huellaCorta(h) {
        return typeof h === 'string' && h.length > 6 ? h.slice(0, 4) + '…' + h.slice(-2) : (typeof h === 'string' ? h : '');
    }

    function etiquetaApartado(clave) {
        const m = { que_hace: 'qué hace', como: 'cómo', donde: 'dónde', quien: 'quién', conexiones: 'con qué se conecta', pruebas: 'cómo se prueba',
            version: 'versión', ia: 'inteligencia artificial', gestion: 'auditoría, firma, respaldo y soporte' };
        return Object.prototype.hasOwnProperty.call(m, clave) ? m[clave] : '';
    }

    function textoMotivo(motivo) {
        const m = { sin_palabras: 'sin palabras de la ficha', indice_o_legal: 'índice o legal', casi_vacia: 'casi vacía', tope: 'tope de tamaño' };
        return Object.prototype.hasOwnProperty.call(m, motivo) ? m[motivo] : '';
    }

    /** «motivo: sin palabras de la ficha 3 · índice o legal 2» (los motivos con 0 no se nombran). */
    function resumenDeMotivos(descartadas) {
        const d = descartadas || {};
        const orden = ['sin_palabras', 'indice_o_legal', 'casi_vacia', 'tope'];
        const m = { sin_palabras: 'sin palabras de la ficha', indice_o_legal: 'índice o legal', casi_vacia: 'casi vacía', tope: 'tope de tamaño' };
        const partes = [];
        for (let i = 0; i < orden.length; i++) if (typeof d[orden[i]] === 'number' && d[orden[i]] > 0) partes.push(m[orden[i]] + ' ' + d[orden[i]]);
        return partes.length ? 'motivo: ' + partes.join(' · ') : '';
    }

    /** «Páginas sin texto: 3, 7.» (hasta 20 números; el resto se cuenta). */
    function listaDePaginasSinTexto(paginas) {
        if (!Array.isArray(paginas) || paginas.length === 0) return '';
        const mostradas = paginas.slice(0, 20).join(', ');
        const resto = paginas.length - 20;
        return 'Páginas sin texto: ' + mostradas + (resto > 0 ? ' y ' + resto + ' más.' : '.');
    }

    /** Texto para quien usa la pantalla según lo que contestó el servidor (null = sin respuesta o sesión vencida). */
    function mensajeLector(status, data) {
        if (status === null || status === undefined) return 'No hay conexión con el servidor o venció la sesión.';
        const texto = data && typeof data.error === 'string' && data.error ? data.error : null;
        if (status === 400 || status === 404 || status === 409 || status === 413 || status === 422) return texto || 'No se pudo completar. Revisá los datos y probá de nuevo.';
        if (status === 403) return 'No tenés permiso para hacer esto en este proyecto.';
        if (status === 429) return texto || 'Hay demasiados pedidos seguidos. Esperá un momento y probá de nuevo.';
        return 'Error interno.';
    }

    /** Quita el punto final de un mensaje para poder encadenarlo dentro de otra frase. */
    function sinPuntoFinal(texto) {
        return String(texto).replace(/[.\s]+$/, '');
    }

    function cabeceraDocumento(doc) {
        const d = doc || {};
        const v = d.version ? ' ' + (/^v/i.test(String(d.version)) ? '' : 'v') + d.version : '';
        const n = d.paginas === 1 ? '1 página' : d.paginas + ' páginas';
        return d.codigo + v + ' · ' + n + ' · huella ' + huellaCorta(d.huella_archivo);
    }

    /** «cargado por <nombre para mostrar> el dd/mm/aaaa hh:mm» (el nombre sale de `autores`; si falta, el usuario). */
    function textoCarga(doc, autores) {
        const d = doc || {};
        const quien = (autores && typeof autores === 'object' && autores[d.autorizado_por]) || d.autorizado_por || '';
        const cuando = fechaCorta(d.autorizado_en);
        return 'cargado por ' + quien + (cuando ? ' el ' + cuando : '');
    }

    /** Segundos desde 1970 -> «dd/mm/aaaa hh:mm» en hora local. */
    function fechaCorta(segundos) {
        if (typeof segundos !== 'number' || !(segundos > 0)) return '';
        const f = new Date(segundos * 1000);
        const dos = function (n) { return (n < 10 ? '0' : '') + n; };
        return dos(f.getDate()) + '/' + dos(f.getMonth() + 1) + '/' + f.getFullYear() + ' ' + dos(f.getHours()) + ':' + dos(f.getMinutes());
    }

    // ── Diálogo ───────────────────────────────────────────────────────────

    const TOPE_CUERPO_BYTES = 4 * 1024 * 1024;     // mismo tope que el servidor para el texto del manual
    const TOPE_REDUCCION_MS = 120000;
    const MSG_REDUCCION_VENCIDA = 'La reducción tardó más de lo esperado. Volvé a elegir el archivo y probá de nuevo.';
    const AVISO_AUDITORIA_PENDIENTE = 'El cambio quedó guardado. El registro de auditoría se completará más tarde.';   // mismo texto que la ficha
    const MSG_CUERPO_GRANDE = 'El texto del manual es demasiado grande para procesarlo (más de 4 MB). Probá con un manual más corto.';
    const SELECTOR_FOCO = 'button:not([disabled]), input:not([disabled]), textarea:not([disabled]), summary, [tabindex="0"]';

    let S = null;    // estado del diálogo abierto (null = cerrado); todo en memoria

    function el(tag, className, text) {
        const n = document.createElement(tag);
        if (className) n.className = className;
        if (text !== undefined) n.textContent = text;
        return n;
    }

    function boton(texto, clase, accion) {
        const b = el('button', 'lm-btn ' + clase, texto);
        b.type = 'button';
        b.addEventListener('click', accion);
        return b;
    }

    function almacen() { return window.VS && window.VS.Storage; }

    function notificar(texto, tipo) {
        if (typeof window.showNotification === 'function') window.showNotification(texto, tipo, 6000);
    }

    function mostrar(nodos) {
        if (!S) return;
        if (S.notaAuditoria) nodos = [nodoAviso(S.notaAuditoria)].concat(nodos);
        S.cuerpo.replaceChildren.apply(S.cuerpo, nodos);
    }

    /** Avisa al panel de Agentes (encabezado de Reedi) que cambiaron los manuales; sin lista, el panel la vuelve a pedir. */
    function avisarManuales(pid, documentos) {
        try { window.dispatchEvent(new CustomEvent('vs:lector-manuales', { detail: { projectId: pid, documentos: Array.isArray(documentos) ? documentos : null } })); } catch (e) { /* sin aviso */ }
    }

    function nodoAviso(texto) {
        const p = el('p', 'lm-aviso', texto);
        p.setAttribute('role', 'alert');
        return p;
    }

    function cerrar() {
        if (!S) return;
        const s = S;
        S = null;
        document.removeEventListener('keydown', s.teclas, true);
        if (s.velo.parentNode) s.velo.parentNode.removeChild(s.velo);
        let destino = s.opener && s.opener.isConnected ? s.opener : null;
        if (!destino) destino = document.querySelector('.ap-btn-lector');
        if (destino && typeof destino.focus === 'function') destino.focus();
    }

    function alTeclear(ev) {
        if (!S) return;
        if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); cerrar(); return; }
        if (ev.key !== 'Tab') return;
        const lista = Array.prototype.slice.call(S.dialogo.querySelectorAll(SELECTOR_FOCO));
        if (!lista.length) { ev.preventDefault(); S.dialogo.focus(); return; }
        const primero = lista[0], ultimo = lista[lista.length - 1];
        if (!S.dialogo.contains(document.activeElement)) { ev.preventDefault(); primero.focus(); }
        else if (ev.shiftKey && (document.activeElement === primero || document.activeElement === S.dialogo)) { ev.preventDefault(); ultimo.focus(); }
        else if (!ev.shiftKey && document.activeElement === ultimo) { ev.preventDefault(); primero.focus(); }
    }

    function abrir(projectId) {
        if (S) { S.dialogo.focus(); return; }
        if (!projectId) { notificar('Elegí un proyecto', 'warning'); return; }
        const velo = el('div', 'lm-velo');
        const dialogo = el('div', 'lm-dialogo');
        dialogo.setAttribute('role', 'dialog');
        dialogo.setAttribute('aria-modal', 'true');
        dialogo.setAttribute('aria-labelledby', 'lmTitulo');
        dialogo.tabIndex = -1;
        const cab = el('div', 'lm-cabecera');
        const titulo = el('h2', 'lm-titulo', 'Manuales del proveedor');
        titulo.id = 'lmTitulo';
        cab.appendChild(titulo);
        cab.appendChild(boton('Cerrar', 'lm-btn-secundario lm-cerrar', cerrar));
        const cuerpo = el('div', 'lm-cuerpo');
        dialogo.appendChild(cab);
        dialogo.appendChild(cuerpo);
        velo.appendChild(dialogo);
        S = { pid: projectId, velo: velo, dialogo: dialogo, cuerpo: cuerpo, opener: document.activeElement, teclas: alTeclear,
            datos: null, ocupado: false, notaAuditoria: null, form: { archivo: null, codigo: '', titulo: '', version: '', motivo: '', autorizo: false }, red: null };
        document.addEventListener('keydown', S.teclas, true);
        document.body.appendChild(velo);
        dialogo.focus();
        irALista(null);
    }

    // ── Llamadas al servidor ──────────────────────────────────────────────

    async function pedir(pid, metodo, subruta, cuerpo, topeMs) {
        const st = almacen();
        if (!st || typeof st.agentes !== 'function') return null;
        try { return await st.agentes(pid, metodo, subruta, cuerpo, topeMs); } catch (e) { return null; }
    }

    async function pedirFicha(pid, metodo, cuerpo) {
        const st = almacen();
        if (!st || typeof st.ficha !== 'function') return null;
        try { return await st.ficha(pid, metodo, '', cuerpo); } catch (e) { return null; }
    }

    const esOk = function (r) { return !!(r && r.status === 200 && r.data && r.data.ok); };
    const estadoDe = function (r) { return r ? r.status : null; };
    const datosDe = function (r) { return r ? r.data : null; };

    /** Avisa a la ventana de arriba (el marco nuevo) que la ficha del proyecto cambió. Solo lleva el id del proyecto, y solo al mismo origen. */
    function avisarFichaCambiada(pid) {
        try {
            if (window.parent && window.parent !== window) window.parent.postMessage({ sv: 'ficha-cambio', projectId: String(pid) }, location.origin);
        } catch (e) { /* sin marco que avisar: la ficha se relee al entrar a la sección */ }
    }

    /** GET /ficha, arma el cuerpo y POST /ficha. Con 409 revision_cambio se reintenta una sola vez con un GET nuevo. */
    async function altaEnFicha(pid, doc, motivo) {
        for (let intento = 0; intento < 2; intento++) {
            const g = await pedirFicha(pid, 'GET');
            if (!esOk(g)) return { ok: false, mensaje: mensajeLector(estadoDe(g), datosDe(g)) };
            const cuerpo = cuerpoAltaFicha(g.data, doc, motivo);
            if (cuerpo === null) return { ok: true };
            const p = await pedirFicha(pid, 'POST', cuerpo);
            if (esOk(p)) { avisarFichaCambiada(pid); return { ok: true, auditoria: p.data.auditoria_pendiente === true }; }
            if (p && p.status === 409 && p.data && p.data.reason === 'revision_cambio' && intento === 0) continue;
            return { ok: false, mensaje: mensajeLector(estadoDe(p), datosDe(p)) };
        }
        return { ok: false, mensaje: 'No se pudo completar. Probá de nuevo.' };
    }

    // ── Vistas ────────────────────────────────────────────────────────────

    async function irALista(aviso) {
        const mia = S;
        if (!mia) return;
        mostrar([el('p', 'lm-estado', 'Cargando los manuales…')]);
        const r = await pedir(mia.pid, 'GET', '/lector/documentos');
        if (S !== mia) return;
        if (!esOk(r)) {
            const nodos = [nodoAviso(mensajeLector(estadoDe(r), datosDe(r)))];
            nodos.push(boton('Reintentar', 'lm-btn-primario', function () { irALista(null); }));
            mostrar(nodos);
            return;
        }
        mia.datos = r.data;
        mia.ocupado = false;
        avisarManuales(mia.pid, r.data.documentos);
        vistaLista(aviso);
    }

    function limitesActuales() { return (S && S.datos && S.datos.limites) || {}; }

    function vistaLista(aviso) {
        const d = S.datos, nodos = [];
        if (aviso) nodos.push(nodoAviso(aviso));
        nodos.push(el('p', 'lm-nota', 'Datos y huella recibidos del navegador; el servidor no vio el PDF.'));
        const docs = Array.isArray(d.documentos) ? d.documentos : [];
        if (!docs.length) nodos.push(el('p', 'lm-vacio', 'Todavía no se cargó ningún manual en este proyecto.'));
        const ul = el('ul', 'lm-docs');
        docs.forEach(function (doc) {
            const li = el('li', 'lm-doc');
            li.appendChild(el('div', 'lm-doc-cab', cabeceraDocumento(doc)));
            if (doc.titulo) li.appendChild(el('div', 'lm-doc-titulo', doc.titulo));
            const quien = (d.autores && d.autores[doc.autorizado_por]) || doc.autorizado_por || '';
            const cuando = fechaCorta(doc.autorizado_en);
            li.appendChild(el('div', 'lm-doc-aut', 'Autorizado por ' + quien + (cuando ? ' el ' + cuando : '')));
            const fila = el('div', 'lm-fila');
            if (doc.retirado) {
                li.appendChild(el('p', 'lm-nota', 'Documento retirado.'));
            } else if (doc.en_ficha) {
                fila.appendChild(boton('Elegir secciones', 'lm-btn-secundario lm-elegir', function () { pedirArchivoYReducir(doc); }));
            } else {
                li.appendChild(el('p', 'lm-aviso-ficha', 'Falta el alta en «Documentos del cliente» de la ficha'));
                fila.appendChild(boton('Dar de alta en la ficha', 'lm-btn-secundario lm-alta-ficha', function () { vistaMotivo(doc); }));
            }
            li.appendChild(fila);
            ul.appendChild(li);
        });
        nodos.push(ul);
        const pie = el('div', 'lm-fila');
        pie.appendChild(boton('Cargar un manual nuevo', 'lm-btn-primario lm-nuevo', function () { vistaCarga(null); }));
        nodos.push(pie);
        mostrar(nodos);
    }

    function campo(rotulo, control, ayuda, nombre) {
        const c = el('div', 'lm-campo');
        const l = el('label', 'lm-rotulo', rotulo);
        if (control.id) l.setAttribute('for', control.id);
        c.appendChild(l);
        c.appendChild(control);
        if (ayuda) c.appendChild(el('div', 'lm-ayuda', ayuda));
        const e = el('div', 'lm-error');
        e.setAttribute('data-campo', nombre);
        c.appendChild(e);
        return c;
    }

    function entrada(id, valor, alCambiar, tipo) {
        const i = el('input', 'lm-input');
        i.type = tipo || 'text';
        i.id = id;
        i.value = valor;
        i.addEventListener('input', function () { alCambiar(i.value); });
        return i;
    }

    function vistaCarga(aviso) {
        const L = limitesActuales(), F = S.form, tocados = S.tocados || (S.tocados = {});
        const nodos = [];
        if (aviso) nodos.push(nodoAviso(aviso));
        nodos.push(el('p', 'lm-nota', 'El PDF se convierte en tu navegador y no sale de tu computadora: solo viaja el texto.'));
        const inArchivo = el('input', 'lm-input lm-archivo');
        inArchivo.type = 'file';
        inArchivo.id = 'lmArchivo';
        inArchivo.accept = 'application/pdf';
        inArchivo.addEventListener('change', function () {
            F.archivo = inArchivo.files && inArchivo.files[0] ? inArchivo.files[0] : null;
            F.autorizo = false;              // la autorizacion es por documento: otro archivo, otra casilla
            casilla.checked = false;
            tocados.archivo = true;
            refrescar();
        });
        const cArchivo = campo('Archivo PDF', inArchivo, F.archivo ? 'Elegido: ' + F.archivo.name : null, 'archivo');
        const inCodigo = entrada('lmCodigo', F.codigo, function (v) { F.codigo = v; tocados.codigo = true; refrescar(); });
        const inTitulo = entrada('lmTitulo2', F.titulo, function (v) { F.titulo = v; tocados.titulo = true; refrescar(); });
        const inVersion = entrada('lmVersion', F.version, function (v) { F.version = v; tocados.version = true; refrescar(); });
        const inMotivo = el('textarea', 'lm-input lm-motivo');
        inMotivo.id = 'lmMotivo';
        inMotivo.rows = 3;
        inMotivo.value = F.motivo;
        inMotivo.addEventListener('input', function () { F.motivo = inMotivo.value; tocados.motivo = true; refrescar(); });
        const casilla = el('input', 'lm-casilla');
        casilla.type = 'checkbox';
        casilla.id = 'lmAutorizo';
        casilla.checked = F.autorizo === true;
        casilla.addEventListener('change', function () { F.autorizo = casilla.checked; tocados.autorizo = true; refrescar(); });
        const textoAut = S.datos && S.datos.autorizacion && S.datos.autorizacion.texto ? S.datos.autorizacion.texto : 'Declaro que tengo autorización para usar este documento.';
        const filaAut = el('div', 'lm-campo lm-autorizacion');
        const lAut = el('label', 'lm-rotulo-casilla');
        lAut.setAttribute('for', 'lmAutorizo');
        lAut.appendChild(casilla);
        lAut.appendChild(el('span', 'lm-texto-casilla', textoAut));
        filaAut.appendChild(lAut);
        const eAut = el('div', 'lm-error');
        eAut.setAttribute('data-campo', 'autorizo');
        filaAut.appendChild(eAut);
        nodos.push(cArchivo,
            campo('Código', inCodigo, 'mínimo 3 caracteres: letras, números, punto o guion', 'codigo'),
            campo('Título', inTitulo, null, 'titulo'),
            campo('Versión', inVersion, 'opcional', 'version'),
            campo('Motivo del alta en la ficha', inMotivo, 'Entre ' + (L.motivo_min || 10) + ' y ' + (L.motivo_max || 500) + ' caracteres; queda en el historial de la ficha.', 'motivo'),
            filaAut);
        const fila = el('div', 'lm-fila');
        const enviar = boton('Convertir y dar de alta', 'lm-btn-primario lm-enviar', function () { enviarCarga(); });
        fila.appendChild(enviar);
        fila.appendChild(boton('Volver a la lista', 'lm-btn-secundario', function () { irALista(null); }));
        nodos.push(fila);
        mostrar(nodos);

        function refrescar() {
            if (!S || S.cuerpo.querySelector('.lm-enviar') !== enviar) return;
            const r = validarFormulario(F, L);
            const resto = Object.keys(r.errores).filter(function (k) { return k !== 'autorizo'; });
            S.cuerpo.querySelectorAll('.lm-error').forEach(function (e) {
                const k = e.getAttribute('data-campo');
                const visible = r.errores[k] && (tocados[k] || (k === 'autorizo' && resto.length === 0));
                e.textContent = visible ? r.errores[k] : '';
            });
            const ayudaArchivo = cArchivo.querySelector('.lm-ayuda');
            if (ayudaArchivo) ayudaArchivo.textContent = F.archivo ? 'Elegido: ' + F.archivo.name : '';
            enviar.disabled = !r.ok || S.ocupado;
        }
        refrescar();
    }

    function vistaMotivo(doc) {
        const L = limitesActuales(), nodos = [];
        nodos.push(el('p', 'lm-nota', 'Se va a sumar «' + doc.codigo + '» a «Documentos del cliente» de la ficha. Escribí el motivo: queda en el historial de la ficha.'));
        const area = el('textarea', 'lm-input lm-motivo');
        area.id = 'lmMotivoFicha';
        area.rows = 3;
        const err = el('div', 'lm-error');
        const enviar = boton('Dar de alta en la ficha', 'lm-btn-primario lm-enviar-ficha', function () { altaDesdeLista(doc, area.value); });
        const refrescar = function () {
            const r = validarFormulario({ archivo: { name: 'x.pdf', size: 1 }, codigo: 'XXX', titulo: 'x', version: '', motivo: area.value, autorizo: true }, L);
            err.textContent = r.errores.motivo && area.value ? r.errores.motivo : '';
            enviar.disabled = !!r.errores.motivo || S.ocupado;
        };
        area.addEventListener('input', refrescar);
        nodos.push(campo('Motivo del alta en la ficha', area, 'Entre ' + (L.motivo_min || 10) + ' y ' + (L.motivo_max || 500) + ' caracteres.', 'motivo'));
        nodos[nodos.length - 1].querySelector('.lm-error').replaceWith(err);
        const fila = el('div', 'lm-fila');
        fila.appendChild(enviar);
        fila.appendChild(boton('Volver a la lista', 'lm-btn-secundario', function () { irALista(null); }));
        nodos.push(fila);
        mostrar(nodos);
        refrescar();
        area.focus();
    }

    function vistaProgreso(texto) {
        const barra = el('progress', 'lm-progreso');
        barra.max = 100;
        barra.value = 0;
        const p = el('p', 'lm-estado', texto);
        p.setAttribute('role', 'status');
        mostrar([p, barra]);
        return {
            avance: function (n, total) {
                if (!S || !barra.isConnected) return;
                barra.max = total;
                barra.value = n;
                p.textContent = 'Convirtiendo en tu navegador: página ' + n + ' de ' + total + '. El archivo no sale de tu computadora.';
            },
            estado: function (t) { if (S && p.isConnected) { p.textContent = t; barra.removeAttribute('value'); } }
        };
    }

    function opcionesDeConversion(prog) {
        const L = limitesActuales(), limites = {};
        ['max_paginas', 'max_car_pagina', 'max_car_total'].forEach(function (k) { if (typeof L[k] === 'number') limites[k] = L[k]; });
        const o = { alAvance: prog.avance, limites: limites };
        if (typeof L.pdf_max_bytes === 'number') o.maxBytes = L.pdf_max_bytes;
        return o;
    }

    function cuerpoDemasiadoGrande(conv) {
        return new TextEncoder().encode(JSON.stringify(cuerpoReduccion(conv))).length > TOPE_CUERPO_BYTES;
    }

    async function convertirArchivo(archivo, prog) {
        const lib = window.LectorPdf;
        if (!lib || typeof lib.convertir !== 'function') return { error: 'No se pudo cargar el lector de PDF. Recargá la página.' };
        try {
            return { conv: await lib.convertir(archivo, opcionesDeConversion(prog)) };
        } catch (e) {
            return { error: lib.mensajeDeConversion(e && e.codigo) };
        }
    }

    // Alta nueva: convertir, registrar, dar de alta en la ficha, reducir.
    async function enviarCarga() {
        const mia = S;
        if (!mia || mia.ocupado) return;
        const v = Object.assign({}, mia.form);
        if (!validarFormulario(v, limitesActuales()).ok) return;
        mia.ocupado = true;                         // antes de cualquier espera: un segundo clic no hace nada
        mia.notaAuditoria = null;                   // el aviso de una acción anterior no se arrastra a esta
        const b = mia.cuerpo.querySelector('.lm-enviar');
        if (b) b.disabled = true;
        const prog = vistaProgreso('Convirtiendo en tu navegador… El archivo no sale de tu computadora.');
        const c = await convertirArchivo(v.archivo, prog);
        if (S !== mia) return;
        if (c.error || cuerpoDemasiadoGrande(c.conv)) {
            mia.ocupado = false;
            mia.form.autorizo = false;
            vistaCarga(c.error || MSG_CUERPO_GRANDE);
            return;
        }
        prog.estado('Registrando el manual…');
        const alta = await pedir(mia.pid, 'POST', '/lector/documentos', cuerpoAlta(v, c.conv));
        if (S !== mia) return;
        if (!esOk(alta) || !alta.data.documento) {
            mia.ocupado = false;
            mia.form.autorizo = false;
            vistaCarga(mensajeLector(estadoDe(alta), datosDe(alta)));
            return;
        }
        const doc = alta.data.documento;
        avisarManuales(mia.pid, null);
        if (alta.data.auditoria_pendiente === true) mia.notaAuditoria = AVISO_AUDITORIA_PENDIENTE;
        prog.estado('Dando de alta el manual en la ficha…');
        const enFicha = await altaEnFicha(mia.pid, doc, v.motivo);
        if (S !== mia) return;
        if (enFicha.auditoria) mia.notaAuditoria = AVISO_AUDITORIA_PENDIENTE;
        mia.form = { archivo: null, codigo: '', titulo: '', version: '', motivo: '', autorizo: false };
        mia.tocados = {};
        if (!enFicha.ok) {
            irALista('El documento quedó registrado, pero no se pudo dar de alta en la ficha: ' + sinPuntoFinal(enFicha.mensaje) + '. Reintentalo desde la lista.');
            return;
        }
        notificar('«' + doc.codigo + '» quedó en «Documentos del cliente» de la ficha.', 'success');
        await reducirYMostrar(mia, doc, c.conv, prog);
    }

    async function reducirYMostrar(mia, doc, conv, prog) {
        prog.estado('Reduciendo el texto del manual…');
        const r = await pedir(mia.pid, 'POST', '/lector/documentos/' + encodeURIComponent(doc.id) + '/reducir', cuerpoReduccion(conv), TOPE_REDUCCION_MS);
        if (S !== mia) return;
        if (!esOk(r)) {
            irALista(r === null ? MSG_REDUCCION_VENCIDA : mensajeLector(estadoDe(r), datosDe(r)));
            return;
        }
        const autores = (mia.datos && mia.datos.autores) || {};
        if (!autores[doc.autorizado_por]) {          // alta recien hecha: el nombre para mostrar todavia no esta en la lista cargada
            const lista = await pedir(mia.pid, 'GET', '/lector/documentos');
            if (S !== mia) return;
            if (esOk(lista)) mia.datos = lista.data;
        }
        mia.ocupado = false;
        mia.red = { doc: doc, data: r.data, elegidas: new Set(r.data.secciones.filter(function (s) { return s.elegida || s.siempre; }).map(function (s) { return s.id; })) };
        vistaSecciones();
    }

    // Documento ya registrado: se pide el mismo PDF, se compara y se reduce.
    function pedirArchivoYReducir(doc) {
        const mia = S;
        if (!mia || mia.ocupado) return;
        const entradaArchivo = document.createElement('input');
        entradaArchivo.type = 'file';
        entradaArchivo.accept = 'application/pdf';
        entradaArchivo.addEventListener('change', function () {
            const archivo = entradaArchivo.files && entradaArchivo.files[0];
            if (archivo) reducirExistente(mia, doc, archivo);
        });
        entradaArchivo.click();
    }

    async function reducirExistente(mia, doc, archivo) {
        if (S !== mia || mia.ocupado) return;
        mia.ocupado = true;
        mia.notaAuditoria = null;
        const prog = vistaProgreso('Convirtiendo en tu navegador… El archivo no sale de tu computadora.');
        const c = await convertirArchivo(archivo, prog);
        if (S !== mia) return;
        if (c.error || cuerpoDemasiadoGrande(c.conv)) { mia.ocupado = false; irALista(c.error || MSG_CUERPO_GRANDE); return; }
        if (c.conv.huella !== doc.huella_archivo || c.conv.numPaginas !== doc.paginas) {
            mia.ocupado = false;
            irALista('Este archivo no es el que se registró con el código ' + doc.codigo + ' (la huella no coincide). Elegí el mismo PDF o cargalo como documento nuevo.');
            return;
        }
        await reducirYMostrar(mia, doc, c.conv, prog);
    }

    async function altaDesdeLista(doc, motivo) {
        const mia = S;
        if (!mia || mia.ocupado) return;
        mia.ocupado = true;
        mia.notaAuditoria = null;
        const b = mia.cuerpo.querySelector('.lm-enviar-ficha');
        if (b) b.disabled = true;
        const prog = vistaProgreso('Dando de alta el manual en la ficha…');
        prog.estado('Dando de alta el manual en la ficha…');
        const r = await altaEnFicha(mia.pid, doc, motivo);
        if (S !== mia) return;
        mia.ocupado = false;
        if (r.auditoria) mia.notaAuditoria = AVISO_AUDITORIA_PENDIENTE;
        if (!r.ok) { irALista('No se pudo dar de alta en la ficha: ' + sinPuntoFinal(r.mensaje) + '. Reintentalo desde la lista.'); return; }
        notificar('«' + doc.codigo + '» quedó en «Documentos del cliente» de la ficha.', 'success');
        irALista(null);
    }

    // ── Pantalla A: selección de secciones ────────────────────────────────

    function filaSeccion(s, estado) {
        const li = el('li', 'lm-seccion');
        const l = el('label', 'lm-sec-etiqueta');
        const c = el('input', 'lm-sec-casilla');
        c.type = 'checkbox';
        c.checked = estado.elegidas.has(s.id);
        c.setAttribute('data-id', s.id);
        if (s.siempre) c.disabled = true;
        l.appendChild(c);
        const titulo = [s.numero, s.titulo].filter(function (x) { return x; }).join(' ');
        l.appendChild(el('span', 'lm-sec-titulo', titulo));
        li.appendChild(l);
        li.appendChild(el('span', 'lm-sec-paginas', rangoPaginas(s.pagina_desde, s.pagina_hasta)));
        li.appendChild(el('span', 'lm-sec-car', formatoMiles(s.caracteres) + ' car.'));
        const ap = etiquetaApartado(s.apartado_principal);
        if (ap) li.appendChild(el('span', 'lm-sec-apartado', '← ' + ap));
        if (s.siempre) li.appendChild(el('span', 'lm-sec-nota', 'siempre se incluye (carátula e historial)'));
        else if (s.motivo && textoMotivo(s.motivo)) li.appendChild(el('span', 'lm-sec-motivo', textoMotivo(s.motivo)));
        if (!s.siempre) {
            c.addEventListener('change', function () { estado.alCambiar(s, c); });
        }
        return li;
    }

    function vistaSecciones() {
        const R = S.red, d = R.data, doc = R.doc, secs = d.secciones, tope = d.tope_caracteres;
        const nodos = [];
        nodos.push(el('p', 'lm-cab-doc', cabeceraDocumento(doc) + ' · ' + textoCarga(doc, S.datos && S.datos.autores) + ' — huella calculada en tu navegador; texto recibido del navegador, el servidor no vio el PDF'));
        const contador = el('p', 'lm-contador');
        contador.setAttribute('role', 'status');
        nodos.push(contador);
        nodos.push(el('p', 'lm-nota', 'La lectura con el agente se habilita en la próxima etapa.'));
        const aTope = el('p', 'lm-aviso lm-aviso-tope');
        aTope.setAttribute('role', 'alert');
        aTope.hidden = true;
        nodos.push(aTope);
        const avisos = Array.isArray(d.avisos) ? d.avisos : [];
        avisos.forEach(function (a) { if (a && typeof a.mensaje === 'string') nodos.push(el('p', 'lm-aviso-lectura', a.mensaje)); });
        const sinTexto = listaDePaginasSinTexto(d.paginas_sin_texto);
        if (sinTexto) nodos.push(el('p', 'lm-aviso-lectura lm-sin-texto', sinTexto));

        const actualizar = function () {
            const e = estadoSeleccion(secs, R.elegidas, tope);
            contador.textContent = 'Se leerían ' + e.n + ' de ' + e.total + ' secciones · ' + formatoMiles(e.caracteres) + ' de ' + formatoMiles(tope) + ' caracteres';
        };
        const estado = {
            elegidas: R.elegidas,
            alCambiar: function (s, casilla) {
                if (casilla.checked) {
                    if (!puedeSumar(s, secs, R.elegidas, tope)) {
                        casilla.checked = false;
                        aTope.textContent = 'Superás el tope de ' + formatoMiles(tope) + ' caracteres. Quitá otra sección antes de sumar esta.';
                        aTope.hidden = false;
                        return;
                    }
                    R.elegidas.add(s.id);
                } else {
                    R.elegidas.delete(s.id);
                }
                aTope.hidden = true;
                aTope.textContent = '';
                actualizar();
            }
        };
        const van = secs.filter(function (s) { return s.elegida || s.siempre; });
        const noVan = secs.filter(function (s) { return !(s.elegida || s.siempre); });
        const ulVan = el('ul', 'lm-secciones lm-secciones-van');
        van.forEach(function (s) { ulVan.appendChild(filaSeccion(s, estado)); });
        nodos.push(ulVan);
        if (noVan.length) {
            const det = el('details', 'lm-descartadas');
            const resumen = resumenDeMotivos(d.resumen && d.resumen.descartadas);
            det.appendChild(el('summary', 'lm-descartadas-titulo', 'Secciones que NO van (' + noVan.length + ')' + (resumen ? ' · ' + resumen : '')));
            const ulNo = el('ul', 'lm-secciones lm-secciones-no');
            noVan.forEach(function (s) { ulNo.appendChild(filaSeccion(s, estado)); });
            det.appendChild(ulNo);
            nodos.push(det);
        }
        const fila = el('div', 'lm-fila');
        fila.appendChild(boton('Volver a la lista', 'lm-btn-secundario lm-volver', function () { S.red = null; irALista(null); }));
        nodos.push(fila);
        mostrar(nodos);
        actualizar();
    }

    window.LectorManual = { abrir: abrir };
})();
