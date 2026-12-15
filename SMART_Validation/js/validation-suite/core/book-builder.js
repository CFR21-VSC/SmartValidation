/* ====================================================================
   VALIDATION SUITE — BOOK BUILDER
   Compila los documentos del paquete en un único PDF tipo libro, con el
   mismo formato (tema VS.tema) que los documentos sueltos:

     - Tapa en azul sólido (identidad DRP): sistema, código del proyecto, tomo y fecha.
     - Página 2: control de cambios y aprobaciones DEL LIBRO, dictamen por
       protocolo (el que confirmó el administrador) y personal. Solo con datos reales.
     - Prefacio (según lo que contiene ese PDF), glosario, marco regulatorio.
     - Tabla de contenidos (bloques y sus documentos) e índice maestro navegables, registro de firmas.
     - Tomo I (documentos del ciclo) y Tomo II (anexos de ejecución), agrupados en
       BLOQUES del proceso: cada bloque abre con una carátula en azul sólido que lista
       sus documentos; cada documento abre con SU propia portada.
     - Encabezado y pie del tema; el pie lleva el código y la versión del
       documento de esa página y "Página X de N" continua.

   Uso:
     VS.bookBuilder.generate(packageDocs, opts)
       → llama a pdfMake.createPdf(...) y descarga el PDF.
   ==================================================================== */

