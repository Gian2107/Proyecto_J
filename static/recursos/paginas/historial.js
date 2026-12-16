// Código de la página historial.html. Va en su propio archivo (no dentro del HTML) para que la política de
// seguridad no tenga que permitir código escrito dentro de las páginas.

const $ = id => document.getElementById(id);
let movimientos = [];
let filtro = "todos";
let anulando = null;
let truncado = false;

// ---------- Período ----------
const iso = f => `${f.getFullYear()}-${String(f.getMonth() + 1).padStart(2, "0")}-${String(f.getDate()).padStart(2, "0")}`;
const corta = s => { const [a, m, d] = s.split("-"); return `${d}/${m}/${a}`; };

function rangoDe(periodo) {
  const hoy = new Date();
  const hace = n => { const f = new Date(); f.setDate(f.getDate() - (n - 1)); return f; };
  if (periodo === "hoy") return [iso(hoy), iso(hoy)];
  if (periodo === "7") return [iso(hace(7)), iso(hoy)];
  if (periodo === "30") return [iso(hace(30)), iso(hoy)];
  if (periodo === "mes") return [iso(new Date(hoy.getFullYear(), hoy.getMonth(), 1)), iso(hoy)];
  return [$("desde").value, $("hasta").value];
}

let periodo = "30";
function elegirPeriodo(p) {
  periodo = p;
  document.querySelectorAll("[data-periodo]").forEach(b => b.setAttribute("aria-pressed", b.dataset.periodo === p));
  $("rango").hidden = p !== "elegir";
  if (p === "elegir" && !$("desde").value) {
    // Al abrir "Elegir fechas" se parte del período que se estaba viendo
    const [d, h] = rangoDe("30");
    $("desde").value = d; $("hasta").value = h;
  }
  cargar();
}
document.querySelectorAll("[data-periodo]").forEach(b => b.addEventListener("click", () => elegirPeriodo(b.dataset.periodo)));
["desde", "hasta"].forEach(id => document.getElementById(id).addEventListener("change", () => cargar()));

let pedido = 0; // solo vale la respuesta de la última consulta

async function cargar() {
  const mio = ++pedido;
  const [desde, hasta] = rangoDe(periodo);
  if (desde && hasta && desde > hasta) {
    $("periodo-texto").innerHTML = '<span class="aviso-limite">La fecha inicial es posterior a la final.</span>';
    return;
  }
  const q = new URLSearchParams();
  if (desde) q.set("desde", desde);
  if (hasta) q.set("hasta", hasta);
  const r = await api("/movimientos?" + q);
  const d = await r.json();
  if (mio !== pedido) return; // llegó tarde: ya hay una consulta más nueva
  if (!r.ok) { $("periodo-texto").textContent = d.detail; return; }
  movimientos = d.movimientos;
  truncado = d.truncado;
  dibujar();
}

function textoPeriodo(lista) {
  const [desde, hasta] = rangoDe(periodo);
  const vigentes = lista.filter(m => !m.anulado);
  const entradas = vigentes.filter(m => m.cantidad > 0).length;
  const salidas = vigentes.length - entradas;
  const rango = !desde && !hasta ? "en total"
    : !desde ? `hasta el ${corta(hasta)}`
    : !hasta ? `desde el ${corta(desde)}`
    : desde === hasta ? `el ${corta(desde)}` : `del ${corta(desde)} al ${corta(hasta)}`;
  const n = lista.length;
  let t = `<strong>${n} ${n === 1 ? "movimiento" : "movimientos"}</strong> ${rango}`;
  if (n) t += `: ${entradas} ${entradas === 1 ? "entrada" : "entradas"} y ${salidas} ${salidas === 1 ? "salida" : "salidas"}`;
  const anulados = n - vigentes.length;
  if (anulados) t += `, ${anulados} ${anulados === 1 ? "anulado" : "anulados"}`;
  if (truncado) t += `. <span class="aviso-limite">Hay más movimientos de los que se muestran: elige un período más corto.</span>`;
  return t;
}

function filtrados() {
  const f = document.getElementById("buscar").value.toLowerCase();
  return movimientos.filter(m => {
    const pasa = filtro === "todos" ? true
      : filtro === "anulados" ? m.anulado
      : !m.anulado && (filtro === "entradas" ? m.cantidad > 0 : m.cantidad < 0);
    return pasa && (m.codigo + " " + m.producto + " " + m.motivo + " " + m.usuario + " " + (m.proveedor || "") + " " + (m.almacen || "") +
                    " " + (m.documento || "") + " " + (m.cliente || "")).toLowerCase().includes(f);
  });
}

