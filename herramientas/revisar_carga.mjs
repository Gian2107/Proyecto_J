// Uso: node herramientas/revisar_carga.mjs <carpeta del proyecto> [pantalla.html]
// Lo corre tests/test_pantallas.py (también en GitHub).
// Carga los scripts de una pantalla en orden, como el navegador, con una página «falsa»:
// si un archivo usa al cargarse algo que todavía no existe, aparece como ReferenceError.
import vm from "node:vm";
import { readFileSync } from "node:fs";

const raiz = process.argv[2];
const pantalla = process.argv[3] || "index.html";   // archivo dentro de static/
const html = readFileSync(`${raiz}/static/${pantalla}`, "utf8");
const scripts = [...html.matchAll(/<script src="(\/recursos\/[^"]+)"><\/script>/g)].map(m => m[1]);

// Un objeto que acepta cualquier cosa: propiedades, llamadas, new… (document, window, elementos)
const comodin = () => new Proxy(function () {}, {
  get: (_t, p) => p === Symbol.toPrimitive ? () => 0 : p === "then" ? undefined : p === Symbol.iterator ? [][Symbol.iterator].bind([]) : comodin(),
  apply: () => comodin(),
  construct: () => comodin(),
  set: () => true,
});
const contexto = vm.createContext({
  document: comodin(), window: comodin(), navigator: comodin(), location: comodin(), localStorage: comodin(),
  sessionStorage: comodin(), history: comodin(), screen: comodin(), matchMedia: comodin(), console,
  fetch: () => new Promise(() => {}), setTimeout, clearTimeout, setInterval, clearInterval,
  requestAnimationFrame: () => 0, WebSocket: comodin(), ResizeObserver: comodin(), IntersectionObserver: comodin(),
  MutationObserver: comodin(), Event: class {}, CustomEvent: class {}, URLSearchParams, URL, Intl, Date, Math,
  JSON, Promise, Number, String, Array, Object, Set, Map, RegExp, Error, Blob: comodin(), FileReader: comodin(),
  atob, btoa, encodeURIComponent, decodeURIComponent, isNaN, parseFloat, parseInt, Symbol, Proxy, Reflect,
  addEventListener: () => {}, alert: () => {}, confirm: () => true, innerWidth: 1024, devicePixelRatio: 1,
});
let errores = 0;
for (const s of scripts) {
  const codigo = readFileSync(`${raiz}/static${s}`, "utf8");
  try {
    new vm.Script(codigo, { filename: s }).runInContext(contexto);
    console.log("ok   ", s);
  } catch (e) {
    errores++;
    console.log("ERROR", s, "→", e.constructor.name + ":", e.message);
  }
}
process.exit(errores ? 1 : 0);
