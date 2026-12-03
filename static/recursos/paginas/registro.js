// Código de la página registro.html. Va en su propio archivo (no dentro del HTML) para que la política de
// seguridad no tenga que permitir código escrito dentro de las páginas.

const $ = id => document.getElementById(id);
let filas = [], tipos = {}, tipo = "", pedido = 0;
const iso = f => `${f.getFullYear()}-${String(f.getMonth() + 1).padStart(2, "0")}-${String(f.getDate()).padStart(2, "0")}`;
const hace = new Date(); hace.setDate(hace.getDate() - 30);
$("desde").value = iso(hace);
$("hasta").value = iso(new Date());

async function cargar() {
  const n = ++pedido;
  const q = new URLSearchParams({ limite: 2000 });
  if ($("desde").value) q.set("desde", $("desde").value);
  if ($("hasta").value) q.set("hasta", $("hasta").value);
  if (tipo) q.set("tipo", tipo);
  const r = await api("/registro?" + q);
  if (n !== pedido) return;   // llegó una respuesta vieja
  if (r.status === 403) { location.href = "/"; return; }
  if (!r.ok) { $("lista").innerHTML = `<div class="vacio">${esc((await r.json()).detail || "No se pudo cargar")}</div>`; return; }
  const d = await r.json();
  filas = d.registro;
  tipos = d.tipos;
  dibujarTipos();
  dibujar(d.truncado);
}

function dibujarTipos() {
  $("tipos").innerHTML = [["", "Todo"], ...Object.entries(tipos)].map(([clave, nombre]) =>
    `<button class="chip" data-tipo="${clave}" aria-pressed="${clave === tipo}">${esc(nombre)}</button>`).join("");
  $("tipos").querySelectorAll("[data-tipo]").forEach(b => b.onclick = () => { tipo = b.dataset.tipo; cargar(); });
}

const visibles = () => {
  const t = $("buscar").value.trim().toLowerCase();
  return filas.filter(f => !t || (f.usuario + " " + f.descripcion + " " + f.tipo_nombre).toLowerCase().includes(t));
};

function dibujar(truncado) {
  const v = visibles();
  $("lista").innerHTML = v.length ? v.map(f => `
    <div class="fila reg-fila">
      <span class="reg-fecha">${esc(f.fecha)}</span>
      <span class="reg-usuario">${esc(f.usuario)}</span>
      <span class="reg-tipo"><span class="pastilla ${esc(f.tipo)}">${esc(f.tipo_nombre)}</span></span>
      <span class="reg-desc">${esc(f.descripcion)}</span>
    </div>`).join("") + (truncado ? '<div class="vacio">Se muestran los 2,000 más recientes. Acorta las fechas para ver el resto.</div>' : "")
    : '<div class="vacio"><strong>No hay cambios registrados</strong>Prueba con otras fechas o quita el filtro.</div>';
}

$("buscar").addEventListener("input", () => dibujar(false));
["desde", "hasta"].forEach(id => $(id).addEventListener("change", cargar));
$("btn-exportar").onclick = () => descargarCSV(`registro-cambios-${iso(new Date())}.csv`,
  ["Fecha", "Quién", "Tipo", "Qué hizo"], visibles().map(f => [f.fecha, f.usuario, f.tipo_nombre, f.descripcion]));

montarMarco("usuarios").then(cargar);
