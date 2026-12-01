"""Arma el instalador de Inventario GVA para entregar a un cliente.

    venv\\Scripts\\python.exe herramientas\\construir_instalador.py

Resultado en dist\\:
  InstalarInventarioGVA-<versión>.exe   instalador de un solo archivo (hecho con IExpress, que trae Windows)
  InventarioGVA-<versión>.zip            lo mismo en .zip, por si el .exe no se puede usar (INSTALAR.bat adentro)

El instalador lleva su propio Python: el cliente no tiene que instalar nada. Nunca incluye datos
(inventario.db, correo.json), ni las pruebas, ni la carpeta privado (clave de licencias).
"""
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DIST = RAIZ / "dist"
VERSION = datetime.now().strftime("%Y.%m.%d.%H%M")   # con la hora: dos versiones del mismo día se distinguen
NOMBRE = "Inventario GVA"
EDITOR = "GVA · Technological Solution"

# Todo el código de la app son los .py de la raíz (las herramientas y las pruebas están en otras carpetas).
# Antes era una lista escrita a mano: un archivo nuevo (como rutas_*.py) se podía quedar fuera del instalador.
ARCHIVOS_APP = sorted(p.name for p in RAIZ.glob("*.py"))
# Partes de Python que la app no usa (documentación, interfaz gráfica, pruebas…)
SIN_PYTHON = {"Doc", "include", "libs", "Scripts", "tcl", "Tools", "test", "tests", "idlelib", "tkinter",
              "turtledemo", "ensurepip", "__pycache__", "site-packages", "lib2to3"}
SIN_PAQUETES = {"pip", "httpx2", "httpcore2", "__pycache__"}   # httpx2/httpcore2: solo para las pruebas


def copiar_arbol(origen: Path, destino: Path, excluir: set[str]):
    def ignorar(_carpeta, nombres):
        return [n for n in nombres if n in excluir or n.endswith((".pdb", ".pyc")) or
                n.startswith(("_tkinter", "tcl", "tk8", "tk86")) or
                any(n.startswith(e + "-") and n.endswith(".dist-info") for e in excluir)]
    shutil.copytree(origen, destino, ignore=ignorar)


def armar_app(destino: Path, version: str, nombre: str = ""):
    """Carpeta app/: el código, las pantallas, version.txt y (si tiene) el nombre de la versión, con los .pyc ya preparados."""
    destino.mkdir(parents=True)
    for archivo in ARCHIVOS_APP:
        shutil.copy2(RAIZ / archivo, destino / archivo)
    copiar_arbol(RAIZ / "static", destino / "static", {"__pycache__"})
    (destino / "version.txt").write_text(version, encoding="utf-8")
    if nombre.strip():
        (destino / "nombre_version.txt").write_text(nombre.strip()[:40], encoding="utf-8")
    # Python preparado de antemano (.pyc): sin esto, la primera apertura en el cliente tarda casi un minuto.
    # CHECKED_HASH: válidos aunque cambien las fechas de los archivos al instalar
    import compileall
    import py_compile
    compileall.compile_dir(destino, quiet=1, workers=0, invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH)


def paquetes_app() -> dict[str, str]:
    """Paquetes que viajan en el instalador, con su versión (una actualización exige los mismos)."""
    from importlib import metadata
    return {d.metadata["Name"].lower(): d.version for d in metadata.distributions()
            if d.metadata["Name"] and d.metadata["Name"].lower() not in SIN_PAQUETES}


def ico_desde_png(png: Path, destino: Path):
    """Ícono .ico con la imagen PNG adentro (Windows lo acepta desde Vista)."""
    datos = png.read_bytes()
    ancho, alto = struct.unpack(">II", datos[16:24])
    entrada = struct.pack("<BBBBHHII", ancho % 256, alto % 256, 0, 0, 1, 32, len(datos), 6 + 16)
    destino.write_bytes(struct.pack("<HHH", 0, 1, 1) + entrada + datos)


