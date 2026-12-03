// Inventario — Compra de varios productos (una factura con varios insumos).
// Se carga como script normal (no módulo): comparte variables y funciones con los demás archivos de
// esta carpeta, que index.html carga en orden.

// ---------- Compra de varios productos ----------
// Cada línea se registra como una compra normal (mismo proveedor, documento y fecha), una tras otra.
// Si una falla, las que ya entraron se quitan de la lista y la que falló queda marcada para corregirla.
const dlgVarios = document.getElementById("dlg-varios");
const vv = id => document.getElementById("v-" + id);
const etiquetaProd = p => `${p.codigo} · ${p.nombre}`;
// Por qué no sirve lo que se escribió: un producto terminado (se fabrica) o uno que no existe
function noEsInsumo(texto) {
  const t = texto.trim().toLowerCase();
  const terminado = productos.find(p => p.tipo === "terminado" &&
    (etiquetaProd(p).toLowerCase() === t || p.codigo.toLowerCase() === t));
  return terminado ? `${terminado.nombre} es un producto terminado: no se compra, se registra con su producción.`
                   : "No encontré ese insumo: elígelo de la lista.";
}
function productoDe(texto) {
  const t = texto.trim().toLowerCase();
  if (!t) return null;
  const activos = productos.filter(p => p.activo && p.tipo !== "terminado");   // solo insumos se compran
  return activos.find(p => etiquetaProd(p).toLowerCase() === t) || activos.find(p => p.codigo.toLowerCase() === t) || null;
}
function lineaVarios() {
  const div = document.createElement("div");
  div.className = "v-linea";
  div.innerHTML = `
    <label class="campo v-prod"><span>Producto</span><input class="v-p" list="v-productos" autocomplete="off" placeholder="Escribe el código o el nombre"></label>
    <button type="button" class="btn btn-sec v-quitar" title="Quitar esta línea" aria-label="Quitar esta línea">×</button>
    <label class="campo"><span>En</span><select class="v-pres"><option value="">—</option></select></label>
    <label class="campo"><span>Cantidad</span><input class="v-cant" type="number" inputmode="decimal" min="0" step="any"></label>
    <label class="campo" ${esAdmin ? "" : "hidden"}><span>Costo c/u (S/)</span><input class="v-costo" type="number" inputmode="decimal" min="0" step="any"></label>
    <div class="v-lotes" hidden>
      <label class="campo"><span>Lote</span><input class="v-lote" maxlength="50" autocomplete="off" placeholder="El de la etiqueta"></label>
      <label class="campo"><span>Vence <span class="tenue">(opcional)</span></span><input class="v-vence" type="date"></label>
    </div>
    <p class="v-nota"></p>`;
  const q = s => div.querySelector(s);
  const actualizar = () => {
    const p = productoDe(q(".v-p").value);
    div.classList.remove("mal");
    div.producto = p;
    const pres = q(".v-pres");
    const elegida = pres.value;
    pres.innerHTML = p ? `<option value="">${esc(p.unidad)}</option>` + (p.presentaciones || []).map(pr =>
      `<option value="${pr.id}">${esc(pr.nombre)} (${num(pr.factor)} ${esc(p.unidad)})</option>`).join("") : '<option value="">—</option>';
    if (p && (p.presentaciones || []).some(pr => String(pr.id) === elegida)) pres.value = elegida;
    const pr = p && (p.presentaciones || []).find(x => String(x.id) === pres.value);
    q(".v-costo").placeholder = p ? num((p.costo || 0) * (pr ? pr.factor : 1)) : "";
    q(".v-lotes").hidden = !p?.usa_lotes;
    q(".v-nota").textContent = !q(".v-p").value.trim() ? ""
      : p ? `Hay ${num(p.stock)} ${unidadEn(p.stock, p.unidad)}.` + (p.usa_lotes ? " Controla lotes: indica el lote." : "")
      : noEsInsumo(q(".v-p").value);
    totalVarios();
  };
  q(".v-p").addEventListener("input", actualizar);
  q(".v-pres").addEventListener("change", actualizar);
  q(".v-cant").addEventListener("input", totalVarios);
  q(".v-costo").addEventListener("input", totalVarios);
  q(".v-quitar").onclick = () => {
    div.remove();
    if (!vv("lineas").children.length) vv("lineas").appendChild(lineaVarios());
    totalVarios();
  };
  return div;
}
function totalVarios() {
  if (!esAdmin) return;
  let total = 0, n = 0;
  for (const div of vv("lineas").children) {
    const p = div.producto, c = parseFloat(div.querySelector(".v-cant").value);
    if (!p || !(c > 0)) continue;
    const pr = (p.presentaciones || []).find(x => String(x.id) === div.querySelector(".v-pres").value);
    const costo = parseFloat(div.querySelector(".v-costo").value);
    total += c * (isNaN(costo) ? (p.costo || 0) * (pr ? pr.factor : 1) : costo);
    n++;
  }
  vv("total").hidden = !n;
  vv("total").innerHTML = `${n} ${n === 1 ? "producto" : "productos"} · Total de la compra: <strong>${soles(total)}</strong>`;
}
let ordenRecibiendo = null;   // la orden de compra que se está recibiendo (si se abrió desde una)

