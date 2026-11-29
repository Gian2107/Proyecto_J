// Gráficos en SVG, sin librerías. Usan los colores de app.css (--graf-*).

const MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
const DIAS = ["dom", "lun", "mar", "mié", "jue", "vie", "sáb"];

// "2026-11-03" -> Date local (sin desfase de zona horaria)
const aFecha = iso => {
  const [a, m, d] = iso.slice(0, 10).split("-").map(Number);
  const f = new Date(a, m - 1, d);
  if (iso.length > 10) f.setHours(Number(iso.slice(11, 13)), Number(iso.slice(14, 16)));
  return f;
};
const fechaCorta = f => `${f.getDate()} ${MESES[f.getMonth()]}`;
const fechaLarga = f => `${DIAS[f.getDay()]} ${f.getDate()} ${MESES[f.getMonth()]}`;
const hora = f => String(f.getHours()).padStart(2, "0") + ":" + String(f.getMinutes()).padStart(2, "0");

// Número "redondo" para el tope del eje
function tope(v) {
  if (v <= 5) return Math.max(1, Math.ceil(v));
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const k of [1, 2, 2.5, 5, 10]) if (v <= k * p) return k * p;
  return 10 * p;
}

// Barra con 4px redondeados solo en la punta (arriba o abajo)
function barra(x, y0, ancho, alto, haciaArriba) {
  if (alto <= 0) return "";
  const r = Math.min(4, alto, ancho / 2);
  if (haciaArriba) {
    const y = y0 - alto;
    return `M${x},${y0}V${y + r}Q${x},${y} ${x + r},${y}H${x + ancho - r}Q${x + ancho},${y} ${x + ancho},${y + r}V${y0}Z`;
  }
  const y = y0 + alto;
  return `M${x},${y0}V${y - r}Q${x},${y} ${x + r},${y}H${x + ancho - r}Q${x + ancho},${y} ${x + ancho},${y - r}V${y0}Z`;
}

function prepararCaja(caja) {
  caja.classList.add("graf");
  let tip = caja.querySelector(".graf-tip");
  if (!tip) {
    tip = document.createElement("div");
    tip.className = "graf-tip";
    tip.hidden = true;
    caja.appendChild(tip);
  }
  return tip;
}

function mostrarTip(caja, tip, html, x, y) {
  tip.innerHTML = html;
  tip.hidden = false;
  const w = tip.offsetWidth, cw = caja.clientWidth;
  tip.style.left = Math.max(0, Math.min(cw - w, x - w / 2)) + "px";
  tip.style.top = Math.max(0, y - tip.offsetHeight - 10) + "px";
}

// Redibuja al cambiar el ancho de la caja
// (un solo observador por caja; los datos nuevos reemplazan la función de dibujo)
function alCambiarAncho(caja, dibujar) {
  caja._dibujar = dibujar;
  if (caja._observador) { dibujar(); return; }
  let ancho = 0;
  caja._observador = new ResizeObserver(() => {
    if (caja.clientWidth !== ancho) { ancho = caja.clientWidth; caja._dibujar(); }
  });
  caja._observador.observe(caja);
}

