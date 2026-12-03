// Código de la página ordenes.html. Va en su propio archivo (no dentro del HTML) para que la política de
// seguridad no tenga que permitir código escrito dentro de las páginas.

const $ = id => document.getElementById(id);
let ordenes = [], estado = "pendiente", proveedores = [], insumos = [], sugerido = [];

// ---------- Lista ----------
async function cargar() {
  const r = await api("/ordenes" + (estado ? "?estado=" + estado : ""));
  ordenes = r.ok ? await r.json() : [];
  dibujar();
}

const NOMBRE_ESTADO_OC = { pendiente: "Pendiente", recibida: "Recibida", anulada: "Anulada" };

function dibujar() {
  const caja = $("lista");
  if (!ordenes.length) {
    caja.innerHTML = `<div class="vacio"><strong>${estado === "pendiente" ? "No hay órdenes pendientes" : "No hay órdenes aquí"}</strong>${
      estado === "pendiente" ? "Crea una con «+ Nueva orden»: se arma sola con lo que falta reponer." : "Elige otro estado."}</div>`;
    return;
  }
  caja.innerHTML = ordenes.map(o => `
    <div class="fila ord ${o.estado}">
      <span><span class="o-num">${esc(o.numero)}</span><br><span class="tenue" style="font-size:13px">${esc(o.fecha.slice(0, 10))}</span></span>
      <span class="o-prov">${o.proveedor ? esc(o.proveedor.nombre) : '<span class="tenue">Sin proveedor</span>'}</span>
      <span class="o-prods">${o.lineas.length} ${o.lineas.length === 1 ? "insumo" : "insumos"}: ${
        esc(o.lineas.slice(0, 3).map(l => l.nombre).join(", "))}${o.lineas.length > 3 ? "…" : ""}</span>
      <span><span class="pastilla ${o.estado}">${NOMBRE_ESTADO_OC[o.estado]}</span></span>
      <span class="o-total">${soles(o.total)}</span>
      <span class="o-acc">
        <a class="btn btn-sec" href="/reporte?tipo=orden&id=${o.id}">Imprimir</a>
        ${o.estado === "pendiente" ? `<a class="btn btn-entrada" href="/?orden=${o.id}">Recibir</a>
          <button class="btn btn-sec" data-accion="abrirAnular" data-args='[${o.id}]'>Anular</button>` : ""}
      </span>
      ${o.estado !== "pendiente" ? `<div class="o-cierre">${o.estado === "recibida" ? "Recibida" : "Anulada"} por ${esc(o.cerrada_por)} el ${
        esc(o.cerrada_fecha)}${o.detalle_cierre ? (o.estado === "recibida" ? ` · Doc. ${esc(o.detalle_cierre)}` : `: ${esc(o.detalle_cierre)}`) : ""}</div>` : ""}
    </div>`).join("");
}

document.querySelectorAll("[data-estado]").forEach(b => b.addEventListener("click", () => {
  estado = b.dataset.estado;
  document.querySelectorAll("[data-estado]").forEach(x => x.setAttribute("aria-pressed", x === b));
  cargar();
}));

// ---------- Nueva orden ----------
const dlgNueva = $("dlg-nueva");

async function datosParaOrden() {
  const [rp, rprod, rs] = await Promise.all(["/proveedores", "/productos", "/reportes/stock-bajo?tipo=insumo"].map(u => api(u)));
  proveedores = (await rp.json()).filter(p => p.activo);
  insumos = (await rprod.json()).filter(p => p.activo && p.tipo !== "terminado");
  sugerido = (await rs.json()).productos;
}