// Una mezcla separada no cambia el stock del producto (cantidad 0): sus insumos van como consumos aparte
const cantidadTexto = m => m.cantidad === 0 ? "—" : `${m.cantidad > 0 ? "+" : "−"}${num(Math.abs(m.cantidad))}`;

function dibujar() {
  const lista = filtrados();
  $("periodo-texto").innerHTML = textoPeriodo(lista);
  const caja = document.getElementById("lista");
  if (!lista.length) {
    caja.innerHTML = filtro === "anulados" && !document.getElementById("buscar").value
      ? `<div class="vacio"><strong>No hay movimientos anulados</strong>Cuando se anule uno, aparecerá aquí.</div>`
      : movimientos.length
        ? `<div class="vacio"><strong>Ningún movimiento coincide</strong>Prueba con otra búsqueda o quita el filtro.</div>`
        : `<div class="vacio"><strong>No hay movimientos en este período</strong>Elige otro período o más días.</div>`;
    return;
  }
  caja.innerHTML = lista.map(m => `
    <div class="fila mov ${m.anulado ? "anulada" : ""}">
      <div class="m-pie">
        <span class="m-fecha">${esc(m.fecha)}${m.registrado
          ? `<small class="m-anotado" title="Se registró con fecha pasada">anotado el ${esc(m.registrado)}</small>` : ""}</span>
        <span class="m-usuario">${esc(m.usuario)}</span>
      </div>
      <div class="m-prod"><span class="m-nombre">${esc(m.producto)}</span> <span class="codigo">${esc(m.codigo)}</span></div>
      <span class="m-cant ${m.cantidad > 0 ? "mas" : "menos"}">${cantidadTexto(m)}<span class="unidad">${esc(m.presentacion ? m.unidad : unidadEn(Math.abs(m.cantidad), m.unidad))}</span>${
        m.valor ? `<span class="m-valor">${soles(m.motivo === "venta" && m.precio_unitario ? Math.abs(m.cantidad) * m.precio_unitario : m.valor)}</span>` : ""}</span>
      <span class="m-motivo">${esc(m.motivo)}${m.proveedor ? ` a ${esc(m.proveedor)}` : ""}${
        m.cliente ? ` · ${esc(m.cliente)}` : ""}${
        m.documento ? `<span class="tenue"> · Doc. ${esc(m.documento)}</span>` : ""}${
        m.presentacion ? `<span class="tenue"> · ${esc(textoPresentacion(m))}</span>` : ""}${
        m.lote ? `<span class="tenue"> · Lote ${esc(m.lote)}</span>` : ""}${
        variosAlm && m.almacen && !m.motivo.startsWith("traslado") ? `<span class="tenue"> · ${esc(m.almacen)}</span>` : ""}${
        m.corregido_por ? `<span class="m-corregido">Corregido por ${esc(m.corregido_por)} el ${esc(m.corregido_fecha)}</span>` : ""}</span>
      <span class="m-acc">${m.puede_corregir
        ? `<button class="btn btn-sec btn-anular" data-accion="abrirCorregir" data-args='[${m.id}]'>Corregir</button>` : ""}${m.puede_anular
        ? `<button class="btn btn-sec btn-anular" data-accion="abrirAnular" data-args='[${m.id}]'>Anular</button>` : ""}</span>
      ${m.anulado ? `<div class="m-anulacion"><span class="pastilla anulado">Anulado</span>
        <span>por ${esc(m.anulado_por)} el ${esc(m.anulado_fecha)}: ${esc(m.anulado_motivo)}</span></div>` : ""}
    </div>`).join("");
}

document.getElementById("buscar").addEventListener("input", dibujar);
document.querySelectorAll("[data-filtro]").forEach(b => b.addEventListener("click", () => {
  filtro = b.dataset.filtro;
  document.querySelectorAll("[data-filtro]").forEach(x => x.setAttribute("aria-pressed", x === b));
  dibujar();
}));

// ---------- Anular ----------
const dlgAnular = document.getElementById("dlg-anular");
const formAnular = document.getElementById("form-anular");

function motivoElegido() {
  const valor = document.querySelector('input[name="motivo-anular"]:checked').value;
  return valor === "otro" ? $("anular-otro").value.trim() : valor;
}

