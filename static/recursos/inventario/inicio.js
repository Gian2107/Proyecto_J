// Inventario — Arranque de la pantalla.
// Se carga como script normal (no módulo): comparte variables y funciones con los demás archivos de
// esta carpeta, que index.html carga en orden.

// ---------- Inicio ----------
function alertaStock(m) {
  aviso(m.estado === "agotado" ? `${m.producto} se agotó` : `${m.producto} quedó bajo el mínimo`, {
    texto: m.estado === "agotado"
      ? `${m.codigo}. Hay que reponerlo.`
      : `${m.codigo}. Quedan ${num(m.stock)} ${m.unidad}, el mínimo es ${num(m.stock_minimo)}.`,
    tipo: m.estado === "agotado" ? "agotado" : "alerta",
    ms: 10000,
  });
}

montarMarco("inventario").then(yo => {
  esAdmin = yo.rol === "admin";
  if (yo.dias_atras) DIAS_ATRAS = yo.dias_atras;
  cargarProveedores();
  cargarAlm();
  if (esAdmin) {
    document.getElementById("btn-nuevo").hidden = false;
    document.getElementById("btn-conteo").hidden = false;
    document.getElementById("btn-importar").hidden = false;
  }
  conectarEnVivo(m => m.evento === "alerta_stock" ? alertaStock(m) : cargar(), cargar);
  // Desde Órdenes de compra › Recibir
  const orden = new URLSearchParams(location.search).get("orden");
  if (orden && esAdmin) recibirOrden(orden);
});
