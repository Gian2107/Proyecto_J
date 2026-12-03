// Código de la página conteo.html. Va en su propio archivo (no dentro del HTML) para que la política de
// seguridad no tenga que permitir código escrito dentro de las páginas.

const $ = id => document.getElementById(id);
const CLAVE = "conteo_borrador";
let productos = [];
let contados = {};   // producto_id -> cantidad contada (texto tal cual se escribió)
let esperados = {};  // producto_id -> stock del sistema cuando se contó
let cambiados = {};  // producto_id -> stock nuevo, si cambió mientras se contaba
let ver = "todos";
let inicio = null;
let almacenes = [];  // activos; con dos o más se cuenta un almacén a la vez
let almacen = null;  // id del almacén que se cuenta (null = hay uno solo)
const sis = p => almacen ? (p.stock_almacenes?.[almacen] || 0) : p.stock;

// ---------- Borrador en este dispositivo ----------
function guardarBorrador() {
  try {
    if (!Object.keys(contados).length) { localStorage.removeItem(CLAVE); return; }
    localStorage.setItem(CLAVE, JSON.stringify({ inicio, contados, esperados, almacen }));
  } catch (_) {}
}

function leerBorrador() {
  try { return JSON.parse(localStorage.getItem(CLAVE) || "null"); } catch (_) { return null; }
}

// ---------- Datos ----------
async function cargar() {
  productos = (await (await api("/productos")).json()).filter(p => p.activo);
  // Un producto contado cuyo stock cambió desde que se contó queda marcado para revisar
  cambiados = {};
  for (const p of productos) {
    if (p.id in contados && Math.abs(esperados[p.id] - sis(p)) > 1e-9) cambiados[p.id] = sis(p);
  }
  // Al redibujar no se pierde el campo en el que se está escribiendo
  const enfocado = document.activeElement?.dataset?.contar;
  dibujar();
  if (enfocado) document.querySelector(`[data-contar="${enfocado}"]`)?.focus();
}

const valor = id => contados[id] === undefined || contados[id] === "" ? null : Number(contados[id]);
const diferencia = p => valor(p.id) === null ? null : valor(p.id) - (esperados[p.id] ?? sis(p));

function dibujar() {
  const texto = $("buscar").value.toLowerCase();
  const visibles = productos.filter(p => {
    const d = diferencia(p);
    const pasa = ver === "todos" ? true
      : ver === "pendientes" ? valor(p.id) === null
      : d !== null && Math.abs(d) > 1e-9;
    return pasa && (p.codigo + " " + p.nombre).toLowerCase().includes(texto);
  });

  const lista = $("lista");
  if (!visibles.length) {
    lista.innerHTML = `<div class="vacio"><strong>${
      ver === "pendientes" ? "Ya contaste todo" : ver === "diferencias" ? "Sin diferencias por ahora" : "Ningún producto coincide"}</strong>${
      ver === "pendientes" ? "Revisa y aplica el conteo." : ""}</div>`;
  } else {
    lista.innerHTML = visibles.map(p => {
      const esperado = esperados[p.id] ?? sis(p);
      return `
      <div class="fila linea ${valor(p.id) !== null ? "contada" : ""} ${p.id in cambiados ? "cambio" : ""}" data-id="${p.id}">
        <div class="l-info"><span class="codigo">${esc(p.codigo)}</span><br><span class="l-nombre">${esc(p.nombre)}</span></div>
        <div class="l-sistema"><span class="l-etq">En el sistema</span><span class="cifra">${num(esperado)}</span><span class="unidad">${esc(p.unidad)}</span></div>
        <label class="l-contado"><span class="l-etq">Contado</span>
          <input type="number" inputmode="decimal" min="0" step="any" placeholder="—"
                 value="${contados[p.id] ?? ""}" data-contar="${p.id}" aria-label="Cantidad contada de ${esc(p.nombre)}"></label>
        <div class="l-dif" id="dif-${p.id}">${textoDiferencia(p)}</div>
        ${p.id in cambiados ? `<div class="l-aviso">Mientras contabas cambió: ahora el sistema tiene ${num(cambiados[p.id])} ${esc(p.unidad)}.
          Vuelve a contarlo o confirma tu cantidad escribiéndola de nuevo.</div>` : ""}
      </div>`;
    }).join("");
  }
  actualizarProgreso();
}

