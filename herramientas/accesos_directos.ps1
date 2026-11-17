# Accesos directos de la copia de esta PC: arrancan el inventario SIN ventana negra (pythonw.exe).
#   -Escritorio : "Inventario" y "Detener inventario" en el escritorio
#   -Inicio     : arranque automático al iniciar sesión en Windows (sin abrir el navegador)
param([switch]$Escritorio, [switch]$Inicio)

$carpeta = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $carpeta "venv\Scripts\pythonw.exe"
$script = Join-Path $carpeta "arrancar.py"
$icono = Join-Path $carpeta "static\recursos\inventario.ico"
$shell = New-Object -ComObject WScript.Shell

function Acceso($ruta, $extra) {
  $s = $shell.CreateShortcut($ruta)
  $s.TargetPath = $pythonw
  $s.Arguments = "`"$script`"$extra"
  $s.WorkingDirectory = $carpeta
  $s.IconLocation = $icono
  $s.Save()
}

if ($Escritorio) {
  $e = [Environment]::GetFolderPath("Desktop")
  Acceso "$e\Inventario.lnk" ""
  Acceso "$e\Detener inventario.lnk" " --detener"
  Write-Host "Listo. En el escritorio tienes 'Inventario' (abre la app sin ventana negra) y 'Detener inventario'."
  Write-Host "Si el servidor está abierto en una ventana negra, ciérrala y usa el acceso 'Inventario'."
}
if ($Inicio) {
  $i = [Environment]::GetFolderPath("Startup")
  Acceso "$i\Inventario Jomatur.lnk" " --sin-navegador"
  Write-Host "Listo. El inventario arrancará solo, sin ventana, cada vez que inicies sesión en Windows."
  Write-Host "Para quitarlo, ejecuta desactivar_inicio_automatico.bat"
}