// ---------- Entradas arriba, salidas abajo, una columna por día ----------
function graficoMovimientos(caja, dias) {
  const tip = prepararCaja(caja);
  const dibujar = () => {
    const W = caja.clientWidth, H = 240;
    if (!W) return;   // oculto (otra pestaña): se dibuja cuando vuelva a verse
    const m = { izq: 30, der: 6, arr: 18, aba: 30 };
    const pw = W - m.izq - m.der, ph = H - m.arr - m.aba;
    const n = dias.length, banda = pw / n;
    const ancho = Math.min(24, Math.max(4, banda * 0.62));
    const max = tope(Math.max(1, ...dias.map(d => Math.max(d.entradas, d.salidas))));
    const cero = m.arr + ph / 2, esc = (ph / 2) / max;

    const iMaxE = dias.reduce((a, d, i) => d.entradas > dias[a].entradas ? i : a, 0);
    const iMaxS = dias.reduce((a, d, i) => d.salidas > dias[a].salidas ? i : a, 0);
    const cadaCuanto = banda >= 34 ? 1 : banda >= 18 ? 2 : Math.ceil(36 / banda);

    let s = "";
    // Guías: tope de entradas, cero y tope de salidas
    for (const [y, t] of [[m.arr, max], [cero, 0], [m.arr + ph, max]]) {
      s += `<line x1="${m.izq}" x2="${W - m.der}" y1="${y}" y2="${y}" class="${t === 0 ? "graf-cero" : "graf-guia"}"/>`;
      s += `<text x="${m.izq - 8}" y="${y + 4}" class="graf-eje" text-anchor="end">${t}</text>`;
    }
    dias.forEach((d, i) => {
      const x = m.izq + banda * i + (banda - ancho) / 2;
      const f = aFecha(d.fecha);
      // 1px menos para dejar el hueco de 2px con la línea del cero
      s += `<path d="${barra(x, cero - 1, ancho, d.entradas * esc - 1, true)}" class="graf-entrada"/>`;
      s += `<path d="${barra(x, cero + 1, ancho, d.salidas * esc - 1, false)}" class="graf-salida"/>`;
      if (i === iMaxE && d.entradas)
        s += `<text x="${x + ancho / 2}" y="${cero - d.entradas * esc - 6}" class="graf-valor" text-anchor="middle">${d.entradas}</text>`;
      if (i === iMaxS && d.salidas)
        s += `<text x="${x + ancho / 2}" y="${cero + d.salidas * esc + 15}" class="graf-valor" text-anchor="middle">${d.salidas}</text>`;
      if ((n - 1 - i) % cadaCuanto === 0) {
        const etq = i === n - 1 ? "Hoy" : (f.getDate() === 1 || i < cadaCuanto ? fechaCorta(f) : f.getDate());
        s += `<text x="${m.izq + banda * i + banda / 2}" y="${H - 8}" class="graf-eje" text-anchor="middle">${etq}</text>`;
      }
      s += `<rect x="${m.izq + banda * i}" y="${m.arr}" width="${banda}" height="${ph}" class="graf-zona" data-i="${i}"/>`;
    });

    caja.querySelector("svg")?.remove();
    caja.insertAdjacentHTML("afterbegin",
      `<svg width="${W}" height="${H}" role="img" aria-label="Entradas y salidas por día">${s}</svg>`);

    const svg = caja.querySelector("svg");
    const activar = ev => {
      const z = ev.target.closest(".graf-zona");
      svg.querySelectorAll(".graf-zona.activa").forEach(e => e !== z && e.classList.remove("activa"));
      if (!z) { tip.hidden = true; return; }
      z.classList.add("activa");
      const d = dias[z.dataset.i];
      const cx = Number(z.getAttribute("x")) + banda / 2;
      mostrarTip(caja, tip, `<strong>${fechaLarga(aFecha(d.fecha))}</strong>
        <span><i class="clave-color entrada"></i>${d.entradas} ${d.entradas === 1 ? "entrada" : "entradas"}</span>
        <span><i class="clave-color salida"></i>${d.salidas} ${d.salidas === 1 ? "salida" : "salidas"}</span>`,
        cx, cero - d.entradas * esc);
    };
    svg.addEventListener("pointermove", activar);
    svg.addEventListener("pointerdown", activar);
    svg.addEventListener("pointerleave", () => {
      tip.hidden = true;
      svg.querySelectorAll(".graf-zona.activa").forEach(e => e.classList.remove("activa"));
    });
  };
  alCambiarAncho(caja, dibujar);
}

