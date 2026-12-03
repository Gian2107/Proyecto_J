// Código de la página admin.html. Va en su propio archivo (no dentro del HTML) para que la política de
// seguridad no tenga que permitir código escrito dentro de las páginas.

let lista = [];

async function cargar() {
  const r = await api("/usuarios");
  if (r.status === 403) { location.href = "/"; return; }
  lista = await r.json();
  dibujar();
}

function dibujar() {
  document.getElementById("lista").innerHTML = lista.map(u => `
    <div class="fila usr ${u.activo ? "" : "inactivo"}">
      <span class="avatar" aria-hidden="true">${esc(iniciales(u.nombre))}</span>
      <div class="u-info"><span class="u-nombre">${esc(u.nombre)}</span><span class="codigo">${esc(u.username)}</span></div>
      <span class="u-rol">${u.rol === "admin" ? "Administrador" : "Operario"}</span>
      <span class="u-estado"><span class="pastilla ${u.activo ? "ok" : "apagado"}">${u.activo ? "Activo" : "Desactivado"}</span></span>
      <span class="u-accion">
        <button class="btn btn-sec" data-accion="abrirEditar" data-args='[${u.id}]'>Editar</button>
        <button class="btn btn-sec" data-accion="abrirClave" data-args='[${u.id}]'>Contraseña</button>
        <button class="btn btn-sec" data-accion="alternar" data-args='[${u.id}]'>${u.activo ? "Desactivar" : "Activar"}</button>
      </span>
    </div>`).join("");
}

document.getElementById("a-clave-caja").innerHTML = campoClave("a-clave", "Contraseña (mínimo 8 caracteres)");
const dlg = document.getElementById("dlg-nuevo");
document.getElementById("btn-nuevo").onclick = () => {
  document.getElementById("a-error").textContent = "";
  dlg.showModal();
};
document.querySelectorAll("[data-cerrar]").forEach(b =>
  b.addEventListener("click", () => b.closest("dialog").close()));

document.getElementById("form-nuevo").addEventListener("submit", async e => {
  e.preventDefault();
  const nombre = document.getElementById("a-nombre").value;
  const r = await enviar("/usuarios", {
    username: document.getElementById("a-user").value,
    nombre,
    clave: document.getElementById("a-clave").value,
    rol: document.querySelector('input[name="rol"]:checked').value,
  });
  if (!r.ok) { document.getElementById("a-error").textContent = r.datos.detail; return; }
  dlg.close();
  document.getElementById("form-nuevo").reset();
  aviso("Usuario creado", { texto: `${nombre} ya puede entrar.`, tipo: "exito" });
  cargar();
});

// ---------- Cambiar contraseña de otro usuario ----------
const dlgClave = document.getElementById("dlg-clave");
const formClave = document.getElementById("form-clave");
let usuarioClave = null;
document.getElementById("clave-campos").innerHTML =
  campoClave("cl-nueva", "Nueva contraseña") +
  campoClave("cl-repetir", "Repite la contraseña") +
  listaRequisitos("cl-req");
const revisarClave = () => {
  document.getElementById("clave-ok").disabled = !revisarClaves(
    document.getElementById("cl-nueva").value, document.getElementById("cl-repetir").value, "cl-req");
};
formClave.addEventListener("input", revisarClave);

function abrirClave(id) {
  usuarioClave = lista.find(u => u.id === id);
  document.getElementById("clave-titulo").textContent = "Contraseña de " + usuarioClave.nombre;
  document.getElementById("clave-sub").textContent = "Usuario " + usuarioClave.username;
  document.getElementById("clave-error").textContent = "";
  formClave.reset();
  revisarClave();
  dlgClave.showModal();
  document.getElementById("cl-nueva").focus();
}

formClave.addEventListener("submit", async e => {
  e.preventDefault();
  const r = await enviar(`/usuarios/${usuarioClave.id}/clave`,
    { clave: document.getElementById("cl-nueva").value });
  if (!r.ok) { document.getElementById("clave-error").textContent = r.datos.detail; return; }
  dlgClave.close();
  aviso("Contraseña guardada", { texto: `Avísale a ${usuarioClave.nombre} su nueva contraseña.`, tipo: "exito" });
});

// ---------- Editar usuario ----------
const dlgEditar = document.getElementById("dlg-editar");
const formEditar = document.getElementById("form-editar");
let editandoUsuario = null;
let yo = null;

// Explica lo que cambia según lo que se edite
function notaEdicion() {
  const u = editandoUsuario;
  const rol = document.querySelector('input[name="ed-rol"]:checked').value;
  const user = document.getElementById("ed-user").value.trim().toLowerCase();
  const partes = [];
  if (user && user !== u.username) partes.push(`Desde ahora entrará con el usuario "${user}" y la misma contraseña.`);
  if (rol !== u.rol) partes.push(rol === "admin"
    ? "Podrá crear y editar productos y usuarios, y anular cualquier movimiento."
    : "Solo podrá registrar entradas y salidas, y anular las suyas de los últimos 30 minutos.");
  if (document.getElementById("ed-nombre").value.trim() !== u.nombre)
    partes.push("Los movimientos que ya registró conservan el nombre anterior.");
  document.getElementById("ed-nota").textContent = partes.join(" ");
}
formEditar.addEventListener("input", notaEdicion);

