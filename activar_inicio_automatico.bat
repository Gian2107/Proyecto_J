@echo off
rem Hace que el inventario arranque solo, sin ventana negra, al iniciar sesion en Windows.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0herramientas\accesos_directos.ps1" -Inicio
pause