(function (global) {
    'use strict';

    const VS = global.ValidationSuite = global.ValidationSuite || {};
    const T = VS && VS.tema;   // estilos: core/tema-documentos.js
    VS.bookBuilder = VS.bookBuilder || {};

    // ====================================================================
    // ORDEN CANÓNICO DEL PAQUETE (fase del ciclo)
    //
    // PHASE_ORDER = Tomo I (el ciclo narrativo, sin AEX).
    // AEX_TYPES   = Tomo II (anexos de ejecución con evidencias capturadas).
    //
    // Esta separación refleja la estructura real de auditoría: el ciclo
    // cuenta la historia (HLRA→...→VSR), y los AEX son evidencia adjunta
    // que respalda lo contado.
    // ====================================================================
    const PHASE_ORDER = [
        'LIBRO_FIRMAS',
        'HLRA', 'VP', 'URS', 'FRS', 'DS',
        'RA', 'IRA', 'RRM', 'MTR',
        'PIQ', 'IIQ', 'RIQ',
        'POQ', 'IOQ', 'NCR', 'ROQ',
        'PPQ', 'IPQ', 'RPQ',
        // Validacion de planillas de calculo (evaluacion de riesgo, protocolo e informe): antes del reporte maestro de cierre.
        'EVRA', 'EVPROT', 'EVIR',
        'VSR'
    ];
    const AEX_TYPES = ['AEX'];

    const PHASE_LABELS = {
        // Va primero en PHASE_ORDER -- conformidad legal de firma electrónica antes de
        // entrar al ciclo documental (pedido del usuario 2026-09-20). Insertado por
        // get_book_package (book.py) solo cuando hay al menos una firma real en el
        // proyecto -- ver wrap_signature_book_as_document.
        'LIBRO_FIRMAS': 'Libro de Firmas',
        'HLRA': 'Análisis de Riesgo de Alto Nivel',
        'VP': 'Plan de Validación',
        'URS': 'User Requirements Specification',
        'FRS': 'Functional Requirements Specification',
        'DS': 'Design Specification',
        'RA': 'Risk Assessment Funcional',
        'IRA': 'Infrastructure Risk Assessment',
        'RRM': 'Risk Reduction Matrix',
        'MTR': 'Matriz de Trazabilidad',
        'PIQ': 'Protocolo de Calificación de Instalación',
        'IIQ': 'Informe de Calificación de Instalación',
        'RIQ': 'Reporte de Liberación IQ',
        'POQ': 'Protocolo de Calificación Operacional',
        'IOQ': 'Informe de Calificación Operacional',
        'NCR': 'Reporte de No Conformidades y CAPA',
        'ROQ': 'Reporte de Liberación OQ',
        'PPQ': 'Protocolo de Calificación de Desempeño',
        'IPQ': 'Informe de Calificación de Desempeño',
        'RPQ': 'Reporte de Liberación PQ',
        'AEX': 'Anexo de Ejecución (Evidencias)',
        'EVRA': 'Evaluación de Riesgo de Planilla de Cálculo',
        'EVPROT': 'Protocolo de Validación de Planilla de Cálculo',
        'EVIR': 'Informe de Validación de Planilla de Cálculo',
        'VSR': 'Reporte Maestro de Validación'
    };

    // ====================================================================
    // HELPERS — extracción de info de cada doc
    // ====================================================================

    // El libro nunca imprime «No informado»: un dato que falta se omite; solo en una celda de tabla que no puede quedar vacía va un guion.
    const SIN_DATO = '—';

    function getDocCode(doc) {
        return (doc.data && doc.data.document && doc.data.document.code) || doc.code || doc.type;
    }
    // Version del documento tal como la declara; sin dato: ''. Quien la muestra decide como decir que falta.
    function getDocVersionReal(doc) {
        if (doc.type === 'LIBRO_FIRMAS') return '';      // el Libro de Firmas es un registro que se genera: no tiene version
        return String((doc.data && doc.data.document && doc.data.document.version) || doc.version || '').trim();
    }
    function getDocVersion(doc) {
        return getDocVersionReal(doc) || SIN_DATO;
    }
    function getDocTitle(doc) {
        const t = doc.data && doc.data.document;
        return (t && t.titleEs) || (t && t.headerTitle) || doc.title || doc.type;
    }

    // Fecha en dd/mm/aaaa a partir de un instante en segundos (los selladores del servidor) o de milisegundos.
    function fechaCorta(ms) {
        try { return new Date(ms).toLocaleDateString('es-AR', { day: '2-digit', month: '2-digit', year: 'numeric' }); } catch (e) { return ''; }
    }
    function fechaHoraCorta(ms) {
        try {
            const d = new Date(ms);
            return fechaCorta(ms) + ' ' + d.toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', hour12: false });
        } catch (e) { return ''; }
    }
    // Instante (ms) de una fecha que puede venir como segundos epoch, milisegundos, ISO o dd/mm/aaaa; null si no se entiende.
    function fechaAMs(v) {
        if (v == null || v === '') return null;
        if (typeof v === 'number' || /^\d{9,13}$/.test(String(v))) {
            const n = Number(v);
            if (!isFinite(n) || n <= 0) return null;
            return n < 100000000000 ? n * 1000 : n;
        }
        const t = String(v).trim();
        let mm = /^(\d{1,2})\/(\d{1,2})\/(\d{4})/.exec(t);
        if (mm) return new Date(+mm[3], +mm[2] - 1, +mm[1], 12).getTime();
        if (/^\d{4}-\d{2}-\d{2}/.test(t)) { const d = Date.parse(t.length === 10 ? t + 'T12:00:00' : t); return isNaN(d) ? null : d; }
        const tb = VS.templateBase;
        const corta = tb && tb.formatDateShort ? tb.formatDateShort(t) : '';
        mm = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(corta);
        return mm ? new Date(+mm[3], +mm[2] - 1, +mm[1], 12).getTime() : null;
    }
    // Texto de una fecha del documento, como esta escrita (no se inventa un dia que el documento no tiene): "Febrero 2026" queda asi.
    function fechaComoEscrita(v) {
        if (v == null || String(v).trim() === '') return '';
        if (typeof v === 'number') { const ms = fechaAMs(v); return ms ? fechaCorta(ms) : ''; }
        const t = String(v).trim();
        if (/^\d{4}-\d{2}-\d{2}/.test(t)) { const ms = fechaAMs(t); return ms ? fechaCorta(ms) : t; }
        return t;
    }

    // Hora de Argentina (UTC-3, sin horario de verano) a partir de un instante en ms: lo que informa la Suite de Firmas
    // se guarda en UTC y el libro lo muestra siempre en hora de Argentina, con la zona dicha una vez (no depende de la zona
    // del navegador). Es aritmetica pura: no necesita base de zonas.
    const ZONA_AR_TEXTO = 'hora de Argentina, UTC−3';
    function partesAR(ms) {
        const d = new Date(ms - 3 * 3600000);
        const p2 = (n) => String(n).padStart(2, '0');
        return { dia: p2(d.getUTCDate()) + '/' + p2(d.getUTCMonth() + 1) + '/' + d.getUTCFullYear(), hora: p2(d.getUTCHours()) + ':' + p2(d.getUTCMinutes()) };
    }
    function fechaAR(ms) { return partesAR(ms).dia; }
    function fechaHoraAR(ms, conZona) {
        const p = partesAR(ms);
        return p.dia + ' ' + p.hora + (conZona ? ' (' + ZONA_AR_TEXTO + ')' : '');
    }

    // Firmas vigentes de un documento (lo que el libro puede afirmar): los firmantes SELLADOS que trae el documento
    // (_sealedSigners, de la Suite de Firmas), los que Firmas informo para el libro (info.entries, ver book-preview.js) y los
    // de la seccion 'firmas-horizontales' (revision y aprobacion).
    // Cada una: { rol, nombre, fase: 'revision'|'aprobacion', ms (instante o null), fechaTxt, huella, sellada }.
    // `libro` (opcional): secciones 'libro-firmas-documento' del capitulo Libro de Firmas, por tipo de documento (ver fuentesLibroFirmas):
    // asi el indice y el registro toman la firma del MISMO origen que ese capitulo y no dicen «Sin aprobar» de un documento que alli figura firmado.
    function firmasDelDocumento(doc, info, libro) {
        const data = (doc && doc.data) || {};
        const filas = [];
        const vistos = new Set();
        const clave = (f) => f.fase + '|' + String(f.nombre || '').trim().toLowerCase();
        const agregar = (f) => { const k = clave(f); if (!f.nombre || vistos.has(k)) return; vistos.add(k); filas.push(f); };
        const informadas = (info && info.consultado && Array.isArray(info.entries))
            ? info.entries.filter(e => e && String(e.doc_type || '').toUpperCase() === String((doc && doc.type) || '').toUpperCase())
            : [];
        (Array.isArray(data._sealedSigners) ? data._sealedSigners : []).concat(informadas).filter(Boolean).forEach(f => {
            const ms = fechaAMs(f.signed_at);
            agregar({
                rol: f.role_label || '', nombre: f.display_name || f.username || '',
                fase: (f.phase || 'review') === 'approval' ? 'aprobacion' : 'revision',
                ms: ms, fechaTxt: ms ? fechaHoraAR(ms) : '', huella: f.audit_hash || f.json_hash || '', sellada: true
            });
        });
        const delLibro = (libro && doc && libro[String(doc.type || '').toUpperCase()]) || [];
        (Array.isArray(data.secciones) ? data.secciones : []).filter(s => s && s.tipo === 'firmas-horizontales').concat(delLibro).forEach(sec => {
            const huella = sec.sellado ? (sec.pdfHash || sec.jsonHash || '') : '';
            [['revision', sec.firmasRevision], ['aprobacion', sec.firmasAprobacion]].forEach(par => {
                (Array.isArray(par[1]) ? par[1] : []).filter(Boolean).forEach(f => {
                    const ms = fechaAMs(f.fecha);
                    // Firmas ya manda «dd/mm/aaaa hh:mm (hora de Argentina, UTC-3)»: se conserva la hora, la zona va dicha aparte.
                    const conHora = /^\d{2}\/\d{2}\/\d{4} \d{2}:\d{2}/.exec(String(f.fecha || ''));
                    agregar({ rol: f.rol || '', nombre: f.nombre || '', fase: par[0], ms: ms, fechaTxt: conHora ? conHora[0] : (ms ? fechaCorta(ms) : fechaComoEscrita(f.fecha)), huella: huella, sellada: !!sec.sellado });
                });
            });
        });
        return filas;
    }
    // Secciones de firmas por documento que trae el capitulo Libro de Firmas del paquete: { 'NCR': [seccion], ... }.
    function fuentesLibroFirmas(docs) {
        const out = {};
        (docs || []).filter(d => d && d.type === 'LIBRO_FIRMAS').forEach(d => {
            ((d.data && d.data.secciones) || []).filter(s => s && s.tipo === 'libro-firmas-documento' && s.tipoDocumento).forEach(s => {
                const k = String(s.tipoDocumento).toUpperCase();
                (out[k] = out[k] || []).push(s);
            });
        });
        return out;
    }
    // Firmas de las etapas del NCR (revision de hallazgo, causa, CAPA, cierre): siguen en sus secciones.
    const NCR_ETAPAS = ['ncr-registro-hallazgos', 'ncr-analisis-causa', 'ncr-plan-capa', 'ncr-cierre-aprobacion'];
    function firmasEtapasNcr(doc) {
        const data = (doc && doc.data) || {};
        const out = [];
        if (doc.type !== 'NCR') return out;
        NCR_ETAPAS.forEach(t => {
            const sec = (data.secciones || []).find(s => s && s.tipo === t);
            if (sec && Array.isArray(sec.firmas)) {
                sec.firmas.forEach(f => {
                    if (f && f.nombre && f.fecha) out.push({ etapa: t.replace('ncr-', ''), rol: f.rol || '', nombre: f.nombre, fechaTxt: fechaComoEscrita(f.fecha), huella: f._signatureHashRef || '' });
                });
            }
        });
        return out;
    }

    // Creacion: el primer registro del control de cambios o la fecha de emision del documento. Nunca la fecha en que el
    // documento se cargo en el navegador (no es dato del documento).
    function getDocCreationDate(doc) {
        const cc = doc.data && doc.data.controlCambios;
        if (Array.isArray(cc) && cc.length > 0 && cc[0] && cc[0].fecha) return fechaComoEscrita(cc[0].fecha) || SIN_DATO;
        const emision = doc.data && doc.data.document && doc.data.document.issueDate;
        return fechaComoEscrita(emision) || SIN_DATO;
    }
    // Aprobacion: la fecha MAS RECIENTE de las firmas selladas de aprobacion; sin ellas, "Sin aprobar".
    function getDocApprovalDate(doc, info, libro) {
        const aprob = firmasDelDocumento(doc, info, libro).filter(f => f.fase === 'aprobacion' && f.sellada);
        if (aprob.length === 0) return 'Sin aprobar';
        const conFecha = aprob.filter(f => f.ms);
        if (conFecha.length === 0) return aprob[aprob.length - 1].fechaTxt || SIN_DATO;
        const ultima = conFecha.reduce((a, b) => (b.ms > a.ms ? b : a));
        return fechaAR(ultima.ms);
    }

    // ====================================================================
    // DICTAMEN DEL LIBRO
    //
    // El libro NO decide un veredicto: muestra los dictamenes que el administrador confirmo por protocolo (los guarda el
    // servidor). `d` (opts.dictamenes) = { consultado: bool, protocolos: [{ rotulo, estado, etiqueta, por, cuando }] }, con
    // estado 'vigente' = confirmado sobre los resultados actuales y cuando = segundos epoch. Sin dato (la Suite de Firmas,
    // o el servidor no responde) = "no disponible", nunca un veredicto.
    // ====================================================================
    function resumirDictamenes(d) {
        const vacio = { estado: 'no_disponible', filas: [], pendientes: [], texto: 'Dictamen no disponible' };
        if (!d || d.consultado !== true || !Array.isArray(d.protocolos)) return vacio;
        if (d.protocolos.length === 0) return { estado: 'sin_protocolos', filas: [], pendientes: [], texto: 'Sin protocolos con pruebas en el proyecto' };
        const confirmados = d.protocolos.filter(p => p && p.estado === 'vigente' && p.etiqueta);
        const pendientes = d.protocolos.filter(p => !(p && p.estado === 'vigente' && p.etiqueta)).map(p => (p && p.rotulo) || SIN_DATO);
        const filas = confirmados.map(p => {
            const ms = fechaAMs(p.cuando);
            return { protocolo: p.rotulo || SIN_DATO, dictamen: p.etiqueta, por: p.por || SIN_DATO, cuando: ms ? fechaHoraCorta(ms) : SIN_DATO };
        });
        if (pendientes.length > 0) return { estado: 'pendiente', filas: filas, pendientes: pendientes, texto: 'Dictamen pendiente de confirmación' };
        const iguales = filas.every(f => f.dictamen === filas[0].dictamen);
        const n = filas.length;
        const texto = iguales
            ? filas[0].dictamen + ' (confirmado por el administrador en ' + (n === 1 ? 'el protocolo' : 'los ' + n + ' protocolos') + ')'
            : 'Confirmado por el administrador en los ' + n + ' protocolos (ver «Dictamen por protocolo»)';
        return { estado: 'confirmado', filas: filas, pendientes: [], texto: texto };
    }

    // Seccion "Dictamen por protocolo": tabla con lo confirmado y una nota de lo que falta o de por que no hay dictamen.
    function buildDictamenBlock(opts) {
        const tb = VS.templateBase;
        const C = tb.VS_COLORS;
        const r = resumirDictamenes(opts && opts.dictamenes);
        // Sin dictamenes consultados (la Suite de Firmas) la seccion no se imprime: no hay nada que mostrar.
        if (r.estado === 'no_disponible') return [];
        const out = [];
        out.push(...tb.sectionTitle('DICTAMEN POR PROTOCOLO', { marginTop: 14 }));
        if (r.filas.length > 0) {
            const med = T.tabla(4);
            const body = [[tb.vsTh('Protocolo'), tb.vsTh('Dictamen'), tb.vsTh('Confirmado por'), tb.vsTh('Cuándo')]];
            r.filas.forEach(f => {
                body.push([
                    tb.vsTd(f.protocolo, { bold: true, color: C.primary }),
                    tb.vsTd(f.dictamen, Object.assign({ bold: true }, T.estado(f.dictamen) || {})),
                    tb.vsTd(f.por),
                    tb.vsTd(f.cuando)
                ]);
            });
            out.push({
                table: { widths: tb.vsScaleWidths([130, 110, 100, 70], med.padTotal), body: body, dontBreakRows: true, headerRows: 1 },
                layout: T.layout(med.layout),
                margin: [0, 0, 0, 6]
            });
        }
        const nota = r.estado === 'pendiente'
            ? 'Dictamen pendiente de confirmación por el administrador en: ' + r.pendientes.join(', ') + '.'
            : r.estado === 'sin_protocolos'
                ? 'El proyecto no tiene protocolos con pruebas: no hay dictamen para mostrar.'
                : 'Cada dictamen lo confirmó el administrador sobre los resultados actuales de las pruebas; el libro no agrega un veredicto propio.';
        out.push({ text: nota, fontSize: T.tamano.cuerpo, italics: true, color: C.textSoft, alignment: 'justify', margin: [0, 0, 0, 8] });
        return out;
    }

    // El registro de firmas es el de «etapas NCR» solo cuando el capitulo Libro de Firmas lo armo la Suite de Firmas (la
    // cubre entera). Si lo armo el gestor con lo que Firmas informa (opts.firmasInformadas), el registro es el maestro.
    function registroSoloNcr(docs, opts) {
        return docs.some(d => d.type === 'LIBRO_FIRMAS') && !(opts && opts.firmasInformadas);
    }
    // El registro se imprime salvo cuando solo podria listar las firmas de etapa NCR y no hay ninguna: las firmas de revision y
    // aprobacion de cada documento (el NCR incluido) estan en el capitulo Libro de Firmas, y una seccion que dijera «sin firmas» junto
    // a un NCR firmado se lee como si no estuviera firmado.
    function hayRegistroDeFirmas(docs, opts) {
        if (!registroSoloNcr(docs, opts)) return true;
        return docs.some(d => d.type !== 'LIBRO_FIRMAS' && firmasEtapasNcr(d).length > 0);
    }

    // Fecha LOCAL aaaa-mm-dd (toISOString da la de hora universal: de noche en Argentina ya es "manana"). No depende de aex-custodia,
    // que la Suite de Firmas no carga.
    function fechaLocalISO(d) {
        const p2 = (n) => String(n).padStart(2, '0');
        return d.getFullYear() + '-' + p2(d.getMonth() + 1) + '-' + p2(d.getDate());
    }

    function sortPackageDocs(packageDocs) {
        // Devuelve { tomo1, tomo2 }. tomo1 = docs del ciclo en orden canónico,
        // tomo2 = AEX en orden de aparición (sin sort específico, suelen ser 1-2).
        const filtered = (packageDocs || []).filter(d => d.type !== 'PEOPLE');
        const tomo1 = filtered
            .filter(d => PHASE_ORDER.indexOf(d.type) >= 0)
            .sort((a, b) => PHASE_ORDER.indexOf(a.type) - PHASE_ORDER.indexOf(b.type));
        const tomo2 = filtered
            .filter(d => AEX_TYPES.indexOf(d.type) >= 0);
        // Docs de tipo no reconocido (rare): los anexamos a tomo1 al final
        const otros = filtered.filter(d =>
            PHASE_ORDER.indexOf(d.type) < 0 && AEX_TYPES.indexOf(d.type) < 0
        );
        otros.forEach(d => tomo1.push(d));
        return { tomo1, tomo2 };
    }

    // Titulo de una seccion preliminar con un id: pdfMake solo avisa la pagina (pageBreakBefore) de los nodos con id
    // que estan al nivel superior del contenido, asi que se devuelve una lista para expandir (...) en el contenido.
    function tituloPreliminar(texto, id) {
        const t = VS.templateBase.sectionTitle(texto);
        const arr = Array.isArray(t) ? t : [t];
        if (arr[0]) arr[0].id = id;
        return arr;
    }

    // ====================================================================
    // PORTADA DEL LIBRO
    //
    // Los MISMOS bloques que la portada de un documento (T.portadaBloques, del tema): logo, organizacion emisora, subtitulo
    // entre filetes, titulo ES y EN, banda marina con el sistema y tabla de datos. Si el proyecto tiene una marca de cliente /
    // partner, sale a la par de la de DRP (dos logos y dos nombres), igual que en los documentos.
    // Campos opcionales de la portada (opts): coverCliente, coverVersion, coverFechaCierre, coverResponsable, coverLogoDataUrl,
    // periodoCiclo. Lo que no se informa no se imprime.
    // ====================================================================
    // Marca del cliente / partner: la del proyecto (estampada en cada documento como _partnerBranding) o, si no hay, el logo
    // que se cargo a mano en el formulario de la portada.
    function brandingDelPaquete(docs, opts) {
        const d = (docs || []).find(x => x && x.data && x.data._partnerBranding && x.data._partnerBranding.logo);
        if (d) return d.data._partnerBranding;
        if (opts.coverLogoDataUrl) return { logo: opts.coverLogoDataUrl, name: opts.coverCliente || '' };
        return null;
    }
    // Marca blanca: ningun logo (ni el de DRP ni el del cliente); solo un nombre en texto, que puede estar vacio. Se activa con
    // opts.marcaBlanca === true (+ opts.marcaBlancaNombre), con opts.proyecto.marcaBlanca (+ marcaBlancaNombre; asi lo entrega Firmas) o
    // porque un documento del paquete la trae (data._marcaBlanca o _partnerBranding.marcaBlanca; asi la entrega el gestor).
    function marcaBlancaDelLibro(docs, opts) {
        const tb = VS.templateBase, meta = (opts && opts.proyecto) || {};
        if (opts && opts.marcaBlanca === true) return { activa: true, nombre: typeof opts.marcaBlancaNombre === 'string' ? opts.marcaBlancaNombre.trim() : '' };
        if (meta.marcaBlanca === true) return { activa: true, nombre: typeof meta.marcaBlancaNombre === 'string' ? meta.marcaBlancaNombre.trim() : '' };
        for (const d of (docs || [])) {
            const m = tb.marcaBlancaDe(d && d.data);
            if (m.activa) return m;
        }
        return { activa: false, nombre: '' };
    }
    // Como se nombra al sistema de firmas en el texto del PDF: Omega, o una forma neutra en marca blanca (que no nombra productos).
    function nombreFirmas(marcaBlanca, prep) {
        if (marcaBlanca) return ({ de: 'del', a: 'al', por: 'por el', en: 'en el', con: 'con el' }[prep] || 'el') + ' sistema de firmas';
        return (prep ? prep + ' ' : '') + 'Omega';
    }
    function logosDelLibro(branding, marcaBlanca) {
        if (marcaBlanca) return [];
        return branding ? [VS.templateBase.logoPrincipal(), branding.logo] : [VS.templateBase.logoPrincipal()];
    }
    // Que contiene este PDF, en una frase.
    function alcanceDelLibro(tomo1, tomo2) {
        if (tomo1.length > 0 && tomo2.length > 0) return 'Libro completo (Tomo I y Tomo II)';
        if (tomo1.length > 0) return 'Tomo I — Ciclo de validación';
        return 'Tomo II — Anexos de ejecución';
    }

    // Datos de identidad del libro: los del paquete (cada documento trae el suyo; el primero que tiene cada dato) y, si quien arma el
    // libro los conoce (opts.proyecto = { code, systemName, client }: en Firmas, de GET /projects/{id}/book-package), ESOS mandan: son el
    // codigo legible y el nombre del sistema del proyecto. Un dato que no existe queda en '' y no se imprime.
    function paqueteDelLibro(allDocs, opts) {
        const pk = (d) => (d && d.data && d.data.package) || {};
        const primero = (campo) => {
            for (const d of allDocs) { const v = pk(d)[campo]; if (v != null && String(v).trim() !== '') return String(v).trim(); }
            return '';
        };
        const out = {};
        ['code', 'systemName', 'systemSubtitle', 'systemVersion', 'client', 'consultant', 'qmsLabel', 'year', 'packageVersion', 'version']
            .forEach(c => { out[c] = primero(c); });
        const meta = (opts && opts.proyecto) || {};
        ['code', 'systemName', 'client'].forEach(c => { if (meta[c] && String(meta[c]).trim()) out[c] = String(meta[c]).trim(); });
        return out;
    }

    // ====================================================================
    // BLOQUES DEL PROCESO
    //
    // El libro agrupa sus documentos, sin cambiar el orden, en bloques; cada bloque abre con una caratula en azul solido que lista lo
    // que contiene. Un tipo que no figura aca hereda el bloque del documento anterior (o del siguiente si abre el libro). Si un tramo
    // queda encerrado entre dos tramos del mismo bloque (el NCR cae en medio de la calificacion OQ/PQ por el orden del ciclo), se
    // incorpora a ese bloque: asi la calificacion no se parte en dos. Un bloque sin documentos no se imprime.
    // ====================================================================
    const BLOQUES_DEF = [
        { clave: 'firmas', titulo: 'Registro de firmas', descripcion: 'Conformidad de la firma electrónica y firmas de revisión y aprobación de cada documento sellado.', tipos: ['LIBRO_FIRMAS'] },
        { clave: 'planificacion', titulo: 'Planificación y evaluación previa', descripcion: 'Análisis de riesgo de alto nivel y plan de validación: definen el alcance del ciclo.', tipos: ['HLRA', 'VP'] },
        { clave: 'requisitos', titulo: 'Requisitos, diseño y riesgo', descripcion: 'Qué debe hacer el sistema, cómo está diseñado y qué riesgos se evaluaron y controlaron.', tipos: ['URS', 'FRS', 'DS', 'RA', 'IRA', 'RRM', 'MTR'] },
        { clave: 'calificacion', titulo: 'Calificación', descripcion: 'Protocolos, informes y reportes de decisión de las calificaciones de instalación, operacional y de desempeño.', tipos: ['PIQ', 'IIQ', 'RIQ', 'POQ', 'IOQ', 'ROQ', 'PPQ', 'IPQ', 'RPQ', 'EVRA', 'EVPROT', 'EVIR'] },
        { clave: 'cierre', titulo: 'Cierre', descripcion: 'Reporte maestro que cierra la validación y las no conformidades que no declaran el documento del que nacen.', tipos: ['NCR', 'VSR'] },
        { clave: 'anexos', titulo: 'Anexos de ejecución', descripcion: 'Tomo II. Evidencia capturada durante la ejecución de los protocolos.', tipos: ['AEX'] }
    ];
    const BLOQUE_OTROS = { clave: 'otros', titulo: 'Otros documentos', descripcion: 'Documentos del paquete fuera del ciclo estándar.', tipos: [] };

    // Documento del que nace un NCR: lo declara en trazabilidad.recibeDe[0].tipo (IIQ / IOQ / IPQ, DS...; y su codigo, si lo trae).
    // Devuelve su item (el del mismo codigo, o el primero de ese tipo) o null si no declara origen o ese documento no esta en el libro.
    function origenDeNcr(it, items) {
        const traz = it.doc.data && it.doc.data.trazabilidad;
        const r0 = traz && Array.isArray(traz.recibeDe) ? traz.recibeDe[0] : null;
        const tipo = r0 && typeof r0.tipo === 'string' ? r0.tipo.trim().toUpperCase() : '';
        if (!tipo || tipo === 'NCR') return null;
        const delTipo = items.filter(x => x !== it && x.doc.type === tipo);
        if (delTipo.length === 0) return null;
        return (r0.code && delTipo.find(x => getDocCode(x.doc) === r0.code)) || delTipo[0];
    }

    // Devuelve [{ n, id, def, docs: [{ doc, clave: 'doc-3' | 'aex-0' }] }] en el orden del libro.
    // Cada NCR va inmediatamente despues del documento del que nace (varios NCR del mismo origen, en su orden) y dentro del bloque de
    // ese documento; sin origen declarado, o con el origen fuera del libro, queda donde lo deja el orden del ciclo.
    function armarBloques(tomo1, tomo2) {
        const clavePorTipo = {};
        BLOQUES_DEF.forEach(b => b.tipos.forEach(t => { clavePorTipo[t] = b.clave; }));
        const todos = [];
        tomo1.forEach((doc, i) => todos.push({ doc: doc, clave: 'doc-' + i, b: clavePorTipo[doc.type] || null }));
        tomo2.forEach((doc, i) => todos.push({ doc: doc, clave: 'aex-' + i, b: clavePorTipo[doc.type] || 'anexos' }));
        const origenes = new Map();
        todos.forEach(it => { if (it.doc.type === 'NCR') { const o = origenDeNcr(it, todos); if (o && o.doc.type !== 'NCR') origenes.set(it, o); } });
        const items = todos.filter(it => !origenes.has(it));
        let ant = null;
        items.forEach(it => { if (!it.b) it.b = ant; else ant = it.b; });
        let sig = null;
        for (let i = items.length - 1; i >= 0; i--) { if (!items[i].b) items[i].b = sig; else sig = items[i].b; }
        items.forEach(it => { if (!it.b) it.b = 'otros'; });
        origenes.forEach((o, ncr) => {
            ncr.b = o.b;
            let pos = items.indexOf(o) + 1;
            while (pos < items.length && origenes.get(items[pos]) === o) pos++;
            items.splice(pos, 0, ncr);
        });
        // tramos contiguos del mismo bloque
        let tramos = [];
        items.forEach(it => {
            const u = tramos[tramos.length - 1];
            if (u && u.b === it.b) u.items.push(it); else tramos.push({ b: it.b, items: [it] });
        });
        // un tramo encerrado entre dos del mismo bloque se suma a ellos
        let cambio = true;
        while (cambio) {
            cambio = false;
            for (let i = 1; i < tramos.length - 1; i++) {
                if (tramos[i - 1].b === tramos[i + 1].b && tramos[i].b !== tramos[i - 1].b) {
                    tramos.splice(i - 1, 3, { b: tramos[i - 1].b, items: tramos[i - 1].items.concat(tramos[i].items, tramos[i + 1].items) });
                    cambio = true; break;
                }
            }
        }
        return tramos.map((t, k) => ({
            n: k + 1,
            id: 'book-sep-' + (k + 1),
            def: BLOQUES_DEF.find(d => d.clave === t.b) || BLOQUE_OTROS,
            docs: t.items.map(it => ({ doc: it.doc, clave: it.clave }))
        }));
    }
    // Sigla de un documento para listarlo (el capitulo Libro de Firmas no tiene sigla propia: se lista por su titulo).
    function siglaVisible(doc) { return doc.type === 'LIBRO_FIRMAS' ? '' : doc.type; }

    // ====================================================================
    // TAPA DEL LIBRO, CARATULAS DE BLOQUE Y CONTRATAPA
    //
    // Paginas completas en azul oscuro con filete y ultima palabra del titulo en lima, motivo vectorial tenue y franja lima al pie. El
    // fondo (azul, motivo y franja) lo dibuja `background` en cada una de esas paginas (a sangre); aca va solo el texto, que arma el
    // tema (VS.tema.libroTapa / libroCaratula / libroContratapa). Sin encabezado ni pie. En marca blanca no hay ningun logo (ni el de
    // DRP ni el del cliente): solo el nombre en texto, y el motivo es neutro.
    // ====================================================================
    const K = T.caratulaLibro;                 // valores de la tapa, las caratulas y la contratapa (tema-documentos.js)

    // Marca de las paginas azules: la de DRP (vectorial) y la del cliente si existe; en marca blanca, solo el nombre en texto.
    function marcaDePaginas(allDocs, opts, pkg) {
        const mb = marcaBlancaDelLibro(allDocs, opts);
        const branding = mb.activa ? null : brandingDelPaquete(allDocs, opts);
        const cons = String(pkg.consultant || '').trim();
        const i = cons.indexOf(' ');
        return {
            marcaBlanca: mb.activa,
            nombreMarca: mb.nombre,
            consultora: !cons ? null : (i < 0 ? [cons.toUpperCase(), ''] : [cons.slice(0, i).toUpperCase(), cons.slice(i + 1).toUpperCase()]),
            logoCliente: branding && branding.logo ? { logo: branding.logo, nombre: branding.name || '' } : null
        };
    }

    function buildBookCover(allDocs, tomo1, tomo2, opts, ahora, pkg) {
        const dictamen = resumirDictamenes(opts.dictamenes);
        const libroVersion = String(opts.coverVersion || opts.libroVersion || pkg.packageVersion || pkg.version || '').trim();
        const cliente = String(opts.coverCliente || pkg.client || '').trim();
        const sub = [];
        if (pkg.systemSubtitle) sub.push(pkg.systemSubtitle);
        if (pkg.systemVersion) sub.push('Versión ' + pkg.systemVersion);

        // Datos al pie de la tapa: solo los que existen
        const datos = [];
        if (pkg.code) datos.push(['Código del proyecto', pkg.code]);
        if (cliente) datos.push(['Organización', cliente]);
        datos.push(['Contenido', alcanceDelLibro(tomo1, tomo2)]);
        if (opts.coverResponsable) datos.push(['Responsable', opts.coverResponsable]);
        if (opts.periodoCiclo) datos.push(['Período del ciclo', opts.periodoCiclo]);
        if (opts.coverFechaCierre) { const ms = fechaAMs(opts.coverFechaCierre); datos.push(['Fecha de cierre', ms ? fechaCorta(ms) : String(opts.coverFechaCierre)]); }
        if (libroVersion) datos.push(['Versión del paquete', libroVersion]);
        if (dictamen.estado !== 'no_disponible') datos.push(['Dictamen', dictamen.texto]);
        datos.push(['Fecha de compilación', fechaCorta(ahora.getTime())]);
        return T.libroTapa(Object.assign(marcaDePaginas(allDocs, opts, pkg), {
            titulo: 'Libro de\nValidación', sistema: pkg.systemName || '', sistemaSub: sub.join(' — '), datos: datos
        }));
    }

    // Caratula de un bloque: "BLOQUE N", titulo, descripcion y lista de sus documentos (sigla — titulo). La lista se achica o pasa a
    // columnas para no desbordar la pagina (lo resuelve el tema).
    function buildSeparador(bloque, marca) {
        return T.libroCaratula(Object.assign({}, marca, {
            id: bloque.id, etiqueta: 'Bloque ' + bloque.n, titulo: bloque.def.titulo, descripcion: bloque.def.descripcion,
            rotuloLista: 'Documentos de este bloque',
            lista: bloque.docs.map(e => ({ sigla: siglaVisible(e.doc), texto: getDocTitle(e.doc) }))
        }));
    }

    // ====================================================================
    // PAGINA 2 DEL LIBRO — control de cambios y matriz de aprobaciones DEL LIBRO
    //
    // Los mismos bloques que la pagina 2 de un documento (tb.buildControlAndApprovalsPage), con datos reales: quien compilo
    // el libro (el usuario de la sesion, opts.compiladoPor) y cuando. Sin filas inventadas: no hay otros autores ni aprobadores
    // del libro; las firmas de cada documento estan en el propio documento y en el registro de firmas.
    // Debajo van el dictamen por protocolo y, si se informa (opts.personal), el personal: firmantes e involucrados.
    // ====================================================================
    function aplanar(nodos) {
        return nodos.reduce((acc, n) => acc.concat(Array.isArray(n) ? n : [n]), []);
    }

    // Personal del libro: dos grupos distintos. FIRMANTES: salen de las firmas selladas (nombre, rol con el que firmaron y en que
    // documentos, fase revision/aprobacion). INVOLUCRADOS: participaron sin firmar (p. ej. ejecutores de pruebas) y no se presentan
    // como firmantes. Los datos llegan en opts.personal ({ firmantes, involucrados }); sin ellos no se imprime nada (nunca se
    // inventa personal). Un grupo vacio no imprime su tabla; nunca se imprime un correo ni «No informado».
    function buildPersonal(packageDocs, opts) {
        const tb = VS.templateBase;
        const C = tb.VS_COLORS;
        const p = opts && opts.personal;
        if (!p || typeof p !== 'object') return [];
        const limpio = (v) => String(v == null ? '' : v).replace(/\s+/g, ' ').trim();
        const firmantes = (Array.isArray(p.firmantes) ? p.firmantes : []).filter(f => f && limpio(f.nombre));
        const involucrados = (Array.isArray(p.involucrados) ? p.involucrados : []).filter(f => f && limpio(f.nombre));
        if (firmantes.length === 0 && involucrados.length === 0) return [];
        const FASES = { approval: 'aprobación', review: 'revisión' };
        const docsDe = (f) => (Array.isArray(f.documentos) ? f.documentos : [])
            .map(d => limpio(d && d.doc_type) ? limpio(d.doc_type) + ' (' + (FASES[d.fase] || 'revisión') + ')' : '').filter(Boolean).join(', ');
        const out = [];
        if (firmantes.length > 0) {
            const med = T.tabla(4);
            const body = [[tb.vsTh('Nombre'), tb.vsTh('Iniciales', { alignment: 'center' }), tb.vsTh('Rol con el que firmó'), tb.vsTh('Documentos')]];
            firmantes.forEach(f => {
                body.push([
                    tb.vsTd(limpio(f.nombre), { bold: true }),
                    tb.vsTd(limpio(f.iniciales), { alignment: 'center', bold: true, color: C.primary }),
                    tb.vsTd((Array.isArray(f.roles) ? f.roles.map(limpio).filter(Boolean).join(', ') : '') || SIN_DATO, { italics: true }),
                    tb.vsTd(docsDe(f) || SIN_DATO)
                ]);
            });
            out.push(...tb.sectionTitle('FIRMANTES', { marginTop: 14 }));
            out.push({ table: { widths: tb.vsScaleWidths([140, 50, 120, 205], med.padTotal), body: body, headerRows: 1, dontBreakRows: true }, layout: T.layout(med.layout), margin: [0, 0, 0, 8] });
        }
        if (involucrados.length > 0) {
            const med = T.tabla(3);
            const body = [[tb.vsTh('Nombre'), tb.vsTh('Iniciales', { alignment: 'center' }), tb.vsTh('Rol')]];
            involucrados.forEach(f => {
                body.push([
                    tb.vsTd(limpio(f.nombre), { bold: true }),
                    tb.vsTd(limpio(f.iniciales), { alignment: 'center', bold: true, color: C.primary }),
                    tb.vsTd(limpio(f.rol) || SIN_DATO, { italics: true })
                ]);
            });
            out.push(...tb.sectionTitle('INVOLUCRADOS', { marginTop: 14 }));
            out.push({ text: 'Personas que participaron en el proyecto sin firmar (por ejemplo, quienes ejecutaron las pruebas). No son firmantes.', fontSize: T.tamano.cuerpo, italics: true, color: C.textSoft, alignment: 'justify', margin: [0, 0, 0, 6] });
            out.push({ table: { widths: tb.vsScaleWidths([200, 60, 255], med.padTotal), body: body, headerRows: 1, dontBreakRows: true }, layout: T.layout(med.layout), margin: [0, 0, 0, 8] });
        }
        return out;
    }

    function buildLibroControl(allDocs, tomo1, tomo2, opts, ahora, pkg) {
        const tb = VS.templateBase;
        const C = tb.VS_COLORS;
        // Solo datos reales: la version del libro si existe (si no, no hay columna de version), el nombre de quien lo compila si hay
        // sesion (si no, no hay columna de autor ni matriz de aprobaciones).
        const libroVersion = String(opts.coverVersion || opts.libroVersion || pkg.packageVersion || pkg.version || '').trim();
        const quien = String(opts.compiladoPor || '').trim();
        const fecha = fechaCorta(ahora.getTime());
        const descripcion = (libroVersion ? '' : 'Edición del ' + fechaHoraCorta(ahora.getTime()) + '. ') +
            'Compilación del Libro de Validación: ' + alcanceDelLibro(tomo1, tomo2) + ', con ' + allDocs.length + ' documento(s)' +
            (libroVersion ? ', el ' + fechaHoraCorta(ahora.getTime()) : '') + '.';
        const out = [];
        const titulo = tb.sectionTitle('CONTROL DE CAMBIOS');
        const tituloArr = Array.isArray(titulo) ? titulo : [titulo];
        if (tituloArr[0]) tituloArr[0].id = 'book-pre-control';
        out.push(...tituloArr);
        const cab = [], fila = [], anchos = [];
        if (libroVersion) { cab.push(tb.vsTh('Versión')); fila.push(tb.vsTd(libroVersion)); anchos.push(55); }
        cab.push(tb.vsTh('Fecha')); fila.push(tb.vsTd(fecha)); anchos.push(70);
        if (quien) { cab.push(tb.vsTh('Autor')); fila.push(tb.vsTd(quien)); anchos.push(110); }
        cab.push(tb.vsTh('Descripción')); fila.push(tb.vsTd(descripcion)); anchos.push(Math.max(120, 515 - anchos.reduce((a, b) => a + b, 0)));
        out.push({ table: { widths: tb.vsScaleWidths(anchos), body: [cab, fila], dontBreakRows: true, headerRows: 1 }, layout: T.layout('estandar'), margin: [0, 0, 0, 10] });
        if (quien) {
            out.push(...tb.sectionTitle('MATRIZ DE APROBACIONES', { marginTop: 14 }));
            out.push({
                table: { widths: tb.vsScaleWidths([200, 200, 115]), body: [[tb.vsTh('Rol'), tb.vsTh('Nombre'), tb.vsTh('Fecha')], [tb.vsTd('Compilación del libro'), tb.vsTd(quien), tb.vsTd(fecha)]], dontBreakRows: true, headerRows: 1 },
                layout: T.layout('estandar'), margin: [0, 0, 0, 0]
            });
        }
        return [...out, ...buildDictamenBlock(opts), ...buildPersonal(allDocs, opts), { text: '', pageBreak: 'after' }];
    }

    // ====================================================================
    // GLOSARIO — términos GxP usados en el ciclo
    // ====================================================================
    function buildGlosario() {
        const tb = VS.templateBase;
        const C = tb.VS_COLORS;
        const out = [];
        out.push(...tituloPreliminar('GLOSARIO DE TÉRMINOS', 'book-pre-glosario'));
        out.push({
            text: 'Glosario de términos técnicos y siglas utilizadas en el ciclo de validación documentado en este libro. Las definiciones siguen las convenciones de GAMP 5 (Second Edition 2022) y los marcos regulatorios complementarios.',
            fontSize: T.tamano.cuerpo, italics: true, color: C.textSoft, alignment: 'justify', lineHeight: 1.35,
            margin: [0, 0, 0, 12]
        });

        const terminos = [
            ['AEX', 'Anexo de Ejecución — evidencias capturadas durante la ejecución de un protocolo (capturas, fecha y hora, resultado de cada caso).'],
            ['CAPA', 'Corrective and Preventive Action — acción correctiva (resuelve el problema observado) y preventiva (evita que se repita).'],
            ['Categoría GAMP', 'Clasificación del software según GAMP 5 (Cat. 1 infraestructura, 3 estándar configurable, 4 configurable, 5 custom). Define el rigor de validación aplicable.'],
            ['CSA', 'Computer Software Assurance — enfoque FDA 2022 que sustituye CSV. Aplica rigor de validación proporcional al riesgo del software.'],
            ['DS', 'Design Specification — documento técnico que describe cómo se diseña el sistema para cumplir la FRS.'],
            ['EVRA / EVPROT / EVIR', 'Validación de planillas de cálculo: Evaluación de Riesgo, Protocolo de Validación e Informe de Validación de la planilla.'],
            ['FRS', 'Functional Requirements Specification — documento que detalla las funciones específicas que el sistema debe ejecutar para cumplir la URS.'],
            ['GAMP 5', 'Good Automated Manufacturing Practice (Second Edition 2022). Marco de referencia para validación de sistemas computarizados GxP.'],
            ['GxP', 'Conjunto de "Buenas Prácticas" regulatorias (GMP, GLP, GCP, etc.) aplicables al sector farmacéutico.'],
            ['HLRA', 'High Level Risk Assessment — análisis de riesgo inicial que define el alcance y rigor del ciclo de validación.'],
            ['IIQ', 'Informe de Calificación de Instalación — reporte de ejecución del PIQ.'],
            ['IOQ', 'Informe de Calificación Operacional — reporte de ejecución del POQ.'],
            ['IPQ', 'Informe de Calificación de Desempeño — reporte de ejecución del PPQ.'],
            ['IRA', 'Infrastructure Risk Assessment — análisis de riesgo de la infraestructura sobre la que corre el sistema.'],
            ['MTR', 'Matriz de Trazabilidad — vínculos URS ↔ RA ↔ TC ↔ Resultado a lo largo del ciclo.'],
            ['NC', 'No Conformidad — desviación identificada durante la ejecución que requiere análisis y CAPA.'],
            ['NCR', 'Non-Conformance Report — documento que consolida NCs identificadas, análisis de causa raíz y plan CAPA.'],
            ['PIQ / POQ / PPQ', 'Protocolos de Calificación de Instalación / Operacional / Desempeño. Definen los TCs a ejecutar en cada fase.'],
            ['PQ', 'Performance Qualification — fase final del ciclo. Verifica que el sistema opera en producción según lo esperado.'],
            ['RA', 'Risk Assessment funcional — análisis de riesgo de cada función del sistema. Origina los TCs críticos.'],
            ['RIQ / ROQ / RPQ', 'Reportes de Liberación de cada fase (IQ/OQ/PQ). Documento ejecutivo de cierre que un sponsor firma para autorizar el avance.'],
            ['RRM', 'Risk Reduction Matrix — matriz de mitigaciones aplicadas a los riesgos identificados en RA.'],
            ['TC', 'Test Case — caso de prueba con procedimiento, criterio de aceptación y resultado esperado.'],
            ['URS', 'User Requirements Specification — documento que describe los requerimientos del usuario al sistema.'],
            ['Validación', 'Demostración documentada de que el sistema cumple sus requerimientos especificados de forma consistente.'],
            ['VP', 'Validation Plan — plan que describe el alcance, metodología y entregables del ciclo de validación.'],
            ['VSR', 'Validation Summary Report — reporte maestro que consolida el ciclo completo en un solo documento.']
        ];

        const body = [
            [tb.vsTh('Término / Sigla'), tb.vsTh('Definición')]
        ];
        terminos.forEach((t, i) => {
            const bg = T.cebra(i);
            body.push([
                tb.vsTd(t[0], { fillColor: bg, bold: true, color: C.primary, fontSize: T.tamano.cuerpo }),
                tb.vsTd(t[1], { fillColor: bg, fontSize: T.tamano.tabla, lineHeight: 1.3 })
            ]);
        });

        out.push({
            // widths 100 + 305 = 405 (cabe holgado en 455 utiles)
            table: { widths: tb.vsScaleWidths([100, 305]), body, headerRows: 1 },
            layout: tb.vsTableLayout(),
            margin: [0, 0, 0, 18]
        });

        // sin salto de pagina: el marco regulatorio sigue en la misma hoja (el glosario rara vez cierra una pagina completa)
        return out;
    }

    // ====================================================================
    // MARCO REGULATORIO APLICADO
    // ====================================================================
    function buildMarcoRegulatorio(packageDocs) {
        const tb = VS.templateBase;
        const C = tb.VS_COLORS;
        // La categoria GAMP es la del primer documento del paquete que la declara; si ninguno la declara, el recuadro no se imprime.
        const conGamp = packageDocs.find(d => d && d.data && d.data.document && String(d.data.document.gampCategory || '').trim());
        const gampCat = conGamp ? String(conGamp.data.document.gampCategory).trim() : '';
        const out = [];

        out.push(...tituloPreliminar('MARCO REGULATORIO APLICADO', 'book-pre-marco'));

        out.push({
            text: 'El ciclo de validación documentado en este libro se rige por los marcos normativos vigentes en industria farmacéutica regulada. La aplicación es proporcional al riesgo y categoría del sistema, conforme al principio de Computer Software Assurance (FDA CSA 2022).',
            fontSize: T.tamano.cuerpo, alignment: 'justify', lineHeight: 1.4,
            margin: [0, 0, 0, 12]
        });

        // Categorización del sistema
        if (gampCat) out.push({
            table: {
                widths: ['*'],
                body: [[{
                    stack: [
                        { text: 'CATEGORIZACIÓN DEL SISTEMA', fontSize: T.tamano.tabla, bold: true, color: T.color.blanco, characterSpacing: 1, alignment: 'center', margin: [0, 0, 0, 4] },
                        { text: gampCat, fontSize: T.tamano.h1, bold: true, color: T.color.blanco, alignment: 'center' }
                    ],
                    fillColor: C.primary,
                    margin: [14, 10, 14, 10]
                }]]
            },
            layout: 'noBorders',
            margin: [0, 0, 0, 14]
        });

        // Marcos normativos en tabla
        const marcos = [
            {
                code: 'GAMP 5 (Second Edition, 2022)',
                full: 'Good Automated Manufacturing Practice',
                desc: 'Estándar internacional ISPE para validación de sistemas computarizados GxP. Define las categorías, el ciclo en V (URS → DS → Calificación) y el enfoque proporcional al riesgo. Aplicable a las 4 categorías de software (1, 3, 4, 5).'
            },
            {
                code: 'FDA CSA (2022)',
                full: 'Computer Software Assurance for Production and Quality System Software',
                desc: 'Guidance de FDA que reemplaza el enfoque tradicional CSV por una metodología basada en pensamiento crítico (Critical Thinking) y proporcionalidad al riesgo. Habilita test cases reducidos para funciones de bajo impacto.'
            },
            {
                code: 'EU Annex 11 (2011)',
                full: 'Computerised Systems',
                desc: 'Anexo del EU GMP Guide que aplica a sistemas computarizados utilizados en producción farmacéutica europea. Establece principios de validación, auditoría y firma electrónica.'
            },
            {
                code: '21 CFR Part 11',
                full: 'Electronic Records / Electronic Signatures',
                desc: 'Regulación FDA que define los requisitos para registros y firmas electrónicas en industria farmacéutica. Aplica autenticación por PIN, audit trail, no-repudio y trazabilidad criptográfica.'
            },
            {
                code: 'ANMAT 4159/2023',
                full: 'Buenas Prácticas de Validación de Sistemas Computarizados (Argentina)',
                desc: 'Regulación nacional argentina equivalente a EU Annex 11 + 21 CFR Part 11. Aplicable a sistemas computarizados de uso GMP en Argentina.'
            },
            {
                code: 'ICH Q9',
                full: 'Quality Risk Management',
                desc: 'Guía ICH armonizada sobre gestión de riesgos en industria farmacéutica. Aplicada al análisis de causa raíz y CAPA del NCR.'
            }
        ];

        const body = [
            [tb.vsTh('Norma / Guía'), tb.vsTh('Título completo'), tb.vsTh('Aplicación en este ciclo')]
        ];
        marcos.forEach((m, i) => {
            const bg = T.cebra(i);
            body.push([
                tb.vsTd(m.code, { fillColor: bg, bold: true, color: C.primary, fontSize: T.tamano.tabla }),
                tb.vsTd(m.full, { fillColor: bg, italics: true, fontSize: T.tamano.tabla, lineHeight: 1.3 }),
                tb.vsTd(m.desc, { fillColor: bg, fontSize: T.tamano.tabla, lineHeight: 1.3 })
            ]);
        });

        out.push({
            // widths: 110 + 110 + 185 = 405 (cabe holgado)
            table: { widths: tb.vsScaleWidths([110, 110, 185]), body, headerRows: 1 },
            layout: tb.vsTableLayout(),
            margin: [0, 0, 0, 12]
        });

        // Principio de proporcionalidad
        out.push({
            text: 'Principio de proporcionalidad',
            fontSize: T.tamano.sub, bold: true, color: C.primary,
            margin: [0, 4, 0, 6]
        });
        out.push({
            text: 'El rigor de validación aplicado a cada componente del sistema es proporcional al riesgo regulatorio que ese componente supone. Los TCs críticos derivados del Risk Assessment (RA) son ejecutados con evidencia formal; los componentes de bajo riesgo se cubren con verificaciones más livianas conforme al pensamiento crítico CSA. Esta aproximación está reflejada en cada documento del paquete documental incluido en este libro.',
            fontSize: T.tamano.cuerpo, alignment: 'justify', lineHeight: 1.4,
            margin: [0, 0, 0, 8]
        });

        out.push({ text: '', pageBreak: 'after' });
        return out;
    }

    // ====================================================================
    // PREFACIO
    // ====================================================================
    // El prefacio dice lo que contiene ESTE PDF: libro completo (Tomo I y Tomo II), solo el Tomo I (ciclo) o solo el Tomo II (anexos).
    function buildPreface(tomo1, tomo2, opts) {
        opts = opts || {};
        const mbPref = marcaBlancaDelLibro((tomo1 || []).concat(tomo2 || []), opts);
        const tb = VS.templateBase;
        const C = tb.VS_COLORS;
        const hayT1 = tomo1.length > 0, hayT2 = tomo2.length > 0;
        const hasLibroFirmas = tomo1.some(d => d.type === 'LIBRO_FIRMAS');
        const registroBullet = !hayRegistroDeFirmas(tomo1.concat(tomo2), opts) ? null : registroSoloNcr(tomo1, opts)
            ? { text: 'Registro de Firmas — Etapas NCR: firmas por etapa de los reportes de No Conformidad, si los hay.' }
            : { text: 'Registro Maestro de Firmas: matriz consolidada de las firmas electrónicas selladas de los documentos de este PDF.' };
        const libroFirmasBullet = opts.firmasInformadas
            ? { text: 'Libro de Firmas: primer capítulo de la cascada -- las firmas de revisión y aprobación que informa ' + nombreFirmas(mbPref.activa) + ' para cada documento, con fecha y hora en hora de Argentina y huella; si ' + nombreFirmas(mbPref.activa) + ' no estaba disponible, el capítulo lo dice.' }
            : { text: 'Libro de Firmas: primer capítulo de la cascada -- declaración de conformidad de firma electrónica y firmas de cada documento sellado, con hash completo.' };

        let intro, alcance;
        if (hayT1 && hayT2) {
            intro = 'Este Libro de Validación consolida en un único documento navegable la evidencia del ciclo de validación del sistema: el Tomo I (los documentos del ciclo, en orden de fase) y el Tomo II (los anexos de ejecución con la evidencia capturada), más el registro de las firmas electrónicas selladas que los acompañan.';
            alcance = 'Este PDF contiene el libro completo: Tomo I y Tomo II.';
        } else if (hayT1) {
            intro = 'Este PDF contiene el Tomo I del Libro de Validación: los documentos del ciclo de validación del sistema, en orden de fase, más el registro de las firmas electrónicas selladas que los acompañan.';
            alcance = opts.tomo === 1
                ? 'Los anexos de ejecución con la evidencia (Tomo II) no están en este PDF: se emiten por separado.'
                : 'El paquete no incluye anexos de ejecución (Tomo II).';
        } else {
            intro = 'Este PDF contiene el Tomo II del Libro de Validación: los anexos de ejecución con la evidencia capturada durante la ejecución de los protocolos.';
            alcance = 'El ciclo documental (Tomo I) no está en este PDF: se emite por separado.';
        }
        const estructura = [
            { text: 'Tabla de Contenidos: mapa navegable de todas las secciones del libro, con los bloques del proceso y sus documentos, números de página y links directos.' },
            { text: 'Índice Maestro: lista de los documentos de este PDF con código, versión, fechas y fase del ciclo.' }
        ];
        if (registroBullet) estructura.push(registroBullet);
        estructura.push({ text: 'Bloques del proceso: los documentos se agrupan en bloques; cada bloque abre con una carátula en azul que lista los documentos que contiene.' });
        if (hayT1 && hasLibroFirmas) estructura.push(libroFirmasBullet);
        if (hayT1) estructura.push({ text: 'Tomo I — Ciclo de validación: cada documento del paquete, completo y en orden de fase, dentro de su bloque y abriendo con su propia portada.' });
        if (hayT2) estructura.push({ text: 'Tomo II — Anexos de ejecución: cada anexo con su evidencia, abriendo con su propia portada.' });
        return [
            ...tituloPreliminar('PREFACIO', 'book-pre-prefacio'),
            {
                text: intro,
                fontSize: T.tamano.cuerpo, alignment: 'justify', lineHeight: 1.4, margin: [0, 0, 0, 8]
            },
            {
                text: alcance + ' La compilación está diseñada para presentarse ante auditoría regulatoria. El índice permite navegar a la portada de cada documento. La numeración de páginas es continua en todo el PDF. Cada documento conserva su estructura, firmas y decisiones formales originales.',
                fontSize: T.tamano.cuerpo, alignment: 'justify', lineHeight: 1.4, margin: [0, 0, 0, 8]
            },
            {
                text: 'El libro se genera automáticamente desde el paquete documental cargado en ' + (mbPref.activa ? 'el sistema de validación' : 'Alfa') + ', asegurando coherencia entre el contenido individual de cada documento y la consolidación final. Cualquier modificación posterior a documentos del paquete invalida esta compilación y requiere una nueva emisión del libro.',
                fontSize: T.tamano.cuerpo, alignment: 'justify', lineHeight: 1.4, italics: true, color: C.textSoft, margin: [0, 0, 0, 16]
            },
            {
                text: 'Estructura de este PDF:',
                fontSize: T.tamano.sub, bold: true, color: C.primary, margin: [0, 8, 0, 6]
            },
            {
                ol: estructura,
                fontSize: T.tamano.cuerpo, margin: [0, 0, 0, 10]
            },
            { text: '', pageBreak: 'after' }
        ];
    }

    // ====================================================================
    // TABLA DE CONTENIDOS (TOC) CON NÚMEROS DE PÁGINA
    //
    // Genera el TOC del libro. En la 2da pasada del doble render
    // (opts._chapterMap poblado) usa páginas REALES. En la 1ra pasada
    // usa páginas estimadas marcadas con "~".
    //
    // Primer nivel: los bloques del proceso (cada uno con la pagina de su caratula); debajo, sus documentos. Cada entrada es
    // clickeable: linkToPage con la pagina real, o linkToDestination a los anchors 'book-sep-N', 'book-doc-N' y 'book-aex-N'.
    // ====================================================================
    function buildBookTOC(tomo1, tomo2, opts, bloques) {
        opts = opts || {};
        const tb = VS.templateBase;
        const C = tb.VS_COLORS;
        const chapterMap = opts._chapterMap || null;
        const hasRealPages = chapterMap && Object.keys(chapterMap).length > 0;

        // Construir mapa inverso: idx+tomo → pageNumber
        // chapterMap tiene la forma { pageNumber: { idx, tomo, code, ... } }
        const realPageByKey = {};
        const sepPageByN = {};
        Object.keys(opts._sepPages || {}).forEach(pn => { sepPageByN[opts._sepPages[pn]] = parseInt(pn, 10); });
        if (hasRealPages) {
            Object.keys(chapterMap).forEach(pn => {
                const ch = chapterMap[pn];
                const key = (ch.tomo === 2 ? 'aex-' : 'doc-') + ch.idx;
                realPageByKey[key] = parseInt(pn, 10);
            });
        }

        // Estimación de páginas para la 1ra pasada (sin chapterMap).
        // Portada + Prefacio + Glosario + Marco + Índice + Firmas ≈ 10 páginas.
        let estimatedPage = 10;

        function estimateDocPages(doc) {
            const secciones = (doc.data && doc.data.secciones) || [];
            // Cubierta del doc (2 págs) + secciones (1 pág por c/1.5 secciones) + trazabilidad (~1)
            return 2 + Math.max(1, Math.ceil(secciones.length / 1.5)) + 1;
        }

        const content = [];

        // sectionTitle devuelve [textBlock, canvasBlock]. Se spreadan en content
        // para que queden como items top-level (no como columnas), lo que permite
        // que pageBreakBefore capture startPosition correctamente.
        // Al textBlock (primer item, el que tiene más alto y aparece primero en
        // la página) se le agrega id 'book-toc' para detectar la página del TOC.
        const tocTitleBlocks = tb.sectionTitle('TABLA DE CONTENIDOS');
        const tocTitleArr = Array.isArray(tocTitleBlocks) ? tocTitleBlocks : [tocTitleBlocks];
        if (tocTitleArr[0]) tocTitleArr[0].id = 'book-toc';
        tocTitleArr.forEach(b => content.push(b));
        content.push({
            text: hasRealPages
                ? 'Navegación directa a cada sección del libro. Haga click en el título para ir a la sección.'
                : 'Navegación directa a cada sección del libro. Haga click en el título para ir a la sección.',
            fontSize: T.tamano.cuerpo, italics: true, color: C.textSoft, margin: [0, 0, 0, 16]
        });

        // Función que construye una fila del TOC.
        // Usa linkToPage cuando el número de página es exacto (2da pasada del render)
        // porque Chrome/Edge no soportan linkToDestination (named destinations).
        function tocRow(label, title, anchorId, pageNum, isApprox, indent, isBold) {
            const pageText = isApprox
                ? [{ text: '~' + pageNum, bold: true, color: C.primary }]
                : [{ text: String(pageNum), bold: true, color: C.primary }];

            const titleCell = {
                width: '*',
                text: title,
                color: T.color.secundario,
                fontSize: T.tamano.cuerpo,
                bold: isBold,
                decoration: 'underline',
                margin: [0, 2, 8, 2]
            };
            if (!isApprox) {
                titleCell.linkToPage = pageNum;     // funciona en todos los viewers
            } else {
                titleCell.linkToDestination = anchorId; // fallback primera pasada
            }

            return {
                columns: [
                    {
                        width: 28,
                        text: label,
                        fontSize: T.tamano.tabla,
                        bold: isBold,
                        color: C.primary,
                        margin: [indent || 0, 2, 4, 2]
                    },
                    titleCell,
                    {
                        width: 36,
                        text: pageText,
                        alignment: 'right',
                        fontSize: T.tamano.tabla,
                        margin: [0, 2, 0, 2]
                    }
                ],
                margin: [0, 1, 0, 1]
            };
        }

        // Franja de un bloque (nivel superior del indice): "BLOQUE N — titulo" y la pagina de su caratula.
        function bloqueHeader(b, pageNum, isApprox) {
            const link = (isApprox || pageNum == null) ? { linkToDestination: b.id } : { linkToPage: pageNum };
            return {
                table: {
                    widths: ['*', 36],
                    body: [[
                        Object.assign({ text: 'BLOQUE ' + b.n + ' — ' + b.def.titulo.toUpperCase(), fontSize: T.tamano.tabla, bold: true, color: T.color.blanco, fillColor: C.primary, margin: [8, 4, 4, 4] }, link),
                        { text: (isApprox ? '~' : '') + String(pageNum), fontSize: T.tamano.tabla, bold: true, color: T.color.blanco, fillColor: C.primary, alignment: 'right', margin: [0, 4, 8, 4] }
                    ]]
                },
                layout: 'noBorders',
                margin: [0, 10, 0, 4]
            };
        }

        // ── PRELIMINARES ──
        // Siempre están en las primeras páginas pero no tienen anchor propio.
        // Se usan números fijos / estimados de referencia.
        // Paginas reales de cada preliminar (las registra pageBreakBefore en la 1ra pasada); sin ellas, estimadas.
        const pre = opts._prelimPages || {};
        const prelims = [
            { label: '·', title: 'Tapa del libro', page: 1, anchor: null },
            { label: '·', title: 'Control de cambios y aprobaciones del libro', page: pre['book-pre-control'] || 2, anchor: null },
            { label: '·', title: 'Prefacio', page: pre['book-pre-prefacio'] || 3, anchor: null },
            { label: '·', title: 'Glosario de Términos', page: pre['book-pre-glosario'] || 4, anchor: null },
            { label: '·', title: 'Marco Regulatorio Aplicado', page: pre['book-pre-marco'] || 6, anchor: null },
            { label: '·', title: 'Índice Maestro', page: pre['book-pre-indice'] || 8, anchor: null },
            { label: '·', title: registroSoloNcr(tomo1, opts) ? 'Registro de Firmas — Etapas NCR' : 'Registro Maestro de Firmas', page: pre['book-pre-firmas'] || 9, anchor: null, soloSiHayRegistro: true }
        ].filter(p => !p.soloSiHayRegistro || hayRegistroDeFirmas(tomo1.concat(tomo2), opts));

        content.push({
            text: 'SECCIONES PRELIMINARES',
            fontSize: T.tamano.tabla, bold: true, color: C.textSoft,
            characterSpacing: 1, margin: [0, 0, 0, 6]
        });

        prelims.forEach(p => {
            content.push({
                columns: [
                    { width: 28, text: p.label, fontSize: T.tamano.tabla, color: C.textSoft, margin: [0, 1, 4, 1] },
                    { width: '*', text: p.title, fontSize: T.tamano.tabla, color: C.text, margin: [0, 1, 8, 1] },
                    { width: 36, text: String(p.page), fontSize: T.tamano.tabla, color: C.textSoft, alignment: 'right', margin: [0, 1, 0, 1] }
                ],
                margin: [0, 0, 0, 1]
            });
        });

        // Línea divisora
        content.push({
            canvas: [{ type: 'line', x1: 0, y1: 0, x2: T.pagina.anchoUtil, y2: 0, lineWidth: 0.5, lineColor: T.color.lineaPie }],
            margin: [0, 10, 0, 0]
        });

        // ── BLOQUES DEL PROCESO (Tomo I: ciclo; Tomo II: anexos de ejecucion) ──
        let nDoc = 0;
        bloques.forEach(b => {
            const pageSep = sepPageByN[b.n] != null ? sepPageByN[b.n] : estimatedPage;
            const sepAprox = sepPageByN[b.n] == null;
            if (sepAprox) estimatedPage += 1;
            content.push(bloqueHeader(b, pageSep, sepAprox));
            b.docs.forEach(e => {
                const key = e.clave;
                let pageNum, isApprox;
                if (hasRealPages && realPageByKey[key] != null) {
                    pageNum = realPageByKey[key];
                    isApprox = false;
                } else {
                    pageNum = estimatedPage;
                    isApprox = true;
                    estimatedPage += estimateDocPages(e.doc);
                }
                nDoc++;
                const label = key.indexOf('aex-') === 0 ? 'AEX ' + toRoman(parseInt(key.slice(4), 10) + 1) : String(nDoc).padStart(2, '0');
                const sigla = siglaVisible(e.doc);
                content.push(tocRow(label, (sigla ? sigla + ' — ' : '') + getDocTitle(e.doc), 'book-' + key, pageNum, isApprox, 0, false));
            });
        });

        // Sin nota al pie: la tabla debe ocupar EXACTAMENTE lo mismo en las dos pasadas (la 1ra con paginas estimadas, la 2da con las reales);
        // si una pasada pagina distinto, el encabezado, el pie y el fondo azul de cada pagina (que se deciden al crear la pagina, con lo
        // registrado en la 1ra pasada) quedarian corridos.

        content.push({ text: '', pageBreak: 'after' });
        return content;
    }

    // ====================================================================
    // ÍNDICE MAESTRO
    // ====================================================================
    function buildMasterIndex(packageDocs, refDoc, info, libro, marcaBlanca) {
        const tb = VS.templateBase;
        const C = tb.VS_COLORS;
        const out = [];

        out.push(...tituloPreliminar('ÍNDICE MAESTRO', 'book-pre-indice'));
        out.push({
            text: 'Listado completo de los documentos de este PDF con código, versión, fechas y fase del ciclo. Cada código enlaza a la portada de su documento.',
            fontSize: T.tamano.cuerpo, italics: true, color: C.textSoft, margin: [0, 0, 0, 12]
        });

        // Tabla de índice (7 columnas: letra y relleno de las tablas medias del tema)
        const med = T.tabla(7);
        const fs = med.fontSize;
        const body = [[
            tb.vsTh('#', { alignment: 'center', fontSize: fs }),
            tb.vsTh('Fase', { fontSize: fs }),
            tb.vsTh('Código', { fontSize: fs }),
            tb.vsTh('Título', { fontSize: fs }),
            tb.vsTh('Ver', { alignment: 'center', fontSize: fs }),
            tb.vsTh('Creación', { alignment: 'center', fontSize: fs }),
            tb.vsTh('Aprobación', { alignment: 'center', fontSize: fs })
        ]];

        packageDocs.forEach((doc, idx) => {
            const bg = T.cebra(idx);
            // El enlace apunta a un ancla que existe en ESTE pdf (el documento esta en el tomo que se arma) o no hay enlace.
            const ref = refDoc ? refDoc(doc) : null;
            const celdaCodigo = tb.vsTd(getDocCode(doc), { fillColor: bg, fontSize: fs, bold: true });
            if (ref) {
                if (ref.pagina != null) celdaCodigo.linkToPage = ref.pagina; else celdaCodigo.linkToDestination = ref.anchor;
                celdaCodigo.color = T.color.secundario;
                celdaCodigo.decoration = 'underline';
            }
            body.push([
                tb.vsTd(String(idx + 1), { fillColor: bg, alignment: 'center', bold: true, fontSize: fs, color: C.primary }),
                tb.vsTd(doc.type, { fillColor: bg, bold: true, fontSize: fs, color: C.primary }),
                celdaCodigo,
                tb.vsTd(getDocTitle(doc), { fillColor: bg, fontSize: fs, italics: true }),
                tb.vsTd(doc.type === 'LIBRO_FIRMAS' ? '' : getDocVersion(doc), { fillColor: bg, alignment: 'center', fontSize: fs }),   // el Libro de Firmas es un registro generado: sin version
                tb.vsTd(getDocCreationDate(doc), { fillColor: bg, alignment: 'center', fontSize: fs }),
                tb.vsTd(getDocApprovalDate(doc, info, libro), { fillColor: bg, alignment: 'center', fontSize: fs })
            ]);
        });

        out.push({
            table: {
                widths: tb.vsScaleWidths([16, 34, 74, 112, 28, 46, 52], med.padTotal),
                body, headerRows: 1
            },
            layout: T.layout(med.layout),
            margin: [0, 0, 0, 12]
        });

        out.push({
            text: 'Creación: primer registro del control de cambios o fecha de emisión del documento. Aprobación: fecha (hora de Argentina) de la última firma de aprobación sellada; «Sin aprobar» si el documento no tiene firmas de aprobación selladas' + (info && info.consultado === false ? ' entre las que informa ' + nombreFirmas(marcaBlanca) + ' (Firmas no disponibles' + (info.motivo ? ': ' + info.motivo : '') + ').' : '.'),
            fontSize: T.tamano.tabla, italics: true, color: C.textSoft, alignment: 'justify',
            margin: [0, 0, 0, 0]
        });

        out.push({ text: '', pageBreak: 'after' });
        return out;
    }

    // ====================================================================
    // REGISTRO DE FIRMAS (general + NCR, o solo NCR si ya hay capítulo LIBRO_FIRMAS)
    //
    // Ronda 19 (Codex, 2026-09-20 y segunda devolución 2026-09-21): antes esta sección
    // SIEMPRE recolectaba tabla-firmas-final de TODOS los documentos, duplicando (con hash
    // truncado a 10 caracteres) lo que el capítulo LIBRO_FIRMAS nuevo cubre con hash
    // completo -- pero LIBRO_FIRMAS solo lo sintetiza el backend de Firmas
    // (get_book_package). La Suite de Validación (index.html) usa este MISMO book-builder.js
    // vendorizado con su propio global.packageDocs, sin pasar por ese backend -- para ese
    // camino, suprimir tabla-firmas-final sin reemplazo dejaba las firmas generales
    // invisibles en el libro compilado. La supresión ahora es CONDICIONAL: si `packageDocs`
    // ya trae un documento tipo LIBRO_FIRMAS (lo cubre), se listan solo las firmas de etapa
    // NCR (gates internos del proceso NCR, sin cobertura en el Libro de Firmas, decisión
    // explícita del usuario: esas quedan como están); si NO lo trae, se recolecta también
    // tabla-firmas-final como fallback -- mismo comportamiento que antes de Ronda 19 para
    // quien nunca ve ese capítulo.
    // ====================================================================
    function buildMasterSignatureRegistry(packageDocs, opts) {
        const tb = VS.templateBase;
        const C = tb.VS_COLORS;
        const out = [];
        const info = opts && opts.firmasInformadas;                 // { consultado, motivo, entries } o undefined (libro de Firmas)
        const soloNcr = registroSoloNcr(packageDocs, opts);
        const informadas = !!(info && info.consultado);
        const noDisponible = !!(info && !info.consultado);
        if (!hayRegistroDeFirmas(packageDocs, opts)) return out;
        const motivo = (info && info.motivo) || '';
        const motivoTxt = motivo ? ': ' + motivo : '';
        const sinFirmasTxt = noDisponible ? 'Firmas no disponibles' + motivoTxt : (informadas ? 'Sin firmas selladas informadas ' + nombreFirmas(marcaBlancaDelLibro(packageDocs, opts).activa, 'por') : 'Sin firmas registradas');

        out.push(...tituloPreliminar(soloNcr ? 'REGISTRO DE FIRMAS — ETAPAS NCR' : 'REGISTRO MAESTRO DE FIRMAS', 'book-pre-firmas'));
        let intro;
        if (soloNcr) {
            intro = 'Firmas internas de las etapas de los reportes de No Conformidad (registro de hallazgo, análisis de causa, plan CAPA, cierre y aprobación). No son las firmas de revisión y aprobación del documento NCR ni de los demás documentos del ciclo: esas figuran en el capítulo «Libro de Firmas».';
        } else if (informadas) {
            intro = 'Consolidación de las firmas electrónicas selladas que ' + nombreFirmas(marcaBlancaDelLibro(packageDocs, opts).activa) + ' informa para los documentos de este PDF (revisión y aprobación; son las mismas del capítulo «Libro de Firmas») y de las etapas de los reportes de No Conformidad. Cada fila vincula una firma con su documento, firmante, rol, fecha y hora (' + ZONA_AR_TEXTO + ') y el comienzo de la huella SHA-256. Un documento sin firmas informadas figura como «' + sinFirmasTxt + '».';
        } else if (noDisponible) {
            intro = 'Firmas no disponibles' + motivoTxt + '. Se listan solo las firmas que traen los propios documentos, si las hay; que un documento no tenga filas acá no significa que no tenga firmas.';
        } else {
            intro = 'Consolidación de las firmas electrónicas selladas de los documentos de este PDF (revisión y aprobación) y de las etapas de los reportes de No Conformidad. Cada fila vincula una firma con su documento, firmante, rol, fecha y el comienzo de la huella SHA-256 de lo sellado. El documento sin firmas selladas figura como «Sin firmas registradas».';
        }
        out.push({ text: intro, fontSize: T.tamano.cuerpo, alignment: 'justify', italics: true, color: C.textSoft, margin: [0, 0, 0, 12] });

        // Filas: { docCode, rol, nombre, fase, fechaTxt, huella, sinFirmas }
        const filas = [];
        packageDocs.forEach(doc => {
            if (doc.type === 'LIBRO_FIRMAS') return;
            const docCode = getDocCode(doc);
            let aporto = false;
            if (!soloNcr) {
                firmasDelDocumento(doc, info).forEach(f => {
                    aporto = true;
                    filas.push({ docCode: docCode, rol: f.rol, nombre: f.nombre, fase: f.fase === 'aprobacion' ? 'Aprobación' : 'Revisión', fechaTxt: f.fechaTxt, huella: f.huella, sellada: f.sellada });
                });
            }
            firmasEtapasNcr(doc).forEach(f => {
                aporto = true;
                filas.push({ docCode: docCode + ' / ' + f.etapa, rol: f.rol, nombre: f.nombre, fase: 'Etapa NCR', fechaTxt: f.fechaTxt, huella: f.huella, sellada: !!f.huella });
            });
            if (!aporto && !soloNcr) filas.push({ docCode: docCode, sinFirmas: true });
        });
        const firmas = filas.filter(f => !f.sinFirmas);

        if (firmas.length === 0 && (soloNcr || filas.length === 0 || noDisponible)) {
            out.push({
                text: soloNcr
                    ? 'Sin firmas de etapa NCR en este proyecto (no hay documentos NCR, o ninguno tiene firmas de etapa registradas).'
                    : (noDisponible ? 'Firmas no disponibles' + motivoTxt + '. Este registro no puede mostrar firmas; no debe leerse como ausencia de firmas.' : 'Sin firmas registradas.'),
                fontSize: T.tamano.cuerpo, italics: true, color: C.textSoft, alignment: 'center',
                fillColor: T.color.fondoSuave, margin: [0, 12, 0, 12]
            });
            out.push({ text: '', pageBreak: 'after' });
            return out;
        }

        // KPIs arriba
        const personasUnicas = new Set(firmas.map(f => String(f.nombre).trim().toLowerCase())).size;
        const docsConFirmas = new Set(firmas.map(f => f.docCode.split(' / ')[0])).size;
        const docsTotales = packageDocs.filter(d => soloNcr ? d.type === 'NCR' : d.type !== 'LIBRO_FIRMAS').length;
        const conHuella = firmas.filter(f => f.huella).length;

        const kpi = (label, value, color) => ({
            stack: [
                { text: label, fontSize: T.tamano.tabla, color: C.textSoft, alignment: 'center', margin: [0, 4, 0, 2] },
                { text: String(value), fontSize: T.tamano.kpi, bold: true, color, alignment: 'center', margin: [0, 0, 0, 4] }
            ],
            fillColor: T.color.fondoSuave
        });
        out.push({
            table: {
                widths: ['*', '*', '*', '*'],
                body: [[
                    kpi('Total firmas', firmas.length, C.primary),
                    kpi('Documentos con firmas', docsConFirmas + ' de ' + docsTotales, C.primary),
                    kpi('Personas firmantes', personasUnicas, C.primary),
                    kpi('Con huella SHA-256', conHuella, conHuella > 0 ? T.color.ok : T.color.textoTenue)
                ]]
            },
            layout: tb.vsTableLayout(),
            margin: [0, 0, 0, 12]
        });

        // Tabla de firmas (7 columnas)
        const med = T.tabla(7);
        const fs = med.fontSize;
        const body = [[
            tb.vsTh('#', { alignment: 'center', fontSize: fs }),
            tb.vsTh('Documento', { fontSize: fs }),
            tb.vsTh('Rol', { fontSize: fs }),
            tb.vsTh('Nombre', { fontSize: fs }),
            tb.vsTh('Fase', { fontSize: fs }),
            tb.vsTh('Fecha', { alignment: 'center', fontSize: fs }),
            tb.vsTh('Huella SHA-256', { fontSize: fs })
        ]];
        let n = 0;
        filas.forEach((f, idx) => {
            const bg = T.cebra(idx);
            if (f.sinFirmas) {
                body.push([
                    tb.vsTd('·', { fillColor: bg, alignment: 'center', fontSize: fs, color: C.textSoft }),
                    tb.vsTd(f.docCode, { fillColor: bg, fontSize: fs, bold: true }),
                    tb.vsTd(sinFirmasTxt, { fillColor: bg, fontSize: fs, italics: true, color: C.textSoft, colSpan: 5 }),
                    {}, {}, {}, {}
                ]);
                return;
            }
            n++;
            body.push([
                tb.vsTd(String(n), { fillColor: bg, alignment: 'center', bold: true, fontSize: fs, color: C.primary }),
                tb.vsTd(f.docCode, { fillColor: bg, fontSize: fs, bold: true }),
                tb.vsTd(f.rol || SIN_DATO, { fillColor: bg, fontSize: fs }),
                tb.vsTd(f.nombre, { fillColor: bg, fontSize: fs, bold: true }),
                tb.vsTd(f.fase, { fillColor: bg, fontSize: fs }),
                tb.vsTd(f.fechaTxt || SIN_DATO, { fillColor: bg, alignment: 'center', fontSize: fs }),
                tb.vsTd(f.huella ? String(f.huella).substring(0, 12) : (f.sellada ? SIN_DATO : 'Sin sellar'), { fillColor: bg, fontSize: T.tamano.micro, italics: true, color: f.huella ? T.color.ok : C.textSoft })
            ]);
        });

        out.push({
            table: { widths: tb.vsScaleWidths([14, 80, 66, 90, 46, 52, 56], med.padTotal), body, headerRows: 1 },
            layout: T.layout(med.layout),
            margin: [0, 0, 0, 8]
        });

        out.push({
            text: 'Total: ' + firmas.length + ' firma(s) registrada(s) por ' + personasUnicas + ' persona(s) en ' + docsConFirmas + ' documento(s) de ' + docsTotales + '. ' +
                (conHuella > 0 ? conHuella + ' firma(s) con huella SHA-256 del documento sellado (21 CFR Part 11); la huella completa figura en las firmas de cada documento.' : 'Ninguna firma tiene huella de un documento sellado.') + (informadas ? ' Fechas y horas en ' + ZONA_AR_TEXTO + '.' : ''),
            fontSize: T.tamano.tabla, italics: true, color: C.textSoft, alignment: 'justify', margin: [0, 0, 0, 0]
        });

        out.push({ text: '', pageBreak: 'after' });
        return out;
    }

    // Helper: número romano simple (I, II, III, IV, V, ..., X)
    function toRoman(n) {
        const map = ['I','II','III','IV','V','VI','VII','VIII','IX','X','XI','XII','XIII','XIV','XV'];
        return map[n - 1] || String(n);
    }

    // ====================================================================
    // ENTRY POINT — buildDocDefinition
    //
    // Orden del PDF: portada (bloques del tema) · pagina 2 (control de cambios, aprobaciones, dictamen) · prefacio · glosario ·
    // marco regulatorio · tabla de contenidos · indice maestro · registro de firmas · Tomo I (cada documento, abriendo con SU
    // portada) · Tomo II (cada anexo, abriendo con SU portada) · contratapa. Sin hojas divisorias entre documentos.
    // ====================================================================
    function buildDocDefinition(packageDocs, opts) {
        opts = opts || {};
        const tb = VS.templateBase;
        if (!tb) throw new Error('templateBase no esta cargado');

        const sorted = sortPackageDocs(packageDocs);
        // Filtrar tomos según opts.tomo:
        //   undefined o 'completo' → ambos tomos (default)
        //   1 → solo Tomo I (ciclo, sin AEX)
        //   2 → solo Tomo II (solo AEX)
        const tomoMode = opts.tomo || 'completo';
        const tomo1 = (tomoMode === 2) ? [] : sorted.tomo1;
        const tomo2 = (tomoMode === 1) ? [] : sorted.tomo2;
        if (tomo1.length === 0 && tomo2.length === 0) throw new Error('No hay documentos en el paquete para compilar.');
        const allDocs = [...tomo1, ...tomo2];
        const ahora = opts._compiladoEn ? new Date(opts._compiladoEn) : new Date();

        // Header global del libro
        const firstDoc = allDocs[0];
        const pkg = paqueteDelLibro(allDocs, opts);
        const bloques = armarBloques(tomo1, tomo2);
        const branding = brandingDelPaquete(allDocs, opts);
        const mbLibro = marcaBlancaDelLibro(allDocs, opts);
        const marcaBlanca = mbLibro.activa;
        const marca = marcaDePaginas(allDocs, opts, pkg);

        // Contenido completo de un doc (portada + control + firmas selladas + trazabilidad + tipo): el MISMO camino que la
        // exportacion individual (VS.armarContenidoDocumento, en document-renderer.js), asi un documento se ve igual
        // suelto y dentro del Libro. Un documento que falla no frena el Libro: deja un aviso en su lugar.
        function renderDocContent(doc) {
            if (!VS.renderers[doc.type]) {
                return [{
                    text: `[Renderer no registrado para tipo "${doc.type}"]`,
                    color: T.color.error, italics: true, margin: [0, 30, 0, 30]
                }];
            }
            try {
                // Marca blanca: el documento se arma sin ningun logo y con el nombre de la marca blanca (template-base.js lee data._marcaBlanca).
                if (marcaBlanca) doc = Object.assign({}, doc, { data: Object.assign({}, doc.data, { _marcaBlanca: true, _marcaBlancaNombre: mbLibro.nombre }) });
                return VS.armarContenidoDocumento(doc.data, doc.type);
            } catch (e) {
                console.error('[book-builder] error al renderear', doc.type, e);
                return [{
                    text: `[Error al renderear ${doc.type}: ${e.message}]`,
                    color: T.color.error, italics: true, margin: [0, 30, 0, 30]
                }];
            }
        }
        // El ancla del capitulo va en el PRIMER bloque de la portada del documento (pdfMake avisa la pagina de los nodos con id
        // que estan al nivel superior): el indice y la tabla de contenidos enlazan a esa portada.
        function conAncla(nodos, anchorId) {
            if (nodos.length > 0 && nodos[0] && typeof nodos[0] === 'object' && !Array.isArray(nodos[0])) {
                nodos[0].id = anchorId;
                nodos[0].headlineLevel = 1;
                return nodos;
            }
            return [{ id: anchorId, headlineLevel: 1, text: ' ', fontSize: T.tamano.micro }].concat(nodos);
        }

        // Pagina de cada capitulo y de cada seccion preliminar: de la 1ra pasada (opts._*) o, en la 1ra, la que va registrando
        // pageBreakBefore durante el armado.
        const chapterMap = (opts._chapterMap && typeof opts._chapterMap === 'object') ? opts._chapterMap : {};
        let tocPage = opts._tocPage || null;
        let finPage = opts._finPage || null;
        const prelimPages = (opts._prelimPages && typeof opts._prelimPages === 'object') ? opts._prelimPages : {};
        // Paginas de las caratulas de bloque: { numeroDePagina: numeroDeBloque } (las llena pageBreakBefore; la 2da pasada las recibe de la 1ra).
        const sepPages = (opts._sepPages && typeof opts._sepPages === 'object') ? opts._sepPages : {};
        // Pagina de cada ancla (id -> pagina) de ESTE armado, sin restos de la 1ra pasada: de ahi salen los marcadores del PDF.
        const marcas = {};

        const content = [];

        // ─── PRELIMINARES DEL LIBRO ───
        if (!opts._capitulo) {
            // 1) Tapa (azul solido, a sangre por `background`)
            // (los bloques del tema comparten arreglos de margen: se clonan, pdfMake muta los nodos que recibe)
            const clonar = (nodos) => (typeof VS.clonarArbol === 'function' ? VS.clonarArbol(nodos) : nodos);
            content.push(...clonar(buildBookCover(allDocs, tomo1, tomo2, opts, ahora, pkg)));
            // 2) Pagina 2: control de cambios y aprobaciones del libro, dictamen y personal
            content.push(...clonar(buildLibroControl(allDocs, tomo1, tomo2, opts, ahora, pkg)));
            // 3) Prefacio
            content.push(...buildPreface(tomo1, tomo2, opts));
            // 4) Glosario
            content.push(...buildGlosario());
            // 5) Marco regulatorio aplicado
            content.push(...buildMarcoRegulatorio(allDocs));
            // 6) Tabla de contenidos con números de página
            //    En la 1ra pasada (opts._chapterMap vacío) usa páginas estimadas.
            //    En la 2da pasada (opts._chapterMap poblado) usa páginas reales.
            content.push(...buildBookTOC(tomo1, tomo2, Object.assign({}, opts, { _sepPages: sepPages }), bloques));
            // 7) Índice maestro (los documentos de este PDF; cada fila enlaza a un ancla que existe en él: la página real en la 2da pasada)
            const paginaReal = {};
            Object.keys(chapterMap).forEach(pn => {
                const ch = chapterMap[pn];
                paginaReal[(ch.tomo === 2 ? 'aex-' : 'doc-') + ch.idx] = parseInt(pn, 10);
            });
            // El indice maestro lista los documentos en el orden del libro (cada NCR tras el documento del que nace).
            const ordenDelLibro = [].concat(...bloques.map(b => b.docs.map(e => e.doc)));
            const refDoc = (doc) => {
                let i = tomo1.indexOf(doc), clave = null;
                if (i >= 0) clave = 'doc-' + i;
                else { i = tomo2.indexOf(doc); if (i >= 0) clave = 'aex-' + i; }
                return clave ? { anchor: 'book-' + clave, pagina: paginaReal[clave] != null ? paginaReal[clave] : null } : null;
            };
            content.push(...buildMasterIndex(ordenDelLibro, refDoc, opts.firmasInformadas, fuentesLibroFirmas(allDocs), marcaBlanca));
            // 8) Registro maestro de firmas (firmas selladas de los documentos de este PDF)
            content.push(...buildMasterSignatureRegistry(allDocs, opts));
        }

        // ─── BLOQUES: cada uno abre con su caratula azul y sigue con sus documentos (Tomo I: ciclo; Tomo II: anexos) ───
        // opts._capitulo: arma SOLO ese capitulo (para acomodar sus paginas por separado, ver precalcularSaltos).
        // opts._saltos: { 'book-doc-0': { niveles, antes } } saltos de pagina ya resueltos de cada capitulo.
        const nodosCapitulo = (doc, clave) => {
            const nodos = conAncla(renderDocContent(doc), clave);
            if (opts._saltos && opts._saltos[clave]) aplicarSaltos(nodos, opts._saltos[clave]);
            return nodos;
        };
        bloques.forEach(b => {
            if (!opts._capitulo) content.push(...buildSeparador(b, marca));
            b.docs.forEach(e => {
                const clave = 'book-' + e.clave;
                if (opts._capitulo && opts._capitulo !== clave) return;
                content.push(...nodosCapitulo(e.doc, clave));
                content.push({ text: '', pageBreak: 'after' });
            });
        });

        // Modo capitulo: solo el contenido, con la misma hoja y la misma regla de titulos que el libro (sin encabezado ni pie:
        // no cambian el area de contenido). Pasa por la misma sustitucion de glifos que el libro.
        if (opts._capitulo) {
            if (typeof VS.sanitizarGlifos === 'function') VS.sanitizarGlifos(content);
            return {
                pageSize: 'A4', pageOrientation: 'portrait', pageMargins: tb.PAGE_MARGINS, tableLayouts: T.layouts, content: content,
                defaultStyle: { fontSize: T.tamano.cuerpo, color: tb.VS_COLORS.text, lineHeight: 1.3 },
                pageBreakBefore: (nodo, siguientes) => (nodo && nodo.id) ? false : T.pageBreakBefore(nodo || {}, siguientes || [])
            };
        }

        // Contratapa en azul (la pinta `background`). El ultimo doc ya termino con `pageBreak: 'after'`, asi que estamos al
        // inicio de una pagina fresca.
        const dictFin = resumirDictamenes(opts.dictamenes);
        const lineasFin = [];
        if (pkg.systemName) lineasFin.push({ texto: pkg.systemName + (pkg.systemVersion ? ' v' + pkg.systemVersion : ''), tipo: 'sistema' });
        lineasFin.push({ texto: (pkg.code ? 'Proyecto ' + pkg.code + ' · ' : '') + 'Compilado el ' + fechaCorta(ahora.getTime()), tipo: 'suave' });
        if (dictFin.estado !== 'no_disponible') lineasFin.push({ texto: dictFin.texto, tipo: 'fuerte' });
        content.push({ id: 'book-fin', headlineLevel: 1, text: ' ', fontSize: T.tamano.micro });
        content.push(...T.libroContratapa(Object.assign({}, marca, { titulo: 'Fin del libro de\nValidación', lineas: lineasFin })));

        // Las partes propias del Libro (portada, prefacio, glosario, marco, indices) tambien pasan por la sustitucion de
        // glifos que la fuente embebida no cubre (flechas), como los documentos.
        if (typeof VS.sanitizarGlifos === 'function') VS.sanitizarGlifos(content);

        // Fondo: pagina azul (azul a sangre, motivo tenue y franja lima) en la tapa (pagina 1), en cada caratula de bloque y en la
        // contratapa; en el resto de las paginas, sin fondo.
        function esPaginaAzul(pagina) { return pagina === 1 || !!sepPages[pagina] || (!!finPage && pagina === finPage); }
        const fondoLibro = function (pagina, tam) {
            if (!esPaginaAzul(pagina)) return null;
            return T.paginaAzul({
                tam: tam, marcaBlanca: marcaBlanca, izquierda: pkg.code || '',
                derecha: sepPages[pagina] ? 'Documento controlado' : fechaCorta(ahora.getTime())
            });
        };

        function pageBreakBefore(currentNode, followingNodesOnPage) {
            // Los nodos del Libro (con id) solo registran su pagina. El resto sigue la regla del PDF individual
            // (un titulo no queda solo al pie de una pagina): asi un documento se parte igual suelto y en el Libro.
            if (!currentNode || !currentNode.id) return T.pageBreakBefore(currentNode || {}, followingNodesOnPage || []);
            const id = currentNode.id;
            const pn = (currentNode.startPosition && currentNode.startPosition.pageNumber) || null;
            if (pn != null) marcas[id] = pn;     // ultima pagina en que se coloco cada ancla (la del armado definitivo): base de los marcadores

            if (id.indexOf('book-pre-') === 0) {
                if (pn != null) prelimPages[id] = pn;
                return false;
            }
            // Inicio del TOC → su pagina, para el enlace "Indice" del pie. Se actualiza en AMBAS pasadas del doble render.
            if (id === 'book-toc') {
                if (pn != null) tocPage = pn;
                return false;
            }
            if (id === 'book-fin') {
                if (pn != null) finPage = pn;
                return false;
            }
            if (id.indexOf('book-sep-') === 0) {
                if (pn != null) sepPages[pn] = parseInt(id.slice('book-sep-'.length), 10);
                return false;
            }

            let tomo = 0, idx = -1, doc = null;
            if (id.indexOf('book-doc-') === 0) {
                tomo = 1;
                idx = parseInt(id.split('-')[2], 10);
                doc = tomo1[idx];
            } else if (id.indexOf('book-aex-') === 0) {
                tomo = 2;
                idx = parseInt(id.split('-')[2], 10);
                doc = tomo2[idx];
            }
            if (doc && pn != null) {
                chapterMap[pn] = {
                    idx: idx,
                    tomo: tomo,
                    code: getDocCode(doc),
                    version: getDocVersionReal(doc),
                    title: doc.type,
                    fase: PHASE_LABELS[doc.type] || doc.type
                };
            }
            return false;
        }

        function findCurrentChapter(page) {
            // Devuelve el último capítulo registrado con pageNumber <= page
            let bestPage = -1, best = null;
            Object.keys(chapterMap).forEach(p => {
                const pn = parseInt(p, 10);
                if (pn <= page && pn > bestPage) { bestPage = pn; best = chapterMap[pn]; }
            });
            return best;
        }

        // === Encabezado y pie del TEMA (los mismos de un documento) ===
        // Encabezado: logo(s), organizacion, titulo del libro y codigo del paquete. No va en la portada del libro ni en la
        // portada de cada documento (igual que en un documento suelto, donde la portada no lleva encabezado).
        // Ni la tapa, ni las caratulas de bloque, ni la contratapa (paginas azules) llevan encabezado ni pie.
        const organizacion = marcaBlanca
            ? mbLibro.nombre.toUpperCase()
            : (pkg.consultant || 'DRP Assurance').toUpperCase() + (branding && branding.name ? ' · ' + branding.name.toUpperCase() : '');
        const empresa = marcaBlanca
            ? mbLibro.nombre
            : (pkg.consultant || 'DRP Assurance') + (branding && branding.name ? ' / ' + branding.name : '');
        function bookHeader(currentPage) {
            if (esPaginaAzul(currentPage) || chapterMap[currentPage]) return null;
            return T.encabezadoPagina({
                logos: logosDelLibro(branding, marcaBlanca),
                organizacion: organizacion,
                titulo: 'Libro de Validación' + (pkg.systemName ? ' — ' + pkg.systemName : ''),
                codigo: pkg.code || ''
            });
        }

        // Pie: © año organización, el codigo y la version DEL DOCUMENTO de esa pagina (en las del libro, el codigo del paquete),
        // enlace al indice y "Pagina X de N" CONTINUA de todo el PDF.
        function bookFooter(currentPage, pageCount) {
            if (esPaginaAzul(currentPage)) return null;
            const chap = (finPage && currentPage >= finPage) ? null : findCurrentChapter(currentPage);
            const codigo = chap
                ? chap.code + (chap.version ? ' v' + chap.version : '')
                : 'Libro de Validación' + (pkg.code ? ' ' + pkg.code : '');
            const pie = T.piePagina({
                anio: pkg.year || ahora.getFullYear(),
                organizacion: empresa,
                codigo: codigo,
                pagina: currentPage,
                total: pageCount
            });
            // Enlace al indice: va en la misma celda central del pie (no cambia su formato)
            const columnas = pie.stack[1].columns;
            if (tocPage) {
                columnas[1].text = [
                    { text: codigo },
                    { text: '  ·  ' },
                    { text: 'Índice', linkToPage: tocPage, color: T.color.secundario, decoration: 'underline' }
                ];
            }
            return pie;
        }

        const docDef = {
            pageSize: 'A4',
            pageOrientation: 'portrait',
            pageMargins: tb.PAGE_MARGINS,
            // Mismos layouts con nombre que el PDF individual (VS.tema)
            tableLayouts: T.layouts,
            content: content,
            background: fondoLibro,
            header: bookHeader,
            footer: bookFooter,
            pageBreakBefore: pageBreakBefore,
            info: {
                title: 'Libro de Validación' + (pkg.code ? ' — ' + pkg.code : ''),
                author: marcaBlanca ? 'Validation Suite' : 'DRP Assurance — Alfa',
                subject: (pkg.systemName || '') + (pkg.systemVersion ? ' v' + pkg.systemVersion : ''),
                creator: marcaBlanca ? 'Validation Suite' : 'DRP Assurance — Alfa',
                producer: marcaBlanca ? 'Validation Suite' : 'DRP Assurance'
            },
            defaultStyle: {
                fontSize: T.tamano.cuerpo,
                color: tb.VS_COLORS.text,
                lineHeight: 1.3
            }
        };
        // Marca de agua por estado: pdfMake solo admite una por PDF, asi que el Libro la lleva cuando todos sus documentos con
        // estado declarado coinciden en uno (APROBADO / EN REVISION), con la misma marca de la exportacion individual.
        // Si los estados difieren, o hay un borrador, no lleva (nunca afirma un estado que no es de todos).
        const estados = allDocs.map(d => VS.estadoMarcaAgua(d.data)).filter(e => e !== 'none');
        if (estados.length > 0 && estados.every(e => e === estados[0])) {
            const marca = T.marcaAgua(estados[0]);
            // pdfMake dibuja la marca de agua sobre TODAS las paginas, azules incluidas: va en el azul del libro (casi invisible sobre el
            // azul, un gris azulado tenue sobre el blanco); el texto dice el estado.
            if (marca) docDef.watermark = Object.assign({}, marca, { color: K.fondo });
        }
        // Exponer los mapas para que el caller pueda leerlos tras el 1er render
        // y pasarlos a la 2da pasada (el pie necesita saber de que documento es cada pagina).
        docDef._chapterMap = chapterMap;
        docDef._prelimPages = prelimPages;
        docDef._sepPages = sepPages;
        // Marcadores (panel lateral del visor): bloques como primer nivel y sus documentos debajo, mas las partes preliminares.
        // Se arma recien cuando el PDF ya esta paginado (ver agregarMarcadores): [{ titulo, pagina, hijos: [...] }].
        Object.defineProperty(docDef, '_marcadores', { enumerable: false, value: function () {
            const arbol = [{ titulo: 'Tapa del libro', pagina: 1, hijos: [] }];
            [['book-pre-control', 'Control de cambios y aprobaciones'], ['book-pre-prefacio', 'Prefacio'], ['book-pre-glosario', 'Glosario de términos'],
                ['book-pre-marco', 'Marco regulatorio aplicado'], ['book-toc', 'Tabla de contenidos'], ['book-pre-indice', 'Índice maestro'],
                ['book-pre-firmas', registroSoloNcr(allDocs, opts) ? 'Registro de firmas — etapas NCR' : 'Registro maestro de firmas']]
                .forEach(par => { if (marcas[par[0]] != null) arbol.push({ titulo: par[1], pagina: marcas[par[0]], hijos: [] }); });
            bloques.forEach(b => {
                if (marcas[b.id] == null) return;
                arbol.push({
                    titulo: 'Bloque ' + b.n + ' — ' + b.def.titulo, pagina: marcas[b.id],
                    hijos: b.docs.filter(e => marcas['book-' + e.clave] != null).map(e => {
                        const sigla = siglaVisible(e.doc);
                        return { titulo: (sigla ? sigla + ' — ' : '') + getDocTitle(e.doc), pagina: marcas['book-' + e.clave], hijos: [] };
                    })
                });
            });
            if (marcas['book-fin'] != null) arbol.push({ titulo: 'Fin del libro', pagina: marcas['book-fin'], hijos: [] });
            return arbol;
        } });
        // Se leen con getters: las paginas se registran DURANTE el render (pageBreakBefore), despues de armar el docDef.
        Object.defineProperty(docDef, '_tocPage', { get: () => tocPage, enumerable: false }); // pagina del TOC → linkToPage en el pie
        Object.defineProperty(docDef, '_finPage', { get: () => finPage, enumerable: false });
        return docDef;
    }

    // pdfMake 0.2.x da un nombre NUEVO a cada imagen en linea (data:image/...;base64) que encuentra: una imagen repetida en el
    // encabezado, el pie o el fondo (funciones que pdfMake llama pagina por pagina) se incrustaba una vez por aparicion; en un
    // libro de cientos de paginas eran miles de copias (cientos de MB) y la pestana se caia. Aca cada imagen distinta de esas
    // tres partes entra UNA sola vez en el diccionario `images` y los nodos la referencian por nombre. El contenido NO se toca:
    // sus imagenes pasan por el preparador de imagenes del PDF (logica-modular.js, que reduce las capturas del AEX y nombra las
    // chicas repetidas), que solo reconoce imagenes en linea.
    function compactarImagenes(docDef) {
        const nombres = new Map();
        const dic = docDef.images = docDef.images || {};
        // Solo las imagenes que el preparador de imagenes del PDF (logica-modular.js, UMBRAL_CHARS) deja en linea: las mas chicas las
        // nombra el, con un diccionario propio (una misma imagen no debe quedar con dos nombres y embebida dos veces).
        const UMBRAL_PREPARADOR = 200000;
        const enLinea = (v) => typeof v === 'string' && v.length >= UMBRAL_PREPARADOR && /^data:image\/(jpeg|jpg|png);base64,/.test(v);
        const nombreDe = (uri) => {
            let n = nombres.get(uri);
            if (!n) { n = 'vsimg' + (nombres.size + 1); nombres.set(uri, n); dic[n] = uri; }
            return n;
        };
        const recorrer = (nodo, visto, nivel) => {
            if (!nodo || typeof nodo !== 'object' || nivel > 60 || visto.has(nodo)) return nodo;
            visto.add(nodo);
            if (Array.isArray(nodo)) { for (let i = 0; i < nodo.length; i++) recorrer(nodo[i], visto, nivel + 1); return nodo; }
            if (enLinea(nodo.image)) nodo.image = nombreDe(nodo.image);
            for (const k of Object.keys(nodo)) {
                const v = nodo[k];
                if (v && typeof v === 'object') recorrer(v, visto, nivel + 1);
            }
            return nodo;
        };
        ['header', 'footer', 'background'].forEach((k) => {
            const orig = docDef[k];
            if (typeof orig === 'function') {
                docDef[k] = function () { return recorrer(orig.apply(this, arguments), new WeakSet(), 0); };
            } else if (orig && typeof orig === 'object') {
                recorrer(orig, new WeakSet(), 0);
            }
        });
        return docDef;
    }

    // pdfMake resuelve cada salto de pagina por titulo huerfano (pageBreakBefore devuelve true) volviendo a medir y acomodar el
    // documento ENTERO: en un libro de cientos de paginas son decenas de repeticiones de cientos de paginas (el tiempo crece con
    // el cuadrado del tamano: 105 s para 227 paginas). La 1ra pasada ya los resolvio y los dejo marcados (pageBreak: 'before')
    // en los nodos de SU documento: la 2da, que se arma igual, los recibe ya puestos y se acomoda de una vez. Los titulos se
    // emparejan por orden de aparicion y, si las dos listas no coinciden exactamente, no se toca nada (la 2da pasada resuelve
    // sus saltos sola, como antes).
    function titulosEnOrden(nodo, lista, visto, nivel) {
        if (!nodo || typeof nodo !== 'object' || nivel > 60 || visto.has(nodo)) return lista;
        visto.add(nodo);
        if (Array.isArray(nodo)) { nodo.forEach((n) => titulosEnOrden(n, lista, visto, nivel + 1)); return lista; }
        if (nodo.headlineLevel) lista.push(nodo);
        ['stack', 'columns', 'ul', 'ol', 'content'].forEach((k) => { if (nodo[k]) titulosEnOrden(nodo[k], lista, visto, nivel + 1); });
        if (nodo.table && Array.isArray(nodo.table.body)) titulosEnOrden(nodo.table.body, lista, visto, nivel + 1);
        if (Array.isArray(nodo.text)) titulosEnOrden(nodo.text, lista, visto, nivel + 1);
        return lista;
    }
    function trasladarSaltos(docDefResuelto, docDefNuevo) {
        try {
            const a = titulosEnOrden(docDefResuelto.content, [], new WeakSet(), 0);
            const b = titulosEnOrden(docDefNuevo.content, [], new WeakSet(), 0);
            if (a.length === 0 || a.length !== b.length) return 0;
            for (let i = 0; i < a.length; i++) {
                if (a[i].headlineLevel !== b[i].headlineLevel || a[i].id !== b[i].id) return 0;
            }
            let n = 0;
            for (let i = 0; i < a.length; i++) {
                if (a[i].pageBreak === 'before' && !b[i].pageBreak) { b[i].pageBreak = 'before'; n++; }
            }
            return n;
        } catch (_) { return 0; }
    }

    function tieneCapturas(nodo, visto, nivel) {
        if (!nodo || typeof nodo !== 'object' || nivel > 60 || visto.has(nodo)) return false;
        visto.add(nodo);
        if (!Array.isArray(nodo) && nodo.evidenciaAex) return true;
        for (const k of Object.keys(nodo)) {
            const v = nodo[k];
            if (v && typeof v === 'object' && tieneCapturas(v, visto, nivel + 1)) return true;
        }
        return false;
    }

    // Saltos ya resueltos de un capitulo: { niveles, antes } = nivel de cada titulo, en orden, y cuales llevan salto antes.
    function aplicarSaltos(nodos, saltos) {
        try {
            const t = titulosEnOrden(nodos, [], new WeakSet(), 0);
            if (t.length !== saltos.niveles.length) return 0;
            for (let i = 0; i < t.length; i++) if (t[i].headlineLevel !== saltos.niveles[i]) return 0;
            let n = 0;
            saltos.antes.forEach((i) => { if (!t[i].pageBreak) { t[i].pageBreak = 'before'; n++; } });
            return n;
        } catch (_) { return 0; }
    }

    // Cada documento del libro arranca en pagina nueva y termina con salto de pagina: lo que pasa adentro (que titulos quedarian
    // huerfanos al pie) no depende de los demas. Se acomoda cada capitulo SOLO (el costo pasa de crecer con el cuadrado del libro
    // entero a crecer con el cuadrado del capitulo mas largo) y sus saltos se dejan puestos para el libro completo. Si algo no
    // coincide, pdfMake sigue resolviendo los saltos que falten por su cuenta: solo se pierde tiempo.
    async function precalcularSaltos(packageDocs, opts, avisar) {
        const orden = sortPackageDocs(packageDocs);
        const tomo1 = (opts.tomo === 2) ? [] : orden.tomo1;
        const tomo2 = (opts.tomo === 1) ? [] : orden.tomo2;
        const claves = tomo1.map((_, i) => 'book-doc-' + i).concat(tomo2.map((_, i) => 'book-aex-' + i));
        const saltos = {};
        for (let i = 0; i < claves.length; i++) {
            await avisar('Acomodando las páginas: documento ' + (i + 1) + ' de ' + claves.length + '…');
            const def = buildDocDefinition(packageDocs, Object.assign({}, opts, { _capitulo: claves[i] }));
            // Un capitulo con capturas de evidencia (el anexo de ejecucion: una por pagina) no tiene el problema: su costo es el de las
            // imagenes, no el de los titulos, y acomodarlo aparte seria sumarle una pasada entera con todas las capturas.
            if (tieneCapturas(def.content, new WeakSet(), 0)) continue;
            await new Promise((resolve, reject) => {
                try {
                    const r = pdfMake.createPdf(def).getBuffer(() => resolve());
                    if (r && typeof r.catch === 'function') r.catch(reject);
                } catch (e) { reject(e); }
            });
            const t = titulosEnOrden(def.content, [], new WeakSet(), 0);
            saltos[claves[i]] = { niveles: t.map((n) => n.headlineLevel), antes: t.map((n, k) => (n.pageBreak === 'before' ? k : -1)).filter((k) => k >= 0) };
        }
        return saltos;
    }

    // Marcadores del PDF (panel lateral del visor, /Outlines). pdfMake 0.2.7 no los expone, pero arma el PDF con pdfkit, que los trae:
    // pdfKitDoc.outline.addItem(titulo) crea un marcador con destino en la pagina ACTUAL del documento (lee document.page.dictionary) y,
    // al cerrar el documento, pdfkit deja el catalogo con /Outlines y /PageMode /UseOutlines (el visor abre con el panel de marcadores).
    // pdfMake entrega el documento a su callback con todas las paginas ya armadas pero sin cerrar: las que ya bajo a disco estan en
    // _root.data.Pages.data.Kids y las que siguen en memoria, en _pageBuffer. Para cada marcador se pone como pagina actual un objeto
    // con el diccionario de la pagina destino. Todo va protegido: si algo de esto no existe en una version de pdfMake, el libro sale
    // igual, sin marcadores.
    function agregarMarcadores(kit, arbol) {
        const kids = kit && kit._root && kit._root.data && kit._root.data.Pages && kit._root.data.Pages.data && kit._root.data.Pages.data.Kids;
        if (!kit || !kit.outline || typeof kit.outline.addItem !== 'function' || !Array.isArray(kids) || !Array.isArray(kit._pageBuffer)) return 0;
        const inicio = kit._pageBufferStart || 0;              // paginas ya bajadas a disco; las demas siguen en _pageBuffer
        const total = inicio + kit._pageBuffer.length;
        const destino = (n) => (n - 1 < inicio ? kids[n - 1] : (kit._pageBuffer[n - 1 - inicio] || {}).dictionary);
        const previa = kit.page;
        let n = 0;
        const poner = (padre, nodo) => {
            const dic = nodo.pagina >= 1 && nodo.pagina <= total ? destino(nodo.pagina) : null;
            if (!dic) return;
            kit.page = { dictionary: dic };
            const item = padre.addItem(nodo.titulo);
            n++;
            (nodo.hijos || []).forEach(h => poner(item, h));
        };
        try { arbol.forEach(nodo => poner(kit.outline, nodo)); } finally { kit.page = previa; }
        return n;
    }
    function conMarcadores(pdfDoc, docDef) {
        try {
            if (!pdfDoc || typeof pdfDoc._createDoc !== 'function' || typeof docDef._marcadores !== 'function') return pdfDoc;
            const crear = pdfDoc._createDoc;
            pdfDoc._createDoc = function (o, cb) {
                if (typeof cb !== 'function') return crear.call(this, o, cb);
                return crear.call(this, o, function (kit) {
                    try { agregarMarcadores(kit, docDef._marcadores()); } catch (e) { console.warn('[book-builder] sin marcadores:', e); }
                    cb(kit);
                });
            };
        } catch (e) { console.warn('[book-builder] sin marcadores:', e); }
        return pdfDoc;
    }

    // Cede el hilo hasta que el navegador pinte (pdfMake arma el PDF de forma sincrona: sin esto el texto de avance que se
    // acaba de poner no llega a verse antes de que la pestana quede ocupada).
    function cederParaPintar() {
        return new Promise((resolve) => {
            if (typeof requestAnimationFrame === 'function') requestAnimationFrame(() => setTimeout(resolve, 30));
            else setTimeout(resolve, 30);
        });
    }

    /**
     * Genera el libro de validación.
     * @param {Array} packageDocs
     * @param {Object} [opts] - {
     *     periodoCiclo, fileName, dictamenes, compiladoPor,
     *     tomo: undefined | 1 | 2,   // filtro por tomo
     *     openInNewTab: bool,         // abrir en pestaña nueva
     *     openInline: bool            // mostrar en iframe del bookPreview
     *   }
     */
    async function generate(packageDocs, opts) {
        opts = opts || {};
        if (!Array.isArray(packageDocs) || packageDocs.length === 0) {
            throw new Error('No hay documentos en el paquete para compilar el libro.');
        }
        if (typeof pdfMake === 'undefined') {
            throw new Error('pdfMake no está cargado.');
        }
        // opts.onProgress(texto): aviso de avance para la pantalla (una frase por etapa).
        const avisar = async (texto) => {
            if (typeof opts.onProgress === 'function') { try { opts.onProgress(texto); } catch (_) { /* un aviso nunca frena el libro */ } }
            await cederParaPintar();
        };
        await avisar('Preparando el libro…');
        // Auto-cargar logo si no fue cargado
        if (!global.VS_LOGO_DATAURL && typeof VS.tryAutoLoadLogo === 'function') {
            await VS.tryAutoLoadLogo();
        }

        // ──────────────────────────────────────────────────────────────
        // DOBLE RENDER (necesario para que el header dinámico funcione).
        //   1ra pasada: render en memoria para que pageBreakBefore
        //               registre el mapa página→capítulo + páginas azules.
        //               El header de esta pasada todavía no tiene el mapa
        //               populado, así que se ve mal — pero el resultado
        //               se descarta.
        //   2da pasada: re-render con el mapa precomputado. Ahora SI el
        //               header function tiene acceso al chapterMap completo
        //               y muestra "Capítulo XX · CÓDIGO".
        // Costo: ~2x tiempo de generación. Pero es la única forma robusta
        // en pdfMake; el callback header se ejecuta antes de finalizar
        // pageBreakBefore.
        // ──────────────────────────────────────────────────────────────
        // Audit log: registrar inicio de la generación del libro
        if (global.AuditTrail && typeof global.AuditTrail.logAction === 'function') {
            global.AuditTrail.logAction('BOOK_GENERATE', 'package', 'libro', {
                tomo: opts.tomo || 'completo',
                totalDocs: packageDocs.length,
                docTypes: [...new Set(packageDocs.map(d => d.type))]
            }, 'Libro de Validación');
        }

        // La fecha y hora de compilacion se toman UNA vez (las dos pasadas dicen lo mismo)
        opts = Object.assign({}, opts, { _compiladoEn: opts._compiladoEn || Date.now() });
        const saltos = await precalcularSaltos(packageDocs, opts, avisar);
        opts = Object.assign({}, opts, { _saltos: saltos });
        await avisar('Armando el libro (1 de 2: paginación)…');
        const docDef1 = compactarImagenes(buildDocDefinition(packageDocs, opts));
        await new Promise((resolve, reject) => {
            try {
                // Si la generacion falla (imagen o fuente que pdfMake no puede leer) la promesa que devuelve el envoltorio rechaza: se
                // propaga, para que la pantalla no quede esperando para siempre.
                const r = pdfMake.createPdf(docDef1).getBuffer(() => resolve());
                if (r && typeof r.catch === 'function') r.catch(reject);
            } catch (e) { reject(e); }
        });

        // Diagnóstico: si el header dinámico no funciona, este log ayuda a ver
        // si pageBreakBefore registró capítulos. Si chapters === 0, pdfMake no
        // está invocando pageBreakBefore para los anchors de los dividers.
        const chapKeys = Object.keys(docDef1._chapterMap || {});
        console.info(`[book-builder] 1ra pasada · ${chapKeys.length} capítulo(s) registrados`);

        // Re-renderizar pasando los mapas que se llenaron en la 1ra pasada
        const opts2 = Object.assign({}, opts, {
            _chapterMap: docDef1._chapterMap,
            _prelimPages: docDef1._prelimPages,
            _sepPages: docDef1._sepPages,
            _tocPage: docDef1._tocPage,
            _finPage: docDef1._finPage
        });
        await avisar('Armando el libro (2 de 2: documento final)…');
        const docDef = compactarImagenes(buildDocDefinition(packageDocs, opts2));
        const saltosTrasladados = trasladarSaltos(docDef1, docDef);
        console.info(`[book-builder] 2da pasada · ${saltosTrasladados} salto(s) de página heredado(s) de la 1ra`);

        const pkgCode = (opts.proyecto && opts.proyecto.code) || (packageDocs.find(d => d && d.data && d.data.package && d.data.package.code) || { data: { package: {} } }).data.package.code || 'PKG';
        const tomoSuffix = opts.tomo === 1 ? '_TomoI_Ciclo' : opts.tomo === 2 ? '_TomoII_Anexos' : '';
        const fileName = opts.fileName || `Libro_Validacion${tomoSuffix}_${pkgCode}_${fechaLocalISO(new Date())}.pdf`;

        return new Promise((resolve, reject) => {
            try {
                const pdfDoc = conMarcadores(pdfMake.createPdf(docDef), docDef);
                const alFallar = (r) => { if (r && typeof r.catch === 'function') r.catch(reject); };
                if (opts.openInline && VS.bookPreview && typeof VS.bookPreview.openWithDocDef === 'function') {
                    // Preview inline: reusa el blob ya generado y abre iframe en el modal
                    alFallar(pdfDoc.getBlob(blob => {
                        VS.bookPreview.attachBlob(blob, fileName, { totalDocs: (opts._stats && opts._stats.totalDocs) }, opts);
                        resolve(blob);
                    }));
                } else if (opts.openInNewTab) {
                    pdfDoc.open();
                    resolve(null);
                } else {
                    // UNA sola generacion: se arma el Blob y se descarga desde el. Antes se llamaba a download() y a getBlob()
                    // por separado: pdfMake armaba el PDF dos veces (el doble de tiempo y de memoria en un libro grande).
                    alFallar(pdfDoc.getBlob(blob => {
                        try {
                            const url = URL.createObjectURL(blob);
                            const a = document.createElement('a');
                            a.href = url; a.download = fileName;
                            document.body.appendChild(a); a.click();
                            setTimeout(() => { document.body.removeChild(a); URL.revokeObjectURL(url); }, 10000);
                            resolve(blob);
                        } catch (e) { reject(e); }
                    }));
                }
            } catch (e) {
                reject(e);
            }
        });
    }

    // Estimar stats antes de generar (para mostrar al usuario).
    // sortPackageDocs ahora devuelve { tomo1, tomo2 } — los combinamos.
    function stats(packageDocs) {
        const { tomo1, tomo2 } = sortPackageDocs(packageDocs);
        const all = [...tomo1, ...tomo2];
        let firmas = 0;
        all.forEach(doc => {
            if (doc.type === 'LIBRO_FIRMAS') return;
            firmas += firmasDelDocumento(doc).length + firmasEtapasNcr(doc).length;
        });
        return {
            totalDocs: all.length,
            totalDocsTomo1: tomo1.length,
            totalDocsTomo2: tomo2.length,
            totalFirmas: firmas,
            docsPorTipo: all.reduce((acc, d) => { acc[d.type] = (acc[d.type] || 0) + 1; return acc; }, {})
        };
    }

    // ====================================================================
    // EXPORTS
    // ====================================================================
    VS.bookBuilder.marcaBlancaDelLibro = marcaBlancaDelLibro;
    VS.bookBuilder.nombreFirmas = nombreFirmas;
    VS.bookBuilder.generate = generate;
    VS.bookBuilder.buildDocDefinition = buildDocDefinition;
    VS.bookBuilder.stats = stats;
    VS.bookBuilder.armarBloques = armarBloques;
    VS.bookBuilder.agregarMarcadores = agregarMarcadores;
    VS.bookBuilder.BLOQUES_DEF = BLOQUES_DEF;
    VS.bookBuilder.PHASE_ORDER = PHASE_ORDER;
    VS.bookBuilder.PHASE_LABELS = PHASE_LABELS;
    VS.bookBuilder.sortPackageDocs = sortPackageDocs;
    VS.bookBuilder.resumirDictamenes = resumirDictamenes;
    VS.bookBuilder.firmasDelDocumento = firmasDelDocumento;
    VS.bookBuilder.fechaHoraArgentina = (epochSeg) => { const ms = fechaAMs(epochSeg); return ms ? fechaHoraAR(ms, true) : ''; };
    VS.bookBuilder.fechaArgentina = (epochSeg) => { const ms = fechaAMs(epochSeg); return ms ? fechaAR(ms) : ''; };
    VS.bookBuilder.ZONA_AR_TEXTO = ZONA_AR_TEXTO;

})(window);
