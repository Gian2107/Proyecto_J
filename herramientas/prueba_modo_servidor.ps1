# Prueba del modo servidor, como al instalar en el servidor de una empresa.
# 1) Instala desde el paquete (dist\InventarioGVA-*.zip) en modo servidor, sin preguntas.
# 2) Revisa la configuración: cuenta del sistema, arranque al encender, vigilante, sin límite de tiempo, firewall, datos.
# 3) Comprueba que responde en esta PC y en la red.
# 4) Simula una caída (apaga el inventario a la fuerza) y mide cuánto tarda en volver solo.
# 5) Escribe un informe. Necesita permiso de administrador (lo pide).
param([string]$Paquete = "", [string]$Informe = "")
$ErrorActionPreference = "Stop"
$proyecto = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
if (-not $Paquete) { $Paquete = (Get-ChildItem (Join-Path $proyecto "dist") -Filter "InventarioGVA-*.zip" | Sort-Object LastWriteTime | Select-Object -Last 1).FullName }
if (-not $Informe) { $Informe = Join-Path $proyecto "prueba_servidor_resultado.txt" }
Add-Type -AssemblyName System.Windows.Forms

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
  [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
  try {
    Start-Process powershell.exe -Verb RunAs -Wait -ArgumentList ("-NoProfile -ExecutionPolicy Bypass -File " +
      "`"$($MyInvocation.MyCommand.Path)`" -Paquete `"$Paquete`" -Informe `"$Informe`"")
  } catch {
    [void][System.Windows.Forms.MessageBox]::Show("No se dio el permiso de administrador: la prueba no se hizo.", "Prueba del modo servidor", "OK", "Warning")
  }
  exit
}

$TAREA = "Inventario GVA"
$lineas = New-Object System.Collections.Generic.List[string]
$fallas = 0
function Anotar($estado, $texto) {
  $marca = @{ "ok" = "[OK]    "; "falla" = "[FALLA] "; "info" = "[INFO]  " }[$estado]
  if ($estado -eq "falla") { $script:fallas++ }
  $lineas.Add($marca + $texto); Write-Host ($marca + $texto)
}
function Responde($url, $segundos) {
  for ($i = 0; $i -lt $segundos; $i += 3) {
    try { Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3 | Out-Null; return $true } catch { Start-Sleep 3 }
  }
  return $false
}
function ProcesoServidor {
  Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -match "Program Files\\InventarioGVA" -and $_.CommandLine -match "--servidor" } | Select-Object -First 1
}

$lineas.Add("Prueba del modo servidor de Inventario GVA - $(Get-Date -Format 'dd/MM/yyyy HH:mm')")
$lineas.Add("Equipo: $env:COMPUTERNAME · $((Get-CimInstance Win32_OperatingSystem).Caption)")
$lineas.Add("")

