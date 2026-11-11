// Funciones compartidas por todas las páginas

const esc = s => String(s).replace(/[&<>"']/g, c =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const num = n => Number(n).toLocaleString("es", { maximumFractionDigits: 2 });

// Montos en soles: S/ 1,234.50
const soles = n => "S/ " + Number(n || 0).toLocaleString("es-PE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// Todas las llamadas pasan por aquí: si la sesión venció, vuelve al login
async function api(url, opciones) {
  const r = await fetch(url, opciones);
  if (r.status === 401) { location.href = "/login"; throw new Error("sin sesión"); }
  return r;
}

// Envía JSON (POST por defecto). Devuelve { ok, datos } y datos.detail trae el mensaje de error
async function enviar(url, datos) {
  return enviarJSON(url, datos, "POST");
}

async function enviarJSON(url, datos, metodo) {
  const r = await api(url, {
    method: metodo,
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
  resumen: '<path d="M4 20V10"/><path d="M10 20V4"/><path d="M16 20v-7"/><path d="M22 20H2"/>',
  inventario: '<path d="M3 7l9-4 9 4-9 4-9-4z"/><path d="M3 7v10l9 4 9-4V7"/><path d="M12 11v10"/>',
  historial: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  reportes: '<path d="M12 3l10 18H2L12 3z"/><path d="M12 10v5"/><path d="M12 18h.01"/>',
  proveedores: '<path d="M2 7h11v9H2z"/><path d="M13 10h4l3 3v3h-7"/><circle cx="6" cy="17.5" r="1.8"/><circle cx="16.5" cy="17.5" r="1.8"/>',
  usuarios: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.5 3.4-5.5 6.5-5.5s5.7 2 6.5 5.5"/><path d="M16 4.5a3.5 3.5 0 010 7"/><path d="M18 14.7c1.8.8 3 2.6 3.5 5.3"/>',
  buscar: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>',
};

// Marca GVA (la misma del inicio de sesión). El filtro quita el fondo negro del JPG.
const LOGO = `<span class="marca-gva"><img src="/recursos/logo-gva.jpg" alt="GVA" width="127" height="42"></span>`;
const FILTRO_LOGO = `<svg width="0" height="0" style="position:absolute" aria-hidden="true">
  <filter id="sin-fondo" color-interpolation-filters="sRGB">
    <!-- Lo oscuro se vuelve transparente: alfa según el brillo del píxel -->
    <feColorMatrix type="matrix" values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  1.25 1.25 1.25 0 -0.14"/>
  </filter>
</svg>`;

const icono = (nombre, tam = 22) =>
  `<svg width="${tam}" height="${tam}" viewBox="0 0 24 24" fill="none" stroke="currentColor"
        stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONOS[nombre]}</svg>`;

async function montarMarco(actual) {
  const yo = await (await api("/me")).json();

  const enlaces = [
    { id: "resumen", url: "/resumen", texto: "Resumen" },
    { id: "inventario", url: "/", texto: "Inventario" },
    { id: "historial", url: "/historial", texto: "Historial" },
    { id: "reportes", url: "/reportes", texto: "Stock bajo" },
  ];
  if (yo.rol === "admin") enlaces.push(
    { id: "proveedores", url: "/compras", texto: "Proveedores" },
    { id: "usuarios", url: "/admin", texto: "Usuarios" },
  );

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
      <a class="logo" href="/resumen">${LOGO}<span class="logo-texto nombre-marca">Technological Solution</span></a>
      <nav class="nav-sup" aria-label="Secciones">${enlaces.map(e => enlace(e, false)).join("")}</nav>
      <div class="usuario-caja">
        <span class="en-vivo" id="en-vivo" hidden>Conectando</span>
        <button class="btn-cuenta" id="btn-cuenta" title="Cambiar mi contraseña">
          <span class="ini" aria-hidden="true">${esc(iniciales(yo.nombre))}</span>
          <span class="usuario-nombre">${esc(yo.nombre)}</span>
        </button>
        <button class="enlace-salir" id="btn-salir">Salir</button>
      </div>
    </div>`;
  document.body.prepend(cab);
  document.body.insertAdjacentHTML("beforeend", FILTRO_LOGO);

  const inf = document.createElement("nav");
  inf.className = "nav-inf";
  inf.setAttribute("aria-label", "Secciones");
  inf.innerHTML = enlaces.map(e => enlace(e, true)).join("");
  document.body.appendChild(inf);

  document.getElementById("btn-salir").onclick = async () => {
    await fetch("/logout", { method: "POST" });
    location.href = "/login";
  };

  montarMiClave(yo);
  actualizarInsignia();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  avisoInstalar();
  return yo;
}

// ---------- Agregar a la pantalla de inicio (celular) ----------
let pedidoInstalar = null;   // Android/Chrome lo ofrece solo cuando la conexión es segura
window.addEventListener("beforeinstallprompt", e => {
  e.preventDefault();
  pedidoInstalar = e;
  const b = document.getElementById("btn-instalar");
  if (b) b.hidden = false;
});

function avisoInstalar() {
  const instalada = matchMedia("(display-mode: standalone)").matches || navigator.standalone;
  const celular = matchMedia("(max-width: 760px)").matches;
  let cerrado = false;
  try { cerrado = localStorage.getItem("aviso_instalar") === "cerrado"; } catch (_) {}
  if (instalada || !celular || cerrado) return;

  const iphone = /iphone|ipad|ipod/i.test(navigator.userAgent);
  const pasos = iphone
    ? 'Toca <strong>Compartir</strong> <span aria-hidden="true">(el cuadrado con la flecha)</span> y luego <strong>Agregar a inicio</strong>.'
    : 'Abre el menú <strong>⋮</strong> del navegador y elige <strong>Agregar a la pantalla principal</strong>.';
  const caja = document.createElement("div");
  caja.className = "aviso-instalar";
  caja.innerHTML = `
    <img src="/recursos/icono-192.png" alt="" width="44" height="44">
    <div><strong>Ten la app a un toque</strong><span>${pasos}</span></div>
    <div class="aviso-instalar-botones">
      <button class="btn" id="btn-instalar" ${pedidoInstalar ? "" : "hidden"}>Instalar</button>
      <button class="btn btn-sec" id="btn-ahora-no">Ahora no</button>
    </div>`;
  document.querySelector(".contenido")?.prepend(caja);
  const cerrar = () => {
    caja.remove();
    try { localStorage.setItem("aviso_instalar", "cerrado"); } catch (_) {}
  };
  caja.querySelector("#btn-ahora-no").onclick = cerrar;
  caja.querySelector("#btn-instalar").onclick = async () => {
    if (!pedidoInstalar) return;
    pedidoInstalar.prompt();
    const { outcome } = await pedidoInstalar.userChoice;
    pedidoInstalar = null;
    if (outcome === "accepted") cerrar();
  };
}

const iniciales = n => n.trim().split(/\s+/).slice(0, 2).map(p => p[0]).join("").toUpperCase();

// ---------- Contraseñas ----------
// Campo de contraseña con botón "Mostrar"
const campoClave = (id, etiqueta, auto = "new-password") => `
  <label class="campo"><span>${etiqueta}</span>
    <div class="clave-caja">
      <input id="${id}" type="password" autocomplete="${auto}" required>
      <button type="button" class="ver-clave" data-ver-clave aria-label="Mostrar contraseña">Mostrar</button>
    </div>
  </label>`;

const listaRequisitos = id => `
  <ul class="requisitos" id="${id}">
    <li data-req="largo">Al menos 8 caracteres</li>
    <li data-req="igual">Las dos contraseñas son iguales</li>
  </ul>`;

// Marca los requisitos cumplidos y dice si se puede guardar
function revisarClaves(nueva, repetir, idLista) {
  const largo = nueva.length >= 8;
  const igual = nueva.length > 0 && nueva === repetir;
  const lista = document.getElementById(idLista);
  lista.querySelector('[data-req="largo"]').classList.toggle("cumple", largo);
  lista.querySelector('[data-req="igual"]').classList.toggle("cumple", igual);
  return largo && igual;
}

document.addEventListener("click", e => {
  const b = e.target.closest("[data-ver-clave]");
  if (!b) return;
  const input = b.previousElementSibling;
  const ver = input.type === "password";
  input.type = ver ? "text" : "password";
  b.textContent = ver ? "Ocultar" : "Mostrar";
  b.setAttribute("aria-label", ver ? "Ocultar contraseña" : "Mostrar contraseña");
});

// Ventana "Mi contraseña", disponible en todas las páginas
function montarMiClave(yo) {
  const dlg = document.createElement("dialog");
  dlg.className = "hoja";
  dlg.innerHTML = `
    <form id="form-mi-clave">
      <h2>Mi contraseña</h2>
      <p class="hoja-sub">${esc(yo.nombre)}, usuario ${esc(yo.username)}</p>
      ${campoClave("mc-actual", "Contraseña actual", "current-password")}
      ${campoClave("mc-nueva", "Nueva contraseña")}
      ${campoClave("mc-repetir", "Repite la nueva contraseña")}
      ${listaRequisitos("mc-req")}
      <p class="nota">Por seguridad, se cerrará tu sesión en otros dispositivos.</p>
      <p class="error-form" id="mc-error"></p>
      <div class="hoja-acciones">
        <button type="button" class="btn btn-sec" data-cerrar-cuenta>Cancelar</button>
        <button type="submit" class="btn" id="mc-ok" disabled>Cambiar contraseña</button>
      </div>
    </form>`;
  document.body.appendChild(dlg);

  const form = dlg.querySelector("form");
  const valor = id => document.getElementById(id).value;
  const revisar = () => {
    document.getElementById("mc-ok").disabled =
      !revisarClaves(valor("mc-nueva"), valor("mc-repetir"), "mc-req") || !valor("mc-actual");
  };
  form.addEventListener("input", revisar);
  dlg.querySelector("[data-cerrar-cuenta]").onclick = () => dlg.close();

  document.getElementById("btn-cuenta").onclick = () => {
    form.reset();
    document.getElementById("mc-error").textContent = "";
    revisar();
    dlg.showModal();
  };

  form.addEventListener("submit", async e => {
    e.preventDefault();
    const r = await enviar("/me/clave", { actual: valor("mc-actual"), nueva: valor("mc-nueva") });
    if (!r.ok) { document.getElementById("mc-error").textContent = r.datos.detail; return; }
    dlg.close();
    aviso("Contraseña cambiada", { texto: "Usa la nueva la próxima vez que entres.", tipo: "exito" });
  });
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
// alConectar carga los datos: enseguida la primera vez y de nuevo tras cada reconexión
function conectarEnVivo(alMensaje, alConectar, reconexion = false) {
  if (!reconexion && alConectar) alConectar();
  const protocolo = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${protocolo}://${location.host}/ws`);
  const estado = () => document.getElementById("en-vivo");
  if (estado()) estado().hidden = false;
  ws.onopen = () => {
    const e = estado();
    if (e) { e.textContent = "En vivo"; e.classList.add("conectado"); }
    if (reconexion && alConectar) alConectar();
  };
  ws.onmessage = ev => {
    const m = JSON.parse(ev.data);
    if (["stock_cambiado", "producto_nuevo", "producto_editado"].includes(m.evento)) actualizarInsignia();
    alMensaje(m);
  };
  ws.onclose = () => {
    const e = estado();
    if (e) { e.textContent = "Reconectando"; e.classList.remove("conectado"); }
    fetch("/me").then(r => { if (r.status === 401) location.href = "/login"; }).catch(() => {});
    setTimeout(() => conectarEnVivo(alMensaje, alConectar, true), 2000);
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
