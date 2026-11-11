// Service worker: permite instalar la app y muestra una pantalla amable si el servidor no responde.
// No guarda datos del inventario: todo se pide siempre al servidor, para que nunca se vea información vieja.
const CACHE = "inventario-v1";
const SIN_CONEXION = "/recursos/sin-conexion.html";
const ARCHIVOS = [SIN_CONEXION, "/recursos/app.css", "/recursos/marca.css", "/recursos/logo-gva.jpg"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(ARCHIVOS)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys()
    .then(claves => Promise.all(claves.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", e => {
  // Solo las páginas: si el servidor no responde, se muestra la pantalla "sin conexión"
  if (e.request.mode !== "navigate") return;
  e.respondWith(fetch(e.request).catch(() => caches.match(SIN_CONEXION)));
});
