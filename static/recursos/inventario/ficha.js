// Inventario — Ficha del producto, traslados, recetas y desactivar.
// Se carga como script normal (no módulo): comparte variables y funciones con los demás archivos de
// esta carpeta, que index.html carga en orden.

// ---------- Ficha del producto ----------
const dlgFicha = document.getElementById("dlg-ficha");

async function abrirFicha(id) {
  const d = await (await api(`/productos/${id}/detalle`)).json();
  const u = esc(d.unidad);
  document.getElementById("ficha").innerHTML = `
    <div class="ficha-cab">
      <div>
        <span class="p-linea codigo"><span>${esc(d.codigo)}</span><span class="p-tipo">${d.tipo === "terminado" ? "Producto terminado" : "Insumo"}</span>
          ${!d.activo ? '<span class="pastilla desactivado">Desactivado</span>'
            : d.estado !== "ok" ? `<span class="pastilla ${d.estado}">${NOMBRE_ESTADO[d.estado]}</span>` : ""}</span>
        <h2 style="margin-top:4px">${esc(d.nombre)}</h2>
      </div>
      <div class="ficha-botones">
        ${esAdmin ? `<button class="btn btn-sec" data-editar>${LAPIZ} Editar</button>
          <button class="btn btn-sec" data-activo>${d.activo ? "Desactivar" : "Reactivar"}</button>` : ""}
        <button class="ficha-cerrar" aria-label="Cerrar" data-cerrar>×</button>
      </div>
    </div>
    <div class="ficha-datos">
      <div><span class="etq">Stock actual</span><span class="cifra">${num(d.stock)}</span><span class="unidad">${u}</span></div>
      <div><span class="etq">Mínimo</span><span class="cifra" style="font-size:28px">${num(d.stock_minimo)}</span><span class="unidad">${u}</span></div>
      ${esAdmin ? `
      <div><span class="etq">Costo por ${u}</span><span class="cifra" style="font-size:28px">${soles(d.costo)}</span></div>
      ${d.precio ? `<div><span class="etq">Precio de venta</span><span class="cifra" style="font-size:28px">${soles(d.precio)}</span></div>` : ""}
      <div><span class="etq">Valor en stock</span><span class="cifra" style="font-size:28px">${soles(d.valor)}</span></div>` : ""}
    </div>
    ${d.presentaciones.length ? `<p class="ficha-pres">Presentaciones: ${d.presentaciones.map(pr =>
        `1 ${esc(pr.nombre)} = ${num(pr.factor)} ${u}`).join(" · ")}${enPresentacion(d.stock, d.unidad, d.presentaciones)
        ? ` — hay ${esc(enPresentacion(d.stock, d.unidad, d.presentaciones))}` : ""}</p>` : ""}
    <div class="chips pestanas" role="tablist" aria-label="Secciones de la ficha">
      <button type="button" class="chip" role="tab" data-pestana="resumen">Stock</button>
      ${d.usa_lotes ? `<button type="button" class="chip" role="tab" data-pestana="lotes">Lotes <span class="cuenta">${d.lotes.length}</span></button>` : ""}
      ${d.tipo === "terminado" || productos.find(x => x.id === id)?.tiene_receta ? '<button type="button" class="chip" role="tab" data-pestana="receta">Receta</button>' : ""}
      <button type="button" class="chip" role="tab" data-pestana="movimientos">Movimientos</button>
    </div>
    <div class="panel" role="tabpanel" data-panel="resumen">
    ${(d.almacenes || []).length > 1 ? `<section>
      <div class="receta-cab"><h3>Stock por almacén</h3>
        ${d.activo && d.stock > 0 ? '<button class="btn btn-sec" data-trasladar>Trasladar</button>' : ""}</div>
      <ul class="ficha-lotes">${d.almacenes.map(a => `
        <li><strong>${esc(a.nombre)}</strong><span class="l-stock">${num(a.stock)} ${u}</span></li>`).join("")}</ul>
    </section>` : ""}
    <section>
      <div class="tarjeta-graf-cab" style="margin-bottom:6px">
        <h3>Cómo ha cambiado el stock</h3>
        <div class="leyenda">
          <span><i class="clave-color entrada"></i>Stock</span>
          ${d.stock_minimo > 0 ? '<span><i class="clave-color minimo"></i>Mínimo</span>' : ""}
        </div>
      </div>
      <div id="graf-stock"></div>
    </section>
    </div>
    ${d.usa_lotes ? `<section class="panel" role="tabpanel" data-panel="lotes" hidden>
      <h3 style="margin-bottom:6px">Lotes con stock</h3>
      ${d.lotes.length ? `<ul class="ficha-lotes">${d.lotes.map(l => `
        <li>${l.id ? `<button class="btn-lote" data-accion="abrirLote" data-args='[${l.id}]'>${esc(l.codigo)}</button>` : `<strong>${esc(l.codigo)}</strong>`}
          <span class="tenue" style="font-size:14px">${l.vencimiento ? `Vence ${fechaISO(l.vencimiento)}` : "Sin vencimiento"}</span>
          ${pastillaVence(l.dias)}<span class="l-stock">${num(l.stock)} ${u}</span></li>`).join("")}</ul>`
        : '<p class="tenue">No hay stock en ningún lote.</p>'}
    </section>` : ""}
    <div class="panel" role="tabpanel" data-panel="receta" hidden><section id="ficha-receta"></section></div>
    <section class="panel" role="tabpanel" data-panel="movimientos" hidden>
      <h3 style="margin-bottom:6px">Últimos movimientos</h3>
      ${d.ultimos.length ? `<ul class="ficha-movs">${d.ultimos.map(m => `
        <li><span class="cant ${m.cantidad > 0 ? "mas" : "menos"}">${m.cantidad > 0 ? "+" : "−"}${num(Math.abs(m.cantidad))}</span>
          <span class="m-motivo">${esc(m.motivo[0].toUpperCase() + m.motivo.slice(1))}${
            m.presentacion || m.lote ? `<br><span class="tenue" style="font-size:13px">${[m.presentacion && esc(textoPresentacion(m)),
              m.lote && `Lote ${esc(m.lote)}`].filter(Boolean).join(" · ")}</span>` : ""}</span>
          <span class="quien">${esc(m.fecha)}<br>${esc(m.usuario)}</span></li>`).join("")}</ul>`
        : '<p class="tenue">Todavía no tiene movimientos.</p>'}
    </section>
    ${d.activo ? `<div class="hoja-acciones">
      <button class="btn btn-entrada" data-mov="entrada">+ Entrada</button>
      <button class="btn btn-salida" data-mov="salida" ${d.stock <= 0 ? "disabled" : ""}>− Salida</button>
    </div>` : '<p class="tenue">Este producto está desactivado: no se pueden registrar entradas ni salidas.</p>'}`;
  const ficha = document.getElementById("ficha");
  // Pestañas: se ve una parte a la vez (la última que se eligió, si este producto la tiene)
  const elegir = nombre => {
    ficha.querySelectorAll("[data-pestana]").forEach(b => {
      const activa = b.dataset.pestana === nombre;
      b.setAttribute("aria-pressed", activa);
      b.setAttribute("aria-selected", activa);
    });
    ficha.querySelectorAll("[data-panel]").forEach(p => p.hidden = p.dataset.panel !== nombre);
    try { localStorage.setItem("ficha_pestana", nombre); } catch (_) {}
    dibujarGrafico();
  };
  // El gráfico se dibuja cuando su pestaña se ve (oculto no sabe su ancho)
  let graficado = false;
  const dibujarGrafico = () => {
    const graf = document.getElementById("graf-stock");
    if (graficado || !dlgFicha.open || graf.closest("[data-panel]").hidden) return;
    graficado = true;
    graficoStock(graf, d.serie, d.stock_minimo, d.unidad);
  };
  ficha.querySelectorAll("[data-pestana]").forEach(b => b.onclick = () => elegir(b.dataset.pestana));
  let ultima = "resumen";
  try { ultima = localStorage.getItem("ficha_pestana") || "resumen"; } catch (_) {}
  elegir(ficha.querySelector(`[data-pestana="${ultima}"]`) ? ultima : "resumen");
  ficha.querySelector("[data-cerrar]").onclick = () => dlgFicha.close();
  const editar = ficha.querySelector("[data-editar]");
  if (editar) editar.onclick = () => { dlgFicha.close(); abrirEditar(id); };
  const activo = ficha.querySelector("[data-activo]");
  if (activo) activo.onclick = () => { dlgFicha.close(); abrirActivo(id); };
  const btnTras = ficha.querySelector("[data-trasladar]");
  if (btnTras) btnTras.onclick = () => { dlgFicha.close(); abrirTraslado(d); };
  ficha.querySelectorAll("[data-mov]").forEach(b => b.onclick = () => {
    dlgFicha.close();
    abrirMov(id, b.dataset.mov);
  });
  dlgFicha.showModal();
  dibujarGrafico();
  // La receta se muestra en productos terminados o en los que ya tienen una
  const p = productos.find(x => x.id === id);
  if (p && (p.tipo === "terminado" || p.tiene_receta)) mostrarRecetaEnFicha(id);
}

