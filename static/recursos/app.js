// Funciones compartidas por todas las páginas

const esc = s => String(s).replace(/[&<>"']/g, c =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const num = n => Number(n).toLocaleString("es", { maximumFractionDigits: 2 });

// Todas las llamadas pasan por aquí: si la sesión venció, vuelve al login
async function api(url, opciones) {
  const r = await fetch(url, opciones);
  if (r.status === 401) { location.href = "/login"; throw new Error("sin sesión"); }
  return r;
}

// POST con JSON. Devuelve { ok, datos } y datos.detail trae el mensaje de error
async function enviar(url, datos) {
  const r = await api(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: datos === undefined ? undefined : JSON.stringify(datos),
  });
  return { ok: r.ok, datos: await r.json().catch(() => ({})) };
}

// ---------- Avisos flotantes ----------
function aviso(titulo, { texto = "", tipo = "info", ms = 4000 } = {}) {
  let caja = document.querySelector(".avisos");
  if (!caja) {
    caja = document.createElement("div");
    caja.className = "avisos";
    caja.setAttribute("role", "status");
    caja.setAttribute("aria-live", "polite");
    document.body.appendChild(caja);
  }
  const div = document.createElement("div");
  div.className = "aviso " + tipo;
  div.innerHTML = `<div><strong>${esc(titulo)}</strong>${texto ? esc(texto) : ""}</div>`;
  div.onclick = () => div.remove();
  caja.appendChild(div);
  setTimeout(() => div.remove(), ms);
}

// ---------- Estado del stock ----------
const NOMBRE_ESTADO = { ok: "Disponible", bajo: "Stock bajo", agotado: "Agotado" };

// Porcentaje de la barra: el mínimo queda a la mitad de la barra
function nivel(stock, minimo) {
  if (stock <= 0) return 0;
  if (minimo <= 0) return 100;
  return Math.min(100, Math.round(stock / (minimo * 2) * 100));
}

// ---------- Marco de la página: barra superior y navegación ----------
const ICONOS = {
  inventario: '<path d="M3 7l9-4 9 4-9 4-9-4z"/><path d="M3 7v10l9 4 9-4V7"/><path d="M12 11v10"/>',
  historial: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  reportes: '<path d="M12 3l10 18H2L12 3z"/><path d="M12 10v5"/><path d="M12 18h.01"/>',
  usuarios: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.5 3.4-5.5 6.5-5.5s5.7 2 6.5 5.5"/><path d="M16 4.5a3.5 3.5 0 010 7"/><path d="M18 14.7c1.8.8 3 2.6 3.5 5.3"/>',
  buscar: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>',
};

const icono = (nombre, tam = 22) =>
  `<svg width="${tam}" height="${tam}" viewBox="0 0 24 24" fill="none" stroke="currentColor"
        stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONOS[nombre]}</svg>`;

async function montarMarco(actual) {
  const yo = await (await api("/me")).json();

  const enlaces = [
    { id: "inventario", url: "/", texto: "Inventario" },
    { id: "historial", url: "/historial", texto: "Historial" },
    { id: "reportes", url: "/reportes", texto: "Stock bajo" },
  ];
  if (yo.rol === "admin") enlaces.push({ id: "usuarios", url: "/admin", texto: "Usuarios" });

  const enlace = (e, conIcono) => `
    <a href="${e.url}" class="${e.id === actual ? "activo" : ""}"
       ${e.id === actual ? 'aria-current="page"' : ""}>
      ${conIcono ? icono(e.id) : ""}<span>${e.texto}</span>
      ${e.id === "reportes" ? '<span class="insignia" data-insignia hidden></span>' : ""}
    </a>`;

  const cab = document.createElement("header");
  cab.className = "barra-sup";
  cab.innerHTML = `
    <div class="barra-sup-in">
      <a class="logo" href="/"><span class="logo-marca">J</span><span class="logo-texto">Inventario Jomatur</span></a>
      <nav class="nav-sup" aria-label="Secciones">${enlaces.map(e => enlace(e, false)).join("")}</nav>
      <div class="usuario-caja">
        <span class="en-vivo" id="en-vivo" hidden>Conectando</span>
        <span class="usuario-nombre">${esc(yo.nombre)}</span>
        <button class="enlace-salir" id="btn-salir">Salir</button>
      </div>
    </div>`;
  document.body.prepend(cab);

  const inf = document.createElement("nav");
  inf.className = "nav-inf";
  inf.setAttribute("aria-label", "Secciones");
  inf.innerHTML = enlaces.map(e => enlace(e, true)).join("");
  document.body.appendChild(inf);

  document.getElementById("btn-salir").onclick = async () => {
    await fetch("/logout", { method: "POST" });
    location.href = "/login";
  };

  actualizarInsignia();
  return yo;
}

// Número de productos con problemas junto a "Stock bajo"
async function actualizarInsignia(total) {
  if (total === undefined) {
    const r = await api("/reportes/stock-bajo");
    const d = await r.json();
    total = d.agotados + d.bajos;
  }
  document.querySelectorAll("[data-insignia]").forEach(el => {
    el.textContent = total;
    el.hidden = total === 0;
  });
}

// ---------- Tiempo real ----------
function conectarEnVivo(alMensaje, alConectar) {
  const protocolo = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${protocolo}://${location.host}/ws`);
  const estado = () => document.getElementById("en-vivo");
  if (estado()) estado().hidden = false;
  ws.onopen = () => {
    const e = estado();
    if (e) { e.textContent = "En vivo"; e.classList.add("conectado"); }
    alConectar && alConectar();
  };
  ws.onmessage = ev => {
    const m = JSON.parse(ev.data);
    if (m.evento === "stock_cambiado" || m.evento === "producto_nuevo") actualizarInsignia();
    alMensaje(m);
  };
  ws.onclose = () => {
    const e = estado();
    if (e) { e.textContent = "Reconectando"; e.classList.remove("conectado"); }
    fetch("/me").then(r => { if (r.status === 401) location.href = "/login"; });
    setTimeout(() => conectarEnVivo(alMensaje, alConectar), 2000);
  };
}

// ---------- Exportar a Excel (CSV) ----------
function descargarCSV(nombre, encabezado, filas) {
  const texto = [encabezado, ...filas]
    .map(l => l.map(c => '"' + String(c ?? "").replace(/"/g, '""') + '"').join(";"))
    .join("\r\n");
  const blob = new Blob(["﻿" + texto], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = nombre;
  a.click();
}
