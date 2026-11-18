@echo off
rem Activa el modo servidor del inventario instalado en esta PC. Windows pedira permiso de administrador.
echo Activando el modo servidor... Windows te pedira permiso: responde Si.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0herramientas\modo_servidor.ps1" -Accion activar -Origen "%LOCALAPPDATA%\Programs\InventarioGVA"