function lineaOrden(l = {}) {
  const div = document.createElement("div");
  div.className = "o-linea";
  div.innerHTML = `
    <label class="campo o-prod"><span class="visualmente-oculto">Insumo</span>
      <select class="o-p"><option value="">Elige el insumo…</option>${insumos.map(p =>
        `<option value="${p.id}">${esc(p.codigo)} · ${esc(p.nombre)} (${esc(p.unidad)})</option>`).join("")}</select></label>
    <label class="campo"><span class="o-etq">Cantidad</span><input class="o-cant" type="number" inputmode="decimal" min="0" step="any" placeholder="Cantidad"></label>
    <label class="campo"><span class="o-etq">Costo c/u (S/)</span><input class="o-costo" type="number" inputmode="decimal" min="0" step="any" placeholder="Costo c/u"></label>
    <span class="o-sub"></span>
    <button type="button" class="btn btn-sec o-quitar" title="Quitar esta línea" aria-label="Quitar esta línea">×</button>`;
  const q = s => div.querySelector(s);
  if (l.producto_id) q(".o-p").value = l.producto_id;
  if (l.cantidad) q(".o-cant").value = l.cantidad;
  if (l.costo_unitario !== undefined) q(".o-costo").value = l.costo_unitario || "";
  q(".o-p").addEventListener("change", () => {
    // Al elegir el insumo se propone su último costo
    const p = insumos.find(x => x.id === Number(q(".o-p").value));
    if (p && !q(".o-costo").value) q(".o-costo").value = p.costo || "";
    totalOrden();
  });
  q(".o-cant").addEventListener("input", totalOrden);
  q(".o-costo").addEventListener("input", totalOrden);
  q(".o-quitar").onclick = () => { div.remove(); if (!$("o-lineas").children.length) $("o-lineas").appendChild(lineaOrden()); totalOrden(); };
  return div;
}

function leerLineas() {
  return [...$("o-lineas").children].map(d => ({
    div: d, producto_id: Number(d.querySelector(".o-p").value) || null,
    cantidad: parseFloat(d.querySelector(".o-cant").value), costo_unitario: parseFloat(d.querySelector(".o-costo").value) || 0,
  }));
}

function totalOrden() {
  let total = 0;
  for (const l of leerLineas()) {
    const sub = l.producto_id && l.cantidad > 0 ? l.cantidad * l.costo_unitario : 0;
    l.div.querySelector(".o-sub").textContent = sub ? soles(sub) : "";
    total += sub;
  }
  $("o-total").innerHTML = `Total estimado: <strong>${soles(total)}</strong>`;
  const enOrden = new Set(leerLineas().map(l => l.producto_id));
  for (const c of $("o-sug").querySelectorAll("[data-sug]")) c.checked = enOrden.has(Number(c.dataset.sug));
}

// ---------- Sugerencias: todo lo agotado o con stock bajo, de cualquier proveedor ----------
const NOMBRE_FALTA = { agotado: "Agotado", bajo: "Stock bajo" };
const habitualDe = id => insumos.find(x => x.id === id)?.proveedor_id || null;
const faltantes = () => sugerido.filter(s => s.faltante > 0 && insumos.some(p => p.id === s.id));

function dibujarSugerencias() {
  const lista = faltantes();   // primero los agotados (así viene del servidor)
  $("o-sug").innerHTML = lista.length ? lista.map(s => {
    const prov = proveedores.find(p => p.id === habitualDe(s.id));
    return `<label class="o-sug-fila"><input type="checkbox" data-sug="${s.id}">
      <span><strong>${esc(s.codigo)} · ${esc(s.nombre)}</strong><span class="pastilla ${s.estado}">${NOMBRE_FALTA[s.estado]}</span><br>
      <span class="tenue">Falta ${num(s.faltante)} ${esc(s.unidad)} · ${prov ? esc(prov.nombre) : "sin proveedor habitual"}</span></span></label>`;
  }).join("") : '<p class="tenue" style="margin:6px 8px">No hay insumos agotados ni con stock bajo. Agrega abajo lo que quieras pedir.</p>';
}

function quitarVacias() {
  for (const d of [...$("o-lineas").children])
    if (!d.querySelector(".o-p").value && !d.querySelector(".o-cant").value) d.remove();
}
function asegurarUna() { if (!$("o-lineas").children.length) $("o-lineas").appendChild(lineaOrden()); }

// Marcar agrega la línea (con lo que falta y su último costo); desmarcar la quita
function marcarSugerencia(id, si) {
  const existente = [...$("o-lineas").children].find(d => Number(d.querySelector(".o-p").value) === id);
  if (si && !existente) {
    const s = sugerido.find(x => x.id === id);
    quitarVacias();
    $("o-lineas").appendChild(lineaOrden({ producto_id: id, cantidad: Math.ceil(s.faltante * 100) / 100, costo_unitario: s.costo || 0 }));
  }
  if (!si && existente) { existente.remove(); asegurarUna(); }
  totalOrden();
}
$("o-sug").addEventListener("change", e => {
  const c = e.target.closest("[data-sug]");
  if (c) marcarSugerencia(Number(c.dataset.sug), c.checked);
});

