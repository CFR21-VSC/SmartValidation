/**
 * doc-store.js — VS.Docs
 * Cliente de la API de documentos del servidor (/api/projects/{id}/documents/...).
 * Sin DOM, sin avisos: devuelve resultados y emite el evento window 'vs:docs-sync'.
 *
 * Campos que agrega a cada entrada de packageDocs:
 *   serverRev, serverCode, serverHash,
 *   conflict {currentRev, at, hash, updatedBy, updatedAt, deleted}   (otra persona guardo o borro el documento)
 *   blocked  {reason, hash, error, at, blockingIssues?}   (el servidor lo rechaza por un motivo permanente: no se reintenta
 *                                         mientras el contenido tenga la misma huella)
 *   retry    {reason, error, fails, nextAt}   (fallo transitorio: se reintenta con espera creciente)
 */
(function (global) {
  "use strict";

  global.VS = global.VS || {};
  const BASE = "";
  const Docs = {};   // se completa al final (sessionExpired la usa _req)

  // Motivos por los que reintentar no sirve de nada hasta que cambie algo (el contenido, o el estado en Firmas).
  const PERMANENTES = ["aprobado", "too_large", "type_mismatch", "invalid_code", "code_taken", "multi_disabled", "multi_firmas", "ambiguous", "bloqueos_de_coherencia", "proyecto_cerrado"];
  const ESPERAS_MIN = [1, 2, 5, 10];   // espera entre reintentos de un fallo transitorio; el ultimo valor es el tope
  const _ahora = () => (typeof Docs.now === "function" ? Docs.now() : Date.now());

  // ── Huella (solo para detectar cambios; no es de integridad) ────────────────
  function _stable(v) {
    if (v === null || typeof v !== "object") return JSON.stringify(v === undefined ? null : v);
    if (Array.isArray(v)) return "[" + v.map(_stable).join(",") + "]";
    return "{" + Object.keys(v).filter((k) => k !== "_srev").sort()
      .map((k) => JSON.stringify(k) + ":" + _stable(v[k])).join(",") + "}";
  }
  function hash(obj) {
    const s = _stable(obj);
    let h1 = 0xdeadbeef, h2 = 0x41c6ce57;
    for (let i = 0; i < s.length; i++) {
      const ch = s.charCodeAt(i);
      h1 = Math.imul(h1 ^ ch, 2654435761);
      h2 = Math.imul(h2 ^ ch, 1597334677);
    }
    h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
    h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
    return (4294967296 * (2097151 & h2) + (h1 >>> 0)).toString(36);
  }
  function isDirty(entry) {
    return !entry.serverHash || hash(entry.data) !== entry.serverHash;
  }

  // ── HTTP ────────────────────────────────────────────────────────────────────
  async function _req(method, path, body) {
    let res;
    try {
      const opts = { method, credentials: "include", headers: { "Content-Type": "application/json" } };
      if (body !== undefined) {
        const txt = JSON.stringify(body);
        opts.body = txt;
        // Mismo mecanismo que storage-server.js (_apiFetch): gzip sobre 8 KB si el navegador puede.
        const St = global.VS && global.VS.Storage;
        if (txt.length > 8192 && St && typeof St.gzip === "function") {
          const gz = await St.gzip(txt).catch(() => null);
          if (gz) { opts.body = gz; opts.headers["Content-Encoding"] = "gzip"; }
        }
      }
      res = await global.fetch(BASE + path, opts);
    } catch (_) {
      return { ok: false, status: 0, reason: "network", error: "No se pudo conectar con el servidor." };
    }
    const json = await res.json().catch(() => ({}));
    if (res.status >= 200 && res.status < 300 && json && json.ok !== false) return { ok: true, status: res.status, json };
    if (res.status === 401) {
      // Sesion vencida o reemplazada: el manejo (ir al ingreso / aviso de sesion reemplazada) es el de storage-server.js.
      // Lo local queda intacto (entradas sucias): se sube cuando el usuario vuelva a ingresar.
      Docs.sessionExpired = true;
      try { const St = global.VS && global.VS.Storage; if (St && typeof St.handleUnauthorized === "function") St.handleUnauthorized(json); } catch (_) { /* sin avisos */ }
    }
    const f = {
      ok: false, status: res.status,
      reason: (json && json.reason) || (res.status === 401 ? "unauthorized" : "error"),
      error: (json && json.error) || "El servidor rechazó el pedido.",
    };
    if (json && typeof json.current_rev === "number") f.currentRev = json.current_rev;
    if (json && Array.isArray(json.codes)) f.codes = json.codes;
    if (json && json.updated_by) f.updatedBy = json.updated_by;
    if (json && json.updated_at) f.updatedAt = json.updated_at;
    if (json && Array.isArray(json.blockingIssues)) f.blockingIssues = json.blockingIssues;   // bloqueos_de_coherencia
    return f;
  }

  const _base = (pid) => "/api/projects/" + encodeURIComponent(pid) + "/documents";
  const _url = (pid, type, code) =>
    _base(pid) + "/" + encodeURIComponent(String(type).toUpperCase()) + "?code=" + encodeURIComponent(code);

  // ── API ─────────────────────────────────────────────────────────────────────
  async function list(projectId) {
    const r = await _req("GET", _base(projectId));
    if (!r.ok) return r;
    return { ok: true, documents: r.json.documents || [], docsSig: r.json.docs_sig };
  }

  async function get(projectId, type, code) {
    const r = await _req("GET", _url(projectId, type, code));
    if (!r.ok) return r;
    const d = r.json.document || {};
    return { ok: true, doc: d, content: d.content !== undefined ? d.content : d.json_data };
  }

  async function save(projectId, entry, opts) {
    const code = entry.serverCode || entry.code;
    const expectedRev = (opts && opts.expectedRev !== undefined) ? opts.expectedRev
      : (entry.serverRev !== undefined ? entry.serverRev : 0);
    const enviado = entry.data;
    const r = await _req("PUT", _url(projectId, entry.type, code), { content: enviado, expectedRev });
    if (!r.ok) {
      if (r.reason === "conflict") entry.conflict = { currentRev: r.currentRev, at: _ahora(), hash: hash(enviado), updatedBy: r.updatedBy, updatedAt: r.updatedAt };
      return r;
    }
    const j = r.json;
    entry.serverRev = j.rev;
    entry.serverCode = j.code || code;
    entry.code = entry.serverCode;
    entry.serverHash = hash(enviado);
    _limpiarMarcas(entry);
    return { ok: true, id: j.id, code: entry.code, rev: j.rev, changed: j.changed, created: j.created };
  }

  function _limpiarMarcas(e) { delete e.conflict; delete e.blocked; delete e.retry; }

  // Lo que quedo sin subir y por que (para la lista "Sin guardar" y para decidir si se reintenta).
  function _estado(e) {
    if (e.conflict) return { state: "conflict", reason: e.conflict.deleted ? "not_found" : "conflict", updatedBy: e.conflict.updatedBy, updatedAt: e.conflict.updatedAt, deleted: !!e.conflict.deleted };
    if (e.blocked && e.blocked.hash === hash(e.data)) return { state: "blocked", reason: e.blocked.reason, error: e.blocked.error, blockingIssues: e.blocked.blockingIssues };
    if (e.retry) return { state: "retry", reason: e.retry.reason, error: e.retry.error, nextAt: e.retry.nextAt, fails: e.retry.fails };
    return { state: "pending" };
  }
  function pending(entries) {
    return entries.filter((e) => _elegible(e) && isDirty(e)).map((e) => Object.assign({ code: e.code, type: e.type, title: e.title, entry: e }, _estado(e)));
  }
  // "Reintentar ahora": olvida bloqueos y esperas (los conflictos no: esos se resuelven en su ventana).
  function retryNow(entries) {
    let n = 0;
    entries.forEach((e) => {
      if (_elegible(e) && isDirty(e) && (e.blocked || e.retry)) { delete e.blocked; delete e.retry; n++; }
    });
    return n;
  }
  // Registra el motivo de un fallo y devuelve si es la primera vez (el aviso sale una sola vez).
  function _anotarFallo(e, r) {
    if (r.reason === "conflict") return true;
    if (r.reason === "not_found") {
      e.conflict = { currentRev: null, deleted: true, at: _ahora(), hash: hash(e.data) };
      return true;
    }
    if (PERMANENTES.indexOf(r.reason) >= 0) {
      const nuevo = !(e.blocked && e.blocked.reason === r.reason);
      e.blocked = { reason: r.reason, hash: hash(e.data), error: r.error, at: _ahora() };
      if (r.blockingIssues) e.blocked.blockingIssues = r.blockingIssues;
      delete e.retry;
      return nuevo;
    }
    const fails = ((e.retry && e.retry.fails) || 0) + 1;
    const min = ESPERAS_MIN[Math.min(fails - 1, ESPERAS_MIN.length - 1)];
    e.retry = { reason: r.reason, error: r.error, fails, nextAt: _ahora() + min * 60000 };
    return fails === 1;
  }

  // ── Resolucion de conflictos (ventana de la pagina clasica) ───────────────────
  const _infoDe = (d) => ({ rev: d.rev, updatedBy: d.updated_by, updatedAt: d.updated_at, title: d.title, code: d.code });

  // Estado actual del documento en el servidor: {ok, rev, updatedBy, updatedAt, content} o {ok:false, reason}.
  async function inspect(projectId, entry) {
    const g = await get(projectId, entry.type, entry.serverCode || entry.code);
    if (!g.ok) return g;
    return Object.assign({ ok: true, content: g.content, doc: g.doc }, _infoDe(g.doc));
  }

  // Reemplaza la copia local por la del servidor (el rescate de la copia local lo descarga quien llama, antes).
  async function adoptServer(projectId, entry) {
    const g = await get(projectId, entry.type, entry.serverCode || entry.code);
    if (!g.ok) return g;
    if (g.content === undefined || g.content === null) return { ok: false, reason: "error", error: "El servidor no devolvió el contenido." };
    _aplicar(entry, g.doc, g.content);
    return { ok: true, rev: g.doc.rev };
  }

  // "Guardar la mia encima": lee la rev actual y guarda con expectedRev = esa rev. Si el servidor cambio de nuevo
  // desde lo que el usuario vio (shownRev), no guarda y devuelve reason "changed" con el conflicto actualizado.
  async function overwrite(projectId, entry, opts) {
    const i = await inspect(projectId, entry);
    if (!i.ok) return i;
    const shownRev = opts && opts.shownRev;
    const marcar = (rev, by, at) => { entry.conflict = { currentRev: rev, at: _ahora(), hash: hash(entry.data), updatedBy: by, updatedAt: at }; };
    if (shownRev !== undefined && shownRev !== null && i.rev !== shownRev) {
      marcar(i.rev, i.updatedBy, i.updatedAt);
      return { ok: false, reason: "changed", rev: i.rev, updatedBy: i.updatedBy, updatedAt: i.updatedAt };
    }
    const r = await save(projectId, entry, { expectedRev: i.rev });
    if (r.ok) return r;
    if (r.reason === "conflict") {
      marcar(r.currentRev, r.updatedBy, r.updatedAt);
      return { ok: false, reason: "changed", rev: r.currentRev, updatedBy: r.updatedBy, updatedAt: r.updatedAt };
    }
    if (r.reason === "not_found") return r;
    _anotarFallo(entry, r);
    return r;
  }

  // Documento borrado en el servidor: volver a crearlo con la copia local.
  async function recreate(projectId, entry) {
    const r = await save(projectId, entry, { expectedRev: 0 });
    if (!r.ok && r.reason !== "conflict") _anotarFallo(entry, r);
    return r;
  }

  async function remove(projectId, entry) {
    const r = await _req("DELETE", _url(projectId, entry.type, entry.serverCode || entry.code));
    if (r.ok || r.status === 404) return { ok: true };
    return r;
  }

  async function docsSig(projectId) {
    const r = await _req("GET", "/api/projects/" + encodeURIComponent(projectId) + "/rev");
    return r.ok && r.json.docs_sig !== undefined ? r.json.docs_sig : null;
  }

  function _elegible(e) {
    return e && e.type !== "PEOPLE" && e.data !== undefined && e.data !== null;
  }
  function _emit(projectId, res) {
    if (!res.saved.length && !res.failed.length && !res.conflicts.length) return;
    try {
      if (typeof global.CustomEvent === "function" && global.dispatchEvent)
        global.dispatchEvent(new global.CustomEvent("vs:docs-sync", { detail: Object.assign({ projectId }, res) }));
    } catch (_) { /* sin avisos */ }
  }

  // ── Subida: una corrida por proyecto; si llegan más, se reduce a la última ──
  const _sync = {};
  async function _runSync(projectId, entries) {
    const res = { saved: [], failed: [], conflicts: [], skipped: [] };
    for (const e of entries.slice()) {
      if (!_elegible(e)) continue;
      // Una sola huella por documento y corrida (la de isDirty y la de abajo eran la misma cuenta).
      const h = hash(e.data);
      if (e.serverHash && h === e.serverHash) { delete e.blocked; delete e.retry; continue; }
      if (e.conflict && e.conflict.hash === h) { res.conflicts.push(e.code); continue; }
      // Rechazado por un motivo permanente con este mismo contenido: no se reintenta. Si el usuario lo modifica, una vez mas.
      if (e.blocked && e.blocked.hash === h) { res.skipped.push({ code: e.code, reason: e.blocked.reason }); continue; }
      // Fallo transitorio: espera creciente, no un pedido por cada autoguardado.
      if (e.retry && e.retry.nextAt > _ahora()) { res.skipped.push({ code: e.code, reason: e.retry.reason }); continue; }
      const code = e.code;
      const r = await save(projectId, e);
      if (r.ok) res.saved.push(e.code);
      else {
        const primera = _anotarFallo(e, r);
        if (e.conflict && (r.reason === "conflict" || r.reason === "not_found")) res.conflicts.push(code);
        else res.failed.push({ code, reason: r.reason, error: r.error, first: primera, type: e.type, blockingIssues: r.blockingIssues });
      }
    }
    _emit(projectId, res);
    return res;
  }
  function syncPackage(projectId, entries) {
    const st = _sync[projectId] || (_sync[projectId] = { running: false, pending: null });
    if (st.running) {
      return new Promise((resolve) => {
        if (st.pending) { st.pending.entries = entries; st.pending.waiters.push(resolve); }
        else st.pending = { entries, waiters: [resolve] };
      });
    }
    st.running = true;
    return (async () => {
      let res = await _runSync(projectId, entries);
      while (st.pending) {
        const p = st.pending; st.pending = null;
        const r2 = await _runSync(projectId, p.entries);
        p.waiters.forEach((w) => w(r2));
      }
      st.running = false;
      return res;
    })().catch((err) => { st.running = false; throw err; });
  }

  // ── Bajada ──────────────────────────────────────────────────────────────────
  const _UP = (t) => String(t || "").toUpperCase();   // el servidor puede traer tipos en minuscula en datos viejos

  function _aplicar(e, s, content) {
    e.data = content;
    e.type = _UP(s.doc_type || e.type);
    e.title = s.title; e.fileName = s.file_name; e.version = s.doc_version;
    e.serverRev = s.rev; e.serverCode = s.code; e.code = s.code;
    e.serverHash = hash(content);
    _limpiarMarcas(e);
  }

  async function pull(projectId, entries) {
    const rep = { updated: [], removed: [], uploaded: [], adopted: [], rescued: [], conflicts: [], failed: [] };
    const l = await list(projectId);
    if (!l.ok) { rep.failed.push({ code: "*", reason: l.reason, error: l.error }); return rep; }

    const aplicar = _aplicar;

    // 1) Emparejar cada documento del servidor con su entrada local.
    const pares = l.documents.map((s) => {
      const e = entries.find((x) => x.type !== "PEOPLE" && x.serverRev !== undefined && (x.serverCode || x.code) === s.code)
        || entries.find((x) => x.type !== "PEOPLE" && x.serverRev === undefined && x.code === s.code);
      return { s, e };
    });

    // 2) Contenidos que hacen falta, con un maximo de 4 pedidos a la vez.
    const necesita = ({ s, e }) => !e || e.serverRev === undefined || s.rev > e.serverRev;
    const traidos = new Map();
    const cola = pares.filter(necesita);
    const trabajador = async () => {
      while (cola.length) {
        const { s } = cola.shift();
        traidos.set(s.code, await get(projectId, s.doc_type, s.code));
      }
    };
    await Promise.all(Array.from({ length: Math.min(4, cola.length) }, trabajador));
    const traer = (s) => {
      const g = traidos.get(s.code);
      if (!g || !g.ok || g.content === undefined || g.content === null) {
        rep.failed.push({ code: s.code, reason: g ? g.reason : "error", error: g ? g.error : "No se pudo traer el documento." });
        return null;
      }
      return g.content;
    };

    const vistos = new Set();
    for (const { s, e } of pares) {
      if (!e) {
        const content = traer(s);
        if (content === null) continue;
        entries.push({ type: _UP(s.doc_type), code: s.code, version: s.doc_version, title: s.title, data: content,
          fileName: s.file_name, loadedAt: new Date().toISOString(), serverRev: s.rev, serverCode: s.code, serverHash: hash(content) });
        rep.updated.push(s.code);
        continue;
      }
      vistos.add(e);
      if (e.serverRev !== undefined) {
        if (s.rev > e.serverRev) {
          const content = traer(s);
          if (content === null) continue;
          // Se evalua DESPUES de traer el contenido: el usuario pudo editar mientras tanto.
          const hd = _elegible(e) ? hash(e.data) : null;
          if (_elegible(e) && (!e.serverHash || hd !== e.serverHash)) {
            e.conflict = { currentRev: s.rev, at: _ahora(), hash: hd, updatedBy: s.updated_by, updatedAt: s.updated_at };
            rep.conflicts.push(s.code);
          } else {
            aplicar(e, s, content);
            rep.updated.push(s.code);
          }
        }
        continue;
      }
      // copia local anterior a este esquema (sin serverRev)
      const content = traer(s);
      if (content === null) continue;
      const hc = hash(content);
      if (hash(e.data) === hc) {
        e.serverRev = s.rev; e.serverCode = s.code; e.serverHash = hc;
        e.type = _UP(e.type);
        rep.adopted.push(s.code);
      } else {
        rep.rescued.push({ code: e.code, data: e.data, reason: "distinta" });
        aplicar(e, s, content);
        rep.updated.push(s.code);
      }
    }

    // Una subida en vuelo puede estar dando de alta justo ahora un documento que esta lista (tomada antes) no trae:
    // en ese caso no se quita nada.
    const subiendo = !!(_sync[projectId] && _sync[projectId].running);
    for (const e of entries.slice()) {
      if (vistos.has(e) || e.type === "PEOPLE" || !_elegible(e)) continue;
      if (e.serverRev !== undefined) {
        if (subiendo) continue;
        if (l.documents.some((s) => s.code === (e.serverCode || e.code))) continue;
        // Otra persona lo borro. Si tenia cambios mios sin subir, no se pierden: quedan para descargar como archivo.
        if (isDirty(e)) rep.rescued.push({ code: e.code, data: e.data, reason: "borrada" });
        entries.splice(entries.indexOf(e), 1);
        rep.removed.push(e.code);
      } else if (!l.documents.some((s) => s.code === e.code)) {
        const code = e.code;
        const r = await save(projectId, e, { expectedRev: 0 });
        if (r.ok) rep.uploaded.push(e.code);
        else rep.failed.push({ code, reason: r.reason, error: r.error });
      }
    }
    return rep;
  }

  Object.assign(Docs, { noteFailure: _anotarFallo, hash, isDirty, list, get, save, remove, syncPackage, pull, docsSig,
    pending, retryNow, inspect, adoptServer, overwrite, recreate, PERMANENTES });
  global.VS.Docs = Docs;
})(typeof window !== "undefined" ? window : this);
