/* Lector de manuales (etapa 1): diálogo del panel de Agentes.
   Elegir el PDF, convertirlo en el navegador (js/lector-pdf.js), autorizar su uso, darlo de alta, darlo de alta en «Documentos
   del cliente» de la ficha y pedir la reducción del texto. Muestra la pantalla A: qué secciones se leerían.

   Privacidad: el PDF nunca sale del navegador; solo viaja el texto ya convertido. Todo texto que viene del PDF o del servidor
   (títulos de sección, nombre de archivo, avisos) entra por nodos de texto, nunca como HTML. Nada del manual va a la consola,
   al almacenamiento del navegador, a una dirección ni a un mensaje de error. Todo vive en memoria mientras el diálogo está abierto
   y se descarta al cerrarlo. Al servidor solo viajan los ids de las secciones elegidas junto con el texto del manual (en el cuerpo del pedido).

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
        if (status === 408) return 'El pedido tardó demasiado en llegar. Probá de nuevo.';
        if (status === 403 && data && data.reason === 'sin_consentimiento') return 'Falta el consentimiento de este proyecto para enviar datos al proveedor de IA. Pedile a quien administra el proyecto que lo dé.';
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

    // ── Propuesta de descripción: funciones puras ─────────────────────────

    /** «1.234,50» (miles con punto, decimales con coma). */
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

    /** USD esperados de una lectura de `caracteres` según `lectura.estimacion` (la que manda el servidor); 3 decimales. null sin datos. */
    function costoEstimado(caracteres, lectura) {
        const e = lectura && lectura.estimacion;
        if (!e || !(e.car_por_token > 0) || typeof e.tokens_sistema !== 'number' || typeof e.tokens_salida !== 'number'
            || typeof e.precio_entrada !== 'number' || typeof e.precio_salida !== 'number') return null;
        const entrada = Math.floor((Number(caracteres) || 0) / e.car_por_token) + e.tokens_sistema;
        const usd = (entrada * e.precio_entrada + e.tokens_salida * e.precio_salida) / 1000000;
        return Math.round(usd * 1000) / 1000;
    }

    /** Si Reedi no puede leer manuales en este sistema (agentes apagados o lectura no habilitada): no se ofrece proponer ni se promete un costo. */
    function lecturaApagada(lectura) {
        return !!lectura && (lectura.habilitada === false || lectura.encendido === false
            || lectura.motivo_no === 'apagado' || lectura.motivo_no === 'lector_no_habilitado');
    }

    /** «Proponer la descripción cuesta ≈ USD 0,08 · saldo del proyecto USD 4,80 de 5». Sin estimación, vacío. */
    function textoCosto(caracteres, lectura, costos) {
        if (lecturaApagada(lectura)) return '';
        const c = costos && typeof costos.estimado_usd === 'number' ? costos.estimado_usd : costoEstimado(caracteres, lectura);
        if (c === null) return '';
        let t = 'Proponer la descripción cuesta ≈ USD ' + formatoUsd(c, 2);
        if (typeof lectura.saldo_usd === 'number' && typeof lectura.tope_usd === 'number') {
            t += ' · saldo del proyecto USD ' + formatoUsd(lectura.saldo_usd, 2) + ' de ' + formatoUsd(lectura.tope_usd, 2);
        }
        return t;
    }

    /** {ok, motivo}: si se puede pedir la propuesta ahora y, si no, por qué (texto fijo). */
    function puedeProponer(lectura, caracteres, costos) {
        if (!lectura) return { ok: false, motivo: 'No se pudo saber si Reedi está disponible. Volvé a la lista y reintentá.' };
        if (lectura.motivo_no === 'apagado') return { ok: false, motivo: 'Los agentes están apagados en este sistema. Pedile a quien administra que los encienda.' };
        if (lectura.motivo_no === 'sin_clave') return { ok: false, motivo: 'Falta la clave del servicio de inteligencia artificial. Pedile a quien administra que la cargue.' };
        if (lectura.motivo_no === 'lector_no_habilitado') return { ok: false, motivo: 'La lectura de manuales no está habilitada en este sistema.' };
        if (lectura.motivo_no === 'tope_mal_configurado') return { ok: false, motivo: 'El tope de gasto del proyecto está mal configurado. Pedile a quien administra que lo corrija.' };
        if (lectura.encendido === false || lectura.habilitada === false) return { ok: false, motivo: 'La lectura de manuales no está habilitada en este sistema.' };
        if (!(caracteres > 0)) return { ok: false, motivo: 'Elegí al menos una sección con texto para leer.' };
        const delServidor = !!costos && typeof costos.estimado_usd === 'number';
        const costo = delServidor ? costos.estimado_usd : costoEstimado(caracteres, lectura);
        if (costo === null) return { ok: false, motivo: 'No se pudo calcular el costo de esta lectura.' };
        // Lo elegido es lo guardado: el máximo que se reserva lo informa el servidor. Sin ese número (texto, vacío o ausente) no se habilita.
        if (costos && !(typeof costos.techo_usd === 'number' && isFinite(costos.techo_usd))) return { ok: false, motivo: 'No se pudo confirmar el máximo que puede costar esta lectura. Guardá la selección de nuevo o reintentá más tarde.' };
        if (delServidor && typeof lectura.saldo_usd === 'number' && lectura.saldo_usd < costos.techo_usd) {
            return { ok: false, motivo: 'El saldo del proyecto no alcanza para reservar el máximo que puede costar esta lectura (hasta USD ' + formatoUsd(costos.techo_usd, 2) + ').' };
        }
        if (typeof lectura.saldo_usd === 'number' && lectura.saldo_usd < costo) return { ok: false, motivo: 'El saldo del proyecto no alcanza para esta lectura.' };
        return { ok: true, motivo: '' };
    }

    /** Costos que informa el servidor para la selección guardada, solo si lo elegido en pantalla es exactamente lo guardado; si no, null (vale el cálculo local). */
    function costosDeSeleccion(guardada, elegidas) {
        if (!guardada || !Array.isArray(guardada.ids) || !elegidas) return null;
        if (guardada.ids.length !== elegidas.size) return null;
        for (let i = 0; i < guardada.ids.length; i++) if (!elegidas.has(guardada.ids[i])) return null;
        return { estimado_usd: typeof guardada.estimado_usd === 'number' && isFinite(guardada.estimado_usd) ? guardada.estimado_usd : null,
            techo_usd: typeof guardada.techo_usd === 'number' && isFinite(guardada.techo_usd) ? guardada.techo_usd : null };
    }

    /** La propuesta lista que se puede abrir: `ultima_lista` (no la esconde una fallida o en curso más nueva); con un servidor viejo, `ultima_propuesta` si está lista. */
    function propuestaVisible(doc) {
        if (!doc) return null;
        if (doc.ultima_lista && typeof doc.ultima_lista.id === 'string') return doc.ultima_lista;
        if (!('ultima_lista' in doc) && doc.ultima_propuesta && doc.ultima_propuesta.estado === 'lista') return doc.ultima_propuesta;
        return null;
    }

    /** Aviso sobre la última lectura si está en curso o falló (null si no hay nada que decir). */
    function textoEstadoLectura(doc) {
        const u = doc && doc.ultima_propuesta;
        if (!u) return '';
        if (u.estado === 'en_curso') return 'Hay una lectura en curso de este manual.';
        if (u.estado === 'fallida') return 'La última lectura de este manual no terminó. Lo gastado cuenta para el tope del proyecto.';
        return '';
    }

    /** Cuerpo de las rutas de selección y propuesta: lo mismo que la reducción más los ids elegidos, en el orden del documento. */
    function cuerpoSeleccion(conv, elegidas, secciones) {
        const lista = Array.isArray(secciones) ? secciones : [];
        const ids = [];
        for (let i = 0; i < lista.length; i++) if (elegidas.has(lista[i].id)) ids.push(lista[i].id);
        return { paginas: conv.paginas, marcadores: conv.marcadores, secciones: ids };
    }

    /** Ids con los que arranca la pantalla: la selección guardada (si vino) o la sugerida, más las que siempre van. En orden del documento. */
    function seleccionInicial(secciones, guardada) {
        const lista = Array.isArray(secciones) ? secciones : [];
        const usarGuardada = Array.isArray(guardada);
        return lista.filter(function (s) {
            if (s.siempre) return true;
            return usarGuardada ? guardada.indexOf(s.id) !== -1 : !!s.elegida;
        }).map(function (s) { return s.id; });
    }

    /** Las afirmaciones por apartado, en el orden fijo de la descripción (los tres, aunque alguno quede vacío). */
    function agruparPorApartado(afirmaciones) {
        const orden = [['que_hace', 'Qué hace'], ['como_se_usa', 'Cómo se usa'], ['si_falla', 'Si falla']];
        const lista = Array.isArray(afirmaciones) ? afirmaciones : [];
        return orden.map(function (o) {
            return { apartado: o[0], rotulo: o[1], afirmaciones: lista.filter(function (a) { return a && a.apartado === o[0]; }) };
        });
    }

    /** Mismo texto que agentes/lector_descripcion.componer: un párrafo por apartado, cada frase con su código y página. */
    function componerDescripcion(marcadas, codigo) {
        const orden = [['que_hace', 'Qué hace'], ['como_se_usa', 'Cómo se usa'], ['si_falla', 'Si falla']];
        const lista = Array.isArray(marcadas) ? marcadas : [];
        const parrafos = [];
        orden.forEach(function (o) {
            const frases = [];
            lista.forEach(function (a) {
                if (a.apartado !== o[0]) return;
                const t = a.texto.endsWith('.') ? a.texto.slice(0, -1) : a.texto;
                frases.push(t + ' (' + codigo + ', p. ' + a.pagina + ').');
            });
            if (frases.length) parrafos.push(o[1] + ': ' + frases.join(' '));
        });
        return parrafos.join('\n\n');
    }

    /** Cuerpo exacto de POST …/aceptar-descripcion. shaVista = huella de la descripción que se vio (null = no había). */
    function cuerpoAceptar(ids, texto, shaVista, reemplazar) {
        return { afirmaciones: ids, texto: texto, descripcion_vista_sha256: typeof shaVista === 'string' ? shaVista : null, reemplazar: reemplazar === true };
    }

    function textoDescartadas(descartadas) {
        let n = 0;
        if (descartadas && typeof descartadas === 'object') Object.keys(descartadas).forEach(function (k) { if (typeof descartadas[k] === 'number' && descartadas[k] > 0) n += descartadas[k]; });
        if (n === 0) return '';
        return (n === 1 ? '1 afirmación no pasó' : n + ' afirmaciones no pasaron') + ' la verificación y no se muestra' + (n === 1 ? '' : 'n') + '.';
    }

    function textoAlerta(alerta) {
        return 'El manual trae texto que parece una orden para el agente (p. ' + alerta.pagina + '): «' + alerta.cita + '». Revisá la propuesta con más cuidado.';
    }

    /** Frase del contador de la descripción: la misma que usa el panel de Agentes. */
    function textoContadorDescripcion(n, min, max) {
        if (n > max) return 'Sobran ' + (n - max) + ': el máximo es ' + max;
        if (n < min) return 'Faltan ' + (min - n) + ' para el mínimo de ' + min;
        return n + ' caracteres (máximo ' + max + ')';
    }

    /** Caracteres sin los espacios de los extremos, como los cuenta el servidor. */
    function contarRecortado(texto) {
        return Array.from(String(texto === null || texto === undefined ? '' : texto).trim()).length;
    }

    /** De dónde salió la descripción vigente, en una frase («» si no hay origen registrado). Igual a la del panel de Agentes. */
    function textoOrigenDescripcion(origen, manuales) {
        if (!origen || typeof origen !== 'object') return '';
        const f = typeof origen.en === 'number' && origen.en > 0 ? new Date(origen.en * 1000) : null;
        const dos = function (n) { return (n < 10 ? '0' : '') + n; };
        const cuando = f ? ' el ' + dos(f.getDate()) + '/' + dos(f.getMonth() + 1) + '/' + f.getFullYear() : '';
        const quien = typeof origen.por === 'string' && origen.por ? origen.por : '';
        if (origen.tipo === 'editado' && origen.previo && typeof origen.previo === 'object') {
            const pv = origen.previo;
            let codigo = '';
            (Array.isArray(manuales) ? manuales : []).forEach(function (m) { if (m && m.id === pv.documento && typeof m.codigo === 'string') codigo = m.codigo; });
            const pgs = Array.isArray(pv.paginas) && pv.paginas.length ? ' (p. ' + pv.paginas.join(', ') + ')' : '';
            return 'Editada a mano' + (quien ? ' por ' + quien : '') + ' sobre la propuesta de Reedi' + (codigo ? ' desde ' + codigo : '') + pgs + cuando + '.';
        }
        if (origen.tipo === 'editado') return 'Escrita a mano' + (quien ? ' por ' + quien : '') + cuando + '.';
        if (origen.tipo !== 'documento' && origen.tipo !== 'documento_editado') return '';
        const paginas = Array.isArray(origen.paginas) && origen.paginas.length ? ' (p. ' + origen.paginas.join(', ') + ')' : '';
        const desde = typeof origen.codigo === 'string' && origen.codigo ? ' desde ' + origen.codigo : '';
        const accion = origen.tipo === 'documento_editado' ? 'corregida y aceptada' : 'aceptada';
        return 'Propuesta por Reedi' + desde + paginas + ' y ' + accion + (quien ? ' por ' + quien : '') + cuando + '.';
    }

    /** «Descripción actual: 312 caracteres · escrita a mano por dev el 14/12/2026.» */
    function textoDescripcionActual(chars, origen, manuales) {
        const o = textoOrigenDescripcion(origen, manuales);
        return 'Descripción actual: ' + (Number(chars) || 0) + ' caracteres · ' + (o ? o.charAt(0).toLowerCase() + o.slice(1) : 'sin registro de origen.');
    }

    /** Texto para quien usa la pantalla ante lo que contestó el servidor al proponer, guardar la selección o aceptar la descripción (null = sin respuesta). */
    function mensajePropuesta(status, data, contexto) {
        const d = data && typeof data === 'object' ? data : {};
        const r = d.reason;
        if ((status === null || status === undefined) && contexto !== 'proponer') return mensajeLector(null, null);
        if (status === null || status === undefined) return 'La lectura tardó más de lo esperado o se cortó la conexión. Mirá en la lista de manuales si quedó una propuesta antes de pedirla de nuevo.';
        if (status === 409) {
            if (r === 'proyecto_cerrado') return 'El proyecto está cerrado: ya no se clasifica ni se cambian sus datos. Una corrección va por adenda (un documento nuevo).';
            if (r === 'lectura_en_curso') return 'Ya hay una lectura de estas secciones en curso, tal vez en otra pestaña o de otra persona. Esperá a que termine y abrí la lista de manuales.';
            if (r === 'tope_proyecto') return 'El saldo del proyecto no alcanza para reservar el máximo que puede costar esta lectura.';
            if (r === 'lectura_vencida') return 'La lectura tardó demasiado y se cerró sola. No se muestra nada de ella. Probá de nuevo.';
            if (r === 'descripcion_cambio') return 'Alguien cambió la descripción del proyecto mientras revisabas la propuesta. No se guardó nada. Cerrá esta pantalla y abrí la propuesta de nuevo para ver la descripción actual. Si querés conservar tu texto, copialo antes de cerrar.';
            if (r === 'requiere_confirmacion') return 'El proyecto ya tiene una descripción. Marcá «Reemplazar la descripción actual» para guardar esta.';
        }
        if (status === 422) {
            if (r === 'sin_afirmaciones') return 'Reedi no encontró en las secciones elegidas datos para armar la descripción. Probá con otras secciones.';
            if (r === 'error_contrato') return 'Reedi no devolvió una respuesta válida. Lo gastado cuenta para el tope del proyecto. Probá de nuevo.';
        }
        if (status === 429 && r === 'tope_generaciones') return 'Se alcanzó el tope de lecturas con el servicio de inteligencia artificial por hoy. Probá más tarde.';
        if (status === 500 && contexto === 'proponer') return 'Falló la lectura. Puede haber quedado registrada y contar para el tope del proyecto: mirá la lista de manuales antes de reintentar.';
        if (status === 502) return 'El servicio de inteligencia artificial no pudo completar la lectura. Lo gastado cuenta para el tope del proyecto.';
        if (status === 503) {
            if (r === 'sin_proveedor') return 'Falta la clave del servicio de inteligencia artificial. Pedile a quien administra que la cargue.';
            if (r === 'tope_mal_configurado') return 'El tope de gasto del proyecto está mal configurado. Pedile a quien administra que lo corrija.';
            if (r === 'simultaneas_mal_configuradas') return 'El límite de lecturas simultáneas está mal configurado. Pedile a quien administra que lo corrija.';
            if (r === 'lector_ocupado') return 'Reedi está ocupado con otras lecturas; probá de nuevo en unos minutos. No se cobró nada.';
            if (r === 'agentes_apagados') return 'Los agentes están apagados en este sistema. Pedile a quien administra que los encienda.';
            if (r === 'lector_no_habilitado') return 'La lectura de manuales no está habilitada en este sistema.';
            return typeof d.error === 'string' && d.error ? d.error : 'Por ahora no se puede usar. Probá de nuevo más tarde.';
        }
        return mensajeLector(status, data);
    }

    // ── Diálogo ───────────────────────────────────────────────────────────

    const TOPE_PROPUESTA_MS = 300000;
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

    /** Lleva el foco a un nodo de la vista nueva (le pone tabindex -1 si no es un control). */
    function enfocar(nodo) {
        if (!nodo || !S || !nodo.isConnected) return;
        if (!/^(BUTTON|INPUT|TEXTAREA|SELECT|A)$/.test(nodo.tagName)) nodo.tabIndex = -1;
        nodo.focus();
    }

    function cerrar(destinoFinal) {
        if (!S || S.bloqueado) return;             // con un guardado en vuelo no se cierra
        const s = S;
        S = null;
        document.removeEventListener('keydown', s.teclas, true);
        if (s.velo.parentNode) s.velo.parentNode.removeChild(s.velo);
        let destino = destinoFinal ? document.querySelector(destinoFinal) : null;
        if (!destino) destino = s.opener && s.opener.isConnected ? s.opener : null;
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

    function abrir(projectId, opciones) {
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
        cab.appendChild(boton('Cerrar', 'lm-btn-secundario lm-cerrar', function () { cerrar(); }));
        const cuerpo = el('div', 'lm-cuerpo');
        dialogo.appendChild(cab);
        dialogo.appendChild(cuerpo);
        velo.appendChild(dialogo);
        S = { pid: projectId, velo: velo, dialogo: dialogo, cuerpo: cuerpo, opener: document.activeElement, teclas: alTeclear,
            objetivo: opciones && opciones.objetivo === 'descripcion' ? 'descripcion' : null, datos: null, ocupado: false, notaAuditoria: null, form: { archivo: null, codigo: '', titulo: '', version: '', motivo: '', autorizo: false }, red: null };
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
        if (S.objetivo === 'descripcion') nodos.push(el('p', 'lm-nota lm-objetivo', 'Elegí el manual del que Reedi va a proponer la descripción del sistema, o cargá uno nuevo.'));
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
                const visible = propuestaVisible(doc);
                if (visible) fila.appendChild(boton('Ver la última propuesta', 'lm-btn-secundario lm-ver-propuesta', function () { verUltimaPropuesta(doc); }));
                const estadoLectura = textoEstadoLectura(doc);
                if (estadoLectura) li.appendChild(el('p', 'lm-nota lm-estado-lectura', estadoLectura));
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
        const enLista = (mia.datos && Array.isArray(mia.datos.documentos) ? mia.datos.documentos : []).filter(function (x) { return x && x.id === doc.id; })[0] || doc;
        mia.red = { doc: doc, data: r.data, conv: conv, ocupado: false, elegidas: new Set(seleccionInicial(r.data.secciones, r.data.seleccion_guardada)),
            guardada: Array.isArray(r.data.seleccion_guardada) ? { ids: r.data.seleccion_guardada.slice(), estimado_usd: enLista.estimado_usd, techo_usd: enLista.techo_usd } : null };
        vistaSecciones(null);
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

    function vistaSecciones(aviso) {
        const R = S.red, d = R.data, doc = R.doc, secs = d.secciones, tope = d.tope_caracteres;
        const lectura = S.datos && S.datos.lectura ? S.datos.lectura : null;
        const nodos = [];
        if (aviso) nodos.push(nodoAviso(aviso));
        nodos.push(el('p', 'lm-cab-doc', cabeceraDocumento(doc) + ' · ' + textoCarga(doc, S.datos && S.datos.autores) + ' — huella calculada en tu navegador; texto recibido del navegador, el servidor no vio el PDF'));
        const contador = el('p', 'lm-contador');
        contador.setAttribute('role', 'status');
        nodos.push(contador);
        const costo = el('p', 'lm-costo');
        nodos.push(costo);
        const aTope = el('p', 'lm-aviso lm-aviso-tope');
        aTope.setAttribute('role', 'alert');
        aTope.hidden = true;
        nodos.push(aTope);
        const avisos = Array.isArray(d.avisos) ? d.avisos : [];
        avisos.forEach(function (a) { if (a && typeof a.mensaje === 'string') nodos.push(el('p', 'lm-aviso-lectura', a.mensaje)); });
        const sinTexto = listaDePaginasSinTexto(d.paginas_sin_texto);
        if (sinTexto) nodos.push(el('p', 'lm-aviso-lectura lm-sin-texto', sinTexto));

        const btnGuardar = boton('Guardar selección', 'lm-btn-secundario lm-guardar-sel', function () { guardarSeleccion(S); });
        const btnProponer = boton('Proponer la descripción', 'lm-btn-primario lm-proponer', function () { proponerDescripcion(S); });
        const motivoNo = el('p', 'lm-nota lm-motivo-no');
        const avisoAccion = el('div', 'lm-zona-aviso');   // el aviso de guardar se dibuja acá solo cuando hay algo que decir
        R.ui = { aviso: avisoAccion, refrescar: null };
        const actualizar = function () {
            const e = estadoSeleccion(secs, R.elegidas, tope);
            contador.textContent = 'Se leerían ' + e.n + ' de ' + e.total + ' secciones · ' + formatoMiles(e.caracteres) + ' de ' + formatoMiles(tope) + ' caracteres';
            const costos = costosDeSeleccion(R.guardada, R.elegidas);
            costo.textContent = textoCosto(e.caracteres, lectura, costos);
            const p = puedeProponer(lectura, e.caracteres, costos);
            btnProponer.disabled = !p.ok || R.ocupado;
            btnGuardar.disabled = R.ocupado || e.n === 0;
            motivoNo.textContent = p.ok ? '' : p.motivo;
            motivoNo.hidden = p.ok;
        };
        R.ui.refrescar = actualizar;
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
                avisoAccion.replaceChildren();
                actualizar();
            }
        };
        const van = secs.filter(function (s) { return s.elegida || s.siempre || R.elegidas.has(s.id); });
        const noVan = secs.filter(function (s) { return !(s.elegida || s.siempre || R.elegidas.has(s.id)); });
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
        nodos.push(avisoAccion);
        const fila = el('div', 'lm-fila');
        fila.appendChild(btnGuardar);
        if (!lecturaApagada(lectura)) fila.appendChild(btnProponer);   // con la lectura apagada no se promete la propuesta
        fila.appendChild(boton('Volver a la lista', 'lm-btn-secundario lm-volver', function () { S.red = null; irALista(null); }));
        nodos.push(fila);
        nodos.push(motivoNo);
        mostrar(nodos);
        actualizar();
        enfocar(S.cuerpo.querySelector(aviso ? '.lm-aviso' : '.lm-cab-doc'));
    }

    function ocuparSeleccion(mia, valor) {
        mia.red.ocupado = valor;
        if (mia.red.ui && mia.red.ui.refrescar) mia.red.ui.refrescar();
    }

    function avisarEnSeleccion(mia, texto) {
        const u = mia.red && mia.red.ui;
        if (!u || !u.aviso.isConnected) return;
        u.aviso.replaceChildren();
        if (texto) u.aviso.appendChild(nodoAviso(texto));
    }

    async function guardarSeleccion(mia) {
        const R = mia && mia.red;
        if (!R || R.ocupado) return;
        ocuparSeleccion(mia, true);
        avisarEnSeleccion(mia, '');
        const r = await pedir(mia.pid, 'POST', '/lector/documentos/' + encodeURIComponent(R.doc.id) + '/seleccion', cuerpoSeleccion(R.conv, R.elegidas, R.data.secciones), TOPE_REDUCCION_MS);
        if (S !== mia || mia.red !== R) return;
        ocuparSeleccion(mia, false);
        if (esOk(r)) {
            notificar('La selección de secciones quedó guardada.', 'success');
            R.guardada = { ids: Array.from(R.elegidas), estimado_usd: r.data.estimado_usd, techo_usd: r.data.techo_usd };
            if (R.ui && R.ui.refrescar) R.ui.refrescar();
            if (r.data.auditoria_pendiente === true) avisarEnSeleccion(mia, AVISO_AUDITORIA_PENDIENTE);
            return;
        }
        avisarEnSeleccion(mia, mensajePropuesta(estadoDe(r), datosDe(r), 'seleccion'));
    }

    /** Pide la propuesta con el mismo cuerpo de la reducción. Un segundo clic no hace nada mientras el primero espera. */
    async function proponerDescripcion(mia) {
        const R = mia && mia.red;
        if (!R || R.ocupado) return;
        const lectura = mia.datos && mia.datos.lectura ? mia.datos.lectura : null;
        const e = estadoSeleccion(R.data.secciones, R.elegidas, R.data.tope_caracteres);
        if (!puedeProponer(lectura, e.caracteres, costosDeSeleccion(R.guardada, R.elegidas)).ok) return;
        R.ocupado = true;                          // antes de cualquier espera
        const p = el('p', 'lm-estado lm-leyendo', 'Reedi está leyendo las secciones elegidas…');
        p.setAttribute('role', 'status');
        const barra = el('progress', 'lm-progreso');
        mostrar([p, barra]);
        const r = await pedir(mia.pid, 'POST', '/lector/documentos/' + encodeURIComponent(R.doc.id) + '/proponer-descripcion', cuerpoSeleccion(R.conv, R.elegidas, R.data.secciones), TOPE_PROPUESTA_MS);
        if (S !== mia || mia.red !== R) return;
        R.ocupado = false;
        const lista = await pedir(mia.pid, 'GET', '/lector/documentos');      // el saldo cambió: se trae de nuevo
        if (S !== mia || mia.red !== R) return;
        if (esOk(lista)) {
            mia.datos = lista.data;
            avisarManuales(mia.pid, lista.data.documentos);
            const nuevo = (Array.isArray(lista.data.documentos) ? lista.data.documentos : []).filter(function (x) { return x && x.id === R.doc.id; })[0];
            if (esOk(r) && nuevo && typeof nuevo.estimado_usd === 'number') R.guardada = { ids: Array.from(R.elegidas), estimado_usd: nuevo.estimado_usd, techo_usd: nuevo.techo_usd };   // proponer guarda la selección
        }
        if (esOk(r) && r.data.lectura) {
            abrirPropuesta(mia, r.data.lectura, R.doc, (mia.datos && mia.datos.autores) || {}, {
                reutilizada: r.data.reutilizada === true, auditoria: r.data.auditoria_pendiente === true,
                volver: function () { vistaSecciones(null); } });
            return;
        }
        vistaSecciones(mensajePropuesta(estadoDe(r), datosDe(r), 'proponer'));
    }

    async function verUltimaPropuesta(doc) {
        const mia = S;
        const visible = propuestaVisible(doc);
        if (!mia || mia.ocupado || !visible) return;
        mia.ocupado = true;
        mostrar([el('p', 'lm-estado', 'Abriendo la propuesta…')]);
        const r = await pedir(mia.pid, 'GET', '/lector/lecturas/' + encodeURIComponent(visible.id));
        if (S !== mia) return;
        mia.ocupado = false;
        if (!esOk(r) || !r.data.lectura) { irALista(mensajeLector(estadoDe(r), datosDe(r))); return; }
        abrirPropuesta(mia, r.data.lectura, r.data.documento || doc, r.data.autores || {}, { reutilizada: false, auditoria: false, volver: function () { irALista(null); } });
    }

    // ── Vista de la propuesta de Reedi ────────────────────────────────────

    /** Trae la huella de la descripción que se está viendo (para no pisar un cambio ajeno) y dibuja la propuesta. */
    async function abrirPropuesta(mia, lectura, doc, autores, opc) {
        mostrar([el('p', 'lm-estado', 'Abriendo la propuesta…')]);
        const e = await pedir(mia.pid, 'GET', '/agentes/estado');
        if (S !== mia) return;
        const desc = esOk(e) && e.data.descripcion && typeof e.data.descripcion === 'object' ? e.data.descripcion : null;
        const P = {
            lectura: lectura, doc: doc, autores: autores, opc: opc,
            afirmaciones: lectura && lectura.salida && Array.isArray(lectura.salida.afirmaciones) ? lectura.salida.afirmaciones : [],
            marcadas: new Set(), puedeAceptar: !!desc, ocupado: false, armado: false, desactualizada: false,
            sha: desc ? (typeof desc.sha256 === 'string' ? desc.sha256 : null) : null,
            hayDescripcion: !!desc && desc.presente === true, chars: desc ? desc.chars : 0, origen: desc ? desc.origen : null, manuales: mia.datos && Array.isArray(mia.datos.documentos) ? mia.datos.documentos : [],
            min: desc && typeof desc.minimo === 'number' ? desc.minimo : 200, max: desc && typeof desc.maximo === 'number' ? desc.maximo : 8000
        };
        mia.prop = P;
        vistaPropuesta(mia);
    }

    function filaAfirmacion(a, P, alCambiar) {
        const li = el('li', 'lm-afirmacion');
        li.setAttribute('data-id', a.id);
        const l = el('label', 'lm-af-etiqueta');
        const c = el('input', 'lm-af-casilla');
        c.type = 'checkbox';
        c.checked = false;                         // cada afirmación arranca sin marcar
        c.setAttribute('data-id', a.id);
        c.setAttribute('aria-describedby', 'lmAfLado-' + a.id);
        c.addEventListener('change', function () {
            if (c.checked) P.marcadas.add(a.id); else P.marcadas.delete(a.id);
            alCambiar();
        });
        l.appendChild(c);
        l.appendChild(el('span', 'lm-af-texto', a.texto));
        li.appendChild(l);
        const lado = el('div', 'lm-af-lado');
        lado.id = 'lmAfLado-' + a.id;
        lado.appendChild(el('span', 'lm-af-pagina', 'p. ' + a.pagina));
        lado.appendChild(el('span', 'lm-af-cita', '«' + a.cita + '»'));
        li.appendChild(lado);
        return li;
    }

    function vistaPropuesta(mia) {
        const P = mia.prop, sal = (P.lectura && P.lectura.salida) || {};
        const nodos = [];
        if (P.opc && P.opc.reutilizada) nodos.push(el('p', 'lm-nota lm-reutilizada', 'Esta propuesta ya estaba hecha con las mismas secciones: no se gastó de nuevo.'));
        if (P.opc && P.opc.auditoria) nodos.push(el('p', 'lm-nota', AVISO_AUDITORIA_PENDIENTE));
        nodos.push(el('h3', 'lm-titulo-prop', 'Propuesta de Reedi'));
        nodos.push(el('p', 'lm-cab-doc', cabeceraDocumento(P.doc)));
        nodos.push(el('p', 'lm-rotulo-manual', 'Según el texto del manual ' + textoCarga(P.doc, P.autores) + ' (texto recibido del navegador; el servidor no vio el PDF).'));
        nodos.push(el('p', 'lm-nota', 'Reedi propone; vos decidís. Revisá cada afirmación con su cita: marcá solo las que el manual respalda.'));
        (Array.isArray(sal.alertas) ? sal.alertas : []).forEach(function (al) {
            const a = el('p', 'lm-aviso lm-alerta', textoAlerta(al));
            a.setAttribute('role', 'alert');
            nodos.push(a);
        });
        const desc = textoDescartadas(sal.descartadas);
        if (desc) nodos.push(el('p', 'lm-aviso-lectura lm-descartadas-prop', desc));
        if (!P.puedeAceptar) nodos.push(nodoAviso('No se pudo leer la descripción actual del proyecto, así que por ahora no se puede aceptar. Volvé a abrir la propuesta.'));

        const botonArmar = boton('Armar la descripción con las marcadas', 'lm-btn-primario lm-armar', function () { armarDescripcion(mia); });
        const alCambiar = function () {
            botonArmar.disabled = P.marcadas.size === 0 || !P.puedeAceptar;
            if (P.armado) { P.desactualizada = true; ponerAvisoDesactualizada(mia); refrescarGuardar(mia); }
        };
        const noDice = Array.isArray(sal.no_dice) ? sal.no_dice : [];
        agruparPorApartado(P.afirmaciones).forEach(function (g) {
            const sec = el('section', 'lm-apartado');
            sec.setAttribute('data-apartado', g.apartado);
            sec.appendChild(el('h3', 'lm-apartado-titulo', g.rotulo));
            if (g.afirmaciones.length) {
                const ul = el('ul', 'lm-afirmaciones');
                g.afirmaciones.forEach(function (a) { ul.appendChild(filaAfirmacion(a, P, alCambiar)); });
                sec.appendChild(ul);
            } else if (noDice.indexOf(g.apartado) !== -1) {
                sec.appendChild(el('p', 'lm-nota lm-no-dice', 'El manual no dice «' + g.rotulo + '»: completalo vos.'));
            }
            if (g.apartado === 'si_falla') sec.appendChild(el('p', 'lm-nota lm-si-falla-nota', 'El impacto de una falla en el proceso GxP lo escribís vos: el manual no lo sabe.'));
            nodos.push(sec);
        });
        const fila = el('div', 'lm-fila');
        fila.appendChild(botonArmar);
        fila.appendChild(boton('Volver', 'lm-btn-secundario lm-volver-prop', function () { mia.prop = null; if (P.opc && typeof P.opc.volver === 'function') P.opc.volver(); else irALista(null); }));
        nodos.push(fila);
        const redaccion = el('div', 'lm-redaccion');
        redaccion.hidden = true;
        P.redaccion = redaccion;
        nodos.push(redaccion);
        mostrar(nodos);
        botonArmar.disabled = true;
        enfocar(S.cuerpo.querySelector('.lm-titulo-prop'));
    }

    function ponerAvisoDesactualizada(mia) {
        const P = mia.prop;
        if (P && P.nodoDesactualizada) P.nodoDesactualizada.hidden = !P.desactualizada;
    }

    function refrescarGuardar(mia) {
        const P = mia.prop;
        if (!P || !P.ui) return;
        const n = contarRecortado(P.ui.area.value);
        P.ui.contador.textContent = textoContadorDescripcion(n, P.min, P.max);
        P.ui.contador.classList.toggle('lm-contador-mal', n > P.max);
        const confirmado = !P.hayDescripcion || P.ui.reemplazar.checked;
        P.ui.guardar.disabled = P.ocupado || P.desactualizada || n < P.min || n > P.max || !confirmado;
    }

    /** Arma el texto con las afirmaciones marcadas (en el orden de la propuesta) y lo deja editable. */
    function armarDescripcion(mia) {
        const P = mia.prop;
        if (!P || !P.puedeAceptar || P.marcadas.size === 0) return;
        const marcadas = P.afirmaciones.filter(function (a) { return P.marcadas.has(a.id); });
        const texto = componerDescripcion(marcadas, P.doc.codigo);
        P.armado = true;
        P.desactualizada = false;
        const caja = P.redaccion;
        const nodos = [];
        nodos.push(el('h3', 'lm-apartado-titulo', 'Descripción del sistema'));
        nodos.push(el('p', 'lm-nota', 'Corregila y completala si hace falta: es tu texto. Lo que no esté en el manual (por ejemplo el impacto de una falla) lo escribís vos.'));
        const area = el('textarea', 'lm-input lm-desc-area');
        area.id = 'lmDescripcion';
        area.rows = 10;
        area.setAttribute('aria-label', 'Descripción del sistema');
        area.value = texto;
        nodos.push(area);
        const contador = el('div', 'lm-desc-contador');
        contador.setAttribute('aria-live', 'polite');
        nodos.push(contador);
        const desact = el('p', 'lm-aviso lm-desactualizada', 'Cambiaste las afirmaciones marcadas: armá la descripción de nuevo (se pierden las correcciones que hayas hecho en el texto).');
        desact.hidden = true;
        P.nodoDesactualizada = desact;
        nodos.push(desact);
        const reemplazar = el('input', 'lm-casilla lm-reemplazar');
        reemplazar.type = 'checkbox';
        reemplazar.id = 'lmReemplazar';
        let verActual = null;
        if (P.hayDescripcion) {
            const actual = el('div', 'lm-actual');
            P.nodoActual = el('p', 'lm-nota lm-actual-linea', textoDescripcionActual(P.chars, P.origen, P.manuales));
            actual.appendChild(P.nodoActual);
            verActual = boton('Ver la descripción actual', 'lm-btn-secundario lm-ver-actual', function () { verDescripcionActual(mia); });
            actual.appendChild(verActual);
            P.nodoTextoActual = el('pre', 'lm-actual-texto');        // texto plano, solo lectura; nunca va a un almacenamiento
            P.nodoTextoActual.hidden = true;
            actual.appendChild(P.nodoTextoActual);
            nodos.push(actual);
            const l = el('label', 'lm-rotulo-casilla');
            l.setAttribute('for', 'lmReemplazar');
            l.appendChild(reemplazar);
            l.appendChild(el('span', 'lm-texto-casilla', 'Reemplazar la descripción actual'));
            nodos.push(l);
        }
        const avisoGuardar = el('p', 'lm-aviso lm-aviso-guardar');
        avisoGuardar.setAttribute('role', 'alert');
        avisoGuardar.hidden = true;
        nodos.push(avisoGuardar);
        const guardar = boton('Guardar como descripción del proyecto', 'lm-btn-primario lm-guardar-desc', function () { guardarDescripcion(mia); });
        const fila = el('div', 'lm-fila');
        fila.appendChild(guardar);
        nodos.push(fila);
        caja.replaceChildren.apply(caja, nodos);
        caja.hidden = false;
        P.ui = { area: area, contador: contador, reemplazar: reemplazar, guardar: guardar, aviso: avisoGuardar };
        area.addEventListener('input', function () { refrescarGuardar(mia); });
        reemplazar.addEventListener('change', function () { refrescarGuardar(mia); });
        refrescarGuardar(mia);
        enfocar(area);
    }

    /** Pide la descripción vigente y la muestra como texto. La huella que se manda al aceptar pasa a ser la de lo que se vio acá. */
    async function verDescripcionActual(mia) {
        const P = mia.prop;
        if (!P || !P.nodoTextoActual || P.viendoActual) return;
        P.viendoActual = true;
        const r = await pedir(mia.pid, 'GET', '/descripcion');
        if (S !== mia || mia.prop !== P) return;
        P.viendoActual = false;
        if (!esOk(r)) { P.ui.aviso.textContent = 'No se pudo leer la descripción actual. ' + mensajeLector(estadoDe(r), datosDe(r)); P.ui.aviso.hidden = false; return; }
        const d = r.data;
        P.sha = typeof d.sha256 === 'string' ? d.sha256 : null;
        P.chars = typeof d.chars === 'number' ? d.chars : 0;
        P.origen = d.origen || null;
        P.hayDescripcion = typeof d.descripcion === 'string' && d.descripcion.length > 0;
        P.nodoActual.textContent = textoDescripcionActual(P.chars, P.origen, P.manuales);
        P.nodoTextoActual.textContent = P.hayDescripcion ? d.descripcion : '(El proyecto ya no tiene descripción.)';
        P.nodoTextoActual.hidden = false;
        P.ui.aviso.hidden = true;
        refrescarGuardar(mia);
    }

    /** Con el aceptar en vuelo no se puede volver ni cerrar: el resultado se atiende siempre. */
    function bloquearSalida(mia, valor) {
        mia.bloqueado = valor;
        if (!mia.cuerpo) return;
        const cerrarBtn = mia.dialogo.querySelector('.lm-cerrar'), volver = mia.cuerpo.querySelector('.lm-volver-prop');
        if (cerrarBtn) cerrarBtn.disabled = valor;
        if (volver) volver.disabled = valor;
    }

    async function guardarDescripcion(mia) {
        const P = mia.prop;
        if (!P || !P.ui || P.ocupado || P.ui.guardar.disabled) return;
        const ids = P.afirmaciones.filter(function (a) { return P.marcadas.has(a.id); }).map(function (a) { return a.id; });
        P.ocupado = true;
        bloquearSalida(mia, true);
        P.ui.aviso.hidden = true;
        refrescarGuardar(mia);
        const cuerpo = cuerpoAceptar(ids, P.ui.area.value, P.sha, P.hayDescripcion && P.ui.reemplazar.checked);
        const r = await pedir(mia.pid, 'POST', '/lector/lecturas/' + encodeURIComponent(P.lectura.id) + '/aceptar-descripcion', cuerpo, TOPE_REDUCCION_MS);
        P.ocupado = false;
        bloquearSalida(mia, false);
        if (esOk(r)) {
            // Aviso y refresco del panel siempre, aunque la vista ya no sea la misma.
            notificar('La descripción quedó guardada en el proyecto.' + (r.data.auditoria_pendiente === true ? ' ' + AVISO_AUDITORIA_PENDIENTE : ''), 'success');
            if (window.AgentsPanel && typeof window.AgentsPanel.refresh === 'function') {
                try { await window.AgentsPanel.refresh(); } catch (e) { /* el panel se pone al día en el próximo refresco */ }
            }
            if (S === mia) cerrar('[data-agente="clasificador-gamp"] .ap-bloque-cab');
            return;
        }
        if (S !== mia || mia.prop !== P) return;
        P.ui.aviso.textContent = mensajePropuesta(estadoDe(r), datosDe(r), 'aceptar');
        P.ui.aviso.hidden = false;
        refrescarGuardar(mia);
    }

    window.LectorManual = { abrir: abrir };
})();
