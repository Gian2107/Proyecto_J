// Código de la página reporte.html. Va en su propio archivo (no dentro del HTML) para que la política de
// seguridad no tenga que permitir código escrito dentro de las páginas.

const $ = id => document.getElementById(id);
const params = new URLSearchParams(location.search);
const tipo = params.get("tipo") || "inventario";
const ahora = new Date();
const fechaHoy = ahora.toLocaleDateString("es-PE", { day: "2-digit", month: "long", year: "numeric" });
const horaHoy = ahora.toLocaleTimeString("es-PE", { hour: "2-digit", minute: "2-digit" });
const iso = f => `${f.getFullYear()}-${String(f.getMonth() + 1).padStart(2, "0")}-${String(f.getDate()).padStart(2, "0")}`;
const corta = s => s ? s.split("-").reverse().join("/") : "";
let yo = null;

const REPORTES = {
  "inventario": { titulo: "Inventario valorizado", armar: inventario },
  "stock-bajo": { titulo: "Pedido sugerido", armar: stockBajo },
  "movimientos": { titulo: "Movimientos del período", armar: movimientos },
  "compras": { titulo: "Compras por proveedor", armar: compras },
  "orden": { titulo: "Orden de compra", armar: orden },
  "mezcla": { titulo: "Mezcla separada", armar: mezcla },
};

function pie(extra = "") {
  return `<div class="pie"><span>Generado por ${esc(yo.nombre)} el ${fechaHoy} a las ${horaHoy}${extra}</span><span>Sistema de inventario por GVA</span></div>`;
}
const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;
const cifra = (etq, valor) => `<div class="cifra"><span>${etq}</span><strong>${valor}</strong></div>`;

// ---------- Inventario valorizado ----------
async function inventario() {
  const productos = (await (await api("/productos")).json()).filter(p => p.activo);
  const dinero = productos.some(p => p.valor !== undefined);
  const total = productos.reduce((s, p) => s + (p.valor || 0), 0);
  const grupos = [["insumo", "Insumos"], ["terminado", "Productos terminados"]];
  // Con categorías: una columna más, ordenado por categoría y un resumen por categoría al final
  const conCat = productos.some(p => p.categoria);
  if (conCat) productos.sort((a, b) => (a.categoria || "￿").localeCompare(b.categoria || "￿", "es") ||
                                       a.codigo.localeCompare(b.codigo));
  let html = `<div class="cifras">${cifra("Productos", productos.length)}${
    cifra("Con stock bajo o agotados", productos.filter(p => p.estado === "bajo" || p.estado === "agotado").length)}${
    dinero ? cifra("Valor del inventario", soles(total)) : ""}</div>`;
  for (const [t, nombre] of grupos) {
    const lista = productos.filter(p => p.tipo === t);
    if (!lista.length) continue;
    const subtotal = lista.reduce((s, p) => s + (p.valor || 0), 0);
    html += `<h2>${nombre}<small>${plural(lista.length, "producto", "productos")}${dinero ? ", " + soles(subtotal) : ""}</small></h2>
      <table><thead><tr><th>Código</th><th>Producto</th>${conCat ? "<th>Categoría</th>" : ""}<th class="num">Stock</th><th class="num">Mínimo</th>
        ${dinero ? '<th class="num">Costo unit.</th><th class="num">Valor</th>' : ""}</tr></thead><tbody>
      ${lista.map(p => `<tr><td>${esc(p.codigo)}</td><td>${esc(p.nombre)} ${p.estado === "bajo" || p.estado === "agotado" ? `<span class="etq ${p.estado}">${NOMBRE_ESTADO[p.estado]}</span>` : ""}</td>
        ${conCat ? `<td>${esc(p.categoria || "—")}</td>` : ""}<td class="num">${num(p.stock)} ${esc(p.unidad)}</td><td class="num">${num(p.stock_minimo)}</td>
        ${dinero ? `<td class="num">${soles(p.costo)}</td><td class="num">${soles(p.valor)}</td>` : ""}</tr>`).join("")}
      ${dinero ? `<tr class="tot"><td colspan="${conCat ? 6 : 5}">Subtotal ${nombre.toLowerCase()}</td><td class="num">${soles(subtotal)}</td></tr>` : ""}
      </tbody></table>`;
  }
  if (!productos.length) html += '<p class="vacio">No hay productos activos.</p>';
  if (conCat) {
    const porCat = {};
    for (const p of productos) { const c = porCat[p.categoria || "Sin categoría"] ||= { n: 0, valor: 0 }; c.n++; c.valor += p.valor || 0; }
    html += `<h2>Por categoría</h2><table><thead><tr><th>Categoría</th><th class="num">Productos</th>${
      dinero ? '<th class="num">Valor</th>' : ""}</tr></thead><tbody>${Object.entries(porCat).map(([c, d]) =>
      `<tr><td>${esc(c)}</td><td class="num">${d.n}</td>${dinero ? `<td class="num">${soles(d.valor)}</td>` : ""}</tr>`).join("")}</tbody></table>`;
  }
  html += `<div class="firma"><div>Revisó</div><div>Aprobó</div></div>`;
  return { subtitulo: `Al ${fechaHoy}`, html: html + pie() };
}