def escribir(ruta: Path, texto: str, bom: bool = False):
    """.bat sin tildes y con CRLF; .ps1 con BOM para que PowerShell 5 lea bien las tildes."""
    ruta.write_bytes((b"\xef\xbb\xbf" if bom else b"") + texto.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))


ENTORNO_BAT = r'''set "DATOS=%LOCALAPPDATA%\InventarioGVA\datos"
if not exist "%DATOS%" mkdir "%DATOS%"
set "INVENTARIO_DB=%DATOS%\inventario.db"
set "INVENTARIO_CORREO=%DATOS%\correo.json"
set "INVENTARIO_RESPALDOS=%DATOS%\respaldos"
if defined OneDrive if exist "%OneDrive%\" set "INVENTARIO_RESPALDOS=%OneDrive%\Respaldos Inventario GVA"
set "INVENTARIO_LICENCIA=1"
set "PUERTO=8000"
if exist "%DATOS%\puerto.txt" set /p PUERTO=<"%DATOS%\puerto.txt"
'''

LANZADOR = r'''@echo off
rem Inventario GVA: arranca el servidor. Dejar esta ventana abierta (o minimizada) mientras se use la app.
setlocal
cd /d "%~dp0"
''' + ENTORNO_BAT + r'''title Inventario GVA - no cerrar esta ventana
echo.
echo  Inventario GVA
echo  --------------
echo  En esta PC:          http://localhost:%PUERTO%
for /f "usebackq delims=" %%i in (`powershell -NoProfile -Command "(Get-NetIPAddress -AddressFamily IPv4 -PrefixOrigin Dhcp,Manual -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -notlike '169.*' } | Select-Object -First 1).IPAddress"`) do echo  Desde los celulares: http://%%i:%PUERTO%
echo.
echo  Para apagar el inventario cierra esta ventana.
echo.
if /i not "%~1"=="/sinnavegador" start "" powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep 4; Start-Process 'http://localhost:%PUERTO%'"
"python\python.exe" -E -s -m uvicorn main:app --app-dir app --host 0.0.0.0 --port %PUERTO%
echo.
echo  El inventario se detuvo. Si fue un error, toma una foto de esta ventana y enviasela a tu proveedor.
pause
'''

RESETEAR = r'''@echo off
rem Soporte: pone una contrasena nueva a un administrador si nadie puede entrar.
setlocal
cd /d "%~dp0"
''' + ENTORNO_BAT + r'''"python\python.exe" -E -s app\resetear_clave.py
pause
'''

INSTALAR_CMD = r'''@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar.ps1" %*
'''

