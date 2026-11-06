@echo off
set "ACCESO=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Inventario Jomatur.lnk"
if exist "%ACCESO%" (
  del "%ACCESO%"
  echo Listo. El inventario ya no arrancara solo con Windows.
) else (
  echo El inicio automatico no estaba activado.
)
pause
