// Pantalla «sin conexión» (la muestra el service worker). En su propio archivo: la política de seguridad
// no permite código escrito dentro de las páginas.
document.getElementById("reintentar").addEventListener("click", () => location.reload());

// Última marca guardada por el service worker: logo claro, oscuro o transparente
fetch("/marca").then(r => r.json()).then(m => {
  const logo = document.getElementById("logo");
  if (m.configurada && !m.logo_propio) logo.remove();
  else logo.className = `marca-gva fondo-${m.logo_propio ? m.logo_fondo : "oscuro"}`;
}).catch(() => {});