INSTALAR_PS1 = r'''# Instalador de Inventario GVA
param(
  [string]$Destino = "$env:LOCALAPPDATA\Programs\InventarioGVA",
  [switch]$Silencioso,     # sin preguntas (pruebas)
  [switch]$SinAccesos,     # sin accesos directos, inicio automático ni registro en Windows (pruebas)
  [switch]$SinFirewall,
  [switch]$NoAbrir,
  [switch]$Servidor,         # instalar directamente en modo servidor (INSTALAR EN SERVIDOR.bat)
  [switch]$SimularServidor   # pruebas: recorre el modo servidor sin cambiar nada
)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.IO.Compression.FileSystem
$titulo = "Instalar __NOMBRE__ __VERSION__"
function Preguntar($texto) {
  if ($Silencioso) { return $false }
  return [System.Windows.Forms.MessageBox]::Show($texto, $titulo, "YesNo", "Question") -eq "Yes"
}
function Avisar($texto, $icono = "Information") {
  Write-Host $texto
  if (-not $Silencioso) { [void][System.Windows.Forms.MessageBox]::Show($texto, $titulo, "OK", $icono) }
}

try {
  $aqui = Split-Path -Parent $MyInvocation.MyCommand.Path
  $paquete = Join-Path $aqui "paquete.zip"

  # Si el inventario está abierto, hay que cerrarlo para actualizarlo
  $abiertos = Get-Process python, pythonw -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -and $_.Path.StartsWith($Destino, [System.StringComparison]::OrdinalIgnoreCase) }
  if ($abiertos) {
    if ($Silencioso -or (Preguntar "El inventario está abierto en esta PC. Para actualizarlo hay que cerrarlo (nadie podrá usarlo por un minuto). ¿Cerrarlo ahora?")) {
      $abiertos | Stop-Process -Force; Start-Sleep -Seconds 2
    } else { exit 1 }
  }

  $tmp = Join-Path $env:TEMP ("inventario-gva-" + [guid]::NewGuid())
  [System.IO.Compression.ZipFile]::ExtractToDirectory($paquete, $tmp)
  New-Item -ItemType Directory -Force $Destino | Out-Null
  foreach ($c in "python", "app") {
    if (Test-Path "$Destino\$c") { Remove-Item -Recurse -Force "$Destino\$c" }
    Move-Item "$tmp\$c" "$Destino\$c"
  }
  Get-ChildItem $tmp -File | Copy-Item -Destination $Destino -Force
  Remove-Item -Recurse -Force $tmp

  # Los datos van aparte: una actualización o desinstalación no los toca
  $datos = "$env:LOCALAPPDATA\InventarioGVA\datos"
  New-Item -ItemType Directory -Force $datos | Out-Null

  # ¿Es el servidor de la empresa? En Windows Server se activa solo; en otra PC se pregunta.
  # Si el modo servidor ya estaba activado (una actualización), se mantiene.
  $yaServidor = [bool](Get-ScheduledTask -TaskName "Inventario GVA" -ErrorAction SilentlyContinue)
  $esWindowsServer = (Get-CimInstance Win32_OperatingSystem).ProductType -ne 1
  $modoServidor = $Servidor -or $SimularServidor -or $yaServidor -or ($esWindowsServer -and -not $Silencioso)
  if (-not $modoServidor -and -not $SinAccesos) {
    $modoServidor = Preguntar ("¿Esta PC es el SERVIDOR de la empresa?`n`n" +
      "Sí: el inventario arrancará solo cada vez que se encienda, aunque nadie inicie sesión, y se reiniciará solo si se cae. " +
      "Windows pedirá permiso de administrador.`n`nNo: es una PC normal (se abre con el acceso «Inventario»).")
  }
  if ($modoServidor) {
    $argumentos = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$Destino\modo_servidor.ps1`"", "-Accion", "activar",
                    "-Origen", "`"$Destino`"", "-DatosUsuario", "`"$datos`"")
    if ($SimularServidor) { $argumentos += "-Simular" }
    if ($Silencioso) { $argumentos += "-Silencioso" }
    Start-Process powershell.exe -ArgumentList $argumentos -Wait -WindowStyle Hidden
    if (-not $SimularServidor -and -not (Get-ScheduledTask -TaskName "Inventario GVA" -ErrorAction SilentlyContinue)) {
      Avisar "No se activó el modo servidor (falta el permiso de administrador). El inventario queda instalado en modo normal; puedes activarlo después desde el menú Inicio > __NOMBRE__ > Activar modo servidor." "Warning"
      $modoServidor = $false
    }
  }

  if (-not $SinAccesos) {
    $shell = New-Object -ComObject WScript.Shell
    # Sin ventana negra: pythonw.exe + arrancar.py (Inventario.bat queda para soporte, con ventana)
    $pythonw = "$Destino\python\pythonw.exe"
    $arrancar = "-E -s `"$Destino\app\arrancar.py`" --instalado"
    function Acceso($ruta, $objetivo, $argumentos = "", $estilo = 1) {
      $s = $shell.CreateShortcut($ruta)
      $s.TargetPath = $objetivo; $s.Arguments = $argumentos; $s.WorkingDirectory = $Destino
      $s.WindowStyle = $estilo; $s.IconLocation = "$Destino\inventario.ico"; $s.Description = "__NOMBRE__"
      $s.Save()
    }
    $menu = [Environment]::GetFolderPath("Programs") + "\__NOMBRE__"
    New-Item -ItemType Directory -Force $menu | Out-Null
    Acceso "$menu\Desinstalar Inventario.lnk" "powershell.exe" "-NoProfile -ExecutionPolicy Bypass -File `"$Destino\desinstalar.ps1`""
    if (-not $modoServidor) {
      Acceso ([Environment]::GetFolderPath("Desktop") + "\Inventario.lnk") $pythonw $arrancar
      Acceso "$menu\Inventario.lnk" $pythonw $arrancar
      Acceso "$menu\Detener inventario.lnk" $pythonw "$arrancar --detener"
      # Si después esta PC pasa a ser el servidor (pide administrador)
      Acceso "$menu\Activar modo servidor.lnk" "powershell.exe" "-NoProfile -ExecutionPolicy Bypass -File `"$Destino\modo_servidor.ps1`" -Accion activar"
      Set-Content "$menu\Manual de uso.url" "[InternetShortcut]`r`nURL=http://localhost:8000/manual`r`nIconFile=$Destino\inventario.ico`r`nIconIndex=0"

      $inicio = [Environment]::GetFolderPath("Startup") + "\Inventario.lnk"
      if (Preguntar "¿Quieres que el inventario arranque solo cada vez que se encienda esta PC? (Recomendado si esta PC es la que usan todos.)") {
        Acceso $inicio $pythonw "$arrancar --sin-navegador"
      } elseif (Test-Path $inicio) { Remove-Item $inicio }
    } else {
      # Los accesos de la instalación normal no se usan en modo servidor
      foreach ($viejo in "$menu\Inventario.lnk", "$menu\Detener inventario.lnk", "$menu\Activar modo servidor.lnk", "$menu\Manual de uso.url",
                         ([Environment]::GetFolderPath("Desktop") + "\Inventario.lnk"), ([Environment]::GetFolderPath("Startup") + "\Inventario.lnk")) {
        if ($SimularServidor) { break }
        Remove-Item $viejo -ErrorAction SilentlyContinue
      }
    }

    # Aparece en Configuración > Aplicaciones, con su opción de desinstalar
    $reg = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\InventarioGVA"
    New-Item -Force $reg | Out-Null
    Set-ItemProperty $reg DisplayName "__NOMBRE__"
    Set-ItemProperty $reg DisplayVersion "__VERSION__"
    Set-ItemProperty $reg Publisher "__EDITOR__"
    Set-ItemProperty $reg DisplayIcon "$Destino\inventario.ico"
    Set-ItemProperty $reg InstallLocation $Destino
    Set-ItemProperty $reg UninstallString "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$Destino\desinstalar.ps1`""
    Set-ItemProperty $reg NoModify 1 -Type DWord
    Set-ItemProperty $reg NoRepair 1 -Type DWord
  }

  if (-not $modoServidor -and -not $SinFirewall -and (Preguntar "¿Permitir que los celulares y otras PC de la red se conecten al inventario?`n`nWindows pedirá permiso de administrador para abrir el puerto 8000 solo en redes privadas.")) {
    $reglas = "netsh advfirewall firewall delete rule name=`"__NOMBRE__`" | Out-Null; " +
              "netsh advfirewall firewall add rule name=`"__NOMBRE__`" dir=in action=allow protocol=TCP localport=8000 profile=private,domain | Out-Null; " +
              "netsh advfirewall firewall delete rule name=`"__NOMBRE__ (nombre en la red)`" | Out-Null; " +
              "netsh advfirewall firewall add rule name=`"__NOMBRE__ (nombre en la red)`" dir=in action=allow protocol=UDP localport=5353 program=`"$Destino\python\pythonw.exe`" profile=private,domain | Out-Null"
    # Codificado: así las comillas de los nombres y de "Program Files" llegan intactas a netsh
    $codificado = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($reglas))
    try { Start-Process powershell.exe -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList "-NoProfile -EncodedCommand $codificado" }
    catch { Avisar "No se dio el permiso. Los celulares podrán conectarse si, al abrir el inventario, eliges «Permitir» en redes privadas." "Warning" }
  }

  if ($modoServidor) {
    # El modo servidor ya avisó cómo quedó (y lo dejó funcionando)
    Write-Host "Instalado en modo servidor."
    exit 0
  }
  if (-not $NoAbrir) { Start-Process "$Destino\python\pythonw.exe" -ArgumentList "-E -s `"$Destino\app\arrancar.py`" --instalado" -WorkingDirectory $Destino }
  Avisar "Listo. __NOMBRE__ __VERSION__ quedó instalado.`n`nSe abre el navegador con la app (sin ventanas negras). Para apagarlo: menú Inicio > __NOMBRE__ > Detener inventario. La primera vez te pedirá la clave de licencia.`n`nAcceso directo: «Inventario» en el escritorio."
} catch {
  Avisar ("No se pudo instalar: " + $_.Exception.Message) "Error"
  exit 1
}
'''