// ---------- Pedido sugerido (stock bajo), por proveedor ----------
async function stockBajo() {
  const [rep, productos, proveedores] = await Promise.all(
    ["/reportes/stock-bajo", "/productos", "/proveedores"].map(u => api(u).then(r => r.json())));
  const dinero = rep.costo_reponer !== undefined;
  const prov = Object.fromEntries(proveedores.map(p => [p.id, p]));
  const habitual = Object.fromEntries(productos.map(p => [p.id, p.proveedor_id]));
  const grupos = {};
  for (const p of rep.productos) {
    const clave = habitual[p.id] && prov[habitual[p.id]] ? habitual[p.id] : 0;
    (grupos[clave] ||= []).push(p);
  }
  const orden = Object.keys(grupos).map(Number).sort((a, b) => (a === 0) - (b === 0) ||
    (prov[a]?.nombre || "").localeCompare(prov[b]?.nombre || ""));
  let html = `<div class="cifras">${cifra("Agotados", rep.agotados)}${cifra("Bajo el mínimo", rep.bajos)}${
    dinero ? cifra("Costo de reponer hasta el mínimo", soles(rep.costo_reponer)) : ""}</div>`;
  if (!rep.productos.length) html += '<p class="vacio">Todo el stock está sobre el mínimo: no hay nada que pedir.</p>';
  for (const id of orden) {
    const lista = grupos[id], p = prov[id];
    const subtotal = lista.reduce((s, x) => s + (x.costo_reponer || 0), 0);
    html += `<h2>${id ? esc(p.nombre) : "Sin proveedor habitual"}<small>${plural(lista.length, "producto", "productos")}${dinero ? ", " + soles(subtotal) : ""}</small></h2>
      ${id && (p.telefono || p.contacto || p.ruc) ? `<p class="grupo-datos">${[p.ruc && "RUC " + esc(p.ruc), p.contacto && esc(p.contacto), p.telefono && "Tel. " + esc(p.telefono)].filter(Boolean).join(", ")}</p>` : ""}
      <table><thead><tr><th>Código</th><th>Producto</th><th class="num">Stock</th><th class="num">Mínimo</th><th class="num">Pedir al menos</th>
        ${dinero ? '<th class="num">Costo aprox.</th>' : ""}</tr></thead><tbody>
      ${lista.map(x => `<tr><td>${esc(x.codigo)}</td><td>${esc(x.nombre)} <span class="etq ${x.estado}">${NOMBRE_ESTADO[x.estado]}</span></td>
        <td class="num">${num(x.stock)} ${esc(x.unidad)}</td><td class="num">${num(x.stock_minimo)}</td>
        <td class="num"><strong>${num(x.faltante)} ${esc(x.unidad)}</strong></td>
        ${dinero ? `<td class="num">${x.costo ? soles(x.costo_reponer) : "—"}</td>` : ""}</tr>`).join("")}
      </tbody></table>`;
  }
  return { subtitulo: `Al ${fechaHoy}. Cantidades para llegar al stock mínimo.`, html: html + pie() };
}

