# Inventario Jomatur

App web para controlar el stock de insumos y productos terminados: entradas y salidas en tiempo real, alertas de stock bajo, historial, resumen con gráficos y usuarios con roles. Funciona en computadora y celular.

Hecha con Python (FastAPI) y una base de datos SQLite (`inventario.db`).

## Vender e instalar en un cliente

### 1. Armar el instalador

```powershell
.\venv\Scripts\python.exe herramientas\construir_instalador.py
```

Deja en `dist\` el archivo **`InstalarInventarioGVA-<fecha>.exe`** (un solo archivo, unos 19 MB) y una copia en `.zip` por si el `.exe` no se puede usar. Lleva su propio Python: el cliente no instala nada más. Nunca incluye tus datos, las pruebas ni la carpeta `privado`.

En la PC del cliente: doble clic en el `.exe`. Si Windows muestra «Windows protegió su PC», elegir **Más información → Ejecutar de todas formas** (pasa con todo programa sin firma digital). El instalador:
- copia la app en `%LOCALAPPDATA%\Programs\InventarioGVA` y crea el acceso directo **Inventario** en el escritorio y el menú Inicio (con el manual y la opción de desinstalar);
- pregunta si debe arrancar solo al encender la PC y si se permite el acceso desde celulares (abre el puerto 8000 en el firewall, solo en redes privadas, con permiso de administrador);
- guarda los datos aparte, en `%LOCALAPPDATA%\InventarioGVA\datos`, y las copias diarias en `OneDrive\Respaldos Inventario GVA`.

Para **actualizar** a un cliente: arma un instalador nuevo y ejecútalo en su PC. Los datos no se tocan y antes de cambiar la base se guarda una copia.

### Modo servidor (empresas con servidor)

En un servidor nadie suele iniciar sesión, y el inventario debe arrancar igual. **Al instalar, el instalador pregunta «¿Esta PC es el servidor de la empresa?»** y, si se responde Sí, lo activa ahí mismo (en Windows Server se activa sin preguntar; en el .zip, `INSTALAR EN SERVIDOR.bat` lo hace sin preguntas). También se puede activar después: **menú Inicio → Inventario GVA → Activar modo servidor**. Windows pide permiso de administrador. Eso:

- copia el programa a `C:\Program Files\InventarioGVA` y los datos a `C:\ProgramData\InventarioGVA\datos` (si ya había datos de la instalación normal, los pasa y deja la copia vieja renombrada como respaldo);
- crea en el **Programador de tareas** la tarea «Inventario GVA»: arranca al encender el equipo con la cuenta del sistema, sin que nadie inicie sesión, sin límite de tiempo y **reiniciándose cada minuto si se cae**;
- abre el puerto en el firewall (redes privadas y de dominio) y deja para todos los usuarios los accesos **Inventario**, **Reiniciar inventario** y **Quitar modo servidor**.

Las copias de seguridad van a `datos\respaldos`; para mandarlas a otra carpeta (un disco de red), escribe esa ruta en `C:\ProgramData\InventarioGVA\datos\respaldos.txt`. Para revisar sin cambiar nada: `modo_servidor.ps1 -Accion activar -Simular`, y `-Accion estado` dice si está funcionando.

### Actualizar a los clientes a distancia

Para mejoras y correcciones no hace falta ir donde el cliente ni el instalador completo:

```powershell
.\venv\Scripts\python.exe herramientas\construir_actualizacion.py --nombre "Alfa 2.0" --novedades "Qué trae esta versión"
```

(o doble clic en `herramientas\construir_actualizacion.bat`). Deja en `dist` un `ActualizacionInventarioGVA-<versión>.gva` de menos de 1 MB. Se lo envías al cliente (correo, WhatsApp) y su administrador lo sube en **Ajustes › Licencia y ayuda › Actualizar**.

- Va **firmado** con la clave privada de las licencias (`privado/clave_privada.txt`): la app rechaza paquetes de otro origen o modificados.
- La app revisa que sea una versión más nueva y que Python y los paquetes sean los mismos; si cambiaste alguno (`pip install …`), pide el instalador completo.
- Al confirmar: copia de seguridad `antes-de-la-version-…`, deja la versión nueva en `app.nueva` y lanza `actualizador.py`, que apaga el inventario, cambia `app` → `app.anterior` y `app.nueva` → `app`, lo vuelve a abrir (en modo servidor, con la tarea de Windows) y comprueba en `/version` que responda la nueva. Si en 2 minutos no responde, vuelve solo a la anterior (`app.fallida` queda para revisar).
- El resultado se ve en Ajustes y queda en `datos\actualizacion.json` y `datos\actualizacion.log`.
- Solo actualiza la carpeta `app`. Cambios en `modo_servidor.ps1` o en el instalador necesitan el instalador completo.
- Las versiones llevan la hora (`2026.11.18.2026`), así dos del mismo día se distinguen.
- **Nombre de la versión** (opcional, `--nombre "Alfa 2.0"`; el .bat lo pregunta): es lo que ve el cliente en Ajustes, en la pantalla de actualizar, en el registro de cambios y en el reporte de estado, por ejemplo «Alfa 2.0 (2026.11.20.1000)». Para saber cuál es más nueva, la app usa siempre el número con la fecha. El instalador completo también acepta `--nombre`.

### 2. Licencias

La versión instalada no funciona sin licencia. Cada licencia va **firmada**: solo se pueden crear con la clave privada, que está en `privado\clave_privada.txt` (no se sube a GitHub).

> **Guarda una copia de `privado\clave_privada.txt` fuera de esta PC** (USB, gestor de contraseñas). Si se pierde, no podrás crear licencias para los clientes que ya tienen la app instalada.

Para crear una licencia: doble clic en **`herramientas\generar_licencia.bat`** y responde:
- **Empresa y RUC:** quedan fijos en la app del cliente (no los puede cambiar).
- **Código de la PC** (opcional): la licencia solo funcionará en esa computadora. El cliente lo ve en la pantalla «Activa tu licencia».
- **Días de demostración** (opcional): para mostrar la app a un posible comprador; al vencer, pide la licencia definitiva.

La clave queda en `privado\licencias\` (con instrucciones para el cliente) y en la lista `emitidas.csv`. El cliente la pega en la pantalla de activación; para cambiarla después: **Ajustes → Licencia**.

La copia de desarrollo (esta carpeta) no exige licencia.

## Instalar en una PC nueva

Requisitos: Windows con [Python 3](https://www.python.org/downloads/) instalado.

1. Copia la carpeta del proyecto (o descárgala de GitHub).
2. Abre PowerShell en esa carpeta y crea el entorno de Python:

   ```powershell
   python -m venv venv
   .\venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

