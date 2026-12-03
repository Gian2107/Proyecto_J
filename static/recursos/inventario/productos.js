// Inventario — Nuevo producto y editar; trazabilidad de un lote.
// Se carga como script normal (no módulo): comparte variables y funciones con los demás archivos de
// esta carpeta, que index.html carga en orden.

// ---------- Nuevo producto / editar producto ----------
const dlgNuevo = document.getElementById("dlg-nuevo");
const formNuevo = document.getElementById("form-nuevo");
const campo = id => document.getElementById(id);

function abrirProducto(producto) {
  editando = producto;
  formNuevo.reset();
  llenarProveedores(campo("n-proveedor"), producto?.proveedor_id);
  campo("n-error").textContent = "";
  campo("n-titulo").textContent = producto ? "Editar producto" : "Nuevo producto";
  campo("n-sub").hidden = !producto;
  campo("n-ok").textContent = producto ? "Guardar cambios" : "Guardar producto";
  if (producto) {
    campo("n-sub").textContent = `Stock actual: ${num(producto.stock)} ${producto.unidad}. Para cambiarlo usa Entrada o Salida.`;
    campo("n-codigo").value = producto.codigo;
    campo("n-nombre").value = producto.nombre;
    campo("n-tipo").value = producto.tipo;
    campo("n-unidad").value = producto.unidad;
    campo("n-minimo").value = producto.stock_minimo;
    campo("n-costo").value = producto.costo || "";
    campo("n-proveedor").value = producto.proveedor_id ?? "";
    campo("n-precio").value = producto.precio || "";
    campo("n-categoria").value = producto.categoria || "";
  }
  dibujarPresentaciones(producto?.presentaciones || []);
  cerrarCategorias();
  campo("n-lotes").checked = !!producto?.usa_lotes;
  campo("n-fisc").checked = !!producto?.fiscalizado;
  verFiscalizado();
  campo("n-vida").value = producto?.vida_util_dias || "";
  campo("n-vida-caja").hidden = !campo("n-lotes").checked;
  verInicial();
  preverMinimo();
  dlgNuevo.showModal();
  (producto ? campo("n-nombre") : campo("n-codigo")).focus();
}

// ---------- Sugerencias de categoría: lista propia, justo debajo del campo y con scroll ----------
const catInput = campo("n-categoria"), catSug = campo("n-cat-sug");
let catActiva = -1;

function sugerirCategorias(todas = false) {
  const t = catInput.value.trim().toLowerCase();
  let lista = categoriasEnUso.filter(c => !t || c.toLowerCase().includes(t));
  if (todas && lista.length <= 1) lista = categoriasEnUso;          // con la flecha: todas
  if (lista.length === 1 && lista[0].toLowerCase() === t) lista = []; // ya está escrita completa
  catActiva = -1;
  catSug.innerHTML = lista.map(c => `<li role="option" aria-selected="false">${esc(c)}</li>`).join("");
  const abrir = lista.length > 0 && document.activeElement === catInput;
  catSug.hidden = !abrir;
  catInput.setAttribute("aria-expanded", abrir);
  if (abrir) catSug.scrollIntoView({ block: "nearest" });            // que se vea entera dentro de la ventana
}
function cerrarCategorias() {
  catSug.hidden = true;
  catInput.setAttribute("aria-expanded", "false");
}
function marcarCategoria(i) {
  const items = [...catSug.children];
  if (!items.length) return;
  catActiva = Math.max(0, Math.min(i, items.length - 1));
  items.forEach((li, k) => li.setAttribute("aria-selected", k === catActiva));
  items[catActiva].scrollIntoView({ block: "nearest" });
}
function elegirCategoria(texto) {
  catInput.value = texto;
  cerrarCategorias();
}
catInput.addEventListener("focus", () => sugerirCategorias());
catInput.addEventListener("input", () => sugerirCategorias());
catInput.addEventListener("blur", () => setTimeout(() => { if (document.activeElement !== catInput) cerrarCategorias(); }, 120));
catInput.addEventListener("keydown", e => {
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    if (catSug.hidden) { sugerirCategorias(true); marcarCategoria(e.key === "ArrowDown" ? 0 : catSug.children.length - 1); }
    else marcarCategoria(catActiva + (e.key === "ArrowDown" ? 1 : -1));
  } else if (e.key === "Enter" && !catSug.hidden && catActiva >= 0) {
    e.preventDefault();                                              // elige, no guarda el formulario
    elegirCategoria(catSug.children[catActiva].textContent);
  } else if (e.key === "Escape" && !catSug.hidden) {
    e.preventDefault();                                              // cierra la lista, no la ventana
    e.stopPropagation();
    cerrarCategorias();
  }
});
// mousedown (antes del blur del campo) para que el toque o clic alcance a elegir
catSug.addEventListener("mousedown", e => {
  const li = e.target.closest("li");
  if (li) { e.preventDefault(); elegirCategoria(li.textContent); }
});