// ---------- Movimientos de un período ----------
async function movimientos() {
  const desde = $("desde").value, hasta = $("hasta").value;
  const q = new URLSearchParams({ desde, hasta, limite: 5000 });
  const r = await api("/movimientos?" + q);
  const d = await r.json();
  if (!r.ok) return { subtitulo: "", html: `<p class="vacio">${esc(d.detail)}</p>` };
  const lista = d.movimientos.slice().reverse();   // del más antiguo al más reciente
  const vigentes = lista.filter(m => !m.anulado);
  const dinero = lista.some(m => m.valor !== undefined);
  const suma = f => vigentes.filter(f).reduce((s, m) => s + (m.motivo === "venta" && m.precio_unitario ? Math.abs(m.cantidad) * m.precio_unitario : (m.valor || 0)), 0);
  let html = `<div class="cifras">${cifra("Entradas", vigentes.filter(m => m.cantidad > 0).length)}${
    cifra("Salidas", vigentes.filter(m => m.cantidad < 0).length)}${
    dinero ? cifra("Compras", soles(suma(m => m.motivo === "compra"))) + cifra("Ventas", soles(suma(m => m.motivo === "venta"))) : ""}</div>`;
  html += lista.length ? `
    <table><thead><tr><th>Fecha</th><th>Producto</th><th class="num">Cantidad</th><th>Motivo</th><th>Registró</th>
      ${dinero ? '<th class="num">Monto</th>' : ""}</tr></thead><tbody>
    ${lista.map(m => `<tr class="${m.anulado ? "anulado" : ""}"><td>${esc(m.fecha)}</td><td>${esc(m.producto)}</td>
      <td class="num ${m.cantidad > 0 ? "mas" : "menos"}">${m.cantidad > 0 ? "+" : "−"}${num(Math.abs(m.cantidad))} ${esc(m.unidad)}</td>
      <td>${esc(m.motivo)}${m.proveedor ? ` a ${esc(m.proveedor)}` : ""}${m.anulado ? " (anulado)" : ""}</td><td>${esc(m.usuario)}</td>
      ${dinero ? `<td class="num">${m.valor ? soles(m.motivo === "venta" && m.precio_unitario ? Math.abs(m.cantidad) * m.precio_unitario : m.valor) : ""}</td>` : ""}</tr>`).join("")}
    </tbody></table>` : '<p class="vacio">No hay movimientos en este período.</p>';
  const anulados = lista.length - vigentes.length;
  return { subtitulo: `Del ${corta(desde)} al ${corta(hasta)}`,
           html: html + pie(anulados ? `. Los ${anulados} movimientos tachados están anulados y no suman.` : "") +
                 (d.truncado ? '<p class="vacio">Hay más movimientos de los que entran en un reporte: elige un período más corto.</p>' : "") };
}

// ---------- Compras por proveedor ----------
async function compras() {
  const dias = $("dias").value;
  const lista = (await (await api("/proveedores?dias=" + dias)).json()).filter(p => p.compras > 0);
  if (yo.rol !== "admin") return { subtitulo: "", html: '<p class="vacio">Este reporte es solo para el administrador.</p>' };
  const detalles = await Promise.all(lista.map(p => api(`/proveedores/${p.id}/compras?dias=${dias}`).then(r => r.json())));
  const total = detalles.reduce((s, d) => s + d.total, 0);
  const periodo = dias === "365" ? "el último año" : `los últimos ${dias} días`;
  let html = `<div class="cifras">${cifra("Proveedores con compras", detalles.length)}${
    cifra("Compras", detalles.reduce((s, d) => s + d.compras.length, 0))}${cifra("Total comprado", soles(total))}</div>`;
  if (!detalles.length) html += `<p class="vacio">No hay compras a proveedores en ${periodo}.</p>`;
  for (const d of detalles.sort((a, b) => b.total - a.total)) {
    html += `<h2>${esc(d.nombre)}<small>${plural(d.compras.length, "compra", "compras")}, ${soles(d.total)}</small></h2>
      ${d.ruc || d.telefono ? `<p class="grupo-datos">${[d.ruc && "RUC " + esc(d.ruc), d.telefono && "Tel. " + esc(d.telefono)].filter(Boolean).join(", ")}</p>` : ""}
      <table><thead><tr><th>Fecha</th><th>Producto</th><th class="num">Cantidad</th><th class="num">Costo unit.</th><th class="num">Total</th></tr></thead><tbody>
      ${d.compras.slice().reverse().map(c => `<tr><td>${esc(c.fecha.slice(0, 10))}</td><td>${esc(c.producto)}</td>
        <td class="num">${num(c.cantidad)} ${esc(c.unidad)}</td><td class="num">${soles(c.costo_unitario)}</td><td class="num">${soles(c.total)}</td></tr>`).join("")}
      <tr class="tot"><td colspan="4">Total ${esc(d.nombre)}</td><td class="num">${soles(d.total)}</td></tr>
      </tbody></table>`;
  }
  return { subtitulo: `Compras de ${periodo}, al ${fechaHoy}`, html: html + pie() };
}

