// Código de la página activar.html. Va en su propio archivo (no dentro del HTML) para que la política de
// seguridad no tenga que permitir código escrito dentro de las páginas.

const $ = id => document.getElementById(id);
document.body.insertAdjacentHTML("beforeend", FILTRO_LOGO);
fetch("/licencia").then(r => r.json()).then(l => {
  $("equipo").textContent = l.equipo;
  if (l.valida && !l.requerida) { $("estado").hidden = false; $("estado").textContent = `Licencia activa: ${l.empresa}.`; }
  else if (l.mensaje && l.mensaje !== "Falta activar la licencia") { $("estado").hidden = false; $("estado").textContent = l.mensaje + "."; }
});
$("copiar").onclick = async () => {
  try { await navigator.clipboard.writeText($("equipo").textContent); aviso("Código copiado", { tipo: "exito" }); }
  catch (_) { aviso("Cópialo a mano", { texto: $("equipo").textContent }); }
};
$("activar").onclick = async () => {
  $("error").textContent = "";
  const clave = $("clave").value.trim();
  if (!clave) { $("error").textContent = "Pega la clave de licencia."; return; }
  $("activar").disabled = true;
  const r = await fetch("/licencia", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ clave }) });
  const d = await r.json().catch(() => ({}));
  $("activar").disabled = false;
  if (!r.ok) { $("error").textContent = d.detail || "No se pudo activar"; return; }
  aviso("Licencia activada", { texto: d.empresa, tipo: "exito" });
  setTimeout(() => { location.href = "/"; }, 900);
};
