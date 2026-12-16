// Inventario — Mezclas separadas y cantidades reales de insumos en la producción.
// Una mezcla separada es una tanda que se secó antes de terminarla: se guarda con un código (MZ-0001) y
// se agrega por porciones a otras producciones. Sus insumos se descuentan una sola vez, al separarla.
// Se carga como script normal (no módulo): comparte variables y funciones con los demás archivos de
// esta carpeta, que index.html carga en orden (después de movimientos.js).

// ---------- En la producción: agregar una porción de mezcla ----------
const usaMezcla = () => esProduccion() && !!mov?.mezclas?.length && document.getElementById("mov-mz-usar").checked;
const pesoMezcla = () => usaMezcla() ? (parseFloat(document.getElementById("mov-mz-peso").value) || 0) : 0;
const mezclaElegida = () => mov?.mezclas?.find(m => String(m.id) === document.getElementById("mov-mz").value) || null;

// Lo que trae la porción elegida: {insumo_id: cantidad}
function contenidoMezcla() {
  const m = mezclaElegida(), kg = pesoMezcla();
  if (!usaMezcla() || !m || kg <= 0) return {};
  return Object.fromEntries(m.contenido.map(c => [c.insumo_id, c.por_kg * kg]));
}

async function cargarMezclas(producto) {
  mov.mezclas = [];
  document.getElementById("mov-mz-usar").checked = false;
  document.getElementById("mov-mz-peso").value = "";
  if (mov.tipo !== "entrada" || producto.tipo !== "terminado") { preverMezcla(); return; }
  const r = await api(`/productos/${producto.id}/mezclas`);
  if (!r.ok || mov?.producto.id !== producto.id) return;
  mov.mezclas = await r.json();
  if (!dlgMov.open) return;
  document.getElementById("mov-mz").innerHTML = mov.mezclas.map(m =>
    `<option value="${m.id}">${esc(m.codigo)} · quedan ${num(m.restante)} kg · ${esc(m.fecha.slice(0, 10))}</option>`).join("");
  // Desde la sección «Mezclas separadas» del inventario: esa mezcla ya elegida
  if (mov.mezclaPreferida && mov.mezclas.some(m => m.id === mov.mezclaPreferida)) {
    document.getElementById("mov-mz").value = mov.mezclaPreferida;
    document.getElementById("mov-mz-usar").checked = true;
  }
  prever();
}

// Muestra el bloque de la mezcla (si hay mezclas guardadas) y el enlace para registrar una nueva.
// Devuelve un error para mostrar, o "".
function preverMezcla() {
  const enProduccion = esProduccion() && mov?.producto.tipo === "terminado";
  document.getElementById("mov-mz-enlace-caja").hidden = !enProduccion;
  const caja = document.getElementById("mov-mz-caja");
  caja.hidden = !(enProduccion && mov.mezclas?.length);
  if (caja.hidden) return "";
  const total = mov.mezclas.reduce((s, m) => s + m.restante, 0);
  document.getElementById("mov-mz-hay").textContent = mov.mezclas.length === 1
    ? `Hay una mezcla guardada (${mov.mezclas[0].codigo}) con ${num(total)} kg.`
    : `Hay ${mov.mezclas.length} mezclas guardadas, con ${num(total)} kg en total.`;
  const usar = document.getElementById("mov-mz-usar").checked;
  document.getElementById("mov-mz-campos").hidden = !usar;
  const contenido = document.getElementById("mov-mz-contenido");
  if (!usar) { contenido.innerHTML = ""; return ""; }
  const m = mezclaElegida(), kg = pesoMezcla();
  const trae = m && kg > 0 ? m.contenido.filter(c => c.por_kg > 0) : [];
  contenido.innerHTML = trae.length ? `
    <h3 class="sub-tit">Lo que trae esta porción</h3>
    <ul class="receta-lista">${trae.map(c => `<li><span>${esc(c.nombre)}${c.fiscalizado ? ' <span class="pastilla bajo">Fiscalizado</span>' : ""}</span>
      <span class="cant">${num(c.por_kg * kg)} ${esc(c.unidad)}</span></li>`).join("")}</ul>
    <p class="receta-pie">Ya se descontó el día de la mezcla: de la receta se descuenta solo lo que falta.</p>` : "";
  if (!m) return "Elige la mezcla.";
  if (kg <= 0) return "Indica cuántos kg de la mezcla se agregan.";
  if (kg > m.restante + 1e-9) return `De la mezcla ${m.codigo} solo quedan ${num(m.restante)} kg.`;
  return "";
}
["mov-mz-usar", "mov-mz", "mov-mz-peso"].forEach(id =>
  document.getElementById(id).addEventListener(id === "mov-mz-peso" ? "input" : "change", () => prever()));