function abrirEditar(id) {
  const u = lista.find(x => x.id === id);
  editandoUsuario = u;
  document.getElementById("ed-titulo").textContent = "Editar a " + u.nombre;
  document.getElementById("ed-nombre").value = u.nombre;
  document.getElementById("ed-user").value = u.username;
  document.querySelector(`input[name="ed-rol"][value="${u.rol}"]`).checked = true;
  // Nadie puede quitarse a sí mismo el rol de administrador
  const soyYo = yo && u.username === yo.username;
  document.querySelector('input[name="ed-rol"][value="operario"]').disabled = soyYo;
  document.querySelector('input[name="ed-rol"][value="operario"]').closest(".chip").style.opacity = soyYo ? .45 : "";
  document.getElementById("ed-error").textContent = "";
  notaEdicion();
  if (soyYo) document.getElementById("ed-nota").textContent =
    "Es tu propia cuenta: no puedes quitarte el rol de administrador.";
  dlgEditar.showModal();
  document.getElementById("ed-nombre").focus();
}

formEditar.addEventListener("submit", async e => {
  e.preventDefault();
  const u = editandoUsuario;
  const r = await enviarJSON(`/usuarios/${u.id}`, {
    nombre: document.getElementById("ed-nombre").value,
    username: document.getElementById("ed-user").value,
    rol: document.querySelector('input[name="ed-rol"]:checked').value,
  }, "PUT");
  if (!r.ok) { document.getElementById("ed-error").textContent = r.datos.detail; return; }
  dlgEditar.close();
  aviso("Cambios guardados", { texto: `${r.datos.nombre} (${r.datos.username})`, tipo: "exito" });
  cargar();
});

async function alternar(id) {
  const r = await enviar(`/usuarios/${id}/alternar`);
  if (!r.ok) { aviso("No se pudo cambiar", { texto: r.datos.detail, tipo: "error" }); return; }
  aviso(r.datos.activo ? "Usuario activado" : "Usuario desactivado", { tipo: "exito" });
  cargar();
}

// ---------- Copias de seguridad ----------
function dibujarRespaldo(r) {
  const texto = document.getElementById("respaldo-texto");
  const viejo = !r.ultimo || r.horas > 30;
  texto.textContent = r.ultimo
    ? `Última copia: ${r.ultimo}. Hay ${r.cantidad} ${r.cantidad === 1 ? "copia guardada" : "copias guardadas"}; se hace una por día y se conservan las últimas 30.`
    : "Todavía no hay ninguna copia. Haz la primera ahora.";
  if (r.ultimo && r.horas > 30) texto.textContent += " La copia automática está atrasada.";
  document.getElementById("respaldo-carpeta").textContent = "Carpeta: " + r.carpeta;
  document.getElementById("respaldo-caja").classList.toggle("viejo", viejo);
  dibujarExterna(r);
}

let externaActual = "";
function dibujarExterna(r) {
  const ex = r.externa, caja = document.getElementById("externa-caja");
  const texto = document.getElementById("externa-texto");
  externaActual = ex.carpeta;
  document.getElementById("btn-externa").textContent = ex.carpeta ? "Cambiar" : "Configurar";
  document.getElementById("externa-carpeta").textContent = ex.carpeta ? "Carpeta: " + ex.carpeta : "";
  let estado = "";
  if (!ex.carpeta) {
    texto.textContent = "Sin configurar. Hoy las copias están solo en este equipo: si el disco se malogra, se pierden con él. " +
      "Configura un disco externo, un USB u otra PC.";
    estado = "viejo";
  } else if (ex.error) {
    texto.textContent = `No se pudo copiar${ex.error_desde ? ` (desde el ${ex.error_desde})` : ""}: ${ex.error} ` +
      "Se vuelve a intentar cada hora.";
    estado = "error";
  } else {
    texto.textContent = ex.ultimo_ok ? `Última copia: ${ex.ultimo_ok}. Cada copia nueva se duplica aquí.` : "Configurada; todavía sin copias.";
    if (ex.mismo_disco) {
      texto.textContent += " Ojo: está en el mismo disco que el inventario; si el disco se malogra, se pierden las dos. Mejor un USB u otro disco.";
      estado = "viejo";
    }
  }
  caja.classList.toggle("viejo", estado === "viejo");
  caja.classList.toggle("error", estado === "error");
  const disco = document.getElementById("disco-caja");
  disco.hidden = !r.poco_espacio;
  document.getElementById("disco-texto").textContent = r.poco_espacio
    ? `Quedan ${r.espacio_libre_gb} GB libres en el disco del inventario. Si se llena, la información se puede dañar: libera espacio.` : "";
}