function abrirVarios() {
  ordenRecibiendo = null;
  vv("titulo").textContent = "Compra de varios productos";
  vv("sub").textContent = "Una factura o guía con varios productos. Cada línea entra como una compra con el mismo proveedor, documento y fecha.";
  vv("error").textContent = "";
  vv("doc").value = "";
  vv("fecha").value = vv("fecha").max = isoLocal(new Date());
  vv("fecha").min = isoLocal(new Date(Date.now() - DIAS_ATRAS * 86400000));
  llenarProveedores(vv("proveedor"), null);
  vv("proveedor-caja").hidden = !proveedores.length;
  vv("alm-caja").hidden = !varios();
  if (varios()) {
    const normales = almacenes.filter(a => !a.reproceso);
    vv("alm").innerHTML = normales.map(a => `<option value="${a.id}">${esc(a.nombre)}</option>`).join("");
    if (normales.some(a => String(a.id) === almSel)) vv("alm").value = almSel;
  }
  // Solo insumos: los productos terminados se fabrican, no se compran
  vv("productos").innerHTML = productos.filter(p => p.activo && p.tipo !== "terminado")
    .map(p => `<option value="${esc(etiquetaProd(p))}">`).join("");
  vv("lineas").innerHTML = "";
  for (let i = 0; i < 3; i++) vv("lineas").appendChild(lineaVarios());
  vv("total").hidden = true;
  dlgVarios.showModal();
  vv("lineas").querySelector(".v-p").focus();
}
document.getElementById("btn-varios").onclick = abrirVarios;

// Recibir una orden de compra (Órdenes de compra › Recibir abre /?orden=N): la misma compra de varios, ya llena
async function recibirOrden(id) {
  history.replaceState(null, "", location.pathname);
  const r = await api(`/ordenes/${encodeURIComponent(id)}`);
  const o = await r.json();
  if (!r.ok) { aviso("No se pudo abrir la orden", { texto: o.detail, tipo: "agotado" }); return; }
  if (o.estado !== "pendiente") { aviso(`La orden ${o.numero} ya está ${o.estado}`, { tipo: "alerta" }); return; }
  for (let i = 0; i < 60 && !productos.length; i++) await new Promise(res => setTimeout(res, 100));   // espera la lista
  await cargarProveedores();
  abrirVarios();
  ordenRecibiendo = o;
  vv("titulo").textContent = `Recibir orden ${o.numero}`;
  vv("sub").textContent = "Corrige las cantidades y costos a lo que llegó de verdad, quita lo que no llegó y anota la guía o factura.";
  llenarProveedores(vv("proveedor"), o.proveedor_id);
  vv("lineas").innerHTML = "";
  for (const l of o.lineas) {
    const div = lineaVarios();
    vv("lineas").appendChild(div);
    const p = productos.find(x => x.id === l.producto_id);
    div.querySelector(".v-p").value = p ? etiquetaProd(p) : l.codigo;
    div.querySelector(".v-cant").value = l.cantidad;
    if (esAdmin && l.costo_unitario) div.querySelector(".v-costo").value = l.costo_unitario;
    div.querySelector(".v-p").dispatchEvent(new Event("input"));
  }
  vv("doc").focus();
}
vv("agregar").onclick = () => {
  const div = lineaVarios();
  vv("lineas").appendChild(div);
  div.querySelector(".v-p").focus();
};