DESINSTALAR_PS1 = r'''# Desinstala Inventario GVA. Los datos (inventario, copias, licencia) se conservan salvo que se pida borrarlos.
$ErrorActionPreference = "Continue"
Add-Type -AssemblyName System.Windows.Forms
$destino = Split-Path -Parent $MyInvocation.MyCommand.Path
$titulo = "Desinstalar __NOMBRE__"
if ([System.Windows.Forms.MessageBox]::Show("¿Desinstalar __NOMBRE__ de esta PC?", $titulo, "YesNo", "Question") -ne "Yes") { exit }
if (Get-ScheduledTask -TaskName "Inventario GVA" -ErrorAction SilentlyContinue) {
  [void][System.Windows.Forms.MessageBox]::Show("El inventario está en modo servidor. Primero usa «Quitar modo servidor» (menú Inicio > __NOMBRE__) y luego desinstala.", $titulo, "OK", "Warning")
  exit
}
Get-Process python, pythonw -ErrorAction SilentlyContinue |
  Where-Object { $_.Path -and $_.Path.StartsWith($destino, [System.StringComparison]::OrdinalIgnoreCase) } | Stop-Process -Force
Start-Sleep -Seconds 1
Remove-Item -Force -ErrorAction SilentlyContinue ([Environment]::GetFolderPath("Desktop") + "\Inventario.lnk")
Remove-Item -Force -ErrorAction SilentlyContinue ([Environment]::GetFolderPath("Startup") + "\Inventario.lnk")
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue ([Environment]::GetFolderPath("Programs") + "\__NOMBRE__")
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\InventarioGVA"
$datos = "$env:LOCALAPPDATA\InventarioGVA"
if ([System.Windows.Forms.MessageBox]::Show("¿Borrar también los DATOS del inventario (productos, movimientos, usuarios, licencia)?`n`nElige «No» si vas a reinstalar o pasar a otra PC. Las copias de seguridad de OneDrive no se borran.", $titulo, "YesNo", "Warning") -eq "Yes") {
  Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $datos
}
# La carpeta del programa se borra al final, con este mismo script ya en memoria
Start-Process cmd.exe -WindowStyle Hidden -ArgumentList "/c timeout /t 2 >nul & rmdir /s /q `"$destino`""
[void][System.Windows.Forms.MessageBox]::Show("__NOMBRE__ se desinstaló.", $titulo, "OK", "Information")
'''