3. Si es una instalación desde cero, crea el primer administrador:

   ```powershell
   .\venv\Scripts\python.exe crear_admin.py
   ```

   Si estás pasando la app a otra PC, en vez de esto copia tu `inventario.db` (o la copia de seguridad más reciente, renombrada a `inventario.db`) dentro de la carpeta.

## Primer uso: datos de la empresa

En una instalación nueva (sin usuarios), al abrir la app aparece la pantalla de **bienvenida**: ahí se ponen el nombre, RUC, dirección, teléfono y logo de la empresa, y se crea la cuenta del administrador. No hace falta usar `crear_admin.py`.

El nombre y el logo salen en la barra de la app, el inicio de sesión, el ícono del celular, los reportes impresos y los correos de aviso. Se cambian cuando quieras en **Ajustes → Tu empresa**. Al subir el logo, la app detecta si su fondo es claro, oscuro o transparente (se puede corregir a mano) y genera sola los íconos del celular.

## Cargar los productos desde Excel

En **Inventario → Importar Excel** (solo el administrador):

1. **Descargar plantilla**: un Excel con las columnas Código, Nombre, Tipo, Unidad, Stock mínimo, Stock actual, Costo, Precio y Proveedor. La hoja «Instrucciones» explica cada una. También sirve una lista propia si sus columnas se llaman Código y Nombre, y archivos CSV.
2. Llenarla y subirla. La app muestra qué hará con cada fila (nuevo, se actualiza, sin cambios o con errores) y **no guarda nada hasta confirmar**. Si alguna fila tiene errores, no se importa nada.
3. El **stock actual** de los productos nuevos se registra como «inventario inicial». El de los productos que ya existen no se cambia: para eso está **Conteo físico**.

Con **Descargar mis productos** se baja la lista actual en el mismo formato, para corregirla en Excel y volver a subirla.

## Presentaciones (cilindros, bidones, cajas)

Al editar un producto se le pueden agregar presentaciones: «1 Cilindro = 200 kg», «1 Caja = 12 unidades». Al registrar una entrada o salida se elige en qué presentación (la app recuerda la última usada por producto): «3 Cilindros» suma 600 kg, y en las compras el costo se escribe por cilindro. El stock siempre se guarda en la unidad del producto; la lista lo muestra también en la presentación más grande («= 4 × Cilindro + 50 kg») y el historial dice en qué presentación se registró.

