// Código de la página reportes.html. Va en su propio archivo (no dentro del HTML) para que la política de
// seguridad no tenga que permitir código escrito dentro de las páginas.

async function cargarVencimientos() {
  const r = await (await api("/lotes/vencimientos?dias=30")).json();
  const vacio = document.getElementById("venc-vacio");
  vacio.hidden = r.lotes.length > 0;
  vacio.textContent = !r.productos_con_lotes
    ? "Ningún producto controla lotes todavía. Actívalo al editar un producto (Controlar lotes y vencimientos)."
    : `Ningún lote vence en los próximos 30 días (${r.productos_con_lotes} ${r.productos_con_lotes === 1 ? "producto controla" : "productos controlan"} lotes). Los lotes se crean al registrar entradas.`;
  document.getElementById("venc-lista").innerHTML = r.lotes.map(l => `
    <li><span class="venc-prod">${esc(l.producto)}</span><span class="codigo">${esc(l.codigo_producto)}</span>
      <span class="venc-dato">Lote <b>${esc(l.codigo)}</b> · ${num(l.stock)} ${esc(l.unidad)} · vence ${fechaISO(l.vencimiento)}</span>
      ${pastillaVence(l.dias)}</li>`).join("");
}
let reporte = { agotados: 0, bajos: 0, productos: [] };
let tipo = "";

let pedido = 0; // solo vale la respuesta de la última consulta

async function cargar() {
  const mio = ++pedido;
  const r = await api("/reportes/stock-bajo" + (tipo ? "?tipo=" + encodeURIComponent(tipo) : ""));
  const datos = await r.json();
  if (mio !== pedido) return;
  reporte = datos;
  document.getElementById("n-agotados").textContent = reporte.agotados;
  document.getElementById("n-bajos").textContent = reporte.bajos;
  const conDinero = reporte.costo_reponer !== undefined;
  document.getElementById("caja-reponer").hidden = !conDinero;
  // Las órdenes de compra son del administrador (llevan costos)
  document.getElementById("btn-ordenes").hidden = !conDinero;
  document.querySelector(".resumen").classList.toggle("con-dinero", conDinero);
  if (conDinero) document.getElementById("n-reponer").textContent = soles(reporte.costo_reponer);
  dibujar();
}

function filtrados() {
  const f = document.getElementById("buscar").value.toLowerCase();
  return reporte.productos.filter(p => (p.codigo + " " + p.nombre).toLowerCase().includes(f));
}

function dibujar() {
  const lista = filtrados();
  const caja = document.getElementById("lista");
  if (!lista.length) {
    caja.innerHTML = reporte.productos.length
      ? `<div class="vacio"><strong>Ningún producto coincide</strong>Prueba con otro nombre.</div>`
      : `<div class="vacio"><strong>Todo el stock está sobre el mínimo</strong>No hay nada que reponer por ahora.</div>`;
    return;
  }
  caja.innerHTML = lista.map(p => `
    <div class="fila rep-fila estado-${p.estado}">
      <div class="r-info">
        <span class="p-linea codigo" style="display:flex;gap:8px;align-items:center">${esc(p.codigo)}
          <span class="pastilla ${p.estado}">${NOMBRE_ESTADO[p.estado]}</span></span>
        <span class="r-nombre">${esc(p.nombre)}</span>
      </div>
      <div class="r-stock">
        <span class="r-etq">Stock actual</span>
        <span><span class="cifra">${num(p.stock)}</span><span class="unidad">de ${num(p.stock_minimo)} ${esc(unidadEn(p.stock_minimo, p.unidad))}</span></span>
        <div class="nivel"><i style="width:${nivel(p.stock, p.stock_minimo)}%"></i></div>
      </div>
      <div class="r-falta">
        <span class="r-etq">Falta reponer</span>
        <strong>${num(p.faltante)}</strong> <span class="unidad">${esc(unidadEn(p.faltante, p.unidad))}</span>
        ${p.costo_reponer !== undefined ? `<span class="r-costo">${p.costo ? soles(p.costo_reponer) : "sin costo registrado"}</span>` : ""}
      </div>
      <span class="r-fecha">${p.ultimo_movimiento ? '<span class="r-pre">Último movimiento: </span>' + esc(p.ultimo_movimiento) : "Sin movimientos todavía"}</span>
    </div>`).join("");
}

document.getElementById("buscar").addEventListener("input", dibujar);
document.querySelectorAll("[data-tipo]").forEach(b => b.addEventListener("click", () => {
  tipo = b.dataset.tipo;
  document.querySelectorAll("[data-tipo]").forEach(x => x.setAttribute("aria-pressed", x === b));
  cargar();
}));

document.getElementById("btn-exportar").onclick = () => descargarCSV("stock_bajo.csv",
  ["Estado", "Código", "Producto", "Tipo", "Stock", "Mínimo", "Faltante", "Unidad", "Último movimiento"],
  filtrados().map(p => [NOMBRE_ESTADO[p.estado], p.codigo, p.nombre, p.tipo, p.stock,
                        p.stock_minimo, p.faltante, p.unidad, p.ultimo_movimiento]));

montarMarco("reportes").then(() => {
  cargarVencimientos();
  conectarEnVivo(() => { cargar(); cargarVencimientos(); }, () => { cargar(); cargarVencimientos(); });
});
