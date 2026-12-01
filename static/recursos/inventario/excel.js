// Inventario — Importar productos desde Excel.
// Se carga como script normal (no módulo): comparte variables y funciones con los demás archivos de
// esta carpeta, que index.html carga en orden.

// ---------- Importar desde Excel ----------
const dlgImportar = document.getElementById("dlg-importar");
const imp = id => document.getElementById("imp-" + id);
let archivoImportar = null;   // { nombre, archivo (base64) }

function abrirImportar() {
  archivoImportar = null;
  imp("inicio").hidden = false;
  imp("revision").hidden = imp("acciones").hidden = true;
  imp("error").textContent = "";
  imp("mis-productos").hidden = !productos.length;
  dlgImportar.showModal();
}
campo("btn-importar").onclick = abrirImportar;
imp("elegir").onclick = imp("otro").onclick = () => imp("archivo").click();

const leerBase64 = archivo => new Promise((ok, mal) => {
  const lector = new FileReader();
  lector.onload = () => ok(lector.result.split(",", 2)[1] || "");
  lector.onerror = () => mal(new Error("No se pudo leer el archivo"));
  lector.readAsDataURL(archivo);
});

imp("archivo").onchange = async e => {
  const archivo = e.target.files[0];
  e.target.value = "";
  if (!archivo) return;
  imp("error").textContent = "";
  if (archivo.size > 5_000_000) { imp("error").textContent = "El archivo pesa más de 5 MB."; return; }
  archivoImportar = { nombre: archivo.name, archivo: await leerBase64(archivo) };
  imp("elegir").disabled = true;
  imp("elegir").textContent = "Revisando…";
  const r = await enviar("/productos/importar", { ...archivoImportar, confirmar: false });
  imp("elegir").disabled = false;
  imp("elegir").textContent = "Elegir archivo";
  if (!r.ok) { imp("error").textContent = r.datos.detail; return; }
  mostrarRevision(r.datos, archivo.name);
};

const ETIQUETA_ACCION = {
  error: ["agotado", "Con errores"], nuevo: ["nuevo", "Nuevo"], actualizar: ["bajo", "Se actualiza"], igual: ["nada", "Sin cambios"],
};
const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;

function mostrarRevision(d, nombre) {
  const c = d.cuenta;
  imp("inicio").hidden = true;
  imp("revision").hidden = imp("acciones").hidden = false;
  imp("nombre").textContent = `Archivo: ${nombre}`;
  imp("cuenta").innerHTML = [
    c.nuevo && `<span class="pastilla nuevo">${plural(c.nuevo, "nuevo", "nuevos")}</span>`,
    c.actualizar && `<span class="pastilla bajo">${plural(c.actualizar, "se actualiza", "se actualizan")}</span>`,
    c.igual && `<span class="pastilla nada">${plural(c.igual, "sin cambios", "sin cambios")}</span>`,
    c.error && `<span class="pastilla agotado">${plural(c.error, "fila con errores", "filas con errores")}</span>`,
  ].filter(Boolean).join("") || '<span class="pastilla nada">El archivo no tiene productos</span>';
  imp("proveedores").hidden = !d.proveedores_nuevos.length;
  imp("proveedores").textContent = d.proveedores_nuevos.length
    ? `Proveedores nuevos que se crearán: ${d.proveedores_nuevos.join(", ")}.` : "";

  // Primero lo que hay que corregir; las filas sin cambios no se listan
  const orden = { error: 0, nuevo: 1, actualizar: 2 };
  const filas = d.filas.filter(f => f.accion !== "igual").sort((a, b) => orden[a.accion] - orden[b.accion] || a.fila - b.fila);
  const MAX = 300;
  imp("lista").innerHTML = filas.slice(0, MAX).map(f => {
    const [clase, texto] = ETIQUETA_ACCION[f.accion];
    const detalle = [
      ...f.errores.map(t => `<li class="mal">${esc(t)}</li>`),
      ...f.cambios.map(t => `<li>${esc(t)}</li>`),
      ...f.notas.map(t => `<li>${esc(t)}</li>`),
    ];
    return `<li><div class="imp-fila"><span class="codigo">Fila ${f.fila}</span><b>${esc(f.codigo || "(sin código)")}</b>
      <span>${esc(f.nombre)}</span><span class="pastilla ${clase}">${texto}</span></div>
      ${detalle.length ? `<ul class="imp-detalle">${detalle.join("")}</ul>` : ""}</li>`;
  }).join("") + (filas.length > MAX ? `<li class="tenue">… y ${filas.length - MAX} filas más.</li>` : "");
  imp("lista").hidden = !filas.length;
  imp("igual").hidden = !c.igual || filas.length > 0;
  imp("igual").textContent = "Todos los productos del archivo ya están igual en la app.";

  const ok = imp("ok");
  const total = c.nuevo + c.actualizar;
  ok.disabled = !!c.error || !total;
  ok.textContent = total ? `Importar ${plural(total, "producto", "productos")}` : "Importar";
  imp("error").textContent = c.error
    ? "Corrige las filas con errores en el Excel y vuelve a subirlo. Mientras haya errores no se guarda nada." : "";
}

imp("ok").onclick = async () => {
  const ok = imp("ok");
  ok.disabled = true;
  ok.textContent = "Importando…";
  const r = await enviar("/productos/importar", { ...archivoImportar, confirmar: true });
  if (!r.ok) {
    imp("error").textContent = r.datos.detail;
    ok.textContent = "Importar";
    return;
  }
  dlgImportar.close();
  const c = r.datos.cuenta;
  aviso("Importación lista", {
    texto: [c.nuevo && plural(c.nuevo, "producto nuevo", "productos nuevos"),
            c.actualizar && plural(c.actualizar, "actualizado", "actualizados")].filter(Boolean).join(" y ") + ".",
    tipo: "exito", ms: 6000,
  });
  cargar();
  cargarProveedores();
};
