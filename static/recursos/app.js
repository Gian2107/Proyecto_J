// Funciones compartidas por todas las páginas

const esc = s => String(s).replace(/[&<>"']/g, c =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const num = n => Number(n).toLocaleString("es", { maximumFractionDigits: 2 });
// La unidad en plural cuando son varias: «1000 potes», «2 cajas», «3 unidades». Las abreviaturas (kg, L, ml)
// y lo que ya está en plural quedan igual.
function unidadEn(n, unidad) {
  const u = String(unidad || "");
  // Solo una palabra en minúsculas («bolsa grande» o «Caja x6» se dejan como están)
  if (Math.abs(Number(n)) === 1 || u.length < 3 || /[^a-záéíóúñ]/.test(u) || /s$/.test(u)) return u;
  if (/[aeiouáéó]$/i.test(u)) return u + "s";
  const sinTilde = u.replace(/ó(?=n$)/, "o").replace(/á(?=n$)/, "a");   // galón → galones, botellón → botellones
  return (/z$/.test(u) ? sinTilde.slice(0, -1) + "c" : sinTilde) + "es";
}

// Montos en soles: S/ 1,234.50
const soles = n => "S/ " + Number(n || 0).toLocaleString("es-PE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// Todas las llamadas pasan por aquí: si la sesión venció, vuelve al login
async function api(url, opciones) {
  const r = await fetch(url, opciones);
  if (r.status === 401) { location.href = "/login"; throw new Error("sin sesión"); }
  return r;
}

// Envía JSON (POST por defecto). Devuelve { ok, datos } y datos.detail trae el mensaje de error
// Almacenes (también los desactivados: filtrar por .activo). Las pantallas muestran
// el selector de almacén solo cuando hay dos o más activos.
let _almacenes = null;
async function cargarAlmacenes(nuevo = false) {
  if (!_almacenes || nuevo) _almacenes = await (await api("/almacenes")).json();
  return _almacenes;
}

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
const NOMBRE_ESTADO = { ok: "Disponible", bajo: "Stock bajo", agotado: "Agotado", nuevo: "Sin stock todavía" };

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

// Marca: la de la empresa cliente cuando ya se configuró; si no, la de GVA.
// El filtro #sin-fondo quita el fondo negro de los logos oscuros.
let pedidoMarca = null;
function cargarMarca() {
  pedidoMarca ??= fetch("/marca").then(r => r.json()).catch(() =>
    ({ configurada: false, nombre: "Technological Solution", nombre_corto: "Inventario GVA", logo_fondo: "oscuro", logo_propio: false, version: 0 }));
  return pedidoMarca;
}
const tieneLogo = m => m.logo_propio || !m.configurada;
const logoHTML = m => tieneLogo(m)
  ? `<span class="marca-gva fondo-${m.logo_propio ? m.logo_fondo : "oscuro"}"><img src="/marca/logo?v=${m.version}" alt="${esc(m.nombre)}"></span>`
  : "";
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
  const [yo, marca] = await Promise.all([api("/me").then(r => r.json()), cargarMarca()]);

  const enlaces = [
    { id: "resumen", url: "/resumen", texto: "Resumen" },
    { id: "inventario", url: "/", texto: "Inventario" },
    { id: "historial", url: "/historial", texto: "Historial" },
    { id: "reportes", url: "/reportes", texto: "Reportes" },
  ];
  if (yo.rol === "admin") enlaces.push(
    { id: "proveedores", url: "/compras", texto: "Proveedores" },
    { id: "usuarios", url: "/admin", texto: "Ajustes" },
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
      <a class="logo ${tieneLogo(marca) ? "" : "sin-logo"}" href="/resumen">${logoHTML(marca)}<span class="logo-texto nombre-marca">${esc(marca.nombre)}</span></a>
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
  // Nombre bajo el ícono al agregarla a la pantalla de inicio del iPhone
  document.querySelector('meta[name="apple-mobile-web-app-title"]')?.setAttribute("content", marca.nombre_corto);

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
  vigilarInactividad(yo.inactividad_minutos || 15);
  avisoDemostracion();
  actualizarInsignia();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  avisoInstalar();
  return yo;
}

// ---------- Cierre de sesión por inactividad ----------
// Sin tocar la app (mouse, teclado, pantalla) durante `minutos`, se cierra la sesión.
// Un minuto antes avisa. La actividad se comparte entre pestañas (localStorage) y se le
// cuenta al servidor, que también cierra la sesión si no recibe nada en ese tiempo.
function vigilarInactividad(minutos) {
  const LIMITE = minutos * 60_000, AVISO = 60_000, PING = 120_000, CLAVE = "ultima_actividad";
  let ultima = Date.now(), ultimoPing = Date.now(), caja = null, cerrando = false;
  const compartida = () => { try { return Number(localStorage.getItem(CLAVE)) || 0; } catch (_) { return 0; } };

  function anotar() {
    const ahora = Date.now();
    if (ahora - ultima < 2000 && !caja) return;
    ultima = ahora;
    try { localStorage.setItem(CLAVE, String(ahora)); } catch (_) {}
    if (caja) { caja.remove(); caja = null; }
    // Escribir o leer sin guardar no llega al servidor: se le avisa de vez en cuando
    if (ahora - ultimoPing > PING) {
      ultimoPing = ahora;
      fetch("/me", { cache: "no-store" }).catch(() => {});
    }
  }

  async function cerrar() {
    cerrando = true;
    await fetch("/logout", { method: "POST" }).catch(() => {});
    const volver = location.pathname + location.hash;
    location.href = "/login?inactividad=" + minutos + "&volver=" + encodeURIComponent(volver);
  }

  function revisar() {
    if (cerrando) return;
    const quieto = Date.now() - Math.max(ultima, compartida());
    if (quieto >= LIMITE) return cerrar();
    if (quieto >= LIMITE - AVISO) {
      if (!caja) {
        caja = document.createElement("div");
        caja.className = "aviso-inactividad";
        caja.setAttribute("role", "alertdialog");
        caja.innerHTML = `<span id="inactividad-texto"></span>
          <button class="btn" type="button">Seguir conectado</button>`;
        caja.querySelector("button").onclick = () => { ultimoPing = 0; anotar(); };
        document.body.appendChild(caja);
      }
      const s = Math.max(0, Math.ceil((LIMITE - quieto) / 1000));
      caja.querySelector("#inactividad-texto").textContent =
        `Por seguridad, tu sesión se cerrará en ${s} s porque no has usado la app.`;
    } else if (caja) { caja.remove(); caja = null; }
  }

  ["pointerdown", "pointermove", "keydown", "wheel", "touchstart", "input"].forEach(e =>
    addEventListener(e, anotar, { passive: true, capture: true }));
  addEventListener("scroll", anotar, { passive: true, capture: true });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) revisar(); });
  try { localStorage.setItem(CLAVE, String(ultima)); } catch (_) {}
  setInterval(revisar, 1000);
}

