// Inventario — Lista de productos: filtros, almacenes y cómo se dibuja cada producto.
// Se carga como script normal (no módulo): comparte variables y funciones con los demás archivos de
// esta carpeta, que index.html carga en orden.

const MOTIVOS = {
  // Lo que sobra o falta al contar se corrige con el conteo físico; aquí solo las mermas del día a día
  entrada: ["compra", "producción terminada", "devolución"],
  salida: ["consumo en producción", "venta", "merma"],
};
const ETIQUETA_MOTIVO = { "merma": "Merma (roto, vencido, perdido)", "inventario inicial": "Stock inicial (lo que ya había)" };
let productos = [];
let filtro = "todos";
let categoriaSel = "";   // "" = todas; "-" = sin categoría
let categoriasEnUso = [];  // para sugerirlas en el formulario del producto
let mezclasInv = [];       // mezclas separadas con algo por usar (sección al final del inventario)
let mov = null; // { producto, tipo }
let esAdmin = false;
let proveedores = [];

async function cargarProveedores() {
  proveedores = (await (await api("/proveedores")).json()).filter(p => p.activo);
}

// Opciones del selector, con el proveedor indicado ya elegido
function llenarProveedores(select, elegido) {
  select.innerHTML = '<option value="">Sin proveedor</option>' +
    proveedores.map(p => `<option value="${p.id}">${esc(p.nombre)}</option>`).join("");
  select.value = proveedores.some(p => p.id === elegido) ? elegido : "";
}
// ---------- Almacenes ----------
let almacenes = [];   // activos
let almSel = "";      // almacén elegido en la lista ("" = todos)
const varios = () => almacenes.length > 1;
const nombreAlm = id => almacenes.find(a => a.id === Number(id))?.nombre || "";
const stockEn = (p, aid) => aid ? (p.stock_almacenes?.[aid] || 0) : p.stock;

async function cargarAlm() {
  almacenes = (await cargarAlmacenes(true)).filter(a => a.activo);
  try { almSel = localStorage.getItem("almacen_inventario") || ""; } catch (_) {}
  if (!varios() || !almacenes.some(a => String(a.id) === almSel)) almSel = "";
  const caja = document.getElementById("chips-alm");
  caja.hidden = !varios();
  caja.innerHTML = varios() ? [{ id: "", nombre: "Todos los almacenes" }, ...almacenes].map(a =>
    `<button class="chip" data-alm="${a.id}" aria-pressed="${String(a.id) === almSel}">${esc(a.nombre)}</button>`).join("") : "";
  caja.querySelectorAll("[data-alm]").forEach(b => b.onclick = () => {
    almSel = b.dataset.alm;
    try { localStorage.setItem("almacen_inventario", almSel); } catch (_) {}
    caja.querySelectorAll("[data-alm]").forEach(x => x.setAttribute("aria-pressed", x === b));
    dibujar();
  });
  if (productos.length) dibujar();
}

let editando = null; // producto que se está editando, o null si es nuevo
const LAPIZ = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16v4z"/><path d="M13.5 6.5l4 4"/></svg>';

// ---------- Lista ----------
async function cargar() {
  const [rp, rm] = await Promise.all([api("/productos"), api("/mezclas")]);
  productos = await rp.json();
  mezclasInv = rm.ok ? await rm.json() : [];
  dibujar();
}