// ---------- Orden de compra (para el proveedor) ----------
async function orden() {
  const r = await api(`/ordenes/${encodeURIComponent(params.get("id") || "")}`);
  const o = await r.json();
  if (!r.ok) return { subtitulo: "", html: `<p class="vacio">${esc(o.detail || "No se encontró la orden.")}</p>` };
  $("titulo").textContent = $("h-titulo").textContent = `Orden de compra ${o.numero}`;
  cargarMarca().then(m => { document.title = `Orden de compra ${o.numero} · ${m.nombre}`; });
  const p = o.proveedor;
  const estadoTxt = o.estado === "anulada" ? " · ANULADA" : o.estado === "recibida" ? " · Recibida" : "";
  let html = `<div class="cifras">${cifra("N°", esc(o.numero))}${cifra("Fecha", esc(o.fecha.slice(0, 10)))}${cifra("Total estimado", soles(o.total))}</div>
    <h2>Proveedor</h2>
    <p>${p ? `<strong>${esc(p.nombre)}</strong><br>${[p.ruc && "RUC " + esc(p.ruc), p.contacto && "Atención: " + esc(p.contacto),
      p.telefono && "Tel. " + esc(p.telefono)].filter(Boolean).join(" · ")}` : "Sin proveedor indicado"}</p>
    <h2>Detalle<small>${plural(o.lineas.length, "insumo", "insumos")}</small></h2>
    <table><thead><tr><th>N°</th><th>Código</th><th>Descripción</th><th class="num">Cantidad</th><th class="num">Precio unit.</th><th class="num">Subtotal</th></tr></thead><tbody>
    ${o.lineas.map((l, i) => `<tr><td>${i + 1}</td><td>${esc(l.codigo)}</td><td>${esc(l.nombre)}</td>
      <td class="num">${num(l.cantidad)} ${esc(l.unidad)}</td><td class="num">${soles(l.costo_unitario)}</td><td class="num">${soles(l.total)}</td></tr>`).join("")}
    <tr class="tot"><td colspan="5">Total estimado</td><td class="num">${soles(o.total)}</td></tr>
    </tbody></table>
    ${o.nota ? `<p><strong>Nota:</strong> ${esc(o.nota)}</p>` : ""}
    <p class="grupo-datos">Precios referenciales según la última compra. Confirmar precio y fecha de entrega con el proveedor.</p>
    <div class="firma"><div>Emitió: ${esc(o.creada_por)}</div><div>Conformidad del proveedor</div></div>`;
  return { subtitulo: `Emitida el ${o.fecha}${estadoTxt}`, html: html + pie() };
}

