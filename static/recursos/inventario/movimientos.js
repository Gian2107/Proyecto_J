// Inventario — Entradas y salidas: motivos, lotes, documento, precio, fecha, devoluciones y reproceso.
// Se carga como script normal (no módulo): comparte variables y funciones con los demás archivos de
// esta carpeta, que index.html carga en orden.

// ---------- Entrada / salida ----------
const dlgMov = document.getElementById("dlg-mov");
const cant = document.getElementById("mov-cant");

function abrirMov(id, tipo) {
  const producto = productos.find(p => p.id === id);
  mov = { producto, tipo };
  document.getElementById("mov-titulo").textContent =
    (tipo === "entrada" ? "Entrada de " : "Salida de ") + producto.nombre;
  // Almacén: el elegido en la lista; en una salida, solo los que tienen stock
  document.getElementById("mov-alm-caja").hidden = !varios();
  if (varios()) {
    const selAlm = document.getElementById("mov-alm");
    // El almacén Reproceso no se elige aquí: se llena con las devoluciones con fallas y se vacía al reprocesar
    const normales = almacenes.filter(a => !a.reproceso);
    const opciones = tipo === "salida" ? normales.filter(a => stockEn(producto, a.id) > 0) : normales;
    selAlm.innerHTML = opciones.map(a =>
      `<option value="${a.id}">${esc(a.nombre)} · hay ${num(stockEn(producto, a.id))}</option>`).join("");
    const mayor = [...opciones].sort((a, b) => stockEn(producto, b.id) - stockEn(producto, a.id))[0];
    selAlm.value = opciones.some(a => String(a.id) === almSel) ? almSel : String((tipo === "salida" ? mayor : opciones[0])?.id ?? "");
    document.getElementById("mov-alm-etq").textContent = tipo === "entrada" ? "Entra al almacén" : "Sale del almacén";
    const selIns = document.getElementById("mov-alm-ins");
    selIns.innerHTML = almacenes.filter(a => !a.reproceso).map(a => `<option value="${a.id}">${esc(a.nombre)}</option>`).join("");
    let ins = "";
    try { ins = localStorage.getItem("almacen_insumos") || ""; } catch (_) {}
    selIns.value = almacenes.some(a => String(a.id) === ins) ? ins : selAlm.value;
  }
  textoActual();
  // El motivo que viene marcado es el más común para ESE producto: un terminado con receta se produce,
  // un terminado se vende; un insumo se compra y se consume. Así un descuido no deja mal el stock.
  const terminado = producto.tipo === "terminado";
  const defecto = tipo === "entrada" ? (terminado ? "producción terminada" : "compra")
                                     : (terminado ? "venta" : "consumo en producción");
  // «Stock inicial» (lo que ya había al empezar) solo se ofrece mientras el producto no tenga movimientos.
  // Un producto terminado se fabrica: no se compra.
  let motivos = tipo === "entrada" && producto.estado === "nuevo" ? [...MOTIVOS.entrada, "inventario inicial"] : MOTIVOS[tipo];
  if (tipo === "entrada" && terminado) motivos = motivos.filter(m => m !== "compra");
  // Un producto terminado sale vendido o como merma: lo que se consume en producción son los insumos
  if (tipo === "salida" && terminado) motivos = motivos.filter(m => m !== "consumo en producción");
  document.getElementById("mov-motivos").innerHTML = motivos.map(m => `
    <label class="chip"><input type="radio" name="motivo" value="${m}" ${m === defecto ? "checked" : ""}>${ETIQUETA_MOTIVO[m] || m[0].toUpperCase() + m.slice(1)}</label>`).join("");
  document.querySelector('input[name="causa"][value="roto"]').checked = true;
  ayudaMotivo();
  const ok = document.getElementById("mov-ok");
  ok.textContent = tipo === "entrada" ? "Registrar entrada" : "Registrar salida";
  ok.className = "btn " + (tipo === "entrada" ? "btn-entrada" : "btn-salida");
  document.getElementById("mov-error").textContent = "";
  // Presentaciones: se recuerda la última que se usó para este producto
  const selPres = document.getElementById("mov-pres");
  const lista = producto.presentaciones || [];
  document.getElementById("mov-pres-caja").hidden = !lista.length;
  selPres.innerHTML = `<option value="">${esc(producto.unidad)}</option>` + lista.map(pr =>
    `<option value="${pr.id}">${esc(pr.nombre)} (${num(pr.factor)} ${esc(producto.unidad)})</option>`).join("");
  let usada = "";
  try { usada = localStorage.getItem(`presentacion_${producto.id}_${tipo}`) || ""; } catch (_) {}
  selPres.value = lista.some(pr => String(pr.id) === usada) ? usada : "";
  cambiarPresentacion();
  llenarProveedores(document.getElementById("mov-proveedor"), producto.proveedor_id);
  document.getElementById("mov-receta").innerHTML = "";
  document.getElementById("mov-fallas").value = 0;
  // Documento, cliente, precio y fecha: vacíos y hoy
  document.getElementById("mov-doc").value = "";
  document.getElementById("mov-cliente").value = "";
  document.getElementById("mov-precio").value = "";
  const fecha = document.getElementById("mov-fecha");
  fecha.value = fecha.max = isoLocal(new Date());
  fecha.min = isoLocal(new Date(Date.now() - DIAS_ATRAS * 86400000));
  document.getElementById("mov-clientes").innerHTML = clientesRecientes().map(c => `<option value="${esc(c)}">`).join("");
  document.getElementById("mov-rep-usar").checked = false;
  document.getElementById("mov-rep-cant").value = "";
  document.getElementById("mov-base").value = "";
  delete mov.baseEditada;
  mov.reales = null;   // cantidades reales de insumos (null = las de la receta)
  document.getElementById("mov-receta").dataset.modo = "";
  cargarRecetaMov(producto);
  cargarReproceso(producto);
  cargarMezclas(producto);
  prepararLotes(producto, tipo);
  cant.value = 1;
  prever();
  verDocumento();
  dlgMov.showModal();
  cant.select();
}

