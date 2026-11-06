@echo off
rem Hace que el servidor arranque solo al iniciar sesion en Windows (ventana minimizada).
set "ACCESO=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Inventario Jomatur.lnk"
set "SCRIPT=%~dp0iniciar_servidor.bat"
set "CARPETA=%~dp0"
powershell -NoProfile -Command "$a = (New-Object -ComObject WScript.Shell).CreateShortcut($env:ACCESO); $a.TargetPath = $env:SCRIPT; $a.WorkingDirectory = $env:CARPETA; $a.WindowStyle = 7; $a.Save()"
if exist "%ACCESO%" (
  echo Listo. El inventario arrancara solo cada vez que inicies sesion en Windows.
  echo Para quitarlo, ejecuta desactivar_inicio_automatico.bat
) else (
  echo No se pudo crear el acceso directo.
)
pause