function preverAnulacion() {
  const m = anulando;
  const queda = m.stock_producto - m.cantidad;
  const u = esc(m.unidad);
  const caja = $("anular-prevista");
  caja.className = "prevista " + (queda < 0 ? "error" : "");
  caja.innerHTML = queda < 0
    ? `<span>No se puede anular: el stock quedaría en ${num(queda)} ${u}, porque parte de esa entrada ya salió.</span>`
    : `<span>El stock de ${esc(m.producto)} pasará de</span><span class="cifra">${num(m.stock_producto)}</span>
       <span>a</span><span class="cifra">${num(queda)}</span><span>${u}</span>`;
  const otro = document.querySelector('input[name="motivo-anular"]:checked').value === "otro";
  $("anular-otro-caja").hidden = !otro;
  $("anular-ok").disabled = queda < 0 || motivoElegido().length < 3;
}

function abrirAnular(id) {
  anulando = movimientos.find(m => m.id === id);
  const m = anulando;
  formAnular.reset();
  $("anular-error").textContent = "";
  $("anular-detalle").innerHTML = `
    <span class="cifra ${m.cantidad > 0 ? "mas" : "menos"}">${cantidadTexto(m)}</span>
    <span>${esc(m.unidad)} de <strong>${esc(m.producto)}</strong><br>
      <span class="tenue" style="font-size:14px">${esc(m.motivo[0].toUpperCase() + m.motivo.slice(1))}, ${esc(m.fecha)}, por ${esc(m.usuario)}</span></span>`;
  preverAnulacion();
  dlgAnular.showModal();
}

formAnular.addEventListener("input", preverAnulacion);
formAnular.addEventListener("change", e => {
  preverAnulacion();
  if (e.target.value === "otro") $("anular-otro").focus();
});

formAnular.addEventListener("submit", async e => {
  e.preventDefault();
  const m = anulando;
  $("anular-ok").disabled = true;
  const r = await enviar(`/movimientos/${m.id}/anular`, { motivo: motivoElegido() });
  if (!r.ok) {
    $("anular-error").textContent = r.datos.detail;
    $("anular-ok").disabled = false;
    return;
  }
  dlgAnular.close();
  aviso("Movimiento anulado", {
    texto: `Ahora hay ${num(r.datos.stock_actual)} ${r.datos.unidad} de ${r.datos.producto}.`, tipo: "exito" });
});

// ---------- Corregir ----------
const dlgCorregir = $("dlg-corregir");
const formCorregir = $("form-corregir");
let corrigiendo = null;

function motivoCorreccion() {
  const valor = document.querySelector('input[name="motivo-corregir"]:checked').value;
  return valor === "otro" ? $("corregir-otro").value.trim() : valor;
}

// Lo que cambió respecto de lo guardado (solo eso se envía)
function cambiosCorreccion() {
  const m = corrigiendo, c = {};
  if (m.corregir_cantidad) {
    const v = parseFloat($("corregir-cant").value);
    if (v > 0 && Math.abs(v - Math.abs(m.cantidad)) > 1e-9) c.cantidad = v;
  }
  const doc = $("corregir-doc").value.trim(), cli = $("corregir-cliente").value.trim();
  if (doc !== (m.documento || "")) c.documento = doc;
  if (cli !== (m.cliente || "")) c.cliente = cli;
  if (!$("corregir-precio-caja").hidden && $("corregir-precio").value !== "") {
    const v = parseFloat($("corregir-precio").value);
    if (v >= 0 && (m.precio_unitario == null || Math.abs(v - m.precio_unitario) > 1e-9)) c.precio_unitario = v;
  }
  return c;
}

function preverCorreccion() {
  const m = corrigiendo, c = cambiosCorreccion(), caja = $("corregir-prevista");
  const otro = document.querySelector('input[name="motivo-corregir"]:checked').value === "otro";
  $("corregir-otro-caja").hidden = !otro;
  let malo = false;
  if (c.cantidad !== undefined) {
    const nueva = m.cantidad > 0 ? c.cantidad : -c.cantidad;
    const queda = m.stock_producto - m.cantidad + nueva;
    malo = queda < -1e-9;
    caja.hidden = false;
    caja.className = "prevista " + (malo ? "error" : "");
    caja.innerHTML = malo
      ? `<span>No se puede: el stock de ${esc(m.producto)} quedaría en ${num(queda)} ${esc(m.unidad)}.</span>`
      : `<span>El stock de ${esc(m.producto)} pasará de</span><span class="cifra">${num(m.stock_producto)}</span>
         <span>a</span><span class="cifra">${num(queda)}</span><span>${esc(m.unidad)}</span>`;
  } else {
    caja.hidden = true;
  }
  $("corregir-ok").disabled = malo || !Object.keys(c).length || motivoCorreccion().length < 3;
}