const almMov = () => varios() ? Number(document.getElementById("mov-alm").value) || null : null;
const almIns = () => varios() ? Number(document.getElementById("mov-alm-ins").value) || null : null;

function textoActual() {
  const { producto } = mov, a = almMov();
  document.getElementById("mov-actual").textContent = a
    ? `Hay ${num(stockEn(producto, a))} ${unidadEn(stockEn(producto, a), producto.unidad)} en ${nombreAlm(a)} (${num(producto.stock)} en total)`
    : `Hay ${num(producto.stock)} ${unidadEn(producto.stock, producto.unidad)} ahora`;
}
document.getElementById("mov-alm").addEventListener("change", () => {
  textoActual();
  if (mov.tipo === "salida") prepararLotes(mov.producto, "salida");
  prever();
});
document.getElementById("mov-alm-ins").addEventListener("change", () => {
  try { localStorage.setItem("almacen_insumos", document.getElementById("mov-alm-ins").value); } catch (_) {}
  cargarRecetaMov(mov.producto);
});

// ---------- Lotes del movimiento ----------
const loteElegido = () => mov?.tipo === "salida" && mov.lotes
  ? mov.lotes.con_stock.find(l => String(l.id) === document.getElementById("mov-lote-sel").value) || null : null;

async function prepararLotes(producto, tipo) {
  const caja = document.getElementById("mov-lote-caja");
  caja.hidden = !producto.usa_lotes;
  delete mov.lotes;
  if (!producto.usa_lotes) return;
  document.getElementById("mov-lote-entrada").hidden = tipo !== "entrada";
  document.getElementById("mov-lote-salida").hidden = tipo !== "salida";
  document.getElementById("mov-lote-nota").textContent = "Cargando lotes…";
  const a = tipo === "salida" ? almMov() : null;
  const datos = await (await api(`/productos/${producto.id}/lotes${a ? `?almacen_id=${a}` : ""}`)).json();
  if (mov?.producto.id !== producto.id || (tipo === "salida" && almMov() !== a)) return;
  mov.lotes = datos;
  if (tipo === "entrada") {
    document.getElementById("mov-lote").value = datos.sugerido;
    document.getElementById("mov-vence").value = datos.vencimiento_sugerido || "";
    document.getElementById("mov-lotes-lista").innerHTML = datos.todos.map(l => `<option value="${esc(l.codigo)}">`).join("");
    revisarLoteEntrada();
  } else {
    document.getElementById("mov-lote-sel").innerHTML = datos.con_stock.length
      ? datos.con_stock.map(l => `<option value="${l.id}">${esc(l.codigo)} · ${num(l.stock)} ${esc(producto.unidad)}${
          l.vencimiento ? ` · vence ${fechaISO(l.vencimiento)}` : ""}</option>`).join("")
      : '<option value="">No hay lotes con stock</option>';
  }
  prever();
}

