"""Demostración en línea: una copia de la app con datos de ejemplo, publicada con un túnel de Cloudflare.

    .\\venv\\Scripts\\python.exe herramientas\\demo.py          (o doble clic en demo_en_linea.bat)

1. Arma desde cero una base de ejemplo en la carpeta demo/ (una fábrica de productos de limpieza:
   insumos, productos terminados, recetas, lotes, dos almacenes y un mes de movimientos).
   Cada vez empieza limpia: lo que haga el cliente en la demo no queda.
2. Arranca la app con esa base en el puerto 8001 (la app real del puerto 8000 no se toca).
3. Abre un túnel con cloudflared y muestra el link para enviar, con los usuarios de prueba.
   Ctrl + C apaga la demo y el túnel.

Nunca usa los datos reales: la base, las copias y el correo de la demo están en demo/.
"""
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CARPETA = RAIZ / "demo"
PUERTO = 8001
USUARIOS = [("demo", "Administrador Demo", "admin"), ("operario", "Operario Demo", "operario")]
CLAVE = "demo2026"


def entorno() -> dict:
    return {**os.environ, "INVENTARIO_DB": str(CARPETA / "inventario.db"),
            "INVENTARIO_RESPALDOS": str(CARPETA / "respaldos"), "INVENTARIO_CORREO": str(CARPETA / "correo.json"),
            "INVENTARIO_SIN_AVISOS": "1"}


# ---------- 1. Datos de ejemplo ----------
def crear_datos():
    shutil.rmtree(CARPETA, ignore_errors=True)
    CARPETA.mkdir()
    os.environ.update(entorno())
    sys.path.insert(0, str(RAIZ))
    from fastapi.testclient import TestClient
    import main
    import seguridad
    from database import SessionLocal, engine
    from models import Usuario
    from sqlalchemy import text

    with SessionLocal() as db:
        for usuario, nombre, rol in USUARIOS:
            db.add(Usuario(username=usuario, nombre=nombre, clave_hash=seguridad.hashear_clave(CLAVE), rol=rol))
        db.commit()
    c = TestClient(main.app)
    assert c.post("/login", json={"username": "demo", "clave": CLAVE}).status_code == 200

    def ok(r):
        assert r.status_code == 200, r.text
        return r.json()

    ok(c.put("/empresa", json={"nombre": "Fábrica Demo S.A.C.", "nombre_corto": "Demo", "ruc": "20100000001",
                               "direccion": "Av. Industrial 123, Lima", "telefono": "01 555 0000"}))
    mp = ok(c.post("/almacenes", json={"nombre": "Materia prima"}))["id"]
    pt = ok(c.post("/almacenes", json={"nombre": "Producto terminado"}))["id"]
    principal = ok(c.get("/almacenes"))[0]["id"]
    ok(c.post(f"/almacenes/{principal}/activo", json={"activo": False}))
    prov = ok(c.post("/proveedores", json={"nombre": "Químicos del Sur", "ruc": "20500000002",
                                           "telefono": "999 111 222", "contacto": "Rosa Díaz"}))["id"]

    def producto(codigo, nombre, tipo, unidad, minimo, costo, precio=0, lotes=False, vida=0):
        return ok(c.post("/productos", json={"codigo": codigo, "nombre": nombre, "tipo": tipo, "unidad": unidad,
                                             "stock_minimo": minimo, "costo": costo, "precio": precio,
                                             "proveedor_id": prov if tipo == "insumo" else None,
                                             "usa_lotes": lotes, "vida_util_dias": vida}))["id"]

    hipo = producto("INS-001", "Hipoclorito de sodio 13%", "insumo", "kg", 200, 1.20, lotes=True)
    soda = producto("INS-002", "Soda cáustica en escamas", "insumo", "kg", 50, 3.80)
    frag = producto("INS-003", "Fragancia lavanda", "insumo", "L", 25, 45.00)
    tenso = producto("INS-004", "Tensoactivo (LABSA)", "insumo", "kg", 80, 6.50)
    botella = producto("ENV-001", "Botella PET 1 L", "insumo", "unidad", 500, 0.35)
    galonera = producto("ENV-002", "Galonera 5 L", "insumo", "unidad", 100, 1.90)
    lejia = producto("PT-001", "Lejía 1 L", "terminado", "unidad", 300, 0, 3.50, lotes=True, vida=365)
    deter = producto("PT-002", "Detergente líquido 5 L", "terminado", "unidad", 40, 0, 28.00)
    limpia = producto("PT-003", "Limpiatodo lavanda 1 L", "terminado", "unidad", 150, 0, 6.90)

    ok(c.put(f"/productos/{hipo}/presentaciones", json={"presentaciones": [{"nombre": "Cilindro", "factor": 250}]}))
    ok(c.put(f"/productos/{botella}/presentaciones", json={"presentaciones": [{"nombre": "Paquete", "factor": 100}]}))
    ok(c.put(f"/productos/{lejia}/presentaciones", json={"presentaciones": [{"nombre": "Caja", "factor": 12}]}))
    ok(c.put(f"/productos/{lejia}/receta", json={"rinde": 1, "insumos": [
        {"insumo_id": hipo, "cantidad": 0.08}, {"insumo_id": botella, "cantidad": 1}]}))
    ok(c.put(f"/productos/{deter}/receta", json={"rinde": 1, "insumos": [
        {"insumo_id": tenso, "cantidad": 0.6}, {"insumo_id": soda, "cantidad": 0.05}, {"insumo_id": galonera, "cantidad": 1}]}))
    ok(c.put(f"/productos/{limpia}/receta", json={"rinde": 1, "insumos": [
        {"insumo_id": frag, "cantidad": 0.01}, {"insumo_id": tenso, "cantidad": 0.05}, {"insumo_id": botella, "cantidad": 1}]}))

    def mov(pid, cantidad, motivo, almacen, **extra):
        ok(c.post(f"/productos/{pid}/movimientos", json={"cantidad": cantidad, "motivo": motivo, "almacen_id": almacen, **extra}))

    hoy = date.today()
    venc = lambda dias: (hoy + timedelta(days=dias)).isoformat()
    # Compras iniciales de insumos
    mov(hipo, 1000, "compra", mp, lote="QS-2610", vencimiento=venc(40))
    mov(hipo, 500, "compra", mp, lote="QS-2611", vencimiento=venc(12))
    mov(soda, 150, "compra", mp)
    mov(frag, 20, "compra", mp)
    mov(tenso, 600, "compra", mp)
    mov(botella, 4000, "compra", mp)
    mov(galonera, 300, "compra", mp)
    # Un mes de producción y ventas
    random.seed(7)
    for semana in range(4):
        mov(lejia, 600, "producción terminada", pt, almacen_insumos_id=mp, lote=f"L26{semana + 1:02d}", vencimiento=venc(365))
        mov(deter, 60, "producción terminada", pt, almacen_insumos_id=mp)
        mov(limpia, 200, "producción terminada", pt, almacen_insumos_id=mp)
        for _ in range(3):
            # Primero sale el lote más antiguo, sin pasarse de lo que tiene
            lote = [l for l in ok(c.get(f"/productos/{lejia}/lotes", params={"almacen_id": pt}))["con_stock"] if l["id"]][0]
            mov(lejia, -min(random.randint(80, 160), lote["stock"]), "venta", pt, lote_id=lote["id"])
            mov(deter, -random.randint(8, 18), "venta", pt)
            mov(limpia, -random.randint(30, 60), "venta", pt)
    mov(botella, 300, "compra", mp)
    mov(frag, -2, "merma", mp)          # la fragancia queda bajo el mínimo: aparece en Stock bajo

    # Repartir los movimientos en los últimos 30 días, en el mismo orden en que se registraron
    with engine.begin() as con:
        ids = [r[0] for r in con.execute(text("SELECT id FROM movimientos ORDER BY id"))]
        inicio = datetime.now() - timedelta(days=30)
        paso = timedelta(days=30) / max(len(ids), 1)
        for i, mid in enumerate(ids):
            fecha = (inicio + paso * i).replace(hour=8 + i % 9, minute=(i * 7) % 60)
            con.execute(text("UPDATE movimientos SET fecha = :f WHERE id = :i"), {"f": fecha.isoformat(sep=" "), "i": mid})
        con.execute(text("DELETE FROM registro"))
    engine.dispose()
    print(f"Datos de ejemplo listos: {len(ids)} movimientos de un mes, en {CARPETA}")