## Lotes, vencimientos y trazabilidad

Se activa por producto, al editarlo: **Controlar lotes y vencimientos** (y, si se quiere, la vida útil en días para proponer el vencimiento al producir).

- **Entradas** (compras, producción, ajustes): se indica el lote y su vencimiento. La app propone un código (L + fecha, por ejemplo L261112); si el lote ya existe, se suma a él.
- **Salidas**: se elige de qué lote sale; viene elegido el que vence primero. No deja sacar más de lo que tiene el lote.
- **Producción con receta**: descuenta los insumos de sus lotes, primero los que vencen antes, y guarda qué lotes se usaron.
- **Trazabilidad**: en la ficha del producto, cada lote abre su recorrido: de qué compra o producción salió (con los lotes de insumos que llevó) y en qué producciones o ventas se usó.
- **Vencimientos**: la lista marca los productos con lotes vencidos o que vencen en 30 días, y la página **Stock bajo** los detalla.
- El stock de antes de activar los lotes aparece como «Sin lote» y se usa primero. En el **conteo físico**, lo que falta se descuenta de los lotes que vencen antes y lo que sobra queda «sin lote».

## Varios almacenes y traslados

Se crean en **Ajustes › Almacenes**. Con uno solo (el «Almacén principal», que se crea solo) todo funciona como antes.

- Cada movimiento guarda su almacén; lo que llega sin almacén va al principal. Las alertas y reportes usan el total.
- **Traslado** (ficha → Trasladar): una salida «traslado a X» y una entrada «traslado desde Y» unidas. No cuentan como entrada ni salida en el resumen. Anular la salida deshace las dos; la entrada no se anula sola.
- **Producción**: los insumos salen del almacén elegido en «Insumos desde».
- **Lotes**: el stock de cada lote es por almacén.
- **Conteo físico**: por almacén.
- **Excel**: columna opcional «Almacén» (el almacén debe existir).
- Un almacén con stock no se puede desactivar, y siempre queda al menos uno activo.

## Manual de uso

Dentro de la app: **Ajustes → Manual de uso**, o `http://localhost:8000/manual`. Se puede imprimir o guardar en PDF para entregarlo al cliente.

## Usar la app

Haz doble clic en **`iniciar_servidor.bat`**. Se abre una ventana que muestra las direcciones:

- En la misma PC: http://localhost:8000
- Desde celulares conectados al mismo Wi-Fi: `http://<IP de la PC>:8000` (la ventana muestra la IP exacta).

La ventana debe quedar abierta mientras se use la app. La primera vez, Windows puede preguntar si permite el acceso en la red: elige **Permitir** en redes privadas, o los celulares no podrán conectarse.

### Que arranque solo con Windows

Doble clic en **`activar_inicio_automatico.bat`**. Desde entonces el servidor se abre minimizado cada vez que inicias sesión en la PC. Para quitarlo, usa `desactivar_inicio_automatico.bat`.

## Copias de seguridad

Todos los datos están en `inventario.db`. Ese archivo **no** se sube a GitHub, así que la app lo respalda sola:

- Mientras el servidor está encendido, hace una copia cada 24 horas.
- Las copias se guardan en `OneDrive\Respaldos Inventario Jomatur` (si la PC no tiene OneDrive, en la carpeta `respaldos` del proyecto). Al estar en OneDrive quedan a salvo aunque falle el disco.
- Se conservan las últimas 30 copias; las más viejas se borran solas.
- El administrador ve la fecha de la última copia en la página **Usuarios** y puede hacer una al momento con **Hacer copia ahora**.

También se puede hacer una copia a mano:

```powershell
.\venv\Scripts\python.exe respaldo.py
```

Para guardar las copias en otra carpeta (por ejemplo, un disco externo), define la variable de entorno `INVENTARIO_RESPALDOS` con la ruta deseada.

### Copia fuera del equipo

En **Ajustes › Seguridad › Copia fuera del equipo** se elige una carpeta en otro disco, un USB o una carpeta compartida de otra PC (`\\OTRA-PC\Copias`; en modo servidor no sirven las letras de red como `Z:`, porque la app corre con la cuenta del sistema). La configuración queda en `copia_externa.json`, junto a la base de datos.

- Cada copia nueva (la diaria y las manuales) se duplica allí; se conservan las últimas 30.
- Si falla (USB desconectado, sin permiso, sin espacio), se reintenta cada hora con la copia más reciente.
- Si falla más de 24 horas, o quedan menos de 1 GB libres en el disco del inventario, se avisa por correo una vez por día y aparece en el reporte de estado.