// Si se escribe un lote que ya existe, se suma a ese lote y se usa su vencimiento
function revisarLoteEntrada() {
  if (!mov?.lotes) return;
  const codigo = document.getElementById("mov-lote").value.trim().toUpperCase();
  const existe = mov.lotes.todos.find(l => l.codigo === codigo);
  const vence = document.getElementById("mov-vence");
  vence.disabled = !!existe?.vencimiento;
  if (existe?.vencimiento) vence.value = existe.vencimiento;
  // En una devolución el lote ya existe: su vencimiento no se cambia
  vence.closest(".campo").hidden = esDevolucion();
  const nota = document.getElementById("mov-lote-nota");
  nota.className = "nota" + (esDevolucion() && codigo && !existe ? " mal" : "");
  nota.textContent = esDevolucion()
    ? (!codigo ? "Escribe el lote de donde salió (está en la caja)." : existe ? `Vuelve al lote ${codigo}.` : `El lote ${codigo} no existe: revisa el código de la caja.`)
    : !codigo ? "Escribe el lote (está en la etiqueta del proveedor o en tu orden de producción)."
    : existe ? `Se suma al lote ${codigo}, que ya existe.` : "Lote nuevo.";
}
const esDevolucion = () => mov?.tipo === "entrada" &&
  document.querySelector('input[name="motivo"]:checked')?.value === "devolución";

// Al elegir devolución, el lote propuesto (uno nuevo) no sirve: se vacía para escribir el de la caja
document.getElementById("mov-motivos").addEventListener("change", () => {
  if (!mov?.lotes || mov.tipo !== "entrada") return;
  const lote = document.getElementById("mov-lote");
  if (esDevolucion() && lote.value === mov.lotes.sugerido) lote.value = "";
  else if (!esDevolucion() && !lote.value) lote.value = mov.lotes.sugerido;
  revisarLoteEntrada();
});

// Qué hace cada motivo, en una frase (para productos terminados e insumos)
const AYUDA_ENTRADA = {
  terminado: {
    "compra": "Llega comprado a un proveedor, ya listo para vender. Si anotas el costo, pasa a ser el del producto.",
    "producción terminada": "Se fabricó aquí. Si tiene receta, descuenta los insumos solo y guarda el lote.",
    "devolución": "Regresa de un cliente. Indica cuántas vienen con fallas: esas van al almacén Reproceso.",
    "inventario inicial": "Lo que ya había en el almacén al empezar a usar la app. No cuenta como compra. Solo se usa una vez.",
  },
  insumo: {
    "compra": "Llega comprado a un proveedor. Si anotas el costo, pasa a ser el del insumo. Cuenta como compra en el reporte de fiscalizados.",
    "producción terminada": "Se preparó aquí mismo (por ejemplo, una mezcla). Si tiene receta, descuenta sus insumos solo.",
    "devolución": "Regresa sin usar desde producción o desde un cliente.",
    "inventario inicial": "Lo que ya había en el almacén al empezar a usar la app. No cuenta como compra (tampoco en el reporte de fiscalizados). Solo se usa una vez.",
  },
};
const AYUDA_SALIDA = {
  terminado: {
    "venta": "Sale para un cliente. Cuenta en las ventas del reporte, con el precio de venta del producto.",
    "merma": "Producto que se pierde: roto, vencido o extraviado. No es una venta. Si el stock no cuadra al contar, usa el conteo físico.",
  },
  insumo: {
    "venta": "Se vende el insumo tal cual a un cliente. Cuenta en las ventas del reporte.",
    "consumo en producción": "Se gastó en producción. Si el producto tiene receta, mejor registra la producción: descuenta los insumos solo.",
    "merma": "Insumo que se pierde: dañado, vencido, derramado o extraviado. Si el stock no cuadra al contar, usa el conteo físico.",
  },
};
function ayudaMotivo() {
  const nota = document.getElementById("mov-motivo-nota");
  const motivo = document.querySelector('input[name="motivo"]:checked')?.value;
  const ayuda = mov && (mov.tipo === "salida" ? AYUDA_SALIDA : AYUDA_ENTRADA);
  const texto = ayuda && ayuda[mov.producto.tipo === "terminado" ? "terminado" : "insumo"][motivo];
  nota.hidden = !texto;
  nota.textContent = texto || "";
  document.getElementById("mov-causa-caja").hidden = !(mov?.tipo === "salida" && motivo === "merma");
}
document.getElementById("mov-motivos").addEventListener("change", ayudaMotivo);

