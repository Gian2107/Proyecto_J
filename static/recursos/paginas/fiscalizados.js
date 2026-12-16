// Código de la página fiscalizados.html. Va en su propio archivo (no dentro del HTML) para que la política de
// seguridad no tenga que permitir código escrito dentro de las páginas.

// Más decimales que en el resto de la app: aquí se cuadran kilos con lo declarado
const cant = n => Number(n || 0).toLocaleString("es", { maximumFractionDigits: 3 });
const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
let datos = null;
// Si la producción se registró en cajas: «162 Caja» y debajo «972 pote»
function enUnidad(p, cantidad) {
  const base = `${cant(cantidad)} <span class="u">${esc(p.unidad)}</span>`;
  if (!p.presentacion || !p.cantidad_presentacion) return base;
  const factor = p.cantidad / p.cantidad_presentacion;
  return `${cant(cantidad / factor)} <span class="u">${esc(p.presentacion.split(" (")[0])}</span><span class="cod">${base}</span>`;
}

function mes(desplazar) {
  const hoy = new Date();
  const ini = new Date(hoy.getFullYear(), hoy.getMonth() + desplazar, 1);
  const fin = desplazar === 0 ? hoy : new Date(hoy.getFullYear(), hoy.getMonth() + desplazar + 1, 0);
  document.getElementById("desde").value = iso(ini);
  document.getElementById("hasta").value = iso(fin);
  cargar();
}

let pedido = 0;
async function cargar() {
  const desde = document.getElementById("desde").value, hasta = document.getElementById("hasta").value;
  if (!desde || !hasta) return;
  const mio = ++pedido;
  const r = await api(`/reportes/fiscalizados?desde=${desde}&hasta=${hasta}`);
  const d = await r.json();
  if (mio !== pedido) return;
  if (!r.ok) { document.getElementById("contenido").innerHTML = `<div class="vacio"><strong>${esc(d.detail)}</strong></div>`; return; }
  datos = d;
  dibujar();
}

function dibujar() {
  const caja = document.getElementById("contenido");
  if (!datos.insumos.length) {
    caja.innerHTML = `<div class="vacio"><strong>Ningún insumo está marcado como fiscalizado</strong>
      Edita el insumo (por ejemplo, soda cáustica) y marca «Insumo fiscalizado».</div>`;
    return;
  }
  const nombre = Object.fromEntries(datos.insumos.map(i => [String(i.id), i]));
  caja.innerHTML = `
    <div class="tabla-caja"><table class="fisc">
      <thead><tr><th>Insumo</th><th>Stock inicial</th><th>Compras</th><th>Otras entradas</th>
        <th>Consumo en producción</th><th>Otras salidas</th><th>Stock final</th><th>En reprocesos</th></tr></thead>
      <tbody>${datos.insumos.map(i => `
        <tr><td><span class="nom">${esc(i.nombre)}</span><span class="cod">${esc(i.codigo)} · ${esc(i.unidad)}</span></td>
          <td>${cant(i.stock_inicial)}</td><td>${cant(i.compras)}</td><td>${cant(i.otras_entradas)}</td>
          <td><strong>${cant(i.consumo)}</strong></td><td>${cant(i.otras_salidas)}</td>
          <td><strong>${cant(i.stock_final)}</strong></td><td class="rep">${cant(i.reprocesado)}</td></tr>`).join("")}
      </tbody></table></div>
    <p class="explica"><strong>Consumo en producción</strong> es la materia prima nueva que salió del inventario.
      <strong>En reprocesos</strong> es la que ya venía dentro de las unidades con fallas que se agregaron a un lote nuevo:
      se descontó cuando se fabricó el lote original, así que no se suma al consumo ni vuelve a salir.
      Stock inicial + compras + otras entradas − consumo − otras salidas = stock final.</p>

    <section class="seccion">
      <h2>Producciones del período</h2>
      <p class="sub">Cuánto de cada insumo fiscalizado llevó cada lote: nuevo y reprocesado.</p>
      ${datos.producciones.length ? `<div class="tabla-caja"><table class="fisc">
        <thead><tr><th>Producción</th><th>Fecha</th><th>Cantidad</th><th>Reprocesado</th>
          ${datos.insumos.map(i => `<th>${esc(i.nombre)}<br><span class="u">nuevo · reprocesado</span></th>`).join("")}</tr></thead>
        <tbody>${datos.producciones.map(p => `
          <tr><td><span class="nom">${esc(p.producto)}</span><span class="cod">${p.mezcla ? "Mezcla separada " + esc(p.mezcla) : p.lote ? "Lote " + esc(p.lote) : "Sin lote"}</span></td>
            <td>${esc(p.fecha)}</td><td>${p.mezcla ? "Sin terminar" : enUnidad(p, p.cantidad)}</td>
            <td>${p.reprocesado ? enUnidad(p, p.reprocesado) : "—"}</td>
            ${datos.insumos.map(i => { const x = p.insumos[String(i.id)];
              return `<td>${x ? `${cant(x.nuevo)}${x.reprocesado ? ` · <span class="rep">${cant(x.reprocesado)}</span>` : ""}` : "—"}</td>`; }).join("")}</tr>`).join("")}
        </tbody></table></div>` : `<p class="tenue">No hubo producciones con insumos fiscalizados en este período.</p>`}
    </section>`;
}

document.getElementById("desde").addEventListener("change", cargar);
document.getElementById("hasta").addEventListener("change", cargar);
document.querySelectorAll("[data-mes]").forEach(b => b.addEventListener("click", () => mes(Number(b.dataset.mes))));
document.getElementById("btn-imprimir").onclick = () => window.print();
document.getElementById("btn-exportar").onclick = () => {
  if (!datos) return;
  descargarCSV(`fiscalizados_${datos.desde}_${datos.hasta}.csv`,
    ["Código", "Insumo", "Unidad", "Stock inicial", "Compras", "Otras entradas", "Consumo en producción",
     "Otras salidas", "Stock final", "En reprocesos (ya descontado antes)"],
    datos.insumos.map(i => [i.codigo, i.nombre, i.unidad, i.stock_inicial, i.compras, i.otras_entradas,
                            i.consumo, i.otras_salidas, i.stock_final, i.reprocesado]));
};

montarMarco("reportes").then(() => {
  mes(0);
  conectarEnVivo(cargar, cargar);
});