### Recuperar una copia

Desde la app: **Ajustes → Copias de seguridad → Restaurar una copia**. Se elige la copia (muestra cuántos productos y movimientos tiene y su último movimiento), se confirma con la contraseña del administrador y el inventario vuelve a ese momento. Antes de restaurar, la app guarda una copia del estado actual («Antes de restaurar»), así que se puede deshacer restaurando esa. Las copias dañadas no se pueden elegir.

Si la app no abre, a mano:

1. Cierra la ventana del servidor.
2. Renombra el `inventario.db` actual (por ejemplo, a `inventario_dañado.db`) para no perderlo.
3. Copia el respaldo elegido a la carpeta del proyecto y renómbralo a `inventario.db`.
4. Vuelve a abrir `iniciar_servidor.bat`.

## Reporte de estado al proveedor

Para dar soporte sin ir a la empresa: en **Ajustes → Reporte a tu proveedor** el cliente activa un correo semanal (o diario) a tu dirección con el estado de su instalación: licencia, versión, desde cuándo funciona, cuántos movimientos registraron, última copia de seguridad, si los avisos por correo fallan y los errores recientes del servidor. **No lleva productos, cantidades, costos ni precios**, el cliente ve exactamente qué se envía y puede apagarlo. Sale desde el correo configurado en «Avisos por correo». Si al crear la licencia pones tu correo de soporte (`generar_licencia.bat` lo pregunta), ya viene escrito.

## Registro de cambios

En **Ajustes → Registro de cambios** queda anotado quién creó o editó productos, recetas, presentaciones, usuarios y proveedores, quién anuló movimientos, aplicó conteos, importó desde Excel, cambió los datos de la empresa o los avisos, e hizo o restauró copias; con fecha, hora y qué cambió (por ejemplo «stock mínimo: 10 → 40»). Nunca se anotan contraseñas. Se puede filtrar por fechas y tipo, buscar y exportar a Excel.

## Avisos por correo

La app puede enviar un correo cuando un producto queda bajo su mínimo o se agota (si bajan varios a la vez, llega uno solo con la lista). Se configura en **Ajustes → Avisos por correo**, con el botón **Guardar y enviar confirmación** para comprobarlo (llega un correo con el estado actual del inventario).

- Con **Gmail** hace falta una **contraseña de aplicación** (no la contraseña normal): activa la verificación en dos pasos y créala en https://myaccount.google.com/apppasswords.
- La configuración se guarda en `correo.json`, junto a `inventario.db`. Ese archivo tiene la contraseña de aplicación, por eso **no se sube a GitHub**. Si pasas la app a otra PC, vuelve a configurarla (o copia ese archivo).

## Contraseñas y sesiones

- **Cierre por inactividad:** 15 minutos sin usar la app (mouse, teclado o pantalla) cierran la sesión; un minuto antes avisa con «Seguir conectado». La pantalla y el servidor lo controlan los dos (`sesiones.ultima_actividad`). La actividad se comparte entre pestañas. Para otro tiempo, la variable de entorno `INVENTARIO_INACTIVIDAD_MIN`. Además, una sesión dura como máximo 12 horas.
- Cada persona cambia la suya tocando su nombre, arriba a la derecha.
- El administrador puede ponerle una nueva a cualquiera desde **Ajustes**.
- Si nadie puede entrar como administrador:

  ```powershell
  .\venv\Scripts\python.exe resetear_clave.py
  ```

## Pruebas automáticas

Antes de poner en uso un cambio, conviene correr las pruebas: revisan en menos de un minuto que todo siga funcionando (inicio de sesión y bloqueos, permisos, productos, entradas y salidas, anulaciones, historial por fechas, conteo físico, reportes, la actualización de bases antiguas y las salidas simultáneas).

Doble clic en **`probar.bat`**, o desde PowerShell:

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -t tests
```

Las pruebas usan una base de datos temporal: **nunca tocan `inventario.db`**. Están en la carpeta `tests/`.

## Archivos principales

| Archivo | Para qué sirve |
|---|---|
| `main.py` | El servidor: páginas, API y avisos en tiempo real |
| `models.py` / `database.py` | Tablas y conexión a la base de datos |
| `respaldo.py` | Copias de seguridad |
| `seguridad.py` | Cifrado de contraseñas |
| `static/` | Las pantallas (HTML) y `static/recursos/` con estilos, funciones y gráficos compartidos |
| `crear_admin.py` / `resetear_clave.py` | Crear el primer administrador / recuperar el acceso |
| `tests/` y `probar.bat` | Pruebas automáticas |
