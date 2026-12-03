// Código de la página manual.html. Va en su propio archivo (no dentro del HTML) para que la política de
// seguridad no tenga que permitir código escrito dentro de las páginas.

fetch("/marca").then(r => r.json()).then(m => {
  if (m.configurada) document.getElementById("empresa").textContent = `${m.nombre} · Guía para administradores y operarios`;
}).catch(() => {});
document.getElementById("btn-imprimir").addEventListener("click", () => print());