try {
  # ---------- 1) Instalar desde el paquete, en modo servidor ----------
  if (-not $Paquete -or -not (Test-Path $Paquete)) { throw "No se encontró el paquete del instalador en dist (arma uno con construir_instalador.py)" }
  Anotar "info" "Paquete: $(Split-Path -Leaf $Paquete)"
  $tmp = Join-Path $env:TEMP ("gva-prueba-servidor-" + [guid]::NewGuid())
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  [System.IO.Compression.ZipFile]::ExtractToDirectory($Paquete, $tmp)
  $inicio = Get-Date
  & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $tmp "instalar.ps1") -Servidor -Silencioso | Out-Null
  Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
  Anotar "info" "Instalación en modo servidor: $([math]::Round(((Get-Date) - $inicio).TotalSeconds)) s"

  # ---------- 2) Configuración ----------
  $t = Get-ScheduledTask -TaskName $TAREA -ErrorAction SilentlyContinue
  if (-not $t) { throw "No se creó la tarea «$TAREA»" }
  Anotar "ok" "Tarea «$TAREA» creada"
  if ($t.Principal.UserId -match "SYSTEM") { Anotar "ok" "Corre con la cuenta del sistema (no depende de que alguien inicie sesión)" }
  else { Anotar "falla" "La tarea corre como $($t.Principal.UserId), no como SYSTEM" }
  $alEncender = $t.Triggers | Where-Object { $_.CimClass.CimClassName -eq "MSFT_TaskBootTrigger" }
  if ($alEncender) { Anotar "ok" "Arranca al encender el equipo (espera $($alEncender.Delay) a que la red esté lista)" } else { Anotar "falla" "No tiene el arranque al encender" }
  $vig = $t.Triggers | Where-Object { $_.Repetition -and $_.Repetition.Interval -eq "PT5M" }
  if ($vig) { Anotar "ok" ("Vigilante cada 5 minutos" + $(if ($vig.Repetition.Duration) { " (durante $($vig.Repetition.Duration))" } else { ", sin fecha de fin" })) }
  else { Anotar "falla" "No tiene el vigilante de cada 5 minutos" }
  if ($t.Settings.ExecutionTimeLimit -eq "PT0S") { Anotar "ok" "Sin límite de tiempo (Windows no lo corta a los 3 días)" }
  else { Anotar "falla" "Tiene límite de tiempo: $($t.Settings.ExecutionTimeLimit)" }
  Anotar "info" "Reinicio si falla: $($t.Settings.RestartCount) intentos cada $($t.Settings.RestartInterval)"
  $regla = Get-NetFirewallRule -DisplayName $TAREA -ErrorAction SilentlyContinue
  if ($regla -and $regla.Enabled -eq "True") {
    $pto = ($regla | Get-NetFirewallPortFilter).LocalPort
    Anotar "ok" "Firewall: puerto $pto abierto en redes $($regla.Profile)"
  } else { Anotar "falla" "No está la regla del firewall" }
  $red = (Get-NetConnectionProfile | ForEach-Object { "$($_.InterfaceAlias): $($_.NetworkCategory)" }) -join ", "
  if ($red -match "Public") { Anotar "falla" "La red está marcada como Pública ($red): los celulares y otras PC no podrán entrar. Márcala como Privada." }
  else { Anotar "ok" "Red: $red" }
  $datos = Join-Path $env:ProgramData "InventarioGVA\datos"
  if (Test-Path (Join-Path $datos "inventario.db")) { Anotar "ok" "Datos en $datos" } else { Anotar "falla" "No hay base de datos en $datos" }
  if (Test-Path (Join-Path $datos "licencia.txt")) { Anotar "ok" "Licencia presente" } else { Anotar "info" "Sin licencia todavía: la app pedirá activarla" }
  if (Test-Path ([Environment]::GetFolderPath("CommonDesktopDirectory") + "\Inventario.lnk")) { Anotar "ok" "Acceso «Inventario» en el escritorio de todos los usuarios" }
  else { Anotar "falla" "Falta el acceso «Inventario» en el escritorio de todos" }

  # ---------- 3) Responde ----------
  # Se prueba con la dirección de red, como un celular: en 127.0.0.1 podría contestar otro programa
  $ip = (Get-NetIPAddress -AddressFamily IPv4 -PrefixOrigin Dhcp, Manual -ErrorAction SilentlyContinue |
         Where-Object { $_.IPAddress -notlike "169.*" } | Select-Object -First 1).IPAddress
  $base = if ($ip) { "http://${ip}:8000" } else { "http://127.0.0.1:8000" }
  $otro = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | Where-Object { $_.LocalAddress -eq "127.0.0.1" }
  if ($otro) { Anotar "info" "Otro programa usa 127.0.0.1:8000 (por ejemplo, un servidor de trabajo): en esta PC el acceso «Inventario» abriría ese en vez del instalado. Ciérralo." }
  if (Responde "$base/licencia" 120) { Anotar "ok" "Responde en la red: $base (la dirección para celulares y otras PC)" }
  else { Anotar "falla" "No responde en $base después de 2 minutos" }
  $p = ProcesoServidor
  if ($p) {
    $duenio = Invoke-CimMethod -InputObject $p -MethodName GetOwner
    Anotar "ok" "Proceso del inventario: PID $($p.ProcessId), cuenta $($duenio.Domain)\$($duenio.User), sin ventana"
  } else { Anotar "falla" "No se encontró el proceso del inventario" }

  # ---------- 4) Caída simulada ----------
  if ($p) {
    Anotar "info" "Caída simulada: se apaga el inventario a la fuerza…"
    Stop-Process -Id $p.ProcessId -Force
    Start-Sleep 3
    $caida = Get-Date
    if (Responde "$base/licencia" 3) { Anotar "falla" "Sigue respondiendo: no se apagó" }
    elseif (Responde "$base/licencia" 420) {
      Anotar "ok" "Volvió solo en $([math]::Round(((Get-Date) - $caida).TotalSeconds)) s, sin que nadie hiciera nada"
    } else { Anotar "falla" "No volvió solo en 7 minutos" }
  }
} catch {
  Anotar "falla" ("La prueba se detuvo: " + $_.Exception.Message)
}

$lineas.Add("")
$lineas.Add("Resultado: " + $(if ($fallas) { "$fallas puntos por revisar" } else { "todo en orden" }))
$lineas.Add("Falta solo la prueba de reinicio: reinicia el equipo, NO inicies sesión y entra desde el celular a la dirección de arriba.")
Set-Content -Path $Informe -Value $lineas -Encoding UTF8
[void][System.Windows.Forms.MessageBox]::Show(
  ($(if ($fallas) { "La prueba encontró $fallas puntos por revisar." } else { "Prueba superada: el modo servidor funciona." }) +
   "`n`nEl informe quedó en:`n$Informe`n`nÚltimo paso (a mano): reinicia el equipo, no inicies sesión y entra desde el celular."),
  "Prueba del modo servidor", "OK", $(if ($fallas) { "Warning" } else { "Information" }))
