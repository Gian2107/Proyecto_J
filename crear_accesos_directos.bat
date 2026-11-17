@echo off
rem Crea en el escritorio "Inventario" (arranca sin ventana negra) y "Detener inventario".
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0herramientas\accesos_directos.ps1" -Escritorio
pause