function dibujar() {
  const activos = productos.filter(p => p.activo);
  const inactivos = productos.filter(p => !p.activo);
  const cuenta = e => activos.filter(p => p.estado === e).length;
  const agotados = cuenta("agotado"), bajos = cuenta("bajo");

  document.querySelector('[data-cuenta="todos"]').textContent = activos.length;
  document.querySelector('[data-cuenta="bajo"]').textContent = bajos;
  document.querySelector('[data-cuenta="agotado"]').textContent = agotados;
  document.querySelector('[data-cuenta="desactivados"]').textContent = inactivos.length;
  if (esAdmin) {
    const total = activos.reduce((s, p) => s + (p.valor || 0), 0);
    const sinCosto = activos.filter(p => !p.costo).length;
    document.getElementById("valor-total").innerHTML = `Valor del inventario: <strong>${soles(total)}</strong>` +
      (sinCosto ? ` <span class="tenue">(${sinCosto} sin costo registrado)</span>` : "");
    document.getElementById("valor-total").hidden = false;
  }
  document.getElementById("chip-desactivados").hidden = !esAdmin || (!inactivos.length && filtro !== "desactivados");
  document.getElementById("resumen-texto").textContent =
    (activos.length === 1 ? "1 producto activo" : `${activos.length} productos activos`) +
    (inactivos.length ? `, ${inactivos.length} desactivado${inactivos.length > 1 ? "s" : ""}` : "");
  actualizarInsignia(agotados + bajos);

  const franja = document.getElementById("aviso-stock");
  if (agotados || bajos) {
    const partes = [];
    if (agotados) partes.push(agotados === 1 ? "1 producto agotado" : `${agotados} productos agotados`);
    if (bajos) partes.push(bajos === 1 ? "1 bajo el mínimo" : `${bajos} bajo el mínimo`);
    franja.innerHTML = `<span><strong>Hay que reponer:</strong> ${partes.join(" y ")}.</span><span class="ir">Ver reporte</span>`;
    franja.hidden = false;
  } else {
    franja.hidden = true;
  }

  actualizarCategorias(activos);
  const texto = document.getElementById("buscar").value.toLowerCase();
  const base = filtro === "desactivados" ? inactivos : activos;
  const visibles = base.filter(p =>
    (filtro === "todos" || filtro === "desactivados" || p.estado === filtro) &&
    (p.codigo + " " + p.nombre + " " + (p.categoria || "")).toLowerCase().includes(texto) &&
    (!categoriaSel || (categoriaSel === "-" ? !p.categoria : p.categoria === categoriaSel)) &&
    // Con un almacén elegido: solo lo que hay en él (los agotados no tienen stock en ninguno, se muestran igual)
    (!almSel || filtro === "desactivados" || filtro === "agotado" || stockEn(p, almSel) > 0));

  const lista = document.getElementById("lista");
  // Si solo coinciden mezclas separadas (buscar «MZ»), se muestran ellas en vez de «Ningún producto coincide»
  if (!visibles.length && texto && seccionMezclas(texto)) { lista.innerHTML = seccionMezclas(texto); return; }
  if (!visibles.length) {
    lista.innerHTML = almSel && filtro !== "desactivados" && productos.length
      ? `<div class="vacio"><strong>${texto ? "Ningún producto coincide" : `No hay stock en ${esc(nombreAlm(almSel))}`}</strong>${
          texto ? "Prueba con otro nombre o quita el filtro." : "Elige «Todos los almacenes» para ver todos los productos."}</div>`
      : filtro === "desactivados" && !texto
      ? `<div class="vacio"><strong>No hay productos desactivados</strong>Desactiva desde la ficha los productos que ya no uses.</div>`
      : productos.length
      ? `<div class="vacio"><strong>Ningún producto coincide</strong>${categoriaSel
          ? "Prueba con otra categoría o elige «Todas las categorías»." : "Prueba con otro nombre o quita el filtro."}</div>`
      : `<div class="vacio"><strong>Todavía no hay productos</strong>${
          document.getElementById("btn-nuevo").hidden
            ? "Pide al administrador que agregue el primero."
            : `Agrégalos uno por uno con “Nuevo producto”, o todos de una vez desde Excel.
               <div style="margin-top:14px"><button class="btn" data-accion="abrirImportar">Importar desde Excel</button></div>`}</div>`;
    lista.innerHTML = `<div class="lista">${lista.innerHTML}</div>`;   // el aviso va en su tarjeta
    return;
  }
  // Dos secciones: productos terminados e insumos
  const grupos = [["Productos terminados", visibles.filter(p => p.tipo === "terminado")],
                  ["Insumos", visibles.filter(p => p.tipo !== "terminado")]].filter(([, l]) => l.length);
  lista.innerHTML = grupos.map(([titulo, l]) => `
    <section class="grupo">
      <h2 class="grupo-tit">${titulo}</h2>
      <div class="lista productos">
        <div class="lista-cab"><span>Producto</span><span>Stock</span><span>Registrar</span></div>
        ${l.map(filaProducto).join("")}
      </div>
    </section>`).join("") + seccionMezclas(texto);
}

