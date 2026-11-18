@echo off
rem Quita el modo servidor: el inventario deja de arrancar solo. Los datos quedan en C:\ProgramData\InventarioGVA\datos.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0herramientas\modo_servidor.ps1" -Accion quitar
