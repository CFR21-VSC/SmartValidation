/* Reedi, «Levantar el manual»: diálogo del panel de Agentes.
   Elegir un manual ya cargado, ver el costo estimado y el máximo, confirmar, seguir el avance por bloques, ver el resultado EN ORDEN
   DE PÁGINA y decidir ítem por ítem qué se usa en el proceso. El resultado y las decisiones viven en el servidor; acá solo se muestran.

   Privacidad: el PDF nunca sale del navegador; al empezar solo viaja el texto ya convertido (el servidor lo guarda mientras el
   levantamiento se pueda continuar y lo borra al terminar bien). Todo texto del manual o del servidor entra por nodos de texto, nunca
   como HTML. Nada del manual va a la consola, al almacenamiento del navegador ni a una dirección. Se reutilizan los estilos del
   diálogo del lector (css/tema/lector-manual.css) y se suman los de css/tema/lector-levantar.css. */
(function () {
    'use strict';

    // ── Funciones puras ───────────────────────────────────────────────────

    const TIPOS = [['requisitos_sistema', 'Requerimientos del sistema'], ['funciones', 'Funciones del sistema'],
        ['respaldo_restauracion', 'Respaldo y restauración'], ['accesos_roles', 'Sectores, permisos, roles y perfiles']];
    const DECISIONES = [['usa', 'Se usa en el proceso'], ['no_usa', 'No se usa'], ['incorrecto', 'Incorrecto'], ['sin_decidir', 'Sin decidir']];
    const ESTADOS_FINALES = ['listo', 'parcial', 'tope', 'error', 'cancelado'];
    const SONDEO_MS = 2000;
    const MOTIVO_MIN = 5;
    const MOTIVO_MAX = 200;
    const NOTA_MAX = 300;

    function formatoUsd(n, decimales) {
        const v = Number(n);
        if (!isFinite(v)) return '';
        const partes = Math.abs(v).toFixed(decimales).split('.');
        let miles = '';
        const e = partes[0];
        for (let i = 0; i < e.length; i++) {
            if (i > 0 && (e.length - i) % 3 === 0) miles += '.';
            miles += e.charAt(i);
        }
        return (v < 0 ? '-' : '') + miles + (partes.length > 1 ? ',' + partes[1] : '');
    }

    function rotuloTipo(tipo) {
        const t = TIPOS.filter(function (x) { return x[0] === tipo; })[0];
        return t ? t[1] : String(tipo);
    }

    function rotuloDecision(d) {
        const x = DECISIONES.filter(function (y) { return y[0] === d; })[0];
        return x ? x[1] : 'Sin decidir';
    }

    function fechaCorta(segundos) {
        const v = Number(segundos);
        if (!isFinite(v) || v <= 0) return '';
        const f = new Date(v * 1000);
        const dos = function (n) { return (n < 10 ? '0' : '') + n; };
        return dos(f.getDate()) + '/' + dos(f.getMonth() + 1) + '/' + f.getFullYear() + ' ' + dos(f.getHours()) + ':' + dos(f.getMinutes());
    }

    /** Las dos cifras que la persona confirma, y por qué son dos. */
    function textoEstimado(est) {
        let t = 'Costo estimado: USD ' + formatoUsd(est.estimado_usd, 2) + ' (incluye el orden final de lo levantado). ';
        t += 'Máximo posible: USD ' + formatoUsd(est.maximo_usd, 2) + '. ';
        t += 'El estimado es lo habitual; el máximo es el techo de seguridad. Reedi reserva el costo bloque por bloque y, si el tope del proyecto no alcanza, se detiene y queda lo ya levantado.';
        return t;
    }

    function textoSaldo(est) {
        if (typeof est.saldo_usd !== 'number' || typeof est.tope_usd !== 'number') return '';
        return 'Tope de gasto del proyecto: USD ' + formatoUsd(est.tope_usd, 2) + ' · le quedan USD ' + formatoUsd(est.saldo_usd, 2) + '.';
    }

    function textoPaginas(est) {
        const n = est.paginas;
        let t = 'El manual tiene ' + n + (n === 1 ? ' página' : ' páginas');
        if (est.paginas_sin_texto > 0) t += ' (' + est.paginas_sin_texto + ' sin texto)';
        return t + ' y Reedi lo lee en ' + est.bloques + (est.bloques === 1 ? ' bloque.' : ' bloques.');
    }

    function textoProgreso(lev) {
        const total = Math.max(lev.bloques_total || 0, lev.bloques_hechos || 0);
        let t = 'Bloque ' + Math.min((lev.bloques_hechos || 0) + (lev.estado === 'en_curso' ? 1 : 0), Math.max(total, 1)) + ' de ' + total + '.';
        const ultimo = (lev.progreso || []).filter(function (b) { return b.paginas; }).slice(-1)[0];
        if (ultimo) t += ' Última lectura: páginas ' + (ultimo.paginas[0] === ultimo.paginas[1] ? ultimo.paginas[0] : ultimo.paginas[0] + ' a ' + ultimo.paginas[1]) + '.';
        return t;
    }

    function textoCosto(lev) {
        return 'Gastado hasta ahora: USD ' + formatoUsd(lev.gastado_usd || 0, 3) + ' de un estimado de USD ' + formatoUsd(lev.estimado_usd || 0, 2) + '.';
    }

    /** Un levantamiento a medias cuyo texto ya no está guardado no se puede continuar (hay que volver a elegir el PDF). */
    function sinTexto(lev) { return lev && lev.puede && lev.puede.continuar === false && lev.con_texto === false; }

    /** Lo que falta leer para continuar, con su costo máximo (la persona lo confirma antes de seguir). */
    function textoReanudar(est) {
        const n = est && typeof est.bloques === 'number' ? est.bloques : 0;
        return 'Falta leer ' + n + (n === 1 ? ' bloque' : ' bloques') + ' y ordenar el resultado. Costo estimado de lo que falta: USD '
            + formatoUsd(est.estimado_usd, 3) + '. Máximo posible: USD ' + formatoUsd(est.maximo_usd, 2) + '.';
    }

    /** Lo que significa cada estado final, en palabras. */
    function textoEstadoFinal(lev) {
        const e = lev.error && lev.error.mensaje ? ' ' + lev.error.mensaje : '';
        switch (lev.estado) {
            case 'listo': return 'Reedi terminó de leer el manual.';
            case 'tope':
                if (sinTexto(lev)) return 'Reedi se detuvo.' + e;
                return lev.error && lev.error.mensaje ? 'Reedi se detuvo.' + e
                    : 'Reedi se detuvo porque el tope de gasto del proyecto no alcanzaba para el próximo bloque. Queda lo ya levantado; se puede continuar cuando haya saldo.';
            case 'parcial':
                if (sinTexto(lev)) return 'La lectura quedó a medias.' + e + ' Queda lo ya levantado.';
                return 'La lectura quedó a medias.' + e + ' Queda lo ya levantado; se puede continuar desde el primer bloque no leído sin volver a pagar lo leído.';
            case 'error': return 'La lectura no pudo empezar.' + e;
            case 'cancelado': return 'La lectura se canceló. Queda lo ya levantado.';
            case 'en_cola': return 'En espera: hay otra lectura en marcha.';
            case 'en_curso': return lev.cancelando ? 'Cancelando: termina el bloque que se está leyendo.' : 'Leyendo el manual…';
            default: return '';
        }
    }

    function textoDepuracion(dep) {
        if (!dep) return '';
        if (dep.resultado === 'depurado') return dep.agrupados ? dep.agrupados.antes + ' ítems levantados → ' + dep.agrupados.despues + ' después de agrupar los repetidos.' : '';
        const c = dep.error && dep.error.codigo;
        const causa = c === 'tope' ? 'no entraba en el tope de gasto del proyecto' : (c === 'lista_larga' ? 'la lista era demasiado larga' : 'falló la consulta');
        return 'No se pudo ordenar y agrupar lo levantado (' + causa + '): se muestra la lista tal como salió de la lectura.';
    }

    /** «Qué no encontró Reedi»: temas vacíos aparte de los que Reedi no contestó. */
    function resumenDeclaraciones(decl) {
        const vacios = [], mudos = [], con = [];
        Object.keys(decl || {}).forEach(function (t) {
            const d = decl[t];
            if (!d) return;
            if (d.estado === 'sin_respuesta') mudos.push(d.rotulo || t);
            else if (d.estado === 'vacio') vacios.push(d.rotulo || t);
            else if (Array.isArray(d.items) && d.items.length) con.push({ rotulo: d.rotulo || t, items: d.items, confirmar: d.confirmar === true });
        });
        return { vacios: vacios, mudos: mudos, con: con };
    }

    function cuerpoDecision(clave, decision, motivo, nota) {
        const c = { clave: clave, decision: decision };
        if (decision === 'no_usa') c.motivo = String(motivo || '').trim();
        const n = String(nota || '').trim();
        if (decision !== 'sin_decidir' && n) c.nota = n;
        return c;
    }

    /** Texto de error si la decisión no se puede guardar; null si está bien. */
    function errorDeDecision(decision, motivo, nota) {
        if (decision === 'no_usa') {
            const m = String(motivo || '').trim();
            if (m.length < MOTIVO_MIN) return 'Contá en pocas palabras por qué no se usa (al menos ' + MOTIVO_MIN + ' caracteres).';
            if (m.length > MOTIVO_MAX) return 'El motivo es demasiado largo (hasta ' + MOTIVO_MAX + ' caracteres).';
        }
        if (String(nota || '').trim().length > NOTA_MAX) return 'La nota es demasiado larga (hasta ' + NOTA_MAX + ' caracteres).';
        return null;
    }

    function consulta(filtros, desde, limite) {
        const p = [];
        if (filtros.tipo) p.push('tipo=' + encodeURIComponent(filtros.tipo));
        if (filtros.modulo) p.push('modulo=' + encodeURIComponent(filtros.modulo));
        if (filtros.decision) p.push('decision=' + encodeURIComponent(filtros.decision));
        if (desde) p.push('desde=' + desde);
        if (limite) p.push('limite=' + limite);
        return p.length ? '?' + p.join('&') : '';
    }

    function mensajeServidor(status, data) {
        if (status === null || status === undefined) return 'No hay conexión con el servidor o venció la sesión.';
        const texto = data && typeof data.error === 'string' && data.error ? data.error : null;
        if (status === 403 && data && data.reason === 'sin_consentimiento') return 'Falta el consentimiento de este proyecto para enviar datos al proveedor de IA. Pedile a quien administra el proyecto que lo dé.';
        if (status === 403) return 'No tenés permiso para hacer esto en este proyecto.';
        if (status === 408) return 'El pedido tardó demasiado en llegar. Probá de nuevo.';
        if (status === 429) return texto || 'Hay demasiados pedidos seguidos. Esperá un momento y probá de nuevo.';
        if (status === 503 && data && data.reason === 'lector_no_habilitado') return 'Esta función todavía no está habilitada en este servidor.';
        if ([400, 404, 409, 413, 422, 502, 503].indexOf(status) >= 0) return texto || 'No se pudo completar. Probá de nuevo.';
        return 'Error interno.';
    }

    // ── Estado y ayudas de pantalla ───────────────────────────────────────

    const SELECTOR_FOCO = 'button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), summary, a[href], [tabindex="0"]';
    let S = null;   // diálogo abierto (null = cerrado); todo en memoria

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
    function notificar(texto, tipo) { if (typeof window.showNotification === 'function') window.showNotification(texto, tipo, 6000); }

    async function pedir(metodo, subruta, cuerpo, topeMs) {
        const st = almacen();
        if (!S || !st || typeof st.agentes !== 'function') return null;
        try { return await st.agentes(S.pid, metodo, '/lector' + subruta, cuerpo, topeMs); } catch (e) { return null; }
    }

    const esOk = function (r) { return !!(r && (r.status === 200 || r.status === 202) && r.data && r.data.ok); };

    function mostrar(nodos) {
        if (!S) return;
        S.cuerpo.replaceChildren.apply(S.cuerpo, nodos);
    }

    function nodoAviso(texto) {
        const p = el('p', 'lm-aviso', texto);
        p.setAttribute('role', 'alert');
        return p;
    }

    function enfocar(nodo) {
        if (!nodo || !S || !nodo.isConnected) return;
        if (!/^(BUTTON|INPUT|TEXTAREA|SELECT|A)$/.test(nodo.tagName)) nodo.tabIndex = -1;
        nodo.focus();
    }

    /** Título de la vista: lleva el foco al cambiar de pantalla (lo anuncia el lector de pantalla). */
    function encabezado(texto) {
        const h = el('h3', 'lv-vista-titulo', texto);
        return h;
    }

    function detenerSondeo() {
        if (S && S.timer) { clearTimeout(S.timer); S.timer = null; }
    }

    function cerrar() {
        if (!S) return;
        const s = S;
        detenerSondeo();
        S = null;
        document.removeEventListener('keydown', s.teclas, true);
        if (s.velo.parentNode) s.velo.parentNode.removeChild(s.velo);
        const destino = s.opener && s.opener.isConnected ? s.opener : document.querySelector('.ap-btn-levantar');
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
        const dialogo = el('div', 'lm-dialogo lv-ancho');
        dialogo.setAttribute('role', 'dialog');
        dialogo.setAttribute('aria-modal', 'true');
        dialogo.setAttribute('aria-labelledby', 'lvTitulo');
        dialogo.tabIndex = -1;
        const cab = el('div', 'lm-cabecera');
        const titulo = el('h2', 'lm-titulo', 'Levantar el manual');
        titulo.id = 'lvTitulo';
        cab.appendChild(titulo);
        cab.appendChild(boton('Cerrar', 'lm-btn-secundario lv-cerrar', cerrar));
        const cuerpo = el('div', 'lm-cuerpo');
        dialogo.appendChild(cab);
        dialogo.appendChild(cuerpo);
        velo.appendChild(dialogo);
        S = { pid: projectId, velo: velo, dialogo: dialogo, cuerpo: cuerpo, opener: document.activeElement, teclas: alTeclear,
            timer: null, docs: null, datos: null, token: 0, ocupado: false };
        document.addEventListener('keydown', S.teclas, true);
        document.body.appendChild(velo);
        dialogo.focus();
        irALista(null);
    }

    // ── Lista de manuales ─────────────────────────────────────────────────

    function textoEstadoCorto(lev) {
        const e = { en_cola: 'en espera', en_curso: 'leyendo', listo: 'terminado', parcial: 'a medias', tope: 'detenido por el tope', error: 'con error', cancelado: 'cancelado' }[lev.estado] || lev.estado;
        return 'Último levantamiento: ' + e + (lev.bloques_total ? ' (' + lev.bloques_hechos + ' de ' + lev.bloques_total + ' bloques)' : '') + '.';
    }

    async function irALista(aviso) {
        const mia = S;
        if (!mia) return;
        detenerSondeo();
        mia.token++;
        mostrar([el('p', 'lm-estado', 'Cargando los manuales…')]);
        const rd = await pedir('GET', '/documentos');
        if (S !== mia) return;
        if (!esOk(rd)) { vistaError(mensajeServidor(rd && rd.status, rd && rd.data), function () { irALista(null); }); return; }
        mia.datos = rd.data;
        if (!(rd.data.lectura && rd.data.lectura.levantar_habilitado === true)) {
            mostrar([el('p', 'lm-nota', 'Esta función no está habilitada en este servidor.')]);
            return;
        }
        const rl = await pedir('GET', '/levantamientos');
        if (S !== mia) return;
        if (!esOk(rl)) { vistaError(mensajeServidor(rl && rl.status, rl && rl.data), function () { irALista(null); }); return; }
        mia.levs = rl.data.levantamientos || [];
        vistaLista(aviso);
    }

    function vistaError(texto, reintentar) {
        const nodos = [nodoAviso(texto)];
        if (reintentar) nodos.push(boton('Reintentar', 'lm-btn-primario lv-reintentar', reintentar));
        mostrar(nodos);
    }

    function vistaLista(aviso) {
        const nodos = [];
        if (aviso) nodos.push(nodoAviso(aviso));
        nodos.push(el('p', 'lm-nota lv-intro', 'Reedi lee el manual completo, página por página, y arma la lista de lo que el manual declara: requerimientos del sistema, funciones, respaldo y restauración, y sectores, permisos, roles y perfiles. Después marcás qué se usa en el proceso.'));
        nodos.push(el('p', 'lm-nota', 'Cuesta unos centavos de dólar por manual; antes de empezar ves el costo y confirmás. El PDF no sale de tu computadora: Reedi recibe solo el texto.'));
        nodos.push(el('p', 'lm-nota lv-conserva', 'El texto del manual queda guardado en el proyecto para que los redactores puedan citarlo. Se borra si cancelás la lectura, si reemplazás el documento o si se borra el proyecto.'));
        const docs = (S.datos.documentos || []).filter(function (d) { return !d.retirado && d.en_ficha; });
        const sinFicha = (S.datos.documentos || []).filter(function (d) { return !d.retirado && !d.en_ficha; });
        if (!docs.length) nodos.push(el('p', 'lm-vacio', 'No hay manuales listos para leer. Cargá uno desde «Leer un manual» y dalo de alta en la ficha.'));
        const ul = el('ul', 'lm-docs lv-docs');
        docs.forEach(function (doc) {
            const li = el('li', 'lm-doc');
            li.appendChild(el('div', 'lm-doc-cab', doc.codigo + ' · ' + doc.paginas + (doc.paginas === 1 ? ' página' : ' páginas')));
            if (doc.titulo) li.appendChild(el('div', 'lm-doc-titulo', doc.titulo));
            const propios = (S.levs || []).filter(function (l) { return l.documento_id === doc.id; });
            const activo = propios.filter(function (l) { return l.estado === 'en_cola' || l.estado === 'en_curso'; })[0];
            const ultimo = propios[0];
            if (ultimo) li.appendChild(el('p', 'lm-nota lv-estado-corto', textoEstadoCorto(ultimo)));
            const fila = el('div', 'lm-fila');
            if (activo) {
                fila.appendChild(boton('Ver el avance', 'lm-btn-primario lv-ver-avance', function () { vistaAvance(activo.id); }));
            } else {
                fila.appendChild(boton(ultimo ? 'Levantar de nuevo' : 'Levantar el manual', 'lm-btn-primario lv-levantar', function () { pedirPdf(doc); }));
                if (ultimo && ultimo.puede && ultimo.puede.continuar) fila.appendChild(boton('Continuar donde quedó', 'lm-btn-secundario lv-continuar', function () { reanudar(ultimo.id); }));
            }
            const conResultado = propios.filter(function (l) { return l.estado !== 'en_cola' && l.bloques_hechos > 0 || l.estado === 'listo'; })[0];
            if (conResultado && !activo) fila.appendChild(boton('Ver el resultado', 'lm-btn-secundario lv-ver-resultado', function () { vistaResultado(conResultado.id); }));
            li.appendChild(fila);
            ul.appendChild(li);
        });
        nodos.push(ul);
        if (sinFicha.length) nodos.push(el('p', 'lm-nota', 'Hay ' + sinFicha.length + (sinFicha.length === 1 ? ' manual' : ' manuales') + ' sin alta en «Documentos del cliente» de la ficha: se dan de alta desde «Leer un manual».'));
        mostrar(nodos);
    }

    // ── Elegir el PDF y estimar ───────────────────────────────────────────

    function pedirPdf(doc) {
        const mia = S;
        if (!mia || mia.ocupado) return;
        const entrada = document.createElement('input');
        entrada.type = 'file';
        entrada.accept = 'application/pdf';
        entrada.addEventListener('change', function () {
            const archivo = entrada.files && entrada.files[0];
            if (archivo) convertirYEstimar(mia, doc, archivo);
        });
        entrada.click();
    }

    function vistaConvirtiendo() {
        const barra = el('progress', 'lm-progreso');
        barra.max = 100;
        barra.value = 0;
        const p = el('p', 'lm-estado', 'Convirtiendo en tu navegador… El archivo no sale de tu computadora.');
        p.setAttribute('role', 'status');
        mostrar([p, barra]);
        return function (n, total) {
            if (!S || !barra.isConnected) return;
            barra.max = total;
            barra.value = n;
            p.textContent = 'Convirtiendo en tu navegador: página ' + n + ' de ' + total + '. El archivo no sale de tu computadora.';
        };
    }

    function opcionesDeConversion(avance) {
        const L = (S && S.datos && S.datos.limites) || {}, limites = {};
        ['max_paginas', 'max_car_pagina', 'max_car_total'].forEach(function (k) { if (typeof L[k] === 'number') limites[k] = L[k]; });
        const o = { alAvance: avance, limites: limites };
        if (typeof L.pdf_max_bytes === 'number') o.maxBytes = L.pdf_max_bytes;
        return o;
    }

    async function convertirYEstimar(mia, doc, archivo) {
        if (S !== mia || mia.ocupado) return;
        mia.ocupado = true;
        const avance = vistaConvirtiendo();
        const lib = window.LectorPdf;
        let conv;
        try {
            if (!lib || typeof lib.convertir !== 'function') throw { codigo: null };
            conv = await lib.convertir(archivo, opcionesDeConversion(avance));
        } catch (e) {
            mia.ocupado = false;
            if (S === mia) irALista(lib && typeof lib.mensajeDeConversion === 'function' ? lib.mensajeDeConversion(e && e.codigo) : 'No se pudo cargar el lector de PDF. Recargá la página.');
            return;
        }
        if (S !== mia) return;
        if (conv.huella !== doc.huella_archivo || conv.numPaginas !== doc.paginas) {
            mia.ocupado = false;
            irALista('Este archivo no es el que se registró con el código ' + doc.codigo + ' (la huella no coincide). Elegí el mismo PDF.');
            return;
        }
        const cuerpo = { paginas: conv.paginas, marcadores: conv.marcadores };
        mostrar([el('p', 'lm-estado', 'Calculando el costo…')]);
        const r = await pedir('POST', '/documentos/' + encodeURIComponent(doc.id) + '/levantar/estimar', cuerpo, 90000);
        mia.ocupado = false;
        if (S !== mia) return;
        if (!esOk(r)) { irALista(mensajeServidor(r && r.status, r && r.data)); return; }
        vistaEstimado(doc, cuerpo, r.data);
    }

    function vistaEstimado(doc, cuerpo, est, aviso) {
        const nodos = [encabezado('Costo de levantar ' + doc.codigo)];
        if (aviso) nodos.push(nodoAviso(aviso));
        nodos.push(el('p', 'lv-paginas', textoPaginas(est)));
        nodos.push(el('p', 'lv-costo', textoEstimado(est)));
        const saldo = textoSaldo(est);
        if (saldo) nodos.push(el('p', 'lm-nota lv-saldo', saldo));
        const fila = el('div', 'lm-fila');
        const ex = est.existente || {};
        if (ex.listo) {
            nodos.push(el('p', 'lm-nota', 'Este mismo texto ya se levantó: no hace falta pagar de nuevo.'));
            fila.appendChild(boton('Ver el resultado', 'lm-btn-primario lv-ver-resultado', function () { vistaResultado(ex.listo); }));
            if (est.falta_texto) {
                nodos.push(el('p', 'lm-nota', 'El texto del manual no quedó guardado en esa lectura. Guardalo para que los redactores puedan citar sus páginas: no cuesta nada.'));
                const g = boton('Guardar el texto y ver el resultado', 'lm-btn-secundario lv-guardar-texto', function () { iniciar(doc, cuerpo, est, g); });
                fila.appendChild(g);
            }
        } else if (ex.en_marcha) {
            nodos.push(el('p', 'lm-nota', 'Este manual ya se está leyendo.'));
            fila.appendChild(boton('Ver el avance', 'lm-btn-primario lv-ver-avance', function () { vistaAvance(ex.en_marcha); }));
        } else if (ex.continuable) {
            nodos.push(el('p', 'lm-nota', 'Este mismo texto tiene un levantamiento a medias: se puede continuar sin volver a pagar lo leído.'));
            fila.appendChild(boton('Continuar donde quedó', 'lm-btn-primario lv-continuar', function () { reanudar(ex.continuable); }));
        } else if (est.alcanza === false) {
            nodos.push(nodoAviso('Al proyecto no le queda tope de gasto para este levantamiento. Avisale a quien administra el servidor.'));
        } else {
            const b = boton('Confirmar y empezar (máximo USD ' + formatoUsd(est.maximo_usd, 2) + ')', 'lm-btn-primario lv-empezar', function () { iniciar(doc, cuerpo, est, b); });
            fila.appendChild(b);
        }
        fila.appendChild(boton('Volver a la lista', 'lm-btn-secundario lv-volver', function () { irALista(null); }));
        nodos.push(fila);
        mostrar(nodos);
        enfocar(S.cuerpo.querySelector('.lv-vista-titulo'));
    }

    async function iniciar(doc, cuerpo, est, btn) {
        const mia = S;
        if (!mia || mia.ocupado) return;
        mia.ocupado = true;
        btn.disabled = true;     // doble clic = un solo pedido
        const r = await pedir('POST', '/documentos/' + encodeURIComponent(doc.id) + '/levantar',
            { paginas: cuerpo.paginas, marcadores: cuerpo.marcadores, confirmo_maximo_usd: est.maximo_usd }, 90000);
        mia.ocupado = false;
        if (S !== mia) return;
        if (r && r.status === 202 && r.data && r.data.ok) { vistaAvance(r.data.levantamiento.id); return; }
        if (r && r.status === 200 && r.data && r.data.reutilizado) { vistaResultado(r.data.levantamiento.id); return; }
        const d = r && r.data;
        if (r && r.status === 409 && d && d.levantamiento_id) { vistaAvance(d.levantamiento_id); return; }
        if (r && r.status === 409 && d && d.reason === 'estimado_cambio' && d.estimado) {
            vistaEstimado(doc, cuerpo, Object.assign({}, est, d.estimado), d.error);
            return;
        }
        irALista(mensajeServidor(r && r.status, d));
    }

    async function reanudar(id) {
        const mia = S;
        if (!mia || mia.ocupado) return;
        mia.ocupado = true;
        const r = await pedir('POST', '/levantamientos/' + encodeURIComponent(id) + '/reanudar', {});
        mia.ocupado = false;
        if (S !== mia) return;
        if (esOk(r)) { vistaAvance(id); return; }
        const d = r && r.data;
        if (r && r.status === 409 && d && (d.reason === 'falta_confirmar' || d.reason === 'estimado_cambio') && d.estimado) {
            vistaConfirmarReanudar(id, d.estimado, d.reason === 'estimado_cambio' ? d.error : null);
            return;
        }
        irALista(mensajeServidor(r && r.status, d));
    }

    function vistaConfirmarReanudar(id, est, aviso) {
        const nodos = [encabezado('Continuar la lectura')];
        if (aviso) nodos.push(nodoAviso(aviso));
        nodos.push(el('p', 'lv-costo', textoReanudar(est)));
        const saldo = textoSaldo(est);
        if (saldo) nodos.push(el('p', 'lm-nota lv-saldo', saldo));
        nodos.push(el('p', 'lm-nota', 'Lo ya leído no se vuelve a pagar.'));
        const fila = el('div', 'lm-fila');
        const b = boton('Confirmar y continuar (máximo USD ' + formatoUsd(est.maximo_usd, 2) + ')', 'lm-btn-primario lv-empezar', async function () {
            const mia = S;
            if (!mia || mia.ocupado) return;
            mia.ocupado = true;
            b.disabled = true;
            const r = await pedir('POST', '/levantamientos/' + encodeURIComponent(id) + '/reanudar', { confirmo_maximo_usd: est.maximo_usd });
            mia.ocupado = false;
            if (S !== mia) return;
            if (esOk(r)) { vistaAvance(id); return; }
            const d = r && r.data;
            if (r && r.status === 409 && d && d.reason === 'estimado_cambio' && d.estimado) { vistaConfirmarReanudar(id, d.estimado, d.error); return; }
            irALista(mensajeServidor(r && r.status, d));
        });
        fila.appendChild(b);
        fila.appendChild(boton('Volver a la lista', 'lm-btn-secundario lv-volver', function () { irALista(null); }));
        nodos.push(fila);
        mostrar(nodos);
        enfocar(S.cuerpo.querySelector('.lv-vista-titulo'));
    }

    // ── Avance ────────────────────────────────────────────────────────────

    function vistaAvance(id) {
        const mia = S;
        if (!mia) return;
        detenerSondeo();
        const token = ++mia.token;
        const barra = el('progress', 'lm-progreso lv-barra');
        barra.max = 1;
        barra.value = 0;
        barra.setAttribute('aria-label', 'Bloques leídos');
        const estadoP = el('p', 'lv-estado', 'Preparando la lectura…');
        estadoP.setAttribute('role', 'status');
        estadoP.setAttribute('aria-live', 'polite');
        const prog = el('p', 'lm-nota lv-prog');
        const costo = el('p', 'lm-nota lv-gasto');
        const fila = el('div', 'lm-fila');
        const cancelar = boton('Cancelar la lectura', 'lm-btn-secundario lv-cancelar', async function () {
            cancelar.disabled = true;
            const r = await pedir('POST', '/levantamientos/' + encodeURIComponent(id) + '/cancelar', {});
            if (S !== mia || token !== mia.token) return;
            if (!esOk(r) && !(r && r.status === 409)) { cancelar.disabled = false; estadoP.textContent = mensajeServidor(r && r.status, r && r.data); return; }
            estadoP.textContent = r && r.data && r.data.resultado === 'cancelando' ? 'Cancelando: termina el bloque que se está leyendo.' : 'Cancelando…';
        });
        fila.appendChild(cancelar);
        fila.appendChild(boton('Cerrar y seguir después', 'lm-btn-secundario lv-despues', function () { cerrar(); }));
        mostrar([encabezado('Leyendo el manual'), estadoP, barra, prog, costo,
            el('p', 'lm-nota', 'Podés cerrar esta ventana: la lectura sigue en el servidor y la retomás desde «Levantar el manual».'), fila]);
        enfocar(S.cuerpo.querySelector('.lv-vista-titulo'));
        let fallas = 0;
        async function sondear() {
            if (S !== mia || token !== mia.token) return;
            const r = await pedir('GET', '/levantamientos/' + encodeURIComponent(id));
            if (S !== mia || token !== mia.token) return;
            if (!esOk(r)) {
                fallas++;
                if (r && r.status && r.status !== 429 && r.status < 500) { irALista(mensajeServidor(r.status, r.data)); return; }
                if (fallas >= 3) { vistaError('Se perdió la conexión con el servidor. La lectura sigue ahí: probá de nuevo en un momento.', function () { vistaAvance(id); }); return; }
            } else {
                fallas = 0;
                const lev = r.data.levantamiento;
                if (ESTADOS_FINALES.indexOf(lev.estado) >= 0) { vistaResultado(id); return; }
                const total = Math.max(lev.bloques_total || 1, lev.bloques_hechos || 0, 1);
                barra.max = total;
                barra.value = lev.bloques_hechos || 0;
                estadoP.textContent = textoEstadoFinal(lev);
                prog.textContent = textoProgreso(lev);
                costo.textContent = textoCosto(lev);
                cancelar.disabled = !!lev.cancelando;
            }
            mia.timer = setTimeout(sondear, SONDEO_MS);
        }
        sondear();
    }

    // ── Resultado ─────────────────────────────────────────────────────────

    const LIMITE = 100;

    async function vistaResultado(id) {
        const mia = S;
        if (!mia) return;
        detenerSondeo();
        mia.token++;
        mia.res = { id: id, filtros: { tipo: '', modulo: '', decision: '' }, items: [], base: null };
        mostrar([el('p', 'lm-estado', 'Cargando el resultado…')]);
        await cargarResultado(mia, false);
    }

    async function cargarResultado(mia, mas) {
        const R = mia.res;
        const r = await pedir('GET', '/levantamientos/' + encodeURIComponent(R.id) + '/resultado' + consulta(R.filtros, mas ? R.items.length : 0, LIMITE));
        if (S !== mia || mia.res !== R) return;
        if (!esOk(r)) { irALista(mensajeServidor(r && r.status, r && r.data)); return; }
        R.base = r.data;
        R.items = mas ? R.items.concat(r.data.items) : r.data.items;
        dibujarResultado(mia);
    }

    function sumaDeEstado(lev) {
        const p = el('p', 'lv-estado-final lv-' + lev.estado, textoEstadoFinal(lev));
        p.setAttribute('role', 'status');
        return p;
    }

    function cuadroDeclaraciones(b) {
        const caja = el('section', 'lv-falto');
        caja.setAttribute('aria-labelledby', 'lvFaltoTitulo');
        const h = el('h4', 'lv-falto-titulo', 'Qué no encontró Reedi en el manual');
        h.id = 'lvFaltoTitulo';
        caja.appendChild(h);
        if (!b.declaraciones) {
            caja.appendChild(el('p', 'lm-nota', textoDepuracion(b.depuracion) || 'Todavía no hay lista de temas fijos: aparece cuando termina la lectura y se ordena lo levantado.'));
            return caja;
        }
        const d = resumenDeclaraciones(b.declaraciones);
        caja.appendChild(el('p', 'lv-vacios', d.vacios.length ? 'No se encontró en lo levantado: ' + d.vacios.join(', ') + '. Confirmalo en el manual antes de citarlo.'
            : (d.mudos.length ? 'No hay temas marcados como ausentes.' : 'Reedi encontró algo para cada uno de los temas fijos.')));
        if (d.mudos.length) caja.appendChild(el('p', 'lm-nota lv-mudos', 'Sin respuesta de Reedi (no significa que falten en el manual): ' + d.mudos.join(', ') + '.'));
        if (d.con.length) {
            const det = el('details', 'lv-donde');
            det.appendChild(el('summary', undefined, 'Dónde está lo que sí encontró'));
            d.con.forEach(function (t) {
                det.appendChild(el('p', 'lv-donde-tema', t.rotulo));
                if (t.confirmar) det.appendChild(el('p', 'lm-nota lv-a-confirmar', 'A confirmar: Reedi lo dio por declarado en el manual; revisalo en las páginas citadas antes de usarlo.'));
                const ul = el('ul');
                t.items.forEach(function (x) { ul.appendChild(el('li', undefined, x.nombre + ' (p. ' + x.pagina + ')')); });
                det.appendChild(ul);
            });
            caja.appendChild(det);
        }
        return caja;
    }

    function tablaCobertura(c) {
        const det = el('details', 'lv-cob');
        det.appendChild(el('summary', undefined, 'Cobertura por página'));
        if (!c) { det.appendChild(el('p', 'lm-nota', 'Todavía no hay datos de cobertura.')); return det; }
        det.appendChild(el('p', 'lm-nota', 'Leídas: ' + c.leidas.length + '. No leídas: ' + c.no_leidas.length + '. Sin texto: ' + c.sin_texto.length + '. Total: ' + c.total +
            '. Marcadas: amarillo = leída sin ningún ítem (puede ser normal, por ejemplo un índice); rojo = no leída.'));
        const caja = el('div', 'lv-cob-tabla');
        const t = el('table', 'lv-tabla');
        const cap = el('caption', 'lv-solo-lectores', 'Páginas del manual y cantidad de ítems por tipo');
        t.appendChild(cap);
        const cab = el('tr');
        ['Página', 'Estado'].concat(TIPOS.map(function (x) { return x[1]; })).forEach(function (h, i) {
            const th = el('th', i > 1 ? 'lv-n' : undefined, h);
            th.scope = 'col';
            cab.appendChild(th);
        });
        t.appendChild(cab);
        const estados = {};
        c.leidas.forEach(function (n) { estados[n] = 'leída'; });
        c.no_leidas.forEach(function (n) { estados[n] = 'no leída'; });
        c.sin_texto.forEach(function (n) { estados[n] = 'sin texto'; });
        Object.keys(estados).map(Number).sort(function (a, b) { return a - b; }).forEach(function (n) {
            const cuentas = c.por_pagina[String(n)] || {};
            let suma = 0;
            TIPOS.forEach(function (x) { suma += cuentas[x[0]] || 0; });
            const clase = estados[n] === 'no leída' ? 'lv-noleida' : (estados[n] === 'leída' && suma === 0 ? 'lv-cero' : '');
            const tr = el('tr', clase);
            tr.appendChild(el('td', undefined, String(n)));
            tr.appendChild(el('td', undefined, estados[n] + (clase === 'lv-cero' ? ' (sin ningún ítem)' : '')));
            TIPOS.forEach(function (x) { tr.appendChild(el('td', 'lv-n', String(cuentas[x[0]] || 0))); });
            t.appendChild(tr);
        });
        caja.appendChild(t);
        det.appendChild(caja);
        if (c.no_leidas.length) det.open = true;
        return det;
    }

    function barraDeFiltros(mia) {
        const R = mia.res, b = R.base;
        const barra = el('div', 'lv-filtros');
        barra.setAttribute('role', 'toolbar');
        barra.setAttribute('aria-label', 'Filtros');
        const grupo = el('div', 'lm-fila');
        const opcionesTipo = [['', 'Todos (' + b.total + ')']].concat(TIPOS.map(function (x) { return [x[0], x[1] + ' (' + ((b.conteos.tipo || {})[x[0]] || 0) + ')']; }));
        opcionesTipo.forEach(function (o) {
            const bt = boton(o[1], 'lm-btn-secundario lv-filtro-tipo', function () { R.filtros.tipo = o[0]; recargar(mia); });
            bt.setAttribute('aria-pressed', String(R.filtros.tipo === o[0]));
            bt.dataset.tipo = o[0];
            grupo.appendChild(bt);
        });
        barra.appendChild(grupo);
        const fila2 = el('div', 'lm-fila lv-selects');
        const mods = Object.keys(b.conteos.modulo || {});
        if (b.modulos && b.modulos.length && mods.length > 1) {
            const l = el('label', 'lv-etiqueta', 'Módulo ');
            l.htmlFor = 'lvModulo';
            const sel = el('select', 'lm-input lv-select');
            sel.id = 'lvModulo';
            sel.appendChild(new Option('Todos los módulos (' + b.total + ')', ''));
            b.modulos.concat(mods.indexOf('Sin módulo') >= 0 ? ['Sin módulo'] : []).forEach(function (m) { sel.appendChild(new Option(m + ' (' + (b.conteos.modulo[m] || 0) + ')', m)); });
            sel.value = R.filtros.modulo;
            sel.addEventListener('change', function () { R.filtros.modulo = sel.value; recargar(mia); });
            l.appendChild(sel);
            fila2.appendChild(l);
        }
        const l2 = el('label', 'lv-etiqueta', 'Decisión ');
        l2.htmlFor = 'lvDecision';
        const sel2 = el('select', 'lm-input lv-select');
        sel2.id = 'lvDecision';
        sel2.appendChild(new Option('Todas', ''));
        DECISIONES.forEach(function (d) { sel2.appendChild(new Option(d[1] + ' (' + ((b.conteos.decision || {})[d[0]] || 0) + ')', d[0])); });
        sel2.value = R.filtros.decision;
        sel2.addEventListener('change', function () { R.filtros.decision = sel2.value; recargar(mia); });
        l2.appendChild(sel2);
        fila2.appendChild(l2);
        barra.appendChild(fila2);
        return barra;
    }

    function recargar(mia) {
        mia.res.items = [];
        mostrar([el('p', 'lm-estado', 'Aplicando el filtro…')]);
        cargarResultado(mia, false);
    }

    function dibujarResultado(mia) {
        const R = mia.res, b = R.base, lev = b.levantamiento;
        const nodos = [];
        const doc = b.documento ? b.documento.codigo + (b.documento.titulo ? ' · ' + b.documento.titulo : '') : '';
        nodos.push(encabezado('Resultado' + (doc ? ': ' + doc : '')));
        nodos.push(sumaDeEstado(lev));
        const fila = el('div', 'lm-fila');
        fila.appendChild(boton('Volver a la lista', 'lm-btn-secundario lv-volver', function () { irALista(null); }));
        if (lev.puede && lev.puede.continuar) fila.appendChild(boton('Continuar donde quedó', 'lm-btn-primario lv-continuar', function () { reanudar(lev.id); }));
        fila.appendChild(boton('Descargar CSV', 'lm-btn-secundario lv-csv', function () { descargarCsv(lev.id); }));
        nodos.push(fila);
        nodos.push(el('p', 'lm-contador lv-contador', 'Decididos: ' + b.decididos + ' de ' + b.total + ' · Costo real: USD ' + formatoUsd(lev.gastado_usd, 3)));
        if (b.depuracion && b.depuracion.resultado === 'depurado') nodos.push(el('p', 'lm-nota lv-agrupados', textoDepuracion(b.depuracion)));
        if (Array.isArray(b.avisos_decision) && b.avisos_decision.length) {
            nodos.push(nodoAviso('Al ordenar la lista se juntaron ítems repetidos que tenían decisiones distintas. En estos quedó la decisión del ítem que se conservó; revisalos: '
                + b.avisos_decision.map(function (a) { return a.nombre; }).join(', ') + '.'));
        }
        nodos.push(cuadroDeclaraciones(b));
        nodos.push(tablaCobertura(b.cobertura));
        nodos.push(el('p', 'lm-nota', 'Los ítems van en el orden del manual (por página). Para cada uno marcá si se usa en el proceso: solo lo que se usa pasará al requerimiento de usuario.'));
        nodos.push(barraDeFiltros(mia));
        if (!R.items.length) nodos.push(el('p', 'lm-vacio lv-vacio', b.total ? 'Ningún ítem coincide con el filtro.' : 'El levantamiento no devolvió ningún ítem.'));
        let seccionAnterior = null;
        const lista = el('div', 'lv-items');
        R.items.forEach(function (it) {
            if (it.seccion && it.seccion !== seccionAnterior) lista.appendChild(el('h4', 'lv-seccion', it.seccion));
            seccionAnterior = it.seccion || seccionAnterior;
            lista.appendChild(nodoItem(mia, it));
        });
        nodos.push(lista);
        if (R.items.length < b.total_filtrado) {
            nodos.push(boton('Mostrar más (' + (b.total_filtrado - R.items.length) + ' restantes)', 'lm-btn-secundario lv-mas', function () { cargarResultado(mia, true); }));
        }
        mostrar(nodos);
        enfocar(S.cuerpo.querySelector('.lv-vista-titulo'));
    }

    function descargarCsv(id) {
        if (!S) return;
        const a = document.createElement('a');
        a.href = '/api/projects/' + encodeURIComponent(S.pid) + '/lector/levantamientos/' + encodeURIComponent(id) + '/exportar';
        a.download = '';
        a.rel = 'noopener';
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
    }

    function nodoItem(mia, it) {
        const art = el('article', 'lv-item');
        art.dataset.clave = it.clave;
        const cab = el('h5', 'lv-item-nombre', it.nombre);
        cab.appendChild(el('span', 'lv-tipo', rotuloTipo(it.tipo)));
        cab.appendChild(el('span', 'lv-id', it.id));
        if (it.modulo && it.modulo !== 'Sin módulo') cab.appendChild(el('span', 'lv-modulo', it.modulo));
        art.appendChild(cab);
        art.appendChild(el('p', 'lv-detalle', it.detalle));
        (it.citas || []).forEach(function (c) {
            const q = el('blockquote', 'lv-cita');
            q.appendChild(el('span', 'lv-cita-pag', 'p. ' + c.pagina + ': '));
            q.appendChild(document.createTextNode(c.cita));
            art.appendChild(q);
        });
        if (it.cita_incompleta) art.appendChild(el('p', 'lv-incompleta', 'Cita incompleta: Reedi propuso otras citas que no se pudieron comprobar en el texto del manual.'));
        const ap = it.apariciones || [];
        if (ap.length > 1) {
            const det = el('details', 'lv-apariciones');
            det.appendChild(el('summary', undefined, 'Aparece en ' + ap.length + ' lugares'));
            const ul = el('ul');
            ap.forEach(function (a) { ul.appendChild(el('li', undefined, 'p. ' + a.pagina + ': ' + a.nombre)); });
            det.appendChild(ul);
            art.appendChild(det);
        }
        art.appendChild(controlDecision(mia, it, art));
        return art;
    }

    function controlDecision(mia, it, art) {
        const caja = el('div', 'lv-decision');
        const fs = el('fieldset', 'lv-radios');
        fs.appendChild(el('legend', undefined, '¿Se usa en el proceso?'));
        const inicial = it.decision ? it.decision.decision : 'sin_decidir';
        const nombre = 'lvdec-' + it.clave;
        const radios = {};
        DECISIONES.forEach(function (d) {
            const l = el('label', 'lv-radio');
            const r = document.createElement('input');
            r.type = 'radio';
            r.name = nombre;
            r.value = d[0];
            r.checked = d[0] === inicial;
            radios[d[0]] = r;
            l.appendChild(r);
            l.appendChild(document.createTextNode(' ' + d[1]));
            fs.appendChild(l);
        });
        caja.appendChild(fs);
        const motivoL = el('label', 'lv-campo', 'Motivo (obligatorio si no se usa)');
        const motivo = el('input', 'lm-input lv-motivo');
        motivo.type = 'text';
        motivo.maxLength = MOTIVO_MAX;
        motivo.value = it.decision && it.decision.motivo ? it.decision.motivo : '';
        motivoL.appendChild(motivo);
        const notaL = el('label', 'lv-campo', 'Nota (opcional)');
        const nota = el('input', 'lm-input lv-nota');
        nota.type = 'text';
        nota.maxLength = NOTA_MAX;
        nota.value = it.decision && it.decision.nota ? it.decision.nota : '';
        notaL.appendChild(nota);
        const estado = el('p', 'lm-nota lv-guardado');
        estado.setAttribute('role', 'status');
        const quien = function (d) {
            const a = (mia.res.base.autores || {})[d.decidido_por] || d.decidido_por;
            return 'Decidido por ' + a + ' el ' + fechaCorta(d.decidido_en) + '.';
        };
        if (it.decision) estado.textContent = quien(it.decision);
        const refrescar = function () {
            const d = (fs.querySelector('input:checked') || {}).value;
            motivoL.hidden = d !== 'no_usa';
        };
        fs.addEventListener('change', refrescar);
        refrescar();
        const guardar = boton('Guardar decisión', 'lm-btn-secundario lv-guardar', async function () {
            const d = (fs.querySelector('input:checked') || {}).value || 'sin_decidir';
            const err = errorDeDecision(d, motivo.value, nota.value);
            if (err) { estado.textContent = err; estado.classList.add('lv-malo'); (d === 'no_usa' && motivo.value.trim().length < MOTIVO_MIN ? motivo : nota).focus(); return; }
            estado.classList.remove('lv-malo');
            guardar.disabled = true;
            estado.textContent = 'Guardando…';
            const r = await pedir('POST', '/levantamientos/' + encodeURIComponent(mia.res.id) + '/decisiones', cuerpoDecision(it.clave, d, motivo.value, nota.value));
            guardar.disabled = false;
            if (S !== mia) return;
            if (!esOk(r)) { estado.textContent = mensajeServidor(r && r.status, r && r.data); estado.classList.add('lv-malo'); return; }
            it.decision = r.data.decision;
            estado.textContent = r.data.decision ? quien(r.data.decision) : 'Sin decidir.';
            mia.res.base.decididos = r.data.decididos;
            const c = S.cuerpo.querySelector('.lv-contador');
            if (c) c.textContent = 'Decididos: ' + r.data.decididos + ' de ' + mia.res.base.total + ' · Costo real: USD ' + formatoUsd(mia.res.base.levantamiento.gastado_usd, 3);
        });
        caja.appendChild(motivoL);
        caja.appendChild(notaL);
        const fila = el('div', 'lm-fila');
        fila.appendChild(guardar);
        caja.appendChild(fila);
        caja.appendChild(estado);
        return caja;
    }

    if (typeof window !== 'undefined') window.LectorLevantar = { abrir: abrir };
    if (typeof module !== 'undefined' && module.exports) {
        module.exports = { formatoUsd: formatoUsd, textoEstimado: textoEstimado, textoProgreso: textoProgreso, textoEstadoFinal: textoEstadoFinal,
            textoDepuracion: textoDepuracion, textoReanudar: textoReanudar, sinTexto: sinTexto, resumenDeclaraciones: resumenDeclaraciones, cuerpoDecision: cuerpoDecision,
            errorDeDecision: errorDeDecision, consulta: consulta, mensajeServidor: mensajeServidor, textoPaginas: textoPaginas };
    }
}());