// ---------- Mezclas separadas: tandas sin terminar, en kg, con lo que llevan y a qué lotes fueron ----------
function seccionMezclas(texto) {
  if (filtro !== "todos" || categoriaSel || almSel) return "";
  const lista = mezclasInv.filter(m => (m.codigo + " " + m.producto).toLowerCase().includes(texto));
  if (!lista.length) return "";
  return `
    <section class="grupo" id="mezclas">
      <h2 class="grupo-tit">Mezclas separadas</h2>
      <p class="grupo-sub">Tandas que se secaron antes de terminarlas. Sus insumos ya se descontaron; se agregan por porciones a otros lotes.</p>
      <div class="lista">${lista.map(filaMezcla).join("")}</div>
    </section>`;
}

function filaMezcla(m) {
  const chip = c => `<span class="mz-chip">${num(c.cantidad)} ${esc(c.unidad)} ${esc(c.nombre)}${c.fiscalizado ? ' <span class="pastilla bajo">Fiscalizado</span>' : ""}</span>`;
  return `
    <article class="fila mezcla">
      <div class="mz-info">
        <span class="p-linea codigo"><span>${esc(m.codigo)}</span><span class="p-tipo">Mezcla separada</span></span>
        <span class="p-nombre">${esc(m.producto)}</span>
        <span class="mz-meta">${esc(m.fecha.slice(0, 10))} · ${esc(m.usuario)}${m.nota ? ` · ${esc(m.nota)}` : ""}</span>
        <div class="mz-chips"><span class="mz-etq">Lleva:</span>${m.contenido.map(chip).join("")}</div>
        ${m.en_lotes.length ? `<div class="mz-usos"><span class="mz-etq">Usada en:</span>${m.en_lotes.map(u =>
          `<span>${u.lote ? "Lote " + esc(u.lote) : "Sin lote"} · ${num(u.peso)} kg · ${esc(u.fecha.slice(0, 10))}</span>`).join("")}</div>` : ""}
        ${m.bajas.length ? `<div class="mz-usos"><span class="mz-etq">De baja:</span>${m.bajas.map(b =>
          `<span>${num(b.peso)} kg · ${esc(b.motivo)}</span>`).join("")}</div>` : ""}
      </div>
      <div class="p-stock">
        <div class="p-linea"><span><span class="cifra">${num(m.restante)}</span><span class="unidad">kg</span></span></div>
        <span class="p-pres">quedan de ${num(m.peso)} kg</span>
        <div class="nivel" role="img" aria-label="Lo que queda de la mezcla"><i style="width:${Math.round(m.restante / m.peso * 100)}%"></i></div>
      </div>
      <div class="p-acciones">
        <button class="btn btn-entrada" data-accion="usarMezcla" data-args='[${m.producto_id}, ${m.id}]'>Usar en producción</button>
        <a class="btn btn-sec" href="/reporte?tipo=mezcla&id=${m.id}">Detalle</a>
      </div>
    </article>`;
}

