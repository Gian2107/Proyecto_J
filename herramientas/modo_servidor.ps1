# Modo servidor de Inventario GVA.
# El inventario arranca solo al encender el equipo, sin que nadie inicie sesión, con la cuenta del sistema,
# y se reinicia solo si se cae. Usa el Programador de tareas de Windows (no hay que instalar nada más).
#
#   modo_servidor.ps1 -Accion activar     (lo pide como administrador)
#   modo_servidor.ps1 -Accion reiniciar | quitar | estado
#   -Simular  revisa todo y dice qué haría, sin cambiar nada (no necesita administrador)
param(
  [ValidateSet("activar", "quitar", "reiniciar", "estado")][string]$Accion = "activar",
  [switch]$Simular,
  [switch]$Silencioso,
  [string]$Origen = "",          # carpeta de la instalación normal (por defecto, la de este script)
  [string]$DatosUsuario = ""     # datos de la instalación normal (por defecto, los del usuario que lo abre)
)
$ErrorActionPreference = "Stop"
$TAREA = "Inventario GVA"
if (-not $Origen) { $Origen = Split-Path -Parent $MyInvocation.MyCommand.Path }
if (-not $DatosUsuario) { $DatosUsuario = Join-Path $env:LOCALAPPDATA "InventarioGVA\datos" }
$programa = Join-Path $env:ProgramFiles "InventarioGVA"
$datos = Join-Path $env:ProgramData "InventarioGVA\datos"
$escritorio = [Environment]::GetFolderPath("CommonDesktopDirectory")
$menu = Join-Path ([Environment]::GetFolderPath("CommonPrograms")) "Inventario GVA"
Add-Type -AssemblyName System.Windows.Forms

function Avisar($texto, $icono = "Information") {
  Write-Host $texto
  if (-not $Silencioso -and -not $Simular) { [void][System.Windows.Forms.MessageBox]::Show($texto, "Inventario GVA · modo servidor", "OK", $icono) }
}
function Paso($texto) { Write-Host ("  " + $(if ($Simular) { "[simulación] " } else { "" }) + $texto) }
function EsAdmin {
  ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
}
function Puerto {
  $archivo = Join-Path $datos "puerto.txt"
  if (Test-Path $archivo) { return [int](Get-Content $archivo -Raw).Trim() }
  return 8000
}
function Edge {
  foreach ($r in "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe", "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
                 "$env:ProgramFiles\Google\Chrome\Application\chrome.exe") { if (Test-Path $r) { return $r } }
  return $null
}
function Acceso($ruta, $objetivo, $argumentos, $icono) {
  $s = (New-Object -ComObject WScript.Shell).CreateShortcut($ruta)
  $s.TargetPath = $objetivo; $s.Arguments = $argumentos; $s.IconLocation = $icono; $s.Description = "Inventario GVA"
  $s.Save()
}
function DetenerProcesos($carpeta) {
  Get-Process python, pythonw -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -and $_.Path.StartsWith($carpeta, [System.StringComparison]::OrdinalIgnoreCase) } | Stop-Process -Force
}
function Responde($puerto, $segundos) {
  for ($i = 0; $i -lt $segundos; $i++) {
    try { Invoke-WebRequest "http://127.0.0.1:$puerto/licencia" -UseBasicParsing -TimeoutSec 3 | Out-Null; return $true } catch { Start-Sleep 1 }
  }
  return $false
}

# Cambiar tareas del sistema, el firewall o Program Files necesita administrador: Windows lo pide
if (-not $Simular -and $Accion -ne "estado" -and -not (EsAdmin)) {
  $argumentos = "-NoProfile -ExecutionPolicy Bypass -File `"$($MyInvocation.MyCommand.Path)`" -Accion $Accion " +
                "-Origen `"$Origen`" -DatosUsuario `"$DatosUsuario`"" + $(if ($Silencioso) { " -Silencioso" } else { "" })
  try { Start-Process powershell.exe -Verb RunAs -ArgumentList $argumentos -Wait }
  catch { Avisar "No se dio el permiso de administrador: no se cambió nada." "Warning" }
  exit
}