LEEME = '''__NOMBRE__ __VERSION__
Sistema de inventario por __EDITOR__

- Abrir: acceso directo «Inventario» en el escritorio. Arranca sin ventana y abre el navegador con la app.
  Apagar: menú Inicio > __NOMBRE__ > Detener inventario.
- Celulares: la dirección está en la app, Ajustes > Conectar celulares (mismo Wi-Fi que esta PC).
- Si algo falla al arrancar: el detalle queda en datos\\servidor.log. Inventario.bat arranca con ventana, para soporte.
- La primera vez pide la clave de licencia y luego los datos de la empresa y del administrador.
- Manual de uso: dentro de la app (Ajustes > Manual de uso) o en http://localhost:8000/manual
- Los datos están en %LOCALAPPDATA%\\InventarioGVA\\datos. Las copias de seguridad diarias van a
  OneDrive\\Respaldos Inventario GVA (o a la carpeta datos\\respaldos si no hay OneDrive).
- Para actualizar: ejecutar el instalador nuevo. Los datos no se tocan.
- Si nadie puede entrar como administrador: resetear_clave.bat (en esta carpeta).
- En un SERVIDOR: menú Inicio > __NOMBRE__ > Activar modo servidor. El inventario arranca solo al
  encender el equipo, aunque nadie inicie sesión, y se reinicia solo si se cae. Los datos pasan a
  C:\\ProgramData\\InventarioGVA\\datos. Para quitarlo: menú Inicio > __NOMBRE__ > Quitar modo servidor.
'''