const dlgExterna = document.getElementById("dlg-externa");
document.getElementById("btn-externa").onclick = () => {
  document.getElementById("ex-carpeta").value = externaActual;
  document.getElementById("ex-error").textContent = "";
  document.getElementById("ex-quitar").hidden = !externaActual;
  dlgExterna.showModal();
};
async function guardarExterna(carpeta) {
  const ok = document.getElementById("ex-ok");
  ok.disabled = true;
  ok.textContent = "Copiando…";
  const r = await enviarJSON("/respaldos/externa", { carpeta }, "PUT");
  ok.disabled = false;
  ok.textContent = "Guardar y copiar";
  if (!r.ok) { document.getElementById("ex-error").textContent = r.datos.detail; return; }
  dlgExterna.close();
  dibujarRespaldo(r.datos);
  const ex = r.datos.externa;
  if (!carpeta) aviso("Copia fuera del equipo desactivada", { tipo: "info" });
  else if (ex.error) aviso("Guardado, pero la copia falló", { texto: ex.error, tipo: "error", ms: 8000 });
  else aviso("Copia fuera del equipo lista", { texto: `Se copió a ${ex.carpeta}.`, tipo: "exito" });
}
document.getElementById("form-externa").addEventListener("submit", e => {
  e.preventDefault();
  guardarExterna(document.getElementById("ex-carpeta").value.trim());
});
document.getElementById("ex-quitar").onclick = () => {
  if (confirm("¿Dejar de copiar fuera del equipo? Las copias que ya están allí no se borran.")) guardarExterna("");
};

async function cargarRespaldo() {
  const r = await api("/respaldos");
  if (r.ok) dibujarRespaldo(await r.json());
}

document.getElementById("btn-respaldar").onclick = async () => {
  const b = document.getElementById("btn-respaldar");
  b.disabled = true;
  b.textContent = "Copiando…";
  const r = await enviar("/respaldos");
  b.disabled = false;
  b.textContent = "Hacer copia ahora";
  if (!r.ok) { aviso("No se pudo hacer la copia", { texto: r.datos.detail, tipo: "error", ms: 8000 }); return; }
  dibujarRespaldo(r.datos);
  const ex = r.datos.externa;
  if (ex.carpeta && ex.error) aviso("Copia guardada en este equipo, pero no afuera", { texto: ex.error, tipo: "alerta", ms: 8000 });
  else aviso("Copia de seguridad guardada", { texto: ex.carpeta ? "También se copió fuera del equipo." : "", tipo: "exito" });
};

// ---------- Dirección para los celulares ----------
async function cargarRed() {
  const r = await api("/red");
  if (!r.ok) return;
  const d = await r.json();
  if (!d.celulares) return;
  document.getElementById("red-caja").hidden = false;
  // El nombre no cambia aunque el router le dé otra IP a la PC; la IP queda de respaldo
  document.getElementById("red-direccion").textContent = d.nombre || d.celulares;
  const ip = document.getElementById("red-ip");
  ip.hidden = !d.nombre;
  ip.textContent = `Si ese nombre no abre en algún celular, usa ${d.celulares} (esta dirección puede cambiar).`;
}
document.getElementById("btn-copiar-red").onclick = async () => {
  const texto = document.getElementById("red-direccion").textContent;
  try { await navigator.clipboard.writeText(texto); aviso("Dirección copiada", { texto, tipo: "exito" }); }
  catch (_) { aviso("Cópiala a mano", { texto }); }
};

// ---------- Licencia ----------
let lic = null;
async function cargarLicencia() {
  lic = await (await fetch("/licencia")).json();
  const caja = document.getElementById("licencia-caja");
  caja.hidden = !lic.valida && !lic.requerida;
  document.getElementById("lic-texto").textContent = lic.valida
    ? `${lic.empresa}${lic.ruc ? `, RUC ${lic.ruc}` : ""}. ` +
      (lic.vence ? `Demostración hasta el ${fechaISO(lic.vence)}.` : "Licencia permanente.") +
      (lic.atada_a_pc ? ` Solo para esta PC (${lic.equipo}).` : "")
    : lic.mensaje;
}
// ---------- Versión y actualizaciones ----------
// «Alfa 2.0 (2026.11.18.2040)»; sin nombre, solo el número
const textoVersion = (version, nombre) => nombre ? `${nombre} (${version})` : version;
const cifraVersion = (etiqueta, version, nombre) => `<div class="ver-caja"><span class="etq">${etiqueta}</span>` +
  (nombre ? `<strong>${esc(nombre)}</strong><span class="tenue">${esc(version)}</span>` : `<strong>${esc(version)}</strong>`) + "</div>";
async function cargarVersion() {
  const r = await api("/actualizacion");
  if (!r.ok) return;
  const d = await r.json();
  const u = d.ultima;
  let texto = d.instalada ? `Versión ${textoVersion(d.version, d.nombre)}.` : "";
  if (u?.resultado === "ok" && u.version === d.version) texto += ` Actualizada el ${u.fecha} (antes: ${textoVersion(u.anterior, u.nombre_anterior)}).`;
  if (u?.resultado === "error") texto += ` La última actualización (a la ${textoVersion(u.version, u.nombre)}, el ${u.fecha}) no se pudo hacer: ${u.detalle}`;
  if (!d.instalada) texto += "Copia de desarrollo: las actualizaciones se aplican en la versión instalada.";
  document.getElementById("version-texto").textContent = texto;
  document.getElementById("version-caja").classList.toggle("error", u?.resultado === "error" && u.version !== d.version);
}