// Filas "Cilindro = 200 kg" del formulario de producto
let presOriginal = "[]";
function filaPresentacion(pr = {}) {
  const u = esc(campo("n-unidad").value.trim() || "unidad");
  return `<div class="pres-linea" data-id="${pr.id ?? ""}">
    <input data-nombre maxlength="40" placeholder="Cilindro, Caja, Bidón…" value="${esc(pr.nombre ?? "")}" aria-label="Nombre de la presentación">
    <span class="igual">=</span>
    <input data-factor type="number" inputmode="decimal" min="0" step="any" placeholder="200" value="${pr.factor ?? ""}" aria-label="Cuánto trae">
    <span class="unidad" data-unidad>${u}</span>
    <button type="button" class="ed-quitar" aria-label="Quitar presentación">×</button>
  </div>`;
}
function dibujarPresentaciones(lista) {
  campo("n-pres").innerHTML = lista.map(filaPresentacion).join("");
  presOriginal = JSON.stringify(leerPresentaciones());
}
function leerPresentaciones() {
  return [...campo("n-pres").querySelectorAll(".pres-linea")].map(f => ({
    id: f.dataset.id ? Number(f.dataset.id) : null,
    nombre: f.querySelector("[data-nombre]").value.trim(),
    factor: parseFloat(f.querySelector("[data-factor]").value),
  })).filter(p => p.nombre || !isNaN(p.factor));   // las filas vacías no cuentan
}
campo("n-pres-agregar").onclick = () => {
  campo("n-pres").insertAdjacentHTML("beforeend", filaPresentacion());
  campo("n-pres").lastElementChild.querySelector("[data-nombre]").focus();
};
campo("n-pres").addEventListener("click", e => {
  if (e.target.closest(".ed-quitar")) e.target.closest(".pres-linea").remove();
});
campo("n-unidad").addEventListener("input", () => {
  const u = campo("n-unidad").value.trim() || "unidad";
  campo("n-pres").querySelectorAll("[data-unidad]").forEach(s => { s.textContent = u; });
});

campo("n-lotes").addEventListener("change", () => { campo("n-vida-caja").hidden = !campo("n-lotes").checked; });
// «Insumo fiscalizado» solo se elige en los insumos: un producto terminado no lo es
function verFiscalizado() {
  const terminado = campo("n-tipo").value === "terminado";
  campo("n-fisc-tit").hidden = campo("n-fisc-caja").hidden = terminado;
}
campo("n-tipo").addEventListener("change", verFiscalizado);