// ---------- Traslado entre almacenes ----------
const dlgTras = document.getElementById("dlg-tras");
let tras = null;   // { producto (de /detalle), lotes }

function abrirTraslado(d) {
  tras = { producto: d, lotes: null };
  document.getElementById("tr-titulo").textContent = `Trasladar ${d.nombre}`;
  const conStock = d.almacenes.filter(a => a.stock > 0);
  const desde = document.getElementById("tr-desde");
  desde.innerHTML = conStock.map(a => `<option value="${a.id}">${esc(a.nombre)} · hay ${num(a.stock)}</option>`).join("");
  if (conStock.some(a => String(a.id) === almSel)) desde.value = almSel;
  document.getElementById("tr-cant-etq").textContent = `Cantidad (${d.unidad})`;
  document.getElementById("tr-error").textContent = "";
  cambiarDesdeTras();
  dlgTras.showModal();
}

const disponibleTras = () => {
  const desdeId = Number(document.getElementById("tr-desde").value);
  if (!tras.producto.usa_lotes) return tras.producto.almacenes.find(a => a.id === desdeId)?.stock || 0;
  const l = (tras.lotes || []).find(x => String(x.id ?? 0) === document.getElementById("tr-lote").value);
  return l ? l.stock : 0;
};

async function cambiarDesdeTras() {
  const d = tras.producto, desdeId = Number(document.getElementById("tr-desde").value);
  const hacia = document.getElementById("tr-hacia"), antes = hacia.value;
  hacia.innerHTML = almacenes.filter(a => a.id !== desdeId).map(a => `<option value="${a.id}">${esc(a.nombre)}</option>`).join("");
  if ([...hacia.options].some(o => o.value === antes)) hacia.value = antes;
  document.getElementById("tr-lote-caja").hidden = !d.usa_lotes;
  if (d.usa_lotes) {
    tras.lotes = null;
    document.getElementById("tr-lote").innerHTML = "<option>Cargando lotes…</option>";
    revisarTras();
    const datos = await (await api(`/productos/${d.id}/lotes?almacen_id=${desdeId}`)).json();
    if (tras?.producto.id !== d.id || Number(document.getElementById("tr-desde").value) !== desdeId) return;
    tras.lotes = datos.con_stock;
    document.getElementById("tr-lote").innerHTML = datos.con_stock.map(l =>
      `<option value="${l.id ?? 0}">${esc(l.codigo)} · ${num(l.stock)} ${esc(d.unidad)}${l.vencimiento ? ` · vence ${fechaISO(l.vencimiento)}` : ""}</option>`).join("")
      || '<option value="">No hay lotes con stock</option>';
  }
  document.getElementById("tr-cant").value = disponibleTras() || "";
  revisarTras();
}

