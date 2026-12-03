// Código de la página proveedores.html. Va en su propio archivo (no dentro del HTML) para que la política de
// seguridad no tenga que permitir código escrito dentro de las páginas.

const $ = id => document.getElementById(id);
let proveedores = [];
let dias = 30;
let editando = null;
let pedido = 0;

async function cargar() {
  const mio = ++pedido;
  const datos = await (await api("/proveedores?dias=" + dias)).json();
  if (mio !== pedido) return;
  proveedores = datos;
  dibujar();
}

const periodo = () => dias === 365 ? "el último año" : `los últimos ${dias} días`;

function dibujar() {
  const texto = $("buscar").value.toLowerCase();
  $("cab-compras").textContent = dias === 365 ? "Compras (1 año)" : `Compras (${dias} días)`;
  const activos = proveedores.filter(p => p.activo);
  const total = activos.reduce((s, p) => s + p.total, 0);
  $("total-periodo").innerHTML = proveedores.length
    ? `Compras de ${periodo()} a proveedores: <strong>${soles(total)}</strong>` : "";

  const visibles = proveedores.filter(p =>
    [p.nombre, p.ruc, p.contacto, p.telefono].join(" ").toLowerCase().includes(texto))
    .sort((a, b) => (b.activo - a.activo) || (b.total - a.total) || a.nombre.localeCompare(b.nombre));
  const lista = $("lista");
  if (!visibles.length) {
    lista.innerHTML = proveedores.length
      ? `<div class="vacio"><strong>Ningún proveedor coincide</strong>Prueba con otro nombre.</div>`
      : `<div class="vacio"><strong>Todavía no hay proveedores</strong>Usa “Nuevo proveedor” para agregar el primero.</div>`;
    return;
  }
  lista.innerHTML = visibles.map(p => `
    <div class="fila prov ${p.activo ? "" : "inactivo"}">
      <div class="pv-info">
        <button class="p-nombre-btn pv-nombre" data-accion="abrirDetalle" data-args='[${p.id}]' title="Ver compras">${esc(p.nombre)}</button>
        <span class="codigo">${p.ruc ? "RUC " + esc(p.ruc) : "Sin RUC"} ${p.activo ? "" : '<span class="pastilla desactivado">Desactivado</span>'}</span>
      </div>
      <div class="pv-contacto">
        ${p.contacto ? `<span>${esc(p.contacto)}</span>` : ""}
        ${p.telefono ? `<a href="tel:${esc(p.telefono.replace(/\s/g, ""))}">${esc(p.telefono)}</a>` : ""}
        ${!p.contacto && !p.telefono ? '<span>Sin datos de contacto</span>' : ""}
      </div>
      <span class="pv-prods tenue">${p.productos ? `${p.productos} ${p.productos === 1 ? "producto" : "productos"}` : "—"}</span>
      <div class="pv-total">
        <span class="cifra">${soles(p.total)}</span>
        <small>${p.compras ? `${p.compras} ${p.compras === 1 ? "compra" : "compras"}, última ${esc(p.ultima_compra)}` : "Sin compras en el período"}</small>
      </div>
      <div class="pv-acc">
        <button class="btn btn-sec" data-accion="abrirProveedor" data-args='[${p.id}]'>Editar</button>
        <button class="btn btn-sec" data-accion="alternar" data-args='[${p.id}]'>${p.activo ? "Desactivar" : "Activar"}</button>
      </div>
    </div>`).join("");
}

$("buscar").addEventListener("input", dibujar);
document.querySelectorAll("[data-dias]").forEach(b => b.addEventListener("click", () => {
  dias = Number(b.dataset.dias);
  document.querySelectorAll("[data-dias]").forEach(x => x.setAttribute("aria-pressed", x === b));
  cargar();
}));

// ---------- Nuevo / editar ----------
const dlgProv = $("dlg-prov");
const CAMPOS = ["nombre", "ruc", "telefono", "contacto", "notas"];