function filaProducto(p) {
  return `
    <article class="fila producto ${p.activo ? "estado-" + p.estado : "inactivo"}">
      <div class="p-info">
        <span class="p-linea codigo"><span>${esc(p.codigo)}</span><span class="p-tipo">${p.tipo === "terminado" ? "Producto terminado" : "Insumo"}</span>${
          p.categoria ? `<span class="p-tipo p-cat">${esc(p.categoria)}</span>` : ""}</span>
        <span class="p-titulo">
          <button class="p-nombre p-nombre-btn" data-accion="abrirFicha" data-args='[${p.id}]' title="Ver ficha del producto">${esc(p.nombre)}</button>
          ${esAdmin ? `<button class="btn-editar" data-accion="abrirEditar" data-args='[${p.id}]' title="Editar producto" aria-label="Editar ${esc(p.nombre)}">${LAPIZ}</button>` : ""}
        </span>
      </div>
      <div class="p-stock">
        <div class="p-linea">
          <span><span class="cifra">${num(stockEn(p, almSel))}</span><span class="unidad">${esc(unidadEn(stockEn(p, almSel), p.unidad))}</span></span>
          <span class="p-linea">${!p.activo ? '<span class="pastilla desactivado">Desactivado</span>'
            : p.estado !== "ok" ? `<span class="pastilla ${p.estado}">${NOMBRE_ESTADO[p.estado]}</span>` : ""}
          ${p.activo ? pastillaVence(diasHasta(p.vencimiento)) : ""}</span>
        </div>
        ${p.activo && enPresentacion(stockEn(p, almSel), p.unidad, p.presentaciones)
          ? `<span class="p-pres">= ${esc(enPresentacion(stockEn(p, almSel), p.unidad, p.presentaciones))}</span>` : ""}
        ${almSel && p.activo ? `<span class="p-pres">En todos los almacenes: ${num(p.stock)} ${esc(p.unidad)}</span>` : ""}
        <div class="nivel" role="img" aria-label="Nivel de stock"><i style="width:${nivel(p.stock, p.stock_minimo)}%"></i></div>
        <span class="p-min"><span>Mínimo ${num(p.stock_minimo)} ${esc(unidadEn(p.stock_minimo, p.unidad))}</span>${
          esAdmin && p.activo ? `<span class="p-valor" title="Valor del stock a ${soles(p.costo)} por ${esc(p.unidad)}">${soles(p.valor)}</span>` : ""}</span>
      </div>
      <div class="p-acciones">${p.activo ? `
        <button class="btn btn-entrada" data-accion="abrirMov" data-args='[${p.id}, "entrada"]'>+ Entrada</button>
        <button class="btn btn-salida" data-accion="abrirMov" data-args='[${p.id}, "salida"]' ${stockEn(p, almSel) <= 0 ? "disabled" : ""}>− Salida</button>`
        : `<button class="btn btn-sec" data-accion="abrirActivo" data-args='[${p.id}]'>Reactivar</button>`}
      </div>
    </article>`;
}

// ---------- Categorías ----------
// El selector del filtro y las sugerencias del formulario salen de las categorías que ya usan los productos
let categoriasDibujadas = "";
function actualizarCategorias(activos) {
  const nombres = [...new Set(activos.map(p => p.categoria).filter(Boolean))].sort((a, b) => a.localeCompare(b, "es"));
  const sinCat = activos.filter(p => !p.categoria).length;
  categoriasEnUso = nombres;
  if (categoriaSel && categoriaSel !== "-" && !nombres.includes(categoriaSel)) categoriaSel = "";
  const clave = JSON.stringify([nombres, sinCat, categoriaSel]);
  if (clave === categoriasDibujadas) return;
  categoriasDibujadas = clave;
  const cuenta = n => activos.filter(p => p.categoria === n).length;
  const select = document.getElementById("filtro-cat");
  select.innerHTML = '<option value="">Todas las categorías</option>' +
    nombres.map(n => `<option value="${esc(n)}">${esc(n)} (${cuenta(n)})</option>`).join("") +
    (sinCat ? `<option value="-">Sin categoría (${sinCat})</option>` : "");
  select.value = categoriaSel;
  document.getElementById("filtro-cat-caja").hidden = !nombres.length;
}
document.getElementById("filtro-cat").addEventListener("change", e => { categoriaSel = e.target.value; dibujar(); });

document.getElementById("buscar").addEventListener("input", dibujar);
document.querySelectorAll("[data-filtro]").forEach(b => b.addEventListener("click", () => {
  filtro = b.dataset.filtro;
  document.querySelectorAll("[data-filtro]").forEach(x => x.setAttribute("aria-pressed", x === b));
  dibujar();
}));