// ---------- Documento, cliente, precio de la venta y fecha ----------
let DIAS_ATRAS = 90;   // lo manda el servidor (/me), que es el que valida
const isoLocal = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
function clientesRecientes() {
  try { return JSON.parse(localStorage.getItem("clientes_recientes") || "[]"); } catch (_) { return []; }
}
function recordarCliente(nombre) {
  if (!nombre) return;
  const lista = [nombre, ...clientesRecientes().filter(c => c.toLowerCase() !== nombre.toLowerCase())].slice(0, 40);
  try { localStorage.setItem("clientes_recientes", JSON.stringify(lista)); } catch (_) {}
}
function verDocumento() {
  if (!mov) return;
  const motivo = document.querySelector('input[name="motivo"]:checked')?.value || "";
  // Consumos y mermas son internos: no llevan guía ni factura
  document.getElementById("mov-doc-caja").hidden = /^(consumo|merma)/.test(motivo);
  const conCliente = motivo === "venta" || motivo === "devolución";
  document.getElementById("mov-venta-caja").hidden = !conCliente;
  const conPrecio = esAdmin && mov.tipo === "salida" && motivo === "venta";
  document.getElementById("mov-precio-caja").hidden = !conPrecio;
  if (conPrecio) {
    const pr = presMov();
    document.getElementById("mov-precio-etq").textContent = `Precio por ${pr ? pr.nombre.toLowerCase() : mov.producto.unidad} (S/)`;
    document.getElementById("mov-precio").placeholder = num((mov.producto.precio || 0) * (pr ? pr.factor : 1));
  }
  const f = document.getElementById("mov-fecha");
  document.getElementById("mov-fecha-nota").hidden = !f.value || f.value === f.max;
}
document.getElementById("mov-motivos").addEventListener("change", verDocumento);
document.getElementById("mov-fecha").addEventListener("input", verDocumento);
document.getElementById("mov-pres").addEventListener("change", verDocumento);

// ---------- Devolución con fallas y reproceso ----------
const unidadMov = () => presMov()?.nombre || mov?.producto.unidad || "";
const factorMov = () => presMov()?.factor || 1;

async function cargarReproceso(producto) {
  mov.rep = null;
  if (mov.tipo !== "entrada" || producto.tipo !== "terminado") return;
  const r = await (await api(`/productos/${producto.id}/reproceso`)).json();
  if (mov?.producto.id !== producto.id) return;
  mov.rep = r;
  document.getElementById("mov-rep-lote").innerHTML = `<option value="">El más antiguo</option>` +
    r.lotes.map(l => `<option value="${l.id}">${esc(l.codigo)} · ${num(l.stock)} ${esc(producto.unidad)}</option>`).join("");
  preverCompra();
}

const usaReproceso = () => esProduccion() && !!mov?.rep?.stock && document.getElementById("mov-rep-usar").checked;
const repCant = () => usaReproceso() ? (parseFloat(document.getElementById("mov-rep-cant").value) || 0) : 0;
// Para cuánto es la materia prima nueva (en la unidad del formulario)
const baseMov = () => usaReproceso() ? (parseFloat(document.getElementById("mov-base").value) || 0) : (parseFloat(cant.value) || 0);

let pedidoRep = 0;
async function preverContenido() {
  const caja = document.getElementById("mov-rep-contenido");
  const c = repCant() * factorMov();
  if (!usaReproceso() || c <= 0) { caja.innerHTML = ""; return; }
  const lote = document.getElementById("mov-rep-lote").value;
  const mio = ++pedidoRep;
  const r = await (await api(`/productos/${mov.producto.id}/reproceso?cantidad=${c}${mov.producto.usa_lotes && lote !== "" ? `&lote_id=${lote}` : ""}`)).json();
  if (mio !== pedidoRep) return;
  caja.innerHTML = r.contenido.length ? `
    <h3 class="sub-tit">Materia prima que ya traen</h3>
    <p class="receta-pie" style="margin-top:0">Ya se descontó al fabricar el lote original: no vuelve a salir del inventario.</p>
    <ul class="receta-lista">${r.contenido.map(i => `<li><span>${esc(i.nombre)}${i.fiscalizado ? ' <span class="pastilla bajo">Fiscalizado</span>' : ""}</span>
      <span class="cant">${num(i.cantidad)} ${esc(i.unidad)}</span></li>`).join("")}</ul>
    ${r.estimado ? '<p class="receta-pie">Calculado con la receta actual: no se encontró la producción de ese lote.</p>' : ""}` : "";
}