def reemplazar(texto: str) -> str:
    return texto.replace("__NOMBRE__", NOMBRE).replace("__VERSION__", VERSION).replace("__EDITOR__", EDITOR)


def construir(nombre: str = ""):
    import licencia
    if not licencia.CLAVE_PUBLICA:
        sys.exit("licencia.py no tiene clave pública. Primero: python herramientas/generar_licencia.py --crear-claves")

    # Se arma en una carpeta temporal: así no importa si dist está abierta en el Explorador.
    # En dist solo quedan el .exe y el .zip finales.
    DIST.mkdir(exist_ok=True)
    for vieja in ("armado", "instalador", "instalador.sed"):   # restos de versiones anteriores del constructor
        ruta = DIST / vieja
        shutil.rmtree(ruta, ignore_errors=True) if ruta.is_dir() else ruta.unlink(missing_ok=True)
    trabajo = Path(tempfile.mkdtemp(prefix="gva-armado"))
    armado = trabajo / "armado"
    print(f"Armando {NOMBRE} {VERSION}{f' ({nombre})' if nombre else ''}…")

    # 1) Python propio: el de la instalación base + los paquetes del entorno virtual
    base = Path(sys.base_prefix)
    copiar_arbol(base, armado / "python", SIN_PYTHON)
    copiar_arbol(RAIZ / "venv" / "Lib" / "site-packages", armado / "python" / "Lib" / "site-packages", SIN_PAQUETES)

    # 2) La app, sin datos ni pruebas
    armar_app(armado / "app", VERSION, nombre)
    import compileall
    import py_compile
    compileall.compile_dir(armado / "python" / "Lib", quiet=1, workers=0,
                           invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH)

    # 3) Lanzador, soporte, desinstalador, ícono y léeme
    escribir(armado / "Inventario.bat", LANZADOR)
    escribir(armado / "resetear_clave.bat", RESETEAR)
    escribir(armado / "desinstalar.ps1", reemplazar(DESINSTALAR_PS1), bom=True)
    shutil.copy2(RAIZ / "herramientas" / "modo_servidor.ps1", armado / "modo_servidor.ps1")
    escribir(armado / "LEEME.txt", reemplazar(LEEME))
    ico_desde_png(RAIZ / "static" / "recursos" / "icono-192.png", armado / "inventario.ico")

    # 4) paquete.zip + instalar.ps1 + instalar.cmd
    instalador = trabajo / "instalador"
    instalador.mkdir()
    with zipfile.ZipFile(instalador / "paquete.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for ruta in sorted(armado.rglob("*")):
            if ruta.is_file():
                z.write(ruta, ruta.relative_to(armado).as_posix())
    escribir(instalador / "instalar.ps1", reemplazar(INSTALAR_PS1), bom=True)
    escribir(instalador / "instalar.cmd", INSTALAR_CMD)

    # 5a) .zip de respaldo, con INSTALAR.bat
    zip_final = DIST / f"InventarioGVA-{VERSION}.zip"
    with zipfile.ZipFile(zip_final, "w", zipfile.ZIP_STORED) as z:
        z.write(instalador / "paquete.zip", "paquete.zip")
        z.write(instalador / "instalar.ps1", "instalar.ps1")
        z.writestr("INSTALAR.bat", INSTALAR_CMD.replace("\n", "\r\n"))
        z.writestr("INSTALAR EN SERVIDOR.bat", INSTALAR_CMD.replace("%*", "-Servidor %*").replace("\n", "\r\n"))
        z.writestr("LEEME.txt", reemplazar(LEEME).replace("\n", "\r\n"))

    # 5b) Un solo .exe con IExpress. IExpress no acepta rutas con espacios: trabaja en una carpeta temporal
    exe = DIST / f"InstalarInventarioGVA-{VERSION}.exe"
    temporal = Path(tempfile.mkdtemp(prefix="gva"))
    for nombre in ("paquete.zip", "instalar.ps1", "instalar.cmd"):
        shutil.copy2(instalador / nombre, temporal / nombre)
    exe_temporal = temporal / "instalar.exe"
    sed = temporal / "instalador.sed"
    sed.write_text(f"""[Version]
Class=IEXPRESS
SEDVersion=3
[Options]
PackagePurpose=InstallApp
ShowInstallProgramWindow=1
HideExtractAnimation=1
UseLongFileName=1
InsideCompressed=0
CAB_FixedSize=0
CAB_ResvCodeSigning=0
RebootMode=N
InstallPrompt=%InstallPrompt%
DisplayLicense=%DisplayLicense%
FinishMessage=%FinishMessage%
TargetName=%TargetName%
FriendlyName=%FriendlyName%
AppLaunched=%AppLaunched%
PostInstallCmd=%PostInstallCmd%
AdminQuietInstCmd=%AdminQuietInstCmd%
UserQuietInstCmd=%UserQuietInstCmd%
SourceFiles=SourceFiles
[Strings]
InstallPrompt=
DisplayLicense=
FinishMessage=
TargetName={exe_temporal}
FriendlyName={NOMBRE}
AppLaunched=cmd /c instalar.cmd
PostInstallCmd=<None>
AdminQuietInstCmd=
UserQuietInstCmd=
FILE0="instalar.cmd"
FILE1="instalar.ps1"
FILE2="paquete.zip"
[SourceFiles]
SourceFiles0={temporal}\\
[SourceFiles0]
%FILE0%=
%FILE1%=
%FILE2%=
""", encoding="mbcs")
    r = subprocess.run(["iexpress.exe", "/N", "/Q", str(sed)], capture_output=True, text=True)
    if exe_temporal.exists():
        shutil.move(exe_temporal, exe)
    else:
        print("No se pudo crear el .exe con IExpress; usa el .zip.", r.returncode, r.stdout, r.stderr)
    shutil.rmtree(temporal, ignore_errors=True)
    shutil.rmtree(trabajo, ignore_errors=True)

    tam = lambda p: f"{p.stat().st_size / 1_048_576:.1f} MB"
    print("Listo:")
    if exe.exists():
        print(f"  {exe}  ({tam(exe)})")
    print(f"  {zip_final}  ({tam(zip_final)})")


if __name__ == "__main__":
    sys.path.insert(0, str(RAIZ))
    import os
    os.environ.setdefault("INVENTARIO_DB", str(DIST / "sin-uso.db"))   # licencia.py la necesita al importarse
    import argparse
    a = argparse.ArgumentParser(description="Arma el instalador completo")
    a.add_argument("--nombre", default="", help='Nombre de la versión que ve el cliente, por ejemplo "Alfa 2.0"')
    construir(a.parse_args().nombre)