function abrirProveedor(id) {
  editando = id ? proveedores.find(p => p.id === id) : null;
  $("form-prov").reset();
  $("pv-error").textContent = "";
  $("pv-titulo").textContent = editando ? "Editar proveedor" : "Nuevo proveedor";
  $("pv-ok").textContent = editando ? "Guardar cambios" : "Guardar proveedor";
  if (editando) CAMPOS.forEach(c => $("pv-" + c).value = editando[c] || "");
  dlgProv.showModal();
  $("pv-nombre").focus();
}
$("btn-nuevo").onclick = () => abrirProveedor(null);
$("btn-pdf").onclick = () => { location.href = "/reporte?tipo=compras&dias=" + dias; };

$("form-prov").addEventListener("submit", async e => {
  e.preventDefault();
  const datos = Object.fromEntries(CAMPOS.map(c => [c, $("pv-" + c).value]));
  const r = editando
    ? await enviarJSON(`/proveedores/${editando.id}`, datos, "PUT")
    : await enviar("/proveedores", datos);
  if (!r.ok) { $("pv-error").textContent = r.datos.detail; return; }
  dlgProv.close();
  aviso(editando ? "Cambios guardados" : "Proveedor guardado", { texto: r.datos.nombre, tipo: "exito" });
  cargar();
});

async function alternar(id) {
  const p = proveedores.find(x => x.id === id);
  const r = await enviar(`/proveedores/${id}/activo`, { activo: !p.activo });
  if (!r.ok) { aviso("No se pudo cambiar", { texto: r.datos.detail, tipo: "error" }); return; }
  aviso(r.datos.activo ? "Proveedor activado" : "Proveedor desactivado", {
    texto: r.datos.activo ? "" : "Ya no aparecerá al registrar compras. Su historial se conserva.", tipo: "exito" });
  cargar();
}

// ---------- Detalle de compras ----------
const dlgDet = $("dlg-det");

async function abrirDetalle(id) {
  const d = await (await api(`/proveedores/${id}/compras?dias=${dias}`)).json();
  $("det").innerHTML = `
    <div class="det-cab">
      <div>
        <span class="codigo">${d.ruc ? "RUC " + esc(d.ruc) : "Sin RUC"}</span>
        <h2 style="margin-top:4px">${esc(d.nombre)}</h2>
      </div>
      <button class="ficha-cerrar" aria-label="Cerrar" data-cerrar-det>×</button>
    </div>
    <div class="det-datos">
      ${d.contacto ? `<span>Contacto<strong>${esc(d.contacto)}</strong></span>` : ""}
      ${d.telefono ? `<span>Teléfono<strong><a href="tel:${esc(d.telefono.replace(/\s/g, ""))}">${esc(d.telefono)}</a></strong></span>` : ""}
      <span>Comprado en ${periodo()}<strong>${soles(d.total)}</strong></span>
    </div>
    ${d.notas ? `<p class="tenue" style="margin:0">${esc(d.notas)}</p>` : ""}
    <section>
      <h3>Proveedor habitual de</h3>
      <p class="tenue" style="margin:0">${d.productos.length ? d.productos.map(p => esc(p.nombre)).join(", ")
        : "Ningún producto lo tiene como proveedor habitual. Puedes asignarlo con el lápiz de cada producto."}</p>
    </section>
    <section>
      <h3>Compras de ${periodo()}</h3>
      ${d.compras.length ? `<ul class="det-compras">${d.compras.map(c => `
        <li><span class="fecha">${esc(c.fecha.slice(0, 10))}</span>
          <span>${esc(c.producto)}<br><span class="cant">${num(c.cantidad)} ${esc(c.unidad)} a ${soles(c.costo_unitario)}, registró ${esc(c.usuario)}</span></span>
          <span class="monto">${soles(c.total)}</span></li>`).join("")}</ul>`
        : '<p class="tenue" style="margin:0">No hay compras en este período.</p>'}
    </section>`;
  $("det").querySelector("[data-cerrar-det]").onclick = () => dlgDet.close();
  dlgDet.showModal();
}

document.querySelectorAll("[data-cerrar]").forEach(b =>
  b.addEventListener("click", () => b.closest("dialog").close()));

montarMarco("proveedores").then(() => conectarEnVivo(m => m.evento === "stock_cambiado" && cargar(), cargar));