function preverReproceso() {
  const { producto } = mov;
  const fallas = document.getElementById("mov-fallas-caja");
  fallas.hidden = !esDevolucion();
  document.getElementById("mov-fallas-etq").textContent = `De esas, ¿cuántas vienen con fallas? (${unidadMov()})`;
  const caja = document.getElementById("mov-rep-caja");
  caja.hidden = !(esProduccion() && mov.rep?.stock > 0);
  if (caja.hidden) return "";
  const hay = mov.rep.stock / factorMov();
  document.getElementById("mov-rep-hay").textContent = `En ${mov.rep.almacen} hay ${num(hay)} ${unidadMov()} con fallas esperando reproceso.`;
  const usar = document.getElementById("mov-rep-usar").checked;
  document.getElementById("mov-rep-campos").hidden = !usar;
  if (!usar) return "";
  document.getElementById("mov-rep-etq").textContent = `Con fallas que se agregan (${unidadMov()})`;
  document.getElementById("mov-base-etq").textContent = `Materia prima nueva para (${unidadMov()})`;
  document.getElementById("mov-rep-lote-caja").hidden = !producto.usa_lotes;
  const c = parseFloat(cant.value) || 0, rep = repCant();
  if (!mov.baseEditada) document.getElementById("mov-base").value = Math.max(Math.round((c - rep) * 1e6) / 1e6, 0);
  const tanda = recetaMov?.rinde ? recetaMov.rinde / factorMov() : null;
  document.getElementById("mov-base-nota").textContent = (tanda ? `Una tanda de la receta rinde ${num(tanda)} ${unidadMov()}. ` : "") +
    "Pon aquí lo que rendiría la materia prima nueva sola, sin contar lo reprocesado.";
  const lote = document.getElementById("mov-rep-lote").value;
  const enLote = producto.usa_lotes && lote !== "" ? (mov.rep.lotes.find(l => String(l.id) === lote)?.stock || 0) / factorMov() : hay;
  if (rep > enLote + 1e-9) return `Solo hay ${num(enLote)} ${unidadMov()} con fallas${producto.usa_lotes && lote !== "" ? " de ese lote" : ""}.`;
  if (baseMov() > c + 1e-9) return "La materia prima nueva no puede ser para más de lo que se produjo.";
  if (rep <= 0) return "Indica cuántas con fallas se agregan.";
  return "";
}
// Siempre prever() (no solo preverCompra): recalcula el botón desde cero. Si no, un número que por un momento
// era inválido (al escribir «12» para llegar a «1») dejaba «Registrar» bloqueado aunque después se corrigiera.
document.getElementById("mov-rep-usar").addEventListener("change", () => { prever(); preverContenido(); });
document.getElementById("mov-rep-cant").addEventListener("input", () => { prever(); preverContenido(); });
document.getElementById("mov-rep-lote").addEventListener("change", () => { prever(); preverContenido(); });
document.getElementById("mov-base").addEventListener("input", () => { mov.baseEditada = true; prever(); });
document.getElementById("mov-fallas").addEventListener("input", prever);
document.getElementById("mov-lote").addEventListener("input", revisarLoteEntrada);
document.getElementById("mov-lote-sel").addEventListener("change", prever);

// Presentación elegida (null = la unidad del producto) y cantidad convertida a la unidad
const presMov = () => (mov?.producto.presentaciones || []).find(pr => String(pr.id) === document.getElementById("mov-pres").value) || null;
const cantidadBase = () => (parseFloat(cant.value) || 0) * (presMov()?.factor || 1);

function cambiarPresentacion() {
  const pr = presMov();
  const { producto } = mov;
  document.getElementById("mov-cant-etq").textContent = `Cantidad (${pr ? pr.nombre : producto.unidad})`;
  document.getElementById("mov-costo-etq").textContent =
    `Costo por ${pr ? pr.nombre.toLowerCase() : producto.unidad} de esta compra (S/)`;
  const costo = (producto.costo || 0) * (pr?.factor || 1);
  document.getElementById("mov-costo").value = costo ? Math.round(costo * 100) / 100 : "";
  prever();
}
document.getElementById("mov-pres").addEventListener("change", () => {
  try { localStorage.setItem(`presentacion_${mov.producto.id}_${mov.tipo}`, document.getElementById("mov-pres").value); } catch (_) {}
  cambiarPresentacion();
});