function abrirCorregir(id) {
  corrigiendo = movimientos.find(m => m.id === id);
  const m = corrigiendo;
  formCorregir.reset();
  $("corregir-error").textContent = "";
  $("corregir-detalle").innerHTML = `
    <span class="cifra ${m.cantidad > 0 ? "mas" : "menos"}">${cantidadTexto(m)}</span>
    <span>${esc(m.unidad)} de <strong>${esc(m.producto)}</strong><br>
      <span class="tenue" style="font-size:14px">${esc(m.motivo[0].toUpperCase() + m.motivo.slice(1))}, ${esc(m.fecha)}, por ${esc(m.usuario)}</span></span>`;
  $("corregir-cant-caja").hidden = !m.corregir_cantidad;
  $("corregir-cant-no").hidden = m.corregir_cantidad;
  $("corregir-cant").required = m.corregir_cantidad;
  $("corregir-cant").value = Math.abs(m.cantidad);
  $("corregir-cant-txt").textContent = `Cantidad (en ${m.unidad})` + (m.presentacion ? ` · se registró como ${textoPresentacion(m)}` : "");
  $("corregir-doc").value = m.documento || "";
  $("corregir-cliente").value = m.cliente || "";
  // El precio de venta solo lo ve y lo corrige el administrador
  const conPrecio = m.tipo === "venta" && "valor" in m;
  $("corregir-precio-caja").hidden = !conPrecio;
  $("corregir-precio-txt").textContent = `Precio de venta por ${m.unidad}`;
  $("corregir-precio").value = conPrecio && m.precio_unitario != null ? m.precio_unitario : "";
  // Si lo más probable es completar datos, se elige ese motivo
  if (!m.corregir_cantidad) document.querySelector('input[name="motivo-corregir"][value="Faltaba la guía o el cliente"]').checked = true;
  preverCorreccion();
  dlgCorregir.showModal();
}

formCorregir.addEventListener("input", preverCorreccion);
formCorregir.addEventListener("change", e => {
  preverCorreccion();
  if (e.target.value === "otro") $("corregir-otro").focus();
});

formCorregir.addEventListener("submit", async e => {
  e.preventDefault();
  const m = corrigiendo;
  $("corregir-ok").disabled = true;
  const r = await enviarJSON(`/movimientos/${m.id}`, { ...cambiosCorreccion(), motivo: motivoCorreccion() }, "PUT");
  if (!r.ok) {
    $("corregir-error").textContent = r.datos.detail;
    $("corregir-ok").disabled = false;
    return;
  }
  dlgCorregir.close();
  aviso("Movimiento corregido", {
    texto: `Ahora hay ${num(r.datos.stock_actual)} ${r.datos.unidad} de ${r.datos.producto}.`, tipo: "exito" });
  cargar();
});

document.querySelectorAll("[data-cerrar]").forEach(b =>
  b.addEventListener("click", () => b.closest("dialog").close()));

// El reporte imprimible usa el mismo período que se está viendo
document.getElementById("btn-pdf").onclick = () => {
  const [desde, hasta] = rangoDe(periodo);
  location.href = "/reporte?" + new URLSearchParams({ tipo: "movimientos", desde, hasta });
};

document.getElementById("btn-exportar").onclick = () => descargarCSV(
  `historial_${rangoDe(periodo).join("_a_")}.csv`,
  ["Fecha", "Código", "Producto", "Cantidad", "Unidad", "Motivo", "Almacén", "Proveedor", "Cliente", "Documento", "Usuario",
   "Anotado el", "Estado", "Anulado por", "Motivo de anulación", "Corregido por", "Corregido el"],
  filtrados().map(m => [m.fecha, m.codigo, m.producto, m.cantidad, m.unidad, m.motivo, m.almacen, m.proveedor, m.cliente, m.documento,
                        m.usuario, m.registrado, m.anulado ? "Anulado" : "Vigente", m.anulado_por, m.anulado_motivo,
                        m.corregido_por, m.corregido_fecha]));

var variosAlm = false;   // con un solo almacén no se muestra el nombre
montarMarco("historial").then(async () => {
  variosAlm = (await cargarAlmacenes()).filter(a => a.activo).length > 1;
  conectarEnVivo(cargar, cargar);
});
