/**
 * coherencia-bloqueos.js — VS.Coherencia
 * Texto y lista de los "bloqueos de coherencia" (identificadores mal formados o duplicados, riesgos fuera de
 * escala) que calcula el motor de análisis. Los usa el panel de trazabilidad y el aviso de guardado.
 *
 * Aviso de guardado: cuando el servidor se niega a CREAR un documento nuevo por estos bloqueos
 * (409, reason "bloqueos_de_coherencia"; no es el conflicto de versión) se abre una ventana con la lista.
 * Todo el texto entra por textContent, nunca por innerHTML.
 */
(function (global) {
  "use strict";

  const VS = global.VS = global.VS || {};
  const MSG_MOTIVO = "Hay identificadores mal formados o duplicados en los documentos anteriores del proyecto, y eso frena la creación de este documento.";

  function _t(v) { return v === undefined || v === null ? "" : String(v); }

  function textoBloqueo(b) {
    const doc = _t(b && b.documento);
    const valor = _t(b && b.valor);
    const sug = _t(b && b.sugerencia);
    switch (b && b.tipo) {
      case "id_mal_formado":
        return "«" + valor + "» está mal escrito" + (doc ? " en " + doc : "") +
          (sug ? "; debería ser «" + sug + "»." : ". Corregilo a mano: no se puede deducir cuál es.");
      case "id_duplicado":
        return "«" + valor + "» está repetido" + (doc ? " en " + doc : "") + ".";
      case "riesgo_fuera_de_escala":
        return "Riesgo fuera de la escala declarada" + (doc ? " en " + doc : "") + ": " + valor + ".";
      default:
        return [doc, valor].filter(Boolean).join(": ") || "Problema de coherencia sin detalle.";
    }
  }

  /** <ul> con un <li> por bloqueo (textContent). `clase` opcional para estilos. */
  function listaBloqueos(bloqueos, clase) {
    const ul = global.document.createElement("ul");
    if (clase) ul.className = clase;
    (Array.isArray(bloqueos) ? bloqueos : []).forEach((b) => {
      const li = global.document.createElement("li");
      li.textContent = textoBloqueo(b);
      ul.appendChild(li);
    });
    return ul;
  }

  VS.Coherencia = { textoBloqueo, listaBloqueos, MSG_MOTIVO };

  // El texto del motivo en los avisos y en la lista "documentos sin guardar" (que viven en logica-modular.js).
  const motivoOriginal = global._vsMotivoTexto;
  if (typeof motivoOriginal === "function") {
    global._vsMotivoTexto = function (reason) {
      return reason === "bloqueos_de_coherencia" ? MSG_MOTIVO : motivoOriginal.apply(this, arguments);
    };
  }

  // Ventana con la lista, una sola vez por fallo nuevo.
  global.addEventListener("vs:docs-sync", (ev) => {
    const fallos = ((ev && ev.detail && ev.detail.failed) || []).filter(
      (f) => f && f.reason === "bloqueos_de_coherencia" && f.first !== false);
    fallos.forEach((f) => {
      if (typeof global._vsVentana !== "function") return;
      const nodos = [];
      const p = global.document.createElement("p");
      p.className = "drp-dialog-docs-parrafo";
      p.textContent = "No se creó el documento «" + _t(f.code) + "». Corregí estos identificadores y volvé a guardar. " +
        "Esto frena la generación del próximo documento:";
      nodos.push(p, listaBloqueos(f.blockingIssues, "coherencia-bloqueos-lista"));
      global._vsVentana({
        titulo: "Hay que corregir identificadores antes de crear este documento",
        nodos,
        botones: [{ texto: "Entendido", valor: "ok", clase: "drp-dialog-btn-ok", id: "coherenciaBloqueosCerrar" }],
        porEscape: "ok",
      });
    });
  });
})(typeof window !== "undefined" ? window : this);