function revisarTras() {
  const d = tras.producto, c = parseFloat(document.getElementById("tr-cant").value) || 0;
  const hay = disponibleTras(), nota = document.getElementById("tr-nota");
  const cargando = d.usa_lotes && !tras.lotes;
  const pasa = c > hay + 1e-9;
  nota.className = "nota" + (pasa ? " mal" : "");
  nota.textContent = cargando ? "" : pasa ? `Solo hay ${num(hay)} ${d.unidad}${d.usa_lotes ? " en ese lote" : ""}.`
    : `Disponible para trasladar: ${num(hay)} ${d.unidad}.`;
  document.getElementById("tr-ok").disabled = cargando || c <= 0 || pasa || !document.getElementById("tr-hacia").value;
}
document.getElementById("tr-desde").addEventListener("change", cambiarDesdeTras);
document.getElementById("tr-lote").addEventListener("change", () => {
  document.getElementById("tr-cant").value = disponibleTras() || "";
  revisarTras();
});
document.getElementById("tr-cant").addEventListener("input", revisarTras);

document.getElementById("form-tras").addEventListener("submit", async e => {
  e.preventDefault();
  const d = tras.producto, ok = document.getElementById("tr-ok");
  const datos = { cantidad: parseFloat(document.getElementById("tr-cant").value),
                  desde_id: Number(document.getElementById("tr-desde").value),
                  hacia_id: Number(document.getElementById("tr-hacia").value) };
  if (d.usa_lotes) datos.lote_id = Number(document.getElementById("tr-lote").value);
  ok.disabled = true;
  const r = await enviar(`/productos/${d.id}/traslados`, datos);
  ok.disabled = false;
  if (!r.ok) { document.getElementById("tr-error").textContent = r.datos.detail; return; }
  dlgTras.close();
  const x = r.datos;
  aviso("Traslado registrado", {
    texto: `${num(x.cantidad)} ${x.unidad} de ${x.producto}${x.lote ? ` (lote ${x.lote})` : ""}: ${x.desde} → ${x.hacia}. ` +
           `Ahora hay ${num(x.en_desde)} en ${x.desde} y ${num(x.en_hacia)} en ${x.hacia}.`,
    tipo: "exito", ms: 6000 });
  cargar();
});