// ---------- Cantidades reales: lo que de verdad se echó en esta tanda ----------
function dibujarReales(caja, errorRep) {
  if (caja.dataset.modo !== "reales") {
    caja.dataset.modo = "reales";
    caja.innerHTML = `
      <h3>Lo que de verdad se echó</h3>
      <ul class="receta-lista reales">${recetaMov.insumos.map(i => `
        <li><span>${esc(i.nombre)}</span>
          <span class="cant"><input type="number" inputmode="decimal" min="0" step="any" data-real="${i.insumo_id}"
            value="${Math.round((mov.reales[i.insumo_id] || 0) * 10000) / 10000}" aria-label="Cantidad de ${esc(i.nombre)}"> ${esc(i.unidad)}
            <span class="tenue" data-hay="${i.insumo_id}" style="font-weight:400"></span></span></li>`).join("")}</ul>
      <p class="receta-pie">Se descuenta esto en lugar de la receta. Pon 0 en lo que no se echó.</p>
      <button type="button" class="enlace" id="volver-receta">Volver a las cantidades de la receta</button>`;
  }
  let falta = false;
  for (const i of recetaMov.insumos) {
    const necesita = mov.reales[i.insumo_id] || 0, sinStock = necesita > i.stock + 1e-9;
    falta ||= sinStock;
    const hay = caja.querySelector(`[data-hay="${i.insumo_id}"]`);
    hay.textContent = `(hay ${num(i.stock)})`;
    hay.style.color = sinStock ? "var(--salida)" : "";
  }
  caja.className = "mov-receta" + (falta ? " falta" : "");
  const errorMz = preverMezcla();
  if (errorMz) document.getElementById("mov-error").textContent = errorMz;
  else if (falta) document.getElementById("mov-error").textContent = "No alcanza el stock de algún insumo.";
  document.getElementById("mov-ok").disabled = falta || cantidadBase() <= 0 || !!errorRep || !!errorMz;
}

document.getElementById("mov-receta").addEventListener("click", e => {
  if (e.target.id === "ajustar-reales") {
    // Parte de lo que pedía la receta (ya sin lo que trae la mezcla) y se corrige a mano
    mov.reales = Object.fromEntries((mov.lineasReceta || []).map(l => [l.insumo_id, l.necesita]));
    preverReceta();
    document.querySelector("#mov-receta [data-real]")?.focus();
  } else if (e.target.id === "volver-receta") {
    mov.reales = null;
    document.getElementById("mov-receta").dataset.modo = "";
    preverReceta();
  }
});
document.getElementById("mov-receta").addEventListener("input", e => {
  const id = e.target.dataset.real;
  if (!id) return;
  mov.reales[id] = Math.max(parseFloat(e.target.value) || 0, 0);
  prever();
});

// ---------- Ventana «Mezcla separada»: registrar una nueva y dar de baja lo que no sirve ----------
const dlgMezcla = document.getElementById("dlg-mezcla");
const mz = id => document.getElementById("mz-" + id);
let mezclaDe = null;   // { producto, receta, mezclas }

async function abrirMezclas(producto) {
  mezclaDe = { producto, receta: null, mezclas: [] };
  document.getElementById("form-mezcla").reset();
  mz("error").textContent = "";
  mz("titulo").textContent = `Mezcla separada de ${producto.nombre}`;
  mz("alm-caja").hidden = !varios();
  if (varios()) {
    mz("alm").innerHTML = almacenes.filter(a => !a.reproceso).map(a => `<option value="${a.id}">${esc(a.nombre)}</option>`).join("");
    mz("alm").value = document.getElementById("mov-alm-ins").value || mz("alm").value;
  }
  mz("insumos").innerHTML = '<p class="tenue">Cargando la receta…</p>';
  mz("guardadas").innerHTML = "";
  dlgMezcla.showModal();
  const [rr, rm] = await Promise.all([api(`/productos/${producto.id}/receta`), api(`/productos/${producto.id}/mezclas`)]);
  if (mezclaDe?.producto.id !== producto.id) return;
  mezclaDe.receta = rr.ok ? await rr.json() : { insumos: [] };
  mezclaDe.mezclas = rm.ok ? await rm.json() : [];
  dibujarInsumosMezcla();
  dibujarGuardadas();
}

// Parte de una tanda de la receta: se corrige a lo que de verdad se alcanzó a echar
function dibujarInsumosMezcla() {
  const insumos = mezclaDe.receta.insumos;
  mz("insumos").innerHTML = insumos.length ? `<ul class="receta-lista">${insumos.map(i => `
    <li><span>${esc(i.nombre)}${i.fiscalizado ? ' <span class="pastilla bajo">Fiscalizado</span>' : ""}</span>
      <span class="cant"><input type="number" inputmode="decimal" min="0" step="any" data-mz="${i.insumo_id}" value="${i.cantidad}"
        aria-label="Cuánto se echó de ${esc(i.nombre)}"> ${esc(i.unidad)}</span></li>`).join("")}</ul>`
    : '<p class="tenue">Este producto no tiene receta: agrégale una primero.</p>';
  mz("ok").disabled = !insumos.length;
}