function textoDiferencia(p) {
  const d = diferencia(p);
  if (d === null) return '<span class="l-etq">Diferencia</span>Sin contar';
  if (Math.abs(d) < 1e-9) return '<span class="l-etq">Diferencia</span><span class="igual">✓ Coincide</span>';
  return `<span class="l-etq">Diferencia</span><span class="cifra">${d > 0 ? "+" : "−"}${num(Math.abs(d))}</span> ${esc(p.unidad)} ${d > 0 ? "de más" : "de menos"}`;
}

function actualizarProgreso() {
  const hechos = productos.filter(p => valor(p.id) !== null);
  const conDif = hechos.filter(p => Math.abs(diferencia(p)) > 1e-9).length;
  const total = productos.length;
  $("progreso-texto").innerHTML = `<strong>${hechos.length} de ${total}</strong> contados` +
    (conDif ? `, ${conDif} con diferencia` : hechos.length ? ", todos coinciden" : "");
  $("progreso-barra").style.width = total ? (hechos.length / total * 100) + "%" : "0%";
  const pendientesCambio = Object.keys(cambiados).length;
  $("btn-revisar").disabled = !hechos.length || pendientesCambio > 0;
  $("btn-revisar").title = pendientesCambio ? "Primero revisa los productos marcados en ámbar" : "";
}

// Escribir una cantidad
$("lista").addEventListener("input", e => {
  const input = e.target.closest("[data-contar]");
  if (!input) return;
  const id = Number(input.dataset.contar);
  const p = productos.find(x => x.id === id);
  if (!inicio) inicio = new Date().toISOString();
  if (input.value === "") {
    delete contados[id]; delete esperados[id];
  } else {
    contados[id] = input.value;
    // Si el stock cambió, al escribir de nuevo se toma el valor actual del sistema
    if (!(id in esperados) || id in cambiados) {
      esperados[id] = sis(p);
      if (id in cambiados) { delete cambiados[id]; dibujar(); setTimeout(() => document.querySelector(`[data-contar="${id}"]`)?.focus(), 0); }
    }
  }
  const fila = input.closest(".linea");
  fila.classList.toggle("contada", input.value !== "");
  $("dif-" + id).innerHTML = textoDiferencia(p);
  guardarBorrador();
  actualizarProgreso();
});

// Enter pasa al siguiente producto, como en una planilla
$("lista").addEventListener("keydown", e => {
  if (e.key !== "Enter" || !e.target.matches("[data-contar]")) return;
  e.preventDefault();
  const todos = [...document.querySelectorAll("[data-contar]")];
  const sig = todos[todos.indexOf(e.target) + 1];
  if (sig) sig.focus(); else e.target.blur();
});

$("buscar").addEventListener("input", dibujar);
document.querySelectorAll("[data-ver]").forEach(b => b.addEventListener("click", () => {
  ver = b.dataset.ver;
  document.querySelectorAll("[data-ver]").forEach(x => x.setAttribute("aria-pressed", x === b));
  dibujar();
}));

$("btn-descartar").onclick = () => {
  contados = {}; esperados = {}; cambiados = {}; inicio = null;
  guardarBorrador();
  $("borrador").hidden = true;
  dibujar();
};

// ---------- Revisar y aplicar ----------
const dlg = $("dlg-revisar");

$("btn-revisar").onclick = () => {
  const hechos = productos.filter(p => valor(p.id) !== null);
  const conDif = hechos.filter(p => Math.abs(diferencia(p)) > 1e-9);
  $("rev-texto").textContent = conDif.length
    ? `Contaste ${hechos.length} ${hechos.length === 1 ? "producto" : "productos"}. Estos ${conDif.length} se van a ajustar; cada ajuste queda en el historial.`
    : `Contaste ${hechos.length} ${hechos.length === 1 ? "producto" : "productos"} y todos coinciden con el sistema. No hace falta ajustar nada.`;
  $("rev-lista").innerHTML = conDif.map(p => {
    const d = diferencia(p);
    return `<li><span class="nombre">${esc(p.nombre)}</span>
      <span class="de-a">${num(esperados[p.id])} → ${num(valor(p.id))} ${esc(p.unidad)}</span>
      <span class="ajuste ${d > 0 ? "mas" : "menos"}">${d > 0 ? "+" : "−"}${num(Math.abs(d))}</span></li>`;
  }).join("");
  $("rev-lista").hidden = !conDif.length;
  $("rev-ok").textContent = conDif.length
    ? `Aplicar ${conDif.length} ${conDif.length === 1 ? "ajuste" : "ajustes"}` : "Terminar conteo";
  $("rev-error").textContent = "";
  dlg.showModal();
};

