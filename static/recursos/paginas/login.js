// Código de la página login.html. Va en su propio archivo (no dentro del HTML) para que la política de
// seguridad no tenga que permitir código escrito dentro de las páginas.

const $ = id => document.getElementById(id);
const OJO_ABIERTO = '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>';
const OJO_CERRADO = '<path d="M3 3l18 18"/><path d="M10.6 5.1A10 10 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-3.2 4.1M6.6 6.6C3.8 8.3 2 12 2 12s3.6 7 10 7a9.6 9.6 0 0 0 5.4-1.6"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>';
$("ojo-icono").innerHTML = OJO_CERRADO;

// Marca de la empresa cliente (si ya se configuró)
fetch("/marca").then(r => r.json()).then(m => {
  if (!m.configurada) return;
  document.title = `Iniciar sesión · ${m.nombre}`;
  $("nombre-empresa").textContent = m.nombre;
  document.querySelector('meta[name="apple-mobile-web-app-title"]').setAttribute("content", m.nombre_corto);
  $("hecho-por").hidden = false;
  if (!m.logo_propio) { $("logo").remove(); return; }
  $("logo").className = `marca-gva fondo-${m.logo_fondo}`;
  const img = $("logo").querySelector("img");
  img.removeAttribute("width");
  img.alt = m.nombre;
  img.src = `/marca/logo?v=${m.version}`;
}).catch(() => {}).finally(() => { $("marca").style.visibility = ""; });
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});

// Recordar el último usuario en este dispositivo
try {
  const guardado = localStorage.getItem("ultimo_usuario");
  if (guardado) $("username").value = guardado;
} catch (_) {}
($("username").value ? $("clave") : $("username")).focus();

$("ojo").onclick = () => {
  const ver = $("clave").type === "password";
  $("clave").type = ver ? "text" : "password";
  $("ojo-icono").innerHTML = ver ? OJO_ABIERTO : OJO_CERRADO;
  $("ojo").setAttribute("aria-pressed", ver);
  $("ojo").setAttribute("aria-label", ver ? "Ocultar contraseña" : "Mostrar contraseña");
  $("clave").focus();
};

function nota(texto, esError) {
  $("nota").textContent = texto;
  $("nota").classList.toggle("error", !!esError);
}

const minutosInactivo = new URLSearchParams(location.search).get("inactividad");
if (minutosInactivo) nota(`Se cerró tu sesión porque pasaron ${Number(minutosInactivo) || 15} minutos sin usar la app. Vuelve a entrar.`);

// Aviso de mayúsculas activadas
$("clave").addEventListener("keyup", e => {
  if (!e.getModifierState) return;
  const mayus = e.getModifierState("CapsLock");
  if (mayus) nota("Las mayúsculas están activadas.");
  else if ($("nota").textContent.startsWith("Las mayúsculas")) nota("");
});

function cargando(si) {
  $("btn").disabled = si;
  $("btn-texto").textContent = si ? "Entrando" : "Entrar";
  $("btn-flecha").outerHTML = si
    ? '<span class="girando" id="btn-flecha" aria-hidden="true"></span>'
    : '<svg class="flecha" id="btn-flecha" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="M13 6l6 6-6 6"/></svg>';
}

// A dónde ir después de entrar: solo una pantalla de esta misma app. Se revisa la dirección ya interpretada
// por el navegador (no el texto): «/<TAB>/otro-sitio» parece una ruta, pero el navegador la lee como //otro-sitio.
function destinoSeguro(volver) {
  if (!volver || volver[0] !== "/") return "/";
  try {
    const u = new URL(volver, location.origin);
    return u.origin === location.origin ? u.pathname + u.search + u.hash : "/";
  } catch (_) { return "/"; }
}

function fallar(texto) {
  nota(texto, true);
  const t = $("tarjeta");
  t.classList.remove("sacudir");
  void t.offsetWidth;
  t.classList.add("sacudir");
}

$("form").addEventListener("submit", async e => {
  e.preventDefault();
  const username = $("username").value.trim();
  const clave = $("clave").value;
  if (!username) { fallar("Escribe tu usuario."); $("username").focus(); return; }
  if (!clave) { fallar("Escribe tu contraseña."); $("clave").focus(); return; }

  cargando(true);
  try {
    const r = await fetch("/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, clave }),
    });
    if (r.ok) {
      try { localStorage.setItem("ultimo_usuario", username); } catch (_) {}
      // Si la sesión se cerró por inactividad, se vuelve a la misma pantalla (solo rutas de esta app)
      location.href = destinoSeguro(new URLSearchParams(location.search).get("volver"));
      return;
    }
    const d = await r.json().catch(() => ({}));
    fallar(d.detail || "No se pudo iniciar sesión.");
    $("clave").select();
  } catch (_) {
    fallar("No hay conexión con el servidor. Revisa que esté encendido.");
  }
  cargando(false);
});