document.getElementById("form-varios").addEventListener("submit", async e => {
  e.preventDefault();
  vv("error").textContent = "";
  // Las líneas vacías se ignoran; las demás se revisan antes de registrar nada
  const lineas = [...vv("lineas").children].filter(d => d.querySelector(".v-p").value.trim() || d.querySelector(".v-cant").value);
  if (!lineas.length) { vv("error").textContent = "Agrega al menos un producto."; return; }
  let malas = 0;
  const vistos = new Set();
  for (const div of lineas) {
    const p = productoDe(div.querySelector(".v-p").value), c = parseFloat(div.querySelector(".v-cant").value);
    div.producto = p;
    const nota = div.querySelector(".v-nota");
    const error = !p ? noEsInsumo(div.querySelector(".v-p").value)
      : !(c > 0) ? "Indica la cantidad."
      : p.usa_lotes && !div.querySelector(".v-lote").value.trim() ? "Indica el lote."
      : vistos.has(p.id + "|" + div.querySelector(".v-pres").value + "|" + div.querySelector(".v-lote").value.trim().toUpperCase())
        ? "Este producto ya está en otra línea: súmalos en una." : "";
    if (p) vistos.add(p.id + "|" + div.querySelector(".v-pres").value + "|" + div.querySelector(".v-lote").value.trim().toUpperCase());
    div.classList.toggle("mal", !!error);
    if (error) { nota.textContent = error; malas++; }
  }
  if (malas) { vv("error").textContent = malas === 1 ? "Revisa la línea marcada." : `Revisa las ${malas} líneas marcadas.`; return; }

  const ok = vv("ok");
  ok.disabled = true;
  const comunes = { motivo: "compra" };
  if (vv("doc").value.trim()) comunes.documento = vv("doc").value.trim();
  if (vv("fecha").value && vv("fecha").value !== vv("fecha").max) comunes.fecha = vv("fecha").value;
  if (!vv("proveedor-caja").hidden) comunes.proveedor_id = vv("proveedor").value ? Number(vv("proveedor").value) : null;
  if (varios()) comunes.almacen_id = Number(vv("alm").value) || null;
  let hechas = 0;
  for (const div of lineas) {
    const p = div.producto;
    const datosMov = { ...comunes, cantidad: parseFloat(div.querySelector(".v-cant").value) };
    const pres = div.querySelector(".v-pres").value;
    if (pres) datosMov.presentacion_id = Number(pres);
    const costo = parseFloat(div.querySelector(".v-costo").value);
    if (esAdmin && !isNaN(costo)) datosMov.costo_unitario = costo;
    if (p.usa_lotes) {
      datosMov.lote = div.querySelector(".v-lote").value.trim();
      if (div.querySelector(".v-vence").value) datosMov.vencimiento = div.querySelector(".v-vence").value;
    }
    const r = await enviar(`/productos/${p.id}/movimientos`, datosMov);
    if (!r.ok) {
      div.classList.add("mal");
      div.querySelector(".v-nota").textContent = r.datos.detail;
      vv("error").textContent = (hechas ? `Se registraron ${hechas} ${hechas === 1 ? "producto" : "productos"} (ya no están en la lista). ` : "") +
        "Corrige la línea marcada y vuelve a registrar.";
      ok.disabled = false;
      totalVarios();
      return;
    }
    hechas++;
    div.remove();
  }
  let extra = "";
  if (ordenRecibiendo) {
    // La compra ya entró: la orden pasa a «recibida» (si esto fallara, se marca a mano desde Órdenes)
    const rr = await enviar(`/ordenes/${ordenRecibiendo.id}/recibida`, { detalle: comunes.documento || "" });
    extra = rr.ok ? ` Orden ${ordenRecibiendo.numero} recibida.` : ` No se pudo marcar la orden como recibida: ${rr.datos.detail}`;
    ordenRecibiendo = null;
  }
  ok.disabled = false;
  dlgVarios.close();
  aviso("Compra registrada", { texto: `${hechas} ${hechas === 1 ? "producto" : "productos"}` +
    (comunes.documento ? `, documento ${comunes.documento}` : "") + "." + extra, tipo: "exito" });
});