// ---------- Trazabilidad de un lote ----------
const dlgLote = document.getElementById("dlg-lote");
async function abrirLote(id) {
  const r = await api(`/lotes/${id}`);
  if (!r.ok) { aviso("No se encontró el lote", { tipo: "error" }); return; }
  const l = await r.json();
  const u = esc(l.unidad);
  const enlace = (loteId, codigo) => loteId ? `<button class="btn-lote" data-accion="abrirLote" data-args='[${loteId}]'>${esc(codigo)}</button>` : esc(codigo);
  document.getElementById("lote-ficha").innerHTML = `
    <div class="ficha-cab">
      <div><span class="codigo">${esc(l.codigo_producto)} · ${esc(l.producto)}</span>
        <h2 style="margin-top:4px">Lote ${esc(l.codigo)}</h2></div>
      <button class="ficha-cerrar" aria-label="Cerrar" data-accion="cerrarDialogo" data-args='["dlg-lote"]'>×</button>
    </div>
    <div class="ficha-datos">
      <div><span class="etq">Stock del lote</span><span class="cifra">${num(l.stock)}</span><span class="unidad">${u}</span></div>
      <div><span class="etq">Vencimiento</span><span class="cifra" style="font-size:28px">${l.vencimiento ? fechaISO(l.vencimiento) : "—"}</span>
        ${l.vencimiento ? `<span class="tenue" style="display:block;font-size:13px">${textoVence(l.dias)}</span>` : ""}</div>
      <div><span class="etq">Creado</span><span class="cifra" style="font-size:28px">${esc(l.creado)}</span></div>
    </div>
    <section>
      <h3 style="margin-bottom:6px">Recorrido del lote</h3>
      <ul class="traza">${l.movimientos.map(m => `
        <li class="${m.anulado ? "anulado" : ""}">
          <div class="t-linea"><span class="cant ${m.cantidad > 0 ? "mas" : "menos"}">${m.cantidad > 0 ? "+" : "−"}${num(Math.abs(m.cantidad))}</span>
            <span>${esc(m.motivo[0].toUpperCase() + m.motivo.slice(1))}${m.proveedor ? ` a ${esc(m.proveedor)}` : ""}${m.anulado ? " (anulado)" : ""}</span>
            <span class="t-fecha">${esc(m.fecha)} · ${esc(m.usuario)}</span></div>
          ${m.insumos?.length ? `<div class="t-detalle">Se hizo con:<ul>${m.insumos.map(i =>
            `<li>${num(i.cantidad)} ${esc(i.unidad)} de ${esc(i.producto)}${i.producto === l.producto ? " con fallas (reproceso)" : ""}, lote ${enlace(i.lote_id, i.lote)}</li>`).join("")}</ul></div>` : ""}
          ${m.materia_reprocesada?.length ? `<div class="t-detalle">Materia prima que ya traía lo reprocesado (no volvió a salir del inventario)${
            m.materia_reprocesada.some(i => i.estimado) ? ", estimada con la receta" : ""}:<ul>${m.materia_reprocesada.map(i =>
            `<li>${num(i.cantidad)} ${esc(i.unidad)} de ${esc(i.producto)}${i.fiscalizado ? ' <span class="pastilla bajo">Fiscalizado</span>' : ""}</li>`).join("")}</ul></div>` : ""}
          ${m.produccion ? `<div class="t-detalle">Se usó para producir ${num(m.produccion.cantidad)} ${esc(m.produccion.unidad)} de
            ${esc(m.produccion.producto)}, lote ${enlace(m.produccion.lote_id, m.produccion.lote)} (${esc(m.produccion.fecha)})</div>` : ""}
        </li>`).join("")}</ul>
    </section>`;
  if (!dlgLote.open) dlgLote.showModal();
}

function abrirEditar(id) {
  abrirProducto(productos.find(p => p.id === id));
}

// Al editar, muestra cómo quedará el producto con el nuevo mínimo
function preverMinimo() {
  const caja = campo("n-prevista");
  if (!editando) { caja.hidden = true; return; }
  const minimo = parseFloat(campo("n-minimo").value) || 0;
  const unidad = campo("n-unidad").value.trim() || "unidad";
  const estado = editando.stock <= 0 ? "agotado" : editando.stock <= minimo ? "bajo" : "ok";
  caja.hidden = false;
  caja.className = "prevista " + (estado === "ok" ? "" : estado);
  caja.innerHTML = estado === "ok"
    ? `<span>Con este mínimo el producto queda <strong>sin alerta</strong>.</span>`
    : estado === "bajo"
      ? `<span>Con este mínimo quedará en <strong>stock bajo</strong> (hay ${num(editando.stock)} ${esc(unidad)}).</span>`
      : `<span>El producto está <strong>agotado</strong>.</span>`;
}
campo("n-minimo").addEventListener("input", preverMinimo);
campo("n-unidad").addEventListener("input", preverMinimo);

campo("btn-nuevo").onclick = () => abrirProducto(null);

// Stock inicial: solo al crear, y sin lotes (con lotes hay que decir de qué lote es: se carga con + Entrada)
function verInicial() {
  campo("n-inicial-caja").hidden = !!editando || campo("n-lotes").checked;
}
campo("n-lotes").addEventListener("change", verInicial);