function dibujarGuardadas() {
  const lista = mezclaDe.mezclas;
  mz("guardadas").innerHTML = lista.length ? `
    <h3 class="bloque-tit">Guardadas</h3>
    <ul class="receta-lista">${lista.map(m => `
      <li style="flex-wrap:wrap"><span><strong>${esc(m.codigo)}</strong> <span class="tenue">· ${esc(m.fecha.slice(0, 10))} · ${esc(m.usuario)}</span>
        ${m.nota ? `<br><span class="tenue">${esc(m.nota)}</span>` : ""}</span>
        <span class="cant">quedan ${num(m.restante)} de ${num(m.peso)} kg</span>
        <button type="button" class="btn btn-sec" style="min-height:34px;padding:0 12px;font-size:14px" data-baja="${m.id}">Dar de baja</button>
        <div data-baja-form="${m.id}" hidden style="flex-basis:100%;display:grid;grid-template-columns:110px 1fr auto;gap:8px;margin-top:6px">
          <input type="number" inputmode="decimal" min="0" step="any" placeholder="kg" aria-label="Kg que se dan de baja" value="${m.restante}">
          <input maxlength="200" placeholder="Por qué: se endureció, se contaminó…" aria-label="Motivo de la baja">
          <button type="button" class="btn btn-salida" style="min-height:40px" data-baja-ok="${m.id}">Dar de baja</button>
        </div></li>`).join("")}</ul>` : "";
}

mz("guardadas").addEventListener("click", async e => {
  const abrir = e.target.dataset.baja, confirmar = e.target.dataset.bajaOk;
  if (abrir) {
    const f = mz("guardadas").querySelector(`[data-baja-form="${abrir}"]`);
    f.hidden = !f.hidden;
    if (!f.hidden) f.querySelectorAll("input")[1].focus();
  }
  if (confirmar) {
    const f = mz("guardadas").querySelector(`[data-baja-form="${confirmar}"]`);
    const [peso, motivo] = f.querySelectorAll("input");
    e.target.disabled = true;
    const r = await enviar(`/mezclas/${confirmar}/baja`, { peso: parseFloat(peso.value) || 0, motivo: motivo.value.trim() });
    e.target.disabled = false;
    if (!r.ok) { mz("error").textContent = r.datos.detail; return; }
    mz("error").textContent = "";
    aviso(`Baja registrada en ${r.datos.codigo}`, { texto: `Quedan ${num(r.datos.restante)} kg.`, tipo: "exito" });
    mezclaDe.mezclas = (await (await api(`/productos/${mezclaDe.producto.id}/mezclas`)).json());
    dibujarGuardadas();
    if (mov?.producto.id === mezclaDe.producto.id) cargarMezclas(mov.producto);
    cargar();
  }
});

document.getElementById("form-mezcla").addEventListener("submit", async e => {
  e.preventDefault();
  mz("error").textContent = "";
  const insumos = [...mz("insumos").querySelectorAll("[data-mz]")].map(i => ({
    insumo_id: Number(i.dataset.mz), cantidad: Math.max(parseFloat(i.value) || 0, 0) }));
  if (!insumos.some(i => i.cantidad > 0)) { mz("error").textContent = "Indica cuánto se echó de por lo menos un insumo."; return; }
  const peso = parseFloat(mz("peso").value) || 0;
  if (peso <= 0) { mz("error").textContent = "Indica cuántos kg de mezcla se separaron."; return; }
  const datos = { peso, insumos, nota: mz("nota").value.trim() };
  if (varios()) datos.almacen_insumos_id = Number(mz("alm").value) || null;
  mz("ok").disabled = true;
  const r = await enviar(`/productos/${mezclaDe.producto.id}/mezclas`, datos);
  mz("ok").disabled = false;
  if (!r.ok) { mz("error").textContent = r.datos.detail; return; }
  dlgMezcla.close();
  aviso(`Mezcla ${r.datos.codigo} registrada`, {
    texto: `${num(r.datos.peso)} kg guardados para agregar a otros lotes. Se descontó ` +
      r.datos.consumos.map(c => `${num(c.cantidad)} ${c.unidad} de ${c.nombre}`).join(", ") + ".",
    tipo: "exito", ms: 9000 });
  if (mov?.producto.id === mezclaDe.producto.id && dlgMov.open) cargarMezclas(mov.producto);
  cargar();
});

document.getElementById("mov-mz-nueva").addEventListener("click", () => abrirMezclas(mov.producto));

// Botón «Usar en producción» de la sección del inventario: abre la producción con esa mezcla marcada
function usarMezcla(productoId, mezclaId) {
  abrirMov(productoId, "entrada");
  mov.mezclaPreferida = mezclaId;
}