// ---------- Recetas ----------
async function mostrarRecetaEnFicha(id) {
  const r = await (await api(`/productos/${id}/receta`)).json();
  const caja = document.getElementById("ficha-receta");
  if (!caja) return;
  const tiene = r.insumos.length > 0;
  if (!tiene && !esAdmin) return;
  caja.hidden = false;
  caja.innerHTML = `
    <div class="receta-cab"><h3>Receta</h3>
      ${esAdmin ? `<button class="btn btn-sec" data-receta>${tiene ? "Editar receta" : "Crear receta"}</button>` : ""}</div>
    ${tiene ? `
      <ul class="receta-lista">${r.insumos.map(i => `
        <li><span>${esc(i.nombre)}</span><span class="cant">${num(i.cantidad)} ${esc(i.unidad)}</span></li>`).join("")}</ul>
      <p class="receta-pie">Una tanda rinde <strong>${num(r.rinde)} ${esc(r.unidad)}</strong>.${
        r.costo_unidad !== undefined ? ` Cuesta producir cada ${esc(r.unidad)}: <strong>${soles(r.costo_unidad)}</strong> (${soles(r.costo_tanda)} la tanda).` : ""}</p>`
      : `<p class="tenue" style="margin:0">Sin receta: al registrar una producción no se descuentan insumos.</p>`}`;
  const b = caja.querySelector("[data-receta]");
  if (b) b.onclick = () => { dlgFicha.close(); abrirReceta(id, r); };
}

const dlgReceta = document.getElementById("dlg-receta");
let recetaDe = null;

function abrirReceta(id, r) {
  recetaDe = productos.find(p => p.id === id);
  document.getElementById("rc-titulo").textContent = "Receta de " + recetaDe.nombre;
  document.getElementById("rc-rinde").value = r.insumos.length ? r.rinde : "";
  document.getElementById("rc-unidad").textContent = recetaDe.unidad;
  document.getElementById("rc-error").textContent = "";
  document.getElementById("rc-lineas").innerHTML = "";
  (r.insumos.length ? r.insumos : [{}]).forEach(i => agregarLinea(i.insumo_id, i.cantidad));
  costoReceta();
  dlgReceta.showModal();
}

function agregarLinea(insumoId, cantidad) {
  const opciones = productos.filter(p => p.activo && p.id !== recetaDe.id)
    .map(p => `<option value="${p.id}" ${p.id === insumoId ? "selected" : ""}>${esc(p.nombre)}</option>`).join("");
  const fila = document.createElement("div");
  fila.className = "ed-linea";
  fila.innerHTML = `
    <select aria-label="Insumo"><option value="">Elige un insumo</option>${opciones}</select>
    <input type="number" inputmode="decimal" min="0" step="any" placeholder="Cantidad" aria-label="Cantidad" value="${cantidad ?? ""}">
    <span class="unidad tenue"></span>
    <button type="button" class="ed-quitar" aria-label="Quitar insumo">×</button>`;
  fila.querySelector(".ed-quitar").onclick = () => { fila.remove(); costoReceta(); };
  document.getElementById("rc-lineas").appendChild(fila);
  costoReceta();
}

function lineasReceta() {
  return [...document.querySelectorAll("#rc-lineas .ed-linea")].map(f => ({
    fila: f, insumo: productos.find(p => p.id === Number(f.querySelector("select").value)),
    cantidad: parseFloat(f.querySelector("input").value),
  }));
}