try {
  switch ($Accion) {
    "estado" {
      $t = Get-ScheduledTask -TaskName $TAREA -ErrorAction SilentlyContinue
      if (-not $t) { Write-Host "El modo servidor no está activado."; break }
      $info = $t | Get-ScheduledTaskInfo
      Write-Host "Modo servidor activado. Tarea: $($t.State). Último arranque: $($info.LastRunTime). Resultado: $($info.LastTaskResult)"
      Write-Host ("El inventario " + $(if (Responde (Puerto) 3) { "responde" } else { "NO responde" }) + " en http://localhost:$(Puerto)")
    }

    "activar" {
      Write-Host "Activando el modo servidor de Inventario GVA…"
      if (-not (Test-Path (Join-Path $Origen "python\pythonw.exe"))) { throw "No se encontró la app instalada en $Origen" }

      # 1) Detener lo que esté funcionando (instalación normal o una tarea anterior)
      Paso "Detener el inventario que esté abierto"
      if (-not $Simular) {
        if (Get-ScheduledTask -TaskName $TAREA -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $TAREA }
        DetenerProcesos $Origen; DetenerProcesos $programa; Start-Sleep 2
      }

      # 2) El programa a Program Files (no depende de ningún usuario)
      if ($Origen.TrimEnd("\") -ne $programa.TrimEnd("\")) {
        Paso "Copiar el programa a $programa"
        if (-not $Simular) {
          robocopy $Origen $programa /MIR /NFL /NDL /NJH /NJS /NP | Out-Null
          if ($LASTEXITCODE -ge 8) { throw "No se pudo copiar el programa (robocopy $LASTEXITCODE)" }
        }
      }

      # 3) Los datos a ProgramData. Si la instalación normal tenía datos, se pasan y la copia vieja queda marcada
      $dbUsuario = Join-Path $DatosUsuario "inventario.db"
      if (-not (Test-Path (Join-Path $datos "inventario.db")) -and (Test-Path $dbUsuario)) {
        Paso "Pasar los datos de $DatosUsuario a $datos"
        if (-not $Simular) {
          New-Item -ItemType Directory -Force $datos | Out-Null
          foreach ($f in "inventario.db", "licencia.txt", "correo.json", "puerto.txt") {
            $o = Join-Path $DatosUsuario $f
            if (Test-Path $o) { Copy-Item $o (Join-Path $datos $f) -Force }
          }
          if (Test-Path (Join-Path $DatosUsuario "respaldos")) {
            robocopy (Join-Path $DatosUsuario "respaldos") (Join-Path $datos "respaldos") /E /NFL /NDL /NJH /NJS /NP | Out-Null
          }
          Rename-Item $dbUsuario "inventario.db.movido-al-servidor"
          Set-Content (Join-Path $DatosUsuario "LEEME - los datos estan en el servidor.txt") (
            "Desde el $(Get-Date -Format 'dd/MM/yyyy HH:mm') el inventario funciona en modo servidor.`r`n" +
            "Los datos se pasaron a $datos.`r`nEste es el respaldo de como estaban: inventario.db.movido-al-servidor")
        }
      } else {
        Paso "Datos en $datos"
        if (-not $Simular) { New-Item -ItemType Directory -Force $datos | Out-Null }
      }
      # Permisos: la carpeta solo para la cuenta del sistema y los administradores (no hereda los de ProgramData,
      # donde cualquier usuario podría leer la base o dejar archivos que el inventario usaría). SID: vale en cualquier idioma.
      $carpetaGva = Split-Path -Parent $datos
      Paso "Permisos de $carpetaGva solo para el sistema y los administradores"
      if (-not $Simular) {
        icacls $carpetaGva /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" /C /Q | Out-Null
        icacls (Join-Path $carpetaGva "*") /reset /T /C /Q | Out-Null
      }

      # 4) La tarea: al encender, cuenta del sistema, sin límite de tiempo y reinicio si se cae
      $puerto = Puerto
      $accionTarea = New-ScheduledTaskAction -Execute (Join-Path $programa "python\pythonw.exe") `
        -Argument "-E -s `"$programa\app\arrancar.py`" --servidor" -WorkingDirectory $programa
      $disparador = New-ScheduledTaskTrigger -AtStartup
      $disparador.Delay = "PT30S"   # que la red esté lista
      # Vigilante: cada 5 minutos Windows intenta arrancarlo. Si ya está funcionando, no hace nada
      # (una sola instancia: MultipleInstances IgnoreNew); si se cayó, vuelve a arrancar.
      $vigilante = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
      $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
      $ajustes = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 `
        -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
      Paso "Crear la tarea «$TAREA»: al encender, cuenta del sistema, sin límite de tiempo, reinicio si se cae y vigilante cada 5 minutos"
      if (-not $Simular) {
        Register-ScheduledTask -TaskName $TAREA -Action $accionTarea -Trigger @($disparador, $vigilante) -Principal $principal `
          -Settings $ajustes -Description "Servidor de Inventario GVA (GVA · Technological Solution)" -Force | Out-Null
      }

      # 5) Firewall: el puerto, solo en redes privadas y de dominio
      Paso "Permitir el puerto $puerto en el firewall (redes privadas y de dominio)"
      if (-not $Simular) {
        Get-NetFirewallRule -DisplayName $TAREA -ErrorAction SilentlyContinue | Remove-NetFirewallRule
        New-NetFirewallRule -DisplayName $TAREA -Direction Inbound -Protocol TCP -LocalPort $puerto -Action Allow `
          -Profile Private, Domain | Out-Null
      }

      # 6) Accesos para todos los usuarios; los de la instalación normal ya no se usan
      Paso "Accesos «Inventario», «Reiniciar inventario» y «Quitar modo servidor» para todos los usuarios"
      if (-not $Simular) {
        $icono = Join-Path $programa "inventario.ico"
        $nav = Edge
        New-Item -ItemType Directory -Force $menu | Out-Null
        if ($nav) {
          Acceso (Join-Path $escritorio "Inventario.lnk") $nav "--app=http://localhost:$puerto/" $icono
          Acceso (Join-Path $menu "Inventario.lnk") $nav "--app=http://localhost:$puerto/" $icono
        }
        $ps = "-NoProfile -ExecutionPolicy Bypass -File `"$programa\modo_servidor.ps1`""
        Acceso (Join-Path $menu "Reiniciar inventario.lnk") "powershell.exe" "$ps -Accion reiniciar" $icono
        Acceso (Join-Path $menu "Quitar modo servidor.lnk") "powershell.exe" "$ps -Accion quitar" $icono
        Set-Content (Join-Path $menu "Manual de uso.url") "[InternetShortcut]`r`nURL=http://localhost:$puerto/manual`r`n"
        foreach ($viejo in ([Environment]::GetFolderPath("Desktop") + "\Inventario.lnk"),
                           ([Environment]::GetFolderPath("Startup") + "\Inventario.lnk"),
                           ([Environment]::GetFolderPath("Programs") + "\Inventario GVA\Inventario.lnk"),
                           ([Environment]::GetFolderPath("Programs") + "\Inventario GVA\Detener inventario.lnk")) {
          Remove-Item $viejo -ErrorAction SilentlyContinue
        }
      }

      # 7) Arrancar y comprobar
      Paso "Arrancar y comprobar que responde"
      if (-not $Simular) {
        Start-ScheduledTask -TaskName $TAREA
        if (Responde $puerto 90) {
          Avisar "Listo. El inventario funciona en modo servidor: arranca solo al encender el equipo, aunque nadie inicie sesión, y se reinicia solo si se cae.`n`nDatos: $datos`nEn este equipo: acceso «Inventario» del escritorio.`nEn las otras PC: Ajustes › Conexión › Descargar acceso."
        } else {
          Avisar "La tarea quedó creada, pero el inventario todavía no responde. Revisa $datos\servidor.log o usa «Reiniciar inventario»." "Warning"
        }
      } else {
        Write-Host "Simulación terminada: no se cambió nada."
      }
    }

    "reiniciar" {
      Paso "Reiniciar el inventario"
      Stop-ScheduledTask -TaskName $TAREA -ErrorAction SilentlyContinue
      DetenerProcesos $programa
      Start-Sleep 2
      Start-ScheduledTask -TaskName $TAREA
      if (Responde (Puerto) 90) { Avisar "El inventario se reinició y ya responde." }
      else { Avisar "Se reinició, pero todavía no responde. Revisa $datos\servidor.log" "Warning" }
    }

    "quitar" {
      Paso "Quitar el modo servidor"
      Stop-ScheduledTask -TaskName $TAREA -ErrorAction SilentlyContinue
      Unregister-ScheduledTask -TaskName $TAREA -Confirm:$false -ErrorAction SilentlyContinue
      DetenerProcesos $programa
      Get-NetFirewallRule -DisplayName $TAREA -ErrorAction SilentlyContinue | Remove-NetFirewallRule
      Get-NetFirewallRule -DisplayName "$TAREA (nombre en la red)" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
      Remove-Item (Join-Path $escritorio "Inventario.lnk") -ErrorAction SilentlyContinue
      Remove-Item $menu -Recurse -Force -ErrorAction SilentlyContinue
      Avisar "El modo servidor se quitó: el inventario ya no arranca solo.`n`nLos datos siguen en $datos. Para volver a usarlo, activa de nuevo el modo servidor (o pide ayuda a tu proveedor)."
    }
  }
} catch {
  Avisar ("No se pudo completar: " + $_.Exception.Message) "Error"
  exit 1
}
