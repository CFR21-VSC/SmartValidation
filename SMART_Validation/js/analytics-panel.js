'use strict';

/* ====================================================================
   SMART Validation — Analytics Panel
   Reemplaza el motor de trazabilidad JS por resultados del motor de
   análisis, que vive dentro del servidor (/api/analytics). El JS solo
   renderiza — no computa nada.
   ==================================================================== */

(function (global) {
    const VS = global.ValidationSuite = global.ValidationSuite || {};

    // ── Estado del panel ──────────────────────────────────────────────
    let _modal      = null;
    let _lastResult = null;
    let _activeTab  = 'matriz';  // matriz | rtm | normativa | gaps | coherencia | cascada | ejecucion

    // ── CSS ───────────────────────────────────────────────────────────
    const CSS = `
/* Panel de trazabilidad — tema claro del marco nuevo (tokens de ui/tokens.css) */
#anaModal { position:fixed;inset:0;background:var(--sv-fondo);z-index:9100;display:none;align-items:stretch;justify-content:stretch;font-family:var(--sv-fuente);color:var(--sv-texto); }
#anaModal .ana-box { background:var(--sv-fondo);border-radius:0;width:100%;height:100%;max-width:none;max-height:none;display:flex;flex-direction:column;overflow:hidden;border:none; }
#anaModal .ana-header { background:var(--sv-superficie);color:var(--sv-texto);padding:12px 20px;display:flex;align-items:center;gap:12px;border-bottom:1px solid var(--sv-linea); }
#anaModal .ana-title { font-size:var(--sv-t-5);font-weight:600;flex:1;color:var(--sv-marino); }
#anaModal .ana-blocking { background:var(--sv-error-fondo);color:var(--sv-error);border-bottom:1px solid var(--sv-error);padding:12px 20px;font-size:var(--sv-t-2);line-height:1.5; }
#anaModal .ana-blocking strong { display:block;margin-bottom:4px; }
#anaModal .ana-blocking ul { margin:0;padding-left:20px; }
#anaModal .ana-close { background:var(--sv-superficie);border:1px solid var(--sv-linea);border-radius:var(--sv-radio);color:var(--sv-texto);font-size:var(--sv-t-4);cursor:pointer;line-height:1;width:34px;height:34px; }
#anaModal .ana-close:hover { color:var(--sv-error);border-color:var(--sv-error);background:var(--sv-error-fondo); }
#anaModal button:focus-visible, #anaModal .ana-file-lbl:focus-within { outline:2px solid var(--sv-marino-2);outline-offset:1px; }

/* Score bar */
#anaModal .ana-score-bar { background:var(--sv-superficie);padding:14px 20px;display:flex;align-items:center;gap:20px;border-bottom:1px solid var(--sv-linea);flex-wrap:wrap; }
#anaModal .ana-score-circle { width:62px;height:62px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:20px;font-weight:600;flex-shrink:0; }
#anaModal .ana-score-circle.ok      { background:var(--sv-bien-fondo);color:var(--sv-bien);border:3px solid var(--sv-bien); }
#anaModal .ana-score-circle.warn    { background:var(--sv-atencion-fondo);color:var(--sv-atencion);border:3px solid var(--sv-atencion); }
#anaModal .ana-score-circle.bad     { background:var(--sv-error-fondo);color:var(--sv-error);border:3px solid var(--sv-error); }
#anaModal .ana-kpis { display:flex;gap:12px;flex-wrap:wrap; }
#anaModal .ana-kpi { background:var(--sv-fondo);border:1px solid var(--sv-linea);border-radius:var(--sv-radio);padding:8px 14px;min-width:100px; }
#anaModal .ana-kpi-val { font-size:var(--sv-t-5);font-weight:600;color:var(--sv-marino); }
#anaModal .ana-kpi-lbl { font-size:var(--sv-t-1);color:var(--sv-texto-suave);margin-top:1px; }
#anaModal .ana-summary-text { font-size:var(--sv-t-2);color:var(--sv-texto-suave);line-height:1.5;flex:1;min-width:180px; }

/* Matriz */
#anaModal .ana-sev-tag { display:inline-block;padding:2px 8px;border-radius:4px;font-size:var(--sv-t-1);font-weight:600;white-space:nowrap; }
#anaModal .ana-sev-tag.CRÍTICO,#anaModal .ana-sev-tag.CRITICO { background:var(--sv-error-fondo);color:var(--sv-error); }
#anaModal .ana-sev-tag.ALTO    { background:var(--sv-error-fondo);color:var(--sv-error); }
#anaModal .ana-sev-tag.MEDIO   { background:var(--sv-atencion-fondo);color:var(--sv-atencion); }
#anaModal .ana-sev-tag.BAJO    { background:var(--sv-bien-fondo);color:var(--sv-bien); }
#anaModal tr.row-covered td:first-child { border-left:3px solid var(--sv-bien); }
#anaModal tr.row-partial td:first-child { border-left:3px solid var(--sv-atencion); }
#anaModal tr.row-gap    td:first-child { border-left:3px solid var(--sv-error);background:var(--sv-error-fondo); }
#anaModal .tc-pill { display:inline-block;background:var(--sv-neutro-fondo);color:var(--sv-neutro);border-radius:4px;padding:1px 6px;font-size:var(--sv-t-1);font-weight:500;margin:1px;font-family:var(--sv-mono); }

/* Toolbar */
#anaModal .ana-toolbar { padding:10px 20px;border-bottom:1px solid var(--sv-linea);display:flex;align-items:center;gap:8px;flex-wrap:wrap;background:var(--sv-superficie); }
#anaModal .ana-tab { background:var(--sv-superficie);border:1px solid var(--sv-linea);border-radius:var(--sv-radio);padding:6px 14px;font-size:var(--sv-t-2);cursor:pointer;color:var(--sv-texto);font-family:var(--sv-fuente); }
#anaModal .ana-tab:hover { border-color:var(--sv-marino-2);background:var(--sv-fondo); }
#anaModal .ana-tab.active { background:var(--sv-marino);color:var(--sv-superficie);border-color:var(--sv-marino);font-weight:600; }
#anaModal .ana-spacer { flex:1; }
#anaModal .ana-btn { padding:7px 16px;border-radius:var(--sv-radio);font-size:var(--sv-t-2);font-weight:600;cursor:pointer;border:1px solid;font-family:var(--sv-fuente); }
#anaModal .ana-btn-primary { background:var(--sv-marino);color:var(--sv-superficie);border-color:var(--sv-marino); }
#anaModal .ana-btn-primary:hover { background:var(--sv-marino-2);border-color:var(--sv-marino-2); }
#anaModal .ana-btn-secondary { background:var(--sv-superficie);color:var(--sv-texto);border-color:var(--sv-linea); }
#anaModal .ana-btn-secondary:hover { background:var(--sv-neutro-fondo);border-color:var(--sv-marino-2); }
#anaModal .ana-btn:disabled { opacity:.45;cursor:not-allowed; }
#anaModal .ana-file-lbl { font-size:var(--sv-t-2);color:var(--sv-texto);cursor:pointer;padding:6px 12px;border:1px dashed var(--sv-texto-suave);border-radius:var(--sv-radio);background:var(--sv-superficie); }
#anaModal .ana-file-lbl:hover { border-color:var(--sv-marino-2);background:var(--sv-fondo); }
#anaModal #anaFileInput { display:none; }

/* Body / table */
#anaModal .ana-body { flex:1;overflow-y:auto;padding:0;background:var(--sv-superficie); }
#anaModal .ana-empty { text-align:center;padding:60px 20px;color:var(--sv-texto-suave);font-size:var(--sv-t-3); }
#anaModal .ana-table { width:100%;border-collapse:collapse;font-size:var(--sv-t-2); }
#anaModal .ana-table th { background:var(--sv-neutro-fondo);color:var(--sv-marino);font-size:var(--sv-t-1);font-weight:600;letter-spacing:.04em;text-transform:uppercase;padding:9px 14px;text-align:left;border-bottom:1px solid var(--sv-linea);position:sticky;top:0;z-index:2; }
#anaModal .ana-table td { padding:9px 14px;border-bottom:1px solid var(--sv-linea);vertical-align:top;color:var(--sv-texto); }
#anaModal .ana-table tr:hover td { background:var(--sv-fondo); }
#anaModal .ana-table code, #anaModal code { font-family:var(--sv-mono);font-size:var(--sv-t-2); }
#anaModal .ana-sev { display:inline-block;padding:2px 8px;border-radius:4px;font-size:var(--sv-t-1);font-weight:600; }
#anaModal .ana-sev.CRITICO { background:var(--sv-error-fondo);color:var(--sv-error); }
#anaModal .ana-sev.MAYOR   { background:var(--sv-atencion-fondo);color:var(--sv-atencion); }
#anaModal .ana-sev.MENOR   { background:var(--sv-neutro-fondo);color:var(--sv-neutro); }
#anaModal .ana-sev.INFO    { background:var(--sv-neutro-fondo);color:var(--sv-texto-suave); }
#anaModal .ana-sev.ok      { background:var(--sv-bien-fondo);color:var(--sv-bien); }
#anaModal .ana-phase { font-size:var(--sv-t-1);background:var(--sv-neutro-fondo);color:var(--sv-neutro);padding:2px 8px;border-radius:4px;font-weight:600; }

/* Normativa regulatoria */
#anaModal .reg-group { margin-bottom:0; }
#anaModal .reg-group-header { background:var(--sv-neutro-fondo);padding:9px 14px;font-size:var(--sv-t-2);font-weight:600;color:var(--sv-marino);display:flex;align-items:center;gap:10px;border-bottom:1px solid var(--sv-linea);position:sticky;top:0;z-index:2; }
#anaModal .reg-group-badge { font-size:var(--sv-t-1);padding:2px 8px;border-radius:999px;font-weight:600; }
#anaModal .reg-group-badge.ok  { background:var(--sv-bien-fondo);color:var(--sv-bien); }
#anaModal .reg-group-badge.nok { background:var(--sv-error-fondo);color:var(--sv-error); }
#anaModal .reg-row { display:flex;align-items:flex-start;gap:10px;padding:10px 14px;border-bottom:1px solid var(--sv-linea); }
#anaModal .reg-row:hover { background:var(--sv-fondo); }
#anaModal .reg-icon { font-size:var(--sv-t-3);flex-shrink:0;margin-top:1px; }
#anaModal .reg-info { flex:1; }
#anaModal .reg-art { font-size:var(--sv-t-1);font-weight:600;color:var(--sv-texto-suave);margin-bottom:2px; }
#anaModal .reg-req { font-size:var(--sv-t-2);color:var(--sv-texto);line-height:1.4; }
#anaModal .reg-docs { margin-top:4px;display:flex;gap:4px;flex-wrap:wrap; }
#anaModal .reg-doc-chip { font-size:var(--sv-t-1);padding:2px 8px;border-radius:4px;font-weight:600;text-transform:uppercase; }
#anaModal .reg-doc-chip.present { background:var(--sv-bien-fondo);color:var(--sv-bien); }
#anaModal .reg-doc-chip.missing { background:var(--sv-error-fondo);color:var(--sv-error);border:1px dashed var(--sv-error); }
#anaModal .reg-gap { font-size:var(--sv-t-1);color:var(--sv-error);margin-top:4px;line-height:1.4; }

/* RTM */
#anaModal .rtm-tipo { font-size:var(--sv-t-1);font-weight:600;padding:1px 6px;border-radius:4px;text-transform:uppercase; }
#anaModal .rtm-tipo.F  { background:var(--sv-neutro-fondo);color:var(--sv-neutro); }
#anaModal .rtm-tipo.NF { background:var(--sv-atencion-fondo);color:var(--sv-atencion); }
#anaModal .rtm-cov { display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;border-radius:50%;font-size:var(--sv-t-1);font-weight:600; }
#anaModal .rtm-cov.yes { background:var(--sv-bien-fondo);color:var(--sv-bien); }
#anaModal .rtm-cov.no  { background:var(--sv-error-fondo);color:var(--sv-error); }

/* Cascada */
#anaModal .cas-chain { padding:16px 20px;display:flex;flex-direction:column;gap:0; }
#anaModal .cas-step { display:flex;flex-direction:column;position:relative; }
#anaModal .cas-connector { width:2px;height:18px;background:var(--sv-linea);margin-left:19px; }
#anaModal .cas-row { display:flex;align-items:flex-start;gap:12px; }
#anaModal .cas-node { width:40px;height:40px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:var(--sv-t-1);font-weight:600;flex-shrink:0;border:2px solid; }
#anaModal .cas-node.ok      { background:var(--sv-bien-fondo);color:var(--sv-bien);border-color:var(--sv-bien); }
#anaModal .cas-node.warn    { background:var(--sv-atencion-fondo);color:var(--sv-atencion);border-color:var(--sv-atencion); }
#anaModal .cas-node.bad     { background:var(--sv-error-fondo);color:var(--sv-error);border-color:var(--sv-error); }
#anaModal .cas-node.skip    { background:var(--sv-neutro-fondo);color:var(--sv-texto-suave);border-color:var(--sv-linea); }
#anaModal .cas-info { flex:1;padding:6px 0; }
#anaModal .cas-pair { font-size:var(--sv-t-2);font-weight:600;color:var(--sv-texto); }
#anaModal .cas-pair-status { font-size:var(--sv-t-1);color:var(--sv-texto-suave);margin-top:1px; }
#anaModal .cas-issues-list { margin-top:6px;display:flex;flex-direction:column;gap:4px; }
#anaModal .cas-issue-card { background:var(--sv-fondo);border:1px solid var(--sv-linea);border-radius:var(--sv-radio);padding:8px 10px;border-left:3px solid; }
#anaModal .cas-issue-card.CRITICO { border-left-color:var(--sv-error); }
#anaModal .cas-issue-card.MAYOR   { border-left-color:var(--sv-atencion); }
#anaModal .cas-issue-card.MENOR   { border-left-color:var(--sv-neutro); }
#anaModal .cas-issue-card.INFO    { border-left-color:var(--sv-linea); }
#anaModal .paq-grupo { margin:14px 20px 4px;font-weight:600;color:var(--sv-marino);font-size:var(--sv-t-3); }
#anaModal .paq-nota { margin:10px 20px;font-size:var(--sv-t-1);color:var(--sv-texto-suave);line-height:1.5; }
#anaModal .paq-card { margin:6px 20px; }
#anaModal .cas-issue-title { font-size:var(--sv-t-2);font-weight:600;color:var(--sv-texto);margin-bottom:2px; }
#anaModal .cas-issue-detail { font-size:var(--sv-t-1);color:var(--sv-texto-suave);line-height:1.45; }
#anaModal .cas-no-pair { background:var(--sv-fondo);border-radius:var(--sv-radio);padding:8px 12px;font-size:var(--sv-t-2);color:var(--sv-texto-suave); }

/* Spinner */
#anaModal .ana-spinner { display:flex;flex-direction:column;align-items:center;justify-content:center;padding:60px 20px;gap:14px;color:var(--sv-texto-suave); }
#anaModal .ana-spin-ring { width:40px;height:40px;border:4px solid var(--sv-linea);border-top-color:var(--sv-marino);border-radius:50%;animation:anaSpin .8s linear infinite; }
@keyframes anaSpin { to { transform:rotate(360deg); } }
`;

    // ── Bootstrap ─────────────────────────────────────────────────────

    function _injectCSS() {
        if (document.getElementById('ana-css')) return;
        const s = document.createElement('style');
        s.id = 'ana-css';
        s.textContent = CSS;
        document.head.appendChild(s);
    }

    function _buildModal() {
        if (_modal) return;
        _injectCSS();
        _modal = document.createElement('div');
        _modal.id = 'anaModal';
        _modal.innerHTML = `
<div class="ana-box">
  <div class="ana-header">
    <span class="ana-title">Análisis de Trazabilidad GxP</span>
    <button class="ana-close" id="anaClose" aria-label="Cerrar" title="Cerrar">✕</button>
  </div>

  <div class="ana-score-bar" id="anaScoreBar" style="display:none">
    <div class="ana-score-circle" id="anaScoreCircle">—</div>
    <div class="ana-kpis" id="anaKpis"></div>
    <div class="ana-summary-text" id="anaSummaryText"></div>
  </div>

  <div class="ana-blocking" id="anaBlocking" role="alert" style="display:none"></div>

  <div class="ana-toolbar">
    <button class="ana-tab active" data-tab="matriz">Matriz URS↔RA↔TC</button>
    <button class="ana-tab" data-tab="rtm">RTM Completa</button>
    <button class="ana-tab" data-tab="normativa">Normativa</button>
    <button class="ana-tab" data-tab="gaps">Gaps</button>
    <button class="ana-tab" data-tab="coherencia">Coherencia</button>
    <button class="ana-tab" data-tab="paquete">Coherencia del paquete</button>
    <button class="ana-tab" data-tab="cascada">Cascada</button>
    <button class="ana-tab" data-tab="ejecucion">Ejecución</button>
    <div class="ana-spacer"></div>
    <label class="ana-file-lbl" title="Subir Excel de ejecución para análisis de resultados">
      <input type="file" id="anaFileInput" accept=".xlsx,.xls">
      Excel ejecución
    </label>
    <button class="ana-btn ana-btn-primary" id="anaBtnAnalyze">Analizar ciclo</button>
    <button class="ana-btn ana-btn-secondary" id="anaBtnExport" style="display:none">Exportar CSV</button>
  </div>

  <div class="ana-body" id="anaBody">
    <div class="ana-empty">
      Presioná <strong>Analizar ciclo</strong> para ejecutar el análisis de trazabilidad.
    </div>
  </div>
</div>`;
        document.body.appendChild(_modal);
        _bindEvents();
    }

    // ── Eventos ───────────────────────────────────────────────────────

    function _bindEvents() {
        document.getElementById('anaClose').onclick = AnalyticsPanel.close;
        _modal.addEventListener('click', e => { if (e.target === _modal) AnalyticsPanel.close(); });

        document.getElementById('anaBtnAnalyze').onclick = _runAnalysis;
        document.getElementById('anaBtnExport').onclick  = _exportCSV;

        document.getElementById('anaFileInput').onchange = e => {
            const file = e.target.files[0];
            if (!file) return;
            const lbl = document.querySelector('.ana-file-lbl');
            lbl.textContent = `✓ ${file.name}`;
        };

        _modal.querySelectorAll('.ana-tab').forEach(btn => {
            btn.onclick = () => {
                _activeTab = btn.dataset.tab;
                _modal.querySelectorAll('.ana-tab').forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                if (_lastResult) _renderTable(_lastResult);
            };
        });
    }

    // ── Análisis ──────────────────────────────────────────────────────

    async function _runAnalysis() {
        if (!VS.Analytics) {
            _showError('El cliente de analytics no está disponible.');
            return;
        }
        // Recopilar documentos del ciclo activo (aprobados o cargados en la Suite)
        const docs = _collectDocs();
        if (!Object.keys(docs).length) {
            _showError('No hay documentos en el ciclo activo. Abrí un proyecto desde el menú de proyectos.');
            return;
        }

        // Excel de ejecución (opcional)
        let excelB64 = null;
        const fileInput = document.getElementById('anaFileInput');
        if (fileInput.files[0]) {
            excelB64 = await _fileToBase64(fileInput.files[0]);
        }

        _showSpinner();
        _renderBlocking(null);
        document.getElementById('anaBtnAnalyze').disabled = true;

        const projectId = VS.projects && VS.projects.getActiveId ? VS.projects.getActiveId() : 'unknown';

        try {
            const result = await VS.Analytics.analyze(projectId, docs, excelB64);
            _lastResult = result;
            _renderResult(result);
            document.getElementById('anaBtnExport').style.display = '';
        } catch (e) {
            _showError(`Error al analizar: ${e.message}`);
        } finally {
            document.getElementById('anaBtnAnalyze').disabled = false;
        }
    }

    // Un segundo documento del mismo tipo no pisa al primero: el que ya estaba pasa a la clave 'tipo-2', 'tipo-3'...
    // (las verificaciones de coherencia del paquete recorren todas; el resto del analisis sigue leyendo la clave 'tipo').
    function _poner(map, tipo, json) {
        const k = String(tipo).toLowerCase();
        if (Object.prototype.hasOwnProperty.call(map, k)) {
            let n = 2;
            while (Object.prototype.hasOwnProperty.call(map, k + '-' + n)) n++;
            map[k + '-' + n] = map[k];
        }
        map[k] = json;
    }

    function _collectDocs() {
        // getPackageDocs() — función legacy de la Suite
        if (typeof getPackageDocs === 'function') {
            const pdocs = getPackageDocs();
            if (pdocs && pdocs.length) {
                const map = {};
                pdocs.forEach(d => { if (d.type && d.json) _poner(map, d.type, d.json); });
                if (Object.keys(map).length) return map;
            }
        }
        // window.packageDocs — proyectos cargados en la Suite
        const pkg = (typeof window !== 'undefined' && window.packageDocs) || VS.packageDocs || [];
        if (Array.isArray(pkg) && pkg.length) {
            const map = {};
            pkg.forEach(d => {
                if (d.type && d.data) _poner(map, d.type, d.data);
            });
            if (Object.keys(map).length) return map;
        }
        return {};
    }

    // ── Render resultado ──────────────────────────────────────────────

    function _renderResult(r) {
        _renderBlocking(r);
        if (r.status === 'NO_DATA') {
            // Sin documentos analizables no hay cobertura que medir: no es un resultado con problemas.
            document.getElementById('anaScoreBar').style.display = 'none';
        } else {
            _renderScoreBar(r);
        }
        _renderTable(r);
    }

    // Identificadores mal formados o duplicados (y riesgos fuera de escala): frenan el documento siguiente.
    function _renderBlocking(r) {
        const box = document.getElementById('anaBlocking');
        if (!box) return;
        box.textContent = '';
        const lista = (r && Array.isArray(r.blockingIssues)) ? r.blockingIssues : [];
        if (!lista.length) { box.style.display = 'none'; return; }
        const t = document.createElement('strong');
        t.textContent = 'Esto frena la generación del próximo documento:';
        box.appendChild(t);
        const C = global.VS && global.VS.Coherencia;
        const ul = document.createElement('ul');
        lista.forEach(b => {
            const li = document.createElement('li');
            li.textContent = C ? C.textoBloqueo(b) : [b && b.documento, b && b.valor].filter(Boolean).join(': ');
            ul.appendChild(li);
        });
        box.appendChild(ul);
        box.style.display = 'block';
    }

    function _renderScoreBar(r) {
        const bar = document.getElementById('anaScoreBar');
        bar.style.display = 'flex';

        const circle = document.getElementById('anaScoreCircle');
        const cls = r.status === 'OK' ? 'ok' : r.status === 'WARNINGS' ? 'warn' : 'bad';
        circle.className = `ana-score-circle ${cls}`;
        circle.textContent = r.score;

        const t = r.traceability;
        document.getElementById('anaKpis').innerHTML = `
            ${_kpi(t.ursWithTC + '/' + t.ursTotal, 'URS cubiertos')}
            ${_kpi(t.ursCoverage + '%', 'Cobertura')}
            ${_kpi(t.risksMitigated + '/' + t.risksTotal, 'Riesgos mitigados')}
            ${_kpi(Object.values(t.tcByPhase).reduce((a,b)=>a+b,0), 'TCs totales')}
            ${_kpi('IQ:' + (t.tcByPhase.IQ||0) + ' OQ:' + (t.tcByPhase.OQ||0) + ' PQ:' + (t.tcByPhase.PQ||0), 'Por fase')}
        `;
        document.getElementById('anaSummaryText').textContent = r.summary;
    }

    function _kpi(val, lbl) {
        return `<div class="ana-kpi"><div class="ana-kpi-val">${val}</div><div class="ana-kpi-lbl">${lbl}</div></div>`;
    }

    function _pills(ids) {
        if (!ids || !ids.length) return '<span style="color:var(--sv-texto-suave)">—</span>';
        return ids.map(id => `<span class="tc-pill">${_esc(id)}</span>`).join(' ');
    }

    function _renderTable(r) {
        const body = document.getElementById('anaBody');

        if (r.status === 'NO_DATA') {
            body.innerHTML = '<div class="ana-empty">Todavía no hay documentos para analizar.<br>' +
                '<span style="font-size:12px">' + _esc(r.summary || '') + '</span></div>';
            return;
        }

        if (_activeTab === 'matriz') {
            if (!r.matrix || !r.matrix.length) {
                body.innerHTML = '<div class="ana-empty">No hay datos de URS para mostrar la matriz.</div>';
                return;
            }
            const rows = r.matrix.map(row => {
                const cls = row.covered ? 'row-covered' : 'row-gap';
                const statusIcon  = row.covered ? '✓' : '✕';
                const statusColor = row.covered ? 'var(--sv-bien)' : 'var(--sv-error)';
                return `<tr class="${cls}">
                    <td><code style="font-weight:700">${_esc(row.ursId)}</code></td>
                    <td>${row.raVinculado !== '—' ? `<code>${_esc(row.raVinculado)}</code>` : '<span style="color:var(--sv-texto-suave)">—</span>'}</td>
                    <td>${row.raScore !== '—' ? `<span class="ana-sev-tag ${_esc(row.raScore)}">${_esc(row.raScore)}</span>` : '<span style="color:var(--sv-texto-suave)">—</span>'}</td>
                    <td>${_pills(row.tcIQ)}</td>
                    <td>${_pills(row.tcOQ)}</td>
                    <td>${_pills(row.tcPQ)}</td>
                    <td style="text-align:center;font-weight:700;color:${statusColor}">${statusIcon}</td>
                </tr>`;
            }).join('');
            const covCount  = r.matrix.filter(r => r.covered).length;
            const gapCount  = r.matrix.filter(r => !r.covered).length;
            body.innerHTML = `
                <div style="padding:8px 14px;background:var(--sv-fondo);border-bottom:1px solid var(--sv-linea);font-size:12px;color:var(--sv-texto-suave);">
                    <span style="color:var(--sv-bien);font-weight:600">✓ ${covCount} URS cubiertos</span>
                    ${gapCount ? `&nbsp;·&nbsp;<span style="color:var(--sv-error);font-weight:600">✕ ${gapCount} URS sin TC</span>` : '&nbsp;·&nbsp;<span style="color:var(--sv-texto-suave)">Sin gaps de cobertura</span>'}
                    &nbsp;·&nbsp;Leyenda: <span style="border-left:3px solid var(--sv-bien);padding-left:4px">con cobertura</span>
                    &nbsp;<span style="border-left:3px solid var(--sv-error);padding-left:4px">sin TC asignado</span>
                </div>
                <table class="ana-table">
                    <thead><tr>
                        <th>URS-ID</th><th>RA Vinculado</th><th>Score RA</th>
                        <th>TC-IQ</th><th>TC-OQ</th><th>TC-PQ</th><th>Estado</th>
                    </tr></thead>
                    <tbody>${rows}</tbody>
                </table>`;
            return;
        }

        if (_activeTab === 'rtm') {
            if (!r.matrix || !r.matrix.length) {
                body.innerHTML = '<div class="ana-empty">No hay datos de URS para mostrar la RTM.</div>';
                return;
            }
            const rows = r.matrix.map(row => {
                const cls = row.covered ? 'row-covered' : 'row-gap';
                const covIQ = `<span class="rtm-cov ${row.covIQ?'yes':'no'}">${row.covIQ?'✓':'✕'}</span>`;
                const covOQ = `<span class="rtm-cov ${row.covOQ?'yes':'no'}">${row.covOQ?'✓':'✕'}</span>`;
                const covPQ = `<span class="rtm-cov ${row.covPQ?'yes':'no'}">${row.covPQ?'✓':'✕'}</span>`;
                const tipoBadge = `<span class="rtm-tipo ${_esc(row.tipo)}">${_esc(row.tipo)}</span>`;
                const scoreBadge = row.raScore !== '—'
                    ? `<span class="ana-sev-tag ${_esc(row.raScore)}">${_esc(row.raScore)}</span>`
                    : '<span style="color:var(--sv-texto-suave)">—</span>';
                return `<tr class="${cls}">
                    <td><code style="font-weight:700">${_esc(row.ursId)}</code></td>
                    <td>${tipoBadge}</td>
                    <td style="max-width:240px;font-size:12px;color:var(--sv-texto-suave)">${_esc(row.description || '—')}</td>
                    <td>${row.raVinculado !== '—' ? `<code>${_esc(row.raVinculado)}</code>` : '<span style="color:var(--sv-texto-suave)">—</span>'}</td>
                    <td>${scoreBadge}</td>
                    <td style="text-align:center">${covIQ}</td>
                    <td style="text-align:center">${covOQ}</td>
                    <td style="text-align:center">${covPQ}</td>
                </tr>`;
            }).join('');
            const fCount = r.matrix.filter(m => m.tipo === 'F').length;
            const nfCount = r.matrix.filter(m => m.tipo === 'NF').length;
            body.innerHTML = `
                <div style="padding:8px 14px;background:var(--sv-fondo);border-bottom:1px solid var(--sv-linea);font-size:12px;color:var(--sv-texto-suave);display:flex;gap:16px;">
                    <span>Total: <strong>${r.matrix.length}</strong></span>
                    <span><span class="rtm-tipo F">F</span> Funcional: <strong>${fCount}</strong></span>
                    <span><span class="rtm-tipo NF">NF</span> No funcional: <strong>${nfCount}</strong></span>
                </div>
                <table class="ana-table">
                    <thead><tr>
                        <th>URS-ID</th><th>Tipo</th><th>Descripción</th>
                        <th>RA</th><th>Score</th>
                        <th style="text-align:center">IQ</th><th style="text-align:center">OQ</th><th style="text-align:center">PQ</th>
                    </tr></thead>
                    <tbody>${rows}</tbody>
                </table>`;
            return;
        }

        if (_activeTab === 'normativa') {
            const reqs = r.regMatrix || [];
            if (!reqs.length) {
                body.innerHTML = '<div class="ana-empty">No hay datos de cumplimiento regulatorio.</div>';
                return;
            }
            // Agrupar por normativa
            const groups = {};
            reqs.forEach(req => {
                if (!groups[req.regulation]) groups[req.regulation] = [];
                groups[req.regulation].push(req);
            });
            const totalSat = reqs.filter(r => r.satisfied).length;
            const compPct  = Math.round(totalSat / reqs.length * 100);
            const badgeCls = compPct >= 90 ? 'ok' : 'nok';

            let html = `<div style="padding:10px 14px;background:var(--sv-fondo);border-bottom:1px solid var(--sv-linea);font-size:12px;color:var(--sv-texto);font-weight:600;">
                Cumplimiento global: ${totalSat}/${reqs.length} requisitos (${compPct}%)
                <span class="ana-sev ${compPct>=90?'ok':'CRITICO'}" style="margin-left:8px">${compPct>=90?'CONFORME':'REQUIERE ATENCIÓN'}</span>
            </div>`;

            const SORDER = {'CRITICO':0,'MAYOR':1,'MENOR':2};
            const SEV_COLOR = {CRITICO:'var(--sv-error)', MAYOR:'var(--sv-atencion)', MENOR:'var(--sv-neutro)'};

            for (const [reg, items] of Object.entries(groups)) {
                const sat  = items.filter(i => i.satisfied).length;
                const cls  = sat === items.length ? 'ok' : 'nok';
                const pct  = Math.round(sat / items.length * 100);
                html += `<div class="reg-group">
                    <div class="reg-group-header">
                        ${_esc(reg)}
                        <span class="reg-group-badge ${cls}">${sat}/${items.length} (${pct}%)</span>
                    </div>`;

                const sorted = [...items].sort((a,b) => (a.satisfied?1:0)-(b.satisfied?1:0) || SORDER[a.severity]-SORDER[b.severity]);
                for (const req of sorted) {
                    const icon = req.satisfied ? '✓' : '✕';
                    const iconColor = req.satisfied ? 'var(--sv-bien)' : SEV_COLOR[req.severity] || 'var(--sv-error)';
                    const docList = req.docsRequired.length ? req.docsRequired : req.docsAny;
                    const chips = docList.map(d => {
                        const present = req.docsPresent.includes(d);
                        return `<span class="reg-doc-chip ${present?'present':'missing'}">${_esc(d.toUpperCase())}</span>`;
                    }).join('');
                    html += `<div class="reg-row">
                        <div class="reg-icon" style="color:${iconColor}">${icon}</div>
                        <div class="reg-info">
                            <div class="reg-art">${_esc(req.article)}</div>
                            <div class="reg-req">${_esc(req.requirement)}</div>
                            <div class="reg-docs">${chips}</div>
                            ${!req.satisfied ? `<div class="reg-gap">${_esc(req.gap)}</div>` : ''}
                        </div>
                        ${!req.satisfied ? `<span class="ana-sev ${_esc(req.severity)}" style="flex-shrink:0">${_esc(req.severity)}</span>` : ''}
                    </div>`;
                }
                html += '</div>';
            }
            body.innerHTML = html;
            return;
        }

        if (_activeTab === 'gaps') {
            if (!r.gaps.length) {
                body.innerHTML = '<div class="ana-empty">Sin gaps de trazabilidad detectados ✓</div>';
                return;
            }
            body.innerHTML = `<table class="ana-table">
                <thead><tr><th>ID</th><th>Descripción</th><th>Fase</th><th>Severidad</th></tr></thead>
                <tbody>${r.gaps.map(g => `
                    <tr>
                        <td><code>${_esc(g.ursId)}</code></td>
                        <td>${_esc(g.description)}</td>
                        <td><span class="ana-phase">${_esc(g.phase)}</span></td>
                        <td><span class="ana-sev ${_esc(g.severity)}">${_esc(g.severity)}</span></td>
                    </tr>`).join('')}
                </tbody>
            </table>`;
        }

        if (_activeTab === 'coherencia') {
            if (!r.coherenceIssues.length) {
                body.innerHTML = '<div class="ana-empty">Sin problemas de coherencia detectados ✓</div>';
                return;
            }
            body.innerHTML = `<table class="ana-table">
                <thead><tr><th>Documento</th><th>TC</th><th>Problema detectado</th><th>Severidad</th></tr></thead>
                <tbody>${r.coherenceIssues.map(c => `
                    <tr>
                        <td>${_esc(c.docType)}</td>
                        <td>${c.tcId ? `<code>${_esc(c.tcId)}</code>` : '—'}</td>
                        <td>${_esc(c.issue)}</td>
                        <td><span class="ana-sev ${_esc(c.severity)}">${_esc(c.severity)}</span></td>
                    </tr>`).join('')}
                </tbody>
            </table>`;
        }

        if (_activeTab === 'paquete') {
            body.innerHTML = _htmlPaquete(r.coherenciaPaquete);
            return;
        }

        if (_activeTab === 'cascada') {
            const issues = r.cascadeIssues || [];
            // Pares definidos en el orden de la cadena
            const PAIRS = [
                { from: 'HLRA', to: 'VP',  label: 'HLRA → VP',  desc: 'Análisis de riesgo inicial define alcance y documentos requeridos' },
                { from: 'VP',   to: 'URS', label: 'VP → URS',   desc: 'Plan de validación determina criterios y alcance de requerimientos' },
                { from: 'URS',  to: 'RA',  label: 'URS → RA',   desc: 'Requerimientos de usuario fundamentan el análisis de riesgo detallado' },
                { from: 'IRA',  to: 'PIQ', label: 'IRA → PIQ',  desc: 'Análisis de riesgos de infraestructura define casos de prueba de instalación' },
                { from: 'URS',  to: 'POQ', label: 'URS → POQ',  desc: 'Requerimientos funcionales se verifican operacionalmente en la Calificación OQ' },
                { from: 'RA',   to: 'POQ', label: 'RA → POQ',   desc: 'Riesgos de naturaleza operacional deben tener cobertura en el POQ' },
                { from: 'VP',   to: 'PPQ', label: 'VP → PPQ',   desc: 'El alcance del VP determina si PQ aplica para esta categoría GAMP' },
            ];
            // Agrupar issues por par
            const byPair = {};
            issues.forEach(i => {
                const key = `${i.fromDoc}→${i.toDoc}`;
                if (!byPair[key]) byPair[key] = [];
                byPair[key].push(i);
            });

            const steps = PAIRS.map((pair, idx) => {
                const key = `${pair.from}→${pair.to}`;
                const pairIssues = byPair[key] || [];
                const hasCritico = pairIssues.some(i => i.severity === 'CRITICO');
                const hasMayor   = pairIssues.some(i => i.severity === 'MAYOR');
                const nodeClass  = !pairIssues.length ? 'ok' : hasCritico ? 'bad' : hasMayor ? 'warn' : 'warn';
                const nodeIcon   = !pairIssues.length ? '✓' : pairIssues.length;
                const statusText = !pairIssues.length ? 'Sin hallazgos — coherencia confirmada' : `${pairIssues.length} hallazgo${pairIssues.length>1?'s':''} detectado${pairIssues.length>1?'s':''}`;

                const issueCards = pairIssues.map(i => `
                    <div class="cas-issue-card ${_sevCls(i.severity)}">
                        <div class="cas-issue-title">
                            <span class="ana-sev ${_sevCls(i.severity)}">${_esc(i.severity)}</span>
                            &nbsp;${_esc(i.issue)}
                        </div>
                        ${i.detail ? `<div class="cas-issue-detail">${_esc(i.detail)}</div>` : ''}
                    </div>`).join('');

                const connector = idx < PAIRS.length - 1 ? '<div class="cas-connector"></div>' : '';
                return `<div class="cas-step">
                    <div class="cas-row">
                        <div class="cas-node ${nodeClass}">${nodeIcon}</div>
                        <div class="cas-info">
                            <div class="cas-pair">${pair.label}</div>
                            <div class="cas-pair-status">${pair.desc}</div>
                            <div class="cas-pair-status" style="margin-top:2px;font-weight:600;color:${!pairIssues.length?'var(--sv-bien)':hasCritico?'var(--sv-error)':'var(--sv-atencion)'}">${statusText}</div>
                            ${issueCards ? `<div class="cas-issues-list">${issueCards}</div>` : ''}
                        </div>
                    </div>
                    ${connector}
                </div>`;
            }).join('');

            const totalIssues = issues.length;
            const banner = totalIssues
                ? `<div style="padding:10px 20px;background:var(--sv-atencion-fondo);border-bottom:1px solid var(--sv-atencion);font-size:12px;color:var(--sv-atencion);">
                    <strong>⚠ ${totalIssues} hallazgo${totalIssues>1?'s':''} de coherencia en cascada.</strong>
                    Revisá los puntos marcados antes de generar el libro de validación.
                   </div>`
                : `<div style="padding:10px 20px;background:var(--sv-bien-fondo);border-bottom:1px solid var(--sv-bien);font-size:12px;color:var(--sv-bien);">
                    <strong>✓ Cadena documental coherente.</strong>
                    Todos los pares verificados cumplen con los criterios de consistencia GxP.
                   </div>`;

            body.innerHTML = banner + `<div class="cas-chain">${steps}</div>`;
            return;
        }

        if (_activeTab === 'ejecucion') {
            if (!r.executionGaps.length) {
                body.innerHTML = '<div class="ana-empty">Sin elementos huérfanos en la ejecución ✓</div>';
                return;
            }
            body.innerHTML = `<table class="ana-table">
                <thead><tr><th>TC</th><th>Fase</th><th>Problema</th></tr></thead>
                <tbody>${r.executionGaps.map(e => `
                    <tr>
                        <td><code>${_esc(e.tcId)}</code></td>
                        <td><span class="ana-phase">${_esc(e.docType)}</span></td>
                        <td>${e.issue === 'SIN_RESULTADO' ? 'Sin resultado registrado' : 'Resultado inválido'}</td>
                    </tr>`).join('')}
                </tbody>
            </table>`;
        }
    }

    // ── Coherencia del paquete (avisos: no frenan nada) ────────────────

    // Titulos por tipo de aviso; un tipo que no esta aca se muestra con su nombre tal cual (escapado).
    const _TIPOS_PAQUETE = {
        'version-sistema-distinta': 'Versión del sistema distinta entre documentos',
        'categoria-gamp-distinta': 'Categoría GAMP distinta entre documentos',
        'cita-anexo-vi': 'Cita normativa: "Anexo VI"',
        'cita-15-puntos': 'Cita normativa: "15 puntos"',
        'cita-anmat-punto-inexistente': 'Cita de ANMAT con un punto que no existe en el Anexo 6',
        'cita-anmat-sistemas-informaticos': 'Cita de ANMAT: nombre del Anexo 6 ("Sistemas Informatizados")',
        'cita-gamp-con-seccion': 'Cita de GAMP 5 con número de sección (para cotejar)',
        'cita-ich-q9-con-seccion': 'Cita de ICH Q9 con número de sección (para cotejar)',
        'resto-plantilla': 'Restos de plantilla',
        'campo-obligatorio-vacio': 'Campos obligatorios vacíos',
        'titulo-tc-distinto-en-documento': 'Título de TC distinto dentro del documento',
        'titulo-tc-distinto-protocolo-informe': 'Título de TC distinto entre protocolo e informe',
        'id-hallazgo-formato-mezclado': 'IDs de hallazgo con formatos mezclados',
        'resultado-tc-distinto-entre-secciones': 'Resultado de TC distinto entre secciones',
        'resumen-resultados-no-suma': 'El resumen de ejecución no suma',
        'resultado-declarado-no-coincide': 'Resultado declarado que no coincide con los TC',
        'total-tc-declarado-no-coincide': 'Total de TC declarado que no coincide',
        'conteo-por-nivel-no-suma': 'Conteo por nivel de riesgo que no suma',
        'kpi-resultados-no-suma': 'Indicadores de resultados que no suman',
        'kpi-no-coincide-con-informes': 'Indicadores que no coinciden con los informes',
        'cobertura-100-con-diferidos': 'Cobertura "100 %" con URS diferidos u observados',
        'mtr-cita-tc-inexistente': 'La MTR cita TC que no existen',
        'mtr-tc-sin-vinculo': 'La MTR cita TC no vinculados al URS',
        'mtr-omite-vinculo-de-tc': 'La MTR omite TC vinculados',
        'orden-aprobacion-invertido': 'Documentos aprobados fuera de orden',
        'fecha-aprobacion-incompleta': 'Fechas de aprobación incompletas (no se pudo verificar)',
    };
    const _SEV_PAQUETE = { MAYOR: 1, MENOR: 1, INFO: 1 };

    function _htmlPaquete(c) {
        const hs = (c && Array.isArray(c.hallazgos)) ? c.hallazgos : [];
        const notas = (c && Array.isArray(c.notas)) ? c.notas : [];
        const avisoTodos = '<div class="paq-nota">Son avisos para revisar: no frenan la generación de documentos y no cambian ningún documento.</div>';
        const alcance = (c && c.alcance && Array.isArray(c.alcance.noVerificado) && c.alcance.noVerificado.length)
            ? `<div class="paq-nota"><strong>Lo que esta revisión no verifica:</strong><ul>${c.alcance.noVerificado.map(x => `<li>${_esc(x)}</li>`).join('')}</ul></div>` : '';
        const notasHtml = notas.length
            ? `<div class="paq-nota"><strong>Notas:</strong><ul>${notas.map(x => `<li>${_esc(x)}</li>`).join('')}</ul></div>` : '';
        if (!hs.length) {
            return `<div class="ana-empty">Sin avisos de coherencia del paquete ✓</div>${avisoTodos}${notasHtml}${alcance}`;
        }
        const grupos = {};
        hs.forEach(h => { const k = String(h.tipo || ''); (grupos[k] = grupos[k] || []).push(h); });
        const html = Object.keys(grupos).map(k => {
            const lista = grupos[k];
            const titulo = Object.prototype.hasOwnProperty.call(_TIPOS_PAQUETE, k) ? _TIPOS_PAQUETE[k] : k;
            const cards = lista.map(h => {
                const sev = _SEV_PAQUETE[h.severidad] ? h.severidad : 'MENOR';
                const docs = Array.isArray(h.documentos) ? h.documentos.join(', ') : '';
                return `<div class="cas-issue-card paq-card ${_sevCls(sev)}">
                    <div class="cas-issue-title"><span class="ana-sev ${_sevCls(sev)}">${_esc(sev)}</span>
                        &nbsp;${_esc(h.mensaje)}</div>
                    <div class="cas-issue-detail">${docs ? '<b>Documentos:</b> ' + _esc(docs) + '<br>' : ''}
                        ${h.ubicacion ? '<b>Dónde:</b> ' + _esc(h.ubicacion) + '<br>' : ''}
                        ${h.encontrado ? '<b>Encontrado:</b> ' + _esc(h.encontrado) + '<br>' : ''}
                        ${h.esperado ? '<b>Esperado:</b> ' + _esc(h.esperado) : ''}</div>
                </div>`;
            }).join('');
            return `<div class="paq-grupo">${_esc(titulo)} (${lista.length})</div>${cards}`;
        }).join('');
        return `<div style="padding:10px 20px;background:var(--sv-atencion-fondo);border-bottom:1px solid var(--sv-atencion);font-size:12px;color:var(--sv-atencion);">
            <strong>${hs.length} aviso${hs.length > 1 ? 's' : ''} de coherencia del paquete.</strong></div>${avisoTodos}${html}${notasHtml}${alcance}`;
    }

    // ── Helpers UI ────────────────────────────────────────────────────

    function _showSpinner() {
        const bar = document.getElementById('anaScoreBar');
        bar.style.display = 'none';
        document.getElementById('anaBody').innerHTML = `
            <div class="ana-spinner">
                <div class="ana-spin-ring"></div>
                <span style="color:var(--sv-texto-suave);font-size:13px">Analizando el ciclo…</span>
            </div>`;
    }

    function _showError(msg) {
        document.getElementById('anaBody').innerHTML =
            `<div class="ana-empty" style="color:var(--sv-error)">${_esc(msg)}</div>`;
    }

    function _esc(s) {
        return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');
    }

    // Clase CSS de una severidad: solo valores conocidos (lista permitida), nunca texto del motor.
    function _sevCls(s) {
        return (s === 'CRITICO' || s === 'MAYOR' || s === 'MENOR' || s === 'INFO') ? s : 'MENOR';
    }

    function _fileToBase64(file) {
        return new Promise((res, rej) => {
            const r = new FileReader();
            r.onload  = e => res(e.target.result.split(',')[1]);
            r.onerror = rej;
            r.readAsDataURL(file);
        });
    }

    // ── Export CSV ────────────────────────────────────────────────────

    function _exportCSV() {
        if (!_lastResult) return;
        const r = _lastResult;
        const rows = [
            ['Tipo', 'ID / Artículo', 'Descripción / Issue', 'Detalle / Fase', 'Severidad / Score'],
            ...(r.matrix || []).map(m => ['MATRIZ', m.ursId,
                `[${m.tipo}] ${m.description || ''}`,
                `RA:${m.raVinculado}|IQ:${(m.tcIQ||[]).join(';')}|OQ:${(m.tcOQ||[]).join(';')}|PQ:${(m.tcPQ||[]).join(';')}`,
                m.raScore]),
            ...(r.regMatrix || []).map(rq => ['NORMATIVA', `${rq.regulation} ${rq.article}`,
                rq.requirement, rq.gap || 'OK', rq.satisfied ? 'CONFORME' : rq.severity]),
            ...r.gaps.map(g => ['GAP', g.ursId, g.description, g.phase, g.severity]),
            ...r.coherenceIssues.map(c => ['COHERENCIA', c.tcId || '', c.issue, c.docType, c.severity]),
            ...((r.coherenciaPaquete && r.coherenciaPaquete.hallazgos) || []).map(h => ['PAQUETE', h.tipo, h.mensaje, (h.documentos || []).join(' ') + ' | ' + (h.ubicacion || ''), h.severidad]),
            ...(r.cascadeIssues || []).map(ci => ['CASCADA', `${ci.fromDoc}→${ci.toDoc}`, ci.issue, ci.detail, ci.severity]),
            ...r.executionGaps.map(e => ['EJECUCION', e.tcId, e.issue, e.docType, '']),
        ];
        // Un texto que empieza con = + - @ (o tab / retorno) lo ejecutaria una planilla como formula: se
        // le antepone un apostrofo. Los numeros (puntajes) pasan tal cual.
        const celda = v => {
            let t = (v === null || v === undefined) ? '' : String(v);
            if (typeof v !== 'number' && /^[=+\-@\t\r]/.test(t)) t = "'" + t;
            return `"${t.replace(/"/g,'""')}"`;
        };
        const csv = rows.map(row => row.map(celda).join(',')).join('\n');
        const blob = new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = `trazabilidad-${r.projectId}-${new Date().toISOString().slice(0,10)}.csv`;
        a.click();
    }

    // ── API pública ───────────────────────────────────────────────────

    const AnalyticsPanel = {
        open() {
            _buildModal();
            _modal.style.display = 'flex';
        },
        close() {
            if (_modal) _modal.style.display = 'none';
        },
    };

    VS.AnalyticsPanel = AnalyticsPanel;

    // ── Globals que antes vivían en comparison-suite.js ───────────────
    // Trazabilidad → nuevo panel Python
    global.openComparisonMatrix     = () => AnalyticsPanel.open();
    global.closeComparisonMatrix    = () => AnalyticsPanel.close();
    global.exportComparisonMatrixCSV = () => _exportCSV();

    // Diff de versiones → diff-versions.js (sin cambios)
    global.openVersionDiff = () => {
        if (VS.diffVersions && VS.diffVersions.openDiffModal) VS.diffVersions.openDiffModal();
    };

    // Firma & archivado → Suite Firmas (nuevo circuito GxP)
    global.openSignFlow = () => {
        if (typeof openReviewDashboard === 'function') openReviewDashboard();
    };

    // Audit trail → audit-trail.js (sin cambios)
    global.openSuiteAuditTrail = () => {
        if (typeof AuditTrail !== 'undefined' && AuditTrail.showAuditTrailViewer)
            AuditTrail.showAuditTrailViewer();
    };

})(typeof window !== 'undefined' ? window : global);
