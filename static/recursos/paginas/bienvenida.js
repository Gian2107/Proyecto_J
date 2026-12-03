// Código de la página bienvenida.html. Va en su propio archivo (no dentro del HTML) para que la política de
// seguridad no tenga que permitir código escrito dentro de las páginas.

const $ = id => document.getElementById(id);
document.body.insertAdjacentHTML("beforeend", FILTRO_LOGO);
$("claves").innerHTML = campoClave("a-clave", "Contraseña") + campoClave("a-repetir", "Repite la contraseña")
  + listaRequisitos("a-requisitos");
let logo = null;   // { img, vista, imagen, fondo }

const fondoElegido = () => document.querySelector('[name="fondo"]:checked')?.value || "claro";

function vistaPrevia() {
  const nombre = $("e-nombre").value.trim() || "Nombre de tu empresa";
  const img = logo ? `<span class="marca-gva fondo-${fondoElegido()}"><img src="${logo.vista}" alt=""></span>` : "";
  $("vista").innerHTML = img + `<span class="nombre-marca">${esc(nombre)}</span>`;
}

$("btn-logo").onclick = () => $("logo-archivo").click();
$("logo-archivo").onchange = async e => {
  const archivo = e.target.files[0];
  e.target.value = "";
  if (!archivo) return;
  try {
    logo = await prepararLogo(archivo);
  } catch (err) {
    aviso("No se pudo usar la imagen", { texto: err.message, tipo: "error" });
    return;
  }
  document.querySelector(`[name="fondo"][value="${logo.fondo}"]`).checked = true;
  $("logo-opciones").hidden = $("btn-quitar-logo").hidden = false;
  $("btn-logo").textContent = "Cambiar imagen";
  vistaPrevia();
};
$("btn-quitar-logo").onclick = () => {
  logo = null;
  $("logo-opciones").hidden = $("btn-quitar-logo").hidden = true;
  $("btn-logo").textContent = "Elegir imagen";
  vistaPrevia();
};
document.querySelectorAll('[name="fondo"]').forEach(r => r.onchange = vistaPrevia);
$("e-nombre").oninput = vistaPrevia;
const revisar = () => revisarClaves($("a-clave").value, $("a-repetir").value, "a-requisitos");
$("a-clave").oninput = $("a-repetir").oninput = revisar;
vistaPrevia();

// Con licencia, el nombre y el RUC vienen de ella y no se pueden cambiar
fetch("/licencia").then(r => r.json()).then(l => {
  if (!l.valida) return;
  $("e-nombre").value = l.empresa; $("e-ruc").value = l.ruc;
  $("e-nombre").readOnly = $("e-ruc").readOnly = true;
  $("e-nombre").title = $("e-ruc").title = "Viene de tu licencia";
  if (!$("e-corto").value) $("e-corto").value = l.empresa.slice(0, 15);
  vistaPrevia();
});

$("form").onsubmit = async e => {
  e.preventDefault();
  const error = t => { $("error").textContent = t; };
  if (!$("e-nombre").value.trim()) { error("Escribe el nombre de la empresa."); $("e-nombre").focus(); return; }
  if (!$("a-nombre").value.trim() || !$("a-user").value.trim()) { error("Escribe tu nombre y tu usuario para entrar."); return; }
  if (!revisar()) { error("Revisa la contraseña: al menos 8 caracteres y las dos iguales."); $("a-clave").focus(); return; }
  error("");
  $("btn-listo").disabled = true;
  $("btn-listo").textContent = "Guardando…";
  const fondo = fondoElegido();
  const datos = {
    empresa: { nombre: $("e-nombre").value, nombre_corto: $("e-corto").value, ruc: $("e-ruc").value,
               direccion: $("e-direccion").value, telefono: $("e-telefono").value },
    nombre: $("a-nombre").value, username: $("a-user").value, clave: $("a-clave").value,
    logo: logo && { imagen: logo.imagen, fondo, iconos: iconosLogo(logo.img, fondo) },
  };
  const r = await fetch("/configuracion-inicial", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(datos),
  });
  const res = await r.json().catch(() => ({}));
  if (r.ok) { location.href = "/resumen"; return; }
  if (r.status === 409) { location.href = "/login"; return; }
  $("btn-listo").disabled = false;
  $("btn-listo").textContent = "Empezar a usar el inventario";
  error(typeof res.detail === "string" ? res.detail : "Revisa los datos: hay un campo demasiado largo o vacío.");
};