const dlgAct = document.getElementById("dlg-actualizar");
let paqueteAct = null;
const act = id => document.getElementById("act-" + id);

document.getElementById("btn-actualizar").onclick = () => {
  paqueteAct = null;
  act("archivo").value = "";
  act("resumen").hidden = true;
  act("error").textContent = "";
  act("ok").disabled = true;
  act("ok").textContent = "Actualizar ahora";
  act("archivo-caja").hidden = false;
  act("acciones").hidden = false;
  act("sub").textContent = "Elige el archivo de actualización (.gva) que te envió tu proveedor.";
  dlgAct.showModal();
};

act("archivo").addEventListener("change", async () => {
  const archivo = act("archivo").files[0];
  act("error").textContent = "";
  act("resumen").hidden = true;
  act("ok").disabled = true;
  if (!archivo) return;
  act("sub").textContent = "Revisando el archivo…";
  const base64 = await new Promise((ok, mal) => {
    const lector = new FileReader();
    lector.onload = () => ok(lector.result);
    lector.onerror = mal;
    lector.readAsDataURL(archivo);
  });
  paqueteAct = { nombre: archivo.name, archivo: base64 };
  const r = await enviar("/actualizacion", paqueteAct);
  act("sub").textContent = "Elige el archivo de actualización (.gva) que te envió tu proveedor.";
  if (!r.ok) { act("error").textContent = r.datos.detail; return; }
  const d = r.datos;
  act("resumen").hidden = false;
  act("resumen").innerHTML = `
    <div class="ver-par">${cifraVersion("Ahora", d.actual, d.nombre_actual)}<span class="ver-flecha" aria-hidden="true">→</span>${
      cifraVersion("Nueva", d.nueva, d.nombre_nuevo)}</div>
    ${d.novedades ? `<p class="nota" style="white-space:pre-line"><b>Qué trae:</b>\n${esc(d.novedades)}</p>` : ""}
    ${d.motivo ? "" : `<div class="advertencia">El inventario se reinicia: durante uno o dos minutos nadie podrá usarlo.
      Antes se guarda una copia de seguridad y, si la versión nueva no arranca, la app vuelve sola a la anterior.</div>`}`;
  if (d.motivo) { act("error").textContent = d.motivo; return; }
  act("ok").disabled = false;
});

document.getElementById("form-actualizar").addEventListener("submit", async e => {
  e.preventDefault();
  if (!paqueteAct) return;
  act("ok").disabled = true;
  act("ok").textContent = "Actualizando…";
  const r = await enviar("/actualizacion", { ...paqueteAct, confirmar: true });
  if (!r.ok) {
    act("error").textContent = r.datos.detail;
    act("ok").textContent = "Actualizar ahora";
    act("ok").disabled = false;
    return;
  }
  const nueva = r.datos.nueva, nombreNueva = textoVersion(r.datos.nueva, r.datos.nombre_nuevo);
  act("archivo-caja").hidden = true;
  act("acciones").hidden = true;
  act("resumen").hidden = true;
  act("sub").textContent = `Instalando la versión ${nombreNueva}. El inventario se está reiniciando; no cierres esta ventana…`;
  // Se espera a que vuelva con la versión nueva (o, si falló, con la anterior)
  const inicio = Date.now();
  await new Promise(ok => setTimeout(ok, 4000));
  while (Date.now() - inicio < 5 * 60 * 1000) {
    try {
      const v = await (await fetch("/version", { cache: "no-store" })).json();
      if (v.version === nueva) {
        act("sub").textContent = `Listo: ya está la versión ${nombreNueva}. Recargando…`;
        setTimeout(() => location.reload(), 1500);
        return;
      }
      const estado = await fetch("/actualizacion", { cache: "no-store" }).then(x => x.ok ? x.json() : null).catch(() => null);
      if (estado?.ultima?.resultado === "error" && estado.ultima.version === nueva) {
        act("sub").textContent = "";
        act("error").textContent = estado.ultima.detalle;
        act("acciones").hidden = false;
        act("ok").hidden = true;
        cargarVersion();
        return;
      }
    } catch (_) { /* reiniciándose */ }
    await new Promise(ok => setTimeout(ok, 2000));
  }
  act("sub").textContent = "";
  act("error").textContent = "El inventario tarda más de lo normal en volver. Espera unos minutos y recarga la página; si no responde, llama a tu proveedor.";
  act("acciones").hidden = false;
});

document.getElementById("btn-licencia").onclick = () => {
  document.getElementById("lic-clave").value = "";
  document.getElementById("lic-error").textContent = "";
  document.getElementById("lic-equipo").textContent = `Código de esta PC: ${lic.equipo}`;
  document.getElementById("dlg-licencia").showModal();
};
document.getElementById("form-licencia").addEventListener("submit", async e => {
  e.preventDefault();
  const r = await enviar("/licencia", { clave: document.getElementById("lic-clave").value });
  if (!r.ok) { document.getElementById("lic-error").textContent = r.datos.detail; return; }
  location.reload();
});