$("form-revisar").addEventListener("submit", async e => {
  e.preventDefault();
  const lineas = productos.filter(p => valor(p.id) !== null)
    .map(p => ({ producto_id: p.id, contado: valor(p.id), esperado: esperados[p.id] }));
  $("rev-ok").disabled = true;
  const r = await enviar("/conteo", { lineas, nota: $("rev-nota").value, almacen_id: almacen });
  $("rev-ok").disabled = false;
  if (!r.ok) {
    const d = r.datos.detail;
    if (d && d.cambios) {
      // Alguien registró movimientos mientras se contaba: marcar esos productos
      dlg.close();
      d.cambios.forEach(c => { cambiados[c.producto_id] = c.actual; });
      await cargar();
      aviso("Hay productos para revisar", { texto: d.mensaje, tipo: "alerta", ms: 9000 });
      return;
    }
    $("rev-error").textContent = typeof d === "string" ? d : "No se pudo aplicar el conteo";
    return;
  }
  dlg.close();
  contados = {}; esperados = {}; cambiados = {}; inicio = null;
  guardarBorrador();
  $("borrador").hidden = true;
  aviso("Conteo aplicado", {
    texto: r.datos.ajustados
      ? `Se ajustaron ${r.datos.ajustados} de ${r.datos.contados} productos contados. Están en el historial.`
      : `Los ${r.datos.contados} productos contados coincidían con el sistema.`,
    tipo: "exito", ms: 7000 });
  await cargar();
});

document.querySelectorAll("[data-cerrar]").forEach(b =>
  b.addEventListener("click", () => b.closest("dialog").close()));

// ---------- Inicio ----------
const borrador = leerBorrador();
if (borrador && Object.keys(borrador.contados || {}).length) {
  contados = borrador.contados; esperados = borrador.esperados || {}; inicio = borrador.inicio;
  almacen = borrador.almacen || null;
  const f = new Date(inicio);
  $("borrador-texto").textContent =
    `Retomando el conteo empezado el ${f.toLocaleDateString("es")} a las ${f.toLocaleTimeString("es", { hour: "2-digit", minute: "2-digit" })}` +
    ` (${Object.keys(contados).length} productos contados).`;
  $("borrador").hidden = false;
}

// En vivo: si alguien mueve stock, se recalcula qué productos cambiaron
async function prepararAlmacenes() {
  almacenes = (await cargarAlmacenes()).filter(a => a.activo);
  $("alm-caja").hidden = almacenes.length < 2;
  if (almacenes.length < 2) { almacen = null; return; }
  if (!almacenes.some(a => a.id === almacen)) almacen = almacenes[0].id;
  $("alm-sel").innerHTML = almacenes.map(a => `<option value="${a.id}">${esc(a.nombre)}</option>`).join("");
  $("alm-sel").value = almacen;
}
$("alm-sel").addEventListener("change", () => {
  const nuevo = Number($("alm-sel").value);
  if (Object.keys(contados).length &&
      !confirm("Ya contaste productos en este almacén. Si cambias de almacén, ese conteo se descarta. ¿Cambiar?")) {
    $("alm-sel").value = almacen;
    return;
  }
  contados = {}; esperados = {}; cambiados = {}; inicio = null; almacen = nuevo;
  guardarBorrador();
  $("borrador").hidden = true;
  dibujar();
});

montarMarco("inventario").then(prepararAlmacenes).then(() => conectarEnVivo(m => m.evento !== "alerta_stock" && cargar(), cargar));