// La misma unidad escrita de varias formas («Kg», «kilos») parece otra: se deja la forma común
const UNIDAD_COMUN = { kg: "kg", kgs: "kg", kilo: "kg", kilos: "kg", kilogramo: "kg", kilogramos: "kg",
                       g: "g", gr: "g", grs: "g", gramo: "g", gramos: "g", l: "L", lt: "L", lts: "L", litro: "L", litros: "L",
                       ml: "ml", mililitro: "ml", mililitros: "ml", und: "unidad", unid: "unidad", u: "unidad",
                       unidad: "unidad", unidades: "unidad", galon: "galón", "galón": "galón", galones: "galón" };
const unidadComun = u => UNIDAD_COMUN[u.trim().toLowerCase().replace(/\.$/, "")] || u.trim();

formNuevo.addEventListener("submit", async e => {
  e.preventDefault();
  const datos = {
    codigo: campo("n-codigo").value.trim(),
    nombre: campo("n-nombre").value.trim(),
    tipo: campo("n-tipo").value,
    unidad: unidadComun(campo("n-unidad").value) || "unidad",
    stock_minimo: parseFloat(campo("n-minimo").value) || 0,
    costo: parseFloat(campo("n-costo").value) || 0,
    precio: parseFloat(campo("n-precio").value) || 0,
    proveedor_id: campo("n-proveedor").value ? Number(campo("n-proveedor").value) : null,
    usa_lotes: campo("n-lotes").checked,
    vida_util_dias: parseInt(campo("n-vida").value) || 0,
    fiscalizado: campo("n-tipo").value !== "terminado" && campo("n-fisc").checked,
    categoria: campo("n-categoria").value.trim(),
  };
  if (datos.costo < 0 || datos.precio < 0) { campo("n-error").textContent = "El costo y el precio no pueden ser negativos"; return; }
  if (datos.stock_minimo < 0) { campo("n-error").textContent = "El stock mínimo no puede ser negativo"; return; }
  const inicial = !editando && !campo("n-inicial-caja").hidden ? parseFloat(campo("n-inicial").value) || 0 : 0;
  if (inicial < 0) { campo("n-error").textContent = "El stock inicial no puede ser negativo"; return; }
  const presentaciones = leerPresentaciones();
  const malPres = presentaciones.find(p => !p.nombre || !(p.factor > 0));
  if (malPres) {
    campo("n-error").textContent = malPres.nombre
      ? `Indica cuántos ${datos.unidad} trae un(a) ${malPres.nombre}.` : "Ponle nombre a cada presentación (Cilindro, Caja…).";
    return;
  }
  const ok = campo("n-ok");
  ok.disabled = true;
  const r = editando
    ? await enviarJSON(`/productos/${editando.id}`, datos, "PUT")
    : await enviar("/productos", datos);
  ok.disabled = false;
  if (!r.ok) { campo("n-error").textContent = r.datos.detail; return; }
  if (JSON.stringify(presentaciones) !== presOriginal) {
    const rp = await enviarJSON(`/productos/${editando ? editando.id : r.datos.id}/presentaciones`, { presentaciones }, "PUT");
    if (!rp.ok) {
      // El producto ya se guardó: queda abierto para corregir solo las presentaciones
      if (!editando) editando = { ...datos, id: r.datos.id, stock: 0, presentaciones: [] };
      campo("n-titulo").textContent = "Editar producto";
      campo("n-error").textContent = "El producto se guardó, pero falta corregir las presentaciones: " + rp.datos.detail;
      return;
    }
  }
  let textoInicial = "";
  if (inicial > 0) {
    const datosMov = { cantidad: inicial, motivo: "inventario inicial" };
    if (esAdmin && datos.costo > 0) datosMov.costo_unitario = datos.costo;
    const ri = await enviar(`/productos/${r.datos.id}/movimientos`, datosMov);
    if (!ri.ok) {
      // El producto ya se guardó: se avisa, y el stock se puede cargar con + Entrada › Stock inicial
      dlgNuevo.close();
      editando = null;
      aviso("Producto guardado, pero falta el stock inicial", { texto: ri.datos.detail, tipo: "alerta", ms: 8000 });
      return;
    }
    textoInicial = ` Stock inicial: ${num(inicial)} ${datos.unidad}.`;
  }
  dlgNuevo.close();
  aviso(editando ? "Cambios guardados" : "Producto guardado",
    { texto: `${r.datos.codigo} ${r.datos.nombre}.${textoInicial}`, tipo: "exito" });
  editando = null;
});