function prever() {
  const { producto, tipo } = mov;
  const c = cantidadBase();
  const pr = presMov();
  const equiv = document.getElementById("mov-equiv");
  equiv.hidden = !pr;
  if (pr) equiv.innerHTML = `= <strong>${num(c)} ${esc(producto.unidad)}</strong>`;
  const a = almMov();
  const enAlm = stockEn(producto, a);
  const cambio = tipo === "entrada" ? c : -c;
  const queda = enAlm + cambio, quedaTotal = producto.stock + cambio;
  const caja = document.getElementById("mov-prevista");
  const u = esc(producto.unidad);
  let clase = "", nota = "";
  if (queda < 0) { clase = "error"; nota = `Solo hay ${num(enAlm)} ${u}${a ? ` en ${esc(nombreAlm(a))}` : ""}`; }
  else if (quedaTotal <= 0) { clase = "agotado"; nota = "El producto quedará agotado"; }
  else if (quedaTotal <= producto.stock_minimo) { clase = "bajo"; nota = `Quedará bajo el mínimo (${num(producto.stock_minimo)} ${u} en total)`; }
  else if (a && queda <= 0) nota = `${esc(nombreAlm(a))} quedará sin stock`;
  caja.className = "prevista " + clase;
  caja.innerHTML = `<span>Quedarán${a ? ` en ${esc(nombreAlm(a))}` : ""}</span><span class="cifra">${num(Math.max(queda, 0))}</span><span>${esc(unidadEn(Math.max(queda, 0), producto.unidad))}</span>${nota ? `<span style="margin-left:auto;font-size:14px;font-weight:500">${nota}</span>` : ""}`;
  const loteSalida = loteElegido();
  const noAlcanza = !!loteSalida && c > loteSalida.stock + 1e-9;
  if (mov.lotes !== undefined) {
    const nota = document.getElementById("mov-lote-nota");
    if (tipo === "salida" && loteSalida) {
      nota.className = "nota" + (noAlcanza || (loteSalida.dias ?? 1) < 0 ? " mal" : "");
      nota.textContent = noAlcanza ? `Este lote solo tiene ${num(loteSalida.stock)} ${producto.unidad}. Saca el resto en otra salida, desde otro lote.`
        : loteSalida.id ? `${textoVence(loteSalida.dias)[0].toUpperCase() + textoVence(loteSalida.dias).slice(1)}.` +
            ((loteSalida.dias ?? 1) < 0 ? " Revisa si se puede usar." : "")
        : "Stock registrado antes de activar los lotes.";
    }
  }
  document.getElementById("mov-ok").disabled = c <= 0 || queda < 0 || noAlcanza || (tipo === "salida" && producto.usa_lotes && !loteSalida);   // mientras cargan los lotes, también
  preverCompra();
}

// Solo el administrador, en una compra: cuánto costó y el total de la compra
// Compra o stock inicial: el administrador puede anotar el costo (pasa a ser el costo del producto)
const esCompra = () => esAdmin && mov?.tipo === "entrada" &&
  ["compra", "inventario inicial"].includes(document.querySelector('input[name="motivo"]:checked')?.value);

let recetaMov = null;   // receta del producto que se está produciendo

async function cargarRecetaMov(producto) {
  recetaMov = null;
  if (!producto.tiene_receta) return;
  const a = almIns();
  const r = await (await api(`/productos/${producto.id}/receta${a ? `?almacen_id=${a}` : ""}`)).json();
  if (mov?.producto.id === producto.id && almIns() === a) { recetaMov = r; preverReceta(); }
}

const esProduccion = () => mov?.tipo === "entrada" &&
  document.querySelector('input[name="motivo"]:checked')?.value === "producción terminada";