// ---------- Restaurar una copia ----------
const dlgRestaurar = document.getElementById("dlg-restaurar");
const rs = id => document.getElementById("rs-" + id);
const copiaElegida = () => document.querySelector('[name="copia"]:checked')?.value;
const revisarRestaurar = () => { rs("ok").disabled = !copiaElegida() || !rs("clave").value; };

document.getElementById("btn-restaurar").onclick = async () => {
  rs("clave").value = "";
  rs("error").textContent = "";
  revisarRestaurar();
  dlgRestaurar.showModal();
  const lista = await (await api("/respaldos/lista")).json();
  document.getElementById("copias").innerHTML = lista.length ? lista.map(c => `
    <li><label class="${c.ok ? "" : "danada"}">
      <input type="radio" name="copia" value="${esc(c.archivo)}" ${c.ok ? "" : "disabled"}>
      <span><span class="c-fecha">${esc(c.fecha)}</span>${c.etiqueta ? ` <span class="pastilla bajo">${esc(c.etiqueta)}</span>` : ""}
        <span class="c-dato">${c.ok
          ? `${num(c.productos)} productos · ${num(c.movimientos)} movimientos${c.ultimo_movimiento
              ? ` · último movimiento: ${fechaISO(c.ultimo_movimiento.slice(0, 10))} ${esc(c.ultimo_movimiento.slice(11, 16))}` : ""}`
          : "Copia dañada: no se puede restaurar"} · ${num(c.tamano_kb)} KB</span></span>
    </label></li>`).join("")
    : '<li class="tenue" style="padding:10px 0">Todavía no hay copias. Usa «Hacer copia ahora».</li>';
  document.querySelectorAll('[name="copia"]').forEach(r => r.onchange = revisarRestaurar);
};
rs("clave").addEventListener("input", revisarRestaurar);

document.getElementById("form-restaurar").addEventListener("submit", async e => {
  e.preventDefault();
  const elegida = document.querySelector('[name="copia"]:checked');
  const fecha = elegida.closest("label").querySelector(".c-fecha").textContent;
  if (!confirm(`¿Seguro? El inventario volverá a como estaba el ${fecha}.`)) return;
  rs("ok").disabled = true;
  rs("ok").textContent = "Restaurando…";
  const r = await enviar("/respaldos/restaurar", { archivo: elegida.value, clave: rs("clave").value });
  rs("ok").textContent = "Restaurar";
  if (!r.ok) { rs("error").textContent = r.datos.detail; revisarRestaurar(); return; }
  rs("clave").value = "";
  location.href = r.datos.sigue_dentro ? "/admin" : "/login";
});

// ---------- Reporte de estado al proveedor ----------
const dlgReporte = document.getElementById("dlg-reporte");
const rp = id => document.getElementById("rp-" + id);
let reporte = null;

function dibujarReporte(r) {
  reporte = r;
  const ultimo = r.ultimo ? ` Último envío: ${r.ultimo.slice(0, 10).split("-").reverse().join("/")} ${r.ultimo.slice(11, 16)}.` : "";
  document.getElementById("reporte-texto").textContent = r.activo
    ? `Activo: se envía ${r.frecuencia === "diaria" ? "cada día" : "cada semana"} a ${r.destino}.${ultimo}`
    : "Desactivado. Tu proveedor puede saber si la app funciona bien sin venir, con un resumen técnico por correo.";
  const error = document.getElementById("reporte-error");
  error.hidden = !r.error;
  error.textContent = r.error ? "Último error: " + r.error : "";
  document.getElementById("reporte-caja").classList.toggle("activo", r.activo && !r.error);
  document.getElementById("reporte-caja").classList.toggle("error", !!r.error);
  document.getElementById("btn-reporte").textContent = r.activo ? "Cambiar" : "Configurar";
}

function dibujarVista(v) {
  rp("vista").innerHTML = `<p class="tenue" style="margin:8px 0">Período: ${esc(v.periodo)}</p>` +
    v.secciones.map(([titulo, filas]) => `<h3>${esc(titulo)}</h3><table>${filas.map(([etq, valor, alerta]) =>
      `<tr><td>${esc(etq)}</td><td class="${alerta ? "alerta" : ""}">${esc(String(valor))}${alerta ? " (revisar)" : ""}</td></tr>`).join("")}</table>`).join("") +
    (v.errores.length ? `<h3>Errores recientes</h3><ul class="errores-rep">${v.errores.map(e => `<li>${esc(e)}</li>`).join("")}</ul>` : "");
}

async function cargarReporte() {
  const r = await api("/reporte-estado");
  if (!r.ok) return;
  const d = await r.json();
  dibujarReporte(d);
  dibujarVista(d.vista);
}

document.getElementById("btn-reporte").onclick = async () => {
  await cargarReporte();
  rp("activo").checked = reporte.activo || !reporte.ultimo;
  rp("destino").value = reporte.destino;
  rp("frecuencia").value = reporte.frecuencia;
  rp("sin-correo").hidden = reporte.correo_listo;
  rp("error").textContent = "";
  dlgReporte.showModal();
};

