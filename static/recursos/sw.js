// Service worker: permite instalar la app y muestra una pantalla amable si el servidor no responde.
// No guarda datos del inventario: todo se pide siempre al servidor, para que nunca se vea información vieja.
const CACHE = "inventario-v3";
const SIN_CONEXION = "/recursos/sin-conexion.html";
const ARCHIVOS = [SIN_CONEXION, "/recursos/sin-conexion.js", "/recursos/app.css", "/recursos/marca.css", "/marca", "/marca/logo"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(ARCHIVOS)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys()
    .then(claves => Promise.all(claves.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", e => {
  // Páginas: si el servidor no responde, se muestra la pantalla "sin conexión"
  if (e.request.mode === "navigate") {
    e.respondWith(fetch(e.request).catch(() => caches.match(SIN_CONEXION)));
    return;
  }
  // Lo que usa esa pantalla (estilos, logo y nombre de la empresa): siempre del servidor,
  // guardando la última copia por si después se corta la conexión
  const ruta = new URL(e.request.url).pathname;
  if (e.request.method !== "GET" || !ARCHIVOS.includes(ruta)) return;
  e.respondWith(fetch(e.request).then(r => {
    if (r.ok) { const copia = r.clone(); caches.open(CACHE).then(c => c.put(ruta, copia)); }
    return r;
  }).catch(() => caches.match(ruta)));
});