// ---------- Mezcla separada: qué lleva, a qué lotes fue y qué se dio de baja ----------
async function mezcla() {
  const r = await api(`/mezclas/${encodeURIComponent(params.get("id") || "")}`);
  const m = await r.json();
  if (!r.ok) return { subtitulo: "", html: `<p class="vacio">${esc(m.detail || "No se encontró la mezcla.")}</p>` };
  $("titulo").textContent = $("h-titulo").textContent = `Mezcla separada ${m.codigo}`;
  cargarMarca().then(mc => { document.title = `Mezcla separada ${m.codigo} · ${mc.nombre}`; });
  const usado = m.en_lotes.reduce((s, u) => s + u.peso, 0), baja = m.bajas.reduce((s, b) => s + b.peso, 0);
  const fisc = c => c.fiscalizado ? ' <span class="etq bajo">Fiscalizado</span>' : "";
  let html = `<div class="cifras">${cifra("Separada", num(m.peso) + " kg")}${cifra("Usada en lotes", num(usado) + " kg")}${
    cifra("Dada de baja", num(baja) + " kg")}${cifra("Queda", num(m.restante) + " kg")}</div>
    <p>Tanda de <strong>${esc(m.producto)}</strong> que no se terminó. Registró ${esc(m.usuario)} el ${esc(m.fecha)}${m.nota ? `. Nota: ${esc(m.nota)}` : ""}.</p>
    <h2>Lo que se le echó<small>se descontó del inventario ese día, una sola vez</small></h2>
    <table><thead><tr><th>Insumo</th><th class="num">Cantidad</th><th class="num">Por kg de mezcla</th></tr></thead><tbody>
    ${m.contenido.map(c => `<tr><td>${esc(c.nombre)}${fisc(c)}</td><td class="num">${num(c.cantidad)} ${esc(c.unidad)}</td>
      <td class="num">${num(c.por_kg)} ${esc(c.unidad)}</td></tr>`).join("")}</tbody></table>
    <h2>A qué lotes fue<small>${plural(m.en_lotes.length, "porción", "porciones")}</small></h2>`;
  const insumos = m.contenido.map(c => c.nombre);
  html += m.en_lotes.length ? `<table><thead><tr><th>Fecha</th><th>Lote</th><th class="num">Kg de mezcla</th>
      ${insumos.map(n => `<th class="num">${esc(n)}</th>`).join("")}</tr></thead><tbody>
    ${m.en_lotes.map(u => `<tr><td>${esc(u.fecha.slice(0, 10))}</td><td>${u.lote ? esc(u.lote) : "Sin lote"}</td><td class="num">${num(u.peso)}</td>
      ${u.insumos.map(i => `<td class="num">${num(i.cantidad)} ${esc(i.unidad)}</td>`).join("")}</tr>`).join("")}</tbody></table>`
    : '<p class="vacio">Todavía no se agregó a ningún lote.</p>';
  if (m.bajas.length) html += `<h2>Dada de baja</h2><table><thead><tr><th>Fecha</th><th class="num">Kg</th><th>Motivo</th><th>Registró</th></tr></thead><tbody>
    ${m.bajas.map(b => `<tr><td>${esc(b.fecha.slice(0, 10))}</td><td class="num">${num(b.peso)}</td><td>${esc(b.motivo)}</td><td>${esc(b.usuario)}</td></tr>`).join("")}</tbody></table>`;
  html += `<div class="firma"><div>Responsable de producción</div><div>Revisó</div></div>`;
  return { subtitulo: `Registrada el ${m.fecha}`, html: html + pie() };
}

async function armar() {
  const rep = REPORTES[tipo] || REPORTES.inventario;
  cargarMarca().then(m => { document.title = `${rep.titulo} · ${m.nombre}`; });
  $("titulo").textContent = $("h-titulo").textContent = rep.titulo;
  $("cuerpo").innerHTML = '<p class="vacio">Preparando el reporte…</p>';
  const { subtitulo, html } = await rep.armar();
  $("subtitulo").textContent = subtitulo;
  $("cuerpo").innerHTML = html;
}

// Filtros que vienen de la página desde donde se abrió
if (tipo === "movimientos") {
  const hace30 = new Date(); hace30.setDate(hace30.getDate() - 29);
  $("desde").value = params.get("desde") || iso(hace30);
  $("hasta").value = params.get("hasta") || iso(ahora);
  $("h-fechas").hidden = false;
  ["desde", "hasta"].forEach(id => $(id).addEventListener("change", armar));
}
if (tipo === "compras") {
  $("dias").value = params.get("dias") || "30";
  $("h-dias").hidden = false;
  $("dias").addEventListener("change", armar);
}

cargarMarca().then(m => {
  // Sin configurar: logo y nombre de GVA. Con empresa: su logo, su nombre y sus datos.
  const datos = [m.ruc && `RUC ${m.ruc}`, m.direccion, m.telefono && `Tel. ${m.telefono}`].filter(Boolean);
  $("banda-marca").innerHTML = logoHTML(m) + (m.configurada
    ? `<div><div class="empresa-nombre">${esc(m.nombre)}</div>${datos.length ? `<div class="datos-empresa">${datos.map(esc).join(" · ")}</div>` : ""}</div>`
    : '<span class="nombre-marca">Technological<br>Solution</span>');
});
api("/me").then(r => r.json()).then(datos => { yo = datos; armar(); });
