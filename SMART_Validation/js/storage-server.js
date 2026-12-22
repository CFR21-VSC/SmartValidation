/**
 * storage-server.js
 * Write-through adapter: persists project snapshots and AI documents to the
 * server-side SQLite database in the background. The primary storage (IndexedDB /
 * localStorage) remains unchanged and continues to work offline or if the server
 * is unavailable.
 *
 * Public API:
 *   VS.Storage.isAvailable()  → true if server responded on last check
 *   VS.Storage.syncSnapshot(projectId, snapshot)  → fire-and-forget
 *   VS.Storage.listProjects()  → Promise<project[]>
 *   VS.Storage.getDocument(projectId, docType)  → Promise<doc|null>
 */

(function (global) {
  "use strict";

  const BASE = "";               // same origin — server.py serves the API
  let _available = false;        // set to true once a successful /api/projects response arrives

  function _showSupersededModal() {
    if (document.getElementById("_smartSessionSuperseded")) return;
    const el = document.createElement("div");
    el.id = "_smartSessionSuperseded";
    el.style.cssText = "position:fixed;inset:0;background:var(--sv-marino);z-index:99999;display:flex;align-items:center;justify-content:center;font-family:var(--sv-fuente);";
    el.innerHTML =
      '<div style="background:var(--sv-superficie);color:var(--sv-texto);border:1px solid var(--sv-linea);border-top:3px solid var(--sv-dorado);padding:36px 32px;border-radius:8px;max-width:380px;text-align:center;">' +
      '<div style="font-size:17px;font-weight:700;margin-bottom:8px;">Sesión reemplazada</div>' +
      '<div style="font-size:14px;color:var(--sv-texto-suave);line-height:1.6;margin-bottom:22px;">Iniciaste sesión desde otro navegador o dispositivo.<br>Tu sesión aquí fue cerrada automáticamente.</div>' +
      '<button onclick="window.SVNav.toTop(\'/session-ended.html\')" style="background:var(--sv-marino);color:var(--sv-superficie);border:1px solid var(--sv-marino);padding:11px 28px;border-radius:6px;font-size:14px;font-weight:600;font-family:inherit;cursor:pointer;width:100%;">Ver detalles de la desconexión</button>' +
      "</div>";
    document.body.appendChild(el);
  }

  /** 401: sesion reemplazada (aviso) o vencida (ingreso). Lo usan _apiFetch y VS.Docs (js/doc-store.js). */
  function _handleUnauthorized(errData) {
    if (errData && errData.code === "SUPERSEDED") { _showSupersededModal(); return; }
    SVNav.toTop("/login.html");
  }

  // ── Internal fetch wrapper ──────────────────────────────────────────────────

  /** Comprime un string a gzip (null si el navegador no soporta CompressionStream: se manda sin comprimir). */
  async function _gzip(txt) {
    try {
      if (typeof CompressionStream === "undefined") return null;
      const stream = new Blob([txt]).stream().pipeThrough(new CompressionStream("gzip"));
      return new Uint8Array(await new Response(stream).arrayBuffer());
    } catch (_) { return null; }
  }

  // Topes de espera (ms). Un pedido que no responde no puede dejar colgado todo lo que depende de él: vencido el tope se corta y
  // se trata como un error de red (el llamador recibe null, igual que si el servidor no estuviera). Las subidas/descargas de
  // imágenes y de instantáneas grandes tienen un tope más largo y explícito.
  const _TOPES = { normal: 30000, grande: 120000, imagenSlot: 150000, sonda: 10000 };
  function _topeDe(path) {
    return /\/(snapshot|evidence|documents|aex-registro|dictamenes)/.test(String(path)) ? _TOPES.grande : _TOPES.normal;
  }

  // Máximo de imágenes individuales en vuelo: al abrir un caso con muchas capturas se pedían todas juntas y el servidor
  // respondía 429 (límite por minuto), dejando huecos de «Imagen no disponible».
  let _imgActivas = 0; const _imgCola = [];
  function _imgSlot(fn) {
    return new Promise((resolve, reject) => {
      const correr = () => {
        _imgActivas++;
        // Un pedido que no termina nunca no puede quedarse con su lugar para siempre: pasado el tope se libera el lugar y quien
        // esperaba recibe null (lo mismo que hoy da un error de red); si el pedido termina más tarde, su resultado se descarta.
        let libre = false;
        const liberar = () => { if (libre) return false; libre = true; clearTimeout(t); _imgActivas--; const sig = _imgCola.shift(); if (sig) sig(); return true; };
        const t = setTimeout(() => { if (liberar()) resolve(null); }, _TOPES.imagenSlot);
        Promise.resolve().then(fn).then((v) => { if (liberar()) resolve(v); }, (e) => { if (liberar()) reject(e); });
      };
      if (_imgActivas < 3) correr(); else _imgCola.push(correr);
    });
  }

  // Subidas de imagen: el servidor da 200 pedidos por minuto en total (compartidos con todo lo demás). Las subidas salen de a
  // pocas a la vez y, cuando el servidor contesta 429, TODAS esperan lo que diga Retry-After antes de seguir (en vez de que
  // cada una insista por su cuenta y se agote el cupo de los demás pedidos, como la lista de proyectos).
  const _MAX_SUBIDAS = 3;
  // Ritmo propio: una subida iniciada cada ~700 ms (unas 85 por minuto como maximo), ademas de las 3 en paralelo. Una subida grande
  // nunca llega sola al tope de 200 pedidos por minuto del servidor, que se comparte con la lista de proyectos y el resto.
  const _GAP_SUBIDAS_MS = 700;
  let _proxSalida = 0;
  let _subActivas = 0; const _subCola = [];
  let _pausaHasta = 0;                     // ms (Date.now) hasta cuando el servidor pidio no insistir
  const _esperaDe = (res) => Math.max(1, Math.min(120, parseFloat(res.headers.get("Retry-After")) || 5));
  function _pausarPor(segundos) { _pausaHasta = Math.max(_pausaHasta, Date.now() + segundos * 1000); }
  async function _esperarPausa() { for (;;) { const f = _pausaHasta - Date.now(); if (f <= 0) return; await new Promise((ok) => setTimeout(ok, f + 50)); } }
  /** Espera el turno de salida: reserva el proximo hueco (uno cada _GAP_SUBIDAS_MS) y respeta la pausa pedida por el servidor. */
  async function _turnoDeSalida() {
    for (;;) {
      await _esperarPausa();
      const ahora = Date.now();
      const t = Math.max(ahora, _proxSalida);
      _proxSalida = t + _GAP_SUBIDAS_MS;
      if (t > ahora) await new Promise((ok) => setTimeout(ok, t - ahora));
      if (_pausaHasta <= Date.now()) return;
    }
  }
  function _tomarCupoSubida() {
    return new Promise((resolve) => {
      const dar = () => { _subActivas++; let libre = false; resolve(() => { if (libre) return; libre = true; _subActivas--; const sig = _subCola.shift(); if (sig) sig(); }); };
      if (_subActivas < _MAX_SUBIDAS) dar(); else _subCola.push(dar);
    });
  }

  // ── Estado de la conexión con el servidor (paso 1.6: reconexión efectiva) ─────────────────────────
  // 'caida' = el último pedido no llegó (error de red o 502/504 del proxy) o el navegador dijo que no hay red. Mientras está
  // caída se sondea /health cada 5 s; apenas responde (o llega cualquier pedido) se pasa a 'ok' y se avisa con el evento
  // `vs:reconectado`, que dispara el envío de todo lo pendiente (sin esperar a que venza ninguna espera creciente).
  let _conexion = "ok";
  let _sonda = null;
  function _emitir(nombre) { try { global.dispatchEvent(new CustomEvent(nombre)); } catch (_) {} }
  function _marcarRed(llega) {
    if (llega) {
      if (_conexion === "caida") {
        _conexion = "ok";
        if (_sonda) { clearInterval(_sonda); _sonda = null; }
        _emitir("vs:reconectado");
      }
    } else if (_conexion === "ok") {
      _conexion = "caida";
      _emitir("vs:sin-conexion");
      if (!_sonda) _sonda = setInterval(_sondear, 5000);
    }
  }
  async function _sondear() {
    try {
      const ctl = new AbortController(); const t = setTimeout(() => ctl.abort(), _TOPES.sonda);
      try { const res = await fetch(BASE + "/health", { cache: "no-store", signal: ctl.signal }); _marcarRed(res.ok); }
      finally { clearTimeout(t); }
    } catch (_) { /* sigue caída */ }
  }
  if (global.addEventListener) {
    global.addEventListener("offline", () => _marcarRed(false));
    global.addEventListener("online", () => { if (_conexion === "caida") _sondear(); });
  }
  // Un 502 o 504 es el proxy diciendo que el servidor no está (por ejemplo, reiniciando): cuenta como conexión caída.
  const _llega = (res) => res.status !== 502 && res.status !== 504;

  // `meta` (opcional): si se pasa, al volver null queda meta.tiempo = true cuando el pedido se cortó por el tope de espera
  // (el servidor pudo haberlo recibido y aplicado) y false cuando no hubo respuesta por falta de red.
  async function _apiFetch(method, path, body, topeMs, meta) {
    const ctl = new AbortController();
    const tope = topeMs || _topeDe(path);
    let reloj = null, vencio = false;
    const armar = () => { clearTimeout(reloj); reloj = setTimeout(() => { vencio = true; ctl.abort(); }, tope); };
    const parar = () => { clearTimeout(reloj); reloj = null; };
    try {
      const opts = {
        method,
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        signal: ctl.signal,
      };
      if (body !== undefined) {
        const txt = JSON.stringify(body);
        const gz = txt.length > 8192 ? await _gzip(txt) : null;
        if (gz) { opts.body = gz; opts.headers["Content-Encoding"] = "gzip"; }
        else opts.body = txt;
      }
      armar();
      let res = await fetch(BASE + path, opts);
      _marcarRed(_llega(res));
      // Límite de peticiones del servidor (429): las lecturas se reintentan respetando Retry-After,
      // en vez de devolver "sin datos" y dejar la pantalla mostrando solo la copia local.
      for (let intento = 1; method === "GET" && res.status === 429 && intento <= 3; intento++) {
        const espera = Math.min(15, parseFloat(res.headers.get("Retry-After")) || 2 * intento);
        parar();   // la espera pedida por el servidor no cuenta contra el tope
        await new Promise((ok) => setTimeout(ok, espera * 1000));
        armar();
        res = await fetch(BASE + path, opts);
      }
      if (res.status === 401) {
        const errData = await res.json().catch(() => ({}));
        _handleUnauthorized(errData);
        return null;
      }
      if (res.status === 429) _pausarPor(_esperaDe(res));   // las subidas de imagen esperan lo que pidio el servidor
      // El 429 del servidor viene sin cuerpo: antes res.json() fallaba y se informaba "servidor no disponible".
      const json = await res.json().catch(() => ({}));
      return { status: res.status, data: json };
    } catch (_) {
      _marcarRed(false);
      if (meta) meta.tiempo = vencio;
      return null;   // server unreachable (o sin respuesta dentro del tope) — caller handles gracefully
    } finally {
      parar();
    }
  }

  // ── Availability probe ──────────────────────────────────────────────────────

  async function _probe() {
    const r = await _apiFetch("GET", "/api/projects");
    _available = !!(r && r.status === 200);
    return _available;
  }

  // ── Public API ──────────────────────────────────────────────────────────────

  const _porTiempo = {};  // projectId -> true si un guardado completo se cortó por tiempo (el servidor pudo haberlo aplicado)
  const _cerrados = {};   // projectId -> true si el servidor dijo que el proyecto esta cerrado: lo cerrado no se edita, no se reintenta
  const _conflicts = {};  // projectId -> true si el servidor rechazó una subida por copia atrasada
  const _inflightImg = {};  // ruta de imagen -> promesa en curso (evita pedir la misma imagen dos veces a la vez)
  const _dqueues = {};    // projectId -> cola de sincronizaciones por diferencias
  const _queues = {};     // projectId -> cola de subidas en vivo (una en vuelo + la última pendiente)
  const _lastSnap = {};   // projectId -> último snapshot descargado
  const _lastRev = {};    // projectId -> revisión del último snapshot descargado


  // ── Sincronización por diferencias (delta) ──────────────────────────────────
  // El cliente guarda la última versión conocida del servidor ("base") y envía solo lo que cambió
  // respecto de ella. El servidor fusiona por elemento y devuelve lo que otras sesiones cambiaron.

  const KINDS = ["tests", "groups", "protocols"];
  const META_KEYS = ["systemInfo", "executor", "projectData", "exportConfig"];

  function _stable(o) {
    if (Array.isArray(o)) return o.map(_stable);
    if (o && typeof o === "object") {
      const r = {};
      Object.keys(o).sort().forEach((k) => { if (k !== "_srev") r[k] = _stable(o[k]); });
      return r;
    }
    return o;
  }
  function _same(a, b) { return JSON.stringify(_stable(a)) === JSON.stringify(_stable(b)); }
  function _clean(o) { return JSON.parse(JSON.stringify(o, (k, v) => (k === "_srev" ? undefined : v))); }
  function _validId(i) { return (typeof i === "string" && i !== "") || typeof i === "number"; }

  /** Cambios de `cur` respecto de `base` (ambos snapshots completos). {} si no hay diferencias. */
  function computeDelta(base, cur) {
    const out = {};
    KINDS.forEach((kind) => {
      const b = new Map(), c = new Map();
      (base[kind] || []).forEach((e) => { if (e && _validId(e.id)) b.set(e.id, e); });
      (cur[kind] || []).forEach((e) => { if (e && _validId(e.id)) c.set(e.id, e); });
      const upsert = [], remove = [];
      c.forEach((e, id) => { const be = b.get(id); if (!be || !_same(be, e)) upsert.push(_clean(e)); });
      b.forEach((_e, id) => { if (!c.has(id)) remove.push(id); });
      if (upsert.length || remove.length) out[kind] = { upsert, remove };
    });
    const meta = {};
    META_KEYS.forEach((k) => { if (k in cur && !_same(base[k], cur[k])) meta[k] = _clean(cur[k]); });
    if (Object.keys(meta).length) out.meta = meta;
    return out;
  }

  /** Snapshot resultante de aplicar lo que cambió en el servidor (serverChanges) sobre `snap`. Función pura. */
  function mergeServerChanges(snap, sc) {
    const out = JSON.parse(JSON.stringify(snap));
    sc = sc || {};
    KINDS.forEach((kind) => {
      const lst = out[kind] || (out[kind] = []);
      (sc[kind] || []).forEach((srv) => {
        const i = lst.findIndex((e) => e && e.id === srv.id);
        if (i >= 0) lst[i] = JSON.parse(JSON.stringify(srv)); else lst.push(JSON.parse(JSON.stringify(srv)));
      });
      const gone = ((sc.removed || {})[kind] || []).map(String);
      out[kind] = lst.filter((e) => !(e && gone.includes(String(e.id))));
    });
    Object.keys(sc.meta || {}).forEach((k) => { out[k] = JSON.parse(JSON.stringify(sc.meta[k])); });
    return out;
  }

  function _hasServerChanges(sc) {
    if (!sc) return false;
    return KINDS.some((k) => (sc[k] || []).length || ((sc.removed || {})[k] || []).length) || Object.keys(sc.meta || {}).length > 0;
  }

  const _bases = {};     // projectId -> { rev, snap }  (última versión conocida del servidor)
  function _loadBase(id) {
    if (_bases[id]) return _bases[id];
    try {
      const raw = localStorage.getItem("_baseSnap_" + id);
      if (raw) { _bases[id] = JSON.parse(raw); return _bases[id]; }
    } catch (_) {}
    return null;
  }
  /**
   * Guarda una clave en localStorage. Si no hay lugar, libera POR ETAPAS y solo hasta que entra (UNA sola implementacion,
   * la usan la copia de trabajo, la revision y la base de sincronizacion):
   *   1. copias automaticas (`vscBackup_*`);
   *   2. bases de sincronizacion de OTROS proyectos;
   *   3. resguardos previos a actualizar (`_localBackup_*`) de OTROS proyectos.
   * Nunca se tocan: `_copiaHuerfana_*` (datos que pueden no estar en el servidor), el `_localBackup_` ni la base del proyecto
   * activo, ni la clave que se esta escribiendo. Devuelve true si quedo guardada; un error que no es de espacio se propaga.
   */
  function _guardarLiberando(clave, valor, activo) {
    const esCuota = (e) => !!e && (e.name === "QuotaExceededError" || e.code === 22 || e.code === 1014);
    const intentar = () => { try { localStorage.setItem(clave, valor); return true; } catch (e) { if (!esCuota(e)) throw e; return false; } };
    if (intentar()) return true;
    const etapas = [
      (k) => k.startsWith("vscBackup_"),
      (k) => k.startsWith("_baseSnap_") && k !== "_baseSnap_" + activo,
      (k) => k.startsWith("_localBackup_") && k !== "_localBackup_" + activo,
    ];
    for (const coincide of etapas) {
      const claves = [];
      try { for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); if (k && k !== clave && coincide(k)) claves.push(k); } } catch (_) {}
      if (!claves.length) continue;
      claves.forEach((k) => { try { localStorage.removeItem(k); } catch (_) {} });
      try { console.info("[almacenamiento] sin lugar en el navegador: se liberaron " + claves.length + " copias de resguardo"); } catch (_) {}
      if (intentar()) return true;
    }
    return false;
  }

  // Revision del servidor por proyecto, SOLO en memoria: mantiene a la sesion en curso al dia aunque no se pueda persistir.
  // La persistida (`_serverRev_`) nunca puede ser mas nueva que la copia de trabajo persistida (`vscTestsData_v3`): si
  // se recarga con una copia vieja y una revision nueva, el siguiente guardado pisaria lo que ya subio la sesion anterior.
  const _revMem = {};
  const _copiaOk = {};   // projectId -> false si el ultimo guardado de la copia de trabajo no entro en el navegador
  let _copiaMem = null;  // { id, texto }: copia de trabajo que no entro en el navegador (ver setCopiaMem)
  const _revCopia = {};  // projectId -> revision persistida que corresponde a la ultima copia de trabajo guardada
  // Revision con la que esta pestana abrio el proyecto: la base de las subidas NO toma una revision que haya persistido OTRA
  // pestana del mismo proyecto (esa pestana subio contenido que esta copia no tiene: usarla pisaria su trabajo).
  const _revInicial = {};
  function _revDeInicio(id) {
    if (_revInicial[id] === undefined) { try { _revInicial[id] = parseFloat(localStorage.getItem(`_serverRev_${id}`)) || 0; } catch (_) { _revInicial[id] = 0; } }
    return _revInicial[id];
  }
  try {
    const _a = localStorage.getItem("vscActiveProjectId");
    if (_a) _revDeInicio(_a);
    // Una escritura ajena de la revision llega por este evento (solo en las OTRAS pestanas): lo anterior es lo que esta pestana conocia.
    window.addEventListener("storage", (e) => {
      if (e && e.key && e.key.indexOf("_serverRev_") === 0 && _revInicial[e.key.slice(11)] === undefined) _revInicial[e.key.slice(11)] = parseFloat(e.oldValue) || 0;
    });
  } catch (_) {}
  /** true si otra pestana modifico este proyecto o abrio otro: esta pestana no sube nada hasta recargarse. */
  function _pestanaAtrasada() {
    try { const P = window.ValidationSuite && window.ValidationSuite.projects; return !!(P && P.pestanaDesactualizada && P.pestanaDesactualizada()); } catch (_) { return false; }
  }
  function _revPersistida(id) { try { return parseFloat(localStorage.getItem(`_serverRev_${id}`)) || 0; } catch (_) { return 0; } }

  /**
   * Registra la revision del servidor sobre la que esta basada esta copia. En memoria siempre (evita el bucle de
   * "copia desactualizada" en esta sesion). En localStorage solo si la copia de trabajo persistida esta al dia
   * (o si `forzar`, cuando la copia ya se escribio: adoptRev).
   */
  function _guardarRev(id, rev, forzar, alDia) {
    const r = Number(rev) || 0;
    if (_revCopia[id] === undefined) _revCopia[id] = _revPersistida(id);   // al abrir, la persistida corresponde a la copia persistida
    if (r > (_revMem[id] || 0)) _revMem[id] = r;
    if (_copiaOk[id] === false && !forzar) return false;
    try {
      if (_guardarLiberando(`_serverRev_${id}`, String(_revMem[id] || r), id)) {
        // `alDia`: el contenido de esa revision ya esta en la copia de trabajo persistida (subida propia sin cambios ajenos)
        if (alDia || forzar) _revCopia[id] = _revMem[id] || r;
        return true;
      }
    } catch (_) {}
    try { console.warn("[sync] sin lugar en el navegador para la revision de " + id + ": queda solo en memoria"); } catch (_) {}
    return false;
  }
  function _saveBase(id, rev, snap, forzar, alDia) {
    const b = { rev: Number(rev) || 0, snap: _sinDocs(snap) };
    _bases[id] = b;
    // Primero la revision (dato chico): que la base no entre no debe dejar la revision atrasada.
    _guardarRev(id, b.rev, forzar, alDia);
    if (_copiaOk[id] === false && !forzar) return;   // la base en disco no puede ir por delante de la copia de trabajo
    let ok = false;
    try { ok = _guardarLiberando("_baseSnap_" + id, JSON.stringify(b), id); } catch (_) {}
    if (ok) return;
    // No entra: se trabaja sin base (guardado completo con la revision correcta), nunca con una base vieja.
    try { localStorage.removeItem("_baseSnap_" + id); } catch (_) {}
    try { console.warn("[sync] sin lugar en el navegador para la base de sincronizacion de " + id + ": se guarda completo"); } catch (_) {}
  }
  function _clearBase(id) {
    delete _bases[id];
    try { localStorage.removeItem("_baseSnap_" + id); } catch (_) {}
  }

  /** Indice de documentos para el snapshot: {type, code} por entrada. El contenido viaja solo por la API de documentos (VS.Docs). */
  function _docsIndex(list) {
    return (Array.isArray(list) ? list : [])
      .filter((e) => e && typeof e === "object" && e.type && e.code)
      .map((e) => ({ type: e.type, code: e.code }));
  }
  /** Copia del snapshot sin el contenido de los documentos (lo que se manda y lo que se guarda como base). */
  function _sinDocs(snap) {
    if (!snap || typeof snap !== "object" || !("packageDocs" in snap)) return snap;
    return Object.assign({}, snap, { packageDocs: _docsIndex(snap.packageDocs) });
  }

  /** Tras un guardado cortado por tiempo y un 409 en el reintento: relee lo que tiene el servidor y lo compara con lo que se
   *  intentaba guardar. {rev, updated_at} si es exactamente lo mismo; false si difiere; null si no se pudo consultar. */
  async function _verificarGuardado(projectId, snapshot) {
    const r = await _apiFetch("GET", `/api/projects/${encodeURIComponent(projectId)}/snapshot`);
    if (!r) return null;
    if (r.status !== 200 || !r.data || !r.data.ok || !r.data.snapshot) return false;
    if (!_same(_sinDocs(_clean(r.data.snapshot)), _sinDocs(_clean(snapshot)))) return false;
    return { rev: Number(r.data.rev) || 0, updated_at: r.data.updated_at };
  }

  /** Avisa a la pantalla con qué categoría GAMP quedó el proyecto en el servidor (si la respuesta la trae). Solo avisa: no toca revisiones ni conflictos. */
  function _avisarCategoria(projectId, data) {
    if (!data || !data.gamp_category) return;
    try { window.dispatchEvent(new CustomEvent("vs:categoria-gamp", { detail: { projectId, categoria: data.gamp_category, origen: data.gamp_origen || null } })); } catch (_) {}
  }

  /** El servidor rechazo un cambio porque el proyecto esta cerrado: se avisa UNA vez y no se vuelve a intentar en esta sesion. */
  function _marcarCerrado(projectId, r) {
    if (!r || r.status !== 409 || !r.data || r.data.reason !== "proyecto_cerrado") return false;
    if (!_cerrados[projectId]) {
      _cerrados[projectId] = true;
      try { window.dispatchEvent(new CustomEvent("vs:proyecto-cerrado", { detail: { projectId } })); } catch (_) {}
    }
    return true;
  }
  const _RESP_CERRADO = () => ({ status: 409, data: { ok: false, reason: "proyecto_cerrado", sinReintento: true } });

  function _postSnapshot(projectId, snapshot, projectName, baseRev, contentId) {
    if (_pestanaAtrasada()) return Promise.resolve({ status: 0, data: { ok: false, stale: true } });
    if (_cerrados[projectId]) return Promise.resolve(_RESP_CERRADO());
    // Conflicto ya detectado para este proyecto: no seguir intentando hasta que el usuario
    // baje la versión del servidor (evita insistir en cada autoguardado).
    if (_conflicts[projectId]) return Promise.resolve({ status: 409, data: { ok: false, conflict: true } });
    const body = { snapshot: _sinDocs(snapshot), baseRev: Number(baseRev) || 0 };
    if (projectName) body.projectName = String(projectName);
    if (contentId) body.contentProjectId = String(contentId);   // proyecto al que pertenece el contenido (el servidor lo contrasta con la ruta)
    const meta = {};
    return _apiFetch("POST", `/api/projects/${encodeURIComponent(projectId)}/snapshot`, body, undefined, meta)
      .then(async (r) => {
        if (_marcarCerrado(projectId, r)) return r;
        if (!r && meta.tiempo) _porTiempo[projectId] = true;   // sin respuesta POR TIEMPO: el servidor pudo haberlo aplicado
        if (r && r.status === 409 && r.data && r.data.conflict && _porTiempo[projectId]) {
          // Un guardado anterior de este proyecto se cortó por tiempo: este 409 puede ser el eco de ese mismo guardado.
          // Solo se da por guardado si el servidor tiene EXACTAMENTE lo que se intenta guardar; si no, es conflicto.
          try { window.dispatchEvent(new CustomEvent("vs:guardado-verificando", { detail: { projectId } })); } catch (_) {}
          const v = await _verificarGuardado(projectId, snapshot);
          if (v === null) return null;   // no se pudo consultar: sin veredicto, se reintenta (nunca se declara éxito sin comprobar)
          delete _porTiempo[projectId];
          if (v) r = { status: 200, data: { ok: true, rev: v.rev, updated_at: v.updated_at, verificado: true } };
        } else if (r) {
          delete _porTiempo[projectId];
        }
        if (r && r.status === 409 && r.data && r.data.conflict) {
          _conflicts[projectId] = true;
          try { window.dispatchEvent(new CustomEvent("vs:snapshot-conflict", { detail: { projectId } })); } catch (_) {}
          return r;
        }
        if (r && r.data && r.data.ok) {
          _available = true;
          try {
            const ts = (r.data.updated_at || (Date.now() / 1000));
            localStorage.setItem(`_myLastUpload_${projectId}`, String(ts));
            // Actualizar siempre: el banner "Actualizar" solo aparece cuando OTRO usuario sube cambios.
            localStorage.setItem(`_serverSyncFrom_${projectId}`, String(ts));
          } catch (_) {}
          if (r.data.rev) _saveBase(projectId, r.data.rev, _clean(snapshot), false, true);   // el contenido es el enviado: la copia ya lo tiene
          _avisarCategoria(projectId, r.data);
        }
        return r;
      }).catch(() => null);
  }

  /** Un ciclo de sincronización de un proyecto: por diferencias si hay base, completo si no. */
  async function _syncOnce(projectId, snapshot, projectName, force, contentId) {
    if (_pestanaAtrasada()) return { status: 0, data: { ok: false, stale: true } };
    if (_cerrados[projectId]) return _RESP_CERRADO();
    const base = _loadBase(projectId);
    const rev = Storage.getBaseRev(projectId);
    if (!base || !base.snap || Math.abs(base.rev - rev) > 1e-6) {
      return _postSnapshot(projectId, snapshot, projectName, rev, contentId);   // sin base: guardado completo estricto
    }
    const delta = computeDelta(base.snap, snapshot);
    if (!force && !Object.keys(delta).length) return { status: 200, data: { ok: true, noop: true } };
    const r = await _apiFetch("POST", `/api/projects/${encodeURIComponent(projectId)}/snapshot/delta`,
                              Object.assign({ baseRev: base.rev, changes: delta }, contentId ? { contentProjectId: String(contentId) } : {}));
    if (!r) return null;
    if (_marcarCerrado(projectId, r)) return r;
    if (r.status === 409 && r.data && r.data.needFull) {
      _clearBase(projectId);
      return _postSnapshot(projectId, snapshot, projectName, rev, contentId);
    }
    if (r.status === 422 && r.data && r.data.violations) {
      // El servidor rechazó el cambio por violar las reglas de finalización (p. ej. carpeta finalizada con pruebas abiertas).
      try { window.dispatchEvent(new CustomEvent("vs:sync-rejected", { detail: { projectId, violations: r.data.violations } })); } catch (_) {}
      return r;
    }
    if (r.status === 200 && r.data && r.data.ok) {
      _available = true;
      const sc = r.data.serverChanges || {};
      // El servidor ahora tiene: lo que envié (menos lo rechazado) + lo de otras sesiones. Esa es la nueva base.
      // alDia solo si no trajo nada de otras sesiones (si trajo, la copia local todavia no lo tiene: lo guarda saveToStorage despues)
      const _ajeno = _hasServerChanges(sc) || (r.data.conflicts || []).length > 0;
      // Si trajo algo ajeno, la revision y la base quedan SOLO en memoria hasta que saveToStorage guarde la copia con eso
      // aplicado (copiaLocalGuardada las persiste). Persistirlas ya dejaba, si la pestana se cerraba en ese lapso, una
      // revision nueva sobre una copia vieja: al reabrir, lo ajeno se leia como cambio propio y se revertia sin aviso.
      if (_ajeno) { if (_revCopia[projectId] === undefined) _revCopia[projectId] = _revPersistida(projectId); _copiaOk[projectId] = false; }
      _saveBase(projectId, r.data.rev, _clean(mergeServerChanges(snapshot, sc)), false, !_ajeno);
      try {
        localStorage.setItem(`_myLastUpload_${projectId}`, String(r.data.updated_at || r.data.rev));
        localStorage.setItem(`_serverSyncFrom_${projectId}`, String(r.data.updated_at || r.data.rev));
      } catch (_) {}
      const conflicts = r.data.conflicts || [];
      if (_hasServerChanges(sc) || conflicts.length) {
        try { window.dispatchEvent(new CustomEvent("vs:server-changes", { detail: { projectId, serverChanges: sc, conflicts } })); } catch (_) {}
      }
      _avisarCategoria(projectId, r.data);
    }
    return r;
  }

  // ── Imágenes de evidencia: subida confirmada con huella ────────────────────────────────────────────
  // El navegador sube la captura TAL CUAL y manda la huella (SHA-256) de lo que envía. El servidor la verifica contra lo que
  // recibió, valida el tipo real y comprime UNA vez, sin pérdida, con el mejor método (igual para todos los navegadores).
  // Responde dos huellas: `sha256_recibido` (la de lo enviado) y `sha256` (la de lo guardado, la canónica). La imagen queda
  // "confirmada" solo si `sha256_recibido` coincide con la calculada acá; `sha256` pasa a ser la huella de la evidencia.
  const _prepMemo = new Map();             // imagen (texto) -> promesa de su preparación: la huella se calcula una sola vez

  function _hex(u8) { let s = ""; for (let i = 0; i < u8.length; i++) s += u8[i].toString(16).padStart(2, "0"); return s; }
  // SHA-256 de respaldo (solo si el navegador no ofrece crypto.subtle, que exige https o localhost): sin él la imagen
  // no se podría confirmar con huella. Es el algoritmo estándar; se prueba contra node en tests/ui.
  const _K256 = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2]);
  function _sha256Js(u8) {
    const h = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
    const largo = u8.length, total = ((largo + 9 + 63) >> 6) << 6;
    const m = new Uint8Array(total); m.set(u8); m[largo] = 0x80;
    const dv = new DataView(m.buffer);
    dv.setUint32(total - 8, Math.floor(largo / 0x20000000)); dv.setUint32(total - 4, (largo << 3) >>> 0);
    const w = new Uint32Array(64), rotr = (x, n) => (x >>> n) | (x << (32 - n));
    for (let o = 0; o < total; o += 64) {
      for (let i = 0; i < 16; i++) w[i] = dv.getUint32(o + i * 4);
      for (let i = 16; i < 64; i++) {
        const a = w[i - 15], b = w[i - 2];
        w[i] = (w[i - 16] + (rotr(a, 7) ^ rotr(a, 18) ^ (a >>> 3)) + w[i - 7] + (rotr(b, 17) ^ rotr(b, 19) ^ (b >>> 10))) >>> 0;
      }
      let [a, b, c, d, e, f, g, hh] = h;
      for (let i = 0; i < 64; i++) {
        const t1 = (hh + (rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25)) + ((e & f) ^ (~e & g)) + _K256[i] + w[i]) >>> 0;
        const t2 = ((rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) >>> 0;
        hh = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
      }
      h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
    }
    let out = ""; for (let i = 0; i < 8; i++) out += h[i].toString(16).padStart(8, "0");
    return out;
  }
  async function _sha256Bytes(u8) {
    if (global.crypto && global.crypto.subtle) return _hex(new Uint8Array(await global.crypto.subtle.digest("SHA-256", u8)));
    return _sha256Js(u8);
  }

  /** Tipo REAL por la firma de los bytes (no por lo que diga el texto): 'image/png' | 'image/jpeg' | 'image/webp' | null. */
  function _tipoPorFirma(u8) {
    if (u8.length >= 8 && u8[0] === 0x89 && u8[1] === 0x50 && u8[2] === 0x4e && u8[3] === 0x47) return "image/png";
    if (u8.length >= 3 && u8[0] === 0xff && u8[1] === 0xd8 && u8[2] === 0xff) return "image/jpeg";
    if (u8.length >= 12 && u8[0] === 0x52 && u8[1] === 0x49 && u8[2] === 0x46 && u8[3] === 0x46 &&
        u8[8] === 0x57 && u8[9] === 0x45 && u8[10] === 0x42 && u8[11] === 0x50) return "image/webp";
    return null;
  }

  function _dataUriABytes(uri) {
    if (typeof uri !== "string" || !uri.startsWith("data:")) return null;
    const i = uri.indexOf(",");
    if (i < 0 || !/;base64$/i.test(uri.slice(0, i))) return null;
    try {
      const bin = atob(uri.slice(i + 1));
      const u8 = new Uint8Array(bin.length);
      for (let k = 0; k < bin.length; k++) u8[k] = bin.charCodeAt(k);
      return u8;
    } catch (_) { return null; }
  }

  function _bytesADataUri(u8, mime) {
    return new Promise((ok, mal) => {
      const r = new FileReader();
      r.onload = () => ok(r.result); r.onerror = () => mal(r.error);
      r.readAsDataURL(new Blob([u8], { type: mime }));
    });
  }

  /** Prepara una imagen para subirla: {bytes, mime, sha256, dataUri, original}. NO se recomprime: se sube tal cual (la
   *  compresión la hace el servidor, una sola vez). Se memoriza por imagen: reintentos y guardados repetidos no vuelven a
   *  calcular la huella. */
  function _preparar(entrada) {
    const esTexto = typeof entrada === "string";
    if (esTexto && _prepMemo.has(entrada)) return _prepMemo.get(entrada);
    const p = (async () => {
      let u8 = null;
      if (esTexto) u8 = _dataUriABytes(entrada);
      else if (entrada && typeof entrada.arrayBuffer === "function") u8 = new Uint8Array(await entrada.arrayBuffer());
      if (!u8 || !u8.length) throw new Error("imagen_ilegible");
      const mime = _tipoPorFirma(u8) || "application/octet-stream";
      const sha256 = await _sha256Bytes(u8);
      const dataUri = esTexto ? entrada : await _bytesADataUri(u8, mime);
      return { bytes: u8, mime, sha256, dataUri, original: u8.length };
    })();
    if (esTexto) {
      if (_prepMemo.size >= 16) _prepMemo.delete(_prepMemo.keys().next().value);
      _prepMemo.set(entrada, p);
      p.catch(() => { _prepMemo.delete(entrada); });
      // la imagen ya preparada se reconoce también por su propio texto: volver a prepararla no hace nada
    }
    return p;
  }

  /** PUT/POST binario (misma política de 401 que _apiFetch). null si no se pudo contactar al servidor. */
  async function _apiBinary(method, path, body, headers) {
    const liberar = await _tomarCupoSubida();   // de a pocas en paralelo
    try {
      for (let intento = 0; ; intento++) {
        await _turnoDeSalida();                 // ritmo propio y, si el servidor pidio esperar (429), no se sale hasta que pase
        const ctl = new AbortController();
        const reloj = setTimeout(() => ctl.abort(), _TOPES.grande);   // subida de imagen: tope largo y explícito
        try {
          const res = await fetch(BASE + path, { method, credentials: "include", headers, body, signal: ctl.signal });
          _marcarRed(_llega(res));
          if (res.status === 429 && intento < 3) { _pausarPor(_esperaDe(res)); continue; }   // se espera Retry-After y se reintenta
          if (res.status === 429) _pausarPor(_esperaDe(res));
          if (res.status === 401) {
            const errData = await res.json().catch(() => ({}));
            _handleUnauthorized(errData);
            return null;
          }
          const json = await res.json().catch(() => ({}));
          return { status: res.status, data: json };
        } catch (_) { _marcarRed(false); return null; }
        finally { clearTimeout(reloj); }
      }
    } finally { liberar(); }
  }

  const Storage = {
    isAvailable() { return _available; },

    /** Topes de espera en ms (modificables: las pruebas los acortan). */
    _topes: _TOPES,


    /** 'ok' | 'caida': estado de la conexión con el servidor según el último pedido. */
    conexion() { return _conexion; },
    /** Sondea ya (sin esperar los 5 s): lo usa la pantalla cuando el navegador dice que volvió la red. */
    sondearAhora() { return _sondear(); },

    /**
     * Push snapshot to server. Returns a Promise — awaitable when called from createNew()
     * so the project appears on the server before reload. Also safe as fire-and-forget.
     */
    syncSnapshot(projectId, snapshot, projectName, baseRev, contentId) {
      if (!projectId || !snapshot) return Promise.resolve(null);
      // Reintento encolado: lleva la revisión de cuando se guardó, se envía tal cual (sin fusionar con otras).
      if (baseRev !== undefined && baseRev !== null) return _postSnapshot(projectId, snapshot, projectName, Number(baseRev), contentId);
      // Subida "en vivo": una sola en vuelo por proyecto. Si llegan más mientras tanto, solo importa la
      // última, que se envía al terminar la actual con la revisión ya actualizada. Sin esto, dos subidas
      // seguidas salían con la misma base y la segunda se chocaba con la primera (conflicto falso).
      const q = _queues[projectId] || (_queues[projectId] = { busy: false, next: null, waiters: [] });
      if (q.busy) {
        q.next = { snapshot, projectName, contentId };
        return new Promise((res) => q.waiters.push(res));
      }
      q.busy = true;
      return (async () => {
        let cur = { snapshot, projectName, contentId }, r = null;
        try {
          for (;;) {
            r = await _postSnapshot(projectId, cur.snapshot, cur.projectName, Storage.getBaseRev(projectId), cur.contentId);
            if (!q.next || (r && r.status === 409)) break;
            cur = q.next; q.next = null;
          }
        } finally {
          q.busy = false; q.next = null;
          const w = q.waiters; q.waiters = [];
          w.forEach((f) => f(r));
        }
        return r;
      })();
    },

    /**
     * Sincroniza el proyecto con el servidor (por diferencias si hay base). Una sola operación en vuelo por
     * proyecto; las que llegan mientras tanto se reducen a la última. `force` consulta aunque no haya cambios
     * locales (para traer lo que cambió en otras sesiones).
     */
    syncProject(projectId, snapshot, projectName, opts) {
      if (!projectId || !snapshot) return Promise.resolve(null);
      const force = !!(opts && opts.force);
      const q = _dqueues[projectId] || (_dqueues[projectId] = { busy: false, next: null, waiters: [] });
      if (q.busy) {
        q.next = { snapshot, projectName, force: force || (q.next && q.next.force), contentId: opts && opts.contentProjectId };
        return new Promise((res) => q.waiters.push(res));
      }
      q.busy = true;
      return (async () => {
        let cur = { snapshot, projectName, force, contentId: opts && opts.contentProjectId }, r = null;
        try {
          for (;;) {
            r = await _syncOnce(projectId, cur.snapshot, cur.projectName, cur.force, cur.contentId);
            if (!q.next || (r && r.status === 409)) break;
            cur = q.next; q.next = null;
          }
        } finally {
          q.busy = false; q.next = null;
          const w = q.waiters; q.waiters = [];
          w.forEach((f) => f(r));
        }
        return r;
      })();
    },

    hasDeltaBase(projectId) {
      const b = _loadBase(projectId);
      return !!(b && b.snap && Math.abs(b.rev - Storage.getBaseRev(projectId)) <= 1e-6);
    },

    computeDelta, mergeServerChanges,

    /** Revisión del servidor sobre la que está basada la copia local (0 = nunca bajó/subió). */
    getBaseRev(projectId) {
      // La de memoria cubre lo que no se pudo persistir en esta sesion; la de inicio, lo que ya tenia la pestana al abrir.
      return Math.max(_revDeInicio(projectId), _revMem[projectId] || 0);
    },


    /**
     * Adopta como base la copia del servidor (revisión + snapshot) cuando YA se aplicó a lo local.
     * Sin argumentos usa la del último getSnapshot; switchTo pasa la que guardó la entrada de IndexedDB.
     */
    adoptRev(projectId, rev, snap) {
      const r = (rev !== undefined) ? Number(rev) : _lastRev[projectId];
      if (!r) return;
      const sn = snap || (_lastRev[projectId] === r ? _lastSnap[projectId] : null);
      // Se adopta DESPUES de escribir la copia de trabajo (writeSnapshot, que lanza si no entra): la revision se persiste siempre.
      _copiaOk[projectId] = true;
      if (sn) _saveBase(projectId, r, _clean(sn), true);
      else { _clearBase(projectId); _guardarRev(projectId, r, true); }
      delete _conflicts[projectId];
      delete _cerrados[projectId];            // la copia se alineo con el servidor: si sigue cerrado, el proximo rechazo lo vuelve a marcar
    },

    /** El servidor ya dijo (en esta sesion) que el proyecto esta cerrado: la pantalla no ofrece acciones locales que el servidor rechazaria. */
    estaCerrado(projectId) { return !!_cerrados[projectId]; },

    takeLastRev(projectId) { return _lastRev[projectId] || 0; },

    hasConflict(projectId) { return !!_conflicts[projectId]; },

    /**
     * La copia de trabajo (vscTestsData_v3) del proyecto quedo guardada (true) o no entro en el navegador (false). Mientras
     * no este guardada, las revisiones nuevas viven solo en memoria: la persistida nunca queda mas nueva que la copia
     * persistida (si se recarga asi, sale el aviso de version nueva y se baja del servidor, sin perder nada). Cuando una
     * copia posterior entra, se persiste la revision (y la base) de memoria.
     */
    copiaLocalGuardada(projectId, guardada) {
      if (!projectId) return;
      const antes = _copiaOk[projectId];
      if (_revCopia[projectId] === undefined) _revCopia[projectId] = _revPersistida(projectId);
      _copiaOk[projectId] = !!guardada;
      if (guardada) {
        if (antes === false && _revMem[projectId]) {
          const b = _bases[projectId];
          if (b && Math.abs(b.rev - _revMem[projectId]) <= 1e-6) _saveBase(projectId, b.rev, b.snap, true);
          else _guardarRev(projectId, _revMem[projectId], true);
        }
        _revCopia[projectId] = _revPersistida(projectId);
      } else if (_revPersistida(projectId) > _revCopia[projectId] + 1e-9) {
        // La revision ya se persistio (la respuesta del servidor llego antes de este guardado) pero la copia que le
        // corresponde no entro: se vuelve a la revision de la ultima copia guardada. Al recargar se avisa y se baja.
        try { localStorage.setItem(`_serverRev_${projectId}`, String(_revCopia[projectId])); } catch (_) {}
      }
    },

    /**
     * Copia de trabajo EN MEMORIA de un proyecto cuando no entro en localStorage (navegador lleno): es lo que se sube al
     * servidor en lugar de la copia vieja de disco. Va ligada al id del proyecto: nunca se entrega bajo otro id.
     */
    setCopiaMem(projectId, texto) { _copiaMem = (projectId && typeof texto === "string") ? { id: projectId, texto } : null; },
    getCopiaMem(projectId) { return (_copiaMem && _copiaMem.id === projectId) ? _copiaMem.texto : null; },
    clearCopiaMem() { _copiaMem = null; },

    /** Guarda una clave en localStorage liberando resguardos por etapas hasta que entra (ver _guardarLiberando). */
    guardarLiberando(clave, valor, activo) { return _guardarLiberando(clave, valor, activo); },

    /** Suelta la base de sincronizacion de un proyecto (si la copia esta desactualizada, esa base ya no sirve y ocupa lugar). */
    liberarBase(projectId) { _clearBase(projectId); },

    /** Revisión vigente en el servidor (consulta liviana, sin snapshot). null si no se pudo consultar. */
    async getRev(projectId) {
      const r = await _apiFetch("GET", `/api/projects/${encodeURIComponent(projectId)}/rev`);
      if (!r || r.status !== 200 || !r.data || !r.data.ok) return null;
      return Number(r.data.rev) || 0;
    },

    /** {rev, docsSig} vigentes en el servidor (consulta liviana). null si no se pudo consultar. */
    async getRevInfo(projectId) {
      const r = await _apiFetch("GET", `/api/projects/${encodeURIComponent(projectId)}/rev`);
      if (!r || r.status !== 200 || !r.data || !r.data.ok) return null;
      return { rev: Number(r.data.rev) || 0, docsSig: r.data.docs_sig === undefined || r.data.docs_sig === null ? "" : String(r.data.docs_sig) };
    },

    /**
     * Pedido a las rutas de agentes y de la descripción del proyecto: arma `/api/projects/<id><subruta>`.
     * `subruta` empieza con "/" (por ejemplo "/agentes/estado" o "/descripcion"). Devuelve {status, data} o null si no hubo red.
     */
    agentes(projectId, metodo, subruta, cuerpo, topeMs) {
      return _apiFetch(metodo, `/api/projects/${encodeURIComponent(projectId)}${subruta}`, cuerpo, topeMs);
    },

    /** Pedido a las rutas de la ficha del sistema: arma `/api/projects/<id>/ficha<subruta>` ("" o "/revisiones", "/propuesta"). */
    ficha(projectId, metodo, subruta, cuerpo, topeMs) {
      return _apiFetch(metodo, `/api/projects/${encodeURIComponent(projectId)}/ficha${subruta || ""}`, cuerpo, topeMs);
    },

    /** Comprime un texto a gzip (null si el navegador no puede). Lo usa VS.Docs para los PUT de documentos. */
    gzip: _gzip,

    /** Manejo comun del 401 (ver _handleUnauthorized). */
    handleUnauthorized: _handleUnauthorized,

    async listProjects() {
      const r = await _apiFetch("GET", "/api/projects");
      if (!r || r.status !== 200) return [];
      _available = true;
      return r.data.projects || [];
    },

    /** Registra en el servidor el último proyecto abierto por este usuario (un navegador nuevo lo abre solo). */
    setLastProject(projectId) {
      return _apiFetch("POST", "/api/me/last-project", { projectId }).catch(() => null);
    },

    /** Como listProjects pero distingue "el servidor no respondió" de "no hay proyectos": {ok, status, projects}. */
    async listProjectsStrict() {
      const r = await _apiFetch("GET", "/api/projects");
      if (!r || r.status !== 200 || !r.data) return { ok: false, status: r ? r.status : 0, projects: [] };
      _available = true;
      return { ok: true, status: 200, projects: r.data.projects || [] };
    },

    // Compatibilidad: los documentos se leen y escriben con VS.Docs (js/doc-store.js, API por codigo).
    // Con varios documentos del mismo tipo, estas tres operan sobre el primero por codigo.
    async _docsDelTipo(projectId, docType) {
      const l = await global.VS.Docs.list(projectId);
      if (!l.ok) return null;
      const T = String(docType).toUpperCase();
      return l.documents.filter((d) => String(d.doc_type).toUpperCase() === T)
        .sort((a, b) => String(a.code).localeCompare(String(b.code)));
    },

    async getDocument(projectId, docType) {
      const Docs = global.VS && global.VS.Docs;
      if (!Docs) return null;
      const mine = await Storage._docsDelTipo(projectId, docType);
      if (!mine || !mine.length) return null;
      const g = await Docs.get(projectId, mine[0].doc_type, mine[0].code);
      if (!g.ok) return null;
      return Object.assign({}, g.doc, { content: g.content, json_data: g.doc.json_data !== undefined ? g.doc.json_data : g.content });
    },

    async listDocuments(projectId) {
      const r = await _apiFetch(
        "GET",
        `/api/projects/${encodeURIComponent(projectId)}/documents`
      );
      if (!r || r.status !== 200) return [];
      return r.data.documents || [];
    },

    async saveDocument(projectId, docType, content, status) {
      const Docs = global.VS && global.VS.Docs;
      if (!Docs || !content || typeof content !== "object") return false;
      const mine = await Storage._docsDelTipo(projectId, docType);
      if (!mine) return false;
      const first = mine[0];
      const code = first ? first.code
        : ((content.document && content.document.code) || (content.package && content.package.code) || String(docType).toUpperCase());
      const entry = { type: String(docType).toUpperCase(), code, serverCode: code, data: content, serverRev: first ? first.rev : 0 };
      const r = await Docs.save(projectId, entry);
      return !!(r && r.ok);
    },

    async deleteDocument(projectId, docType) {
      const Docs = global.VS && global.VS.Docs;
      if (!Docs) return false;
      const mine = await Storage._docsDelTipo(projectId, docType);
      if (!mine || !mine.length) return false;
      const r = await Docs.remove(projectId, { type: String(docType).toUpperCase(), code: mine[0].code });
      return !!(r && r.ok);
    },

    async deleteProject(projectId) {
      const r = await _apiFetch(
        "DELETE",
        `/api/projects/${encodeURIComponent(projectId)}`
      );
      return !!(r && r.data && r.data.ok);
    },

    /** Recupera el snapshot guardado en el servidor para restaurar IndexedDB. */
    async getSnapshot(projectId) {
      const r = await _apiFetch(
        "GET",
        `/api/projects/${encodeURIComponent(projectId)}/snapshot`
      );
      if (!r || r.status !== 200 || !r.data.ok) return null;
      _available = true;
      _lastRev[projectId] = r.data.rev || 0;
      _lastSnap[projectId] = r.data.snapshot || null;
      return r.data.snapshot || null;
    },

    /** Prepara una imagen para subirla (huella de lo que se envía): {bytes, mime, sha256, dataUri}. Rechaza si no se puede leer. */
    prepararEvidencia(entrada) { return _preparar(entrada); },

    /**
     * Sube UNA imagen en binario y la da por confirmada solo si el servidor devuelve la misma huella que calculó el navegador.
     * `entrada`: data URI o Blob. rawImageId es el ID local (sin prefijo).
     * Devuelve null si no hay proyecto o no se pudo contactar al servidor; si no, {status, ok, sha256, data, dataUri, creada}:
     * `ok` es true solo con 200/201 y huella igual; `data.ok` y `status` tienen el mismo sentido que en uploadEvidence.
     * Un servidor sin la ruta nueva (404/405 sin motivo) cae al POST JSON de antes.
     */
    async putEvidence(rawImageId, entrada, projectId) {
      if (!rawImageId || !entrada) return null;
      const projId = projectId || (global.ValidationSuite && global.ValidationSuite.projects &&
                      global.ValidationSuite.projects.getActiveId()) || null;
      if (!projId) return null;
      const compoundId = (projId + "_" + rawImageId).replace(/[^a-zA-Z0-9_-]/g, "_").substring(0, 300);
      let prep;
      try { prep = await _preparar(entrada); }
      catch (_) {
        return { status: 415, ok: false, data: { ok: false, reason: "imagen_ilegible", error: "La imagen no se pudo leer: no se envió." } };
      }
      const huella = prep.sha256;
      const ruta = `/api/projects/${encodeURIComponent(projId)}/evidence/${encodeURIComponent(compoundId)}`;
      let r = await _apiBinary("PUT", ruta + "/file", prep.bytes, { "Content-Type": prep.mime, "X-Content-SHA256": huella });
      if (r && (r.status === 404 || r.status === 405) && !(r.data && r.data.reason)) {
        // Servidor sin la ruta binaria (vuelta atrás de versión): el POST JSON de siempre.
        r = await _apiFetch("POST", ruta, { data: prep.dataUri });
      }
      if (!r) return null;
      const d = r.data || {};
      const aceptada = (r.status === 200 || r.status === 201) && d.ok === true;
      // Un servidor sin la compresión (vuelta atrás) devuelve solo `sha256` = lo recibido: se acepta igual.
      const recibida = String(d.sha256_recibido || d.sha256 || "").toLowerCase();
      if (aceptada && recibida === huella) {
        const guardada = typeof d.sha256 === "string" && /^[0-9a-f]{64}$/i.test(d.sha256) ? d.sha256.toLowerCase() : huella;
        // `sha256` = huella de lo GUARDADO (canónica); `sha256Enviada` = la de lo que se envió.
        return { status: r.status, ok: true, sha256: guardada, sha256Enviada: huella, data: d, dataUri: prep.dataUri, creada: r.status === 201 };
      }
      if (aceptada) {
        // El servidor dice haber recibido otra cosa: NO se confirma (se reintenta y se ve en la bandeja).
        return { status: r.status, ok: false, sha256: huella, dataUri: prep.dataUri, data: { ok: false, reason: "huella_distinta",
          error: "El servidor no confirmó la misma imagen que se envió (la huella no coincide)." } };
      }
      return { status: r.status, ok: false, sha256: huella, data: d, dataUri: prep.dataUri };
    },

    /** Sube una imagen al servidor (compatibilidad: delega en putEvidence). Retorna Promise con {status, data} o null. */
    uploadEvidence(rawImageId, base64data, projectId) {
      return Storage.putEvidence(rawImageId, base64data, projectId).catch(() => null);
    },

    /** Deja en la auditoría del servidor el rastro de un AEX generado (el PDF no se guarda). El usuario lo pone el servidor. */
    registrarAex(projectId, registro) {
      if (!projectId) return Promise.resolve(null);
      return _apiFetch("POST", `/api/projects/${encodeURIComponent(projectId)}/aex-registro`, registro).catch(() => null);
    },

    /** Índice liviano de las imágenes del proyecto {compoundId: {sha256, size}} (sin los datos). null si el servidor no lo soporta. */
    async fetchEvidenceIndex(projectId) {
      const r = await _apiFetch("GET", `/api/projects/${encodeURIComponent(projectId)}/evidence?index=1`);
      if (!r || r.status !== 200 || !r.data || !r.data.ok || !r.data.index) return null;
      return r.data.index;
    },

    /** Historia de custodia de las evidencias del proyecto (solo lectura): {eventos, evidencias:{compoundId:{creada, creada_por}}}. null si el servidor no la ofrece o no hay permiso. */
    async fetchEvidenceHistoria(projectId) {
      const r = await _apiFetch("GET", `/api/projects/${encodeURIComponent(projectId)}/evidence-historia`);
      if (!r || r.status !== 200 || !r.data || !r.data.ok || !Array.isArray(r.data.eventos)) return null;
      return { eventos: r.data.eventos, evidencias: r.data.evidencias || {}, truncado: !!r.data.truncado };
    },

    /** Dictámenes de protocolo confirmados por el administrador: {protocolId: {valor, propuesto, comentario, base, porNombre, cuando}}. null si no se pudo consultar (sin red, sin permiso o servidor viejo). */
    async fetchDictamenes(projectId) {
      const r = await _apiFetch("GET", `/api/projects/${encodeURIComponent(projectId)}/dictamenes`);
      if (!r || r.status !== 200 || !r.data || !r.data.ok || !r.data.dictamenes || typeof r.data.dictamenes !== "object") return null;
      return r.data.dictamenes;
    },

    /** Confirma el dictamen de un protocolo (solo administrador del proyecto). Cuerpo: {valor, propuesto, comentario, base}. Devuelve {status, data} o null si no se pudo contactar al servidor. */
    confirmarDictamen(projectId, protocolId, cuerpo) {
      return _apiFetch("POST", `/api/projects/${encodeURIComponent(projectId)}/dictamenes/${encodeURIComponent(protocolId)}`, cuerpo).catch(() => null);
    },

    /** Varias imágenes en UNA petición (máx 25): {compoundId: data URI | null}. null si el servidor no soporta lotes. */
    async fetchEvidenceBatchByCompoundIds(projectId, compoundIds) {
      const r = await _apiFetch("POST", `/api/projects/${encodeURIComponent(projectId)}/evidence/batch`, { ids: compoundIds });
      if (!r || r.status !== 200 || !r.data || !r.data.ok) return null;
      return r.data.results || {};
    },

    /** Descarga una imagen por su compoundId completo (el que devuelve el índice). */
    async fetchEvidenceByCompoundId(projectId, compoundId) {
      const r = await _apiFetch("GET", `/api/projects/${encodeURIComponent(projectId)}/evidence/${encodeURIComponent(compoundId)}`);
      if (!r || r.status !== 200 || !r.data || !r.data.ok) return null;
      return r.data.data || null;
    },

    /** Descarga una imagen de evidencia del servidor como data URL. rawImageId es el ID local. */
    async fetchEvidence(rawImageId) {
      const projId = (global.ValidationSuite && global.ValidationSuite.projects &&
                      global.ValidationSuite.projects.getActiveId()) || null;
      if (!projId) return null;
      const compoundId = (projId + "_" + rawImageId).replace(/[^a-zA-Z0-9_-]/g, "_").substring(0, 300);
      const path = `/api/projects/${encodeURIComponent(projId)}/evidence/${encodeURIComponent(compoundId)}`;
      if (_inflightImg[path]) return _inflightImg[path];
      const p = (async () => {
        for (let attempt = 0; attempt < 3; attempt++) {
          const r = await _imgSlot(() => _apiFetch("GET", path));      // como mucho 3 imágenes a la vez: no se dispara el límite de peticiones
          if (r && r.status === 200 && r.data && r.data.ok) return r.data.data || null;
          if (r && r.status === 404) return null;                       // no existe: reintentar no sirve (y cuenta contra el límite)
          if (attempt < 2) await new Promise(res => setTimeout(res, 1500 * (attempt + 1)));
        }
        return null;
      })();
      _inflightImg[path] = p;
      p.then(() => { delete _inflightImg[path]; }, () => { delete _inflightImg[path]; });
      return p;
    },

    /** Descarga TODAS las imágenes de un proyecto del servidor. */
    async fetchAllEvidence(projectId) {
      const r = await _apiFetch("GET",
        `/api/projects/${encodeURIComponent(projectId)}/evidence`
      );
      if (!r || r.status !== 200 || !r.data.ok) return {};
      return r.data.images || {};
    },

    /**
     * Descarga múltiples imágenes del servidor.
     * rawIds: array de IDs locales (sin prefijo). Retorna {rawId: "data:..." | null}.
     */
    async fetchEvidenceBatch(rawIds) {
      if (!rawIds || !rawIds.length) return {};
      const projId = (global.ValidationSuite && global.ValidationSuite.projects &&
                      global.ValidationSuite.projects.getActiveId()) || null;
      if (!projId) return {};
      const result = {};
      const compound = (rawId) => (projId + "_" + rawId).replace(/[^a-zA-Z0-9_-]/g, "_").substring(0, 300);
      // Por lotes de 25 (solo las pedidas). Antes se bajaba el volcado de TODAS las imágenes del proyecto
      // para quedarse con unas pocas.
      let ok = true;
      for (let i = 0; i < rawIds.length && ok; i += 25) {
        const grupo = rawIds.slice(i, i + 25);
        const res = await this.fetchEvidenceBatchByCompoundIds(projId, grupo.map(compound));
        if (!res) { ok = false; break; }
        grupo.forEach((rawId) => { result[rawId] = res[compound(rawId)] || null; });
      }
      if (ok) return result;
      const all = await this.fetchAllEvidence(projId);   // servidor sin lotes: comportamiento anterior
      for (const rawId of rawIds) result[rawId] = all[compound(rawId)] || null;
      return result;
    },

    /** Borra una imagen del servidor (R2 + DB). rawImageId es el ID local (sin prefijo). */
    async deleteEvidence(rawImageId) {
      // Devuelve {ok, status?, reason?, error?}: ok=true si el servidor confirmo (o no habia nada que borrar, 404) o si
      // no hay proyecto de servidor; ok=false si lo rechazo (409 finalizado, 403...) o no se pudo contactar.
      if (!rawImageId) return { ok: true, local: true };
      const projId = (global.ValidationSuite && global.ValidationSuite.projects &&
                      global.ValidationSuite.projects.getActiveId()) || null;
      if (!projId) return { ok: true, local: true };
      const compoundId = (projId + "_" + rawImageId).replace(/[^a-zA-Z0-9_-]/g, "_").substring(0, 300);
      const r = await _apiFetch("DELETE",
        `/api/projects/${encodeURIComponent(projId)}/evidence/${encodeURIComponent(compoundId)}`
      ).catch(() => null);
      if (!r) return { ok: false, red: true, error: "No se pudo contactar con el servidor: la evidencia no se eliminó." };
      if ((r.data && r.data.ok) || r.status === 404) return { ok: true };
      const d = r.data || {};
      return { ok: false, status: r.status, reason: d.reason, error: d.error || ("El servidor rechazó el borrado (HTTP " + r.status + ").") };
    },

    /** Borra TODAS las imágenes y ejecuciones del proyecto del servidor (R2 + DB). */
    async deleteAllEvidence(projectId) {
      if (!projectId) return;
      return _apiFetch("DELETE",
        `/api/projects/${encodeURIComponent(projectId)}/evidence`
      ).catch(() => null);
    },
  };

  // Expose under VS namespace (matches existing pattern)
  global.VS = global.VS || {};
  global.VS.Storage = Storage;
  // SHA-256 de unos bytes (crypto.subtle o, sin él, el de respaldo): lo usan también las exportaciones ZIP para sus huellas.
  Storage.sha256Bytes = _sha256Bytes;

  // Probe on load — non-blocking
  _probe();

  // ── Session heartbeat ────────────────────────────────────────────────────────
  // Verifica cada 30 s que la sesión siga activa. Si fue reemplazada (SUPERSEDED)
  // redirige de inmediato a session-ended.html sin esperar una acción del usuario.
  (function _startHeartbeat() {
    const INTERVAL_MS = 30000;
    async function _beat() {
      if (window.SVVista && !window.SVVista.visible()) return;   // la clasica no esta a la vista: se retoma al volver
      try {
        const res = await fetch("/auth/session", {
          method: "GET",
          credentials: "include",
        });
        if (res.status === 401) {
          const body = await res.json().catch(() => ({}));
          if (body && body.code === "SUPERSEDED") {
            SVNav.toTop("/session-ended.html");
          }
          // 401 sin SUPERSEDED = no autenticado normalmente, dejar al handler existente
        }
      } catch (_) {
        // Sin conexión — ignorar, el usuario verá el error cuando haga algo
      }
    }
    setInterval(_beat, INTERVAL_MS);
    if (window.SVVista) window.SVVista.alVolver(_beat);
  })();
})(window);