// Al elegir el proveedor vienen marcados sus insumos (los demás quedan para marcar si se quiere)
function marcarDelProveedor(proveedorId) {
  for (const s of faltantes()) marcarSugerencia(s.id, habitualDe(s.id) === proveedorId);
  asegurarUna();
  totalOrden();
}

async function abrirNueva(proveedorId) {
  await datosParaOrden();
  $("form-nueva").reset();
  $("o-error").textContent = "";
  $("o-lineas").innerHTML = "";
  $("o-proveedor").innerHTML = '<option value="">Sin proveedor</option>' +
    proveedores.map(p => `<option value="${p.id}">${esc(p.nombre)}</option>`).join("");
  dibujarSugerencias();
  // Si no se indicó, el proveedor del primer insumo que falta (el más urgente)
  const elegido = proveedorId ?? (faltantes().map(s => habitualDe(s.id)).find(Boolean) || null);
  $("o-proveedor").value = elegido ?? "";
  marcarDelProveedor(elegido);
  dlgNueva.showModal();
}

$("o-proveedor").addEventListener("change", () =>
  marcarDelProveedor($("o-proveedor").value ? Number($("o-proveedor").value) : null));
$("o-agregar").onclick = () => { const d = lineaOrden(); $("o-lineas").appendChild(d); d.querySelector(".o-p").focus(); };
$("btn-nueva").onclick = () => abrirNueva();

$("form-nueva").addEventListener("submit", async e => {
  e.preventDefault();
  $("o-error").textContent = "";
  const lineas = leerLineas().filter(l => l.producto_id || l.cantidad);
  if (!lineas.length) { $("o-error").textContent = "Agrega al menos un insumo."; return; }
  const mala = lineas.find(l => !l.producto_id || !(l.cantidad > 0));
  if (mala) { $("o-error").textContent = mala.producto_id ? "Indica la cantidad de cada insumo." : "Elige el insumo de cada línea."; return; }
  $("o-ok").disabled = true;
  const r = await enviar("/ordenes", {
    proveedor_id: $("o-proveedor").value ? Number($("o-proveedor").value) : null,
    nota: $("o-nota").value.trim(),
    lineas: lineas.map(({ producto_id, cantidad, costo_unitario }) => ({ producto_id, cantidad, costo_unitario })),
  });
  $("o-ok").disabled = false;
  if (!r.ok) { $("o-error").textContent = r.datos.detail; return; }
  dlgNueva.close();
  location.href = `/reporte?tipo=orden&id=${r.datos.id}`;
});

// ---------- Anular ----------
let anulando = null;
function abrirAnular(id) {
  anulando = ordenes.find(o => o.id === id);
  $("form-anular").reset();
  $("a-error").textContent = "";
  $("a-titulo").textContent = `Anular orden ${anulando.numero}`;
  $("dlg-anular").showModal();
}
$("form-anular").addEventListener("submit", async e => {
  e.preventDefault();
  $("a-ok").disabled = true;
  const r = await enviar(`/ordenes/${anulando.id}/anular`, { detalle: $("a-motivo").value.trim() });
  $("a-ok").disabled = false;
  if (!r.ok) { $("a-error").textContent = r.datos.detail; return; }
  $("dlg-anular").close();
  aviso(`Orden ${r.datos.numero} anulada`, { tipo: "exito" });
  cargar();
});

document.querySelectorAll("[data-cerrar]").forEach(b =>
  b.addEventListener("click", () => b.closest("dialog").close()));

montarMarco("reportes").then(() => {
  cargar();
  // Desde Reportes: «Crear orden» de un proveedor
  const q = new URLSearchParams(location.search);
  if (q.has("nueva")) {
    history.replaceState(null, "", location.pathname);
    abrirNueva(q.get("nueva") ? Number(q.get("nueva")) : undefined);
  }
});