async function guardarReporte() {
  const r = await enviarJSON("/reporte-estado", {
    activo: rp("activo").checked, destino: rp("destino").value, frecuencia: rp("frecuencia").value,
  }, "PUT");
  if (!r.ok) { rp("error").textContent = r.datos.detail; return false; }
  dibujarReporte(r.datos);
  return true;
}

document.getElementById("form-reporte").addEventListener("submit", async e => {
  e.preventDefault();
  if (!await guardarReporte()) return;
  dlgReporte.close();
  aviso("Configuración guardada", { texto: reporte.activo ? "El reporte de estado está activo." : "El reporte de estado está desactivado.", tipo: "exito" });
});

rp("enviar").onclick = async () => {
  const b = rp("enviar");
  if (!await guardarReporte()) return;
  b.disabled = true;
  b.textContent = "Enviando…";
  const r = await enviar("/reporte-estado/enviar");
  b.disabled = false;
  b.textContent = "Guardar y enviar ahora";
  if (!r.ok) { rp("error").textContent = r.datos.detail; cargarReporte(); return; }
  dibujarReporte(r.datos);
  dlgReporte.close();
  aviso("Reporte enviado", { texto: `Le llegó a ${r.datos.destino}.`, tipo: "exito", ms: 6000 });
};

// ---------- Avisos por correo ----------
const dlgCorreo = document.getElementById("dlg-correo");
const co = id => document.getElementById("co-" + id);
let configCorreo = null;

function dibujarCorreo(c) {
  configCorreo = c;
  const caja = document.getElementById("correo-caja");
  const texto = document.getElementById("correo-texto");
  texto.textContent = c.activo
    ? `Activos: se avisa a ${c.destinatarios.join(", ")}.` + (c.ultimo_envio ? ` Último correo enviado: ${c.ultimo_envio}.` : "")
    : "Desactivados. Configúralos para recibir un correo cuando algo quede bajo el mínimo.";
  const error = document.getElementById("correo-error");
  error.hidden = !c.ultimo_error;
  error.textContent = c.ultimo_error ? "Último error: " + c.ultimo_error : "";
  caja.classList.toggle("activo", c.activo && !c.ultimo_error);
  caja.classList.toggle("error", !!c.ultimo_error);
  document.getElementById("btn-correo").textContent = c.activo ? "Cambiar" : "Configurar";
}

async function cargarCorreo() {
  const r = await api("/correo");
  if (r.ok) dibujarCorreo(await r.json());
}

document.getElementById("btn-correo").onclick = () => {
  const c = configCorreo;
  co("activo").checked = c.activo || !c.clave_guardada;   // al configurar por primera vez, ya marcado
  co("destinatarios").value = c.destinatarios.join(", ");
  co("usuario").value = c.usuario;
  co("clave").value = "";
  co("clave").placeholder = c.clave_guardada ? "Guardada. Escribe solo si quieres cambiarla" : "16 letras";
  co("servidor").value = c.servidor;
  co("puerto").value = c.puerto;
  co("enlace").value = c.enlace || (location.hostname === "localhost" ? "" : location.origin);
  co("error").textContent = "";
  dlgCorreo.showModal();
};

async function guardarCorreo() {
  const r = await enviarJSON("/correo", {
    activo: co("activo").checked,
    destinatarios: co("destinatarios").value,
    usuario: co("usuario").value,
    clave: co("clave").value ? co("clave").value : null,   // vacío = conservar la guardada
    servidor: co("servidor").value,
    puerto: parseInt(co("puerto").value) || 587,
    enlace: co("enlace").value,
  }, "PUT");
  if (!r.ok) { co("error").textContent = r.datos.detail; return false; }
  dibujarCorreo(r.datos);
  return true;
}

document.getElementById("form-correo").addEventListener("submit", async e => {
  e.preventDefault();
  if (!await guardarCorreo()) return;
  dlgCorreo.close();
  aviso("Configuración guardada", { texto: configCorreo.activo ? "Los avisos por correo están activos." : "Los avisos por correo están desactivados.", tipo: "exito" });
});

co("probar").onclick = async () => {
  const b = co("probar");
  if (!await guardarCorreo()) return;
  b.disabled = true;
  b.textContent = "Enviando…";
  const r = await enviar("/correo/prueba");
  b.disabled = false;
  b.textContent = "Guardar y enviar confirmación";
  cargarCorreo();
  if (!r.ok) { co("error").textContent = r.datos.detail; return; }
  dlgCorreo.close();
  aviso("Correo de confirmación enviado", { texto: `Revisa la bandeja de ${r.datos.destinatarios.join(", ")} (y la carpeta de spam).`, tipo: "exito", ms: 8000 });
};

// ---------- Empresa: nombre, datos y logo ----------
const dlgEmpresa = document.getElementById("dlg-empresa");
const em = id => document.getElementById("em-" + id);
let empresa = null;
// Logo en edición: null = sin cambios, objeto = imagen elegida, "quitar" = borrar el actual
let logoNuevo = null, hayLogo = false;

const fondoEmpresa = () => document.querySelector('[name="em-fondo"]:checked')?.value || "claro";