// ---------- Evolución del stock de un producto ----------
function graficoStock(caja, serie, minimo, unidad) {
  const tip = prepararCaja(caja);
  if (!serie.length) {
    caja.innerHTML = `<div class="vacio"><strong>Sin movimientos todavía</strong>El gráfico aparecerá con la primera entrada.</div>`;
    return;
  }
  // El escalón final llega hasta ahora
  const puntos = serie.map(p => ({ f: aFecha(p.fecha), v: p.stock }));
  const ahora = new Date();
  const dibujar = () => {
    const W = caja.clientWidth, H = 200;
    if (!W) return;   // oculto (otra pestaña): se dibuja cuando vuelva a verse
    const m = { izq: 34, der: 56, arr: 16, aba: 26 };
    const pw = W - m.izq - m.der, ph = H - m.arr - m.aba;
    const t0 = puntos[0].f.getTime(), t1 = Math.max(ahora.getTime(), t0 + 3600e3);
    const max = tope(Math.max(minimo, ...puntos.map(p => p.v)) * 1.1);
    const X = t => m.izq + (t - t0) / (t1 - t0) * pw;
    const Y = v => m.arr + ph - (v / max) * ph;

    let linea = `M${X(t0)},${Y(puntos[0].v)}`;
    for (let i = 1; i < puntos.length; i++) {
      const x = X(puntos[i].f.getTime());
      linea += `H${x}V${Y(puntos[i].v)}`;
    }
    linea += `H${X(t1)}`;
    const ultimo = puntos[puntos.length - 1];
    // Si el valor final queda cerca de la línea del mínimo, cada etiqueta va a un lado
    const cerca = minimo > 0 && Math.abs(Y(ultimo.v) - Y(minimo)) < 18;
    const arriba = ultimo.v >= minimo;
    const yEtq = cerca ? (arriba ? Y(minimo) - 12 : Y(minimo) + 18) : Y(ultimo.v) + 4;
    const yMin = cerca ? (arriba ? Y(minimo) + 16 : Y(minimo) - 6) : Y(minimo) + 4;

    let s = "";
    for (const v of [0, max / 2, max]) {
      s += `<line x1="${m.izq}" x2="${W - m.der}" y1="${Y(v)}" y2="${Y(v)}" class="graf-guia"/>`;
      s += `<text x="${m.izq - 8}" y="${Y(v) + 4}" class="graf-eje" text-anchor="end">${num(v)}</text>`;
    }
    s += `<path d="${linea}V${Y(0)}H${X(t0)}Z" class="graf-area"/>`;
    if (minimo > 0) {
      s += `<line x1="${m.izq}" x2="${W - m.der}" y1="${Y(minimo)}" y2="${Y(minimo)}" class="graf-minimo"/>`;
      s += `<text x="${W - m.der + 6}" y="${yMin}" class="graf-eje">Mínimo</text>`;
    }
    s += `<path d="${linea}" class="graf-linea"/>`;
    s += `<circle cx="${X(t1)}" cy="${Y(ultimo.v)}" r="4" class="graf-punto"/>`;
    s += `<text x="${W - m.der + 6}" y="${yEtq}" class="graf-valor">${num(ultimo.v)}</text>`;
    s += `<text x="${m.izq}" y="${H - 6}" class="graf-eje">${fechaCorta(puntos[0].f)}</text>`;
    s += `<text x="${X(t1)}" y="${H - 6}" class="graf-eje" text-anchor="end">Hoy</text>`;
    s += `<line class="graf-cruz" y1="${m.arr}" y2="${m.arr + ph}" visibility="hidden"/>`;
    s += `<circle class="graf-punto graf-hover" r="4" visibility="hidden"/>`;
    s += `<rect x="${m.izq}" y="${m.arr}" width="${pw}" height="${ph}" class="graf-zona-libre"/>`;

    caja.querySelector("svg")?.remove();
    caja.insertAdjacentHTML("afterbegin",
      `<svg width="${W}" height="${H}" role="img" aria-label="Evolución del stock">${s}</svg>`);

    const svg = caja.querySelector("svg");
    const cruz = svg.querySelector(".graf-cruz"), punto = svg.querySelector(".graf-hover");
    const mover = ev => {
      const r = svg.getBoundingClientRect();
      const t = t0 + (ev.clientX - r.left - m.izq) / pw * (t1 - t0);
      // Stock vigente en ese momento: el último movimiento anterior
      let i = 0;
      while (i + 1 < puntos.length && puntos[i + 1].f.getTime() <= t) i++;
      const p = puntos[i], x = X(Math.max(t0, Math.min(t1, t)));
      cruz.setAttribute("x1", x); cruz.setAttribute("x2", x);
      punto.setAttribute("cx", x); punto.setAttribute("cy", Y(p.v));
      cruz.setAttribute("visibility", "visible"); punto.setAttribute("visibility", "visible");
      mostrarTip(caja, tip, `<strong>${num(p.v)} ${esc(unidad)}</strong>
        <span>desde ${fechaCorta(p.f)}, ${hora(p.f)}</span>`, x, Y(p.v));
    };
    svg.addEventListener("pointermove", mover);
    svg.addEventListener("pointerdown", mover);
    svg.addEventListener("pointerleave", () => {
      tip.hidden = true;
      cruz.setAttribute("visibility", "hidden"); punto.setAttribute("visibility", "hidden");
    });
  };
  alCambiarAncho(caja, dibujar);
}