// Qué insumos se descontarán y si alcanzan
function preverReceta() {
  let errorRep = mov ? (preverReproceso() || preverMezcla()) : "";
  if (esDevolucion() && (parseFloat(document.getElementById("mov-fallas").value) || 0) > (parseFloat(cant.value) || 0) + 1e-9)
    errorRep = "Las que vienen con fallas no pueden ser más que las devueltas.";
  document.getElementById("mov-error").textContent = errorRep;
  if (errorRep) document.getElementById("mov-ok").disabled = true;
  const caja = document.getElementById("mov-receta");
  const visible = esProduccion() && recetaMov && recetaMov.insumos.length;
  caja.hidden = !visible;
  document.getElementById("mov-alm-ins-caja").hidden = !(esProduccion() && mov?.producto.tiene_receta && varios());
  if (!visible) return;
  const usar = document.getElementById("usar-receta")?.checked ?? true;
  const c = baseMov() * factorMov();   // con reproceso, la materia prima nueva es solo para una parte
  const tandas = c / (recetaMov.rinde || 1);
  // Lo que ya trae la porción de mezcla separada no se vuelve a echar
  const trae = contenidoMezcla();
  const lineas = recetaMov.insumos.map(i => ({ ...i, necesita: Math.max(i.cantidad * tandas - (trae[i.insumo_id] || 0), 0) }));
  if (mov.reales) { dibujarReales(caja, errorRep); return; }
  caja.dataset.modo = "receta";
  const falta = usar && lineas.some(l => l.necesita > l.stock + 1e-9);
  const costo = recetaMov.costo_unidad !== undefined ? recetaMov.costo_unidad * c : null;
  caja.className = "mov-receta" + (falta ? " falta" : "");
  caja.innerHTML = `
    ${usar ? `<h3>Se descontarán de la receta</h3>
      <ul class="receta-lista">${lineas.map(l => `
      <li><span>${esc(l.nombre)}</span><span class="cant ${l.necesita > l.stock + 1e-9 ? "falta" : "ok"}">${num(l.necesita)} ${esc(l.unidad)}
        <span class="tenue" style="font-weight:400">(hay ${num(l.stock)}${almIns() ? ` en ${esc(nombreAlm(almIns()))}` : ""})</span></span></li>`).join("")}</ul>
      ${falta ? `<p class="receta-pie" style="color:var(--salida)">${almIns()
        ? "No alcanza en ese almacén: traslada los insumos o registra la compra de lo que falta."
        : "No alcanza: registra primero la compra de lo que falta."}</p>` : ""}
      ${costo !== null && costo > 0 ? `<p class="receta-pie">Costo de esta producción: <strong>${soles(costo)}</strong></p>` : ""}`
      : "<h3>No se descontarán insumos</h3>"}
    <label class="casilla"><input type="checkbox" id="usar-receta" ${usar ? "checked" : ""}> Descontar los insumos de la receta</label>
    ${usar ? `<button type="button" class="enlace" id="ajustar-reales">Se echó otra cantidad: ajustar a lo real</button>` : ""}`;
  mov.lineasReceta = lineas;
  document.getElementById("mov-ok").disabled = falta || cantidadBase() <= 0 || !!errorRep;
}

function preverCompra() {
  preverReceta();
  // El proveedor lo elige cualquiera que registre una compra; el costo, solo el administrador
  document.getElementById("mov-proveedor-caja").hidden = !(mov?.tipo === "entrada" &&
    document.querySelector('input[name="motivo"]:checked')?.value === "compra" && proveedores.length);
  const visible = esCompra();
  document.getElementById("mov-costo-caja").hidden = !visible;
  const total = document.getElementById("mov-total");
  const costo = parseFloat(document.getElementById("mov-costo").value);
  total.hidden = !visible;
  if (!visible) return;
  const c = parseFloat(cant.value) || 0;   // el costo también va por presentación
  total.innerHTML = isNaN(costo)
    ? "Sin costo: se usará el costo actual del producto."
    : `${document.querySelector('input[name="motivo"]:checked')?.value === "inventario inicial" ? "Valor de este stock" : "Total de la compra"}: ` +
      `<strong>${soles(c * costo)}</strong>. Este pasará a ser el costo del producto.`;
}
document.getElementById("form-mov").addEventListener("change", () => { if (mov) prever(); });
document.getElementById("mov-costo").addEventListener("input", preverCompra);

cant.addEventListener("input", prever);
document.querySelectorAll("[data-paso]").forEach(b => b.addEventListener("click", () => {
  cant.value = Math.max(0, (parseFloat(cant.value) || 0) + Number(b.dataset.paso));
  prever();
}));