function dibujarEmpresa(e) {
  empresa = e;
  em("titulo").textContent = e.configurada ? e.nombre : "Tu empresa";
  const datos = [e.ruc && `RUC ${e.ruc}`, e.direccion, e.telefono].filter(Boolean);
  em("texto").textContent = e.configurada
    ? (datos.join(" · ") || "Agrega RUC, dirección y teléfono para que salgan en los reportes.")
    : "Aún no está configurada: la app muestra el nombre y el logo de GVA. Pon los de tu empresa.";
  em("logo-actual").innerHTML = e.logo_propio ? logoHTML(e) : "";
  document.getElementById("btn-empresa").textContent = e.configurada ? "Editar" : "Configurar";
}

async function cargarEmpresa() {
  const r = await api("/empresa");
  if (r.ok) dibujarEmpresa(await r.json());
}

function vistaEmpresa() {
  const nombre = em("nombre").value.trim() || "Nombre de tu empresa";
  let src = "";
  if (logoNuevo?.vista) src = logoNuevo.vista;
  else if (hayLogo && logoNuevo !== "quitar") src = `/marca/logo?v=${empresa.version}`;
  const img = src ? `<span class="marca-gva fondo-${fondoEmpresa()}"><img src="${src}" alt=""></span>` : "";
  em("vista").innerHTML = img + `<span class="nombre-marca">${esc(nombre)}</span>`;
  em("fondos").hidden = em("quitar").hidden = !src;
  em("elegir").textContent = src ? "Cambiar imagen" : "Elegir imagen";
}

document.getElementById("btn-empresa").onclick = () => {
  const e = empresa;
  em("nombre").value = e.configurada ? e.nombre : "";
  em("corto").value = e.configurada ? e.nombre_corto : "";
  em("ruc").value = e.ruc; em("direccion").value = e.direccion; em("telefono").value = e.telefono;
  logoNuevo = null;
  hayLogo = e.logo_propio;
  document.querySelector(`[name="em-fondo"][value="${e.logo_propio ? e.logo_fondo : "claro"}"]`).checked = true;
  em("error").textContent = "";
  // Con licencia, el nombre y el RUC no se cambian aquí
  em("nombre").readOnly = em("ruc").readOnly = !!lic?.valida;
  em("nombre").title = em("ruc").title = lic?.valida ? "Viene de la licencia" : "";
  vistaEmpresa();
  dlgEmpresa.showModal();
};
em("nombre").oninput = vistaEmpresa;
document.querySelectorAll('[name="em-fondo"]').forEach(r => r.onchange = vistaEmpresa);
em("elegir").onclick = () => em("archivo").click();
em("quitar").onclick = () => { logoNuevo = "quitar"; vistaEmpresa(); };
em("archivo").onchange = async ev => {
  const archivo = ev.target.files[0];
  ev.target.value = "";
  if (!archivo) return;
  try {
    logoNuevo = await prepararLogo(archivo);
  } catch (err) {
    em("error").textContent = err.message;
    return;
  }
  document.querySelector(`[name="em-fondo"][value="${logoNuevo.fondo}"]`).checked = true;
  em("error").textContent = "";
  vistaEmpresa();
};

em("form").addEventListener("submit", async ev => {
  ev.preventDefault();
  const ok = em("ok");
  ok.disabled = true;
  ok.textContent = "Guardando…";
  try {
    const r = await enviarJSON("/empresa", {
      nombre: em("nombre").value, nombre_corto: em("corto").value, ruc: em("ruc").value,
      direccion: em("direccion").value, telefono: em("telefono").value,
    }, "PUT");
    if (!r.ok) { em("error").textContent = r.datos.detail; return; }
    const fondo = fondoEmpresa();
    let logo = logoNuevo?.vista ? logoNuevo : null;
    if (!logo && hayLogo && logoNuevo !== "quitar" && fondo !== empresa.logo_fondo) {
      // Solo cambió el fondo: se rehacen los íconos con el logo actual
      const blob = await (await api(`/marca/logo?v=${empresa.version}`)).blob();
      logo = await prepararLogo(new File([blob], "logo", { type: blob.type }));
    }
    if (logo) {
      const rl = await enviarJSON("/empresa/logo", { imagen: logo.imagen, fondo, iconos: iconosLogo(logo.img, fondo) }, "PUT");
      if (!rl.ok) { em("error").textContent = rl.datos.detail; return; }
    } else if (logoNuevo === "quitar") {
      await enviarJSON("/empresa/logo", undefined, "DELETE");
    }
    location.reload();   // la barra superior y el ícono muestran la nueva marca
  } finally {
    ok.disabled = false;
    ok.textContent = "Guardar";
  }
});

// ---------- Secciones de Ajustes (se recuerda en la dirección: /admin#seguridad) ----------
// ---------- Almacenes ----------
const dlgAlm = document.getElementById("dlg-alm");
let almEditando = null;