// Unidad de cada insumo y costo de la tanda, al instante
function costoReceta() {
  let total = 0;
  for (const l of lineasReceta()) {
    l.fila.querySelector(".unidad").textContent = l.insumo ? l.insumo.unidad : "";
    if (l.insumo && l.cantidad > 0) total += l.cantidad * (l.insumo.costo || 0);
  }
  const rinde = parseFloat(document.getElementById("rc-rinde").value);
  document.getElementById("rc-costo").innerHTML = total > 0
    ? `Costo de una tanda: <strong>${soles(total)}</strong>${rinde > 0 ? `, cada ${esc(recetaDe.unidad)}: <strong>${soles(total / rinde)}</strong>` : ""}.`
    : "";
}

document.getElementById("rc-agregar").onclick = () => agregarLinea();
document.getElementById("form-receta").addEventListener("input", costoReceta);
document.getElementById("form-receta").addEventListener("change", costoReceta);

document.getElementById("form-receta").addEventListener("submit", async e => {
  e.preventDefault();
  const lineas = lineasReceta().filter(l => l.insumo || l.cantidad);
  if (lineas.some(l => !l.insumo || !(l.cantidad > 0))) {
    document.getElementById("rc-error").textContent = "Completa el insumo y la cantidad de cada línea, o quita las vacías.";
    return;
  }
  const r = await enviarJSON(`/productos/${recetaDe.id}/receta`, {
    rinde: parseFloat(document.getElementById("rc-rinde").value) || 0,
    insumos: lineas.map(l => ({ insumo_id: l.insumo.id, cantidad: l.cantidad })),
  }, "PUT");
  if (!r.ok) { document.getElementById("rc-error").textContent = r.datos.detail; return; }
  dlgReceta.close();
  aviso("Receta guardada", { texto: r.datos.insumos.length
    ? `${recetaDe.nombre}: ${r.datos.insumos.length} ${r.datos.insumos.length === 1 ? "insumo" : "insumos"} por tanda de ${num(r.datos.rinde)}.`
    : `${recetaDe.nombre} ya no tiene receta.`, tipo: "exito" });
  cargar();
});

// ---------- Desactivar / reactivar ----------
const dlgActivo = document.getElementById("dlg-activo");
let cambiandoActivo = null;

function abrirActivo(id) {
  const p = productos.find(x => x.id === id);
  cambiandoActivo = p;
  const desactivar = p.activo;
  const conStock = desactivar && p.stock > 0;
  document.getElementById("act-titulo").textContent = (desactivar ? "Desactivar " : "Reactivar ") + p.nombre;
  document.getElementById("act-texto").textContent = desactivar
    ? "Dejará de aparecer en el inventario y en los reportes, y no se podrán registrar entradas ni salidas. Su historial se conserva y puedes reactivarlo cuando quieras."
    : "Volverá a aparecer en el inventario y en los reportes, y se podrán registrar entradas y salidas.";
  const aviso_ = document.getElementById("act-aviso");
  aviso_.hidden = !conStock;
  aviso_.className = "prevista bajo";
  aviso_.innerHTML = conStock
    ? `<span>Todavía hay <strong>${num(p.stock)} ${esc(p.unidad)}</strong>. Registra la salida (o una merma) hasta dejarlo en 0 antes de desactivarlo.</span>` : "";
  const ok = document.getElementById("act-ok");
  ok.textContent = desactivar ? "Desactivar" : "Reactivar";
  ok.className = "btn " + (desactivar ? "btn-salida" : "");
  ok.disabled = conStock;
  document.getElementById("act-error").textContent = "";
  dlgActivo.showModal();
}

document.getElementById("form-activo").addEventListener("submit", async e => {
  e.preventDefault();
  const p = cambiandoActivo;
  const r = await enviar(`/productos/${p.id}/activo`, { activo: !p.activo });
  if (!r.ok) { document.getElementById("act-error").textContent = r.datos.detail; return; }
  dlgActivo.close();
  aviso(r.datos.activo ? "Producto reactivado" : "Producto desactivado", {
    texto: r.datos.activo ? `${p.nombre} vuelve a estar en el inventario.`
                          : `${p.nombre} ya no aparece en el inventario. Lo encuentras en "Desactivados".`,
    tipo: "exito" });
});