# ---------- 2 y 3. App y túnel ----------
def buscar_cloudflared() -> str | None:
    """En el PATH o donde lo deja el instalador (recién instalado, la terminal abierta aún no lo ve en el PATH)."""
    if shutil.which("cloudflared"):
        return shutil.which("cloudflared")
    posibles = [Path(os.environ.get(v, "")) / "cloudflared" / "cloudflared.exe" for v in ("ProgramFiles(x86)", "ProgramFiles")]
    posibles.append(Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "cloudflared.exe")
    return next((str(p) for p in posibles if p.is_file()), None)


def esperar_puerto(puerto: int, segundos: int = 60) -> bool:
    import socket
    for _ in range(segundos * 2):
        with socket.socket() as s:
            s.settimeout(0.5)
            if s.connect_ex(("127.0.0.1", puerto)) == 0:
                return True
        time.sleep(0.5)
    return False


def principal():
    cloudflared = buscar_cloudflared()
    if not cloudflared:
        sys.exit("No se encontró cloudflared. Instálalo con:  winget install --id Cloudflare.cloudflared")
    crear_datos()

    python = sys.executable
    servidor = subprocess.Popen([python, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(PUERTO),
                                 "--log-level", "warning"], cwd=str(RAIZ), env=entorno())
    if not esperar_puerto(PUERTO):
        servidor.kill()
        sys.exit(f"La demo no arrancó en el puerto {PUERTO}.")

    tunel = subprocess.Popen([cloudflared, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{PUERTO}"],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    link = None
    inicio = time.time()
    for linea in tunel.stdout:
        encontrado = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", linea)
        if encontrado:
            link = encontrado.group(0)
            break
        if time.time() - inicio > 60:
            break
    if not link:
        tunel.kill()
        servidor.kill()
        sys.exit("cloudflared no entregó un link. Revisa tu internet y vuelve a intentar.")
    # Sigue leyendo lo que escribe cloudflared para que no se trabe
    threading.Thread(target=lambda: [None for _ in tunel.stdout], daemon=True).start()
    try:
        subprocess.run(["clip"], input=link, text=True, check=False)
        copiado = " (ya está copiado: pégalo en WhatsApp)"
    except OSError:
        copiado = ""
    print("\n" + "=" * 64)
    print(f"  DEMO EN LÍNEA{copiado}:\n\n    {link}\n")
    for usuario, nombre, rol in USUARIOS:
        print(f"  {'Administrador' if rol == 'admin' else 'Operario':<14} usuario: {usuario:<9} contraseña: {CLAVE}")
    print("\n  El link funciona mientras esta ventana esté abierta.")
    print("  Para terminar la demo: Ctrl + C (o cierra la ventana).")
    print("=" * 64 + "\n")
    try:
        while servidor.poll() is None and tunel.poll() is None:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        for p in (tunel, servidor):
            if p.poll() is None:
                p.terminate()
        print("Demo apagada.")


if __name__ == "__main__":
    if "--solo-datos" in sys.argv:
        crear_datos()
    else:
        principal()