async function cargarAlmacenesAj() {
  const lista = await cargarAlmacenes(true);
  const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;
  const activos = lista.filter(a => a.activo).length;
  document.getElementById("lista-alm").innerHTML = lista.map(a => `
    <div class="aj-fila">
      <div class="aj-info"><h3>${esc(a.nombre)}</h3>
        <p class="sub">${[!a.activo && "Desactivado", a.principal && activos > 1 && "Principal: aquí va lo que no dice almacén",
          a.activo && (a.productos_con_stock ? plural(a.productos_con_stock, "producto con stock", "productos con stock") : "Sin stock")]
          .filter(Boolean).join(" · ")}</p></div>
      <div class="respaldo-botones">
        <button class="btn btn-sec" data-renombrar="${a.id}">Renombrar</button>
        <button class="btn btn-sec" data-alm-activo="${a.id}">${a.activo ? "Desactivar" : "Reactivar"}</button>
      </div>
    </div>`).join("") + (lista.length < 2 ? `
    <div class="aj-fila"><p class="sub">Con un solo almacén la app funciona como siempre. Crea otro si guardas la mercadería en más de un lugar.</p></div>` : "");
  document.querySelectorAll("[data-renombrar]").forEach(b => b.onclick = () =>
    abrirAlm(lista.find(a => a.id === Number(b.dataset.renombrar))));
  document.querySelectorAll("[data-alm-activo]").forEach(b => b.onclick = async () => {
    const a = lista.find(x => x.id === Number(b.dataset.almActivo));
    b.disabled = true;
    const r = await enviar(`/almacenes/${a.id}/activo`, { activo: !a.activo });
    b.disabled = false;
    if (!r.ok) { aviso("No se pudo", { texto: r.datos.detail, tipo: "alerta", ms: 7000 }); return; }
    aviso(a.activo ? "Almacén desactivado" : "Almacén reactivado", { texto: a.nombre, tipo: "exito" });
    cargarAlmacenesAj();
  });
}

function abrirAlm(a) {
  almEditando = a || null;
  document.getElementById("alm-titulo").textContent = a ? `Renombrar ${a.nombre}` : "Nuevo almacén";
  document.getElementById("alm-sub").textContent = a ? "Los movimientos que ya tiene siguen siendo suyos."
    : "Por ejemplo: Materia prima, Producto terminado, Tienda.";
  document.getElementById("alm-ok").textContent = a ? "Guardar" : "Crear";
  document.getElementById("alm-nombre").value = a ? a.nombre : "";
  document.getElementById("alm-error").textContent = "";
  dlgAlm.showModal();
  document.getElementById("alm-nombre").select();
}
document.getElementById("btn-nuevo-alm").onclick = () => abrirAlm(null);
document.getElementById("form-alm").addEventListener("submit", async e => {
  e.preventDefault();
  const nombre = document.getElementById("alm-nombre").value.trim();
  const r = almEditando ? await enviarJSON(`/almacenes/${almEditando.id}`, { nombre }, "PUT")
                        : await enviar("/almacenes", { nombre });
  if (!r.ok) { document.getElementById("alm-error").textContent = r.datos.detail; return; }
  dlgAlm.close();
  aviso(almEditando ? "Almacén renombrado" : "Almacén creado", { texto: nombre, tipo: "exito" });
  cargarAlmacenesAj();
});

const SECCIONES = ["empresa", "usuarios", "almacenes", "conexion", "avisos", "seguridad", "licencia"];
function mostrarSeccion(id) {
  if (!SECCIONES.includes(id)) id = "empresa";
  document.querySelectorAll("[data-panel]").forEach(p => { p.hidden = p.dataset.panel !== id; });
  document.querySelectorAll(".aj-menu a").forEach(a => {
    const es = a.dataset.seccion === id;
    a.classList.toggle("activo", es);
    if (es) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  // En el celular el menú se desliza de lado: que se vea la sección elegida
  const activo = document.querySelector(".aj-menu a.activo");
  const menu = document.querySelector(".aj-menu");
  if (activo && menu.scrollWidth > menu.clientWidth) menu.scrollLeft = activo.offsetLeft - 16;
}
window.addEventListener("hashchange", () => mostrarSeccion(location.hash.slice(1)));
mostrarSeccion(location.hash.slice(1));

// Punto en el menú cuando algo de esa sección necesita atención
function marcarMenu() {
  document.querySelector('[data-punto="seguridad"]').hidden = document.getElementById("disco-caja").hidden &&
    !["respaldo-caja", "externa-caja"].some(id => ["viejo", "error"].some(c => document.getElementById(id).classList.contains(c)));
  document.querySelector('[data-punto="avisos"]').hidden =
    !["correo-caja", "reporte-caja"].some(id => document.getElementById(id).classList.contains("error"));
}
const vigilar = new MutationObserver(marcarMenu);
["respaldo-caja", "externa-caja", "disco-caja", "correo-caja", "reporte-caja"].forEach(id =>
  vigilar.observe(document.getElementById(id), { attributes: true, attributeFilter: ["class", "hidden"] }));

montarMarco("usuarios").then(datos => { yo = datos; cargar(); cargarEmpresa(); cargarAlmacenesAj(); cargarRed(); cargarLicencia(); cargarVersion(); cargarRespaldo(); cargarCorreo(); cargarReporte(); });