// ---------- Licencia de demostración: cuántos días quedan ----------
async function avisoDemostracion() {
  const l = await fetch("/licencia").then(r => r.json()).catch(() => null);
  if (!l?.valida || !l.vence) return;
  const caja = document.createElement("div");
  caja.className = "franja-alerta";
  caja.style.marginBottom = "16px";
  caja.textContent = `Versión de demostración para ${l.empresa}: ` +
    (l.dias_restantes > 0 ? `quedan ${l.dias_restantes} ${l.dias_restantes === 1 ? "día" : "días"} (vence el ${fechaISO(l.vence)}).`
                          : "vence hoy.") + " Para seguir usándola, pide tu licencia.";
  document.querySelector(".contenido")?.prepend(caja);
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
    <img src="/marca/icono/192" alt="" width="44" height="44">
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
      <p class="nota">¿Dudas sobre cómo usar la app? Mira el <a href="/manual" target="_blank" rel="noopener">manual de uso</a>.</p>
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

// Número de productos con problemas junto a "Reportes"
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
    // Se restauró una copia de seguridad: todo cambió, se recarga la página
    if (m.evento === "restaurado") { location.reload(); return; }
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

// ---------- Logo de la empresa ----------
// Se prepara en el navegador: se achica, se detecta el color de fondo y se crean los íconos del celular.
const TAMANOS_ICONO = [64, 180, 192, 512];
const FONDO_ICONO = { oscuro: "#0B0D24", claro: "#FFFFFF", transparente: "#FFFFFF" };

function abrirImagen(archivo) {
  return new Promise((ok, mal) => {
    if (!/^image\/(png|jpeg|webp)$/.test(archivo.type)) return mal(new Error("Usa una imagen PNG, JPG o WEBP"));
    if (archivo.size > 8_000_000) return mal(new Error("La imagen pesa más de 8 MB. Usa una más liviana."));
    const img = new Image();
    img.onload = () => { URL.revokeObjectURL(img.src); ok(img); };
    img.onerror = () => mal(new Error("No se pudo leer la imagen"));
    img.src = URL.createObjectURL(archivo);
  });
}

// Mira las orillas del logo: ¿fondo transparente, oscuro o claro?
function detectarFondo(img) {
  const c = document.createElement("canvas");
  c.width = c.height = 40;
  const g = c.getContext("2d");
  g.drawImage(img, 0, 0, 40, 40);
  const px = g.getImageData(0, 0, 40, 40).data;
  let transparentes = 0, brillo = 0, n = 0;
  for (let y = 0; y < 40; y++) for (let x = 0; x < 40; x++) {
    if (x > 1 && x < 38 && y > 1 && y < 38) continue;   // solo el borde
    const i = (y * 40 + x) * 4;
    if (px[i + 3] < 40) { transparentes++; continue; }
    brillo += (px[i] * .3 + px[i + 1] * .59 + px[i + 2] * .11); n++;
  }
  if (transparentes > (transparentes + n) * .5) return "transparente";
  return brillo / Math.max(n, 1) < 70 ? "oscuro" : "claro";
}

const sinPrefijo = url => url.split(",", 2)[1];

function iconosLogo(img, fondo) {
  const iconos = {};
  for (const tam of TAMANOS_ICONO) {
    const c = document.createElement("canvas");
    c.width = c.height = tam;
    const g = c.getContext("2d");
    g.fillStyle = FONDO_ICONO[fondo];
    g.fillRect(0, 0, tam, tam);
    const margen = tam * (tam >= 180 ? .16 : .08);   // zona segura para los íconos redondeados
    const escala = Math.min((tam - 2 * margen) / img.width, (tam - 2 * margen) / img.height);
    const w = img.width * escala, h = img.height * escala;
    g.imageSmoothingQuality = "high";
    g.drawImage(img, (tam - w) / 2, (tam - h) / 2, w, h);
    iconos[tam] = sinPrefijo(c.toDataURL("image/png"));
  }
  return iconos;
}

// Devuelve { img, vista, imagen (base64), fondo } listo para enviar con iconosLogo(img, fondo)
async function prepararLogo(archivo) {
  const img = await abrirImagen(archivo);
  const escala = Math.min(1, 800 / img.width, 300 / img.height);
  const c = document.createElement("canvas");
  c.width = Math.round(img.width * escala);
  c.height = Math.round(img.height * escala);
  const g = c.getContext("2d");
  g.imageSmoothingQuality = "high";
  g.drawImage(img, 0, 0, c.width, c.height);
  let vista = c.toDataURL("image/png");
  if (vista.length > 1_400_000) vista = c.toDataURL("image/jpeg", .9);   // fotos: JPG pesa menos
  return { img, vista, imagen: sinPrefijo(vista), fondo: detectarFondo(img) };
}

// ---------- Presentaciones (cilindros, bidones, cajas…) ----------
// El stock en la presentación más grande: "4 × Cilindro + 50 kg"
function enPresentacion(stock, unidad, presentaciones) {
  const grande = (presentaciones || []).filter(p => p.factor > 1).sort((a, b) => b.factor - a.factor)[0];
  if (!grande || stock < grande.factor) return "";
  const enteras = Math.floor(stock / grande.factor + 1e-9);
  const resto = Math.round((stock - enteras * grande.factor) * 1000) / 1000;
  return `${num(enteras)} × ${grande.nombre}` + (resto > 0 ? ` + ${num(resto)} ${unidad}` : "");
}

// Cómo se registró un movimiento: "3 × Cilindro (200 kg)"
const textoPresentacion = m => m.presentacion ? `${num(m.cantidad_presentacion)} × ${m.presentacion}` : "";

// ---------- Lotes y vencimientos ----------
const fechaISO = s => s ? s.split("-").reverse().join("/") : "";
// Días que faltan para una fecha "2026-12-31" (negativo = ya pasó)
function diasHasta(iso) {
  if (!iso) return null;
  const hoy = new Date(); hoy.setHours(0, 0, 0, 0);
  return Math.round((new Date(iso + "T00:00:00") - hoy) / 864e5);
}
function textoVence(dias) {
  if (dias === null || dias === undefined) return "sin vencimiento";
  if (dias < 0) return `venció hace ${-dias} ${-dias === 1 ? "día" : "días"}`;
  if (dias === 0) return "vence hoy";
  return `vence en ${dias} ${dias === 1 ? "día" : "días"}`;
}
// Etiqueta para lotes vencidos o que vencen en 30 días o menos
function pastillaVence(dias) {
  if (dias === null || dias === undefined || dias > 30) return "";
  return dias < 0 ? '<span class="pastilla agotado">Vencido</span>'
    : `<span class="pastilla bajo">${dias === 0 ? "Vence hoy" : `Vence en ${dias} d`}</span>`;
}

// ---------- Botones dibujados en el código ----------
// En lugar de un atributo «onclick» con código (la política de seguridad no deja ejecutar código escrito dentro
// del HTML), los botones llevan data-accion="abrirMov" data-args='[3,"entrada"]' y este único escucha llama a la función.
document.addEventListener("click", e => {
  const el = e.target.closest("[data-accion]");
  if (!el || el.disabled) return;
  const accion = window[el.dataset.accion];
  if (typeof accion !== "function") return;
  if (el.tagName === "A") e.preventDefault();
  accion(...JSON.parse(el.dataset.args || "[]"));
});
function volver() { history.back(); }
function cerrarDialogo(id) { document.getElementById(id)?.close(); }
