/**
 * doc-store.js — VS.Docs
 * Cliente de la API de documentos del servidor (/api/projects/{id}/documents/...).
 * Sin DOM, sin avisos: devuelve resultados y emite el evento window 'vs:docs-sync'.
 *
 * Campos que agrega a cada entrada de packageDocs:
 *   serverRev, serverCode, serverHash, conflict {currentRev, at, hash}
 */
(function (global) {
  "use strict";

  global.VS = global.VS || {};
  const BASE = "";
  const Docs = {};   // se completa al final (sessionExpired la usa _req)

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
      if (r.reason === "conflict") entry.conflict = { currentRev: r.currentRev, at: Date.now(), hash: hash(enviado) };
      return r;
    }
    const j = r.json;
    entry.serverRev = j.rev;
    entry.serverCode = j.code || code;
    entry.code = entry.serverCode;
    entry.serverHash = hash(enviado);
    delete entry.conflict;
    return { ok: true, id: j.id, code: entry.code, rev: j.rev, changed: j.changed, created: j.created };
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
    const res = { saved: [], failed: [], conflicts: [] };
    for (const e of entries.slice()) {
      if (!_elegible(e) || !isDirty(e)) continue;
      if (e.conflict && e.conflict.hash === hash(e.data)) { res.conflicts.push(e.code); continue; }
      const code = e.code;
      const r = await save(projectId, e);
      if (r.ok) res.saved.push(e.code);
      else if (r.reason === "conflict") res.conflicts.push(code);
      else res.failed.push({ code, reason: r.reason, error: r.error });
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

  async function pull(projectId, entries) {
    const rep = { updated: [], removed: [], uploaded: [], adopted: [], rescued: [], conflicts: [], failed: [] };
    const l = await list(projectId);
    if (!l.ok) { rep.failed.push({ code: "*", reason: l.reason, error: l.error }); return rep; }

    const aplicar = (e, s, content) => {
      e.data = content;
      e.type = _UP(s.doc_type || e.type);
      e.title = s.title; e.fileName = s.file_name; e.version = s.doc_version;
      e.serverRev = s.rev; e.serverCode = s.code; e.code = s.code;
      e.serverHash = hash(content);
      delete e.conflict;
    };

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
          if (_elegible(e) && isDirty(e)) {
            e.conflict = { currentRev: s.rev, at: Date.now(), hash: hash(e.data) };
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
      if (hash(e.data) === hash(content)) {
        e.serverRev = s.rev; e.serverCode = s.code; e.serverHash = hash(content);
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

  Object.assign(Docs, { hash, isDirty, list, get, save, remove, syncPackage, pull, docsSig });
  global.VS.Docs = Docs;
})(typeof window !== "undefined" ? window : this);
