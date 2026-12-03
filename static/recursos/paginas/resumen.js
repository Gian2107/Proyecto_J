// Código de la página resumen.html. Va en su propio archivo (no dentro del HTML) para que la política de
// seguridad no tenga que permitir código escrito dentro de las páginas.

let dias = 14;
let grafico = null;
const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;
const detalle = d => `
  <span><i class="clave-color entrada"></i>${plural(d.entradas, "entrada", "entradas")}</span>
  <span><i class="clave-color salida"></i>${plural(d.salidas, "salida", "salidas")}</span>`;

let pedido = 0; // solo vale la respuesta de la última consulta

async function cargar() {
  const mio = ++pedido;
  const r = await (await api("/reportes/resumen?dias=" + dias)).json();
  if (mio !== pedido) return;

  document.getElementById("k-hoy").textContent = r.hoy.entradas + r.hoy.salidas;
  document.getElementById("k-hoy-det").innerHTML = detalle(r.hoy);
  document.getElementById("k-semana").textContent = r.semana.entradas + r.semana.salidas;
  document.getElementById("k-semana-det").innerHTML = detalle(r.semana);
  document.getElementById("k-reponer").textContent = r.reponer;
  document.getElementById("k-reponer-det").textContent = r.reponer
    ? `de ${plural(r.total_productos, "producto", "productos")}. Ver cuáles`
    : !r.total_productos ? "Todavía no hay productos"
    : r.total_productos === 1 ? "El producto está sobre el mínimo" : `Los ${r.total_productos} productos están sobre el mínimo`;
  document.getElementById("k-reponer-caja").classList.toggle("alerta", r.reponer > 0);

  if (r.dinero) {
    const d = r.dinero;
    document.getElementById("dinero").hidden = false;
    document.getElementById("d-valor").textContent = soles(d.valor_inventario);
    document.getElementById("d-valor-det").innerHTML = d.productos_sin_costo
      ? `<a href="/">${d.productos_sin_costo} ${d.productos_sin_costo === 1 ? "producto no tiene" : "productos no tienen"} costo registrado</a>`
      : "Lo que costó todo lo que hay en el almacén";
    document.getElementById("d-compras-etq").textContent = `Compras de los últimos ${dias} días`;
    document.getElementById("d-compras").textContent = soles(d.compras);
    document.getElementById("d-ventas-etq").textContent = `Ventas de los últimos ${dias} días`;
    document.getElementById("d-ventas").textContent = soles(d.ventas);
  }

  graficoMovimientos(document.getElementById("graf-dias"), r.por_dia);
  document.getElementById("tabla-dias").innerHTML = r.por_dia.slice().reverse().map(d =>
    `<tr><td>${fechaLarga(aFecha(d.fecha))}</td><td>${d.entradas}</td><td>${d.salidas}</td></tr>`).join("");

  const maxMov = Math.max(1, ...r.activos.map(a => a.movimientos));
  document.getElementById("activos").innerHTML = r.activos.length ? r.activos.map(a => `
    <div title="${plural(a.entradas, "entrada", "entradas")} y ${plural(a.salidas, "salida", "salidas")}">
      <div class="activo-cab"><strong>${esc(a.nombre)}</strong><span>${plural(a.movimientos, "movimiento", "movimientos")}</span></div>
      <div class="apilada" style="width:${a.movimientos / maxMov * 100}%">
        ${a.entradas ? `<i style="flex:${a.entradas};background:var(--graf-entrada)"></i>` : ""}
        ${a.salidas ? `<i style="flex:${a.salidas};background:var(--graf-salida)"></i>` : ""}
      </div>
    </div>`).join("")
    : `<div class="vacio"><strong>Sin movimientos recientes</strong>Aquí verás los productos que más se usan.</div>`;
}

// ---------- Primeros pasos (solo administrador) ----------
const guardado = (clave, valor) => { try { if (valor === undefined) return localStorage.getItem(clave); localStorage.setItem(clave, valor); } catch (_) {} };
async function cargarPasos() {
  if (guardado("primeros_pasos_ocultos") === "1") return;
  const r = await api("/primeros-pasos");
  if (!r.ok) return;
  const e = await r.json();
  const celulares = guardado("primeros_pasos_celulares") === "1";
  const pasos = [
    ["productos", e.productos, "Carga tus productos", "Uno por uno con «Nuevo producto», o todos de una vez desde Excel.", "/"],
    ["stock", e.stock, "Anota lo que ya tienes en el almacén", "Al crear cada producto («Stock inicial») o con un conteo físico.", "/conteo"],
    ["equipo", e.equipo, "Crea las cuentas de tu equipo", "Cada operario entra con su usuario: así se sabe quién registró qué.", "/admin#usuarios"],
    ["celulares", celulares, "Conecta los celulares", "La dirección para abrir el inventario en el celular, con el mismo Wi-Fi.", "/admin#conexion"],
    ["correo", e.correo, "Activa los avisos por correo", "Te llega un correo cuando algo baja del mínimo.", "/admin#avisos"],
  ];
  const faltan = pasos.filter(p => !p[1]).length;
  const caja = document.getElementById("pasos");
  if (!faltan) { caja.hidden = true; return; }
  caja.hidden = false;
  document.getElementById("pasos-sub").textContent = faltan === pasos.length
    ? "Lo que falta para dejar tu inventario listo. Toca cada paso para hacerlo."
    : `Te ${faltan === 1 ? "falta 1 paso" : `faltan ${faltan} pasos`} para dejar tu inventario listo.`;
  document.getElementById("pasos-lista").innerHTML = pasos.map(([id, hecho, titulo, texto, enlace], i) => `
    <li><a class="paso-item ${hecho ? "hecho" : ""}" href="${enlace}" data-paso="${id}">
      <span class="paso-marca" aria-hidden="true">${hecho ? "✓" : i + 1}</span>
      <span class="paso-txt"><strong>${titulo}</strong><span>${texto}</span></span>
      ${hecho ? "" : '<span class="paso-ir">Hacerlo ›</span>'}
    </a></li>`).join("");
  document.querySelector('[data-paso="celulares"]').addEventListener("click", () => guardado("primeros_pasos_celulares", "1"));
}
document.getElementById("pasos-ocultar").onclick = () => {
  guardado("primeros_pasos_ocultos", "1");
  document.getElementById("pasos").hidden = true;
};

document.querySelectorAll("[data-dias]").forEach(b => b.addEventListener("click", () => {
  dias = Number(b.dataset.dias);
  document.querySelectorAll("[data-dias]").forEach(x => x.setAttribute("aria-pressed", x === b));
  cargar();
}));

montarMarco("resumen").then(yo => {
  const h = new Date().getHours();
  const saludo = h < 12 ? "Buenos días" : h < 19 ? "Buenas tardes" : "Buenas noches";
  document.getElementById("saludo").textContent = `${saludo}, ${yo.nombre.split(" ")[0]}. Así se movió el almacén.`;
  conectarEnVivo(m => m.evento !== "alerta_stock" && cargar(), cargar);
  cargarPasos();
});