document.getElementById("form-mov").addEventListener("submit", async e => {
  e.preventDefault();
  const { producto, tipo } = mov;
  const c = parseFloat(cant.value);
  const motivo = document.querySelector('input[name="motivo"]:checked').value;
  const ok = document.getElementById("mov-ok");
  ok.disabled = true;
  const pr = presMov();
  const base = cantidadBase();
  // La merma lleva su causa en el motivo: «merma: vencido»
  const causa = motivo === "merma" ? document.querySelector('input[name="causa"]:checked')?.value : "";
  const datosMov = { cantidad: tipo === "entrada" ? c : -c, motivo: causa ? `${motivo}: ${causa}` : motivo };
  if (pr) datosMov.presentacion_id = pr.id;
  if (producto.usa_lotes) {
    if (tipo === "entrada") {
      datosMov.lote = document.getElementById("mov-lote").value.trim();
      const vence = document.getElementById("mov-vence").value;
      if (vence && !document.getElementById("mov-vence").disabled && !esDevolucion()) datosMov.vencimiento = vence;
      if (!datosMov.lote) { document.getElementById("mov-error").textContent = "Indica el lote."; ok.disabled = false; return; }
    } else {
      datosMov.lote_id = Number(document.getElementById("mov-lote-sel").value);
    }
  }
  const costo = parseFloat(document.getElementById("mov-costo").value);
  if (esCompra() && !isNaN(costo)) datosMov.costo_unitario = costo;
  if (!document.getElementById("mov-proveedor-caja").hidden) {
    const pv = document.getElementById("mov-proveedor").value;
    datosMov.proveedor_id = pv ? Number(pv) : null;
  }
  if (esProduccion()) datosMov.usar_receta = document.getElementById("usar-receta")?.checked ?? true;
  if (esProduccion() && mov.reales)
    datosMov.consumos_reales = recetaMov.insumos.map(i => ({ insumo_id: i.insumo_id, cantidad: mov.reales[i.insumo_id] || 0 }));
  if (usaMezcla()) { datosMov.mezcla_id = Number(document.getElementById("mov-mz").value); datosMov.mezcla_peso = pesoMezcla(); }
  // Documento, cliente, precio de esta venta y fecha (si fue otro día)
  const doc = document.getElementById("mov-doc").value.trim();
  if (doc && !document.getElementById("mov-doc-caja").hidden) datosMov.documento = doc;
  const cliente = document.getElementById("mov-cliente").value.trim();
  if (cliente && !document.getElementById("mov-venta-caja").hidden) datosMov.cliente = cliente;
  const precio = parseFloat(document.getElementById("mov-precio").value);
  if (!isNaN(precio) && !document.getElementById("mov-precio-caja").hidden) datosMov.precio_unitario = precio;
  const fechaMov = document.getElementById("mov-fecha");
  if (fechaMov.value && fechaMov.value !== fechaMov.max) datosMov.fecha = fechaMov.value;
  if (esDevolucion()) datosMov.defectuosas = parseFloat(document.getElementById("mov-fallas").value) || 0;
  if (usaReproceso() && repCant() > 0) {
    datosMov.reproceso = repCant();
    datosMov.base_receta = baseMov();
    const lote = document.getElementById("mov-rep-lote").value;
    if (producto.usa_lotes && lote !== "") datosMov.reproceso_lote_id = Number(lote);
  }
  if (varios()) {
    datosMov.almacen_id = almMov();
    if (esProduccion()) datosMov.almacen_insumos_id = almIns();
  }
  const r = await enviar(`/productos/${producto.id}/movimientos`, datosMov);
  ok.disabled = false;
  if (!r.ok) { document.getElementById("mov-error").textContent = r.datos.detail; return; }
  dlgMov.close();
  recordarCliente(datosMov.cliente);
  const descontado = (r.datos.consumos || []).map(x => `${num(x.cantidad)} ${x.unidad} de ${x.nombre}`);
  aviso(tipo === "entrada" ? (motivo === "devolución" ? "Devolución registrada" : descontado.length || r.datos.reproceso ? "Producción registrada" : "Entrada registrada") : "Salida registrada",
    { texto: `${pr ? `${num(c)} × ${pr.nombre} (${num(base)} ${producto.unidad})` : `${num(c)} ${producto.unidad}`} de ${producto.nombre}${r.datos.lote ? ` (lote ${r.datos.lote})` : ""}${r.datos.almacen ? `, ${tipo === "entrada" ? "en" : "de"} ${r.datos.almacen}` : ""}. Ahora hay ${num(r.datos.stock_actual)}${r.datos.almacen ? " en total" : ""}.` +
        (descontado.length ? ` Se descontó ${descontado.join(", ")}.` : "") +
        (r.datos.con_fallas ? ` ${num(r.datos.con_fallas.cantidad / (pr?.factor || 1))} ${pr ? pr.nombre.toLowerCase() : producto.unidad} con fallas pasaron a ${r.datos.con_fallas.almacen}.` : "") +
        (r.datos.reproceso ? ` Se reprocesaron ${num(r.datos.reproceso.cantidad / (pr?.factor || 1))} ${pr ? pr.nombre.toLowerCase() : producto.unidad} con fallas.` : "") +
        (r.datos.mezcla ? ` Se agregaron ${num(r.datos.mezcla.peso)} kg de la mezcla ${r.datos.mezcla.codigo} (quedan ${num(r.datos.mezcla.queda)} kg).` : ""),
      tipo: "exito", ms: descontado.length || r.datos.con_fallas || r.datos.reproceso || r.datos.mezcla ? 8000 : 4000 });
});

document.querySelectorAll("[data-cerrar]").forEach(b =>
  b.addEventListener("click", () => b.closest("dialog").close()));
